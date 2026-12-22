"""
test_datamat_private.py — Testes unitários para os metodos privados do pipeline ETL.

Cobre: _extract, _normalize_data, _prepare_and_map, _deduplicate, _validate,
       _transform, _get_effective_keys, _to_mysql_date_format, _get_temp_table_name,
       _load, _execute_load, _coerce_df_types_from_db_schema, _append_to_db,
       _save_df_to_excel.
"""
import os
import pytest
import pandas as pd
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock, call
from sqlalchemy import create_engine, text

from core.datamat import DataMat, DataMatConfig
from core.errors.exceptions import (
    ConfigurationError, AuthenticationError, DataExtractionError,
    DataValidationError, DataLoadError
)
from core.models import Job


# ============================================================================
# Helpers
# ============================================================================
def _make_config(**overrides):
    defaults = {
        "ingest_if_exists": "append",
        "ingest_chunksize": 2000,
        "ingest_method": "multi",
        "etl_log_table": "tbInfra_LogCargaErros",
    }
    defaults.update(overrides)
    return DataMatConfig(**defaults)


def _make_real_engine():
    return create_engine("sqlite:///:memory:")


def _make_job(name="Test Job", **overrides):
    defaults = dict(
        name=name, type="file", map_id="test",
        db_name="DB_STG", table="tbSTG_Test", file="test.csv",
        delete_insert=False, incremental_config=None,
        param_sequence=None, params=None
    )
    defaults.update(overrides)
    return Job(**defaults)


def _make_mapping(columns=None, key_cols=None, _key_cols_unset=False, **overrides):
    mapping = Mock()
    mapping.src_to_tgt = columns or {"id": "ID", "val": "Val"}
    if _key_cols_unset:
        del mapping.key_cols
    else:
        mapping.key_cols = key_cols if key_cols is not None else ["ID"]
    mapping.date_col = None
    mapping.compare_cols = None
    mapping.validation_rules = {}
    mapping.line_number_column = None
    mapping.line_number_parent_col = None
    mapping.meta_cols = []
    mapping.meta_prefix = None
    mapping.line_number_start = 1
    mapping.record_path = None
    for k, v in overrides.items():
        setattr(mapping, k, v)
    return mapping


def _make_datamat_with_mock_strategy():
    engine = _make_real_engine()
    cfg = _make_config()
    mock_strategy = Mock()
    with patch.dict("core.datamat.STRATEGY_MAP", {"sqlite": mock_strategy}):
        dm = DataMat(engine, cfg)
    return dm, engine, mock_strategy


# ============================================================================
# 1. _extract
# ============================================================================
class TestExtract:
    """Testes do metodo _extract()."""

    def test_extract_success(self):
        """Adapter retorna lista → retorna os dados."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        adapter = Mock()
        adapter.extract_raw.return_value = [{"id": 1, "val": "a"}]

        result = dm._extract(adapter, "TestJob")

        assert result == [{"id": 1, "val": "a"}]
        adapter.extract_raw.assert_called_once()

    def test_extract_auth_error_reraised(self):
        """AuthenticationError é re-raise (não envolvido em DataExtractionError)."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        adapter = Mock()
        adapter.extract_raw.side_effect = AuthenticationError("token expired")

        with pytest.raises(AuthenticationError):
            dm._extract(adapter, "TestJob")

    def test_extract_generic_error_wrapped(self):
        """Exceção genérica é envolvida em DataExtractionError."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        adapter = Mock()
        adapter.extract_raw.side_effect = RuntimeError("connection reset")

        with pytest.raises(DataExtractionError):
            dm._extract(adapter, "TestJob")

    def test_min_rows_rejects_empty_api_result(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        adapter = Mock()
        adapter.extract_raw.return_value = []

        with pytest.raises(DataExtractionError, match="mínimo esperado: 1"):
            dm._extract_and_transform(adapter, _make_job(type="api", min_rows=1), None, "TestJob")

    def test_empty_result_remains_valid_when_allowed(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        adapter = Mock()
        adapter.extract_raw.return_value = []

        result = dm._extract_and_transform(adapter, _make_job(type="api"), None, "TestJob")
        assert result.empty


# ============================================================================
# 2. _normalize_data
# ============================================================================
class TestNormalizeData:
    """Testes do metodo _normalize_data()."""

    def test_flat_data_no_record_path(self):
        """Dados flat (sem record_path) → pd.json_normalize simples."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(record_path=None)
        raw_data = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]

        df = dm._normalize_data(raw_data, mapping, "TestJob")

        assert len(df) == 2
        assert "id" in df.columns
        assert "name" in df.columns

    def test_nested_record_path(self):
        """Dados com record_path='data.items' → json_normalize com record_path."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(record_path="data.items")
        raw_data = [
            {"data": {"items": [{"id": 1}, {"id": 2}]}},
            {"data": {"items": [{"id": 3}]}},
        ]

        df = dm._normalize_data(raw_data, mapping, "TestJob")

        assert len(df) == 3
        assert "id" in df.columns

    def test_line_number_column_injection(self):
        """line_number_column injeta indice sequencial."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(
            record_path="items",
            line_number_column="ItemLinha",
            line_number_start=1
        )
        raw_data = [{"items": [{"id": 1}, {"id": 2}]}]

        df = dm._normalize_data(raw_data, mapping, "TestJob")

        assert "ItemLinha" in df.columns
        assert df["ItemLinha"].tolist() == [1, 2]

    def test_empty_data_returns_empty_df(self):
        """Dados vazios → DataFrame vazio."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(record_path="data.items")

        df = dm._normalize_data([], mapping, "TestJob")

        assert df.empty

    def test_record_path_not_found(self):
        """record_path inexistente → DataFrame vazio."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(record_path="nonexistent.path")
        raw_data = [{"other": "data"}]

        df = dm._normalize_data(raw_data, mapping, "TestJob")

        assert df.empty


# ============================================================================
# 3. _prepare_and_map
# ============================================================================
class TestPrepareAndMap:
    """Testes do metodo _prepare_and_map()."""

    def test_normal_mapping(self):
        """Colunas existem → rename conforme src_to_tgt."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(columns={"id": "ID", "val": "Val"})
        df = pd.DataFrame({"id": [1, 2], "val": ["a", "b"]})
        job = _make_job()

        result = dm._prepare_and_map(df, job, mapping, "TestJob")

        assert "ID" in result.columns
        assert "Val" in result.columns
        assert "id" not in result.columns

    def test_missing_source_column(self):
        """Coluna source faltando → adicionada com None."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(columns={"id": "ID", "missing_col": "Missing"})
        df = pd.DataFrame({"id": [1]})
        job = _make_job()

        result = dm._prepare_and_map(df, job, mapping, "TestJob")

        assert "Missing" in result.columns
        assert result["Missing"].isna().all()

    def test_none_mapping_raises(self):
        """mapping_spec None → ConfigurationError."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"id": [1]})
        job = _make_job()

        with pytest.raises(ConfigurationError):
            dm._prepare_and_map(df, job, None, "TestJob")

    def test_line_number_column_preserved(self):
        """line_number_column preservado mesmo nao estando em src_to_tgt."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(
            columns={"id": "ID"},
            line_number_column="ItemLinha"
        )
        df = pd.DataFrame({"id": [1], "ItemLinha": [10]})
        job = _make_job()

        result = dm._prepare_and_map(df, job, mapping, "TestJob")

        assert "ItemLinha" in result.columns
        assert result["ItemLinha"].tolist() == [10]


# ============================================================================
# 4. _deduplicate
# ============================================================================
class TestDeduplicate:
    """Testes do metodo _deduplicate()."""

    def test_removes_duplicates(self):
        """Duplicatas são removidas (keep='last')."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1, 1, 2], "Val": ["a", "b", "c"]})

        result = dm._deduplicate(df, ["ID"], "TestJob")

        assert len(result) == 2
        assert result[result["ID"] == 1]["Val"].values[0] == "b"

    def test_empty_df_returns_empty(self):
        """DataFrame vazio → retorna vazio."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame()

        result = dm._deduplicate(df, ["ID"], "TestJob")

        assert result.empty

    def test_no_keys_returns_as_is(self):
        """Keys vazia → retorna sem dedup."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1, 1]})

        result = dm._deduplicate(df, [], "TestJob")

        assert len(result) == 2


# ============================================================================
# 5. _validate
# ============================================================================
class TestValidate:
    """Testes do metodo _validate()."""

    def test_no_rules_no_error(self):
        """Sem validation_rules e sem keys → não levanta exceção."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(validation_rules={}, key_cols=[])
        df = pd.DataFrame({"id": [1]})

        dm._validate(df, [], mapping, "TestJob")

    def test_valid_data_passes(self):
        """Dados válidos → não levanta exceção."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(
            validation_rules={"ID": {"dtype": "int64"}},
            key_cols=["ID"]
        )
        df = pd.DataFrame({"ID": [1, 2]})

        dm._validate(df, ["ID"], mapping, "TestJob")

    def test_invalid_data_raises(self):
        """Dados inválidos (pandera) → DataValidationError."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(
            validation_rules={"ID": {"dtype": "int64", "nullable": False}},
            key_cols=["ID"]
        )
        df = pd.DataFrame({"ID": [None, None]})

        with pytest.raises(DataValidationError):
            dm._validate(df, ["ID"], mapping, "TestJob")


# ============================================================================
# 6. _transform
# ============================================================================
class TestTransform:
    """Testes do metodo _transform() (hook de transformação)."""

    def test_passthrough(self):
        """Hook retorna DataFrame identico."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"id": [1, 2], "val": ["a", "b"]})

        result = dm._transform(df, "TestJob")

        assert result is df
        assert len(result) == 2


# ============================================================================
# 7. _get_effective_keys
# ============================================================================
class TestGetEffectiveKeys:
    """Testes do metodo _get_effective_keys()."""

    def test_string_key_becomes_list(self):
        """key_cols string → converte para lista."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(key_cols="ID")
        job = _make_job()

        result = dm._get_effective_keys(job, mapping)

        assert result == ["ID"]
        assert isinstance(result, list)

    def test_line_number_column_added(self):
        """line_number_column presente → adicionado às keys."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(key_cols=["ID"], line_number_column="ItemLinha")
        job = _make_job()

        result = dm._get_effective_keys(job, mapping)

        assert "ID" in result
        assert "ItemLinha" in result

    def test_line_number_column_none(self):
        """line_number_column None → retorna so key_cols."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        mapping = _make_mapping(key_cols=["ID"], line_number_column=None)
        job = _make_job()

        result = dm._get_effective_keys(job, mapping)

        assert result == ["ID"]


# ============================================================================
# 8. _to_mysql_date_format
# ============================================================================
class TestToMysqlDateFormat:
    """Testes do metodo _to_mysql_date_format()."""

    def test_dd_mm_yyyy(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        assert dm._to_mysql_date_format("%d/%m/%Y") == "%d/%m/%Y"

    def test_dd_mm_yyyy_hh_mm(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        assert dm._to_mysql_date_format("%d/%m/%Y %H:%M") == "%d/%m/%Y %H:%i"

    def test_yyyy_mm_dd(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        assert dm._to_mysql_date_format("%Y-%m-%d") == "%Y-%m-%d"

    def test_yyyy_mm_dd_hh_mm_ss(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        assert dm._to_mysql_date_format("%Y-%m-%d %H:%M:%S") == "%Y-%m-%d %H:%i:%S"

    def test_yyyy_mm_dd_hh_mm(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        assert dm._to_mysql_date_format("%Y-%m-%d %H:%M") == "%Y-%m-%d %H:%i"

    def test_unknown_format_defaults(self):
        dm, _, _ = _make_datamat_with_mock_strategy()
        assert dm._to_mysql_date_format("unknown") == "%Y-%m-%d"


# ============================================================================
# 9. _get_temp_table_name
# ============================================================================
class TestGetTempTableName:
    """Testes do metodo _get_temp_table_name()."""

    def test_format(self):
        """Formato: temp_{hash8}_{uuid8}."""
        dm, _, _ = _make_datamat_with_mock_strategy()

        result = dm._get_temp_table_name("TestJob")

        parts = result.split("_")
        assert parts[0] == "temp"
        assert len(parts[1]) == 8  # sha1 hash prefix
        assert len(parts[2]) == 8  # uuid prefix

    def test_uniqueness(self):
        """Dois calls com mesmo job_name → nomes diferentes."""
        dm, _, _ = _make_datamat_with_mock_strategy()

        name1 = dm._get_temp_table_name("TestJob")
        name2 = dm._get_temp_table_name("TestJob")

        assert name1 != name2


# ============================================================================
# 10. _load
# ============================================================================
class TestLoad:
    """Testes do metodo _load()."""

    def test_empty_df_returns_zero(self):
        """DataFrame vazio → retorna (0, 0)."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame()
        job = _make_job()
        mapping = _make_mapping()

        result = dm._load(df, job, mapping, "TestJob")

        assert result == (0, 0)

    def test_missing_schema_raises(self):
        """Variavel de ambiente do schema ausente → ConfigurationError."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"id": [1]})
        job = _make_job(db_name="DB_INEXISTENTE")
        mapping = _make_mapping()

        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ConfigurationError):
                dm._load(df, job, mapping, "TestJob")

    def test_with_conn_uses_provided(self):
        """conn fornecido → não abre nova conexão."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1]})
        job = _make_job(delete_insert=True)
        mapping = _make_mapping()

        mock_conn = Mock()
        mock_result = Mock()
        mock_result.rowcount = 1
        mock_conn.execute.return_value = mock_result

        with patch.object(pd.DataFrame, "to_sql"):
            with patch.dict(os.environ, {"DB_STG": "testdb"}):
                dm._load(df, job, mapping, "TestJob", conn=mock_conn)

        # DELETE FROM foi chamado
        delete_call = mock_conn.execute.call_args_list[0]
        assert "DELETE FROM" in delete_call[0][0].text


# ============================================================================
# 11. _execute_load
# ============================================================================
class TestExecuteLoad:
    """Testes do metodo _execute_load()."""

    def test_delete_insert_mode(self):
        """Modo delete_insert: DELETE FROM + append."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1], "Val": ["a"]})
        job = _make_job(delete_insert=True)
        mapping = _make_mapping()

        mock_conn = Mock()
        mock_result = Mock()
        mock_result.rowcount = 1
        mock_conn.execute.return_value = mock_result

        with patch.object(pd.DataFrame, "to_sql"):
            inserted, updated = dm._execute_load(
                df, job, mapping, "TestJob", "testdb", mock_conn
            )

        # DELETE FROM foi chamado
        delete_call = mock_conn.execute.call_args_list[0]
        assert "DELETE FROM" in delete_call[0][0].text
        assert inserted >= 0

    def test_delete_period_mode(self):
        """Modo delete_period: DELETE WHERE + MERGE."""
        dm, _, mock_strategy = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1], "Val": ["a"]})
        job = _make_job()
        job._delete_period = {
            "date_col": "Data",
            "start_date": "2024-01-01",
            "date_format": "%Y-%m-%d"
        }
        mapping = _make_mapping()

        mock_conn = Mock()
        mock_result = Mock()
        mock_result.rowcount = 1
        mock_conn.execute.return_value = mock_result
        mock_strategy.execute_merge.return_value = (1, 0)

        with patch.object(pd.DataFrame, "to_sql"):
            inserted, updated = dm._execute_load(
                df, job, mapping, "TestJob", "testdb", mock_conn
            )

        # DELETE WHERE com STR_TO_DATE foi chamado
        delete_call = mock_conn.execute.call_args_list[0]
        assert "DELETE FROM" in delete_call[0][0].text
        assert "STR_TO_DATE" in delete_call[0][0].text

    def test_mysql_merge_uses_transaction_safe_temporary_table(self):
        """DDL da tabela de apoio não deve confirmar o DELETE do período no MySQL."""
        dm, _, mock_strategy = _make_datamat_with_mock_strategy()
        dm.dialect = "mysql"
        df = pd.DataFrame({"ID": [1], "Val": ["a"]})
        job = _make_job()
        job._delete_period = {
            "date_col": "Data", "start_date": "2024-01-01", "date_format": "%Y-%m-%d"
        }
        mapping = _make_mapping()
        conn = Mock()
        mock_strategy.execute_merge.return_value = (1, 0)

        with (
            patch.object(dm, "_coerce_df_types_from_db_schema", return_value=df),
            patch.object(pd.DataFrame, "to_sql") as to_sql,
        ):
            assert dm._execute_load(df, job, mapping, "TestJob", "testdb", conn) == (1, 0)

        statements = [call.args[0].text for call in conn.execute.call_args_list]
        assert statements[0].startswith("DELETE FROM")
        assert statements[1].startswith("CREATE TEMPORARY TABLE")
        assert statements[-1].startswith("DROP TEMPORARY TABLE")
        assert to_sql.call_args.kwargs["if_exists"] == "append"

    def test_line_number_parent_col_delete(self):
        """line_number_parent_col: DELETE por IDs pais."""
        dm, _, mock_strategy = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ParentId": ["P1", "P2"], "ID": [1, 2]})
        job = _make_job()
        mapping = _make_mapping(line_number_parent_col="ParentId")

        mock_conn = Mock()
        mock_result = Mock()
        mock_result.rowcount = 2
        mock_conn.execute.return_value = mock_result
        mock_strategy.execute_merge.return_value = (2, 0)

        with patch.object(pd.DataFrame, "to_sql"):
            inserted, updated = dm._execute_load(
                df, job, mapping, "TestJob", "testdb", mock_conn
            )

        # DELETE por IDs pais foi chamado antes do MERGE
        calls = [str(c[0][0].text) for c in mock_conn.execute.call_args_list]
        delete_by_id_calls = [c for c in calls if "ParentId" in c and "DELETE" in c]
        assert len(delete_by_id_calls) > 0

    def test_no_keys_appends(self):
        """Sem keys → _append_to_db."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1]})
        job = _make_job()
        mapping = _make_mapping(key_cols=[], _key_cols_unset=False)

        mock_conn = Mock()

        with patch.object(pd.DataFrame, "to_sql"):
            inserted, updated = dm._execute_load(
                df, job, mapping, "TestJob", "testdb", mock_conn
            )

        # to_sql foi chamado (append)
        assert inserted == 1
        assert updated == 0


# ============================================================================
# 12. _coerce_df_types_from_db_schema
# ============================================================================
class TestCoerceDfTypes:
    """Testes do metodo _coerce_df_types_from_db_schema()."""

    def test_text_column_removes_dot_zero(self):
        """Coluna TEXT: '123.0' → '123'."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"name": ["123.0", "456.0", "abc"]})

        mock_conn = Mock()
        mock_insp = Mock()
        mock_insp.get_columns.return_value = [
            {"name": "name", "type": "VARCHAR"}
        ]

        with patch("core.datamat.inspect", return_value=mock_insp):
            result = dm._coerce_df_types_from_db_schema(
                df, "test_table", "testdb", mock_conn, "TestJob"
            )

        assert result["name"].iloc[0] == "123"
        assert result["name"].iloc[2] == "abc"

    def test_int_column_coerced(self):
        """Coluna INT → Int64."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"count": ["1", "2", "3"]})

        mock_conn = Mock()
        mock_insp = Mock()
        mock_insp.get_columns.return_value = [
            {"name": "count", "type": "INT"}
        ]

        with patch("core.datamat.inspect", return_value=mock_insp):
            result = dm._coerce_df_types_from_db_schema(
                df, "test_table", "testdb", mock_conn, "TestJob"
            )

        assert pd.api.types.is_extension_array_dtype(result["count"])

    def test_inspect_failure_returns_original(self):
        """Falha no inspect → retorna df original."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"col": [1, 2]})

        mock_conn = Mock()

        with patch("core.datamat.inspect", side_effect=Exception("no inspect")):
            result = dm._coerce_df_types_from_db_schema(
                df, "test_table", "testdb", mock_conn, "TestJob"
            )

        assert result is df


# ============================================================================
# 13. _append_to_db
# ============================================================================
class TestAppendToDb:
    """Testes do metodo _append_to_db()."""

    def test_calls_to_sql(self):
        """Chama df.to_sql com params corretos."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1, 2], "Val": ["a", "b"]})

        mock_conn = Mock()

        with patch.object(pd.DataFrame, "to_sql") as mock_to_sql:
            inserted, updated = dm._append_to_db(df, "tbTest", "testdb", mock_conn)

        mock_to_sql.assert_called_once()
        assert inserted == 2
        assert updated == 0

    def test_returns_row_count(self):
        """Retorna (len(df), 0)."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"A": range(50)})

        mock_conn = Mock()

        with patch.object(pd.DataFrame, "to_sql"):
            inserted, updated = dm._append_to_db(df, "tbTest", None, mock_conn)

        assert inserted == 50
        assert updated == 0


# ============================================================================
# 14. _save_df_to_excel
# ============================================================================
class TestSaveDfToExcel:
    """Testes do metodo _save_df_to_excel()."""

    def test_creates_excel_file(self):
        """Cria arquivo .xlsx no caminho correto."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1, 2], "Val": ["a", "b"]})

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            dm._save_df_to_excel(df, "TEST_TENANT", "TestJob", root)

            expected_path = root / "tenants" / "TEST_TENANT" / "data" / "TestJob.xlsx"
            assert expected_path.exists()

    def test_failure_raises_dataload_error(self):
        """Falha ao salvar → DataLoadError."""
        dm, _, _ = _make_datamat_with_mock_strategy()
        df = pd.DataFrame({"ID": [1]})

        with patch.object(pd.DataFrame, "to_excel", side_effect=PermissionError("denied")):
            with pytest.raises(DataLoadError):
                dm._save_df_to_excel(df, "TEST", "Job", Path("/nonexistent"))
