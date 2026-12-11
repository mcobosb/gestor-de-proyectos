"""Utilidades para exportar hojas de cálculo editables en formato ODS."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


ODS_MIMETYPE = "application/vnd.oasis.opendocument.spreadsheet"


@dataclass(frozen=True)
class _Formula:
    """Fórmula OpenFormula y valor calculado para lectores sin recálculo."""

    expression: str
    value: float


def economic_detail_sheet(groups, component_provider=None, kind_provider=None) -> dict:
    """Prepara el desglose de mediciones y, opcionalmente, sus recursos."""
    from budget_core import format_chapter_code

    rows = []
    kinds = []

    def add(kind, *values):
        """Añade una fila y devuelve su número de hoja."""
        rows.append(list(values) + [None] * (14 - len(values)))
        kinds.append(kind)
        return len(rows)

    def formula(expression, value):
        """Conserva el resultado inicial junto con la fórmula editable."""
        return _Formula(f"of:={expression}", float(value))

    def rounded(value):
        """Aplica el redondeo comercial de los importes del presupuesto."""
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def sum_cells(column, row_numbers):
        """Suma exclusivamente las filas indicadas, sin incluir subtotales."""
        return "+".join(f"[.{column}{number}]" for number in row_numbers) or "0"

    name = "Descompuestos" if component_provider else "Mediciones"
    add("title", name)
    add("header", "Código", "Naturaleza", "Ud", "Resumen", "Comentario", "Uds",
        "Longitud", "Anchura", "Altura", "K", "Parcial", "Cantidad", "Precio", "Importe")
    chapter_totals = []
    for chapter_code, chapter_title, items in groups:
        chapter_row = add("chapter", format_chapter_code(chapter_code), "Capítulo", "", chapter_title)
        item_totals = []
        for item in items:
            item_row = add("item", item.code, "Partida", item.unit, item.summary)
            if item.text and item.text.strip() != item.summary.strip():
                add("description", None, None, None, item.text)

            component_rows = []
            component_amount = Decimal(0)
            if component_provider:
                for concept, quantity, price in component_provider(item):
                    kind = kind_provider(item, concept.code)
                    label = {"%": "%", "1": "Mano de obra", "2": "Maquinaria",
                             "3": "Material"}.get(kind, "Auxiliar")
                    amount = rounded(Decimal(str(quantity)) * Decimal(str(price)))
                    row_number = len(rows) + 1
                    add("component", concept.code, label, concept.unit, concept.summary,
                        None, None, None, None, None, None, None, quantity, price,
                        formula(f"ROUND([.L{row_number}]*[.M{row_number}];2)", amount))
                    component_rows.append(row_number)
                    component_amount += amount
                difference = Decimal(str(item.unit_price)) - component_amount
                if component_rows and difference:
                    row_number = add("adjustment", None, None, None, "Ajuste de precio unitario",
                                     None, None, None, None, None, None, None, None, None,
                                     float(difference))
                    component_rows.append(row_number)

            measurement_rows = []
            for line in item.measurement_lines:
                row_number = len(rows) + 1
                factors = [f"IF(ISBLANK([.{column}{row_number}]);1;[.{column}{row_number}])"
                           for column in "FGHI"]
                count = ";".join(f"[.{column}{row_number}]" for column in "FGHI")
                expression = (
                    f"IF(COUNT({count})=0;0;ROUND([.J{row_number}]*"
                    + "*".join(factors) + ";2))"
                )
                add("measurement", None, None, None, None, line.comment, line.units,
                    line.length, line.width, line.height, line.k, formula(expression, line.partial))
                measurement_rows.append(row_number)

            if measurement_rows:
                difference = Decimal(str(item.measurement)) - sum(
                    (Decimal(str(line.partial)) for line in item.measurement_lines), Decimal(0)
                )
                if difference:
                    adjustment = add("adjustment", None, None, None, None, "Ajuste de medición",
                                     None, None, None, None, None, float(difference))
                    measurement_rows.append(adjustment)
                quantity = formula(sum_cells("K", measurement_rows), item.measurement)
            else:
                quantity = item.measurement

            price = (formula(sum_cells("N", component_rows), item.unit_price)
                     if component_rows else item.unit_price)
            total_row = len(rows) + 1
            amount_expression = f"[.L{total_row}]*[.M{total_row}]"
            if item.round_import_total:
                amount_expression = f"ROUND({amount_expression};2)"
            add("total", None, None, None, None, None, None, None, None, None, None,
                item.code, quantity, price, formula(amount_expression, item.import_total))
            for column, value in ((11, item.measurement), (12, item.unit_price), (13, item.import_total)):
                letter = "LMN"[column - 11]
                rows[item_row - 1][column] = formula(f"[.{letter}{total_row}]", value)
            item_totals.append(total_row)

        chapter_amount = sum((Decimal(str(item.import_total)) for item in items), Decimal(0))
        total_row = add("total", None, None, None, None, None, None, None, None, None, None,
                        format_chapter_code(chapter_code), None, None,
                        formula(sum_cells("N", item_totals), chapter_amount))
        rows[chapter_row - 1][13] = formula(f"[.N{total_row}]", chapter_amount)
        chapter_totals.append(total_row)
    grand_total = sum((Decimal(str(item.import_total)) for _, _, items in groups for item in items), Decimal(0))
    add("total", None, None, None, "TOTAL", None, None, None, None, None, None, None, None,
        None, formula(sum_cells("N", chapter_totals), grand_total))
    return {"name": name, "rows": rows, "row_styles": kinds, "layout": "economic"}


def _write_economic_table(document, sheet_data) -> None:
    """Escribe una hoja económica con el diseño y las fórmulas del modelo."""
    from odf.number import Number, NumberStyle
    from odf.style import ParagraphProperties, Style, TableCellProperties, TableColumnProperties, TextProperties
    from odf.table import Table, TableCell, TableColumn, TableRow
    from odf.text import P

    if not getattr(document, "_economic_styles_created", False):
        for decimals in (2, 4):
            number = NumberStyle(name=f"EconomicNumber{decimals}")
            number.addElement(Number(decimalplaces=str(decimals), minintegerdigits="1", grouping="true"))
            document.automaticstyles.addElement(number)
        for kind in ("title", "header", "chapter", "item", "description", "component",
                     "measurement", "adjustment", "total"):
            for numeric in ("text", "number2", "number4"):
                name = f"Economic_{kind}_{numeric}"
                attributes = {"name": name, "family": "table-cell"}
                if numeric != "text":
                    attributes["datastylename"] = f"EconomicNumber{numeric[-1]}"
                style = Style(**attributes)
                background = "#99CCFF" if kind == "chapter" else "#FFFFFF"
                if numeric != "text" and kind in ("chapter", "item", "total"):
                    background = "#FFFFCC"
                style.addElement(TableCellProperties(backgroundcolor=background, padding="0.03in", wrapoption="wrap"))
                style.addElement(TextProperties(
                    fontfamily="Arial", fontsize="12pt" if kind == "title" else "8pt",
                    fontweight="bold" if kind in ("title", "header", "chapter", "total") else "normal",
                ))
                if numeric != "text":
                    style.addElement(ParagraphProperties(textalign="end"))
                document.automaticstyles.addElement(style)
        document._economic_styles_created = True

    widths = (3.2, 2.4, 1.0, 7.3, 3.2, 1.1, 1.8, 1.8, 1.8, 1.6, 2.1, 2.1, 2.1, 2.4)
    if not getattr(document, "_economic_widths_created", False):
        for index, width in enumerate(widths):
            style_name = f"EconomicWidth{index}"
            style = Style(name=style_name, family="table-column")
            style.addElement(TableColumnProperties(columnwidth=f"{width}cm"))
            document.automaticstyles.addElement(style)
        document._economic_widths_created = True
    table = Table(name=sheet_data["name"])
    document.spreadsheet.addElement(table)
    for index in range(len(widths)):
        table.addElement(TableColumn(stylename=f"EconomicWidth{index}"))
    for kind, values in zip(sheet_data["row_styles"], sheet_data["rows"]):
        row = TableRow()
        table.addElement(row)
        for index, value in enumerate(values):
            numeric = index >= 5 and (
                index != 10 or isinstance(value, (_Formula, int, float, Decimal))
            )
            precision = 4 if index in (5, 6, 7, 8, 9, 11) else 2
            style_name = f"Economic_{kind}_{'number' + str(precision) if numeric else 'text'}"
            cell = TableCell(stylename=style_name)
            if isinstance(value, _Formula):
                cell.setAttribute("formula", value.expression)
                cell.setAttribute("valuetype", "float")
                cell.setAttribute("value", str(value.value))
                cell.addElement(P(text=str(value.value)))
            elif isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
                cell.setAttribute("valuetype", "float")
                cell.setAttribute("value", str(value))
                cell.addElement(P(text=str(value)))
            elif value is not None:
                cell.setAttribute("valuetype", "string")
                cell.addElement(P(text=str(value)))
            row.addElement(cell)


def write_ods(target: Path, sheets: list[dict]) -> None:
    """Escribe hojas editables con agrupación y formato legible."""
    from odf.number import Number, NumberStyle
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.style import (
        ParagraphProperties, Style, TableCellProperties, TableColumnProperties, TextProperties,
    )
    from odf.table import CoveredTableCell, Table, TableCell, TableColumn, TableRow
    from odf.text import P

    document = OpenDocumentSpreadsheet()
    header_style = Style(name="ColumnHeading", family="table-cell")
    header_style.addElement(TableCellProperties(backgroundcolor="#1F4E78", padding="0.08in"))
    header_style.addElement(TextProperties(fontweight="bold", color="#FFFFFF"))
    document.automaticstyles.addElement(header_style)

    chapter_style = Style(name="ChapterHeading", family="table-cell")
    chapter_style.addElement(TableCellProperties(backgroundcolor="#DCE8F2", padding="0.08in"))
    chapter_style.addElement(TextProperties(fontweight="bold", color="#1F4E78"))
    document.automaticstyles.addElement(chapter_style)

    for name, color in (("DataEven", "#FFFFFF"), ("DataOdd", "#F2F6FA")):
        style = Style(name=name, family="table-cell")
        style.addElement(TableCellProperties(backgroundcolor=color, padding="0.04in", wrapoption="wrap"))
        document.automaticstyles.addElement(style)

    numeric_styles = {}
    for decimals in {precision for sheet in sheets
                     for precision in sheet.get("number_formats", {}).values()}:
        number_style = NumberStyle(name=f"Number{decimals}")
        number_style.addElement(Number(
            decimalplaces=str(decimals), minintegerdigits="1", grouping="true",
        ))
        document.automaticstyles.addElement(number_style)
        for band, color in enumerate(("#FFFFFF", "#F2F6FA")):
            cell_style = Style(
                name=f"NumberCell{decimals}Band{band}", family="table-cell",
                datastylename=f"Number{decimals}",
            )
            cell_style.addElement(TableCellProperties(backgroundcolor=color, padding="0.04in"))
            cell_style.addElement(ParagraphProperties(textalign="end"))
            document.automaticstyles.addElement(cell_style)
            numeric_styles[decimals, band] = cell_style.getAttribute("name")

    width_styles = {}
    for sheet_data in sheets:
        if sheet_data.get("layout") == "economic":
            _write_economic_table(document, sheet_data)
            continue
        table = Table(name=sheet_data["name"])
        document.spreadsheet.addElement(table)
        rows = sheet_data["rows"]
        chapter_columns = tuple(sheet_data.get("chapter_columns", ()))
        widths = sheet_data.get("widths", ())
        column_count = max(len(widths), max((len(row) for row in rows), default=0))
        visible_columns = [index for index in range(column_count) if index not in chapter_columns]
        for column_index in visible_columns:
            if column_index < len(widths):
                width = widths[column_index]
            else:
                width = max(
                    (len(str(row[column_index]).split("\n")[0])
                     for row in rows if column_index < len(row) and row[column_index] is not None),
                    default=8,
                )
                width = min(60, max(10, width + 2))
            if width not in width_styles:
                style = Style(name=f"ColumnWidth{len(width_styles) + 1}", family="table-column")
                style.addElement(TableColumnProperties(columnwidth=f"{max(0.8, width * 0.22):.2f}cm"))
                document.automaticstyles.addElement(style)
                width_styles[width] = style.getAttribute("name")
            column = TableColumn()
            column.setAttribute("stylename", width_styles[width])
            table.addElement(column)

        number_formats = sheet_data.get("number_formats", {})
        band_column = sheet_data.get("band_column")
        row_groups = sheet_data.get("row_groups")
        repeat_columns = sheet_data.get("repeat_columns", ())
        previous_chapter = None
        previous_band = None
        previous_values = None
        band = 1
        for row_index, values in enumerate(rows):
            is_header = row_index == 0 and sheet_data.get("header", False)
            if chapter_columns and not is_header:
                chapter = tuple(values[index] for index in chapter_columns)
                if chapter != previous_chapter:
                    section_row = TableRow()
                    section_cell = TableCell(stylename="ChapterHeading", valuetype="string")
                    if len(visible_columns) > 1:
                        section_cell.setAttribute("numbercolumnsspanned", len(visible_columns))
                    section_cell.addElement(P(text=" — ".join(str(part) for part in chapter if part) or "Sin capítulo"))
                    section_row.addElement(section_cell)
                    for _ in visible_columns[1:]:
                        section_row.addElement(CoveredTableCell())
                    table.addElement(section_row)
                    previous_chapter = chapter
                    previous_band = None
                    previous_values = None
            if not is_header:
                if row_groups is not None:
                    band_key = row_groups[row_index - (1 if sheet_data.get("header", False) else 0)]
                else:
                    band_key = values[band_column] if band_column is not None else row_index
                same_group = band_key == previous_band and previous_values is not None
                if band_key != previous_band:
                    band = 1 - band
                    previous_band = band_key
            row = TableRow()
            table.addElement(row)
            for column_index in visible_columns:
                value = values[column_index] if column_index < len(values) else None
                if (not is_header and same_group and column_index in repeat_columns
                        and column_index < len(previous_values)
                        and value == previous_values[column_index]):
                    value = None
                cell = TableCell()
                if is_header:
                    cell.setAttribute("stylename", "ColumnHeading")
                elif column_index in number_formats:
                    cell.setAttribute("stylename", numeric_styles[number_formats[column_index], band])
                else:
                    cell.setAttribute("stylename", ("DataEven", "DataOdd")[band])
                paragraph = P()
                if isinstance(value, bool):
                    cell.setAttribute("valuetype", "boolean")
                    cell.setAttribute("booleanvalue", "true" if value else "false")
                    paragraph.addText("TRUE" if value else "FALSE")
                elif isinstance(value, (int, float, Decimal)):
                    cell.setAttribute("valuetype", "float")
                    cell.setAttribute("value", str(float(value)))
                    paragraph.addText(str(value))
                elif value is not None:
                    cell.setAttribute("valuetype", "string")
                    paragraph.addText(str(value))
                else:
                    cell.setAttribute("valuetype", "string")
                cell.addElement(paragraph)
                row.addElement(cell)
            if not is_header:
                previous_values = values

    document.save(str(target))
