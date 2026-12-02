"""Interfaz Qt para preparar documentos técnicos de licitación SDA."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIntValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit,
    QVBoxLayout, QWidget,
)

from . import TOOL_LABEL
from .generation import (
    DEFAULT_TARIFF, calculate, generate, history, load_categories,
    load_delegations, load_tariff, money, number,
)


class SdaWindow(QDialog):
    """Edita los datos de un expediente y conserva sus documentos generados."""

    def __init__(self, app) -> None:
        """Crea el formulario, la tabla de tarifas y el historial."""
        super().__init__(app)
        self.setWindowTitle(TOOL_LABEL)
        self.resize(1250, 800)
        self.tariff_path = DEFAULT_TARIFF
        self.tariff = load_tariff()
        self.categories = load_categories()
        self.delegations = load_delegations()
        self.destination: Path | None = None
        self._dirty = False
        self._loading = True
        self.fields: dict[str, QLineEdit | QTextEdit | QComboBox] = {}
        self._history: list[tuple[Path, dict]] = []

        layout = QVBoxLayout(self)
        destination_row = QHBoxLayout()
        destination_row.addWidget(QLabel("Carpeta de destino"))
        self.destination_label = QLineEdit()
        self.destination_label.setReadOnly(True)
        self.destination_label.setPlaceholderText("Selecciona una carpeta para los expedientes")
        destination_row.addWidget(self.destination_label, 1)
        choose_destination = QPushButton("Elegir carpeta…")
        choose_destination.clicked.connect(self._choose_destination)
        destination_row.addWidget(choose_destination)
        layout.addLayout(destination_row)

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
        self._populate_tariff()
        self._loading = False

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
        definitions = (
            ("Agno", "Año del expediente (cabecera GEX)", "line"),
            ("Num_expediente", "N.º de expediente (cabecera GEX)", "line"),
            ("Tipo_de_Contrato", "Tipo de contrato", "type"),
            ("Delegacion", "Delegación", "delegation"),
            ("Categoria_SDA", "Categoría SDA", "category"),
            ("Asunto", "Asunto", "line"),
            ("Desglose_del_precio", "Desglose del precio", "line"),
            ("Plazo_de_ejecucion", "Plazo de ejecución", "line"),
            ("Aplicacion_presupuestaria", "Aplicación presupuestaria", "line"),
            ("Objeto_del_contrato", "Objeto del contrato", "text"),
            ("Lugar_de_Ejecucion", "Lugar de ejecución / entrega", "line"),
            ("caracteristicas_lotes", "Características de cada elemento o lote", "text"),
            ("costes_directos_indirectos", "Costes directos, indirectos y otros gastos", "text"),
            ("costes_salariales", "Costes salariales desglosados", "text"),
            ("Unidad_Tramitadora", "Unidad tramitadora (DIR3)", "line"),
            ("Departamento_factura_no_FACe", "Departamento (factura no FACe)", "line"),
            ("Documentacion_a_presentar", "Documentación a presentar", "text"),
            ("otra_documentacion", "Otra documentación técnica", "text"),
            ("Condiciones_especiales_ejecucion", "Condiciones especiales de ejecución", "text"),
            ("Responsable_del_contrato", "Responsable del contrato", "line"),
        )
        for key, label, kind in definitions:
            if kind == "text":
                widget = QTextEdit()
                widget.setMaximumHeight(95)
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
        self.fields["Tipo_de_Contrato"].currentTextChanged.connect(self._update_categories)
        self._update_categories()
        scroll.setWidget(panel)
        return scroll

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

    def _build_tariff(self) -> QWidget:
        """Crea el selector de tarifa, cantidades y parámetros económicos."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        path_row = QHBoxLayout()
        self.tariff_label = QLabel(str(self.tariff_path))
        self.tariff_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_row.addWidget(self.tariff_label, 1)
        choose = QPushButton("Seleccionar tarifa CSV…")
        choose.clicked.connect(self._choose_tariff)
        path_row.addWidget(choose)
        layout.addLayout(path_row)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar material, ensayo, norma…")
        self.search.textChanged.connect(self._filter_tariff)
        filters.addWidget(self.search, 1)
        self.selected_only = QCheckBox("Solo seleccionadas")
        self.selected_only.toggled.connect(self._filter_tariff)
        filters.addWidget(self.selected_only)
        clear = QPushButton("Limpiar cantidades")
        clear.clicked.connect(self._clear_quantities)
        filters.addWidget(clear)
        layout.addLayout(filters)
        self.table = QTableWidget()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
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
        open_document.clicked.connect(self._open_document)
        buttons.addWidget(open_document)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self._refresh_history)
        buttons.addWidget(refresh)
        buttons.addStretch()
        layout.addLayout(buttons)
        return panel

    def _populate_tariff(self) -> None:
        """Muestra todas las columnas y habilita únicamente las cantidades."""
        columns = [column for column in self.tariff.columns if column != "id"]
        with QSignalBlocker(self.table):
            self.table.clear()
            self.table.setRowCount(len(self.tariff.rows))
            self.table.setColumnCount(len(columns) + 2)
            self.table.setHorizontalHeaderLabels(
                [column.replace("_", " ").capitalize() for column in columns] + ["Cantidad", "Importe"]
            )
            for index, row in enumerate(self.tariff.rows):
                for column, key in enumerate(columns):
                    item = QTableWidgetItem(row[key])
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.table.setItem(index, column, item)
                self.table.setItem(index, len(columns), QTableWidgetItem(""))
                amount = QTableWidgetItem("")
                amount.setFlags(amount.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(index, len(columns) + 1, amount)
        self._filter_tariff()
        self._update_totals()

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
            self.table.setRowHidden(index, not matches or (self.selected_only.isChecked() and not selected))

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

    def _choose_destination(self) -> None:
        """Selecciona la carpeta que contiene los expedientes generados."""
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta para expedientes SDA")
        if folder:
            self.destination = Path(folder)
            self.destination_label.setText(folder)
            self._refresh_history()

    def _choose_tariff(self) -> None:
        """Carga otra tarifa CSV sin mezclar cantidades de tarifas distintas."""
        path, _ = QFileDialog.getOpenFileName(self, "Seleccionar tarifa SDA", "", "CSV (*.csv)")
        if not path:
            return
        try:
            tariff = load_tariff(Path(path))
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se puede cargar la tarifa:\n{exc}")
            return
        if self._data()["lineas"] and QMessageBox.question(
            self, TOOL_LABEL, "Al cambiar de tarifa se borrarán las cantidades. ¿Continuar?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self.tariff_path = Path(path)
        self.tariff = tariff
        self.tariff_label.setText(path)
        self._populate_tariff()
        self._mark_dirty()

    def _generate(self) -> None:
        """Genera ambos archivos en una carpeta nueva sin sobrescribir expedientes."""
        if self.destination is None:
            self._choose_destination()
        if self.destination is None:
            return
        data = self._data()
        year = data["Agno"].strip()
        if year and (not year.isdigit() or not 2000 <= int(year) <= 2100):
            QMessageBox.warning(self, TOOL_LABEL, "El año del expediente debe estar entre 2000 y 2100.")
            return
        try:
            folder = generate(data, self.tariff, self.destination)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, TOOL_LABEL, f"No se ha podido generar el expediente:\n{exc}")
            return
        self._dirty = False
        self._refresh_history()
        QMessageBox.information(self, TOOL_LABEL, f"Documento y datos guardados en:\n{folder}")

    def _refresh_history(self, *_args) -> None:
        """Actualiza el historial de la carpeta de destino y muestra errores."""
        if self.destination is None:
            return
        try:
            records = history(self.destination, self.history_search.text())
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
                value = str(data.get(key, ""))
                if isinstance(widget, QTextEdit):
                    widget.setPlainText(value)
                elif isinstance(widget, QComboBox):
                    widget.setCurrentText(value)
                else:
                    widget.setText(value)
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

    def _open_document(self) -> None:
        """Abre el ODT seleccionado sin permitir rutas fuera del expediente."""
        selected = self._selected_record()
        if selected is None:
            return
        folder, record = selected
        name = record.get("archivo")
        if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.casefold() != ".odt":
            QMessageBox.critical(self, TOOL_LABEL, "El nombre del documento guardado no es válido.")
            return
        path = folder / name
        if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.critical(self, TOOL_LABEL, f"No se ha podido abrir el documento:\n{path}")

    def closeEvent(self, event) -> None:
        """Solicita confirmación antes de cerrar con cambios sin generar."""
        if self._confirm_discard():
            event.accept()
        else:
            event.ignore()
