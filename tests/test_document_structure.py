"""Pruebas de la entrega documental, la carátula ODT y el índice."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urljoin
from xml.etree import ElementTree as ET
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QLockFile, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from budget_core import ProjectItem
from budget_qt_window import BudgetMainWindow
from budget_qt_settings import SettingsDialog
from budget_reports import REPORT_NAMES, ReportSettings
from odt_reports import _new_report, _tag, write_report_odt
from tools.redaccion.document_structure.catalog import (
    DOCUMENTATION_PROCEDURE_FIELDS, TEMPLATES, template_paths,
)
from tools.redaccion.document_structure.generation import (
    DOCUMENT_FOLDERS, MEMORY_DOCUMENT_TITLE,
    TECHNICAL_DOCUMENTS_FOLDER, default_master_name,
    generate_project_package, generated_at, generated_selection, receipt_path,
    suggested_document_directory, suggested_tool_annex_path,
    _validate_saved_selection, _write_catalog_document, _write_memory_document,
)
from tools.redaccion.document_structure.office import _master_link, write_project_master
from tools.redaccion.document_structure.qt_window import FILE_ROLE, DocumentStructureWindow
from qt_localization import get_document_save_path
from project_standards import document_control_text


def _write_test_pdf(path: Path) -> None:
    """Escribe un plano PDF válido para las pruebas de asociación."""
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(path))
    canvas.drawString(40, 700, "Plano de prueba")
    canvas.showPage()
    canvas.save()


class DocumentStructureTests(unittest.TestCase):
    """Comprueba la generación de documentos técnicos y del maestro ODM."""

    def test_master_has_plan_and_budget_indices_after_document_covers(self) -> None:
        """Cada portada precede a su índice con vínculos y páginas actualizables."""
        from pypdf import PdfReader

        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [],
                [{"title": "Situación"}, {"title": "Planta general"}],
                budget_reports=["Mediciones", "Descompuestos"], include_budget_summary=True,
            )
            with ZipFile(master) as archive:
                content = ET.fromstring(archive.read("content.xml"))
            body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            children = list(body)
            for number, expected in (
                (2, ["PLANO Nº 01. SITUACIÓN", "PLANO Nº 02. PLANTA GENERAL"]),
                (4, ["MEDICIONES", "DESCOMPUESTOS", "PRESUPUESTO RESUMEN"]),
            ):
                heading = next(
                    element for element in children
                    if element.get(_tag("text:style-name")) == f"ProjectDocumentIndexTitle{number}"
                )
                start = children.index(heading)
                self.assertEqual(
                    [("".join(element.find(_tag("text:a")).itertext()))
                     for element in children[start + 1:start + 1 + len(expected)]],
                    expected,
                )
                for element in children[start + 1:start + 1 + len(expected)]:
                    self.assertIsNotNone(element.find(".//" + _tag("text:bookmark-ref")))
            soffice = shutil.which("soffice") or str(
                Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                / "LibreOffice" / "program" / "soffice.exe"
            )
            uno_python = Path(soffice).with_name("python.exe" if os.name == "nt" else "python")
            if not Path(soffice).is_file() or not uno_python.is_file():
                self.skipTest("LibreOffice y su Python UNO son necesarios para comprobar los índices")
            replacement = root / "reemplazo.odt"
            document = _new_report("Mediciones", "Proyecto", ReportSettings())
            for index in range(120):
                document.paragraph(f"Partida actualizada {index}", "ReportBody")
            document.write(replacement)
            first_budget = master.parent / DOCUMENT_FOLDERS[3] / "Mediciones.odt"
            subprocess.run(
                [str(uno_python), str(Path(__file__).with_name("_libreoffice_document_indices_check.py")),
                 str(master), str(replacement), str(first_budget)],
                check=True, capture_output=True, timeout=120,
            )
            for phase in (1, 2):
                pages = [
                    " ".join((page.extract_text() or "").split())
                    for page in PdfReader(master.parent / f"indices-check-{phase}.pdf").pages
                ]
                plan_index = next(page for page in pages if "ÍNDICE DE PLANOS" in page)
                budget_index = next(
                    page for page in pages if "ÍNDICE DEL DOCUMENTO Nº 4. PRESUPUESTO" in page
                )
                for label in ("PLANO Nº 01. SITUACIÓN", "PLANO Nº 02. PLANTA GENERAL"):
                    self.assertIn(label, plan_index)
                for label in ("MEDICIONES", "DESCOMPUESTOS", "PRESUPUESTO RESUMEN"):
                    self.assertIn(label, budget_index)
                self.assertNotIn("PLANO Nº", budget_index)

    def test_long_plan_index_precedes_all_plan_pages(self) -> None:
        """Un índice de planos de varias páginas no se solapa con los planos."""
        from pypdf import PdfReader

        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        if not Path(soffice).is_file():
            self.skipTest("LibreOffice es necesario para comprobar la paginación")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [],
                [{"title": f"Plano de prueba {number:02}"} for number in range(1, 61)],
            )
            subprocess.run(
                [soffice, f"-env:UserInstallation={(root / 'lo-profile').as_uri()}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(root), str(master)],
                check=True, capture_output=True, timeout=120,
            )
            pages = [
                " ".join((page.extract_text() or "").split())
                for page in PdfReader(root / "Maestro.pdf").pages
            ]
            index_page = next(i for i, text in enumerate(pages) if "ÍNDICE DE PLANOS" in text)
            last_entry_page = next(
                i for i in range(index_page, len(pages))
                if "PLANO Nº 60. PLANO DE PRUEBA 60" in pages[i]
            )
            first_plan_page = next(
                i for i in range(index_page + 1, len(pages))
                if "PLANO Nº 01. PLANO DE PRUEBA 01" in pages[i]
            )
            self.assertGreater(last_entry_page, index_page)
            self.assertGreater(first_plan_page, last_entry_page)

    def test_updated_budget_reports_keep_master_headers_and_footers(self) -> None:
        """Los informes vinculados conservan la página maestra al actualizar sus capítulos."""
        from pypdf import PdfReader
        from report_layout import ReportLayout

        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        uno_python = Path(soffice).with_name("python.exe" if os.name == "nt" else "python")
        if not Path(soffice).is_file() or not uno_python.is_file():
            self.skipTest("LibreOffice y su Python UNO son necesarios para actualizar vínculos")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "master-template.odt"
            original_template = root / "original-template.odt"
            report_template = root / "report-template.odt"
            template_source = _new_report("CABECERA MAESTRA", "Proyecto", ReportSettings())
            template_source.footer = "PIE BASE"
            template_source.write(original_template)
            with ZipFile(original_template) as original, ZipFile(template, "w") as rewritten:
                for entry in original.infolist():
                    data = original.read(entry.filename)
                    if entry.filename == "styles.xml":
                        styles = ET.fromstring(data)
                        named = styles.find(_tag("office:styles"))
                        for style in list(named):
                            if style.get(_tag("style:name")) in {"TableHeader", "TableHeaderRight"}:
                                named.remove(style)
                        for page in styles.iter(_tag("style:master-page")):
                            for role in ("header", "footer"):
                                part = page.find(_tag(f"style:{role}"))
                                if part is not None:
                                    for variant in (f"style:{role}-left", f"style:{role}-first"):
                                        copy = deepcopy(part)
                                        copy.tag = _tag(variant)
                                        page.insert(list(page).index(part) + 1, copy)
                        data = ET.tostring(styles, encoding="utf-8")
                    rewritten.writestr(entry, data)
            report_source = _new_report("CABECERA INFORME", "Proyecto", ReportSettings())
            report_source.footer = "{{CAPITULO}} -"
            report_source.write(report_template)
            settings = ReportSettings(template_path=str(report_template))
            app = SimpleNamespace(
                report_settings=settings, budget_dataset=None, reference_bases=[],
                chapter_order=["01#", "02#"],
                _project_title=lambda: "Proyecto",
                _chapter_title=lambda code: f"CAPITULOMARCA{code[:2]}",
                _report_components=lambda item: [],
                _component_dataset=lambda item: None,
                _budget_concept_type=lambda item, code=None: "3",
            )
            folder = root / DOCUMENT_FOLDERS[3]
            folder.mkdir()
            reports = [REPORT_NAMES[index] for index in (0, 2, 5, 6, 1, 3, 4)]
            links = [Path(folder.name) / f"informe-{index}.odt" for index in range(len(reports))]
            entries = [
                {"text": report.upper(), "style": "P20", "href": _master_link(path)}
                for report, path in zip(reports, links)
            ]
            for path in links:
                placeholder = _new_report("Contenido anterior", "Proyecto", settings)
                placeholder.paragraph("CONTENIDO ANTERIOR")
                placeholder.write(root / path)
            master = root / "maestro.odm"
            write_project_master(
                template, master, fields={}, index_entries=entries, traceability=[],
                links=links, folder=root,
            )
            with ZipFile(master) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                named = {
                    style.get(_tag("style:name")): style
                    for style in styles.findall(f"{_tag('office:styles')}/{_tag('style:style')}")
                }
                for name in ("TableHeader", "TableHeaderRight"):
                    properties = named[name].find(_tag("style:text-properties"))
                    self.assertEqual(properties.get(_tag("fo:font-family")), "Arial Narrow")
                for number in (1, 2):
                    page = next(page for page in styles.iter(_tag("style:master-page"))
                                if page.get(_tag("style:name")) == f"ProjectBudgetPricePage{number}")
                    for name in ("style:header", "style:header-first", "style:header-left"):
                        header = page.find(_tag(name))
                        self.assertIn("RESUMEN", " ".join(header.itertext()))
                        self.assertIn("PRECIO", " ".join(header.itertext()))
            for index, (report, path) in enumerate(zip(reports, links)):
                app.budget_items = [
                    ProjectItem(
                        f"U{index}{chapter}{number:02}", f"0{chapter}#", "ud",
                        f"PARTIDA{index}{chapter}{number:02}", 1, 10,
                    )
                    for chapter in (1, 2)
                    for number in range(25 if index == 0 else 1)
                ]
                write_report_odt(app, report, root / path)
            subprocess.run(
                [soffice, f"-env:UserInstallation={(root / 'standalone-profile').as_uri()}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(root),
                 str(root / links[0]), str(root / links[4])],
                check=True, capture_output=True, timeout=90,
            )
            standalone_pages = [
                " ".join((page.extract_text() or "").split())
                for page in PdfReader(root / "informe-0.pdf").pages
                if "PARTIDA0" in (page.extract_text() or "")
            ]
            self.assertGreaterEqual(len(standalone_pages), 3)
            for page in standalone_pages:
                self.assertIn("CABECERA INFORME", page)
                self.assertRegex(page, r"MEDICIONES - \d+")
            standalone_prices = [
                " ".join((page.extract_text() or "").split())
                for page in PdfReader(root / "informe-4.pdf").pages
                if "PARTIDA4" in (page.extract_text() or "")
            ]
            self.assertGreaterEqual(len(standalone_prices), 4)
            for section in (1, 2):
                self.assertTrue(any(
                    f"CUADRO DE PRECIOS {section} Proyecto" in page
                    and re.search(rf"CUADRO DE PRECIOS {section} - \d+", page)
                    for page in standalone_prices
                ))
            subprocess.run(
                [str(uno_python), str(Path(__file__).with_name("_libreoffice_budget_master_check.py")),
                 str(master), *(str(root / path) for path in links)],
                check=True, capture_output=True, timeout=120,
            )
            for phase in (1, 2):
                pdf_pages = PdfReader(root / f"budget-master-{phase}.pdf").pages
                pages = [
                    " ".join((page.extract_text() or "").split())
                    for page in pdf_pages
                ]
                for index in (0, 1, 2):
                    matching = [page for page in pages if f"PARTIDA{index}" in page]
                    self.assertGreaterEqual(len(matching), 3 if index == 0 else 2)
                    for page in matching:
                        self.assertIn("CABECERA MAESTRA", page)
                        self.assertIn(
                            f"DOCUMENTO Nº 4 - PRESUPUESTO - {reports[index].upper()}", page,
                        )
                summary = next(page for page in pages if "CAPITULOMARCA01" in page
                               and "PRESUPUESTO RESUMEN" in page)
                self.assertIn("CABECERA MAESTRA", summary)
                self.assertIn("DOCUMENTO Nº 4 - PRESUPUESTO - PRESUPUESTO RESUMEN", summary)
                for index, note in (
                    (5, "PARTIDA5"),
                    (6, "No hay precios auxiliares en las descomposiciones del proyecto."),
                ):
                    matching = [page for page in pages if note in page]
                    self.assertTrue(matching, (note, pages))
                    page = matching[0]
                    self.assertIn("CABECERA MAESTRA", page)
                    self.assertIn(
                        f"DOCUMENTO Nº 4 - PRESUPUESTO - {reports[index].upper()}", page,
                    )
                prices = [page for page in pages if "PARTIDA4" in page]
                self.assertGreaterEqual(len(prices), 4)
                self.assertEqual(pages.index(prices[0]), pages.index(summary) + 1)
                self.assertEqual(
                    [pages.index(page) for page in prices],
                    list(range(pages.index(prices[0]), pages.index(prices[0]) + len(prices))),
                )
                for page in prices:
                    self.assertIn("CABECERA MAESTRA", page)
                    self.assertNotIn("CABECERA INFORME", page)
                    self.assertNotRegex(page, r"CUADRO DE PRECIOS [12] - \d+")
                    self.assertIn("RESUMEN", page)
                    self.assertIn("PRECIO", page)
                    self.assertIn(
                        f"DOCUMENTO Nº 4 - PRESUPUESTO - {reports[4].upper()} · {pages.index(page) + 1}",
                        page,
                    )
                    before_footer = page.split("DOCUMENTO Nº 4 - PRESUPUESTO -")[0]
                    self.assertNotRegex(before_footer, r"CUADRO DE PRECIOS [12]")
                if ReportLayout().bold_font == "ReportNarrowBold":
                    for pdf_page, page in zip(pdf_pages, pages):
                        if "PARTIDA4" not in page and "PARTIDA2" not in page and page != summary:
                            continue
                        fonts = {}
                        def collect(text, _cm, _tm, font, _size):
                            """Recoge las fuentes visibles de los rótulos económicos."""
                            if text.strip() in {"RESUMEN", "CANTIDAD", "PRECIO", "CAPÍTULO", "IMPORTE"} and font:
                                fonts[text.strip()] = str(font.get("/BaseFont", ""))
                        pdf_page.extract_text(visitor_text=collect)
                        labels = (
                            {"RESUMEN", "PRECIO"} if "PARTIDA4" in page else
                            {"CAPÍTULO", "IMPORTE"} if page == summary else {"CANTIDAD", "PRECIO"}
                        )
                        for label in labels:
                            self.assertIn("ArialNarrow", fonts.get(label, ""), (label, fonts))

    def test_master_preserves_configured_budget_table_header_font(self) -> None:
        """Respeta la tipografía de tabla elegida en el proyecto al vincular presupuesto."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = Path(DOCUMENT_FOLDERS[3]) / "presupuesto.odt"
            (root / path.parent).mkdir()
            settings = ReportSettings(text_styles={"table_header": {"font": "Courier New"}})
            _new_report("Presupuesto", "Proyecto", settings).write(root / path)
            master = root / "maestro.odm"
            write_project_master(
                None, master, fields={}, index_entries=[], traceability=[],
                links=[path], folder=root, text_styles=settings.text_styles,
            )
            with ZipFile(master) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
            for name in ("TableHeader", "TableHeaderRight"):
                style = next(style for style in styles.iter(_tag("style:style"))
                             if style.get(_tag("style:name")) == name)
                self.assertEqual(
                    style.find(_tag("style:text-properties")).get(_tag("fo:font-family")),
                    "Courier New",
                )

    def test_associated_pdf_and_initial_preview_are_linked_in_master(self) -> None:
        """El maestro muestra y enlaza el PDF asociado desde la primera apertura."""
        from PIL import Image
        from io import BytesIO
        from reportlab.pdfgen.canvas import Canvas

        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            source = root / "plano original.pdf"
            canvas = Canvas(str(source), pagesize=(800, 400))
            canvas.setFillColorRGB(1, 0, 0)
            canvas.rect(0, 0, 800, 400, fill=1)
            canvas.showPage()
            canvas.save()
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [],
                [{"title": "Situación", "file": str(source)}],
            )
            plan = master.parent / DOCUMENT_FOLDERS[1] / "PLANO 01 - SITUACIÓN.pdf"
            self.assertEqual(plan.read_bytes(), source.read_bytes())
            with ZipFile(master) as archive:
                content = ET.fromstring(archive.read("content.xml"))
                frame = next(
                    node for node in content.iter(_tag("draw:frame"))
                    if node.get(_tag("draw:name")) == "ProjectPlan1"
                )
                self.assertEqual(frame.get(_tag("svg:width")), "15.0000cm")
                self.assertEqual(frame.get(_tag("svg:height")), "7.5000cm")
                images = frame.findall(_tag("draw:image"))
                self.assertEqual(
                    unquote(urljoin(master.as_uri() + "/", images[0].get(_tag("xlink:href")))),
                    unquote(plan.as_uri()),
                )
                preview = Image.open(BytesIO(archive.read(images[1].get(_tag("xlink:href")))))
                self.assertEqual(preview.convert("RGB").getpixel((100, 100)), (255, 0, 0))

    def test_invalid_associated_plan_pdf_is_rejected(self) -> None:
        """Un PDF ilegible no se publica como plano enlazado."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            source = root / "dañado.pdf"
            source.write_bytes(b"no es un PDF")
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [], [{"title": "Situación"}],
            )
            previous_master = master.read_bytes()
            plan = master.parent / DOCUMENT_FOLDERS[1] / "PLANO 01 - SITUACIÓN.pdf"
            previous_plan = plan.read_bytes()
            with self.assertRaisesRegex(ValueError, "No se pudo leer el PDF del plano"):
                generate_project_package(
                    project, app, "Maestro.odm", [],
                    [{"title": "Situación", "file": str(source)}],
                )
            self.assertEqual(master.read_bytes(), previous_master)
            self.assertEqual(plan.read_bytes(), previous_plan)

    def test_master_footers_identify_document_and_section(self) -> None:
        """Los pies identifican memoria, anejos, planos, pliego y presupuestos."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            long_title = "Trazado y reposición de todas las instalaciones de servicios afectados"
            master, _ = generate_project_package(
                project, app, "Maestro.odm",
                [{"kind": "template", "number": "1", "title": "Cálculos", "outline": ["Datos"]}],
                [{"title": "Situación"}, {"title": long_title}],
                memory_documents=[{"title": "Objeto", "outline": ["Alcance"]}],
                include_pptp=True, budget_reports=["Mediciones"],
            )
            with ZipFile(master) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                content = ET.fromstring(archive.read("content.xml"))
            pages = {
                page.get(_tag("style:name")): page
                for page in styles.iter(_tag("style:master-page"))
            }
            labels = {
                "ProjectDocumentPage1": "DOCUMENTO Nº 1 - MEMORIA - MEMORIA",
                "ProjectDocumentPage2": "DOCUMENTO Nº 1 - ANEJO Nº 1 - CÁLCULOS",
                "ProjectPlanPage1": "DOCUMENTO Nº 2 - PLANO Nº 01 - SITUACIÓN",
                "ProjectPlanPage2": f"DOCUMENTO Nº 2 - PLANO Nº 02 - {long_title.upper()}",
                "ProjectDocumentPage3": (
                    "DOCUMENTO Nº 3 - PPTP - PLIEGO DE PRESCRIPCIONES TÉCNICAS PARTICULARES"
                ),
                "ProjectDocumentPage4": "DOCUMENTO Nº 4 - PRESUPUESTO - MEDICIONES",
                "ProjectMajorCoverPage1": "DOCUMENTO Nº 1 - MEMORIA",
                "ProjectMajorCoverPage2": "DOCUMENTO Nº 2 - PLANOS",
                "ProjectMajorCoverPage3": "DOCUMENTO Nº 3 - PPTP",
                "ProjectMajorCoverPage4": "DOCUMENTO Nº 4 - PRESUPUESTO",
            }
            for name, label in labels.items():
                with self.subTest(page=name):
                    footer = pages[name].find(_tag("style:footer"))
                    self.assertIsNotNone(footer)
                    self.assertEqual("".join(footer.itertext()), f"{label} · 1")
                    page_number = footer.find(".//" + _tag("text:page-number"))
                    self.assertIsNotNone(page_number)
                    parents = {child: parent for parent in footer.iter() for child in parent}
                    number_span = parents[page_number]
                    self.assertEqual(number_span.tag, _tag("text:span"))
                    number_style = next(
                        node for node in styles.iter(_tag("style:style"))
                        if node.get(_tag("style:name")) == number_span.get(_tag("text:style-name"))
                    )
                    self.assertEqual(
                        number_style.find(_tag("style:text-properties")).get(_tag("fo:font-weight")),
                        "bold",
                    )
            long_footer = pages["ProjectPlanPage2"].find(_tag("style:footer"))
            span = long_footer.find(".//" + _tag("text:span"))
            text_style = next(
                node for node in styles.iter(_tag("style:style"))
                if node.get(_tag("style:name")) == span.get(_tag("text:style-name"))
            )
            size = text_style.find(_tag("style:text-properties")).get(_tag("fo:font-size"))
            self.assertLess(float(size.removesuffix("pt")), 8)
            plan_style = next(
                node for node in content.iter(_tag("style:style"))
                if node.get(_tag("style:name")) == "ProjectPlanParagraph1"
            )
            self.assertEqual(plan_style.get(_tag("style:master-page-name")), "ProjectPlanPage1")
            soffice = shutil.which("soffice") or str(
                Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                / "LibreOffice" / "program" / "soffice.exe"
            )
            if Path(soffice).is_file():
                from pypdf import PdfReader

                subprocess.run(
                    [soffice, f"-env:UserInstallation={(root / 'footer-profile').as_uri()}",
                     "--headless", "--convert-to", "pdf", "--outdir", str(root), str(master)],
                    check=True, capture_output=True, timeout=90,
                )
                pdf_pages = PdfReader(root / "Maestro.pdf").pages
                rendered_pages = [page.extract_text() for page in pdf_pages]
                text = " ".join(rendered_pages)
                text = " ".join(text.split())
                for label in labels.values():
                    self.assertRegex(text, re.escape(label) + r" · \d+")
                plan_page = next(
                    page for page in rendered_pages if "PLANO Nº 01. SITUACIÓN" in page.splitlines()
                )
                self.assertIn(labels["ProjectPlanPage1"], " ".join(plan_page.split()))
                page_index = rendered_pages.index(plan_page)
                runs = []
                pdf_pages[page_index].extract_text(
                    visitor_text=lambda text, cm, tm, font, size: runs.append((text, font)),
                )
                self.assertTrue(any(
                    text.strip().isdecimal() and font and "Bold" in str(font.get("/BaseFont", ""))
                    for text, font in runs
                ), runs)
                self.assertTrue(any(
                    labels["ProjectPlanPage1"] in text
                    and font and "Bold" not in str(font.get("/BaseFont", ""))
                    for text, font in runs
                ), runs)

    def test_master_logo_fits_existing_and_marker_frames_without_cropping(self) -> None:
        """Conserva el logo completo en los marcos de imagen y de marcador del maestro."""
        from PIL import Image
        from report_layout import _template_length_to_points
        from tools.redaccion.document_structure.office import write_project_master

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "base.odt"
            template = root / "plantilla.odt"
            logo = root / "logo.jpg"
            Image.new("RGB", (600, 300), "red").save(logo)
            _new_report("Plantilla", "Proyecto", ReportSettings()).write(source)
            with ZipFile(source) as original, ZipFile(template, "w") as target:
                for entry in original.infolist():
                    data = original.read(entry.filename)
                    if entry.filename == "styles.xml":
                        styles = ET.fromstring(data)
                        automatic = styles.find(_tag("office:automatic-styles"))
                        for name, family, properties, values in (
                            ("LogoColumn", "table-column", "table-column-properties",
                             {_tag("style:column-width"): "6cm"}),
                            ("LogoRow", "table-row", "table-row-properties",
                             {_tag("style:row-height"): "2cm"}),
                            ("LogoCell", "table-cell", "table-cell-properties",
                             {_tag("fo:padding"): "0.1cm", _tag("fo:border"): "0.05cm solid #000000"}),
                        ):
                            style = ET.SubElement(automatic, _tag("style:style"), {
                                _tag("style:name"): name, _tag("style:family"): family,
                            })
                            ET.SubElement(style, _tag(f"style:{properties}"), values)
                        header = styles.find(f".//{_tag('style:header')}")
                        for child in list(header):
                            header.remove(child)
                        paragraph = ET.SubElement(header, _tag("text:p"))
                        frame = ET.SubElement(paragraph, _tag("draw:frame"), {
                            _tag("svg:width"): "6cm", _tag("svg:height"): "2cm",
                        })
                        ET.SubElement(frame, _tag("draw:image"), {_tag("xlink:href"): "old.jpg"})
                        paragraph = ET.SubElement(header, _tag("text:p"))
                        frame = ET.SubElement(paragraph, _tag("draw:frame"), {
                            _tag("svg:width"): "6cm", _tag("svg:height"): "2cm",
                        })
                        box = ET.SubElement(frame, _tag("draw:text-box"))
                        ET.SubElement(box, _tag("text:p")).text = "{{logo}}"
                        table = ET.SubElement(header, _tag("table:table"))
                        ET.SubElement(table, _tag("table:table-column"), {
                            _tag("table:style-name"): "LogoColumn",
                        })
                        row = ET.SubElement(table, _tag("table:table-row"), {
                            _tag("table:style-name"): "LogoRow",
                        })
                        cell = ET.SubElement(row, _tag("table:table-cell"), {
                            _tag("table:style-name"): "LogoCell",
                        })
                        ET.SubElement(cell, _tag("text:p")).text = "{{logo}}"
                        data = ET.tostring(styles, encoding="utf-8")
                    target.writestr(entry, data)
            output = root / "maestro.odm"
            write_project_master(
                template, output, fields={}, index_entries=[], traceability=[],
                links=[], folder=root, logo=logo,
            )
            with ZipFile(output) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                header = styles.find(f".//{_tag('style:header')}")
                frames = list(header.iter(_tag("draw:frame")))
                self.assertEqual(len(frames), 3)
                for frame, expected_width, expected_height in zip(
                    frames, ("4cm", "4cm", "3.4cm"), ("2cm", "2cm", "1.7cm"),
                ):
                    image = frame.find(_tag("draw:image"))
                    self.assertIsNotNone(image)
                    self.assertEqual(archive.read(image.get(_tag("xlink:href"))), logo.read_bytes())
                    self.assertAlmostEqual(
                        _template_length_to_points(frame.get(_tag("svg:width"))),
                        _template_length_to_points(expected_width), places=2,
                    )
                    self.assertAlmostEqual(
                        _template_length_to_points(frame.get(_tag("svg:height"))),
                        _template_length_to_points(expected_height), places=2,
                    )

    def test_catalog_documents_reuse_heading_styles_from_template(self) -> None:
        """Los títulos de memoria y anejos conservan estilos semánticos de plantilla."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings = ReportSettings(output_format="odt")
            base_template = root / "base.odt"
            template = root / "template.odt"
            _new_report("PLANTILLA", "Proyecto", settings).write(base_template)
            with ZipFile(base_template) as source, ZipFile(template, "w") as target:
                for info in source.infolist():
                    data = source.read(info.filename)
                    if info.filename == "styles.xml":
                        styles_root = ET.fromstring(data)
                        styles = styles_root.find(_tag("office:styles"))
                        for level in (1, 2):
                            style = ET.SubElement(styles, _tag("style:style"), {
                                _tag("style:name"): f"CustomHeading{level}",
                                _tag("style:display-name"): f"Título {level}",
                                _tag("style:family"): "paragraph",
                                _tag("style:default-outline-level"): str(level),
                            })
                            ET.SubElement(style, _tag("style:text-properties"), {
                                _tag("fo:font-size"): f"{20 - level}pt",
                            })
                        data = ET.tostring(styles_root, encoding="utf-8", xml_declaration=True)
                    target.writestr(info, data)

            settings.template_path = str(template)
            app = SimpleNamespace(_project_title=lambda: "Proyecto")
            annex = root / "anejo.odt"
            memory = root / "memoria.odt"
            _write_catalog_document(app, annex, "Anejo", ["Sección"], settings)
            _write_memory_document(app, memory, [{
                "title": "Sección", "outline": ["Subsección"],
            }], settings)

            for path, expected in (
                (annex, ["CataloganejoHeading1"]),
                (memory, ["CatalogMemoriaHeading1", "CatalogMemoriaHeading2"]),
            ):
                with ZipFile(path) as archive:
                    content = ET.fromstring(archive.read("content.xml"))
                    styles_root = ET.fromstring(archive.read("styles.xml"))
                self.assertEqual(
                    [heading.get(_tag("text:style-name"))
                     for heading in content.iter(_tag("text:h"))],
                    expected,
                )
                self.assertEqual(
                    [style.get(_tag("text:style-name"))
                     for style in content.iter(_tag("text:index-source-style"))],
                    [expected[0], expected[0].removesuffix("1") + "2"],
                )
                defined_styles = {
                    style.get(_tag("style:name")): style
                    for style in styles_root.find(_tag("office:styles"))
                }
                for level, name in enumerate(expected, 1):
                    self.assertEqual(
                        defined_styles[name].get(_tag("style:parent-style-name")),
                        f"TemplateCustomHeading{level}",
                    )

    def test_traceability_table_uses_ten_point_arial_narrow(self) -> None:
        """La trazabilidad mantiene su tipografía fija aunque el proyecto configure otra."""
        for font in (None, "Courier New"):
            with self.subTest(font=font), TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / "master.odm"
                styles = {"body": {"font": "Times New Roman"}}
                if font:
                    styles.update({"table": {"font": font}, "table_header": {"font": font}})
                write_project_master(
                    None, target, fields={}, index_entries=[],
                    traceability=[("DOC", "Documento", "", "", "", "")],
                    links=[], folder=root, text_styles=styles,
                )
                with ZipFile(target) as archive:
                    content = ET.fromstring(archive.read("content.xml"))
                table = next(node for node in content.iter(_tag("table:table"))
                             if node.get(_tag("table:name")) == "ProjectTraceabilityTable")
                declared = {node.get(_tag("style:name")): node
                            for node in content.iter(_tag("style:style"))}
                for paragraph in table.iter(_tag("text:p")):
                    style = declared[paragraph.get(_tag("text:style-name"))]
                    properties = style.find(_tag("style:text-properties"))
                    self.assertEqual(properties.get(_tag("fo:font-family")), "Arial Narrow")
                    self.assertEqual(properties.get(_tag("fo:font-size")), "10pt")
                widths = [
                    declared[column.get(_tag("table:style-name"))].find(
                        _tag("style:table-column-properties"),
                    ).get(
                        _tag("style:rel-column-width"),
                    )
                    for column in table.findall(_tag("table:table-column"))
                ]
                self.assertEqual(widths, ["14*", "42*", "11*", "12*", "11*", "10*"])

    def test_master_replaces_legacy_five_column_traceability_and_punctuated_index(self) -> None:
        """No confunde referencias de portada con el índice ni exige seis columnas antiguas."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "plantilla_antigua.odt"
            template = _new_report("Carátula", "Proyecto", ReportSettings())
            cover_text = "Referencia de portada: ÍNDICE GENERAL DEL PROYECTO."
            template.paragraph(cover_text)
            template.paragraph("TABLA DE TRAZABILIDAD")
            template.paragraph("INTRODUCCIÓN ANTIGUA")
            template.table(
                ["CÓDIGO DOCUMENTO", "FECHA EDICIÓN", "EDITADO", "FECHA COMPROBACIÓN", "VALIDADO"],
                [("DATO_ANTIGUO",) * 5],
            )
            template.paragraph("OBSERVACIONES ANTIGUAS")
            template.paragraph("ÍNDICE GENERAL DEL PROYECTO.")
            template.paragraph("ÍNDICE_ANTIGUO")
            template.write(source)
            output = root / "Maestro.odm"
            write_project_master(
                source, output, fields={}, traceability=[("MAESTRO", output.name, "", "", "", "")],
                links=[], folder=root, index_entries=[],
            )
            with ZipFile(output) as archive:
                content = ET.fromstring(archive.read("content.xml"))
            body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            self.assertIn(cover_text, "".join(body.itertext()))
            tables = body.findall(_tag("table:table"))
            self.assertEqual(len(tables), 1)
            self.assertEqual(tables[0].get(_tag("table:name")), "ProjectTraceabilityTable")
            self.assertEqual(len(tables[0].findall(_tag("table:table-column"))), 6)
            self.assertNotIn("DATO_ANTIGUO", "".join(body.itertext()))
            self.assertNotIn("INTRODUCCIÓN ANTIGUA", "".join(body.itertext()))
            self.assertNotIn("OBSERVACIONES ANTIGUAS", "".join(body.itertext()))
            self.assertNotIn("ÍNDICE_ANTIGUO", "".join(body.itertext()))
            self.assertNotIn("Revisar pendientes del proyecto", "".join(body.itertext()))

    def test_master_keeps_generated_traceability_when_template_index_precedes_it(self) -> None:
        """El índice de una plantilla antigua no puede borrar la nueva trazabilidad."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "indice_primero.odt"
            template = _new_report("Carátula", "Proyecto", ReportSettings())
            template.paragraph("ÍNDICE GENERAL DEL PROYECTO")
            template.paragraph("Índice antiguo")
            template.paragraph("HOJA DE TRAZABILIDAD")
            template.table(
                ["CÓDIGO", "DOCUMENTO", "FECHA EDICIÓN", "EDITADO", "FECHA COMPROBACIÓN", "VALIDADO"],
                [("Antiguo",) * 6],
            )
            template.write(source)
            app = SimpleNamespace(
                report_settings=ReportSettings(
                    master_template_path=str(source),
                ),
                budget_items=[], planning_state={}, pptp_state={},
                _project_title=lambda: "Proyecto",
            )
            project = root / "proyecto.json"
            project.touch()
            output, _ = generate_project_package(
                project, app, "Maestro.odm",
                [{"kind": "template", "number": "01", "title": "Base", "outline": ["Alcance"]}], [],
            )
            self.assertTrue((output.parent / DOCUMENT_FOLDERS[0] / "ANEJO 01 - Base.odt").is_file())
            with ZipFile(output) as archive:
                content = ET.fromstring(archive.read("content.xml"))
            body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            table = next(node for node in body if node.tag == _tag("table:table"))
            index = next(
                node for node in body if node.get(_tag("text:style-name")) == "ReportContentsTitle"
            )
            self.assertLess(list(body).index(table), list(body).index(index))
            self.assertIn("MAESTRO", "".join(table.itertext()))
            self.assertNotIn("Antiguo", "".join(table.itertext()))

    def test_settings_shortcut_opens_project_standards_and_preserves_selection(self) -> None:
        """El botón abre la pestaña correcta de la configuración real del proyecto."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            app = BudgetMainWindow()
            window = DocumentStructureWindow(app)
            app.report_settings.document_standards = ["iso_10006"]
            window._annexes[0].setCheckState(0, Qt.CheckState.Checked)
            selected = window._selected_annexes()
            opened = []

            def inspect_dialog(dialog):
                """Comprueba el destino sin entrar en un bucle modal de pruebas."""
                opened.append(dialog)
                self.assertIs(dialog.tabs.currentWidget(), dialog.standards_tab)
                self.assertTrue(dialog.standard_checks["iso_10006"].isChecked())
                return QDialog.DialogCode.Rejected

            try:
                with patch.object(SettingsDialog, "exec", inspect_dialog):
                    window._standards_button.click()
                self.assertEqual(len(opened), 1)
                self.assertEqual(window._selected_annexes(), selected)
            finally:
                for dialog in opened:
                    dialog.deleteLater()
                window.deleteLater()
                app.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_master_generates_traceability_and_index_from_cover_only_template(self) -> None:
        """La plantilla aporta la carátula y su diseño, no las tablas de la aplicación."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "caratula.odt"
            template = _new_report("Carátula personalizada", "Proyecto de prueba", ReportSettings())
            template.footer = "PIE DE PLANTILLA"
            template.paragraph("Contenido propio de la carátula")
            template.write(source)
            with ZipFile(source) as archive:
                original_content = ET.fromstring(archive.read("content.xml"))
                original_styles = ET.fromstring(archive.read("styles.xml"))
            output = root / "Maestro.odm"
            rows = [
                ("MAESTRO", output.name, "", "Ana", "", ""),
                ("DOC01-A01", "Gestión de residuos", "", "Ana", "", ""),
            ]
            introduction = document_control_text(["civil", "installations"], ["une_157001", "iso_10006"])
            write_project_master(
                source, output, fields={}, traceability=rows, links=[], folder=root,
                index_entries=[{"text": "DOCUMENTO Nº 1. MEMORIA Y ANEJOS.", "style": "P18"}],
                document_control_text=introduction,
            )
            with ZipFile(output) as archive:
                content = ET.fromstring(archive.read("content.xml"))
                styles = ET.fromstring(archive.read("styles.xml"))
            body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            cover = original_content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            visible_children = [node for node in body if node.tag != _tag("text:user-field-decls")]
            self.assertEqual([ET.tostring(node) for node in visible_children[:len(cover)]],
                             [ET.tostring(node) for node in cover])
            trace_heading = next(
                node for node in body
                if node.get(_tag("text:style-name")) == "ProjectTraceabilityHeading"
            )
            preceding = list(body)[list(body).index(trace_heading) - 1]
            self.assertEqual(preceding.get(_tag("text:style-name")), "ProjectBlankAfterCover")
            self.assertFalse("".join(preceding.itertext()).strip())
            master_pages = {
                page.get(_tag("style:name")): page
                for page in styles.iter(_tag("style:master-page"))
            }
            self.assertFalse(any(
                node.tag.rsplit("}", 1)[-1].startswith(("header", "footer"))
                for node in master_pages["ProjectBlankAfterCoverPage"]
            ))
            self.assertNotIn("ProjectBlankWithHeaderPage", master_pages)
            table = body.find(_tag("table:table"))
            table_position = list(body).index(table)
            self.assertEqual(body[table_position - 3].text, introduction)
            self.assertEqual(body[table_position - 2].tag, _tag("text:p"))
            self.assertFalse("".join(body[table_position - 2].itertext()))
            self.assertEqual(body[table_position - 1].text,
                             "Tabla 1. Trazabilidad de los documentos del proyecto")
            caption_style = next(
                node for node in styles.iter(_tag("style:style"))
                if node.get(_tag("style:name")) == "ProjectTraceabilityCaption"
            )
            properties = caption_style.find(_tag("style:text-properties"))
            self.assertEqual(properties.get(_tag("fo:font-family")), "Arial Narrow")
            self.assertEqual(properties.get(_tag("fo:font-size")), "8pt")
            self.assertEqual(properties.get(_tag("fo:font-weight")), "bold")
            self.assertIsNotNone(table.find(_tag("table:table-header-rows")))
            expected_rows = [
                tuple(value.upper() if column == 1 else value for column, value in enumerate(row))
                for row in rows
            ]
            self.assertEqual([
                tuple("".join(cell.itertext()) for cell in row.findall(_tag("table:table-cell")))
                for row in table.findall(_tag("table:table-row"))
            ], expected_rows)
            self.assertIn("ÍNDICE", "".join(body.itertext()))
            for layout in original_styles.iter(_tag("style:page-layout")):
                self.assertTrue(any(ET.tostring(candidate) == ET.tostring(layout)
                                    for candidate in styles.iter(_tag("style:page-layout"))))
            for page in original_styles.iter(_tag("style:master-page")):
                preserved = next(
                    node for node in styles.iter(_tag("style:master-page"))
                    if node.get(_tag("style:name")) == page.get(_tag("style:name"))
                )
                self.assertEqual(preserved.attrib, page.attrib)
                footer = page.find(_tag("style:footer"))
                if footer is None:
                    self.assertIsNone(preserved.find(_tag("style:footer")))
                else:
                    self.assertEqual(ET.tostring(preserved.find(_tag("style:footer"))),
                                     ET.tostring(footer))
            soffice = shutil.which("soffice") or str(
                Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                / "LibreOffice" / "program" / "soffice.exe"
            )
            if Path(soffice).is_file():
                from pypdf import PdfReader

                subprocess.run(
                    [soffice, f"-env:UserInstallation={(root / 'lo-profile').as_uri()}",
                     "--headless", "--convert-to", "pdf", "--outdir", str(root), str(output)],
                    check=True, capture_output=True, timeout=90,
                )
                pdf_pages = PdfReader(root / "Maestro.pdf").pages
                pages = [" ".join(page.extract_text().split()) for page in pdf_pages]
                cover_page = next(index for index, text in enumerate(pages) if "Contenido propio de la carátula" in text)
                trace_page = next(index for index, text in enumerate(pages) if "CÓDIGO" in text and "MAESTRO" in text)
                index_page = next(index for index, text in enumerate(pages) if "DOCUMENTO Nº 1. MEMORIA Y ANEJOS." in text)
                self.assertEqual(cover_page, 0)
                self.assertEqual(trace_page, cover_page + 2)
                self.assertEqual(pages[cover_page + 1], "")
                self.assertGreater(float(pdf_pages[trace_page].mediabox.width),
                                   float(pdf_pages[trace_page].mediabox.height))
                self.assertEqual(index_page, trace_page + 1)

    def test_master_normalizes_blank_pages_before_traceability(self) -> None:
        """Sustituye saltos redundantes de la plantilla por una página intermedia."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = _new_report("Carátula", "Proyecto", ReportSettings())
            template.page_titles["TraceabilityFixture"] = "Cabecera de trazabilidad"
            cover_break = ET.SubElement(template.automatic_styles, _tag("style:style"), {
                _tag("style:name"): "CoverPageBreak",
                _tag("style:family"): "paragraph",
            })
            ET.SubElement(cover_break, _tag("style:paragraph-properties"), {
                _tag("fo:break-after"): "page",
            })
            template.paragraph("Contenido de carátula", "CoverPageBreak")
            for _ in range(15):
                template.paragraph("")
            for name in ("TraceabilityPageBreak1", "TraceabilityPageBreak2"):
                style = ET.SubElement(template.automatic_styles, _tag("style:style"), {
                    _tag("style:name"): name,
                    _tag("style:family"): "paragraph",
                })
                ET.SubElement(style, _tag("style:paragraph-properties"), {
                    _tag("fo:break-before"): "page",
                })
                template.paragraph("", name)
            ET.SubElement(template.automatic_styles, _tag("style:style"), {
                _tag("style:name"): "TraceabilityImplicitPageBreak",
                _tag("style:family"): "paragraph",
                _tag("style:master-page-name"): "TraceabilityFixture",
            })
            template.paragraph("", "TraceabilityImplicitPageBreak")
            template.paragraph("")
            template.paragraph("HOJA DE TRAZABILIDAD")
            template.table(
                ["CÓDIGO", "DOCUMENTO", "FECHA EDICIÓN", "EDITADO", "FECHA COMPROBACIÓN", "VALIDADO"],
                [],
            )
            for _ in range(30):
                template.paragraph("")
            template.paragraph("ÍNDICE GENERAL DEL PROYECTO")
            source = root / "plantilla.odt"
            target = root / "Maestro.odm"
            template.write(source)

            write_project_master(
                source, target, fields={}, traceability=[], links=[], folder=root,
                index_entries=[],
            )

            with ZipFile(target) as archive:
                content = ET.fromstring(archive.read("content.xml"))
            body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            remaining_breaks = [
                paragraph for paragraph in body.findall(_tag("text:p"))
                if paragraph.get(_tag("text:style-name"), "").startswith("TraceabilityPageBreak")
            ]
            self.assertEqual(len(remaining_breaks), 0)
            soffice = shutil.which("soffice") or str(
                Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                / "LibreOffice" / "program" / "soffice.exe"
            )
            if Path(soffice).is_file():
                from pypdf import PdfReader

                subprocess.run(
                    [soffice, f"-env:UserInstallation={(root / 'lo-profile').as_uri()}",
                     "--headless", "--convert-to", "pdf", "--outdir", str(root), str(target)],
                    check=True, capture_output=True, timeout=90,
                )
                pages = [
                    " ".join((page.extract_text() or "").split())
                    for page in PdfReader(root / "Maestro.pdf").pages
                ]
                cover_page = next(index for index, text in enumerate(pages) if "Contenido de carátula" in text)
                trace_page = next(
                    index for index, text in enumerate(pages) if "CÓDIGO" in text
                )
                index_page = next(
                    index for index, text in enumerate(pages) if "ÍNDICE" in text
                )
                self.assertEqual(cover_page, 0)
                self.assertEqual(trace_page - cover_page, 2)
                self.assertEqual(pages[cover_page + 1], "")
                self.assertIn("Cabecera de trazabilidad", pages[trace_page])
                self.assertEqual(index_page, trace_page + 1)

    def test_annex_covers_belong_to_master_and_keep_template_pages(self) -> None:
        """Las portadas se separan de los vínculos y mantienen la cabecera y el pie."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "plantilla_maestro.odt"
            document = _new_report("Plantilla del maestro", "Proyecto de prueba", ReportSettings())
            document.footer = "Pie de plantilla"
            document.table_references = False
            for name, page in (("TestTraceability", "Standard"), ("TestIndex", "Section1")):
                style = ET.SubElement(document.automatic_styles, _tag("style:style"), {
                    _tag("style:name"): name, _tag("style:family"): "paragraph",
                    _tag("style:master-page-name"): page,
                })
                ET.SubElement(style, _tag("style:paragraph-properties"), {
                    _tag("fo:break-before"): "page",
                })
            document.paragraph("HOJA DE TRAZABILIDAD", "TestTraceability")
            document.table(
                ["CÓDIGO", "DOCUMENTO", "FECHA EDICIÓN", "EDITADO", "FECHA COMPROBACIÓN", "VALIDADO"],
                [("",) * 6],
            )
            table = document.body[-1]
            header = table.find(_tag("table:table-header-rows"))
            table.insert(list(table).index(header), header[0])
            table.remove(header)
            document.section("ÍNDICE GENERAL DEL PROYECTO")
            document.paragraph("ÍNDICE GENERAL DEL PROYECTO", "TestIndex")
            document.write(template)
            report_template = root / "plantilla_informes.odt"
            _new_report(
                "Cabecera de informe distinta", "Proyecto de prueba", ReportSettings(),
            ).write(report_template)
            settings = ReportSettings(
                template_path=str(report_template),
                master_template_path=str(template),
                project_disciplines=["building", "civil"],
                document_standards=["iso_19650_1", "iso_21502"],
            )
            app = SimpleNamespace(
                report_settings=settings, budget_items=[], planning_state={}, pptp_state={},
                _project_title=lambda: "Proyecto de prueba",
            )
            project = root / "proyecto.json"
            project.touch()
            plan = root / "Plano de situación.pdf"
            _write_test_pdf(plan)
            master, _ = generate_project_package(
                project, app, "Maestro.odm",
                [
                    {"kind": "tool", "tool": "price_justification", "number": "15",
                     "title": "Justificación de precios"},
                    {"kind": "template", "number": "20", "title": "Conservación y mantenimiento",
                     "outline": ["Operaciones", "Periodicidad"]},
                ],
                [
                    {"title": "Situación", "file": str(plan)},
                    {"title": "Planta general"},
                ],
                include_pptp=True,
                memory_documents=[{"title": "Objeto", "outline": ["Alcance"]}],
            )
            pptp = master.parent / DOCUMENT_FOLDERS[2] / "PPTP.odt"
            with ZipFile(pptp) as archive:
                pptp_content = ET.fromstring(archive.read("content.xml"))
            self.assertNotIn("Capítulo I:", "".join(pptp_content.itertext()))
            plans_document = master.parent / DOCUMENT_FOLDERS[1] / "Planos.odt"
            self.assertTrue(plans_document.is_file())
            expected_plan_pdfs = [
                master.parent / DOCUMENT_FOLDERS[1] / "PLANO 01 - SITUACIÓN.pdf",
                master.parent / DOCUMENT_FOLDERS[1] / "PLANO 02 - PLANTA GENERAL.pdf",
            ]
            self.assertTrue(
                (master.parent / DOCUMENT_FOLDERS[1] / "PLANOS" / plan.name).is_file(),
            )
            from pypdf import PdfReader

            self.assertEqual(expected_plan_pdfs[0].read_bytes(), plan.read_bytes())
            reader = PdfReader(expected_plan_pdfs[1])
            self.assertEqual(len(reader.pages), 1)
            self.assertIn(expected_plan_pdfs[1].name, reader.pages[0].extract_text())
            with ZipFile(plans_document) as archive:
                plans_content = ET.fromstring(archive.read("content.xml"))
                self.assertIsNone(plans_content.find(".//" + _tag("text:table-of-content")))
                self.assertEqual(
                    [
                        link.text for link in plans_content.iter(_tag("text:a"))
                        if link.text and "PLANO Nº" in link.text
                    ],
                    ["PLANO Nº 01. SITUACIÓN", "PLANO Nº 02. PLANTA GENERAL"],
                )
            with ZipFile(master) as archive:
                content = ET.fromstring(archive.read("content.xml"))
                styles = ET.fromstring(archive.read("styles.xml"))
            traceability_page = next(
                page for page in styles.iter(_tag("style:master-page"))
                if page.get(_tag("style:name")) == "ProjectTraceabilityPage"
            )
            traceability_layout = next(
                layout for layout in styles.iter(_tag("style:page-layout"))
                if layout.get(_tag("style:name"))
                == traceability_page.get(_tag("style:page-layout-name"))
            )
            page_properties = traceability_layout.find(_tag("style:page-layout-properties"))
            self.assertEqual(page_properties.get(_tag("fo:page-width")), "29.7cm")
            self.assertEqual(page_properties.get(_tag("fo:page-height")), "21cm")
            self.assertEqual(page_properties.get(_tag("style:print-orientation")), "landscape")
            memory = master.parent / DOCUMENT_FOLDERS[0] / f"{MEMORY_DOCUMENT_TITLE}.odt"
            with ZipFile(memory) as archive:
                memory_styles = ET.fromstring(archive.read("styles.xml"))
            master_document_page = next(
                page for page in styles.iter(_tag("style:master-page"))
                if page.get(_tag("style:name")) == "ProjectDocumentPage1"
            )
            individual_page = next(
                page for page in memory_styles.iter(_tag("style:master-page"))
                if page.get(_tag("style:name")) == "Standard"
            )
            master_header = master_document_page.find(_tag("style:header"))
            individual_header = individual_page.find(_tag("style:header"))
            self.assertEqual(
                "".join(master_header.itertext()),
                "".join(individual_header.itertext()),
            )
            self.assertIn("Plantilla del maestro", "".join(individual_header.itertext()))
            self.assertNotIn("Cabecera de informe distinta", "".join(individual_header.itertext()))
            introduction = next(
                node for node in content.iter(_tag("text:p"))
                if node.get(_tag("text:style-name")) == "ProjectTraceabilityIntroduction"
            )
            self.assertEqual(introduction.text, document_control_text(
                settings.project_disciplines, settings.document_standards,
            ))
            body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
            declared = {
                style.get(_tag("style:name")): style
                for style in content.iter(_tag("style:style"))
            }
            covers = [
                node for node in body
                if node.get(_tag("text:style-name"), "").startswith("ProjectAnnexCoverNumber")
            ]
            index_title = body.find(
                f"{_tag('text:p')}[@{_tag('text:style-name')}='ReportContentsTitle']",
            )
            self.assertEqual(index_title.text, "ÍNDICE")
            self.assertEqual(
                declared["ProjectAnnexCoverTitle"].find(_tag("style:paragraph-properties"))
                .get(_tag("fo:margin-top")), "0cm",
            )
            index_entries = [
                node for node in body
                if node.get(_tag("text:style-name"), "").startswith("PPTPContents")
            ]
            self.assertEqual(sum(
                len(list(entry.iter(_tag("text:bookmark-ref")))) for entry in index_entries
            ), 8)
            plan_entry = next(
                node for node in index_entries if "PLANO Nº 01" in "".join(node.itertext())
            )
            plan_link = plan_entry.find(_tag("text:a"))
            self.assertIsNotNone(plan_link)
            self.assertEqual(
                unquote(plan_link.get(_tag("xlink:href"))),
                f"../{DOCUMENT_FOLDERS[1]}/PLANO 01 - SITUACIÓN.pdf",
            )
            plan_frame = next(
                node for node in content.iter(_tag("draw:frame"))
                if node.get(_tag("draw:name")) == "ProjectPlan1"
            )
            pdf_link = plan_frame.find(_tag("draw:image"))
            self.assertEqual(
                unquote(pdf_link.get(_tag("xlink:href"))),
                f"../{DOCUMENT_FOLDERS[1]}/{expected_plan_pdfs[0].name}",
            )
            self.assertEqual(
                plan_entry.find(".//" + _tag("text:bookmark-ref")).get(_tag("text:ref-name")),
                "ProjectPlanStart1",
            )
            plans_document_entry = next(
                node for node in index_entries
                if "DOCUMENTO Nº 2. PLANOS." in "".join(node.itertext())
            )
            self.assertIsNotNone(plans_document_entry.find(_tag("text:a")))
            pptp_entry = next(
                entry for entry in index_entries
                if "DOCUMENTO Nº 3. PLIEGO DE PRESCRIPCIONES TÉCNICAS PARTICULARES."
                in "".join(entry.itertext())
            )
            self.assertIsNotNone(pptp_entry.find(_tag("text:a")))
            self.assertEqual(
                unquote(pptp_entry.find(_tag("text:a")).get(_tag("xlink:href"))),
                f"../{DOCUMENT_FOLDERS[2]}/PPTP.odt",
            )
            self.assertNotIn(
                "Pliego de Prescripciones Técnicas Particulares.",
                ["".join(entry.itertext()) for entry in index_entries],
            )
            memory_entry = next(
                entry for entry in index_entries
                if entry.find(_tag("text:a")) is not None
                and "MEMORIA DESCRIPTIVA Y JUSTIFICATIVA" in "".join(entry.itertext())
            )
            self.assertEqual(
                "".join(memory_entry.find(_tag("text:a")).itertext()),
                "MEMORIA DESCRIPTIVA Y JUSTIFICATIVA.",
            )
            self.assertEqual(["".join(node.itertext()) for node in covers], ["ANEJO Nº 1", "ANEJO Nº 2"])
            for index, cover in enumerate(covers, 1):
                document_index = index + 1
                position = list(body).index(cover)
                title, page_break, section = list(body)[position + 1:position + 4]
                self.assertEqual(title.get(_tag("text:style-name")), "ProjectAnnexCoverTitle")
                self.assertEqual(
                    page_break.get(_tag("text:style-name")), f"ProjectDocumentPageBreak{document_index}",
                )
                self.assertIsNotNone(section.find(_tag("text:section-source")))
                bookmark = cover.find(_tag("text:bookmark"))
                self.assertEqual(
                    bookmark.get(_tag("text:name")), f"ProjectDocumentStart{document_index}",
                )
                self.assertIsNone(page_break.find(_tag("text:bookmark")))
                self.assertTrue(any(
                    reference.get(_tag("text:ref-name")) == bookmark.get(_tag("text:name"))
                    for entry in index_entries for reference in entry.iter(_tag("text:bookmark-ref"))
                ))
                self.assertFalse(any(
                    node.get(_tag("text:style-name"), "").startswith("ProjectAnnexCover")
                    for node in section.iter()
                ))
                number_style = declared[cover.get(_tag("text:style-name"))]
                self.assertEqual(
                    number_style.get(_tag("style:master-page-name")), f"ProjectDocumentPage{document_index}",
                )
                self.assertEqual(
                    number_style.find(_tag("style:paragraph-properties")).get(_tag("fo:break-before")),
                    "page",
                )
                for style, size in ((number_style, "26pt"), (declared["ProjectAnnexCoverTitle"], "32pt")):
                    self.assertEqual(
                        style.find(_tag("style:paragraph-properties")).get(_tag("fo:text-align")), "end",
                    )
                    self.assertEqual(
                        style.find(_tag("style:text-properties")).get(_tag("fo:font-size")), size,
                    )
                self.assertEqual(
                    number_style.find(_tag("style:text-properties")).get(_tag("fo:font-weight")), "normal",
                )
                self.assertEqual(
                    declared["ProjectAnnexCoverTitle"].find(_tag("style:text-properties")).get(
                        _tag("fo:font-weight")
                    ),
                    "bold",
                )
                page = next(
                    node for node in styles.iter(_tag("style:master-page"))
                    if node.get(_tag("style:name")) == f"ProjectDocumentPage{document_index}"
                )
                template_page = next(styles.iter(_tag("style:master-page")))
                self.assertEqual(
                    ET.tostring(page.find(_tag("style:header"))),
                    ET.tostring(template_page.find(_tag("style:header"))),
                )
                self.assertIn(f"ANEJO Nº {index}", "".join(page.find(_tag("style:footer")).itertext()))
                self.assertIsNotNone(page.find(f".//{_tag('text:page-number')}"))
            for path in master.parent.rglob("*.odt"):
                with ZipFile(path) as archive:
                    xml = archive.read("content.xml")
                    self.assertNotIn(b"ProjectAnnexCover", xml)
                    child = ET.fromstring(xml)
                    if child.find(".//" + _tag("text:h")) is not None:
                        self.assertIsNotNone(child.find(".//" + _tag("text:table-of-content")))
                    paragraph = next(
                        (node for node in child.iter(_tag("text:p"))
                         if "".join(node.itertext()).startswith("ANEJO Nº ")),
                        None,
                    )
                    if paragraph is not None and path.name.startswith("ANEJO "):
                        spans = paragraph.findall(_tag("text:span"))
                        self.assertEqual(
                            [span.get(_tag("text:style-name")) for span in spans],
                            ["ProjectAnnexHeadingNumber", "ProjectAnnexHeadingTitle"],
                        )
                        styles_by_name = {
                            style.get(_tag("style:name")): style
                            for style in child.iter(_tag("style:style"))
                        }
                        self.assertEqual([
                            styles_by_name[span.get(_tag("text:style-name"))]
                            .find(_tag("style:text-properties")).get(_tag("fo:font-weight"))
                            for span in spans
                        ], ["normal", "bold"])
                        self.assertTrue(all(
                            span.get(_tag("text:style-name")) in declared for span in spans
                        ))

            soffice = shutil.which("soffice") or str(
                Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                / "LibreOffice" / "program" / "soffice.exe"
            )
            if Path(soffice).is_file():
                from pypdf import PdfReader

                subprocess.run(
                    [soffice, f"-env:UserInstallation={(root / 'lo-profile').as_uri()}",
                     "--headless", "--convert-to", "pdf", "--outdir", str(root), str(master)],
                    check=True, capture_output=True, timeout=90,
                )
                pages = PdfReader(root / "Maestro.pdf").pages
                index_text = " ".join(
                    page.extract_text() for page in pages
                    if "DOCUMENTO Nº 1. MEMORIA Y ANEJOS." in page.extract_text()
                )
                index_text = " ".join(index_text.split())
                for number, title in (
                    (1, "JUSTIFICACIÓN DE PRECIOS"), (2, "CONSERVACIÓN Y MANTENIMIENTO"),
                ):
                    cover_pages = [
                        index for index, page in enumerate(pages)
                        if f"ANEJO Nº {number}\n" in page.extract_text()
                    ]
                    self.assertEqual(len(cover_pages), 1)
                    page_index = cover_pages[0]
                    self.assertRegex(
                        index_text,
                        rf"(?i)ANEJO Nº {number}\. {re.escape(title)}[\s.]+{page_index + 1}\b",
                    )
                    self.assertIn(title, pages[page_index].extract_text())
                    self.assertIn(f"ANEJO Nº {number}:", pages[page_index + 1].extract_text())
                    runs = []
                    pages[page_index].extract_text(visitor_text=lambda text, cm, tm, font, size: runs.append(
                        (text, size, str(font.get("/BaseFont", "")) if font else "")
                    ))
                    self.assertTrue(any(
                        text.strip() == f"ANEJO Nº {number}" and abs(size - 26) < 0.1 and "Bold" not in font
                        for text, size, font in runs
                    ))
                    self.assertTrue(any(
                        title.split()[0] in text and abs(size - 32) < 0.1 and "Bold" in font
                        for text, size, font in runs
                    ))
                    body_runs = []
                    pages[page_index + 1].extract_text(
                        visitor_text=lambda text, cm, tm, font, size: body_runs.append(
                            (text, str(font.get("/BaseFont", "")) if font else "")
                        ),
                    )
                    self.assertTrue(any(
                        f"ANEJO Nº {number}:" in text and "Bold" not in font
                        for text, font in body_runs
                    ))
                    self.assertTrue(any(title.split()[0] in text and "Bold" in font for text, font in body_runs))

    def test_external_destination_can_be_changed_and_regenerated(self) -> None:
        """Cada carpeta conserva su propio historial y los enlaces del ODM funcionan."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            project_folder = root / "proyecto"
            first = root / "primera entrega"
            second = root / "segunda entrega"
            for folder in (project_folder, first, second):
                folder.mkdir()
            window = BudgetMainWindow()
            try:
                project = project_folder / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                selection = [{"kind": "template", "number": "01", "title": "Base", "outline": ["Datos"]}]
                plan = root / "plano.pdf"
                _write_test_pdf(plan)
                master, _ = generate_project_package(
                    project, window, "Maestro.odm", selection,
                    [{"title": "Plano", "file": str(plan)}], destination=first,
                )
                self.assertEqual(master.parent, first / TECHNICAL_DOCUMENTS_FOLDER)
                self.assertIsNotNone(generated_at(project, destination=first))
                self.assertIsNone(generated_at(project, destination=second))
                receipt = json.loads(receipt_path(project).read_text(encoding="utf-8"))
                with ZipFile(master) as archive:
                    content = ET.fromstring(archive.read("content.xml"))
                links = [node.get(_tag("xlink:href")) for node in content.iter(_tag("text:section-source"))]
                self.assertEqual(
                    [urljoin(master.as_uri() + "/", link) for link in links],
                    [(first / Path(path)).as_uri() for path in receipt["documentos"]
                     if not Path(path).name.startswith("ÍNDICE DEL DOCUMENTO")
                     and Path(path).name != "Planos.odt"],
                )
                first_master = master.read_bytes()
                generate_project_package(project, window, "Maestro.odm", selection, [], destination=second)
                self.assertEqual(master.read_bytes(), first_master)
                self.assertIsNotNone(generated_at(project, destination=first))
                self.assertIsNotNone(generated_at(project, destination=second))
                updated, _ = generate_project_package(
                    project, window, "Maestro.odm", selection, [], destination=first,
                )
                self.assertEqual(updated, master)
                self.assertTrue((second / TECHNICAL_DOCUMENTS_FOLDER / "Maestro.odm").is_file())
                self.assertFalse((project_folder / TECHNICAL_DOCUMENTS_FOLDER).exists())
                self.assertTrue(receipt["documentos"])
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_generated_tool_annex_suggests_its_assigned_path_and_name(self) -> None:
        """Las herramientas reutilizan el nombre y la ruta asignados al generar la estructura."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            project_folder = root / "proyecto"
            destination = root / "entrega"
            project_folder.mkdir()
            destination.mkdir()
            window = BudgetMainWindow()
            try:
                project = project_folder / "proyecto.json"
                self.assertTrue(window._write_project_file(project))

                def write_master(_source, output, **_kwargs):
                    output.write_bytes(b"master")

                with patch(
                    "tools.redaccion.document_structure.generation.write_project_master",
                    side_effect=write_master,
                ):
                    generate_project_package(
                        project, window, "Maestro.odm",
                        [{
                            "kind": "tool", "number": "19", "tool": "safety",
                            "title": "ESS asignado por la estructura", "outline": [],
                        }],
                        [], destination=destination,
                    )

                receipt = json.loads(receipt_path(project).read_text(encoding="utf-8"))
                assignment = receipt["anejos_generables"]["safety"]
                assigned_path = destination / assignment["directorio"] / assignment["nombre"]
                self.assertEqual(
                    suggested_tool_annex_path(project, "safety"), assigned_path,
                )
                with patch(
                    "qt_localization.QFileDialog.getSaveFileName",
                    return_value=("", ""),
                ) as picker:
                    self.assertIsNone(get_document_save_path(
                        window, "Generar Estudio de Seguridad y Salud",
                        "Estudio de Seguridad y Salud.pdf",
                        document_section="DOC01", annex_tool="safety",
                    ))
                self.assertEqual(picker.call_args.args[2], str(assigned_path))
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_existing_untracked_file_in_external_destination_is_not_replaced(self) -> None:
        """Un destino distinto no hereda la propiedad de archivos del proyecto."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            destination = root / "externo"
            destination.mkdir()
            window = BudgetMainWindow()
            try:
                project = root / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                selection = [{"kind": "template", "number": "01", "title": "Base", "outline": ["Datos"]}]
                generate_project_package(project, window, "Maestro.odm", selection, [])
                foreign = destination / TECHNICAL_DOCUMENTS_FOLDER / "Maestro.odm"
                foreign.parent.mkdir()
                foreign.write_bytes(b"documento ajeno")
                with self.assertRaisesRegex(FileExistsError, "archivo ajeno"):
                    generate_project_package(
                        project, window, "Maestro.odm", selection, [], destination=destination,
                    )
                self.assertEqual(foreign.read_bytes(), b"documento ajeno")
                self.assertIsNone(generated_at(project, destination=destination))
                self.assertTrue((root / TECHNICAL_DOCUMENTS_FOLDER / "Maestro.odm").is_file())
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_external_destination_is_locked_across_projects(self) -> None:
        """Dos proyectos no pueden generar simultáneamente en la misma carpeta."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            destination = root / "externo"
            destination.mkdir()
            window = BudgetMainWindow()
            lock = QLockFile(str(destination / ".estructura_documental.lock"))
            lock.setStaleLockTime(0)
            try:
                project = root / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                self.assertTrue(lock.tryLock(0))
                with self.assertRaisesRegex(OSError, "carpeta de destino"):
                    generate_project_package(
                        project, window, "Maestro.odm", [], [{"title": "Plano"}],
                        destination=destination,
                    )
                self.assertFalse((destination / TECHNICAL_DOCUMENTS_FOLDER).exists())
                self.assertTrue(lock.isLocked())
            finally:
                lock.unlock()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_folder_picker_cancel_and_external_generation(self) -> None:
        """Cancelar no guarda ni genera; la siguiente entrega recuerda su carpeta."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            destination = root / "destino elegido"
            destination.mkdir()
            window = BudgetMainWindow()
            try:
                project = root / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                dialog = DocumentStructureWindow(window)
                dialog._plans[0].setCheckState(0, Qt.CheckState.Checked)
                attribute = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
                application = QApplication.instance()

                def cancel_folder(*_args):
                    """Verifica el explorador nativo durante la selección."""
                    self.assertFalse(application.testAttribute(attribute))
                    return ""

                with (
                    patch("qt_localization.sys.platform", "win32"),
                    patch.object(QFileDialog, "getExistingDirectory", side_effect=cancel_folder) as picker,
                ):
                    dialog._copy_button.click()
                picker.assert_called_once()
                self.assertTrue(application.testAttribute(attribute))
                for language, title in (
                    ("en", "Select a folder for the document structure"),
                    ("fr", "Sélectionner un dossier pour la structure documentaire"),
                ):
                    with (
                        patch("localization._LANGUAGE", language),
                        patch.object(QFileDialog, "getExistingDirectory", return_value="") as picker,
                        patch.object(window, "save_project") as save,
                    ):
                        dialog._copy_button.click()
                        self.assertEqual(picker.call_args.args[1], title)
                        save.assert_not_called()
                self.assertFalse(receipt_path(project).exists())
                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=str(destination)) as picker,
                    patch.object(QMessageBox, "exec", return_value=0),
                    patch.object(QMessageBox, "critical") as failure,
                ):
                    dialog._copy_button.click()
                    failure.assert_not_called()
                    self.assertEqual(picker.call_args.args[2], str(root))
                self.assertTrue((destination / TECHNICAL_DOCUMENTS_FOLDER / dialog.master_name.text()).is_file())
                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=str(destination)) as picker,
                    patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.No) as warning,
                ):
                    dialog._copy_button.click()
                    self.assertEqual(picker.call_args.args[2], str(destination))
                    warning.assert_called_once()
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_document_save_picker_uses_latest_delivery_section(self) -> None:
        """Las herramientas sugieren la carpeta correspondiente a la última entrega."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            destination = root / "entrega"
            expected_directory = (
                destination / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[1]
            )
            expected_directory.mkdir(parents=True)
            project.touch()
            receipt_path(project).write_text(json.dumps({
                "fecha": "2026-01-01T00:00:00+00:00",
                "ubicaciones": [{
                    "raiz": str(destination),
                    "fecha": "2026-01-01T00:00:00+00:00",
                }],
            }), encoding="utf-8")
            self.assertEqual(
                suggested_document_directory(project, "DOC02"), expected_directory,
            )
            parent = SimpleNamespace(app=SimpleNamespace(project_path=project))
            with patch(
                "qt_localization.QFileDialog.getSaveFileName",
                return_value=("", ""),
            ) as picker:
                self.assertIsNone(get_document_save_path(
                    parent, "Guardar planificación", "Plan de trabajo.pdf",
                    document_section="DOC02",
                ))
            self.assertEqual(
                picker.call_args.args[2],
                str(expected_directory / "Plan de trabajo.odt"),
            )

    def test_legacy_record_remains_usable_after_changing_destination(self) -> None:
        """Conserva el historial previo cuando el registro aún no contiene ubicaciones."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            other = root / "externo"
            other.mkdir()
            window = BudgetMainWindow()
            try:
                project = root / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                selection = [{"kind": "template", "number": "01", "title": "Base", "outline": ["Datos"]}]
                master, _ = generate_project_package(project, window, "Maestro.odm", selection, [])
                record = json.loads(receipt_path(project).read_text(encoding="utf-8"))
                record.pop("raiz")
                record.pop("ubicaciones")
                receipt_path(project).write_text(json.dumps(record), encoding="utf-8")
                generate_project_package(project, window, "Maestro.odm", selection, [], destination=other)
                self.assertIsNotNone(generated_at(project, destination=root))
                regenerated, _ = generate_project_package(project, window, "Maestro.odm", selection, [])
                self.assertEqual(regenerated, master)
                self.assertTrue((other / TECHNICAL_DOCUMENTS_FOLDER / "Maestro.odm").is_file())
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_external_destination_with_folder_project(self) -> None:
        """Mantiene el registro dentro de los proyectos colaborativos de carpeta."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            project = root / "proyecto"
            destination = root / "externo"
            project.mkdir()
            destination.mkdir()
            window = BudgetMainWindow()
            try:
                master, _ = generate_project_package(
                    project, window, "Maestro.odm", [], [{"title": "Plano"}], destination=destination,
                )
                self.assertEqual(master, destination / TECHNICAL_DOCUMENTS_FOLDER / "Maestro.odm")
                self.assertTrue(receipt_path(project).is_file())
                self.assertIsNotNone(generated_at(project, destination=destination))
                self.assertIsNone(generated_at(project, destination=project))
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_removed_catalog_templates_are_not_restored(self) -> None:
        """Mantiene las plantillas antiguas fuera de los documentos generados."""
        self.assertEqual(len(template_paths()), 29)
        self.assertTrue(all(not (TEMPLATES / path).exists() for path in template_paths()))
        self.assertEqual(default_master_name("GEX2026/36718"), "GEX2026-36718-ProyectoConstructivo.odm")

    def test_master_without_template_has_document_footers_but_no_headers(self) -> None:
        """Genera pies documentales sin depender de una plantilla o logo incluidos."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            report_template = root / "plantilla_informes.odt"
            _new_report(
                "Cabecera de informe", "Proyecto sin plantilla", ReportSettings(),
            ).write(report_template)
            app = SimpleNamespace(
                report_settings=ReportSettings(template_path=str(report_template)),
                budget_items=[], planning_state={}, pptp_state={},
                _project_title=lambda: "Proyecto sin plantilla",
            )
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [], [],
                memory_documents=[{"title": "Memoria", "outline": ["Objeto"]}],
            )
            with ZipFile(master) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                content = ET.fromstring(archive.read("content.xml"))
                self.assertFalse(any(
                    page.get(_tag("style:name")) in {"ProjectBlankAfterCoverPage", "ProjectBlankWithHeaderPage"}
                    for page in styles.iter(_tag("style:master-page"))
                ))
                self.assertFalse(any(
                    "".join(element.itertext()).strip()
                    for page in styles.iter(_tag("style:master-page"))
                    for element in page
                    if element.tag.rsplit("}", 1)[-1].startswith("header")
                ))
                page = next(
                    page for page in styles.iter(_tag("style:master-page"))
                    if page.get(_tag("style:name")) == "ProjectDocumentPage1"
                )
                self.assertIn("DOCUMENTO Nº 1 - MEMORIA", "".join(page.itertext()))
                self.assertNotIn("Pictures/ProjectLogo_estructura_documental.jpg", archive.namelist())
            memory = master.parent / DOCUMENT_FOLDERS[0] / f"{MEMORY_DOCUMENT_TITLE}.odt"
            with ZipFile(memory) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
            self.assertFalse(any(
                "".join(element.itertext()).strip()
                for page in styles.iter(_tag("style:master-page"))
                for element in page
                if element.tag.rsplit("}", 1)[-1].startswith(("header", "footer"))
            ))
            text = " ".join(content.itertext())
            self.assertIn("TRAZABILIDAD", text)
            self.assertIn("ÍNDICE", text)
            self.assertIn("MEMORIA DESCRIPTIVA Y JUSTIFICATIVA", text)
            self.assertTrue(list(content.iter(_tag("text:section-source"))))

    def test_master_uses_configured_template_without_requiring_a_logo(self) -> None:
        """Conserva la cabecera elegida sin exigir una imagen independiente."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "cabecera.odt"
            _new_report("Cabecera personalizada", "Proyecto", ReportSettings()).write(template)
            output = root / "Maestro.odm"
            write_project_master(
                template, output, fields={}, index_entries=[], traceability=[],
                links=[], folder=root,
            )
            with ZipFile(output) as archive:
                styles = ET.fromstring(archive.read("styles.xml"))
                self.assertIn("Cabecera personalizada", "".join(styles.itertext()))
                self.assertNotIn("Pictures/ProjectLogo_estructura_documental.jpg", archive.namelist())
            with self.assertRaises(FileNotFoundError):
                write_project_master(
                    root / "inexistente.odt", output, fields={}, index_entries=[], traceability=[],
                    links=[], folder=root,
                )

    def test_master_links_resolve_all_documents_after_relocation(self) -> None:
        """Los subdocumentos y el índice apuntan a la entrega incluso al trasladarla."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Proyecto # % á"
            root.mkdir()
            with patch("budget_qt_window.user_data_directory", return_value=root):
                window = BudgetMainWindow()
                try:
                    project = root / "proyecto.json"
                    self.assertTrue(window._write_project_file(project))
                    plan_pdf = root / "plano # %.pdf"
                    _write_test_pdf(plan_pdf)
                    plan_odt = root / "plano á.odt"
                    _new_report("Plano", "Proyecto", ReportSettings()).write(plan_odt)
                    master_template = root / "plantilla.odt"
                    master_source = _new_report("Carátula", "Proyecto", ReportSettings())
                    master_source.footer = "Pie de plantilla"
                    master_source.write(master_template)
                    window.report_settings.master_template_path = str(master_template)
                    master, _ = generate_project_package(
                        project, window, "Maestro.odm",
                        [
                            {"kind": "template", "number": "1", "title": "Cálculo # %", "outline": ["Datos"]},
                            {"kind": "documentation", "number": "2", "title": "Trámites"},
                        ],
                        [
                            {"title": "Plano PDF", "file": str(plan_pdf)},
                            {"title": "Plano ODT", "file": str(plan_odt)},
                            {"title": "Plano sin archivo", "file": ""},
                        ],
                        memory_documents=[{"title": "Memoria", "outline": ["Ámbito"]}],
                        include_pptp=True, include_budget=True,
                    )
                    receipt = json.loads(receipt_path(project).read_text(encoding="utf-8"))
                    document_paths = [Path(path).relative_to(TECHNICAL_DOCUMENTS_FOLDER)
                                      for path in receipt["documentos"]]
                    plan_attachments = [
                        Path(path).relative_to(TECHNICAL_DOCUMENTS_FOLDER)
                        for path in receipt["archivos_plano"]
                    ]
                    plan_pdf_paths = [
                        Path(path).relative_to(TECHNICAL_DOCUMENTS_FOLDER)
                        for path in receipt["pdf_planos"]
                    ]
                    plan_paths = plan_attachments + plan_pdf_paths
                    self.assertCountEqual(
                        document_paths,
                        [path.relative_to(master.parent) for path in master.parent.rglob("*.odt")
                         if path.relative_to(master.parent) not in plan_paths],
                    )
                    self.assertEqual(len(plan_attachments), 2)
                    self.assertEqual(len(plan_pdf_paths), 3)
                    with ZipFile(master) as archive:
                        master_content = ET.fromstring(archive.read("content.xml"))
                    budget_index_labels = []
                    master_body = master_content.find(
                        f"{_tag('office:body')}/{_tag('office:text')}",
                    )
                    for entry in master_body:
                        if entry.tag == _tag("text:section"):
                            break
                        link = entry.find(_tag("text:a"))
                        if link is not None and unquote(
                            link.get(_tag("xlink:href"), ""),
                        ).startswith(f"../{DOCUMENT_FOLDERS[3]}/"):
                            budget_index_labels.append("".join(link.itertext()))
                    from budget_reports import REPORT_NAMES

                    self.assertCountEqual(
                        budget_index_labels,
                        [
                            "DOCUMENTO Nº 4. PRESUPUESTO.",
                            *(report.upper() for report in REPORT_NAMES),
                        ],
                    )
                    relocated = Path(directory) / "Traslado # % á"
                    shutil.copytree(master.parent, relocated)
                    for folder in (master.parent, relocated):
                        with self.subTest(folder=folder), ZipFile(folder / master.name) as archive:
                            content = ET.fromstring(archive.read("content.xml"))
                            section_hrefs = [
                                node.attrib[_tag("xlink:href")]
                                for node in content.iter(_tag("text:section-source"))
                            ]
                            index_hrefs = [
                                node.attrib[_tag("xlink:href")]
                                for node in content.iter(_tag("text:a"))
                                if node.attrib[_tag("xlink:href")].startswith("../")
                            ]
                            base = (folder / master.name).as_uri() + "/"
                            self.assertEqual(
                                [urljoin(base, href) for href in section_hrefs],
                                [(folder / path).as_uri() for path in document_paths
                                 if not path.name.startswith("ÍNDICE DEL DOCUMENTO")
                                 and path.name != "Planos.odt"],
                            )
                            self.assertEqual(
                                {urljoin(base, href) for href in index_hrefs},
                                {(folder / path).as_uri()
                                 for path in document_paths + plan_pdf_paths},
                            )
                            self.assertTrue(all((folder / path).is_file()
                                                for path in document_paths + plan_paths))
                            styles = ET.fromstring(archive.read("styles.xml"))
                            annex_page = next(
                                page for page in styles.iter(_tag("style:master-page"))
                                if page.get(_tag("style:name")) == "ProjectDocumentPage2"
                            )
                            self.assertIn(
                                "ANEJO Nº 1 - CÁLCULO # %",
                                "".join(annex_page.find(_tag("style:footer")).itertext()),
                            )
                finally:
                    window.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_tool_annex_is_renumbered_and_linked_in_master(self) -> None:
        """Crea un anejo base vacío y lo enlaza al maestro con su número actualizado."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                window.project_title = "Proyecto de prueba"
                window.report_settings.expediente = "GEX42"
                window.report_settings.organization = "Ayuntamiento de prueba"
                window.report_settings.role = "Infraestructuras"
                window.report_settings.service = "Servicio de Infraestructuras"
                window.report_settings.author = "Ana"
                custom_template = Path(directory) / "plantilla_personalizada.odt"
                cover = _new_report("{{logo}}", "Proyecto", ReportSettings())
                cover.footer = "Pie de plantilla"
                cover.table([], [["{{entidad}}"]])
                cover_cell = next(cover.body[-1].iter(_tag("table:table-cell")))
                ET.SubElement(cover_cell, _tag("text:p")).text = "{{servicio}}"
                for field in ("{{título}}", "{{expediente}}", "{{autores}}"):
                    cover.paragraph(field)
                cover.write(custom_template)
                custom_logo = Path(directory) / "logo_personalizado.jpg"
                from PIL import Image

                Image.new("RGB", (2, 2), "white").save(custom_logo, format="JPEG")
                window.report_settings.master_template_path = str(custom_template)
                window.report_settings.master_logo_path = str(custom_logo)
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))

                master, skipped = generate_project_package(
                    project, window, "Maestro de prueba.odm",
                    [{
                        "kind": "tool", "tool": "rcd", "number": "18",
                        "title": "Gestión de residuos",
                    }],
                    [],
                )

                self.assertEqual(skipped, 0)
                docs = Path(directory) / TECHNICAL_DOCUMENTS_FOLDER
                self.assertEqual(master, docs / "Maestro de prueba.odm")
                self.assertIsNotNone(generated_at(project))
                self.assertEqual(
                    {path.name for path in docs.iterdir()},
                    {*DOCUMENT_FOLDERS, master.name},
                )
                annex = docs / DOCUMENT_FOLDERS[0] / "ANEJO 01 - Gestión de residuos.odt"
                with ZipFile(annex) as document:
                    content = ET.fromstring(document.read("content.xml"))
                    self.assertIn("ANEJO Nº 1: GESTIÓN DE RESIDUOS", "".join(content.itertext()))
                    self.assertFalse(any(content.iter(_tag("table:table"))))

                with ZipFile(master) as document:
                    self.assertEqual(
                        document.read("mimetype"),
                        b"application/vnd.oasis.opendocument.text-master",
                    )
                    content_xml = document.read("content.xml")
                    content = ET.fromstring(content_xml)
                    visible = "".join(content.itertext())
                    self.assertIn("Proyecto de prueba", visible)
                    self.assertIn("GEX42", visible)
                    self.assertIn("Ayuntamiento de prueba", visible)
                    self.assertIn("Servicio de Infraestructuras", visible)
                    self.assertIn("Ana", visible)
                    cover_cell = next(
                        cell for cell in content.iter(_tag("table:table-cell"))
                        if "".join(cell.itertext()).startswith("Ayuntamiento de prueba")
                    )
                    self.assertEqual(
                        [
                            "".join(paragraph.itertext())
                            for paragraph in cover_cell.findall(_tag("text:p"))
                        ][:2],
                        ["Ayuntamiento de prueba", "Servicio de Infraestructuras"],
                    )
                    self.assertIn("ÍNDICE", visible)
                    for heading in (
                        "DOCUMENTO Nº 1. MEMORIA Y ANEJOS.",
                        "MEMORIA DESCRIPTIVA Y JUSTIFICATIVA.",
                        "DOCUMENTO Nº 2. PLANOS.",
                        "DOCUMENTO Nº 3. PLIEGO DE PRESCRIPCIONES TÉCNICAS PARTICULARES.",
                        "DOCUMENTO Nº 4. PRESUPUESTO.",
                    ):
                        self.assertIn(heading, visible)
                    self.assertIn("ANEJO Nº 1. GESTIÓN DE RESIDUOS", visible)
                    self.assertIn("DOC01-A01", visible)
                    self.assertNotIn("REPORTAJE FOTOGRÁFICO", visible)
                    memory_index = next(
                        paragraph for paragraph in content.iter(_tag("text:p"))
                        if "".join(paragraph.itertext())
                        == "MEMORIA DESCRIPTIVA Y JUSTIFICATIVA."
                    )
                    self.assertIsNone(memory_index.find(_tag("text:tab")))
                    annex_index = next(
                        paragraph for paragraph in content.iter(_tag("text:p"))
                        if "ANEJO Nº 1. GESTIÓN DE RESIDUOS" in "".join(paragraph.itertext())
                    )
                    self.assertEqual(annex_index.get(_tag("text:style-name")), "PPTPContents2")
                    self.assertIsNotNone(annex_index.find(_tag("text:tab")))
                    annex_link = annex_index.find(_tag("text:a"))
                    annex_spans = annex_link.findall(_tag("text:span"))
                    self.assertEqual(
                        [span.text for span in annex_spans],
                        ["ANEJO Nº 1. ", "GESTIÓN DE RESIDUOS"],
                    )
                    generated_styles = {
                        style.get(_tag("style:name")): style
                        for root in (content, ET.fromstring(document.read("styles.xml")))
                        for style in root.iter(_tag("style:style"))
                    }
                    self.assertEqual(
                        generated_styles[annex_spans[0].get(_tag("text:style-name"))]
                        .find(_tag("style:text-properties"))
                        .get(_tag("fo:font-weight")),
                        "normal",
                    )
                    self.assertEqual(
                        generated_styles[annex_spans[1].get(_tag("text:style-name"))]
                        .find(_tag("style:text-properties"))
                        .get(_tag("fo:font-weight")),
                        "bold",
                    )
                    self.assertNotIn("{{", content_xml.decode("utf-8"))
                    styles_xml = document.read("styles.xml")
                    self.assertNotIn("{{", styles_xml.decode("utf-8"))
                    self.assertNotIn("GEX2026/36718", styles_xml.decode("utf-8"))
                    traceability = next(
                        table for table in content.iter(_tag("table:table"))
                        if (
                            "CÓDIGO" in "".join(table.itertext())
                            and "DOCUMENTO" in "".join(table.itertext())
                        )
                    )
                    trace_rows = traceability.findall(_tag("table:table-row"))
                    header = traceability.find(_tag("table:table-header-rows"))
                    self.assertIsNotNone(header)
                    header_cells = header.findall(f".//{_tag('table:table-cell')}")
                    self.assertEqual(
                        ["".join(cell.itertext()) for cell in header_cells],
                        [
                            "CÓDIGO", "DOCUMENTO", "FECHA EDICIÓN",
                            "EDITADO", "FECHA COMPROBACIÓN", "VALIDADO",
                        ],
                    )
                    columns = traceability.findall(_tag("table:table-column"))
                    self.assertEqual(sum(
                        int(column.get(_tag("table:number-columns-repeated"), "1"))
                        for column in columns
                    ), 6)
                    self.assertTrue(all(
                        cell.get(_tag("table:style-name")) == "TraceabilityHeaderCell"
                        for cell in header_cells
                    ))
                    self.assertEqual(len(trace_rows), 2)
                    first_row = trace_rows[0].findall(_tag("table:table-cell"))
                    second_row = trace_rows[1].findall(_tag("table:table-cell"))
                    self.assertEqual(len(first_row), 6)
                    self.assertEqual(len(second_row), 6)
                    self.assertEqual(
                        ["".join(cell.itertext()) for cell in first_row],
                        ["MAESTRO", "MAESTRO DE PRUEBA.ODM", "", "Ana", "", ""],
                    )
                    self.assertEqual(
                        ["".join(cell.itertext()) for cell in second_row],
                        ["DOC01-A01", "ANEJO Nº 1 - GESTIÓN DE RESIDUOS", "", "Ana", "", ""],
                    )
                    for index, row in enumerate((first_row, second_row)):
                        self.assertEqual("".join(row[2].itertext()), "")
                        self.assertEqual("".join(row[3].itertext()), "Ana")
                        self.assertEqual("".join(row[4].itertext()), "")
                        self.assertEqual("".join(row[5].itertext()), "")
                        self.assertEqual(
                            row[0].get(_tag("table:style-name")),
                            "TraceabilityBlueCell" if index == 0 else "TraceabilityWhiteCell",
                        )
                    references = [
                        unquote(node.attrib[_tag("xlink:href")])
                        for node in content.iter(_tag("text:section-source"))
                    ]
                    self.assertEqual(references, [
                        "../DOC01 - MEMORIA Y ANEJOS/"
                        "ANEJO 01 - Gestión de residuos.odt",
                    ])
                    body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
                    self.assertIsNotNone(body)
                    linked_sections = [
                        child for child in body
                        if child.tag == _tag("text:section")
                        and child.get(_tag("text:name"), "").startswith("Documento vinculado ")
                    ]
                    self.assertEqual(len(linked_sections), 1)
                    previous = list(body)[list(body).index(linked_sections[0]) - 1]
                    self.assertEqual(
                        previous.get(_tag("text:style-name")),
                        "ProjectDocumentPageBreak1",
                    )
                    page_break_style = next(
                        style for style in content.iter(_tag("style:style"))
                        if style.get(_tag("style:name")) == "ProjectDocumentPageBreak1"
                    )
                    self.assertEqual(
                        page_break_style.find(_tag("style:paragraph-properties")).get(
                            _tag("fo:break-before"),
                        ),
                        "page",
                    )
                    self.assertEqual(
                        page_break_style.get(_tag("style:master-page-name")),
                        "ProjectDocumentPage1",
                    )
                    index_link = next(
                        node for node in content.iter(_tag("text:a"))
                        if "ANEJO Nº 1. GESTIÓN DE RESIDUOS" in "".join(node.itertext())
                    )
                    self.assertEqual(
                        unquote(index_link.get(_tag("xlink:href"), "")),
                        "../DOC01 - MEMORIA Y ANEJOS/"
                        "ANEJO 01 - Gestión de residuos.odt",
                    )
                    styles = ET.fromstring(document.read("styles.xml"))
                    self.assertIsNotNone(styles.find(f".//{_tag('text:page-number')}"))
                    document_page = next(
                        page for page in styles.iter(_tag("style:master-page"))
                        if page.get(_tag("style:name")) == "ProjectDocumentPage1"
                    )
                    footer = document_page.find(_tag("style:footer"))
                    self.assertIsNotNone(footer)
                    self.assertIn(
                        "ANEJO Nº 1 - GESTIÓN DE RESIDUOS",
                        "".join(footer.itertext()),
                    )
                    traceability_page = next(
                        page for page in styles.iter(_tag("style:master-page"))
                        if page.get(_tag("style:name")) == "ProjectTraceabilityPage"
                    )
                    self.assertIn(
                        "HOJA DE TRAZABILIDAD",
                        "".join(traceability_page.find(_tag("style:footer")).itertext()),
                    )
                    header = traceability_page.find(_tag("style:header"))
                    logo_image = header.find(".//" + _tag("draw:image"))
                    self.assertIsNotNone(logo_image)
                    logo_resource = logo_image.get(_tag("xlink:href"))
                    self.assertEqual(
                        document.read(logo_resource),
                        custom_logo.read_bytes(),
                    )
                    index_page = next(
                        page for page in styles.iter(_tag("style:master-page"))
                        if page.get(_tag("style:name")) == "ProjectIndexPage"
                    )
                    self.assertIn(
                        "ÍNDICE GENERAL DEL PROYECTO",
                        "".join(index_page.find(_tag("style:footer")).itertext()),
                    )
                    for page in (traceability_page, index_page):
                        footer = page.find(_tag("style:footer"))
                        number = footer.find(".//" + _tag("text:page-number"))
                        parents = {child: parent for parent in footer.iter() for child in parent}
                        number_style = next(
                            node for node in styles.iter(_tag("style:style"))
                            if node.get(_tag("style:name")) == parents[number].get(_tag("text:style-name"))
                        )
                        self.assertEqual(
                            number_style.find(_tag("style:text-properties")).get(_tag("fo:font-weight")),
                            "bold",
                        )
                    self.assertEqual(
                        logo_resource,
                        "Pictures/ProjectLogo_estructura_documental.jpg",
                    )
                window.project_title = "Proyecto revisado"
                updated_master, _ = generate_project_package(
                    project, window, "Maestro de prueba.odm",
                    [{
                        "kind": "tool", "tool": "rcd", "number": "18",
                        "title": "Gestión de residuos revisada",
                    }],
                    [],
                )
                self.assertEqual(updated_master, master)
                self.assertTrue(master.is_file())
                self.assertFalse((
                    docs / DOCUMENT_FOLDERS[0] / "ANEJO 01 - Gestión de residuos.odt"
                ).exists())
                self.assertFalse((
                    Path(directory) / "Copias de seguridad estructura documental"
                ).exists())
                with ZipFile(updated_master) as new_master:
                    new_visible = "".join(ET.fromstring(
                        new_master.read("content.xml"),
                    ).itertext())
                    self.assertIn("Proyecto revisado", new_visible)
                self.assertTrue(
                    (docs / DOCUMENT_FOLDERS[0] / "ANEJO 01 - Gestión de residuos revisada.odt").is_file()
                )
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_master_annex_index_formats_number_regular_and_title_bold(self) -> None:
        """El índice del maestro muestra el número normal y el nombre en negrita."""
        from tools.redaccion.document_structure.office import _append_index_and_sections, _master_link

        with TemporaryDirectory() as directory:
            root = Path(directory)
            linked = Path("Documentos tecnicos") / DOCUMENT_FOLDERS[0] / "ANEJO 02 - Título.odt"
            target = root / linked
            target.parent.mkdir(parents=True)
            document = _new_report("Anejo", "Proyecto", ReportSettings())
            document.paragraph("Contenido")
            document.write(target)

            content = ET.Element(_tag("office:document-content"))
            automatic = ET.SubElement(content, _tag("office:automatic-styles"))
            body = ET.SubElement(content, _tag("office:body"))
            text = ET.SubElement(body, _tag("office:text"))
            ET.SubElement(text, _tag("text:p"), {
                _tag("text:style-name"): "ProjectIndexHeading",
            }).text = "ÍNDICE"
            _append_index_and_sections(
                content,
                [{
                    "text": "ANEJO Nº 2. Título",
                    "style": "P19",
                    "href": _master_link(linked),
                    "annex_number": "2",
                    "annex_title": "Título",
                }],
                [linked],
                root,
            )

            paragraph = next(
                node for node in text.findall(_tag("text:p"))
                if "ANEJO Nº" in "".join(node.itertext())
            )
            annex_link = paragraph.find(_tag("text:a"))
            self.assertIsNotNone(annex_link)
            if annex_link is None:
                self.fail("El enlace al anejo no se creó.")
            spans = annex_link.findall(_tag("text:span"))
            self.assertEqual([span.text for span in spans], ["ANEJO Nº 2. ", "Título"])
            styles = {
                style.get(_tag("style:name")): style
                for style in automatic.findall(_tag("style:style"))
            }
            weights = [
                styles[span.get(_tag("text:style-name"))]
                .find(_tag("style:text-properties"))
                .get(_tag("fo:font-weight"))
                for span in spans
            ]
            self.assertEqual(weights, ["normal", "bold"])

    def test_photographic_and_technical_annexes_use_current_project_data(self) -> None:
        """Genera ambos anejos y rellena solo los datos disponibles de la ficha."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            checklist = None
            try:
                window.project_title = "Proyecto de prueba"
                settings = window.report_settings
                settings.organization = "Ayuntamiento de prueba"
                settings.author = "Autora de prueba"
                settings.location = "Localidad de prueba"
                settings.service = "Servicio de obras"
                settings.expediente = "GEX123"
                window.pptp_state = {"variables": {"plazo_ejecucion": "6 meses"}}
                window.budget_items = [ProjectItem("U1", "C1", "ud", "Obra", 1, 100)]
                window.planning_state = {
                    "params": {"start": "2026-01-02", "holidays": [
                        {"date": "2026-01-05", "description": "Festivo ficticio"},
                    ]},
                    "activities": [{"chapter": "C1", "code": "U1", "manual_duration": 3}],
                }
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                checklist = DocumentStructureWindow(window)
                for title in ("Reportaje fotográfico", "Ficha técnica de la obra"):
                    items = checklist.tree.findItems(
                        title, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive, 0,
                    )
                    self.assertEqual(len(items), 1)
                    self.assertFalse(items[0].isDisabled())
                    items[0].setCheckState(0, Qt.CheckState.Checked)
                selected = checklist._selected_annexes()
                self.assertEqual([annex["kind"] for annex in selected], ["template", "technical_sheet"])
                generate_project_package(project, window, "Maestro.odm", selected, [])
                folder = Path(directory) / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[0]
                photo = folder / "ANEJO 01 - Reportaje fotográfico.odt"
                sheet = folder / "ANEJO 02 - Ficha técnica de la obra.odt"
                with ZipFile(photo) as document:
                    content = ET.fromstring(document.read("content.xml"))
                self.assertFalse(list(content.iter(_tag("table:table"))))
                self.assertFalse(list(content.iter(_tag("text:h"))))

                def sheet_rows():
                    """Lee las celdas editables de la ficha generada."""
                    with ZipFile(sheet) as document:
                        content = ET.fromstring(document.read("content.xml"))
                    table = next(
                        table for table in content.iter(_tag("table:table"))
                        if "FICHA TÉCNICA" in "".join(table.itertext())
                    )
                    return {
                        "".join(cells[0].itertext()): "".join(cells[1].itertext())
                        for row in table.findall(_tag("table:table-row"))
                        for cells in [row.findall(_tag("table:table-cell"))]
                    }

                rows = sheet_rows()
                self.assertEqual(rows["PROMOTOR"], "Ayuntamiento de prueba")
                self.assertEqual(rows["AUTORES DEL PROYECTO"], "Autora de prueba")
                self.assertEqual(rows["TÍTULO DEL PROYECTO"], "Proyecto de prueba")
                self.assertEqual(rows["LOCALIZACIÓN"], "Localidad de prueba")
                self.assertEqual(rows["DURACIÓN ESTIMADA DE LAS OBRAS"], "6 días naturales")
                self.assertEqual(rows["EXPEDIENTE"], "GEX123")
                self.assertEqual(rows["SERVICIO"], "Servicio de obras")
                self.assertEqual(rows["PRESUPUESTO DE EJECUCIÓN MATERIAL"], "100,00 €")
                self.assertEqual(rows["PRESUPUESTO BASE DE LICITACIÓN (IVA INCLUIDO)"], "143,99 €")
                self.assertNotIn("FECHA DE GENERACIÓN / ACTUALIZACIÓN", rows)
                for label in ("FECHA REDACCIÓN", "ÁMBITO", "CARACTERÍSTICAS", "MOTIVACIÓN"):
                    self.assertEqual(rows[label], "")

                settings.organization = "Entidad actualizada"
                settings.show_author = False
                window.pptp_state["variables"]["plazo_ejecucion"] = "9 meses"
                window.planning_state = {}
                window.budget_items = []
                generate_project_package(project, window, "Maestro.odm", selected, [])
                rows = sheet_rows()
                self.assertEqual(rows["PROMOTOR"], "Entidad actualizada")
                self.assertEqual(rows["AUTORES DEL PROYECTO"], "")
                self.assertEqual(rows["DURACIÓN ESTIMADA DE LAS OBRAS"], "9 meses")
                self.assertEqual(rows["PRESUPUESTO DE EJECUCIÓN MATERIAL"], "")
            finally:
                if checklist is not None:
                    checklist.close()
                window.close()

    def test_documentation_procedure_annex_contains_all_fields_in_a_blue_table(self) -> None:
        """Genera un anejo con una fila rellenable por documento o trámite."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            checklist = None
            try:
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                checklist = DocumentStructureWindow(window)
                items = checklist.tree.findItems(
                    "Documentación Complementaria y Tramitación Municipal",
                    Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive, 0,
                )
                self.assertEqual(len(items), 1)
                self.assertFalse(items[0].isDisabled())
                items[0].setCheckState(0, Qt.CheckState.Checked)
                selected_annexes = checklist._selected_annexes()
                self.assertEqual(selected_annexes[0]["kind"], "documentation")
                generate_project_package(
                    project, window, "Maestro.odm",
                    selected_annexes,
                    [],
                )
                annex = (
                    Path(directory) / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[0]
                    / "ANEJO 01 - Documentación Complementaria y Tramitación Municipal.odt"
                )
                with ZipFile(annex) as document:
                    content = ET.fromstring(document.read("content.xml"))
                table = next(
                    table for table in content.iter(_tag("table:table"))
                    if "DOCUMENTACIÓN / TRÁMITE" in "".join(table.itertext())
                )
                header = table.find(_tag("table:table-header-rows"))
                self.assertEqual(
                    [
                        "".join(cell.itertext())
                        for cell in header.findall(f".//{_tag('table:table-cell')}")
                    ],
                    ["DOCUMENTACIÓN / TRÁMITE", "ESTADO / REFERENCIA"],
                )
                rows = table.findall(_tag("table:table-row"))
                self.assertEqual(len(rows), len(DOCUMENTATION_PROCEDURE_FIELDS))
                for index, (row, field) in enumerate(
                    zip(rows, DOCUMENTATION_PROCEDURE_FIELDS, strict=True),
                ):
                    cells = row.findall(_tag("table:table-cell"))
                    self.assertEqual(
                        ["".join(cell.itertext()) for cell in cells],
                        [field, ""],
                    )
                    self.assertEqual(
                        [cell.get(_tag("table:style-name")) for cell in cells],
                        ["DocumentationAnnexBlueCell" if index % 2 == 0 else
                         "DocumentationAnnexWhiteCell"] * 2,
                    )
                self.assertTrue(all(
                    cell.get(_tag("table:style-name")) == "DocumentationAnnexHeaderCell"
                    for cell in header.iter(_tag("table:table-cell"))
                ))
            finally:
                if checklist is not None:
                    checklist.deleteLater()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_service_is_a_separate_persisted_report_setting(self) -> None:
        """Conserva el servicio como ajuste distinto de la entidad y el cargo."""
        from budget_reports import ReportSettings

        settings = ReportSettings.from_dict({
            "organization": "Entidad",
            "service": "Servicio",
            "role": "Cargo",
        })

        self.assertEqual(settings.organization, "Entidad")
        self.assertEqual(settings.service, "Servicio")
        self.assertEqual(settings.role, "Cargo")
        self.assertEqual(settings.to_dict()["service"], "Servicio")

    def test_regeneration_preserves_untracked_files(self) -> None:
        """No reemplaza archivos existentes que el registro no atribuye a la entrega."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                generate_project_package(
                    project, window, "Maestro.odm",
                    [{
                        "kind": "template", "number": "01", "title": "Base",
                        "outline": ["Sección"],
                    }],
                    [],
                )
                docs = Path(directory) / TECHNICAL_DOCUMENTS_FOLDER
                custom_file = docs / DOCUMENT_FOLDERS[0] / "ANEJO 01 - Manual.odt"
                custom_file.write_bytes(b"contenido manual")

                with self.assertRaisesRegex(FileExistsError, "archivo ajeno"):
                    generate_project_package(
                        project, window, "Maestro.odm",
                        [{
                            "kind": "template", "number": "02", "title": "Manual",
                            "outline": ["Otra sección"],
                        }],
                        [],
                    )

                self.assertEqual(custom_file.read_bytes(), b"contenido manual")
                self.assertTrue((docs / "Maestro.odm").is_file())
                self.assertFalse((
                    Path(directory) / "Copias de seguridad estructura documental"
                ).exists())
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_annexes_are_grouped_and_generated_ones_come_first(self) -> None:
        """Agrupa los anejos en 1.2 y prioriza sus dos fichas editables."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            app = BudgetMainWindow()
            window = DocumentStructureWindow(app)
            try:
                document = window.tree.topLevelItem(0)
                self.assertTrue(document.isExpanded())
                self.assertTrue(window._annexes)
                annex_group = next(
                    document.child(index) for index in range(document.childCount())
                    if document.child(index).text(0) == "1.2. Anejos a la Memoria"
                )
                self.assertFalse(annex_group.isDisabled())
                self.assertTrue(annex_group.isExpanded())
                self.assertEqual(
                    [item.text(0) for item in window._annexes[:2]],
                    ["Reportaje fotográfico", "Ficha técnica de la obra"],
                )
                for annex in window._annexes:
                    with self.subTest(annex=annex.text(0)):
                        self.assertIs(annex.parent(), annex_group)
                        self.assertEqual(annex.childCount(), 0)
                        self.assertFalse(annex.isHidden())

                self.assertNotIn(
                    "Redes de Servicios Urbanos",
                    [annex_group.child(index).text(0) for index in range(annex_group.childCount())],
                )
                self.assertTrue(any(
                    item.text(0) == "Abastecimiento de agua potable y red contra incendios"
                    for item in window._annexes
                ))
                self.assertEqual(window.tree.topLevelItem(2).childCount(), 0)
                self.assertIs(window._budget_summary_item.parent(), document.child(0))
                from budget_reports import REPORT_NAMES

                self.assertEqual(
                    [item.text(0) for item in window._budget_reports], list(REPORT_NAMES),
                )
                self.assertTrue(all(
                    not item.isDisabled()
                    and item.flags() & Qt.ItemFlag.ItemIsUserCheckable
                    for item in window._budget_reports
                ))
            finally:
                window.deleteLater()
                app.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_document_names_display_in_uppercase_without_changing_saved_text(self) -> None:
        """Muestra todos los nombres en mayúsculas y conserva los títulos editados."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            app = BudgetMainWindow()
            window = DocumentStructureWindow(app)
            try:
                pending = [window.tree.topLevelItem(index)
                           for index in range(window.tree.topLevelItemCount())]
                while pending:
                    item = pending.pop()
                    self.assertEqual(item.font(0).capitalization(), QFont.Capitalization.AllUppercase)
                    pending.extend(item.child(index) for index in range(item.childCount()))
                annex = window._annexes[0]
                annex.setText(0, "Fotografías revisadas")
                annex.setCheckState(0, Qt.CheckState.Checked)
                self.assertEqual(window._selected_annexes()[0]["title"], "Fotografías revisadas")
                metrics = QFontMetrics(annex.font(0))
                self.assertEqual(
                    metrics.horizontalAdvance(annex.text(0)),
                    metrics.horizontalAdvance("FOTOGRAFÍAS REVISADAS"),
                )
            finally:
                window.deleteLater()
                app.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_generated_structure_selection_is_saved_and_restored(self) -> None:
        """Guarda la estructura generada y restaura sus marcas y nombres al reabrir."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            destination = root / "entrega"
            destination.mkdir()
            plan_file = root / "plano.pdf"
            _write_test_pdf(plan_file)
            app = BudgetMainWindow()
            dialogs = []
            try:
                project = root / "proyecto.json"
                self.assertTrue(app._write_project_file(project))
                dialog = DocumentStructureWindow(app)
                dialogs.append(dialog)
                self.assertTrue(dialog._pending_macros_checkbox.isChecked())
                dialog._pending_macros_checkbox.setChecked(False)

                annex = next(
                    item for item in dialog._annexes
                    if item.text(0) == "Cartografía y Topografía"
                )
                annex.setText(0, "Cartografía actualizada")
                annex.setCheckState(0, Qt.CheckState.Checked)
                memory = dialog._memory_documents[0]
                memory.setText(0, "Antecedentes revisados")
                memory.setCheckState(0, Qt.CheckState.Checked)
                plan = dialog._plans[3]
                plan.setText(0, "Plano de trazado revisado")
                plan.setData(0, FILE_ROLE, str(plan_file))
                plan.setText(2, plan_file.name)
                plan.setCheckState(0, Qt.CheckState.Checked)
                dialog._pptp_item.setCheckState(0, Qt.CheckState.Checked)
                dialog._budget_reports[0].setCheckState(0, Qt.CheckState.Checked)
                dialog._budget_summary_item.setCheckState(0, Qt.CheckState.Checked)
                dialog.master_name.setText("Maestro guardado.odm")
                self.assertEqual(
                    dialog._budget_item.checkState(0), Qt.CheckState.PartiallyChecked,
                )

                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=str(destination)),
                    patch.object(QMessageBox, "exec", return_value=0),
                    patch.object(QMessageBox, "critical") as failure,
                ):
                    dialog._copy_button.click()
                failure.assert_not_called()

                saved = generated_selection(project)
                self.assertIsNotNone(saved)
                self.assertEqual(saved["nombre_maestro"], "Maestro guardado.odm")
                self.assertFalse(saved["macros_pendientes"])
                self.assertEqual(saved["planos"][0]["numero"], 4)
                self.assertTrue(saved["resumen_presupuesto"])
                self.assertFalse(saved["presupuesto"])
                self.assertEqual(saved["informes_presupuesto"], ["Mediciones"])
                self.assertTrue((
                    destination / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[3]
                    / "Mediciones.odt"
                ).is_file())
                summary_file = (
                    destination / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[3]
                    / "Presupuesto resumen.odt"
                )
                self.assertTrue(summary_file.is_file())
                master_file = (
                    destination / TECHNICAL_DOCUMENTS_FOLDER / "Maestro guardado.odm"
                )
                with ZipFile(master_file) as archive:
                    master_content = ET.fromstring(archive.read("content.xml"))
                    self.assertFalse(any(name.startswith("Basic/GestorPendientes/")
                                         for name in archive.namelist()))
                summary_entry = next(
                    paragraph for paragraph in master_content.iter(_tag("text:p"))
                    if "RESUMEN DEL PRESUPUESTO." in "".join(paragraph.itertext())
                )
                summary_link = summary_entry.find(".//" + _tag("text:a"))
                self.assertIsNotNone(summary_link)
                self.assertEqual(
                    unquote(summary_link.get(_tag("xlink:href"))),
                    f"../{DOCUMENT_FOLDERS[3]}/Presupuesto resumen.odt",
                )

                reopened = DocumentStructureWindow(app)
                dialogs.append(reopened)
                self.assertEqual(reopened.master_name.text(), "Maestro guardado.odm")
                self.assertFalse(reopened._pending_macros_checkbox.isChecked())
                self.assertEqual(reopened._selected_annexes()[0]["title"], "Cartografía actualizada")
                self.assertEqual(
                    reopened._selected_memory_documents()[0]["title"], "Antecedentes revisados",
                )
                self.assertEqual(
                    reopened._selected_plans(),
                    [{"title": "Plano de trazado revisado", "file": str(plan_file)}],
                )
                self.assertEqual(reopened._pptp_item.checkState(0), Qt.CheckState.Checked)
                self.assertEqual(
                    reopened._budget_item.checkState(0), Qt.CheckState.PartiallyChecked,
                )
                self.assertEqual(
                    reopened._selected_budget_reports(), ["Mediciones"],
                )
                self.assertEqual(
                    reopened._budget_summary_item.checkState(0), Qt.CheckState.Checked,
                )
                reopened._pending_macros_checkbox.setChecked(True)
                with (
                    patch.object(QFileDialog, "getExistingDirectory", return_value=str(destination)),
                    patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Yes),
                    patch.object(QMessageBox, "exec", return_value=0),
                    patch.object(QMessageBox, "critical") as failure,
                ):
                    reopened._copy_button.click()
                failure.assert_not_called()
                self.assertTrue(generated_selection(project)["macros_pendientes"])
                with ZipFile(master_file) as archive:
                    self.assertIn("Basic/GestorPendientes/Main.xml", archive.namelist())
                reopened_again = DocumentStructureWindow(app)
                dialogs.append(reopened_again)
                self.assertTrue(reopened_again._pending_macros_checkbox.isChecked())
            finally:
                for dialog in dialogs:
                    dialog.deleteLater()
                app.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_legacy_and_invalid_pending_macro_selection(self) -> None:
        """Las selecciones antiguas conservan el valor predeterminado y se validan las nuevas."""
        selection = {
            "nombre_maestro": "Maestro.odm", "anejos": [], "memoria": [], "planos": [],
            "pptp": False, "presupuesto": False,
        }
        self.assertTrue(_validate_saved_selection(selection)["macros_pendientes"])
        selection["macros_pendientes"] = "false"
        with self.assertRaisesRegex(ValueError, "opción de macros"):
            _validate_saved_selection(selection)

    def test_plan_file_association_from_checklist(self) -> None:
        """Permite asociar un plano y genera la entrega en la raíz del proyecto."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                tools = next(
                    action.menu() for action in window.menuBar().actions()
                    if action.text() == "Redacción"
                )
                tools.actions()[0].trigger()
                dialog = window.findChild(DocumentStructureWindow)
                self.assertIsNotNone(dialog)
                memory_item = dialog._memory_documents[0]
                self.assertFalse(memory_item.isDisabled())
                self.assertGreaterEqual(memory_item.sizeHint(0).height(), 52)
                catalog_annex = next(
                    item for item in dialog._annexes
                    if item.text(0) == "Cartografía y Topografía"
                )
                self.assertFalse(catalog_annex.isDisabled())
                catalog_annex.setCheckState(0, Qt.CheckState.Checked)
                selected_catalog_annex = dialog._selected_annexes()[0]
                self.assertEqual(selected_catalog_annex["kind"], "template")
                self.assertEqual(
                    selected_catalog_annex["outline"],
                    ["Sistema de referencia y fuentes", "Levantamiento y validación"],
                )
                catalog_annex.setCheckState(0, Qt.CheckState.Unchecked)
                annex = next(
                    item for item in dialog._annexes
                    if item.text(0) == "Justificación de precios"
                )
                self.assertTrue(annex.flags() & Qt.ItemFlag.ItemIsEditable)
                annex.setText(0, "Justificación de precios ajustada")
                annex.setCheckState(0, Qt.CheckState.Checked)
                self.assertEqual(
                    dialog._selected_annexes()[0]["title"],
                    "Justificación de precios ajustada",
                )
                annex.setCheckState(0, Qt.CheckState.Unchecked)
                plan = dialog.tree.topLevelItem(1).child(0)
                plan.setCheckState(0, Qt.CheckState.Checked)
                self.assertTrue(dialog._copy_button.isEnabled())
                source = Path(directory) / "plano.pdf"
                _write_test_pdf(source)
                dialog.tree.setCurrentItem(plan)
                with patch.object(
                    QFileDialog, "getOpenFileName", return_value=(str(source), "PDF"),
                ):
                    dialog._plan_file_button.click()
                dialog.master_name.setText("Maestro con plano.odm")
                displayed_dialogs = []

                def capture_dialog(message_box):
                    """Captura el aviso de generación sin mostrar una ventana modal."""
                    displayed_dialogs.append(message_box)
                    return 0

                with (
                    patch.object(QMessageBox, "exec", new=capture_dialog),
                    patch.object(QMessageBox, "critical") as failure,
                    patch.object(QFileDialog, "getExistingDirectory", return_value=directory),
                ):
                    dialog._copy_button.click()
                    failure.assert_not_called()
                    self.assertEqual(len(displayed_dialogs), 1)
                    message_box = displayed_dialogs[0]
                    self.assertEqual(message_box.text(), str(
                        Path(directory) / TECHNICAL_DOCUMENTS_FOLDER,
                    ))
                    self.assertEqual(message_box.informativeText(), "")
                    self.assertEqual(
                        [button.text() for button in message_box.buttons()],
                        ["Aceptar"],
                    )

                root = Path(directory)
                docs = root / TECHNICAL_DOCUMENTS_FOLDER
                self.assertTrue((docs / "Maestro con plano.odm").is_file())
                self.assertEqual(
                    {path.name for path in docs.iterdir()},
                    {*DOCUMENT_FOLDERS, "Maestro con plano.odm"},
                )
                plan_pdf = next((docs / DOCUMENT_FOLDERS[1]).glob("PLANO 01 - *.pdf"))
                self.assertEqual(plan_pdf.name, "PLANO 01 - SITUACIÓN Y EMPLAZAMIENTO.pdf")
                plan_folder = docs / DOCUMENT_FOLDERS[1] / "PLANOS"
                self.assertEqual((plan_folder / source.name).read_bytes(), source.read_bytes())
                self.assertFalse(list(plan_folder.glob("*.odt")))
                self.assertTrue(dialog._copy_button.isEnabled())
                with ZipFile(docs / "Maestro con plano.odm") as master:
                    content = ET.fromstring(master.read("content.xml"))
                    traceability = next(
                        table for table in content.iter(_tag("table:table"))
                        if table.get(_tag("table:name")) == "ProjectTraceabilityTable"
                    )
                    plan_row = next(
                        row for row in traceability.findall(_tag("table:table-row"))
                        if "".join(row[0].itertext()) == "DOC02-P01"
                    )
                    plan_link = plan_row[1].find(".//" + _tag("text:a"))
                    self.assertEqual(
                        "".join(plan_row[1].itertext()),
                        "PLANO Nº 01 - SITUACIÓN Y EMPLAZAMIENTO — PLANO.PDF",
                    )
                    self.assertEqual(
                        unquote(plan_link.get(_tag("xlink:href"))),
                        f"../{DOCUMENT_FOLDERS[1]}/{plan_pdf.name}",
                    )
                    links = [
                        unquote(node.attrib[_tag("xlink:href")])
                        for node in content.iter(_tag("text:a"))
                    ]
                    self.assertTrue(any(
                        link.endswith(f"/{plan_pdf.name}") for link in links
                    ))
                    plan_entry = next(
                        node for node in content.iter(_tag("text:a"))
                        if unquote(node.get(_tag("xlink:href"), "")).endswith(f"/{plan_pdf.name}")
                        and "".join(node.itertext()).startswith("PLANO Nº 01.")
                    )
                    self.assertEqual(
                        "".join(plan_entry.itertext()), "PLANO Nº 01. SITUACIÓN Y EMPLAZAMIENTO",
                    )
                with (
                    patch.object(
                        QMessageBox, "warning",
                        return_value=QMessageBox.StandardButton.No,
                    ) as replacement_warning,
                    patch.object(QMessageBox, "critical") as failure,
                    patch.object(QFileDialog, "getExistingDirectory", return_value=directory),
                ):
                    dialog._copy_button.click()
                    replacement_warning.assert_called_once()
                    self.assertIn(
                        "se reemplazarán",
                        replacement_warning.call_args.args[2],
                    )
                    failure.assert_not_called()
                self.assertFalse((
                    root / "Copias de seguridad estructura documental"
                ).exists())
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_plan_attachments_share_folder_without_overwriting_other_files(self) -> None:
        """Conserva archivos ajenos y distingue adjuntos con nombres repetidos."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            first = root / "uno"
            second = root / "dos"
            first.mkdir()
            second.mkdir()
            (first / "plano.dwg").write_bytes(b"primero")
            (second / "PLANO.dwg").write_bytes(b"segundo")
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            plans = [
                {"title": "Primero", "file": str(first / "plano.dwg")},
                {"title": "Segundo", "file": str(second / "PLANO.dwg")},
            ]
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [], plans, include_budget=True,
            )
            shared = master.parent / DOCUMENT_FOLDERS[1] / "PLANOS"
            self.assertEqual((shared / "plano.dwg").read_bytes(), b"primero")
            self.assertEqual((shared / "PLANO (2).dwg").read_bytes(), b"segundo")
            foreign = shared / "personal.dwg"
            foreign.write_bytes(b"ajeno")
            self.assertTrue((master.parent / DOCUMENT_FOLDERS[3] / "PRESUPUESTO").is_dir())
            generate_project_package(project, app, "Maestro.odm", [], plans, include_budget=True)
            self.assertEqual(foreign.read_bytes(), b"ajeno")

    def test_pptp_and_budget_are_created_as_empty_base_documents(self) -> None:
        """Crea los ODT base sin requerir ni exportar datos de las herramientas."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                generate_project_package(
                    project, window, "Maestro.odm", [], [],
                    include_pptp=True, include_budget=True,
                )

                documents = Path(directory) / TECHNICAL_DOCUMENTS_FOLDER
                base_files = [
                    documents / DOCUMENT_FOLDERS[2] / "PPTP.odt",
                    *((documents / DOCUMENT_FOLDERS[3]).glob("*.odt")),
                ]
                self.assertGreater(len(base_files), 1)
                for base_file in base_files:
                    self.assertTrue(base_file.is_file())
                    with ZipFile(base_file) as archive:
                        content = ET.fromstring(archive.read("content.xml"))
                        self.assertFalse(any(content.iter(_tag("table:table"))))
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_linked_plan_pdfs_update_in_libreoffice(self) -> None:
        """Cada página conserva el vínculo y refleja cambios en el PDF externo."""
        program = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "LibreOffice" / "program"
        executable = program / "python.exe"
        if not executable.is_file():
            self.skipTest("La prueba UNO requiere el Python incluido en LibreOffice.")
        from PIL import Image
        from io import BytesIO
        from reportlab.pdfgen.canvas import Canvas

        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            project.touch()
            app = SimpleNamespace(
                report_settings=ReportSettings(), budget_items=[], planning_state={},
                pptp_state={}, _project_title=lambda: "Proyecto",
            )
            master, _ = generate_project_package(
                project, app, "Maestro.odm", [],
                [{"title": "Situación"}, {"title": "Emplazamiento"}],
            )
            pdfs = [
                master.parent / DOCUMENT_FOLDERS[1] / "PLANO 01 - SITUACIÓN.pdf",
                master.parent / DOCUMENT_FOLDERS[1] / "PLANO 02 - EMPLAZAMIENTO.pdf",
            ]
            replacement = root / "modificado.pdf"
            for path, color in zip([*pdfs, replacement], [(1, 0, 0), (0, 1, 0), (0, 0, 1)]):
                canvas = Canvas(str(path))
                canvas.setFillColorRGB(*color)
                canvas.rect(0, 0, 500, 700, fill=1)
                canvas.showPage()
                canvas.save()
            result = subprocess.run(
                [str(executable), str(Path(__file__).with_name("_libreoffice_plan_check.py")),
                 str(master), str(replacement), str(pdfs[0])],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for phase, expected_color in ((1, (255, 0, 0)), (2, (0, 0, 255))):
                from pypdf import PdfReader

                pages = PdfReader(master.parent / f"plans-check-{phase}.pdf").pages
                for number, name in ((1, "SITUACIÓN"), (2, "EMPLAZAMIENTO")):
                    plan_pages = [
                        page for page in pages
                        if f"PLANO Nº {number:02}. {name}" in page.extract_text().splitlines()
                        and page.get("/Resources", {}).get("/XObject")
                    ]
                    self.assertEqual(len(plan_pages), 1, [p.extract_text()[:250] for p in plan_pages])
                with ZipFile(master.parent / f"plans-check-{phase}.odm") as archive:
                    content = ET.fromstring(archive.read("content.xml"))
                    frames = {
                        frame.get(_tag("draw:name")): frame
                        for frame in content.iter(_tag("draw:frame"))
                        if frame.get(_tag("draw:name"), "").startswith("ProjectPlan")
                    }
                    self.assertEqual(set(frames), {"ProjectPlan1", "ProjectPlan2"})
                    for number, color in ((1, expected_color), (2, (0, 255, 0))):
                        images = frames[f"ProjectPlan{number}"].findall(_tag("draw:image"))
                        href = images[0].get(_tag("xlink:href"))
                        self.assertEqual(
                            unquote(urljoin(master.as_uri() + "/", href)),
                            unquote(pdfs[number - 1].as_uri()),
                        )
                        preview = images[-1].get(_tag("xlink:href"))
                        image = Image.open(BytesIO(archive.read(preview))).convert("RGB")
                        self.assertEqual(image.getpixel((image.width // 2, image.height // 2)), color)

    def test_document_covers_follow_selection_and_master_order(self) -> None:
        """Las portadas seleccionadas tienen página propia y referencias correctas."""
        cases = (
            ("planos", {"plans": [{"title": "Situación"}]}, [2]),
            ("presupuesto", {"budget_reports": ["Mediciones"]}, [4]),
            ("precios", {"budget_reports": ["Cuadro de precios 1 y 2 por capítulos"]}, [4]),
            ("resumen", {"include_budget_summary": True}, [1, 4]),
            ("todos", {
                "memory_documents": [{"title": "Objeto", "outline": ["Alcance"]}],
                "plans": [{"title": "Situación"}],
                "include_pptp": True,
                "budget_reports": ["Mediciones"],
            }, [1, 2, 3, 4]),
        )
        with TemporaryDirectory() as directory:
            for name, options, expected in cases:
                with self.subTest(name=name):
                    root = Path(directory) / name
                    root.mkdir()
                    project = root / "proyecto.json"
                    project.touch()
                    app = SimpleNamespace(
                        report_settings=ReportSettings(), budget_items=[], planning_state={},
                        pptp_state={}, _project_title=lambda: "Proyecto",
                    )
                    plans = options.get("plans", [])
                    arguments = {key: value for key, value in options.items() if key != "plans"}
                    master, _ = generate_project_package(
                        project, app, "Maestro.odm", [], plans, **arguments,
                    )
                    with ZipFile(master) as archive:
                        content = ET.fromstring(archive.read("content.xml"))
                    body = content.find(f"{_tag('office:body')}/{_tag('office:text')}")
                    paragraphs = list(body)
                    index_numbers = [
                        int(node.get(_tag("text:style-name"))[-1])
                        for node in paragraphs
                        if node.get(_tag("text:style-name"), "").startswith("ProjectDocumentIndexTitle")
                    ]
                    self.assertEqual(index_numbers, [number for number in expected if number in (2, 4)])
                    if name == "precios":
                        index = next(
                            i for i, node in enumerate(paragraphs)
                            if node.get(_tag("text:style-name")) == "ProjectDocumentIndexTitle4"
                        )
                        self.assertEqual(
                            "".join(paragraphs[index + 1].find(_tag("text:a")).itertext()),
                            "CUADRO DE PRECIOS 1 Y 2 POR CAPÍTULOS",
                        )
                    covers = [
                        node for node in paragraphs
                        if node.get(_tag("text:style-name"), "").startswith("ProjectMajorCoverNumber")
                    ]
                    self.assertEqual([node.text for node in covers],
                                     [f"DOCUMENTO Nº {number}" for number in expected])
                    for number, cover in zip(expected, covers):
                        bookmark = cover.find(_tag("text:bookmark"))
                        ref_name = f"ProjectMajorDocumentStart{number}"
                        self.assertEqual(bookmark.get(_tag("text:name")), ref_name)
                        self.assertTrue(any(
                            ref.get(_tag("text:ref-name")) == ref_name
                            for ref in content.iter(_tag("text:bookmark-ref"))
                        ))
                        self.assertEqual(
                            paragraphs[paragraphs.index(cover) + 1].get(_tag("text:style-name")),
                            "ProjectMajorCoverTitle",
                        )
                    if name != "todos":
                        continue
                    sections = [
                        node for node in paragraphs if node.tag == _tag("text:section")
                        and node.get(_tag("text:name"), "").startswith("Documento vinculado ")
                    ]
                    self.assertEqual(len(sections), 3)
                    positions = [paragraphs.index(node) for node in covers]
                    section_positions = [paragraphs.index(node) for node in sections]
                    self.assertLess(positions[0], section_positions[0])
                    self.assertLess(section_positions[0], positions[1])
                    self.assertLess(positions[1], positions[2])
                    self.assertLess(positions[2], section_positions[1])
                    self.assertLess(section_positions[1], positions[3])
                    self.assertLess(positions[3], section_positions[2])

                    soffice = shutil.which("soffice") or str(
                        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                        / "LibreOffice" / "program" / "soffice.exe"
                    )
                    if Path(soffice).is_file():
                        from pypdf import PdfReader

                        subprocess.run(
                            [soffice, f"-env:UserInstallation={(root / 'lo-profile').as_uri()}",
                             "--headless", "--convert-to", "pdf", "--outdir", str(root), str(master)],
                            check=True, capture_output=True, timeout=90,
                        )
                        pages = PdfReader(root / "Maestro.pdf").pages
                        cover_pages = []
                        for number in expected:
                            matches = [
                                index for index, page in enumerate(pages)
                                if f"DOCUMENTO Nº {number}" in page.extract_text().splitlines()
                            ]
                            self.assertEqual(len(matches), 1, (number, matches))
                            cover_pages.append(matches[0])
                        self.assertEqual(cover_pages, sorted(set(cover_pages)))
                        index_text = " ".join(
                            page.extract_text() for page in pages
                            if "DOCUMENTO Nº 1. MEMORIA Y ANEJOS." in page.extract_text()
                        )
                        index_text = " ".join(index_text.split())
                        for number, page in zip(expected, cover_pages):
                            self.assertRegex(index_text, rf"DOCUMENTO Nº {number}\..*?[\s.]+{page + 1}\b")

    def test_catalog_documents_use_configured_styles_and_outline(self) -> None:
        """Genera ODT editables desde esquemas y aplica la tipografía del proyecto."""
        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                window.project_title = "Proyecto estructurado"
                window.report_settings.text_styles = {"heading1": {"size": 18}}
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                master, _ = generate_project_package(
                    project, window, "Maestro.odm",
                    [{
                        "kind": "template",
                        "number": "02",
                        "title": "Topografía revisada",
                        "outline": ["Sistema de referencia", "Levantamiento"],
                    }],
                    [{"title": "Plano n.º 1: Situación y Emplazamiento", "file": ""}],
                    memory_documents=[{
                        "number": "01",
                        "title": "Estado actual",
                        "outline": ["Situación e inventario", "Deficiencias"],
                    }, {
                        "number": "02",
                        "title": "Objeto del proyecto y antecedentes",
                        "outline": ["Objeto y alcance", "Antecedentes"],
                    }],
                    budget_reports=["Mediciones", "Presupuesto resumen"],
                )

                documents = Path(directory) / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[0]
                memory = documents / f"{MEMORY_DOCUMENT_TITLE}.odt"
                annex = documents / "ANEJO 01 - Topografía revisada.odt"
                doc01_index = documents / "ÍNDICE DEL DOCUMENTO Nº 1. MEMORIA Y ANEJOS.odt"
                doc04_folder = Path(directory) / TECHNICAL_DOCUMENTS_FOLDER / DOCUMENT_FOLDERS[3]
                doc04_index = doc04_folder / "ÍNDICE DEL DOCUMENTO Nº 4. PRESUPUESTO.odt"
                self.assertTrue(memory.is_file())
                self.assertEqual(len(list(documents.glob("Memoria *.odt"))), 1)
                self.assertTrue(annex.is_file())
                self.assertTrue(doc01_index.is_file())
                self.assertTrue(doc04_index.is_file())
                with ZipFile(annex) as archive:
                    content = ET.fromstring(archive.read("content.xml"))
                    visible = "".join(content.itertext())
                    self.assertIn("ANEJO Nº 1: TOPOGRAFÍA REVISADA", visible)
                    self.assertIn("1. SISTEMA DE REFERENCIA", visible)
                    self.assertIn("2. LEVANTAMIENTO", visible)
                    self.assertFalse(any(content.iter(_tag("table:table"))))
                    self.assertEqual(
                        [heading.get(_tag("text:style-name")) for heading in content.iter(_tag("text:h"))],
                        ["CatalogAnejo01Heading1", "CatalogAnejo01Heading1"],
                    )
                    self.assertEqual(
                        [style.get(_tag("text:style-name"))
                         for style in content.iter(_tag("text:index-source-style"))],
                        ["CatalogAnejo01Heading1", "CatalogAnejo01Heading2"],
                    )
                    styles = ET.fromstring(archive.read("styles.xml"))
                    heading = next(
                        style for style in styles.iter(_tag("style:style"))
                        if style.get(_tag("style:name")) == "CatalogAnejo01Heading1"
                    )
                    text_properties = heading.find(_tag("style:text-properties"))
                    self.assertIsNotNone(text_properties)
                    self.assertEqual(text_properties.get(_tag("fo:font-size")), "18pt")
                with ZipFile(memory) as archive:
                    memory_content = ET.fromstring(archive.read("content.xml"))
                    memory_styles = ET.fromstring(archive.read("styles.xml"))
                    visible = "".join(memory_content.itertext())
                    self.assertIn("1. ESTADO ACTUAL", visible)
                    self.assertIn("1.1 SITUACIÓN E INVENTARIO", visible)
                    self.assertIn("1.2 DEFICIENCIAS", visible)
                    self.assertIn("2. OBJETO DEL PROYECTO Y ANTECEDENTES", visible)
                    self.assertIn("2.1 OBJETO Y ALCANCE", visible)
                    self.assertEqual(
                        [heading.get(_tag("text:style-name"))
                         for heading in memory_content.iter(_tag("text:h"))],
                        ["CatalogMemoriaHeading1", "CatalogMemoriaHeading2", "CatalogMemoriaHeading2",
                         "CatalogMemoriaHeading1", "CatalogMemoriaHeading2", "CatalogMemoriaHeading2"],
                    )
                    self.assertEqual(
                        [style.get(_tag("text:style-name"))
                         for style in memory_content.iter(_tag("text:index-source-style"))],
                        ["CatalogMemoriaHeading1", "CatalogMemoriaHeading2"],
                    )
                    named = {
                        style.get(_tag("style:name")): style
                        for style in memory_styles.iter(_tag("style:style"))
                    }
                    for name, size in (("CatalogMemoriaHeading1", "18pt"),
                                       ("CatalogMemoriaHeading2", "12pt")):
                        self.assertEqual(
                            named[name].find(_tag("style:text-properties")).get(_tag("fo:font-size")),
                            size,
                        )
                with ZipFile(master) as archive:
                    content = ET.fromstring(archive.read("content.xml"))
                    visible = "".join(content.itertext())
                    self.assertIn("DOC01-M01", visible)
                    self.assertIn("DOC01-A01", visible)
                    self.assertIn("ESTADO ACTUAL", visible)
                    self.assertIn("TOPOGRAFÍA REVISADA", visible)
                    links = [
                        unquote(node.attrib[_tag("xlink:href")])
                        for node in content.iter(_tag("text:section-source"))
                    ]
                    self.assertTrue(any(f"{MEMORY_DOCUMENT_TITLE}.odt" in link for link in links))
                    self.assertTrue(any("ANEJO 01 - Topografía revisada.odt" in link for link in links))
                    self.assertFalse(any("ÍNDICE DEL DOCUMENTO" in link or "Planos.odt" in link
                                         for link in links))
                    for label, expected_ref in (
                        ("DOCUMENTO Nº 1. MEMORIA Y ANEJOS.", "ProjectMajorDocumentStart1"),
                        ("DOCUMENTO Nº 4. PRESUPUESTO.", "ProjectMajorDocumentStart4"),
                    ):
                        entry = next(
                            paragraph for paragraph in content.iter(_tag("text:p"))
                            if paragraph.get(_tag("text:style-name")) == "PPTPContents1"
                            and paragraph.find(_tag("text:a")) is not None
                            and "".join(paragraph.find(_tag("text:a")).itertext()) == label
                        )
                        self.assertEqual(
                            entry.find(".//" + _tag("text:bookmark-ref")).get(_tag("text:ref-name")),
                            expected_ref,
                        )
                    memory_index = next(
                        paragraph for paragraph in content.iter(_tag("text:p"))
                        if (
                            paragraph.get(_tag("text:style-name")) == "PPTPContents2"
                            and "".join(paragraph.itertext()).startswith(
                                MEMORY_DOCUMENT_TITLE.upper(),
                            )
                        )
                    )
                    memory_index_link = memory_index.find(_tag("text:a"))
                    self.assertEqual(
                        unquote(memory_index_link.get(_tag("xlink:href"), "")),
                        f"../DOC01 - MEMORIA Y ANEJOS/{MEMORY_DOCUMENT_TITLE}.odt",
                    )
                    self.assertIsNotNone(memory_index.find(_tag("text:tab")))

                    master_hrefs = {
                        unquote(node.get(_tag("xlink:href"), ""))
                        for node in content.iter(_tag("text:a"))
                    }
                    self.assertIn(
                        f"../DOC01 - MEMORIA Y ANEJOS/{doc01_index.name}",
                        master_hrefs,
                    )
                    self.assertIn(
                        f"../DOC04 - PRESUPUESTO/{doc04_index.name}",
                        master_hrefs,
                    )

                    traceability = next(
                        table for table in content.iter(_tag("table:table"))
                        if table.get(_tag("table:name")) == "ProjectTraceabilityTable"
                    )
                    trace_codes = {
                        "".join(row[0].itertext())
                        for row in traceability.findall(_tag("table:table-row"))
                    }
                    self.assertNotIn("DOC01-IND", trace_codes)
                    self.assertNotIn("DOC04-IND", trace_codes)
                    self.assertTrue({"MAESTRO", "DOC01-M01", "DOC01-A01", "DOC02-P01"} <= trace_codes)
                    self.assertTrue(any(code.startswith("DOC04-") for code in trace_codes))
                    for row in traceability.findall(_tag("table:table-row")):
                        cells = row.findall(_tag("table:table-cell"))
                        code = "".join(cells[0].itertext())
                        title = "".join(cells[1].itertext())
                        self.assertEqual(title, title.upper())
                        if code == "DOC01-A01":
                            self.assertEqual(title, "ANEJO Nº 1 - TOPOGRAFÍA REVISADA")
                        if code == "DOC02-P01":
                            self.assertEqual(title, "PLANO Nº 01 - SITUACIÓN Y EMPLAZAMIENTO")
                        document_links = list(cells[1].iter(_tag("text:a")))
                        if code == "MAESTRO":
                            self.assertFalse(document_links)
                        else:
                            self.assertEqual(len(document_links), 1)

                for index_file, expected_links in (
                    (doc01_index, {memory.name, annex.name}),
                    (
                        doc04_index,
                        {"Mediciones.odt", "Presupuesto resumen.odt"},
                    ),
                ):
                    with ZipFile(index_file) as archive:
                        index_content = ET.fromstring(archive.read("content.xml"))
                    index_links = {
                        unquote(node.get(_tag("xlink:href"), ""))
                        for node in index_content.iter(_tag("text:a"))
                    }
                    self.assertEqual(index_links, expected_links)
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
