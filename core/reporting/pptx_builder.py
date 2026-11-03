"""
pptx_builder.py — Monta o relatório executivo completo (.pptx) a partir de
um dicionário de dados estruturado.

Este módulo NÃO busca dados (isso é trabalho do PowerBIDaxAdapter) — ele só
recebe um dict já pronto e desenha o PowerPoint. Separar assim permite testar
o layout com dados fictícios (como fizemos no protótipo) e trocar para dados
reais sem tocar em uma linha de design.

Contrato de dados esperado por build_report() — ver o dict de exemplo no
final do arquivo (seção `if __name__ == "__main__"`).
"""
from __future__ import annotations
import logging
from typing import Any, Dict, List, Optional

from pptx import Presentation
from pptx.util import Inches
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

from core.reporting.pptx_components import (
    new_slide, add_kpi_card, add_insight_panel, add_section_title, add_pill,
    add_footer_brand, add_rank_list, add_dark_table, add_line_chart, add_bar_chart,
    add_text, add_rect, add_ellipse,
    SLIDE_W, SLIDE_H, CARD_BG, CARD_BORDER, ACCENT, WHITE, SECONDARY, TEXT_MUTED,
    TEXT_BODY, BG, GREEN, RED, FONT_HEAD, FONT_BODY, status_color,
)

log = logging.getLogger(__name__)


def _new_presentation() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    return prs


# =========================================================
# SLIDE: CAPA
# =========================================================
def build_cover_slide(prs, meta: Dict[str, Any]):
    slide = new_slide(prs, motif=False)
    add_ellipse(slide, SLIDE_W - 0.7, -1.3, 3.0, 3.0, "0B1B2E")
    add_ellipse(slide, -1.5, 5.0, 3.5, 3.5, "150F08")  # tom âmbar bem escurecido, sutil

    add_rect(slide, 0.5, 0.45, 2.3, 0.55, fill_color=None, line_color=SECONDARY,
              line_width_pt=1, radius=0.1)
    add_text(slide, 0.5, 0.45, 2.3, 0.55, "LOGO DO CLIENTE", size=9, color=SECONDARY,
              align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, spacing=1)

    add_text(slide, 0.5, 2.75, 9, 0.35, meta.get("kicker_capa", "RELATÓRIO EXECUTIVO MENSAL"),
              size=13, bold=True, color=ACCENT, spacing=2)
    add_text(slide, 0.5, 3.1, 9.5, 1.7, meta["titulo_capa"], font=FONT_HEAD, size=38,
              bold=True, color=WHITE, line_spacing=1.05)
    add_text(slide, 0.5, 4.85, 8, 0.4, meta["periodo_extenso"], size=16, color=SECONDARY)

    add_footer_brand(slide, meta.get("nome_consultoria", "NOME DA CONSULTORIA BI"))
    return slide


# =========================================================
# SLIDE: SUMÁRIO
# =========================================================
def build_summary_slide(prs, itens: List[str]):
    slide = new_slide(prs)
    add_section_title(slide, "Índice", "Sumário")

    col1 = itens[: (len(itens) + 1) // 2]
    col2 = itens[(len(itens) + 1) // 2:]
    for col_idx, col in enumerate([col1, col2]):
        x = 0.5 + col_idx * 6.3
        y = 1.7
        for i, label in enumerate(col):
            numero = str(col_idx * len(col1) + i + 1).zfill(2)
            add_ellipse(slide, x, y, 0.5, 0.5, CARD_BG)
            add_rect(slide, x, y, 0.5, 0.5, fill_color=None, line_color=CARD_BORDER, radius=0.5)
            add_text(slide, x, y, 0.5, 0.5, numero, font=FONT_HEAD, size=14, bold=True,
                      color=ACCENT, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
            add_text(slide, x + 0.75, y, 5.0, 0.5, label, size=16, color=WHITE,
                      anchor=MSO_ANCHOR.MIDDLE)
            y += 0.85

    add_footer_brand(slide)
    return slide


# =========================================================
# SLIDE: VISÃO EXECUTIVA GERAL
# =========================================================
def build_executive_overview_slide(prs, titulo: str, cards: List[Dict], insights: List[Dict]):
    slide = new_slide(prs)
    add_section_title(slide, "Visão Executiva", titulo)

    card_w, card_h, gap = 3.91, 1.6, 0.3
    for i, c in enumerate(cards):
        col, row = i % 3, i // 3
        x = 0.5 + col * (card_w + gap)
        y = 1.5 + row * (card_h + gap)
        add_kpi_card(slide, x, y, card_w, card_h, c["label"], c["value"], c["delta"],
                      c["trend"], c["status"])

    add_insight_panel(slide, 0.5, 5.25, 12.33, 1.55, "Pontos de Atenção do Mês", insights)
    add_footer_brand(slide)
    return slide


# =========================================================
# SLIDE: RESUMO DE MÓDULO (genérico — Vendas, Compras, Financeiro, etc.)
# =========================================================
def build_module_summary_slide(prs, modulo: Dict[str, Any]):
    """
    modulo: {
        "nome": "Vendas",
        "kicker": "Resumo Executivo",
        "periodo_pill": "Ago/2026",
        "kpis": [ {label,value,delta,trend,status}, ... ]  (até 3 cabem na coluna),
        "chart": {"type": "line"|"bar", "title", "categories", "series": [{"name","values","color"}]},
        "insight_top": {"kicker","items"} | None,
        "insight_bottom": {"kicker","items"} | None,
    }
    """
    slide = new_slide(prs)
    add_section_title(slide, modulo.get("kicker", "Resumo Executivo"), modulo["nome"])
    if modulo.get("periodo_pill"):
        add_pill(slide, 9.9, 0.5, modulo["periodo_pill"])

    kpis = modulo["kpis"]
    MAX_KPIS = 6  # acima disso, o cartão fica ilegível — nunca deveria chegar aqui
    if len(kpis) > MAX_KPIS:
        log.warning(
            f"Módulo '{modulo['nome']}' tem {len(kpis)} KPIs — mostrando só os "
            f"primeiros {MAX_KPIS}. Considere dividir em uma página de detalhe."
        )
        kpis = kpis[:MAX_KPIS]

    # Layout dinâmico: a coluna de KPIs vai de y=1.5 até pouco antes do
    # insight_bottom (y=5.7) — em vez de um tamanho de cartão fixo que corta
    # silenciosamente o 4º KPI (bug real encontrado em produção), calculamos
    # a altura de cada cartão a partir de quantos KPIs o módulo realmente tem.
    GAP = 0.15
    AREA_DISPONIVEL = 4.05  # de y=1.5 a y=5.55
    n = max(len(kpis), 1)
    card_h = min(1.25, (AREA_DISPONIVEL - GAP * (n - 1)) / n)
    step = card_h + GAP

    # Espaço real disponível pro texto do valor dentro do cartão (ver add_kpi_card:
    # label_h=0.24, delta_h=0.24, paddings=0.20 fixos, o resto é pro valor).
    value_h = card_h - 0.24 - 0.24 - 0.20
    if value_h >= 0.5:
        value_font_size = 26
    elif value_h >= 0.35:
        value_font_size = 20
    elif value_h >= 0.22:
        value_font_size = 15
    else:
        value_font_size = 12

    kpi_y = 1.5
    for kpi in kpis:
        add_kpi_card(slide, 0.5, kpi_y, 3.6, card_h, kpi["label"], kpi["value"],
                      kpi["delta"], kpi["trend"], kpi["status"], value_font_size=value_font_size)
        kpi_y += step

    chart = modulo.get("chart")
    if chart:
        if chart["type"] == "line":
            serie = chart["series"][0]
            add_line_chart(slide, 4.4, 1.5, 7.93, 2.9, chart["title"], chart["categories"],
                            serie["name"], serie["values"], color=serie.get("color"))
        else:
            series_tuples = [(s["name"], s["values"], s["color"]) for s in chart["series"]]
            add_bar_chart(slide, 4.4, 1.5, 7.93, 2.9, chart["title"], chart["categories"],
                          series_tuples, show_legend=len(series_tuples) > 1)

    if modulo.get("insight_top"):
        it = modulo["insight_top"]
        add_insight_panel(slide, 4.4, 4.55, 7.93, 1.0, it["kicker"], it["items"])
    if modulo.get("insight_bottom"):
        ib = modulo["insight_bottom"]
        add_insight_panel(slide, 0.5, 5.7, 11.83, 1.1, ib["kicker"], ib["items"])

    add_footer_brand(slide)
    return slide


# =========================================================
# SLIDE: QUALIDADE DOS DADOS
# =========================================================
def build_data_quality_slide(prs, periodo_pill: str, stat_cards: List[Dict], issues: List[Dict]):
    """
    issues: [{"title","desc","total","done","pct"}]
    """
    slide = new_slide(prs)
    add_section_title(slide, "Transparência", "Qualidade dos Dados")
    if periodo_pill:
        add_pill(slide, 9.9, 0.5, periodo_pill)

    card_w = 3.91
    for i, c in enumerate(stat_cards[:3]):
        x = 0.5 + i * (card_w + 0.3)
        add_kpi_card(slide, x, 1.5, card_w, 1.0, c["label"], c["value"], c["delta"],
                      c["trend"], c["status"])

    ry = 2.75
    row_h = 0.98
    for issue in issues:
        add_rect(slide, 0.5, ry, 12.33, row_h - 0.1, fill_color=CARD_BG,
                  line_color=CARD_BORDER, radius=0.06)
        add_text(slide, 0.75, ry + 0.1, 5.3, 0.32, issue["title"], size=12.5, bold=True, color=WHITE)
        add_text(slide, 0.75, ry + 0.42, 5.3, 0.4, issue["desc"], size=9.5, color=TEXT_MUTED,
                  line_spacing=1.1)

        bar_x, bar_w, bar_y = 6.3, 4.55, ry + 0.32
        add_rect(slide, bar_x, bar_y, bar_w, 0.2, fill_color=CARD_BORDER, radius=0.5)
        pct = issue["pct"]
        fill_color = GREEN if pct >= 90 else (ACCENT if pct >= 40 else RED)
        fill_w = max(bar_w * (pct / 100), 0.05)
        add_rect(slide, bar_x, bar_y, fill_w, 0.2, fill_color=fill_color, radius=0.5)

        add_text(slide, bar_x, ry + 0.08, 3.0, 0.24,
                  f"{issue['done']} de {issue['total']} corrigidos", size=10, bold=True, color=TEXT_BODY)
        add_text(slide, bar_x + bar_w - 0.7, ry + 0.08, 0.7, 0.24, f"{pct}%", size=10,
                  bold=True, color=fill_color, align=PP_ALIGN.RIGHT)
        restam = issue["total"] - issue["done"]
        add_text(slide, bar_x, bar_y + 0.26, bar_w, 0.22,
                  "concluído" if restam == 0 else f"{restam} pendentes",
                  size=9.5, color=(GREEN if restam == 0 else TEXT_MUTED), align=PP_ALIGN.RIGHT)
        ry += row_h

    add_footer_brand(slide)
    return slide


# =========================================================
# SLIDE: PROPOSTAS PARA O PRÓXIMO CICLO (fechamento)
# =========================================================
def build_next_cycle_slide(prs, config: Dict[str, Any]):
    slide = new_slide(prs, motif=False)
    add_ellipse(slide, 10.2, 4.6, 4.5, 4.5, "0B1B2E")

    add_text(slide, 0.5, 0.5, 8, 0.3, config.get("kicker", "PRÓXIMO CICLO"), size=12,
              bold=True, color=ACCENT, spacing=1.5)
    add_text(slide, 0.5, 0.8, 10, 0.7, config["titulo"], font=FONT_HEAD, size=28,
              bold=True, color=WHITE)
    if config.get("periodo_pill"):
        add_pill(slide, 10.8, 0.55, config["periodo_pill"])

    y = 1.85
    for i, item in enumerate(config["items"]):
        add_ellipse(slide, 0.5, y, 0.5, 0.5, ACCENT)
        add_text(slide, 0.5, y, 0.5, 0.5, str(i + 1), font=FONT_HEAD, size=16, bold=True,
                  color=BG, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        add_text(slide, 1.25, y - 0.03, 10.9, 0.4, item["titulo"], size=16, bold=True, color=WHITE)
        add_text(slide, 1.25, y + 0.36, 10.9, 0.6, item["desc"], size=12.5, color=SECONDARY,
                  line_spacing=1.15)
        y += 1.35

    if config.get("nota_rodape"):
        add_text(slide, 0.5, 6.75, 11.3, 0.35, config["nota_rodape"], size=10, italic=True,
                  color=TEXT_MUTED)

    add_footer_brand(slide)
    return slide


# =========================================================
# ORQUESTRADOR PRINCIPAL
# =========================================================
def build_report(data: Dict[str, Any], output_path: str) -> str:
    """
    Monta o relatório completo a partir do dict de dados e salva em output_path.

    Ver o dict de exemplo em `if __name__ == "__main__"` para o formato
    esperado de cada chave.
    """
    prs = _new_presentation()

    build_cover_slide(prs, data["meta"])
    build_summary_slide(prs, data["sumario"])

    ve = data.get("visao_executiva")
    if ve:
        build_executive_overview_slide(prs, ve["titulo"], ve["cards"], ve["insights"])

    for modulo in data.get("modulos", []):
        build_module_summary_slide(prs, modulo)

    qd = data.get("qualidade_dados")
    if qd:
        build_data_quality_slide(prs, qd.get("periodo_pill", ""), qd["stat_cards"], qd["issues"])

    pc = data.get("proximo_ciclo")
    if pc:
        build_next_cycle_slide(prs, pc)

    prs.save(output_path)
    log.info(f"✅ Relatório salvo em {output_path} ({len(prs.slides)} slides)")
    return output_path
