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

    for window in app._project_windows:
        if isinstance(window, SdaWindow) and window.isVisible():
            window.raise_()
            window.activateWindow()
            return
    settings = settings_directory(app) / "sda_biblioteca.json"
    folder = None
    if settings.exists():
        try:
            saved = json.loads(settings.read_text(encoding="utf-8"))
            folder = Path(saved["carpeta"])
            selected = Path(saved["plantilla"]) if saved.get("plantilla") else None
            prepare_library(folder, selected)
            load_library(folder)
        except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(app, TOOL_LABEL, f"No se puede cargar la biblioteca SDA:\n{exc}")
            folder = None
    if folder is None:
        with native_dialogs_on_windows():
            selected = QFileDialog.getExistingDirectory(app, "Seleccionar biblioteca SDA")
        if not selected:
            return
        folder = Path(selected).resolve()
        try:
            prepare_library(folder)
            load_library(folder)
            settings.write_text(json.dumps({"carpeta": str(folder)}, ensure_ascii=False), encoding="utf-8")
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(app, TOOL_LABEL, f"No se puede utilizar la biblioteca SDA:\n{exc}")
            return
    window = SdaWindow(app, folder)
    app._project_windows.append(window)
    window.show()
