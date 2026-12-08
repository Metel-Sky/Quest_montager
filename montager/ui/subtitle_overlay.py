from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QWidget


HANDLE = 8
MIN_FRAC = 0.04
MAX_FRAC = 1.0

# Default: wide band near the bottom (typical burned-in subtitles).
DEFAULT_NORM = (0.04, 0.78, 0.92, 0.18)


class SubtitleOverlay(QWidget):
    """Resizable rectangle over the video picture — zone with burned-in text."""

    rect_changed = Signal(float, float, float, float)  # x, y, w, h

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._video_rect = QRect()
        self._norm = DEFAULT_NORM
        self._drag: str | None = None
        self._press_pos = QPoint()
        self._press_norm = DEFAULT_NORM
        self.hide()

    def set_video_rect(self, rect: QRect) -> None:
        self._video_rect = QRect(rect)
        self.update()

    def set_norm_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._norm = self._clamp(x, y, w, h)
        self.update()

    def norm_rect(self) -> tuple[float, float, float, float]:
        return self._norm

    def begin(self, x: float | None = None, y: float | None = None,
              w: float | None = None, h: float | None = None) -> None:
        if x is None:
            x, y, w, h = DEFAULT_NORM
        self.set_norm_rect(float(x), float(y), float(w), float(h))
        self.show()
        self.raise_()
        self.update()

    def end(self) -> None:
        self._drag = None
        self.hide()

    def _clamp(self, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        w = max(MIN_FRAC, min(MAX_FRAC, float(w)))
        h = max(MIN_FRAC, min(MAX_FRAC, float(h)))
        x = max(0.0, min(1.0 - w, float(x)))
        y = max(0.0, min(1.0 - h, float(y)))
        return (x, y, w, h)

    def _frame_rect(self) -> QRect:
        vr = self._video_rect
        if vr.isEmpty():
            return QRect()
        x, y, w, h = self._norm
        return QRect(
            vr.left() + int(round(vr.width() * x)),
            vr.top() + int(round(vr.height() * y)),
            max(1, int(round(vr.width() * w))),
            max(1, int(round(vr.height() * h))),
        )

    def _handles(self, fr: QRect) -> dict[str, QRect]:
        hs = HANDLE
        half = hs // 2
        return {
            "tl": QRect(fr.left() - half, fr.top() - half, hs, hs),
            "tr": QRect(fr.right() - half, fr.top() - half, hs, hs),
            "bl": QRect(fr.left() - half, fr.bottom() - half, hs, hs),
            "br": QRect(fr.right() - half, fr.bottom() - half, hs, hs),
            "t": QRect(fr.center().x() - half, fr.top() - half, hs, hs),
            "b": QRect(fr.center().x() - half, fr.bottom() - half, hs, hs),
            "l": QRect(fr.left() - half, fr.center().y() - half, hs, hs),
            "r": QRect(fr.right() - half, fr.center().y() - half, hs, hs),
        }

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._video_rect.isEmpty():
            return
        fr = self._frame_rect()
        if fr.isEmpty():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dim = QColor(0, 0, 0, 110)
        vr = self._video_rect
        p.fillRect(QRect(vr.left(), vr.top(), vr.width(), max(0, fr.top() - vr.top())), dim)
        p.fillRect(
            QRect(vr.left(), fr.bottom() + 1, vr.width(), max(0, vr.bottom() - fr.bottom())),
            dim,
        )
        p.fillRect(QRect(vr.left(), fr.top(), max(0, fr.left() - vr.left()), fr.height()), dim)
        p.fillRect(
            QRect(fr.right() + 1, fr.top(), max(0, vr.right() - fr.right()), fr.height()),
            dim,
        )

        tint = QColor(212, 160, 23, 45)
        p.fillRect(fr, tint)
        pen = QPen(QColor("#f5c518"), 1.6)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(fr).adjusted(0.5, 0.5, -0.5, -0.5))

        p.setPen(QPen(QColor("#1a1a1a"), 1))
        p.setBrush(QColor("#f5c518"))
        for rect in self._handles(fr).values():
            p.drawRect(rect)

    def _hit(self, pos: QPoint) -> str | None:
        fr = self._frame_rect()
        if fr.isEmpty():
            return None
        for name, rect in self._handles(fr).items():
            if rect.adjusted(-2, -2, 2, 2).contains(pos):
                return name
        if fr.contains(pos):
            return "move"
        return None

    def _cursor_for(self, hit: str | None):
        return {
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
            "t": Qt.CursorShape.SizeVerCursor,
            "b": Qt.CursorShape.SizeVerCursor,
            "l": Qt.CursorShape.SizeHorCursor,
            "r": Qt.CursorShape.SizeHorCursor,
            "move": Qt.CursorShape.SizeAllCursor,
        }.get(hit or "", Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        hit = self._hit(pos)
        if not hit:
            event.ignore()
            return
        self._drag = hit
        self._press_pos = pos
        self._press_norm = self._norm
        self.setCursor(self._cursor_for(hit))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if self._drag is None:
            self.setCursor(self._cursor_for(self._hit(pos)))
            event.ignore()
            return
        vr = self._video_rect
        if vr.width() <= 0 or vr.height() <= 0:
            event.accept()
            return
        dx = (pos.x() - self._press_pos.x()) / vr.width()
        dy = (pos.y() - self._press_pos.y()) / vr.height()
        x0, y0, w0, h0 = self._press_norm
        mode = self._drag
        if mode == "move":
            x, y, w, h = x0 + dx, y0 + dy, w0, h0
        elif mode == "tl":
            x, y, w, h = x0 + dx, y0 + dy, w0 - dx, h0 - dy
        elif mode == "tr":
            x, y, w, h = x0, y0 + dy, w0 + dx, h0 - dy
        elif mode == "bl":
            x, y, w, h = x0 + dx, y0, w0 - dx, h0 + dy
        elif mode == "br":
            x, y, w, h = x0, y0, w0 + dx, h0 + dy
        elif mode == "t":
            x, y, w, h = x0, y0 + dy, w0, h0 - dy
        elif mode == "b":
            x, y, w, h = x0, y0, w0, h0 + dy
        elif mode == "l":
            x, y, w, h = x0 + dx, y0, w0 - dx, h0
        else:  # r
            x, y, w, h = x0, y0, w0 + dx, h0
        self._norm = self._clamp(x, y, w, h)
        self.rect_changed.emit(*self._norm)
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag is not None:
            self._drag = None
            self.setCursor(self._cursor_for(self._hit(event.position().toPoint())))
            self.rect_changed.emit(*self._norm)
            event.accept()
            return
        event.ignore()
