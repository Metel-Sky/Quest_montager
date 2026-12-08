from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import uuid


def new_id() -> str:
    return uuid.uuid4().hex[:12]


MASK_TOP = "mask_top"
MASK_BOTTOM = "mask_bottom"
MASK_BOTH = "mask_both"
MASK_IMAGE = "mask_image"
FRAME_CROP = "frame_crop"  # scale / position video on black canvas
FRAME_AREA = "frame_area"  # classic content crop (select region → fill frame)
EFFECT_PHOTO_FLASH = "photo_flash"  # brief white photo-flash at at_ms within the clip

MASK_KIND_LABELS = {
    MASK_TOP: "Маска зверху",
    MASK_BOTTOM: "Маска знизу",
    MASK_BOTH: "Маска зверху і знизу",
    MASK_IMAGE: "Маска зображення",
    FRAME_CROP: "Масштаб кадру",
    FRAME_AREA: "Кроп області",
    EFFECT_PHOTO_FLASH: "Фотоспалах",
}

FRAME_MODE_AREA = "area"
FRAME_MODE_LAYOUT = "layout"

MASK_IMAGE_EXTENSIONS = {".png", ".svg"}

# Output screen presets (short label → pixel size). Three common *horizontal* frames.
CANVAS_ASPECT_PRESETS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),   # YouTube / TV / most video
    "4:3": (1440, 1080),    # classic
    "21:9": (2560, 1080),   # cinematic / ultrawide
}


def canvas_size_for_aspect(aspect: str) -> tuple[int, int] | None:
    """Return even (width, height) for a preset key, or None if aspect is empty/unknown."""
    key = str(aspect or "").strip()
    if not key:
        return None
    size = CANVAS_ASPECT_PRESETS.get(key)
    if size is None:
        return None
    w, h = int(size[0]), int(size[1])
    return (w - (w % 2), h - (h % 2))


def cover_layout_norm(
    src_w: float, src_h: float, canvas_w: float, canvas_h: float
) -> tuple[float, float, float, float]:
    """Normalized layout that covers the canvas without distorting the source."""
    sw = max(1.0, float(src_w))
    sh = max(1.0, float(src_h))
    cw = max(1.0, float(canvas_w))
    ch = max(1.0, float(canvas_h))
    scale = max(cw / sw, ch / sh)
    lw = (sw * scale) / cw
    lh = (sh * scale) / ch
    lx = (1.0 - lw) * 0.5
    ly = (1.0 - lh) * 0.5
    return (lx, ly, lw, lh)


def is_mask_kind(kind: str) -> bool:
    return kind in (MASK_TOP, MASK_BOTTOM, MASK_BOTH)


def is_image_mask_kind(kind: str) -> bool:
    return kind == MASK_IMAGE


def is_mask_image_path(path: str) -> bool:
    return Path(path).suffix.lower() in MASK_IMAGE_EXTENSIONS


def is_frame_area_kind(kind: str) -> bool:
    return kind == FRAME_AREA


def is_frame_layout_kind(kind: str) -> bool:
    return kind == FRAME_CROP


def is_framing_kind(kind: str) -> bool:
    return kind in (FRAME_AREA, FRAME_CROP)


def is_photo_flash_kind(kind: str) -> bool:
    return kind == EFFECT_PHOTO_FLASH


@dataclass
class MediaItem:
    path: str
    id: str = field(default_factory=new_id)
    preview_path: str = ""  # H.264 proxy for Qt preview; empty = use path
    cover_ms: int = 150  # frame used for media-bin poster

    @property
    def name(self) -> str:
        return Path(self.path).name

    def playable_path(self) -> str:
        return self.preview_path or self.path


@dataclass
class ClipEffect:
    """One applied effect on a timeline clip (e.g. letterbox / image mask)."""

    kind: str
    id: str = field(default_factory=new_id)
    enabled: bool = True
    mask_pct: float = 10.0  # % of frame height per bar (letterbox)
    image_path: str = ""  # PNG/SVG overlay for MASK_IMAGE
    # Normalized placement of image mask inside the video frame (0..1).
    image_x: float = 0.0
    image_y: float = 0.0
    image_w: float = 1.0
    image_h: float = 1.0
    # Timeline offset within the clip (ms) for timed effects like photo flash.
    at_ms: int = 0

    def label_uk(self) -> str:
        if self.kind == MASK_IMAGE and self.image_path:
            return f"Маска · {Path(self.image_path).name}"
        if self.kind == EFFECT_PHOTO_FLASH:
            sec = max(0, int(self.at_ms)) / 1000.0
            return f"Фотоспалах · {sec:.2f}s"
        return MASK_KIND_LABELS.get(self.kind, self.kind)

    def image_norm(self) -> tuple[float, float, float, float]:
        return (
            float(self.image_x),
            float(self.image_y),
            float(self.image_w),
            float(self.image_h),
        )

    def copy(self) -> ClipEffect:
        return ClipEffect(
            kind=self.kind,
            id=new_id(),
            enabled=self.enabled,
            mask_pct=self.mask_pct,
            image_path=self.image_path,
            image_x=self.image_x,
            image_y=self.image_y,
            image_w=self.image_w,
            image_h=self.image_h,
            at_ms=int(self.at_ms),
        )

    def clone_same_id(self) -> ClipEffect:
        return ClipEffect(
            kind=self.kind,
            id=self.id,
            enabled=self.enabled,
            mask_pct=self.mask_pct,
            image_path=self.image_path,
            image_x=self.image_x,
            image_y=self.image_y,
            image_w=self.image_w,
            image_h=self.image_h,
            at_ms=int(self.at_ms),
        )


@dataclass
class TimelineClip:
    source_path: str
    in_ms: int
    out_ms: int
    id: str = field(default_factory=new_id)
    speed_pct: int = 100
    volume_pct: int = 100
    muted: bool = False
    mirror: bool = False
    # Content crop (area): select a region inside the frame, then fill.
    crop_x: float = 0.0
    crop_y: float = 0.0
    crop_w: float = 1.0
    crop_h: float = 1.0
    # Canvas layout (scale): place/size the video on the black canvas.
    layout_x: float = 0.0
    layout_y: float = 0.0
    layout_w: float = 1.0
    layout_h: float = 1.0
    # Soft dissolve into the next timeline clip (0 = hard cut).
    transition_out_ms: int = 0
    effects: list[ClipEffect] = field(default_factory=list)

    def has_transition_out(self) -> bool:
        return int(self.transition_out_ms) >= 80

    def duration_ms(self) -> int:
        raw = max(0, self.out_ms - self.in_ms)
        if self.speed_pct <= 0:
            return raw
        return int(round(raw * 100 / self.speed_pct))

    def source_duration_ms(self) -> int:
        return max(0, self.out_ms - self.in_ms)

    def effect_by_id(self, effect_id: str) -> ClipEffect | None:
        for fx in self.effects:
            if fx.id == effect_id:
                return fx
        return None

    def mask_effects(self, *, enabled_only: bool = False) -> list[ClipEffect]:
        """Letterbox + image mask effects (not frame crop)."""
        out: list[ClipEffect] = []
        for fx in self.effects:
            if not (is_mask_kind(fx.kind) or is_image_mask_kind(fx.kind)):
                continue
            if enabled_only and not fx.enabled:
                continue
            out.append(fx)
        return out

    def has_mask(self, *, enabled_only: bool = False) -> bool:
        return bool(self.mask_effects(enabled_only=enabled_only))

    def photo_flash_effects(self, *, enabled_only: bool = False) -> list[ClipEffect]:
        out: list[ClipEffect] = []
        for fx in self.effects:
            if not is_photo_flash_kind(fx.kind):
                continue
            if enabled_only and not fx.enabled:
                continue
            out.append(fx)
        return out

    def has_photo_flash(self, *, enabled_only: bool = False) -> bool:
        return bool(self.photo_flash_effects(enabled_only=enabled_only))

    @staticmethod
    def _rect_non_identity(x: float, y: float, w: float, h: float) -> bool:
        return (
            abs(float(x)) > 0.0005
            or abs(float(y)) > 0.0005
            or abs(float(w) - 1.0) > 0.0005
            or abs(float(h) - 1.0) > 0.0005
        )

    def _crop_non_identity(self) -> bool:
        return self._rect_non_identity(self.crop_x, self.crop_y, self.crop_w, self.crop_h)

    def _layout_non_identity(self) -> bool:
        return self._rect_non_identity(
            self.layout_x, self.layout_y, self.layout_w, self.layout_h
        )

    def migrate_legacy_layout(self) -> None:
        """Old projects stored canvas layout in crop_*; move it to layout_*."""
        if self._layout_non_identity():
            return
        if any(e.kind == FRAME_AREA for e in self.effects):
            return  # crop_* is area-crop data
        if not self._crop_non_identity():
            return
        self.layout_x = float(self.crop_x)
        self.layout_y = float(self.crop_y)
        self.layout_w = float(self.crop_w)
        self.layout_h = float(self.crop_h)
        self.crop_x = 0.0
        self.crop_y = 0.0
        self.crop_w = 1.0
        self.crop_h = 1.0

    def has_area_framing(self) -> bool:
        self.migrate_legacy_layout()
        if not self._crop_non_identity():
            return False
        fx = next((e for e in self.effects if e.kind == FRAME_AREA), None)
        if fx is not None:
            return bool(fx.enabled)
        # No area effect → crop_* is not an area crop (layout uses layout_*).
        return False

    def has_layout_framing(self) -> bool:
        self.migrate_legacy_layout()
        if not self._layout_non_identity():
            return False
        fx = next((e for e in self.effects if e.kind == FRAME_CROP), None)
        if fx is not None:
            return bool(fx.enabled)
        return True

    def framing_mode(self) -> str | None:
        """Preferred edit tab: layout if present, else area."""
        if self.has_layout_framing():
            return FRAME_MODE_LAYOUT
        if self.has_area_framing():
            return FRAME_MODE_AREA
        return None

    def has_framing(self) -> bool:
        """True when area-crop and/or canvas-layout should be applied."""
        return self.has_area_framing() or self.has_layout_framing()

    def crop_norm(self) -> tuple[float, float, float, float]:
        return (
            float(self.crop_x),
            float(self.crop_y),
            float(self.crop_w),
            float(self.crop_h),
        )

    def layout_norm(self) -> tuple[float, float, float, float]:
        self.migrate_legacy_layout()
        return (
            float(self.layout_x),
            float(self.layout_y),
            float(self.layout_w),
            float(self.layout_h),
        )

    def area_norm(self) -> tuple[float, float, float, float]:
        self.migrate_legacy_layout()
        if self.has_area_framing():
            return self.crop_norm()
        return (0.0, 0.0, 1.0, 1.0)

    def copy(self) -> TimelineClip:
        return TimelineClip(
            source_path=self.source_path,
            in_ms=self.in_ms,
            out_ms=self.out_ms,
            id=new_id(),
            speed_pct=self.speed_pct,
            volume_pct=self.volume_pct,
            muted=self.muted,
            mirror=self.mirror,
            crop_x=self.crop_x,
            crop_y=self.crop_y,
            crop_w=self.crop_w,
            crop_h=self.crop_h,
            layout_x=self.layout_x,
            layout_y=self.layout_y,
            layout_w=self.layout_w,
            layout_h=self.layout_h,
            transition_out_ms=self.transition_out_ms,
            effects=[e.copy() for e in self.effects],
        )

    def clone_same_id(self) -> TimelineClip:
        return TimelineClip(
            source_path=self.source_path,
            in_ms=self.in_ms,
            out_ms=self.out_ms,
            id=self.id,
            speed_pct=self.speed_pct,
            volume_pct=self.volume_pct,
            muted=self.muted,
            mirror=self.mirror,
            crop_x=self.crop_x,
            crop_y=self.crop_y,
            crop_w=self.crop_w,
            crop_h=self.crop_h,
            layout_x=self.layout_x,
            layout_y=self.layout_y,
            layout_w=self.layout_w,
            layout_h=self.layout_h,
            transition_out_ms=self.transition_out_ms,
            effects=[e.clone_same_id() for e in self.effects],
        )
