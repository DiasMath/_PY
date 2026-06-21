# 📘 DataMat - Documentação Oficial de Contratos (Jobs)

**Versão:** 1.0  
**Escopo:** Mapeamento, Configuração e Orquestração de Extrações (ETL/ELT).  

Bem-vindo à documentação arquitetural de Jobs do DataMat. Nesta estrutura, a classe `Job` (definida em `models.py`) atua como um **contrato estrito**. Ela dita ao orquestrador central **O QUE** extrair, **DE ONDE** extrair, **COMO** lidar com os limites da fonte, e **ONDE** carregar os dados na Staging Area (MySQL).

Nenhum adaptador deve ser instanciado manualmente pelo analista; a orquestração lê este contrato e delega a função via *Factory Pattern*.

---

## 🏗️ 1. Identificação e Roteamento (Core)

Estes são os parâmetros obrigatórios que identificam o Job e dizem ao orquestrador quais regras de negócio (de-para) aplicar.

* **`name`** *(str)*: Nome descritivo do job. Utilizado para emissão de logs, rastreabilidade e alertas de falha. Exemplo: `"Carga STG Bling Pedidos Venda"`.
* **`type`** *(str)*: Define a estratégia de extração acionando o adaptador correspondente. 
  * Valores permitidos: `'api'`, `'file'`, `'db'`, `'google_sheets'`, `'google_drive'`.
* **`map_id`** *(str)*: A "cola" entre o Job e as regras de transformação. O orquestrador buscará este ID exato no dicionário `MAPPINGS` (em `mappings.py`) para saber como renomear colunas e validar tipos via **pandera**.

---

## 🎯 2. Configuração de Destino (Staging Area)

Onde os dados processados e validados irão aterrissar.

* **`db_name`** *(str)*: Nome da variável de ambiente (definida no arquivo `.env`) que aponta para o schema do banco de dados do tenant. Ex: `"DB_STG_NAME"`.
* **`table`** *(str)*: O nome exato da tabela física no MySQL que receberá os dados. Ex: `"tbSTG_BLING_Pedidos"`.

---

## ⚙️ 3. Estratégias de Carga e Incrementalidade

Parâmetros que gerenciam o ciclo de vida dos dados e o volume transacionado no banco de dados.

* **`merge_mode`** *(str, default="legacy")*: Define como a estratégia de banco de dados realizará o *UPSERT* (Update/Insert) no destino.
  * `"legacy"`: Método agnóstico que compara linha a linha usando tabelas temporárias. Mais lento, porém seguro se a tabela MySQL não possuir restrições severas de chave.
  * `"iodku"`: Usa a instrução nativa do MySQL `INSERT ... ON DUPLICATE KEY UPDATE`. Extremamente performático, mas falhará se a tabela destino não tiver uma `PRIMARY KEY` ou `UNIQUE KEY` correspondente à chave de negócio.
* **`truncate`** *(bool, default=False)*: Se `True`, o orquestrador fará um `TRUNCATE TABLE` limpando todo o histórico do MySQL antes de iniciar a carga. Mandatório para "Cargas Full" manuais.

### 📅 incremental_config

Configura a "janela móvel" (Rolling Window) de extração. Essencial para não sobrecarregar as APIs buscando anos de histórico todos os dias.

```python
incremental_config={
    "enabled": True,                    # Ativa/desativa a carga incremental
    "days_to_load": 30,                 # Quantos dias atrás buscar (a partir de hoje)
    "date_param_start": "dataInicial",  # Nome do parâmetro de data inicial na API
    "date_param_end": "dataFinal",      # Nome do parâmetro de data final na API
    "date_format": "dd/mm/yyyy",        # Formato da data (padrão: yyyy-mm-dd)
    "date_filter_field": "tipoFiltro",  # Opcional: campo extra de filtro
    "date_filter_value": "V"            # Opcional: valor do filtro extra
}
```

**Formatos de data suportados:**

| Formato | String | Exemplo de Saída |
|---------|--------|------------------|
| ISO padrão | `yyyy-mm-dd` | 2026-04-17 |
| Brasileiro | `dd/mm/yyyy` | 17/04/2026 |
| Americano | `mm/dd/yyyy` | 04/17/2026 |
| Com barras | `yyyy/mm/dd` | 2026/04/17 |
| Com horário | `yyyy-mm-dd HH:MM:SS` | 2026-04-17 14:30:00 |

> **Nota:** Se `date_format` não for informado, o padrão será `yyyy-mm-dd` (ISO).
> Não é necessário usar `%` - o sistema converte automaticamente.

### 📅 full_load_config

Permite o agendamento de uma Carga Full autônoma. Se o dia da semana bater com a regra, o job ignora a extração incremental e limpa a tabela.

```python
full_load_config={
    "weekday": 6,                       # Dia da semana (0=Segunda, 6=Domingo)
    "truncate": True,                   # Limpa a tabela antes da carga
    "years": [2025, 2026],              # Anos para carregar (cria sequência de datas)
    "date_param_start": "dataInicial",  # Nome do parâmetro de data inicial na API
    "date_param_end": "dataFinal",      # Nome do parâmetro de data final na API
    "date_format": "dd/mm/yyyy",        # Formato da data (padrão: yyyy-mm-dd)
    "date_filter_param": "tipoData",    # Opcional: parâmetro extra de filtro
    "date_filter_value": "V"            # Opcional: valor do filtro extra
}
```

* **`params`** *(dict, opcional)*: Filtros estáticos enviados na URL da API ou na Query do banco. Ex: `{"situacao": 1, "tipo": "V"}`.
* **`param_matrix`** *(dict, opcional)*: O multiplicador de Jobs. Força o adaptador a realizar o fluxo inteiro de extração para cada item de uma lista. Ex: `{"situacao": [1, 2, 3]}` rodará o pipeline inteiro três vezes, uma para cada situação.
* **`param_sequence`** *(list, opcional)*: Encadeamento de parâmetros para requisições que exigem passos ordenados ou paginação baseada em cursor complexo.

---

## 🌐 4. Parâmetros Específicos: API REST (`type="api"`)

O adaptador de APIs é o mais sensível da arquitetura devido a paginações, expiração de tokens e bloqueios por limites de tráfego (*Rate Limit*).

* **`endpoint`** *(str)*: A rota alvo a partir da URL Base do sistema. Ex: `"pedidos/vendas"`.
* **`auth`** *(dict)*: Dicionário padronizado com as regras de autenticação. O campo `kind` define o tipo — ver tabela abaixo.
* **`paging`** *(dict)*: Mecanismo de paginação. Ex: `{"mode": "page", "page_param": "pagina", "size_param": "limite", "size": 100}`.
* **`data_path`** *(str)*: O nó principal do JSON onde o array de registros se encontra. Se o JSON retorna `{"data": [{"id": 1}, {"id": 2}]}`, o data_path é `"data"`. Se vier na raiz, use `None`.
* **`max_passes`** *(int, default=1)*: Número de tentativas completas. Útil para APIs com intermitência de rede.
* **`delay_between_pages_ms`** *(int, opcional)*: Freio de mão para paginação. Insere `time.sleep()` em milissegundos entre as requisições de páginas.
* **`requests_per_minute`** *(int)*: O limitador (*Rate Limit*) principal. Se configurado como `180`, o orquestrador fará o bloqueio rítmico, prevenindo o temido erro HTTP 429 (Too Many Requests).

### 🔑 Tipos de Autenticação Suportados

O campo `kind` do dict `auth` define qual mecanismo é usado. A factory cria o client correto automaticamente.

| `kind` | Descrição | Campos obrigatórios |
|--------|-----------|---------------------|
| `oauth2_generic` | OAuth2 Authorization Code (Bling, Tiny) | `client_id_env`, `client_secret_env`, `token_url_env`, `redirect_uri_env` |
| `api_key` | API Key estática (header ou query) | `key_env` |
| `basic_auth` | HTTP Basic Authentication | `username_env`, `password_env` |
| `service_account` | Google Service Account | `credentials_path` (tratado pelos Google adapters) |
| `none` | Sem autenticação | — |

#### Exemplo: OAuth2
```python
auth={
    "kind": "oauth2_generic",
    "client_id_env": "OAUTH_CLIENT_ID",
    "client_secret_env": "OAUTH_CLIENT_SECRET",
    "token_url_env": "OAUTH_TOKEN_URL",
    "redirect_uri_env": "OAUTH_REDIRECT_URI"
}
```

#### Exemplo: API Key (header)
```python
auth={
    "kind": "api_key",
    "key_env": "MINHA_API_KEY",
    "header_name": "X-API-Key",
    "send_as": "header"
}
```

#### Exemplo: API Key (query string)
```python
auth={
    "kind": "api_key",
    "key_env": "MINHA_API_KEY",
    "send_as": "query",
    "header_name": "api_key"
}
```

#### Exemplo: Basic Auth
```python
auth={
    "kind": "basic_auth",
    "username_env": "API_USERNAME",
    "password_env": "API_PASSWORD"
}
```

> **Nota:** Para mais detalhes sobre cada tipo, veja `Doc_Auth.md`.

### 🔍 Destaque Especial: Enriquecimento de Dados (*Enrichment by ID*)

A arquitetura de muitas APIs modernas (como Bling V3, Shopify, VTEX) adota o padrão de retornar listagens rasas. Por exemplo, a rota `/pedidos` retorna apenas os IDs e os totais dos pedidos, omitindo os itens comprados ou parcelas. 
Para obter o dado completo, somos forçados a realizar o padrão de requisição "N+1" (1 chamada para listar 100 pedidos + 100 chamadas individuais para detalhar cada pedido).

A engine do DataMat abstrai e resolve esse problema automaticamente se você configurar os parâmetros abaixo:

* **`enrich_by_id`** *(bool, default=False)*: O gatilho mestre. Quando `True`, após extrair e paginar a lista principal, o adaptador interrompe o fluxo, varre os registros encontrados e monta requisições individuais (`GET /endpoint/{id}`) para enriquecer o objeto antes de entregá-lo ao `Pandas`.
* **`id_key`** *(str, default="id")*: A chave no JSON da listagem rasa que contém o identificador a ser injetado na URL de detalhe. Pode ser customizado para `"codigo"`, `"uuid"`, etc.
* **`detail_data_path`** *(str)*: O nó do JSON da resposta **detalhada** onde os dados estão. Muitas vezes a listagem vem no nó `"data"` (que é um *array*), mas o detalhe individual vem em `"data"` (que é um *objeto/dict*). Informar isso garante que o adaptador "descasque" o JSON corretamente.
* **`enrichment_strategy`** *(str, default="sequential")*:
  * `"sequential"`: Bate na API id por id. É mais lento, mas **totalmente seguro** contra bloqueios de APIs severas, mantendo a ordem dos processos.
  * `"concurrent"`: Usa multithreading (`ThreadPoolExecutor`) para bater em múltiplos IDs simultaneamente. Reduz drasticamente o tempo, mas consome a cota de Rate Limit rapidamente.
* **`enrichment_requests_per_minute`** *(int, opcional)*: Permite definir um *Rate Limit* exclusivo para o pool do enrichment. Se a API permite 180 req/min geral, podemos colocar a listagem a 180 e as threads de enriquecimento limitadas a 120 para garantir estabilidade.

---

## 📁 5. Parâmetros Específicos: Arquivos Locais (`type="file"`)

Lê arquivos físicos persistidos no servidor onde o pipeline roda.

* **`file`** *(str)*: O caminho relativo do arquivo a partir da raiz do repositório. Ex: `"tenants/LOJAJUNTOS/data/movimentacoes.csv"`.
* **`delimiter`** *(str, default=";")*: Informação vital para `pd.read_csv()` identificar a separação de colunas.
* **`sheet`** *(str, opcional)*: Nome da aba caso o arquivo seja uma planilha Excel (`.xlsx`).

---

## 🗄️ 6. Parâmetros Específicos: Banco de Dados de Origem (`type="db"`)

Executa a estratégia de *Query Pushdown*, processando a filtragem diretamente no motor do banco de origem (ERP legado).

* **`source_url`** *(str)*: String de conexão válida do SQLAlchemy (ex: `postgresql://user:pass@host:5432/db`).
* **`query`** *(str)*: A query SQL bruta. **Recomendação de QA:** Nunca use `SELECT *`. Mapeie estritamente as colunas necessárias e traga os dados já filtrados (cláusula `WHERE`) para preservar a memória RAM do DataMat.

---

## ☁️ 7. Parâmetros Específicos: Google Workspace (`type="google_sheets" | "google_drive"`)

Garante a abstração de integrações baseadas em Contas de Serviço (Service Accounts) do Google Cloud.

* **`auth`** *(dict)*: Dicionário contendo o caminho físico para o arquivo JSON de segredos. Ex: `{"credentials_path": ".secrets/google_credentials.json"}`.

### `type="google_sheets"` (Integração em Memória via API)
Lê células da nuvem diretamente para a RAM, sem baixar arquivos. Ideal para planilhas de *De-Para*, orçamentos e cadastros mantidos por usuários de negócio.
* **`spreadsheet_id`** *(str)*: O código alfanumérico longo encontrado na URL da planilha do cliente.
* **`sheet_range`** *(str)*: O escopo da extração. Ex: `"Metas_Vendas!A1:H1000"`.

### `type="google_drive"` (Download Proxy via FileAdapter)
Localiza um arquivo binário no Drive (ex: um `.csv` enorme jogado lá pelo sistema antigo do cliente), realiza o download para a máquina local e invoca de forma encapsulada o `FileSourceAdapter` para processá-lo.
* **`file_id`** *(str)*: O código alfanumérico longo do arquivo, obtido pelo link de compartilhamento do Drive.
* **`file`** *(str)*: O caminho local e nome sob o qual o arquivo será **obrigatoriamente salvo**. (Ex: `"tenants/LOJAJUNTOS/data/clientes_legado.csv"`). 
* **`delimiter`** e **`sheet`**: Repassados internamente ao `FileAdapter` após o sucesso do download.

---

## 📖 8. Cookbook (Exemplos de Implementação no `jobs.py`)

### Exemplo 1: O "Boss" das APIs - Extração Incremental com Enriquecimento
*Busca pedidos dos últimos 30 dias. Para cada pedido, busca o detalhe dos itens vendidos e orquestra a taxa de requisições para evitar o bloqueio.*

```python
Job(
    name="Carga STG Pedidos com Itens (Bling)",
    type="api",
    map_id="map_bling_pedido_item",
    db_name="DB_STG_NAME",
    table="tbSTG_BLING_PedidoItem",
    endpoint="pedidos/vendas",
    auth={
        "kind": "oauth2_generic",
        "client_id_env": "OAUTH_CLIENT_ID",
        "client_secret_env": "OAUTH_CLIENT_SECRET",
        "token_url_env": "OAUTH_TOKEN_URL",
        "redirect_uri_env": "OAUTH_REDIRECT_URI"
    },
    
    # Paginação e Navegação no JSON
    paging={"mode": "page", "page_param": "pagina", "size_param": "limite", "size": 100},
    data_path="data",
    
    # Enriquecimento
    enrich_by_id=True,
    detail_data_path="data",
    enrichment_strategy='sequential',
    requests_per_minute=180,
    
    # Carga Incremental Móvel
    incremental_config={
        "enabled": True,
        "date_param_start": "dataInicial",
        "date_param_end": "dataFinal",
        "date_format": "dd/mm/yyyy",  # Formato brasileiro
        "days_to_load": 30
    }
)
```

### Exemplo 2: API com API Key (Header)
*Conexão com API interna que usa API Key no header.*

```python
Job(
    name="Carga STG API Interna Clientes",
    type="api",
    map_id="map_api_interna_clientes",
    db_name="DB_STG_NAME",
    table="tbSTG_API_Clientes",
    endpoint="clientes",
    auth={
        "kind": "api_key",
        "key_env": "API_INTERNA_KEY",
        "header_name": "X-API-Key",
        "send_as": "header"
    },
    paging={"mode": "page", "page_param": "page", "size_param": "per_page", "size": 50},
    data_path="data",
    requests_per_minute=60,
    truncate=True
)
```

### Exemplo 3: API com API Key (Query String)
*API que recebe a chave via parâmetro na URL.*

```python
Job(
    name="Carga STG API Publica Produtos",
    type="api",
    map_id="map_api_publica_produtos",
    db_name="DB_STG_NAME",
    table="tbSTG_API_Produtos",
    endpoint="produtos",
    auth={
        "kind": "api_key",
        "key_env": "API_PUBLICA_KEY",
        "send_as": "query",
        "header_name": "api_key"
    },
    data_path="results",
    requests_per_minute=30,
    truncate=True
)
```

### Exemplo 4: API com Basic Auth
*Conexão com API legada que usa Basic Authentication.*

```python
Job(
    name="Carga STG API Legada Estoque",
    type="api",
    map_id="map_api_legada_estoque",
    db_name="DB_STG_NAME",
    table="tbSTG_API_Estoque",
    endpoint="estoque/produtos",
    auth={
        "kind": "basic_auth",
        "username_env": "API_LEGADA_USER",
        "password_env": "API_LEGADA_PASS"
    },
    data_path="items",
    requests_per_minute=100,
    truncate=True
)
```

### Exemplo 5: Carga Full com Formato de Data Personalizado
*Carrega dados de anos anteriores usando formato brasileiro de data.*

```python
Job(
    name="Carga STG Notas Fiscais Full",
    type="api",
    map_id="map_bling_notas_fiscais",
    db_name="DB_STG_NAME",
    table="tbSTG_BLING_NotasFiscais",
    endpoint="notas_fiscais",
    auth={
        "kind": "oauth2_generic",
        "client_id_env": "OAUTH_CLIENT_ID",
        "client_secret_env": "OAUTH_CLIENT_SECRET",
        "token_url_env": "OAUTH_TOKEN_URL",
        "redirect_uri_env": "OAUTH_REDIRECT_URI"
    },
    paging={"mode": "page", "page_param": "pagina", "size_param": "limite", "size": 100},
    data_path="data",
    truncate=True,
    
    # Carga Full aos domingos
    full_load_config={
        "weekday": 6,  # Domingo
        "truncate": True,
        "years": [2024, 2025, 2026],
        "date_param_start": "dataEmissaoInicial",
        "date_param_end": "dataEmissaoFinal",
        "date_format": "dd/mm/yyyy"  # Formato brasileiro
    }
)
```

### Exemplo 6: O Roteador Transparente do Google Drive
Faz download seguro de um arquivo de fechamento financeiro, salva na pasta de staging local e processa os dados com a resiliência do FileAdapter.

```Python
Job(
    name="Carga Movimentações Fechamento (Drive)",
    type="google_drive",
    map_id="map_movimentacoes_fechamento",
    db_name="DB_STG_NAME",
    table="tbSTG_DRIVE_Movimentacoes",
    auth={"credentials_path": ".secrets/google_credentials_loja.json"},
    
    # Parâmetros de Nuvem
    file_id="1xZy9A2B3C4D5E6F7G8H9I0J", 
    
    # Parâmetros de Disco (repassados ao FileAdapter)
    file="tenants/LOJAJUNTOS/data/movimentacoes_fechamento.csv",
    delimiter=";",
    truncate=True
)
```