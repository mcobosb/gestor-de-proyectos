"""Utilidad de documentación para contratos específicos SDA."""

TOOL_LABEL = "Documentación SDA"
TOOL_ORDER = 10


def settings_directory(app):
    """Guarda preferencias SDA fuera del árbol de código también en desarrollo."""
    import os
    from pathlib import Path

    directory = app.preferences_path.parent
    if directory.resolve() == Path(__file__).resolve().parents[3]:
        directory = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Gestor de Proyectos"
        directory.mkdir(parents=True, exist_ok=True)
    return directory


def open_tool_qt(app) -> None:
    """Abre la utilidad sin requerir un presupuesto."""
    import json
    from pathlib import Path
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from qt_localization import native_dialogs_on_windows
    from .generation import load_library, prepare_library
    from .qt_window import SdaWindow
    from .zip_library import SdaZipLibrary

    for window in app._project_windows:
        if isinstance(window, SdaWindow) and window.isVisible():
            window.raise_()
            window.activateWindow()
            return
    settings = settings_directory(app) / "sda_biblioteca.json"
    folder = None
    zip_library = None
    saved = {}
    if settings.exists():
        try:
            saved = json.loads(settings.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                raise ValueError("La configuración de la biblioteca SDA no es válida.")
            if saved.get("zip"):
                zip_library = SdaZipLibrary(Path(saved["zip"]))
                folder = zip_library.root
            elif saved.get("carpeta"):
                folder = Path(saved["carpeta"])
                selected = Path(saved["plantilla"]) if saved.get("plantilla") else None
                prepare_library(folder, selected)
                load_library(folder)
        except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(app, TOOL_LABEL, f"No se puede cargar la biblioteca SDA:\n{exc}")
            if isinstance(saved, dict) and saved.get("zip"):
                return
            folder = None
    if folder is None:
        kind = QMessageBox.question(
            app, TOOL_LABEL,
            "¿La biblioteca SDA es un archivo ZIP?\n\n"
            "Elige «No» si utilizas una carpeta.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.No,
        )
        if kind == QMessageBox.StandardButton.Cancel:
            return
        with native_dialogs_on_windows():
            if kind == QMessageBox.StandardButton.Yes:
                selected, _ = QFileDialog.getOpenFileName(app, "Seleccionar biblioteca SDA ZIP", "", "Archivos ZIP (*.zip)")
            else:
                selected = QFileDialog.getExistingDirectory(app, "Seleccionar biblioteca SDA")
        if not selected:
            return
        source = Path(selected).resolve()
        try:
            if kind == QMessageBox.StandardButton.Yes:
                zip_library = SdaZipLibrary(source)
                folder = zip_library.root
                preference = {"zip": str(source)}
            else:
                folder = source
                prepare_library(folder)
                load_library(folder)
                preference = {"carpeta": str(folder)}
            from budget_project import atomic_json_write
            atomic_json_write(settings, preference)
        except (OSError, UnicodeError, ValueError) as exc:
            if zip_library is not None:
                zip_library.close()
            QMessageBox.critical(app, TOOL_LABEL, f"No se puede utilizar la biblioteca SDA:\n{exc}")
            return
    try:
        window = SdaWindow(app, folder, zip_library=zip_library)
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        if zip_library is not None:
            zip_library.close()
        QMessageBox.critical(app, TOOL_LABEL, f"No se puede abrir la biblioteca SDA:\n{exc}")
        return
    app._project_windows.append(window)
    window.show()
