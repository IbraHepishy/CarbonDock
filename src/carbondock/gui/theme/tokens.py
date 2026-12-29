"""Unified Light & Dark theme palettes, QSS stylesheet builder, and app icon loader for CarbonDock."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import QApplication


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
    return Path(__file__).resolve().parents[2] / "data"


def _data_asset_url(filename: str) -> str:
    """Return a QSS-safe forward-slash path for a packaged asset inside carbondock/data."""
    return (_data_asset_dir() / filename).resolve().as_posix()


def app_icon_path() -> Path:
    """Resolve the packaged CarbonDock icon PNG path (supports source tree & PyInstaller)."""
    return _data_asset_dir() / "carbondock_icon.png"


def app_ico_path() -> Path:
    """Resolve the packaged CarbonDock multi-size Windows ICO path."""
    return _data_asset_dir() / "carbondock_icon.ico"


def load_app_icon() -> QIcon:
    """Load the official CarbonDock application icon (multi-size .ico + .png)."""
    icon = QIcon()
    ico = app_ico_path()
    png = app_icon_path()
    if ico.is_file():
        icon.addFile(str(ico))
    if png.is_file():
        icon.addFile(str(png))
    return icon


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


