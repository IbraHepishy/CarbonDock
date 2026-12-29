"""Interactive, collision-free 2D PLIP/ProLIF interaction diagram with drag-to-arrange, zoom/pan, and PNG/SVG export."""

from __future__ import annotations

import html
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.plip_models import InteractionRecord, PLIPReport
from carbondock.core.models import LigandItem
from carbondock.gui.viewers.diagram_2d_utils import (
    export_canvas_png,
    render_hidpi_ligand_pixmap,
    render_ligand_svg_fragment,
    resolve_pill_collisions,
)
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.viewers.molecule_2d_preview import _load_rdkit_mol
from carbondock.gui.theme import INTERACTION_COLORS, get_palette, normalize_theme


_KIND_LABELS: dict[str, str] = {
    "hbond": "H-Bond",
    "hydrophobic": "Hydrophobic",
    "water_bridge": "Water-Bridge",
    "salt_bridge": "Salt Bridge",
    "pi_stack": "π-Stack",
    "pi_cation": "Cation-π",
    "halogen": "Halogen",
    "metal": "Metal",
}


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


def _inter_key(inter: InteractionRecord) -> str:
    return f"{inter.res_chain}:{inter.res_type}{inter.res_nr}:{inter.kind}"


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


class _InteractionCanvas(QWidget):
    """Organic QPainter LigPlot/Maestro-style 2D canvas with drag-to-arrange & zoom/pan."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._ligand_label = "Ligand"
        self._current_mol = None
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
    ) -> None:
        self._interactions = list(interactions)
        self._ligand_label = ligand_label or "Ligand"
        self._ligand_pm = ligand_pm
        valid = {_inter_key(i) for i in self._interactions}
        self._custom_offsets = {k: v for k, v in self._custom_offsets.items() if k in valid}
        self.update()

    def _compute_layout(
        self,
        items: list[InteractionRecord],
        w: float,
        h: float,
    ) -> list[tuple[float, float]]:
        n = len(items)
        if n == 0:
            return []
        rx = max(128.0, min(w * 0.39, 198.0))
        ry = max(84.0, min(h * 0.40, 126.0))
        pill_w, pill_h = 104.0, 30.0
        raw_centers: list[tuple[float, float]] = []
        sizes: list[tuple[float, float]] = []
        for idx, inter in enumerate(items):
            key = _inter_key(inter)
            if key in self._custom_offsets:
                raw_centers.append(self._custom_offsets[key])
            else:
                ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / n
                raw_centers.append((math.cos(ang) * rx, math.sin(ang) * ry))
            sizes.append((pill_w, pill_h))

        if self._drag_key is None:
            half_w = max(w * 0.5, rx + 76.0)
            half_h = max(h * 0.5, ry + 48.0)
            excl = (-88.0, -56.0, 88.0, 56.0)
            auto_idx = [i for i, it in enumerate(items) if _inter_key(it) not in self._custom_offsets]
            if auto_idx:
                resolved = resolve_pill_collisions(
                    raw_centers,
                    sizes,
                    (-half_w + 8.0, -half_h + 8.0, half_w - 8.0, half_h - 8.0),
                    exclusion_rect=excl,
                    margin=8.0,
                    iterations=70,
                )
                for i in auto_idx:
                    raw_centers[i] = resolved[i]
        return raw_centers

    def _draw_hydrophobic_arc(
        self,
        painter: QPainter,
        px: float,
        py: float,
        ang_to_center: float,
        col: QColor,
    ) -> None:
        arc_r = 12.0
        center_deg = math.degrees(-ang_to_center)
        arc_rect = QRectF(px - arc_r, py - arc_r, arc_r * 2.0, arc_r * 2.0)
        painter.setPen(QPen(col, 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(arc_rect, int((center_deg - 58.0) * 16), int(116.0 * 16))
        painter.setPen(QPen(col, 1.25))
        for k in range(-3, 4):
            a = ang_to_center + math.radians(k * 16.0)
            p1 = QPointF(px + math.cos(a) * arc_r, py + math.sin(a) * arc_r)
            p2 = QPointF(px + math.cos(a) * (arc_r + 5.5), py + math.sin(a) * (arc_r + 5.5))
            painter.drawLine(p1, p2)

    def _draw_ligand_center(self, painter: QPainter, w: float, h: float, p: dict[str, str], is_dark: bool) -> None:
        halo_rx = min(115.0, w * 0.25)
        halo_ry = min(76.0, h * 0.28)
        halo_col = QColor(p["primary"])
        halo_col.setAlpha(18 if is_dark else 11)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo_col)
        painter.drawEllipse(QPointF(0.0, 0.0), halo_rx, halo_ry)

        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(172, int(w * 0.36))
            lh = min(112, int(h * 0.44))
            dpr = max(1.0, self._ligand_pm.devicePixelRatio())
            scaled = self._ligand_pm.scaled(
                int(lw * dpr),
                int(lh * dpr),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            dw = scaled.width() / dpr
            dh = scaled.height() / dpr
            painter.drawPixmap(QRectF(-dw * 0.5, -dh * 0.5, dw, dh), scaled, QRectF(scaled.rect()))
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

        self._draw_ligand_center(painter, w, h, p, is_dark)

        if not items:
            painter.restore()
            painter.setPen(QColor(p["muted"]))
            painter.drawText(
                self.rect().adjusted(12, 12, -12, -10),
                Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                "Run PLIP / ProLIF on this pose to overlay interactions.",
            )
            painter.end()
            return

        pill_w, pill_h = 104.0, 30.0
        centers = self._compute_layout(items, w, h)

        f_top = QFont("IBM Plex Mono")
        f_top.setPixelSize(10)
        f_top.setBold(True)
        f_sub = QFont("IBM Plex Sans")
        f_sub.setPixelSize(8)
        f_dist = QFont("IBM Plex Mono")
        f_dist.setPixelSize(9)
        f_dist.setBold(True)

        for inter, (px, py) in zip(items, centers):
            key = _inter_key(inter)
            self._last_positions[key] = (px, py)
            col_hex = ic.get(inter.kind, p["primary"])
            col = QColor(col_hex)
            resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
            is_sel = (inter.res_chain, resi_int) == self._selected
            is_custom = key in self._custom_offsets

            ang_out = math.atan2(py, px)
            ang_to_c = math.atan2(-py, -px)
            ux, uy = math.cos(ang_to_c), math.sin(ang_to_c)
            start = QPointF(math.cos(ang_out) * 52.0, math.sin(ang_out) * 36.0)
            t_pill = min((pill_w * 0.5 + 3.0) / max(abs(ux), 1e-4), (pill_h * 0.5 + 3.0) / max(abs(uy), 1e-4))
            end = QPointF(px + ux * t_pill, py + uy * t_pill)

            if inter.kind == "hydrophobic":
                t_edge = min(48.0 / max(abs(ux), 1e-4), 18.0 / max(abs(uy), 1e-4))
                arc_cx = px + ux * (t_edge - 8.0)
                arc_cy = py + uy * (t_edge - 8.0)
                self._draw_hydrophobic_arc(painter, arc_cx, arc_cy, ang_to_c, col)

                if self._show_distances:
                    arc_tip_x = arc_cx + ux * 18.0
                    arc_tip_y = arc_cy + uy * 18.0
                    mx = start.x() * 0.58 + arc_tip_x * 0.42
                    my = start.y() * 0.58 + arc_tip_y * 0.42
                    d_rect_h = QRectF(mx - 18, my - 7, 36, 14)
                    halo_bg_h = QColor(p["surface_bg"])
                    halo_bg_h.setAlpha(235)
                    painter.setBrush(halo_bg_h)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawRoundedRect(d_rect_h, 7, 7)
                    painter.setFont(f_dist)
                    painter.setPen(_tinted(col_hex, 215))
                    painter.drawText(d_rect_h, Qt.AlignmentFlag.AlignCenter, f"{inter.distance:.1f} Å")

                lbl_rect = QRectF(px - 44, py - 14, 88, 28)
                painter.setFont(f_top)
                painter.setPen(QColor(p["text"] if not is_sel else col_hex))
                painter.drawText(
                    QRectF(lbl_rect.left(), lbl_rect.top(), lbl_rect.width(), 15),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{inter.res_type}{inter.res_nr} ({inter.res_chain})",
                )
                painter.setFont(f_sub)
                painter.setPen(col)
                painter.drawText(
                    QRectF(lbl_rect.left(), lbl_rect.top() + 14, lbl_rect.width(), 12),
                    Qt.AlignmentFlag.AlignCenter,
                    "Hydrophobic",
                )
                sx0 = cx + self._pan.x() + (lbl_rect.left() - 8) * self._zoom
                sy0 = cy + self._pan.y() + (lbl_rect.top() - 8) * self._zoom
                self._hit_boxes.append(
                    (QRectF(sx0, sy0, (lbl_rect.width() + 16) * self._zoom, (lbl_rect.height() + 16) * self._zoom), inter)
                )
                continue

            # Smooth quadratic Bezier curve with subtle terminal dots
            perp_x = -math.sin(ang_out) * 14.0
            perp_y = math.cos(ang_out) * 14.0
            ctrl = QPointF((start.x() + end.x()) * 0.5 + perp_x, (start.y() + end.y()) * 0.5 + perp_y)
            curve = QPainterPath()
            curve.moveTo(start)
            curve.quadTo(ctrl, end)
            pen = QPen(col, 2.1 if is_sel else 1.6, _kind_pen_style(inter.kind))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(curve)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(start, 2.4, 2.4)
            painter.drawEllipse(end, 2.4, 2.4)

            if self._show_distances:
                mid_pt = curve.pointAtPercent(0.5)
                d_rect = QRectF(mid_pt.x() - 18, mid_pt.y() - 7, 36, 14)
                halo_bg = QColor(p["surface_bg"])
                halo_bg.setAlpha(235)
                painter.setBrush(halo_bg)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(d_rect, 7, 7)
                painter.setFont(f_dist)
                painter.setPen(col)
                painter.drawText(d_rect, Qt.AlignmentFlag.AlignCenter, f"{inter.distance:.1f} Å")

            rect = QRectF(px - pill_w * 0.5, py - pill_h * 0.5, pill_w, pill_h)
            fill = _tinted(col_hex, 44 if is_dark else 26)
            border = QPen(col, 2.2 if is_sel else (1.6 if is_custom else 1.15))
            painter.setPen(border)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(rect.left() + 10, rect.center().y()), 3.2, 3.2)

            painter.setFont(f_top)
            painter.setPen(QColor(p["text"]))
            painter.drawText(
                QRectF(rect.left() + 17, rect.top() + 2, rect.width() - 24, 14),
                Qt.AlignmentFlag.AlignCenter,
                f"{inter.res_type}{inter.res_nr} ({inter.res_chain})",
            )
            painter.setFont(f_sub)
            painter.setPen(col)
            painter.drawText(
                QRectF(rect.left() + 17, rect.top() + 15, rect.width() - 24, 12),
                Qt.AlignmentFlag.AlignCenter,
                _KIND_LABELS.get(inter.kind, inter.kind),
            )
            sx0 = cx + self._pan.x() + rect.left() * self._zoom
            sy0 = cy + self._pan.y() + rect.top() * self._zoom
            self._hit_boxes.append(
                (QRectF(sx0, sy0, rect.width() * self._zoom, rect.height() * self._zoom), inter)
            )

        painter.restore()
        painter.end()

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
                        key,
                        self._last_positions.get(key, (0.0, 0.0)),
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
                inter = self._drag_inter
                moved = self._drag_moved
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
    """Interactive 2D PLIP/ProLIF interaction diagram widget with drag/zoom/pan & PNG/SVG export."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_interaction_diagram")
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._ligand_label = "Ligand"
        self._current_mol = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.canvas = _InteractionCanvas(self)
        self.canvas.setToolTip("Drag residues to arrange • Drag canvas to pan • Scroll to zoom • Click pill to highlight in 3D")
        root.addWidget(self.canvas, 1)

        footer = QFrame(self)
        footer.setProperty("card_footer", True)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(8, 4, 8, 4)
        f_lay.setSpacing(4)

        legend = QLabel("--- H-Bond ··· Hyd. -·- π/Salt", footer)
        legend.setProperty("mono", True)
        legend.setProperty("role", "step_sub")
        f_lay.addWidget(legend, 1)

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

        for b in (
            self.zoom_out_btn,
            self.zoom_in_btn,
            self.reset_btn,
            self.dist_btn,
            self.hydro_btn,
            self.export_png_btn,
            self.export_svg_btn,
        ):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            f_lay.addWidget(b)
        root.addWidget(footer)

        self.canvas.residue_clicked.connect(self.residue_clicked.emit)
        self.zoom_out_btn.clicked.connect(lambda: self.canvas.adjust_zoom(-0.2))
        self.zoom_in_btn.clicked.connect(lambda: self.canvas.adjust_zoom(0.2))
        self.reset_btn.clicked.connect(self.canvas.reset_layout)
        self.dist_btn.toggled.connect(self.canvas.set_show_distances)
        self.hydro_btn.toggled.connect(self.canvas.set_show_hydrophobic)
        self.export_png_btn.clicked.connect(self._save_png_dialog)
        self.export_svg_btn.clicked.connect(self._save_svg_dialog)
        self.apply_theme("light")

    def set_interactions(
        self,
        ligand: LigandItem | None,
        report: PLIPReport | None,
        *,
        pose_id: int | None = None,
    ) -> None:
        _ = pose_id
        self._interactions = _dedupe_interactions(report, max_items=12)
        self._ligand_label = ligand.name if ligand is not None else (report.ligand_name if report else "Ligand")

        lig_pm: QPixmap | None = None
        mol = _load_rdkit_mol(ligand) if ligand is not None else None
        self._current_mol = mol
        if mol is not None:
            pm = render_hidpi_ligand_pixmap(mol, 190, 125, dark=(self._theme == "dark"), transparent=True, dpr=2)
            if not pm.isNull():
                lig_pm = pm
        self.canvas.set_data(self._interactions, ligand_label=self._ligand_label, ligand_pm=lig_pm)

    def export_svg(self, path: Path | str) -> Path:
        """Write a publication-grade standalone SVG with real vector RDKit structure & organic contacts."""
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        w, h = 920.0, 560.0
        cx, cy = w * 0.5, (h - 32.0) * 0.5
        items = self.canvas.visible_interactions()
        show_dist = self.dist_btn.isChecked()
        pill_w, pill_h = 136.0, 36.0
        rx, ry = 310.0, 185.0
        cw = max(240.0, float(self.canvas.width()))
        ch = max(180.0, float(self.canvas.height()))
        scale_x, scale_y = w / cw, (h - 32.0) / ch

        raw_centers: list[tuple[float, float]] = []
        sizes: list[tuple[float, float]] = []
        for idx, inter in enumerate(items):
            key = f"{inter.res_chain}:{inter.res_type}:{inter.res_nr}:{inter.kind}"
            if key in self.canvas._custom_offsets:
                ox, oy = self.canvas._custom_offsets[key]
                raw_centers.append((ox * scale_x, oy * scale_y))
            else:
                ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / max(1, len(items))
                raw_centers.append((math.cos(ang) * rx, math.sin(ang) * ry))
            sizes.append((pill_w, pill_h))

        excl = (-175.0, -110.0, 175.0, 110.0)
        resolved = resolve_pill_collisions(
            raw_centers,
            sizes,
            (-w * 0.5 + 14.0, -cy + 14.0, w * 0.5 - 14.0, cy - 14.0),
            exclusion_rect=excl,
            margin=14.0,
            iterations=80,
        )
        centers = [
            raw_centers[i]
            if f"{items[i].res_chain}:{items[i].res_type}:{items[i].res_nr}:{items[i].kind}" in self.canvas._custom_offsets
            else resolved[i]
            for i in range(len(items))
        ]

        mol_frag = render_ligand_svg_fragment(self._current_mol, 330, 210, dark=(self._theme == "dark"))
        parts: list[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" width="{int(w)}" height="{int(h)}">',
            f'<rect width="{int(w)}" height="{int(h)}" fill="{p["surface_bg"]}"/>',
            f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="185" ry="118" fill="{p["primary"]}" fill-opacity="0.045"/>',
        ]
        # Connections first so residue capsules and ligand render cleanly on top
        for inter, (dx, dy) in zip(items, centers):
            px = max(pill_w * 0.5 + 8.0, min(w - pill_w * 0.5 - 8.0, cx + dx))
            py = max(pill_h * 0.5 + 8.0, min(h - 38.0 - pill_h * 0.5, cy + dy))
            ang = math.atan2(py - cy, px - cx)
            col = ic.get(inter.kind, p["primary"])
            sx, sy = cx + math.cos(ang) * 124.0, cy + math.sin(ang) * 82.0
            ex, ey = px - math.cos(ang) * (pill_w * 0.44), py - math.sin(ang) * (pill_h * 0.48)
            if inter.kind == "hydrophobic":
                arc_r = 20.0
                ax = px - math.cos(ang) * 18.0
                ay = py - math.sin(ang) * 14.0
                a0, a1 = ang - 0.95, ang + 0.95
                p0x, p0y = ax + math.cos(a0) * arc_r, ay + math.sin(a0) * arc_r
                p1x, p1y = ax + math.cos(a1) * arc_r, ay + math.sin(a1) * arc_r
                parts.append(
                    f'<path d="M {p0x:.1f} {p0y:.1f} A {arc_r:.1f} {arc_r:.1f} 0 0 1 {p1x:.1f} {p1y:.1f}" '
                    f'fill="none" stroke="{col}" stroke-width="1.8" stroke-linecap="round"/>'
                )
                for k in range(7):
                    ta = a0 + (a1 - a0) * (k / 6.0)
                    ix0, iy0 = ax + math.cos(ta) * arc_r, ay + math.sin(ta) * arc_r
                    ix1, iy1 = ax + math.cos(ta) * (arc_r + 7.5), ay + math.sin(ta) * (arc_r + 7.5)
                    parts.append(
                        f'<path d="M {ix0:.1f} {iy0:.1f} L {ix1:.1f} {iy1:.1f}" '
                        f'stroke="{col}" stroke-width="1.35" stroke-linecap="round"/>'
                    )
                continue
            dash = "6 4" if inter.kind in ("hbond", "water_bridge") else "7 3 2 3"
            ctrl_x = (sx + ex) * 0.5 - math.sin(ang) * 18.0
            ctrl_y = (sy + ey) * 0.5 + math.cos(ang) * 18.0
            parts.append(
                f'<path d="M {sx:.1f} {sy:.1f} Q {ctrl_x:.1f} {ctrl_y:.1f} {ex:.1f} {ey:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="2.0" stroke-dasharray="{dash}" stroke-linecap="round"/>'
            )
            if show_dist and inter.distance > 0:
                mx = 0.25 * sx + 0.5 * ctrl_x + 0.25 * ex
                my = 0.25 * sy + 0.5 * ctrl_y + 0.25 * ey
                parts.append(
                    f'<rect x="{mx - 22:.1f}" y="{my - 9:.1f}" width="44" height="18" rx="9" '
                    f'fill="{p["surface_bg"]}" stroke="{col}" stroke-width="0.9"/>'
                )
                parts.append(
                    f'<text x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle" fill="{col}" '
                    f'font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">{inter.distance:.1f} Å</text>'
                )

        # Residue badges on top
        for inter, (dx, dy) in zip(items, centers):
            px = max(pill_w * 0.5 + 8.0, min(w - pill_w * 0.5 - 8.0, cx + dx))
            py = max(pill_h * 0.5 + 8.0, min(h - 38.0 - pill_h * 0.5, cy + dy))
            col = ic.get(inter.kind, p["primary"])
            res_lbl = html.escape(f"{inter.res_type}{inter.res_nr} ({inter.res_chain})")
            if inter.kind == "hydrophobic":
                sub_txt = f"Hydrophobic · {inter.distance:.1f} Å" if (show_dist and inter.distance > 0) else "Hydrophobic"
                parts.append(
                    f'<rect x="{px - 64:.1f}" y="{py - 16:.1f}" width="128" height="32" rx="16" '
                    f'fill="{p["surface_bg"]}" fill-opacity="0.92" stroke="{col}" stroke-width="1.1" stroke-dasharray="3 2"/>'
                )
                parts.append(
                    f'<text x="{px:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{p["text"]}" '
                    f'font-family="IBM Plex Mono, monospace" font-size="11" font-weight="600">{res_lbl}</text>'
                )
                parts.append(
                    f'<text x="{px:.1f}" y="{py + 11:.1f}" text-anchor="middle" fill="{col}" '
                    f'font-family="IBM Plex Sans, sans-serif" font-size="9.5">{html.escape(sub_txt)}</text>'
                )
            else:
                kind_lbl = html.escape(_KIND_LABELS.get(inter.kind, inter.kind))
                parts.append(
                    f'<rect x="{px - pill_w * 0.5:.1f}" y="{py - pill_h * 0.5:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h * 0.5:.1f}" '
                    f'fill="{p["surface_bg"]}" stroke="{col}" stroke-width="1.5"/>'
                )
                parts.append(
                    f'<rect x="{px - pill_w * 0.5:.1f}" y="{py - pill_h * 0.5:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h * 0.5:.1f}" '
                    f'fill="{col}" fill-opacity="0.11"/>'
                )
                parts.append(f'<circle cx="{px - pill_w * 0.5 + 14:.1f}" cy="{py:.1f}" r="4" fill="{col}"/>')
                parts.append(
                    f'<text x="{px + 4:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{p["text"]}" '
                    f'font-family="IBM Plex Mono, monospace" font-size="11.5" font-weight="600">{res_lbl}</text>'
                )
                parts.append(
                    f'<text x="{px + 4:.1f}" y="{py + 12:.1f}" text-anchor="middle" fill="{col}" '
                    f'font-family="IBM Plex Sans, sans-serif" font-size="9.5">{kind_lbl}</text>'
                )

        # Center RDKit vector structure (fallback to name pill only when molecule unavailable)
        if mol_frag:
            parts.append(
                f'<svg x="{cx - 165:.1f}" y="{cy - 105:.1f}" width="330" height="210" viewBox="0 0 330 210">'
                f"{mol_frag}</svg>"
            )
            cl = html.escape(self._ligand_label[:28])
            parts.append(
                f'<text x="{cx:.1f}" y="{cy + 118:.1f}" text-anchor="middle" fill="{p["muted"]}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="11" font-weight="600">{cl}</text>'
            )
        else:
            cl = html.escape(self._ligand_label[:20])
            parts.append(
                f'<rect x="{cx - 72:.1f}" y="{cy - 20:.1f}" width="144" height="40" rx="20" '
                f'fill="{p["primary_tint"]}" stroke="{p["primary"]}" stroke-width="1.5"/>'
            )
            parts.append(
                f'<text x="{cx:.1f}" y="{cy + 4.5:.1f}" text-anchor="middle" fill="{p["selection_fg"]}" '
                f'font-family="IBM Plex Mono, monospace" font-size="12" font-weight="600">{cl}</text>'
            )

        # Clean vector legend footer
        parts.append(
            f'<rect x="0" y="{h - 30:.1f}" width="{w:.1f}" height="30" fill="{p["header_bg"]}" fill-opacity="0.65"/>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{h - 11:.1f}" text-anchor="middle" fill="{p["muted"]}" '
            f'font-family="IBM Plex Mono, monospace" font-size="10">'
            f'--- H-Bond / Water-Bridge   ·   Spoked Arc Hydrophobic   ·   -·- π-Stack / Salt Bridge / Halogen'
            f"</text>"
        )
        parts.append("</svg>")
        out = Path(path)
        out.write_text("\n".join(parts), encoding="utf-8")
        return out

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
        self.canvas.set_theme(self._theme)
