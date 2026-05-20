# 📖 Documentação Técnica de Engenharia: Mapeamento e Contratos de Dados (`mappings.py`)

## 1. Visão Geral e Propósito
O arquivo `mappings.py` é a camada de **Governança e Ingestão** do pipeline de dados (ELT/ETL). Ele centraliza as regras de tradução (Source-to-Target), normalização de estruturas JSON e impõe **Contratos de Dados** estritos antes que qualquer informação atinja a *Staging Area* do banco de dados relacional.

**Objetivos Principais:**
- Bloquear anomalias de dados na origem (Schema Drift).
- Prevenir duplicidade de registros via chaves de negócio precisas.
- Preservar a integridade referencial ao achatar dados aninhados.

---

## 2. Especificação da Classe `MappingSpec`

Cada entidade mapeada é uma instância da *Dataclass* `MappingSpec`. Abaixo está o detalhamento técnico para cada propriedade exigida.

### `src_to_tgt` (Dict[str, str]) - *Obrigatório*
Dicionário responsável por mapear e traduzir os campos do JSON de origem para as colunas do banco de dados relacional. Não precisa estar na ordem da tabela, apenas os nomes serem iguais.
* **Como funciona:** A chave é o caminho na origem (suporta *dot notation* para navegar em nós JSON, ex: `contato.endereco.cep`). O valor é o nome da coluna de destino.
* **Padrão de Qualidade:** Nomes de destino **devem** seguir a convenção PascalCase (ex: `DataEmissao`). É expressamente proibido o uso de espaços ou caracteres especiais.
* **Foco LGPD/Segurança:** Campos que representam PII (ex: `Email`, `CPF`) devem ser claramente identificados no dicionário de dados downstream para aplicação de hash na camada analítica.

### `key_cols` (List[str]) - *Obrigatório*
Define a **Chave Primária de Negócio** (Business Key). Pode ser composta por uma ou mais colunas mapeadas no destino.
* **Como funciona:** Utilizada pelas rotinas de `MERGE` (UPSERT) no banco de dados para identificar se a linha deve ser inserida (se não existir) ou atualizada (se já existir).
* **Padrão de Qualidade:** Nunca pode conter colunas propensas a variação temporal (ex: status).
* **Alerta:** Erros na definição desta chave causarão duplicação massiva ou sobreposição indevida de dados na *Staging*.

### `validation_rules` (Dict[str, Dict]) - *Obrigatório (Fortemente Recomendado)*
Motor de validação baseado na biblioteca **Pandera**. Define o contrato de integridade dos dados.
* **Como funciona:** Avalia os dados extraídos antes da carga. Ex: `{"nullable": False, "unique": True}`.
* **Padrão de Qualidade:** **Todas** as colunas listadas em `key_cols` *devem obrigatoriamente* possuir a regra `{"nullable": False}`. Se a chave for nula, o dado é lixo e o processo deve ser abortado (*Fail Fast*).

### `compare_cols` (Optional[List[str]]) - *Opcional*
Lista restrita de colunas que determinam se um registro sofreu alteração na origem.
* **Como funciona:** Usado no processo de CDC (Change Data Capture). O pipeline compara o valor atual destas colunas com o valor da Staging. Se não houver mudança, o `UPDATE` é ignorado, poupando I/O no banco.
* **Padrão de Qualidade:** Se omitido (`None`), todas as colunas mapeadas sofrerão bypass de comparação. Use sabiamente para otimizar tabelas pesadas.

### `record_path` (Optional[str]) - *Opcional*
Chave de navegação utilizada para **Achatamento de Arrays** (*Flattening*).
* **Como funciona:** Se a API retorna um pedido que contém uma lista chamada `"itens"`, o `record_path="itens"` fará com que o pipeline crie uma nova linha tabular para cada item da lista.
* **Alerta:** Essencial para normalizar dados para a 1ª Forma Normal (1FN) do modelo relacional.

### `meta_cols` (Optional[List[str]]) - *Opcional*
Colunas do nível superior (Pai) que devem ser preservadas ao utilizar o `record_path` (Filho).
* **Como funciona:** Garante a criação de *Foreign Keys Lógicas*. Se você achata os "itens", precisa saber de qual "pedido" eles vieram. O `meta_cols` repete o ID do pedido em cada linha do item.

### `meta_prefix` (Optional[str]) - *Opcional*
Prefixo em texto adicionado às colunas geradas pelo `meta_cols`.
* **Como funciona:** Previne colisão de nomes. Se o Pai e o Filho possuem campos chamados `id`, o uso do `meta_prefix="pedido_"` renomeia o ID do pai para `pedido_id` no DataFrame resultante.

### `line_number_column` (Optional[str]) - *Opcional*
Parâmetro que ativa a **geração automática de índice sequencial** para cada item em arrays aninhados.
* **Como funciona:** Quando a API retorna arrays (ex: `itens`, `parcelas`) que **não possuem ID único** no nível do item, este parâmetro injeta um contador sequencial (1, 2, 3...) para garantir unicidade.
* **Use Case:** Essencial para tabelas de items onde o mesmo produto pode aparecer múltiplas vezes no mesmo documento (ex: cliente compra 2x o mesmo item no pedido).
* **Padrão de Qualidade:** O nome da coluna deve seguir convenção PascalCase (ex: `ItemLinha`, `SequencialItem`).
* **Integração com key_cols:** O motor automaticamente inclui `line_number_column` na lista de chaves. A chave final será: `key_cols + [line_number_column]`.

### `line_number_start` (int) - *Opcional*
Valor inicial do contador sequencial.
* **Valor Padrão:** `1`
* **Use Case:** Mantém compatibilidade com numeração legada de sistemas externos.

### `line_number_parent_col` (Optional[str]) - *Opcional*
Nome da coluna que contém o **ID do documento pai** (Foreign Key).
* **Como funciona:** Utilizado na estratégia de **Delete por IDs Pais** para evitar "itens fantasmas". Antes do INSERT/MERGE, o pipeline executa `DELETE FROM tabela WHERE ID_Pai IN (ids_da_extração_atual)`.
* **Use Case:** Tabelas de array filho (ex: `tbSTG_BLING_PedidoVendaItem`) onde itens removidos na origem não devem permanecer na staging.
* **Benefício:** Garante que a staging espelhe exatamente o estado atual dos dados da API, sem registros órfãos.

---

## 3. Exemplos Homologados (Casos de Uso)

### Exemplo 1: Cadastro Simples (Mapeamento 1:1)
Utilizado para tabelas dimensão estáticas ou semi-estáticas.

```python
"map_bling_produtos": MappingSpec(
    src_to_tgt={
        "id"                : "CodigoProduto",
        "nome"              : "Nome",
        "codigo"            : "CodigoSKU",
        # Navegação via dot notation para nós aninhados
        "estoque.saldoVirtualTotal": "EstoqueSaldoVirtualTotal", 
    },
    # Chave de negócio simples
    key_cols=["CodigoProduto"],
    
    # CONTRATO DE DADOS: 
    # O pipeline DEVE quebrar se a API não retornar um Código de Produto.
    validation_rules={
        "CodigoProduto": {"nullable": False, "unique": True},
    }
)
```

### Exemplo 2: Estruturas Complexas com Explosão de Array (1:N) - COM ÍNDICE SEQUENCIAL
Utilizado para tabelas Fato ou dimensões mestre-detalhe (ex: Itens do Pedido) onde a API não retorna ID único no nível do item.

```python
"map_bling_pedido_venda_item": MappingSpec(
    src_to_tgt={
        # ATENÇÃO: Os campos abaixo pertencem ao objeto de "Item" na API
        "id"                        : "CodigoPedidoVendaItem",
        "codigo"                    : "CodigoSKU",
        "quantidade"                : "Quantidade",
        "valor"                     : "Valor",

        # Os campos abaixo pertencem ao "Cabeçalho do Pedido" (resolvidos pelo meta_cols)
        "pedido_venda_item_id"      : "CodigoPedidoVenda",
        "pedido_venda_item_data"    : "DataPedidoVenda",
    },

    # Chave de negócio: O motor automaticamente adiciona "ItemLinha" à chave
    # Resultado: ["CodigoPedidoVendaItem", "CodigoSKU", "Quantidade", "Valor", "ItemLinha"]
    key_cols=["CodigoPedidoVendaItem", "CodigoSKU", "Quantidade", "Valor"],

    # 1. Busca o array "itens" dentro do JSON principal
    record_path="itens",

    # 2. Pega os campos "id" e "data" do cabeçalho do pedido
    meta_cols=["id", "data"],

    # 3. Adiciona o prefixo para evitar conflito com o "id" do item
    meta_prefix="pedido_venda_item_",

    # 4. ✅ ATIVA A INJEÇÃO DE ÍNDICE SEQUENCIAL (1, 2, 3...)
    # Isso garante que itens duplicados (mesmo produto, 2x no mesmo pedido) tenham chave única
    line_number_column="ItemLinha",

    # 5. ✅ DEFINE A COLUNA DO ID PAI PARA DELETE AUTOMÁTICO
    # Antes do INSERT, limpa os itens antigos deste pedido na staging
    line_number_parent_col="CodigoPedidoVenda",

    # Contrato de Dados: É impossível existir um item órfão (sem ID do pedido atrelado)
    validation_rules={
        "CodigoPedidoVenda" : {"nullable": False},
        "CodigoSKU"         : {"nullable": False},
    }
)
```

## 4. Checklist de Deploy e Manutenção
### Sempre que adicionar ou modificar um mapeamento, o Engenheiro deve garantir que:

[ ] A chave mapeada em src_to_tgt corresponde exatamente ao retorno da API (cuidado com case sensitivity).

[ ] A propriedade key_cols foi testada contra dados reais da API e garante de fato uma linha única.

[ ] O validation_rules proíbe expressamente valores nulos para as chaves definidas em key_cols.

[ ] Dados sensíveis (PII) foram mapeados conscientemente e notificados ao arquiteto do banco de dados.