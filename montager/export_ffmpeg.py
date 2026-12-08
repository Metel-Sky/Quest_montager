from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

from montager.models import MASK_IMAGE, TimelineClip, canvas_size_for_aspect


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(cmd: list[str]) -> None:
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, **kwargs)
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace")
        raise RuntimeError(err[-2000:] or "ffmpeg failed")


def _ffmpeg_probe_text(path: str) -> str:
    exe = ffmpeg_exe()
    cmd = [exe, "-hide_banner", "-i", path]
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, **kwargs)
    return (proc.stderr or b"").decode("utf-8", "replace")


def probe_duration_ms(path: str) -> int:
    """Read duration from container metadata only — never decode the whole file."""
    import re

    text = _ffmpeg_probe_text(path)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match:
        return 0
    h, m, s = match.groups()
    return int((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)


def probe_video_size(path: str) -> tuple[int, int]:
    """Return coded width×height from ffmpeg probe, or (0, 0)."""
    import re

    text = _ffmpeg_probe_text(path)
    match = re.search(
        r"Video:.*?,\s*(\d{2,5})x(\d{2,5})\b",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def _even_size(width: int, height: int) -> tuple[int, int]:
    w = max(2, int(width) - (int(width) % 2))
    h = max(2, int(height) - (int(height) % 2))
    return w, h


def _timeline_target_size(
    clips: list[TimelineClip], canvas_aspect: str = ""
) -> tuple[int, int]:
    """One shared frame size for every part before concat/xfade.

    Crop/layout filters often yield 1280×718 vs 1280×720 — concat then drops
    or blacks out later clips. Lock all parts to the project canvas, else the
    first source size.
    """
    sized = canvas_size_for_aspect(str(canvas_aspect or "").strip())
    if sized is not None:
        return sized
    if clips:
        w, h = probe_video_size(clips[0].source_path)
        if w >= 16 and h >= 16:
            return _even_size(w, h)
    return 1280, 720


def _fit_canvas_filters(ow: int, oh: int) -> list[str]:
    """Letterbox/pillarbox onto a fixed even canvas (no stretch)."""
    ow, oh = _even_size(ow, oh)
    return [
        f"scale={ow}:{oh}:force_original_aspect_ratio=decrease",
        f"pad={ow}:{oh}:(ow-iw)/2:(oh-ih)/2:black",
    ]


def _atempo_chain(speed: float) -> str:
    # atempo accepts 0.5..2.0; chain for wider range.
    filters: list[str] = []
    remaining = speed
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.4f}")
    return ",".join(filters)


def _layout_pad_filters(x: float, y: float, w: float, h: float) -> list[str]:
    """Place scaled video on the original-size canvas; clip anything outside.

    ``(x,y,w,h)`` are normalized to the working frame. Overflow is discarded so
    Save matches the clipped preview.
    """
    # Intersection of the placed video with the unit canvas.
    x0 = max(0.0, float(x))
    y0 = max(0.0, float(y))
    x1 = min(1.0, float(x) + float(w))
    y1 = min(1.0, float(y) + float(h))
    if x1 <= x0 + 1e-6 or y1 <= y0 + 1e-6:
        return [
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill",
        ]
    vw = x1 - x0
    vh = y1 - y0
    # Local crop inside the scaled video that stays on-canvas.
    local_x = (x0 - float(x)) / float(w)
    local_y = (y0 - float(y)) / float(h)
    local_w = vw / float(w)
    local_h = vh / float(h)
    return [
        f"scale=trunc(iw*{w:.6f}/2)*2:trunc(ih*{h:.6f}/2)*2",
        (
            f"crop=trunc(iw*{local_w:.6f}/2)*2:trunc(ih*{local_h:.6f}/2)*2:"
            f"trunc(iw*{local_x:.6f}/2)*2:trunc(ih*{local_y:.6f}/2)*2"
        ),
        (
            f"pad=trunc(iw/{vw:.6f}/2)*2:trunc(ih/{vh:.6f}/2)*2:"
            f"trunc(iw*{x0:.6f}/{vw:.6f}/2)*2:trunc(ih*{y0:.6f}/{vh:.6f}/2)*2:black"
        ),
    ]


def _area_crop_filters(clip: TimelineClip) -> list[str]:
    """Crop a region of the source (no scale-back — canvas aspect handles the frame)."""
    if not bool(getattr(clip, "has_area_framing", lambda: False)()):
        return []
    x = max(0.0, min(1.0, float(getattr(clip, "crop_x", 0.0) or 0.0)))
    y = max(0.0, min(1.0, float(getattr(clip, "crop_y", 0.0) or 0.0)))
    w = max(0.08, min(1.0 - x, float(getattr(clip, "crop_w", 1.0) or 1.0)))
    h = max(0.08, min(1.0 - y, float(getattr(clip, "crop_h", 1.0) or 1.0)))
    return [
        (
            f"crop=floor(iw*{w:.6f}/2)*2:floor(ih*{h:.6f}/2)*2:"
            f"floor(iw*{x:.6f}/2)*2:floor(ih*{y:.6f}/2)*2"
        )
    ]


def _layout_to_fixed_canvas(
    x: float, y: float, w: float, h: float, ow: int, oh: int
) -> list[str]:
    """Place the current frame onto a fixed ow×oh screen (preview-compatible)."""
    x = max(-2.0, min(2.0, float(x)))
    y = max(-2.0, min(2.0, float(y)))
    w = max(0.08, min(4.0, float(w)))
    h = max(0.08, min(4.0, float(h)))
    # Intersection with the unit canvas (same idea as _layout_pad_filters).
    x0 = max(0.0, x)
    y0 = max(0.0, y)
    x1 = min(1.0, x + w)
    y1 = min(1.0, y + h)
    if x1 <= x0 + 1e-6 or y1 <= y0 + 1e-6:
        return [
            f"scale={ow}:{oh}",
            "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill",
        ]
    vw = x1 - x0
    vh = y1 - y0
    local_x = (x0 - x) / w
    local_y = (y0 - y) / h
    local_w = vw / w
    local_h = vh / h
    dw = max(2, int(round(ow * w)) // 2 * 2)
    dh = max(2, int(round(oh * h)) // 2 * 2)
    return [
        f"scale={dw}:{dh}",
        (
            f"crop=trunc(iw*{local_w:.6f}/2)*2:trunc(ih*{local_h:.6f}/2)*2:"
            f"trunc(iw*{local_x:.6f}/2)*2:trunc(ih*{local_y:.6f}/2)*2"
        ),
        (
            f"pad={ow}:{oh}:"
            f"trunc({ow}*{x0:.6f}/2)*2:trunc({oh}*{y0:.6f}/2)*2:black"
        ),
    ]


def _framing_filters(
    clip: TimelineClip, *, canvas_aspect: str = ""
) -> list[str]:
    """Area crop and/or canvas layout. Optional project screen aspect."""
    if hasattr(clip, "migrate_legacy_layout"):
        clip.migrate_legacy_layout()
    out: list[str] = []
    has_area = bool(getattr(clip, "has_area_framing", lambda: False)())
    has_layout = bool(getattr(clip, "has_layout_framing", lambda: False)())
    canvas = canvas_size_for_aspect(canvas_aspect)

    if canvas is not None:
        ow, oh = canvas
        # Crop source region first (keep pixels — screen size comes next).
        out.extend(_area_crop_filters(clip))
        if has_layout:
            if hasattr(clip, "layout_norm"):
                x, y, w, h = clip.layout_norm()
            else:
                x = float(getattr(clip, "layout_x", 0.0) or 0.0)
                y = float(getattr(clip, "layout_y", 0.0) or 0.0)
                w = float(getattr(clip, "layout_w", 1.0) or 1.0)
                h = float(getattr(clip, "layout_h", 1.0) or 1.0)
            out.extend(_layout_to_fixed_canvas(x, y, w, h, ow, oh))
        else:
            # Cover the chosen screen (cuts top/bottom or sides — no stretch).
            out.extend(
                [
                    f"scale={ow}:{oh}:force_original_aspect_ratio=increase",
                    f"crop={ow}:{oh}",
                ]
            )
        return out

    # No screen preset: canvas = source frame (legacy crop = zoom-to-fill).
    if not has_area and not has_layout:
        if getattr(clip, "has_framing", lambda: False)():
            has_layout = True
        else:
            return []
    if has_area:
        x = max(0.0, min(1.0, float(getattr(clip, "crop_x", 0.0) or 0.0)))
        y = max(0.0, min(1.0, float(getattr(clip, "crop_y", 0.0) or 0.0)))
        w = max(0.08, min(1.0 - x, float(getattr(clip, "crop_w", 1.0) or 1.0)))
        h = max(0.08, min(1.0 - y, float(getattr(clip, "crop_h", 1.0) or 1.0)))
        out.extend(
            [
                (
                    f"crop=floor(iw*{w:.6f}/2)*2:floor(ih*{h:.6f}/2)*2:"
                    f"floor(iw*{x:.6f}/2)*2:floor(ih*{y:.6f}/2)*2"
                ),
                f"scale=trunc(iw/{w:.6f}/2)*2:trunc(ih/{h:.6f}/2)*2",
            ]
        )
    if has_layout:
        if hasattr(clip, "layout_norm"):
            x, y, w, h = clip.layout_norm()
        else:
            x = float(getattr(clip, "layout_x", getattr(clip, "crop_x", 0.0)) or 0.0)
            y = float(getattr(clip, "layout_y", getattr(clip, "crop_y", 0.0)) or 0.0)
            w = float(getattr(clip, "layout_w", getattr(clip, "crop_w", 1.0)) or 1.0)
            h = float(getattr(clip, "layout_h", getattr(clip, "crop_h", 1.0)) or 1.0)
        x = max(-2.0, min(2.0, x))
        y = max(-2.0, min(2.0, y))
        w = max(0.08, min(3.0, w))
        h = max(0.08, min(3.0, h))
        out.extend(_layout_pad_filters(x, y, w, h))
    return out


def _clip_image_masks(clip: TimelineClip) -> list[tuple[str, float, float, float, float]]:
    """Enabled image masks: (path, x, y, w, h) normalized to the output canvas."""
    out: list[tuple[str, float, float, float, float]] = []
    for fx in getattr(clip, "effects", []) or []:
        if not getattr(fx, "enabled", True):
            continue
        if getattr(fx, "kind", "") != MASK_IMAGE:
            continue
        path = str(getattr(fx, "image_path", "") or "").strip()
        if not path or not Path(path).is_file():
            continue
        w = max(0.02, min(4.0, float(getattr(fx, "image_w", 1.0) or 1.0)))
        h = max(0.02, min(4.0, float(getattr(fx, "image_h", 1.0) or 1.0)))
        x = max(-2.0, min(2.0, float(getattr(fx, "image_x", 0.0) or 0.0)))
        y = max(-2.0, min(2.0, float(getattr(fx, "image_y", 0.0) or 0.0)))
        out.append((path, x, y, w, h))
    return out


def _clip_photo_flash_times(clip: TimelineClip) -> list[float]:
    """Enabled photo-flash times in seconds on the clip timeline (after speed)."""
    out: list[float] = []
    for fx in getattr(clip, "effects", []) or []:
        if not getattr(fx, "enabled", True):
            continue
        if getattr(fx, "kind", "") != "photo_flash":
            continue
        out.append(max(0.0, float(getattr(fx, "at_ms", 0) or 0) / 1000.0))
    return out


def _rasterize_mask_for_export(path: str, work: Path) -> Path:
    """Return a PNG path for ffmpeg overlay (SVG → temp PNG via Qt)."""
    src = Path(path)
    if src.suffix.lower() != ".svg":
        return src
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(src))
    if not renderer.isValid():
        raise RuntimeError(f"Invalid SVG mask: {src}")
    size = renderer.defaultSize()
    w = max(2, size.width() or 1920)
    h = max(2, size.height() or 1080)
    # Prefer even dimensions for yuv420 pipelines.
    w += w % 2
    h += h % 2
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    renderer.render(painter)
    painter.end()
    dest = work / f"mask_{src.stem}.png"
    if not img.save(str(dest), "PNG"):
        raise RuntimeError(f"Failed to rasterize SVG mask: {src}")
    return dest


def _clip_filters(
    clip: TimelineClip,
    *,
    normalize_cfr: bool,
    canvas_aspect: str = "",
    canvas_size: tuple[int, int] | None = None,
) -> tuple[list[str], list[str]]:
    """Build video/audio filter chains for one clip (no image overlays)."""
    speed = max(0.25, min(4.0, clip.speed_pct / 100.0))
    vf: list[str] = []
    af: list[str] = []

    if clip.mirror:
        vf.append("hflip")

    # Letterbox belongs to the video layer (before canvas pad/scale).
    for fx in getattr(clip, "effects", []) or []:
        if not getattr(fx, "enabled", True):
            continue
        kind = getattr(fx, "kind", "")
        if kind == "photo_flash":
            continue
        pct = max(1.0, min(45.0, float(getattr(fx, "mask_pct", 10.0) or 10.0)))
        p = pct / 100.0
        if kind in ("mask_top", "mask_both"):
            vf.append(f"drawbox=x=0:y=0:w=iw:h=ih*{p:.6f}:color=black:t=fill")
        if kind in ("mask_bottom", "mask_both"):
            vf.append(
                f"drawbox=x=0:y=ih*(1-{p:.6f}):w=iw:h=ih*{p:.6f}:color=black:t=fill"
            )

    # Then place the video on the black canvas; image masks overlay the canvas later.
    vf.extend(_framing_filters(clip, canvas_aspect=canvas_aspect))

    # Always reset PTS so concat joins don't stack frames on one timestamp.
    if abs(speed - 1.0) > 0.001:
        vf.append(f"setpts={1.0 / speed:.6f}*PTS")
    else:
        vf.append("setpts=PTS-STARTPTS")

    if normalize_cfr:
        # Constant frame rate prevents "speed-up" bursts at clip boundaries
        # after keyframe-inaccurate cuts / concat.
        vf.append("fps=30")

    if canvas_size is not None:
        # Shared timeline size — required so concat/xfade keep every clip.
        vf.extend(_fit_canvas_filters(canvas_size[0], canvas_size[1]))
    else:
        # libx264 + yuv420p requires even width/height.
        vf.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

    # Mute is handled by the caller with ``-an`` (dropping the track).
    # Here we only build filters for audible audio.
    if clip.muted or clip.volume_pct <= 0:
        af = []
    else:
        af = ["asetpts=PTS-STARTPTS"]
        if abs(speed - 1.0) > 0.001:
            af.append(_atempo_chain(speed))
        if clip.volume_pct != 100:
            vol = max(0.0, clip.volume_pct / 100.0)
            af.append(f"volume={vol:.4f}")

    return vf, af


def _encode_tail(dest_path: Path, *, drop_audio: bool) -> list[str]:
    """Codec / container args for the final output (MP4 or compact WebM)."""
    suf = dest_path.suffix.lower()
    if suf == ".webm":
        # Aggressive VP9+Opus for quest/game asset size. Slower than x264,
        # but typically much smaller than CRF-20 MP4.
        video = [
            "-c:v",
            "libvpx-vp9",
            "-b:v",
            "0",
            "-crf",
            "36",
            "-cpu-used",
            "5",
            "-row-mt",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-fps_mode",
            "cfr",
        ]
        audio = (
            ["-an"]
            if drop_audio
            else [
                "-c:a",
                "libopus",
                "-b:a",
                "96k",
                "-ac",
                "2",
                "-ar",
                "48000",
            ]
        )
        return [*video, *audio, str(dest_path)]

    video = [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-fps_mode",
        "cfr",
    ]
    audio = (
        ["-an"]
        if drop_audio
        else [
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ac",
            "2",
            "-ar",
            "44100",
        ]
    )
    return [*video, *audio, "-movflags", "+faststart", str(dest_path)]


def export_clip(
    clip: TimelineClip,
    dest: str,
    *,
    force_reencode: bool = False,
    normalize_cfr: bool = False,
    canvas_aspect: str = "",
    canvas_size: tuple[int, int] | None = None,
) -> None:
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    exe = ffmpeg_exe()
    start = clip.in_ms / 1000.0
    dur = max(0.001, (clip.out_ms - clip.in_ms) / 1000.0)
    speed = max(0.25, min(4.0, clip.speed_pct / 100.0))
    aspect = str(canvas_aspect or "").strip()
    locked_size = (
        _even_size(canvas_size[0], canvas_size[1]) if canvas_size is not None else None
    )

    image_masks = _clip_image_masks(clip)
    photo_flashes = _clip_photo_flash_times(clip)
    has_mask = any(
        getattr(fx, "enabled", True)
        and getattr(fx, "kind", "") in ("mask_top", "mask_bottom", "mask_both")
        for fx in (getattr(clip, "effects", []) or [])
    ) or bool(image_masks)
    src_ext = Path(clip.source_path).suffix.lower()
    can_stream_copy = (
        not force_reencode
        and not normalize_cfr
        and not aspect
        and locked_size is None
        and abs(speed - 1.0) < 0.001
        and not clip.mirror
        and not has_mask
        and not photo_flashes
        and not getattr(clip, "has_framing", lambda: False)()
        and clip.volume_pct == 100
        and not clip.muted
        and src_ext in {".mp4", ".m4v", ".mov"}
        and dest_path.suffix.lower() in {".mp4", ".m4v", ".mov"}
    )
    if can_stream_copy:
        # Stream-copy is only for a single untouched clip export. Timeline
        # joins must re-encode — copy cuts mid-GOP and produces stacked PTS.
        cmd = [
            exe,
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            clip.source_path,
            "-t",
            f"{dur:.3f}",
            "-c",
            "copy",
            str(dest_path),
        ]
        try:
            _run(cmd)
            return
        except RuntimeError:
            pass  # fall through — WebM/HEVC/etc. need re-encode into MP4

    vf, af = _clip_filters(
        clip,
        normalize_cfr=normalize_cfr or force_reencode,
        canvas_aspect=aspect,
        canvas_size=locked_size,
    )
    # «Без звуку» / 0% → drop the audio stream entirely (``-an``).
    # ``volume=0`` alone is unreliable with ``-filter_complex`` (masks),
    # where a separate ``-af`` is ignored and the original track is kept.
    drop_audio = bool(clip.muted) or int(clip.volume_pct) <= 0

    # Accurate trim: decode from start, then cut. Slightly slower, avoids
    # keyframe snap that leaves extra frames at the end of a piece.
    encode_tail = _encode_tail(dest_path, drop_audio=drop_audio)

    if not image_masks and not photo_flashes:
        cmd = [
            exe,
            "-y",
            "-i",
            clip.source_path,
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{dur:.3f}",
            "-vf",
            ",".join(vf),
        ]
        if not drop_audio:
            cmd.extend(["-af", ",".join(af or ["asetpts=PTS-STARTPTS"])])
        cmd.extend(encode_tail)
        _run(cmd)
        return

    with tempfile.TemporaryDirectory(prefix="montager_mask_") as tmp:
        work = Path(tmp)
        prepared = [
            (_rasterize_mask_for_export(path, work), x, y, w, h)
            for path, x, y, w, h in image_masks
        ]
        flash_png = None
        if photo_flashes:
            from montager.ui.photo_flash_overlay import render_photo_flash_png

            # Exact size comes from scale2ref against the filtered frame.
            flash_png = render_photo_flash_png(work / "photo_flash.png", 1920, 1080)
        # Seek/trim on the video input; loop still images for the same duration.
        cmd = [
            exe,
            "-y",
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{dur:.3f}",
            "-i",
            clip.source_path,
        ]
        for png, _x, _y, _w, _h in prepared:
            cmd.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(png)])
        flash_input_index = None
        if flash_png is not None:
            flash_input_index = 1 + len(prepared)
            cmd.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(flash_png)])
        filters = [f"[0:v]{','.join(vf)}[base]"]
        cur = "base"
        for i, (_png, x, y, w, h) in enumerate(prepared, start=1):
            ov = f"ov{i}"
            out = f"vout{i}"
            # Scale overlay to w×h of the frame, place at (x, y).
            filters.append(
                f"[{i}:v][{cur}]scale2ref="
                f"w=iw*{w:.6f}:h=ih*{h:.6f}:flags=bicubic[{ov}s][{cur}s];"
                f"[{ov}s]format=rgba[{ov}];"
                f"[{cur}s][{ov}]overlay="
                f"x=main_w*{x:.6f}:y=main_h*{y:.6f}:format=auto[{out}]"
            )
            cur = out
        if flash_input_index is not None and photo_flashes:
            parts = [
                f"between(t\\,{st:.3f}\\,{st + 0.12:.3f})" for st in photo_flashes
            ]
            enable = "+".join(parts)
            out = "vflash"
            filters.append(
                f"[{flash_input_index}:v][{cur}]scale2ref=w=iw:h=ih:flags=bicubic"
                f"[flashsrc][{cur}s];"
                f"[flashsrc]format=rgba[flash];"
                f"[{cur}s][flash]overlay=x=0:y=0:format=auto:enable='{enable}'[{out}]"
            )
            cur = out
        # Audio must live inside filter_complex — a sibling ``-af`` is ignored.
        if not drop_audio and af:
            filters.append(f"[0:a]{','.join(af)}[aout]")
        cmd.extend(
            [
                "-filter_complex",
                ";".join(filters),
                "-map",
                f"[{cur}]",
            ]
        )
        if not drop_audio:
            if af:
                cmd.extend(["-map", "[aout]"])
            else:
                cmd.extend(["-map", "0:a?"])
        # drop_audio: encode_tail already includes ``-an`` (no audio map).
        cmd.extend(["-shortest", *encode_tail])
        _run(cmd)


def _transition_seconds(left: TimelineClip, right: TimelineClip) -> float:
    raw = float(getattr(left, "transition_out_ms", 0) or 0) / 1000.0
    if raw < 0.08:
        return 0.0
    max_t = min(left.duration_ms(), right.duration_ms()) / 2000.0
    return max(0.0, min(raw, max_t, 2.0))


def _file_has_audio(path: Path) -> bool:
    """True if the media file exposes at least one audio stream."""
    exe = ffmpeg_exe()
    cmd = [exe, "-hide_banner", "-i", str(path)]
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, **kwargs)
    text = (proc.stderr or b"").decode("utf-8", "replace")
    return "Audio:" in text


def _ensure_part_has_audio(part: Path, duration_s: float) -> Path:
    """If part is video-only, remux with a silent stereo track for acrossfade."""
    if _file_has_audio(part):
        return part
    exe = ffmpeg_exe()
    out = part.with_name(part.stem + "_a.mp4")
    dur = max(0.05, float(duration_s))
    cmd = [
        exe,
        "-y",
        "-i",
        str(part),
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t",
        f"{dur:.3f}",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ac",
        "2",
        "-ar",
        "44100",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out),
    ]
    _run(cmd)
    return out


def _join_parts_with_transitions(parts: list[Path], clips: list[TimelineClip], dest: str) -> None:
    """Chain parts with xfade/acrossfade where transitions exist, else concat."""
    exe = ffmpeg_exe()
    n = len(parts)
    durs = [max(0.001, c.duration_ms() / 1000.0) for c in clips]
    # acrossfade needs an audio stream on every input — pad silence if missing.
    safe_parts = [_ensure_part_has_audio(p, d) for p, d in zip(parts, durs)]
    cmd: list[str] = [exe, "-y"]
    for part in safe_parts:
        cmd.extend(["-i", str(part)])

    filters: list[str] = []
    v_cur = "0:v"
    a_cur = "0:a"
    acc = durs[0]
    for i in range(1, n):
        t = _transition_seconds(clips[i - 1], clips[i])
        v_out = f"v{i}"
        a_out = f"a{i}"
        if t >= 0.08:
            offset = max(0.0, acc - t)
            filters.append(
                f"[{v_cur}][{i}:v]xfade=transition=fade:duration={t:.3f}:offset={offset:.3f}[{v_out}]"
            )
            filters.append(f"[{a_cur}][{i}:a]acrossfade=d={t:.3f}[{a_out}]")
            acc = acc + durs[i] - t
        else:
            filters.append(f"[{v_cur}][{i}:v]concat=n=2:v=1:a=0[{v_out}]")
            filters.append(f"[{a_cur}][{i}:a]concat=n=2:v=0:a=1[{a_out}]")
            acc = acc + durs[i]
        v_cur, a_cur = v_out, a_out

    dest_path = Path(dest)
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[{v_cur}]",
            "-map",
            f"[{a_cur}]",
            *_encode_tail(dest_path, drop_audio=False),
        ]
    )
    _run(cmd)


def group_clips_by_transitions(clips: list[TimelineClip]) -> list[list[TimelineClip]]:
    """Split the timeline into runs joined by dissolve transitions.

    Adjacent clips stay in one group when the left clip has a transition out;
    otherwise a new file group starts.
    """
    if not clips:
        return []
    groups: list[list[TimelineClip]] = [[clips[0]]]
    for i in range(1, len(clips)):
        left = clips[i - 1]
        if getattr(left, "has_transition_out", lambda: False)():
            groups[-1].append(clips[i])
        else:
            groups.append([clips[i]])
    return groups


def contiguous_selected_groups(
    all_clips: list[TimelineClip], selected: list[TimelineClip]
) -> list[list[TimelineClip]]:
    """Group selected clips into contiguous timeline runs (selection order ignored)."""
    if not selected:
        return []
    id_set = {c.id for c in selected}
    indices = [i for i, c in enumerate(all_clips) if c.id in id_set]
    if not indices:
        return []
    groups: list[list[TimelineClip]] = []
    run = [all_clips[indices[0]]]
    for prev, cur in zip(indices, indices[1:]):
        if cur == prev + 1:
            run.append(all_clips[cur])
        else:
            groups.append(run)
            run = [all_clips[cur]]
    groups.append(run)
    return groups


def export_clip_group(
    clips: list[TimelineClip], dest: str, *, canvas_aspect: str = ""
) -> None:
    """Export one clip or a joined multi-clip group to a single file."""
    if not clips:
        raise RuntimeError("Немає кліпів для експорту")
    if len(clips) == 1:
        size = _timeline_target_size(clips, canvas_aspect)
        export_clip(
            clips[0],
            dest,
            force_reencode=True,
            normalize_cfr=True,
            canvas_aspect=canvas_aspect,
            canvas_size=size,
        )
    else:
        export_timeline(clips, dest, canvas_aspect=canvas_aspect)


def export_timeline(
    clips: list[TimelineClip], dest: str, *, canvas_aspect: str = ""
) -> None:
    if not clips:
        raise RuntimeError("Немає кліпів на смузі")
    if len(clips) == 1:
        # Single clip can still use stream-copy when unmodified.
        export_clip(clips[0], dest, canvas_aspect=canvas_aspect)
        return
    target_size = _timeline_target_size(clips, canvas_aspect)
    with tempfile.TemporaryDirectory(prefix="quest_montager_") as tmp:
        parts: list[Path] = []
        for i, clip in enumerate(clips):
            part = Path(tmp) / f"part_{i:03d}.mp4"
            # Always re-encode parts for multi-clip export so each segment has
            # clean monotonic CFR timestamps and the *same* frame size before
            # concat (crop/layout otherwise yields 718 vs 720 and drops clip 2).
            export_clip(
                clip,
                str(part),
                force_reencode=True,
                normalize_cfr=True,
                canvas_aspect=canvas_aspect,
                canvas_size=target_size,
            )
            parts.append(part)

        durs = [max(0.001, c.duration_ms() / 1000.0) for c in clips]
        # Muted parts use ``-an``; pad silence so concat/acrossfade stay aligned.
        parts = [_ensure_part_has_audio(p, d) for p, d in zip(parts, durs)]

        has_xfade = any(
            _transition_seconds(clips[i], clips[i + 1]) >= 0.08
            for i in range(len(clips) - 1)
        )
        if has_xfade:
            _join_parts_with_transitions(parts, clips, dest)
            return

        list_file = Path(tmp) / "concat.txt"
        lines = []
        for part in parts:
            # ffmpeg concat demuxer needs escaped quotes on Windows paths
            p = str(part).replace("\\", "/").replace("'", "'\\''")
            lines.append(f"file '{p}'")
        list_file.write_text("\n".join(lines), encoding="utf-8")
        exe = ffmpeg_exe()
        # Re-encode the final join too — copy-concat can still glitch when
        # part durations/audio packets don't land on identical boundaries.
        dest_path = Path(dest)
        cmd = [
            exe,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-vf",
            "setpts=PTS-STARTPTS,fps=30",
            "-af",
            "asetpts=PTS-STARTPTS",
            *_encode_tail(dest_path, drop_audio=False),
        ]
        _run(cmd)
