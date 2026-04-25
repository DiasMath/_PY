"""
TESTE DE DELETE + INSERT (Full e Incremental)

Simula:
- T1, T2: Dimensão (delete_insert - substitui tudo)
- T3, T4: Fato (delete_period - janela deslizante)
"""
from __future__ import annotations
import os
import sys
from pathlib import Path
from datetime import datetime, timedelta

import pandas as pd
from sqlalchemy import text, create_engine
from dataclasses import dataclass
from typing import Dict, List, Optional

project_root = Path(__file__).resolve().parents[2]
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from core.datamat import DataMat, DataMatConfig
from core.models import Job


DB_STG_VAR = "DB_STG_NAME"
TABLE_DIM = "tbSTG_DELETE_Dim"
TABLE_FATO = "tbSTG_DELETE_Fato"
TABLES = [TABLE_DIM, TABLE_FATO]


def load_test_envs(tenant_id: str):
    from dotenv import load_dotenv
    global_env = project_root / ".env"
    if global_env.exists():
        load_dotenv(dotenv_path=global_env, override=False)
    tenant_env = project_root / "tenants" / tenant_id / "config" / ".env"
    if tenant_env.exists():
        load_dotenv(dotenv_path=tenant_env, override=True)


def get_engine():
    db_url = os.getenv("DB_URL")
    stg_db_name = os.getenv("DB_STG_NAME")
    if stg_db_name and '{db}' in db_url:
        db_url = db_url.format(db=stg_db_name)
    return create_engine(db_url, pool_size=5, max_overflow=10, pool_recycle=1800, echo=False)


def create_table_dim(engine, table):
    """Tabela para testes de delete_insert (dimensão - sem date_col).

    NOT NULL constraint no campo 'valor' para forçar rollback em valores nulos.
    """
    with engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
        conn.execute(text(f"CREATE TABLE {table} (id INT PRIMARY KEY, valor VARCHAR(100) NOT NULL)"))


def create_table_fato(engine, table):
    """Tabela para testes de delete_period (fato - com date_col).

    UNIQUE constraint no campo 'valor' para forçar rollback em duplicados.
    """
    with engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
        conn.execute(text(f"CREATE TABLE {table} (id INT PRIMARY KEY, DataEmissao DATE, valor VARCHAR(100) UNIQUE)"))


def drop_table(engine, table):
    with engine.begin() as conn:
        try:
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
        except:
            pass


def count_rows(engine, table):
    try:
        with engine.begin() as conn:
            return conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
    except:
        return 0


def get_ids(engine, table):
    """Retorna lista de IDs na tabela."""
    try:
        with engine.begin() as conn:
            result = conn.execute(text(f"SELECT id FROM {table} ORDER BY id"))
            return [r[0] for r in result]
    except:
        return []


def insert_sql(engine, table, df):
    cols = ', '.join(df.columns)
    vals = ', '.join([f":{c}" for c in df.columns])
    sql = f"INSERT INTO {table} ({cols}) VALUES ({vals})"
    with engine.begin() as conn:
        for i, row in df.iterrows():
            conn.execute(text(sql), dict(row))


@dataclass
class TestMapping:
    src_to_tgt: Dict
    key_cols: List
    date_col: Optional[str] = None


MAPPINGS = {
    "map_delete_dim": TestMapping(
        src_to_tgt={"id": "id", "valor": "valor"},
        key_cols=["id"]
    ),
    "map_delete_fato": TestMapping(
        src_to_tgt={"id": "id", "DataEmissao": "DataEmissao", "valor": "valor"},
        key_cols=["id"],
        date_col="DataEmissao"
    ),
}


# =============================================================================
# TESTE 1: delete_insert NORMAL (Dimensão)
# =============================================================================
def test_1_delete_insert_normal(engine, datamat):
    """
    TESTE 1: delete_insert NORMAL

    Simula: Carga de dimensão com delete_insert=True
    Comportamento: DELETE full (remove tudo) + INSERT (substitui tudo)

    Setup:    Inserir 3 registros [id=1,2,3]
    Action:   Carregar 2 novos registros [id=10,11]
    Expected: DELETE remove [1,2,3], INSERT adiciona [10,11]
    Result:   2 registros na tabela, ids=[10,11]
    """
    print("\n[TESTE 1] delete_insert NORMAL")
    print("-" * 50)

    drop_table(engine, TABLE_DIM)
    create_table_dim(engine, TABLE_DIM)

    insert_sql(engine, TABLE_DIM, pd.DataFrame({'id': [1, 2, 3], 'valor': ['A', 'B', 'C']}))
    print(f"   Setup: {count_rows(engine, TABLE_DIM)} linhas (ids=[1,2,3])")

    job = Job(
        name="TEST1_delete_insert_normal",
        type="file",
        map_id="map_delete_dim",
        db_name="DB_STG_NAME",
        table=TABLE_DIM,
        delete_insert=True
    )
    mapping = MAPPINGS["map_delete_dim"]

    df_new = pd.DataFrame({'id': [10, 11], 'valor': ['X', 'Y']})
    ins, upd = datamat._load(df_new, job, mapping, job.name)

    rows = count_rows(engine, TABLE_DIM)
    ids = get_ids(engine, TABLE_DIM)

    print(f"   Result: {rows} linhas, ids={ids}")
    print(f"   Inserted: {ins}")

    passed = rows == 2 and set(ids) == {10, 11}
    print(f"   {'[OK]' if passed else '[X]'} Teste 1: {'PASSOU' if passed else 'FALHOU'}")
    return passed


# =============================================================================
# TESTE 2: delete_insert + ROLLBACK (Dimensão)
# =============================================================================
def test_2_delete_insert_rollback(engine, datamat):
    """
    TESTE 2: delete_insert + ROLLBACK

    Simula: Carga de dimensão que falha no meio
    Comportamento: Erro → transação faz rollback, dados voltam ao original

    Setup:    Inserir 3 registros com valores únicos
    Action:   Tentar inserir registro com valor NULL → falha na NOT NULL constraint
    Expected: ROLLBACK → 3 registros originais intactos
    Result:   3 registros na tabela, valores=['A','B','C']
    """
    print("\n[TESTE 2] delete_insert + ROLLBACK")
    print("-" * 50)

    drop_table(engine, TABLE_DIM)
    create_table_dim(engine, TABLE_DIM)

    insert_sql(engine, TABLE_DIM, pd.DataFrame({'id': [1, 2, 3], 'valor': ['A', 'B', 'C']}))
    rows_before = count_rows(engine, TABLE_DIM)
    ids_before = get_ids(engine, TABLE_DIM)
    print(f"   Setup: {rows_before} linhas, ids={ids_before}")

    job = Job(
        name="TEST2_delete_insert_rollback",
        type="file",
        map_id="map_delete_dim",
        db_name="DB_STG_NAME",
        table=TABLE_DIM,
        delete_insert=True
    )
    mapping = MAPPINGS["map_delete_dim"]

    # Força erro: valor None/NULL viola NOT NULL constraint
    df_with_error = pd.DataFrame({'id': [4, 5], 'valor': [None, 'N']})

    error_occurred = False
    try:
        datamat._load(df_with_error, job, mapping, job.name)
    except Exception as e:
        error_occurred = True
        print(f"   Erro capturado: {str(e)[:80]}...")

    rows_after = count_rows(engine, TABLE_DIM)
    ids_after = get_ids(engine, TABLE_DIM)

    print(f"   Result: {rows_after} linhas, ids={ids_after}")
    print(f"   Erro ocorreu: {error_occurred}")

    passed = error_occurred and rows_after == rows_before and ids_after == ids_before
    print(f"   {'[OK]' if passed else '[X]'} Teste 2: {'PASSOU' if passed else 'FALHOU'}")
    return passed


# =============================================================================
# TESTE 3: delete_period NORMAL (Fato - Janela Deslizante)
# =============================================================================
def test_3_delete_period_normal(engine, datamat):
    """
    TESTE 3: delete_period NORMAL (Janela Deslizante)

    Simula: Carga incremental de fato com delete_period
    Comportamento: DELETE WHERE date_col >= start_date + INSERT

    Setup:    id=1 (200d atrás = FORA período), id=2 (50d atrás = DENTRO período)
    Action:   Carregar id=3,4 (hoje) com período 90 dias
    Expected: DELETE remove id=2 (50d está no período), preserva id=1 (200d está fora)
    Result:   3 registros: id=1 (200d) + id=3,4 (novos)
    """
    print("\n[TESTE 3] delete_period NORMAL (Janela Deslizante)")
    print("-" * 50)

    drop_table(engine, TABLE_FATO)
    create_table_fato(engine, TABLE_FATO)

    d200 = (datetime.now() - timedelta(days=200)).date()
    d50 = (datetime.now() - timedelta(days=50)).date()

    insert_sql(engine, TABLE_FATO, pd.DataFrame({
        'id': [1, 2],
        'DataEmissao': [d200, d50],
        'valor': ['OLD200', 'OLD50']
    }))

    rows_before = count_rows(engine, TABLE_FATO)
    ids_before = get_ids(engine, TABLE_FATO)
    print(f"   Setup: {rows_before} linhas, ids={ids_before}")
    print(f"   - id=1: data={d200} (FORA período de 90d)")
    print(f"   - id=2: data={d50} (DENTRO período de 90d)")

    start_date = (datetime.now() - timedelta(days=90)).date()
    job = Job(
        name="TEST3_delete_period_normal",
        type="file",
        map_id="map_delete_fato",
        db_name="DB_STG_NAME",
        table=TABLE_FATO
    )
    job._delete_period = {"date_col": "DataEmissao", "start_date": str(start_date), "date_format": "%Y-%m-%d"}

    mapping = MAPPINGS["map_delete_fato"]
    today = datetime.now().date()

    df_new = pd.DataFrame({'id': [3, 4], 'DataEmissao': [today, today], 'valor': ['N1', 'N2']})
    ins, upd = datamat._load(df_new, job, mapping, job.name)

    rows_after = count_rows(engine, TABLE_FATO)
    ids_after = get_ids(engine, TABLE_FATO)

    print(f"   Result: {rows_after} linhas, ids={ids_after}")
    print(f"   Inserted: {ins}")

    passed = rows_after == 3 and 1 in ids_after and 2 not in ids_after and 3 in ids_after and 4 in ids_after
    print(f"   {'[OK]' if passed else '[X]'} Teste 3: {'PASSOU' if passed else 'FALHOU'}")
    return passed


# =============================================================================
# TESTE 4: delete_period + ROLLBACK (Fato)
# =============================================================================
def test_4_delete_period_rollback(engine, datamat):
    """
    TESTE 4: delete_period + ROLLBACK

    Simula: Carga incremental de fato que falha no meio
    Comportamento: Primeira carga OK, segunda falha → ROLLBACK

    Setup:    id=1 (200d = FORA), id=2 (50d = DENTRO)
    Action 1: Carregar id=3,4 (com data dentro do período = 80d) → SUCESSO
              - DELETE remove id=2 (no período)
              - INSERT adiciona id=3,4 (80d)
              - Result: 3 linhas (id=1[200d], id=3,4[80d])
    Action 2: Tentar carregar id=5,6 com data FORA do período E valor duplicado → FALHA
              - DELETE não remove dados da Action 1 (data=80d > data=120d)
              - INSERT viola UNIQUE constraint em 'NOVO_VALOR'
    Expected: ROLLBACK → volta para 3 linhas (estado antes do erro)
    Result:   3 registros, ids=[1,3,4]
    """
    print("\n[TESTE 4] delete_period + ROLLBACK")
    print("-" * 50)

    drop_table(engine, TABLE_FATO)
    create_table_fato(engine, TABLE_FATO)

    d200 = (datetime.now() - timedelta(days=200)).date()
    d50 = (datetime.now() - timedelta(days=50)).date()
    d120 = (datetime.now() - timedelta(days=120)).date()

    insert_sql(engine, TABLE_FATO, pd.DataFrame({
        'id': [1, 2],
        'DataEmissao': [d200, d50],
        'valor': ['OLD200', 'OLD50']
    }))
    with engine.begin() as conn:
        conn.execute(text(f"INSERT INTO {TABLE_FATO} (id, DataEmissao, valor) VALUES (99, '{d200}', 'VALOR_UNICO')"))

    rows_initial = count_rows(engine, TABLE_FATO)
    print(f"   Setup: {rows_initial} linhas (id=1[200d], id=2[50d], id=99[200d, valor_unico])")

    start_date = (datetime.now() - timedelta(days=90)).date()
    job = Job(
        name="TEST4_delete_period_rollback",
        type="file",
        map_id="map_delete_fato",
        db_name="DB_STG_NAME",
        table=TABLE_FATO
    )
    job._delete_period = {"date_col": "DataEmissao", "start_date": str(start_date), "date_format": "%Y-%m-%d"}

    mapping = MAPPINGS["map_delete_fato"]

    # Action 1: Primeira carga (sucesso) - usa data dentro do período (80d)
    d80 = (datetime.now() - timedelta(days=80)).date()
    print(f"   Action 1: Carregar id=3,4 (data={d80}, dentro do período)")

    df_success = pd.DataFrame({
        'id': [3, 4],
        'DataEmissao': [d80, d80],
        'valor': ['NOVO_A', 'NOVO_B']
    })
    datamat._load(df_success, job, mapping, job.name)

    rows_after_first = count_rows(engine, TABLE_FATO)
    ids_after_first = get_ids(engine, TABLE_FATO)
    print(f"   Result 1: {rows_after_first} linhas, ids={ids_after_first}")

    # Action 2: Segunda carga (falha)
    # Data FORA do período (120d) para que DELETE não remova os dados da Action 1
    # Mas usa valor 'VALOR_UNICO' que já existe no setup (viola UNIQUE constraint)
    print(f"   Action 2: Tentar carregar id=5,6 (data={d120}, FORA do período, valor duplicado)")

    df_with_error = pd.DataFrame({
        'id': [5, 6],
        'DataEmissao': [d120, d120],
        'valor': ['VALOR_UNICO', 'NOVO_C']
    })

    error_occurred = False
    try:
        datamat._load(df_with_error, job, mapping, job.name)
    except Exception as e:
        error_occurred = True
        print(f"   Erro capturado: {str(e)[:80]}...")

    rows_after_error = count_rows(engine, TABLE_FATO)
    ids_after_error = get_ids(engine, TABLE_FATO)

    print(f"   Result 2: {rows_after_error} linhas, ids={ids_after_error}")
    print(f"   Erro ocorreu: {error_occurred}")

    passed = error_occurred and rows_after_error == rows_after_first and ids_after_error == ids_after_first
    print(f"   {'[OK]' if passed else '[X]'} Teste 4: {'PASSOU' if passed else 'FALHOU'}")
    return passed


# =============================================================================
# EXECUTOR PRINCIPAL
# =============================================================================
def run_delete_tests():
    print("\n" + "=" * 60)
    print("TESTE DELETE + INSERT (Full e Incremental)")
    print("=" * 60)
    print("Simula: Dimensão (T1,T2) e Fato (T3,T4)")

    load_test_envs("LOJAJUNTOS")
    engine = get_engine()
    config = DataMatConfig(
        ingest_if_exists="append",
        ingest_chunksize=1000,
        ingest_method="multi",
        etl_log_table="tbETL_Log"
    )
    datamat = DataMat(engine, config)

    results = []
    try:
        results.append(test_1_delete_insert_normal(engine, datamat))
        results.append(test_2_delete_insert_rollback(engine, datamat))
        results.append(test_3_delete_period_normal(engine, datamat))
        results.append(test_4_delete_period_rollback(engine, datamat))
    finally:
        print("\n" + "-" * 60)
        print("[CLEANUP] Removendo tabelas de teste...")
        for t in TABLES:
            drop_table(engine, t)
            print(f"   -> {t}")

    print("\n" + "=" * 60)
    print("RESULTADO DOS TESTES")
    print("=" * 60)
    for i, r in enumerate(results, 1):
        test_name = ["delete_insert normal", "delete_insert rollback",
                     "delete_period normal", "delete_period rollback"][i-1]
        status = "[OK]" if r else "[X]"
        print(f"  {status} Teste {i}: {test_name}")
    print("=" * 60)

    all_passed = all(results)
    if all_passed:
        print("\n  TODOS OS TESTES PASSARAM!")
    else:
        print("\n  ALGUNS TESTES FALHARAM!")

    return all_passed


if __name__ == "__main__":
    success = run_delete_tests()
    sys.exit(0 if success else 1)