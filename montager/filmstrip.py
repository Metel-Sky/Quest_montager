"""Timeline filmstrip: sparse, on-demand thumbs for the visible range only."""
from __future__ import annotations

from hashlib import sha1
from pathlib import Path
import os
import subprocess
import sys

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap

from montager.export_ffmpeg import ffmpeg_exe, probe_duration_ms


THUMB_H = 72
# Soft cap on simultaneous ffmpeg seeks (UI stays responsive).
_MAX_JOBS = 2
# App-window width → total thumbs for the *whole* timeline (not per clip).
FRAME_COUNT_NARROW = 10   # width ≤ 1400
FRAME_COUNT_MID = 15      # width ≤ 2200
FRAME_COUNT_WIDE = 20     # width > 2200
WIDTH_MID_PX = 1400
WIDTH_WIDE_PX = 2200
# Every longer clip keeps at least first / middle / last.
MIN_FRAMES_PER_CLIP = 3
# Clips up to this length always get this many thumbs (evenly spaced).
SHORT_CLIP_MS = 10_000
SHORT_CLIP_FRAMES = 5
# After main-window resize, wait before starting new ffmpeg seeks.
RESIZE_RENDER_DELAY_MS = 1000
# First N filmstrip slots: reuse cache if within ±this many *video* frames.
STICKY_SLOT_COUNT = 4
STICKY_TOLERANCE_FRAMES = 100
DEFAULT_FPS = 30.0


def sticky_tolerance_ms(
    frames: int = STICKY_TOLERANCE_FRAMES, fps: float = DEFAULT_FPS
) -> int:
    return int(round(1000.0 * max(0, int(frames)) / max(1.0, float(fps))))


def frame_count_for_window(width_px: int, duration_ms: int | None = None) -> int:
    """Total thumb budget for the timeline from app-window width.

    ``duration_ms`` is ignored (kept for call-site compatibility).
    """
    del duration_ms  # per-clip length is handled by allocate_clip_frame_counts
    w = int(width_px)
    if w > WIDTH_WIDE_PX:
        return FRAME_COUNT_WIDE
    if w > WIDTH_MID_PX:
        return FRAME_COUNT_MID
    return FRAME_COUNT_NARROW


def allocate_clip_frame_counts(
    durations_ms: list[int],
    budget: int,
    *,
    min_per_clip: int = MIN_FRAMES_PER_CLIP,
    short_ms: int = SHORT_CLIP_MS,
    short_frames: int = SHORT_CLIP_FRAMES,
) -> list[int]:
    """Split a global frame budget across clips.

    Short clips (≤ ``short_ms``) get ``short_frames`` thumbs (default 5).
    Longer clips start at ``min_per_clip`` (first / middle / last); leftover
    budget goes to them by duration. Per-clip floors always win over the
    soft global ``budget``.
    """
    n = len(durations_ms)
    if n <= 0:
        return []
    min_per = max(1, int(min_per_clip))
    short_n = max(min_per, int(short_frames))
    short_limit = int(short_ms)
    counts: list[int] = []
    for d in durations_ms:
        if max(0, int(d)) <= short_limit:
            counts.append(short_n)
        else:
            counts.append(min_per)
    used = sum(counts)
    remaining = max(0, int(budget) - used)
    if remaining <= 0:
        return counts

    long_idxs = [
        i for i, d in enumerate(durations_ms) if max(0, int(d)) > short_limit
    ]
    if not long_idxs:
        return counts

    weights = [max(1, int(durations_ms[i])) for i in long_idxs]
    total_w = sum(weights)
    # Largest-remainder so we spend exactly ``remaining``.
    raw = [remaining * w / total_w for w in weights]
    extras = [int(x) for x in raw]
    rem = remaining - sum(extras)
    order = sorted(
        range(len(long_idxs)),
        key=lambda j: (raw[j] - extras[j], weights[j]),
        reverse=True,
    )
    for j in order:
        if rem <= 0:
            break
        extras[j] += 1
        rem -= 1
    for j, idx in enumerate(long_idxs):
        counts[idx] += extras[j]
    return counts


def visible_window_samples(
    start_ms: int,
    end_ms: int,
    *,
    count: int = FRAME_COUNT_NARROW,
) -> list[int]:
    """Evenly sample a source-time range (first + last always included).

    ``count == 3`` → first, middle, last.
    """
    start = max(0, int(start_ms))
    end = max(start + 1, int(end_ms))
    count = max(1, int(count))
    if count == 1:
        return [start]
    span = end - start
    out: list[int] = []
    seen: set[int] = set()
    for i in range(count):
        t = start + int(round(i * span / (count - 1)))
        t = min(max(t, start), end - 1)
        if t in seen:
            continue
        seen.add(t)
        out.append(t)
    if out and out[0] != start:
        out.insert(0, start)
    if out and out[-1] != end - 1:
        out.append(end - 1)
    return out


def nearest_sample_time(samples: list[int], time_ms: int) -> int:
    if not samples:
        return max(0, int(time_ms))
    t = int(time_ms)
    best = samples[0]
    best_d = abs(best - t)
    for s in samples:
        d = abs(s - t)
        if d < best_d:
            best, best_d = s, d
    return best


def _cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    path = Path(base) / "MontagerQuest" / "filmstrip"
    path.mkdir(parents=True, exist_ok=True)
    return path


def filmstrip_dir_for(source: str) -> Path:
    src = Path(source).resolve()
    try:
        st = src.stat()
        key = f"fs3|{src}|{st.st_mtime_ns}|{st.st_size}"
    except OSError:
        key = f"fs3|{src}"
    digest = sha1(key.encode("utf-8", "replace")).hexdigest()[:20]
    return _cache_root() / digest


_EXTRACT_TIMEOUT_SEC = 20


def _run(cmd: list[str], *, timeout: float = _EXTRACT_TIMEOUT_SEC) -> int:
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            cmd, capture_output=True, timeout=timeout, **kwargs
        ).returncode
    except subprocess.TimeoutExpired:
        return 124


def extract_thumb(decode_path: str, time_ms: int, out_path: Path) -> bool:
    """Grab a single scaled JPEG at ``time_ms`` (fast input seek)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.is_file() and out_path.stat().st_size > 0:
        return True
    exe = ffmpeg_exe()
    t = max(0.0, float(time_ms) / 1000.0)
    cmd = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{t:.3f}",
        "-i",
        decode_path,
        "-frames:v",
        "1",
        "-vf",
        f"scale=-2:{THUMB_H}",
        "-q:v",
        "6",
        str(out_path),
    ]
    if _run(cmd) == 0 and out_path.is_file() and out_path.stat().st_size > 0:
        return True
    # Fallback: decode-then-seek (slower, more accurate on odd codecs).
    cmd = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        decode_path,
        "-ss",
        f"{t:.3f}",
        "-frames:v",
        "1",
        "-vf",
        f"scale=-2:{THUMB_H}",
        "-q:v",
        "6",
        str(out_path),
    ]
    return _run(cmd) == 0 and out_path.is_file() and out_path.stat().st_size > 0


def _thumb_name(time_ms: int) -> str:
    return f"t{max(0, int(time_ms)):08d}.jpg"


class _ExtractTask(QRunnable):
    def __init__(
        self, store: "FilmstripStore", source: str, decode_path: str, time_ms: int
    ) -> None:
        super().__init__()
        self.store = store
        self.source = source
        self.decode_path = decode_path
        self.time_ms = int(time_ms)

    def run(self) -> None:
        out = filmstrip_dir_for(self.source) / _thumb_name(self.time_ms)
        ok = extract_thumb(self.decode_path, self.time_ms, out)
        self.store.frame_ready.emit(
            self.source, self.time_ms, str(out) if ok else ""
        )


class FilmstripStore(QObject):
    """Lazy per-timestamp thumbs — only what the timeline asks for."""

    updated = Signal(str)
    build_finished = Signal(str, str)  # kept for callers; out_dir or ""
    frame_ready = Signal(str, int, str)  # source, time_ms, path or ""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pix: dict[tuple[str, int], QPixmap] = {}
        self._dirs: dict[str, Path] = {}
        self._decode: dict[str, str] = {}
        self._duration: dict[str, int] = {}
        self._pending: set[tuple[str, int]] = set()
        self._failed: dict[tuple[str, int], int] = {}  # key → fail count
        self._active_jobs = 0
        self._queue: list[tuple[str, str, int]] = []
        self._defer_extracts = False
        # Own pool so proxy/waveform work cannot starve timeline thumbs.
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(_MAX_JOBS)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(RESIZE_RENDER_DELAY_MS)
        self._resize_timer.timeout.connect(self._on_resize_settled)
        self.frame_ready.connect(self._on_frame_ready)

    def note_window_resized(self) -> None:
        """After app window resize — wait 1s before starting new thumb extracts."""
        self._defer_extracts = True
        self._resize_timer.start()

    def _on_resize_settled(self) -> None:
        self._defer_extracts = False
        # Repaint timelines so missing cells enqueue now.
        self.updated.emit("")

    def ensure(
        self, source: str, decode_path: str, *, warm_first: bool = True
    ) -> None:
        """Register source + decode path; optionally prefetch the first frame."""
        source = str(Path(source).resolve())
        if not Path(decode_path).is_file():
            decode_path = source
        if not Path(decode_path).is_file():
            return
        self._decode[source] = str(Path(decode_path).resolve())
        # New decode path (e.g. proxy ready) → allow retries of prior failures.
        self._failed = {k: v for k, v in self._failed.items() if k[0] != source}
        out = filmstrip_dir_for(source)
        out.mkdir(parents=True, exist_ok=True)
        self._dirs[source] = out
        if source not in self._duration:
            dur = probe_duration_ms(self._decode[source])
            self._duration[source] = max(1, int(dur) or 1)
        if warm_first:
            # Warm the first frame of the file (t=0).
            self.pixmap_at(source, 0, exact=True, allow_disk=True)
        self.build_finished.emit(source, str(out))
        self.updated.emit(source)

    def set_duration_ms(self, source: str, duration_ms: int) -> None:
        source = str(Path(source).resolve())
        if duration_ms > 0:
            self._duration[source] = int(duration_ms)

    def ensure_duration_ms(self, source: str, fallback_ms: int) -> None:
        """Keep probed file duration; only fill in a fallback when unknown."""
        source = str(Path(source).resolve())
        if source not in self._duration and fallback_ms > 0:
            self._duration[source] = int(fallback_ms)

    def request_times(
        self,
        source: str,
        times_ms: list[int],
        *,
        allow_disk: bool = True,
        enqueue: bool = True,
        sticky_first: int = 0,
        sticky_frames: int = STICKY_TOLERANCE_FRAMES,
    ) -> None:
        """Warm cache / queue extracts only for times not already covered."""
        for i, t in enumerate(times_ms):
            if i < sticky_first:
                self.pixmap_at(
                    source,
                    t,
                    exact=True,
                    allow_disk=allow_disk,
                    enqueue=enqueue,
                    reuse_within_frames=sticky_frames,
                )
            else:
                self.pixmap_at(
                    source,
                    t,
                    exact=True,
                    allow_disk=allow_disk,
                    enqueue=enqueue,
                )

    def has_cached(self, source: str, time_ms: int) -> bool:
        source = str(Path(source).resolve())
        t = max(0, int(time_ms))
        pix = self._pix.get((source, t))
        if pix is not None and not pix.isNull():
            return True
        out = self._dirs.get(source) or filmstrip_dir_for(source)
        path = out / _thumb_name(t)
        return path.is_file() and path.stat().st_size > 0

    def nearest_cached_time(
        self, source: str, time_ms: int, *, max_delta_ms: int
    ) -> int | None:
        """Nearest known thumb timestamp within ``max_delta_ms``, or None."""
        source = str(Path(source).resolve())
        t = max(0, int(time_ms))
        best_ts: int | None = None
        best_d = max_delta_ms + 1
        for (src, ts), pix in self._pix.items():
            if src != source or pix is None or pix.isNull():
                continue
            d = abs(int(ts) - t)
            if d < best_d:
                best_d = d
                best_ts = int(ts)
        if best_ts is not None and best_d <= max_delta_ms:
            return best_ts
        # Also consider on-disk thumbs for this source (cheap name parse).
        out = self._dirs.get(source)
        if out is None or not out.is_dir():
            return best_ts if best_d <= max_delta_ms else None
        for path in out.glob("t*.jpg"):
            name = path.stem  # t00001234
            if len(name) < 2 or not name[1:].isdigit():
                continue
            ts = int(name[1:])
            d = abs(ts - t)
            if d < best_d:
                best_d = d
                best_ts = ts
        return best_ts if best_ts is not None and best_d <= max_delta_ms else None

    def peek_nearest(
        self, source: str, time_ms: int, *, max_delta_ms: int = 120_000
    ) -> QPixmap | None:
        """Return nearest in-memory thumb without starting a new extract."""
        near = self.nearest_cached_time(source, time_ms, max_delta_ms=max_delta_ms)
        if near is None:
            return None
        return self.pixmap_at(source, near, exact=True, allow_disk=True, enqueue=False)

    def pixmap_at(
        self,
        source: str,
        source_time_ms: int,
        *,
        exact: bool = True,
        allow_disk: bool = True,
        reuse_within_frames: int = 0,
        enqueue: bool = True,
    ) -> QPixmap | None:
        source = str(Path(source).resolve())
        t = max(0, int(source_time_ms))
        if not exact:
            # Snap to 1s so nearby tiles can share a seek.
            t = (t // 1000) * 1000
        # Sticky reuse: if a close-enough video frame is cached, keep it.
        if reuse_within_frames > 0:
            tol = sticky_tolerance_ms(reuse_within_frames)
            near = self.nearest_cached_time(source, t, max_delta_ms=tol)
            if near is not None:
                t = near
        key = (source, t)
        cached = self._pix.get(key)
        if cached is not None and not cached.isNull():
            return cached

        out = self._dirs.get(source)
        if out is None:
            cand = filmstrip_dir_for(source)
            cand.mkdir(parents=True, exist_ok=True)
            self._dirs[source] = cand
            out = cand

        path = out / _thumb_name(t)
        if allow_disk and path.is_file() and path.stat().st_size > 0:
            img = QImage(str(path))
            if not img.isNull():
                pix = QPixmap.fromImage(img)
                self._pix[key] = pix
                self._trim_cache()
                return pix

        if not enqueue or self._defer_extracts:
            return None
        # Kick off a background extract; paint a placeholder until ready.
        decode = self._decode.get(source) or source
        self._enqueue(source, decode, t)
        return None

    def _enqueue(self, source: str, decode_path: str, time_ms: int) -> None:
        job = (source, int(time_ms))
        if job in self._pending:
            return
        fails = int(self._failed.get(job, 0))
        if fails >= 3:
            return
        if not Path(decode_path).is_file():
            return
        self._pending.add(job)
        self._queue.append((source, decode_path, int(time_ms)))
        self._pump()

    def _pump(self) -> None:
        while self._active_jobs < _MAX_JOBS and self._queue:
            source, decode_path, time_ms = self._queue.pop(0)
            self._active_jobs += 1
            self._pool.start(_ExtractTask(self, source, decode_path, time_ms))

    def _on_frame_ready(self, source: str, time_ms: int, path: str) -> None:
        self._active_jobs = max(0, self._active_jobs - 1)
        key = (str(Path(source).resolve()), int(time_ms))
        self._pending.discard(key)
        # Also clear pending under the raw source string from the worker.
        self._pending.discard((source, int(time_ms)))
        if path:
            self._failed.pop(key, None)
            self._failed.pop((source, int(time_ms)), None)
            img = QImage(path)
            if not img.isNull():
                self._pix[key] = QPixmap.fromImage(img)
                self._trim_cache()
            self.updated.emit(source)
        else:
            self._failed[key] = int(self._failed.get(key, 0)) + 1
        self._pump()

    def _trim_cache(self) -> None:
        if len(self._pix) > 240:
            for k in list(self._pix.keys())[:60]:
                self._pix.pop(k, None)
