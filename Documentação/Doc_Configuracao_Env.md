# DataMat - Configuração de Variáveis de Ambiente

Este documento detalha todas as variaveis de ambiente usadas pelo DataMat, explicando cada opção, seus valores válidos e uso pratico.

---

## 1. Arquitetura de Configuração

### 1.1 Hierarquia de Arquivos

A DataMat usa **dois níveis** de configuração:

```
raiz projeto/
├── .env                    # Configurações globais (comum a todos)
└── tenants/
    └── CLIENTE/
        └── config/
            └── .env        # Configurações específicas do cliente
```

**Ordem de precedência** (mais específico sobrepõe o global):
1. Variáveis do .env do cliente têm prioridade
2. Variáveis globais são usadas como padrão

### 1.2 Exemplo Visual

```
.env.global:
  DB_POOL_SIZE=5
  CONTINUE_ON_ATOMIC_FAILURE=true

.tenants/LOJAJUNTOS/config/.env:
  DB_POOL_SIZE=10           # Sobrescreve o global!
  CONTINUE_ON_ATOMIC_FAILURE=false
```

---

## 2. Variáveis Globais

### 2.1 Banco de Dados

| Variável | Tipo | Padrão | Descrição |
|---------|-----|--------|-----------|
| `DB_URL` | string | - | URL de conexão SQLAlchemy. Use `{db}` como placeholder |
| `DB_STG_NAME` | string | - | Nome do banco Staging |
| `DB_DW_NAME` | string | - | Nome do banco Data Warehouse |
| `DB_ECHO` | 0/1 | 0 | Exibir SQL no log (1 = sim) |
| `DB_POOL_SIZE` | int | 5 | Conexões simultâneas no pool |
| `DB_MAX_OVERFLOW` | int | 10 | Conexões extras temporárias |
| `DB_POOL_RECYCLE` | int | 1800 | Reciclar conexões (segundos) |
| `DB_POOL_TIMEOUT` | int | 30 | Timeout de conexão (segundos) |
| `MYSQL_COLLATION` | string | utf8mb4_unicode_ci | Collation MySQL |

#### Exemplo DB_URL

```bash
# MySQL padrão
DB_URL=mysql://user:password@localhost:3306/{db}

# Com SSL disabled
DB_URL=mysql://user:password@host/{db}?ssl_disabled=true

# SQL Server
DB_URL=mssql+pyodbc://user:password@server/{db}?driver=ODBC+Driver+17+for+SQL+Server
```

---

### 2.2 Pipeline e Execução

| Variável | Tipo | Padrão | Descrição |
|---------|-----|--------|-----------|
| `CONTINUE_ON_ATOMIC_FAILURE` | true/false | true | Continuar após erro de job? |
| `JOB_MAX_RETRIES` | int | 1 | Tentativas de retry por job |
| `JOB_RETRY_DELAY_SECONDS` | int | 5 | Espera entre retries |
| `WORKERS_PER_CLIENT` | int | 2 | Jobs paralelos por cliente |
| `ETL_LOG_TABLE` | string | tbInfra_LogCargaErros | Tabela de log de erros |

#### CONTINUE_ON_ATOMIC_FAILURE

```bash
# Padrão: continua executando jobs seguintes
CONTINUE_ON_ATOMIC_FAILURE=true

# Para o pipeline após o primeiro erro
CONTINUE_ON_ATOMIC_FAILURE=false
```

**Comportamento:**
- `true`: Job 1 (erro) → Job 2 (executa) → Job 3 (executa)
- `false`: Job 1 (erro) → Para o pipeline

---

### 2.3 Ingestão de Dados

| Variável | Tipo | Padrão | Descrição |
|---------|-----|--------|-----------|
| `INGEST_IF_EXISTS` | string | append | Como lidar com dados existentes |
| `INGEST_CHUNKSIZE` | int | 2000 | Linhas por batch de insert |
| `INGEST_METHOD` | string | multi | Método de insert (multi/single) |

#### INGEST_IF_EXISTS

```bash
# Adiciona novos dados (padrão)
INGEST_IF_EXISTS=append

# Substitui todos os dados
INGEST_IF_EXISTS=replace

# Falha se dados existirem
INGEST_IF_EXISTS=fail
```

#### INGEST_METHOD

```bash
# Multi row insert (mais rápido para MySQL)
INGEST_METHOD=multi

# Insert linha a linha (mais lento)
INGEST_METHOD=single
```

---

### 2.4 APIs Externas

| Variável | Tipo | Padrão | Descrição |
|---------|-----|--------|-----------|
| `API_TIMEOUT` | int | 30 | Timeout de requisição (segundos) |
| `API_MAX_RETRIES` | int | 3 | Tentativas em caso de erro |
| `API_BACKOFF_BASE` | int | 1 | Base do backoff exponencial |
| `API_MAX_PAGES` | int | 100 | Páginas máximas por job |

---

### 2.5 Notificações (Alertas)

#### Telegram

| Variável | Tipo | Descrição |
|---------|-----|--------|
| `TELEGRAM_BOT_TOKEN` | string | Token do Bot (/BotFather) |
| `TELEGRAM_CHAT_ID` | string | ID do Chat (do bot) |

#### Email (SMTP)

| Variável | Tipo | Descrição |
|---------|-----|--------|
| `SMTP_HOST` | string | Servidor SMTP |
| `SMTP_PORT` | int | Porta SMTP (587 = TLS) |
| `SMTP_USER` | string | Usuário SMTP |
| `SMTP_PASS` | string | Senha SMTP |
| `SMTP_FROM` | string | Email remetente |
| `SMTP_TO` | string | Email destinatário |
| `SMTP_TLS` | 0/1 | Usar TLS (padrão: 1) |

---

### 2.6 Backup

| Variável | Tipo | Padrão | Descrição |
|---------|-----|--------|-----------|
| `BACKUP_PATH_LOCAL` | string | - | Pasta temporária para dumps |
| `BACKUP_PATH_CLOUD` | string | - | Pasta sincronizada (Drive) |
| `BACKUP_RETENTION_DAYS` | int | 180 | Dias para manter backups |

---

### 2.7 Logging

| Variável | Tipo | Padrão | Descrição |
|---------|-----|--------|-----------|
| `LOG_LEVEL` | string | INFO | Nível de log (DEBUG/INFO/WARNING/ERROR) |
| `LOG_RETENTION_DAYS` | int | 30 | Dias para manter logs |

### 2.8 Expiração do segredo Power BI (Microsoft Graph)

| Variável global | Descrição |
|---------|-----------|
| `PBI_TENANT_ID` | ID do diretório Microsoft Entra |
| `PBI_CLIENT_ID` | ID do aplicativo (cliente), não o ID do segredo |
| `PBI_CLIENT_SECRET` | **Valor** do segredo em uso |
| `PBI_CLIENT_SECRET_ID` | **ID** (`keyId`) desse mesmo segredo, exibido em Certificados e segredos |

O monitor em `core/powerbi/secret_monitor.py` usa as credenciais acima para obter um token **Microsoft Graph** separado do token Power BI. Consulta `passwordCredentials` do próprio aplicativo e identifica a expiração (`endDateTime`) pelo `PBI_CLIENT_SECRET_ID`; nunca usa a data de outro segredo como substituta. O aplicativo precisa da permissão **Microsoft Graph → Application.Read.All (Application)** com consentimento de administrador. O token Power BI continua usando seu escopo original.

Na bateria noturna, há um aviso Telegram uma vez por bateria quando faltam até 30 dias (mais urgente a partir de 7 dias), ou quando o segredo já expirou. Erros de configuração/permissão aparecem no relatório final, sem interromper a carga. Ao trocar o segredo, atualize tanto o **Valor** quanto o **ID** no `.env` global. O aviso não contém o valor do segredo ou o token.

---

## 3. Variáveis por Cliente

### 3.1 Identificação

| Variável | Tipo | Descrição |
|---------|-----|--------|
| `TENANT_ID` | string | ID único do cliente |

---

### 3.2 Banco de Dados (por Cliente)

| Variável | Tipo | Descrição |
|---------|-----|--------|
| `DB_STG_NAME` | string | Banco Staging deste cliente |
| `DB_DW_NAME` | string | Banco DW deste cliente |

---

### 3.3 OAuth2 (APIs como Bling)

| Variável | Tipo | Descrição |
|---------|-----|--------|
| `CLIENT_ID` | string | ID do cliente (alias para TENANT_ID) |
| `OAUTH_CLIENT_ID` | string | Client ID do app OAuth |
| `OAUTH_CLIENT_SECRET` | string | Client Secret |
| `OAUTH_REDIRECT_URI` | string | URL de callback |
| `OAUTH_AUTH_URL` | string | URL de autorização |
| `OAUTH_TOKEN_URL` | string | URL de token |
| `OAUTH_SCOPE` | string | Escopos solicitados |
| `OAUTH_TOKEN_CACHE` | string | Arquivo de cache de token |

---

### 3.4 API_BASE_URL (Genérico)

| Variável | Tipo | Descrição |
|---------|-----|--------|
| `API_BASE_URL` | string | URL base da API |
| `API_TOKEN` | string | Token de acesso |

---

## 4. Referência Rápida

### 4.1 Variáveis Obrigatórias (por Cliente)

```
TENANT_ID
DB_STG_NAME
OAUTH_CLIENT_ID
OAUTH_CLIENT_SECRET
OAUTH_REDIRECT_URI
```

### 4.2 Variáveis Opcionais Mais Usadas

```
CONTINUE_ON_ATOMIC_FAILURE  # Controla pipeline apos erro
INGEST_IF_EXISTS       # append/replace/fail
JOB_MAX_RETRIES      # Tentativas por job
API_MAX_PAGES       # Limite de páginas
```

---

## 5. Exemplos Práticos

### 5.1 .env Global (Raiz)

```bash
# ===== BANCO DE DADOS =====
DB_URL=mysql://root:password@localhost:3306/{db}
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=10
DB_POOL_RECYCLE=1800
DB_ECHO=0
MYSQL_COLLATION=utf8mb4_unicode_ci

# ===== PIPELINE =====
CONTINUE_ON_ATOMIC_FAILURE=true
JOB_MAX_RETRIES=1
JOB_RETRY_DELAY_SECONDS=5
WORKERS_PER_CLIENT=2
ETL_LOG_TABLE=tbInfra_LogCargaErros

# ===== INGESTÃO =====
INGEST_IF_EXISTS=append
INGEST_CHUNKSIZE=2000
INGEST_METHOD=multi

# ===== API =====
API_TIMEOUT=30
API_MAX_RETRIES=3
API_MAX_PAGES=100

# ===== NOTIFICAÇÕES =====
# Telegram
TELEGRAM_BOT_TOKEN=123456:ABC-DEF
TELEGRAM_CHAT_ID=987654321

# ===== BACKUP =====
BACKUP_PATH_LOCAL=C:\temp\backups
BACKUP_RETENTION_DAYS=180

# ===== LOG =====
LOG_LEVEL=INFO
LOG_RETENTION_DAYS=30
```

### 5.2 .env Cliente (Empresa ABC)

```bash
# ===== IDENTIFICAÇÃO =====
TENANT_ID=Empresa
CLIENT_ID=Empresa

# ===== BANCO =====
DB_STG_NAME=empresa_stg
DB_DW_NAME=empresa_dw

# ===== API BLING =====
API_BASE_URL=https://www.bling.com.br/Api/v3

# Credenciais OAuth2
OAUTH_CLIENT_ID=abc123def456
OAUTH_CLIENT_SECRET=xyz789abc456
OAUTH_REDIRECT_URI=http://localhost:8080/callback

# URLs OAuth
OAUTH_AUTH_URL=https://www.bling.com.br/Api/v3/oauth/authorize
OAUTH_TOKEN_URL=https://www.bling.com.br/Api/v3/oauth/token
OAUTH_SCOPE=bling:nfe:read bling:vendas:read bling:notas:read

# Cache de token
OAUTH_TOKEN_CACHE=.secrets/bling_tokens_empresa.json

# ===== RATE LIMITS =====
# (Configurado nos Jobs, não aqui)
```
---

## 6. Resolução de Problemas

### Variável não encontrada

```
KeyError: 'DB_URL'
```

- Verifique se o .env está na pasta correta
- Execute: `python -m core.tests.run_tests <client> --test status`

### Erro de conexão banco

```
Can't connect to MySQL server
```

- Verifique DB_HOST, DB_PORT, DB_USER, DB_PASS
- Teste conexão manualmente: `mysql -u user -p -h host`

### Continuar após erro não funciona

```
# Pipeline para mesmo com CONTINUE_ON_ATOMIC_FAILURE=true
```

- Verifique se a variável está no .env correto (cliente tem prioridade)
- O teste de rollback valida isso: `python -m core.tests.test_atomic_rollback`

### Rate limit excedido

```
429 Too Many Requests
```

- Reduza `requests_per_minute` no jobs.py
- Configure no .env: `API_MAX_PAGES=50`

---

## 7. Glossário

| Termo | Significado |
|-------|------------|
| **Pool de conexões** | Grupo de conexões reutilizáveis |
| **Overflow** | Conexões temporárias extras |
| **Backoff** | Espera exponencial entre retries |
| **Pipeline** | Sequência de Jobs |
| **Retry** | Tentativa após falha |
| **Atomicidade** | Execução tudo-ou-nada |

---

Nota do desenvolvedor: Execute `python -m core.tests.test_atomic_rollback` para testar a configuração de continuídade (CONTINUE_ON_ATOMIC_FAILURE).
