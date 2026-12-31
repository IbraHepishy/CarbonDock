"""Theme-aware inline vector SVG icon library for CarbonDock (PySide6)."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QByteArray, QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

try:
    from PySide6.QtSvg import QSvgRenderer

    _HAS_QT_SVG = True
except Exception as exc:  # pragma: no cover - optional QtSvg fallback
    QSvgRenderer = None  # type: ignore[assignment]
    _HAS_QT_SVG = False
    logging.getLogger("carbondock.lifecycle").warning(
        "PySide6.QtSvg unavailable (%s); falling back to QPixmap SVG image plugin.", exc
    )

from carbondock.gui.theme import get_palette

# Brand logos retain their intrinsic colors and bypass monochrome palette tinting.
_KEEP_COLOR: frozenset[str] = frozenset(
    {"carbondock_icon.png", "carbondock_icon.ico", "pymol.svg"}
)


_SVG_PATHS: dict[str, str] = {
    "home": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "workflow": '<circle cx="5" cy="6" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M7.5 6h9M6.5 8l4.2 7.8M17.5 8l-4.2 7.8"/>',
    "vina": '<polygon points="12 2.5 20.2 7.25 20.2 16.75 12 21.5 3.8 16.75 3.8 7.25"/><circle cx="12" cy="12" r="3"/>',
    "ad4": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 10h16M4 14h16M10 4v16M14 4v16"/>',
    "ad4zn": '<polygon points="12 2.5 20 8.5 17 19.5 7 19.5 4 8.5"/><circle cx="12" cy="12" r="2.2"/><path d="M12 2.5v7.3M20 8.5l-5.9 2.4M4 8.5l5.9 2.4M7 19.5l3.6-5.7M17 19.5l-3.6-5.7"/>',
    "smina": '<polygon points="12 2 21 7 21 17 12 22 3 17 3 7"/><path d="M12 8v8M8.5 10l3.5-2 3.5 2M8.5 14l3.5 2 3.5-2"/>',
    "gnina": '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="12" r="2.5"/><circle cx="12" cy="6" r="1.8"/><circle cx="12" cy="18" r="1.8"/><path d="M8 6h2.2M8 18h2.2M13.6 7l2.5 3.5M13.6 17l2.5-3.5M7.5 7.5l8 3.6M7.5 16.5l8-3.6"/>',
    "results": '<path d="M4 20h16M7 16v-5M12 16V7M17 16v-8"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.66.2 1.15.79 1.51 1H21a2 2 0 1 1 0 4h-.09c-.72 0-1.31.4-1.51 1z"/>',
    "env": '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    "moon": '<path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79z"/>',
    "terminal": '<rect x="3" y="4" width="18" height="16" rx="2"/><polyline points="7 10 10 13 7 16"/><line x1="12" y1="16" x2="17" y2="16"/>',
    "info": '<circle cx="12" cy="12" r="9"/><line x1="12" y1="16" x2="12" y2="12"/><circle cx="12" cy="8.5" r="0.6" fill="currentColor"/>',
    "reset": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><polyline points="3 3 3 8 8 8"/>',
    "folder": '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    "play": '<polygon points="6 4 20 12 6 20 6 4"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "flask": '<path d="M10 2v6l-5.5 9.5A2 2 0 0 0 6.2 21h11.6a2 2 0 0 0 1.7-3.5L14 8V2"/><line x1="8.5" y1="2" x2="15.5" y2="2"/><path d="M7.5 15h9"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
    "export": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
    "refresh": '<path d="M21 12a9 9 0 0 1-15.4 6.4L3 16"/><path d="M3 12A9 9 0 0 1 18.4 5.6L21 8"/><polyline points="21 3 21 8 16 8"/><polyline points="3 21 3 16 8 16"/>',
    "grid": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="15" x2="21" y2="15"/><line x1="9" y1="3" x2="9" y2="21"/><line x1="15" y1="3" x2="15" y2="21"/>',
    "sparkles": '<path d="m12 3-1.9 5.8L4.3 10.7l5.8 1.9L12 18.4l1.9-5.8 5.8-1.9-5.8-1.9z"/>',
    "check": '<polyline points="20 6 9 17 4 12"/>',
    "alert": '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    "trash": '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    "search": '<circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.2" y2="16.2"/>',
    "chevron-down": '<polyline points="6 9 12 15 18 9"/>',
    "chevron-up": '<polyline points="18 15 12 9 6 15"/>',
    "chevron-left": '<polyline points="15 18 9 12 15 6"/>',
    "chevron-right": '<polyline points="9 18 15 12 9 6"/>',
    "layers": '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    "sliders": '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
    "clipboard": '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/>',
    "shield-check": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5"/>',
    "cpu": '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
    "activity": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "panel-left": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="3" x2="9" y2="21"/>',
    "protein": '<path d="M4 12c2-6 6-6 8 0s6 6 8 0"/><circle cx="6" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="18" cy="12" r="1.5"/>',
    "water": '<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>',
    "x": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "arrow-left": '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
    "arrow-right": '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    "folder-plus": '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><line x1="12" y1="11" x2="12" y2="17"/><line x1="9" y1="14" x2="15" y2="14"/>',
    "arrow-down-to-line": '<line x1="12" y1="3" x2="12" y2="15"/><polyline points="7 10 12 15 17 10"/><line x1="5" y1="20" x2="19" y2="20"/>',
    "puzzle": '<path d="M19.439 7.85c-.049.322.059.648.289.878l1.568 1.568c.47.47.706 1.087.706 1.704s-.235 1.233-.706 1.704l-1.611 1.611a.98.98 0 0 1-.837.276c-.47-.07-.802-.48-.968-.925a2.501 2.501 0 1 0-3.214 3.214c.446.166.855.497.925.968a.979.979 0 0 1-.276.837l-1.61 1.61a2.404 2.404 0 0 1-1.705.707 2.402 2.402 0 0 1-1.704-.706l-1.568-1.568a1.026 1.026 0 0 0-.877-.29c-.493.074-.84.504-1.02.968a2.5 2.5 0 1 1-3.237-3.237c.464-.18.894-.527.967-1.02a1.026 1.026 0 0 0-.289-.877l-1.568-1.568A2.402 2.402 0 0 1 1.998 12c0-.617.236-1.234.706-1.704L4.23 8.77c.24-.24.581-.353.917-.303.515.077.877.528 1.073 1.01a2.5 2.5 0 1 0 3.259-3.259c-.482-.196-.933-.558-1.01-1.073-.05-.336.062-.676.303-.917l1.525-1.525A2.402 2.402 0 0 1 12 1.998c.617 0 1.234.236 1.704.706l1.568 1.568c.23.23.556.338.877.29.493-.074.84-.504 1.02-.968a2.5 2.5 0 1 1 3.237 3.237c-.464.18-.894.527-.967 1.02Z"/>',
    "ribbon": '<path d="M3 16c3-9 6-9 9 0s6 9 9 0"/><path d="M3 11c3-6 6-6 9 0s6 6 9 0" opacity="0.65"/>',
    "surface": '<path d="M6.5 17.5C3.5 15 3 10.5 6 7.5c2.2-2.2 5.4-1.8 7.5-.7 2.4 1.2 5.8-.5 7.2 2.5 1.4 3 .2 7.2-3 8.6-2.5 1.1-4.8.2-6.8.6-1.6.3-3.1.2-4.4-1z"/>',
    "cube": '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>',
    "interactions": '<circle cx="5.5" cy="7" r="2.5"/><circle cx="18.5" cy="7" r="2.5"/><circle cx="12" cy="18" r="2.5"/><line x1="8" y1="7" x2="16" y2="7" stroke-dasharray="2 2.5"/><line x1="6.8" y1="9.2" x2="10.7" y2="15.8" stroke-dasharray="2 2.5"/><line x1="17.2" y1="9.2" x2="13.3" y2="15.8"/>',
    "hexagon-ref": '<polygon points="12 2.5 20.2 7.25 20.2 16.75 12 21.5 3.8 16.75 3.8 7.25"/><circle cx="12" cy="12" r="3" fill="currentColor"/>',
    "camera": '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
    "external-link": '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
    "dock-right": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/>',
    "dock-left": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="3" x2="9" y2="21"/>',
    "dock-bottom": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="15" x2="21" y2="15"/>',
    "external-window": '<rect x="3" y="5" width="14" height="14" rx="2"/><path d="M9 5V3h12v12h-2"/>',
    "pause": '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    "motion": '<path d="M21 12a9 9 0 1 1-9-9"/><circle cx="12" cy="12" r="2.5"/><path d="M16.5 3.5l1.5 2.5-2.5 1.5"/>',
    "panel-close": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="9" x2="15" y2="15"/><line x1="15" y1="9" x2="9" y2="15"/>',
    "zap": '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/>',
    "maximize": '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>',
    "minimize": '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>',
    "zoom-in": '<circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.2" y2="16.2"/><line x1="11" y1="8" x2="11" y2="14"/><line x1="8" y1="11" x2="14" y2="11"/>',
    "zoom-out": '<circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.2" y2="16.2"/><line x1="8" y1="11" x2="14" y2="11"/>',
    "copy": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
}


def _render_svg_bytes(svg_bytes: bytes, w: int, h: int, *, opacity: float = 1.0) -> QPixmap:
    """Render SVG bytes via QSvgRenderer, falling back to QPixmap.loadFromData('SVG')."""
    if _HAS_QT_SVG and QSvgRenderer is not None:
        renderer = QSvgRenderer(QByteArray(svg_bytes))
        if renderer.isValid():
            pm = QPixmap(w, h)
            pm.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if opacity < 1.0:
                painter.setOpacity(opacity)
            renderer.render(painter)
            painter.end()
            return pm
    raw_pm = QPixmap()
    if raw_pm.loadFromData(svg_bytes, b"SVG") and not raw_pm.isNull():
        scaled = raw_pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if opacity < 1.0:
            faded = QPixmap(scaled.size())
            faded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(faded)
            painter.setOpacity(opacity)
            painter.drawPixmap(0, 0, scaled)
            painter.end()
            return faded
        return scaled
    return QPixmap()


def svg_pixmap(name: str, color: str | None = None, size: int = 18, theme: str = "light") -> QPixmap:
    """Render an inline SVG icon into a crisp transparent QPixmap."""
    body = _SVG_PATHS.get(name)
    if not body:
        return QPixmap()
    stroke = color or get_palette(theme)["text"]
    svg_xml = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{stroke}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">'
        f"{body.replace('currentColor', stroke)}"
        f"</svg>"
    )
    dpr = 2
    pm = _render_svg_bytes(svg_xml.encode("utf-8"), size * dpr, size * dpr)
    if not pm.isNull():
        pm.setDevicePixelRatio(dpr)
    return pm


def svg_icon(name: str, color: str | None = None, size: int = 18, theme: str = "light") -> QIcon:
    """Return a theme-aware QIcon rendered from an inline minimalist SVG."""
    pm = svg_pixmap(name, color=color, size=size, theme=theme)
    if pm.isNull():
        return QIcon()
    return QIcon(pm)


class ThemedIconEngine(QIconEngine):
    """Palette-reactive QIconEngine for CarbonDock monochrome SVGs and brand assets.

    Dynamically samples QApplication's active QPalette at paint time so Light/Dark
    theme switches repaint every icon without recreating widgets. Brand assets listed
    in ``_KEEP_COLOR`` bypass tinting to preserve their official colors.
    """

    def __init__(
        self,
        name: str = "",
        *,
        asset_path: Path | None = None,
        color_role: QPalette.ColorRole | None = None,
    ) -> None:
        super().__init__()
        self._name = name
        self._asset_path = Path(asset_path) if asset_path is not None else None
        self._color_role = color_role

    def _keep_original_color(self) -> bool:
        if self._asset_path is not None and self._asset_path.name.lower() in _KEEP_COLOR:
            return True
        return self._name.lower() in _KEEP_COLOR

    def _resolve_color(self, mode: QIcon.Mode, state: QIcon.State) -> QColor:
        app = QApplication.instance()
        pal = app.palette() if isinstance(app, QApplication) else QPalette()
        if mode == QIcon.Mode.Selected or state == QIcon.State.On:
            color = QColor(pal.color(QPalette.ColorRole.HighlightedText))
        elif self._color_role is not None:
            color = QColor(pal.color(self._color_role))
        else:
            color = QColor(pal.color(QPalette.ColorRole.ButtonText))
        if mode == QIcon.Mode.Disabled:
            color.setAlphaF(0.40)
        return color

    def _render_asset_pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        if self._asset_path is None or not self._asset_path.is_file():
            return QPixmap()
        w = max(1, size.width())
        h = max(1, size.height())
        if self._asset_path.suffix.lower() == ".svg":
            raw_svg = self._asset_path.read_text(encoding="utf-8")
            if not self._keep_original_color():
                hex_col = self._resolve_color(mode, state).name()
                raw_svg = raw_svg.replace("currentColor", hex_col)
            return _render_svg_bytes(
                raw_svg.encode("utf-8"),
                w,
                h,
                opacity=0.40 if mode == QIcon.Mode.Disabled else 1.0,
            )
        src = QPixmap(str(self._asset_path))
        if src.isNull():
            return QPixmap()
        scaled = src.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if mode == QIcon.Mode.Disabled:
            faded = QPixmap(scaled.size())
            faded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(faded)
            painter.setOpacity(0.40)
            painter.drawPixmap(0, 0, scaled)
            painter.end()
            return faded
        return scaled

    def _render_svg_pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        body = _SVG_PATHS.get(self._name)
        if not body:
            return QPixmap()
        color = self._resolve_color(mode, state)
        stroke = color.name()
        svg_xml = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'fill="none" stroke="{stroke}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round">'
            f"{body.replace('currentColor', stroke)}"
            f"</svg>"
        )
        return _render_svg_bytes(
            svg_xml.encode("utf-8"),
            max(1, size.width()),
            max(1, size.height()),
            opacity=0.40 if mode == QIcon.Mode.Disabled else 1.0,
        )

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        if self._asset_path is not None:
            return self._render_asset_pixmap(size, mode, state)
        return self._render_svg_pixmap(size, mode, state)

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        if rect.isEmpty():
            return
        pm = self.pixmap(rect.size() * 2, mode, state)
        if pm.isNull():
            return
        pm.setDevicePixelRatio(2.0)
        painter.drawPixmap(rect, pm)

    def clone(self) -> QIconEngine:
        return ThemedIconEngine(
            self._name,
            asset_path=self._asset_path,
            color_role=self._color_role,
        )


def themed_icon(
    name: str,
    *,
    color_role: QPalette.ColorRole | None = None,
    asset_path: Path | None = None,
) -> QIcon:
    """Return a palette-reactive QIcon backed by ``ThemedIconEngine``."""
    return QIcon(ThemedIconEngine(name, asset_path=asset_path, color_role=color_role))
