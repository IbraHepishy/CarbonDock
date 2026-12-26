"""Unified Light & Dark theme palettes, QSS stylesheet builder, and app icon loader for CarbonDock."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QWidget


PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "window_bg": "#F1F4F7",
        "surface_bg": "#FFFFFF",
        "subtle_bg": "#F7FAFD",
        "header_bg": "#E5E8EB",
        "surface_dim": "#D7DADD",
        "surface_bright": "#FFFFFF",
        "surface_container": "#EBEEF1",
        "surface_container_high": "#E5E8EB",
        "border": "#C9CFD6",
        "border_soft": "#E0E3E6",
        "outline": "#717880",
        "text": "#181C1E",
        "muted": "#474D54",
        "primary": "#167E73",
        "primary_hover": "#16736B",
        "primary_pressed": "#154D47",
        "primary_deep": "#154D47",
        "primary_tint": "#E6F4F2",
        "primary_text": "#FFFFFF",
        "accent": "#D97706",
        "accent_bg": "#FEF3C7",
        "ligand_amber": "#FAB017",
        "pocket_sky": "#3EAEDE",
        "success": "#15803D",
        "success_bg": "#DCFCE7",
        "on_success": "#14532D",
        "warning": "#D97706",
        "warning_bg": "#FEF3C7",
        "on_warning": "#78350F",
        "danger": "#BA1A1A",
        "danger_hover": "#93000A",
        "danger_bg": "#FFDAD6",
        "on_danger": "#93000A",
        "info": "#0369A1",
        "info_bg": "#E0F2FE",
        "on_info": "#0C4A6E",
        "process": "#154D47",
        "process_bg": "#E6F4F2",
        "viewport_bg": "#0F1419",
        "viewport_fg": "#E2E8F0",
        "viewport_elevated": "#181E24",
        "hero_start": "#167E73",
        "hero_end": "#154D47",
        "hero_text": "#FFFFFF",
        "hero_muted": "#E6F4F2",
        "hero_pill_bg": "#154D47",
        "hero_pill_fg": "#FAB017",
        "table_alt": "#F7FAFD",
        "selection_bg": "#E6F4F2",
        "selection_fg": "#154D47",
        "scrollbar_thumb": "#C9CFD6",
        "scrollbar_hover": "#717880",
    },
    "dark": {
        "window_bg": "#111315",
        "surface_bg": "#16191C",
        "subtle_bg": "#1C2024",
        "header_bg": "#24292E",
        "surface_dim": "#0C0E10",
        "surface_bright": "#24292E",
        "surface_container": "#1C2024",
        "surface_container_high": "#24292E",
        "border": "#2D3339",
        "border_soft": "#24292E",
        "outline": "#7D858E",
        "text": "#E4E7EA",
        "muted": "#A8B0B8",
        "primary": "#26B8A8",
        "primary_hover": "#3CCDC0",
        "primary_pressed": "#16736B",
        "primary_deep": "#154D47",
        "primary_tint": "#152826",
        "primary_text": "#042622",
        "accent": "#FAB017",
        "accent_bg": "#3B2606",
        "ligand_amber": "#FAB017",
        "pocket_sky": "#3EAEDE",
        "success": "#6EE7B7",
        "success_bg": "#102E1C",
        "on_success": "#6EE7B7",
        "warning": "#FAB017",
        "warning_bg": "#3B2606",
        "on_warning": "#FAB017",
        "danger": "#FFB4AB",
        "danger_hover": "#FFDAD6",
        "danger_bg": "#5C1216",
        "on_danger": "#FFDAD6",
        "info": "#3EAEDE",
        "info_bg": "#0F2936",
        "on_info": "#3EAEDE",
        "process": "#26B8A8",
        "process_bg": "#152826",
        "viewport_bg": "#0F1419",
        "viewport_fg": "#E2E8F0",
        "viewport_elevated": "#181E24",
        "hero_start": "#16736B",
        "hero_end": "#154D47",
        "hero_text": "#E4E7EA",
        "hero_muted": "#A7F3EB",
        "hero_pill_bg": "#152826",
        "hero_pill_fg": "#FAB017",
        "table_alt": "#14171A",
        "selection_bg": "#152826",
        "selection_fg": "#A7F3EB",
        "scrollbar_thumb": "#2E343B",
        "scrollbar_hover": "#7D858E",
    },
}

_FONT_FAMILIES_LOADED: list[str] = []
_FONTS_REGISTERED = False


def register_bundled_fonts() -> list[str]:
    """Load packaged IBM Plex Sans & Mono TTF fonts into QFontDatabase once."""
    global _FONTS_REGISTERED, _FONT_FAMILIES_LOADED
    if _FONTS_REGISTERED:
        return list(_FONT_FAMILIES_LOADED)
    if QApplication.instance() is None:
        return []
    fonts_dir = _data_asset_dir() / "fonts"
    loaded: list[str] = []
    if fonts_dir.is_dir():
        for ttf in sorted(fonts_dir.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(ttf))
            if font_id >= 0:
                loaded.extend(QFontDatabase.applicationFontFamilies(font_id))
    _FONT_FAMILIES_LOADED = list(dict.fromkeys(loaded))
    _FONTS_REGISTERED = True
    return list(_FONT_FAMILIES_LOADED)

INTERACTION_COLORS: dict[str, dict[str, str]] = {
    "light": {
        "hbond": "#0369A1",
        "hydrophobic": "#B45309",
        "pi_stack": "#6D28D9",
        "pi_cation": "#9333EA",
        "salt_bridge": "#B91C1C",
        "water_bridge": "#0E7490",
        "halogen": "#15803D",
        "metal": "#475569",
    },
    "dark": {
        "hbond": "#38BDF8",
        "hydrophobic": "#FBBF24",
        "pi_stack": "#A78BFA",
        "pi_cation": "#C084FC",
        "salt_bridge": "#F87171",
        "water_bridge": "#22D3EE",
        "halogen": "#4ADE80",
        "metal": "#CBD5E1",
    },
}


def normalize_theme(name: str | None) -> str:
    return "dark" if str(name or "").strip().lower() == "dark" else "light"


def get_palette(theme_name: str | None) -> dict[str, str]:
    return PALETTES[normalize_theme(theme_name)]


def _data_asset_dir() -> Path:
    """Resolve the packaged carbondock/data directory (supports source tree & PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "carbondock" / "data"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parents[1] / "data"


def _data_asset_url(filename: str) -> str:
    """Return a QSS-safe forward-slash path for a packaged asset inside carbondock/data."""
    return (_data_asset_dir() / filename).resolve().as_posix()


def app_icon_path() -> Path:
    """Resolve the packaged CarbonDock icon PNG path (supports source tree & PyInstaller)."""
    return _data_asset_dir() / "carbondock_icon.png"


def load_app_icon() -> QIcon:
    """Load the official CarbonDock application icon as a QIcon."""
    path = app_icon_path()
    if path.is_file():
        return QIcon(str(path))
    return QIcon()


def load_app_pixmap(size: int) -> QPixmap:
    """Load the official CarbonDock icon scaled smoothly to size x size."""
    path = app_icon_path()
    if not path.is_file():
        return QPixmap()
    pm = QPixmap(str(path))
    if pm.isNull():
        return pm
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def build_qpalette(theme_name: str | None) -> QPalette:
    """Build a matching QPalette so built-in Qt dialogs (e.g. QFileDialog) stay readable."""
    p = get_palette(theme_name)
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(p["window_bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(p["text"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(p["surface_bg"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(p["table_alt"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(p["surface_bg"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(p["text"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(p["text"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(p["surface_bg"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(p["text"]))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(p["primary_text"]))
    pal.setColor(QPalette.ColorRole.Link, QColor(p["info"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(p["selection_bg"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(p["selection_fg"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(p["muted"]))

    disabled_text = QColor(p["muted"])
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_text)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_text)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_text)
    return pal


def build_stylesheet(theme_name: str | None) -> str:
    """Generate the complete cross-platform PySide6 QSS stylesheet for light or dark mode."""
    resolved = normalize_theme(theme_name)
    p = PALETTES[resolved]
    chevron_down = _data_asset_url(f"chevron_down_{resolved}.svg")
    chevron_up = _data_asset_url(f"chevron_up_{resolved}.svg")
    checkmark = _data_asset_url(f"checkmark_{resolved}.svg")
    return f"""
QMainWindow, QDialog, QFileDialog, QMessageBox, QInputDialog {{
    background-color: {p['window_bg']};
    color: {p['text']};
}}

QTreeView, QListView, QTableView, QAbstractItemView {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    color: {p['text']};
    border: 1px solid {p['border']};
    selection-background-color: {p['selection_bg']};
    selection-color: {p['selection_fg']};
    outline: 0;
}}

QTreeView::item, QListView::item {{
    padding: 3px 6px;
    color: {p['text']};
}}

QTreeView::item:hover, QListView::item:hover {{
    background-color: {p['subtle_bg']};
}}

QTreeView::item:selected, QListView::item:selected {{
    background-color: {p['selection_bg']};
    color: {p['selection_fg']};
}}

QToolButton {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 4px;
}}

QToolButton:hover {{
    background-color: {p['header_bg']};
    border-color: {p['primary']};
}}

QToolButton:checked {{
    background-color: {p['selection_bg']};
    border-color: {p['primary']};
}}

QFileDialog QToolButton {{
    background-color: {"#CBD5E1" if resolved == "dark" else p['surface_bg']};
    border-color: {"#94A3B8" if resolved == "dark" else p['border']};
}}

QFileDialog QToolButton:hover {{
    background-color: {"#E2E8F0" if resolved == "dark" else p['header_bg']};
    border-color: {p['primary']};
}}

QFileDialog QToolButton:disabled {{
    background-color: {"#475569" if resolved == "dark" else p['subtle_bg']};
    border-color: {"#334155" if resolved == "dark" else p['border_soft']};
}}

QMenu {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    padding: 4px;
}}

QMenu::item {{
    padding: 5px 18px 5px 10px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {p['selection_bg']};
    color: {p['selection_fg']};
}}

QWidget {{
    color: {p['text']};
    font-family: "IBM Plex Sans", "Inter", "Segoe UI", "SF Pro Text", "Ubuntu", sans-serif;
    font-size: 9.5pt;
}}

QLabel[mono="true"], QLabel[role="mono"], QLineEdit[mono="true"], QTextEdit[mono="true"], QPlainTextEdit[mono="true"] {{
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
}}

QToolTip {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 4px 8px;
}}

/* Tabs */
QTabWidget::pane {{
    border: 1px solid {p['border']};
    border-radius: 6px;
    background-color: {p['window_bg']};
    top: -1px;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 2px;
    font-weight: 500;
}}

QTabBar::tab:hover:!selected {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
}}

QTabBar::tab:selected {{
    background-color: {p['surface_bg']};
    color: {p['primary']};
    border-color: {p['border']};
    border-bottom: 2px solid {p['primary']};
    font-weight: 600;
}}

QTabBar::tab:disabled {{
    color: {p['border']};
}}

/* Group Boxes */
QGroupBox {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 1px 8px;
    color: {p['primary']};
    background-color: {p['surface_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 4px;
}}

/* Labels */
QLabel {{
    background-color: transparent;
}}

QLabel[role="muted"] {{
    color: {p['muted']};
}}

QLabel[role="title"] {{
    font-size: 20pt;
    font-weight: 700;
    color: {p['hero_text']};
}}

QLabel[role="subtitle"] {{
    font-size: 10pt;
    color: {p['hero_muted']};
}}

QLabel[role="card_title"] {{
    font-size: 11.5pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="title_md"] {{
    font-size: 10pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="section_title"] {{
    font-size: 10pt;
    font-weight: 700;
    color: {p['primary']};
}}

QLabel[pill="version"] {{
    background-color: {p['hero_pill_bg']};
    color: {p['hero_pill_fg']};
    border: 1px solid {p['hero_muted']};
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QLabel[pill="ready"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

/* Hero & Cards */
QFrame[hero="true"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {p['hero_start']}, stop:1 {p['hero_end']});
    border-radius: 12px;
    border: 1px solid {p['primary']};
}}

QFrame[card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}

QFrame[card="true"]:hover {{
    border: 1px solid {p['primary']};
}}

QFrame[strip="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[preview="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

/* Buttons */
QPushButton {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 5px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['primary']};
}}

QPushButton:pressed {{
    background-color: {p['header_bg']};
}}

QPushButton:disabled {{
    background-color: {p['subtle_bg']};
    color: {p['muted']};
    border-color: {p['border_soft']};
}}

QPushButton[variant="primary"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border: 1px solid {p['primary']};
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {p['primary_hover']};
    border-color: {p['primary_hover']};
}}

QPushButton[variant="primary"]:pressed {{
    background-color: {p['primary_pressed']};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {p['border']};
    color: {p['muted']};
    border-color: {p['border']};
}}

QPushButton[variant="danger"] {{
    background-color: {p['surface_bg']};
    color: {p['danger']};
    border: 1px solid {p['danger']};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover {{
    background-color: {p['danger_bg']};
}}

QPushButton[variant="danger"]:disabled {{
    color: {p['muted']};
    border-color: {p['border_soft']};
    background-color: {p['subtle_bg']};
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    padding: 4px 8px;
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['border']};
}}

QPushButton[pill="ready"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border: 1px solid {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[pill="missing"] {{
    background-color: {p['warning_bg']};
    color: {p['warning']};
    border: 1px solid {p['warning']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[pill="missing"]:hover {{
    background-color: {p['accent_bg']};
    border-color: {p['accent']};
}}

QPushButton[pill="recent"] {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 12px;
    padding: 3px 10px;
    font-size: 8.5pt;
}}

QPushButton[pill="recent"]:hover {{
    background-color: {p['selection_bg']};
    color: {p['selection_fg']};
    border-color: {p['primary']};
}}

/* Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 4px 8px;
    selection-background-color: {p['primary']};
    selection-color: {p['primary_text']};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
    border-color: {p['primary']};
}}

QComboBox {{
    padding-right: 26px;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid {p['border_soft']};
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
    background-color: {p['subtle_bg']};
}}

QComboBox::drop-down:hover {{
    background-color: {p['header_bg']};
}}

QComboBox::down-arrow {{
    image: url("{chevron_down}");
    width: 12px;
    height: 12px;
}}

QSpinBox, QDoubleSpinBox {{
    padding-right: 22px;
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid {p['border_soft']};
    border-bottom: 1px solid {p['border_soft']};
    border-top-right-radius: 5px;
    background-color: {p['subtle_bg']};
}}

QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border-left: 1px solid {p['border_soft']};
    border-bottom-right-radius: 5px;
    background-color: {p['subtle_bg']};
}}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {p['header_bg']};
}}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{chevron_up}");
    width: 10px;
    height: 10px;
}}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{chevron_down}");
    width: 10px;
    height: 10px;
}}

QComboBox QAbstractItemView {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    selection-background-color: {p['selection_bg']};
    selection-color: {p['selection_fg']};
}}

/* Tables */
QTableWidget {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    color: {p['text']};
    gridline-color: {p['border_soft']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    selection-background-color: {p['selection_bg']};
    selection-color: {p['selection_fg']};
}}

QHeaderView::section {{
    background-color: {p['header_bg']};
    color: {p['text']};
    border: none;
    border-right: 1px solid {p['border']};
    border-bottom: 1px solid {p['border']};
    padding: 5px 8px;
    font-weight: 600;
}}

QTableCornerButton::section {{
    background-color: {p['header_bg']};
    border: none;
}}

/* Progress Bar */
QProgressBar {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    text-align: center;
    min-height: 18px;
}}

QProgressBar::chunk {{
    background-color: {p['primary']};
    border-radius: 5px;
}}

/* Dock Widget & Status Bar */
QDockWidget {{
    color: {p['text']};
    font-weight: 600;
}}

QDockWidget::title {{
    background-color: {p['header_bg']};
    padding: 6px 10px;
    border-bottom: 1px solid {p['border']};
}}

QStatusBar {{
    background-color: {p['surface_bg']};
    color: {p['muted']};
    border-top: 1px solid {p['border']};
}}

QSplitter::handle {{
    background-color: {p['border_soft']};
    width: 4px;
    height: 4px;
}}

QSplitter::handle:hover {{
    background-color: {p['primary']};
}}

/* Scroll Areas & Bars */
QScrollArea, QWidget#scroll_viewport, QWidget#scroll_body {{
    border: none;
    background-color: {p['window_bg']};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {p['scrollbar_thumb']};
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p['scrollbar_hover']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {p['scrollbar_thumb']};
    border-radius: 4px;
    min-width: 24px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {p['scrollbar_hover']};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QCheckBox, QRadioButton {{
    spacing: 8px;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1.5px solid {p['border']};
    background-color: {p['surface_bg']};
}}

QCheckBox::indicator:hover {{
    border-color: {p['primary']};
}}

QCheckBox::indicator:checked {{
    background-color: {p['primary']};
    border-color: {p['primary']};
    image: url("{checkmark}");
}}

QCheckBox::indicator:disabled {{
    background-color: {p['subtle_bg']};
    border-color: {p['border_soft']};
}}

/* 8-Step Guided Shell */
QFrame[top_header="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[stepper_rail="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[step_footer="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QPushButton[step_item="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-bottom: 2px solid transparent;
    border-radius: 5px;
    padding: 3px 8px;
    font-size: 8.3pt;
    font-weight: 500;
    color: {p['muted']};
}}

QPushButton[step_item="true"]:hover {{
    background-color: {p['surface_container']};
    color: {p['text']};
}}

QPushButton[step_active="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-bottom: 2.5px solid {p['primary']};
    border-radius: 5px;
    padding: 3px 9px;
    font-size: 8.3pt;
    font-weight: 600;
    color: {p['primary']};
}}

QLabel[role="step_chevron"] {{
    color: {p['outline']};
    font-size: 11pt;
    font-weight: 400;
    background-color: transparent;
    padding: 0px 1px;
}}

QLabel[role="step_num"] {{
    color: {p['muted']};
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 7.8pt;
    font-weight: 600;
    background-color: transparent;
}}

QLabel[step_dot="pending"] {{
    background-color: {p['border']};
    border-radius: 4px;
}}

QLabel[step_dot="done"] {{
    background-color: {p['success']};
    border-radius: 4px;
}}

QLabel[step_dot="warning"] {{
    background-color: {p['warning']};
    border-radius: 4px;
}}

QLabel[step_dot="error"] {{
    background-color: {p['danger']};
    border-radius: 4px;
}}

QLabel[step_dot="running"], QLabel[step_dot="active"] {{
    background-color: {p['primary']};
    border-radius: 4px;
}}

QLabel[dot="success"] {{
    background-color: {p['success']};
    border-radius: 4px;
}}

QLabel[role="header_divider"] {{
    color: {p['border']};
    padding: 0px 2px;
    font-weight: 400;
}}

QPushButton[header_btn="ghost"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[header_btn="ghost"]:hover {{
    background-color: {p['surface_container']};
    color: {p['text']};
}}

QPushButton[header_btn="bordered"] {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 4px 9px;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[header_btn="bordered"]:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['primary']};
}}

QFrame[pill_frame="engine_ready"] {{
    background-color: {p['surface_container']};
    border: none;
    border-radius: 10px;
}}

QLabel[pill="engine_ready"] {{
    color: {p['muted']};
    background-color: transparent;
    border: none;
    font-size: 8pt;
    font-weight: 500;
}}

QLabel[pill="pdb_chip"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: none;
    border-radius: 3px;
    padding: 2px 6px;
    font-size: 8pt;
    font-weight: 500;
}}

QFrame[step_settings="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[engine_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}

QFrame[engine_card_selected="true"] {{
    background-color: {p['surface_bg']};
    border: 2px solid {p['primary']};
    border-radius: 9px;
}}

QFrame[log_bar="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QFrame[log_drawer="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 2px solid {p['primary']};
}}

QFrame[log_toolbar="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[log_sources_bar="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QTextEdit#log_text_edit {{
    background-color: {p['viewport_bg']};
    color: {p['viewport_fg']};
    border: none;
    padding: 6px 12px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8.8pt;
    selection-background-color: {p['primary']};
    selection-color: {p['primary_text']};
}}

QLabel[pill="project"], QLabel[pill="info"] {{
    background-color: {p['info_bg']};
    color: {p['info']};
    border: 1px solid {p['info']};
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QLabel[pill="consensus"] {{
    background-color: {p['selection_bg']};
    color: {p['primary']};
    border: 1px solid {p['primary']};
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 8.5pt;
    font-weight: 700;
}}

QLabel[pill="ok"], QLabel[pill="high_conf"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border: 1px solid {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[pill="warn"], QPushButton[pill="warn"] {{
    background-color: {p['warning_bg']};
    color: {p['warning']};
    border: 1px solid {p['warning']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[pill="err"], QPushButton[pill="err"] {{
    background-color: {p['danger_bg']};
    color: {p['danger']};
    border: 1px solid {p['danger']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[pill="neutral"] {{
    background-color: {p['subtle_bg']};
    color: {p['muted']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[badge="step_num"] {{
    background-color: {p['header_bg']};
    color: {p['text']};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_active"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_done"] {{
    background-color: {p['success']};
    color: {"#042622" if resolved == "dark" else "#FFFFFF"};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_warn"] {{
    background-color: {p['warning']};
    color: {"#2B1B00" if resolved == "dark" else "#FFFFFF"};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_err"] {{
    background-color: {p['danger']};
    color: {"#690005" if resolved == "dark" else "#FFFFFF"};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QFrame[health_banner="true"] {{
    background-color: {p['warning_bg']};
    border: 1px solid {p['warning']};
    border-radius: 7px;
}}

QFrame[health_ok="true"] {{
    background-color: {p['success_bg']};
    border: 1px solid {p['success']};
    border-radius: 7px;
}}

QFrame[smiles_drawer="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['primary']};
    border-radius: 8px;
}}

QLabel[role="page_title"] {{
    font-size: 13pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="kpi_value"] {{
    font-size: 15pt;
    font-weight: 700;
    color: {p['text']};
}}

QCheckBox[role="engine_title"] {{
    font-size: 10.5pt;
    font-weight: 700;
}}

QLabel[role="health_icon"] {{
    font-weight: 800;
    font-size: 11pt;
}}

QLabel[role="kpi_label"] {{
    font-size: 8.2pt;
    font-weight: 600;
    color: {p['muted']};
}}

QLabel[status="ok"] {{
    color: {p['success']};
    font-weight: 600;
}}

QLabel[status="err"] {{
    color: {p['danger']};
    font-weight: 600;
}}

/* Pass 3 Precision Instrument Semantic Surfaces & Controls */
QFrame[surface="card"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[surface="subtle"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 8px;
}}

QFrame[surface="footer_strip"] {{
    background-color: {p['surface_container']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QFrame[inspector_header="true"] {{
    background-color: {p['surface_container']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[inspector_panel="true"] {{
    background-color: {p['window_bg']};
    border: none;
    border-left: 1px solid {p['border']};
}}

QFrame[inspector_3d_header="true"] {{
    background-color: {p['viewport_elevated']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QLabel[role="inspector_3d_title"] {{
    color: {p['viewport_fg']};
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[inspector_tab="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 3px 9px;
    font-size: 8.2pt;
    font-weight: 500;
}}

QPushButton[inspector_tab="true"]:hover {{
    color: {p['text']};
    background-color: {p['surface_container']};
}}

QPushButton[inspector_tab="true"]:checked {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    border: 1px solid {p['primary']};
    font-weight: 600;
}}

QPushButton[mode_segment="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 2px 11px;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[mode_segment="true"]:hover {{
    color: {p['text']};
    background-color: {p['surface_container_high']};
    border-radius: 6px;
}}

QPushButton[mode_segment="true"]:checked {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    border: 1px solid {p['primary']};
    border-radius: 6px;
    font-weight: 600;
}}

QPushButton[mode_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    text-align: left;
    padding: 0px;
}}

QPushButton[mode_card="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['subtle_bg']};
}}

QPushButton[mode_card="true"]:checked {{
    background-color: {p['primary_tint']};
    border: 2px solid {p['primary']};
    border-radius: 8px;
}}

QLabel[role="mode_card_title"] {{
    font-size: 10.5pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="mode_card_desc"] {{
    font-size: 8.8pt;
    color: {p['muted']};
}}

QLabel[pill="mode_tag"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: none;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 600;
}}

QLabel[pill="mode_tag_active"] {{
    background-color: {p['surface_bg']};
    color: {p['selection_fg']};
    border: none;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 600;
}}

QLabel[role="lobby_section_h1"] {{
    font-size: 12pt;
    font-weight: 600;
    color: {p['text']};
}}

QFrame[filter_group="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 5px;
}}

QPushButton[filter_chip="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 3px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[filter_chip="true"]:hover {{
    color: {p['text']};
}}

QPushButton[filter_chip="true"]:checked {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border_soft']};
}}

QTableWidget#lobby_recent_table {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    border: none;
    border-top: 1px solid {p['border']};
    gridline-color: {p['border_soft']};
    selection-background-color: {p['primary_tint']};
    selection-color: {p['text']};
}}

QTableWidget#lobby_recent_table::item {{
    padding: 6px 8px;
}}

QFrame[loading_banner="true"] {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
    border-radius: 6px;
}}

QFrame[tutorial_icon_box="true"] {{
    background-color: {p['primary_tint']};
    border: none;
    border-radius: 5px;
}}

QFrame[card_footer="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-top: 1px solid {p['border_soft']};
}}

QPushButton[log_chip="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px dashed {p['border']};
    border-radius: 11px;
    padding: 2px 9px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[log_chip="true"]:hover {{
    background-color: {p['surface_container_high']};
    color: {p['text']};
}}

QPushButton[log_chip="true"]:checked {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    font-weight: 600;
}}

QPushButton[log_chip_all="true"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border: 1px solid {p['primary']};
    border-radius: 11px;
    padding: 2px 10px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[log_chip_all="true"][all_active="false"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
}}

QPushButton[sev_chip="info"] {{
    background-color: {p['info_bg']};
    color: {p['on_info']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="process"] {{
    background-color: {p['process_bg']};
    color: {p['process']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="success"] {{
    background-color: {p['success_bg']};
    color: {p['on_success']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="warning"] {{
    background-color: {p['warning_bg']};
    color: {p['on_warning']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="error"] {{
    background-color: {p['danger_bg']};
    color: {p['on_danger']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip]:!checked {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid {p['border_soft']};
}}

QPushButton[bar_count="info"] {{
    background-color: {p['info_bg']};
    color: {p['on_info']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[bar_count="process"] {{
    background-color: {p['process_bg']};
    color: {p['process']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[bar_count="warn"] {{
    background-color: {p['warning_bg']};
    color: {p['on_warning']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[bar_count="err"] {{
    background-color: {p['danger_bg']};
    color: {p['on_danger']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QFrame[lobby_mode_bar="true"] {{
    background-color: {p['surface_container']};
    border: 1px solid {p['border']};
    border-radius: 16px;
}}

QFrame[header_mode_switch="true"] {{
    background-color: {p['surface_container']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QLabel[role="brand_title"] {{
    font-size: 11pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="lobby_title"] {{
    font-size: 16pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="rail_section"] {{
    font-size: 7.5pt;
    font-weight: 700;
    letter-spacing: 0.8px;
    color: {p['muted']};
}}

QLabel[role="step_title"] {{
    font-size: 9pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="step_sub"] {{
    font-size: 7.8pt;
    color: {p['muted']};
}}

QLabel[role="log_summary"] {{
    font-size: 8.5pt;
    color: {p['muted']};
}}

QPushButton[role="log_toggle"] {{
    font-size: 8.3pt;
    font-weight: 600;
    color: {p['primary']};
    padding: 2px 8px;
}}

QLabel[pill="source"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 7.8pt;
    font-weight: 600;
}}

/* Pass 3D — Basic Autopilot, Evidence Profile, SAR & Exports */
QFrame[basic_nav="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QLabel[step_circle="true"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border: none;
    border-radius: 11px;
    font-size: 8.5pt;
    font-weight: 700;
}}

QFrame[drop_zone="true"] {{
    background-color: {p['subtle_bg']};
    border: 1.5px dashed {p['border']};
    border-radius: 8px;
}}

QFrame[drop_zone="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['primary_tint']};
}}

QPushButton[drop_zone="true"] {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1.5px dashed {p['border']};
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 8.8pt;
    font-weight: 600;
}}

QPushButton[drop_zone="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
}}

QFrame[summary_row="true"] {{
    background-color: transparent;
    border: none;
    border-bottom: 1px solid {p['border_soft']};
}}

QLabel[role="summary_key"] {{
    color: {p['muted']};
    font-size: 8.6pt;
    font-weight: 500;
}}

QLabel[role="summary_val"] {{
    color: {p['text']};
    font-size: 8.8pt;
    font-weight: 600;
}}

QPushButton[preset_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    text-align: left;
    padding: 0px;
}}

QPushButton[preset_card="true"]:hover {{
    border: 1.5px solid {p['primary_hover']};
    background-color: {p['subtle_bg']};
}}

QPushButton[preset_card="true"]:checked {{
    background-color: {p['primary_tint']};
    border: 2px solid {p['primary']};
    border-radius: 8px;
}}

QLabel[role="preset_title"] {{
    font-size: 10pt;
    font-weight: 700;
    color: {p['text']};
    background-color: transparent;
}}

QLabel[role="preset_desc"] {{
    font-size: 8.4pt;
    color: {p['muted']};
    background-color: transparent;
}}

QLabel[role="stage_title"] {{
    font-size: 9.8pt;
    font-weight: 600;
    color: {p['text']};
}}

QFrame[evidence_card="consistent"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['success']};
    border-radius: 6px;
}}

QFrame[evidence_card="review"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['warning']};
    border-radius: 6px;
}}

QFrame[evidence_card="failed"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['danger']};
    border-radius: 6px;
}}

QFrame[evidence_card="not_available"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['muted']};
    border-radius: 6px;
}}

QFrame[evidence_card] QLabel {{
    border: none;
    background-color: transparent;
}}

QLabel[role="evidence_heading"] {{
    font-size: 10.5pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="dim_title"] {{
    font-size: 9.3pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="dim_summary"] {{
    font-size: 8.8pt;
    color: {p['text']};
}}

QLabel[role="dim_details"] {{
    font-size: 8.1pt;
    color: {p['muted']};
}}

QLabel[role="disclaimer"] {{
    font-size: 7.8pt;
    font-style: italic;
    color: {p['muted']};
}}

QFrame[artifact_row="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 7px;
}}

QFrame[artifact_row="true"]:hover {{
    border-color: {p['primary']};
}}

QFrame[artifact_row="selected"] {{
    background-color: {p['primary_tint']};
    border: 1.5px solid {p['primary']};
    border-radius: 7px;
}}

QFrame[artifact_row] QLabel {{
    border: none;
    background-color: transparent;
}}

QLabel[role="artifact_title"] {{
    font-size: 9.5pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="artifact_desc"] {{
    font-size: 8.3pt;
    color: {p['muted']};
}}

QLabel[role="dev_metric_lbl"] {{
    font-size: 8.3pt;
    font-weight: 500;
    color: {p['muted']};
}}

QLabel[role="dev_metric_val"] {{
    font-size: 8.6pt;
    font-weight: 700;
    color: {p['text']};
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
}}

QLabel[role="dev_metric_ok"] {{
    font-size: 8.5pt;
    font-weight: 700;
    color: {p['success']};
}}

QLabel[role="dev_metric_warn"] {{
    font-size: 8.5pt;
    font-weight: 700;
    color: {p['warning']};
}}

QTableWidget#sar_ifp_table {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    gridline-color: {p['border_soft']};
    font-size: 8.3pt;
}}

QTableWidget#sar_ifp_table::item {{
    padding: 3px 6px;
}}

QTextEdit#exports_methods_preview {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 8.8pt;
}}

QTextEdit#basic_plan_preview {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 8.2pt;
}}

/* Pass 3E — Zero-Inline-QSS Completion Tokens */
QPushButton[step_settings_toggle="true"] {{
    font-weight: 600;
    font-size: 9pt;
    text-align: left;
    padding: 3px 6px;
}}

QLabel[mol_canvas="dark"] {{
    background-color: #0F172A;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px;
}}

QLabel[mol_canvas="light"] {{
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 8px;
}}

/* GUI Tweaks — Lobby Backdrop, Mode Icon Badges, Header Tools & Icon-Only 3D Toolbar */
QScrollArea[lobby_scroll="true"],
QScrollArea[lobby_scroll="true"] > QWidget,
QScrollArea[lobby_scroll="true"] > QWidget > QWidget,
QWidget[lobby_transparent="true"] {{
    background-color: transparent;
    border: none;
}}

QFrame[mode_icon_box="active"] {{
    background-color: {p['primary']};
    border: 1px solid {p['primary']};
    border-radius: 8px;
}}

QFrame[mode_icon_box="inactive"] {{
    background-color: {p['surface_container']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[lobby_info_card="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 8px;
}}

QPushButton[header_tools="true"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 8.2pt;
    font-weight: 600;
}}

QPushButton[header_tools="true"]:hover {{
    background-color: {p['primary_tint']};
    border-color: {p['primary']};
    color: {p['selection_fg']};
}}

QPushButton[header_tools="true"]::menu-indicator {{
    image: none;
    width: 0px;
}}

QPushButton[viewer3d_icon="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 3px;
}}

QPushButton[viewer3d_icon="true"]:hover {{
    background-color: {p['surface_container']};
    border-color: {p['primary']};
}}

QPushButton[viewer3d_icon="true"]:checked {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
}}

QFrame[viewer3d_sep="true"] {{
    background-color: {p['border']};
    border: none;
    max-width: 1px;
    min-width: 1px;
}}

QListWidget#settings_sidebar {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 6px;
    outline: 0;
}}

QListWidget#settings_sidebar::item {{
    padding: 8px 10px;
    margin: 2px 0px;
    border-radius: 6px;
    color: {p['text']};
    font-weight: 500;
}}

QListWidget#settings_sidebar::item:hover:!selected {{
    background-color: {p['subtle_bg']};
}}

QListWidget#settings_sidebar::item:selected {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    font-weight: 600;
}}

/* Final UI Polish — Pose Chips, Inspector Controls, Results Cards & Stop Anim */
QPushButton[pose_chip="true"] {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 12px;
    padding: 2px 10px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 500;
}}

QPushButton[pose_chip="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['subtle_bg']};
}}

QPushButton[pose_chip="true"]:checked {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    border: 1.5px solid {p['primary']};
    font-weight: 600;
}}

QPushButton[inspector_ctrl="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px;
}}

QPushButton[inspector_ctrl="true"]:hover {{
    background-color: {p['surface_container_high']};
    border-color: {p['border']};
}}

QPushButton[inspector_ctrl="true"]::menu-indicator {{
    image: none;
    width: 0px;
}}

QPushButton[inspector_3d_ctrl="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px;
}}

QPushButton[inspector_3d_ctrl="true"]:hover {{
    background-color: #2A323A;
    border-color: #46505A;
}}

QPushButton[inspector_3d_ctrl="true"]::menu-indicator {{
    image: none;
    width: 0px;
}}

QFrame[results_card_hdr="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-bottom: 1px solid {p['border_soft']};
}}

QFrame[pose_chip_bar="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 7px;
}}

QFrame[inspector_restore_bar="true"] {{
    background-color: {p['surface_container']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QPushButton[anim_stop="true"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 7.6pt;
    font-weight: 600;
}}

QPushButton[anim_stop="true"]:hover {{
    color: {p['danger']};
    border-color: {p['danger']};
    background-color: {p['danger_bg']};
}}

/* Loading Overlay (non-blocking centered molecular spinner card) */
QFrame[loading_overlay="true"] {{
    background-color: {'rgba(15, 20, 25, 130)' if resolved == 'dark' else 'rgba(244, 247, 250, 175)'};
    border: none;
}}

QFrame[loading_overlay_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1.5px solid {p['primary']};
    border-radius: 12px;
}}

QLabel[role="loading_msg"] {{
    color: {p['text']};
    font-size: 10.5pt;
    font-weight: 700;
    background-color: transparent;
}}

QLabel[role="loading_detail"] {{
    color: {p['muted']};
    font-size: 8.5pt;
    background-color: transparent;
}}

/* Basic Autopilot Visual Enhancements */
QFrame[autopilot_banner="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}

QFrame[autopilot_icon_badge="ready"] {{
    background-color: {p['success_bg']};
    border: 1px solid {p['success']};
    border-radius: 8px;
}}

QFrame[autopilot_icon_badge="pending"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[autopilot_icon_badge="accent"] {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
    border-radius: 8px;
}}

QFrame[basic_mol_preview="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QLabel[pill="param_chip"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border_soft']};
    border-radius: 4px;
    padding: 1px 6px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 7.4pt;
    font-weight: 600;
}}

QLabel[pill="readiness_ok"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border: 1px solid {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 600;
}}

QLabel[pill="readiness_pending"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 500;
}}

QFrame[basic_stage_row="running"] {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
    border-radius: 6px;
}}

QFrame[basic_stage_row="idle"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
}}

QLabel[role="basic_meta_chip"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border_soft']};
    border-radius: 5px;
    padding: 2px 7px;
    font-size: 7.8pt;
    font-weight: 500;
}}
"""


def repolish(widget: QWidget) -> None:
    """Refresh Qt widget styling after changing dynamic QSS properties."""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def apply_theme(target: QApplication | QWidget, theme_name: str | None, *, force: bool = False) -> str:
    """Apply CarbonDock QPalette and QSS stylesheet to the QApplication (or target widget)."""
    resolved = normalize_theme(theme_name)
    register_bundled_fonts()
    app = QApplication.instance()
    active_target: QApplication | QWidget | None = (
        target if isinstance(target, QApplication) else (app if isinstance(app, QApplication) else None)
    )
    if (
        not force
        and active_target is not None
        and active_target.property("_carbondock_theme") == resolved
        and bool(active_target.styleSheet())
    ):
        return resolved
    pal = build_qpalette(resolved)
    qss = build_stylesheet(resolved)
    if active_target is not None:
        active_target.setPalette(pal)
        active_target.setStyleSheet(qss)
        active_target.setProperty("_carbondock_theme", resolved)
    else:
        target.setPalette(pal)
        target.setStyleSheet(qss)
        target.setProperty("_carbondock_theme", resolved)
    return resolved
