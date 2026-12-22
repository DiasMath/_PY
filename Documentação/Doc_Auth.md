# 🔐 Módulo de Autenticação (Auth)

Este módulo gerencia a segurança e autenticação para todas as APIs do DataMat (Bling, Tiny, APIs internas, etc). Suporta múltiplos tipos de auth através de uma interface unificada.

---

## 1. Visão Geral

### 1.1 Arquitetura

O módulo segue o padrão **Strategy + Factory**:

```
core/auth/
├── base.py            → ABC BaseAuthClient (interface)
├── oauth2_client.py   → OAuth2 Authorization Code (Bling, etc)
├── api_key_client.py  → API Key (header ou query string)
├── basic_auth_client.py → HTTP Basic Authentication
├── factory.py         → Centraliza criação e validação
└── __init__.py        → Exporta todos os tipos
```

### 1.2 Hierarquia de Classes

```
BaseAuthClient (ABC)
├── OAuth2Client    → Tokens OAuth2 (auto-refresh)
├── ApiKeyClient    → API Key estática
└── BasicAuthClient → Basic Auth estático
```

### 1.3 Fluxo de Uso

```python
from core.auth.factory import create_auth_client

# A factory lê o dict de config do jobs.py e cria o client correto
client = create_auth_client(job.auth)

if client:
    client.check_health()   # pré-validação antes do batch
    token = client.ensure_access_token()  # token/chave válida
```

---

## 2. Tipos de Autenticação

### 2.1 OAuth2 Generic (`oauth2_generic`)

Fluxo **Authorization Code Grant** para APIs que exigem OAuth2 (Bling V3, etc).

#### Como funciona
1. **Code Exchange:** Troca código de autorização pelo primeiro par de tokens
2. **Auto Refresh:** Verifica validade a cada chamada
3. **Safety Buffer:** Renova automaticamente **5 minutos antes** de expirar
4. **Persistência:** Salva tokens em `.secrets/oauth2_tokens_{client_id}.json`

#### Configuração no jobs.py

```python
BLING_OAUTH_CONFIG = {
    "kind": "oauth2_generic",
    "client_id_env": "OAUTH_CLIENT_ID",       # Nome da var no .env
    "client_secret_env": "OAUTH_CLIENT_SECRET",
    "token_url_env": "OAUTH_TOKEN_URL",
    "redirect_uri_env": "OAUTH_REDIRECT_URI",
    "scope_env": "OAUTH_SCOPE"                # Opcional
}
```

#### Variáveis de ambiente (.env)

```
OAUTH_CLIENT_ID=seu_client_id
OAUTH_CLIENT_SECRET=seu_client_secret
OAUTH_TOKEN_URL=https://api.bling.com.br/v3/oauth/token
OAUTH_REDIRECT_URI=http://localhost:8000/callback
OAUTH_SCOPE=pedidos estoque
```

#### Métodos

| Método | Descrição |
|--------|-----------|
| `ensure_access_token()` | Retorna token válido (renova se expirado) |
| `check_health()` | Verifica validade com logs (válido/expiring/expired) |
| `refresh()` | Renova token via refresh_token |

#### Pré-validação

```python
# Antes de rodar o batch, valida se o token está ok
client = create_auth_client(BLING_OAUTH_CONFIG)
client.check_health()
# Log: ✅ Token válido (expira em 277.2 minutos)
# ou:  ⚠️ Token expira em 3.2 minutos — renovando...
# ou:  ❌ Token expirado — renovando...
```

---

### 2.2 API Key (`api_key`)

Autenticação via API Key estática. Suporta envio via **header HTTP** ou **query string**.

#### Configuração no jobs.py

```python
# Via header HTTP (padrão)
API_KEY_HEADER_CONFIG = {
    "kind": "api_key",
    "key_env": "MINHA_API_KEY",         # Nome da var no .env
    "header_name": "X-API-Key",         # Opcional (padrão: X-API-Key)
    "send_as": "header",                # Opcional (padrão: header)
    "key_prefix": "",                   # Opcional (ex: "Bearer ")
}

# Via query string
API_KEY_QUERY_CONFIG = {
    "kind": "api_key",
    "key_env": "MINHA_API_KEY",
    "send_as": "query",
    "header_name": "api_key",           # Nome do parâmetro na query
}
```

#### Variável de ambiente (.env)

```
MINHA_API_KEY=sua_chave_aqui_123456
```

#### Métodos

| Método | Descrição |
|--------|-----------|
| `ensure_access_token()` | Retorna a API Key completa (com prefixo) |
| `check_health()` | Valida se key existe e tem tamanho aceitável |
| `get_auth_headers()` | Retorna `{header_name: key}` (modo header) |
| `get_auth_params()` | Retorna `{param: key}` (modo query) |

#### Segurança nos logs

A key é mascarada automaticamente: `abcd...mnop` (mostra só 4 primeiros e últimos chars).

---

### 2.3 Basic Auth (`basic_auth`)

Autenticação HTTP Basic — gera header `Authorization: Basic base64(user:pass)`.

#### Configuração no jobs.py

```python
BASIC_AUTH_CONFIG = {
    "kind": "basic_auth",
    "username_env": "API_USERNAME",    # Nome da var no .env
    "password_env": "API_PASSWORD",    # Nome da var no .env
}
```

#### Variáveis de ambiente (.env)

```
API_USERNAME=meu_usuario
API_PASSWORD=minha_senha_segura
```

#### Métodos

| Método | Descrição |
|--------|-----------|
| `ensure_access_token()` | Retorna `base64(username:password)` |
| `check_health()` | Valida se user/pass existem (senha nunca exposta) |
| `get_auth_headers()` | Retorna `{"Authorization": "Basic xxx"}` |

#### Segurança

- A senha é armazenada como atributo **privado** (`_password`)
- Nunca aparece em logs
- Aviso se senha tiver menos de 8 caracteres

---

### 2.4 Service Account (`service_account`)

Autenticação de máquina do Google Cloud. **Não passa pela factory** — tratada diretamente pelos Google adapters.

```python
Job(
    type="google_sheets",
    auth={"credentials_path": ".secrets/google_credentials.json"}
)
```

---

## 3. Factory (Criador de Clients)

A factory é o **único lugar** que conhece a estrutura do dict de config. Para adicionar um novo tipo de auth, basta:

1. Criar um arquivo `core/auth/novo_tipo_client.py` herdando de `BaseAuthClient`
2. Adicionar uma função `_create_novo_tipo_client()` em `factory.py`
3. Adicionar um `elif kind == "novo_tipo"` no `create_auth_client()`

### Funções da Factory

```python
from core.auth.factory import create_auth_client, validate_auth_config

# Criar client
client = create_auth_client(auth_config)

# Validar config (detecta problemas antes de rodar)
errors = validate_auth_config("Nome do Job", auth_config)
if errors:
    print(f"Problemas: {errors}")
```

---

## 4. Pré-validação antes do Batch

O `main.py` valida automaticamente os tokens **antes** de iniciar a extração:

```python
# Em core/main.py — executa antes do batch
for job in jobs:
    auth_kind = _detect_auth_kind(job)
    if auth_kind in ("oauth2_generic", "api_key", "basic_auth"):
        client = create_auth_client(job.auth)
        client.check_health()
        # Se falhar, lança exceção e aborta o batch
```

**Tipos validados:**
- `oauth2_generic` — valida token e expiração
- `api_key` — valida existência e formato
- `basic_auth` — valida user e password

**Tipo excluído:**
- `service_account` — tratado pelos Google adapters diretamente

---

## 5. Erros Comuns

### ConfigurationError: Variável não definida

```
Configuração OAuth2 incompleta.
Variáveis de ambiente faltando:
  - Client ID: variável 'OAUTH_CLIENT_ID' não definida
```

**Solução:** Verifique o `.env` do tenant.

### ConfigurationError: Campo obrigatório ausente

```
Job 'Carga Pedidos': auth kind='api_key' mas campo 'key_env' não definido.
```

**Solução:** Adicione o campo `key_env` ao dict de auth no `jobs.py`.

### AuthenticationError: Token expirado

```
OAuth2Client: Token expirado e não há refresh_token disponível.
```

**Solução:** Execute `python scripts/oauth2_setup.py <CLIENT>` para re-autenticar (requer interação no navegador).

### Bling: `invalid_grant` durante a carga

`invalid_grant` significa que o Bling rejeitou o refresh token apresentado. Um access token expirado normalmente pode ser renovado automaticamente; quando o refresh token já é rejeitado, `--test complete` não substitui a autorização no navegador. Reautorize com `python scripts/oauth2_setup.py LOJAJUNTOS` e valide com `python -m core.tests.run_tests LOJAJUNTOS --test complete`.

Na carga noturna, uma rejeição confirmada do refresh token envia imediatamente ao Telegram um alerta `OAuth2: reautorização necessária` com tenant, horário e comandos de recuperação. O tenant fica pulado ou a carga é interrompida; os outros tenants continuam. O relatório das 22h30 também marca a ação pendente. O alerta é enviado no máximo uma vez por tenant em cada execução, mesmo se vários jobs usarem a credencial. Erros transitórios e 401 de uma chamada de dados não acionam esse alerta específico.

Ao receber o alerta, execute `python scripts/oauth2_setup.py <TENANT>` no ambiente autorizado, conclua a autorização interativa no provedor e valide com `python -m core.tests.run_tests <TENANT> --test complete`. Confira a próxima carga noturna e a ausência de um novo alerta. Não compartilhe tokens ou respostas brutas do endpoint de autorização no Telegram.

Não atribua todo `invalid_grant` a 30 dias sem uso: houve renovação bem-sucedida horas antes de uma rejeição na carga de 02/11/2026. Concorrência na renovação era uma hipótese, não uma causa comprovada. A renovação agora usa lock por arquivo de cache entre threads/processos, relê os tokens dentro do lock e grava o novo par atomicamente. O keepalive de 5 horas apenas confere a validade e renova quando necessário; atua enquanto o processo estiver ativo e não garante autorização permanente. Em caso de 401 na API, o adapter recupera a requisição uma vez, sem repetir o ETL completo.

O cache usado pela factory e por `scripts/oauth2_setup.py` é `.secrets/oauth2_tokens_{client_id}.json`. No estado atual do código, `OAUTH_TOKEN_CACHE` no `.env` do tenant não altera esse caminho, e `OAUTH_AUTH_CODE` não é lido pelo script. O teste `complete` verifica configuração e token, pode tentar refresh automático e realiza uma chamada real à API, mas **não** conduz o fluxo de autorização interativo.

---

## 6. Testando a Autenticação

```bash
# Re-autenticar (gerar novos tokens via navegador)
python scripts/oauth2_setup.py LOJAJUNTOS

# Verificar status do token
python -m core.tests.check_token_status LOJAJUNTOS

# Rodar todos os testes (inclui pré-validação)
python -m core.tests.run_tests LOJAJUNTOS --test all
```

---

## 7. Glossário

| Termo | Significado |
|-------|------------|
| **BaseAuthClient** | Interface ABC que todo client DEVE implementar |
| **Factory** | Classe/módulo que cria objects baseado em config |
| **check_health()** | Valida se auth está ok (pré-validação) |
| **ensure_access_token()** | Retorna token/chave válida |
| **kind** | Campo do dict que identifica o tipo de auth |
| **Safety Buffer** | Margem de 5 min antes da expiração para renovar |
| **Service Account** | Autenticação de máquina Google (sem usuário) |

---

Nota do desenvolvedor: Este documento deve ser atualizado sempre que um novo tipo de autenticação for adicionado ao código.
