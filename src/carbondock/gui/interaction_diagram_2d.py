"""Organic Maestro/LigPlot-style 2D PLIP/ProLIF interaction diagram with SVG export (no boxy frames)."""

from __future__ import annotations

import html
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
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
from carbondock.gui.icons import svg_icon
from carbondock.gui.molecule_2d_preview import _load_rdkit_mol, _render_mol_png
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


def _dedupe_interactions(report: PLIPReport | None, max_items: int = 10) -> list[InteractionRecord]:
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


class _InteractionCanvas(QWidget):
    """Organic QPainter LigPlot/Maestro-style 2D protein-ligand interaction canvas."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._ligand_label = "Ligand"
        self._ligand_pm: QPixmap | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, InteractionRecord]] = []
        self.setMinimumHeight(180)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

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
        self.update()

    def _draw_hydrophobic_arc(
        self,
        painter: QPainter,
        px: float,
        py: float,
        ang_to_center: float,
        col: QColor,
    ) -> None:
        """Draw classic LigPlot spoked eyelash arc facing the ligand."""
        arc_r = 12.0
        center_deg = math.degrees(-ang_to_center)
        arc_rect = QRectF(px - arc_r, py - arc_r, arc_r * 2.0, arc_r * 2.0)
        painter.setPen(QPen(col, 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(arc_rect, int((center_deg - 58.0) * 16), int(116.0 * 16))
        # Delicate radial eyelash spokes pointing toward ligand
        painter.setPen(QPen(col, 1.25))
        for k in range(-3, 4):
            a = ang_to_center + math.radians(k * 16.0)
            p1 = QPointF(px + math.cos(a) * arc_r, py + math.sin(a) * arc_r)
            p2 = QPointF(px + math.cos(a) * (arc_r + 5.5), py + math.sin(a) * (arc_r + 5.5))
            painter.drawLine(p1, p2)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        is_dark = self._theme == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = QColor(p["surface_bg"])
        painter.fillRect(self.rect(), bg)
        self._hit_boxes = []

        w = max(260, self.width())
        h = max(180, self.height())
        cx, cy = w * 0.5, h * 0.5

        if not self._interactions:
            painter.setPen(QColor(p["muted"]))
            painter.drawText(
                self.rect().adjusted(16, 16, -16, -16),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Run PLIP / ProLIF on a docked pose to render 2D interaction diagrams.",
            )
            painter.end()
            return

        # Soft organic cavity halo behind the floating 2D ligand (NO hard square border!)
        halo_rx = min(115.0, w * 0.25)
        halo_ry = min(76.0, h * 0.28)
        halo_col = QColor(p["primary"])
        halo_col.setAlpha(18 if is_dark else 11)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo_col)
        painter.drawEllipse(QPointF(cx, cy), halo_rx, halo_ry)

        # Central transparent 2D Kekulé ligand structure (zero square box around it!)
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(168, int(w * 0.36))
            lh = min(108, int(h * 0.44))
            scaled = self._ligand_pm.scaled(
                lw,
                lh,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawPixmap(int(cx - scaled.width() * 0.5), int(cy - scaled.height() * 0.5), scaled)
        else:
            # Sleek translucent capsule fallback only if RDKit structure unavailable
            pill_r = QRectF(cx - 52, cy - 16, 104, 32)
            painter.setPen(QPen(QColor(p["primary"]), 1.3))
            painter.setBrush(QColor(p["primary_tint"]))
            painter.drawRoundedRect(pill_r, 16, 16)
            f_c = QFont("IBM Plex Mono")
            f_c.setPixelSize(11)
            f_c.setBold(True)
            painter.setFont(f_c)
            painter.setPen(QColor(p["selection_fg"]))
            painter.drawText(pill_r, Qt.AlignmentFlag.AlignCenter, self._ligand_label[:14])

        # Organic ellipse placement for contacts
        n = len(self._interactions)
        rx = max(124.0, min(w * 0.38, 190.0))
        ry = max(78.0, min(h * 0.39, 118.0))
        pill_w = 104.0
        pill_h = 30.0

        f_top = QFont("IBM Plex Mono")
        f_top.setPixelSize(10)
        f_top.setBold(True)
        f_sub = QFont("IBM Plex Sans")
        f_sub.setPixelSize(8)
        f_dist = QFont("IBM Plex Mono")
        f_dist.setPixelSize(9)
        f_dist.setBold(True)

        for idx, inter in enumerate(self._interactions):
            ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / n
            px = max(pill_w * 0.5 + 8, min(w - pill_w * 0.5 - 8, cx + math.cos(ang) * rx))
            py = max(pill_h * 0.5 + 8, min(h - pill_h * 0.5 - 8, cy + math.sin(ang) * ry))
            col_hex = ic.get(inter.kind, p["primary"])
            col = QColor(col_hex)
            resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
            is_sel = (inter.res_chain, resi_int) == self._selected

            ang_to_c = math.atan2(cy - py, cx - px)
            ux, uy = math.cos(ang_to_c), math.sin(ang_to_c)
            start = QPointF(cx + math.cos(ang) * 52.0, cy + math.sin(ang) * 36.0)
            t_pill = min((pill_w * 0.5 + 3.0) / max(abs(ux), 1e-4), (pill_h * 0.5 + 3.0) / max(abs(uy), 1e-4))
            end = QPointF(px + ux * t_pill, py + uy * t_pill)

            if inter.kind == "hydrophobic":
                # Classic LigPlot spoked eyelash arc + borderless label (zero square!)
                t_edge = min(48.0 / max(abs(ux), 1e-4), 18.0 / max(abs(uy), 1e-4))
                arc_cx = px + ux * (t_edge - 8.0)
                arc_cy = py + uy * (t_edge - 8.0)
                self._draw_hydrophobic_arc(painter, arc_cx, arc_cy, ang_to_c, col)

                # Soft subtle distance whisper positioned cleanly between ligand and arc with halo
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
                d_col = _tinted(col_hex, 210)
                painter.setFont(f_dist)
                painter.setPen(d_col)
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
                self._hit_boxes.append((lbl_rect.adjusted(-10, -10, 10, 10), inter))
                continue

            # Smooth quadratic Bezier curve with subtle terminal dots
            perp_x = -math.sin(ang) * 14.0
            perp_y = math.cos(ang) * 14.0
            ctrl = QPointF((start.x() + end.x()) * 0.5 + perp_x, (start.y() + end.y()) * 0.5 + perp_y)
            curve = QPainterPath()
            curve.moveTo(start)
            curve.quadTo(ctrl, end)
            pen = QPen(col, 2.0 if is_sel else 1.6, _kind_pen_style(inter.kind))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(curve)

            # Tiny endpoint dots
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(start, 2.4, 2.4)
            painter.drawEllipse(end, 2.4, 2.4)

            # Floating distance label on soft canvas-colored halo (zero harsh box!)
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

            # Organic full-capsule residue pill (rx = pill_h / 2)
            rect = QRectF(px - pill_w * 0.5, py - pill_h * 0.5, pill_w, pill_h)
            fill = _tinted(col_hex, 44 if is_dark else 26)
            border = QPen(col, 2.2 if is_sel else 1.15)
            painter.setPen(border)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)

            # Tiny colored dot accent inside left edge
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
            self._hit_boxes.append((rect, inter))

        painter.end()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for rect, inter in self._hit_boxes:
                if rect.contains(pos):
                    resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
                    self._selected = (inter.res_chain, resi_int)
                    self.update()
                    self.residue_clicked.emit(inter.res_chain, resi_int, inter.res_type)
                    break
        super().mouseReleaseEvent(event)


class InteractionDiagram2DWidget(QFrame):
    """Organic 2D PLIP/ProLIF interaction diagram widget with SVG export."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_interaction_diagram")
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._ligand_label = "Ligand"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.canvas = _InteractionCanvas(self)
        root.addWidget(self.canvas, 1)

        footer = QFrame(self)
        footer.setProperty("card_footer", True)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(10, 4, 10, 4)
        f_lay.setSpacing(10)

        legend = QLabel("--- H-Bond   ··· Hydrophobic Arc   -·- π / Salt", footer)
        legend.setProperty("mono", True)
        legend.setProperty("role", "step_sub")
        f_lay.addWidget(legend, 1)

        self.export_svg_btn = QPushButton("Export SVG", footer)
        self.export_svg_btn.setObjectName("inter_2d_btn_svg")
        self.export_svg_btn.setProperty("header_btn", "ghost")
        self.export_svg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        f_lay.addWidget(self.export_svg_btn)
        root.addWidget(footer)

        self.canvas.residue_clicked.connect(self.residue_clicked.emit)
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
        self._interactions = _dedupe_interactions(report, max_items=10)
        self._ligand_label = ligand.name if ligand is not None else (report.ligand_name if report else "Ligand")

        lig_pm: QPixmap | None = None
        if ligand is not None:
            mol = _load_rdkit_mol(ligand)
            if mol is not None:
                png_bytes = _render_mol_png(mol, 320, 210, dark=(self._theme == "dark"), transparent=True)
                if png_bytes:
                    lig_pm = QPixmap.fromImage(QImage.fromData(png_bytes))
        self.canvas.set_data(self._interactions, ligand_label=self._ligand_label, ligand_pm=lig_pm)

    def export_svg(self, path: Path | str) -> Path:
        """Write a clean standalone SVG with organic curves, hydrophobic arcs, and capsule pills."""
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        w, h = 560, 280
        cx, cy = w * 0.5, h * 0.5
        rx, ry = 192.0, 96.0
        parts: list[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
            f'<rect width="{w}" height="{h}" fill="{p["surface_bg"]}"/>',
            f'<ellipse cx="{cx}" cy="{cy}" rx="110" ry="72" fill="{p["primary"]}" fill-opacity="0.06"/>',
        ]
        n = len(self._interactions)
        for idx, inter in enumerate(self._interactions):
            ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / max(1, n)
            px = max(58.0, min(w - 58.0, cx + math.cos(ang) * rx))
            py = max(24.0, min(h - 24.0, cy + math.sin(ang) * ry))
            col = ic.get(inter.kind, p["primary"])
            res_lbl = html.escape(f"{inter.res_type}{inter.res_nr} ({inter.res_chain})")
            kind_lbl = html.escape(_KIND_LABELS.get(inter.kind, inter.kind))
            sx, sy = cx + math.cos(ang) * 52.0, cy + math.sin(ang) * 34.0
            ex, ey = px - math.cos(ang) * 30.0, py - math.sin(ang) * 16.0
            if inter.kind == "hydrophobic":
                parts.append(
                    f'<text x="{px:.1f}" y="{py - 1:.1f}" text-anchor="middle" fill="{p["text"]}" '
                    f'font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">{res_lbl}</text>'
                )
                parts.append(
                    f'<text x="{px:.1f}" y="{py + 11:.1f}" text-anchor="middle" fill="{col}" '
                    f'font-family="IBM Plex Sans, sans-serif" font-size="8.5">Hydrophobic · {inter.distance:.1f} Å</text>'
                )
                continue
            dash = "4 3" if inter.kind in ("hbond", "water_bridge") else "5 2 1 2"
            ctrl_x = (sx + ex) * 0.5 - math.sin(ang) * 14.0
            ctrl_y = (sy + ey) * 0.5 + math.cos(ang) * 14.0
            parts.append(
                f'<path d="M {sx:.1f} {sy:.1f} Q {ctrl_x:.1f} {ctrl_y:.1f} {ex:.1f} {ey:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="1.6" stroke-dasharray="{dash}" stroke-linecap="round"/>'
            )
            mx, my = (sx + ex) * 0.5, (sy + ey) * 0.5
            parts.append(
                f'<text x="{mx:.1f}" y="{my + 3:.1f}" text-anchor="middle" fill="{col}" '
                f'font-family="IBM Plex Mono, monospace" font-size="9" font-weight="600">{inter.distance:.1f} Å</text>'
            )
            parts.append(
                f'<rect x="{px - 52:.1f}" y="{py - 15:.1f}" width="104" height="30" rx="15" '
                f'fill="{col}" fill-opacity="0.12" stroke="{col}" stroke-width="1.2"/>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{p["text"]}" '
                f'font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">{res_lbl}</text>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py + 10:.1f}" text-anchor="middle" fill="{col}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="8.5">{kind_lbl}</text>'
            )
        cl = html.escape(self._ligand_label[:16])
        parts.append(
            f'<rect x="{cx - 52:.1f}" y="{cy - 16:.1f}" width="104" height="32" rx="16" '
            f'fill="{p["primary_tint"]}" stroke="{p["primary"]}" stroke-width="1.3"/>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy + 4:.1f}" text-anchor="middle" fill="{p["selection_fg"]}" '
            f'font-family="IBM Plex Mono, monospace" font-size="11" font-weight="600">{cl}</text>'
        )
        parts.append("</svg>")
        out = Path(path)
        out.write_text("\n".join(parts), encoding="utf-8")
        return out

    def _save_svg_dialog(self) -> None:
        if not self._interactions:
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
        self.export_svg_btn.setIcon(svg_icon("download", color=p["muted"], size=13, theme=self._theme))
        self.canvas.set_theme(self._theme)
