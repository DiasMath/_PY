# DataMat - Documentação de Adapters

Este documento detalha os adapters disponíveis no DataMat, explicando como cada um funciona, quais parâmetros aceita e como usá-los nos Jobs.

---

## 1. Visão Geral

### 1.1 O que são Adapters?

Adapters são **classes responsáveis pela extração de dados** de varias fontes diferentes. A DataMat segue o padrão de projeto **Strategy**, permitindo adicionar novas fontes de dados sem alterar o código core.

Cada adapter implementa a interface `SourceAdapter`:
```python
class SourceAdapter(ABC):
    @abstractmethod
    def extract_raw(self) -> pd.DataFrame:
        ...
```

O `datamat.py` usa esses adapters através do método `run_etl_job()`, independentemente da fonte de dados.

### 1.2 Hierarquia de Classes

```
SourceAdapter (Abstract Base)
├── FileSourceAdapter      → CSV, TXT, Excel
├── APISourceAdapter       → APIs REST (Bling, Tiny, etc)
├── DatabaseSourceAdapter  → Banco de dados SQL
├── GoogleSheetsAdapter   → Google Sheets (API)
└── GoogleDriveAdapter   → Google Drive (arquivos)
```

---

## 2. File Adapter (FileSourceAdapter)

### 2.1 Quando Usar

Use o adapter de arquivo quando os dados estiverem em:
- Arquivos CSV ou TXT local
- Planilhas Excel (.xlsx, .xls)

### 2.2 Parâmetros

| Parâmetro | Tipo | Obrigatório | Descrição |
|-----------|-----|-------------|-----------|
| `path` | str | Sim | Caminho do arquivo (absoluto ou relativo à raiz) |
| `delimiter` | str | Não | Delimitador CSV (padrão: `;`) |
| `sheet` | str | Não | Nome da aba Excel (padrão: primeira) |
| `header` | int | Não | Linha do cabeçalho (padrão: 0) |
| `dtype` | dict | Não | Tipos forçados por coluna |

### 2.3 Exemplo em Jobs

```python
# jobs.py - Carga de arquivo CSV
Job(
    name="Carga Clientes CSV",
    map_id="map_clientes_csv",
    type="file",  # Importante!
    db_name="DB_STG_NAME",
    table="tbSTG_Clientes",
    file="tenants/LOJAJUNTOS/data/clientes.csv",
    delimiter=";",
    truncate=True  # Limpa tabela antes de carregar
)
```

```python
# jobs.py - Carga de Excel
Job(
    name="Carga Financeiro Excel",
    map_id="map_financeiro",
    type="file",
    db_name="DB_STG_NAME",
    table="tbSTG_Financeiro",
    file="tenants/LOJAJUNTOS/data/financeiro.xlsx",
    sheet="Dados2024",
    header=0
)
```

### 2.4 Notas

- O arquivo deve existir no momento da execução
- Suporta caminhos relativos (a partir da raiz do projeto) ou absolutos
- CSV usa `pd.read_csv()`, Excel usa `pd.read_excel()`

---

## 3. API Adapter (APISourceAdapter)

### 3.1 Quando Usar

Use o adapter de API quando os dados estiverem em:
- APIs REST (Bling, Tiny, Mercado Livre, etc)
- Qualquer endpoint HTTP que retorne JSON

### 3.2 Parâmetros

| Parâmetro | Tipo | Obrigatório | Descrição |
|-----------|-----|-------------|-----------|
| `endpoint` | str | Sim | Rota da API (ex: `pedidos/vendas`) |
| `base_url_env_var` | str | Não | Variável .env com URL base (padrão: API_BASE_URL) |
| `auth` | dict | Não | Configuração de autenticação (OAuth2, API Key, Basic Auth) — ver seção 3.5 |
| `paging` | dict | Não | Configuração de paginação |
| `params` | dict | Não | Parâmetros fixos da requisição |
| `param_matrix` | dict | Não | Múltiplas requisições cruzando os parâmetros (ex: por situação) |
| `enrich_by_id` | bool | Não | Buscar detalhes por ID (padrão: False) |
| `data_path` | str | Não | Chave do JSON com dados (padrão: `data`) |
| `requests_per_minute` | int | Não | Rate limit (padrão: 60) |
| `delay_between_pages_ms` | int | Não | Atraso entre páginas (ms) |

### 3.3 Conceitos Importantes

#### 3.3.1 Paging (Paginação)
```python
# Exemplo de paginação por página
paging = {
    "mode": "page",
    "page_param": "pagina",
    "size_param": "limite",
    "size": 100
}
```

#### 3.3.2 Param Matrix (Múltiplas Requisições)
```python
# Busca por múltiplas situações em sequência
param_matrix = {
    "situacao": [1, 2, 3, 4, 5]
}
# Resultado: 5 chamadas API (uma para cada situacao)
```

#### 3.3.3 Enrich by ID (Enriquecimento)
```python
# Primeiro lista, depois busca detalhes de cada ID
Job(
    name="Carga Pedidos",
    enrich_by_id=True,  # Lista → Detalhes
    enrichment_strategy='sequential',  # ou 'concurrent'
    enrichment_requests_per_minute=150
)
```

### 3.4 Exemplo Completo em Jobs

```python
# jobs.py - Carga de API com paginação e OAuth2
Job(
    name="Carga STG Bling Pedidos",
    map_id="map_bling_pedidos",
    type="api",
    db_name="DB_STG_NAME",
    table="tbSTG_Pedidos",
    endpoint="pedidos/vendas",
    auth={
        "kind": "oauth2_generic",
        "client_id_env": "OAUTH_CLIENT_ID",
        "client_secret_env": "OAUTH_CLIENT_SECRET",
        "token_url_env": "OAUTH_TOKEN_URL",
        "redirect_uri_env": "OAUTH_REDIRECT_URI"
    },
    paging={
        "mode": "page",
        "page_param": "pagina",
        "size_param": "limite",
        "size": 100
    },
    params={
        "situacao": 6
    },
    data_path="data",
    requests_per_minute=180,
    truncate=True
)
```

### 3.5 Autenticação no API Adapter

O adapter suporta **3 tipos de autenticação** através do dict `auth`:

#### OAuth2 Generic
```python
auth={
    "kind": "oauth2_generic",
    "client_id_env": "OAUTH_CLIENT_ID",
    "client_secret_env": "OAUTH_CLIENT_SECRET",
    "token_url_env": "OAUTH_TOKEN_URL",
    "redirect_uri_env": "OAUTH_REDIRECT_URI"
}
```

#### API Key (via header)
```python
auth={
    "kind": "api_key",
    "key_env": "MINHA_API_KEY",
    "header_name": "X-API-Key",    # Opcional
    "send_as": "header"            # Padrão
}
```

#### API Key (via query string)
```python
auth={
    "kind": "api_key",
    "key_env": "MINHA_API_KEY",
    "send_as": "query",
    "header_name": "api_key"       # Nome do parâmetro na query
}
```

#### Basic Auth
```python
auth={
    "kind": "basic_auth",
    "username_env": "API_USERNAME",
    "password_env": "API_PASSWORD"
}
```

#### Sem autenticação
```python
auth=None  # ou omitir o parâmetro
```

> **Nota:** A factory cria o client correto baseado no campo `kind`. Para mais detalhes, veja `Doc_Auth.md`.

---

## 4. Database Adapter (DatabaseSourceAdapter)

### 4.1 Quando Usar

Use o adapter de banco de dados quando precisar:
- Extrair dados de outro banco via SQL
- Migrar dados entre bancos diferentes

### 4.2 Parâmetros

| Parâmetro | Tipo | Obrigatório | Descrição |
|-----------|-----|-------------|-----------|
| `source_url` | str | Sim | URL de conexão SQLAlchemy |
| `query` | str | Sim | Query SQL (pode usar placeholders) |
| `params` | dict | Não | Parâmetros para a query |

### 4.3 Exemplo em Jobs

```python
# jobs.py - Carga via SQL
Job(
    name="Migração Vendas",
    map_id="map_migracao_vendas",
    type="db",
    db_name="DB_STG_NAME",
    table="tbSTG_Vendas",
    source_url="SOURCE_URL",
    query="""
        SELECT id, cliente, valor, data 
        FROM vendas 
        WHERE data > :data_inicio
    """,
    params={
        "data_inicio": "2024-01-01"
    }
)
```

### 4.4 Notas

- Suporta qualquer dialeto SQLAlchemy (MySQL, PostgreSQL, SQL Server)
- Parâmetros são passados de forma segura (evita SQL injection)
- Útil para migrações ou integrações com bancos legados

---

## 5. Google Sheets Adapter

### 5.1 Quando Usar

Use o adapter de Sheets quando os dados estiverem em:
- Planilhas do Google Sheets (acesso direto via API)

### 5.2 Parâmetros

| Parâmetro | Tipo | Obrigatório | Descrição |
|-----------|-----|-------------|-----------|
| `credentials_path` | str | Sim | Caminho do arquivo JSON de credenciais |
| `spreadsheet_id` | str | Sim | ID da planilha (da URL) |
| `sheet_range` | str | Sim | Range (ex: "Sheet1!A:Z") |

### 5.3 Autenticação

O adapter usa **Service Account** do Google:
1. Compartilhar a planilha com o email da service account da Datamat
    - `datamat@datamat-60194.iam.gserviceaccount.com`

### 5.4 Exemplo em Jobs

```python
# jobs.py - Carga de Google Sheets
Job(
    name="Planilha Financeiro",
    map_id="map_file_financeiro",
    type="google_sheets",
    db_name="DB_STG_NAME",
    table="tbSTG_Financeiro",
    spreadsheet_id="1abc123DEF456ghi789...",
    sheet_range="Dados!A:Z",
    auth={
        "credentials_path": ".secrets/google_credentials.json"
    }
)
```

### 5.5 Nota Importante

- O adapter baixa o arquivo se usar o parâmetro `destination_path` 
- Acessa a API diretamente
- Mais rápido para dados que mudam com frequência

---

## 6. Google Drive Adapter

### 6.1 Quando Usar

Use o adapter de Drive quando:
- Baixar arquivos diretamente do Google Drive


### 6.2 Parâmetros

| Parâmetro | Tipo | Obrigatório | Descrição |
|-----------|-----|-------------|-----------|
| `credentials_path` | str | Sim | Caminho do arquivo JSON de credenciais |
| `file_id` | str | Sim | ID do arquivo (da URL do Drive) |
| `destination_path` | str | Sim | Caminho local para salvar |
| `delimiter` | str | Não | Delimitador do arquivo (padrão: `;`) |
| `sheet` | str | Não | Aba do Excel (opcional) |

### 6.3 Exemplo em Jobs

```python
# jobs.py - Baixar arquivo do Drive
Job(
    name="Arquivo Drive",
    map_id="map_file_drive",
    type="google_drive",
    db_name="DB_STG_NAME",
    table="tbSTG_Arquivo",
    file_id="1abc123DEF456ghi789...",
    destination_path="data/arquivo_baixado.csv",
    auth={
        "credentials_path": ".secrets/drive-creds.json"
    }
)
```

### 6.4 Funcionamento

1. Baixa o arquivo do Drive para a pasta `data/`
2. Usa o `FileSourceAdapter` para carregar
3. Suporta CSV, TXT ou Excel

---

## 7. Tabela de Referência Rápida

| Type no Job | Adapter | Fonte |
|-------------|---------|-------|
| `file` | FileSourceAdapter | Arquivos locais (CSV, Excel) |
| `api` | APISourceAdapter | APIs REST (Bling, Tiny, etc) |
| `db` | DatabaseSourceAdapter | Banco SQL |
| `google_sheets` | GoogleSheetsAdapter | Google Sheets (API) |
| `google_drive` | GoogleDriveAdapter | Arquivos no Google Drive |

---

## 8. Resolução de Problemas

### Arquivo não encontrado
```
FileNotFoundError: [Errno 2] No such file or directory
```
- Verifique o caminho do arquivo
- Use caminhos absolutos para testar

### Erro de autenticação API
```
AuthenticationError: 401 - Unauthorized
```
- Verifique se o tipo de auth no dict `auth` está correto (`kind`)
- Para OAuth2: execute `python -m core.tests.run_tests <client> --test complete`
- Para API Key: verifique se a variável de ambiente está definida no `.env`
- Para Basic Auth: verifique username e password no `.env`

### Rate limit excedido
```
429 - Too Many Requests
```
- Reduza `requests_per_minute`
- Aumente `delay_between_pages_ms`

### Dados duplicados no carregamento
```
IntegrityError: Duplicate entry 'x' for key 'PRIMARY'
```
- Use `merge_mode='iodku'` em tabelas com Unique Key
- Ou use `merge_mode='legacy'` (mais seguro)

---

## 9. Glossário

| Termo | Significado |
|-------|------------|
| **Enrich by ID** | Padrão de buscar detalhes de cada registro após listar |
| **Rate Limiter** | Controle de quantidade de requisições por minuto |
| **Param Matrix** | Lista de parâmetros para múltiplas requisições |
| **Service Account** | Autenticação de máquina (sem usuário) |
| **Paging** | Paginação de resultados |
| **Auth Factory** | Módulo que cria o client de auth correto baseado no `kind` |
| **check_health()** | Pré-validação de token/chave antes do batch |

---

Nota do desenvolvedor: Este documento deve ser atualizado sempre que um novo adapter for adicionado ao código.