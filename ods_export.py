"""Utilidades para exportar hojas de cálculo editables en formato ODS."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path


ODS_MIMETYPE = "application/vnd.oasis.opendocument.spreadsheet"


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
