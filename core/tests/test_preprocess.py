"""
test_preprocess.py — Testes unitários para _preprocess_job_config() e _restore_job_defaults().

Estas funções são responsáveis por:
1. _preprocess_job_config(): Aplica configurações de full_load_config e incremental_config
   ao job_spec ANTES da execução. Calcula datas, monta param_sequence, injeta filtros.
2. _restore_job_defaults(): Restaura valores originais do job_spec APÓS a execução,
   prevenindo que config de um job vaze para o próximo.

Cobertura de branches:
- full_load_config: weekday match/no match, delete_insert, years, date_filter
- incremental_config: dates, filter, delete_period, disabled
- restore: todos os 4 campos, idempotência, incremental=None
"""
import pytest
from datetime import datetime, date
from unittest.mock import Mock, patch, MagicMock

from core.main import _preprocess_job_config, _restore_job_defaults
from core.models import Job


# ============================================================================
# 1. _preprocess_job_config() — Cenários sem config (no-op)
# ============================================================================
class TestPreprocessNoConfig:
    """Testes quando job não tem full_load_config nem incremental_config."""

    def test_no_config_returns_false(self, mock_job, mock_log):
        """Sem full_load nem incremental → retorna False (no-op)."""
        result = _preprocess_job_config(mock_job, mock_log)
        assert result is False

    def test_no_config_does_not_mutate_job(self, mock_job, mock_log):
        """Sem config, job_spec não é modificado."""
        original_params = mock_job.params
        original_delete = mock_job.delete_insert
        _preprocess_job_config(mock_job, mock_log)
        assert mock_job.params == original_params
        assert mock_job.delete_insert == original_delete


# ============================================================================
# 2. _preprocess_job_config() — full_load_config
# ============================================================================
class TestPreprocessFullLoad:
    """Testes do modo Full Load (carga agendada por weekday)."""

    def test_full_load_weekday_match(self, mock_job, mock_log):
        """Quando hoje é o dia configurado → is_full_load_mode=True."""
        # Segunda-feira = weekday 0, que na config é 1
        mock_job.full_load_config = {"weekday": 1}

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 22)  # Segunda-feira
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            result = _preprocess_job_config(mock_job, mock_log)

        assert result is True

    def test_full_load_weekday_no_match(self, mock_job, mock_log):
        """Quando hoje NÃO é o dia configurado → is_full_load_mode=False."""
        # Segunda-feira = weekday 0, que na config é 1
        mock_job.full_load_config = {"weekday": 1}

        with patch('core.main.datetime') as mock_dt:
            # Terça-feira = weekday 1 (não casa com 1-1=0)
            mock_dt.now.return_value = datetime(2026, 6, 23)
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            result = _preprocess_job_config(mock_job, mock_log)

        assert result is False

    def test_full_load_delete_insert_true(self, mock_job, mock_log):
        """full_load com delete_insert=True → job.delete_insert = True."""
        mock_job.full_load_config = {"weekday": 1, "delete_insert": True}

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 22)  # Segunda
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.delete_insert is True

    def test_full_load_delete_insert_false(self, mock_job, mock_log):
        """full_load com delete_insert=False (ou omitido) → job.delete_insert = False."""
        mock_job.full_load_config = {"weekday": 1, "delete_insert": False}

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 22)  # Segunda
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.delete_insert is False

    def test_full_load_disables_incremental(self, mock_job, mock_log):
        """full_load desativa incremental_config forçadamente."""
        mock_job.full_load_config = {"weekday": 1}
        mock_job.incremental_config = {"enabled": True, "days_to_load": 7}

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 22)  # Segunda
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.incremental_config["enabled"] is False

    def test_full_load_builds_param_sequence(self, mock_job, mock_log):
        """full_load com years=[2025,2026] → param_sequence com 2 entries."""
        mock_job.full_load_config = {
            "weekday": 1,
            "years": [2025, 2026],
            "date_param_start": "dataInicial",
            "date_param_end": "dataFinal",
            "date_format": "yyyy-mm-dd"
        }
        mock_job.param_sequence = None

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 22)  # Segunda
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.param_sequence is not None
        assert len(mock_job.param_sequence) == 2
        # Verifica formato das datas
        assert mock_job.param_sequence[0]["dataInicial"] == "2025-01-01"
        assert mock_job.param_sequence[0]["dataFinal"] == "2025-12-31"
        assert mock_job.param_sequence[1]["dataInicial"] == "2026-01-01"
        assert mock_job.param_sequence[1]["dataFinal"] == "2026-12-31"

    def test_full_load_injects_date_filter(self, mock_job, mock_log):
        """full_load com date_filter_param/value injeta em params."""
        mock_job.full_load_config = {
            "weekday": 1,
            "years": [2026],
            "date_param_start": "dataInicial",
            "date_param_end": "dataFinal",
            "date_filter_param": "tipoData",
            "date_filter_value": "V"
        }
        mock_job.params = None

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 22)  # Segunda
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.params is not None
        assert mock_job.params["tipoData"] == "V"


# ============================================================================
# 3. _preprocess_job_config() — incremental_config
# ============================================================================
class TestPreprocessIncremental:
    """Testes do modo Incremental (carga dos últimos X dias)."""

    def test_incremental_computes_dates(self, mock_job, mock_log):
        """incremental com days_to_load=7 → datas corretas em params."""
        mock_job.incremental_config = {
            "enabled": True,
            "days_to_load": 7,
            "date_param_start": "dataInicial",
            "date_param_end": "dataFinal"
        }

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 20, 12, 0, 0)
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.params is not None
        # Data final = 2026-06-20, Data inicial = 2026-06-13 (7 dias antes)
        assert mock_job.params["dataFinal"] == "2026-06-20"
        assert mock_job.params["dataInicial"] == "2026-06-13"

    def test_incremental_with_filter(self, mock_job, mock_log):
        """incremental com filter_field/value injeta filtro extra."""
        mock_job.incremental_config = {
            "enabled": True,
            "days_to_load": 30,
            "date_param_start": "dataInicial",
            "date_filter_field": "tipoFiltro",
            "date_filter_value": "V"
        }

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 20)
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log)

        assert mock_job.params["tipoFiltro"] == "V"

    def test_incremental_sets_delete_period(self, mock_job, mock_log, mock_mapping_with_date):
        """incremental com mapping.date_col → popula _delete_period."""
        mock_job.incremental_config = {
            "enabled": True,
            "days_to_load": 7,
            "date_param_start": "dataInicial"
        }

        with patch('core.main.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2026, 6, 20)
            mock_dt.side_effect = lambda *a, **k: datetime(*a, **k)
            _preprocess_job_config(mock_job, mock_log, mock_mapping_with_date)

        assert hasattr(mock_job, '_delete_period')
        assert mock_job._delete_period["date_col"] == "DataEmissao"
        assert mock_job._delete_period["start_date"] == "2026-06-13"

    def test_incremental_disabled(self, mock_job, mock_log):
        """incremental com enabled=False → nada acontece."""
        mock_job.incremental_config = {
            "enabled": False,
            "days_to_load": 7,
            "date_param_start": "dataInicial"
        }
        mock_job.params = None

        _preprocess_job_config(mock_job, mock_log)

        # params continua None porque incremental está desabilitado
        assert mock_job.params is None

    def test_incremental_no_param_start(self, mock_job, mock_log):
        """incremental sem date_param_start → não calcula datas."""
        mock_job.incremental_config = {
            "enabled": True,
            "days_to_load": 7
        }
        mock_job.params = None

        _preprocess_job_config(mock_job, mock_log)

        # Sem param_start, não há nada para injetar
        assert mock_job.params is None


# ============================================================================
# 4. _restore_job_defaults()
# ============================================================================
class TestRestoreJobDefaults:
    """Testes de restauração de valores originais do job_spec."""

    def test_restores_all_fields(self, mock_job):
        """Restaura todos os 4 campos: delete_insert, incremental, param_sequence, params."""
        # Configura valores originais
        mock_job._original_delete_insert = False
        mock_job._original_incremental = {"enabled": True, "days_to_load": 7}
        mock_job._original_param_sequence = None
        mock_job._original_params = {"key": "value"}

        # Modifica os campos (simula pré-processamento)
        mock_job.delete_insert = True
        mock_job.incremental_config = {"enabled": False}
        mock_job.param_sequence = [{"dataInicial": "2026-01-01"}]
        mock_job.params = {"dataInicial": "2026-06-13"}

        # Restaura
        _restore_job_defaults(mock_job)

        # Verifica restauração
        assert mock_job.delete_insert is False
        assert mock_job.incremental_config == {"enabled": True, "days_to_load": 7}
        assert mock_job.param_sequence is None
        assert mock_job.params == {"key": "value"}

    def test_idempotent_no_originals(self, mock_job):
        """Sem atributos _original_* → não异常, nada é modificado."""
        mock_job.delete_insert = True
        mock_job.params = {"any": "thing"}

        # Não deve异常 mesmo sem _original_*
        _restore_job_defaults(mock_job)

        # Valores não são alterados (não há originals para restaurar)
        assert mock_job.delete_insert is True
        assert mock_job.params == {"any": "thing"}

    def test_skips_incremental_if_none(self, mock_job):
        """_original_incremental existe mas incremental_config=None → skip sem异常."""
        mock_job._original_incremental = None
        mock_job.incremental_config = None

        # Não deve异常
        _restore_job_defaults(mock_job)

        # incremental_config continua None
        assert mock_job.incremental_config is None
