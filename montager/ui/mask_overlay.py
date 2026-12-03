from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPixmap, qAlpha
from PySide6.QtWidgets import QWidget

from montager.models import MASK_BOTH, MASK_BOTTOM, MASK_IMAGE, MASK_TOP

MASK_PCT_MIN = 1.0
MASK_PCT_MAX = 45.0
HANDLE_GRAB = 6
HANDLE = 8
EDGE_GRAB = 4  # side-resize hit width in px
EDGE_BORDER = 1.5  # selected-image frame
EDGE_HOVER_EXTRA = 2.0  # white strip grows by this when cursor is on an edge
MIN_FRAC = 0.02
MAX_FRAC = 4.0
POS_MIN = -2.0
POS_MAX = 2.0
# Clicks on nearly-transparent PNG pixels pass through to the video.
OPAQUE_HIT_ALPHA = 24


@dataclass
class OverlayMask:
    effect_id: str
    kind: str
    pct: float
    image_path: str = ""
    image_x: float = 0.0
    image_y: float = 0.0
    image_w: float = 1.0
    image_h: float = 1.0


def image_pixel_size(path: str) -> tuple[int, int]:
    """Native pixel size of a PNG/SVG mask (0,0 if unreadable)."""
    p = Path(path or "")
    if not p.is_file():
        return (0, 0)
    suffix = p.suffix.lower()
    if suffix == ".svg":
        try:
            from PySide6.QtSvg import QSvgRenderer
        except ImportError:
            return (0, 0)
        renderer = QSvgRenderer(str(p))
        if not renderer.isValid():
            return (0, 0)
        size = renderer.defaultSize()
        return (max(0, size.width()), max(0, size.height()))
    pix = QPixmap(str(p))
    if pix.isNull():
        return (0, 0)
    return (pix.width(), pix.height())


def natural_image_norm(
    path: str, canvas_w: int, canvas_h: int
) -> tuple[float, float, float, float]:
    """Centered placement at the image's natural size (fit if larger than canvas)."""
    cw = max(1, int(canvas_w))
    ch = max(1, int(canvas_h))
    iw, ih = image_pixel_size(path)
    if iw < 1 or ih < 1:
        # Fallback: modest centered box
        w = h = 0.35
        return ((1.0 - w) * 0.5, (1.0 - h) * 0.5, w, h)
    scale = min(1.0, cw / float(iw), ch / float(ih))
    w = max(MIN_FRAC, min(MAX_FRAC, (iw * scale) / cw))
    h = max(MIN_FRAC, min(MAX_FRAC, (ih * scale) / ch))
    x = max(POS_MIN, min(POS_MAX, (1.0 - w) * 0.5))
    y = max(POS_MIN, min(POS_MAX, (1.0 - h) * 0.5))
    return (x, y, w, h)


def load_mask_pixmap(path: str, target: QSize) -> QPixmap | None:
    """Load PNG/SVG scaled to ``target`` (transparent kept)."""
    if not path or target.width() < 1 or target.height() < 1:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    suffix = p.suffix.lower()
    pix = QPixmap()
    if suffix == ".svg":
        try:
            from PySide6.QtSvg import QSvgRenderer
        except ImportError:
            return None
        renderer = QSvgRenderer(str(p))
        if not renderer.isValid():
            return None
        pix = QPixmap(target)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        return pix
    if not pix.load(str(p)):
        return None
    return pix.scaled(
        target,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class MaskOverlay(QWidget):
    """Two layers: letterbox on the video picture; PNG/SVG on the canvas."""

    mask_pct_changed = Signal(str, float)  # effect_id, pct
    mask_edit_started = Signal(str)  # effect_id
    mask_edit_finished = Signal()
    image_rect_changed = Signal(str, float, float, float, float)  # id, x, y, w, h
    image_selected = Signal(str)  # effect_id — click on image
    video_selected = Signal()  # click on video / empty canvas

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._masks: list[OverlayMask] = []
        self._video_rect = QRect()  # scaled video picture (letterbox layer)
        self._canvas_rect = QRect()  # full black canvas (image mask layer)
        self._active_id = ""
        self._image_selected = False
        self._drag_id: str | None = None
        self._drag_edge: str | None = None  # letterbox "top"|"bottom"
        self._drag_origin_y = 0
        self._drag_origin_pct = 10.0
        self._img_drag: str | None = None  # tl|tr|bl|br|l|r|t|b|move
        self._img_press_pos = QPoint()
        self._img_press_norm = (0.0, 0.0, 1.0, 1.0)
        self._hover_edge: str | None = None  # l|r|t|b when cursor near that side
        self._image_cache: dict[tuple[str, int, int], QPixmap] = {}
        self._alpha_cache: dict[tuple[str, int, int], QImage] = {}

    def set_layer_rects(self, video_rect: QRect, canvas_rect: QRect) -> None:
        """video_rect = picture layer; canvas_rect = independent image layer."""
        self._video_rect = QRect(video_rect)
        self._canvas_rect = QRect(canvas_rect)
        self.update()

    def set_video_rect(self, rect: QRect) -> None:
        # Back-compat: both layers share the same rect.
        self.set_layer_rects(rect, rect)

    def set_masks(
        self,
        masks: list[OverlayMask],
        active_id: str = "",
        *,
        image_selected: bool = False,
    ) -> None:
        self._masks = list(masks)
        self._active_id = active_id
        self._image_selected = bool(image_selected) and bool(active_id)
        self.setVisible(bool(self._masks))
        self.update()

    def _bar_h(self, pct: float) -> int:
        h = self._video_rect.height()
        return max(1, int(round(h * pct / 100.0)))

    def _rects_for(self, m: OverlayMask) -> list[tuple[str, QRect]]:
        r = self._video_rect
        if r.isEmpty() or m.kind == MASK_IMAGE:
            return []
        bh = self._bar_h(m.pct)
        out: list[tuple[str, QRect]] = []
        if m.kind in (MASK_TOP, MASK_BOTH):
            out.append(("top", QRect(r.left(), r.top(), r.width(), bh)))
        if m.kind in (MASK_BOTTOM, MASK_BOTH):
            out.append(("bottom", QRect(r.left(), r.bottom() - bh + 1, r.width(), bh)))
        return out

    def _clamp_image(self, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        # Normalized to the canvas layer — independent of video scale.
        w = max(MIN_FRAC, min(MAX_FRAC, float(w)))
        h = max(MIN_FRAC, min(MAX_FRAC, float(h)))
        x = max(POS_MIN, min(POS_MAX, float(x)))
        y = max(POS_MIN, min(POS_MAX, float(y)))
        return (x, y, w, h)

    def _image_frame(self, m: OverlayMask) -> QRect:
        # Image mask lives on the canvas layer, not on the scaled video.
        cr = self._canvas_rect
        if cr.isEmpty():
            return QRect()
        x, y, w, h = self._clamp_image(m.image_x, m.image_y, m.image_w, m.image_h)
        return QRect(
            cr.left() + int(round(cr.width() * x)),
            cr.top() + int(round(cr.height() * y)),
            max(1, int(round(cr.width() * w))),
            max(1, int(round(cr.height() * h))),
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

    def _edge_zones(self, fr: QRect) -> dict[str, QRect]:
        """Side grab strips (corners reserved for corner handles)."""
        g = EDGE_GRAB
        inset = max(HANDLE, g)
        mid_h = max(1, fr.height() - 2 * inset)
        mid_w = max(1, fr.width() - 2 * inset)
        return {
            "l": QRect(fr.left() - g // 2, fr.top() + inset, g, mid_h),
            "r": QRect(fr.right() - g // 2 + 1, fr.top() + inset, g, mid_h),
            "t": QRect(fr.left() + inset, fr.top() - g // 2, mid_w, g),
            "b": QRect(fr.left() + inset, fr.bottom() - g // 2 + 1, mid_w, g),
        }

    def _image_masks(self) -> list[OverlayMask]:
        return [m for m in self._masks if m.kind == MASK_IMAGE]

    def _active_image_mask(self) -> OverlayMask | None:
        images = self._image_masks()
        if not images:
            return None
        for m in images:
            if m.effect_id == self._active_id:
                return m
        return images[0]

    def _active_letterbox(self) -> OverlayMask | None:
        """Selected stripe mask (exclusive interaction target)."""
        if self._image_selected or not self._active_id:
            return None
        for m in self._masks:
            if m.effect_id == self._active_id and m.kind != MASK_IMAGE:
                return m
        return None

    def _pixmap_for(self, m: OverlayMask, size: QSize) -> QPixmap | None:
        if size.width() < 1 or size.height() < 1 or not m.image_path:
            return None
        key = (m.image_path, size.width(), size.height())
        cached = self._image_cache.get(key)
        if cached is not None and not cached.isNull():
            return cached
        pix = load_mask_pixmap(m.image_path, size)
        if pix is None or pix.isNull():
            return None
        if len(self._image_cache) > 16:
            self._image_cache.clear()
            self._alpha_cache.clear()
        self._image_cache[key] = pix
        return pix

    def _alpha_image_for(self, m: OverlayMask, size: QSize) -> QImage | None:
        key = (m.image_path, size.width(), size.height())
        cached = self._alpha_cache.get(key)
        if cached is not None and not cached.isNull():
            return cached
        pix = self._pixmap_for(m, size)
        if pix is None or pix.isNull():
            return None
        img = pix.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        self._alpha_cache[key] = img
        return img

    def _image_opaque_at(self, m: OverlayMask, pos: QPoint) -> bool:
        """True only on solid mask pixels — transparent PNG areas are not a hit."""
        fr = self._image_frame(m)
        if fr.isEmpty() or not fr.contains(pos):
            return False
        img = self._alpha_image_for(m, fr.size())
        if img is None or img.isNull():
            return True  # missing pixmap → treat frame as solid
        x = int(pos.x() - fr.left())
        y = int(pos.y() - fr.top())
        if x < 0 or y < 0 or x >= img.width() or y >= img.height():
            return False
        return qAlpha(img.pixel(x, y)) >= OPAQUE_HIT_ALPHA

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._masks:
            return
        has_letterbox = any(m.kind != MASK_IMAGE for m in self._masks)
        has_image = any(m.kind == MASK_IMAGE for m in self._masks)
        if has_letterbox and self._video_rect.isEmpty() and has_image and self._canvas_rect.isEmpty():
            return
        if has_letterbox and self._video_rect.isEmpty() and not has_image:
            return
        if has_image and self._canvas_rect.isEmpty() and not has_letterbox:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        # Layer 1: letterbox on the video picture
        for m in self._masks:
            for _edge, rect in self._rects_for(m):
                p.fillRect(rect, QColor(0, 0, 0))
        # Layer 2: image mask on the canvas (independent of video scale)
        for m in self._masks:
            if m.kind != MASK_IMAGE:
                continue
            fr = self._image_frame(m)
            if fr.isEmpty():
                continue
            pix = self._pixmap_for(m, fr.size())
            if pix is not None:
                p.drawPixmap(fr, pix)
        # Letterbox edge hints
        for m in self._masks:
            if m.kind == MASK_IMAGE:
                continue
            active = m.effect_id == self._active_id and not self._image_selected
            p.setPen(QPen(QColor(255, 255, 255, 140 if active else 70), 1))
            for edge, rect in self._rects_for(m):
                y = rect.bottom() if edge == "top" else rect.top()
                p.drawLine(rect.left(), y, rect.right(), y)
        # Handles only when the image itself is selected
        if self._image_selected:
            active_img = self._active_image_mask()
            if active_img is not None:
                fr = self._image_frame(active_img)
                if not fr.isEmpty():
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor("#f2f2f4"), EDGE_BORDER))
                    p.drawRect(QRectF(fr).adjusted(0.5, 0.5, -0.5, -0.5))
                    # Hovered side: white strip 2px thicker along that edge only.
                    hover = self._hover_edge
                    if hover in ("l", "r", "t", "b"):
                        p.setPen(
                            QPen(
                                QColor("#ffffff"),
                                EDGE_BORDER + EDGE_HOVER_EXTRA,
                                Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.FlatCap,
                            )
                        )
                        if hover == "l":
                            p.drawLine(fr.left(), fr.top(), fr.left(), fr.bottom())
                        elif hover == "r":
                            p.drawLine(fr.right(), fr.top(), fr.right(), fr.bottom())
                        elif hover == "t":
                            p.drawLine(fr.left(), fr.top(), fr.right(), fr.top())
                        else:
                            p.drawLine(fr.left(), fr.bottom(), fr.right(), fr.bottom())
                    p.setPen(QPen(QColor("#ffffff"), 1))
                    p.setBrush(QColor("#3d8bfd"))
                    for rect in self._handles(fr).values():
                        p.drawRect(rect)

    def _hit_letterbox(self, pos: QPoint) -> tuple[str, str] | None:
        hits: list[tuple[str, str]] = []
        # Wider grab when a stripe owns the layer (image may cover the edge).
        grab = HANDLE_GRAB + 4 if self._active_letterbox() is not None else HANDLE_GRAB
        for m in self._masks:
            for edge, rect in self._rects_for(m):
                y = rect.bottom() if edge == "top" else rect.top()
                if abs(pos.y() - y) <= grab and rect.left() <= pos.x() <= rect.right():
                    hits.append((m.effect_id, edge))
        if not hits:
            return None
        for h in hits:
            if h[0] == self._active_id:
                return h
        return hits[-1]

    def _hit_image(self, pos: QPoint) -> tuple[str, str] | None:
        """Return (effect_id, mode) for image mask handles / edges / opaque body."""
        images = self._image_masks()
        if not images:
            return None
        # Handles / edges only for the currently selected image
        if self._image_selected:
            m = self._active_image_mask()
            if m is not None:
                fr = self._image_frame(m)
                if not fr.isEmpty():
                    for name, rect in self._handles(fr).items():
                        if rect.adjusted(-2, -2, 2, 2).contains(pos):
                            return (m.effect_id, name)
                    for name, rect in self._edge_zones(fr).items():
                        if rect.contains(pos):
                            return (m.effect_id, name)
                # Body: only the active image while it owns the layer
                if self._image_opaque_at(m, pos):
                    return (m.effect_id, "move")
            return None
        # No image selected — topmost *opaque* pixel (ignore PNG holes)
        for m in reversed(images):
            if self._image_opaque_at(m, pos):
                return (m.effect_id, "move")
        return None

    def _cursor_for_image(self, mode: str | None):
        return {
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
            "l": Qt.CursorShape.SizeHorCursor,
            "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor,
            "b": Qt.CursorShape.SizeVerCursor,
            "move": Qt.CursorShape.SizeAllCursor,
        }.get(mode or "", Qt.CursorShape.ArrowCursor)

    def _set_hover_edge(self, edge: str | None) -> None:
        if edge == self._hover_edge:
            return
        self._hover_edge = edge
        self.update()

    def _select_image(self, eid: str) -> None:
        self._active_id = eid
        self._image_selected = True
        self.image_selected.emit(eid)
        self.update()

    def _select_video(self) -> None:
        was = self._image_selected
        self._image_selected = False
        if was:
            self.update()
        self.video_selected.emit()

    def _begin_image_drag(self, eid: str, mode: str, pos: QPoint) -> bool:
        m = next((x for x in self._masks if x.effect_id == eid), None)
        if m is None:
            return False
        self._select_image(eid)
        self._img_drag = mode
        self._drag_id = eid
        self._img_press_pos = pos
        self._img_press_norm = self._clamp_image(m.image_x, m.image_y, m.image_w, m.image_h)
        self._set_hover_edge(mode if mode in ("l", "r", "t", "b") else None)
        self.mask_edit_started.emit(eid)
        self.setCursor(self._cursor_for_image(mode))
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        return True

    def _begin_letterbox_drag(self, eid: str, edge: str, pos: QPoint) -> bool:
        m = next((x for x in self._masks if x.effect_id == eid), None)
        if m is None:
            return False
        self._image_selected = False
        self._drag_id = eid
        self._drag_edge = edge
        self._drag_origin_y = int(pos.y())
        self._drag_origin_pct = m.pct
        self._active_id = eid
        self.mask_edit_started.emit(eid)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.update()
        return True

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()

        # Selected layer owns input: image XOR letterbox XOR free (video).
        if self._image_selected:
            img_hit = self._hit_image(pos)
            if img_hit and self._begin_image_drag(img_hit[0], img_hit[1], pos):
                event.accept()
                return
            self._select_video()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            return

        if self._active_letterbox() is not None:
            hit = self._hit_letterbox(pos)
            if hit and self._begin_letterbox_drag(hit[0], hit[1], pos):
                event.accept()
                return
            # Keep stripe selected — image on top must not steal the layer.
            event.accept()
            return

        # Video / no mask selection: stripe edges first, then image body.
        hit = self._hit_letterbox(pos)
        if hit and self._begin_letterbox_drag(hit[0], hit[1], pos):
            event.accept()
            return
        img_hit = self._hit_image(pos)
        if img_hit and self._begin_image_drag(img_hit[0], img_hit[1], pos):
            event.accept()
            return
        self._select_video()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if self._img_drag is not None and self._drag_id is not None:
            cr = self._canvas_rect
            if cr.width() <= 0 or cr.height() <= 0:
                event.accept()
                return
            dx = (pos.x() - self._img_press_pos.x()) / cr.width()
            dy = (pos.y() - self._img_press_pos.y()) / cr.height()
            x0, y0, w0, h0 = self._img_press_norm
            x1, y1 = x0 + w0, y0 + h0
            mode = self._img_drag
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
            elif mode == "l":
                x, y, w, h = x0 + dx, y0, w0 - dx, h0
            elif mode == "r":
                x, y, w, h = x0, y0, w0 + dx, h0
            elif mode == "t":
                x, y, w, h = x0, y0 + dy, w0, h0 - dy
            elif mode == "b":
                x, y, w, h = x0, y0, w0, h0 + dy
            else:
                x, y, w, h = x0, y0, w0 + dx, h0 + dy
            if mode != "move":
                if w < MIN_FRAC:
                    if mode in ("tl", "bl", "l"):
                        x = x1 - MIN_FRAC
                    w = MIN_FRAC
                if h < MIN_FRAC:
                    if mode in ("tl", "tr", "t"):
                        y = y1 - MIN_FRAC
                    h = MIN_FRAC
                if w > MAX_FRAC:
                    if mode in ("tl", "bl", "l"):
                        x = x1 - MAX_FRAC
                    w = MAX_FRAC
                if h > MAX_FRAC:
                    if mode in ("tl", "tr", "t"):
                        y = y1 - MAX_FRAC
                    h = MAX_FRAC
            norm = self._clamp_image(x, y, w, h)
            for m in self._masks:
                if m.effect_id == self._drag_id:
                    m.image_x, m.image_y, m.image_w, m.image_h = norm
                    self.image_rect_changed.emit(self._drag_id, *norm)
                    break
            self.update()
            event.accept()
            return

        if self._drag_id is None or self._drag_edge is None:
            if self._image_selected:
                img_hit = self._hit_image(pos)
                if img_hit:
                    mode = img_hit[1]
                    self.setCursor(self._cursor_for_image(mode))
                    self._set_hover_edge(mode if mode in ("l", "r", "t", "b") else None)
                else:
                    self.unsetCursor()
                    self._set_hover_edge(None)
            elif self._active_letterbox() is not None:
                if self._hit_letterbox(pos):
                    self.setCursor(Qt.CursorShape.SizeVerCursor)
                else:
                    self.unsetCursor()
                self._set_hover_edge(None)
            else:
                hit = self._hit_letterbox(pos)
                if hit:
                    self.setCursor(Qt.CursorShape.SizeVerCursor)
                    self._set_hover_edge(None)
                else:
                    img_hit = self._hit_image(pos)
                    if img_hit:
                        mode = img_hit[1]
                        self.setCursor(self._cursor_for_image(mode))
                        self._set_hover_edge(mode if mode in ("l", "r", "t", "b") else None)
                    else:
                        self.unsetCursor()
                        self._set_hover_edge(None)
            event.ignore()
            return

        h = max(1, self._video_rect.height())
        dy = pos.y() - self._drag_origin_y
        if self._drag_edge == "top":
            delta_pct = dy / h * 100.0
        else:
            delta_pct = -dy / h * 100.0
        pct = max(MASK_PCT_MIN, min(MASK_PCT_MAX, self._drag_origin_pct + delta_pct))
        for m in self._masks:
            if m.effect_id == self._drag_id and abs(m.pct - pct) >= 0.05:
                m.pct = pct
                self.mask_pct_changed.emit(self._drag_id, pct)
                self.update()
                break
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._img_drag is not None or self._drag_id is not None:
            self._img_drag = None
            self._drag_id = None
            self._drag_edge = None
            hit = self._hit_image(event.position().toPoint())
            mode = hit[1] if hit else None
            self.setCursor(self._cursor_for_image(mode))
            self._set_hover_edge(mode if mode in ("l", "r", "t", "b") else None)
            self.mask_edit_finished.emit()
            event.accept()
            return
        event.ignore()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._set_hover_edge(None)
        super().leaveEvent(event)
