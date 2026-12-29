"""Unified Light & Dark theme facade, stylesheet assembler, and QSS applicator for CarbonDock."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QWidget

from carbondock.gui.theme.qss_base import build_base_qss
from carbondock.gui.theme.qss_panels import build_panels_qss
from carbondock.gui.theme.qss_shell import build_shell_qss
from carbondock.gui.theme.tokens import (
    INTERACTION_COLORS,
    PALETTES,
    _data_asset_dir,
    _data_asset_url,
    app_ico_path,
    app_icon_path,
    build_qpalette,
    get_palette,
    load_app_icon,
    load_app_pixmap,
    normalize_theme,
    register_bundled_fonts,
)

__all__ = [
    "INTERACTION_COLORS",
    "PALETTES",
    "_data_asset_dir",
    "_data_asset_url",
    "app_ico_path",
    "app_icon_path",
    "apply_theme",
    "build_qpalette",
    "build_stylesheet",
    "get_palette",
    "load_app_icon",
    "load_app_pixmap",
    "normalize_theme",
    "register_bundled_fonts",
    "repolish",
]


def build_stylesheet(theme_name: str | None) -> str:
    """Generate the complete cross-platform PySide6 QSS stylesheet for light or dark mode."""
    resolved = normalize_theme(theme_name)
    p = PALETTES[resolved]
    ctx = {
        "resolved": resolved,
        "chevron_down": _data_asset_url(f"chevron_down_{resolved}.svg"),
        "chevron_up": _data_asset_url(f"chevron_up_{resolved}.svg"),
        "checkmark": _data_asset_url(f"checkmark_{resolved}.svg"),
    }
    return build_base_qss(p, ctx) + build_shell_qss(p, ctx) + build_panels_qss(p, ctx)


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
