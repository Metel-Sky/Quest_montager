from __future__ import annotations

import json
import os
from pathlib import Path

from montager.models import ClipEffect, MediaItem, TimelineClip
from montager.project import Project

SESSION_VERSION = 1


def session_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    folder = Path(base) / "MontagerQuest"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "last_session.json"


def _effect_to_dict(fx: ClipEffect) -> dict:
    return {
        "kind": fx.kind,
        "id": fx.id,
        "enabled": bool(fx.enabled),
        "mask_pct": float(fx.mask_pct),
        "image_path": str(fx.image_path or ""),
        "image_x": float(fx.image_x),
        "image_y": float(fx.image_y),
        "image_w": float(fx.image_w),
        "image_h": float(fx.image_h),
        "at_ms": int(getattr(fx, "at_ms", 0) or 0),
    }


def _effect_from_dict(data: dict) -> ClipEffect | None:
    kind = str(data.get("kind") or "")
    if not kind:
        return None
    kwargs: dict = dict(
        kind=kind,
        enabled=bool(data.get("enabled", True)),
        mask_pct=float(data.get("mask_pct", 10.0) or 10.0),
        image_path=str(data.get("image_path") or ""),
        image_x=float(data.get("image_x", 0.0) or 0.0),
        image_y=float(data.get("image_y", 0.0) or 0.0),
        image_w=float(data.get("image_w", 1.0) or 1.0),
        image_h=float(data.get("image_h", 1.0) or 1.0),
        at_ms=int(data.get("at_ms", 0) or 0),
    )
    eid = str(data.get("id") or "")
    if eid:
        kwargs["id"] = eid
    return ClipEffect(**kwargs)


def _clip_to_dict(clip: TimelineClip) -> dict:
    return {
        "id": clip.id,
        "source_path": str(Path(clip.source_path).resolve())
        if clip.source_path
        else "",
        "in_ms": int(clip.in_ms),
        "out_ms": int(clip.out_ms),
        "speed_pct": int(clip.speed_pct),
        "volume_pct": int(clip.volume_pct),
        "muted": bool(clip.muted),
        "mirror": bool(clip.mirror),
        "crop_x": float(clip.crop_x),
        "crop_y": float(clip.crop_y),
        "crop_w": float(clip.crop_w),
        "crop_h": float(clip.crop_h),
        "layout_x": float(clip.layout_x),
        "layout_y": float(clip.layout_y),
        "layout_w": float(clip.layout_w),
        "layout_h": float(clip.layout_h),
        "transition_out_ms": int(clip.transition_out_ms),
        "effects": [_effect_to_dict(e) for e in clip.effects],
    }


def _clip_from_dict(data: dict) -> TimelineClip | None:
    src = str(data.get("source_path") or "")
    if not src:
        return None
    effects: list[ClipEffect] = []
    for raw in data.get("effects") or []:
        if not isinstance(raw, dict):
            continue
        fx = _effect_from_dict(raw)
        if fx is None:
            continue
        # Drop image masks whose file disappeared.
        if fx.image_path and not Path(fx.image_path).is_file():
            continue
        effects.append(fx)
    cid = str(data.get("id") or "")
    kwargs = dict(
        source_path=src,
        in_ms=int(data.get("in_ms", 0) or 0),
        out_ms=int(data.get("out_ms", 0) or 0),
        speed_pct=int(data.get("speed_pct", 100) or 100),
        volume_pct=int(data.get("volume_pct", 100) or 100),
        muted=bool(data.get("muted", False)),
        mirror=bool(data.get("mirror", False)),
        crop_x=float(data.get("crop_x", 0.0) or 0.0),
        crop_y=float(data.get("crop_y", 0.0) or 0.0),
        crop_w=float(data.get("crop_w", 1.0) or 1.0),
        crop_h=float(data.get("crop_h", 1.0) or 1.0),
        layout_x=float(data.get("layout_x", 0.0) or 0.0),
        layout_y=float(data.get("layout_y", 0.0) or 0.0),
        layout_w=float(data.get("layout_w", 1.0) or 1.0),
        layout_h=float(data.get("layout_h", 1.0) or 1.0),
        transition_out_ms=int(data.get("transition_out_ms", 0) or 0),
        effects=effects,
    )
    if cid:
        kwargs["id"] = cid
    return TimelineClip(**kwargs)


def _source_to_dict(item: MediaItem) -> dict:
    path = str(Path(item.path).resolve()) if item.path else ""
    preview = str(item.preview_path or "")
    if preview and not Path(preview).is_file():
        preview = ""
    return {
        "id": item.id,
        "path": path,
        "preview_path": preview,
        "cover_ms": int(item.cover_ms),
    }


def _source_from_dict(data: dict) -> MediaItem | None:
    path = str(data.get("path") or "")
    if not path or not Path(path).is_file():
        return None
    preview = str(data.get("preview_path") or "")
    if preview and not Path(preview).is_file():
        preview = ""
    sid = str(data.get("id") or "")
    kwargs = dict(
        path=path,
        preview_path=preview,
        cover_ms=int(data.get("cover_ms", 150) or 150),
    )
    if sid:
        kwargs["id"] = sid
    return MediaItem(**kwargs)


def project_to_dict(
    project: Project,
    *,
    timeline_px_per_ms: float | None = None,
    timeline_scroll_ms: int | None = None,
    timeline_user_zoomed: bool | None = None,
) -> dict:
    return {
        "version": SESSION_VERSION,
        "canvas_aspect": str(project.canvas_aspect or ""),
        "playhead_ms": int(project.playhead_ms),
        "selected_clip_id": str(project.selected_clip_id or ""),
        "selected_ids": list(project.selected_ids or []),
        "selected_transition_id": str(getattr(project, "selected_transition_id", "") or ""),
        "sources": [_source_to_dict(s) for s in project.sources],
        "clips": [_clip_to_dict(c) for c in project.clips],
        "timeline": {
            "px_per_ms": float(timeline_px_per_ms)
            if timeline_px_per_ms is not None
            else None,
            "scroll_ms": int(timeline_scroll_ms)
            if timeline_scroll_ms is not None
            else None,
            "user_zoomed": bool(timeline_user_zoomed)
            if timeline_user_zoomed is not None
            else None,
        },
    }


def apply_dict_to_project(project: Project, data: dict) -> int:
    """Load session into ``project``. Returns number of clips restored."""
    if not isinstance(data, dict):
        return 0
    sources: list[MediaItem] = []
    for raw in data.get("sources") or []:
        if not isinstance(raw, dict):
            continue
        item = _source_from_dict(raw)
        if item is not None:
            sources.append(item)
    path_set = {str(Path(s.path).resolve()) for s in sources}
    clips: list[TimelineClip] = []
    for raw in data.get("clips") or []:
        if not isinstance(raw, dict):
            continue
        clip = _clip_from_dict(raw)
        if clip is None:
            continue
        src = str(Path(clip.source_path).resolve()) if clip.source_path else ""
        if src not in path_set:
            # Clip may reference a path not listed in sources — accept if file exists.
            if not src or not Path(src).is_file():
                continue
            clip.source_path = src
            sources.append(MediaItem(path=src))
            path_set.add(src)
        else:
            clip.source_path = src
        clip.migrate_legacy_layout()
        clips.append(clip)

    project.sources = sources
    project.clips = clips
    project.canvas_aspect = str(data.get("canvas_aspect") or "")
    project.playhead_ms = max(0, int(data.get("playhead_ms", 0) or 0))
    total = project.total_duration_ms()
    if total > 0:
        project.playhead_ms = min(project.playhead_ms, total)
    sel = str(data.get("selected_clip_id") or "")
    ids = [str(x) for x in (data.get("selected_ids") or []) if x]
    valid = {c.id for c in clips}
    ids = [i for i in ids if i in valid]
    if sel not in valid:
        sel = ids[0] if ids else (clips[0].id if clips else "")
    if sel and sel not in ids:
        ids = [sel] + ids
    project.selected_clip_id = sel
    project.selected_ids = ids
    tr = str(data.get("selected_transition_id") or "")
    project.selected_transition_id = tr if tr in valid else ""
    project._undo.clear()
    project._redo.clear()
    return len(clips)


def save_session(data: dict) -> None:
    path = session_path()
    tmp = path.with_suffix(".tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load_session() -> dict | None:
    path = session_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data
