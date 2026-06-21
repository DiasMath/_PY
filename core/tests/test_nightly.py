"""
Testes unitarios para core.master_nightly.

Cobre: format_duration, _process_tenant.
(get_target_tenants depende de operacoes de Path complexas — testado via integration)
"""
import os
import pytest
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path
from datetime import timedelta

from core.master_nightly import format_duration, _process_tenant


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
        assert result["error"] is None
        assert result["tenant_id"] == "FAIL_TENANT"
        assert result["status"] == "OK"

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
