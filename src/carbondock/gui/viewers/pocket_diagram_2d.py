"""Interactive, collision-free 2D radial binding-pocket diagram with draggable residues & SVG/PNG export."""

from __future__ import annotations

import html
import math
from pathlib import Path
import tempfile
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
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

from carbondock.chemistry.filters import _load_rdkit_mol
from carbondock.chemistry.pockets import PocketInfo
from carbondock.chemistry.sequence_pocket import extract_pocket_residues
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import DockingBox, LigandItem
from carbondock.gui.viewers.diagram_2d_utils import (
    export_canvas_png,
    render_hidpi_ligand_pixmap,
    render_ligand_svg_fragment,
    resolve_pill_collisions,
)
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.viewers.image_viewer_dialog import ImageViewerDialog
from carbondock.gui.viewers.molecule_2d_preview import _load_rdkit_mol as _load_ligand_item_mol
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


def _res_key(res: dict[str, Any]) -> str:
    return f"{res.get('chain', '')}:{res.get('resn', '')}:{res.get('resi', '')}"


class _PocketDiagramCanvas(QWidget):
    """Interactive QPainter radial pocket diagram with collision-free layout & draggable residues."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._residues: list[dict[str, Any]] = []
        self._ligand_pm: QPixmap | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, dict[str, Any]]] = []
        self._custom_offsets: dict[str, tuple[float, float]] = {}
        self._show_roles = True
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._drag_key: str | None = None
        self._drag_res: dict[str, Any] | None = None
        self._drag_start_pos = QPointF()
        self._drag_start_offset = (0.0, 0.0)
        self._panning = False
        self._pan_start_pos = QPointF()
        self._pan_start_val = QPointF()
        self._drag_moved = False
        self._last_positions: dict[str, tuple[float, float]] = {}
        self.setMinimumHeight(180)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def set_show_roles(self, show: bool) -> None:
        self._show_roles = bool(show)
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

    def set_data(
        self,
        residues: list[dict[str, Any]],
        *,
        ligand_pm: QPixmap | None = None,
    ) -> None:
        self._residues = list(residues)
        self._ligand_pm = ligand_pm
        valid_keys = {_res_key(r) for r in self._residues}
        self._custom_offsets = {k: v for k, v in self._custom_offsets.items() if k in valid_keys}
        self.update()

    def set_selected(self, chain: str, resi: int) -> None:
        self._selected = (str(chain or ""), int(resi))
        self.update()

    def _screen_to_world(self, pt: QPointF) -> QPointF:
        cx, cy = self.width() * 0.5, self.height() * 0.5
        wx = (pt.x() - cx - self._pan.x()) / self._zoom
        wy = (pt.y() - cy - self._pan.y()) / self._zoom
        return QPointF(wx, wy)

    def _compute_layout(self, w: float, h: float) -> tuple[float, float, list[tuple[float, float]]]:
        """Return (rx, ry, resolved_centers_relative_to_origin)."""
        rx = max(84.0, min(w * 0.35, 178.0))
        ry = max(62.0, min(h * 0.35, 98.0))
        pill_w = 92.0
        pill_h = 30.0 if self._show_roles else 22.0
        angles = _spread_angles(self._residues)
        raw_centers: list[tuple[float, float]] = []
        sizes: list[tuple[float, float]] = []
        for res, ang in zip(self._residues, angles):
            key = _res_key(res)
            if key in self._custom_offsets:
                raw_centers.append(self._custom_offsets[key])
            else:
                raw_centers.append((math.cos(ang) * (rx + 26.0), math.sin(ang) * (ry + 22.0)))
            sizes.append((pill_w, pill_h))

        # Only run collision resolution on auto-placed pills when nothing is being actively dragged
        if self._drag_key is None:
            half_w = max(w * 0.5, rx + 82.0)
            half_h = max(h * 0.5, ry + 54.0)
            excl = (-min(82.0, rx * 0.62), -min(52.0, ry * 0.62), min(82.0, rx * 0.62), min(52.0, ry * 0.62))
            auto_idx = [i for i, r in enumerate(self._residues) if _res_key(r) not in self._custom_offsets]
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
        return rx, ry, raw_centers

    def current_world_positions(self) -> dict[str, tuple[float, float]]:
        """Return residue key -> (dx, dy) coordinates for SVG export consistency."""
        return dict(self._last_positions)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        is_dark = self._theme == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor(p["surface_bg"]))
        self._hit_boxes = []
        self._last_positions = {}

        w = max(240.0, float(self.width()))
        h = max(180.0, float(self.height()))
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

        rx, ry, centers = self._compute_layout(w, h)
        pill_w = 92.0
        pill_h = 30.0 if self._show_roles else 22.0

        painter.save()
        painter.translate(cx + self._pan.x(), cy + self._pan.y())
        painter.scale(self._zoom, self._zoom)

        # Soft concentric cavity contour halo (no harsh boxes!)
        outer_halo = QColor(p["primary"])
        outer_halo.setAlpha(14 if is_dark else 9)
        painter.setPen(QPen(QColor(p["border"]), 1.1, Qt.PenStyle.DashLine))
        painter.setBrush(outer_halo)
        painter.drawEllipse(QPointF(0.0, 0.0), rx, ry)

        # Central transparent 2D Kekulé structure — NEVER a text name square!
        if self._ligand_pm is not None and not self._ligand_pm.isNull():
            lw = min(156, int(rx * 1.25))
            lh = min(102, int(ry * 1.22))
            dpr = max(1.0, self._ligand_pm.devicePixelRatio())
            scaled = self._ligand_pm.scaled(
                int(lw * dpr),
                int(lh * dpr),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            draw_w = scaled.width() / dpr
            draw_h = scaled.height() / dpr
            painter.drawPixmap(QRectF(-draw_w * 0.5, -draw_h * 0.5, draw_w, draw_h), scaled, QRectF(scaled.rect()))
        else:
            inner_col = QColor(p["primary"])
            inner_col.setAlpha(120)
            painter.setPen(QPen(inner_col, 1.3, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0.0, 0.0), min(28.0, rx * 0.32), min(22.0, ry * 0.32))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(inner_col)
            painter.drawEllipse(QPointF(0.0, 0.0), 3.0, 3.0)

        font_top = QFont("IBM Plex Mono")
        font_top.setPixelSize(10)
        font_top.setBold(True)
        font_sub = QFont("IBM Plex Sans")
        font_sub.setPixelSize(8)

        for res, (dx, dy) in zip(self._residues, centers):
            key = _res_key(res)
            self._last_positions[key] = (dx, dy)
            rect = QRectF(dx - pill_w * 0.5, dy - pill_h * 0.5, pill_w, pill_h)
            role = str(res.get("role", "polar"))
            bg_hex, bd_hex, fg_hex = _role_colors(role, self._theme)
            bd_col = QColor(bd_hex)
            is_sel = (str(res["chain"]), int(res["resi"])) == self._selected
            is_custom = key in self._custom_offsets

            fill_col = QColor(bg_hex)
            fill_col.setAlpha(220 if is_dark else 240)
            pen_w = 2.2 if is_sel else (1.5 if is_custom else 1.15)
            painter.setPen(QPen(QColor(p["primary"] if is_sel else bd_hex), pen_w))
            painter.setBrush(fill_col)
            painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bd_col)
            painter.drawEllipse(QPointF(rect.left() + 9, rect.center().y()), 2.8, 2.8)

            if self._show_roles:
                painter.setFont(font_top)
                painter.setPen(QColor(fg_hex))
                painter.drawText(
                    QRectF(rect.left() + 15, rect.top() + 2, rect.width() - 20, 14),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{res['resn']}{res['resi']}",
                )
                painter.setFont(font_sub)
                role_lbl = _ROLE_SHORT.get(role, "Pocket")
                painter.drawText(
                    QRectF(rect.left() + 15, rect.top() + 15, rect.width() - 20, 12),
                    Qt.AlignmentFlag.AlignCenter,
                    f"Chain {res['chain']} · {role_lbl}",
                )
            else:
                painter.setFont(font_top)
                painter.setPen(QColor(fg_hex))
                painter.drawText(
                    QRectF(rect.left() + 15, rect.top(), rect.width() - 20, rect.height()),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{res['resn']}{res['resi']} ({res['chain']})",
                )

            # Store hit box in widget screen coordinates
            sx0 = cx + self._pan.x() + rect.left() * self._zoom
            sy0 = cy + self._pan.y() + rect.top() * self._zoom
            self._hit_boxes.append(
                (QRectF(sx0, sy0, rect.width() * self._zoom, rect.height() * self._zoom), res)
            )

        painter.restore()
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            self._drag_moved = False
            for rect, res in reversed(self._hit_boxes):
                if rect.contains(pos):
                    key = _res_key(res)
                    self._drag_key = key
                    self._drag_res = res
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
                res = self._drag_res
                moved = self._drag_moved
                self._drag_key = None
                self._drag_res = None
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                if not moved and res is not None:
                    chain = str(res["chain"])
                    resi = int(res["resi"])
                    resn = str(res["resn"])
                    self._selected = (chain, resi)
                    self.update()
                    self.residue_clicked.emit(chain, resi, resn)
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
        step = 0.12 if event.angleDelta().y() > 0 else -0.12
        self.adjust_zoom(step)
        event.accept()


class PocketDiagram2DWidget(QFrame):
    """Interactive 2D Pocket Environment Diagram with draggable residues, zoom/pan, PNG & SVG export."""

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
        self._current_mol = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QFrame(self)
        hdr.setProperty("inspector_header", True)
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(8, 4, 8, 4)
        h_lay.setSpacing(4)
        title = QLabel("2D Pocket", hdr)
        title.setProperty("role", "step_title")
        h_lay.addWidget(title)

        self.summary_lbl = QLabel("Empty", hdr)
        self.summary_lbl.setProperty("pill", "neutral")
        self.summary_lbl.setProperty("mono", True)
        h_lay.addWidget(self.summary_lbl)
        h_lay.addStretch(1)

        self.zoom_out_btn = QPushButton("−", hdr)
        self.zoom_out_btn.setObjectName("pocket_2d_btn_zoom_out")
        self.zoom_out_btn.setProperty("header_btn", "ghost")
        self.zoom_out_btn.setFixedWidth(24)
        self.zoom_out_btn.setToolTip("Zoom out (scroll wheel)")

        self.zoom_in_btn = QPushButton("+", hdr)
        self.zoom_in_btn.setObjectName("pocket_2d_btn_zoom_in")
        self.zoom_in_btn.setProperty("header_btn", "ghost")
        self.zoom_in_btn.setFixedWidth(24)
        self.zoom_in_btn.setToolTip("Zoom in (scroll wheel)")

        self.reset_btn = QPushButton("Reset", hdr)
        self.reset_btn.setObjectName("pocket_2d_btn_reset")
        self.reset_btn.setProperty("header_btn", "ghost")
        self.reset_btn.setToolTip("Reset dragged residue positions, zoom, and pan")

        self.roles_btn = QPushButton("Roles", hdr)
        self.roles_btn.setObjectName("pocket_2d_btn_roles")
        self.roles_btn.setProperty("header_btn", "ghost")
        self.roles_btn.setCheckable(True)
        self.roles_btn.setChecked(True)
        self.roles_btn.setToolTip("Show or hide chemical role labels on residue pills")

        self.export_png_btn = QPushButton("PNG", hdr)
        self.export_png_btn.setObjectName("pocket_2d_btn_png")
        self.export_png_btn.setProperty("header_btn", "ghost")
        self.export_png_btn.setToolTip("Export high-resolution 2D pocket PNG")

        self.export_svg_btn = QPushButton("SVG", hdr)
        self.export_svg_btn.setObjectName("pocket_2d_btn_svg")
        self.export_svg_btn.setProperty("header_btn", "ghost")
        self.export_svg_btn.setToolTip("Export standalone 2D pocket SVG (honors custom layout)")

        self.open_viewer_btn = QPushButton(hdr)
        self.open_viewer_btn.setObjectName("pocket_2d_btn_open")
        self.open_viewer_btn.setProperty("header_btn", "ghost")
        self.open_viewer_btn.setFixedWidth(26)
        self.open_viewer_btn.setToolTip("Open full-size viewer (zoom & save)")

        for b in (
            self.zoom_out_btn,
            self.zoom_in_btn,
            self.reset_btn,
            self.roles_btn,
            self.export_png_btn,
            self.export_svg_btn,
            self.open_viewer_btn,
        ):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            h_lay.addWidget(b)
        root.addWidget(hdr)

        self.canvas = _PocketDiagramCanvas(self)
        self.canvas.setToolTip("Drag residue pills to rearrange • Drag background to pan • Scroll to zoom • Double-click to recenter")
        root.addWidget(self.canvas, 1)

        self.canvas.residue_clicked.connect(self.residue_clicked.emit)
        self.zoom_out_btn.clicked.connect(lambda: self.canvas.adjust_zoom(-0.2))
        self.zoom_in_btn.clicked.connect(lambda: self.canvas.adjust_zoom(0.2))
        self.reset_btn.clicked.connect(self.canvas.reset_layout)
        self.roles_btn.toggled.connect(self.canvas.set_show_roles)
        self.export_png_btn.clicked.connect(self._save_png_dialog)
        self.export_svg_btn.clicked.connect(self._save_svg_dialog)
        self.open_viewer_btn.clicked.connect(self.open_full_viewer)
        self.apply_theme("light")

    def _resolve_ligand_mol(
        self,
        info: StructureInfo | None,
        box: DockingBox | None,
        ref_ligand_path: Path | None,
        fallback_ligand: LigandItem | None,
    ):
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
        _ = ligand_label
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
        self._current_mol = mol
        lig_pm: QPixmap | None = None
        if mol is not None:
            pm = render_hidpi_ligand_pixmap(mol, 180, 120, dark=(self._theme == "dark"), transparent=True, dpr=2)
            if not pm.isNull():
                lig_pm = pm

        self.canvas.set_data(self._residues, ligand_pm=lig_pm)
        if size is not None:
            self.summary_lbl.setText(f"{len(self._residues)} res")
            self.summary_lbl.setToolTip(f"{len(self._residues)} residues inside {size[0]:.0f}×{size[1]:.0f}×{size[2]:.0f} Å box")
        else:
            self.summary_lbl.setText(f"{len(self._residues)} res")
            self.summary_lbl.setToolTip(f"{len(self._residues)} residues inside pocket")

    def build_svg_xml(self) -> str:
        """Build a high-resolution standalone SVG embedding real RDKit vector structure (no distance lines)."""
        p = get_palette(self._theme)
        w, h = 880.0, 520.0
        cx, cy = w * 0.5, h * 0.5
        rx, ry, centers = self.canvas._compute_layout(w, h)
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" width="{int(w)}" height="{int(h)}">',
            f'<rect width="{int(w)}" height="{int(h)}" fill="{p["surface_bg"]}"/>',
            f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{p["primary"]}" fill-opacity="0.05" '
            f'stroke="{p["border"]}" stroke-width="1.3" stroke-dasharray="6 4"/>',
        ]
        pill_w = 116.0
        pill_h = 34.0 if self.roles_btn.isChecked() else 26.0
        for res, (dx, dy) in zip(self._residues, centers):
            px = max(pill_w * 0.5 + 8.0, min(w - pill_w * 0.5 - 8.0, cx + dx))
            py = max(pill_h * 0.5 + 8.0, min(h - pill_h * 0.5 - 8.0, cy + dy))
            bg_hex, bd_hex, fg_hex = _role_colors(str(res.get("role", "polar")), self._theme)
            lbl = html.escape(f"{res['resn']}{res['resi']}")
            parts.append(
                f'<rect x="{px - pill_w * 0.5:.1f}" y="{py - pill_h * 0.5:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h * 0.5:.1f}" '
                f'fill="{bg_hex}" stroke="{bd_hex}" stroke-width="1.4"/>'
            )
            if self.roles_btn.isChecked():
                sub = html.escape(f"Chain {res['chain']} · {_ROLE_SHORT.get(str(res.get('role', '')), 'Pocket')}")
                parts.append(
                    f'<text x="{px:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{fg_hex}" '
                    f'font-family="IBM Plex Mono, monospace" font-size="11.5" font-weight="600">{lbl}</text>'
                )
                parts.append(
                    f'<text x="{px:.1f}" y="{py + 12:.1f}" text-anchor="middle" fill="{fg_hex}" '
                    f'font-family="IBM Plex Sans, sans-serif" font-size="9.5">{sub}</text>'
                )
            else:
                parts.append(
                    f'<text x="{px:.1f}" y="{py + 4:.1f}" text-anchor="middle" fill="{fg_hex}" '
                    f'font-family="IBM Plex Mono, monospace" font-size="11.5" font-weight="600">{lbl} ({html.escape(str(res["chain"]))})</text>'
                )

        mol_frag = render_ligand_svg_fragment(self._current_mol, 290, 190, dark=(self._theme == "dark"))
        if mol_frag:
            parts.append(
                f'<g transform="translate({cx - 145:.1f},{cy - 95:.1f})">'
                f"{mol_frag}</g>"
            )
        else:
            parts.append(
                f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="34" ry="26" fill="none" stroke="{p["primary"]}" '
                f'stroke-width="1.3" stroke-dasharray="3 3" stroke-opacity="0.5"/>'
            )
        parts.append("</svg>")
        return "\n".join(parts)

    def export_svg(self, path: Path | str) -> Path:
        """Write a high-resolution standalone SVG embedding real RDKit vector structure (no distance lines)."""
        out = Path(path)
        out.write_text(self.build_svg_xml(), encoding="utf-8")
        return out

    def create_viewer_dialog(self) -> ImageViewerDialog | None:
        if not self._residues and self._current_mol is None:
            return None
        return ImageViewerDialog(
            title="2D Binding Pocket Environment",
            svg_xml=self.build_svg_xml(),
            default_stem="pocket_environment_2d",
            theme=self._theme,
            parent=self,
        )

    def open_full_viewer(self) -> None:
        dlg = self.create_viewer_dialog()
        if dlg is not None:
            dlg.exec()

    def _save_png_dialog(self) -> None:
        if not self._residues:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export 2D Pocket PNG",
            "pocket_environment_2d.png",
            "PNG Images (*.png)",
        )
        if path_str:
            export_canvas_png(self.canvas, path_str, scale=2.0)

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
        self.export_svg_btn.setIcon(svg_icon("download", color=p["muted"], size=12, theme=self._theme))
        self.open_viewer_btn.setIcon(svg_icon("maximize", color=p["muted"], size=12, theme=self._theme))
        self.canvas.set_theme(self._theme)
        if self._last_info is not None:
            self.set_pocket_context(
                self._last_info,
                box=self._last_box,
                pocket=self._last_pocket,
                ref_ligand_path=self._last_ref_path,
                fallback_ligand=self._last_fallback_lig,
            )
