"""Persistent right-hand context-aware 3D (top) + 2D (bottom) Molecular Inspector."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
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
from carbondock.gui.evidence_panel import EvidenceProfileWidget
from carbondock.gui.interaction_diagram_2d import InteractionDiagram2DWidget
from carbondock.gui.molecule_2d_preview import LigandPreviewWidget
from carbondock.gui.pocket_diagram_2d import PocketDiagram2DWidget
from carbondock.gui.sequence_viewer import SequenceViewerWidget
from carbondock.gui.theme import INTERACTION_COLORS, normalize_theme
from carbondock.gui.viewer_3d import Embedded3DViewerWidget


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
    """Right lateral column stacking the shared 3Dmol.js viewport over context-aware 2D views."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("right_molecular_inspector")
        self.setProperty("inspector_panel", True)
        self.setMinimumWidth(440)
        self._theme = "light"
        self._viewer_3d: Embedded3DViewerWidget | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.vertical_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.vertical_splitter.setChildrenCollapsible(False)

        # Top: Shared 3Dmol.js Viewport Host
        self.top_3d_card = QFrame(self.vertical_splitter)
        self.top_3d_card.setObjectName("inspector_top_3d")
        t_lay = QVBoxLayout(self.top_3d_card)
        t_lay.setContentsMargins(0, 0, 0, 0)
        t_lay.setSpacing(0)

        hdr_3d = QFrame(self.top_3d_card)
        hdr_3d.setProperty("inspector_3d_header", True)
        h3_lay = QHBoxLayout(hdr_3d)
        h3_lay.setContentsMargins(10, 5, 10, 5)
        h3_lay.setSpacing(6)
        dot = QLabel(hdr_3d)
        dot.setFixedSize(8, 8)
        dot.setProperty("dot", "success")
        h3_lay.addWidget(dot)
        self.title_3d_lbl = QLabel("3Dmol.js · Molecular Viewport", hdr_3d)
        self.title_3d_lbl.setProperty("role", "inspector_3d_title")
        h3_lay.addWidget(self.title_3d_lbl, 1)
        t_lay.addWidget(hdr_3d)

        self.viewer_3d_host = QWidget(self.top_3d_card)
        self._viewer_host_lay = QVBoxLayout(self.viewer_3d_host)
        self._viewer_host_lay.setContentsMargins(0, 0, 0, 0)
        self._viewer_host_lay.setSpacing(0)
        t_lay.addWidget(self.viewer_3d_host, 1)

        # Bottom: Context-Aware 2D Stack
        self.bottom_2d_card = QFrame(self.vertical_splitter)
        self.bottom_2d_card.setObjectName("inspector_bottom_2d")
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
        rh_lay.setContentsMargins(8, 5, 8, 5)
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
        r2_lay.addWidget(r2_hdr)

        self.results_2d_inner = QStackedWidget(self.results_2d_page)
        self.interaction_diagram = InteractionDiagram2DWidget(self.results_2d_inner)
        self.evidence_panel = EvidenceProfileWidget(self.results_2d_inner)
        self.results_2d_inner.addWidget(self.interaction_diagram)
        self.results_2d_inner.addWidget(self.evidence_panel)
        r2_lay.addWidget(self.results_2d_inner, 1)
        self.stack_2d.addWidget(self.results_2d_page)

        b_lay.addWidget(self.stack_2d, 1)

        self.vertical_splitter.addWidget(self.top_3d_card)
        self.vertical_splitter.addWidget(self.bottom_2d_card)
        self.vertical_splitter.setStretchFactor(0, 5)
        self.vertical_splitter.setStretchFactor(1, 5)
        root.addWidget(self.vertical_splitter, 1)

        # Signals
        self.btn_tab_2d_inter.clicked.connect(lambda: self.results_2d_inner.setCurrentIndex(0))
        self.btn_tab_6d_ev.clicked.connect(lambda: self.results_2d_inner.setCurrentIndex(1))
        self.sequence_viewer.residue_clicked.connect(self.residue_clicked.emit)
        self.pocket_diagram.residue_clicked.connect(self.residue_clicked.emit)
        self.interaction_diagram.residue_clicked.connect(self.residue_clicked.emit)

        self.apply_theme("light")

    def mount_3d_viewer(self, viewer: Embedded3DViewerWidget) -> None:
        """Adopt the single shared Embedded3DViewerWidget (zero duplicate WebEngine instances)."""
        self._viewer_3d = viewer
        if viewer.parent() is not self.viewer_3d_host:
            viewer.setParent(self.viewer_3d_host)
        if self._viewer_host_lay.indexOf(viewer) < 0:
            self._viewer_host_lay.addWidget(viewer, 1)
        viewer.show()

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
            self.title_3d_lbl.setText("3Dmol.js · Active Pose + PLIP 3D")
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
        box_for_2d = DockingBox(mode=active_box.mode, center=center, size=size, selection=active_box.selection) if (active_box and center) else None
        self.pocket_diagram.set_pocket_context(
            info,
            box=box_for_2d,
            pocket=pocket,
            ligand_label=label,
            ref_ligand_path=ref_p,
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
        self.sequence_viewer.apply_theme(self._theme)
        self.ligand_2d_preview.set_theme(self._theme)
        self.pocket_diagram.apply_theme(self._theme)
        self.interaction_diagram.apply_theme(self._theme)
        self.evidence_panel.apply_theme(self._theme)
