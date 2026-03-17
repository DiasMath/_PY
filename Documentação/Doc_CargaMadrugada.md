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
4. O Wrapper Executável (run_nightly.bat)
O Windows Task Scheduler não chama o Python diretamente. Ele executa o script run_nightly.bat, que prepara o ambiente seguro.

O que o .bat faz:

Mapeia o diretório do projeto e localiza o ambiente virtual Python (.venv).

Força a codificação UTF-8 no terminal (chcp 65001 e PYTHONUTF8=1) para evitar que logs com acentuação ou envio de Emojis quebrem a execução.

Executa uma rotina de Log Rotation via PowerShell, apagando arquivos de log mais antigos que LOG_RETENTION_DAYS (Padrão: 30 dias).

Executa o master_nightly.py, redirecionando toda a saída do console para um arquivo de texto físico (ex: nightly_2026-03-17_020000.log).

5. Guia Operacional: Como Agendar no Windows Task Scheduler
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

Parar a tarefa se ela for executada por mais de: 4 horas (evita que um script travado fique consumindo CPU infinitamente).

Clique em OK. O Windows pedirá a senha do usuário Administrador para salvar a credencial que rodará a tarefa em background.

6. Checklist de Troubleshooting
Logs não aparecem na pasta? Verifique a aba Histórico no Task Scheduler. Geralmente o campo "Iniciar em" (Start in) foi preenchido incorretamente.

Cliente novo não rodou? Verifique se o nome do Tenant foi adicionado à lista NIGHTLY_CLIENTS no arquivo .env principal na raiz.

Erro de autenticação no banco? Valide se o cliente possui o próprio arquivo .env estruturado dentro da pasta tenants/NOME_DO_CLIENTE/.
```