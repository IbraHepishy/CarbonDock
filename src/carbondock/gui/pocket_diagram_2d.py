"""Organic 2D radial binding-pocket diagram showing the real 2D ligand structure (no name square)."""

from __future__ import annotations

import html
import math
from pathlib import Path
import tempfile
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
from carbondock.core.models import DockingBox, LigandItem
from carbondock.gui.icons import svg_icon
from carbondock.gui.molecule_2d_preview import _load_rdkit_mol as _load_ligand_item_mol, _render_mol_png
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
    """Custom QPainter radial pocket diagram with floating transparent 2D ligand depiction."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._residues: list[dict[str, Any]] = []
        self._ligand_pm: QPixmap | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, dict[str, Any]]] = []
        self.setMinimumHeight(180)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def set_data(
        self,
        residues: list[dict[str, Any]],
        *,
        ligand_pm: QPixmap | None = None,
    ) -> None:
        self._residues = list(residues)
        self._ligand_pm = ligand_pm
        self.update()

    def set_selected(self, chain: str, resi: int) -> None:
        self._selected = (str(chain or ""), int(resi))
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        is_dark = self._theme == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(p["surface_bg"]))
        self._hit_boxes = []

        w = max(240, self.width())
        h = max(180, self.height())
        cx, cy = w * 0.5, h * 0.5

        if not self._residues:
            painter.setPen(QColor(p["muted"]))
            painter.drawText(
                self.rect().adjusted(16, 16, -16, -16),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Select or compute a pocket / box to view its 2D environment.",
            )
            painter.end()
            return

        rx = max(78.0, min(w * 0.35, 175.0))
        ry = max(56.0, min(h * 0.34, 92.0))

        # Soft concentric cavity contour halo (no harsh boxes!)
        outer_halo = QColor(p["primary"])
        outer_halo.setAlpha(14 if is_dark else 9)
        painter.setPen(QPen(QColor(p["border"]), 1.1, Qt.PenStyle.DashLine))
        painter.setBrush(outer_halo)
        painter.drawEllipse(QPointF(cx, cy), rx, ry)

        # Central transparent 2D Kekulé structure — NEVER a text name square!
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(156, int(rx * 1.25))
            lh = min(102, int(ry * 1.22))
            scaled = self._ligand_pm.scaled(
                lw,
                lh,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawPixmap(int(cx - scaled.width() * 0.5), int(cy - scaled.height() * 0.5), scaled)
        else:
            # Truly apo cavity: calm empty pocket contour ring + crosshair dot
            inner_col = QColor(p["primary"])
            inner_col.setAlpha(120)
            painter.setPen(QPen(inner_col, 1.3, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), min(28.0, rx * 0.32), min(22.0, ry * 0.32))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(inner_col)
            painter.drawEllipse(QPointF(cx, cy), 3.0, 3.0)

        # Surrounding radial full-capsule residue pills
        angles = _spread_angles(self._residues)
        pill_w = 88.0
        pill_h = 28.0
        font_top = QFont("IBM Plex Mono")
        font_top.setPixelSize(10)
        font_top.setBold(True)
        font_sub = QFont("IBM Plex Sans")
        font_sub.setPixelSize(8)

        for res, ang in zip(self._residues, angles):
            px = cx + math.cos(ang) * (rx + 18.0)
            py = cy + math.sin(ang) * (ry + 16.0)
            px = max(pill_w * 0.5 + 6, min(w - pill_w * 0.5 - 6, px))
            py = max(pill_h * 0.5 + 6, min(h - pill_h * 0.5 - 6, py))
            rect = QRectF(px - pill_w * 0.5, py - pill_h * 0.5, pill_w, pill_h)

            role = str(res.get("role", "polar"))
            bg_hex, bd_hex, fg_hex = _role_colors(role, self._theme)
            bd_col = QColor(bd_hex)
            is_sel = (str(res["chain"]), int(res["resi"])) == self._selected

            # Soft capsule pill — pocket residue membership only (no interaction/distance lines)
            fill_col = QColor(bg_hex)
            fill_col.setAlpha(215 if is_dark else 235)
            painter.setPen(QPen(QColor(p["primary"] if is_sel else bd_hex), 2.1 if is_sel else 1.15))
            painter.setBrush(fill_col)
            painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)

            # Role accent dot on left
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bd_col)
            painter.drawEllipse(QPointF(rect.left() + 9, rect.center().y()), 2.8, 2.8)

            painter.setFont(font_top)
            painter.setPen(QColor(fg_hex))
            painter.drawText(
                QRectF(rect.left() + 15, rect.top() + 1, rect.width() - 20, 14),
                Qt.AlignmentFlag.AlignCenter,
                f"{res['resn']}{res['resi']}",
            )
            painter.setFont(font_sub)
            role_lbl = _ROLE_SHORT.get(role, "Pocket")
            painter.drawText(
                QRectF(rect.left() + 15, rect.top() + 14, rect.width() - 20, 12),
                Qt.AlignmentFlag.AlignCenter,
                f"Chain {res['chain']} · {role_lbl}",
            )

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
    """Organic 2D Pocket Environment Diagram with transparent RDKit ligand structure & SVG export."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_pocket_diagram")
        self._theme = "light"
        self._residues: list[dict[str, Any]] = []
        self._last_info: StructureInfo | None = None
        self._last_box: DockingBox | None = None
        self._last_pocket: PocketInfo | None = None
        self._last_ref_path: Path | None = None
        self._last_fallback_lig: LigandItem | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QFrame(self)
        hdr.setProperty("inspector_header", True)
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(10, 5, 10, 5)
        h_lay.setSpacing(8)
        title = QLabel("2D Pocket", hdr)
        title.setProperty("role", "step_title")
        h_lay.addWidget(title)
        h_lay.addStretch(1)

        self.summary_lbl = QLabel("Empty", hdr)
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

    def _resolve_ligand_mol(
        self,
        info: StructureInfo | None,
        box: DockingBox | None,
        ref_ligand_path: Path | None,
        fallback_ligand: LigandItem | None,
    ):
        """Resolve an RDKit molecule for the pocket center (never falls back to a text box)."""
        if ref_ligand_path is not None and ref_ligand_path.is_file():
            mol = _load_rdkit_mol(ref_ligand_path, None)
            if mol is not None:
                return mol
        if info is not None and box is not None and box.selection:
            try:
                with tempfile.TemporaryDirectory() as td:
                    tmp_pdb = Path(td) / "pocket_het.pdb"
                    info.extract_het_ligand(box.selection, tmp_pdb)
                    if tmp_pdb.is_file():
                        mol = _load_rdkit_mol(tmp_pdb, None)
                        if mol is not None:
                            return mol
            except Exception:  # noqa: BLE001
                pass
        if fallback_ligand is not None:
            return _load_ligand_item_mol(fallback_ligand)
        return None

    def set_pocket_context(
        self,
        info: StructureInfo | None,
        *,
        box: DockingBox | None = None,
        pocket: PocketInfo | None = None,
        ligand_label: str = "",
        ref_ligand_path: Path | None = None,
        fallback_ligand: LigandItem | None = None,
    ) -> None:
        _ = ligand_label  # Intentionally never drawn as a central text box
        self._last_info = info
        self._last_box = box
        self._last_pocket = pocket
        self._last_ref_path = ref_ligand_path
        self._last_fallback_lig = fallback_ligand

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
            self.canvas.set_data([], ligand_pm=None)
            self.summary_lbl.setText("No pocket")
            return

        extracted = extract_pocket_residues(
            info,
            center,
            size=size,
            cutoff=6.5,
            strict_box=(size is not None),
            max_residues=24 if (pocket is not None and pocket.residues) else 12,
        )
        if pocket is not None and pocket.residues:
            wanted = {str(r).strip().upper() for r in pocket.residues if str(r).strip()}
            matched = [
                r
                for r in extracted
                if f"{r['chain']}:{r['resn']}:{r['resi']}".upper() in wanted
                or f"{r['resn']}{r['resi']}:{r['chain']}".upper() in wanted
                or f"{r['resn']}{r['resi']}".upper() in wanted
            ]
            self._residues = (matched or extracted)[:12]
        else:
            self._residues = extracted[:12]
        mol = self._resolve_ligand_mol(info, box, ref_ligand_path, fallback_ligand)
        lig_pm: QPixmap | None = None
        if mol is not None:
            png_bytes = _render_mol_png(mol, 300, 195, dark=(self._theme == "dark"), transparent=True)
            if png_bytes:
                lig_pm = QPixmap.fromImage(QImage.fromData(png_bytes))

        self.canvas.set_data(self._residues, ligand_pm=lig_pm)
        if size is not None:
            self.summary_lbl.setText(f"{len(self._residues)} res")
            self.summary_lbl.setToolTip(f"{len(self._residues)} residues inside {size[0]:.0f}×{size[1]:.0f}×{size[2]:.0f} Å box")
        else:
            self.summary_lbl.setText(f"{len(self._residues)} res")
            self.summary_lbl.setToolTip(f"{len(self._residues)} residues inside pocket")

    def export_svg(self, path: Path | str) -> Path:
        """Write a clean standalone SVG of residues inside the pocket (no distances or interaction lines)."""
        p = get_palette(self._theme)
        w, h = 540, 270
        cx, cy = w * 0.5, h * 0.5
        rx, ry = 165.0, 84.0
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
            f'<rect width="{w}" height="{h}" fill="{p["surface_bg"]}"/>',
            f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{p["primary"]}" fill-opacity="0.05" '
            f'stroke="{p["border"]}" stroke-width="1.2" stroke-dasharray="5 4"/>',
        ]
        angles = _spread_angles(self._residues)
        for res, ang in zip(self._residues, angles):
            px = max(48.0, min(w - 48.0, cx + math.cos(ang) * (rx + 18.0)))
            py = max(22.0, min(h - 22.0, cy + math.sin(ang) * (ry + 16.0)))
            bg_hex, bd_hex, fg_hex = _role_colors(str(res.get("role", "polar")), self._theme)
            lbl = html.escape(f"{res['resn']}{res['resi']}")
            sub = html.escape(f"Chain {res['chain']} · {_ROLE_SHORT.get(str(res.get('role', '')), 'Pocket')}")
            parts.append(
                f'<rect x="{px - 44:.1f}" y="{py - 14:.1f}" width="88" height="28" rx="14" '
                f'fill="{bg_hex}" stroke="{bd_hex}" stroke-width="1.2"/>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py - 1:.1f}" text-anchor="middle" fill="{fg_hex}" '
                f'font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">{lbl}</text>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py + 10:.1f}" text-anchor="middle" fill="{fg_hex}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="8">{sub}</text>'
            )

        # Clean empty cavity ring (no name rectangle!)
        parts.append(
            f'<ellipse cx="{cx}" cy="{cy}" rx="28" ry="22" fill="none" stroke="{p["primary"]}" '
            f'stroke-width="1.2" stroke-dasharray="2 3" stroke-opacity="0.5"/>'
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
        if self._last_info is not None:
            self.set_pocket_context(
                self._last_info,
                box=self._last_box,
                pocket=self._last_pocket,
                ref_ligand_path=self._last_ref_path,
                fallback_ligand=self._last_fallback_lig,
            )
