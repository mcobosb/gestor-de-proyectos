"""Crea una biblioteca SDA sintética y portable para las pruebas."""

from pathlib import Path
import json
from xml.sax.saxutils import escape
from zipfile import ZIP_STORED, ZipFile

from tools.utilidades.sda.generation import FIELDS, prepare_library


def create_library(folder: Path) -> Path:
    """Construye una tarifa, catálogos y una plantilla ODT mínimos."""
    folder.mkdir()
    (folder / "tarifa.csv").write_text(
        "id;material;ensayo;metodologia;precio_2026;unidad;observaciones\n"
        "1;Acero;Azufre;UNE 7019:1950;19.26;ud;\n",
        encoding="utf-8",
    )
    (folder / "categorias_sda.csv").write_text(
        "tipo;expediente;categoria;cpvs\nServicios;1;Ensayos;123\n"
        "Servicios;2;Servicios de laboratorio;71900000\n", encoding="utf-8",
    )
    (folder / "delegaciones.txt").write_text("Delegación de prueba\n", encoding="utf-8")
    (folder / "datos_facturacion.json").write_text(json.dumps({
        "Oficina_contable": "OF-1 Oficina de prueba",
        "Organo_gestor": "OG-1 Órgano de prueba",
        "Unidad_Tramitadora": "UT-1",
        "Departamento_factura_no_FACe": "Departamento de biblioteca",
        "Url_FACE": "https://example.test/face",
        "Url_sede": "https://example.test/sede",
    }, ensure_ascii=False), encoding="utf-8")
    namespaces = (
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"'
    )

    def declarations(names: tuple[str, ...]) -> str:
        """Declara campos compatibles con los de la plantilla de producción."""
        return "<text:user-field-decls>" + "".join(
            f'<text:user-field-decl office:value-type="string" office:string-value="" text:name="{name}"/>'
            for name in names
        ) + "</text:user-field-decls>"

    def field(name: str) -> str:
        """Inserta una aparición visible de un campo."""
        return f'<text:user-field-get text:name="{name}">-</text:user-field-get>'

    names = (*FIELDS, "Valor_estimado_sin_IVA", "Presupuesto_base_con_IVA", "Agno", "Num_expediente")
    body = '<text:p>Documento técnico de licitación para contrato específico mediante sistemas SDA</text:p>'
    body += "".join(f"<text:p>{field(name)}</text:p>" for name in FIELDS
                    if name not in {"Aplicacion_presupuestaria", "Departamento_factura_no_FACe",
                                    "Lugar_de_Ejecucion"})
    body += (
        '<table:table table:name="Datos"><table:table-column table:number-columns-repeated="2"/>'
        '<table:table-row><table:table-cell office:value-type="string">'
        '<text:p>Aplicación presupuestaria:</text:p></table:table-cell>'
        f'<table:table-cell office:value-type="string"><text:p>{field("Aplicacion_presupuestaria")}'
        '</text:p></table:table-cell></table:table-row></table:table>'
        f'<text:p><text:span>eligiendo como Departamento</text:span>{field("Delegacion")}</text:p>'
        f'<text:p>{field("Valor_estimado_sin_IVA")} {field("Presupuesto_base_con_IVA")}</text:p>'
        f'<text:p>El valor estimado de este contrato específico se establece en '
        f'{field("Valor_estimado_sin_IVA")} €, excluido el Impuesto sobre el Valor Añadido.</text:p>'
        '<text:p/>'
        f'<text:p>Como contrato de {field("Tipo_de_Contrato")}, este valor se ha determinado '
        'mediante la suma de los conceptos:</text:p><text:p/>'
        '<text:p>- Presupuesto base de licitación, sin IVA.</text:p>'
        '<text:p>- Las eventuales prórrogas, en su caso, del contrato específico.</text:p>'
        '<text:p>- El importe máximo de la modificación del contrato, si se hubiera previsto tal circunstancia.</text:p>'
        '<text:p>- Opciones y mejoras, si procede.</text:p>'
        f'<text:p>La ubicación donde se deberá entregar el material (se realizará la obra o se '
        f'prestará el servicio) será: {field("Lugar_de_Ejecucion")}.</text:p>'
        '<text:p>Una vez prestado el servicio, punto de entrada de facturas: https://old.test/face</text:p>'
        '<text:p>Oficina Contable: OF-OLD Oficina antigua</text:p>'
        '<text:p>Órgano Gestor: OG-OLD Órgano antiguo</text:p>'
        f'<text:p>Unidad Tramitadora: {field("Unidad_Tramitadora")}</text:p>'
        '<text:p>disponible en nuestra Sede: https://old.test/sede</text:p>'
        '<text:p>Los requisitos, detallados por componentes, no pretenden ser una relación exhaustiva.</text:p>'
        '<text:p>Las ofertas deben consistir en una solución integral.</text:p>'
        '<text:list text:style-name="L1"><text:list-header><text:h text:outline-level="2">'
        'Características comunes a todos los elementos o lotes'
        '</text:h></text:list-header></text:list>'
        '<text:list text:style-name="L1"><text:list-header><text:p>Elemento/Lote</text:p>'
        '</text:list-header></text:list>'
        '<text:p>Posibles mejoras</text:p>'
        '<text:p>El licitador puede ofertar prestaciones superiores a las mínimas solicitadas.</text:p>'
    )
    for marker in (
        "Desglose, si procede, de costes directos", "Indicación, si procede, de los costes salariales",
        "Otra documentación técnica", "Tabla de elementos y unidades",
    ):
        body += f"<text:p>{escape('<< ' + marker + ' >>')}</text:p>"
    content = (
        f'<office:document-content {namespaces} office:version="1.2">'
        '<office:automatic-styles/><office:body><office:text>'
        + declarations(names) + body + "</office:text></office:body></office:document-content>"
    )
    styles = (
        f'<office:document-styles {namespaces} office:version="1.2">'
        '<office:styles/><office:automatic-styles>'
        '<style:page-layout style:name="Page"><style:page-layout-properties '
        'fo:page-width="21cm" fo:page-height="29.7cm" fo:margin="2cm"/>'
        '</style:page-layout></office:automatic-styles><office:master-styles>'
        '<style:master-page style:name="Standard" style:page-layout-name="Page"><style:header>'
        + declarations(("Agno", "Num_expediente"))
        + f'<text:p>{field("Agno")} {field("Num_expediente")}</text:p>'
        '</style:header><style:footer><text:p>Pág. '
        '<text:page-number text:select-page="current">1</text:page-number> de '
        '<text:page-count>1</text:page-count></text:p></style:footer>'
        '</style:master-page></office:master-styles></office:document-styles>'
    )
    manifest = (
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.2"><manifest:file-entry manifest:full-path="/" '
        'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
        '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
        '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
        '</manifest:manifest>'
    )
    with ZipFile(folder / "plantilla.odt", "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=ZIP_STORED)
        archive.writestr("content.xml", content)
        archive.writestr("styles.xml", styles)
        archive.writestr("META-INF/manifest.xml", manifest)
    prepare_library(folder)
    return folder
