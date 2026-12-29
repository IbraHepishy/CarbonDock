"""Closable, resizable, redistributable 3D + 2D Molecular Inspector (Right/Left/Bottom/Float)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.plip_models import PLIPReport
from carbondock.chemistry.pockets import PocketInfo
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import DockingBox, LigandItem, PoseResult, Project
from carbondock.gui.results.evidence_panel import EvidenceProfileWidget
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.viewers.interaction_diagram_2d import InteractionDiagram2DWidget
from carbondock.gui.viewers.molecule_2d_preview import LigandPreviewWidget
from carbondock.gui.viewers.pocket_diagram_2d import PocketDiagram2DWidget
from carbondock.gui.viewers.sequence_viewer import SequenceViewerWidget
from carbondock.gui.theme import INTERACTION_COLORS, get_palette, normalize_theme
from carbondock.gui.viewers.viewer_3d import Embedded3DViewerWidget


def serialize_plip_for_3d(report: PLIPReport | None, theme: str = "dark") -> list[dict[str, Any]]:
    """Convert PLIPReport interactions into compact labeled 3Dmol.js payloads."""
    if report is None:
        return []
    ic = INTERACTION_COLORS.get(normalize_theme(theme), INTERACTION_COLORS["dark"])
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for inter in sorted(report.all_interactions(), key=lambda i: (i.kind != "hbond", i.distance)):
        key = (inter.res_chain, inter.res_nr, inter.kind)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "chain": str(inter.res_chain),
                "resi": str(inter.res_nr),
                "resn": str(inter.res_type),
                "kind": str(inter.kind),
                "distance": round(float(inter.distance), 2),
                "label": f"{inter.res_type}{inter.res_nr} {inter.distance:.1f} Å",
                "color": ic.get(inter.kind, "#26B8A8"),
            }
        )
        if len(out) >= 12:
            break
    return out


class RightMolecularInspector(QFrame):
    """Redistributable inspector stacking the shared 3Dmol.js viewport & context-aware 2D views."""

    residue_clicked = Signal(str, int, str)
    dock_mode_requested = Signal(str)  # "right" | "left" | "bottom" | "float"
    inspector_closed_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("right_molecular_inspector")
        self.setProperty("inspector_panel", True)
        self.setMinimumWidth(340)
        self._theme = "light"
        self._viewer_3d: Embedded3DViewerWidget | None = None
        self._sized_once = False
        self._dock_mode = "right"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Slim auto-hiding restore strip when either 3D or 2D sub-panel is closed
        self.restore_bar = QFrame(self)
        self.restore_bar.setObjectName("inspector_restore_bar")
        self.restore_bar.setProperty("inspector_restore_bar", True)
        self.restore_bar.hide()
        rb_lay = QHBoxLayout(self.restore_bar)
        rb_lay.setContentsMargins(8, 3, 8, 3)
        rb_lay.setSpacing(6)
        self.btn_restore_3d = QPushButton("Show 3D Viewport", self.restore_bar)
        self.btn_restore_3d.setObjectName("inspector_btn_restore_3d")
        self.btn_restore_3d.setProperty("header_btn", "bordered")
        self.btn_restore_3d.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore_2d = QPushButton("Show 2D Panel", self.restore_bar)
        self.btn_restore_2d.setObjectName("inspector_btn_restore_2d")
        self.btn_restore_2d.setProperty("header_btn", "bordered")
        self.btn_restore_2d.setCursor(Qt.CursorShape.PointingHandCursor)
        rb_lay.addWidget(self.btn_restore_3d)
        rb_lay.addWidget(self.btn_restore_2d)
        rb_lay.addStretch(1)
        root.addWidget(self.restore_bar)

        self.vertical_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.vertical_splitter.setChildrenCollapsible(False)

        # Top: Shared 3Dmol.js Viewport Host (generous default height so never collapsed!)
        self.top_3d_card = QFrame(self.vertical_splitter)
        self.top_3d_card.setObjectName("inspector_top_3d")
        self.top_3d_card.setMinimumHeight(210)
        t_lay = QVBoxLayout(self.top_3d_card)
        t_lay.setContentsMargins(0, 0, 0, 0)
        t_lay.setSpacing(0)

        hdr_3d = QFrame(self.top_3d_card)
        hdr_3d.setProperty("inspector_3d_header", True)
        h3_lay = QHBoxLayout(hdr_3d)
        h3_lay.setContentsMargins(10, 4, 6, 4)
        h3_lay.setSpacing(5)
        dot = QLabel(hdr_3d)
        dot.setFixedSize(8, 8)
        dot.setProperty("dot", "success")
        h3_lay.addWidget(dot)
        self.title_3d_lbl = QLabel("3Dmol.js · Molecular Viewport", hdr_3d)
        self.title_3d_lbl.setProperty("role", "inspector_3d_title")
        h3_lay.addWidget(self.title_3d_lbl, 1)

        self.dock_pos_btn = QPushButton("", hdr_3d)
        self.dock_pos_btn.setObjectName("inspector_btn_dock_pos")
        self.dock_pos_btn.setProperty("inspector_3d_ctrl", True)
        self.dock_pos_btn.setFixedSize(22, 22)
        self.dock_pos_btn.setIconSize(QSize(13, 13))
        self.dock_pos_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dock_pos_btn.setToolTip("Move Inspector (Right / Left / Bottom / Float Window)")
        self.dock_menu = QMenu(self.dock_pos_btn)
        self.dock_pos_btn.setMenu(self.dock_menu)
        h3_lay.addWidget(self.dock_pos_btn)

        self.btn_close_3d = QPushButton("", hdr_3d)
        self.btn_close_3d.setObjectName("inspector_btn_close_3d")
        self.btn_close_3d.setProperty("inspector_3d_ctrl", True)
        self.btn_close_3d.setFixedSize(22, 22)
        self.btn_close_3d.setIconSize(QSize(13, 13))
        self.btn_close_3d.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_3d.setToolTip("Close 3D Viewport to free space for 2D")
        h3_lay.addWidget(self.btn_close_3d)

        self.btn_close_all = QPushButton("", hdr_3d)
        self.btn_close_all.setObjectName("inspector_btn_close_all")
        self.btn_close_all.setProperty("inspector_3d_ctrl", True)
        self.btn_close_all.setFixedSize(22, 22)
        self.btn_close_all.setIconSize(QSize(13, 13))
        self.btn_close_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_all.setToolTip("Hide Inspector panel")
        h3_lay.addWidget(self.btn_close_all)
        t_lay.addWidget(hdr_3d)

        self.viewer_3d_host = QWidget(self.top_3d_card)
        self.viewer_3d_host.setMinimumHeight(170)
        self._viewer_host_lay = QVBoxLayout(self.viewer_3d_host)
        self._viewer_host_lay.setContentsMargins(0, 0, 0, 0)
        self._viewer_host_lay.setSpacing(0)
        t_lay.addWidget(self.viewer_3d_host, 1)

        # Bottom: Context-Aware 2D Stack
        self.bottom_2d_card = QFrame(self.vertical_splitter)
        self.bottom_2d_card.setObjectName("inspector_bottom_2d")
        self.bottom_2d_card.setMinimumHeight(170)
        b_lay = QVBoxLayout(self.bottom_2d_card)
        b_lay.setContentsMargins(0, 0, 0, 0)
        b_lay.setSpacing(0)

        self.stack_2d = QStackedWidget(self.bottom_2d_card)
        self.stack_2d.setObjectName("inspector_2d_stack")

        # Page 0: Empty placeholder
        self.empty_lbl = QLabel("Load a receptor, ligand, pocket, or docking pose to inspect 3D && 2D views.", self.stack_2d)
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setProperty("role", "muted")
        self.stack_2d.addWidget(self.empty_lbl)

        # Page 1: Receptor 2D Sequence Viewer
        self.sequence_viewer = SequenceViewerWidget(self.stack_2d)
        self.stack_2d.addWidget(self.sequence_viewer)

        # Page 2: Ligand 2D Kekulé Structure
        self.ligand_2d_preview = LigandPreviewWidget(self.stack_2d, canvas_width=320, canvas_height=180)
        self.stack_2d.addWidget(self.ligand_2d_preview)

        # Page 3: Pocket 2D Environment Diagram
        self.pocket_diagram = PocketDiagram2DWidget(self.stack_2d)
        self.stack_2d.addWidget(self.pocket_diagram)

        # Page 4: Results 2D Interactions | 6-Dim Evidence Toggle
        self.results_2d_page = QWidget(self.stack_2d)
        r2_lay = QVBoxLayout(self.results_2d_page)
        r2_lay.setContentsMargins(0, 0, 0, 0)
        r2_lay.setSpacing(0)

        r2_hdr = QFrame(self.results_2d_page)
        r2_hdr.setProperty("inspector_header", True)
        rh_lay = QHBoxLayout(r2_hdr)
        rh_lay.setContentsMargins(8, 4, 6, 4)
        rh_lay.setSpacing(4)

        self._res_tab_group = QButtonGroup(self)
        self._res_tab_group.setExclusive(True)
        self.btn_tab_2d_inter = QPushButton("2D Interactions", r2_hdr)
        self.btn_tab_2d_inter.setObjectName("inspector_tab_2d_interactions")
        self.btn_tab_2d_inter.setProperty("inspector_tab", True)
        self.btn_tab_2d_inter.setCheckable(True)
        self.btn_tab_2d_inter.setChecked(True)
        self.btn_tab_2d_inter.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_tab_6d_ev = QPushButton("6-Dim Evidence", r2_hdr)
        self.btn_tab_6d_ev.setObjectName("inspector_tab_6d_evidence")
        self.btn_tab_6d_ev.setProperty("inspector_tab", True)
        self.btn_tab_6d_ev.setCheckable(True)
        self.btn_tab_6d_ev.setCursor(Qt.CursorShape.PointingHandCursor)

        self._res_tab_group.addButton(self.btn_tab_2d_inter)
        self._res_tab_group.addButton(self.btn_tab_6d_ev)
        rh_lay.addWidget(self.btn_tab_2d_inter)
        rh_lay.addWidget(self.btn_tab_6d_ev)
        rh_lay.addStretch(1)

        self.evidence_score_lbl = QLabel("", r2_hdr)
        self.evidence_score_lbl.setProperty("mono", True)
        self.evidence_score_lbl.setProperty("role", "muted")
        rh_lay.addWidget(self.evidence_score_lbl)

        self.btn_close_2d = QPushButton("", r2_hdr)
        self.btn_close_2d.setObjectName("inspector_btn_close_2d")
        self.btn_close_2d.setProperty("inspector_ctrl", True)
        self.btn_close_2d.setFixedSize(22, 22)
        self.btn_close_2d.setIconSize(QSize(13, 13))
        self.btn_close_2d.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_2d.setToolTip("Close 2D Panel to free space for 3D")
        rh_lay.addWidget(self.btn_close_2d)
        r2_lay.addWidget(r2_hdr)

        self.results_2d_inner = QStackedWidget(self.results_2d_page)
        self.interaction_diagram = InteractionDiagram2DWidget(self.results_2d_inner)
        self.evidence_panel = EvidenceProfileWidget(self.results_2d_inner)
        self.results_2d_inner.addWidget(self.interaction_diagram)
        self.results_2d_inner.addWidget(self.evidence_panel)
        r2_lay.addWidget(self.results_2d_inner, 1)
        self.stack_2d.addWidget(self.results_2d_page)

        # Dedicated small close bar for non-results 2D pages (Steps 3, 4-5, 6)
        self.btn_close_2d_alt = QPushButton("", self.bottom_2d_card)
        self.btn_close_2d_alt.setObjectName("inspector_btn_close_2d_alt")
        self.btn_close_2d_alt.setProperty("inspector_ctrl", True)
        self.btn_close_2d_alt.setFixedSize(22, 22)
        self.btn_close_2d_alt.setIconSize(QSize(13, 13))
        self.btn_close_2d_alt.setToolTip("Close 2D Panel to free space for 3D")
        self.btn_close_2d_alt.hide()

        b_lay.addWidget(self.stack_2d, 1)

        self.vertical_splitter.addWidget(self.top_3d_card)
        self.vertical_splitter.addWidget(self.bottom_2d_card)
        self.vertical_splitter.setStretchFactor(0, 5)
        self.vertical_splitter.setStretchFactor(1, 5)
        self.vertical_splitter.setSizes([420, 380])
        root.addWidget(self.vertical_splitter, 1)

        # Signals
        self.btn_tab_2d_inter.clicked.connect(lambda: self.results_2d_inner.setCurrentIndex(0))
        self.btn_tab_6d_ev.clicked.connect(lambda: self.results_2d_inner.setCurrentIndex(1))
        self.btn_close_3d.clicked.connect(lambda: self.set_subpanel_visible("3d", False))
        self.btn_close_2d.clicked.connect(lambda: self.set_subpanel_visible("2d", False))
        self.btn_close_2d_alt.clicked.connect(lambda: self.set_subpanel_visible("2d", False))
        self.btn_restore_3d.clicked.connect(lambda: self.set_subpanel_visible("3d", True))
        self.btn_restore_2d.clicked.connect(lambda: self.set_subpanel_visible("2d", True))
        self.btn_close_all.clicked.connect(self.inspector_closed_requested.emit)
        self.sequence_viewer.residue_clicked.connect(self.residue_clicked.emit)
        self.pocket_diagram.residue_clicked.connect(self.residue_clicked.emit)
        self.interaction_diagram.residue_clicked.connect(self.residue_clicked.emit)

        self._rebuild_dock_menu()
        self.apply_theme("light")

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if not self._sized_once:
            self._sized_once = True
            self._apply_balanced_splitter_sizes()

    def _apply_balanced_splitter_sizes(self) -> None:
        if self.vertical_splitter.orientation() == Qt.Orientation.Horizontal:
            total = max(600, self.width())
            self.vertical_splitter.setSizes([int(total * 0.50), int(total * 0.50)])
        else:
            total = max(480, self.height())
            self.vertical_splitter.setSizes([max(210, int(total * 0.52)), max(170, int(total * 0.48))])

    def _rebuild_dock_menu(self) -> None:
        self.dock_menu.clear()
        p = get_palette(self._theme)
        items = (
            ("right", "Dock Right", "dock-right"),
            ("left", "Dock Left", "dock-left"),
            ("bottom", "Dock Bottom (3D | 2D)", "dock-bottom"),
            ("float", "Float Window", "external-window"),
        )
        for key, label, icon_name in items:
            col = p["primary"] if self._dock_mode == key else p["muted"]
            act = self.dock_menu.addAction(svg_icon(icon_name, color=col, size=13, theme=self._theme), label)
            act.setCheckable(True)
            act.setChecked(self._dock_mode == key)
            act.triggered.connect(lambda _c=False, k=key: self.dock_mode_requested.emit(k))

    def set_dock_orientation(self, dock_mode: str) -> None:
        """Switch splitter axis when docked Bottom (horizontal 3D | 2D) vs Right/Left/Float."""
        mode = dock_mode if dock_mode in {"right", "left", "bottom", "float"} else "right"
        self._dock_mode = mode
        if mode == "bottom":
            self.vertical_splitter.setOrientation(Qt.Orientation.Horizontal)
            self.setMinimumWidth(0)
            self.setMinimumHeight(240)
            self.top_3d_card.setMinimumHeight(140)
            self.bottom_2d_card.setMinimumHeight(140)
        else:
            self.vertical_splitter.setOrientation(Qt.Orientation.Vertical)
            self.setMinimumWidth(340)
            self.setMinimumHeight(0)
            self.top_3d_card.setMinimumHeight(210)
            self.bottom_2d_card.setMinimumHeight(170)
        self._apply_balanced_splitter_sizes()
        self._rebuild_dock_menu()

    def set_subpanel_visible(self, which: str, visible: bool) -> None:
        """Show/hide the 3D or 2D sub-panel independently; auto-hide entire inspector if both closed."""
        show = bool(visible)
        if which == "3d":
            self.top_3d_card.setVisible(show)
        elif which == "2d":
            self.bottom_2d_card.setVisible(show)

        has_3d = not self.top_3d_card.isHidden()
        has_2d = not self.bottom_2d_card.isHidden()
        if not has_3d and not has_2d:
            # Re-arm both so reopening via StepperRail restores clean 3D+2D split
            self.top_3d_card.show()
            self.bottom_2d_card.show()
            self.restore_bar.hide()
            self.inspector_closed_requested.emit()
            return

        self.btn_restore_3d.setVisible(not has_3d)
        self.btn_restore_2d.setVisible(not has_2d)
        self.restore_bar.setVisible((not has_3d) or (not has_2d))
        if has_3d and has_2d:
            self._apply_balanced_splitter_sizes()

    def mount_3d_viewer(self, viewer: Embedded3DViewerWidget) -> None:
        """Adopt the single shared Embedded3DViewerWidget (zero duplicate WebEngine instances)."""
        self._viewer_3d = viewer
        if viewer.parent() is not self.viewer_3d_host:
            viewer.setParent(self.viewer_3d_host)
        if self._viewer_host_lay.indexOf(viewer) < 0:
            self._viewer_host_lay.addWidget(viewer, 1)
        viewer.show()
        self._apply_balanced_splitter_sizes()

    def set_step_mode(self, step_index: int) -> None:
        """Switch the 2D stack and 3D header to match the active Advanced step."""
        if step_index == 2:
            self.stack_2d.setCurrentIndex(1)
            self.title_3d_lbl.setText("3Dmol.js · Protein Structure")
            if self._viewer_3d is not None:
                self._viewer_3d.set_scene_mode("receptor")
        elif step_index in (3, 4):
            self.stack_2d.setCurrentIndex(2)
            self.title_3d_lbl.setText("3Dmol.js · Ligand Conformer")
            if self._viewer_3d is not None:
                self._viewer_3d.set_scene_mode("ligand")
        elif step_index == 5:
            self.stack_2d.setCurrentIndex(3)
            self.title_3d_lbl.setText("3Dmol.js · Search Box + Pocket")
            if self._viewer_3d is not None:
                self._viewer_3d.set_scene_mode("pocket")
        elif step_index == 7:
            self.stack_2d.setCurrentIndex(4)
            self.title_3d_lbl.setText("3Dmol.js · Active Pose + Interactions 3D")
            if self._viewer_3d is not None:
                self._viewer_3d.set_scene_mode("results")
        else:
            if self.stack_2d.currentIndex() == 0:
                self.title_3d_lbl.setText("3Dmol.js · Molecular Viewport")

    def show_receptor_context(
        self,
        project: Project | None,
        *,
        selected_chains: list[str] | None = None,
    ) -> None:
        self.set_step_mode(2)
        if project is None or project.target is None or not project.target.source_path:
            self.sequence_viewer.clear()
            if self._viewer_3d is not None:
                self._viewer_3d.clear()
            return
        src = Path(project.target.source_path)
        if not src.is_file():
            self.sequence_viewer.clear()
            return
        info = StructureInfo.from_cache(src)
        site_coords: list[tuple[float, float, float]] | None = None
        sel = project.reference_ligand_selection or project.target_box.selection
        if sel:
            try:
                site_coords = info.coords_for_selection(sel) or None
            except Exception:  # noqa: BLE001
                site_coords = None
        chains = selected_chains or (list(project.target.selected_chains) if project.target.selected_chains else None)
        self.sequence_viewer.set_structure(info, selected_chains=chains, site_coords=site_coords)
        rec_pdb = Path(project.target.prepared_pdb) if (project.target.prepared_pdb and Path(project.target.prepared_pdb).is_file()) else src
        ref_p = Path(project.reference_ligand) if (project.reference_ligand and Path(project.reference_ligand).is_file()) else None
        title = f"{project.target.name} Protein Structure"
        self.title_3d_lbl.setText(f"3Dmol.js · {title}")
        if self._viewer_3d is not None:
            self._viewer_3d.load_scene(rec_pdb, None, ref_path=ref_p, title=title, mode="receptor")

    def show_ligand_context(self, ligand: LigandItem | None) -> None:
        self.set_step_mode(3)
        self.ligand_2d_preview.set_ligand(ligand)
        if ligand is None:
            if self._viewer_3d is not None:
                self._viewer_3d.clear()
            return
        pose_file: Path | None = None
        for cand in (ligand.prepared_pdb, ligand.source_path, ligand.prepared_pdbqt):
            if cand and Path(cand).is_file():
                pose_file = Path(cand)
                break
        title = f"{ligand.name} ({ligand.id})"
        self.title_3d_lbl.setText(f"3Dmol.js · {title}")
        if self._viewer_3d is not None:
            self._viewer_3d.load_scene(None, pose_file, title=title, mode="ligand")

    def show_pocket_context(
        self,
        project: Project | None,
        *,
        box: DockingBox | None = None,
        pocket: PocketInfo | None = None,
        cocrystal_names: dict[str, str] | None = None,
    ) -> None:
        self.set_step_mode(5)
        if project is None or project.target is None or not project.target.source_path:
            self.pocket_diagram.clear()
            if self._viewer_3d is not None:
                self._viewer_3d.clear()
            return
        src = Path(project.target.source_path)
        if not src.is_file():
            self.pocket_diagram.clear()
            return
        info = StructureInfo.from_cache(src)
        active_box = box if (box is not None and box.center is not None) else project.target_box
        center = active_box.center if (active_box is not None and active_box.center is not None) else (pocket.center if pocket is not None else None)
        size = active_box.size if (active_box is not None and active_box.size is not None) else (
            (pocket.recommended_box_size or pocket.dimensions) if pocket is not None else None
        )
        if center is None and active_box is not None and active_box.selection:
            try:
                center = info.selection_center(active_box.selection)
            except Exception:  # noqa: BLE001
                center = None
        if center is None and info.protein_residues:
            coords = [
                (a.x, a.y, a.z)
                for key in info.protein_residues
                for a in info._residue_atoms.get(key, [])
                if not a.is_hydrogen
            ]
            if coords:
                n = float(len(coords))
                center = (
                    sum(c[0] for c in coords) / n,
                    sum(c[1] for c in coords) / n,
                    sum(c[2] for c in coords) / n,
                )
        if size is None and center is not None:
            size = (20.0, 20.0, 20.0)

        label = ""
        if active_box is not None and active_box.selection:
            parts = active_box.selection.split(":")
            res_code = parts[1].upper() if len(parts) >= 2 else active_box.selection
            pretty = (cocrystal_names or {}).get(res_code, "")
            label = pretty or res_code
        elif pocket is not None:
            label = f"Pocket {pocket.pocket_id}"

        ref_p = Path(project.reference_ligand) if (project.reference_ligand and Path(project.reference_ligand).is_file()) else None
        if ref_p is None:
            het_sel = ""
            if active_box is not None and active_box.selection and ":" in active_box.selection:
                het_sel = active_box.selection.strip()
            else:
                het_ligs = info.classify_hetatms(project.target.selected_chains or None)["ligands"]
                if not het_ligs and project.target.selected_chains:
                    het_ligs = info.classify_hetatms()["ligands"]
                if het_ligs:
                    het_sel = het_ligs[0].selection
            if het_sel:
                import tempfile

                safe_tag = het_sel.replace(":", "_").replace("/", "_")
                try:
                    preview_dir = project.receptors_dir
                    preview_dir.mkdir(parents=True, exist_ok=True)
                    cand_ref = preview_dir / f".pocket_preview_{safe_tag}.pdb"
                except Exception:  # noqa: BLE001
                    cand_ref = Path(tempfile.gettempdir()) / f"cd_pocket_het_{safe_tag}.pdb"
                try:
                    if not cand_ref.is_file() or cand_ref.stat().st_size == 0:
                        info.extract_het_ligand(het_sel, cand_ref)
                    if cand_ref.is_file() and cand_ref.stat().st_size > 0:
                        ref_p = cand_ref
                except Exception:  # noqa: BLE001
                    ref_p = None
        box_for_2d = DockingBox(mode=active_box.mode, center=center, size=size, selection=active_box.selection) if (active_box and center) else None
        fallback_lig = project.ligands[0] if project.ligands else None
        self.pocket_diagram.set_pocket_context(
            info,
            box=box_for_2d,
            pocket=pocket,
            ligand_label=label,
            ref_ligand_path=ref_p,
            fallback_ligand=fallback_lig,
        )
        rec_pdb = Path(project.target.prepared_pdb) if (project.target.prepared_pdb and Path(project.target.prepared_pdb).is_file()) else src
        box_payload = {"center": list(center), "size": list(size)} if (center and size) else None
        pk_payload = None
        if pocket is not None:
            rad = max(3.5, max(pocket.dimensions) * 0.35) if pocket.dimensions else 6.0
            pk_payload = {"center": list(pocket.center), "radius": rad}
        title = f"Search Box + {label or 'Pocket'}"
        self.title_3d_lbl.setText(f"3Dmol.js · {title}")
        if self._viewer_3d is not None:
            self._viewer_3d.load_scene(
                rec_pdb,
                None,
                ref_path=ref_p,
                title=title,
                mode="pocket",
                box=box_payload,
                pocket=pk_payload,
            )

    def show_results_context(
        self,
        project: Project | None,
        ligand: LigandItem | None,
        pose: PoseResult | None,
        report: PLIPReport | None,
    ) -> None:
        self.set_step_mode(7)
        self.interaction_diagram.set_interactions(ligand, report, pose_id=(pose.pose_id if pose else None))
        if ligand is None:
            self.evidence_panel.clear()
            self.evidence_score_lbl.setText("")
            return
        profile = build_compound_evidence(ligand, pose=pose, plip_report=report, project=project)
        self.evidence_panel.set_profile(profile)
        self.evidence_score_lbl.setText(f"{ligand.name[:12]}")
        title = f"{ligand.name}" + (f" · Pose #{pose.pose_id}" if pose else "")
        self.title_3d_lbl.setText(f"3Dmol.js · {title}")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.dock_pos_btn.setIcon(svg_icon("dock-right", color="#E2E8F0", size=13, theme="dark"))
        self.btn_close_3d.setIcon(svg_icon("x", color="#CBD5E1", size=13, theme="dark"))
        self.btn_close_all.setIcon(svg_icon("panel-close", color="#CBD5E1", size=13, theme="dark"))
        self.btn_close_2d.setIcon(svg_icon("x", color=p["muted"], size=13, theme=self._theme))
        self.btn_close_2d_alt.setIcon(svg_icon("x", color=p["muted"], size=13, theme=self._theme))
        self._rebuild_dock_menu()
        self.sequence_viewer.apply_theme(self._theme)
        self.ligand_2d_preview.set_theme(self._theme)
        self.pocket_diagram.apply_theme(self._theme)
        self.interaction_diagram.apply_theme(self._theme)
        self.evidence_panel.apply_theme(self._theme)
