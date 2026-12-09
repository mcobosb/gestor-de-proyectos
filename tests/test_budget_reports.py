from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZIP_STORED, ZipFile

from budget_reports import (
    CERTIFICATION_REPORT_NAMES, DEVIATION_REPORT_NAME, REPORT_NAMES, ReportSettings,
    amount_in_words, budget_totals, certification_deviation_rows,
    certification_totals, report_output_format, write_certification_pdf, write_pdf,
)
from budget_project import (
    budget_concept_type, chapter_title_for, component_dataset_for, project_title_for,
    report_components,
)
from odt_reports import write_certification_odt, write_report_odt


class ReportApp(SimpleNamespace):
    """Proyecto mínimo para probar informes sin interfaz gráfica."""

    _chapter_title = chapter_title_for
    _component_dataset = component_dataset_for
    _budget_concept_type = budget_concept_type
    _project_title = project_title_for
    _report_components = report_components


class ReportCalculationsTests(unittest.TestCase):
    def test_unassigned_items_are_included_in_budget_reports(self):
        """Incluye partidas sin capítulo en los listados y en los totales."""
        from bc3_gui import ProjectItem
        from pypdf import PdfReader

        app = ReportApp(
            budget_items=[
                ProjectItem("P1", "01#", "ud", "Partida de capítulo", 1, 10),
                ProjectItem("P2", "", "ud", "Partida sin capítulo", 2, 5),
            ],
            chapter_order=["01#"], chapter_titles={"01#": "Capítulo"},
            project_title="Proyecto", budget_dataset=None, reference_bases=[],
            report_settings=ReportSettings(),
        )
        with tempfile.TemporaryDirectory() as directory:
            for report in ("Presupuesto resumen", "Presupuesto mediciones"):
                for writer, extension in ((write_pdf, "pdf"), (write_report_odt, "odt")):
                    with self.subTest(report=report, extension=extension):
                        target = Path(directory) / f"informe.{extension}"
                        writer(app, report, target)
                        if extension == "pdf":
                            text = " ".join(page.extract_text() or "" for page in PdfReader(target).pages)
                        else:
                            with ZipFile(target) as archive:
                                text = " ".join(ElementTree.fromstring(archive.read("content.xml")).itertext())
                        self.assertIn("Sin capítulo", text)
                        if report == "Presupuesto mediciones":
                            self.assertIn("Partida sin capítulo", text)
                            self.assertIn("TOTAL Sin capítulo", text)

    def test_economic_reports_have_no_table_captions_and_measurements_follow_descriptions(self):
        """Mantiene los listados económicos sin rótulos, incluso al insertarlos en un anejo."""
        from bc3_gui import Concept, MeasurementLine, ProjectItem
        from budget_reports import build_pdf_report
        from odt_reports import _new_report, _tag, append_report_odt
        from pypdf import PdfReader
        from report_layout import ReportLayout
        from reportlab.platypus import SimpleDocTemplate
        from tools._shared.document_layout import TABLE_ALTERNATE_BACKGROUND

        material = Concept("MAT", "ud", "Material de prueba", 10, "3")
        measured = ProjectItem(
            "P1", "01#", "ud", "Unidad medida", 2, 10, text="Definición de la unidad.",
            decomposition=[("MAT", 1)],
            measurement_lines=[MeasurementLine(comment="Zona de medición", units=2)],
            certifications={"2026-10-01": 10}, certification_plans={"2026-10-01": 8},
        )
        manual = ProjectItem("P2", "01#", "ud", "Unidad sin desglose", 1, 5)
        app = SimpleNamespace(
            budget_items=[measured, manual], chapter_order=["01#"], report_settings=ReportSettings(),
            _project_title=lambda: "Proyecto", _chapter_title=lambda code: "Preparación",
            _report_components=lambda item: [(material, 1, 10)],
            _component_dataset=lambda item: None, _budget_concept_type=lambda item, code=None: "3",
        )
        with tempfile.TemporaryDirectory() as folder:
            for report in (*REPORT_NAMES, "Precios elementales"):
                for embedded in (False, True):
                    if report == "Precios elementales" and not embedded:
                        continue
                    for extension in ("pdf", "odt"):
                        with self.subTest(report=report, embedded=embedded, format=extension):
                            target = Path(folder) / f"listado.{extension}"
                            if extension == "pdf":
                                if embedded:
                                    layout = ReportLayout()
                                    story, header = build_pdf_report(app, report, layout, embedded=True)
                                    SimpleDocTemplate(str(target), pagesize=layout.page_size).build(
                                        story, onFirstPage=header, onLaterPages=header,
                                    )
                                else:
                                    write_pdf(app, report, target)
                                text = " ".join(page.extract_text() or "" for page in PdfReader(target).pages)
                            else:
                                if embedded:
                                    document = _new_report("Anejo", "Proyecto", app.report_settings)
                                    append_report_odt(app, report, document, embedded=True)
                                    document.write(target)
                                else:
                                    write_report_odt(app, report, target)
                                with ZipFile(target) as archive:
                                    xml = ElementTree.fromstring(archive.read("content.xml"))
                                    styles = ElementTree.fromstring(archive.read("styles.xml"))
                                text = " ".join(xml.itertext())
                                header_style = next(
                                    node for node in styles.iter(_tag("style:style"))
                                    if node.get(_tag("style:name")) == "HeaderCell"
                                )
                                self.assertEqual(
                                    header_style.find(_tag("style:table-cell-properties")).get(
                                        _tag("fo:background-color")
                                    ), TABLE_ALTERNATE_BACKGROUND,
                                )
                                self.assertFalse(any(
                                    element.get(_tag("text:style-name")) in {"DataTableCaption", "TableReference"}
                                    for element in xml.iter(_tag("text:p"))
                                ))
                            self.assertNotRegex(text, r"(?:Véase la Tabla|Tabla\s+\d+\.)")
                            if report in {"Mediciones", "Presupuesto mediciones"}:
                                self.assertLess(text.index("Definición de la unidad."),
                                                text.index("Zona de medición"))
                                self.assertIn("Unidad sin desglose", text)
            for report in (*CERTIFICATION_REPORT_NAMES, DEVIATION_REPORT_NAME):
                for writer, extension in ((write_certification_pdf, "pdf"), (write_certification_odt, "odt")):
                    with self.subTest(report=report, format=extension):
                        target = Path(folder) / f"certificado.{extension}"
                        writer(app.budget_items, app._chapter_title, "Proyecto", app.report_settings,
                               report, target, "2026-10-01", 1, "Octubre", planned_amounts=[8, 0])
                        if extension == "pdf":
                            text = " ".join(page.extract_text() or "" for page in PdfReader(target).pages)
                        else:
                            with ZipFile(target) as archive:
                                text = " ".join(ElementTree.fromstring(archive.read("content.xml")).itertext())
                        self.assertNotRegex(text, r"(?:Véase la Tabla|Tabla\s+\d+\.)")

    def test_table_header_background_preserves_blue_headers_and_unheaded_rows(self):
        """Rellena solo las cabeceras comunes y conserva las azules ya definidas."""
        from report_layout import ReportLayout
        from tools._shared.document_layout import TABLE_ALTERNATE_BACKGROUND, TABLE_HEADER_BACKGROUND

        layout = ReportLayout()
        for blue_header, expected in ((False, TABLE_ALTERNATE_BACKGROUND), (True, TABLE_HEADER_BACKGROUND)):
            block = layout.table(["RESUMEN", "IMPORTE"], [["Unidad", "10,00"]], [4, 1],
                                 blue_header=blue_header)
            header_fill = next(command for command in block._bkgrndcmds if command[0] == "BACKGROUND")
            self.assertEqual(header_fill[1:3], ((0, 0), (-1, 0)))
            self.assertEqual("#" + header_fill[3].hexval()[2:].upper(), expected)
        self.assertEqual(layout.table([], [["Unidad", "10,00"]], [4, 1])._bkgrndcmds, [])

    def test_measurement_table_headers_use_narrow_bold_ten_by_default(self):
        """Las cabeceras dimensionales se distinguen sin alterar otras tablas."""
        from odt_reports import _new_report, _tag
        from report_layout import ReportLayout

        headers = ["COMENTARIO", "UDS", "LONGITUD", "ANCHURA", "ALTURA", "K", "PARCIAL"]
        rows = [["Zona", "1", "2", "3", "4", "1", "24"]]
        layout = ReportLayout()
        table = layout.table(headers, rows, [4, 1, 1, 1, 1, 1, 1])
        for paragraph in table._cellvalues[0]:
            self.assertEqual(paragraph.style.fontName, layout.bold_font)
            self.assertEqual(paragraph.style.fontSize, 10)
        other = layout.table(["RESUMEN", "IMPORTE"], [["Dato", "1"]], [4, 1])
        self.assertEqual(other._cellvalues[0][0].style.fontSize, 8)
        safety_headers = ["CÓDIGO", "UD", "RESUMEN / COMENTARIO", *headers[1:]]
        safety = layout.table(safety_headers, [], [1] * len(safety_headers))
        self.assertTrue(all(cell.style.fontSize == 10 for cell in safety._cellvalues[0]))
        customized = ReportLayout(text_styles={
            "table_header": {"font": "Courier New", "size": 12},
        }).table(headers, rows, [4, 1, 1, 1, 1, 1, 1])
        self.assertTrue(all(cell.style.fontName == "Courier-Bold" and cell.style.fontSize == 12
                            for cell in customized._cellvalues[0]))

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "mediciones.odt"
            document = _new_report("Mediciones", "Proyecto", ReportSettings())
            document.table(headers, rows, ratios=[4, 1, 1, 1, 1, 1, 1])
            document.write(target)
            with ZipFile(target) as archive:
                content = ElementTree.fromstring(archive.read("content.xml"))
                styles = ElementTree.fromstring(archive.read("styles.xml"))
            named = {style.get(_tag("style:name")): style for style in styles.iter(_tag("style:style"))}
            for paragraph in content.find(".//" + _tag("table:table-header-rows")).iter(_tag("text:p")):
                name = paragraph.get(_tag("text:style-name"))
                style = named[name]
                while style.find(_tag("style:text-properties")) is None:
                    style = named[style.get(_tag("style:parent-style-name"))]
                props = style.find(_tag("style:text-properties"))
                self.assertEqual(props.get(_tag("fo:font-size")), "10pt")
                self.assertEqual(props.get(_tag("fo:font-weight")), "bold")
                self.assertEqual(props.get(_tag("fo:font-family")), "Arial Narrow")

            settings = ReportSettings(text_styles={"table_header": {"font": "Courier New", "size": 12}})
            document = _new_report("Mediciones", "Proyecto", settings)
            document.table(headers, rows, ratios=[4, 1, 1, 1, 1, 1, 1])
            document.write(target)
            with ZipFile(target) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
            style = next(style for style in styles.iter(_tag("style:style"))
                         if style.get(_tag("style:name")) == "MeasurementTableHeader")
            props = style.find(_tag("style:text-properties"))
            self.assertEqual(props.get(_tag("fo:font-family")), "Courier New")
            self.assertEqual(props.get(_tag("fo:font-size")), "12pt")

    def test_existing_default_template_is_not_used_implicitly(self):
        """Ignore old bundled templates unless the user explicitly selects one."""
        from report_layout import _read_report_template, _report_template_path

        with tempfile.TemporaryDirectory() as folder:
            old_template = Path(folder) / "old-template.odt"
            old_template.write_bytes(b"not an ODT")
            with patch("report_layout.DEFAULT_TEMPLATE_PATH", old_template):
                self.assertIsNone(_report_template_path(""))
                self.assertEqual(_read_report_template(""), (None, "", 0, 0, ""))
                self.assertEqual(_report_template_path(str(old_template)), old_template)

    def test_table_header_uses_arial_narrow_without_report_layout(self):
        """Mantiene la fuente de TableHeader aunque no exista maquetador PDF."""
        from odt_reports import _OdtReport, _tag

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "tabla.odt"
            document = _OdtReport("Informe", "Proyecto", "")
            document.table(["CÓDIGO", "RESUMEN"], [["01", "Contenido"]])
            document.write(target)
            with ZipFile(target) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
            header = next(
                style for style in styles.iter(_tag("style:style"))
                if style.get(_tag("style:name")) == "TableHeader"
            )
            properties = header.find(_tag("style:text-properties"))
            self.assertEqual(properties.get(_tag("fo:font-family")), "Arial Narrow")
            self.assertEqual(properties.get(_tag("fo:font-weight")), "bold")

    def test_reports_generate_without_template_or_unrequested_logo_and_expediente(self):
        """Generate PDF and ODT content without a template, logo or expediente marker."""
        from bc3_gui import ProjectItem
        from odt_reports import _tag
        from pypdf import PdfReader
        from report_layout import ReportLayout

        items = [ProjectItem(
            "P1", "01#", "ud", "Partida sin plantilla", 3, 10,
        )]
        app = SimpleNamespace(
            budget_items=items, chapter_order=["01#"],
            report_settings=ReportSettings(expediente="GEX 2026/01"),
            _project_title=lambda: "Proyecto sin plantilla",
            _chapter_title=lambda code: "Preparación",
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch("report_layout.DEFAULT_TEMPLATE_PATH", root / "missing.odt"):
                layout = ReportLayout(expediente="GEX 2026/01")
                self.assertIsNone(layout.logo)
                self.assertEqual(layout.template_graphics, [])
                pdf_path = root / "report.pdf"
                odt_path = root / "report.odt"
                write_pdf(app, "Presupuesto mediciones", pdf_path)
                write_report_odt(app, "Presupuesto mediciones", odt_path)

            pdf_pages = PdfReader(pdf_path).pages
            pdf_text = "\n".join(page.extract_text() or "" for page in pdf_pages)
            image_count = sum(
                1
                for page in pdf_pages
                for image in page.get("/Resources", {}).get("/XObject", {}).values()
                if image.get_object().get("/Subtype") == "/Image"
            )
            self.assertIn("Partida sin plantilla", pdf_text)
            self.assertNotIn("GEX 2026/01", pdf_text)
            self.assertEqual(image_count, 0)
            with ZipFile(odt_path) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
                content = ElementTree.fromstring(archive.read("content.xml"))
            self.assertIsNone(styles.find(f".//{_tag('draw:image')}"))
            self.assertNotIn("GEX 2026/01", " ".join(content.itertext()))
            self.assertIn("Partida sin plantilla", " ".join(content.itertext()))

    def test_odt_template_inserts_logo_and_replaces_project_fields(self):
        """Insert the configured logo at {{logo}} and resolve project fields."""
        from odt_reports import _new_report, _tag
        from io import BytesIO
        from PIL import Image
        from report_layout import (
            ReportLayout, _read_report_template, _template_length_to_points,
        )

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            logo_path = root / "logo-institucional.jpg"
            Image.new("RGB", (600, 300), (220, 10, 10)).save(logo_path, format="JPEG")
            configured_logo = logo_path.read_bytes()
            base_template = root / "base-template.odt"
            template = root / "dynamic-logo-template.odt"
            with patch("report_layout.DEFAULT_TEMPLATE_PATH", root / "missing-default-template.odt"):
                _new_report("Plantilla base", "Proyecto", ReportSettings()).write(base_template)
            with ZipFile(base_template) as source, ZipFile(template, "w") as target:
                for entry in source.infolist():
                    data = source.read(entry.filename)
                    if entry.filename == "styles.xml":
                        styles = ElementTree.fromstring(data)
                        header = styles.find(f".//{_tag('style:header')}")
                        self.assertIsNotNone(header)
                        for child in list(header):
                            header.remove(child)
                        ElementTree.SubElement(header, _tag("text:p")).text = "{{logo}}"
                        ElementTree.SubElement(header, _tag("text:p")).text = (
                            "{{titulo}} · {{expediente}}"
                        )
                        data = ElementTree.tostring(styles, encoding="utf-8")
                    target.writestr(entry, data)

            settings = ReportSettings(
                template_path=str(template), expediente="GEX 2026/01",
                master_logo_path=str(logo_path),
            )
            target = root / "dynamic-logo-output.odt"
            _new_report("Documento", "Proyecto singular", settings).write(target)

            layout = ReportLayout(
                template_path=str(template), logo_path=str(logo_path),
            )
            self.assertEqual(layout.template_image_path, str(logo_path))
            with ZipFile(target) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
                header = styles.find(f".//{_tag('style:header')}")
                header_text = " ".join(header.itertext())
                self.assertNotIn("{{logo}}", header_text)
                self.assertNotIn("{{titulo}}", header_text)
                self.assertNotIn("{{expediente}}", header_text)
                self.assertIn("Proyecto singular", header_text)
                self.assertIn("GEX 2026/01", header_text)
                image = header.find(f".//{_tag('draw:image')}")
                self.assertIsNotNone(image)
                image_path = image.get(_tag("xlink:href"))
                self.assertIn(image_path, archive.namelist())
                self.assertEqual(archive.read(image_path), configured_logo)
                parents = {child: parent for parent in header.iter() for child in parent}
                logo_frame = parents[image]
                self.assertAlmostEqual(
                    _template_length_to_points(logo_frame.get(_tag("svg:width"))),
                    _template_length_to_points("2.314cm"),
                    places=2,
                )
                self.assertAlmostEqual(
                    _template_length_to_points(logo_frame.get(_tag("svg:x"))), 0,
                    places=2,
                )

            framed_template = root / "framed-logo-template.odt"
            with ZipFile(template) as source, ZipFile(framed_template, "w") as target:
                for entry in source.infolist():
                    data = source.read(entry.filename)
                    if entry.filename == "styles.xml":
                        styles = ElementTree.fromstring(data)
                        header = styles.find(f".//{_tag('style:header')}")
                        marker = next(
                            paragraph for paragraph in header.findall(f".//{_tag('text:p')}")
                            if "{{logo}}" in "".join(paragraph.itertext())
                        )
                        parents = {child: parent for parent in header.iter() for child in parent}
                        parents[marker].remove(marker)
                        frame = ElementTree.Element(_tag("draw:frame"), {
                            _tag("svg:width"): "6cm", _tag("svg:height"): "2cm",
                            _tag("svg:x"): "1cm", _tag("text:anchor-type"): "paragraph",
                        })
                        text_box = ElementTree.SubElement(frame, _tag("draw:text-box"))
                        ElementTree.SubElement(text_box, _tag("text:p")).text = "{{logo}}"
                        wrapper = ElementTree.Element(_tag("text:p"))
                        wrapper.append(frame)
                        header.insert(0, wrapper)
                        data = ElementTree.tostring(styles, encoding="utf-8")
                    target.writestr(entry, data)

            framed_settings = ReportSettings(
                template_path=str(framed_template), master_logo_path=str(logo_path),
            )
            framed_output = root / "framed-logo-output.odt"
            _new_report("Documento", "Proyecto singular", framed_settings).write(framed_output)
            _, _, width, height, _ = _read_report_template(
                str(framed_template), str(logo_path),
            )
            self.assertAlmostEqual(width, _template_length_to_points("4cm"), places=2)
            self.assertAlmostEqual(height, _template_length_to_points("2cm"), places=2)
            framed_layout = ReportLayout(
                template_path=str(framed_template), logo_path=str(logo_path),
            )
            self.assertAlmostEqual(
                framed_layout.template_graphics[0]["width"],
                _template_length_to_points("4cm"),
                places=2,
            )
            self.assertAlmostEqual(
                framed_layout.template_graphics[0]["height"],
                _template_length_to_points("2cm"),
                places=2,
            )
            from pypdf import PdfReader
            from reportlab.pdfgen.canvas import Canvas

            pdf_output = root / "framed-logo-output.pdf"
            canvas = Canvas(str(pdf_output))
            framed_layout.header(canvas, SimpleNamespace(page=1), "Documento", "Proyecto")
            canvas.showPage()
            canvas.save()
            page = PdfReader(pdf_output).pages[0]
            self.assertEqual(len(page.images), 1)
            self.assertEqual(page.images[0].image.size, (600, 300))
            image_sizes = []

            def record_image(operator, operands, matrix, text_matrix):
                """Recoge las dimensiones físicas de la imagen dibujada en el PDF."""
                if operator == b"Do":
                    image_sizes.append((matrix[0], matrix[3]))

            page.extract_text(visitor_operand_before=record_image)
            self.assertEqual(len(image_sizes), 1)
            self.assertAlmostEqual(image_sizes[0][0], _template_length_to_points("4cm"), places=2)
            self.assertAlmostEqual(image_sizes[0][1], _template_length_to_points("2cm"), places=2)
            with ZipFile(framed_output) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
                header = styles.find(f".//{_tag('style:header')}")
                image = header.find(f".//{_tag('draw:image')}")
                parents = {child: parent for parent in header.iter() for child in parent}
                image_frame = parents[image]
                self.assertAlmostEqual(
                    _template_length_to_points(image_frame.get(_tag("svg:width"))),
                    _template_length_to_points("4cm"),
                    places=2,
                )
                self.assertAlmostEqual(
                    _template_length_to_points(image_frame.get(_tag("svg:height"))),
                    _template_length_to_points("2cm"),
                    places=2,
                )
                self.assertAlmostEqual(
                    _template_length_to_points(image_frame.get(_tag("svg:x"), "0pt")),
                    _template_length_to_points("1cm"),
                    places=2,
                )
                self.assertAlmostEqual(
                    _template_length_to_points(image_frame.get(_tag("svg:y"), "0pt")), 0,
                    places=2,
                )
                self.assertEqual(archive.read(image.get(_tag("xlink:href"))), configured_logo)

            no_logo_target = root / "no-dynamic-logo-output.odt"
            no_logo_settings = ReportSettings(template_path=str(template))
            with patch(
                "report_layout.DEFAULT_TEMPLATE_PATH", root / "missing-default-template.odt",
            ):
                _new_report("Documento", "Proyecto singular", no_logo_settings).write(no_logo_target)
            with ZipFile(no_logo_target) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
                header = styles.find(f".//{_tag('style:header')}")
                self.assertNotIn("{{logo}}", " ".join(header.itertext()))
                self.assertIsNone(header.find(f".//{_tag('draw:image')}"))

    def test_logo_fits_frame_without_cropping(self):
        """Fit both wide and tall logos without discarding any image pixels."""
        from io import BytesIO
        from PIL import Image, ImageDraw
        from report_layout import _read_default_report_logo

        with tempfile.TemporaryDirectory() as folder:
            logo_path = Path(folder) / "padded-logo.png"
            image = Image.new("RGB", (600, 300), "white")
            ImageDraw.Draw(image).rectangle((200, 100, 399, 199), fill="red")
            image.save(logo_path)

            original = logo_path.read_bytes()
            for bounds, expected in (((3, 1), (2, 1)), ((1, 3), (1, 0.5))):
                with self.subTest(bounds=bounds):
                    logo_data, _, width, height = _read_default_report_logo(
                        str(logo_path), bounds,
                    )
                    self.assertEqual((width, height), expected)
                    self.assertEqual(logo_data, original)
                    with Image.open(BytesIO(logo_data)) as fitted_logo:
                        self.assertEqual(fitted_logo.size, (600, 300))
                        self.assertEqual(fitted_logo.getpixel((0, 0)), (255, 255, 255))
            Image.new("RGB", (200, 400), "blue").save(logo_path)
            _, _, width, height = _read_default_report_logo(str(logo_path), (3, 1))
            self.assertEqual((width, height), (0.5, 1))

    def test_logo_uses_exif_orientation_when_fitting(self):
        """Las dimensiones y los píxeles respetan la orientación EXIF."""
        from io import BytesIO
        from PIL import Image
        from report_layout import _read_default_report_logo

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rotated.jpg"
            image = Image.new("RGB", (400, 200), "blue")
            exif = image.getexif()
            exif[274] = 6
            image.save(path, exif=exif)
            data, _, width, height = _read_default_report_logo(str(path), (3, 1))
            self.assertEqual((width, height), (0.5, 1))
            with Image.open(BytesIO(data)) as fitted:
                self.assertEqual(fitted.size, (200, 400))
                self.assertNotIn(fitted.getexif().get(274), (6, 8))

    def test_logo_uses_bordered_table_cell_dimensions(self):
        """Use a bordered header cell's actual width and height for {{logo}}."""
        from odt_reports import _new_report, _tag
        from report_layout import _read_report_template, _template_length_to_points
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            logo_path = root / "logo.jpg"
            Image.new("RGB", (600, 300), (220, 10, 10)).save(logo_path, format="JPEG")
            base_template = root / "base.odt"
            template = root / "cell-logo.odt"
            with patch(
                "report_layout.DEFAULT_TEMPLATE_PATH", root / "missing-template.odt",
            ):
                _new_report("Base", "Proyecto", ReportSettings()).write(base_template)

            with ZipFile(base_template) as source, ZipFile(template, "w") as target:
                for entry in source.infolist():
                    data = source.read(entry.filename)
                    if entry.filename == "styles.xml":
                        styles = ElementTree.fromstring(data)
                        automatic = styles.find(_tag("office:automatic-styles"))
                        table_style = ElementTree.SubElement(automatic, _tag("style:style"), {
                            _tag("style:name"): "LogoTable",
                            _tag("style:family"): "table",
                        })
                        ElementTree.SubElement(
                            table_style, _tag("style:table-properties"),
                            {_tag("style:width"): "6cm"},
                        )
                        column_style = ElementTree.SubElement(automatic, _tag("style:style"), {
                            _tag("style:name"): "LogoColumn",
                            _tag("style:family"): "table-column",
                        })
                        ElementTree.SubElement(
                            column_style, _tag("style:table-column-properties"),
                            {_tag("style:column-width"): "6cm"},
                        )
                        row_style = ElementTree.SubElement(automatic, _tag("style:style"), {
                            _tag("style:name"): "LogoRow",
                            _tag("style:family"): "table-row",
                        })
                        ElementTree.SubElement(
                            row_style, _tag("style:table-row-properties"),
                            {_tag("style:row-height"): "2cm"},
                        )
                        cell_style = ElementTree.SubElement(automatic, _tag("style:style"), {
                            _tag("style:name"): "LogoCell",
                            _tag("style:family"): "table-cell",
                        })
                        ElementTree.SubElement(
                            cell_style, _tag("style:table-cell-properties"),
                            {
                                _tag("fo:border"): "0.05cm solid #000000",
                                _tag("fo:padding"): "0.1cm",
                            },
                        )
                        header = styles.find(f".//{_tag('style:header')}")
                        for child in list(header):
                            header.remove(child)
                        table = ElementTree.SubElement(header, _tag("table:table"), {
                            _tag("table:style-name"): "LogoTable",
                        })
                        ElementTree.SubElement(table, _tag("table:table-column"), {
                            _tag("table:style-name"): "LogoColumn",
                        })
                        row = ElementTree.SubElement(table, _tag("table:table-row"), {
                            _tag("table:style-name"): "LogoRow",
                        })
                        cell = ElementTree.SubElement(row, _tag("table:table-cell"), {
                            _tag("table:style-name"): "LogoCell",
                        })
                        ElementTree.SubElement(cell, _tag("text:p")).text = "{{logo}}"
                        data = ElementTree.tostring(styles, encoding="utf-8")
                    target.writestr(entry, data)

            settings = ReportSettings(
                template_path=str(template), master_logo_path=str(logo_path),
            )
            _, _, width, height, _ = _read_report_template(
                str(template), str(logo_path),
            )
            self.assertAlmostEqual(
                width, _template_length_to_points("3.4cm"), places=2,
            )
            self.assertAlmostEqual(
                height, _template_length_to_points("1.7cm"), places=2,
            )
            output = root / "cell-logo-output.odt"
            _new_report("Documento", "Proyecto", settings).write(output)
            with ZipFile(output) as archive:
                styles = ElementTree.fromstring(archive.read("styles.xml"))
                frame = styles.find(f".//{_tag('style:header')}//{_tag('draw:frame')}")
                self.assertAlmostEqual(
                    _template_length_to_points(frame.get(_tag("svg:width"))),
                    _template_length_to_points("3.4cm"),
                    places=2,
                )
                self.assertAlmostEqual(
                    _template_length_to_points(frame.get(_tag("svg:height"))),
                    _template_length_to_points("1.7cm"),
                    places=2,
                )
                self.assertEqual(frame.get(_tag("text:anchor-type")), "as-char")

    def test_section_contents_in_budget_and_certification_exports(self):
        """Indexa capitulos independientes, pero no resumenes ni listados incrustados."""
        from bc3_gui import ProjectItem
        from budget_reports import build_pdf_report
        from odt_reports import _tag
        from pypdf import PdfReader
        from report_layout import ReportLayout

        items = [ProjectItem(
            "P1", "01#", "ud", "Partida", 3, 10, certifications={"2026-10-01": 20},
        )]
        app = SimpleNamespace(
            budget_items=items, chapter_order=["01#"], report_settings=ReportSettings(),
            _project_title=lambda: "Proyecto", _chapter_title=lambda code: "Preparación",
        )
        with tempfile.TemporaryDirectory() as folder:
            for detail in (True, False):
                report = "Presupuesto mediciones" if detail else "Presupuesto resumen"
                certification = CERTIFICATION_REPORT_NAMES[1 if detail else 0]
                for writer, extension, certified in (
                    (write_pdf, "pdf", False), (write_report_odt, "odt", False),
                    (write_certification_pdf, "pdf", True), (write_certification_odt, "odt", True),
                ):
                    with self.subTest(detail=detail, writer=writer.__name__):
                        target = Path(folder) / f"report.{extension}"
                        if certified:
                            writer(items, app._chapter_title, "Proyecto", app.report_settings,
                                   certification, target, "2026-10-01", 1, "Octubre")
                        else:
                            writer(app, report, target)
                        if extension == "odt":
                            with ZipFile(target) as archive:
                                xml = ElementTree.fromstring(archive.read("content.xml"))
                            toc = xml.find(".//" + _tag("text:table-of-content"))
                            self.assertEqual(toc is not None, detail)
                            if detail:
                                source = toc.find(_tag("text:table-of-content-source"))
                                self.assertEqual(source.get(_tag("text:use-index-marks")), "true")
                                marks = list(xml.iter(_tag("text:toc-mark")))
                                self.assertEqual(len(marks), 1)
                                self.assertIn("Preparación", marks[0].get(_tag("text:string-value")))
                        else:
                            pages = PdfReader(target).pages
                            self.assertEqual("ÍNDICE" in pages[0].extract_text(), detail)
                            if detail:
                                self.assertTrue(pages[0].get("/Annots"))
                                self.assertIn("Preparación", pages[1].extract_text())
            story, _ = build_pdf_report(app, "Presupuesto mediciones", ReportLayout(), embedded=True)
            self.assertFalse(any(getattr(block, "_contents_heading", None) for block in story))

    def test_deviations_use_original_plan_and_include_uncertified_items(self):
        """Preserve original monthly forecasts and reconcile rounded row totals."""
        from bc3_gui import ProjectItem

        items = [
            ProjectItem(code="P1", chapter="01#", unit="ud", summary="Partida uno",
                        certifications={"2026-10-01": 120.005},
                        certification_plans={"2026-10-01": 100}),
            ProjectItem(code="P2", chapter="01#", unit="ud", summary="Pendiente"),
        ]
        rows, total = certification_deviation_rows(items, [120.005, 50], "2026-10-01")
        self.assertEqual(rows[0][3:6], [Decimal("100.00"), Decimal("120.01"), Decimal("20.01")])
        self.assertEqual(rows[1][3:6], [Decimal("50.00"), Decimal("0.00"), Decimal("-50.00")])
        self.assertEqual(total[3:6], [Decimal("150.00"), Decimal("120.01"), Decimal("-29.99")])
        for plans in (None, [], [float("nan"), 50], [float("inf"), 50]):
            with self.subTest(plans=plans):
                if plans and len(plans) == 2:
                    items[0].certification_plans.clear()
                with self.assertRaises(ValueError):
                    certification_deviation_rows(items, plans, "2026-10-01")

    def test_summary_reproduces_the_template_calculation(self):
        """Verify summary reproduces the template calculation."""
        result = budget_totals(138765.72, ReportSettings())
        self.assertEqual(result, {
            "pem": Decimal("138765.72"),
            "general_expenses": Decimal("18039.54"),
            "industrial_profit": Decimal("8325.94"),
            "additions": Decimal("26365.48"),
            "taxable": Decimal("165131.20"),
            "vat": Decimal("34677.55"),
            "total": Decimal("199808.75"),
        })

    def test_zero_and_custom_percentages(self):
        """Verify zero and custom percentages."""
        self.assertEqual(budget_totals(100, ReportSettings(
            general_expenses=0, industrial_profit=0, vat=0,
        ))["total"], Decimal("100.00"))
        self.assertEqual(budget_totals(100, ReportSettings(
            general_expenses=10, industrial_profit=5, vat=21,
        ))["total"], Decimal("139.15"))
        self.assertEqual(budget_totals(0, ReportSettings())["total"], Decimal("0.00"))
        self.assertEqual(budget_totals(0.50, ReportSettings(
            general_expenses=1, industrial_profit=1, vat=0,
        ))["total"], Decimal("0.52"))

    def test_certification_reproduces_discount_and_tax_from_template(self):
        """Verify certification reproduces discount and tax from template."""
        totals = certification_totals(28909.49, ReportSettings(tender_discount=17.302015))
        self.assertEqual(totals["general_expenses"], Decimal("3758.23"))
        self.assertEqual(totals["industrial_profit"], Decimal("1734.57"))
        self.assertEqual(totals["discount"], Decimal("5952.29"))
        self.assertEqual(totals["net"], Decimal("28450.00"))
        self.assertEqual(totals["vat"], Decimal("5974.50"))
        self.assertEqual(totals["total"], Decimal("34424.50"))
        self.assertEqual(certification_totals(100, ReportSettings(tender_discount=100))["total"], Decimal("0.00"))
        self.assertEqual(budget_totals(100, ReportSettings(tender_discount=100))["total"], Decimal("143.99"))

    def test_spanish_amount_words_and_commercial_rounding(self):
        """Verify spanish amount words and commercial rounding."""
        for value, expected in (
            (0, "CERO EUROS"),
            (1.01, "UN EURO CON UN CÉNTIMO"),
            (21.21, "VEINTIÚN EUROS CON VEINTIÚN CÉNTIMOS"),
            (31, "TREINTA Y UN EUROS"),
            (1000000, "UN MILLÓN DE EUROS"),
            (21000, "VEINTIÚN MIL EUROS"),
            (1.005, "UN EURO CON UN CÉNTIMO"),
            (-2, "MENOS DOS EUROS"),
            (199808.75, "CIENTO NOVENTA Y NUEVE MIL OCHOCIENTOS OCHO EUROS CON SETENTA Y CINCO CÉNTIMOS"),
        ):
            with self.subTest(value=value):
                self.assertEqual(amount_in_words(value), expected)

    def test_invalid_configuration_is_rejected(self):
        """Verify invalid configuration is rejected."""
        for data in (
            None, [], {"author": 123}, {"vat": True}, {"vat": "NaN"}, {"vat": -1},
            {"template_path": 123}, {"template_path": "plantilla.odt"},
            {"drawing_title_block_path": 123}, {"drawing_title_block_path": "cajetin.dxf"},
            {"output_format": "docx"},
            {"indirect_costs": True}, {"indirect_costs": "nan"},
            {"indirect_costs": "inf"}, {"indirect_costs": -1},
            {"indirect_costs": 101}, {"indirect_costs": ""},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                ReportSettings.from_dict(data)
        path = str(Path.cwd() / "plantilla.odt")
        settings = ReportSettings.from_dict({"template_path": path})
        self.assertEqual(settings.template_path, path)
        self.assertEqual(
            ReportSettings.from_dict(settings.to_dict()).template_path, path
        )
        self.assertEqual(
            ReportSettings.from_dict({"output_format": "ODT"}).output_format, "odt"
        )
        self.assertNotIn("output_format", ReportSettings(output_format="odt").to_dict())
        self.assertEqual(
            ReportSettings.from_dict({
                "expediente": "EXP-2026-001",
            }).to_dict()["expediente"],
            "EXP-2026-001",
        )
        self.assertEqual(ReportSettings.from_dict({}).indirect_costs, 0)
        self.assertEqual(ReportSettings.from_dict({"indirect_costs": "3,5"}).indirect_costs, 3.5)
        self.assertEqual(ReportSettings.from_dict({}).drawing_title_block_path, "")

    def test_report_format_comes_from_destination_extension(self):
        """The chosen extension overrides the legacy global format."""
        self.assertEqual(report_output_format(Path("report.odt"), "pdf"), "odt")
        self.assertEqual(report_output_format(Path("report.pdf"), "odt"), "pdf")
        self.assertEqual(report_output_format(Path("report"), "odt"), "odt")
        with self.assertRaises(ValueError):
            report_output_format(Path("report.docx"))


class ReportLayoutTests(unittest.TestCase):
    def setUp(self):
        """Create isolated fixtures and register cleanup for this test case."""
        from bc3_gui import ProjectItem

        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.app = ReportApp()
        self.app.budget_items = [ProjectItem(
            code="P1", unit="m", summary="Resumen singular", chapter="01#",
            text="Descripcion singular para verificar la sangria.",
            measurement=10, unit_price=10, certifications={"2026-10-01": 100},
        )]
        self.app.budget_dataset = None
        self.app.reference_bases = []
        self.app.chapter_order = ["01#"]
        self.app.chapter_titles = {"01#": "Capitulo singular"}
        self.app.project_title = "Proyecto singular"
        self.app.report_settings = ReportSettings(author="Autoria singular")

    def test_budget_measurements_omit_legacy_safety_descriptions(self):
        """Omite textos automáticos antiguos sin alterar descripciones del proyecto."""
        from bc3_gui import ProjectItem
        from odt_reports import _tag
        from pypdf import PdfReader

        descriptions = (
            "Unidad vinculada a partidas del presupuesto; cantidad mínima propuesta. Revisar por técnico competente.",
            "Partida propuesta por la matriz de Seguridad y Salud. Revisar por técnico competente.",
        )
        self.app.budget_items = [
            ProjectItem(f"SS-{index}", "01#", "ud", f"Unidad {index}", 1, 10,
                        text=description, source=f"SS:{index}")
            for index, description in enumerate(descriptions)
        ] + [
            ProjectItem("SS-TECH", "01#", "ud", "Partida revisada", 1, 10,
                        text="Descripción técnica redactada.", source="SS:TECH"),
            ProjectItem("MANUAL", "01#", "ud", "Partida manual", 1, 10,
                        text=descriptions[0]),
        ]
        for extension, writer in (("pdf", write_pdf), ("odt", write_report_odt)):
            with self.subTest(format=extension):
                target = self.folder / f"presupuesto.{extension}"
                writer(self.app, "Presupuesto mediciones", target)
                if extension == "pdf":
                    text = " ".join(page.extract_text() or "" for page in PdfReader(target).pages)
                    text = " ".join(text.split())
                else:
                    with ZipFile(target) as archive:
                        content = ElementTree.fromstring(archive.read("content.xml"))
                    text = " ".join("".join(p.itertext()) for p in content.iter(_tag("text:p")))
                self.assertEqual(text.count(descriptions[0]), 1)
                self.assertNotIn(descriptions[1], text)
                self.assertIn("Descripción técnica redactada.", text)
        self.assertEqual(self.app.budget_items[0].text, descriptions[0])
        self.assertEqual(self.app.budget_items[1].text, descriptions[1])

    def test_price_table_headers_keep_table_typography_inside_page_header(self):
        """La tipografía de cabecera de página no sustituye la de cabecera de tabla."""
        from odt_reports import _tag

        for table_style, font in (({}, "Arial Narrow"), ({"font": "Courier New"}, "Courier New")):
            with self.subTest(table_style=table_style):
                self.app.report_settings.text_styles = {
                    "header": {"font": "Arial"}, "table_header": table_style,
                }
                target = self.folder / "prices.odt"
                write_report_odt(self.app, REPORT_NAMES[1], target)
                with ZipFile(target) as archive:
                    styles = ElementTree.fromstring(archive.read("styles.xml"))
                named = {
                    style.get(_tag("style:name")): style
                    for style in styles.findall(f"{_tag('office:styles')}/{_tag('style:style')}")
                }
                for name in ("TableHeader", "TableHeaderRight"):
                    props = named[name].find(_tag("style:text-properties"))
                    self.assertEqual(props.get(_tag("fo:font-family")), font)
                for page_name in ("Standard", "ProjectBudgetPricePage2"):
                    page = next(page for page in styles.iter(_tag("style:master-page"))
                                if page.get(_tag("style:name")) == page_name)
                    paragraphs = [p for p in page.iter(_tag("text:p"))
                                  if p.text in {"RESUMEN", "PRECIO"}]
                    self.assertEqual(
                        [p.get(_tag("text:style-name")) for p in paragraphs],
                        ["TableHeader", "TableHeaderRight"],
                    )

    def assert_odt_styles(self, archive, expected_used_styles=()):
        """Verify ODT paragraphs and cells reference declared reusable styles."""
        namespaces = {
            "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
            "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
            "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        }
        content = ElementTree.fromstring(archive.read("content.xml"))
        styles = ElementTree.fromstring(archive.read("styles.xml"))
        declarations = {
            (element.get(f"{{{namespaces['style']}}}family"),
             element.get(f"{{{namespaces['style']}}}name"))
            for root in (content, styles)
            for element in root.iter(f"{{{namespaces['style']}}}style")
        }
        used_paragraph_styles = set()
        for element in content.iter():
            if element.tag in {
                f"{{{namespaces['text']}}}p",
                f"{{{namespaces['text']}}}h",
            }:
                name = element.get(f"{{{namespaces['text']}}}style-name")
                self.assertTrue(name, f"Unstyled text element: {element.tag}")
                self.assertIn(("paragraph", name), declarations)
                used_paragraph_styles.add(name)
            elif element.tag == f"{{{namespaces['table']}}}table-cell":
                name = element.get(f"{{{namespaces['table']}}}style-name")
                self.assertTrue(name, "Unstyled table cell")
                self.assertIn(("table-cell", name), declarations)
        for element in styles.iter(f"{{{namespaces['text']}}}p"):
            name = element.get(f"{{{namespaces['text']}}}style-name")
            self.assertTrue(name, "Unstyled header or footer text")
            self.assertIn(("paragraph", name), declarations)
            used_paragraph_styles.add(name)
        for name in expected_used_styles:
            self.assertIn(name, used_paragraph_styles)

    @staticmethod
    def spans(page):
        """Extract PDF text spans with their transformed coordinates and fonts."""
        values = []

        def visitor(text, cm, tm, font, size):
            """Collect the extracted PDF text with its position, font and size."""
            if text.strip():
                values.append((
                    text.strip(), tm[4] * cm[0] + tm[5] * cm[2] + cm[4],
                    tm[4] * cm[1] + tm[5] * cm[3] + cm[5],
                    font.get("/BaseFont", "") if font else "", size,
                ))

        page.extract_text(visitor_text=visitor)
        return values

    def test_budget_and_certification_template_footer_fields(self):
        """Sustituye los campos del pie en PDF y ODT, también en varias páginas."""
        import os
        import shutil
        import subprocess
        from tests._report_template import write_report_template
        from bc3_gui import ProjectItem
        from odt_reports import _tag
        from pypdf import PdfReader

        base = write_report_template(self.folder / "base.odt")
        template = self.folder / "footer.odt"
        with ZipFile(base) as source, ZipFile(template, "w") as target:
            for entry in source.infolist():
                data = source.read(entry.filename)
                if entry.filename == "styles.xml":
                    root = ElementTree.fromstring(data)
                    footer = root.find(f".//{_tag('style:footer')}")
                    footer.clear()
                    paragraph = ElementTree.SubElement(footer, _tag("text:p"))
                    paragraph.set(_tag("text:style-name"), "FooterText")
                    ElementTree.SubElement(paragraph, _tag("text:span")).text = "{{CAPI"
                    ElementTree.SubElement(paragraph, _tag("text:span")).text = "TULO}} - {{no_"
                    ElementTree.SubElement(paragraph, _tag("text:span")).text = "pagina}}"
                    data = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
                target.writestr(entry, data)
        self.app.report_settings.template_path = str(template)
        self.app.budget_items = [
            ProjectItem(
                code=f"P{index}", unit="m", summary=f"Partida {index}", chapter="01#",
                text="Descripción detallada para comprobar la paginación. " * 3,
                measurement=10, unit_price=10, certifications={"2026-10-01": 100},
            )
            for index in range(32)
        ]
        for kind, title in (("budget", "MEDICIONES"), ("certification", "RESUMEN DE CERTIFICACIÓN")):
            for output_format in ("pdf", "odt"):
                with self.subTest(kind=kind, output_format=output_format):
                    target = self.folder / f"{kind}.{output_format}"
                    if kind == "budget":
                        (write_pdf if output_format == "pdf" else write_report_odt)(
                            self.app, "Mediciones", target,
                        )
                    else:
                        (write_certification_pdf if output_format == "pdf" else write_certification_odt)(
                            self.app.budget_items, self.app._chapter_title, self.app._project_title(),
                            self.app.report_settings, CERTIFICATION_REPORT_NAMES[0],
                            target, "2026-10-01", 1, "Oct 26",
                        )
                    if output_format == "pdf":
                        pages = PdfReader(target).pages
                        if kind == "budget":
                            self.assertGreater(len(pages), 1)
                        for index, page in enumerate(pages, 1):
                            text = " ".join(page.extract_text().split())
                            footer = " ".join(span[0] for span in self.spans(page) if span[2] < 90)
                            self.assertIn(title, footer)
                            self.assertRegex(footer, rf" - {index}(?:\s|$)")
                            self.assertNotIn("{{", text)
                    else:
                        with ZipFile(target) as archive:
                            styles = ElementTree.fromstring(archive.read("styles.xml"))
                        footer = styles.find(f".//{_tag('style:footer')}")
                        self.assertIn(title, "".join(footer.itertext()))
                        self.assertNotIn("{{", "".join(footer.itertext()))
                        self.assertIsNotNone(footer.find(f".//{_tag('text:page-number')}"))
                        soffice = shutil.which("soffice") or str(
                            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
                            / "LibreOffice" / "program" / "soffice.exe"
                        )
                        if kind == "budget" and Path(soffice).is_file():
                            rendered = self.folder / "rendered"
                            rendered.mkdir()
                            subprocess.run(
                                [soffice, f"-env:UserInstallation={(self.folder / 'lo-profile').as_uri()}",
                                 "--headless", "--convert-to", "pdf", "--outdir", str(rendered), str(target)],
                                check=True, capture_output=True, timeout=90,
                            )
                            pages = PdfReader(rendered / "budget.pdf").pages
                            self.assertGreater(len(pages), 1)
                            for index, page in enumerate(pages, 1):
                                text = " ".join(page.extract_text().split())
                                self.assertIn(f"MEDICIONES - {index}", text)

        pdf = self.folder / "precios.pdf"
        write_pdf(self.app, "Cuadro de precios 1 y 2 por capítulos", pdf)
        section_footers = []
        for number, page in enumerate(PdfReader(pdf).pages, 1):
            footer = " ".join(span[0] for span in self.spans(page) if span[2] < 90)
            for section in (1, 2):
                if f"CUADRO DE PRECIOS {section}" in footer:
                    section_footers.append(section)
                    self.assertIn(f" - {number}", footer)
        self.assertIn(1, section_footers)
        self.assertIn(2, section_footers)
        odt = self.folder / "precios.odt"
        write_report_odt(self.app, "Cuadro de precios 1 y 2 por capítulos", odt)
        with ZipFile(odt) as archive:
            styles = ElementTree.fromstring(archive.read("styles.xml"))
        for section in (1, 2):
            page_name = "Standard" if section == 1 else "ProjectBudgetPricePage2"
            page = next(
                node for node in styles.iter(_tag("style:master-page"))
                if node.get(_tag("style:name")) == page_name
            )
            footer = page.find(_tag("style:footer"))
            self.assertIn(f"CUADRO DE PRECIOS {section}", "".join(footer.itertext()))
            self.assertIsNotNone(footer.find(f".//{_tag('text:page-number')}"))

    def test_budget_measurement_display_title_preserves_template_footer(self):
        """Identifica el informe en todas las páginas sin cambiar el pie de plantilla."""
        import os
        import shutil
        import subprocess
        from tests._report_template import write_report_template
        from bc3_gui import ProjectItem
        from odt_reports import _tag
        from pypdf import PdfReader

        base = write_report_template(self.folder / "base.odt")
        template = self.folder / "plantilla.odt"
        with ZipFile(base) as source, ZipFile(template, "w") as target:
            for entry in source.infolist():
                data = source.read(entry.filename)
                if entry.filename == "styles.xml":
                    root = ElementTree.fromstring(data)
                    footer = root.find(f".//{_tag('style:footer')}")
                    footer.clear()
                    ElementTree.SubElement(footer, _tag("text:p"), {
                        _tag("text:style-name"): "FooterText",
                    }).text = "{{capitulo}} - {{no_pagina}}"
                    data = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
                target.writestr(entry, data)
        self.app.report_settings.template_path = str(template)
        self.app.budget_items = [
            ProjectItem(
                code=f"P{index}", unit="m", summary=f"Partida {index}", chapter="01#",
                text="Descripción detallada para comprobar la paginación. " * 3,
                measurement=10, unit_price=10,
            )
            for index in range(32)
        ]
        pdf = self.folder / "presupuesto.pdf"
        odt = self.folder / "presupuesto.odt"
        write_pdf(self.app, "Presupuesto mediciones", pdf)
        write_report_odt(self.app, "Presupuesto mediciones", odt)
        with ZipFile(odt) as archive:
            styles = ElementTree.fromstring(archive.read("styles.xml"))
        title = next(
            paragraph for paragraph in styles.iter(_tag("text:p"))
            if paragraph.get(_tag("text:style-name")) == "ReportTitle"
        )
        self.assertEqual("".join(title.itertext()), "PRESUPUESTO Y MEDICIONES")
        footer = styles.find(f".//{_tag('style:footer')}")
        self.assertEqual("".join(footer.itertext()), "PRESUPUESTO - 1")
        self.assertIsNotNone(footer.find(f".//{_tag('text:page-number')}"))
        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        pdfs = [pdf]
        if Path(soffice).is_file():
            rendered = self.folder / "rendered"
            rendered.mkdir()
            subprocess.run(
                [soffice, f"-env:UserInstallation={(self.folder / 'lo-profile').as_uri()}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(rendered), str(odt)],
                check=True, capture_output=True, timeout=90,
            )
            pdfs.append(rendered / "presupuesto.pdf")
        for output in pdfs:
            pages = PdfReader(output).pages
            self.assertGreater(len(pages), 1)
            for number, page in enumerate(pages, 1):
                text = " ".join(page.extract_text().split())
                self.assertIn("PRESUPUESTO Y MEDICIONES", text)
                self.assertIn(f"PRESUPUESTO - {number}", text)

    def test_measurement_pdf_headers_are_readable_at_ten_points(self):
        """Conserva completas las etiquetas dimensionales en los informes reales."""
        from bc3_gui import MeasurementLine
        from pypdf import PdfReader
        from report_layout import ReportLayout

        self.app.budget_items[0].measurement_lines = [
            MeasurementLine(comment="Zona medida", units=1, length=2),
        ]
        for report in ("Mediciones", "Presupuesto mediciones"):
            with self.subTest(report=report):
                target = self.folder / "mediciones.pdf"
                write_pdf(self.app, report, target)
                spans = [span for page in PdfReader(target).pages for span in self.spans(page)]
                for label in ("COMENTARIO", "UDS", "LONGITUD", "ANCHURA", "ALTURA", "K", "PARCIAL"):
                    header = next(span for span in spans if span[0] == label and span[4] == 10)
                    self.assertIn("Bold", header[3])
                    if ReportLayout().bold_font == "ReportNarrowBold":
                        self.assertIn("ArialNarrow", header[3])

    def test_all_models_repeat_the_original_logo_and_use_real_bold_fonts(self):
        """Comprueba el logo de una plantilla elegida en todos los informes PDF."""
        from io import BytesIO
        from PIL import Image
        from pypdf import PdfReader
        from report_layout import _read_report_template
        from tests._report_template import write_report_template

        self.app.report_settings.template_path = str(write_report_template(self.folder / "template.odt"))
        template = _read_report_template(self.app.report_settings.template_path)
        footer = template[-1]
        with Image.open(BytesIO(template[0])) as logo:
            expected_logo_size = logo.size

        for index, name in enumerate((*REPORT_NAMES, *CERTIFICATION_REPORT_NAMES)):
            with self.subTest(name=name):
                target = self.folder / f"{index}.pdf"
                if index < len(REPORT_NAMES):
                    write_pdf(self.app, name, target)
                else:
                    write_certification_pdf(
                        self.app.budget_items, self.app._chapter_title, self.app._project_title(),
                        self.app.report_settings, name, target, "2026-10-01", 1, "Oct 26",
                    )
                reader = PdfReader(target)
                self.assertEqual(reader.metadata.author, "Autoria singular")
                report_text = "\n".join(page.extract_text() for page in reader.pages)
                self.assertIn("Autoria singular", report_text)
                self.assertIn(footer, report_text)
                for page in reader.pages:
                    self.assertEqual(len(page.images), 1)
                    self.assertEqual(page.images[0].image.size, expected_logo_size)
                    fonts = [font.get_object().get("/BaseFont", "") for font in page["/Resources"]["/Font"].values()]
                    self.assertTrue(any("Bold" in name for name in fonts))
                    self.assertTrue(any("Arial" in name or "Helvetica" in name for name in fonts))
                if name == "Cuadro de precios 1 y 2 por capítulos":
                    self.assertIn("CUADRO DE PRECIOS 1", reader.pages[0].extract_text())
                    second_price_page = next(
                        page.extract_text() for page in reader.pages[1:]
                        if "CUADRO DE PRECIOS 2" in page.extract_text()
                    )
                    self.assertNotIn("CUADRO DE PRECIOS 1", second_price_page)

    def test_all_budget_reports_export_as_editable_odt_documents(self):
        """Verify every budget report is written as a readable ODT document."""
        for index, name in enumerate(REPORT_NAMES):
            with self.subTest(name=name):
                target = self.folder / f"report-{index}.odt"
                write_report_odt(self.app, name, target)
                with ZipFile(target) as archive:
                    self.assertEqual(archive.namelist()[0], "mimetype")
                    self.assertEqual(archive.getinfo("mimetype").compress_type, ZIP_STORED)
                    self.assertEqual(archive.read("mimetype").decode(), "application/vnd.oasis.opendocument.text")
                    content = ElementTree.fromstring(archive.read("content.xml"))
                    styles = ElementTree.fromstring(archive.read("styles.xml"))
                    report_text = " ".join((*content.itertext(), *styles.itertext()))
                    expected_titles = {
                        "Cuadro de precios 1 y 2 por capítulos": "CUADRO DE PRECIOS 1",
                        "Mediciones": "MEDICIONES",
                        "Descompuestos": "CUADRO DE PRECIOS DESCOMPUESTOS",
                        "Materiales": "LISTADO ELEMENTALES VALORADOS",
                        "Precios Auxiliares": "CUADRO DE PRECIOS AUXILIARES",
                        "Presupuesto mediciones": "PRESUPUESTO",
                        "Presupuesto resumen": "RESUMEN DE PRESUPUESTO",
                    }
                    self.assertIn("Proyecto singular", report_text)
                    self.assertIn(expected_titles[name], report_text)
                    self.assert_odt_styles(
                        archive,
                        {"ReportTitle", "ProjectTitle"} |
                        ({"ChapterTitle", "TableItemTitle", "ItemDescription", "AmountInWords"}
                         if name == "Cuadro de precios 1 y 2 por capítulos" else set()),
                    )
                    self.assertIsNone(archive.testzip())

    def test_certification_reports_export_odt_with_the_shared_template(self):
        """Verify certification ODTs retain report data and use the shared template."""
        from odt_reports import _ODF_MIMETYPE, _tag
        from report_layout import _read_report_template
        from tests._report_template import write_report_template

        self.app.report_settings.template_path = str(write_report_template(self.folder / "template.odt"))
        footer = _read_report_template(self.app.report_settings.template_path)[-1]

        for index, name in enumerate(CERTIFICATION_REPORT_NAMES):
            with self.subTest(name=name):
                target = self.folder / f"certification-{index}.odt"
                write_certification_odt(
                    self.app.budget_items, self.app._chapter_title, self.app._project_title(),
                    self.app.report_settings, name, target, "2026-10-01", 1, "Oct 26",
                )
                with ZipFile(target) as archive:
                    self.assertEqual(archive.read("mimetype").decode(), _ODF_MIMETYPE)
                    content = ElementTree.fromstring(archive.read("content.xml"))
                    report_text = " ".join(content.itertext())
                    self.assertIn(
                        "Resumen singular" if name == CERTIFICATION_REPORT_NAMES[1]
                        else "Capitulo singular",
                        report_text,
                    )
                    self.assertIn("Pictures/report-template.jpg", archive.namelist())
                    styles = ElementTree.fromstring(archive.read("styles.xml"))
                    template_footer = styles.find(f".//{_tag('style:footer')}")
                    self.assertIn(footer, "".join(template_footer.itertext()))
                    self.assert_odt_styles(
                        archive,
                        {"ReportTitle", "ProjectTitle"} |
                        ({"ChapterTitle", "TableItemTitle", "ItemDescription"}
                         if name == CERTIFICATION_REPORT_NAMES[1] else set()),
                    )

    def test_work_item_units_are_printed_in_price_budget_and_certification_details(self):
        """Verify work-item units remain visible in item-level report templates."""
        from pypdf import PdfReader

        reports = (
            ("Cuadro de precios 1 y 2 por capítulos", False),
            ("Descompuestos", False),
            ("Presupuesto mediciones", False),
            (CERTIFICATION_REPORT_NAMES[1], True),
        )
        for index, (name, certification) in enumerate(reports):
            with self.subTest(name=name):
                target = self.folder / f"unit-{index}.pdf"
                if certification:
                    write_certification_pdf(
                        self.app.budget_items, self.app._chapter_title, self.app._project_title(),
                        self.app.report_settings, name, target, "2026-10-01", 1, "Oct 26",
                    )
                else:
                    write_pdf(self.app, name, target)
                report_text = "\n".join(page.extract_text() for page in PdfReader(target).pages)
                self.assertRegex(report_text, r"P1\s+m\s+Resumen singular")

    def test_descriptions_are_indented_and_item_summaries_are_bold(self):
        """Verify descriptions are indented and item summaries are bold."""
        from pypdf import PdfReader

        for certification in (False, True):
            with self.subTest(certification=certification):
                target = self.folder / f"indent-{certification}.pdf"
                if certification:
                    write_certification_pdf(
                        self.app.budget_items, self.app._chapter_title, "Proyecto singular",
                        self.app.report_settings, CERTIFICATION_REPORT_NAMES[1], target,
                        "2026-10-01", 1, "Oct 26",
                    )
                else:
                    write_pdf(self.app, "Cuadro de precios 1 y 2 por capítulos", target)
                spans = self.spans(PdfReader(target).pages[0])
                code = next(span for span in spans if span[0] == "P1")
                summary = next(span for span in spans if span[0] == "Resumen singular")
                description = next(span for span in spans if span[0].startswith("Descripcion singular"))
                from report_layout import LEFT_MARGIN
                self.assertAlmostEqual(code[1], LEFT_MARGIN, delta=0.1)
                self.assertAlmostEqual(description[1] - code[1], 57 if certification else 65, delta=0.1)
                self.assertIn("Bold", summary[3])
                self.assertNotIn("Bold", description[3])
                self.assertLess(description[2], summary[2])

    def test_numeric_columns_share_right_edge_and_economic_totals_are_bold(self):
        """Verify numeric columns share right edge and economic totals are bold."""
        from pypdf import PdfReader
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from report_layout import COLUMN_REFERENCE_WIDTH, CONTENT_WIDTH, LEFT_MARGIN, ReportLayout

        target = self.folder / "summary.pdf"
        write_pdf(self.app, "Presupuesto resumen", target)
        spans = self.spans(PdfReader(target).pages[0])
        layout = ReportLayout()
        amount = next(span for span in spans if span[0] == "143,99")
        tax = next(span for span in spans if span[0] == "24,99")
        self.assertIn("Bold", amount[3])
        self.assertNotIn("Bold", tax[3])
        expected_edge = LEFT_MARGIN + CONTENT_WIDTH * 468 / COLUMN_REFERENCE_WIDTH - 3
        self.assertAlmostEqual(amount[1] + stringWidth(amount[0], layout.bold_font, amount[4]),
                               expected_edge, delta=0.1)
        self.assertAlmostEqual(tax[1] + stringWidth(tax[0], layout.regular_font, tax[4]),
                               expected_edge, delta=0.1)
        label = next(span for span in spans if "Gastos generales" in span[0])
        self.assertGreater(label[1], LEFT_MARGIN + CONTENT_WIDTH * 0.45)

    def test_long_project_title_wraps_without_entering_the_body(self):
        """Verify long project title wraps without entering the body."""
        from pypdf import PdfReader

        self.app.project_title = "Proyecto con un nombre largo " * 25
        target = self.folder / "long-title.pdf"
        write_pdf(self.app, "Cuadro de precios 1 y 2 por capítulos", target)
        spans = self.spans(PdfReader(target).pages[0])
        title_lines = [span for span in spans if "Proyecto con" in span[0]]
        chapter = next(span for span in spans if span[0] == "Capitulo singular")
        self.assertGreater(len(title_lines), 1)
        self.assertGreater(min(span[2] for span in title_lines), chapter[2] + 8)

    def test_missing_default_report_template_generates_pdf_content(self):
        """Verify a missing default template still allows the PDF body to be generated."""
        target = self.folder / "missing-template.pdf"
        with patch("report_layout.DEFAULT_TEMPLATE_PATH", self.folder / "absent.odt"):
            write_pdf(self.app, "Presupuesto resumen", target)
        self.assertTrue(target.is_file())

    def test_price_list_two_identifies_configured_indirect_costs_separately(self):
        """Verify project overhead is named and quantified instead of hidden in grouped costs."""
        from bc3_gui import Bc3Dataset, Concept
        from pypdf import PdfReader

        dataset = Bc3Dataset.__new__(Bc3Dataset)
        dataset.concepts = {"MAT": Concept("MAT", "kg", "Material", 10, "3")}
        self.app.budget_dataset = dataset
        item = self.app.budget_items[0]
        item.decomposition = [("MAT", 1)]
        for percentage in (3, 7.5, 0):
            item.set_indirect_costs(percentage)
            for extension, writer in (("pdf", write_pdf), ("odt", write_report_odt)):
                with self.subTest(percentage=percentage, format=extension):
                    target = self.folder / f"overhead-{percentage}.{extension}"
                    writer(self.app, "Cuadro de precios 1 y 2 por capítulos", target)
                    if extension == "pdf":
                        text = "\n".join(page.extract_text() for page in PdfReader(target).pages[1:])
                    else:
                        with ZipFile(target) as archive:
                            content = ElementTree.fromstring(archive.read("content.xml"))
                            text = " ".join(content.itertext())
                    if percentage:
                        label = "Costes indirectos (3,00 %)" if percentage == 3 else "Costes indirectos (7,50 %)"
                        self.assertIn(label, text)
                        self.assertIn("0,30" if percentage == 3 else "0,75", text)
                    else:
                        self.assertNotIn("Costes indirectos (", text)
                    self.assertNotIn("Diferencia respecto al precio unitario", text)

    def test_budget_summary_totals_align_with_chapter_amount_column(self):
        """Verify all summary amounts end at the same column boundary in both formats."""
        from odt_reports import _tag
        from pypdf import PdfReader
        from report_layout import COLUMN_REFERENCE_WIDTH, CONTENT_WIDTH, LEFT_MARGIN, ReportLayout
        from reportlab.pdfbase.pdfmetrics import stringWidth

        target = self.folder / "aligned-summary.pdf"
        write_pdf(self.app, "Presupuesto resumen", target)
        spans = self.spans(PdfReader(target).pages[0])
        layout = ReportLayout()
        amounts = []
        for text, x, _, font, size in spans:
            if text in {"100,00", "13,00", "6,00", "19,00", "119,00", "24,99", "143,99"} and (
                x < LEFT_MARGIN + CONTENT_WIDTH * 468 / COLUMN_REFERENCE_WIDTH
            ):
                name = layout.bold_font if "Bold" in font else layout.regular_font
                amounts.append(x + stringWidth(text, name, size))
        self.assertEqual(len(amounts), 8)
        for boundary in amounts[1:]:
            self.assertAlmostEqual(boundary, amounts[0], delta=0.1)

        target = self.folder / "aligned-summary.odt"
        write_report_odt(self.app, "Presupuesto resumen", target)
        with ZipFile(target) as archive:
            content = ElementTree.fromstring(archive.read("content.xml"))
        widths = {
            style.get(_tag("style:name")):
            float(style.find(_tag("style:table-column-properties")).get(
                _tag("style:column-width"),
            )[:-2])
            for style in content.iter(_tag("style:style"))
            if style.get(_tag("style:family")) == "table-column"
        }
        tables = list(content.iter(_tag("table:table")))
        self.assertEqual(len(tables), 8)
        boundaries = []
        for table in tables:
            columns = table.findall(_tag("table:table-column"))
            self.assertEqual(len(columns), 4)
            boundaries.append(sum(
                widths[column.get(_tag("table:style-name"))] for column in columns[:3]
            ))
        for boundary in boundaries[1:]:
            self.assertAlmostEqual(boundary, boundaries[0], places=3)

    def test_certification_headers_totals_and_signatures_in_pdf_and_rendered_odt(self):
        """Check unbroken headings, amount alignment and paired electronic signatures."""
        import os
        import shutil
        import subprocess
        from pypdf import PdfReader
        from report_layout import COLUMN_REFERENCE_WIDTH, CONTENT_WIDTH, LEFT_MARGIN, ReportLayout
        from reportlab.pdfbase.pdfmetrics import stringWidth

        settings = self.app.report_settings
        settings.contractor = "Constructora singular"
        settings.contractor_representative = "Responsable singular"
        settings.role = "Ingeniero municipal"
        for index, name in enumerate(CERTIFICATION_REPORT_NAMES):
            args = (self.app.budget_items, self.app._chapter_title, self.app.project_title,
                    settings, name)
            for extension, writer in (("pdf", write_certification_pdf),
                                      ("odt", write_certification_odt)):
                writer(*args, self.folder / f"cert-check-{index}.{extension}",
                       "2026-10-01", 1, "Oct 26")
        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        variants = [("PDF", self.folder)]
        if Path(soffice).is_file():
            converted = self.folder / "rendered"
            converted.mkdir()
            subprocess.run(
                [soffice, f"-env:UserInstallation={(self.folder / 'cert-lo-profile').as_uri()}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(converted),
                 *[str(self.folder / f"cert-check-{index}.odt") for index in range(2)]],
                check=True, capture_output=True, timeout=90,
            )
            variants.append(("ODT", converted))
        layout = ReportLayout(certification=True)
        for variant, folder in variants:
            for index in range(2):
                with self.subTest(format=variant, detail=index):
                    reader = PdfReader(folder / f"cert-check-{index}.pdf")
                    spans = [span for page in reader.pages for span in self.spans(page)]
                    texts = [span[0] for span in spans]
                    expected = ("LONGITUD", "ANCHURA") if index else ("CERTIFICADO",)
                    for word in expected:
                        self.assertTrue(any(word in text.split() for text in texts), word)
                    company = next(span for span in spans if span[0] == settings.contractor)
                    person = next(span for span in spans if span[0] == settings.contractor_representative)
                    administration = next(span for span in spans if span[0] == settings.author)
                    self.assertLess(company[1], LEFT_MARGIN + CONTENT_WIDTH / 2)
                    self.assertGreater(administration[1], LEFT_MARGIN + CONTENT_WIDTH / 2)
                    self.assertGreater(person[2], company[2])
                    signature = [span for span in spans if span[0] == settings.signature]
                    self.assertEqual(len(signature), 2)
                    self.assertTrue(any(span[1] < LEFT_MARGIN + CONTENT_WIDTH / 2 and
                                        span[2] < company[2] for span in signature))
                    if not index:
                        boundaries = []
                        for text, x, _, font, size in spans:
                            if text in {"100,00", "13,00", "6,00", "19,00", "119,00", "0,00",
                                        "24,99", "143,99"} and (
                                x < LEFT_MARGIN + CONTENT_WIDTH * 435 / COLUMN_REFERENCE_WIDTH
                            ):
                                font_name = layout.bold_font if "Bold" in font else layout.regular_font
                                boundaries.append(x + stringWidth(text, font_name, size))
                        self.assertEqual(len(boundaries), 10)
                        for boundary in boundaries:
                            self.assertAlmostEqual(boundary, boundaries[0], delta=0.3)

    def test_deviation_reports_share_template_and_paginate_with_all_rows(self):
        """Export the monthly comparison, pending items, totals and justifications."""
        from dataclasses import replace
        from odt_reports import _tag
        from pypdf import PdfReader
        from tests._report_template import write_report_template

        self.app.report_settings.template_path = str(write_report_template(self.folder / "template.odt"))
        original = self.app.budget_items[0]
        items = [replace(
            original, code=f"DEV{index:03}", summary=f"Partida desviada {index:03}",
            certifications={"2026-10-01": 120} if index % 2 == 0 else {},
            certification_plans={"2026-10-01": 100},
            certification_justifications={"2026-10-01": f"Motivo <especial> & revision {index:03}"},
        ) for index in range(60)]
        for extension, writer in (("pdf", write_certification_pdf), ("odt", write_certification_odt)):
            target = self.folder / f"deviations.{extension}"
            writer(items, self.app._chapter_title, self.app.project_title,
                   self.app.report_settings, DEVIATION_REPORT_NAME, target,
                   "2026-10-01", 1, "Oct 26", planned_amounts=[120] * len(items))
            if extension == "pdf":
                reader = PdfReader(target)
                self.assertGreater(len(reader.pages), 1)
                text = "\n".join(page.extract_text() for page in reader.pages)
                for page in reader.pages:
                    self.assertIn("INFORME DE DESVIACIONES", page.extract_text())
                    self.assertEqual(len(page.images), 1)
            else:
                with ZipFile(target) as archive:
                    self.assert_odt_styles(archive)
                    content = ElementTree.fromstring(archive.read("content.xml"))
                    self.assertIsNotNone(content.find(f".//{_tag('table:table-header-rows')}"))
                    text = " ".join(content.itertext())
            for expected in ("DEV000", "DEV059", "6.000,00", "3.600,00", "-2.400,00",
                             "Motivo <especial> & revision 059"):
                self.assertIn(expected, text)

    def test_material_group_subtotals_use_chapter_background_in_pdf_and_odt(self):
        """Verify group subtotal rows are colored without coloring normal material rows."""
        from bc3_gui import Bc3Dataset, Concept
        from odt_reports import _tag
        from pypdf import PdfReader

        dataset = Bc3Dataset.__new__(Bc3Dataset)
        dataset.concepts = {
            "AAA1": Concept("AAA1", "kg", "Material uno", 2, "3"),
            "BBB1": Concept("BBB1", "kg", "Material dos", 3, "3"),
        }
        self.app.budget_dataset = dataset
        self.app.budget_items[0].decomposition = [("AAA1", 1), ("BBB1", 1)]
        for extension, writer in (("pdf", write_pdf), ("odt", write_report_odt)):
            target = self.folder / f"group-colors.{extension}"
            writer(self.app, "Materiales", target)
            if extension == "pdf":
                page = PdfReader(target).pages[0]
                text = page.extract_text()
                self.assertIn("Grupo AAA", text)
                self.assertIn("Grupo BBB", text)
                self.assertIn(b".780392 .815686 .87451 rg", page.get_contents().get_data())
            else:
                with ZipFile(target) as archive:
                    content = ElementTree.fromstring(archive.read("content.xml"))
                    for row in content.iter(_tag("table:table-row")):
                        text = " ".join(row.itertext())
                        if "Grupo " in text:
                            self.assertTrue(all(
                                cell.get(_tag("table:style-name")).startswith("ChapterCell")
                                for cell in row
                            ))
                        elif "Material uno" in text or "Material dos" in text:
                            self.assertTrue(all(
                                cell.get(_tag("table:style-name")).startswith("BodyCell")
                                for cell in row
                            ))

    def test_chapters_start_close_to_header_without_overlapping_long_project_titles(self):
        """Verify chapter spacing follows the actual header height, not a large fixed gap."""
        from pypdf import PdfReader

        for project_title in (
            "Proyecto singular",
            "Proyecto con un nombre largo que ocupa varias líneas " * 8,
        ):
            with self.subTest(project_title=project_title):
                self.app.project_title = project_title
                target = self.folder / "chapter-spacing.pdf"
                write_pdf(self.app, "Mediciones", target)
                spans = self.spans(PdfReader(target).pages[0])
                column_heading = next(span for span in spans if span[0] == "RESUMEN")
                chapter = next(span for span in spans if span[0] == "Capitulo singular")
                gap = column_heading[2] - chapter[2]
                self.assertGreaterEqual(gap, 14)
                self.assertLessEqual(gap, 40)

    def test_measurement_report_lists_chapters_dimensions_and_totals_without_prices(self):
        """Verify both formats report measured quantities, not budget or certification costs."""
        from bc3_gui import MeasurementLine, ProjectItem
        from pypdf import PdfReader

        self.assertEqual(REPORT_NAMES[0], "Mediciones")
        self.app.chapter_order = ["02#", "01#"]
        self.app.chapter_titles["02#"] = "Segundo capitulo"
        measured = self.app.budget_items[0]
        measured.measurement_lines = [
            MeasurementLine(
                comment="Zona norte", units=2, length=3.25, width=0.5, height=2, k=1.2,
            ),
            MeasurementLine(comment="Deduccion hueco", units=-1, length=0.8),
            MeasurementLine(comment="Nota sin dimensiones"),
        ]
        measured.recalculate_measurement()
        measured.unit_price = 9876.54
        self.app.budget_items.append(ProjectItem(
            code="MANUAL", chapter="02#", unit="ud", summary="Medicion sin desglose",
            measurement=12.345, unit_price=8765.43,
        ))
        for extension, writer in (("pdf", write_pdf), ("odt", write_report_odt)):
            with self.subTest(format=extension):
                target = self.folder / f"measurements.{extension}"
                writer(self.app, "Mediciones", target)
                if extension == "pdf":
                    reader = PdfReader(target)
                    self.assertEqual(len(reader.pages), 2)
                    text = "\n".join(page.extract_text() for page in reader.pages)
                else:
                    with ZipFile(target) as archive:
                        content = ElementTree.fromstring(archive.read("content.xml"))
                        styles = ElementTree.fromstring(archive.read("styles.xml"))
                        text = " ".join((*content.itertext(), *styles.itertext()))
                        self.assert_odt_styles(archive)
                for expected in (
                    "MEDICIONES", "CAP. 02", "Segundo capitulo", "CAP. 01",
                    "Capitulo singular", "MANUAL", "ud", "m", "Resumen singular",
                    "Descripcion singular para verificar la sangria.",
                    "COMENTARIO", "UDS", "LONGITUD", "ANCHURA", "ALTURA", "PARCIAL",
                    "Zona norte", "Deduccion hueco", "Nota sin dimensiones",
                    "1,200", "7,800", "-0,800", "7,000", "12,345", "MEDICIÓN TOTAL",
                ):
                    self.assertIn(expected, text)
                self.assertLess(text.index("Segundo capitulo"), text.index("Capitulo singular"))
                for forbidden in (
                    "PRECIO", "IMPORTE", "EJECUCIÓN MATERIAL", "9.876,54", "8.765,43",
                    "Sin descomposición", "Importes",
                ):
                    self.assertNotIn(forbidden, text)

    def test_odt_uses_pdf_typography_columns_and_standard_page_margins(self):
        """Verify editable styles reproduce PDF metrics rather than generic defaults."""
        from odt_reports import _tag
        from report_layout import CONTENT_WIDTH, LEFT_MARGIN, PAGE_MARGIN, ReportLayout
        from tests._report_template import write_report_template

        self.app.report_settings.template_path = str(write_report_template(self.folder / "template.odt"))
        for certification in (False, True):
            with self.subTest(certification=certification):
                target = self.folder / f"metrics-{certification}.odt"
                if certification:
                    write_certification_odt(
                        self.app.budget_items, self.app._chapter_title, self.app._project_title(),
                        self.app.report_settings, CERTIFICATION_REPORT_NAMES[1], target,
                        "2026-10-01", 1, "Oct 26",
                    )
                else:
                    write_report_odt(self.app, "Presupuesto mediciones", target)
                layout = ReportLayout(certification=certification)
                with ZipFile(target) as archive:
                    styles = ElementTree.fromstring(archive.read("styles.xml"))
                    content = ElementTree.fromstring(archive.read("content.xml"))
                    declarations = {
                        element.get(_tag("style:name")): element
                        for element in styles.iter(_tag("style:style"))
                    }
                    for name, pdf in (
                        ("ReportTitle", layout.title_style),
                        ("ProjectTitle", layout.project_style),
                        ("ItemDescription", layout.description_style),
                        ("TableText", layout.normal),
                        ("TableItemTitle", layout.item_summary),
                    ):
                        style = declarations[name]
                        text = style.find(_tag("style:text-properties"))
                        paragraph = style.find(_tag("style:paragraph-properties"))
                        self.assertEqual(text.get(_tag("fo:font-size")), f"{pdf.fontSize}pt")
                        self.assertEqual(paragraph.get(_tag("fo:line-height")), f"{pdf.leading}pt")
                        self.assertEqual(paragraph.get(_tag("fo:margin-left")), f"{pdf.leftIndent}pt")
                    page = styles.find(f".//{_tag('style:page-layout-properties')}")
                    self.assertAlmostEqual(float(page.get(_tag("fo:margin-left"))[:-2]), PAGE_MARGIN)
                    self.assertAlmostEqual(float(page.get(_tag("fo:margin-right"))[:-2]), PAGE_MARGIN)
                    self.assertEqual(page.get(_tag("fo:margin-top")), "2.5cm")
                    self.assertEqual(page.get(_tag("fo:margin-bottom")), "2.5cm")
                    widths = [
                        float(element.get(_tag("style:width"))[:-2])
                        for element in content.iter(_tag("style:table-properties"))
                    ]
                    self.assertTrue(widths)
                    for width in widths:
                        self.assertAlmostEqual(width, CONTENT_WIDTH, places=3)
                    logo = styles.find(f".//{_tag('draw:frame')}")
                    self.assertEqual(logo.get(_tag("text:anchor-type")), "paragraph")
                    self.assertNotIn(_tag("text:anchor-page-number"), logo.attrib)
                    self.assertEqual(logo.get(_tag("svg:x")), "0pt")
                    self.assertEqual(logo.get(_tag("svg:y")), "0pt")
                    self.assert_odt_styles(archive)

    def test_template_header_text_and_frame_are_preserved_in_pdf_and_odt(self):
        """Preserve template tables, text and image frames in both report formats."""
        from copy import deepcopy
        from odt_reports import _tag
        from pypdf import PdfReader
        from tests._report_template import write_report_template

        marker = "TEXTO DE CABECERA PERSONALIZADO"
        footer_marker = "TEXTO DE PIE PERSONALIZADO"
        template = self.folder / "custom-header.odt"
        source_template = write_report_template(self.folder / "source-template.odt")
        with ZipFile(source_template) as source, ZipFile(template, "w") as target:
            for entry in source.infolist():
                data = source.read(entry.filename)
                if entry.filename == "styles.xml":
                    root = ElementTree.fromstring(data)
                    automatic = root.find(_tag("office:automatic-styles"))
                    table_style = ElementTree.SubElement(automatic, _tag("style:style"), {
                        _tag("style:name"): "TestHeaderTable", _tag("style:family"): "table",
                    })
                    ElementTree.SubElement(table_style, _tag("style:table-properties"), {
                        _tag("style:width"): "16cm",
                    })
                    column_style = ElementTree.SubElement(automatic, _tag("style:style"), {
                        _tag("style:name"): "TestHeaderColumn", _tag("style:family"): "table-column",
                    })
                    ElementTree.SubElement(column_style, _tag("style:table-column-properties"), {
                        _tag("style:column-width"): "16cm",
                    })
                    header = root.find(f".//{_tag('style:header')}")
                    paragraph = header.find(f".//{_tag('text:p')}")
                    header.remove(paragraph)
                    table = ElementTree.Element(_tag("table:table"), {
                        _tag("table:name"): "Cabecera", _tag("table:style-name"): "TestHeaderTable",
                    })
                    ElementTree.SubElement(table, _tag("table:table-column"), {
                        _tag("table:style-name"): "TestHeaderColumn",
                    })
                    row = ElementTree.SubElement(table, _tag("table:table-row"))
                    cell = ElementTree.SubElement(row, _tag("table:table-cell"), {
                        _tag("office:value-type"): "string",
                    })
                    cell.append(paragraph)
                    header.insert(0, table)
                    span = header.find(f".//{_tag('text:span')}")
                    span.text = marker
                    frame = header.find(f".//{_tag('draw:frame')}")
                    frame.set(_tag("svg:x"), "9cm")
                    frame.set(_tag("draw:name"), "MarcoPersonalizado")
                    footer = root.find(f".//{_tag('style:footer')}")
                    footer_paragraph = footer.find(f".//{_tag('text:p')}")
                    ElementTree.SubElement(footer_paragraph, _tag("text:span")).text = footer_marker
                    footer_frame = deepcopy(frame)
                    footer_frame.set(_tag("draw:name"), "MarcoPiePersonalizado")
                    footer_frame.set(_tag("svg:x"), "1cm")
                    footer_paragraph.append(footer_frame)
                    data = ElementTree.tostring(root, encoding="utf-8")
                target.writestr(entry, data)

        self.app.report_settings.template_path = str(template)
        pdf = self.folder / "custom-header.pdf"
        write_pdf(self.app, "Presupuesto resumen", pdf)
        reader = PdfReader(pdf)
        pdf_text = "\n".join(page.extract_text() for page in reader.pages)
        self.assertIn(marker, pdf_text)
        self.assertIn(footer_marker, pdf_text)
        image_draws = reader.pages[0].get_contents().get_data().count(b" Do")
        self.assertGreaterEqual(image_draws, 2)

        odt = self.folder / "custom-header-output.odt"
        write_report_odt(self.app, "Presupuesto resumen", odt)
        with ZipFile(odt) as archive:
            styles = ElementTree.fromstring(archive.read("styles.xml"))
            header = styles.find(f".//{_tag('style:header')}")
            self.assertIn(marker, " ".join(header.itertext()))
            table = header.find(f".//{_tag('table:table')}")
            self.assertIsNotNone(table)
            frame = table.find(f".//{_tag('draw:frame')}")
            self.assertEqual(frame.get(_tag("draw:name")), "MarcoPersonalizado")
            self.assertEqual(frame.get(_tag("svg:x")), "9cm")
            footer = styles.find(f".//{_tag('style:footer')}")
            self.assertIn(footer_marker, " ".join(footer.itertext()))
            self.assertEqual(
                footer.find(f".//{_tag('draw:frame')}").get(_tag("draw:name")),
                "MarcoPiePersonalizado",
            )
            self.assertTrue(any(name.startswith("Pictures/report-template") for name in archive.namelist()))
            self.assert_odt_styles(archive)

    def test_logo_size_date_and_measurement_alignment_on_continuation_pages(self):
        """Check actual multipage output repeats a correctly sized header and aligned totals."""
        import os
        import shutil
        import subprocess
        from datetime import date
        from math import hypot
        from bc3_gui import MeasurementLine, ProjectItem
        from odt_reports import _tag
        from pypdf import PdfReader
        from report_layout import _template_length_to_points
        from tests._report_template import write_report_template

        template = self.folder / "custom-logo.odt"
        source_template = write_report_template(self.folder / "source-template.odt")
        with ZipFile(source_template) as source, ZipFile(template, "w") as target:
            for entry in source.infolist():
                data = source.read(entry.filename)
                if entry.filename == "styles.xml":
                    root = ElementTree.fromstring(data)
                    frame = root.find(f".//{_tag('style:header')}//{_tag('draw:frame')}")
                    frame.set(_tag("svg:width"), "4cm")
                    frame.set(_tag("svg:height"), "2.4cm")
                    data = ElementTree.tostring(root, encoding="utf-8")
                target.writestr(entry, data)
        self.app.report_settings.template_path = str(template)
        self.app.budget_items = [
            ProjectItem(
                code=f"P{index}", chapter="01#", unit="m", summary=f"Resumen numero {index}",
                text="Descripcion de la partida para comprobar la continuidad de las paginas.",
                measurement=7, unit_price=10,
                measurement_lines=[
                    MeasurementLine(comment="Medicion positiva", units=2, length=3.5),
                ],
            )
            for index in range(24)
        ]
        reference = self.folder / "multipage-reference.pdf"
        editable = self.folder / "multipage.odt"
        write_pdf(self.app, "Mediciones", reference)
        write_report_odt(self.app, "Mediciones", editable)
        with ZipFile(editable) as archive:
            styles = ElementTree.fromstring(archive.read("styles.xml"))
            for frame in styles.findall(f".//{_tag('style:header')}//{_tag('draw:frame')}"):
                self.assertAlmostEqual(_template_length_to_points(frame.get(_tag("svg:width"))),
                                       _template_length_to_points("4cm"), delta=0.01)
                self.assertAlmostEqual(_template_length_to_points(frame.get(_tag("svg:height"))),
                                       _template_length_to_points("2.4cm"), delta=0.01)

        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        documents = [reference]
        if Path(soffice).is_file():
            subprocess.run(
                [soffice, f"-env:UserInstallation={(self.folder / 'logo-profile').as_uri()}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(self.folder), str(editable)],
                check=True, capture_output=True, timeout=90,
            )
            documents.append(editable.with_suffix(".pdf"))
        for document in documents:
            with self.subTest(format=document.name):
                reader = PdfReader(document)
                self.assertGreater(len(reader.pages), 1)
                partial_count = 0
                total_count = 0
                for page in reader.pages:
                    self.assertEqual(len(page.images), 1)
                    spans = self.spans(page)
                    text = page.extract_text()
                    self.assertIn(f"Proyecto singular · {date.today():%d/%m/%Y}", text)
                    dimensions = []

                    def image_size(operator, operands, cm, tm):
                        """Collect the physical dimensions of images painted on the page."""
                        if operator == b"Do":
                            dimensions.append((hypot(cm[0], cm[1]), hypot(cm[2], cm[3])))

                    page.extract_text(visitor_operand_before=image_size)
                    self.assertTrue(any(
                        abs(width - _template_length_to_points("4cm")) < 0.1 and
                        abs(height - _template_length_to_points("2.4cm")) < 0.1
                        for width, height in dimensions
                    ), dimensions)
                    partials = [span for span in spans if span[0] == "7,000"]
                    partial_count += len(partials)
                    if partials:
                        self.assertLess(max(span[1] for span in partials) - min(span[1] for span in partials), 0.2)
                    for total in (span for span in spans if span[0] == "MEDICIÓN TOTAL"):
                        total_count += 1
                        values = [span for span in partials if abs(span[2] - total[2]) < 1]
                        self.assertEqual(len(values), 1)
                        self.assertTrue(any(
                            span[0] == "m" and span[1] > values[0][1] and
                            abs(span[2] - total[2]) < 1 for span in spans
                        ))
                self.assertGreater(partial_count, 0)
                self.assertGreater(total_count, 0)

    def test_rendered_odt_stays_close_to_pdf_positions_sizes_and_pagination(self):
        """Compare real Writer output against PDF layouts when LibreOffice is installed."""
        import os
        import shutil
        import subprocess
        from pypdf import PdfReader
        from report_layout import PAGE_MARGIN, PAGE_WIDTH

        soffice = shutil.which("soffice") or str(
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "LibreOffice" / "program" / "soffice.exe"
        )
        if not Path(soffice).is_file():
            self.skipTest("LibreOffice no está instalado para comprobar el ODT renderizado.")
        cases = [
            ("summary", "Presupuesto resumen"),
            ("details", "Presupuesto mediciones"),
            ("prices", "Cuadro de precios 1 y 2 por capítulos"),
            ("measurements", "Mediciones"),
            ("certification", CERTIFICATION_REPORT_NAMES[1]),
        ]
        for key, name in cases:
            if key == "certification":
                args = (
                    self.app.budget_items, self.app._chapter_title, self.app._project_title(),
                    self.app.report_settings, name,
                )
                write_certification_pdf(*args, self.folder / f"{key}-reference.pdf", "2026-10-01", 1, "Oct 26")
                write_certification_odt(*args, self.folder / f"{key}.odt", "2026-10-01", 1, "Oct 26")
            else:
                write_pdf(self.app, name, self.folder / f"{key}-reference.pdf")
                write_report_odt(self.app, name, self.folder / f"{key}.odt")
        subprocess.run(
            [soffice, f"-env:UserInstallation={(self.folder / 'lo-profile').as_uri()}",
             "--headless", "--convert-to", "pdf", "--outdir", str(self.folder),
             *[str(self.folder / f"{key}.odt") for key, _ in cases]],
            check=True, capture_output=True, timeout=90,
        )
        for key, _ in cases:
            with self.subTest(report=key):
                reference = PdfReader(self.folder / f"{key}-reference.pdf")
                rendered = PdfReader(self.folder / f"{key}.pdf")
                self.assertEqual(len(rendered.pages), len(reference.pages))
                for pdf_page, odt_page in zip(reference.pages, rendered.pages):
                    self.assertEqual(len(odt_page.images), len(pdf_page.images))
                    actual = self.spans(odt_page)
                    for text, x, y, _, size in self.spans(pdf_page):
                        if text not in {
                            "Resumen singular", "Capitulo singular", "Autoria singular",
                            "Descripcion singular para verificar la sangria.",
                        } and not text.startswith("Proyecto singular"):
                            continue
                        matches = [span for span in actual if span[0] == text]
                        self.assertTrue(matches, text)
                        closest = min(matches, key=lambda span: abs(span[2] - y))
                        self.assertAlmostEqual(closest[1], x, delta=3, msg=text)
                        self.assertAlmostEqual(closest[2], y, delta=3, msg=text)
                        self.assertAlmostEqual(closest[4], size, delta=0.1, msg=text)
                    for _, x, y, _, _ in actual:
                        self.assertGreaterEqual(x, PAGE_MARGIN - 1)
                        self.assertLessEqual(x, PAGE_WIDTH - PAGE_MARGIN + 1)
                        self.assertGreaterEqual(y, PAGE_MARGIN - 1)
                        self.assertLessEqual(y, float(odt_page.mediabox.height) - PAGE_MARGIN + 1)

    def test_template_header_and_footer_borders_are_preserved_in_odt_and_pdf(self):
        """Verify inherited template rules retain their width, color and placement."""
        from report_layout import _read_report_template_borders
        from pypdf import PdfReader
        from tests._report_template import write_report_template

        style_ns = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
        text_ns = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
        fo_ns = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
        template = self.folder / "borders.odt"
        source_template = write_report_template(self.folder / "source-template.odt")
        with ZipFile(source_template) as source, ZipFile(template, "w") as target:
            for entry in source.infolist():
                data = source.read(entry.filename)
                if entry.filename == "styles.xml":
                    root = ElementTree.fromstring(data)
                    styles = root.find("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}styles")
                    for section, edge, border in (
                        ("header", "bottom", "1.5pt dashed #123456"),
                        ("footer", "top", "2pt solid #654321"),
                    ):
                        parent = ElementTree.SubElement(styles, f"{{{style_ns}}}style", {
                            f"{{{style_ns}}}name": f"Test{section}Base",
                            f"{{{style_ns}}}family": "paragraph",
                        })
                        ElementTree.SubElement(parent, f"{{{style_ns}}}paragraph-properties", {
                            f"{{{fo_ns}}}border-{edge}": border,
                        })
                        ElementTree.SubElement(styles, f"{{{style_ns}}}style", {
                            f"{{{style_ns}}}name": f"Test{section}",
                            f"{{{style_ns}}}family": "paragraph",
                            f"{{{style_ns}}}parent-style-name": f"Test{section}Base",
                        })
                        paragraphs = root.findall(f".//{{{style_ns}}}{section}/{{{text_ns}}}p")
                        for paragraph in paragraphs:
                            paragraph.set(f"{{{text_ns}}}style-name", f"Test{section}")
                    data = ElementTree.tostring(root, encoding="utf-8")
                target.writestr(entry, data)
        self.app.report_settings.template_path = str(template)
        self.assertEqual(_read_report_template_borders(str(template)), {
            "header": {"bottom": "1.5pt dashed #123456"},
            "footer": {"top": "2pt solid #654321"},
        })
        odt = self.folder / "borders.odt.report.odt"
        write_report_odt(self.app, "Presupuesto resumen", odt)
        with ZipFile(odt) as archive:
            styles = ElementTree.fromstring(archive.read("styles.xml"))
            for name, edge, expected in (
                ("ReportHeader", "bottom", "1.5pt dashed #123456"),
                ("FooterText", "top", "2pt solid #654321"),
            ):
                style = next(
                    element for element in styles.iter(f"{{{style_ns}}}style")
                    if element.get(f"{{{style_ns}}}name") == name
                )
                properties = style.find(f"{{{style_ns}}}paragraph-properties")
                self.assertEqual(properties.get(f"{{{fo_ns}}}border-{edge}"), expected)
        pdf = self.folder / "borders.pdf"
        write_pdf(self.app, "Presupuesto resumen", pdf)
        for page in PdfReader(pdf).pages:
            commands = page.get_contents().get_data()
            self.assertIn(b"1.5 w", commands)
            self.assertIn(b"2 w", commands)
            self.assertIn(b"[4.5 3] 0 d", commands)
            self.assertIn(b".070588 .203922 .337255 RG", commands)
            self.assertIn(b".396078 .262745 .129412 RG", commands)

    def test_template_without_borders_does_not_add_header_or_footer_rules(self):
        """Verify templates without paragraph borders retain their original appearance."""
        from report_layout import _read_report_template_borders
        from tests._report_template import write_report_template

        fo_ns = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
        template = self.folder / "no-borders.odt"
        source_template = write_report_template(self.folder / "source-template.odt")
        with ZipFile(source_template) as source, ZipFile(template, "w") as target:
            for entry in source.infolist():
                data = source.read(entry.filename)
                if entry.filename == "styles.xml":
                    root = ElementTree.fromstring(data)
                    for element in root.iter():
                        for attribute in list(element.attrib):
                            if attribute.startswith(f"{{{fo_ns}}}border"):
                                element.set(attribute, "none")
                    data = ElementTree.tostring(root, encoding="utf-8")
                target.writestr(entry, data)
        self.assertEqual(
            _read_report_template_borders(str(template)), {"header": {}, "footer": {}},
        )
        self.app.report_settings.template_path = str(template)
        target = self.folder / "without-lines.odt"
        write_report_odt(self.app, "Presupuesto resumen", target)
        with ZipFile(target) as archive:
            styles = ElementTree.fromstring(archive.read("styles.xml"))
            style_ns = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
            for element in styles.iter(f"{{{style_ns}}}style"):
                if element.get(f"{{{style_ns}}}name") in {"ReportHeader", "FooterText"}:
                    self.assertFalse(any(
                        attribute.startswith(f"{{{fo_ns}}}border")
                        for child in element for attribute in child.attrib
                    ))


if __name__ == "__main__":
    unittest.main()
