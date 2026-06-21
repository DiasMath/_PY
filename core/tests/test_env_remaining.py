"""
test_env_remaining.py — Testes unitários para load_global_env() e load_tenant_env().

Cobre: carregamento de .env global e por tenant.
"""
import os
import tempfile
import pytest
from pathlib import Path
from unittest.mock import patch, Mock

from core.env import load_global_env, load_tenant_env


# ============================================================================
# 1. load_global_env
# ============================================================================
class TestLoadGlobalEnv:
    """Testes da função load_global_env()."""

    @patch("core.env.load_dotenv")
    @patch("core.env.ROOT_DIR")
    def test_loads_when_file_exists(self, mock_root, mock_dotenv):
        """Arquivo .env existe → load_dotenv chamado."""
        mock_env_path = Mock()
        mock_env_path.exists.return_value = True
        mock_root.__truediv__ = Mock(return_value=mock_env_path)

        load_global_env()

        mock_dotenv.assert_called_once_with(dotenv_path=mock_env_path)

    @patch("core.env.log")
    @patch("core.env.ROOT_DIR")
    def test_warns_when_file_missing(self, mock_root, mock_log):
        """Arquivo .env ausente → warning log."""
        mock_env_path = Mock()
        mock_env_path.exists.return_value = False
        mock_root.__truediv__ = Mock(return_value=mock_env_path)

        load_global_env()

        mock_log.warning.assert_called_once()


# ============================================================================
# 2. load_tenant_env
# ============================================================================
class TestLoadTenantEnv:
    """Testes da função load_tenant_env()."""

    @patch("core.env.load_dotenv")
    @patch("core.env.load_global_env")
    @patch("core.env.ROOT_DIR", Path(tempfile.gettempdir()) if False else Path(__file__).resolve().parent.parent.parent)
    def test_success_returns_true(self, mock_global, mock_dotenv):
        """Arquivo do tenant existe → retorna True."""
        # Cria um .env temporario
        tmp_root = Path(os.environ.get("TEMP", "."))
        tenant_dir = tmp_root / "tenants" / "TEST_TENANT" / "config"
        tenant_dir.mkdir(parents=True, exist_ok=True)
        env_file = tenant_dir / ".env"
        env_file.write_text("TEST_VAR=hello")

        try:
            with patch("core.env.ROOT_DIR", tmp_root):
                result = load_tenant_env("TEST_TENANT")
            assert result is True
        finally:
            env_file.unlink(missing_ok=True)
            tenant_dir.rmdir()

    @patch("core.env.load_global_env")
    @patch("core.env.ROOT_DIR", Path(__file__).resolve().parent.parent.parent)
    def test_missing_file_returns_false(self, mock_global):
        """Arquivo do tenant não existe → retorna False."""
        result = load_tenant_env("NONEXISTENT_TENANT_12345")
        assert result is False

    @patch("core.env.load_dotenv")
    @patch("core.env.load_global_env")
    def test_override_is_true(self, mock_global, mock_dotenv):
        """Tenant .env é carregado com override=True."""
        import tempfile
        tmp_root = Path(tempfile.gettempdir())
        tenant_dir = tmp_root / "tenants" / "OVERRIDE_TENANT" / "config"
        tenant_dir.mkdir(parents=True, exist_ok=True)
        env_file = tenant_dir / ".env"
        env_file.write_text("OVERRIDE_VAR=yes")

        try:
            with patch("core.env.ROOT_DIR", tmp_root):
                load_tenant_env("OVERRIDE_TENANT")

            call_kwargs = mock_dotenv.call_args
            assert call_kwargs[1].get("override") is True
        finally:
            env_file.unlink(missing_ok=True)
            tenant_dir.rmdir()
