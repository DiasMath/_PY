import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime, timedelta, date
import importlib
import logging.config
import os
import sys
import time
from pathlib import Path
import traceback
from typing import Any, Dict, List, Optional, Tuple, Union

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
from core.env import load_tenant_env_sandbox, setup_tenant_logger
from core.alerts import observer
from core.datamat import DataMat, DataMatConfig
from core.errors.exceptions import DataMatError, AuthenticationError, ConfigurationError, DataLoadError, JobAtomicError, InvalidGrantError
from core.adapters.api_adapter import APISourceAdapter
from core.adapters.db_adapter import DatabaseSourceAdapter
from core.adapters.file_adapter import FileSourceAdapter
from core.adapters.google_sheets_adapter import GoogleSheetsAdapter
from core.adapters.google_drive_adapter import GoogleDriveAdapter
from core.powerbi.dax_injector import PowerBIModelModifier # NOVO IMPORT

# Auth factory: pré-validação de tokens antes da bateria diária
from core.auth.factory import create_auth_client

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


# ========================================================================
# FUNÇÕES AUXILIARES: Pré-processamento e Execução de Jobs
# ========================================================================
# Estas funções são extraídas do loop principal para permitir reuso tanto
# na execução sequencial quanto na paralela (ProcessPoolExecutor).
# Cada uma encapsula uma responsabilidade específica (SRP).
# ========================================================================

def _preprocess_job_config(job_spec: Any, log_instance: Any, mapping_spec: Any = None) -> bool:
    """
    Aplica as configurações de full_load_config e incremental_config ao job_spec.
    
    Esta função modifica o job_spec IN PLACE, calculando datas dinâmicas,
    montando param_sequence para Full Load, e injetando filtros extras.
    
    Args:
        job_spec: Objeto Job (dataclass) a ser modificado
        log_instance: Logger para registrar informações
        mapping_spec: MappingSpec do job (opcional, usado para _delete_period)
    
    Returns:
        bool: True se entrou em modo Full Load (carga agendada), False caso contrário
    """
    is_full_load_mode = False
    
    # --- A. VERIFICAÇÃO DE "DIA DE CARGA ESPECIAL" (Scheduled Mode) ---
    # Verifica se hoje é o dia da semana configurado para Full Load.
    # Se sim, desativa o cálculo incremental e monta param_sequence com anos.
    full_config = getattr(job_spec, 'full_load_config', None)
    
    if full_config:
        # Formato customizado: 1=Segunda, 2=Terça, ..., 7=Domingo
        # Python weekday(): 0=Segunda, 1=Terça, ..., 6=Domingo
        full_weekday = full_config.get('weekday', -1)
        today_wd = datetime.now().weekday()  # 0-6
        # Converte 1-7 para 0-6 (ex: 7->6, 1->0)
        target_wd = full_weekday - 1 if full_weekday > 0 else -1
        
        if today_wd == target_wd:
            day_name = {1: "Segunda", 2: "Terça", 3: "Quarta", 4: "Quinta",
                        5: "Sexta", 6: "Sábado", 7: "Domingo"}.get(full_weekday, f"Dia {full_weekday}")
            log_instance.info(f"📅 [{job_spec.name}] Hoje é dia de Carga Agendada/Full ({day_name}).")
            log_instance.info("   -> O cálculo incremental automático será IGNORADO.")
            
            is_full_load_mode = True

            # 1. Aplica a decisão de Delete Insert configurada no Job
            job_spec.delete_insert = full_config.get('delete_insert', False)
            if job_spec.delete_insert:
                log_instance.info("   -> 🧨 Delete Insert ATIVADO. A tabela destino será limpa.")
            else:
                log_instance.info("   -> ⚠️ Delete Insert DESATIVADO. Os dados serão sobrepostos/inseridos.")

            # 2. Desativa o incremental FORÇADAMENTE na origem do Job
            if hasattr(job_spec, 'incremental_config') and job_spec.incremental_config:
                job_spec.incremental_config['enabled'] = False
                log_instance.info("   -> 🛑 Incremental desativado para priorizar a Carga Full.")

            # 3. Montagem dinâmica em SEQUÊNCIA (Anos)
            # Cria um "Par de Datas" (dataInicial=dataPrimeiroDia, dataFinal=dataUltimoDia)
            # para cada ano listado em full_config['years'] e adiciona à param_sequence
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
                    
                    log_instance.info(f"   -> 🔄 Sequência exata de anos montada para extração: {years}")
                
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
            # Isso é usado depois na fase de INSERT para deletar apenas o período carregado
            if mapping_spec and getattr(mapping_spec, 'date_col', None):
                job_spec._delete_period = {
                    "date_col": mapping_spec.date_col,
                    "start_date": start_date.strftime("%Y-%m-%d"),
                    "date_format": date_format,
                    "days": days
                }

            log_msg_end = f" até {end_date.strftime(date_format)}" if param_end else " (sem data final)"
            log_msg_extra = f" | Filtro: {filter_field}={filter_value}" if (filter_field and filter_value) else ""
            
            log_instance.info(f"[{job_spec.name}] Carga incremental ativada: {start_date.strftime(date_format)}{log_msg_end}{log_msg_extra}")

    elif is_full_load_mode:
        log_instance.info(f"[{job_spec.name}] Configurações de tempo gerenciadas pelo Full Load.")
    
    return is_full_load_mode


def _restore_job_defaults(job_spec: Any) -> None:
    """
    Restaura os valores originais do job_spec após a execução.
    
    O pré-processamento (full_load_config/incremental_config) modifica campos
    do job_spec como delete_insert, incremental_config, param_sequence e params.
    Esta função restaura tudo ao estado original para que o próximo job não seja
    afetado por modificações do anterior.
    """
    if hasattr(job_spec, '_original_delete_insert'):
        job_spec.delete_insert = job_spec._original_delete_insert
    if hasattr(job_spec, '_original_incremental') and job_spec.incremental_config:
        job_spec.incremental_config = job_spec._original_incremental
    if hasattr(job_spec, '_original_param_sequence'):
        job_spec.param_sequence = job_spec._original_param_sequence
    if hasattr(job_spec, '_original_params'):
        job_spec.params = job_spec._original_params


def _execute_single_job(
    job_spec: Any,
    datamat: Any,
    mapping_spec: Any,
    effective_limit: int,
    preview: bool,
    export: bool,
    tenant_id: str,
    log_instance: Any,
    max_retries: int = 1,
    retry_delay: int = 5,
    continue_on_atomic: bool = True
) -> Tuple[Optional[Tuple], Optional[Dict], bool, int]:
    """
    Executa um único job de ETL com lógica de retry.
    
    Esta função encapsula todo o ciclo de vida de um job:
    1. Pré-processamento de configuração (full_load/incremental)
    2. Criação do adapter
    3. Modo preview/export (se aplicável)
    4. Execução com retry e tratamento de erros
    5. Restauração dos valores originais (finally)
    
    Args:
        job_spec: Objeto Job a ser executado
        datamat: Instância do orquestrador DataMat
        mapping_spec: Contrato de dados (MappingSpec) para este job
        effective_limit: Limite de linhas (0 = sem limite)
        preview: Se True, apenas extrai dados sem gravar no DB
        export: Se True, exporta para Excel
        tenant_id: ID do tenant (para logs e observer)
        log_instance: Logger a ser usado
        max_retries: Número máximo de tentativas (default: 1 = sem retry)
        retry_delay: Delay entre tentativas em segundos (default: 5)
        continue_on_atomic: Se True, continua pipeline após falha atômica
    
    Returns:
        Tupla (result_tuple, failed_job_dict, should_raise, rows_added):
        - result_tuple: (job_name, inserted, updated, deleted) ou None se falhou
        - failed_job_dict: {"job": name, "error": msg, "attempts": n} ou None
        - should_raise: True se deve interromper o pipeline (auth error ou atomic sem continue)
        - rows_added: Total de linhas processadas neste job
    """
    # Inicializa flags de_backup para restore no finally
    is_full_load_mode = False
    
    # Salva valores originais ANTES de qualquer modificação
    if not hasattr(job_spec, '_original_delete_insert'):
        job_spec._original_delete_insert = getattr(job_spec, 'delete_insert', False)
    if not hasattr(job_spec, '_original_incremental') and hasattr(job_spec, 'incremental_config'):
        job_spec._original_incremental = job_spec.incremental_config.copy() if job_spec.incremental_config else None
    if not hasattr(job_spec, '_original_param_sequence'):
        job_spec._original_param_sequence = getattr(job_spec, 'param_sequence', None)
    if not hasattr(job_spec, '_original_params'):
        job_spec._original_params = getattr(job_spec, 'params', None)

    try:
        # A. PRÉ-PROCESSAMENTO: Aplica full_load_config / incremental_config
        is_full_load_mode = _preprocess_job_config(job_spec, log_instance, mapping_spec)
        
        # B. Busca o mapping_spec correspondente ao map_id do job
        # O mapping define como os dados brutos são transformados antes do INSERT
        if mapping_spec is None and hasattr(job_spec, '_current_mapping'):
            mapping_spec = job_spec._current_mapping

        # C. CRIAÇÃO DO ADAPTER: Instancia o adapter correto (api, file, db, google)
        adapter = get_job_adapter(job_spec, limit=effective_limit, mapping_spec=mapping_spec)
        
        # D. MODO EXPORT: Exporta dados para Excel sem gravar no banco
        if export:
            datamat.export_job_to_excel(adapter, job_spec, mapping_spec, tenant_id, ROOT_DIR, effective_limit)
            return None, None, False, 0
        
        # E. MODO PREVIEW: Apenas mostra as primeiras linhas (sem INSERT)
        if preview:
            log_instance.info(f"Executando em modo PREVIEW para o job '{job_spec.name}'")
            df = datamat.run_etl_job_extract_only(adapter, job_spec, mapping_spec)
            print(f"\n--- Preview do Job: {job_spec.name} ---")
            print(df.head(effective_limit if effective_limit > 0 else 10))
            return None, None, False, 0

        # F. EXECUÇÃO COM RETRY: Tenta executar o ETL, retornando em caso de sucesso
        attempt = 0
        job_success = False
        job_start_time = time.time()
        
        while attempt <= max_retries and not job_success:
            attempt += 1
            attempt_start_time = time.time()
            
            try:
                # Executa o ETL: extract -> transform -> load (INSERT/UPDATE no MySQL)
                result_tuple = datamat.run_etl_job(adapter, job_spec, mapping_spec)
                rows_added = result_tuple[1] + result_tuple[2]  # inserted + updated
                
                elapsed = time.time() - job_start_time
                if attempt > 1:
                    log_instance.info(f"✅ [{job_spec.name}] Sucesso na {attempt}ª tentativa ({elapsed:.1f}s total)")
                else:
                    log_instance.info(f"✅ [{job_spec.name}] Sucesso na 1ª tentativa ({elapsed:.1f}s)")
                
                return result_tuple, None, False, rows_added
                
            except JobAtomicError as ae:
                # Erro atômico: INSERT falhou, mas pode tentar novamente
                elapsed_attempt = time.time() - attempt_start_time
                
                if attempt <= max_retries:
                    log_instance.warning(f"🔄 [{job_spec.name}] Tentativa {attempt}/{max_retries + 1} falhou ({elapsed_attempt:.1f}s). Retry em {retry_delay}s... Erro: {ae}")
                    time.sleep(retry_delay)
                    continue
                else:
                    # Todas as tentativas esgotadas: registra falha e decide se para
                    total_elapsed = time.time() - job_start_time
                    log_instance.error(f"❌ [{job_spec.name}] Rollback após {max_retries + 1} tentativas ({total_elapsed:.1f}s total): {ae}")
                    failed_job = {
                        "job": job_spec.name,
                        "error": str(ae.original_error) if ae.original_error else str(ae),
                        "attempts": attempt
                    }
                    
                    if not continue_on_atomic:
                        log_instance.info("🔴 CONTINUE_ON_ATOMIC_FAILURE=false. Interrompendo pipeline.")
                        return None, failed_job, True, 0
                    
                    log_instance.info("🟢 CONTINUE_ON_ATOMIC_FAILURE=true. Continuando para o próximo job...")
                    return None, failed_job, False, 0
                    
            except AuthenticationError as auth_err:
                # O adapter já recupera um 401 uma vez. Não repetir o ETL completo:
                # a etapa de carga pode ter gravado dados antes de falhar.
                log_instance.critical(f"⛔ Falha de autenticação no job '{job_spec.name}': {auth_err}")
                failed_job = {"job": job_spec.name, "error": str(auth_err), "attempts": attempt}
                if isinstance(auth_err, InvalidGrantError):
                    failed_job["error_code"] = "invalid_grant"
                return None, failed_job, True, 0

            except (DataMatError, Exception) as e:
                # Erro genérico: loga detalhes e não retry (pode ser bug de código)
                elapsed_attempt = time.time() - attempt_start_time
                log_instance.critical(f"❌ [{job_spec.name}] Falhou na {attempt}ª tentativa ({elapsed_attempt:.1f}s): {e}", exc_info=True)
                datamat.log_etl_error(process_name=job_spec.name, message=str(e))
                failed_job = {
                    "job": job_spec.name,
                    "error": str(e),
                    "attempts": attempt
                }
                return None, failed_job, False, 0
        
        # Se chegou aqui, todas as tentativas falharam
        log_instance.warning(f"🔄 [{job_spec.name}] Pulando para o próximo job...")
        return None, None, False, 0

    except Exception as job_ex:
        # Erro inesperado fora do loop de retry (ex: falha ao criar adapter)
        log_instance.error(f"❌ [{job_spec.name}] Erro inesperado no job: {job_ex}", exc_info=True)
        failed_job = {
            "job": job_spec.name,
            "error": str(job_ex),
            "attempts": 0
        }
        if isinstance(job_ex, InvalidGrantError):
            failed_job["error_code"] = "invalid_grant"
        return None, failed_job, False, 0

    finally:
        # G. RESTAURAÇÃO: Sempre restaura os valores originais do job_spec
        # Isso é crítico para que o próximo job não seja afetado por modificações
        _restore_job_defaults(job_spec)


def _parallel_job_worker(
    tenant_id: str,
    job_spec: Any,
    mapping_spec: Any,
    effective_limit: int,
    preview: bool,
    export: bool,
    root_dir_str: str,
    max_retries: int,
    retry_delay: int,
    continue_on_atomic: bool
) -> Tuple[str, Optional[Tuple], Optional[Dict], bool, int]:
    """
    Worker function para execução paralela de jobs via ProcessPoolExecutor.
    
    Cada worker roda em um PROCESSO SEPARADO (não thread), com seu próprio
    os.environ e memória. Por isso, esta função:
    1. Reconstrói o sandbox de ambiente (load_tenant_env_sandbox)
    2. Cria sua própria engine do banco de dados
    3. Instancia seu próprio objeto DataMat
    4. Executa o job com retry
    
    POR QUE PROCESSOS E NÃO THREADS?
    - O Windows usa 'spawn' para ProcessPoolExecutor, o que garante isolamento total
    - Threads compartilhariam o os.environ, causando race conditions entre jobs
    - Cada processo tem seu próprio pool de conexões do banco
    
    POR QUE NÃO ENViamos DataMat/Adapter via pickle?
    - DataMat contém SQLAlchemy Engine (com locks, pools) → não é picklável
    - APISourceAdapter contém requests.Session, threading.Lock → não é picklável
    - Google adapters contém API Resource → não é picklável
    - FileSourceAdapter e DatabaseSourceAdapter SÃO pickláveis, mas é mais
      simples e seguro reconstruir tudo dentro do worker
    
    Args:
        tenant_id: ID do tenant (para carregar .env correto)
        job_spec: Objeto Job (dataclass puro, é picklável)
        mapping_spec: MappingSpec (dataclass puro, é picklável)
        effective_limit: Limite de linhas (0 = sem limite)
        preview: Modo preview (extração sem INSERT)
        export: Modo export (download para Excel)
        root_dir_str: Caminho do ROOT_DIR como string (Path não é picklável)
        max_retries: Número máximo de tentativas
        retry_delay: Delay entre tentativas (segundos)
        continue_on_atomic: Se True, continua após falha atômica
    
    Returns:
        Tupla (tenant_id, result_tuple, failed_job_dict, should_raise, rows_added)
        O tenant_id é incluído para identificação no processo pai.
    """
    # Logger próprio deste processo worker
    worker_log = logging.getLogger(f"DataMat.Worker.{tenant_id}.{job_spec.name}")
    
    cleanup_fn = None
    try:
        # 1. ISOLAMENTO DE AMBIENTE: Cria sandbox para este processo
        # Cada worker precisa do .env do tenant para acessar DB_URL, APIs, etc.
        from core.env import load_tenant_env_sandbox
        cleanup_fn, env_ok = load_tenant_env_sandbox(tenant_id)
        
        if not env_ok:
            msg = f"Worker: Configuração (.env) não encontrada para '{tenant_id}'"
            worker_log.error(msg)
            return (tenant_id, None, {"job": job_spec.name, "error": msg, "attempts": 0}, False, 0)

        # 2. INJEÇÃO DE DEPENDÊNCIA: Converte ROOT_DIR para Path
        # O root_dir_str é passado como string porque Path não é picklável
        from pathlib import Path as _Path
        _ROOT_DIR = _Path(root_dir_str)

        # 3. CRIAÇÃO DE INFRAESTRUTURA: Engine + DataMat (propriedos deste processo)
        from core.main import get_db_engine
        from core.datamat import DataMat, DataMatConfig
        
        engine = get_db_engine()
        datamat_config = DataMatConfig(
            ingest_if_exists=os.getenv("INGEST_IF_EXISTS", "append"),
            ingest_chunksize=int(os.getenv("INGEST_CHUNKSIZE", 2000)),
            ingest_method=os.getenv("INGEST_METHOD", "multi"),
            etl_log_table=os.getenv("ETL_LOG_TABLE", "tbInfra_LogCargaErros"),
        )
        datamat = DataMat(engine=engine, config=datamat_config)

        # 4. EXECUÇÃO: Roda o job com retry (reutiliza a mesma lógica do sequencial)
        result_tuple, failed_job, should_raise, rows = _execute_single_job(
            job_spec=job_spec,
            datamat=datamat,
            mapping_spec=mapping_spec,
            effective_limit=effective_limit,
            preview=preview,
            export=export,
            tenant_id=tenant_id,
            log_instance=worker_log,
            max_retries=max_retries,
            retry_delay=retry_delay,
            continue_on_atomic=continue_on_atomic
        )
        
        return (tenant_id, result_tuple, failed_job, should_raise, rows)

    except Exception as worker_ex:
        # Erro inesperado no worker (fora do _execute_single_job)
        worker_log.error(f"❌ Worker fatal para {job_spec.name}: {worker_ex}", exc_info=True)
        failed_job = {
            "job": job_spec.name,
            "error": str(worker_ex),
            "attempts": 0
        }
        if isinstance(worker_ex, InvalidGrantError):
            failed_job["error_code"] = "invalid_grant"
        return (tenant_id, None, failed_job, False, 0)
    
    finally:
        # 5. LIMPEZA: Remove variáveis de ambiente deste processo worker
        # Cada worker tem seu próprio os.environ (isolamento por processo)
        if cleanup_fn:
            cleanup_fn()


# ========================================================================
# classify_jobs() — Classificação de jobs para execução sequencial vs paralela
# ========================================================================
# Extraída de run_tenant_pipeline() para permitir testes unitários diretos
# sem mockar toda a infraestrutura do pipeline.
#
# REGRAS:
#   1. parallel=True + type em ('file', 'db') → parallel_jobs
#   2. parallel=True + type em ('api', 'google_*') → sequential_jobs + warning
#   3. parallel=False → sempre sequential_jobs
#
# O flag 'parallel' do Job é apenas uma INTENÇÃO. O engine decide se
# realmente paraleliza baseado no tipo e na configuração.
# ========================================================================
def classify_jobs(jobs: List[Any]) -> Tuple[List[Any], List[Any]]:
    """
    Classifica uma lista de jobs em sequenciais e paralelos.

    Jobs com parallel=True E type='file' ou 'db' são candidatos a execução
    paralela via ProcessPoolExecutor. Jobs tipo 'api' e 'google' NÃO podem
    ser paralelizados pois possuem rate limit e quota externa.

    Args:
        jobs: Lista de objetos Job (dataclass) a serem classificados.

    Returns:
        Tupla (sequential_jobs, parallel_jobs) com duas listas disjuntas.
    """
    sequential_jobs = []
    parallel_jobs = []

    for job_spec in jobs:
        wants_parallel = getattr(job_spec, 'parallel', False)
        job_type = getattr(job_spec, 'type', 'unknown')

        # Validação: parallel=True só é válido para file e db
        if wants_parallel and job_type not in ('file', 'db'):
            log.warning(
                f"⚠️ [{job_spec.name}] parallel=True ignorado: "
                f"tipo '{job_type}' não suporta paralelismo (rate limit/quota). "
                f"Execute como sequencial."
            )
            sequential_jobs.append(job_spec)
        elif wants_parallel:
            parallel_jobs.append(job_spec)
        else:
            sequential_jobs.append(job_spec)

    return sequential_jobs, parallel_jobs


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
    cleanup = None
    tenant_handler = None

    try:
        # 1. Carrega Variáveis de Ambiente (com isolamento sandbox)
        cleanup, env_ok = load_tenant_env_sandbox(tenant_id)
        if not env_ok:
            msg = f"Configuração (.env) não encontrada ou inválida para '{tenant_id}'"
            observer.notify_failure(tenant_id, "Setup de Ambiente", Exception(msg))
            return -1, {"error": msg}, [], []

        # 1.1 Configura log rotacionado para este tenant
        tenant_handler = setup_tenant_logger(tenant_id)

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

        # -------------------------------------------------------------------
        # 2.5. PRÉ-VERIFICAÇÃO DE AUTH
        # -------------------------------------------------------------------
        # Antes de inicializar infraestrutura (DB engine, etc.), verificamos
        # se as credenciais de auth estão válidas. Isso evita gastar recursos
        # conectando no banco e rodando jobs para depois descobrir que o
        # token expirou ou a API Key não está configurada.
        #
        # Fluxo:
        #   1. Identifica jobs que usam auth (qualquer kind != none/service_account)
        #   2. Cria um client via factory e chama check_health()
        #   3. Para OAuth2: renova automaticamente se expirou
        #   4. Para API Key/Basic Auth: valida se a credencial existe
        #   5. Se nenhum job usa auth → skip, sem overhead
        # -------------------------------------------------------------------
        auth_kinds = {"oauth2_generic", "api_key", "basic_auth"}
        auth_jobs = [j for j in jobs_to_run
                     if (getattr(j, 'auth', None) or {}).get('kind') in auth_kinds]

        if auth_jobs:
            auth_kind = getattr(auth_jobs[0], 'auth', {}).get('kind', 'unknown')
            log.info(f"🔐 {len(auth_jobs)} job(s) usam auth ({auth_kind}). Verificando antes da bateria...")
            try:
                # Usa o auth config do primeiro job (todos do mesmo tenant
                # compartilham as mesmas credenciais)
                auth_cfg = getattr(auth_jobs[0], 'auth', {})
                auth_client = create_auth_client(auth_cfg)
                if auth_client:
                    auth_client.check_health()
                    log.info(f"✅ Auth '{auth_kind}' válido. Prosseguindo com a bateria...")
            except AuthenticationError as e:
                msg = f"Auth inválido ou expirado ({auth_kind}): {e}"
                log.critical(f"⛔ {msg}")
                observer.notify_failure(tenant_id, f"Pré-verificação Auth ({auth_kind})", Exception(msg))
                details = {"error": msg}
                if isinstance(e, InvalidGrantError):
                    details["error_code"] = "invalid_grant"
                return -1, details, [], []
            except ConfigurationError as e:
                msg = f"Configuração de auth inválida ({auth_kind}): {e}"
                log.critical(f"⛔ {msg}")
                observer.notify_failure(tenant_id, f"Pré-verificação Auth ({auth_kind})", Exception(msg))
                return -1, {"error": msg}, [], []

        # 3. Inicializa Infraestrutura
        engine = get_db_engine()
        datamat_config = DataMatConfig(
            ingest_if_exists=os.getenv("INGEST_IF_EXISTS", "append"),
            ingest_chunksize=int(os.getenv("INGEST_CHUNKSIZE", 2000)),
            ingest_method=os.getenv("INGEST_METHOD", "multi"),
            etl_log_table=os.getenv("ETL_LOG_TABLE", "tbInfra_LogCargaErros"),
        )
        datamat = DataMat(engine=engine, config=datamat_config)

        # 4. Execução dos Jobs de Ingestão (STG)
        if not procs_only:
            log.info("Iniciando execução dos jobs de STG...")
            
            # ---------------------------------------------------------------
            # SEPARAÇÃO: Jobs sequenciais vs paralelos
            # ---------------------------------------------------------------
            # delega para classify_jobs() que aplica as regras de branching
            # (parallel=True + type válido → paralelo, caso contrário → sequencial)
            # ---------------------------------------------------------------
            sequential_jobs, parallel_jobs = classify_jobs(jobs_to_run)
            
            # Log da separação para debug e auditoria
            if parallel_jobs:
                log.info(
                    f"🔀 Jobs paralelos ({len(parallel_jobs)}): "
                    f"{[j.name for j in parallel_jobs]}"
                )
            if sequential_jobs:
                log.info(
                    f"➡️ Jobs sequenciais ({len(sequential_jobs)}): "
                    f"{[j.name for j in sequential_jobs]}"
                )
            
            # ---------------------------------------------------------------
            # EXECUÇÃO SEQUENCIAL (loop original preservado)
            # ---------------------------------------------------------------
            # Jobs de API e Google sempre rodam aqui, um de cada vez.
            # File e DB sem parallel=True também rodam aqui.
            # ---------------------------------------------------------------
            for job_spec in sequential_jobs:
                result_tuple, failed_job, should_raise, rows = _execute_single_job(
                    job_spec=job_spec,
                    datamat=datamat,
                    mapping_spec=MAPPINGS.get(job_spec.map_id),
                    effective_limit=limit if preview or export else 0,
                    preview=preview,
                    export=export,
                    tenant_id=tenant_id,
                    log_instance=log,
                    max_retries=MAX_JOB_RETRIES,
                    retry_delay=RETRY_DELAY_SECONDS,
                    continue_on_atomic=continue_on_atomic
                )
                
                # Coleta resultados: sucesso
                if result_tuple:
                    stg_results.append(result_tuple)
                    total_rows_pipeline += rows
                
                # Coleta resultados: falha
                if failed_job:
                    failed_jobs.append(failed_job)
                    # Notifica observer sobre a falha
                    observer.notify_failure(tenant_id, failed_job["job"], Exception(failed_job["error"]))
                
                # Decisão de parada: erro de auth ou atomic sem continue_on_atomic
                if should_raise:
                    log.info("🔴 Pipeline interrompido por erro crítico.")
                    break
            
            # ---------------------------------------------------------------
            # EXECUÇÃO PARALELA (ProcessPoolExecutor)
            # ---------------------------------------------------------------
            # File e DB jobs com parallel=True rodam em processos separados.
            # Cada worker reconstrói engine/DataMat/adapter com seu próprio
            # os.environ (isolamento total por processo).
            #
            # WORKERS_PER_CLIENT controla o pool de workers. Se o valor for
            # inválido ou <= 0, usa 2 como padrão.
            # ---------------------------------------------------------------
            if parallel_jobs:
                max_workers = int(os.getenv("WORKERS_PER_CLIENT", "2"))
                if max_workers <= 0:
                    max_workers = 2
                    log.warning(f"⚠️ WORKERS_PER_CLIENT inválido. Usando padrão: {max_workers}")
                
                log.info(f"🚀 Iniciando {len(parallel_jobs)} job(s) paralelo(s) com {max_workers} worker(s)...")
                
                # Usamos um SET para rastrear quais jobs já falharam
                # Se algum job de API estiver no pipeline e falhar, os paralelos
                # continuam (são independentes, sem rate limit compartilhado)
                parallel_failed = False
                
                with ProcessPoolExecutor(max_workers=max_workers) as executor:
                    # Submete cada job paralelo ao pool de workers
                    # Cada job vira uma tarefa independente num processo separado
                    future_to_job = {}
                    
                    for job_spec in parallel_jobs:
                        mapping_spec = MAPPINGS.get(job_spec.map_id)
                        effective_limit = limit if preview or export else 0
                        
                        # Pré-processa configuração ANTES de submeter ao worker
                        # Isso é feito no processo principal para que o worker
                        # receba o job_spec já configurado
                        _preprocess_job_config(job_spec, log, mapping_spec)
                        
                        future = executor.submit(
                            _parallel_job_worker,
                            tenant_id,
                            job_spec,
                            mapping_spec,
                            effective_limit,
                            preview,
                            export,
                            str(ROOT_DIR),
                            MAX_JOB_RETRIES,
                            RETRY_DELAY_SECONDS,
                            continue_on_atomic
                        )
                        future_to_job[future] = job_spec
                    
                    # Aguarda conclusão de todos os workers e coleta resultados
                    # as_completed() retorna futures na ordem de conclusão
                    # (não na ordem de submissão)
                    for future in as_completed(future_to_job):
                        job_spec = future_to_job[future]
                        
                        try:
                            _, result_tuple, failed_job, should_raise, rows = future.result()
                            
                            # Coleta resultados: sucesso
                            if result_tuple:
                                stg_results.append(result_tuple)
                                total_rows_pipeline += rows
                                log.info(f"✅ [{job_spec.name}] Concluído com sucesso (paralelo)")
                            
                            # Coleta resultados: falha
                            if failed_job:
                                failed_jobs.append(failed_job)
                                parallel_failed = True
                                observer.notify_failure(
                                    tenant_id,
                                    failed_job["job"],
                                    Exception(failed_job["error"])
                                )
                            
                            # Decisão de parada: erro de auth ou atomic
                            if should_raise:
                                log.info(f"🔴 [{job_spec.name}] Erro crítico. Parando jobs paralelos.")
                                # Cancela futures pendentes (que ainda não começaram)
                                for pending_future in future_to_job:
                                    pending_future.cancel()
                                break
                                
                        except Exception as future_ex:
                            # Erro ao obter resultado do worker (crash do processo)
                            log.error(
                                f"❌ [{job_spec.name}] Worker falhou inesperadamente: {future_ex}",
                                exc_info=True
                            )
                            failed_jobs.append({
                                "job": job_spec.name,
                                "error": str(future_ex),
                                "attempts": 0
                            })
                
                # Log resumido da execução paralela
                if not parallel_failed:
                    log.info(f"✅ Todos os {len(parallel_jobs)} jobs paralelos concluídos com sucesso.")
                else:
                    log.warning(f"⚠️ {len(parallel_jobs)} jobs paralelos concluídos com falhas.")
            
            log.info("Flag '--procs-only' inativa. Prosseguindo com jobs de STG.")
        else:
            log.info("Flag '--procs-only' ativa. Pulando a execução dos jobs de STG.")

        # 5. Execução de Procedures (DW)
        if procs_only or not (job_names or preview or export):
            if failed_jobs and not procs_only:
                log.warning("Procedures do DW não executadas: há jobs de STG com falha.")
            elif PROCS:
                log.info("Iniciando execução das procedures do DW...")
                for group in PROCS:
                    for proc_config in group:
                        # Executa e verifica sucesso
                        success = datamat.run_dw_procedure(proc_config)
                        if success:
                            executed_proc_names.append(proc_config['name']) # Captura o nome
                        else:
                            raise DataLoadError(f"Procedure '{proc_config['name']}' falhou")
            else:
                log.info("Nenhuma procedure definida para execução.")
        else:
            log.info("Procedures não executadas devido aos parâmetros de execução (--jobs, --preview, --export).")
        
        # Log local resumido (passando a lista de nomes agora)
        datamat.log_summary(tenant_id, stg_results, executed_proc_names)

    except Exception as e:
        log.critical(f"Erro inesperado no pipeline do tenant '{tenant_id}': {e}", exc_info=True)
        details = {"error": str(e), "traceback": traceback.format_exc()}
        if isinstance(e, InvalidGrantError):
            details["error_code"] = "invalid_grant"
        return -1, details, [], []
    finally:
        # Remove log do tenant antes de restaurar o env
        if tenant_handler:
            logging.getLogger().removeHandler(tenant_handler)
            tenant_handler.close()
        # Restaura o os.environ ao estado anterior (remove variáveis per-tenant)
        if cleanup:
            cleanup()
    
    log.info(f"================ FINALIZANDO PIPELINE PARA O TENANT: {tenant_id} ================")
    
    return total_rows_pipeline, stg_results, executed_proc_names, failed_jobs


def run_manual_tenant_pipeline(
    tenant_id: str,
    job_names: List[str] = None,
    preview: bool = False,
    export: bool = False,
    limit: int = 0,
    procs_only: bool = False,
):
    """Registra uma carga manual completa sem duplicar o log do nightly."""
    options = {
        "tenant_id": tenant_id,
        "job_names": job_names,
        "preview": preview,
        "export": export,
        "limit": limit,
        "procs_only": procs_only,
    }
    if job_names or preview or export or procs_only:
        return run_tenant_pipeline(**options)

    from core.execution_logger import ExecutionLogger

    cleanup, env_ok = load_tenant_env_sandbox(tenant_id)
    engine = None
    try:
        if not env_ok:
            return run_tenant_pipeline(**options)

        engine = get_db_engine()
        execution_logger = ExecutionLogger(engine)
        execution_id = execution_logger.start_execution(tenant_id, "MANUAL")

        try:
            rows, details, proc_names, failed_jobs = run_tenant_pipeline(**options)
        except Exception as exc:
            try:
                execution_logger.finish_execution(execution_id, "ERROR", {"mensagem": str(exc)})
            except Exception:
                log.exception("Falha ao finalizar registro da carga manual de %s", tenant_id)
            raise

        status = "ERROR" if rows == -1 else "PARTIAL" if failed_jobs else "OK"
        error = details.get("error") if isinstance(details, dict) else None
        if not error and failed_jobs:
            error = failed_jobs[0].get("error")
        metrics = {
            "qtd_jobs_executados": len(details) + len(failed_jobs) if isinstance(details, list) else 0,
            "qtd_jobs_sucesso": len(details) if isinstance(details, list) else 0,
            "qtd_jobs_falha": len(failed_jobs),
            "qtd_procedures_executadas": len(proc_names),
            "mensagem": error,
        }
        execution_logger.finish_execution(execution_id, status, metrics)
        execution_logger.update_gateway_status(execution_id, "NOT_CHECKED")
        if status == "OK":
            from core.powerbi.refresh import refresh_after_successful_load
            refresh_after_successful_load(execution_logger, execution_id)
        log.info("Carga manual de %s registrada: IdLogExecucao=%s, Status=%s", tenant_id, execution_id, status)
        return rows, details, proc_names, failed_jobs
    finally:
        if engine is not None:
            engine.dispose()
        cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Executor de pipelines de ETL do DataMat.")
    parser.add_argument("tenants", nargs='*', help="IDs dos tenants. Se vazio, executa todos.")
    parser.add_argument("-j", "--jobs", nargs='+', help="Nomes dos jobs específicos.")
    parser.add_argument("-p", "--preview", action="store_true", help="Modo de preview.")
    parser.add_argument("-e", "--export", action="store_true", help="Exporta dados para Excel.")
    parser.add_argument("-l", "--linhas", type=int, default=10, help="Limite de linhas.")
    parser.add_argument("-po","--procs-only", action="store_true", help="Executa apenas procedures.")
    parser.add_argument("-pbi","--update-pbi", action="store_true", help="Atualiza as medidas DAX no arquivo Model.bim do Power BI") # NOVO ARGUMENTO
    parser.add_argument("--validate", action="store_true", help="Pré-valida o tenant antes de executar (verifica config, auth, DB, API)")
    args = parser.parse_args()
    
    if args.validate:
        from core.validate import TenantValidator
        tenants_to_validate = args.tenants
        if not tenants_to_validate:
            all_tenants_dirs = [d for d in (ROOT_DIR / "tenants").iterdir() if d.is_dir() and not d.name.startswith('_')]
            tenants_to_validate = [t.name for t in all_tenants_dirs if (t / "config" / ".env").exists()]
            if not tenants_to_validate:
                log.error("❌ Nenhum tenant com arquivo .env encontrado para validar.")
                sys.exit(1)

        all_passed = True
        for tenant in tenants_to_validate:
            validator = TenantValidator(tenant)
            results = validator.run_all()
            ok = validator.print_report(results)
            if not ok:
                all_passed = False

        sys.exit(0 if all_passed else 1)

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
                    medidas_path="powerbi/templates",
                    cliente_config_path=f"tenants/{tenant}/config/config.json"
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
        run_manual_tenant_pipeline(
            tenant_id=tenant,
            job_names=args.jobs,
            preview=args.preview,
            export=args.export,
            limit=args.linhas,
            procs_only=args.procs_only
        )
