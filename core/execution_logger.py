"""
ExecutionLogger - Módulo de monitoramento de execuções ETL.

Fornece a classe ExecutionLogger para registrar o fluxo completo de
execuções do pipeline noturno, incluindo status, duração, métricas
e verificação de gateway do Power BI.
"""
from __future__ import annotations
import os
import time
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)


class ExecutionLogger:
    """
    Gerencia o log de execuções do pipeline ETL no banco de dados.
    
    Utiliza duas tabelas:
    - tbInfra_LogCargaExecucao: Log geral da execução (por tenant)
    - tbInfra_LogCargaErros: Erros detalhados (já existente)
    
    Exemplo de uso:
        engine = get_db_engine()
        logger = ExecutionLogger(engine)
        
        exec_id = logger.start_execution("LOJAJUNTOS")
        try:
            # ... executar pipeline ...
            logger.finish_execution(exec_id, "OK", metrics)
        except Exception as e:
            logger.finish_execution(exec_id, "ERROR", {"error": str(e)})
    """

    def __init__(self, engine: Engine):
        """
        Inicializa o ExecutionLogger.
        
        Args:
            engine: Engine SQLAlchemy para conexão com o banco de dados.
        """
        if not engine:
            raise ValueError("Engine SQLAlchemy é obrigatório.")
        
        self.engine = engine
        self._table_name = os.getenv("ETL_EXECUTION_LOG_TABLE", "tbInfra_LogCargaExecucao")
        self._error_table = os.getenv("ETL_LOG_TABLE", "tbInfra_LogCargaErros")
        self._db_name = os.getenv("DB_DW_NAME")
        
        # Cache de token OAuth2
        self._token_cache: Optional[str] = None
        self._token_expiry: Optional[datetime] = None
        self._token_cache_ttl = 3000  # 50 minutos em segundos
        
        # Circuit breaker
        self._circuit_failures = 0
        self._circuit_threshold = 3  # Falhas antes de abrir
        self._circuit_reset_time = 300  # 5 minutos em segundos
        self._circuit_last_failure: Optional[float] = None
        self._circuit_open = False

    def _get_full_table_name(self, table: str = None) -> str:
        """Retorna o nome completo da tabela (schema.table) se DB_DW_NAME estiver definido."""
        target_table = table or self._table_name
        if self._db_name:
            return f"{self._db_name}.{target_table}"
        return target_table

    def _create_session(self) -> requests.Session:
        """Cria uma sessão HTTP com retry automático e backoff."""
        session = requests.Session()
        retries = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["POST", "GET"]
        )
        session.mount("https://", HTTPAdapter(max_retries=retries))
        return session

    def _circuit_is_open(self) -> bool:
        """Verifica se o circuit breaker está aberto (bloqueando chamadas)."""
        if not self._circuit_open:
            return False
        
        # Verifica se já passou o tempo de reset
        if self._circuit_last_failure:
            elapsed = time.time() - self._circuit_last_failure
            if elapsed > self._circuit_reset_time:
                self._circuit_open = False
                self._circuit_failures = 0
                log.info("[ExecutionLogger] Circuit breaker fechado automaticamente após timeout")
                return False
        
        return True

    def _circuit_record_failure(self):
        """Registra uma falha no circuit breaker."""
        self._circuit_failures += 1
        self._circuit_last_failure = time.time()
        
        if self._circuit_failures >= self._circuit_threshold:
            self._circuit_open = True
            log.warning(f"[ExecutionLogger] Circuit breaker ABERTO após {self._circuit_failures} falhas. Pausando por {self._circuit_reset_time}s")

    def _circuit_record_success(self):
        """Registra uma sucesso, resetando o circuit breaker."""
        self._circuit_failures = 0
        self._circuit_open = False

    def start_execution(self, tenant_id: str, origem: str = "AUTOMATICA") -> int:
        """
        Cria um registro de execução e retorna o ID gerado.
        
        Args:
            tenant_id: Identificador do cliente/tenant.
            origem: 'AUTOMATICA' ou 'MANUAL'.
            
        Returns:
            ID do registro criado (IdLogExecucao).
        """
        if origem not in ("AUTOMATICA", "MANUAL"):
            raise ValueError("Origem da execução inválida")

        table = self._get_full_table_name()
        now = datetime.now()
        id_tempo = int(now.strftime("%Y%m%d"))
        data_inicio = now.strftime("%Y-%m-%d %H:%M:%S")
        
        sql = text(f"""
            INSERT INTO {table} (IdCliente, DataInicio, IdTempoInicio, IdTempoRegistro, StatusExecucao, OrigemExecucao)
            VALUES (:tenant, :data_inicio, :id_tempo_inicio, :id_tempo_registro, 'RUNNING', :origem)
        """)
        
        with self.engine.begin() as conn:
            result = conn.execute(sql, {
                "tenant": tenant_id,
                "data_inicio": data_inicio,
                "id_tempo_inicio": id_tempo,
                "id_tempo_registro": id_tempo,
                "origem": origem,
            })
            execution_id = result.lastrowid
        
        log.info(f"[ExecutionLogger] Início registrado: IdLogExecucao={execution_id}, Tenant={tenant_id}")
        return execution_id

    def finish_execution(
        self, 
        execution_id: int, 
        status: str, 
        metrics: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Atualiza o registro de execução com o resultado final.
        
        Args:
            execution_id: ID do registro (retornado por start_execution).
            status: Status final ('OK', 'ERROR', 'PARTIAL').
            metrics: Dicionário com métricas da execução:
                - qtd_jobs_executados: int
                - qtd_jobs_sucesso: int
                - qtd_jobs_falha: int
                - qtd_procedures_executadas: int
                - mensagem: str (opcional)
        """
        if metrics is None:
            metrics = {}
        
        table = self._get_full_table_name()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # Busca a DataInicio para calcular duração
        sql_select = text(f"""
            SELECT DataInicio FROM {table} WHERE IdLogExecucao = :exec_id
        """)
        
        with self.engine.begin() as conn:
            result = conn.execute(sql_select, {"exec_id": execution_id})
            row = result.fetchone()
            
            if row:
                data_inicio = row[0]
                if isinstance(data_inicio, str):
                    data_inicio = datetime.strptime(data_inicio, "%Y-%m-%d %H:%M:%S")
                duracao = int((datetime.now() - data_inicio).total_seconds())
            else:
                duracao = 0
            
            id_tempo_fim = int(datetime.now().strftime("%Y%m%d"))
            
            # Atualiza o registro
            sql_update = text(f"""
                UPDATE {table}
                SET DataFim = :data_fim,
                    IdTempoFim = :id_tempo_fim,
                    DuracaoSegundos = :duracao,
                    StatusExecucao = :status,
                    QtdJobsExecutados = :qtd_exec,
                    QtdJobsSucesso = :qtd_sucesso,
                    QtdJobsFalha = :qtd_falha,
                    QtdProceduresExecutadas = :qtd_procs,
                    MensagemRetorno = :mensagem
                WHERE IdLogExecucao = :exec_id
            """)
            
            conn.execute(sql_update, {
                "data_fim": now,
                "id_tempo_fim": id_tempo_fim,
                "duracao": duracao,
                "status": status,
                "qtd_exec": metrics.get("qtd_jobs_executados", 0),
                "qtd_sucesso": metrics.get("qtd_jobs_sucesso", 0),
                "qtd_falha": metrics.get("qtd_jobs_falha", 0),
                "qtd_procs": metrics.get("qtd_procedures_executadas", 0),
                "mensagem": metrics.get("mensagem"),
                "exec_id": execution_id
            })
        
        log.info(f"[ExecutionLogger] Execução finalizada: IdLogExecucao={execution_id}, Status={status}")

    def update_gateway_status(self, execution_id: int, gateway_status: str) -> None:
        """
        Atualiza o status do gateway Power BI na tabela de execução.
        
        Args:
            execution_id: ID do registro de execução.
            gateway_status: Status do gateway ('OK', 'FAILED', 'NOT_CHECKED').
        """
        table = self._get_full_table_name()
        
        sql = text(f"""
            UPDATE {table}
            SET StatusGateway = :gateway_status
            WHERE IdLogExecucao = :exec_id
        """)
        
        with self.engine.begin() as conn:
            conn.execute(sql, {
                "gateway_status": gateway_status,
                "exec_id": execution_id
            })
        
        log.info(f"[ExecutionLogger] Gateway atualizado: IdLogExecucao={execution_id}, Status={gateway_status}")

    def get_last_successful_execution(self, tenant_id: str) -> Optional[datetime]:
        """
        Retorna a DataFim da última execução bem-sucedida de um tenant.
        
        Utilizado pela medida DAX para exibir a data de atualização do painel.
        
        Args:
            tenant_id: Identificador do cliente/tenant.
            
        Returns:
            datetime da última execução OK, ou None se não existir.
        """
        table = self._get_full_table_name()
        
        sql = text(f"""
            SELECT DataFim 
            FROM {table}
            WHERE IdCliente = :tenant 
              AND StatusExecucao = 'OK'
            ORDER BY DataFim DESC
            LIMIT 1
        """)
        
        with self.engine.connect() as conn:
            result = conn.execute(sql, {"tenant": tenant_id})
            row = result.fetchone()
            
            if row and row[0]:
                return row[0]
            return None

    def check_gateway_status(self, powerbi_config: dict = None) -> str:
        """
        Verifica o status do refresh do dataset no Power BI via REST API.
        
        Cada tenant possui sua configuração de gateway no config.json:
        {
            "powerbi": {
                "workspace_id": "xxx",
                "dataset_id": "yyy"
            }
        }
        
        Requer as seguintes variáveis de ambiente (credenciais globais):
        - PBI_CLIENT_ID
        - PBI_CLIENT_SECRET
        - PBI_TENANT_ID
        
        Args:
            powerbi_config: Dict com workspace_id e dataset_id do tenant.
                           Ex: {"workspace_id": "xxx", "dataset_id": "yyy"}
                           Se None, retorna NOT_CONFIGURED.
            
        Returns:
            Status do gateway ('OK', 'FAILED', 'NOT_CONFIGURED', 'API_ERROR').
        """
        # Credenciais globais do .env
        client_id = os.getenv("PBI_CLIENT_ID")
        client_secret = os.getenv("PBI_CLIENT_SECRET")
        tenant_id = os.getenv("PBI_TENANT_ID")
        
        # IDs do config.json do tenant
        ws_id = powerbi_config.get("workspace_id") if powerbi_config else None
        ds_id = powerbi_config.get("dataset_id") if powerbi_config else None
        
        # Verifica se todas as configurações estão presentes
        if not all([client_id, client_secret, tenant_id, ws_id, ds_id]):
            log.debug("[ExecutionLogger] Configuração do Power BI incompleta. Pulando verificação de gateway.")
            return "NOT_CONFIGURED"
        
        # Circuit breaker: verifica se está aberto
        if self._circuit_is_open():
            log.warning("[ExecutionLogger] Circuit breaker aberto. Pulando verificação de gateway.")
            return "API_ERROR"
        
        # Retry manual para a chamada ao Power BI API
        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                # 1. Obtém token de acesso
                token = self._get_pbi_token(client_id, client_secret, tenant_id)
                if not token:
                    self._circuit_record_failure()
                    return "API_ERROR"
                
                # 2. Consulta último refresh do dataset
                url = f"https://api.powerbi.com/v1.0/myorg/groups/{ws_id}/datasets/{ds_id}/refreshes"
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json"
                }
                
                session = self._create_session()
                response = session.get(url, headers=headers, timeout=60)
                
                if response.status_code == 200:
                    data = response.json()
                    refreshes = data.get("value", [])
                    
                    self._circuit_record_success()
                    
                    if refreshes:
                        # Pega o último refresh
                        latest = refreshes[0]
                        status = latest.get("status", "Unknown")
                        # Histórico anterior não comprova o refresh agendado de hoje.
                        start_time = latest.get("startTime")
                        if start_time:
                            try:
                                started = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                                if started.tzinfo is None:
                                    started = started.replace(tzinfo=timezone.utc)
                                if started.astimezone().date() != datetime.now().astimezone().date():
                                    return "NO_REFRESH_TODAY"
                            except (ValueError, TypeError):
                                log.warning("[ExecutionLogger] Data do último refresh Power BI inválida")
                                return "API_ERROR"
                        
                        if status == "Completed":
                            return "OK"
                        elif status in ("Failed", "Disabled"):
                            return "FAILED"
                        else:
                            return f"STATUS_{status.upper()}"
                    else:
                        return "NO_REFRESH_HISTORY"
                elif response.status_code == 429:
                    # Rate limit - espera e retry
                    wait_time = int(response.headers.get("Retry-After", 30))
                    log.warning(f"[ExecutionLogger] Rate limit. Aguardando {wait_time}s antes de retry")
                    time.sleep(wait_time)
                    continue
                else:
                    log.error(f"[ExecutionLogger] Erro ao consultar Power BI API: {response.status_code}")
                    self._circuit_record_failure()
                    return "API_ERROR"
                    
            except requests.exceptions.Timeout:
                log.error(f"[ExecutionLogger] Timeout ao consultar Power BI API (tentativa {attempt + 1}/{max_retries + 1})")
                if attempt < max_retries:
                    time.sleep(2 ** attempt)
                    continue
                self._circuit_record_failure()
                return "API_ERROR"
            except requests.exceptions.RequestException as e:
                log.error(f"[ExecutionLogger] Erro de conexão com Power BI API: {e}")
                self._circuit_record_failure()
                return "API_ERROR"
            except Exception as e:
                log.error(f"[ExecutionLogger] Erro inesperado ao verificar gateway: {e}")
                self._circuit_record_failure()
                return "API_ERROR"
        
        return "API_ERROR"

    def _get_pbi_token(self, client_id: str, client_secret: str, tenant_id: str) -> Optional[str]:
        """
        Obtém token de acesso do Power BI via OAuth2 com cache.
        
        Args:
            client_id: ID do application no Azure AD.
            client_secret: Secret do application.
            tenant_id: ID do tenant Azure AD.
            
        Returns:
            Token de acesso, ou None em caso de erro.
        """
        # Verifica se tem token em cache válido
        if self._token_cache and self._token_expiry:
            if datetime.now() < self._token_expiry:
                log.debug("[ExecutionLogger] Usando token em cache")
                return self._token_cache
        
        url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "https://analysis.windows.net/powerbi/api/.default"
        }
        
        try:
            session = self._create_session()
            response = session.post(url, data=data, timeout=60)
            
            if response.status_code == 200:
                token = response.json().get("access_token")
                if token:
                    # Salva no cache
                    self._token_cache = token
                    self._token_expiry = datetime.now() + timedelta(seconds=self._token_cache_ttl)
                    log.info("[ExecutionLogger] Token obtido e armazenado em cache (TTL: 50min)")
                return token
            else:
                # Código AADSTS é suficiente para diagnóstico, sem expor secret ou token.
                try:
                    body = response.json()
                    codes = body.get("error_codes", []) if isinstance(body, dict) else []
                    aadsts = codes[0] if isinstance(codes, list) and codes else None
                    error = body.get("error", "desconhecido") if isinstance(body, dict) else "desconhecido"
                    if not aadsts and isinstance(body, dict):
                        match = re.search(r"AADSTS\d+", body.get("error_description", ""))
                        aadsts = match.group(0) if match else None
                except (ValueError, TypeError, AttributeError):
                    aadsts, error = None, "desconhecido"
                log.error(f"[ExecutionLogger] Erro ao obter token PBI: HTTP {response.status_code}, erro={error}, AADSTS={aadsts}")
                return None
                
        except Exception as e:
            log.error(f"[ExecutionLogger] Falha na autenticação Power BI: {e}")
            return None
