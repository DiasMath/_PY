"""
test_get_job_adapter.py — Testes unitários para get_job_adapter().

Cobre: factory de criação de adapters por tipo de job.
"""
import pytest
from unittest.mock import Mock, patch
from dataclasses import dataclass, field
from typing import Optional

from core.main import get_job_adapter
from core.errors.exceptions import ConfigurationError


# ============================================================================
# Helpers
# ============================================================================
@dataclass
class FakeJob:
    name: str = "TestJob"
    type: str = "file"
    map_id: str = "test"
    db_name: str = "DB_STG"
    table: str = "tbTest"
    file: Optional[str] = None
    sheet: Optional[str] = None
    header: int = 0
    delimiter: str = ";"
    source_url: Optional[str] = None
    query: Optional[str] = None
    params: Optional[dict] = None
    endpoint: Optional[str] = None
    auth: Optional[dict] = None
    paging: Optional[str] = None
    enrich_by_id: bool = False
    data_path: Optional[str] = None
    detail_data_path: Optional[str] = None
    enrichment_strategy: str = "concurrent"
    requests_per_minute: Optional[int] = None
    enrichment_requests_per_minute: Optional[int] = None
    param_matrix: Optional[dict] = None
    param_sequence: Optional[list] = None
    delay_between_pages_ms: Optional[int] = None
    max_passes: int = 1
    row_limit: Optional[int] = None
    id_key: str = "id"
    parent_sync: Optional[str] = None
    spreadsheet_id: Optional[str] = None
    sheet_range: Optional[str] = None
    destination_path: Optional[str] = None
    file_id: Optional[str] = None
    parallel: bool = False


# ============================================================================
# 1. get_job_adapter — File type
# ============================================================================
class TestGetJobAdapterFile:
    """Testes para jobs tipo 'file'."""

    @patch("core.main.FileSourceAdapter")
    def test_file_type_returns_file_adapter(self, mock_cls):
        """type='file' com file path → FileSourceAdapter."""
        job = FakeJob(type="file", file="data.csv")

        get_job_adapter(job)

        mock_cls.assert_called_once()

    @patch("core.main.FileSourceAdapter")
    def test_file_passes_params(self, mock_cls):
        """Parâmetros sheet, header, delimiter são passados."""
        job = FakeJob(type="file", file="data.xlsx", sheet="Sheet1", header=1, delimiter=",")

        get_job_adapter(job)

        call_kwargs = mock_cls.call_args
        assert call_kwargs[1]["sheet"] == "Sheet1"
        assert call_kwargs[1]["header"] == 1
        assert call_kwargs[1]["delimiter"] == ","

    def test_file_missing_path_raises(self):
        """type='file' sem file path → ConfigurationError."""
        job = FakeJob(type="file", file=None)

        with pytest.raises(ConfigurationError):
            get_job_adapter(job)


# ============================================================================
# 2. get_job_adapter — API type
# ============================================================================
class TestGetJobAdapterApi:
    """Testes para jobs tipo 'api'."""

    @patch("core.main.APISourceAdapter")
    def test_api_type_returns_api_adapter(self, mock_cls):
        """type='api' → APISourceAdapter."""
        job = FakeJob(type="api", endpoint="https://api.example.com")

        get_job_adapter(job)

        mock_cls.assert_called_once()

    @patch("core.main.APISourceAdapter")
    def test_api_passes_limit(self, mock_cls):
        """limit > 0 passado como row_limit."""
        job = FakeJob(type="api")
        mock_cls.return_value = Mock()

        get_job_adapter(job, limit=100)

        call_kwargs = mock_cls.call_args
        assert call_kwargs[1]["row_limit"] == 100


# ============================================================================
# 3. get_job_adapter — DB type
# ============================================================================
class TestGetJobAdapterDb:
    """Testes para jobs tipo 'db'."""

    @patch("core.main.DatabaseSourceAdapter")
    def test_db_type_returns_db_adapter(self, mock_cls):
        """type='db' → DatabaseSourceAdapter."""
        job = FakeJob(type="db", source_url="mysql://localhost/test", query="SELECT 1")

        get_job_adapter(job)

        mock_cls.assert_called_once()


# ============================================================================
# 4. get_job_adapter — Google types
# ============================================================================
class TestGetJobAdapterGoogle:
    """Testes para jobs tipo 'google_sheets' e 'google_drive'."""

    @patch("core.main.GoogleSheetsAdapter")
    def test_google_sheets_returns_adapter(self, mock_cls):
        """type='google_sheets' → GoogleSheetsAdapter."""
        job = FakeJob(type="google_sheets", spreadsheet_id="abc123",
                      auth={"credentials_path": "/path/creds.json"})

        get_job_adapter(job)

        mock_cls.assert_called_once()

    @patch("core.main.GoogleDriveAdapter")
    def test_google_drive_returns_adapter(self, mock_cls):
        """type='google_drive' → GoogleDriveAdapter."""
        job = FakeJob(type="google_drive", file_id="file123", destination_path="/tmp",
                      auth={"credentials_path": "/path/creds.json"})

        get_job_adapter(job)

        mock_cls.assert_called_once()


# ============================================================================
# 5. get_job_adapter — Unknown type
# ============================================================================
class TestGetJobAdapterUnknown:
    """Testes para tipo desconhecido."""

    def test_unknown_type_raises(self):
        """Tipo desconhecido → ConfigurationError."""
        job = FakeJob(type="unknown_type")

        with pytest.raises(ConfigurationError):
            get_job_adapter(job)
