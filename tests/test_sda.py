"""Pruebas de generación e interfaz de la utilidad SDA."""
from __future__ import annotations

import json
import os
from datetime import datetime
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTextEdit,
)
from PySide6.QtGui import QDesktopServices

from budget_qt_window import BudgetMainWindow
from budget_reports import ReportSettings
from tools.utilidades.sda.generation import (
    CONTRACT_VALUE_TEXT, DEFAULT_COMPETENCE, LOTS_HEADING, _expand_list_fields, _insert_competence, _prepare_template,
    calculate, default_document_names, generate, history,
    import_old_history, load_billing, load_library, load_tariff, migrate_library_history, prepare_library, save_tariff,
    save_tariff_revision,
)
from tools._library_history import read_revisions
from tests.sda_fixtures import create_library


NS = {
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "svg": "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "xlink": "http://www.w3.org/1999/xlink",
}


def create_sda_zip(folder: Path, destination: Path) -> Path:
    """Empaqueta una biblioteca sintética con sus rutas originales."""
    with ZipFile(destination, "w") as archive:
        for path in folder.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(folder).as_posix())
    return destination


class SdaZipTests(unittest.TestCase):
    """Comprueba bloqueo, integridad y persistencia de bibliotecas SDA ZIP."""

    def test_editable_zip_lock_conflict_and_reopen(self) -> None:
        """Las modificaciones sobreviven al cierre y otras sesiones no sobrescriben el ZIP."""
        from tools.utilidades.sda.zip_library import SdaZipLibrary

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_sda_zip(create_library(root / "biblioteca"), root / "Biblioteca SDA.zip")
            library = SdaZipLibrary(source)
            try:
                with self.assertRaisesRegex(ValueError, "edición"):
                    SdaZipLibrary(source)
                relative = "Datos/datos_facturacion.json"
                path = library.root / relative
                original = path.read_bytes()
                with library.transaction((relative,)):
                    path.write_bytes(b'{"prueba": "guardada"}')
                with ZipFile(source) as archive:
                    self.assertEqual(archive.read(relative), b'{"prueba": "guardada"}')
                with ZipFile(source, "a") as archive:
                    archive.writestr("externo.txt", "cambio externo")
                with self.assertRaisesRegex(ValueError, "cambiado"):
                    with library.transaction((relative,)):
                        path.write_bytes(original)
                self.assertEqual(path.read_bytes(), b'{"prueba": "guardada"}')
            finally:
                library.close()
            reopened = SdaZipLibrary(source)
            try:
                self.assertEqual((reopened.root / relative).read_bytes(), b'{"prueba": "guardada"}')
            finally:
                reopened.close()

    def test_unsafe_zip_is_rejected_without_extracting_outside(self) -> None:
        """Rechaza rutas de escape aun cuando la biblioteca contiene todos sus recursos."""
        from tools.utilidades.sda.zip_library import SdaZipLibrary, validate_sda_zip

        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = create_sda_zip(create_library(root / "biblioteca"), root / "sda.zip")
            with ZipFile(archive, "a") as output:
                output.writestr("../fuera.txt", "contenido")
            with self.assertRaisesRegex(ValueError, "Entrada ZIP"):
                validate_sda_zip(archive)
            with self.assertRaisesRegex(ValueError, "Entrada ZIP"):
                SdaZipLibrary(archive)
            self.assertFalse((root / "fuera.txt").exists())
            self.assertFalse(archive.with_suffix(".sda.lock").exists())


class SdaGenerationTests(unittest.TestCase):
    """Comprueba importes, plantilla, archivos y recuperación."""

    def setUp(self) -> None:
        """Prepara datos sintéticos sobre la tarifa distribuida."""
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.library = create_library(Path(temporary.name) / "biblioteca")
        self.template = self.library / "Plantilla" / "plantilla.odt"
        self.tariff = load_tariff(self.library / "Datos" / "tarifa.csv")
        self.data = {
            "Agno": "2026", "Num_expediente": "123", "Asunto": "Prueba <&>",
            "Nombre_expediente": "Nombre del expediente <&>",
            "Tipo_de_Contrato": "Servicios", "Delegacion": "Delegación de prueba",
            "Categoria_SDA": "Categoría", "Objeto_del_contrato": "Primera línea\nSegunda & tercera",
            "Lugar_de_Ejecucion": "Entrega al responsable de prueba.",
            "Departamento_factura_no_FACe": "Departamento de prueba",
            "caracteristicas_lotes": "Característica de prueba",
            "requisitos_tecnicos": "Requisito de prueba",
            "condiciones_ofertas": "Condición de prueba",
            "mejoras_tecnicas": "Mejora técnica de prueba",
            "costes_directos_indirectos": "Costes de prueba",
            "costes_salariales": "Salarios de prueba",
            "otra_documentacion": "Documentación de prueba",
            "iva_pct": "21", "prorrogas": "2,25", "modificaciones": "1",
            "opciones_mejoras": "0,50",
            "aplicaciones_presupuestarias": [
                {"numero": "123.456", "texto": "Primera partida"},
                {"numero": "789.123", "texto": "Segunda partida"},
            ],
            "acreditacion_competencia": "Justificación adaptable.\nFundamentación específica.",
            "lineas": [{"id": self.tariff.rows[0]["id"], "cantidad": "2,5"}],
        }

    def test_rounding_and_estimated_value(self) -> None:
        """Redondea cada línea y separa el IVA del valor estimado."""
        lines, summary = calculate(self.data, self.tariff)
        self.assertEqual(str(lines[0]["importe"]), "48.15")
        self.assertEqual(
            [amount for _, amount in summary], ["48,15", "10,11", "58,26", "51,90"],
        )

    def test_failed_zip_commit_rolls_back_generated_documents(self) -> None:
        """No deja documentos sin historial cuando falla el guardado del ZIP."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data, documents = root / "historial", root / "documentos"
            data.mkdir()
            documents.mkdir()

            def reject_commit():
                """Simula un conflicto detectado al guardar el archivo compartido."""
                raise ValueError("conflicto ZIP")

            with self.assertRaisesRegex(ValueError, "conflicto ZIP"):
                generate(
                    self.data, self.tariff, data, documents, self.template,
                    ("documento.odt", "presupuesto.odt"),
                    load_billing(self.library / "Datos" / "datos_facturacion.json"),
                    commit_history=reject_commit,
                )
            self.assertEqual(list(data.iterdir()), [])
            self.assertEqual(list(documents.iterdir()), [])

    def test_budget_header_uses_template_logo_and_horizontal_line(self) -> None:
        """Incorpora el logo de la plantilla y la línea en el presupuesto."""
        from PIL import Image

        image = BytesIO()
        Image.new("RGB", (120, 40), "blue").save(image, format="PNG")
        with ZipFile(self.template) as archive:
            entries = [(entry, archive.read(entry.filename)) for entry in archive.infolist()]
        with ZipFile(self.template, "w") as archive:
            for entry, content in entries:
                if entry.filename == "styles.xml":
                    content = content.replace(
                        b"<style:header>",
                        b'<style:header><text:p><draw:frame '
                        b'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
                        b'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
                        b'xmlns:xlink="http://www.w3.org/1999/xlink" '
                        b'svg:width="3cm" svg:height="1cm"><draw:image '
                        b'xlink:href="Pictures/logo.png"/></draw:frame></text:p>',
                    )
                archive.writestr(entry, content)
            archive.writestr("Pictures/logo.png", image.getvalue())
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            folder = generate(self.data, self.tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["presupuesto"]) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                frame = styles.find(".//style:master-page/style:header//draw:frame", NS)
                self.assertIsNotNone(frame)
                self.assertEqual(frame.get(f"{{{NS['svg']}}}width"), "3.000cm")
                self.assertEqual(frame.get(f"{{{NS['svg']}}}height"), "1.000cm")
                logo = frame.find("draw:image", NS)
                self.assertEqual(archive.read(logo.get(f"{{{NS['xlink']}}}href")), image.getvalue())
                style = styles.find(".//style:style[@style:name='ReportHeader']", NS)
                properties = style.find("style:paragraph-properties", NS)
                self.assertEqual(properties.get(f"{{{NS['fo']}}}border-bottom"), "0.5pt solid #000000")

    def test_budget_header_retains_line_without_logo(self) -> None:
        """La línea se mantiene si la plantilla no incluye imagen."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            folder = generate(self.data, self.tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["presupuesto"]) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                paragraph = styles.find(".//style:master-page/style:header/text:p", NS)
                self.assertEqual(paragraph.get(f"{{{NS['text']}}}style-name"), "ReportHeader")
                style = styles.find(".//style:style[@style:name='ReportHeader']", NS)
                self.assertEqual(style.find("style:paragraph-properties", NS).get(
                    f"{{{NS['fo']}}}border-bottom"), "0.5pt solid #000000")

    def test_application_requires_number_and_text(self) -> None:
        """Impide generar aplicaciones incompletas sin descartar datos antiguos."""
        with TemporaryDirectory() as directory:
            data = Path(directory) / "datos"
            documents = Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            incomplete = {**self.data, "aplicaciones_presupuestarias": [{"numero": "123", "texto": ""}]}
            with self.assertRaisesRegex(ValueError, "número y texto"):
                generate(incomplete, self.tariff, data, documents, self.template)
            self.assertEqual(list(data.iterdir()), [])
            legacy = {key: value for key, value in self.data.items() if key != "aplicaciones_presupuestarias"}
            legacy["Aplicacion_presupuestaria"] = "123 Partida antigua"
            folder = generate(legacy, self.tariff, data, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
            self.assertIn("123 Partida antigua", "".join(body.itertext()))

    def test_rejects_bad_quantities_and_unknown_or_duplicate_lines(self) -> None:
        """Rechaza errores en lugar de generar importes incompletos."""
        identifier = self.tariff.rows[0]["id"]
        for selected in (
            [{"id": identifier, "cantidad": "NaN"}],
            [{"id": identifier, "cantidad": "-2"}],
            [{"id": identifier, "cantidad": "1e1000"}],
            [{"id": "inexistente", "cantidad": "1"}],
            [{"id": identifier, "cantidad": "1"}, {"id": identifier, "cantidad": "1"}],
            [],
        ):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                calculate({**self.data, "lineas": selected}, self.tariff)

    def test_odt_json_versioning_and_history(self) -> None:
        """Genera ambos archivos, preserva el primero y permite buscar su contenido."""
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "datos"
            documents = Path(directory) / "documentos"
            destination.mkdir()
            documents.mkdir()
            first = generate(self.data, self.tariff, destination, documents, self.template)
            original = (first / "datos.json").read_bytes()
            second = generate(self.data, self.tariff, destination, documents, self.template,
                              ("Segundo documento.odt", "Segundo presupuesto.odt"))
            self.assertNotEqual(first, second)
            self.assertTrue(second.name.endswith("(v2)"))
            self.assertEqual((first / "datos.json").read_bytes(), original)
            record = json.loads(original)
            document_folder = documents
            self.assertEqual(Path(record["carpeta_documentos"]), document_folder)
            self.assertEqual([path.name for path in first.iterdir()], ["datos.json"])
            self.assertEqual(len(list(document_folder.glob("*.odt"))), 4)
            self.assertEqual(record["archivo"], "GEX2026123 - Documento tecnico licitacion SDA.odt")
            self.assertEqual(record["presupuesto"], "GEX2026123 - Presupuesto SDA.odt")
            self.assertEqual(record["datos"], self.data)
            self.assertEqual(record["lineas_calculadas"][0]["importe"], "48.15")
            self.assertEqual(record["resumen"]["Valor estimado del contrato (sin IVA)"], "51,90")
            with ZipFile(document_folder / record["archivo"]) as odt:
                body = ET.fromstring(odt.read("content.xml"))
                styles = ET.fromstring(odt.read("styles.xml"))
            text = "".join(body.itertext())
            for value in ("Prueba <&>", "Primera línea", "Segunda & tercera",
                          "Departamento de prueba", "Característica de prueba",
                          "Nombre del expediente <&>", "Requisito de prueba",
                          "Condición de prueba", "Mejora técnica de prueba",
                          "Entrega al responsable de prueba.",
                          "Costes de prueba", "Salarios de prueba", "Documentación de prueba",
                          "48,15", "58,26", "51,90", "CUARENTA Y OCHO EUROS CON QUINCE CÉNTIMOS",
                          "123.456", "Primera partida", "789.123", "Segunda partida",
                          "Acreditación de la competencia municipal", "Justificación adaptable."):
                self.assertIn(value, text)
            self.assertNotIn("Tabla de elementos y unidades que conforman", text)
            self.assertNotIn("Los requisitos, detallados por componentes", text)
            self.assertNotIn("Las ofertas deben consistir en una solución integral", text)
            self.assertNotIn("La ubicación donde se deberá entregar el material", text)
            self.assertIn(CONTRACT_VALUE_TEXT, text)
            self.assertNotIn("Las eventuales prórrogas, en su caso", text)
            self.assertNotIn("El valor estimado de este contrato específico se establece en", text)
            self.assertNotIn("El licitador puede ofertar prestaciones superiores", text)
            self.assertNotIn("Posibles mejoras", text)
            self.assertIn(LOTS_HEADING, text)
            self.assertNotIn("UNE 7019:1950", text)
            self.assertNotIn("CANTIDAD", text)
            rows = body.findall(".//table:table-row", NS)
            index = next(i for i, row in enumerate(rows)
                         if "Aplicación presupuestaria:" in "".join(row.itertext()))
            self.assertIn("Acreditación de la competencia municipal", "".join(rows[index + 1].itertext()))
            self.assertTrue((document_folder / record["presupuesto"]).is_file())
            with ZipFile(document_folder / record["presupuesto"]) as budget:
                budget_body = ET.fromstring(budget.read("content.xml"))
            budget_text = " ".join(budget_body.itertext())
            for value in ("Azufre", "UNE 7019:1950", "CANTIDAD", "PRECIO", "IMPORTE", "48,15"):
                self.assertIn(value, budget_text)
            self.assertNotIn("Véase la Tabla", budget_text)
            field = "{%s}name" % NS["text"]
            values = [(item.get(field), "".join(item.itertext()))
                      for item in styles.findall(".//text:user-field-get", NS)]
            self.assertIn(("Agno", "2026"), values)
            self.assertIn(("Num_expediente", "123"), values)
            footer = styles.find(".//{urn:oasis:names:tc:opendocument:xmlns:style:1.0}footer")
            self.assertIsNotNone(footer.find(".//text:page-number", NS))
            self.assertIsNotNone(footer.find(".//text:page-count", NS))
            self.assertIn("Pág.", "".join(footer.itertext()))
            declarations = {
                item.get(field): item.get("{%s}string-value" % NS["office"])
                for item in body.findall(".//text:user-field-decl", NS)
            }
            self.assertEqual(declarations["Agno"], "2026")
            self.assertEqual(declarations["Num_expediente"], "123")
            department = [item for item in body.findall(".//text:span", NS)
                          if "".join(item.itertext()) == "Departamento de prueba"]
            self.assertEqual(len(department), 1)
            department_style = department[0].get("{%s}style-name" % NS["text"])
            style = next(element for element in body.findall(".//style:style", NS)
                         if element.get("{%s}name" % NS["style"]) == department_style)
            self.assertEqual(style.find("style:text-properties", NS).get("{%s}color" % NS["fo"]), "#000000")
            self.assertEqual(len(history(destination, "123 prueba")), 2)
            self.assertEqual(history(destination, "ninguna coincidencia"), [])

    def test_history_folder_uses_generation_date(self) -> None:
        """Incluye la fecha guardada y versiona coincidencias del mismo día."""
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            dates = [datetime(2026, 12, 2, 23, 59, 59), datetime(2026, 12, 2, 23, 59, 59),
                     datetime(2026, 12, 3, 0, 0, 0)]
            with patch("tools.utilidades.sda.generation.datetime") as clock:
                clock.now.side_effect = dates
                folders = [
                    generate(self.data, self.tariff, data, documents, self.template,
                             (f"Documento {i}.odt", f"Presupuesto {i}.odt"))
                    for i in range(3)
                ]
            self.assertTrue(folders[0].name.endswith(" - 2026-12-02"))
            self.assertEqual(folders[1].name, folders[0].name + " (v2)")
            self.assertTrue(folders[2].name.endswith(" - 2026-12-03"))
            for folder, date in zip(folders, dates):
                record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
                self.assertEqual(record["id"], folder.name)
                self.assertEqual(record["fecha"], date.isoformat(timespec="seconds"))
            self.assertEqual(len(history(data)), 3)

    def test_prepared_template_and_empty_optional_fields(self) -> None:
        """Los marcadores desaparecen y los campos vacíos no dejan texto ficticio."""
        with ZipFile(self.template) as archive:
            original = archive.read("content.xml").decode("utf-8")
        prepared = _prepare_template(original)
        self.assertEqual(_prepare_template(prepared), prepared)
        body = ET.fromstring(prepared)
        paragraphs = body.findall(".//office:body/office:text/text:p", NS)
        self.assertIn("Documento técnico de licitación", "".join(paragraphs[0].itertext()))
        self.assertEqual(paragraphs[1].find("text:user-field-get", NS).get(
            "{%s}name" % NS["text"]), "Nombre_expediente")
        for marker in ("&lt;&lt; Desglose", "&lt;&lt; Indicación", "&lt;&lt; Tabla de elementos",
                       "&lt;&lt; Otra documentación"):
            self.assertNotIn(marker, prepared)
        self.assertNotIn("Los requisitos, detallados", prepared)
        self.assertNotIn("Las ofertas deben", prepared)
        self.assertNotIn("Posibles mejoras", prepared)
        self.assertNotIn("El licitador puede", prepared)
        self.assertIn("Ley 9/2017", DEFAULT_COMPETENCE)
        self.assertIn("Ayuntamiento", DEFAULT_COMPETENCE)

    def test_title_format_and_lots_heading(self) -> None:
        """Centra el nombre y conserva el apartado de lotes aunque esté vacío."""
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            for characteristics, names in (
                ("", ("sin.odt", "presupuesto-sin.odt")),
                ("Descripción de lotes", ("con-lotes.odt", "presupuesto-con.odt")),
            ):
                folder = generate({**self.data, "caracteristicas_lotes": characteristics},
                                  self.tariff, data, documents, self.template, names)
                record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
                with ZipFile(documents / record["archivo"]) as archive:
                    root = ET.fromstring(archive.read("content.xml"))
                self.assertIn(LOTS_HEADING, "".join(root.itertext()))
                if not characteristics:
                    declarations = {
                        item.get("{%s}name" % NS["text"]): item.get("{%s}string-value" % NS["office"])
                        for item in root.findall(".//text:user-field-decl", NS)
                    }
                    self.assertEqual(declarations["caracteristicas_lotes"], "No procede")
                paragraph = next(p for p in root.findall(".//text:p", NS)
                                 if "Nombre del expediente" in "".join(p.itertext()))
                style_ns = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
                fo_ns = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
                paragraph_style = paragraph.get("{%s}style-name" % NS["text"])
                style = next(s for s in root.iter(f"{{{style_ns}}}style")
                             if s.get(f"{{{style_ns}}}name") == paragraph_style)
                self.assertEqual(style.find(f"{{{style_ns}}}paragraph-properties").get(f"{{{fo_ns}}}text-align"),
                                 "center")
                text_props = style.find(f"{{{style_ns}}}text-properties")
                self.assertEqual(text_props.get(f"{{{fo_ns}}}font-size"), "12pt")
                self.assertEqual(text_props.get(f"{{{fo_ns}}}font-weight"), "bold")

    def test_inserted_text_is_plain_and_category_marker_is_resolved(self) -> None:
        """Sustituye la categoría y evita estilos de campo en los datos añadidos."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            data = {
                **self.data,
                "Categoria_SDA": "Laboratorio & ensayos",
                "Objeto_del_contrato": "Trabajos de {{categoría-SDA}}.",
                "condiciones_ofertas": "Oferta para {{CATEGORÍA-sda}}.",
                "acreditacion_competencia": "Competencia sobre {{categoría-SDA}}.",
            }
            folder = generate(data, self.tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
            text = " ".join(body.itertext())
            self.assertIn("Trabajos de Laboratorio & ensayos.", text)
            self.assertIn("Oferta para Laboratorio & ensayos.", text)
            self.assertIn("Competencia sobre Laboratorio & ensayos.", text)
            self.assertNotIn("{{categoría-SDA}}", text)
            remaining = {element.get("{%s}name" % NS["text"])
                         for element in body.findall(".//text:user-field-get", NS)}
            self.assertFalse(remaining & {"Objeto_del_contrato", "condiciones_ofertas", "total_sin_iva"})
            name_attr = "{%s}name" % NS["style"]
            weight = "{%s}font-weight" % NS["fo"]
            color = "{%s}color" % NS["fo"]
            background = "{%s}background-color" % NS["fo"]
            for name, expected_weight in (("SdaDatoNormal", "normal"), ("SdaDatoImporte", "bold")):
                style = next(element for element in body.findall(".//style:style", NS)
                             if element.get(name_attr) == name)
                properties = style.find("style:text-properties", NS)
                self.assertEqual(properties.get(weight), expected_weight)
                self.assertEqual(properties.get(color), "#000000")
                self.assertEqual(properties.get(background), "transparent")
            amount = next(span for span in body.findall(".//text:span", NS)
                          if "Presupuesto base de licitación sin IVA:" in "".join(span.itertext()))
            amount_style = amount.get("{%s}style-name" % NS["text"])
            style = next(element for element in body.findall(".//style:style", NS)
                         if element.get(name_attr) == amount_style)
            self.assertEqual(style.find("style:text-properties", NS).get(weight), "bold")

    def test_sda_lists_are_editable_and_initial_table_has_color(self) -> None:
        """Genera viñetas ODT para líneas con guion y colorea solo la columna de etiquetas."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            data = {
                **self.data,
                "Objeto_del_contrato": "Realizar los ensayos:\n- Granulometría & tamizado\n- Límites\n"
                                       "Después: revisión técnico-administrativa.",
                "Lugar_de_Ejecucion": "- Laboratorio\n- Obra",
                "acreditacion_competencia": "Según las competencias:\n- Primera\n- Segunda",
            }
            folder = generate(data, self.tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
            list_items = [
                ["".join(item.itertext()) for item in entry.findall("text:list-item", NS)]
                for entry in body.findall(".//text:list", NS)
            ]
            self.assertIn(["Granulometría & tamizado", "Límites"], list_items)
            self.assertIn(["Laboratorio", "Obra"], list_items)
            self.assertIn(["Primera", "Segunda"], list_items)
            self.assertIn("revisión técnico-administrativa", "".join(body.itertext()))
            for paragraph in body.findall(".//text:p", NS):
                self.assertEqual(paragraph.findall("text:list", NS), [])
            table = body.find(".//table:table", NS)
            cells = table.find("table:table-row", NS).findall("table:table-cell", NS)
            label_style = cells[0].get("{%s}style-name" % NS["table"])
            self.assertNotEqual(label_style, cells[1].get("{%s}style-name" % NS["table"]))
            style = next(element for element in body.findall(".//style:style", NS)
                         if element.get("{%s}name" % NS["style"]) == label_style)
            self.assertEqual(
                style.find("style:table-cell-properties", NS).get("{%s}background-color" % NS["fo"]),
                "#D9E5F5",
            )
            paragraphs = [
                next(p for p in body.findall(".//text:p", NS) if "Realizar los ensayos" in "".join(p.itertext())),
                next(p for p in body.findall(".//text:list-item/text:p", NS)
                     if "Granulometría & tamizado" in "".join(p.itertext())),
            ]
            for paragraph in paragraphs:
                name = paragraph.get("{%s}style-name" % NS["text"])
                style = next(element for element in body.findall(".//style:style", NS)
                             if element.get("{%s}name" % NS["style"]) == name)
                self.assertEqual(style.find("style:text-properties", NS).get(
                    "{%s}font-size" % NS["fo"]), "10pt")
            with ZipFile(documents / record["presupuesto"]) as archive:
                budget_styles = ET.fromstring(archive.read("styles.xml"))
            budget_body = next(element for element in budget_styles.findall(".//style:style", NS)
                               if element.get("{%s}name" % NS["style"]) == "ReportBody")
            self.assertEqual(budget_body.find("style:text-properties", NS).get(
                "{%s}font-size" % NS["fo"]), "10pt")

    def test_empty_sections_show_no_procede_without_changing_saved_data(self) -> None:
        """Los apartados vacíos se indican sin alterar el expediente original."""
        empty = {
            "requisitos_tecnicos": "   ", "condiciones_ofertas": "",
            "caracteristicas_lotes": "", "mejoras_tecnicas": "",
            "costes_salariales": "", "otra_documentacion": "",
            "Lugar_de_Ejecucion": "", "acreditacion_competencia": "",
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            folder = generate({**self.data, **empty}, self.tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            self.assertEqual(record["datos"]["requisitos_tecnicos"], "   ")
            self.assertEqual(record["datos"]["acreditacion_competencia"], "")
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
            declarations = {
                item.get("{%s}name" % NS["text"]): item.get("{%s}string-value" % NS["office"])
                for item in body.findall(".//text:user-field-decl", NS)
            }
            for name in empty:
                if name != "acreditacion_competencia":
                    self.assertEqual(declarations[name], "No procede", name)
            competence = next(row for row in body.findall(".//table:table-row", NS)
                              if "Acreditación de la competencia municipal" in "".join(row.itertext()))
            self.assertIn("No procede", "".join(competence.itertext()))
            self.assertEqual(declarations["Objeto_del_contrato"], self.data["Objeto_del_contrato"])

    def test_project_typography_applies_to_both_documents_without_changing_sda_footer(self) -> None:
        """Respeta la configuración tipográfica y conserva el pie de la plantilla SDA."""
        settings = ReportSettings(text_styles={
            "body": {"font": "Times New Roman", "size": 12},
            "list": {"font": "Courier New", "size": 11},
            "heading1": {"font": "Arial", "size": 15},
            "table": {"font": "Times New Roman", "size": 9},
        })
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            template = root / "plantilla.odt"
            with ZipFile(self.template) as source, ZipFile(template, "w") as target:
                for entry in source.infolist():
                    content = source.read(entry.filename)
                    if entry.filename == "content.xml":
                        content = content.replace(
                            b"<office:text>",
                            b'<office:text><text:h text:outline-level="1">Apartado</text:h>', 1,
                        )
                    target.writestr(entry, content)
            data = {**self.data, "Objeto_del_contrato": "Texto normal\n- Ensayo uno"}
            folder = generate(data, self.tariff, root, documents, template, settings=settings)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
                styles = ET.fromstring(archive.read("styles.xml"))

            def properties(element):
                """Obtiene las propiedades tipográficas del estilo usado por un elemento."""
                name = element.get("{%s}style-name" % NS["text"])
                style = next(style for style in body.findall(".//style:style", NS)
                             if style.get("{%s}name" % NS["style"]) == name)
                return style.find("style:text-properties", NS)

            paragraph = next(p for p in body.findall(".//text:p", NS)
                             if "Texto normal" in "".join(p.itertext()))
            body_props = properties(paragraph)
            self.assertEqual(body_props.get("{%s}font-family" % NS["fo"]), "Times New Roman")
            self.assertEqual(body_props.get("{%s}font-size" % NS["fo"]), "12pt")
            span = next(s for s in paragraph.findall(".//text:span", NS)
                        if "Texto normal" in "".join(s.itertext()))
            self.assertEqual(properties(span).get("{%s}font-family" % NS["fo"]), "Times New Roman")
            item = next(p for p in body.findall(".//text:list-item/text:p", NS)
                        if "Ensayo uno" in "".join(p.itertext()))
            self.assertEqual(properties(item).get("{%s}font-family" % NS["fo"]), "Courier New")
            self.assertEqual(properties(item).get("{%s}font-size" % NS["fo"]), "11pt")
            heading = next(h for h in body.findall(".//text:h", NS)
                           if h.get("{%s}outline-level" % NS["text"]) == "1")
            self.assertEqual(properties(heading).get("{%s}font-family" % NS["fo"]), "Arial")
            self.assertEqual(properties(heading).get("{%s}font-size" % NS["fo"]), "15pt")
            footer = styles.find(".//style:footer", NS)
            self.assertIsNotNone(footer.find(".//text:page-number", NS))
            self.assertIn("Pág.", "".join(footer.itertext()))
            with ZipFile(documents / record["presupuesto"]) as archive:
                budget_styles = ET.fromstring(archive.read("styles.xml"))
            body_style = next(s for s in budget_styles.findall(".//style:style", NS)
                              if s.get("{%s}name" % NS["style"]) == "ReportBody")
            self.assertEqual(body_style.find("style:text-properties", NS).get(
                "{%s}font-family" % NS["fo"]), "Times New Roman")
            self.assertEqual(body_style.find("style:text-properties", NS).get(
                "{%s}font-size" % NS["fo"]), "12pt")

    def test_list_expansion_preserves_preceding_empty_paragraphs_and_spans(self) -> None:
        """Respeta los párrafos vacíos y el texto y estilo alrededor de una lista."""
        xml = (
            '<root xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<text:p text:style-name="empty"/><text:p text:style-name="body">'
            '<text:span text:style-name="outer">Antes <text:span>MARKER</text:span> después'
            '</text:span></text:p></root>'
        )
        result = _expand_list_fields(xml, {"MARKER": "Inicio\n- Uno\n- Dos\nFinal"}, "Lista")
        root = ET.fromstring(result)
        self.assertEqual(root.find("text:p", NS).get("{%s}style-name" % NS["text"]), "empty")
        self.assertIn("Antes Inicio", "".join(root.itertext()))
        self.assertIn("Final después", "".join(root.itertext()))
        self.assertEqual(
            ["".join(item.itertext()) for item in root.findall(".//text:list-item", NS)],
            ["Uno", "Dos"],
        )

    def test_category_marker_requires_selected_category(self) -> None:
        """No elimina silenciosamente el marcador si falta la categoría."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            with self.assertRaisesRegex(ValueError, "Selecciona una categoría"):
                generate({**self.data, "Categoria_SDA": "", "Objeto_del_contrato": "{{categoría-SDA}}"},
                         self.tariff, root, documents, self.template)

    def test_existing_competence_row_is_reused(self) -> None:
        """Sustituye el contenido de la fila existente sin duplicarla."""
        with ZipFile(self.template) as archive:
            xml = archive.read("content.xml").decode("utf-8")
        template = _insert_competence(xml, DEFAULT_COMPETENCE)
        document = _insert_competence(template, "Justificación del expediente")
        self.assertEqual(document.count("Acreditación de la competencia municipal"), 1)
        self.assertNotIn(DEFAULT_COMPETENCE.splitlines()[0], document)
        self.assertIn("Justificación del expediente", document)
        body = ET.fromstring(document)
        rows = body.findall(".//table:table-row", NS)
        application = next(index for index, row in enumerate(rows)
                           if "Aplicación presupuestaria:" in "".join(row.itertext()))
        self.assertIn("Justificación del expediente", "".join(rows[application + 1].itertext()))

    def test_external_billing_replaces_template_values_without_copying_to_history(self) -> None:
        """Utiliza la facturación compartida sin guardarla en los datos del expediente."""
        billing = load_billing(self.library / "Datos" / "datos_facturacion.json")
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            expedition = {key: value for key, value in self.data.items()
                          if key not in {"Unidad_Tramitadora", "Departamento_factura_no_FACe"}}
            folder = generate(expedition, self.tariff, data, documents, self.template, billing=billing)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            self.assertNotIn("Unidad_Tramitadora", record["datos"])
            self.assertNotIn("Departamento_factura_no_FACe", record["datos"])
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
            text = " ".join(body.itertext())
            for value in billing.values():
                self.assertIn(value, text)
            self.assertNotIn("OF-OLD Oficina antigua", text)
            self.assertNotIn("OG-OLD Órgano antiguo", text)
            self.assertNotIn("https://old.test", text)

    def test_invalid_tariff_and_failed_output_are_reported(self) -> None:
        """No acepta identificadores duplicados ni deja un expediente parcial."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            tariff = root / "tarifa.csv"
            tariff.write_text("id;precio\n1;2\n1;3\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicado"):
                load_tariff(tariff)
            with self.assertRaises(TypeError):
                generate({**self.data, "extra": object()}, self.tariff, root, documents, self.template)
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["documentos", "tarifa.csv"])
            self.assertEqual(list(documents.iterdir()), [])

    def test_version_collision_and_same_folder_are_safe(self) -> None:
        """No sobrescribe una carpeta de documentos existente ni mezcla los destinos."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "datos"
            documents = root / "documentos"
            data.mkdir()
            documents.mkdir()
            existing = documents / "GEX2026123 - Presupuesto SDA.odt"
            existing.write_text("intacto", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "distintas"):
                generate(self.data, self.tariff, data, data, self.template)
            with self.assertRaisesRegex(ValueError, "Ya existe"):
                generate(self.data, self.tariff, data, documents, self.template)
            self.assertEqual(list(data.iterdir()), [])
            self.assertEqual(existing.read_text(encoding="utf-8"), "intacto")
            self.assertEqual(list(documents.iterdir()), [existing])

    def test_confirmed_overwrite_and_changed_file(self) -> None:
        """Sobrescribe solo las versiones confirmadas y conserva el historial."""
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            first = generate(self.data, self.tariff, data, documents, self.template)
            names = default_document_names(self.data)
            originals = {name: (documents / name).read_bytes() for name in names}
            second = generate({**self.data, "Asunto": "Modificado"}, self.tariff, data, documents,
                              self.template, overwrite=originals)
            self.assertTrue((first / "datos.json").exists())
            self.assertTrue((second / "datos.json").exists())
            self.assertNotEqual((documents / names[0]).read_bytes(), originals[names[0]])
            before = {name: (documents / name).read_bytes() for name in names}
            with self.assertRaisesRegex(ValueError, "cambiado"):
                generate(self.data, self.tariff, data, documents, self.template, overwrite=originals)
            self.assertEqual({name: (documents / name).read_bytes() for name in names}, before)
            self.assertEqual(len(history(data)), 2)

    def test_failed_overwrite_restores_original_documents(self) -> None:
        """Restaura los dos archivos si falla la escritura del segundo."""
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            names = default_document_names(self.data)
            originals = {names[0]: b"documento original", names[1]: b"presupuesto original"}
            for name, content in originals.items():
                (documents / name).write_bytes(content)
            original_open = Path.open

            def failing_open(path, *args, **kwargs):
                """Simula un error al escribir la segunda salida."""
                if path == documents / names[1] and args and args[0] == "xb":
                    raise OSError("Disco no disponible")
                return original_open(path, *args, **kwargs)

            with patch.object(Path, "open", failing_open), self.assertRaisesRegex(OSError, "Disco"):
                generate(self.data, self.tariff, data, documents, self.template, overwrite=originals)
            self.assertEqual({name: (documents / name).read_bytes() for name in names}, originals)
            self.assertEqual(sorted(path.name for path in documents.iterdir()), sorted(names))
            self.assertEqual(list(data.iterdir()), [])

    def test_failed_restore_preserves_backup(self) -> None:
        """Conserva el respaldo y comunica su ubicación si no puede restaurarlo."""
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            names = default_document_names(self.data)
            (documents / names[0]).write_bytes(b"original")
            original_open, original_rename = Path.open, Path.rename

            def failing_open(path, *args, **kwargs):
                """Simula un fallo en el presupuesto."""
                if path == documents / names[1] and args and args[0] == "xb":
                    raise OSError("Disco no disponible")
                return original_open(path, *args, **kwargs)

            def failing_rename(path, target):
                """Simula un fallo al restaurar el archivo original."""
                if path.parent.name.startswith(".sda-respaldo-"):
                    raise OSError("Restauración bloqueada")
                return original_rename(path, target)

            with patch.object(Path, "open", failing_open), patch.object(Path, "rename", failing_rename):
                with self.assertRaisesRegex(OSError, "respaldos se conservan"):
                    generate(self.data, self.tariff, data, documents, self.template,
                             overwrite={names[0]: b"original"})
            backups = list(documents.glob(".sda-respaldo-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / names[0]).read_bytes(), b"original")

    def test_invalid_document_names_leave_no_outputs(self) -> None:
        """Rechaza rutas, nombres reservados y nombres iguales antes de guardar."""
        with TemporaryDirectory() as directory:
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            for names in (("..\\fuera.odt", "otro.odt"), ("CON.odt", "otro.odt"),
                          ("mismo.odt", "MISMO.ODT"), ("archivo.pdf", "otro.odt")):
                with self.subTest(names=names), self.assertRaises(ValueError):
                    generate(self.data, self.tariff, data, documents, self.template, names)
            self.assertEqual(list(data.iterdir()), [])
            self.assertEqual(list(documents.iterdir()), [])

    def test_failed_document_write_cleans_both_new_folders(self) -> None:
        """Un fallo en la segunda salida no deja un expediente incompleto."""
        with TemporaryDirectory() as directory:
            data = Path(directory) / "datos"
            documents = Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            original_open = Path.open

            def failing_open(path, *args, **kwargs):
                """Simula un fallo al escribir el presupuesto."""
                if path.name.endswith(" - Presupuesto SDA.odt"):
                    raise OSError("Disco no disponible")
                return original_open(path, *args, **kwargs)

            with patch.object(Path, "open", failing_open), self.assertRaisesRegex(OSError, "Disco"):
                generate(self.data, self.tariff, data, documents, self.template)
            self.assertEqual(list(data.iterdir()), [])
            self.assertEqual(list(documents.iterdir()), [])

    def test_libreoffice_renders_header_and_document_values(self) -> None:
        """Comprueba los campos después de que Writer actualice el documento."""
        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        if not Path(soffice).is_file():
            self.skipTest("LibreOffice no está disponible.")
        from pypdf import PdfReader

        with TemporaryDirectory() as directory:
            root = Path(directory)
            documents = root / "documentos"
            documents.mkdir()
            folder = generate(self.data, self.tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            for key in ("archivo", "presupuesto"):
                document = documents / record[key]
                subprocess.run(
                    [soffice, f"-env:UserInstallation={(root / 'profile').as_uri()}", "--headless",
                     "--convert-to", "pdf", "--outdir", str(root), str(document)],
                    capture_output=True, check=True, timeout=90,
                )
                text = " ".join(page.extract_text() or ""
                                for page in PdfReader(root / (document.stem + ".pdf")).pages)
                expected = ["48,15"]
                if key == "archivo":
                    expected += ["2026", "123", "Departamento de prueba", "123.456",
                                 "Primera partida", "789.123", "Segunda partida",
                                 "Justificación adaptable.", "CUARENTA Y OCHO EUROS"]
                    self.assertNotIn("UNE 7019:1950", text)
                else:
                    expected += ["Azufre", "UNE 7019:1950", "58,26", "51,90"]
                for value in expected:
                    with self.subTest(document=key, value=value):
                        self.assertIn(value, text)

    def test_template_saved_by_libreoffice_can_be_used(self) -> None:
        """Conserva los campos y marcadores tras guardar la plantilla con Writer."""
        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        if not Path(soffice).is_file():
            self.skipTest("LibreOffice no está disponible.")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            templates = root / "plantillas"
            data = root / "datos"
            documents = root / "documentos"
            for path in (templates, data, documents):
                path.mkdir()
            subprocess.run(
                [soffice, f"-env:UserInstallation={(root / 'profile').as_uri()}", "--headless",
                 "--convert-to", "odt", "--outdir", str(templates), str(self.template)],
                capture_output=True, check=True, timeout=90,
            )
            folder = generate(self.data, self.tariff, data, documents, templates / self.template.name)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            with ZipFile(documents / record["archivo"]) as archive:
                body = ET.fromstring(archive.read("content.xml"))
            self.assertIn("Justificación adaptable.", "".join(body.itertext()))
            self.assertIn("Segunda partida", "".join(body.itertext()))

    def test_description_library_and_precise_measurements(self) -> None:
        """Conserva el CSV editable y muestra mediciones y precios exactos en ambos ODT."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "tarifa.csv"
            path.write_text(
                "id;material;ensayo;metodologia;precio_2026;unidad;observaciones\n"
                "a;Acero;Azufre;UNE 7019:1950;19.265;ud;Nota\n",
                encoding="utf-8",
            )
            tariff = save_tariff(path, load_tariff(path), {"a": "Descripción personalizada & detallada."})
            documents = root / "documentos"
            documents.mkdir()
            folder = generate({**self.data, "lineas": [{"id": "a", "cantidad": "2,555"}]},
                              tariff, root, documents, self.template)
            record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
            self.assertEqual(record["lineas_calculadas"][0]["descripcion"],
                             "Descripción personalizada & detallada.")
            for key in ("archivo", "presupuesto"):
                with ZipFile(documents / record[key]) as archive:
                    body = ET.fromstring(archive.read("content.xml"))
                text = " ".join(body.itertext())
                expected = ("49,22",)
                if key == "presupuesto":
                    expected += ("Descripción personalizada & detallada.", "UNE 7019:1950",
                                 "Nota", "2,555", "19,265")
                else:
                    self.assertNotIn("Descripción personalizada & detallada.", text)
                for value in expected:
                    self.assertIn(value, text)

    def test_installer_includes_code_without_library_resources(self) -> None:
        """Distribuye el código, pero no los datos de la biblioteca."""
        root = Path(__file__).resolve().parent.parent
        installer = (root / "installer" / "GestorDeProyectos.iss").read_text(encoding="utf-8-sig")
        build = (root / "build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn('Name: "utilidades\\sda"; Description: "Documentación SDA"; Types: full;', installer)
        self.assertIn('Source: "{#AppDist}\\tools\\utilidades\\sda\\*"', installer)
        self.assertIn('Components: not utilidades\\sda', installer)
        for resource in ("plantilla.odt", "tarifa.csv", "categorias_sda.csv", "delegaciones.txt"):
            self.assertFalse((root / "tools" / "utilidades" / "sda" / resource).exists())
            self.assertNotIn(f'"utilidades\\sda\\{resource}"', build)

    def test_external_library_requires_all_resources(self) -> None:
        """Exige una biblioteca externa completa sin crear archivos por su cuenta."""
        (self.library / "Datos" / "delegaciones.txt").unlink()
        with self.assertRaisesRegex(ValueError, "delegaciones.txt"):
            load_library(self.library)
        self.assertFalse((self.library / "Datos" / "delegaciones.txt").exists())

    def test_legacy_library_is_organized_without_overwriting(self) -> None:
        """Traslada los recursos anteriores y conserva plantillas personalizadas."""
        for name in ("tarifa.csv", "categorias_sda.csv", "delegaciones.txt", "datos_facturacion.json"):
            (self.library / "Datos" / name).rename(self.library / name)
        template = self.library / "Plantilla" / "plantilla.odt"
        template.rename(self.library / "plantilla.odt")
        selected = self.library / "personal.odt"
        shutil.copyfile(self.library / "plantilla.odt", selected)
        tariff = (self.library / "tarifa.csv").read_bytes()
        prepare_library(self.library, selected)
        self.assertEqual((self.library / "Datos" / "tarifa.csv").read_bytes(), tariff)
        self.assertTrue((self.library / "Plantilla" / "personal.odt").is_file())
        self.assertFalse(selected.exists())
        self.assertTrue((self.library / "Historial").is_dir())
        (self.library / "tarifa.csv").write_bytes(b"distinta")
        with self.assertRaisesRegex(ValueError, "dos versiones"):
            prepare_library(self.library)
        self.assertEqual((self.library / "tarifa.csv").read_bytes(), b"distinta")
        self.assertEqual((self.library / "Datos" / "tarifa.csv").read_bytes(), tariff)

    def test_migrates_indexed_library_records_and_preserves_missing_indexes(self) -> None:
        """Traslada los datos y conserva los índices que no tienen expediente."""
        data, destination = self.library / "Datos", self.library / "Historial"
        with TemporaryDirectory() as directory:
            documents = Path(directory)
            first = generate(self.data, self.tariff, data, documents, self.template)
            index = destination / (first.name + ".json")
            index.write_text(json.dumps({"carpeta": first.name}), encoding="utf-8")
            missing = destination / "Ausente.json"
            missing.write_text(json.dumps({"carpeta": "Ausente"}), encoding="utf-8")
            problems = migrate_library_history(self.library)
            self.assertEqual(len(problems), 1)
            self.assertIn("No se encuentra", problems[0])
            self.assertTrue(missing.exists())
            self.assertFalse(index.exists())
            self.assertFalse(first.exists())
            self.assertEqual(history(destination, "123 prueba")[0][0], destination / first.name)

    def test_import_old_history_keeps_originals_and_document_links(self) -> None:
        """Copia los datos antiguos una sola vez, conservando rutas y colisiones."""
        destination = self.library / "Historial"
        with TemporaryDirectory() as directory:
            source = Path(directory) / "anterior"
            source.mkdir()
            folder = generate(self.data, self.tariff, source, source.parent, self.template)
            record_path = folder / "datos.json"
            original = record_path.read_bytes()
            record = json.loads(original)
            record.pop("carpeta_documentos")
            record.pop("documentos_directos")
            record_path.write_text(json.dumps(record), encoding="utf-8")
            original = record_path.read_bytes()
            (folder / record["archivo"]).write_bytes(b"odt anterior")
            (folder / "anexo.txt").write_text("dato adicional", encoding="utf-8")
            (destination / folder.name).mkdir()
            self.assertEqual(import_old_history(source, destination), [])
            copies = history(destination)
            self.assertEqual(len(copies), 1)
            copied, restored = copies[0]
            self.assertNotEqual(copied.name, folder.name)
            self.assertEqual(restored["carpeta_documentos"], str(folder.resolve()))
            self.assertTrue(restored["documentos_directos"])
            self.assertEqual(restored["datos"], record["datos"])
            self.assertEqual((copied / "anexo.txt").read_text(encoding="utf-8"), "dato adicional")
            self.assertFalse((copied / record["archivo"]).exists())
            self.assertEqual(record_path.read_bytes(), original)
            self.assertEqual((folder / record["archivo"]).read_bytes(), b"odt anterior")
            self.assertEqual(import_old_history(source, destination), [])
            self.assertEqual(len(history(destination)), 1)

    def test_empty_history_needs_no_migration(self) -> None:
        """Una biblioteca sin expedientes es válida."""
        self.assertEqual(migrate_library_history(self.library), [])
        self.assertEqual(import_old_history(self.library / "Datos", self.library / "Historial"), [])
        self.assertEqual(history(self.library / "Historial"), [])


class SdaTariffRevisionTests(unittest.TestCase):
    """Comprueba la validación y el registro de ediciones de tarifas."""

    def test_revision_and_conflict_leave_valid_files(self) -> None:
        """Registra versiones consecutivas y rechaza errores sin alterar los archivos."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "tarifa.csv"
            path.write_text(
                "id;ensayo;empresa;precio_2026\n1;Ensayo;A;10\n",
                encoding="utf-8",
            )
            history = path.with_name("tarifa_historial.md")
            tariff = load_tariff(path)
            rows = [{**tariff.rows[0], "empresa": "B", "precio_2026": "12.5"}]
            tariff = save_tariff_revision(
                path, tariff, rows, original=path.read_bytes(), history_original=None,
                author="Autor", change_date="15/12/2026", change="Actualizar tarifa",
            )
            self.assertEqual(tariff.rows[0]["empresa"], "B")
            self.assertEqual(tariff.rows[0]["precio_2026"], "12.5")
            before_csv, before_history = path.read_bytes(), history.read_bytes()
            invalid = [{**tariff.rows[0], "precio_2026": "-1"}]
            with self.assertRaises(ValueError):
                save_tariff_revision(
                    path, tariff, invalid, original=before_csv, history_original=before_history,
                    author="Autor", change_date="15/12/2026", change="Inválido",
                )
            duplicate = [tariff.rows[0], tariff.rows[0]]
            with self.assertRaises(ValueError):
                save_tariff_revision(
                    path, tariff, duplicate, original=before_csv, history_original=before_history,
                    author="Autor", change_date="15/12/2026", change="Duplicado",
                )
            with self.assertRaises(ValueError):
                save_tariff_revision(
                    path, tariff, rows, original=before_csv, history_original=before_history,
                    author="", change_date="15/12/2026", change="Sin autor",
                )
            self.assertEqual(path.read_bytes(), before_csv)
            self.assertEqual(history.read_bytes(), before_history)
            with self.assertRaises(ValueError):
                save_tariff_revision(
                    path, tariff, rows, original=b"otra version", history_original=before_history,
                    author="Autor", change_date="15/12/2026", change="Conflicto",
                )
            self.assertEqual(path.read_bytes(), before_csv)
            self.assertEqual(history.read_bytes(), before_history)
            save_tariff_revision(
                path, tariff, rows, original=before_csv, history_original=before_history,
                author="Otra autora", change_date="16/12/2026", change="Revisión",
            )
            revisions, _ = read_revisions(history.read_text(encoding="utf-8"))
            self.assertEqual([revision.version for revision in revisions], [2, 1])
            self.assertEqual(revisions[0].author, "Otra autora")


class SdaQtTests(unittest.TestCase):
    """Comprueba el flujo de la utilidad desde la ventana principal."""

    @classmethod
    def setUpClass(cls) -> None:
        """Crea una aplicación Qt sin pantalla."""
        cls.application = QApplication.instance() or QApplication([])

    def _library(self, directory: str) -> Path:
        """Crea y selecciona una biblioteca externa para el diálogo."""
        library = create_library(Path(directory) / "biblioteca")
        (Path(directory) / "sda_biblioteca.json").write_text(
            json.dumps({"carpeta": str(library)}), encoding="utf-8",
        )
        return library

    def test_general_settings_selects_editable_sda_library(self) -> None:
        """La pestaña global cambia la carpeta SDA sin modificar sus archivos."""
        from budget_qt_settings import SettingsDialog
        from PySide6.QtWidgets import QDialog

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            first = self._library(directory)
            second = create_library(Path(directory) / "otra_biblioteca")
            original = (first / "Datos" / "tarifa.csv").read_bytes()
            window = BudgetMainWindow()
            try:
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                self.assertEqual(dialog.sda_field.text(), str(first))
                dialog.sda_field.setText(str(second))
                with patch("budget_qt_window.SettingsDialog", return_value=dialog), patch.object(
                    dialog, "exec", return_value=QDialog.DialogCode.Accepted,
                ):
                    window.open_report_settings()
                saved = json.loads((Path(directory) / "sda_biblioteca.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["carpeta"], str(second))
                self.assertEqual((first / "Datos" / "tarifa.csv").read_bytes(), original)
                dialog.close()
            finally:
                window.is_dirty = False
                window.close()
                self.application.processEvents()

    def test_zip_source_edits_and_generates_persistent_history(self) -> None:
        """Edita tarifa y facturación en el ZIP y conserva el historial al reabrir."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            archive = create_sda_zip(create_library(root / "biblioteca"), root / "Biblioteca SDA.zip")
            documents = root / "documentos"
            documents.mkdir()
            (root / "sda_biblioteca.json").write_text(json.dumps({"zip": str(archive)}), encoding="utf-8")
            window = BudgetMainWindow()
            tool = None
            try:
                window._open_tool("sda")
                tool = window.findChild(SdaWindow)
                self.assertIsNotNone(tool)
                self.assertEqual(tool.library_label.text(), str(archive))

                def edit_tariff(dialog):
                    """Modifica el precio y registra su autora."""
                    table = dialog.findChild(QTableWidget)
                    table.item(0, tool.tariff.columns.index("precio_2026")).setText("30")
                    dialog.findChild(QLineEdit, "tariffRevisionAuthor").setText("Autora")
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return dialog.result()

                def edit_billing(dialog):
                    """Modifica el campo municipal de la biblioteca."""
                    dialog.findChild(QLineEdit, "Unidad_Tramitadora").setText("UT-ZIP")
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return dialog.result()

                with patch.object(QDialog, "exec", edit_tariff):
                    tool._edit_library()
                with patch.object(QDialog, "exec", edit_billing):
                    tool._edit_billing()
                tool.document_destination = documents
                tool.table.item(0, tool.table.columnCount() - 2).setText("1")
                with patch.object(tool, "_choose_document_names",
                                  return_value=("documento.odt", "presupuesto.odt")), \
                        patch.object(QMessageBox, "information"):
                    tool._generate()
                with ZipFile(archive) as output:
                    self.assertIn(b"30", output.read("Datos/tarifa.csv"))
                    self.assertIn(b"Autora", output.read("Datos/tarifa_historial.md"))
                    self.assertEqual(json.loads(output.read("Datos/datos_facturacion.json"))["Unidad_Tramitadora"], "UT-ZIP")
                    self.assertEqual(len([name for name in output.namelist()
                                          if name.startswith("Historial/") and name.endswith("/datos.json")]), 1)
                self.assertTrue((documents / "documento.odt").is_file())
                tool._dirty = False
                tool.close()
                window._open_tool("sda")
                reopened = next(item for item in window._project_windows
                                if isinstance(item, SdaWindow) and item.isVisible())
                self.assertEqual(reopened.tariff.rows[0]["precio_2026"], "30")
                self.assertEqual(reopened.history_table.rowCount(), 1)
                reopened.close()
            finally:
                if tool is not None and tool.isVisible():
                    tool._dirty = False
                    tool.close()
                window.close()
                self.application.processEvents()

    def test_detect_zip_sda_from_general_settings(self) -> None:
        """Detecta el ZIP municipal por nombre y lo guarda sin copiar su contenido."""
        from budget_qt_settings import SettingsDialog

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            archive = create_sda_zip(create_library(root / "biblioteca"), root / "Biblioteca SDA.zip")
            before = archive.read_bytes()
            window = BudgetMainWindow()
            try:
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                with patch("budget_qt_settings.QFileDialog.getExistingDirectory", return_value=directory), \
                        patch("budget_qt_settings.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
                    dialog._detect_library_sources()
                self.assertEqual(dialog.sda_field.text(), str(archive))
                with patch("budget_qt_window.SettingsDialog", return_value=dialog), patch.object(
                    dialog, "exec", return_value=QDialog.DialogCode.Accepted,
                ):
                    window.open_report_settings()
                self.assertEqual(json.loads((root / "sda_biblioteca.json").read_text(encoding="utf-8"))["zip"],
                                 str(archive))
                self.assertEqual(archive.read_bytes(), before)
                dialog.close()
            finally:
                window.is_dirty = False
                window.close()
                self.application.processEvents()

    def test_zip_template_changes_require_explicit_save(self) -> None:
        """La plantilla modificada se sincroniza expresamente al ZIP bloqueado."""
        from tools.utilidades.sda.qt_window import SdaWindow
        from tools.utilidades.sda.zip_library import SdaZipLibrary

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            archive = create_sda_zip(create_library(root / "biblioteca"), root / "sda.zip")
            window = BudgetMainWindow()
            session = SdaZipLibrary(archive)
            tool = SdaWindow(window, session.root, zip_library=session)
            try:
                content = BytesIO()
                with ZipFile(tool.template_path) as source, ZipFile(content, "w") as changed:
                    for info in source.infolist():
                        data = source.read(info.filename)
                        changed.writestr(info, data + b"\n<!-- revisada -->" if info.filename == "content.xml" else data)
                tool.template_path.write_bytes(content.getvalue())
                with patch.object(QMessageBox, "information"):
                    tool._save_zip_template()
                with ZipFile(archive) as source:
                    with ZipFile(BytesIO(source.read("Plantilla/plantilla.odt"))) as template:
                        self.assertIn(b"revisada", template.read("content.xml"))
                self.assertEqual(tool._template_original, content.getvalue())
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_source_preferences_are_outside_repository(self) -> None:
        """En desarrollo las preferencias SDA no se guardan en la raíz del código."""
        from tools.utilidades.sda import settings_directory

        with TemporaryDirectory() as directory, patch.dict(os.environ, {"APPDATA": directory}):
            root = Path(__file__).resolve().parent.parent
            app = SimpleNamespace(preferences_path=root / "preferencias.json")
            self.assertEqual(settings_directory(app), Path(directory) / "Gestor de Proyectos")

    def test_first_open_requires_and_remembers_external_library(self) -> None:
        """Una selección inicial válida se recuerda; cancelar no abre la utilidad."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = create_library(Path(directory) / "biblioteca")
            window = BudgetMainWindow()
            try:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No), \
                        patch.object(QFileDialog, "getExistingDirectory", return_value=""):
                    window._open_tool("sda")
                self.assertIsNone(window.findChild(SdaWindow))
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No), \
                        patch.object(QFileDialog, "getExistingDirectory", return_value=str(library)):
                    window._open_tool("sda")
                self.assertEqual(window.findChild(SdaWindow).library_path, library)
                self.assertEqual(json.loads((Path(directory) / "sda_biblioteca.json").read_text(
                    encoding="utf-8"))["carpeta"], str(library))
            finally:
                window.close()
                self.application.processEvents()

    def test_first_open_accepts_zip_library(self) -> None:
        """Permite elegir un ZIP directamente al abrir SDA por primera vez."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            archive = create_sda_zip(create_library(root / "biblioteca"), root / "sda.zip")
            window = BudgetMainWindow()
            try:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                        patch.object(QFileDialog, "getOpenFileName", return_value=(str(archive), "")):
                    window._open_tool("sda")
                tool = window.findChild(SdaWindow)
                self.assertIsNotNone(tool)
                self.assertEqual(tool.library_label.text(), str(archive))
                self.assertEqual(json.loads((root / "sda_biblioteca.json").read_text(encoding="utf-8"))["zip"],
                                 str(archive))
                self.assertTrue(archive.with_suffix(".sda.lock").is_file())
                tool.close()
                self.assertFalse(archive.with_suffix(".sda.lock").exists())
            finally:
                window.close()
                self.application.processEvents()

    def test_windows_folder_pickers_use_native_explorer(self) -> None:
        """Las carpetas SDA usan el selector nativo y restauran el estado de Qt."""
        from PySide6.QtCore import Qt
        from tools.utilidades.sda.qt_window import SdaWindow

        attribute = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
        original = self.application.testAttribute(attribute)
        try:
            with TemporaryDirectory() as directory, patch(
                "budget_qt_window.user_data_directory", return_value=Path(directory),
            ):
                library = create_library(Path(directory) / "biblioteca")
                window = BudgetMainWindow()
                tool = SdaWindow(window, library)
                try:
                    self.application.setAttribute(attribute, True)

                    def cancel(*_args):
                        """Comprueba el estado durante cada selección."""
                        self.assertFalse(self.application.testAttribute(attribute))
                        return ""

                    with (
                        patch("qt_localization.sys.platform", "win32"),
                        patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No),
                        patch.object(QFileDialog, "getExistingDirectory", side_effect=cancel) as picker,
                    ):
                        window._open_tool("sda")
                        tool._choose_library_folder()
                        tool._choose_document_destination()
                    self.assertEqual(picker.call_count, 3)
                    self.assertTrue(self.application.testAttribute(attribute))
                finally:
                    tool._dirty = False
                    tool.close()
                    window.close()
        finally:
            self.application.setAttribute(attribute, original)

    def test_switch_library_reloads_resources(self) -> None:
        """Al cambiar de biblioteca se usan sus archivos sin modificar la anterior."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            first = self._library(directory)
            second = create_library(Path(directory) / "otra")
            (second / "Datos" / "delegaciones.txt").write_text("Delegación distinta\n", encoding="utf-8")
            original = (first / "Datos" / "tarifa.csv").read_bytes()
            window = BudgetMainWindow()
            tool = SdaWindow(window, first)
            try:
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(second)):
                    tool._choose_library_folder()
                self.assertEqual(tool.library_path, second)
                self.assertEqual(tool.history_destination, second / "Historial")
                self.assertEqual(tool.delegations, ["Delegación distinta"])
                self.assertEqual(tool.tariff_path, second / "Datos" / "tarifa.csv")
                self.assertEqual((first / "Datos" / "tarifa.csv").read_bytes(), original)
                self.assertEqual(json.loads((Path(directory) / "sda_biblioteca.json").read_text(
                    encoding="utf-8"))["carpeta"], str(second))
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_edit_billing_and_read_changes_on_generation(self) -> None:
        """Guarda la configuración externa y relee las modificaciones antes de generar."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            data, documents = Path(directory) / "datos", Path(directory) / "documentos"
            data.mkdir()
            documents.mkdir()
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                def edit(dialog):
                    """Modifica el DIR3 compartido."""
                    dialog.findChild(QLineEdit, "Unidad_Tramitadora").setText("UT-EDITADA")
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return dialog.result()

                with patch.object(QDialog, "exec", edit):
                    tool._edit_billing()
                path = library / "Datos" / "datos_facturacion.json"
                self.assertEqual(load_billing(path)["Unidad_Tramitadora"], "UT-EDITADA")
                values = load_billing(path)
                values["Unidad_Tramitadora"] = "UT-EXTERNA"
                path.write_text(json.dumps(values), encoding="utf-8")
                tool.document_destination = documents
                tool.table.item(0, tool.table.columnCount() - 2).setText("1")
                with patch.object(tool, "_choose_document_names",
                                  return_value=("documento.odt", "presupuesto.odt")), \
                        patch.object(QMessageBox, "information"):
                    tool._generate()
                with ZipFile(documents / "documento.odt") as archive:
                    self.assertIn(b"UT-EXTERNA", archive.read("content.xml"))
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_missing_billing_can_be_created_and_blocks_generation(self) -> None:
        """Una biblioteca antigua exige configurar facturación antes de generar."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            path = library / "Datos" / "datos_facturacion.json"
            original = load_billing(path)
            path.unlink()
            documents = Path(directory) / "documentos"
            documents.mkdir()
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                tool.document_destination = documents
                with patch.object(QMessageBox, "critical") as error, \
                        patch.object(tool, "_choose_document_names") as choose:
                    tool._generate()
                error.assert_called_once()
                choose.assert_not_called()
                self.assertEqual(list((library / "Historial").iterdir()), [])
                self.assertEqual(list(documents.iterdir()), [])

                def edit(dialog):
                    """Crea el archivo a partir de los datos introducidos."""
                    for key, value in original.items():
                        dialog.findChild(QLineEdit, key).setText(value)
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return dialog.result()

                with patch.object(QDialog, "exec", edit):
                    tool._edit_billing()
                self.assertEqual(load_billing(path), original)
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_editors_fit_in_editable_table_rows(self) -> None:
        """Los editores de aplicaciones y cantidades caben en sus filas."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                tool.show()
                tool.applications.setItem(0, 0, QTableWidgetItem("123"))
                for tab, table, column in (
                    (0, tool.applications, 0), (1, tool.table, tool.table.columnCount() - 2),
                ):
                    tool.tabs.setCurrentIndex(tab)
                    table.scrollToItem(table.item(0, column))
                    table.setCurrentCell(0, column)
                    table.editItem(table.item(0, column))
                    self.application.processEvents()
                    editor = table.findChild(QLineEdit)
                    self.assertIsNotNone(editor)
                    self.assertGreaterEqual(editor.height(), editor.minimumSizeHint().height())
                tool._add_application()
                self.assertEqual(tool.applications.rowHeight(1), tool.applications.rowHeight(0))
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_laboratory_delivery_suggestion_preserves_edits(self) -> None:
        """Sugiere la entrega solo para laboratorio sin sustituir el texto del usuario."""
        from tools.utilidades.sda.qt_window import LABORATORY_DELIVERY, SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                tool.fields["Tipo_de_Contrato"].setCurrentText("Servicios")
                category = tool.fields["Categoria_SDA"]
                location = tool.fields["Lugar_de_Ejecucion"]
                category.setCurrentIndex(1)
                self.assertEqual(location.toPlainText(), LABORATORY_DELIVERY)
                category.setCurrentIndex(0)
                self.assertEqual(location.toPlainText(), "")
                location.setPlainText("Lugar personalizado")
                category.setCurrentIndex(1)
                self.assertEqual(location.toPlainText(), "Lugar personalizado")
                category.setCurrentIndex(0)
                self.assertEqual(location.toPlainText(), "Lugar personalizado")
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_contract_form_field_order(self) -> None:
        """Sitúa asunto y categoría junto a los campos que les corresponden."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                form = tool.fields["Nombre_expediente"].parentWidget().layout()
                row = lambda key: form.getWidgetPosition(tool.fields[key])[0]
                self.assertEqual(row("Asunto"), row("Nombre_expediente") + 1)
                self.assertEqual(row("Categoria_SDA"), row("Tipo_de_Contrato") + 1)
                self.assertEqual(row("Delegacion"), row("Categoria_SDA") + 1)
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_select_and_edit_persistent_library(self) -> None:
        """Edita la tarifa externa y recuerda su carpeta."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            window = BudgetMainWindow()
            try:
                tool = SdaWindow(window, library)
                self.assertIn("Biblioteca comprobada", tool.library_valid.text())
                tool.table.item(0, tool.table.columnCount() - 2).setText("2")
                self.assertEqual(
                    [tool.table.horizontalHeaderItem(i).text() for i in range(tool.table.columnCount())],
                    ["Material", "Ensayo", "Precio 2026", "Unidad", "Cantidad", "Importe"],
                )
                tariff_path = library / "Datos" / "tarifa.csv"

                def edit(dialog):
                    """Simula editar y guardar una partida en la biblioteca."""
                    table = dialog.findChild(QTableWidget)
                    table.item(0, tool.tariff.columns.index("precio_2026")).setText("30")
                    dialog.findChild(QTextEdit).setPlainText("Texto revisado")
                    dialog.findChild(QLineEdit, "tariffRevisionAuthor").setText("Autor de prueba")
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return QDialog.DialogCode.Accepted

                with patch.object(QDialog, "exec", edit), patch.object(QMessageBox, "critical") as error:
                    tool._edit_library()
                error.assert_not_called()
                self.assertEqual(load_tariff(tariff_path).rows[0]["descripcion"], "Texto revisado")
                self.assertEqual(load_tariff(tariff_path).rows[0]["precio_2026"], "30")
                self.assertEqual(tool.table.item(0, tool.table.columnCount() - 2).text(), "2")
                self.assertEqual(tool.table.item(0, tool.table.columnCount() - 1).text(), "60,00 €")
                self.assertTrue((library / "Datos" / "tarifa_historial.md").is_file())
                reopened = SdaWindow(window, library)
                self.assertEqual(reopened.tariff_path, tariff_path)
                self.assertEqual(reopened.tariff.rows[0]["descripcion"], "Texto revisado")
                tool._dirty = False
                tool.close()
                reopened.close()
            finally:
                window.close()
                self.application.processEvents()

    def test_compare_company_tariffs_preserves_selected_lines(self) -> None:
        """Agrupa coincidencias entre empresas sin mezclar precios ni cantidades."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            (library / "Datos" / "tarifa.csv").write_text(
                "id;material;ensayo;anio_tarifa;empresa;metodologia;precio_2026;unidad\n"
                "1;Suelo;Granulometría;2026;A;Método A;10;ud\n"
                "2;Árido;Granulometría;2026;B;Otro;99;ud\n"
                "3;Suelo;Otro;2026;A;Método;1;ud\n"
                "4;suelo;GRANULOMETRÍA;2026;B;Método B;20;ud\n"
                "5;Suelo;Otro;2025;A;Método;2;ud\n",
                encoding="utf-8",
            )
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                self.assertEqual(
                    [tool.table.horizontalHeaderItem(i).text()
                     for i in range(tool.table.columnCount())],
                    ["Material", "Ensayo", "Empresa", "Año tarifa", "Precio 2026",
                     "Unidad", "Cantidad", "Importe"],
                )
                quantity = tool.table.columnCount() - 2
                tool.table.item(3, quantity).setText("2")
                tool.multiple_companies.setChecked(True)
                self.assertEqual(
                    [tool.table.isRowHidden(i) for i in range(5)],
                    [False, True, True, False, True],
                )
                header = tool.table.verticalHeader()
                self.assertEqual([header.logicalIndex(i) for i in range(2)], [0, 3])
                self.assertEqual(tool._data()["lineas"], [{"id": "4", "cantidad": "2"}])
                self.assertEqual(tool.table.item(3, quantity + 1).text(), "40,00 €")
                tool.search.setText("método b")
                self.assertTrue(tool.table.isRowHidden(0))
                self.assertFalse(tool.table.isRowHidden(3))
                tool.search.clear()
                tool.multiple_companies.setChecked(False)
                self.assertEqual([header.logicalIndex(i) for i in range(5)], list(range(5)))
                self.assertEqual(tool.table.item(3, quantity).text(), "2")
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_invalid_library_selection_keeps_checked_library(self) -> None:
        """Una selección inválida muestra el error y conserva la biblioteca anterior."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            invalid = Path(directory) / "incompleta"
            invalid.mkdir()
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(invalid)), \
                        patch.object(QMessageBox, "critical") as error:
                    tool._choose_library_folder()
                error.assert_called_once()
                self.assertEqual(tool.library_path, library.resolve())
                self.assertIn("Biblioteca comprobada", tool.library_valid.text())
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_editable_template_is_copied_remembered_and_used(self) -> None:
        """Una plantilla elegida en la biblioteca se recuerda y afecta al documento."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            library = self._library(directory)
            window = BudgetMainWindow()
            try:
                tool = SdaWindow(window, library)
                template = library / "Plantilla" / "personal.odt"
                shutil.copyfile(library / "Plantilla" / "plantilla.odt", template)
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(template), "")):
                    tool._choose_template()
                with patch.object(QDesktopServices, "openUrl", return_value=True) as open_template:
                    tool._edit_template()
                open_template.assert_called_once()
                self.assertEqual(tool.template_path, template)
                with ZipFile(template) as archive:
                    entries = [(entry, archive.read(entry.filename)) for entry in archive.infolist()]
                with ZipFile(template, "w") as archive:
                    for entry, content in entries:
                        if entry.filename == "content.xml":
                            content = content.replace(b"Documento t", b"Plantilla personalizada t", 1)
                        archive.writestr(entry, content)
                reopened = SdaWindow(window, library)
                self.assertEqual(reopened.template_path, template)
                data = root / "datos"
                documents = root / "documentos"
                data.mkdir()
                documents.mkdir()
                folder = generate({"lineas": [{"id": tool.tariff.rows[0]["id"], "cantidad": "1"}]},
                                  tool.tariff, data, documents, reopened.template_path)
                record = json.loads((folder / "datos.json").read_text(encoding="utf-8"))
                with ZipFile(documents / record["archivo"]) as archive:
                    self.assertIn(b"Plantilla personalizada", archive.read("content.xml"))
                tool.close()
                reopened.close()
            finally:
                window.close()
                self.application.processEvents()

    def test_menu_generation_filter_and_history_restore(self) -> None:
        """Genera, busca y recupera un expediente sin necesitar presupuesto."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            data_path = Path(directory) / "datos"
            document_path = Path(directory) / "documentos"
            data_path.mkdir()
            document_path.mkdir()
            (Path(directory) / "sda_carpetas.json").write_text(
                json.dumps({"datos": str(data_path)}), encoding="utf-8",
            )
            window = BudgetMainWindow()
            try:
                menu = next(action.menu() for action in window.menuBar().actions()
                            if action.text() == "Utilidades")
                action = next(action for action in menu.actions() if action.text() == "Documentación SDA")
                action.trigger()
                tool = window.findChild(SdaWindow)
                self.assertIsNotNone(tool)
                self.assertIsNone(window.project_path)
                tool.fields["Agno"].setText("2026")
                tool.fields["Num_expediente"].setText("123")
                tool.fields["Nombre_expediente"].setText("Contrato de prueba")
                tool.fields["mejoras_tecnicas"].setPlainText("Mejora opcional")
                tool.fields["Tipo_de_Contrato"].setCurrentText("Servicios")
                self.assertGreater(tool.fields["Categoria_SDA"].count(), 0)
                tool.fields["Asunto"].setText("Ensayo sintético")
                tool.applications.setItem(0, 0, QTableWidgetItem("123"))
                tool.applications.setItem(0, 1, QTableWidgetItem("Primera"))
                tool._add_application()
                tool.applications.setItem(1, 0, QTableWidgetItem("456"))
                tool.applications.setItem(1, 1, QTableWidgetItem("Segunda"))
                tool.fields["acreditacion_competencia"].setPlainText("Justificación del expediente")
                tool.table.item(0, tool.table.columnCount() - 2).setText("2,5")
                self.assertIn("58,26", tool.total_label.text())
                tool.search.setText("un texto que no coincide")
                self.assertTrue(tool.table.isRowHidden(0))
                def choose_names(dialog):
                    """Comprueba los nombres propuestos y personaliza ambos archivos."""
                    document = dialog.findChild(QLineEdit, "sdaDocumentName")
                    budget = dialog.findChild(QLineEdit, "sdaBudgetName")
                    self.assertEqual(document.text(), "GEX2026123 - Documento tecnico licitacion SDA.odt")
                    self.assertEqual(budget.text(), "GEX2026123 - Presupuesto SDA.odt")
                    document.setText("Documento elegido.odt")
                    budget.setText("Presupuesto elegido.odt")
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return dialog.result()

                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=str(document_path)),
                    patch.object(QMessageBox, "information") as notification,
                    patch.object(QDialog, "exec", choose_names),
                ):
                    tool._generate()
                notification.assert_called_once()
                self.assertEqual(len(tool._history), 1)
                reopened = SdaWindow(window, library)
                self.assertEqual(reopened.history_destination, library / "Historial")
                self.assertEqual(reopened.document_destination, document_path)
                self.assertEqual(len(reopened._history), 1)
                reopened.close()
                tool.history_table.selectRow(0)
                original_folder, record = tool._history[0]
                self.assertEqual(original_folder.parent, library / "Historial")
                self.assertTrue((original_folder / "datos.json").is_file())
                self.assertEqual(record["archivo"], "Documento elegido.odt")
                self.assertEqual(record["presupuesto"], "Presupuesto elegido.odt")
                alternate = Path(directory) / "otras salidas"
                alternate.mkdir()
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(alternate)):
                    tool._choose_document_destination()
                with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
                    tool._open_document()
                    tool._open_document("presupuesto")
                opened = [Path(call.args[0].toLocalFile()) for call in open_url.call_args_list]
                self.assertEqual(opened, [document_path / record["archivo"],
                                          document_path / record["presupuesto"]])
                legacy = data_path / "Expediente antiguo"
                legacy.mkdir()
                old_record = {key: value for key, value in record.items() if key != "carpeta_documentos"}
                (legacy / "datos.json").write_text(json.dumps(old_record), encoding="utf-8")
                (legacy / old_record["archivo"]).write_bytes(b"antiguo")
                tool._migrate_history(library)
                tool._refresh_history()
                legacy_row = next(index for index, (_, item) in enumerate(tool._history)
                                  if item.get("origen_historial") == str(legacy.resolve()))
                tool.history_table.selectRow(legacy_row)
                with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
                    tool._open_document()
                self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), legacy / old_record["archivo"])
                separated = data_path / "Expediente con documentos separados"
                separated.mkdir()
                old_documents = document_path / separated.name
                old_documents.mkdir()
                separate_record = {key: value for key, value in record.items()
                                   if key != "documentos_directos"}
                separate_record["carpeta_documentos"] = str(old_documents)
                (separated / "datos.json").write_text(json.dumps(separate_record), encoding="utf-8")
                (old_documents / separate_record["archivo"]).write_bytes(b"antiguo")
                tool._migrate_history(library)
                tool._refresh_history()
                tool.history_table.selectRow(next(
                    index for index, (_, item) in enumerate(tool._history)
                    if item.get("origen_historial") == str(separated.resolve())
                ))
                with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
                    tool._open_document()
                self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()),
                                 old_documents / separate_record["archivo"])
                tool.history_table.selectRow(next(
                    index for index, (folder, _) in enumerate(tool._history) if folder == original_folder
                ))
                tool.fields["Asunto"].setText("Otro asunto")
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    tool._load_history()
                self.assertEqual(tool.fields["Asunto"].text(), "Ensayo sintético")
                self.assertEqual(tool.fields["Nombre_expediente"].text(), "Contrato de prueba")
                self.assertEqual(tool.fields["mejoras_tecnicas"].toPlainText(), "Mejora opcional")
                self.assertEqual(tool.applications.item(1, 0).text(), "456")
                self.assertEqual(tool.applications.item(1, 1).text(), "Segunda")
                self.assertEqual(tool.fields["acreditacion_competencia"].toPlainText(),
                                 "Justificación del expediente")
                self.assertEqual(tool.table.item(0, tool.table.columnCount() - 2).text(), "2,5")
                self.assertIn("58,26", tool.total_label.text())
                self.assertFalse(window.budget_items)
            finally:
                for child in window._project_windows:
                    if hasattr(child, "_dirty"):
                        child._dirty = False
                window.close()
                self.application.processEvents()

    def test_cancel_document_names_does_not_generate(self) -> None:
        """Cancelar el diálogo de nombres no crea ni datos ni documentos."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            documents = Path(directory) / "documentos"
            documents.mkdir()
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                tool.document_destination = documents
                with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Rejected):
                    tool._generate()
                self.assertEqual(list((library / "Historial").iterdir()), [])
                self.assertEqual(list(documents.iterdir()), [])
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_confirm_overwrite_in_names_dialog(self) -> None:
        """Permite confirmar o cancelar la sustitución desde el diálogo de nombres."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            library = self._library(directory)
            documents = Path(directory) / "documentos"
            documents.mkdir()
            window = BudgetMainWindow()
            tool = SdaWindow(window, library)
            try:
                tool.document_destination = documents
                tool.table.item(0, tool.table.columnCount() - 2).setText("1")
                names = default_document_names(tool._data())
                original = documents / names[0]
                original.write_bytes(b"contenido anterior")

                def accept_names(dialog):
                    """Acepta los nombres por defecto del diálogo."""
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text() == "Guardar").click()
                    return dialog.result()

                with patch.object(QDialog, "exec", accept_names), \
                        patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No), \
                        patch.object(QMessageBox, "information"):
                    tool._generate()
                self.assertEqual(original.read_bytes(), b"contenido anterior")
                self.assertEqual(history(library / "Historial"), [])
                with patch.object(QDialog, "exec", accept_names), \
                        patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question, \
                        patch.object(QMessageBox, "information"):
                    tool._generate()
                self.assertIn(names[0], question.call_args.args[2])
                self.assertTrue((documents / names[1]).is_file())
                self.assertNotEqual(original.read_bytes(), b"contenido anterior")
                self.assertEqual(len(history(library / "Historial")), 1)
            finally:
                tool._dirty = False
                tool.close()
                window.close()
                self.application.processEvents()

    def test_restore_warns_if_tariff_has_changed(self) -> None:
        """No restaura datos silenciosamente con precios diferentes."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            self._library(directory)
            data_path = Path(directory) / "datos"
            document_path = Path(directory) / "documentos"
            data_path.mkdir()
            document_path.mkdir()
            window = BudgetMainWindow()
            try:
                window._open_tool("sda")
                tool = window.findChild(SdaWindow)
                tool.fields["Asunto"].setText("Expediente anterior")
                tool.table.item(0, tool.table.columnCount() - 2).setText("1")
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(document_path)), \
                        patch.object(QMessageBox, "information"), \
                        patch.object(tool, "_choose_document_names",
                                     return_value=default_document_names(tool._data())):
                    tool._generate()
                tool.history_table.selectRow(0)
                tool.fields["Asunto"].setText("Datos actuales")
                tool.tariff.rows[0][tool.tariff.price_column] = "99.99"
                with patch.object(QMessageBox, "question", side_effect=[
                    QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No,
                ]) as question:
                    tool._load_history()
                self.assertEqual(question.call_count, 2)
                self.assertEqual(tool.fields["Asunto"].text(), "Datos actuales")
            finally:
                for child in window._project_windows:
                    if hasattr(child, "_dirty"):
                        child._dirty = False
                window.close()
                self.application.processEvents()


if __name__ == "__main__":
    unittest.main()
