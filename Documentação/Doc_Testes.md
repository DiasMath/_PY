# 🧪 DataMat - Suíte de Testes e Validação de Ambiente

Este diretório contém a bateria de testes automatizados para o ecossistema DataMat.
O objetivo desta suíte é garantir a integridade das conexões (OAuth2), validar credenciais e simular extrações de dados reais antes de executar pipelines em produção.

---

## 📁 Estrutura dos Testes

| Arquivo | Descrição |
|---------|-----------|
| `test_adapters.py` | **Testes unitários completos de todos os adapters** (70+ testes com mocks) |
| `test_integration.py` | **Testes de integração com dados reais** (7 testes) |
| `test_bling_oauth2.py` | Validação de autenticação OAuth2 |
| `check_token_status.py` | Verificação de token (TTL) |
| `simulate_daily_execution.py` | Simulação de extração via API |
| `test_alerts.py` | Teste de notificações (Telegram/Email) |
| `test_atomic_rollback.py` | Teste de rollback transacional |
| `test_delete.py` | **Teste de DELETE + INSERT** (delete_insert e delete_period) |
| `test_utils.py` | Utilitários de teste |

---

## 🚀 Como Executar

A execução é centralizada pelo orquestrador `run_tests.py`.

> **⚠️ Importante:** Todos os comandos devem ser executados a partir da **raiz do projeto** (pasta acima de `core`) para garantir que os imports do Python funcionem corretamente.

### Sintaxe Básica

```bash
python -m core.tests.run_tests <CLIENT_ID> --test <MODO>
```

### Modos de Teste Disponíveis

| Modo | Descrição |
|------|------------|
| `all` | Executa todos os testes sequencialmente |
| `status` | Verifica status do token (TTL) |
| `complete` | Valida autenticação OAuth2 completa |
| `simulate` | Simula extração de dados (5 registros) |
| `integration` | **Testes de integração com dados reais** (requer .env do cliente) |
| `adapters` | **Testes unitários dos adapters** (usa mocks, não requer dados reais) |
| `alerts` | Testa notificações Telegram/Email |
| `atomic_rollback` | Testa rollback transacional |
| `delete` | **Testa DELETE + INSERT** (delete_insert e delete_period) |

---

## 🧪 Testes de Integração (`test_integration.py`)

Estes testes executam cenários **reais** contra a API do cliente e banco de dados, usando configurações do `.env` do tenant.

### O que é testado?

| Teste | Descrição | Variáveis do .env |
|-------|-----------|-------------------|
| **API Pagination** | Paginação real da API | `TEST_API_ENDPOINT`, `TEST_API_PAGE_SIZE`, `TEST_PAGINATION_MODE`, `TEST_API_DATA_PATH` |
| **API Row Limit** | Limite de linhas (row_limit) - agora respeita o limite corretamente | `TEST_API_ROW_LIMIT` |
| **API Param Matrix** | Múltiplas combinações de parâmetros | `TEST_API_ENDPOINT` |
| **API Retry Behavior** | Comportamento de retry em falhas (mock 500→200) | (mock interno) |
| **Database Query** | Execução de SQL real | `TEST_DB_URL`, `TEST_DB_QUERY` |
| **Parent-Child Sync** | Sincronização hierárquica (ex: produtos → estoques/saldos) | `TEST_PARENT_ENDPOINT`, `TEST_CHILD_ENDPOINT`, `TEST_CHILD_PARAM_NAME`, `TEST_CHILD_INJECT_AS` |
| **Rate Limiting** | Controle de taxa de requisições | `TEST_API_DELAY_BETWEEN_MS` |

### Variáveis de Ambiente (no .env do tenant)

```bash
# Configurações de API
TEST_API_ENDPOINT=produtos
TEST_API_PAGE_SIZE=50
TEST_API_ROW_LIMIT=10
TEST_API_DATA_PATH=data
TEST_PAGINATION_MODE=page
TEST_PAGINATION_PAGE_PARAM=page
TEST_PAGINATION_SIZE_PARAM=limit

# Parent-Child Sync (ex: produtos -> estoques/saldos)
TEST_PARENT_ENDPOINT=produtos
TEST_CHILD_ENDPOINT=estoques/saldos
TEST_PARENT_CHUNK_SIZE=50
TEST_CHILD_PARAM_NAME=idsProdutos[]    # Parametro para injetar IDs no endpoint filho
TEST_CHILD_INJECT_AS=param              # 'param' ou 'url'

# Database
TEST_DB_URL=sqlite:///:memory:
TEST_DB_QUERY=SELECT 1 as test

# Rate Limiting
TEST_API_DELAY_BETWEEN_MS=500
```

### Como executar

```bash
python -m core.tests.run_tests LOJAJUNTOS --test integration
```

---

## 🧪 Testes de Adapters (`test_adapters.py`)

Testes **unitários** que usam mocks para testar cada adapter isoladamente. **Não requer dados reais** nem conexão externa.

### Cobertura de Testes

| Adapter | Testes | O que é testado |
|---------|--------|-----------------|
| **adapter_utils** | 15 | Credenciais Google, criação de serviços, download, conversão para DataFrame |
| **GoogleDriveAdapter** | 4 | Autenticação, download de arquivos |
| **GoogleSheetsAdapter** | 10 | Modo direto (API), modo download (export), extração de nomes de abas |
| **FileSourceAdapter** | 10 | Leitura CSV, TXT, Excel com diferentes delimitadores e opções |
| **DatabaseSourceAdapter** | 6 | Execução de queries com parâmetros |
| **APISourceAdapter** | 19 | OAuth2, retry, paginação, param_matrix, parent-child, enrich, rate limiting |
| **get_job_adapter** | 7 | Fábrica de criação de adapters por tipo |

### Como executar

```bash
# Executar todos os testes de adapters
python -m core.tests.run_tests <CLIENT_ID> --test adapters

# Executar apenas um módulo específico
python -m pytest core/tests/test_adapters.py::TestAPISourceAdapter -v

# Executar um teste específico
python -m pytest core/tests/test_adapters.py::TestAPISourceAdapter::test_make_request_with_retry -v
```

### 📋 Detalhamento dos Testes

| Modo (--test) | Script Responsável | O que é testado? |
|---------------|-------------------|------------------|
| `status` | `check_token_status.py` | Validação Passiva: • Localiza o arquivo de tokens em `.secrets/.`• Lê o JSON e verifica se `access_token` e `refresh_token` existem• Calcula o tempo de expiração (expires_at) e alerta se estiver vencido |
| `complete` | `test_bling_oauth2.py` | Validação de Autenticação:• Verifica se `OAUTH_CLIENT_ID`, `SECRET` e `REDIRECT_URI` estão no `.env`• Inicia o fluxo OAuth2: Abre navegador → Captura Code → Troca por Token• Testa o Refresh Token para garantir que a renovação automática funciona |
| `simulate` | `simulate_daily_execution.py` | Validação de Integração:• Carrega dinamicamente os Jobs do cliente `(tenants.<ID>.pipelines.jobs)`• Seleciona o primeiro Job do tipo 'api'• Instancia o APISourceAdapter com a configuração real• Executa `extract_raw()` com limite de 5 linhas• Valida se o parâmetro id_key e a conexão com a API estão funcionais |
| `integration` | `test_integration.py` | **Testes reais contra API/Banco**:• Paginação, row_limit (corrigido), param_matrix• Retry behavior (com mock de falha)• Queries reais no banco de dados• Parent-Child sync (produtos → estoques/saldos)• Rate limiting |
| `adapters` | `test_adapters.py` | **Testes unitários com mocks**:• Todos os adapters (70+ testes)• Não requer dados reais• Executa via pytest diretamente |
| `alerts` | `test_alerts.py` | Validação de Notificações: Envia mensagens reais de teste (Sucesso e Falha Simulada) para o Telegram/Email configurados no .env |
| `atomic_rollback` | `test_atomic_rollback.py` | Teste de Rollback Atômico: Valida comportamento transacional (rollback automático, delete_insert+rollback, continuidade e interrupção) |
| `delete` | `test_delete.py` | **Teste de DELETE + INSERT**: Valida delete_insert (full load), delete_period (janela deslizante), e rollback em ambos |


### ⚙️ Pré-requisitos e Configuração

Para que os testes funcionem, a estrutura de arquivos deve estar correta:

1. Estrutura de Pastas Esperada

projeto_raiz/
├── .env                  # Configurações Globais (DB, etc)
├── core/
│   ├── adapters/         # Código fonte dos adapters
│   └── tests/            # Esta pasta de testes
└── tenants/
    └── HASHTAG/          # ID do Cliente (exemplo)
        ├── config/
        │   └── .env      # Configurações Específicas (OAuth) [OBRIGATÓRIO]
        └── pipelines/
            └── jobs.py   # Definição dos Jobs

2. Variáveis de Ambiente Necessárias

No arquivo `tenants/<ID>/config/.env`, as seguintes variáveis são obrigatórias para testes de API (Ex: Bling/Tiny):

OAUTH_CLIENT_ID=seu_client_id
OAUTH_CLIENT_SECRET=seu_client_secret
OAUTH_REDIRECT_URI=http://localhost:8080/callback
OAUTH_AUTH_URL=[https://www.bling.com.br/Api/v3/oauth/authorize](https://www.bling.com.br/Api/v3/oauth/authorize)
OAUTH_TOKEN_URL=[https://www.bling.com.br/Api/v3/oauth/token](https://www.bling.com.br/Api/v3/oauth/token)
OAUTH_SCOPE=bling:nfe:read bling:vendas:read ... 
API_BASE_URL=[https://www.bling.com.br/Api/v3](https://www.bling.com.br/Api/v3)


### 🛠️ Solução de Problemas

🔴 Erro: 401 Unauthorized nos Testes de Integração

- Causa: Token OAuth2 expirado ou inválido
- Solução: Execute primeiro `python -m core.tests.run_tests <CLIENTE> --test complete` para gerar/renovar o token

🔴 Erro: ModuleNotFoundError: No module named 'core'

- Causa: Você tentou rodar o script de dentro da pasta `core/tests` ou usou `python run_tests.py` direto.Solução: Volte para a raiz do projeto e execute como módulo:`python -m core.tests.run_tests` ...

🔴 Erro: Teste de integração trava / timeout

- Causa: Endpoint muito grande (muitas páginas) ou API lenta
- Solução: Configure `TEST_API_ROW_LIMIT` no .env para limitar o número de registros buscados

🔴 Erro: Arquivo de token NÃO ENCONTRADO 

- Causa: O teste `status` ou `simulate` foi rodado antes de haver um login válido.Solução: Execute primeiro o teste de autenticação para gerar as credenciais: `python -m core.tests.run_tests <CLIENT_ID> --test complete`

🔴 Erro: ConnectionRefusedError ou Browser não abre

- Causa: O script tenta abrir o navegador e subir um servidor local na porta 8080 (ou a porta definida no seu Redirect URI).Solução: Verifique se a `OAUTH_REDIRECT_URI` no `.env` bate com a porta disponível na sua máquina e se ela está cadastrada no aplicativo da API (Bling/Tiny).

🔴 Erro: Falha na coerção de tipos (Logs de Warning) 

- Causa: Durante a simulação (`simulate`), o APISourceAdapter pode trazer dados que não batem 100% com o esperado pelo banco, mas isso geralmente é tratado pelo `datamat.py` na etapa de carga.Solução: Se o teste terminar com "✅ Simulação de extração concluída", ignore os warnings. O teste foca na extração, não na carga.

Nota do Desenvolvedor: Esta suíte de testes deve ser executada sempre que houver alteração nas credenciais de um cliente ou atualização no código core.


---

## Teste de Rollback Atômico

### O que é testado?

Este teste valida o comportamento transacional do DataMat:

1. **Rollback atômico**: Quando um job falha na fase de carga (insert/update), todos os dados dessa transação são revertidos automaticamente
2. **delete_insert + Rollback**: O comando DELETE (delete_insert) é executado dentro da transação e revertido junto com o erro
3. **Continuidade (CONTINUE_ON_ATOMIC_FAILURE=true)**: Jobs após o erro continuam executando normalmente
4. **Interrupção (CONTINUE_ON_ATOMIC_FAILURE=false)**: Pipeline para imediatamente após o erro

### Como executar

```bash
python -m core.tests.test_atomic_rollback
```

O teste executa **DOIS cenários automaticamente** em sequência:
1. Cenário 1: CONTINUE_ON_ATOMIC_FAILURE = true
2. Cenário 2: CONTINUE_ON_ATOMIC_FAILURE = false

### Cenário dos Jobs (5 Jobs)

O teste cria 5 jobs temporários no banco STG:

| Job | Dados | merge_mode | Resultado Esperado |
|-----|-------|-----------|-----------------|
| Job1 | 10 linhas normais (valores únicos) | iodku | SUCCESS → 10 linhas |
| Job2 | 10 linhas (valores duplicados) | iodku | FAILED → Rollback → 0 linhas |
| Job3a | Preenche tabela com dados | iodku | SUCCESS → 10 linhas |
| Job3b | delete_insert + dados duplicados | iodku | FAILED → **Rollback → 10 linhas** (dados restaurados!) |
| Job4 | 10 linhas normais | iodku | SUCCESS (só se continue=true) |

### Dados Mock

O teste cria dados temporários em memória:

- **Arquivo OK** (atomic_job1.csv, atomic_job4.csv): IDs 1-10, valores únicos (V1, V2, ..., V10)
- **Arquivo com ERRO** (atomic_job2.csv, atomic_job3.csv): IDs 2 e 3 com o **mesmo valor** "Valor_DUPLICADO", violando a constraint UNIQUE do banco

### Tabelas Temporárias

O teste cria 4 tabelas temporárias no banco STG (definido pela variável DB_STG_NAME):

```sql
CREATE TABLE tbSTG_ATOMIC_Job1 (id INT PRIMARY KEY, valor VARCHAR(100) UNIQUE);
CREATE TABLE tbSTG_ATOMIC_Job2 (id INT PRIMARY KEY, valor VARCHAR(100) UNIQUE);
CREATE TABLE tbSTG_ATOMIC_Job3 (id INT PRIMARY KEY, valor VARCHAR(100) UNIQUE);
CREATE TABLE tbSTG_ATOMIC_Job4 (id INT PRIMARY KEY, valor VARCHAR(100) UNIQUE);
```

**Importante**: Após a execução (sucesso ou erro), todas as tabelas são automaticamente excluídas (cleanup).

### Interpretação dos Resultados

#### Cenário TRUE (continue=true)

```
Job1                         → SUCCESS → 10 linhas
Job2                         → FAILED  →  0 linhas (rollback funcionou!)
Job3a_PREENCHE              → SUCCESS → 10 linhas
Job3b_TRUNCATE_ERRO         → FAILED  → 10 linhas (ROLLBACK restaurou dados do Job3a!)
Job4                         → SUCCESS → 10 linhas (executou porque continue=true)
```

**Análise**:
- Job2: Erro caused → dados revertidos → tabela vazia (0 linhas)
- Job3b: Truncate executed → erro occurred → rollback restaurou os 10 linhas do Job3a
- Job4: Executado normalmente even após erro (comportamento esperado com continue=true)

#### Cenário FALSE (continue=false)

```
Job1                         → SUCCESS → 10 linhas
Job2                         → FAILED  →  0 linhas (rollback funcionou!)
Job3a_PREENCHE              → SUCCESS → 10 linhas
Job3b_TRUNCATE_ERRO         → FAILED  → 10 linhas (ROLLBACK restaurou!)
Job4                         → NAO EXECUTOU (pipeline interrompido)
```

**Análise**:
- Job2 e Job3b: Rollback funcionando corretamente
- Job4: **Não foi executado** porque o pipeline parou após o erro (comportamento esperado com continue=false)

### Variável de Ambiente

O teste configura automaticamente dentro do seu escopo:

```python
os.environ["CONTINUE_ON_ATOMIC_FAILURE"] = "true"  # ou "false"
```

Essa variável pode ser definida também no arquivo `.env` do tenant para controlar o comportamento em produção:

```
CONTINUE_ON_ATOMIC_FAILURE=true   #Continua executando jobs após erro
CONTINUE_ON_ATOMIC_FAILURE=false #Para o pipeline após o primeiro erro
```

### Quando Usar Este Teste

- Após alterações no código de transação (datamat.py, db_strategies.py)
- Para validar que o rollback está funcionando corretamente
- Para verificar o comportamento de continuidade/interrupção do pipeline
- Em ambiente de desenvolvimento antes de executar em produção


---

## Teste de DELETE + INSERT (`test_delete.py`)

### O que é testado?

Este teste valida a lógica de carga incremental do DataMat, seguindo as **best practices Kimball**:

1. **delete_insert (Full Load)**: DELETE full + INSERT - substitui todos os dados da tabela
2. **delete_insert + Rollback**: Erro → transação reverte, dados voltam ao original
3. **delete_period (Incremental - Janela Deslizante)**: DELETE por período + INSERT - mantém dados históricos
4. **delete_period + Rollback**: Erro → transação reverte, dados do período restaurados

### Conceito: Janela Deslizante

O `delete_period` implementa o conceito de **janela deslizante** (sliding window):

- Mantém dados **históricos** (fora do período) - não touchados
- Remove dados **dentro do período** - permite re-carregar
- Insere **novos dados** - completa a carga incremental

```
Histórico (200d)  │ Período (90d)  │ Hoje
     KEEP         │    DELETE      │  INSERT
──────────────────┼────────────────┼─────────
  dados antigos   │  dados recentes│ novos dados
  (não tocados)   │  (recaregados) │ (adicionados)
```

### Tabelas de Teste

| Tabela | Uso | Colunas |
|--------|-----|---------|
| `tbSTG_DELETE_Dim` | delete_insert (T1, T2) | id INT PK, valor VARCHAR(100) NOT NULL |
| `tbSTG_DELETE_Fato` | delete_period (T3, T4) | id INT PK, DataEmissao DATE, valor VARCHAR(100) UNIQUE |

### Cenários de Teste

| Teste | Simula | Setup | Action | Resultado Esperado |
|-------|--------|-------|--------|-------------------|
| **T1** | Dimensão (delete_insert) | 3 linhas (id=1,2,3) | Carrega 2 novos (id=10,11) | DELETE remove [1,2,3], INSERT adiciona [10,11] → **2 linhas** |
| **T2** | Dimensão + Rollback | 3 linhas (id=1,2,3) | Tenta inserir NULL | Erro → ROLLBACK → **3 linhas preservadas** |
| **T3** | Fato (Janela Deslizante) | id=1(200d), id=2(50d) | Carrega id=3,4(hoje) | DELETE remove id=2(50d), preserva id=1(200d) → **3 linhas** |
| **T4** | Fato + Rollback | id=1(200d), id=2(50d), id=99 | Action1: id=3,4; Action2: erro | Action1 OK, Action2 falha → ROLLBACK → **estado da Action1 preservado** |

### Como Executar

```bash
# Executar via run_tests
python -m core.tests.run_tests LOJAJUNTOS --test delete

# Executar diretamente
python -m core.tests.test_delete
```

### Detalhamento dos Testes

#### T1: delete_insert NORMAL

```
Setup:    id=[1,2,3], valor=['A','B','C']  (3 linhas)
Action:   Carrega df com id=[10,11], valor=['X','Y']
Result:   DELETE remove [1,2,3], INSERT adiciona [10,11]
          → 2 linhas, ids=[10,11]
```

#### T2: delete_insert + ROLLBACK

```
Setup:    id=[1,2,3]  (3 linhas)
Action:   Tenta inserir valor NULL (viola NOT NULL constraint)
Result:   Erro → ROLLBACK → 3 linhas originais intactas
          → 3 linhas, ids=[1,2,3]
```

#### T3: delete_period NORMAL (Janela Deslizante)

```
Setup:    id=1 (200d atrás), id=2 (50d atrás)  (2 linhas)
          - id=1: data=200d (FORA período de 90d)
          - id=2: data=50d  (DENTRO período de 90d)
Action:   Carrega id=3,4 (hoje) com período 90d
          - DELETE: WHERE DataEmissao >= '2026-01-24'
Result:   DELETE remove id=2 (50d está no período)
          INSERT adiciona id=3,4
          → 3 linhas: id=1 (200d) + id=3,4 (novos)
```

#### T4: delete_period + ROLLBACK

```
Setup:    id=1 (200d), id=2 (50d), id=99 (200d, valor_unico)
Action 1: Carrega id=3,4 (80d) → SUCESSO
          - DELETE remove id=2 (no período)
          - INSERT adiciona id=3,4
          → 4 linhas (id=1,3,4,99)
Action 2: Tenta carregar id=5,6 com valor duplicado
          - DELETE não remove id=3,4 (data=80d está no período)
          - INSERT viola UNIQUE constraint
          → Erro → ROLLBACK
Result:   4 linhas preservadas (id=1,3,4,99)
```

### Validações em Cada Teste

| Teste | Assertions Verificadas |
|-------|------------------------|
| T1 | ✅ count == 2, ✅ ids == [10,11], ✅ não existe id=1,2,3 |
| T2 | ✅ count == 3, ✅ ids == [1,2,3], ✅ erro capturado |
| T3 | ✅ count == 3, ✅ existe id=1, ✅ não existe id=2 |
| T4 | ✅ count == 4, ✅ existe id=1,3,4,99, ✅ erro capturado |

### Quando Usar Este Teste

- Após alterações na lógica de carga (datamat.py)
- Para validar que delete_insert e delete_period funcionam corretamente
- Para verificar que rollback preserva dados em caso de erro
- Antes de executar pipelines em produção
- Ao adicionar novos mapeamentos com `date_col`
