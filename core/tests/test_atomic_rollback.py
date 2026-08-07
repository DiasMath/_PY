from __future__ import annotations
import os
import sys
import time
import tempfile
from pathlib import Path
from io import StringIO

import pandas as pd
from sqlalchemy import text, create_engine

# Garante que a raiz do projeto esteja no sys.path
project_root = Path(__file__).resolve().parents[2]
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from core.models import Job
from core.datamat import DataMat, DataMatConfig
from core.adapters.file_adapter import FileSourceAdapter
from core.errors.exceptions import JobAtomicError
from .test_utils import load_test_envs

# MappingSpec está no arquivo de mappings do tenant
from dataclasses import dataclass
from typing import Dict, List, Optional
import pandera.pandas as pa

@dataclass
class MappingSpec:
    src_to_tgt: Dict[str, str]
    key_cols: List[str]
    compare_cols: Optional[List[str]] = None
    validation_rules: Dict = None
    record_path: Optional[str] = None
    meta_cols: Optional[List[str]] = None
    meta_prefix: Optional[str] = None
    inherit_from_parent: Dict = None

# ===================================================================
# CONSTANTES E CONFIGURAÇÕES
# ===================================================================
TENANT_ID = "TEST_ATOMIC"
DB_STG_VAR = "DB_STG_NAME"
TEMP_DIR = tempfile.gettempdir()  # Directory temporário (funciona em Windows e Linux)
ATOMIC_TABLES = [
    "tbSTG_ATOMIC_Job1",
    "tbSTG_ATOMIC_Job2",
    "tbSTG_ATOMIC_Job3",
    "tbSTG_ATOMIC_Job4"
]

# ===================================================================
# TESTE PRINCIPAL
# ===================================================================
# DADOS MOCK (CSV em memória)
# ===================================================================
def create_mock_csv(data_type: str) -> str:
    """
    Cria dados mock em formato CSV em memória.
    
    data_type:
        - 'ok': 10 linhas normais (IDs 1-10, valores únicos)
        - 'error': 10 linhas com valor duplicado (ID 2,2 mas mesmos valores!)
    """
    if data_type == 'ok':
        df = pd.DataFrame({
            'id': list(range(1, 11)),
            'valor': [f'Valor_{i:02d}' for i in range(1, 11)]
        })
    elif data_type == 'error':
        # IDs 2 e 3 com MESMO valor 'Valor_DUPLICADO' - força erro de UNIQUE
        df = pd.DataFrame({
            'id': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            'valor': ['V1', 'Valor_DUPLICADO', 'Valor_DUPLICADO', 'V4', 'V5', 'V6', 'V7', 'V8', 'V9', 'V10']
        })
    
    csv_buffer = StringIO()
    df.to_csv(csv_buffer, index=False, sep=';')
    csv_buffer.seek(0)
    return csv_buffer.getvalue()


# ===================================================================
# FUNÇÕES AUXILIARES
# ===================================================================
def get_db_engine(stg_db_name: str = None):
    """Cria engine do banco de dados."""
    db_url = os.getenv("DB_URL")
    if not db_url:
        raise Exception("DB_URL não definida")

    if stg_db_name and '{db}' in db_url:
        db_url = db_url.format(db=stg_db_name)
    elif not '{db}' in db_url and stg_db_name:
        # Substitui o banco se não tiver placeholder
        pass

    return create_engine(
        db_url,
        pool_size=int(os.getenv("DB_POOL_SIZE", 5)),
        max_overflow=int(os.getenv("DB_MAX_OVERFLOW", 10)),
        pool_recycle=int(os.getenv("DB_POOL_RECYCLE", 1800)),
        echo=False
    )


def create_tables(engine) -> None:
    """Cria as 4 tabelas temporárias com constraint UNIQUE no campo 'valor'."""
    for table in ATOMIC_TABLES:
        sql = f"""
        CREATE TABLE IF NOT EXISTS {table} (
            id INT PRIMARY KEY,
            valor VARCHAR(100) UNIQUE
        )
        """
        with engine.begin() as conn:
            conn.execute(text(sql))
    print(f"   -> Created {len(ATOMIC_TABLES)} tables")


def drop_tables(engine) -> None:
    """Remove as 4 tabelas temporárias."""
    for table in ATOMIC_TABLES:
        with engine.begin() as conn:
            try:
                conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
            except Exception:
                pass
    print(f"   -> Dropped {len(ATOMIC_TABLES)} tables")


def count_rows(engine, table_name: str) -> int:
    """Conta linhas na tabela."""
    try:
        with engine.begin() as conn:
            result = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}"))
            return result.scalar()
    except Exception:
        return 0


def load_csv_to_adapter(file_path: str) -> FileSourceAdapter:
    """Carrega CSV do arquivo para um adapter."""
    return FileSourceAdapter(path=file_path, delimiter=';')


def cleanup_temp_files():
    for i in range(1, 5):
        path = os.path.join(TEMP_DIR, f"atomic_job{i}.csv")
        if os.path.exists(path):
            os.remove(path)


# ===================================================================
# MAPINGS
# ===================================================================
# MappingSpec local para os jobs de teste
@dataclass
class TestMappingSpec:
    src_to_tgt: Dict[str, str]
    key_cols: List[str]
    compare_cols: Optional[List[str]] = None
    date_col: Optional[str] = None


# Validation customizada que força erro em dados com ID=2 (para testar rollback)
def validate_raises_on_id_2(df: pd.DataFrame, mapping_spec) -> None:
    """Validação que falha se encontrar ID=2 (para forçar erro no Job 2)."""
    if 2 in df['id'].values:
        raise ValueError("ERRO FORCADO: ID=2 encontrado (teste de rollback)")


ATOMIC_MAPPINGS = {
    "map_atomic_job1": TestMappingSpec(
        src_to_tgt={"id": "id", "valor": "valor"},
        key_cols=["id"]
    ),
    "map_atomic_job2": TestMappingSpec(
        src_to_tgt={"id": "id", "valor": "valor"},
        key_cols=["id"]
    ),
    "map_atomic_job3": TestMappingSpec(
        src_to_tgt={"id": "id", "valor": "valor"},
        key_cols=["id"]
    ),
    "map_atomic_job4": TestMappingSpec(
        src_to_tgt={"id": "id", "valor": "valor"},
        key_cols=["id"]
    ),
}


# ===================================================================
# JOBS E MAPPINGS
# ===================================================================
# Jobs serão inicializados depois com o path correto
ATOMIC_JOBS_SPECS = [
    # Job 1: OK - dados normais
    {
        "name": "TESTE_ATOMIC_Job1",
        "map_id": "map_atomic_job1",
        "table": "tbSTG_ATOMIC_Job1",
        "file_num": 1,
        "delete_insert": True,
        "merge_mode": "iodku"
    },
    # Job 2: ERRO - dados duplicados (vai falhar com iodku)
    {
        "name": "TESTE_ATOMIC_Job2",
        "map_id": "map_atomic_job2",
        "table": "tbSTG_ATOMIC_Job2",
        "file_num": 2,
        "delete_insert": False,
        "merge_mode": "iodku"  # Vai falhar com ID/valor duplicado
    },
    # Job 3a: Preenche tabela 3 com dados (para testar rollback restaurando)
    {
        "name": "TESTE_ATOMIC_Job3a_PREENCHE",
        "map_id": "map_atomic_job3",
        "table": "tbSTG_ATOMIC_Job3",
        "file_num": 1,  # Arquivo OK - insere dados (10 linhas)
        "delete_insert": True,
        "merge_mode": "iodku"
    },
    # Job 3b: Truncate + ERRO - testa rollback restaurando dados do Job 3a
    # USA A MESMA TABELA que Job 3a para testar restauração
    {
        "name": "TESTE_ATOMIC_Job3b_TRUNCATE_ERRO",
        "map_id": "map_atomic_job3",
        "table": "tbSTG_ATOMIC_Job3",  # MESMA tabela que Job 3a!
        "file_num": 3,  # Arquivo com ERRO (dados duplicados)
        "delete_insert": True,
        "merge_mode": "iodku"
    },
    # Job 4: OK - dados normais
    {
        "name": "TESTE_ATOMIC_Job4",
        "map_id": "map_atomic_job4",
        "table": "tbSTG_ATOMIC_Job4",
        "file_num": 4,
        "delete_insert": True,
        "merge_mode": "iodku"
    },
]


def get_atomic_jobs():
    """Retorna lista de jobs com paths corretos."""
    jobs = []
    for spec in ATOMIC_JOBS_SPECS:
        file_path = os.path.join(TEMP_DIR, f"atomic_job{spec['file_num']}.csv")
        job = Job(
            name=spec["name"],
            map_id=spec["map_id"],
            type="file",
            db_name=DB_STG_VAR,
            table=spec["table"],
            file=file_path,
            delimiter=';',
            delete_insert=spec["delete_insert"],
            merge_mode=spec["merge_mode"]
        )
        jobs.append(job)
    return jobs


# ===================================================================
# TESTE PRINCIPAL
# ===================================================================
def run_atomic_rollback_test(continue_on_atomic: bool = True) -> dict:
    """
    Executa o teste de rollback atômico.
    
    Args:
        continue_on_atomic: Se True, continua após erro.
                     Se False, interrompe após erro.
    
    Returns:
        dict com resultados do teste
    """
    # 1. Configura variável de ambiente
    os.environ["CONTINUE_ON_ATOMIC_FAILURE"] = str(continue_on_atomic).lower()
    
    print(f"\n{'='*60}")
    print(f"EXECUTANDO TESTE: CONTINUE_ON_ATOMIC_FAILURE = {continue_on_atomic}")
    print(f"{'='*60}")
    
    # 2. Carrega configurações do tenant
    load_test_envs("LOJAJUNTOS")
    
    # 3. Pega nome do banco STG
    stg_db_name = os.getenv(DB_STG_VAR)
    if not stg_db_name:
        raise Exception(f"Variável {DB_STG_VAR} não definida")
    
    # 4. Cria engine
    engine = get_db_engine(stg_db_name)
    
    # 5. Setup: cria tabelas
    print(f"\n[SETUP] Criando {len(ATOMIC_TABLES)} tabelas temporárias no STG ({stg_db_name})...")
    create_tables(engine)
    
    # 6. Prepara arquivos CSV temporários
    csv_ok = create_mock_csv('ok')
    csv_error = create_mock_csv('error')
    
    # Salva arquivos temporários
    for i, content in enumerate([csv_ok, csv_error, csv_error, csv_ok], 1):
        path = os.path.join(TEMP_DIR, f"atomic_job{i}.csv")
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
    
    # 7. Inicializa DataMat
    datamat_config = DataMatConfig(
        ingest_if_exists="append",
        ingest_chunksize=2000,
        ingest_method="multi",
        etl_log_table=os.getenv("ETL_LOG_TABLE", "tbInfra_LogCargaErros")
    )
    datamat = DataMat(engine=engine, config=datamat_config)
    
    # 8. Pega jobs e executa
    job_results = []
    pipeline_stopped = False
    atomic_jobs = get_atomic_jobs()
    
    for idx, job in enumerate(atomic_jobs, 1):
        job_name = job.name
        table_name = job.table
        mapping_spec = ATOMIC_MAPPINGS[job.map_id]
        
        print(f"\n[{idx}] {job_name}")
        
        # Verifica dados antes
        rows_before = count_rows(engine, table_name)
        if rows_before > 0:
            print(f"   -> Prévia: {rows_before} linhas")
        
        try:
            # Executa ETL - o adapter pegará o path do job
            adapter = FileSourceAdapter(path=job.file, delimiter=job.delimiter)
            
            name, inserted, updated = datamat.run_etl_job(adapter, job, mapping_spec)
            
            # Verifica dados depois
            rows_after = count_rows(engine, table_name)
            
            print(f"   [OK] SUCCESS - Rows: {rows_after}")
            
            job_results.append({
                "job": job_name,
                "status": "SUCCESS",
                "inserted": inserted,
                "updated": updated,
                "rows_in_table": rows_after
            })
            
        except Exception as e:
            # Erro esperado!
            error_msg = str(e)[:150]
            
            # Verifica rollback
            rows_after = count_rows(engine, table_name)
            
            print(f"   [X] FAILED - {error_msg}")
            print(f"   -> Rows após erro: {rows_after} (rollback verificou)")
            
            job_results.append({
                "job": job_name,
                "status": "FAILED",
                "error": error_msg,
                "rows_in_table": rows_after,
                "rollback_verified": rows_after == rows_before
            })
            
            # Verifica se deve continuar
            if not continue_on_atomic:
                print(f"   - PARAR: CONTINUE_ON_ATOMIC_FAILURE=false -> INTERROMPENDO PIPELINE")
                pipeline_stopped = True
                break
            else:
                print(f"   - CONTINUAR: CONTINUE_ON_ATOMIC_FAILURE=true -> CONTINUANDO...")
    
    # 9. Cleanup
    print(f"\n[CLEANUP] Removendo {len(ATOMIC_TABLES)} tabelas...")
    drop_tables(engine)
    
    # Remove arquivos temporários
    cleanup_temp_files()
    
    # 10. Retorna resultado
    return {
        "continue_on_atomic": continue_on_atomic,
        "job_results": job_results,
        "pipeline_stopped": pipeline_stopped,
        "tables_created": len(ATOMIC_TABLES),
        "tables_dropped": True
    }


def print_result(result: dict) -> None:
    """Imprime o resultado formatado."""
    continue_on = result["continue_on_atomic"]
    jobs = result["job_results"]
    stopped = result["pipeline_stopped"]
    
    print(f"\n{'='*60}")
    print(f"RESULTADO: CONTINUE_ON_ATOMIC_FAILURE = {continue_on}")
    print(f"{'='*60}")
    
    for r in jobs:
        status = r["status"]
        row_icon = "[OK]" if status == "SUCCESS" else "[X]"
        
        print(f"\n{row_icon} {r['job']}: {status}")
        
        if status == "SUCCESS":
            print(f"   - Inseridos: {r.get('inserted', 0)}")
            print(f"   - Atualizados: {r.get('updated', 0)}")
            print(f"   - Linhas na tabela: {r.get('rows_in_table', 0)}")
        else:
            print(f"   - Erro: {r.get('error', 'N/A')[:80]}")
            print(f"   - Linhas na tabela: {r.get('rows_in_table', 0)}")
            
            # Verifica rollback
            rollback_ok = r.get("rollback_verified", False)
            if rollback_ok:
                print(f"   - Rollback: OK (dados restaurados)")
            else:
                print(f"   - Rollback: Verificar ({r.get('rows_in_table', 0)} linhas)")
    
    if stopped:
        print(f"\n[!] Pipeline interruppiu apos erro")
    
    print(f"\n{'='*60}")
    
    # Verifica se o teste passou
    all_ok = True
    
    # Verifica Job 2: deve ter 0 linhas (rollback funcionou)
    if len(jobs) >= 2 and jobs[1]["status"] == "FAILED":
        if jobs[1].get("rows_in_table", -1) != 0:
            all_ok = False
            print(f"[X] Job 2: Rollback falhou! Linhas: {jobs[1].get('rows_in_table')}")
    
    # Verifica Job 3a: deve ter inserido dados (10 linhas)
    if len(jobs) >= 3 and jobs[2]["status"] == "SUCCESS":
        if jobs[2].get("rows_in_table", 0) != 10:
            all_ok = False
            print(f"[X] Job 3a: Falhou ao inserir dados! Linhas: {jobs[2].get('rows_in_table')}")
    
    # Verifica Job 3b: rollback deve ter restaurado dados (10 linhas do Job 3a)
    if len(jobs) >= 4 and jobs[3]["status"] == "FAILED":
        # rollback_verified compara rows_after com rows_before (deve ser igual)
        if not jobs[3].get("rollback_verified", False):
            all_ok = False
            print(f"[X] Job 3b: Rollback nao restaurou dados!")
    
    if all_ok:
        print(f"[OK] TESTE PASSOU - Rollback funcionando corretamente!")
    else:
        print(f"[X] TESTE FALHOU - Verificar erros acima")
    
    return all_ok


# ===================================================================
# MAIN
# ===================================================================
if __name__ == "__main__":
    print("\n" + "="*60)
    print("TESTE DE ROLLBACK ATOMICO")
    print("="*60)
    
    # Cenário 1: CONTINUE_ON_ATOMIC_FAILURE = TRUE
    result1 = run_atomic_rollback_test(continue_on_atomic=True)
    passed1 = print_result(result1)
    
    # Pequena pausa entre testes
    time.sleep(1)
    
    # Cenário 2: CONTINUE_ON_ATOMIC_FAILURE = FALSE
    result2 = run_atomic_rollback_test(continue_on_atomic=False)
    passed2 = print_result(result2)
    
    # Resumo final
    print("\n" + "="*60)
    print("RESUMO FINAL")
    print("="*60)
    print(f"  Cenario TRUE (continue):  {'PASSOU' if passed1 else 'FALHOU'}")
    print(f"  Cenario FALSE (stop):   {'PASSOU' if passed2 else 'FALHOU'}")
    print("="*60)
    
    if passed1 and passed2:
        print("\n TODOS OS TESTES PASSARAM!")
    else:
        print("\n ALGUNS TESTES FALHARAM!")