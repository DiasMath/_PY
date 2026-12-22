- Ativar ambiente virtual
    -  & d:/DATAMAT/_PY/.venv/Scripts/Activate.ps1

- Realizar a autenticação
    - python scripts/oauth2_setup.py LOJAJUNTOS

- Rodar testes
    - python -m core.tests.run_tests LOJAJUNTOS --test all

- Ver os dados no dataframe sem inserir no banco
    - python -m core.main HASHTAG --job "Carga STG DRE Formatos" --preview
- Extrair o dataframe em excel para o diretório data
    - python -m core.main LOJAJUNTOS --job "Carga STG Bling Categorias Financeiras" --export "extracao_categorias.xlsx" --rows 100

- Criar novo ambiente venv
    - python -m venv .venv
    - .\.venv\Scripts\Activate
    - python -m pip install -r requirements.txt

- Ativar modo debug
    - ir em Main e alterar o root para DEBUG


# 🛠️ Cheatsheet: Comandos Úteis e Execução do Pipeline (DataMat)

Este documento centraliza os comandos de terminal mais utilizados para manutenção, testes e execução das extrações do ecossistema DataMat.

## 1. Gestão do Ambiente Virtual (VENV)
Sempre execute os comandos Python dentro do ambiente virtual isolado.

* **Criar um novo ambiente virtual:**
  ```bash
  python -m venv .venv
  ```
* **Ativar o ambiente (Windows PowerShell):**
    ```bash
    d:/DATAMAT/_PY/.venv/Scripts/Activate.ps1
    ```
    
## 2. Instalar dependências:

  ```bash
    python -m pip install -r requirements.txt
  ```

## 3. Autenticação e Testes
* **Realizar a autenticação (Gerar Tokens):**

  ```bash
    python scripts/oauth2_setup.py LOJAJUNTOS
  ```
* **Verificar o status do Token:**

  ```bash
    python -m core.tests.check_token_status LOJAJUNTOS
  ```
* **Rodar todos os testes unitários/integrados para um cliente:**

  ```bash
    python -m core.tests.run_tests LOJAJUNTOS --test all
  ```

* **Rodar simulação de carga diária:**

  ```bash
    python -m core.tests.simulate_daily_execution LOJAJUNTOS
  ```

### 3. Dicionário de Parâmetros da CLI (core/main.py)
O arquivo principal de orquestração aceita os seguintes argumentos via linha de comando para modificar o comportamento da execução:

##### 1. tenants (Parâmetro Posicional)

- **Tipo:** Lista de Strings
- **Descrição:** IDs dos tenants que você deseja executar (ex: LOJAJUNTOS). Se você rodar o comando sem passar nenhum tenant, o motor varrerá a pasta tenants/ e executará o pipeline para todos os clientes que possuírem um arquivo .env configurado.

##### 2. -j ou --jobs

- **Tipo:** Lista de Strings
- **Descrição:** Especifica um ou mais nomes de jobs exatos para rodar. O orquestrador vai ignorar todos os outros jobs da fila do cliente e rodar apenas os que você listou aqui.

##### 3. -p ou --preview

- **Tipo:** Flag (Booleano)
- **Descrição:** Ativa o modo Dry Run (Visualização). O script faz a extração, aplica as regras de mapeamento e imprime um DataFrame (tabela) diretamente no console, sem inserir absolutamente nada no banco de dados. Excelente para testar e homologar contratos de dados.

##### 4. -e ou --export

- **Tipo:** Flag (Booleano)
- **Descrição:** Exporta o resultado da extração para um arquivo físico (Excel ou CSV) salvo localmente na pasta data do tenant. Assim como o preview, não altera o banco de dados.

##### 5. -l ou --linhas

- **Tipo:** Inteiro (Default: 10)
- **Descrição:** Limita a quantidade de linhas que serão processadas e exibidas quando você usa os comandos --preview ou --export.

##### 6. -po ou --procs-only

- **Tipo:** Flag (Booleano)
- **Descrição:** Ignora toda a fase de extração (Jobs de chamadas de API ou leitura de arquivos para a Staging) e executa apenas as Stored Procedures de transformação e carga do Data Warehouse (DW). Muito útil para reprocessar dados internos sem precisar baixar tudo de novo da origem.

### 4. Receitas Práticas (Exemplos de Execução)

### 🚀 Execuções de Rotina e Produção

- **Rodar o pipeline COMPLETO para UM cliente:**

    ```bash
    python -m core.main LOJAJUNTOS

    # Carga manual completa: registra início, fim, status e OrigemExecucao=MANUAL.
    # Após ETL/DW OK, solicita e confirma automaticamente o refresh Power BI.
    ```

    O CLI aguarda o primeiro refresh, marca `StatusGateway=OK` apenas após `Completed` e solicita um segundo refresh para o modelo Import ler essa confirmação. Se a API ou o refresh falhar, o comando retorna erro; consulte o procedimento de recuperação em `Documentação/Doc_CargaMadrugada.md`, seção **Recuperação caso o refresh automático não termine**. Em capacidade compartilhada, dois refreshes consomem parte do limite diário de oito solicitações, inclusive as agendadas.

- **Rodar o pipeline COMPLETO para MÚLTIPLOS clientes:**

    ```bash
    python -m core.main LOJAJUNTOS HASHTAG
    ```

- **Rodar o pipeline COMPLETO para TODOS os clientes configurados:**

    ```bash
    python -m core.main
    ```
 
- **Rodar a Carga Noturna Manualmente:**

    ```bash
    python -m core.master_nightly
    ```

    Após STG e DW terminarem sem falhas, o orquestrador solicita dois refreshes do modelo semântico pela API, confirma o resultado e envia o relatório Telegram. Não há mais espera fixa até 22h30. Antes do teste, desative o refresh agendado das 22h no Power BI; enquanto ele estiver ativo, o disparo noturno por API é bloqueado para evitar duplicidade. O agendamento Windows do ETL deve permanecer ativo.
### 🎯 Execuções Específicas e Modelação

- **Rodar APENAS um Job específico:**

    ```bash
    python -m core.main HASHTAG -j "Carga STG DRE Formatos"
    ```

- **Rodar MÚLTIPLOS Jobs específicos:**

    ```bash
    python -m core.main LOJAJUNTOS --jobs "Carga STG Bling Categorias Financeiras" "Carga STG Bling Formas Pagamento"
    ```

- **Rodar APENAS o processamento de banco de dados (Stored Procedures):**
(Útil quando você alterou uma regra de negócio no SQL e quer reprocessar os dados que já estão na Staging)

    ```Bash
    python -m core.main LOJAJUNTOS --procs-only
    ```

### 🔬 Homologação e Debug (Segurança)

- **Ver os dados no console SEM inserir no banco de dados (Preview):**

    ###### (Excelente para validar mapeamentos novos)

    ```Bash
    python -m core.main HASHTAG --jobs "Carga STG DRE Formatos" --preview
    ```
- **Preview de um job trazendo um número customizado de linhas (Ex: 50):**

    ```Bash
    python -m core.main HASHTAG --jobs "Carga STG DRE Formatos" --preview --linhas 50
    ```

- **Extrair dados diretamente da API para uma planilha Excel (Export):**
(Não insere no banco. O nome do arquivo é gerado automaticamente pelo DataMat)

    ```Bash
    python -m core.main LOJAJUNTOS --jobs "Carga STG Bling Categorias Financeiras" --export --linhas 100
    ```

- **Ativar o Modo Debug Extremo (Logs detalhados):**

    ```text
    No arquivo .env global, altere a variável LOG_LEVEL de INFO para DEBUG e execute seu comando normalmente. Lembre-se de retornar para INFO quando terminar o debug.
    ```
