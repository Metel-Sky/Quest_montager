"""Photo-flash: white burst with a transparent center spot that shows the video."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QRadialGradient,
)
from PySide6.QtWidgets import QGraphicsItem

# Transparent core diameter ≈ this fraction of frame height.
HOLE_DIAMETER_FRAC = 0.50
# Soft feather beyond the core (fraction of frame height).
HOLE_FEATHER_FRAC = 0.12


def paint_photo_flash(painter: QPainter, rect, strength: float = 1.0) -> None:
    """Paint white flash with a clear elliptical spot in the center (~50% of height).

    Uses OddEvenFill so the hole is simply not painted — on a QGraphicsItem that
    reveals the video underneath (unlike a translucent QWidget over a video surface).
    Soft feather is drawn as a white→transparent ring around the hole.
    """
    if strength <= 0.01 or rect is None:
        return
    r = QRectF(rect)
    if r.width() < 2 or r.height() < 2:
        return
    strength = max(0.0, min(1.0, float(strength)))
    alpha = int(round(255 * strength))
    white = QColor(255, 255, 255, alpha)

    cx = r.center().x()
    cy = r.center().y()
    core_r = max(4.0, r.height() * HOLE_DIAMETER_FRAC * 0.5)
    feather = max(2.0, r.height() * HOLE_FEATHER_FRAC)
    outer_r = core_r + feather

    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # White veil with a hard hole (video shows through unpainted center).
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    path.addRect(r)
    path.addEllipse(QPointF(cx, cy), core_r, core_r)
    painter.setBrush(white)
    painter.drawPath(path)

    # Soft white→clear feather just outside the hole edge.
    if feather > 0.5 and alpha > 0:
        ring = QPainterPath()
        ring.setFillRule(Qt.FillRule.OddEvenFill)
        ring.addEllipse(QPointF(cx, cy), outer_r, outer_r)
        ring.addEllipse(QPointF(cx, cy), core_r, core_r)
        grad = QRadialGradient(QPointF(cx, cy), outer_r)
        t0 = core_r / outer_r
        grad.setColorAt(0.0, QColor(255, 255, 255, 0))
        grad.setColorAt(max(0.0, t0 - 0.001), QColor(255, 255, 255, 0))
        grad.setColorAt(t0, QColor(255, 255, 255, 0))
        grad.setColorAt(1.0, white)
        painter.setBrush(grad)
        painter.drawPath(ring)

    painter.restore()


def render_photo_flash_png(path: str | Path, width: int, height: int) -> Path:
    """Write an RGBA PNG (white edges, transparent center) for ffmpeg overlay."""
    w = max(2, int(width) + int(width) % 2)
    h = max(2, int(height) + int(height) % 2)
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    paint_photo_flash(painter, img.rect(), strength=1.0)
    painter.end()
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not img.save(str(dest), "PNG"):
        raise RuntimeError(f"Failed to write photo-flash PNG: {dest}")
    return dest


class PhotoFlashItem(QGraphicsItem):
    """Scene item above the video — hole reveals the video, not a black void."""

    def __init__(self, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self._strength = 0.0
        self._rect = QRectF()
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(500)

    def boundingRect(self) -> QRectF:  # noqa: N802
        return self._rect

    def _hole_radius(self) -> float:
        return max(4.0, self._rect.height() * HOLE_DIAMETER_FRAC * 0.5)

    def _veil_path(self) -> QPainterPath:
        """White area only (frame minus center hole) — used for opacity/hit tests."""
        r = self._rect
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        if r.width() < 2 or r.height() < 2:
            return path
        path.addRect(r)
        c = r.center()
        rad = self._hole_radius()
        path.addEllipse(c, rad, rad)
        return path

    def shape(self) -> QPainterPath:  # noqa: N802
        return self._veil_path()

    def opaqueArea(self) -> QPainterPath:  # noqa: N802
        # Center must stay non-opaque so the view keeps compositing the video there.
        return self._veil_path()

    def set_rect(self, rect: QRectF) -> None:
        rect = QRectF(rect)
        if rect == self._rect:
            return
        self.prepareGeometryChange()
        self._rect = rect

    def set_strength(self, value: float) -> None:
        next_v = max(0.0, min(1.0, float(value)))
        visible = next_v > 0.01
        changed = abs(next_v - self._strength) >= 0.01 or self.isVisible() != visible
        self._strength = next_v
        self.setVisible(visible)
        if changed:
            self.update()

    def paint(self, painter, option, widget=None) -> None:  # noqa: N802
        del option, widget
        if self._strength <= 0.01:
            return
        paint_photo_flash(painter, self._rect, self._strength)
