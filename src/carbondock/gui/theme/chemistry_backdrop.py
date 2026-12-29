"""Subtle theme-aware chemical lattice backdrop widget for the Start Lobby."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPaintEvent, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from carbondock.gui.theme import get_palette, normalize_theme


def _hex_points(cx: float, cy: float, radius: float, rot_deg: float = 0.0) -> list[QPointF]:
    pts: list[QPointF] = []
    for i in range(6):
        ang = math.radians(60.0 * i + rot_deg)
        pts.append(QPointF(cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    return pts


class ChemistryBackdropWidget(QWidget):
    """Paints a low-contrast hexagonal molecular lattice and soft ambient gradient behind Lobby cards."""

    def __init__(self, parent: QWidget | None = None, *, object_name: str = "lobby_chemistry_backdrop") -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self._theme = "light"
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def _draw_ring(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        *,
        rot_deg: float = 0.0,
        aromatic: bool = False,
        nodes: bool = True,
    ) -> list[QPointF]:
        pts = _hex_points(cx, cy, radius, rot_deg=rot_deg)
        for i in range(6):
            painter.drawLine(pts[i], pts[(i + 1) % 6])
        if aromatic:
            painter.drawEllipse(QPointF(cx, cy), radius * 0.56, radius * 0.56)
        if nodes:
            for pt in pts:
                painter.drawEllipse(pt, 2.3, 2.3)
        return pts

    def _draw_cluster(
        self,
        painter: QPainter,
        origin_x: float,
        origin_y: float,
        radius: float,
        rot_deg: float,
    ) -> None:
        """Draw a fused bicyclic/tricyclic aromatic scaffold with subtle substituent bonds."""
        p0 = self._draw_ring(painter, origin_x, origin_y, radius, rot_deg=rot_deg, aromatic=True)
        # Adjacent fused ring along edge 0-1
        ang1 = math.radians(rot_deg + 30.0)
        d = radius * math.sqrt(3.0)
        c1x = origin_x + d * math.cos(ang1)
        c1y = origin_y + d * math.sin(ang1)
        p1 = self._draw_ring(painter, c1x, c1y, radius, rot_deg=rot_deg, aromatic=False)
        # Third fused ring off edge 1-2
        ang2 = math.radians(rot_deg + 90.0)
        c2x = origin_x + d * math.cos(ang2)
        c2y = origin_y + d * math.sin(ang2)
        self._draw_ring(painter, c2x, c2y, radius, rot_deg=rot_deg, aromatic=False)
        # Exocyclic bonds & nodes mimicking small-molecule pharmacophore scaffolds
        for pt, ext_deg, ext_len in (
            (p0[3], rot_deg + 180.0, radius * 0.72),
            (p1[5], rot_deg - 60.0, radius * 0.65),
            (p1[1], rot_deg + 60.0, radius * 0.58),
        ):
            ea = math.radians(ext_deg)
            end = QPointF(pt.x() + ext_len * math.cos(ea), pt.y() + ext_len * math.sin(ea))
            painter.drawLine(pt, end)
            painter.drawEllipse(end, 3.0, 3.0)

    def paintEvent(self, event: QPaintEvent) -> None:  # type: ignore[override]
        w = float(self.width())
        h = float(self.height())
        if w <= 0 or h <= 0:
            return

        p = get_palette(self._theme)
        is_dark = self._theme == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Base fill
        painter.fillRect(self.rect(), QColor(p["window_bg"]))

        # Soft dual ambient radial glow in Pine-Emerald & subtle Sky accent
        accent_main = QColor(p["primary"])
        accent_main.setAlpha(24 if is_dark else 16)
        grad1 = QRadialGradient(w * 0.14, h * 0.18, max(w, h) * 0.52)
        grad1.setColorAt(0.0, accent_main)
        grad1.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), QBrush(grad1))

        accent_sky = QColor(p["pocket_sky"])
        accent_sky.setAlpha(18 if is_dark else 11)
        grad2 = QRadialGradient(w * 0.88, h * 0.78, max(w, h) * 0.48)
        grad2.setColorAt(0.0, accent_sky)
        grad2.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), QBrush(grad2))

        # Faint background hex-grid pattern across the outer margins
        grid_col = QColor(p["primary"])
        grid_col.setAlpha(18 if is_dark else 13)
        painter.setPen(QPen(grid_col, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        step_r = 46.0
        dx = step_r * 1.5
        dy = step_r * math.sqrt(3.0)
        cols = int(w / dx) + 2
        rows = int(h / dy) + 2
        for c in range(-1, cols):
            for r in range(-1, rows):
                cx = c * dx
                cy = r * dy + (dy * 0.5 if c % 2 else 0.0)
                # Fade lattice near the center so foreground cards stay ultra-clean
                norm_x = abs((cx / max(1.0, w)) - 0.5) * 2.0
                norm_y = abs((cy / max(1.0, h)) - 0.5) * 2.0
                edge_weight = max(norm_x, norm_y)
                if edge_weight < 0.52:
                    continue
                self._draw_ring(painter, cx, cy, step_r * 0.88, rot_deg=0.0, aromatic=False, nodes=False)

        # Hero fused molecular scaffold silhouettes tucked gracefully at the edges/corners
        line_col = QColor(p["primary"])
        line_col.setAlpha(40 if is_dark else 26)
        node_fill = QColor(p["primary"])
        node_fill.setAlpha(30 if is_dark else 20)
        painter.setPen(QPen(line_col, 1.5))
        painter.setBrush(QBrush(node_fill))

        # Top-left & bottom-right scaffolds
        self._draw_cluster(painter, w * 0.03, h * 0.14, 42.0, -18.0)
        self._draw_cluster(painter, w * 0.94, h * 0.72, 46.0, 22.0)

        # Subtle floating single rings in top-right and bottom-left
        sky_line = QColor(p["pocket_sky"])
        sky_line.setAlpha(32 if is_dark else 22)
        painter.setPen(QPen(sky_line, 1.3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        self._draw_ring(painter, w * 0.93, h * 0.16, 36.0, rot_deg=15.0, aromatic=True, nodes=True)
        self._draw_ring(painter, w * 0.06, h * 0.82, 34.0, rot_deg=-12.0, aromatic=True, nodes=True)

        # Connecting subtle dotted pharmacophore edge in upper-right margin
        amber_col = QColor(p["ligand_amber"])
        amber_col.setAlpha(34 if is_dark else 26)
        painter.setPen(QPen(amber_col, 1.2, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(w * 0.93 - 36.0, h * 0.16), QPointF(w * 0.86, h * 0.06))
        painter.setBrush(QBrush(amber_col))
        painter.drawEllipse(QPointF(w * 0.86, h * 0.06), 3.0, 3.0)

        painter.end()
