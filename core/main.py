import argparse
from datetime import datetime, timedelta, date
import importlib
import logging.config
import os
import sys
import time
from pathlib import Path
import traceback
from typing import Any, List, Tuple, Union

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def normalize_date_format(format_str: str) -> str:
    """
    Converte formatos de data amigáveis para o formato strftime do Python.
    
    Exemplos de entrada -> saída:
        "dd/mm/yyyy"   -> "%d/%m/%Y"
        "dd-mm-yyyy"   -> "%d-%m-%Y"
        "yyyy-mm-dd"   -> "%Y-%m-%d"
        "yyyy/mm/dd"   -> "%Y/%m/%d"
        "mm/dd/yyyy"   -> "%m/%d/%Y"
        "dd/mm/yyyy HH:MM" -> "%d/%m/%Y %H:%M"
        "yyyy-mm-dd HH:MM:SS" -> "%Y-%m-%d %H:%M:%S"
    
    Se já conter %, retorna o padrão (já é formato strftime).
    """
    if not format_str:
        return "%Y-%m-%d"
    
    if "%" in format_str:
        return format_str
    
    conversion_map = {
        "yyyy": "%Y",
        "yy": "%y",
        "mm": "%m",
        "dd": "%d",
        "HH": "%H",
        "MM": "%M",
        "SS": "%S",
    }
    
    result = format_str
    for key, value in conversion_map.items():
        result = result.replace(key, value)
    
    return result

# Adiciona o diretório raiz ao path para permitir imports absolutos
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT_DIR))

# Imports internos
from core.env import load_tenant_env
from core.alerts import observer
from core.datamat import DataMat, DataMatConfig
from core.errors.exceptions import DataMatError, AuthenticationError, ConfigurationError, JobAtomicError
from core.adapters.api_adapter import APISourceAdapter
from core.adapters.db_adapter import DatabaseSourceAdapter
from core.adapters.file_adapter import FileSourceAdapter
from core.adapters.google_sheets_adapter import GoogleSheetsAdapter
from core.adapters.google_drive_adapter import GoogleDriveAdapter
from core.powerbi.dax_injector import PowerBIModelModifier # NOVO IMPORT

# --- CONFIGURAÇÃO DE LOGGING ---
LOGGING_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {"format": "%(levelname)s - %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "default",
        },
        "file": {
            "class": "logging.FileHandler",
            "formatter": "default",
            "filename": "datamat.log",
            "mode": "a",
            "encoding": "utf-8"
        },
    },
    "root": {"handlers": ["console", "file"], "level": os.getenv("LOG_LEVEL", "INFO")},
}
logging.config.dictConfig(LOGGING_CONFIG)
log = logging.getLogger("DataMat.Main")


def get_db_engine() -> Engine:
    """
    Cria uma engine do SQLAlchemy a partir da DB_URL e de configurações
    avançadas de pool de conexão definidas no .env.
    """
    db_url = os.getenv("DB_URL")
    if not db_url:
        raise ConfigurationError("A variável de ambiente 'DB_URL' não está definida. Verifique seus arquivos .env.")

    if '{db}' in db_url:
        db_name_for_log = os.getenv("DB_DW_NAME", "default_db")
        db_url = db_url.format(db=db_name_for_log)

    pool_options = {
        "pool_size": int(os.getenv("DB_POOL_SIZE", 5)),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", 10)),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", 1800)),
        "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT", 30)),
        "echo": os.getenv("DB_ECHO", "0") == "1"
    }

    try:
        return create_engine(db_url, **pool_options)
    except Exception as e:
        log.critical(f"Falha fatal ao criar a engine do banco de dados: {e}")
        raise

def get_job_adapter(job_spec: Any, limit: int = 0, mapping_spec: Any = None) -> Any:
    """
    Fábrica que cria a instância do adapter correto baseado no tipo do job.
    """
    job_type = getattr(job_spec, 'type', 'unknown')
    
    if job_type == "api":
        return APISourceAdapter(
            endpoint=getattr(job_spec, 'endpoint', None),
            auth=getattr(job_spec, 'auth', None),
            paging=getattr(job_spec, 'paging', None),
            enrich_by_id=getattr(job_spec, 'enrich_by_id', False),
            data_path=getattr(job_spec, 'data_path', None),
            detail_data_path=getattr(job_spec, 'detail_data_path', None),
            enrichment_strategy=getattr(job_spec, 'enrichment_strategy', 'concurrent'),
            requests_per_minute=getattr(job_spec, 'requests_per_minute', None),
            enrichment_requests_per_minute=getattr(job_spec, 'enrichment_requests_per_minute', None),
            params=getattr(job_spec, 'params', None),
            param_matrix=getattr(job_spec, 'param_matrix', None),
            param_sequence=getattr(job_spec, 'param_sequence', None),
            delay_between_pages_ms=getattr(job_spec, 'delay_between_pages_ms', None),
            max_passes=getattr(job_spec, 'max_passes', 1),
            row_limit=limit if limit > 0 else getattr(job_spec, 'row_limit', None),
            id_key=getattr(job_spec, 'id_key', 'id'),
            parent_sync=getattr(job_spec, 'parent_sync', None),
            inherit_from_parent=getattr(mapping_spec, 'inherit_from_parent', {}) if mapping_spec else {}
        )
    elif job_type == 'file':
        file_path = getattr(job_spec, 'file', None)
        if not file_path:
            raise ConfigurationError(f"Job '{job_spec.name}' é do tipo 'file' mas o caminho 'file' não foi especificado.")

        return FileSourceAdapter(
            path=file_path,
            sheet=getattr(job_spec, 'sheet', None),
            header=getattr(job_spec, 'header', 0),
            delimiter=getattr(job_spec, 'delimiter', ';')
        )
    elif job_type == "db":
        return DatabaseSourceAdapter(
            source_url=getattr(job_spec, 'source_url', None),
            query=getattr(job_spec, 'query', None),
            params=getattr(job_spec, 'params', None)
        )
    
    elif job_spec.type == "google_sheets":
        # NOTE: destination_path é opcional. Se fornecido, baixa o arquivo localmente.
        # Se None, acessa dados diretamente via API (modo direto).
        return GoogleSheetsAdapter(
            credentials_path=getattr(job_spec, 'auth', {}).get('credentials_path'),
            spreadsheet_id=getattr(job_spec, 'spreadsheet_id', None),
            sheet_range=getattr(job_spec, 'sheet_range', None),
            destination_path=getattr(job_spec, 'destination_path', None),
            delimiter=getattr(job_spec, 'delimiter', ',')
        )
        
    elif job_spec.type == "google_drive":
        # NOTE: destination_path é obrigatório para Drive (sempre baixa o arquivo).
        return GoogleDriveAdapter(
            credentials_path=getattr(job_spec, 'auth', {}).get('credentials_path'),
            file_id=getattr(job_spec, 'file_id', None),
            destination_path=getattr(job_spec, 'destination_path', None),
            delimiter=getattr(job_spec, 'delimiter', ';'),
            sheet=getattr(job_spec, 'sheet', None)
        )
    
    raise ConfigurationError(f"Tipo de job '{job_type}' não suportado ou não definido para o job '{job_spec.name}'.")


def run_tenant_pipeline(
    tenant_id: str,
    job_names: List[str] = None,
    preview: bool = False,
    export: bool = False,
    limit: int = 0,
    workers_per_client: int = 2,
    procs_only: bool = False
) -> Union[Tuple[int, List, List[str]], Tuple[int, dict, List[str]]]:
    """
    Executa o pipeline para um tenant.
    """
    log.info(f"================ INICIANDO PIPELINE PARA O TENANT: {tenant_id} ================")
    
    stg_results = []
    executed_proc_names = []
    total_rows_pipeline = 0
    failed_jobs = []

    try:
        # 1. Carrega Variáveis de Ambiente
        if not load_tenant_env(tenant_id):
            msg = f"Configuração (.env) não encontrada ou inválida para '{tenant_id}'"
            observer.notify_failure(tenant_id, "Setup de Ambiente", Exception(msg))
            return -1, {"error": msg}, [], []

        # 2. Lê configurações de Jobs (depois do load_tenant_env para permitir override)
        MAX_JOB_RETRIES = int(os.getenv("JOB_MAX_RETRIES", "1"))
        RETRY_DELAY_SECONDS = int(os.getenv("JOB_RETRY_DELAY_SECONDS", "5"))
        # CONTINUE_ON_ATOMIC_FAILURE: global=true, mas tenant pode sobrescrever com false
        continue_on_atomic = os.getenv("CONTINUE_ON_ATOMIC_FAILURE", "true").lower() == "true"

        # 2. Importação Dinâmica
        try:
            jobs_module = importlib.import_module(f"tenants.{tenant_id}.pipelines.jobs")
            mappings_module = importlib.import_module(f"tenants.{tenant_id}.pipelines.mappings")
        except ModuleNotFoundError as e:
            raise ConfigurationError(f"Pipeline não encontrado para {tenant_id}. Verifique a pasta tenants/.") from e

        ALL_JOBS = getattr(jobs_module, "JOBS")
        PROCS = getattr(jobs_module, "PROCS", [])
        MAPPINGS = getattr(mappings_module, "MAPPINGS")

        jobs_to_run = ALL_JOBS
        if job_names:
            # 1. Mapeia todos os nomes de jobs válidos no tenant
            valid_job_names = {j.name for j in ALL_JOBS}
            
            # 2. Verifica se algum job solicitado pelo usuário não existe
            missing_jobs = [name for name in job_names if name not in valid_job_names]
            
            if missing_jobs:
                error_msg = f"Os seguintes jobs solicitados não existem no arquivo jobs.py: {missing_jobs}"
                log.error(f"❌ {error_msg}")
                
                # Se NENHUM dos jobs solicitados for válido, abortamos a execução imediatamente (Fail-Fast)
                if len(missing_jobs) == len(job_names):
                    raise ValueError(f"Abordando o pipeline. {error_msg}")

            # 3. Filtra apenas os jobs que realmente existem
            jobs_to_run = [j for j in ALL_JOBS if j.name in job_names]
            log.info(f"Executando jobs específicos: {[j.name for j in jobs_to_run]}")

        # 3. Inicializa Infraestrutura
        engine = get_db_engine()
        datamat_config = DataMatConfig(
            ingest_if_exists=os.getenv("INGEST_IF_EXISTS", "append"),
            ingest_chunksize=int(os.getenv("INGEST_CHUNKSIZE", 2000)),
            ingest_method=os.getenv("INGEST_METHOD", "multi"),
            etl_log_table=os.getenv("ETL_LOG_TABLE", "tbInfra_LogCarga"),
        )
        datamat = DataMat(engine=engine, config=datamat_config)

        # 4. Execução dos Jobs de Ingestão (STG)
        if not procs_only:
            log.info("Iniciando execução dos jobs de STG...")
            
            for job_spec in jobs_to_run:
                is_full_load_mode = False
                
                if not hasattr(job_spec, '_original_delete_insert'):
                    job_spec._original_delete_insert = getattr(job_spec, 'delete_insert', False)
                if not hasattr(job_spec, '_original_incremental') and hasattr(job_spec, 'incremental_config'):
                    job_spec._original_incremental = job_spec.incremental_config.copy() if job_spec.incremental_config else None
                if not hasattr(job_spec, '_original_param_sequence'):
                    job_spec._original_param_sequence = getattr(job_spec, 'param_sequence', None)
                if not hasattr(job_spec, '_original_params'):
                    job_spec._original_params = getattr(job_spec, 'params', None)

                try:
                    # --- A. VERIFICAÇÃO DE "DIA DE CARGA ESPECIAL" (Scheduled Mode) ---
                    full_config = getattr(job_spec, 'full_load_config', None)
                    
                    if full_config:
                        # Formato customizado: 1=Segunda, 2=Terça, ..., 7=Domingo
                        # Python weekday(): 0=Segunda, 1=Terça, ..., 6=Domingo
                        full_weekday = full_config.get('weekday', -1)
                        today_wd = datetime.now().weekday()  # 0-6
                        # Converte 1-7 para 0-6 (ex: 7->6, 1->0)
                        target_wd = full_weekday - 1 if full_weekday > 0 else -1
                        if today_wd == target_wd:
                            day_name = {1: "Segunda", 2: "Terça", 3: "Quarta", 4: "Quinta", 5: "Sexta", 6: "Sábado", 7: "Domingo"}.get(full_weekday, f"Dia {full_weekday}")
                            log.info(f"📅 [{job_spec.name}] Hoje é dia de Carga Agendada/Full ({day_name}).")
                            log.info("   -> O cálculo incremental automático será IGNORADO.")
                            
                            is_full_load_mode = True

                            # 1. Aplica a decisão de Delete Insert configurada no Job
                            job_spec.delete_insert = full_config.get('delete_insert', False)
                            if job_spec.delete_insert:
                                log.info("   -> 🧨 Delete Insert ATIVADO. A tabela destino será limpa.")
                            else:
                                log.info("   -> ⚠️ Delete Insert DESATIVADO. Os dados serão sobrepostos/inseridos.")

                            # 2. Desativa o incremental FORÇADAMENTE na origem do Job
                            if hasattr(job_spec, 'incremental_config') and job_spec.incremental_config:
                                job_spec.incremental_config['enabled'] = False
                                log.info("   -> 🛑 Incremental desativado para priorizar a Carga Full.")

                            # 3. Montagem dinâmica em SEQUÊNCIA (Anos)
                            years = full_config.get('years', [])
                            if years:
                                param_start = full_config.get('date_param_start')
                                param_end = full_config.get('date_param_end')
                                date_format = normalize_date_format(full_config.get("date_format", "%Y-%m-%d"))
                                
                                if param_start and param_end:
                                    if getattr(job_spec, 'param_sequence', None) is None:
                                        job_spec.param_sequence = []
                                        
                                    # Cria um "Par de Datas" para cada ano exato e adiciona à sequência
                                    for year in years:
                                        combo = {
                                            param_start: date(year, 1, 1).strftime(date_format),
                                            param_end: date(year, 12, 31).strftime(date_format)
                                        }
                                        job_spec.param_sequence.append(combo)
                                    
                                    log.info(f"   -> 🔄 Sequência exata de anos montada para extração: {years}")
                                
                                # Injeta Filtro Extra de Data (ex: tipoData=V) diretamente nos params base
                                date_filter_param = full_config.get('date_filter_param')
                                date_filter_value = full_config.get('date_filter_value')
                                if date_filter_param and date_filter_value:
                                    if job_spec.params is None:
                                        job_spec.params = {}
                                    job_spec.params[date_filter_param] = date_filter_value

                    # --- B. LÓGICA DE CARGA INCREMENTAL (Dinâmica) ---
                    # Só roda se NÃO estivermos no modo Agendado/Full Load
                    inc_config = getattr(job_spec, 'incremental_config', None)
                    
                    # 1º PASSO: Lemos o contrato de dados PRIMEIRO
                    mapping_spec = MAPPINGS.get(job_spec.map_id)
                    
                    if inc_config and inc_config.get("enabled", False) and not is_full_load_mode:
                        days = inc_config.get("days_to_load", 30)
                        param_start = inc_config.get("date_param_start")
                        param_end = inc_config.get("date_param_end")
                        
                        filter_field = inc_config.get("date_filter_field")
                        filter_value = inc_config.get("date_filter_value")

                        if param_start:
                            end_date = datetime.now()
                            start_date = end_date - timedelta(days=days)
                            date_format = normalize_date_format(inc_config.get("date_format", "%Y-%m-%d"))
                            
                            if getattr(job_spec, 'params', None) is None: 
                                job_spec.params = {}
                                
                            # 1. Sobrescreve Data Inicial (Obrigatório)
                            job_spec.params[param_start] = start_date.strftime(date_format)
                            
                            # 2. Injeta Data Final (Opcional)
                            if param_end:
                                job_spec.params[param_end] = end_date.strftime(date_format)
                            
                            # 3. Injeta Filtro Extra (Opcional)
                            if filter_field and filter_value:
                                job_spec.params[filter_field] = filter_value
                            
                            # 4. Armazena info para DELETE por período (se mapping tem date_col)
                            if mapping_spec and getattr(mapping_spec, 'date_col', None):
                                job_spec._delete_period = {
                                    "date_col": mapping_spec.date_col,
                                    "start_date": start_date.strftime("%Y-%m-%d"),
                                    "date_format": date_format,
                                    "days": days
                                }

                            log_msg_end = f" até {end_date.strftime(date_format)}" if param_end else " (sem data final)"
                            log_msg_extra = f" | Filtro: {filter_field}={filter_value}" if (filter_field and filter_value) else ""
                            
                            log.info(f"[{job_spec.name}] Carga incremental ativada: {start_date.strftime(date_format)}{log_msg_end}{log_msg_extra}")

                    elif is_full_load_mode:
                        log.info(f"[{job_spec.name}] Configurações de tempo gerenciadas pelo Full Load.")

                    # --- C. EXECUÇÃO ---
                    effective_limit = limit if preview or export else 0

                    # 2º PASSO: Instanciamos o Adapter já a passar o contrato
                    adapter = get_job_adapter(job_spec, limit=effective_limit, mapping_spec=mapping_spec)
                    
                    # 3º PASSO: Seguem as validações normais de export e preview
                    if export:
                        datamat.export_job_to_excel(adapter, job_spec, mapping_spec, tenant_id, ROOT_DIR, limit)
                        continue
                    
                    if preview:
                        log.info(f"Executando em modo PREVIEW para o job '{job_spec.name}'")
                        df = datamat.run_etl_job_extract_only(adapter, job_spec, mapping_spec)
                        print(f"\n--- Preview do Job: {job_spec.name} ---")
                        print(df.head(limit))
                        continue

                    # Executa o ETL com retry
                    attempt = 0
                    job_success = False
                    job_start_time = time.time()
                    
                    while attempt <= MAX_JOB_RETRIES and not job_success:
                        attempt += 1
                        attempt_start_time = time.time()
                        
                        try:
                            result_tuple = datamat.run_etl_job(adapter, job_spec, mapping_spec)
                            stg_results.append(result_tuple)
                            total_rows_pipeline += (result_tuple[1] + result_tuple[2])
                            job_success = True
                            
                            elapsed = time.time() - job_start_time
                            if attempt > 1:
                                log.info(f"✅ [{job_spec.name}] Sucesso na {attempt}ª tentativa ({elapsed:.1f}s total)")
                            else:
                                log.info(f"✅ [{job_spec.name}] Sucesso na 1ª tentativa ({elapsed:.1f}s)")
                            
                        except JobAtomicError as ae:
                            elapsed_attempt = time.time() - attempt_start_time
                            
                            if attempt <= MAX_JOB_RETRIES:
                                log.warning(f"🔄 [{job_spec.name}] Tentativa {attempt}/{MAX_JOB_RETRIES + 1} falhou ({elapsed_attempt:.1f}s). Retry em {RETRY_DELAY_SECONDS}s... Erro: {ae}")
                                time.sleep(RETRY_DELAY_SECONDS)
                                continue
                            else:
                                total_elapsed = time.time() - job_start_time
                                log.error(f"❌ [{job_spec.name}] Rollback após {MAX_JOB_RETRIES + 1} tentativas ({total_elapsed:.1f}s total): {ae}")
                                failed_jobs.append({
                                    "job": job_spec.name,
                                    "error": str(ae.original_error) if ae.original_error else str(ae),
                                    "attempts": attempt
                                })
                                observer.notify_failure(tenant_id, f"ROLLBACK: {job_spec.name}", ae)
                                job_success = False
                                
                                if not continue_on_atomic:
                                    log.info("🔴 CONTINUE_ON_ATOMIC_FAILURE=false. Interrompendo pipeline.")
                                    raise
                                
                                log.info("🟢 CONTINUE_ON_ATOMIC_FAILURE=true. Continuando para o próximo job...")
                                break
                                
                        except AuthenticationError as auth_err:
                            log.critical(f"⛔ FALHA DE AUTENTICAÇÃO no job '{job_spec.name}': {auth_err}")
                            observer.notify_failure(tenant_id, f"AUTH: {job_spec.name}", auth_err)
                            raise 

                        except (DataMatError, Exception) as e:
                            elapsed_attempt = time.time() - attempt_start_time
                            log.critical(f"❌ [{job_spec.name}] Falhou na {attempt}ª tentativa ({elapsed_attempt:.1f}s): {e}", exc_info=True)
                            datamat.log_etl_error(process_name=job_spec.name, message=str(e))
                            failed_jobs.append({
                                "job": job_spec.name,
                                "error": str(e),
                                "attempts": attempt
                            })
                            observer.notify_failure(tenant_id, job_spec.name, e)
                            job_success = False
                            break
                    
                    if not job_success and attempt > MAX_JOB_RETRIES:
                        log.warning(f"🔄 [{job_spec.name}] Pulando para o próximo job...")
                
                except Exception as job_ex:
                    log.error(f"❌ [{job_spec.name}] Erro inesperado no job: {job_ex}", exc_info=True)
                    failed_jobs.append({
                        "job": job_spec.name,
                        "error": str(job_ex)
                    })
                    observer.notify_failure(tenant_id, job_spec.name, job_ex)
                
                finally:
                    if hasattr(job_spec, '_original_delete_insert'):
                        job_spec.delete_insert = job_spec._original_delete_insert
                    if hasattr(job_spec, '_original_incremental') and job_spec.incremental_config:
                        job_spec.incremental_config = job_spec._original_incremental
                    if hasattr(job_spec, '_original_param_sequence'):
                        job_spec.param_sequence = job_spec._original_param_sequence
                    if hasattr(job_spec, '_original_params'):
                        job_spec.params = job_spec._original_params
            
            log.info("Flag '--procs-only' inativa. Prosseguindo com jobs de STG.")
        else:
            log.info("Flag '--procs-only' ativa. Pulando a execução dos jobs de STG.")

        # 5. Execução de Procedures (DW)
        if procs_only or not (job_names or preview or export):
            if PROCS:
                log.info("Iniciando execução das procedures do DW...")
                for group in PROCS:
                    for proc_config in group:
                        # Executa e verifica sucesso
                        success = datamat.run_dw_procedure(proc_config)
                        if success:
                            executed_proc_names.append(proc_config['name']) # Captura o nome
            else:
                log.info("Nenhuma procedure definida para execução.")
        else:
            log.info("Procedures não executadas devido aos parâmetros de execução (--jobs, --preview, --export).")
        
        # Log local resumido (passando a lista de nomes agora)
        datamat.log_summary(tenant_id, stg_results, executed_proc_names)

    except Exception as e:
        log.critical(f"Erro inesperado no pipeline do tenant '{tenant_id}': {e}", exc_info=True)
        return -1, {"error": str(e), "traceback": traceback.format_exc()}, [], []
    
    log.info(f"================ FINALIZANDO PIPELINE PARA O TENANT: {tenant_id} ================")
    
    return total_rows_pipeline, stg_results, executed_proc_names, failed_jobs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Executor de pipelines de ETL do DataMat.")
    parser.add_argument("tenants", nargs='*', help="IDs dos tenants. Se vazio, executa todos.")
    parser.add_argument("-j", "--jobs", nargs='+', help="Nomes dos jobs específicos.")
    parser.add_argument("-p", "--preview", action="store_true", help="Modo de preview.")
    parser.add_argument("-e", "--export", action="store_true", help="Exporta dados para Excel.")
    parser.add_argument("-l", "--linhas", type=int, default=10, help="Limite de linhas.")
    parser.add_argument("-po","--procs-only", action="store_true", help="Executa apenas procedures.")
    parser.add_argument("-pbi","--update-pbi", action="store_true", help="Atualiza as medidas DAX no arquivo Model.bim do Power BI") # NOVO ARGUMENTO
    args = parser.parse_args()
    
    if args.update_pbi:
        tenants_to_update = args.tenants
        if not tenants_to_update:
            # Se não passar tenant no comando, pega as pastas que tem o config.json do PBI
            all_tenants_dirs = [d for d in (ROOT_DIR / "tenants").iterdir() if d.is_dir() and not d.name.startswith('_')]
            tenants_to_update = [t.name for t in all_tenants_dirs if (t / "powerbi" / "config.json").exists()]
            
            if not tenants_to_update:
                log.error("❌ Nenhum tenant configurado para o Power BI foi encontrado.")
                sys.exit(1)

        for tenant in tenants_to_update:
            log.info(f"\n⚡ Iniciando automação Power BI para o tenant: {tenant}")
            try:
                modifier = PowerBIModelModifier(
                    medidas_path="powerbi/templates/measures_base.json",
                    cliente_config_path=f"tenants/{tenant}/powerbi/config.json"
                )
                success = modifier.execute()
                if success:
                    log.info(f"✅ Power BI atualizado com sucesso para {tenant}.")
                else:
                    log.error(f"❌ Falha na atualização do Power BI para {tenant}.")
            except Exception as e:
                log.error(f"❌ Erro ao tentar atualizar {tenant}: {e}")
        
        sys.exit(0) # Termina o script aqui para não rodar a carga do banco de dados (ETL)

    tenants_to_run = args.tenants
    if not tenants_to_run:
        all_tenants_dirs = [d for d in (ROOT_DIR / "tenants").iterdir() if d.is_dir() and not d.name.startswith('_')]
        tenants_to_run = [t.name for t in all_tenants_dirs if (t / "config" / ".env").exists()]
        
        if tenants_to_run:
            log.info(f"Nenhum tenant especificado. Executando para: {tenants_to_run}")
        else:
            log.warning("Nenhum tenant com arquivo .env foi encontrado para executar.")

    for tenant in tenants_to_run:
        run_tenant_pipeline(
            tenant_id=tenant,
            job_names=args.jobs,
            preview=args.preview,
            export=args.export,
            limit=args.linhas,
            procs_only=args.procs_only
        )