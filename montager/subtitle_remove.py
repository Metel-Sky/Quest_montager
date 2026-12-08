from __future__ import annotations

from hashlib import sha1
import os
from pathlib import Path
import re
import subprocess
import sys
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from montager.export_ffmpeg import ffmpeg_exe, probe_duration_ms, probe_video_size


SAMPLE_FRAMES = 48
OCR_SAMPLE_FRAMES = 10  # RapidOCR on a few frames → text boxes only
# Glyph vs background inside OCR boxes (keep high so scene stays untouched).
TEMPORAL_THRESH = 38.0
SPATIAL_THRESH = 24.0
MAX_MASK_FRAC = 0.55  # within a text box, letters can cover more of the crop
BOX_PAD_PX = 6
PROGRESS_EVERY = 8

_ocr_engine = None


def _run_kwargs() -> dict:
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _probe_fps(path: str) -> float:
    exe = ffmpeg_exe()
    proc = subprocess.run(
        [exe, "-hide_banner", "-i", path],
        capture_output=True,
        **_run_kwargs(),
    )
    text = (proc.stderr or b"").decode("utf-8", "replace")
    for pattern in (
        r"(\d+(?:\.\d+)?)\s*fps",
        r"(\d+(?:\.\d+)?)\s*tbr",
    ):
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if m:
            fps = float(m.group(1))
            if 1.0 <= fps <= 120.0:
                return fps
    return 25.0


def _cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    path = Path(base) / "MontagerQuest" / "subtitle_clean"
    path.mkdir(parents=True, exist_ok=True)
    return path


def output_path_for(
    source: str,
    in_ms: int,
    out_ms: int,
    rect: tuple[float, float, float, float],
) -> Path:
    src = Path(source).resolve()
    try:
        st = src.stat()
        key = f"st3|{src}|{st.st_mtime_ns}|{st.st_size}|{in_ms}|{out_ms}|{rect}"
    except OSError:
        key = f"st3|{src}|{in_ms}|{out_ms}|{rect}"
    digest = sha1(key.encode("utf-8", "replace")).hexdigest()[:20]
    return _cache_dir() / f"{src.stem}_{digest}.mp4"


def _pixel_rect(
    width: int,
    height: int,
    norm: tuple[float, float, float, float],
) -> tuple[int, int, int, int]:
    """Pixel crop box; even x/y/w/h so ffmpeg yuv420p crop succeeds."""
    nx, ny, nw, nh = norm
    x0 = max(0, min(width - 2, int(round(width * nx))))
    y0 = max(0, min(height - 2, int(round(height * ny))))
    x1 = max(x0 + 2, min(width, int(round(width * (nx + nw)))))
    y1 = max(y0 + 2, min(height, int(round(height * (ny + nh)))))
    x0 -= x0 % 2
    y0 -= y0 % 2
    bw = (x1 - x0) - ((x1 - x0) % 2)
    bh = (y1 - y0) - ((y1 - y0) % 2)
    if x0 + bw > width:
        bw = width - x0
        bw -= bw % 2
    if y0 + bh > height:
        bh = height - y0
        bh -= bh % 2
    return x0, y0, max(2, bw), max(2, bh)


def _read_frame(stream, width: int, height: int) -> np.ndarray | None:
    need = width * height * 3
    buf = bytearray()
    while len(buf) < need:
        chunk = stream.read(need - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    if len(buf) < need:
        return None
    return np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 3)).copy()


def _write_frame(stream, frame: np.ndarray) -> None:
    stream.write(np.ascontiguousarray(frame, dtype=np.uint8).tobytes())


def _extract_sample_band(
    source: str,
    time_s: float,
    x: int,
    y: int,
    w: int,
    h: int,
) -> np.ndarray | None:
    """Grab one RGB crop at ``time_s`` via ffmpeg."""
    exe = ffmpeg_exe()
    cmd = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, time_s):.3f}",
        "-i",
        source,
        "-frames:v",
        "1",
        "-vf",
        f"crop={w}:{h}:{x}:{y}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, **_run_kwargs())
    if proc.returncode != 0 or not proc.stdout:
        return None
    need = w * h * 3
    if len(proc.stdout) < need:
        return None
    return np.frombuffer(proc.stdout[:need], dtype=np.uint8).reshape((h, w, 3)).copy()


def _get_ocr():
    """Lazy RapidOCR (ONNX) — finds text boxes, not the whole selection."""
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_engine = RapidOCR()
    return _ocr_engine


def _ocr_boxes(band: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Return axis-aligned text boxes (x, y, w, h) inside the band."""
    try:
        result, _ = _get_ocr()(band)
    except Exception:
        return []
    if not result:
        return []
    h, w = band.shape[:2]
    boxes: list[tuple[int, int, int, int]] = []
    for item in result:
        try:
            poly = item[0]
            xs = [float(p[0]) for p in poly]
            ys = [float(p[1]) for p in poly]
        except (TypeError, ValueError, IndexError):
            continue
        x0 = max(0, int(np.floor(min(xs))) - BOX_PAD_PX)
        y0 = max(0, int(np.floor(min(ys))) - BOX_PAD_PX)
        x1 = min(w, int(np.ceil(max(xs))) + BOX_PAD_PX)
        y1 = min(h, int(np.ceil(max(ys))) + BOX_PAD_PX)
        bw, bh = x1 - x0, y1 - y0
        if bw < 4 or bh < 4:
            continue
        boxes.append((x0, y0, bw, bh))
    return boxes


def _boxes_to_mask(
    boxes: list[tuple[int, int, int, int]], height: int, width: int
) -> np.ndarray:
    mask = np.zeros((height, width), dtype=bool)
    for x0, y0, bw, bh in boxes:
        mask[y0 : y0 + bh, x0 : x0 + bw] = True
    # Join neighbouring letters/words horizontally a little.
    if mask.any():
        mask = _dilate_mask(mask, radius=2)
    return mask


def _build_median_and_text_roi(
    source: str,
    in_ms: int,
    out_ms: int,
    x: int,
    y: int,
    w: int,
    h: int,
    sample_count: int = SAMPLE_FRAMES,
    progress: Callable[[float], None] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Temporal median background + union of OCR text boxes in the zone."""
    duration_ms = max(1, out_ms - in_ms)
    times = [
        (in_ms + int(round(duration_ms * (i + 0.5) / sample_count))) / 1000.0
        for i in range(sample_count)
    ]
    bands: list[np.ndarray] = []
    for i, t in enumerate(times):
        band = _extract_sample_band(source, t, x, y, w, h)
        if band is not None:
            bands.append(band)
        if progress is not None and (i % 4 == 0 or i + 1 == sample_count):
            progress(0.04 + 0.18 * ((i + 1) / sample_count))
    if not bands:
        raise RuntimeError("Не вдалося зчитати кадри для аналізу субтитрів")
    stack = np.stack(bands, axis=0)
    median = np.median(stack, axis=0).astype(np.uint8)

    # OCR on a sparse subset (detector is slower than median).
    step = max(1, len(bands) // OCR_SAMPLE_FRAMES)
    ocr_bands = bands[::step][:OCR_SAMPLE_FRAMES]
    all_boxes: list[tuple[int, int, int, int]] = []
    for i, band in enumerate(ocr_bands):
        all_boxes.extend(_ocr_boxes(band))
        if progress is not None:
            progress(0.22 + 0.10 * ((i + 1) / max(1, len(ocr_bands))))
    roi = _boxes_to_mask(all_boxes, h, w)
    return median, roi


def _dilate_mask(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    if radius < 1:
        return mask
    out = mask.copy()
    h, w = mask.shape
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx == 0 and dy == 0:
                continue
            ys = slice(max(0, dy), h + min(0, dy))
            xs = slice(max(0, dx), w + min(0, dx))
            ysrc = slice(max(0, -dy), h - max(0, dy))
            xsrc = slice(max(0, -dx), w - max(0, dx))
            out[ys, xs] |= mask[ysrc, xsrc]
    return out


def _erode_mask(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    if radius < 1:
        return mask
    # Erode = NOT dilate(NOT mask)
    return ~_dilate_mask(~mask, radius=radius)


def _open_mask(mask: np.ndarray) -> np.ndarray:
    """Drop 1px speckles, keep letter strokes."""
    return _dilate_mask(_erode_mask(mask, 1), 1)


def _box_blur_u8(band: np.ndarray, radius: int = 7) -> np.ndarray:
    """Separable mean blur — soft local background under thin text."""
    r = max(1, int(radius))
    img = band.astype(np.float32)
    # Horizontal
    pad = np.pad(img, ((0, 0), (r, r), (0, 0)), mode="edge")
    csum = np.cumsum(pad, axis=1)
    # sum of window [x, x+2r] at position x+r in padded → use csum[:, x+2r+1] - csum[:, x]
    w = img.shape[1]
    horiz = (csum[:, 2 * r : 2 * r + w, :] - csum[:, :w, :]) / float(2 * r + 1)
    # Vertical
    pad = np.pad(horiz, ((r, r), (0, 0), (0, 0)), mode="edge")
    csum = np.cumsum(pad, axis=0)
    h = img.shape[0]
    vert = (csum[2 * r : 2 * r + h, :, :] - csum[:h, :, :]) / float(2 * r + 1)
    return vert


def _text_mask(
    band: np.ndarray,
    median: np.ndarray,
    roi: np.ndarray | None = None,
) -> np.ndarray:
    """Mark letter pixels only — optionally limited to OCR text boxes."""
    band_f = band.astype(np.float32)
    med_f = median.astype(np.float32)
    temporal = np.abs(band_f - med_f).mean(axis=2)
    blur = _box_blur_u8(band, radius=9)
    spatial = np.abs(band_f - blur).mean(axis=2)

    t_thr = TEMPORAL_THRESH
    s_thr = SPATIAL_THRESH
    mask = (temporal > t_thr) & (spatial > s_thr)
    if roi is not None:
        mask &= roi

    # Tighten relative to the active area (ROI or whole band).
    area = roi if roi is not None and roi.any() else np.ones(mask.shape, dtype=bool)
    area_n = float(area.sum()) or 1.0
    for _ in range(6):
        if (mask.sum() / area_n) <= MAX_MASK_FRAC:
            break
        t_thr *= 1.15
        s_thr *= 1.15
        mask = (temporal > t_thr) & (spatial > s_thr)
        if roi is not None:
            mask &= roi

    # Do not erode — thin subtitle strokes vanish. Only grow 1px for AA fringe.
    mask = _dilate_mask(mask, radius=1)
    if roi is not None:
        mask &= roi
    return mask


def _neighbor_fill(band: np.ndarray, mask: np.ndarray, median: np.ndarray) -> np.ndarray:
    """Under letters only: bridge clean pixels L↔R / U↔D (no whole-band smear)."""
    out = band.copy()
    if not mask.any():
        return out
    h, w = mask.shape
    clean = ~mask
    INF = 10_000

    left = np.empty((h, w, 3), dtype=np.float32)
    right = np.empty((h, w, 3), dtype=np.float32)
    dist_l = np.full((h, w), INF, dtype=np.int32)
    dist_r = np.full((h, w), INF, dtype=np.int32)
    left[:] = med_f = median.astype(np.float32)
    right[:] = med_f
    band_f = band.astype(np.float32)

    for x in range(w):
        if x == 0:
            left[:, x] = np.where(clean[:, x, None], band_f[:, x], med_f[:, x])
            dist_l[:, x] = np.where(clean[:, x], 0, INF)
        else:
            take = clean[:, x]
            left[:, x] = np.where(take[:, None], band_f[:, x], left[:, x - 1])
            dist_l[:, x] = np.where(take, 0, dist_l[:, x - 1] + 1)

    for x in range(w - 1, -1, -1):
        if x == w - 1:
            right[:, x] = np.where(clean[:, x, None], band_f[:, x], med_f[:, x])
            dist_r[:, x] = np.where(clean[:, x], 0, INF)
        else:
            take = clean[:, x]
            right[:, x] = np.where(take[:, None], band_f[:, x], right[:, x + 1])
            dist_r[:, x] = np.where(take, 0, dist_r[:, x + 1] + 1)

    # Bridge left↔right when both sides exist (connect under the glyph).
    both_h = (dist_l < INF) & (dist_r < INF)
    only_l = (dist_l < INF) & (dist_r >= INF)
    only_r = (dist_r < INF) & (dist_l >= INF)
    span = np.maximum(1, dist_l + dist_r).astype(np.float32)
    wt_r = dist_l.astype(np.float32) / span
    wt_l = 1.0 - wt_r
    horiz = (
        np.where(both_h[..., None], left * wt_l[..., None] + right * wt_r[..., None], 0.0)
        + np.where(only_l[..., None], left, 0.0)
        + np.where(only_r[..., None], right, 0.0)
    )
    dist_h = np.minimum(dist_l, dist_r)

    up = np.empty((h, w, 3), dtype=np.float32)
    down = np.empty((h, w, 3), dtype=np.float32)
    dist_u = np.full((h, w), INF, dtype=np.int32)
    dist_d = np.full((h, w), INF, dtype=np.int32)
    up[:] = med_f
    down[:] = med_f

    for y in range(h):
        if y == 0:
            up[y] = np.where(clean[y, :, None], band_f[y], med_f[y])
            dist_u[y] = np.where(clean[y], 0, INF)
        else:
            take = clean[y]
            up[y] = np.where(take[:, None], band_f[y], up[y - 1])
            dist_u[y] = np.where(take, 0, dist_u[y - 1] + 1)

    for y in range(h - 1, -1, -1):
        if y == h - 1:
            down[y] = np.where(clean[y, :, None], band_f[y], med_f[y])
            dist_d[y] = np.where(clean[y], 0, INF)
        else:
            take = clean[y]
            down[y] = np.where(take[:, None], band_f[y], down[y + 1])
            dist_d[y] = np.where(take, 0, dist_d[y + 1] + 1)

    both_v = (dist_u < INF) & (dist_d < INF)
    only_u = (dist_u < INF) & (dist_d >= INF)
    only_d = (dist_d < INF) & (dist_u >= INF)
    span_v = np.maximum(1, dist_u + dist_d).astype(np.float32)
    wt_d = dist_u.astype(np.float32) / span_v
    wt_u = 1.0 - wt_d
    vert = (
        np.where(both_v[..., None], up * wt_u[..., None] + down * wt_d[..., None], 0.0)
        + np.where(only_u[..., None], up, 0.0)
        + np.where(only_d[..., None], down, 0.0)
    )
    dist_v = np.minimum(dist_u, dist_d)

    # Prefer the shorter bridge; if both ok, average (smoother under text).
    use_h = dist_h < dist_v
    use_v = dist_v < dist_h
    use_both = (dist_h < INF) & (dist_v < INF) & (dist_h == dist_v)
    filled = (
        np.where(use_h[..., None], horiz, 0.0)
        + np.where(use_v[..., None], vert, 0.0)
        + np.where(use_both[..., None], 0.5 * (horiz + vert), 0.0)
    )
    # Last resort for isolated blobs with no clean neighbor in-band.
    no_neighbor = (dist_h >= INF) & (dist_v >= INF)
    filled = np.where(no_neighbor[..., None], med_f, filled)

    out_f = band_f.copy()
    out_f[mask] = filled[mask]
    # Never touch non-text pixels.
    result = band.copy()
    result[mask] = np.clip(out_f[mask], 0, 255).astype(np.uint8)
    return result


def _clean_band(
    band: np.ndarray,
    median: np.ndarray,
    roi: np.ndarray | None = None,
) -> np.ndarray:
    """Remove glyphs only inside OCR text boxes (or whole band if OCR found none)."""
    use_roi = roi if roi is not None and roi.any() else None
    mask = _text_mask(band, median, use_roi)
    if not mask.any():
        return band
    return _neighbor_fill(band, mask, median)


def remove_burned_subtitles(
    source: str,
    output: str,
    norm_rect: tuple[float, float, float, float],
    *,
    in_ms: int = 0,
    out_ms: int | None = None,
    progress: Callable[[float], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> str:
    """Rewrite ``source`` [in_ms, out_ms) with text in ``norm_rect`` removed.

    Returns the output path. Audio is copied when present.
    """
    source = str(Path(source).resolve())
    if not Path(source).is_file():
        raise FileNotFoundError(source)

    width, height = probe_video_size(source)
    if width < 16 or height < 16:
        raise RuntimeError("Не вдалося визначити розмір відео")

    dur = probe_duration_ms(source)
    if out_ms is None or out_ms <= 0:
        out_ms = dur if dur > 0 else 1
    in_ms = max(0, int(in_ms))
    out_ms = max(in_ms + 1, int(out_ms))
    if dur > 0:
        out_ms = min(out_ms, dur)

    x, y, bw, bh = _pixel_rect(width, height, norm_rect)
    if progress:
        progress(0.02)

    median, text_roi = _build_median_and_text_roi(
        source, in_ms, out_ms, x, y, bw, bh, progress=progress
    )
    if cancel and cancel():
        raise RuntimeError("Скасовано")
    if not text_roi.any():
        # OCR found nothing — keep going with strict glyph detect, but warn via progress.
        if progress:
            progress(0.32)

    fps = _probe_fps(source)
    duration_s = max(0.04, (out_ms - in_ms) / 1000.0)
    approx_frames = max(1, int(round(duration_s * fps)))

    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".partial.mp4")
    if tmp_path.exists():
        try:
            tmp_path.unlink()
        except OSError:
            pass

    exe = ffmpeg_exe()
    ss = in_ms / 1000.0
    dec_cmd = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{ss:.3f}",
        "-t",
        f"{duration_s:.3f}",
        "-i",
        source,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-an",
        "-",
    ]
    enc_cmd = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        f"{fps:.4f}",
        "-i",
        "-",
        "-ss",
        f"{ss:.3f}",
        "-t",
        f"{duration_s:.3f}",
        "-i",
        source,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(tmp_path),
    ]

    dec = subprocess.Popen(
        dec_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **_run_kwargs(),
    )
    enc = subprocess.Popen(
        enc_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **_run_kwargs(),
    )
    assert dec.stdout is not None and enc.stdin is not None

    frames_done = 0
    err: Exception | None = None
    try:
        while True:
            if cancel and cancel():
                raise RuntimeError("Скасовано")
            frame = _read_frame(dec.stdout, width, height)
            if frame is None:
                break
            band = frame[y : y + bh, x : x + bw]
            frame[y : y + bh, x : x + bw] = _clean_band(band, median, text_roi)
            _write_frame(enc.stdin, frame)
            frames_done += 1
            if progress and (frames_done % PROGRESS_EVERY == 0 or frames_done >= approx_frames):
                frac = min(1.0, frames_done / float(approx_frames))
                progress(0.30 + 0.68 * frac)
    except Exception as exc:  # noqa: BLE001
        err = exc
    finally:
        try:
            enc.stdin.close()
        except Exception:
            pass
        try:
            dec.stdout.close()
        except Exception:
            pass
        try:
            dec.wait(timeout=120)
        except Exception:
            dec.kill()
        try:
            enc_ret = enc.wait(timeout=120)
        except Exception:
            enc.kill()
            enc_ret = -1

    if err is not None:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise err

    if frames_done == 0:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("Помилка декодування — кадри не зчитано")

    if enc_ret != 0 or not tmp_path.is_file() or tmp_path.stat().st_size < 1000:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("Помилка запису очищеного відео")

    if out_path.exists():
        try:
            out_path.unlink()
        except OSError:
            pass
    tmp_path.replace(out_path)
    if progress:
        progress(1.0)
    return str(out_path)


class _SubtitleJob(QRunnable):
    def __init__(
        self,
        signals: "_SubtitleSignals",
        source: str,
        output: str,
        norm_rect: tuple[float, float, float, float],
        in_ms: int,
        out_ms: int,
    ) -> None:
        super().__init__()
        self.signals = signals
        self.source = source
        self.output = output
        self.norm_rect = norm_rect
        self.in_ms = in_ms
        self.out_ms = out_ms
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            path = remove_burned_subtitles(
                self.source,
                self.output,
                self.norm_rect,
                in_ms=self.in_ms,
                out_ms=self.out_ms,
                progress=lambda p: self.signals.progress.emit(float(p)),
                cancel=lambda: self._cancel,
            )
            self.signals.finished.emit(path)
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(str(exc))


class _SubtitleSignals(QObject):
    progress = Signal(float)
    finished = Signal(str)
    failed = Signal(str)


class SubtitleCleaner(QObject):
    """Background runner for burned-in subtitle removal."""

    progress = Signal(float)
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        self._job: _SubtitleJob | None = None
        self._signals = _SubtitleSignals()
        self._signals.progress.connect(self.progress.emit)
        self._signals.finished.connect(self._on_finished)
        self._signals.failed.connect(self._on_failed)

    def _on_finished(self, path: str) -> None:
        self._job = None
        self.finished.emit(path)

    def _on_failed(self, message: str) -> None:
        self._job = None
        self.failed.emit(message)

    def is_busy(self) -> bool:
        return self._job is not None

    def cancel(self) -> None:
        if self._job is not None:
            self._job.cancel()

    def start(
        self,
        source: str,
        norm_rect: tuple[float, float, float, float],
        *,
        in_ms: int = 0,
        out_ms: int | None = None,
    ) -> Path:
        if self._job is not None:
            raise RuntimeError("Очищення субтитрів уже виконується")
        if out_ms is None:
            out_ms = probe_duration_ms(source) or 1
        out = output_path_for(source, in_ms, out_ms, norm_rect)
        if out.is_file() and out.stat().st_size > 1000:
            # Reuse cached clean file for the same source+rect+range.
            QTimer.singleShot(0, lambda p=str(out): self.finished.emit(p))
            return out
        job = _SubtitleJob(self._signals, source, str(out), norm_rect, in_ms, out_ms)
        self._job = job
        self._pool.start(job)
        return out
