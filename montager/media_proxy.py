from __future__ import annotations

from hashlib import sha1
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable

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


def qt_ffmpeg_backend_enabled() -> bool:
    """True when Qt Multimedia should use the FFmpeg plugin (VP9/WebM/…)."""
    backend = (os.environ.get("QT_MEDIA_BACKEND") or "ffmpeg").strip().lower()
    return backend in {"", "ffmpeg"}


def ensure_qt_ffmpeg_backend() -> None:
    """Force Qt's FFmpeg media backend before QApplication is created."""
    # Windows native WMF cannot play VP9/YouTube downloads; FFmpeg can.
    os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")


def needs_preview_proxy(path: str, codecs: dict[str, str] | None = None) -> bool:
    """True only when the active Qt backend likely cannot play the original.

    With QT_MEDIA_BACKEND=ffmpeg (default for Montager), VP9/WebM play
    directly — no mandatory re-encode. Proxy remains an optional fallback
    on player error / extreme scrub cases.
    """
    if qt_ffmpeg_backend_enabled():
        return False
    ext = Path(path).suffix.lower()
    info = codecs if codecs is not None else probe_codecs(path)
    video = (info.get("video") or "").lower()
    audio = (info.get("audio") or "").lower()
    if ext in {".mp4", ".m4v", ".mov"} and video in _SAFE_VIDEO and audio in _SAFE_AUDIO:
        return False
    return True


def wants_scrub_proxy(path: str, codecs: dict[str, str] | None = None) -> bool:
    """Optional light scrub proxy for huge files (never blocks first Play)."""
    info = codecs if codecs is not None else probe_codecs(path)
    # With FFmpeg backend we do not require a proxy for exotic codecs.
    if not qt_ffmpeg_backend_enabled() and needs_preview_proxy(path, info):
        return True
    return is_heavy_source(path, info)


def proxy_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    path = Path(base) / "MontagerQuest" / "proxy"
    path.mkdir(parents=True, exist_ok=True)
    return path


# First playable chunk so VP9/YouTube is not stuck waiting for a full re-encode.
HEAD_PROXY_SEC = 45


def _source_key(source: str) -> str:
    src = Path(source).resolve()
    try:
        st = src.stat()
        return f"{src}|{st.st_mtime_ns}|{st.st_size}"
    except OSError:
        return str(src)


def proxy_path_for(source: str) -> Path:
    # v5 = faster scrub (≈480p/12fps, hwaccel, Windows MF preferred)
    digest = sha1(f"v5|{_source_key(source)}".encode("utf-8", "replace")).hexdigest()[:20]
    return proxy_cache_dir() / f"{digest}.mp4"


def proxy_head_path_for(source: str) -> Path:
    digest = sha1(
        f"v5head{HEAD_PROXY_SEC}|{_source_key(source)}".encode("utf-8", "replace")
    ).hexdigest()[:20]
    return proxy_cache_dir() / f"{digest}_head.mp4"


def _encoder_candidates() -> list[list[str]]:
    """Prefer encoders that work quickly on typical Windows laptops."""
    # Media Foundation first: usually present; NVENC often fails without CUDA session.
    return [
        ["-c:v", "h264_mf", "-rate_control", "quality", "-quality", "50"],
        ["-c:v", "h264_nvenc", "-preset", "p1", "-rc", "constqp", "-qp", "32", "-bf", "0"],
        ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "32", "-bf", "0"],
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "fastdecode",
            "-crf",
            "30",
            "-threads",
            "2",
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
        "30",
        "-threads",
        "2",
        "-bf",
        "0",
    ]
    return _encoder_cache


def _parse_progress_time_ms(line: str) -> int | None:
    line = line.strip()
    if line.startswith("out_time_ms="):
        try:
            # ffmpeg reports microseconds in out_time_ms despite the name.
            return max(0, int(line.split("=", 1)[1]) // 1000)
        except ValueError:
            return None
    if line.startswith("out_time="):
        val = line.split("=", 1)[1].strip()
        if val == "N/A":
            return None
        m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)", val)
        if not m:
            return None
        h, mi, s = m.groups()
        return int((int(h) * 3600 + int(mi) * 60 + float(s)) * 1000)
    return None


def _run_proxy_encode(
    cmd: list[str],
    *,
    duration_ms: int,
    progress_cb: Callable[[int], None] | None,
) -> tuple[int, str]:
    kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, **kwargs)
    err_chunks: list[str] = []
    last_pct = -1
    assert proc.stdout is not None
    assert proc.stderr is not None
    while True:
        line = proc.stdout.readline()
        if not line:
            break
        t_ms = _parse_progress_time_ms(line)
        if t_ms is None or progress_cb is None or duration_ms <= 0:
            continue
        pct = max(0, min(99, int(t_ms * 100 / duration_ms)))
        if pct != last_pct:
            last_pct = pct
            progress_cb(pct)
    stderr_text = proc.stderr.read() or ""
    err_chunks.append(stderr_text)
    code = proc.wait()
    if progress_cb is not None and code == 0:
        progress_cb(100)
    return code, "".join(err_chunks)


def _unlink_incomplete(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size <= 1024:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _build_proxy_cmd(
    source: str,
    dest: Path,
    *,
    enc: list[str],
    vf: str,
    take_sec: float | None,
    with_audio: bool,
) -> list[str]:
    exe = ffmpeg_exe()
    cmd = [
        exe,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-hwaccel",
        "auto",
    ]
    if take_sec is not None and take_sec > 0:
        # -t before -i limits demux/decode work (much faster head proxy for VP9).
        cmd.extend(["-t", f"{take_sec:.3f}"])
    cmd.extend(["-i", source])
    if with_audio:
        cmd.extend(["-map", "0:v:0?", "-map", "0:a:0?"])
    else:
        cmd.append("-an")
    cmd.extend(
        [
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
        ]
    )
    if with_audio:
        cmd.extend(
            ["-c:a", "aac", "-b:a", "96k", "-ac", "2", "-ar", "44100"]
        )
    cmd.extend(
        ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(dest)]
    )
    return cmd


def _encode_proxy_file(
    source: str,
    dest: Path,
    *,
    duration_ms: int,
    take_sec: float | None = None,
    progress_cb: Callable[[int], None] | None = None,
) -> str:
    _unlink_incomplete(dest)
    enc = _pick_encoder_args()
    vf = "scale=480:-2:force_original_aspect_ratio=decrease,fps=12"
    enc_dur = duration_ms
    if take_sec is not None and take_sec > 0:
        enc_dur = min(duration_ms, int(take_sec * 1000)) if duration_ms > 0 else int(
            take_sec * 1000
        )
    cmd = _build_proxy_cmd(
        source, dest, enc=enc, vf=vf, take_sec=take_sec, with_audio=True
    )
    code, text = _run_proxy_encode(cmd, duration_ms=enc_dur, progress_cb=progress_cb)
    if code == 0 and dest.is_file() and dest.stat().st_size >= 64:
        return str(dest)
    try:
        dest.unlink(missing_ok=True)
    except OSError:
        pass
    cmd_v = _build_proxy_cmd(
        source, dest, enc=enc, vf=vf, take_sec=take_sec, with_audio=False
    )
    code2, text2 = _run_proxy_encode(
        cmd_v, duration_ms=enc_dur, progress_cb=progress_cb
    )
    if code2 != 0 or not dest.is_file() or dest.stat().st_size < 64:
        raise RuntimeError((text or text2)[-2000:] or "Не вдалося створити прев’ю-проксі")
    return str(dest)


def ensure_preview_proxy(
    source: str,
    *,
    force: bool = False,
    progress_cb: Callable[[int], None] | None = None,
    early_cb: Callable[[str], None] | None = None,
) -> str:
    """
    Build a light H.264 scrub proxy for the editor.

    For long / exotic codecs (VP9…): first emit a short head proxy via
    ``early_cb`` so Play can start in seconds, then finish the full proxy.
    Export always uses the original.
    """
    source = str(Path(source).resolve())
    if not Path(source).is_file():
        return source
    dest = proxy_path_for(source)
    if dest.is_file() and dest.stat().st_size > 1024 and not force:
        if progress_cb is not None:
            progress_cb(100)
        return str(dest)

    info = probe_codecs(source)
    try:
        duration_ms = int(info.get("duration_ms") or 0)
    except ValueError:
        duration_ms = 0

    head_dest = proxy_head_path_for(source)
    need_head = duration_ms <= 0 or duration_ms > (HEAD_PROXY_SEC + 5) * 1000
    if need_head:
        if (
            not force
            and head_dest.is_file()
            and head_dest.stat().st_size > 1024
        ):
            if early_cb is not None:
                early_cb(str(head_dest))
        else:

            def _head_prog(pct: int) -> None:
                if progress_cb is not None:
                    # Reserve 0–25% of the bar for the quick head encode.
                    progress_cb(max(0, min(25, int(pct * 0.25))))

            path_head = _encode_proxy_file(
                source,
                head_dest,
                duration_ms=duration_ms,
                take_sec=float(HEAD_PROXY_SEC),
                progress_cb=_head_prog,
            )
            if early_cb is not None:
                early_cb(path_head)

    def _full_prog(pct: int) -> None:
        if progress_cb is not None:
            progress_cb(25 + max(0, min(75, int(pct * 0.75))))

    return _encode_proxy_file(
        source,
        dest,
        duration_ms=duration_ms,
        take_sec=None,
        progress_cb=_full_prog if need_head else progress_cb,
    )


class _ProxyTask(QRunnable):
    def __init__(self, store: "ProxyStore", source: str, *, force: bool) -> None:
        super().__init__()
        self.store = store
        self.source = source
        self.force = force
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            def _prog(pct: int) -> None:
                self.store.progress.emit(self.source, int(pct))

            def _early(path: str) -> None:
                self.store.ready.emit(self.source, path)

            path = ensure_preview_proxy(
                self.source,
                force=self.force,
                progress_cb=_prog,
                early_cb=_early,
            )
            self.store.finished.emit(self.source, path)
        except Exception as exc:  # noqa: BLE001 — surface to UI
            self.store.failed.emit(self.source, str(exc))


class ProxyStore(QObject):
    """Background scrub-proxy builder (CapCut-style). Never blocks the UI thread."""

    ready = Signal(str, str)  # source, playable preview (may be short head)
    finished = Signal(str, str)  # source, full preview_path
    failed = Signal(str, str)  # source, error
    progress = Signal(str, int)  # source, percent 0..100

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
        head = proxy_head_path_for(source)
        if not force and head.is_file() and head.stat().st_size > 1024:
            # Can play immediately while full proxy still builds.
            self.ready.emit(source, str(head))
        self._pending.add(source)
        self._pool.start(_ProxyTask(self, source, force=force))

    def _on_finished(self, source: str, _path: str) -> None:
        self._pending.discard(source)

    def _on_failed(self, source: str, _err: str) -> None:
        self._pending.discard(source)
