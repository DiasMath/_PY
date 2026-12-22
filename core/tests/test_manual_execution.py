"""Registro de cargas manuais completas no histórico do ETL."""

import pytest
from types import SimpleNamespace
from unittest.mock import Mock
from sqlalchemy import create_engine, text

from core import main
from core.powerbi import refresh
from core.tests.test_execution_logger import _setup_table


@pytest.fixture
def execution_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'execution.sqlite'}")
    _setup_table(engine)
    monkeypatch.delenv("DB_DW_NAME", raising=False)
    monkeypatch.delenv("ETL_EXECUTION_LOG_TABLE", raising=False)
    monkeypatch.setattr(main, "get_db_engine", lambda: engine)
    monkeypatch.setattr(main, "load_tenant_env_sandbox", lambda tenant: (lambda: None, True))
    return engine


@pytest.mark.parametrize(
    "result, expected_status, jobs, successes, failures, procedures",
    [
        ((12, [("job_a", 12), ("job_b", 0)], ["dw"], []), "OK", 2, 2, 0, 1),
        ((12, [("job_a", 12)], ["dw"], [{"job": "job_b", "error": "falhou"}]), "PARTIAL", 2, 1, 1, 1),
        ((-1, {"error": "procedure falhou"}, [], []), "ERROR", 0, 0, 0, 0),
    ],
)
def test_full_manual_run_records_result(
    execution_db, monkeypatch, result, expected_status, jobs, successes, failures, procedures
):
    monkeypatch.setattr(main, "run_tenant_pipeline", lambda **kwargs: result)
    refresh_calls = []

    def fake_refresh(logger, execution_id):
        refresh_calls.append(execution_id)
        logger.update_gateway_status(execution_id, "OK")

    monkeypatch.setattr(refresh, "refresh_after_successful_load", fake_refresh)

    assert main.run_manual_tenant_pipeline("TEST") == result

    with execution_db.connect() as conn:
        rows = conn.execute(text("SELECT IdCliente, DataInicio, DataFim, StatusExecucao, StatusGateway, OrigemExecucao, "
                                 "QtdJobsExecutados, QtdJobsSucesso, QtdJobsFalha, QtdProceduresExecutadas "
                                 "FROM tbInfra_LogCargaExecucao")).fetchall()
    assert len(rows) == 1
    tenant, started, finished, status, gateway, origin, n_jobs, n_success, n_failure, n_procs = rows[0]
    assert tenant == "TEST" and started and finished
    assert origin == "MANUAL"
    assert (status, gateway, n_jobs, n_success, n_failure, n_procs) == (
        expected_status, "OK" if expected_status == "OK" else "NOT_CHECKED",
        jobs, successes, failures, procedures
    )
    assert len(refresh_calls) == (1 if expected_status == "OK" else 0)


@pytest.mark.parametrize("options", [
    {"job_names": ["job_a"]}, {"preview": True}, {"export": True}, {"procs_only": True}
])
def test_partial_commands_do_not_record_full_load(execution_db, monkeypatch, options):
    result = (1, [("job_a", 1)], [], [])
    monkeypatch.setattr(main, "run_tenant_pipeline", lambda **kwargs: result)

    assert main.run_manual_tenant_pipeline("TEST", **options) == result

    with execution_db.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tbInfra_LogCargaExecucao")).scalar_one() == 0


def test_unhandled_exception_is_recorded(execution_db, monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("pipeline caiu")

    monkeypatch.setattr(main, "run_tenant_pipeline", fail)
    with pytest.raises(RuntimeError, match="pipeline caiu"):
        main.run_manual_tenant_pipeline("TEST")

    with execution_db.connect() as conn:
        row = conn.execute(text("SELECT StatusExecucao, DataFim FROM tbInfra_LogCargaExecucao")).one()
    assert row[0] == "ERROR" and row[1]


def test_refresh_error_keeps_etl_result_and_unconfirmed_gateway(execution_db, monkeypatch):
    result = (12, [("job_a", 12)], ["dw"], [])
    monkeypatch.setattr(main, "run_tenant_pipeline", lambda **kwargs: result)

    def fail_refresh(logger, execution_id):
        raise refresh.PowerBIRefreshError("cota indisponível")

    monkeypatch.setattr(refresh, "refresh_after_successful_load", fail_refresh)
    with pytest.raises(refresh.PowerBIRefreshError, match="cota indisponível"):
        main.run_manual_tenant_pipeline("TEST")

    with execution_db.connect() as conn:
        row = conn.execute(text(
            "SELECT StatusExecucao, StatusGateway FROM tbInfra_LogCargaExecucao"
        )).one()
    assert row == ("OK", "NOT_CHECKED")


def test_failed_dw_procedure_cannot_report_success(monkeypatch):
    modules = {
        "tenants.TEST.pipelines.jobs": SimpleNamespace(JOBS=[], PROCS=[[{"name": "dw"}]]),
        "tenants.TEST.pipelines.mappings": SimpleNamespace(MAPPINGS={}),
    }
    monkeypatch.setattr(main, "load_tenant_env_sandbox", lambda tenant: (lambda: None, True))
    monkeypatch.setattr(main, "setup_tenant_logger", lambda tenant: None)
    monkeypatch.setattr(main.importlib, "import_module", lambda name: modules[name])
    monkeypatch.setattr(main, "get_db_engine", lambda: Mock())
    datamat = Mock()
    datamat.run_dw_procedure.return_value = False
    monkeypatch.setattr(main, "DataMat", lambda **kwargs: datamat)

    rows, details, procedures, failed_jobs = main.run_tenant_pipeline("TEST")

    assert rows == -1
    assert "dw" in details["error"]
    assert procedures == [] and failed_jobs == []


def test_failed_sequential_stg_job_skips_dw(monkeypatch):
    job = SimpleNamespace(name="stg", type="file", auth=None, parallel=False, map_id="map_stg")
    modules = {
        "tenants.TEST.pipelines.jobs": SimpleNamespace(JOBS=[job], PROCS=[[{"name": "dw"}]]),
        "tenants.TEST.pipelines.mappings": SimpleNamespace(MAPPINGS={"map_stg": Mock()}),
    }
    monkeypatch.setattr(main, "load_tenant_env_sandbox", lambda tenant: (lambda: None, True))
    monkeypatch.setattr(main, "setup_tenant_logger", lambda tenant: None)
    monkeypatch.setattr(main.importlib, "import_module", lambda name: modules[name])
    monkeypatch.setattr(main, "get_db_engine", lambda: Mock())
    datamat = Mock()
    monkeypatch.setattr(main, "DataMat", lambda **kwargs: datamat)
    monkeypatch.setattr(main, "_execute_single_job", lambda **kwargs: (
        None, {"job": "stg", "error": "extração incompleta", "attempts": 1}, True, 0
    ))

    rows, details, procedures, failed_jobs = main.run_tenant_pipeline("TEST")

    assert rows == 0 and details == [] and procedures == []
    assert failed_jobs[0]["job"] == "stg"
    datamat.run_dw_procedure.assert_not_called()


def test_procs_only_still_runs_dw(monkeypatch):
    modules = {
        "tenants.TEST.pipelines.jobs": SimpleNamespace(JOBS=[], PROCS=[[{"name": "dw"}]]),
        "tenants.TEST.pipelines.mappings": SimpleNamespace(MAPPINGS={}),
    }
    monkeypatch.setattr(main, "load_tenant_env_sandbox", lambda tenant: (lambda: None, True))
    monkeypatch.setattr(main, "setup_tenant_logger", lambda tenant: None)
    monkeypatch.setattr(main.importlib, "import_module", lambda name: modules[name])
    monkeypatch.setattr(main, "get_db_engine", lambda: Mock())
    datamat = Mock()
    datamat.run_dw_procedure.return_value = True
    monkeypatch.setattr(main, "DataMat", lambda **kwargs: datamat)

    rows, details, procedures, failed_jobs = main.run_tenant_pipeline("TEST", procs_only=True)

    assert rows == 0 and details == [] and failed_jobs == []
    assert procedures == ["dw"]
    datamat.run_dw_procedure.assert_called_once_with({"name": "dw"})
