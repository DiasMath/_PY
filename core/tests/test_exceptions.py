"""
test_exceptions.py — Testes unitários para as exceções customizadas.

Cobre: DataMatError, ConfigurationError, AuthenticationError,
       DataExtractionError, DataValidationError, DataLoadError, JobAtomicError.
"""
import pytest

from core.errors.exceptions import (
    DataMatError, ConfigurationError, AuthenticationError,
    DataExtractionError, DataValidationError, DataLoadError,
    JobAtomicError
)


# ============================================================================
# 1. DataMatError — Base exception
# ============================================================================
class TestDataMatError:
    """Testes da exceção base DataMatError."""

    def test_message_stored(self):
        """Mensagem é armazenada corretamente."""
        err = DataMatError("test message")
        assert str(err) == "test message"

    def test_original_error_stored(self):
        """original_error é armazenado."""
        original = ValueError("original")
        err = DataMatError("wrapper", original)
        assert err.original_error is original

    def test_original_error_none_by_default(self):
        """original_error é None por padrão."""
        err = DataMatError("msg")
        assert err.original_error is None

    def test_is_exception(self):
        """DataMatError é subclass de Exception."""
        assert issubclass(DataMatError, Exception)


# ============================================================================
# 2. Exception hierarchy
# ============================================================================
class TestExceptionHierarchy:
    """Testes de herança das exceções."""

    def test_configuration_error_inherits(self):
        assert issubclass(ConfigurationError, DataMatError)

    def test_authentication_error_inherits(self):
        assert issubclass(AuthenticationError, DataMatError)

    def test_data_extraction_error_inherits(self):
        assert issubclass(DataExtractionError, DataMatError)

    def test_data_validation_error_inherits(self):
        assert issubclass(DataValidationError, DataMatError)

    def test_data_load_error_inherits(self):
        assert issubclass(DataLoadError, DataMatError)

    def test_job_atomic_error_inherits(self):
        assert issubclass(JobAtomicError, DataMatError)


# ============================================================================
# 3. JobAtomicError — job_name attribute
# ============================================================================
class TestJobAtomicError:
    """Testes do atributo específico de JobAtomicError."""

    def test_job_name_stored(self):
        """job_name é armazenado."""
        err = JobAtomicError("fail", ValueError("x"), "MyJob")
        assert err.job_name == "MyJob"

    def test_job_name_none_by_default(self):
        """job_name é None por padrão."""
        err = JobAtomicError("fail")
        assert err.job_name is None

    def test_original_error_preserved(self):
        """original_error é preservado junto com job_name."""
        original = RuntimeError("db down")
        err = JobAtomicError("fail", original, "Job1")
        assert err.original_error is original
        assert err.job_name == "Job1"
