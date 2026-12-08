from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from montager.models import (
    CANVAS_ASPECT_PRESETS,
    EFFECT_PHOTO_FLASH,
    FRAME_AREA,
    FRAME_CROP,
    FRAME_MODE_AREA,
    FRAME_MODE_LAYOUT,
    MASK_BOTH,
    MASK_BOTTOM,
    MASK_IMAGE,
    MASK_TOP,
    ClipEffect,
    MediaItem,
    TimelineClip,
    canvas_size_for_aspect,
    is_framing_kind,
    is_image_mask_kind,
    is_mask_kind,
    is_photo_flash_kind,
)


class Project(QObject):
    changed = Signal()
    playhead_changed = Signal(int)
    selection_changed = Signal(str)
    volume_changed = Signal(str, int)  # clip_id, volume_pct
    mask_changed = Signal(str)  # clip_id

    def __init__(self) -> None:
        super().__init__()
        self.sources: list[MediaItem] = []
        self.clips: list[TimelineClip] = []
        self.playhead_ms = 0
        self.selected_clip_id = ""
        self.selected_ids: list[str] = []
        # Left-clip id of the selected dissolve marker (mutually exclusive with clip selection).
        self.selected_transition_id = ""
        # Output screen: "" = source frame; else a key from CANVAS_ASPECT_PRESETS.
        self.canvas_aspect: str = ""
        self._clip_clipboard: list[TimelineClip] = []
        self._mask_clipboard: list[ClipEffect] = []
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []

    @staticmethod
    def _copy_source(item: MediaItem) -> MediaItem:
        return MediaItem(
            path=item.path,
            id=item.id,
            preview_path=item.preview_path,
            cover_ms=item.cover_ms,
        )

    def snapshot(self) -> tuple:
        # Structural copies — much cheaper than deepcopy on long timelines.
        return (
            [self._copy_source(s) for s in self.sources],
            [c.clone_same_id() for c in self.clips],
            self.playhead_ms,
            self.selected_clip_id,
            list(self.selected_ids),
            str(self.canvas_aspect or ""),
        )

    def restore(self, snap: tuple) -> None:
        canvas_aspect = ""
        if len(snap) >= 6:
            sources, clips, playhead, selected, selected_ids, canvas_aspect = snap
        elif len(snap) >= 5:
            sources, clips, playhead, selected, selected_ids = snap
        else:
            sources, clips, playhead, selected = snap
            selected_ids = [selected] if selected else []
        self.sources = [self._copy_source(s) for s in sources]
        self.clips = [c.clone_same_id() for c in clips]
        self.playhead_ms = playhead
        self.canvas_aspect = str(canvas_aspect or "")
        self._apply_selection(selected_ids, primary=selected)
        self.changed.emit()
        self.playhead_changed.emit(self.playhead_ms)
        self.selection_changed.emit(self.selected_clip_id)

    def canvas_pixel_size(self) -> tuple[int, int] | None:
        return canvas_size_for_aspect(self.canvas_aspect)

    def set_canvas_aspect(self, aspect: str, *, checkpoint: bool = True) -> None:
        """Set output screen preset ("" = use each clip's source frame).

        Per-clip crop/layout/masks stay intact — normalized framing still maps to
        the new screen, so editing clip B does not wipe clip A.
        """
        key = str(aspect or "").strip()
        if key and key not in CANVAS_ASPECT_PRESETS:
            return
        if key == (self.canvas_aspect or ""):
            return
        if checkpoint:
            self.checkpoint()
        self.canvas_aspect = key
        self.changed.emit()
        if self.clips:
            self.mask_changed.emit(self.clips[0].id)

    def checkpoint(self) -> None:
        self._undo.append(self.snapshot())
        self._redo.clear()
        if len(self._undo) > 80:
            self._undo = self._undo[-80:]

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        if not self._undo:
            return
        self._redo.append(self.snapshot())
        self.restore(self._undo.pop())

    def redo(self) -> None:
        if not self._redo:
            return
        self._undo.append(self.snapshot())
        self.restore(self._redo.pop())

    def total_duration_ms(self) -> int:
        return sum(c.duration_ms() for c in self.clips)

    def set_playhead(self, ms: int, *, emit: bool = True) -> None:
        ms = max(0, min(int(ms), max(0, self.total_duration_ms())))
        if ms == self.playhead_ms:
            return
        self.playhead_ms = ms
        if emit:
            self.playhead_changed.emit(ms)

    def _apply_selection(self, ids: list[str], *, primary: str | None = None) -> None:
        valid = {c.id for c in self.clips}
        cleaned = [i for i in ids if i in valid]
        # Preserve order, drop dupes
        seen: set[str] = set()
        ordered: list[str] = []
        for i in cleaned:
            if i not in seen:
                seen.add(i)
                ordered.append(i)
        self.selected_ids = ordered
        if primary and primary in seen:
            self.selected_clip_id = primary
        elif ordered:
            self.selected_clip_id = ordered[-1]
        else:
            self.selected_clip_id = ""
        if ordered:
            self.selected_transition_id = ""

    def set_selection(self, ids: list[str], *, primary: str | None = None) -> None:
        """Replace the multi-selection with ``ids`` (timeline order preserved)."""
        self._apply_selection(list(ids), primary=primary)
        if self.selected_ids:
            self.selected_transition_id = ""
        self.selection_changed.emit(self.selected_clip_id)

    def select_clip(self, clip_id: str, additive: bool = False) -> None:
        """Select a clip. With additive=True (Ctrl), toggle it in the multi-selection."""
        if not clip_id:
            if (
                not self.selected_ids
                and not self.selected_clip_id
                and not self.selected_transition_id
            ):
                return
            self._apply_selection([])
            self.selected_transition_id = ""
            self.selection_changed.emit(self.selected_clip_id)
            return
        if additive:
            ids = list(self.selected_ids)
            if not ids and self.selected_clip_id:
                ids = [self.selected_clip_id]
            if clip_id in ids:
                ids = [i for i in ids if i != clip_id]
                self._apply_selection(ids)
            else:
                ids.append(clip_id)
                self._apply_selection(ids, primary=clip_id)
            self.selection_changed.emit(self.selected_clip_id)
            return
        if (
            self.selected_clip_id == clip_id
            and self.selected_ids == [clip_id]
            and not self.selected_transition_id
        ):
            return
        self._apply_selection([clip_id], primary=clip_id)
        self.selection_changed.emit(self.selected_clip_id)

    def select_transition(self, clip_id: str) -> bool:
        """Select the dissolve owned by clip_id (clears clip selection)."""
        clip = self.clip_by_id(clip_id)
        if clip is None or not clip.has_transition_out():
            return False
        if self.selected_transition_id == clip_id and not self.selected_ids:
            self.selection_changed.emit(self.selected_clip_id)
            return True
        self._apply_selection([])
        self.selected_transition_id = clip_id
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def is_transition_selected(self, clip_id: str) -> bool:
        if not clip_id or self.selected_transition_id != clip_id:
            return False
        clip = self.clip_by_id(clip_id)
        if clip is None or not clip.has_transition_out():
            self.selected_transition_id = ""
            return False
        return True

    def is_selected(self, clip_id: str) -> bool:
        if not clip_id:
            return False
        if clip_id in self.selected_ids:
            return True
        return clip_id == self.selected_clip_id

    def selected_clips(self) -> list[TimelineClip]:
        ids = self.selected_ids or ([self.selected_clip_id] if self.selected_clip_id else [])
        id_set = set(ids)
        # Keep timeline order
        return [c for c in self.clips if c.id in id_set]

    def selected_clip(self) -> TimelineClip | None:
        if not self.selected_clip_id:
            return None
        for clip in self.clips:
            if clip.id == self.selected_clip_id:
                return clip
        return None

    def clip_at_playhead(self) -> tuple[TimelineClip | None, int, int]:
        """Return (clip, clip_index, offset_within_clip_timeline_ms)."""
        t = self.playhead_ms
        acc = 0
        for index, clip in enumerate(self.clips):
            dur = clip.duration_ms()
            if t < acc + dur or (index == len(self.clips) - 1 and t >= acc):
                return clip, index, max(0, t - acc)
            acc += dur
        return None, -1, 0

    def timeline_start_of(self, clip_id: str) -> int:
        acc = 0
        for clip in self.clips:
            if clip.id == clip_id:
                return acc
            acc += clip.duration_ms()
        return 0

    def add_source(self, path: str, *, checkpoint: bool = True) -> MediaItem | None:
        path = str(Path(path).resolve())
        if not Path(path).is_file():
            return None
        for item in self.sources:
            if item.path == path:
                return item
        if checkpoint:
            self.checkpoint()
        item = MediaItem(path=path)
        self.sources.append(item)
        self.changed.emit()
        return item

    @staticmethod
    def _paths_equal(a: str, b: str) -> bool:
        if a == b:
            return True
        try:
            return Path(a).resolve() == Path(b).resolve()
        except Exception:
            return False

    def remove_source(self, path: str) -> bool:
        """Remove a media-bin file and every timeline clip that uses it.

        Image masks that sat on removed video clips stay in Import Media.
        Removing an image from the bin only drops the bin entry (clip masks
        keep their file path on disk).
        """
        target = None
        for item in self.sources:
            if self._paths_equal(item.path, path):
                target = item
                break
        if target is None:
            return False
        self.checkpoint()
        removed_path = target.path
        # Harvest mask images from clips that will disappear with this video.
        keep_mask_paths: list[str] = []
        for clip in self.clips:
            if not self._paths_equal(clip.source_path, removed_path):
                continue
            for fx in clip.effects:
                if fx.kind == MASK_IMAGE:
                    ip = str(getattr(fx, "image_path", "") or "").strip()
                    if ip and Path(ip).is_file():
                        keep_mask_paths.append(str(Path(ip).resolve()))
        self.sources = [s for s in self.sources if s.id != target.id]
        self.clips = [
            c for c in self.clips if not self._paths_equal(c.source_path, removed_path)
        ]
        # Ensure harvested mask images remain visible in Import Media.
        existing = {str(Path(s.path).resolve()) for s in self.sources}
        for mp in keep_mask_paths:
            if mp in existing:
                continue
            if not Path(mp).is_file():
                continue
            self.sources.append(MediaItem(path=mp))
            existing.add(mp)
        remaining_ids = {c.id for c in self.clips}
        self.selected_ids = [i for i in self.selected_ids if i in remaining_ids]
        if self.selected_clip_id not in remaining_ids:
            self.selected_clip_id = self.selected_ids[0] if self.selected_ids else (
                self.clips[0].id if self.clips else ""
            )
            if self.selected_clip_id and self.selected_clip_id not in self.selected_ids:
                self.selected_ids = [self.selected_clip_id]
        self.set_playhead(min(self.playhead_ms, self.total_duration_ms()))
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def add_clip_from_source(self, path: str, duration_ms: int) -> TimelineClip:
        path = str(Path(path).resolve())
        self.checkpoint()
        self.add_source(path, checkpoint=False)
        clip = TimelineClip(source_path=path, in_ms=0, out_ms=max(1, duration_ms))
        self.clips.append(clip)
        self._apply_selection([clip.id], primary=clip.id)
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return clip

    def split_at_playhead(self) -> bool:
        clip, index, offset = self.clip_at_playhead()
        if clip is None or index < 0:
            return False
        if offset <= 0 or offset >= clip.duration_ms():
            return False
        # Map timeline offset back to source time accounting for speed.
        source_offset = int(round(offset * clip.speed_pct / 100))
        cut = clip.in_ms + source_offset
        if cut <= clip.in_ms or cut >= clip.out_ms:
            return False
        self.checkpoint()
        left = clip.clone_same_id()
        left.out_ms = cut
        left.transition_out_ms = 0  # transition belongs at the end that faces the next clip
        right = clip.copy()
        right.in_ms = cut
        right.transition_out_ms = clip.transition_out_ms
        self.clips[index : index + 1] = [left, right]
        self._apply_selection([right.id], primary=right.id)
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def trim_left_at_playhead(self) -> bool:
        clip, index, offset = self.clip_at_playhead()
        if clip is None or index < 0 or offset <= 0:
            return False
        if offset >= clip.duration_ms():
            return False
        source_offset = int(round(offset * clip.speed_pct / 100))
        new_in = clip.in_ms + source_offset
        if new_in >= clip.out_ms:
            return False
        self.checkpoint()
        start = self.timeline_start_of(clip.id)
        clip.in_ms = new_in
        self.playhead_ms = start
        self._apply_selection([clip.id], primary=clip.id)
        self.changed.emit()
        self.playhead_changed.emit(self.playhead_ms)
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def trim_right_at_playhead(self) -> bool:
        clip, index, offset = self.clip_at_playhead()
        if clip is None or index < 0:
            return False
        if offset <= 0:
            return False
        source_offset = int(round(offset * clip.speed_pct / 100))
        new_out = clip.in_ms + source_offset
        if new_out <= clip.in_ms:
            return False
        self.checkpoint()
        clip.out_ms = new_out
        # Stay on this clip's first frame so preview doesn't go black past out.
        self.playhead_ms = self.timeline_start_of(clip.id)
        self._apply_selection([clip.id], primary=clip.id)
        self.changed.emit()
        self.playhead_changed.emit(self.playhead_ms)
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def delete_selected(self) -> bool:
        if self.selected_transition_id:
            tid = self.selected_transition_id
            self.clear_transition_out(tid)
            return True
        ids = {c.id for c in self.selected_clips()}
        if not ids:
            clip, _, _ = self.clip_at_playhead()
            if clip is None:
                return False
            ids = {clip.id}
        self.checkpoint()
        self.clips = [c for c in self.clips if c.id not in ids]
        self.selected_transition_id = ""
        if self.clips:
            self._apply_selection([self.clips[0].id], primary=self.clips[0].id)
        else:
            self._apply_selection([])
        self.set_playhead(min(self.playhead_ms, self.total_duration_ms()))
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def clip_index(self, clip_id: str) -> int:
        for i, clip in enumerate(self.clips):
            if clip.id == clip_id:
                return i
        return -1

    def reorder_clips(self, clip_ids: list[str], insert_before: int) -> bool:
        """Move clips (timeline order preserved) so they sit starting at insert_before."""
        id_set = {i for i in clip_ids if i}
        if not id_set:
            return False
        moving = [c for c in self.clips if c.id in id_set]
        if not moving:
            return False
        old_ids = [c.id for c in self.clips]
        remaining = [c for c in self.clips if c.id not in id_set]
        # Adjust target index after removing clips that sat before it.
        adj = insert_before
        for i, c in enumerate(self.clips):
            if c.id in id_set and i < insert_before:
                adj -= 1
        adj = max(0, min(len(remaining), adj))
        new_clips = remaining[:adj] + moving + remaining[adj:]
        if [c.id for c in new_clips] == old_ids:
            return False
        self.checkpoint()
        self.clips = new_clips
        self._apply_selection([c.id for c in moving], primary=moving[-1].id)
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def copy_selected(self) -> bool:
        clips = self.selected_clips()
        if not clips:
            clip, _, _ = self.clip_at_playhead()
            if clip is None:
                return False
            clips = [clip]
        # Templates on the internal clipboard; paste can repeat many times.
        self._clip_clipboard = [c.copy() for c in clips]
        return True

    def has_clipboard(self) -> bool:
        return bool(self._clip_clipboard)

    def paste_clipboard(self, times: int = 1) -> bool:
        """Paste the copied clip(s) `times` times after the current selection."""
        if not self._clip_clipboard:
            return False
        times = max(1, int(times))
        self.checkpoint()
        # Insert after the rightmost selected clip (timeline order).
        selected = self.selected_clips()
        if selected:
            idx = max(self.clip_index(c.id) for c in selected)
        else:
            idx = self.clip_index(self.selected_clip_id)
        insert_at = len(self.clips) if idx < 0 else idx + 1
        new_ids: list[str] = []
        for _ in range(times):
            for template in self._clip_clipboard:
                new_clip = template.copy()
                self.clips.insert(insert_at, new_clip)
                insert_at += 1
                new_ids.append(new_clip.id)
        if new_ids:
            self._apply_selection(new_ids, primary=new_ids[-1])
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def duplicate_selected(self, times: int = 1) -> bool:
        """Copy the selected clip and immediately paste it `times` times (loop)."""
        if not self.copy_selected():
            return False
        return self.paste_clipboard(times=times)

    def toggle_mirror_selected(self) -> bool:
        """Flip mirror on the timeline selection only."""
        clips = self.selected_clips()
        if not clips:
            return False
        self.checkpoint()
        target = not clips[0].mirror
        for clip in clips:
            clip.mirror = target
        self.changed.emit()
        return True

    def toggle_mirror_all(self) -> bool:
        """Flip mirror on every clip (whole project / full video)."""
        if not self.clips:
            return False
        self.checkpoint()
        target = not self.clips[0].mirror
        for clip in self.clips:
            clip.mirror = target
        self.changed.emit()
        return True

    def clip_by_id(self, clip_id: str) -> TimelineClip | None:
        for clip in self.clips:
            if clip.id == clip_id:
                return clip
        return None

    def set_clip_volume(self, clip_id: str, pct: int, *, checkpoint: bool = True) -> None:
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return
        pct = max(0, min(200, int(pct)))
        if clip.volume_pct == pct and clip.muted == (pct == 0):
            return
        if checkpoint:
            self.checkpoint()
        clip.volume_pct = pct
        clip.muted = pct == 0
        self.volume_changed.emit(clip.id, pct)
        if checkpoint:
            self.changed.emit()

    def set_selected_volume(self, pct: int) -> None:
        clip = self.selected_clip()
        if clip is None:
            return
        self.set_clip_volume(clip.id, pct, checkpoint=True)

    def set_selected_muted(self, muted: bool) -> None:
        """Mute = volume 0; unmute restores 100% if volume was zero."""
        clip = self.selected_clip()
        if clip is None:
            return
        if muted:
            self.set_clip_volume(clip.id, 0, checkpoint=True)
            return
        # Unmute: clear flag and restore audible level.
        target = 100 if int(clip.volume_pct) <= 0 else int(clip.volume_pct)
        if not clip.muted and clip.volume_pct == target:
            return
        self.set_clip_volume(clip.id, target, checkpoint=True)

    def set_selected_speed(self, pct: int) -> None:
        clip = self.selected_clip()
        if clip is None:
            return
        pct = max(25, min(400, int(pct)))
        if clip.speed_pct == pct:
            return
        self.checkpoint()
        # Keep playhead anchored near clip start.
        start = self.timeline_start_of(clip.id)
        clip.speed_pct = pct
        self.playhead_ms = min(self.playhead_ms, start + clip.duration_ms())
        self.changed.emit()
        self.playhead_changed.emit(self.playhead_ms)

    def set_selected_crop(
        self,
        *,
        crop_x: float,
        crop_y: float,
        crop_w: float,
        crop_h: float,
        mode: str = FRAME_MODE_LAYOUT,
        checkpoint: bool = True,
        clip_id: str | None = None,
    ) -> None:
        """Apply framing rect to a clip (selected by default).

        ``mode``:
        - ``area`` — canvas crop window (stored in crop_*; may leave 0..1)
        - ``layout`` — scale/position on canvas (stored in layout_*)

        The other framing kind is kept so scale + area can coexist.
        """
        clip = self.clip_by_id(clip_id) if clip_id else self.selected_clip()
        if clip is None:
            return
        clip.migrate_legacy_layout()
        mode = FRAME_MODE_AREA if mode == FRAME_MODE_AREA else FRAME_MODE_LAYOUT
        # Same canvas-space limits for area + layout (crop may cover empty canvas).
        w = max(0.08, min(3.0, float(crop_w)))
        h = max(0.08, min(3.0, float(crop_h)))
        x = max(-2.0, min(2.0, float(crop_x)))
        y = max(-2.0, min(2.0, float(crop_y)))
        if (
            abs(x) < 0.0005
            and abs(y) < 0.0005
            and abs(w - 1.0) < 0.0005
            and abs(h - 1.0) < 0.0005
        ):
            x, y, w, h = 0.0, 0.0, 1.0, 1.0
        kind = FRAME_AREA if mode == FRAME_MODE_AREA else FRAME_CROP
        if mode == FRAME_MODE_AREA:
            cur = (clip.crop_x, clip.crop_y, clip.crop_w, clip.crop_h)
        else:
            cur = (clip.layout_x, clip.layout_y, clip.layout_w, clip.layout_h)
        same_rect = (
            abs(cur[0] - x) < 0.0005
            and abs(cur[1] - y) < 0.0005
            and abs(cur[2] - w) < 0.0005
            and abs(cur[3] - h) < 0.0005
        )
        has_kind = any(e.kind == kind for e in clip.effects)
        identity = x == 0.0 and y == 0.0 and w == 1.0 and h == 1.0
        if same_rect and ((has_kind and not identity) or (not has_kind and identity)):
            return
        if checkpoint:
            self.checkpoint()
        if mode == FRAME_MODE_AREA:
            clip.crop_x, clip.crop_y, clip.crop_w, clip.crop_h = x, y, w, h
        else:
            clip.layout_x, clip.layout_y, clip.layout_w, clip.layout_h = x, y, w, h
        # Keep the effect row so uncheck/✕ can manage state; values stay on disable.
        existing = next((e for e in clip.effects if e.kind == kind), None)
        if existing is None:
            clip.effects.append(ClipEffect(kind=kind, enabled=True))
        else:
            existing.enabled = True
        self.changed.emit()
        self.mask_changed.emit(clip.id)

    def clear_selected_crop(self, *, checkpoint: bool = True) -> None:
        clip = self.selected_clip()
        if clip is None:
            return
        clip.migrate_legacy_layout()
        if (
            not clip._crop_non_identity()
            and not clip._layout_non_identity()
            and not any(is_framing_kind(e.kind) for e in clip.effects)
        ):
            return
        if checkpoint:
            self.checkpoint()
        clip.crop_x = 0.0
        clip.crop_y = 0.0
        clip.crop_w = 1.0
        clip.crop_h = 1.0
        clip.layout_x = 0.0
        clip.layout_y = 0.0
        clip.layout_w = 1.0
        clip.layout_h = 1.0
        clip.effects = [e for e in clip.effects if not is_framing_kind(e.kind)]
        self.changed.emit()
        self.mask_changed.emit(clip.id)

    def ensure_crop_effect(self, clip: TimelineClip) -> None:
        """If clip has framing data but no matching effect row, attach one."""
        clip.migrate_legacy_layout()
        if clip._crop_non_identity() and not any(e.kind == FRAME_AREA for e in clip.effects):
            clip.effects.append(ClipEffect(kind=FRAME_AREA, enabled=True))
        if clip._layout_non_identity() and not any(e.kind == FRAME_CROP for e in clip.effects):
            clip.effects.append(ClipEffect(kind=FRAME_CROP, enabled=True))

    def ensure_framing_effect(self, mode: str, *, checkpoint: bool = True) -> str | None:
        """Make sure Кроп/Масштаб appears in Overlay Effects immediately."""
        clip = self.selected_clip()
        if clip is None:
            return None
        clip.migrate_legacy_layout()
        mode = FRAME_MODE_AREA if mode == FRAME_MODE_AREA else FRAME_MODE_LAYOUT
        kind = FRAME_AREA if mode == FRAME_MODE_AREA else FRAME_CROP
        existing = next((e for e in clip.effects if e.kind == kind), None)
        if existing is not None:
            if not existing.enabled:
                if checkpoint:
                    self.checkpoint()
                existing.enabled = True
                self.changed.emit()
                self.mask_changed.emit(clip.id)
            return existing.id
        if checkpoint:
            self.checkpoint()
        fx = ClipEffect(kind=kind, enabled=True)
        clip.effects.append(fx)
        self.changed.emit()
        self.mask_changed.emit(clip.id)
        return fx.id

    @staticmethod
    def _effects_compatible(a: TimelineClip, b: TimelineClip) -> bool:
        if len(a.effects) != len(b.effects):
            return False
        for ea, eb in zip(a.effects, b.effects):
            if (
                ea.kind != eb.kind
                or ea.enabled != eb.enabled
                or abs(ea.mask_pct - eb.mask_pct) > 0.05
                or (ea.image_path or "") != (eb.image_path or "")
                or abs(float(getattr(ea, "image_x", 0.0)) - float(getattr(eb, "image_x", 0.0))) > 0.0005
                or abs(float(getattr(ea, "image_y", 0.0)) - float(getattr(eb, "image_y", 0.0))) > 0.0005
                or abs(float(getattr(ea, "image_w", 1.0)) - float(getattr(eb, "image_w", 1.0))) > 0.0005
                or abs(float(getattr(ea, "image_h", 1.0)) - float(getattr(eb, "image_h", 1.0))) > 0.0005
            ):
                return False
        return True

    def add_mask_effect(self, kind: str) -> str | None:
        """Add a mask effect to the selected clip. Returns effect id or None."""
        clip = self.selected_clip()
        if clip is None:
            return None
        kind_map = {"top": MASK_TOP, "bottom": MASK_BOTTOM, "both": MASK_BOTH}
        kind = kind_map.get(kind, kind)
        if kind not in (MASK_TOP, MASK_BOTTOM, MASK_BOTH):
            return None
        # One of each kind — if exists, select/enable it
        for fx in clip.effects:
            if fx.kind == kind:
                self.checkpoint()
                fx.enabled = True
                self.changed.emit()
                self.mask_changed.emit(clip.id)
                return fx.id
        self.checkpoint()
        fx = ClipEffect(kind=kind, enabled=True, mask_pct=10.0)
        clip.effects.append(fx)
        self.changed.emit()
        self.mask_changed.emit(clip.id)
        return fx.id

    def add_photo_flash_effect(self) -> str | None:
        """Add another photo-flash marker on the selected (or playhead) clip."""
        clip = self.selected_clip()
        local_ms = 0
        if clip is None:
            clip, _, local_ms = self.clip_at_playhead()
        else:
            # Prefer playhead position inside this clip when adding.
            cur, _, local = self.clip_at_playhead()
            if cur is not None and cur.id == clip.id:
                local_ms = local
        if clip is None:
            return None
        self.select_clip(clip.id)
        dur = max(0, clip.duration_ms())
        at_ms = max(0, min(int(local_ms), max(0, dur - 1)))
        # Nudge if another flash already sits on the same millisecond.
        taken = {
            int(getattr(fx, "at_ms", 0) or 0)
            for fx in clip.effects
            if is_photo_flash_kind(fx.kind)
        }
        if at_ms in taken and dur > 1:
            for delta in range(1, min(dur, 40)):
                for candidate in (at_ms + delta, at_ms - delta):
                    if 0 <= candidate < dur and candidate not in taken:
                        at_ms = candidate
                        break
                else:
                    continue
                break
        self.checkpoint()
        fx = ClipEffect(kind=EFFECT_PHOTO_FLASH, enabled=True, at_ms=at_ms)
        clip.effects.append(fx)
        self.changed.emit()
        self.mask_changed.emit(clip.id)
        return fx.id

    def set_photo_flash_at_ms(
        self, clip_id: str, effect_id: str, at_ms: int, *, checkpoint: bool = False
    ) -> None:
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return
        fx = clip.effect_by_id(effect_id)
        if fx is None or not is_photo_flash_kind(fx.kind):
            return
        dur = max(0, clip.duration_ms())
        next_at = max(0, min(int(at_ms), max(0, dur - 1)))
        if int(getattr(fx, "at_ms", 0) or 0) == next_at:
            return
        if checkpoint:
            self.checkpoint()
        fx.at_ms = next_at
        self.changed.emit()
        self.mask_changed.emit(clip.id)

    def add_image_mask_effect(
        self,
        image_path: str,
        *,
        norm: tuple[float, float, float, float] | None = None,
    ) -> str | None:
        """Overlay a PNG/SVG mask on the selected (or playhead) clip.

        ``norm`` is (x, y, w, h) on the canvas. When omitted, defaults to full frame.
        """
        path = str(image_path or "").strip()
        if not path or not Path(path).is_file():
            return None
        clip = self.selected_clip()
        if clip is None:
            clip, _, _ = self.clip_at_playhead()
        if clip is None:
            return None
        self.select_clip(clip.id)
        self.checkpoint()
        # Keep the mask file in Import Media together with this edit.
        resolved = str(Path(path).resolve())
        if not any(self._paths_equal(s.path, resolved) for s in self.sources):
            self.sources.append(MediaItem(path=resolved))
        if norm is not None:
            nx, ny, nw, nh = (
                float(norm[0]),
                float(norm[1]),
                float(norm[2]),
                float(norm[3]),
            )
        else:
            nx, ny, nw, nh = 0.0, 0.0, 1.0, 1.0
        existing = next((e for e in clip.effects if e.kind == MASK_IMAGE), None)
        if existing is not None:
            existing.enabled = True
            existing.image_path = path
            # New file → place at the provided natural size (or keep old if none).
            if norm is not None:
                existing.image_x = nx
                existing.image_y = ny
                existing.image_w = nw
                existing.image_h = nh
            self.changed.emit()
            self.mask_changed.emit(clip.id)
            return existing.id
        fx = ClipEffect(
            kind=MASK_IMAGE,
            enabled=True,
            image_path=path,
            image_x=nx,
            image_y=ny,
            image_w=nw,
            image_h=nh,
        )
        clip.effects.append(fx)
        self.changed.emit()
        self.mask_changed.emit(clip.id)
        return fx.id

    def set_effect_image_rect(
        self,
        clip_id: str,
        effect_id: str,
        *,
        image_x: float,
        image_y: float,
        image_w: float,
        image_h: float,
        checkpoint: bool = True,
    ) -> None:
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return
        fx = clip.effect_by_id(effect_id)
        if fx is None or fx.kind != MASK_IMAGE:
            return
        w = max(0.02, min(4.0, float(image_w)))
        h = max(0.02, min(4.0, float(image_h)))
        # May extend beyond the video frame (negative / >1).
        x = max(-2.0, min(2.0, float(image_x)))
        y = max(-2.0, min(2.0, float(image_y)))
        if (
            abs(fx.image_x - x) < 0.0005
            and abs(fx.image_y - y) < 0.0005
            and abs(fx.image_w - w) < 0.0005
            and abs(fx.image_h - h) < 0.0005
        ):
            return
        if checkpoint:
            self.checkpoint()
        fx.image_x = x
        fx.image_y = y
        fx.image_w = w
        fx.image_h = h
        self.mask_changed.emit(clip.id)
        if checkpoint:
            self.changed.emit()

    def set_effect_enabled(self, clip_id: str, effect_id: str, enabled: bool) -> None:
        """Toggle effect on/off — keeps the row in the effects list."""
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return
        fx = clip.effect_by_id(effect_id)
        if fx is None or fx.enabled == enabled:
            return
        self.checkpoint()
        fx.enabled = bool(enabled)
        self.changed.emit()
        self.mask_changed.emit(clip.id)

    def remove_effect(self, clip_id: str, effect_id: str) -> bool:
        """Permanently remove an effect from the clip."""
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return False
        fx = clip.effect_by_id(effect_id)
        if fx is None:
            return False
        self.checkpoint()
        if fx.kind == FRAME_AREA:
            clip.crop_x = 0.0
            clip.crop_y = 0.0
            clip.crop_w = 1.0
            clip.crop_h = 1.0
        elif fx.kind == FRAME_CROP:
            clip.layout_x = 0.0
            clip.layout_y = 0.0
            clip.layout_w = 1.0
            clip.layout_h = 1.0
        clip.effects = [e for e in clip.effects if e.id != effect_id]
        self.changed.emit()
        self.mask_changed.emit(clip.id)
        return True

    @staticmethod
    def _is_transferable_mask(fx: ClipEffect) -> bool:
        return is_mask_kind(fx.kind) or is_image_mask_kind(fx.kind)

    def transfer_mask_effects(
        self, from_clip_id: str, to_clip_id: str, *, copy: bool = False
    ) -> bool:
        """Move or copy letterbox/image masks from one clip onto another."""
        src = self.clip_by_id(from_clip_id)
        dst = self.clip_by_id(to_clip_id)
        if src is None or dst is None or src.id == dst.id:
            return False
        masks = [e for e in src.effects if self._is_transferable_mask(e)]
        if not masks:
            return False
        self.checkpoint()
        payload = [e.copy() for e in masks]
        if not copy:
            src.effects = [e for e in src.effects if not self._is_transferable_mask(e)]
        for fx in payload:
            if fx.kind == MASK_IMAGE:
                dst.effects = [e for e in dst.effects if e.kind != MASK_IMAGE]
            else:
                dst.effects = [e for e in dst.effects if e.kind != fx.kind]
            dst.effects.append(fx)
        self.select_clip(dst.id)
        self.changed.emit()
        self.mask_changed.emit(dst.id)
        if not copy:
            self.mask_changed.emit(src.id)
        return True

    def copy_masks_to_clipboard(self, clip_id: str) -> bool:
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return False
        masks = [e.copy() for e in clip.effects if self._is_transferable_mask(e)]
        if not masks:
            return False
        self._mask_clipboard = masks
        return True

    def has_mask_clipboard(self) -> bool:
        return bool(self._mask_clipboard)

    def paste_masks_from_clipboard(self, clip_id: str) -> bool:
        clip = self.clip_by_id(clip_id)
        if clip is None or not self._mask_clipboard:
            return False
        self.checkpoint()
        for src_fx in self._mask_clipboard:
            fx = src_fx.copy()
            if fx.kind == MASK_IMAGE:
                clip.effects = [e for e in clip.effects if e.kind != MASK_IMAGE]
            else:
                clip.effects = [e for e in clip.effects if e.kind != fx.kind]
            clip.effects.append(fx)
        self.select_clip(clip.id)
        self.changed.emit()
        self.mask_changed.emit(clip.id)
        return True

    def add_transition_at_next_join(self, duration_ms: int = 500) -> int:
        """Add a soft dissolve at the next join that does not already have one.

        Returns 1-based join index (1 = between clips 1–2), or 0 if none available.
        """
        if len(self.clips) < 2:
            return 0
        for i in range(len(self.clips) - 1):
            left = self.clips[i]
            right = self.clips[i + 1]
            if left.has_transition_out():
                continue
            max_t = min(left.duration_ms() // 2, right.duration_ms() // 2, 2000)
            if max_t < 80:
                continue
            dur = max(80, min(int(duration_ms), max_t))
            self.checkpoint()
            left.transition_out_ms = dur
            # Last clip never keeps an outgoing transition.
            self.clips[-1].transition_out_ms = 0
            self.changed.emit()
            return i + 1
        return 0

    def add_transition_between_first(self, duration_ms: int = 500) -> bool:
        """Backward-compatible wrapper: add at the next free join."""
        return self.add_transition_at_next_join(duration_ms) > 0

    def clear_transition_out(self, clip_id: str) -> None:
        clip = self.clip_by_id(clip_id)
        if clip is None or clip.transition_out_ms <= 0:
            return
        self.checkpoint()
        clip.transition_out_ms = 0
        if self.selected_transition_id == clip_id:
            self.selected_transition_id = ""
            self.selection_changed.emit(self.selected_clip_id)
        self.changed.emit()

    def move_transition_to_join(self, from_clip_id: str, left_index: int) -> bool:
        """Move an outgoing dissolve to the join after clips[left_index]."""
        if left_index < 0 or left_index >= len(self.clips) - 1:
            return False
        src = self.clip_by_id(from_clip_id)
        if src is None or not src.has_transition_out():
            return False
        dest = self.clips[left_index]
        if dest.id == src.id:
            return True
        left = dest
        right = self.clips[left_index + 1]
        max_t = min(left.duration_ms() // 2, right.duration_ms() // 2, 2000)
        if max_t < 80:
            return False
        dur = max(80, min(int(src.transition_out_ms), max_t))
        self.checkpoint()
        src.transition_out_ms = 0
        left.transition_out_ms = dur
        self.clips[-1].transition_out_ms = 0
        if self.selected_transition_id == from_clip_id:
            self.selected_transition_id = left.id
            self.selection_changed.emit(self.selected_clip_id)
        self.changed.emit()
        return True

    def set_effect_mask_pct(
        self, clip_id: str, effect_id: str, pct: float, *, checkpoint: bool = True
    ) -> None:
        clip = self.clip_by_id(clip_id)
        if clip is None:
            return
        fx = clip.effect_by_id(effect_id)
        if fx is None:
            return
        pct = max(1.0, min(45.0, float(pct)))
        if abs(fx.mask_pct - pct) < 0.05:
            return
        if checkpoint:
            self.checkpoint()
        fx.mask_pct = pct
        self.mask_changed.emit(clip.id)
        if checkpoint:
            self.changed.emit()

    def _can_merge_pair(self, left: TimelineClip, right: TimelineClip) -> bool:
        """True only for contiguous cuts of the same source (no gap in between)."""
        if left.source_path != right.source_path:
            return False
        if left.speed_pct != right.speed_pct or left.mirror != right.mirror:
            return False
        if (
            abs(left.crop_x - right.crop_x) > 0.0005
            or abs(left.crop_y - right.crop_y) > 0.0005
            or abs(left.crop_w - right.crop_w) > 0.0005
            or abs(left.crop_h - right.crop_h) > 0.0005
            or abs(left.layout_x - right.layout_x) > 0.0005
            or abs(left.layout_y - right.layout_y) > 0.0005
            or abs(left.layout_w - right.layout_w) > 0.0005
            or abs(left.layout_h - right.layout_h) > 0.0005
        ):
            return False
        if not self._effects_compatible(left, right):
            return False
        if int(left.transition_out_ms) > 0:
            return False
        # Allow 1ms rounding slack from split math — never span a real gap.
        return abs(right.in_ms - left.out_ms) <= 1

    def merge_with_next(self) -> bool:
        """Merge selected clip with the next timeline neighbor, if source-contiguous."""
        selected = self.selected_clips()
        if len(selected) >= 2:
            return self.merge_selected_chain()
        clip = self.selected_clip()
        if clip is None:
            return False
        index = self.clip_index(clip.id)
        if index < 0 or index >= len(self.clips) - 1:
            return False
        nxt = self.clips[index + 1]
        if not self._can_merge_pair(clip, nxt):
            return False
        self.checkpoint()
        clip.out_ms = max(clip.out_ms, nxt.out_ms)
        del self.clips[index + 1]
        self._apply_selection([clip.id], primary=clip.id)
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def merge_selected_chain(self) -> bool:
        """Merge 2+ selected clips if they form one contiguous same-source chain on the timeline."""
        selected = self.selected_clips()  # timeline order
        if len(selected) < 2:
            return False
        indices = [self.clip_index(c.id) for c in selected]
        if any(i < 0 for i in indices):
            return False
        start = indices[0]
        if indices != list(range(start, start + len(indices))):
            return False
        for left, right in zip(selected, selected[1:]):
            if not self._can_merge_pair(left, right):
                return False
        self.checkpoint()
        first = selected[0]
        first.out_ms = max(c.out_ms for c in selected)
        drop = {c.id for c in selected[1:]}
        self.clips = [c for c in self.clips if c.id not in drop]
        self._apply_selection([first.id], primary=first.id)
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True

    def unmerge_selected(self) -> bool:
        """Split selected clip in half (source midpoint) — simple unmerge."""
        clip = self.selected_clip()
        if clip is None:
            return False
        mid = (clip.in_ms + clip.out_ms) // 2
        if mid <= clip.in_ms or mid >= clip.out_ms:
            return False
        index = next((i for i, c in enumerate(self.clips) if c.id == clip.id), -1)
        if index < 0:
            return False
        self.checkpoint()
        left = clip.clone_same_id()
        left.out_ms = mid
        right = clip.copy()
        right.in_ms = mid
        self.clips[index : index + 1] = [left, right]
        self._apply_selection([left.id], primary=left.id)
        self.changed.emit()
        self.selection_changed.emit(self.selected_clip_id)
        return True
