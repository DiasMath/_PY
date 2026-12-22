from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

@dataclass
class Job:
    """
    Define a estrutura de um Job de extração para a Staging Area.
    Cada instância desta classe representa uma fonte de dados a ser processada.
    """
    
    # ==========================================
    # 1. IDENTIFICAÇÃO E MAPEAMENTO
    # ==========================================
    name: str    # Nome amigável do job (ex: "Carga STG Bling Pedidos"). Aparecerá nos logs.
    type: str    # Tipo do adaptador que será acionado ('api', 'file', 'db', 'google_sheets', 'google_drive').
    map_id: str  # Chave que conecta este Job à sua regra de limpeza no dicionário MAPPINGS (mappings.py).

    # ==========================================
    # 2. CONFIGURAÇÃO DE DESTINO (MYSQL)
    # ==========================================
    db_name: str # Nome da variável de ambiente que contém o nome do banco (ex: "DB_STG_NAME").
    table: str   # Nome da tabela de destino no banco de dados (ex: "tbSTG_BLING_Pedidos").

    # ==========================================
    # 3. PARÂMETROS GERAIS E ESTRATÉGIA DE CARGA
    # ==========================================
    params: Optional[Dict[str, Any]] = None
        # Parâmetros estáticos enviados na requisição da API ou Query do BD.
    
    incremental_config: Optional[Dict[str, Any]] = None  
        # Configuração para buscar apenas os "últimos X dias". Sobrepõe se colocar data no param_matrix.
        # Ex: {
        #    "enabled": True, 
        #    "days_to_load": 7, 
        #    "date_param_start": "dataInicial", 
        #    "date_param_end": "dataFinal",
        #    "date_format": "dd/mm/yyyy",   # Opcional - formato da data (padrão: yyyy-mm-dd)
        #    "date_filter_field": "tipoFiltro",  # Opcional (solicitado)
        #    "date_filter_value": "V"            # Opcional (solicitado)
        # }
    
    full_load_config: Optional[Dict[str, Any]] = None
        # Automatiza a Carga Full (tudo de novo) em dias específicos da semana.
        # Ex: {
        #     "weekday": 6, # 0=Seg, 6=Dom
        #     "delete_insert": True,
        #     "years": [2025, 2026],
        #     "date_param_start": "dataEmissaoInicial",
        #     "date_param_end": "dataEmissaoFinal",
        #     "date_format": "dd/mm/yyyy",   # Opcional - formato da data (padrão: yyyy-mm-dd)
        #     "date_filter_param": "tipoData", # Opcional
        #     "date_filter_value": "V"         # Opcional
        # },
    
    merge_mode: str = "legacy"  
        # Define a estratégia SQL no destino:
        # "legacy": Compara linha a linha (lento, mas seguro se não houver Unique Key restrita).
        # "iodku": Usa INSERT ON DUPLICATE KEY UPDATE (muito mais rápido, exige PK/UK no MySQL).

    delete_insert: bool = False  
        # Se True, executa um DELETE total antes do INSERT (pode fazer rollback, mais seguro que TRUNCATE).

    min_rows: int = 0
        # Mínimo de registros brutos esperados; 0 permite uma extração vazia legítima.

    parallel: bool = False
        # Se True, este job pode rodar em paralelo com outros jobs que também tenham parallel=True.
        # Suportado APENAS para type='file' ou type='db', pois não possuem rate limit externo.
        # Jobs tipo 'api' e 'google' NÃO devem ser paralelizados (rate limit / quota).
        # O número máximo de workers paralelos é controlado por WORKERS_PER_CLIENT no .env.
        # Se parallel=True em job de tipo inválido, o job roda em sequência com warning no log.

    # ==========================================
    # 4. ESPECÍFICOS: APIs REST (Ex: Bling)
    # ==========================================
    endpoint: Optional[str] = None               # Caminho relativo da API (ex: "pedidos/vendas").
    auth: Optional[Dict[str, Any]] = None        # Dicionário com config de OAuth2 ou Service Account.
    paging: Optional[Dict[str, Any]] = None      # Regras de paginação (ex: {"mode": "page", "page_param": "pagina"}).
    data_path: Optional[str] = None              # Qual chave do JSON de retorno contém a lista de dados (ex: "data").
    detail_data_path: Optional[str] = None       # Qual chave do JSON de retorno contém os dados na chamada de enriquecimento.
    enrich_by_id: bool = False                   # Se True, após listar, faz uma nova requisição para cada ID para pegar detalhes.
    enrichment_strategy: str = 'sequential'      # 'concurrent' (Threads) ou 'sequential' (Lento, mas não estoura rate limit).
    requests_per_minute: Optional[int] = 60      # Controle rígido de Rate Limit para não tomar block da API.
    enrichment_requests_per_minute: Optional[int] = None # Rate Limit específico para as chamadas de detalhe (se None, usa o principal).
    delay_between_pages_ms: Optional[int] = None # Pausa forçada entre páginas (ex: 500 para meia segundo).
    max_passes: int = 1                          # Número de tentativas (retries) caso a API retorne erros intermitentes.
    id_key: str = "id"                           # Chave que identifica o ID no JSON para o processo de enriquecimento.

    param_matrix: Optional[Dict[str, List[Any]]] = None
        # Usado para forçar a API a rodar múltiplas vezes, iterando sobre listas (ex: listar por 'situacao': [1,2,3]).
    
    param_sequence: Optional[List[Dict[str, Any]]] = None
        # Usado para encadear requisições complexas que dependem de passos ordenados.

    parent_sync: Optional[Dict[str, Any]] = None
        # Define as regras para rotas de API que exigem uma requisição prévia (Pai) 
        # para descobrir os IDs necessários para montar a URL da requisição final (Filho).
        #
        # Estrutura esperada do Dicionário:
        # {
            #     "endpoint": str,        -> (Obrigatório) Rota para buscar a lista de pais (Ex: 'produtos')
            #     "url_param_field": str, -> (Obrigatório) Campo do JSON Pai que contém o ID (Ex: 'id')
            #     "data_path": str,       -> (Opcional) Caminho do array no JSON do Pai. Se omitido, herda o do Job.
            #     "chunk_size": int,      -> (Opcional) Agrupa N IDs por requisição ao Filho (Padrão: 1).
            #     "inject_as": str,       -> (Opcional) 'url' (substitui na string) ou 'param' (envia na query string). Padrão: 'url'
            #     "param_name": str       -> (Opcional) Nome da variável se inject_as='param' (Ex: 'idsProdutos[]'). Padrão: valor do url_param_field.
        # }

    # ==========================================
    # 5. ESPECÍFICOS: ARQUIVOS LOCAIS (File)
    # ==========================================
    # NOTE: 'file' = leitura (File Adapter). 'destination_path' = escrita (Drive/Sheets download).
    file: Optional[str] = None      # Caminho físico do arquivo local para LEITURA (File Adapter).
    destination_path: Optional[str] = None  # Caminho de DESTINO para downloads (Google Drive/Sheets).
    sheet: Optional[str] = None     # Nome da aba a ser lida, caso o arquivo seja um Excel (.xlsx).
    delimiter: Optional[str] = ';'  # Delimitador usado se o arquivo for um .csv (padrão é ponto-e-vírgula).

    # ==========================================
    # 6. ESPECÍFICOS: GOOGLE WORKSPACE (Drive / Sheets)
    # ==========================================
    spreadsheet_id: Optional[str] = None # O código alfanumérico longo presente na URL do Google Sheets.
    sheet_range: Optional[str] = None    # A aba e as colunas a serem extraídas. Ex: 'AbaVendas!A1:Z1000'.
    file_id: Optional[str] = None        # O código alfanumérico longo do arquivo (CSV/XLSX) armazenado no Google Drive.
    # Quando for usar, colocar no jobs.
    # GOOGLE_AUTH_CONFIG: Dict[str, Any] = {
    # "kind": "service_account",
    # "credentials_path": ".secrets/google_credentials.json",
    # }

    # ==========================================
    # 7. ESPECÍFICOS: BANCO DE DADOS (DB)
    # ==========================================
    source_url: Optional[str] = None # String de conexão SQLAlchemy de origem (ex: Firebird, Postgres).
    query: Optional[str] = None      # A instrução SELECT usada para extrair os dados da origem.
