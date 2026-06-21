"""
test_env.py — Testes unitários para load_tenant_env_sandbox(), setup_tenant_logger(), cleanup_old_logs().

Cobertura de branches:
- Sandbox: success, failure, cleanup em sucesso/erro
- Logger: criação, adição ao root, configuração de tamanho
- Cleanup: delete expired, keep recent, count, dir not exists
"""
import pytest
import logging
import os
import time
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock

from core.env import load_tenant_env_sandbox, setup_tenant_logger, cleanup_old_logs


# ============================================================================
# 1. load_tenant_env_sandbox()
# ============================================================================
class TestLoadTenantEnvSandbox:
    """Testes de isolamento de ambiente por tenant."""

    @patch('core.env.load_tenant_env', return_value=True)
    def test_sandbox_success_restores_env(self, mock_load):
        """Cleanup restaura os.environ ao estado anterior."""
        original_env = os.environ.copy()

        cleanup, success = load_tenant_env_sandbox("TEST_TENANT")
        assert success is True

        # Simula variável adicionada DEPOIS do snapshot
        os.environ["TENANT_VAR"] = "should_be_removed"

        cleanup()
        assert "TENANT_VAR" not in os.environ
        for key in original_env:
            assert key in os.environ

        os.environ.clear()
        os.environ.update(original_env)

    @patch('core.env.load_tenant_env', return_value=False)
    def test_sandbox_failure_returns_false(self, mock_load):
        """load_tenant_env retorna False → sandbox retorna (cleanup, False)."""
        original_env = os.environ.copy()

        cleanup, success = load_tenant_env_sandbox("INVALID_TENANT")

        assert success is False
        assert callable(cleanup)

        cleanup()
        os.environ.clear()
        os.environ.update(original_env)

    @patch('core.env.load_tenant_env', return_value=True)
    def test_sandbox_cleanup_called_on_exception(self, mock_load):
        """Cleanup é chamado mesmo quando exceção ocorre no pipeline."""
        original_env = os.environ.copy()

        cleanup, success = load_tenant_env_sandbox("TEST_TENANT")
        assert success is True

        os.environ["PIPELINE_VAR"] = "test"

        try:
            raise ValueError("Simulated pipeline error")
        except ValueError:
            pass
        finally:
            cleanup()

        assert "PIPELINE_VAR" not in os.environ
        os.environ.clear()
        os.environ.update(original_env)

    @patch('core.env.load_tenant_env', return_value=True)
    def test_sandbox_snapshot_preserves_existing_vars(self, mock_load):
        """Snapshot preserva variáveis que existiam antes do load."""
        original_env = os.environ.copy()
        os.environ["EXISTING_VAR"] = "keep_me"

        cleanup, success = load_tenant_env_sandbox("TEST_TENANT")

        cleanup()
        assert os.environ.get("EXISTING_VAR") == "keep_me"

        os.environ.clear()
        os.environ.update(original_env)


# ============================================================================
# 2. setup_tenant_logger()
# ============================================================================
class TestSetupTenantLogger:
    """Testes de criação de log rotacionado por tenant."""

    @patch('core.env.Path.mkdir')
    @patch('core.env.logging.getLogger')
    @patch('core.env.logging.handlers.RotatingFileHandler')
    def test_logger_creates_handler(self, mock_handler_cls, mock_get_logger, mock_mkdir):
        """Cria RotatingFileHandler com parâmetros corretos."""
        mock_handler = Mock()
        mock_handler.level = logging.INFO
        mock_handler_cls.return_value = mock_handler
        mock_get_logger.return_value = Mock()

        handler = setup_tenant_logger("TEST_TENANT")

        mock_handler_cls.assert_called_once()
        assert handler == mock_handler

    @patch('core.env.Path.mkdir')
    @patch('core.env.logging.getLogger')
    @patch('core.env.logging.handlers.RotatingFileHandler')
    def test_logger_adds_to_root(self, mock_handler_cls, mock_get_logger, mock_mkdir):
        """Handler é adicionado ao root logger."""
        mock_handler = Mock()
        mock_handler.level = logging.INFO
        mock_handler_cls.return_value = mock_handler
        mock_root = Mock()
        mock_get_logger.return_value = mock_root

        setup_tenant_logger("TEST_TENANT")

        mock_root.addHandler.assert_called_once_with(mock_handler)

    @patch('core.env.Path.mkdir')
    @patch('core.env.logging.getLogger')
    @patch('core.env.logging.handlers.RotatingFileHandler')
    def test_logger_respects_env_config(self, mock_handler_cls, mock_get_logger, mock_mkdir):
        """LOG_MAX_SIZE_MB e LOG_BACKUP_COUNT são respeitados."""
        mock_handler = Mock()
        mock_handler.level = logging.INFO
        mock_handler_cls.return_value = mock_handler
        mock_get_logger.return_value = Mock()

        with patch.dict(os.environ, {"LOG_MAX_SIZE_MB": "20", "LOG_BACKUP_COUNT": "3"}):
            setup_tenant_logger("TEST_TENANT")

        call_kwargs = mock_handler_cls.call_args
        assert call_kwargs[1]['maxBytes'] == 20 * 1024 * 1024
        assert call_kwargs[1]['backupCount'] == 3

    @patch('core.env.Path.mkdir')
    @patch('core.env.logging.getLogger')
    @patch('core.env.logging.handlers.RotatingFileHandler')
    def test_logger_defaults_when_env_unset(self, mock_handler_cls, mock_get_logger, mock_mkdir):
        """Sem env vars → usa defaults (10MB, 5 backups)."""
        mock_handler = Mock()
        mock_handler.level = logging.INFO
        mock_handler_cls.return_value = mock_handler
        mock_get_logger.return_value = Mock()

        env_patch = {k: v for k, v in os.environ.items()
                     if k not in ("LOG_MAX_SIZE_MB", "LOG_BACKUP_COUNT")}

        with patch.dict(os.environ, env_patch, clear=True):
            setup_tenant_logger("TEST_TENANT")

        call_kwargs = mock_handler_cls.call_args
        assert call_kwargs[1]['maxBytes'] == 10 * 1024 * 1024
        assert call_kwargs[1]['backupCount'] == 5

    @patch('core.env.Path.mkdir')
    @patch('core.env.logging.getLogger')
    @patch('core.env.logging.handlers.RotatingFileHandler')
    def test_logger_creates_directory(self, mock_handler_cls, mock_get_logger, mock_mkdir):
        """mkdir(parents=True, exist_ok=True) é chamado."""
        mock_handler = Mock()
        mock_handler.level = logging.INFO
        mock_handler_cls.return_value = mock_handler
        mock_get_logger.return_value = Mock()

        setup_tenant_logger("TEST_TENANT")

        mock_mkdir.assert_called_once_with(parents=True, exist_ok=True)


# ============================================================================
# 3. cleanup_old_logs()
# ============================================================================
class TestCleanupOldLogs:
    """Testes de limpeza de logs antigos."""

    @patch('core.env.time.time', return_value=1750000000.0)
    @patch('core.env.ROOT_DIR')
    def test_cleanup_deletes_expired(self, mock_root, mock_time):
        """Arquivos com st_mtime < cutoff são deletados."""
        old_file = Mock()
        old_file.is_file.return_value = True
        old_file.stat.return_value = Mock(st_mtime=0.0)  # Muito antigo (1970)

        mock_dir = Mock()
        mock_dir.exists.return_value = True
        mock_dir.glob.return_value = [old_file]

        mock_root.__truediv__ = Mock(return_value=mock_dir)

        deleted = cleanup_old_logs(["logs"])

        assert deleted == 1
        old_file.unlink.assert_called_once()

    @patch('core.env.time.time', return_value=1750000000.0)
    @patch('core.env.ROOT_DIR')
    def test_cleanup_keeps_recent(self, mock_root, mock_time):
        """Arquivos recentes NÃO são deletados."""
        recent_file = Mock()
        recent_file.is_file.return_value = True
        recent_file.stat.return_value = Mock(st_mtime=1750000000.0)

        mock_dir = Mock()
        mock_dir.exists.return_value = True
        mock_dir.glob.return_value = [recent_file]

        mock_root.__truediv__ = Mock(return_value=mock_dir)

        deleted = cleanup_old_logs(["logs"])

        assert deleted == 0
        recent_file.unlink.assert_not_called()

    @patch('core.env.ROOT_DIR')
    def test_cleanup_skips_nonexistent_dir(self, mock_root):
        """Diretório que não existe → skip."""
        mock_dir = Mock()
        mock_dir.exists.return_value = False
        mock_root.__truediv__ = Mock(return_value=mock_dir)

        deleted = cleanup_old_logs(["nonexistent_dir"])

        assert deleted == 0

    @patch('core.env.time.time', return_value=1750000000.0)
    @patch('core.env.ROOT_DIR')
    def test_cleanup_returns_count(self, mock_root, mock_time):
        """Retorna o número correto de arquivos deletados."""
        file1 = Mock()
        file1.is_file.return_value = True
        file1.stat.return_value = Mock(st_mtime=0.0)

        file2 = Mock()
        file2.is_file.return_value = True
        file2.stat.return_value = Mock(st_mtime=0.0)

        file3 = Mock()
        file3.is_file.return_value = True
        file3.stat.return_value = Mock(st_mtime=1750000000.0)  # Recente (acima do cutoff)

        mock_dir = Mock()
        mock_dir.exists.return_value = True
        mock_dir.glob.return_value = [file1, file2, file3]
        mock_root.__truediv__ = Mock(return_value=mock_dir)

        deleted = cleanup_old_logs(["logs"])

        assert deleted == 2

    @patch('core.env.time.time', return_value=1750000000.0)
    @patch('core.env.ROOT_DIR')
    def test_cleanup_ignores_directories(self, mock_root, mock_time):
        """Entradas que são diretórios são ignoradas."""
        dir_entry = Mock()
        dir_entry.is_file.return_value = False

        mock_dir = Mock()
        mock_dir.exists.return_value = True
        mock_dir.glob.return_value = [dir_entry]
        mock_root.__truediv__ = Mock(return_value=mock_dir)

        deleted = cleanup_old_logs(["logs"])

        assert deleted == 0
        dir_entry.unlink.assert_not_called()

    @patch('core.env.ROOT_DIR')
    def test_cleanup_default_dirs(self, mock_root):
        """Sem argumento log_dirs → usa ['logs', 'nightly_logs']."""
        mock_dir = Mock()
        mock_dir.exists.return_value = False
        mock_root.__truediv__ = Mock(return_value=mock_dir)

        deleted = cleanup_old_logs()

        assert mock_root.__truediv__.call_count == 2
