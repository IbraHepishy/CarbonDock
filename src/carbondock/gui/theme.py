"""Unified Light & Dark theme palettes, QSS stylesheet builder, and app icon loader for CarbonDock."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QWidget


PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "window_bg": "#F1F5F9",
        "surface_bg": "#FFFFFF",
        "subtle_bg": "#F8FAFC",
        "header_bg": "#E2E8F0",
        "border": "#CBD5E1",
        "border_soft": "#E2E8F0",
        "text": "#0F172A",
        "muted": "#475569",
        "primary": "#0F766E",
        "primary_hover": "#0D9488",
        "primary_pressed": "#115E59",
        "primary_text": "#FFFFFF",
        "accent": "#D97706",
        "accent_bg": "#FEF3C7",
        "success": "#15803D",
        "success_bg": "#DCFCE7",
        "warning": "#B45309",
        "warning_bg": "#FEF3C7",
        "danger": "#B91C1C",
        "danger_hover": "#DC2626",
        "danger_bg": "#FEE2E2",
        "info": "#0369A1",
        "info_bg": "#E0F2FE",
        "hero_start": "#0F766E",
        "hero_end": "#134E4A",
        "hero_text": "#FFFFFF",
        "hero_muted": "#CCFBF1",
        "hero_pill_bg": "#115E59",
        "hero_pill_fg": "#FDE68A",
        "table_alt": "#F8FAFC",
        "selection_bg": "#CCFBF1",
        "selection_fg": "#0F172A",
        "scrollbar_thumb": "#CBD5E1",
        "scrollbar_hover": "#94A3B8",
    },
    "dark": {
        "window_bg": "#0F172A",
        "surface_bg": "#1E293B",
        "subtle_bg": "#172033",
        "header_bg": "#273549",
        "border": "#334155",
        "border_soft": "#283548",
        "text": "#F1F5F9",
        "muted": "#94A3B8",
        "primary": "#14B8A6",
        "primary_hover": "#2DD4BF",
        "primary_pressed": "#0D9488",
        "primary_text": "#042F2E",
        "accent": "#F59E0B",
        "accent_bg": "#451A03",
        "success": "#4ADE80",
        "success_bg": "#14532D",
        "warning": "#FBBF24",
        "warning_bg": "#451A03",
        "danger": "#F87171",
        "danger_hover": "#EF4444",
        "danger_bg": "#450A0A",
        "info": "#38BDF8",
        "info_bg": "#0C4A6E",
        "hero_start": "#0F766E",
        "hero_end": "#0B2E2B",
        "hero_text": "#F8FAFC",
        "hero_muted": "#99F6E4",
        "hero_pill_bg": "#134E4A",
        "hero_pill_fg": "#FCD34D",
        "table_alt": "#162032",
        "selection_bg": "#134E4A",
        "selection_fg": "#F0FDFA",
        "scrollbar_thumb": "#475569",
        "scrollbar_hover": "#64748B",
    },
}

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
    font-family: "Inter", "Segoe UI", "Ubuntu", "Helvetica Neue", sans-serif;
    font-size: 9.5pt;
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
    background-color: {p['surface_bg']};
    border: none;
    border-right: 1px solid {p['border']};
}}

QFrame[step_footer="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QPushButton[step_item="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 7px 10px;
    text-align: left;
    font-weight: 500;
    color: {p['text']};
}}

QPushButton[step_item="true"]:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['border_soft']};
}}

QPushButton[step_active="true"] {{
    background-color: {p['selection_bg']};
    border: 1px solid {p['primary']};
    border-radius: 7px;
    padding: 7px 10px;
    text-align: left;
    font-weight: 700;
    color: {p['selection_fg']};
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
    border-top: 1px solid {p['border']};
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
    color: #FFFFFF;
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_warn"] {{
    background-color: {p['warning']};
    color: #FFFFFF;
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_err"] {{
    background-color: {p['danger']};
    color: #FFFFFF;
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
"""


def repolish(widget: QWidget) -> None:
    """Refresh Qt widget styling after changing dynamic QSS properties."""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def apply_theme(target: QApplication | QWidget, theme_name: str | None) -> str:
    """Apply CarbonDock QPalette and QSS stylesheet to the QApplication (or target widget)."""
    resolved = normalize_theme(theme_name)
    pal = build_qpalette(resolved)
    qss = build_stylesheet(resolved)
    app = QApplication.instance()
    if isinstance(target, QApplication):
        target.setPalette(pal)
        target.setStyleSheet(qss)
    elif app is not None:
        app.setPalette(pal)
        app.setStyleSheet(qss)
    else:
        target.setPalette(pal)
        target.setStyleSheet(qss)
    return resolved
