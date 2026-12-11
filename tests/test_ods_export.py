"""Pruebas del formato económico y las fórmulas ODS."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from odf.opendocument import load
from odf.table import Table, TableCell, TableRow
from odf.teletype import extractText

from budget_core import Concept, MeasurementLine, ProjectItem
from ods_export import economic_detail_sheet, write_ods


class EconomicOdsTests(unittest.TestCase):
    """Comprueba datos editables y recálculo de las hojas económicas."""

    def make_sheet(self):
        """Crea una partida con mediciones y precio distintos del desglose."""
        item = ProjectItem("P1", "01#", "m", "Partida", 6, 10)
        item.measurement_lines = [
            MeasurementLine(comment="Tramo", units=2, length=3),
            MeasurementLine(comment="Cero", units=2, length=0),
            MeasurementLine(comment="Vacío"),
        ]
        resource = Concept("R1", "ud", "Recurso", 4, "3")
        return economic_detail_sheet(
            [("01#", "Capítulo", [item])],
            lambda _item: [(resource, 2, 4)],
            lambda _item, _code: "3",
        )

    def test_cells_preserve_values_formulas_and_reference_colors(self):
        """Conserva ceros, factores, ajustes y fórmulas con colores del ejemplo."""
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "informe.ods"
            write_ods(target, [self.make_sheet()])
            with ZipFile(target) as archive:
                styles = archive.read("content.xml").decode("utf-8")
                self.assertIn("#99CCFF", styles)
                self.assertIn("#FFFFCC", styles)
            table = load(str(target)).spreadsheet.getElementsByType(Table)[0]
            rows = [row.getElementsByType(TableCell) for row in table.getElementsByType(TableRow)]
            by_comment = {extractText(row[4]): row for row in rows}
            self.assertEqual(by_comment["Tramo"][10].getAttribute("value"), "6.0")
            self.assertEqual(by_comment["Cero"][10].getAttribute("value"), "0.0")
            self.assertEqual(by_comment["Vacío"][10].getAttribute("value"), "0.0")
            self.assertIn("ISBLANK", by_comment["Cero"][10].getAttribute("formula"))
            component = next(row for row in rows if extractText(row[0]) == "R1")
            self.assertIn("ROUND", component[13].getAttribute("formula"))
            self.assertEqual(component[13].getAttribute("value"), "8.0")
            adjustment = next(row for row in rows if extractText(row[3]) == "Ajuste de precio unitario")
            self.assertEqual(adjustment[13].getAttribute("value"), "2.0")
            item = next(row for row in rows if extractText(row[1]) == "Partida")
            self.assertEqual(item[13].getAttribute("value"), "60.0")
            self.assertTrue(item[13].getAttribute("formula").startswith("of:="))

    def test_saved_measurement_and_items_without_detail_are_preserved(self):
        """Mantiene la cantidad guardada incluso si no coincide con el detalle."""
        first = ProjectItem("P1", "01#", "m", "Con detalle", 7, 2)
        first.measurement_lines = [MeasurementLine(units=2, length=3)]
        second = ProjectItem("P2", "01#", "ud", "Sin detalle", 4, 5)
        sheet = economic_detail_sheet([("01#", "Capítulo", [first, second])])
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "informe.ods"
            write_ods(target, [sheet])
            table = load(str(target)).spreadsheet.getElementsByType(Table)[0]
            rows = [row.getElementsByType(TableCell) for row in table.getElementsByType(TableRow)]
            adjustment = next(row for row in rows if extractText(row[4]) == "Ajuste de medición")
            self.assertEqual(adjustment[10].getAttribute("value"), "1.0")
            totals = {extractText(row[10]): row for row in rows if extractText(row[10]) in ("P1", "P2")}
            self.assertEqual(totals["P1"][11].getAttribute("value"), "7.0")
            self.assertTrue(totals["P1"][11].getAttribute("formula"))
            self.assertEqual(totals["P2"][11].getAttribute("value"), "4")
            self.assertIsNone(totals["P2"][11].getAttribute("formula"))

    def test_libreoffice_recalculates_edited_factors_and_prices(self):
        """Recalcula importes de partida y capítulo al editar la hoja."""
        office = shutil.which("soffice")
        if not office:
            candidate = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")
            office = str(candidate) if candidate.is_file() else None
        if not office:
            self.skipTest("LibreOffice no está instalado")
        office_python = Path(office).with_name("python.exe")
        if not office_python.is_file():
            self.skipTest("No está disponible el Python de LibreOffice")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "informe.ods"
            write_ods(target, [self.make_sheet()])
            result = subprocess.run(
                [str(office_python), str(Path(__file__).with_name("_libreoffice_ods_check.py")),
                 str(target)],
                capture_output=True, text=True, timeout=90, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
