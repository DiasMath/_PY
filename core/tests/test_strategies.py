"""
test_strategies.py — Testes unitários para MySQLStrategy (IODKU e Legacy merge).

Estes testes validam a geração de SQL e a lógica de cálculo de rowcount
para as duas estratégias de merge do MySQL:
1. IODKU: INSERT ON DUPLICATE KEY UPDATE (ativo, exige Unique Key)
2. Legacy: UPDATE + INSERT (seguro para tabelas sem Unique Key)

Como o SQL gerado é MySQL-específico (<=>, ON DUPLICATE KEY UPDATE,
UPDATE ... JOIN), NÃO é possível usar SQLite para executar. Portanto,
fazemos mock de conn.execute() e verificamos a string SQL gerada via
conn.execute.call_args[0][0].text.

Cobertura de branches:
- IODKU: SQL correto, INSERT IGNORE, compare_cols, rowcount (insert/update/mixed)
- Legacy: 2 statements (UPDATE+INSERT), spaceship JOIN, LEFT JOIN, schema
- Dispatch: default=legacy, iodku rota corretamente
"""
import pytest
import pandas as pd
from unittest.mock import Mock, call

from core.db_strategies import MySQLStrategy


# ============================================================================
# Helper: cria instância reutilizável
# ============================================================================
@pytest.fixture
def strategy():
    """Instância MySQLStrategy para todos os testes."""
    return MySQLStrategy()


@pytest.fixture
def mock_conn():
    """Mock de Connection com result padrão (rowcount=2)."""
    conn = Mock()
    mock_result = Mock()
    mock_result.rowcount = 2
    conn.execute.return_value = mock_result
    return conn


# ============================================================================
# 1. IODKU — Geração de SQL
# ============================================================================
class TestIODKU:
    """Testes da estratégia INSERT ON DUPLICATE KEY UPDATE."""

    def test_generates_correct_sql(self, strategy, mock_conn):
        """IODKU com compare_cols=['nome'] → SQL tem ON DUPLICATE KEY UPDATE."""
        df = pd.DataFrame({'id': [1, 2], 'nome': ['A', 'B']})
        mock_conn.execute.return_value.rowcount = 3  # 1 ins + 1 upd

        strategy._execute_iodku_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], ['nome'], None
        )

        sql = mock_conn.execute.call_args[0][0].text
        assert 'INSERT INTO' in sql
        assert 'ON DUPLICATE KEY UPDATE' in sql
        assert '`nome` = VALUES(`nome`)' in sql

    def test_no_compare_cols_uses_insert_ignore(self, strategy, mock_conn):
        """compare_cols=[] → INSERT IGNORE (nada a atualizar)."""
        df = pd.DataFrame({'id': [1, 2]})
        mock_conn.execute.return_value.rowcount = 2

        strategy._execute_iodku_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], [], None
        )

        sql = mock_conn.execute.call_args[0][0].text
        assert 'INSERT IGNORE INTO' in sql
        assert 'ON DUPLICATE KEY UPDATE' not in sql

    def test_with_explicit_compare_cols(self, strategy, mock_conn):
        """compare_cols=['valor'] → atualiza apenas 'valor'."""
        df = pd.DataFrame({'id': [1], 'nome': ['A'], 'valor': [100]})
        mock_conn.execute.return_value.rowcount = 2  # 1 update

        strategy._execute_iodku_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], ['valor'], None
        )

        sql = mock_conn.execute.call_args[0][0].text
        assert '`valor` = VALUES(`valor`)' in sql
        assert '`nome`' not in sql.split('ON DUPLICATE KEY UPDATE')[1]

    def test_compare_cols_none_defaults_to_all_non_key(self, strategy, mock_conn):
        """compare_cols=None → atualiza todas as colunas exceto keys."""
        df = pd.DataFrame({'id': [1], 'nome': ['A'], 'valor': [100]})
        mock_conn.execute.return_value.rowcount = 2

        strategy._execute_iodku_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], None, None
        )

        sql = mock_conn.execute.call_args[0][0].text
        update_clause = sql.split('ON DUPLICATE KEY UPDATE')[1]
        assert '`nome` = VALUES(`nome`)' in update_clause
        assert '`valor` = VALUES(`valor`)' in update_clause

    def test_with_schema_prefix(self, strategy, mock_conn):
        """schema='mydb' → target = `mydb`.`tbTarget`."""
        df = pd.DataFrame({'id': [1]})
        mock_conn.execute.return_value.rowcount = 2

        strategy._execute_iodku_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], [], 'mydb'
        )

        sql = mock_conn.execute.call_args[0][0].text
        assert '`mydb`.`tbTarget`' in sql


# ============================================================================
# 2. IODKU — Rowcount calculation
# ============================================================================
class TestIODKURowcount:
    """Testes da lógica de cálculo de inserted/updated a partir do rowcount MySQL.

    Lógica MySQL IODKU:
    - rowcount=1 por INSERT (novo registro)
    - rowcount=2 por UPDATE (registro existente)
    - rowcount=0 por IDÊNTICO (sem mudança)
    """

    def test_all_inserts(self, strategy, mock_conn):
        """2 inserts novos: rc=2, total=2 → inserted=2, updated=0."""
        df = pd.DataFrame({'id': [1, 2], 'nome': ['A', 'B']})
        mock_conn.execute.return_value.rowcount = 2  # 1+1=2

        inserted, updated = strategy._execute_iodku_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        assert inserted == 2
        assert updated == 0

    def test_all_updates(self, strategy, mock_conn):
        """2 updates: rc=4, total=2 → inserted=0, updated=2."""
        df = pd.DataFrame({'id': [1, 2], 'nome': ['A', 'B']})
        mock_conn.execute.return_value.rowcount = 4  # 2+2=4

        inserted, updated = strategy._execute_iodku_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        assert inserted == 0
        assert updated == 2

    def test_mixed_insert_and_update(self, strategy, mock_conn):
        """1 insert + 1 update: rc=3, total=2 → inserted=1, updated=1."""
        df = pd.DataFrame({'id': [1, 2], 'nome': ['A', 'B']})
        mock_conn.execute.return_value.rowcount = 3  # 1+2=3

        inserted, updated = strategy._execute_iodku_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        assert inserted == 1
        assert updated == 1

    def test_zero_rowcount(self, strategy, mock_conn):
        """2 idênticos: rc=0, total=2 → inserted=0, updated=0."""
        df = pd.DataFrame({'id': [1, 2], 'nome': ['A', 'B']})
        mock_conn.execute.return_value.rowcount = 0

        inserted, updated = strategy._execute_iodku_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        assert inserted == 0
        assert updated == 0


# ============================================================================
# 3. Legacy — Geração de SQL
# ============================================================================
class TestLegacy:
    """Testes da estratégia UPDATE + INSERT (legado)."""

    def test_generates_two_statements(self, strategy, mock_conn):
        """Legacy executa 2 statements: UPDATE + INSERT."""
        df = pd.DataFrame({'id': [1], 'nome': ['A']})
        mock_conn.execute.return_value.rowcount = 1

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], None, None
        )

        assert mock_conn.execute.call_count == 2

    def test_update_has_spaceship_join(self, strategy, mock_conn):
        """UPDATE SQL usa operador <=> (spaceship) no JOIN."""
        df = pd.DataFrame({'id': [1], 'nome': ['A']})
        mock_conn.execute.return_value.rowcount = 1

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], None, None
        )

        update_sql = mock_conn.execute.call_args_list[0][0][0].text
        assert '<=>' in update_sql
        assert 'UPDATE' in update_sql

    def test_insert_has_left_join(self, strategy, mock_conn):
        """INSERT SQL usa LEFT JOIN + WHERE IS NULL."""
        df = pd.DataFrame({'id': [1], 'nome': ['A']})
        mock_conn.execute.return_value.rowcount = 1

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], None, None
        )

        insert_sql = mock_conn.execute.call_args_list[1][0][0].text
        assert 'LEFT JOIN' in insert_sql
        assert 'IS NULL' in insert_sql
        assert 'INSERT INTO' in insert_sql

    def test_with_schema_prefix(self, strategy, mock_conn):
        """schema='mydb' → target = `mydb`.`tbTarget` em UPDATE e INSERT."""
        df = pd.DataFrame({'id': [1], 'nome': ['A']})
        mock_conn.execute.return_value.rowcount = 1

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp_test', 'tbTarget', ['id'], None, 'mydb'
        )

        update_sql = mock_conn.execute.call_args_list[0][0][0].text
        insert_sql = mock_conn.execute.call_args_list[1][0][0].text
        assert '`mydb`.`tbTarget`' in update_sql
        assert '`mydb`.`tbTarget`' in insert_sql

    def test_no_compare_cols_returns_select_zero(self, strategy, mock_conn):
        """compare_cols=None + só keys → UPDATE retorna SELECT 0 (nada a atualizar)."""
        df = pd.DataFrame({'id': [1, 2]})
        mock_conn.execute.return_value.rowcount = 0

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        update_sql = mock_conn.execute.call_args_list[0][0][0].text
        assert 'SELECT 0' in update_sql

    def test_compare_cols_passed_correctly(self, strategy, mock_conn):
        """compare_cols=['nome'] → UPDATE SET usa apenas 'nome'."""
        df = pd.DataFrame({'id': [1], 'nome': ['A'], 'valor': [100]})
        mock_conn.execute.return_value.rowcount = 1

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], ['nome'], None
        )

        update_sql = mock_conn.execute.call_args_list[0][0][0].text
        assert 'stg.`nome` = temp.`nome`' in update_sql
        assert 'stg.`valor`' not in update_sql

    def test_insert_uses_first_key_in_where(self, strategy, mock_conn):
        """INSERT WHERE usa keys[0] IS NULL."""
        df = pd.DataFrame({'id': [1], 'nome': ['A']})
        mock_conn.execute.return_value.rowcount = 1

        strategy._execute_legacy_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        insert_sql = mock_conn.execute.call_args_list[1][0][0].text
        assert 'stg.`id` IS NULL' in insert_sql


# ============================================================================
# 4. Dispatch — Rotação de modo
# ============================================================================
class TestMergeDispatch:
    """Testes de rotação execute_merge() → método correto."""

    def test_default_mode_is_legacy(self, strategy, mock_conn):
        """Sem merge_mode → rota para legacy."""
        df = pd.DataFrame({'id': [1]})
        mock_conn.execute.return_value.rowcount = 1

        strategy.execute_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None
        )

        # Legacy faz 2 chamadas (UPDATE + INSERT)
        assert mock_conn.execute.call_count == 2

    def test_iodku_mode_routes_to_iodku(self, strategy, mock_conn):
        """merge_mode='iodku' → rota para IODKU (1 chamada)."""
        df = pd.DataFrame({'id': [1]})
        mock_conn.execute.return_value.rowcount = 1

        strategy.execute_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None,
            merge_mode='iodku'
        )

        # IODKU faz 1 chamada
        assert mock_conn.execute.call_count == 1

    def test_explicit_legacy_mode(self, strategy, mock_conn):
        """merge_mode='legacy' → rota para legacy."""
        df = pd.DataFrame({'id': [1]})
        mock_conn.execute.return_value.rowcount = 1

        strategy.execute_merge(
            mock_conn, df, 'tmp', 'tbT', ['id'], None, None,
            merge_mode='legacy'
        )

        assert mock_conn.execute.call_count == 2


# ============================================================================
# 5. execute_procedure — Stored Procedure
# ============================================================================
class TestExecuteProcedure:
    """Testes do metodo execute_procedure()."""

    def test_with_out_params(self, strategy, mock_conn):
        """use_out_params=True → CALL + SELECT @params."""
        proc_config = {
            "sql": "sp_carga",
            "use_out_params": True,
            "params": {"p_data": "2024-01-01"}
        }
        mock_select_result = Mock()
        mock_select_result.fetchone.return_value = (10, 5)
        mock_conn.execute.side_effect = [Mock(), mock_select_result]

        inserted, updated = strategy.execute_procedure(mock_conn, proc_config)

        assert inserted == 10
        assert updated == 5
        assert mock_conn.execute.call_count == 2

    def test_without_out_params(self, strategy, mock_conn):
        """use_out_params=False → CALL sem SELECT, retorna (0, 0)."""
        proc_config = {
            "sql": "sp_carga",
            "use_out_params": False,
            "params": {}
        }
        mock_conn.execute.return_value = Mock()

        inserted, updated = strategy.execute_procedure(mock_conn, proc_config)

        assert inserted == 0
        assert updated == 0
        # Apenas 1 chamada (CALL), sem SELECT
        assert mock_conn.execute.call_count == 1

    def test_out_params_returns_none_fallback(self, strategy, mock_conn):
        """SELECT retorna None → fallback (0, 0)."""
        proc_config = {
            "sql": "sp_carga",
            "use_out_params": True,
            "params": {}
        }
        mock_select_result = Mock()
        mock_select_result.fetchone.return_value = None
        mock_conn.execute.side_effect = [Mock(), mock_select_result]

        inserted, updated = strategy.execute_procedure(mock_conn, proc_config)

        assert inserted == 0
        assert updated == 0

    def test_sql_error_raises(self, strategy, mock_conn):
        """Erro SQL → exceção propagada."""
        proc_config = {
            "sql": "sp_invalid",
            "use_out_params": True,
            "params": {}
        }
        mock_conn.execute.side_effect = Exception("Table not found")

        with pytest.raises(Exception, match="Table not found"):
            strategy.execute_procedure(mock_conn, proc_config)
