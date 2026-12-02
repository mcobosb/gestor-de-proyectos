"""Cálculo y generación de documentación de contratos específicos SDA."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
import json
from pathlib import Path
import re
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "plantilla.odt"
DEFAULT_TARIFF = ROOT / "tarifa.csv"
CATEGORIES = ROOT / "categorias_sda.csv"
DELEGATIONS = ROOT / "delegaciones.txt"

FIELDS = (
    "Tipo_de_Contrato", "Delegacion", "Categoria_SDA", "Asunto",
    "Desglose_del_precio", "Plazo_de_ejecucion", "Aplicacion_presupuestaria",
    "Objeto_del_contrato", "Lugar_de_Ejecucion", "Unidad_Tramitadora",
    "Departamento_factura_no_FACe", "Documentacion_a_presentar",
    "Condiciones_especiales_ejecucion", "Responsable_del_contrato",
)
MARKERS = {
    "costes_directos_indirectos": "Desglose, si procede, de costes directos",
    "costes_salariales": "Indicación, si procede, de los costes salariales",
    "otra_documentacion": "Otra documentación técnica",
}
PARAGRAPH = re.compile(r"<text:p(?: [^>]*[^/>])?>(?:(?!</text:p>).)*</text:p>", re.S)
STYLES = (
    '<style:style style:name="TablaPres" style:family="table"><style:table-properties '
    'style:width="17cm" table:align="margins"/></style:style>'
    '<style:style style:name="CeldaT" style:family="table-cell"><style:table-cell-properties '
    'fo:padding="0.08cm" fo:border="0.5pt solid #000000"/></style:style>'
    '<style:style style:name="CeldaTH" style:family="table-cell"><style:table-cell-properties '
    'fo:padding="0.08cm" fo:border="0.5pt solid #000000" fo:background-color="#d9d9d9"/></style:style>'
    '<style:style style:name="ParT" style:family="paragraph"><style:text-properties '
    'fo:font-size="8pt"/></style:style>'
    '<style:style style:name="ParT_R" style:family="paragraph"><style:paragraph-properties '
    'fo:text-align="end"/><style:text-properties fo:font-size="8pt"/></style:style>'
)


@dataclass(frozen=True)
class Tariff:
    """Columnas y líneas de una tarifa SDA."""

    columns: tuple[str, ...]
    price_column: str
    rows: tuple[dict[str, str], ...]


def number(value: object, label: str) -> Decimal:
    """Interpreta un importe o cantidad y rechaza valores no finitos."""
    text = str(value).strip().replace(",", ".")
    try:
        result = Decimal(text or "0")
    except InvalidOperation as exc:
        raise ValueError(f"{label}: introduce un número válido.") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{label}: introduce un número no negativo y finito.")
    return result


def money(value: Decimal) -> str:
    """Formatea euros con el mismo redondeo y separadores que la aplicación SDA."""
    try:
        rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except DecimalException as exc:
        raise ValueError("El importe es demasiado grande para calcularlo.") from exc
    return f"{rounded:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def load_tariff(path: Path = DEFAULT_TARIFF) -> Tariff:
    """Carga una tarifa CSV y valida sus identificadores y precios."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=";", strict=True)
            columns = tuple(reader.fieldnames or ())
            if len(set(columns)) != len(columns) or "id" not in columns:
                raise ValueError("La tarifa debe tener columnas únicas y una columna id.")
            price_columns = [column for column in columns if column.casefold().startswith("precio")]
            if len(price_columns) != 1:
                raise ValueError("La tarifa debe contener una única columna de precio.")
            rows = list(reader)
    except csv.Error as exc:
        raise ValueError(f"No se puede leer la tarifa CSV: {exc}") from exc
    if not rows:
        raise ValueError("La tarifa está vacía.")
    identifiers: set[str] = set()
    for row in rows:
        if None in row or any(value is None for value in row.values()):
            raise ValueError("La tarifa contiene una fila con columnas incompletas.")
        identifier = row["id"].strip()
        if not identifier or identifier in identifiers:
            raise ValueError(f"Identificador de tarifa vacío o duplicado: {identifier!r}.")
        identifiers.add(identifier)
        row["id"] = identifier
        if not row[price_columns[0]].strip():
            raise ValueError(f"Falta el precio de la línea {identifier}.")
        number(row[price_columns[0]], f"Precio de la línea {identifier}")
    return Tariff(columns, price_columns[0], tuple(rows))


def load_categories() -> list[dict[str, str]]:
    """Lee las categorías SDA incluidas con la utilidad."""
    try:
        with CATEGORIES.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=";", strict=True)
            if not {"tipo", "expediente", "categoria", "cpvs"}.issubset(reader.fieldnames or ()):
                raise ValueError("El catálogo SDA no contiene las columnas necesarias.")
            return list(reader)
    except csv.Error as exc:
        raise ValueError(f"No se puede leer el catálogo SDA: {exc}") from exc


def load_delegations() -> list[str]:
    """Lee las delegaciones disponibles en el catálogo."""
    return [line.strip() for line in DELEGATIONS.read_text(encoding="utf-8").splitlines() if line.strip()]


def calculate(data: dict, tariff: Tariff) -> tuple[list[dict], list[tuple[str, str]]]:
    """Calcula cada línea, el IVA y el valor estimado del contrato."""
    rows = {row["id"]: row for row in tariff.rows}
    lines: list[dict] = []
    seen: set[str] = set()
    base = Decimal("0")
    selected = data.get("lineas", [])
    if not isinstance(selected, list):
        raise ValueError("Las líneas seleccionadas deben formar una lista.")
    for item in selected:
        if not isinstance(item, dict):
            raise ValueError("Una línea seleccionada no es válida.")
        identifier = str(item.get("id", ""))
        if identifier in seen or identifier not in rows:
            raise ValueError(f"Línea de tarifa duplicada o inexistente: {identifier}.")
        seen.add(identifier)
        quantity = number(item.get("cantidad", ""), f"Cantidad de la línea {identifier}")
        if quantity == 0:
            continue
        row = rows[identifier]
        price = number(row[tariff.price_column], f"Precio de la línea {identifier}")
        try:
            amount = (quantity * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            base += amount
        except DecimalException as exc:
            raise ValueError(f"El importe de la línea {identifier} es demasiado grande.") from exc
        lines.append({"id": identifier, "fila": row, "cantidad": quantity, "precio": price, "importe": amount})
    if not lines:
        raise ValueError("Selecciona al menos una unidad de la tarifa.")
    vat_percent = number(data.get("iva_pct", "21"), "IVA")
    try:
        vat = (base * vat_percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        extras = sum(
            (number(data.get(key, "0"), key.replace("_", " ")) for key in
             ("prorrogas", "modificaciones", "opciones_mejoras")),
            Decimal("0"),
        )
        return lines, [
            ("Presupuesto base de licitación (sin IVA)", money(base)),
            (f"IVA ({money(vat_percent)} %)", money(vat)),
            ("Presupuesto base de licitación (IVA incluido)", money(base + vat)),
            ("Valor estimado del contrato (sin IVA)", money(base + extras)),
        ]
    except DecimalException as exc:
        raise ValueError("Los importes son demasiado grandes para calcularlos.") from exc


def _xml_text(value: str) -> str:
    """Escapa texto y rechaza caracteres que no admite XML."""
    if any(ord(char) < 32 and char not in "\t\n\r" for char in value):
        raise ValueError("El texto contiene caracteres no admitidos en el documento.")
    return escape(value)


def _fields(xml: str, values: dict[str, str]) -> str:
    """Actualiza las declaraciones y las apariciones visibles de los campos."""
    for name, value in values.items():
        declaration = re.compile(
            rf'(<text:user-field-decl [^>]*office:string-value=")[^"]*("[^>]*text:name="{re.escape(name)}")'
        )
        attribute = _xml_text(value).replace('"', "&quot;").replace("\n", "&#10;").replace("\r", "&#13;")
        xml, count = declaration.subn(lambda match: match.group(1) + attribute + match.group(2), xml)
        if not count:
            raise ValueError(f"La plantilla SDA no contiene el campo {name}.")
        content = _xml_text(value).replace("\n", "<text:line-break/>")
        xml = re.sub(
            rf'(<text:user-field-get text:name="{re.escape(name)}">).*?(</text:user-field-get>)',
            lambda match: match.group(1) + content + match.group(2), xml, flags=re.S,
        )
    return xml


def _paragraphs(value: str, opening: str) -> str:
    """Genera párrafos con el estilo del marcador sustituido."""
    return "".join(f"{opening}{_xml_text(line)}</text:p>" for line in value.splitlines() if line.strip())


def _replace_marker(xml: str, marker: str, replacement) -> str:
    """Sustituye el único párrafo que contiene un marcador de la plantilla."""
    count = 0

    def replace(match):
        """Conserva el estilo del párrafo cuando se reemplaza el marcador."""
        nonlocal count
        paragraph = match.group(0)
        if "&lt;&lt;" not in paragraph or marker not in paragraph:
            return paragraph
        count += 1
        return replacement(re.match(r"<text:p[^>]*>", paragraph).group(0))

    result = PARAGRAPH.sub(replace, xml)
    if count != 1:
        raise ValueError(f"La plantilla SDA debe contener una vez el marcador: {marker}.")
    return result


def _table(lines: list[dict], tariff: Tariff, summary: list[tuple[str, str]]) -> str:
    """Genera la tabla editable de presupuesto y resumen."""
    columns = [
        column for column in tariff.columns
        if column.casefold() != "id" and column != tariff.price_column
        and any(line["fila"].get(column, "").strip() for line in lines)
    ]
    headers = [column.replace("_", " ").capitalize() for column in columns]
    headers += ["Cantidad", "Precio unitario", "Importe"]

    def cell(text: str, header: bool = False, right: bool = False, span: int = 1) -> str:
        """Crea una celda ODT con su alineación y estilo."""
        span_attr = f' table:number-columns-spanned="{span}"' if span > 1 else ""
        style = "CeldaTH" if header else "CeldaT"
        paragraph = "ParT_R" if right else "ParT"
        return (
            f'<table:table-cell table:style-name="{style}"{span_attr} office:value-type="string">'
            f'<text:p text:style-name="{paragraph}">{_xml_text(text)}</text:p></table:table-cell>'
        )

    count = len(headers)
    parts = ['<table:table table:name="TablaPresupuesto" table:style-name="TablaPres">']
    parts.append(f'<table:table-column table:number-columns-repeated="{count}"/>')
    parts.append('<table:table-header-rows><table:table-row>' +
                 "".join(cell(header, header=True) for header in headers) +
                 '</table:table-row></table:table-header-rows>')
    for line in lines:
        values = [cell(line["fila"].get(column, "")) for column in columns]
        values += [
            cell(format(line["cantidad"].normalize(), "f").replace(".", ","), right=True),
            cell(money(line["precio"]) + " €", right=True),
            cell(money(line["importe"]) + " €", right=True),
        ]
        parts.append("<table:table-row>" + "".join(values) + "</table:table-row>")
    for label, amount in summary:
        parts.append("<table:table-row>" + cell(label, True, True, count - 1) +
                     "<table:covered-table-cell/>" * (count - 2) +
                     cell(amount + " €", True, True) + "</table:table-row>")
    parts.append("</table:table>")
    return "".join(parts)


def render_document(data: dict, tariff: Tariff, lines: list[dict], summary: list[tuple[str, str]]) -> bytes:
    """Rellena la plantilla y devuelve un ODT sin modificar el original."""
    try:
        with ZipFile(TEMPLATE) as source:
            xml = source.read("content.xml").decode("utf-8")
            styles = source.read("styles.xml").decode("utf-8")
            values = {name: str(data.get(name, "")).strip() for name in FIELDS}
            values["Valor_estimado_sin_IVA"] = summary[3][1]
            values["Presupuesto_base_con_IVA"] = summary[2][1]
            header_values = {key: str(data.get(key, "")).strip() for key in ("Agno", "Num_expediente")}
            department = values["Departamento_factura_no_FACe"]
            if department:
                pattern = r'(eligiendo como Departamento</text:span>.*?<text:user-field-get text:name=")Delegacion(">)'
                xml, count = re.subn(pattern, r"\1Departamento_factura_no_FACe\2", xml, count=1, flags=re.S)
                if count != 1:
                    raise ValueError("No se encuentra el campo de departamento en la plantilla SDA.")
            xml = _fields(xml, {**values, **header_values})
            styles = _fields(styles, header_values)
            for key, marker in MARKERS.items():
                xml = _replace_marker(
                    xml, marker, lambda opening, value=str(data.get(key, "")): _paragraphs(value, opening),
                )
            table = _table(lines, tariff, summary)
            xml = _replace_marker(xml, "Tabla de elementos y unidades", lambda opening: table)
            characteristics = str(data.get("caracteristicas_lotes", "")).strip()
            if characteristics:
                xml, count = re.subn(
                    r"<text:list [^>]*>(?:(?!</text:list>).)*Elemento/Lote</text:p></text:list-header></text:list>",
                    lambda match: match.group(0) + _paragraphs(characteristics, '<text:p text:style-name="P48">'),
                    xml, count=1, flags=re.S,
                )
                if count != 1:
                    raise ValueError("No se encuentra el apartado de características en la plantilla SDA.")
            if "</office:automatic-styles>" not in xml:
                raise ValueError("La plantilla SDA no contiene estilos automáticos.")
            xml = xml.replace("</office:automatic-styles>", STYLES + "</office:automatic-styles>", 1)
            ElementTree.fromstring(xml)
            ElementTree.fromstring(styles)
            output = BytesIO()
            with ZipFile(output, "w") as target:
                for entry in source.infolist():
                    content = source.read(entry.filename)
                    if entry.filename == "content.xml":
                        content = xml.encode("utf-8")
                    elif entry.filename == "styles.xml":
                        content = styles.encode("utf-8")
                    target.writestr(entry, content)
            return output.getvalue()
    except (BadZipFile, KeyError, UnicodeError, ElementTree.ParseError) as exc:
        raise ValueError(f"La plantilla SDA no es válida: {exc}") from exc


def safe_name(text: str, maximum: int = 50) -> str:
    """Evita separadores y caracteres no válidos en nombres de Windows."""
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", text).strip(" .")
    return re.sub(r"\s+", " ", text)[:maximum].strip(" .")


def generate(data: dict, tariff: Tariff, destination: Path) -> Path:
    """Crea un expediente versionado con su ODT y datos JSON."""
    lines, summary = calculate(data, tariff)
    document = render_document(data, tariff, lines, summary)
    if not destination.is_dir():
        raise ValueError("Selecciona una carpeta de destino existente.")
    expedition = (
        safe_name(f"GEX {data.get('Agno', '')}-{data.get('Num_expediente', '')}")
        if data.get("Num_expediente") else "Sin expediente"
    )
    base = f"{expedition} - {safe_name(str(data.get('Asunto', ''))) or 'Sin asunto'}"
    version = 1
    while True:
        identifier = base if version == 1 else f"{base} (v{version})"
        folder = destination / identifier
        try:
            folder.mkdir()
            break
        except FileExistsError:
            version += 1
    filename = f"918_2-Documento tecnico licitacion - {identifier}.odt"
    saved = {
        "id": identifier, "fecha": datetime.now().isoformat(timespec="seconds"),
        "archivo": filename, "datos": data,
        "lineas_calculadas": [
            {"id": line["id"], "cantidad": str(line["cantidad"]),
             "precio_unitario": str(line["precio"]), "importe": str(line["importe"]),
             **{key: value for key, value in line["fila"].items() if key != "id"}}
            for line in lines
        ],
        "resumen": dict(summary),
    }
    odt = folder / filename
    record = folder / "datos.json"
    created: list[Path] = []
    try:
        serialized = json.dumps(saved, ensure_ascii=False, indent=2)
        with odt.open("xb") as stream:
            created.append(odt)
            stream.write(document)
        with record.open("x", encoding="utf-8") as stream:
            created.append(record)
            stream.write(serialized)
    except (OSError, TypeError, ValueError):
        for path in created:
            path.unlink()
        folder.rmdir()
        raise
    return folder


def history(destination: Path, query: str = "") -> list[tuple[Path, dict]]:
    """Busca expedientes guardados en la carpeta seleccionada."""
    if not destination.is_dir():
        raise ValueError("Selecciona una carpeta de destino existente.")
    records = []
    for folder in destination.iterdir():
        record = folder / "datos.json"
        if not folder.is_dir() or not record.is_file():
            continue
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or not isinstance(data.get("datos"), dict)
                    or not isinstance(data.get("resumen"), dict)):
                raise ValueError("El historial no contiene los datos del expediente.")
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError(f"No se puede leer el historial {record}: {exc}") from exc
        text = json.dumps(data, ensure_ascii=False).casefold()
        if all(word in text for word in query.casefold().split()):
            records.append((folder, data))
    return sorted(records, key=lambda item: item[0].stat().st_mtime, reverse=True)
