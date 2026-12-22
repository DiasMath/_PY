from typing import List, Dict, Any
import os
from core.models import Job

# ===================================================================
# DEFINIÇÃO DOS JOBS DE EXTRAÇÃO (CARGA PARA STAGING AREA)
# ===================================================================
# Esta lista define todas as fontes de dados que serão extraídas.
# O orquestrador irá iterar por esta lista e executar cada job,
# idealmente em paralelo.

# Centraliza a configuração de autenticação OAuth2 do Bling UMA VEZ.
# O caminho do cache de tokens é gerenciado automaticamente pela auth factory
# usando o client_id, não é necessário definir aqui.
BLING_OAUTH_CONFIG: Dict[str, Any] = {
    "kind": "oauth2_generic",
    "token_url_env": "OAUTH_TOKEN_URL",
    "client_id_env": "OAUTH_CLIENT_ID",
    "client_secret_env": "OAUTH_CLIENT_SECRET",
    "redirect_uri_env": "OAUTH_REDIRECT_URI",
}

PAGING: Dict[str, Any] = {
    "mode": "page",
    "page_param": "pagina",
    "size_param": "limite",
    "size": 100,
}

GOOGLE_AUTH_CONFIG: Dict[str, Any] = {
    "kind": "service_account",
    "credentials_path": ".secrets/google_credentials.json",
    }

# ====================================================================
#  LISTA DE JOBS DE EXTRAÇÃO
# ====================================================================

JOBS: List[Job] = [
    # ===================== BLING API JOBS =====================#

    # ========= CATEGORIAS FINANCEIRAS ========= #
    Job(
        name="Carga STG Bling Categorias Financeiras",
        map_id="map_bling_categorias_financeiras",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_CategoriasFinanceiras",
        endpoint="categorias/receitas-despesas",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True
    ),

    # ========= CONTAS ========= #
    Job(
        name="Carga STG Bling Contas a Pagar",
        map_id="map_bling_contas_pagar",
        type="api",
        min_rows=1,
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ContasPagar",
        endpoint="contas/pagar",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        delay_between_pages_ms=500, 
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        params={ "dataVencimentoInicial": "2026-01-01" }, # Já pega tudo pra frente 
        param_matrix={ "situacao": [1, 2, 3, 4, 5] },
        full_load_config={
            "weekday": 7, # Domingo
            "delete_insert": True,
            "years": [2025, 2026, 2027, 2028, 2029, 2030],
            "date_param_start": "dataVencimentoInicial",
            "date_param_end": "dataVencimentoFinal",
        },
    ),  

    Job(
        name="Carga STG Bling Contas a Receber",
        map_id="map_bling_contas_receber",
        type="api",
        min_rows=1,
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ContasReceber",
        endpoint="contas/receber",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path="data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        max_passes=1,
        params={
            "tipoFiltroData": "V",
            "dataInicial": "2026-01-01",
            "dataFinal": "2026-12-31",
        },
        param_matrix={ "situacoes[]": [1, 2, 3, 4, 5] },
        full_load_config={
            "weekday": 7, # Domingo
            "delete_insert": True,
            "years": [2025, 2026, 2027, 2028, 2029, 2030],
            "date_param_start": "dataInicial",
            "date_param_end": "dataFinal",
            "date_filter_param": "tipoFiltroData",
            "date_filter_value": "V"
        },
    ),

    Job(
        name="Carga STG Bling Caixas e Bancos",
        map_id="map_bling_caixas_bancos",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_CaixasBancos",
        endpoint="caixas",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path="data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        max_passes=1,
        # params={
        #     "dataInicial": "01/01/2026",
        #     "dataFinal": "31/12/2026",
        # },
        incremental_config={
            "enabled": True,
            "date_param_start": "dataInicial",
            "date_param_end": "dataFinal",
            "date_format": "dd/mm/yyyy",
            "days_to_load": 30
        },
        full_load_config={
            "weekday": 7, # Domingo
            "delete_insert": True,
            "years": [2020,2021,2022,2023,2024,2025, 2026, 2027, 2028, 2029, 2030],
            "date_param_start": "dataInicial",
            "date_param_end": "dataFinal",
            "date_format": "dd/mm/yyyy",
        },
    ),

    Job(
        name="Carga STG Bling Contas Contabeis",
        map_id="map_bling_contas_contabeis",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ContasContabeis",
        endpoint="contas-contabeis",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True
    ),

    # ========= FORMAS PAGAMENTO ========= #
    Job(
        name="Carga STG Bling Formas Pagamento",
        map_id="map_bling_formas_pagamento",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_FormasPagamento",
        endpoint="formas-pagamentos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True
    ),

    # # ========= NOTA FISCAL ========= #
    Job(
        name="Carga STG Bling Nota Fiscal",
        map_id="map_bling_nota_fiscal",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_NotaFiscal",
        endpoint="nfe",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        # params={
        #     "dataEmissaoInicial": "2025-01-01",
        #     # "dataEmissaoFinal": "2025-12-31",
        # },
        param_matrix={
            "situacao": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
            "tipo": [0, 1]
        },
        incremental_config={
            "enabled": True,
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
            "days_to_load": 30
        },
        full_load_config={
            "weekday": 7,
            "delete_insert": True,
            "years": [2025, 2026],
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
        },
    ),

    Job(
        name="Carga STG Bling Nota Fiscal Item",
        map_id="map_bling_nota_fiscal_item",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_NotaFiscalItem",
        endpoint="nfe",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        # params = {
        #     "dataEmissaoInicial" : "2025-01-01",
        #     "dataEmissaoFinal" : "2020-12-31"
        # },
        param_matrix={
            "situacao": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
            "tipo": [0, 1]
        },
        incremental_config={
            "enabled": True,
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
            "days_to_load": 30
        },
        full_load_config={
            "weekday": 7,
            "delete_insert": True,
            "years": [2025, 2026],
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
        },
    ),

    # Job(
    #     name="Carga STG Bling Nota Fiscal Parcela",
    #     map_id="map_bling_nota_fiscal_parcela",
    #     type="api",
    #     db_name="DB_STG_NAME",
    #     table="tbSTG_BLING_NotaFiscalParcela",
    #     endpoint="nfe",
    #     auth=BLING_OAUTH_CONFIG,
    #     paging=PAGING,
    #     enrich_by_id=True,
    #     enrichment_strategy='sequential',
    #     data_path= "data",
    #     detail_data_path="data",
    #     requests_per_minute=180,
    #     enrichment_requests_per_minute=150,
    #     params = {
    #         # "dataEmissaoInicial" : "2020-01-01",
    #         # "dataEmissaoFinal" : "2020-12-31"
    #     },
    #     param_matrix={
    #         "situacao": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
    #         "tipo": [0, 1]
    #     },
    #     incremental_config={
    #         "enabled": True,
    #         "date_param_start": "dataEmissaoInicial",
    #         "date_param_end": "dataEmissaoFinal",
    #         "days_to_load": 30
    #     }
    # ),

    # ========= NOTA FISCAL CONSUMIDOR ========= #
    Job(
        name="Carga STG Bling Nota Fiscal Consumidor",
        map_id="map_bling_nota_fiscal_consumidor",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_NotaFiscalConsumidor",
        endpoint="nfce",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        param_matrix={
            "situacao": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
            "tipo": [0, 1]
        },
        # params = {
        # "dataEmissaoInicial" : "2025-01-01",
        # "dataEmissaoFinal" : "2026-12-31"
        # },
        incremental_config={
            "enabled": True,
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
            "days_to_load": 30
        },
        full_load_config={
            "weekday": 7,
            "delete_insert": True,
            "years": [2025, 2026],
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
        },
    ),

    Job(
        name="Carga STG Bling Nota Fiscal Consumidor Item",
        map_id="map_bling_nota_fiscal_consumidor_item",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_NotaFiscalConsumidorItem",
        endpoint="nfce",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        param_matrix={
            "situacao": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,12],
            "tipo": [0, 1]
        },
        # params = {
        # "dataEmissaoInicial" : "2025-01-01",
        # "dataEmissaoFinal" : "2025-12-31"
        # },
        incremental_config={
            "enabled": True,
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
            "days_to_load": 30
        },
        full_load_config={
            "weekday": 7,
            "delete_insert": True,
            "years": [2025, 2026],
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
        },
    ),

    # Job(
    #     name="Carga STG Bling Nota Fiscal Consumidor Parcela",
    #     map_id="map_bling_nota_fiscal_consumidor_parcela",
    #     type="api",
    #     db_name="DB_STG_NAME",
    #     table="tbSTG_BLING_NotaFiscalConsumidorParcela",
    #     endpoint="nfce",
    #     auth=BLING_OAUTH_CONFIG,
    #     paging=PAGING,
    #     enrich_by_id=True,
    #     enrichment_strategy='sequential',
    #     data_path= "data",
    #     detail_data_path="data",
    #     requests_per_minute=180,
    #     enrichment_requests_per_minute=150,
    #     param_matrix={
    #         "situacao": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,12],
    #         "tipo": [0, 1]
    #     },
    #     incremental_config={
    #         "enabled": True,
    #         "date_param_start": "dataEmissaoInicial",
    #         "date_param_end": "dataEmissaoFinal",
    #         "days_to_load": 30
    #     }
    # ),

    # ========= PRODUTOS ========= #
    Job(
        name="Carga STG Bling Produtos",
        map_id="map_bling_produtos",
        type="api",
        min_rows=1,
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_Produtos",
        endpoint="produtos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert= True,
        params = { 
            "criterio" : 5, 
            # "tipo" : "T" , 
            # "dataInclusaoInicial" : "2025-01-01", 
            # "dataInclusaoFinal" : "2025-12-31"
            },
    ),

    Job(
        name="Carga STG Bling Produtos Grupos",
        map_id="map_bling_produto_grupo",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ProdutoGrupo",
        endpoint="grupos-produtos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True,

    ),

    Job(
        name="Carga STG Bling Produtos Categorias",
        map_id="map_bling_produto_categoria",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ProdutoCategoria",
        endpoint="categorias/produtos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True,
    ),

    # ========= CONTATO ========= #
    Job(
        name="Carga STG Bling Contatos",
        map_id="map_bling_contato",
        type="api",
        min_rows=1,
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_Contatos",
        endpoint="contatos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        params={ "criterio" : 1},
        delete_insert=True
    ),

    Job(
        name="Carga STG Bling Contato Tipos Contato",
        map_id="map_bling_contato_tipos_contato",
        type="api",
        min_rows=1,
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ContatoTiposContato",
        endpoint="contatos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path="data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True
    ),

    Job(
        name="Carga STG Bling Tipo Contato",
        map_id="map_bling_tipo_contato",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_ContatoTipo",
        endpoint="contatos/tipos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        data_path= "data",
        requests_per_minute=180,
        delete_insert=True
    ),

    # Job(
    #     name="Carga STG Bling Contato Consumidor Final",
    #     map_id="map_bling_contato_consumidor_final",
    #     type="api",
    #     db_name="DB_STG_NAME",
    #     table="tbSTG_BLING_Contatos",
    #     endpoint="contatos/consumidor-final",
    #     auth=BLING_OAUTH_CONFIG,
    #     data_path= "data",
    #     requests_per_minute=180,
    #     params={ "criterio" : 1}
    # ),

    # ========= NATUREZA OPERACAO ========= #
    Job(
        name="Carga STG Bling Natureza Operacao",
        map_id="map_bling_natureza_operacao",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_NaturezaOperacao",
        endpoint="naturezas-operacoes",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        data_path= "data",
        requests_per_minute=180,
        delete_insert=True
    ),

    # ========= VENDEDORES ========= #
    Job(
        name="Carga STG Bling Vendedores",
        map_id="map_bling_vendedores",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_Vendedores",
        endpoint="vendedores",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        params = { "situacaoContato" : "T"},
        delete_insert=True
    ),

   # ========= PEDIDOS ========= #
    # Job(
    #     name="Carga STG Bling Pedido Compra",
    #     map_id="map_bling_pedido_compra",
    #     type="api",
    #     db_name="DB_STG_NAME",
    #     table="tbSTG_BLING_PedidoCompra",
    #     endpoint="pedidos/compras",
    #     auth=BLING_OAUTH_CONFIG,
    #     paging=PAGING,
    #     enrich_by_id=True,
    #     enrichment_strategy='sequential',
    #     data_path= "data",
    #     detail_data_path="data",
    #     requests_per_minute=180,
    #     enrichment_requests_per_minute=150,
    #     incremental_config={
    #         "enabled": True,
    #         "date_param_start": "dataInicial",
    #         "date_param_end": "dataFinal",
    #         "days_to_load": 90
    #     },
    #     full_load_config={
    #         "weekday"           : 6,
    #         "delete_insert"          : True,
    #         "years"             : [2025, 2026],
    #         "date_param_start"  : "dataInicial",
    #         "date_param_end"    : "dataFinal",
    #     },
    # ),

    # Job(
    #     name="Carga STG Bling Pedido Compra Item",
    #     map_id="map_bling_pedido_compra_item",
    #     type="api",
    #     db_name="DB_STG_NAME",
    #     table="tbSTG_BLING_PedidoCompraItem",
    #     endpoint="pedidos/compras",
    #     auth=BLING_OAUTH_CONFIG,
    #     paging=PAGING,
    #     enrich_by_id=True,
    #     enrichment_strategy='sequential',
    #     data_path= "data",
    #     detail_data_path="data",
    #     requests_per_minute=180,
    #     enrichment_requests_per_minute=150,
    #     incremental_config={
    #         "enabled": True,
    #         "date_param_start": "dataInicial",
    #         "date_param_end": "dataFinal",
    #         "days_to_load": 90
    #     },
    #     full_load_config={
    #         "weekday"           : 6,
    #         "delete_insert"          : True,
    #         "years"             : [2025, 2026],
    #         "date_param_start"  : "dataInicial",
    #         "date_param_end"    : "dataFinal",
    #     },
    # ),

    Job(
        name="Carga STG Bling Pedido Venda",
        map_id="map_bling_pedido_venda",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_PedidoVenda",
        endpoint="pedidos/vendas",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        merge_mode="iodku",
        incremental_config={
            "enabled"           : True,
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
            "days_to_load"      : 30
        },
        full_load_config={
            "weekday"           : 7,
            "delete_insert"     : True,
            "years"             : [2025, 2026],
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
        },
    ),

    Job(
        name="Carga STG Bling Pedido Venda Item",
        map_id="map_bling_pedido_venda_item",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_PedidoVendaItem",
        endpoint="pedidos/vendas",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        incremental_config={
            "enabled"           : True,
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
            "days_to_load"      : 30
        },
        full_load_config={
            "weekday"           : 7,
            "delete_insert"     : True,
            "years"             : [2025, 2026],
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
        },
    ),

    # ========= MÓDULOS SITUAÇÕES ========= #
    Job(
        name="Carga STG Bling Módulos Situações",
        map_id="map_bling_modulos_situacoes",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_Situacoes",
        endpoint="situacoes/modulos/{id}",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=False,
        data_path= "data",
        requests_per_minute=180,
        delete_insert=True,
        parent_sync={
            "endpoint": "situacoes/modulos",
            "data_path": "data",
            "url_param_field": "id",
        },
    ),
    
    # ========= DEPÓSITOS ========= #
    Job(
        name="Carga STG Bling Depósitos",
        map_id="map_bling_depositos",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_Depositos",
        endpoint="depositos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        delete_insert=True
    ),

    # ========= SALDO PRODUTOS ========= #
    Job(
        name="Carga STG Bling Saldo Produtos",
        map_id="map_bling_saldo_produtos",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_EstoqueSaldos",
        endpoint="estoques/saldos",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=False,
        data_path= "data",
        requests_per_minute=180,
        delete_insert=True,
        parent_sync={
            "endpoint": "produtos",
            "data_path": "data",
            "url_param_field": "id",
            "chunk_size": 50,
            "inject_as": "param",
            "param_name": "idsProdutos[]"
        },
    ),

    # ========= PLANILHA METAS VENDEDOR ========= #
    Job(
        name="Carga STG File Metas Vendedor",
        map_id="map_file_metas_vendedor",
        type="google_sheets",
        db_name="DB_STG_NAME",
        table="tbSTG_FILE_MetaVendedor",
        spreadsheet_id="10S0muCCsUSJ9t_J9WFf6JhSHtx9uMGgvRY7hl5KyUCw",
        sheet_range="MetaVendedor!A:D",
        destination_path="tenants/LOJAJUNTOS/data/metas_vendedor.csv",
        auth=GOOGLE_AUTH_CONFIG,
        delete_insert=True
    ),

    # ========= PROPOSTAS COMERCIAIS ========= #
    Job(
        name="Carga STG Bling Proposta Comercial",
        map_id="map_bling_proposta_comercial",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_PropostaComercial",
        endpoint="propostas-comerciais",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        incremental_config={
            "enabled"           : True,
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
            "days_to_load"      : 30
        },
        full_load_config={
            "weekday"           : 7,
            "delete_insert"     : True,
            "years"             : [2025, 2026],
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
        },
    ),

    Job(
        name="Carga STG Bling Proposta Comercial Item",
        map_id="map_bling_proposta_comercial_item",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_BLING_PropostaComercialItem",
        endpoint="propostas-comerciais",
        auth=BLING_OAUTH_CONFIG,
        paging=PAGING,
        enrich_by_id=True,
        enrichment_strategy='sequential',
        data_path= "data",
        detail_data_path="data",
        requests_per_minute=180,
        enrichment_requests_per_minute=150,
        incremental_config={
            "enabled"           : True,
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
            "days_to_load"      : 30
        },
        full_load_config={
            "weekday"           : 7,
            "delete_insert"     : True,
            "years"             : [2025, 2026],
            "date_param_start"  : "dataInicial",
            "date_param_end"    : "dataFinal",
        },
    ),

]

# ===================================================================
# DEFINIÇÃO DAS PROCEDURES DE CARGA
# ===================================================================
# Esta lista define as procedures de carga de dados.
PROC_GRP_GERAL = [ {"name": "spCarga_MainDW", "sql": "spCarga_MainDW", "use_out_params": False} ]
PROCS = [ PROC_GRP_GERAL ]
