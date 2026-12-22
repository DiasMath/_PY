from __future__ import annotations
import logging
import time
import os
import json
import hashlib
from typing import Any, Dict, List, Optional, Set
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Lock
import itertools

import requests
import pandas as pd

from core.errors.exceptions import DataExtractionError, ConfigurationError, AuthenticationError
from core.auth.base import BaseAuthClient

log = logging.getLogger(__name__)


class _RateLimiter:
    """Implementa um controlo de taxa de requisições."""
    def __init__(self, requests_per_minute: int | None):
        if requests_per_minute and requests_per_minute > 0:
            self.period_seconds = 60.0 / requests_per_minute
        else:
            self.period_seconds = 0.0
        self.lock = Lock()
        self.last_request_time = 0.0

    def wait(self):
        if self.period_seconds == 0.0: 
            return
        with self.lock:
            wait_time = self.period_seconds - (time.monotonic() - self.last_request_time)
            if wait_time > 0:
                time.sleep(wait_time)
            self.last_request_time = time.monotonic()


class APISourceAdapter:
    """
    Adapter para extrair dados de uma fonte API HTTP.
    Combina uma matriz de parâmetros para extração completa com um laço de 
    consolidação para máxima resiliência contra inconsistências da API.
    """
    def __init__(
        self,
        endpoint: str,
        base_url_env_var: str = "API_BASE_URL",
        paging: Optional[Dict] = None,
        auth: Optional[Dict] = None,
        params: Optional[Dict] = None,
        param_matrix: Optional[Dict] = None,
        param_sequence: Optional[List[Dict]] = None,
        enrich_by_id: bool = False,
        enrichment_strategy: str = 'concurrent',
        row_limit: Optional[int] = None,
        data_path: Optional[str] = None,
        detail_data_path: Optional[str] = None,
        requests_per_minute: Optional[int] = 60,
        enrichment_requests_per_minute: Optional[int] = None,
        delay_between_pages_ms: Optional[int] = None,
        max_passes: int = 1,
        id_key: str = "id",
        parent_sync: Optional[Dict] = None,
        inherit_from_parent: Optional[Dict] = None,
        _session: Optional[requests.Session] = None,
        _http_get: Optional[callable] = None,
        base_url: Optional[str] = None,
        api_key_value: Optional[str] = None,
    ):
        self.endpoint = endpoint
        self.paging = paging or {}
        self.base_params = params or {}
        self.param_matrix = param_matrix or {}
        self.param_sequence = param_sequence or []
        self.enrich_by_id = enrich_by_id
        self.row_limit = row_limit
        self.data_path = data_path
        self.detail_data_path = detail_data_path
        self.enrichment_strategy = enrichment_strategy
        self.delay_between_pages_ms = delay_between_pages_ms
        self.max_passes = max_passes
        self.id_key = id_key
        self.parent_sync = parent_sync
        self.inherit_from_parent = inherit_from_parent or {}

        self._session = _session or requests.Session()
        self._http_get = _http_get or self._session.get
        self._max_retries = int(os.getenv("API_MAX_RETRIES", "3"))
        self._backoff_base = float(os.getenv("API_BACKOFF_BASE", "1.0"))
        self._timeout = int(os.getenv("API_TIMEOUT", "30"))
        self.retryable_status_codes: Set[int] = {429, 500, 502, 503, 504}
        
        base_url = base_url or os.getenv(base_url_env_var)
        if not base_url:
            raise ValueError(f"A variável de ambiente '{base_url_env_var}' não está definida.")
        self._base_url = base_url.rstrip('/')
        self.full_endpoint_url = f"{self._base_url}/{endpoint.lstrip('/')}"

        self._auth_config = auth or {}
        self._api_key_value = api_key_value
        self._auth_client: BaseAuthClient | None = None
        # Cria o client de auth se o kind não é "none" ou vazio
        # Qualquer auth type (oauth2, api_key, basic_auth, etc.) é suportado
        if self._auth_config.get("kind") not in (None, "none") and api_key_value is None:
            self._auth_client = self._setup_auth_client()
        
        self._main_rate_limiter = _RateLimiter(requests_per_minute)
        rpm_enrich = enrichment_requests_per_minute or requests_per_minute
        self._enrich_rate_limiter = _RateLimiter(rpm_enrich)

        self._detail_workers = int(os.getenv("API_DETAIL_WORKERS", "5"))
        self._concurrent_requests = int(os.getenv("API_CONCURRENT_REQUESTS", "3"))
        self._enrich_semaphore = BoundedSemaphore(self._concurrent_requests)

    def _setup_auth_client(self) -> BaseAuthClient:
        """
        Configura o cliente de autenticação para este adapter.
        Delega toda a lógica de criação para a factory centralizada,
        que é o ÚNICO lugar que conhece a estrutura do auth config dict.
        
        Suporta qualquer auth type: oauth2_generic, api_key, basic_auth, etc.
        """
        from core.auth.factory import create_auth_client
        kind = self._auth_config.get("kind", "none")
        log.info(f"Configurando cliente de auth '{kind}' para o APIAdapter...")
        client = create_auth_client(self._auth_config)
        if not client:
            raise ConfigurationError(
                f"Auth config resultou em client None. "
                f"Verifique se kind='{kind}' está configurado corretamente."
            )
        return client

    def _get_headers(self) -> Dict[str, str]:
        """
        Retorna os headers HTTP para a requisição.
        
        Suporta qualquer auth type:
        - OAuth2/Bearer: usa Bearer token padrão
        - API Key: usa headers customizados do client
        - Basic Auth: usa Authorization: Basic {token}
        """
        headers = {"Accept": "application/json"}
        if self._api_key_value is not None:
            headers[self._auth_config.get("header_name", "X-API-Key")] = self._auth_config.get("key_prefix", "") + self._api_key_value
        
        if self._auth_client:
            # Tenta obter headers customizados do client (ex: API Key, Basic Auth)
            custom_headers = self._auth_client.get_auth_headers()
            if custom_headers:
                headers.update(custom_headers)
            else:
                # Padrão: usa Bearer token
                access_token = self._auth_client.ensure_access_token()
                headers["Authorization"] = f"Bearer {access_token}"
        
        return headers

    def _make_request(self, url: str, params: Dict, rate_limiter: _RateLimiter) -> requests.Response:
        """
        Executa uma requisição HTTP com retry e tratamento de 401.
        
        Se receber 401 e o client de auth suportar refresh, tenta renovar
        o token e refazer a requisição uma vez.
        """
        last_exc = None
        for i in range(self._max_retries):
            rate_limiter.wait()
            try:
                # Injeta params de auth via query string se o client suportar
                effective_params = params.copy()
                if self._auth_client:
                    auth_params = self._auth_client.get_auth_params()
                    if auth_params:
                        effective_params.update(auth_params)
                
                headers = self._get_headers()
                response = self._http_get(url, headers=headers, params=effective_params, timeout=self._timeout)
                
                # Retry em 401: tenta refresh se o client suportar
                if response.status_code == 401 and self._auth_client:
                    if hasattr(self._auth_client, 'refresh_if_stale'):
                        self._auth_client.refresh_if_stale(headers.get("Authorization", "").removeprefix("Bearer "))
                        log.warning("Recebido status 401. Token conferido/renovado. Tentando novamente...")
                        response = self._http_get(url, headers=self._get_headers(), params=effective_params, timeout=self._timeout)
                    elif hasattr(self._auth_client, 'refresh') and self._auth_client.refresh():
                        log.warning("Recebido status 401. Token renovado. Tentando novamente...")
                        response = self._http_get(url, headers=self._get_headers(), params=effective_params, timeout=self._timeout)
                
                response.raise_for_status()
                return response
            except requests.exceptions.RequestException as e:
                last_exc = e
                log.warning(f"Tentativa {i+1} falhou: {e}. Retentando...")
                time.sleep(self._backoff_base * (2 ** i))
        raise DataExtractionError("Máximo de retentativas atingido.") from last_exc

    def _execute_full_pass(self) -> List[Dict]:
        """
        Executa uma passagem completa.
        Se houver param_sequence (ex: Anos) e param_matrix (ex: Situações),
        ele cruza os dois, criando combinações perfeitas e paginando cada uma.
        """
        # 1. Gera as combinações cruzadas da MATRIZ (Ex: Situação x Tipo)
        if self.param_matrix:
            keys, values = self.param_matrix.keys(), self.param_matrix.values()
            matrix_combos = [dict(zip(keys, v)) for v in itertools.product(*values)]
        else:
            matrix_combos = [{}]

        # 2. Pega a SEQUÊNCIA exata (Ex: Pares de data Inicial e Final)
        sequence_combos = self.param_sequence if self.param_sequence else [{}]

        # 3. MULTIPLICA a Sequência pela Matriz (Cross Join)
        final_combinations = []
        for seq in sequence_combos:
            for mat in matrix_combos:
                # Funde o par de datas (da sequência) com os filtros (da matriz)
                combo = seq.copy()
                combo.update(mat)
                final_combinations.append(combo)

        if len(final_combinations) > 1:
            log.info(f"Executando {len(final_combinations)} combinações totais (Tempo x Filtros).")

        # 4. Executa a paginação para CADA combinação final gerada
        all_rows_for_pass = []
        for i, combo in enumerate(final_combinations):
            current_params = self.base_params.copy()
            current_params.update(combo)

            if len(final_combinations) > 1:
                log.info(f"--- Conjunto {i+1}/{len(final_combinations)}: {combo} ---")
            
            # Pagina até esgotar os dados dessa combinação exata mas antes verifica se tem Pai-Filho na requisição
            if self.parent_sync:
                # Se tiver regra de Pai e Filho, desvia para o motor hierárquico
                pass_rows = self._fetch_parent_child_pages(params_override=current_params)
            else:
                # Extração normal linear
                pass_rows = self._fetch_all_pages(params_override=current_params)
            
            all_rows_for_pass.extend(pass_rows)
        
        return all_rows_for_pass

    def extract_raw(self) -> List[Dict]:
        """
        Método principal de extração. 
        Se max_passes=1 (padrão), executa apenas uma extração linear.
        Se max_passes>1, executa loops de consolidação para APIs instáveis.
        """
        consolidated_data = {} 
        
        # Usa o parâmetro configurável
        for i in range(1, self.max_passes + 1):
            
            # Só loga "Passagem X/Y" se realmente houver múltiplas passagens configuradas
            if self.max_passes > 1:
                log.info(f"--- Iniciando Passagem de Extração Completa nº {i}/{self.max_passes} ---")
            
            unique_records_before = len(consolidated_data)

            raw_rows_pass = self._execute_full_pass()

            if not raw_rows_pass:
                if self.max_passes > 1:
                    log.warning(f"Passagem {i} não retornou nenhum dado novo.")
                
                if i > 1:
                    break
                else:
                    # Se falhou na primeira e única passagem, retorna vazio
                    return []
            
            # Consolidação Robusta: Usa id_key ou hash
            for record in raw_rows_pass:
                if isinstance(record, dict):
                    # Tenta pegar o ID usando a chave configurada
                    record_id = record.get(self.id_key)
                    
                    if record_id is not None:
                        # Chave existe: Upsert no dicionário (elimina duplicatas da API)
                        consolidated_data[record_id] = record
                    else:
                        # Fallback seguro: Hash do registro inteiro para não perder dados sem ID
                        # Isso previne que dados sem 'id' sejam ignorados silenciosamente
                        rec_hash = hashlib.md5(json.dumps(record, sort_keys=True).encode()).hexdigest()
                        consolidated_data[f"__no_id_{rec_hash}"] = record
                else:
                    raise DataExtractionError("Listagem da API contém registro inválido.")
            # -------------------------

            # Se for passagem única, retorna direto sem lógica de estabilização
            if self.max_passes == 1:
                final_list = list(consolidated_data.values())
                if self.enrich_by_id:
                    final_list = self._enrich_data_raw(final_list)
                return final_list

            unique_records_after = len(consolidated_data)
            log.info(f"--- Fim da passagem {i}: {unique_records_after} registros consolidados. ---")
            
            if unique_records_after == unique_records_before and i > 1:
                log.info("✅ Extração estabilizada. Finalizando consolidação.")
                break
            
            if i < self.max_passes and i >= 1:
                log.info("Aguardando 5s antes da próxima passagem de consolidação...")
                time.sleep(5)
        
        final_list = list(consolidated_data.values())

        if self.enrich_by_id:
            final_list = self._enrich_data_raw(final_list)
            
        return final_list

    def _fetch_all_pages(self, params_override: Optional[Dict] = None, custom_url: Optional[str] = None, custom_data_path: Optional[str] = None) -> List[Dict]:
        """
        Executa a paginação para um único conjunto de parâmetros.
        """
        all_rows: List[Dict] = []
        effective_params = params_override if params_override is not None else self.base_params.copy()
        
        target_url = custom_url if custom_url else self.full_endpoint_url
        target_data_path = custom_data_path if custom_data_path is not None else self.data_path
        params = self._get_first_page_params(base_params=effective_params)
        page_size = params.get(self.paging.get("size_param", "limite"), 100)
        
        max_pages = int(os.getenv("API_MAX_PAGES", "1000"))
        consecutive_empty_pages = 0
        
        for page_num in range(1, max_pages + 1):
            if self.row_limit and len(all_rows) >= self.row_limit:
                log.info(f"Limite de {self.row_limit} linhas atingido. Encerrando.")
                break
            
            log.info(f"📄 Página {page_num}: GET {target_url} | params={params}")

            try:
                response = self._make_request(target_url, params, self._main_rate_limiter)
                payload = response.json()
            except AuthenticationError:
                raise
            except Exception as e:
                error_payload = getattr(getattr(e, 'response', None), 'text', '{}')
                log.error(f"Falha crítica ao buscar a página {page_num}: {e}. Corpo: {error_payload}", exc_info=False)
                raise DataExtractionError(f"Falha na requisição da página {page_num}") from e
            
            page_data = self._get_data_from_payload(payload, target_data_path, expect_list=True)

            num_records = len(page_data)
            all_rows.extend(page_data)
            log.info(f"   -> Recebidos: {num_records} registos | Total acumulado na passagem: {len(all_rows)}")
            
            if self.row_limit and len(all_rows) >= self.row_limit:
                excess = len(all_rows) - self.row_limit
                if excess > 0:
                    all_rows = all_rows[:self.row_limit]
                    log.info(f"   -> Aplicado row_limit: removidos {excess} registros extras")
                log.info(f"   -> Limite de {self.row_limit} linhas atingido. Encerrando.")
                break
            
            if num_records == 0:
                consecutive_empty_pages += 1
                if consecutive_empty_pages >= 3:
                    log.info(f"✅ Encontradas {consecutive_empty_pages} páginas vazias em sequência. Assumindo fim dos dados.")
                    break
            else:
                consecutive_empty_pages = 0

            if num_records < page_size:
                log.info(f"✅ Última página detetada ({num_records} de {page_size} registos). Encerrando paginação.")
                break

            params = self._get_next_page_params(params)
            if not params: break
            
            if self.delay_between_pages_ms and self.delay_between_pages_ms > 0:
                delay_seconds = self.delay_between_pages_ms / 1000
                log.info(f"   -> Aguardando {delay_seconds:.2f}s antes da próxima página...")
                time.sleep(delay_seconds)
        else:
            raise DataExtractionError(f"Limite de {max_pages} páginas atingido antes do fim da extração.")

        return all_rows

    def _fetch_parent_child_pages(self, params_override: Dict) -> List[Dict]:
        """
        Executa a busca dos Pais, faz o Chunking (Lotes) se necessário, 
        e busca os Filhos injetando os parâmetros na URL ou no Payload.
        """
        all_children: List[Dict] = []
        
        # 1. Recupera as regras do Job
        parent_endpoint = self.parent_sync.get("endpoint")
        url_param_field = self.parent_sync.get("url_param_field", "id")
        parent_data_path = self.parent_sync.get("data_path", self.data_path)
        
        # NOVOS PARÂMETROS PARA BATCHING
        chunk_size = self.parent_sync.get("chunk_size", 1)
        inject_as = self.parent_sync.get("inject_as", "url") # Pode ser "url" ou "param"
        param_name = self.parent_sync.get("param_name", url_param_field)
        
        parent_full_url = f"{self._base_url}/{parent_endpoint.lstrip('/')}"
        
        log.info(f"👨‍👦 [Parent-Child] Buscando entidades Pai em: {parent_full_url}")
        
        parents = self._fetch_all_pages(
            params_override=params_override, 
            custom_url=parent_full_url, 
            custom_data_path=parent_data_path
        )
        
        if not parents:
            log.warning("Nenhum registro Pai encontrado. Extração hierárquica vazia.")
            return []
            
        child_base_url = self.full_endpoint_url 
        
        # 2. Coletar todos os IDs válidos dos pais
        valid_parents = [p for p in parents if p.get(url_param_field) not in (None, "None", "")]
        log.info(f"📦 Total de Pais válidos encontrados: {len(valid_parents)}")

        # 3. Lógica de CHUNKING (Dividir a lista grande em lotes menores)
        for i in range(0, len(valid_parents), chunk_size):
            # Pega uma "fatia" da lista (ex: do 0 ao 50)
            chunk = valid_parents[i : i + chunk_size]
            chunk_ids = [str(p.get(url_param_field)) for p in chunk]
            
            # Prepara variáveis para a requisição do Filho
            child_url = child_base_url
            child_params = params_override.copy() if params_override else {}

            # 4. Injeção dos Dados (Roteamento)
            if inject_as == "param":
                # O requests aceita listas e formata como ?param=1&param=2 automaticamente
                child_params[param_name] = chunk_ids
                log.info(f"   -> Lote [{i+1} a {i+len(chunk)}/{len(valid_parents)}] - Buscando {len(chunk_ids)} filhos por Params.")
            else:
                # Fallback antigo: String Formatter na URL (para chunk_size=1, como as Situações)
                child_url = child_base_url.format(**{url_param_field: chunk_ids[0]})
                log.info(f"   -> Lote [{i+1}/{len(valid_parents)}] - Buscando filho por URL: {child_url}")
            
            # 5. Busca os filhos
            children = self._fetch_all_pages(
                params_override=child_params,
                custom_url=child_url,
                custom_data_path=self.data_path
            )
            
            # 6. ENRIQUECIMENTO DE DADOS DO PAI NO FILHO
            # (Injeta os metadados do pai em CADA filho retornado daquele lote)
            for child in children:
                if isinstance(child, dict):
                    # Como no lote os filhos vêm misturados, precisamos descobrir de qual pai ele é.
                    # Assume-se que o filho retornado tem alguma chave que o ligue ao pai (geralmente o próprio id)
                    # Isso é configurado no mappings.py via inherit_from_parent
                    for parent_key, child_key in self.inherit_from_parent.items():
                        # Procura na lista de "chunk" qual pai gerou este filho
                        # Obs: Se a API não devolver o ID do pai no json do filho de estoques,
                        # avise-me, pois precisaremos de uma lógica de de-para local.
                        
                        # Injeção simples baseada no primeiro pai (perfeito para chunk_size=1)
                        # Para chunk_size > 1, injeta se o filho tiver o ID do pai nele.
                        child_parent_id = str(child.get(param_name, child.get('produto', {}).get('id', '')))
                        matching_parent = next((p for p in chunk if str(p.get(url_param_field)) == child_parent_id), chunk[0])
                        
                        child[child_key] = matching_parent.get(parent_key)
                        
                all_children.append(child)
                
        return all_children

    def _enrich_one_detail(self, item_id: Any) -> Optional[Dict]:
        with self._enrich_semaphore:
            last_error = None
            for attempt in range(2):
                try:
                    detail_url = f"{self.full_endpoint_url}/{item_id}"
                    response = self._make_request(detail_url, params={}, rate_limiter=self._enrich_rate_limiter)
                    enriched_list = self._get_data_from_payload(response.json(), self.detail_data_path)
                    if not enriched_list or not isinstance(enriched_list[0], dict):
                        raise DataExtractionError(f"Detalhe vazio ou inválido para ID {item_id}.")
                    return enriched_list[0]
                except AuthenticationError:
                    raise
                except Exception as e:
                    last_error = e
                    if attempt == 0:
                        log.warning(f"⚠️ Tentativa 1 falhou ao enriquecer ID {item_id}: {e}. Retry em 2s...")
                        time.sleep(2)
            log.error(f"Falha ao enriquecer ID {item_id}: {last_error}")
            raise DataExtractionError(f"Falha ao enriquecer ID {item_id}.") from last_error

    def _enrich_data_raw(self, raw_data: List[Dict]) -> List[Dict]:
        """Versão do enriquecimento que opera sobre a lista de dicionários brutos."""
        if not raw_data:
            return raw_data

        if any(not isinstance(item, dict) or item.get(self.id_key) is None for item in raw_data):
            raise DataExtractionError(f"Registro sem '{self.id_key}' na listagem para enriquecimento.")

        ids_to_fetch = list(dict.fromkeys(item[self.id_key] for item in raw_data))
            
        log.info(f"🔎 Enriquecendo {len(ids_to_fetch)} registos com estratégia '{self.enrichment_strategy}'...")
        enriched_rows: List[Dict] = []
        if self.enrichment_strategy == 'concurrent':
            with ThreadPoolExecutor(max_workers=self._detail_workers) as executor:
                results = executor.map(self._enrich_one_detail, ids_to_fetch)
                enriched_rows = [row for row in results if row is not None]
        else: # sequential
            for i, item_id in enumerate(ids_to_fetch):
                if (i + 1) % 50 == 0: 
                    log.info(f"   ... {i+1}/{len(ids_to_fetch)} detalhes buscados")
                detail = self._enrich_one_detail(item_id)
                if detail: enriched_rows.append(detail)
        
        if len(enriched_rows) != len(ids_to_fetch):
            raise DataExtractionError(
                f"Enriquecimento incompleto: {len(enriched_rows)} de {len(ids_to_fetch)} detalhes recebidos."
            )

        return enriched_rows
    
    def _get_first_page_params(self, base_params: Dict) -> Dict:
        params = base_params.copy()
        if self.paging.get("mode") == "page":
            params[self.paging.get("page_param", "page")] = self.paging.get("start_page", 1)
            params[self.paging.get("size_param", "limite")] = self.paging.get("size", 100)
        return params

    def _get_next_page_params(self, current_params: Dict) -> Optional[Dict]:
        if self.paging.get("mode") == "page":
            next_params = current_params.copy()
            page_param = self.paging.get("page_param", "page")
            next_params[page_param] = current_params.get(page_param, 1) + 1
            return next_params
        return None

    def _get_data_from_payload(self, payload: Any, path: Optional[str], *, expect_list: bool = False) -> List[Dict]:
        """
        Extrai os dados do payload de forma robusta. 
        """
        data = payload
        
        if path:
            try:
                for key in path.split('.'):
                    if not isinstance(data, dict):
                        raise DataExtractionError(f"Caminho de dados '{path}' inválido no payload.")
                    data = data[key]
            except KeyError as exc:
                raise DataExtractionError(f"Caminho de dados '{path}' não encontrado no payload.") from exc

        if expect_list:
            if not path and isinstance(data, dict):
                for key in ("data", "items", "results", "content"):
                    if key in data:
                        data = data[key]
                        break
            if not isinstance(data, list):
                raise DataExtractionError("Listagem da API não contém uma lista de registros.")
            return data
        
        if isinstance(data, dict):
            for key in ("data", "items", "results", "content"):
                if key in data and isinstance(data[key], list):
                    return data[key]
            return [data]

        if isinstance(data, list):
            return data

        raise DataExtractionError("Payload da API não pôde ser processado em registros.")
