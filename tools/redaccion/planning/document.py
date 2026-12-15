"""Exporta la planificación como una tabla Gantt editable en la plantilla."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil
from pathlib import Path
from typing import TYPE_CHECKING, Callable
from xml.etree import ElementTree

from budget_reports import report_output_format
from tools._shared.document_layout import (
    TABLE_ALTERNATE_BACKGROUND,
    TABLE_BORDER_COLOR,
    add_odt_blue_table_cells,
    add_odt_blue_table_headers,
    add_odt_narrative_styles,
    pdf_blue_table_style,
)
from tools._shared.scheduling import PlanActivity, PlanParams, activity_segments, merge_date_ranges

if TYPE_CHECKING:
    from budget_reports import ReportSettings


GANTT_PALETTE = (
    "#1f77b4", "#e4572e", "#29a19c", "#f3a712", "#7b5ea7",
    "#2e86ab", "#c03221", "#5c946e", "#a23b72", "#3d5a80",
)
_MAX_TIMELINE_PERIODS = 24
GRID_COLOR = "#D5DDEA"


@dataclass(frozen=True)
class _TimelinePeriod:
    start: date
    end: date


@dataclass(frozen=True)
class _ChartRow:
    chapter_index: int
    label: str
    details: str
    measurement: str
    start: date
    end: date
    is_chapter: bool
    active_ranges: tuple[tuple[date, date], ...] = ()

    def covers(self, period: _TimelinePeriod) -> bool:
        """Indica si el tramo del eje contiene actividad real."""
        return any(start <= period.end and end >= period.start
                   for start, end in (self.active_ranges or ((self.start, self.end),)))


def _dated_activities(activities: list[PlanActivity]) -> list[tuple[PlanActivity, date, date]]:
    """Conserva las actividades que ya tienen fechas calculadas."""
    return [
        (activity, activity.start_date, activity.end_date)
        for activity in activity_segments(activities)
        if activity.start_date is not None and activity.end_date is not None
    ]


def _timeline_periods(start: date, end: date, scale: int) -> list[_TimelinePeriod]:
    """Divide el calendario en tramos legibles, hasta un máximo de veinticuatro."""
    timeline_start = start - timedelta(days=start.weekday()) if scale == 7 else start
    total_days = (end - timeline_start).days + 1
    if scale == 7:
        weeks = ceil(total_days / 7)
        step = 7 * max(1, ceil(weeks / _MAX_TIMELINE_PERIODS))
    else:
        step = max(1, ceil(total_days / _MAX_TIMELINE_PERIODS))
    return [
        _TimelinePeriod(
            timeline_start + timedelta(days=offset),
            min(end, timeline_start + timedelta(days=offset + step - 1)),
        )
        for offset in range(0, total_days, step)
    ]


def _build_chart_rows(
    dated: list[tuple[PlanActivity, date, date]],
    plan: str,
    currency_formatter: Callable[[float], str],
) -> list[_ChartRow]:
    """Construye filas de capítulo y actividad en el orden de la planificación."""
    chapters: dict[str, list[tuple[PlanActivity, date, date]]] = {}
    for record in dated:
        chapters.setdefault(record[0].chapter, []).append(record)

    rows = []
    for chapter_index, records in enumerate(chapters.values()):
        first = records[0][0]
        start = min(record[1] for record in records)
        end = max(record[2] for record in records)
        chapter_duration = max(record[0].finish_offset for record in records) - min(
            record[0].start_offset for record in records
        )
        ranges = tuple(merge_date_ranges([(begin, finish) for _, begin, finish in records])) if any(
            activity.phase_name for activity, _, _ in records
        ) else ()
        rows.append(_ChartRow(
            chapter_index, f"{first.chapter} · {first.chapter_name}",
            f"{start:%d/%m/%Y} – {end:%d/%m/%Y} · {chapter_duration} días laborables",
            currency_formatter(sum(record[0].amount for record in records)),
            start, end, True, ranges,
        ))
        if plan == "Resumen":
            continue
        rows.extend(
            _ChartRow(
                chapter_index,
                f"{activity.id} · {activity.code}  "
                + (f"[{activity.phase_name}] " if activity.phase_name else "") + activity.summary
                + (" (toda la obra)" if activity.continuous else ""),
                f"{activity_start:%d/%m/%Y} – {activity_end:%d/%m/%Y} · "
                f"{activity.duration} días laborables",
                f"{_format_quantity(activity.quantity)} {activity.unit}".strip(),
                activity_start, activity_end, False,
            )
            for activity, activity_start, activity_end in records
        )
    return rows


def _format_quantity(value: float) -> str:
    """Formatea una medición con separadores decimales españoles."""
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _describe_duration(
    dated: list[tuple[PlanActivity, date, date]],
) -> str:
    """Resume el plazo total calculado."""
    start = min(record[1] for record in dated)
    end = max(record[2] for record in dated)
    working_days = max(activity.finish_offset for activity, _, _ in dated)
    natural_days = (end - start).days + 1
    return (
        f"La duración total calculada es de {working_days} días laborables "
        f"({natural_days} días naturales), desde {start:%d/%m/%Y} hasta {end:%d/%m/%Y}."
    )


def _light_color(color: str) -> str:
    """Aclara el color de capítulo para distinguir sus celdas descriptivas."""
    values = [int(color[index:index + 2], 16) for index in (1, 3, 5)]
    return "#" + "".join(f"{round(value * 0.18 + 255 * 0.82):02X}" for value in values)


def _bar_color(color: str, is_chapter: bool) -> str:
    """Usa el color pleno en capítulos y un tono más suave en sus partidas."""
    if is_chapter:
        return color
    values = [int(color[index:index + 2], 16) for index in (1, 3, 5)]
    return "#" + "".join(f"{round(value * 0.6 + 255 * 0.4):02X}" for value in values)


def _write_odt_chart(document, rows: list[_ChartRow], periods: list[_TimelinePeriod]) -> None:
    """Añade al ODT una tabla editable con barras temporales coloreadas."""
    from odt_reports import _tag

    content_width = document.layout.content_width
    add_odt_blue_table_cells(document, "Planning")
    add_odt_blue_table_headers(document, "Planning", centered=True)

    def add_cell_style(name: str, background: str, padding: str = "1pt", **borders: str) -> str:
        """Crea un estilo ODF de celda con fondo y bordes de cuadrícula."""
        if any(style.get(_tag("style:name")) == name for style in document.automatic_styles):
            return name
        style = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
            _tag("style:name"): name,
            _tag("style:family"): "table-cell",
        })
        properties = {
            _tag("fo:background-color"): background,
            _tag("fo:border"): f"0.5pt solid {TABLE_BORDER_COLOR}",
            _tag("fo:padding"): padding,
            _tag("style:vertical-align"): "middle",
        }
        for side, border in borders.items():
            properties[_tag(f"fo:border-{side}")] = border
        ElementTree.SubElement(style, _tag("style:table-cell-properties"), properties)
        return name

    for index, color in enumerate(GANTT_PALETTE):
        add_cell_style(f"PlanningChapter{index}", _light_color(color))
    backgrounds = {
        "PlanningRowBlue": TABLE_ALTERNATE_BACKGROUND, "PlanningRowWhite": "#FFFFFF",
    }
    for name, background in backgrounds.items():
        add_cell_style(name, background)
    bar_text = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
        _tag("style:name"): "PlanningBarText", _tag("style:family"): "paragraph",
        _tag("style:parent-style-name"): "TableText",
    })
    ElementTree.SubElement(bar_text, _tag("style:paragraph-properties"), {
        _tag("fo:margin"): "0pt", _tag("fo:line-height"): "100%",
    })
    ElementTree.SubElement(bar_text, _tag("style:text-properties"), {_tag("fo:font-size"): "1pt"})
    for name, parent in (("PlanningText", "TableText"), ("PlanningTextBold", "TableHeader")):
        compact = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
            _tag("style:name"): name, _tag("style:family"): "paragraph",
            _tag("style:parent-style-name"): parent,
        })
        ElementTree.SubElement(compact, _tag("style:paragraph-properties"), {
            _tag("fo:margin"): "0pt", _tag("fo:line-height"): "100%",
        })
        ElementTree.SubElement(compact, _tag("style:text-properties"), {_tag("fo:font-size"): "7pt"})

    def timeline_style(row_style: str, row: _ChartRow, index: int, is_bar: bool) -> tuple[str, str]:
        """Devuelve celda y párrafo del eje: barra continua o cuadrícula suave."""
        background = (
            _light_color(GANTT_PALETTE[row.chapter_index % len(GANTT_PALETTE)])
            if row.is_chapter else backgrounds[row_style]
        )
        key = f"{index}{'C' if row.is_chapter else 'A'}{background[1:]}"
        if not is_bar:
            return add_cell_style(
                f"PlanningGrid{key}", background, "0pt",
                left=f"0.25pt solid {GRID_COLOR}", right=f"0.25pt solid {GRID_COLOR}",
            ), "PlanningBarText"
        cell = add_cell_style(
            f"PlanningBar{key}", background, "0pt", left="none", right="none",
        )
        color = _bar_color(GANTT_PALETTE[index], row.is_chapter)
        paragraph_name = f"PlanningBarFill{color[1:]}{'C' if row.is_chapter else 'A'}"
        if not any(style.get(_tag("style:name")) == paragraph_name for style in document.automatic_styles):
            paragraph = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
                _tag("style:name"): paragraph_name, _tag("style:family"): "paragraph",
                _tag("style:parent-style-name"): "PlanningBarText",
            })
            ElementTree.SubElement(paragraph, _tag("style:paragraph-properties"), {
                _tag("fo:background-color"): color,
                _tag("fo:line-height"): "6pt" if row.is_chapter else "5pt",
            })
        return cell, paragraph_name

    axis_style = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
        _tag("style:name"): "PlanningAxis",
        _tag("style:family"): "paragraph",
        _tag("style:parent-style-name"): "PlanningHeaderCenter",
    })
    ElementTree.SubElement(axis_style, _tag("style:text-properties"), {
        _tag("fo:font-size"): "6pt",
    })
    ElementTree.SubElement(axis_style, _tag("style:paragraph-properties"), {
        _tag("fo:text-align"): "center",
    })

    table_name = "PlanningGantt"
    table_style = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
        _tag("style:name"): table_name,
        _tag("style:family"): "table",
    })
    ElementTree.SubElement(table_style, _tag("style:table-properties"), {
        _tag("style:width"): f"{content_width:.4f}pt",
        _tag("table:align"): "left",
        _tag("fo:margin-left"): "0pt",
    })
    table = ElementTree.SubElement(document.body, _tag("table:table"), {
        _tag("table:name"): table_name,
        _tag("table:style-name"): table_name,
    })
    width_ratios = [8.6, 1.8, *([1.0] * len(periods))]
    for index, ratio in enumerate(width_ratios):
        column_style_name = f"PlanningColumn{index}"
        column_style = ElementTree.SubElement(document.automatic_styles, _tag("style:style"), {
            _tag("style:name"): column_style_name,
            _tag("style:family"): "table-column",
        })
        ElementTree.SubElement(column_style, _tag("style:table-column-properties"), {
            _tag("style:column-width"): f"{content_width * ratio / sum(width_ratios):.4f}pt",
        })
        ElementTree.SubElement(table, _tag("table:table-column"), {
            _tag("table:style-name"): column_style_name,
        })

    header_rows = ElementTree.SubElement(table, _tag("table:table-header-rows"))
    header = ElementTree.SubElement(header_rows, _tag("table:table-row"))
    header_values = ["ACTIVIDAD / PERIODO", "MEDICIÓN / PEM"] + [
        period.start.strftime("%d/%m") for period in periods
    ]
    for index, value in enumerate(header_values):
        _append_odt_cell(
            header, value, "PlanningHeaderCell",
            "PlanningAxis" if index >= 2 else (
                "PlanningHeaderCenter" if index == 1 else "PlanningHeader"
            ),
        )

    for row_index, row in enumerate(rows):
        table_row = ElementTree.SubElement(table, _tag("table:table-row"))
        row_style = (
            f"PlanningChapter{row.chapter_index % len(GANTT_PALETTE)}"
            if row.is_chapter else ("PlanningRowBlue" if row_index % 2 == 0 else "PlanningRowWhite")
        )
        label = f"{row.label}\n{row.details}"
        _append_odt_cell(table_row, label, row_style, "PlanningTextBold" if row.is_chapter else "PlanningText")
        _append_odt_cell(
            table_row, row.measurement, row_style,
            "PlanningTextBold" if row.is_chapter else "PlanningText",
        )
        for period in periods:
            index = row.chapter_index % len(GANTT_PALETTE)
            _append_odt_cell(
                table_row, "", *timeline_style(row_style, row, index, row.covers(period)),
            )


def _append_odt_cell(parent, value: str, cell_style: str, paragraph_style: str) -> None:
    """Añade una celda ODF y sus saltos de línea como contenido editable."""
    from odt_reports import _tag

    cell = ElementTree.SubElement(parent, _tag("table:table-cell"), {
        _tag("table:style-name"): cell_style,
        _tag("office:value-type"): "string",
    })
    paragraph = ElementTree.SubElement(cell, _tag("text:p"), {
        _tag("text:style-name"): paragraph_style,
    })
    lines = value.split("\n")
    paragraph.text = lines[0]
    for line in lines[1:]:
        ElementTree.SubElement(paragraph, _tag("text:line-break")).tail = line


def _pdf_chart_table(layout, rows: list[_ChartRow], periods: list[_TimelinePeriod]):
    """Crea una tabla PDF vectorial con las barras y etiquetas del calendario."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Table, TableStyle

    content_width = layout.content_width

    header_style = ParagraphStyle(
        "planning-header", parent=layout.bold, fontSize=7, leading=8,
        textColor=colors.white,
    )
    axis_style = ParagraphStyle(
        "planning-axis", parent=header_style, fontSize=6, leading=7, alignment=TA_CENTER,
    )
    data = [[
        layout.text("ACTIVIDAD / PERIODO", header_style, role="table_header"),
        layout.text("MEDICIÓN / PEM", header_style, role="table_header"),
        *[layout.text(period.start.strftime("%d/%m"), axis_style, role="table_header") for period in periods],
    ]]
    for row in rows:
        style = layout.bold if row.is_chapter else layout.normal
        data.append([
            layout.text(f"{row.label}\n{row.details}", style, role="emphasis" if row.is_chapter else "table"),
            layout.text(row.measurement, style, role="emphasis" if row.is_chapter else "table"),
            *["" for _ in periods],
        ])

    fixed_widths = [content_width * 8.6 / (10.4 + len(periods)),
                    content_width * 1.8 / (10.4 + len(periods))]
    period_width = (content_width - sum(fixed_widths)) / len(periods)
    table = Table(
        data, colWidths=[*fixed_widths, *([period_width] * len(periods))],
        repeatRows=1, splitByRow=1, hAlign="LEFT",
    )
    styles = pdf_blue_table_style()
    styles.extend([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (2, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ])
    for row_index, row in enumerate(rows, start=1):
        color = GANTT_PALETTE[row.chapter_index % len(GANTT_PALETTE)]
        bar_color = colors.HexColor(_bar_color(color, row.is_chapter))
        background = colors.HexColor(
            _light_color(color) if row.is_chapter
            else TABLE_ALTERNATE_BACKGROUND if row_index % 2 else "#FFFFFF"
        )
        if row.is_chapter:
            styles.append(("BACKGROUND", (0, row_index), (1, row_index), colors.HexColor(_light_color(color))))
        for period_index, period in enumerate(periods):
            if row.covers(period):
                column = period_index + 2
                cell = ((column, row_index), (column, row_index))
                styles.extend((
                    ("BACKGROUND", *cell, bar_color),
                    ("LINEBEFORE", *cell, 0.5, bar_color),
                    ("LINEAFTER", *cell, 0.5, bar_color),
                    ("LINEABOVE", *cell, 6 if row.is_chapter else 8, background, 0),
                    ("LINEBELOW", *cell, 6 if row.is_chapter else 8, background, 0),
                ))
            else:
                styles.append((
                    "LINEBEFORE", (period_index + 2, row_index), (period_index + 2, row_index),
                    0.25, colors.HexColor(GRID_COLOR),
                ))
    table.setStyle(TableStyle(styles))
    return table


def write_planning_report(
    activities: list[PlanActivity],
    params: PlanParams,
    target: Path,
    settings: ReportSettings,
    project_title: str,
    currency_formatter: Callable[[float], str],
    annex_title: str | None = None,
) -> None:
    """Guarda el Gantt editable en ODT o PDF con la plantilla de informes."""
    from report_layout import ReportLayout

    dated = _dated_activities(activities)
    if not dated:
        raise ValueError("No hay actividades con fechas calculadas para guardar la planificación.")
    rows = _build_chart_rows(dated, params.plan, currency_formatter)
    periods = _timeline_periods(
        min(record[1] for record in dated),
        max(record[2] for record in dated),
        params.scale,
    )
    description = _describe_duration(dated)
    title = "PLAN DE TRABAJO"
    footer_title = annex_title or title

    output_format = report_output_format(target, settings.output_format)
    if output_format == "odt":
        from odt_reports import _new_report

        document = _new_report(
            title, project_title, settings, repeat_titles=False,
            footer_title=footer_title, landscape=True, template_title=project_title, paper_size="A3",
        )
        add_odt_narrative_styles(document, "Planning", heading_levels=0)
        document.table_caption(
            "Calendario de actividades (diagrama de Gantt)",
            body="PlanningBody", include_reference=False,
        )
        _write_odt_chart(document, rows, periods)
        document.paragraph("", "PlanningBody")
        document.paragraph(description, "PlanningBody")
        document.append_signature(settings)
        document.write(target)
        return

    from reportlab.platypus import SimpleDocTemplate, Spacer
    from reportlab.platypus.doctemplate import LayoutError
    from report_layout import LEFT_MARGIN, RIGHT_MARGIN

    layout = ReportLayout(
        text_styles=settings.text_styles,
        template_path=settings.template_path,
        logo_path=settings.master_logo_path,
        expediente=settings.expediente, repeat_titles=False,
        footer_title=footer_title, landscape=True, paper_size="A3",
    )
    top_margin = layout.top_margin("", "")
    bottom_margin = layout.bottom_margin()
    document = SimpleDocTemplate(
        str(target), pagesize=layout.page_size, leftMargin=LEFT_MARGIN, rightMargin=RIGHT_MARGIN,
        topMargin=top_margin, bottomMargin=bottom_margin, title=title, author=settings.document_author,
    )
    try:
        story = []
        layout.table_caption(story, "Calendario de actividades (diagrama de Gantt)", include_reference=False)
        story.append(_pdf_chart_table(layout, rows, periods))
        story.extend((Spacer(1, 12), layout.text(description), *layout.signature_block(settings)))
        document.build(
            story,
            onFirstPage=lambda canvas, doc: layout.header(canvas, doc, title, project_title),
            onLaterPages=lambda canvas, doc: layout.header(canvas, doc, title, project_title),
        )
    except LayoutError as exc:
        raise ValueError(f"La planificación no cabe en la plantilla seleccionada: {exc}") from exc
