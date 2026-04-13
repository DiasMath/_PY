# 🧪 DataMat - Suíte de Testes e Validação de Ambiente

Este diretório contém a bateria de testes automatizados para o ecossistema DataMat.
O objetivo desta suíte é garantir a integridade das conexões (OAuth2), validar credenciais e simular extrações de dados reais antes de executar pipelines em produção.

---

## 🚀 Como Executar

A execução é centralizada pelo orquestrador `run_tests.py`.

> **⚠️ Importante:** Todos os comandos devem ser executados a partir da **raiz do projeto** (pasta acima de `core`) para garantir que os imports do Python funcionem corretamente.

### Sintaxe Básica

```bash
  python -m core.tests.run_tests <CLIENT_ID> --test <MODO>
```

Exemplos de Uso
1. Bateria Completa (Recomendado)
Executa todos os testes sequencialmente: verifica token, testa fluxo OAuth2 completo e simula extração.

```bash 
  python -m core.tests.run_tests HASHTAG --test all
```

2. Verificar Status do Token
Verifica se o arquivo de token existe e calcula o tempo restante de vida (TTL) sem fazer chamadas de rede. Útil para checagens rápidas.

`python -m core.tests.run_tests HASHTAG --test status`

3. Teste de Autenticação (OAuth2)
Valida as variáveis de ambiente e força um ciclo completo de autenticação (pode abrir o navegador para login). Use isso para gerar um novo token do zero.

`python -m core.tests.run_tests HASHTAG --test complete`

4. Simulação de Extração (Adapter)
Carrega as configurações reais do cliente (jobs.py), instancia o APISourceAdapter com a configuração real e tenta baixar 5 registros da API. Valida se o parâmetro id_key e a conexão com a API estão funcionais.

  `python -m core.tests.run_tests HASHTAG --test simulate`

### 📋 Detalhamento dos Testes

Abaixo está a descrição técnica do que cada módulo de teste realiza:

Modo (--test)   Script Responsável              O que é testado?
`status`          `check_token_status.py`           Validação Passiva: • Localiza o arquivo de tokens em `.secrets/.`• Lê o JSON e verifica se `access_token` e `refresh_token` existem.• Calcula o tempo de expiração (expires_at) e alerta se estiver vencido.

`complete`        `test_bling_oauth2.py`            Validação de Autenticação:• Verifica se `OAUTH_CLIENT_ID`, `SECRET` e `REDIRECT_URI` estão no `.env`.• Inicia o fluxo OAuth2: Abre navegador → Captura Code → Troca por Token.• Testa o Refresh Token para garantir que a renovação automática funciona.

`simulate`        `simulate_daily_execution.py`     Validação de Integração:• Carrega dinamicamente os Jobs do cliente `(tenants.<ID>.pipelines.jobs)`.• Seleciona o primeiro Job do tipo 'api'.• Instancia o APISourceAdapter com a configuração real.• Executa `extract_raw()` com limite de 5 linhas.• Valida se o parâmetro id_key e a conexão com a API estão funcionais.

`alerts`	        `test_alerts.py`	                Validação de Notificações: Envia mensagens reais de teste (Sucesso e Falha Simulada) para o Telegram/Email configurados no .env, validando credenciais e formatação.

`atomic_rollback`  `test_atomic_rollback.py`       Teste de Rollback Atômico: Valida comportamento transacional (rollback automatico, truncate+rollback, continuidade e interrupção do pipeline).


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

🔴 Erro: ModuleNotFoundError: No module named 'core'

- Causa: Você tentou rodar o script de dentro da pasta `core/tests` ou usou `python run_tests.py` direto.Solução: Volte para a raiz do projeto e execute como módulo:`python -m core.tests.run_tests` ...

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
2. **Truncate + Rollback**: O comando DELETE (truncate) é executado dentro da transação e revertido junto com o erro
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
| Job3b | truncate + dados duplicados | iodku | FAILED → **Rollback → 10 linhas** (dados restaurados!) |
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
