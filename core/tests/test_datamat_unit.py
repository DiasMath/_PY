"""
Testes unitarios para core.datamat.DataMat e core.datamat.DataMatConfig.

Cobre: DataMatConfig, DataMat.__init__, run_etl_job, run_dw_procedure,
       log_etl_error, log_summary, run_etl_job_extract_only.
"""
import os
import pytest
import pandas as pd
from unittest.mock import Mock, patch, MagicMock
from sqlalchemy import create_engine

from core.datamat import DataMat, DataMatConfig
from core.errors.exceptions import (
    ConfigurationError, JobAtomicError, DataLoadError
)
from core.models import Job


def _make_config(**overrides):
    defaults = {
        "ingest_if_exists": "append",
        "ingest_chunksize": 2000,
        "ingest_method": "multi",
        "etl_log_table": "tbInfra_LogCargaErros",
    }
    defaults.update(overrides)
    return DataMatConfig(**defaults)


def _make_real_engine():
    return create_engine("sqlite:///:memory:")


def _make_job(name="Test Job"):
    return Job(name=name, type="file", map_id="test",
               db_name="DB_STG", table="tbSTG_Test", file="test.csv")


def _make_mapping(columns=None, key_cols=None):
    """Cria mapping mock com atributos reais (dict/list) ao inves de Mock."""
    mapping = Mock()
    mapping.src_to_tgt = columns or {"id": "ID", "val": "Val"}
    mapping.key_cols = key_cols or ["ID"]
    mapping.date_col = None
    mapping.compare_cols = None
    mapping.validation_rules = {}
    mapping.line_number_column = None
    mapping.meta_cols = []
    mapping.meta_prefix = None
    mapping.line_number_start = 1
    mapping.record_path = None
    return mapping


def _make_datamat_with_mock_strategy():
    engine = _make_real_engine()
    cfg = _make_config()
    mock_strategy = Mock()
    with patch.dict("core.datamat.STRATEGY_MAP", {"sqlite": mock_strategy}):
        dm = DataMat(engine, cfg)
    return dm, engine, mock_strategy


# ============================================================================
# 1. DataMatConfig
# ============================================================================
class TestDataMatConfig:
    def test_construction(self):
        cfg = _make_config()
        assert cfg.ingest_if_exists == "append"
        assert cfg.ingest_chunksize == 2000
        assert cfg.ingest_method == "multi"
        assert cfg.etl_log_table == "tbInfra_LogCargaErros"

    def test_custom_values(self):
        cfg = _make_config(ingest_if_exists="fail", ingest_chunksize=500)
        assert cfg.ingest_if_exists == "fail"
        assert cfg.ingest_chunksize == 500


# ============================================================================
# 2. DataMat.__init__
# ============================================================================
class TestDataMatInit:
    def test_valid_init(self):
        engine = _make_real_engine()
        cfg = _make_config()
        mock_strategy = Mock()
        with patch.dict("core.datamat.STRATEGY_MAP", {"sqlite": mock_strategy}):
            dm = DataMat(engine, cfg)
        assert dm.engine is engine
        assert dm.config is cfg
        assert dm.dialect == "sqlite"

    def test_invalid_engine_raises(self):
        with pytest.raises(ConfigurationError):
            DataMat("not_an_engine", _make_config())

    def test_invalid_config_raises(self):
        with pytest.raises(ConfigurationError):
            DataMat(_make_real_engine(), "not_a_config")

    def test_unsupported_dialect_raises(self):
        engine = _make_real_engine()
        cfg = _make_config()
        with patch.dict("core.datamat.STRATEGY_MAP", {}):
            with pytest.raises(ConfigurationError):
                DataMat(engine, cfg)


# ============================================================================
# 3. DataMat.run_etl_job
# ============================================================================
class TestRunEtlJob:
    def test_success_returns_tuple(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()

        adapter = Mock()
        adapter.extract_raw.return_value = pd.DataFrame({"id": [1, 2], "val": ["a", "b"]})
        job = _make_job()
        mapping = _make_mapping()

        with patch.object(dm, "_load", return_value=(1, 1)):
            result = dm.run_etl_job(adapter, job, mapping)

        assert result[0] == "Test Job"
        assert result[1] == 1
        assert result[2] == 1

    def test_datamat_error_raises_job_atomic(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()

        adapter = Mock()
        adapter.extract_raw.return_value = pd.DataFrame({"id": [1]})
        job = _make_job()
        mapping = _make_mapping(columns={"id": "ID"})

        from core.errors.exceptions import DataMatError
        with patch.object(dm, "_load", side_effect=DataMatError("load failed")):
            with pytest.raises(JobAtomicError):
                dm.run_etl_job(adapter, job, mapping)

    def test_generic_error_raises_job_atomic(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()

        adapter = Mock()
        adapter.extract_raw.return_value = pd.DataFrame({"id": [1]})
        job = _make_job()
        mapping = _make_mapping(columns={"id": "ID"})

        with patch.object(dm, "_load", side_effect=RuntimeError("unexpected")):
            with pytest.raises(JobAtomicError):
                dm.run_etl_job(adapter, job, mapping)


# ============================================================================
# 4. DataMat.run_dw_procedure
# ============================================================================
class TestRunDwProcedure:
    def test_success_returns_true(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        proc_config = {"name": "sp_carga"}
        result = dm.run_dw_procedure(proc_config)
        assert result is True

    def test_failure_resilient_returns_false(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        from sqlalchemy.exc import SQLAlchemyError
        mock_strategy.execute_procedure.side_effect = SQLAlchemyError("db error")
        proc_config = {"name": "sp_carga"}
        result = dm.run_dw_procedure(proc_config, resilient=True)
        assert result is False

    def test_failure_not_resilient_raises(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        from sqlalchemy.exc import SQLAlchemyError
        mock_strategy.execute_procedure.side_effect = SQLAlchemyError("db error")
        proc_config = {"name": "sp_carga"}
        with pytest.raises(DataLoadError):
            dm.run_dw_procedure(proc_config, resilient=False)

    def test_incremental_injects_params(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        proc_config = {
            "name": "sp_carga",
            "incremental_config": {"enabled": True, "days_to_load": 30}
        }
        dm.run_dw_procedure(proc_config)
        args = mock_strategy.execute_procedure.call_args[0]
        assert "params" in args[1]
        assert "p_data_inicio" in args[1]["params"]
        assert "p_data_fim" in args[1]["params"]


# ============================================================================
# 5. DataMat.log_etl_error
# ============================================================================
class TestLogEtlError:
    def test_insert_success(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        with patch.dict(os.environ, {"DB_DW_NAME": "DW"}):
            dm.log_etl_error("sp_test", "error message")

    def test_insert_failure_swallowed(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        original_begin = engine.begin
        engine.begin = MagicMock(side_effect=Exception("db down"))
        try:
            with patch.dict(os.environ, {"DB_DW_NAME": "DW"}):
                dm.log_etl_error("sp_test", "error message")
        finally:
            engine.begin = original_begin


# ============================================================================
# 6. DataMat.log_summary
# ============================================================================
class TestLogSummary:
    def test_logs_results(self):
        stg = [("Job1", 10, 5), ("Job2", 3, 2)]
        procs = ["sp_carga"]
        with patch("core.datamat.log") as mock_log:
            DataMat.log_summary("TEST", stg, procs)
            mock_log.info.assert_called()

    def test_filters_negative_sentinels(self):
        stg = [("Job1", -1, -1), ("Job2", 10, 5)]
        procs = []
        with patch("core.datamat.log") as mock_log:
            DataMat.log_summary("TEST", stg, procs)
            mock_log.info.assert_called()

    def test_empty_results(self):
        with patch("core.datamat.log") as mock_log:
            DataMat.log_summary("TEST", [], [])
            mock_log.info.assert_called()


# ============================================================================
# 7. DataMat.run_etl_job_extract_only
# ============================================================================
class TestRunEtlJobExtractOnly:
    def test_returns_dataframe(self):
        dm, engine, mock_strategy = _make_datamat_with_mock_strategy()
        adapter = Mock()
        adapter.extract_raw.return_value = pd.DataFrame({"id": [1]})
        job = _make_job()
        mapping = _make_mapping(columns={"id": "ID"})
        df = dm.run_etl_job_extract_only(adapter, job, mapping)
        assert isinstance(df, pd.DataFrame)
