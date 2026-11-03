"""
Demo do pptx_builder — mistura dados REAIS já validados via
core/tests/check_powerbi_dax.py (Vendas e Financeiro) com placeholders
nos módulos ainda não validados (claramente marcados).

Estrutura de pastas por cliente (só troca o TENANT_ID abaixo — nada mais
no código muda entre clientes):
    tenants/<TENANT_ID>/config/          -> toda configuração (.env, config.json, reporting_kpis.json)
    <CLIENTES_BASE_DIR>/<TENANT_ID>/Documentos/Relatórios/  -> onde o .pptx final é salvo

Rode: python -m core.reporting.demo_report
"""
from core.env import get_client_output_dir, load_tenant_env
from core.reporting.pptx_builder import build_report

# Único valor que muda de cliente para cliente. Para gerar para outro
# tenant (ex: NEXOTECH), troque só esta linha.
TENANT_ID = "LOJAJUNTOS"

# Números REAIS, confirmados via API para Ago/2026 (ver conversa de validação)
REAL_RECEITA_VENDAS = 271_479.61
REAL_RECEITA_OP_LIQUIDA = 391_397.64
REAL_DESPESAS_TOTAL = 391_669.88
REAL_LUCRO_LIQUIDO = 27_399.94
REAL_MARGEM = 0.070005

DATA = {
    "meta": {
        "titulo_capa": "Desempenho Comercial, Financeiro\ne Operacional",
        "kicker_capa": "RELATÓRIO EXECUTIVO MENSAL",
        "periodo_extenso": "Agosto de 2026  •  Consolidado Mensal",
        "nome_consultoria": "NOME DA CONSULTORIA BI",
    },
    "sumario": [
        "Visão Executiva Geral", "Vendas", "Financeiro",
        "Qualidade dos Dados", "Propostas para o Próximo Ciclo",
    ],
    "visao_executiva": {
        "titulo": "Panorama Geral — Agosto 2026",
        "cards": [
            {"label": "Vendas", "value": "R$ 271,5 mil", "delta": "dado real (API)", "trend": "flat", "status": "ok"},
            {"label": "Financeiro", "value": "R$ 391,4 mil", "delta": "Receita Op. Líquida", "trend": "flat", "status": "ok"},
            {"label": "Margem Líquida", "value": "7,0%", "delta": "dado real (API)", "trend": "flat", "status": "alerta"},
            # --- placeholders (módulos ainda não validados) ---
            {"label": "Compras", "value": "PENDENTE", "delta": "sem fonte de dados ainda", "trend": "flat", "status": "ruim"},
            {"label": "Estoque", "value": "R$ 1,1M (exemplo)", "delta": "placeholder — validar", "trend": "flat", "status": "alerta"},
            {"label": "Qualidade de Dados", "value": "79,5% (exemplo)", "delta": "placeholder — validar", "trend": "flat", "status": "alerta"},
        ],
        "insights": [
            {"title": "Vendas e Financeiro já validados com a API real —",
             "desc": "os outros módulos abaixo ainda usam números de exemplo até serem testados um a um."},
        ],
    },
    "modulos": [
        {
            "nome": "Vendas",
            "kicker": "Resumo Executivo — DADO REAL (API)",
            "periodo_pill": "Ago/2026",
            "kpis": [
                {"label": "Receita Total", "value": f"R$ {REAL_RECEITA_VENDAS:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
                 "delta": "via [Faturamento]", "trend": "flat", "status": "ok"},
            ],
            "chart": {
                "type": "line", "title": "Receita — Fonte: Power BI (Execute Queries)",
                "categories": ["Ago/2026"], "series": [{"name": "Receita", "values": [REAL_RECEITA_VENDAS], "color": "6FA8DC"}],
            },
            "insight_bottom": {
                "kicker": "Nota de Validação",
                "items": [{"title": "Valor confirmado via API real —",
                           "desc": "consultado direto no modelo semântico do Power BI, medida [Faturamento], filtrado para agosto/2026."}],
            },
        },
        {
            "nome": "Financeiro",
            "kicker": "Resumo Executivo — DADO REAL (API)",
            "periodo_pill": "Ago/2026",
            "kpis": [
                {"label": "Receita Operacional Líq.", "value": f"R$ {REAL_RECEITA_OP_LIQUIDA:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
                 "delta": "via [Receita Operacional Líquida]", "trend": "flat", "status": "ok"},
                {"label": "Despesas Total", "value": f"R$ {abs(REAL_DESPESAS_TOTAL):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
                 "delta": "via [Despesas Total]", "trend": "flat", "status": "alerta"},
                {"label": "Margem Líquida", "value": f"{REAL_MARGEM:.1%}".replace(".", ","),
                 "delta": "via [% | Margem Líquida]", "trend": "flat", "status": "alerta"},
            ],
            "chart": {
                "type": "bar", "title": "Receita Operacional vs Despesas — Ago/2026",
                "categories": ["Ago/2026"],
                "series": [
                    {"name": "Receita Op. Líquida", "values": [REAL_RECEITA_OP_LIQUIDA], "color": "6FA8DC"},
                    {"name": "Despesas", "values": [abs(REAL_DESPESAS_TOTAL)], "color": "E0A63C"},
                ],
            },
            "insight_bottom": {
                "kicker": "Nota de Validação",
                "items": [{"title": "27.399,94 ÷ 391.397,64 = 7,0005% —",
                           "desc": "conferido manualmente contra a medida pronta do Power BI. Bate exatamente."}],
            },
        },
    ],
    "qualidade_dados": {
        "periodo_pill": "Ago/2026 (exemplo)",
        "stat_cards": [
            {"label": "Inconsistências Identificadas", "value": "435", "delta": "PLACEHOLDER", "trend": "flat", "status": "alerta"},
            {"label": "Já Corrigidas", "value": "346 (80%)", "delta": "PLACEHOLDER", "trend": "flat", "status": "ok"},
            {"label": "Ainda Pendentes", "value": "89", "delta": "PLACEHOLDER", "trend": "flat", "status": "ruim"},
        ],
        "issues": [
            {"title": "Clientes sem Tipo de Pessoa (PF/PJ) [EXEMPLO]", "desc": "Dim Parceiro[TipoPessoa] — ainda sem medida de contagem.",
             "total": 340, "done": 275, "pct": 81},
            {"title": "Produtos com Estoque Negativo (+60 dias) [EXEMPLO]", "desc": "Existe medida similar para 30 dias — alinhar critério.",
             "total": 22, "done": 22, "pct": 100},
        ],
    },
    "proximo_ciclo": {
        "kicker": "PRÓXIMO CICLO — MENSAL",
        "titulo": "Propostas para Setembro/2026",
        "periodo_pill": "Set/2026",
        "items": [
            {"titulo": "Validar os módulos de Clientes, Produtos e Estoque",
             "desc": "Repetir o teste que já funcionou para Vendas e Financeiro com as medidas restantes."},
            {"titulo": "Decidir a fonte de dados para o módulo de Compras",
             "desc": "Não existe tabela fato de compras no modelo atual — decisão pendente com a Diretoria."},
        ],
        "nota_rodape": "Em ciclos semanais, esta página se ajusta automaticamente para \u201cPropostas para a Próxima Semana\u201d.",
    },
}

if __name__ == "__main__":
    # Carrega o .env global + o .env específico do tenant (nesta ordem) —
    # sem isso, CLIENTES_BASE_DIR e qualquer outra variável do .env nunca
    # chegam a os.environ, mesmo estando corretamente salvas no arquivo.
    load_tenant_env(TENANT_ID)

    output_dir = get_client_output_dir(TENANT_ID)
    output_path = output_dir / "relatorio_demo.pptx"

    path = build_report(DATA, str(output_path))
    print(f"Gerado em: {path}")
