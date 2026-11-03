# DataMat - Suite de Testes e Validacao de Ambiente

Este diretorio contem a bateria de testes automatizados para o ecossistema DataMat.
O objetivo desta suite e garantir a integridade das conexoes (OAuth2), validar credenciais, testar a logica core e simular extracoes de dados reais antes de executar pipelines em producao.

---

## Estrutura dos Testes

### Testes Unitarios (Mocks - nao requerem dados reais)

| Arquivo | Testes | Descricao |
|---------|--------|-----------|
| `test_adapters.py` | 79 | Testes unitarios completos de todos os adapters (File, DB, API, Google) |
| `test_auth.py` | 52 | Auth clients: ApiKey, BasicAuth, OAuth2, factory, validate_auth_config |
| `test_preprocess.py` | 17 | Pre-processamento de jobs: full_load, incremental, restore defaults |
| `test_execute_job.py` | 12 | Execucao de jobs: sucesso, retry, auth error, modos (export/preview) |
| `test_env.py` | 15 | Sandbox de ambiente, logger por-tenant, cleanup de logs antigos |
| `test_parallel.py` | 18 | Execucao paralela: classify_jobs, ProcessPool, WORKERS_PER_CLIENT |
| `test_strategies.py` | 23 | DB strategies: IODKU, Legacy merge, SQL builders, dispatch, execute_procedure |
| `test_datamat_unit.py` | 18 | DataMat: init, run_etl_job, run_dw_procedure, log_etl_error, log_summary |
| `test_datamat_private.py` | 44 | Pipeline ETL privado: extract, normalize, map, dedup, validate, load, coerce |
| `test_get_job_adapter.py` | 9 | Factory de criacao de adapters por tipo (file, api, db, google) |
| `test_alerts_unit.py` | 20 | Alerts: Telegram (split, send), Email (SMTP), Observer (notify_*) |
| `test_env_remaining.py` | 5 | load_global_env, load_tenant_env |
| `test_exceptions.py` | 13 | Excecoes customizadas: heranca, atributos, hierarchy |
| `test_powerbi_unit.py` | 20 | Power BI: dax_injector (templates, idempotencia, backup) e dax_extractor |
| `test_nightly.py` | 29 | Master nightly: format_duration, _process_tenant, execution_logger, recheck_gateways |
| `test_execution_logger.py` | 35 | Execution logger: start_execution, finish_execution, gateway status, Power BI API |
| `test_utils_core.py` | 14 | Funcoes utilitarias: normalize_date_format, get_db_engine |
| `test_validate.py` | 32 | Pre-validacao de tenants: env_files, env_vars, jobs_parse, auth, db, api, _has_api_jobs |
| `conftest.py` | - | Fixtures compartilhadas (mock_job, mock_mapping, mock_datamat, mock_log) |

### Testes de Integracao (Requerem .env do tenant)

| Arquivo | Testes | Descricao |
|---------|--------|-----------|
| `test_integration.py` | 7 | Testes reais contra API/Banco: paginacao, parent-child, rate limiting |
| `test_bling_oauth2.py` | 2 | Validacao completa do fluxo OAuth2 |
| `check_token_status.py` | - | Verificacao de token (TTL) |
| `simulate_daily_execution.py` | - | Simulacao de extracao via API |

### Testes de Carga e Transacao

| Arquivo | Testes | Descricao |
|---------|--------|-----------|
| `test_delete.py` | 4 | DELETE + INSERT: delete_insert, delete_period, rollback |
| `test_atomic_rollback.py` | - | Rollback transacional: continue_on_atomic true/false |
| `test_alerts.py` | 1 | Notificacoes Telegram/Email |

### Utilitarios

| Arquivo | Descricao |
|---------|-----------|
| `run_tests.py` | Orquestrador central da suite de testes |
| `test_utils.py` | Utilitarios de teste |

**Total: 461 testes unitarios**

---

## Como Executar

A execucao e centralizada pelo orquestrador `run_tests.py`.

> **Importante:** Todos os comandos devem ser executados a partir da **raiz do projeto** (pasta acima de `core`) para garantir que os imports do Python funcionem corretamente.

### Sintaxe Basica

```bash
python -m core.tests.run_tests <CLIENT_ID> --test <MODO>
```

### Modos de Teste Disponiveis

| Modo | Descricao | Requer .env? |
|------|-----------|-------------|
| `all` | Executa todos os testes sequencialmente | Parcial |
| `status` | Verifica status do token (TTL) | Sim |
| `complete` | Validacao completa do OAuth2 | Sim |
| `simulate` | Simula extracao de dados (5 registros) | Sim |
| `adapters` | Testes unitarios dos adapters (79 testes) | Nao |
| `auth` | Auth clients: ApiKey, BasicAuth, OAuth2, factory (52 testes) | Nao |
| `preprocess` | Pre-processamento de jobs (17 testes) | Nao |
| `execute_job` | Execucao de jobs (12 testes) | Nao |
| `env_unit` | Ambiente e logs (15 testes) | Nao |
| `parallel` | Execucao paralela (18 testes) | Nao |
| `strategies` | DB strategies IODKU/Legacy/Procedure (23 testes) | Nao |
| `datamat_unit` | DataMat: init, run_etl_job, procedures (18 testes) | Nao |
| `datamat_private` | Pipeline ETL privado (44 testes) | Nao |
| `get_job_adapter` | Factory de adapters (9 testes) | Nao |
| `alerts_unit` | Alerts: Telegram/Email/Observer (20 testes) | Nao |
| `env_remaining` | load_global_env/load_tenant_env (5 testes) | Nao |
| `exceptions` | Excecoes customizadas (13 testes) | Nao |
| `powerbi_unit` | Power BI: Injector/Extractor (20 testes) | Nao |
| `nightly` | Master nightly: format_duration, _process_tenant (7 testes) | Nao |
| `utils_core` | Funcoes utilitarias: normalize_date_format, get_db_engine (14 testes) | Nao |
| `validate` | Pre-validacao de tenants: 7 checks (32 testes) | Nao |
| `integration` | Testes de integracao com dados reais | Sim |
| `alerts` | Teste de notificacoes | Sim |
| `atomic_rollback` | Teste de rollback transacional | Sim |
| `delete` | Teste de DELETE + INSERT | Sim |

### Execucao via pytest (direto)

```bash
# Todos os unitarios
.venv\Scripts\python.exe -m pytest core/tests/ -v

# Modulo especifico
.venv\Scripts\python.exe -m pytest core/tests/test_strategies.py -v

# Teste especifico
.venv\Scripts\python.exe -m pytest core/tests/test_parallel.py::TestClassifyJobs -v
```

---

## Testes Unitarios Detalhados

### Pre-processamento de Jobs (`test_preprocess.py` - 17 testes)

Testa as funcoes `_preprocess_job_config()` e `_restore_job_defaults()` responsaveis por preparar os jobs antes da execucao.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestPreprocessNoConfig** | 2 | Sem config full_load → retorna False, nao muta job |
| **TestPreprocessFullLoad** | 7 | weekday match/mismatch, delete_insert true/false, disable incremental, param_sequence, date_filter injection |
| **TestPreprocessIncremental** | 5 | Calculo de datas, filtro, delete_period, desabilitado, sem param_start |
| **TestRestoreJobDefaults** | 3 | Restaura todos os campos, idempotencia, pula incremental se None |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test preprocess
```

### Execucao de Jobs (`test_execute_job.py` - 12 testes)

Testa a funcao `_execute_single_job()` responsavel por executar um job individual com retry, auth e tratamento de erros.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestExecuteJobSuccess** | 2 | Sucesso no primeiro attempt, contagem de linhas |
| **TestExecuteJobRetry** | 3 | Retry em erro atomic, exaustao de retries (continue true/false) |
| **TestExecuteJobAuthError** | 1 | Erro 401/403 → sempre raise (sem retry) |
| **TestExecuteJobGenericError** | 1 | Erro generico → sem retry |
| **TestExecuteJobModes** | 2 | Modo export, modo preview |
| **TestExecuteJobAdapterFailure** | 1 | Falha na criacao do adapter |
| **TestExecuteJobFinally** | 2 | Restore defaults no finally, valores originais preservados |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test execute_job
```

### Ambiente e Logs (`test_env.py` - 15 testes)

Testa `load_tenant_env_sandbox()`, `setup_tenant_logger()` e `cleanup_old_logs()`.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestLoadTenantEnvSandbox** | 4 | Sucesso com restore, falha retorna False, cleanup em excecao, preserva vars existentes |
| **TestSetupTenantLogger** | 5 | Cria handler, adiciona ao root, respeita config do env, default sem env, cria diretorio |
| **TestCleanupOldLogs** | 6 | Deleta expirados, mantem recentes, pula dir inexistente, retorna count, ignora diretorios, dirs default |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test env_unit
```

### Execucao Paralela (`test_parallel.py` - 18 testes)

Testa `classify_jobs()`, `_parallel_job_worker()`, ProcessPoolExecutor e configuracao WORKERS_PER_CLIENT.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestClassifyJobs** | 6 | file parallel → parallel, db parallel → parallel, api/google → sequential, false → sequential, mixed list |
| **TestParallelJobWorker** | 3 | Worker sucesso, falha de env, cleanup chamado em excecao |
| **TestProcessPoolIntegration** | 5 | Executor criado com workers corretos, fallback invalido, coleta de futures, failed_job append, cancel pending |
| **TestWorkersPerClientConfig** | 4 | Invalido → default 2, negativo → default 2, valido usado, ausente → default 2 |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test parallel
```

### DB Strategies (`test_strategies.py` - 23 testes)

Testa `MySQLStrategy` (IODKU e Legacy merge) e dispatch de strategies.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestIODKU** | 5 | SQL IODKU correto, insert_ignore (sem compare_cols), compare_cols explicito, default para non-key, schema prefix |
| **TestIODKURowcount** | 4 | Todos inserts (rc=1), todos updates (rc=2), mix (rc=1+2), zero rowcount |
| **TestLegacy** | 7 | Dois statements, spaceship join no UPDATE, left join no INSERT, schema prefix, sem compare_cols → SELECT 0, compare_cols passed, first key no WHERE |
| **TestMergeDispatch** | 3 | Default legacy, IODKU mode routing, explicit legacy |
| **TestExecuteProcedure** | 4 | Com OUT params, sem OUT params, fallback None, erro SQL |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test strategies
```

### Auth Clients (`test_auth.py` - 52 testes)

Testa a familia de clientes de autenticacao (ApiKeyClient, BasicAuthClient, OAuth2Client) e a factory.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestApiKeyClient** | 15 | init, defaults, empty key, invalid send_as, ensure_access_token, check_health, get_auth_headers (header/query), get_auth_params, _mask_value |
| **TestBasicAuthClient** | 7 | init, empty username/password, ensure_access_token (base64), check_health, get_auth_headers, refresh |
| **TestOAuth2Client** | 11 | init, empty client_id/secret, ensure_access_token (cache/expired/missing), exchange_code, refresh, load_tokens |
| **TestAuthFactory** | 9 | create_auth_client (None/empty/none/unknown/api_key/basic_auth/oauth2), missing env vars |
| **TestValidateAuthConfig** | 10 | valid/missing fields, unknown kind, service_account, api_key, basic_auth |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test auth
```

### DataMat Unit (`test_datamat_unit.py` - 18 testes)

Testa a classe DataMat (orquestrador ETL) com mocks para engine e strategy.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestDataMatConfig** | 2 | Construcao, valores custom |
| **TestDataMatInit** | 4 | init valido, engine invalida, config invalida, dialect nao suportado |
| **TestRunEtlJob** | 3 | Sucesso, DataMatError → JobAtomicError, erro generico → JobAtomicError |
| **TestRunDwProcedure** | 4 | Sucesso, falha resilient, falha nao resilient, incremental params |
| **TestLogEtlError** | 2 | INSERT sucesso, INSERT falha (swallow) |
| **TestLogSummary** | 3 | Resultados, sentinels -1, vazio |
| **TestRunEtlJobExtractOnly** | 1 | Retorna DataFrame |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test datamat_unit
```

### DataMat Pipeline Privado (`test_datamat_private.py` - 44 testes)

Testa todos os metodos privados do pipeline ETL em `core/datamat.py`.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestExtract** | 3 | Sucesso, AuthenticationError re-raise, DataExtractionError wrapping |
| **TestNormalizeData** | 5 | Flat data, record_path, line_number_column injection, empty, record_path inexistente |
| **TestPrepareAndMap** | 4 | Mapeamento normal, coluna faltando, mapping None → ConfigurationError, line_number preservado |
| **TestDeduplicate** | 3 | Remove duplicatas, vazio, keys vazia |
| **TestValidate** | 3 | Sem regras, dados validos, dados invalidos → DataValidationError |
| **TestTransform** | 1 | Hook passthrough |
| **TestGetEffectiveKeys** | 3 | String → list, line_number adicionado, line_number None |
| **TestToMysqlDateFormat** | 6 | 5 formatos mapeados + default |
| **TestGetTempTableName** | 2 | Formato correto, unicidade |
| **TestLoad** | 3 | DataFrame vazio, schema ausente, conn fornecido |
| **TestExecuteLoad** | 4 | DELETE-INSERT, DELETE-period, line_number_parent, no keys append |
| **TestCoerceDfTypes** | 3 | TEXT remove .0, INT coerced, inspect fallback |
| **TestAppendToDb** | 2 | to_sql chamado, row count correto |
| **TestSaveDfToExcel** | 2 | Cria arquivo, falha → DataLoadError |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test datamat_private
```

### Factory de Adapters (`test_get_job_adapter.py` - 9 testes)

Testa a funcao `get_job_adapter()` responsavel por instanciar o adapter correto.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestGetJobAdapterFile** | 3 | File adapter criado, params passados, file ausente → ConfigurationError |
| **TestGetJobAdapterApi** | 2 | API adapter criado, limit passado |
| **TestGetJobAdapterDb** | 1 | DB adapter criado |
| **TestGetJobAdapterGoogle** | 2 | GoogleSheets e GoogleDrive adapters |
| **TestGetJobAdapterUnknown** | 1 | Tipo desconhecido → ConfigurationError |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test get_job_adapter
```

### Alerts Unit (`test_alerts_unit.py` - 20 testes)

Testa os modulos de notificacao Telegram, Email e Observer.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestSplitMessage** | 4 | Mensagem curta, longa com newline, longa sem newline, muito longa |
| **TestTelegramAlert** | 5 | Credenciais faltando, send single chunk, 429 retry, send com credenciais, split automatico |
| **TestSendTelegramText** | 1 | Funcao legacy funciona |
| **TestGetEnv** | 3 | Dict correto, TLS disabled, from_addr fallback |
| **TestSendEmail** | 4 | Config faltando, sucesso, erro SMTP, HTML body |
| **TestPipelineObserver** | 3 | notify_failure, notify_success, notify_system_event |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test alerts_unit
```

### Env Remaining (`test_env_remaining.py` - 5 testes)

Testa `load_global_env()` e `load_tenant_env()`.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestLoadGlobalEnv** | 2 | Arquivo existe → load_dotenv, arquivo ausente → warning |
| **TestLoadTenantEnv** | 3 | Sucesso retorna True, arquivo ausente retorna False, override=True |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test env_remaining
```

### Excecoes (`test_exceptions.py` - 13 testes)

Testa as classes de excecao customizadas.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestDataMatError** | 4 | Mensagem, original_error, default None, heranca de Exception |
| **TestExceptionHierarchy** | 6 | Todas herdam de DataMatError |
| **TestJobAtomicError** | 3 | job_name armazenado, default None, original_error preservado |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test exceptions
```

### Power BI Unit (`test_powerbi_unit.py` - 20 testes)

Testa o modulo Power BI (dax_injector e dax_extractor).

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestProcessMeasureTemplates** | 3 | Substituicao simples, lista join, passthrough |
| **TestFindTargetTable** | 3 | Tabela encontrada, nao encontrada, sem model key |
| **TestApplyIdempotentLogic** | 5 | Insert, skip, update, isHidden, list normalization |
| **TestLoadConfigs** | 4 | Full load, ignorar_template_base, missing name, missing config |
| **TestSaveModel** | 1 | Salva JSON |
| **TestCreateBackup** | 2 | Cria backup, prune old backups |
| **TestDaxExtractor** | 2 | Cria JSON, idempotencia skip |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test powerbi_unit
```

### Master Nightly (`test_nightly.py` - 29 testes)

Testa funcoes do orquestrador noturno.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestFormatDuration** | 4 | 0s, 3661s (1h1m1s), 86400s (1d), fracionario |
| **TestProcessTenant** | 3 | Sucesso, pipeline falha (rows=-1), excecao capturada |
| **TestFormatGatewayStatus** | 7 | OK, FAILED, NOT_CHECKED, PENDING, NOT_CONFIGURED, API_ERROR, NO_REFRESH_HISTORY |
| **TestProcessTenantExecutionLogger** | 5 | execution_logger_called, gateway_pending, partial_status, config_json_reading, init_failure |
| **TestFindExecutionId** | 3 | returns_id, returns_none_when_not_found, returns_latest_for_tenant |
| **TestRecheckGateways** | 3 | updates_gateway_status, handles_exception, reads_powerbi_config |
| **TestWaitUntil2230** | 2 | sleeps_until_2230, no_sleep_after_2230 |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test nightly
```

### Execution Logger (`test_execution_logger.py` - 35 testes)

Testa o modulo de monitoramento de execucoes ETL.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestExecutionLoggerInit** | 3 | engine_required, valid_engine, env_overrides |
| **TestGetFullTableName** | 3 | with_db_name, without_db_name, custom_table |
| **TestStartExecution** | 3 | returns_id, sql_called_with_correct_tenant, id_tempo_inicio_and_registro |
| **TestFinishExecution** | 5 | update_with_metrics, update_without_metrics, duration_calculation, missing_execution_id, id_tempo_fim |
| **TestUpdateGatewayStatus** | 1 | update_called |
| **TestGetLastSuccessfulExecution** | 3 | returns_datetime, returns_none, returns_none_for_error_status |
| **TestCheckGatewayStatus** | 12 | not_configured variants, ok_completed, failed_status, disabled_status, unknown_status, no_refresh_history, api_error variants, token_failure |
| **TestGetPbiToken** | 3 | success, failure_returns_none, exception_returns_none |
| **TestGatewayIntegration** | 2 | check_gateway_real, check_gateway_returns_token (reais, requerem credenciais) |

Para executar somente a integração real de autenticação/consulta Power BI:

```bash
python -m pytest core/tests/test_execution_logger.py::TestGatewayIntegration -q --tb=short
```

Esses testes exigem credenciais válidas no `.env` global e acesso ao dataset. Passar nos dois confirma que o aplicativo Microsoft recebeu um token e a API retornou um estado reconhecido para o histórico; **não garante que o último refresh terminou em `OK`**. Para testar o Bling com uma chamada real, use `python -m core.tests.run_tests LOJAJUNTOS --test complete`; esse comando não reautoriza no navegador nem garante que uma renovação tenha ocorrido se o access token já estava válido. Para reautorizar, use `python scripts/oauth2_setup.py LOJAJUNTOS`.

```bash
python -m pytest core/tests/test_execution_logger.py -q --tb=short
```

### Funcoes Utilitarias (`test_utils_core.py` - 14 testes)

Testa `normalize_date_format` e `get_db_engine`.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestNormalizeDateFormat** | 9 | None, empty, ja strftime, dd/mm/yyyy, yyyy-mm-dd, HH:MM:SS, parcial, mixed |
| **TestGetDbEngine** | 5 | URL valida, placeholder {db}, URL ausente, pool options, default_db |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test utils_core
```

### Pre-validacao de Tenants (`test_validate.py` - 32 testes)

Testa o `TenantValidator` responsavel por verificar pre-requisitos antes de executar pipelines.

| Classe | Testes | O que e testado |
|--------|--------|-----------------|
| **TestCheckResult** | 3 | Criacao, default skipped, skipped explicito |
| **TestCheckEnvFiles** | 3 | Todos existem, .env falta, jobs.py falta |
| **TestCheckEnvVars** | 3 | Todas definidas, DB_URL falta, tenant var falta |
| **TestCheckJobsParse** | 3 | Jobs validos, JOBS ausente, erro de sintaxe |
| **TestCheckAuthStructure** | 2 | Sem auth (passa), OAuth2 valido |
| **TestCheckAuthHealth** | 3 | Sem auth (passa), token valido, token expirado |
| **TestCheckDbConnectivity** | 2 | DB_URL ausente (skip), conexao OK (SQLite) |
| **TestCheckApiReachability** | 4 | API_BASE_URL ausente (skip), HTTP 200, timeout, connection error |
| **TestRunAll** | 3 | Todos passam, env_files falha (skip all), env_vars falha (skip db/api) |
| **TestPrintReport** | 2 | Todos passam (True), com falha (False) |
| **TestHasApiJobs** | 4 | type="api" double quotes, type='api' single quotes, sem API, arquivo ausente |

**Uso do TenantValidator:**
```python
from core.validate import TenantValidator

validator = TenantValidator("LOJAJUNTOS")
results = validator.run_all()
ok = validator.print_report(results)
# True = todos passaram, False = ao menos 1 falhou
```

**7 checks executados:**
1. `env_files` — .env, jobs.py, mappings.py existem
2. `env_vars` — DB_URL, DB_STG_NAME, DB_DW_NAME, API_BASE_URL definidas
3. `jobs_parse` — jobs.py importa sem erro, JOBS e lista
4. `auth_structure` — Auth configs sao estruturalmente validos
5. `auth_health` — Token de autenticacao valido (nao expirado)
6. `db_connectivity` — Conexao com banco funciona (SELECT 1)
7. `api_reachability` — API responde (GET com timeout 10s)

**Integracao com nightly:** O `master_nightly.py` chama `TenantValidator` antes de cada tenant. Se falhar, o tenant e pulado e o motivo e logado.

```bash
python -m core.tests.run_tests <CLIENT_ID> --test validate
```

---

## Testes de Integracao (`test_integration.py` - 7 testes)

Testes **reais** contra a API do cliente e banco de dados, usando configuracoes do `.env` do tenant.

| Teste | Descricao | Variaveis do .env |
|-------|-----------|-------------------|
| **API Pagination** | Paginacao real da API | `TEST_API_ENDPOINT`, `TEST_API_PAGE_SIZE`, `TEST_PAGINATION_MODE`, `TEST_API_DATA_PATH` |
| **API Row Limit** | Limite de linhas (row_limit) | `TEST_API_ROW_LIMIT` |
| **API Param Matrix** | Multiplas combinacoes de parametros | `TEST_API_ENDPOINT` |
| **API Retry Behavior** | Retry em falhas (mock 500→200) | (mock interno) |
| **Database Query** | Execucao de SQL real | `TEST_DB_URL`, `TEST_DB_QUERY` |
| **Parent-Child Sync** | Sincronizacao hierarquica | `TEST_PARENT_ENDPOINT`, `TEST_CHILD_ENDPOINT`, `TEST_CHILD_PARAM_NAME`, `TEST_CHILD_INJECT_AS` |
| **Rate Limiting** | Controle de taxa de requisicoes | `TEST_API_DELAY_BETWEEN_MS` |

### Variaveis de Ambiente (no .env do tenant)

```bash
# Configuracoes de API
TEST_API_ENDPOINT=produtos
TEST_API_PAGE_SIZE=50
TEST_API_ROW_LIMIT=10
TEST_API_DATA_PATH=data
TEST_PAGINATION_MODE=page
TEST_PAGINATION_PAGE_PARAM=page
TEST_PAGINATION_SIZE_PARAM=limit

# Parent-Child Sync
TEST_PARENT_ENDPOINT=produtos
TEST_CHILD_ENDPOINT=estoques/saldos
TEST_PARENT_CHUNK_SIZE=50
TEST_CHILD_PARAM_NAME=idsProdutos[]
TEST_CHILD_INJECT_AS=param

# Database
TEST_DB_URL=sqlite:///:memory:
TEST_DB_QUERY=SELECT 1 as test

# Rate Limiting
TEST_API_DELAY_BETWEEN_MS=500
```

```bash
python -m core.tests.run_tests LOJAJUNTOS --test integration
```

---

## Testes de Adapters (`test_adapters.py` - 79 testes)

Testes **unitarios** que usam mocks para testar cada adapter isoladamente. **Nao requer dados reais** nem conexao externa.

| Adapter | Testes | O que e testado |
|---------|--------|-----------------|
| **adapter_utils** | 15 | Credenciais Google, criacao de servicos, download, conversao para DataFrame |
| **GoogleDriveAdapter** | 4 | Autenticacao, download de arquivos |
| **GoogleSheetsAdapter** | 13 | Modo direto (API), modo download (export), extracao de nomes de abas |
| **FileSourceAdapter** | 10 | Leitura CSV, TXT, Excel com diferentes delimitadores e opcoes |
| **DatabaseSourceAdapter** | 6 | Execucao de queries com parametros |
| **APISourceAdapter** | 24 | OAuth2, retry, paginacao, param_matrix, parent-child, enrich, rate limiting |
| **get_job_adapter** | 7 | Fabrica de criacao de adapters por tipo |

```bash
python -m core.tests.run_tests <CLIENT_ID> --test adapters
```

---

## Testes de Carga

### DELETE + INSERT (`test_delete.py` - 4 testes)

Valida a logica de carga incremental do DataMat seguindo best practices Kimball.

| Teste | Simula | Resultado Esperado |
|-------|--------|-------------------|
| **T1** | Dimensao (delete_insert) | DELETE remove [1,2,3], INSERT adiciona [10,11] → 2 linhas |
| **T2** | Dimensao + Rollback | Erro → ROLLBACK → 3 linhas preservadas |
| **T3** | Fato (Janela Deslizante) | DELETE remove id=2(50d), preserva id=1(200d) → 3 linhas |
| **T4** | Fato + Rollback | Action1 OK, Action2 falha → ROLLBACK → 4 linhas preservadas |

```bash
python -m core.tests.run_tests LOJAJUNTOS --test delete
```

### Rollback Atomico (`test_atomic_rollback.py`)

Testa comportamento transacional: rollback automatico, delete_insert+rollback, continuidade e interrupcao.

```bash
python -m core.tests.run_tests LOJAJUNTOS --test atomic_rollback
```

---

## Pre-requisitos e Configuracao

### Estrutura de Pastas Esperada

```
projeto_raiz/
├── .env                          # Configuracoes Globais (DB, etc)
├── core/
│   ├── adapters/                 # Codigo fonte dos adapters
│   └── tests/                    # Esta pasta de testes
│       ├── conftest.py           # Fixtures compartilhadas
│       ├── run_tests.py          # Orquestrador
│       ├── test_adapters.py      # 79 testes unitarios
│       ├── test_auth.py          # 52 testes
│       ├── test_preprocess.py    # 17 testes
│       ├── test_execute_job.py   # 12 testes
│       ├── test_env.py           # 15 testes
│       ├── test_parallel.py      # 18 testes
│       ├── test_strategies.py    # 23 testes
│       ├── test_datamat_unit.py  # 18 testes
│       ├── test_datamat_private.py # 44 testes
│       ├── test_get_job_adapter.py # 9 testes
│       ├── test_alerts_unit.py   # 20 testes
│       ├── test_env_remaining.py # 5 testes
│       ├── test_exceptions.py    # 13 testes
│       ├── test_powerbi_unit.py  # 20 testes
│       ├── test_nightly.py       # 7 testes
│       ├── test_utils_core.py    # 14 testes
│       ├── test_integration.py   # 7 testes de integracao
│       └── ...
└── tenants/
    └── HASHTAG/                  # ID do Cliente (exemplo)
        ├── config/
        │   └── .env              # Configuracoes Especificas (OAuth)
        └── pipelines/
            ├── jobs.py
            └── mappings.py
```

### Variaveis de Ambiente Necessarias

No arquivo `tenants/<ID>/config/.env`, as seguintes variaveis sao obrigatorias para testes de API:

```bash
OAUTH_CLIENT_ID=seu_client_id
OAUTH_CLIENT_SECRET=seu_client_secret
OAUTH_REDIRECT_URI=http://localhost:8080/callback
OAUTH_AUTH_URL=https://www.bling.com.br/Api/v3/oauth/authorize
OAUTH_TOKEN_URL=https://www.bling.com.br/Api/v3/oauth/token
OAUTH_SCOPE=bling:nfe:read bling:vendas:read ...
API_BASE_URL=https://www.bling.com.br/Api/v3
```

---

## Solucao de Problemas

**Erro: ModuleNotFoundError: No module named 'core'**
- Causa: Script rodou de dentro de `core/tests` ou usou `python run_tests.py` direto
- Solucao: Volte para a raiz do projeto e execute como modulo: `python -m core.tests.run_tests ...`

**Erro: 401 Unauthorized nos Testes de Integracao**
- Causa: Token OAuth2 expirado ou invalido
- Solucao: Execute primeiro `python -m core.tests.run_tests <CLIENTE> --test complete`

**Erro: Arquivo de token NAO ENCONTRADO**
- Causa: Teste `status` ou `simulate` rodou antes de haver login valido
- Solucao: Execute `python -m core.tests.run_tests <CLIENT_ID> --test complete`

**Erro: Teste de integracao trava / timeout**
- Causa: Endpoint muito grande ou API lenta
- Solucao: Configure `TEST_API_ROW_LIMIT` no .env

**Erro: ConnectionRefusedError ou Browser nao abre**
- Causa: Servidor local na porta 8080 nao encontrado
- Solucao: Verifique se `OAUTH_REDIRECT_URI` bate com a porta disponivel

**Erro: Falha na coercao de tipos (Logs de Warning)**
- Causa: Dados da API nao batem 100% com o esperado pelo banco
- Solucao: Se terminar com "Simulacao de extracao concluida", ignore os warnings
