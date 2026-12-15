"""Pruebas sin pantalla del frontend principal PySide6."""
from __future__ import annotations

import json
import csv
import os
from datetime import date
from pathlib import Path
import shutil
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFileSystemModel, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSplashScreen, QSplitter, QToolButton, QTreeView, QVBoxLayout,
)
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QStyle
from PySide6.QtTest import QTest

import qt_app
from budget_core import Bc3Dataset, Concept, MeasurementLine
from budget_core import ProjectItem
from budget_project import read_project, write_project
from budget_qt_settings import SettingsDialog
from budget_qt_window import BudgetMainWindow
from budget_reference_cache import load_reference_copy, reference_cache_path
from budget_qt_theme import apply_theme
from budget_reports import REPORT_NAMES, ReportSettings
from project_backups import project_backup_directory, restore_project_backup
from collaborative_storage import CollaborativeProjectStore
from localization import get_language, set_language
from qt_localization import (
    apply_button_language, get_document_save_path, localize_button,
)
from tools._shared.reference_pill import ReferencePill
from tools.redaccion.price_justification.qt_window import PriceJustificationWindowQt
from tools.redaccion.rcd import RCD_BUDGET_SOURCE
from tools.redaccion.rcd.qt_window import RcdWindowQt
from tools.redaccion.safety_health import SAFETY_BUDGET_SOURCE, proposed_lines, serialize_state
from tools.redaccion.safety_health.qt_window import (
    ChapterSelectionDialogQt,
    ExternalConditionsDialogQt,
    SafetyHealthWindowQt,
)
from tools.redaccion.pptp.qt_window import PptpWindowQt
from tools.seguimiento.certifications.qt_window import CertificationWindowQt
from tools.redaccion.planning.qt_window import GanttPreviewDialogQt, PlanningWindowQt
from tools.seguimiento.invoicing import Invoice, InvoiceLine, InvoiceState
from tools.seguimiento.invoicing.qt_window import InvoicingWindowQt
from reference_search import ReferenceEntry, load_reference_entries
from reference_search_qt import ReferenceSearchWindowQt
from decimal import Decimal


ROOT = Path(__file__).resolve().parent.parent


class BudgetQtWindowTests(unittest.TestCase):
    """Comprueba el ciclo mínimo de importación y persistencia Qt."""

    @classmethod
    def setUpClass(cls) -> None:
        """Crea una única aplicación Qt para las ventanas de prueba."""
        cls.application = QApplication.instance() or QApplication([])

    def test_startup_image_is_wider_with_transparent_corners(self) -> None:
        """La imagen se amplía sin deformarse ni perder las esquinas transparentes."""
        splash = qt_app.show_startup_splash(self.application)
        self.assertIsNotNone(splash)
        self.addCleanup(splash.close)
        image = splash.pixmap().toImage()
        self.assertEqual((image.width(), image.height()), (520, 290))
        right, bottom = image.width() - 1, image.height() - 1
        for x, y in ((0, 0), (right, 0), (0, bottom), (right, bottom)):
            self.assertEqual(image.pixelColor(x, y).alpha(), 0)
        self.assertEqual(image.pixelColor(right // 2, bottom // 2).alpha(), 255)
        self.assertTrue(splash.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        qt_app.update_splash_progress(splash, 50)
        rendered = splash.grab().toImage()
        self.assertEqual(rendered.pixelColor(100, rendered.height() - 12).name(), "#4682b4")
        self.assertEqual(rendered.pixelColor(300, rendered.height() - 12).name(), "#3c3c3c")

    def test_startup_has_no_overlap_between_splash_and_main_window(self) -> None:
        """Mantiene la imagen durante la carga y abre la ventana sin demora artificial."""
        splash = QSplashScreen()
        window = QMainWindow()
        self.addCleanup(window.close)
        self.addCleanup(splash.close)
        splash.show()

        def create_window():
            """Comprueba que la pantalla permanece visible al crear la ventana."""
            self.assertTrue(splash.isVisible())
            return window

        def maximize_without_splash() -> None:
            """Comprueba la visibilidad en el momento exacto del relevo."""
            self.assertFalse(splash.isVisible())

        with (
            patch("qt_app.show_startup_splash", return_value=splash),
            patch("qt_app.BudgetMainWindow", side_effect=create_window),
            patch("PySide6.QtCore.QTimer.singleShot") as schedule,
            patch("qt_app.update_splash_progress") as progress,
            patch.object(self.application, "exec", return_value=0),
            patch.object(window, "showMaximized", side_effect=maximize_without_splash) as maximize,
            patch.object(window, "open_latest_project", create=True) as open_latest,
        ):
            qt_app.main()
            self.assertEqual([call.args[1] for call in progress.call_args_list], [20, 100])
            schedule.assert_not_called()
            maximize.assert_called_once()
            open_latest.assert_called_once()

    def test_startup_without_splash_maximizes_immediately(self) -> None:
        """La aplicación sigue arrancando si no puede cargar la imagen."""
        with (
            patch("qt_app.show_startup_splash", return_value=None),
            patch("qt_app.BudgetMainWindow") as window_class,
            patch("PySide6.QtCore.QTimer.singleShot") as schedule,
            patch.object(self.application, "exec", return_value=0),
        ):
            qt_app.main()
            window_class.return_value.showMaximized.assert_called_once()
            window_class.return_value.open_latest_project.assert_called_once()
            schedule.assert_not_called()

    def test_startup_opens_latest_json_project(self) -> None:
        """El arranque recupera el proyecto JSON más reciente sin modificarlo."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "proyecto.json"
            original = json.dumps({
                "title": "Último proyecto", "items": [{
                    "code": "P1", "chapter": "01#", "unit": "ud",
                    "summary": "Partida", "measurement": 2, "unit_price": 5,
                }],
            }, ensure_ascii=False)
            project.write_text(original, encoding="utf-8")
            (root / "proyectos_recientes.json").write_text(
                json.dumps([str(project)]), encoding="utf-8"
            )
            with patch("budget_qt_window.user_data_directory", return_value=root):
                window = BudgetMainWindow()
                try:
                    with patch("qt_app.BudgetMainWindow", return_value=window), patch(
                        "qt_app.show_startup_splash", return_value=None
                    ), patch.object(self.application, "exec", return_value=0):
                        qt_app.main()
                    self.assertEqual(window.project_path, project)
                    self.assertEqual(window.project_title, "Último proyecto")
                    self.assertEqual(window.budget_items[0].code, "P1")
                    self.assertFalse(window.is_dirty)
                    self.assertEqual(project.read_text(encoding="utf-8"), original)
                finally:
                    window.close()
                    window.deleteLater()
                    self.application.processEvents()

    def test_latest_collaborative_project_and_missing_recent(self) -> None:
        """Abre proyectos colaborativos y no recurre a anteriores si falta el último."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            root = Path(directory)
            window = BudgetMainWindow()
            try:
                window.project_title = "Proyecto compartido"
                window.budget_items = [ProjectItem("P", "01#", "ud", "Partida", 1, 10)]
                window.chapter_order = ["01#"]
                project = root / "colaborativo"
                CollaborativeProjectStore.create_from_payload(project, window, ReportSettings())
                window.project_title = None
                window.budget_items = []
                window.chapter_order = []
                window.recent_projects = [root / "ausente", project]
                with patch.object(window, "_open_recent_project") as open_recent:
                    window.open_latest_project()
                    open_recent.assert_not_called()
                self.assertIsNone(window.project_path)
                window.recent_projects = [project]
                window.open_latest_project()
                self.assertEqual(window.project_path, project)
                self.assertEqual(window.project_title, "Proyecto compartido")
                self.assertEqual(window.budget_items[0].code, "P")
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.processEvents()

    def test_latest_project_reports_invalid_file(self) -> None:
        """Un proyecto existente pero inválido informa del error y no carga datos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                project = Path(directory) / "invalido.json"
                project.write_text("{", encoding="utf-8")
                window.recent_projects = [project]
                with patch.object(QMessageBox, "critical") as error:
                    window.open_latest_project()
                    error.assert_called_once()
                self.assertIsNone(window.project_path)
                self.assertEqual(window.budget_items, [])
            finally:
                window.close()
                window.deleteLater()
                self.application.processEvents()

    def test_reference_pill_opens_context_and_launches_only_selected_link(self) -> None:
        """La píldora muestra el contexto de la herramienta sin abrir páginas por sí sola."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
            patch("tools._shared.reference_pill.QDesktopServices.openUrl", return_value=True) as launch,
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            main_pill = window.findChild(ReferencePill)
            self.assertIsNotNone(main_pill)
            window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10)]
            window._open_tool("price_justification")
            tool = window._project_windows[-1]
            pill = tool.findChild(ReferencePill)
            self.assertIsNotNone(pill)
            QTest.mouseClick(pill, Qt.MouseButton.LeftButton)
            dialog = tool.findChild(QDialog, "referencePillDialog")
            self.assertIsNotNone(dialog)
            self.assertTrue(dialog.isVisible())
            launch.assert_not_called()
            link = next(label for label in dialog.findChildren(QLabel) if "artículo 130" in label.text())
            address = "https://www.boe.es/buscar/act.php?id=BOE-A-2001-19995#a130"
            self.assertIn(address, link.text())
            link.linkActivated.emit(address)
            launch.assert_called_once_with(QUrl(address))
            dialog.reject()
            self.assertFalse(dialog.isVisible())

    def test_long_panel_titles_elide_without_limiting_splitter(self) -> None:
        """Los nombres largos se recortan y no ensanchan ninguno de los paneles."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            window.resize(1800, 860)
            window.show()
            self.application.processEvents()
            splitter = window.findChild(QSplitter)
            self.assertIsNotNone(splitter)
            splitter.setChildrenCollapsible(False)
            left_narrow = [0, splitter.width()]
            right_narrow = left_narrow[::-1]
            splitter.setSizes(left_narrow)
            self.application.processEvents()
            original_range = splitter.getRange(1)

            project = ("Proyecto de rehabilitación y acondicionamiento " * 8).rstrip()
            reference = Path(directory) / (("Base regional de precios " * 6).strip() + ".bc3")
            reference.touch()
            window.project_title = project
            window._update_actions()
            window.reference_bases = [Bc3Dataset(reference)]
            window.refresh_reference_tree()
            self.application.processEvents()
            self.assertEqual(splitter.getRange(1), original_range)

            for index, caption_text, label, title, narrow, wide in (
                (0, "Proyecto", window.project_heading, project, left_narrow, right_narrow),
                (1, "Base de referencia", window.reference_heading, reference.stem,
                 right_narrow, left_narrow),
            ):
                with self.subTest(panel=caption_text):
                    caption = next(
                        widget for widget in splitter.widget(index).findChildren(QLabel)
                        if widget.text() == caption_text
                    )
                    self.assertLess(caption.geometry().bottom(), label.geometry().top())
                    splitter.setSizes(narrow)
                    self.application.processEvents()
                    narrow_text = label.text()
                    self.assertTrue(narrow_text.endswith("…"))
                    self.assertTrue(title.startswith(narrow_text[:-1]))
                    self.assertEqual(label.toolTip(), title)
                    splitter.setSizes(wide)
                    self.application.processEvents()
                    self.assertGreater(len(label.text()), len(narrow_text))

            window.reference_bases = []
            window.refresh_reference_tree()
            self.assertEqual(window.reference_heading.text(), "Sin cargar")
            self.assertEqual(window.reference_heading.toolTip(), "")

    def test_budget_columns_can_be_resized_horizontally(self) -> None:
        """Permite ajustar manualmente el ancho de todas las columnas del presupuesto."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            header = window.budget_tree.header()

            for column in range(header.count()):
                self.assertEqual(
                    header.sectionResizeMode(column),
                    QHeaderView.ResizeMode.Interactive,
                )

            previous_width = header.sectionSize(2)
            header.resizeSection(2, previous_width + 80)
            self.assertEqual(header.sectionSize(2), previous_width + 80)

    def test_reference_columns_can_be_resized_horizontally(self) -> None:
        """Permite ajustar manualmente las cinco columnas de las bases."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            header = window.reference_tree.header()
            for column in range(header.count()):
                self.assertEqual(header.sectionResizeMode(column), QHeaderView.ResizeMode.Interactive)
                width = header.sectionSize(column)
                header.resizeSection(column, width + 40)
                self.assertEqual(header.sectionSize(column), width + 40)

    def test_reference_panel_detaches_and_reattaches_without_losing_state(self) -> None:
        """Mantiene selección, búsqueda y copia al mover el panel entre ventanas."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            path = Path(directory) / "base.bc3"
            path.touch()
            base = Bc3Dataset(path)
            base.root_codes = ["P1"]
            base.concepts = {"P1": Concept("P1", "ud", "Partida", 12)}
            window.reference_bases = [base]
            window.refresh_reference_tree()
            window.show()
            self.application.processEvents()
            tree = window.reference_tree
            tree.setCurrentItem(tree.topLevelItem(0))
            self.assertEqual(window.selected_reference, (0, "P1"))
            button = window.reference_detach_button
            self.assertEqual(button.text(), "")
            self.assertFalse(button.icon().isNull())
            separate_icon = button.icon().pixmap(32, 32).toImage()
            self.assertEqual(button.accessibleName(), "Separar base de referencia")

            button.click()
            self.application.processEvents()
            self.assertNotEqual(button.icon().pixmap(32, 32).toImage(), separate_icon)
            self.assertEqual(button.accessibleName(), "Integrar base de referencia")
            self.assertTrue(window._reference_window.isVisible())
            self.assertTrue(window._reference_window.isWindow())
            self.assertIsNone(window._reference_window.parent())
            self.assertEqual(window._panel_splitter.count(), 1)
            self.assertIs(tree.window(), window._reference_window)
            self.assertEqual(window.selected_reference, (0, "P1"))
            window.add_selected_reference()
            self.assertEqual([item.code for item in window.budget_items], ["P1"])
            window.reference_search.setText("Partida")

            window.reference_detach_button.click()
            self.application.processEvents()
            self.assertFalse(window._reference_window.isVisible())
            self.assertEqual(window._panel_splitter.count(), 2)
            self.assertIs(tree.window(), window)
            self.assertEqual(window.reference_search.text(), "Partida")

            window.reference_detach_button.click()
            window._reference_window.close()
            self.application.processEvents()
            self.assertEqual(window._panel_splitter.count(), 2)
            self.assertIs(tree.window(), window)
            self.assertEqual(button.text(), "")
            self.assertEqual(button.icon().pixmap(32, 32).toImage(), separate_icon)
            self.assertEqual(button.accessibleName(), "Separar base de referencia")

    def test_reference_window_follows_confirmed_main_window_close(self) -> None:
        """Conserva la ventana separada si se cancela el cierre del proyecto."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            window.show()
            window.reference_detach_button.click()
            with patch.object(window, "_confirm_project_change", return_value=False):
                self.assertFalse(window.close())
            self.assertTrue(window._reference_window.isVisible())
            self.assertEqual(window._panel_splitter.count(), 1)
            with patch.object(window, "_confirm_project_change", return_value=True):
                self.assertTrue(window.close())
            self.assertFalse(window._reference_window.isVisible())
            self.assertEqual(window._panel_splitter.count(), 2)

    def test_reference_window_icon_follows_theme_in_both_states(self) -> None:
        """Actualiza el icono según el tema también con el panel separado."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.show()
                for detached in (False, True):
                    if detached:
                        window.reference_detach_button.click()
                    apply_theme(self.application, "light")
                    light = window.reference_detach_button.icon().pixmap(32, 32).toImage()
                    apply_theme(self.application, "dark")
                    dark = window.reference_detach_button.icon().pixmap(32, 32).toImage()
                    self.assertNotEqual(light, dark)
            finally:
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                apply_theme(self.application, "system")

    def test_project_folder_picker_rename_editor_fits_row(self) -> None:
        """El editor de nombres de carpeta cabe en su fila del selector."""
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "Obra"
            folder.mkdir()
            apply_theme(self.application, "light")
            picker = QFileDialog()
            picker.setOption(QFileDialog.Option.DontUseNativeDialog, True)
            picker.setFileMode(QFileDialog.FileMode.Directory)
            picker.setDirectory(directory)
            picker.setViewMode(QFileDialog.ViewMode.Detail)
            self.addCleanup(picker.close)
            picker.show()
            tree = picker.findChild(QTreeView, "treeView")
            model = picker.findChild(QFileSystemModel)
            deadline = time.monotonic() + 10
            index = model.index(str(folder))
            while time.monotonic() < deadline:
                view_index = tree.model().mapFromSource(index) if hasattr(
                    tree.model(), "mapFromSource"
                ) else index
                if view_index.isValid() and tree.visualRect(view_index).height() > 0:
                    break
                QTest.qWait(20)
            self.assertTrue(view_index.isValid())
            tree.setCurrentIndex(view_index)
            tree.setFocus()
            QTest.keyClick(tree, Qt.Key.Key_F2)
            self.application.processEvents()
            editor = tree.findChild(QLineEdit)
            self.assertIsNotNone(editor)
            self.assertGreaterEqual(editor.geometry().height(), editor.sizeHint().height())
            QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_drag_drop_loads_bc3_json_and_collaborative_folder(self) -> None:
        """Acepta arrastre de los tres formatos compatibles y rechaza otros."""
        from PySide6.QtCore import QMimeData, QUrl
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            bc3 = folder / "presupuesto.bc3"
            bc3.touch()
            json_path = folder / "proyecto.json"
            json_path.touch()
            collaborative = folder / "obra"
            collaborative.mkdir()
            other = folder / "imagen.png"
            other.touch()

            window = BudgetMainWindow()
            self.addCleanup(window.close)
            window.setAcceptDrops(True)
            window.show()
            self.application.processEvents()
            self.assertTrue(hasattr(window, "_project_drop_overlay"))
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(bc3))])
            enter_event = SimpleNamespace(
                mimeData=lambda mime=mime: mime,
                acceptProposedAction=lambda: None,
                ignore=lambda: None,
            )
            window.dragEnterEvent(enter_event)
            self.assertTrue(window._project_drop_overlay.isVisible())
            leave_event = SimpleNamespace(accept=lambda: None)
            window.dragLeaveEvent(leave_event)
            self.assertFalse(window._project_drop_overlay.isVisible())
            for path, method in (
                (bc3, "_load_budget_file"),
                (json_path, "_load_project_file"),
                (collaborative, "_load_collaborative_project"),
            ):
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(path))])
                event = SimpleNamespace(
                    mimeData=lambda mime=mime: mime,
                    acceptProposedAction=lambda: None,
                    ignore=lambda: None,
                )
                with (
                    patch.object(window, "_confirm_project_change", return_value=True),
                    patch.object(window, method, return_value=True) as loader,
                ):
                    window.dropEvent(event)
                loader.assert_called_once()

            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(other))])
            event = SimpleNamespace(
                mimeData=lambda mime=mime: mime,
                acceptProposedAction=lambda: None,
                ignore=lambda: None,
            )
            with patch.object(QMessageBox, "warning") as warning:
                window.dropEvent(event)
            warning.assert_called_once()
            window.close()

    def test_import_and_reopen_project_uses_core_model_without_gui(self) -> None:
        """Importa un BC3, guarda el JSON y lo reabre con el mismo modelo."""
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "presupuesto.bc3"
            shutil.copyfile(ROOT / "tests" / "test.bc3", source)
            with (
                patch("budget_qt_window.user_data_directory", return_value=folder),
                patch("budget_qt_window.apply_theme"),
            ):
                window = BudgetMainWindow()
                with patch.object(
                    BudgetMainWindow,
                    "_ask_collaboration_protection",
                    return_value=(False, True),
                ):
                    window._load_budget_file(source)
                expected_items = len(window.budget_items)
                project_path = window.project_path
                self.assertIsNotNone(project_path)
                self.assertTrue(project_path.is_dir())
                self.assertEqual(
                    window.budget_tree.topLevelItemCount(),
                    len(window.chapter_order),
                )
                styles = {"body": {"size": 11, "font": "Arial"}}
                data = window.report_settings.to_dict()
                data.update(project_title="Presupuesto", text_styles=styles)
                self.assertTrue(window._save_report_settings(data))
                self.assertEqual(window._read_report_settings().text_styles, {})
                window.is_dirty = False
                window.close()
                source.unlink()

                reopened = BudgetMainWindow()
                self.assertEqual(reopened.report_settings.text_styles, {})
                self.assertTrue(
                    reopened._load_collaborative_project(project_path)
                )
                self.assertEqual(reopened.report_settings.text_styles, styles)
                self.assertEqual(len(reopened.budget_items), expected_items)
                self.assertIsNone(reopened.budget_dataset)
                self.assertEqual(reopened.budget_items[0].__class__.__module__, "budget_core")
                reopened.close()
            self.application.processEvents()

    def test_file_menu_orders_project_actions_before_import_and_export(self) -> None:
        """El menú Archivo agrupa las acciones por operación."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            file_menu = window.menuBar().actions()[0].menu()
            labels = [
                action.text()
                for action in file_menu.actions()
                if not action.isSeparator()
            ]
            self.assertEqual(
                labels,
                [
                    "Nuevo proyecto",
                    "Abrir proyecto JSON…",
                    "Abrir proyecto colaborativo…",
                    "Recientes",
                    "Guardar",
                    "Guardar como proyecto colaborativo…",
                    "Importar presupuesto BC3…",
                    "Añadir base de referencia BCCA…",
                    "Quitar base de referencia…",
                    "Bases de referencia recientes",
                    "Exportar",
                    "Recuperar copia de seguridad…",
                    "Configuración…",
                ],
            )
            window.close()
            self.application.processEvents()

    def test_title_block_folder_picker_shows_files_and_selects_folder(self) -> None:
        """El selector muestra los SVG sin convertir la selección en un archivo."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            settings = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda language: True)
            self.addCleanup(settings.close)
            svg = Path(directory) / "cajetin_A4.svg"
            svg.write_text("<svg/>", encoding="utf-8")
            settings.drawing_title_block_path.setText(str(svg))
            visible_files = []
            attempts = 0

            def inspect_picker() -> None:
                """Espera la carga del modelo y acepta la carpeta si se muestra el SVG."""
                nonlocal attempts
                picker = self.application.activeModalWidget()
                if not isinstance(picker, QFileDialog):
                    return
                model = picker.findChild(QFileSystemModel)
                if model is not None:
                    root = model.index(directory)
                    visible_files[:] = [
                        model.fileName(model.index(row, 0, root))
                        for row in range(model.rowCount(root))
                    ]
                attempts += 1
                if svg.name in visible_files:
                    picker.accept()
                elif attempts < 100:
                    QTimer.singleShot(50, inspect_picker)
                else:
                    picker.reject()

            QTimer.singleShot(50, inspect_picker)
            settings._select_drawing_title_block()
            self.assertIn(svg.name, visible_files)
            self.assertEqual(Path(settings.drawing_title_block_path.text()), Path(directory))

    def test_settings_dialog_exposes_every_tab_and_preserves_report_fields(self) -> None:
        """Configura informes, idioma, municipios y CPV en una sola ventana."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            dialog = SettingsDialog(
                window,
                ReportSettings(),
                "Proyecto Qt",
                "es",
                lambda language: True,
            )
            self.assertEqual(
                set(dialog.template_info_buttons),
                {"report", "master", "logo", "drawings"},
            )
            for key, expected in (
                ("report", "{{expediente}}"),
                ("master", "{{PBL}}"),
                ("logo", "no se usa el icono de la aplicación"),
            ):
                with patch.object(QMessageBox, "information") as information:
                    dialog.template_info_buttons[key].click()
                self.assertIn(expected, information.call_args.args[2])
            self.assertEqual(
                [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())],
                [
                    "Informes", "Plantillas", "Tipo de proyecto y normas", "Idioma", "Apariencia", "Colaboración",
                    "Copias de seguridad", "Bibliotecas y diccionarios", "Emplazamiento", "CPV", "Estilos de documentos",
                ],
            )
            self.assertEqual(dialog.location_selector.query.currentIndex(), -1)
            self.assertEqual(dialog.location_selector.query.currentText(), "")
            buttons = dialog.findChild(QDialogButtonBox)
            self.assertIsNotNone(buttons)
            self.assertEqual(
                buttons.button(QDialogButtonBox.StandardButton.Save).text(),
                "Guardar",
            )
            self.assertEqual(
                buttons.button(QDialogButtonBox.StandardButton.Cancel).text(),
                "Cancelar",
            )
            dialog.project_title_field.setText("Proyecto configurado")
            dialog.report_fields["author"].setPlainText("Autora Alfa\nAutor Beta")
            dialog.report_fields["organization"].setText("Entidad configurada")
            dialog.report_fields["service"].setText("Servicio configurado")
            self.assertTrue(dialog.show_author.isChecked())
            dialog.show_author.setChecked(False)
            dialog.discipline_checks["civil"].setChecked(True)
            dialog.discipline_checks["installations"].setChecked(True)
            dialog.standard_checks["une_157001"].setChecked(True)
            dialog.standard_checks["iso_10006"].setChecked(True)
            self.assertIn("ISO 10006:2017", dialog.standards_preview.toPlainText())
            self.assertNotIn("ISO 19650", dialog.standards_preview.toPlainText())
            dialog.report_fields["indirect_costs"].setText("7.5")
            report_template = str(Path.cwd() / "informes.odt")
            master_template = str(Path.cwd() / "maestro.odt")
            master_logo = str(Path.cwd() / "logo.jpg")
            drawing_title_block = directory
            dialog.template_path.setText(report_template)
            dialog.master_template_path.setText(master_template)
            dialog.master_logo_path.setText(master_logo)
            with patch.object(QFileDialog, "getExistingDirectory", return_value=drawing_title_block):
                dialog._select_drawing_title_block()
            with patch.object(QFileDialog, "getExistingDirectory", return_value=""):
                dialog._select_drawing_title_block()
            self.assertEqual(dialog.drawing_title_block_path.text(), drawing_title_block)
            svg = Path(directory) / "cajetin_A4.svg"
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg">'
                '<text id="titulo_plano">Plano de prueba</text></svg>', encoding="utf-8",
            )
            a3 = Path(directory) / "cajetin_A3.svg"
            a3.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg"><text id="numero_plano">02</text></svg>',
                encoding="utf-8",
            )
            with patch.object(QMessageBox, "information") as information:
                dialog.drawing_title_block_info_button.click()
            help_text = information.call_args.args[2]
            self.assertIn("Propiedades del objeto", help_text)
            self.assertIn("numero_plano", help_text)
            self.assertIn("A4 — cajetin_A4.svg. Campos reconocidos: titulo_plano", help_text)
            self.assertIn("A3 — cajetin_A3.svg. Campos reconocidos: numero_plano", help_text)
            a3.unlink()
            with patch.object(QMessageBox, "information") as information:
                dialog.drawing_title_block_info_button.click()
            self.assertIn("A3: no se pudo resolver", information.call_args.args[2])
            dialog.drawing_title_block_path.setText(drawing_title_block)
            font, size = dialog.style_controls["heading1"]
            font.setCurrentText("Arial")
            size.setValue(18)
            values = dialog.values()
            self.assertEqual(values["text_styles"], {"heading1": {"font": "Arial", "size": 18}})
            self.assertEqual(values["project_title"], "Proyecto configurado")
            self.assertEqual(values["author"], "Autora Alfa\nAutor Beta")
            self.assertEqual(values["organization"], "Entidad configurada")
            self.assertEqual(values["service"], "Servicio configurado")
            self.assertEqual(values["template_path"], report_template)
            self.assertEqual(values["master_template_path"], master_template)
            self.assertEqual(values["master_logo_path"], master_logo)
            self.assertEqual(values["drawing_title_block_path"], drawing_title_block)
            saved = ReportSettings.from_dict(values)
            reopened = SettingsDialog(window, ReportSettings.from_dict(saved.to_dict()),
                                      "Proyecto configurado", "es", lambda language: True)
            self.assertFalse(reopened.show_author.isChecked())
            self.assertEqual(reopened.report_fields["author"].toPlainText(), "Autora Alfa\nAutor Beta")
            self.assertEqual(reopened.report_fields["organization"].text(), "Entidad configurada")
            self.assertEqual(reopened.report_fields["service"].text(), "Servicio configurado")
            self.assertEqual(reopened.master_template_path.text(), master_template)
            self.assertEqual(reopened.master_logo_path.text(), master_logo)
            self.assertEqual(reopened.drawing_title_block_path.text(), drawing_title_block)
            self.assertTrue(reopened.discipline_checks["civil"].isChecked())
            self.assertTrue(reopened.discipline_checks["installations"].isChecked())
            self.assertTrue(reopened.standard_checks["iso_10006"].isChecked())
            self.assertFalse(reopened.standard_checks["iso_19650_1"].isChecked())
            reopened.reject()
            self.assertEqual(values["indirect_costs"], "7.5")
            self.assertNotIn("output_format", values)
            dialog.reject()
            self.assertTrue(window._save_report_settings(values))
            target = Path(directory) / "proyecto.json"
            self.assertTrue(window._write_project_file(target))
            payload = json.loads(target.read_text(encoding="utf-8"))
            restored = ReportSettings.from_dict(payload["report_settings"])
            self.assertEqual(restored.document_standards, ["une_157001", "iso_10006"])
            self.assertEqual(restored.project_disciplines, ["civil", "installations"])
            self.assertEqual(restored.drawing_title_block_path, drawing_title_block)
            self.assertEqual(window._read_report_settings().document_standards, [])
            self.assertEqual(window.default_report_settings.project_disciplines, [])
            window.close()
            self.application.processEvents()

    def test_general_settings_and_language_are_persisted_atomically(self) -> None:
        """Guarda preferencias globales y actualiza la configuración del proyecto."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            folder = Path(directory)
            window = BudgetMainWindow()
            data = window.report_settings.to_dict()
            data.update({
                "project_title": "Configuración Qt",
                "author": "Autora",
                "show_author": False,
                "indirect_costs": "3.5",
                "currency": "OTHER",
                "custom_currency": "Ptas",
            })
            self.assertTrue(window._save_report_settings(data))
            self.assertEqual(window.project_title, "Configuración Qt")
            self.assertEqual(window.report_settings.author, "Autora")
            self.assertFalse(window._read_report_settings().show_author)
            self.assertEqual(window.report_settings.indirect_costs, 3.5)
            self.assertEqual(window.report_settings.output_format, "pdf")
            self.assertTrue((folder / "configuracion_informes.json").is_file())
            saved_settings = json.loads(
                (folder / "configuracion_informes.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("output_format", saved_settings)
            self.assertTrue(window._save_language_preference("fr"))
            self.assertTrue(window._save_theme_preference("dark"))
            self.assertTrue((folder / "preferencias.json").is_file())
            preferences = json.loads((folder / "preferencias.json").read_text(encoding="utf-8"))
            self.assertEqual(preferences, {"language": "fr", "theme": "dark"})
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_button_language_updates_existing_controls_and_new_dialogs(self) -> None:
        """Cambia y restaura el idioma de botones propios, de barra y estándar."""
        original_language = get_language()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
            patch("budget_qt_window.apply_theme"),
        ):
            window = BudgetMainWindow()
            dialog = QDialog(window)
            layout = QVBoxLayout(dialog)
            button = QPushButton("Añadir selección o rama")
            layout.addWidget(button)
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            )
            layout.addWidget(buttons)
            try:
                dialog.show()
                for language, save, add, ok, cancel, open_ in (
                    ("en", "Save", "Add selection or branch", "OK", "Cancel", "&Open"),
                    ("fr", "Enregistrer", "Ajouter la sélection ou la branche", "OK", "Annuler", "&Ouvrir"),
                    ("es", "Guardar", "Añadir selección o rama", "Aceptar", "Cancelar", "&Abrir"),
                ):
                    with self.subTest(language=language):
                        self.assertTrue(window._save_language_preference(language))
                        self.application.processEvents()
                        self.assertEqual(window.save_action.text(), save)
                        self.assertEqual(button.text(), add)
                        self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Ok).text(), ok)
                        self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Cancel).text(), cancel)
                        picker = QFileDialog(dialog)
                        self.assertIn(open_, [item.text() for item in picker.findChildren(QPushButton)])
                        picker.close()
                self.assertTrue(window._save_language_preference("fr"))
                localize_button(button, "Aceptar y generar")
                self.assertEqual(button.text(), "Accepter et générer")
            finally:
                dialog.close()
                window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                set_language(original_language)
                apply_button_language(self.application)
                self.application.processEvents()

    def test_document_save_picker_uses_language_and_selected_format(self) -> None:
        """Traduce el diálogo y aplica la extensión del filtro escogido."""
        original_language = get_language()
        try:
            for language, caption in (
                ("es", "Generar anejo"),
                ("en", "Generate appendix"),
                ("fr", "Générer l’annexe"),
            ):
                set_language(language)
                for chosen, expected in (("ODT (*.odt)", "odt"), ("PDF (*.pdf)", "pdf")):
                    with self.subTest(language=language, chosen=chosen), tempfile.TemporaryDirectory() as directory, patch(
                        "qt_localization.QFileDialog.getSaveFileName",
                        return_value=(str(Path(directory) / "report.odt"), chosen),
                    ) as save_dialog:
                        selection = get_document_save_path(None, "Generar anejo", "report.pdf")
                        self.assertEqual(selection, (Path(directory) / f"report.{expected}", expected))
                        self.assertEqual(save_dialog.call_args.args[1:5], (
                            caption, "report.odt", "ODT (*.odt);;PDF (*.pdf)", "ODT (*.odt)",
                        ))
                        expected_options = (QFileDialog.Option(0) if os.name == "nt"
                                            else QFileDialog.Option.DontUseNativeDialog)
                        self.assertEqual(save_dialog.call_args.args[5], expected_options)
        finally:
            set_language(original_language)
            apply_button_language(self.application)

    def test_other_save_dialogs_use_global_language(self) -> None:
        """Traduce los títulos de exportación, proyecto y copia del diagrama."""
        original_language = get_language()
        try:
            with tempfile.TemporaryDirectory() as directory, patch(
                "budget_qt_window.user_data_directory", return_value=Path(directory),
            ), patch("budget_qt_window.apply_theme"):
                window = BudgetMainWindow()
                window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10)]
                try:
                    for language, expected in (
                        ("en", ("Export budget", "Export measurements", "Export resources",
                                "Export breakdowns", "Save work plan",
                                "Select a folder for the collaborative project", "ODS spreadsheet (*.ods)")),
                        ("fr", ("Exporter le budget", "Exporter les métrés", "Exporter les ressources",
                                "Exporter les décompositions", "Enregistrer le planning des travaux",
                                "Sélectionnez un dossier pour le projet collaboratif", "Feuille ODS (*.ods)")),
                    ):
                        with self.subTest(language=language):
                            self.assertTrue(window._save_language_preference(language))
                            with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", return_value=("", "")) as save:
                                window.export_budget_ods()
                                window.export_measurements_csv()
                                window.export_resource_report("Recursos")
                                window.export_resource_report("Descompuestos")
                                GanttPreviewDialogQt.save_copy(window)
                                self.assertEqual(tuple(call.args[1] for call in save.call_args_list), expected[:5])
                                self.assertEqual(save.call_args_list[2].args[3], expected[6])
                            with patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value="") as folder:
                                window.save_project_as()
                                self.assertEqual(folder.call_args.args[1], expected[5])
                finally:
                    window.is_dirty = False
                    window.close()
        finally:
            set_language(original_language)
            apply_button_language(self.application)

    def test_windows_save_and_export_pickers_use_native_dialogs(self) -> None:
        """Usa el explorador para guardar y exportar sin alterar otros diálogos."""
        attribute = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
        original = self.application.testAttribute(attribute)
        try:
            with tempfile.TemporaryDirectory() as directory, patch(
                "budget_qt_window.user_data_directory", return_value=Path(directory),
            ):
                window = BudgetMainWindow()
                self.addCleanup(window.close)
                window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10)]
                target = Path(directory) / "informe.odt"
                for platform, expected in (("win32", False), ("linux", True)):
                    with self.subTest(platform=platform):
                        self.application.setAttribute(attribute, True)

                        def choose(*args):
                            """Comprueba el estado y las opciones durante el diálogo."""
                            self.assertEqual(self.application.testAttribute(attribute), expected)
                            if len(args) > 5:
                                self.assertEqual(
                                    bool(args[5] & QFileDialog.Option.DontUseNativeDialog),
                                    platform != "win32",
                                )
                            return "", ""

                        with (
                            patch("qt_localization.sys.platform", platform),
                            patch.object(window, "_document_export_initial_path", return_value=target),
                            patch.object(QFileDialog, "getSaveFileName", side_effect=choose) as picker,
                        ):
                            get_document_save_path(window, "Generar anejo", "informe.odt")
                            window.export_budget_ods()
                            window.export_budget_bc3()
                            window.export_measurements_csv()
                            window.export_resource_report("Recursos")
                            window.export_economic_report_ods("Mediciones")
                            GanttPreviewDialogQt.save_copy(window)
                        self.assertEqual(picker.call_count, 7)
                        self.assertTrue(self.application.testAttribute(attribute))
                        settings = SettingsDialog(window, ReportSettings(), "", "es", lambda _code: True)
                        self.addCleanup(settings.close)
                        from tools.seguimiento.invoicing import CostRow, InvoiceState
                        from tools.seguimiento.invoicing.qt_window import InvoicingWindowQt
                        invoicing = InvoicingWindowQt(window, InvoiceState(rows=[CostRow("R1")]))
                        self.addCleanup(invoicing.close)

                        def choose_folder(*args):
                            """Comprueba el selector de carpeta y sus opciones."""
                            self.assertEqual(self.application.testAttribute(attribute), expected)
                            if len(args) > 3:
                                self.assertEqual(
                                    bool(args[3] & QFileDialog.Option.DontUseNativeDialog),
                                    platform != "win32",
                                )
                            return ""

                        with (
                            patch("qt_localization.sys.platform", platform),
                            patch.object(QFileDialog, "getExistingDirectory", side_effect=choose_folder) as picker,
                        ):
                            settings._select_drawing_title_block()
                            invoicing.change_folder()
                        self.assertEqual(picker.call_count, 2)
                        self.assertTrue(self.application.testAttribute(attribute))
        finally:
            self.application.setAttribute(attribute, original)

    def test_budget_import_uses_native_windows_file_picker_and_restores_setting(self) -> None:
        """Activa el explorador nativo durante la selección del BC3 en Windows."""
        attribute = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
        original = self.application.testAttribute(attribute)
        try:
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            initial = self.application.testAttribute(attribute)
            path = Path("presupuesto.bc3")

            def choose(*_args):
                """Comprueba que el selector se abre con el diálogo nativo."""
                self.assertFalse(self.application.testAttribute(attribute))
                return str(path), ""

            with (
                patch("qt_localization.sys.platform", "win32"),
                patch.object(QFileDialog, "getOpenFileName", side_effect=choose),
                patch.object(window, "_confirm_project_change", return_value=True),
                patch.object(window, "_load_budget_file") as load,
            ):
                window.import_budget()
            load.assert_called_once_with(path)
            self.assertEqual(self.application.testAttribute(attribute), initial)
        finally:
            self.application.setAttribute(attribute, original)

    def test_project_save_uses_native_windows_folder_picker_and_restores_setting(self) -> None:
        """Activa el selector nativo solo durante la elección de destino en Windows."""
        attribute = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
        original = self.application.testAttribute(attribute)
        try:
            with tempfile.TemporaryDirectory() as directory, patch(
                "budget_qt_window.user_data_directory", return_value=Path(directory)
            ):
                window = BudgetMainWindow()
                self.addCleanup(window.close)
                target = Path(directory) / "proyecto"
                target.mkdir()
                for platform, initial, expected in (
                    ("win32", True, False),
                    ("win32", False, False),
                    ("linux", True, True),
                ):
                    with self.subTest(platform=platform, initial=initial):
                        self.application.setAttribute(attribute, initial)

                        def choose(*_args):
                            """Comprueba el estado mientras está abierto el selector."""
                            self.assertEqual(self.application.testAttribute(attribute), expected)
                            return str(target)

                        with (
                            patch("qt_localization.sys.platform", platform),
                            patch.object(QFileDialog, "getExistingDirectory", side_effect=choose),
                            patch.object(window, "_write_collaborative_project", return_value=True) as write,
                        ):
                            self.assertTrue(window.save_project())
                        write.assert_called_once_with(target)
                        self.assertEqual(self.application.testAttribute(attribute), initial)
                self.application.setAttribute(attribute, True)
                with (
                    patch("budget_qt_window.sys.platform", "win32"),
                    patch.object(QFileDialog, "getExistingDirectory", side_effect=RuntimeError("error")),
                    self.assertRaises(RuntimeError),
                ):
                    window.save_project_as()
                self.assertTrue(self.application.testAttribute(attribute))
        finally:
            self.application.setAttribute(attribute, original)

    def test_document_save_picker_confirms_overwrite_after_extension_change(self) -> None:
        """Pide confirmación si la extensión elegida apunta a otro archivo existente."""
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.pdf"
            target.write_bytes(b"existing")
            with (
                patch("qt_localization.QFileDialog.getSaveFileName",
                      return_value=(str(target.with_suffix(".odt")), "PDF (*.pdf)")),
                patch("qt_localization.QMessageBox.question", return_value=QMessageBox.StandardButton.No) as confirm,
            ):
                self.assertIsNone(get_document_save_path(None, "Generar anejo", "report.pdf"))
                self.assertIn(target.name, confirm.call_args.args[2])
                self.assertEqual(target.read_bytes(), b"existing")
                confirm.return_value = QMessageBox.StandardButton.Yes
                self.assertEqual(get_document_save_path(None, "Generar anejo", "report.pdf"), (target, "pdf"))

    def test_document_save_picker_localizes_real_dialog_and_switches_format(self) -> None:
        """Comprueba etiquetas, columnas y cambio de formato en el selector visible."""
        original_language = get_language()
        try:
            with tempfile.TemporaryDirectory() as directory:
                for language, labels, headers, chosen in (
                    ("es", ("&Buscar en:", "&Nombre de archivo:", "&Tipo de archivo:"),
                     ("Nombre", "Tamaño", "Tipo", "Fecha de modificación"), "ODT (*.odt)"),
                    ("en", ("&Look in:", "File &name:", "Files of &type:"),
                     ("Name", "Size", "Type", "Date Modified"), "PDF (*.pdf)"),
                    ("fr", ("&Regarder dans :", "&Nom du fichier :", "&Type de fichiers :"),
                     ("Nom", "Taille", "Type", "Date de modification"), "PDF (*.pdf)"),
                ):
                    with self.subTest(language=language):
                        set_language(language)
                        apply_button_language(self.application)
                        observed = {}

                        def choose() -> None:
                            """Recoge los textos y confirma el formato seleccionado."""
                            dialog = self.application.activeModalWidget()
                            if not isinstance(dialog, QFileDialog):
                                return
                            observed["filter"] = dialog.selectedNameFilter()
                            observed["labels"] = tuple(
                                dialog.findChild(QLabel, name).text()
                                for name in ("lookInLabel", "fileNameLabel", "fileTypeLabel")
                            )
                            model = dialog.findChild(QTreeView, "treeView").model()
                            observed["headers"] = tuple(
                                model.headerData(i, Qt.Orientation.Horizontal) for i in range(4)
                            )
                            dialog.selectNameFilter(chosen)
                            dialog.accept()

                        QTimer.singleShot(100, choose)
                        with patch("qt_localization.sys.platform", "linux"):
                            selection = get_document_save_path(
                                None, "Generar anejo", str(Path(directory) / "report.pdf"),
                            )
                        extension = "odt" if chosen.startswith("ODT") else "pdf"
                        self.assertEqual(selection, (Path(directory) / f"report.{extension}", extension))
                        self.assertEqual(observed, {
                            "filter": "ODT (*.odt)", "labels": labels, "headers": headers,
                        })
        finally:
            set_language(original_language)
            apply_button_language(self.application)

    def test_price_justification_qt_roundtrips_state_and_reuses_window(self) -> None:
        """Migra el anejo a Qt sin cambiar el estado persistente compatible."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [
                ProjectItem("P1", "01#", "ud", "Partida", 1, 10)
            ]
            window.chapter_order = ["01#"]
            window._reset_history()
            window._open_tool("price_justification")
            tool = window._project_windows[-1]
            self.assertIsInstance(tool, PriceJustificationWindowQt)
            window._open_tool("price_justification")
            self.assertEqual(len(window._project_windows), 1)
            self.assertEqual(len(tool.variables), 14)
            self.assertTrue(tool.variables["agreement"].isEditable())
            tool.variables["price_source"].setText("Fuente Qt")
            tool.variables["agreement"].setEditText("Convenio editable")
            self.assertTrue(window.is_dirty)
            self.assertTrue(window._collect_tool_states())
            target = Path(directory) / "proyecto.json"
            self.assertTrue(window._write_project_file(target))
            payload = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(
                payload["price_justification"]["price_source"],
                "Fuente Qt",
            )
            self.assertEqual(
                payload["price_justification"]["agreement"],
                "Convenio editable",
            )
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_price_justification_applies_k_and_updates_existing_indirect_costs(self) -> None:
        """Crea y actualiza %CI sin duplicarlo y guarda el mismo K en ambos archivos."""
        from tools.redaccion.price_justification.indirect import default_rows

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
            patch("budget_qt_window.apply_theme"),
            patch.object(QMessageBox, "critical") as error,
        ):
            window = BudgetMainWindow()
            item = ProjectItem("P1", "01#", "ud", "Partida", 4, 2500)
            window.budget_items = [item]
            window.chapter_order = ["01#"]
            window.project_title = "Proyecto de prueba"
            target = Path(directory) / "proyecto.json"
            window.project_path = target
            row = default_rows()[0] | {"monthly": 123.45}
            window.price_justification_state = {"indirect_rows": [row]}
            window._open_tool("price_justification")
            tool = window._project_windows[-1]
            try:
                self.assertEqual(item.indirect_components(), [])
                for monthly, percentage, price in (
                    (123.45, 2.23, 2555.75), (400, 3.0, 2575.0), (400, 3.0, 2575.0),
                ):
                    tool._state["indirect_rows"] = [row | {"monthly": monthly}]
                    tool.refresh_general_info()
                    self.assertEqual(tool.apply_k_button.isEnabled(),
                                     window.report_settings.indirect_costs != percentage)
                    tool.apply_k_button.click()
                    self.assertFalse(tool.apply_k_button.isEnabled())
                    self.assertEqual(window.report_settings.indirect_costs, percentage)
                    self.assertEqual(item.direct_unit_price, 2500)
                    self.assertEqual(item.unit_price, price)
                    self.assertEqual([(concept.code, amount) for concept, amount, _ in item.indirect_components()
                                      if concept.code == "%CI"], [("%CI", percentage)])
                    self.assertEqual(window._read_report_settings().indirect_costs, percentage)
                    data = json.loads(target.read_text(encoding="utf-8"))
                    self.assertEqual(data["report_settings"]["indirect_costs"], percentage)
                    self.assertEqual(data["price_justification"]["indirect_rows"][0]["monthly"], monthly)
                item.measurement = 0
                tool.refresh_general_info()
                self.assertFalse(tool.apply_k_button.isEnabled())
                error.assert_not_called()
            finally:
                tool.reject()
                window.is_dirty = False
                window.close()
                self.application.processEvents()

    def test_file_picker_localizes_overwrite_confirmation(self) -> None:
        """Traduce la confirmación de Qt y conserva su marcador de nombre de archivo."""
        previous_language = get_language()
        try:
            source = "%1 already exists.\nDo you want to replace it?"
            for language, expected in (
                ("es", "%1 ya existe.\n¿Quieres reemplazarlo?"),
                ("en", source),
                ("fr", "%1 existe déjà.\nVoulez-vous le remplacer ?"),
            ):
                with self.subTest(language=language):
                    set_language(language)
                    apply_button_language(self.application)
                    self.assertEqual(QCoreApplication.translate("QFileDialog", source), expected)
        finally:
            set_language(previous_language)
            apply_button_language(self.application)

    def test_price_justification_save_button_fits_and_opens_file_picker(self) -> None:
        """Abre un proyecto reciente y permite guardar el anejo desde una ventana estrecha."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
            patch.object(QMessageBox, "information"),
            patch.object(QMessageBox, "critical") as error,
        ):
            window = BudgetMainWindow()
            try:
                window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10)]
                window.report_settings.output_format = "odt"
                window.project_title = "Proyecto reciente"
                project_path = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project_path))
                window.project_title = "Sin abrir"
                window.showMaximized()
                self.application.processEvents()
                recent_action = window.recent_menu.actions()[0]
                recent_action.trigger()
                self.assertEqual(window.project_title, "Proyecto reciente")
                self.assertFalse(window.undo_action.isEnabled())
                self.assertIn("Proyecto abierto:", window.status_bar.currentMessage())
                window._open_tool("price_justification")
                tool = window._project_windows[-1]
                tool.resize(760, 600)
                self.application.processEvents()
                button = next(b for b in tool.findChildren(QPushButton)
                              if b.text() == "Guardar anejo…")
                self.assertLessEqual(tool.width(), 760)
                self.assertTrue(tool.rect().contains(button.mapTo(tool, button.rect().bottomRight())))

                target = Path(directory) / "anejo.odt"
                opened: list[QFileDialog.AcceptMode] = []

                def choose_destination() -> None:
                    """Confirma el archivo en el selector visible y cierra cualquier modal inesperado."""
                    dialog = self.application.activeModalWidget()
                    if isinstance(dialog, QFileDialog) and dialog.isVisible():
                        name_edit = dialog.findChild(QLineEdit, "fileNameEdit")
                        if name_edit is None:
                            dialog.reject()
                            return
                        opened.append(dialog.acceptMode())
                        dialog.setDirectory(directory)
                        name_edit.setText(target.name)
                        dialog.accept()
                    elif isinstance(dialog, QDialog):
                        dialog.reject()

                QTimer.singleShot(100, choose_destination)
                with patch("qt_localization.sys.platform", "linux"):
                    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                self.assertEqual(opened, [QFileDialog.AcceptMode.AcceptSave])
                error.assert_not_called()
                self.assertTrue(target.is_file())
                tool.close()
                self.assertFalse(tool.isVisible())
            finally:
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_price_justification_qt_rejects_invalid_state_before_save(self) -> None:
        """Impide serializar una fecha o jornada no válida desde Qt."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [
                ProjectItem("P1", "01#", "ud", "Partida", 1, 10)
            ]
            window._open_tool("price_justification")
            tool = window._project_windows[-1]
            tool.variables["annual_hours"].setEditText("NaN")
            with patch.object(QMessageBox, "critical") as error:
                self.assertFalse(window._collect_tool_states())
            error.assert_called_once()
            tool.variables["annual_hours"].setEditText("1736")
            tool.variables["reference_date"].setText("2026-02-31")
            with patch.object(QMessageBox, "critical") as error:
                self.assertFalse(window._collect_tool_states())
            error.assert_called_once()
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_rcd_qt_reuses_window_reviews_wastes_and_synchronizes_budget(self) -> None:
        """Migra los dos pasos RCDs y la sincronización del capítulo."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            window.budget_items = [
                ProjectItem("EXC", "01#", "m3", "Excavación de tierras", 10, 20),
                ProjectItem("DEM", "02#", "m2", "Demolición de hormigón", 50, 10),
                ProjectItem("PAV", "02#", "m²", "Pavimento", 80, 10),
            ]
            window.chapter_order = ["01#", "02#"]
            window._open_tool("rcd")
            tool = window._project_windows[-1]
            self.assertIsInstance(tool, RcdWindowQt)
            self.assertNotIn("Vínculos LER–BCCA…", [button.text() for button in tool.findChildren(QPushButton)])
            window._open_tool("rcd")
            self.assertEqual(len(window._project_windows), 1)
            self.assertEqual(tool.waste_table.rowCount(), 0)
            self.assertTrue(tool.variables["surface"].isReadOnly())
            from PySide6.QtWidgets import QPlainTextEdit
            from tools.redaccion.rcd import demolition_measurements
            from tools.redaccion.rcd.qt_window import DemolitionDialogQt
            from tools._shared.budget_sources import TRANSPORT_PREFIX

            self.assertFalse(tool.findChildren(QPlainTextEdit))
            self.assertTrue(tool.demolition_button.isEnabled())
            self.assertEqual(float(tool.variables["surface"].text()), 80)
            self.assertIn("PAV", tool.surface_hint.text())
            window.budget_items[1].measurement = 120
            tool.accept_inputs()
            self.assertEqual(tool.data.inputs["surface"], 120)
            self.assertIn("DEM", tool.data.sources["surface"])
            self.assertEqual(tool.waste_table.rowCount(), 57)
            self.assertEqual(tool.preview_table.rowCount(), 8)
            self.assertEqual(tool.review_tabs.count(), 4)
            prevention = tool.prevention_tab
            self.assertTrue(prevention.checkboxes["purchasing"].isChecked())
            self.assertFalse(prevention.checkboxes["selective_demolition"].isChecked())
            prevention.checkboxes["industrialized"].setChecked(True)
            prevention.checkboxes["purchasing"].setChecked(False)
            self.assertIn("industrialized", window.rcd_state["management"]["prevention"])
            self.assertNotIn("purchasing", window.rcd_state["management"]["prevention"])
            management = tool.management_tab
            management.checkboxes["segregation", "removal"].setChecked(True)
            management.checkboxes["segregation", "selective"].setChecked(True)
            management.checkboxes["reuse", "none"].setChecked(True)
            management.checkboxes["reuse", "earth"].setChecked(True)
            self.assertFalse(management.checkboxes["reuse", "none"].isChecked())
            management.checkboxes["reuse", "metals"].setChecked(True)
            management.reuse_destinations["earth"].setCurrentText("Propia obra")
            management.checkboxes["recovery", "none"].setChecked(True)
            management.checkboxes["recovery", "r4"].setChecked(True)
            self.assertFalse(management.checkboxes["recovery", "none"].isChecked())
            destinations = management.destination_table
            self.assertGreater(destinations.rowCount(), 0)
            ler = destinations.item(0, 0).text()
            destination = destinations.cellWidget(0, 4)
            destination.setCurrentIndex(destination.findData("recycling"))
            destinations.cellWidget(0, 5).setText("Gestor de prueba")
            self.assertEqual(tool.data.management.destinations[ler]["destination"], "recycling")
            self.assertEqual(window.rcd_state["management"]["selections"]["reuse"], ["earth", "metals"])
            selected = tool.data.selected["40"]
            waste_item = next(
                tool.waste_table.item(row, 0)
                for row in range(tool.waste_table.rowCount())
                if tool.waste_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == "40"
            )
            waste_item.setCheckState(
                Qt.CheckState.Unchecked if selected else Qt.CheckState.Checked
            )
            self.assertNotEqual(tool.data.selected["40"], selected)
            with patch.object(window, "save_project", return_value=False):
                tool.save()
            generated = [
                item
                for item in window.budget_items
                if item.source.startswith(RCD_BUDGET_SOURCE)
            ]
            self.assertEqual(len(generated), 7)
            self.assertFalse(tool.save_button.isEnabled())
            dialog = DemolitionDialogQt(tool, demolition_measurements(window, tool.data))
            self.assertFalse(dialog.apply_button.icon().isNull())
            for include, factor, material in dialog.edits:
                include.setChecked(True)
                factor.setText("0,2")
                material.setCurrentIndex(next(index for index, (_, (key, _)) in
                                              enumerate(dialog.materials.items()) if key == "40"))
            with patch.object(QMessageBox, "warning"), patch.object(QMessageBox, "critical") as error:
                dialog.apply_button.click()
                error.assert_not_called()
            transport = next(item for item in window.budget_items if any(
                line.comment.startswith(TRANSPORT_PREFIX) for line in item.measurement_lines
            ))
            self.assertAlmostEqual(transport.measurement, 24.0)
            self.assertFalse(tool.demolition_button.isEnabled())
            self.assertFalse(dialog.apply_button.isEnabled())
            project = Path(directory) / "previsiones.json"
            self.assertTrue(window._write_project_file(project))
            stored = json.loads(project.read_text(encoding="utf-8"))["rcds"]["management"]
            self.assertEqual(stored["destinations"][ler]["facility"], "Gestor de prueba")
            self.assertEqual(stored["reuse_destinations"]["earth"], "Propia obra")
            self.assertIn("industrialized", stored["prevention"])
            self.assertNotIn("purchasing", stored["prevention"])
            window.budget_tree.setCurrentItem(None)
            window.budget_items.remove(transport)
            window.refresh_budget_tree()
            self.assertTrue(tool.demolition_button.isEnabled())
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_rcd_facility_catalog_filters_edits_and_saves_project_copies(self) -> None:
        """Añade y edita centros reutilizables sin perder selecciones al filtrar."""
        from tools.redaccion.rcd import RcdState
        from tools.redaccion.rcd.facilities_qt import FacilitiesTab, FacilityDialog

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            window.budget_items = [ProjectItem("PAV", "01#", "m²", "Pavimento", 80, 10)]
            window.chapter_order = ["01#"]
            window._open_tool("rcd")
            tool = window._project_windows[-1]
            panel = tool.facilities_tab
            self.assertEqual(panel.table.rowCount(), 0)
            self.assertEqual(panel.table.horizontalHeaderItem(4).text(), "Códigos LER")
            with patch.object(FacilityDialog, "exec", return_value=QDialog.DialogCode.Rejected):
                panel.add_button.click()
            self.assertFalse(panel.catalog.path.exists())
            edits = {
                "name": "Áridos de prueba", "holder": "Titular de prueba", "address": "Camino 12",
                "province_access": "Córdoba / Norte", "nima": "0012345678", "authorization": "GRU-PRUEBA / R5",
            }

            def accept_fixture(dialog):
                """Rellena la ficha y recorre su validación real antes de aceptar."""
                for key, value in edits.items():
                    dialog.fields[key].setText(value)
                dialog.accept()
                return dialog.result()

            with patch.object(FacilityDialog, "exec", new=accept_fixture):
                panel.add_button.click()
            self.assertEqual(len(panel.catalog.load()), 1)
            self.assertEqual(len(tool.data.management.facilities), 1)
            edits.update(name="Centro Beta", province_access="Sevilla / Sur", nima="0098765432")
            with patch.object(FacilityDialog, "exec", new=accept_fixture):
                panel.add_button.click()
            self.assertEqual(len(panel.catalog.load()), 2)
            panel.search.setText("CORDOBA r5")
            self.assertEqual(panel.table.rowCount(), 1)
            self.assertEqual(panel.table.item(0, 1).text(), "Áridos de prueba")
            self.assertEqual(
                panel.table.item(0, 1).toolTip(),
                "Áridos de prueba",
            )
            panel.table.setCurrentCell(0, 0)
            edits.update(name="Áridos de prueba", holder="Titular editado", address="Camino 18",
                         province_access="Córdoba / Acceso nuevo", nima="0012345678",
                         authorization="GRU-EDITADA / R5")
            with patch.object(FacilityDialog, "exec", new=accept_fixture):
                panel.edit_button.click()
            edited = next(facility for facility in panel.catalog.load() if facility.nima == "0012345678")
            for key, value in edits.items():
                self.assertEqual(getattr(edited, key), value)
            panel.search.setText("No hay coincidencias")
            self.assertEqual(panel.table.rowCount(), 0)
            self.assertEqual(len(tool.data.management.facilities), 2)
            panel.search.clear()
            beta = next(row for row in range(panel.table.rowCount())
                        if panel.table.item(row, 1).text() == "Centro Beta")
            panel.table.item(beta, 0).setCheckState(Qt.CheckState.Unchecked)
            self.assertEqual(len(tool.data.management.facilities), 1)
            self.assertEqual(len(panel.catalog.load()), 2)
            panel.selected_only.setChecked(True)
            self.assertEqual(panel.table.rowCount(), 1)
            project = Path(directory) / "centros.json"
            self.assertTrue(window._write_project_file(project))
            stored = json.loads(project.read_text(encoding="utf-8"))["rcds"]
            restored = RcdState.from_dict(stored)
            self.assertEqual(restored.management.facilities, [edited])
            self.assertEqual(window.rcd_state["management"]["facilities"][0]["nima"], "0012345678")
            window.recent_reference_bases_path = Path(directory) / "otro_equipo" / "referencias.json"
            portable = FacilitiesTab(tool)
            self.assertEqual(portable.table.rowCount(), 1)
            self.assertEqual(portable.table.item(0, 1).text(), edited.name)
            self.assertEqual(portable.entries, {})
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_rcd_editor_revisions_are_used_in_styled_exports(self) -> None:
        """Guarda los ocho textos desde Qt y conserva su edición y estilo en PDF y ODT."""
        from xml.etree import ElementTree as ET
        from zipfile import ZipFile

        from pypdf import PdfReader
        from odt_reports import _new_report, _tag
        from tools._shared.document_layout import template_paragraph_styles
        from tools._library_editor_qt import LibraryEditorQt
        from tools.redaccion.rcd import write_report
        from tools.redaccion.rcd.document import LIBRARY_PATH

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            library = folder / "rcd.zip"
            shutil.copyfile(LIBRARY_PATH, library)
            with (
                patch("budget_qt_window.user_data_directory", return_value=folder),
                patch("tools.redaccion.rcd.qt_window.LIBRARY_PATH", library),
                patch("tools.redaccion.rcd.document.LIBRARY_PATH", library),
                patch.object(QMessageBox, "critical") as error,
                patch.object(QMessageBox, "information"),
            ):
                window = BudgetMainWindow()
                try:
                    window.budget_items = [
                        ProjectItem("EXC", "01#", "m3", "Excavación de tierras", 10, 20),
                        ProjectItem("PAV", "02#", "m²", "Pavimento", 80, 10),
                    ]
                    window.pptp_state.setdefault("variables", {})["bullet_capitulos_obra"] = (
                        "- Descripción singular de la obra."
                    )
                    window._open_tool("rcd")
                    tool = window._project_windows[-1]
                    from tools.redaccion.rcd import WASTES

                    waste_key = next(key for key, _, code, *_ in WASTES if code == "17 01 01")
                    metal_key = next(key for key, group, *_ in WASTES if group == "metals")
                    tool.data.selected = {key: key in (waste_key, metal_key) for key in tool.data.selected}
                    tool.data.groups["metals"]["percentage"] = 20
                    tool.data.evidence[waste_key] = [
                        "A: Demolición de hormigón [texto, revisar]",
                        "A: Demolición de hormigón [BCCA2023 → 17 01 01, revisar]",
                        "B: Retirada de hormigón [BCCA2023 → 17 01 01, revisar]",
                    ]
                    tool.open_library_editor()
                    editor = tool.library_editor
                    self.assertIsInstance(editor, LibraryEditorQt)
                    self.assertTrue(editor.track_changes)
                    self.assertEqual(editor.members.count(), 8)
                    editor.author.setText("Autor de prueba")
                    for index in range(8):
                        editor.members.setCurrentRow(index)
                        editor.editor.appendPlainText(f"Texto RCD revisado {index}.")
                        if index == 0:
                            tool.generate_report()
                            self.assertIn("Guarda o descarta", error.call_args.args[2])
                            error.reset_mock()
                        self.assertTrue(editor.save(), error.call_args)
                    error.assert_not_called()
                    footer = "ANEJO Nº 18. ESTUDIO DE GESTIÓN DE RCDs"
                    law_urls = {
                        "https://www.boe.es/eli/es/l/2022/04/08/7/con",
                        "https://www.boe.es/eli/es/rd/2008/02/01/105/con",
                        "https://www.boe.es/eli/es/rd/2020/06/02/553/con",
                        "https://www.boe.es/eli/es/rd/2020/07/07/646/con",
                        "https://www.boe.es/eli/es/o/2017/10/10/apm1007/con",
                        "https://www.boe.es/eli/es/rd/2006/03/31/396/con",
                        "https://www.boe.es/eli/es/rd/1991/02/01/108/con",
                        "https://eur-lex.europa.eu/eli/dec/2000/532/oj?locale=es",
                    }
                    for output_format in ("odt", "pdf"):
                        window.report_settings.output_format = output_format
                        target = folder / f"estudio.{output_format}"
                        write_report(tool.data, "Proyecto RCD", window.report_settings, target, app=window)
                        if output_format == "odt":
                            with ZipFile(target) as archive:
                                content = ET.fromstring(archive.read("content.xml"))
                                styles = ET.fromstring(archive.read("styles.xml"))
                            self.assertTrue(any(footer in "".join(node.itertext())
                                                for node in styles.iter(_tag("style:footer"))))
                            self.assertTrue(law_urls <= {link.get(_tag("xlink:href"))
                                                         for link in content.iter(_tag("text:a"))})
                            text = " ".join(content.itertext())
                            body = content.find(f".//{_tag('office:text')}")
                            tables = [(index, table) for index, table in enumerate(body)
                                      if table.tag == _tag("table:table")]
                            self.assertEqual(len(tables), 6)
                            table_properties = {
                                style.get(_tag("style:name")): style.find(_tag("style:table-properties"))
                                for style in content.iter(_tag("style:style"))
                                if style.get(_tag("style:family")) == "table"
                            }
                            widths = [
                                float(table_properties[table.get(_tag("table:style-name"))]
                                      .get(_tag("style:width")).removesuffix("pt"))
                                for _, table in tables
                            ]
                            for number, (index, table) in enumerate(tables, start=1):
                                props = table_properties[table.get(_tag("table:style-name"))]
                                is_compact = 4 <= number <= 6
                                self.assertAlmostEqual(widths[number - 1] / widths[0],
                                                       0.8 if is_compact else 1.0, places=5)
                                self.assertEqual(props.get(_tag("table:align")),
                                                 "center" if is_compact else "left")
                                self.assertTrue("".join(body[index - 1].itertext()).startswith(f"Tabla {number}. "))
                                header = table.find(_tag("table:table-header-rows"))
                                self.assertIsNotNone(header)
                                self.assertTrue(all(
                                    cell.get(_tag("table:style-name")) == "RcdTableHeaderCell"
                                    for cell in header.iter(_tag("table:table-cell"))
                                ))
                            project_index, project_table = tables[0]
                            waste_rows = [
                                ["".join(cell.itertext()) for cell in row.findall(_tag("table:table-cell"))]
                                for row in tables[1][1].findall(_tag("table:table-row"))
                            ]
                            self.assertEqual(len(waste_rows), 3)
                            waste_rows = [row for row in waste_rows if row[2] != "Selección manual"]
                            self.assertEqual(waste_rows[0][0], "17 01 01")
                            self.assertEqual(waste_rows[0][2], "A: Demolición de hormigón")
                            self.assertEqual(waste_rows[1], ["", "", "B: Retirada de hormigón"])
                            heading_index = next(index for index, node in enumerate(body)
                                                 if node.tag == _tag("text:h") and
                                                 "1.2. DESCRIPCIÓN DE LA ACTUACIÓN" == "".join(node.itertext()))
                            self.assertGreater(heading_index, project_index)
                            description = body[heading_index + 1]
                            self.assertIsNotNone(description.find(_tag("text:tab")))
                            self.assertIn("Descripción singular de la obra.", "".join(description.itertext()))
                            for row in project_table.findall(_tag("table:table-row")):
                                label, value = row.findall(_tag("table:table-cell"))
                                self.assertEqual(label[0].get(_tag("text:style-name")), "TableTextRight")
                                self.assertEqual(value[0].get(_tag("text:style-name")), "TableText")
                                if label[0].text == "Emplazamiento":
                                    self.assertEqual("".join(value.itertext()), "")
                            backgrounds = {style.get(_tag("fo:background-color"))
                                           for style in content.iter(_tag("style:table-cell-properties"))}
                            self.assertTrue({"#4472C4", "#D9E5F5", "#FFFFFF"} <= backgrounds)
                            for number, expected in ((4, ("Right", "")), (5, ("Right", "Center"))):
                                row = tables[number - 1][1].find(_tag("table:table-row"))
                                cell_styles = [cell[0].get(_tag("text:style-name")) for cell in row]
                                self.assertEqual(cell_styles, ["TableText" + expected[0]] +
                                                 ["TableText" + expected[1]] * (len(cell_styles) - 1))
                            threshold_table = next(table for _, table in tables
                                                   if "Umbral (t)" in "".join(table.itertext()))
                            headers = threshold_table.find(_tag("table:table-header-rows"))[0]
                            self.assertEqual(["".join(cell.itertext()) for cell in headers],
                                             ["Fracción", "Umbral (t)", "¿Se supera?"])
                            rows = {"".join(row[0].itertext()): row
                                    for row in threshold_table.findall(_tag("table:table-row"))}
                            self.assertEqual("".join(rows["Hormigón"][2].itertext()), "No")
                            self.assertEqual("".join(rows["Metales"][2].itertext()), "Sí")
                            self.assertEqual([cell[0].get(_tag("text:style-name")) for cell in rows["Metales"]],
                                             ["TableTextRight", "TableTextCenter", "TableTextCenter"])
                            headings = {
                                style.get(_tag("style:name")): style
                                for root in (content, styles)
                                for style in root.iter(_tag("style:style"))
                                if style.get(_tag("style:name"), "").startswith("RcdHeading")
                            }
                            template = _new_report("PRUEBA", "Proyecto RCD", window.report_settings)
                            template_styles = template_paragraph_styles(template.template_header)
                            for level in (1, 2):
                                self.assertEqual(
                                    headings[f"RcdHeading{level}"].get(_tag("style:parent-style-name")),
                                    template_styles.get(
                                        f"heading{level}", template_styles.get("heading", f"Heading{level}"),
                                    ),
                                )
                            self.assertEqual(
                                headings["RcdHeading3"].find(_tag("style:text-properties"))
                                .get(_tag("fo:font-size")), "11pt",
                            )
                        else:
                            reader = PdfReader(target)
                            text = " ".join(page.extract_text() for page in reader.pages)
                            self.assertIn("Tabla 1. Datos del proyecto", " ".join(text.split()))
                            for page in reader.pages:
                                self.assertIn(footer, " ".join(page.extract_text().split()))
                            uri_actions = [
                                ref.get_object().get("/A", {})
                                for page in reader.pages for ref in page.get("/Annots", ())
                            ]
                            self.assertTrue(law_urls <= {action.get("/URI") for action in uri_actions})
                            fills = {tuple(round(float(value) * 255) for value in operands)
                                     for page in reader.pages for operands, operator in page.get_contents().operations
                                     if operator == b"rg"}
                            self.assertTrue({(68, 114, 196), (217, 229, 245)} <= fills)
                        for index in range(8):
                            self.assertIn(f"Texto RCD revisado {index}.", text)
                        normalized = " ".join(text.split())
                        ordered = ("1.1. ANTECEDENTES", "proyecto (Tabla 1).",
                                   "Tabla 1. Datos del proyecto", "1.2. DESCRIPCIÓN DE LA ACTUACIÓN",
                                   "Descripción singular de la obra.", "1.3. IDENTIFICACIÓN DE LOS RESIDUOS")
                        start = normalized.index("proyecto (Tabla 1).")
                        self.assertIn(ordered[0], normalized[:start])
                        offsets = [normalized.index(value, start) for value in ordered[1:]]
                        self.assertEqual(offsets, sorted(offsets))
                        self.assertNotIn("Véase la Tabla", normalized)
                        self.assertNotIn("(según PPTP)", normalized)
                        self.assertNotIn("DESCRIPCIÓN DE LA ACTUACIÓN:", normalized)
                        self.assertIn("Umbral (t) ¿Se supera?", normalized)
                        self.assertNotIn("PENDIENTE EN CONFIGURACIÓN GENERAL", normalized)
                        self.assertNotIn("Los apartados señalados como pendientes", normalized)
                        self.assertNotIn("[texto, revisar]", normalized)
                        self.assertNotIn("[BCCA2023", normalized)
                        self.assertNotIn("La selección automática es una ayuda", normalized)
                        self.assertNotIn("Inventario e inspecciones particulares:", normalized)
                        self.assertIn("Se realizará un inventario previo de residuos peligrosos y se preverá "
                                      "su retirada selectiva en demolición, rehabilitación, reparación y reforma.",
                                      normalized)
                finally:
                    window.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_rcd_qt_restores_valid_state_and_rejects_invalid_json(self) -> None:
        """Usa el mismo validador RCDs al abrir proyectos Qt."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            path = Path(directory) / "project.json"
            path.write_text(
                json.dumps({"items": [], "rcds": {"selected": {"5": "X"}}}),
                encoding="utf-8",
            )
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            with patch.object(QMessageBox, "critical") as error:
                self.assertFalse(window._load_project_file(path))
            error.assert_called_once()
            path.write_text(
                json.dumps({"items": [], "rcds": {
                    "documentation": {"reuse": "Texto"}, "inputs": {"surface": 500},
                    "sources": {"budget": "PEM; exclusión del capítulo 17"},
                    "management": {"prevention": ["industrialized"]},
                }}),
                encoding="utf-8",
            )
            self.assertTrue(window._load_project_file(path))
            self.assertEqual(window.rcd_state["documentation"]["reuse"], "Texto")
            window.budget_items = [ProjectItem("PAV", "01#", "m^2", "Pavimento", 80, 10)]
            window._open_tool("rcd")
            tool = window._project_windows[-1]
            self.assertEqual(float(tool.variables["surface"].text()), 80)
            self.assertTrue(tool.variables["surface"].isReadOnly())
            self.assertTrue(tool.prevention_tab.checkboxes["industrialized"].isChecked())
            self.assertFalse(tool.prevention_tab.checkboxes["purchasing"].isChecked())
            hints = [label.text() for label in tool.pages.widget(0).findChildren(QLabel)]
            self.assertFalse(any("exclusión" in text or "Valor del modelo" in text for text in hints))
            window.budget_items.clear()
            tool.show_inputs()
            self.assertEqual(tool.variables["surface"].text(), "")
            self.assertFalse(tool.variables["surface"].isReadOnly())
            window.close()
            self.application.processEvents()

    def test_safety_report_does_not_recalculate_existing_or_create_basic_chapter(self) -> None:
        """Generar conserva las mediciones y permite el EBSS sin capítulo preventivo."""
        for full_study in (False, True):
            with self.subTest(full_study=full_study), tempfile.TemporaryDirectory() as directory, patch(
                "budget_qt_window.user_data_directory", return_value=Path(directory)
            ):
                window = BudgetMainWindow()
                work = ProjectItem("01AAB00001", "01#", "ud", "Obra", unit_price=100)
                window.budget_items = [work]
                window.chapter_order = ["01#"]
                if full_study:
                    preventive = ProjectItem(
                        "PREV", "02#", "ud", "Protección externa", measurement=7, unit_price=3,
                    )
                    window.budget_items.append(preventive)
                    window.chapter_order.append("02#")
                    window.chapter_titles["02#"] = "Seguridad y Salud"
                window.safety_health_state = serialize_state(
                    proposed_lines([work]), Decimal("2"),
                    study_criteria=(False, False, False, full_study),
                )
                tool = SafetyHealthWindowQt(window)
                proposal = tool.open_proposal()
                original = list(window.budget_items)
                with patch.object(proposal, "create_chapter") as create, patch(
                    "tools.redaccion.safety_health.qt_window.study_work_units", return_value=[]
                ), patch(
                    "tools.redaccion.safety_health.qt_window.review_context", return_value="context"
                ), patch(
                    "tools.redaccion.safety_health.qt_window.restore_review", return_value={"context": "context"}
                ), patch(
                    "tools.redaccion.safety_health.qt_window.study_technical_review",
                    return_value=("context", {}, [])
                ), patch(
                    "tools.redaccion.safety_health.qt_window.technical_review_confirmed", return_value=True
                ), patch(
                    "tools.redaccion.safety_health.qt_window.get_document_save_path", return_value=(Path(directory) / "test.odt", "odt")
                ), patch(
                    "tools.redaccion.safety_health.qt_window.write_study_report", return_value=()
                ) as write, patch(
                    "tools.redaccion.safety_health.qt_window.QMessageBox.information"
                ):
                    proposal.generate_report()
                create.assert_not_called()
                write.assert_called_once()
                self.assertEqual(window.budget_items, original)
                if full_study:
                    self.assertEqual((preventive.measurement, preventive.unit_price), (7, 3))
                proposal.reject()
                tool.reject()
                with patch.object(window, "_confirm_project_change", return_value=True):
                    window.close()
                self.application.processEvents()

    def test_safety_health_qt_reviews_chapter_criteria_centers_and_conditions(self) -> None:
        """Migra el asistente preventivo conservando estado y propuesta."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            item = ProjectItem(
                "01AAB00001", "01#", "m2", "Demolición de bóveda",
                measurement=200, unit_price=15.89, rendimiento=2,
            )
            window.budget_items = [item]
            window.chapter_order = ["01#"]
            state = serialize_state(
                proposed_lines([item]),
                Decimal("20"),
                chapter_selection={"01#": True},
            )
            window.safety_health_state = state
            tool = SafetyHealthWindowQt(window)
            self.assertEqual(len(tool.criteria_checks), 4)
            self.assertEqual(len(tool.lines), 3)
            self.assertFalse(tool.basic_scroll.isAncestorOf(tool.centers_editor))
            self.assertTrue(tool.centers_scroll.isAncestorOf(tool.centers_editor))
            tool.centers_editor.text.setPlainText("Centro manual conservado")
            self.assertGreater(tool.sicess_centers_tab.table.rowCount(), 0)
            tool.sicess_centers_tab.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
            selected_center = window.safety_health_state["centros_sicess_seleccionados"][0]
            self.assertNotIn("drawings", window.safety_health_state)
            self.assertTrue(all(
                tool.drawings_table.item(row, 0).checkState() == Qt.CheckState.Unchecked
                for row in range(tool.drawings_table.rowCount())
            ))
            tool.pages.setCurrentIndex(1)
            self.assertEqual(window.safety_health_state["drawings"]["paper"], "A4")
            self.assertFalse(tool.drawings_include_basic.isChecked())
            tool.drawings_include_basic.setChecked(True)
            tool.drawings_format.setCurrentText("A3")
            first = tool.drawings_table.item(0, 0)
            first.setCheckState(Qt.CheckState.Checked)
            self.assertTrue(window.safety_health_state["drawings"]["selected"]["A3-AUX09"])
            tool.summary_text.setPlainText("Resumen preventivo Qt")
            tool.commit_basic_state()
            self.assertEqual(
                window.safety_health_state["resumen_actuacion"],
                "Resumen preventivo Qt",
            )
            conditions = tool.open_external_conditions()
            self.assertIsInstance(conditions, ExternalConditionsDialogQt)
            conditions.rows["trafico_existente"][1].setCurrentIndex(
                conditions.rows["trafico_existente"][1].findData("yes")
            )
            conditions.save()
            self.assertEqual(
                window.safety_health_state["external_conditions"][
                    "trafico_existente"
                ]["applicability"],
                "yes",
            )
            proposal = tool.open_proposal()
            proposal_codes = [line.code for line in proposal.lines]
            self.assertEqual(proposal.table.rowCount(), len(proposal.lines))
            self.assertEqual(len(proposal_codes), len(set(proposal_codes)))
            self.assertTrue(proposal.insert_button.isEnabled())
            proposal.percentage.setText("20")
            with patch.object(window, "save_project", return_value=False):
                self.assertTrue(proposal.create_chapter())
            self.assertEqual(window.safety_health_state["drawings"]["paper"], "A3")
            self.assertTrue(window.safety_health_state["drawings"]["selected"]["A3-AUX09"])
            self.assertEqual(window.safety_health_state["centros_sicess_seleccionados"][0], selected_center)
            reopened = SafetyHealthWindowQt(window)
            self.assertEqual(reopened.sicess_centers_tab.table.item(0, 0).checkState(), Qt.CheckState.Checked)
            self.assertEqual(reopened.centers_editor.text.toPlainText(), "Centro manual conservado")
            self.assertEqual(reopened.drawings_format.currentText(), "A3")
            self.assertTrue(reopened.drawings_include_basic.isChecked())
            self.assertEqual(reopened.drawings_table.item(0, 0).checkState(), Qt.CheckState.Checked)
            self.assertTrue(
                window.safety_health_state["drawings"]["selected"]["A3-AUX09"]
            )
            reopened.reject()
            generated = [
                row
                for row in window.budget_items
                if row.source.startswith("SS:")
            ]
            self.assertEqual(len(generated), len(proposal.lines))
            self.assertEqual(
                {row.source.removeprefix("SS:") for row in generated},
                set(proposal_codes),
            )
            self.assertFalse(proposal.insert_button.isEnabled())
            proposal.reject()
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_safety_proposal_displays_mapped_units_without_adding_them(self) -> None:
        """Consulta las unidades vinculadas sin incorporarlas al presupuesto."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(self.application.processEvents)
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            item = ProjectItem(
                "01AAB00001", "01#", "m2", "Demolición de bóveda",
                measurement=1, unit_price=15.89,
            )
            window.budget_items = [item]
            window.chapter_order = ["01#"]
            window.safety_health_state = serialize_state(
                proposed_lines([item]), Decimal("2"), chapter_selection={"01#": True},
            )
            tool = SafetyHealthWindowQt(window)
            self.addCleanup(tool.close)
            proposal = tool.open_proposal()
            self.addCleanup(proposal.close)

            self.assertEqual(proposal.tabs.tabText(1), "Vínculos con obra")
            source_index = proposal.work_family_combo.findData("01AAB")
            self.assertGreaterEqual(source_index, 0)
            proposal.work_family_combo.setCurrentIndex(source_index)
            self.assertGreater(proposal.related_families_table.rowCount(), 0)
            self.assertGreater(proposal.related_units_table.rowCount(), 0)
            self.assertTrue(
                proposal.related_units_table.item(0, 0).text().startswith("19")
            )
            related_codes = [unit.code for unit in proposal.related_items]
            proposal_codes = [line.code for line in proposal.lines]
            self.assertTrue(related_codes)
            self.assertEqual(len(proposal_codes), len(set(proposal_codes)))
            self.assertEqual(
                set(related_codes),
                {unit.code for group in proposal.related_groups for unit in group},
            )
            for group in proposal.related_groups:
                selected = [
                    line for line in proposal.lines
                    if line.code in {unit.code for unit in group}
                ]
                self.assertEqual(len(selected), 1)
                self.assertEqual(selected[0].quantity, Decimal("1"))
                unit = next(unit for unit in group if unit.code == selected[0].code)
                self.assertEqual(selected[0].price, unit.price)
                self.assertTrue(selected[0].selected)
            self.assertEqual(window.budget_items, [item])

    def test_safety_proposal_creates_linked_units_once_and_honors_unchecks(self) -> None:
        """Crea cada unidad vinculada una vez y respeta las casillas desmarcadas."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            source = ProjectItem(
                "01AAB00001", "01#", "m2", "Demolición de bóveda",
                measurement=10000, unit_price=15.89,
            )
            window.budget_items = [source]
            window.chapter_order = ["01#"]
            window.safety_health_state = serialize_state(
                [], Decimal("2"), chapter_selection={"01#": True},
            )
            tool = SafetyHealthWindowQt(window)
            self.addCleanup(tool.close)
            proposal = tool.open_proposal()
            self.addCleanup(proposal.close)

            group_id, alternatives = next(
                (group_id, group)
                for group_id, group in proposal.alternative_groups.items()
            )
            combo = proposal.alternative_combos[group_id]
            combo.setCurrentIndex(1)
            excluded_code = str(combo.currentData())
            row = proposal.alternative_rows[group_id]
            self.assertGreaterEqual(proposal.table.rowHeight(row), 42)
            self.assertEqual(
                proposal.table.item(row, 0).data(Qt.ItemDataRole.UserRole),
                excluded_code,
            )
            proposal.table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)

            self.assertTrue(proposal.create_chapter())

            generated_codes = [
                item.source.removeprefix(SAFETY_BUDGET_SOURCE)
                for item in window.budget_items
                if item.source.startswith(SAFETY_BUDGET_SOURCE)
            ]
            self.assertEqual(len(generated_codes), len(set(generated_codes)))
            self.assertFalse(set(item.code for item in alternatives).intersection(generated_codes))
            for line in proposal.lines:
                if line.quantity is None or line.code in {
                    item.code for item in alternatives
                }:
                    continue
                generated = next(code for code in generated_codes if code == line.code)
                generated_item = next(
                    item for item in window.budget_items
                    if item.source == SAFETY_BUDGET_SOURCE + generated
                )
                self.assertEqual(generated_item.measurement, 1)
                self.assertEqual(generated_item.unit_price, float(line.price))

    def test_safety_drawings_can_preview_add_and_restore_custom_svg(self) -> None:
        """La biblioteca personal se previsualiza y su selección se conserva."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ), patch(
            "tools.redaccion.safety_health.drawings.user_library_directory",
            return_value=Path(directory) / "biblioteca",
        ):
            window = BudgetMainWindow()
            item = ProjectItem("01AAB00001", "01#", "m2", "Demolición", measurement=1, unit_price=10)
            window.budget_items = [item]
            window.chapter_order = ["01#"]
            window.safety_health_state = serialize_state(
                proposed_lines([item]), Decimal("2"), chapter_selection={"01#": True},
            )
            tool = SafetyHealthWindowQt(window)
            tool.pages.setCurrentIndex(1)
            tool.drawings_table.selectRow(0)
            self.assertEqual(tool.drawings_preview.currentIndex(), 1)
            path = Path(directory) / "Nueva ficha.svg"
            path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 200">'
                '<rect width="100" height="200"/></svg>', encoding="utf-8",
            )
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                tool._add_drawing()
            row = tool.drawings_table.currentRow()
            self.assertEqual(tool.drawings_table.item(row, 1).text(), "Nueva ficha")
            self.assertEqual(tool.drawings_preview.currentIndex(), 1)
            check = tool.drawings_table.item(row, 0)
            self.assertEqual(check.checkState(), Qt.CheckState.Unchecked)
            code = check.data(Qt.ItemDataRole.UserRole)
            check.setCheckState(Qt.CheckState.Checked)
            tool.drawings_format.setCurrentText("A3")
            self.assertEqual(tool.drawings_table.rowCount(), 12)
            self.assertTrue(window.safety_health_state["drawings"]["selected"][code])
            self.assertTrue(all(
                tool.drawings_table.item(index, 0).data(Qt.ItemDataRole.UserRole).startswith("A3-")
                or tool.drawings_table.item(index, 0).data(Qt.ItemDataRole.UserRole) == code
                for index in range(tool.drawings_table.rowCount())
            ))
            tool.drawings_format.setCurrentText("A4")
            custom_row = next(
                index for index in range(tool.drawings_table.rowCount())
                if tool.drawings_table.item(index, 0).data(Qt.ItemDataRole.UserRole) == code
            )
            self.assertEqual(
                tool.drawings_table.item(custom_row, 0).checkState(),
                Qt.CheckState.Checked,
            )
            reopened = SafetyHealthWindowQt(window)
            row = next(
                row for row in range(reopened.drawings_table.rowCount())
                if reopened.drawings_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == code
            )
            self.assertEqual(reopened.drawings_table.item(row, 0).checkState(), Qt.CheckState.Checked)
            reopened.drawings_table.selectRow(row)
            self.assertEqual(reopened.drawings_preview.currentIndex(), 1)
            reopened.reject()
            next((Path(directory) / "biblioteca").glob("*.svg")).unlink()
            missing = SafetyHealthWindowQt(window)
            row = next(
                row for row in range(missing.drawings_table.rowCount())
                if missing.drawings_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == code
            )
            self.assertEqual(missing.drawings_table.item(row, 0).checkState(), Qt.CheckState.Checked)
            missing.drawings_table.selectRow(row)
            self.assertEqual(missing.drawings_preview.currentIndex(), 0)
            self.assertIn("no está disponible", missing.drawings_preview_message.text())
            missing.drawings_table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
            self.assertFalse(window.safety_health_state["drawings"]["selected"][code])
            missing.reject()
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_safety_health_second_window_fits_small_screen_and_can_continue(self) -> None:
        """Mantiene visible la propuesta en una ventana de 800 × 550."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ), patch(
            "tools.redaccion.safety_health.drawings.user_library_directory",
            return_value=Path(directory) / "biblioteca",
        ):
            window = BudgetMainWindow()
            item = ProjectItem(
                "01AAB00001", "01#", "m2", "Demolición",
                measurement=1, unit_price=10,
            )
            window.budget_items = [item]
            window.chapter_order = ["01#"]
            window.safety_health_state = serialize_state(
                proposed_lines([item]), Decimal("2"), chapter_selection={"01#": True},
            )
            tool = SafetyHealthWindowQt(window)
            tool.resize(800, 750)
            tool.show()
            self.application.processEvents()
            basics = tool.summary_text.parentWidget()
            self.assertLessEqual(basics.height(), basics.sizeHint().height() + 10)
            tool.resize(800, 550)
            self.application.processEvents()
            self.assertLessEqual(tool.width(), 800)
            self.assertLessEqual(tool.height(), 550)
            button = next(
                button for button in tool.findChildren(QPushButton)
                if button.text() == "Revisar propuesta de unidades…"
            )
            self.assertTrue(button.isVisible())
            self.assertTrue(tool.rect().contains(button.mapTo(tool, button.rect().bottomRight())))
            tool.pages.setCurrentIndex(tool.pages.count() - 1)
            tool.centers_tabs.setCurrentIndex(1)
            tool.centers_editor.tabs.setCurrentIndex(1)
            self.application.processEvents()
            last_field = list(tool.centers_editor.fields.values())[-1]
            tool.centers_scroll.ensureWidgetVisible(last_field)
            self.application.processEvents()
            viewport = tool.centers_scroll.viewport()
            self.assertGreater(tool.centers_scroll.verticalScrollBar().value(), 0)
            self.assertLessEqual(
                last_field.mapTo(viewport, last_field.rect().bottomRight()).y(),
                viewport.height(),
            )
            tool.pages.setCurrentIndex(0)
            self.application.processEvents()
            self.assertTrue(tool.rect().contains(button.mapTo(tool, button.rect().bottomRight())))
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            self.assertIsNotNone(tool._proposal)
            self.assertTrue(tool._proposal.isVisible())
            tool._proposal.close()
            tool.close()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_safety_health_chapter_selector_requires_nonempty_scope(self) -> None:
        """La selección inicial Qt conserva la obligatoriedad de un capítulo."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [
                ProjectItem("P", "01#", "ud", "Obra", 1, 10)
            ]
            dialog = ChapterSelectionDialogQt(window, lambda choices: None)
            scroll = next(
                child for child in dialog.findChildren(QScrollArea)
            )
            self.assertTrue(scroll.widgetResizable())
            self.assertLessEqual(dialog.height(), 560)
            self.assertGreater(dialog.height(), 0)
            self.assertTrue(all(
                check.isChecked() for check in dialog.choices.values()
            ))
            for check in dialog.choices.values():
                check.setChecked(False)
            with patch.object(QMessageBox, "critical") as error:
                dialog.accept_selection()
            error.assert_called_once()
            dialog.reject()
            window.close()
            self.application.processEvents()

    def test_pptp_qt_generates_selected_format_atomically(self) -> None:
        """Genera PDF y ODT mediante un temporal con la extensión elegida."""
        from tools.redaccion.pptp.document import write_document

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [ProjectItem("01AAB00001", "01#", "m2", "Partida PPTP", 1, 10)]
            window.chapter_order = ["01#"]
            window.chapter_titles = {"01#": "Obra"}
            try:
                for output_format in ("pdf", "odt"):
                    with self.subTest(output_format=output_format):
                        window.report_settings.output_format = "odt" if output_format == "pdf" else "pdf"
                        target = Path(directory) / f"PPTP.{output_format}"
                        target.write_bytes(b"contenido anterior")
                        tool = PptpWindowQt(window)
                        for field in tool.variables.values():
                            if not field.text().strip():
                                field.setText("Dato de prueba")
                        tool.variables["plazo_ejecucion"].setText("18 meses")
                        tool.summary.setPlainText("Resumen de obra")
                        with (
                            patch("tools.redaccion.pptp.qt_window.get_document_save_path",
                                  return_value=(target, output_format)),
                            patch("tools.redaccion.pptp.qt_window.write_document", wraps=write_document) as writer,
                            patch.object(window, "save_project", return_value=True),
                            patch.object(QMessageBox, "information"),
                        ):
                            tool.generate()
                        temporary = writer.call_args.args[1]
                        self.assertEqual(temporary.suffix, target.suffix)
                        self.assertEqual(temporary.parent, target.parent)
                        self.assertFalse(temporary.exists())
                        if output_format == "pdf":
                            self.assertTrue(target.read_bytes().startswith(b"%PDF-"))
                        else:
                            with ZipFile(target) as document:
                                self.assertEqual(
                                    document.read("mimetype"),
                                    b"application/vnd.oasis.opendocument.text",
                                )
            finally:
                window.is_dirty = False
                window.close()
                self.application.processEvents()

    def test_pptp_qt_keeps_three_steps_manual_sheets_and_price_settings(self) -> None:
        """Migra el asistente PPTP sin perder asignaciones ni revisión económica."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [
                ProjectItem(
                    "01AAB00001", "01#", "m2", "Partida PPTP", 1, 10
                )
            ]
            window.chapter_order = ["01#"]
            window.chapter_titles = {"01#": "Obra"}
            window._open_tool("pptp")
            tool = window._project_windows[-1]
            self.assertIsInstance(tool, PptpWindowQt)
            window._open_tool("pptp")
            self.assertEqual(len(window._project_windows), 1)
            self.assertEqual(tool.pages.count(), 3)
            self.assertIn(tool.toc_depth.currentText(), tuple(str(i) for i in range(1, 7)))
            tool.price_revision.setChecked(True)
            self.assertTrue(tool.variables["FORMULA_REVISION_PRECIOS"].isEnabled())
            for key, field in tool.variables.items():
                if not field.text().strip():
                    field.setText("Dato de prueba")
            tool.variables["plazo_ejecucion"].setText("18 meses")
            tool.summary.setPlainText("Resumen de obra")
            tool.open_library_editor()
            self.assertGreater(
                tool.library_editor.members.count(),
                len(tool.automatic) + len(tool.unmatched),
            )
            tool.library_editor.reject()
            tool.accept_step()
            self.assertEqual(tool.pages.currentIndex(), 1)
            tool.accept_step()
            self.assertEqual(tool.pages.currentIndex(), 2)
            before = len(tool.unmatched)
            if tool.manual_table.rowCount():
                tool.manual_table.selectRow(0)
                tool.add_sheet()
                self.assertEqual(len(tool.unmatched), before + 1)
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_certifications_qt_reconciles_plan_edits_and_justification(self) -> None:
        """Migra plan mensual, certificación, conciliación y justificación."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [
                ProjectItem(
                    "P", "01#", "m2", "Partida",
                    measurement=100, unit_price=10, rendimiento=.5,
                )
            ]
            window.chapter_order = ["01#"]
            window._open_tool("certifications")
            tool = window._project_windows[-1]
            self.assertIsInstance(tool, CertificationWindowQt)
            window._open_tool("certifications")
            self.assertEqual(len(window._project_windows), 1)
            self.assertEqual(tool.table.rowCount(), 1)
            last_end = max(act.end_date for act in tool.activities)
            self.assertEqual(
                tool.months[-1].start,
                date(last_end.year + (last_end.month + 5) // 12, (last_end.month + 5) % 12 + 1, 1),
            )
            self.assertEqual(tool.table.columnCount(), 4 + 2 * len(tool.months))
            tool.margin_spin.setValue(0)
            self.assertEqual(tool.months[-1].start, last_end.replace(day=1))
            tool.margin_spin.setValue(6)
            month = tool.months[0]
            initial_next = tool.plan[0][1]
            tool.commit_certification(0, 0, str(tool.plan[0][0] - 25))
            self.assertEqual(tool.items[0].certifications[month.key], tool.plan[0][0])
            self.assertGreater(tool.plan[0][1], initial_next)
            tool.select_certification(0, 0)
            tool.justification.setPlainText("Medición ejecutada")
            self.assertEqual(
                tool.items[0].certification_justifications[month.key],
                "Medición ejecutada",
            )
            self.assertTrue(tool.dirty)
            with patch.object(QMessageBox, "critical") as error:
                tool.commit_certification(0, 0, "-1")
            error.assert_called_once()
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_certification_bc3_view_and_import(self) -> None:
        """Una certificación aislada es de solo lectura y puede importarse en su mes."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            path = Path(directory) / "cert.bc3"
            path.write_text(
                "~V|TEST|FIEBDC-3/2020|||ANSI||3|1|31052026|\n"
                "~C|ROOT##||Obra|0||0|\n"
                "~C|CAP#||Capítulo|0||0|\n"
                "~C|P|m|Partida|10||0|\n"
                "~D|ROOT##|CAP\\1\\1\\|\n"
                "~D|CAP#|P\\1\\5\\|\n"
                "~M|CAP\\P|1\\1\\|5||\n", encoding="cp1252",
            )
            window = BudgetMainWindow()
            window._load_budget_file(path)
            self.assertTrue(window.certification_read_only)
            self.assertEqual(window.budget_items[0].measurement, 5)
            self.assertIsNone(window.project_path)
            self.assertFalse(path.with_suffix("").exists())
            self.assertTrue(window.description.isReadOnly())
            self.assertFalse(window._budget_toolbar.isEnabled())
            self.assertFalse(window._tools_menu.isEnabled())
            self.assertFalse(window._tracking_menu.isEnabled())
            self.assertFalse(window._utilities_menu.isEnabled())
            self.assertFalse(window.save_project())
            window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
            with patch.object(window, "rename_chapter") as edit:
                window.edit_selection()
                edit.assert_not_called()
            with patch("PySide6.QtWidgets.QInputDialog.getText", return_value=("Obra", True)):
                window.new_project()
            self.assertFalse(window.certification_read_only)
            self.assertTrue(window._budget_toolbar.isEnabled())
            self.assertTrue(window._tracking_menu.isEnabled())
            self.assertTrue(window._utilities_menu.isEnabled())
            window.budget_items = [ProjectItem("P", "CAP#", "m", "Partida", 100, 10)]
            window.chapter_order = ["CAP#"]
            window._open_tool("certifications")
            tool = window._project_windows[-1]
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
            ):
                tool.import_bc3()
            self.assertEqual(window.budget_items[0].measurement, 100)
            self.assertEqual(window.budget_items[0].certifications["2026-05-01"], 50)
            self.assertEqual(tool.months[0].key, "2026-05-01")
            self.assertGreaterEqual(len(tool.months), 7)
            self.assertTrue(tool.dirty)
            store = CollaborativeProjectStore.create_from_payload(
                Path(directory) / "collaborative", window, ReportSettings()
            )
            self.assertEqual(
                store.load().items[0].certification_bc3["2026-05-01"]["quantity"], 5,
            )
            project = Path(directory) / "project.json"
            window.project_path = project
            tool.save_changes()
            self.assertTrue(project.is_file())
            tool.reject()
            self.assertTrue(window._load_project_file(project))
            self.assertEqual(window.budget_items[0].measurement, 100)
            self.assertEqual(window.budget_items[0].certifications["2026-05-01"], 50)
            window._open_tool("certifications")
            restored = window._project_windows[-1]
            self.assertEqual(restored.months[0].key, "2026-05-01")
            self.assertEqual(restored.table.horizontalHeaderItem(5).text(), "Certificación 1")
            second = Path(directory) / "cert2.bc3"
            second.write_text(
                path.read_text(encoding="cp1252")
                .replace("|3|1|31052026|", "|3|2|30062026|")
                .replace("\\1\\5\\|", "\\1\\8\\|")
                .replace("|5||", "|8||"),
                encoding="cp1252",
            )
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(second), "")),
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
            ):
                restored.import_bc3()
            self.assertEqual(window.budget_items[0].certifications["2026-06-01"], 30)
            self.assertEqual(window.budget_items[0].measurement, 100)
            restored.reject()
            window.is_dirty = False
            window.close()
            window.deleteLater()
            self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.application.processEvents()

    def test_recent_certification_keeps_menus_alive_after_show(self) -> None:
        """Abre una certificación reciente después de mostrar y decorar la ventana."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            path = Path(directory) / "cert.bc3"
            path.write_text(
                "~V|TEST|FIEBDC-3/2020|||ANSI||3|1|31052026|\n"
                "~C|ROOT##||Obra|0||0|\n"
                "~C|CAP#||Capítulo|0||0|\n"
                "~C|P|m|Partida|10||0|\n"
                "~D|ROOT##|CAP\\1\\1\\|\n"
                "~D|CAP#|P\\1\\5\\|\n",
                encoding="cp1252",
            )
            window = BudgetMainWindow()
            try:
                window.budget_dataset = Bc3Dataset(path)
                window.source_budget_path = path
                window.budget_items = window.budget_dataset.to_project_items()
                window.chapter_order = ["CAP#"]
                root = Path(directory) / "proyecto"
                CollaborativeProjectStore.create_from_payload(root, window, ReportSettings())
                original = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
                window.show()
                self.application.processEvents()
                with patch.object(window, "_confirm_project_change", return_value=True):
                    window._open_recent_project(root)
                self.assertTrue(window.certification_read_only)
                self.assertEqual(window.budget_items[0].measurement, 5)
                self.assertFalse(window._reports_menu.isEnabled())
                self.assertFalse(window._collaboration_menu.isEnabled())
                if hasattr(window, "_bim_menu"):
                    self.assertFalse(window._bim_menu.isEnabled())
                self.assertEqual(original, {p: p.read_bytes() for p in original})
                with patch("PySide6.QtWidgets.QInputDialog.getText", return_value=("Obra", True)):
                    window.new_project()
                self.assertTrue(window._reports_menu.isEnabled())
                self.assertTrue(window._collaboration_menu.isEnabled())
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_budget_level_navigation_and_full_view(self) -> None:
        """Navega por doble clic sin alterar el presupuesto ni el modo original."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                resource = Concept("MAT", "kg", "Material", 3, "3")
                window.budget_items = [
                    ProjectItem(
                        "P1", "01#", "m", "Partida bajo subcapítulo", 2, 10,
                        subchapter="SUB#", decomposition=[("MAT", 2)],
                        component_concepts={"MAT": resource},
                    ),
                    ProjectItem("P2", "01#", "ud", "Partida directa", 1, 5),
                    ProjectItem("P3", "02#", "ud", "Otra partida", 1, 6),
                ]
                window.chapter_order = ["01#", "02#"]
                window.chapter_titles = {
                    "01#": "Primer capítulo", "02#": "Segundo capítulo", "SUB#": "Subcapítulo",
                }
                window.refresh_budget_tree()
                window._reset_history()
                window.show()
                self.application.processEvents()
                self.assertFalse(window.budget_level_button.icon().isNull())
                original_total = window.summary_label.text()
                window.budget_tree.topLevelItem(0).setExpanded(False)
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(1))
                window.budget_level_button.click()
                self.assertEqual(window.budget_tree.topLevelItemCount(), 2)
                self.assertEqual(window.budget_tree.topLevelItem(0).childCount(), 0)
                self.assertFalse(window.budget_level_back.isEnabled())
                self.assertFalse(window.budget_expansion_action.isEnabled())
                window.budget_search.setText("MAT")
                self.assertFalse(window.budget_tree.topLevelItem(0).isHidden())
                self.assertTrue(window.budget_tree.topLevelItem(1).isHidden())
                window.budget_search.clear()

                def open_row(index: int) -> None:
                    """Abre una fila mediante el mismo doble clic que usa el usuario."""
                    row = window.budget_tree.topLevelItem(index)
                    rect = window.budget_tree.visualRect(
                        window.budget_tree.indexFromItem(row, 0)
                    )
                    QTest.mouseClick(
                        window.budget_tree.viewport(), Qt.MouseButton.LeftButton,
                        pos=rect.center(),
                    )
                    QTest.mouseDClick(
                        window.budget_tree.viewport(), Qt.MouseButton.LeftButton,
                        pos=rect.center(),
                    )
                    self.application.processEvents()

                open_row(0)
                self.assertEqual(
                    [window.budget_tree.topLevelItem(i).text(0) for i in range(2)],
                    ["SUB", "P2"],
                )
                self.assertIn("Primer capítulo", window.budget_level_label.toolTip() or window.budget_level_label.text())
                open_row(0)
                self.assertEqual(window.budget_tree.topLevelItem(0).text(0), "P1")
                open_row(0)
                self.assertEqual(window.budget_tree.topLevelItem(0).text(0), "MAT")
                window.toggle_budget_resource_filter("3")
                self.assertIn("Filtro de recursos", window.budget_level_label.toolTip() or window.budget_level_label.text())
                self.assertFalse(window.budget_level_back.isEnabled())
                window.toggle_budget_resource_filter("3")
                self.assertEqual(window.budget_tree.topLevelItem(0).text(0), "MAT")
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
                self.assertEqual(window.selected_budget_index, 0)
                window.budget_search.setText("inexistente")
                self.assertTrue(window.budget_tree.topLevelItem(0).isHidden())
                self.assertIsNone(window.selected_budget_index)
                window.budget_search.clear()
                self.assertFalse(window.budget_tree.topLevelItem(0).isHidden())
                window.budget_level_back.click()
                self.assertEqual(window.budget_tree.topLevelItem(0).text(0), "P1")
                window.budget_level_back.click()
                self.assertEqual(window.budget_tree.topLevelItem(1).text(0), "P2")
                open_row(1)
                self.assertEqual(window.budget_tree.topLevelItemCount(), 0)
                window.budget_level_back.click()
                window.budget_level_button.click()
                self.assertEqual(window.budget_tree.topLevelItemCount(), 2)
                self.assertGreater(window.budget_tree.topLevelItem(0).childCount(), 0)
                self.assertFalse(window.budget_tree.topLevelItem(0).isExpanded())
                self.assertEqual(window.budget_tree.currentItem(), window.budget_tree.topLevelItem(1))
                self.assertTrue(window.budget_expansion_action.isEnabled())
                self.assertEqual(window.summary_label.text(), original_total)
                self.assertFalse(window.is_dirty)
                with patch.object(window, "edit_selection") as edit:
                    open_row(0)
                    edit.assert_called_once()

                window._set_certification_read_only(True)
                window.budget_level_button.click()
                self.assertTrue(window.budget_level_button.isChecked())
                open_row(0)
                self.assertEqual(window.budget_tree.topLevelItemCount(), 2)
                self.assertTrue(window.description.isReadOnly())
                with patch("PySide6.QtWidgets.QInputDialog.getText", return_value=("Nuevo", True)):
                    window.new_project()
                self.assertTrue(window.budget_level_button.isChecked())
                self.assertFalse(window.budget_level_back.isEnabled())
                self.assertEqual(window.budget_tree.topLevelItemCount(), 0)
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_budget_text_edits_inline_without_changing_codes(self) -> None:
        """Edita capítulos, subcapítulos y partidas sin abrir diálogos ni alterar códigos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#"]
                window.chapter_titles = {"01#": "Capítulo", "SUB#": "Subcapítulo"}
                window.budget_items = [
                    ProjectItem("P1", "01#", "ud", "Partida", 1, 10, subchapter="SUB#"),
                ]
                window.refresh_budget_tree()
                window._reset_history()
                window.show()
                self.application.processEvents()

                def edit_text(row, text: str, key=Qt.Key.Key_Return) -> None:
                    """Abre la celda con doble clic y confirma o cancela."""
                    rect = window.budget_tree.visualRect(
                        window.budget_tree.indexFromItem(row, 2)
                    )
                    QTest.mouseClick(
                        window.budget_tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center()
                    )
                    QTest.mouseDClick(
                        window.budget_tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center()
                    )
                    self.application.processEvents()
                    editor = QApplication.focusWidget()
                    self.assertIsInstance(editor, QLineEdit)
                    self.assertGreaterEqual(editor.geometry().height(), editor.sizeHint().height())
                    editor.selectAll()
                    QTest.keyClicks(editor, text)
                    QTest.keyClick(editor, key)
                    self.application.processEvents()

                chapter = window.budget_tree.topLevelItem(0)
                subchapter = chapter.child(0)
                item = subchapter.child(0)
                chapter.setExpanded(True)
                subchapter.setExpanded(True)
                self.application.processEvents()
                with patch.object(window, "edit_selection") as dialog:
                    edit_text(chapter, "Nuevo capitulo")
                    edit_text(subchapter, "Nuevo subcapitulo")
                    edit_text(item, "Nuevo resumen")
                    dialog.assert_not_called()
                self.assertEqual(window.chapter_order, ["01#"])
                self.assertEqual(window.chapter_titles["01#"], "Nuevo capitulo")
                self.assertEqual(window.chapter_titles["SUB#"], "Nuevo subcapitulo")
                self.assertEqual(window.budget_items[0].code, "P1")
                self.assertEqual(window.budget_items[0].summary, "Nuevo resumen")
                self.assertTrue(window.is_dirty)
                edit_text(item, "Cancelado", Qt.Key.Key_Escape)
                self.assertEqual(window.budget_items[0].summary, "Nuevo resumen")
                edit_text(item, " ")
                self.assertEqual(window.budget_items[0].summary, "Nuevo resumen")
                self.assertIn("vacío", window.statusBar().currentMessage())
                with patch.object(window, "_acquire_item_lock", return_value=True), patch.object(
                    window, "_release_item_lock"
                ) as release_lock:
                    edit_text(item, "Edicion bloqueada", Qt.Key.Key_Escape)
                    release_lock.assert_called_once_with(window.budget_items[0].storage_id)
                    self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                    release_lock.assert_called_once()
                window.undo_last_action()
                self.assertEqual(window.budget_items[0].summary, "Partida")
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_budget_level_insert_and_edit_follow_item_location(self) -> None:
        """Las acciones de edición conservan una selección visible por niveles."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#", "02#"]
                window.budget_items = [
                    ProjectItem("P1", "01#", "m", "Original", 2, 10, subchapter="SUB#"),
                ]
                window.refresh_budget_tree()
                window.budget_level_button.click()
                item = ProjectItem("P2", "02#", "m", "Añadida", 3, 5)
                window._insert_item(item)
                self.assertEqual(window.budget_tree.currentItem().text(0), "P2")
                self.assertEqual(window.selected_budget_index, 1)
                values = {
                    "chapter": "01#", "subchapter": "SUB#", "code": "P2",
                    "unit": "m", "summary": "Añadida", "measurement": 3,
                    "price": 5, "rendimiento": 0,
                }
                with patch("budget_qt_window.ItemEditor") as editor:
                    editor.return_value.exec.return_value = QDialog.DialogCode.Accepted
                    editor.return_value.values.return_value = values
                    window.edit_selection()
                self.assertEqual(window.budget_tree.currentItem().text(0), "P2")
                self.assertEqual(window.budget_items[1].subchapter, "SUB#")
                self.assertIn("SUB", window.budget_level_label.toolTip() or window.budget_level_label.text())
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_budget_context_menu_inserts_after_and_deletes_selected_rows(self) -> None:
        """Las acciones contextuales se aplican a la fila pulsada y conservan el orden."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#", "02#"]
                window.chapter_titles = {"01#": "Primero", "02#": "Segundo"}
                window.budget_items = [
                    ProjectItem("P1", "01#", "ud", "Primera", 1, 10),
                    ProjectItem("P2", "01#", "ud", "Segunda", 1, 10),
                    ProjectItem("P3", "02#", "ud", "Tercera", 1, 10),
                ]
                window.refresh_budget_tree()
                window.show()
                self.application.processEvents()

                def invoke(row, label: str) -> None:
                    """Selecciona la acción contextual correspondiente a la fila."""
                    rect = window.budget_tree.visualRect(
                        window.budget_tree.indexFromItem(row, 0)
                    )

                    errors = []

                    def trigger():
                        """Ejecuta la acción sin mostrar un menú modal en la prueba."""
                        menu = QApplication.activePopupWidget()
                        try:
                            if not isinstance(menu, QMenu):
                                raise AssertionError("No se abrió el menú contextual.")
                            action = next(action for action in menu.actions() if action.text() == label)
                            menu.setActiveAction(action)
                            QTest.keyClick(menu, Qt.Key.Key_Return)
                        except (AssertionError, StopIteration) as exc:
                            errors.append(exc)
                        finally:
                            if errors and isinstance(menu, QMenu):
                                menu.close()

                    QTimer.singleShot(0, trigger)
                    window._budget_context_menu(rect.center())
                    if errors:
                        raise errors[0]
                    self.application.processEvents()

                chapter = window.budget_tree.topLevelItem(0)
                chapter.setExpanded(True)
                self.application.processEvents()
                values = {
                    "chapter": "01#", "subchapter": "", "code": "PN",
                    "unit": "ud", "summary": "Nueva", "measurement": 1,
                    "price": 5, "rendimiento": 0,
                }
                with patch("budget_qt_window.ItemEditor") as editor:
                    editor.return_value.exec.return_value = QDialog.DialogCode.Accepted
                    editor.return_value.values.return_value = values
                    invoke(chapter.child(0), "Añadir partida…")
                    editor.return_value.chapter.setText.assert_called_once_with("01#")
                self.assertEqual([item.code for item in window.budget_items], ["P1", "PN", "P2", "P3"])

                with patch("PySide6.QtWidgets.QInputDialog.getText",
                           side_effect=[("03", True), ("Nuevo capítulo", True)]):
                    invoke(window.budget_tree.topLevelItem(0), "Añadir capítulo…")
                self.assertEqual(window.chapter_order, ["01#", "02#"])
                self.assertEqual(window.subchapters, {"01#": ["03#"]})
                chapter = window.budget_tree.topLevelItem(0)
                chapter.setExpanded(True)
                self.application.processEvents()
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    invoke(chapter.child(2), "Eliminar partida…")
                    chapter = window.budget_tree.topLevelItem(0)
                    chapter.setExpanded(True)
                    self.application.processEvents()
                    invoke(chapter.child(0), "Eliminar subcapítulo…")
                self.assertEqual([item.code for item in window.budget_items], ["P1", "P2", "P3"])
                self.assertEqual(window.chapter_order, ["01#", "02#"])
                self.assertEqual(window.subchapters, {"01#": []})
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_budget_selection_clears_stale_item_index(self) -> None:
        """Una selección desactualizada no accede fuera de la lista de partidas."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            window.chapter_order = ["01#"]
            window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10)]
            window.refresh_budget_tree()
            row = window.budget_tree.topLevelItem(0).child(0)
            window.budget_tree.setCurrentItem(row)
            self.assertEqual(window.selected_budget_index, 0)
            window.budget_items.clear()
            window.on_budget_selection()
            self.assertIsNone(window.selected_budget_index)
            self.assertFalse(window.description.isEnabled())

    def test_subchapter_context_respects_parent_chapter(self) -> None:
        """Añade y elimina partidas solo en el subcapítulo y capítulo elegidos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#", "02#"]
                window.chapter_titles = {"SUB#": "Subcapítulo compartido"}
                window.budget_items = [
                    ProjectItem("P1", "01#", "ud", "Primera", 1, 10, subchapter="SUB#"),
                    ProjectItem("P2", "02#", "ud", "Segunda", 1, 10, subchapter="SUB#"),
                ]
                window.refresh_budget_tree()
                row = window.budget_tree.topLevelItem(0).child(0)
                window.budget_tree.setCurrentItem(row)
                values = {
                    "chapter": "01#", "subchapter": "SUB#", "code": "PN",
                    "unit": "ud", "summary": "Nueva", "measurement": 1,
                    "price": 5, "rendimiento": 0,
                }
                with patch("budget_qt_window.ItemEditor") as editor:
                    editor.return_value.exec.return_value = QDialog.DialogCode.Accepted
                    editor.return_value.values.return_value = values
                    window._context_add_item()
                    editor.return_value.subchapter.setText.assert_called_once_with("SUB#")
                self.assertEqual([item.code for item in window.budget_items], ["PN", "P1", "P2"])
                row = window.budget_tree.topLevelItem(0).child(0)
                window.budget_tree.setCurrentItem(row)
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window._context_delete_subchapter()
                self.assertEqual([item.code for item in window.budget_items], ["P2"])
                self.assertEqual(window.chapter_titles["SUB#"], "Subcapítulo compartido")
            finally:
                window.is_dirty = False
                window.close()
                self.application.processEvents()

    def test_budget_level_button_shows_pressed_state_in_both_themes(self) -> None:
        """El botón conserva un aspecto pulsado y un icono legible al cambiar de tema."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                apply_theme(self.application, "light")
                window.show()
                self.application.processEvents()
                button = window.budget_level_button
                unpressed = button.grab().toImage()
                light_icon = button.icon().pixmap(32, 32).toImage()
                button.click()
                self.application.processEvents()
                pressed = button.grab().toImage()
                changed = sum(
                    unpressed.pixel(x, y) != pressed.pixel(x, y)
                    for y in range(unpressed.height()) for x in range(unpressed.width())
                )
                self.assertGreater(changed, unpressed.width() * unpressed.height() // 5)
                self.assertTrue(button.isChecked())
                apply_theme(self.application, "dark")
                self.application.processEvents()
                dark_icon = button.icon().pixmap(32, 32).toImage()

                def ink_lightness(image) -> int:
                    """Mide el color de un trazo opaco del icono."""
                    return next(
                        image.pixelColor(x, y).lightness()
                        for y in range(image.height()) for x in range(image.width())
                        if image.pixelColor(x, y).alpha() > 200
                    )

                self.assertGreater(ink_lightness(dark_icon), ink_lightness(light_icon))
                self.assertTrue(button.isChecked())
                button.click()
                self.assertFalse(button.isChecked())
            finally:
                apply_theme(self.application, "light")
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_planning_qt_roundtrips_parameters_sequence_and_shared_state(self) -> None:
        """Migra calendario, edición de actividades y estado compartido."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window.budget_items = [
                ProjectItem(
                    "P1", "01#", "m2", "Primera", 16, 10, rendimiento=1
                ),
                ProjectItem(
                    "P2", "01#", "m2", "Segunda", 8, 10, rendimiento=1
                ),
            ]
            window.chapter_order = ["01#"]
            window._open_tool("planning")
            tool = window._project_windows[-1]
            self.assertIsInstance(tool, PlanningWindowQt)
            window._open_tool("planning")
            self.assertEqual(len(window._project_windows), 1)
            self.assertEqual(tool.table.rowCount(), 2)
            tool.commit_cell(tool.activities[0], "teams", "2")
            self.assertEqual(tool.activities[0].duration, 1)
            self.assertEqual(
                window.planning_state["activities"][0]["teams"], 2
            )
            tool.sequence_chain()
            self.assertEqual(
                [activity.pred for activity in tool.activities],
                [None, 1],
            )
            tool.new_holiday_date.setText("10/12/2026")
            tool.new_holiday_description.setText("Festivo Qt")
            tool.add_holiday()
            self.assertIn(
                "2026-12-10",
                [entry["date"] for entry in tool.to_state()["params"]["holidays"]],
            )
            with patch.object(window, "save_project", return_value=True):
                tool.save_changes()
            self.assertFalse(tool.dirty)
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_planning_phases_keep_export_and_monthly_progress_split(self) -> None:
        """Conserva el reparto al guardar y no imputa avance en el mes de pausa."""
        from datetime import date
        from xml.etree import ElementTree as ET
        from zipfile import ZipFile

        from pypdf import PdfReader
        from tools.seguimiento.certifications import economic_months, planned_monthly_amounts
        from tools.redaccion.planning.document import write_planning_report

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            window.budget_items = [ProjectItem("P1", "01#", "m²", "Pavimento", 100, 10, rendimiento=0.8)]
            window.planning_state = {
                "params": {"start": "2027-01-04", "holidays": [], "phases": [
                    {"name": "Tramo norte"}, {"name": "Tramo sur", "lag": 40},
                ]},
                "activities": [{"chapter": "01#", "code": "P1", "phase_shares": {"0": 40, "1": 60}}],
            }
            tool = PlanningWindowQt(window)
            activity = tool.activities[0]
            self.assertEqual(tool.table.rowCount(), 1)
            self.assertEqual(tool.to_state()["activities"][0]["phase_shares"], {"0": 40, "1": 60})
            self.assertEqual([(segment.quantity, segment.duration) for segment in activity.segments], [(40, 4), (60, 6)])
            self.assertEqual(
                [segment.start_date for segment in activity.segments],
                [date(2027, 1, 4), date(2027, 3, 5)],
            )
            self.assertEqual(planned_monthly_amounts(
                tool.activities, tool.params, economic_months(tool.params.start, 3),
            ), [[400, 0, 600]])
            for output_format in ("pdf", "odt"):
                target = Path(directory) / f"plan.{output_format}"
                settings = ReportSettings(output_format=output_format)
                write_planning_report(tool.activities, tool.params, target, settings, "Pavimentación", str)
                if output_format == "pdf":
                    text = " ".join(page.extract_text() for page in PdfReader(target).pages)
                else:
                    with ZipFile(target) as archive:
                        text = " ".join(ET.fromstring(archive.read("content.xml")).itertext())
                self.assertIn("[Tramo norte]", text)
                self.assertIn("[Tramo sur]", text)
            with patch("tools.redaccion.planning.qt_window.tempfile.gettempdir", return_value=directory):
                png, pdf = tool._generate_figure()
                self.assertTrue(png.is_file())
                self.assertTrue(pdf.is_file())
            window.is_dirty = False

    def test_overlapping_phases_do_not_overlap_segments_of_one_activity(self) -> None:
        """Adelanta la siguiente fase sin programar dos veces a la vez la misma partida."""
        from datetime import date
        from tools._shared.scheduling import PlanActivity, PlanParams, PlanPhase, schedule, validate_phase_shares

        items = [
            PlanActivity(1, "01#", "", "A", "", "m", 100, 1000, 0.8, phase_shares={0: 40, 1: 60}),
            PlanActivity(2, "01#", "", "B", "", "m", 80, 800, 1, phase_shares={0: 100}),
            PlanActivity(3, "01#", "", "C", "", "m", 8, 80, 1, phase_shares={1: 100}),
            PlanActivity(4, "02#", "", "D", "", "ud", 1, 30, 0, continuous=True),
        ]
        params = PlanParams(start=date(2027, 1, 4), holidays=[], phases=[PlanPhase("A"), PlanPhase("B", -8)])
        schedule(items, params)
        first, second = items[0].segments
        self.assertEqual(first.finish_offset, second.start_offset)
        self.assertEqual(items[2].start_offset, 2)
        self.assertLess(items[2].start_offset, items[1].finish_offset)
        self.assertEqual(items[3].finish_offset, 10)
        params.phases[1] = PlanPhase("B")
        schedule(items, params)
        self.assertEqual(items[2].start_offset, items[1].finish_offset)
        with self.assertRaisesRegex(ValueError, "sumar 100"):
            validate_phase_shares({0: 40, 1: 50}, 2)

    def test_invoicing_qt_preserves_matrix_assignments_and_review_lines(self) -> None:
        """Migra registro, visor, matriz y asignaciones persistentes."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            dataset = Bc3Dataset.__new__(Bc3Dataset)
            dataset.concepts = {
                "MO": Concept("MO", "h", "Operario", 10, "1"),
                "MAT": Concept("MAT", "kg", "Material", 3, "3"),
                "MAQ": Concept("MAQ", "h", "Equipo", 5, "2"),
                "AUX": Concept(
                    "AUX", "ud", "Auxiliar", 8, "0",
                    children=[("MAT", 1), ("MAQ", 1)],
                ),
            }
            window.budget_dataset = dataset
            window.budget_items = [
                ProjectItem(
                    "P1", "01#", "m", "Unidad uno", measurement=2,
                    unit_price=35, decomposition=[
                        ("MO", 2), ("MAT", 1), ("AUX", 1)
                    ], component_prices={"MO": 12},
                ),
                ProjectItem("P2", "01#", "ud", "Sin descomposición", unit_price=50),
            ]
            window.reference_bases = []
            window.chapter_order = ["01#"]
            window.chapter_titles = {}
            window.invoicing_state = InvoiceState(
                invoices=[
                    Invoice(
                        "one",
                        "Factura",
                        date="01/02/2026",
                        declared=30,
                        lines=[InvoiceLine("MAT", 30)],
                    )
                ]
            ).to_dict()
            window._open_tool("invoicing")
            tool = window._project_windows[-1]
            self.assertIsInstance(tool, InvoicingWindowQt)
            window._open_tool("invoicing")
            self.assertEqual(len(window._project_windows), 1)
            self.assertEqual(tool.register.rowCount(), 1)
            self.assertGreater(tool.table.rowCount(), 0)
            invoice = tool.current_invoice()
            self.assertIsNotNone(invoice)
            row_id = tool.data.rows[0].id
            self.assertTrue(tool.commit_cell(invoice.id, row_id, "12,50"))
            self.assertEqual(invoice.amounts[row_id], 12.5)
            self.assertEqual(
                window.invoicing_state["invoices"][0]["amounts"][row_id],
                12.5,
            )
            tool.resource_filter = "Material"
            tool.refresh()
            self.assertTrue(all(
                tool.visible_rows[index][1][0].kind == "Material"
                for index in range(len(tool.visible_rows))
            ))
            tool.reject()
            window.is_dirty = False
            window.close()
            self.application.processEvents()

    def test_json_saves_keep_a_restorable_previous_version(self) -> None:
        """Conserva una versión comprimida anterior a cada guardado del JSON."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.budget_items = [
                    ProjectItem("P1", "01#", "ud", "Original", 1, 10)
                ]
                window.chapter_order = ["01#"]
                project = Path(directory) / "proyecto.json"
                self.assertTrue(window._write_project_file(project))
                backups = sorted(project_backup_directory(project).glob("backup_*.zip"))
                self.assertEqual(len(backups), 1)

                window.budget_items[0].summary = "Modificado"
                self.assertTrue(window._write_project_file(project))
                restored = restore_project_backup(backups[0])

                self.assertEqual(
                    read_project(restored, ReportSettings()).items[0].summary,
                    "Original",
                )
                self.assertEqual(
                    read_project(project, ReportSettings()).items[0].summary,
                    "Modificado",
                )
            finally:
                window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_main_qt_menus_move_exports_under_file_without_printing(self) -> None:
        """Conserva las acciones de exportación en Archivo y retira la impresión."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
            patch.object(BudgetMainWindow, "export_budget_bc3", autospec=True) as budget_bc3,
            patch.object(BudgetMainWindow, "export_economic_report_ods", autospec=True) as economic,
            patch.object(BudgetMainWindow, "export_economic_report_csv", autospec=True) as economic_csv,
            patch.object(BudgetMainWindow, "recover_project_backup", autospec=True) as recover,
        ):
            window = BudgetMainWindow()
            menus = {
                action.text(): action.menu()
                for action in window.menuBar().actions()
            }
            self.assertNotIn("Imprimir y exportar", menus)
            self.assertIn("Informes", menus)
            file_actions = {action.text(): action for action in menus["Archivo"].actions()}
            self.assertIn("Recuperar copia de seguridad…", file_actions)
            file_actions["Recuperar copia de seguridad…"].trigger()
            recover.assert_called_once_with(window)
            self.assertNotIn("Imprimir presupuesto", file_actions)
            self.assertNotIn("Vista previa del presupuesto…", file_actions)
            export_menu = file_actions["Exportar"].menu()
            self.assertIsNotNone(export_menu)
            actions = export_menu.actions()
            self.assertEqual([action.text() for action in actions], [
                "Exportar presupuesto a BC3…",
                "Exportar informe económico a ODS…",
                "Exportar informe económico a CSV…",
            ])
            for label in (action.text() for action in actions):
                self.assertNotIn(label, file_actions)
            for action in actions:
                action.trigger()
            budget_bc3.assert_called_once_with(window)
            economic.assert_called_once_with(window)
            economic_csv.assert_called_once_with(window)
            self.assertIn("Consultas", menus)
            self.assertIn("Información", menus)
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_export_menu_selects_economic_report_for_each_format(self) -> None:
        """Los dos formatos ofrecen todos los informes y conservan los recursos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            item = ProjectItem("P1", "01#", "ud", "Partida", 1, 10)
            item.decomposition = [("R1", 2)]
            item.component_concepts = {"R1": Concept("R1", "ud", "Recurso", 5, "3")}
            window.budget_items = [item]
            actions = {action.text(): action for action in window._export_menu.actions()}
            for file_format in ("ods", "csv"):
                target = Path(directory) / f"recursos.{file_format}"
                with (
                    self.subTest(format=file_format),
                    patch("budget_qt_window.QInputDialog.getItem", return_value=("Recursos", True)) as select,
                    patch.object(window, "_document_export_initial_path", return_value=target),
                    patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
                ):
                    actions[f"Exportar informe económico a {file_format.upper()}…"].trigger()
                    self.assertEqual(select.call_args.args[3], [*REPORT_NAMES, "Recursos"])
                    self.assertTrue(target.is_file())
                    if file_format == "csv":
                        with target.open(encoding="utf-8-sig", newline="") as stream:
                            self.assertTrue(any("R1" in row for row in csv.reader(stream, delimiter=";")))
                    else:
                        from odf.opendocument import load
                        from odf.table import Table
                        self.assertEqual(load(str(target)).spreadsheet.getElementsByType(Table)[0].getAttribute("name"), "Recursos")
                target = Path(directory) / f"presupuesto.{file_format}"
                with (
                    patch("budget_qt_window.QInputDialog.getItem", return_value=("Presupuesto mediciones", True)),
                    patch.object(window, "_document_export_initial_path", return_value=target),
                    patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
                ):
                    actions[f"Exportar informe económico a {file_format.upper()}…"].trigger()
                    self.assertTrue(target.is_file())
                with (
                    patch("budget_qt_window.QInputDialog.getItem", return_value=("", False)),
                    patch("budget_qt_window.QFileDialog.getSaveFileName") as save,
                ):
                    actions[f"Exportar informe económico a {file_format.upper()}…"].trigger()
                    save.assert_not_called()

    def test_csv_exports_preserve_report_rows_and_multiple_sheets(self) -> None:
        """Exporta presupuesto, recursos e informes completos como CSV."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            item = ProjectItem("P1", "01#", "m", "Partida", 6, 10)
            item.measurement_lines = [MeasurementLine(comment="Tramo; A", units=2, length=3)]
            item.decomposition = [("R1", 2)]
            item.component_concepts = {"R1": Concept("R1", "ud", "Recurso", 5, "3")}
            window.budget_items = [item]
            window.chapter_order = ["01#"]
            target = Path(directory) / "informe.csv"
            with (
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
            ):
                window.export_budget_csv()
                with target.open(encoding="utf-8-sig", newline="") as stream:
                    rows = list(csv.reader(stream, delimiter=";"))
                self.assertEqual(rows[0][:3], ["Hoja", "Capítulo", "Código"])
                self.assertTrue(any(row[0] == "Presupuesto" and row[2] == "P1" for row in rows))
                self.assertTrue(any(row[0] == "Mediciones" and "Tramo; A" in row for row in rows))
                for report in ("Recursos", "Descompuestos"):
                    window.export_resource_report(report, "csv")
                    with target.open(encoding="utf-8-sig", newline="") as stream:
                        rows = list(csv.reader(stream, delimiter=";"))
                    self.assertTrue(any("R1" in row for row in rows[1:]))
                for report in REPORT_NAMES:
                    with self.subTest(report=report):
                        window.export_economic_report_ods(report, "csv")
                        with target.open(encoding="utf-8-sig", newline="") as stream:
                            self.assertGreaterEqual(len(list(csv.reader(stream, delimiter=";"))), 1)

    def test_bc3_export_roundtrips_budget_and_edited_resources(self) -> None:
        """Conserva capítulos, mediciones, precios y recursos al reimportar BC3."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            first = ProjectItem("P1", "01#", "m", "Partida", 6.25, 10, text="Descripción")
            first.subchapter = "01.1#"
            first.measurement_lines = [MeasurementLine(comment="Tramo", units=1, length=3.123456789, k=2)]
            first.decomposition = [("R1", 2)]
            first.component_concepts = {"R1": Concept("R1", "ud", "Material", 4, "3")}
            first.component_prices = {"R1": 5}
            second = ProjectItem("P2", "01#", "ud", "Otra", 3, 7)
            second.decomposition = [("R1", 1)]
            second.component_concepts = {"R1": Concept("R1", "ud", "Material", 7, "3")}
            window.budget_items = [first, second]
            window.chapter_order = ["01#"]
            window.chapter_titles = {"01#": "Capítulo", "01.1#": "Subcapítulo"}
            target = Path(directory) / "presupuesto.bc3"
            with (
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
            ):
                window.export_budget_bc3()
            dataset = Bc3Dataset(target)
            items = {item.code: item for item in dataset.to_project_items()}
            self.assertEqual(set(items), {"P1", "P2"})
            self.assertEqual(items["P1"].subchapter, "01.1#")
            self.assertEqual((items["P1"].measurement, items["P1"].unit_price), (6.25, 10))
            self.assertEqual(items["P1"].measurement_lines[0].partial, 6.25)
            self.assertEqual(items["P1"].measurement_lines[0].length, 3.123456789)
            self.assertEqual(items["P1"].text, "DESCRIPCIÓN")
            first_resource = items["P1"].decomposition[0][0]
            second_resource = items["P2"].decomposition[0][0]
            self.assertNotEqual(first_resource, second_resource)
            self.assertEqual(dataset.concepts[first_resource].price, 5)
            self.assertEqual(dataset.concepts[second_resource].price, 7)

    def test_bc3_export_reports_missing_resources_without_overwriting(self) -> None:
        """Informa de recursos sin precio antes de sobrescribir el destino."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            item = ProjectItem("P1", "01#", "ud", "Partida", 1, 10)
            item.decomposition = [("FALTA", 1)]
            window.budget_items = [item]
            target = Path(directory) / "presupuesto.bc3"
            target.write_bytes(b"original")
            with (
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
                patch("budget_qt_window.QMessageBox.critical") as error,
            ):
                window.export_budget_bc3()
            self.assertIn("FALTA", error.call_args.args[2])
            self.assertEqual(target.read_bytes(), b"original")

    def test_economic_reports_export_as_editable_ods(self) -> None:
        """Genera en ODS todos los informes económicos disponibles."""
        from odf.opendocument import load
        from odf.table import Table, TableCell, TableRow

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem("P1", "01#", "m", "Partida", 6, 10)
                item.measurement_lines = [
                    MeasurementLine(comment="Tramo", units=2, length=3)
                ]
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                for report in (
                    "Mediciones",
                    "Cuadro de precios 1 y 2 por capítulos",
                    "Descompuestos",
                    "Materiales",
                    "Precios Auxiliares",
                    "Presupuesto mediciones",
                    "Presupuesto resumen",
                ):
                    target = Path(directory) / f"{report}.ods"
                    with (
                        self.subTest(report=report),
                        patch.object(window, "_document_export_initial_path", return_value=target),
                        patch(
                            "budget_qt_window.QFileDialog.getSaveFileName",
                            return_value=(str(target), ""),
                        ),
                    ):
                        window.export_economic_report_ods(report)
                        workbook = load(str(target))
                        tables = workbook.spreadsheet.getElementsByType(Table)
                        self.assertTrue(tables)
                        if report == "Mediciones":
                            rows = tables[0].getElementsByType(TableRow)
                            values = [
                                cell.getAttribute("value")
                                for cell in rows[4].getElementsByType(TableCell)
                            ]
                            self.assertEqual(values[10], "6.0")
                item.decomposition = [("R1", 1)]
                item.component_concepts = {"R1": Concept("R1", "ud", "Recurso", 10, "3")}
                target = Path(directory) / "descompuestos.ods"
                with (
                    patch.object(window, "_document_export_initial_path", return_value=target),
                    patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
                ):
                    window.export_resource_report("Descompuestos")
                    resource_table = load(str(target)).spreadsheet.getElementsByType(Table)[0]
                    from odf.teletype import extractText
                    self.assertTrue(any(
                        extractText(cell) == "R1"
                        for cell in resource_table.getElementsByType(TableCell)
                    ))
                    window.export_budget_ods()
                    budget_tables = load(str(target)).spreadsheet.getElementsByType(Table)
                    self.assertEqual([table.getAttribute("name") for table in budget_tables],
                                     ["Presupuesto", "Mediciones"])
                    self.assertEqual(
                        extractText(budget_tables[1].getElementsByType(TableCell)[0]), "Mediciones",
                    )
            finally:
                window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_ods_groups_chapters_and_bands_measurements_by_item(self) -> None:
        """Agrupa capítulos sin repetirlos y conserva valores y bandas por partida."""
        from odf.opendocument import load
        from odf.table import Table, TableCell, TableRow
        from odf.teletype import extractText

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            first = ProjectItem("P1", "01#", "m", "Primera", 6, 10)
            first.measurement_lines = [
                MeasurementLine(comment="A", units=1, length=2),
                MeasurementLine(comment="B", units=1, length=4),
            ]
            first.decomposition = [("R1", 1), ("R2", 2)]
            first.component_concepts = {
                "R1": Concept("R1", "ud", "Recurso 1", 2, "3"),
                "R2": Concept("R2", "ud", "Recurso 2", 4, "3"),
            }
            second = ProjectItem("P2", "01#", "ud", "Segunda", 1, 5)
            third = ProjectItem("P1", "02#", "ud", "Tercera", 1, 7)
            third.measurement_lines = [MeasurementLine(comment="C", units=1)]
            fourth = ProjectItem("P1", "02#", "ud", "Tercera", 1, 7)
            fourth.measurement_lines = [MeasurementLine(comment="D", units=1)]
            window.budget_items = [first, second, third, fourth]
            window.chapter_titles = {"01#": "Movimiento", "02#": "Acabados"}
            target = Path(directory) / "mediciones.ods"
            with (
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
            ):
                window.export_economic_report_ods("Mediciones")
            table = load(str(target)).spreadsheet.getElementsByType(Table)[0]
            rows = [row.getElementsByType(TableCell) for row in table.getElementsByType(TableRow)]
            text = [[extractText(cell) for cell in row] for row in rows]
            self.assertEqual(text[1][:4], ["Código", "Naturaleza", "Ud", "Resumen"])
            chapters = [row for row in text if row[1] == "Capítulo"]
            self.assertEqual([(row[0], row[3]) for row in chapters], [
                ("CAP. 01", "Movimiento"), ("CAP. 02", "Acabados"),
            ])
            items = [row for row in text if row[1] == "Partida"]
            self.assertEqual([row[0] for row in items], ["P1", "P2", "P1", "P1"])
            self.assertEqual([row[4] for row in text if row[4] in ("A", "B", "C", "D")],
                             ["A", "B", "C", "D"])
            partial = next(row[10] for row in rows if extractText(row[4]) == "A")
            self.assertEqual(partial.getAttribute("valuetype"), "float")
            self.assertEqual(partial.getAttribute("value"), "2.0")
            self.assertIn("ROUND", partial.getAttribute("formula"))
            with (
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
            ):
                window.export_economic_report_ods("Cuadro de precios 1 y 2 por capítulos")
            price_table = load(str(target)).spreadsheet.getElementsByType(Table)[1]
            price_rows = [row.getElementsByType(TableCell) for row in price_table.getElementsByType(TableRow)]
            self.assertEqual([extractText(cell) for cell in price_rows[0]][:2], ["Partida", "Código recurso"])
            self.assertEqual([extractText(price_rows[index][0]) for index in (2, 3, 4)], ["P1", "", "P2"])
            self.assertEqual(price_rows[2][0].getAttribute("stylename"), price_rows[3][0].getAttribute("stylename"))
            self.assertNotEqual(price_rows[3][0].getAttribute("stylename"), price_rows[4][0].getAttribute("stylename"))
            for report in ("Descompuestos", "Presupuesto mediciones"):
                with (
                    self.subTest(report=report),
                    patch.object(window, "_document_export_initial_path", return_value=target),
                    patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
                ):
                    window.export_economic_report_ods(report)
                    tables = load(str(target)).spreadsheet.getElementsByType(Table)
                    index = 1 if report == "Presupuesto mediciones" else 0
                    report_rows = [row.getElementsByType(TableCell) for row in tables[index].getElementsByType(TableRow)]
                    self.assertEqual(extractText(report_rows[1][0]), "Código")
                    self.assertEqual(extractText(report_rows[2][1]), "Capítulo")
                    self.assertEqual(extractText(report_rows[3][0]), "P1")
                    if report == "Presupuesto mediciones":
                        self.assertEqual(
                            [extractText(row[0]) for row in report_rows if extractText(row[1]) == "Partida"],
                            ["P1", "P2", "P1", "P1"],
                        )
            with (
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
            ):
                window.export_economic_report_ods("Mediciones", "csv")
            with target.open(encoding="utf-8-sig", newline="") as stream:
                csv_rows = list(csv.reader(stream, delimiter=";"))
            self.assertEqual([row[2] for row in csv_rows[1:4]], ["P1", "P1", "P1"])
            auxiliary = Concept("A1", "ud", "Auxiliar", 10, "0")
            child = Concept("R1", "ud", "Recurso", 2, "3")
            auxiliaries = {
                ("A1", 10): (auxiliary, 10, [(child, 1, 2), (child, 2, 2)]),
                ("A1", 12): (auxiliary, 12, [(child, 1, 2)]),
            }
            with (
                patch("budget_qt_window._collect_report_resources", return_value=(auxiliaries, {})),
                patch.object(window, "_document_export_initial_path", return_value=target),
                patch("budget_qt_window.QFileDialog.getSaveFileName", return_value=(str(target), "")),
            ):
                window.export_economic_report_ods("Precios Auxiliares")
            table = load(str(target)).spreadsheet.getElementsByType(Table)[0]
            rows = [row.getElementsByType(TableCell) for row in table.getElementsByType(TableRow)]
            self.assertEqual([extractText(row[0]) for row in rows[1:]], ["A1", "", "", "A1", ""])
            self.assertEqual(extractText(rows[2][1]), "R1")

    def test_query_menu_entries_have_visible_search_icons_and_open_their_catalogues(self) -> None:
        """Conserva los buscadores locales y abre las consultas web."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
        ):
            window = BudgetMainWindow()
            try:
                menu = next(action.menu() for action in window.menuBar().actions()
                            if action.text() == "Consultas")
                entries = menu.actions()
                self.assertEqual([entry.text() for entry in entries], [
                    "NTP", "UNE", "LER", "Instalaciones gestoras/productoras de residuos",
                    "Bloques CAD",
                ])
                with patch.object(window, "open_reference_search") as open_catalogue:
                    for entry in entries[:3]:
                        self.assertTrue(entry.isIconVisibleInMenu())
                        self.assertFalse(entry.icon().isNull())
                        entry.trigger()
                        open_catalogue.assert_called_with(entry.text())
                with patch("budget_qt_window.webbrowser.open", return_value=True) as browser:
                    entries[3].trigger()
                    browser.assert_called_once_with(
                        "https://www.juntadeandalucia.es/medioambiente/sira-buscador-publico/",
                    )
                with (
                    patch("budget_qt_window.webbrowser.open", return_value=False),
                    patch.object(QMessageBox, "critical") as error,
                ):
                    entries[3].trigger()
                    error.assert_called_once()
                    self.assertEqual(error.call_args.args[1], "SIRA")
                cad = entries[4]
                self.assertTrue(cad.isIconVisibleInMenu())
                self.assertFalse(cad.icon().isNull())
                with patch("budget_qt_window.webbrowser.open", return_value=True) as browser:
                    cad.trigger()
                    browser.assert_called_once_with("https://www.bloquesautocad.com/")
                with (
                    patch("budget_qt_window.webbrowser.open", return_value=False),
                    patch.object(QMessageBox, "critical") as error,
                ):
                    cad.trigger()
                    error.assert_called_once()
                    self.assertEqual(error.call_args.args[1], "Bloques CAD")
            finally:
                window.close()
                self.application.processEvents()

    def test_tool_menu_entries_keep_related_visible_icons(self) -> None:
        """Muestra un icono temático junto a cada herramienta del desplegable."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
        ):
            window = BudgetMainWindow()
            try:
                window.show()
                self.application.processEvents()
                menus = {action.text(): action.menu() for action in window.menuBar().actions()}
                entries = menus["Redacción"].actions() + menus["Seguimiento"].actions()
                self.assertTrue(entries)
                icons = {}
                for entry in entries:
                    with self.subTest(tool=entry.text()):
                        self.assertTrue(entry.property("toolIcon"))
                        self.assertTrue(entry.isIconVisibleInMenu())
                        self.assertFalse(entry.icon().isNull())
                        icons[entry.text()] = entry.icon().pixmap(32, 32).toImage()
                self.assertNotEqual(
                    icons["Certificaciones"],
                    icons["PPTP (BCCA · Junta de Andalucía)"],
                )
            finally:
                window.close()
                self.application.processEvents()

    def test_tool_menus_group_and_open_tracking_tools(self) -> None:
        """Agrupa las herramientas de seguimiento y conserva sus acciones."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
        ):
            window = BudgetMainWindow()
            try:
                actions = window.menuBar().actions()
                labels = [action.text() for action in actions]
                index = labels.index("Redacción")
                self.assertEqual(
                    labels[index:index + 4],
                    ["Redacción", "Seguimiento", "Utilidades", "Consultas"],
                )
                drafting = actions[index].menu().actions()
                tracking = actions[index + 1].menu().actions()
                self.assertEqual(
                    {action.text() for action in tracking},
                    {"Certificaciones", "Facturación"},
                )
                self.assertTrue(drafting)
                self.assertFalse({"Certificaciones", "Facturación"} & {action.text() for action in drafting})
                self.assertEqual(
                    [action.text() for action in actions[index + 2].menu().actions()],
                    ["Documentación SDA"],
                )
                with patch.object(window, "_open_tool") as open_tool:
                    for action in tracking:
                        action.trigger()
                    self.assertEqual(
                        {call.args[0] for call in open_tool.call_args_list},
                        {"certifications", "invoicing"},
                    )
            finally:
                window.close()
                self.application.processEvents()

    def test_information_menu_entries_keep_related_visible_icons(self) -> None:
        """Muestra iconos en todas las opciones del menú de información."""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("budget_qt_window.user_data_directory", return_value=Path(directory)),
        ):
            window = BudgetMainWindow()
            try:
                window.show()
                self.application.processEvents()
                menu = next(
                    action.menu()
                    for action in window.menuBar().actions()
                    if action.text() == "Información"
                )
                entries = menu.actions()
                self.assertTrue(entries)
                for entry in entries:
                    with self.subTest(action=entry.text()):
                        self.assertTrue(entry.property("informationIcon"))
                        self.assertTrue(entry.isIconVisibleInMenu())
                        self.assertFalse(entry.icon().isNull())
                price_entries = entries[2].menu().actions()
                self.assertTrue(price_entries)
                self.assertTrue(all(
                    entry.property("informationIcon")
                    and entry.isIconVisibleInMenu()
                    and not entry.icon().isNull()
                    for entry in price_entries
                ))
            finally:
                window.close()
                self.application.processEvents()

    def test_reference_search_qt_filters_and_exposes_only_visible_entry(self) -> None:
        """Consulta NTP/UNE sin conservar ventanas o datos heredados Tk."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            entries = (
                ReferenceEntry(
                    "NTP 1", "Seguridad", "1990", "", "",
                    "https://www.insst.es/example",
                ),
                ReferenceEntry(
                    "NTP 20", "Ruido", "1995", "", "",
                    "https://www.insst.es/example-two",
                ),
            )
            search = ReferenceSearchWindowQt(window, "NTP", entries)
            search.query.setText("ruido")
            self.assertEqual(search.table.rowCount(), 1)
            search.table.selectRow(0)
            self.assertEqual(search.selected_entry().code, "NTP 20")
            self.assertIn("NTP 20", search.detail.toPlainText())
            search.reject()
            window.close()
            self.application.processEvents()

    def test_ler_reference_catalog_is_loaded_and_has_no_external_link(self) -> None:
        """Consulta todos los niveles LER desde el CSV local."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            entries = load_reference_entries("LER")
            self.assertGreater(len(entries), 100)
            search = ReferenceSearchWindowQt(window, "LER", entries)
            search.query.setText("hormigon")
            self.assertGreater(search.table.rowCount(), 0)
            search.table.selectRow(0)
            self.assertTrue(search.selected_entry().code)
            self.assertFalse(search.open_button.isEnabled())
            search.reject()
            window.close()
            self.application.processEvents()

    def test_collaboration_menu_exposes_shared_project_and_libraries(self) -> None:
        """La barra principal concentra apertura, cifrado y bibliotecas."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            menus = {
                action.text(): action.menu()
                for action in window.menuBar().actions()
            }
            labels = [
                action.text() for action in menus["Colaboración"].actions()
            ]
            self.assertIn("Abrir proyecto compartido…", labels)
            self.assertIn(
                "Crear o migrar proyecto compartido…", labels
            )
            self.assertIn("Cambiar protección…", labels)
            self.assertNotIn("Fuentes de bibliotecas…", labels)
            self.assertIn("Estado de colaboración…", labels)
            window.close()
            self.application.processEvents()

    def test_library_preferences_survive_uninstalled_quality_tool(self) -> None:
        """No importa el módulo ausente ni borra su ruta externa al guardar."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                window.tools_by_name.pop("quality_assurance", None)
                window.library_sources["quality_assurance"] = "biblioteca-calidad.zip"
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                self.assertNotIn("quality_assurance", dialog.source_fields)
                self.assertEqual(dialog.library_values()["quality_assurance"], "biblioteca-calidad.zip")
                dialog.close()
            finally:
                window.close()
                self.application.processEvents()

    def test_settings_displays_project_backup_directory(self) -> None:
        """Muestra la ruta real de copias sin crearla ni permitir su edición."""
        from project_backups import project_backup_directory

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                self.assertEqual(dialog.backup_directory_field.text(), "")
                self.assertTrue(dialog.backup_directory_field.isReadOnly())
                dialog.close()
                for source in (Path(directory) / "proyecto.json", Path(directory) / "compartido"):
                    window.project_path = source
                    dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                    self.assertEqual(dialog.backup_directory_field.text(), str(project_backup_directory(source)))
                    self.assertFalse(project_backup_directory(source).exists())
                    dialog.close()
            finally:
                window.project_path = None
                window.close()
                self.application.processEvents()

    def test_quality_library_is_selectable_when_installed(self) -> None:
        """Permite guardar una biblioteca externa cuando el módulo está disponible."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                from tools.redaccion.quality_assurance.document import LIBRARY_PATH
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                selector, field = dialog.source_fields["quality_assurance"]
                selector.setCurrentIndex(1)
                field.setText(str(LIBRARY_PATH))
                with patch("budget_qt_window.SettingsDialog", return_value=dialog), patch.object(
                    dialog, "exec", return_value=QDialog.DialogCode.Accepted
                ):
                    window.open_report_settings()
                saved = json.loads(window.library_preferences_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["quality_assurance"], str(LIBRARY_PATH))
                dialog.close()
            finally:
                window.is_dirty = False
                window.close()
                self.application.processEvents()

    def test_library_selection_cancel_and_invalid_zip(self) -> None:
        """Cancelar no guarda cambios y un ZIP incompleto impide confirmar."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                selector, field = dialog.source_fields["quality_assurance"]
                selector.setCurrentIndex(1)
                field.setText(str(Path(directory) / "inexistente.zip"))
                with patch("budget_qt_settings.QMessageBox.critical") as error:
                    dialog._accept_reports()
                error.assert_called_once()
                self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
                with patch("budget_qt_window.SettingsDialog", return_value=dialog), patch.object(
                    dialog, "exec", return_value=QDialog.DialogCode.Rejected,
                ):
                    window.open_report_settings()
                self.assertFalse(window.library_preferences_path.exists())
                self.assertEqual(window.library_sources, {})
                dialog.close()
            finally:
                window.close()
                self.application.processEvents()

    def test_detect_libraries_from_folder_confirms_and_preserves_other_sources(self) -> None:
        """Reconoce los nombres conocidos sin cambiar nada hasta la confirmación."""
        from library_sources import SOURCE_FILENAMES
        from tools.redaccion.quality_assurance.document import LIBRARY_PATH

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                root = Path(directory)
                archive = root / SOURCE_FILENAMES["quality_assurance"].upper()
                shutil.copyfile(LIBRARY_PATH, archive)
                dialog = SettingsDialog(window, ReportSettings(), "Proyecto", "es", lambda _: True)
                quality, field = dialog.source_fields["quality_assurance"]
                rcd, other = dialog.source_fields["rcd"]
                rcd.setCurrentIndex(1)
                other.setText("fuente-anterior.zip")
                dialog.sda_field.setText("carpeta-sda")
                with patch("budget_qt_settings.QFileDialog.getExistingDirectory", return_value=directory), patch(
                    "budget_qt_settings.QMessageBox.question",
                    side_effect=[QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes],
                ):
                    dialog._detect_library_sources()
                    self.assertEqual(quality.currentIndex(), 0)
                    dialog._detect_library_sources()
                self.assertEqual(quality.currentIndex(), 1)
                self.assertEqual(field.text(), str(archive))
                self.assertEqual(other.text(), "fuente-anterior.zip")
                self.assertEqual(dialog.sda_field.text(), "carpeta-sda")
                self.assertFalse(window.library_preferences_path.exists())

                (root / SOURCE_FILENAMES["pptp_docs"]).write_text("no es un ZIP", encoding="utf-8")
                field.setText("selección anterior")
                with patch("budget_qt_settings.QFileDialog.getExistingDirectory", return_value=directory), patch(
                    "budget_qt_settings.QMessageBox.critical"
                ) as error:
                    dialog._detect_library_sources()
                error.assert_called_once()
                self.assertEqual(field.text(), "selección anterior")
                dialog.close()
            finally:
                window.close()
                self.application.processEvents()

    def test_missing_cpv_source_can_be_corrected_in_settings(self) -> None:
        """Abre la pestaña para corregir un ZIP CPV que ya no existe."""
        from library_sources import configure_sources

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                window.library_sources = {"cpv": str(Path(directory) / "ausente.zip")}
                configure_sources(window.library_sources)

                def create_dialog(*args):
                    """Rechaza el diálogo recuperado sin alterar la clase Qt."""
                    dialog = SettingsDialog(*args)
                    dialog.exec = lambda: QDialog.DialogCode.Rejected
                    return dialog

                with patch("budget_qt_window.SettingsDialog", side_effect=create_dialog), patch(
                    "budget_qt_window.QMessageBox.warning"
                ) as warning:
                    window.open_report_settings()
                warning.assert_called_once()
                self.assertIn("cpv", window.library_sources)
            finally:
                configure_sources({})
                window.close()
                self.application.processEvents()

    def test_collaborator_nickname_preference_is_saved_globally(self) -> None:
        """El apodo se conserva aparte del documento colaborativo."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.assertTrue(window._save_global_preferences(
                collaboration_nickname="Manuel"
            ))
            preferences = json.loads(
                (Path(directory) / "preferencias.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(preferences["collaboration_nickname"], "Manuel")
            window.close()
            self.application.processEvents()

    def test_presence_indicator_only_appears_for_multiple_users(self) -> None:
        """El icono se muestra cuando hay colaboración real de dos o más personas."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            window._collaborators_changed([
                {
                    "id": "a", "nickname": "Alicia", "host": "PC",
                    "timestamp": "2026-11-19T00:00:00+00:00",
                }
            ])
            self.assertTrue(window._collaboration_presence.isHidden())
            window._collaborators_changed([
                {
                    "id": "a", "nickname": "Alicia", "host": "PC",
                    "timestamp": "2026-11-19T00:00:00+00:00",
                },
                {
                    "id": "b", "nickname": "Berto", "host": "LAPTOP",
                    "timestamp": "2026-11-19T00:00:00+00:00",
                },
            ])
            self.assertFalse(window._collaboration_presence.isHidden())
            self.assertIn("2 colaboradores", window._collaboration_presence_text.text())
            self.assertFalse(window._collaboration_presence_icon.pixmap().isNull())
            window.close()
            self.application.processEvents()

    def test_budget_tool_buttons_do_not_use_the_save_icon(self) -> None:
        """Distingue la incorporación y la aplicación de K del guardado en cada idioma."""
        from budget_qt_theme import decorate_widget, icon_for_text
        from localization import translate

        labels = (
            "Guardar RCDs en el proyecto", "Aceptar y crear capítulo",
            "Incorporar mediciones al presupuesto", "Aplicar K al presupuesto",
            "Llevar mediciones de demolición a transporte a vertedero",
            "Copiar mediciones y usar volúmenes en RCDs",
        )
        save = icon_for_text(self.application, "Guardar anejo…").pixmap(24, 24).toImage()
        self.assertFalse(save.isNull())
        for language in ("es", "en", "fr"):
            dialog = QDialog()
            buttons = []
            for label in labels:
                button = QPushButton(translate(label, language), dialog)
                button.setProperty("sourceButtonText", label)
                buttons.append(button)
            decorate_widget(dialog)
            for label, button in zip(labels, buttons, strict=True):
                with self.subTest(language=language, label=label):
                    image = button.icon().pixmap(24, 24).toImage()
                    self.assertFalse(image.isNull())
                    self.assertNotEqual(image, save)

    def test_budget_toolbar_separates_creation_from_reference_copy(self) -> None:
        """Cada tipo tiene un botón propio y la referencia conserva su flecha."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                buttons = [
                    window.findChild(QToolButton, f"addBudget_{kind}")
                    for kind in ("chapter", "0", "1", "2", "3", "other")
                ]
                self.assertTrue(all(button is not None and not button.icon().isNull() for button in buttons))
                apply_theme(self.application, "light")
                light = [button.icon().pixmap(24, 24).toImage() for button in buttons]
                for index, image in enumerate(light):
                    self.assertTrue(all(image != other for other in light[index + 1:]))
                apply_theme(self.application, "dark")
                for button, light_icon in zip(buttons, light, strict=True):
                    self.assertNotEqual(button.icon().pixmap(24, 24).toImage(), light_icon)
                with patch.object(window, "_add_chapter_after") as chapter, patch.object(
                    window, "_add_manual_item_at"
                ) as item, patch.object(window, "add_resource") as resource:
                    for button in buttons:
                        button.click()
                    chapter.assert_called_once_with(None)
                    item.assert_called_once_with(None, None, None)
                    self.assertEqual([call.args[0] for call in resource.call_args_list], ["1", "2", "3", "other"])
                copy_action = next(
                    action for action in window._budget_toolbar.actions()
                    if action.text() == "Añadir referencia"
                )
                actions = window._budget_toolbar.actions()
                last_creation = actions.index(buttons[-1].defaultAction())
                self.assertEqual(
                    [action.text() for action in actions[last_creation + 1:last_creation + 5]],
                    ["Editar", "Duplicar", "Eliminar", "Añadir referencia"],
                )
                self.assertEqual(window._budget_toolbar.widgetForAction(copy_action).toolTip(), "Añadir referencia")
                self.assertFalse(copy_action.icon().isNull())
                arrow = QIcon.fromTheme(
                    "go-previous",
                    window.style().standardIcon(QStyle.StandardPixmap.SP_ArrowLeft),
                )
                self.assertEqual(
                    copy_action.icon().pixmap(24, 24).toImage(),
                    arrow.pixmap(24, 24).toImage(),
                )
                self.assertNotEqual(
                    buttons[0].icon().pixmap(24, 24).toImage(),
                    copy_action.icon().pixmap(24, 24).toImage(),
                )
                with patch.object(QMessageBox, "information") as information:
                    copy_action.trigger()
                    self.assertIn("Sin selección", information.call_args.args)
                window._set_certification_read_only(True)
                self.assertTrue(all(not button.isEnabled() for button in buttons))
            finally:
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()
                apply_theme(self.application, "system")

    def test_create_empty_subchapter_and_undo(self) -> None:
        """Un subcapítulo vacío aparece, se serializa y se puede deshacer."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#"]
                window._reset_history()
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
                with patch("budget_qt_window.QInputDialog.getText", side_effect=[
                    ("01.1", True), ("Tierras", True),
                ]):
                    window.add_chapter()
                self.assertEqual(window.subchapters, {"01#": ["01.1#"]})
                self.assertEqual(window.budget_tree.topLevelItem(0).child(0).text(2), "Tierras")
                self.assertEqual(window._project_payload()["chapters"]["subchapters"], window.subchapters)
                path = Path(directory) / "proyecto.json"
                write_project(path, window._project_payload())
                loaded = read_project(path, ReportSettings())
                self.assertEqual(loaded.subchapters, window.subchapters)
                self.assertEqual(loaded.chapter_titles["01.1#"], "Tierras")
                window.undo_last_action()
                self.assertEqual(window.subchapters, {})
                self.assertEqual(window.budget_tree.topLevelItem(0).childCount(), 0)
            finally:
                window.is_dirty = False
                window.close()

    def test_create_chapter_uses_visible_level_context(self) -> None:
        """Crea en el capítulo abierto y solo usa la raíz fuera de él."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#"]
                window.budget_items = [
                    ProjectItem("P1", "01#", "ud", "Partida", 1, 10),
                ]
                window.refresh_budget_tree()
                window.budget_level_button.click()
                window._budget_item_double_clicked(window.budget_tree.topLevelItem(0), 0)
                self.assertEqual(window.budget_tree.selectedItems(), [])
                with patch("budget_qt_window.QInputDialog.getText", side_effect=[
                    ("S1", True), ("Subcapítulo", True),
                ]):
                    window.add_chapter()
                self.assertEqual(window.chapter_order, ["01#"])
                self.assertEqual(window.subchapters, {"01#": ["S1#"]})

                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(1))
                with patch("budget_qt_window.QInputDialog.getText", side_effect=[
                    ("S2", True), ("Otro subcapítulo", True),
                ]):
                    window._context_add_chapter()
                self.assertEqual(window.subchapters["01#"], ["S1#", "S2#"])

                window.budget_level_back.click()
                with patch("budget_qt_window.QInputDialog.getText", side_effect=[
                    ("02", True), ("Capítulo exterior", True),
                ]):
                    window.add_chapter()
                self.assertEqual(window.chapter_order, ["01#", "02#"])

                window._budget_item_double_clicked(window.budget_tree.topLevelItem(0), 0)
                window.toggle_budget_resource_filter("3")
                with patch.object(window, "_add_chapter_after") as add_root:
                    window.add_chapter()
                    add_root.assert_called_once_with(None)
            finally:
                window.is_dirty = False
                window.close()

    def test_empty_subchapter_follows_chapter_rename_and_deletion(self) -> None:
        """Mantiene la estructura al renombrar y la elimina con su capítulo."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                window.chapter_order = ["01#"]
                window.chapter_titles = {"01#": "Capítulo", "SUB#": "Subcapítulo"}
                window.subchapters = {"01#": ["SUB#"]}
                window.chapter_ids = {"01#": "a" * 32}
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
                with patch("PySide6.QtWidgets.QInputDialog.getText", side_effect=[
                    ("02#", True), ("Renombrado", True),
                ]):
                    window.rename_chapter()
                self.assertEqual(window.subchapters, {"02#": ["SUB#"]})
                self.assertEqual(window.chapter_ids, {"02#": "a" * 32})
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window.delete_selection()
                self.assertEqual(window.subchapters, {})
                self.assertNotIn("SUB#", window.chapter_titles)
            finally:
                window.is_dirty = False
                window.close()

    def test_resource_creation_rejects_missing_base_and_preserves_price_on_cancel(self) -> None:
        """Cancelar o pedir un porcentaje sin base no cambia datos y libera el bloqueo."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem("P", "01#", "ud", "Partida", unit_price=50)
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                with patch.object(window, "_release_item_lock") as release, patch.object(
                    QMessageBox, "warning"
                ) as warning, patch("budget_qt_window.QInputDialog.getItem", return_value=("Porcentual", True)):
                    window.add_resource("other")
                    warning.assert_called_once()
                    release.assert_called_once_with(item.storage_id)
                with patch("budget_qt_window.ResourceEditor") as editor, patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.No
                ), patch.object(window, "_release_item_lock") as release:
                    form = editor.return_value
                    form.exec.return_value = QDialog.DialogCode.Accepted
                    form.code.text.return_value = "M1"
                    form.unit.text.return_value = "ud"
                    form.summary.text.return_value = "Material"
                    window.add_resource("3")
                    release.assert_called_once_with(item.storage_id)
                self.assertEqual(item.unit_price, 50)
                self.assertEqual(item.decomposition, [])
            finally:
                window.is_dirty = False
                window.close()

    def test_resource_types_are_saved_in_decomposition(self) -> None:
        """Los cuatro tipos directos conservan su clasificación y sus importes."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem("P", "01#", "ud", "Partida")
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                with patch("budget_qt_window.ResourceEditor") as editor, patch(
                    "budget_qt_window.QInputDialog.getItem", return_value=("Auxiliar", True)
                ):
                    form = editor.return_value
                    form.exec.return_value = QDialog.DialogCode.Accepted
                    form.unit.text.return_value = "ud"
                    form.summary.text.return_value = "Recurso"
                    form.quantity.value.return_value = 2
                    form.price.value.return_value = 3
                    for kind in ("1", "2", "3", "other"):
                        form.code.text.return_value = f"R{kind}"
                        window.add_resource(kind)
                self.assertEqual(list(item.component_types.values()), ["1", "2", "3", "aux"])
                self.assertEqual(item.unit_price, 24)
                path = Path(directory) / "recursos.json"
                write_project(path, window._project_payload())
                loaded = read_project(path, ReportSettings()).items[0]
                self.assertEqual(loaded.decomposition, item.decomposition)
                self.assertEqual(loaded.component_types, item.component_types)
                self.assertEqual(loaded.component_concepts, item.component_concepts)
            finally:
                window.is_dirty = False
                window.close()

    def test_resource_creation_does_not_replace_unresolved_decomposition(self) -> None:
        """No modifica el precio cuando faltan precios de recursos existentes."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem("P", "01#", "ud", "Partida", unit_price=50,
                                   decomposition=[("DESCONOCIDO", 1)])
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                with patch("budget_qt_window.ResourceEditor") as editor, patch.object(
                    QMessageBox, "warning"
                ) as warning:
                    form = editor.return_value
                    form.exec.return_value = QDialog.DialogCode.Accepted
                    form.code.text.return_value = "M1"
                    form.unit.text.return_value = "ud"
                    form.summary.text.return_value = "Material"
                    form.quantity.value.return_value = 1
                    form.price.value.return_value = 10
                    window.add_resource("3")
                    self.assertIn("DESCONOCIDO", warning.call_args.args[2])
                self.assertEqual(item.unit_price, 50)
                self.assertEqual(item.decomposition, [("DESCONOCIDO", 1)])
            finally:
                window.is_dirty = False
                window.close()

    def test_add_resources_recalculates_percentages_and_undo(self) -> None:
        """Recalcula por línea, aplica indirectos y conserva el historial."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem("P", "01#", "ud", "Partida", unit_price=50)
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.report_settings.indirect_costs = 10
                item.set_indirect_costs(10)
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                window._reset_history()
                with patch("budget_qt_window.ResourceEditor") as editor, patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
                ) as confirmation:
                    form = editor.return_value
                    form.exec.return_value = QDialog.DialogCode.Accepted
                    form.code.text.return_value = "MO1"
                    form.unit.text.return_value = "h"
                    form.summary.text.return_value = "Operario"
                    form.quantity.value.return_value = 2
                    form.price.value.return_value = 10
                    window.add_resource("1")
                    confirmation.assert_called_once()
                    self.assertEqual(item.unit_price, 22)
                    form.code.text.return_value = "%AUX"
                    form.summary.text.return_value = "Medios auxiliares"
                    form.quantity.value.return_value = 5
                    with patch("budget_qt_window.QInputDialog.getItem", return_value=("Porcentual", True)):
                        window.add_resource("other")
                self.assertEqual(item.unit_price, 23.1)
                self.assertEqual(item.decomposition, [("MO1", 2), ("%AUX", 0.05)])
                window.undo_last_action()
                self.assertEqual(window.budget_items[0].unit_price, 22)
                self.assertEqual(window.budget_items[0].decomposition, [("MO1", 2)])
            finally:
                window.is_dirty = False
                window.close()

    def test_edit_decomposition_updates_prices_and_persists_per_item(self) -> None:
        """Edita una partida importada sin cambiar la base ni las demás partidas."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                base = Bc3Dataset.__new__(Bc3Dataset)
                base.path = Path(directory) / "base.bc3"
                base.concepts = {
                    "MO": Concept("MO", "h", "Operario", 10, "1"),
                    "%AUX": Concept("%AUX", "%", "Auxiliares", 0, "%"),
                }
                window.reference_bases = [base]
                window.report_settings.indirect_costs = 10
                item = ProjectItem(
                    "P", "01#", "ud", "Partida", unit_price=21,
                    source="BCCA", reference_base="base",
                    decomposition=[("MO", 2), ("%AUX", 0.05)],
                )
                item.set_indirect_costs(10)
                other = ProjectItem(
                    "P2", "01#", "ud", "Otra partida", unit_price=21,
                    source="BCCA", reference_base="base",
                    decomposition=[("MO", 2), ("%AUX", 0.05)],
                )
                item.component_concepts = item.snapshot_component_concepts(base)
                other.component_concepts = other.snapshot_component_concepts(base)
                other.set_indirect_costs(10)
                window.budget_items = [item, other]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                window._reset_history()

                def edit_resource(quantity: float, price: float | None = None) -> None:
                    """Rellena el editor abierto por la tabla."""
                    editor = QApplication.activeModalWidget()
                    self.assertIsNotNone(editor)
                    editor.quantity.setValue(quantity)
                    if price is not None:
                        editor.price.setValue(price)
                        editor.summary.setText("Operario actualizado")
                    editor.accept()

                window.component_table.setCurrentCell(0, 3)
                QTimer.singleShot(0, lambda: edit_resource(3, 12))
                window.component_table.doubleClicked.emit(window.component_table.model().index(0, 3))
                self.assertEqual(item.unit_price, 41.58)
                self.assertEqual(item.decomposition[0], ("MO", 3))
                self.assertEqual(item.component_prices["MO"], 12)
                self.assertEqual(item.component_concepts["MO"].summary, "Operario actualizado")
                self.assertEqual(base.concepts["MO"].price, 10)
                self.assertEqual(base.concepts["MO"].summary, "Operario")
                self.assertEqual(other.unit_price, 23.1)
                self.assertEqual(other.component_prices, {})

                window.component_table.setCurrentCell(1, 2)
                QTimer.singleShot(0, lambda: edit_resource(10))
                window.edit_component()
                self.assertEqual(item.decomposition[1], ("%AUX", 0.1))
                self.assertEqual(item.unit_price, 43.56)
                path = Path(directory) / "precios.json"
                write_project(path, window._project_payload())
                loaded = read_project(path, ReportSettings()).items[0]
                self.assertEqual(loaded.component_prices["MO"], 12)
                self.assertEqual(loaded.component_concepts["MO"].summary, "Operario actualizado")
                self.assertEqual(loaded.decomposition, item.decomposition)
                self.assertEqual(loaded.unit_price, 43.56)
                window.undo_last_action()
                self.assertEqual(window.budget_items[0].unit_price, 41.58)
            finally:
                window.is_dirty = False
                window.close()

    def test_edit_decomposition_protects_calculated_rows_and_read_only(self) -> None:
        """Las líneas calculadas y las certificaciones no permiten editar."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem(
                    "P", "01#", "ud", "Partida", unit_price=20,
                    decomposition=[("MO", 2)], component_prices={"MO": 10},
                )
                item.set_indirect_costs(10)
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                window.component_table.setCurrentCell(1, 0)
                with patch("budget_qt_window.ResourceEditor") as editor, patch.object(
                    QMessageBox, "information"
                ):
                    window.edit_component()
                    editor.assert_not_called()
                    window._set_certification_read_only(True)
                    window.component_table.setCurrentCell(0, 0)
                    window.edit_component()
                    editor.assert_not_called()
                self.assertEqual(item.unit_price, 22)
            finally:
                window.is_dirty = False
                window.close()

    def test_edit_decomposition_preserves_data_on_cancel_lock_or_missing_prices(self) -> None:
        """No confirma cambios cancelados, bloqueados o con recursos sin resolver."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem(
                    "P", "01#", "ud", "Partida", unit_price=50,
                    decomposition=[("MO", 2), ("MISSING", 1)],
                    component_prices={"MO": 10},
                    component_concepts={"MO": Concept("MO", "h", "Operario", 10, "1")},
                )
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                window.component_table.setCurrentCell(0, 3)
                with patch.object(window, "_acquire_item_lock", return_value=False), patch(
                    "budget_qt_window.ResourceEditor"
                ) as editor:
                    window.edit_component()
                    editor.assert_not_called()
                QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
                with patch.object(window, "_release_item_lock") as release:
                    window.edit_component()
                    release.assert_called_once_with(item.storage_id)

                def change_price() -> None:
                    """Modifica el precio antes de confirmar el diálogo."""
                    editor = QApplication.activeModalWidget()
                    editor.price.setValue(20)
                    editor.accept()

                QTimer.singleShot(0, change_price)
                with patch.object(QMessageBox, "warning") as warning:
                    window.edit_component()
                    self.assertIn("MISSING", warning.call_args.args[2])
                self.assertEqual(item.unit_price, 50)
                self.assertEqual(item.component_prices, {"MO": 10})
                self.assertEqual(item.decomposition, [("MO", 2), ("MISSING", 1)])
            finally:
                window.is_dirty = False
                window.close()

    def test_edit_decomposition_accepts_empty_imported_description(self) -> None:
        """Un precio se puede actualizar aunque la referencia no tenga descripción."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            try:
                item = ProjectItem(
                    "P", "01#", "ud", "Partida", unit_price=20,
                    decomposition=[("MO", 2)],
                    component_concepts={"MO": Concept("MO", "h", "", 10, "1")},
                )
                window.budget_items = [item]
                window.chapter_order = ["01#"]
                window.refresh_budget_tree()
                window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
                window.component_table.setCurrentCell(0, 3)

                def change_price() -> None:
                    """Confirma un precio nuevo sin cambiar la descripción vacía."""
                    editor = QApplication.activeModalWidget()
                    editor.price.setValue(12)
                    editor.accept()

                QTimer.singleShot(0, change_price)
                window.edit_component()
                self.assertEqual(item.unit_price, 24)
                self.assertEqual(item.component_prices["MO"], 12)
            finally:
                window.is_dirty = False
                window.close()

    def test_theme_ignores_destroyed_widget_in_deferred_decoration(self) -> None:
        """No accede al objeto Qt si desaparece antes de ejecutar el temporizador."""
        import shiboken6
        from PySide6.QtWidgets import QToolButton
        from budget_qt_theme import _QtDecorationFilter

        widget = QToolButton()
        decoration = _QtDecorationFilter()
        with patch("budget_qt_theme.QTimer.singleShot") as timer:
            decoration.eventFilter(widget, QEvent(QEvent.Type.Show))
        callback = timer.call_args.args[2]
        shiboken6.delete(widget)
        callback()

    def test_modern_theme_applies_icons_to_actions_buttons_and_dialogs(self) -> None:
        """El tema moderno echa raíces globales en botones y acciones."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            apply_theme(self.application, "light")
            window = BudgetMainWindow()
            window.show()
            self.application.processEvents()
            self.assertTrue(self.application.styleSheet())
            self.assertFalse(window.save_action.icon().isNull())
            self.assertFalse(window.windowIcon().isNull())
            buttons = [
                action
                for action in window.menuBar().actions()[0].menu().actions()
                if action.text()
            ]
            self.assertTrue(all(
                action.icon().isNull()
                for action in buttons
                if not action.property("toolIcon")
            ))
            self.assertTrue(all(
                action.icon().isNull()
                for top_action in window.menuBar().actions()
                if top_action.menu() is not None
                for action in top_action.menu().actions()
                if not (
                    action.property("toolIcon")
                    or action.property("searchIcon")
                    or action.property("informationIcon")
                )
            ))
            dialog = SettingsDialog(
                window,
                ReportSettings(),
                "Proyecto",
                "es",
                lambda language: True,
            )
            dialog.show()
            self.application.processEvents()
            decorated = dialog.findChildren(QPushButton)
            self.assertTrue(all(
                not button.icon().isNull()
                or button.text() == "Aceptar"
                for button in decorated
            ))
            for button in decorated:
                self.assertNotEqual(button.text(), "OK")
            dialog.reject()
            window.close()
            self.application.processEvents()

    def test_reference_cache_preserves_last_copy_on_failed_update(self) -> None:
        """Una copia incompleta nunca sustituye a la última base válida."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "base.bc3"
            shutil.copyfile(ROOT / "tests" / "test.bc3", source)
            cache = root / "cache"
            original = load_reference_copy(source, cache)
            cached = reference_cache_path(source, cache)
            before = cached.read_bytes()
            with patch("budget_reference_cache.shutil.copyfileobj", side_effect=OSError("corte")):
                with self.assertRaises(OSError):
                    load_reference_copy(source, cache)
            self.assertEqual(cached.read_bytes(), before)
            source.unlink()
            restored = load_reference_copy(source, cache, cached_only=True)
            self.assertEqual(restored.path, source)
            self.assertEqual(restored.concepts, original.concepts)

    def test_reference_load_runs_in_background_and_offers_cached_copy(self) -> None:
        """Mantiene la interfaz activa y pide permiso antes de usar datos antiguos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            root = Path(directory)
            window.reference_cache_root = root / "cache"
            source = root / "base.bc3"
            shutil.copyfile(ROOT / "tests" / "test.bc3", source)
            started, release = Event(), Event()
            copy = shutil.copyfileobj

            def slow_copy(input_file, output_file):
                """Simula una lectura de red que espera sin bloquear Qt."""
                started.set()
                if not release.wait(10):
                    raise OSError("Tiempo de espera de la prueba")
                copy(input_file, output_file)

            try:
                with patch("budget_reference_cache.shutil.copyfileobj", side_effect=slow_copy):
                    window._load_reference_file(source)
                    self.assertTrue(started.wait(5))
                    fired = []
                    QTimer.singleShot(0, lambda: fired.append(True))
                    QTest.qWait(30)
                    self.assertTrue(fired)
                    self.assertFalse(window.reference_bases)
                    release.set()
                    deadline = time.monotonic() + 10
                    while window._reference_loads and time.monotonic() < deadline:
                        QTest.qWait(20)
                    self.assertFalse(window._reference_loads)
            finally:
                release.set()
            self.assertEqual(window.reference_bases[0].path, source)
            source.unlink()
            window.reference_bases.clear()
            with patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ) as question:
                window._load_reference_file(source)
                deadline = time.monotonic() + 10
                while window._reference_loads and time.monotonic() < deadline:
                    QTest.qWait(20)
                self.assertFalse(window._reference_loads)
                question.assert_called_once()
            self.assertEqual(window.reference_bases[0].path, source)
            self.assertIn("desactualizada", window.statusBar().currentMessage())
            self.assertIn("copia local", window.reference_heading.toolTip()
                          or window.reference_heading.text())

    def test_reference_load_keeps_selection_order_when_reads_finish_out_of_order(self) -> None:
        """Respeta el orden elegido aunque una lectura tarde más que otra."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            root = Path(directory)
            window.reference_cache_root = root / "cache"
            first, second = root / "primera.bc3", root / "segunda.bc3"
            shutil.copyfile(ROOT / "tests" / "test.bc3", first)
            shutil.copyfile(ROOT / "tests" / "test.bc3", second)
            started, release = Event(), Event()

            def delayed_load(path, cache_root, *, cached_only=False):
                """Retrasa solo la primera lectura."""
                if path == first:
                    started.set()
                    if not release.wait(10):
                        raise OSError("Tiempo de espera de la prueba")
                return load_reference_copy(path, cache_root, cached_only=cached_only)

            try:
                with patch("budget_qt_window.load_reference_copy", side_effect=delayed_load):
                    window._load_reference_file(first)
                    self.assertTrue(started.wait(5))
                    window._load_reference_file(second)
                    deadline = time.monotonic() + 10
                    while second in window._reference_loads and time.monotonic() < deadline:
                        QTest.qWait(20)
                    self.assertNotIn(second, window._reference_loads)
                    release.set()
                    deadline = time.monotonic() + 10
                    while window._reference_loads and time.monotonic() < deadline:
                        QTest.qWait(20)
                    self.assertFalse(window._reference_loads)
            finally:
                release.set()
            self.assertEqual([base.path for base in window.reference_bases], [first, second])

    def test_reference_double_click_and_level_navigation(self) -> None:
        """Despliega ramas o recorre sus niveles sin copiar capítulos por accidente."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                root = Path(directory)
                first_path, second_path = root / "primera.bc3", root / "segunda.bc3"
                first_path.touch()
                second_path.touch()
                first, second = Bc3Dataset(first_path), Bc3Dataset(second_path)
                first.root_codes = ["A#"]
                first.concepts = {
                    "A#": Concept("A#", summary="Capítulo", children=[("B#", 1)]),
                    "B#": Concept("B#", summary="Subcapítulo", children=[("P1", 1)]),
                    "P1": Concept("P1", "ud", "Partida", 12, children=[("MO", 2)]),
                    "MO": Concept("MO", "h", "Oficial", 5, "1"),
                }
                first.chapter_children = {"A#": ["B#"], "B#": ["P1"]}
                second.root_codes = ["X#"]
                second.concepts = {"X#": Concept("X#", summary="Otra base")}
                window.reference_bases = [first, second]
                window.refresh_reference_tree()
                window.show()
                self.application.processEvents()

                def open_row(row) -> None:
                    """Simula el doble clic sobre el nombre de la referencia."""
                    rect = window.reference_tree.visualRect(
                        window.reference_tree.indexFromItem(row, 0)
                    )
                    QTest.mouseClick(
                        window.reference_tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center()
                    )
                    QTest.mouseDClick(
                        window.reference_tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center()
                    )
                    self.application.processEvents()

                group = window.reference_tree.topLevelItem(0)
                chapter = group.child(0)
                with patch.object(window, "add_selected_reference") as add:
                    open_row(chapter)
                    self.assertTrue(chapter.isExpanded())
                    self.assertEqual(chapter.childCount(), 1)
                    add.assert_not_called()
                    open_row(chapter)
                    self.assertFalse(chapter.isExpanded())
                    add.assert_not_called()
                    open_row(chapter)
                    self.assertTrue(chapter.isExpanded())

                window.reference_level_button.click()
                self.assertFalse(window.reference_level_button.icon().isNull())
                self.assertEqual(window.reference_tree.topLevelItemCount(), 2)
                window.reference_search.setText("Oficial")
                self.assertEqual(window.reference_tree.topLevelItemCount(), 1)
                open_row(window.reference_tree.topLevelItem(0))
                self.assertEqual(window.reference_tree.topLevelItem(0).text(0), "A# · Capítulo")
                open_row(window.reference_tree.topLevelItem(0))
                self.assertEqual(window.reference_tree.topLevelItem(0).text(0), "B# · Subcapítulo")
                open_row(window.reference_tree.topLevelItem(0))
                self.assertEqual(window.reference_tree.topLevelItem(0).text(0), "P1 · Partida")
                window.reference_search.clear()
                open_row(window.reference_tree.topLevelItem(0))
                self.assertEqual(window.reference_tree.topLevelItem(0).text(0), "MO · Oficial")
                self.assertTrue(window.reference_level_back.isEnabled())
                window.toggle_reference_resource_filter("1")
                self.assertFalse(window.reference_level_back.isEnabled())
                window.toggle_reference_resource_filter("1")
                self.assertEqual(window.reference_tree.topLevelItem(0).text(0), "MO · Oficial")
                window.reference_level_back.click()
                part = window.reference_tree.topLevelItem(0)
                window.reference_tree.setCurrentItem(part)
                window.add_selected_reference()
                self.assertEqual([item.code for item in window.budget_items], ["P1"])
                window.reference_level_button.click()
                self.assertTrue(window.reference_tree.topLevelItem(0).child(0).isExpanded())
            finally:
                window.is_dirty = False
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.application.processEvents()

    def test_reference_branches_load_on_expansion_and_allow_copying(self) -> None:
        """Despliega solo la rama solicitada y conserva la selección al copiar."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            path = Path(directory) / "base.bc3"
            path.touch()
            base = Bc3Dataset(path)
            base.root_codes = ["A#", "X#"]
            base.concepts = {
                "A#": Concept("A#", summary="Capítulo", children=[("B#", 1)]),
                "B#": Concept("B#", summary="Subcapítulo", children=[("P1", 1)]),
                "X#": Concept("X#", summary="Otra rama", children=[("P2", 1)]),
                "P1": Concept("P1", "ud", "Partida uno", 12),
                "P2": Concept("P2", "ud", "Partida dos", 20),
            }
            base.chapter_children = {"A#": ["B#"], "B#": ["P1"], "X#": ["P2"]}
            window.reference_bases = [base]
            window.refresh_reference_tree()
            chapter = window.reference_tree.topLevelItem(0)
            untouched = window.reference_tree.topLevelItem(1)
            self.assertEqual(chapter.childCount(), 0)
            chapter.setExpanded(True)
            self.assertEqual(chapter.childCount(), 1)
            subchapter = chapter.child(0)
            self.assertEqual(subchapter.childCount(), 0)
            subchapter.setExpanded(True)
            self.assertEqual(subchapter.childCount(), 1)
            self.assertEqual(untouched.childCount(), 0)
            subchapter.setExpanded(False)
            subchapter.setExpanded(True)
            self.assertEqual(subchapter.childCount(), 1)
            window.reference_tree.setCurrentItem(subchapter.child(0))
            window.add_selected_reference()
            self.assertEqual([item.code for item in window.budget_items], ["P1"])
            self.assertIn("Partida uno", window.reference_details.toPlainText())

    def test_reference_item_uses_selected_budget_location_or_unassigned(self) -> None:
        """Copia en el ámbito seleccionado o al final sin crear un capítulo ficticio."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            path = Path(directory) / "base.bc3"
            path.touch()
            base = Bc3Dataset(path)
            base.root_codes = ["ORIGEN#"]
            base.concepts = {
                "ORIGEN#": Concept("ORIGEN#", summary="Origen"),
                "P1": Concept("P1", "ud", "Partida", 12),
            }
            base.chapter_children = {"ORIGEN#": ["P1"]}
            window.reference_bases = [base]
            window.chapter_order = ["01#", "02#"]
            window.subchapters = {"01#": ["SUB#"]}
            window.refresh_reference_tree()
            window.refresh_budget_tree()
            window.reference_tree.topLevelItem(0).setExpanded(True)
            window.reference_tree.setCurrentItem(window.reference_tree.topLevelItem(0).child(0))

            window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(1))
            window.add_selected_reference()
            self.assertEqual((window.budget_items[-1].chapter, window.budget_items[-1].subchapter), ("02#", ""))
            window.add_selected_reference()
            self.assertEqual((window.budget_items[-1].chapter, window.budget_items[-1].subchapter), ("02#", ""))

            window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0).child(0))
            window.add_selected_reference()
            self.assertEqual(
                [(item.chapter, item.subchapter) for item in window.budget_items],
                [("01#", "SUB#"), ("02#", ""), ("02#", "")],
            )
            window.budget_tree.clearSelection()
            self.assertIsNone(window.selected_budget_index)
            self.assertIsNone(window.selected_chapter)
            window.add_selected_reference()
            self.assertEqual(window.budget_items[-1].chapter, "")
            self.assertEqual(window.chapter_order, ["01#", "02#"])
            self.assertEqual(window.budget_tree.topLevelItemCount(), 3)
            self.assertEqual(window.budget_tree.topLevelItem(2).text(0), "P1")
            self.assertEqual(window.budget_tree.topLevelItem(2).data(0, Qt.ItemDataRole.UserRole), "item")

    def test_project_keeps_imported_and_reference_decompositions_without_sources(self) -> None:
        """Conserva descompuestos anidados y títulos al retirar los BC3 originales."""
        from budget_reports import _collect_report_resources
        from tools.seguimiento.invoicing import budget_rows

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            source = root / "origen.bc3"
            source.write_text(
                "~C|ROOT##||Obra|0||0|\n"
                "~C|CAP#||Capítulo|0||0|\n"
                "~C|SUB#||Subcapítulo|0||0|\n"
                "~C|P1|m|Partida|12||0|\n"
                "~C|AUX|ud|Auxiliar|6||0|\n"
                "~C|MAT|kg|Material original|3||3|\n"
                "~T|MAT|Descripción del material|\n"
                "~D|ROOT##|CAP#\\1\\1\\|\n"
                "~D|CAP#|SUB#\\1\\1\\|\n"
                "~D|SUB#|P1\\1\\2\\|\n"
                "~D|P1|AUX\\1\\2\\|\n"
                "~D|AUX|MAT\\1\\2\\|\n",
                encoding="cp1252",
            )
            dataset = Bc3Dataset(source)
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            window.budget_dataset = dataset
            window.source_budget_path = source
            window.reference_bases = [dataset]
            window._add_reference_chapter(dataset, "CAP#")
            copied = window.budget_items[0]
            imported = dataset.to_project_items()[0]
            imported.measurement_lines = [MeasurementLine(comment="Línea", units=2, ltype="0")]
            window.budget_items.append(imported)
            self.assertEqual(window.chapter_titles["SUB#"], "Subcapítulo")
            self.assertEqual(set(copied.component_concepts), {"AUX", "MAT"})
            self.assertEqual(set(imported.component_concepts), {"AUX", "MAT"})
            dataset.concepts["MAT"].summary = "Modificado en la base"
            self.assertEqual(copied.component_concepts["MAT"].summary, "Material original")
            self.assertEqual(imported.component_concepts["MAT"].summary, "Material original")

            target = root / "proyecto.json"
            write_project(target, window._project_payload())
            store = CollaborativeProjectStore.create_from_payload(
                root / "colaborativo", window, ReportSettings(),
            )
            with patch("budget_project.Bc3Dataset", side_effect=AssertionError("No debe abrir el BC3")):
                self.assertIsNone(read_project(target, ReportSettings()).budget_dataset)
                self.assertIsNone(store.load().budget_dataset)
            source.unlink()
            window.budget_dataset = None
            window.reference_bases = []
            document = read_project(target, ReportSettings())
            with patch.object(QMessageBox, "warning") as warning:
                self.assertTrue(window._load_project_file(target))
            warning.assert_not_called()
            self.assertEqual(window._chapter_title("SUB#"), "Subcapítulo")
            self.assertEqual(document.items[1].measurement_lines[0].ltype, "0")
            self.assertEqual(window._report_components(document.items[0])[0][0].summary, "Auxiliar")
            auxiliaries, materials = _collect_report_resources(window)
            self.assertTrue(auxiliaries)
            self.assertEqual([entry[0].summary for entry in materials.values()], ["Material original"])
            rows, warnings = budget_rows(window)
            self.assertFalse(warnings)
            self.assertEqual({row.description for row in rows}, {"Material original"})
            output = root / "exportado.bc3"
            from budget_project import write_budget_bc3
            write_budget_bc3(output, window)
            exported = Bc3Dataset(output)
            self.assertTrue(any(concept.summary == "Material original" for concept in exported.concepts.values()))
            collaborative = store.load()
            self.assertEqual(collaborative.chapter_titles["SUB#"], "Subcapítulo")
            self.assertEqual(collaborative.items[0].component_concepts["MAT"].summary, "Material original")

    def test_reference_copies_keep_distinct_resources_and_incomplete_saves_fail(self) -> None:
        """Aísla recursos con el mismo código y rechaza descompuestos incompletos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            root = Path(directory)
            bases = []
            for name, description, price in (("primera", "Material A", 3), ("segunda", "Material B", 7)):
                path = root / f"{name}.bc3"
                path.write_text(
                    "~C|CAP#||Capítulo|0||0|\n"
                    f"~C|P|ud|Partida|{price}||0|\n"
                    f"~C|MAT|kg|{description}|{price}||3|\n"
                    "~D|CAP#|P\\1\\1\\|\n"
                    "~D|P|MAT\\1\\1\\|\n",
                    encoding="cp1252",
                )
                bases.append(Bc3Dataset(path))
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            window.reference_bases = bases
            items = []
            for base in bases:
                item = window._build_item_from_reference(base, "P")
                assert item is not None
                items.append(item)
            window.budget_items = items
            window.chapter_order = ["CAP#"]
            window.chapter_titles = {"CAP#": "Capítulo"}
            target = root / "proyecto.json"
            write_project(target, window._project_payload())
            window.reference_bases = [bases[1]]
            restored = read_project(target, ReportSettings())
            self.assertEqual(
                [(window._report_components(item)[0][0].summary,
                  window._report_components(item)[0][2]) for item in restored.items],
                [("Material A", 3), ("Material B", 7)],
            )
            incomplete = restored.items[0]
            incomplete.component_concepts.clear()
            window.budget_items = [incomplete]
            original = target.read_bytes()
            with patch.object(QMessageBox, "critical") as error:
                self.assertFalse(window._write_project_file(target))
            self.assertIn("MAT", error.call_args.args[2])
            self.assertEqual(target.read_bytes(), original)
            damaged = json.loads(original)
            damaged["items"][0]["component_concepts"].clear()
            invalid = root / "incompleto.json"
            write_project(invalid, damaged)
            with self.assertRaisesRegex(ValueError, "MAT"):
                read_project(invalid, ReportSettings())

    def test_move_budget_item_between_chapters_and_unassigned(self) -> None:
        """Cruza capítulos vacíos, conserva la selección y no pierde partidas libres."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            window.chapter_order = ["01#", "02#"]
            window.budget_items = [
                ProjectItem("P1", "01#", "ud", "Primera", 1, 10),
                ProjectItem("P2", "01#", "ud", "Segunda", 1, 10),
                ProjectItem("P3", "", "ud", "Libre", 1, 10),
            ]
            window.refresh_budget_tree()
            window._reset_history()
            window._select_budget_item(0)
            window.move_selection(1)
            self.assertEqual([item.code for item in window.budget_items], ["P2", "P1", "P3"])
            window.move_selection(1)
            self.assertEqual((window.budget_items[1].code, window.budget_items[1].chapter), ("P1", "02#"))
            window.move_selection(1)
            self.assertEqual([(item.code, item.chapter) for item in window.budget_items],
                             [("P2", "01#"), ("P1", ""), ("P3", "")])
            self.assertEqual(window.budget_tree.currentItem().text(0), "P1")
            window.move_selection(-1)
            self.assertEqual(window.budget_items[1].chapter, "02#")
            window.move_selection(-1)
            self.assertEqual([(item.code, item.chapter) for item in window.budget_items],
                             [("P2", "01#"), ("P1", "01#"), ("P3", "")])
            window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
            window.move_selection(1)
            self.assertEqual(window.chapter_order, ["02#", "01#"])
            self.assertIn("P3", [item.code for item in window.budget_items])
            window.undo_last_action()
            self.assertEqual(window.chapter_order, ["01#", "02#"])
            self.assertEqual(window.budget_items[-1].chapter, "")

    def test_unassigned_item_survives_json_and_collaborative_storage(self) -> None:
        """Conserva las partidas libres sin incorporarlas al capítulo de origen."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            source = Bc3Dataset(ROOT / "tests" / "test.bc3")
            original = source.to_project_items()[0]
            original.chapter = ""
            original.subchapter = ""
            window.budget_dataset = source
            window.source_budget_path = source.path
            window.budget_items = [original]
            window.chapter_order = []
            path = Path(directory) / "proyecto.json"
            self.assertTrue(window._write_project_file(path))
            loaded = read_project(path, ReportSettings())
            self.assertEqual([(item.code, item.chapter) for item in loaded.items], [(original.code, "")])
            self.assertEqual(loaded.chapter_order, [])

            store = CollaborativeProjectStore.create_from_payload(
                Path(directory) / "colaborativo", window, ReportSettings()
            )
            loaded = store.load()
            self.assertEqual([(item.code, item.chapter) for item in loaded.items], [(original.code, "")])
            self.assertEqual(loaded.chapter_order, [])
            original.chapter = "CAMBIO#"
            window.chapter_order = ["CAMBIO#"]
            self.assertTrue(window._write_project_file(path))
            loaded = read_project(path, ReportSettings())
            self.assertEqual(loaded.items[0].chapter, "CAMBIO#")
            legacy = json.loads(path.read_text(encoding="utf-8"))
            legacy["items"][0].pop("subchapter")
            path.write_text(json.dumps(legacy), encoding="utf-8")
            loaded = read_project(path, ReportSettings())
            self.assertEqual(loaded.items[0].chapter, source.to_project_items()[0].chapter)

    def test_move_item_through_subchapters_in_level_view(self) -> None:
        """Las flechas pasan por ámbitos vacíos y mantienen la fila seleccionada."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            window.chapter_order = ["01#", "02#"]
            window.subchapters = {"01#": ["S1#", "S2#"]}
            window.budget_items = [ProjectItem("P", "01#", "ud", "Partida", 1, 10, subchapter="S1#")]
            window.refresh_budget_tree()
            window.budget_level_button.click()
            window._budget_level_path = [("chapter", "01#"), ("subchapter", "S1#")]
            window.refresh_budget_tree()
            window._select_budget_item(0)
            down = next(action for action in window._budget_toolbar.actions() if action.text() == "Bajar")
            for expected in (("01#", "S2#"), ("01#", ""), ("02#", ""), ("", "")):
                down.trigger()
                self.assertEqual((window.budget_items[0].chapter, window.budget_items[0].subchapter), expected)
                self.assertEqual(window.budget_tree.currentItem().text(0), "P")
            window.move_selection(-1)
            self.assertEqual(window.budget_items[0].chapter, "02#")
            self.assertEqual(window.subchapters["01#"], ["S1#", "S2#"])
            with patch.object(window, "_acquire_item_lock", return_value=False):
                window.move_selection(1)
            self.assertEqual(window.budget_items[0].chapter, "02#")

    def test_reference_left_key_copies_only_selected_work_items(self) -> None:
        """La flecha izquierda copia partidas, pero deja navegar por los capítulos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            path = Path(directory) / "base.bc3"
            path.touch()
            base = Bc3Dataset(path)
            base.root_codes = ["ORIGEN#"]
            base.concepts = {
                "ORIGEN#": Concept("ORIGEN#", summary="Origen"),
                "P1": Concept("P1", "ud", "Partida", 12, children=[("AUX", 1)]),
                "AUX": Concept("AUX", "ud", "Auxiliar", 3),
            }
            base.chapter_children = {"ORIGEN#": ["P1"]}
            window.reference_bases = [base]
            window.chapter_order = ["01#"]
            window.refresh_reference_tree()
            window.refresh_budget_tree()
            window.show()
            tree = window.reference_tree
            chapter = tree.topLevelItem(0)
            chapter.setExpanded(True)
            window.budget_tree.setCurrentItem(window.budget_tree.topLevelItem(0))
            tree.setCurrentItem(chapter.child(0))
            tree.setFocus()
            QTest.keyClick(tree, Qt.Key.Key_Left)
            self.assertEqual([(item.code, item.chapter) for item in window.budget_items], [("P1", "01#")])

            window.reference_detach_button.click()
            tree.setFocus()
            QTest.keyClick(tree, Qt.Key.Key_Left)
            self.assertEqual(len(window.budget_items), 2)
            tree.setCurrentItem(chapter)
            chapter.setExpanded(True)
            QTest.keyClick(tree, Qt.Key.Key_Left)
            self.assertFalse(chapter.isExpanded())
            self.assertEqual(len(window.budget_items), 2)

            window.reference_level_button.click()
            window._reference_item_double_clicked(tree.topLevelItem(0), 0)
            window._reference_item_double_clicked(tree.topLevelItem(0), 0)
            tree.setCurrentItem(tree.topLevelItem(0))
            self.assertEqual(tree.currentItem().text(0), "AUX · Auxiliar")
            QTest.keyClick(tree, Qt.Key.Key_Left)
            self.assertEqual(len(window.budget_items), 2)
            window._set_certification_read_only(True)
            QTest.keyClick(tree, Qt.Key.Key_Left)
            self.assertEqual(len(window.budget_items), 2)

    def test_budget_keyboard_moves_and_deletes_selected_rows(self) -> None:
        """Mueve partidas con flechas y confirma la eliminación de capítulos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            window.chapter_order = ["01#", "02#"]
            window.subchapters = {"01#": ["S1#", "S2#"]}
            window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10, subchapter="S1#")]
            window.refresh_budget_tree()
            window._reset_history()
            window.show()
            tree = window.budget_tree
            window._select_budget_item(0)
            tree.setFocus()
            QTest.keyClick(tree, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(tree, Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(window.budget_items[0].subchapter, "S1#")
            window._select_budget_item(0)
            QTest.keyClick(tree, Qt.Key.Key_Down)
            self.assertEqual(window.budget_items[0].subchapter, "S2#")
            QTest.keyClick(tree, Qt.Key.Key_Up)
            self.assertEqual(window.budget_items[0].subchapter, "S1#")
            with patch.object(QMessageBox, "question") as confirm:
                QTest.keyClick(tree, Qt.Key.Key_Delete)
                confirm.assert_not_called()
            self.assertEqual(window.budget_items, [])
            window.undo_last_action()
            self.assertEqual([item.code for item in window.budget_items], ["P1"])
            window._select_budget_item(0)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
                window.delete_selection()
                confirm.assert_called_once()
            self.assertEqual([item.code for item in window.budget_items], ["P1"])

            chapter = tree.topLevelItem(0)
            tree.setCurrentItem(chapter.child(0))
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
                QTest.keyClick(tree, Qt.Key.Key_Delete)
                confirm.assert_called_once()
            self.assertEqual(window.subchapters["01#"], ["S1#", "S2#"])
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                QTest.keyClick(tree, Qt.Key.Key_Delete)
            self.assertEqual(window.subchapters["01#"], ["S2#"])
            self.assertEqual(window.budget_items, [])

            tree.setCurrentItem(tree.topLevelItem(0))
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
                QTest.keyClick(tree, Qt.Key.Key_Delete)
                confirm.assert_called_once()
            self.assertEqual(window.chapter_order, ["01#", "02#"])
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                QTest.keyClick(tree, Qt.Key.Key_Delete)
            self.assertEqual(window.chapter_order, ["02#"])

    def test_budget_keyboard_does_not_interfere_with_text_editing_or_read_only(self) -> None:
        """Las teclas siguen editando texto y no alteran certificaciones."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            self.addCleanup(setattr, window, "is_dirty", False)
            window.chapter_order = ["01#", "02#"]
            window.budget_items = [ProjectItem("P1", "01#", "ud", "Partida", 1, 10)]
            window.refresh_budget_tree()
            window.show()
            self.application.processEvents()
            row = window.budget_tree.topLevelItem(0).child(0)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsEditable)
            window.budget_tree.setCurrentItem(row)
            window.budget_tree.editItem(row, 2)
            self.application.processEvents()
            editor = self.application.focusWidget()
            self.assertIsInstance(editor, QLineEdit)
            editor.setCursorPosition(0)
            QTest.keyClick(editor, Qt.Key.Key_Delete)
            QTest.keyClick(editor, Qt.Key.Key_Down)
            self.assertEqual(editor.text(), "artida")
            self.assertEqual(window.budget_items[0].chapter, "01#")
            QTest.keyClick(editor, Qt.Key.Key_Escape)
            window.budget_search.setText("Partida")
            window.budget_search.setCursorPosition(1)
            QTest.keyClick(window.budget_search, Qt.Key.Key_Delete)
            self.assertEqual(window.budget_search.text(), "Prtida")
            self.assertEqual(len(window.budget_items), 1)
            window.budget_search.clear()
            window.budget_items[0].decomposition = [("MAT", 1)]
            window.budget_items[0].component_concepts = {
                "MAT": Concept("MAT", "ud", "Material", 5, "3"),
            }
            window.refresh_budget_tree()
            resource = window.budget_tree.topLevelItem(0).child(0).child(0)
            window.budget_tree.setCurrentItem(resource)
            with patch.object(window, "move_selection") as move, patch.object(
                QMessageBox, "question"
            ) as confirm:
                QTest.keyClick(window.budget_tree, Qt.Key.Key_Delete)
                QTest.keyClick(window.budget_tree, Qt.Key.Key_Down)
                move.assert_not_called()
                confirm.assert_not_called()
            self.assertEqual(len(window.budget_items), 1)
            window._select_budget_item(0)
            window._set_certification_read_only(True)
            with patch.object(QMessageBox, "question") as confirm:
                QTest.keyClick(window.budget_tree, Qt.Key.Key_Delete)
                QTest.keyClick(window.budget_tree, Qt.Key.Key_Down)
                confirm.assert_not_called()
            self.assertEqual((window.budget_items[0].code, window.budget_items[0].chapter), ("P1", "01#"))

    def test_reference_empty_subchapters_are_highlighted_in_both_views(self) -> None:
        """Distingue ramas vacías de partidas descendientes y tolera ciclos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            path = Path(directory) / "base.bc3"
            path.touch()
            base = Bc3Dataset(path)
            base.root_codes = ["A#", "X#"]
            base.concepts = {
                code: Concept(code, summary=summary, ctype=kind)
                for code, summary, kind in (
                    ("A#", "Capítulo", "0"), ("X#", "Capítulo vacío", "0"),
                    ("E#", "Vacío", "0"), ("M#", "Solo recursos", "0"),
                    ("N#", "Con descendiente", "0"), ("L#", "Con partida", "0"),
                    ("C#", "Ciclo", "0"), ("D#", "Ciclo vacío", "0"),
                    ("P#", "Con partida directa", "0"),
                    ("P1", "Partida", "0"), ("MO", "Recurso", "1"),
                )
            }
            base.chapter_children = {
                "A#": ["E#", "M#", "N#", "C#", "P#"],
                "M#": ["MO"], "N#": ["L#"], "L#": ["P1"],
                "C#": ["D#"], "D#": ["C#"], "P#": ["P1"],
            }
            window.reference_bases = [base]
            window.refresh_reference_tree()
            tree = window.reference_tree
            chapter = tree.topLevelItem(0)
            self.assertEqual(chapter.background(0).style(), Qt.BrushStyle.NoBrush)
            self.assertEqual(tree.topLevelItem(1).background(0).style(), Qt.BrushStyle.NoBrush)
            chapter.setExpanded(True)
            for index, highlighted in enumerate((True, True, False, True, False)):
                row = chapter.child(index)
                for column in range(tree.columnCount()):
                    brush = row.background(column)
                    if highlighted:
                        self.assertEqual(brush.color().name(), "#ffe3e3")
                        self.assertEqual(row.foreground(column).color().name(), "#4c2020")
                    else:
                        self.assertEqual(brush.style(), Qt.BrushStyle.NoBrush)
            self.assertIn("sin unidades", chapter.child(0).toolTip(0))

            window.reference_level_button.click()
            window._reference_item_double_clicked(tree.topLevelItem(0), 0)
            self.assertEqual(tree.topLevelItem(0).background(0).color().name(), "#ffe3e3")
            self.assertEqual(tree.topLevelItem(2).background(0).style(), Qt.BrushStyle.NoBrush)
            window.reference_search.setText("Vacío")
            self.assertEqual(tree.topLevelItem(0).background(0).color().name(), "#ffe3e3")

            replacement = Bc3Dataset(path)
            replacement.root_codes = ["A#"]
            replacement.concepts = base.concepts
            replacement.chapter_children = {"A#": ["E#"], "E#": ["P1"]}
            window.reference_bases = [replacement]
            window.reference_search.clear()
            window.refresh_reference_tree()
            self.assertEqual(tree.topLevelItem(0).background(0).style(), Qt.BrushStyle.NoBrush)
            self.assertNotIn(base, window._reference_chapters_with_work)

    def test_empty_reference_subchapter_background_is_visible_in_both_themes(self) -> None:
        """Comprueba el color realmente pintado con temas claro y oscuro."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            try:
                path = Path(directory) / "base.bc3"
                path.touch()
                base = Bc3Dataset(path)
                base.root_codes = ["A#"]
                base.concepts = {
                    "A#": Concept("A#", summary="Capítulo"),
                    "E#": Concept("E#", summary="Vacío"),
                }
                base.chapter_children = {"A#": ["E#"]}
                window.reference_bases = [base]
                window.refresh_reference_tree()
                window.show()
                tree = window.reference_tree
                chapter = tree.topLevelItem(0)
                chapter.setExpanded(True)
                row = chapter.child(0)
                for theme in ("light", "dark"):
                    apply_theme(self.application, theme)
                    self.application.processEvents()
                    rect = tree.visualItemRect(row)
                    image = tree.viewport().grab().toImage()
                    self.assertEqual(
                        image.pixelColor(tree.viewport().width() - 12, rect.center().y()).name(),
                        "#ffe3e3",
                    )
            finally:
                window.close()
                window.deleteLater()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                apply_theme(self.application, "system")

    def test_reference_resource_filter_scans_edges_linearly(self) -> None:
        """Evita búsquedas cuadráticas de raíces al filtrar una base de recursos."""
        class CountingChildren(list):
            """Cuenta cada lectura de una lista de descomposición."""
            iterations = 0

            def __iter__(self):
                """Registra la iteración sin alterar los hijos."""
                CountingChildren.iterations += 1
                return super().__iter__()

        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory),
        ):
            window = BudgetMainWindow()
            self.addCleanup(window.close)
            path = Path(directory) / "base.bc3"
            path.touch()
            base = Bc3Dataset(path)
            base.root_codes = []
            base.concepts = {
                f"R{index}": Concept(f"R{index}", "h", f"Recurso {index}", 1, "2",
                                     children=CountingChildren())
                for index in range(100)
            }
            window.reference_bases = [base]
            window.toggle_reference_resource_filter("2")
            self.assertEqual(window.reference_tree.topLevelItemCount(), 100)
            self.assertLessEqual(CountingChildren.iterations, 2 * len(base.concepts))

    def test_reference_details_follow_the_selected_concept_and_clear_with_the_tree(self) -> None:
        """Muestra el concepto de la base seleccionada sin conservar detalles obsoletos."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            first_path = Path(directory) / "Base A.bc3"
            second_path = Path(directory) / "Base B.bc3"
            first_path.touch()
            second_path.touch()
            first, second = Bc3Dataset(first_path), Bc3Dataset(second_path)
            first.root_codes = second.root_codes = ["P01"]
            first.concepts["P01"] = Concept("P01", summary="Resumen de la primera base")
            second.concepts["P01"] = Concept(
                "P01", "m²", "Pavimento", 35, text="Descripción técnica con acentos.",
                children=[("MO", 1.25)],
            )
            second.concepts["MO"] = Concept("MO", "h", "Oficial de albañilería", 20, "1")
            window.reference_bases = [first, second]
            window.refresh_reference_tree()
            tree = window.reference_tree
            details = window.reference_details
            first_group, second_group = tree.topLevelItem(0), tree.topLevelItem(1)

            self.assertTrue(details.isReadOnly())
            tree.setCurrentItem(first_group.child(0))
            self.assertIn("Resumen de la primera base", details.toPlainText())

            tree.setCurrentItem(second_group.child(0))
            self.assertEqual(window.selected_reference, (1, "P01"))
            for text in (
                "Base: Base B", "Código: P01", "Unidad: m²", "Precio: " + window._format_currency(35),
                "Rendimiento: 1,2500 h", "Descripción técnica con acentos.", "Descomposición:",
                "MO: Oficial de albañilería | 1,2500 h × " + window._format_currency(20),
            ):
                self.assertIn(text, details.toPlainText())

            tree.clearSelection()
            self.assertIsNone(window.selected_reference)
            self.assertEqual(details.toPlainText(), "")
            tree.setCurrentItem(second_group.child(0))
            tree.setCurrentItem(second_group)
            self.assertIsNone(window.selected_reference)
            self.assertEqual(details.toPlainText(), "")
            tree.setCurrentItem(second_group.child(0))
            window.reference_search.setText("sin coincidencias")
            self.assertIsNone(window.selected_reference)
            self.assertEqual(details.toPlainText(), "")

    def test_budget_and_reference_resource_filters_are_visible_and_exclusive(self) -> None:
        """Los botones de naturaleza filtran usos reales en ambos paneles."""
        with tempfile.TemporaryDirectory() as directory, patch(
            "budget_qt_window.user_data_directory", return_value=Path(directory)
        ):
            window = BudgetMainWindow()
            source = Path(directory) / "test.bc3"
            shutil.copyfile(ROOT / "tests" / "test.bc3", source)
            with patch.object(
                window,
                "_ask_collaboration_protection",
                return_value=(False, True),
            ):
                window._load_budget_file(source)
            window.reference_cache_root = Path(directory) / "cache"
            window._load_reference_file(source)
            deadline = time.monotonic() + 10
            while window._reference_loads and time.monotonic() < deadline:
                QTest.qWait(20)
            self.assertFalse(window._reference_loads)
            self.assertEqual(
                set(window.budget_filter_buttons), {"2", "1", "3"}
            )
            self.assertEqual(
                set(window.reference_filter_buttons), {"2", "1", "3"}
            )
            for button in (
                *window.budget_filter_buttons.values(),
                *window.reference_filter_buttons.values(),
            ):
                self.assertTrue(button.icon().isNull())
            window.toggle_budget_resource_filter("3")
            self.assertTrue(window.budget_filter_buttons["3"].isChecked())
            self.assertFalse(window.budget_filter_buttons["1"].isChecked())
            self.assertGreater(window.budget_tree.topLevelItemCount(), 0)
            self.assertTrue(all(
                window.budget_tree.topLevelItem(index).data(
                    0, Qt.ItemDataRole.UserRole
                ) == "resource"
                for index in range(window.budget_tree.topLevelItemCount())
            ))
            window.toggle_budget_resource_filter("3")
            self.assertEqual(window.budget_resource_filter, "")
            window.toggle_reference_resource_filter("2")
            self.assertTrue(window.reference_filter_buttons["2"].isChecked())
            self.assertGreater(
                window.reference_tree.topLevelItemCount(), 0
            )
            for index in range(window.reference_tree.topLevelItemCount()):
                self.assertEqual(
                    window.reference_tree.topLevelItem(index).text(2),
                    "",
                )
            window.toggle_reference_resource_filter("2")
            self.assertEqual(window.reference_resource_filter, "")
            window.is_dirty = False
            window.close()
            self.application.processEvents()


if __name__ == "__main__":
    unittest.main()
