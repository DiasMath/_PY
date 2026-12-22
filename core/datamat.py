from __future__ import annotations
from datetime import datetime, timedelta
import hashlib
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import pandera.pandas as pa
from sqlalchemy import text, inspect
from sqlalchemy.engine import Engine, Connection
from sqlalchemy.exc import SQLAlchemyError

from core.errors.exceptions import (
    DataMatError,
    ConfigurationError,
    AuthenticationError,
    DataExtractionError,
    DataValidationError,
    DataLoadError,
    JobAtomicError
)
from core.db_strategies import DbStrategy, MySQLStrategy
from core.models import Job

log = logging.getLogger(__name__)

# Mapa de estratégias (Factory)
STRATEGY_MAP = {
    "mysql": MySQLStrategy(),
}


@dataclass
class DataMatConfig:
    """Define o contrato de configuração para a classe DataMat."""
    ingest_if_exists: str
    ingest_chunksize: int
    ingest_method: Optional[str]
    etl_log_table: str


class DataMat:
    """
    Orquestrador de ETL. Gerencia o fluxo do pipeline (E-T-L) e delega
    as operações específicas de banco de dados para a estratégia apropriada.
    """

    def __init__(self, engine: Engine, config: DataMatConfig, preview_limit: int = 0) -> None:
        if not isinstance(engine, Engine):
            raise ConfigurationError("O parâmetro 'engine' deve ser uma instância de sqlalchemy.engine.Engine.")
        if not isinstance(config, DataMatConfig):
            raise ConfigurationError("O parâmetro 'config' deve ser uma instância de DataMatConfig.")

        self.engine = engine
        self.config = config
        self.dialect = engine.dialect.name.lower()
        self.preview_limit = preview_limit
        self.log = logging.getLogger(f"DataMat.{engine.url.database or 'server'}")

        self.strategy: DbStrategy = STRATEGY_MAP.get(self.dialect)
        if not self.strategy:
            self.log.error(f"Nenhuma estratégia de banco de dados encontrada para o dialeto '{self.dialect}'.")
            raise ConfigurationError(f"O dialeto '{self.dialect}' não tem uma estratégia de carga implementada.")
        
        self.log.info(f"DataMat inicializado com a estratégia '{self.strategy.__class__.__name__}'.")

    def run_etl_job(self, adapter: Any, job_config: Job, mapping_spec: Any) -> Tuple[str, int, int]:
        """Executa o ciclo de vida completo de um job de ETL: E -> T -> L."""
        job_name = job_config.name
        self.log.info(f"▶️  [{job_name}] Iniciando job...")

        t_start = time.perf_counter()
        
        # Extração e Transformação (fora da transação - não envolve DB)
        df = self._extract_and_transform(adapter, job_config, mapping_spec, job_name)
        
        # Carga (Load) dentro de transação atômica
        with self.engine.begin() as conn:
            try:
                inserted, updated = self._load(df, job_config, mapping_spec, job_name, conn=conn)
                
                self.log.info(f"🎉 [{job_name}] Carga concluída: {inserted} inseridos, {updated} atualizados.")
                self.log.info(f"⏱️  [{job_name}] Tempo total do job: {time.perf_counter() - t_start:.2f}s")
                return job_name, inserted, updated
            
            except DataMatError as dme:
                # Erros conhecidos sobem para tratamento superior
                self.log.error(f"❌ [{job_name}] Erro controlado: {dme}")
                self.log_etl_error(process_name=f"ROLLBACK: {job_name}", message=f"Job fez rollback (erro controlado). Erro: {str(dme)[:500]}")
                raise JobAtomicError(f"Job '{job_name}' falhou: {dme}", dme, job_name)
            except Exception as e:
                self.log.error(f"❌ [{job_name}] Erro não esperado no job: {e}", exc_info=False)
                self.log_etl_error(process_name=f"ROLLBACK: {job_name}", message=f"Job fez rollback (erro inesperado). Erro: {str(e)[:500]}")
                raise JobAtomicError(f"Job '{job_name}' falhou e fez rollback.", e, job_name)

    def run_etl_job_extract_only(self, adapter: Any, job_config: Job, mapping_spec: Any) -> pd.DataFrame:
        """Executa apenas as fases de extração e transformação, para preview ou export."""
        job_name = job_config.name
        self.log.info(f"▶️  [{job_name}] Iniciando job em modo 'extract-only'...")
        return self._extract_and_transform(adapter, job_config, mapping_spec, job_name)

    def run_dw_procedure(self, proc_config: Dict, resilient: bool = True) -> bool:
        """Executa uma procedure armazenada no banco de dados. Retorna True se sucesso."""
        proc_name = proc_config["name"]
        self.log.info(f"   -> Delegando execução da procedure '{proc_name}' para a estratégia.")
        
        try:
            inc_config = proc_config.get('incremental_config', None)
            params = {}
            if inc_config and inc_config.get("enabled", False):
                days = inc_config.get("days_to_load", 30)
                end_date = datetime.now()
                start_date = end_date - timedelta(days=days)
                
                params = {
                    "p_data_inicio": start_date.strftime("%Y-%m-%d"),
                    "p_data_fim": end_date.strftime("%Y-%m-%d")
                }
                self.log.info(f"   -> Carga incremental ativada para '{proc_name}'. Carregando {days} dias.")

            if params:
                proc_config['params'] = params

            with self.engine.connect() as conn:
                with conn.begin():
                    self.strategy.execute_procedure(conn, proc_config)
            
            self.log.info(f"   -> ✅ {proc_name}: Executada com sucesso.")
            return True
            
        except SQLAlchemyError as e:
            self.log.error(f"   -> ❌ FALHA na procedure: {proc_name} - {e}", exc_info=True)
            self.log_etl_error(process_name=proc_name, message=str(e))
            if not resilient:
                raise DataLoadError(f"Falha ao executar a procedure '{proc_name}'.") from e
            return False
        
    def export_job_to_excel(self, adapter: Any, job_config: Job, mapping_spec: Any, tenant_id: str, root_dir: Path, limit: int) -> None:
        """Executa a extração de um job e exporta o resultado para Excel."""
        job_name = job_config.name
        self.log.info(f"Executando em modo EXPORT para o job '{job_name}'")
        
        df = self.run_etl_job_extract_only(adapter, job_config, mapping_spec)
        
        print(f"\n--- Preview do Job: {job_name} ---")
        print(df.head(limit))
        print(f"Total de linhas extraídas: {len(df)}")
        print(f"Tipos de dados:\n{df.dtypes}")
        
        self._save_df_to_excel(df, tenant_id, job_name, root_dir)
    
    # --- MÉTODOS DE LOG E UTILITÁRIOS ---

    def log_etl_error(self, process_name: str, message: str) -> None:
        try:
            error_message = f"ERRO: {message[:65000]}"
            table_name = self.config.etl_log_table
            db_name = os.getenv("DB_DW_NAME") 
            target = f"{db_name}.{table_name}" if db_name else table_name

            sql = text(f"INSERT INTO {target} (NomeProcedure, Mensagem, LinhasAfetadas) VALUES (:name, :msg, 0)")
            with self.engine.begin() as conn:
                conn.execute(sql, {"name": process_name, "msg": error_message})
        except Exception as e:
            self.log.error(f"FALHA CRÍTICA: Não foi possível registrar o erro no banco. Causa: {e}")

    @staticmethod
    def log_summary(client_id: str, stg_results: List[Tuple[str, int, int]], proc_names: List[str]) -> None:
        """
        Loga o resumo da execução no console/arquivo.
        Adaptação: proc_results agora vem como (nome, inseridos, atualizados).
        """

        # Cálculos da Staging
        # stg_results é [(job_name, inserted, updated), ...]
        stg_inserted = sum(i for _, i, _ in stg_results if i != -1)
        stg_updated = sum(u for _, _, u in stg_results if u != -1)
        total_jobs_stg = len(stg_results)

        # Contagem do DW
        total_procs = len(proc_names)

        log.info("\n" + "="*50)
        log.info(f"📊 RESUMO FINAL DA CARGA PARA O CLIENTE: {client_id}")
        log.info("="*50)
        
        # 1. Exibe Resultados da STAGING (Primeiro)
        log.info("🏗️  STAGING AREA")
        log.info(f"   • Jobs Executados:  {total_jobs_stg}")
        log.info(f"   • Linhas Inseridas: {stg_inserted}")
        log.info(f"   • Linhas Atualizadas: {stg_updated}")
        
        log.info("-" * 50)

        # 2. Exibe Resultados do DW (No final)
        log.info("🏭 DATA WAREHOUSE")
        if total_procs > 0:
            log.info(f"   • Procedures Executadas ({total_procs}):")
            for proc in proc_names:
                log.info(f"     -> ✅ {proc}")
        else:
            log.info("   • Nenhuma procedure executada.")

        log.info("="*50 + "\n")

    # --- MÉTODOS PRIVADOS DO FLUXO DE ETL ---
    
    def _extract_and_transform(self, adapter: Any, job_config: Job, mapping_spec: Any, job_name: str) -> pd.DataFrame:
        self.log.info(f"[{job_name}] Iniciando processo de transformação...")

        # 1. Extração
        raw_data = self._extract(adapter, job_name)

        min_rows = getattr(job_config, "min_rows", 0)
        if min_rows and (raw_data is None or len(raw_data) < min_rows):
            raise DataExtractionError(
                f"[{job_name}] Extração incompleta: {0 if raw_data is None else len(raw_data)} "
                f"registros recebidos; mínimo esperado: {min_rows}."
            )

        # Verifica se há dados
        if raw_data is None or (isinstance(raw_data, pd.DataFrame) and raw_data.empty) or (isinstance(raw_data, list) and not raw_data):
            self.log.warning(f"[{job_name}] Extração não retornou dados. Pulando transformações.")
            return pd.DataFrame()

        self.log.debug(f"[{job_name}] Tipo de dado extraído: {type(raw_data)}")

        # 2. Normalização
        if isinstance(raw_data, pd.DataFrame):
            df = raw_data
            self.log.info(f"[{job_name}] Dados já estão em formato de DataFrame. Normalização pulada.")
        else:
            self.log.info(f"[{job_name}] Normalizando dados brutos (provavelmente de API)...")
            df = self._normalize_data(raw_data, mapping_spec, job_name)
        
        if df.empty:
            self.log.warning(f"[{job_name}] DataFrame vazio após a etapa de normalização.")
            return pd.DataFrame()
            
        self.log.info(f"[{job_name}] Após normalização: {len(df)} registros. Colunas: {df.columns.tolist()}")

        # 3. Mapeamento e Limpeza
        df = self._prepare_and_map(df, job_config, mapping_spec, job_name)
        if df.empty:
            self.log.warning(f"[{job_name}] DataFrame vazio após mapeamento de colunas.")
            return pd.DataFrame()
        self.log.info(f"[{job_name}] Após mapeamento: {len(df)} registros.")

        # 4. Deduplicação
        eff_keys = self._get_effective_keys(job_config, mapping_spec)
        df = self._deduplicate(df, eff_keys, job_name)
        self.log.info(f"[{job_name}] Após deduplicação: {len(df)} registros.")

        # 5. Validação
        self._validate(df, eff_keys, mapping_spec, job_name)
        self.log.info(f"[{job_name}] Validação concluída com sucesso.")

        # 6. Transformação Final (Hook)
        df = self._transform(df, job_name)
        self.log.info(f"[{job_name}] Transformações finais concluídas. DataFrame pronto para carga com {len(df)} registros.")
        
        return df

    def _extract(self, adapter: Any, job_name: str) -> List[Dict]:
        """
        Executa a extração usando o adapter fornecido.
        Não captura AuthenticationError, permitindo que suba para tratamento superior.
        """
        self.log.info(f"[{job_name}] Extraindo dados brutos...")
        t0 = time.perf_counter()
        try:
            raw_data = adapter.extract_raw() 
            self.log.info(f"✅ [{job_name}] Extração concluída: {len(raw_data)} registros brutos em {time.perf_counter()-t0:.2f}s")
            return raw_data
        except AuthenticationError:
            self.log.error(f"⛔ [{job_name}] Erro de Autenticação na extração.")
            raise # Re-raise para permitir lógica de retry ou falha crítica explicita
        except Exception as e:
            raise DataExtractionError(f"Falha na extração para o job '{job_name}'.") from e

    def _normalize_data(self, raw_data: List[Dict], mapping_spec: Any, job_name: str) -> pd.DataFrame:
        """
        Normaliza os dados brutos.
        Suporta record_path aninhados (ex: 'data.items') via verificação recursiva.
        Suporta injeção de índice sequencial (line_number_column) para arrays sem ID único.
        """
        self.log.info(f"[{job_name}] Normalizando dados...")
        record_path = getattr(mapping_spec, 'record_path', None)

        if record_path:
            meta_cols_config = getattr(mapping_spec, 'meta_cols', [])
            meta_prefix_config = getattr(mapping_spec, 'meta_prefix', None)
            line_number_col = getattr(mapping_spec, 'line_number_column', None)
            line_number_start = getattr(mapping_spec, 'line_number_start', 1)

            processed_meta = [
                col.split('.') if '.' in col else col
                for col in meta_cols_config
            ]

            # Helper recursivo para verificar existência de caminho
            def has_nested_path(d, path_str):
                keys = path_str.split('.')
                curr = d
                try:
                    for k in keys:
                        if isinstance(curr, dict) and k in curr:
                            curr = curr[k]
                        else:
                            return False
                    return isinstance(curr, list)
                except Exception:
                    return False

            # Helper recursivo para obter o array aninhado
            def get_nested_array(d, path_str):
                keys = path_str.split('.')
                curr = d
                try:
                    for k in keys:
                        if isinstance(curr, dict) and k in curr:
                            curr = curr[k]
                        else:
                            return None
                    return curr if isinstance(curr, list) else None
                except Exception:
                    return None

            # ========================================================================
            # LÓGICA DE INJEÇÃO DE ÍNDICE SEQUENCIAL (LINE NUMBER)
            # ========================================================================
            # Quando line_number_column está ativado, adicionamos um índice sequencial
            # a cada item do array. Isso cria uma chave única para itens sem ID próprio.
            # ========================================================================
            if line_number_col:
                self.log.info(f"[{job_name}] 🔢 line_number_column ativado: '{line_number_col}' (início: {line_number_start})")
                processed_data = []
                for record in raw_data:
                    if not isinstance(record, dict):
                        continue
                    array_items = get_nested_array(record, record_path)
                    if array_items and isinstance(array_items, list):
                        for idx, item in enumerate(array_items):
                            if isinstance(item, dict):
                                item[line_number_col] = line_number_start + idx
                        processed_data.append(record)
                    else:
                        processed_data.append(record)
                data_with_records = processed_data
            else:
                # Filtra registros válidos (sem line_number_column)
                data_with_records = [
                    record for record in raw_data
                    if isinstance(record, dict) and has_nested_path(record, record_path)
                ]

            if not data_with_records:
                self.log.warning(f"[{job_name}] Nenhum registro encontrado com o record_path '{record_path}'. Retornando DataFrame vazio.")
                return pd.DataFrame()

            self.log.info(f"[{job_name}] Encontrados {len(data_with_records)}/{len(raw_data)} registros com o record_path '{record_path}'. Aplicando normalização...")

            # Prepara argumento para json_normalize
            path_arg = record_path.split('.') if '.' in record_path else record_path

            return pd.json_normalize(
                data_with_records,
                record_path=path_arg,
                meta=processed_meta,
                meta_prefix=meta_prefix_config,
                errors='ignore'
            )
        else:
            return pd.json_normalize(raw_data)

    def _prepare_and_map(self, df: pd.DataFrame, job_config: Job, mapping_spec: Any, job_name: str) -> pd.DataFrame:
        if df.empty:
            return df
        self.log.info(f"🔧 [{job_name}] Preparando e mapeando dataframe...")
        if not mapping_spec:
            raise ConfigurationError(f"map_id '{getattr(job_config, 'map_id', 'N/A')}' não foi encontrado no mappings.py")

        w = df.copy()
        expected_src_cols = list(mapping_spec.src_to_tgt.keys())

        # ========================================================================
        # PRESERVAÇÃO DE COLUNAS COMPUTADAS (LINE NUMBER)
        # ========================================================================
        # O line_number_column (ex: ItemLinha) é injetado durante a normalização
        # e NÃO faz parte do src_to_tgt. Devemos preservá-lo no DataFrame final.
        # ========================================================================
        line_number_col = getattr(mapping_spec, 'line_number_column', None)
        extra_cols = []
        if line_number_col and line_number_col in w.columns:
            extra_cols = [line_number_col]
            self.log.debug(f"[{job_name}] Preservando coluna computada: '{line_number_col}'")

        for col in expected_src_cols:
            if col not in w.columns:
                self.log.warning(f"[{job_name}] Coluna de origem '{col}' não encontrada. Adicionando com valores nulos.")
                w[col] = None

        # Inclui as colunas extras (line_number_column) na seleção
        cols_to_select = expected_src_cols + extra_cols
        w = w[cols_to_select]
        w = w.rename(columns=mapping_spec.src_to_tgt)

        # Limpeza vetorial (.str) para performance
        for c in w.select_dtypes(include=['object', 'string']).columns:
            w[c] = w[c].astype(str).str.strip().replace({'nan': None, 'None': None, '<NA>': None})
            
        return w

    def _deduplicate(self, df: pd.DataFrame, keys: List[str], job_name: str) -> pd.DataFrame:
        if df.empty or not keys: 
            return df
        self.log.info(f"🧹 [{job_name}] Removendo duplicatas pela chave {keys}...")
        before = len(df)
        df_dedup = df.drop_duplicates(subset=keys, keep='last').reset_index(drop=True)
        if before > len(df_dedup):
            self.log.info(f"✅ [{job_name}] Dedup: {before} -> {len(df_dedup)} linhas.")
        return df_dedup

    def _validate(self, df: pd.DataFrame, keys: List[str], mapping_spec: Any, job_name: str) -> None:
        if df.empty: 
            return
        self.log.info(f"🔎 [{job_name}] Validando qualidade dos dados...")
        validation_rules = getattr(mapping_spec, 'validation_rules', {})
        
        # Se não há regras nem chaves, não há o que validar
        if not validation_rules and not keys: 
            return

        try:
            schema_cols = {col: pa.Column(**rules) for col, rules in validation_rules.items()}
            # Garante que as chaves primárias são únicas e não nulas
            for key in keys:
                schema_cols.setdefault(key, pa.Column()).properties.update({'unique': False, 'required': True, 'nullable': False}) # Unique False no schema pois tratamos dedup antes
            
            schema = pa.DataFrameSchema(columns=schema_cols, strict=False, coerce=True)
            schema.validate(df, lazy=True)
            self.log.info(f"✅ [{job_name}] Validação de dados concluída.")
        except pa.errors.SchemaErrors as err:
            message = f"Falha na validação de dados:\n{err.failure_cases.to_markdown(index=False)}"
            raise DataValidationError(message) from err

    def _transform(self, df: pd.DataFrame, job_name: str) -> pd.DataFrame:
        """Hook para transformações personalizadas futuras."""
        return df
    
    def _get_temp_table_name(self, job_name: str) -> str:
            """
            Gera um nome de tabela temporária único e seguro.
            Usa UUID para garantir unicidade em concorrência.
            """
            sane_job_name = re.sub(r'\W+', '_', job_name).lower()
            job_hash = hashlib.sha1(sane_job_name.encode()).hexdigest()[:8]
            unique_suffix = str(uuid.uuid4())[:8] 
            
            return f"temp_{job_hash}_{unique_suffix}"

    def _load(self, df: pd.DataFrame, job_config: Job, mapping_spec: Any, job_name: str, conn=None) -> Tuple[int, int]:
        if df.empty: 
            return 0, 0
        
        table = job_config.table
        schema = os.getenv(job_config.db_name) 
        if not schema:
            raise ConfigurationError(f"A variável de ambiente para o banco de dados '{job_config.db_name}' não foi definida.")
            
        self.log.info(f"🚚 [{job_name}] Carregando {len(df)} linhas para '{schema}.{table}'...")
        
        # Determina qual conexão usar
        if conn is None:
            with self.engine.begin() as db_conn:
                return self._execute_load(df, job_config, mapping_spec, job_name, schema, db_conn)
        else:
            return self._execute_load(df, job_config, mapping_spec, job_name, schema, conn)

    def _to_mysql_date_format(self, py_format: str) -> str:
        """Converte formato Python (strftime) para MySQL (DATE_FORMAT)."""
        mapping = {
            "%d/%m/%Y": "%d/%m/%Y",
            "%d/%m/%Y %H:%M": "%d/%m/%Y %H:%i",
            "%Y-%m-%d": "%Y-%m-%d",
            "%Y-%m-%d %H:%M:%S": "%Y-%m-%d %H:%i:%S",
            "%Y-%m-%d %H:%M": "%Y-%m-%d %H:%i",
        }
        return mapping.get(py_format, "%Y-%m-%d")

    def _execute_load(self, df: pd.DataFrame, job_config: Job, mapping_spec: Any, job_name: str, schema: str, conn: Connection) -> Tuple[int, int]:
        """Executa a carga real usando a conexão fornecida (já dentro de transação)."""
        table = job_config.table
        
        # --- MODO DELETE INSERT (FULL LOAD) - Usa DELETE que pode ser rollbackado ---
        if getattr(job_config, 'delete_insert', False):
            self.log.info(f"   -> 🧨 Modo DELETE INSERT (FULL) ativado. Limpando tabela '{schema}.{table}' antes da carga...")
            conn.execute(text(f"DELETE FROM `{schema}`.`{table}`"))
            
            rows_inserted, _ = self._append_to_db(df, table, schema, conn)
            return rows_inserted, 0

        # --- MODO DELETE POR PERÍODO (INCREMENTAL) ---
        delete_period = getattr(job_config, '_delete_period', None)
        if delete_period:
            keys = self._get_effective_keys(job_config, mapping_spec)
            if keys:
                initial_rows = len(df)
                df = df.drop_duplicates(subset=keys)
                removed = initial_rows - len(df)
                if removed > 0:
                    self.log.info(f"   -> 🧹 Removidas {removed} duplicatas no DataFrame (keys: {keys})")

            date_col = delete_period["date_col"]
            start_date = delete_period["start_date"]
            date_format = delete_period.get("date_format", "%Y-%m-%d")
            mysql_format = self._to_mysql_date_format(date_format)
            date_col_sql = f"LEFT(`{date_col}`, 10)"
            self.log.info(f"   -> 🧹 DELETE período: STR_TO_DATE({date_col_sql}, '{mysql_format}') >= '{start_date}' na tabela '{schema}.{table}'")
            conn.execute(text(f"DELETE FROM `{schema}`.`{table}` WHERE STR_TO_DATE({date_col_sql}, '{mysql_format}') >= '{start_date}'"))

            # NÃO faz append aqui - segue para a lógica de MERGE (IODKU) abaixo
            # Isso permite upsert: INSERT novos + UPDATE existentes (trata duplicatas)

        # ========================================================================
        # MODO DELETE POR IDs PAIS (PARA ARRAYS FILHOS COM LINE NUMBER)
        # ========================================================================
        # Quando line_number_parent_col está configurado, significa que estamos
        # carregando um array filho (ex: itens de pedido). Para evitar "fantasmas",
        # fazemos DELETE pelos IDs Pais presentes na extração atual.
        # ========================================================================
        line_number_parent_col = getattr(mapping_spec, 'line_number_parent_col', None)
        if line_number_parent_col and line_number_parent_col in df.columns:
            # Extrai IDs únicos dos registros atuais
            parent_ids = df[line_number_parent_col].dropna().unique().tolist()
            if parent_ids:
                # Converte IDs para string e remove None/NaN
                parent_ids_str = [str(pid) for pid in parent_ids if pid is not None and str(pid) not in ('None', 'nan', '')]
                if parent_ids_str:
                    # Limita o número de IDs para evitar SQL muito longo (batch de 1000)
                    if len(parent_ids_str) > 1000:
                        self.log.warning(f"   -> ⚠️  {len(parent_ids_str)} IDs pais detectados. Fazendo DELETE em lotes de 1000.")
                        batches = [parent_ids_str[i:i+1000] for i in range(0, len(parent_ids_str), 1000)]
                        for batch in batches:
                            ids_in_clause = ", ".join([f"'{pid}'" for pid in batch])
                            conn.execute(text(f"DELETE FROM `{schema}`.`{table}` WHERE `{line_number_parent_col}` IN ({ids_in_clause});"))
                    else:
                        ids_in_clause = ", ".join([f"'{pid}'" for pid in parent_ids_str])
                        self.log.info(f"   -> 🧹 DELETE por IDs Pais ({line_number_parent_col}): {len(parent_ids_str)} IDs únicos")
                        conn.execute(text(f"DELETE FROM `{schema}`.`{table}` WHERE `{line_number_parent_col}` IN ({ids_in_clause});"))
        # ========================================================================

        keys = self._get_effective_keys(job_config, mapping_spec)

        if not keys:
            return self._append_to_db(df, table, schema, conn)
        
        compare_cols = getattr(mapping_spec, "compare_cols", None)
        temp_table_name_base = self._get_temp_table_name(job_name)
        temp_table_prefix = "##" if self.dialect == 'mssql' else ""
        temp_table_name = f"{temp_table_prefix}{temp_table_name_base}"
        
        try:
            df_coerced = self._coerce_df_types_from_db_schema(df, table, schema, conn, job_name)

            if self.dialect == 'mysql':
                # DDL de tabela comum confirma a transação no MySQL e deixaria
                # os DELETEs acima sem rollback caso o MERGE falhe.
                conn.execute(text(f"CREATE TEMPORARY TABLE `{temp_table_name}` LIKE `{schema}`.`{table}`"))
                df_coerced.to_sql(temp_table_name_base, conn, if_exists='append', index=False)
            else:
                df_coerced.to_sql(
                    temp_table_name_base, conn, if_exists='replace', index=False,
                    schema='tempdb' if self.dialect == 'mssql' else None
                )
            
            merge_mode = getattr(job_config, 'merge_mode', 'legacy')
            self.log.info(f"[{job_name}] Executando MERGE via estratégia '{self.strategy.__class__.__name__}' (Modo: {merge_mode}).")
            
            inserted, updated = self.strategy.execute_merge(
                conn, 
                df_coerced, 
                temp_table_name, 
                target_table=table, 
                key_cols=keys, 
                compare_cols=compare_cols, 
                schema=schema,
                merge_mode=merge_mode
            )
            
            return inserted, updated
                
        except Exception as e:
            detailed_error_message = f"Falha na carga para a tabela '{table}'. Erro original: {e}"
            raise DataLoadError(detailed_error_message) from e
            
        finally:
            if self.dialect == 'mysql':
                conn.execute(text(f"DROP TEMPORARY TABLE IF EXISTS `{temp_table_name}`"))
            else:
                conn.execute(text(f"DROP TABLE IF EXISTS {temp_table_name};"))


    def _append_to_db(self, df: pd.DataFrame, table_name: str, schema: Optional[str], conn=None) -> Tuple[int, int]:
        target = conn if conn else self.engine
        df.to_sql(table_name, con=target, schema=schema, if_exists=self.config.ingest_if_exists, index=False, chunksize=self.config.ingest_chunksize, method=self.config.ingest_method)
        return len(df), 0

    def _coerce_df_types_from_db_schema(self, df: pd.DataFrame, table_name: str, schema: Optional[str], conn: Connection, job_name: str) -> pd.DataFrame:
        """
        Sincroniza tipos com o banco.
        Otimização vetorial para remover sufixo '.0' de strings numéricas.
        """
        self.log.info(f"   -> [{job_name}] 🛡️  Sincronizando tipos do DataFrame com schema do banco...")
        
        try:
            insp = inspect(conn)
            db_columns = insp.get_columns(table_name, schema=schema)
            db_col_map = {c['name']: str(c['type']).upper() for c in db_columns}
            
            for col in df.columns:
                if col not in db_col_map:
                    continue 
                
                db_type_str = db_col_map[col]
                
                # --- TRATAMENTO: TEXTO ---
                if any(x in db_type_str for x in ['CHAR', 'TEXT', 'STRING']):
                    df[col] = df[col].astype(str).replace({
                        'nan': None, 
                        'None': None, 
                        '<NA>': None, 
                        'NaT': None 
                    })
                    
                    # Correção vetorial (substitui o antigo hack lento com apply)
                    if df[col].dtype == 'object':
                        # Identifica onde termina com .0 e o que vem antes são dígitos
                        is_digit = df[col].str[:-2].str.isdigit()
                        mask = df[col].str.endswith('.0', na=False) & is_digit.notna() & is_digit
                        if mask.any():
                            df.loc[mask, col] = df[col].loc[mask].str[:-2]

                # --- TRATAMENTO: INTEIROS ---
                elif 'INT' in db_type_str:
                    df[col] = pd.to_numeric(df[col], errors='coerce').astype('Int64')

                # --- TRATAMENTO: DECIMAIS/FLOATS ---
                elif any(x in db_type_str for x in ['DECIMAL', 'NUMERIC', 'FLOAT', 'DOUBLE', 'REAL']):
                    df[col] = pd.to_numeric(df[col], errors='coerce')

                # --- TRATAMENTO: DATAS ---
                elif any(x in db_type_str for x in ['DATE', 'TIME']):
                    df[col] = pd.to_datetime(df[col], errors='coerce')

            return df
            
        except Exception as e:
            self.log.warning(f"   -> [{job_name}] ⚠️  Falha na coerção de tipos (prossigo com tipos inferidos): {e}")
            return df
        
    def _get_effective_keys(self, job_config: Job, mapping_spec: Any) -> List[str]:
        """
        Retorna a lista de colunas que formam a chave de negócio.
        Quando line_number_column está configurado no mapeamento,
        automaticamente inclui essa coluna na lista de chaves.
        """
        keys = getattr(mapping_spec, "key_cols", [])
        if isinstance(keys, str):
            keys = [keys]

        line_number_col = getattr(mapping_spec, "line_number_column", None)
        if line_number_col and line_number_col not in keys:
            keys = list(keys) + [line_number_col]
            self.log.debug(f"[{job_config.name}] line_number_column '{line_number_col}' adicionado à chave: {keys}")

        return keys
    
    def _save_df_to_excel(self, df: pd.DataFrame, tenant_id: str, job_name: str, root_dir: Path) -> None:
        try:
            output_path = root_dir / "tenants" / tenant_id / "data"
            output_path.mkdir(exist_ok=True, parents=True) # Parents=True para segurança
            safe_job_name = job_name.replace(" ", "_").replace("/", "-")
            export_file = output_path / f"{safe_job_name}.xlsx"
            df.to_excel(export_file, index=False)
            self.log.info(f"✅ Dados exportados para: {export_file}")
        except Exception as e:
            self.log.error(f"Falha ao exportar o arquivo para o job '{job_name}': {e}")
            raise DataLoadError(f"Falha ao salvar o arquivo Excel para o job '{job_name}'.") from e
