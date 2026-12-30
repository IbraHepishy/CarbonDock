"""Interactive, atom-linked 2D PLIP/ProLIF interaction diagram with drag-to-arrange, zoom/pan, and PNG/SVG export."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.plip_models import InteractionRecord, PLIPReport
from carbondock.core.models import LigandItem
from carbondock.gui.theme import INTERACTION_COLORS, get_palette, normalize_theme
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.viewers.diagram_2d_utils import (
    export_canvas_png,
    render_hidpi_ligand_with_coords,
)
from carbondock.gui.viewers.image_viewer_dialog import ImageViewerDialog, _safe_filename
from carbondock.gui.viewers.interaction_diagram_svg import (
    AtomAnchor,
    KIND_LABELS as _KIND_LABELS,
    build_hydrophobic_contour_arcs,
    build_interaction_svg,
    capsule_sdf as _capsule_sdf,
    compute_atom_guided_layout,
    inter_key as _inter_key,
    load_pose_rdkit_mol,
    place_hydrophobic_arc as _place_hydrophobic_arc,
    resolve_interaction_anchors,
    sample_ellipse_arc,
)

__all__ = [
    "InteractionDiagram2DWidget",
    "_capsule_sdf",
    "_place_hydrophobic_arc",
]


def _dedupe_interactions(report: PLIPReport | None, max_items: int = 12) -> list[InteractionRecord]:
    """Keep the closest interaction per (residue, chain, kind) for clean 2D layout."""
    if report is None:
        return []
    best: dict[tuple[str, str, str, str], InteractionRecord] = {}
    for inter in report.all_interactions():
        key = (inter.res_type, inter.res_nr, inter.res_chain, inter.kind)
        prev = best.get(key)
        if prev is None or inter.distance < prev.distance:
            best[key] = inter
    ordered = sorted(best.values(), key=lambda i: (i.kind != "hbond", i.distance))
    return ordered[: max(1, max_items)]


def _kind_pen_style(kind: str) -> Qt.PenStyle:
    if kind in ("hbond", "water_bridge"):
        return Qt.PenStyle.DashLine
    if kind == "hydrophobic":
        return Qt.PenStyle.DotLine
    return Qt.PenStyle.DashDotLine


def _tinted(hex_col: str, alpha: int) -> QColor:
    c = QColor(hex_col)
    c.setAlpha(alpha)
    return c


class _InteractionLegendStrip(QWidget):
    """Compact custom-painted vector swatch legend for the live 2D interaction footer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inter_2d_legend_strip")
        self._theme = "light"
        self._kinds: list[str] = ["hbond", "hydrophobic", "halogen"]
        self.setMinimumHeight(20)
        self.setMinimumWidth(140)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def set_kinds(self, kinds: list[str]) -> None:
        uniq = list(dict.fromkeys(kinds))
        self._kinds = uniq[:4] if uniq else ["hbond", "hydrophobic", "halogen"]
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        font = QFont("IBM Plex Sans")
        font.setPixelSize(9)
        font.setBold(False)
        painter.setFont(font)

        short = {
            "hbond": "H-Bond",
            "hydrophobic": "Hyd. Pocket",
            "water_bridge": "H₂O",
            "salt_bridge": "Salt",
            "pi_stack": "π-Stack",
            "pi_cation": "Cat-π",
            "halogen": "Halogen",
            "metal": "Metal",
        }
        x = 2.0
        cy = self.height() * 0.5
        max_w = float(self.width()) - 4.0
        for kind in self._kinds:
            lbl = short.get(kind, kind)
            item_w = 24.0 + len(lbl) * 5.8 + 8.0
            if x + item_w > max_w and x > 4.0:
                break
            col = QColor(ic.get(kind, p["primary"]))
            if kind == "hydrophobic":
                arc_path = QPainterPath()
                arc_path.moveTo(x + 1, cy + 3)
                arc_path.quadTo(x + 9, cy - 5.5, x + 17, cy + 3)
                cushion = QColor(col)
                cushion.setAlpha(48)
                p_cush = QPen(cushion, 5.5)
                p_cush.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(p_cush)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(arc_path)
                p_line = QPen(col, 1.5)
                p_line.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(p_line)
                painter.drawPath(arc_path)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(col)
                painter.drawEllipse(QPointF(x + 9, cy - 1.2), 1.9, 1.9)
            elif kind == "hbond":
                painter.setPen(QPen(col, 1.6, Qt.PenStyle.DashLine))
                painter.drawLine(QPointF(x, cy), QPointF(x + 12, cy))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(col)
                painter.drawPolygon(QPolygonF([QPointF(x + 16, cy), QPointF(x + 11, cy - 3), QPointF(x + 11, cy + 3)]))
            else:
                painter.setPen(QPen(col, 1.6, Qt.PenStyle.DashDotLine))
                painter.drawLine(QPointF(x, cy), QPointF(x + 13, cy))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(col)
                painter.drawEllipse(QPointF(x + 14, cy), 2.1, 2.1)
            painter.setPen(QColor(p["muted"]))
            painter.drawText(QRectF(x + 19, 0, len(lbl) * 6.5 + 8, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, lbl)
            x += item_w
        painter.end()


def _draw_arrowhead(painter: QPainter, x1: float, y1: float, x2: float, y2: float, col: QColor, size: float = 5.5) -> None:
    dx, dy = x2 - x1, y2 - y1
    d = max(1e-4, math.hypot(dx, dy))
    ux, uy = dx / d, dy / d
    px, py = -uy, ux
    bx, by = x2 - ux * size, y2 - uy * size
    tri = QPolygonF(
        [
            QPointF(x2, y2),
            QPointF(bx + px * (size * 0.52), by + py * (size * 0.52)),
            QPointF(bx - px * (size * 0.52), by - py * (size * 0.52)),
        ]
    )
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(col)
    painter.drawPolygon(tri)


def _separate_badges(badges: list[list[float]], min_w: float = 38.0, min_h: float = 16.0) -> None:
    n = len(badges)
    for _ in range(14):
        moved = False
        for i in range(n):
            for j in range(i + 1, n):
                dx, dy = badges[j][0] - badges[i][0], badges[j][1] - badges[i][1]
                ox, oy = min_w - abs(dx), min_h - abs(dy)
                if ox > 0.0 and oy > 0.0:
                    moved = True
                    if oy <= ox:
                        s = 1.0 if dy >= 0 else -1.0
                        badges[i][1] -= s * oy * 0.55
                        badges[j][1] += s * oy * 0.55
                    else:
                        s = 1.0 if dx >= 0 else -1.0
                        badges[i][0] -= s * ox * 0.55
                        badges[j][0] += s * ox * 0.55
        if not moved:
            break


class _InteractionCanvas(QWidget):
    """Organic atom-linked QPainter 2D interaction canvas with drag-to-arrange & zoom/pan."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._anchors: dict[str, AtomAnchor] = {}
        self._ligand_label = "Ligand"
        self._ligand_pm: QPixmap | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, InteractionRecord]] = []
        self._custom_offsets: dict[str, tuple[float, float]] = {}
        self._last_positions: dict[str, tuple[float, float]] = {}
        self._show_distances = True
        self._show_hydrophobic = True
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._drag_key: str | None = None
        self._drag_inter: InteractionRecord | None = None
        self._drag_start_pos = QPointF()
        self._drag_start_offset = (0.0, 0.0)
        self._panning = False
        self._pan_start_pos = QPointF()
        self._pan_start_val = QPointF()
        self._drag_moved = False
        self.setMinimumHeight(180)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def set_show_distances(self, show: bool) -> None:
        self._show_distances = bool(show)
        self.update()

    def set_show_hydrophobic(self, show: bool) -> None:
        self._show_hydrophobic = bool(show)
        self.update()

    def set_zoom(self, factor: float) -> None:
        self._zoom = max(0.6, min(2.4, float(factor)))
        self.update()

    def adjust_zoom(self, delta: float) -> None:
        self.set_zoom(self._zoom + delta)

    def reset_layout(self) -> None:
        self._custom_offsets.clear()
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.update()

    def visible_interactions(self) -> list[InteractionRecord]:
        if self._show_hydrophobic:
            return list(self._interactions)
        return [i for i in self._interactions if i.kind != "hydrophobic"]

    def set_data(
        self,
        interactions: list[InteractionRecord],
        *,
        ligand_label: str = "Ligand",
        ligand_pm: QPixmap | None = None,
        anchors: dict[str, AtomAnchor] | None = None,
    ) -> None:
        self._interactions = list(interactions)
        self._anchors = dict(anchors or {})
        self._ligand_label = ligand_label or "Ligand"
        self._ligand_pm = ligand_pm
        valid = {_inter_key(i) for i in self._interactions}
        self._custom_offsets = {k: v for k, v in self._custom_offsets.items() if k in valid}
        self.update()

    def _ligand_rect(self, w: float, h: float) -> QRectF:
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(192.0, w * 0.40)
            lh = min(124.0, h * 0.47)
            dpr = max(1.0, float(self._ligand_pm.devicePixelRatio()))
            pw = self._ligand_pm.width() / dpr
            ph = self._ligand_pm.height() / dpr
            scale = min(lw / max(1.0, pw), lh / max(1.0, ph))
            dw, dh = pw * scale, ph * scale
            return QRectF(-dw * 0.5, -dh * 0.5, dw, dh)
        return QRectF(-56.0, -24.0, 112.0, 48.0)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        is_dark = self._theme == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor(p["surface_bg"]))
        self._hit_boxes = []
        self._last_positions = {}

        w = max(260.0, float(self.width()))
        h = max(180.0, float(self.height()))
        cx, cy = w * 0.5, h * 0.5
        items = self.visible_interactions()

        if not items and (self._ligand_pm is None or self._ligand_pm.isNull()):
            painter.setPen(QColor(p["muted"]))
            painter.drawText(
                self.rect().adjusted(16, 16, -16, -16),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Run PLIP / ProLIF on a docked pose to render 2D interaction diagrams.",
            )
            painter.end()
            return

        painter.save()
        painter.translate(cx + self._pan.x(), cy + self._pan.y())
        painter.scale(self._zoom, self._zoom)

        lig_rect = self._ligand_rect(w, h)
        wall_rx = lig_rect.width() * 0.54 + 12.0
        wall_ry = lig_rect.height() * 0.56 + 12.0
        # Ultra-faint cavity halo
        halo_fill = QColor(p["primary"])
        halo_fill.setAlpha(8 if is_dark else 5)
        halo_bd = QColor(p["border"])
        halo_bd.setAlpha(65)
        painter.setPen(QPen(halo_bd, 0.85, Qt.PenStyle.DashLine))
        painter.setBrush(halo_fill)
        painter.drawEllipse(QPointF(0.0, 0.0), wall_rx, wall_ry)

        if not items:
            self._draw_ligand_art(painter, lig_rect, p)
            painter.restore()
            painter.setPen(QColor(p["muted"]))
            painter.drawText(
                self.rect().adjusted(12, 12, -12, -10),
                Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                "Run PLIP / ProLIF on this pose to overlay interactions.",
            )
            painter.end()
            return

        pill_w, pill_h = 108.0, 31.0
        rx = max(134.0, min(w * 0.39, 198.0))
        ry = max(86.0, min(h * 0.40, 126.0))
        excl = (
            lig_rect.left() - 8.0,
            lig_rect.top() - 8.0,
            lig_rect.right() + 8.0,
            lig_rect.bottom() + 8.0,
        )
        centers = compute_atom_guided_layout(
            items,
            self._anchors,
            rx=rx,
            ry=ry,
            pill_w=pill_w,
            pill_h=pill_h,
            half_w=max(w * 0.5, rx + 64.0),
            half_h=max(h * 0.5, ry + 34.0),
            excl=excl,
            custom_offsets=self._custom_offsets,
            margin=8.0,
        )

        # 0. Smooth hydrophobic pocket contour ribbons along the cavity wall
        hy_col_hex = ic.get("hydrophobic", p["warning"])
        hy_col = QColor(hy_col_hex)
        for a0, a1, _members in build_hydrophobic_contour_arcs(items, centers, cx=0.0, cy=0.0, max_gap_rad=1.08):
            pts = sample_ellipse_arc(0.0, 0.0, wall_rx, wall_ry, a0, a1, step_rad=0.07)
            c_path = QPainterPath()
            c_path.moveTo(pts[0][0], pts[0][1])
            for qx, qy in pts[1:]:
                c_path.lineTo(qx, qy)
            cush_pen = QPen(_tinted(hy_col_hex, 54 if is_dark else 34), 7.5)
            cush_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            cush_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(cush_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(c_path)
            wall_pen = QPen(_tinted(hy_col_hex, 220), 1.8)
            wall_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            wall_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(wall_pen)
            painter.drawPath(c_path)

        # 1. Atom halos underneath RDKit bonds/letters
        has_pm = self._ligand_pm is not None and not self._ligand_pm.isNull()
        halo_map: dict[int, tuple[float, float, str, bool]] = {}
        for inter in items:
            anc = self._anchors.get(_inter_key(inter))
            if anc is None or anc.atom_idx is None or not has_pm:
                continue
            ax = lig_rect.left() + anc.xy_norm[0] * lig_rect.width()
            ay = lig_rect.top() + anc.xy_norm[1] * lig_rect.height()
            is_dir = inter.kind != "hydrophobic"
            prev = halo_map.get(anc.atom_idx)
            if prev is None or (is_dir and not prev[3]):
                halo_map[anc.atom_idx] = (ax, ay, ic.get(inter.kind, p["primary"]), is_dir)
        for ax, ay, col_hex, is_dir in halo_map.values():
            if is_dir:
                painter.setBrush(_tinted(col_hex, 58 if is_dark else 40))
                painter.setPen(QPen(_tinted(col_hex, 195), 1.1))
                painter.drawEllipse(QPointF(ax, ay), 7.2, 7.2)
            else:
                painter.setBrush(_tinted(col_hex, 58 if is_dark else 42))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(ax, ay), 3.6, 3.6)

        # 2. Central ligand depiction
        self._draw_ligand_art(painter, lig_rect, p)

        # 3. Connectors + hydrophobic spoked arcs
        f_top = QFont("IBM Plex Mono")
        f_top.setPixelSize(10)
        f_top.setBold(True)
        f_sub = QFont("IBM Plex Sans")
        f_sub.setPixelSize(8)
        f_dist = QFont("IBM Plex Mono")
        f_dist.setPixelSize(8)
        f_dist.setBold(True)

        dist_badges: list[list[float]] = []
        dist_meta: list[tuple[str, str]] = []
        for inter, (px, py) in zip(items, centers):
            key = _inter_key(inter)
            self._last_positions[key] = (px, py)
            col_hex = ic.get(inter.kind, p["primary"])
            col = QColor(col_hex)
            resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
            is_sel = (inter.res_chain, resi_int) == self._selected
            anc = self._anchors.get(key)
            if anc is not None and has_pm:
                ax = lig_rect.left() + anc.xy_norm[0] * lig_rect.width()
                ay = lig_rect.top() + anc.xy_norm[1] * lig_rect.height()
            else:
                ang_fb = math.atan2(py, px)
                ax, ay = math.cos(ang_fb) * 48.0, math.sin(ang_fb) * 32.0

            dx_a, dy_a = ax - px, ay - py
            d_a = max(1e-4, math.hypot(dx_a, dy_a))
            ux, uy = dx_a / d_a, dy_a / d_a

            if inter.kind == "hydrophobic":
                theta = math.atan2(py, px)
                wx, wy = math.cos(theta) * wall_rx, math.sin(theta) * wall_ry
                tdx, tdy = wx - px, wy - py
                td = max(1e-4, math.hypot(tdx, tdy))
                tux, tuy = tdx / td, tdy / td
                t_edge = min(47.0 / max(abs(tux), 1e-4), 14.0 / max(abs(tuy), 1e-4))
                if td > t_edge + 2.5:
                    t_pen = QPen(_tinted(col_hex, 145), 1.0, Qt.PenStyle.DotLine)
                    t_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(t_pen)
                    painter.drawLine(QPointF(px + tux * t_edge, py + tuy * t_edge), QPointF(wx, wy))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(hy_col)
                painter.drawEllipse(QPointF(wx, wy), 2.6, 2.6)
                continue

            start = QPointF(ax - ux * 8.5, ay - uy * 8.5)
            t_pill = min((pill_w * 0.5 + 2.0) / max(abs(ux), 1e-4), (pill_h * 0.5 + 2.0) / max(abs(uy), 1e-4))
            end = QPointF(px + ux * t_pill, py + uy * t_pill)
            ctrl = QPointF((start.x() + end.x()) * 0.5 - uy * 6.0, (start.y() + end.y()) * 0.5 + ux * 6.0)
            curve = QPainterPath()
            curve.moveTo(start)
            curve.quadTo(ctrl, end)
            pen = QPen(col, 2.0 if is_sel else 1.5, _kind_pen_style(inter.kind))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(curve)

            if inter.kind == "hbond":
                if bool(inter.extra.get("protisdon", False)):
                    _draw_arrowhead(painter, ctrl.x(), ctrl.y(), start.x(), start.y(), col)
                    painter.drawEllipse(end, 2.2, 2.2)
                else:
                    _draw_arrowhead(painter, ctrl.x(), ctrl.y(), end.x(), end.y(), col)
                    painter.drawEllipse(start, 2.2, 2.2)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(col)
                painter.drawEllipse(start, 2.2, 2.2)
                painter.drawEllipse(end, 2.2, 2.2)

            if self._show_distances and inter.distance > 0:
                mid_pt = curve.pointAtPercent(0.52)
                dist_badges.append([mid_pt.x(), mid_pt.y()])
                dist_meta.append((col_hex, f"{inter.distance:.1f} Å"))

        _separate_badges(dist_badges)
        for (mx, my), (col_hex, txt) in zip(dist_badges, dist_meta):
            d_rect = QRectF(mx - 17, my - 6.5, 34, 13)
            halo_bg = QColor(p["surface_bg"])
            halo_bg.setAlpha(240)
            painter.setBrush(halo_bg)
            painter.setPen(QPen(_tinted(col_hex, 130), 0.7))
            painter.drawRoundedRect(d_rect, 6.5, 6.5)
            painter.setFont(f_dist)
            painter.setPen(QColor(col_hex))
            painter.drawText(d_rect, Qt.AlignmentFlag.AlignCenter, txt)

        # 4. Residue pills with linked ligand atom type
        for inter, (px, py) in zip(items, centers):
            key = _inter_key(inter)
            col_hex = ic.get(inter.kind, p["primary"])
            col = QColor(col_hex)
            resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
            is_sel = (inter.res_chain, resi_int) == self._selected
            is_custom = key in self._custom_offsets
            anc = self._anchors.get(key)
            atom_tag = anc.atom_label if (anc is not None and anc.atom_label) else ""

            if inter.kind == "hydrophobic":
                sub_parts = []
                if atom_tag:
                    sub_parts.append(atom_tag)
                if self._show_distances and inter.distance > 0:
                    sub_parts.append(f"{inter.distance:.1f} Å")
                lbl_rect = QRectF(px - 46, py - 13, 92, 26)
                painter.setPen(QPen(_tinted(col_hex, 175), 1.8 if is_sel else (1.4 if is_custom else 0.95)))
                painter.setBrush(_tinted(col_hex, 30 if is_dark else 16))
                painter.drawRoundedRect(lbl_rect, 13.0, 13.0)
                painter.setFont(f_top)
                painter.setPen(QColor(p["text"] if not is_sel else col_hex))
                painter.drawText(
                    QRectF(lbl_rect.left(), lbl_rect.top() + 1, lbl_rect.width(), 14),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{inter.res_type}{inter.res_nr} ({inter.res_chain})",
                )
                painter.setFont(f_sub)
                painter.setPen(col)
                painter.drawText(
                    QRectF(lbl_rect.left(), lbl_rect.top() + 13, lbl_rect.width(), 11),
                    Qt.AlignmentFlag.AlignCenter,
                    " · ".join(sub_parts) or "Hydrophobic",
                )
                sx0 = cx + self._pan.x() + (lbl_rect.left() - 8) * self._zoom
                sy0 = cy + self._pan.y() + (lbl_rect.top() - 8) * self._zoom
                self._hit_boxes.append(
                    (QRectF(sx0, sy0, (lbl_rect.width() + 16) * self._zoom, (lbl_rect.height() + 16) * self._zoom), inter)
                )
                continue

            rect = QRectF(px - pill_w * 0.5, py - pill_h * 0.5, pill_w, pill_h)
            fill = _tinted(col_hex, 42 if is_dark else 24)
            painter.setPen(QPen(col, 2.1 if is_sel else (1.6 if is_custom else 1.15)))
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(rect.left() + 10, rect.center().y()), 3.0, 3.0)

            kind_lbl = _KIND_LABELS.get(inter.kind, inter.kind)
            sub_txt = f"{kind_lbl} · {atom_tag}" if atom_tag else kind_lbl
            painter.setFont(f_top)
            painter.setPen(QColor(p["text"]))
            painter.drawText(
                QRectF(rect.left() + 16, rect.top() + 2, rect.width() - 22, 14),
                Qt.AlignmentFlag.AlignCenter,
                f"{inter.res_type}{inter.res_nr} ({inter.res_chain})",
            )
            painter.setFont(f_sub)
            painter.setPen(col)
            painter.drawText(
                QRectF(rect.left() + 16, rect.top() + 15, rect.width() - 22, 12),
                Qt.AlignmentFlag.AlignCenter,
                sub_txt,
            )
            sx0 = cx + self._pan.x() + rect.left() * self._zoom
            sy0 = cy + self._pan.y() + rect.top() * self._zoom
            self._hit_boxes.append((QRectF(sx0, sy0, rect.width() * self._zoom, rect.height() * self._zoom), inter))

        painter.restore()
        painter.end()

    def _draw_ligand_art(self, painter: QPainter, lig_rect: QRectF, p: dict[str, str]) -> None:
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            painter.drawPixmap(lig_rect, self._ligand_pm, QRectF(self._ligand_pm.rect()))
        else:
            pill_r = QRectF(-52, -16, 104, 32)
            painter.setPen(QPen(QColor(p["primary"]), 1.3))
            painter.setBrush(QColor(p["primary_tint"]))
            painter.drawRoundedRect(pill_r, 16, 16)
            f_c = QFont("IBM Plex Mono")
            f_c.setPixelSize(11)
            f_c.setBold(True)
            painter.setFont(f_c)
            painter.setPen(QColor(p["selection_fg"]))
            painter.drawText(pill_r, Qt.AlignmentFlag.AlignCenter, self._ligand_label[:14])

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            self._drag_moved = False
            for rect, inter in reversed(self._hit_boxes):
                if rect.contains(pos):
                    key = _inter_key(inter)
                    self._drag_key = key
                    self._drag_inter = inter
                    self._drag_start_pos = pos
                    self._drag_start_offset = self._custom_offsets.get(
                        key, self._last_positions.get(key, (0.0, 0.0))
                    )
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    return
            self._panning = True
            self._pan_start_pos = pos
            self._pan_start_val = QPointF(self._pan)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        pos = event.position()
        if self._drag_key is not None:
            delta = pos - self._drag_start_pos
            if delta.manhattanLength() >= 4.0:
                self._drag_moved = True
                self._custom_offsets[self._drag_key] = (
                    self._drag_start_offset[0] + delta.x() / self._zoom,
                    self._drag_start_offset[1] + delta.y() / self._zoom,
                )
                self.update()
            return
        if self._panning:
            delta = pos - self._pan_start_pos
            if delta.manhattanLength() >= 3.0:
                self._drag_moved = True
            self._pan = self._pan_start_val + delta
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            if self._drag_key is not None:
                inter, moved = self._drag_inter, self._drag_moved
                self._drag_key = None
                self._drag_inter = None
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                if not moved and inter is not None:
                    resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
                    self._selected = (inter.res_chain, resi_int)
                    self.update()
                    self.residue_clicked.emit(inter.res_chain, resi_int, inter.res_type)
                return
            if self._panning:
                self._panning = False
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, _event: QMouseEvent) -> None:  # type: ignore[override]
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        self.adjust_zoom(0.12 if event.angleDelta().y() > 0 else -0.12)
        event.accept()


class InteractionDiagram2DWidget(QFrame):
    """Interactive atom-linked 2D PLIP/ProLIF interaction diagram widget with drag/zoom/pan & PNG/SVG export."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_interaction_diagram")
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._ligand_label = "Ligand"
        self._current_mol: Any = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.canvas = _InteractionCanvas(self)
        self.canvas.setToolTip(
            "Drag residues to arrange • Drag canvas to pan • Scroll to zoom • Click pill to highlight in 3D"
        )
        root.addWidget(self.canvas, 1)

        footer = QFrame(self)
        footer.setProperty("card_footer", True)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(8, 4, 8, 4)
        f_lay.setSpacing(4)

        self.legend_strip = _InteractionLegendStrip(footer)
        f_lay.addWidget(self.legend_strip, 1)

        self.zoom_out_btn = QPushButton("−", footer)
        self.zoom_out_btn.setObjectName("inter_2d_btn_zoom_out")
        self.zoom_out_btn.setProperty("header_btn", "ghost")
        self.zoom_out_btn.setFixedWidth(24)
        self.zoom_out_btn.setToolTip("Zoom out")

        self.zoom_in_btn = QPushButton("+", footer)
        self.zoom_in_btn.setObjectName("inter_2d_btn_zoom_in")
        self.zoom_in_btn.setProperty("header_btn", "ghost")
        self.zoom_in_btn.setFixedWidth(24)
        self.zoom_in_btn.setToolTip("Zoom in")

        self.reset_btn = QPushButton("Reset", footer)
        self.reset_btn.setObjectName("inter_2d_btn_reset")
        self.reset_btn.setProperty("header_btn", "ghost")
        self.reset_btn.setToolTip("Reset dragged positions, zoom, and pan")

        self.dist_btn = QPushButton("Dist", footer)
        self.dist_btn.setObjectName("inter_2d_btn_dist")
        self.dist_btn.setProperty("header_btn", "ghost")
        self.dist_btn.setCheckable(True)
        self.dist_btn.setChecked(True)
        self.dist_btn.setToolTip("Show or hide bond distances (Å)")

        self.hydro_btn = QPushButton("Hyd", footer)
        self.hydro_btn.setObjectName("inter_2d_btn_hydro")
        self.hydro_btn.setProperty("header_btn", "ghost")
        self.hydro_btn.setCheckable(True)
        self.hydro_btn.setChecked(True)
        self.hydro_btn.setToolTip("Show or hide hydrophobic contacts")

        self.export_png_btn = QPushButton("PNG", footer)
        self.export_png_btn.setObjectName("inter_2d_btn_png")
        self.export_png_btn.setProperty("header_btn", "ghost")
        self.export_png_btn.setToolTip("Export high-resolution 2D interaction PNG")

        self.export_svg_btn = QPushButton("SVG", footer)
        self.export_svg_btn.setObjectName("inter_2d_btn_svg")
        self.export_svg_btn.setProperty("header_btn", "ghost")
        self.export_svg_btn.setToolTip("Export standalone 2D interaction SVG")

        self.open_viewer_btn = QPushButton(footer)
        self.open_viewer_btn.setObjectName("inter_2d_btn_open")
        self.open_viewer_btn.setProperty("header_btn", "ghost")
        self.open_viewer_btn.setFixedWidth(26)
        self.open_viewer_btn.setToolTip("Open full-size viewer (zoom & save)")

        for b in (
            self.zoom_out_btn,
            self.zoom_in_btn,
            self.reset_btn,
            self.dist_btn,
            self.hydro_btn,
            self.export_png_btn,
            self.export_svg_btn,
            self.open_viewer_btn,
        ):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            f_lay.addWidget(b)
        root.addWidget(footer)

        self.canvas.residue_clicked.connect(self.residue_clicked.emit)
        self.zoom_out_btn.clicked.connect(lambda: self.canvas.adjust_zoom(-0.2))
        self.zoom_in_btn.clicked.connect(lambda: self.canvas.adjust_zoom(0.2))
        self.reset_btn.clicked.connect(self.canvas.reset_layout)
        self.dist_btn.toggled.connect(self.canvas.set_show_distances)
        self.hydro_btn.toggled.connect(self._on_hydro_toggled)
        self.export_png_btn.clicked.connect(self._save_png_dialog)
        self.export_svg_btn.clicked.connect(self._save_svg_dialog)
        self.open_viewer_btn.clicked.connect(self.open_full_viewer)
        self.apply_theme("light")

    def _on_hydro_toggled(self, show: bool) -> None:
        self.canvas.set_show_hydrophobic(show)
        self.legend_strip.set_kinds([i.kind for i in self.canvas.visible_interactions()])

    def set_interactions(
        self,
        ligand: LigandItem | None,
        report: PLIPReport | None,
        *,
        pose_id: int | None = None,
    ) -> None:
        self._interactions = _dedupe_interactions(report, max_items=12)
        self._ligand_label = ligand.name if ligand is not None else (report.ligand_name if report else "Ligand")
        mol = load_pose_rdkit_mol(ligand, report, pose_id=pose_id)
        self._current_mol = mol
        self._refresh_canvas_depiction()

    def _refresh_canvas_depiction(self) -> None:
        lig_pm: QPixmap | None = None
        coords_norm: dict[int, tuple[float, float]] = {}
        if self._current_mol is not None:
            pm, coords_norm, _m2d = render_hidpi_ligand_with_coords(
                self._current_mol,
                210,
                136,
                dark=(self._theme == "dark"),
                transparent=True,
                dpr=2,
            )
            if not pm.isNull():
                lig_pm = pm
        anchors = resolve_interaction_anchors(self._interactions, self._current_mol, coords_norm)
        self.canvas.set_data(
            self._interactions,
            ligand_label=self._ligand_label,
            ligand_pm=lig_pm,
            anchors=anchors,
        )
        self.legend_strip.set_kinds([i.kind for i in self.canvas.visible_interactions()])

    def build_svg_xml(self) -> str:
        """Build a publication-grade standalone SVG 1.2 Tiny map linking residues to real ligand atoms."""
        cw = max(240.0, float(self.canvas.width()))
        ch = max(180.0, float(self.canvas.height()))
        sx, sy = 920.0 / cw, 476.0 / ch
        custom_scaled = {
            k: (ox * sx, oy * sy) for k, (ox, oy) in self.canvas._custom_offsets.items()
        }
        return build_interaction_svg(
            self.canvas.visible_interactions(),
            ligand_label=self._ligand_label,
            mol_3d=self._current_mol,
            theme=self._theme,
            show_dist=self.dist_btn.isChecked(),
            custom_offsets_world=custom_scaled,
        )

    def export_svg(self, path: Path | str) -> Path:
        out = Path(path)
        out.write_text(self.build_svg_xml(), encoding="utf-8")
        return out

    def create_viewer_dialog(self) -> ImageViewerDialog | None:
        if not self._interactions and self._current_mol is None:
            return None
        stem = _safe_filename(f"{self._ligand_label}_interactions_2d", "plip_interactions_2d")
        return ImageViewerDialog(
            title=f"2D Interactions — {self._ligand_label}",
            svg_xml=self.build_svg_xml(),
            default_stem=stem,
            theme=self._theme,
            parent=self,
        )

    def open_full_viewer(self) -> None:
        dlg = self.create_viewer_dialog()
        if dlg is not None:
            dlg.exec()

    def _save_png_dialog(self) -> None:
        if not self._interactions and self.canvas._ligand_pm is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export 2D Interaction PNG",
            "plip_interactions_2d.png",
            "PNG Images (*.png)",
        )
        if path_str:
            export_canvas_png(self.canvas, path_str, scale=2.0)

    def _save_svg_dialog(self) -> None:
        if not self._interactions and self._current_mol is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export 2D Interaction Diagram",
            "plip_interactions_2d.svg",
            "SVG Images (*.svg)",
        )
        if path_str:
            self.export_svg(path_str)

    def clear(self) -> None:
        self.set_interactions(None, None)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.export_svg_btn.setIcon(svg_icon("download", color=p["muted"], size=12, theme=self._theme))
        self.open_viewer_btn.setIcon(svg_icon("maximize", color=p["muted"], size=12, theme=self._theme))
        self.legend_strip.set_theme(self._theme)
        self.canvas.set_theme(self._theme)
        if self._current_mol is not None:
            self._refresh_canvas_depiction()
