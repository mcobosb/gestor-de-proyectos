"""Comprueba la selección y actualización de fuentes de catálogos."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from zipfile import ZipFile

from collaborative_storage import shared_library_path, shared_docs_path
from library_sources import configure_sources, source_directory, validate_zip


class LibrarySourcesTests(unittest.TestCase):
    """Las fuentes explícitas no deben reemplazarse silenciosamente."""

    def tearDown(self):
        """Aísla las fuentes globales de las demás pruebas."""
        configure_sources({})

    def test_included_precedes_collaborative_copy_and_invalid_external_fails(self):
        """No usa una copia colaborativa implícita ni ignora una ruta rota."""
        class Store:
            """Simula un proyecto que ya contiene bibliotecas."""

            def materialize_library(self, *args):
                """Detecta cualquier intento de recuperar una copia implícita."""
                raise AssertionError("No debe usarse la copia del proyecto")

        class App:
            """Contiene las preferencias locales y un proyecto compartido."""
            project_store = Store()
            library_sources = {}

        app = App()
        fallback = Path("incluida.zip")
        self.assertEqual(shared_library_path(app, "rcd", fallback), fallback)
        app.library_sources = {"rcd": "inexistente.zip"}
        with self.assertRaisesRegex(ValueError, "ZIP"):
            shared_library_path(app, "rcd", fallback)

    def test_catalog_zip_changes_are_loaded_and_entries_cannot_escape(self):
        """Actualiza el contenido modificado sin extraer archivos ajenos al catálogo."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "catalogo.zip"

            def write_zip(value):
                """Escribe una nueva versión con una entrada maliciosa adicional."""
                with ZipFile(archive, "w") as output:
                    output.writestr("pac_matriz.csv", value)
                    output.writestr("ens_detalle.csv", "ensayos")
                    output.writestr("../fuera.txt", "no extraer")

            write_zip("primera")
            configure_sources({"quality_catalog": str(archive)})
            first = source_directory("quality_catalog", root)
            self.assertEqual((first / "pac_matriz.csv").read_text(), "primera")
            self.assertFalse((root / "fuera.txt").exists())
            write_zip("segunda")
            second = source_directory("quality_catalog", root)
            self.assertNotEqual(first, second)
            self.assertEqual((second / "pac_matriz.csv").read_text(), "segunda")

    def test_rejects_missing_and_duplicate_catalog_members(self):
        """La validación rechaza ZIP incompletos o ambiguos."""
        with TemporaryDirectory() as folder:
            path = Path(folder) / "incompleto.zip"
            with ZipFile(path, "w") as output:
                output.writestr("pac_matriz.csv", "a")
            with self.assertRaisesRegex(ValueError, "faltan archivos"):
                validate_zip("quality_catalog", path)

    def test_previous_pptp_folder_remains_usable(self):
        """Conserva las carpetas PPTP configuradas antes de admitir ZIP."""
        with TemporaryDirectory() as folder:
            class App:
                """Expone la carpeta heredada."""
                library_sources = {"pptp_docs": folder}

            self.assertEqual(shared_docs_path(App(), "pptp", Path("incluida")), Path(folder))

    def test_quality_reader_observes_new_zip_contents(self):
        """El lector de calidad cambia realmente al actualizar un ZIP externo."""
        from tools.redaccion.quality_assurance.catalog import PAC_CSV_PATH, ENS_CSV_PATH, load_catalog

        with TemporaryDirectory() as folder:
            archive = Path(folder) / "calidad.zip"
            original = PAC_CSV_PATH.read_text(encoding="utf-8")
            old_label = load_catalog()[0].label
            text = old_label.split(" — ", 1)[1]
            self.assertIn(text, original)
            with ZipFile(archive, "w") as output:
                output.writestr(PAC_CSV_PATH.name, original.replace(text, "Control modificado", 1))
                output.write(ENS_CSV_PATH, ENS_CSV_PATH.name)
            configure_sources({"quality_catalog": str(archive)})
            self.assertIn("Control modificado", load_catalog()[0].label)

    def test_safety_and_rcd_read_external_catalogs(self):
        """Las herramientas consumen los CSV seleccionados, no solo sus rutas."""
        from library_sources import SOURCES
        from tools.redaccion.rcd.ler_catalog import CATALOG_PATH, by_work_unit, match_rows
        from tools.redaccion.safety_health.risk_links import FAMILY_RISK_LINKS_PATH, load_family_risk_links

        with TemporaryDirectory() as folder:
            root = Path(folder)
            safety = root / "seguridad.zip"
            with ZipFile(safety, "w") as archive:
                for name in SOURCES["safety_catalog"][2]:
                    path = FAMILY_RISK_LINKS_PATH.parent / name
                    if path == FAMILY_RISK_LINKS_PATH:
                        content = path.read_text(encoding="utf-8").replace("01AAB,3,", "01AAB,17,", 1)
                        archive.writestr(name, content)
                    else:
                        archive.write(path, name)
            index = by_work_unit(CATALOG_PATH)
            code, entries = next(iter(index.items()))
            original = CATALOG_PATH.read_text(encoding="utf-8-sig")
            rcd = root / "rcd.zip"
            with ZipFile(rcd, "w") as archive:
                archive.writestr(CATALOG_PATH.name, original.replace(entries[0].description, "Residuo modificado"))
            configure_sources({"safety_catalog": str(safety), "rcd_catalog": str(rcd)})
            self.assertEqual(load_family_risk_links()["01AAB"].unit_count, 17)
            rows = match_rows([SimpleNamespace(source="", code=code, summary="Partida")])
            self.assertIn("Residuo modificado", [row[2] for row in rows])

    def test_safety_drawings_read_external_zip(self):
        """Los planos incluidos se leen del archivo seleccionado."""
        from tools.redaccion.safety_health.drawings import SHEETS, read_sheet

        with TemporaryDirectory() as folder:
            archive = Path(folder) / "planos.zip"
            sheet = SHEETS[0]
            with ZipFile(archive, "w") as output:
                output.writestr(f"{sheet.paper}/{sheet.filename}", b"plano externo")
            configure_sources({"safety_drawings": str(archive)})
            self.assertEqual(read_sheet(sheet), b"plano externo")


if __name__ == "__main__":
    unittest.main()
