"""
Testes unitarios para core.master_nightly.

Cobre: format_duration, _process_tenant, _format_gateway_status,
       _find_execution_id, _recheck_gateways, _wait_until_2230.
(get_target_tenants depende de operacoes de Path complexas — testado via integration)
"""
import os
import json
import pytest
from unittest.mock import Mock, patch, MagicMock, mock_open, call
from pathlib import Path
from datetime import timedelta, datetime

from core.master_nightly import (
    format_duration, _process_tenant, _format_gateway_status,
    _find_execution_id, _recheck_gateways, _wait_until_2230
)


# ============================================================================
# 1. format_duration
# ============================================================================
class TestFormatDuration:
    """Testes para format_duration (funcao pura)."""

    def test_zero_seconds(self):
        assert format_duration(0) == "0:00:00"

    def test_one_hour_one_minute_one_second(self):
        assert format_duration(3661) == "1:01:01"

    def test_one_day(self):
        assert format_duration(86400) == "1 day, 0:00:00"

    def test_fractional_seconds_truncated(self):
        result = format_duration(65.7)
        assert result == "0:01:05"


# ============================================================================
# 2. _process_tenant
# ============================================================================
class TestProcessTenant:
    """Testes para _process_tenant."""

    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_success(self, MockValidator, mock_pipeline):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (100, [("Job1", 50, 25)], ["sp_carga"], [])
        result = _process_tenant("TEST_TENANT")
        assert result["tenant_id"] == "TEST_TENANT"
        assert result["rows"] == 100
        assert result["details"] == [("Job1", 50, 25)]
        assert result["proc_names"] == ["sp_carga"]
        assert result["error"] is None
        assert result["duration"] >= 0
        assert result["status"] == "OK"

    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_pipeline_failure(self, MockValidator, mock_pipeline):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (-1, {"error": "db fail"}, [], [])
        result = _process_tenant("FAIL_TENANT")
        assert result["rows"] == -1
        assert result["tenant_id"] == "FAIL_TENANT"
        assert result["status"] == "ERROR"

    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_exception_caught(self, MockValidator, mock_pipeline):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.side_effect = RuntimeError("crash")
        result = _process_tenant("CRASH_TENANT")
        assert result["rows"] == -1
        assert "crash" in result["error"]
        assert result["tenant_id"] == "CRASH_TENANT"
        assert result["status"] == "ERROR"

    @patch("core.validate.TenantValidator")
    def test_validate_skip(self, MockValidator):
        """Se validate falha, tenant é pulado sem rodar pipeline."""
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=False, skipped=False, detail="Arquivos não encontrados"),
        ]
        result = _process_tenant("SKIP_TENANT")
        assert result["rows"] == 0
        assert result["status"] == "SKIP"
        assert "Validate falhou" in result["error"]

    @patch("core.validate.TenantValidator")
    def test_invalid_grant_in_validation_marks_skip(self, MockValidator):
        from core.validate import CheckResult
        MockValidator.return_value.run_all.return_value = [
            CheckResult("auth_health", False, "refresh token rejeitado", error_code="invalid_grant")
        ]
        result = _process_tenant("TENANT")
        assert result["status"] == "SKIP"
        assert result["error_code"] == "invalid_grant"

    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.master_nightly.get_db_engine", side_effect=RuntimeError("no test DB"))
    @patch("core.validate.TenantValidator")
    def test_invalid_grant_from_pipeline_details_marks_error(self, MockValidator, _engine, pipeline):
        from core.validate import CheckResult
        MockValidator.return_value.run_all.return_value = [CheckResult("auth_health", True, "ok")]
        pipeline.return_value = (-1, {"error": "refresh rejected", "error_code": "invalid_grant"}, [], [])
        result = _process_tenant("TENANT")
        assert result["status"] == "ERROR"
        assert result["error_code"] == "invalid_grant"
        assert result["error"] == "refresh rejected"

    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.master_nightly.get_db_engine", side_effect=RuntimeError("no test DB"))
    @patch("core.validate.TenantValidator")
    def test_invalid_grant_from_failed_job_marks_error(self, MockValidator, _engine, pipeline):
        from core.validate import CheckResult
        MockValidator.return_value.run_all.return_value = [CheckResult("auth_health", True, "ok")]
        pipeline.return_value = (0, [], [], [{"job": "api", "error": "refresh rejected", "error_code": "invalid_grant"}])
        result = _process_tenant("TENANT")
        assert result["status"] == "ERROR"
        assert result["error_code"] == "invalid_grant"

    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.master_nightly.get_db_engine", side_effect=RuntimeError("no test DB"))
    @patch("core.validate.TenantValidator")
    def test_uncaught_invalid_grant_keeps_code(self, MockValidator, _engine, pipeline):
        from core.errors.exceptions import InvalidGrantError
        from core.validate import CheckResult
        MockValidator.return_value.run_all.return_value = [CheckResult("auth_health", True, "ok")]
        pipeline.side_effect = InvalidGrantError("invalid_grant")
        result = _process_tenant("TENANT")
        assert result["status"] == "ERROR"
        assert result["error_code"] == "invalid_grant"


# ============================================================================
# 3. _format_gateway_status
# ============================================================================
class TestFormatGatewayStatus:
    """Testes para _format_gateway_status (funcao pura)."""

    def test_ok(self):
        assert _format_gateway_status("OK") == "✅ OK"

    def test_failed(self):
        assert _format_gateway_status("FAILED") == "❌ Falhou"

    def test_not_checked(self):
        assert _format_gateway_status("NOT_CHECKED") == "⏭️ Não verificado"

    def test_pending(self):
        assert _format_gateway_status("PENDING") == "⏳ Aguardando"

    def test_not_configured(self):
        assert _format_gateway_status("NOT_CONFIGURED") == "⚙️ Não configurado"

    def test_api_error(self):
        assert _format_gateway_status("API_ERROR") == "⚠️ Erro na API"

    def test_no_refresh_history(self):
        assert _format_gateway_status("NO_REFRESH_HISTORY") == "📭 Sem histórico"

    def test_no_refresh_today(self):
        assert _format_gateway_status("NO_REFRESH_TODAY") == "📭 Sem refresh hoje"

    def test_unknown_status(self):
        assert _format_gateway_status("XPTO") == "❓ XPTO"


# ============================================================================
# 4. _process_tenant — ExecutionLogger integration
# ============================================================================
class TestProcessTenantExecutionLogger:
    """Testes de integração do _process_tenant com ExecutionLogger."""

    @pytest.fixture(autouse=True)
    def mock_refresh(self):
        with patch(
            "core.master_nightly.refresh_after_successful_load",
            side_effect=lambda logger, execution_id, **kwargs: logger.update_gateway_status(execution_id, "OK"),
        ) as mocked:
            self.refresh_mock = mocked
            yield mocked

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_execution_logger_called(self, MockValidator, mock_pipeline, mock_engine, MockLogger):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (50, [("Job1", 25, 10)], ["sp_carga"], [])
        mock_logger = MockLogger.return_value
        mock_logger.start_execution.return_value = 1
        result = _process_tenant("TEST_TENANT")
        mock_logger.start_execution.assert_called_once_with("TEST_TENANT", "AUTOMATICA")
        mock_logger.finish_execution.assert_called_once()
        self.refresh_mock.assert_called_once_with(
            mock_logger, 1, reserve_future_slots=0, require_schedule_disabled=True
        )
        assert mock_logger.update_gateway_status.call_args_list == [
            call(1, "NOT_CHECKED"), call(1, "OK")
        ]
        assert result["gateway_status"] == "OK"

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_gateway_confirmed_after_refresh(self, MockValidator, mock_pipeline, mock_engine, MockLogger):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (50, [("Job1", 25, 10)], ["sp_carga"], [])
        mock_logger = MockLogger.return_value
        mock_logger.start_execution.return_value = 1
        result = _process_tenant("TENANT_GW")
        assert result["gateway_status"] == "OK"
        assert mock_logger.update_gateway_status.call_args_list == [
            call(1, "NOT_CHECKED"), call(1, "OK")
        ]

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_partial_status(self, MockValidator, mock_pipeline, mock_engine, MockLogger):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (
            100,
            [("Job1", 50, 25), ("Job2", 25, 0)],
            ["sp_carga"],
            [{"name": "Job3", "error": "timeout"}]
        )
        mock_logger = MockLogger.return_value
        mock_logger.start_execution.return_value = 1
        result = _process_tenant("TENANT_PARTIAL")
        assert result["status"] == "PARTIAL"
        assert result["gateway_status"] == "NOT_CHECKED"
        self.refresh_mock.assert_not_called()

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_config_json_reading(self, MockValidator, mock_pipeline, mock_engine, MockLogger):
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (50, [("Job1", 25, 10)], [], [])
        mock_logger = MockLogger.return_value
        mock_logger.start_execution.return_value = 1

        with patch("core.master_nightly.os.getenv", side_effect=lambda k: {"PBI_WORKSPACE_ID": "ws1", "PBI_DATASET_ID": "ds1"}.get(k)):
            result = _process_tenant("TENANT_CFG")

        assert result["gateway_status"] == "OK"

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_execution_logger_init_failure(self, MockValidator, mock_pipeline, mock_engine, MockLogger):
        """ExecutionLogger falha ao inicializar — pipeline continua."""
        mock_validator = MockValidator.return_value
        mock_validator.run_all.return_value = [
            Mock(name="env_files", passed=True, skipped=False),
        ]
        mock_pipeline.return_value = (50, [("Job1", 25, 10)], [], [])
        MockLogger.side_effect = RuntimeError("db down")
        result = _process_tenant("TENANT_NO_LOGGER")
        assert result["rows"] == 50
        assert result["status"] == "OK"
        assert result["gateway_status"] == "NOT_CHECKED"

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    @patch("core.master_nightly.run_tenant_pipeline")
    @patch("core.validate.TenantValidator")
    def test_refresh_failure_is_reported_without_changing_etl_result(
        self, MockValidator, mock_pipeline, mock_engine, MockLogger
    ):
        from core.powerbi.refresh import PowerBIRefreshError

        MockValidator.return_value.run_all.return_value = [Mock(passed=True, skipped=False)]
        mock_pipeline.return_value = (50, [("Job1", 50, 0)], ["dw"], [])
        MockLogger.return_value.start_execution.return_value = 1
        with patch(
            "core.master_nightly.refresh_after_successful_load",
            side_effect=PowerBIRefreshError("cota esgotada", gateway_status="NOT_CHECKED"),
        ):
            result = _process_tenant("TEST_TENANT")

        assert result["status"] == "OK"
        assert result["gateway_status"] == "NOT_CHECKED"
        assert result["refresh_error"] == "cota esgotada"


# ============================================================================
# 5. _find_execution_id
# ============================================================================
class TestFindExecutionId:
    """Testes para _find_execution_id."""

    def test_returns_id(self):
        from sqlalchemy import create_engine, text
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE tbInfra_LogCargaExecucao (
                    IdLogExecucao INTEGER PRIMARY KEY AUTOINCREMENT,
                    IdCliente TEXT,
                    DataInicio DATETIME
                )
            """))
            today = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                text("INSERT INTO tbInfra_LogCargaExecucao (IdCliente, DataInicio) VALUES (:t, :d)"),
                {"t": "TENANT_A", "d": today}
            )
        exec_id = _find_execution_id(engine, "TENANT_A")
        assert exec_id is not None
        assert exec_id > 0

    def test_returns_none_when_not_found(self):
        from sqlalchemy import create_engine, text
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE tbInfra_LogCargaExecucao (
                    IdLogExecucao INTEGER PRIMARY KEY AUTOINCREMENT,
                    IdCliente TEXT,
                    DataInicio DATETIME
                )
            """))
        exec_id = _find_execution_id(engine, "NONEXISTENT")
        assert exec_id is None

    def test_returns_latest_for_tenant(self):
        from sqlalchemy import create_engine, text
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE tbInfra_LogCargaExecucao (
                    IdLogExecucao INTEGER PRIMARY KEY AUTOINCREMENT,
                    IdCliente TEXT,
                    DataInicio DATETIME
                )
            """))
            today = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                text("INSERT INTO tbInfra_LogCargaExecucao (IdCliente, DataInicio) VALUES (:t, :d)"),
                {"t": "TENANT_X", "d": today}
            )
            conn.execute(
                text("INSERT INTO tbInfra_LogCargaExecucao (IdCliente, DataInicio) VALUES (:t, :d)"),
                {"t": "TENANT_X", "d": today}
            )
        exec_id = _find_execution_id(engine, "TENANT_X")
        assert exec_id == 2


# ============================================================================
# 6. _recheck_gateways
# ============================================================================
class TestRecheckGateways:
    """Testes para _recheck_gateways."""

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    def test_updates_gateway_status(self, mock_engine, MockLogger):
        mock_logger = MockLogger.return_value
        mock_logger.check_gateway_status.return_value = "OK"
        results = [
            {"tenant_id": "TENANT_A", "gateway_status": "NOT_CHECKED"},
            {"tenant_id": "TENANT_B", "gateway_status": "NOT_CONFIGURED"},
        ]
        with patch("core.master_nightly._find_execution_id", return_value=1):
            with patch("core.master_nightly.Path.exists", return_value=False):
                updated = _recheck_gateways(results)
        assert updated[0]["gateway_status"] == "OK"
        assert updated[1]["gateway_status"] == "OK"

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    def test_skipped_pipeline_still_checks_gateway_without_updating_old_log(self, mock_engine, MockLogger):
        MockLogger.return_value.check_gateway_status.return_value = "OK"
        with patch("core.master_nightly._find_execution_id") as find_id:
            with patch("core.master_nightly.Path.exists", return_value=False):
                results = _recheck_gateways([{"tenant_id": "TENANT", "status": "SKIP", "gateway_status": "NOT_CHECKED"}])
        assert results[0]["gateway_status"] == "OK"
        find_id.assert_not_called()
        MockLogger.return_value.update_gateway_status.assert_not_called()

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    def test_handles_exception(self, mock_engine, MockLogger):
        mock_logger = MockLogger.return_value
        mock_logger.check_gateway_status.side_effect = RuntimeError("api down")
        results = [
            {"tenant_id": "TENANT_ERR", "gateway_status": "NOT_CHECKED"},
        ]
        with patch("core.master_nightly.Path.exists", return_value=False):
            updated = _recheck_gateways(results)
        assert updated[0]["gateway_status"] == "API_ERROR"

    @patch("core.master_nightly.ExecutionLogger")
    @patch("core.master_nightly.get_db_engine")
    def test_reads_powerbi_config(self, mock_engine, MockLogger):
        mock_logger = MockLogger.return_value
        mock_logger.check_gateway_status.return_value = "OK"
        results = [
            {"tenant_id": "TENANT_CFG", "gateway_status": "NOT_CHECKED"},
        ]
        fake_config = {"powerbi": {"workspace_id": "ws1", "dataset_id": "ds1"}}
        m = mock_open(read_data=json.dumps(fake_config))
        with patch("builtins.open", m):
            with patch("core.master_nightly.Path.exists", return_value=True):
                with patch("core.master_nightly._find_execution_id", return_value=42):
                    with patch("core.master_nightly.os.getenv", side_effect=lambda k: {"PBI_WORKSPACE_ID": "ws1", "PBI_DATASET_ID": "ds1"}.get(k)):
                        updated = _recheck_gateways(results)
        mock_logger.check_gateway_status.assert_called_once_with({"workspace_id": "ws1", "dataset_id": "ds1"})
        mock_logger.update_gateway_status.assert_called_once_with(42, "OK")


# ============================================================================
# 7. _wait_until_2230
# ============================================================================
class TestWaitUntil2230:
    """Testes para _wait_until_2230."""

    @patch("core.master_nightly.time.sleep")
    @patch("core.master_nightly.datetime")
    def test_sleeps_until_2230(self, MockDatetime, mock_sleep):
        # Simula 19:00
        mock_now = datetime(2026, 7, 27, 19, 0, 0)
        MockDatetime.now.return_value = mock_now
        MockDatetime.side_effect = lambda *a, **kw: datetime(*a, **kw)
        _wait_until_2230()
        mock_sleep.assert_called_once()
        slept = mock_sleep.call_args[0][0]
        # 3h30m = 12600s
        assert slept == pytest.approx(12600, abs=60)

    @patch("core.master_nightly.time.sleep")
    @patch("core.master_nightly.datetime")
    def test_no_sleep_after_2230(self, MockDatetime, mock_sleep):
        # Simula 23:00
        mock_now = datetime(2026, 7, 27, 23, 0, 0)
        MockDatetime.now.return_value = mock_now
        MockDatetime.side_effect = lambda *a, **kw: datetime(*a, **kw)
        _wait_until_2230()
        mock_sleep.assert_not_called()


def test_nightly_alerts_once_for_global_secret_even_when_etl_skipped():
    from core.master_nightly import run_nightly_batch

    result = {"tenant_id": "TENANT", "rows": 0, "details": {}, "proc_names": [],
              "failed_jobs": [], "error": "auth skipped", "duration": 1,
              "status": "SKIP", "gateway_status": "NOT_CHECKED"}
    future = Mock()
    future.result.return_value = result
    with (
        patch("core.master_nightly.cleanup_old_logs", return_value=0),
        patch("core.master_nightly.get_target_tenants", return_value=["TENANT"]),
        patch("core.master_nightly.ProcessPoolExecutor") as pool,
        patch("core.master_nightly.as_completed", return_value=[future]),
        patch("core.master_nightly._wait_until_2230"),
        patch("core.master_nightly._recheck_gateways", side_effect=lambda results: results),
        patch("core.master_nightly.check_pbi_secret_expiry", return_value=("EXPIRING", "⚠️ Expira em 7 dias")) as check,
        patch("core.master_nightly.send_telegram_text") as send,
    ):
        pool.return_value.__enter__.return_value.submit.return_value = future
        run_nightly_batch()

    check.assert_called_once()
    assert send.call_count == 2
    send.assert_any_call("⚠️ Expira em 7 dias", parse_mode=None)


def test_final_report_distinguishes_etl_success_from_refresh_failure():
    from core.master_nightly import run_nightly_batch

    future = Mock()
    future.result.return_value = {
        "tenant_id": "TENANT", "rows": 10, "details": [("job", 10, 0)],
        "proc_names": ["dw"], "failed_jobs": [], "error": None,
        "duration": 1, "status": "OK", "gateway_status": "NOT_CHECKED",
        "refresh_error": "agendamento ainda ativo",
    }
    with (
        patch("core.master_nightly.cleanup_old_logs", return_value=0),
        patch("core.master_nightly.get_target_tenants", return_value=["TENANT"]),
        patch("core.master_nightly.ProcessPoolExecutor") as pool,
        patch("core.master_nightly.as_completed", return_value=[future]),
        patch("core.master_nightly.check_pbi_secret_expiry", return_value=("OK", "")),
        patch("core.master_nightly.send_telegram_text") as send,
    ):
        pool.return_value.__enter__.return_value.submit.return_value = future
        run_nightly_batch()

    message = send.call_args.args[0]
    assert "ETL OK: 1" in message
    assert "Refresh falhou: 1" in message
    assert "agendamento ainda ativo" in message


def test_invalid_grant_alert_precedes_final_report_without_wait():
    from core.master_nightly import run_nightly_batch

    results = [
        {"tenant_id": "BROKEN", "rows": 0, "details": {}, "proc_names": [],
         "failed_jobs": [], "error": "refresh rejected", "error_code": "invalid_grant",
         "duration": 1, "status": "SKIP", "gateway_status": "NOT_CHECKED"},
        {"tenant_id": "BROKEN", "rows": 0, "details": {}, "proc_names": [],
         "failed_jobs": [], "error": "refresh rejected", "error_code": "invalid_grant",
         "duration": 1, "status": "SKIP", "gateway_status": "NOT_CHECKED"},
        {"tenant_id": "HEALTHY", "rows": 1, "details": [], "proc_names": [],
         "failed_jobs": [], "error": None, "duration": 1,
         "status": "OK", "gateway_status": "NOT_CHECKED"},
    ]
    futures = [Mock(), Mock(), Mock()]
    for future, result in zip(futures, results):
        future.result.return_value = result
    events = []

    def send(message, *, parse_mode=None):
        events.append(("send", message, parse_mode))
        return True

    with (
        patch("core.master_nightly.cleanup_old_logs", return_value=0),
        patch("core.master_nightly.get_target_tenants", return_value=["BROKEN", "BROKEN", "HEALTHY"]),
        patch("core.master_nightly.ProcessPoolExecutor") as pool,
        patch("core.master_nightly.as_completed", return_value=futures),
        patch("core.master_nightly._wait_until_2230", side_effect=lambda: events.append(("wait",))) as wait,
        patch("core.master_nightly._recheck_gateways", side_effect=lambda items: items),
        patch("core.master_nightly.check_pbi_secret_expiry", return_value=("OK", "")),
        patch("core.master_nightly.send_telegram_text", side_effect=send),
    ):
        pool.return_value.__enter__.return_value.submit.side_effect = futures
        run_nightly_batch()

    assert [event[0] for event in events] == ["send", "send"]
    wait.assert_not_called()
    assert "BROKEN" in events[0][1]
    assert "invalid_grant" in events[0][1]
    assert events[0][2] is None
    assert "Ação pendente" in events[1][1]
    assert "Pulados: 2" in events[1][1]
    assert "ETL falhou: 0" in events[1][1]


def test_invalid_grant_telegram_failure_does_not_stop_final_report():
    from core.master_nightly import run_nightly_batch

    future = Mock()
    future.result.return_value = {
        "tenant_id": "BROKEN", "rows": 0, "details": {}, "proc_names": [],
        "failed_jobs": [], "error": "refresh rejected", "error_code": "invalid_grant",
        "duration": 1, "status": "SKIP", "gateway_status": "NOT_CHECKED",
    }
    messages = []

    def send(message, *, parse_mode=None):
        messages.append(parse_mode)
        if parse_mode is None:
            raise RuntimeError("Telegram unavailable")
        return True

    with (
        patch("core.master_nightly.cleanup_old_logs", return_value=0),
        patch("core.master_nightly.get_target_tenants", return_value=["BROKEN"]),
        patch("core.master_nightly.ProcessPoolExecutor") as pool,
        patch("core.master_nightly.as_completed", return_value=[future]),
        patch("core.master_nightly._wait_until_2230"),
        patch("core.master_nightly._recheck_gateways", side_effect=lambda items: items),
        patch("core.master_nightly.check_pbi_secret_expiry", return_value=("OK", "")),
        patch("core.master_nightly.send_telegram_text", side_effect=send),
    ):
        pool.return_value.__enter__.return_value.submit.return_value = future
        run_nightly_batch()

    assert messages == [None, "Markdown"]


def test_pipeline_auth_precheck_preserves_invalid_grant_code():
    from types import SimpleNamespace
    from core.errors.exceptions import InvalidGrantError
    from core.main import run_tenant_pipeline

    jobs_module = SimpleNamespace(
        JOBS=[SimpleNamespace(name="API", auth={"kind": "oauth2_generic"})], PROCS=[]
    )
    mappings_module = SimpleNamespace(MAPPINGS={})
    client = Mock()
    client.check_health.side_effect = InvalidGrantError("invalid_grant")
    with (
        patch("core.main.load_tenant_env_sandbox", return_value=(lambda: None, True)),
        patch("core.main.setup_tenant_logger", return_value=None),
        patch("core.main.create_auth_client", return_value=client),
        patch("core.main.observer"),
        patch("core.main.importlib") as imports,
    ):
        imports.import_module.side_effect = [jobs_module, mappings_module]
        rows, details, _, _ = run_tenant_pipeline("TENANT")

    assert rows == -1
    assert details["error_code"] == "invalid_grant"
