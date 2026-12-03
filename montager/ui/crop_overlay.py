from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPen, QWheelEvent
from PySide6.QtWidgets import QWidget


HANDLE = 8
LOCK_BTN = 18
LOCK_MARGIN = 4
MIN_FRAC = 0.08
MAX_FRAC_LAYOUT = 3.0
POS_MIN = -2.0
POS_MAX = 2.0

MODE_AREA = "area"
MODE_LAYOUT = "layout"


class CropOverlay(QWidget):
    """Interactive crop frame on the working canvas.

    ``area`` — canvas window to keep (may cover empty canvas / off-frame video).
    ``layout`` — scale / move the video on the black canvas.

    Top-right lock toggles aspect-ratio constraint while resizing.
    """

    rect_changed = Signal(float, float, float, float)  # x, y, w, h

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._video_rect = QRect()
        self._norm = (0.0, 0.0, 1.0, 1.0)
        self._mode = MODE_LAYOUT
        self._aspect_locked = True  # closed lock = keep proportions
        self._drag: str | None = None
        self._press_pos = QPoint()
        self._press_norm = (0.0, 0.0, 1.0, 1.0)
        self.hide()

    def set_mode(self, mode: str) -> None:
        self._mode = MODE_AREA if mode == MODE_AREA else MODE_LAYOUT
        self._norm = self._clamp(*self._norm)
        self.update()

    def mode(self) -> str:
        return self._mode

    def aspect_locked(self) -> bool:
        return self._aspect_locked

    def set_aspect_locked(self, locked: bool) -> None:
        self._aspect_locked = bool(locked)
        self.update()

    def set_video_rect(self, rect: QRect) -> None:
        self._video_rect = QRect(rect)
        self.update()

    def set_norm_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._norm = self._clamp(x, y, w, h)
        self.update()

    def norm_rect(self) -> tuple[float, float, float, float]:
        return self._norm

    def begin(
        self,
        x: float = 0.0,
        y: float = 0.0,
        w: float = 1.0,
        h: float = 1.0,
        *,
        mode: str = MODE_LAYOUT,
    ) -> None:
        self._mode = MODE_AREA if mode == MODE_AREA else MODE_LAYOUT
        self._aspect_locked = True
        self.set_norm_rect(x, y, w, h)
        self.show()
        self.raise_()
        self.update()

    def end(self) -> None:
        self._drag = None
        self.hide()

    def _clamp(self, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        # Both tools share the canvas coordinate space. Area crop may extend past
        # the video picture (and even past the working canvas) so a shifted clip
        # can still be framed with image masks.
        w = max(MIN_FRAC, min(MAX_FRAC_LAYOUT, float(w)))
        h = max(MIN_FRAC, min(MAX_FRAC_LAYOUT, float(h)))
        x = max(POS_MIN, min(POS_MAX, float(x)))
        y = max(POS_MIN, min(POS_MAX, float(y)))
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

    def _lock_rect(self, fr: QRect) -> QRect:
        """Lock button inside the crop frame, top-right."""
        if fr.isEmpty() or fr.width() < LOCK_BTN + 4 or fr.height() < LOCK_BTN + 4:
            return QRect()
        return QRect(
            fr.right() - LOCK_MARGIN - LOCK_BTN + 1,
            fr.top() + LOCK_MARGIN,
            LOCK_BTN,
            LOCK_BTN,
        )

    def _handles(self, fr: QRect) -> dict[str, QRect]:
        hs = HANDLE
        half = hs // 2
        return {
            "tl": QRect(fr.left() - half, fr.top() - half, hs, hs),
            "tr": QRect(fr.right() - half, fr.top() - half, hs, hs),
            "bl": QRect(fr.left() - half, fr.bottom() - half, hs, hs),
            "br": QRect(fr.right() - half, fr.bottom() - half, hs, hs),
        }

    def _draw_lock(self, p: QPainter, rect: QRect) -> None:
        if rect.isEmpty():
            return
        p.save()
        # 50% transparent button
        bg = QColor(30, 30, 34, 128)
        fg = QColor(242, 242, 244, 128)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(rect), 3.0, 3.0)

        # Lock body (centered in button)
        cx = rect.center().x()
        cy = rect.center().y() + 1
        body = QRectF(cx - 4.0, cy - 1.0, 8.0, 6.5)
        p.setPen(QPen(fg, 1.2))
        p.setBrush(QColor(fg.red(), fg.green(), fg.blue(), 40))
        p.drawRoundedRect(body, 1.2, 1.2)

        # Shackle
        shackle = QPainterPath()
        if self._aspect_locked:
            # Closed lock — shackle attached to body
            shackle.moveTo(cx - 2.6, cy - 1.0)
            shackle.cubicTo(cx - 2.6, cy - 6.2, cx + 2.6, cy - 6.2, cx + 2.6, cy - 1.0)
        else:
            # Open lock — shackle lifted / open to the side
            shackle.moveTo(cx - 2.6, cy - 1.0)
            shackle.cubicTo(cx - 2.6, cy - 6.2, cx + 1.2, cy - 6.8, cx + 3.4, cy - 4.2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shackle)

        # Keyhole
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        p.drawEllipse(QPointF(cx, cy + 0.8), 1.1, 1.1)
        p.drawRect(QRectF(cx - 0.55, cy + 0.8, 1.1, 2.4))
        p.restore()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._video_rect.isEmpty():
            return
        fr = self._frame_rect()
        if fr.isEmpty():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dim = QColor(0, 0, 0, 140 if self._mode == MODE_AREA else 120)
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

        pen = QPen(QColor("#f2f2f4"), 1.5)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(fr).adjusted(0.5, 0.5, -0.5, -0.5))

        if self._mode == MODE_AREA:
            p.setPen(QPen(QColor(255, 255, 255, 60), 1))
            for i in (1, 2):
                gx = fr.left() + fr.width() * i / 3
                gy = fr.top() + fr.height() * i / 3
                p.drawLine(int(gx), fr.top(), int(gx), fr.bottom())
                p.drawLine(fr.left(), int(gy), fr.right(), int(gy))

        p.setPen(QPen(QColor("#ffffff"), 1))
        p.setBrush(QColor("#3d8bfd"))
        for rect in self._handles(fr).values():
            p.drawRect(rect)

        self._draw_lock(p, self._lock_rect(fr))

    def _hit(self, pos: QPoint) -> str | None:
        fr = self._frame_rect()
        if fr.isEmpty():
            return None
        lock = self._lock_rect(fr)
        if not lock.isEmpty() and lock.adjusted(-2, -2, 2, 2).contains(pos):
            return "lock"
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
            "move": Qt.CursorShape.SizeAllCursor,
            "lock": Qt.CursorShape.PointingHandCursor,
        }.get(hit or "", Qt.CursorShape.ArrowCursor)

    def _apply_aspect(
        self, mode: str, x0: float, y0: float, w0: float, h0: float, dx: float, dy: float
    ) -> tuple[float, float, float, float]:
        """Resize from a corner while keeping the aspect of the press rect."""
        aspect = w0 / max(1e-9, h0)
        x1, y1 = x0 + w0, y0 + h0
        use_w = abs(dx / max(w0, 1e-9)) >= abs(dy / max(h0, 1e-9))

        if mode == "br":
            if use_w:
                w = w0 + dx
                h = w / aspect
            else:
                h = h0 + dy
                w = h * aspect
            return (x0, y0, w, h)
        if mode == "tl":
            if use_w:
                w = w0 - dx
                h = w / aspect
            else:
                h = h0 - dy
                w = h * aspect
            return (x1 - w, y1 - h, w, h)
        if mode == "tr":
            if use_w:
                w = w0 + dx
                h = w / aspect
            else:
                h = h0 - dy
                w = h * aspect
            return (x0, y1 - h, w, h)
        # bl
        if use_w:
            w = w0 - dx
            h = w / aspect
        else:
            h = h0 + dy
            w = h * aspect
        return (x1 - w, y0, w, h)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        hit = self._hit(pos)
        if not hit:
            event.ignore()
            return
        if hit == "lock":
            self._aspect_locked = not self._aspect_locked
            self.update()
            event.accept()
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
        x1, y1 = x0 + w0, y0 + h0
        mode = self._drag
        if mode == "move":
            x, y, w, h = x0 + dx, y0 + dy, w0, h0
        elif self._aspect_locked:
            x, y, w, h = self._apply_aspect(mode, x0, y0, w0, h0, dx, dy)
        elif mode == "tl":
            x, y, w, h = x0 + dx, y0 + dy, w0 - dx, h0 - dy
        elif mode == "tr":
            x, y, w, h = x0, y0 + dy, w0 + dx, h0 - dy
        elif mode == "bl":
            x, y, w, h = x0 + dx, y0, w0 - dx, h0 + dy
        else:
            x, y, w, h = x0, y0, w0 + dx, h0 + dy

        if mode != "move":
            max_w = MAX_FRAC_LAYOUT
            max_h = MAX_FRAC_LAYOUT
            if self._aspect_locked:
                aspect = w0 / max(1e-9, h0)
                # Clamp size, then re-anchor the fixed corner.
                w = max(MIN_FRAC, min(max_w, w))
                h = w / aspect
                if h < MIN_FRAC:
                    h = MIN_FRAC
                    w = h * aspect
                if h > max_h:
                    h = max_h
                    w = h * aspect
                if w > max_w:
                    w = max_w
                    h = w / aspect
                if mode == "br":
                    x, y = x0, y0
                elif mode == "tl":
                    x, y = x1 - w, y1 - h
                elif mode == "tr":
                    x, y = x0, y1 - h
                else:
                    x, y = x1 - w, y0
            else:
                if w < MIN_FRAC:
                    if mode in ("tl", "bl"):
                        x = x1 - MIN_FRAC
                    w = MIN_FRAC
                if h < MIN_FRAC:
                    if mode in ("tl", "tr"):
                        y = y1 - MIN_FRAC
                    h = MIN_FRAC
                if w > max_w:
                    if mode in ("tl", "bl"):
                        x = x1 - max_w
                    w = max_w
                if h > max_h:
                    if mode in ("tl", "tr"):
                        y = y1 - max_h
                    h = max_h
        self._norm = self._clamp(x, y, w, h)
        self.rect_changed.emit(*self._norm)
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag is not None:
            self._drag = None
            self.setCursor(self._cursor_for(self._hit(event.position().toPoint())))
            event.accept()
            return
        event.ignore()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        """Ctrl + wheel: zoom in/out in layout (scale) mode around the cursor."""
        if self._mode != MODE_LAYOUT:
            event.ignore()
            return
        if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            event.ignore()
            return
        vr = self._video_rect
        if vr.width() <= 0 or vr.height() <= 0:
            event.ignore()
            return
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.angleDelta().x()
        if delta == 0:
            event.ignore()
            return
        factor = 1.1 if delta > 0 else 1.0 / 1.1
        x, y, w, h = self._norm
        aspect = w / max(1e-9, h)
        nw = max(MIN_FRAC, min(MAX_FRAC_LAYOUT, w * factor))
        if self._aspect_locked:
            nh = nw / aspect
            if nh > MAX_FRAC_LAYOUT:
                nh = MAX_FRAC_LAYOUT
                nw = nh * aspect
            if nh < MIN_FRAC:
                nh = MIN_FRAC
                nw = nh * aspect
            nw = max(MIN_FRAC, min(MAX_FRAC_LAYOUT, nw))
        else:
            nh = max(MIN_FRAC, min(MAX_FRAC_LAYOUT, h * factor))

        pos = event.position()
        ux = (pos.x() - vr.left()) / vr.width()
        uy = (pos.y() - vr.top()) / vr.height()
        # Zoom about the cursor when it is over the frame; otherwise keep center.
        over_frame = (x <= ux <= x + w) and (y <= uy <= y + h)
        if over_frame and w > 1e-9 and h > 1e-9:
            rx = (ux - x) / w
            ry = (uy - y) / h
            nx = ux - rx * nw
            ny = uy - ry * nh
        else:
            cx, cy = x + w * 0.5, y + h * 0.5
            nx = cx - nw * 0.5
            ny = cy - nh * 0.5
        self._norm = self._clamp(nx, ny, nw, nh)
        self.rect_changed.emit(*self._norm)
        self.update()
        event.accept()
