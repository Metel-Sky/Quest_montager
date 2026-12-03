from __future__ import annotations

from hashlib import sha1
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from montager.export_ffmpeg import ffmpeg_exe


# Codecs Qt Multimedia (WMF) usually plays without extras.
_SAFE_VIDEO = {"h264", "avc1", "avc", "mpeg4", "mjpeg", "mp4v"}
_SAFE_AUDIO = {"aac", "mp3", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_u8", "mp2", ""}

# Above this size, play/scrub a light proxy instead of the camera original (CapCut-style).
HEAVY_BYTES = 40 * 1024 * 1024  # 40 MB
HEAVY_DURATION_MS = 120_000  # 2 minutes

_encoder_cache: list[str] | None = None


def _run_capture(cmd: list[str]) -> tuple[int, str]:
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, **kwargs)
    text = (proc.stderr or b"").decode("utf-8", "replace")
    text += (proc.stdout or b"").decode("utf-8", "replace")
    return proc.returncode, text


def probe_codecs(path: str) -> dict[str, str]:
    """Return {'video': 'h264', 'audio': 'aac', 'duration_ms': '...'} from ffmpeg -i."""
    exe = ffmpeg_exe()
    _, text = _run_capture([exe, "-hide_banner", "-i", path])
    video = ""
    audio = ""
    for line in text.splitlines():
        if "Video:" in line and not video:
            m = re.search(r"Video:\s*([A-Za-z0-9_]+)", line)
            if m:
                video = m.group(1).lower()
        if "Audio:" in line and not audio:
            m = re.search(r"Audio:\s*([A-Za-z0-9_]+)", line)
            if m:
                audio = m.group(1).lower()
    duration_ms = "0"
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        h, mi, s = m.groups()
        duration_ms = str(int((int(h) * 3600 + int(mi) * 60 + float(s)) * 1000))
    return {"video": video, "audio": audio, "duration_ms": duration_ms}


def file_size(path: str) -> int:
    try:
        return int(Path(path).stat().st_size)
    except OSError:
        return 0


def is_heavy_source(path: str, codecs: dict[str, str] | None = None) -> bool:
    """True for big/long camera files that should not be played as-is in the editor."""
    if file_size(path) >= HEAVY_BYTES:
        return True
    info = codecs or {}
    try:
        dur = int(info.get("duration_ms") or 0)
    except ValueError:
        dur = 0
    return dur >= HEAVY_DURATION_MS


def needs_preview_proxy(path: str, codecs: dict[str, str] | None = None) -> bool:
    """Proxy required because Qt/WMF likely cannot play the original."""
    ext = Path(path).suffix.lower()
    info = codecs if codecs is not None else probe_codecs(path)
    video = (info.get("video") or "").lower()
    audio = (info.get("audio") or "").lower()
    if ext in {".mp4", ".m4v", ".mov"} and video in _SAFE_VIDEO and audio in _SAFE_AUDIO:
        return False
    return True


def wants_scrub_proxy(path: str, codecs: dict[str, str] | None = None) -> bool:
    """Build a light edit proxy (like CapCut) for smooth timeline work."""
    info = codecs if codecs is not None else probe_codecs(path)
    if needs_preview_proxy(path, info):
        return True
    return is_heavy_source(path, info)


def proxy_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    path = Path(base) / "MontagerQuest" / "proxy"
    path.mkdir(parents=True, exist_ok=True)
    return path


def proxy_path_for(source: str) -> Path:
    src = Path(source).resolve()
    try:
        st = src.stat()
        key = f"{src}|{st.st_mtime_ns}|{st.st_size}"
    except OSError:
        key = str(src)
    # v3 = fast scrub proxy (≈480p, ultrafast / hardware encoder)
    digest = sha1(f"v3|{key}".encode("utf-8", "replace")).hexdigest()[:20]
    return proxy_cache_dir() / f"{digest}.mp4"


def _encoder_candidates() -> list[list[str]]:
    """Prefer hardware encoders so 1–2 GB files finish in the background quickly."""
    return [
        ["-c:v", "h264_nvenc", "-preset", "p1", "-rc", "constqp", "-qp", "28", "-bf", "0"],
        ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "28", "-bf", "0"],
        ["-c:v", "h264_mf", "-rate_control", "quality", "-quality", "70"],
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "fastdecode",
            "-crf",
            "28",
            "-threads",
            "4",
            "-bf",
            "0",
        ],
    ]


def _pick_encoder_args() -> list[str]:
    global _encoder_cache
    if _encoder_cache is not None:
        return _encoder_cache
    exe = ffmpeg_exe()
    with tempfile.TemporaryDirectory(prefix="mq_enc_") as tmp:
        out = Path(tmp) / "t.mp4"
        for args in _encoder_candidates():
            cmd = [
                exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=64x64:d=0.2",
                *args,
                "-pix_fmt",
                "yuv420p",
                "-frames:v",
                "1",
                "-an",
                str(out),
            ]
            code, _ = _run_capture(cmd)
            if code == 0 and out.is_file() and out.stat().st_size > 32:
                _encoder_cache = list(args)
                return _encoder_cache
            try:
                out.unlink(missing_ok=True)
            except OSError:
                pass
    _encoder_cache = [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "fastdecode",
        "-crf",
        "28",
        "-threads",
        "4",
        "-bf",
        "0",
    ]
    return _encoder_cache


def ensure_preview_proxy(source: str, *, force: bool = False) -> str:
    """
    Build a light H.264 scrub proxy for the editor.
    Export always uses the original. May take a while — run in a worker thread.
    """
    source = str(Path(source).resolve())
    if not Path(source).is_file():
        return source
    dest = proxy_path_for(source)
    if dest.is_file() and dest.stat().st_size > 1024 and not force:
        return str(dest)

    exe = ffmpeg_exe()
    enc = _pick_encoder_args()
    # ~480p is enough for timeline preview and seeks much faster than 1080p/4K originals.
    vf = "scale=854:-2:force_original_aspect_ratio=decrease,fps=30"
    cmd = [
        exe,
        "-y",
        "-hide_banner",
        "-i",
        source,
        "-map",
        "0:v:0?",
        "-map",
        "0:a:0?",
        "-vf",
        vf,
        *enc,
        "-pix_fmt",
        "yuv420p",
        "-g",
        "15",
        "-keyint_min",
        "15",
        "-sc_threshold",
        "0",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-ac",
        "2",
        "-ar",
        "44100",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    code, text = _run_capture(cmd)
    if code != 0 or not dest.is_file() or dest.stat().st_size < 64:
        # Video-only fallback (odd audio tracks / broken AAC).
        cmd_v = [
            exe,
            "-y",
            "-hide_banner",
            "-i",
            source,
            "-an",
            "-vf",
            vf,
            *enc,
            "-pix_fmt",
            "yuv420p",
            "-g",
            "15",
            "-movflags",
            "+faststart",
            str(dest),
        ]
        code2, text2 = _run_capture(cmd_v)
        if code2 != 0 or not dest.is_file():
            raise RuntimeError((text or text2)[-2000:] or "Не вдалося створити прев’ю-проксі")
    return str(dest)


class _ProxyTask(QRunnable):
    def __init__(self, store: "ProxyStore", source: str, *, force: bool) -> None:
        super().__init__()
        self.store = store
        self.source = source
        self.force = force
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            path = ensure_preview_proxy(self.source, force=self.force)
            self.store.finished.emit(self.source, path)
        except Exception as exc:  # noqa: BLE001 — surface to UI
            self.store.failed.emit(self.source, str(exc))


class ProxyStore(QObject):
    """Background scrub-proxy builder (CapCut-style). Never blocks the UI thread."""

    finished = Signal(str, str)  # source, preview_path
    failed = Signal(str, str)  # source, error

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pending: set[str] = set()
        # Keep proxy encodes from starving the UI with dozens of filmstrip jobs.
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self.finished.connect(self._on_finished)
        self.failed.connect(self._on_failed)

    def is_pending(self, source: str) -> bool:
        return str(Path(source).resolve()) in self._pending

    def request(self, source: str, *, force: bool = False) -> None:
        source = str(Path(source).resolve())
        if source in self._pending:
            return
        dest = proxy_path_for(source)
        if not force and dest.is_file() and dest.stat().st_size > 1024:
            self.finished.emit(source, str(dest))
            return
        self._pending.add(source)
        self._pool.start(_ProxyTask(self, source, force=force))

    def _on_finished(self, source: str, _path: str) -> None:
        self._pending.discard(source)

    def _on_failed(self, source: str, _err: str) -> None:
        self._pending.discard(source)
