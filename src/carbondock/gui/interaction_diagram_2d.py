"""LigPlot-style 2D PLIP/ProLIF protein-ligand interaction diagram with SVG export."""

from __future__ import annotations

import html
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPen, QPixmap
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


class _InteractionCanvas(QWidget):
    """Custom QPainter LigPlot-style 2D protein-ligand interaction canvas."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._interactions: list[InteractionRecord] = []
        self._ligand_label = "Ligand"
        self._ligand_pm: QPixmap | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, InteractionRecord]] = []
        self.setMinimumHeight(200)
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

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(p["surface_bg"]))
        self._hit_boxes = []

        w = max(260, self.width())
        h = max(180, self.height())
        cx, cy = w * 0.5, h * 0.5

        if not self._interactions:
            painter.setPen(QColor(p["muted"]))
            painter.drawText(
                self.rect().adjusted(16, 16, -16, -16),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Run PLIP / ProLIF on a docked pose to render 2D interaction labels.",
            )
            painter.end()
            return

        # Central ligand depiction or fallback badge
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(132, int(w * 0.30))
            lh = min(84, int(h * 0.38))
            scaled = self._ligand_pm.scaled(lw, lh, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            frame_rect = QRectF(cx - scaled.width() * 0.5 - 6, cy - scaled.height() * 0.5 - 6, scaled.width() + 12, scaled.height() + 12)
            painter.setPen(QPen(QColor(p["border"]), 1.1))
            painter.setBrush(QColor("#0F1419" if self._theme == "dark" else "#FFFFFF"))
            painter.drawRoundedRect(frame_rect, 8, 8)
            painter.drawPixmap(int(cx - scaled.width() * 0.5), int(cy - scaled.height() * 0.5), scaled)
        else:
            badge_rect = QRectF(cx - 56, cy - 20, 112, 40)
            painter.setPen(QPen(QColor(p["primary"]), 1.6))
            painter.setBrush(QColor(p["primary_tint"]))
            painter.drawRoundedRect(badge_rect, 8, 8)
            f_c = QFont("IBM Plex Mono")
            f_c.setPixelSize(11)
            f_c.setBold(True)
            painter.setFont(f_c)
            painter.setPen(QColor(p["selection_fg"]))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, self._ligand_label[:14])

        # Place interaction residue cards evenly around ellipse
        n = len(self._interactions)
        rx = max(112.0, min(w * 0.37, 170.0))
        ry = max(72.0, min(h * 0.38, 102.0))
        card_w = 96.0
        card_h = 32.0

        f_top = QFont("IBM Plex Mono")
        f_top.setPixelSize(10)
        f_top.setBold(True)
        f_sub = QFont("IBM Plex Sans")
        f_sub.setPixelSize(9)
        f_dist = QFont("IBM Plex Mono")
        f_dist.setPixelSize(9)

        for idx, inter in enumerate(self._interactions):
            ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / n
            px = max(card_w * 0.5 + 8, min(w - card_w * 0.5 - 8, cx + math.cos(ang) * rx))
            py = max(card_h * 0.5 + 8, min(h - card_h * 0.5 - 8, cy + math.sin(ang) * ry))
            col_hex = ic.get(inter.kind, p["primary"])
            col = QColor(col_hex)

            # Styled connector line from ligand perimeter toward card center
            start = QPointF(cx + math.cos(ang) * 44.0, cy + math.sin(ang) * 32.0)
            end = QPointF(px, py)
            painter.setPen(QPen(col, 1.8, _kind_pen_style(inter.kind)))
            painter.drawLine(start, end)

            # Distance pill placed halfway between ligand perimeter and card edge
            card_edge = QPointF(px - math.cos(ang) * 36.0, py - math.sin(ang) * 18.0)
            mx = (start.x() + card_edge.x()) * 0.5
            my = (start.y() + card_edge.y()) * 0.5
            dist_rect = QRectF(mx - 19, my - 8, 38, 16)
            painter.setPen(QPen(col, 0.9))
            painter.setBrush(QColor(p["surface_bg"]))
            painter.drawRoundedRect(dist_rect, 3, 3)
            painter.setFont(f_dist)
            painter.setPen(col)
            painter.drawText(dist_rect, Qt.AlignmentFlag.AlignCenter, f"{inter.distance:.1f} Å")

            # Residue card
            rect = QRectF(px - card_w * 0.5, py - card_h * 0.5, card_w, card_h)
            resi_int = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else -1
            is_sel = (inter.res_chain, resi_int) == self._selected
            painter.setPen(QPen(col, 2.2 if is_sel else 1.3))
            painter.setBrush(QColor(p["surface_container"] if self._theme == "dark" else p["subtle_bg"]))
            painter.drawRoundedRect(rect, 6, 6)

            painter.setFont(f_top)
            painter.setPen(QColor(p["text"]))
            painter.drawText(
                QRectF(rect.left() + 4, rect.top() + 2, rect.width() - 8, 15),
                Qt.AlignmentFlag.AlignCenter,
                f"{inter.res_type}{inter.res_nr} ({inter.res_chain})",
            )
            painter.setFont(f_sub)
            painter.setPen(col)
            painter.drawText(
                QRectF(rect.left() + 4, rect.top() + 16, rect.width() - 8, 13),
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
    """2D LigPlot-style PLIP/ProLIF interaction diagram widget with SVG export."""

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

        legend = QLabel("--- H-Bond   ··· Hydrophobic   -·- π-Stack / Salt", footer)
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
        self._interactions = _dedupe_interactions(report, max_items=10)
        self._ligand_label = (ligand.name if ligand is not None else (report.ligand_name if report else "Ligand"))
        if pose_id is not None:
            self._ligand_label = f"{self._ligand_label}"

        lig_pm: QPixmap | None = None
        if ligand is not None:
            mol = _load_rdkit_mol(ligand)
            if mol is not None:
                png_bytes = _render_mol_png(mol, 260, 170, dark=(self._theme == "dark"))
                if png_bytes:
                    lig_pm = QPixmap.fromImage(QImage.fromData(png_bytes))
        self.canvas.set_data(self._interactions, ligand_label=self._ligand_label, ligand_pm=lig_pm)

    def export_svg(self, path: Path | str) -> Path:
        """Write a clean standalone SVG of the 2D PLIP/ProLIF interaction diagram."""
        p = get_palette(self._theme)
        ic = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
        w, h = 540, 260
        cx, cy = w * 0.5, h * 0.5
        rx, ry = 185.0, 92.0
        parts: list[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
            f'<rect width="{w}" height="{h}" fill="{p["surface_bg"]}"/>',
        ]
        n = len(self._interactions)
        for idx, inter in enumerate(self._interactions):
            ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / max(1, n)
            px = max(56.0, min(w - 56.0, cx + math.cos(ang) * rx))
            py = max(24.0, min(h - 24.0, cy + math.sin(ang) * ry))
            col = ic.get(inter.kind, p["primary"])
            dash = "4 3" if inter.kind in ("hbond", "water_bridge") else ("2 3" if inter.kind == "hydrophobic" else "5 2 1 2")
            mx, my = (cx + px) * 0.5, (cy + py) * 0.5
            res_lbl = html.escape(f"{inter.res_type}{inter.res_nr} ({inter.res_chain})")
            kind_lbl = html.escape(_KIND_LABELS.get(inter.kind, inter.kind))
            parts.append(
                f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{px:.1f}" y2="{py:.1f}" '
                f'stroke="{col}" stroke-width="1.8" stroke-dasharray="{dash}"/>'
            )
            parts.append(
                f'<rect x="{mx - 19:.1f}" y="{my - 8:.1f}" width="38" height="16" rx="3" '
                f'fill="{p["surface_bg"]}" stroke="{col}" stroke-width="0.9"/>'
            )
            parts.append(
                f'<text x="{mx:.1f}" y="{my + 3:.1f}" text-anchor="middle" fill="{col}" '
                f'font-family="IBM Plex Mono, monospace" font-size="9">{inter.distance:.1f} Å</text>'
            )
            parts.append(
                f'<rect x="{px - 48:.1f}" y="{py - 16:.1f}" width="96" height="32" rx="6" '
                f'fill="{p["subtle_bg"]}" stroke="{col}" stroke-width="1.3"/>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{p["text"]}" '
                f'font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">{res_lbl}</text>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py + 10:.1f}" text-anchor="middle" fill="{col}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="8.5">{kind_lbl}</text>'
            )
        cl = html.escape(self._ligand_label[:18])
        parts.append(
            f'<rect x="{cx - 58:.1f}" y="{cy - 20:.1f}" width="116" height="40" rx="8" '
            f'fill="{p["primary_tint"]}" stroke="{p["primary"]}" stroke-width="1.6"/>'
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
