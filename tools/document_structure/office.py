"""Personaliza los ODT y prepara el documento maestro de LibreOffice."""
from collections.abc import Sequence
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from odt_reports import _BUDGET_PRICE_PAGE_PREFIX, _MASTER_INDEX_FIELD, _NAMESPACES, _WRITER_NAMESPACE, _tag
from document_styles import style_odt_paragraphs, style_odt_tree, style_role
from report_layout import (
    _fit_logo_size, _logo_marker_paragraphs, _read_default_report_logo, _template_length_to_points,
    _template_logo_frame_size, _template_logo_placeholder_frame, replace_template_fields,
)
from project_standards import DOCUMENT_CONTROL_TEXT
from tools._shared.document_layout import (
    add_odt_blue_table_cells, add_odt_blue_table_headers, add_odt_contents_styles,
    style_odt_blue_table, table_labels,
)
from tools._shared.document_pending import LIBRARY_NAME, macro_entries

MASTER_NAME = "Documento maestro.odm"
_MASTER_MIME = "application/vnd.oasis.opendocument.text-master"
MASTER_TEMPLATE = Path(__file__).with_name("plantillas") / "maestro" / "plantilla.odt"
MASTER_LOGO = MASTER_TEMPLATE.with_name("logo.jpg")
TraceabilityRow = (
    tuple[str, str, str, str, str, str]
    | tuple[str, str, str, str, str, str, str]
)


def _master_link(path: Path) -> str:
    """Construye la URL relativa al interior del paquete ODM de LibreOffice."""
    return "../" + quote(path.as_posix(), safe="/")


def _merge_index_source_styles(styles, links: list[Path], folder: Path) -> None:
    """Conserva los estilos de índices y cabeceras económicas de los vínculos."""
    named = styles.find(_tag("office:styles"))
    if named is None:
        raise ValueError("El maestro no contiene estilos de documento.")
    known = {style.get(_tag("style:name")) for style in named}
    budget_headers_merged = False
    for path in links:
        with ZipFile(folder / path) as document:
            content = ET.fromstring(document.read("content.xml"))
            source = ET.fromstring(document.read("styles.xml"))
        declared = {
            style.get(_tag("style:name")): style
            for style in source.findall(f"{_tag('office:styles')}/{_tag('style:style')}")
        }
        header_names = ("TableHeader", "TableHeaderRight")
        if (
            not budget_headers_merged and path.parts[0].startswith("DOC04")
            and all(name in declared for name in header_names)
        ):
            for name in header_names:
                for existing in list(named):
                    if existing.get(_tag("style:name")) == name:
                        named.remove(existing)
                named.append(deepcopy(declared[name]))
                known.add(name)
            budget_headers_merged = True
        pending = [
            node.get(_tag("text:style-name"))
            for node in content.iter(_tag("text:index-source-style"))
        ]
        for name in pending:
            if name not in declared and name not in known:
                raise ValueError(f"El índice de {path.name} usa un estilo no definido: {name}")
        while pending:
            name = pending.pop()
            if name in known:
                continue
            style = declared[name]
            named.append(deepcopy(style))
            known.add(name)
            parent = style.get(_tag("style:parent-style-name"))
            if parent in declared and parent not in known:
                pending.append(parent)


def _styles(xml: bytes, project: str, section: str, text_styles) -> bytes:
    """Añade cabecera y pie con un campo de página, no un número literal."""
    root = ET.fromstring(xml)
    automatic = root.find(_tag("office:automatic-styles"))
    if automatic is None:
        automatic = ET.SubElement(root, _tag("office:automatic-styles"))
    layout = ET.SubElement(automatic, _tag("style:page-layout"), {
        _tag("style:name"): "EstructuraPagina",
    })
    ET.SubElement(layout, _tag("style:page-layout-properties"), {
        _tag("fo:page-width"): "21cm", _tag("fo:page-height"): "29.7cm",
        _tag("fo:margin"): "2cm", _tag("style:print-orientation"): "portrait",
    })
    masters = root.find(_tag("office:master-styles"))
    if masters is None:
        masters = ET.SubElement(root, _tag("office:master-styles"))
    page = ET.SubElement(masters, _tag("style:master-page"), {
        _tag("style:name"): "Standard", _tag("style:page-layout-name"): "EstructuraPagina",
    })
    header = ET.SubElement(page, _tag("style:header"))
    ET.SubElement(header, _tag("text:p")).text = project
    footer = ET.SubElement(page, _tag("style:footer"))
    paragraph = ET.SubElement(footer, _tag("text:p"))
    paragraph.text = f"{section.upper()} · PÁGINA "
    ET.SubElement(paragraph, _tag("text:page-number"), {
        _tag("text:select-page"): "current",
    }).text = "1"
    if text_styles:
        for role, part in (("header", header), ("footer", footer)):
            style_odt_paragraphs(part, automatic, text_styles, _tag, lambda _element, role=role: role)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _master_content(xml: bytes, links: list[Path], folder: Path) -> bytes:
    """Vincula los ODT por ruta relativa e incluye su contenido inicial en caché."""
    root = ET.fromstring(xml)
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    if body is None:
        raise ValueError("La plantilla no contiene un cuerpo de texto ODF.")
    body.clear()
    body.set(_tag("text:global"), "true")
    for index, path in enumerate(links, 1):
        section = ET.SubElement(body, _tag("text:section"), {
            _tag("text:name"): f"Documento {index}",
        })
        ET.SubElement(section, _tag("text:section-source"), {
            _tag("xlink:href"): _master_link(path), _tag("text:filter-name"): "writer8",
        })
        with ZipFile(folder / path) as document:
            linked_root = ET.fromstring(document.read("content.xml"))
        linked_body = linked_root.find(f"{_tag('office:body')}/{_tag('office:text')}")
        if linked_body is None:
            raise ValueError(f"El documento vinculado no contiene texto ODF: {path.name}")
        source_styles = linked_root.find(_tag("office:automatic-styles"))
        if source_styles is not None:
            typography = [
                style for style in source_styles
                if style.get(_tag("style:name"), "").startswith("ProjectTypography_")
                or style.get(_tag("style:name")) in {
                    "ProjectAnnexHeadingNumber", "ProjectAnnexHeadingTitle", "PPTPContentsBreak",
                }
                or (style.get(_tag("style:family")) in {"paragraph", "table-cell"}
                    and style_role(style.get(_tag("style:name"), ""), odt=True) == "table_header")
            ]
            if typography:
                cached = root.find(_tag("office:automatic-styles"))
                if cached is None:
                    cached = ET.Element(_tag("office:automatic-styles"))
                    root.insert(list(root).index(root.find(_tag("office:body"))), cached)
                known = {style.get(_tag("style:name")) for style in cached}
                cached.extend(style for style in typography if style.get(_tag("style:name")) not in known)
        section.extend(linked_body)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_office_document(
    source: Path, output: BinaryIO, project: str, section: str, *,
    links: list[Path] | None = None, link_folder: Path = Path(), text_styles=None,
) -> None:
    """Copia el paquete y actualiza las partes ODF que dependen del proyecto."""
    with ZipFile(source) as original, ZipFile(output, "w", ZIP_DEFLATED) as result:
        mime = original.read("mimetype") if links is None else _MASTER_MIME
        result.writestr("mimetype", mime, compress_type=ZIP_STORED)
        for name in original.namelist():
            if name == "mimetype":
                continue
            data = original.read(name)
            if name == "styles.xml":
                data = _styles(data, project, section, text_styles)
            elif name == "content.xml":
                if links is not None:
                    data = _master_content(data, links, link_folder)
                if text_styles:
                    data = _style_content(data, text_styles)
            elif name == "META-INF/manifest.xml" and links is not None:
                manifest = ET.fromstring(data)
                for entry in manifest:
                    if entry.get(_tag("manifest:full-path")) == "/":
                        entry.set(_tag("manifest:media-type"), _MASTER_MIME)
                data = ET.tostring(manifest, encoding="utf-8", xml_declaration=True)
            result.writestr(name, data)


def _style_content(data: bytes, text_styles) -> bytes:
    """Aplica título, niveles y cuerpo a los textos editables de las plantillas."""
    root = ET.fromstring(data)
    automatic = root.find(_tag("office:automatic-styles"))
    if automatic is None:
        automatic = ET.Element(_tag("office:automatic-styles"))
        root.insert(list(root).index(root.find(_tag("office:body"))), automatic)

    source_styles = {
        node.get(_tag("text:style-name"))
        for node in root.iter(_tag("text:index-source-style"))
    }

    def role(element):
        """Respeta el nivel de esquema y el título explícito de cada plantilla."""
        name = element.get(_tag("text:style-name"), "")
        if name in source_styles:
            return ""
        if name.startswith("ProjectTypography_"):
            return ""
        if "contents" in name.lower() or "caption" in name.lower():
            return style_role(name, odt=True)
        if element.tag == _tag("text:h"):
            level = min(6, max(1, int(element.get(_tag("text:outline-level"), "1"))))
            return style_role(name, odt=True) or f"heading{level}"
        return "body"

    # El maestro usa el mismo nombre determinista que los estilos automáticos de sus hijos.
    style_odt_paragraphs(root.find(_tag("office:body")), automatic, text_styles, _tag, role)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _set_paragraph_text(
    paragraph, value: str, href: str = "", *, indent: bool = False,
) -> None:
    """Reemplaza el texto manteniendo el estilo del párrafo y sus enlaces."""
    template_link = paragraph.find(_tag("text:a"))
    link_attributes = dict(template_link.attrib) if template_link is not None else {}
    link_attributes.pop(_tag("xlink:href"), None)
    link_run = (
        next(template_link.iter(_tag("text:span")), None)
        if template_link is not None else None
    )
    run_attributes = dict(link_run.attrib) if link_run is not None else {}
    for child in list(paragraph):
        paragraph.remove(child)
    paragraph.text = None
    tab = ET.SubElement(paragraph, _tag("text:tab")) if indent else None
    if href:
        link_attributes.update({
            _tag("xlink:href"): href,
            _tag("xlink:type"): "simple",
        })
        link = ET.SubElement(paragraph, _tag("text:a"), link_attributes)
        if run_attributes:
            ET.SubElement(link, _tag("text:span"), run_attributes).text = value
        else:
            link.text = value
    elif run_attributes:
        ET.SubElement(paragraph, _tag("text:span"), run_attributes).text = value
    elif tab is not None:
        tab.tail = value
    else:
        paragraph.text = value


def _set_annex_index_text(
    paragraph, number: str, title: str, href: str,
    number_style: str, title_style: str,
) -> None:
    """Escribe el identificador sin negrita y el título del anejo en negrita."""
    prefix = f"ANEJO Nº {number}. "
    _set_paragraph_text(paragraph, prefix + title, href)
    target = paragraph.find(_tag("text:a")) if href else paragraph
    if target is None:
        raise ValueError("No se pudo crear el vínculo del anejo en el índice.")
    for child in list(target):
        target.remove(child)
    target.text = None
    ET.SubElement(target, _tag("text:span"), {
        _tag("text:style-name"): number_style,
    }).text = prefix
    ET.SubElement(target, _tag("text:span"), {
        _tag("text:style-name"): title_style,
    }).text = title


def _add_page_number_fields(section, page_paragraphs: set[int]) -> None:
    """Convierte los marcadores de página de la plantilla en campos ODF dinámicos."""
    paragraphs = list(section.iter(_tag("text:p")))
    for index in page_paragraphs:
        if index >= len(paragraphs):
            continue
        paragraph = paragraphs[index]
        if paragraph.find(f".//{_tag('text:page-number')}") is None:
            ET.SubElement(paragraph, _tag("text:page-number"), {
                _tag("text:select-page"): "current",
            }).text = "1"


def _is_traceability_header(row) -> bool:
    """Reconoce el encabezado por sus columnas de código, documento y fecha."""
    values = {
        "".join(cell.itertext()).strip()
        for cell in row.findall(_tag("table:table-cell"))
    }
    return {"CÓDIGO", "DOCUMENTO", "FECHA EDICIÓN"}.issubset(values)


def _fill_traceability(
    root, rows: Sequence[TraceabilityRow], *,
    introduction: str = DOCUMENT_CONTROL_TEXT,
) -> None:
    """Genera las seis columnas sin depender de filas de ejemplo de la plantilla."""
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    automatic = root.find(_tag("office:automatic-styles"))
    if body is None or automatic is None:
        raise ValueError("El maestro no contiene el cuerpo o los estilos automáticos ODF.")
    position = next(
        index + 1 for index, child in enumerate(body)
        if child.get(_tag("text:style-name")) == "ProjectTraceabilityHeading"
    )
    style = ET.SubElement(automatic, _tag("style:style"), {
        _tag("style:name"): "ProjectTraceabilityTable", _tag("style:family"): "table",
    })
    ET.SubElement(style, _tag("style:table-properties"), {
        _tag("style:rel-width"): "100%", _tag("table:align"): "margins",
    })
    table = ET.Element(_tag("table:table"), {
        _tag("table:name"): "ProjectTraceabilityTable",
        _tag("table:style-name"): "ProjectTraceabilityTable",
    })
    for index, width in enumerate((14, 42, 11, 12, 11, 10)):
        name = f"ProjectTraceabilityColumn{index}"
        column_style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): name, _tag("style:family"): "table-column",
        })
        ET.SubElement(column_style, _tag("style:table-column-properties"), {
            _tag("style:rel-column-width"): f"{width}*",
        })
        ET.SubElement(table, _tag("table:table-column"), {_tag("table:style-name"): name})
    header = ET.SubElement(table, _tag("table:table-header-rows"))
    headers = ("CÓDIGO", "DOCUMENTO", "FECHA EDICIÓN", "EDITADO", "FECHA COMPROBACIÓN", "VALIDADO")
    for index, values in enumerate([headers, *rows]):
        row_values = tuple(values)
        expected_lengths = (
            {len(headers)} if index == 0 else {len(headers), len(headers) + 1}
        )
        if len(row_values) not in expected_lengths:
            raise ValueError(
                "Cada fila de trazabilidad debe contener seis columnas y, opcionalmente, un vínculo.",
            )
        document_href = row_values[6] if index and len(row_values) == len(headers) + 1 else ""
        row = ET.SubElement(header if index == 0 else table, _tag("table:table-row"))
        for column, value in enumerate(row_values[:len(headers)]):
            cell = ET.SubElement(row, _tag("table:table-cell"), {_tag("office:value-type"): "string"})
            paragraph = ET.SubElement(cell, _tag("text:p"), {
                _tag("text:style-name"): "TableHeader" if index == 0 else "ProjectTraceabilityText",
            })
            if index and column == 1:
                value = value.upper()
            _set_paragraph_text(
                paragraph, value,
                document_href if index and column == 1 else "",
            )
    paragraph = ET.Element(_tag("text:p"), {
        _tag("text:style-name"): "ProjectTraceabilityIntroduction",
    })
    paragraph.text = introduction
    body.insert(position, paragraph)
    body.insert(position + 1, ET.Element(_tag("text:p"), {
        _tag("text:style-name"): "ProjectTraceabilityIntroduction",
    }))
    caption = ET.Element(_tag("text:p"), {
        _tag("text:style-name"): "ProjectTraceabilityCaption",
    })
    caption.text = table_labels(1, "Trazabilidad de los documentos del proyecto")[1]
    body.insert(position + 2, caption)
    body.insert(position + 3, table)


def _style_traceability(root, text_styles=None) -> None:
    """Aplica a la tabla de trazabilidad el estilo azul compartido de los anejos."""
    table = next((
        candidate for candidate in root.iter(_tag("table:table"))
        if candidate.get(_tag("table:name")) == "ProjectTraceabilityTable"
    ), None)
    if table is None:
        raise ValueError("No se encontró la tabla de trazabilidad del documento maestro.")
    automatic = root.find(_tag("office:automatic-styles"))
    if automatic is None:
        body = root.find(_tag("office:body"))
        if body is None:
            raise ValueError("La plantilla no contiene el cuerpo del documento ODF.")
        automatic = ET.Element(_tag("office:automatic-styles"))
        root.insert(list(root).index(body), automatic)
    styles = SimpleNamespace(automatic_styles=automatic)
    add_odt_blue_table_cells(styles, "Traceability")
    add_odt_blue_table_headers(styles, "Traceability")
    style_odt_blue_table(table, "Traceability")
    for row in table.iter(_tag("table:table-row")):
        role = "table_header" if _is_traceability_header(row) else "table"
        fields = {
            **(text_styles or {}).get(role, {}),
            "font": "Arial Narrow",
            "size": 10,
        }
        style_odt_paragraphs(row, automatic, {role: fields}, _tag, lambda _element: role)


def _set_traceability_landscape(styles, page, base_page) -> None:
    """Asigna a la trazabilidad una página A4 apaisada con los márgenes de la plantilla."""
    automatic = styles.find(_tag("office:automatic-styles"))
    if automatic is None:
        automatic = ET.Element(_tag("office:automatic-styles"))
        masters = styles.find(_tag("office:master-styles"))
        position = list(styles).index(masters) if masters is not None else len(styles)
        styles.insert(position, automatic)
    layouts = automatic.findall(_tag("style:page-layout"))
    base_name = base_page.get(_tag("style:page-layout-name"), "")
    base_layout = next((
        layout for layout in layouts
        if layout.get(_tag("style:name")) == base_name
    ), layouts[0] if layouts else None)
    layout = deepcopy(base_layout) if base_layout is not None else ET.Element(
        _tag("style:page-layout"),
    )
    names = {item.get(_tag("style:name")) for item in layouts}
    name = "ProjectTraceabilityLandscape"
    suffix = 2
    while name in names:
        name = f"ProjectTraceabilityLandscape{suffix}"
        suffix += 1
    layout.set(_tag("style:name"), name)
    properties = layout.find(_tag("style:page-layout-properties"))
    if properties is None:
        properties = ET.SubElement(layout, _tag("style:page-layout-properties"))
    properties.set(_tag("fo:page-width"), "29.7cm")
    properties.set(_tag("fo:page-height"), "21cm")
    properties.set(_tag("style:print-orientation"), "landscape")
    automatic.append(layout)
    page.set(_tag("style:page-layout-name"), name)


def _prepare_master_sections(root, styles, *, has_cover: bool) -> tuple[str, str, str]:
    """Añade trazabilidad e índice con páginas propias y el diseño de la plantilla."""
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    masters = styles.find(_tag("office:master-styles"))
    named = styles.find(_tag("office:styles"))
    if body is None or masters is None or named is None:
        raise ValueError("La plantilla debe contener texto, estilos y páginas maestras ODF.")
    pages = {
        page.get(_tag("style:name"), ""): page
        for page in masters.findall(_tag("style:master-page"))
    }
    if not pages or "" in pages:
        raise ValueError("La plantilla no contiene estilos de página maestros.")
    paragraph_styles = {
        style.get(_tag("style:name")): style
        for source in (styles, root) for style in source.iter(_tag("style:style"))
        if style.get(_tag("style:family")) == "paragraph"
    }

    def paragraph_page(paragraph):
        """Resuelve también los estilos de párrafo heredados de la plantilla."""
        name = paragraph.get(_tag("text:style-name")) if paragraph is not None else ""
        visited = set()
        while name in paragraph_styles and name not in visited:
            visited.add(name)
            style = paragraph_styles[name]
            page = style.get(_tag("style:master-page-name"))
            if page in pages:
                return pages[page]
            name = style.get(_tag("style:parent-style-name"))
        return None

    def empty_paragraph(paragraph):
        """Identifica párrafos sin contenido ni elementos anclados."""
        if paragraph.tag != _tag("text:p") or "".join(paragraph.itertext()).strip():
            return False
        return not any(
            node.tag != _tag("text:soft-page-break")
            for node in paragraph.iter()
            if node is not paragraph
        )

    children = list(body)
    headings = {
        title: next((
            child for child in children if child.tag in {_tag("text:p"), _tag("text:h")}
            and " ".join("".join(child.itertext()).split()).rstrip(".:").upper() in aliases
        ), None)
        for title, aliases in (
            ("HOJA DE TRAZABILIDAD", {"HOJA DE TRAZABILIDAD", "TABLA DE TRAZABILIDAD"}),
            ("ÍNDICE GENERAL DEL PROYECTO", {"ÍNDICE GENERAL DEL PROYECTO"}),
        )
    }
    trace_heading, index_heading = headings.values()
    old_table = next((
        child for child in children if child.tag == _tag("table:table")
        and any(_is_traceability_header(row) for row in child.iter(_tag("table:table-row")))
    ), None)
    if trace_heading is not None:
        following = next((
            child for child in children[children.index(trace_heading) + 1:]
            if child.tag != _tag("text:p") or len(child) or (child.text or "").strip()
        ), None)
        if following is not None and following.tag == _tag("table:table"):
            old_table = following
    positions = [children.index(node) for node in (*headings.values(), old_table) if node is not None]
    cover_end = min(positions, default=len(children))
    trace_page_hint = None
    boundary_is_trace = cover_end < len(children) and children[cover_end] in (trace_heading, old_table)
    while cover_end and empty_paragraph(children[cover_end - 1]):
        if boundary_is_trace and trace_page_hint is None:
            trace_page_hint = paragraph_page(children[cover_end - 1])
        body.remove(children[cover_end - 1])
        children = list(body)
        cover_end -= 1
    for child in children[cover_end:]:
        if child is not trace_heading and child is not index_heading:
            body.remove(child)
    cover_page = pages.get("Standard")
    if cover_page is None:
        cover_page = next(iter(pages.values()))
    for child in children[:cover_end]:
        for paragraph in child.iter():
            if paragraph.tag in {_tag("text:p"), _tag("text:h")}:
                page = paragraph_page(paragraph)
                if page is not None:
                    cover_page = page
    continuation_base = trace_page_hint if trace_page_hint is not None else cover_page
    continuation = pages.get(
        continuation_base.get(_tag("style:next-style-name")), continuation_base,
    )
    automatic = root.find(_tag("office:automatic-styles"))
    if automatic is None:
        automatic = ET.Element(_tag("office:automatic-styles"))
        root.insert(list(root).index(root.find(_tag("office:body"))), automatic)
    known_named = {style.get(_tag("style:name")) for style in named}
    introduction = ET.SubElement(named, _tag("style:style"), {
        _tag("style:name"): "ProjectTraceabilityIntroduction", _tag("style:family"): "paragraph",
    })
    for parent in ("TemplateBody", "Text_20_body", "Standard"):
        if parent in known_named:
            introduction.set(_tag("style:parent-style-name"), parent)
            break
    ET.SubElement(introduction, _tag("style:paragraph-properties"), {
        _tag("fo:text-align"): "justify", _tag("fo:margin-bottom"): "0pt",
        _tag("fo:keep-with-next"): "always",
    })
    caption = ET.SubElement(named, _tag("style:style"), {
        _tag("style:name"): "ProjectTraceabilityCaption", _tag("style:family"): "paragraph",
    })
    ET.SubElement(caption, _tag("style:paragraph-properties"), {
        _tag("fo:keep-with-next"): "always", _tag("fo:margin-top"): "0pt",
        _tag("fo:margin-bottom"): "4pt",
    })
    style_odt_tree(caption, {}, _tag)
    text_style = ET.SubElement(named, _tag("style:style"), {
        _tag("style:name"): "ProjectTraceabilityText", _tag("style:family"): "paragraph",
    })
    for parent in ("TableText", "TemplateBody", "Standard"):
        if parent in known_named:
            text_style.set(_tag("style:parent-style-name"), parent)
            break
    if "TableHeader" not in known_named:
        header_style = ET.SubElement(named, _tag("style:style"), {
            _tag("style:name"): "TableHeader", _tag("style:family"): "paragraph",
            _tag("style:parent-style-name"): "ProjectTraceabilityText",
        })
        ET.SubElement(header_style, _tag("style:text-properties"), {_tag("fo:font-weight"): "bold"})
    for heading, label, prefix in (
        (trace_heading, "HOJA DE TRAZABILIDAD", "ProjectTraceability"),
        (index_heading, "ÍNDICE GENERAL DEL PROYECTO", "ProjectIndex"),
    ):
        base = paragraph_page(heading)
        if prefix == "ProjectTraceability" and base is None:
            base = trace_page_hint
        page = deepcopy(base if base is not None else continuation)
        page_name = prefix + "Page"
        page.set(_tag("style:name"), page_name)
        page.set(_tag("style:next-style-name"), page_name)
        if prefix == "ProjectTraceability":
            _set_traceability_landscape(
                styles, page, base if base is not None else continuation,
            )
        masters.append(page)
        previous = paragraph_styles.get(heading.get(_tag("text:style-name"))) if heading is not None else None
        style = deepcopy(previous) if previous is not None else ET.Element(_tag("style:style"))
        style.attrib.update({
            _tag("style:name"): prefix + "Heading", _tag("style:family"): "paragraph",
            _tag("style:master-page-name"): page_name,
        })
        if previous is None:
            for parent in ("TemplateHeading", "Heading_20_1", "Heading1", "Standard"):
                if parent in known_named:
                    style.set(_tag("style:parent-style-name"), parent)
                    break
            ET.SubElement(style, _tag("style:text-properties"), {
                _tag("fo:font-weight"): "bold", _tag("fo:font-size"): "16pt",
            })
        properties = style.find(_tag("style:paragraph-properties"))
        if properties is None:
            properties = ET.SubElement(style, _tag("style:paragraph-properties"))
        properties.set(_tag("fo:break-before"), "page")
        properties.set(_tag("fo:keep-with-next"), "always")
        named.append(style)
        if heading is None:
            heading = ET.Element(_tag("text:p"))
            if prefix == "ProjectTraceability":
                body.insert(cover_end, heading)
            else:
                body.append(heading)
        heading.tag = _tag("text:p")
        heading.set(_tag("text:style-name"), prefix + "Heading")
        _set_paragraph_text(heading, label)
    trace_heading = next(
        child for child in body if child.get(_tag("text:style-name")) == "ProjectTraceabilityHeading"
    )
    index_heading = next(
        child for child in body if child.get(_tag("text:style-name")) == "ProjectIndexHeading"
    )
    if list(body).index(trace_heading) > list(body).index(index_heading):
        body.remove(trace_heading)
        body.insert(list(body).index(index_heading), trace_heading)
    if has_cover and any(
        "".join(child.itertext()).strip()
        or any(node.tag in {_tag("draw:frame"), _tag("table:table")} for node in child.iter())
        for child in children[:cover_end]
    ):
        blank_page = deepcopy(cover_page)
        blank_page.set(_tag("style:name"), "ProjectBlankAfterCoverPage")
        blank_page.set(_tag("style:next-style-name"), "ProjectBlankAfterCoverPage")
        for section in list(blank_page):
            if section.tag.rsplit("}", 1)[-1].startswith(("header", "footer")):
                blank_page.remove(section)
        masters.append(blank_page)
        blank_style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): "ProjectBlankAfterCover",
            _tag("style:family"): "paragraph",
            _tag("style:master-page-name"): "ProjectBlankAfterCoverPage",
        })
        ET.SubElement(blank_style, _tag("style:paragraph-properties"), {
            _tag("fo:break-before"): "page",
            _tag("fo:margin-top"): "0pt",
            _tag("fo:margin-bottom"): "0pt",
        })
        body.insert(list(body).index(trace_heading), ET.Element(
            _tag("text:p"), {_tag("text:style-name"): "ProjectBlankAfterCover"},
        ))
    return (
        "ProjectTraceabilityPage", "ProjectIndexPage",
        continuation.get(_tag("style:name"), ""),
    )


def _set_page_master_footer(root, page, label: str, *, document: bool = False) -> None:
    """Asigna el rótulo y el número dinámico a los pies de una página maestra."""
    if document and page.find(_tag("style:footer")) is None:
        ET.SubElement(page, _tag("style:footer"))
    number_style_name = None
    for footer_name in (
        "style:footer", "style:footer-first", "style:footer-left", "style:footer-right",
    ):
        footer = page.find(_tag(footer_name))
        if footer is None:
            continue
        paragraphs = list(footer.iter(_tag("text:p")))
        if not paragraphs:
            if not document:
                continue
            paragraphs = [ET.SubElement(footer, _tag("text:p"))]
        paragraph = next((
            item for item in paragraphs
            if item.find(".//" + _tag("text:page-number")) is not None
        ), paragraphs[0])
        page_number = paragraph.find(".//" + _tag("text:page-number"))
        page_number = deepcopy(page_number) if page_number is not None else ET.Element(
            _tag("text:page-number"),
            {_tag("text:select-page"): "current"},
        )
        for child in list(paragraph):
            paragraph.remove(child)
        page_number.text = page_number.text or "1"
        page_number.tail = None
        automatic = root.find(_tag("office:automatic-styles"))
        if automatic is None:
            raise ValueError("La plantilla no contiene estilos automáticos para el pie.")
        if number_style_name is None:
            used_names = {item.get(_tag("style:name")) for item in root.iter(_tag("style:style"))}
            index = len(automatic)
            number_style_name = f"ProjectFooterPageNumber{index}"
            while number_style_name in used_names:
                index += 1
                number_style_name = f"ProjectFooterPageNumber{index}"
            number_style = ET.SubElement(automatic, _tag("style:style"), {
                _tag("style:name"): number_style_name, _tag("style:family"): "text",
            })
            ET.SubElement(number_style, _tag("style:text-properties"), {
                _tag("fo:font-weight"): "bold",
                _tag("style:font-weight-asian"): "bold",
                _tag("style:font-weight-complex"): "bold",
            })
        number_span = ET.Element(_tag("text:span"), {_tag("text:style-name"): number_style_name})
        number_span.append(page_number)
        if not document:
            paragraph.text = f"{label} - "
            paragraph.append(number_span)
            continue
        from reportlab.pdfbase.pdfmetrics import stringWidth

        layout = next((
            item for item in automatic.findall(_tag("style:page-layout"))
            if item.get(_tag("style:name")) == page.get(_tag("style:page-layout-name"))
        ), None)
        properties = layout.find(_tag("style:page-layout-properties")) if layout is not None else None
        width = 350.0
        if properties is not None:
            margin = properties.get(_tag("fo:margin"), "2.5cm")
            width = (
                _template_length_to_points(properties.get(_tag("fo:page-width"), "21cm"))
                - _template_length_to_points(properties.get(_tag("fo:margin-left"), margin))
                - _template_length_to_points(properties.get(_tag("fo:margin-right"), margin))
            ) * 0.8
            if width <= 0:
                raise ValueError("La plantilla no deja espacio para el pie de página.")
        text_width = (
            stringWidth(f"{label} · ", "Helvetica", 8)
            + stringWidth("9999", "Helvetica-Bold", 8)
        )
        size = min(8.0, max(5.0, 8.0 * width / text_width))
        used_names = {item.get(_tag("style:name")) for item in automatic}
        index = len(automatic)
        style_name = f"ProjectFooterText{index}"
        while style_name in used_names:
            index += 1
            style_name = f"ProjectFooterText{index}"
        style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): style_name, _tag("style:family"): "text",
        })
        ET.SubElement(style, _tag("style:text-properties"), {
            _tag("fo:font-family"): "Helvetica",
            _tag("fo:font-size"): f"{size:.2f}pt",
            _tag("style:font-size-asian"): f"{size:.2f}pt",
            _tag("style:font-size-complex"): f"{size:.2f}pt",
        })
        paragraph.text = None
        span = ET.SubElement(paragraph, _tag("text:span"), {_tag("text:style-name"): style_name})
        span.text = f"{label} · "
        span.append(number_span)


def _set_template_section_footers(
    root, traceability_name: str, index_name: str,
) -> None:
    """Distingue los pies de trazabilidad e índice y mantiene el índice entre páginas."""
    masters = root.find(_tag("office:master-styles"))
    if masters is None:
        raise ValueError("La plantilla no contiene estilos de página maestros.")
    pages = {
        page.get(_tag("style:name"), ""): page
        for page in masters.findall(_tag("style:master-page"))
    }
    if traceability_name not in pages or index_name not in pages:
        raise ValueError("La plantilla no contiene las páginas maestras de trazabilidad e índice.")
    if traceability_name == index_name:
        raise ValueError("La plantilla asigna la misma página maestra al índice y a la trazabilidad.")
    traceability_page = pages[traceability_name]
    _set_page_master_footer(root, traceability_page, "HOJA DE TRAZABILIDAD")
    traceability_page.set(_tag("style:next-style-name"), traceability_name)

    current_name = index_name
    visited = set()
    while current_name in pages and current_name not in visited:
        visited.add(current_name)
        page = pages[current_name]
        _set_page_master_footer(root, page, "ÍNDICE GENERAL DEL PROYECTO")
        next_name = page.get(_tag("style:next-style-name"), "")
        if not next_name or next_name not in pages or next_name in visited:
            page.set(_tag("style:next-style-name"), current_name)
            break
        current_name = next_name


def _new_logo_frame(resource: str, name: str):
    """Crea un marco de imagen en línea para una plantilla sin un marco de logo."""
    frame = ET.Element(_tag("draw:frame"), {
        _tag("draw:name"): name,
        _tag("text:anchor-type"): "as-char",
        _tag("svg:width"): "4.683cm",
        _tag("svg:height"): "1.633cm",
    })
    ET.SubElement(frame, _tag("draw:image"), {
        _tag("xlink:href"): resource,
        _tag("xlink:type"): "simple",
        _tag("xlink:show"): "embed",
        _tag("xlink:actuate"): "onLoad",
        _tag("draw:mime-type"): "image/jpeg",
    })
    return frame


def _insert_template_logos(root, resource: str, logo_size: tuple[float, float]) -> None:
    """Inserta el logo seleccionado en los marcadores de las cabeceras."""
    def fit_frame(frame, bounds: tuple[float, float] | None = None) -> None:
        """Ajusta el marco a la imagen completa sin superar sus dimensiones originales."""
        if bounds is None:
            bounds = (
                _template_length_to_points(frame.get(_tag("svg:width"), "")),
                _template_length_to_points(frame.get(_tag("svg:height"), "")),
            )
        if min(bounds) <= 0:
            raise ValueError("El marco del logo debe tener dimensiones positivas.")
        width, height = _fit_logo_size(logo_size, bounds)
        frame.set(_tag("svg:width"), f"{width:.3f}pt")
        frame.set(_tag("svg:height"), f"{height:.3f}pt")

    masters = root.find(_tag("office:master-styles"))
    if masters is None:
        raise ValueError("La plantilla no contiene estilos de página maestros.")
    header_sections = [
        section
        for page in masters.findall(_tag("style:master-page"))
        for section in page
        if section.tag.rsplit("}", 1)[-1].startswith("header")
    ]
    template_frame = next((
        frame for section in header_sections
        for frame in section.iter(_tag("draw:frame"))
        if frame.find(".//" + _tag("draw:image")) is not None
    ), None)
    if template_frame is not None:
        template_frame = deepcopy(template_frame)
    style_definitions = {
        style.get(_tag("style:name")): style for style in root.iter(_tag("style:style"))
        if style.get(_tag("style:name"))
    }
    placed = False
    frame_number = 0
    for section in header_sections:
        for frame in section.iter(_tag("draw:frame")):
            image = frame.find(".//" + _tag("draw:image"))
            if image is None:
                continue
            fit_frame(frame)
            image.set(_tag("xlink:href"), resource)
            image.set(_tag("draw:mime-type"), "image/jpeg")
            placed = True
        for paragraph in _logo_marker_paragraphs(section, _NAMESPACES):
            content = "".join(paragraph.itertext())
            placeholder = _template_logo_placeholder_frame(section, _NAMESPACES, paragraph)
            if placeholder is not None:
                fit_frame(placeholder)
                for child in list(placeholder):
                    placeholder.remove(child)
                ET.SubElement(placeholder, _tag("draw:image"), {
                    _tag("xlink:href"): resource, _tag("xlink:type"): "simple",
                    _tag("xlink:show"): "embed", _tag("xlink:actuate"): "onLoad",
                    _tag("draw:mime-type"): "image/jpeg",
                })
                placed = True
                continue
            bounds = _template_logo_frame_size(
                section, _NAMESPACES, paragraph, style_definitions=style_definitions,
            )
            prefix, suffix = content.split("{{logo}}", 1)
            for child in list(paragraph):
                paragraph.remove(child)
            paragraph.text = prefix or None
            frame_number += 1
            if template_frame is None:
                frame = _new_logo_frame(resource, f"ProjectLogoHeader{frame_number}")
            else:
                frame = deepcopy(template_frame)
                frame.set(_tag("draw:name"), f"ProjectLogoHeader{frame_number}")
                frame.set(_tag("text:anchor-type"), "as-char")
                frame.attrib.pop(_tag("svg:x"), None)
                frame.attrib.pop(_tag("svg:y"), None)
                image = frame.find(".//" + _tag("draw:image"))
                if image is None:
                    image = ET.SubElement(frame, _tag("draw:image"))
                image.set(_tag("xlink:href"), resource)
                image.set(_tag("xlink:type"), "simple")
                image.set(_tag("xlink:show"), "embed")
                image.set(_tag("xlink:actuate"), "onLoad")
                image.set(_tag("draw:mime-type"), "image/jpeg")
            fit_frame(frame, bounds)
            paragraph.append(frame)
            frame.tail = suffix or None
            placed = True
    if not placed:
        raise ValueError(
            "La plantilla del documento maestro debe incluir un logo en la cabecera "
            "o el marcador {{logo}}."
        )


def _logo_resource_name(existing_names) -> str:
    """Elige un nombre de recurso de imagen que no colisione con la plantilla."""
    existing = set(existing_names)
    base = "Pictures/ProjectLogo_estructura_documental.jpg"
    if base not in existing:
        return base
    index = 2
    while f"Pictures/ProjectLogo_estructura_documental_{index}.jpg" in existing:
        index += 1
    return f"Pictures/ProjectLogo_estructura_documental_{index}.jpg"


def _document_footer_titles(
    entries: list[dict[str, str]], links: list[Path],
) -> list[str]:
    """Obtiene el rótulo del índice que corresponde a cada documento enlazado."""
    titles = {
        entry["href"]: entry["text"].strip().rstrip(". ")
        for entry in entries
        if entry.get("href") and entry.get("text", "").strip()
    }
    result = []
    for path in links:
        title = titles.get(_master_link(path), path.stem).upper()
        document = path.parts[0] if path.parts else ""
        if document.startswith("DOC01"):
            annex = next((
                entry for entry in entries
                if entry.get("href") == _master_link(path) and "annex_number" in entry
            ), None)
            section = (
                f"ANEJO Nº {annex['annex_number']} - {annex['annex_title']}"
                if annex else "MEMORIA - MEMORIA"
            )
            result.append(f"DOCUMENTO Nº 1 - {section}")
        elif document.startswith("DOC03"):
            result.append(
                "DOCUMENTO Nº 3 - PPTP - PLIEGO DE PRESCRIPCIONES TÉCNICAS PARTICULARES"
            )
        elif document.startswith("DOC04"):
            result.append(f"DOCUMENTO Nº 4 - PRESUPUESTO - {title}")
        else:
            result.append(title)
    return result


def _add_document_master_pages(
    root, titles: list[str], extra_pages: list[tuple[str, str]], *, base_page_name: str,
) -> None:
    """Crea un estilo de página por documento con su nombre en el pie."""
    if not titles and not extra_pages:
        return
    masters = root.find(_tag("office:master-styles"))
    if masters is None:
        raise ValueError("La plantilla no contiene estilos de página maestros.")
    base = next((
        page for page in masters.findall(_tag("style:master-page"))
        if page.get(_tag("style:name")) == base_page_name
    ), None)
    if base is None:
        raise ValueError("No se encontró la página base de los documentos vinculados.")
    page_titles = [
        (f"ProjectDocumentPage{index}", title) for index, title in enumerate(titles, 1)
    ] + extra_pages
    for name, title in page_titles:
        page = deepcopy(base)
        page.set(_tag("style:name"), name)
        page.set(_tag("style:next-style-name"), name)
        _set_page_master_footer(root, page, title, document=True)
        masters.append(page)


def _add_budget_price_headers(root) -> None:
    """Conserva las columnas de precios bajo la cabecera propia del maestro."""
    from budget_reports import REPORT_NAMES
    from odt_reports import _OdtReport
    from report_layout import budget_report_columns

    report = _OdtReport("", "", "")
    report.header_columns, report.header_ratios = budget_report_columns(REPORT_NAMES[1])
    generated = ET.fromstring(report._styles_xml())
    source_styles = generated.find(_tag("office:automatic-styles"))
    source_page = generated.find(f"{_tag('office:master-styles')}/{_tag('style:master-page')}")
    table = (
        source_page.find(f"{_tag('style:header')}/{_tag('table:table')}")
        if source_page is not None else None
    )
    automatic = root.find(_tag("office:automatic-styles"))
    masters = root.find(_tag("office:master-styles"))
    if source_styles is None or table is None or automatic is None or masters is None:
        raise ValueError("No se pudieron preparar las cabeceras de los cuadros de precios.")
    references = {
        node.get(_tag("table:style-name")) for node in table.iter()
        if node.get(_tag("table:style-name"))
    }
    styles = {style.get(_tag("style:name")): style for style in source_styles}
    names = {name: f"ProjectBudgetPriceHeader_{name}" for name in references}
    for name in sorted(references):
        if name not in styles:
            raise ValueError(f"No se encontró el estilo de cabecera de precios: {name}")
        style = deepcopy(styles[name])
        style.set(_tag("style:name"), names[name])
        automatic.append(style)
    for section in (1, 2):
        page = next((
            page for page in masters.findall(_tag("style:master-page"))
            if page.get(_tag("style:name")) == f"{_BUDGET_PRICE_PAGE_PREFIX}{section}"
        ), None)
        if page is None:
            raise ValueError("No se encontró la página del cuadro de precios.")
        headers = [
            header for name in ("style:header", "style:header-first", "style:header-left", "style:header-right")
            if (header := page.find(_tag(name))) is not None
        ]
        if not headers:
            headers = [ET.Element(_tag("style:header"))]
            page.insert(0, headers[0])
        for index, header in enumerate(headers):
            copy = deepcopy(table)
            copy.set(_tag("table:name"), f"ProjectBudgetPriceHeader{section}_{index}")
            for node in copy.iter():
                name = node.get(_tag("table:style-name"))
                if name in names:
                    node.set(_tag("table:style-name"), names[name])
            header.append(copy)


def _style_document_page_breaks(root, master_page_names: list[str]) -> None:
    """Inicia cada documento enlazado en una página con su pie correspondiente."""
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    if body is None:
        raise ValueError("La plantilla no contiene un cuerpo de texto ODF.")
    sections = [
        child for child in body
        if child.tag == _tag("text:section")
        and child.get(_tag("text:name"), "").startswith("Documento vinculado ")
    ]
    if not sections:
        return
    if len(sections) != len(master_page_names):
        raise ValueError("Los pies de página no coinciden con los documentos enlazados.")
    automatic = root.find(_tag("office:automatic-styles"))
    if automatic is None:
        office_body = root.find(_tag("office:body"))
        if office_body is None:
            raise ValueError("La plantilla no contiene el cuerpo del documento ODF.")
        automatic = ET.Element(_tag("office:automatic-styles"))
        root.insert(list(root).index(office_body), automatic)
    for page_index, (section, master_page_name) in enumerate(
        zip(sections, master_page_names), 1,
    ):
        name = f"ProjectDocumentPageBreak{page_index}"
        position = list(body).index(section)
        if position == 0 or body[position - 1].tag != _tag("text:p"):
            paragraph = ET.Element(_tag("text:p"))
            body.insert(position, paragraph)
        else:
            paragraph = body[position - 1]
        paragraph.set(_tag("text:style-name"), name)
        style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): name,
            _tag("style:family"): "paragraph",
            _tag("style:master-page-name"): master_page_name,
        })
        ET.SubElement(style, _tag("style:paragraph-properties"), {
            _tag("fo:break-before"): "page",
            _tag("fo:line-height"): "0pt",
            _tag("fo:margin-top"): "0pt",
            _tag("fo:margin-bottom"): "0pt",
        })


def _append_index_and_sections(
    root, entries: list[dict[str, str]], links: list[Path], folder: Path,
) -> None:
    """Unifica el índice y vincula documentos con referencias de página del maestro."""
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    if body is None:
        raise ValueError("La plantilla no contiene un cuerpo de texto ODF.")
    body.set(_tag("text:global"), "true")
    children = list(body)
    heading_index = next((
        index for index, child in enumerate(children)
        if child.tag == _tag("text:p")
        and child.get(_tag("text:style-name")) == "ProjectIndexHeading"
    ), None)
    if heading_index is None:
        raise ValueError("No se creó el encabezado del índice del documento maestro.")
    automatic = root.find(_tag("office:automatic-styles"))
    if automatic is None:
        automatic = ET.Element(_tag("office:automatic-styles"))
        root.insert(list(root).index(root.find(_tag("office:body"))), automatic)
    add_odt_contents_styles(SimpleNamespace(automatic_styles=automatic), 2)
    heading = children[heading_index]
    original_style = heading.get(_tag("text:style-name"))
    title_style = next(
        style for style in automatic
        if style.get(_tag("style:name")) == "ReportContentsTitle"
    )
    if original_style:
        title_style.set(_tag("style:parent-style-name"), original_style)
    _set_paragraph_text(heading, "ÍNDICE")
    heading.set(_tag("text:style-name"), "ReportContentsTitle")
    for child in children[heading_index + 1:]:
        body.remove(child)

    annex_styles = {}
    if any("annex_number" in entry for entry in entries):
        known_styles = {
            style.get(_tag("style:name")) for style in automatic
        }
        for role, base_name, weight in (
            ("number", "ProjectAnnexIndexNumber", "normal"),
            ("title", "ProjectAnnexIndexTitle", "bold"),
        ):
            style_name = base_name
            suffix = 2
            while style_name in known_styles:
                style_name = f"{base_name}{suffix}"
                suffix += 1
            known_styles.add(style_name)
            style = ET.SubElement(automatic, _tag("style:style"), {
                _tag("style:name"): style_name,
                _tag("style:family"): "text",
            })
            ET.SubElement(style, _tag("style:text-properties"), {
                _tag("fo:font-weight"): weight,
            })
            annex_styles[role] = style_name

    insertion = heading_index + 1
    targets = {
        _master_link(path): f"ProjectDocumentStart{index}"
        for index, path in enumerate(links, 1)
    }
    for entry in entries:
        level = 1 if entry.get("style") in {"P18", "P21"} else 2
        paragraph = ET.Element(_tag("text:p"), {
            _tag("text:style-name"): f"PPTPContents{level}",
        })
        if "annex_number" in entry:
            number = entry["annex_number"]
            title = entry.get("annex_title", "").strip()
            if not number.isdecimal() or int(number) < 1 or not title:
                raise ValueError("La entrada del índice no tiene un número o título de anejo válido.")
            _set_annex_index_text(
                paragraph, number, title, entry.get("href", ""),
                annex_styles["number"], annex_styles["title"],
            )
        else:
            _set_paragraph_text(paragraph, entry["text"], entry.get("href", ""))
        target = (
            f"ProjectMajorDocumentStart{entry['cover']}" if "cover" in entry
            else f"ProjectPlanStart{entry['plan']}" if "plan" in entry
            else targets.get(entry.get("page_href", entry.get("href")))
        )
        if target is not None:
            ET.SubElement(paragraph, _tag("text:tab"))
            link = ET.SubElement(paragraph, _tag("text:a"), {
                _tag("xlink:href"): f"#{target}", _tag("xlink:type"): "simple",
            })
            ET.SubElement(link, _tag("text:bookmark-ref"), {
                _tag("text:ref-name"): target, _tag("text:reference-format"): "page",
            }).text = "1"
        body.insert(insertion, paragraph)
        insertion += 1

    known_styles = root.find(_tag("office:automatic-styles"))
    for index, path in enumerate(links, 1):
        section = ET.Element(_tag("text:section"), {
            _tag("text:name"): f"Documento vinculado {index}",
        })
        ET.SubElement(section, _tag("text:section-source"), {
            _tag("xlink:href"): _master_link(path),
            _tag("text:filter-name"): "writer8",
        })
        with ZipFile(folder / path) as document:
            linked_root = ET.fromstring(document.read("content.xml"))
        linked_body = linked_root.find(f"{_tag('office:body')}/{_tag('office:text')}")
        if linked_body is None:
            raise ValueError(f"El documento vinculado no contiene texto ODF: {path.name}")
        source_styles = linked_root.find(_tag("office:automatic-styles"))
        if source_styles is not None:
            typography = [
                style for style in source_styles
                if style.get(_tag("style:name"), "").startswith("ProjectTypography_")
                or style.get(_tag("style:name")) in {
                    "ProjectAnnexHeadingNumber", "ProjectAnnexHeadingTitle", "PPTPContentsBreak",
                }
                or (style.get(_tag("style:family")) in {"paragraph", "table-cell"}
                    and style_role(style.get(_tag("style:name"), ""), odt=True) == "table_header")
            ]
            if typography:
                if known_styles is None:
                    known_styles = ET.Element(_tag("office:automatic-styles"))
                    body_index = list(root).index(root.find(_tag("office:body")))
                    root.insert(body_index, known_styles)
                known = {style.get(_tag("style:name")) for style in known_styles}
                known_styles.extend(
                    style for style in typography
                    if style.get(_tag("style:name")) not in known
                )
        cached_body = deepcopy(list(linked_body))
        for element in cached_body[:]:
            if (
                element.tag == _tag("text:section")
                and element.get(_tag("text:condition")) == f"ooow:{_MASTER_INDEX_FIELD} EQ 1"
            ):
                cached_body.remove(element)
            elif element.tag == _tag("text:user-field-decls"):
                for field in list(element):
                    if field.get(_tag("text:name")) == _MASTER_INDEX_FIELD:
                        element.remove(field)
                if not len(element):
                    cached_body.remove(element)
        if any(entry.get("cover") and entry.get("href") == _master_link(path) for entry in entries):
            for element in cached_body:
                for link in element.iter(_tag("text:a")):
                    href = link.get(_tag("xlink:href"), "")
                    if href and not href.startswith("#"):
                        link.set(_tag("xlink:href"), _master_link(path.parent / unquote(href)))
        section.extend(cached_body)
        page_break = ET.SubElement(body, _tag("text:p"))
        ET.SubElement(page_break, _tag("text:bookmark"), {
            _tag("text:name"): f"ProjectDocumentStart{index}",
        })
        body.append(section)


def _add_document_covers(root, entries: list[dict[str, str]], links: list[Path]) -> None:
    """Inserta portadas de documentos seleccionados antes de sus subdocumentos."""
    covers = [entry for entry in entries if "cover" in entry]
    if not covers:
        return
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    automatic = root.find(_tag("office:automatic-styles"))
    if body is None or automatic is None:
        raise ValueError("El maestro no contiene el cuerpo o los estilos de los documentos.")
    style = ET.SubElement(automatic, _tag("style:style"), {
        _tag("style:name"): "ProjectMajorCoverTitle", _tag("style:family"): "paragraph",
    })
    ET.SubElement(style, _tag("style:paragraph-properties"), {
        _tag("fo:text-align"): "end", _tag("fo:margin-top"): "0cm",
        _tag("fo:margin-bottom"): "0cm", _tag("fo:line-height"): "115%",
    })
    ET.SubElement(style, _tag("style:text-properties"), {
        _tag("fo:font-size"): "32pt", _tag("fo:font-weight"): "bold",
        _tag("style:font-size-asian"): "32pt", _tag("style:font-size-complex"): "32pt",
    })
    sections = [
        child for child in body if child.tag == _tag("text:section")
        and child.get(_tag("text:name"), "").startswith("Documento vinculado ")
    ]
    for entry in covers:
        number = entry["cover"]
        position_text = entry.get("cover_at", "")
        label, separator, title = entry["text"].partition(". ")
        if (
            not number.isdecimal() or not position_text.isdecimal()
            or int(position_text) > len(links) or not separator or not title.strip(". ")
        ):
            raise ValueError("La portada de documento no tiene un número, título o posición válido.")
        offset = int(position_text)
        position = list(body).index(sections[offset]) - 1 if offset < len(sections) else len(body)
        style_name = f"ProjectMajorCoverNumber{number}"
        number_style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): style_name, _tag("style:family"): "paragraph",
            _tag("style:master-page-name"): f"ProjectMajorCoverPage{number}",
        })
        ET.SubElement(number_style, _tag("style:paragraph-properties"), {
            _tag("fo:text-align"): "end", _tag("fo:margin-top"): "6cm",
            _tag("fo:margin-bottom"): "0cm", _tag("fo:line-height"): "115%",
            _tag("fo:break-before"): "page", _tag("fo:keep-with-next"): "always",
        })
        ET.SubElement(number_style, _tag("style:text-properties"), {
            _tag("fo:font-size"): "26pt", _tag("fo:font-weight"): "normal",
            _tag("style:font-size-asian"): "26pt", _tag("style:font-size-complex"): "26pt",
        })
        number_paragraph = ET.Element(_tag("text:p"), {_tag("text:style-name"): style_name})
        number_paragraph.text = label
        ET.SubElement(number_paragraph, _tag("text:bookmark"), {
            _tag("text:name"): f"ProjectMajorDocumentStart{number}",
        })
        title_paragraph = ET.Element(_tag("text:p"), {_tag("text:style-name"): "ProjectMajorCoverTitle"})
        title_paragraph.text = title.strip(". ").upper()
        body.insert(position, number_paragraph)
        body.insert(position + 1, title_paragraph)


def _plan_previews(
    entries: list[dict[str, str]], folder: Path, names: list[str],
) -> dict[str, tuple[str, bytes, float, float]]:
    """Renderiza la primera página de cada PDF para la vista inicial del maestro."""
    plans = [entry for entry in entries if "plan" in entry]
    if not plans:
        return {}
    import pypdfium2 as pdfium

    previews = {}
    used = set(names)
    root = folder.resolve(strict=True)
    for entry in plans:
        number = entry["plan"]
        href = entry.get("href", "")
        if not number.isdecimal() or number in previews or not href.startswith("../"):
            raise ValueError("Un plano no tiene número o vínculo PDF válido.")
        path = (root / unquote(href[3:])).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("El vínculo del plano queda fuera de la entrega documental.")
        try:
            document = pdfium.PdfDocument(path)
            try:
                if len(document) == 0:
                    raise ValueError(f"El PDF del plano no contiene páginas: {path.name}")
                page = document[0]
                try:
                    page_width, page_height = page.get_size()
                    if page_width <= 0 or page_height <= 0:
                        raise ValueError(f"El PDF del plano tiene dimensiones no válidas: {path.name}")
                    bitmap = page.render(scale=min(1.0, 2000 / max(page_width, page_height)))
                    try:
                        output = BytesIO()
                        bitmap.to_pil().save(output, format="PNG")
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            finally:
                document.close()
        except pdfium.PdfiumError as exc:
            raise ValueError(f"No se pudo leer el PDF del plano {path.name}: {exc}") from exc
        resource = f"Pictures/ProjectPlanPreview{number}.png"
        suffix = 2
        while resource in used:
            resource = f"Pictures/ProjectPlanPreview{number}_{suffix}.png"
            suffix += 1
        used.add(resource)
        previews[number] = (resource, output.getvalue(), page_width, page_height)
    return previews


def _add_plan_pages(
    root, entries: list[dict[str, str]], previews: dict[str, tuple[str, bytes, float, float]],
) -> None:
    """Inserta una página con un PDF gráfico enlazado por cada plano."""
    plans = [entry for entry in entries if "plan" in entry]
    if not plans:
        return
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    automatic = root.find(_tag("office:automatic-styles"))
    if body is None or automatic is None:
        raise ValueError("El maestro no contiene el cuerpo o los estilos de los planos.")
    cover = next((entry for entry in entries if entry.get("cover") == "2"), None)
    if cover is None or not cover.get("cover_at", "").isdecimal():
        raise ValueError("Los planos no tienen una portada documental válida.")
    cover_number = next((
        child for child in body
        if any(bookmark.get(_tag("text:name")) == "ProjectMajorDocumentStart2"
               for bookmark in child.iter(_tag("text:bookmark")))
    ), None)
    if cover_number is None:
        raise ValueError("Los planos no tienen una portada documental válida.")
    position = list(body).index(cover_number) + 2
    graphic_style = ET.SubElement(automatic, _tag("style:style"), {
        _tag("style:name"): "ProjectPlanGraphic", _tag("style:family"): "graphic",
    })
    ET.SubElement(graphic_style, _tag("style:graphic-properties"), {
        _tag("style:vertical-pos"): "top", _tag("style:vertical-rel"): "paragraph",
        _tag("style:horizontal-pos"): "center", _tag("style:horizontal-rel"): "paragraph",
    })
    for entry in plans:
        number = entry["plan"]
        href = entry.get("href", "")
        if not number.isdecimal() or not href:
            raise ValueError("Un plano no tiene número o vínculo PDF válido.")
        paragraph_style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): f"ProjectPlanParagraph{number}", _tag("style:family"): "paragraph",
            _tag("style:master-page-name"): f"ProjectPlanPage{number}",
        })
        ET.SubElement(paragraph_style, _tag("style:paragraph-properties"), {
            _tag("fo:break-before"): "page", _tag("fo:text-align"): "center",
            _tag("fo:margin-top"): "0pt", _tag("fo:margin-bottom"): "0pt",
        })
        paragraph = ET.Element(_tag("text:p"), {
            _tag("text:style-name"): f"ProjectPlanParagraph{number}",
        })
        paragraph.text = entry["text"]
        ET.SubElement(paragraph, _tag("text:bookmark"), {
            _tag("text:name"): f"ProjectPlanStart{number}",
        })
        preview, _, page_width, page_height = previews[number]
        scale = min(15 / page_width, 21.22 / page_height)
        frame = ET.SubElement(paragraph, _tag("draw:frame"), {
            _tag("draw:style-name"): "ProjectPlanGraphic", _tag("draw:name"): f"ProjectPlan{number}",
            _tag("text:anchor-type"): "char", _tag("svg:width"): f"{page_width * scale:.4f}cm",
            _tag("svg:height"): f"{page_height * scale:.4f}cm", _tag("draw:z-index"): "0",
        })
        for resource, mime in ((href, "application/pdf"), (preview, "image/png")):
            ET.SubElement(frame, _tag("draw:image"), {
                _tag("xlink:href"): resource, _tag("xlink:type"): "simple",
                _tag("xlink:show"): "embed", _tag("xlink:actuate"): "onLoad",
                _tag("draw:mime-type"): mime,
            })
        body.insert(position, paragraph)
        position += 1


def _add_document_indices(root, entries: list[dict[str, str]], links: list[Path]) -> None:
    """Inserta índices locales con referencias a las páginas reales del maestro."""
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    automatic = root.find(_tag("office:automatic-styles"))
    if body is None or automatic is None:
        raise ValueError("El maestro no contiene el cuerpo o los estilos de los índices.")
    title_style = next((
        style for style in automatic
        if style.get(_tag("style:name")) == "ReportContentsTitle"
    ), None)
    if title_style is None:
        raise ValueError("El maestro no contiene el estilo de título de los índices.")
    entry_style = next((
        style for style in automatic
        if style.get(_tag("style:name")) == "PPTPContents1"
    ), None)
    if entry_style is None:
        raise ValueError("El maestro no contiene el estilo de entradas de los índices.")
    labels = {
        entry["href"]: entry["text"]
        for entry in entries
        if entry.get("style") == "P20" and entry.get("href") and entry.get("text")
    }
    plan_items = [
        (entry["text"], entry["href"], f"ProjectPlanStart{entry['plan']}")
        for entry in entries if "plan" in entry
    ]
    budget_items = [
        (
            labels.get(_master_link(path), path.stem.upper()),
            _master_link(path),
            f"ProjectDocumentStart{index}",
        )
        for index, path in enumerate(links, 1)
        if path.parts and path.parts[0].startswith("DOC04")
    ]
    if plan_items or budget_items:
        index_style = deepcopy(entry_style)
        index_style.set(_tag("style:name"), "ProjectDocumentIndexEntry")
        automatic.append(index_style)
    for number, title, items in (
        (2, "ÍNDICE DE PLANOS", plan_items),
        (4, "ÍNDICE DEL DOCUMENTO Nº 4. PRESUPUESTO", budget_items),
    ):
        if not items or not any(entry.get("cover") == str(number) for entry in entries):
            continue
        cover = next((
            child for child in body
            if any(
                bookmark.get(_tag("text:name")) == f"ProjectMajorDocumentStart{number}"
                for bookmark in child.iter(_tag("text:bookmark"))
            )
        ), None)
        if cover is None:
            raise ValueError(f"El documento {number} no tiene una portada para su índice.")
        name = f"ProjectDocumentIndexTitle{number}"
        style = deepcopy(title_style)
        style.set(_tag("style:name"), name)
        style.set(_tag("style:master-page-name"), f"ProjectMajorCoverPage{number}")
        properties = style.find(_tag("style:paragraph-properties"))
        if properties is None:
            properties = ET.SubElement(style, _tag("style:paragraph-properties"))
        properties.set(_tag("fo:break-before"), "page")
        automatic.append(style)
        heading = ET.Element(_tag("text:p"), {_tag("text:style-name"): name})
        heading.text = title
        ET.SubElement(heading, _tag("text:bookmark"), {
            _tag("text:name"): f"ProjectDocumentIndexStart{number}",
        })
        position = list(body).index(cover) + 2
        body.insert(position, heading)
        position += 1
        for label, href, target in items:
            paragraph = ET.Element(_tag("text:p"), {
                _tag("text:style-name"): "ProjectDocumentIndexEntry",
            })
            _set_paragraph_text(paragraph, label, href)
            ET.SubElement(paragraph, _tag("text:tab"))
            link = ET.SubElement(paragraph, _tag("text:a"), {
                _tag("xlink:href"): f"#{target}", _tag("xlink:type"): "simple",
            })
            ET.SubElement(link, _tag("text:bookmark-ref"), {
                _tag("text:ref-name"): target, _tag("text:reference-format"): "page",
            }).text = "1"
            body.insert(position, paragraph)
            position += 1


def _add_annex_covers(root, entries: list[dict[str, str]], links: list[Path]) -> None:
    """Inserta portadas propias del maestro, fuera de las secciones vinculadas."""
    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
    automatic = root.find(_tag("office:automatic-styles"))
    if body is None or automatic is None:
        raise ValueError("El maestro no contiene el cuerpo o los estilos de los documentos.")
    annexes = {
        entry["href"]: entry for entry in entries if "annex_number" in entry
    }
    if not annexes:
        return
    title_style = ET.SubElement(automatic, _tag("style:style"), {
        _tag("style:name"): "ProjectAnnexCoverTitle",
        _tag("style:family"): "paragraph",
    })
    ET.SubElement(title_style, _tag("style:paragraph-properties"), {
        _tag("fo:text-align"): "end", _tag("fo:margin-top"): "0cm",
        _tag("fo:margin-bottom"): "0cm", _tag("fo:line-height"): "115%",
    })
    ET.SubElement(title_style, _tag("style:text-properties"), {
        _tag("fo:font-size"): "32pt", _tag("fo:font-weight"): "bold",
        _tag("style:font-size-asian"): "32pt", _tag("style:font-size-complex"): "32pt",
    })
    sections = {
        child.get(_tag("text:name")): child for child in body
        if child.tag == _tag("text:section")
    }
    for index, path in enumerate(links, 1):
        entry = annexes.get(_master_link(path))
        if entry is None:
            continue
        number = entry["annex_number"]
        title = entry.get("annex_title", "").strip()
        if not number.isdecimal() or int(number) < 1 or not title:
            raise ValueError("La portada de un anejo no tiene número o título válido.")
        section = sections[f"Documento vinculado {index}"]
        position = list(body).index(section) - 1
        number_style = ET.SubElement(automatic, _tag("style:style"), {
            _tag("style:name"): f"ProjectAnnexCoverNumber{index}",
            _tag("style:family"): "paragraph",
            _tag("style:master-page-name"): f"ProjectDocumentPage{index}",
        })
        ET.SubElement(number_style, _tag("style:paragraph-properties"), {
            _tag("fo:break-before"): "page", _tag("fo:keep-with-next"): "always",
            _tag("fo:text-align"): "end", _tag("fo:margin-top"): "6cm",
            _tag("fo:margin-bottom"): "0cm", _tag("fo:line-height"): "115%",
        })
        ET.SubElement(number_style, _tag("style:text-properties"), {
            _tag("fo:font-size"): "26pt", _tag("fo:font-weight"): "normal",
            _tag("style:font-size-asian"): "26pt", _tag("style:font-size-complex"): "26pt",
        })
        number_paragraph = ET.Element(_tag("text:p"), {
            _tag("text:style-name"): f"ProjectAnnexCoverNumber{index}",
        })
        number_paragraph.text = f"ANEJO Nº {number}"
        page_break = body[position]
        for bookmark in list(page_break.findall(_tag("text:bookmark"))):
            page_break.remove(bookmark)
            number_paragraph.append(bookmark)
        title_paragraph = ET.Element(_tag("text:p"), {
            _tag("text:style-name"): "ProjectAnnexCoverTitle",
        })
        title_paragraph.text = title.upper()
        body.insert(position, number_paragraph)
        body.insert(position + 1, title_paragraph)


def write_project_master(
    source: Path | None,
    output: Path,
    *,
    fields: dict[str, str],
    index_entries: list[dict[str, str]],
    traceability: Sequence[TraceabilityRow],
    links: list[Path],
    folder: Path,
    text_styles=None,
    logo: Path | None = None,
    document_control_text: str = DOCUMENT_CONTROL_TEXT,
    include_pending_macros: bool = True,
) -> None:
    """Construye el ODM con una plantilla elegida o una base sin cabecera ni pie."""
    if source is not None and not source.is_file():
        raise FileNotFoundError(f"Falta la plantilla del documento maestro: {source}")
    if logo is not None and not logo.is_file():
        raise FileNotFoundError(f"Falta el logo de la plantilla del documento maestro: {logo}")
    if source is None:
        from odt_reports import _OdtReport

        blank = BytesIO()
        _OdtReport("", "", "").write(blank)
        blank.seek(0)
        template_source = blank
    else:
        template_source = source

    sample_title = (
        "GEX2026/36718 – Proyecto de Construcción - Glorieta en cruce Ronda del Valle "
        "con calles María Zambrano y Juan Manuel de Aréjula en Lucena (Córdoba)."
    )
    replacements = {
        **fields,
        sample_title: fields.get("{{título}}", ""),
        "{{logo}}": "",
        "{{no_pagina}}": "",
    }
    footer_titles = _document_footer_titles(index_entries, links)
    master_page_names = [
        f"ProjectDocumentPage{index}" for index in range(1, len(footer_titles) + 1)
    ]
    document_names = {"1": "MEMORIA", "2": "PLANOS", "3": "PPTP", "4": "PRESUPUESTO"}
    extra_pages = [
        (f"ProjectMajorCoverPage{entry['cover']}",
         f"DOCUMENTO Nº {entry['cover']} - {document_names[entry['cover']]}")
        for entry in index_entries if entry.get("cover") in document_names
    ]
    from budget_reports import REPORT_NAMES

    price_report = REPORT_NAMES[1].upper()
    price_links = {
        entry.get("href") for entry in index_entries
        if entry.get("text", "").strip().rstrip(". ").upper() == price_report
    }
    has_price_report = False
    for index, path in enumerate(links):
        if path.parts[0].startswith("DOC04") and _master_link(path) in price_links:
            extra_pages.extend(
                (f"{_BUDGET_PRICE_PAGE_PREFIX}{section}", footer_titles[index])
                for section in (1, 2)
            )
            master_page_names[index] = f"{_BUDGET_PRICE_PAGE_PREFIX}1"
            has_price_report = True
            break
    for entry in index_entries:
        if "plan" in entry:
            number, _, title = entry["text"].partition(". ")
            extra_pages.append((
                f"ProjectPlanPage{entry['plan']}",
                f"DOCUMENTO Nº 2 - {number} - {title}",
            ))
    with ZipFile(template_source) as original, ZipFile(output, "w", ZIP_DEFLATED) as result:
        names = original.namelist()
        plan_previews = _plan_previews(index_entries, folder, names)
        library_path = f"Basic/{LIBRARY_NAME}/script-lb.xml"
        macros = macro_entries(
            original.read("Basic/script-lc.xml") if "Basic/script-lc.xml" in names else None,
            original.read(library_path) if library_path in names else None,
        ) if include_pending_macros else {}
        template_content = ET.fromstring(original.read("content.xml"))
        template_styles = ET.fromstring(original.read("styles.xml"))
        if source is None:
            for page in template_styles.iter(_tag("style:master-page")):
                for section in list(page):
                    if section.tag.rsplit("}", 1)[-1].startswith(("header", "footer")):
                        page.remove(section)
        traceability_page, index_page, document_page = _prepare_master_sections(
            template_content, template_styles, has_cover=source is not None,
        )
        _merge_index_source_styles(template_styles, links, folder)
        logo_resource = _logo_resource_name(original.namelist()) if logo is not None else None
        logo_size = None
        if logo is not None:
            logo_data, _, width, height = _read_default_report_logo(str(logo))
            logo_size = (width, height)
        result.writestr("mimetype", _MASTER_MIME, compress_type=ZIP_STORED)
        for name in names:
            if name == "mimetype" or name in macros:
                continue
            data = original.read(name)
            if name in {"content.xml", "styles.xml"}:
                root = template_content if name == "content.xml" else template_styles
                page_paragraphs = {
                    index for index, paragraph in enumerate(root.iter(_tag("text:p")))
                    if "{{no_pagina}}" in "".join(paragraph.itertext())
                }
                if name == "styles.xml" and logo_resource is not None and logo_size is not None:
                    _insert_template_logos(root, logo_resource, logo_size)
                root = replace_template_fields(root, replacements)
                if name == "content.xml":
                    _fill_traceability(root, traceability, introduction=document_control_text)
                    _append_index_and_sections(root, index_entries, links, folder)
                    _add_page_number_fields(root, page_paragraphs)
                    if text_styles:
                        data = _style_content(
                            ET.tostring(root, encoding="utf-8"), text_styles,
                        )
                        root = ET.fromstring(data)
                    _style_traceability(root, text_styles)
                    _style_document_page_breaks(root, master_page_names)
                    _add_document_covers(root, index_entries, links)
                    _add_annex_covers(root, index_entries, links)
                    if plan_previews:
                        _add_plan_pages(root, index_entries, plan_previews)
                    _add_document_indices(root, index_entries, links)
                    root.set("xmlns:ooow", _WRITER_NAMESPACE)
                    body = root.find(f"{_tag('office:body')}/{_tag('office:text')}")
                    if body is None:
                        raise ValueError("El maestro no contiene un cuerpo de texto ODF.")
                    declarations = body.find(_tag("text:user-field-decls"))
                    if declarations is None:
                        declarations = ET.Element(_tag("text:user-field-decls"))
                        body.insert(0, declarations)
                    existing = next((
                        field for field in declarations
                        if field.get(_tag("text:name")) == _MASTER_INDEX_FIELD
                    ), None)
                    if existing is not None:
                        declarations.remove(existing)
                    ET.SubElement(declarations, _tag("text:user-field-decl"), {
                        _tag("text:name"): _MASTER_INDEX_FIELD,
                        _tag("office:value-type"): "float",
                        _tag("office:value"): "1",
                    })
                    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                    result.writestr(name, data)
                    continue
                else:
                    _add_page_number_fields(root, page_paragraphs)
                    _set_template_section_footers(
                        root, traceability_page, index_page,
                    )
                    _add_document_master_pages(
                        root, footer_titles, extra_pages, base_page_name=document_page,
                    )
                    if has_price_report:
                        _add_budget_price_headers(root)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif name == "META-INF/manifest.xml":
                manifest = ET.fromstring(data)
                root_entry = next(
                    (entry for entry in manifest
                     if entry.get(_tag("manifest:full-path")) == "/"),
                    None,
                )
                if root_entry is None:
                    raise ValueError("El paquete de la plantilla no declara su tipo de documento.")
                root_entry.set(_tag("manifest:media-type"), _MASTER_MIME)
                if logo_resource is not None:
                    ET.SubElement(manifest, _tag("manifest:file-entry"), {
                        _tag("manifest:full-path"): logo_resource,
                        _tag("manifest:media-type"): "image/jpeg",
                    })
                for resource, _, _, _ in plan_previews.values():
                    ET.SubElement(manifest, _tag("manifest:file-entry"), {
                        _tag("manifest:full-path"): resource,
                        _tag("manifest:media-type"): "image/png",
                    })
                declared_paths = {
                    entry.get(_tag("manifest:full-path")) for entry in manifest
                }
                macro_paths = [
                    ("Basic/", "application/vnd.sun.star.basic-library"),
                    *((path, "text/xml") for path in macros),
                ] if macros else []
                for path, media_type in macro_paths:
                    if path not in declared_paths:
                        ET.SubElement(manifest, _tag("manifest:file-entry"), {
                            _tag("manifest:full-path"): path,
                            _tag("manifest:media-type"): media_type,
                        })
                data = ET.tostring(manifest, encoding="utf-8", xml_declaration=True)
            elif name == "meta.xml":
                metadata = ET.fromstring(data)
                title = metadata.find(f".//{_tag('dc:title')}")
                if title is not None:
                    title.text = fields.get("{{título}}", "")
                data = ET.tostring(metadata, encoding="utf-8", xml_declaration=True)
            result.writestr(name, data)
        if logo_resource is not None and logo_size is not None:
            result.writestr(logo_resource, logo_data)
        for resource, data, _, _ in plan_previews.values():
            result.writestr(resource, data)
        for path, data in macros.items():
            result.writestr(path, data)


def renumber_annex(path: Path, previous: int, current: int) -> None:
    """Actualiza el número del anejo en títulos, pies y metadatos de un ODT."""
    if previous == current:
        return
    fields = {}
    for label in ("ANEJO Nº", "ANEJO N.º", "ANEJO N°", "ANEJO"):
        for separator in (" ", ""):
            fields[f"{label}{separator}{previous}"] = f"{label}{separator}{current}"
    temporary = path.with_suffix(path.suffix + ".tmp")
    with ZipFile(path) as original, ZipFile(temporary, "w", ZIP_DEFLATED) as result:
        for name in original.namelist():
            data = original.read(name)
            if name.endswith(".xml"):
                root = ET.fromstring(data)
                root = replace_template_fields(root, fields)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            result.writestr(name, data, compress_type=(
                ZIP_STORED if name == "mimetype" else ZIP_DEFLATED
            ))
    temporary.replace(path)
