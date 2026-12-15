"""Interfaz Qt para preparar documentos técnicos de licitación SDA."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import date
import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIntValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QPlainTextEdit, QScrollArea, QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit,
    QVBoxLayout, QWidget,
)

from qt_localization import native_dialogs_on_windows

from . import TOOL_LABEL, settings_directory
from .generation import (
    BILLING_FIELDS, DEFAULT_COMPETENCE, calculate, default_document_names,
    generate, history, import_old_history, load_billing, load_library, load_tariff,
    migrate_library_history, money, number, description, prepare_library,
    save_tariff_revision, validate_document_names,
)
from .zip_library import SdaZipLibrary

LABORATORY_DELIVERY = (
    "La documentación y los resultados de los trabajos se entregarán al técnico responsable "
    "del contrato, quien dará el visto bueno a los trabajos ejecutados. Una vez conformados, "
    "se procederá a la tramitación de la facturación correspondiente."
)


class SdaWindow(QDialog):
    """Edita los datos de un expediente y conserva sus documentos generados."""

    def __init__(self, app, library_path: Path, zip_library: SdaZipLibrary | None = None) -> None:
        """Crea el formulario, la tabla de tarifas y el historial."""
        super().__init__(app)
        self.app = app
        self.zip_library = zip_library
        self.setWindowTitle(TOOL_LABEL)
        self.resize(1250, 800)
        self.library_path = library_path.resolve()
        self.library_settings = settings_directory(app) / "sda_biblioteca.json"
        self.tariff, self.categories, self.delegations, self.template_path = load_library(self.library_path)
        self.tariff_path = self.library_path / "Datos" / "tarifa.csv"
        if self.library_settings.exists():
            try:
                configured = json.loads(self.library_settings.read_text(encoding="utf-8"))
                if self.zip_library is not None and configured.get("plantilla_zip"):
                    name = configured["plantilla_zip"]
                    if not isinstance(name, str) or Path(name).name != name:
                        raise ValueError("El nombre de la plantilla SDA no es válido.")
                    selected = self.library_path / "Plantilla" / name
                    if not selected.is_file() or selected.suffix.casefold() != ".odt":
                        raise ValueError(f"No se encuentra la plantilla guardada: {name}")
                    self.template_path = selected
                elif self.zip_library is None and "plantilla" in configured:
                    selected = Path(configured["plantilla"]).resolve()
                    if selected.parent == self.library_path and not selected.exists():
                        selected = self.library_path / "Plantilla" / selected.name
                    if (not selected.is_file() or selected.suffix.casefold() != ".odt"
                            or selected.parent != self.library_path / "Plantilla"):
                        raise ValueError(f"La plantilla no está en la biblioteca seleccionada: {selected}")
                    self.template_path = selected
            except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
                QMessageBox.warning(self, TOOL_LABEL, f"No se puede cargar la plantilla guardada:\n{exc}")
        self.history_destination = self.library_path / "Historial"
        self.legacy_history_destination: Path | None = None
        self.document_destination: Path | None = None
        self.folder_settings = settings_directory(app) / "sda_carpetas.json"
        self._dirty = False
        self._loading = True
        self.fields: dict[str, QLineEdit | QTextEdit | QComboBox] = {}
        self._history: list[tuple[Path, dict]] = []
        self._template_original = self.template_path.read_bytes() if self.zip_library else None
        self._template_editing = False
        self._zip_lock_timer = QTimer(self)
        self._zip_lock_timer.setInterval(60_000)
        self._zip_lock_timer.timeout.connect(self._renew_zip_lock)

        layout = QVBoxLayout(self)
        for label, attr, chooser in (
            ("Biblioteca SDA", "library_label", self._choose_library_folder),
            ("Carpeta de salida (documentos y presupuestos)", "document_label", self._choose_document_destination),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            field = QLineEdit()
            field.setReadOnly(True)
            field.setPlaceholderText("Selecciona una carpeta")
            setattr(self, attr, field)
            if attr == "library_label":
                field.setText(str(self.zip_library.path if self.zip_library else self.library_path))
            row.addWidget(field, 1)
            if attr == "library_label":
                self.library_valid = QLabel("✓ Biblioteca comprobada")
                self.library_valid.setStyleSheet("color: #16803c; font-weight: bold;")
                self.library_valid.setToolTip(
                    "Se han comprobado los archivos necesarios de la biblioteca seleccionada."
                )
                row.addWidget(self.library_valid)
            choose = QPushButton("Elegir carpeta…")
            choose.clicked.connect(chooser)
            row.addWidget(choose)
            if attr == "library_label":
                choose_zip = QPushButton("Elegir ZIP…")
                choose_zip.clicked.connect(self._choose_library_zip)
                row.addWidget(choose_zip)
            layout.addLayout(row)

        template_row = QHBoxLayout()
        template_row.addWidget(QLabel("Plantilla SDA"))
        self.template_label = QLineEdit(self._library_file_label(self.template_path))
        self.template_label.setReadOnly(True)
        template_row.addWidget(self.template_label, 1)
        select_template = QPushButton("Seleccionar plantilla…")
        select_template.clicked.connect(self._choose_template)
        template_row.addWidget(select_template)
        edit_template = QPushButton("Editar plantilla…")
        edit_template.clicked.connect(self._edit_template)
        template_row.addWidget(edit_template)
        self.save_zip_template = QPushButton("Guardar plantilla en ZIP")
        self.save_zip_template.setVisible(self.zip_library is not None)
        self.save_zip_template.clicked.connect(self._save_zip_template)
        template_row.addWidget(self.save_zip_template)
        layout.addLayout(template_row)

        tabs = QTabWidget()
        self.tabs = tabs
        tabs.addTab(self._build_form(), "Datos del contrato")
        tabs.addTab(self._build_tariff(), "Tarifa y presupuesto")
        tabs.addTab(self._build_history(), "Historial")
        layout.addWidget(tabs, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        create = QPushButton("Generar documento…")
        create.clicked.connect(self._generate)
        buttons.addWidget(create)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.close)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self._load_folders()
        self._populate_tariff()
        self._migrate_history(self.library_path, self.zip_library)
        self._refresh_history()
        self._loading = False
        self._update_location_suggestion()
        self._dirty = False
        if self.zip_library is not None:
            self._zip_lock_timer.start()

    def _mark_dirty(self, *_args) -> None:
        """Marca cambios de usuario que todavía no se han generado."""
        if not self._loading:
            self._dirty = True

    def _build_form(self) -> QWidget:
        """Construye los campos editables de la plantilla original."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        form = QFormLayout(panel)
        list_hint = QLabel("Para crear viñetas, comienza cada elemento en una línea nueva con «- ».")
        list_hint.setWordWrap(True)
        form.addRow(list_hint)
        definitions = (
            ("Agno", "Año del expediente", "line"),
            ("Num_expediente", "N.º de expediente", "line"),
            ("Nombre_expediente", "Nombre del expediente", "line"),
            ("Asunto", "Asunto", "line"),
            ("Tipo_de_Contrato", "Tipo de contrato", "type"),
            ("Categoria_SDA", "Categoría SDA", "category"),
            ("Delegacion", "Delegación", "delegation"),
            ("Desglose_del_precio", "Desglose del precio", "line"),
            ("Plazo_de_ejecucion", "Plazo de ejecución", "line"),
            ("aplicaciones_presupuestarias", "Aplicación presupuestaria", "applications"),
            ("acreditacion_competencia", "Acreditación de la competencia municipal", "text"),
            ("Objeto_del_contrato", "Objeto del contrato", "text"),
            ("Lugar_de_Ejecucion", "Lugar de ejecución", "text"),
            ("requisitos_tecnicos", "Requisitos técnicos adicionales (opcional)", "text"),
            ("condiciones_ofertas", "Condiciones de las ofertas (opcional)", "text"),
            ("caracteristicas_lotes", "Características de cada elemento o lote (opcional)", "text"),
            ("mejoras_tecnicas", "Posibles mejoras técnicas (opcional)", "text"),
            ("costes_directos_indirectos", "Costes directos, indirectos y otros gastos (opcional)", "text"),
            ("costes_salariales", "Costes salariales desglosados (opcional)", "text"),
            ("Documentacion_a_presentar", "Documentación a presentar", "text"),
            ("otra_documentacion", "Otra documentación técnica (opcional)", "text"),
            ("Condiciones_especiales_ejecucion", "Condiciones especiales de ejecución", "text"),
            ("Responsable_del_contrato", "Responsable del contrato", "line"),
        )
        for key, label, kind in definitions:
            if kind == "applications":
                group = QWidget()
                group_layout = QVBoxLayout(group)
                group_layout.setContentsMargins(0, 0, 0, 0)
                self.applications = QTableWidget(1, 2)
                self.applications.setHorizontalHeaderLabels(["Número", "Texto"])
                self.applications.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
                self.applications.verticalHeader().setDefaultSectionSize(
                    max(42, self.applications.fontMetrics().height() + 28)
                )
                self.applications.setMinimumHeight(115)
                self.applications.itemChanged.connect(self._mark_dirty)
                group_layout.addWidget(self.applications)
                controls = QHBoxLayout()
                add = QPushButton("Añadir")
                add.clicked.connect(self._add_application)
                controls.addWidget(add)
                remove = QPushButton("Eliminar")
                remove.clicked.connect(self._remove_application)
                controls.addWidget(remove)
                controls.addStretch()
                group_layout.addLayout(controls)
                form.addRow(label, group)
                continue
            if kind == "text":
                widget = QTextEdit()
                widget.setMaximumHeight(95)
                widget.setToolTip(
                    "Para crear una lista con viñetas, escribe cada elemento en una línea "
                    "comenzando por «- »."
                )
                widget.textChanged.connect(self._mark_dirty)
            elif kind in {"type", "delegation", "category"}:
                widget = QComboBox()
                if kind == "type":
                    widget.addItems(["Suministros", "Servicios", "Obras"])
                elif kind == "delegation":
                    widget.setEditable(True)
                    widget.addItems(self.delegations)
                else:
                    widget.setEditable(True)
                widget.currentTextChanged.connect(self._mark_dirty)
            else:
                widget = QLineEdit()
                widget.textChanged.connect(self._mark_dirty)
            self.fields[key] = widget
            form.addRow(label, widget)
        self.fields["Agno"].setText(str(date.today().year))
        self.fields["Agno"].setValidator(QIntValidator(2000, 2100, self))
        self.fields["Desglose_del_precio"].setText("Precios unitarios según tarifa")
        self.fields["acreditacion_competencia"].setPlainText(DEFAULT_COMPETENCE)
        self.fields["Tipo_de_Contrato"].currentTextChanged.connect(self._update_categories)
        self.fields["Categoria_SDA"].currentTextChanged.connect(self._update_location_suggestion)
        self._update_categories()
        scroll.setWidget(panel)
        return scroll

    def _add_application(self) -> None:
        """Añade una aplicación presupuestaria editable."""
        self.applications.insertRow(self.applications.rowCount())
        self._mark_dirty()

    def _remove_application(self) -> None:
        """Elimina la aplicación seleccionada y conserva una fila para editar."""
        row = self.applications.currentRow()
        if row < 0:
            QMessageBox.information(self, TOOL_LABEL, "Selecciona la aplicación que deseas eliminar.")
            return
        self.applications.removeRow(row)
        if not self.applications.rowCount():
            self.applications.insertRow(0)
        self._mark_dirty()

    def _update_categories(self) -> None:
        """Filtra las categorías por el tipo de contrato seleccionado."""
        combo = self.fields["Categoria_SDA"]
        previous = combo.currentText()
        with QSignalBlocker(combo):
            combo.clear()
            for entry in self.categories:
                if entry["tipo"] == self.fields["Tipo_de_Contrato"].currentText():
                    combo.addItem(f'{entry["expediente"]} - {entry["categoria"]}')
                    combo.setItemData(combo.count() - 1, entry["cpvs"], Qt.ItemDataRole.ToolTipRole)
            index = combo.findText(previous)
            if index >= 0:
                combo.setCurrentIndex(index)
        self._update_location_suggestion()

    def _update_location_suggestion(self, *_args) -> None:
        """Sugiere la entrega al responsable para la categoría de laboratorio."""
        if self._loading:
            return
        location = self.fields["Lugar_de_Ejecucion"]
        category = self.fields["Categoria_SDA"].currentText().casefold()
        laboratory = (self.fields["Tipo_de_Contrato"].currentText() == "Servicios"
                      and "servicios de laboratorio" in category)
        current = location.toPlainText().strip()
        if laboratory and not current:
            location.setPlainText(LABORATORY_DELIVERY)
        elif not laboratory and current == LABORATORY_DELIVERY:
            location.clear()

    def _build_tariff(self) -> QWidget:
        """Crea el selector de tarifa, cantidades y parámetros económicos."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        path_row = QHBoxLayout()
        self.tariff_label = QLabel(self._library_file_label(self.tariff_path))
        self.tariff_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_row.addWidget(self.tariff_label, 1)
        folder = QPushButton("Carpeta de biblioteca…")
        folder.clicked.connect(self._choose_library_folder)
        path_row.addWidget(folder)
        library = QPushButton("Editar biblioteca de ensayos…")
        library.clicked.connect(self._edit_library)
        path_row.addWidget(library)
        billing = QPushButton("Datos de facturación…")
        billing.clicked.connect(self._edit_billing)
        path_row.addWidget(billing)
        layout.addLayout(path_row)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar material, ensayo, norma…")
        self.search.textChanged.connect(self._filter_tariff)
        filters.addWidget(self.search, 1)
        self.selected_only = QCheckBox("Solo seleccionadas")
        self.selected_only.toggled.connect(self._filter_tariff)
        filters.addWidget(self.selected_only)
        self.multiple_companies = QCheckBox("Solo ensayos con varias empresas")
        self.multiple_companies.setToolTip(
            "Coincidencia por material y nombre. Comprueba la unidad y la metodología antes de comparar."
        )
        self.multiple_companies.toggled.connect(self._order_tariff)
        self.multiple_companies.toggled.connect(self._filter_tariff)
        filters.addWidget(self.multiple_companies)
        clear = QPushButton("Limpiar cantidades")
        clear.clicked.connect(self._clear_quantities)
        filters.addWidget(clear)
        layout.addLayout(filters)
        self.table = QTableWidget()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(max(42, self.table.fontMetrics().height() + 28))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._quantity_changed)
        layout.addWidget(self.table, 1)
        financial = QFormLayout()
        for key, label, default in (
            ("iva_pct", "IVA (%)", "21"),
            ("prorrogas", "Prórrogas (€ sin IVA)", "0"),
            ("modificaciones", "Modificaciones previstas (€ sin IVA)", "0"),
            ("opciones_mejoras", "Opciones y mejoras (€ sin IVA)", "0"),
        ):
            field = QLineEdit(default)
            field.textChanged.connect(self._mark_dirty)
            field.textChanged.connect(self._update_totals)
            self.fields[key] = field
            financial.addRow(label, field)
        layout.addLayout(financial)
        self.total_label = QLabel()
        self.total_label.setWordWrap(True)
        layout.addWidget(self.total_label)
        return panel

    def _build_history(self) -> QWidget:
        """Crea la búsqueda y las acciones para documentos ya generados."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText("Buscar por expediente, asunto, categoría o tarifa…")
        self.history_search.textChanged.connect(self._refresh_history)
        layout.addWidget(self.history_search)
        self.history_table = QTableWidget(0, 6)
        self.history_table.setHorizontalHeaderLabels(
            ["Fecha", "Expediente", "Asunto", "Delegación", "Categoría", "Total con IVA"]
        )
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.history_table)
        buttons = QHBoxLayout()
        load = QPushButton("Cargar datos")
        load.clicked.connect(self._load_history)
        buttons.addWidget(load)
        open_document = QPushButton("Abrir documento")
        open_document.clicked.connect(lambda: self._open_document())
        buttons.addWidget(open_document)
        open_budget = QPushButton("Abrir presupuesto")
        open_budget.clicked.connect(lambda: self._open_document("presupuesto"))
        buttons.addWidget(open_budget)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self._refresh_history)
        buttons.addWidget(refresh)
        buttons.addStretch()
        layout.addLayout(buttons)
        return panel

    def _populate_tariff(self) -> None:
        """Muestra todas las columnas y habilita únicamente las cantidades."""
        label_column = "ensayo" if "ensayo" in self.tariff.columns else next(
            (column for column in self.tariff.columns
             if column not in {"id", self.tariff.price_column}), "id",
        )
        columns = [
            column for column in ("material", label_column, "empresa", "anio_tarifa",
                                  self.tariff.price_column, "unidad")
            if column in self.tariff.columns
        ]
        columns = list(dict.fromkeys(columns))
        groups: dict[tuple[str, str], list[int]] = {}
        for index, row in enumerate(self.tariff.rows):
            material = " ".join(row.get("material", "").casefold().split())
            assay = " ".join(row.get("ensayo", "").casefold().split())
            if material and assay and row.get("empresa", "").strip():
                groups.setdefault((material, assay), []).append(index)
        self.comparable_groups = [
            indices for indices in groups.values()
            if len({self.tariff.rows[index]["empresa"].strip().casefold()
                    for index in indices}) > 1
        ]
        self.comparable_rows = {index for group in self.comparable_groups for index in group}
        with QSignalBlocker(self.table):
            self.table.clear()
            self.table.setRowCount(len(self.tariff.rows))
            self.table.setColumnCount(len(columns) + 2)
            self.table.setHorizontalHeaderLabels(
                ["Año tarifa" if column == "anio_tarifa" else column.replace("_", " ").capitalize()
                 for column in columns] + ["Cantidad", "Importe"]
            )
            for index, row in enumerate(self.tariff.rows):
                for column, key in enumerate(columns):
                    item = QTableWidgetItem(row[key])
                    item.setToolTip(description(row))
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.table.setItem(index, column, item)
                self.table.setItem(index, len(columns), QTableWidgetItem(""))
                amount = QTableWidgetItem("")
                amount.setFlags(amount.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(index, len(columns) + 1, amount)
        self._order_tariff()
        self._filter_tariff()
        self._update_totals()

    def _order_tariff(self, *_args) -> None:
        """Agrupa visualmente las coincidencias sin alterar los índices ni las cantidades."""
        if self.multiple_companies.isChecked():
            order = [index for group in self.comparable_groups for index in group]
            order.extend(index for index in range(len(self.tariff.rows))
                         if index not in self.comparable_rows)
        else:
            order = range(len(self.tariff.rows))
        header = self.table.verticalHeader()
        for position, index in enumerate(order):
            current = header.visualIndex(index)
            if current != position:
                header.moveSection(current, position)

    def _quantity_changed(self, item: QTableWidgetItem) -> None:
        """Recalcula y filtra tras editar una cantidad."""
        if item.column() != self.table.columnCount() - 2:
            return
        self._mark_dirty()
        self._update_totals()
        if self.selected_only.isChecked():
            self._filter_tariff()

    def _filter_tariff(self, *_args) -> None:
        """Filtra sin perder las cantidades de filas ocultas."""
        query = self.search.text().casefold().strip()
        quantity_column = self.table.columnCount() - 2
        for index, row in enumerate(self.tariff.rows):
            item = self.table.item(index, quantity_column)
            quantity = item.text().strip() if item is not None else ""
            matches = all(word in " ".join(row.values()).casefold() for word in query.split())
            selected = bool(quantity)
            if selected:
                try:
                    selected = number(quantity, "Cantidad") > 0
                except ValueError:
                    selected = True
            self.table.setRowHidden(
                index, not matches or (self.selected_only.isChecked() and not selected)
                or (self.multiple_companies.isChecked() and index not in self.comparable_rows),
            )

    def _clear_quantities(self) -> None:
        """Retira las cantidades sin alterar la tarifa."""
        with QSignalBlocker(self.table):
            for index in range(self.table.rowCount()):
                self.table.item(index, self.table.columnCount() - 2).setText("")
        self._mark_dirty()
        self._filter_tariff()
        self._update_totals()

    def _data(self) -> dict:
        """Recoge los campos y las cantidades, incluidas las filas ocultas."""
        data = {}
        for key, widget in self.fields.items():
            if isinstance(widget, QTextEdit):
                data[key] = widget.toPlainText()
            elif isinstance(widget, QComboBox):
                data[key] = widget.currentText()
            else:
                data[key] = widget.text()
        data["lineas"] = [
            {"id": row["id"], "cantidad": self.table.item(index, self.table.columnCount() - 2).text()}
            for index, row in enumerate(self.tariff.rows)
            if self.table.item(index, self.table.columnCount() - 2).text().strip()
        ]
        data["aplicaciones_presupuestarias"] = [
            {"numero": self.applications.item(row, 0).text() if self.applications.item(row, 0) else "",
             "texto": self.applications.item(row, 1).text() if self.applications.item(row, 1) else ""}
            for row in range(self.applications.rowCount())
        ]
        return data

    def _update_totals(self, *_args) -> None:
        """Muestra el presupuesto y cualquier error numérico sin ocultarlo."""
        data = self._data()
        try:
            for key in ("iva_pct", "prorrogas", "modificaciones", "opciones_mejoras"):
                number(data[key], key.replace("_", " "))
            if not data["lineas"]:
                with QSignalBlocker(self.table):
                    for index in range(self.table.rowCount()):
                        self.table.item(index, self.table.columnCount() - 1).setText("")
                self.total_label.setText("Selecciona al menos una unidad de la tarifa.")
                return
            lines, summary = calculate(data, self.tariff)
            amounts = {line["id"]: money(line["importe"]) + " €" for line in lines}
            with QSignalBlocker(self.table):
                for index, row in enumerate(self.tariff.rows):
                    self.table.item(index, self.table.columnCount() - 1).setText(amounts.get(row["id"], ""))
            self.total_label.setText("   |   ".join(f"{label}: {amount} €" for label, amount in summary))
        except ValueError as exc:
            with QSignalBlocker(self.table):
                for index in range(self.table.rowCount()):
                    self.table.item(index, self.table.columnCount() - 1).setText("")
            self.total_label.setText(str(exc))

    def _load_folders(self) -> None:
        """Recupera las carpetas configuradas sin ocultar errores de lectura."""
        if not self.folder_settings.exists():
            return
        try:
            settings = json.loads(self.folder_settings.read_text(encoding="utf-8"))
            if not isinstance(settings, dict):
                raise ValueError("La configuración de carpetas no es válida.")
            for key, attr in (
                ("datos", "legacy_history_destination"),
                ("documentos", "document_destination"),
            ):
                value = settings.get(key)
                if value is None:
                    continue
                if not isinstance(value, str) or not value or not Path(value).is_dir():
                    raise ValueError(f"La carpeta guardada para {key} no está disponible: {value}")
                setattr(self, attr, Path(value))
                if key == "documentos":
                    self.document_label.setText(value)
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.warning(self, TOOL_LABEL, f"No se pueden cargar las carpetas SDA:\n{exc}")

    def _choose_document_destination(self) -> None:
        """Selecciona dónde guardar los documentos y presupuestos nuevos."""
        with native_dialogs_on_windows():
            selected = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta para documentos SDA")
        if not selected:
            return
        path = Path(selected).resolve()
        if self.zip_library is not None and path.is_relative_to(self.library_path):
            QMessageBox.warning(self, TOOL_LABEL, "Selecciona una carpeta fuera de la biblioteca ZIP.")
            return
        if path == self.history_destination.resolve():
            QMessageBox.warning(self, TOOL_LABEL, "Selecciona carpetas distintas para datos y documentos.")
            return
        data_path = self.legacy_history_destination
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.folder_settings.parent, delete=False,
            ) as stream:
                temporary = Path(stream.name)
                json.dump({"datos": str(data_path) if data_path else None,
                           "documentos": str(path)},
                          stream, ensure_ascii=False, indent=2)
            os.replace(temporary, self.folder_settings)
        except OSError as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se pueden guardar las carpetas SDA:\n{exc}")
            return
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        self.document_destination = path
        self.document_label.setText(str(path))

    def _library_file_label(self, path: Path) -> str:
        """Muestra la ruta persistente de los recursos de la biblioteca."""
        if self.zip_library is None:
            return str(path)
        return f"{self.zip_library.path} → {path.relative_to(self.library_path)}"

    def _save_library_settings(self, folder: Path, template: Path, zip_path: Path | None = None) -> None:
        """Guarda la biblioteca y la plantilla juntas de forma atómica."""
        if zip_path is None and self.zip_library is not None and folder == self.zip_library.root:
            zip_path = self.zip_library.path
        data = ({"zip": str(zip_path), "plantilla_zip": template.name} if zip_path is not None
                else {"carpeta": str(folder), "plantilla": str(template)})
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.library_settings.parent, delete=False,
            ) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, ensure_ascii=False)
            os.replace(temporary, self.library_settings)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()

    def _migrate_history(self, library: Path, zip_library: SdaZipLibrary | None = None) -> None:
        """Conserva los expedientes existentes al adoptar el nuevo historial."""
        try:
            before = zip_library.fingerprint(("Datos", "Historial")) if zip_library else None
            problems = migrate_library_history(library)
            if self.legacy_history_destination is not None:
                problems.extend(import_old_history(self.legacy_history_destination, library / "Historial"))
            if zip_library and before != zip_library.fingerprint(("Datos", "Historial")):
                zip_library.commit(("Datos", "Historial"))
            if problems:
                QMessageBox.warning(self, TOOL_LABEL, "Algunos expedientes no se han podido trasladar:\n"
                                    + "\n".join(problems))
        except (OSError, UnicodeError, ValueError) as exc:
            if zip_library is not None:
                raise ValueError(f"No se ha podido actualizar el historial del ZIP: {exc}") from exc
            QMessageBox.warning(self, TOOL_LABEL, f"No se ha podido actualizar el historial:\n{exc}")

    def _renew_zip_lock(self) -> None:
        """Mantiene el bloqueo compartido y avisa si deja de pertenecer a la sesión."""
        if self.zip_library is None:
            return
        try:
            self.zip_library.renew()
        except (OSError, ValueError) as exc:
            self._zip_lock_timer.stop()
            QMessageBox.critical(self, TOOL_LABEL, str(exc))

    def _confirm_template_discard(self) -> bool:
        """Evita perder cambios externos aún no guardados en el ZIP."""
        if self.zip_library is None or self._template_original is None:
            return True
        try:
            if (not self._template_editing and self.template_path.is_file()
                    and self.template_path.read_bytes() == self._template_original):
                return True
        except OSError as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se puede comprobar la plantilla: {exc}")
            return False
        discard = QMessageBox.question(
            self, TOOL_LABEL, "La plantilla tiene cambios sin guardar en el ZIP. ¿Descartarlos?"
        ) == QMessageBox.StandardButton.Yes
        if discard:
            try:
                self.template_path.write_bytes(self._template_original)
                self._template_editing = False
            except OSError as exc:
                QMessageBox.critical(self, TOOL_LABEL, f"No se puede restaurar la plantilla: {exc}")
                return False
        return discard

    def _set_template(self, path: Path) -> bool:
        """Recuerda la plantilla seleccionada para siguientes sesiones."""
        try:
            if path.resolve() != self.template_path and not self._confirm_template_discard():
                return False
            if (not path.is_file() or path.suffix.casefold() != ".odt"
                    or path.resolve().parent != self.library_path / "Plantilla"):
                raise ValueError("Selecciona una plantilla ODT dentro de la biblioteca SDA.")
            self._save_library_settings(self.library_path, path.resolve())
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se puede seleccionar la plantilla:\n{exc}")
            return False
        self.template_path = path.resolve()
        self._template_original = self.template_path.read_bytes() if self.zip_library else None
        self._template_editing = False
        self.template_label.setText(self._library_file_label(self.template_path))
        return True

    def _choose_template(self) -> None:
        """Selecciona una plantilla ODT editable para la generación SDA."""
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getOpenFileName(
                self, "Seleccionar plantilla SDA", str(self.library_path / "Plantilla"), "ODT (*.odt)",
            )
        if path:
            self._set_template(Path(path))

    def _edit_template(self) -> None:
        """Abre la plantilla editable de la biblioteca externa."""
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.template_path))):
            QMessageBox.critical(self, TOOL_LABEL, f"No se puede abrir la plantilla:\n{self.template_path}")
        elif self.zip_library is not None:
            self._template_editing = True
            QMessageBox.information(
                self, TOOL_LABEL,
                "Después de editar y cerrar la plantilla, pulsa «Guardar plantilla en ZIP».",
            )

    def _save_zip_template(self) -> None:
        """Valida la plantilla editada y la guarda en la biblioteca ZIP."""
        if self.zip_library is None:
            return
        from zipfile import BadZipFile, ZipFile
        try:
            edited = self.template_path.read_bytes()
            with ZipFile(self.template_path) as archive:
                if not {"content.xml", "styles.xml"}.issubset(archive.namelist()):
                    raise ValueError("La plantilla no contiene content.xml y styles.xml.")
                if archive.testzip() is not None:
                    raise ValueError("La plantilla contiene archivos dañados.")
            self.zip_library.commit((f"Plantilla/{self.template_path.name}",))
            self._template_original = edited
            if self.template_path.read_bytes() != edited:
                raise ValueError("La plantilla cambió durante el guardado; vuelve a guardarla.")
            self._template_editing = False
        except (OSError, BadZipFile, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se puede guardar la plantilla en el ZIP:\n{exc}")
            return
        QMessageBox.information(self, TOOL_LABEL, "Plantilla guardada en el ZIP.")

    def _choose_library_folder(self) -> None:
        """Selecciona otra biblioteca externa completa sin sobrescribir sus archivos."""
        with native_dialogs_on_windows():
            folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta de la biblioteca SDA")
        if not folder:
            return
        self._switch_library(Path(folder), is_zip=False)

    def _choose_library_zip(self) -> None:
        """Selecciona un ZIP compartido para editar la biblioteca SDA."""
        with native_dialogs_on_windows():
            path, _ = QFileDialog.getOpenFileName(self, "Seleccionar biblioteca SDA ZIP", "", "Archivos ZIP (*.zip)")
        if path:
            self._switch_library(Path(path), is_zip=True)

    def _switch_library(self, source: Path, *, is_zip: bool) -> None:
        """Cambia de fuente solo después de comprobar y bloquear la nueva biblioteca."""
        source = source.resolve()
        if self.zip_library and is_zip and source == self.zip_library.path:
            return
        if self.zip_library and source.is_relative_to(self.library_path):
            QMessageBox.warning(self, TOOL_LABEL, "Selecciona una biblioteca fuera de la copia temporal del ZIP.")
            return
        if self._data()["lineas"] and QMessageBox.question(
            self, TOOL_LABEL, "Al cambiar de tarifa se borrarán las cantidades. ¿Continuar?"
        ) != QMessageBox.StandardButton.Yes:
            return
        if not self._confirm_template_discard():
            return
        candidate = None
        try:
            if is_zip:
                candidate = SdaZipLibrary(source)
                path = candidate.root
            else:
                path = source
                prepare_library(path)
            tariff, categories, delegations, template = load_library(path)
            self._migrate_history(path, candidate)
            self._save_library_settings(path, template, candidate.path if candidate else None)
        except (OSError, UnicodeError, ValueError) as exc:
            if candidate is not None:
                candidate.close()
            QMessageBox.critical(self, TOOL_LABEL, f"No se puede preparar la biblioteca:\n{exc}")
            return
        old_library = self.zip_library
        self.zip_library = candidate
        self._zip_lock_timer.stop()
        if candidate is not None:
            self._zip_lock_timer.start()
        self.save_zip_template.setVisible(candidate is not None)
        if old_library is not None:
            try:
                old_library.close()
            except OSError as exc:
                QMessageBox.warning(self, TOOL_LABEL, f"No se pudo cerrar completamente el ZIP anterior: {exc}")
        self.library_path = path
        self.library_label.setText(str(source))
        self.history_destination = path / "Historial"
        self.tariff_path = path / "Datos" / "tarifa.csv"
        self.tariff = tariff
        self.categories = categories
        self.delegations = delegations
        self.template_path = template
        self._template_original = template.read_bytes() if candidate else None
        self._template_editing = False
        self.template_label.setText(self._library_file_label(template))
        self.tariff_label.setText(self._library_file_label(self.tariff_path))
        delegation = self.fields["Delegacion"]
        previous = delegation.currentText()
        with QSignalBlocker(delegation):
            delegation.clear()
            delegation.addItems(delegations)
            delegation.setCurrentText(previous)
        self._update_categories()
        self._populate_tariff()
        self._refresh_history()
        self._mark_dirty()

    def _edit_library(self) -> None:
        """Edita todos los campos de la tarifa y registra cada revisión."""
        try:
            original = self.tariff_path.read_bytes()
            if load_tariff(self.tariff_path) != self.tariff:
                raise ValueError("La tarifa ha cambiado en disco. Vuelve a seleccionarla.")
            history_path = self.tariff_path.with_name("tarifa_historial.md")
            history_original = history_path.read_bytes() if history_path.exists() else None
            history_text = history_original.decode("utf-8-sig") if history_original else ""
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Editar tarifa de ensayos")
        dialog.resize(1200, 750)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText("Buscar en todos los campos…")
        layout.addWidget(search)
        columns = self.tariff.columns
        if "descripcion" not in columns:
            columns = (*columns, "descripcion")
        listing = QTableWidget(len(self.tariff.rows), len(columns))
        listing.setHorizontalHeaderLabels([column.replace("_", " ").capitalize() for column in columns])
        listing.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        listing.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        listing.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        listing.horizontalHeader().setStretchLastSection(True)
        for index, row in enumerate(self.tariff.rows):
            for column, key in enumerate(columns):
                value = row.get(key, "") if key != "descripcion" else row.get(key, description(row))
                listing.setItem(index, column, QTableWidgetItem(value))
        layout.addWidget(listing, 1)
        layout.addWidget(QLabel("Descripción de la partida"))
        editor = QTextEdit()
        editor.setMaximumHeight(100)
        layout.addWidget(editor)
        revision_form = QFormLayout()
        author = QLineEdit(getattr(self.app.report_settings, "document_author", ""))
        author.setObjectName("tariffRevisionAuthor")
        change_date = QLineEdit(date.today().strftime("%d/%m/%Y"))
        change = QLineEdit()
        revision_form.addRow("Autor del cambio", author)
        revision_form.addRow("Fecha (DD/MM/AAAA)", change_date)
        revision_form.addRow("Descripción del cambio", change)
        layout.addLayout(revision_form)
        layout.addWidget(QLabel("Registro de cambios de la tarifa"))
        history_view = QPlainTextEdit(history_text)
        history_view.setReadOnly(True)
        history_view.setMaximumHeight(100)
        layout.addWidget(history_view)
        description_column = columns.index("descripcion")

        def select_row() -> None:
            """Muestra la descripción de la fila seleccionada."""
            row = listing.currentRow()
            with QSignalBlocker(editor):
                editor.setPlainText(listing.item(row, description_column).text() if row >= 0 else "")
            editor.setEnabled(row >= 0)

        def update_description() -> None:
            """Sincroniza la descripción multilínea con la tabla editable."""
            row = listing.currentRow()
            if row >= 0:
                listing.item(row, description_column).setText(editor.toPlainText())

        def update_editor(item: QTableWidgetItem) -> None:
            """Refleja la descripción editada directamente en la tabla."""
            if item.row() == listing.currentRow() and item.column() == description_column:
                with QSignalBlocker(editor):
                    editor.setPlainText(item.text())

        def filter_rows(text: str) -> None:
            """Filtra las partidas sin perder las descripciones editadas."""
            for index in range(listing.rowCount()):
                listing.setRowHidden(index, not all(
                    word in " ".join(listing.item(index, col).text()
                                     for col in range(len(columns))).casefold()
                    for word in text.casefold().split()
                ))

        def save() -> None:
            """Guarda todas las descripciones si el CSV no ha cambiado externamente."""
            rows = [
                {key: listing.item(row, col).text() for col, key in enumerate(columns)}
                for row in range(listing.rowCount())
            ]
            if any(row["id"].strip() != old["id"] for row, old in zip(rows, self.tariff.rows)):
                answer = QMessageBox.question(
                    dialog, TOOL_LABEL,
                    "Cambiar identificadores puede impedir recuperar líneas de expedientes anteriores. "
                    "¿Continuar?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            try:
                quantities = [
                    self.table.item(index, self.table.columnCount() - 2).text()
                    for index in range(self.table.rowCount())
                ]
                edited = type(self.tariff)(columns, self.tariff.price_column, self.tariff.rows)
                transaction = (self.zip_library.transaction(("Datos/tarifa.csv", "Datos/tarifa_historial.md"))
                               if self.zip_library else nullcontext())
                with transaction:
                    updated_tariff = save_tariff_revision(
                        self.tariff_path, edited, rows, original=original,
                        history_original=history_original, author=author.text(),
                        change_date=change_date.text(), change=change.text(),
                    )
                self.tariff = updated_tariff
            except (OSError, UnicodeError, ValueError) as exc:
                QMessageBox.critical(dialog, TOOL_LABEL, f"No se puede guardar la biblioteca:\n{exc}")
                return
            self._populate_tariff()
            with QSignalBlocker(self.table):
                for index, quantity in enumerate(quantities):
                    self.table.item(index, self.table.columnCount() - 2).setText(quantity)
            self._filter_tariff()
            self._update_totals()
            self._mark_dirty()
            dialog.accept()

        listing.itemSelectionChanged.connect(select_row)
        listing.itemChanged.connect(update_editor)
        editor.textChanged.connect(update_description)
        search.textChanged.connect(filter_rows)
        buttons = QHBoxLayout()
        save_button = QPushButton("Guardar")
        save_button.clicked.connect(save)
        buttons.addWidget(save_button)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        listing.selectRow(0)
        dialog.exec()

    def _edit_billing(self) -> None:
        """Edita los datos de facturación compartidos en la biblioteca seleccionada."""
        path = self.library_path / "Datos" / "datos_facturacion.json"
        try:
            original = path.read_bytes() if path.exists() else None
            values = load_billing(path) if original is not None else {key: "" for key in BILLING_FIELDS}
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se pueden leer los datos de facturación:\n{exc}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Datos municipales de facturación")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(str(path)))
        form = QFormLayout()
        fields = {}
        for key, label in (
            ("Oficina_contable", "Oficina contable (código y nombre)"),
            ("Organo_gestor", "Órgano gestor (código y nombre)"),
            ("Unidad_Tramitadora", "Unidad tramitadora (DIR3)"),
            ("Departamento_factura_no_FACe", "Departamento no FACe (opcional)"),
            ("Url_FACE", "Dirección FACe"),
            ("Url_sede", "Dirección de la sede electrónica"),
        ):
            widget = QLineEdit(values[key])
            widget.setObjectName(key)
            fields[key] = widget
            form.addRow(label, widget)
        layout.addLayout(form)

        def save() -> None:
            """Valida y guarda sin sobrescribir una edición externa."""
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=path.parent, delete=False,
                ) as stream:
                    temporary = Path(stream.name)
                    json.dump({key: fields[key].text().strip() for key in BILLING_FIELDS},
                              stream, ensure_ascii=False, indent=2)
                load_billing(temporary)
                current = path.read_bytes() if path.exists() else None
                if current != original:
                    raise ValueError("Los datos de facturación han cambiado en disco; vuelve a abrirlos.")
                transaction = (self.zip_library.transaction(("Datos/datos_facturacion.json",))
                               if self.zip_library else nullcontext())
                with transaction:
                    os.replace(temporary, path)
            except (OSError, UnicodeError, ValueError) as exc:
                QMessageBox.critical(dialog, TOOL_LABEL, f"No se pueden guardar los datos de facturación:\n{exc}")
                return
            finally:
                if temporary is not None and temporary.exists():
                    temporary.unlink()
            dialog.accept()

        buttons = QHBoxLayout()
        save_button = QPushButton("Guardar")
        save_button.clicked.connect(save)
        buttons.addWidget(save_button)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        dialog.exec()

    def _generate(self) -> None:
        """Genera los datos y documentos en sus carpetas respectivas."""
        if self.zip_library is not None:
            try:
                if self._template_editing or self.template_path.read_bytes() != self._template_original:
                    QMessageBox.warning(
                        self, TOOL_LABEL, "Guarda primero los cambios de la plantilla en el ZIP."
                    )
                    return
            except OSError as exc:
                QMessageBox.critical(self, TOOL_LABEL, f"No se puede leer la plantilla:\n{exc}")
                return
        if self.document_destination is None:
            self._choose_document_destination()
        if self.document_destination is None:
            return
        data = self._data()
        try:
            billing = load_billing(self.library_path / "Datos" / "datos_facturacion.json")
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se pueden cargar los datos de facturación:\n{exc}")
            return
        year = data["Agno"].strip()
        if year and (not year.isdigit() or not 2000 <= int(year) <= 2100):
            QMessageBox.warning(self, TOOL_LABEL, "El año del expediente debe estar entre 2000 y 2100.")
            return
        names = self._choose_document_names(data)
        if names is None:
            return
        try:
            names = validate_document_names(names, self.document_destination, allow_existing=True)
            existing = {
                name: (self.document_destination / name).read_bytes()
                for name in names if (self.document_destination / name).exists()
            }
            if existing and QMessageBox.question(
                self, TOOL_LABEL,
                "Ya existen estos documentos:\n\n" + "\n".join(existing) +
                "\n\n¿Deseas sobrescribirlos? Los expedientes anteriores que apunten a estos "
                "archivos abrirán las nuevas versiones.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            folder = generate(data, self.tariff, self.history_destination, self.document_destination,
                              self.template_path, names, billing, overwrite=existing,
                              settings=self.app.report_settings,
                              commit_history=(lambda: self.zip_library.commit(("Historial",)))
                              if self.zip_library else None)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se ha podido generar el expediente:\n{exc}")
            return
        self._dirty = False
        self._refresh_history()
        history_location = (f"{self.zip_library.path} → Historial → {folder.name}"
                            if self.zip_library else str(folder))
        QMessageBox.information(
            self, TOOL_LABEL,
            f"Datos guardados en:\n{history_location}\n\nDocumentos guardados en:\n{self.document_destination}",
        )

    def _choose_document_names(self, data: dict) -> tuple[str, str] | None:
        """Permite revisar los nombres y la carpeta antes de crear los documentos."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Guardar documentos SDA")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        document_name, budget_name = default_document_names(data)
        document_field = QLineEdit(document_name)
        budget_field = QLineEdit(budget_name)
        document_field.setObjectName("sdaDocumentName")
        budget_field.setObjectName("sdaBudgetName")
        form.addRow("Documento técnico", document_field)
        form.addRow("Presupuesto", budget_field)
        layout.addLayout(form)
        folder_row = QHBoxLayout()
        folder_row.addWidget(QLabel("Carpeta"))
        folder_label = QLineEdit(str(self.document_destination))
        folder_label.setReadOnly(True)
        folder_row.addWidget(folder_label, 1)
        choose = QPushButton("Elegir carpeta…")

        def choose_folder() -> None:
            """Cambia la carpeta de documentos sin alterar los nombres."""
            self._choose_document_destination()
            folder_label.setText(str(self.document_destination))

        choose.clicked.connect(choose_folder)
        folder_row.addWidget(choose)
        layout.addLayout(folder_row)
        result: list[tuple[str, str]] = []

        def accept() -> None:
            """Evita aceptar nombres inválidos."""
            if self.document_destination is None:
                QMessageBox.warning(dialog, TOOL_LABEL, "Selecciona la carpeta de documentos.")
                return
            try:
                names = validate_document_names(
                    (document_field.text(), budget_field.text()), self.document_destination,
                    allow_existing=True,
                )
            except ValueError as exc:
                QMessageBox.warning(dialog, TOOL_LABEL, str(exc))
                return
            result.append(names)
            dialog.accept()

        buttons = QHBoxLayout()
        buttons.addStretch()
        save = QPushButton("Guardar")
        save.clicked.connect(accept)
        buttons.addWidget(save)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return result[0]

    def _refresh_history(self, *_args) -> None:
        """Actualiza el historial de la carpeta de destino y muestra errores."""
        try:
            records = history(self.history_destination, self.history_search.text())
        except (OSError, ValueError) as exc:
            self._history = []
            self.history_table.setRowCount(0)
            QMessageBox.warning(self, TOOL_LABEL, str(exc))
            return
        self._history = records
        self.history_table.setRowCount(len(records))
        for index, (_, record) in enumerate(records):
            data = record["datos"]
            summary = record.get("resumen", {})
            values = (
                record.get("fecha", ""), f'{data.get("Agno", "")}/{data.get("Num_expediente", "")}'.strip("/"),
                data.get("Asunto", ""), data.get("Delegacion", ""), data.get("Categoria_SDA", ""),
                summary.get("Presupuesto base de licitación (IVA incluido)", ""),
            )
            for column, value in enumerate(values):
                self.history_table.setItem(index, column, QTableWidgetItem(str(value)))

    def _selected_record(self) -> tuple[Path, dict] | None:
        """Devuelve el expediente seleccionado o informa de que falta selección."""
        row = self.history_table.currentRow()
        if row < 0 or row >= len(self._history):
            QMessageBox.information(self, TOOL_LABEL, "Selecciona un expediente del historial.")
            return None
        return self._history[row]

    def _confirm_discard(self) -> bool:
        """Protege los datos editados antes de reemplazarlos o cerrar."""
        return not self._dirty or QMessageBox.question(
            self, TOOL_LABEL, "Hay datos sin generar. ¿Descartarlos?"
        ) == QMessageBox.StandardButton.Yes

    def _load_history(self) -> None:
        """Restaura campos y cantidades y advierte si la tarifa ha cambiado."""
        selected = self._selected_record()
        if selected is None or not self._confirm_discard():
            return
        _, record = selected
        data = record["datos"]
        try:
            lines, _ = calculate(data, self.tariff)
            old_lines = {str(line["id"]): line for line in record["lineas_calculadas"]}
            changed = any(
                line["id"] not in old_lines
                or number(old_lines[line["id"]]["precio_unitario"], "Precio guardado") != line["precio"]
                or any(old_lines[line["id"]].get(key) != line["fila"][key]
                       for key in self.tariff.columns if key not in {"id", self.tariff.price_column})
                for line in lines
            )
        except (KeyError, TypeError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se pueden restaurar los datos con esta tarifa:\n{exc}")
            return
        if changed and QMessageBox.question(
            self, TOOL_LABEL, "La tarifa ha cambiado. Se usarán las líneas y precios actuales. ¿Continuar?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._loading = True
        try:
            contract_type = str(data.get("Tipo_de_Contrato", "Suministros"))
            if self.fields["Tipo_de_Contrato"].findText(contract_type) < 0:
                raise ValueError(f"Tipo de contrato no válido: {contract_type}")
            self.fields["Tipo_de_Contrato"].setCurrentText(contract_type)
            self._update_categories()
            for key, widget in self.fields.items():
                if key == "Tipo_de_Contrato":
                    continue
                value = str(data.get(key, DEFAULT_COMPETENCE if key == "acreditacion_competencia" else ""))
                if isinstance(widget, QTextEdit):
                    widget.setPlainText(value)
                elif isinstance(widget, QComboBox):
                    widget.setCurrentText(value)
                else:
                    widget.setText(value)
            applications = data.get("aplicaciones_presupuestarias")
            if applications is None:
                legacy = str(data.get("Aplicacion_presupuestaria", "")).strip()
                parts = legacy.split(maxsplit=1)
                applications = ([{"numero": parts[0], "texto": parts[1] if len(parts) > 1 else ""}]
                                if parts else [])
            if not isinstance(applications, list) or any(
                not isinstance(item, dict) for item in applications
            ):
                raise ValueError("Las aplicaciones presupuestarias guardadas no son válidas.")
            with QSignalBlocker(self.applications):
                self.applications.setRowCount(max(1, len(applications)))
                self.applications.clearContents()
                for index, application in enumerate(applications):
                    for column, key in enumerate(("numero", "texto")):
                        self.applications.setItem(index, column, QTableWidgetItem(str(application.get(key, ""))))
            quantities = {str(line["id"]): str(line["cantidad"]) for line in data["lineas"]}
            with QSignalBlocker(self.table):
                for index, row in enumerate(self.tariff.rows):
                    self.table.item(index, self.table.columnCount() - 2).setText(quantities.get(row["id"], ""))
        except (KeyError, TypeError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se pueden restaurar los datos:\n{exc}")
            return
        finally:
            self._loading = False
        self._dirty = False
        self._filter_tariff()
        self._update_totals()
        self.tabs.setCurrentIndex(0)

    def _open_document(self, field: str = "archivo") -> None:
        """Abre el ODT seleccionado sin permitir rutas fuera del expediente."""
        selected = self._selected_record()
        if selected is None:
            return
        folder, record = selected
        name = record.get(field)
        if field == "presupuesto" and name is None:
            QMessageBox.information(self, TOOL_LABEL, "Este expediente no tiene un presupuesto independiente.")
            return
        if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.casefold() != ".odt":
            QMessageBox.critical(self, TOOL_LABEL, "El nombre del documento guardado no es válido.")
            return
        document_folder = record.get("carpeta_documentos")
        if document_folder is not None:
            if (not isinstance(document_folder, str) or not Path(document_folder).is_absolute()
                    or (record.get("documentos_directos") is not True
                        and Path(document_folder).name != folder.name)):
                QMessageBox.critical(self, TOOL_LABEL, "La carpeta de documentos guardada no es válida.")
                return
            folder = Path(document_folder)
        path = folder / name
        if self.zip_library is not None and path.is_relative_to(self.library_path):
            QMessageBox.information(
                self, TOOL_LABEL,
                "Este documento está dentro del ZIP y se abre desde una copia temporal; "
                "los cambios no se guardarán en la biblioteca.",
            )
        if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.critical(self, TOOL_LABEL, f"No se ha podido abrir el documento:\n{path}")

    def closeEvent(self, event) -> None:
        """Solicita confirmación antes de cerrar con cambios sin generar."""
        if not self._confirm_discard() or not self._confirm_template_discard():
            event.ignore()
            return
        self._zip_lock_timer.stop()
        if self.zip_library is not None:
            try:
                self.zip_library.close()
            except OSError as exc:
                QMessageBox.warning(self, TOOL_LABEL, f"No se pudo cerrar completamente la biblioteca ZIP: {exc}")
            self.zip_library = None
        event.accept()
