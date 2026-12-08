from __future__ import annotations

from pathlib import Path
import re

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QShortcut,
    QTransform,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".mkv", ".m4v", ".avi"}
MASK_IMAGE_EXTENSIONS = {".png", ".svg"}
# Preview chrome (letterbox around the fitted frame) vs video working canvas.
PREVIEW_LETTERBOX = QColor("#0d1b2a")
VIDEO_CANVAS_BG = QColor("#000000")
PREVIEW_CANVAS_MARGIN_PX = 8


def _local_paths_with_ext(mime, extensions: set[str]) -> list[str]:
    paths: list[str] = []
    if mime is None:
        return paths
    if mime.hasUrls():
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if Path(path).suffix.lower() in extensions and Path(path).is_file():
                paths.append(path)
    elif mime.hasText():
        text = mime.text().strip().strip('"')
        if text and Path(text).suffix.lower() in extensions and Path(text).is_file():
            paths.append(text)
    return paths


def _local_video_paths(mime) -> list[str]:
    return _local_paths_with_ext(mime, VIDEO_EXTENSIONS)


def _local_mask_image_paths(mime) -> list[str]:
    return _local_paths_with_ext(mime, MASK_IMAGE_EXTENSIONS)


class DropPanel(QFrame):
    """QFrame that accepts video file drops anywhere on the panel."""

    files_dropped = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if _local_video_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if _local_video_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = _local_video_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.files_dropped.emit(paths)
        event.acceptProposedAction()


class _MediaFileDropFilter(QObject):
    """Forward Explorer video drops on a widget into the media bin."""

    def __init__(self, on_paths, parent=None) -> None:
        super().__init__(parent)
        self._on_paths = on_paths

    def eventFilter(self, obj, event):  # noqa: N802
        et = event.type()
        if et in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if _local_video_paths(event.mimeData()):
                event.acceptProposedAction()
                return True
            return False
        if et == QEvent.Type.Drop:
            paths = _local_video_paths(event.mimeData())
            if paths:
                self._on_paths(paths)
                event.acceptProposedAction()
                return True
            return False
        return False


class _PreviewDropFilter(QObject):
    """Preview: PNG/SVG → image mask; video → media import."""

    def __init__(self, on_videos, on_mask_images, parent=None) -> None:
        super().__init__(parent)
        self._on_videos = on_videos
        self._on_mask_images = on_mask_images

    def eventFilter(self, obj, event):  # noqa: N802
        et = event.type()
        if et in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if _local_mask_image_paths(event.mimeData()) or _local_video_paths(event.mimeData()):
                event.acceptProposedAction()
                return True
            return False
        if et == QEvent.Type.Drop:
            images = _local_mask_image_paths(event.mimeData())
            if images:
                self._on_mask_images(images)
                event.acceptProposedAction()
                return True
            videos = _local_video_paths(event.mimeData())
            if videos:
                self._on_videos(videos)
                event.acceptProposedAction()
                return True
            return False
        return False


class MediaBinDelegate(QStyledItemDelegate):
    """Draw a red delete cross on hover in the media bin."""

    remove_clicked = Signal(str)

    def _btn_rect(self, option_rect) -> QRect:
        size = 16
        return QRect(option_rect.right() - size - 2, option_rect.top() + 2, size, size)

    def paint(self, painter, option, index) -> None:  # noqa: N802
        super().paint(painter, option, index)
        if not (option.state & QStyle.StateFlag.State_MouseOver):
            return
        btn = self._btn_rect(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e23d3d"))
        painter.drawEllipse(btn)
        pen = QPen(QColor("#ffffff"))
        pen.setWidth(2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        m = 4
        painter.drawLine(btn.left() + m, btn.top() + m, btn.right() - m, btn.bottom() - m)
        painter.drawLine(btn.right() - m, btn.top() + m, btn.left() + m, btn.bottom() - m)
        painter.restore()

    def editorEvent(self, event, model, option, index):  # noqa: N802
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            if (
                event.button() == Qt.MouseButton.LeftButton
                and self._btn_rect(option.rect).contains(event.position().toPoint())
            ):
                if event.type() == QEvent.Type.MouseButtonRelease:
                    path = index.data(Qt.ItemDataRole.UserRole)
                    if path:
                        self.remove_clicked.emit(str(path))
                return True
        return super().editorEvent(event, model, option, index)


class MediaListWidget(QListWidget):
    """Media library: drag out to timeline, drop files in from Explorer."""

    files_dropped = Signal(list)
    remove_requested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.viewport().installEventFilter(self)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QListWidget.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setDropIndicatorShown(False)
        self._bin_delegate = MediaBinDelegate(self)
        self.setItemDelegate(self._bin_delegate)
        self._bin_delegate.remove_clicked.connect(self.remove_requested.emit)

    def mimeData(self, items):  # noqa: N802
        mime = super().mimeData(items)
        paths = [item.data(Qt.ItemDataRole.UserRole) for item in items if item]
        paths = [p for p in paths if p]
        if paths:
            mime.setText(paths[0])
            mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
        return mime

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.viewport():
            et = event.type()
            if et in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
                if _local_video_paths(event.mimeData()):
                    event.acceptProposedAction()
                    return True
            if et == QEvent.Type.Drop:
                paths = _local_video_paths(event.mimeData())
                if paths:
                    self.files_dropped.emit(paths)
                    event.acceptProposedAction()
                    return True
        return super().eventFilter(obj, event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if _local_video_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if _local_video_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = _local_video_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.files_dropped.emit(paths)
        event.acceptProposedAction()


from montager.export_ffmpeg import (
    contiguous_selected_groups,
    export_clip,
    export_clip_group,
    export_timeline,
    group_clips_by_transitions,
    probe_duration_ms,
)
from montager.filmstrip import FilmstripStore
from montager.media_proxy import (
    ProxyStore,
    is_heavy_source,
    needs_preview_proxy,
    probe_codecs,
    wants_scrub_proxy,
)
from montager.media_thumb import (
    FILM_H,
    FILM_W,
    MediaIconStore,
    media_bin_icon,
    placeholder_bin_icon,
)
from montager.models import (
    CANVAS_ASPECT_PRESETS,
    EFFECT_PHOTO_FLASH,
    FRAME_AREA,
    FRAME_CROP,
    FRAME_MODE_AREA,
    FRAME_MODE_LAYOUT,
    ClipEffect,
    MediaItem,
    cover_layout_norm,
    is_frame_area_kind,
    is_framing_kind,
    is_image_mask_kind,
    is_mask_image_path,
    is_mask_kind,
    is_photo_flash_kind,
)
from montager.project import Project
from montager.timeline.widget import TimelineWidget
from montager.ui import icons as tool_icons
from montager.session import (
    apply_dict_to_project,
    load_session,
    project_to_dict,
    save_session,
)
from montager.subtitle_remove import SubtitleCleaner
from montager.ui.crop_overlay import CropOverlay
from montager.ui.format_toggle import FormatToggleSwitch
from montager.ui.mask_overlay import MaskOverlay, OverlayMask, natural_image_norm
from montager.ui.photo_flash_overlay import PhotoFlashItem
from montager.ui.subtitle_overlay import SubtitleOverlay
from montager.ui.style import PANEL_BG, build_app_style
from montager.waveform import WaveformStore


VIDEO_FILTER = "Відео (*.mp4 *.webm *.mov *.mkv *.m4v *.avi);;Усі файли (*.*)"
EXPORT_FILTER = (
    "WebM — малий розмір для гри (*.webm);;MP4 — сумісність (*.mp4)"
)
EXPORT_EXTENSIONS = {".webm", ".mp4"}


def _fmt_ms(ms: int) -> str:
    """Minutes:seconds.tenths×10 — 10 means 100 ms (…10, 20, 30…)."""
    ms = max(0, int(ms))
    ms = (ms // 100) * 100  # 100 ms graduation
    s, milli = divmod(ms, 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    # Show as 10, 20, … 90 (where 10 == 100 ms), not raw milliseconds
    tick = (milli // 100) * 10
    if h:
        return f"{h:d}:{m:02d}:{s:02d}"  # no ms past 1 hour
    return f"{m:02d}:{s:02d}.{tick:02d}"


# Pantone 17-4716 TCX Storm Blue — elapsed time
ELAPSED_TIME_COLOR = "#47788A"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Montager Quest")
        self.resize(1280, 800)
        self._launch_size = (1280, 800)
        # When the window grows past launch (snap / maximize), apply these
        # proportions so the preview stays dominant.
        self._panel_side_frac = 0.13
        self._panel_timeline_frac = 0.18
        self._panel_side_min = 160
        # Preview canvas zoom: 100% = fit in view; slider shows e.g. 50%…200%.
        self._preview_zoom_pct = 100
        self.setStyleSheet(build_app_style())
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)

        self.project = Project()
        self.filmstrip = FilmstripStore(self)
        self.proxy_store = ProxyStore(self)
        # ready = short head proxy (Play in seconds); finished = full scrub proxy
        self.proxy_store.ready.connect(self._on_proxy_ready)
        self.proxy_store.finished.connect(self._on_proxy_ready)
        self.proxy_store.failed.connect(self._on_proxy_failed)
        self.proxy_store.progress.connect(self._on_proxy_progress)
        self.media_icons = MediaIconStore(self)
        self.media_icons.ready.connect(self._on_media_icon_ready)
        self._play_when_proxy_ready: set[str] = set()
        self._codec_cache: dict[str, dict[str, str]] = {}
        self._crop_editing = False
        self._crop_committing = False
        self._crop_clip_id = ""
        self._crop_mode = FRAME_MODE_AREA  # area | layout
        self._crop_live_layout: tuple[float, float, float, float] | None = None
        self._crop_live_area: tuple[float, float, float, float] | None = None
        self._crop_revert: dict | None = None
        self._media_drop_filter: _MediaFileDropFilter | None = None
        self._preview_drop_filter: _PreviewDropFilter | None = None
        self.waveform = WaveformStore(self)
        self._scrubbing = False
        self._syncing_from_player = False
        self._was_playing_before_scrub = False
        self._pending_player_seek_ms: int | None = None
        self._force_player_seek = False
        # Gate QMediaPlayer.setPosition — rapid seeks can hard-crash Qt FFmpeg/WMF.
        self._seek_busy = False
        self._want_seek_player: QMediaPlayer | None = None
        self._want_seek_source_ms: int | None = None
        self._finishing_playback = False
        # After EndOfMedia: queue seek/play until LoadedMedia (setPosition on EOF Aborts).
        self._eof_revive_seek_ms: int | None = None
        self._eof_revive_play = False
        self._last_av_clip_id = ""
        self._last_play_path = ""
        self._last_sources_sig: tuple = ()
        self._media_icon_cache: dict[tuple[str, int], object] = {}

        self._scrub_seek_timer = QTimer(self)
        self._scrub_seek_timer.setSingleShot(True)
        self._scrub_seek_timer.setInterval(250)
        self._scrub_seek_timer.timeout.connect(self._flush_player_seek)
        self._scrub_ui_timer = QTimer(self)
        self._scrub_ui_timer.setSingleShot(True)
        self._scrub_ui_timer.setInterval(250)  # playhead/scrubber render every 250 ms
        self._scrub_ui_timer.timeout.connect(self._flush_scrub_ui)
        self._scrub_ui_dirty = False
        self._seek_busy_timer = QTimer(self)
        self._seek_busy_timer.setSingleShot(True)
        self._seek_busy_timer.setInterval(80)
        self._seek_busy_timer.timeout.connect(self._on_seek_slot_free)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        # Second deck for live dissolve preview between clips.
        self.player_b = QMediaPlayer(self)
        self.audio_b = QAudioOutput(self)
        self.player_b.setAudioOutput(self.audio_b)
        self.audio_b.setVolume(0.0)
        self.video_item = QGraphicsVideoItem()
        self.video_item_b = QGraphicsVideoItem()
        self.video_item_b.setOpacity(0.0)
        self.video_scene = QGraphicsScene(self)
        # Fixed working area (= source frame). Video may move under it and is clipped.
        self._video_canvas = QGraphicsRectItem()
        self._video_canvas.setPen(QPen(Qt.PenStyle.NoPen))
        self._video_canvas.setBrush(QBrush(VIDEO_CANVAS_BG))
        self._video_canvas.setFlag(
            QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape, True
        )
        self.video_scene.addItem(self._video_canvas)
        self.video_item_b.setParentItem(self._video_canvas)  # under A
        self.video_item.setParentItem(self._video_canvas)
        # Flash sits in the scene above the video so the center hole shows frames
        # (a translucent QWidget over QGraphicsVideoItem only reveals black).
        self.flash_overlay = PhotoFlashItem(self._video_canvas)
        self.flash_overlay.setVisible(False)
        self.video_view = QGraphicsView(self.video_scene)
        self.video_view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_view.setFrameShape(QFrame.Shape.NoFrame)
        # Dark-blue letterbox around the fitted frame; black = video canvas only.
        self.video_view.setStyleSheet(
            f"background: {PREVIEW_LETTERBOX.name()}; border: none;"
        )
        self.video_view.setBackgroundBrush(QBrush(PREVIEW_LETTERBOX))
        self.video_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.video_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.video_scene.setBackgroundBrush(QBrush(VIDEO_CANVAS_BG))
        self.player.setVideoOutput(self.video_item)
        self.player_b.setVideoOutput(self.video_item_b)
        self.video_item.nativeSizeChanged.connect(self._fit_video_item)
        self.video_item_b.nativeSizeChanged.connect(self._fit_video_item)
        self._pending_show_first_frame = False
        self._last_play_path_b = ""
        self._transition_preview_active = False
        self.mask_overlay = MaskOverlay(self.video_view)
        self.mask_overlay.hide()
        self.mask_overlay.mask_edit_started.connect(self._on_mask_edit_started)
        self.mask_overlay.mask_pct_changed.connect(self._on_mask_pct_dragged)
        self.mask_overlay.image_rect_changed.connect(self._on_image_mask_rect_dragged)
        self.mask_overlay.mask_edit_finished.connect(self._on_mask_edit_finished)
        self.mask_overlay.image_selected.connect(self._on_preview_image_selected)
        self.mask_overlay.video_selected.connect(self._on_preview_video_selected)
        self.crop_overlay = CropOverlay(self.video_view)
        self.crop_overlay.hide()
        self.subtitle_overlay = SubtitleOverlay(self.video_view)
        self.subtitle_overlay.hide()
        self._subtitle_editing = False
        self._subtitle_clip_id = ""
        self._subtitle_progress: QProgressDialog | None = None
        self.subtitle_cleaner = SubtitleCleaner(self)
        self.subtitle_cleaner.progress.connect(self._on_subtitle_progress)
        self.subtitle_cleaner.finished.connect(self._on_subtitle_finished)
        self.subtitle_cleaner.failed.connect(self._on_subtitle_failed)
        self.video_view.installEventFilter(self)
        # Coalesce splitter/panel resizes so the canvas re-fits the preview window.
        self._preview_fit_timer = QTimer(self)
        self._preview_fit_timer.setSingleShot(True)
        self._preview_fit_timer.setInterval(0)
        self._preview_fit_timer.timeout.connect(self._fit_video_item)
        self._mask_gesture = False
        self._active_effect_id = ""
        self._preview_sel = "video"  # "video" | "image"

        self._build_menu()
        self._build_ui()
        self._bind()
        self._restoring_session = False
        self._session_timer = QTimer(self)
        self._session_timer.setSingleShot(True)
        self._session_timer.setInterval(900)
        self._session_timer.timeout.connect(self._save_session)
        self.project.changed.connect(self._schedule_session_save)
        self.project.mask_changed.connect(lambda *_: self._schedule_session_save())
        self._restore_last_session()
        self._sync_props()
        self._update_time_labels()
        self._sync_mask_overlay()

        self._tick = QTimer(self)
        self._tick.setInterval(33)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()

    def _menu_word_btn(self, text: str, menu: QMenu) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("menuWordBtn")
        btn.setText(text)
        btn.setMenu(menu)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        btn.setAutoRaise(True)
        return btn

    def _build_menu(self) -> None:
        # Native menubar unused — custom top strip (File/Edit left, Export right)
        self.menuBar().hide()

        self.act_import = QAction("Імпорт…", self)
        self.act_import.setShortcut(QKeySequence("Ctrl+I"))
        self.act_import.triggered.connect(self.import_files)
        self.addAction(self.act_import)

        self.act_export_all = QAction("Зберегти відео…", self)
        self.act_export_all.setShortcut(QKeySequence("Ctrl+S"))
        self.act_export_all.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_export_all.triggered.connect(self.export_all)
        self.addAction(self.act_export_all)

        self.act_export_clip = QAction("Експортувати вибране…", self)
        self.act_export_clip.setShortcut(QKeySequence("Ctrl+E"))
        self.act_export_clip.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_export_clip.triggered.connect(self.export_selected)
        self.addAction(self.act_export_clip)

        self.act_export_each = QAction("Зберегти всі відео окремо…", self)
        self.act_export_each.triggered.connect(self.export_each_clip)
        self.addAction(self.act_export_each)

        self.act_quit = QAction("Вихід", self)
        self.act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        self.act_quit.triggered.connect(self.close)
        self.addAction(self.act_quit)

        self.act_undo = QAction("Назад", self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.triggered.connect(self._history_undo)
        self.addAction(self.act_undo)

        self.act_redo = QAction("Вперед", self)
        self.act_redo.setShortcuts([QKeySequence.StandardKey.Redo, QKeySequence("Ctrl+Y")])
        self.act_redo.triggered.connect(self._history_redo)
        self.addAction(self.act_redo)

        self.file_menu = QMenu(self)
        self.file_menu.addAction(self.act_import)
        self.file_menu.addAction(self.act_export_all)
        self.file_menu.addAction(self.act_export_clip)
        self.file_menu.addAction(self.act_export_each)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.act_quit)

        self.act_copy = QAction("Копіювати", self)
        self.act_copy.setShortcut(QKeySequence("Ctrl+C"))
        self.act_copy.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_copy.triggered.connect(self.do_copy)
        self.addAction(self.act_copy)

        self.act_paste = QAction("Вставити", self)
        self.act_paste.setShortcut(QKeySequence("Ctrl+V"))
        self.act_paste.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_paste.triggered.connect(self.do_paste)
        self.addAction(self.act_paste)

        self.act_duplicate = QAction("Дублювати", self)
        self.act_duplicate.setShortcut(QKeySequence("Ctrl+D"))
        self.act_duplicate.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_duplicate.triggered.connect(self.do_duplicate)
        self.addAction(self.act_duplicate)

        self.act_repeat = QAction("Повторити…", self)
        self.act_repeat.setShortcut(QKeySequence("Ctrl+R"))
        self.act_repeat.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_repeat.triggered.connect(self.do_repeat)
        self.addAction(self.act_repeat)

        self.act_fit_timeline = QAction("Вмістити смугу у вікно", self)
        self.act_fit_timeline.setShortcut(QKeySequence("Ctrl+0"))
        self.act_fit_timeline.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.act_fit_timeline.triggered.connect(self.fit_timeline_to_window)
        self.addAction(self.act_fit_timeline)

        self.edit_menu = QMenu(self)
        self.edit_menu.addAction(self.act_undo)
        self.edit_menu.addAction(self.act_redo)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.act_copy)
        self.edit_menu.addAction(self.act_paste)
        self.edit_menu.addAction(self.act_duplicate)
        self.edit_menu.addAction(self.act_repeat)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.act_fit_timeline)

        self.act_about = QAction("Про програму / About…", self)
        self.act_about.triggered.connect(self.show_about)
        self.addAction(self.act_about)

        self.info_menu = QMenu(self)
        self.info_menu.addAction(self.act_about)

        self.export_menu = QMenu(self)
        self.export_menu.addAction(self.act_export_all)
        self.export_menu.addAction(self.act_export_clip)
        self.export_menu.addAction(self.act_export_each)

    def _build_top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("topBar")
        bar.setFixedHeight(28)
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 0, 8, 0)
        row.setSpacing(2)
        self._file_btn = self._menu_word_btn("File", self.file_menu)
        setattr(self._file_btn, "_lm_src", True)
        self._file_btn.installEventFilter(self)
        row.addWidget(self._file_btn)
        row.addWidget(self._menu_word_btn("Edit", self.edit_menu))
        row.addWidget(self._menu_word_btn("Info", self.info_menu))
        row.addStretch(1)
        export_btn = QToolButton()
        export_btn.setObjectName("exportBtn")
        export_btn.setText("Export")
        export_btn.setMenu(self.export_menu)
        export_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        export_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        export_btn.setAutoRaise(True)
        row.addWidget(export_btn)
        return bar

    def _zone(self, title: str, object_name: str, *, droppable: bool = False) -> tuple[QFrame, QVBoxLayout]:
        frame: QFrame = DropPanel() if droppable else QFrame()
        frame.setObjectName(object_name)
        frame.setFrameShape(QFrame.Shape.NoFrame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(6)
        label = QLabel(title)
        label.setObjectName("zoneTitle")
        label.setAutoFillBackground(False)
        layout.addWidget(label)
        return frame, layout

    def _enable_media_file_drop(self, widget: QWidget) -> None:
        """Accept Explorer video drops on this widget → import into media bin."""
        if widget is None:
            return
        if self._media_drop_filter is None:
            self._media_drop_filter = _MediaFileDropFilter(self.import_paths, self)
        widget.setAcceptDrops(True)
        widget.installEventFilter(self._media_drop_filter)
        viewport = getattr(widget, "viewport", None)
        if callable(viewport):
            vp = viewport()
            if vp is not None:
                vp.setAcceptDrops(True)
                vp.installEventFilter(self._media_drop_filter)

    def _enable_media_file_drop_tree(self, root: QWidget) -> None:
        """Enable media drops on a panel and every nested widget."""
        if root is None:
            return
        self._enable_media_file_drop(root)
        for child in root.findChildren(QWidget):
            self._enable_media_file_drop(child)

    def _enable_preview_drop(self, widget: QWidget) -> None:
        """Accept video (→ media) and PNG/SVG (→ image mask) on preview."""
        if widget is None:
            return
        if self._preview_drop_filter is None:
            self._preview_drop_filter = _PreviewDropFilter(
                self.import_paths, self._on_mask_images_dropped, self
            )
        widget.setAcceptDrops(True)
        widget.installEventFilter(self._preview_drop_filter)
        viewport = getattr(widget, "viewport", None)
        if callable(viewport):
            vp = viewport()
            if vp is not None:
                vp.setAcceptDrops(True)
                vp.installEventFilter(self._preview_drop_filter)

    def _enable_preview_drop_tree(self, root: QWidget) -> None:
        if root is None:
            return
        # Preview DropPanel was video-only — accept PNG/SVG masks too.
        if isinstance(root, DropPanel):
            try:
                root.files_dropped.disconnect(self.import_paths)
            except (TypeError, RuntimeError):
                pass
            root.dragEnterEvent = (  # type: ignore[method-assign]
                lambda event: self._preview_panel_drag(event)
            )
            root.dragMoveEvent = (  # type: ignore[method-assign]
                lambda event: self._preview_panel_drag(event)
            )
            root.dropEvent = (  # type: ignore[method-assign]
                lambda event: self._preview_panel_drop(event)
            )
        self._enable_preview_drop(root)
        for child in root.findChildren(QWidget):
            self._enable_preview_drop(child)

    def _preview_panel_drag(self, event) -> None:
        if _local_mask_image_paths(event.mimeData()) or _local_video_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def _preview_panel_drop(self, event) -> None:
        images = _local_mask_image_paths(event.mimeData())
        videos = _local_video_paths(event.mimeData())
        if not images and not videos:
            event.ignore()
            return
        if images:
            self._on_mask_images_dropped(images)
        if videos:
            self.import_paths(videos)
        event.acceptProposedAction()

    def _tool_btn(self, icon: QIcon, tip: str, slot) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("toolIconBtn")
        btn.setIcon(icon)
        btn.setIconSize(QSize(tool_icons.ICON_SIZE, tool_icons.ICON_SIZE))
        btn.setFixedSize(tool_icons.BTN_SIZE, tool_icons.BTN_SIZE)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setAutoRaise(True)
        btn.setToolTip(tip)
        btn.setToolTipDuration(4000)
        btn.clicked.connect(slot)
        return btn

    def _tool_separator(self) -> QWidget:
        """1px light-gray divider; 5px gap from top/bottom of the tools block."""
        wrap = QWidget()
        wrap.setObjectName("toolSepWrap")
        wrap.setFixedWidth(13)
        wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(0)
        line = QFrame()
        line.setObjectName("toolSep")
        line.setFrameShape(QFrame.Shape.NoFrame)
        line.setFixedWidth(1)
        line.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay.addWidget(line)
        return wrap

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        # 10px left/right from window edge (was 5 + extra 5)
        outer.setContentsMargins(10, 5, 10, 10)  # +5px from window bottom
        outer.setSpacing(5)

        # Top strip: File / Edit / Info (left) · Export (right)
        outer.addWidget(self._build_top_bar(), 0)

        # Vertical splitter: top workspace + timeline (tools fixed, not resizable)
        self.main_vsplit = QSplitter(Qt.Orientation.Vertical)
        self.main_vsplit.setHandleWidth(5)
        self.main_vsplit.setChildrenCollapsible(False)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.setHandleWidth(5)
        top.setChildrenCollapsible(False)
        self.top_hsplit = top

        # --- Left column: МЕДІА 60% + НАКЛАДЕНІ ЕФЕКТИ 40%, 5px gap ---
        left_split = QSplitter(Qt.Orientation.Vertical)
        left_split.setObjectName("leftColumnSplit")
        left_split.setHandleWidth(5)
        left_split.setChildrenCollapsible(False)

        media, media_l = self._zone("МЕДІА", "mediaPanel", droppable=True)
        assert isinstance(media, DropPanel)
        media.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        media_title = media_l.itemAt(0).widget()
        if isinstance(media_title, QLabel):
            media_title.setObjectName("mediaTitle")
            media_title.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            self.media_title = media_title
        media.files_dropped.connect(self.import_paths)
        self.btn_import = QPushButton("Імпорт")
        self.btn_import.setObjectName("importBtn")
        self.btn_import.clicked.connect(self.import_files)
        media_l.addWidget(self.btn_import)
        self.source_list = MediaListWidget()
        self.source_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.source_list.setIconSize(QSize(FILM_W, FILM_H))
        self.source_list.setGridSize(QSize(FILM_W + 16, FILM_H + 42))
        self.source_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.source_list.setMovement(QListWidget.Movement.Static)
        self.source_list.setWordWrap(True)
        self.source_list.setSpacing(8)
        self.source_list.setUniformItemSizes(True)
        self.source_list.itemDoubleClicked.connect(self._add_source_to_timeline)
        self.source_list.files_dropped.connect(self.import_paths)
        self.source_list.remove_requested.connect(self._remove_media_source)
        media_l.addWidget(self.source_list, 1)
        left_split.addWidget(media)
        self.left_split = left_split

        fx, fx_l = self._zone("", "effectsPanel", droppable=True)
        assert isinstance(fx, DropPanel)
        fx.files_dropped.connect(self.import_paths)
        fx.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        empty_title = fx_l.itemAt(0).widget()
        if empty_title is not None:
            empty_title.hide()
        fx_l.setContentsMargins(6, 4, 6, 6)
        fx_l.setSpacing(6)

        # Collapsible header: centered title + chevron on the right
        self.fx_header = QWidget()
        self.fx_header.setObjectName("effectsHeader")
        self.fx_header.setCursor(Qt.CursorShape.PointingHandCursor)
        hdr = QHBoxLayout(self.fx_header)
        hdr.setContentsMargins(4, 2, 2, 2)
        hdr.setSpacing(0)
        self.fx_title = QLabel("НАКЛАДЕНІ ЕФЕКТИ")
        self.fx_title.setObjectName("effectsTitle")
        self.fx_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fx_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hdr.addWidget(self.fx_title, 1)
        self.fx_chevron = QToolButton()
        self.fx_chevron.setObjectName("effectsChevron")
        self.fx_chevron.setText("▼")
        self.fx_chevron.setAutoRaise(True)
        self.fx_chevron.setFixedSize(28, 22)
        self.fx_chevron.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fx_chevron.clicked.connect(self._toggle_effects_panel)
        hdr.addWidget(self.fx_chevron, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.fx_header.installEventFilter(self)
        fx_l.addWidget(self.fx_header)

        self.effects_list = QListWidget()
        self.effects_list.setObjectName("effectsList")
        self.effects_list.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.effects_list.itemSelectionChanged.connect(self._on_effect_selection_changed)
        fx_l.addWidget(self.effects_list, 1)
        left_split.addWidget(fx)
        self.fx_panel = fx

        self._fx_expanded = True
        self._fx_saved_size = 240
        self._fx_split_anim: QVariantAnimation | None = None
        self._fx_list_anim: QPropertyAnimation | None = None

        left_split.setStretchFactor(0, 6)
        left_split.setStretchFactor(1, 4)
        left_split.setSizes([360, 240])
        top.addWidget(left_split)

        # --- Preview (center) ---
        preview, preview_l = self._zone("ПРЕВ’Ю", "previewPanel", droppable=True)
        assert isinstance(preview, DropPanel)
        preview.files_dropped.connect(self.import_paths)
        preview.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        preview_title = preview_l.itemAt(0).widget()
        # Header: title centered, crop-reset button on the right (visible in Crop mode).
        if isinstance(preview_title, QLabel):
            preview_l.removeWidget(preview_title)
            preview_title.setObjectName("mediaTitle")
            preview_title.setAlignment(
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
            )
            preview_header = QWidget()
            preview_header.setObjectName("previewHeader")
            ph_l = QHBoxLayout(preview_header)
            ph_l.setContentsMargins(0, 0, 0, 0)
            ph_l.setSpacing(6)
            ph_l.addWidget(preview_title, 1)

            self.btn_preview_zoom = QToolButton()
            self.btn_preview_zoom.setObjectName("previewZoomBtn")
            self.btn_preview_zoom.setIcon(tool_icons.icon_preview_zoom())
            self.btn_preview_zoom.setIconSize(QSize(22, 22))
            self.btn_preview_zoom.setFixedSize(24, 24)
            self.btn_preview_zoom.setAutoRaise(True)
            self.btn_preview_zoom.setCheckable(True)
            self.btn_preview_zoom.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_preview_zoom.setToolTip("Приблизити / віддалити канвас")
            self.btn_preview_zoom.toggled.connect(self._toggle_preview_zoom_slider)
            ph_l.addWidget(self.btn_preview_zoom, 0, Qt.AlignmentFlag.AlignVCenter)

            self.preview_zoom_box = QWidget()
            self.preview_zoom_box.setObjectName("previewZoomBox")
            zoom_l = QHBoxLayout(self.preview_zoom_box)
            zoom_l.setContentsMargins(0, 0, 0, 0)
            zoom_l.setSpacing(6)
            self.preview_zoom_slider = QSlider(Qt.Orientation.Horizontal)
            self.preview_zoom_slider.setObjectName("previewZoomSlider")
            self.preview_zoom_slider.setRange(25, 200)
            self.preview_zoom_slider.setValue(100)
            self.preview_zoom_slider.setFixedWidth(120)
            self.preview_zoom_slider.setToolTip("Масштаб канвасу")
            self.preview_zoom_slider.valueChanged.connect(self._on_preview_zoom_changed)
            zoom_l.addWidget(self.preview_zoom_slider, 0, Qt.AlignmentFlag.AlignVCenter)
            self.preview_zoom_label = QLabel("100%")
            self.preview_zoom_label.setObjectName("previewZoomLabel")
            self.preview_zoom_label.setFixedWidth(40)
            self.preview_zoom_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            zoom_l.addWidget(self.preview_zoom_label, 0, Qt.AlignmentFlag.AlignVCenter)
            self.preview_zoom_box.hide()
            ph_l.addWidget(self.preview_zoom_box, 0, Qt.AlignmentFlag.AlignVCenter)

            self.btn_crop_reset = QToolButton()
            self.btn_crop_reset.setObjectName("cropResetBtn")
            self.btn_crop_reset.setIcon(tool_icons.icon_crop_reset())
            self.btn_crop_reset.setIconSize(QSize(22, 22))
            self.btn_crop_reset.setFixedSize(24, 24)
            self.btn_crop_reset.setAutoRaise(True)
            self.btn_crop_reset.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_crop_reset.setToolTip("Повернути відео до початкового розміру")
            self.btn_crop_reset.clicked.connect(self._reset_crop_frame)
            self.btn_crop_reset.hide()
            ph_l.addWidget(self.btn_crop_reset, 0, Qt.AlignmentFlag.AlignVCenter)
            preview_l.insertWidget(0, preview_header)
        else:
            self.btn_crop_reset = None
            self.btn_preview_zoom = None
            self.preview_zoom_box = None
            self.preview_zoom_slider = None
            self.preview_zoom_label = None
        self.video_view.setMinimumSize(320, 180)
        self.video_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        preview_l.addWidget(self.video_view, 1)

        transport = QHBoxLayout()
        transport.setContentsMargins(0, 4, 0, 0)
        transport.setSpacing(0)

        # Equal-stretch side slots keep Play + times geometrically centered.
        left_slot = QHBoxLayout()
        left_slot.setContentsMargins(0, 0, 0, 0)
        left_slot.setSpacing(8)
        self.btn_mirror_preview = self._tool_btn(
            tool_icons.icon_mirror(),
            "Віддзеркалити все відео",
            self.do_mirror_all,
        )
        left_slot.addWidget(self.btn_mirror_preview, 0, Qt.AlignmentFlag.AlignVCenter)

        self.crop_edit_bar = QWidget()
        self.crop_edit_bar.setObjectName("cropEditBar")
        self.crop_edit_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.crop_edit_bar.setAutoFillBackground(False)
        crop_edit_l = QHBoxLayout(self.crop_edit_bar)
        crop_edit_l.setContentsMargins(0, 0, 0, 0)
        crop_edit_l.setSpacing(4)
        self.btn_crop_mode_area = QPushButton("Кроп")
        self.btn_crop_mode_area.setObjectName("cropEditBtn")
        self.btn_crop_mode_area.setCheckable(True)
        self.btn_crop_mode_area.setToolTip(
            "Кроп по робочому канвасу (можна вийти за межі відео)"
        )
        self.btn_crop_mode_area.clicked.connect(
            lambda: self._set_crop_edit_mode(FRAME_MODE_AREA)
        )
        self.btn_crop_mode_layout = QPushButton("Масштаб")
        self.btn_crop_mode_layout.setObjectName("cropEditBtn")
        self.btn_crop_mode_layout.setCheckable(True)
        self.btn_crop_mode_layout.setToolTip(
            "Масштаб/позиція відео на чорному фоні · Ctrl + коліщатко — приблизити / віддалити"
        )
        self.btn_crop_mode_layout.clicked.connect(
            lambda: self._set_crop_edit_mode(FRAME_MODE_LAYOUT)
        )
        self.btn_crop_apply = QPushButton("Застосувати")
        self.btn_crop_apply.setObjectName("cropEditBtn")
        self.btn_crop_apply.setToolTip("Застосувати кроп / масштаб для вибраного кліпу")
        self.btn_crop_apply.clicked.connect(self._apply_crop_frame)
        self.btn_crop_cancel = QPushButton("Скасувати")
        self.btn_crop_cancel.setObjectName("cropEditBtn")
        self.btn_crop_cancel.clicked.connect(self._cancel_crop_frame)
        self.crop_overlay.rect_changed.connect(self._on_crop_rect_live)
        crop_edit_l.addWidget(self.btn_crop_mode_area)
        crop_edit_l.addWidget(self.btn_crop_mode_layout)
        crop_edit_l.addWidget(self.btn_crop_apply)
        crop_edit_l.addWidget(self.btn_crop_cancel)
        self.crop_edit_bar.hide()
        left_slot.addWidget(self.crop_edit_bar, 0, Qt.AlignmentFlag.AlignVCenter)

        self.subtitle_edit_bar = QWidget()
        self.subtitle_edit_bar.setObjectName("cropEditBar")
        self.subtitle_edit_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.subtitle_edit_bar.setAutoFillBackground(False)
        sub_edit_l = QHBoxLayout(self.subtitle_edit_bar)
        sub_edit_l.setContentsMargins(0, 0, 0, 0)
        sub_edit_l.setSpacing(4)
        self.subtitle_hint = QLabel("Зона субтитрів")
        self.subtitle_hint.setObjectName("timeLabel")
        self.btn_subtitle_apply = QPushButton("Прибрати")
        self.btn_subtitle_apply.setObjectName("cropEditBtn")
        self.btn_subtitle_apply.setToolTip(
            "Проаналізувати зону і прибрати впалений текст з кліпу"
        )
        self.btn_subtitle_apply.clicked.connect(self._apply_subtitle_remove)
        self.btn_subtitle_cancel = QPushButton("Скасувати")
        self.btn_subtitle_cancel.setObjectName("cropEditBtn")
        self.btn_subtitle_cancel.clicked.connect(self._cancel_subtitle_edit)
        sub_edit_l.addWidget(self.subtitle_hint)
        sub_edit_l.addWidget(self.btn_subtitle_apply)
        sub_edit_l.addWidget(self.btn_subtitle_cancel)
        self.subtitle_edit_bar.hide()
        left_slot.addWidget(self.subtitle_edit_bar, 0, Qt.AlignmentFlag.AlignVCenter)

        left_slot.addStretch(1)
        transport.addLayout(left_slot, 1)

        # Play cluster: elapsed —25px— play —25px— remaining
        play_row = QHBoxLayout()
        play_row.setContentsMargins(0, 0, 0, 0)
        play_row.setSpacing(25)

        self.time_elapsed_label = QLabel("00:00.00")
        self.time_elapsed_label.setObjectName("timeLabel")
        self.time_elapsed_label.setTextFormat(Qt.TextFormat.RichText)
        self.time_elapsed_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        play_row.addWidget(self.time_elapsed_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_play = QPushButton()
        self.btn_play.setObjectName("playBtn")
        self.btn_play.setIcon(tool_icons.icon_play())
        self.btn_play.setIconSize(QSize(tool_icons.PLAY_BTN_W, tool_icons.PLAY_BTN_H))
        self.btn_play.setFixedSize(tool_icons.PLAY_BTN_W, tool_icons.PLAY_BTN_H)
        self.btn_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_play.clicked.connect(self.toggle_play)
        play_row.addWidget(self.btn_play, 0, Qt.AlignmentFlag.AlignCenter)

        self.time_remaining_label = QLabel("00:00.00")
        self.time_remaining_label.setObjectName("timeLabel")
        self.time_remaining_label.setTextFormat(Qt.TextFormat.RichText)
        self.time_remaining_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        play_row.addWidget(self.time_remaining_label, 0, Qt.AlignmentFlag.AlignVCenter)
        transport.addLayout(play_row, 0)

        # Right: aspect presets hug the crop icon (mirror of left crop bar ↔ mirror).
        right_slot = QHBoxLayout()
        right_slot.setContentsMargins(0, 0, 0, 0)
        right_slot.setSpacing(8)
        right_slot.addStretch(1)

        self.aspect_bar = QWidget()
        self.aspect_bar.setObjectName("aspectBtns")
        aspect_l = QHBoxLayout(self.aspect_bar)
        aspect_l.setContentsMargins(0, 0, 0, 0)
        aspect_l.setSpacing(4)
        self._aspect_group = QButtonGroup(self)
        # Not exclusive — click the active preset again to return to source frame.
        self._aspect_group.setExclusive(False)
        self._aspect_btns: dict[str, QPushButton] = {}
        tips = {
            "16:9": "Екран 16:9 (YouTube / TV / Full HD)",
            "4:3": "Екран 4:3 (класичний)",
            "21:9": "Екран 21:9 (кіно / ультраширокий)",
        }
        for key in CANVAS_ASPECT_PRESETS:
            btn = QPushButton(key)
            btn.setObjectName("aspectBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(
                tips.get(key, f"Екран {key}")
                + "\nПовторний клік — кадр джерела"
            )
            btn.clicked.connect(lambda checked=False, k=key: self._on_aspect_clicked(k))
            self._aspect_group.addButton(btn)
            self._aspect_btns[key] = btn
            aspect_l.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.aspect_bar.hide()  # only while Crop / scale menu is open
        right_slot.addWidget(self.aspect_bar, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_crop = self._tool_btn(
            tool_icons.icon_crop(),
            "Кроп / масштаб кадру — область або розмір на чорному фоні",
            self.toggle_crop_frame,
        )
        right_slot.addWidget(self.btn_crop, 0, Qt.AlignmentFlag.AlignVCenter)
        transport.addLayout(right_slot, 1)
        self._sync_aspect_buttons()

        # Keep old name as alias for any leftover references.
        self.time_label = self.time_elapsed_label

        preview_l.addLayout(transport)
        top.addWidget(preview)

        # --- Props (right) — no file drops (clip settings only) ---
        props, props_l = self._zone("КЛІП", "propsPanel", droppable=False)
        props.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        props.setMinimumWidth(160)
        self.props_panel = props
        left_split.setMinimumWidth(160)
        props_title = props_l.itemAt(0).widget()
        if isinstance(props_title, QLabel):
            props_title.setObjectName("mediaTitle")
            props_title.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        props_l.addWidget(QLabel("Звук"))
        mute_row = QHBoxLayout()
        # Panel right margin is 6px; label sits 5px from the edge (2+3).
        mute_row.setContentsMargins(0, 0, -1, 0)
        mute_row.setSpacing(8)
        self.chk_mute = QCheckBox("Без звуку")
        self.chk_mute.toggled.connect(self._on_mute)
        mute_row.addWidget(self.chk_mute, 0)
        mute_row.addStretch(1)
        self.vol_label = QLabel("Гучність: 100%")
        mute_row.addWidget(self.vol_label, 0)
        props_l.addLayout(mute_row)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 200)
        self.vol_slider.setValue(100)
        self.vol_slider.valueChanged.connect(self._on_volume)

        speed_wrap = QWidget()
        speed_wrap.setObjectName("speedRow")
        speed_wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        speed_col = QVBoxLayout(speed_wrap)
        speed_col.setSpacing(4)
        speed_col.setContentsMargins(8, 6, 8, 8)
        speed_top = QHBoxLayout()
        speed_top.setContentsMargins(0, 0, 0, 0)
        speed_top.setSpacing(0)
        speed_lbl = QLabel("Швидкість")
        speed_lbl.setObjectName("speedLabel")
        self.speed_value = QLabel("100%")
        self.speed_value.setObjectName("speedValue")
        self.speed_value.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        speed_top.addWidget(speed_lbl, 0)
        speed_top.addStretch(1)
        speed_top.addWidget(self.speed_value, 0)
        speed_col.addLayout(speed_top)
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setObjectName("speedSlider")
        self.speed_slider.setRange(25, 400)
        self.speed_slider.setValue(100)
        self.speed_slider.setPageStep(25)
        self.speed_slider.setSingleStep(5)
        self.speed_slider.valueChanged.connect(self._on_speed)
        speed_col.addWidget(self.speed_slider)

        vol_speed = QVBoxLayout()
        vol_speed.setContentsMargins(0, 0, 0, 0)
        vol_speed.setSpacing(7)
        vol_speed.addWidget(self.vol_slider)
        vol_speed.addWidget(speed_wrap)
        props_l.addLayout(vol_speed)

        self.mask_combo = QComboBox()
        self.mask_combo.addItem("Накласти маску...", "")
        self.mask_combo.addItem("Зверху", "top")
        self.mask_combo.addItem("Знизу", "bottom")
        self.mask_combo.addItem("Зверху і знизу", "both")
        self.mask_combo.addItem("Накласти маску зображення…", "image")
        self.mask_combo.activated.connect(self._on_mask_add)
        props_l.addWidget(self.mask_combo)

        self.effect_combo = QComboBox()
        self.effect_combo.addItem("Додати ефект...", "")
        self.effect_combo.addItem("Фотоспалах", EFFECT_PHOTO_FLASH)
        self.effect_combo.activated.connect(self._on_effect_add)
        props_l.addWidget(self.effect_combo)

        format_row = QHBoxLayout()
        format_row.setContentsMargins(0, 4, 0, 2)
        format_row.setSpacing(10)
        format_labels = QVBoxLayout()
        format_labels.setContentsMargins(0, 0, 0, 0)
        format_labels.setSpacing(0)
        lbl_format = QLabel("Формат")
        lbl_format.setObjectName("formatTitleLine")
        lbl_format.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lbl_save = QLabel("збереження")
        lbl_save.setObjectName("formatTitleLine")
        lbl_save.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        format_labels.addWidget(lbl_format)
        format_labels.addWidget(lbl_save)
        format_row.addLayout(format_labels, 0)
        format_row.addStretch(1)
        self.export_format_toggle = FormatToggleSwitch(self)
        self.export_format_toggle.formatChanged.connect(self._on_export_format_toggled)
        format_row.addWidget(
            self.export_format_toggle, 0, Qt.AlignmentFlag.AlignVCenter
        )
        props_l.addLayout(format_row)
        self._sync_export_format_toggle()

        props_l.addStretch(1)
        top.addWidget(props)

        # Stretch only the preview — side panels keep their width on window resize
        # until _apply_snap_panel_layout() sets the 10%/10% targets.
        top.setStretchFactor(0, 0)
        top.setStretchFactor(1, 1)
        top.setStretchFactor(2, 0)
        top.setSizes([260, 720, 220])
        self.main_vsplit.addWidget(top)

        # --- Tools: fixed height (not resizable) ---
        tools, tools_l = self._zone("", "toolBar", droppable=True)
        assert isinstance(tools, DropPanel)
        tools.files_dropped.connect(self.import_paths)
        title = tools_l.itemAt(0).widget()
        if title is not None:
            title.hide()
        tools_l.setContentsMargins(0, 0, 8, 0)
        row = QHBoxLayout()
        row.setSpacing(0)
        row.setContentsMargins(25, 0, 0, 0)  # shift buttons 25px right
        tool_defs = [
            (tool_icons.icon_undo(), "Назад", self._history_undo),
            (tool_icons.icon_redo(), "Вперед", self._history_redo),
            (tool_icons.icon_split(), "Розрізати", self.do_split),
            (tool_icons.icon_trim_left(), "Обрізати зліва", self.do_trim_left),
            (tool_icons.icon_trim_right(), "Обрізати справа", self.do_trim_right),
            (tool_icons.icon_mirror(), "Віддзеркалити вибране", self.do_mirror),
            (tool_icons.icon_transition(), "Додати перехід", self.do_add_transition),
            (tool_icons.icon_merge(), "Об’єднати", self.do_merge),
            (tool_icons.icon_unmerge(), "Роз’єднати", self.do_unmerge),
            (tool_icons.icon_delete(), "Видалити", self.do_delete),
        ]
        self.btn_undo = None
        self.btn_redo = None
        self.btn_delete = None
        for i, (icon, tip, slot) in enumerate(tool_defs):
            if i > 0:
                row.addWidget(self._tool_separator())
            btn = self._tool_btn(icon, tip, slot)
            if tip == "Назад":
                self.btn_undo = btn
            elif tip == "Вперед":
                self.btn_redo = btn
            elif tip == "Видалити":
                self.btn_delete = btn
            elif tip == "Віддзеркалити вибране":
                btn.setToolTip("Віддзеркалити вибране на смузі")
            elif tip == "Додати перехід":
                btn.setToolTip("Додати перехід — плавний перехід")
            row.addWidget(btn)
        row.addStretch(1)
        tools_l.addLayout(row)
        self._sync_history_buttons()
        tools.setFixedHeight(44)
        tools.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tools.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tools.setAutoFillBackground(True)
        tools_pal = tools.palette()
        tools_pal.setColor(QPalette.ColorRole.Window, QColor(PANEL_BG))
        tools_pal.setColor(QPalette.ColorRole.Base, QColor(PANEL_BG))
        tools.setPalette(tools_pal)
        self.main_vsplit.addWidget(tools)

        # --- Timeline (cover button lives inside, centered on the video strip) ---
        timeline_frame, timeline_l = self._zone("СМУГА", "timelinePanel", droppable=True)
        assert isinstance(timeline_frame, DropPanel)
        # Drop on panel chrome → media; drop on the strip itself still adds to timeline.
        timeline_frame.files_dropped.connect(self.import_paths)
        title = timeline_l.itemAt(0).widget()
        if title is not None:
            title.hide()
        timeline_l.setContentsMargins(0, 0, 0, 0)
        timeline_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.timeline = TimelineWidget(self.project)
        self.timeline.setToolTip(
            "Ctrl + коліщатко — масштаб · Ctrl+0 — вмістити все · подвійний клік — бігунок під курсор"
        )
        self.timeline.set_filmstrip(self.filmstrip)
        self.timeline.set_waveform(self.waveform)
        self.timeline.seek_requested.connect(lambda ms: self.seek_ms(ms, immediate=True))
        self.timeline.scrub_moved.connect(self._on_scrub_moved)
        self.timeline.scrubbing_changed.connect(self._on_scrubbing_changed)
        self.timeline.clip_clicked.connect(self._on_clip_clicked)
        self.timeline.files_dropped.connect(self._on_timeline_drop)
        self.timeline.mask_transfer.connect(self._on_mask_transfer)
        self.timeline.clip_context_menu.connect(self._on_clip_context_menu)
        self.timeline.transition_context_menu.connect(self._on_transition_context_menu)
        self.timeline.cover_clicked.connect(self.change_cover_frame)
        self.timeline.volume_edit_started.connect(self._on_volume_edit_started)
        self.timeline.volume_dragged.connect(self._on_volume_dragged)
        self.timeline.flash_edit_started.connect(self._on_flash_edit_started)
        self.timeline.flash_dragged.connect(self._on_flash_dragged)
        timeline_l.addWidget(self.timeline, 1)
        timeline_frame.setMinimumHeight(120)
        self.timeline_frame = timeline_frame
        self.main_vsplit.addWidget(timeline_frame)

        # File drops → media on every panel except КЛІП (and except the timeline
        # strip itself, which still places clips on the track).
        # Preview also accepts PNG/SVG as image masks.
        self._enable_media_file_drop_tree(media)
        self._enable_media_file_drop_tree(fx)
        self._enable_preview_drop_tree(preview)
        self._enable_media_file_drop_tree(tools)

        # tools fixed; top workspace absorbs height; timeline sized by layout helper
        self.main_vsplit.setStretchFactor(0, 1)
        self.main_vsplit.setStretchFactor(1, 0)
        self.main_vsplit.setStretchFactor(2, 0)
        self.main_vsplit.setSizes([460, 44, 280])
        outer.addWidget(self.main_vsplit, 1)

        # shortcuts
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, self.toggle_play)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, lambda: self.nudge(-1))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, lambda: self.nudge(1))
        QShortcut(QKeySequence("B"), self, self.do_split)
        QShortcut(QKeySequence("Q"), self, self.do_trim_left)
        QShortcut(QKeySequence("W"), self, self.do_trim_right)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self, self.do_delete)

    def _bind(self) -> None:
        self.project.changed.connect(self._on_project_changed)
        self.project.playhead_changed.connect(self._on_playhead)
        self.project.selection_changed.connect(self._on_selection_changed)
        self.project.volume_changed.connect(self._on_project_volume_changed)
        self.project.mask_changed.connect(self._on_mask_changed)
        self.player.positionChanged.connect(self._on_player_pos)
        self.player.playbackStateChanged.connect(self._on_play_state)
        self.player.errorOccurred.connect(self._on_player_error)
        self.player.mediaStatusChanged.connect(self._on_media_status)

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.video_view and event.type() == QEvent.Type.Resize:
            # Splitter / panel resize does not hit MainWindow.resizeEvent — re-fit here.
            self._preview_fit_timer.start()
        if obj is getattr(self, "fx_header", None) and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton:
                self._toggle_effects_panel()
                return True
        # Count presses on File; do not swallow — menu still opens.
        if getattr(obj, "_lm_src", False) and event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                try:
                    from montager.ui.layout_metrics import tick

                    tick(obj)
                except Exception:
                    pass
            return False
        return super().eventFilter(obj, event)

    def _on_clip_clicked(self, clip_id: str, additive: bool = False) -> None:
        self.project.select_clip(clip_id, additive)

    def _ensure_playhead_on_clip(self, clip_id: str) -> None:
        """If playhead is outside the clip, jump to its start so preview matches."""
        if not clip_id:
            return
        clip = self.project.clip_by_id(clip_id)
        if clip is None:
            return
        start = self.project.timeline_start_of(clip.id)
        end = start + max(1, clip.duration_ms())
        t = int(self.project.playhead_ms)
        if t < start or t >= end:
            self.seek_ms(start, immediate=True)

    def _on_mask_transfer(self, from_id: str, to_id: str, copy: bool = False) -> None:
        if not from_id or not to_id or from_id == to_id:
            return
        if self.project.transfer_mask_effects(from_id, to_id, copy=bool(copy)):
            self._ensure_playhead_on_clip(to_id)
            self._sync_effects_list()
            self._sync_mask_overlay()
            self._fit_video_item()
            self.timeline.update()
            verb = "скопійовано" if copy else "перенесено"
            self.status(f"Маску {verb} на інший кліп")

    def _on_selection_changed(self, *_args) -> None:
        self._sync_props()
        # When picking a clip (and not playing), show the frame under the playhead.
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            return
        if self._scrubbing:
            return
        if self.project.selected_clip() is not None:
            # Same media file → cheap seek; don't force-reload the decoder.
            self._apply_playhead_to_player()
            self._sync_mask_overlay()

    def _sync_history_buttons(self) -> None:
        can_u = self.project.can_undo()
        can_r = self.project.can_redo()
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(can_u)
        if hasattr(self, "btn_redo"):
            self.btn_redo.setEnabled(can_r)
        self.act_undo.setEnabled(can_u)
        self.act_redo.setEnabled(can_r)

    def _ensure_waveforms(self) -> None:
        by_path = {item.path: item for item in self.project.sources}
        for clip in self.project.clips:
            item = by_path.get(clip.source_path)
            # Never decode peaks from a multi-GB original — wait for scrub proxy.
            if item is not None and not item.preview_path and is_heavy_source(item.path):
                continue
            decode = item.playable_path() if item else clip.source_path
            self.waveform.ensure(clip.source_path, decode)

    def _ensure_filmstrips(self) -> None:
        for item in self.project.sources:
            # Always register decode path so timeline paint can use proxy/original.
            # Skip warm-first on heavy files without proxy (avoids multi-GB seeks).
            warm = bool(item.preview_path) or not is_heavy_source(item.path)
            self.filmstrip.ensure(
                item.path, item.playable_path(), warm_first=warm
            )

    def _sources_signature(self) -> tuple:
        return tuple(
            (item.path, item.preview_path, getattr(item, "cover_ms", 150))
            for item in self.project.sources
        )

    def _on_project_changed(self) -> None:
        sig = self._sources_signature()
        if sig != self._last_sources_sig:
            self._last_sources_sig = sig
            self._refresh_sources()
            self._ensure_filmstrips()
        self._ensure_waveforms()
        self.timeline.ensure_playhead_visible()
        self.timeline.update()
        self._update_time_labels()
        self._sync_props()
        self._sync_history_buttons()
        # Keep decoder on the same file when possible — only seek.
        self._apply_playhead_to_player()

    def _schedule_session_save(self) -> None:
        if self._restoring_session:
            return
        self._session_timer.start()

    def _session_payload(self) -> dict:
        tl = getattr(self, "timeline", None)
        return project_to_dict(
            self.project,
            timeline_px_per_ms=float(getattr(tl, "_px_per_ms", 0.08) or 0.08)
            if tl is not None
            else None,
            timeline_scroll_ms=int(getattr(tl, "_scroll_ms", 0) or 0)
            if tl is not None
            else None,
            timeline_user_zoomed=bool(getattr(tl, "_user_zoomed", False))
            if tl is not None
            else None,
        )

    def _save_session(self) -> None:
        if self._restoring_session:
            return
        try:
            save_session(self._session_payload())
        except OSError:
            pass

    def _restore_last_session(self) -> None:
        data = load_session()
        if not data:
            return
        self._restoring_session = True
        try:
            n = apply_dict_to_project(self.project, data)
            if n <= 0 and not self.project.sources:
                return
            # Timeline zoom / scroll from last session.
            tl_data = data.get("timeline") if isinstance(data.get("timeline"), dict) else {}
            if getattr(self, "timeline", None) is not None:
                if self.project.clips:
                    self.timeline._had_clips = True
                if tl_data:
                    if tl_data.get("user_zoomed") or tl_data.get("px_per_ms") is not None:
                        self.timeline._user_zoomed = True
                    if tl_data.get("px_per_ms") is not None:
                        try:
                            self.timeline._px_per_ms = float(tl_data["px_per_ms"])
                        except (TypeError, ValueError):
                            pass
                    if tl_data.get("scroll_ms") is not None:
                        try:
                            self.timeline._scroll_ms = max(0, int(tl_data["scroll_ms"]))
                        except (TypeError, ValueError):
                            pass
            for item in self.project.sources:
                self._ensure_item_preview(item)
            self._last_sources_sig = ()
            self._sync_aspect_buttons()
            self.project.changed.emit()
            self.project.playhead_changed.emit(self.project.playhead_ms)
            self.project.selection_changed.emit(self.project.selected_clip_id)
            self._ensure_player_source()
            self._fit_video_item()
            self.timeline.update()
            if self.project.clips or self.project.sources:
                self.status("Відновлено останній проєкт")
        except Exception:
            # Corrupt session must not block startup.
            pass
        finally:
            self._restoring_session = False

    def closeEvent(self, event) -> None:  # noqa: N802
        self._session_timer.stop()
        self._save_session()
        super().closeEvent(event)

    def _on_volume_edit_started(self, clip_id: str) -> None:
        self.project.select_clip(clip_id)
        self.project.checkpoint()

    def _on_volume_dragged(self, clip_id: str, pct: int) -> None:
        self.project.set_clip_volume(clip_id, pct, checkpoint=False)

    def _on_flash_edit_started(self, clip_id: str, effect_id: str) -> None:
        self.project.select_clip(clip_id)
        self.project.checkpoint()
        self._activate_effect_layer(effect_id)

    def _on_flash_dragged(self, clip_id: str, effect_id: str, at_ms: int) -> None:
        self.project.set_photo_flash_at_ms(clip_id, effect_id, at_ms, checkpoint=False)
        self._sync_effects_list()
        self._sync_flash_overlay()
        self.timeline.update()

    def _on_project_volume_changed(self, clip_id: str, pct: int) -> None:
        clip = self.project.clip_by_id(clip_id)
        if clip is None:
            return
        if clip_id == self.project.selected_clip_id:
            self.vol_slider.blockSignals(True)
            self.vol_slider.setValue(pct)
            self.vol_slider.blockSignals(False)
            self.vol_label.setText(f"Гучність: {pct}%")
            self.chk_mute.blockSignals(True)
            self.chk_mute.setChecked(pct == 0 or clip.muted)
            self.chk_mute.blockSignals(False)
        self._apply_clip_audio_visual(clip)
        self._sync_history_buttons()
        self._sync_effects_list()

    def _media_bin_icon_cached(self, item: MediaItem):
        """Return cached poster or a placeholder; real thumb loads in a worker."""
        cover_ms = getattr(item, "cover_ms", 150)
        key = (item.path, int(cover_ms))
        cached = self._media_icon_cache.get(key)
        if cached is not None:
            return cached
        # Images are cheap — keep sync. Video posters go async (ffmpeg).
        if is_mask_image_path(item.path):
            try:
                icon_pm = media_bin_icon(item.path, item.playable_path(), cover_ms=cover_ms)
            except Exception:
                icon_pm = placeholder_bin_icon()
            self._media_icon_cache[key] = icon_pm
            return icon_pm
        self.media_icons.request(
            item.path, item.playable_path(), cover_ms=cover_ms
        )
        return placeholder_bin_icon()

    def _on_media_icon_ready(self, source: str, cover_ms: int, pixmap) -> None:
        self.media_icons.mark_done(source, cover_ms)
        key = (source, int(cover_ms))
        self._media_icon_cache[key] = pixmap
        for i in range(self.source_list.count()):
            row = self.source_list.item(i)
            if row is None:
                continue
            if row.data(Qt.ItemDataRole.UserRole) == source:
                row.setIcon(QIcon(pixmap))
                break

    def _on_proxy_progress(self, source: str, pct: int) -> None:
        item = self._find_source(source)
        name = item.name if item else Path(source).name
        if pct < 25:
            phase = "швидкий старт"
        elif pct < 100:
            phase = "повне прев’ю у фоні"
        else:
            phase = "готово"
        self.statusBar().showMessage(
            f"Прев’ю {pct}% ({phase}) — {name}",
            0,
        )

    def _refresh_sources(self) -> None:
        current = self.source_list.currentItem()
        current_path = current.data(Qt.ItemDataRole.UserRole) if current else ""
        self.source_list.clear()
        for item in self.project.sources:
            row = QListWidgetItem(item.name)
            row.setData(Qt.ItemDataRole.UserRole, item.path)
            row.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            tip = item.path
            if is_mask_image_path(item.path):
                tip += "\nМаска зображення · подвійний клік — накласти на кліп"
                tip += "\nНаведіть і натисніть ✕, щоб прибрати з Import Media"
            else:
                if item.preview_path:
                    tip += "\nПрев’ю через H.264 proxy (експорт з оригіналу)"
                tip += "\nНаведіть і натисніть ✕, щоб прибрати з медіа та зі смуги"
            row.setToolTip(tip)
            try:
                row.setIcon(QIcon(self._media_bin_icon_cached(item)))
            except Exception:
                pass
            self.source_list.addItem(row)
            if item.path == current_path:
                self.source_list.setCurrentItem(row)

    def _remove_media_source(self, path: str) -> None:
        """Remove media-bin entry and all timeline clips that use this file."""
        path = str(path)
        for key in [k for k in self._media_icon_cache if k[0] == path]:
            self._media_icon_cache.pop(key, None)
        if not self.project.remove_source(path):
            return
        if self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            try:
                if self.player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia:
                    self.player.pause()
            except Exception:
                pass

    def import_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Імпорт відео", "", VIDEO_FILTER)
        if paths:
            self.import_paths(paths)

    def import_paths(self, paths: list) -> None:
        added: list[str] = []
        for path in paths:
            path = str(path)
            suffix = Path(path).suffix.lower()
            if suffix in MASK_IMAGE_EXTENSIONS:
                item = self.project.add_source(path)
                if item is not None:
                    added.append(item.path)
                continue
            if suffix not in VIDEO_EXTENSIONS:
                continue
            item = self.project.add_source(path)
            if item is None:
                continue
            self._ensure_item_preview(item)
            added.append(item.path)
        videos = [p for p in added if Path(p).suffix.lower() in VIDEO_EXTENSIONS]
        if videos and not self.project.clips:
            self._add_path_to_timeline(videos[0])

    def _find_source(self, path: str) -> MediaItem | None:
        resolved = str(Path(path).resolve())
        for item in self.project.sources:
            if item.path == resolved or item.path == path:
                return item
        return None

    def _codecs_for(self, path: str) -> dict[str, str]:
        path = str(Path(path).resolve())
        cached = self._codec_cache.get(path)
        if cached is not None:
            return cached
        try:
            info = probe_codecs(path)
        except Exception:
            info = {}
        self._codec_cache[path] = info
        return info

    def _ensure_item_preview(self, item: MediaItem) -> None:
        """Ready media for the editor without blocking on a full 2 GB re-encode."""
        if is_mask_image_path(item.path):
            return
        if item.preview_path and Path(item.preview_path).is_file():
            self.filmstrip.ensure(item.path, item.playable_path())
            return
        codecs = self._codecs_for(item.path)
        # Only WebM / exotic codecs need a proxy before Qt can play them.
        if needs_preview_proxy(item.path, codecs):
            codec = (codecs.get("video") or "?").upper()
            self.statusBar().showMessage(
                f"Готую прев’ю для {item.name} ({codec} → H.264). "
                f"Play запрацює після перекодування…",
                0,
            )
            self.proxy_store.request(item.path)
            return
        item.preview_path = ""
        # Big files: play original via Qt FFmpeg. Do NOT auto-build a full
        # scrub proxy (that re-encode hammered CPU on long VP9). Proxy only
        # on player error / explicit needs_preview_proxy (WMF fallback).
        if is_heavy_source(item.path, codecs):
            return
        self.filmstrip.ensure(item.path, item.path)

    def _on_proxy_ready(self, source: str, preview_path: str) -> None:
        item = self._find_source(source)
        if item is None:
            return
        if not preview_path or not Path(preview_path).is_file():
            return
        item.preview_path = preview_path
        self.filmstrip.ensure(item.path, preview_path)
        self._ensure_waveforms()
        self._refresh_sources()
        want_play = source in self._play_when_proxy_ready
        self._play_when_proxy_ready.discard(source)
        clip, _, _ = self.project.clip_at_playhead()
        if clip is not None and Project._paths_equal(clip.source_path, source):
            was_playing = (
                self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            )
            self._ensure_player_source(force=True)
            if want_play or was_playing:
                self.player.play()
            else:
                self._show_first_frame()
        self.statusBar().showMessage(f"Прев’ю готове: {item.name}", 4000)

    def _on_proxy_failed(self, source: str, error: str) -> None:
        item = self._find_source(source)
        name = item.name if item else Path(source).name
        self.statusBar().showMessage(f"Прев’ю не вдалося для {name}", 6000)

    def _playable_path(self, source_path: str, *, prepare: bool = False) -> str:
        item = self._find_source(source_path)
        if item is None:
            return source_path
        if prepare:
            self._ensure_item_preview(item)
        return item.playable_path()

    def _waiting_for_proxy(self, source_path: str) -> bool:
        """Block playback only when Qt cannot play the original codec yet."""
        item = self._find_source(source_path)
        path = item.path if item is not None else source_path
        if item is not None and item.preview_path and Path(item.preview_path).is_file():
            return False
        codecs = self._codecs_for(path)
        if not needs_preview_proxy(path, codecs):
            return False
        self.proxy_store.request(path)
        return True

    def _add_source_to_timeline(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self._add_path_to_timeline(path)

    def _add_path_to_timeline(self, path: str) -> None:
        path = str(Path(path).resolve())
        if is_mask_image_path(path):
            # Images in Import Media are masks — apply to the active clip.
            self._apply_image_mask_path(path)
            return
        src = self._find_source(path) or self.project.add_source(path)
        if src is not None:
            self._ensure_item_preview(src)
        # Prefer cached duration from codec probe (already done) over a second ffmpeg call.
        duration = 0
        try:
            duration = int(self._codecs_for(path).get("duration_ms") or 0)
        except ValueError:
            duration = 0
        if duration <= 0:
            duration = probe_duration_ms(path)
        if duration <= 0:
            duration = 1000
        self.project.add_clip_from_source(path, duration)
        self.project.set_playhead(0, emit=False)
        self._pending_show_first_frame = True
        if src is not None and self._waiting_for_proxy(src.path):
            self._play_when_proxy_ready.discard(src.path)
            codec = (self._codecs_for(src.path).get("video") or "?").upper()
            self.statusBar().showMessage(
                f"Кліп на смузі. Готую швидкий старт ({codec} → H.264), кілька секунд…",
                0,
            )
            return
        self._ensure_player_source(force=True)
        self._show_first_frame()

    def _on_timeline_drop(self, paths: list) -> None:
        for path in paths:
            self._add_path_to_timeline(str(path))

    def toggle_play(self) -> None:
        if not self.project.clips:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.player_b.pause()
            return
        self._finishing_playback = False
        clip, _, _ = self.project.clip_at_playhead()
        if clip is not None and self._waiting_for_proxy(clip.source_path):
            self._play_when_proxy_ready.add(str(Path(clip.source_path).resolve()))
            self.statusBar().showMessage(
                "Ще готую швидке прев’ю (VP9→H.264) — Play стартує сам через кілька секунд.",
                0,
            )
            return
        # After EndOfMedia the pipeline is stuck — revive source (no stop/seek).
        at_end = self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
        if at_end:
            self._eof_revive_play = True
        self._ensure_player_source(force=at_end)
        self._sync_transition_preview()
        if not at_end:
            self.player.play()
            if self._transition_preview_active:
                self.player_b.play()

    def nudge(self, direction: int) -> None:
        """←/→ : pause if playing, jump 100 ms (10 steps / s), show that frame."""
        if not self.project.clips:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.player_b.pause()
            self._end_transition_preview()
        step = 100 if direction >= 0 else -100
        self.seek_ms(self.project.playhead_ms + step, immediate=True, force_seek=True)

    def _on_scrubbing_changed(self, active: bool) -> None:
        self._scrubbing = active
        if active:
            # Nudge playhead while playing → immediate pause (stay paused after).
            playing = (
                self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            )
            self._was_playing_before_scrub = False
            if playing:
                self.player.pause()
                self.player_b.pause()
            # Mute during scrub so WMF isn't also decoding/resyncing audio.
            self.audio.setMuted(True)
            self.audio_b.setMuted(True)
            # One player only while dragging — dual dissolve seeks freeze hard.
            self._end_transition_preview()
            self._scrub_seek_timer.setInterval(250)
            self._scrub_ui_timer.setInterval(250)
        else:
            self._scrub_seek_timer.setInterval(250)
            self._scrub_ui_timer.setInterval(250)
            self._scrub_ui_timer.stop()
            self._flush_scrub_ui()
            # Exact frame on release — after the decoder is no longer busy.
            self._force_player_seek = True
            self._seek_busy = False
            self._seek_busy_timer.stop()
            self._flush_player_seek()
            clip, _, _ = self.project.clip_at_playhead()
            if clip is not None:
                self._apply_clip_audio_visual(clip, force_fit=True)
                self._sync_mask_overlay()
            else:
                self.audio.setMuted(False)
            self._sync_transition_preview()
            # Do not auto-resume — scrub always leaves playback paused.

    def _on_scrub_moved(self, ms: int) -> None:
        self.seek_ms(ms, immediate=False)

    def seek_ms(self, ms: int, *, immediate: bool = True, force_seek: bool = False) -> None:
        total = max(0, self.project.total_duration_ms())
        ms = max(0, min(int(ms), total))
        self.project.set_playhead(ms, emit=False)
        if force_seek:
            self._force_player_seek = True
        if immediate:
            self._scrub_ui_timer.stop()
            self._scrub_seek_timer.stop()
            self.timeline.ensure_playhead_visible()
            self.timeline.update()
            self._update_time_labels()
            self._sync_flash_overlay()
            self._pending_player_seek_ms = ms
            self._flush_player_seek()
        else:
            # Scrub drag: update UI at ~60fps, seek decoder less often.
            self._scrub_ui_dirty = True
            self._pending_player_seek_ms = ms
            if not self._scrub_ui_timer.isActive():
                self._scrub_ui_timer.start()
            if not self._scrub_seek_timer.isActive():
                self._scrub_seek_timer.start()

    def _flush_scrub_ui(self) -> None:
        if not self._scrub_ui_dirty and self._pending_player_seek_ms is None:
            return
        self._scrub_ui_dirty = False
        # Avoid scrolling the whole timeline on every drag pixel — only keep playhead painted.
        # Mask overlay sync waits until scrub ends (was freezing 6+ min originals).
        self.timeline.update()
        self._update_time_labels()
        self._sync_flash_overlay()

    def _flush_player_seek(self) -> None:
        if self._pending_player_seek_ms is None:
            return
        ms = self._pending_player_seek_ms
        self._pending_player_seek_ms = None
        force = self._force_player_seek
        self._force_player_seek = False
        self._apply_playhead_to_player(ms, force_seek=force)

    def _on_playhead(self, ms: int) -> None:
        if self._syncing_from_player or self._scrubbing:
            self.timeline.ensure_playhead_visible()
            self.timeline.update()
            self._update_time_labels()
            self._sync_flash_overlay()
            return
        self._apply_playhead_to_player(ms)
        self.timeline.ensure_playhead_visible()
        self.timeline.update()
        self._update_time_labels()
        self._sync_flash_overlay()

    def _on_tick(self) -> None:
        if self._scrubbing or self._finishing_playback:
            return
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            return
        # Map player position (source time) → timeline playhead.
        clip, index, _ = self.project.clip_at_playhead()
        if clip is None:
            return
        try:
            src_pos = int(self.player.position())
        except Exception:
            return
        last = index + 1 >= len(self.project.clips)
        # Last clip: pause ~100 ms before natural EOF. EndOfMedia + seek/stop Aborts Qt.
        end_limit = clip.out_ms - (100 if last else 0)
        end_limit = max(clip.in_ms + 1, end_limit)
        if src_pos < clip.in_ms or src_pos >= end_limit:
            start = self.project.timeline_start_of(clip.id)
            next_t = start + clip.duration_ms()
            if not last:
                # Soft handoff — never force-seek / stop() here (Qt Abort on Windows).
                self.seek_ms(next_t, immediate=True, force_seek=False)
                if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                    self.player.play()
            else:
                self._finish_playback(touch_player=True)
            return
        offset_src = src_pos - clip.in_ms
        offset_tl = int(round(offset_src * 100 / max(1, clip.speed_pct)))
        start = self.project.timeline_start_of(clip.id)
        # Do NOT seek the player here — that was freezing scrub/playback.
        self._syncing_from_player = True
        self.project.set_playhead(start + offset_tl, emit=False)
        self._syncing_from_player = False
        self._sync_transition_preview(start + offset_tl)
        self.timeline.update()
        self._update_time_labels()
        self._sync_flash_overlay()

    def _finish_playback(self, *, touch_player: bool = True) -> None:
        """Pause at timeline end. Never setPosition/stop after EndOfMedia (Qt Abort)."""
        if self._finishing_playback:
            return
        self._finishing_playback = True
        try:
            if touch_player:
                try:
                    status = self.player.mediaStatus()
                except Exception:
                    status = None
                # Any player command after EndOfMedia can Abort the process.
                if status != QMediaPlayer.MediaStatus.EndOfMedia:
                    try:
                        self.player.pause()
                    except Exception:
                        pass
                    try:
                        self.player_b.pause()
                    except Exception:
                        pass
            self._end_transition_preview()
            end_ms = max(0, self.project.total_duration_ms() - 1)
            self._syncing_from_player = True
            self.project.set_playhead(end_ms, emit=False)
            self._syncing_from_player = False
            self.timeline.ensure_playhead_visible()
            self.timeline.update()
            self._update_time_labels()
            self.btn_play.setIcon(tool_icons.icon_play())
        finally:
            QTimer.singleShot(150, self._clear_finishing_playback)

    def _clear_finishing_playback(self) -> None:
        self._finishing_playback = False

    def _on_player_pos(self, pos: int) -> None:
        pass

    def _on_play_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.btn_play.setIcon(
            tool_icons.icon_pause() if playing else tool_icons.icon_play()
        )

    def _revive_player_from_eof(self, play_path: str) -> None:
        """Leave EndOfMedia without stop()/setPosition/empty QUrl (all can Abort)."""
        play_path = str(play_path)
        url = QUrl.fromLocalFile(play_path)
        self._seek_busy = False
        # Same-URL setSource is often a no-op — bounce via another local file if we have one.
        bounce = self._last_play_path_b
        if bounce and bounce != play_path and Path(bounce).is_file():
            try:
                self.player.setSource(QUrl.fromLocalFile(bounce))
            except Exception:
                pass
        try:
            self.player.setSource(url)
        except Exception:
            return
        self._last_play_path = play_path

    def _on_media_status(self, status) -> None:
        # Do not seek/stop on EndOfMedia — that aborts Qt Multimedia on Windows.
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            if self._eof_revive_seek_ms is not None:
                pos = int(self._eof_revive_seek_ms)
                play = self._eof_revive_play
                self._eof_revive_seek_ms = None
                self._eof_revive_play = False
                self._apply_media_seek(self.player, pos, force=True)
                if play:
                    try:
                        self.player.play()
                    except Exception:
                        pass
            if self._pending_show_first_frame:
                self._show_first_frame()
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self._scrubbing or self._finishing_playback:
                return
            if self._transition_preview_active:
                return
            clip, index, _ = self.project.clip_at_playhead()
            if clip is not None and index + 1 < len(self.project.clips):
                start = self.project.timeline_start_of(clip.id)
                next_t = start + clip.duration_ms()
                self.seek_ms(next_t, immediate=True, force_seek=True)
                self._eof_revive_play = True
                try:
                    self.player.play()
                except Exception:
                    pass
                return
            # Already at EOF — UI only, do not pause/seek/stop.
            self._finish_playback(touch_player=False)

    def _active_clip(self):
        clip = self.project.selected_clip()
        if clip is None:
            clip, _, _ = self.project.clip_at_playhead()
        if clip is None and self.project.clips:
            clip = self.project.clips[0]
        return clip

    def _show_first_frame(self) -> None:
        """Show the first frame of the active clip in the preview."""
        clip = self._active_clip()
        if clip is None:
            self._pending_show_first_frame = False
            return
        start = self.project.timeline_start_of(clip.id)
        self.project.set_playhead(start, emit=False)
        self.project.select_clip(clip.id)
        if self._waiting_for_proxy(clip.source_path):
            self._pending_show_first_frame = False
            self.timeline.ensure_playhead_visible()
            self.timeline.update()
            self._update_time_labels()
            return
        play_path = self._playable_path(clip.source_path, prepare=True)
        url = QUrl.fromLocalFile(play_path)
        stuck = self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
        if stuck or self.player.source() != url:
            if stuck:
                self._revive_player_from_eof(play_path)
            else:
                self.player.setSource(url)
                self._last_play_path = play_path
        if not stuck:
            try:
                self.player.pause()
            except Exception:
                pass
        self._apply_clip_audio_visual(clip, force_fit=True)
        # Source time = clip in-point (first frame of the trimmed range)
        pos = max(0, int(clip.in_ms))
        end = max(pos, int(clip.out_ms) - 1)
        self._apply_media_seek(self.player, pos, force=True)
        # Nudge decoder: WMF often stays black until a tiny seek (never raw setPosition on EOF).
        QTimer.singleShot(
            40, lambda p=pos, e=end: self._apply_media_seek(self.player, min(p + 1, e), force=True)
        )
        QTimer.singleShot(
            90, lambda p=pos: self._apply_media_seek(self.player, p, force=True)
        )
        QTimer.singleShot(120, self._fit_video_item)
        self._pending_show_first_frame = False
        self.timeline.ensure_playhead_visible()
        self.timeline.update()
        self._update_time_labels()

    def _refresh_active_preview(self) -> None:
        """After trim/edit — reload player and paint first frame of active clip."""
        if not self.project.clips:
            return
        self._pending_show_first_frame = True
        clip = self._active_clip()
        if clip is not None and self._waiting_for_proxy(clip.source_path):
            return
        self._ensure_player_source(force=True)
        self._show_first_frame()

    def _on_player_error(self, *_args) -> None:
        clip, _, _ = self.project.clip_at_playhead()
        if clip is None:
            return
        item = self._find_source(clip.source_path)
        if item is None:
            return
        if item.preview_path and Path(item.preview_path).is_file():
            return
        # Don't freeze UI — rebuild proxy in the background, then swap source.
        self.statusBar().showMessage(f"Перекодовую для прев’ю: {item.name}…", 0)
        self.proxy_store.request(item.path, force=True)

    def _ensure_player_source(self, force: bool = False) -> None:
        clip, _, _ = self.project.clip_at_playhead()
        if clip is None:
            if self.project.clips:
                clip = self.project.clips[0]
            else:
                return
        if self._waiting_for_proxy(clip.source_path):
            return
        play_path = self._playable_path(clip.source_path, prepare=True)
        url = QUrl.fromLocalFile(play_path)
        current = self.player.source()
        stuck_end = self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
        if force or stuck_end or current != url:
            was_playing = (
                self._eof_revive_play
                or self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            )
            if stuck_end:
                clip_pos = max(0, int(clip.in_ms))
                _, _, offset_tl = self.project.clip_at_playhead()
                if offset_tl is not None:
                    clip_pos = clip.in_ms + int(round(offset_tl * clip.speed_pct / 100))
                    clip_pos = min(max(clip_pos, clip.in_ms), max(clip.in_ms, clip.out_ms - 1))
                self._eof_revive_seek_ms = clip_pos
                if was_playing:
                    self._eof_revive_play = True
                self._revive_player_from_eof(play_path)
            else:
                self.player.setSource(url)
                self._last_play_path = play_path
                self._seek_busy = False
                if was_playing:
                    self.player.play()
        self._apply_clip_audio_visual(clip)
        if not stuck_end:
            self._apply_playhead_to_player()

    @staticmethod
    def _compose_framing_norm(
        layout: tuple[float, float, float, float],
        area: tuple[float, float, float, float] | None = None,
    ) -> tuple[float, float, float, float]:
        """Compose canvas layout with optional area-crop zoom."""
        lx, ly, lw, lh = layout
        if area is None:
            return (lx, ly, lw, lh)
        ax, ay, aw, ah = area
        if (
            abs(ax) < 0.0005
            and abs(ay) < 0.0005
            and abs(aw - 1.0) < 0.0005
            and abs(ah - 1.0) < 0.0005
        ):
            return (lx, ly, lw, lh)
        aw = max(0.08, float(aw))
        ah = max(0.08, float(ah))
        zx, zy, zw, zh = -float(ax) / aw, -float(ay) / ah, 1.0 / aw, 1.0 / ah
        return (lx + zx * lw, ly + zy * lh, zw * lw, zh * lh)

    def _preview_canvas_size(self, native) -> tuple[float, float]:
        """Working screen size: aspect preset or the source frame."""
        preset = self.project.canvas_pixel_size()
        if preset is not None:
            return (float(preset[0]), float(preset[1]))
        return (float(native.width()), float(native.height()))

    def _cover_layout_for_native(self, native) -> tuple[float, float, float, float]:
        cw, ch = self._preview_canvas_size(native)
        return cover_layout_norm(native.width(), native.height(), cw, ch)

    def _layout_norm_for_clip(
        self, clip, *, allow_live: bool = True, native=None
    ) -> tuple[float, float, float, float]:
        """Video placement on canvas. Live edit overrides saved framing."""
        if native is None:
            native = self.video_item.nativeSize()
        base = (
            self._cover_layout_for_native(native)
            if self.project.canvas_pixel_size() is not None
            else (0.0, 0.0, 1.0, 1.0)
        )
        if (
            allow_live
            and self._crop_editing
            and clip is not None
            and clip.id == self._crop_clip_id
        ):
            # Live override only for the clip currently being cropped.
            return self._crop_live_layout or base
        if clip is None or not clip.has_framing():
            return base
        layout = clip.layout_norm() if clip.has_layout_framing() else base
        area = clip.area_norm() if clip.has_area_framing() else None
        return self._compose_framing_norm(layout, area)

    def _apply_video_item_layout(
        self, item: QGraphicsVideoItem, clip, size, *, allow_live: bool = True
    ) -> None:
        """Scale/position a video item on the black canvas (may differ from source)."""
        item.setSize(size)
        cw, ch = self._preview_canvas_size(size)
        sw = max(1.0, float(size.width()))
        sh = max(1.0, float(size.height()))
        x, y, w, h = self._layout_norm_for_clip(clip, allow_live=allow_live, native=size)
        # Destination rect on canvas → uniform-capable scale of the native frame.
        sx = (cw * max(0.08, float(w))) / sw
        sy = (ch * max(0.08, float(h))) / sh
        transform = QTransform()
        if clip is not None and clip.mirror:
            transform.scale(-1, 1)
            transform.translate(-sw, 0)
        transform.scale(sx, sy)
        item.setTransform(transform)
        item.setPos(cw * float(x), ch * float(y))

    def _fit_video_item(self, *_args) -> None:
        size = self.video_item.nativeSize()
        if size.width() <= 0 or size.height() <= 0:
            return
        clip = self._preview_clip()
        if clip is None:
            clip = self.project.selected_clip()

        cw, ch = self._preview_canvas_size(size)
        canvas = QRectF(0, 0, cw, ch)
        self._video_canvas.setRect(canvas)
        self._video_canvas.setPos(0, 0)
        self.video_scene.setSceneRect(canvas)
        self._apply_video_item_layout(self.video_item, clip, size)
        # Keep B deck aligned when present.
        if self.video_item_b.nativeSize().width() > 0:
            self._layout_secondary_video_item(clip)

        self.video_view.resetTransform()
        self.video_view.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorViewCenter
        )
        self.video_view.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        # Fit canvas into the viewport with a fixed 8px dark-blue margin on each side,
        # then apply the preview zoom factor (100% = fit).
        vp = self.video_view.viewport().size()
        aw = max(1.0, float(vp.width()) - 2 * PREVIEW_CANVAS_MARGIN_PX)
        ah = max(1.0, float(vp.height()) - 2 * PREVIEW_CANVAS_MARGIN_PX)
        fit = min(aw / canvas.width(), ah / canvas.height())
        zoom = max(0.25, min(2.0, float(getattr(self, "_preview_zoom_pct", 100)) / 100.0))
        self.video_view.scale(fit * zoom, fit * zoom)
        self.video_view.centerOn(canvas.center())
        self._sync_mask_overlay()
        self._sync_crop_overlay()
        self._sync_subtitle_overlay()

    def _toggle_preview_zoom_slider(self, checked: bool) -> None:
        box = getattr(self, "preview_zoom_box", None)
        if box is None:
            return
        box.setVisible(bool(checked))

    def _on_preview_zoom_changed(self, value: int) -> None:
        self._preview_zoom_pct = int(value)
        label = getattr(self, "preview_zoom_label", None)
        if label is not None:
            label.setText(f"{int(value)}%")
        self._fit_video_item()

    def _on_aspect_clicked(self, key: str) -> None:
        """Toggle a screen preset; click again to return to the source frame."""
        btn = self._aspect_btns.get(key)
        # Button already toggled by Qt; checked → select this preset.
        nxt = key if (btn is not None and btn.isChecked()) else ""
        if nxt:
            for k, other in self._aspect_btns.items():
                if k != nxt:
                    other.blockSignals(True)
                    other.setChecked(False)
                    other.blockSignals(False)
        # Keep Crop menu open — only refresh canvas / live layout.
        was_crop = self._crop_editing
        crop_mode = self._crop_mode
        self.project.set_canvas_aspect(nxt)
        self._sync_aspect_buttons()
        if was_crop:
            native = self.video_item.nativeSize()
            if (
                nxt
                and native.width() > 0
                and native.height() > 0
            ):
                cover = self._cover_layout_for_native(native)
                self._crop_live_layout = cover
                if crop_mode == FRAME_MODE_LAYOUT:
                    self.crop_overlay.set_norm_rect(*cover)
            elif not nxt:
                self._crop_live_layout = (0.0, 0.0, 1.0, 1.0)
                if crop_mode == FRAME_MODE_LAYOUT:
                    self.crop_overlay.set_norm_rect(0.0, 0.0, 1.0, 1.0)
        self._fit_video_item()
        self._sync_crop_overlay()
        if nxt:
            self.status(f"Екран {nxt}")
        else:
            self.status("Екран = кадр джерела")

    def _sync_aspect_buttons(self) -> None:
        current = str(self.project.canvas_aspect or "")
        for key, btn in getattr(self, "_aspect_btns", {}).items():
            btn.blockSignals(True)
            btn.setChecked(key == current)
            btn.blockSignals(False)

    def _set_aspect_bar_visible(self, visible: bool) -> None:
        bar = getattr(self, "aspect_bar", None)
        if bar is None:
            return
        bar.setVisible(bool(visible))
        if visible:
            self._sync_aspect_buttons()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_snap_panel_layout()
        self._fit_video_item()
        # Filmstrip: wait 1s after window resize before new thumb seeks.
        if hasattr(self, "filmstrip") and self.filmstrip is not None:
            self.filmstrip.note_window_resized()

    def _apply_snap_panel_layout(self) -> None:
        """When the window is larger than launch, pin side/timeline fractions.

        Launch size keeps the original comfortable splitter sizes. After snap /
        maximize: left & right ≈ 10% each, timeline ≈ 15%, preview the rest.
        """
        if not hasattr(self, "top_hsplit") or not hasattr(self, "main_vsplit"):
            return
        lw, lh = getattr(self, "_launch_size", (1280, 800))
        # Half-screen snap is often narrower but taller than launch — use OR.
        if self.width() <= lw + 48 and self.height() <= lh + 48:
            return

        side_frac = float(getattr(self, "_panel_side_frac", 0.13))
        tl_frac = float(getattr(self, "_panel_timeline_frac", 0.18))
        side_min = int(getattr(self, "_panel_side_min", 160))

        # --- horizontal: media | preview | clip ---
        hw = max(1, self.top_hsplit.width())
        left = max(side_min, int(round(hw * side_frac)))
        right = max(side_min, int(round(hw * side_frac)))
        # Keep preview at least half the row if the window is tight.
        max_side = max(side_min, (hw - max(240, int(hw * 0.5))) // 2)
        left = min(left, max_side)
        right = min(right, max_side)
        center = max(240, hw - left - right)
        self.top_hsplit.setSizes([left, center, right])

        # --- vertical: workspace | tools(fixed) | timeline ---
        vh = max(1, self.main_vsplit.height())
        tools_h = 44
        timeline_h = max(120, int(round(vh * tl_frac)))
        top_h = max(200, vh - tools_h - timeline_h)
        # Recompute if rounding ate the timeline share.
        timeline_h = max(120, vh - tools_h - top_h)
        self.main_vsplit.setSizes([top_h, tools_h, timeline_h])

    def _video_content_rect(self) -> QRect:
        """Viewport rect of the actual video picture (may be smaller than canvas)."""
        size = self.video_item.nativeSize()
        if size.width() <= 0 or size.height() <= 0:
            return QRect()
        # Map the transformed video item bounds into the view.
        br = self.video_item.sceneBoundingRect()
        if br.width() <= 0 or br.height() <= 0:
            return QRect()
        tl = self.video_view.mapFromScene(br.topLeft())
        brp = self.video_view.mapFromScene(br.bottomRight())
        return QRect(tl, brp).normalized()

    def _full_video_content_rect(self) -> QRect:
        """Viewport rect of the full black canvas (for scale-frame editing)."""
        sr = self.video_scene.sceneRect()
        if sr.width() <= 0 or sr.height() <= 0:
            return QRect()
        tl = self.video_view.mapFromScene(sr.topLeft())
        br = self.video_view.mapFromScene(sr.bottomRight())
        return QRect(tl, br).normalized()

    def _fx_header_height(self) -> int:
        # Title row + panel margins — collapsed strip height
        hh = max(28, self.fx_header.sizeHint().height())
        m = self.fx_panel.layout().contentsMargins() if self.fx_panel.layout() else None
        extra = (m.top() + m.bottom()) if m else 10
        return hh + extra + 4

    def _toggle_effects_panel(self) -> None:
        self._fx_expanded = not self._fx_expanded
        self.fx_chevron.setText("▼" if self._fx_expanded else "▲")
        sizes = self.left_split.sizes()
        total = max(1, sum(sizes))
        header_h = self._fx_header_height()

        if self._fx_split_anim is not None:
            self._fx_split_anim.stop()
        if self._fx_list_anim is not None:
            self._fx_list_anim.stop()

        if self._fx_expanded:
            target_fx = max(self._fx_saved_size, int(total * 0.4))
            target_fx = min(target_fx, total - 80)
            list_from = 0
            list_to = max(40, target_fx - header_h)
            self.effects_list.show()
            self.effects_list.setMaximumHeight(0)
        else:
            if sizes[1] > header_h + 20:
                self._fx_saved_size = sizes[1]
            target_fx = header_h
            list_from = self.effects_list.height()
            list_to = 0

        start_fx = sizes[1]
        anim = QVariantAnimation(self)
        anim.setDuration(220)
        anim.setStartValue(start_fx)
        anim.setEndValue(target_fx)
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def _on_split(v) -> None:
            fx_h = int(v)
            self.left_split.setSizes([total - fx_h, fx_h])

        anim.valueChanged.connect(_on_split)
        if not self._fx_expanded:
            anim.finished.connect(lambda: self.effects_list.hide())
        self._fx_split_anim = anim

        list_anim = QPropertyAnimation(self.effects_list, b"maximumHeight", self)
        list_anim.setDuration(220)
        list_anim.setStartValue(list_from)
        list_anim.setEndValue(list_to)
        list_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        if self._fx_expanded:
            list_anim.finished.connect(lambda: self.effects_list.setMaximumHeight(16777215))
        self._fx_list_anim = list_anim

        anim.start()
        list_anim.start()

    def _active_clip_for_effects(self):
        """Clip whose effects list is being edited (selection, else playhead)."""
        clip = self.project.selected_clip()
        if clip is None:
            clip, _, _ = self.project.clip_at_playhead()
        return clip

    def _preview_clip(self):
        """Clip currently under the playhead — drives preview mask/framing."""
        clip, _, _ = self.project.clip_at_playhead()
        return clip

    def _clip_owning_effect(self, effect_id: str):
        """Find the clip that owns an effect id (prefer playhead, then selection)."""
        if not effect_id or effect_id.startswith("__"):
            return None
        preview = self._preview_clip()
        if preview is not None and preview.effect_by_id(effect_id) is not None:
            return preview
        selected = self.project.selected_clip()
        if selected is not None and selected.effect_by_id(effect_id) is not None:
            return selected
        for clip in self.project.clips:
            if clip.effect_by_id(effect_id) is not None:
                return clip
        return None

    def _add_effects_list_row(
        self,
        index: int,
        *,
        row_id: str,
        label: str,
        tip: str,
        checked: bool,
        chk_tip: str,
        deletable: bool = False,
        toggleable: bool = True,
        delete_tip: str = "Видалити ефект",
    ) -> None:
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, row_id)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        item.setToolTip(tip)
        row = QWidget()
        row.setObjectName("effectRow")
        row.setStyleSheet("background: transparent;")
        row_l = QHBoxLayout(row)
        row_l.setContentsMargins(8, 2, 8, 2)
        row_l.setSpacing(6)
        name = QLabel(f"{index}. {label}")
        name.setStyleSheet("background: transparent; color: #f0f0f0;")
        row_l.addWidget(name, 1)
        if toggleable:
            chk = QCheckBox()
            chk.setChecked(checked)
            chk.setToolTip(chk_tip)
            chk.toggled.connect(lambda on, e=row_id: self._on_effect_checked(e, on))
            row_l.addWidget(chk, 0, Qt.AlignmentFlag.AlignRight)
        if deletable:
            btn_del = QToolButton()
            btn_del.setObjectName("effectDeleteBtn")
            btn_del.setText("✕")
            btn_del.setAutoRaise(True)
            btn_del.setFixedSize(18, 18)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setToolTip(delete_tip)
            btn_del.setStyleSheet(
                "QToolButton#effectDeleteBtn {"
                " color: #e23d3d; font-weight: 700; font-size: 12px;"
                " border: none; background: transparent; padding: 0;"
                "}"
                "QToolButton#effectDeleteBtn:hover {"
                " color: #ff5a5a; background: rgba(226,61,61,0.18); border-radius: 3px;"
                "}"
            )
            btn_del.clicked.connect(lambda _=False, e=row_id: self._on_effect_delete(e))
            row_l.addWidget(btn_del, 0, Qt.AlignmentFlag.AlignRight)
        self.effects_list.addItem(item)
        item.setSizeHint(row.sizeHint().expandedTo(QSize(0, 28)))
        self.effects_list.setItemWidget(item, row)
        if row_id == self._active_effect_id:
            item.setSelected(True)

    def _sync_effects_list(self) -> None:
        clip = self._active_clip_for_effects()
        self.effects_list.blockSignals(True)
        self.effects_list.clear()
        if clip is not None:
            self.project.ensure_crop_effect(clip)
            n = 0
            # Always allow selecting the video layer on preview.
            n += 1
            self._add_effects_list_row(
                n,
                row_id="__video__",
                label="Відео",
                tip="Клік — активувати відео на прев'ю (масштаб / кроп) · ✕ видаляє кліп",
                checked=True,
                chk_tip="",
                toggleable=False,
                deletable=True,
                delete_tip="Видалити відео з таймлайну",
            )
            # Кадр + маски (з clip.effects)
            for fx in clip.effects:
                n += 1
                if fx.kind == FRAME_CROP:
                    tip = "Клік — активувати · галочка вмикає/вимикає, ✕ видаляє"
                    chk_tip = "Увімкнути / вимкнути масштаб кадру"
                elif is_frame_area_kind(fx.kind):
                    tip = "Клік — активувати · галочка вмикає/вимикає, ✕ видаляє"
                    chk_tip = "Увімкнути / вимкнути кроп області"
                elif is_image_mask_kind(fx.kind):
                    tip = (
                        f"Клік — активувати на прев'ю · "
                        f"{Path(fx.image_path).name if fx.image_path else '—'}"
                    )
                    chk_tip = "Увімкнути / вимкнути маску зображення"
                elif is_photo_flash_kind(fx.kind):
                    tip = "Ефект фотоспалах · короткий білий спалах на початку кліпу"
                    chk_tip = "Увімкнути / вимкнути фотоспалах"
                else:
                    tip = f"Клік — активувати · маска {fx.mask_pct:.0f}%"
                    chk_tip = "Увімкнути / вимкнути маску"
                self._add_effects_list_row(
                    n,
                    row_id=fx.id,
                    label=fx.label_uk(),
                    tip=tip,
                    checked=fx.enabled,
                    chk_tip=chk_tip,
                    deletable=True,
                )
            # Швидкість, якщо змінена
            if int(clip.speed_pct) != 100:
                n += 1
                self._add_effects_list_row(
                    n,
                    row_id="__speed__",
                    label=f"Швидкість {int(clip.speed_pct)}%",
                    tip="Змінена швидкість кліпу · зніми галочку, щоб повернути 100%",
                    checked=True,
                    chk_tip="Зняти галочку — швидкість 100%",
                )
            # Без звуку
            if clip.muted or int(clip.volume_pct) <= 0:
                n += 1
                self._add_effects_list_row(
                    n,
                    row_id="__mute__",
                    label="Без звуку",
                    tip="Звук вимкнено · галочка або ✕ повертає стандартну гучність",
                    checked=True,
                    chk_tip="Зняти галочку — увімкнути звук",
                    deletable=True,
                )
        self.effects_list.blockSignals(False)
        known = {
            self.effects_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.effects_list.count())
        }
        if self._active_effect_id and self._active_effect_id not in known:
            self._active_effect_id = ""
        # Keep list highlight on the active layer (video / mask / crop).
        if self._active_effect_id and self._active_effect_id in known:
            select_id = self._active_effect_id
        elif clip is not None:
            select_id = "__video__"
        else:
            select_id = ""
        if select_id:
            self.effects_list.blockSignals(True)
            for i in range(self.effects_list.count()):
                it = self.effects_list.item(i)
                it.setSelected(it.data(Qt.ItemDataRole.UserRole) == select_id)
            self.effects_list.blockSignals(False)

    def _photo_flash_opacity(self, clip, local_ms: int) -> float:
        """Peak white flash around each enabled photo-flash marker (~120 ms window)."""
        if clip is None:
            return 0.0
        effects = getattr(clip, "photo_flash_effects", lambda **_k: [])(enabled_only=True)
        if not effects:
            return 0.0
        t = max(0, int(local_ms))
        best = 0.0
        for fx in effects:
            at = max(0, int(getattr(fx, "at_ms", 0) or 0))
            dt = t - at
            # Rise 40 ms before peak, fall 80 ms after.
            if -40 <= dt <= 0:
                best = max(best, (dt + 40) / 40.0)
            elif 0 < dt <= 80:
                best = max(best, 1.0 - dt / 80.0)
        return max(0.0, min(1.0, best))

    def _sync_flash_overlay(self) -> None:
        # Cover the whole preview canvas (same space as the video working area).
        canvas = self._video_canvas.rect()
        self.flash_overlay.set_rect(canvas)
        self.flash_overlay.setPos(0, 0)
        clip, _, local = self.project.clip_at_playhead()
        self.flash_overlay.set_strength(self._photo_flash_opacity(clip, local))

    def _sync_mask_overlay(self) -> None:
        self.mask_overlay.setGeometry(self.video_view.rect())
        self.mask_overlay.raise_()
        if self._crop_editing:
            self.crop_overlay.raise_()
        self._sync_flash_overlay()
        # While crop/scale owns the preview, masks stay visible but not clickable.
        self.mask_overlay.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            bool(self._crop_editing),
        )
        # Preview always follows the playhead clip so a mask stays on its segment.
        clip = self._preview_clip()
        if clip is None:
            self.mask_overlay.set_masks([])
            return
        masks = [
            OverlayMask(
                fx.id,
                fx.kind,
                fx.mask_pct,
                image_path=getattr(fx, "image_path", "") or "",
                image_x=float(getattr(fx, "image_x", 0.0) or 0.0),
                image_y=float(getattr(fx, "image_y", 0.0) or 0.0),
                image_w=float(getattr(fx, "image_w", 1.0) or 1.0),
                image_h=float(getattr(fx, "image_h", 1.0) or 1.0),
            )
            for fx in clip.effects
            if fx.enabled and (is_mask_kind(fx.kind) or is_image_mask_kind(fx.kind))
        ]
        active_id = self._active_effect_id
        if active_id and not any(m.effect_id == active_id for m in masks):
            # Framing / video selection: no mask owns the overlay.
            if self._preview_sel == "image":
                active_id = ""
        image_ids = {
            fx.id
            for fx in clip.effects
            if fx.enabled and is_image_mask_kind(fx.kind)
        }
        letterbox_ids = {
            fx.id
            for fx in clip.effects
            if fx.enabled and is_mask_kind(fx.kind)
        }
        image_selected = self._preview_sel == "image" and active_id in image_ids
        if self._preview_sel == "image" and not image_selected:
            # Active image gone or playhead moved off — fall back to video.
            self._preview_sel = "video"
            image_selected = False
        # Keep stripe selection when that mask is the active layer.
        if (
            not image_selected
            and active_id
            and active_id not in letterbox_ids
            and active_id not in image_ids
        ):
            active_id = ""
        # Separate layers: letterbox follows the visible video; PNG sits on canvas.
        canvas_r = self._full_video_content_rect()
        video_r = self._video_content_rect().intersected(canvas_r)
        self.mask_overlay.set_layer_rects(video_r, canvas_r)
        self.mask_overlay.set_masks(masks, active_id, image_selected=image_selected)

    def _on_mask_changed(self, *_args) -> None:
        self._sync_effects_list()
        self._sync_mask_overlay()

    def _on_mask_add(self, index: int) -> None:
        kind = self.mask_combo.itemData(index)
        self.mask_combo.blockSignals(True)
        self.mask_combo.setCurrentIndex(0)
        self.mask_combo.blockSignals(False)
        if not kind:
            return
        if str(kind) == "image":
            self.pick_image_mask()
            return
        eid = self.project.add_mask_effect(str(kind))
        if eid:
            self._ensure_playhead_on_clip(self.project.selected_clip_id)
            self._sync_effects_list()
            self._activate_effect_layer(eid)
        else:
            self._sync_effects_list()
            self._sync_mask_overlay()
        self._fit_video_item()

    def _on_effect_add(self, index: int) -> None:
        kind = self.effect_combo.itemData(index)
        self.effect_combo.blockSignals(True)
        self.effect_combo.setCurrentIndex(0)
        self.effect_combo.blockSignals(False)
        if not kind:
            return
        if str(kind) == EFFECT_PHOTO_FLASH or is_photo_flash_kind(str(kind)):
            eid = self.project.add_photo_flash_effect()
            if eid:
                self._ensure_playhead_on_clip(self.project.selected_clip_id)
                self._sync_effects_list()
                self._activate_effect_layer(eid)
            else:
                QMessageBox.information(
                    self,
                    "Додати ефект",
                    "Спочатку додай кліп на смугу або вибери кліп.",
                )
                self._sync_effects_list()
            self.timeline.update()
            return
        self._sync_effects_list()

    def pick_image_mask(self) -> None:
        """Open a folder/file dialog and apply PNG/SVG as overlay mask."""
        clip = self._active_clip_for_effects()
        if clip is None:
            QMessageBox.information(
                self,
                "Маска зображення",
                "Спочатку додай кліп на смугу або вибери кліп.",
            )
            return
        settings = QSettings()
        start_dir = str(
            settings.value("mask_image/last_dir", str(Path.home()), type=str) or Path.home()
        )
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Накласти маску зображення",
            start_dir,
            "Маски (*.png *.svg);;PNG (*.png);;SVG (*.svg);;Усі файли (*.*)",
        )
        if not path:
            return
        settings.setValue("mask_image/last_dir", str(Path(path).parent))
        self._apply_image_mask_path(path)

    def _on_mask_images_dropped(self, paths: list) -> None:
        if not paths:
            return
        # Prefer first PNG/SVG; apply to active clip
        for path in paths:
            if Path(path).suffix.lower() in MASK_IMAGE_EXTENSIONS and Path(path).is_file():
                self._apply_image_mask_path(str(path))
                return

    def _apply_image_mask_path(self, path: str) -> None:
        if not path or not Path(path).is_file():
            return
        if Path(path).suffix.lower() not in MASK_IMAGE_EXTENSIONS:
            QMessageBox.warning(
                self,
                "Маска зображення",
                "Підтримуються лише PNG або SVG з прозорим фоном.",
            )
            return
        clip = self._active_clip_for_effects()
        if clip is None:
            QMessageBox.information(
                self,
                "Маска зображення",
                "Спочатку додай кліп на смугу або вибери кліп.",
            )
            return
        norm = self._natural_mask_norm(path)
        eid = self.project.add_image_mask_effect(path, norm=norm)
        if eid:
            QSettings().setValue("mask_image/last_dir", str(Path(path).parent))
            # Jump playhead onto the masked clip so the overlay is visible.
            self._ensure_playhead_on_clip(self.project.selected_clip_id)
            self._refresh_sources()
            self._sync_effects_list()
            self._activate_effect_layer(eid)
        else:
            self._sync_effects_list()
            self._sync_mask_overlay()
        self._fit_video_item()

    def _on_effect_checked(self, effect_id: str, enabled: bool) -> None:
        clip = self._active_clip_for_effects()
        if clip is None:
            return
        # Keep selection on the clip we're editing.
        if self.project.selected_clip_id != clip.id:
            self.project.select_clip(clip.id)

        if effect_id in ("__speed__", "__mute__", "__video__"):
            if effect_id == "__speed__" and not enabled:
                self.project.set_selected_speed(100)
                self._ensure_player_source()
            elif effect_id == "__mute__" and not enabled:
                self._restore_default_audio()
            return

        self.project.set_effect_enabled(clip.id, effect_id, enabled)
        if not enabled and self._active_effect_id == effect_id:
            self._active_effect_id = ""
            self._preview_sel = "video"
            self._sync_effects_list()
            self._sync_mask_overlay()
        elif enabled:
            self._sync_effects_list()
            self._activate_effect_layer(effect_id)
        else:
            self._sync_effects_list()
            self._sync_mask_overlay()
        self._fit_video_item()

    def _restore_default_audio(self) -> None:
        """Return clip audio to the default unmuted 100% level."""
        clip = self._active_clip_for_effects()
        if clip is None:
            return
        if self.project.selected_clip_id != clip.id:
            self.project.select_clip(clip.id)
        self.project.set_selected_volume(100)
        self._ensure_player_source()
        self._sync_effects_list()
        self._sync_props()

    def _abandon_crop_edit(self) -> None:
        """Leave crop/scale edit without writing or reverting project data.

        Needed so Undo/Redo are not overwritten by the live crop overlay state.
        """
        if not self._crop_editing and self._crop_revert is None:
            return
        self._crop_editing = False
        self._crop_clip_id = ""
        self._crop_live_layout = None
        self._crop_live_area = None
        self._crop_revert = None
        self.crop_overlay.end()
        self.crop_edit_bar.hide()
        self._set_aspect_bar_visible(False)
        if self.btn_crop_reset is not None:
            self.btn_crop_reset.hide()

    def _history_undo(self) -> None:
        if not self.project.can_undo():
            return
        # Drop live framing overrides first — they would hide the restored clip.
        self._abandon_crop_edit()
        self.project.undo()
        self._after_history_change()

    def _history_redo(self) -> None:
        if not self.project.can_redo():
            return
        self._abandon_crop_edit()
        self.project.redo()
        self._after_history_change()

    def _after_history_change(self) -> None:
        self._active_effect_id = ""
        self._preview_sel = "video"
        self._sync_aspect_buttons()
        self._sync_effects_list()
        self._sync_mask_overlay()
        self._sync_history_buttons()
        if self.project.clips:
            self._refresh_active_preview()
        else:
            self.timeline.update()
            self._update_time_labels()
            self._sync_props()

    def _delete_video_clip_from_effects(self) -> None:
        """✕ on «Відео» — remove the clip from the timeline (undoable)."""
        clip = self._active_clip_for_effects()
        if clip is None:
            return
        answer = QMessageBox.question(
            self,
            "Видалити відео",
            "Видалити це відео з таймлайну?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._abandon_crop_edit()
        self.project.select_clip(clip.id)
        if self.project.delete_selected():
            self._active_effect_id = ""
            self._preview_sel = "video"
            self._sync_effects_list()
            self._sync_mask_overlay()
            self._sync_history_buttons()
            if self.project.clips:
                self._refresh_active_preview()
            else:
                self.timeline.update()
                self._update_time_labels()
                self._sync_props()
            self.status("Відео видалено — Ctrl+Z щоб повернути")

    def _on_effect_delete(self, effect_id: str) -> None:
        if effect_id == "__video__":
            self._delete_video_clip_from_effects()
            return
        clip = self._active_clip_for_effects()
        if clip is None:
            return
        if effect_id == "__mute__":
            self._restore_default_audio()
            return
        fx = clip.effect_by_id(effect_id)
        if fx is None:
            return
        answer = QMessageBox.question(
            self,
            "Видалити ефект",
            f"Видалити «{fx.label_uk()}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.project.selected_clip_id != clip.id:
            self.project.select_clip(clip.id)
        # Keep live framing in sync if this effect was driving the overlay.
        if self._crop_editing and is_framing_kind(fx.kind):
            if fx.kind == FRAME_CROP:
                self._crop_live_layout = (0.0, 0.0, 1.0, 1.0)
            elif fx.kind == FRAME_AREA:
                self._crop_live_area = (0.0, 0.0, 1.0, 1.0)
        if self.project.remove_effect(clip.id, effect_id):
            if self._active_effect_id == effect_id:
                self._active_effect_id = ""
            if is_image_mask_kind(fx.kind):
                self._preview_sel = "video"
            self._sync_effects_list()
            self._fit_video_item()
            self._sync_history_buttons()

    def _natural_mask_norm(self, path: str) -> tuple[float, float, float, float]:
        """Place PNG/SVG at its native pixel size on the current canvas."""
        size = self.video_item.nativeSize()
        if size.width() > 0 and size.height() > 0:
            cw, ch = self._preview_canvas_size(size)
        else:
            preset = self.project.canvas_pixel_size()
            cw, ch = preset if preset else (1920, 1080)
        return natural_image_norm(path, int(cw), int(ch))

    def _select_effect_row(self, row_id: str) -> None:
        self.effects_list.blockSignals(True)
        for i in range(self.effects_list.count()):
            it = self.effects_list.item(i)
            it.setSelected(it.data(Qt.ItemDataRole.UserRole) == row_id)
        self.effects_list.blockSignals(False)

    def _leave_crop_for_mask_layer(self) -> None:
        """Commit crop then drop chrome so the mask overlay can receive mouse input."""
        if not self._crop_editing and self._crop_revert is None:
            return
        # Keep per-clip framing — do not cancel when switching to the mask layer.
        if self._crop_editing:
            self._apply_crop_frame()
        else:
            self._abandon_crop_edit()
            self._fit_video_item()

    def _ensure_crop_editing(
        self,
        mode: str | None = None,
        *,
        select_framing_effect: bool = True,
    ) -> None:
        """Open crop/scale overlay; keep list selection on Video or framing row."""
        if self._subtitle_editing:
            self._cancel_subtitle_edit()
        clip = self.project.selected_clip()
        if clip is None:
            clip, _, _ = self.project.clip_at_playhead()
            if clip is not None:
                self.project.select_clip(clip.id)
        clip = self.project.selected_clip()
        if clip is None:
            return

        target = None
        if mode is not None:
            target = FRAME_MODE_AREA if mode == FRAME_MODE_AREA else FRAME_MODE_LAYOUT

        if self._crop_editing:
            if target is not None and target != self._crop_mode:
                self._set_crop_edit_mode(target)
            elif select_framing_effect:
                eid = self.project.ensure_framing_effect(self._crop_mode)
                if eid:
                    self._active_effect_id = eid
            if not select_framing_effect:
                self._active_effect_id = ""
            self.crop_edit_bar.show()
            self._set_aspect_bar_visible(True)
            self._sync_effects_list()
            self._sync_crop_overlay()
            return

        clip.migrate_legacy_layout()
        self._crop_revert = self._snapshot_crop_revert(clip)
        existing = clip.framing_mode()
        self._crop_mode = target or existing or FRAME_MODE_AREA
        self._crop_editing = True
        self._crop_clip_id = clip.id
        native = self.video_item.nativeSize()
        cover = (
            self._cover_layout_for_native(native)
            if native.width() > 0 and native.height() > 0
            else (0.0, 0.0, 1.0, 1.0)
        )
        identity = (0.0, 0.0, 1.0, 1.0)
        default_layout = (
            cover if self.project.canvas_pixel_size() is not None else identity
        )
        self._crop_live_layout = (
            clip.layout_norm()
            if (clip.has_layout_framing() or clip._layout_non_identity())
            else default_layout
        )
        self._crop_live_area = (
            clip.area_norm()
            if (clip.has_area_framing() or clip._crop_non_identity())
            else identity
        )
        if any(e.kind == FRAME_CROP for e in clip.effects):
            self._crop_live_layout = clip.layout_norm()
        if any(e.kind == FRAME_AREA for e in clip.effects):
            self._crop_live_area = clip.crop_norm()
        if self._crop_mode == FRAME_MODE_LAYOUT:
            x, y, w, h = self._crop_live_layout
        else:
            x, y, w, h = self._crop_live_area
        self._sync_crop_mode_buttons()
        self.crop_edit_bar.show()
        self._set_aspect_bar_visible(True)
        if self.btn_crop_reset is not None:
            self.btn_crop_reset.show()
        eid = self.project.ensure_framing_effect(self._crop_mode)
        if select_framing_effect and eid:
            self._active_effect_id = eid
        elif not select_framing_effect:
            self._active_effect_id = ""
        self._sync_effects_list()
        self._fit_video_item()
        self.crop_overlay.setGeometry(self.video_view.rect())
        self.crop_overlay.begin(x, y, w, h, mode=self._crop_mode)
        self._sync_crop_overlay()

    def _activate_effect_layer(self, eid: str) -> None:
        """Effects-list selection drives which preview layer is interactive."""
        if eid in ("__speed__", "__mute__"):
            return

        clip = self._active_clip_for_effects()
        if eid == "__video__":
            self._preview_sel = "video"
            self._active_effect_id = ""
            self._ensure_crop_editing(select_framing_effect=False)
            self._select_effect_row("__video__")
            self._sync_mask_overlay()
            return

        if clip is None:
            return
        fx = clip.effect_by_id(eid)
        if fx is None:
            return

        if is_framing_kind(fx.kind):
            self._preview_sel = "video"
            self._active_effect_id = eid
            mode = FRAME_MODE_LAYOUT if fx.kind == FRAME_CROP else FRAME_MODE_AREA
            self._ensure_crop_editing(mode=mode, select_framing_effect=True)
            self._select_effect_row(eid)
            self._sync_mask_overlay()
            return

        # Letterbox / image mask — crop overlay must not sit on top.
        self._leave_crop_for_mask_layer()
        self._active_effect_id = eid
        if is_image_mask_kind(fx.kind):
            self._preview_sel = "image"
        else:
            self._preview_sel = "video"
        self._select_effect_row(eid)
        self._sync_mask_overlay()

    def _on_preview_image_selected(self, effect_id: str) -> None:
        self._leave_crop_for_mask_layer()
        self._preview_sel = "image"
        self._active_effect_id = effect_id
        clip = self._clip_owning_effect(effect_id) or self._preview_clip()
        if clip is not None and self.project.selected_clip_id != clip.id:
            self.project.select_clip(clip.id)
        self._select_effect_row(effect_id)
        self._sync_mask_overlay()

    def _on_preview_video_selected(self) -> None:
        self._preview_sel = "video"
        # Clear image handles; highlight «Відео» unless a stripe mask is active.
        if self._active_effect_id:
            clip = self._clip_owning_effect(self._active_effect_id) or self._preview_clip()
            if clip is not None:
                fx = clip.effect_by_id(self._active_effect_id)
                if fx is not None and is_image_mask_kind(fx.kind):
                    self._active_effect_id = ""
                elif fx is not None and is_mask_kind(fx.kind):
                    self._select_effect_row(fx.id)
                    self._sync_mask_overlay()
                    return
        self._active_effect_id = ""
        self._select_effect_row("__video__")
        self._sync_mask_overlay()

    def _on_effect_selection_changed(self) -> None:
        items = self.effects_list.selectedItems()
        if not items:
            return
        eid = str(items[0].data(Qt.ItemDataRole.UserRole) or "")
        self._activate_effect_layer(eid)

    def _on_mask_edit_started(self, effect_id: str) -> None:
        clip = self._clip_owning_effect(effect_id) or self._preview_clip()
        if clip is None:
            return
        self._leave_crop_for_mask_layer()
        self.project.select_clip(clip.id)
        self._active_effect_id = effect_id
        fx = clip.effect_by_id(effect_id)
        if fx is not None and is_image_mask_kind(fx.kind):
            self._preview_sel = "image"
        else:
            self._preview_sel = "video"
        if not self._mask_gesture:
            self.project.checkpoint()
            self._mask_gesture = True
        self._select_effect_row(effect_id)
        self._sync_mask_overlay()

    def _on_mask_pct_dragged(self, effect_id: str, pct: float) -> None:
        clip = self._clip_owning_effect(effect_id)
        if clip is None:
            return
        self.project.set_effect_mask_pct(clip.id, effect_id, pct, checkpoint=False)
        self._sync_mask_overlay()

    def _on_image_mask_rect_dragged(
        self, effect_id: str, x: float, y: float, w: float, h: float
    ) -> None:
        clip = self._clip_owning_effect(effect_id)
        if clip is None:
            return
        self.project.set_effect_image_rect(
            clip.id,
            effect_id,
            image_x=x,
            image_y=y,
            image_w=w,
            image_h=h,
            checkpoint=False,
        )
        # Keep layer rects fresh; overlay already mirrors the drag geometry.
        self.mask_overlay.set_layer_rects(
            self._video_content_rect(),
            self._full_video_content_rect(),
        )

    def _on_mask_edit_finished(self) -> None:
        self._mask_gesture = False
        self._sync_effects_list()
        self._sync_mask_overlay()
        self._sync_history_buttons()

    def _apply_clip_audio_visual(self, clip, *, force_fit: bool = False) -> None:
        rate = max(0.25, min(4.0, clip.speed_pct / 100.0))
        self.player.setPlaybackRate(rate)
        if self._transition_preview_active:
            # Volumes are driven by _sync_transition_preview during dissolves.
            if force_fit or clip.id != self._last_av_clip_id or clip.mirror:
                self._fit_video_item()
            self._last_av_clip_id = clip.id
            return
        if clip.muted or clip.volume_pct <= 0:
            self.audio.setVolume(0.0)
            self.audio.setMuted(True)
        else:
            self.audio.setMuted(False)
            self.audio.setVolume(max(0.0, min(1.0, clip.volume_pct / 100.0)))
        if force_fit or clip.id != self._last_av_clip_id or clip.mirror:
            self._fit_video_item()
        self._last_av_clip_id = clip.id

    def _transition_zone_at(self, timeline_ms: int):
        """If playhead is in a dissolve into the next clip, return blend state.

        Returns (left, right, progress 0..1, left_offset_tl, right_offset_tl) or None.
        """
        t = max(0, int(timeline_ms))
        acc = 0
        clips = self.project.clips
        for i, clip in enumerate(clips[:-1]):
            dur = clip.duration_ms()
            join = acc + dur
            tr = int(getattr(clip, "transition_out_ms", 0) or 0)
            if tr >= 80 and join - tr <= t < join:
                progress = (t - (join - tr)) / float(tr)
                progress = max(0.0, min(1.0, progress))
                left_off = t - acc
                right_off = int(round(progress * tr))
                return clip, clips[i + 1], progress, left_off, right_off
            acc += dur
        return None

    def _end_transition_preview(self) -> None:
        if not self._transition_preview_active and self.video_item_b.opacity() <= 0.001:
            self.video_item.setOpacity(1.0)
            return
        self._transition_preview_active = False
        self.video_item.setOpacity(1.0)
        self.video_item_b.setOpacity(0.0)
        if self.player_b.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self.player_b.pause()
        self.audio_b.setVolume(0.0)
        self.audio_b.setMuted(True)

    def _on_seek_slot_free(self) -> None:
        """Apply the latest queued seek after the decoder had a moment to settle."""
        self._seek_busy = False
        player = self._want_seek_player
        pos = self._want_seek_source_ms
        if player is None or pos is None:
            return
        try:
            cur = int(player.position())
        except Exception:
            cur = -10_000
        if abs(cur - pos) >= 16:
            self._apply_media_seek(player, pos, force=True)

    def _apply_media_seek(
        self, player: QMediaPlayer, source_pos: int, *, force: bool = False
    ) -> None:
        """Single-flight setPosition — never stop()/seek on EndOfMedia (Qt Abort)."""
        self._want_seek_player = player
        self._want_seek_source_ms = int(source_pos)
        if self._seek_busy and not force:
            return
        try:
            status = player.mediaStatus()
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                # Revive pipeline, then seek on LoadedMedia — raw setPosition Aborts.
                if player is self.player:
                    src = self.player.source()
                    play_path = src.toLocalFile() if src is not None else self._last_play_path
                    if play_path:
                        self._eof_revive_seek_ms = int(source_pos)
                        self._revive_player_from_eof(play_path)
                return
            if status in (
                QMediaPlayer.MediaStatus.LoadingMedia,
                QMediaPlayer.MediaStatus.InvalidMedia,
                QMediaPlayer.MediaStatus.NoMedia,
            ):
                return
            cur = int(player.position())
            min_delta = 1 if force else (40 if not self._scrubbing else 80)
            if abs(cur - source_pos) < min_delta:
                return
            player.setPosition(int(source_pos))
        except Exception:
            return
        self._seek_busy = True
        self._seek_busy_timer.start()

    def _seek_player_to_clip_offset(
        self,
        player: QMediaPlayer,
        clip,
        offset_tl: int,
        *,
        force: bool = False,
    ) -> None:
        source_pos = clip.in_ms + int(round(offset_tl * clip.speed_pct / 100))
        source_pos = min(max(source_pos, clip.in_ms), max(clip.in_ms, clip.out_ms - 1))
        self._apply_media_seek(player, source_pos, force=force)

    def _sync_transition_preview(self, timeline_ms: int | None = None) -> None:
        """Live dissolve in the preview for the last N ms before a clip join."""
        if self._scrubbing:
            # Dual-player seeks while dragging lock the UI on long sources.
            return
        t = self.project.playhead_ms if timeline_ms is None else int(timeline_ms)
        zone = self._transition_zone_at(t)
        if zone is None:
            was = self._transition_preview_active
            self._end_transition_preview()
            if was:
                clip, _, _ = self.project.clip_at_playhead()
                if clip is not None:
                    self._apply_clip_audio_visual(clip)
            return

        left, right, progress, left_off, right_off = zone
        if self._waiting_for_proxy(left.source_path) or self._waiting_for_proxy(right.source_path):
            return

        path_a = self._playable_path(left.source_path)
        path_b = self._playable_path(right.source_path)
        url_a = QUrl.fromLocalFile(path_a)
        url_b = QUrl.fromLocalFile(path_b)
        if path_a != self._last_play_path or self.player.source() != url_a:
            self.player.setSource(url_a)
            self._last_play_path = path_a
        if path_b != self._last_play_path_b or self.player_b.source() != url_b:
            self.player_b.setSource(url_b)
            self._last_play_path_b = path_b

        self._transition_preview_active = True
        self.video_item.setOpacity(max(0.0, min(1.0, 1.0 - progress)))
        self.video_item_b.setOpacity(max(0.0, min(1.0, progress)))

        rate_a = max(0.25, min(4.0, left.speed_pct / 100.0))
        rate_b = max(0.25, min(4.0, right.speed_pct / 100.0))
        self.player.setPlaybackRate(rate_a)
        self.player_b.setPlaybackRate(rate_b)

        base_a = 0.0 if (left.muted or left.volume_pct <= 0) else max(0.0, min(1.0, left.volume_pct / 100.0))
        base_b = 0.0 if (right.muted or right.volume_pct <= 0) else max(0.0, min(1.0, right.volume_pct / 100.0))
        self.audio.setMuted(False)
        self.audio_b.setMuted(False)
        self.audio.setVolume(base_a * (1.0 - progress))
        self.audio_b.setVolume(base_b * progress)

        self._seek_player_to_clip_offset(self.player, left, left_off)
        self._seek_player_to_clip_offset(self.player_b, right, right_off)

        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        if playing:
            if self.player_b.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                self.player_b.play()
        else:
            if self.player_b.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.player_b.pause()

        # Keep B mirrored/cropped visually in sync when sizes arrive.
        self._layout_secondary_video_item(right)

    def _layout_secondary_video_item(self, clip) -> None:
        size = self.video_item_b.nativeSize()
        if size.width() <= 0 or size.height() <= 0:
            return
        # Use this clip's own framing on the shared black canvas.
        self._apply_video_item_layout(
            self.video_item_b, clip, size, allow_live=False
        )

    def _apply_playhead_to_player(
        self, timeline_ms: int | None = None, *, force_seek: bool = False
    ) -> None:
        if timeline_ms is not None:
            self.project.set_playhead(int(timeline_ms), emit=False)
        t = int(self.project.playhead_ms)
        if not self._scrubbing and self._transition_zone_at(t) is not None:
            self._sync_transition_preview(t)
            return
        if not self._scrubbing:
            self._end_transition_preview()
        clip, _, offset_tl = self.project.clip_at_playhead()
        if clip is None:
            return
        if self._waiting_for_proxy(clip.source_path):
            return
        play_path = self._playable_path(clip.source_path)
        url = QUrl.fromLocalFile(play_path)
        stuck = self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
        if stuck:
            source_pos = clip.in_ms + int(round(offset_tl * clip.speed_pct / 100))
            source_pos = min(max(source_pos, clip.in_ms), max(clip.in_ms, clip.out_ms - 1))
            self._eof_revive_seek_ms = source_pos
            self._revive_player_from_eof(play_path)
            self._apply_clip_audio_visual(clip, force_fit=True)
            return
        if play_path != self._last_play_path or self.player.source() != url:
            self.player.setSource(url)
            self._last_play_path = play_path
            self._apply_clip_audio_visual(clip, force_fit=True)
        elif clip.id != self._last_av_clip_id:
            self._apply_clip_audio_visual(clip, force_fit=True)
        self._seek_player_to_clip_offset(
            self.player, clip, offset_tl, force=force_seek
        )

    def _update_time_labels(self) -> None:
        total_ms = self.project.total_duration_ms()
        elapsed_ms = max(0, min(int(self.project.playhead_ms), total_ms))
        remaining_ms = max(0, total_ms - elapsed_ms)
        self.time_elapsed_label.setText(
            f'<span style="color:{ELAPSED_TIME_COLOR}">{_fmt_ms(elapsed_ms)}</span>'
        )
        self.time_remaining_label.setText(
            f'<span style="color:#d0d0d6">{_fmt_ms(remaining_ms)}</span>'
        )

    def _sync_props(self) -> None:
        clip = self.project.selected_clip()
        if clip is None:
            clip, _, _ = self.project.clip_at_playhead()
        blocked = clip is None
        for w in (self.chk_mute, self.vol_slider, self.speed_slider, self.mask_combo):
            w.blockSignals(True)
        if clip is None:
            self.chk_mute.setChecked(False)
            self.vol_slider.setValue(100)
            self.vol_label.setText("Гучність: —")
            self.speed_slider.setValue(100)
            self.speed_value.setText("—")
        else:
            self.chk_mute.setChecked(clip.muted or clip.volume_pct == 0)
            self.vol_slider.setValue(0 if clip.muted else clip.volume_pct)
            self.vol_label.setText(f"Гучність: {0 if clip.muted else clip.volume_pct}%")
            self.speed_slider.setValue(clip.speed_pct)
            self.speed_value.setText(f"{clip.speed_pct}%")
        self.mask_combo.setCurrentIndex(0)
        for w in (self.chk_mute, self.vol_slider, self.speed_slider, self.mask_combo):
            w.blockSignals(False)
            w.setEnabled(not blocked)
        self.speed_value.setEnabled(not blocked)
        if self.btn_crop is not None:
            self.btn_crop.setEnabled(not blocked)
        if getattr(self, "btn_mirror_preview", None) is not None:
            self.btn_mirror_preview.setEnabled(bool(self.project.clips))
        # Leaving the crop clip → commit its framing so other clips stay intact.
        if (
            self._crop_editing
            and not self._crop_committing
            and (clip is None or clip.id != self._crop_clip_id)
        ):
            self._apply_crop_frame()
        self._sync_effects_list()
        self._sync_mask_overlay()
        self._mask_gesture = False
        self._fit_video_item()

    def _on_mute(self, muted: bool) -> None:
        self.project.set_selected_muted(muted)
        clip = self.project.selected_clip()
        shown = 0 if (clip is None or muted or clip.volume_pct <= 0) else clip.volume_pct
        self.vol_slider.blockSignals(True)
        self.vol_slider.setValue(shown)
        self.vol_slider.blockSignals(False)
        self.vol_label.setText(f"Гучність: {shown}%")
        self._ensure_player_source()

    def _on_volume(self, value: int) -> None:
        self.vol_label.setText(f"Гучність: {value}%")
        self.chk_mute.blockSignals(True)
        self.chk_mute.setChecked(value == 0)
        self.chk_mute.blockSignals(False)
        self.project.set_selected_volume(value)
        self._ensure_player_source()

    def _on_speed(self, value: int) -> None:
        self.speed_value.setText(f"{int(value)}%")
        self.project.set_selected_speed(value)
        self._ensure_player_source()

    def _sync_crop_overlay(self) -> None:
        self.crop_overlay.setGeometry(self.video_view.rect())
        if not self._crop_editing:
            return
        self.crop_overlay.set_mode(self._crop_mode)
        # Crop + scale both use the working canvas so the frame can cover empty
        # canvas and video that sits outside the picture bounds.
        self.crop_overlay.set_video_rect(self._full_video_content_rect())
        self.crop_overlay.raise_()

    def _sync_subtitle_overlay(self) -> None:
        self.subtitle_overlay.setGeometry(self.video_view.rect())
        if not self._subtitle_editing:
            return
        # Map zone onto the actual video picture (source frame coords).
        self.subtitle_overlay.set_video_rect(self._video_content_rect())
        self.subtitle_overlay.raise_()

    def _begin_subtitle_edit(self, clip_id: str = "") -> None:
        if self.subtitle_cleaner.is_busy():
            self.status("Очищення субтитрів уже виконується")
            return
        if self._crop_editing:
            self._abandon_crop_edit()
        clip = self.project.clip_by_id(clip_id) if clip_id else self.project.selected_clip()
        if clip is None:
            self.status("Немає кліпу для очищення субтитрів")
            return
        self.project.select_clip(clip.id)
        self._subtitle_clip_id = clip.id
        self._subtitle_editing = True
        self.subtitle_edit_bar.show()
        self.crop_edit_bar.hide()
        self.subtitle_overlay.begin()
        self._ensure_player_source()
        self._fit_video_item()
        self._sync_subtitle_overlay()
        self.status("Виділи зону з субтитрами і натисни «Прибрати»")

    def _cancel_subtitle_edit(self) -> None:
        self._subtitle_editing = False
        self._subtitle_clip_id = ""
        self.subtitle_overlay.end()
        self.subtitle_edit_bar.hide()

    def _subtitle_norm_for_source(self, clip) -> tuple[float, float, float, float]:
        """Normalize overlay rect into source-frame space (undo preview mirror)."""
        x, y, w, h = self.subtitle_overlay.norm_rect()
        if clip is not None and getattr(clip, "mirror", False):
            x = 1.0 - x - w
        return (x, y, w, h)

    def _apply_subtitle_remove(self) -> None:
        if self.subtitle_cleaner.is_busy():
            return
        clip = self.project.clip_by_id(self._subtitle_clip_id) or self.project.selected_clip()
        if clip is None:
            self._cancel_subtitle_edit()
            return
        source = str(Path(clip.source_path).resolve())
        if not Path(source).is_file():
            QMessageBox.warning(self, "Субтитри", "Файл кліпу не знайдено.")
            return
        norm = self._subtitle_norm_for_source(clip)
        self._subtitle_clip_id = clip.id
        dlg = QProgressDialog("Прибираю субтитри…", "Скасувати", 0, 100, self)
        dlg.setWindowTitle("Субтитри")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)
        dlg.canceled.connect(self.subtitle_cleaner.cancel)
        self._subtitle_progress = dlg
        dlg.show()
        try:
            self.subtitle_cleaner.start(
                source,
                norm,
                in_ms=int(clip.in_ms),
                out_ms=int(clip.out_ms),
            )
        except Exception as exc:  # noqa: BLE001
            self._close_subtitle_progress()
            QMessageBox.warning(self, "Субтитри", str(exc))

    def _close_subtitle_progress(self) -> None:
        dlg = self._subtitle_progress
        self._subtitle_progress = None
        if dlg is not None:
            dlg.reset()
            dlg.close()

    def _on_subtitle_progress(self, frac: float) -> None:
        dlg = self._subtitle_progress
        if dlg is None:
            return
        dlg.setValue(max(0, min(100, int(round(float(frac) * 100)))))

    def _on_subtitle_finished(self, path: str) -> None:
        self._close_subtitle_progress()
        clip = self.project.clip_by_id(self._subtitle_clip_id) or self.project.selected_clip()
        self._cancel_subtitle_edit()
        path = str(Path(path).resolve())
        if not Path(path).is_file():
            QMessageBox.warning(self, "Субтитри", "Очищений файл не створено.")
            return
        if clip is None:
            self.import_paths([path])
            self.status("Субтитри прибрано — файл додано в медіа")
            return
        self.project.checkpoint()
        new_dur = probe_duration_ms(path) or max(1, clip.out_ms - clip.in_ms)
        clip.source_path = path
        clip.in_ms = 0
        clip.out_ms = max(1, new_dur)
        item = self.project.add_source(path, checkpoint=False)
        if item is not None:
            self._ensure_item_preview(item)
        self.project.changed.emit()
        self._ensure_player_source()
        self._fit_video_item()
        self.timeline.update()
        self.status("Субтитри прибрано з кліпу")

    def _on_subtitle_failed(self, message: str) -> None:
        self._close_subtitle_progress()
        text = (message or "").strip() or "Невідома помилка"
        if "Скасовано" in text:
            self.status("Очищення субтитрів скасовано")
            return
        QMessageBox.warning(self, "Субтитри", text)

    @staticmethod
    def _remap_rect_through_crop(
        nx: float,
        ny: float,
        nw: float,
        nh: float,
        ax: float,
        ay: float,
        aw: float,
        ah: float,
    ) -> tuple[float, float, float, float]:
        """Map a canvas-normalized rect into a crop window (same space as compose)."""
        aw = max(0.08, float(aw))
        ah = max(0.08, float(ah))
        return (
            (float(nx) - float(ax)) / aw,
            (float(ny) - float(ay)) / ah,
            float(nw) / aw,
            float(nh) / ah,
        )

    def _sync_crop_mode_buttons(self) -> None:
        area = self._crop_mode == FRAME_MODE_AREA
        self.btn_crop_mode_area.blockSignals(True)
        self.btn_crop_mode_layout.blockSignals(True)
        self.btn_crop_mode_area.setChecked(area)
        self.btn_crop_mode_layout.setChecked(not area)
        self.btn_crop_mode_area.blockSignals(False)
        self.btn_crop_mode_layout.blockSignals(False)

    def _set_crop_edit_mode(self, mode: str) -> None:
        mode = FRAME_MODE_AREA if mode == FRAME_MODE_AREA else FRAME_MODE_LAYOUT
        if mode == self._crop_mode and self._crop_editing:
            self._sync_crop_mode_buttons()
            return
        # Remember current overlay into the active live slot before switching.
        if self._crop_editing:
            cur = self.crop_overlay.norm_rect()
            if self._crop_mode == FRAME_MODE_LAYOUT:
                self._crop_live_layout = cur
            else:
                self._crop_live_area = cur
        self._crop_mode = mode
        self._sync_crop_mode_buttons()
        if not self._crop_editing:
            return
        # Keep the other tool's live rect; do not reset scale when opening crop.
        if mode == FRAME_MODE_LAYOUT:
            x, y, w, h = self._crop_live_layout or (0.0, 0.0, 1.0, 1.0)
        else:
            x, y, w, h = self._crop_live_area or (0.0, 0.0, 1.0, 1.0)
        locked = self.crop_overlay.aspect_locked()
        self.crop_overlay.begin(x, y, w, h, mode=mode)
        self.crop_overlay.set_aspect_locked(locked)
        # Appear in Overlay Effects immediately for the active tool.
        eid = self.project.ensure_framing_effect(mode)
        if eid:
            self._active_effect_id = eid
        self._sync_effects_list()
        self._fit_video_item()
        self._sync_crop_overlay()

    def _snapshot_crop_revert(self, clip) -> dict:
        """Capture framing so Cancel can fully undo live edits."""
        layout_fx = next((e for e in clip.effects if e.kind == FRAME_CROP), None)
        area_fx = next((e for e in clip.effects if e.kind == FRAME_AREA), None)
        masks = []
        for fx in clip.effects:
            if not is_image_mask_kind(fx.kind):
                continue
            masks.append(
                {
                    "id": fx.id,
                    "x": float(fx.image_x),
                    "y": float(fx.image_y),
                    "w": float(fx.image_w),
                    "h": float(fx.image_h),
                }
            )
        return {
            "clip_id": clip.id,
            "layout": (
                float(clip.layout_x),
                float(clip.layout_y),
                float(clip.layout_w),
                float(clip.layout_h),
            ),
            "area": (
                float(clip.crop_x),
                float(clip.crop_y),
                float(clip.crop_w),
                float(clip.crop_h),
            ),
            "had_layout_fx": layout_fx is not None,
            "layout_enabled": bool(layout_fx.enabled) if layout_fx else False,
            "had_area_fx": area_fx is not None,
            "area_enabled": bool(area_fx.enabled) if area_fx else False,
            "masks": masks,
        }

    def _restore_crop_revert(self) -> None:
        snap = self._crop_revert
        if not snap:
            return
        clip = self.project.clip_by_id(str(snap.get("clip_id") or ""))
        if clip is None:
            return
        lx, ly, lw, lh = snap["layout"]
        ax, ay, aw, ah = snap["area"]
        clip.layout_x, clip.layout_y, clip.layout_w, clip.layout_h = lx, ly, lw, lh
        clip.crop_x, clip.crop_y, clip.crop_w, clip.crop_h = ax, ay, aw, ah

        def _sync_fx(kind: str, *, had: bool, enabled: bool) -> None:
            existing = next((e for e in clip.effects if e.kind == kind), None)
            if had:
                if existing is None:
                    clip.effects.append(ClipEffect(kind=kind, enabled=enabled))
                else:
                    existing.enabled = enabled
            elif existing is not None:
                clip.effects = [e for e in clip.effects if e.kind != kind]

        _sync_fx(
            FRAME_CROP,
            had=bool(snap["had_layout_fx"]),
            enabled=bool(snap["layout_enabled"]),
        )
        _sync_fx(
            FRAME_AREA,
            had=bool(snap["had_area_fx"]),
            enabled=bool(snap["area_enabled"]),
        )
        for item in snap.get("masks") or []:
            fx = clip.effect_by_id(str(item.get("id") or ""))
            if fx is None or not is_image_mask_kind(fx.kind):
                continue
            fx.image_x = float(item["x"])
            fx.image_y = float(item["y"])
            fx.image_w = float(item["w"])
            fx.image_h = float(item["h"])
        self.project.changed.emit()
        self.project.mask_changed.emit(clip.id)

    def toggle_crop_frame(self) -> None:
        if self._crop_editing:
            self._exit_crop_mode(apply=False)
            return
        self._preview_sel = "video"
        self._ensure_crop_editing(select_framing_effect=True)
        self._sync_mask_overlay()

    def _on_crop_rect_live(self, x: float, y: float, w: float, h: float) -> None:
        if not self._crop_editing:
            return
        cid = self._crop_clip_id or None
        if self._crop_mode == FRAME_MODE_LAYOUT:
            self._crop_live_layout = (x, y, w, h)
            self.project.set_selected_crop(
                crop_x=x, crop_y=y, crop_w=w, crop_h=h,
                mode=FRAME_MODE_LAYOUT, checkpoint=False, clip_id=cid,
            )
            self._fit_video_item()
        else:
            self._crop_live_area = (x, y, w, h)
            self.project.set_selected_crop(
                crop_x=x, crop_y=y, crop_w=w, crop_h=h,
                mode=FRAME_MODE_AREA, checkpoint=False, clip_id=cid,
            )
            # Selection only — bake/compose happens on Apply.
            self._sync_crop_overlay()

    def _bake_canvas_crop_into_layout(self) -> None:
        """Fold area-crop into layout and remap image masks into the new frame."""
        clip = self.project.clip_by_id(self._crop_clip_id) or self.project.selected_clip()
        if clip is None:
            return
        native = self.video_item.nativeSize()
        default_layout = (
            self._cover_layout_for_native(native)
            if (
                self.project.canvas_pixel_size() is not None
                and native.width() > 0
                and native.height() > 0
            )
            else (0.0, 0.0, 1.0, 1.0)
        )
        layout = self._crop_live_layout or (
            clip.layout_norm()
            if clip.has_layout_framing()
            else default_layout
        )
        area = self._crop_live_area or (0.0, 0.0, 1.0, 1.0)
        ax, ay, aw, ah = area
        identity = (
            abs(ax) < 0.0005
            and abs(ay) < 0.0005
            and abs(aw - 1.0) < 0.0005
            and abs(ah - 1.0) < 0.0005
        )
        if not identity:
            for fx in list(clip.effects):
                if not is_image_mask_kind(fx.kind):
                    continue
                nx, ny, nw, nh = self._remap_rect_through_crop(
                    fx.image_x, fx.image_y, fx.image_w, fx.image_h, ax, ay, aw, ah
                )
                self.project.set_effect_image_rect(
                    clip.id,
                    fx.id,
                    image_x=nx,
                    image_y=ny,
                    image_w=nw,
                    image_h=nh,
                    checkpoint=False,
                )
            layout = self._compose_framing_norm(layout, area)
            area = (0.0, 0.0, 1.0, 1.0)
        self._crop_live_layout = layout
        self._crop_live_area = area

    def _apply_crop_frame(self) -> None:
        if not self._crop_editing or self._crop_committing:
            return
        self._crop_committing = True
        try:
            cid = self._crop_clip_id or None
            cur = self.crop_overlay.norm_rect()
            if self._crop_mode == FRAME_MODE_LAYOUT:
                self._crop_live_layout = cur
                layout = self._crop_live_layout or (0.0, 0.0, 1.0, 1.0)
                area = self._crop_live_area or (0.0, 0.0, 1.0, 1.0)
                self.project.set_selected_crop(
                    crop_x=layout[0],
                    crop_y=layout[1],
                    crop_w=layout[2],
                    crop_h=layout[3],
                    mode=FRAME_MODE_LAYOUT,
                    clip_id=cid,
                )
                self.project.set_selected_crop(
                    crop_x=area[0],
                    crop_y=area[1],
                    crop_w=area[2],
                    crop_h=area[3],
                    mode=FRAME_MODE_AREA,
                    checkpoint=False,
                    clip_id=cid,
                )
            else:
                self._crop_live_area = cur
                # One undo step: remap masks + bake crop window into layout.
                self.project.checkpoint()
                self._bake_canvas_crop_into_layout()
                layout = self._crop_live_layout or (0.0, 0.0, 1.0, 1.0)
                area = self._crop_live_area or (0.0, 0.0, 1.0, 1.0)
                self.project.set_selected_crop(
                    crop_x=layout[0],
                    crop_y=layout[1],
                    crop_w=layout[2],
                    crop_h=layout[3],
                    mode=FRAME_MODE_LAYOUT,
                    checkpoint=False,
                    clip_id=cid,
                )
                self.project.set_selected_crop(
                    crop_x=area[0],
                    crop_y=area[1],
                    crop_w=area[2],
                    crop_h=area[3],
                    mode=FRAME_MODE_AREA,
                    checkpoint=False,
                    clip_id=cid,
                )
            self._exit_crop_mode(apply=True)
        finally:
            self._crop_committing = False

    def _cancel_crop_frame(self) -> None:
        self._exit_crop_mode(apply=False)

    def _reset_crop_frame(self) -> None:
        """Reset video to original full-frame size (header crosshair button)."""
        if self._crop_editing:
            if self._crop_mode == FRAME_MODE_LAYOUT:
                native = self.video_item.nativeSize()
                if (
                    self.project.canvas_pixel_size() is not None
                    and native.width() > 0
                    and native.height() > 0
                ):
                    self._crop_live_layout = self._cover_layout_for_native(native)
                else:
                    self._crop_live_layout = (0.0, 0.0, 1.0, 1.0)
                x, y, w, h = self._crop_live_layout
                self.crop_overlay.set_norm_rect(x, y, w, h)
            else:
                self._crop_live_area = (0.0, 0.0, 1.0, 1.0)
                self.crop_overlay.set_norm_rect(0.0, 0.0, 1.0, 1.0)
            self._fit_video_item()
            self._sync_crop_overlay()
            return
        clip = self.project.selected_clip()
        if clip is None:
            clip, _, _ = self.project.clip_at_playhead()
            if clip is not None:
                self.project.select_clip(clip.id)
        if self.project.selected_clip() is None:
            return
        self.project.clear_selected_crop()
        self._fit_video_item()
        self.status("Відео повернуто до початкового розміру")

    def _exit_crop_mode(self, *, apply: bool) -> None:
        if not apply:
            self._restore_crop_revert()
        self._crop_editing = False
        self._crop_clip_id = ""
        self._crop_live_layout = None
        self._crop_live_area = None
        self._crop_revert = None
        self.crop_overlay.end()
        self.crop_edit_bar.hide()
        self._set_aspect_bar_visible(False)
        if self.btn_crop_reset is not None:
            self.btn_crop_reset.hide()
        self._sync_effects_list()
        self._fit_video_item()

    def do_split(self) -> None:
        # Split is local timeline math; signals already refresh UI without
        # reloading the media decoder (that was ~1s of lag).
        self.project.split_at_playhead()

    def do_trim_left(self) -> None:
        if self.project.trim_left_at_playhead():
            self._refresh_active_preview()

    def do_trim_right(self) -> None:
        if self.project.trim_right_at_playhead():
            self._refresh_active_preview()

    def do_delete(self) -> None:
        # Delete key on a selected preview image removes the mask, not the clip.
        if self._preview_sel == "image" and self._active_effect_id:
            clip = self._clip_owning_effect(self._active_effect_id) or self._preview_clip()
            if clip is not None:
                fx = clip.effect_by_id(self._active_effect_id)
                if fx is not None and is_image_mask_kind(fx.kind):
                    eid = fx.id
                    if self.project.remove_effect(clip.id, eid):
                        self._active_effect_id = ""
                        self._preview_sel = "video"
                        self._sync_effects_list()
                        self._sync_mask_overlay()
                        self._fit_video_item()
                        self.timeline.update()
                        self.status("Маску зображення видалено")
                        return
        self.project.delete_selected()

    def do_copy(self) -> None:
        n = len(self.project.selected_clips())
        if self.project.copy_selected():
            self.status(
                f"Скопійовано кліпів: {max(1, n)} — Ctrl+V / Ctrl+R щоб вставити"
            )

    def do_paste(self) -> None:
        if not self.project.has_clipboard():
            # Convenience: if nothing copied yet, copy selection then paste once.
            if not self.project.copy_selected():
                self.status("Немає кліпа для вставки")
                return
        if self.project.paste_clipboard(1):
            self._refresh_active_preview()
            self.status("Вставлено")

    def do_duplicate(self) -> None:
        if self.project.duplicate_selected(1):
            self._refresh_active_preview()
            self.status("Дубльовано")

    def do_repeat(self) -> None:
        """Paste the selected (or copied) clip several times to loop it."""
        if not self.project.has_clipboard():
            if not self.project.copy_selected():
                self.status("Немає кліпа для повторення")
                return
        times, ok = QInputDialog.getInt(
            self,
            "Повторити кліп",
            "Скільки разів вставити копію після вибраного?",
            3,
            1,
            200,
            1,
        )
        if not ok:
            return
        if self.project.paste_clipboard(times):
            self._refresh_active_preview()
            self.status(f"Вставлено копій: {times}")
        self._refresh_active_preview()

    def status(self, msg: str, ms: int = 4000) -> None:
        self.statusBar().showMessage(msg, ms)

    def fit_timeline_to_window(self) -> None:
        """Zoom the strip out/in so the full project fits the current window width."""
        self.timeline.fit_to_window()
        self.status("Смугу вміщено у ширину вікна (Ctrl+0)")

    def do_mirror(self) -> None:
        """Toolbar: mirror only the selected timeline clip(s)."""
        if self.project.toggle_mirror_selected():
            self._refresh_active_preview()

    def do_add_transition(self) -> None:
        """Add a soft dissolve at the next free join between clips."""
        if len(self.project.clips) < 2:
            QMessageBox.information(
                self,
                "Перехід",
                "Потрібно щонайменше два шматки на смузі.",
            )
            return
        join_n = self.project.add_transition_at_next_join(500)
        if join_n <= 0:
            QMessageBox.information(
                self,
                "Перехід",
                "Немає вільного стику для переходу.\n"
                "Або всі стики вже з переходом, або сусідні шматки закороткі.",
            )
            return
        self.timeline.update()
        self.status(f"Плавний перехід між {join_n}-м і {join_n + 1}-м шматком")

    def do_mirror_all(self) -> None:
        """Preview: mirror the entire timeline / whole video."""
        if self.project.toggle_mirror_all():
            self._refresh_active_preview()

    def do_merge(self) -> None:
        if not self.project.merge_with_next():
            QMessageBox.information(
                self,
                "Об’єднати",
                "Об’єднати можна лише суміжні шматки одного файлу без пропуску між ними "
                "(наприклад, після «Розрізати»).\n\n"
                "Якщо між шматками в оригіналі є вирізаний фрагмент — їх не зливаємо, "
                "інакше в кліп потрапить і цей проміжок.",
            )
        else:
            self._apply_playhead_to_player()

    def do_unmerge(self) -> None:
        if self.project.unmerge_selected():
            self._refresh_active_preview()

    def change_cover_frame(self) -> None:
        """Set media-bin cover to the current playhead frame of the active clip."""
        clip = self._active_clip()
        if clip is None:
            QMessageBox.information(self, "Обкладинка", "Спочатку додай і вибери кліп на смузі.")
            return
        item = self._find_source(clip.source_path)
        if item is None:
            return
        # Source time at playhead within this clip
        start = self.project.timeline_start_of(clip.id)
        offset_tl = max(0, self.project.playhead_ms - start)
        source_t = clip.in_ms + int(round(offset_tl * clip.speed_pct / 100))
        source_t = min(max(source_t, clip.in_ms), max(clip.in_ms, clip.out_ms - 1))
        item.cover_ms = int(source_t)
        try:
            icon_pm = media_bin_icon(
                item.path, item.playable_path(), cover_ms=item.cover_ms, force=True
            )
            self._media_icon_cache[(item.path, int(item.cover_ms))] = icon_pm
        except Exception as exc:
            QMessageBox.warning(self, "Обкладинка", str(exc))
            return
        self._last_sources_sig = ()
        self._refresh_sources()
        self._last_sources_sig = self._sources_signature()
        # Keep playhead on the chosen frame and show it
        self.seek_ms(start + offset_tl, immediate=True)

    def _on_transition_context_menu(self, clip_id: str, global_pos) -> None:
        self.project.select_transition(clip_id)
        self.timeline.update()
        menu = QMenu(self)
        act_delete = menu.addAction("Видалити перехід")
        chosen = menu.exec(global_pos)
        if chosen is act_delete:
            self.project.clear_transition_out(clip_id)
            self.timeline.update()
            self.status("Перехід видалено")

    def _on_clip_context_menu(self, clip_id: str, global_pos) -> None:
        self.project.select_clip(clip_id)
        clip = self.project.clip_by_id(clip_id)
        menu = QMenu(self)
        act_export = menu.addAction("Експортувати вибране\tCtrl+E")
        act_mirror = menu.addAction("Віддзеркалити")
        menu.addSeparator()
        act_split = menu.addAction("Розрізати тут")
        act_trim_l = menu.addAction("Обрізати зліва")
        act_trim_r = menu.addAction("Обрізати справа")
        menu.addSeparator()
        act_copy = menu.addAction("Копіювати\tCtrl+C")
        act_paste = menu.addAction("Вставити\tCtrl+V")
        act_dup = menu.addAction("Дублювати\tCtrl+D")
        act_repeat = menu.addAction("Повторити…\tCtrl+R")
        menu.addSeparator()
        act_copy_mask = menu.addAction("Копіювати маску")
        act_paste_mask = menu.addAction("Вставити маску")
        has_mask = bool(clip is not None and clip.has_mask())
        act_copy_mask.setEnabled(has_mask)
        act_paste_mask.setEnabled(self.project.has_mask_clipboard())
        menu.addSeparator()
        act_subtitles = menu.addAction("Прибрати субтитри…")
        menu.addSeparator()
        act_delete = menu.addAction("Видалити")
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_export:
            self.export_selected()
        elif chosen is act_mirror:
            self.do_mirror()
        elif chosen is act_split:
            self.do_split()
        elif chosen is act_trim_l:
            self.do_trim_left()
        elif chosen is act_trim_r:
            self.do_trim_right()
        elif chosen is act_copy:
            self.do_copy()
        elif chosen is act_paste:
            self.do_paste()
        elif chosen is act_dup:
            self.do_duplicate()
        elif chosen is act_repeat:
            self.do_repeat()
        elif chosen is act_copy_mask:
            if self.project.copy_masks_to_clipboard(clip_id):
                self.status("Маску скопійовано")
        elif chosen is act_paste_mask:
            if self.project.paste_masks_from_clipboard(clip_id):
                self._sync_effects_list()
                self._sync_mask_overlay()
                self._fit_video_item()
                self.timeline.update()
                self.status("Маску вставлено")
        elif chosen is act_subtitles:
            self._begin_subtitle_edit(clip_id)
        elif chosen is act_delete:
            self.do_delete()

    def _export_settings(self) -> QSettings:
        return QSettings("MontagerQuest", "MontagerQuest")

    def _suggested_export_path(self, default_name: str) -> str:
        s = self._export_settings()
        last_dir = str(s.value("export/last_dir", "") or "")
        last_name = str(s.value("export/last_name", "") or "").strip()
        name = last_name if last_name else default_name
        if last_dir and Path(last_dir).is_dir():
            return str(Path(last_dir) / name)
        return name

    @staticmethod
    def _split_numbered_stem(stem: str) -> tuple[str, int, int]:
        """Parse ``name_01`` → (``name_``, 1, 2). Plain ``name`` → (``name_``, 0, 2)."""
        match = re.match(r"^(.*_)(\d+)$", stem)
        if match:
            return match.group(1), int(match.group(2)), max(2, len(match.group(2)))
        return f"{stem}_", 0, 2

    @staticmethod
    def _unique_export_path(path: str | Path) -> Path:
        """If ``name.mp4`` exists → ``name_01.mp4``; ``name_01.mp4`` → ``name_02.mp4``, …"""
        p = Path(path)
        suffix = p.suffix if p.suffix else ".mp4"
        if not p.suffix:
            p = p.with_suffix(suffix)
        if not p.exists():
            return p
        base, num, width = MainWindow._split_numbered_stem(p.stem)
        parent = p.parent
        n = num + 1
        while n < 10000:
            candidate = parent / f"{base}{n:0{width}d}{suffix}"
            if not candidate.exists():
                return candidate
            n += 1
        return parent / f"{base}{n:0{width}d}{suffix}"

    def _ask_export_name_if_exists(self, path: str | Path) -> str | None:
        """If file exists, ask to save as ``name_01`` with ``_01`` pre-selected.

        Returns final path string, or None if cancelled.
        """
        p = Path(path)
        preferred = p.suffix.lower() if p.suffix.lower() in EXPORT_EXTENSIONS else ".mp4"
        if not p.suffix:
            p = p.with_suffix(preferred)
        if not p.exists():
            return str(p)

        suggested = self._unique_export_path(p)
        dlg = QDialog(self)
        dlg.setWindowTitle("Файл уже існує")
        dlg.setModal(True)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Такий файл вже є. Зберегти:"))
        edit = QLineEdit(suggested.name)
        edit.setMinimumWidth(360)
        lay.addWidget(edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Yes).setText("Так")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Скасувати")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)

        def _select_suffix() -> None:
            text = edit.text()
            stem = Path(text).stem
            match = re.search(r"(_\d{2,})$", stem)
            if match:
                edit.setSelection(match.start(), match.end() - match.start())
            else:
                # Fallback: last 3 chars of stem (e.g. _01) if long enough.
                if len(stem) >= 3:
                    edit.setSelection(len(stem) - 3, 3)

        # Selection after the dialog is shown / field focused.
        QTimer.singleShot(0, _select_suffix)
        edit.setFocus(Qt.FocusReason.OtherFocusReason)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None

        name = (edit.text() or "").strip()
        if not name:
            return None
        final = p.parent / name
        if not final.suffix:
            final = final.with_suffix(preferred)
        elif final.suffix.lower() not in EXPORT_EXTENSIONS:
            final = final.with_suffix(preferred)
        if final.exists():
            final = self._unique_export_path(final)
        return str(final)

    def _export_format_ext(self) -> str:
        s = self._export_settings()
        ext = str(s.value("export/last_ext", ".webm") or ".webm").lower()
        return ext if ext in EXPORT_EXTENSIONS else ".webm"

    def _set_export_format(self, ext: str, *, from_toggle: bool = False) -> None:
        ext = (ext or ".webm").lower()
        if ext not in EXPORT_EXTENSIONS:
            ext = ".webm"
        self._export_settings().setValue("export/last_ext", ext)
        if not from_toggle:
            self.export_format_toggle.blockSignals(True)
            self.export_format_toggle.setExtension(ext, animate=True)
            self.export_format_toggle.blockSignals(False)
        label = "WebM" if ext == ".webm" else "MP4"
        self.status(f"Формат збереження: {label}")

    def _on_export_format_toggled(self, ext: str) -> None:
        self._set_export_format(ext, from_toggle=True)

    def _sync_export_format_toggle(self) -> None:
        ext = self._export_format_ext()
        self.export_format_toggle.blockSignals(True)
        self.export_format_toggle.setExtension(ext, animate=False)
        self.export_format_toggle.blockSignals(False)

    def _pick_export_path(self, title: str, default_name: str) -> str | None:
        s = self._export_settings()
        last_ext = self._export_format_ext()
        # Prefer last chosen container; keep the suggested stem from default_name.
        stem = Path(default_name).stem or "export"
        suggested = self._suggested_export_path(f"{stem}{last_ext}")
        # last_name in settings may still be *.mp4 — force the preferred container.
        suggested = str(Path(suggested).with_suffix(last_ext))
        selected_filter = (
            "WebM — малий розмір для гри (*.webm)"
            if last_ext == ".webm"
            else "MP4 — сумісність (*.mp4)"
        )
        path, chosen = QFileDialog.getSaveFileName(
            self,
            title,
            suggested,
            EXPORT_FILTER,
            selected_filter,
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return None
        ext = ".webm"
        if "MP4" in (chosen or "") or path.lower().endswith(".mp4"):
            ext = ".mp4"
        elif path.lower().endswith(".webm"):
            ext = ".webm"
        elif "WebM" in (chosen or ""):
            ext = ".webm"
        p = Path(path)
        if p.suffix.lower() not in EXPORT_EXTENSIONS:
            path = str(p.with_suffix(ext))
        else:
            ext = p.suffix.lower()
        s.setValue("export/last_ext", ext)
        self._sync_export_format_toggle()
        return self._ask_export_name_if_exists(path)

    def _remember_export_path(self, path: str) -> None:
        p = Path(path)
        s = self._export_settings()
        s.setValue("export/last_dir", str(p.parent))
        s.setValue("export/last_name", p.name)
        if p.suffix.lower() in EXPORT_EXTENSIONS:
            s.setValue("export/last_ext", p.suffix.lower())
            self._sync_export_format_toggle()

    def show_about(self) -> None:
        text = (
            "<b>Montager Quest</b><br><br>"
            "<b>Українською</b><br>"
            "Проста програма для монтажу відео: імпорт кліпів, нарізка на смузі, "
            "гучність і швидкість, маски letterbox, прев’ю та експорт у MP4. "
            "Зручна для квестів і коротких роликів.<br><br>"
            "Автор: Олександр<br>"
            "Email: <a href=\"mailto:metel.sky12@gmail.com\">metel.sky12@gmail.com</a>"
            "<br><br>"
            "<b>English</b><br>"
            "A lightweight video editor: import clips, cut on the timeline, "
            "adjust volume and speed, apply letterbox masks, preview, and export to MP4. "
            "Built for quests and short-form videos.<br><br>"
            "Created by: Oleksandr<br>"
            "Email: <a href=\"mailto:metel.sky12@gmail.com\">metel.sky12@gmail.com</a>"
        )
        box = QMessageBox(self)
        box.setWindowTitle("Про програму / About")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(text)
        box.setIcon(QMessageBox.Icon.Information)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def export_selected(self) -> None:
        selected = self.project.selected_clips()
        if not selected:
            clip, _, _ = self.project.clip_at_playhead()
            if clip is not None:
                selected = [clip]
        if not selected:
            QMessageBox.warning(self, "Експорт", "Немає вибраного відрізка.")
            return
        groups = contiguous_selected_groups(self.project.clips, selected)
        if len(groups) == 1 and len(groups[0]) == 1:
            path = self._pick_export_path("Експортувати вибране", "clip.mp4")
            if not path:
                return
            try:
                export_clip(
                    groups[0][0],
                    path,
                    canvas_aspect=self.project.canvas_aspect,
                )
                self._remember_export_path(path)
            except Exception as exc:
                QMessageBox.critical(self, "Експорт", str(exc))
            return

        path = self._pick_export_path(
            "Експортувати вибране (ім’я першого файлу)", "clip_01.mp4"
        )
        if not path:
            return
        targets = self._numbered_export_paths(path, len(groups))
        self._export_groups_with_progress(groups, targets)

    def export_all(self) -> None:
        if not self.project.clips:
            QMessageBox.warning(self, "Експорт", "Смуга порожня.")
            return
        path = self._pick_export_path("Зберегти відео", "timeline.mp4")
        if not path:
            return
        try:
            export_timeline(
                self.project.clips,
                path,
                canvas_aspect=self.project.canvas_aspect,
            )
            self._remember_export_path(path)
            self.status(f"Збережено: {Path(path).name}")
        except Exception as exc:
            QMessageBox.critical(self, "Експорт", str(exc))

    def _numbered_export_paths(self, first_path: str | Path, count: int) -> list[Path]:
        """Build Piper_01, Piper_02, … from the name chosen for the first file."""
        first = Path(first_path)
        suffix = first.suffix if first.suffix else ".mp4"
        parent = first.parent
        prefix, start, width = self._split_numbered_stem(first.stem)
        if start <= 0:
            start = 1
            width = max(2, len(str(start + count - 1)), width)
        paths: list[Path] = []
        used: set[str] = set()
        n = start
        for _ in range(count):
            while True:
                candidate = parent / f"{prefix}{n:0{width}d}{suffix}"
                key = str(candidate).lower()
                if not candidate.exists() and key not in used:
                    used.add(key)
                    paths.append(candidate)
                    n += 1
                    break
                n += 1
                if n > start + count + 10000:
                    # Extreme fallback — should never hit in practice.
                    paths.append(self._unique_export_path(candidate))
                    break
        return paths

    def _export_groups_with_progress(
        self, groups: list[list], targets: list[Path]
    ) -> None:
        progress = QProgressDialog(
            "Збереження…", "Скасувати", 0, len(groups), self
        )
        progress.setWindowTitle("Експорт")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        saved = 0
        try:
            for i, (group, dest) in enumerate(zip(groups, targets)):
                if progress.wasCanceled():
                    break
                progress.setLabelText(f"Збереження {dest.name} ({i + 1}/{len(groups)})…")
                QApplication.processEvents()
                export_clip_group(
                    group,
                    str(dest),
                    canvas_aspect=self.project.canvas_aspect,
                )
                saved += 1
                progress.setValue(i + 1)
                QApplication.processEvents()
            if saved:
                self._remember_export_path(str(targets[0]))
            if progress.wasCanceled():
                QMessageBox.information(
                    self,
                    "Експорт",
                    f"Скасовано. Збережено {saved} з {len(groups)}.",
                )
            elif saved == 1:
                QMessageBox.information(
                    self,
                    "Експорт",
                    f"Збережено:\n{targets[0].name}",
                )
            else:
                QMessageBox.information(
                    self,
                    "Експорт",
                    f"Збережено {saved} файл(ів):\n{targets[0].name} … {targets[saved - 1].name}",
                )
        except Exception as exc:
            QMessageBox.critical(self, "Експорт", str(exc))
        finally:
            progress.close()

    def export_each_clip(self) -> None:
        clips = list(self.project.clips)
        if not clips:
            QMessageBox.warning(self, "Експорт", "Смуга порожня.")
            return
        # Clips joined by a dissolve stay in one output file.
        groups = group_clips_by_transitions(clips)
        path = self._pick_export_path(
            "Зберегти всі відео окремо (ім’я першого файлу)", "Piper_01.mp4"
        )
        if not path:
            return
        targets = self._numbered_export_paths(path, len(groups))
        self._export_groups_with_progress(groups, targets)
