"""Revisión de ensayos por unidad de obra."""
from __future__ import annotations

from pathlib import Path
from decimal import Decimal, InvalidOperation
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from collaborative_storage import shared_library_path
from qt_localization import get_document_save_path
from tools._library_editor_qt import LibraryEditorQt

from . import TOOL_LABEL
from .catalog import correct_legacy_slip_criteria, get_catalog_entry, load_catalog
from .document import DOCUMENTS, LIBRARY_PATH, write_document
from .plan import (
    PARTIAL_EQUIVALENTS, PARTIAL_TRIALS, TRIALS, applicable_trials, apply_quantity_proposal,
    describe_price_source, has_inserted, insert_budget, is_lifting_work, normalized, quantity_proposal,
    unit_snapshot, validate_rows, work_units,
)
from .pricing import estimate_empty_price, price_candidates

FIELDS = ("name", "frequency", "count", "criteria", "price", "reference")
ROLE = Qt.ItemDataRole.UserRole


class QualityWindow(QDialog):
    """Edita y confirma el plan antes de exportar o incorporar partidas."""

    def __init__(self, app) -> None:
        """Restaura la revisión del proyecto o prepara propuestas para sus partidas."""
        super().__init__(app)
        self.app = app
        self.editor: LibraryEditorQt | None = None
        self.reviewed = False
        self.setWindowTitle(TOOL_LABEL)
        self.resize(1250, 690)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        library = QPushButton("Editar fichas del anejo…")
        library.clicked.connect(self.open_library)
        top.addWidget(library)
        self.suggest_button = QPushButton("Completar propuestas y recalcular cantidades")
        self.suggest_button.clicked.connect(self.suggest)
        top.addWidget(self.suggest_button)
        top.addStretch()
        layout.addLayout(top)
        manual = QHBoxLayout()
        self.unit = QComboBox()
        self.unit.setMinimumContentsLength(25)
        self.unit.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        manual.addWidget(QLabel("Unidad de obra:"))
        manual.addWidget(self.unit, 1)
        self.catalog = QComboBox()
        self.catalog.setMinimumContentsLength(32)
        self.catalog.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.catalog.setMaxVisibleItems(20)
        for entry in load_catalog():
            self.catalog.addItem(entry.label, entry.identifier)
        manual.addWidget(QLabel("Control / ensayo:"))
        manual.addWidget(self.catalog, 2)
        self.add_catalog_button = QPushButton("Añadir del catálogo")
        self.add_catalog_button.clicked.connect(self.add_catalog)
        manual.addWidget(self.add_catalog_button)
        self.add_button = QPushButton("Añadir fila libre")
        self.add_button.clicked.connect(self.add_manual)
        manual.addWidget(self.add_button)
        self.remove_button = QPushButton("Quitar filas seleccionadas")
        self.remove_button.clicked.connect(self.remove_rows)
        manual.addWidget(self.remove_button)
        layout.addLayout(manual)
        price_bar = QHBoxLayout()
        self.price_button = QPushButton("Consultar precios BCCA para la fila…")
        self.price_button.clicked.connect(self.choose_price)
        price_bar.addWidget(self.price_button)
        price_bar.addStretch()
        layout.addLayout(price_bar)
        self.table = QTableWidget(0, 8)
        self.table.setObjectName("qualityTrialsTable")
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setHorizontalHeaderLabels(("Incluir", "Unidad de obra", "Ensayo / prueba",
                                              "Frecuencia", "N.º", "Aceptación", "Precio directo/ud",
                                              "Referencia"))
        for column, width in enumerate((65, 220, 210, 165, 65, 260, 120, 180)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self._check_state_on_press: tuple[int, Qt.CheckState] | None = None
        self.table.cellPressed.connect(self._remember_check_state)
        self.table.cellClicked.connect(self._toggle_check_if_needed)
        self.table.itemChanged.connect(self.invalidate)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.review_button = QPushButton("Confirmar revisión")
        self.review_button.clicked.connect(self.review)
        actions.addWidget(self.review_button)
        actions.addStretch()
        self.insert_button = QPushButton("Insertar ensayos en el presupuesto")
        self.insert_button.clicked.connect(self.insert)
        actions.addWidget(self.insert_button)
        self.export_button = QPushButton("Generar anejo…")
        self.export_button.clicked.connect(self.export)
        actions.addWidget(self.export_button)
        layout.addLayout(actions)
        self.refresh_actions()
        saved = app.quality_assurance_state.get("rows", [])
        if saved:
            self.table.blockSignals(True)
            estimated = False
            obsolete_slip_rows = False
            for row in saved:
                if self._is_inapplicable_slip_row(row):
                    obsolete_slip_rows = True
                    continue
                estimated = self.append_row(row) or estimated
            self.table.blockSignals(False)
            self.reviewed = not estimated and not obsolete_slip_rows
        else:
            self.suggest()
        self.refresh_actions()
        app.budget_refreshed.connect(self.refresh_actions)

    def _remember_check_state(self, row: int, column: int) -> None:
        """Guarda el estado previo para ampliar el área de clic de la casilla."""
        self._check_state_on_press = None
        if column == 0:
            item = self.table.item(row, column)
            if item is not None:
                self._check_state_on_press = (row, item.checkState())

    def _toggle_check_if_needed(self, row: int, column: int) -> None:
        """Alterna la casilla si el clic fue en la celda y no en el indicador."""
        pressed = self._check_state_on_press
        self._check_state_on_press = None
        if column != 0 or pressed is None or pressed[0] != row:
            return
        item = self.table.item(row, column)
        if item is not None and item.checkState() == pressed[1]:
            item.setCheckState(
                Qt.CheckState.Unchecked if pressed[1] == Qt.CheckState.Checked else Qt.CheckState.Checked
            )

    def _is_inapplicable_slip_row(self, row: dict) -> bool:
        """Detecta resbaladicidad propuesta para trabajos de levantado."""
        item = work_units(self.app.budget_items).get(row.get("unit_id"))
        if item is None or not is_lifting_work(item):
            return False
        return (
            row.get("trial") in {"PAC-50", "ENS-19"}
            or "resbaladicidad" in normalized(str(row.get("name", "")))
        )

    def append_row(self, row: dict) -> bool:
        """Añade una fila con referencia estable a la partida de origen."""
        original = row
        criteria = correct_legacy_slip_criteria(row.get("trial", ""), row.get("criteria", ""))
        if criteria != row.get("criteria", ""):
            row = row | {"criteria": criteria}
        if not has_inserted(self.app.budget_items):
            item = work_units(self.app.budget_items).get(row["unit_id"])
            if (item is not None and row["snapshot"] == unit_snapshot(item)
                    and not str(row.get("count", "")).strip()):
                row = apply_quantity_proposal(item, row)
            row = estimate_empty_price(row, self.app.report_settings.currency)
        index = self.table.rowCount()
        self.table.insertRow(index)
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        check.setCheckState(Qt.CheckState.Checked if row.get("included", True) else Qt.CheckState.Unchecked)
        check.setData(ROLE, row)
        self.table.setItem(index, 0, check)
        code, chapter, summary, unit, quantity = row["snapshot"]
        label = f"{code} — {summary} ({quantity:g} {unit})"
        origin = QTableWidgetItem(label)
        origin.setFlags(origin.flags() & ~Qt.ItemFlag.ItemIsEditable)
        origin.setToolTip(f"{chapter} · {label}")
        self.table.setItem(index, 1, origin)
        for column, name in enumerate(FIELDS, 2):
            cell = QTableWidgetItem(str(row.get(name, "")))
            if name == "name":
                cell.setToolTip(str(row.get("details", "")))
            if name == "count" and row.get("quantity_source"):
                cell.setToolTip(row["quantity_source"]["basis"])
            if name == "price" and row.get("price_source"):
                source = row["price_source"]
                cell.setToolTip(describe_price_source(source))
            self.table.setItem(index, column, cell)
        return row is not original

    def rows(self) -> list[dict]:
        """Recoge todas las filas, preservando las exclusiones para futuras revisiones."""
        rows = [
            dict(self.table.item(index, 0).data(ROLE)) |
            {name: self.table.item(index, column).text() for column, name in enumerate(FIELDS, 2)} |
            {"included": self.table.item(index, 0).checkState() == Qt.CheckState.Checked}
            for index in range(self.table.rowCount())
        ]
        for row in rows:
            quantity_source = row.get("quantity_source")
            if quantity_source and (
                row["count"] != str(quantity_source["count"])
                or row["frequency"] != quantity_source["frequency"]
                or (row["name"] != quantity_source["name"]
                    and not quantity_source["basis"].startswith("Cantidad provisional:"))
            ):
                row.pop("quantity_source")
            source = row.get("price_source")
            if source:
                try:
                    same_price = Decimal(row["price"].replace(",", ".")) == Decimal(source["price"])
                except InvalidOperation:
                    same_price = False
                if not same_price or row["name"] != source["trial_name"]:
                    row.pop("price_source")
        return rows

    def choose_price(self) -> None:
        """Permite seleccionar expresamente una partida BCCA sin pisar precios sin aviso."""
        index = self.table.currentRow()
        if index < 0:
            QMessageBox.information(self, TOOL_LABEL, "Selecciona primero una fila de ensayo.")
            return
        if self.app.report_settings.currency != "EUR":
            QMessageBox.warning(self, TOOL_LABEL, "Los precios BCCA están en euros; revisa la moneda del proyecto.")
            return
        name = self.table.item(index, 2).text().strip()
        query, accepted = QInputDialog.getText(
            self, TOOL_LABEL, "Busca por palabras o código; deja vacío para ver propuestas orientativas:"
        )
        if not accepted:
            return
        try:
            candidates = price_candidates(name, query)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, TOOL_LABEL, f"No se pudo consultar la base BCCA: {exc}")
            return
        if not candidates:
            QMessageBox.information(
                self, TOOL_LABEL,
                "No hay coincidencias por unidad. Prueba otra búsqueda; las partidas con otras unidades "
                "no se pueden aplicar directamente a un número de ensayos.",
            )
            return
        labels = [f"{item.code} — {item.summary} — {item.price:g} €/{item.unit} (BCCA 2023)"
                  for item in candidates]
        selected, accepted = QInputDialog.getItem(
            self, TOOL_LABEL, "Comprueba el alcance y selecciona una partida:", labels, 0, False
        )
        if not accepted:
            return
        concept = candidates[labels.index(selected)]
        price_cell = self.table.item(index, 6)
        replacement = "\n\nSe sustituirá el precio que ya figura en la fila." if price_cell.text().strip() else ""
        if QMessageBox.question(
            self, TOOL_LABEL,
            f"{concept.code} — {concept.summary}\n\n{concept.text}\n\n"
            f"Precio BCCA 2023: {concept.price:g} €/{concept.unit}.{replacement}\n\n"
            "La partida puede cubrir solo una parte del control; comprueba su alcance.\n\n"
            "¿Aplicar este precio al ensayo seleccionado?",
        ) != QMessageBox.StandardButton.Yes:
            return
        check = self.table.item(index, 0)
        row = dict(check.data(ROLE))
        row["price_source"] = {
            "code": concept.code, "summary": concept.summary, "unit": concept.unit,
            "price": str(concept.price), "trial_name": name, "source": "BCCA 2023",
        }
        check.setData(ROLE, row)
        price_cell.setText(str(concept.price))
        price_cell.setToolTip(f"{concept.code} — {concept.summary} · BCCA 2023")
        self.invalidate()

    def suggest(self) -> None:
        """Completa candidatos y recalcula todas las cantidades, incluidas las desmarcadas."""
        units = work_units(self.app.budget_items)
        saved = [row for row in self.rows() if not self._is_inapplicable_slip_row(row)]
        existing = {(row["unit_id"], row.get("trial")) for row in saved}
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for row in saved:
            if (item := units.get(row["unit_id"])) is not None:
                snapshot = unit_snapshot(item)
                self.append_row(apply_quantity_proposal(item, row | {"snapshot": snapshot}))
        for key, item in units.items():
            for trial in applicable_trials(item):
                if (key, trial) in existing:
                    continue
                specification = TRIALS.get(trial)
                if specification is not None:
                    row = {"name": specification.name, "frequency": specification.frequency,
                           "criteria": specification.criteria, "count": ""}
                    if trial in PARTIAL_TRIALS:
                        parent = get_catalog_entry(PARTIAL_TRIALS[trial])
                        row.update({
                            "reference": parent.reference,
                            "details": f"Ensayo desglosado de {parent.label}. "
                                       "No incluye los demás ensayos ni inspecciones del control.",
                            "included": False,
                        })
                else:
                    entry = get_catalog_entry(trial)
                    row = {"name": entry.label, "frequency": entry.frequency, "criteria": entry.criteria,
                           "reference": entry.reference, "details": entry.details,
                           "count": "",
                           "included": False}
                self.append_row({"unit_id": key, "snapshot": unit_snapshot(item), "trial": trial, **row})
        self.table.blockSignals(False)
        self.invalidate()

    def add_catalog(self) -> None:
        """Añade a la UO la ficha PAC o el ensayo elegido en el catálogo."""
        key = self.unit.currentData()
        item = work_units(self.app.budget_items).get(key)
        identifier = self.catalog.currentData()
        if item is None or not identifier:
            return
        if any(row["unit_id"] == key and row.get("trial") == identifier for row in self.rows()):
            QMessageBox.information(self, TOOL_LABEL, "Esta ficha ya está asociada a la unidad de obra.")
            return
        entry = get_catalog_entry(identifier)
        self.table.blockSignals(True)
        self.append_row({
            "unit_id": key, "snapshot": unit_snapshot(item), "trial": identifier,
            "name": entry.label, "frequency": entry.frequency, "criteria": entry.criteria,
            "reference": entry.reference, "details": entry.details, "count": "",
        })
        self.table.blockSignals(False)
        self.table.setCurrentCell(self.table.rowCount() - 1, 2)
        self.invalidate()

    def add_manual(self) -> None:
        """Permite planificar ensayos no detectados, en cualquier UO."""
        key = self.unit.currentData()
        item = work_units(self.app.budget_items).get(key)
        if item is not None:
            self.table.blockSignals(True)
            self.append_row({"unit_id": key, "snapshot": unit_snapshot(item)})
            self.table.blockSignals(False)
            self.table.setCurrentCell(self.table.rowCount() - 1, 2)
            self.invalidate()

    def remove_rows(self) -> None:
        """Retira de la revisión solo las filas seleccionadas."""
        for index in sorted({cell.row() for cell in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(index)
        self.invalidate()

    def invalidate(self, *args) -> None:
        """Requiere una revisión nueva cuando cambia una estimación."""
        if args and isinstance(args[0], QTableWidgetItem) and args[0].column() in (2, 3, 4):
            index = args[0].row()
            check, count = self.table.item(index, 0), self.table.item(index, 4)
            if check is not None and count is not None:
                row = self.rows()[index]
                basis = row.get("quantity_source", {}).get("basis", "")
                blocked = self.table.blockSignals(True)
                count.setToolTip(basis)
                self.table.blockSignals(blocked)
        self.reviewed = False
        self.refresh_actions()

    def refresh_actions(self) -> None:
        """Sincroniza destinos, vigencia de la revisión y botones de inserción."""
        units = work_units(self.app.budget_items)
        if [self.unit.itemData(index) for index in range(self.unit.count())] != list(units):
            previous = self.unit.currentData()
            self.unit.clear()
            for key, item in units.items():
                self.unit.addItem(f"{item.code} — {item.summary}", key)
            index = self.unit.findData(previous)
            if index >= 0:
                self.unit.setCurrentIndex(index)
        inserted = has_inserted(self.app.budget_items)
        self.suggest_button.setEnabled(not inserted)
        self.add_button.setEnabled(not inserted and bool(units))
        self.add_catalog_button.setEnabled(not inserted and bool(units) and self.catalog.count() > 0)
        self.remove_button.setEnabled(not inserted)
        self.price_button.setEnabled(not inserted and bool(units))
        self.review_button.setEnabled(True)
        self.review_button.setText("Confirmar selección PAC" if inserted else "Confirmar revisión")
        self.table.setEnabled(True)
        blocked = self.table.blockSignals(True)
        try:
            for row in range(self.table.rowCount()):
                for column in range(1, self.table.columnCount()):
                    item = self.table.item(row, column)
                    if item is not None:
                        flags = item.flags()
                        updated = (
                            flags & ~Qt.ItemFlag.ItemIsEnabled if inserted
                            else flags | Qt.ItemFlag.ItemIsEnabled
                        )
                        if flags != updated:
                            item.setFlags(updated)
        finally:
            self.table.blockSignals(blocked)
        approved = [row for row in self.rows() if row["included"]]
        current = self.reviewed and bool(approved) and all(
            row["unit_id"] in units and row["snapshot"] == unit_snapshot(units[row["unit_id"]])
            and (not row.get("quantity_source") or row["quantity_source"]["basis"] == quantity_proposal(
                units[row["unit_id"]], row.get("trial", ""), row["frequency"]
            )[1])
            for row in approved
        )
        self.export_button.setEnabled(current)
        self.insert_button.setEnabled(not inserted and current and all(row["price"].strip() for row in approved))
        if inserted:
            self.status.setText(
                "Selección PAC revisada. Las partidas del presupuesto no cambian; guarda el proyecto."
                if current else
                "Ensayos ya incorporados. Ajusta «Incluir» para el PAC y confirma la selección."
            )
        else:
            self.status.setText("Plan revisado." if current else "Pendiente de revisión.")
        if current and not inserted and not self.insert_button.isEnabled():
            self.status.setText("Plan revisado. Completa los precios y confirma de nuevo para insertar.")

    def review(self) -> None:
        """Guarda la revisión únicamente tras validar las filas incluidas."""
        rows = self.rows()
        try:
            validate_rows([row for row in rows if row["included"]], work_units(self.app.budget_items))
        except ValueError as exc:
            QMessageBox.warning(self, TOOL_LABEL, str(exc))
            return
        included = {(row["unit_id"], row.get("trial")) for row in rows if row["included"]}
        overlap = any(
            (row["unit_id"], PARTIAL_TRIALS[row["trial"]]) in included
            or (row["trial"] in PARTIAL_EQUIVALENTS
                and (row["unit_id"], PARTIAL_EQUIVALENTS[row["trial"]]) in included)
            for row in rows if row["included"] and row.get("trial") in PARTIAL_TRIALS
        ) or any(
            (row["unit_id"], "concrete") in included
            for row in rows if row["included"] and row.get("trial") in {"PAC-16", "PAC-17"}
        )
        warning = (
            "Hay controles o ensayos con alcances potencialmente solapados en la misma unidad de obra. "
            "Comprueba que no se dupliquen su alcance ni su coste.\n\n"
        ) if overlap else ""
        if any(row.get("quantity_source") for row in rows if row["included"]):
            warning += (
                "Las cantidades automáticas son orientativas. Los valores provisionales y las entregas "
                "estimadas de hormigón deben revisarse conforme al proyecto y su pliego.\n\n"
            )
        inserted = has_inserted(self.app.budget_items)
        question = (
            "¿Confirmas la selección de ensayos que se incluirán en el anejo PAC? "
            "Esto no modifica las partidas ya incorporadas al presupuesto."
            if inserted else
            "¿Has comprobado que los ensayos, cantidades y criterios de aceptación "
            "se ajustan al proyecto y su pliego?"
        )
        answer = QMessageBox.question(self, TOOL_LABEL, warning + question)
        if answer == QMessageBox.StandardButton.Yes:
            self.app.quality_assurance_state = {"rows": rows}
            self.reviewed = True
            self.app._mark_dirty()
            self.refresh_actions()

    def insert(self) -> bool:
        """Incorpora exclusivamente la revisión vigente y con precios."""
        if not self.insert_button.isEnabled():
            return False
        try:
            insert_budget(self.app, [row for row in self.rows() if row["included"]])
        except ValueError as exc:
            QMessageBox.warning(self, TOOL_LABEL, str(exc))
            return False
        self.refresh_actions()
        return True

    def open_library(self) -> None:
        """Abre las fichas editables con registro de revisiones."""
        if self.editor is not None and self.editor.isVisible():
            self.editor.raise_()
            return
        try:
            self.editor = LibraryEditorQt(
                self, shared_library_path(self.app, "quality_assurance", LIBRARY_PATH),
                "Fichas del plan de aseguramiento y control de la calidad",
                used_members=set(DOCUMENTS), track_changes=True,
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, TOOL_LABEL, str(exc))
            return
        self.editor.show()

    def export(self) -> None:
        """Escribe el anejo sin sustituir el destino si falla su generación."""
        if not self.export_button.isEnabled():
            return
        if self.editor is not None and self.editor.dirty:
            QMessageBox.warning(self, TOOL_LABEL, "Guarda o descarta la edición de la ficha antes de exportar.")
            return
        selection = get_document_save_path(
            self, "Generar anejo", "Plan de control de calidad.pdf",
            document_section="DOC01",
            annex_tool="quality",
        )
        if selection is None:
            return
        target, _output_format = selection

        def write_export() -> None:
            """Sustituye el anejo únicamente después de generar una copia completa."""
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                pending = Path(folder) / target.name
                write_document(self.app, pending, self.rows())
                pending.replace(target)

        try:
            write_export()
        except (ImportError, OSError, ValueError) as exc:
            QMessageBox.warning(self, TOOL_LABEL, str(exc))
            return
        if has_inserted(self.app.budget_items):
            QMessageBox.information(self, TOOL_LABEL, f"Anejo guardado:\n{target}")
            return
        if not self.insert_button.isEnabled():
            missing = [
                (index, row) for index, row in enumerate(self.rows())
                if row["included"] and not row["price"].strip()
            ]
            if not missing:
                QMessageBox.warning(
                    self, TOOL_LABEL, f"Anejo guardado:\n{target}\n\n"
                    "No se han incorporado los controles al presupuesto. "
                    "Actualiza y confirma de nuevo la revisión antes de insertarlos.",
                )
                return
            details = "\n".join(
                f"• {row['snapshot'][0]} — {row['name']}" for _, row in missing[:10]
            )
            if len(missing) > 10:
                details += f"\n• Y {len(missing) - 10} controles más."
            QMessageBox.information(
                self, TOOL_LABEL, f"Anejo guardado:\n{target}\n\n"
                "No se han incorporado los controles al presupuesto porque faltan precios "
                f"en estas filas marcadas:\n{details}\n\n"
                "Completa los precios en la tabla o consulta BCCA, confirma de nuevo la revisión "
                "y utiliza «Insertar ensayos en el presupuesto». Después vuelve a generar el "
                "anejo y guarda el proyecto.",
            )
            self.table.setCurrentCell(missing[0][0], 6)
            self.table.setFocus()
            return
        if QMessageBox.question(
            self, TOOL_LABEL,
            f"Anejo guardado:\n{target}\n\n"
            "¿Deseas incorporar al presupuesto los controles marcados? "
            "Se utilizará el capítulo de control de calidad existente o se creará uno nuevo.",
        ) != QMessageBox.StandardButton.Yes:
            return
        if not self.insert():
            return
        try:
            write_export()
        except (ImportError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, TOOL_LABEL,
                "Los controles se han incorporado al presupuesto, pero no se ha podido actualizar "
                f"el anejo guardado. Vuelve a generarlo y guarda el proyecto.\n\n{exc}",
            )
            return
        QMessageBox.information(
            self, TOOL_LABEL,
            f"Anejo actualizado:\n{target}\n\nControles incorporados al presupuesto. "
            "Guarda el proyecto para conservar los cambios.",
        )

    def closeEvent(self, event) -> None:
        """Respeta la protección de cambios pendientes del editor de fichas."""
        if self.editor is not None and self.editor.isVisible() and not self.editor.close():
            event.ignore()
            return
        super().closeEvent(event)
