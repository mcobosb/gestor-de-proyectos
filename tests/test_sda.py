"""Pruebas de generación e interfaz de la utilidad SDA."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from budget_qt_window import BudgetMainWindow
from tools.utilidades.sda.generation import (
    TEMPLATE, calculate, generate, history, load_tariff,
)


NS = {
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
}


class SdaGenerationTests(unittest.TestCase):
    """Comprueba importes, plantilla, archivos y recuperación."""

    def setUp(self) -> None:
        """Prepara datos sintéticos sobre la tarifa distribuida."""
        self.tariff = load_tariff()
        self.data = {
            "Agno": "2026", "Num_expediente": "123", "Asunto": "Prueba <&>",
            "Tipo_de_Contrato": "Servicios", "Delegacion": "Delegación de prueba",
            "Categoria_SDA": "Categoría", "Objeto_del_contrato": "Primera línea\nSegunda & tercera",
            "Departamento_factura_no_FACe": "Departamento de prueba",
            "caracteristicas_lotes": "Característica de prueba",
            "costes_directos_indirectos": "Costes de prueba",
            "costes_salariales": "Salarios de prueba",
            "otra_documentacion": "Documentación de prueba",
            "iva_pct": "21", "prorrogas": "2,25", "modificaciones": "1",
            "opciones_mejoras": "0,50",
            "lineas": [{"id": self.tariff.rows[0]["id"], "cantidad": "2,5"}],
        }

    def test_rounding_and_estimated_value(self) -> None:
        """Redondea cada línea y separa el IVA del valor estimado."""
        lines, summary = calculate(self.data, self.tariff)
        self.assertEqual(str(lines[0]["importe"]), "48.15")
        self.assertEqual(
            [amount for _, amount in summary], ["48,15", "10,11", "58,26", "51,90"],
        )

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
            destination = Path(directory)
            first = generate(self.data, self.tariff, destination)
            original = (first / "datos.json").read_bytes()
            second = generate(self.data, self.tariff, destination)
            self.assertNotEqual(first, second)
            self.assertTrue(second.name.endswith("(v2)"))
            self.assertEqual((first / "datos.json").read_bytes(), original)
            record = json.loads(original)
            self.assertEqual(record["datos"], self.data)
            self.assertEqual(record["lineas_calculadas"][0]["importe"], "48.15")
            self.assertEqual(record["resumen"]["Valor estimado del contrato (sin IVA)"], "51,90")
            with ZipFile(first / record["archivo"]) as odt:
                body = ET.fromstring(odt.read("content.xml"))
                styles = ET.fromstring(odt.read("styles.xml"))
            text = "".join(body.itertext())
            for value in ("Prueba <&>", "Primera línea", "Segunda & tercera",
                          "Departamento de prueba", "Característica de prueba",
                          "Costes de prueba", "Salarios de prueba", "Documentación de prueba",
                          "48,15", "58,26", "51,90"):
                self.assertIn(value, text)
            self.assertNotIn("Tabla de elementos y unidades que conforman", text)
            table = body.find(".//table:table[@table:name='TablaPresupuesto']", NS)
            self.assertIsNotNone(table)
            self.assertEqual(len(table.findall(".//table:table-row", NS)), 6)
            field = "{%s}name" % NS["text"]
            values = [(item.get(field), "".join(item.itertext()))
                      for item in styles.findall(".//text:user-field-get", NS)]
            self.assertIn(("Agno", "2026"), values)
            self.assertIn(("Num_expediente", "123"), values)
            declarations = {
                item.get(field): item.get("{%s}string-value" % NS["office"])
                for item in body.findall(".//text:user-field-decl", NS)
            }
            self.assertEqual(declarations["Agno"], "2026")
            self.assertEqual(declarations["Num_expediente"], "123")
            department = [item for item in body.findall(".//text:user-field-get", NS)
                          if item.get(field) == "Departamento_factura_no_FACe"]
            self.assertEqual(["".join(item.itertext()) for item in department], ["Departamento de prueba"])
            self.assertEqual(len(history(destination, "123 prueba")), 2)
            self.assertEqual(history(destination, "ninguna coincidencia"), [])

    def test_invalid_tariff_and_failed_output_are_reported(self) -> None:
        """No acepta identificadores duplicados ni deja un expediente parcial."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            tariff = root / "tarifa.csv"
            tariff.write_text("id;precio\n1;2\n1;3\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicado"):
                load_tariff(tariff)
            with self.assertRaises(TypeError):
                generate({**self.data, "extra": object()}, self.tariff, root)
            self.assertEqual([path.name for path in root.iterdir()], ["tarifa.csv"])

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
            folder = generate(self.data, self.tariff, root)
            document = next(folder.glob("*.odt"))
            subprocess.run(
                [soffice, f"-env:UserInstallation={(root / 'profile').as_uri()}", "--headless",
                 "--convert-to", "pdf", "--outdir", str(root), str(document)],
                capture_output=True, check=True, timeout=90,
            )
            text = " ".join(page.extract_text() or ""
                            for page in PdfReader(root / (document.stem + ".pdf")).pages)
            for value in ("2026", "123", "Departamento de prueba", "48,15", "58,26", "51,90"):
                with self.subTest(value=value):
                    self.assertIn(value, text)

    def test_installer_includes_the_utility_and_its_resources(self) -> None:
        """Distribuye los recursos y permite desmarcar la utilidad."""
        root = Path(__file__).resolve().parent.parent
        installer = (root / "installer" / "GestorDeProyectos.iss").read_text(encoding="utf-8-sig")
        build = (root / "build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn('Name: "utilidades\\sda"; Description: "Documentación SDA"; Types: full;', installer)
        self.assertIn('Source: "{#AppDist}\\tools\\utilidades\\sda\\*"', installer)
        self.assertIn('Components: not utilidades\\sda', installer)
        for resource in ("plantilla.odt", "tarifa.csv", "categorias_sda.csv", "delegaciones.txt"):
            self.assertTrue((root / "tools" / "utilidades" / "sda" / resource).is_file())
            self.assertIn(f'"utilidades\\sda\\{resource}"', build)

    def test_template_has_no_creator_or_local_printer_metadata(self) -> None:
        """La plantilla distribuida no conserva información personal del autor."""
        with ZipFile(TEMPLATE) as archive:
            meta = ET.fromstring(archive.read("meta.xml"))
            settings = ET.fromstring(archive.read("settings.xml"))
            names = {node.tag.rsplit("}", 1)[-1] for node in meta.iter()}
            self.assertTrue({"creator", "initial-creator", "printed-by"}.isdisjoint(names))
            settings_names = {
                value for node in settings.iter() for key, value in node.attrib.items()
                if key.rsplit("}", 1)[-1] == "name"
            }
            self.assertTrue({"PrinterName", "PrinterSetup", "CurrentDatabaseDataSource"}.isdisjoint(settings_names))
            self.assertNotIn("Thumbnails/thumbnail.png", archive.namelist())


class SdaQtTests(unittest.TestCase):
    """Comprueba el flujo de la utilidad desde la ventana principal."""

    @classmethod
    def setUpClass(cls) -> None:
        """Crea una aplicación Qt sin pantalla."""
        cls.application = QApplication.instance() or QApplication([])

    def test_menu_generation_filter_and_history_restore(self) -> None:
        """Genera, busca y recupera un expediente sin necesitar presupuesto."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                menu = next(action.menu() for action in window.menuBar().actions()
                            if action.text() == "Utilidades")
                action = next(action for action in menu.actions() if action.text() == "Documentación SDA")
                action.trigger()
                tool = window.findChild(SdaWindow)
                self.assertIsNotNone(tool)
                self.assertIsNone(window.project_path)
                tool.fields["Tipo_de_Contrato"].setCurrentText("Servicios")
                self.assertGreater(tool.fields["Categoria_SDA"].count(), 0)
                tool.fields["Asunto"].setText("Ensayo sintético")
                tool.table.item(0, tool.table.columnCount() - 2).setText("2,5")
                self.assertIn("58,26", tool.total_label.text())
                tool.search.setText("un texto que no coincide")
                self.assertTrue(tool.table.isRowHidden(0))
                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=directory),
                    patch.object(QMessageBox, "information") as notification,
                ):
                    tool._generate()
                notification.assert_called_once()
                self.assertEqual(len(tool._history), 1)
                tool.history_table.selectRow(0)
                tool.fields["Asunto"].setText("Otro asunto")
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    tool._load_history()
                self.assertEqual(tool.fields["Asunto"].text(), "Ensayo sintético")
                self.assertEqual(tool.table.item(0, tool.table.columnCount() - 2).text(), "2,5")
                self.assertIn("58,26", tool.total_label.text())
                self.assertFalse(window.budget_items)
            finally:
                for child in window._project_windows:
                    if hasattr(child, "_dirty"):
                        child._dirty = False
                window.close()
                self.application.processEvents()

    def test_restore_warns_if_tariff_has_changed(self) -> None:
        """No restaura datos silenciosamente con precios diferentes."""
        from tools.utilidades.sda.qt_window import SdaWindow

        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                window._open_tool("sda")
                tool = window.findChild(SdaWindow)
                tool.fields["Asunto"].setText("Expediente anterior")
                tool.table.item(0, tool.table.columnCount() - 2).setText("1")
                with patch.object(QFileDialog, "getExistingDirectory", return_value=directory), \
                        patch.object(QMessageBox, "information"):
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
