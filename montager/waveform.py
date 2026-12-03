from __future__ import annotations

from hashlib import sha1
from pathlib import Path
import os
import struct
import subprocess
import sys

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from montager.export_ffmpeg import ffmpeg_exe


PEAK_COUNT = 800
SAMPLE_RATE = 4000


def _cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    path = Path(base) / "MontagerQuest" / "waveform"
    path.mkdir(parents=True, exist_ok=True)
    return path


def peaks_path_for(source: str) -> Path:
    src = Path(source).resolve()
    try:
        st = src.stat()
        key = f"wf2|{src}|{st.st_mtime_ns}|{st.st_size}|{PEAK_COUNT}|{SAMPLE_RATE}"
    except OSError:
        key = f"wf2|{src}|{PEAK_COUNT}|{SAMPLE_RATE}"
    digest = sha1(key.encode("utf-8", "replace")).hexdigest()[:20]
    return _cache_root() / f"{digest}.peaks"


def _run_pcm(cmd: list[str]) -> bytes:
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, **kwargs)
    if proc.returncode != 0:
        return b""
    return proc.stdout or b""


def read_peaks_file(path: Path) -> tuple[list[float], int]:
    """Return (peaks, duration_ms)."""
    try:
        data = path.read_bytes()
    except OSError:
        return [], 0
    if len(data) < 8:
        return [], 0
    if data[:4] == b"QMWF":
        duration_ms = struct.unpack_from("<I", data, 4)[0]
        body = data[8:]
    else:
        duration_ms = 0
        body = data
    n = len(body) // 2
    if n <= 0:
        return [], duration_ms
    vals = struct.unpack("<" + "H" * n, body[: n * 2])
    return [v / 1000.0 for v in vals], duration_ms


def write_peaks_file(path: Path, peaks: list[float], duration_ms: int) -> None:
    try:
        header = b"QMWF" + struct.pack("<I", max(0, int(duration_ms)))
        packed = struct.pack(
            "<" + "H" * len(peaks),
            *[min(1000, int(p * 1000)) for p in peaks],
        )
        path.write_bytes(header + packed)
    except OSError:
        pass


def extract_peaks(decode_path: str) -> tuple[list[float], int]:
    exe = ffmpeg_exe()
    cmd = [
        exe,
        "-hide_banner",
        "-nostats",
        "-i",
        decode_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]
    raw = _run_pcm(cmd)
    if len(raw) < 4:
        return [], 0
    n = len(raw) // 2
    samples = struct.unpack("<" + "h" * n, raw[: n * 2])
    if not samples:
        return [], 0
    duration_ms = int(round(len(samples) * 1000 / SAMPLE_RATE))
    bucket = max(1, len(samples) // PEAK_COUNT)
    peaks: list[float] = []
    for i in range(0, len(samples), bucket):
        chunk = samples[i : i + bucket]
        peak = max(abs(s) for s in chunk) / 32768.0
        peaks.append(min(1.0, peak))
        if len(peaks) >= PEAK_COUNT:
            break
    if not peaks:
        return [], duration_ms
    mx = max(peaks) or 1.0
    if mx >= 0.05:
        peaks = [min(1.0, p / mx) for p in peaks]
    return peaks, duration_ms


def load_or_build_peaks(source: str, decode_path: str) -> tuple[list[float], int]:
    cache = peaks_path_for(source)
    if cache.is_file():
        cached, dur = read_peaks_file(cache)
        if cached:
            return cached, dur
    peaks, dur = extract_peaks(decode_path)
    if peaks:
        write_peaks_file(cache, peaks, dur)
    return peaks, dur


class _PeaksJob(QRunnable):
    def __init__(self, store: WaveformStore, source: str, decode_path: str) -> None:
        super().__init__()
        self.store = store
        self.source = source
        self.decode_path = decode_path

    def run(self) -> None:  # noqa: N802
        load_or_build_peaks(self.source, self.decode_path)
        self.store.build_finished.emit(self.source)


class WaveformStore(QObject):
    """Async cache of audio peak envelopes for timeline drawing."""

    updated = Signal(str)
    build_finished = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._peaks: dict[str, list[float]] = {}
        self._duration_ms: dict[str, int] = {}
        self._pending: set[str] = set()
        self._pool = QThreadPool.globalInstance()
        self.build_finished.connect(self._on_build_finished)

    def _store(self, source: str, peaks: list[float], duration_ms: int) -> None:
        self._peaks[source] = peaks
        self._duration_ms[source] = duration_ms

    def _on_build_finished(self, source: str) -> None:
        self._pending.discard(source)
        cache = peaks_path_for(source)
        peaks, dur = read_peaks_file(cache) if cache.is_file() else ([], 0)
        self._store(source, peaks, dur)
        self.updated.emit(source)

    def peaks(self, source: str) -> list[float]:
        source = str(Path(source).resolve()) if source else ""
        return self._peaks.get(source, [])

    def duration_ms(self, source: str) -> int:
        source = str(Path(source).resolve()) if source else ""
        return self._duration_ms.get(source, 0)

    def ensure(self, source: str, decode_path: str | None = None) -> None:
        if not source:
            return
        source = str(Path(source).resolve())
        if source in self._peaks or source in self._pending:
            return
        cache = peaks_path_for(source)
        if cache.is_file():
            peaks, dur = read_peaks_file(cache)
            self._store(source, peaks, dur)
            if peaks:
                self.updated.emit(source)
                return
        decode = decode_path or source
        if not Path(decode).is_file():
            decode = source
        if not Path(decode).is_file():
            self._store(source, [], 0)
            return
        self._pending.add(source)
        self._pool.start(_PeaksJob(self, source, decode))
