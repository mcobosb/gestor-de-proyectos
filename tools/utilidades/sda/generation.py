"""Cálculo y generación de documentación de contratos específicos SDA."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_UP
from html import unescape
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import TYPE_CHECKING, Callable
from uuid import uuid4
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile

from tools._library_history import add_revision
from tools._shared.document_layout import TABLE_ALTERNATE_BACKGROUND

if TYPE_CHECKING:
    from budget_reports import ReportSettings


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
OPTIONAL_FIELDS = (
    "Nombre_expediente", "requisitos_tecnicos", "condiciones_ofertas",
    "caracteristicas_lotes", "mejoras_tecnicas", "costes_directos_indirectos",
    "costes_salariales", "otra_documentacion", "total_sin_iva",
)
BILLING_FIELDS = (
    "Oficina_contable", "Organo_gestor", "Unidad_Tramitadora",
    "Departamento_factura_no_FACe", "Url_FACE", "Url_sede",
)
LOTS_HEADING = "Características comunes a todos los elementos o lotes"
CONTRACT_VALUE_TEXT = (
    "El valor del presente contrato se ha determinado mediante la medición y presupuesto del material "
    "necesario para la ejecución de las actuaciones indicadas y que se incluye en el programa del expediente."
)
PARAGRAPH = re.compile(r"<text:p(?: [^>]*[^/>])?>(?:(?!</text:p>).)*</text:p>", re.S)
DEFAULT_COMPETENCE = (
    "La actuación objeto de este contrato responde a una necesidad municipal vinculada al "
    "ejercicio de las competencias de este Ayuntamiento. Su alcance, finalidad y relación con "
    "las actuaciones municipales deberán concretarse en el expediente.\n\n"
    "La contratación se propone para disponer de los suministros, servicios u obras necesarios "
    "para atender dicha necesidad, previa justificación de la insuficiencia o falta de adecuación "
    "de los medios propios cuando resulte exigible. La financiación se imputará a las aplicaciones "
    "presupuestarias que correspondan, previa comprobación de la existencia de crédito adecuado y suficiente.\n\n"
    "Fundamentación jurídica y competencial\n\n"
    "La competencia municipal deberá identificarse y justificarse según el objeto concreto del "
    "contrato. A tal efecto podrán valorarse, cuando resulten aplicables, la Ley 7/1999, de 29 de "
    "septiembre, de Bienes de las Entidades Locales de Andalucía, y la Ley 5/2010, de 11 de junio, "
    "de Autonomía Local de Andalucía, en particular las competencias previstas en su artículo 9.\n\n"
    "La preparación y adjudicación del contrato se ajustarán a la Ley 9/2017, de 8 de noviembre, "
    "de Contratos del Sector Público, y a las condiciones del sistema dinámico de adquisición y "
    "del documento de licitación aplicables. Antes de utilizar este texto deben concretarse los "
    "hechos del expediente y comprobarse la vigencia y aplicabilidad de las referencias citadas."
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


def quantity_text(value: Decimal) -> str:
    """Conserva la precisión de la medición sin reducirla a céntimos."""
    integer, _, fraction = format(value, "f").partition(".")
    fraction = fraction.rstrip("0").ljust(2, "0")
    return f"{integer},{fraction}"


def load_tariff(path: Path) -> Tariff:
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


def description(row: dict[str, str]) -> str:
    """Obtiene el texto de la partida sin inventar requisitos de ensayo."""
    text = row.get("descripcion", "").strip()
    if not text:
        assay = row.get("ensayo", "").strip()
        material = row.get("material", "").strip()
        text = f"Ensayo: {assay}." if assay else "Ensayo de la tarifa."
        if material:
            text += f" Material: {material}."
    method = row.get("metodologia", "").strip()
    if method and method not in text:
        text += f" Metodología: {method}."
    observations = row.get("observaciones", "").strip()
    if observations and observations not in text:
        text += f" Observaciones: {observations}."
    for key, value in row.items():
        if (key not in {"id", "material", "ensayo", "metodologia", "unidad",
                        "observaciones", "descripcion"} and not key.casefold().startswith("precio")
                and value.strip() and value.strip() not in text):
            text += f" {key.replace('_', ' ').capitalize()}: {value.strip()}."
    return text


def save_tariff(path: Path, tariff: Tariff, descriptions: dict[str, str]) -> Tariff:
    """Guarda el CSV completo de forma atómica, incorporando descripciones."""
    columns = tariff.columns if "descripcion" in tariff.columns else (*tariff.columns, "descripcion")
    rows = [
        {**row, "descripcion": descriptions.get(row["id"], description(row))}
        for row in tariff.rows
    ]
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=columns, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return load_tariff(path)


def save_tariff_revision(
    path: Path, tariff: Tariff, rows: list[dict[str, str]], *,
    original: bytes, history_original: bytes | None,
    author: str, change_date: str, change: str,
) -> Tariff:
    """Valida y guarda la tarifa junto con su registro de cambios."""
    history_path = path.with_name("tarifa_historial.md")
    history_text = history_original.decode("utf-8-sig") if history_original is not None else ""
    updated_history = add_revision(history_text, author, change_date, change).encode("utf-8")
    staged: list[Path] = []
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False,
        ) as stream:
            csv_temp = Path(stream.name)
            staged.append(csv_temp)
            writer = csv.DictWriter(stream, fieldnames=tariff.columns, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
        validated = load_tariff(csv_temp)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            history_temp = Path(stream.name)
            staged.append(history_temp)
            stream.write(updated_history)
        rollback = None
        if history_original is not None:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                rollback = Path(stream.name)
                staged.append(rollback)
                stream.write(history_original)
        current_history = history_path.read_bytes() if history_path.exists() else None
        if path.read_bytes() != original or current_history != history_original:
            raise ValueError("La tarifa o su historial han cambiado en disco. Vuelve a abrir el editor.")
        os.replace(history_temp, history_path)
        try:
            os.replace(csv_temp, path)
        except OSError as exc:
            try:
                if rollback is None:
                    history_path.unlink()
                else:
                    os.replace(rollback, history_path)
            except OSError as rollback_error:
                raise OSError(
                    f"No se guardó la tarifa y no se pudo restaurar su historial: {rollback_error}"
                ) from exc
            raise
        return validated
    finally:
        for temporary in staged:
            temporary.unlink(missing_ok=True)


def load_categories(path: Path) -> list[dict[str, str]]:
    """Lee las categorías SDA incluidas con la utilidad."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=";", strict=True)
            if not {"tipo", "expediente", "categoria", "cpvs"}.issubset(reader.fieldnames or ()):
                raise ValueError("El catálogo SDA no contiene las columnas necesarias.")
            return list(reader)
    except csv.Error as exc:
        raise ValueError(f"No se puede leer el catálogo SDA: {exc}") from exc


def load_delegations(path: Path) -> list[str]:
    """Lee las delegaciones disponibles en el catálogo."""
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def prepare_library(folder: Path, selected_template: Path | None = None) -> None:
    """Organiza una biblioteca antigua sin sobrescribir ni perder sus recursos."""
    if not folder.is_dir():
        raise ValueError(f"La carpeta de biblioteca SDA no existe: {folder}")
    folder = folder.resolve()
    files = [
        ("tarifa.csv", "Datos"), ("categorias_sda.csv", "Datos"),
        ("delegaciones.txt", "Datos"), ("plantilla.odt", "Plantilla"),
    ]
    if (folder / "datos_facturacion.json").is_file():
        files.append(("datos_facturacion.json", "Datos"))
    if (selected_template is not None and selected_template.resolve().parent == folder
            and selected_template.name != "plantilla.odt"):
        files.append((selected_template.name, "Plantilla"))
    for name, subfolder in files:
        source, target = folder / name, folder / subfolder / name
        if source.exists() and target.exists():
            raise ValueError(f"Hay dos versiones de {name}; resuelve el conflicto antes de continuar.")
        if name != "datos_facturacion.json" and not source.is_file() and not target.is_file():
            raise ValueError(f"Falta el recurso de la biblioteca SDA: {name}")
    for subfolder in ("Datos", "Historial", "Plantilla"):
        (folder / subfolder).mkdir(exist_ok=True)
    for name, subfolder in files:
        source, target = folder / name, folder / subfolder / name
        if not source.is_file():
            continue
        created = False
        try:
            with source.open("rb") as src, target.open("xb") as dst:
                created = True
                shutil.copyfileobj(src, dst)
            if source.read_bytes() != target.read_bytes():
                raise OSError(f"No se ha podido verificar la copia de {source}.")
            source.unlink()
        except OSError:
            if created:
                target.unlink(missing_ok=True)
            raise


def load_library(folder: Path) -> tuple[Tariff, list[dict[str, str]], list[str], Path]:
    """Carga los recursos obligatorios de una biblioteca SDA externa."""
    if not folder.is_dir():
        raise ValueError(f"La carpeta de biblioteca SDA no existe: {folder}")
    data = folder / "Datos"
    template = folder / "Plantilla" / "plantilla.odt"
    required = (data / "tarifa.csv", data / "categorias_sda.csv", data / "delegaciones.txt", template)
    missing = [path.name for path in required if not path.is_file()]
    if missing:
        raise ValueError("Faltan archivos en la biblioteca SDA: " + ", ".join(missing))
    try:
        with ZipFile(template) as archive:
            if not {"content.xml", "styles.xml"}.issubset(archive.namelist()):
                raise ValueError("La plantilla SDA no contiene content.xml y styles.xml.")
    except BadZipFile as exc:
        raise ValueError(f"La plantilla SDA no es un ODT válido: {template}") from exc
    return (load_tariff(data / "tarifa.csv"), load_categories(data / "categorias_sda.csv"),
            load_delegations(data / "delegaciones.txt"), template)


def load_billing(path: Path) -> dict[str, str]:
    """Lee y valida los datos municipales de facturación de la biblioteca."""
    if not path.is_file():
        raise ValueError(f"No existe {path}. Configura los datos de facturación de la biblioteca.")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or set(data) != set(BILLING_FIELDS):
        raise ValueError(f"El archivo {path} debe contener exactamente los campos de facturación requeridos.")
    if any(not isinstance(data[key], str) for key in BILLING_FIELDS):
        raise ValueError(f"Todos los datos de facturación de {path} deben ser textos.")
    if any(not data[key].strip() for key in BILLING_FIELDS if key != "Departamento_factura_no_FACe"):
        raise ValueError(f"Completa los datos de facturación obligatorios de {path}.")
    return {key: data[key].strip() for key in BILLING_FIELDS}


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


def _fields(xml: str, values: dict[str, str], displays: dict[str, str] | None = None) -> str:
    """Actualiza las declaraciones y las apariciones visibles de los campos."""
    for name, value in values.items():
        declaration = re.compile(
            rf'(<text:user-field-decl [^>]*office:string-value=")[^"]*("[^>]*text:name="{re.escape(name)}")'
        )
        attribute = _xml_text(value).replace('"', "&quot;").replace("\n", "&#10;").replace("\r", "&#13;")
        xml, count = declaration.subn(lambda match: match.group(1) + attribute + match.group(2), xml)
        if not count:
            raise ValueError(f"La plantilla SDA no contiene el campo {name}.")
        content = _xml_text(displays.get(name, value) if displays else value).replace("\n", "<text:line-break/>")
        xml = re.sub(
            rf'(<text:user-field-get text:name="{re.escape(name)}"[^>]*?)/>',
            lambda match: match.group(1) + ">" + content + "</text:user-field-get>", xml,
        )
        xml = re.sub(
            rf'(<text:user-field-get text:name="{re.escape(name)}"[^>]*>).*?(</text:user-field-get>)',
            lambda match: match.group(1) + content + match.group(2), xml, flags=re.S,
        )
    return xml


def _list_parts(value: str) -> list[tuple[bool, list[str]]]:
    """Separa líneas con viñeta de párrafos normales sin confundir guiones internos."""
    parts: list[tuple[bool, list[str]]] = []
    for line in value.splitlines():
        match = re.match(r"^\s*-\s+(\S.*)$", line)
        bullet = match is not None
        text = match.group(1) if match else line
        if parts and parts[-1][0] == bullet:
            parts[-1][1].append(text)
        else:
            parts.append((bullet, [text]))
    return parts


def _bullet_list(lines: list[str], opening: str, list_style: str) -> str:
    """Construye una lista ODT editable con el estilo de párrafo de origen."""
    items = "".join(
        f'<text:list-item>{opening}<text:span text:style-name="SdaDatoNormal">'
        f'{_xml_text(line)}</text:span></text:p></text:list-item>'
        for line in lines
    )
    return f'<text:list text:style-name="{list_style}">{items}</text:list>'


def _paragraphs(value: str, opening: str, list_style: str) -> str:
    """Genera párrafos con el estilo del marcador sustituido."""
    result = []
    for bullet, lines in _list_parts(value):
        if bullet:
            result.append(_bullet_list(lines, opening, list_style))
        else:
            result.extend(
                f'{opening}<text:span text:style-name="SdaDatoNormal">{_xml_text(line)}</text:span></text:p>'
                for line in lines if line.strip()
            )
    return "".join(result)


def _expand_list_fields(xml: str, markers: dict[str, str], list_style: str) -> str:
    """Sustituye marcadores por listas reales conservando los estilos circundantes."""
    for marker, value in markers.items():
        paragraph = re.compile(r'<text:p(?=[\s>])(?:(?!/>)[^>])*>.*?</text:p>', re.S)

        def replace(match: re.Match[str]) -> str:
            """Parte el párrafo solo cuando contiene el marcador del campo."""
            original = match.group()
            if marker not in original:
                return original
            opening = re.match(r'<text:p(?=[\s>])(?:(?!/>)[^>])*>', original)
            if opening is None:
                raise ValueError("No se puede localizar el párrafo del listado SDA.")
            before, after = original.split(marker, 1)
            stack: list[str] = []
            for tag in re.finditer(r'<(/?)text:span(?:\s[^>]*)?>', before):
                if tag.group(1):
                    if stack:
                        stack.pop()
                elif not tag.group().endswith("/>"):
                    stack.append(tag.group())
            close = "</text:span>" * len(stack)
            reopen = "".join(stack)
            result = before
            for bullet, lines in _list_parts(value):
                if bullet:
                    result += close + "</text:p>" + _bullet_list(lines, opening.group(), list_style)
                    result += opening.group() + reopen
                else:
                    result += "<text:line-break/>".join(_xml_text(line) for line in lines)
            return result + after

        xml = paragraph.sub(replace, xml)
        if marker in xml:
            raise ValueError("No se puede insertar el listado en este campo de la plantilla SDA.")
    return xml


def _plain_document_fields(xml: str, names: set[str]) -> str:
    """Convierte los valores insertados en texto editable sin sombreado de campos."""
    styles = (
        '<style:style style:name="SdaDatoNormal" style:family="text">'
        '<style:text-properties fo:color="#000000" fo:background-color="transparent" '
        'fo:font-weight="normal" style:font-weight-asian="normal" '
        'style:font-weight-complex="normal"/></style:style>'
        '<style:style style:name="SdaDatoImporte" style:family="text">'
        '<style:text-properties fo:color="#000000" fo:background-color="transparent" '
        'fo:font-weight="bold" style:font-weight-asian="bold" '
        'style:font-weight-complex="bold"/></style:style>'
    )
    if "<office:automatic-styles/>" in xml:
        xml = xml.replace("<office:automatic-styles/>",
                          "<office:automatic-styles>" + styles + "</office:automatic-styles>", 1)
    else:
        xml, count = re.subn(r"</office:automatic-styles>", lambda match: styles + match.group(), xml, count=1)
        if count != 1:
            raise ValueError("La plantilla SDA no contiene los estilos automáticos.")

    def replace(match):
        """Conserva el título y el encabezado de lotes con su estilo original."""
        name, content = match.group(1), match.group(2)
        if name not in names:
            return match.group()
        if name in {"Nombre_expediente", "Encabezado_lotes"}:
            return content
        style = "SdaDatoImporte" if name == "total_sin_iva" else "SdaDatoNormal"
        return f'<text:span text:style-name="{style}">{content}</text:span>'

    return re.sub(
        r'<text:user-field-get text:name="([^"]+)"[^>]*>(.*?)</text:user-field-get>',
        replace, xml, flags=re.S,
    )


def _prepare_template(xml: str) -> str:
    """Adapta los textos originales a campos vacíos sin modificar otros contenidos."""
    def field(name: str) -> str:
        """Crea un campo de usuario inicialmente vacío."""
        return f'<text:user-field-get text:name="{name}"></text:user-field-get>'

    def visible(paragraph: str) -> str:
        """Obtiene el texto visible de un párrafo para reconocer los textos originales."""
        return " ".join(unescape(re.sub(r"<[^>]+>", "", paragraph)).split())

    def replace_paragraph(prefix: str, name: str) -> bool:
        """Sustituye un párrafo conocido por un campo con su estilo."""
        nonlocal xml
        found = False

        def replace(match):
            """Sustituye solo el primer texto original coincidente."""
            nonlocal found
            if found or not visible(match.group()).startswith(prefix):
                return match.group()
            found = True
            return re.match(r"<text:p[^>]*>", match.group()).group() + field(name) + "</text:p>"

        xml = PARAGRAPH.sub(replace, xml)
        return found

    replace_paragraph("La ubicación donde se deberá entregar el material", "Lugar_de_Ejecucion")
    paragraphs = list(PARAGRAPH.finditer(xml))
    for index, paragraph in enumerate(paragraphs):
        if not visible(paragraph.group()).startswith("El valor estimado de este contrato específico se establece en"):
            continue
        following = paragraphs[index + 1:index + 6]
        checks = (
            "Como contrato de", "- Presupuesto base de licitación, sin IVA.",
            "- Las eventuales prórrogas, en su caso, del contrato específico.",
            "- El importe máximo de la modificación del contrato",
            "- Opciones y mejoras, si procede.",
        )
        if len(following) != len(checks) or any(
            not visible(item.group()).startswith(prefix) for item, prefix in zip(following, checks)
        ):
            raise ValueError("No se puede identificar el bloque original del valor estimado en la plantilla SDA.")
        segment = xml[paragraph.start():following[-1].end()]
        remaining = PARAGRAPH.sub("", segment)
        remaining = re.sub(r"<text:p(?:\s[^>]*)?/>", "", remaining).strip()
        if remaining:
            raise ValueError("El bloque del valor estimado contiene elementos que no se pueden sustituir.")
        opening = re.match(r"<text:p[^>]*>", paragraph.group()).group()
        replacement = opening + _xml_text(CONTRACT_VALUE_TEXT) + "</text:p>"
        xml = xml[:paragraph.start()] + replacement + xml[following[-1].end():]
        break

    if 'text:name="Nombre_expediente"' not in xml:
        for match in PARAGRAPH.finditer(xml):
            if visible(match.group()).startswith("Documento técnico de licitación"):
                opening = re.match(r"<text:p[^>]*>", match.group()).group()
                xml = xml[:match.end()] + opening + field("Nombre_expediente") + "</text:p>" + xml[match.end():]
                break
    title_pattern = (r'(<text:p\b[^>]*)(>)(?:(?!</text:p>).)*?'
                     r'<text:user-field-get text:name="Nombre_expediente"(?:(?!</text:p>).)*?</text:p>')
    def title_style(match):
        """Aplica al nombre un estilo propio sin modificar el título principal."""
        opening = match.group(1)
        if re.search(r'\btext:style-name="[^"]*"', opening):
            opening = re.sub(r'\btext:style-name="[^"]*"', 'text:style-name="SdaNombreExpediente"', opening)
        else:
            opening += ' text:style-name="SdaNombreExpediente"'
        return opening + match.group(0)[len(match.group(1)):]

    xml, title_count = re.subn(title_pattern, title_style, xml, count=1, flags=re.S)
    if title_count and 'style:name="SdaNombreExpediente"' not in xml:
        title_definition = (
            '<style:style style:name="SdaNombreExpediente" style:family="paragraph">'
            '<style:paragraph-properties fo:text-align="center"/>'
            '<style:text-properties fo:font-size="13pt" fo:font-weight="bold" '
            'style:font-size-asian="13pt" style:font-weight-asian="bold" '
            'style:font-size-complex="13pt" style:font-weight-complex="bold"/>'
            '</style:style>'
        )
        if "<office:automatic-styles/>" in xml:
            xml = xml.replace("<office:automatic-styles/>",
                              "<office:automatic-styles>" + title_definition + "</office:automatic-styles>", 1)
        else:
            xml, count = re.subn(r"</office:automatic-styles>",
                                 lambda match: title_definition + match.group(), xml, count=1)
            if count != 1:
                raise ValueError("La plantilla SDA no contiene los estilos automáticos.")
    if '<text:user-field-get text:name="Encabezado_lotes"' not in xml:
        def lots_heading(match):
            """Convierte únicamente el encabezado original en un campo condicional."""
            block = match.group()
            if visible(block) != LOTS_HEADING:
                return block
            span = re.search(r'(<text:span\b[^>]*>)', block)
            content = (span.group(1) + field("Encabezado_lotes") + "</text:span>"
                       if span else field("Encabezado_lotes"))
            return re.sub(r'(<text:h\b[^>]*>).*?(</text:h>)',
                          lambda heading: heading.group(1) + content + heading.group(2),
                          block, count=1, flags=re.S)

        xml = re.sub(r'<text:list(?=[\s>])[^>]*>(?:(?!</text:list>).)*?</text:list>',
                     lots_heading, xml, flags=re.S)
    for prefix, name in (
        ("Los requisitos, detallados por componentes, no pretenden ser una relación exhaustiva", "requisitos_tecnicos"),
        ("Las ofertas deben consistir en una solución integral", "condiciones_ofertas"),
        ("El licitador puede ofertar prestaciones superiores a las mínimas solicitadas.", "mejoras_tecnicas"),
    ):
        if f'text:name="{name}"' not in xml and replace_paragraph(prefix, name) and name == "mejoras_tecnicas":
            xml = PARAGRAPH.sub(lambda match: "" if visible(match.group()) == "Posibles mejoras"
                                else match.group(), xml)
    if 'text:name="caracteristicas_lotes"' not in xml:
        xml = re.sub(
            r"<text:list [^>]*>(?:(?!</text:list>).)*Elemento/Lote</text:p></text:list-header></text:list>",
            lambda _: '<text:p>' + field("caracteristicas_lotes") + "</text:p>",
            xml, count=1, flags=re.S,
        )
    for name, marker in (*MARKERS.items(), ("total_sin_iva", "Tabla de elementos y unidades")):
        if f'text:name="{name}"' not in xml:
            xml = PARAGRAPH.sub(
                lambda match: (re.match(r"<text:p[^>]*>", match.group()).group() + field(name) + "</text:p>"
                               if "&lt;&lt;" in match.group() and marker in match.group() else match.group()),
                xml, count=0,
            )
    for label, name in (("Oficina Contable:", "Oficina_contable"), ("Órgano Gestor:", "Organo_gestor")):
        if f'<text:user-field-get text:name="{name}"' not in xml:
            found = False

            def billing_paragraph(match):
                """Conserva el rótulo y reemplaza el dato fiscal fijo."""
                nonlocal found
                if found or not visible(match.group()).startswith(label):
                    return match.group()
                found = True
                return (re.match(r"<text:p[^>]*>", match.group()).group() + label + " "
                        + field(name) + "</text:p>")

            xml = PARAGRAPH.sub(billing_paragraph, xml)
    for marker, name in (("punto de entrada de facturas", "Url_FACE"),
                         ("disponible en nuestra Sede", "Url_sede")):
        if f'<text:user-field-get text:name="{name}"' not in xml:
            def billing_url(match):
                """Sustituye la dirección en su párrafo original."""
                if marker not in visible(match.group()):
                    return match.group()
                return re.sub(r"https?://[^<\s,]+", lambda _: field(name), match.group(), count=1)

            xml = PARAGRAPH.sub(billing_url, xml)
    if '<text:user-field-get text:name="Departamento_factura_no_FACe"' not in xml:
        pattern = (r'(eligiendo como Departamento(?:(?!</text:p>).)*?'
                   r'<text:user-field-get text:name=")Delegacion(")')
        xml = re.sub(pattern, r"\1Departamento_factura_no_FACe\2", xml, count=1, flags=re.S)
    for name in (*OPTIONAL_FIELDS, *BILLING_FIELDS, "Encabezado_lotes"):
        if f'<text:user-field-get text:name="{name}"' in xml and not re.search(
            rf'<text:user-field-decl [^>]*text:name="{re.escape(name)}"', xml
        ):
            declaration = (f'<text:user-field-decl office:value-type="string" '
                           f'office:string-value="" text:name="{name}"/>')
            xml, count = re.subn(r"</text:user-field-decls>", lambda match: declaration + match.group(),
                                 xml, count=1)
            if count != 1:
                raise ValueError("La plantilla SDA no contiene las declaraciones de campos.")
    return xml


def _sda_text_styles(settings: ReportSettings | None) -> dict:
    """Usa los tamaños predeterminados de texto y lista definidos por la aplicación."""
    from document_styles import ROLES

    styles = dict(settings.text_styles) if settings is not None else {}
    for role in ("body", "list"):
        styles[role] = {"size": ROLES[role][1], **styles.get(role, {})}
    return styles


def budget_document(data: dict, lines: list[dict], summary: list[tuple[str, str]],
                    template: Path, settings: ReportSettings | None = None) -> bytes:
    """Genera el presupuesto con los estilos de los informes económicos."""
    from budget_reports import ReportSettings
    from odt_reports import _new_report, _tag
    from report_layout import CONTENT_WIDTH, _read_report_template_header

    typography = ReportSettings(text_styles=_sda_text_styles(settings))
    document = _new_report("PRESUPUESTO Y MEDICIONES", str(data.get("Asunto", "")), typography)
    header = _read_report_template_header(str(template))
    for index, graphic in enumerate(header["graphics"]):
        if graphic["section"] == "header":
            if graphic["width"] <= 0 or graphic["height"] <= 0:
                raise ValueError("El logo de la plantilla SDA debe tener dimensiones positivas.")
            document.image_path, document.image_type, document.image_data = header["resources"][index]
            document.image_width, document.image_height = graphic["width"], graphic["height"]
            document.layout.logo_width, document.layout.logo_height = graphic["width"], graphic["height"]
            break
    document.template_borders["header"] = {"bottom": "0.5pt solid #000000"}
    if document.image_data is None:
        empty_header = ElementTree.Element(_tag("style:header"))
        ElementTree.SubElement(empty_header, _tag("text:p"), {_tag("text:style-name"): "ReportHeader"})
        document.template_header["header"] = empty_header
    document.chapter("01", "ENSAYOS")
    for line in lines:
        row = line["fila"]
        title = row.get("ensayo", "").strip() or row.get("material", "").strip() or line["id"]
        text = description(row)
        for value in (title, text, line["id"], row.get("unidad", "")):
            _xml_text(value)
        document.table(
            [], [[line["id"], row.get("unidad", ""), title, money(line["importe"])]],
            bold_rows=(0,), bold_text_style="TableItemTitle",
            ratios=[50, 15, CONTENT_WIDTH - 115, 50], right_columns=(3,), keep_next=True,
        )
        document.paragraph(text, style="ItemDescription")
        document.table(
            ["CANTIDAD", "PRECIO", "IMPORTE"],
            [[quantity_text(line["cantidad"]), quantity_text(line["precio"]), money(line["importe"])]],
            ratios=[CONTENT_WIDTH - 100, 50, 50],
        )
        document.space(3 * 72 / 25.4)
    for label, amount in summary:
        document.table([], [["", label, amount]], ratios=[0.36, 0.48, 0.16],
                       bold_rows=(0,), right_columns=(2,))
    output = BytesIO()
    document.write(output)
    return output.getvalue()


def application_text(data: dict) -> str:
    """Valida las aplicaciones nuevas y conserva los expedientes antiguos."""
    applications = data.get("aplicaciones_presupuestarias")
    if applications is None:
        return str(data.get("Aplicacion_presupuestaria", "")).strip()
    if not isinstance(applications, list):
        raise ValueError("Las aplicaciones presupuestarias deben ser una lista.")
    result = []
    for application in applications:
        if not isinstance(application, dict):
            raise ValueError("La aplicación presupuestaria no es válida.")
        number_value = str(application.get("numero", "")).strip()
        text = str(application.get("texto", "")).strip()
        if not number_value and not text:
            continue
        if not number_value or not text:
            raise ValueError("Cada aplicación presupuestaria necesita número y texto.")
        result.append(f"{number_value} — {text}")
    return "\n".join(result)


def _insert_competence(xml: str, text: str, list_style: str = "SdaVinetas") -> str:
    """Rellena la acreditación existente o la añade en plantillas anteriores."""
    row_pattern = re.compile(
        r'<table:table-row(?:\s[^>]*)?>(?:(?!</table:table-row>).)*?'
        r'<text:user-field-get text:name="Aplicacion_presupuestaria"'
        r'(?:(?!</table:table-row>).)*?</table:table-row>', re.S,
    )
    rows = list(row_pattern.finditer(xml))
    if len(rows) != 1:
        raise ValueError("La plantilla SDA debe contener una fila de aplicación presupuestaria.")
    row = rows[0]
    cells = re.findall(r'(<table:table-cell\b[^>]*>)(.*?)(?:</table:table-cell>)', row.group(), re.S)
    if len(cells) != 2:
        raise ValueError("La fila de aplicación presupuestaria debe tener dos celdas.")
    openings = [re.search(r'<text:p(?:\s[^>]*)?>', cell[1]) for cell in cells]
    if any(opening is None for opening in openings):
        raise ValueError("Las celdas de aplicación presupuestaria deben contener párrafos.")
    label_opening, body_opening = (opening.group() for opening in openings if opening is not None)
    next_row = re.match(
        r'\s*(<table:table-row(?:\s[^>]*)?>(?:(?!</table:table-row>).)*?</table:table-row>)',
        xml[row.end():], re.S,
    )
    if next_row and "Acreditación de la competencia municipal" in next_row.group(1):
        existing = next_row.group(1)
        matches = list(re.finditer(r'(<table:table-cell\b[^>]*>)(.*?)(</table:table-cell>)',
                                   existing, re.S))
        if len(matches) != 2:
            raise ValueError("La fila de acreditación debe tener dos celdas.")
        cell = matches[1]
        opening = re.search(r'<text:p(?:\s[^>]*)?>', cell.group(2))
        if opening is None:
            raise ValueError("La celda de acreditación debe contener un párrafo.")
        content = _paragraphs(text, opening.group(), list_style) or opening.group() + "</text:p>"
        updated = existing[:cell.start(2)] + content + existing[cell.end(2):]
        start = row.end() + next_row.start(1)
        end = row.end() + next_row.end(1)
        return xml[:start] + updated + xml[end:]
    added = (
        "<table:table-row>" + cells[0][0] + label_opening +
        "Acreditación de la competencia municipal</text:p></table:table-cell>" +
        cells[1][0] + (_paragraphs(text, body_opening, list_style) or body_opening + "</text:p>") +
        "</table:table-cell></table:table-row>"
    )
    return xml[:row.end()] + added + xml[row.end():]


def _style_initial_table(xml: str, styles_xml: str) -> str:
    """Colorea las etiquetas de la tabla de datos sin alterar sus demás estilos."""
    tables = re.finditer(r'<table:table(?=[\s>])[^>]*>.*?</table:table>', xml, re.S)
    table = next((entry for entry in tables
                  if 'text:name="Aplicacion_presupuestaria"' in entry.group()), None)
    if table is None:
        raise ValueError("La plantilla SDA no contiene la tabla inicial de datos.")
    definitions: list[str] = []
    generated: dict[str, str] = {}

    def color_row(row: re.Match[str]) -> str:
        """Copia el estilo de la primera celda y cambia únicamente el fondo."""
        def color_cell(cell: re.Match[str]) -> str:
            """Crea un estilo equivalente con fondo azul claro."""
            tag = cell.group()
            name_match = re.search(r'table:style-name="([^"]+)"', tag)
            source_name = name_match.group(1) if name_match else ""
            if source_name not in generated:
                new_name = "SdaEtiqueta" + uuid4().hex
                generated[source_name] = new_name
                if source_name:
                    pattern = (r'<style:style\b(?=[^>]*style:name="' + re.escape(source_name)
                               + r'")(?=[^>]*style:family="table-cell")[^>]*(?:/>|>.*?</style:style>)')
                    source = re.search(pattern, xml + styles_xml, re.S)
                    if source is None:
                        raise ValueError(f"No se encuentra el estilo de celda SDA: {source_name}")
                    definition = re.sub(r'style:name="[^"]+"', f'style:name="{new_name}"',
                                        source.group(), count=1)
                    if definition.endswith("/>"):
                        definition = definition[:-2] + "></style:style>"
                else:
                    definition = f'<style:style style:name="{new_name}" style:family="table-cell"></style:style>'
                properties = re.search(r'<style:table-cell-properties\b[^>]*', definition)
                if properties:
                    element = properties.group()
                    element = re.sub(r'\sfo:background-color="[^"]*"', "", element)
                    if element.endswith("/"):
                        element = element[:-1].rstrip() + f' fo:background-color="{TABLE_ALTERNATE_BACKGROUND}"/'
                    else:
                        element += f' fo:background-color="{TABLE_ALTERNATE_BACKGROUND}"'
                    definition = definition[:properties.start()] + element + definition[properties.end():]
                else:
                    definition = definition.replace(
                        "</style:style>",
                        f'<style:table-cell-properties fo:background-color="{TABLE_ALTERNATE_BACKGROUND}"/>'
                        "</style:style>", 1,
                    )
                definitions.append(definition)
            replacement = f'table:style-name="{generated[source_name]}"'
            if name_match:
                return tag[:name_match.start()] + replacement + tag[name_match.end():]
            return tag.replace("<table:table-cell", "<table:table-cell " + replacement, 1)

        return re.sub(r'<table:table-cell(?=[\s>])[^>]*>', color_cell, row.group(), count=1)

    updated = re.sub(r'<table:table-row(?=[\s>])[^>]*>.*?</table:table-row>',
                     color_row, table.group(), flags=re.S)
    xml = xml[:table.start()] + updated + xml[table.end():]
    if "<office:automatic-styles/>" in xml:
        return xml.replace(
            "<office:automatic-styles/>",
            "<office:automatic-styles>" + "".join(definitions) + "</office:automatic-styles>", 1,
        )
    updated, count = re.subn(
        r"</office:automatic-styles>", lambda match: "".join(definitions) + match.group(),
        xml, count=1,
    )
    if count != 1:
        raise ValueError("La plantilla SDA no contiene los estilos automáticos.")
    return updated


def _style_document_typography(xml: str, styles_xml: str, settings: ReportSettings | None) -> str:
    """Aplica los estilos comunes al cuerpo sin modificar la cabecera ni el pie SDA."""
    from copy import deepcopy
    from budget_reports import ReportSettings
    from document_styles import ROLES, odt_typography
    from odt_reports import _new_report, _tag

    text_styles = _sda_text_styles(settings)
    report = _new_report("", "", ReportSettings(text_styles=text_styles))
    common = ElementTree.fromstring(report._styles_xml())
    report_styles = {
        element.get(_tag("style:name")): element
        for element in common.iter(_tag("style:style"))
        if element.get(_tag("style:family")) == "paragraph"
    }
    roles = {}
    for role, name in (("body", "ReportBody"), ("title", "ReportTitle"),
                       ("table", "TableText"), ("table_header", "TableHeader"),
                       ("list", "ReportBody")):
        style = deepcopy(report_styles[name])
        if role == "list":
            odt_typography(style, text_styles.get(role, {}), _tag)
        roles[role] = style.find(_tag("style:text-properties")).attrib.copy()
    for level in range(1, 7):
        role = f"heading{level}"
        style = deepcopy(report_styles["ReportBody"])
        props = style.find(_tag("style:text-properties"))
        props.set(_tag("fo:font-size"), f"{ROLES[role][1]:g}pt")
        props.set(_tag("fo:font-weight"), "bold")
        odt_typography(style, text_styles.get(role, {}), _tag)
        roles[role] = props.attrib.copy()

    document = minidom.parseString(xml.encode("utf-8"))
    source_styles = minidom.parseString(styles_xml.encode("utf-8"))
    office_ns = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    text_ns = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    style_ns = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    table_ns = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    auto = document.getElementsByTagNameNS(office_ns, "automatic-styles")[0]
    body = document.getElementsByTagNameNS(office_ns, "text")[0]
    originals = {}
    for source in (source_styles, document):
        for style in source.getElementsByTagNameNS(style_ns, "style"):
            originals[(style.getAttributeNS(style_ns, "family"),
                       style.getAttributeNS(style_ns, "name"))] = style
    generated: dict[tuple[str, str, str], str] = {}

    def clone_style(family: str, name: str, role: str) -> str:
        """Crea un estilo por función y conserva las propiedades no tipográficas."""
        key = family, name, role
        if key in generated:
            return generated[key]
        original = originals.get((family, name))
        if original is None:
            if name:
                raise ValueError(f"No se encuentra el estilo {family} de la plantilla SDA: {name}")
            style = document.createElementNS(style_ns, "style:style")
            style.setAttributeNS(style_ns, "style:family", family)
        else:
            style = document.importNode(original, True)
        new_name = "SdaComun" + uuid4().hex
        style.setAttributeNS(style_ns, "style:name", new_name)
        properties = next((child for child in style.childNodes
                           if child.nodeType == Node.ELEMENT_NODE
                           and child.namespaceURI == style_ns
                           and child.localName == "text-properties"), None)
        if properties is None:
            properties = document.createElementNS(style_ns, "style:text-properties")
            style.appendChild(properties)
        for attribute in ("font-name", "font-name-asian", "font-name-complex"):
            if properties.hasAttributeNS(style_ns, attribute):
                properties.removeAttributeNS(style_ns, attribute)
        for attribute, value in roles[role].items():
            namespace, local = attribute[1:].split("}", 1)
            if family == "text" and local in {"font-weight", "font-style"} and role not in {
                "title", "table_header", "heading1", "heading2", "heading3",
                "heading4", "heading5", "heading6",
            }:
                continue
            prefix = "fo" if namespace == "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" else "style"
            properties.setAttributeNS(namespace, f"{prefix}:{local}", value)
        if family == "paragraph":
            paragraph = next((child for child in style.childNodes
                              if child.nodeType == Node.ELEMENT_NODE
                              and child.namespaceURI == style_ns
                              and child.localName == "paragraph-properties"), None)
            if paragraph is None:
                paragraph = document.createElementNS(style_ns, "style:paragraph-properties")
                style.appendChild(paragraph)
            paragraph.setAttributeNS(
                "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
                "fo:line-height", "115%",
            )
        auto.appendChild(style)
        generated[key] = new_name
        return new_name

    title_seen = False

    def visit(node, in_table: bool = False, in_list: bool = False,
              first_cell: bool = False, role: str = "body") -> None:
        """Asigna estilos por función a párrafos y fragmentos del cuerpo."""
        nonlocal title_seen
        if node.nodeType != Node.ELEMENT_NODE:
            return
        namespace, name = node.namespaceURI, node.localName
        if namespace == table_ns and name == "table":
            in_table = True
        if namespace == table_ns and name == "table-cell":
            previous = node.previousSibling
            while previous is not None and previous.nodeType != Node.ELEMENT_NODE:
                previous = previous.previousSibling
            first_cell = previous is None
        if namespace == text_ns and name == "list-item":
            in_list = True
        if namespace == text_ns and name in {"p", "h"}:
            if name == "h":
                raw_level = node.getAttributeNS(text_ns, "outline-level")
                level = int(raw_level) if raw_level.isdigit() else 1
                role = f"heading{max(1, min(level, 6))}"
            elif in_table:
                role = "table_header" if first_cell else "table"
            elif in_list:
                role = "list"
            elif node.parentNode is body and not title_seen and node.firstChild:
                role, title_seen = "title", True
            elif node.getAttributeNS(text_ns, "style-name") == "SdaNombreExpediente":
                role = "heading2"
            else:
                role = "body"
            original = node.getAttributeNS(text_ns, "style-name")
            node.setAttributeNS(text_ns, "text:style-name", clone_style("paragraph", original, role))
        elif namespace == text_ns and name == "span":
            original = node.getAttributeNS(text_ns, "style-name")
            node.setAttributeNS(text_ns, "text:style-name", clone_style("text", original, role))
        for child in list(node.childNodes):
            visit(child, in_table, in_list, first_cell, role)

    visit(body)
    return document.toxml()


def render_document(data: dict, lines: list[dict], summary: list[tuple[str, str]],
                    template: Path, billing: dict[str, str] | None = None,
                    settings: ReportSettings | None = None) -> bytes:
    """Rellena la plantilla y devuelve un ODT sin modificar el original."""
    try:
        from budget_reports import amount_in_words

        with ZipFile(template) as source:
            xml = _prepare_template(source.read("content.xml").decode("utf-8"))
            styles = source.read("styles.xml").decode("utf-8")
            values = {name: str(data.get(name, "")).strip() for name in FIELDS}
            values["Aplicacion_presupuestaria"] = application_text(data)
            values["Valor_estimado_sin_IVA"] = summary[3][1]
            values["Presupuesto_base_con_IVA"] = summary[2][1]
            if billing is None:
                values["Departamento_factura_no_FACe"] = (
                    values["Departamento_factura_no_FACe"] or values["Delegacion"]
                )
            else:
                for name in BILLING_FIELDS:
                    if f'<text:user-field-get text:name="{name}"' not in xml:
                        raise ValueError(f"La plantilla SDA no contiene el campo de facturación {name}.")
                    values[name] = billing[name]
            base = sum((line["importe"] for line in lines), Decimal("0"))
            optional = {name: str(data.get(name, "")).strip() for name in OPTIONAL_FIELDS}
            optional["total_sin_iva"] = (
                f"Presupuesto base de licitación sin IVA: {money(base)} € ({amount_in_words(base)})."
            )
            if '<text:user-field-get text:name="Encabezado_lotes"' in xml:
                values["Encabezado_lotes"] = LOTS_HEADING
            for name, value in optional.items():
                if f'<text:user-field-get text:name="{name}"' not in xml:
                    if value:
                        raise ValueError(f"La plantilla SDA no contiene el campo {name}.")
                else:
                    values[name] = value
            header_values = {key: str(data.get(key, "")).strip() for key in ("Agno", "Num_expediente")}
            category = values["Categoria_SDA"]
            marker = re.compile(r"\{\{categoría-SDA\}\}", re.I)
            competence = str(data.get("acreditacion_competencia", DEFAULT_COMPETENCE))
            if not category and any(marker.search(value) for value in (*values.values(), competence, xml)):
                raise ValueError("Selecciona una categoría SDA para sustituir el marcador de categoría.")
            for name in (*FIELDS, *BILLING_FIELDS, *OPTIONAL_FIELDS):
                if name in values and name not in {"Nombre_expediente", "total_sin_iva"}:
                    values[name] = values[name].strip() or "No procede"
            competence = competence.strip() or "No procede"
            values = {name: marker.sub(lambda _: category, value) for name, value in values.items()}
            competence = marker.sub(lambda _: category, competence)
            xml = marker.sub(lambda _: _xml_text(category).replace('"', "&quot;"), xml)
            xml = _style_initial_table(xml, styles)
            list_style = "SdaVinetas" + uuid4().hex
            markers = {
                f"SdaListado{uuid4().hex}": value
                for value in values.values() if any(bullet for bullet, _ in _list_parts(value))
            }
            displays = {
                name: next((key for key, text in markers.items() if text == value), value)
                for name, value in values.items()
            }
            xml = _fields(xml, {**values, **header_values}, displays)
            styles = _fields(styles, header_values)
            xml = _insert_competence(xml, competence, list_style)
            xml = _plain_document_fields(xml, set(values) | set(header_values))
            xml = _expand_list_fields(xml, markers, list_style)
            list_definition = (
                f'<text:list-style style:name="{list_style}">'
                '<text:list-level-style-bullet text:level="1" text:bullet-char="•">'
                '<style:list-level-properties text:space-before="0.5cm" text:min-label-width="0.5cm"/>'
                '</text:list-level-style-bullet></text:list-style>'
            )
            xml = xml.replace("</office:automatic-styles>", list_definition + "</office:automatic-styles>", 1)
            xml = _style_document_typography(xml, styles, settings)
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
    except (BadZipFile, KeyError, UnicodeError, ElementTree.ParseError, ExpatError) as exc:
        raise ValueError(f"La plantilla SDA no es válida: {exc}") from exc


def safe_name(text: str, maximum: int = 50) -> str:
    """Evita separadores y caracteres no válidos en nombres de Windows."""
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", text).strip(" .")
    return re.sub(r"\s+", " ", text)[:maximum].strip(" .")


def default_document_names(data: dict) -> tuple[str, str]:
    """Propone nombres GEX con el año seguido del número de expediente."""
    year = safe_name(str(data.get("Agno", "")))
    number_value = safe_name(str(data.get("Num_expediente", "")))
    prefix = f"GEX{year}{number_value}" if year and number_value else "Sin expediente"
    return (f"{prefix} - Documento tecnico licitacion SDA.odt",
            f"{prefix} - Presupuesto SDA.odt")


def validate_document_names(names: tuple[str, str], destination: Path,
                            allow_existing: bool = False) -> tuple[str, str]:
    """Valida nombres ODT distintos y comprueba los destinos existentes."""
    result = []
    for raw in names:
        name = raw.strip()
        if not name or re.search(r'[\\/:*?"<>|\x00-\x1f]', name):
            raise ValueError("Introduce nombres de archivo válidos, sin rutas ni caracteres reservados.")
        if not Path(name).suffix:
            name += ".odt"
        if (Path(name).suffix.casefold() != ".odt" or name.endswith((" ", "."))
                or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", name, re.I)):
            raise ValueError(f"El nombre del documento no es válido: {name}")
        result.append(name)
    if result[0].casefold() == result[1].casefold():
        raise ValueError("Los documentos deben tener nombres distintos.")
    for name in result:
        path = destination / name
        if path.is_symlink() or (path.exists() and (not allow_existing or not path.is_file())):
            raise ValueError(f"Ya existe un archivo con ese nombre: {path}")
    return result[0], result[1]


def generate(data: dict, tariff: Tariff, data_destination: Path, document_destination: Path,
             template: Path, document_names: tuple[str, str] | None = None,
             billing: dict[str, str] | None = None,
             overwrite: dict[str, bytes] | None = None, *,
             settings: ReportSettings | None = None,
             commit_history: Callable[[], None] | None = None) -> Path:
    """Guarda los datos versionados y los documentos en sus destinos separados."""
    if not data_destination.is_dir() or not document_destination.is_dir():
        raise ValueError("Selecciona carpetas existentes para los datos y los documentos.")
    if data_destination.resolve() == document_destination.resolve():
        raise ValueError("Selecciona carpetas distintas para los datos y los documentos.")
    filename, budget_filename = validate_document_names(
        document_names if document_names is not None else default_document_names(data), document_destination,
        allow_existing=overwrite is not None,
    )
    overwrite = overwrite if overwrite is not None else {}
    if set(overwrite) - {filename, budget_filename}:
        raise ValueError("La confirmación de sobrescritura no coincide con los documentos.")
    for name in (filename, budget_filename):
        path = document_destination / name
        if name in overwrite:
            if not path.is_file() or path.is_symlink() or path.read_bytes() != overwrite[name]:
                raise ValueError(f"El archivo ha cambiado desde la confirmación: {path}")
        elif path.exists() or path.is_symlink():
            raise ValueError(f"Ya existe un archivo con ese nombre: {path}")
    lines, summary = calculate(data, tariff)
    budget = budget_document(data, lines, summary, template, settings)
    document = render_document(data, lines, summary, template, billing, settings)
    expedition = (
        safe_name(f"GEX {data.get('Agno', '')}-{data.get('Num_expediente', '')}")
        if data.get("Num_expediente") else "Sin expediente"
    )
    generated_at = datetime.now()
    base = (f"{expedition} - {safe_name(str(data.get('Asunto', ''))) or 'Sin asunto'}"
            f" - {generated_at.date().isoformat()}")
    version = 1
    while True:
        identifier = base if version == 1 else f"{base} (v{version})"
        folder = data_destination / identifier
        try:
            folder.mkdir()
        except FileExistsError:
            version += 1
            continue
        break
    odt = document_destination / filename
    budget_path = document_destination / budget_filename
    record = folder / "datos.json"
    created: list[Path] = []
    backups: list[tuple[Path, Path]] = []
    backup_folder: Path | None = None
    try:
        saved = {
            "id": identifier, "fecha": generated_at.isoformat(timespec="seconds"),
            "archivo": filename, "presupuesto": budget_filename, "datos": data,
            "carpeta_documentos": str(document_destination.resolve()), "documentos_directos": True,
            "lineas_calculadas": [
                {"id": line["id"], "cantidad": str(line["cantidad"]),
                 "precio_unitario": str(line["precio"]), "importe": str(line["importe"]),
                 **{key: value for key, value in line["fila"].items() if key != "id"}}
                for line in lines
            ],
            "resumen": dict(summary),
        }
        serialized = json.dumps(saved, ensure_ascii=False, indent=2)
        if overwrite:
            backup_folder = Path(tempfile.mkdtemp(prefix=".sda-respaldo-", dir=document_destination))
        for path, content in ((odt, document), (budget_path, budget)):
            if path.name in overwrite:
                assert backup_folder is not None
                backup = backup_folder / path.name
                path.rename(backup)
                backups.append((path, backup))
                if backup.read_bytes() != overwrite[path.name]:
                    raise ValueError(f"El archivo ha cambiado desde la confirmación: {path}")
            with path.open("xb") as stream:
                created.append(path)
                stream.write(content)
        with record.open("x", encoding="utf-8") as stream:
            created.append(record)
            stream.write(serialized)
        if commit_history is not None:
            commit_history()
    except (OSError, TypeError, ValueError) as exc:
        errors = []
        for path in created:
            try:
                path.unlink()
            except OSError as cleanup_error:
                errors.append(str(cleanup_error))
        for path, backup in reversed(backups):
            try:
                if path.exists() or path.is_symlink():
                    raise FileExistsError(f"No se puede restaurar {path}: el destino está ocupado.")
                backup.rename(path)
            except OSError as cleanup_error:
                errors.append(str(cleanup_error))
        if errors:
            raise OSError(
                f"{exc}\nNo se han podido restaurar todos los archivos. "
                f"Los respaldos se conservan en {backup_folder}:\n" + "\n".join(errors)
            ) from exc
        if backup_folder is not None:
            backup_folder.rmdir()
        folder.rmdir()
        raise
    if backup_folder is not None:
        for _, backup in backups:
            backup.unlink()
        backup_folder.rmdir()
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


def migrate_library_history(library: Path) -> list[str]:
    """Traslada los expedientes de Datos a Historial sin sobrescribirlos."""
    data, destination = library / "Datos", library / "Historial"
    problems = []
    indexes: dict[str, tuple[Path, bytes]] = {}
    for index in destination.glob("*.json"):
        try:
            original = index.read_bytes()
            entry = json.loads(original.decode("utf-8"))
            name = entry["carpeta"]
            if (not isinstance(name, str) or name in {"", ".", ".."} or Path(name).name != name
                    or index.stem != name or set(entry) != {"carpeta"}):
                raise ValueError("El índice no contiene una referencia válida.")
            if not (data / name / "datos.json").is_file():
                raise ValueError("No se encuentra el expediente al que apunta.")
            indexes[name] = (index, original)
        except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
            problems.append(f"{index}: {exc}")
    for folder, _ in history(data):
        target = destination / folder.name
        if folder.is_symlink() or target.exists():
            problems.append(f"No se puede trasladar {folder}: hay un enlace o un expediente con el mismo nombre.")
            continue
        try:
            folder.rename(target)
            if folder.name in indexes:
                index, original = indexes[folder.name]
                if index.read_bytes() != original:
                    raise ValueError("El índice ha cambiado durante el traslado.")
                index.unlink()
        except (OSError, ValueError) as exc:
            problems.append(f"No se ha completado el traslado de {folder}: {exc}")
    return problems


def import_old_history(source: Path, destination: Path) -> list[str]:
    """Copia expedientes antiguos sin modificar sus originales ni duplicarlos."""
    if source.resolve() == destination.resolve():
        return []
    imported = {
        record["origen_historial"] for _, record in history(destination)
        if isinstance(record.get("origen_historial"), str)
    }
    problems = []
    for folder, record in history(source):
        origin = str(folder.resolve())
        if origin in imported:
            continue
        try:
            if folder.is_symlink():
                raise ValueError("No se pueden importar expedientes que sean enlaces.")
            document_folder = record.get("carpeta_documentos")
            if document_folder is None:
                document_folder = origin
            elif (not isinstance(document_folder, str) or not Path(document_folder).is_absolute()
                  or (record.get("documentos_directos") is not True
                      and Path(document_folder).name != folder.name)):
                raise ValueError("La carpeta de documentos guardada no es válida.")
            original = (folder / "datos.json").read_bytes()
            if json.loads(original.decode("utf-8")) != record:
                raise ValueError("Los datos originales han cambiado antes de la copia.")
            with tempfile.TemporaryDirectory(prefix=".sda-import-", dir=destination) as temporary:
                copied = Path(temporary) / "expediente"
                document_names = {
                    value for key in ("archivo", "presupuesto")
                    if isinstance((value := record.get(key)), str) and Path(value).name == value
                }

                def ignore_documents(directory, names):
                    """Mantiene los documentos generados en su ubicación original."""
                    return document_names.intersection(names) if Path(directory) == folder else set()

                shutil.copytree(folder, copied, symlinks=True, ignore=ignore_documents)
                if (copied / "datos.json").read_bytes() != original or (folder / "datos.json").read_bytes() != original:
                    raise ValueError("Los datos originales han cambiado durante la copia.")
                copied_record = {**record, "carpeta_documentos": document_folder,
                                 "documentos_directos": True, "origen_historial": origin}
                (copied / "datos.json").write_text(
                    json.dumps(copied_record, ensure_ascii=False, indent=2), encoding="utf-8",
                )
                version = 1
                while True:
                    name = folder.name if version == 1 else f"{folder.name} (v{version})"
                    target = destination / name
                    if target.exists():
                        version += 1
                        continue
                    try:
                        copied.rename(target)
                        break
                    except FileExistsError:
                        version += 1
            imported.add(origin)
        except (OSError, UnicodeError, ValueError, TypeError, shutil.Error) as exc:
            problems.append(f"No se ha podido copiar {folder}: {exc}")
    return problems
