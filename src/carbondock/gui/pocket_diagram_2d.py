"""2D radial binding-pocket environment diagram with SVG export."""

from __future__ import annotations

import html
import math
from pathlib import Path
from typing import Any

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

from carbondock.chemistry.filters import _load_rdkit_mol
from carbondock.chemistry.pockets import PocketInfo
from carbondock.chemistry.sequence_pocket import extract_pocket_residues
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import DockingBox
from carbondock.gui.icons import svg_icon
from carbondock.gui.molecule_2d_preview import _render_mol_png
from carbondock.gui.theme import get_palette, normalize_theme


_ROLE_SHORT: dict[str, str] = {
    "polar": "Polar",
    "charged_pos": "Pos (+)",
    "charged_neg": "Neg (−)",
    "hydrophobic": "Hyd.",
    "aromatic": "Arom.",
    "special": "Backbone",
}


def _role_colors(role: str, theme: str) -> tuple[str, str, str]:
    """Return (bg, border, text) colors for a residue role bucket."""
    p = get_palette(theme)
    if role == "polar":
        return p["primary_tint"], p["primary"], p["selection_fg"]
    if role == "charged_pos":
        return p["info_bg"], p["info"], p["on_info"]
    if role == "charged_neg":
        if theme == "dark":
            return "#2D1B3D", "#A78BFA", "#DDD6FE"
        return "#F3E8FF", "#7E22CE", "#581C87"
    if role in ("hydrophobic", "aromatic"):
        return p["warning_bg"], p["warning"], p["on_warning"]
    return p["surface_container"], p["outline"], p["text"]


def _spread_angles(items: list[dict[str, Any]]) -> list[float]:
    """Ensure radial residue pills keep clean non-overlapping angular separation."""
    n = len(items)
    if n == 0:
        return []
    indexed = sorted(enumerate(items), key=lambda kv: float(kv[1].get("angle_rad", 0.0)))
    step = (2.0 * math.pi) / n
    out = [0.0] * n
    start = float(indexed[0][1].get("angle_rad", -math.pi * 0.5))
    for slot, (orig_idx, _item) in enumerate(indexed):
        out[orig_idx] = start + slot * step
    return out


class _PocketDiagramCanvas(QWidget):
    """Custom QPainter radial pocket environment diagram."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._residues: list[dict[str, Any]] = []
        self._center_label = "Pocket"
        self._ligand_pm: QPixmap | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, dict[str, Any]]] = []
        self.setMinimumHeight(200)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def set_data(
        self,
        residues: list[dict[str, Any]],
        *,
        center_label: str = "Pocket",
        ligand_pm: QPixmap | None = None,
    ) -> None:
        self._residues = list(residues)
        self._center_label = center_label or "Pocket"
        self._ligand_pm = ligand_pm
        self.update()

    def set_selected(self, chain: str, resi: int) -> None:
        self._selected = (str(chain or ""), int(resi))
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(p["surface_bg"]))
        self._hit_boxes = []

        w = max(240, self.width())
        h = max(180, self.height())
        cx, cy = w * 0.5, h * 0.5

        if not self._residues:
            painter.setPen(QColor(p["muted"]))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select or compute a pocket / box to view 2D environment.")
            painter.end()
            return

        rx = max(72.0, min(w * 0.36, 175.0))
        ry = max(54.0, min(h * 0.34, 88.0))

        # Dashed pocket boundary ellipse
        dash_pen = QPen(QColor(p["border"]), 1.3, Qt.PenStyle.DashLine)
        painter.setPen(dash_pen)
        painter.setBrush(QColor(p["subtle_bg"]))
        painter.drawEllipse(QPointF(cx, cy), rx, ry)

        # Central ligand depiction or label badge
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(116, int(rx * 0.95))
            lh = min(78, int(ry * 0.95))
            scaled = self._ligand_pm.scaled(lw, lh, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            frame_rect = QRectF(cx - scaled.width() * 0.5 - 6, cy - scaled.height() * 0.5 - 6, scaled.width() + 12, scaled.height() + 12)
            painter.setPen(QPen(QColor(p["border_soft"]), 1.0))
            painter.setBrush(QColor("#0F1419" if self._theme == "dark" else "#FFFFFF"))
            painter.drawRoundedRect(frame_rect, 8, 8)
            painter.drawPixmap(int(cx - scaled.width() * 0.5), int(cy - scaled.height() * 0.5), scaled)
        else:
            badge_rect = QRectF(cx - 46, cy - 18, 92, 36)
            painter.setPen(QPen(QColor(p["primary"]), 1.6))
            painter.setBrush(QColor(p["primary_tint"]))
            painter.drawRoundedRect(badge_rect, 8, 8)
            font_c = QFont("IBM Plex Mono")
            font_c.setPixelSize(11)
            font_c.setBold(True)
            painter.setFont(font_c)
            painter.setPen(QColor(p["selection_fg"]))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, self._center_label[:12])

        # Surrounding radial residue pills
        angles = _spread_angles(self._residues)
        pill_w = 82.0
        pill_h = 30.0
        font_top = QFont("IBM Plex Mono")
        font_top.setPixelSize(10)
        font_top.setBold(True)
        font_sub = QFont("IBM Plex Sans")
        font_sub.setPixelSize(9)

        for res, ang in zip(self._residues, angles):
            px = cx + math.cos(ang) * (rx + 18.0)
            py = cy + math.sin(ang) * (ry + 16.0)
            px = max(pill_w * 0.5 + 6, min(w - pill_w * 0.5 - 6, px))
            py = max(pill_h * 0.5 + 6, min(h - pill_h * 0.5 - 6, py))
            rect = QRectF(px - pill_w * 0.5, py - pill_h * 0.5, pill_w, pill_h)

            bg_hex, bd_hex, fg_hex = _role_colors(str(res.get("role", "polar")), self._theme)
            is_sel = (str(res["chain"]), int(res["resi"])) == self._selected

            # Subtle connector spoke
            painter.setPen(QPen(QColor(bd_hex), 1.0, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(cx, cy), QPointF(px, py))

            painter.setPen(QPen(QColor(p["primary"] if is_sel else bd_hex), 2.2 if is_sel else 1.2))
            painter.setBrush(QColor(bg_hex))
            painter.drawRoundedRect(rect, 12, 12)

            painter.setFont(font_top)
            painter.setPen(QColor(fg_hex))
            top_rect = QRectF(rect.left() + 4, rect.top() + 2, rect.width() - 8, 14)
            painter.drawText(top_rect, Qt.AlignmentFlag.AlignCenter, f"{res['resn']}{res['resi']}")

            painter.setFont(font_sub)
            sub_rect = QRectF(rect.left() + 4, rect.top() + 15, rect.width() - 8, 13)
            role_lbl = _ROLE_SHORT.get(str(res.get("role", "")), "Pocket")
            dist_lbl = f"{res['distance']:.1f} Å"
            painter.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, f"{role_lbl} · {dist_lbl}")

            self._hit_boxes.append((rect, res))

        painter.end()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for rect, res in self._hit_boxes:
                if rect.contains(pos):
                    chain = str(res["chain"])
                    resi = int(res["resi"])
                    resn = str(res["resn"])
                    self._selected = (chain, resi)
                    self.update()
                    self.residue_clicked.emit(chain, resi, resn)
                    break
        super().mouseReleaseEvent(event)


class PocketDiagram2DWidget(QFrame):
    """2D Pocket Environment Diagram with SVG export (zero inline QSS)."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_pocket_diagram")
        self._theme = "light"
        self._residues: list[dict[str, Any]] = []
        self._center_label = "Pocket"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QFrame(self)
        hdr.setProperty("inspector_header", True)
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(10, 6, 10, 6)
        h_lay.setSpacing(8)
        title = QLabel("2D Pocket Environment", hdr)
        title.setProperty("role", "step_title")
        h_lay.addWidget(title)
        h_lay.addStretch(1)

        self.summary_lbl = QLabel("No pocket", hdr)
        self.summary_lbl.setProperty("pill", "neutral")
        self.summary_lbl.setProperty("mono", True)
        h_lay.addWidget(self.summary_lbl)

        self.export_svg_btn = QPushButton("Export SVG", hdr)
        self.export_svg_btn.setObjectName("pocket_2d_btn_svg")
        self.export_svg_btn.setProperty("header_btn", "ghost")
        self.export_svg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        h_lay.addWidget(self.export_svg_btn)
        root.addWidget(hdr)

        self.canvas = _PocketDiagramCanvas(self)
        root.addWidget(self.canvas, 1)

        self.canvas.residue_clicked.connect(self.residue_clicked.emit)
        self.export_svg_btn.clicked.connect(self._save_svg_dialog)
        self.apply_theme("light")

    def set_pocket_context(
        self,
        info: StructureInfo | None,
        *,
        box: DockingBox | None = None,
        pocket: PocketInfo | None = None,
        ligand_label: str = "",
        ref_ligand_path: Path | None = None,
    ) -> None:
        center: tuple[float, float, float] | None = None
        size: tuple[float, float, float] | None = None
        if box is not None and box.center is not None:
            center = box.center
            size = box.size
        elif pocket is not None:
            center = pocket.center
            size = pocket.recommended_box_size or pocket.dimensions

        if info is None or center is None:
            self._residues = []
            self._center_label = ligand_label or "Pocket"
            self.canvas.set_data([], center_label=self._center_label, ligand_pm=None)
            self.summary_lbl.setText("No pocket")
            return

        self._residues = extract_pocket_residues(info, center, size=size, cutoff=6.5, max_residues=10)
        self._center_label = ligand_label or (f"Pocket {pocket.pocket_id}" if pocket is not None else "Box Center")

        lig_pm: QPixmap | None = None
        if ref_ligand_path is not None and ref_ligand_path.is_file():
            mol = _load_rdkit_mol(ref_ligand_path, None)
            if mol is not None:
                png_bytes = _render_mol_png(mol, 220, 150, dark=(self._theme == "dark"))
                if png_bytes:
                    lig_pm = QPixmap.fromImage(QImage.fromData(png_bytes))

        self.canvas.set_data(self._residues, center_label=self._center_label, ligand_pm=lig_pm)
        if size is not None:
            self.summary_lbl.setText(f"{len(self._residues)} res · {size[0]:.0f}×{size[1]:.0f}×{size[2]:.0f} Å")
        else:
            self.summary_lbl.setText(f"{len(self._residues)} res")

    def export_svg(self, path: Path | str) -> Path:
        """Write a clean standalone SVG representation of the 2D pocket environment diagram."""
        p = get_palette(self._theme)
        w, h = 520, 260
        cx, cy = w * 0.5, h * 0.5
        rx, ry = 160.0, 82.0
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
            f'<rect width="{w}" height="{h}" fill="{p["surface_bg"]}"/>',
            f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{p["subtle_bg"]}" '
            f'stroke="{p["border"]}" stroke-width="1.5" stroke-dasharray="5 4"/>',
        ]
        angles = _spread_angles(self._residues)
        for res, ang in zip(self._residues, angles):
            px = max(48.0, min(w - 48.0, cx + math.cos(ang) * (rx + 18.0)))
            py = max(22.0, min(h - 22.0, cy + math.sin(ang) * (ry + 16.0)))
            bg_hex, bd_hex, fg_hex = _role_colors(str(res.get("role", "polar")), self._theme)
            lbl = html.escape(f"{res['resn']}{res['resi']}")
            sub = html.escape(f"{_ROLE_SHORT.get(str(res.get('role', '')), 'Pocket')} · {res['distance']:.1f} Å")
            parts.append(
                f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{px:.1f}" y2="{py:.1f}" '
                f'stroke="{bd_hex}" stroke-width="1" stroke-dasharray="2 2"/>'
            )
            parts.append(
                f'<rect x="{px - 44:.1f}" y="{py - 16:.1f}" width="88" height="32" rx="12" '
                f'fill="{bg_hex}" stroke="{bd_hex}" stroke-width="1.3"/>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{fg_hex}" '
                f'font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">{lbl}</text>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py + 10:.1f}" text-anchor="middle" fill="{fg_hex}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="8">{sub}</text>'
            )

        cl = html.escape(self._center_label[:16])
        parts.append(
            f'<rect x="{cx - 52:.1f}" y="{cy - 18:.1f}" width="104" height="36" rx="8" '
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
        if not self._residues:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export 2D Pocket Diagram",
            "pocket_environment_2d.svg",
            "SVG Images (*.svg)",
        )
        if path_str:
            self.export_svg(path_str)

    def clear(self) -> None:
        self.set_pocket_context(None)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.export_svg_btn.setIcon(svg_icon("download", color=p["muted"], size=13, theme=self._theme))
        self.canvas.set_theme(self._theme)
