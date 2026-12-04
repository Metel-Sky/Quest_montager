from __future__ import annotations

from hashlib import sha1
from pathlib import Path
import os
import subprocess
import sys

from PySide6.QtCore import QObject, QRect, Qt, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap

from montager.export_ffmpeg import ffmpeg_exe


THUMB_W = 132
THUMB_H = 96
FILM_W = 148
FILM_H = 108


def _cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or str(Path.home())
    path = Path(base) / "MontagerQuest" / "media_thumbs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _raw_frame_path(source: str, cover_ms: int) -> Path:
    src = Path(source).resolve()
    try:
        st = src.stat()
        key = f"mt2|{src}|{st.st_mtime_ns}|{st.st_size}|{cover_ms}"
    except OSError:
        key = f"mt2|{src}|{cover_ms}"
    digest = sha1(key.encode("utf-8", "replace")).hexdigest()[:18]
    return _cache_root() / f"{digest}.jpg"


def _run(cmd: list[str]) -> int:
    kwargs: dict = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = startup
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(cmd, capture_output=True, **kwargs).returncode


def extract_poster_frame(
    source: str,
    decode_path: str | None = None,
    *,
    cover_ms: int = 150,
    force: bool = False,
) -> Path | None:
    """Grab one frame (cover_ms) from video for the media bin."""
    out = _raw_frame_path(source, cover_ms)
    if not force and out.is_file() and out.stat().st_size > 64:
        return out
    src = decode_path or source
    if not Path(src).is_file():
        return None
    exe = ffmpeg_exe()
    ss = max(0.0, cover_ms / 1000.0)
    cmd = [
        exe,
        "-y",
        "-ss",
        f"{ss:.3f}",
        "-i",
        src,
        "-frames:v",
        "1",
        "-vf",
        f"scale={THUMB_W}:-2",
        "-q:v",
        "4",
        str(out),
    ]
    if _run(cmd) != 0 or not out.is_file():
        return None
    return out


def filmstrip_pixmap(frame: QImage | QPixmap | str | Path) -> QPixmap:
    """Compose a film-cell look: black strip + sprocket holes + frame (no Player badge)."""
    if isinstance(frame, (str, Path)):
        img = QImage(str(frame))
    elif isinstance(frame, QPixmap):
        img = frame.toImage()
    else:
        img = frame
    canvas = QPixmap(FILM_W, FILM_H)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#0a0a0a"))
    p.drawRoundedRect(0, 0, FILM_W, FILM_H, 3, 3)

    hole_w, hole_h = 7, 9
    gap = 5
    y = 6
    p.setBrush(QColor("#d8d8d8"))
    while y + hole_h < FILM_H - 4:
        p.drawRoundedRect(3, y, hole_w, hole_h, 1.5, 1.5)
        p.drawRoundedRect(FILM_W - 3 - hole_w, y, hole_w, hole_h, 1.5, 1.5)
        y += hole_h + gap

    margin_x = 14
    margin_y = 6
    well = canvas.rect().adjusted(margin_x, margin_y, -margin_x, -margin_y)
    p.setBrush(QColor("#1a1a1a"))
    p.drawRect(well)

    if not img.isNull():
        pix = QPixmap.fromImage(img).scaled(
            well.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (pix.width() - well.width()) // 2)
        sy = max(0, (pix.height() - well.height()) // 2)
        src = QRect(sx, sy, well.width(), well.height())
        p.drawPixmap(well, pix, src)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#000000"), 1))
    p.drawRect(well.adjusted(0, 0, -1, -1))
    p.end()
    return canvas


def _image_poster(source: str) -> QPixmap | None:
    """Poster for PNG/SVG media-bin entries (no ffmpeg)."""
    path = Path(source)
    if not path.is_file():
        return None
    suffix = path.suffix.lower()
    if suffix == ".svg":
        try:
            from PySide6.QtSvg import QSvgRenderer
        except ImportError:
            return None
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            return None
        size = renderer.defaultSize()
        w = max(2, size.width() or THUMB_W)
        h = max(2, size.height() or THUMB_H)
        pix = QPixmap(w, h)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        return pix
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}:
        pix = QPixmap(str(path))
        return None if pix.isNull() else pix
    return None


def media_bin_icon(
    source: str,
    decode_path: str | None = None,
    *,
    cover_ms: int = 150,
    force: bool = False,
) -> QPixmap:
    img = _image_poster(source)
    if img is not None and not img.isNull():
        return filmstrip_pixmap(img)
    frame = extract_poster_frame(source, decode_path, cover_ms=cover_ms, force=force)
    if frame is None:
        blank = QPixmap(THUMB_W, THUMB_H)
        blank.fill(QColor("#333"))
        return filmstrip_pixmap(blank)
    return filmstrip_pixmap(frame)


def placeholder_bin_icon() -> QPixmap:
    blank = QPixmap(THUMB_W, THUMB_H)
    blank.fill(QColor("#333"))
    return filmstrip_pixmap(blank)


class _IconTask(QRunnable):
    def __init__(
        self,
        store: "MediaIconStore",
        source: str,
        decode_path: str | None,
        cover_ms: int,
    ) -> None:
        super().__init__()
        self.store = store
        self.source = source
        self.decode_path = decode_path
        self.cover_ms = cover_ms
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            pm = media_bin_icon(
                self.source,
                self.decode_path,
                cover_ms=self.cover_ms,
            )
        except Exception:
            pm = placeholder_bin_icon()
        self.store.ready.emit(self.source, int(self.cover_ms), pm)


class MediaIconStore(QObject):
    """Background media-bin posters so import never blocks the UI on ffmpeg."""

    ready = Signal(str, int, object)  # source, cover_ms, QPixmap

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pending: set[tuple[str, int]] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)

    def request(
        self,
        source: str,
        decode_path: str | None = None,
        *,
        cover_ms: int = 150,
    ) -> None:
        key = (str(source), int(cover_ms))
        if key in self._pending:
            return
        self._pending.add(key)
        self._pool.start(_IconTask(self, source, decode_path, int(cover_ms)))

    def mark_done(self, source: str, cover_ms: int) -> None:
        self._pending.discard((str(source), int(cover_ms)))
