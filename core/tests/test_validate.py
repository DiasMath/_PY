"""
Testes unitários do módulo core.validate (TenantValidator).

Cobertura:
  - CheckResult dataclass
  - TenantValidator.check_env_files (3 testes)
  - TenantValidator.check_env_vars (3 testes)
  - TenantValidator.check_jobs_parse (3 testes)
  - TenantValidator.check_auth_structure (2 testes)
  - TenantValidator.check_auth_health (3 testes)
  - TenantValidator.check_db_connectivity (2 testes)
  - TenantValidator.check_api_reachability (2 testes)
  - TenantValidator.run_all (2 testes)

Total: 20 testes
"""
import importlib
import os
import sys
import textwrap
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch, mock_open

import pytest


# --- Fixtures compartilhadas ---

@pytest.fixture
def tmp_tenant(tmp_path):
    """Cria uma estrutura de tenant temporária para testes."""
    tenants_dir = tmp_path / "tenants"
    tenant_dir = tenants_dir / "TESTTENANT"
    config_dir = tenant_dir / "config"
    pipelines_dir = tenant_dir / "pipelines"
    config_dir.mkdir(parents=True)
    pipelines_dir.mkdir(parents=True)

    # .env mínimo
    env_file = config_dir / ".env"
    env_file.write_text("DB_URL=sqlite:///:memory:\nDB_STG_NAME=TEST_STG\nDB_DW_NAME=TEST_DW\n")

    # jobs.py mínimo
    jobs_file = pipelines_dir / "jobs.py"
    jobs_file.write_text(textwrap.dedent("""
        from core.models import Job
        JOBS = [
            Job(name="test_job", type="file", map_id="test_map", db_name="DB_STG_NAME", table="test_table"),
        ]
    """))

    # mappings.py mínimo
    mappings_file = pipelines_dir / "mappings.py"
    mappings_file.write_text(textwrap.dedent("""
        from dataclasses import dataclass, field
        from typing import List, Optional

        @dataclass
        class MappingSpec:
            src_to_tgt: dict = field(default_factory=dict)
            key_cols: List[str] = field(default_factory=list)

        MAPPINGS = {
            "test_map": MappingSpec(src_to_tgt={"id": "ID"}),
        }
    """))

    return tenant_dir


@pytest.fixture
def validator(tmp_tenant, monkeypatch):
    """Cria um TenantValidator com caminhos apontando para o tenant temporário."""
    monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
    from core.validate import TenantValidator
    return TenantValidator("TESTTENANT")


@pytest.fixture
def validator_missing(tmp_path, monkeypatch):
    """Cria um TenantValidator para um tenant que não existe."""
    tenants_dir = tmp_path / "tenants"
    tenants_dir.mkdir(exist_ok=True)
    monkeypatch.setattr("core.validate.ROOT_DIR", tmp_path)
    from core.validate import TenantValidator
    return TenantValidator("NONEXISTENT")


# ======================================================================
# CheckResult
# ======================================================================

class TestCheckResult:
    """Testa o dataclass CheckResult."""

    def test_creation(self):
        from core.validate import CheckResult
        r = CheckResult(name="test", passed=True, detail="ok")
        assert r.name == "test"
        assert r.passed is True
        assert r.detail == "ok"
        assert r.skipped is False

    def test_skipped_default_false(self):
        from core.validate import CheckResult
        r = CheckResult(name="test", passed=False, detail="fail")
        assert r.skipped is False

    def test_skipped_explicit(self):
        from core.validate import CheckResult
        r = CheckResult(name="test", passed=False, detail="skip", skipped=True)
        assert r.skipped is True


# ======================================================================
# check_env_files
# ======================================================================

class TestCheckEnvFiles:
    """Testa o check de existência de arquivos de configuração."""

    def test_all_files_exist(self, validator):
        r = validator.check_env_files()
        assert r.passed is True
        assert r.name == "env_files"
        assert ".env" in r.detail

    def test_env_missing(self, tmp_tenant, monkeypatch):
        (tmp_tenant / "config" / ".env").unlink()
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        r = v.check_env_files()
        assert r.passed is False
        assert ".env" in r.detail

    def test_jobs_py_missing(self, tmp_tenant, monkeypatch):
        (tmp_tenant / "pipelines" / "jobs.py").unlink()
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        r = v.check_env_files()
        assert r.passed is False
        assert "jobs.py" in r.detail


# ======================================================================
# check_env_vars
# ======================================================================

class TestCheckEnvVars:
    """Testa o check de variáveis de ambiente obrigatórias."""

    def test_all_vars_defined(self, validator, monkeypatch):
        monkeypatch.setenv("DB_URL", "sqlite:///:memory:")
        monkeypatch.setenv("DB_STG_NAME", "TEST_STG")
        monkeypatch.setenv("DB_DW_NAME", "TEST_DW")
        r = validator.check_env_vars()
        assert r.passed is True
        assert r.name == "env_vars"

    def test_db_url_missing(self, validator, monkeypatch):
        monkeypatch.delenv("DB_URL", raising=False)
        monkeypatch.setenv("DB_STG_NAME", "TEST_STG")
        monkeypatch.setenv("DB_DW_NAME", "TEST_DW")
        r = validator.check_env_vars()
        assert r.passed is False
        assert "DB_URL" in r.detail

    def test_tenant_var_missing(self, validator, monkeypatch):
        monkeypatch.setenv("DB_URL", "sqlite:///:memory:")
        monkeypatch.delenv("DB_STG_NAME", raising=False)
        monkeypatch.setenv("DB_DW_NAME", "TEST_DW")
        r = validator.check_env_vars()
        assert r.passed is False
        assert "DB_STG_NAME" in r.detail


# ======================================================================
# check_jobs_parse
# ======================================================================

class TestCheckJobsParse:
    """Testa o check de parse do jobs.py."""

    def test_jobs_parsed_ok(self, validator):
        r = validator.check_jobs_parse()
        assert r.passed is True
        assert r.name == "jobs_parse"
        assert "1 jobs" in r.detail

    def test_jobs_variable_missing(self, tmp_tenant, monkeypatch):
        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text("# sem JOBS\nPASSIVE = []\n")
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        r = v.check_jobs_parse()
        assert r.passed is False
        assert "JOBS" in r.detail

    def test_syntax_error(self, tmp_tenant, monkeypatch):
        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text("def (\ninvalid syntax\n")
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        r = v.check_jobs_parse()
        assert r.passed is False
        assert "sintaxe" in r.detail.lower() or "syntax" in r.detail.lower()


# ======================================================================
# check_auth_structure
# ======================================================================

class TestCheckAuthStructure:
    """Testa o check de estrutura de auth configs."""

    def test_no_auth_jobs(self, validator):
        """Jobs sem auth devem passar."""
        validator.check_jobs_parse()  # Precisa carregar o módulo primeiro
        r = validator.check_auth_structure()
        assert r.passed is True

    def test_valid_oauth2_auth(self, tmp_tenant, monkeypatch):
        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text(textwrap.dedent("""
            from core.models import Job
            JOBS = [
                Job(
                    name="api_job", type="api", map_id="m", db_name="DB_STG_NAME",
                    table="t", endpoint="ep",
                    auth={
                        "kind": "oauth2_generic",
                        "client_id_env": "OAUTH_CLIENT_ID",
                        "client_secret_env": "OAUTH_CLIENT_SECRET",
                        "token_url_env": "OAUTH_TOKEN_URL",
                        "redirect_uri_env": "OAUTH_REDIRECT_URI",
                    }
                ),
            ]
        """))
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        # Precisa carregar jobs_parse antes
        v.check_jobs_parse()
        r = v.check_auth_structure()
        assert r.passed is True


# ======================================================================
# check_auth_health
# ======================================================================

class TestCheckAuthHealth:
    """Testa o check de saúde do token de autenticação."""

    def test_no_auth(self, validator):
        """Jobs sem auth → health passa (nenhum para testar)."""
        validator.check_jobs_parse()  # Precisa carregar o módulo primeiro
        r = validator.check_auth_health()
        assert r.passed is True
        assert "Nenhum auth" in r.detail

    def test_invalid_grant_code_survives_multiple_auth_configs(self, validator):
        from core.errors.exceptions import InvalidGrantError
        validator._jobs_module = SimpleNamespace(JOBS=[
            SimpleNamespace(auth={"kind": "oauth2_generic", "client_id_env": "FIRST"}),
            SimpleNamespace(auth={"kind": "oauth2_generic", "client_id_env": "SECOND"}),
        ])
        clients = [Mock(), Mock()]
        clients[0].check_health.side_effect = InvalidGrantError("invalid_grant")
        clients[1].check_health.side_effect = RuntimeError("other failure")
        with patch("core.auth.factory.create_auth_client", side_effect=clients):
            result = validator.check_auth_health()
        assert result.passed is False
        assert result.error_code == "invalid_grant"

    def test_other_auth_failure_has_no_invalid_grant_code(self, validator):
        from core.errors.exceptions import AuthenticationError
        validator._jobs_module = SimpleNamespace(JOBS=[
            SimpleNamespace(auth={"kind": "oauth2_generic", "client_id_env": "FIRST"}),
        ])
        client = Mock()
        client.check_health.side_effect = AuthenticationError("invalid_grant apenas no texto")
        with patch("core.auth.factory.create_auth_client", return_value=client):
            result = validator.check_auth_health()
        assert result.passed is False
        assert result.error_code is None

    def test_oauth2_token_valid(self, tmp_tenant, monkeypatch):
        """OAuth2 com token válido → passa."""
        import time

        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text(textwrap.dedent("""
            from core.models import Job
            JOBS = [
                Job(
                    name="api_job", type="api", map_id="m", db_name="DB_STG_NAME",
                    table="t", endpoint="ep",
                    auth={
                        "kind": "oauth2_generic",
                        "client_id_env": "OAUTH_CLIENT_ID",
                        "client_secret_env": "OAUTH_CLIENT_SECRET",
                        "token_url_env": "OAUTH_TOKEN_URL",
                        "redirect_uri_env": "OAUTH_REDIRECT_URI",
                    }
                ),
            ]
        """))

        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        monkeypatch.setenv("OAUTH_CLIENT_ID", "fake_id")
        monkeypatch.setenv("OAUTH_CLIENT_SECRET", "fake_secret")
        monkeypatch.setenv("OAUTH_TOKEN_URL", "https://example.com/token")
        monkeypatch.setenv("OAUTH_REDIRECT_URI", "http://localhost/callback")

        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        v.check_jobs_parse()

        # Mock _load_tokens para retornar token válido (evita depender de caminho relativo)
        fake_tokens = {
            "access_token": "fake_token",
            "refresh_token": "fake_refresh",
            "expires_at": time.time() + 3600,
        }
        with patch("core.auth.oauth2_client.OAuth2Client._load_tokens", return_value=fake_tokens):
            r = v.check_auth_health()
            assert r.passed is True

    def test_oauth2_token_expired(self, tmp_tenant, monkeypatch):
        """OAuth2 com token expirado e sem refresh → falha."""
        import time

        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text(textwrap.dedent("""
            from core.models import Job
            JOBS = [
                Job(
                    name="api_job", type="api", map_id="m", db_name="DB_STG_NAME",
                    table="t", endpoint="ep",
                    auth={
                        "kind": "oauth2_generic",
                        "client_id_env": "OAUTH_CLIENT_ID",
                        "client_secret_env": "OAUTH_CLIENT_SECRET",
                        "token_url_env": "OAUTH_TOKEN_URL",
                        "redirect_uri_env": "OAUTH_REDIRECT_URI",
                    }
                ),
            ]
        """))

        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        monkeypatch.setenv("OAUTH_CLIENT_ID", "fake_id")
        monkeypatch.setenv("OAUTH_CLIENT_SECRET", "fake_secret")
        monkeypatch.setenv("OAUTH_TOKEN_URL", "https://example.com/token")
        monkeypatch.setenv("OAUTH_REDIRECT_URI", "http://localhost/callback")

        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        v.check_jobs_parse()

        # Mock _load_tokens para retornar token expirado sem refresh
        expired_tokens = {
            "access_token": "expired_token",
            "refresh_token": None,
            "expires_at": time.time() - 3600,
        }
        with patch("core.auth.oauth2_client.OAuth2Client._load_tokens", return_value=expired_tokens):
            r = v.check_auth_health()
            assert r.passed is False
            assert "falha" in r.detail.lower()


# ======================================================================
# check_db_connectivity
# ======================================================================

class TestCheckDbConnectivity:
    """Testa o check de conectividade com banco de dados."""

    def test_db_url_not_set(self, validator, monkeypatch):
        monkeypatch.delenv("DB_URL", raising=False)
        r = validator.check_db_connectivity()
        assert r.passed is False
        assert r.skipped is True
        assert "DB_URL" in r.detail

    def test_db_connection_ok(self, validator, monkeypatch):
        monkeypatch.setenv("DB_URL", "sqlite:///:memory:")
        monkeypatch.setenv("DB_DW_NAME", "test_db")
        r = validator.check_db_connectivity()
        assert r.passed is True
        assert "OK" in r.detail


# ======================================================================
# check_api_reachability
# ======================================================================

class TestCheckApiReachability:
    """Testa o check de acessibilidade da API."""

    def test_api_base_url_not_set(self, validator, monkeypatch):
        monkeypatch.delenv("API_BASE_URL", raising=False)
        r = validator.check_api_reachability()
        assert r.passed is False
        assert r.skipped is True
        assert "API_BASE_URL" in r.detail

    def test_api_reachable(self, validator, monkeypatch):
        monkeypatch.setenv("API_BASE_URL", "https://httpbin.org/get")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("core.validate.requests.get", return_value=mock_resp):
            r = validator.check_api_reachability()
            assert r.passed is True
            assert "200" in r.detail

    def test_api_timeout(self, validator, monkeypatch):
        import requests as req
        monkeypatch.setenv("API_BASE_URL", "https://example.com/api")
        with patch("core.validate.requests.get", side_effect=req.exceptions.Timeout()):
            r = validator.check_api_reachability()
            assert r.passed is False
            assert "Timeout" in r.detail

    def test_api_connection_error(self, validator, monkeypatch):
        import requests as req
        monkeypatch.setenv("API_BASE_URL", "https://unreachable.example.com")
        with patch("core.validate.requests.get", side_effect=req.exceptions.ConnectionError("refused")):
            r = validator.check_api_reachability()
            assert r.passed is False
            assert "conexão" in r.detail.lower() or "connection" in r.detail.lower()


# ======================================================================
# run_all
# ======================================================================

class TestRunAll:
    """Testa a orquestração completa dos checks."""

    def test_all_pass(self, validator, monkeypatch):
        monkeypatch.setenv("DB_URL", "sqlite:///:memory:")
        monkeypatch.setenv("DB_STG_NAME", "TEST_STG")
        monkeypatch.setenv("DB_DW_NAME", "TEST_DW")
        monkeypatch.setenv("API_BASE_URL", "https://httpbin.org/get")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("core.validate.requests.get", return_value=mock_resp):
            results = validator.run_all()

        assert len(results) == 7
        # Todos os não-skipped devem passar
        non_skipped = [r for r in results if not r.skipped]
        assert all(r.passed for r in non_skipped)

    def test_env_files_fails_skips_all(self, validator_missing):
        """Se env_files falha, todos os outros checks são SKIP."""
        results = validator_missing.run_all()
        assert len(results) == 7
        # O primeiro (env_files) falha, o resto é skip
        assert results[0].name == "env_files"
        assert results[0].passed is False
        for r in results[1:]:
            assert r.skipped is True

    def test_env_vars_fails_skips_db_api(self, tmp_path, monkeypatch):
        """Se env_vars falha, db_connectivity e api_reachability são SKIP."""
        # Cria um tenant com .env que NÃO tem as variáveis obrigatórias
        tenants_dir = tmp_path / "tenants"
        tenant_dir = tenants_dir / "TESTTENANT"
        config_dir = tenant_dir / "config"
        pipelines_dir = tenant_dir / "pipelines"
        config_dir.mkdir(parents=True)
        pipelines_dir.mkdir(parents=True)

        # .env SEM DB_URL, DB_STG_NAME, DB_DW_NAME
        (config_dir / ".env").write_text("SOME_OTHER_VAR=value\n")

        # jobs.py mínimo
        (pipelines_dir / "jobs.py").write_text(textwrap.dedent("""
            from core.models import Job
            JOBS = [
                Job(name="test_job", type="file", map_id="m", db_name="DB_STG_NAME", table="t"),
            ]
        """))
        (pipelines_dir / "mappings.py").write_text("MAPPINGS = {}\n")

        # Limpa variáveis de ambiente que possam estar setadas de outros testes
        monkeypatch.delenv("DB_URL", raising=False)
        monkeypatch.delenv("DB_STG_NAME", raising=False)
        monkeypatch.delenv("DB_DW_NAME", raising=False)
        monkeypatch.delenv("API_BASE_URL", raising=False)

        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_path)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")

        results = v.run_all()

        # env_files passa
        assert results[0].passed is True
        # env_vars falha
        assert results[1].name == "env_vars"
        assert results[1].passed is False
        # db e api são skip
        db_result = next(r for r in results if r.name == "db_connectivity")
        api_result = next(r for r in results if r.name == "api_reachability")
        assert db_result.skipped is True
        assert api_result.skipped is True


# ======================================================================
# print_report
# ======================================================================

class TestPrintReport:
    """Testa a impressão do relatório."""

    def test_print_report_all_pass(self, validator, monkeypatch, capsys):
        monkeypatch.setenv("DB_URL", "sqlite:///:memory:")
        monkeypatch.setenv("DB_STG_NAME", "TEST_STG")
        monkeypatch.setenv("DB_DW_NAME", "TEST_DW")

        results = validator.run_all()
        ok = validator.print_report(results)
        assert ok is True

        captured = capsys.readouterr()
        assert "DataMat Validate" in captured.out
        assert "PASS" in captured.out

    def test_print_report_with_failure(self, validator_missing, capsys):
        results = validator_missing.run_all()
        ok = validator_missing.print_report(results)
        assert ok is False

        captured = capsys.readouterr()
        assert "FAIL" in captured.out
        assert "SKIP" in captured.out


# ======================================================================
# _has_api_jobs
# ======================================================================

class TestHasApiJobs:
    """Testa o parse leve que detecta jobs do tipo 'api' no jobs.py."""

    def test_has_api_jobs_with_double_quotes(self, tmp_tenant, monkeypatch):
        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text('JOBS = [Job(name="x", type="api")]\n')
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        assert v._has_api_jobs() is True

    def test_has_api_jobs_with_single_quotes(self, tmp_tenant, monkeypatch):
        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text("JOBS = [Job(name='x', type='api')]\n")
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        assert v._has_api_jobs() is True

    def test_has_api_jobs_no_api(self, tmp_tenant, monkeypatch):
        jobs_file = tmp_tenant / "pipelines" / "jobs.py"
        jobs_file.write_text('JOBS = [Job(name="x", type="file")]\n')
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        assert v._has_api_jobs() is False

    def test_has_api_jobs_file_missing(self, tmp_tenant, monkeypatch):
        (tmp_tenant / "pipelines" / "jobs.py").unlink()
        monkeypatch.setattr("core.validate.ROOT_DIR", tmp_tenant.parent.parent)
        from core.validate import TenantValidator
        v = TenantValidator("TESTTENANT")
        assert v._has_api_jobs() is False
