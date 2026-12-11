"""Ventana principal de presupuestos basada en PySide6."""
from __future__ import annotations

from copy import deepcopy
import csv
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import webbrowser
from uuid import uuid4

from PySide6.QtCore import QEvent, QObject, QRunnable, QSignalBlocker, QSize, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCloseEvent, QColor, QKeyEvent, QKeySequence, QResizeEvent
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)


from budget_qt_dialogs import ItemEditor, MeasurementEditor, ResourceEditor
from qt_localization import (
    document_save_initial_path,
    get_document_save_path,
    native_dialogs_on_windows,
)
from PySide6.QtWidgets import QTreeWidgetItemIterator
from app_paths import application_directory, user_data_directory
from budget_config import (
    APPLICATION_NAME, APPLICATION_RELEASE_DATE, APPLICATION_VERSION,
    BUY_ME_A_COFFEE_URL, CONCEPT_TYPES, DUPLICATE_ITEM_MARKER,
    REFERENCE_PRICE_DATABASES, REPOSITORY_URL,
)
from budget_core import (
    Bc3Dataset,
    Concept,
    MeasurementLine,
    ProjectItem,
    currency_label,
    fmt_number,
    format_chapter_code,
    format_currency,
    is_chapter_code,
    round_half_up,
)
from budget_project import (
    budget_concept_type,
    build_project_payload,
    chapter_title_for,
    component_dataset_for,
    project_title_for,
    read_project,
    reference_base_for,
    report_components,
    write_budget_bc3,
    write_project,
)
from budget_reports import (
    REPORT_NAMES,
    ReportSettings,
    _collect_report_resources,
    amount_in_words,
    budget_totals,
    money,
    write_pdf,
)
from budget_reference_cache import load_reference_copy, reference_cache_path
from budget_qt_settings import SettingsDialog
from project_backups import (
    create_project_backup,
    project_backup_directory,
    restore_project_backup,
)
from tools._shared.budget_sources import matches_tool_chapter
from budget_qt_theme import (
    THEMES,
    apply_theme,
    budget_add_icon,
    budget_tree_icon,
    information_icon,
    reference_window_icon,
    search_icon,
    tool_icon,
)
from tools._shared.reference_pill import add_reference_pill
from localization import LANGUAGES, set_language, translate
from qt_localization import apply_button_language
from odt_reports import write_report_odt
from ods_export import economic_detail_sheet, write_ods
from tool_loader import discover_tools
from reference_search import load_reference_entries
from collaborative_storage import (
    CollaborativeProjectStore,
    CollaborativeWatchService,
    ProjectLockManager,
    StorageConflictError,
    project_directory,
    encrypted_manifest_metadata,
)
from collaborative_crypto import InvalidProjectPasswordError, ProjectCrypto


ROW_KIND = Qt.ItemDataRole.UserRole
ROW_DATA = Qt.ItemDataRole.UserRole + 1
REFERENCE_PENDING = Qt.ItemDataRole.UserRole + 2
REFERENCE_GROUP = Qt.ItemDataRole.UserRole + 3


def _component_total(rows: list[tuple[Concept, float, float]]) -> float:
    """Suma los importes de los recursos redondeados por línea."""
    return float(sum(
        (Decimal(str(quantity)) * Decimal(str(price))).quantize(
            Decimal("0.01"), rounding="ROUND_HALF_UP"
        )
        for _, quantity, price in rows
    ))


class _BudgetTextDelegate(QStyledItemDelegate):
    """Edita únicamente el texto de capítulos y partidas en la propia fila."""

    def __init__(self, window: BudgetMainWindow) -> None:
        """Asocia el editor al presupuesto que debe modificar."""
        super().__init__(window.budget_tree)
        self.window = window
        self._editor_locks: dict[int, str] = {}
        self.closeEditor.connect(self._editor_closed)

    def createEditor(self, parent, option, index):
        """Adquiere el bloqueo de la partida antes de abrir el editor."""
        row = self.window.budget_tree.itemFromIndex(index)
        if (
            index.column() != 2 or self.window.certification_read_only
            or row is None or row.data(0, ROW_KIND) not in {"chapter", "subchapter", "item"}
        ):
            return None
        storage_id = None
        if row.data(0, ROW_KIND) == "item":
            item_index = row.data(0, ROW_DATA)
            if not isinstance(item_index, int) or not 0 <= item_index < len(self.window.budget_items):
                return None
            item = self.window.budget_items[item_index]
            if not self.window._acquire_item_lock(item):
                return None
            storage_id = item.storage_id
        editor = super().createEditor(parent, option, index)
        if editor is None:
            if storage_id is not None:
                self.window._release_item_lock(storage_id)
            return None
        if storage_id is not None:
            editor_id = id(editor)
            self._editor_locks[editor_id] = storage_id
            editor.destroyed.connect(
                lambda _object=None, selected=editor_id: self._release_editor_lock(selected)
            )
        return editor

    def _editor_closed(self, editor, _hint) -> None:
        """Libera el bloqueo en cuanto se cierra el editor."""
        self._release_editor_lock(id(editor))

    def _release_editor_lock(self, editor_id: int) -> None:
        """Libera como máximo una vez el bloqueo asociado a un editor."""
        storage_id = self._editor_locks.pop(editor_id, None)
        if storage_id is not None:
            self.window._release_item_lock(storage_id)

    def setModelData(self, editor, model, index) -> None:
        """Valida y actualiza el texto sin cambiar el código."""
        row = self.window.budget_tree.itemFromIndex(index)
        if row is None or not isinstance(editor, QLineEdit):
            return
        value = editor.text().strip()
        if not value:
            self.window._set_status("El texto no puede estar vacío.")
            return
        if not self.window._set_budget_row_text(row, value):
            return
        editor.setText(value)
        super().setModelData(editor, model, index)
        self.window.budget_refreshed.emit()


class _ReferenceLoadSignals(QObject):
    """Comunica el resultado de una lectura de referencia."""

    loaded = Signal(object, object, bool)
    failed = Signal(object, str, bool, bool)


class _ReferenceLoad(QRunnable):
    """Copia y analiza una base sin bloquear el hilo de la interfaz."""

    def __init__(self, path: Path, cache_root: Path, cached_only: bool) -> None:
        """Prepara la ruta original y la copia que se va a leer."""
        super().__init__()
        self.path = path
        self.cache_root = cache_root
        self.cached_only = cached_only
        self.signals = _ReferenceLoadSignals()

    @Slot()
    def run(self) -> None:
        """Entrega la base validada o comunica el fallo de lectura."""
        try:
            dataset = load_reference_copy(
                self.path, self.cache_root, cached_only=self.cached_only
            )
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            available = reference_cache_path(self.path, self.cache_root).is_file()
            self.signals.failed.emit(
                self.path, str(exc), self.cached_only, available
            )
        else:
            self.signals.loaded.emit(self.path, dataset, self.cached_only)


class _PanelTitle(QLabel):
    """Muestra el nombre en una línea sin imponer su ancho al panel."""

    def __init__(self, title: str) -> None:
        """Configura la etiqueta y conserva el nombre sin recortar."""
        super().__init__()
        self._title = title
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("font-size: 16px; font-weight: 600;")
        self.set_title(title)

    def set_title(self, title: str) -> None:
        """Actualiza el nombre completo y su versión visible."""
        self._title = title
        self.setAccessibleName(title)
        self._update_text()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Recalcula el recorte al cambiar el ancho disponible."""
        super().resizeEvent(event)
        self._update_text()

    def _update_text(self) -> None:
        """Recorta por el ancho del texto y permite consultar el nombre completo."""
        visible = self.fontMetrics().elidedText(
            self._title, Qt.TextElideMode.ElideRight, self.contentsRect().width()
        )
        self.setText(visible)
        self.setToolTip(self._title if visible != self._title else "")


class _ReferenceWindow(QWidget):
    """Ventana independiente que devuelve el panel al cerrarse."""

    closing = Signal()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Solicita la reintegración antes de ocultar la ventana."""
        self.closing.emit()
        super().closeEvent(event)


class BudgetMainWindow(QMainWindow):
    """Ventana principal Qt para editar proyectos de presupuesto."""

    budget_refreshed = Signal()

    def __init__(self) -> None:
        """Inicializa el estado, los menús y los dos paneles de presupuesto."""
        super().__init__()
        self.setAcceptDrops(True)
        self.setWindowIcon(
            QIcon(str(application_directory(__file__) / "iconos" / "logo.ico"))
        )
        self.reference_bases: list[Bc3Dataset] = []
        self._reference_chapters_with_work: dict[Bc3Dataset, set[str]] = {}
        local_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        self.reference_cache_root = local_data / "Gestor de Proyectos" / "bases_referencia"
        self._reference_loads: dict[Path, _ReferenceLoad] = {}
        self._cached_reference_paths: set[Path] = set()
        self._reference_order: list[Path] = []
        self.budget_dataset: Bc3Dataset | None = None
        self.certification_read_only = False
        self.budget_items: list[ProjectItem] = []
        self.selected_budget_index: int | None = None
        self.selected_chapter: str | None = None
        self.selected_reference: tuple[int, str] | None = None
        self.budget_resource_filter = ""
        self.reference_resource_filter = ""
        self.budget_filter_buttons: dict[str, QPushButton] = {}
        self.reference_filter_buttons: dict[str, QPushButton] = {}
        self.chapter_order: list[str] = []
        self.chapter_titles: dict[str, str] = {}
        self.chapter_ids: dict[str, str] = {}
        self.subchapters: dict[str, list[str]] = {}
        self.planning_state: dict = {}
        self.invoicing_state: dict = {}
        self.rcd_state: dict = {}
        self.safety_health_state: dict = {}
        self.pptp_state: dict = {}
        self.price_justification_state: dict = {}
        self.quality_assurance_state: dict = {}
        self._project_windows: list[QDialog] = []
        self.project_session = 0
        self._budget_level_mode = False
        self._budget_level_path: list[tuple[str, str]] = []
        self._budget_level_session = self.project_session
        self._budget_full_expansion: dict[tuple[str, ...], bool] = {}
        self._budget_full_selection: tuple[str, ...] | None = None
        self._reference_level_mode = False
        self._reference_level_path: list[tuple[Path, str | None]] = []
        self._reference_full_expansion: set[tuple[tuple[Path, str], ...]] = set()
        self.project_title: str | None = None
        self.project_path: Path | None = None
        self.project_store: CollaborativeProjectStore | None = None
        self.project_watcher: CollaborativeWatchService | None = None
        self.lock_manager = ProjectLockManager()
        self.collaboration_session_id = uuid4().hex
        self.collaborators: list[dict[str, str]] = []
        self.collaboration_nickname = "Anónimo"
        self._active_item_locks = {}
        self._lock_timer = QTimer(self)
        self._lock_timer.setInterval(120_000)
        self._lock_timer.timeout.connect(self._renew_item_locks)
        self._presence_timer = QTimer(self)
        self._presence_timer.setInterval(15_000)
        self._presence_timer.timeout.connect(self._publish_presence)
        self.source_budget_path: Path | None = None
        self.is_dirty = False
        self._undo_history: list[dict] = []
        self._history_state: dict = {}
        self._saved_state: dict | None = {}
        data_directory = user_data_directory(__file__)
        self.recent_projects_path = data_directory / "proyectos_recientes.json"
        self.recent_reference_bases_path = data_directory / "bases_referencia_recientes.json"
        self.preferences_path = data_directory / "preferencias.json"
        self.report_settings_path = data_directory / "configuracion_informes.json"
        self.library_preferences_path = data_directory / "bibliotecas.json"
        self.library_sources = self._read_library_preferences()
        self.recent_projects = self._read_recent_paths(self.recent_projects_path, 5)
        self.recent_reference_bases = self._read_recent_paths(self.recent_reference_bases_path, 3)
        self.default_report_settings = self._read_report_settings()
        self.report_settings = ReportSettings.from_dict(self.default_report_settings.to_dict())
        self.loaded_tools, tool_errors = discover_tools(
            application_directory(__file__) / "tools"
        )
        self.tools_by_name = {
            tool.name: tool for tool in self.loaded_tools if tool.open_qt is not None
        }
        self.language = self._read_language_preference()
        self.theme = self._read_theme_preference()
        self.collaboration_nickname = self._read_collaboration_nickname()
        set_language(self.language)
        apply_button_language(QApplication.instance())
        apply_theme(QApplication.instance(), self.theme)
        self._build_ui()
        self._create_drop_overlay()
        self._collaboration_presence = QWidget()
        self._collaboration_presence.setObjectName("collaborationPresence")
        presence_layout = QHBoxLayout(self._collaboration_presence)
        presence_layout.setContentsMargins(0, 0, 0, 0)
        presence_layout.setSpacing(5)
        self._collaboration_presence_icon = QLabel()
        self._collaboration_presence_icon.setPixmap(
            QIcon.fromTheme(
                "system-users",
                self.style().standardIcon(
                    QStyle.StandardPixmap.SP_FileDialogDetailedView
                ),
            ).pixmap(16, 16)
        )
        self._collaboration_presence_text = QLabel()
        presence_layout.addWidget(self._collaboration_presence_icon)
        presence_layout.addWidget(self._collaboration_presence_text)
        self.status_bar.addPermanentWidget(self._collaboration_presence)
        self._collaboration_presence.setVisible(False)
        if tool_errors:
            QMessageBox.warning(
                self,
                "Herramientas",
                "No se pudieron cargar algunas herramientas:\n"
                + "\n".join(tool_errors),
            )
        self._reset_history()
        self.resize(1480, 860)
        self.setMinimumSize(1100, 650)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Mantiene la indicación de arrastre ajustada al área central."""
        super().resizeEvent(event)
        self._position_drop_overlay()

    def _build_ui(self) -> None:
        """Crea menús, barra de acciones, paneles, árboles y detalles."""
        self.setWindowTitle(APPLICATION_NAME)
        self._build_menus()
        self._build_toolbar()
        main = QWidget()
        layout = QVBoxLayout(main)
        add_reference_pill(layout, "budget")
        self._panel_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._panel_splitter.addWidget(self._build_budget_panel())
        self._reference_panel = self._build_reference_panel()
        self._panel_splitter.addWidget(self._reference_panel)
        self._panel_splitter.setSizes((760, 580))
        self.budget_tree.installEventFilter(self)
        self.reference_tree.installEventFilter(self)
        layout.addWidget(self._panel_splitter)
        self.setCentralWidget(main)
        self._reference_window = _ReferenceWindow()
        self._reference_window.setWindowTitle("Base de referencia")
        self._reference_window.setWindowIcon(self.windowIcon())
        self._reference_window.resize(800, 700)
        QVBoxLayout(self._reference_window).setContentsMargins(0, 0, 0, 0)
        self._reference_window.closing.connect(self._attach_reference_panel)
        self._reference_splitter_sizes: list[int] = []
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Aplica atajos únicamente a filas seleccionadas, no a sus editores."""
        if (
            event.type() != QEvent.Type.KeyPress or not isinstance(event, QKeyEvent)
            or event.modifiers() != Qt.KeyboardModifier.NoModifier
            or self.certification_read_only
        ):
            return super().eventFilter(watched, event)
        if watched is self.reference_tree and event.key() == Qt.Key.Key_Left:
            if self.selected_reference is not None and self.reference_tree.selectedItems():
                base_index, code = self.selected_reference
                concept = self.reference_bases[base_index].concepts.get(code)
                parent_code = (
                    self._reference_level_path[-1][1]
                    if self._reference_level_mode and self._reference_level_path else None
                )
                if (
                    concept is not None and concept.ctype == "0" and not is_chapter_code(code)
                    and (parent_code is None or is_chapter_code(parent_code))
                ):
                    self.add_selected_reference()
                    return True
        elif watched is self.budget_tree:
            if self.budget_tree.state() == QAbstractItemView.State.EditingState:
                return super().eventFilter(watched, event)
            selected = self.budget_tree.selectedItems()
            if selected:
                kind = selected[0].data(0, ROW_KIND)
                if kind == "item" and self.selected_budget_index is not None:
                    if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                        self.move_selection(-1 if event.key() == Qt.Key.Key_Up else 1)
                        return True
                    if event.key() == Qt.Key.Key_Delete:
                        self._delete_selected_item()
                        return True
                elif event.key() == Qt.Key.Key_Delete:
                    if kind == "chapter":
                        self.delete_selection()
                        return True
                    if kind == "subchapter":
                        self._context_delete_subchapter()
                        return True
        return super().eventFilter(watched, event)

    def _toggle_reference_window(self) -> None:
        """Separa el panel o lo devuelve a la ventana principal."""
        if self._reference_window.isVisible():
            self._reference_window.close()
            return
        self._reference_splitter_sizes = self._panel_splitter.sizes()
        self._reference_window.layout().addWidget(self._reference_panel)
        self.reference_detach_button.setProperty("detached", True)
        self.reference_detach_button.setIcon(reference_window_icon(self.reference_detach_button, True))
        self.reference_detach_button.setToolTip("Volver a integrar la base de referencia.")
        self.reference_detach_button.setAccessibleName("Integrar base de referencia")
        self._reference_window.show()

    def _attach_reference_panel(self) -> None:
        """Restituye el panel y el reparto anterior del espacio."""
        self._panel_splitter.insertWidget(1, self._reference_panel)
        self._reference_panel.show()
        if self._reference_splitter_sizes:
            self._panel_splitter.setSizes(self._reference_splitter_sizes)
        self.reference_detach_button.setProperty("detached", False)
        self.reference_detach_button.setIcon(reference_window_icon(self.reference_detach_button, False))
        self.reference_detach_button.setToolTip("Abrir la base de referencia en otra ventana.")
        self.reference_detach_button.setAccessibleName("Separar base de referencia")

    def _create_drop_overlay(self) -> None:
        """Crea una indicación central para soltar archivos compatibles."""
        central = self.centralWidget()
        if central is None:
            return
        overlay = QWidget(central)
        overlay.setObjectName("projectDropOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        overlay.hide()
        frame = QWidget(overlay)
        frame.setObjectName("projectDropOverlayFrame")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(40, 30, 40, 30)
        frame_layout.setSpacing(10)
        icon = QLabel("＋", frame)
        icon.setObjectName("projectDropOverlayIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("Soltar para cargar", frame)
        title.setObjectName("projectDropOverlayTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        formats = QLabel("Arrastra un archivo .bc3, .json o una carpeta de proyecto", frame)
        formats.setObjectName("projectDropOverlayFormats")
        formats.setAlignment(Qt.AlignmentFlag.AlignCenter)
        frame_layout.addWidget(icon)
        frame_layout.addWidget(title)
        frame_layout.addWidget(formats)
        overlay_layout = QVBoxLayout(overlay)
        overlay_layout.setContentsMargins(24, 24, 24, 24)
        overlay_layout.addWidget(frame)
        overlay_layout.setAlignment(frame, Qt.AlignmentFlag.AlignCenter)
        overlay.setStyleSheet(
            "QWidget#projectDropOverlay {"
            "background: rgba(20, 20, 20, 45);"
            "}"
            "QWidget#projectDropOverlayFrame {"
            "background: palette(base);"
            "border: 3px dashed palette(highlight);"
            "border-radius: 14px;"
            "}"
            "QLabel#projectDropOverlayIcon {"
            "font-size: 54px;"
            "font-weight: 700;"
            "color: palette(highlight);"
            "}"
            "QLabel#projectDropOverlayTitle {"
            "font-size: 22px;"
            "font-weight: 700;"
            "}"
            "QLabel#projectDropOverlayFormats {"
            "font-size: 13px;"
            "}"
        )
        self._project_drop_overlay = overlay
        self._position_drop_overlay()

    def _position_drop_overlay(self) -> None:
        """Ajusta la superposición a toda el área central visible."""
        overlay = getattr(self, "_project_drop_overlay", None)
        central = self.centralWidget()
        if overlay is not None and central is not None:
            overlay.setGeometry(central.rect())
            overlay.raise_()

    def _build_menus(self) -> None:
        """Configura los menús de archivo, exportación, informes e información."""
        menu = self.menuBar()
        self._file_menu = file_menu = QMenu("Archivo", menu)
        menu.addMenu(file_menu)
        self.recent_menu = QMenu("Recientes", file_menu)
        self.recent_reference_menu = QMenu("Bases de referencia recientes", file_menu)
        self._refresh_recent_menu()
        self._refresh_recent_reference_menu()
        file_menu.addAction(self._action("Nuevo proyecto", self.new_project, "Ctrl+N"))
        file_menu.addSeparator()
        file_menu.addAction(
            self._action("Abrir proyecto JSON…", self.open_project)
        )
        file_menu.addAction(
            self._action(
                "Abrir proyecto colaborativo…",
                self.open_collaborative_project,
                "Ctrl+O",
            )
        )
        file_menu.addMenu(self.recent_menu)
        file_menu.addSeparator()
        self._file_save_action = self._action("Guardar", self.save_project, "Ctrl+S")
        self._file_save_as_action = self._action(
            "Guardar como proyecto colaborativo…", self.save_project_as
        )
        file_menu.addAction(self._file_save_action)
        file_menu.addAction(self._file_save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self._action("Importar presupuesto BC3…", self.import_budget))
        file_menu.addAction(self._action("Añadir base de referencia BCCA…", self.load_references))
        file_menu.addAction(
            self._action("Quitar base de referencia…", self.remove_reference_bases)
        )
        file_menu.addMenu(self.recent_reference_menu)
        file_menu.addSeparator()
        self._export_menu = export_menu = QMenu("Exportar", file_menu)
        file_menu.addMenu(export_menu)
        export_menu.addAction("Exportar presupuesto a BC3…", self.export_budget_bc3)
        export_menu.addAction(
            "Exportar informe económico a ODS…",
            lambda: self.export_economic_report_ods(),
        )
        export_menu.addAction(
            "Exportar informe económico a CSV…",
            self.export_economic_report_csv,
        )
        file_menu.addSeparator()
        file_menu.addAction(
            self._action("Recuperar copia de seguridad…", self.recover_project_backup)
        )
        file_menu.addSeparator()
        self._file_settings_action = self._action("Configuración…", self.open_report_settings)
        file_menu.addAction(self._file_settings_action)

        self._reports_menu = reports_menu = QMenu("Informes", menu)
        menu.addMenu(reports_menu)
        for report in REPORT_NAMES:
            reports_menu.addAction(report, lambda checked=False, name=report: self.generate_report(name))

        self._tools_menu = tools_menu = QMenu("Redacción", menu)
        menu.addMenu(tools_menu)
        self._tracking_menu = tracking_menu = QMenu("Seguimiento", menu)
        menu.addMenu(tracking_menu)
        self._utilities_menu = QMenu("Utilidades", menu)
        menu.addMenu(self._utilities_menu)
        tool_menus = {
            "redaccion": tools_menu,
            "seguimiento": tracking_menu,
            "utilidades": self._utilities_menu,
        }
        for tool in sorted(
            self.tools_by_name.values(),
            key=lambda entry: (entry.order, entry.label.casefold()),
        ):
            if tool.name == "bim":
                continue
            target_menu = tool_menus[tool.category]
            action = target_menu.addAction(tool_icon(target_menu, tool.name), tool.label)
            action.setProperty("toolIcon", True)
            action.setIconVisibleInMenu(True)
            action.triggered.connect(
                lambda checked=False, name=tool.name: self._open_tool(name)
            )
        self._references_menu = QMenu("Consultas", menu)
        menu.addMenu(self._references_menu)
        icon = search_icon(self._references_menu)
        for kind in ("NTP", "UNE", "LER"):
            action = self._references_menu.addAction(
                icon, kind, lambda checked=False, selected=kind: self.open_reference_search(selected)
            )
            action.setProperty("searchIcon", True)
            action.setIconVisibleInMenu(True)
        sira = self._action(
            "Instalaciones gestoras/productoras de residuos",
            lambda checked=False: self._open_web_page(
                "https://www.juntadeandalucia.es/medioambiente/sira-buscador-publico/",
                "SIRA", "Referencia abierta en el navegador.",
            ),
        )
        sira.setIcon(icon)
        sira.setProperty("searchIcon", True)
        sira.setIconVisibleInMenu(True)
        self._references_menu.addAction(sira)
        cad = self._action(
            "Bloques CAD",
            lambda checked=False: self._open_web_page(
                "https://www.bloquesautocad.com/",
                "Bloques CAD", "Referencia abierta en el navegador.",
            ),
        )
        cad.setIcon(icon)
        cad.setProperty("searchIcon", True)
        cad.setIconVisibleInMenu(True)
        self._references_menu.addAction(cad)

        self._collaboration_menu = collaboration_menu = QMenu("Colaboración", menu)
        menu.addMenu(collaboration_menu)
        collaboration_menu.addAction(
            "Abrir proyecto compartido…", self.open_collaborative_project
        )
        collaboration_menu.addAction(
            "Crear o migrar proyecto compartido…", self.save_project_as
        )
        collaboration_menu.addAction(
            "Cambiar protección…", self.change_collaboration_password
        )
        collaboration_menu.addAction(
            "Fuentes de bibliotecas…", self.open_shared_libraries
        )
        collaboration_menu.addAction(
            "Estado de colaboración…", self.show_collaboration_status
        )

        bim = self.tools_by_name.get("bim")
        if bim is not None:
            self._bim_menu = bim_menu = QMenu(bim.label, menu)
            menu.addMenu(bim_menu)
            bim_menu.addAction("Abrir archivo IFC…", lambda: self._open_tool("bim"))

        info_menu = QMenu("Información", menu)
        menu.addMenu(info_menu)

        def add_information_action(label: str, callback=None):
            """Añade una entrada visible con icono al menú de información."""
            action = (
                info_menu.addAction(information_icon(info_menu, label), label)
                if callback is None
                else info_menu.addAction(
                    information_icon(info_menu, label), label, callback
                )
            )
            action.setProperty("informationIcon", True)
            action.setIconVisibleInMenu(True)
            return action

        add_information_action(APPLICATION_NAME).setEnabled(False)
        add_information_action(
            f"Versión {APPLICATION_VERSION} — {APPLICATION_RELEASE_DATE:%d/%m/%Y}"
        ).setEnabled(False)
        price_menu = QMenu("Bases de precios de referencia", info_menu)
        price_action = info_menu.addMenu(price_menu)
        price_action.setIcon(
            information_icon(info_menu, "Bases de precios de referencia")
        )
        price_action.setProperty("informationIcon", True)
        price_action.setIconVisibleInMenu(True)
        for label, url in REFERENCE_PRICE_DATABASES:
            action = price_menu.addAction(
                information_icon(price_menu, label),
                label,
                lambda checked=False, selected=url: self._open_web_page(
                    selected,
                    "Bases de precios de referencia",
                    "Base de precios abierta en el navegador.",
                ),
            )
            action.setProperty("informationIcon", True)
            action.setIconVisibleInMenu(True)
        add_information_action("Repositorio en GitHub", self.open_repository)
        add_information_action("Licencia y responsabilidad…", self.show_license_info)
        add_information_action(
            "Apoyar el proyecto (Buy Me a Coffee)", self.open_donation_page
        )
        add_information_action("Acerca de PySide6…", self.show_about_qt)

    def _build_toolbar(self) -> None:
        """Añade las acciones rápidas del presupuesto."""
        toolbar = QToolBar("Presupuesto")
        self._budget_toolbar = toolbar
        self.addToolBar(toolbar)
        self.save_action = self._action("Guardar", self.save_project)
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        toolbar.addAction(self.save_action)
        save_button = toolbar.widgetForAction(self.save_action)
        if save_button is not None:
            save_button.setObjectName("saveBudgetButton")
        self.undo_action = self._action("Deshacer", self.undo_last_action)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        toolbar.addAction(self.undo_action)
        toolbar.addSeparator()
        for tool in self.tools_by_name.values():
            if tool.install_toolbar_qt is not None:
                tool.install_toolbar_qt(self, toolbar)
        for kind, label, callback in (
            ("chapter", "Añadir capítulo o subcapítulo", self.add_chapter),
            ("0", "Añadir partida", self.add_manual_item),
            ("1", "Añadir mano de obra", lambda: self.add_resource("1")),
            ("2", "Añadir maquinaria", lambda: self.add_resource("2")),
            ("3", "Añadir material", lambda: self.add_resource("3")),
            ("other", "Añadir otros", lambda: self.add_resource("other")),
        ):
            action = self._action(label, callback)
            toolbar.addAction(action)
            button = toolbar.widgetForAction(action)
            if button is not None:
                button.setObjectName(f"addBudget_{kind}")
                button.setProperty("budgetAddKind", kind)
                action.setIcon(budget_add_icon(button, kind))
        toolbar.addAction("Editar", self.edit_selection)
        toolbar.addAction("Duplicar", self.duplicate_selection)
        toolbar.addAction("Eliminar", self.delete_selection)
        reference_action = self._action("Añadir referencia", self.add_selected_reference)
        reference_action.setIcon(QIcon.fromTheme(
            "go-previous", self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowLeft)
        ))
        toolbar.addAction(reference_action)
        toolbar.addAction("Subir", lambda: self.move_selection(-1))
        toolbar.addAction("Bajar", lambda: self.move_selection(1))
        toolbar.addSeparator()
        self.budget_expansion_action = self._action(
            "Expandir / contraer", self.toggle_budget_expansion
        )
        toolbar.addAction(self.budget_expansion_action)
        self.summary_label = QLabel("Total: 0,00 €")
        self.summary_label.setObjectName("budgetTotal")
        toolbar.addWidget(self.summary_label)

    def _build_budget_panel(self) -> QWidget:
        """Crea el árbol principal y los detalles de la partida seleccionada."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        heading = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        caption = QLabel("Proyecto")
        caption.setObjectName("projectCaption")
        titles.addWidget(caption)
        self.project_heading = _PanelTitle("Sin título")
        titles.addWidget(self.project_heading)
        heading.addLayout(titles, 1)
        self.budget_level_button = QToolButton()
        self.budget_level_button.setObjectName("budgetLevelMode")
        self.budget_level_button.setCheckable(True)
        self.budget_level_button.setIcon(budget_tree_icon(self.budget_level_button))
        self.budget_level_button.setIconSize(QSize(22, 22))
        self.budget_level_button.setAccessibleName("Navegación por niveles")
        self.budget_level_button.setToolTip(
            "Alternar entre estructura completa y navegación por niveles."
        )
        self.budget_level_button.toggled.connect(self._set_budget_level_mode)
        heading.addWidget(self.budget_level_button)
        for kind in ("2", "1", "3"):
            button = QPushButton(CONCEPT_TYPES[kind].split()[0])
            button.setCheckable(True)
            button.setProperty("textOnlyIcon", True)
            button.setToolTip(
                f"Filtrar recursos: {CONCEPT_TYPES[kind]}. "
                "Pulsa de nuevo para mostrar todos."
            )
            button.clicked.connect(
                lambda checked=False, selected=kind:
                    self.toggle_budget_resource_filter(selected)
            )
            self.budget_filter_buttons[kind] = button
            heading.addWidget(button)
        layout.addLayout(heading)
        self.budget_level_bar = QWidget()
        level_layout = QHBoxLayout(self.budget_level_bar)
        level_layout.setContentsMargins(0, 0, 0, 0)
        self.budget_level_back = QToolButton()
        self.budget_level_back.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack)
        )
        self.budget_level_back.setAccessibleName("Volver al nivel anterior")
        self.budget_level_back.setToolTip("Volver al nivel anterior")
        self.budget_level_back.clicked.connect(self._budget_level_up)
        level_layout.addWidget(self.budget_level_back)
        self.budget_level_label = _PanelTitle("Capítulos")
        level_layout.addWidget(self.budget_level_label, 1)
        self.budget_level_bar.hide()
        layout.addWidget(self.budget_level_bar)
        self.budget_search = QLineEdit()
        self.budget_search.setPlaceholderText("Filtrar presupuesto por código o texto…")
        self.budget_search.textChanged.connect(self.refresh_budget_tree)
        layout.addWidget(self.budget_search)
        self.budget_tree = QTreeWidget()
        self.budget_tree.setObjectName("budgetTree")
        self.budget_tree.setColumnCount(5)
        self.budget_tree.setHeaderLabels(("Código", "Tipo", "Texto", "Medición", "Importe"))
        self.budget_tree.setAlternatingRowColors(True)
        self.budget_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.budget_tree.setExpandsOnDoubleClick(False)
        self.budget_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.budget_tree.setItemDelegate(_BudgetTextDelegate(self))
        self.budget_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.budget_tree.customContextMenuRequested.connect(self._budget_context_menu)
        self.budget_tree.itemSelectionChanged.connect(self.on_budget_selection)
        self.budget_tree.itemDoubleClicked.connect(self._budget_item_double_clicked)
        header = self.budget_tree.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.resizeSection(2, 360)
        layout.addWidget(self.budget_tree, 3)
        details = QTabWidget()
        details.addTab(self._build_measurements_panel(), "Mediciones")
        details.addTab(self._build_components_panel(), "Descomposición")
        self.description = QPlainTextEdit()
        self.description.textChanged.connect(self.on_description_changed)
        details.addTab(self.description, "Descripción")
        layout.addWidget(details, 2)
        return panel

    def _build_measurements_panel(self) -> QWidget:
        """Crea la tabla editable de mediciones de la partida."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.measurement_table = QTableWidget(0, 7)
        self.measurement_table.setHorizontalHeaderLabels(
            ("Comentario", "Uds", "Largo", "Ancho", "Alto", "K", "Parcial")
        )
        self.measurement_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.measurement_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.measurement_table.doubleClicked.connect(self.edit_measurement)
        layout.addWidget(self.measurement_table)
        actions = QHBoxLayout()
        self._measurement_edit_buttons = [
            QPushButton("Añadir", clicked=self.add_measurement),
            QPushButton("Editar", clicked=self.edit_measurement),
            QPushButton("Eliminar", clicked=self.delete_measurement),
        ]
        for button in self._measurement_edit_buttons:
            actions.addWidget(button)
        self.measurement_total = QLabel("Sin partida seleccionada.")
        actions.addStretch()
        actions.addWidget(self.measurement_total)
        layout.addLayout(actions)
        return panel

    def _build_components_panel(self) -> QWidget:
        """Crea la tabla y los controles de los componentes de la partida."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.component_table = QTableWidget(0, 5)
        self.component_table.setHorizontalHeaderLabels(
            ("Código", "Descripción", "Cantidad", "Precio", "Importe")
        )
        self.component_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.component_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.component_table.doubleClicked.connect(self.edit_component)
        layout.addWidget(self.component_table)
        self._component_edit_button = QPushButton("Editar", clicked=self.edit_component)
        layout.addWidget(self._component_edit_button)
        return panel

    def _build_reference_panel(self) -> QWidget:
        """Crea el buscador y árbol de bases de referencia."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        heading = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        caption = QLabel("Base de referencia")
        caption.setObjectName("referenceCaption")
        titles.addWidget(caption)
        self.reference_heading = _PanelTitle("Sin cargar")
        titles.addWidget(self.reference_heading)
        heading.addLayout(titles, 1)
        self.reference_detach_button = QToolButton()
        self.reference_detach_button.setObjectName("referenceWindowToggle")
        self.reference_detach_button.setIcon(reference_window_icon(self.reference_detach_button, False))
        self.reference_detach_button.setIconSize(QSize(22, 22))
        self.reference_detach_button.setAccessibleName("Separar base de referencia")
        self.reference_detach_button.setToolTip("Abrir la base de referencia en otra ventana.")
        self.reference_detach_button.clicked.connect(self._toggle_reference_window)
        heading.addWidget(self.reference_detach_button)
        self.reference_level_button = QToolButton()
        self.reference_level_button.setObjectName("referenceLevelMode")
        self.reference_level_button.setCheckable(True)
        self.reference_level_button.setIcon(budget_tree_icon(self.reference_level_button))
        self.reference_level_button.setIconSize(QSize(22, 22))
        self.reference_level_button.setAccessibleName("Navegación por niveles de referencia")
        self.reference_level_button.setToolTip(
            "Alternar entre estructura completa y navegación por niveles."
        )
        self.reference_level_button.toggled.connect(self._set_reference_level_mode)
        heading.addWidget(self.reference_level_button)
        for kind in ("2", "1", "3"):
            button = QPushButton(CONCEPT_TYPES[kind].split()[0])
            button.setCheckable(True)
            button.setProperty("textOnlyIcon", True)
            button.setToolTip(
                f"Filtrar recursos: {CONCEPT_TYPES[kind]}. "
                "Pulsa de nuevo para mostrar todos."
            )
            button.clicked.connect(
                lambda checked=False, selected=kind:
                    self.toggle_reference_resource_filter(selected)
            )
            self.reference_filter_buttons[kind] = button
            heading.addWidget(button)
        layout.addLayout(heading)
        self.reference_level_bar = QWidget()
        level_layout = QHBoxLayout(self.reference_level_bar)
        level_layout.setContentsMargins(0, 0, 0, 0)
        self.reference_level_back = QToolButton()
        self.reference_level_back.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack)
        )
        self.reference_level_back.setAccessibleName("Volver al nivel anterior de referencia")
        self.reference_level_back.setToolTip("Volver al nivel anterior")
        self.reference_level_back.clicked.connect(self._reference_level_up)
        level_layout.addWidget(self.reference_level_back)
        self.reference_level_label = _PanelTitle("Bases de referencia")
        level_layout.addWidget(self.reference_level_label, 1)
        self.reference_level_bar.hide()
        layout.addWidget(self.reference_level_bar)
        self.reference_search = QLineEdit()
        self.reference_search.setPlaceholderText("Buscar código o texto en las bases…")
        self.reference_search.textChanged.connect(self.refresh_reference_tree)
        layout.addWidget(self.reference_search)
        self.reference_tree = QTreeWidget()
        self.reference_tree.setObjectName("referenceTree")
        self.reference_tree.setColumnCount(5)
        self.reference_tree.setHeaderLabels(("Código / texto", "Ud", "Rendimiento", "Precio", "Base"))
        self.reference_tree.setAlternatingRowColors(True)
        self.reference_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.reference_tree.setExpandsOnDoubleClick(False)
        self.reference_tree.itemDoubleClicked.connect(self._reference_item_double_clicked)
        self.reference_tree.itemExpanded.connect(self._expand_reference_branch)
        header = self.reference_tree.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.resizeSection(0, 360)
        header.resizeSection(1, 70)
        header.resizeSection(2, 110)
        header.resizeSection(3, 100)
        header.resizeSection(4, 120)
        layout.addWidget(self.reference_tree, 3)
        self.reference_details = QPlainTextEdit()
        self.reference_details.setAccessibleName("Detalles de la referencia")
        self.reference_details.setPlaceholderText("Selecciona una fila para ver sus detalles.")
        self.reference_details.setReadOnly(True)
        self.reference_details.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.reference_details, 1)
        self.reference_tree.itemSelectionChanged.connect(self.on_reference_selection)
        return panel

    def _action(self, text: str, slot, shortcut: str = "") -> QAction:
        """Crea una acción asociada a un método y a un atajo opcional."""
        action = QAction(self)
        action.setText(text)
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(shortcut)
        return action

    def closeEvent(self, event: QCloseEvent) -> None:
        """Protege los cambios pendientes antes de cerrar la aplicación."""
        if (
            not self._confirm_project_change()
            or not self._dismiss_project_windows()
        ):
            event.ignore()
            return
        self._reference_window.close()
        self._stop_collaboration()
        event.accept()

    def _set_status(self, text: str) -> None:
        """Muestra una operación terminada en la barra de estado."""
        self.status_bar.showMessage(text, 8000)

    def _project_title(self) -> str:
        """Obtiene el título explícito o lo deduce del BC3."""
        return project_title_for(self)

    def _chapter_title(self, chapter: str) -> str:
        """Obtiene el nombre visible de un capítulo."""
        return chapter_title_for(self, chapter)

    def _reference_base_for(self, item: ProjectItem) -> Bc3Dataset | None:
        """Localiza la base asociada a una partida."""
        return reference_base_for(self, item)

    def _component_dataset(self, item: ProjectItem) -> Bc3Dataset | None:
        """Selecciona el conjunto de conceptos de una partida."""
        return component_dataset_for(self, item)

    def _budget_concept_type(self, item: ProjectItem, component_code: str | None = None) -> str:
        """Determina el tipo visible de una partida o recurso."""
        return budget_concept_type(self, item, component_code)

    def _report_components(self, item: ProjectItem) -> list[tuple[Concept, float, float]]:
        """Obtiene los componentes con los precios efectivos."""
        return report_components(self, item)

    def _format_currency(self, value: float) -> str:
        """Formatea un importe con la moneda activa."""
        return format_currency(
            value, self.report_settings.currency, self.report_settings.custom_currency
        )

    def _currency_label(self) -> str:
        """Devuelve la divisa activa."""
        return currency_label(
            self.report_settings.currency, self.report_settings.custom_currency
        )

    def _ensure_chapter(self, chapter: str) -> None:
        """Añade un capítulo a la lista si todavía no existe."""
        if chapter and chapter not in self.chapter_order:
            self.chapter_order.append(chapter)

    def _capture_project_state(self) -> dict:
        """Copia únicamente los datos persistentes para el historial."""
        return deepcopy({
            "items": self.budget_items,
            "order": self.chapter_order,
            "titles": self.chapter_titles,
            "chapter_ids": self.chapter_ids,
            "subchapters": self.subchapters,
            "planning": self.planning_state,
            "invoicing": self.invoicing_state,
            "rcds": self.rcd_state,
            "safety_health": self.safety_health_state,
            "pptp": self.pptp_state,
            "price_justification": self.price_justification_state,
            "quality_assurance": self.quality_assurance_state,
            "settings": self.report_settings,
            "title": self.project_title,
        })

    def _reset_history(self, saved: bool = True) -> None:
        """Reinicia el historial después de abrir o guardar un proyecto."""
        self._undo_history = []
        self._history_state = self._capture_project_state()
        self._saved_state = self._history_state if saved else None
        self.is_dirty = not saved
        self._update_actions()

    def _mark_dirty(self) -> None:
        """Registra una edición real y actualiza el estado de guardado."""
        state = self._capture_project_state()
        if state != self._history_state:
            self._undo_history.append(self._history_state)
            del self._undo_history[:-50]
            self._history_state = state
        self.is_dirty = state != self._saved_state
        self._update_actions()

    def _update_actions(self) -> None:
        """Actualiza los indicadores de guardado y deshacer."""
        if hasattr(self, "undo_action"):
            self.undo_action.setEnabled(bool(self._undo_history))
        title = f"{self._project_title()} *" if self.is_dirty else self._project_title()
        if self.certification_read_only:
            title += " — Certificación (solo lectura)"
        self.project_heading.set_title(title)
        self.setWindowTitle(f"{title} — {APPLICATION_NAME}")

    def undo_last_action(self) -> None:
        """Restaura el último estado persistente editado."""
        if not self._undo_history:
            self._set_status("No hay acciones que deshacer.")
            return
        state = deepcopy(self._undo_history.pop())
        self.budget_items = state["items"]
        self.chapter_order = state["order"]
        self.chapter_titles = state["titles"]
        self.chapter_ids = state.get("chapter_ids", {})
        self.subchapters = state.get("subchapters", {})
        self.planning_state = state["planning"]
        self.invoicing_state = state["invoicing"]
        self.rcd_state = state["rcds"]
        self.safety_health_state = state["safety_health"]
        self.pptp_state = state["pptp"]
        self.price_justification_state = state["price_justification"]
        self.quality_assurance_state = state["quality_assurance"]
        self.report_settings = state["settings"]
        self.project_title = state["title"]
        self._history_state = state
        self.is_dirty = state != self._saved_state
        self.selected_budget_index = None
        self.selected_chapter = None
        self.refresh_budget_tree()
        self._show_item_details(None)
        self._update_actions()
        self._set_status("Última acción deshecha.")

    def new_project(self) -> None:
        """Crea un presupuesto vacío tras solicitar un nombre."""
        from PySide6.QtWidgets import QInputDialog

        title, accepted = QInputDialog.getText(
            self, "Nuevo proyecto", "Nombre del proyecto:", text="Nuevo proyecto"
        )
        if not accepted or not self._confirm_project_change():
            return
        if not self._dismiss_project_windows():
            return
        self._set_certification_read_only(False)
        self.budget_dataset = None
        self.budget_items = []
        self.chapter_order = []
        self.chapter_titles = {}
        self.chapter_ids = {}
        self.subchapters = {}
        self.project_title = title.strip() or "Nuevo proyecto"
        self.project_path = None
        self._stop_collaboration()
        self.source_budget_path = None
        self.planning_state = self.invoicing_state = self.rcd_state = {}
        self.safety_health_state = self.pptp_state = self.price_justification_state = {}
        self.quality_assurance_state = {}
        self.report_settings = ReportSettings.from_dict(self.default_report_settings.to_dict())
        self.refresh_budget_tree()
        self._show_item_details(None)
        self._reset_history()
        self._set_status("Nuevo proyecto vacío creado.")

    def import_budget(self) -> None:
        """Importa un BC3 y crea su JSON asociado."""
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getOpenFileName(
                self, "Selecciona un presupuesto BC3", "", "BC3 (*.bc3)"
            )
        if path and self._confirm_project_change():
            self._load_budget_file(Path(path))

    def dragEnterEvent(self, event) -> None:
        """Acepta arrastres solo cuando contienen una ruta compatible."""
        mime = event.mimeData()
        if mime.hasUrls():
            urls = mime.urls()
            if len(urls) == 1:
                path = Path(urls[0].toLocalFile())
                if path.is_dir() or path.suffix.casefold() in {".bc3", ".json"}:
                    event.acceptProposedAction()
                    overlay = getattr(self, "_project_drop_overlay", None)
                    if overlay is not None:
                        self._position_drop_overlay()
                        overlay.show()
                    return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        """Oculta la indicación al salir de la ventana con el arrastre."""
        overlay = getattr(self, "_project_drop_overlay", None)
        if overlay is not None:
            overlay.hide()
        event.accept()

    def dropEvent(self, event) -> None:
        """Carga por arrastre el BC3, JSON o carpeta colaborativa soltada."""
        overlay = getattr(self, "_project_drop_overlay", None)
        if overlay is not None:
            overlay.hide()
        mime = event.mimeData()
        if not mime.hasUrls() or len(mime.urls()) != 1:
            event.ignore()
            return
        path = Path(mime.urls()[0].toLocalFile())
        if not path.is_file() and not path.is_dir():
            QMessageBox.warning(self, "Archivo no encontrado", "La ruta arrastrada no existe.")
            event.ignore()
            return
        suffix = path.suffix.casefold()
        if path.is_dir():
            if not self._confirm_project_change():
                event.ignore()
                return
            loaded = self._load_collaborative_project(path)
        elif suffix == ".bc3":
            if not self._confirm_project_change():
                event.ignore()
                return
            loaded = True
            self._load_budget_file(path)
        elif suffix == ".json":
            if not self._confirm_project_change():
                event.ignore()
                return
            loaded = self._load_project_file(path)
        else:
            QMessageBox.warning(
                self,
                "Formato no compatible",
                "Arrastra un presupuesto .bc3, un proyecto .json o una carpeta colaborativa.",
            )
            event.ignore()
            return
        event.acceptProposedAction() if loaded else event.ignore()

    def _load_budget_file(self, path: Path) -> None:
        """Carga un BC3 o reabre el JSON asociado si ya existe."""
        try:
            dataset = Bc3Dataset(path)
            if dataset.information_type == "3":
                self._open_certification_view(dataset)
                return
            legacy_path = path.with_suffix(".json")
            collaborative_path = path.with_suffix("")
            if project_directory(collaborative_path):
                if self._load_collaborative_project(collaborative_path):
                    return
            elif legacy_path.is_file():
                if self._load_project_file(legacy_path, dataset, path):
                    return
            if not self._dismiss_project_windows():
                return
            self._set_certification_read_only(False)
            self.budget_dataset = dataset
            self.source_budget_path = path
            self.budget_items = dataset.to_project_items()
            self.chapter_order = list(dict.fromkeys(item.chapter for item in self.budget_items))
            self.chapter_ids = {}
            self.subchapters = {}
            self.chapter_titles = {
                code: concept.summary
                for code, concept in dataset.concepts.items()
                if is_chapter_code(code) and not code.endswith("##")
            }
            self.project_title = path.stem
            self.project_path = collaborative_path
            self.report_settings = ReportSettings.from_dict(self.default_report_settings.to_dict())
            for item in self.budget_items:
                item.set_indirect_costs(self.report_settings.indirect_costs)
            self.refresh_budget_tree()
            self._show_item_details(None)
            self._reset_history(saved=False)
            if not self._write_collaborative_project(collaborative_path):
                return
            self._set_status(f"Presupuesto cargado: {path.name}")
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "No se pudo cargar el presupuesto", str(exc))

    def _set_certification_read_only(self, enabled: bool) -> None:
        """Activa una vista sin controles capaces de modificar el proyecto."""
        self.certification_read_only = enabled
        self._budget_toolbar.setEnabled(not enabled)
        self._tools_menu.setEnabled(not enabled)
        self._tracking_menu.setEnabled(not enabled)
        self._utilities_menu.setEnabled(not enabled)
        self._reports_menu.setEnabled(not enabled)
        self._collaboration_menu.setEnabled(not enabled)
        if hasattr(self, "_bim_menu"):
            self._bim_menu.setEnabled(not enabled)
        for action in (self._file_save_action, self._file_save_as_action, self._file_settings_action):
            action.setEnabled(not enabled)
        self._export_menu.setEnabled(not enabled)
        self.description.setReadOnly(enabled)
        for button in self._measurement_edit_buttons:
            button.setEnabled(not enabled)
        self._component_edit_button.setEnabled(not enabled)

    def _open_certification_view(self, dataset: Bc3Dataset) -> bool:
        """Muestra un BC3 de certificación sin crear un proyecto editable."""
        items = dataset.to_project_items()
        for item in items:
            item.round_import_total = True
        if not self._dismiss_project_windows():
            return False
        self._stop_collaboration()
        self._set_certification_read_only(True)
        self.budget_dataset = dataset
        self.budget_items = items
        self.chapter_order = list(dict.fromkeys(item.chapter for item in items))
        self.chapter_titles = {
            code: concept.summary for code, concept in dataset.concepts.items()
            if is_chapter_code(code) and not code.endswith("##")
        }
        self.chapter_ids = {}
        self.subchapters = {}
        self.project_path = None
        self.source_budget_path = None
        details = f"n.º {dataset.certification_number or '?'}"
        if dataset.certification_date:
            details += f" · fecha {dataset.certification_date}"
        self.project_title = f"{dataset.path.stem} — Certificación {details}"
        self.planning_state = self.invoicing_state = self.rcd_state = {}
        self.safety_health_state = self.pptp_state = self.price_justification_state = {}
        self.quality_assurance_state = {}
        self.selected_budget_index = None
        self.selected_chapter = None
        self.refresh_budget_tree()
        self._show_item_details(None)
        self._reset_history()
        self._set_status("Certificación a origen en solo lectura; no es un presupuesto.")
        return True

    def load_references(self) -> None:
        """Selecciona y carga una o varias bases BC3 de referencia."""
        with native_dialogs_on_windows():
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Selecciona bases de precios BC3", "", "BC3 (*.bc3)"
            )
        for name in paths:
            self._load_reference_file(Path(name))

    def remove_reference_bases(self) -> None:
        """Permite retirar una o varias bases abiertas."""
        if not self.reference_bases:
            QMessageBox.information(
                self, "Sin bases", "No hay bases de referencia cargadas."
            )
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Quitar base de referencia")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Selecciona las bases a quitar:"))
        list_widget = QListWidget()
        list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        list_widget.addItems(base.path.name for base in self.reference_bases)
        layout.addWidget(list_widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        removed = {list_widget.row(item) for item in list_widget.selectedItems()}
        if not removed:
            return
        self.reference_bases = [
            base
            for index, base in enumerate(self.reference_bases)
            if index not in removed
        ]
        self._cached_reference_paths.intersection_update(
            base.path for base in self.reference_bases
        )
        self._reference_order = [
            path for path in self._reference_order
            if any(base.path == path for base in self.reference_bases)
            or path in self._reference_loads
        ]
        self.refresh_reference_tree()
        self._set_status(f"Quitadas {len(removed)} base(s) de referencia.")

    def _load_reference_file(self, path: Path) -> None:
        """Inicia la lectura de la base y de su copia local en segundo plano."""
        path = Path(os.path.abspath(path))
        for base in self.reference_bases:
            if base.path not in self._reference_order:
                self._reference_order.append(base.path)
        if path not in self._reference_order:
            self._reference_order.append(path)
        self._start_reference_load(path, cached_only=False)

    def _start_reference_load(self, path: Path, *, cached_only: bool) -> None:
        """Evita solicitudes duplicadas mientras se carga una referencia."""
        if path in self._reference_loads:
            self._set_status(f"Ya se está cargando la base {path.name}.")
            return
        worker = _ReferenceLoad(path, self.reference_cache_root, cached_only)
        self._reference_loads[path] = worker
        worker.signals.loaded.connect(self._reference_loaded, Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._reference_failed, Qt.ConnectionType.QueuedConnection)
        self._set_status(f"Cargando base de referencia: {path.name}…")
        QThreadPool.globalInstance().start(worker)

    @Slot(object, object, bool)
    def _reference_loaded(self, path: Path, dataset: Bc3Dataset, cached: bool) -> None:
        """Incorpora la base validada en el hilo de interfaz."""
        self._reference_loads.pop(path, None)
        for index, base in enumerate(self.reference_bases):
            if os.path.normcase(os.path.abspath(base.path)) == os.path.normcase(str(path)):
                self.reference_bases[index] = dataset
                break
        else:
            self.reference_bases.append(dataset)
        order = {value: index for index, value in enumerate(self._reference_order)}
        self.reference_bases.sort(key=lambda base: order.get(base.path, len(order)))
        if cached:
            self._cached_reference_paths.add(path)
        else:
            self._cached_reference_paths.discard(path)
        self.recent_reference_bases = [path] + [
            value for value in self.recent_reference_bases if value != path
        ][:2]
        self._write_recent_paths(self.recent_reference_bases_path, self.recent_reference_bases)
        self._refresh_recent_reference_menu()
        self.refresh_reference_tree()
        if cached:
            self._set_status(f"BCCA cargada desde copia local; puede estar desactualizada: {path.name}")
        else:
            self._set_status(f"BCCA cargada: {path.name}")

    @Slot(object, str, bool, bool)
    def _reference_failed(
        self, path: Path, error: str, cached_only: bool, cache_available: bool
    ) -> None:
        """Ofrece explícitamente la última copia si falla el origen."""
        self._reference_loads.pop(path, None)
        if not cached_only and cache_available:
            answer = QMessageBox.question(
                self, "No se pudo cargar la base",
                f"{error}\n\n¿Abrir la última copia local? Puede estar desactualizada.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._start_reference_load(path, cached_only=True)
            elif not any(base.path == path for base in self.reference_bases):
                self._reference_order.remove(path)
            return
        if not any(base.path == path for base in self.reference_bases):
            self._reference_order.remove(path)
        QMessageBox.critical(self, "No se pudo cargar la base", error)

    def refresh_reference_tree(self) -> None:
        """Reconstruye el árbol de referencia respetando el filtro actual."""
        self._reference_chapters_with_work = {
            base: chapters for base, chapters in self._reference_chapters_with_work.items()
            if base in self.reference_bases
        }
        self.selected_reference = None
        self.reference_details.clear()
        blocker = QSignalBlocker(self.reference_tree)
        self.reference_tree.clear()
        del blocker
        term = self.reference_search.text().strip().lower()
        if self.reference_resource_filter:
            self._refresh_reference_resources(term)
            if self._reference_level_mode:
                self.reference_level_label.set_title(
                    "Filtro de recursos · desactívalo para navegar por niveles"
                )
                self.reference_level_back.setEnabled(False)
            return
        if self._reference_level_mode:
            self._refresh_reference_level(term)
            return
        grouped = len(self.reference_bases) > 1
        for base_index, base in enumerate(self.reference_bases):
            parent: QTreeWidgetItem = self.reference_tree.invisibleRootItem()
            if grouped:
                title = base.path.stem
                if base.path in self._cached_reference_paths:
                    title += " (copia local)"
                parent = QTreeWidgetItem([title, "", "", "", base.path.name])
                parent.setData(0, REFERENCE_GROUP, str(base.path))
                self.reference_tree.addTopLevelItem(parent)
                parent.setExpanded(True)
            if term:
                codes = [
                    code
                    for code, concept in base.concepts.items()
                    if concept.ctype == "0"
                    and not is_chapter_code(code)
                    and term in f"{code} {concept.summary}".lower()
                ][:500]
                for code in codes:
                    self._reference_item(parent, base_index, code, None)
                continue
            for code in base.root_codes:
                self._insert_reference_branch(parent, base_index, base, code)
        label = ", ".join(
            base.path.stem + (" (copia local)" if base.path in self._cached_reference_paths else "")
            for base in self.reference_bases
        ) or "Sin cargar"
        self.reference_heading.set_title(label)

    def _set_reference_level_mode(self, enabled: bool) -> None:
        """Alterna entre el árbol completo y la navegación por niveles."""
        if enabled:
            self._reference_full_expansion.clear()
            iterator = QTreeWidgetItemIterator(self.reference_tree)
            while iterator.value():
                row = iterator.value()
                key = self._reference_row_key(row)
                if key and row.isExpanded():
                    self._reference_full_expansion.add(key)
                iterator += 1
        self._reference_level_mode = enabled
        self._reference_level_path.clear()
        self.reference_level_bar.setVisible(enabled)
        self.reference_tree.setRootIsDecorated(not enabled)
        self.reference_tree.setItemsExpandable(not enabled)
        self.refresh_reference_tree()
        if not enabled:
            iterator = QTreeWidgetItemIterator(self.reference_tree)
            while iterator.value():
                row = iterator.value()
                if self._reference_row_key(row) in self._reference_full_expansion:
                    row.setExpanded(True)
                iterator += 1

    def _reference_row_key(self, row: QTreeWidgetItem) -> tuple[tuple[Path, str], ...]:
        """Identifica una rama por su base y la secuencia de códigos."""
        parts = []
        current = row
        while current is not None:
            data = current.data(0, ROW_DATA)
            if current.data(0, ROW_KIND) == "reference" and data:
                base_index, code = data
                if 0 <= base_index < len(self.reference_bases):
                    parts.append((self.reference_bases[base_index].path, code))
            current = current.parent()
        return tuple(reversed(parts))

    def _reference_level_up(self) -> None:
        """Vuelve al nivel anterior de la base seleccionada."""
        if self._reference_level_path and not self.reference_resource_filter:
            self._reference_level_path.pop()
            self.refresh_reference_tree()

    def _reference_item_double_clicked(self, row: QTreeWidgetItem, _column: int) -> None:
        """Despliega ramas o navega por niveles sin copiar capítulos."""
        if self.reference_resource_filter:
            return
        group = row.data(0, REFERENCE_GROUP)
        data = row.data(0, ROW_DATA)
        if self._reference_level_mode:
            if group:
                self._reference_level_path.append((Path(group), None))
            elif data:
                if self._reference_level_path:
                    parent_code = self._reference_level_path[-1][1]
                    if parent_code is not None and not is_chapter_code(parent_code):
                        return
                base_index, code = data
                base = self.reference_bases[base_index]
                concept = base.concepts.get(code)
                if not is_chapter_code(code) and (concept is None or concept.ctype != "0"):
                    return
                self._reference_level_path.append((base.path, code))
            else:
                return
            self.refresh_reference_tree()
        elif group or (data and is_chapter_code(data[1])):
            row.setExpanded(not row.isExpanded())
        elif data:
            self.add_selected_reference()

    def _refresh_reference_level(self, term: str) -> None:
        """Muestra un nivel de referencia sin construir el árbol completo."""
        labels = ["Bases de referencia"]
        parent_code = None
        base_index = None
        valid_path: list[tuple[Path, str | None]] = []
        for path, code in self._reference_level_path:
            index = next(
                (i for i, base in enumerate(self.reference_bases) if base.path == path),
                None,
            )
            if index is None or (base_index is not None and index != base_index):
                break
            base = self.reference_bases[index]
            if code is None:
                if valid_path:
                    break
                labels.append(base.path.stem)
            else:
                if parent_code is None:
                    children = base.root_codes
                elif is_chapter_code(parent_code):
                    children = base.get_children(parent_code)
                else:
                    concept = base.concepts.get(parent_code)
                    children = [child for child, _ in concept.children] if concept else []
                if code not in children:
                    break
                concept = base.concepts.get(code, Concept(code))
                labels.append(f"{code} · {concept.summary}".strip(" ·"))
                parent_code = code
            base_index = index
            valid_path.append((path, code))
        self._reference_level_path = valid_path
        self.reference_level_label.set_title(" / ".join(labels))
        self.reference_level_back.setEnabled(bool(valid_path))
        if base_index is None and len(self.reference_bases) > 1:
            for base in self.reference_bases:
                title = base.path.stem
                if base.path in self._cached_reference_paths:
                    title += " (copia local)"
                if term and term not in title.lower():
                    matches = self._reference_matching_ancestors(base, term)
                    if not any(code in matches for code in base.root_codes):
                        continue
                row = QTreeWidgetItem(self.reference_tree, [title, "", "", "", base.path.name])
                row.setData(0, REFERENCE_GROUP, str(base.path))
            self.reference_heading.set_title(", ".join(
                base.path.stem + (
                    " (copia local)" if base.path in self._cached_reference_paths else ""
                ) for base in self.reference_bases
            ))
            return
        if base_index is None:
            if not self.reference_bases:
                self.reference_heading.set_title("Sin cargar")
                return
            base_index = 0
        base = self.reference_bases[base_index]
        self.reference_heading.set_title(
            base.path.stem + (" (copia local)" if base.path in self._cached_reference_paths else "")
        )
        if parent_code is None:
            children = [(code, None) for code in base.root_codes]
        elif is_chapter_code(parent_code):
            children = [
                (code, None) for code in base.get_children(parent_code)
                if is_chapter_code(code)
                or (code in base.concepts and base.concepts[code].ctype == "0")
            ]
        else:
            concept = base.concepts.get(parent_code)
            children = list(concept.children) if concept else []
        matches = self._reference_matching_ancestors(base, term) if term else set()
        ancestor_matches = bool(term) and any(term in label.lower() for label in labels[1:])
        parent = self.reference_tree.invisibleRootItem()
        for code, quantity in children:
            if term and not ancestor_matches and code not in matches:
                continue
            self._reference_item(
                parent, base_index, code, quantity,
                subchapter=bool(parent_code and is_chapter_code(parent_code)),
            )

    @staticmethod
    def _reference_matching_ancestors(base: Bc3Dataset, term: str) -> set[str]:
        """Busca coincidencias y sus ascendientes sin recorrer ciclos."""
        parents: dict[str, set[str]] = {}
        matched: set[str] = set()
        for code, concept in base.concepts.items():
            if term in f"{code} {concept.summary} {concept.text}".lower():
                matched.add(code)
            children = (
                base.get_children(code) if is_chapter_code(code)
                else [child for child, _ in concept.children]
            )
            for child in children:
                parents.setdefault(child, set()).add(code)
        pending = list(matched)
        while pending:
            for parent in parents.get(pending.pop(), ()):
                if parent not in matched:
                    matched.add(parent)
                    pending.append(parent)
        return matched

    def _refresh_reference_resources(self, term: str) -> None:
        """Muestra usos de un tipo de recurso con capítulo y unidad de obra."""
        count = 0
        for base_index, base in enumerate(self.reference_bases):
            reached: set[str] = set()

            def visit(
                code: str,
                chapter: str = "",
                work_item: str = "",
                quantity: float | None = None,
                path: tuple[str, ...] = (),
                inherited_match: bool = False,
            ):
                """Recorre cada uso sin seguir ciclos."""
                nonlocal count
                if code in path or code not in base.concepts or count >= 500:
                    return
                reached.add(code)
                concept = base.concepts[code]
                matches = inherited_match or not term or term in (
                    f"{code} {concept.summary} {concept.text}".lower()
                )
                if is_chapter_code(code):
                    chapter = (
                        f"{format_chapter_code(code)} · {concept.summary}"
                    )
                elif concept.ctype == "0" and not work_item:
                    work_item = f"{code} · {concept.summary}"
                if (
                    concept.ctype == self.reference_resource_filter
                    and not is_chapter_code(code)
                    and matches
                ):
                    parent = self.reference_tree.invisibleRootItem()
                    label = " · ".join(
                        value
                        for value in (
                            chapter, work_item, f"{code} · {concept.summary}"
                        )
                        if value
                    )
                    self._reference_item(
                        parent, base_index, code, quantity, label=label
                    )
                    count += 1
                    if count == 500:
                        self._set_status(
                            "Se muestran los primeros 500 recursos. Acota la búsqueda."
                        )
                for child, child_quantity in concept.children:
                    visit(
                        child,
                        chapter,
                        work_item,
                        child_quantity,
                        (*path, code),
                        matches,
                    )

            referenced = {
                child
                for concept in base.concepts.values()
                for child, _quantity in concept.children
            }
            roots = [code for code in base.concepts if code not in referenced]
            for root in (*base.root_codes, *roots, *base.concepts):
                if root not in reached:
                    visit(root)
        self.reference_heading.set_title(
            CONCEPT_TYPES[self.reference_resource_filter]
        )

    def toggle_reference_resource_filter(self, kind: str) -> None:
        """Alterna el filtro exclusivo de naturaleza de las bases."""
        self.reference_resource_filter = (
            "" if self.reference_resource_filter == kind else kind
        )
        for code, button in self.reference_filter_buttons.items():
            button.setChecked(code == self.reference_resource_filter)
        self.refresh_reference_tree()

    def _insert_reference_branch(
        self, parent: QTreeWidgetItem, base_index: int, base: Bc3Dataset, code: str
    ) -> QTreeWidgetItem:
        """Inserta un concepto y prepara sus descendientes para desplegarlos."""
        item = self._reference_item(
            parent, base_index, code, None,
            subchapter=parent.data(0, ROW_KIND) == "reference",
        )
        if is_chapter_code(code) and any(
            is_chapter_code(child)
            or (child in base.concepts and base.concepts[child].ctype == "0")
            for child in base.get_children(code)
        ):
            item.setData(0, REFERENCE_PENDING, True)
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _expand_reference_branch(self, item: QTreeWidgetItem) -> None:
        """Carga una única vez los hijos visibles de un capítulo de referencia."""
        if not item.data(0, REFERENCE_PENDING):
            return
        base_index, code = item.data(0, ROW_DATA)
        base = self.reference_bases[base_index]
        item.setData(0, REFERENCE_PENDING, False)
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
        for child in base.get_children(code):
            if is_chapter_code(child):
                self._insert_reference_branch(item, base_index, base, child)
            else:
                concept = base.concepts.get(child)
                if concept and concept.ctype == "0":
                    self._reference_item(item, base_index, child, None)

    def _chapters_with_work(self, base: Bc3Dataset) -> set[str]:
        """Localiza capítulos con partidas propias o descendientes, incluso con ciclos."""
        if base not in self._reference_chapters_with_work:
            parents: dict[str, set[str]] = {}
            chapters: set[str] = set()
            for chapter, children in base.chapter_children.items():
                if not is_chapter_code(chapter):
                    continue
                for child in children:
                    if is_chapter_code(child):
                        parents.setdefault(child, set()).add(chapter)
                    elif child in base.concepts and base.concepts[child].ctype == "0":
                        chapters.add(chapter)
            pending = list(chapters)
            while pending:
                for parent in parents.get(pending.pop(), ()):
                    if parent not in chapters:
                        chapters.add(parent)
                        pending.append(parent)
            self._reference_chapters_with_work[base] = chapters
        return self._reference_chapters_with_work[base]

    def _reference_item(
        self,
        parent: QTreeWidgetItem,
        base_index: int,
        code: str,
        quantity: float | None,
        *,
        label: str | None = None,
        subchapter: bool = False,
    ) -> QTreeWidgetItem:
        """Crea una fila de referencia con sus metadatos de selección."""
        concept = self.reference_bases[base_index].concepts.get(code, Concept(code))
        item = QTreeWidgetItem(parent)
        item.setText(
            0, label or f"{code} · {concept.summary}".strip(" ·")
        )
        item.setText(1, fmt_number(quantity, 4) + f" {concept.unit}".strip() if quantity is not None else concept.unit)
        item.setText(2, fmt_number(self.reference_bases[base_index].calculate_rendimiento(code), 4)
                     if concept.ctype == "0" else "")
        item.setText(3, fmt_number(concept.price))
        item.setText(4, self.reference_bases[base_index].path.stem)
        item.setData(0, ROW_KIND, "reference")
        item.setData(0, ROW_DATA, (base_index, code))
        if (
            subchapter and is_chapter_code(code)
            and code not in self._chapters_with_work(self.reference_bases[base_index])
        ):
            for column in range(self.reference_tree.columnCount()):
                item.setBackground(column, QColor("#ffe3e3"))
                item.setForeground(column, QColor("#4c2020"))
            item.setToolTip(0, "Subcapítulo sin unidades de obra.")
        if parent is self.reference_tree.invisibleRootItem():
            self.reference_tree.addTopLevelItem(item)
        return item

    def on_reference_selection(self) -> None:
        """Sincroniza la referencia seleccionada con el cuadro de detalles."""
        items = self.reference_tree.selectedItems()
        data = items[0].data(0, ROW_DATA) if items else None
        self.selected_reference = None
        if not data:
            self.reference_details.clear()
            return
        base_index, code = data
        base = self.reference_bases[base_index]
        concept = base.concepts.get(code)
        if concept is None:
            self.reference_details.clear()
            return
        self.selected_reference = (base_index, code)
        lines = [
            f"Base: {base.path.stem}",
            *(
                ["Origen: copia local; puede estar desactualizada."]
                if base.path in self._cached_reference_paths else []
            ),
            f"Código: {concept.code}",
            f"Unidad: {concept.unit or '-'}",
            f"Precio: {self._format_currency(concept.price)}",
            f"Rendimiento: {fmt_number(base.calculate_rendimiento(code), 4)} h",
            "",
            concept.text or concept.summary or "Sin texto descriptivo.",
        ]
        if concept.children:
            lines.extend(("", "Descomposición:"))
            for child_code, quantity in concept.children:
                child = base.concepts.get(child_code, Concept(child_code))
                amount = f"{fmt_number(quantity, 4)} {child.unit}".rstrip()
                lines.append(
                    f"  {child_code}: {child.summary or child_code} | "
                    f"{amount} × {self._format_currency(child.price)}"
                )
        self.reference_details.setPlainText("\n".join(lines))

    def add_selected_reference(self, _item=None, _column=None) -> None:
        """Añade al presupuesto la partida o capítulo de referencia seleccionado."""
        if self.certification_read_only:
            return
        if self.selected_reference is None:
            QMessageBox.information(self, "Sin selección", "Selecciona una partida o capítulo.")
            return
        base_index, code = self.selected_reference
        base = self.reference_bases[base_index]
        if is_chapter_code(code):
            self._add_reference_chapter(base, code)
        else:
            item = self._build_item_from_reference(base, code)
            if item is not None:
                selected = self.budget_tree.selectedItems()
                location = self._budget_row_location(selected[0]) if selected else None
                item.chapter, item.subchapter = location or ("", "")
                self._insert_item(item)
                self._mark_dirty()
                self._set_status(f"Añadida la partida {item.code}.")

    def _build_item_from_reference(self, base: Bc3Dataset, code: str) -> ProjectItem | None:
        """Construye una partida editable desde una unidad de obra BCCA."""
        concept = base.concepts.get(code)
        if concept is None or concept.ctype != "0" or is_chapter_code(code):
            QMessageBox.warning(self, "Selección no válida", "Selecciona una partida.")
            return None
        item = ProjectItem(
            code=code,
            chapter=base.find_parent_chapter(code),
            unit=concept.unit,
            summary=concept.summary,
            measurement=1.0,
            unit_price=concept.price,
            rendimiento=base.calculate_rendimiento(code),
            source="BCCA",
            concept_type=concept.ctype,
            reference_base=base.path.stem,
            text=concept.text,
            decomposition=list(concept.children),
            measurement_lines=[MeasurementLine(comment="Medición inicial", units=1.0)],
        )
        item.component_concepts = item.snapshot_component_concepts(base)
        return item

    def _add_reference_chapter(self, base: Bc3Dataset, code: str) -> None:
        """Añade todas las unidades de obra descendientes del capítulo."""
        added = 0
        seen: set[str] = set()

        def collect(chapter: str) -> None:
            """Recorre capítulos sin repetir códigos."""
            nonlocal added
            if chapter in seen:
                return
            seen.add(chapter)
            for child_code in base.get_children(chapter):
                if is_chapter_code(child_code):
                    collect(child_code)
                    continue
                item = self._build_item_from_reference(base, child_code)
                if item is not None:
                    concept = base.concepts.get(chapter)
                    if concept is not None:
                        self.chapter_titles.setdefault(chapter, concept.summary)
                    item.chapter = code
                    item.subchapter = "" if chapter == code else chapter
                    item.measurement = 1.0
                    self._insert_item(item)
                    added += 1

        collect(code)
        if added:
            self._ensure_chapter(code)
            self.chapter_titles.setdefault(code, base.concepts[code].summary)
            self.refresh_budget_tree()
            self._mark_dirty()
            self._set_status(f"Añadidas {added} partidas de {format_chapter_code(code)}.")

    def _set_budget_level_mode(self, enabled: bool) -> None:
        """Alterna entre la estructura completa y la navegación por niveles."""
        if enabled:
            self._remember_budget_tree_view()
        self._budget_level_mode = enabled
        self._budget_level_path.clear()
        self._budget_level_session = self.project_session
        self.budget_level_bar.setVisible(enabled)
        self.budget_expansion_action.setEnabled(not enabled)
        self.budget_tree.setRootIsDecorated(not enabled)
        self.budget_tree.setItemsExpandable(not enabled)
        self._clear_budget_selection()
        self.refresh_budget_tree()
        if not enabled:
            self._restore_budget_tree_view()

    def _budget_row_key(self, row: QTreeWidgetItem) -> tuple[str, ...] | None:
        """Identifica una fila sin depender del índice mutable de su partida."""
        kind = row.data(0, ROW_KIND)
        data = row.data(0, ROW_DATA)
        if kind == "chapter":
            return kind, str(data)
        if kind == "subchapter" and row.parent() is not None:
            return kind, str(row.parent().data(0, ROW_DATA)), str(data)
        if kind in {"item", "resource"} and isinstance(data, int) and 0 <= data < len(self.budget_items):
            key = (kind, self.budget_items[data].storage_id)
            return key + (row.text(0),) if kind == "resource" else key
        return None

    def _remember_budget_tree_view(self) -> None:
        """Guarda la expansión y la selección antes de cambiar de vista."""
        self._budget_full_expansion.clear()
        current = self.budget_tree.currentItem()
        self._budget_full_selection = self._budget_row_key(current) if current else None
        iterator = QTreeWidgetItemIterator(self.budget_tree)
        while iterator.value():
            row = iterator.value()
            key = self._budget_row_key(row)
            if key is not None and row.childCount():
                self._budget_full_expansion[key] = row.isExpanded()
            iterator += 1

    def _restore_budget_tree_view(self) -> None:
        """Recupera las ramas y la selección que aún existan en la vista completa."""
        iterator = QTreeWidgetItemIterator(self.budget_tree)
        while iterator.value():
            row = iterator.value()
            key = self._budget_row_key(row)
            if key is not None and key in self._budget_full_expansion:
                row.setExpanded(self._budget_full_expansion[key])
            if key is not None and key == self._budget_full_selection and not row.isHidden():
                self.budget_tree.setCurrentItem(row)
            iterator += 1

    def _clear_budget_selection(self) -> None:
        """Evita que las acciones afecten a una fila que ya no se ve."""
        self.selected_budget_index = None
        self.selected_chapter = None
        self._show_item_details(None)

    def _budget_level_up(self) -> None:
        """Vuelve al nivel padre sin modificar el presupuesto."""
        if self._budget_level_path and not self.budget_resource_filter:
            self._budget_level_path.pop()
            self._clear_budget_selection()
            self.refresh_budget_tree()

    def _budget_item_double_clicked(self, row: QTreeWidgetItem, column: int) -> None:
        """Edita el texto in situ o navega a los hijos en el modo por niveles."""
        kind = row.data(0, ROW_KIND)
        if (
            column == 2 and kind in {"chapter", "subchapter", "item"}
            and not self.certification_read_only and not self.budget_resource_filter
        ):
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsEditable)
            self.budget_tree.editItem(row, 2)
            return
        if not self._budget_level_mode:
            self.edit_selection(row, column)
            return
        if self.budget_resource_filter:
            return
        data = row.data(0, ROW_DATA)
        if kind in {"chapter", "subchapter"}:
            key = str(data)
        elif kind == "item" and isinstance(data, int) and 0 <= data < len(self.budget_items):
            key = self.budget_items[data].storage_id
        else:
            return
        self._budget_level_path.append((kind, key))
        self._clear_budget_selection()
        self.refresh_budget_tree()

    def _set_budget_row_text(self, row: QTreeWidgetItem, value: str) -> bool:
        """Cambia el título o resumen de una fila sin modificar su código."""
        kind = row.data(0, ROW_KIND)
        data = row.data(0, ROW_DATA)
        if kind in {"chapter", "subchapter"}:
            code = str(data)
            if self.chapter_titles.get(code, row.text(2)) == value:
                return False
            self.chapter_titles[code] = value
            iterator = QTreeWidgetItemIterator(self.budget_tree)
            while iterator.value():
                other = iterator.value()
                if (
                    other is not row and other.data(0, ROW_KIND) in {"chapter", "subchapter"}
                    and other.data(0, ROW_DATA) == code
                ):
                    other.setText(2, value)
                iterator += 1
        elif kind == "item" and isinstance(data, int) and 0 <= data < len(self.budget_items):
            item = self.budget_items[data]
            if item.summary == value:
                return False
            item.summary = value
            if self.selected_budget_index == data and not item.text:
                self._show_item_details(item)
        else:
            return False
        self._mark_dirty()
        return True

    def _budget_level_matches(self, row: QTreeWidgetItem, term: str) -> bool:
        """Busca en una fila y sus descendientes antes de ocultar la jerarquía."""
        text = " ".join(row.text(column) for column in range(row.columnCount())).lower()
        if row.data(0, ROW_KIND) == "item":
            index = row.data(0, ROW_DATA)
            if isinstance(index, int) and 0 <= index < len(self.budget_items):
                item = self.budget_items[index]
                text += f" {item.chapter} {item.text}".lower()
        return term in text or any(
            self._budget_level_matches(row.child(index), term)
            for index in range(row.childCount())
        )

    def _show_budget_level(self, term: str) -> None:
        """Presenta únicamente los hijos del nivel seleccionado."""
        parent: QTreeWidgetItem | None = None
        labels = ["Capítulos"]
        valid_path: list[tuple[str, str]] = []
        for kind, key in self._budget_level_path:
            count = parent.childCount() if parent else self.budget_tree.topLevelItemCount()
            found = None
            for index in range(count):
                row = parent.child(index) if parent else self.budget_tree.topLevelItem(index)
                if row.data(0, ROW_KIND) != kind:
                    continue
                data = row.data(0, ROW_DATA)
                if kind == "item":
                    if not isinstance(data, int) or not 0 <= data < len(self.budget_items):
                        continue
                    data = self.budget_items[data].storage_id
                if data == key:
                    found = row
                    break
            if found is None:
                self._clear_budget_selection()
                break
            parent = found
            valid_path.append((kind, key))
            labels.append(f"{found.text(0)} · {found.text(2)}")
        self._budget_level_path = valid_path
        if parent is not None:
            children = parent.takeChildren()
            blocker = QSignalBlocker(self.budget_tree)
            self.budget_tree.clear()
            del blocker
            self.budget_tree.addTopLevelItems(children)
        ancestor_matches = bool(term) and any(term in label.lower() for label in labels[1:])
        for index in range(self.budget_tree.topLevelItemCount()):
            row = self.budget_tree.topLevelItem(index)
            visible = not term or ancestor_matches or self._budget_level_matches(row, term)
            row.takeChildren()
            row.setHidden(not visible)
        self.budget_level_label.set_title(" / ".join(labels))
        self.budget_level_back.setEnabled(bool(valid_path))

    def _restore_budget_level_selection(self) -> None:
        """Conserva la selección visible y descarta las filas filtradas o eliminadas."""
        for index in range(self.budget_tree.topLevelItemCount()):
            row = self.budget_tree.topLevelItem(index)
            kind = row.data(0, ROW_KIND)
            data = row.data(0, ROW_DATA)
            if row.isHidden():
                continue
            if (
                kind == "chapter" and self.selected_chapter is not None
                and data == self.selected_chapter
            ) or (
                kind in {"item", "resource"} and self.selected_budget_index is not None
                and data == self.selected_budget_index
            ):
                self.budget_tree.setCurrentItem(row)
                return
        self._clear_budget_selection()

    def refresh_budget_tree(self) -> None:
        """Reconstruye capítulos y partidas manteniendo la selección visible."""
        if self._budget_level_session != self.project_session:
            self._budget_level_path.clear()
            self._budget_full_expansion.clear()
            self._budget_full_selection = None
            self._budget_level_session = self.project_session
        blocker = QSignalBlocker(self.budget_tree)
        while self.budget_tree.topLevelItemCount():
            removed = self.budget_tree.takeTopLevelItem(self.budget_tree.topLevelItemCount() - 1)
            del removed
        del blocker
        search = self.budget_search.text().strip().lower()
        if self.budget_resource_filter:
            self._refresh_budget_resources(search)
            if self._budget_level_mode:
                self.budget_level_label.set_title(
                    "Filtro de recursos · desactívalo para navegar por niveles"
                )
                self.budget_level_back.setEnabled(False)
                self._restore_budget_level_selection()
            self.budget_refreshed.emit()
            return
        term = "" if self._budget_level_mode else search
        chapter_items: dict[str, QTreeWidgetItem] = {}
        subchapter_items: dict[str, dict[str, QTreeWidgetItem]] = {}
        total = 0.0
        for chapter in self.chapter_order:
            branch = QTreeWidgetItem((
                format_chapter_code(chapter),
                CONCEPT_TYPES["chapter"],
                self._chapter_title(chapter),
                "",
                self._format_currency(sum(i.import_total for i in self.budget_items if i.chapter == chapter)),
            ))
            branch.setData(0, ROW_KIND, "chapter")
            branch.setData(0, ROW_DATA, chapter)
            branch.setExpanded(True)
            self.budget_tree.addTopLevelItem(branch)
            chapter_items[chapter] = branch
            subchapter_items[chapter] = {}
            for subchapter in self.subchapters.get(chapter, []):
                if term and term not in f"{subchapter} {self.chapter_titles.get(subchapter, '')}".lower():
                    continue
                subbranch = QTreeWidgetItem((
                    format_chapter_code(subchapter), CONCEPT_TYPES["chapter"],
                    self.chapter_titles.get(subchapter, subchapter), "",
                    self._format_currency(sum(
                        candidate.import_total for candidate in self.budget_items
                        if candidate.chapter == chapter and candidate.subchapter == subchapter
                    )),
                ))
                subbranch.setData(0, ROW_KIND, "subchapter")
                subbranch.setData(0, ROW_DATA, subchapter)
                subbranch.setExpanded(True)
                branch.addChild(subbranch)
                subchapter_items[chapter][subchapter] = subbranch
        for index, item in enumerate(self.budget_items):
            self._ensure_chapter(item.chapter)
            if item.chapter and item.chapter not in chapter_items:
                branch = QTreeWidgetItem((
                    format_chapter_code(item.chapter), CONCEPT_TYPES["chapter"],
                    self._chapter_title(item.chapter), "", "",
                ))
                branch.setData(0, ROW_KIND, "chapter")
                branch.setData(0, ROW_DATA, item.chapter)
                branch.setExpanded(True)
                self.budget_tree.addTopLevelItem(branch)
                chapter_items[item.chapter] = branch
                subchapter_items[item.chapter] = {}
            own_text = f"{item.code} {item.summary} {item.text} {item.chapter}".lower()
            dataset = self._component_dataset(item)
            resources = (
                item.cost_components(dataset, strict=False)
                + item.indirect_components()
            )
            resource_matches = [
                (concept, quantity, price)
                for concept, quantity, price in resources
                if not term
                or term in f"{concept.code} {concept.summary}".lower()
            ]
            matches = not term or term in own_text or bool(resource_matches)
            if not matches:
                continue
            parent = (
                chapter_items[item.chapter] if item.chapter
                else self.budget_tree.invisibleRootItem()
            )
            if item.subchapter:
                subbranch = subchapter_items[item.chapter].get(item.subchapter)
                if subbranch is None:
                    subbranch = QTreeWidgetItem((
                        format_chapter_code(item.subchapter),
                        CONCEPT_TYPES["chapter"],
                        self.chapter_titles.get(item.subchapter, item.subchapter),
                        "",
                        self._format_currency(sum(
                            candidate.import_total
                            for candidate in self.budget_items
                            if candidate.chapter == item.chapter
                            and candidate.subchapter == item.subchapter
                        )),
                    ))
                    subbranch.setData(0, ROW_KIND, "subchapter")
                    subbranch.setData(0, ROW_DATA, item.subchapter)
                    subbranch.setExpanded(True)
                    parent.addChild(subbranch)
                    subchapter_items[item.chapter][item.subchapter] = subbranch
                parent = subbranch
            row = QTreeWidgetItem(parent, (
                item.code,
                CONCEPT_TYPES[self._budget_concept_type(item)],
                item.summary,
                f"{fmt_number(item.measurement)} {item.unit}".strip(),
                self._format_currency(item.import_total),
            ))
            row.setData(0, ROW_KIND, "item")
            row.setData(0, ROW_DATA, index)
            if item.code.endswith(DUPLICATE_ITEM_MARKER):
                row.setForeground(0, Qt.GlobalColor.darkYellow)
            row.setExpanded(False)
            for concept, quantity, price in resource_matches:
                component = QTreeWidgetItem(row, (
                    concept.code,
                    CONCEPT_TYPES[self._budget_concept_type(item, concept.code)],
                    concept.summary or concept.code,
                    f"{fmt_number(quantity, 4)} {concept.unit}".strip(),
                    self._format_currency(
                        round_half_up(
                            Decimal(str(quantity)) * Decimal(str(price))
                        )
                    ),
                ))
                component.setData(0, ROW_KIND, "resource")
                component.setData(0, ROW_DATA, index)
            total += item.import_total
        if term:
            for chapter in self.chapter_order:
                branch = chapter_items.get(chapter)
                if branch is not None:
                    branch.setHidden(branch.childCount() == 0)
            label = "Total certificación a origen" if self.certification_read_only else "Total presupuesto"
            self.summary_label.setText(
                f"{label}: {self._format_currency(sum(i.import_total for i in self.budget_items))}"
            )
        else:
            label = "Total certificación a origen" if self.certification_read_only else "Total presupuesto"
            self.summary_label.setText(f"{label}: {self._format_currency(total)}")
        self._refresh_item_lock_icons()
        if self._budget_level_mode:
            self._show_budget_level(search)
            self._restore_budget_level_selection()
        self._update_actions()
        self.budget_refreshed.emit()

    def _refresh_budget_resources(self, term: str) -> None:
        """Lista recursos filtrados con capítulo y partida como contexto."""
        count = 0
        kind = self.budget_resource_filter
        for index, item in enumerate(self.budget_items):
            dataset = self._component_dataset(item)
            resources = (
                item.cost_components(dataset, strict=False)
                + item.indirect_components()
            )
            item_context = (
                f"{format_chapter_code(item.chapter)} · "
                f"{self._chapter_title(item.chapter)} · "
                f"{item.code} · {item.summary}"
            ).lower()
            for concept, quantity, price in resources:
                if self._budget_concept_type(item, concept.code) != kind:
                    continue
                searchable = (
                    f"{item_context} {concept.code} "
                    f"{concept.summary} {concept.text}"
                )
                if term and term not in searchable.lower():
                    continue
                row = QTreeWidgetItem(self.budget_tree, (
                    f"{concept.code} · {concept.summary or concept.code}",
                    CONCEPT_TYPES[kind],
                    (
                        f"{format_chapter_code(item.chapter)} · "
                        f"{self._chapter_title(item.chapter)} · "
                        f"{item.code} · {item.summary}"
                    ),
                    f"{fmt_number(quantity, 4)} {concept.unit}".strip(),
                    self._format_currency(
                        round_half_up(
                            Decimal(str(quantity)) * Decimal(str(price))
                        )
                    ),
                ))
                row.setData(0, ROW_KIND, "resource")
                row.setData(0, ROW_DATA, index)
                count += 1
                if count >= 500:
                    self._set_status(
                        "Se muestran los primeros 500 recursos. Acota la búsqueda."
                    )
                    break
            if count >= 500:
                break
        label = "Total certificación a origen" if self.certification_read_only else "Total presupuesto"
        self.summary_label.setText(
            f"Recursos de {CONCEPT_TYPES[kind]}: {count} · "
            f"{label}: "
            f"{self._format_currency(sum(i.import_total for i in self.budget_items))}"
        )
        self._update_actions()

    def toggle_budget_resource_filter(self, kind: str) -> None:
        """Alterna el filtro exclusivo de recursos del presupuesto."""
        self.budget_resource_filter = (
            "" if self.budget_resource_filter == kind else kind
        )
        for code, button in self.budget_filter_buttons.items():
            button.setChecked(code == self.budget_resource_filter)
        self.refresh_budget_tree()

    def on_budget_selection(self) -> None:
        """Sincroniza la selección con los paneles de detalle."""
        selected = self.budget_tree.selectedItems()
        if not selected:
            self._clear_budget_selection()
            return
        item = selected[0]
        kind = item.data(0, ROW_KIND)
        data = item.data(0, ROW_DATA)
        if kind == "chapter":
            self.selected_chapter = str(data)
            self.selected_budget_index = None
            self._show_item_details(None)
        elif kind == "subchapter":
            self.selected_chapter = None
            self.selected_budget_index = None
            self._show_item_details(None)
        elif kind in {"item", "resource"}:
            if not isinstance(data, int) or not 0 <= data < len(self.budget_items):
                self._clear_budget_selection()
                return
            self.selected_chapter = None
            self.selected_budget_index = data
            self._show_item_details(self.budget_items[data])

    def _show_item_details(self, item: ProjectItem | None) -> None:
        """Actualiza mediciones, descomposición y descripción."""
        self.measurement_table.blockSignals(True)
        self.description.blockSignals(True)
        self.measurement_table.setRowCount(0)
        self.component_table.setRowCount(0)
        self.description.clear()
        if item is None:
            self.measurement_total.setText("Sin partida seleccionada.")
            self.description.setEnabled(False)
        else:
            self.description.setEnabled(True)
            self.description.setPlainText(item.text or item.summary)
            for line in item.measurement_lines:
                row = self.measurement_table.rowCount()
                self.measurement_table.insertRow(row)
                values = (
                    line.comment, line.units, line.length, line.width,
                    line.height, line.k, line.partial,
                )
                for column, value in enumerate(values):
                    self.measurement_table.setItem(
                        row, column, QTableWidgetItem("" if value is None else str(value))
                    )
            dataset = self._component_dataset(item)
            for concept, quantity, price in item.cost_components(dataset, strict=False) + item.indirect_components():
                row = self.component_table.rowCount()
                self.component_table.insertRow(row)
                values = (
                    concept.code, concept.summary, fmt_number(quantity, 4), fmt_number(price),
                    self._format_currency(round_half_up(Decimal(str(quantity)) * Decimal(str(price)))),
                )
                for column, value in enumerate(values):
                    self.component_table.setItem(row, column, QTableWidgetItem(value))
            self.measurement_total.setText(f"Total: {fmt_number(item.measurement, 4)} {item.unit}")
        self.description.blockSignals(False)
        self.measurement_table.blockSignals(False)

    def on_description_changed(self) -> None:
        """Guarda la descripción editada de la partida seleccionada."""
        if self.selected_budget_index is None:
            return
        value = self.description.toPlainText()
        if self.budget_items[self.selected_budget_index].text != value:
            self.budget_items[self.selected_budget_index].text = value
            self._mark_dirty()

    def add_chapter(self) -> None:
        """Crea un subcapítulo en el capítulo seleccionado o abierto."""
        selected = self.budget_tree.selectedItems()
        row = selected[0] if selected else None
        if row is not None and row.data(0, ROW_KIND) == "chapter":
            self._add_subchapter(str(row.data(0, ROW_DATA)))
            return
        if self._budget_level_mode and not self.budget_resource_filter:
            for kind, code in reversed(self._budget_level_path):
                if kind == "chapter":
                    self._add_subchapter(code)
                    return
        self._add_chapter_after(None)

    def _add_subchapter(self, chapter: str) -> None:
        """Crea un subcapítulo persistente, incluso si todavía no tiene partidas."""
        code, accepted = QInputDialog.getText(self, "Añadir subcapítulo", "Código del subcapítulo:")
        if not accepted:
            return
        code = code.strip()
        if code and not code.endswith("#"):
            code += "#"
        used = set(self.chapter_order) | set(self.chapter_titles)
        used.update(item.subchapter for item in self.budget_items)
        used.update(code for entries in self.subchapters.values() for code in entries)
        if not code or code in used:
            QMessageBox.warning(self, "Código inválido", "Indica un código nuevo para el subcapítulo.")
            return
        title, accepted = QInputDialog.getText(
            self, "Añadir subcapítulo", "Nombre del subcapítulo:", text=format_chapter_code(code)
        )
        if not accepted or not title.strip():
            return
        self.subchapters.setdefault(chapter, []).append(code)
        self.chapter_titles[code] = title.strip()
        self.refresh_budget_tree()
        self._mark_dirty()

    def _add_chapter_after(self, chapter: str | None) -> None:
        """Crea un capítulo después del seleccionado o al final."""
        from PySide6.QtWidgets import QInputDialog

        code, accepted = QInputDialog.getText(self, "Añadir capítulo", "Código del capítulo:")
        if not accepted:
            return
        code = code.strip()
        if code and not code.endswith("#"):
            code += "#"
        if not code:
            QMessageBox.warning(self, "Código requerido", "Indica un código para el capítulo.")
            return
        if code in self.chapter_order or any(
            code in entries for entries in self.subchapters.values()
        ) or any(item.subchapter == code for item in self.budget_items):
            QMessageBox.warning(self, "Capítulo existente", "Ese código ya existe.")
            return
        title, accepted = QInputDialog.getText(
            self, "Añadir capítulo", "Nombre del capítulo:", text=format_chapter_code(code)
        )
        if not accepted or not title.strip():
            return
        if chapter in self.chapter_order:
            self.chapter_order.insert(self.chapter_order.index(chapter) + 1, code)
        else:
            self.chapter_order.append(code)
        self.chapter_titles[code] = title.strip()
        self.refresh_budget_tree()
        self._mark_dirty()

    def add_manual_item(self) -> None:
        """Abre el formulario para una partida manual."""
        selected = self.budget_tree.selectedItems()
        row = selected[0] if selected else None
        if row is not None and self._budget_row_location(row) is not None:
            self._context_add_item()
        else:
            self._add_manual_item_at(None, None, None)

    def add_resource(self, kind: str) -> None:
        """Añade un recurso a la descomposición y recalcula el precio directo."""
        if self.certification_read_only:
            return
        index = self.selected_budget_index
        if index is None or not 0 <= index < len(self.budget_items):
            QMessageBox.information(self, "Sin selección", "Selecciona una partida.")
            return
        item = self.budget_items[index]
        if not self._acquire_item_lock(item):
            return
        try:
            if kind == "other":
                choice, accepted = QInputDialog.getItem(
                    self, "Añadir otros", "Tipo:", ("Auxiliar", "Porcentual"), 0, False
                )
                if not accepted:
                    return
                kind = "aux" if choice == "Auxiliar" else "%"
            if kind == "%" and not any("%" not in code for code, _ in item.decomposition):
                QMessageBox.warning(self, "Sin base", "Añade primero un recurso sobre el que calcular el porcentaje.")
                return
            editor = ResourceEditor(self, kind)
            if editor.exec() != QDialog.DialogCode.Accepted:
                return
            code = editor.code.text().strip()
            summary = editor.summary.text().strip()
            if not code or not summary or not editor.unit.text().strip() or (kind == "%") != ("%" in code):
                QMessageBox.warning(self, "Datos inválidos", "Indica código, unidad y resumen; solo los porcentajes deben llevar % en el código.")
                return
            if any(existing == code for existing, _ in item.decomposition):
                QMessageBox.warning(self, "Código existente", "Ese recurso ya está en la descomposición.")
                return
            direct = item.unit_price if item.direct_unit_price is None else item.direct_unit_price
            if not item.decomposition and direct and QMessageBox.question(
                self, "Sustituir precio",
                "El precio directo actual será sustituido por el coste de los recursos. ¿Continuar?",
            ) != QMessageBox.StandardButton.Yes:
                return
            candidate = deepcopy(item)
            quantity = editor.quantity.value() / 100 if kind == "%" else editor.quantity.value()
            concept = Concept(code, editor.unit.text().strip(), summary, editor.price.value(), kind)
            candidate.decomposition.append((code, quantity))
            candidate.component_concepts[code] = concept
            candidate.component_types[code] = kind
            candidate.component_prices[code] = concept.price
            try:
                rows = candidate.cost_components(self._component_dataset(item), reconcile=False)
            except ValueError as error:
                QMessageBox.warning(self, "Descomposición incompleta", str(error))
                return
            total = _component_total(rows)
            item.decomposition = candidate.decomposition
            item.component_concepts = candidate.component_concepts
            item.component_types = candidate.component_types
            item.component_prices = candidate.component_prices
            item.set_indirect_costs(self.report_settings.indirect_costs, total)
            self.refresh_budget_tree()
            self._select_budget_item(index)
            self._show_item_details(item)
            self._mark_dirty()
        finally:
            self._release_item_lock(item.storage_id)

    def edit_component(self, *_args) -> None:
        """Edita un recurso propio de la partida y recalcula sus costes."""
        if self.certification_read_only:
            return
        index = self.selected_budget_index
        row = self.component_table.currentRow()
        if index is None or not 0 <= index < len(self.budget_items) or row < 0:
            QMessageBox.information(self, "Sin selección", "Selecciona un recurso de la partida.")
            return
        item = self.budget_items[index]
        rows = item.cost_components(self._component_dataset(item), strict=False)
        if row >= len(item.decomposition) or row >= len(rows) or (
            rows[row][0].code != item.decomposition[row][0]
        ):
            QMessageBox.information(self, "Línea calculada", "Esta línea se calcula automáticamente.")
            return
        if not self._acquire_item_lock(item):
            return
        try:
            code, quantity = item.decomposition[row]
            concept, _, price = rows[row]
            is_percentage = "%" in code
            editor = ResourceEditor(self, "%" if is_percentage else self._budget_concept_type(item, code))
            editor.setWindowTitle("Editar recurso")
            editor.code.setText(code)
            editor.code.setReadOnly(True)
            editor.unit.setText(concept.unit)
            editor.summary.setText(concept.summary)
            quantity_value = float(Decimal(str(quantity)) * 100) if is_percentage else quantity
            editor.quantity.setDecimals(
                min(12, max(4, -Decimal(str(quantity_value)).as_tuple().exponent))
            )
            editor.quantity.setRange(-1_000_000_000_000, 1_000_000_000_000)
            editor.quantity.setValue(quantity_value)
            editor.price.setDecimals(min(12, max(4, -Decimal(str(price)).as_tuple().exponent)))
            editor.price.setRange(-1_000_000_000_000, 1_000_000_000_000)
            editor.price.setValue(price)
            initial_quantity = editor.quantity.value()
            initial_price = editor.price.value()
            if editor.exec() != QDialog.DialogCode.Accepted:
                return
            summary = editor.summary.text().strip()
            unit = editor.unit.text().strip()
            if not summary and concept.summary.strip():
                QMessageBox.warning(self, "Datos inválidos", "Indica un resumen para el recurso.")
                return
            quantity_changed = editor.quantity.value() != initial_quantity
            price_changed = not is_percentage and editor.price.value() != initial_price
            concept_changed = summary != concept.summary or unit != concept.unit
            if not (quantity_changed or price_changed or concept_changed):
                return
            candidate = deepcopy(item)
            if quantity_changed:
                new_quantity = editor.quantity.value()
                candidate.decomposition[row] = (
                    code, new_quantity / 100 if is_percentage else new_quantity
                )
            if price_changed:
                candidate.component_prices[code] = editor.price.value()
            if concept_changed:
                updated_concept = deepcopy(concept)
                updated_concept.summary = summary
                updated_concept.unit = unit
                candidate.component_concepts[code] = updated_concept
            if quantity_changed or price_changed:
                try:
                    updated_rows = candidate.cost_components(self._component_dataset(item), reconcile=False)
                except ValueError as error:
                    QMessageBox.warning(self, "Descomposición incompleta", str(error))
                    return
                candidate.set_indirect_costs(item.indirect_costs, _component_total(updated_rows))
            item.decomposition = candidate.decomposition
            item.component_prices = candidate.component_prices
            item.component_concepts = candidate.component_concepts
            item.unit_price = candidate.unit_price
            item.direct_unit_price = candidate.direct_unit_price
            self.refresh_budget_tree()
            self._select_budget_item(index)
            self._show_item_details(item)
            self._mark_dirty()
        finally:
            self._release_item_lock(item.storage_id)

    def _add_manual_item_at(
        self, chapter: str | None, subchapter: str | None, position: int | None
    ) -> None:
        """Crea una partida junto a la selección si se mantiene su ubicación."""
        editor = ItemEditor(self, chapters=tuple(self.chapter_order))
        if chapter is not None:
            editor.chapter.setText(chapter)
            editor.subchapter.setText(subchapter or "")
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        values = editor.values()
        if not values["code"] or not values["summary"] or (
            values["subchapter"] and not values["chapter"]
        ):
            QMessageBox.warning(self, "Datos requeridos", "Indica código y resumen; un subcapítulo requiere capítulo.")
            return
        item = ProjectItem(
            code=str(values["code"]),
            chapter=str(values["chapter"]),
            unit=str(values["unit"]),
            summary=str(values["summary"]),
            measurement=float(values["measurement"]),
            unit_price=float(values["price"]),
            rendimiento=float(values["rendimiento"]),
            source="manual",
            subchapter=str(values["subchapter"]),
        )
        if (item.chapter, item.subchapter) != (chapter, subchapter or ""):
            position = None
        self._insert_item(item, position)
        self._mark_dirty()

    def _budget_row_location(self, row: QTreeWidgetItem) -> tuple[str, str] | None:
        """Obtiene capítulo y subcapítulo de una fila editable."""
        kind = row.data(0, ROW_KIND)
        data = row.data(0, ROW_DATA)
        if kind == "chapter":
            return str(data), ""
        if kind == "item" and isinstance(data, int) and 0 <= data < len(self.budget_items):
            item = self.budget_items[data]
            return item.chapter, item.subchapter
        if kind == "subchapter":
            parent = row.parent()
            if parent is not None and parent.data(0, ROW_KIND) == "chapter":
                return str(parent.data(0, ROW_DATA)), str(data)
            for path_kind, code in reversed(self._budget_level_path):
                if path_kind == "chapter":
                    return code, str(data)
        return None

    def _budget_context_menu(self, position) -> None:
        """Ofrece acciones para la fila pulsada sin actuar sobre recursos."""
        if self.certification_read_only:
            return
        row = self.budget_tree.itemAt(position)
        if row is None or self._budget_row_location(row) is None:
            return
        self.budget_tree.setCurrentItem(row)
        kind = row.data(0, ROW_KIND)
        menu = QMenu(self.budget_tree)
        add_item = menu.addAction("Añadir partida…")
        add_chapter = None
        if kind != "subchapter":
            add_chapter = menu.addAction("Añadir capítulo…")
        menu.addSeparator()
        if kind == "subchapter":
            remove = menu.addAction("Eliminar subcapítulo…")
        elif kind == "chapter":
            remove = menu.addAction("Eliminar capítulo…")
        else:
            remove = menu.addAction("Eliminar partida…")
        selected = menu.exec(self.budget_tree.viewport().mapToGlobal(position))
        menu.deleteLater()
        if selected is add_item:
            self._context_add_item()
        elif selected is not None and selected is add_chapter:
            self._context_add_chapter()
        elif selected is remove:
            if kind == "subchapter":
                self._context_delete_subchapter()
            else:
                self.delete_selection()

    def _context_add_item(self) -> None:
        """Abre una partida en la posición y el ámbito de la fila seleccionada."""
        row = self.budget_tree.currentItem()
        location = self._budget_row_location(row) if row is not None else None
        if location is None:
            return
        chapter, subchapter = location
        if row.data(0, ROW_KIND) == "item":
            position = row.data(0, ROW_DATA) + 1
        else:
            position = next((
                index for index, item in enumerate(self.budget_items)
                if item.chapter == chapter and (not subchapter or item.subchapter == subchapter)
            ), None)
        self._add_manual_item_at(chapter, subchapter, position)

    def _context_add_chapter(self) -> None:
        """Crea en el capítulo seleccionado o abierto, o después de la partida."""
        row = self.budget_tree.currentItem()
        location = self._budget_row_location(row) if row is not None else None
        if location is not None:
            if row.data(0, ROW_KIND) == "chapter" or (
                self._budget_level_mode and not self.budget_resource_filter
                and self._budget_level_path
            ):
                self.add_chapter()
            else:
                self._add_chapter_after(location[0])

    def _context_delete_subchapter(self) -> None:
        """Elimina un subcapítulo y sus partidas solo en el capítulo elegido."""
        row = self.budget_tree.currentItem()
        location = self._budget_row_location(row) if row is not None else None
        if location is None or row.data(0, ROW_KIND) != "subchapter":
            return
        chapter, subchapter = location
        answer = QMessageBox.question(
            self, "Eliminar subcapítulo",
            f"¿Eliminar {format_chapter_code(subchapter)} y todas sus partidas?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.budget_items = [
            item for item in self.budget_items
            if (item.chapter, item.subchapter) != (chapter, subchapter)
        ]
        if chapter in self.subchapters and subchapter in self.subchapters[chapter]:
            self.subchapters[chapter].remove(subchapter)
        if subchapter not in self.chapter_order and not any(
            item.subchapter == subchapter for item in self.budget_items
        ) and not any(subchapter in entries for entries in self.subchapters.values()):
            self.chapter_titles.pop(subchapter, None)
        self._clear_budget_selection()
        self.refresh_budget_tree()
        self._mark_dirty()

    def _insert_item(self, item: ProjectItem, position: int | None = None) -> None:
        """Inserta la partida en memoria y refresca su selección."""
        self._ensure_chapter(item.chapter)
        if position is None:
            positions = [index for index, current in enumerate(self.budget_items) if current.chapter == item.chapter]
            if positions:
                position = positions[-1] + 1
            else:
                order = {chapter: index for index, chapter in enumerate(self.chapter_order)}
                rank = order.get(item.chapter, len(order))
                position = next(
                    (index for index, current in enumerate(self.budget_items)
                     if order.get(current.chapter, len(order)) > rank),
                    len(self.budget_items),
                )
        self.budget_items.insert(position, item)
        self.selected_budget_index = position
        self.selected_chapter = None
        if self._budget_level_mode and not self.budget_resource_filter:
            self._budget_level_path = [("chapter", item.chapter)] if item.chapter else []
            if item.subchapter:
                self._budget_level_path.append(("subchapter", item.subchapter))
        self.refresh_budget_tree()
        self._select_budget_item(position)
        if not self._budget_level_mode or self.selected_budget_index == position:
            self._show_item_details(item)

    def _select_budget_item(self, index: int) -> None:
        """Selecciona una fila por el índice estable de la lista."""
        iterator = QTreeWidgetItemIterator(self.budget_tree)
        while iterator.value():
            row = iterator.value()
            if row.data(0, ROW_KIND) == "item" and row.data(0, ROW_DATA) == index:
                self.budget_tree.setCurrentItem(row)
                break
            iterator += 1

    def edit_selection(self, *_args) -> None:
        """Edita el nombre del capítulo o los datos de la partida."""
        if self.certification_read_only:
            return
        if self.selected_chapter is not None:
            self.rename_chapter()
            return
        if self.selected_budget_index is None:
            QMessageBox.information(self, "Sin selección", "Selecciona una partida.")
            return
        item = self.budget_items[self.selected_budget_index]
        old_location = (item.chapter, item.subchapter)
        if not self._acquire_item_lock(item):
            return
        editor = ItemEditor(self, item, tuple(self.chapter_order))
        editor.finished.connect(
            lambda _result, storage_id=item.storage_id:
                self._release_item_lock(storage_id)
        )
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        values = editor.values()
        if not values["code"] or not values["summary"] or (
            values["subchapter"] and not values["chapter"]
        ):
            QMessageBox.warning(self, "Datos requeridos", "Indica código y resumen; un subcapítulo requiere capítulo.")
            return
        item.chapter = str(values["chapter"])
        self._ensure_chapter(item.chapter)
        item.subchapter = str(values["subchapter"])
        item.code = str(values["code"])
        item.unit = str(values["unit"])
        item.summary = str(values["summary"])
        item.measurement = float(values["measurement"])
        item.rendimiento = float(values["rendimiento"])
        item.set_indirect_costs(self.report_settings.indirect_costs, float(values["price"]))
        if item.measurement_lines:
            item.recalculate_measurement()
        if self._budget_level_mode and (item.chapter, item.subchapter) != old_location:
            self._budget_level_path = [("chapter", item.chapter)] if item.chapter else []
            if item.subchapter:
                self._budget_level_path.append(("subchapter", item.subchapter))
        self.refresh_budget_tree()
        if not self._budget_level_mode or self.selected_budget_index is not None:
            self._show_item_details(item)
        self._mark_dirty()

    def rename_chapter(self) -> None:
        """Cambia el código y título del capítulo seleccionado."""
        from PySide6.QtWidgets import QInputDialog

        chapter = self.selected_chapter
        if chapter is None:
            return
        code, accepted = QInputDialog.getText(
            self, "Editar capítulo", "Código:", text=chapter
        )
        if not accepted or not code.strip():
            return
        code = code.strip()
        if not code.endswith("#"):
            code += "#"
        if code != chapter and (
            code in self.chapter_order
            or any(code in entries for entries in self.subchapters.values())
            or any(item.subchapter == code for item in self.budget_items)
        ):
            QMessageBox.warning(self, "Capítulo existente", "Ya existe ese código.")
            return
        title, accepted = QInputDialog.getText(
            self, "Editar capítulo", "Nombre:", text=self._chapter_title(chapter)
        )
        if not accepted or not title.strip():
            return
        position = self.chapter_order.index(chapter)
        self.chapter_order[position] = code
        if chapter in self.chapter_ids:
            self.chapter_ids[code] = self.chapter_ids.pop(chapter)
        if chapter in self.subchapters:
            self.subchapters[code] = self.subchapters.pop(chapter)
        for item in self.budget_items:
            if item.chapter == chapter:
                item.chapter = code
        self.chapter_titles.pop(chapter, None)
        self.chapter_titles[code] = title.strip()
        self.selected_chapter = code
        self.refresh_budget_tree()
        self._mark_dirty()

    def delete_selection(self) -> None:
        """Elimina la partida o capítulo seleccionado."""
        if self.selected_chapter is not None:
            chapter = self.selected_chapter
            answer = QMessageBox.question(
                self, "Eliminar capítulo",
                f"¿Eliminar {format_chapter_code(chapter)} y todas sus partidas?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.budget_items = [item for item in self.budget_items if item.chapter != chapter]
            self.chapter_order.remove(chapter)
            self.chapter_ids.pop(chapter, None)
            for subchapter in self.subchapters.pop(chapter, []):
                if not any(item.subchapter == subchapter for item in self.budget_items) and not any(
                    subchapter in entries for entries in self.subchapters.values()
                ):
                    self.chapter_titles.pop(subchapter, None)
            self.chapter_titles.pop(chapter, None)
            self.selected_chapter = None
        elif self.selected_budget_index is not None:
            item = self.budget_items[self.selected_budget_index]
            answer = QMessageBox.question(
                self, "Eliminar partida", f"¿Eliminar {item.code} — {item.summary}?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._delete_selected_item()
            return
        else:
            QMessageBox.information(self, "Sin selección", "Selecciona una partida o capítulo.")
            return
        self.refresh_budget_tree()
        self._show_item_details(None)
        self._mark_dirty()

    def _delete_selected_item(self) -> None:
        """Elimina la partida seleccionada y permite deshacer el cambio."""
        if self.selected_budget_index is None:
            return
        del self.budget_items[self.selected_budget_index]
        self._clear_budget_selection()
        self.refresh_budget_tree()
        self._mark_dirty()

    def duplicate_selection(self) -> None:
        """Duplica una partida y la marca para revisión manual."""
        if self.selected_budget_index is None:
            QMessageBox.information(self, "Sin selección", "Selecciona una partida.")
            return
        source = self.budget_items[self.selected_budget_index]
        duplicate = deepcopy(source)
        duplicate.storage_id = uuid4().hex
        existing = {item.code for item in self.budget_items}
        duplicate.code = f"{source.code}{DUPLICATE_ITEM_MARKER}"
        while duplicate.code in existing:
            duplicate.code += DUPLICATE_ITEM_MARKER
        duplicate.planned_amounts = {}
        duplicate.certifications = {}
        duplicate.certification_plans = {}
        duplicate.certification_justifications = {}
        duplicate.certification_bc3 = {}
        self._insert_item(duplicate, self.selected_budget_index + 1)
        self._mark_dirty()
        QMessageBox.warning(
            self, "Revisar partida duplicada",
            f"La copia {duplicate.code} requiere revisión y edición manual."
        )

    def move_selection(self, direction: int) -> None:
        """Mueve la selección, incluso entre capítulos y fuera de ellos."""
        if direction not in {-1, 1} or self.certification_read_only:
            return
        if self.selected_chapter is not None:
            index = self.chapter_order.index(self.selected_chapter)
            target = index + direction
            if not 0 <= target < len(self.chapter_order):
                return
            self.chapter_order[index], self.chapter_order[target] = (
                self.chapter_order[target], self.chapter_order[index],
            )
            self.budget_items = [
                item
                for chapter in (*self.chapter_order, "")
                for item in self.budget_items
                if item.chapter == chapter
            ]
        elif self.selected_budget_index is not None:
            index = self.selected_budget_index
            item = self.budget_items[index]
            groups: list[tuple[str, str]] = []
            for chapter in self.chapter_order:
                subchapters = list(dict.fromkeys([
                    *self.subchapters.get(chapter, []),
                    *(entry.subchapter for entry in self.budget_items
                      if entry.chapter == chapter and entry.subchapter),
                ]))
                groups.extend((chapter, subchapter) for subchapter in subchapters)
                groups.append((chapter, ""))
            groups.append(("", ""))
            location = (item.chapter, item.subchapter)
            indices = [
                i for i, entry in enumerate(self.budget_items)
                if (entry.chapter, entry.subchapter) == location
            ]
            position = indices.index(index) + direction
            if 0 <= position < len(indices):
                target = indices[position]
                self.budget_items[index], self.budget_items[target] = (
                    self.budget_items[target], self.budget_items[index]
                )
                self.selected_budget_index = target
            else:
                group_index = groups.index(location) + direction
                if not 0 <= group_index < len(groups) or not self._acquire_item_lock(item):
                    return
                try:
                    if item.subchapter:
                        entries = self.subchapters.setdefault(item.chapter, [])
                        if item.subchapter not in entries:
                            entries.append(item.subchapter)
                    item.chapter, item.subchapter = groups[group_index]
                    self.budget_items.pop(index)
                    ranks = {group: rank for rank, group in enumerate(groups)}
                    self.budget_items.sort(key=lambda entry: ranks[(entry.chapter, entry.subchapter)])
                    target_indices = [
                        i for i, entry in enumerate(self.budget_items)
                        if (entry.chapter, entry.subchapter) == groups[group_index]
                    ]
                    if target_indices:
                        target = target_indices[0] if direction > 0 else target_indices[-1] + 1
                    else:
                        target = next(
                            (i for i, entry in enumerate(self.budget_items)
                             if ranks[(entry.chapter, entry.subchapter)] > group_index),
                            len(self.budget_items),
                        )
                    self.budget_items.insert(target, item)
                    self.selected_budget_index = target
                    if self._budget_level_mode and not self.budget_resource_filter:
                        self._budget_level_path = (
                            [("chapter", item.chapter)] if item.chapter else []
                        )
                        if item.subchapter:
                            self._budget_level_path.append(("subchapter", item.subchapter))
                finally:
                    self._release_item_lock(item.storage_id)
        else:
            return
        self.refresh_budget_tree()
        if self.selected_budget_index is not None:
            self._select_budget_item(self.selected_budget_index)
        self._mark_dirty()

    def toggle_budget_expansion(self) -> None:
        """Expande o contrae todas las ramas visibles del presupuesto."""
        expand = not self._all_branches_expanded()
        for index in range(self.budget_tree.topLevelItemCount()):
            branch = self.budget_tree.topLevelItem(index)
            if branch.childCount():
                branch.setExpanded(expand)

    def _all_branches_expanded(self) -> bool:
        """Comprueba si todos los capítulos están desplegados."""
        branches = [
            self.budget_tree.topLevelItem(index)
            for index in range(self.budget_tree.topLevelItemCount())
            if self.budget_tree.topLevelItem(index).childCount()
        ]
        return bool(branches) and all(branch.isExpanded() for branch in branches)

    def add_measurement(self) -> None:
        """Añade una línea de medición a la partida seleccionada."""
        self._edit_measurement(None)

    def edit_measurement(self, *_args) -> None:
        """Edita la línea de medición activa."""
        if self.certification_read_only:
            return
        row = self.measurement_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Sin selección", "Selecciona una medición.")
            return
        self._edit_measurement(row)

    def _edit_measurement(self, row: int | None) -> None:
        """Muestra el formulario de una medición nueva o existente."""
        if self.selected_budget_index is None:
            QMessageBox.information(self, "Sin selección", "Selecciona una partida.")
            return
        item = self.budget_items[self.selected_budget_index]
        if not self._acquire_item_lock(item, "measurements"):
            return
        line = item.measurement_lines[row] if row is not None else None
        editor = MeasurementEditor(self, line)
        editor.finished.connect(
            lambda _result, storage_id=item.storage_id:
                self._release_item_lock(storage_id, "measurements")
        )
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            result = editor.result_line()
        except ValueError as exc:
            QMessageBox.warning(self, "Dato inválido", str(exc))
            return
        if row is None:
            item.measurement_lines.append(result)
        else:
            result.ifc_global_id = item.measurement_lines[row].ifc_global_id
            item.measurement_lines[row] = result
        item.recalculate_measurement()
        self.refresh_budget_tree()
        self._show_item_details(item)
        self._mark_dirty()

    def delete_measurement(self) -> None:
        """Elimina la línea de medición seleccionada."""
        if self.selected_budget_index is None:
            return
        row = self.measurement_table.currentRow()
        if row < 0:
            return
        answer = QMessageBox.question(self, "Eliminar medición", "¿Eliminar esta línea?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        item = self.budget_items[self.selected_budget_index]
        del item.measurement_lines[row]
        if item.measurement_lines:
            item.recalculate_measurement()
        self._show_item_details(item)
        self.refresh_budget_tree()
        self._mark_dirty()

    def open_project(self) -> None:
        """Selecciona y abre un proyecto JSON histórico para migrarlo."""
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Importar proyecto JSON histórico",
                "",
                "Proyecto JSON (*.json)",
            )
        if path and self._confirm_project_change():
            self._load_project_file(Path(path))

    def recover_project_backup(self) -> None:
        """Restaura una copia comprimida como proyecto nuevo sin sobrescribir el original."""
        source = self.project_path or (
            self.recent_projects[0] if self.recent_projects else None
        )
        initial_path = ""
        if source is not None:
            backups = project_backup_directory(source)
            initial_path = str(backups if backups.is_dir() else source.parent)
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getOpenFileName(
                self,
                translate("Recuperar copia de seguridad", source_language="es"),
                initial_path,
                translate("Copias de seguridad de proyectos (*.zip)", source_language="es"),
            )
        if not path:
            return
        answer = QMessageBox.question(
            self,
            translate("Recuperar copia de seguridad", source_language="es"),
            translate(
                "Se abrirá la copia como un proyecto nuevo; el original no se modificará. ¿Continuar?",
                source_language="es",
            ),
        )
        if answer != QMessageBox.StandardButton.Yes or not self._confirm_project_change():
            return
        try:
            restored_path = restore_project_backup(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.critical(
                self, "No se pudo recuperar la copia de seguridad", str(exc)
            )
            return
        loaded = (
            self._load_collaborative_project(restored_path)
            if restored_path.is_dir()
            else self._load_project_file(restored_path)
        )
        if loaded:
            self._set_status(f"Copia recuperada como proyecto nuevo: {restored_path}")
        else:
            QMessageBox.warning(
                self,
                "Copia restaurada",
                f"Los archivos se restauraron en:\n{restored_path}\n"
                "No se pudo abrir el proyecto; los archivos restaurados se conservan.",
            )

    def open_collaborative_project(self) -> None:
        """Selecciona una carpeta colaborativa y carga su manifiesto."""
        with native_dialogs_on_windows():
            path = QFileDialog.getExistingDirectory(
                self, "Abrir proyecto colaborativo", ""
            )
        if path and self._confirm_project_change():
            self._load_collaborative_project(Path(path))

    def _load_project_file(
        self,
        project_path: Path,
        budget_dataset: Bc3Dataset | None = None,
        source_budget_path: Path | None = None,
    ) -> bool:
        """Valida y restaura un proyecto JSON."""
        from tools.redaccion.price_justification import restore_project_state
        from tools.redaccion.rcd import restore_project_state as restore_rcd_state
        from tools.redaccion.safety_health import restore_project_state as restore_safety_state
        from tools.redaccion.pptp import restore_project_state as restore_pptp_state
        from tools.seguimiento.invoicing import restore_project_state as restore_invoice_state

        try:
            document = read_project(
                project_path,
                self.default_report_settings,
                budget_dataset=budget_dataset,
                source_budget_path=source_budget_path,
            )
            price_justification_state = restore_project_state(
                document.price_justification
            )
            rcd_state = restore_rcd_state(document.rcds)
            safety_state = restore_safety_state(document.safety_health)
            pptp_state = restore_pptp_state(document.pptp)
            invoicing_state = restore_invoice_state(document.invoicing)
        except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            QMessageBox.critical(
                self, "No se pudo abrir el proyecto", f"El archivo no es válido:\n{exc}"
            )
            return False
        try:
            create_project_backup(project_path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Copia de seguridad",
                f"No se pudo crear una copia de seguridad del proyecto:\n{exc}",
            )
        if document.budget_dataset and document.budget_dataset.information_type == "3":
            return self._open_certification_view(document.budget_dataset)
        if not self._dismiss_project_windows():
            return False
        self._set_certification_read_only(False)
        self.budget_dataset = document.budget_dataset
        self.budget_items = document.items
        self.chapter_order = document.chapter_order
        self.chapter_titles = document.chapter_titles
        self.report_settings = document.settings
        self.project_path = project_path
        self.project_store = None
        self._stop_collaboration()
        self.chapter_ids = document.chapter_ids or {}
        self.subchapters = document.subchapters or {}
        self.source_budget_path = document.source_budget_path
        self.project_title = document.title
        self.planning_state = document.planning
        self.invoicing_state = invoicing_state
        self.rcd_state = rcd_state
        self.safety_health_state = safety_state
        self.pptp_state = pptp_state
        self.price_justification_state = price_justification_state
        self.quality_assurance_state = document.quality_assurance
        self.selected_budget_index = None
        self.selected_chapter = None
        self.refresh_budget_tree()
        self._show_item_details(None)
        self._reset_history()
        self._remember_recent_project(project_path)
        if document.missing_source is not None:
            QMessageBox.warning(
                self,
                "BC3 de origen no encontrado",
                f"El proyecto se ha abierto, pero no se encuentra:\n{document.missing_source}",
            )
        self._set_status(f"Proyecto abierto: {project_path.name}")
        return True

    def _load_collaborative_project(self, path: Path) -> bool:
        """Abre una carpeta dividida e inicia vigilancia de cambios externos."""
        root = project_directory(path)
        if root is None:
            QMessageBox.critical(
                self, "Proyecto colaborativo", "La carpeta no contiene un manifiesto válido."
            )
            return False
        crypto = None
        metadata = encrypted_manifest_metadata(root)
        if metadata is not None:
            password, accepted = QInputDialog.getText(
                self,
                "Proyecto colaborativo",
                "Contraseña compartida:",
                echo=QLineEdit.EchoMode.Password,
            )
            if not accepted:
                return False
            try:
                crypto = ProjectCrypto.from_metadata(password, metadata)
            except ValueError as exc:
                QMessageBox.critical(self, "Contraseña no válida", str(exc))
                return False
        store = CollaborativeProjectStore(
            root, self.default_report_settings, crypto
        )
        try:
            document = store.load()
        except InvalidProjectPasswordError as exc:
            QMessageBox.critical(self, "Contraseña incorrecta", str(exc))
            return False
        except (OSError, ValueError) as exc:
            QMessageBox.critical(
                self, "No se pudo abrir el proyecto", str(exc)
            )
            return False
        try:
            create_project_backup(root)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Copia de seguridad",
                f"No se pudo crear una copia de seguridad del proyecto:\n{exc}",
            )
        if document.budget_dataset and document.budget_dataset.information_type == "3":
            return self._open_certification_view(document.budget_dataset)
        self._set_certification_read_only(False)
        self.project_session += 1
        self._stop_collaboration()
        self.project_store = store
        self.project_path = root
        self.budget_dataset = document.budget_dataset
        self.budget_items = document.items
        self.chapter_order = document.chapter_order
        self.chapter_titles = document.chapter_titles
        self.chapter_ids = document.chapter_ids or {}
        self.subchapters = document.subchapters or {}
        self.report_settings = document.settings
        self.source_budget_path = document.source_budget_path
        self.project_title = document.title
        self.planning_state = document.planning
        self.invoicing_state = document.invoicing
        self.rcd_state = document.rcds
        self.safety_health_state = document.safety_health
        self.pptp_state = document.pptp
        self.price_justification_state = document.price_justification
        self.quality_assurance_state = document.quality_assurance
        self.selected_budget_index = None
        self.selected_chapter = None
        self.refresh_budget_tree()
        self._show_item_details(None)
        self._reset_history()
        self._remember_recent_project(root)
        self._start_collaboration()
        self._set_status(f"Proyecto colaborativo abierto: {root}")
        return True

    def save_project(self) -> bool:
        """Guarda en la ruta actual o solicita una nueva."""
        if self.certification_read_only:
            return False
        if self.project_path is None:
            return self.save_project_as()
        if self.project_store is not None or project_directory(self.project_path):
            return self._write_collaborative_project(
                self.project_store.root if self.project_store else self.project_path
            )
        return self._write_project_file(self.project_path)

    def save_project_as(self) -> bool:
        """Selecciona una carpeta para crear el formato colaborativo."""
        if self.certification_read_only:
            return False
        with native_dialogs_on_windows():
            path = QFileDialog.getExistingDirectory(
                self,
                translate("Selecciona una carpeta para el proyecto colaborativo", source_language="es"),
                "",
            )
        if not path:
            return False
        target = Path(path)
        if target.exists() and any(target.iterdir()) and project_directory(target) is None:
            answer = QMessageBox.question(
                self,
                "Carpeta no vacía",
                "La carpeta contiene archivos. ¿Crear dentro la estructura del proyecto?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return self._write_collaborative_project(target)

    def _open_tool(self, name: str) -> None:
        """Ejecuta la versión Qt de una herramienta descubierta."""
        tool = self.tools_by_name.get(name)
        if tool is None or tool.open_qt is None:
            QMessageBox.warning(self, "Herramientas", "La herramienta no está disponible.")
            return
        try:
            tool.open_qt(self)
        except (ImportError, OSError, ValueError, TypeError, AttributeError) as exc:
            QMessageBox.critical(
                self,
                tool.label,
                f"No se pudo abrir la herramienta:\n{exc}",
            )

    def _collect_tool_states(self) -> bool:
        """Valida herramientas abiertas antes de persistir el proyecto."""
        for tool in self.tools_by_name.values():
            if tool.before_save_qt is None:
                continue
            try:
                tool.before_save_qt(self)
            except (TypeError, ValueError) as exc:
                QMessageBox.critical(
                    self,
                    tool.label,
                    f"No se pudo guardar el proyecto:\n{exc}",
                )
                return False
        return True

    def _store_planning_state(self, state: dict) -> None:
        """Actualiza la planificación compartida con otras herramientas."""
        self.planning_state = state
        self._mark_dirty()

    def _has_external_tool_chapter(self, tool: str) -> bool:
        """Detecta capítulos externos que la herramienta no debe sustituir."""
        prefix = "RCD:" if tool == "rcd" else "SS:"
        chapters = set(self.chapter_order) | set(self.chapter_titles)
        chapters.update(item.chapter for item in self.budget_items)
        for chapter in chapters:
            title = self._chapter_title(chapter)
            matches = matches_tool_chapter(tool, chapter, title)
            members = [
                item for item in self.budget_items if item.chapter == chapter
            ]
            if (
                matches
                and members
                and not any(item.source.startswith(prefix) for item in members)
            ):
                return True
        return False

    def _dismiss_project_windows(self) -> bool:
        """Cierra herramientas vinculadas al proyecto antes de sustituirlo."""
        for window in list(self._project_windows):
            if window.isVisible():
                window.close()
            if window.isVisible():
                return False
        self._project_windows.clear()
        self.project_session += 1
        return True

    def _project_payload(self) -> dict:
        """Construye el formato JSON compatible con el estado Tk."""
        return build_project_payload(self)

    def _write_project_file(self, path: Path) -> bool:
        """Escribe el proyecto mediante sustitución atómica."""
        if not self._collect_tool_states():
            return False
        existed = path.is_file()
        try:
            if existed:
                create_project_backup(path)
            write_project(path, self._project_payload())
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.critical(self, "No se pudo guardar el proyecto", str(exc))
            return False
        if not existed:
            try:
                create_project_backup(path)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(
                    self,
                    "Copia de seguridad",
                    f"El proyecto se guardó, pero no se pudo crear su primera copia:\n{exc}",
                )
        self.project_path = path
        self._saved_state = deepcopy(self._history_state)
        self.is_dirty = False
        self._update_actions()
        self._remember_recent_project(path)
        self._set_status(f"Proyecto guardado: {path}")
        return True

    def _write_collaborative_project(self, root: Path) -> bool:
        """Guarda el proyecto dividido y activa sincronización incremental."""
        if not self._collect_tool_states():
            return False
        root = root.resolve()
        store = self.project_store
        had_existing_project = project_directory(root) is not None
        try:
            if store is None or store.root != root:
                if root.exists() and (root / "proyecto.json").is_file():
                    metadata = encrypted_manifest_metadata(root)
                    if metadata is not None:
                        password, accepted = QInputDialog.getText(
                            self,
                            "Proyecto colaborativo",
                            "Contraseña compartida:",
                            echo=QLineEdit.EchoMode.Password,
                        )
                        if not accepted:
                            return False
                        crypto = ProjectCrypto.from_metadata(password, metadata)
                    else:
                        crypto = None
                else:
                    protected, accepted = self._ask_collaboration_protection()
                    if not accepted:
                        return False
                    if protected:
                        password, accepted = QInputDialog.getText(
                            self,
                            "Proteger proyecto colaborativo",
                            "Nueva contraseña compartida:",
                            echo=QLineEdit.EchoMode.Password,
                        )
                        if not accepted:
                            return False
                        confirmation, accepted = QInputDialog.getText(
                            self,
                            "Proteger proyecto colaborativo",
                            "Repite la contraseña:",
                            echo=QLineEdit.EchoMode.Password,
                        )
                        if not accepted or confirmation != password:
                            QMessageBox.critical(
                                self,
                                "Contraseñas distintas",
                                "Las contraseñas no coinciden.",
                            )
                            return False
                        crypto = ProjectCrypto.create(password)
                    else:
                        crypto = None
                store = CollaborativeProjectStore(
                    root, self.default_report_settings, crypto
                )
            if (root / "proyecto.json").is_file():
                if project_directory(root) is None:
                    raise ValueError(
                        "La carpeta contiene un proyecto.json no compatible."
                    )
                if not store.baseline:
                    store.load()
            if had_existing_project:
                create_project_backup(root)
            store.save(self)
            if store.last_merges:
                merged = store.load()
                self.budget_items = merged.items
                self.chapter_order = merged.chapter_order
                self.chapter_titles = merged.chapter_titles
                self.chapter_ids = merged.chapter_ids or {}
                self.subchapters = merged.subchapters or {}
                self.planning_state = merged.planning
                self.invoicing_state = merged.invoicing
                self.rcd_state = merged.rcds
                self.safety_health_state = merged.safety_health
                self.pptp_state = merged.pptp
                self.price_justification_state = merged.price_justification
                self.quality_assurance_state = merged.quality_assurance
                self.report_settings = merged.settings
                self.project_title = merged.title
                self.refresh_budget_tree()
                self._reset_history()
                self._set_status(
                    "Cambios remotos y locales compatibles fusionados."
                )
        except StorageConflictError as exc:
            answer = QMessageBox.question(
                self,
                "Cambios externos detectados",
                f"{exc}\n\n¿Recargar el proyecto y descartar tu copia no guardada "
                "para resolverlos?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._load_collaborative_project(root)
            return False
        except InvalidProjectPasswordError as exc:
            QMessageBox.critical(self, "Contraseña incorrecta", str(exc))
            return False
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.critical(
                self, "No se pudo guardar el proyecto", str(exc)
            )
            return False
        if not had_existing_project:
            try:
                create_project_backup(root)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(
                    self,
                    "Copia de seguridad",
                    f"El proyecto se guardó, pero no se pudo crear su primera copia:\n{exc}",
                )
        self._stop_collaboration()
        self.project_store = store
        self.project_path = root
        self._saved_state = deepcopy(self._history_state)
        self.is_dirty = False
        self._update_actions()
        self._remember_recent_project(root)
        self._start_collaboration()
        self._set_status(f"Proyecto colaborativo guardado: {root}")
        return True

    def _ask_collaboration_protection(self) -> tuple[bool, bool]:
        """Elige entre carpeta pública y protección con contraseña."""
        selection, accepted = QInputDialog.getItem(
            self,
            "Proyecto colaborativo",
            "Tipo de acceso:",
            ("Público, sin cifrar", "Protegido con contraseña"),
            0,
            False,
        )
        return selection == "Protegido con contraseña", accepted

    def change_collaboration_password(self) -> None:
        """Activa, cambia o retira el cifrado del proyecto."""
        if self.project_store is None:
            QMessageBox.information(
                self,
                "Colaboración",
                "Guarda primero como proyecto colaborativo.",
            )
            return
        protected, accepted = self._ask_collaboration_protection()
        if not accepted:
            return
        if not protected:
            answer = QMessageBox.question(
                self,
                "Proyecto público",
                "¿Retirar el cifrado? Los JSON y bibliotecas quedarán legibles.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.project_store.set_crypto(None)
            try:
                self.project_store.save(self, force=True)
            except (StorageConflictError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "Colaboración", str(exc))
                return
            self._set_status("Proyecto colaborativo convertido a público.")
            return
        password, accepted = QInputDialog.getText(
            self,
            "Cambiar contraseña",
            "Nueva contraseña compartida:",
            echo=QLineEdit.EchoMode.Password,
        )
        if not accepted:
            return
        confirmation, accepted = QInputDialog.getText(
            self,
            "Cambiar contraseña",
            "Repite la contraseña:",
            echo=QLineEdit.EchoMode.Password,
        )
        if not accepted or confirmation != password:
            QMessageBox.critical(
                self, "Contraseñas distintas", "Las contraseñas no coinciden."
            )
            return
        external = self.project_store.changed_paths()
        if external:
            QMessageBox.critical(
                self,
                "Cambios externos",
                "Recarga el proyecto antes de cambiar la contraseña.",
            )
            return
        new_crypto = ProjectCrypto.create(password)
        self.project_store.set_crypto(new_crypto)
        try:
            self.project_store.save(self, force=True)
        except StorageConflictError as exc:
            QMessageBox.critical(self, "Conflictos externos", str(exc))
            return
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Cifrado", str(exc))
            return
        self._set_status("Contraseña del proyecto actualizada.")

    def show_collaboration_status(self) -> None:
        """Resume cifrado, locks y ubicación compartida."""
        if self.project_store is None:
            QMessageBox.information(
                self,
                "Colaboración",
                "El proyecto actual todavía no está guardado como colaborativo.",
            )
            return
        locks = list(
            (self.project_store.root / "partidas").glob("part_*.lock")
        )
        QMessageBox.information(
            self,
            "Estado de colaboración",
            f"Carpeta: {self.project_store.root}\n"
            f"Acceso: "
            f"{'Protegido con contraseña' if self.project_store.is_encrypted else 'Público, sin cifrar'}\n"
            f"Partidas bloqueadas: {len(locks)}\n"
            f"Participantes activos: "
            f"{', '.join(row['nickname'] for row in self.collaborators) or 'ninguno'}\n"
            f"Bibliotecas compartidas: "
            f"{len(list((self.project_store.root / 'bibliotecas').glob('*/*.enc')))}",
        )

    def open_shared_libraries(self) -> None:
        """Elige bibliotecas incluidas o rutas externas por instalación."""
        from tools.redaccion.price_justification.templates import (
            LIBRARY_PATH as PRICE_LIBRARY,
        )
        from tools.redaccion.rcd.document import LIBRARY_PATH as RCD_LIBRARY
        from tools.redaccion.safety_health import LIBRARY_PATH as SAFETY_LIBRARY
        from tools.redaccion.pptp import DOCS_ROOT, LIBRARY_PATH as PPTP_LIBRARY

        libraries = {
            "price_justification": PRICE_LIBRARY,
            "rcd": RCD_LIBRARY,
            "safety_health": SAFETY_LIBRARY,
            "pptp": PPTP_LIBRARY,
        }
        if "quality_assurance" in self.tools_by_name:
            from tools.redaccion.quality_assurance.document import LIBRARY_PATH as QUALITY_LIBRARY

            libraries["quality_assurance"] = QUALITY_LIBRARY
        dialog = QDialog(self)
        dialog.setWindowTitle("Fuentes de bibliotecas")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(
            "Elige para cada módulo la biblioteca incluida con la aplicación "
            "o una ruta ZIP externa local a este equipo."
        ))
        for module, source in libraries.items():
            row = QHBoxLayout()
            label = QLabel(module.replace("_", " ").title())
            row.addWidget(label, 1)
            selector = QComboBox()
            selector.addItems(("Biblioteca incluida", "Ruta externa"))
            selector.setCurrentText(
                "Ruta externa"
                if self.library_sources.get(module)
                else "Biblioteca incluida"
            )
            path_field = QLineEdit(self.library_sources.get(module, ""))
            path_field.setEnabled(selector.currentIndex() == 1)
            selector.currentIndexChanged.connect(
                lambda index, field=path_field: field.setEnabled(index == 1)
            )
            row.addWidget(selector)
            row.addWidget(path_field, 2)
            choose = QPushButton("Examinar…")

            def choose_file(field=path_field):
                """Selecciona un ZIP local como fuente de biblioteca."""
                with native_dialogs_on_windows():
                    path, _ = QFileDialog.getOpenFileName(
                        dialog,
                        "Biblioteca externa",
                        "",
                        "Biblioteca ZIP (*.zip)",
                    )
                if path:
                    field.setText(path)

            choose.clicked.connect(choose_file)
            row.addWidget(choose)
            layout.addLayout(row)
            dialog.setProperty(
                f"library_{module}",
                (selector, path_field),
            )
            if module == "pptp":
                docs_row = QHBoxLayout()
                docs_row.addWidget(QLabel("Documentos PPTP"))
                docs_field = QLineEdit(
                    self.library_sources.get("pptp_docs", "")
                )
                docs_row.addWidget(docs_field, 1)
                choose_docs = QPushButton("Carpeta…")

                def choose_docs_folder(field=docs_field):
                    """Selecciona una carpeta docs externa para PPTP."""
                    with native_dialogs_on_windows():
                        path = QFileDialog.getExistingDirectory(
                            dialog, "Documentos PPTP", ""
                        )
                    if path:
                        field.setText(path)

                choose_docs.clicked.connect(choose_docs_folder)
                docs_row.addWidget(choose_docs)
                layout.addLayout(docs_row)
                dialog.setProperty("pptp_docs_field", docs_field)
        save = QPushButton("Guardar preferencias")

        def save_preferences() -> None:
            """Persiste biblioteca incluida o ruta externa por módulo."""
            sources = {
                "quality_assurance": self.library_sources["quality_assurance"],
            } if (
                "quality_assurance" not in libraries and "quality_assurance" in self.library_sources
            ) else {}
            for module in libraries:
                selector, field = dialog.property(f"library_{module}")
                if selector.currentIndex() == 1:
                    path = field.text().strip()
                    if not path or not Path(path).is_file():
                        QMessageBox.critical(
                            dialog,
                            "Biblioteca no válida",
                            f"Selecciona un ZIP válido para {module}.",
                        )
                        return
                    sources[module] = path
            docs_field = dialog.property("pptp_docs_field")
            if docs_field is not None and docs_field.text().strip():
                if not Path(docs_field.text().strip()).is_dir():
                    QMessageBox.critical(
                        dialog,
                        "Documentos PPTP",
                        "La carpeta de documentos PPTP no es válida.",
                    )
                    return
                sources["pptp_docs"] = docs_field.text().strip()
            self.library_sources = sources
            try:
                self.library_preferences_path.write_text(
                    json.dumps(sources, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except OSError as exc:
                QMessageBox.critical(dialog, "Bibliotecas", str(exc))
                return
            dialog.accept()

        save.clicked.connect(save_preferences)
        layout.addWidget(save)
        close = QPushButton("Cerrar")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _read_library_preferences(self) -> dict[str, str]:
        """Lee rutas externas de bibliotecas configuradas para este equipo."""
        try:
            data = json.loads(
                self.library_preferences_path.read_text(encoding="utf-8")
            )
            if not isinstance(data, dict):
                raise ValueError("Se esperaba un objeto de rutas.")
            return {
                str(key): str(value)
                for key, value in data.items()
                if isinstance(value, str)
            }
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            return {}

    def _start_collaboration(self) -> None:
        """Inicia vigilancia y renovación de locks para la carpeta activa."""
        if self.project_store is None:
            return
        self.project_watcher = CollaborativeWatchService(self.project_store)
        self.project_watcher.setParent(self)
        self.project_watcher.files_changed.connect(self._external_files_changed)
        self.project_watcher.presence_changed.connect(
            self._collaborators_changed
        )
        self.project_watcher.start()
        self._lock_timer.start()
        self._presence_timer.start()
        self._publish_presence()

    def _stop_collaboration(self) -> None:
        """Detiene vigilancia y libera bloqueos propios."""
        if self.project_watcher is not None:
            self.project_watcher.leave(self.collaboration_session_id)
            self.project_watcher.stop()
            self.project_watcher = None
        self._lock_timer.stop()
        self._presence_timer.stop()
        self.collaborators = []
        if hasattr(self, "_collaboration_presence"):
            self._collaboration_presence.setVisible(False)
        for handle in self._active_item_locks.values():
            self.lock_manager.release(handle)
        self._active_item_locks.clear()

    def _renew_item_locks(self) -> None:
        """Renueva los locks activos y avisa si otro usuario tomó uno."""
        lost = []
        for lock_key, handle in list(self._active_item_locks.items()):
            renewed, message = self.lock_manager.renew(handle)
            if not renewed:
                lost.append(lock_key)
                QMessageBox.warning(
                    self, "Bloqueo perdido", f"{message}\nGuarda con precaución."
                )
        for lock_key in lost:
            self._active_item_locks.pop(lock_key, None)

    def _publish_presence(self) -> None:
        """Renueva apodo y equipo en la carpeta compartida."""
        if self.project_watcher is not None:
            self.project_watcher.heartbeat(
                self.collaboration_session_id,
                self.collaboration_nickname,
                self.lock_manager.host,
            )

    def _collaborators_changed(self, people: list[dict[str, str]]) -> None:
        """Actualiza contador, apodos y avisos del estado colaborativo."""
        self.collaborators = people
        count = len(people)
        names = ", ".join(
            person["nickname"] for person in people
        ) or "Sin participantes"
        self._collaboration_presence_text.setText(
            f"{count} colaborador{'es' if count != 1 else ''} · {names}"
        )
        self._collaboration_presence.setToolTip(
            "Participantes activos:\n" + "\n".join(
                f"{person['nickname']} ({person['host']})"
                for person in people
            )
        )
        self._collaboration_presence.setVisible(count > 1)

    def _acquire_item_lock(
        self, item: ProjectItem, scope: str = "general"
    ) -> bool:
        """Adquiere el lock de una partida del proyecto colaborativo."""
        if self.project_store is None:
            return True
        handle, message = self.lock_manager.acquire(
            self.project_store.item_path(item.storage_id), scope
        )
        if handle is None:
            QMessageBox.warning(
                self, "Partida en edición", message
            )
            return False
        self._active_item_locks[item.storage_id, scope] = handle
        return True

    def _release_item_lock(
        self, storage_id: str, scope: str = "general"
    ) -> None:
        """Libera el lock de una partida tras cerrar su editor."""
        handle = self._active_item_locks.pop((storage_id, scope), None)
        if handle is not None:
            self.lock_manager.release(handle)

    def _external_files_changed(self, paths: list[Path]) -> None:
        """Recarga partidas remotas sin tocar archivos bloqueados localmente."""
        if self.project_store is None:
            return
        item_updates = []
        structural = False
        locks_changed = False
        for path in paths:
            if path.suffix == ".lock":
                locks_changed = True
                continue
            if path.parent.name == "partidas" and path.suffix == ".json":
                storage_id = path.stem.removeprefix("part_")
                if any(
                    key[0] == storage_id
                    for key in self._active_item_locks
                ):
                    continue
                try:
                    item_updates.append(self.project_store.load_item(storage_id))
                except (OSError, ValueError):
                    structural = True
            elif path.suffix != ".lock":
                structural = True
        if item_updates:
            by_id = {item.storage_id: index for index, item in enumerate(self.budget_items)}
            for item in item_updates:
                index = by_id.get(item.storage_id)
                if index is not None:
                    self.budget_items[index] = item
            self.refresh_budget_tree()
            if not self.is_dirty:
                self._reset_history(saved=True)
            self._set_status("Partidas actualizadas por otro colaborador.")
        if structural:
            self._set_status(
                "El proyecto compartido cambió. Guarda o recarga para resolver la actualización."
            )
        if locks_changed:
            self._refresh_item_lock_icons()

    def _refresh_item_lock_icons(self) -> None:
        """Muestra qué partidas están siendo editadas por otra persona."""
        if self.project_store is None:
            return
        lock_icon = QIcon.fromTheme(
            "system-lock-screen",
            self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton),
        )
        empty_icon = QIcon()
        locks: dict[str, str] = {}
        folder = self.project_store.root / "partidas"
        if folder.is_dir():
            for path in folder.glob("part_*.lock"):
                storage_id = path.stem.removeprefix("part_").split(".", 1)[0]
                scope = (
                    path.stem.split(".", 1)[1]
                    if "." in path.stem else "general"
                )
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    locks[storage_id] = (
                        f"En edición por {data.get('user', 'otro usuario')} "
                        f"({scope})"
                        f" · {data.get('host', '')}"
                    )
                except (OSError, UnicodeError, json.JSONDecodeError):
                    locks[storage_id] = "Bloqueo no válido; se renovará al editar"
        iterator = QTreeWidgetItemIterator(self.budget_tree)
        while iterator.value():
            row = iterator.value()
            if row.data(0, ROW_KIND) == "item":
                item_index = int(row.data(0, ROW_DATA))
                storage_id = self.budget_items[item_index].storage_id
                row.setIcon(0, lock_icon if storage_id in locks else empty_icon)
                row.setToolTip(0, locks.get(storage_id, ""))
            iterator += 1

    def _confirm_project_change(self) -> bool:
        """Ofrece guardar antes de sustituir o cerrar el proyecto actual."""
        if not self.is_dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Cambios sin guardar",
            "Hay cambios sin guardar. ¿Quieres guardarlos?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        return answer != QMessageBox.StandardButton.Save or self.save_project()

    def _remember_recent_project(self, path: Path) -> None:
        """Añade el proyecto al historial persistente."""
        resolved = path.resolve()
        self.recent_projects = [resolved] + [
            previous for previous in self.recent_projects if previous != resolved
        ][:4]
        self._write_recent_paths(self.recent_projects_path, self.recent_projects)
        self._refresh_recent_menu()

    def _refresh_recent_menu(self) -> None:
        """Reconstruye el menú de proyectos recientes."""
        menu = self.recent_menu
        menu.clear()
        if not self.recent_projects:
            menu.addAction("(No hay proyectos recientes)").setEnabled(False)
            return
        for path in self.recent_projects:
            if path.is_file() or project_directory(path):
                action = menu.addAction(str(path))
                action.triggered.connect(
                    lambda checked=False, selected=path: self._open_recent_project(selected)
                )

    def _refresh_recent_reference_menu(self) -> None:
        """Reconstruye las bases de referencia recientes del menú Archivo."""
        menu = self.recent_reference_menu
        menu.clear()
        if not self.recent_reference_bases:
            menu.addAction("(No hay bases de referencia recientes)").setEnabled(False)
            return
        for path in self.recent_reference_bases:
            action = menu.addAction(str(path))
            action.triggered.connect(
                lambda checked=False, selected=path: self._load_reference_file(selected)
            )

    def _open_recent_project(self, path: Path) -> None:
        """Abre un proyecto reciente tras proteger cambios pendientes."""
        if self._confirm_project_change():
            if project_directory(path):
                self._load_collaborative_project(path)
            else:
                self._load_project_file(path)

    def open_latest_project(self) -> None:
        """Abre el último proyecto utilizado solo si su ruta sigue disponible."""
        if self.recent_projects and self.recent_projects[0].exists():
            self._open_recent_project(self.recent_projects[0])

    def _read_recent_paths(self, path: Path, maximum: int) -> list[Path]:
        """Lee rutas absolutas válidas y limita el historial."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("Se esperaba una lista de rutas.")
            return list(dict.fromkeys(Path(value) for value in data if isinstance(value, str)))[:maximum]
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            QMessageBox.warning(self, "Historial", f"No se pudo leer el historial:\n{exc}")
            return []

    @staticmethod
    def _write_recent_paths(path: Path, values: list[Path]) -> None:
        """Guarda un historial normalizado sin interrumpir la edición."""
        try:
            path.write_text(
                json.dumps([str(value) for value in values], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            QApplication.instance().beep()
            print(f"No se pudo guardar el historial {path}: {exc}", file=sys.stderr)

    def _read_report_settings(self) -> ReportSettings:
        """Lee la configuración común de informes."""
        try:
            return ReportSettings.from_dict(
                json.loads(self.report_settings_path.read_text(encoding="utf-8"))
            )
        except FileNotFoundError:
            return ReportSettings()
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            QMessageBox.warning(self, "Configuración", str(exc))
            return ReportSettings()

    def _read_language_preference(self) -> str:
        """Lee el idioma global conservando español ante datos inválidos."""
        try:
            data = json.loads(self.preferences_path.read_text(encoding="utf-8"))
            code = data.get("language") if isinstance(data, dict) else None
            if code not in LANGUAGES:
                raise ValueError("El idioma guardado no es válido.")
            return str(code)
        except FileNotFoundError:
            return "es"
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Preferencias de idioma",
                f"No se pudieron leer las preferencias; se usará español:\n{exc}",
            )
            return "es"

    def _read_collaboration_nickname(self) -> str:
        """Lee el apodo global o propone el usuario del sistema."""
        try:
            data = json.loads(
                self.preferences_path.read_text(encoding="utf-8")
            )
            value = data.get("collaboration_nickname") if isinstance(data, dict) else None
            if isinstance(value, str) and value.strip():
                return value.strip()[:40]
        except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
            pass
        return self.lock_manager.user[:40]

    def _read_theme_preference(self) -> str:
        """Lee el tema global y usa Sistema ante datos ausentes o inválidos."""
        try:
            data = json.loads(self.preferences_path.read_text(encoding="utf-8"))
            theme = data.get("theme") if isinstance(data, dict) else None
            return theme if theme in THEMES else "system"
        except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
            return "system"

    def _save_language_preference(self, language: str) -> bool:
        """Guarda el idioma global de forma atómica."""
        if language not in LANGUAGES:
            return False
        return self._save_global_preferences(language=language)

    def _save_theme_preference(self, theme: str) -> bool:
        """Guarda y aplica inmediatamente el tema global."""
        if theme not in THEMES:
            return False
        if not self._save_global_preferences(theme=theme):
            return False
        apply_theme(QApplication.instance(), theme)
        self.theme = theme
        self._set_status("Tema de la interfaz cambiado.")
        return True

    def _save_global_preferences(
        self,
        *,
        language: str | None = None,
        theme: str | None = None,
        collaboration_nickname: str | None = None,
    ) -> bool:
        """Actualiza preferencias globales sin borrar las demás claves."""
        try:
            current = json.loads(self.preferences_path.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                current = {}
        except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
            current = {}
        if language is not None:
            current["language"] = language
        if theme is not None:
            current["theme"] = theme
        if collaboration_nickname is not None:
            current["collaboration_nickname"] = collaboration_nickname
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.preferences_path.parent,
                suffix=".tmp",
                delete=False,
            ) as output:
                temporary = Path(output.name)
                json.dump(current, output, ensure_ascii=False, indent=2)
                output.write("\n")
            os.replace(temporary, self.preferences_path)
            temporary = None
        except OSError as exc:
            QMessageBox.critical(self, "No se pudo guardar la preferencia", str(exc))
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        if language is not None:
            self.language = language
            set_language(language)
            apply_button_language(QApplication.instance())
            self._set_status("Idioma cambiado.")
        if collaboration_nickname is not None:
            self.collaboration_nickname = collaboration_nickname
        return True

    def open_report_settings(self, *, project_standards: bool = False) -> None:
        """Abre la configuración general con sus pestañas completas."""
        try:
            dialog = SettingsDialog(
                self,
                self.report_settings,
                self._project_title(),
                self.language,
                self._save_language_preference,
                self.theme,
                self._save_theme_preference,
            )
        except ValueError as exc:
            QMessageBox.critical(self, "Configuración", str(exc))
            return
        if project_standards:
            dialog.tabs.setCurrentWidget(dialog.standards_tab)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not self._save_report_settings(dialog.values()):
            self.open_report_settings(project_standards=project_standards)

    def _save_report_settings(self, data: dict) -> bool:
        """Valida, persiste y aplica la configuración del proyecto."""
        try:
            title = data.get("project_title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("El título del proyecto no puede estar vacío.")
            settings = ReportSettings.from_dict({
                key: value for key, value in data.items() if key != "project_title"
            })
            defaults = settings.to_dict()
            for key in ("text_styles", "project_disciplines", "document_standards"):
                defaults.pop(key)
            self.report_settings_path.write_text(
                json.dumps(defaults, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.critical(
                self, "No se pudo guardar la configuración", str(exc)
            )
            return False
        self.default_report_settings = ReportSettings.from_dict(defaults)
        self.report_settings = ReportSettings.from_dict(settings.to_dict())
        self.project_title = title.strip()
        for item in self.budget_items:
            item.set_indirect_costs(settings.indirect_costs)
        self.refresh_budget_tree()
        selected = self.selected_budget_index
        self._show_item_details(
            self.budget_items[selected] if selected is not None else None
        )
        self._mark_dirty()
        if self.project_path is not None and not self.save_project():
            return False
        self._set_status("Configuración de informes guardada.")
        return True

    def _document_export_initial_path(
        self, filename: str, document_section: str,
    ) -> Path | None:
        """Obtiene la ruta inicial y muestra errores del registro documental."""
        try:
            return document_save_initial_path(self, filename, document_section)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Estructura documental",
                f"No se puede consultar la ruta de la entrega documental:\n{exc}",
            )
            return None

    def export_budget_ods(self) -> None:
        """Exporta presupuesto y mediciones a una hoja ODS."""
        if not self.budget_items:
            QMessageBox.information(self, "Presupuesto vacío", "No hay partidas que exportar.")
            return
        initial_path = self._document_export_initial_path("presupuesto.ods", "DOC04")
        if initial_path is None:
            return
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getSaveFileName(
                self, translate("Exportar presupuesto", source_language="es"),
                str(initial_path), "ODS (*.ods)",
            )
        if not path:
            return
        try:
            write_ods(Path(path), [
                {
                    "name": "Presupuesto",
                    "rows": [
                        ["Capítulo", "Código", "Ud", "Descripción", "Medición", "Precio", "Importe"],
                        *[
                            [
                                format_chapter_code(item.chapter), item.code, item.unit,
                                item.text or item.summary, item.measurement,
                                item.unit_price, item.import_total,
                            ]
                            for item in self.budget_items
                        ],
                    ],
                    "header": True,
                    "chapter_columns": (0,),
                    "number_formats": {4: 4, 5: 2, 6: 2},
                },
                self._economic_detail_sheet(),
            ])
        except (OSError, ValueError, ImportError) as exc:
            QMessageBox.critical(self, "No se pudo exportar", str(exc))
            return
        self._set_status(f"Presupuesto exportado a {path}")

    def export_budget_csv(self) -> None:
        """Exporta presupuesto y mediciones a un CSV."""
        self.export_economic_report_ods("Presupuesto mediciones", "csv")

    def export_budget_bc3(self) -> None:
        """Exporta el presupuesto actual a FIEBDC-3."""
        if not self.budget_items:
            QMessageBox.information(self, "Presupuesto vacío", "No hay partidas que exportar.")
            return
        initial_path = self._document_export_initial_path("presupuesto.bc3", "DOC04")
        if initial_path is None:
            return
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getSaveFileName(
                self, translate("Exportar presupuesto", source_language="es"),
                str(initial_path), "BC3 (*.bc3)",
            )
        if not path:
            return
        try:
            write_budget_bc3(Path(path), self)
        except (OSError, ValueError, UnicodeError) as exc:
            QMessageBox.critical(self, "No se pudo exportar", str(exc))
            return
        self._set_status(f"Presupuesto exportado a {path}")

    @staticmethod
    def _write_spreadsheet(path: Path, sheets: list[dict], file_format: str) -> None:
        """Escribe las hojas en ODS o en un CSV con una columna de hoja si hay varias."""
        if file_format == "ods":
            write_ods(path, sheets)
        elif file_format == "csv":
            with path.open("w", encoding="utf-8-sig", newline="") as output:
                writer = csv.writer(output, delimiter=";")
                for sheet in sheets:
                    for index, row in enumerate(sheet["rows"]):
                        prefix = ["Hoja" if index == 0 else sheet["name"]] if len(sheets) > 1 else []
                        writer.writerow([*prefix, *row])
        else:
            raise ValueError(f"Formato de exportación desconocido: {file_format}")

    def _economic_detail_sheet(self, include_components: bool = False) -> dict:
        """Prepara las partidas agrupadas para el formato económico ODS."""
        chapters = list(dict.fromkeys([
            *self.chapter_order, *(item.chapter for item in self.budget_items),
        ]))
        groups = [
            (code, self._chapter_title(code),
             [item for item in self.budget_items if item.chapter == code])
            for code in chapters
        ]
        return economic_detail_sheet(
            [group for group in groups if group[2]],
            self._report_components if include_components else None,
            self._budget_concept_type if include_components else None,
        )

    def export_measurements_csv(self) -> None:
        """Exporta las mediciones editables a CSV."""
        if not self.budget_items:
            QMessageBox.information(self, "Presupuesto vacío", "No hay mediciones que exportar.")
            return
        initial_path = self._document_export_initial_path("mediciones.csv", "DOC04")
        if initial_path is None:
            return
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getSaveFileName(
                self, translate("Exportar mediciones", source_language="es"),
                str(initial_path), "CSV (*.csv)",
            )
        if not path:
            return
        try:
            with Path(path).open("w", encoding="utf-8-sig", newline="") as output:
                writer = csv.writer(output, delimiter=";")
                writer.writerow(("Código", "Comentario", "Uds", "Longitud", "Anchura", "Altura", "K", "Parcial"))
                for item in self.budget_items:
                    for line in item.measurement_lines:
                        writer.writerow((
                            item.code, line.comment, line.units, line.length,
                            line.width, line.height, line.k, line.partial,
                        ))
        except OSError as exc:
            QMessageBox.critical(self, "No se pudo exportar", str(exc))
            return
        self._set_status(f"Mediciones exportadas a {path}")

    def export_resource_report(self, report: str, file_format: str = "ods") -> None:
        """Exporta recursos o descompuestos del presupuesto a ODS o CSV."""
        if not self.budget_items:
            QMessageBox.information(
                self, "Presupuesto vacío", "No hay partidas que exportar."
            )
            return
        initial_path = self._document_export_initial_path(f"{report}.{file_format}", "DOC04")
        if initial_path is None:
            return
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getSaveFileName(
                self,
                translate(f"Exportar {report.lower()}", source_language="es"),
                str(initial_path),
                (f"{translate('Hoja ODS', source_language='es')} (*.ods)"
                 if file_format == "ods" else "CSV (*.csv)"),
            )
        if not path:
            return
        if report == "Descompuestos" and file_format == "ods":
            try:
                write_ods(Path(path), [self._economic_detail_sheet(include_components=True)])
            except (ImportError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "No se pudo exportar", str(exc))
                return
            self._set_status(f"{report} exportados a {path}")
            return
        resources = report == "Recursos"
        headers = (
            ["Código", "Tipo", "Ud", "Resumen", "Precio", "Fuente", "Medición"]
            if resources
            else [
                "Partida", "Recurso", "Tipo", "Ud", "Resumen",
                "Rendimiento", "Precio", "Importe", "Fuente",
            ]
        )
        rows = [headers]
        row_groups = []
        grouped = {}
        try:
            for item_index, item in enumerate(self.budget_items):
                for concept, quantity, price in self._report_components(item):
                    kind = self._budget_concept_type(item, concept.code)
                    type_label = {
                        "%": "%", "1": "MO", "2": "MAQ", "3": "MAT"
                    }.get(kind, "AUX")
                    if resources:
                        key = (
                            concept.code, type_label, concept.unit,
                            concept.summary, price, item.source,
                        )
                        grouped[key] = grouped.get(key, Decimal(0)) + (
                            Decimal(str(item.measurement)) * Decimal(str(quantity))
                        )
                    else:
                        rows.append((
                            item.code,
                            concept.code,
                            type_label,
                            concept.unit,
                            concept.summary,
                            quantity,
                            price,
                            round_half_up(
                                Decimal(str(quantity)) * Decimal(str(price))
                            ),
                            item.source,
                        ))
                        row_groups.append(item_index)
            if resources:
                rows.extend((*key, float(value)) for key, value in grouped.items())
            self._write_spreadsheet(
                Path(path),
                [{
                    "name": report,
                    "rows": rows,
                    "header": True,
                    "band_column": None if resources else 0,
                    "row_groups": None if resources else row_groups,
                    "repeat_columns": () if resources else (0,),
                    "number_formats": (
                        {4: 2, 6: 4} if resources else {5: 4, 6: 2, 7: 2}
                    ),
                }],
                file_format,
            )
        except (ImportError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "No se pudo exportar", str(exc))
            return
        self._set_status(f"{report} exportados a {path}")

    def export_economic_report_csv(self) -> None:
        """Permite seleccionar un informe económico y exportarlo a CSV."""
        self.export_economic_report_ods(file_format="csv")

    def export_economic_report_ods(
        self, report: str | None = None, file_format: str = "ods",
    ) -> None:
        """Exporta cualquiera de los informes económicos a ODS o CSV."""
        if not self.budget_items:
            QMessageBox.information(self, "Presupuesto vacío", "No hay partidas que exportar.")
            return
        if report is None:
            report, accepted = QInputDialog.getItem(
                self,
                translate(f"Exportar informe económico a {file_format.upper()}", source_language="es"),
                translate("Selecciona el informe", source_language="es"),
                [*REPORT_NAMES, "Recursos"],
                0,
                False,
            )
            if not accepted:
                return
        if report == "Recursos":
            self.export_resource_report(report, file_format)
            return
        if report not in REPORT_NAMES:
            raise ValueError(f"Tipo de informe económico desconocido: {report}")

        initial_path = self._document_export_initial_path(f"{report}.{file_format}", "DOC04")
        if initial_path is None:
            return
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getSaveFileName(
                self,
                translate(f"Exportar {report.lower()}", source_language="es"),
                str(initial_path),
                (f"{translate('Hoja ODS', source_language='es')} (*.ods)"
                 if file_format == "ods" else "CSV (*.csv)"),
            )
        if not path:
            return

        if file_format == "ods" and report in ("Mediciones", "Descompuestos"):
            try:
                write_ods(Path(path), [
                    self._economic_detail_sheet(include_components=report == "Descompuestos")
                ])
            except (ImportError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "No se pudo exportar", str(exc))
                return
            self._set_status(f"{report} exportado a {path}")
            return

        chapters = list(dict.fromkeys([
            *self.chapter_order,
            *(item.chapter for item in self.budget_items),
        ]))
        groups = [
            (code, [item for item in self.budget_items if item.chapter == code])
            for code in chapters
        ]
        groups = [(code, items) for code, items in groups if items]
        sheets = []

        if report == "Mediciones":
            rows = [[
                "Capítulo", "Nombre capítulo", "Código", "Partida", "Ud",
                "Comentario", "Uds", "Longitud", "Anchura", "Altura", "K", "Parcial",
            ]]
            row_groups = []
            for item_index, item in enumerate(self.budget_items):
                for line in item.measurement_lines:
                    rows.append([
                        format_chapter_code(item.chapter), self._chapter_title(item.chapter),
                        item.code, item.summary, item.unit, line.comment, line.units,
                        line.length, line.width, line.height, line.k, line.partial,
                    ])
                    row_groups.append(item_index)
                rows.append([
                    format_chapter_code(item.chapter), self._chapter_title(item.chapter),
                    item.code, item.summary, item.unit, "MEDICIÓN TOTAL",
                    None, None, None, None, None, item.measurement,
                ])
                row_groups.append(item_index)
            sheets.append({
                "name": "Mediciones",
                "rows": rows,
                "header": True,
                "chapter_columns": (0, 1),
                "band_column": 2,
                "row_groups": row_groups,
                "repeat_columns": (2, 3, 4),
                "number_formats": {6: 4, 7: 4, 8: 4, 9: 4, 10: 4, 11: 4},
            })
        elif report == "Presupuesto mediciones":
            sheets.extend([
                {
                    "name": "Presupuesto",
                    "rows": [
                        ["Capítulo", "Código", "Ud", "Descripción", "Medición", "Precio", "Importe"],
                        *[
                            [
                                format_chapter_code(item.chapter), item.code, item.unit,
                                item.text or item.summary, item.measurement,
                                item.unit_price, item.import_total,
                            ]
                            for item in self.budget_items
                        ],
                    ],
                    "header": True,
                    "chapter_columns": (0,),
                    "number_formats": {4: 4, 5: 2, 6: 2},
                },
                {
                    "name": "Mediciones",
                    "rows": [
                        ["Código", "Comentario", "Uds", "Largo", "Ancho", "Alto", "K", "Parcial"],
                        *[
                            [
                                item.code, line.comment, line.units, line.length,
                                line.width, line.height, line.k, line.partial,
                            ]
                            for item in self.budget_items
                            for line in item.measurement_lines
                        ],
                    ],
                    "header": True,
                    "band_column": 0,
                    "row_groups": [
                        index for index, item in enumerate(self.budget_items)
                        for _line in item.measurement_lines
                    ],
                    "repeat_columns": (0,),
                    "number_formats": {2: 4, 3: 4, 4: 4, 5: 4, 6: 4, 7: 4},
                },
            ])
        elif report == "Descompuestos":
            rows = [[
                "Partida", "Recurso", "Tipo", "Ud", "Resumen",
                "Rendimiento", "Precio", "Importe", "Fuente",
            ]]
            row_groups = []
            try:
                for item_index, item in enumerate(self.budget_items):
                    for concept, quantity, price in self._report_components(item):
                        kind = self._budget_concept_type(item, concept.code)
                        type_label = {"%": "%", "1": "MO", "2": "MAQ", "3": "MAT"}.get(kind, "AUX")
                        rows.append([
                            item.code, concept.code, type_label, concept.unit, concept.summary,
                            quantity, price, round_half_up(Decimal(str(quantity)) * Decimal(str(price))),
                            item.source,
                        ])
                        row_groups.append(item_index)
            except (ImportError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "No se pudo exportar", str(exc))
                return
            sheets.append({
                "name": "Descompuestos", "rows": rows, "header": True,
                "band_column": 0,
                "row_groups": row_groups,
                "repeat_columns": (0,),
                "number_formats": {5: 4, 6: 2, 7: 2},
            })
        elif report == "Materiales":
            try:
                _auxiliaries, materials = _collect_report_resources(self)
            except (ImportError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "No se pudo exportar", str(exc))
                return
            rows = [["Código", "Cantidad", "Ud", "Resumen", "Precio/ud.", "Importe"]]
            grouped = {}
            for concept, quantity, price in materials.values():
                prefix = concept.code[:3]
                if prefix not in grouped:
                    grouped[prefix] = [Decimal(0), []]
                amount = money(quantity * Decimal(str(price)))
                grouped[prefix][0] += amount
                grouped[prefix][1].append([
                    concept.code, quantity, concept.unit, concept.summary, price, amount,
                ])
            total = Decimal(0)
            for prefix, (subtotal, entries) in grouped.items():
                rows.extend(entries)
                rows.append(["", None, "", f"Grupo {prefix}", None, subtotal])
                total += subtotal
            rows.append(["", None, "", "TOTAL", None, total])
            sheets.append({
                "name": "Materiales", "rows": rows, "header": True,
                "number_formats": {1: 3, 4: 2, 5: 2},
            })
        elif report == "Precios Auxiliares":
            try:
                auxiliaries, _materials = _collect_report_resources(self)
            except (ImportError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "No se pudo exportar", str(exc))
                return
            rows = [[
                "Auxiliar", "Recurso", "Tipo", "Ud", "Resumen",
                "Rendimiento", "Precio", "Importe",
            ]]
            row_groups = []
            for item_index, (concept, price, components) in enumerate(auxiliaries.values()):
                if not components:
                    rows.append([concept.code, "", "", concept.unit, concept.summary, None, None, price])
                    row_groups.append(item_index)
                for child, quantity, child_price in components:
                    child_type = {"1": "MO", "2": "MAQ", "3": "MAT"}.get(
                        child.ctype, "AUX",
                    )
                    rows.append([
                        concept.code, child.code, child_type, child.unit, child.summary,
                        quantity, child_price,
                        round_half_up(Decimal(str(quantity)) * Decimal(str(child_price))),
                    ])
                    row_groups.append(item_index)
                rows.append([concept.code, "", "", "", "COSTE UNITARIO TOTAL", None, None, price])
                row_groups.append(item_index)
            sheets.append({
                "name": "Precios auxiliares", "rows": rows, "header": True,
                "band_column": 0,
                "row_groups": row_groups,
                "repeat_columns": (0,),
                "number_formats": {5: 4, 6: 2, 7: 2},
            })
        elif report == "Presupuesto resumen":
            pem = sum((money(item.import_total) for item in self.budget_items), Decimal(0))
            rows = [["Capítulo", "Resumen", "Importe", "%"]]
            for code, items in groups:
                amount = sum((money(item.import_total) for item in items), Decimal(0))
                percent = amount * 100 / pem if pem else Decimal(0)
                rows.append([format_chapter_code(code), self._chapter_title(code), amount, percent])
            totals = budget_totals(float(pem), self.report_settings)
            rows.extend([
                ["", "PRESUPUESTO DE EJECUCIÓN MATERIAL", totals["pem"], None],
                ["", f"{self.report_settings.general_expenses:g} % Gastos generales", totals["general_expenses"], None],
                ["", f"{self.report_settings.industrial_profit:g} % Beneficio industrial", totals["industrial_profit"], None],
                ["", "Suma", totals["additions"], None],
                ["", "PRESUPUESTO BASE DE LICITACIÓN SIN IVA", totals["taxable"], None],
                ["", f"{self.report_settings.vat:g} % IVA", totals["vat"], None],
                ["", "PRESUPUESTO BASE DE LICITACIÓN", totals["total"], None],
            ])
            sheets.append({
                "name": "Presupuesto resumen", "rows": rows, "header": True,
                "number_formats": {2: 2, 3: 2},
            })
        else:
            price_one = [["Capítulo", "Código", "Ud", "Resumen", "Precio unitario", "Precio en letras"]]
            price_two = [["Capítulo", "Partida", "Código recurso", "Tipo", "Ud", "Resumen", "Rendimiento", "Precio", "Importe"]]
            row_groups = []
            item_index = 0
            try:
                for code, items in groups:
                    chapter_label = " — ".join(filter(None, (
                        format_chapter_code(code), self._chapter_title(code),
                    )))
                    for item in items:
                        price_one.append([
                            chapter_label, item.code, item.unit, item.summary, item.unit_price,
                            amount_in_words(
                                item.unit_price, self.report_settings.currency,
                                self.report_settings.custom_currency,
                            ),
                        ])
                        components = self._report_components(item)
                        if not components:
                            price_two.append([
                                chapter_label, item.code, "", "", item.unit, item.summary,
                                None, item.unit_price, item.unit_price,
                            ])
                            row_groups.append(item_index)
                        for concept, quantity, price in components:
                            kind = self._budget_concept_type(item, concept.code)
                            type_label = {"1": "Mano de obra", "2": "Maquinaria", "3": "Materiales"}.get(
                                kind, "Resto de obra y costes complementarios",
                            )
                            price_two.append([
                                chapter_label, item.code, concept.code, type_label, concept.unit,
                                concept.summary, quantity, price,
                                round_half_up(Decimal(str(quantity)) * Decimal(str(price))),
                            ])
                            row_groups.append(item_index)
                        item_index += 1
            except (ImportError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "No se pudo exportar", str(exc))
                return
            sheets.extend([
                {
                    "name": "Precios 1", "rows": price_one, "header": True,
                    "chapter_columns": (0,),
                    "number_formats": {4: 2},
                },
                {
                    "name": "Precios 2", "rows": price_two, "header": True,
                    "chapter_columns": (0,),
                    "band_column": 1,
                    "row_groups": row_groups,
                    "repeat_columns": (1,),
                    "number_formats": {6: 4, 7: 2, 8: 2},
                },
            ])

        try:
            if report == "Presupuesto mediciones" and file_format == "ods":
                sheets[1] = self._economic_detail_sheet()
            self._write_spreadsheet(Path(path), sheets, file_format)
        except (ImportError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "No se pudo exportar", str(exc))
            return
        self._set_status(f"{report} exportado a {path}")

    def generate_report(self, report: str) -> None:
        """Genera uno de los informes PDF u ODT disponibles."""
        if not self.budget_items:
            QMessageBox.information(self, "Presupuesto vacío", "No hay partidas para informar.")
            return
        selection = get_document_save_path(
            self,
            f"Guardar informe: {report}",
            f"{report}.pdf",
            document_section="DOC04",
        )
        if selection is None:
            return
        target, output_format = selection
        try:
            if output_format == "odt":
                write_report_odt(self, report, target)
            else:
                write_pdf(self, report, target)
        except (ImportError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "No se pudo generar el informe", str(exc))
            return
        self._set_status(f"Informe guardado: {target}")
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except OSError:
            pass

    def open_repository(self) -> None:
        """Abre el repositorio del proyecto en el navegador."""
        self._open_web_page(
            REPOSITORY_URL, "Repositorio", "Repositorio abierto en el navegador."
        )

    def open_reference_search(self, kind: str) -> None:
        """Abre o reutiliza cada buscador NTP/UNE."""
        from reference_search_qt import ReferenceSearchWindowQt

        for window in self._project_windows:
            if (
                isinstance(window, ReferenceSearchWindowQt)
                and window.kind == kind
                and window.isVisible()
            ):
                window.raise_()
                return
        try:
            entries = load_reference_entries(kind)
        except ValueError as exc:
            QMessageBox.critical(self, f"Buscador de {kind}", str(exc))
            return
        window = ReferenceSearchWindowQt(self, kind, entries)
        self._project_windows.append(window)
        window.show()

    def _open_web_page(
        self, url: str, title: str, success_status: str
    ) -> bool:
        """Abre una URL HTTPS validada y reporta errores."""
        from urllib.parse import urlsplit

        if urlsplit(url).scheme not in {"http", "https"}:
            QMessageBox.critical(self, title, "La dirección no es válida.")
            return False
        try:
            if not webbrowser.open(url):
                raise OSError("El navegador no aceptó la solicitud.")
        except (OSError, ValueError) as exc:
            QMessageBox.critical(
                self, title, f"No se pudo abrir el navegador:\n{exc}"
            )
            return False
        self._set_status(success_status)
        return True

    def open_donation_page(self) -> None:
        """Abre la página de apoyo al proyecto."""
        self._open_web_page(
            BUY_ME_A_COFFEE_URL,
            "Apoyar el proyecto",
            "Página de apoyo abierta en el navegador.",
        )

    def show_license_info(self) -> None:
        """Muestra licencia MIT y responsabilidad técnica."""
        QMessageBox.information(
            self,
            "Licencia MIT y responsabilidad",
            "Software libre · Licencia MIT\n\n"
            "El software se proporciona «tal cual», sin garantías de ningún tipo. "
            "La persona usuaria debe comprobar datos, cálculos, mediciones, "
            "presupuestos y certificaciones antes de utilizarlos.\n\n"
            "Texto íntegro: https://opensource.org/license/mit",
        )

    def show_about_qt(self) -> None:
        """Muestra el diálogo de información de PySide6."""
        QMessageBox.aboutQt(self, APPLICATION_NAME)
