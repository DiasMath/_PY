"""
Testes unitários para core.execution_logger.ExecutionLogger.

Cobre: __init__, _get_full_table_name, start_execution, finish_execution,
       update_gateway_status, get_last_successful_execution,
       check_gateway_status, _get_pbi_token.
"""
import os
import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timedelta
from sqlalchemy import create_engine, text

from core.execution_logger import ExecutionLogger


# ============================================================================
# Helpers
# ============================================================================
def _make_engine():
    """Cria engine SQLite in-memory para testes."""
    return create_engine("sqlite:///:memory:")


def _setup_table(engine):
    """Cria a tabela tbInfra_LogCargaExecucao no SQLite."""
    ddl = """
    CREATE TABLE tbInfra_LogCargaExecucao (
        IdLogExecucao INTEGER PRIMARY KEY AUTOINCREMENT,
        IdCliente TEXT,
        DataInicio DATETIME,
        IdTempoInicio INTEGER,
        DataFim DATETIME,
        IdTempoFim INTEGER,
        DuracaoSegundos INTEGER,
        StatusExecucao TEXT,
        OrigemExecucao TEXT NOT NULL DEFAULT 'AUTOMATICA',
        StatusGateway TEXT,
        QtdJobsExecutados INTEGER,
        QtdJobsSucesso INTEGER,
        QtdJobsFalha INTEGER,
        QtdProceduresExecutadas INTEGER,
        MensagemRetorno TEXT,
        IdTempoRegistro INTEGER
    )
    """
    with engine.begin() as conn:
        conn.execute(text(ddl))


def _insert_execution(engine, tenant="TEST", status="RUNNING"):
    """Insere um registro de execução e retorna o ID."""
    _setup_table(engine)
    now = datetime.now()
    id_tempo = int(now.strftime("%Y%m%d"))
    data_inicio = now.strftime("%Y-%m-%d %H:%M:%S")
    with engine.begin() as conn:
        result = conn.execute(
            text("INSERT INTO tbInfra_LogCargaExecucao (IdCliente, DataInicio, IdTempoInicio, IdTempoRegistro, StatusExecucao) VALUES (:t, :d, :ti, :tr, :s)"),
            {"t": tenant, "d": data_inicio, "ti": id_tempo, "tr": id_tempo, "s": status}
        )
        return result.lastrowid


# ============================================================================
# 1. __init__
# ============================================================================
class TestExecutionLoggerInit:
    def test_engine_required(self):
        with pytest.raises(ValueError, match="obrigatório"):
            ExecutionLogger(None)

    def test_valid_engine(self):
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger.engine is engine
        assert logger._table_name == "tbInfra_LogCargaExecucao"
        assert logger._error_table == "tbInfra_LogCargaErros"

    def test_env_overrides(self, monkeypatch):
        monkeypatch.setenv("ETL_EXECUTION_LOG_TABLE", "CustomTable")
        monkeypatch.setenv("ETL_LOG_TABLE", "CustomErrorTable")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger._table_name == "CustomTable"
        assert logger._error_table == "CustomErrorTable"


# ============================================================================
# 2. _get_full_table_name
# ============================================================================
class TestGetFullTableName:
    def test_with_db_name(self, monkeypatch):
        monkeypatch.setenv("DB_DW_NAME", "my_database")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger._get_full_table_name() == "my_database.tbInfra_LogCargaExecucao"

    def test_without_db_name(self, monkeypatch):
        monkeypatch.delenv("DB_DW_NAME", raising=False)
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger._get_full_table_name() == "tbInfra_LogCargaExecucao"

    def test_custom_table(self, monkeypatch):
        monkeypatch.delenv("DB_DW_NAME", raising=False)
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger._get_full_table_name("CustomTable") == "CustomTable"


# ============================================================================
# 3. start_execution
# ============================================================================
class TestStartExecution:
    def test_returns_id(self):
        engine = _make_engine()
        _setup_table(engine)
        logger = ExecutionLogger(engine)
        exec_id = logger.start_execution("LOJAJUNTOS")
        assert exec_id is not None
        assert exec_id > 0

    def test_sql_called_with_correct_tenant(self):
        engine = _make_engine()
        _setup_table(engine)
        logger = ExecutionLogger(engine)
        exec_id = logger.start_execution("TENANT_X")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT IdCliente, StatusExecucao FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] == "TENANT_X"
            assert row[1] == "RUNNING"

    def test_id_tempo_inicio_and_registro(self):
        engine = _make_engine()
        _setup_table(engine)
        logger = ExecutionLogger(engine)
        exec_id = logger.start_execution("TENANT_X")
        today = int(datetime.now().strftime("%Y%m%d"))
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT IdTempoInicio, IdTempoRegistro FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] == today
            assert row[1] == today

    def test_execution_origin(self):
        engine = _make_engine()
        _setup_table(engine)
        logger = ExecutionLogger(engine)
        automatic_id = logger.start_execution("TENANT_X")
        manual_id = logger.start_execution("TENANT_X", "MANUAL")
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT IdLogExecucao, OrigemExecucao FROM tbInfra_LogCargaExecucao ORDER BY IdLogExecucao")
            ).fetchall()
        assert rows == [(automatic_id, "AUTOMATICA"), (manual_id, "MANUAL")]

    def test_rejects_invalid_origin(self):
        logger = ExecutionLogger(_make_engine())
        with pytest.raises(ValueError, match="Origem"):
            logger.start_execution("TENANT_X", "OUTRA")


# ============================================================================
# 4. finish_execution
# ============================================================================
class TestFinishExecution:
    def test_update_with_metrics(self):
        engine = _make_engine()
        exec_id = _insert_execution(engine)
        logger = ExecutionLogger(engine)
        metrics = {
            "qtd_jobs_executados": 5,
            "qtd_jobs_sucesso": 4,
            "qtd_jobs_falha": 1,
            "qtd_procedures_executadas": 2,
            "mensagem": "1 job falhou",
        }
        logger.finish_execution(exec_id, "PARTIAL", metrics)
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT StatusExecucao, QtdJobsExecutados, MensagemRetorno FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] == "PARTIAL"
            assert row[1] == 5
            assert row[2] == "1 job falhou"

    def test_update_without_metrics(self):
        engine = _make_engine()
        exec_id = _insert_execution(engine)
        logger = ExecutionLogger(engine)
        logger.finish_execution(exec_id, "OK")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT StatusExecucao, QtdJobsExecutados FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] == "OK"
            assert row[1] == 0

    def test_duration_calculation(self):
        engine = _make_engine()
        exec_id = _insert_execution(engine)
        logger = ExecutionLogger(engine)
        logger.finish_execution(exec_id, "OK")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT DuracaoSegundos FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] >= 0

    def test_missing_execution_id(self):
        engine = _make_engine()
        _setup_table(engine)
        logger = ExecutionLogger(engine)
        # Não levanta exceção, apenas não atualiza nada
        logger.finish_execution(99999, "OK")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT COUNT(*) FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = 99999")
            ).fetchone()
            assert row[0] == 0

    def test_id_tempo_fim(self):
        engine = _make_engine()
        exec_id = _insert_execution(engine)
        logger = ExecutionLogger(engine)
        logger.finish_execution(exec_id, "OK")
        today = int(datetime.now().strftime("%Y%m%d"))
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT IdTempoFim FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] == today


# ============================================================================
# 5. update_gateway_status
# ============================================================================
class TestUpdateGatewayStatus:
    def test_update_called(self):
        engine = _make_engine()
        exec_id = _insert_execution(engine)
        logger = ExecutionLogger(engine)
        logger.update_gateway_status(exec_id, "OK")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT StatusGateway FROM tbInfra_LogCargaExecucao WHERE IdLogExecucao = :id"),
                {"id": exec_id}
            ).fetchone()
            assert row[0] == "OK"


# ============================================================================
# 6. get_last_successful_execution
# ============================================================================
class TestGetLastSuccessfulExecution:
    def test_returns_datetime(self):
        engine = _make_engine()
        _setup_table(engine)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO tbInfra_LogCargaExecucao (IdCliente, DataInicio, DataFim, StatusExecucao) VALUES (:t, :d, :f, 'OK')"),
                {"t": "TENANT_A", "d": now, "f": now}
            )
        logger = ExecutionLogger(engine)
        result = logger.get_last_successful_execution("TENANT_A")
        assert result is not None

    def test_returns_none(self):
        engine = _make_engine()
        _setup_table(engine)
        logger = ExecutionLogger(engine)
        result = logger.get_last_successful_execution("NONEXISTENT")
        assert result is None

    def test_returns_none_for_error_status(self):
        engine = _make_engine()
        _setup_table(engine)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO tbInfra_LogCargaExecucao (IdCliente, DataInicio, DataFim, StatusExecucao) VALUES (:t, :d, :f, 'ERROR')"),
                {"t": "TENANT_B", "d": now, "f": now}
            )
        logger = ExecutionLogger(engine)
        result = logger.get_last_successful_execution("TENANT_B")
        assert result is None


# ============================================================================
# 7. check_gateway_status
# ============================================================================
class TestCheckGatewayStatus:
    def test_not_configured_no_config(self, monkeypatch):
        monkeypatch.delenv("PBI_CLIENT_ID", raising=False)
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger.check_gateway_status(None) == "NOT_CONFIGURED"

    def test_not_configured_missing_ids(self, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        assert logger.check_gateway_status({}) == "NOT_CONFIGURED"

    def test_not_configured_no_env(self, monkeypatch):
        monkeypatch.delenv("PBI_CLIENT_ID", raising=False)
        monkeypatch.delenv("PBI_CLIENT_SECRET", raising=False)
        monkeypatch.delenv("PBI_TENANT_ID", raising=False)
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "NOT_CONFIGURED"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_ok_completed(self, mock_token, mock_session, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"value": [{"status": "Completed"}]}
        mock_session.return_value.get.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "OK"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_old_completed_refresh_is_not_today_ok(self, mock_token, mock_session, monkeypatch):
        from datetime import datetime, timedelta, timezone
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        yesterday = datetime.now(timezone.utc).astimezone() - timedelta(days=2)
        mock_resp = Mock(status_code=200)
        mock_resp.json.return_value = {"value": [{"status": "Completed", "startTime": yesterday.isoformat()}]}
        mock_session.return_value.get.return_value = mock_resp
        logger = ExecutionLogger(_make_engine())
        assert logger.check_gateway_status({"workspace_id": "ws", "dataset_id": "ds"}) == "NO_REFRESH_TODAY"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_failed_status(self, mock_token, mock_session, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"value": [{"status": "Failed"}]}
        mock_session.return_value.get.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "FAILED"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_disabled_status(self, mock_token, mock_session, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"value": [{"status": "Disabled"}]}
        mock_session.return_value.get.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "FAILED"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_unknown_status(self, mock_token, mock_session, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"value": [{"status": "Unknown"}]}
        mock_session.return_value.get.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "STATUS_UNKNOWN"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_no_refresh_history(self, mock_token, mock_session, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"value": []}
        mock_session.return_value.get.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "NO_REFRESH_HISTORY"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_api_error_http(self, mock_token, mock_session, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_resp = Mock()
        mock_resp.status_code = 500
        mock_session.return_value.get.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "API_ERROR"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_api_error_timeout(self, mock_token, mock_session, monkeypatch):
        import requests as req
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_session.return_value.get.side_effect = req.exceptions.Timeout("timeout")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "API_ERROR"

    @patch.object(ExecutionLogger, "_create_session")
    @patch.object(ExecutionLogger, "_get_pbi_token", return_value="fake_token")
    def test_api_error_connection(self, mock_token, mock_session, monkeypatch):
        import requests as req
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        mock_session.return_value.get.side_effect = req.exceptions.ConnectionError("conn error")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "API_ERROR"

    @patch.object(ExecutionLogger, "_get_pbi_token", return_value=None)
    def test_token_failure(self, mock_token, monkeypatch):
        monkeypatch.setenv("PBI_CLIENT_ID", "id")
        monkeypatch.setenv("PBI_CLIENT_SECRET", "secret")
        monkeypatch.setenv("PBI_TENANT_ID", "tenant")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {"workspace_id": "ws1", "dataset_id": "ds1"}
        assert logger.check_gateway_status(config) == "API_ERROR"


# ============================================================================
# 8. _get_pbi_token
# ============================================================================
class TestGetPbiToken:
    @patch.object(ExecutionLogger, "_create_session")
    def test_success(self, mock_session):
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"access_token": "my_token_123"}
        mock_session.return_value.post.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        token = logger._get_pbi_token("client_id", "secret", "tenant_id")
        assert token == "my_token_123"

    @patch.object(ExecutionLogger, "_create_session")
    def test_failure_returns_none(self, mock_session):
        mock_resp = Mock()
        mock_resp.status_code = 401
        mock_session.return_value.post.return_value = mock_resp
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        token = logger._get_pbi_token("client_id", "secret", "tenant_id")
        assert token is None

    @patch.object(ExecutionLogger, "_create_session")
    def test_token_failure_logs_code_without_secret_or_description(self, mock_session, caplog):
        mock_resp = Mock(status_code=400)
        mock_resp.json.return_value = {
            "error": "unauthorized_client", "error_codes": [700016],
            "error_description": "contains sensitive details"
        }
        mock_session.return_value.post.return_value = mock_resp
        logger = ExecutionLogger(_make_engine())
        assert logger._get_pbi_token("id", "secret", "tenant") is None
        assert "700016" in caplog.text
        assert "sensitive details" not in caplog.text
        assert "secret" not in caplog.text

    @patch.object(ExecutionLogger, "_create_session")
    def test_exception_returns_none(self, mock_session):
        mock_session.return_value.post.side_effect = Exception("connection failed")
        engine = _make_engine()
        logger = ExecutionLogger(engine)
        token = logger._get_pbi_token("client_id", "secret", "tenant_id")
        assert token is None


# ============================================================================
# 9. Testes de Integração (reais, requerem credenciais)
# ============================================================================
@pytest.mark.integration
class TestGatewayIntegration:
    """Testes de integração com Power BI Gateway (reais)."""

    def test_check_gateway_real(self):
        """Testa conexão real com API do Power BI."""
        from dotenv import load_dotenv
        load_dotenv()

        if not os.getenv("PBI_CLIENT_ID"):
            pytest.skip("PBI_CLIENT_ID não configurado no .env")

        engine = _make_engine()
        logger = ExecutionLogger(engine)
        config = {
            "workspace_id": "af4af8bb-9e76-49bc-b09e-74c7606348c9",
            "dataset_id": "e4af8c23-8803-439d-a354-72b628e4e04a"
        }
        status = logger.check_gateway_status(config)
        assert status in ("OK", "FAILED", "NO_REFRESH_HISTORY", "NO_REFRESH_TODAY", "STATUS_UNKNOWN", "STATUS_SOMETHING")

    def test_check_gateway_returns_token(self):
        """Testa se consegue obter token real do Azure AD."""
        from dotenv import load_dotenv
        load_dotenv()

        if not os.getenv("PBI_CLIENT_ID"):
            pytest.skip("PBI_CLIENT_ID não configurado no .env")

        engine = _make_engine()
        logger = ExecutionLogger(engine)
        token = logger._get_pbi_token(
            os.getenv("PBI_CLIENT_ID"),
            os.getenv("PBI_CLIENT_SECRET"),
            os.getenv("PBI_TENANT_ID")
        )
        assert token is not None
        assert len(token) > 50
