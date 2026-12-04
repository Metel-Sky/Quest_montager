from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Must run before QApplication: play VP9/WebM via Qt FFmpeg, not Windows WMF.
from montager.media_proxy import ensure_qt_ffmpeg_backend

ensure_qt_ffmpeg_backend()

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from montager import __version__
from montager.ui.main_window import MainWindow

APP_NAME = "Montager Quest"
ORG_NAME = "MontagerQuest"


def _app_icon() -> QIcon:
    """Yellow rounded tile with MQ — disk assets first (never draw M over them)."""
    icon = QIcon()
    assets = ROOT / "assets"
    loaded = 0
    for size in (16, 24, 32, 48, 64, 128, 256):
        path = assets / f"montager_quest_icon_{size}.png"
        if not path.is_file():
            continue
        pix = QPixmap(str(path))
        if pix.isNull():
            continue
        icon.addPixmap(pix)
        loaded += 1
    ico = assets / "montager_quest_icon.ico"
    if ico.is_file():
        icon.addFile(str(ico))
        loaded += 1
    if loaded:
        return icon

    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#d4b24a"))
        margin = max(1, size // 16)
        radius = max(3, size * 12 // 64)
        painter.drawRoundedRect(
            margin, margin, size - 2 * margin, size - 2 * margin, radius, radius
        )
        painter.setPen(QColor("#1b1b1d"))
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(max(9, int(size * 0.42)))
        painter.setFont(font)
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "MQ")
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def _set_windows_app_id(app_id: str) -> None:
    """So the taskbar uses our shortcut/branded exe icon instead of generic Python."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def main() -> int:
    # New id forces Windows to drop the cached old "M" taskbar glyph.
    _set_windows_app_id("MontagerQuest.App.MQ.v2")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)
    icon = _app_icon()
    app.setWindowIcon(icon)
    win = MainWindow()
    win.setWindowIcon(icon)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
