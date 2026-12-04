# Dark gray workspace; panels without heavy outlines; 5px gaps in layout
APP_BG = "#1e1f24"
PANEL_BG = "#2a2b30"


def build_app_style() -> str:
    """Build stylesheet after QApplication exists (checkbox icons need a QApp)."""
    from montager.ui.icons import checkbox_indicator_urls

    chk_off, chk_on = checkbox_indicator_urls()
    return f"""
QMainWindow, QWidget {{
  background: {APP_BG};
  color: #cccccc;
  font: 13px "Segoe UI";
}}
QWidget#topBar {{
  background: {APP_BG};
  border: none;
}}
QToolButton#menuWordBtn {{
  background: transparent;
  color: #cccccc;
  border: none;
  border-radius: 0px;
  padding: 2px 10px;
  font: 13px "Segoe UI";
}}
QToolButton#menuWordBtn:hover {{
  background: transparent;
  color: #ffffff;
}}
QToolButton#menuWordBtn:pressed {{
  background: transparent;
  color: #ffffff;
}}
QToolButton#menuWordBtn::menu-indicator {{
  image: none;
  width: 0px;
}}
QToolButton#exportBtn {{
  background: transparent;
  color: #cccccc;
  border: none;
  border-radius: 4px;
  padding: 2px 12px;
  font: 13px "Segoe UI";
}}
QToolButton#exportBtn:hover {{
  background: #3a3b42;
  color: #ffffff;
}}
QToolButton#exportBtn::menu-indicator {{
  image: none;
  width: 0px;
}}
QMenu {{
  background: {PANEL_BG};
  color: #cccccc;
  border: 1px solid #3c3c3c;
  padding: 4px 0px;
}}
QMenu::item {{
  padding: 5px 28px 5px 16px;
  background: transparent;
}}
QMenu::item:selected {{
  background: #094771;
  color: #ffffff;
}}
QPushButton {{
  background: #3a3b42;
  color: #e8e8ec;
  border: none;
  border-radius: 4px;
  padding: 5px 9px;
  min-height: 26px;
}}
QPushButton#importBtn {{
  background: #3a3b42;
  color: #e8e8ec;
  border: none;
  border-radius: 4px;
}}
QPushButton#importBtn:hover {{ background: #45464e; }}
QPushButton#importBtn:pressed {{ background: #50515a; }}
QPushButton:hover {{ background: #45464e; }}
QPushButton:pressed {{ background: #50515a; }}
QPushButton:disabled {{ color: #777; }}
QPushButton#playBtn {{
  background: transparent;
  border: none;
  border-radius: 0px;
  padding: 0px;
  margin: 0px;
  min-width: 46px;
  max-width: 46px;
  min-height: 32px;
  max-height: 32px;
}}
QPushButton#playBtn:hover {{
  background: transparent;
}}
QPushButton#playBtn:pressed {{
  background: transparent;
}}
QWidget#cropEditBar {{
  background: transparent;
  border: none;
}}
QPushButton#cropEditBtn,
QPushButton#aspectBtn {{
  background: #3a3b42;
  color: #e8e8ec;
  border: none;
  border-radius: 3px;
  padding: 2px 7px;
  min-height: 20px;
  max-height: 22px;
  font: 600 11px "Segoe UI";
}}
QPushButton#cropEditBtn:hover,
QPushButton#aspectBtn:hover {{
  background: #45464e;
  color: #ffffff;
}}
QPushButton#cropEditBtn:pressed,
QPushButton#aspectBtn:pressed {{
  background: #50515a;
}}
QPushButton#cropEditBtn:checked,
QPushButton#aspectBtn:checked {{
  background: #094771;
  color: #ffffff;
}}
QToolButton#previewZoomBtn {{
  background: transparent;
  border: none;
  border-radius: 3px;
  padding: 0px;
}}
QToolButton#previewZoomBtn:hover {{ background: rgba(255,255,255,0.08); }}
QToolButton#previewZoomBtn:checked {{ background: rgba(9,71,113,0.55); }}
QLabel#previewZoomLabel {{
  background: transparent;
  color: #d0d0d6;
  font: 600 11px "Segoe UI";
}}
QLabel#formatTitleLine {{
  background: transparent;
  color: #d0d0d6;
  font: 600 12px "Segoe UI";
  padding: 0px;
  margin: 0px;
}}
QSlider#previewZoomSlider::groove:horizontal {{
  height: 4px;
  background: #3a3b42;
  border-radius: 2px;
}}
QSlider#previewZoomSlider::handle:horizontal {{
  width: 12px;
  margin: -5px 0;
  background: #e8e8ec;
  border-radius: 6px;
}}
QToolButton#cropResetBtn {{
  background: transparent;
  border: none;
  border-radius: 0px;
  padding: 0px;
  margin: 0px;
}}
QToolButton#cropResetBtn:hover {{ background: rgba(255,255,255,0.08); }}
QToolButton#cropResetBtn:pressed {{ background: rgba(255,255,255,0.14); }}
QToolButton#toolIconBtn {{
  background: {PANEL_BG};
  border: none;
  border-radius: 4px;
  padding: 4px;
  margin: 0px;
}}
QToolButton#toolIconBtn:hover {{ background: #3a3b42; }}
QToolButton#toolIconBtn:pressed {{ background: #45464e; }}
QToolButton#toolIconBtn:disabled {{ background: {PANEL_BG}; }}
QToolButton#coverBtn {{
  background: #3a3b42;
  border: none;
  border-radius: 6px;
  padding: 4px;
}}
QToolButton#coverBtn:hover {{ background: #45464e; }}
QToolButton#coverBtn:pressed {{ background: #50515a; }}
QFrame#toolSep {{
  background: #9a9aa2;
  border: none;
  max-width: 1px;
  min-width: 1px;
}}
QToolTip {{
  background-color: #2a2b30;
  color: #f0f0f0;
  border: 1px solid #000000;
  border-radius: 4px;
  padding: 6px 10px;
  font: 12px "Segoe UI";
}}
QListWidget {{
  background: {PANEL_BG};
  border: none;
  outline: none;
}}
QListWidget::item {{
  padding: 6px 4px 4px 4px;
  background: transparent;
  color: #f0f0f0;
}}
QListWidget::item:selected {{
  background: #3a3b42;
  border-radius: 6px;
}}
QListWidget::item:hover {{
  background: #32333a;
  border-radius: 6px;
}}
QListWidget#effectsList {{
  background-color: #1a1b1f;
  border: none;
  border-radius: 8px;
  outline: none;
  padding: 6px;
}}
QListWidget#effectsList::item {{
  padding: 6px 8px;
  background: transparent;
  border-radius: 4px;
}}
QListWidget#effectsList::item:selected {{
  background: #2a2b30;
}}
QListWidget#effectsList::item:hover {{
  background: #24252a;
}}
QSlider {{
  background: transparent;
  border: none;
}}
QSlider::groove:horizontal {{
  height: 6px;
  background: #141518;
  border: none;
  border-radius: 3px;
}}
QSlider::sub-page:horizontal, QSlider::add-page:horizontal {{
  background: #141518;
  border: none;
  border-radius: 3px;
}}
QSlider::handle:horizontal {{
  width: 14px;
  margin: -5px 0;
  background: #c9a227;
  border: none;
  border-radius: 7px;
}}
QLabel {{
  background: transparent;
  color: #cccccc;
}}
QLabel#zoneTitle {{
  background: transparent;
  color: #8a8a92;
  font: 600 11px "Segoe UI";
  padding: 0px;
  margin: 0px;
}}
QLabel#mediaTitle, QLabel#effectsTitle {{
  background: transparent;
  color: #ffffff;
  font: 600 11px "Segoe UI";
  padding: 2px 0px 4px 0px;
  margin: 0px;
}}
QWidget#effectsHeader {{
  background: transparent;
}}
QToolButton#effectsChevron {{
  background: transparent;
  color: #ffffff;
  border: none;
  font: 11px "Segoe UI";
  padding: 0px;
}}
QToolButton#effectsChevron:hover {{
  color: #c9a227;
}}
QFrame#mediaPanel, QFrame#previewPanel, QFrame#propsPanel, QFrame#effectsPanel {{
  background: {PANEL_BG};
  border: none;
  border-radius: 6px;
}}
QSplitter#leftColumnSplit::handle {{
  background: {APP_BG};
  height: 5px;
}}
QFrame#toolBar {{
  background-color: {PANEL_BG};
  border: none;
  border-radius: 6px;
}}
QFrame#toolBar QWidget {{
  background-color: {PANEL_BG};
  border: none;
}}
QFrame#toolBar QFrame#toolSep {{
  background-color: #9a9aa2;
  border: none;
  max-width: 1px;
  min-width: 1px;
}}
QFrame#timelinePanel {{
  background: transparent;
  border: none;
  border-radius: 12px;
}}
QLabel#timeLabel {{
  background: transparent;
  font: 600 12px "Consolas", "Segoe UI";
  color: #d0d0d6;
  padding-left: 2px;
}}
QWidget#aspectBar, QWidget#aspectBtns {{
  background: transparent;
  border: none;
}}
QPushButton#aspectBtn {{
  min-width: 38px;
}}
QCheckBox {{
  background: transparent;
  spacing: 8px;
}}
QCheckBox::indicator {{
  width: 16px;
  height: 16px;
  border: none;
  background: transparent;
}}
QCheckBox::indicator:unchecked {{
  image: url("{chk_off}");
}}
QCheckBox::indicator:checked {{
  image: url("{chk_on}");
}}
QSpinBox {{
  background: #232428;
  color: #e8e8ec;
  border: none;
  border-radius: 4px;
  padding: 4px 8px;
  min-width: 72px;
  min-height: 32px;
}}
QWidget#speedRow {{
  background: #232428;
  border: none;
  border-radius: 4px;
}}
QLabel#speedLabel {{
  background: transparent;
  color: #cccccc;
}}
QSpinBox#speedSpin {{
  background: transparent;
  border: none;
  font: 700 13px "Segoe UI";
  color: #ffffff;
  padding: 0px;
  min-height: 26px;
  selection-background-color: transparent;
  selection-color: #ffffff;
}}
QToolButton#spinChevron {{
  background: #3a3b42;
  color: #ffffff;
  border: none;
  border-radius: 4px;
  font: 10px "Segoe UI";
  padding: 0px;
}}
QToolButton#spinChevron:hover {{
  background: #45464e;
  color: #ffffff;
}}
QToolButton#spinChevron:pressed {{
  background: #50515a;
}}
QToolButton#spinChevron:disabled {{
  background: #2a2b30;
  color: #666666;
}}
QComboBox {{
  background: #232428;
  color: #e8e8ec;
  border: none;
  border-radius: 4px;
  padding: 4px 8px;
  min-height: 26px;
}}
QComboBox::drop-down {{
  border: none;
  width: 20px;
}}
QComboBox QAbstractItemView {{
  background: #2a2b30;
  color: #e8e8ec;
  selection-background-color: #094771;
  border: 1px solid #3c3c3c;
}}
QSplitter::handle {{
  background: {APP_BG};
  width: 5px;
  height: 5px;
}}
QGraphicsView {{
  background: {PANEL_BG};
  border: none;
}}
"""


# Backward-compatible name; prefer build_app_style() after QApplication.
APP_STYLE = ""
