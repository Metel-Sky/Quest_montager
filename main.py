from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from montager import __version__
from montager.ui.main_window import MainWindow

APP_NAME = "Montager Quest"
ORG_NAME = "MontagerQuest"


def _app_icon() -> QIcon:
    """Yellow rounded tile with M — same family as Quest Builder's Q icon."""
    icon = QIcon()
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
        font.setPixelSize(max(10, int(size * 0.55)))
        painter.setFont(font)
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "M")
        painter.end()
        icon.addPixmap(pixmap)
    # Prefer on-disk asset if present (for taskbar / shortcuts).
    asset = ROOT / "assets" / "montager_quest_icon_256.png"
    if asset.is_file():
        icon.addFile(str(asset))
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
    _set_windows_app_id("MontagerQuest.App")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(_app_icon())
    win = MainWindow()
    win.setWindowIcon(app.windowIcon())
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
