"""
pptx_components.py — Biblioteca de componentes visuais para o relatório executivo.

Este módulo NÃO sabe nada sobre KPIs, Power BI ou dados de negócio — ele só
sabe desenhar. A ideia é a mesma dos Adapters (core/adapters/): uma camada
de baixo nível, testável isoladamente, que o pptx_builder.py orquestra.

Paleta e proporções replicam exatamente o protótipo de design aprovado
(dark mode, fundo #020515) — qualquer ajuste de cor/fonte feito aqui se
propaga para todos os slides automaticamente.
"""
from __future__ import annotations
from typing import Optional, Sequence

from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.chart import XL_CHART_TYPE, XL_MARKER_STYLE, XL_LEGEND_POSITION
from pptx.chart.data import CategoryChartData
from pptx.oxml.ns import qn

# =========================================================
# PALETA (dark mode — igual ao protótipo aprovado)
# =========================================================
BG = "020515"
CARD_BG = "0F2036"
CARD_BORDER = "1C3752"
PILL_BG = "132A44"
MOTIF_COLOR = "0B1B2E"  # tom decorativo sutil (mais claro que BG, mais escuro que CARD_BG)

WHITE = "FFFFFF"
TEXT_BODY = "C9D6E3"
TEXT_MUTED = "7E93A8"

SECONDARY = "9FC2DA"
ACCENT = "E0A63C"
CHART_BLUE = "6FA8DC"

GREEN = "6FBF8B"
AMBER = ACCENT
RED = "E2867A"

FONT_HEAD = "Cambria"
FONT_BODY = "Calibri"

SLIDE_W = 13.333
SLIDE_H = 7.5


def status_color(status: str) -> str:
    return {"ok": GREEN, "alerta": AMBER}.get(status, RED)


def rgb(hex_color: str) -> RGBColor:
    return RGBColor.from_string(hex_color)


def _set_char_spacing(run, points: float):
    """
    Letter-spacing (tracking). python-pptx não expõe isso na API pública —
    precisa escrever o atributo 'spc' (centésimos de ponto) direto no XML.
    """
    rPr = run._r.get_or_add_rPr()
    rPr.set("spc", str(int(points * 100)))


# =========================================================
# FORMAS BÁSICAS
# =========================================================

def new_slide(prs, motif: bool = True):
    """Cria um slide em branco com fundo escuro e o motivo decorativo padrão."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = rgb(BG)
    if motif:
        add_ellipse(slide, SLIDE_W - 0.7, -1.3, 3.0, 3.0, MOTIF_COLOR)
    return slide


def add_rect(
    slide, x, y, w, h,
    fill_color: Optional[str] = None,
    line_color: Optional[str] = None,
    line_width_pt: float = 0.5,
    radius: Optional[float] = 0.08,
    shape_type=MSO_SHAPE.ROUNDED_RECTANGLE,
):
    shape = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.shadow.inherit = False
    if fill_color:
        shape.fill.solid()
        shape.fill.fore_color.rgb = rgb(fill_color)
    else:
        shape.fill.background()
    if line_color:
        shape.line.color.rgb = rgb(line_color)
        shape.line.width = Pt(line_width_pt)
    else:
        shape.line.fill.background()
    if radius is not None and shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
        try:
            shape.adjustments[0] = radius
        except IndexError:
            pass
    return shape


def add_ellipse(slide, x, y, w, h, fill_color: str):
    shape = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.shadow.inherit = False
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(fill_color)
    shape.line.fill.background()
    return shape


def add_text(
    slide, x, y, w, h, text,
    font=FONT_BODY, size=12, bold=False, italic=False, color=WHITE,
    align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing: Optional[float] = None,
    line_spacing: Optional[float] = None,
):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    p = tf.paragraphs[0]
    p.alignment = align
    if line_spacing:
        p.line_spacing = line_spacing
    run = p.add_run()
    run.text = text
    run.font.name = font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = rgb(color)
    if spacing:
        _set_char_spacing(run, spacing)
    return box


def add_rich_text(
    slide, x, y, w, h, paragraphs: Sequence[Sequence[tuple]],
    default_font=FONT_BODY, default_size=12, align=PP_ALIGN.LEFT,
    anchor=MSO_ANCHOR.TOP, line_spacing: Optional[float] = None,
):
    """
    paragraphs: lista de parágrafos, cada parágrafo é uma lista de
    tuplas (texto, opções). Ex:
        [[("Bold lead ", {"bold": True}), ("resto do texto", {})]]
    """
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for i, runs in enumerate(paragraphs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if line_spacing:
            p.line_spacing = line_spacing
        for text, opts in runs:
            r = p.add_run()
            r.text = text
            r.font.name = opts.get("font", default_font)
            r.font.size = Pt(opts.get("size", default_size))
            r.font.bold = opts.get("bold", False)
            r.font.italic = opts.get("italic", False)
            r.font.color.rgb = rgb(opts.get("color", WHITE))
    return box


# =========================================================
# COMPONENTES DE NEGÓCIO (KPI card, insight panel, etc.)
# =========================================================

def add_kpi_card(slide, x, y, w, h, label: str, value: str, delta: str, trend: str, status: str,
                  value_font_size: int = 26):
    """
    trend: 'up' | 'down' | 'flat' — direção LITERAL do número (não do "bem/mal").
    status: 'ok' | 'alerta' | 'ruim' — define a cor (dot + seta), essa sim
            carrega o julgamento de "bom/ruim" para aquele KPI específico.

    O layout interno (label / valor / delta) é proporcional a `h` — importante
    porque módulos com 4+ KPIs geram cartões mais baixos (ver build_module_summary_slide),
    e espaçamentos fixos causavam sobreposição de texto em cartões pequenos.
    """
    add_rect(slide, x, y, w, h, fill_color=CARD_BG, line_color=CARD_BORDER, radius=0.06)
    color = status_color(status)
    add_ellipse(slide, x + w - 0.32, y + 0.14, 0.14, 0.14, color)

    label_h = 0.24
    delta_h = 0.24
    padding_top = 0.12
    padding_bottom = 0.08

    add_text(slide, x + 0.22, y + padding_top, w - 0.6, label_h, label.upper(),
             size=9.5, bold=True, color=TEXT_MUTED, spacing=1)

    value_top = y + padding_top + label_h
    value_h = max(h - padding_top - label_h - delta_h - padding_bottom, 0.2)
    add_text(slide, x + 0.2, value_top, w - 0.4, value_h, value,
             font=FONT_HEAD, size=value_font_size, bold=True, color=WHITE, anchor=MSO_ANCHOR.MIDDLE)

    delta_top = y + h - padding_bottom - delta_h
    arrow = {"up": "▲", "down": "▼"}.get(trend, "▬")
    add_rich_text(slide, x + 0.22, delta_top, w - 0.4, delta_h, [
        [(arrow + " ", {"bold": True, "color": color}), (delta, {"color": TEXT_MUTED})]
    ], default_size=11)


def add_insight_panel(slide, x, y, w, h, kicker: str, items: list[dict]):
    """items: lista de {'title': str, 'desc': str}."""
    add_rect(slide, x, y, w, h, fill_color=CARD_BG, line_color=CARD_BORDER, radius=0.06)
    add_text(slide, x + 0.3, y + 0.2, w - 0.6, 0.26, kicker.upper(),
              size=10, bold=True, color=ACCENT, spacing=1.2)
    row_h = (h - 0.55) / max(len(items), 1)
    for i, item in enumerate(items):
        iy = y + 0.5 + i * row_h
        add_ellipse(slide, x + 0.3, iy + 0.05, 0.09, 0.09, ACCENT)
        add_rich_text(slide, x + 0.55, iy, w - 0.9, row_h - 0.1, [[
            (item["title"] + "  ", {"bold": True, "color": WHITE}),
            (item["desc"], {"color": TEXT_BODY}),
        ]], default_size=12, line_spacing=1.15)


def add_section_title(slide, kicker: str, title: str):
    add_text(slide, 0.5, 0.4, 9, 0.28, kicker.upper(), size=11, bold=True, color=ACCENT, spacing=1.5)
    add_text(slide, 0.5, 0.66, 9.5, 0.6, title, font=FONT_HEAD, size=28, bold=True, color=WHITE)


def add_pill(slide, x, y, text: str):
    add_rect(slide, x, y, 1.35, 0.32, fill_color=PILL_BG, line_color=CARD_BORDER, radius=0.5)
    add_text(slide, x, y, 1.35, 0.32, text, size=10, bold=True, color=WHITE,
              align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


def add_footer_brand(slide, nome_consultoria: str = "NOME DA CONSULTORIA BI"):
    add_ellipse(slide, 11.55, 7.05, 0.28, 0.28, ACCENT)
    add_text(slide, 11.55, 7.05, 0.28, 0.28, "C", font=FONT_HEAD, size=12, bold=True,
              color=BG, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    add_text(slide, 9.3, 7.08, 2.15, 0.24, nome_consultoria, size=7.5, color=TEXT_MUTED,
              align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, spacing=0.5)


def add_rank_list(slide, x, y, w, title: str, rows: Sequence[tuple], positive_color=GREEN):
    """rows: lista de (nome, valor_formatado)."""
    add_text(slide, x, y, w, 0.28, title.upper(), size=10, bold=True, color=TEXT_MUTED, spacing=1)
    ry = y + 0.4
    for i, (nome, valor) in enumerate(rows):
        if i % 2 == 1:
            add_rect(slide, x, ry, w, 0.5, fill_color=CARD_BG, line_color=None, radius=0)
        add_text(slide, x + 0.15, ry, 0.35, 0.5, str(i + 1), font=FONT_HEAD, size=13,
                  bold=True, color=ACCENT, anchor=MSO_ANCHOR.MIDDLE)
        add_text(slide, x + 0.6, ry, w - 2.0, 0.5, nome, size=12, color=WHITE, anchor=MSO_ANCHOR.MIDDLE)
        add_text(slide, x + w - 1.4, ry, 1.25, 0.5, valor, size=12, bold=True, color=positive_color,
                  align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
        ry += 0.5


def add_dark_table(slide, x, y, w, h, header: Sequence[str], rows: Sequence[Sequence[str]]):
    n_rows = len(rows) + 1
    n_cols = len(header)
    graphic_frame = slide.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w), Inches(h))
    table = graphic_frame.table

    # Remove o "table style" padrão do PowerPoint (bandas azuis) — vamos colorir manualmente.
    tbl = table._tbl
    tbl[0].getparent().remove(tbl[0])  # remove <a:tblPr> com o estilo herdado, se existir
    from pptx.oxml.ns import nsmap
    from lxml import etree
    tblPr = etree.SubElement(tbl, qn('a:tblPr'))
    tblPr.set('firstRow', '0')
    tblPr.set('bandRow', '0')

    for c, h_text in enumerate(header):
        cell = table.cell(0, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = rgb(PILL_BG)
        cell.margin_left = cell.margin_right = Inches(0.08)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        run = p.add_run()
        run.text = h_text
        run.font.bold = True
        run.font.size = Pt(11)
        run.font.color.rgb = rgb(WHITE)
        run.font.name = FONT_BODY

    for r, row in enumerate(rows, start=1):
        bg = CARD_BG if r % 2 == 1 else BG
        for c, val in enumerate(row):
            cell = table.cell(r, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(bg)
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            run = p.add_run()
            run.text = str(val)
            run.font.size = Pt(11)
            run.font.color.rgb = rgb(TEXT_BODY)
            run.font.name = FONT_BODY

    return table


# =========================================================
# GRÁFICOS NATIVOS
# =========================================================

def _style_axes(chart):
    cat_ax = chart.category_axis
    cat_ax.tick_labels.font.size = Pt(10)
    cat_ax.tick_labels.font.color.rgb = rgb(TEXT_MUTED)
    cat_ax.tick_labels.font.name = FONT_BODY
    cat_ax.format.line.color.rgb = rgb(CARD_BORDER)
    cat_ax.has_major_gridlines = False

    val_ax = chart.value_axis
    val_ax.tick_labels.font.size = Pt(10)
    val_ax.tick_labels.font.color.rgb = rgb(TEXT_MUTED)
    val_ax.tick_labels.font.name = FONT_BODY
    val_ax.format.line.fill.background()
    val_ax.has_major_gridlines = True
    val_ax.major_gridlines.format.line.color.rgb = rgb(CARD_BORDER)
    val_ax.major_gridlines.format.line.width = Pt(0.75)
    # Eixo sempre começando em zero — evita gráfico de barras/linha enganoso
    # (diferença visual exagerada quando os valores são próximos entre si).
    val_ax.minimum_scale = 0


def _style_title(chart, title: str):
    chart.has_title = True
    chart.chart_title.text_frame.text = title
    run = chart.chart_title.text_frame.paragraphs[0].runs[0]
    run.font.size = Pt(13)
    run.font.color.rgb = rgb(WHITE)
    run.font.name = FONT_BODY
    run.font.bold = False


def add_line_chart(slide, x, y, w, h, title: str, categories: Sequence[str],
                    series_name: str, values: Sequence[float], color=CHART_BLUE):
    chart_data = CategoryChartData()
    chart_data.categories = categories
    chart_data.add_series(series_name, values)

    gframe = slide.shapes.add_chart(
        XL_CHART_TYPE.LINE_MARKERS, Inches(x), Inches(y), Inches(w), Inches(h), chart_data
    )
    chart = gframe.chart
    chart.has_legend = False
    _style_title(chart, title)

    series = chart.plots[0].series[0]
    series.format.line.color.rgb = rgb(color)
    series.format.line.width = Pt(2.25)
    series.smooth = False
    series.marker.style = XL_MARKER_STYLE.CIRCLE
    series.marker.size = 6
    series.marker.format.fill.solid()
    series.marker.format.fill.fore_color.rgb = rgb(color)
    series.marker.format.line.fill.background()

    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.font.size = Pt(9)
    plot.data_labels.font.color.rgb = rgb(TEXT_BODY)
    plot.data_labels.number_format = "#,##0"
    plot.data_labels.number_format_is_linked = False

    _style_axes(chart)
    return chart


def add_bar_chart(slide, x, y, w, h, title: str, categories: Sequence[str],
                   series: Sequence[tuple], show_legend: bool = False):
    """
    series: lista de (nome_serie, valores, cor_hex). Suporta 1+ séries
    (para o caso "Receita vs Despesas" lado a lado).
    """
    chart_data = CategoryChartData()
    chart_data.categories = categories
    for nome, valores, _cor in series:
        chart_data.add_series(nome, valores)

    gframe = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), chart_data
    )
    chart = gframe.chart
    _style_title(chart, title)

    chart.has_legend = show_legend
    if show_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(10)
        chart.legend.font.color.rgb = rgb(TEXT_MUTED)
        chart.legend.font.name = FONT_BODY

    plot = chart.plots[0]
    plot.gap_width = 60
    plot.overlap = -10  # negativo = barras lado a lado; sem isso, LibreOffice empilha
    plot.has_data_labels = not show_legend  # com 2 séries, rótulo polui — só mostra com 1 série
    if plot.has_data_labels:
        plot.data_labels.font.size = Pt(9)
        plot.data_labels.font.color.rgb = rgb(TEXT_BODY)
        plot.data_labels.number_format = "#,##0"
        plot.data_labels.number_format_is_linked = False

    for i, (_nome, _valores, cor) in enumerate(series):
        s = plot.series[i]
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = rgb(cor)
        s.format.line.fill.background()

    _style_axes(chart)
    return chart
