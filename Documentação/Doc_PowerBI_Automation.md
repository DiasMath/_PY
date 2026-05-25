📊 Documentação: Automação e Injeção de Medidas DAX no Power BI
1. Visão Geral e Objetivo
O módulo de Automação de DAX do DataMat é um motor de infraestrutura como código (IaC) construído para resolver o problema de escala em consultorias de BI multi-tenant (múltiplos clientes).

O seu objetivo principal é eliminar o trabalho manual e repetitivo de atualizar N ficheiros de Power BI. Com este módulo, você consegue:

Padronização Global: Criar uma medida DAX uma única vez num template base e distribuí-la para todos os clientes em segundos.

Tradução Dinâmica (Dialetos): Adaptar nomes de tabelas, colunas e textos de filtros de forma automática para a realidade (o banco de dados) de cada cliente através de parâmetros (${VARIAVEL}).

Idempotência e Segurança: O script não é destrutivo. Ele sabe exatamente se deve Inserir ou Atualizar. Ele nunca exclui medidas nativas que já existiam no Power BI do cliente. Além disso, gera backups automáticos do modelo antes de fazer qualquer injeção.

2. Dicionário de Parâmetros e Lógicas de Controle
Para controlar o motor de injeção, utilizamos ficheiros JSON. Abaixo estão todos os parâmetros que você pode usar, divididos entre as Lógicas de Motor (o que o Python lê) e os Parâmetros TMSL (o que o Power BI lê).

A. Lógicas de Controle do Motor (Usados no config.json do Cliente)
cliente (String - Obrigatório): O ID exato do tenant (ex: "LOJAJUNTOS").

tabela_destino (String - Obrigatório): O nome exato da tabela no Power BI onde as medidas injetadas devem ser guardadas (ex: "Fato Vendas").

parametros (Dicionário - Obrigatório): O mapa "De/Para" que ensina o robô a traduzir o template. Ex: {"TAB_FINANCEIRA": "Fato Vendas", "STATUS": "\"Pago\""}.

ignorar_template_base (Booleano - Opcional): Se for true, o motor ignora totalmente o template global para este cliente. O cliente só receberá as medidas que estiverem no seu ficheiro measures_custom.json.

medidas_ignoradas (Lista de Strings - Opcional): Uma "Blacklist" de medidas. O motor aplica o template global, exceto para as medidas listadas aqui. Ex: ["Receita Bruta", "Total Vencido"].

B. Parâmetros da Medida DAX (Usados nos ficheiros de Template e Customizadas)
Estes são os atributos oficiais da Microsoft (TMSL) que você pode definir para construir a sua medida:

name (Obrigatório): O nome da medida (Chave Primária).

expression (Obrigatório): A fórmula DAX. (Lembre-se de usar \n para quebrar linha e \" para aspas internas).

formatString (Opcional): Máscara numérica. Ex: "\"R$ \"\\ #,0.00" (Moeda) ou "0.00%" (Percentual).

displayFolder (Opcional): Pasta de organização. Use barra dupla (\\) para criar subpastas. Ex: "1. Financeiro\\Receitas".

description (Opcional): Texto de ajuda (tooltip) ao passar o rato por cima da medida.

isHidden (Opcional - Booleano): Se true, a medida fica oculta para o utilizador final (ideal para variáveis de apoio).

3. Guia de Onboarding: Configurando um Novo Cliente do Zero
Para conectar o Power BI de um cliente recém-chegado ao nosso motor, siga estes 4 passos simples:

Passo 1: Desativar o TMDL e Guardar como PBIP
Abra o relatório .pbix do cliente no Power BI Desktop.

Vá a Ficheiro > Opções e Configurações > Opções.

No separador Global, clique em Funcionalidades de pré-visualização.

Desmarque a caixa "Armazenar modelo semântico usando o formato TMDL" e confirme.

Volte a clicar em Ficheiro > Guardar como e guarde o ficheiro no formato Projeto do Power BI (*.pbip) numa pasta local (ex: D:/datamat/pbi_bim_files/NOVO_CLIENTE/).

Passo 2: Cadastrar o Caminho no .env do Tenant
Vá à pasta onde guardou o projeto no Passo 1 e abra a subpasta .SemanticModel. Lá dentro estará o ficheiro model.bim. Copie o caminho dele.

No repositório de código, abra o ficheiro tenants/NOVO_CLIENTE/config/.env.

Adicione a variável MODEL_BIM_PATH:

Snippet de código
MODEL_BIM_PATH=D:/datamat/pbi_bim_files/NOVO_CLIENTE/NOVO_CLIENTE.SemanticModel/model.bim
Passo 3: Criar o config.json do Tenant
Crie a pasta tenants/NOVO_CLIENTE/powerbi/.

Crie o ficheiro config.json informando as regras do cliente:

JSON
{
  "cliente": "NOVO_CLIENTE",
  "tabela_destino": "Fato Vendas",
  "parametros": {
    "TAB_FINANCEIRA": "Fato Vendas"
  }
}
Passo 4: Executar a Injeção
Importante: Certifique-se de que o Power BI Desktop está FECHADO.
Abra o terminal e execute:

Bash
python -m core.main NOVO_CLIENTE --update-pbi
4. Casos de Uso Avançados (Templates e Exceções)
Caso 1: O Cliente Padrão (Usa o Template Global)
Se o cliente tiver a mesma lógica de negócio global, você apenas o traduz no config.json.

No powerbi/templates/measures_base.json (Global):
"expression": "SUM('${TAB_FINANCEIRA}'[Valor])"

No config.json do Cliente:
"parametros": { "TAB_FINANCEIRA": "Tb_Vendas_ERP" }

Resultado Injetado: SUM('Tb_Vendas_ERP'[Valor])

Caso 2: O Cliente com Medidas Únicas (Override)
Se o Cliente A tiver um "Imposto do Estado" que só ele paga, você cria um ficheiro ao lado do config dele:

Ficheiro: tenants/CLIENTE_A/powerbi/measures_custom.json

Conteúdo: A medida DAX do imposto, que será injetada juntamente com as globais.

Caso 3: O Cliente "Chato" (Usa a Blacklist)
Se o Cliente B não puder receber de forma alguma a medida "Receita Bruta" que está no template global porque o negócio dele não faz sentido ter isso.

Ficheiro: tenants/CLIENTE_B/powerbi/config.json

Ação: Adicionar a lista de exclusão.

JSON
{
  "cliente": "CLIENTE_B",
  "tabela_destino": "Fato",
  "medidas_ignoradas": ["Receita Bruta"],
  "parametros": {}
}
Caso 4: O Cliente Totalmente Isolado
Se um cliente tiver um negócio completamente diferente e as métricas globais da consultoria não se aplicarem a ele, você desliga o motor global.

Ficheiro: tenants/CLIENTE_ISOLADO/powerbi/config.json

Ação: Ativar a flag de ignorar a base.

JSON
{
  "cliente": "CLIENTE_ISOLADO",
  "tabela_destino": "Fato",
  "ignorar_template_base": true,
  "parametros": {}
}
(Neste caso, ele só receberá as medidas que você cadastrar no measures_custom.json dele).

5. Comandos Úteis do Motor
Atualizar um cliente específico (Ex: LOJAJUNTOS):

Bash
python -m core.main LOJAJUNTOS --update-pbi
Atualizar TODOS os clientes da Consultoria em Lote:
(O robô descobrirá quais clientes têm o config.json e atualizará todos de forma sequencial e idempotente).

Bash
python -m core.main --update-pbi