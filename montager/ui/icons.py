from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)


ICON_SIZE = 22
BTN_SIZE = 32

# YouTube-shaped play badge: gray rounded rect + light glyph.
PLAY_BTN_W = 46
PLAY_BTN_H = 32
PLAY_ICON_W = PLAY_BTN_W
PLAY_ICON_H = PLAY_BTN_H
PLAY_ICON_SIZE = 15  # glyph reference
PLAY_BADGE_BG = "#3a3b42"  # same gray as other buttons
PLAY_BADGE_BG_DISABLED = "#2e2f34"


def _youtube_badge_pixmap(*, pause: bool = False, disabled: bool = False) -> QPixmap:
    """Gray YouTube-shaped play badge, white triangle or pause bars."""
    scale = 3
    w = PLAY_BTN_W * scale
    h = PLAY_BTN_H * scale
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(scale, scale)

    bg = QColor(PLAY_BADGE_BG_DISABLED if disabled else PLAY_BADGE_BG)
    white = QColor("#777777" if disabled else "#e8e8ec")

    # Soft “screen” shape — wide rounded rect like the YT play mark.
    radius = PLAY_BTN_H * 0.28
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(QRectF(0.5, 0.5, PLAY_BTN_W - 1.0, PLAY_BTN_H - 1.0), radius, radius)

    if pause:
        bar_w = PLAY_BTN_W * 0.12
        bar_h = PLAY_BTN_H * 0.42
        gap = PLAY_BTN_W * 0.08
        total = 2 * bar_w + gap
        x0 = (PLAY_BTN_W - total) / 2.0
        y0 = (PLAY_BTN_H - bar_h) / 2.0
        p.setBrush(white)
        p.drawRoundedRect(QRectF(x0, y0, bar_w, bar_h), 1.2, 1.2)
        p.drawRoundedRect(QRectF(x0 + bar_w + gap, y0, bar_w, bar_h), 1.2, 1.2)
    else:
        # Triangle ~15px tall; 1px left of the previous optical center.
        tri_h = float(PLAY_ICON_SIZE)
        tri_w = tri_h * 0.85
        cx = PLAY_BTN_W * 0.52 - 1.0
        cy = PLAY_BTN_H / 2.0
        p.setBrush(white)
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(cx - tri_w * 0.35, cy - tri_h / 2.0),
                    QPointF(cx + tri_w * 0.65, cy),
                    QPointF(cx - tri_w * 0.35, cy + tri_h / 2.0),
                ]
            )
        )

    p.end()
    return pm.scaled(
        PLAY_BTN_W,
        PLAY_BTN_H,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def icon_play() -> QIcon:
    icon = QIcon()
    icon.addPixmap(_youtube_badge_pixmap(pause=False), QIcon.Mode.Normal)
    icon.addPixmap(_youtube_badge_pixmap(pause=False, disabled=True), QIcon.Mode.Disabled)
    return icon


def icon_pause() -> QIcon:
    icon = QIcon()
    icon.addPixmap(_youtube_badge_pixmap(pause=True), QIcon.Mode.Normal)
    icon.addPixmap(_youtube_badge_pixmap(pause=True, disabled=True), QIcon.Mode.Disabled)
    return icon


def _app_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


_ASSETS = _app_root() / "assets"


def _pixmap(draw, *, disabled: bool = False, active_color: str = "#ffffff") -> QPixmap:
    # Draw at 2× then scale down for sharper strokes
    scale = 2
    side = ICON_SIZE * scale
    pm = QPixmap(side, side)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(scale, scale)
    color = QColor("#6a6a6a") if disabled else QColor(active_color)
    pen = QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    draw(p, color)
    p.end()
    return pm.scaled(
        ICON_SIZE,
        ICON_SIZE,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _icon(draw, *, active_color: str = "#ffffff") -> QIcon:
    icon = QIcon()
    icon.addPixmap(_pixmap(draw, disabled=False, active_color=active_color), QIcon.Mode.Normal)
    icon.addPixmap(_pixmap(draw, disabled=True, active_color=active_color), QIcon.Mode.Disabled)
    return icon


def _load_asset_icon(normal_name: str, disabled_name: str) -> QIcon:
    icon = QIcon()
    normal = QPixmap(str(_ASSETS / normal_name))
    disabled = QPixmap(str(_ASSETS / disabled_name))
    if not normal.isNull():
        icon.addPixmap(
            normal.scaled(
                ICON_SIZE,
                ICON_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ),
            QIcon.Mode.Normal,
        )
    if not disabled.isNull():
        icon.addPixmap(
            disabled.scaled(
                ICON_SIZE,
                ICON_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ),
            QIcon.Mode.Disabled,
        )
    return icon


def icon_undo() -> QIcon:
    # User-provided go-back arrow (white / grey variants in assets/)
    return _load_asset_icon("undo.png", "undo_disabled.png")


def icon_redo() -> QIcon:
    # Horizontal mirror of the same arrow
    return _load_asset_icon("redo.png", "redo_disabled.png")


def icon_edit_cover() -> QIcon:
    """Pencil / edit cover — CapCut-style."""

    def draw(p: QPainter, c: QColor) -> None:
        pen = QPen(c, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # Pencil body
        p.drawLine(7, 15, 15, 7)
        p.drawLine(15, 7, 17, 9)
        p.drawLine(17, 9, 9, 17)
        p.drawLine(7, 15, 9, 17)
        # Tip
        p.drawLine(7, 15, 5.5, 16.5)
        # Baseline under pencil
        p.drawLine(5, 18.5, 17, 18.5)

    return _icon(draw)


def icon_split() -> QIcon:
    def draw(p: QPainter, c: QColor) -> None:
        # CapCut "tower" / Roman I — pillar with serifs, cut at playhead
        pen = QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        # Vertical stem
        p.drawLine(11, 5, 11, 17)
        # Top & bottom serifs (tower caps)
        pen.setWidthF(2.2)
        p.setPen(pen)
        p.drawLine(7, 5, 15, 5)
        p.drawLine(7, 17, 15, 17)
        # Small center tick = cut point
        pen.setWidthF(1.4)
        p.setPen(pen)
        p.drawLine(8.5, 11, 13.5, 11)

    return _icon(draw)


def icon_trim_left() -> QIcon:
    def draw(p: QPainter, _c: QColor) -> None:
        pen = p.pen()
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawLine(4, 11, 10, 11)
        pen.setStyle(Qt.PenStyle.SolidLine)
        p.setPen(pen)
        p.drawLine(12, 4, 12, 18)
        p.drawLine(12, 4, 18, 4)
        p.drawLine(12, 18, 18, 18)

    return _icon(draw)


def icon_trim_right() -> QIcon:
    def draw(p: QPainter, _c: QColor) -> None:
        p.drawLine(4, 4, 10, 4)
        p.drawLine(4, 18, 10, 18)
        p.drawLine(10, 4, 10, 18)
        pen = p.pen()
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawLine(12, 11, 18, 11)

    return _icon(draw)


def icon_transition() -> QIcon:
    def draw(p: QPainter, c: QColor) -> None:
        # Two frames with a soft blend band between them
        p.drawRoundedRect(QRectF(3.5, 5.5, 6.5, 11), 1.2, 1.2)
        p.drawRoundedRect(QRectF(12, 5.5, 6.5, 11), 1.2, 1.2)
        # Diagonal dissolve hint
        pen = QPen(c, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(9.5, 7, 12.5, 15)
        p.drawLine(8.5, 9, 13.5, 13)
        p.drawLine(10.5, 6.5, 11.5, 16)

    return _icon(draw)


def icon_delete() -> QIcon:
    def draw(p: QPainter, _c: QColor) -> None:
        p.drawLine(7, 8, 7, 17)
        p.drawLine(11, 8, 11, 17)
        p.drawLine(15, 8, 15, 17)
        p.drawRect(QRectF(6, 7, 10, 11))
        p.drawLine(5, 7, 17, 7)
        p.drawLine(8, 5, 14, 5)
        p.drawLine(9, 4, 13, 4)

    return _icon(draw)


def icon_crop() -> QIcon:
    def draw(p: QPainter, _c: QColor) -> None:
        # Classic crop brackets
        p.drawLine(5, 7, 5, 5)
        p.drawLine(5, 5, 7, 5)
        p.drawLine(15, 5, 17, 5)
        p.drawLine(17, 5, 17, 7)
        p.drawLine(17, 15, 17, 17)
        p.drawLine(17, 17, 15, 17)
        p.drawLine(7, 17, 5, 17)
        p.drawLine(5, 17, 5, 15)
        p.drawRect(QRectF(7.5, 7.5, 7, 7))

    return _icon(draw)


def icon_crop_reset() -> QIcon:
    """Square button glyph with a crosshair whose arms stick out past the square."""

    def draw(p: QPainter, c: QColor) -> None:
        # Filled square “button”; crosshair arms extend beyond its edges.
        p.setPen(QPen(c, 1.3))
        p.setBrush(QColor(58, 59, 66, 220))
        p.drawRect(QRectF(6.0, 6.0, 10.0, 10.0))
        p.setPen(QPen(c, 1.55))
        p.drawLine(QPointF(11, 2.0), QPointF(11, 20.0))
        p.drawLine(QPointF(2.0, 11), QPointF(20.0, 11))

    return _icon(draw)


def icon_preview_zoom() -> QIcon:
    """Canvas zoom: gray frame + orange opposite corner arrows (user asset)."""
    asset = Path(__file__).resolve().parent / "assets" / "preview_zoom.png"
    if asset.is_file():
        src = QPixmap(str(asset))
        if not src.isNull():
            # Downscale first, then knock out near-black for the dark UI chrome.
            small = src.scaled(
                ICON_SIZE * 3,
                ICON_SIZE * 3,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            img = small.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            for y in range(img.height()):
                for x in range(img.width()):
                    c = img.pixelColor(x, y)
                    if c.red() < 28 and c.green() < 28 and c.blue() < 28:
                        c.setAlpha(0)
                        img.setPixelColor(x, y, c)
            pm = QPixmap.fromImage(img).scaled(
                ICON_SIZE,
                ICON_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            return QIcon(pm)

    def draw(p: QPainter, _c: QColor) -> None:
        gray = QColor("#9a9a9a")
        orange = QColor("#e67e22")
        p.setPen(QPen(gray, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(4.5, 4.5, 13.0, 13.0))
        p.setPen(QPen(orange, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        # Bottom-left arrow
        p.drawLine(QPointF(7.0, 15.0), QPointF(7.0, 11.5))
        p.drawLine(QPointF(7.0, 15.0), QPointF(10.5, 15.0))
        p.drawLine(QPointF(7.0, 15.0), QPointF(11.5, 10.5))
        # Top-right arrow
        p.drawLine(QPointF(15.0, 7.0), QPointF(15.0, 10.5))
        p.drawLine(QPointF(15.0, 7.0), QPointF(11.5, 7.0))
        p.drawLine(QPointF(15.0, 7.0), QPointF(10.5, 11.5))

    return _icon(draw)


def icon_mirror() -> QIcon:
    def draw(p: QPainter, _c: QColor) -> None:
        # flip hint
        p.drawLine(5, 5, 5, 9)
        p.drawLine(5, 5, 9, 5)
        p.drawLine(17, 5, 13, 5)
        p.drawLine(17, 5, 17, 9)
        p.drawLine(5, 17, 5, 13)
        p.drawLine(5, 17, 9, 17)
        p.drawLine(17, 17, 13, 17)
        p.drawLine(17, 17, 17, 13)
        p.drawLine(8, 11, 14, 11)
        p.drawLine(14, 11, 12, 9)
        p.drawLine(14, 11, 12, 13)

    return _icon(draw)


def icon_merge() -> QIcon:
    def draw(p: QPainter, c: QColor) -> None:
        p.drawRoundedRect(QRectF(3.5, 7, 6.5, 8), 1.2, 1.2)
        p.drawRoundedRect(QRectF(12, 7, 6.5, 8), 1.2, 1.2)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(9.2, 8.5),
                    QPointF(12.8, 11),
                    QPointF(9.2, 13.5),
                ]
            )
        )

    return _icon(draw)


def icon_unmerge() -> QIcon:
    def draw(p: QPainter, c: QColor) -> None:
        p.drawRoundedRect(QRectF(4, 7, 14, 8), 1.2, 1.2)
        pen = p.pen()
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawLine(11, 6, 11, 16)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(7, 9), QPointF(4.5, 11), QPointF(7, 13)]))
        p.drawPolygon(QPolygonF([QPointF(15, 9), QPointF(17.5, 11), QPointF(15, 13)]))

    return _icon(draw)


def checkbox_indicator_urls() -> tuple[str, str]:
    """Unchecked / checked indicator PNGs for QCheckBox stylesheet (light-gray thick mark)."""
    _ASSETS.mkdir(parents=True, exist_ok=True)
    unchecked = _ASSETS / "checkbox_off.png"
    checked = _ASSETS / "checkbox_on.png"
    border = QColor("#9a9aa2")  # same light gray as cell outline
    size = 32  # 2× for sharpness → shown at 16px

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(border, 2.0))
    p.setBrush(QColor("#232428"))
    p.drawRoundedRect(QRectF(3, 3, 26, 26), 5, 5)
    p.end()
    pm.save(str(unchecked), "PNG")

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(border, 2.0))
    p.setBrush(QColor("#232428"))
    p.drawRoundedRect(QRectF(3, 3, 26, 26), 5, 5)
    # Thicker light-gray checkmark
    pen = QPen(border, 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(8, 16), QPointF(14, 22), QPointF(24, 10)]))
    p.end()
    pm.save(str(checked), "PNG")

    def _url(path: Path) -> str:
        return path.resolve().as_posix()

    return _url(unchecked), _url(checked)
