"""
Testes unitarios para funcoes utilitarias de core.main.

Cobre: normalize_date_format, get_db_engine.

Padroes:
- Imports absolutos
- Mocks via @patch
- Assertions bare
"""
import os
import pytest
from unittest.mock import patch, Mock

from core.main import normalize_date_format, get_db_engine
from core.errors.exceptions import ConfigurationError


# ============================================================================
# 1. normalize_date_format
# ============================================================================
class TestNormalizeDateFormat:
    """Testes para normalize_date_format (funcao pura)."""

    def test_none_returns_default(self):
        assert normalize_date_format(None) == "%Y-%m-%d"

    def test_empty_returns_default(self):
        assert normalize_date_format("") == "%Y-%m-%d"

    def test_already_strftime(self):
        assert normalize_date_format("%Y-%m-%d") == "%Y-%m-%d"

    def test_dd_mm_yyyy(self):
        assert normalize_date_format("dd/mm/yyyy") == "%d/%m/%Y"

    def test_yyyy_mm_dd(self):
        assert normalize_date_format("yyyy-mm-dd") == "%Y-%m-%d"

    def test_dd_mm_yyyy_hh_mm_ss(self):
        assert normalize_date_format("dd/mm/yyyy HH:MM:SS") == "%d/%m/%Y %H:%M:%S"

    def test_yyyy_mm_dd_hh_mm(self):
        assert normalize_date_format("yyyy-mm-dd HH:MM") == "%Y-%m-%d %H:%M"

    def test_partial_format(self):
        assert normalize_date_format("yyyy/mm") == "%Y/%m"

    def test_mixed_separators(self):
        assert normalize_date_format("dd-mm-yyyy") == "%d-%m-%Y"


# ============================================================================
# 2. get_db_engine
# ============================================================================
class TestGetDbEngine:
    """Testes para get_db_engine."""

    @patch.dict(os.environ, {"DB_URL": "mysql://user:pass@localhost/db"})
    @patch("core.main.create_engine")
    def test_valid_url(self, mock_create):
        mock_create.return_value = Mock()
        engine = get_db_engine()
        mock_create.assert_called_once()

    @patch.dict(os.environ, {
        "DB_URL": "mysql://user:pass@localhost/{db}",
        "DB_DW_NAME": "my_warehouse"
    })
    @patch("core.main.create_engine")
    def test_url_with_placeholder(self, mock_create):
        mock_create.return_value = Mock()
        get_db_engine()
        call_args = mock_create.call_args[0][0]
        assert "my_warehouse" in call_args

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_db_url_raises(self):
        with pytest.raises(ConfigurationError):
            get_db_engine()

    @patch.dict(os.environ, {"DB_URL": "mysql://user:pass@localhost/db"})
    @patch("core.main.create_engine")
    def test_pool_options(self, mock_create):
        mock_create.return_value = Mock()
        get_db_engine()
        pool_opts = mock_create.call_args[1]
        assert "pool_size" in pool_opts
        assert "max_overflow" in pool_opts

    @patch("core.main.create_engine")
    def test_placeholder_default_db(self, mock_create):
        mock_create.return_value = Mock()
        old_val = os.environ.pop("DB_DW_NAME", None)
        try:
            with patch.dict(os.environ, {"DB_URL": "mysql://user:pass@localhost/{db}"}):
                get_db_engine()
                call_args = mock_create.call_args[0][0]
                assert "default_db" in call_args
        finally:
            if old_val is not None:
                os.environ["DB_DW_NAME"] = old_val
