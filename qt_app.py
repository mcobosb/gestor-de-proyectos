"""Arranque y splash screen del frontend PySide6."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QElapsedTimer, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen

from app_paths import application_directory
from budget_config import APPLICATION_NAME, APPLICATION_RELEASE_DATE, APPLICATION_VERSION
from budget_qt_window import BudgetMainWindow


def show_startup_splash(app: QApplication) -> QSplashScreen | None:
    """Muestra la imagen inicial a 520 px de ancho con barra de progreso y versión."""
    image_path = application_directory(__file__) / "iconos" / "Arranque.jpg"
    pixmap = QPixmap(str(image_path))
    if pixmap.isNull():
        return None
    pixmap = pixmap.scaledToWidth(520, Qt.TransformationMode.SmoothTransformation)
    rounded = QPixmap(pixmap.size())
    rounded.fill(Qt.GlobalColor.transparent)
    outline = QPainterPath()
    outline.addRoundedRect(QRectF(rounded.rect()), 12, 12)
    with QPainter(rounded) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(outline, QBrush(pixmap))
    
    splash = QSplashScreen(rounded, Qt.WindowType.FramelessWindowHint)
    splash.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    
    # Agregar barra de progreso al splash screen
    splash._progress_bar_enabled = True
    splash._progress_value = 0
    splash._progress_max = 100
    
    # Función para dibujar la barra de progreso
    original_draw_contents = splash.drawContents
    
    def draw_contents_with_progress(painter: QPainter) -> None:
        original_draw_contents(painter)
        
        if hasattr(splash, '_progress_bar_enabled') and splash._progress_bar_enabled:
            # Dibujar barra de progreso en la parte inferior
            height = splash.height()
            width = splash.width()
            bar_height = 6
            bar_y = height - 15
            
            # Fondo gris oscuro
            painter.fillRect(10, bar_y, width - 20, bar_height, QColor(60, 60, 60))
            
            # Barra de progreso azul
            progress_width = int((width - 20) * splash._progress_value / splash._progress_max)
            painter.fillRect(10, bar_y, progress_width, bar_height, QColor(70, 130, 180))
            
            # Texto de versión al lado de la barra
            version_text = f"v{APPLICATION_VERSION} · {APPLICATION_RELEASE_DATE.strftime('%d.%m.%Y')}"
            font = QFont("Segoe UI", 8)
            font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            painter.setFont(font)
            painter.setPen(QColor(180, 180, 180))
            painter.drawText(10, bar_y - 5, version_text)
    
    splash.drawContents = draw_contents_with_progress
    splash.show()
    app.processEvents()
    return splash


def update_splash_progress(splash: QSplashScreen | None, value: int, max_value: int = 100) -> None:
    """Actualiza el valor de la barra de progreso del splash screen."""
    if splash is not None and hasattr(splash, '_progress_value'):
        splash._progress_value = min(value, max_value)
        splash._progress_max = max_value
        splash.update()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()


def animate_progress(splash: QSplashScreen | None, start: int, end: int, duration_ms: int) -> None:
    """Anima la barra de progreso de forma suave durante un período específico."""
    if splash is None:
        return
    
    app = QApplication.instance()
    if app is None:
        return
    
    elapsed_local = QElapsedTimer()
    elapsed_local.start()
    
    while elapsed_local.elapsed() < duration_ms:
        progress = start + (end - start) * elapsed_local.elapsed() / duration_ms
        update_splash_progress(splash, int(progress), 100)
        app.processEvents()
        QTimer.singleShot(10, lambda: None)
        app.processEvents()


def main() -> int:
    """Inicia el ciclo de eventos principal de PySide6."""
    os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APPLICATION_NAME)
    app.setOrganizationName("mcobosb")
    app.setWindowIcon(
        QIcon(str(application_directory(__file__) / "iconos" / "logo.ico"))
    )
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    elapsed = QElapsedTimer()
    splash = show_startup_splash(app)
    elapsed.start()
    
    # Animar progreso inicial (0-20%) mientras se preparan componentes
    animate_progress(splash, 0, 20, 300)
    
    # Animar carga de ventana (20-70%)
    update_splash_progress(splash, 20, 100)
    app.processEvents()
    window = BudgetMainWindow()
    animate_progress(splash, 20, 70, 300)
    
    if splash is None:
        window.showMaximized()
        window.open_latest_project()
    else:
        def show_main_window() -> None:
            """Retira la imagen antes de mostrar la ventana maximizada."""
            # Animar el último tramo (70-100%)
            animate_progress(splash, 70, 100, 400)
            splash.hide()
            window.showMaximized()
            splash.close()
            window.open_latest_project()

        # Ajustar el tiempo basándose en cuánto ya transcurrió
        remaining_time = max(0, 1000 - elapsed.elapsed())
        QTimer.singleShot(remaining_time, window, show_main_window)
    return app.exec()
