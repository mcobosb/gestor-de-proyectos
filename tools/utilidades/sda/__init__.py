"""Utilidad de documentación para contratos específicos SDA."""

TOOL_LABEL = "Documentación SDA"
TOOL_ORDER = 10


def open_tool_qt(app) -> None:
    """Abre la utilidad sin requerir un presupuesto."""
    from .qt_window import SdaWindow

    for window in app._project_windows:
        if isinstance(window, SdaWindow) and window.isVisible():
            window.raise_()
            window.activateWindow()
            return
    window = SdaWindow(app)
    app._project_windows.append(window)
    window.show()
