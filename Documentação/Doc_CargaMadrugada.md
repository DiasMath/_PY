# 📖 Documentação Técnica: Orquestrador Noturno (`master_nightly.py`)

## 1. Visão Geral
O orquestrador noturno (`master_nightly.py`) é o motor principal responsável por executar o pipeline de extração e carga (ETL/ELT) para múltiplos clientes (*Tenants*) durante janelas de manutenção (madrugada). 

Ele é executado via um script Batch (`run_nightly.bat`), que por sua vez é engatilhado diariamente pelo **Agendador de Tarefas do Windows (Task Scheduler)**.

---

## 2. Arquitetura e Resiliência (Padrões de Qualidade)

Este script foi desenhado com foco estrito em isolamento e tolerância a falhas:

* **Isolamento de Variáveis (.env Dinâmico):** Para cada cliente na fila, o script localiza o `.env` específico na pasta `tenants/CLIENTE/`, carrega as variáveis (sobrescrevendo as globais) e, ao terminar, **restaura** o ambiente ao estado original. Isso impede vazamento de contexto e dados entre clientes.
* **Tolerância a Falhas Isoladas:** Se a carga de um cliente falhar (ex: erro de timeout na API), o orquestrador captura a exceção (`try/except`), gera um alerta e continua imediatamente a execução do próximo cliente da fila.
* **Sistema de Alertas Ativo:** * **Falhas Críticas:** Envia imediatamente um e-mail detalhado e uma mensagem no Telegram contendo o rastreamento do erro (*Traceback*).
  * **Resumo Final:** Ao final de todos os processamentos, envia um consolidado via Telegram/E-mail informando quantos clientes tiveram sucesso, quantas falhas ocorreram, total de linhas processadas e o tempo gasto.

---

## 3. Configurações Globais Necessárias

Para que o orquestrador saiba quem processar, o arquivo `.env` localizado na **raiz do projeto** deve conter:

```env
# Define a fila de processamento (separado por vírgula ou ponto e vírgula)
NIGHTLY_CLIENTS=HASHTAG,LOJAJUNTOS,NOVA_EMPRESA

# Define o número de threads/workers alocados para cada cliente
WORKERS_PER_CLIENT=2

# (Opcional) Tempo de retenção dos logs físicos gerados pelo arquivo .bat
LOG_RETENTION_DAYS=30
```

## 4. O Wrapper Executável (run_nightly.bat)
O Windows Task Scheduler não chama o Python diretamente. Ele executa o script run_nightly.bat, que prepara o ambiente seguro.

O que o .bat faz:

Mapeia o diretório do projeto e localiza o ambiente virtual Python (.venv).

Força a codificação UTF-8 no terminal (chcp 65001 e PYTHONUTF8=1) para evitar que logs com acentuação ou envio de Emojis quebrem a execução.

Executa uma rotina de Log Rotation via PowerShell, apagando arquivos de log mais antigos que LOG_RETENTION_DAYS (Padrão: 30 dias).

Executa o master_nightly.py, redirecionando toda a saída do console para um arquivo de texto físico (ex: nightly_2026-03-17_020000.log).

## 5. Guia Operacional: Como Agendar no Windows Task Scheduler
Para configurar a execução automatizada em um servidor Windows, siga rigorosamente os passos abaixo:

Passo 5.1: Criando a Tarefa Básica
Abra o Menu Iniciar e digite Agendador de Tarefas (Task Scheduler).

No painel à direita, clique em Criar Tarefa... (Create Task) - Não use a Tarefa Básica.

Aba Geral (General):

Nome: DATAMAT - Carga Noturna (Nightly)

Conta de Usuário: SISTEMA
Opções de Segurança: Marque "Executar estando o usuário logado ou não" (Run whether user is logged on or not). Isso é vital para servidores.

Marque a caixa "Executar com privilégios mais altos" (Run with highest privileges).

Passo 5.2: Definindo o Gatilho (Trigger)
Vá para a aba Gatilhos (Triggers) e clique em Novo....

Iniciar a tarefa: "Em um agendamento" (On a schedule).

Selecione Diário (Daily).

Defina o horário de início (Ex: 02:00:00 AM). Recomendamos horários de madrugada para evitar gargalos nos ERPs/APIs dos clientes e no banco de dados.

Certifique-se de que a opção Habilitado (Enabled) está marcada e dê OK.

Passo 5.3: Definindo a Ação (Action)
Vá para a aba Ações (Actions) e clique em Novo....

Ação: "Iniciar um programa" (Start a program).

Programa/script: C:\Windows\System32\cmd.exe
Adicione argumentos: /c "D:\DATAMAT\_PY\scripts\run_nightly.bat"
Iniciar em (Start in): D:\DATAMAT\_PY\scripts

Passo 5.4: Condições e Configurações
Aba Configurações (Settings):

Marque "Permitir que a tarefa seja executada sob demanda".

Se a tarefa falhar, reiniciar a cada 10 minutos (opcional).

Configure o limite de duração da tarefa para cobrir o ETL mais até dois refreshes Power BI (cada um pode aguardar até `PBI_REFRESH_TIMEOUT_SECONDS`, padrão 30 minutos). Um limite de 4 horas pode interromper uma carga que normalmente dura mais de 3 horas antes do relatório final.

Clique em OK. O Windows pedirá a senha do usuário Administrador para salvar a credencial que rodará a tarefa em background.

## 6. Checklist de Troubleshooting
Logs não aparecem na pasta? Verifique a aba Histórico no Task Scheduler. Geralmente o campo "Iniciar em" (Start in) foi preenchido incorretamente.

Cliente novo não rodou? Verifique se o nome do Tenant foi adicionado à lista NIGHTLY_CLIENTS no arquivo .env principal na raiz.

Erro de autenticação no banco? Valide se o cliente possui o próprio arquivo .env estruturado dentro da pasta tenants/NOME_DO_CLIENTE/.

---

## 7. Sistema de Log de Execução

O Datamat possui um sistema completo de monitoramento de execuções noturnas, implementado através de duas tabelas complementares:

### 7.1 Tabelas de Log

| Tabela | Finalidade |
|--------|------------|
| `tbInfra_LogCargaExecucao` | Registra cargas noturnas e cargas manuais completas (início, fim, status, métricas, gateway) |
| `tbInfra_LogCargaErros` | Registra erros detalhados de cada procedure (exit handler do SQL) |

### 7.2 Estrutura da Tabela `tbInfra_LogCargaExecucao`

| Coluna | Tipo | Descrição |
|--------|------|-----------|
| `IdLogExecucao` | INT (PK) | ID auto-incremento |
| `IdCliente` | VARCHAR(100) | Identificador do tenant |
| `DataInicio` | DATETIME | Data/hora de início da execução |
| `IdTempoInicio` | INT | Data de início em formato YYYYMMDD (para Power BI) |
| `DataFim` | DATETIME | Data/hora de fim da execução |
| `IdTempoFim` | INT | Data de fim em formato YYYYMMDD (para Power BI) |
| `DuracaoSegundos` | INT | Duração total em segundos |
| `StatusExecucao` | VARCHAR(20) | Status: `RUNNING`, `OK`, `ERROR`, `PARTIAL` |
| `OrigemExecucao` | VARCHAR(20) | `AUTOMATICA` (rotina noturna) ou `MANUAL` (CLI completo) |
| `StatusGateway` | VARCHAR(50) | Status do refresh: `OK`, `FAILED`, `NOT_CONFIGURED`, `API_ERROR`, `PENDING`, `NOT_CHECKED` |
| `QtdJobsExecutados` | INT | Total de jobs executados |
| `QtdJobsSucesso` | INT | Jobs com sucesso |
| `QtdJobsFalha` | INT | Jobs que falharam |
| `QtdProceduresExecutadas` | INT | Procedures SQL executadas |
| `MensagemRetorno` | TEXT | Mensagem de retorno (opcional) |
| `DataRegistro` | TIMESTAMP | Data/hora do registro no banco |
| `IdTempoRegistro` | INT | Data do registro em formato YYYYMMDD (para Power BI) |

### 7.3 Fluxo de Execução

1. **Início**: `ExecutionLogger.start_execution(tenant_id, origem)` cria o registro com status `RUNNING` e origem `AUTOMATICA` ou `MANUAL`.
2. **Pipeline**: executa os jobs de STG e as procedures do DW.
3. **Fim do ETL**: `ExecutionLogger.finish_execution()` grava `OK`, `ERROR` ou `PARTIAL`.
4. **Power BI**: somente com ETL `OK`, solicita um refresh do modelo pela API e acompanha aquela solicitação até `Completed`. Depois marca `StatusGateway = OK` e faz outro refresh para o modelo Import ler esse status.
5. **Relatório noturno**: envia o resultado ao Telegram após os refreshes ou a falha, sem aguardar até 22h30.

O comando `python -m core.main <TENANT>` também registra uma execução completa nessa tabela. O status é `OK` somente se todos os jobs e procedures terminarem sem falha; caso contrário, é `PARTIAL` ou `ERROR`. Comandos com `--jobs`, `--preview`, `--export` ou `--procs-only` não criam uma linha de carga completa nem disparam refresh do Power BI.

#### Refresh automático após uma carga manual completa (LOJAJUNTOS)

Se o ETL e as procedures terminarem com `OK`, o CLI usa a API do Power BI para atualizar o **modelo semântico**, que usa o gateway configurado. A linha começa com `StatusGateway = NOT_CHECKED`; ao iniciar o refresh fica `PENDING`. O CLI acompanha o ID da solicitação até `Completed` ou falha. Só após `Completed` muda a linha para `StatusGateway = OK`. Como `Infra Log Carga Execução` está em modo **Import**, o CLI solicita um segundo refresh para levar esse `OK` ao modelo. Assim `[Motor | IdTempo Ultima Carga]` pode usar a carga recém-confirmada.

Se faltar configuração, a API recusar a solicitação, o refresh falhar ou expirar o tempo de espera, o comando termina com erro e não confirma a carga indevidamente. O status fica `NOT_CONFIGURED`, `NOT_CHECKED`, `API_ERROR` ou `FAILED`, conforme a etapa. Se apenas o segundo refresh falhar, `StatusGateway` permanece `OK` no MySQL porque o primeiro refresh foi concluído; é preciso sincronizar o modelo depois. Os limites padrão de espera e intervalo de consulta são 1800 e 15 segundos, ajustáveis por `PBI_REFRESH_TIMEOUT_SECONDS` e `PBI_REFRESH_POLL_SECONDS`.

O workspace LOJAJUNTOS usa capacidade compartilhada. A API permite no máximo oito solicitações de refresh por dia. Antes de começar, o CLI consulta os refreshes das últimas 24 horas. A carga manual reserva duas vagas para a carga noturna; se houver mais de quatro solicitações recentes, não inicia seus dois refreshes. A carga noturna precisa de duas vagas e não inicia se houver mais de seis solicitações recentes. Essa janela conservadora não substitui o limite aplicado pelo Power BI. Consulte a [documentação da API](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/refresh-dataset-in-group).

#### Refresh automático após a carga noturna

O orquestrador chama a mesma rotina de refresh **imediatamente após** STG e DW terminarem com `OK`. Ele não aguarda mais até 22h30. Cargas `ERROR`, `PARTIAL` ou puladas na pré-validação não disparam refresh. O relatório final distingue sucesso do ETL de falha do refresh.

O agendamento antigo do modelo às 22h deve permanecer **desativado no Power BI**. Enquanto estiver ativo, a rotina noturna não dispara refresh pela API e registra o motivo no relatório Telegram. Isso evita execução duplicada e consumo inesperado da cota. O agendamento da tarefa Windows que inicia o ETL continua necessário.

#### Recuperação caso o refresh automático não termine

1. Confira no log que a carga e as procedures terminaram e encontre a linha correspondente:

   ```sql
   SELECT IdLogExecucao, DataFim, StatusExecucao, StatusGateway
   FROM LOJAJUNTOS_DW.tbInfra_LogCargaExecucao
   WHERE IdCliente = 'LOJAJUNTOS'
   ORDER BY IdLogExecucao DESC
   LIMIT 1;
   ```

2. No histórico de refresh do **modelo semântico** no Power BI, confirme que a execução terminou como `Completed` **depois** de `DataFim` dessa carga. Compare os horários no mesmo fuso: o histórico da API Power BI usa UTC, enquanto `DataFim` é gravado no horário local do servidor. Gateway disponível, sozinho, não confirma que o modelo foi atualizado.
3. Se a linha ainda estiver `NOT_CHECKED`, `API_ERROR` ou `FAILED`, substitua `<ID_DA_CARGA>` pelo ID obtido no passo 1 e marque **essa linha** como confirmada somente após um refresh `Completed` posterior à carga:

   ```sql
   UPDATE LOJAJUNTOS_DW.tbInfra_LogCargaExecucao
   SET StatusGateway = 'OK'
   WHERE IdLogExecucao = <ID_DA_CARGA>
     AND IdCliente = 'LOJAJUNTOS'
     AND OrigemExecucao IN ('MANUAL', 'AUTOMATICA')
     AND StatusExecucao = 'OK'
     AND StatusGateway IN ('NOT_CHECKED', 'API_ERROR', 'FAILED');
   ```

4. Se a linha já estiver `OK`, pule o `UPDATE`. Faça um refresh do modelo para importar o status e confira que `[Motor | IdTempo Ultima Carga]` passou a mostrar o `IdTempoFim` da carga confirmada.

Se não houve refresh `Completed` posterior à carga, investigue ou refaça o refresh antes de marcar `OK`. A disponibilidade do gateway, sozinha, não confirma que o modelo foi atualizado.

Antes de publicar esta versão em outro banco, execute `python scripts/migrate_execution_origin.py <TENANT>` para criar `OrigemExecucao`. O valor padrão `AUTOMATICA` classifica o histórico anterior; cargas manuais registradas retroativamente podem ser marcadas com `--manual-id <ID>`.

### Configuração Power BI

Cada tenant possui suas configurações de gateway no arquivo `.env`:

```bash
# tenants/LOJAJUNTOS/config/.env
PBI_WORKSPACE_ID=af4af8bb-9e76-49bc-b09e-74c7606348c9
PBI_DATASET_ID=e4af8c23-8803-439d-a354-72b628e4e04a
```

**Observação**: Credenciais de autenticação (`PBI_CLIENT_ID`, `PBI_CLIENT_SECRET`, `PBI_TENANT_ID`) ficam no `.env` global, pois são compartilhadas entre todos os tenants. Já os IDs de workspace e dataset são específicos de cada tenant.

**IDs do aplicativo Microsoft Entra:** `PBI_TENANT_ID` é o ID do **diretório** Microsoft Entra (não o nome do cliente LOJAJUNTOS); `PBI_CLIENT_ID` é o **ID do aplicativo (cliente)**, não o ID do objeto ou do segredo. Ambos aparecem na **Visão geral** do mesmo Registro de aplicativo no Entra. `PBI_CLIENT_SECRET` recebe o **Valor** exibido em **Certificados e segredos → Segredos do cliente**, não o ID do segredo. Ao recriar um aplicativo, confira o diretório e o ID do novo registro, além do valor do novo segredo. Não inclua segredos em logs ou relatórios.

**Diagnóstico de conexão:** HTTP 400 / `AADSTS700016` ao solicitar token Microsoft indica que o aplicativo informado não foi encontrado no diretório informado; confira `PBI_CLIENT_ID` e `PBI_TENANT_ID`. HTTP 401 na mesma etapa indica rejeição da autenticação, a ser diagnosticada pela resposta do Entra (por exemplo, segredo expirado/incorreto). Nesses casos, a consulta ao histórico do dataset ainda não ocorreu: `API_ERROR` não prova falha do gateway ou do refresh agendado. Após corrigir as credenciais, execute `python -m pytest core/tests/test_execution_logger.py::TestGatewayIntegration -q --tb=short`. Os dois testes aprovados confirmam obtenção de token e consulta ao histórico, mas não exigem que o último refresh tenha status `OK`.

Ao verificar o histórico, uma entrada `Completed` de outro dia agora retorna `NO_REFRESH_TODAY` em vez de `OK` (quando a API informa `startTime`). Se a carga foi pulada na pré-validação, o monitoramento Power BI continua visível no relatório, mas nenhum registro de execução anterior é atualizado como se a carga tivesse ocorrido.

**Alerta de vencimento do segredo:** após terminar os tenants e seus refreshes, o orquestrador consulta uma vez o Microsoft Graph para descobrir a data de expiração do segredo identificado por `PBI_CLIENT_SECRET_ID` no `.env` global. Se faltarem até 30 dias, envia aviso pelo Telegram; a partir de 7 dias o aviso é urgente. Se a consulta falhar (por exemplo, permissão `Application.Read.All` ausente) ou o ID não corresponder ao segredo em uso, o erro aparece no relatório final e a carga não é bloqueada. O teste de conectividade pode ser feito via `python -c "from core.env import load_global_env; from core.powerbi.secret_monitor import check_pbi_secret_expiry; load_global_env(); print(check_pbi_secret_expiry()[0])"`; o resultado `OK` indica acesso ao Graph e segredo ainda fora da janela de alerta.

**Alerta de refresh token rejeitado:** quando a pré-validação ou um job recebe `invalid_grant` confirmado do endpoint OAuth2, o processo principal envia imediatamente um alerta Telegram, antes do relatório final. A mensagem informa tenant, horário, carga pulada/interrompida e os comandos `python scripts/oauth2_setup.py <TENANT>` e `python -m core.tests.run_tests <TENANT> --test complete`. A reautorização exige interação humana no provedor. Os outros tenants continuam e o relatório final mostra `Ação pendente: reautorizar OAuth2`, mantendo `Pulados` separado de `Falhas`. Se o Telegram falhar, consulte o log noturno; a falha de envio não interrompe a carga nem o relatório final. Confirme a recuperação no teste de autenticação e na próxima carga real.

### 7.4 Métricas Coletadas

| Métrica | Descrição |
|---------|-----------|
| `qtd_jobs_executados` | Total de jobs executados |
| `qtd_jobs_sucesso` | Jobs que completaram com sucesso |
| `qtd_jobs_falha` | Jobs que falharam |
| `qtd_procedures_executadas` | Procedures SQL executadas |
| `gateway_status` | Status do Power BI Gateway (`OK`, `FAILED`, `NOT_CONFIGURED`, `API_ERROR`) |

### 7.5 Medidas DAX (Power BI)

As medidas DAX utilizam as colunas `IdTempoInicio`, `IdTempoFim` e `IdTempoRegistro` para filtragem eficiente por data. Essas colunas são preenchidas automaticamente pelo `ExecutionLogger` no formato YYYYMMDD (ex: `20260728`).

Uma medida está disponível em `powerbi/templates/medidas_log.json` para monitoramento:

- **Data Atualização Painel**: Retorna data/hora da última execução com `StatusExecucao = OK`. **Não** depende do `StatusGateway`.

**Medidas no `model.bim` de LOJAJUNTOS:** `[Data Atualização Painel]` usa a última carga `OK` independentemente de `StatusGateway`. Já `[Motor | IdTempo Ultima Carga]`, usada por medidas de estoque e churn, prioriza a última carga `OK` com `StatusGateway = OK` e só recorre à última carga `OK` sem esse filtro quando não existe nenhuma carga confirmada. Se o refresh automático falhar, a data exibida pode avançar enquanto essas outras medidas continuam ancoradas numa carga anterior. A segunda chamada de refresh importa o `StatusGateway = OK` para evitar esse atraso.

### 7.6 Alertas

O relatório consolidado do Telegram inclui automaticamente a linha de status do gateway:

```
✅ LOJAJUNTOS: 150 linhas | 5 jobs OK | ⏱️ 45.2s | 🔄 Gateway: OK
```
