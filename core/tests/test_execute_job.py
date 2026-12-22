"""
test_execute_job.py — Testes unitários para _execute_single_job().

Esta função encapsula o ciclo de vida completo de um job de ETL:
1. Salva valores originais do job_spec
2. Pré-processa configuração (full_load/incremental)
3. Cria adapter via factory
4. Modo export/preview (se aplicável)
5. Executa ETL com retry e tratamento de erros
6. Restaura valores originais (finally)

Cobertura de branches:
- Sucesso na 1ª tentativa
- Retry com JobAtomicError → sucesso na 2ª
- Esgota retries + continue_on_atomic=True/False
- AuthenticationError → should_raise=True
- DataMatError → should_raise=False
- Export/preview → return prematuro
- Adapter creation failure → outer except
- Finally sempre restaura defaults
"""
import pytest
from unittest.mock import Mock, patch, MagicMock
import time

from core.main import _execute_single_job
from core.errors.exceptions import (
    JobAtomicError, AuthenticationError, DataMatError, ConfigurationError, InvalidGrantError
)
from core.models import Job


# ============================================================================
# 1. Sucesso
# ============================================================================
class TestExecuteJobSuccess:
    """Testes do caminho de sucesso."""

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_success_first_attempt(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """Sucesso na 1ª tentativa → retorna result_tuple, should_raise=False."""
        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job,
            datamat=mock_datamat,
            mapping_spec=None,
            effective_limit=0,
            preview=False,
            export=False,
            tenant_id="TEST",
            log_instance=mock_log,
            max_retries=1,
            retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is not None
        assert result_tuple[0] == "Test Job"
        assert result_tuple[1] == 10  # inserted
        assert result_tuple[2] == 5   # updated
        assert failed_job is None
        assert should_raise is False
        assert rows == 15  # 10 + 5

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_rows_counted_correctly(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """rows_added = inserted + updated do result_tuple."""
        mock_datamat.run_etl_job.return_value = ("Test Job", 100, 50, 10)

        _, _, _, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        assert rows == 150  # 100 + 50 (deletes não contam)


# ============================================================================
# 2. Retry com JobAtomicError
# ============================================================================
class TestExecuteJobRetry:
    """Testes de retry com erro atômico."""

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_retry_on_atomic_error(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """JobAtomicError na 1ª tentativa → retry → sucesso na 2ª."""
        # 1ª chamada: falha, 2ª: sucesso
        mock_datamat.run_etl_job.side_effect = [
            JobAtomicError("Duplicate key"),
            ("Test Job", 10, 5, 0)
        ]

        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=2, retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is not None
        assert failed_job is None
        assert should_raise is False
        assert mock_datamat.run_etl_job.call_count == 2

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_exhaust_retries_continue_true(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """Esgota retries + continue_on_atomic=True → should_raise=False."""
        mock_datamat.run_etl_job.side_effect = JobAtomicError("Duplicate key")

        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=2, retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is None
        assert failed_job is not None
        assert failed_job["attempts"] == 3  # max_retries + 1
        assert should_raise is False

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_exhaust_retries_continue_false(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """Esgota retries + continue_on_atomic=False → should_raise=True."""
        mock_datamat.run_etl_job.side_effect = JobAtomicError("Duplicate key")

        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=False
        )

        assert result_tuple is None
        assert failed_job is not None
        assert should_raise is True


# ============================================================================
# 3. AuthenticationError
# ============================================================================
class TestExecuteJobAuthError:
    """Testes de erro de autenticação."""

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_auth_error_always_raises(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """AuthenticationError → should_raise=True, sem retry."""
        mock_datamat.run_etl_job.side_effect = AuthenticationError("Token expired")

        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=3, retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is None
        assert failed_job is not None
        assert should_raise is True
        # AuthenticationError não faz retry
        assert mock_datamat.run_etl_job.call_count == 1

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_invalid_grant_keeps_typed_code(self, mock_adapter, mock_job, mock_datamat, mock_log):
        mock_datamat.run_etl_job.side_effect = InvalidGrantError("invalid_grant")
        _, failed_job, should_raise, _ = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=3, retry_delay=0,
            continue_on_atomic=True,
        )
        assert should_raise is True
        assert failed_job["error_code"] == "invalid_grant"
        assert mock_datamat.run_etl_job.call_count == 1


# ============================================================================
# 4. Erro genérico (DataMatError)
# ============================================================================
class TestExecuteJobGenericError:
    """Testes de erro genérico."""

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_generic_error_no_retry(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """DataMatError → should_raise=False, logged, sem retry."""
        mock_datamat.run_etl_job.side_effect = DataMatError("Extract failed")

        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=3, retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is None
        assert failed_job is not None
        assert should_raise is False
        # DataMatError não faz retry
        assert mock_datamat.run_etl_job.call_count == 1
        # Verifica que log_etl_error foi chamado
        mock_datamat.log_etl_error.assert_called_once()


# ============================================================================
# 5. Export e Preview
# ============================================================================
class TestExecuteJobModes:
    """Testes dos modos export e preview."""

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_export_mode(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """export=True → chama export_job_to_excel, retorna cedo."""
        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=True, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is None
        assert failed_job is None
        assert should_raise is False
        assert rows == 0
        mock_datamat.export_job_to_excel.assert_called_once()
        # run_etl_job NÃO deve ser chamado em modo export
        mock_datamat.run_etl_job.assert_not_called()

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_preview_mode(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """preview=True → chama run_etl_job_extract_only, retorna cedo."""
        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=10, preview=True, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        assert result_tuple is None
        assert failed_job is None
        assert should_raise is False
        assert rows == 0
        mock_datamat.run_etl_job_extract_only.assert_called_once()
        # run_etl_job NÃO deve ser chamado em modo preview
        mock_datamat.run_etl_job.assert_not_called()


# ============================================================================
# 6. Falha na criação do adapter
# ============================================================================
class TestExecuteJobAdapterFailure:
    """Testes quando a criação do adapter falha."""

    def test_adapter_creation_failure(self, mock_job, mock_datamat, mock_log):
        """get_job_adapter raise → outer except, attempts=0."""
        with patch('core.main.get_job_adapter', side_effect=ConfigurationError("Invalid config")):
            result_tuple, failed_job, should_raise, rows = _execute_single_job(
                job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
                effective_limit=0, preview=False, export=False, tenant_id="TEST",
                log_instance=mock_log, max_retries=1, retry_delay=0,
                continue_on_atomic=True
            )

        assert result_tuple is None
        assert failed_job is not None
        assert failed_job["attempts"] == 0
        assert should_raise is False


# ============================================================================
# 7. Finally / Restore
# ============================================================================
class TestExecuteJobFinally:
    """Testes de restauração no finally."""

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_finally_restores_defaults(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """_restore_job_defaults é sempre chamado no finally."""
        # Configura valores originais e modifica
        mock_job._original_delete_insert = False
        mock_job._original_params = None
        mock_job.delete_insert = True
        mock_job.params = {"modified": True}

        _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        # Após execução, valores devem ser restaurados
        assert mock_job.delete_insert is False
        assert mock_job.params is None

    @patch('core.main.get_job_adapter', return_value=Mock())
    def test_original_values_not_overwritten(self, mock_adapter, mock_job, mock_datamat, mock_log):
        """Segunda chamada não sobrescreve _original_* já existentes."""
        # Primeira chamada: salva original
        mock_job._original_delete_insert = False
        mock_job.delete_insert = True

        _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        # delete_insert foi restaurado para False (original)
        assert mock_job.delete_insert is False

        # Segunda chamada: _original_delete_insert NÃO deve ser sobrescrito
        mock_job.delete_insert = True
        _execute_single_job(
            job_spec=mock_job, datamat=mock_datamat, mapping_spec=None,
            effective_limit=0, preview=False, export=False, tenant_id="TEST",
            log_instance=mock_log, max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        # Original continua False (não foi sobrescrito com True)
        assert mock_job._original_delete_insert is False
