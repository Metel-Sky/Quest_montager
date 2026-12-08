"""Skeuomorphic format toggle switch (MP4 ↔ WebM), painted to match a 3D pill control."""
from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

# ~1/3 shorter than the first 118px version → ≈79px; keep a bit of room for WebM thumb.
_TOGGLE_W = 80
_TOGGLE_H = 36


class FormatToggleSwitch(QWidget):
    """Toggle switch: left = MP4, right = WebM. Thumb label shows the active format."""

    formatChanged = Signal(str)  # ".mp4" | ".webm"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "WebM — менший файл для гри.\n"
            "MP4 — теж ок (старі квести й звичний формат)."
        )
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(_TOGGLE_W, _TOGGLE_H)
        self._checked = False  # False=MP4, True=WebM
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"thumbPos", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def sizeHint(self):
        return QSize(_TOGGLE_W, _TOGGLE_H)

    def isWebm(self) -> bool:
        return bool(self._checked)

    def extension(self) -> str:
        return ".webm" if self._checked else ".mp4"

    def setExtension(self, ext: str, *, animate: bool = True) -> None:
        want = (ext or "").lower() == ".webm"
        if want == self._checked and (
            (want and self._pos > 0.95) or ((not want) and self._pos < 0.05)
        ):
            return
        self._checked = want
        self._animate_to(1.0 if want else 0.0, animate=animate)

    def _animate_to(self, target: float, *, animate: bool) -> None:
        self._anim.stop()
        if not animate:
            self._pos = target
            self.update()
            return
        self._anim.setStartValue(float(self._pos))
        self._anim.setEndValue(float(target))
        self._anim.start()

    def _get_thumb_pos(self) -> float:
        return float(self._pos)

    def _set_thumb_pos(self, value: float) -> None:
        self._pos = max(0.0, min(1.0, float(value)))
        self.update()

    thumbPos = Property(float, _get_thumb_pos, _set_thumb_pos)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._checked = not self._checked
            self._animate_to(1.0 if self._checked else 0.0, animate=True)
            self.formatChanged.emit(self.extension())
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        margin = 1.5
        outer = QRectF(margin, margin, w - 2 * margin, h - 2 * margin)
        radius = outer.height() / 2.0

        # Soft drop under the whole control.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 45))
        p.drawRoundedRect(outer.adjusted(1.2, 2.0, 1.2, 2.0), radius, radius)

        # Outer bezel — light metal rim.
        bezel = QLinearGradient(outer.topLeft(), outer.bottomLeft())
        bezel.setColorAt(0.0, QColor("#f4f2ec"))
        bezel.setColorAt(0.45, QColor("#e4e1d8"))
        bezel.setColorAt(1.0, QColor("#c8c4b8"))
        p.setBrush(bezel)
        p.drawRoundedRect(outer, radius, radius)

        # Inner recessed track.
        inset = 2.8
        track = outer.adjusted(inset, inset, -inset, -inset)
        track_r = track.height() / 2.0
        track_grad = QLinearGradient(track.topLeft(), track.bottomLeft())
        track_grad.setColorAt(0.0, QColor("#5a5a5a"))
        track_grad.setColorAt(0.35, QColor("#3a3a3a"))
        track_grad.setColorAt(0.7, QColor("#2a2a2a"))
        track_grad.setColorAt(1.0, QColor("#1c1c1c"))
        p.setBrush(track_grad)
        p.drawRoundedRect(track, track_r, track_r)

        # Inner shadow ring.
        p.setPen(QPen(QColor(0, 0, 0, 90), 1.1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), track_r, track_r)

        # Elongated stadium thumb (not a circle) so "WebM" fits.
        pad = 1.8
        thumb_h = track.height() - 2 * pad
        thumb_w = min(track.width() * 0.62, thumb_h * 2.15)
        thumb_w = max(thumb_w, thumb_h * 1.75)
        travel = max(0.0, track.width() - thumb_w - 2 * pad)
        tx = track.x() + pad + travel * self._pos
        ty = track.y() + pad
        thumb = QRectF(tx, ty, thumb_w, thumb_h)
        thumb_r = thumb_h / 2.0

        # Thumb shadow.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawRoundedRect(thumb.adjusted(1.0, 1.6, 1.0, 1.6), thumb_r, thumb_r)

        # Convex metal thumb.
        tg = QRadialGradient(
            thumb.center().x() - thumb_w * 0.12,
            thumb.center().y() - thumb_h * 0.22,
            max(thumb_w, thumb_h) * 0.75,
        )
        tg.setColorAt(0.0, QColor("#ffffff"))
        tg.setColorAt(0.35, QColor("#f0eee8"))
        tg.setColorAt(0.75, QColor("#d4d0c6"))
        tg.setColorAt(1.0, QColor("#a8a49a"))
        p.setBrush(tg)
        p.drawRoundedRect(thumb, thumb_r, thumb_r)

        # Thumb rim.
        p.setPen(QPen(QColor(255, 255, 255, 140), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(thumb.adjusted(1.0, 1.0, -1.0, -1.0), thumb_r, thumb_r)
        p.setPen(QPen(QColor(0, 0, 0, 50), 1.0))
        p.drawRoundedRect(thumb.adjusted(0.4, 0.4, -0.4, -0.4), thumb_r, thumb_r)

        # Label on thumb.
        label = "WebM" if self._pos >= 0.5 else "MP4"
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(9 if label == "WebM" else 10)
        p.setFont(font)
        p.setPen(QColor("#6a6a6a"))
        p.drawText(thumb, int(Qt.AlignmentFlag.AlignCenter), label)
        p.end()
