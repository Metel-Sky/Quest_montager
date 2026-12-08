from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QSizePolicy, QToolButton, QToolTip, QWidget

from montager.project import Project
from montager.ui import icons as tool_icons

if TYPE_CHECKING:
    from montager.filmstrip import FilmstripStore


RULER_H = 22
TRACK_H = 100  # video lane height
AUDIO_H = 32  # volume lane with decorative wave + drag line
AUDIO_GAP = 0  # flush against the video lane
# First drop / open: show at least this fraction of the whole strip in the viewport.
INITIAL_VIEW_FRAC = 0.35
LANE_BG = "#3c3d42"
AUDIO_BG = "#32333a"
AUDIO_WAVE = "#2eb872"  # CapCut-like green volume line
AUDIO_DECO = "#a8a8b0"  # same gray as ruler ticks / labels
AUDIO_DECO_BAR_W = 1.25  # ~1–1.5 px strokes
AUDIO_DECO_GAP = 2
# At 200% volume the tallest bars span this fraction of the audio lane height.
AUDIO_DECO_MAX_FRAC = 0.705
# Green line travel: 200% near top, 0% raised to former ~20% height
# so it stays above the selection border at the bottom of the lane.
AUDIO_VOL_ZERO_Y_FRAC = 1.0 - 20.0 / 200.0  # 0.9
PANEL_TOP = "#2a2b30"
GRAD_TOP = "#1b1c20"  # dark gray from user screenshot
GRAD_BOTTOM = "#2a2b30"  # light gray from user screenshot
HEADER_TEAL = "#2f6f6a"
CORNER_R = 12  # match timelinePanel border-radius
# Left gutter: 10px margin + cover button on dark background
COVER_BTN = 28
LEFT_MARGIN = 10
GUTTER_W = LEFT_MARGIN + COVER_BTN + 8
# Extra hit/visual padding on each side of the 1px playhead for easier grab
PLAYHEAD_GRAB_PAD = 5
# Visual gap between adjacent clips (after split / along the track)
CLIP_GAP_PX = 1
TRANSITION_INSERT_W = 10  # overlay width (centered on join)
TRANSITION_TIP_H = 10  # pointed caps above video / below audio
# Playhead knob is ~11×14; transition knob is 30% smaller.
TRANSITION_KNOB_W = max(4, int(round((1 + PLAYHEAD_GRAB_PAD * 2) * 0.7)))
TRANSITION_KNOB_H = max(4, int(round(14 * 0.7)))
TRANSITION_KNOB_R = max(1.0, 3.0 * 0.7)
TRANSITION_HANDLE_TOP = TRANSITION_TIP_H + TRANSITION_KNOB_H
TRANSITION_HANDLE_BOTTOM = TRANSITION_TIP_H
TRANSITION_HANDLE_GRAY = "#c4c4c4"
TRANSITION_HANDLE_GRAY_EDGE = "#9a9a9a"
SEL_BORDER = "#40E0D0"  # turquoise — selected video clips
EFFECT_SEL_BORDER = "#ffffff"  # white — selected non-video timeline effects (transitions, …)
CLIP_DRAG_THRESHOLD_PX = 6
DROP_LINE = "#f5c518"
MASK_BADGE_BG = "#d4a017"
MASK_BADGE_FG = "#1a1a1a"
MASK_BADGE_H = 14
MASK_DROP_HL = "#f5c518"
# Photo-flash marker: vertical light-pink scrubber + red ball on top.
FLASH_STRIP_ABOVE = 10  # px the strip extends above the video lane
FLASH_STRIP_W = 2
FLASH_BALL_D = 5
FLASH_STRIP_COLOR = "#f7b6c8"  # light pink
FLASH_BALL_COLOR = "#e23d3d"
FLASH_TIP_TEXT = "ефект фотоспалах"
FLASH_TIP_DELAY_MS = 1000


def _stack_h() -> int:
    return TRACK_H + AUDIO_GAP + AUDIO_H


class TimelineWidget(QWidget):
    """Single-track timeline with CapCut-like playhead scrubbing + filmstrip."""

    seek_requested = Signal(int)
    scrub_moved = Signal(int)
    scrubbing_changed = Signal(bool)
    clip_clicked = Signal(str, bool)  # clip_id, additive (Ctrl)
    files_dropped = Signal(list)
    clip_context_menu = Signal(str, object)  # clip_id, QPoint globalPos
    transition_context_menu = Signal(str, object)  # left clip_id, QPoint globalPos
    cover_clicked = Signal()
    volume_dragged = Signal(str, int)  # clip_id, volume_pct (live, no undo)
    volume_edit_started = Signal(str)  # clip_id — checkpoint once in main window
    mask_transfer = Signal(str, str, bool)  # from_clip_id, to_clip_id, copy
    flash_dragged = Signal(str, str, int)  # clip_id, effect_id, at_ms (live)
    flash_edit_started = Signal(str, str)  # clip_id, effect_id — checkpoint once

    def __init__(self, project: Project, parent=None) -> None:
        super().__init__(parent)
        self.project = project
        self.filmstrip: FilmstripStore | None = None
        self.waveform = None  # WaveformStore | None
        self.setMinimumHeight(
            RULER_H + TRANSITION_HANDLE_TOP + TRANSITION_HANDLE_BOTTOM + _stack_h() + 48
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        # Default zoom before any clips; first drop uses INITIAL_VIEW_FRAC.
        self._px_per_ms = 0.08
        self._scroll_ms = 0
        self._user_zoomed = False
        self._had_clips = bool(project.clips)
        self._drag_playhead = False
        self._drag_volume = False
        self._volume_clip_id = ""
        self._drag_clips = False
        self._pending_clip_id = ""
        self._press_x = 0
        self._drop_index = -1
        self._drag_transition = False
        self._transition_from_id = ""
        self._transition_hover_join = -1  # left-clip index of target join
        self._mask_badge_rects: dict[str, QRect] = {}
        self._flash_ball_rects: dict[str, QRect] = {}  # effect_id → hit rect
        self._flash_strip_rects: dict[str, QRect] = {}  # effect_id → hit rect
        # effect_id → (clip_id, clip_start_ms, clip_dur_ms)
        self._flash_meta: dict[str, tuple[str, int, int]] = {}
        self._flash_tip_effect = ""
        self._flash_tip_timer = QTimer(self)
        self._flash_tip_timer.setSingleShot(True)
        self._flash_tip_timer.setInterval(FLASH_TIP_DELAY_MS)
        self._flash_tip_timer.timeout.connect(self._show_flash_tip)
        self._drag_flash = False
        self._flash_drag_clip = ""
        self._flash_drag_effect = ""
        self._flash_drag_start_ms = 0
        self._flash_drag_dur = 0
        self._drag_mask = False
        self._pending_mask_id = ""
        self._mask_drop_target = ""
        self._mask_copy = False
        # Rubber-band multi-select: starts only from the bottom (audio) zone.
        self._marquee = False
        self._marquee_origin = QPoint()
        self._marquee_current = QPoint()

        self.btn_cover = QToolButton(self)
        self.btn_cover.setObjectName("coverBtn")
        self.btn_cover.setIcon(tool_icons.icon_edit_cover())
        self.btn_cover.setIconSize(QSize(16, 16))
        self.btn_cover.setFixedSize(COVER_BTN, COVER_BTN)
        self.btn_cover.setAutoRaise(True)
        self.btn_cover.setToolTip("Змінити обкладинку відео")
        self.btn_cover.setToolTipDuration(4000)
        self.btn_cover.clicked.connect(self.cover_clicked.emit)

        project.changed.connect(self._on_project_changed)
        project.playhead_changed.connect(lambda *_: self.update())
        project.selection_changed.connect(lambda *_: self.update())
        project.volume_changed.connect(lambda *_: self.update())
        if self._had_clips:
            # Project already had clips at construct time — apply first-view zoom.
            QTimer.singleShot(0, self._apply_initial_zoom)

    def set_filmstrip(self, store: FilmstripStore) -> None:
        self.filmstrip = store
        store.updated.connect(lambda *_: self.update())

    def set_waveform(self, store) -> None:
        self.waveform = store
        store.updated.connect(lambda *_: self.update())

    def _body_h(self) -> int:
        return max(_stack_h() + 48, self.height() - RULER_H)

    def _lane_top(self) -> int:
        # Reserve space above (stick+ball) and below (stick only) for transition handles.
        body = self._body_h()
        stack = _stack_h()
        reserved = TRANSITION_HANDLE_TOP + TRANSITION_HANDLE_BOTTOM
        free = max(0, body - stack - reserved)
        return RULER_H + TRANSITION_HANDLE_TOP + free // 2

    def _audio_top(self) -> int:
        return self._lane_top() + TRACK_H + AUDIO_GAP

    def _in_audio_lane(self, y: int) -> bool:
        top = self._audio_top()
        return top <= y < top + AUDIO_H

    def _in_video_lane(self, y: int) -> bool:
        top = self._lane_top()
        return top <= y < top + TRACK_H

    def _in_bottom_select_zone(self, y: int) -> bool:
        """Audio lane + empty space under the stack — marquee selection starts here."""
        return y >= self._audio_top()

    def _near_volume_line(self, x: int, y: int) -> str:
        """Clip id if the cursor is on that clip's green volume line (for vertical drag)."""
        if not self._in_audio_lane(y):
            return ""
        hit = self._clip_id_at_x(x)
        if not hit:
            return ""
        clip = self.project.clip_by_id(hit)
        if clip is None:
            return ""
        vol = 0 if clip.muted else max(0, min(200, clip.volume_pct))
        line_y = self._volume_to_y(self._audio_top(), vol)
        if abs(y - line_y) <= 6:
            return hit
        return ""

    def _volume_line_y_range(self, top: int) -> tuple[int, int]:
        """Pixel Y for 200% (near top) and 0% (raised — not under the border)."""
        y_200 = top + 1
        y_0 = top + int(round(AUDIO_H * AUDIO_VOL_ZERO_Y_FRAC))
        y_0 = max(y_200 + 1, min(top + AUDIO_H - 2, y_0))
        return y_200, y_0

    def _volume_to_y(self, top: int, vol: int) -> int:
        y_200, y_0 = self._volume_line_y_range(top)
        t = max(0.0, min(1.0, float(vol) / 200.0))
        return int(round(y_200 + (y_0 - y_200) * (1.0 - t)))

    def _volume_from_y(self, y: int) -> int:
        # top ≈ 200%, raised bottom ≈ 0% (matches drawn green line)
        top = self._audio_top()
        y_200, y_0 = self._volume_line_y_range(top)
        y = max(y_200, min(y_0, y))
        rel = 1.0 - (y - y_200) / max(1, y_0 - y_200)
        return max(0, min(200, int(round(rel * 200))))

    def _position_cover_btn(self) -> None:
        # Vertically centered on the video strip; 10px from left; sits on dark bg.
        lane_top = self._lane_top()
        y = lane_top + (TRACK_H - COVER_BTN) // 2
        self.btn_cover.move(LEFT_MARGIN, y)
        self.btn_cover.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_cover_btn()

    def ms_to_x(self, ms: int) -> int:
        return int((ms - self._scroll_ms) * self._px_per_ms) + GUTTER_W

    def x_to_ms(self, x: int) -> int:
        ms = int(self._scroll_ms + (x - GUTTER_W) / max(1e-9, self._px_per_ms))
        return max(0, ms)

    def _usable_width(self) -> int:
        return max(80, self.width() - GUTTER_W - 8)

    def _fit_px_per_ms(self) -> float:
        """Zoom level where the whole project fits in the current window width."""
        total = max(1, self.project.total_duration_ms())
        # 1.05 → tiny side padding so the last clip isn't flush against the edge
        return self._usable_width() / float(total * 1.05)

    def _initial_px_per_ms(self) -> float:
        """Zoom so ~INITIAL_VIEW_FRAC of the strip fills the viewport."""
        total = max(1, self.project.total_duration_ms())
        frac = max(0.05, min(1.0, float(INITIAL_VIEW_FRAC)))
        return self._usable_width() / float(total * frac)

    def _clamp_px_per_ms(self, value: float) -> float:
        fit = self._fit_px_per_ms()
        lo = fit  # most zoomed-out: entire timeline on one screen
        hi = max(2.0, fit)  # short clips may already "fit" above 2 px/ms
        return max(lo, min(hi, value))

    def _apply_initial_zoom(self) -> None:
        """First load: at least INITIAL_VIEW_FRAC of the strip is visible."""
        if self.project.total_duration_ms() <= 0:
            return
        self._px_per_ms = self._clamp_px_per_ms(self._initial_px_per_ms())
        self._scroll_ms = 0
        self.update()

    def _on_project_changed(self) -> None:
        has = bool(self.project.clips)
        if has and not self._had_clips and not self._user_zoomed:
            self._apply_initial_zoom()
        elif not has:
            # Empty strip again — next first drop gets the initial zoom.
            self._user_zoomed = False
        self._had_clips = has
        self.update()

    def fit_to_window(self) -> None:
        """Shrink/stretch the strip so the full length fits the window (no horizontal hunt)."""
        self._user_zoomed = True
        self._px_per_ms = self._fit_px_per_ms()
        self._scroll_ms = 0
        self.update()

    def ensure_playhead_visible(self) -> None:
        total = max(1, self.project.total_duration_ms())
        view_ms = int(self._usable_width() / max(1e-9, self._px_per_ms))
        ph = self.project.playhead_ms
        if ph < self._scroll_ms:
            self._scroll_ms = max(0, ph - view_ms // 5)
        elif ph > self._scroll_ms + view_ms:
            self._scroll_ms = max(0, ph - view_ms * 4 // 5)
        self._scroll_ms = max(0, min(self._scroll_ms, max(0, total - view_ms // 2)))

    def _draw_filmstrip_clip(
        self,
        painter: QPainter,
        clip,
        clip_start_ms: int,
        x1: int,
        x2: int,
        top: int,
        h: int,
        *,
        frame_count: int = 3,
    ) -> None:
        header_h = 18
        body_top = top + header_h
        body_h = max(1, h - header_h)
        w = max(2, x2 - x1)

        # Teal title bar (CapCut-like)
        painter.fillRect(x1, top, w, header_h, QColor(HEADER_TEAL))
        name = clip.source_path.replace("\\", "/").split("/")[-1]
        label = name[:28]
        if clip.mirror:
            label = "⇄ " + label
        if clip.speed_pct != 100:
            label += f" · {clip.speed_pct}%"
        painter.setPen(QColor("#eef7f6"))
        painter.setFont(QFont("Segoe UI", 8))
        has_mask = bool(getattr(clip, "has_mask", lambda: False)())
        badge_rect = QRect()
        if has_mask and w >= 36:
            badge_rect = self._mask_badge_geometry(x1, x2, top, header_h)
            self._mask_badge_rects[clip.id] = QRect(badge_rect)
            label_right = max(10, w - (badge_rect.width() + 10))
        else:
            label_right = w - 10
        painter.drawText(
            QRect(x1 + 6, top, label_right, header_h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            label,
        )
        if not badge_rect.isNull():
            self._draw_mask_badge(painter, badge_rect, ghost=False)

        # Filmstrip: shared timeline budget; this clip gets ``frame_count`` cells.
        painter.setClipRect(QRect(x1, body_top, w, body_h))
        has_any = False
        if self.filmstrip is not None:
            has_any = self._paint_sparse_filmstrip(
                painter,
                clip,
                clip_start_ms,
                x1,
                x2,
                body_top,
                body_h,
                frame_count=frame_count,
            )
        if not has_any:
            painter.fillRect(QRect(x1, body_top, w, body_h), QColor("#2a2b30"))
        painter.setClipping(False)

    def _paint_sparse_filmstrip(
        self,
        painter: QPainter,
        clip,
        clip_start_ms: int,
        x1: int,
        x2: int,
        body_top: int,
        body_h: int,
        *,
        frame_count: int = 3,
    ) -> bool:
        """Paint ``frame_count`` equal cells on the visible clip span."""
        assert self.filmstrip is not None
        from montager.filmstrip import (
            MIN_FRAMES_PER_CLIP,
            STICKY_SLOT_COUNT,
            STICKY_TOLERANCE_FRAMES,
            sticky_tolerance_ms,
            visible_window_samples,
        )

        view0, view1 = 0, self.width()
        vis_x0 = max(x1, view0)
        vis_x1 = min(x2, view1)
        if vis_x1 <= vis_x0:
            return False

        src_lo = int(clip.in_ms)
        src_hi = max(src_lo + 1, int(clip.out_ms))
        speed = max(1, int(clip.speed_pct))

        def x_to_src(x: int) -> int:
            tl = self.x_to_ms(x)
            off_tl = max(0, tl - clip_start_ms)
            return src_lo + int(round(off_tl * speed / 100))

        vis_src0 = max(src_lo, min(src_hi - 1, x_to_src(vis_x0)))
        vis_src1 = max(vis_src0 + 1, min(src_hi, x_to_src(vis_x1)))

        count = max(MIN_FRAMES_PER_CLIP, int(frame_count))
        # Prefer full-clip first/mid/last when the whole piece is on screen.
        if vis_x0 <= x1 + 1 and vis_x1 >= x2 - 1:
            samples = visible_window_samples(src_lo, src_hi, count=count)
        else:
            samples = visible_window_samples(vis_src0, vis_src1, count=count)
        # Clip head on screen → force true first frame of the clip.
        if vis_x0 <= x1 + 1:
            samples = [src_lo] + [s for s in samples[1:] if s != src_lo]
        if not samples:
            samples = [vis_src0]

        # Always read cached thumbs from disk/memory while scrubbing; only pause
        # new ffmpeg extracts so the playhead stays responsive.
        enqueue = not self._drag_playhead
        # First 4 slots: skip re-extract if a cached frame is within ±100 video frames.
        self.filmstrip.request_times(
            clip.source_path,
            samples,
            allow_disk=True,
            enqueue=enqueue,
            sticky_first=STICKY_SLOT_COUNT,
            sticky_frames=STICKY_TOLERANCE_FRAMES,
        )

        n = len(samples)
        span_px = max(1, vis_x1 - vis_x0)
        has_any = False
        sticky_tol_ms = sticky_tolerance_ms(STICKY_TOLERANCE_FRAMES)
        xform = (
            Qt.TransformationMode.FastTransformation
            if self._drag_playhead
            else Qt.TransformationMode.SmoothTransformation
        )

        for i, sample in enumerate(samples):
            left = vis_x0 + int(round(i * span_px / n))
            right = vis_x0 + int(round((i + 1) * span_px / n))
            cell_w = max(1, right - left)
            cell = QRect(left, body_top, cell_w, body_h)
            sticky = i < STICKY_SLOT_COUNT
            pix = self.filmstrip.pixmap_at(
                clip.source_path,
                sample,
                exact=True,
                allow_disk=True,
                enqueue=enqueue,
                reuse_within_frames=STICKY_TOLERANCE_FRAMES if sticky else 0,
            )
            if pix is None or pix.isNull():
                # While waiting: prefer sticky range for first slots, else any near.
                pix = self.filmstrip.peek_nearest(
                    clip.source_path,
                    sample,
                    max_delta_ms=sticky_tol_ms if sticky else 120_000,
                )
            if pix is not None and not pix.isNull():
                has_any = True
                scaled = pix.scaled(
                    cell.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    xform,
                )
                if clip.mirror:
                    scaled = scaled.transformed(QTransform().scale(-1, 1))
                sx = max(0, (scaled.width() - cell.width()) // 2)
                sy = max(0, (scaled.height() - cell.height()) // 2)
                painter.drawPixmap(
                    cell, scaled, QRect(sx, sy, cell.width(), cell.height())
                )
            else:
                painter.fillRect(cell, QColor("#2a2b30"))
            painter.setPen(QPen(QColor(0, 0, 0, 45), 1))
            painter.drawLine(right - 1, body_top, right - 1, body_top + body_h)

        return has_any

    @staticmethod
    def _deco_amp_at(clip_id: str, bar_i: int) -> float:
        """Deterministic 0..1 amplitude for decorative bars (no real audio bake)."""
        # Cheap hash → stable pattern that looks like a waveform silhouette.
        h = (hash((clip_id, bar_i // 3)) ^ (bar_i * 2654435761)) & 0xFFFFFFFF
        t = (h % 1000) / 1000.0
        # Soften: mostly mid energy, occasional peaks.
        return 0.18 + 0.82 * (t * t)

    def _draw_audio_deco_wave(
        self,
        painter: QPainter,
        clip,
        clip_start_ms: int,
        x1: int,
        x2: int,
        top: int,
        vol_scale: float,
    ) -> None:
        """Light-gray centered bars; shrink toward mid as volume drops."""
        mid = top + AUDIO_H / 2.0
        # 200% volume → bars fill 70.5% of the lane (centered); lower vol collapses in.
        max_half = max(1.5, (AUDIO_H * AUDIO_DECO_MAX_FRAC) / 2.0)
        scale = max(0.0, min(1.0, float(vol_scale)))
        color = QColor(AUDIO_DECO)
        color.setAlpha(150)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Fully muted / 0% → one thin gray center line
        if scale <= 0.001:
            painter.setPen(QPen(color, 1.0))
            painter.drawLine(
                QPointF(x1 + 1, mid),
                QPointF(x2 - 2, mid),
            )
            return

        step = AUDIO_DECO_BAR_W + AUDIO_DECO_GAP
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)

        peaks: list[float] = []
        full_dur = 0
        if self.waveform is not None:
            peaks = self.waveform.peaks(clip.source_path)
            full_dur = self.waveform.duration_ms(clip.source_path)
        if full_dur <= 0:
            full_dur = max(clip.out_ms, clip.source_duration_ms(), 1)

        bar_i = 0
        x = float(x1) + 1.0
        right = float(x2) - 1.0
        while x + AUDIO_DECO_BAR_W <= right:
            if peaks:
                n = len(peaks)
                tl_off = int((x - x1) / max(0.001, self._px_per_ms))
                src_off = int(round(tl_off * clip.speed_pct / 100))
                src_t = min(clip.out_ms - 1, clip.in_ms + src_off)
                idx = int(src_t / full_dur * (n - 1))
                idx = max(0, min(n - 1, idx))
                amp = max(0.12, min(1.0, float(peaks[idx])))
            else:
                amp = self._deco_amp_at(getattr(clip, "id", "") or "", bar_i)
            # Collapse inward with volume (not downward).
            half = max_half * amp * scale
            if half < 0.6:
                # Near-zero: tiny centered tick → reads as thinning to a line
                half = 0.6
            painter.drawRoundedRect(
                QRectF(x, mid - half, AUDIO_DECO_BAR_W, half * 2.0),
                AUDIO_DECO_BAR_W * 0.5,
                AUDIO_DECO_BAR_W * 0.5,
            )
            x += step
            bar_i += 1

    def _draw_audio_clip(
        self, painter: QPainter, clip, clip_start_ms: int, x1: int, x2: int, top: int
    ) -> None:
        w = max(2, x2 - x1)
        rect = QRect(x1, top, w, AUDIO_H)
        painter.fillRect(rect, QColor(AUDIO_BG))
        vol = 0 if clip.muted else max(0, min(200, clip.volume_pct))
        selected = self.project.is_selected(clip.id)
        vol_scale = vol / 200.0

        # 1) Decorative gray waveform (behind) — thins toward center with volume
        self._draw_audio_deco_wave(
            painter, clip, clip_start_ms, x1, x2, top, vol_scale
        )

        # 2) Single green volume line (no fill) — drag up/down to set level
        vol_y = self._volume_to_y(top, vol)
        painter.setPen(QPen(QColor(AUDIO_WAVE), 2))
        painter.drawLine(x1 + 1, vol_y, x2 - 2, vol_y)

        # Volume % centered on the audio lane
        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.drawText(
            QRect(x1, top, w, AUDIO_H),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            f"{vol}%",
        )

        border = QColor(SEL_BORDER) if selected else QColor("#111111")
        painter.setPen(QPen(border, 2 if selected else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(x1, top, w - 1, AUDIO_H - 1)

    def _transition_overlay_x_range(self, join_x: int) -> tuple[int, int]:
        """Centered overlay rect around a clip join (does not push clips apart)."""
        half = TRANSITION_INSERT_W // 2
        x0 = join_x - half
        x1 = x0 + TRANSITION_INSERT_W
        return x0, x1

    def _transition_body_y_range(self, lane_top: int, audio_top: int, audio_h: int) -> tuple[int, int]:
        """Vertical span of the straight body (video lane through audio)."""
        return lane_top, audio_top + audio_h

    def _transition_tip_y_range(self, body_top: int, body_bottom: int) -> tuple[int, int]:
        """Outer peaks of the pointed yellow caps."""
        return body_top - TRANSITION_TIP_H, body_bottom + TRANSITION_TIP_H

    def _transition_shape_path(
        self, x0: int, x1: int, body_top: int, body_bottom: int
    ) -> QPainterPath:
        """Gold marker: vertical body with pointed (house) caps top and bottom."""
        w = max(2, x1 - x0)
        mid = x0 + w / 2.0
        tip_top, tip_bot = self._transition_tip_y_range(body_top, body_bottom)
        # Soften the tip points a little so they match the screenshot’s blunt peaks.
        tip_r = min(2.2, w * 0.22)
        path = QPainterPath()
        path.moveTo(float(x0), float(body_top))
        path.lineTo(float(x0), float(body_bottom))
        path.lineTo(mid - tip_r, float(tip_bot) - tip_r * 0.35)
        path.quadTo(mid, float(tip_bot), mid + tip_r, float(tip_bot) - tip_r * 0.35)
        path.lineTo(float(x1), float(body_bottom))
        path.lineTo(float(x1), float(body_top))
        path.lineTo(mid + tip_r, float(tip_top) + tip_r * 0.35)
        path.quadTo(mid, float(tip_top), mid - tip_r, float(tip_top) + tip_r * 0.35)
        path.closeSubpath()
        return path

    def _transition_knob_rect(self, x0: int, x1: int, tip_top: int) -> QRectF:
        """Playhead-like rounded rect sitting on the top tip of the marker."""
        mid = x0 + max(2, x1 - x0) / 2.0
        return QRectF(
            mid - TRANSITION_KNOB_W / 2.0,
            float(tip_top) - TRANSITION_KNOB_H,
            float(TRANSITION_KNOB_W),
            float(TRANSITION_KNOB_H),
        )

    def _iter_transition_handles(self):
        """Yield (left_index, clip_id, knob_rect) for the top drag knob."""
        lane_top = self._lane_top()
        audio_top = self._audio_top()
        acc = 0
        clips = self.project.clips
        for i, clip in enumerate(clips):
            dur = clip.duration_ms()
            join_x = self.ms_to_x(acc + dur)
            if i < len(clips) - 1 and getattr(clip, "has_transition_out", lambda: False)():
                x0, x1 = self._transition_overlay_x_range(join_x)
                bt, bb = self._transition_body_y_range(lane_top, audio_top, AUDIO_H)
                tip_t, _tip_b = self._transition_tip_y_range(bt, bb)
                yield i, clip.id, self._transition_knob_rect(x0, x1, tip_t)
            acc += dur

    def _hit_transition_handle(self, x: int, y: int) -> tuple[str, int] | None:
        """Return (clip_id, left_index) if cursor is on the transition knob."""
        pad = 4.0
        for i, cid, rect in self._iter_transition_handles():
            hit = rect.adjusted(-pad, -pad, pad, pad)
            if hit.contains(QPointF(float(x), float(y))):
                return cid, i
        return None

    def _hit_transition_marker(self, x: int, y: int) -> tuple[str, int] | None:
        """Return (clip_id, left_index) if cursor is on the gold marker or its knob."""
        knob = self._hit_transition_handle(x, y)
        if knob is not None:
            return knob
        lane_top = self._lane_top()
        audio_top = self._audio_top()
        pt = QPointF(float(x), float(y))
        acc = 0
        clips = self.project.clips
        for i, clip in enumerate(clips):
            dur = clip.duration_ms()
            join_x = self.ms_to_x(acc + dur)
            if i < len(clips) - 1 and getattr(clip, "has_transition_out", lambda: False)():
                x0, x1 = self._transition_overlay_x_range(join_x)
                bt, bb = self._transition_body_y_range(lane_top, audio_top, AUDIO_H)
                path = self._transition_shape_path(x0, x1, bt, bb)
                if path.contains(pt):
                    return clip.id, i
            acc += dur
        return None

    def _join_index_at_x(self, x: int) -> int:
        """Nearest join between clips (left index 0..n-2), or -1 if none."""
        clips = self.project.clips
        if len(clips) < 2:
            return -1
        best_i = 0
        best_d = 10**9
        acc = 0
        for i, clip in enumerate(clips[:-1]):
            acc += clip.duration_ms()
            jx = self.ms_to_x(acc)
            d = abs(x - jx)
            if d < best_d:
                best_d = d
                best_i = i
        return best_i

    def _join_insert_x_range(self, left_index: int) -> tuple[int, int] | None:
        clips = self.project.clips
        if left_index < 0 or left_index >= len(clips) - 1:
            return None
        acc = sum(c.duration_ms() for c in clips[: left_index + 1])
        return self._transition_overlay_x_range(self.ms_to_x(acc))

    def _draw_transition_insert(
        self,
        painter: QPainter,
        x0: int,
        x1: int,
        lane_top: int,
        lane_h: int,
        audio_top: int,
        audio_h: int,
        *,
        draw_handle: bool = True,
        ghost: bool = False,
        selected: bool = False,
    ) -> None:
        """Pointed semi-transparent gold marker + small playhead-like knob on the top tip."""
        w = max(2, x1 - x0)
        mid = x0 + w // 2
        body_top, body_bottom = self._transition_body_y_range(lane_top, audio_top, audio_h)
        tip_top, tip_bot = self._transition_tip_y_range(body_top, body_bottom)
        path = self._transition_shape_path(x0, x1, body_top, body_bottom)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        fill = QColor("#c9a227")
        fill.setAlpha(127 if ghost else 147)
        if selected and not ghost:
            outline = QColor(EFFECT_SEL_BORDER)
            outline_w = 2.0
        else:
            outline = QColor(TRANSITION_HANDLE_GRAY)
            if ghost:
                outline.setAlpha(180)
            outline_w = 1.0
        painter.setPen(QPen(outline, outline_w))
        painter.setBrush(fill)
        painter.drawPath(path)

        painter.setPen(QPen(QColor(0, 0, 0, 180 if ghost else 220), 1))
        painter.drawLine(mid, tip_top + 2, mid, tip_bot - 2)

        if draw_handle:
            knob = QColor(EFFECT_SEL_BORDER if selected and not ghost else TRANSITION_HANDLE_GRAY)
            if ghost:
                knob.setAlpha(160)
            edge = QColor(
                EFFECT_SEL_BORDER if selected and not ghost else TRANSITION_HANDLE_GRAY_EDGE
            )
            painter.setPen(QPen(edge, 1.0))
            painter.setBrush(knob)
            painter.drawRoundedRect(
                self._transition_knob_rect(x0, x1, tip_top),
                TRANSITION_KNOB_R,
                TRANSITION_KNOB_R,
            )
        painter.restore()

    def _mask_badge_geometry(self, x1: int, x2: int, top: int, header_h: int) -> QRect:
        label = "МАСКА"
        font = QFont("Segoe UI", 7, QFont.Weight.DemiBold)
        tw = QFontMetrics(font).horizontalAdvance(label) + 10
        bw = max(34, min(tw, max(24, x2 - x1 - 8)))
        bh = MASK_BADGE_H
        return QRect(x2 - bw - 3, top + max(1, (header_h - bh) // 2), bw, bh)

    def _draw_mask_badge(self, painter: QPainter, rect: QRect, *, ghost: bool = False) -> None:
        if rect.isNull() or rect.width() < 8:
            return
        painter.save()
        bg = QColor(MASK_BADGE_BG)
        fg = QColor(MASK_BADGE_FG)
        if ghost:
            bg.setAlpha(170)
            fg.setAlpha(200)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(0, 0, 0, 90 if not ghost else 50), 1))
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(rect), 3.0, 3.0)
        painter.setPen(fg)
        painter.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "МАСКА")
        painter.restore()

    def _hit_mask_badge(self, x: int, y: int) -> str | None:
        for cid, rect in self._mask_badge_rects.items():
            if rect.contains(x, y):
                return cid
        return None

    def _draw_photo_flash_marker(
        self,
        painter: QPainter,
        *,
        clip_id: str,
        effect_id: str,
        clip_start_ms: int,
        clip_dur_ms: int,
        at_ms: int,
        x1: int,
        x2: int,
        lane_top: int,
    ) -> None:
        """Vertical light-pink scrubber at ``at_ms``; red ball on top (10px above video)."""
        dur = max(1, int(clip_dur_ms))
        at = max(0, min(int(at_ms), dur - 1))
        cx = self.ms_to_x(clip_start_ms + at)
        # Keep the marker inside the clip body.
        cx = max(x1, min(x2 - 1, cx))
        strip_top = lane_top - FLASH_STRIP_ABOVE
        strip_h = TRACK_H + FLASH_STRIP_ABOVE
        strip = QRect(cx - FLASH_STRIP_W // 2, strip_top, FLASH_STRIP_W, strip_h)
        if strip.height() < 4:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(FLASH_STRIP_COLOR))
        painter.drawRect(strip)
        d = FLASH_BALL_D
        ball = QRect(cx - d // 2, strip_top - d, d, d)
        painter.setBrush(QColor(FLASH_BALL_COLOR))
        painter.drawEllipse(ball)
        painter.restore()
        # Larger hit targets for the tiny visuals; keyed by effect id (many per clip).
        self._flash_ball_rects[effect_id] = ball.adjusted(-5, -5, 5, 5)
        self._flash_strip_rects[effect_id] = strip.adjusted(-4, 0, 4, 0)
        self._flash_meta[effect_id] = (clip_id, clip_start_ms, dur)

    def _hit_flash_marker(self, x: int, y: int) -> str | None:
        """Return effect_id under the cursor (ball preferred over strip)."""
        for eid, rect in self._flash_ball_rects.items():
            if rect.contains(x, y):
                return eid
        for eid, rect in self._flash_strip_rects.items():
            if rect.contains(x, y):
                return eid
        return None

    def _arm_flash_tip(self, effect_id: str) -> None:
        if self._drag_flash:
            return
        if effect_id == self._flash_tip_effect and self._flash_tip_timer.isActive():
            return
        if effect_id != self._flash_tip_effect:
            QToolTip.hideText()
        self._flash_tip_effect = effect_id
        self._flash_tip_timer.start()

    def _clear_flash_tip(self) -> None:
        self._flash_tip_timer.stop()
        self._flash_tip_effect = ""
        QToolTip.hideText()

    def _show_flash_tip(self) -> None:
        if not self._flash_tip_effect or self._drag_flash:
            return
        # Tip only when still hovering the red ball (not the whole strip).
        rect = self._flash_ball_rects.get(self._flash_tip_effect)
        if rect is None or rect.isNull():
            return
        cursor = self.mapFromGlobal(self.cursor().pos())
        if not rect.contains(cursor):
            return
        pos = self.mapToGlobal(rect.center())
        QToolTip.showText(pos, FLASH_TIP_TEXT, self, rect, 4000)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        self._position_cover_btn()
        self._mask_badge_rects = {}
        self._flash_ball_rects = {}
        self._flash_strip_rects = {}
        self._flash_meta = {}

        # Clip everything to rounded corners of the scroll block
        round_path = QPainterPath()
        round_path.addRoundedRect(QRectF(self.rect()), CORNER_R, CORNER_R)
        painter.setClipPath(round_path)

        # Whole scroll block: dark-gray top → light-gray bottom (from user swatch)
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, QColor(GRAD_TOP))
        grad.setColorAt(1.0, QColor(GRAD_BOTTOM))
        painter.fillRect(self.rect(), grad)

        lane_top = self._lane_top()
        audio_top = self._audio_top()
        # Gray lanes start after the cover-button gutter
        lane_w = max(0, self.width() - GUTTER_W)
        painter.fillRect(GUTTER_W, lane_top, lane_w, TRACK_H, QColor(LANE_BG))
        painter.fillRect(GUTTER_W, audio_top, lane_w, AUDIO_H, QColor(AUDIO_BG))

        total = self.project.total_duration_ms()
        acc = 0
        view_left = 0
        view_right = self.width()
        font = QFont("Segoe UI", 9)
        painter.setFont(font)

        # Global filmstrip budget (~15) shared by all on-screen clips; min 3 each.
        from montager.filmstrip import (
            allocate_clip_frame_counts,
            frame_count_for_window,
        )

        win = self.window()
        win_w = win.width() if win is not None else self.width()
        budget = frame_count_for_window(win_w)
        visible_meta: list[tuple[object, int, int, int, int]] = []  # clip,acc,x1,x2,dur
        acc_scan = 0
        for clip in self.project.clips:
            dur = clip.duration_ms()
            x1 = self.ms_to_x(acc_scan)
            x2 = self.ms_to_x(acc_scan + dur)
            if x2 >= view_left - 40 and x1 <= view_right + 40:
                visible_meta.append((clip, acc_scan, x1, x2, dur))
            acc_scan += dur
        frame_counts = allocate_clip_frame_counts(
            [meta[4] for meta in visible_meta],
            budget,
        )
        frames_by_id = {
            str(getattr(meta[0], "id", "")): n
            for meta, n in zip(visible_meta, frame_counts)
        }

        transition_joins: list[tuple[str, int]] = []  # (clip_id, join_x)
        for clip in self.project.clips:
            dur = clip.duration_ms()
            x1 = self.ms_to_x(acc)
            x2 = self.ms_to_x(acc + dur)
            has_tr = getattr(clip, "has_transition_out", lambda: False)()
            x2_draw = max(x1 + 2, x2 - CLIP_GAP_PX)
            w = max(2, x2_draw - x1)
            if x2 >= view_left - 40 and x1 <= view_right + 40:
                self._draw_filmstrip_clip(
                    painter,
                    clip,
                    acc,
                    x1,
                    x2_draw,
                    lane_top,
                    TRACK_H,
                    frame_count=int(frames_by_id.get(clip.id, 3)),
                )
                selected = self.project.is_selected(clip.id)
                drop_hl = self._drag_mask and clip.id == self._mask_drop_target
                if drop_hl:
                    border = QColor(MASK_DROP_HL)
                    pen_w = 2
                elif selected:
                    border = QColor(SEL_BORDER)
                    pen_w = 2
                else:
                    border = QColor("#111111")
                    pen_w = 1
                painter.setPen(QPen(border, pen_w))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                # Bottom edge 1px lower so it clears the audio-lane join cleanly.
                painter.drawRect(x1, lane_top, w - 1, TRACK_H)
                self._draw_audio_clip(painter, clip, acc, x1, x2_draw, audio_top)
                if has_tr:
                    transition_joins.append((clip.id, x2))
                for fx in getattr(clip, "photo_flash_effects", lambda **_k: [])(
                    enabled_only=True
                ):
                    self._draw_photo_flash_marker(
                        painter,
                        clip_id=clip.id,
                        effect_id=fx.id,
                        clip_start_ms=acc,
                        clip_dur_ms=dur,
                        at_ms=int(getattr(fx, "at_ms", 0) or 0),
                        x1=x1,
                        x2=x2_draw,
                        lane_top=lane_top,
                    )
            acc += dur

        # Draw overlays after clips so gold sits on top of both neighboring edges.
        for clip_id, join_x in transition_joins:
            hide_home = self._drag_transition and clip_id == self._transition_from_id
            if hide_home:
                continue
            x0, x1 = self._transition_overlay_x_range(join_x)
            self._draw_transition_insert(
                painter,
                x0,
                x1,
                lane_top,
                TRACK_H,
                audio_top,
                AUDIO_H,
                selected=self.project.is_transition_selected(clip_id),
            )

        # Ghost transition while dragging the handle to another join
        if self._drag_transition and self._transition_hover_join >= 0:
            rng = self._join_insert_x_range(self._transition_hover_join)
            if rng is not None:
                self._draw_transition_insert(
                    painter,
                    rng[0],
                    rng[1],
                    lane_top,
                    TRACK_H,
                    audio_top,
                    AUDIO_H,
                    ghost=True,
                )

        # Ghost mask badge while dragging onto another clip
        if self._drag_mask and self._mask_drop_target:
            tgt = self._mask_badge_rects.get(self._mask_drop_target)
            if tgt is not None and not tgt.isNull():
                self._draw_mask_badge(painter, tgt, ghost=True)
            else:
                # Target may not yet have a badge — synthesize one on its header.
                acc2 = 0
                for c in self.project.clips:
                    dur2 = c.duration_ms()
                    if c.id == self._mask_drop_target:
                        gx1 = self.ms_to_x(acc2)
                        gx2 = max(gx1 + 2, self.ms_to_x(acc2 + dur2) - CLIP_GAP_PX)
                        ghost = self._mask_badge_geometry(gx1, gx2, lane_top, 18)
                        self._draw_mask_badge(painter, ghost, ghost=True)
                        break
                    acc2 += dur2

        # Ruler ticks — like a physical ruler: tall major, medium mid, short minors
        painter.setPen(QPen(QColor("#000000"), 1))
        painter.drawLine(0, RULER_H - 1, self.width(), RULER_H - 1)
        view_ms = int(self._usable_width() / max(1e-9, self._px_per_ms))
        ppm = self._px_per_ms
        if ppm > 0.2:
            step = 200
        elif ppm > 0.05:
            step = 1000
        elif ppm > 0.01:
            step = 5000
        elif ppm > 0.002:
            step = 30000
        elif ppm > 0.0005:
            step = 60000
        else:
            step = 300000
        # 4 small marks between majors; the center one is a bit taller
        sub = 4
        minor = max(1, step // sub)
        start = (self._scroll_ms // step) * step
        t = start
        end_t = self._scroll_ms + view_ms + step
        while t < end_t:
            x = self.ms_to_x(t)
            # Major tick + label
            painter.setPen(QColor("#a8a8b0"))
            painter.drawLine(x, 2, x, RULER_H - 2)
            painter.setPen(QColor("#888"))
            if step >= 60000:
                label = f"{t / 60000.0:.0f}m"
            elif step >= 5000:
                label = f"{t / 1000.0:.0f}s"
            else:
                label = f"{t / 1000.0:.1f}s"
            painter.drawText(x + 2, 14, label)
            if minor > 0:
                for i in range(1, sub):
                    mt = t + i * minor
                    if mt >= end_t:
                        break
                    mx = self.ms_to_x(mt)
                    if i == sub // 2:
                        # Mid tick — a bit taller
                        painter.setPen(QColor("#7a7a82"))
                        painter.drawLine(mx, 6, mx, RULER_H - 2)
                    else:
                        # Side minors — shorter
                        painter.setPen(QColor("#5c5c64"))
                        painter.drawLine(mx, 10, mx, RULER_H - 2)
            t += step

        # Rubber-band multi-select (started from the bottom / audio zone only).
        if self._marquee:
            rect = self._marquee_rect()
            if rect.width() >= 2 or rect.height() >= 2:
                fill = QColor(9, 71, 113, 55)
                painter.fillRect(rect, fill)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#40E0D0"), 1, Qt.PenStyle.DashLine))
                painter.drawRect(rect.adjusted(0, 0, -1, -1))

        # Drop marker while reordering clips
        if self._drag_clips and self._drop_index >= 0:
            acc_ms = 0
            for i, c in enumerate(self.project.clips):
                if i >= self._drop_index:
                    break
                acc_ms += c.duration_ms()
            dx = self.ms_to_x(acc_ms)
            painter.setPen(QPen(QColor(DROP_LINE), 3))
            painter.drawLine(dx, lane_top - 2, dx, audio_top + AUDIO_H + 2)

        # Playhead strip: yellow translucent head + line to bottom of block
        ph_x = self.ms_to_x(self.project.playhead_ms)
        grab_w = 1 + PLAYHEAD_GRAB_PAD * 2
        head = QColor("#f5c518")
        head.setAlpha(128)  # 50% transparent
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(head)
        painter.drawRoundedRect(ph_x - PLAYHEAD_GRAB_PAD, 1, grab_w, 14, 3, 3)
        line_c = QColor("#f2f2f2")
        painter.setPen(QPen(line_c, 2))
        painter.drawLine(ph_x, 14, ph_x, self.height() - 1)

        if total <= 0:
            painter.setPen(QColor("#8a8a92"))
            painter.drawText(
                QRect(0, lane_top, self.width(), TRACK_H),
                Qt.AlignmentFlag.AlignCenter,
                "Перетягніть кліп сюди або двічі клацніть у списку",
            )

    def _clip_id_at_x(self, x: int) -> str:
        ms = max(0, self.x_to_ms(x))
        acc = 0
        for clip in self.project.clips:
            dur = clip.duration_ms()
            if acc <= ms < acc + dur:
                return clip.id
            acc += dur
        return ""

    def _nearest_clip_id_at(self, x: int) -> str:
        """Clip under x, or the closest clip by horizontal distance."""
        hit = self._clip_id_at_x(x)
        if hit:
            return hit
        clips = self.project.clips
        if not clips:
            return ""
        best_id = ""
        best_d = 10**9
        acc = 0
        for clip in clips:
            dur = clip.duration_ms()
            x1 = self.ms_to_x(acc)
            x2 = self.ms_to_x(acc + dur)
            if x < x1:
                d = x1 - x
            elif x > x2:
                d = x - x2
            else:
                return clip.id
            if d < best_d:
                best_d = d
                best_id = clip.id
            acc += dur
        return best_id

    def _near_playhead(self, x: int) -> bool:
        if x < GUTTER_W:
            return False
        return abs(x - self.ms_to_x(self.project.playhead_ms)) <= PLAYHEAD_GRAB_PAD

    def _insert_index_at_x(self, x: int) -> int:
        """Index where a drop would insert (0..len(clips))."""
        ms = max(0, self.x_to_ms(x))
        acc = 0
        for i, clip in enumerate(self.project.clips):
            dur = max(1, clip.duration_ms())
            if ms < acc + dur / 2:
                return i
            acc += dur
        return len(self.project.clips)

    def _start_playhead_scrub(self, ms: int) -> None:
        self._drag_playhead = True
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.scrubbing_changed.emit(True)
        self.seek_requested.emit(max(0, ms))
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        x = int(event.position().x())
        y = int(event.position().y())
        if x < GUTTER_W:
            # Cover button / dark gutter — not part of the scrub area
            return
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if event.button() == Qt.MouseButton.RightButton:
            hit_tr = self._hit_transition_marker(x, y)
            if hit_tr is not None:
                cid, _left_i = hit_tr
                self.project.select_transition(cid)
                self.update()
                self.transition_context_menu.emit(cid, event.globalPosition().toPoint())
                return
            hit = self._nearest_clip_id_at(x)
            if hit:
                # Keep multi-selection if right-clicking an already selected clip.
                # Select directly (no delayed seek-to-start from left-click path).
                if not self.project.is_selected(hit):
                    self.project.select_clip(hit, False)
                    self.update()
                self.clip_context_menu.emit(hit, event.globalPosition().toPoint())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        ms = max(0, self.x_to_ms(x))

        # Transition marker / knob — select, then drag knob to another join
        hit_tr = self._hit_transition_marker(x, y)
        if hit_tr is not None:
            cid, left_i = hit_tr
            self.project.select_transition(cid)
            if self._hit_transition_handle(x, y) is not None:
                self._drag_transition = True
                self._transition_from_id = cid
                self._transition_hover_join = left_i
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return

        # Playhead / ruler only — scrub. Clips are no longer glued to the cursor.
        if self._near_playhead(x) or y < RULER_H:
            self._start_playhead_scrub(ms)
            return

        # Photo-flash vertical scrubber — drag horizontally to a second.
        flash_eid = self._hit_flash_marker(x, y)
        if flash_eid:
            meta = self._flash_meta.get(flash_eid)
            if meta is not None:
                clip_id, clip_start, clip_dur = meta
                self._clear_flash_tip()
                self._drag_flash = True
                self._flash_drag_clip = clip_id
                self._flash_drag_effect = flash_eid
                self._flash_drag_start_ms = clip_start
                self._flash_drag_dur = clip_dur
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                self.flash_edit_started.emit(clip_id, flash_eid)
                at = max(0, min(clip_dur - 1, self.x_to_ms(x) - clip_start))
                self.flash_dragged.emit(clip_id, flash_eid, at)
                self.update()
                return

        # Mask badge: drag to move, Ctrl+drag to copy onto another clip
        badge_hit = self._hit_mask_badge(x, y)
        if badge_hit:
            self.clip_clicked.emit(badge_hit, False)
            self._pending_mask_id = badge_hit
            self._press_x = x
            self._drag_mask = False
            self._mask_drop_target = ""
            self._mask_copy = ctrl
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return

        # Bottom zone (audio + below): marquee multi-select.
        # Green volume line still adjusts level with a short vertical grab.
        if self._in_bottom_select_zone(y):
            vol_hit = self._near_volume_line(x, y)
            if vol_hit:
                self.clip_clicked.emit(vol_hit, ctrl)
                if ctrl:
                    self.update()
                    return
                self._drag_volume = True
                self._volume_clip_id = vol_hit
                self.setCursor(Qt.CursorShape.SizeVerCursor)
                self.volume_edit_started.emit(vol_hit)
                pct = self._volume_from_y(y)
                self.volume_dragged.emit(vol_hit, pct)
                self.update()
                return
            self._marquee = True
            self._marquee_origin = QPoint(x, y)
            self._marquee_current = QPoint(x, y)
            if not ctrl:
                self.project.set_selection([])
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.grabMouse()
            self.update()
            return

        hit = self._clip_id_at_x(x)
        if hit:
            self.clip_clicked.emit(hit, ctrl)
            if ctrl:
                self.update()
                return
            # Prepare clip reorder drag (starts after a small move threshold).
            self._pending_clip_id = hit
            self._press_x = x
            self._drag_clips = False
            self._drop_index = -1
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.update()
            return

        # Empty lane: seek only, no sticky scrub unless they grab the playhead.
        self.seek_requested.emit(ms)
        self.update()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        # Handled in mousePressEvent (RightButton) for precise clip hit-test.
        event.accept()

    def _marquee_rect(self) -> QRect:
        return QRect(self._marquee_origin, self._marquee_current).normalized()

    def _clips_in_marquee(self) -> list[str]:
        """Clip ids whose timeline span intersects the marquee horizontally."""
        rect = self._marquee_rect()
        if rect.width() < 2 and rect.height() < 2:
            return []
        x0 = max(GUTTER_W, rect.left())
        x1 = max(x0 + 1, rect.right())
        ms0 = max(0, self.x_to_ms(x0))
        ms1 = max(ms0, self.x_to_ms(x1))
        out: list[str] = []
        acc = 0
        for clip in self.project.clips:
            dur = max(1, clip.duration_ms())
            end = acc + dur
            if end > ms0 and acc < ms1:
                out.append(clip.id)
            acc = end
        return out

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        x = int(event.position().x())
        y = int(event.position().y())
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if self._drag_flash:
            dur = max(1, int(self._flash_drag_dur))
            at = max(0, min(dur - 1, self.x_to_ms(x) - int(self._flash_drag_start_ms)))
            self.flash_dragged.emit(self._flash_drag_clip, self._flash_drag_effect, at)
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.update()
            return
        if self._marquee:
            self._marquee_current = QPoint(max(GUTTER_W, x), y)
            self.project.set_selection(self._clips_in_marquee())
            self.update()
            return
        if self._drag_transition:
            self._transition_hover_join = self._join_index_at_x(x)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return
        if self._pending_mask_id:
            if not self._drag_mask and abs(x - self._press_x) >= CLIP_DRAG_THRESHOLD_PX:
                self._drag_mask = True
            if self._drag_mask:
                self._mask_copy = ctrl
                target = self._clip_id_at_x(x) or ""
                if target == self._pending_mask_id:
                    target = ""
                self._mask_drop_target = target
                self.setCursor(
                    Qt.CursorShape.DragCopyCursor
                    if self._mask_copy
                    else Qt.CursorShape.ClosedHandCursor
                )
                self.update()
                return
        if self._drag_volume and self._volume_clip_id:
            pct = self._volume_from_y(y)
            self.volume_dragged.emit(self._volume_clip_id, pct)
            self.update()
            return
        if self._drag_playhead:
            ms = max(0, min(self.x_to_ms(x), self.project.total_duration_ms()))
            self.scrub_moved.emit(ms)
            return
        if self._pending_clip_id and not self._drag_clips:
            if abs(x - self._press_x) >= CLIP_DRAG_THRESHOLD_PX:
                self._drag_clips = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._drag_clips:
            self._drop_index = self._insert_index_at_x(x)
            self.update()
            return
        flash_eid = self._hit_flash_marker(x, y)
        if flash_eid:
            ball = self._flash_ball_rects.get(flash_eid)
            if ball is not None and ball.contains(x, y):
                self._arm_flash_tip(flash_eid)
            else:
                self._clear_flash_tip()
        else:
            self._clear_flash_tip()
        if flash_eid:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif self._hit_mask_badge(x, y):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._hit_transition_handle(x, y):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self._near_playhead(x) or y < RULER_H:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif self._near_volume_line(x, y):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif self._in_bottom_select_zone(y):
            self.setCursor(Qt.CursorShape.ArrowCursor)
        elif self._clip_id_at_x(x):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._marquee:
            self._marquee_current = QPoint(
                max(GUTTER_W, int(event.position().x())),
                int(event.position().y()),
            )
            ids = self._clips_in_marquee()
            # Tiny click in empty bottom: clear; click on a clip: select that one.
            if not ids and abs(self._marquee_current.x() - self._marquee_origin.x()) < 4:
                hit = self._clip_id_at_x(self._marquee_origin.x())
                if hit:
                    ids = [hit]
            self.project.set_selection(ids)
            self._marquee = False
            if self.mouseGrabber() is self:
                self.releaseMouse()
            self.unsetCursor()
            self.update()
            return
        if self._drag_transition:
            x = int(event.position().x())
            target = self._join_index_at_x(x)
            from_id = self._transition_from_id
            self._drag_transition = False
            self._transition_from_id = ""
            self._transition_hover_join = -1
            if from_id and target >= 0:
                self.project.move_transition_to_join(from_id, target)
            self.unsetCursor()
            self.update()
            return
        if self._pending_mask_id:
            from_id = self._pending_mask_id
            target = self._mask_drop_target
            copy = self._mask_copy or bool(
                event.modifiers() & Qt.KeyboardModifier.ControlModifier
            )
            did_drag = self._drag_mask
            self._pending_mask_id = ""
            self._drag_mask = False
            self._mask_drop_target = ""
            self._mask_copy = False
            if did_drag and from_id and target and target != from_id:
                self.mask_transfer.emit(from_id, target, copy)
            self.unsetCursor()
            self.update()
            return
        if self._drag_flash:
            x = int(event.position().x())
            dur = max(1, int(self._flash_drag_dur))
            at = max(0, min(dur - 1, self.x_to_ms(x) - int(self._flash_drag_start_ms)))
            self.flash_dragged.emit(self._flash_drag_clip, self._flash_drag_effect, at)
            self._drag_flash = False
            self._flash_drag_clip = ""
            self._flash_drag_effect = ""
            self._flash_drag_start_ms = 0
            self._flash_drag_dur = 0
            self.unsetCursor()
            self.update()
            return
        if self._drag_volume:
            y = int(event.position().y())
            if self._volume_clip_id:
                self.volume_dragged.emit(self._volume_clip_id, self._volume_from_y(y))
            self._drag_volume = False
            self._volume_clip_id = ""
            self.unsetCursor()
            return
        if self._drag_playhead:
            ms = max(0, min(self.x_to_ms(int(event.position().x())), self.project.total_duration_ms()))
            self.seek_requested.emit(ms)
            self.scrubbing_changed.emit(False)
            self._drag_playhead = False
        elif self._drag_clips:
            drop = self._drop_index
            ids = [c.id for c in self.project.selected_clips()]
            if not ids and self._pending_clip_id:
                ids = [self._pending_clip_id]
            if drop >= 0 and ids:
                self.project.reorder_clips(ids, drop)
            self._drag_clips = False
            self._drop_index = -1
            self._pending_clip_id = ""
        else:
            self._pending_clip_id = ""
            self._drop_index = -1
        x = int(event.position().x())
        y = int(event.position().y())
        if self._near_playhead(x) or y < RULER_H:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif self._clip_id_at_x(x):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._clear_flash_tip()
        if (
            not self._drag_playhead
            and not self._drag_volume
            and not self._drag_clips
            and not self._drag_mask
            and not self._drag_flash
            and not self._marquee
        ):
            self.unsetCursor()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        # Double-click places the playhead under the cursor.
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseDoubleClickEvent(event)
            return
        x = int(event.position().x())
        if x < GUTTER_W:
            return
        self._pending_clip_id = ""
        self._drag_clips = False
        self._drop_index = -1
        ms = max(0, min(self.x_to_ms(x), self.project.total_duration_ms()))
        self.seek_requested.emit(ms)
        self.update()
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        ad = event.angleDelta()
        pd = event.pixelDelta()
        dx = pd.x() if pd.x() != 0 else ad.x()
        dy = pd.y() if pd.y() != 0 else ad.y()

        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            zoom_delta = dy if dy != 0 else dx
            if zoom_delta == 0:
                return
            factor = 1.15 if zoom_delta > 0 else 1 / 1.15
            old = self._px_per_ms
            anchor_x = int(event.position().x())
            anchor_ms = self.x_to_ms(anchor_x)
            self._px_per_ms = self._clamp_px_per_ms(self._px_per_ms * factor)
            # Keep the time under the cursor stable while zooming.
            self._scroll_ms = anchor_ms - (anchor_x - GUTTER_W) / max(1e-9, self._px_per_ms)
            self._scroll_ms = max(0, self._scroll_ms)
            self._user_zoomed = True
            self.ensure_playhead_visible()
            if abs(self._px_per_ms - old) > 1e-12:
                self.update()
            event.accept()
            return

        if abs(dx) >= abs(dy) and dx != 0:
            pan = dx
        elif dy != 0:
            pan = dy
        else:
            return

        view_ms = int(self._usable_width() / max(1e-9, self._px_per_ms))
        if pd.x() != 0 or pd.y() != 0:
            ms_per_px = 1.0 / max(1e-9, self._px_per_ms)
            shift = int(-pan * ms_per_px)
        else:
            step = max(100, view_ms // 10)
            shift = -step if pan > 0 else step

        total = self.project.total_duration_ms()
        max_scroll = max(0, total - view_ms // 2)
        self._scroll_ms = max(0, min(max_scroll, self._scroll_ms + shift))
        self.update()
        event.accept()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime.hasUrls() or mime.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        paths: list[str] = []
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    paths.append(url.toLocalFile())
        elif mime.hasText():
            text = mime.text().strip()
            if text:
                paths.append(text)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
