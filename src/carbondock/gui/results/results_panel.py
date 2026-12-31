"""Step 8 — Unified Single/Consensus Results Dashboard & Embedded Interactions Viewer."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QPushButton, QWidget

from carbondock.analysis.consensus import ConsensusLigandResult
from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.plip_models import PLIPReport, parse_plip_xml
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.analysis.prolif_service import (
    build_consensus_interaction_report,
    reconcile_interactions,
)
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import LigandItem, PoseResult, Project, sort_poses
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.results.results_export import ResultsExportController, _ExportOptionsDialog
from carbondock.gui.results.results_layout import build_results_tab_ui
from carbondock.gui.results.results_tables import (
    fit_table_columns,
    populate_interactions_table,
    populate_poses_table,
    populate_ranking_table,
)
from carbondock.gui.theme import get_palette, normalize_theme

if TYPE_CHECKING:
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (
        QButtonGroup,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QMenu,
        QSpinBox,
        QSplitter,
        QTableWidget,
        QTabWidget,
    )
    from carbondock.gui.results.admet_panel import ADMETPanel
    from carbondock.gui.results.evidence_panel import EvidenceProfileWidget
    from carbondock.gui.results.exports_panel import ExportsReproPanel
    from carbondock.gui.viewers.interaction_diagram_2d import InteractionDiagram2DWidget
    from carbondock.gui.viewers.molecule_2d_preview import LigandPreviewWidget
    from carbondock.gui.results.sar_panel import SARChartsPanel
    from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
    from carbondock.gui.viewers.viewer_3d import Embedded3DViewerWidget


class ResultsTab(QWidget):
    """Unified single/consensus multi-ligand ranking table, pose inspector, and interactions panel."""

    project_loaded = Signal(object)  # Project
    run_plip_pose_requested = Signal(object, int)  # (LigandItem, pose_id)
    run_plip_batch_requested = Signal(int)  # top_k_poses
    run_prolif_pose_requested = Signal(object, int)  # (LigandItem, pose_id)
    run_admet_requested = Signal()
    import_assays_requested = Signal(str)
    open_pymol_requested = Signal(object, list)  # (LigandItem, list[PoseResult])
    open_pymol_consensus_requested = Signal(object)  # LigandItem
    compute_redock_rmsd_requested = Signal()
    open_pymol_redock_requested = Signal(object, list)  # (LigandItem, list[PoseResult])
    new_docking_requested = Signal()
    pose_context_changed = Signal(object, object, object)  # (LigandItem | None, PoseResult | None, PLIPReport | None)
    install_component_requested = Signal(str)
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    if TYPE_CHECKING:
        load_btn: QPushButton
        save_btn: QPushButton
        export_btn: QPushButton
        export_html_btn: QPushButton
        repro_bundle_btn: QPushButton
        export_cit_btn: QPushButton
        redock_rmsd_btn: QPushButton
        pymol_align_btn: QPushButton
        pymol_overlay_btn: QPushButton
        pymol_btn: QPushButton
        toggle_3d_btn: QPushButton
        toggle_2d_btn: QPushButton
        basic_viz_splitter: QSplitter
        interaction_2d: InteractionDiagram2DWidget
        new_docking_btn: QPushButton
        inner_tabs: QTabWidget
        main_results_splitter: QSplitter
        ranking_page: QWidget
        consensus_bar: QHBoxLayout
        consensus_badge: QLabel
        redock_gate_badge: QLabel
        consensus_label: QLabel
        consensus_method_combo: QComboBox
        consensus_hint: QLabel
        pymol_menu_btn: QPushButton
        pymol_menu: QMenu
        _pymol_overlay_action: QAction
        toggle_details_btn: QPushButton
        ranking_table: QTableWidget
        preview_widget: LigandPreviewWidget
        pose_chip_bar: QFrame
        pose_chip_title: QLabel
        _pose_chip_host_lay: QHBoxLayout
        _pose_chip_group: QButtonGroup
        ranking_detail_splitter: QSplitter
        detail_splitter: QSplitter
        poses_box: QGroupBox
        pose_engine_label: QLabel
        pose_engine_combo: QComboBox
        poses_table: QTableWidget
        detail_tabs: QTabWidget
        interaction_source_combo: QComboBox
        plip_filter: QComboBox
        plip_pose_btn: QPushButton
        prolif_pose_btn: QPushButton
        plip_batch_spin: QSpinBox
        plip_batch_btn: QPushButton
        plip_summary_lbl: QLabel
        plip_table: QTableWidget
        evidence_panel: EvidenceProfileWidget
        viewer_3d: Embedded3DViewerWidget
        admet_panel: ADMETPanel
        sar_panel: SARChartsPanel
        exports_panel: ExportsReproPanel
        settings_panel: CollapsibleSettingsPanel
        plip_xlsx_cb: QCheckBox
        plip_xml_cb: QCheckBox
        plip_pse_cb: QCheckBox
        rmsd_cutoff_spin: QDoubleSpinBox
        prolif_preset_combo: QComboBox
        prolif_vicinity_spin: QDoubleSpinBox
        admet_backend_combo: QComboBox

    def __init__(self, parent: QWidget | None = None, config: CarbonDockConfig | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("results_panel")
        self._config = config or CarbonDockConfig()
        self._project: Project | None = None
        self._ranked_ligands: list[LigandItem] = []
        self._consensus_by_id: dict[str, ConsensusLigandResult] = {}
        self._current_ligand: LigandItem | None = None
        self._current_report: PLIPReport | None = None
        self._reports_cache: dict[tuple[str, int], PLIPReport] = {}
        self._prolif_cache: dict[tuple[str, int], PLIPReport] = {}
        self._reconciliation_cache: dict[tuple[str, int], dict[str, Any]] = {}
        self._active_engine_cols: list[str] = []
        self._pose_chips: list[QPushButton] = []
        self._theme = "light"
        self._exporter = ResultsExportController(self)

        build_results_tab_ui(self)
        self.apply_config(self._config)
        self.apply_theme("light")

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.plip_xlsx_cb.setChecked(cfg.plip.generate_xlsx)
        self.plip_xml_cb.setChecked(cfg.plip.generate_xml)
        self.plip_pse_cb.setChecked(cfg.plip.generate_pse)
        self.plip_batch_spin.setValue(max(1, cfg.plip.top_n_poses))
        self.rmsd_cutoff_spin.setValue(cfg.consensus.pose_rmsd_cutoff)
        idx_pp = self.prolif_preset_combo.findData(cfg.prolif.interaction_preset)
        self.prolif_preset_combo.setCurrentIndex(idx_pp if idx_pp >= 0 else 0)
        self.prolif_vicinity_spin.setValue(float(cfg.prolif.vicinity_cutoff))
        idx_ab = self.admet_backend_combo.findData(cfg.admet.backend)
        self.admet_backend_combo.setCurrentIndex(idx_ab if idx_ab >= 0 else 0)
        self.admet_panel.set_config(cfg)
        idx = self.consensus_method_combo.findData(cfg.consensus.method)
        if idx >= 0:
            self.consensus_method_combo.blockSignals(True)
            self.consensus_method_combo.setCurrentIndex(idx)
            self.consensus_method_combo.blockSignals(False)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.load_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.save_btn.setIcon(svg_icon("save", color=p["text"], size=14, theme=self._theme))
        self.export_btn.setIcon(svg_icon("export", color=p["primary_text"], size=14, theme=self._theme))
        self.export_html_btn.setIcon(svg_icon("export", color=p["primary"], size=14, theme=self._theme))
        self.pymol_btn.setIcon(svg_icon("eye", color=p["primary"], size=14, theme=self._theme))
        self.pymol_overlay_btn.setIcon(svg_icon("layers", color=p["primary"], size=14, theme=self._theme))
        self.pymol_align_btn.setIcon(svg_icon("sparkles", color=p["primary"], size=14, theme=self._theme))
        self.pymol_menu_btn.setIcon(svg_icon("eye", color=p["primary"], size=14, theme=self._theme))
        self.plip_pose_btn.setIcon(svg_icon("flask", color=p["primary_text"], size=14, theme=self._theme))
        self.new_docking_btn.setIcon(svg_icon("reset", color=p["danger"], size=14, theme=self._theme))
        self.preview_widget.set_theme(self._theme)
        self.viewer_3d.apply_theme(self._theme)
        self.interaction_2d.apply_theme(self._theme)
        self.evidence_panel.apply_theme(self._theme)
        self.admet_panel.apply_theme(self._theme)
        self.sar_panel.apply_theme(self._theme)
        self.exports_panel.apply_theme(self._theme)
        self.settings_panel.apply_theme(self._theme)
        if self._project is not None:
            sel_id = self._current_ligand.id if self._current_ligand else None
            self.refresh_ranking(select_ligand_id=sel_id)
        if self._current_report is not None:
            self._refresh_plip_table()

    def set_3d_viewer_visible(self, visible: bool) -> None:
        """Show or hide the right-side 3Dmol.js panel (used by Autopilot mode toggle)."""
        self.viewer_3d.setVisible(bool(visible))
        self.toggle_3d_btn.blockSignals(True)
        self.toggle_3d_btn.setChecked(bool(visible))
        self.toggle_3d_btn.blockSignals(False)
        self._sync_basic_viz_splitter()

    def set_2d_viewer_visible(self, visible: bool) -> None:
        """Show or hide the Basic-mode interactive 2D Interactions diagram."""
        self.interaction_2d.setVisible(bool(visible))
        self.toggle_2d_btn.blockSignals(True)
        self.toggle_2d_btn.setChecked(bool(visible))
        self.toggle_2d_btn.blockSignals(False)
        self._sync_basic_viz_splitter()

    def _sync_basic_viz_splitter(self) -> None:
        if not self.toggle_3d_btn.isVisible():
            self.basic_viz_splitter.hide()
            return
        any_on = self.toggle_3d_btn.isChecked() or self.toggle_2d_btn.isChecked()
        self.basic_viz_splitter.setVisible(any_on)

    def reclaim_3d_viewer(self) -> None:
        """Re-attach the shared 3Dmol.js viewer back into ResultsTab for Basic Autopilot."""
        if self.viewer_3d.parent() is not self.basic_viz_splitter:
            self.viewer_3d.setParent(self.basic_viz_splitter)
            self.basic_viz_splitter.insertWidget(0, self.viewer_3d)
            self.basic_viz_splitter.setStretchFactor(0, 3)
            self.basic_viz_splitter.setStretchFactor(1, 2)
        self.viewer_3d.set_scene_mode("results")

    def set_3d_toggle_available(self, enabled: bool) -> None:
        """Keep 3D/2D toggles in Basic Autopilot; hide mini 2D preview everywhere."""
        self.toggle_3d_btn.setVisible(bool(enabled))
        self.toggle_2d_btn.setVisible(bool(enabled))
        self.preview_widget.hide()
        if not enabled:
            self.interaction_2d.hide()
            self.basic_viz_splitter.hide()
            self.set_3d_viewer_visible(True)
        else:
            self._sync_basic_viz_splitter()

    def set_plip_running(self, running: bool, message: str | None = None) -> None:
        self.plip_pose_btn.setEnabled(not running)
        self.prolif_pose_btn.setEnabled(not running)
        self.plip_batch_btn.setEnabled(not running)
        if message is not None:
            self.plip_summary_lbl.setText(message)

    def set_admet_running(self, running: bool, message: str = "") -> None:
        self.admet_panel.set_admet_running(running, message)

    def set_project(self, project: Project | None) -> None:
        self._project = project
        self._reports_cache.clear()
        self._prolif_cache.clear()
        self._reconciliation_cache.clear()
        self._consensus_by_id.clear()
        self._current_ligand = None
        self._current_report = None
        self.poses_box.setTitle("Poses for Selected Ligand")
        self.set_plip_running(False)
        if project is not None:
            idx = self.consensus_method_combo.findData(project.consensus_method)
            if idx >= 0:
                self.consensus_method_combo.blockSignals(True)
                self.consensus_method_combo.setCurrentIndex(idx)
                self.consensus_method_combo.blockSignals(False)
        else:
            self.preview_widget.clear()
            self.viewer_3d.clear()
            self.interaction_2d.clear()
            self.evidence_panel.clear()
            self.plip_summary_lbl.setText("Select a pose to view or run PLIP / ProLIF interactions.")
        self.admet_panel.set_project(project)
        self.exports_panel.set_xlsx_available(_has_xlsxwriter())
        self.exports_panel.set_project(project, self._config)
        self.refresh_ranking()

    def set_consensus_method(self, method: str, rmsd_cutoff: float | None = None) -> None:
        idx = self.consensus_method_combo.findData(method)
        if idx >= 0:
            self.consensus_method_combo.blockSignals(True)
            self.consensus_method_combo.setCurrentIndex(idx)
            self.consensus_method_combo.blockSignals(False)
        if rmsd_cutoff is not None:
            self.rmsd_cutoff_spin.blockSignals(True)
            self.rmsd_cutoff_spin.setValue(float(rmsd_cutoff))
            self.rmsd_cutoff_spin.blockSignals(False)
        if self._project is not None:
            self._project.consensus_method = method
            self.refresh_ranking(
                select_ligand_id=self._current_ligand.id if self._current_ligand else None,
                recompute_rmsd=False,
            )

    def _on_consensus_method_changed(self) -> None:
        method = str(self.consensus_method_combo.currentData() or "ecr")
        if self._project is not None:
            self._project.consensus_method = method
            sel_id = self._current_ligand.id if self._current_ligand else None
            self.refresh_ranking(select_ligand_id=sel_id, recompute_rmsd=False)
            self.log_message.emit("info", f"Live re-ranked results using consensus method: {method.upper()}.")

    def _engine_names_for_project(self) -> list[str]:
        if self._project is None:
            return []
        names = [e.value for e in self._project.effective_engines()]
        for lig in self._project.ligands:
            for k in lig.engine_poses:
                if k not in names:
                    names.append(k)
        return names

    def _active_interaction_report(
        self,
        lig_id: str,
        pose_id: int,
    ) -> tuple[PLIPReport | None, dict[str, Any] | None]:
        key = (lig_id, pose_id)
        plip_rep = self._reports_cache.get(key)
        prolif_rep = self._prolif_cache.get(key)
        recon = self._reconciliation_cache.get(key)
        source = str(self.interaction_source_combo.currentData() or "plip")
        if source == "prolif":
            return prolif_rep, recon
        if source == "consensus":
            if plip_rep is not None and prolif_rep is not None:
                cons_rep, recon_now = build_consensus_interaction_report(plip_rep, prolif_rep)
                self._reconciliation_cache[key] = recon_now
                return cons_rep, recon_now
            return (plip_rep or prolif_rep), recon
        return plip_rep, recon

    def _on_interaction_source_changed(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses()
        pose = poses[0] if poses else self._current_ligand.best_target_pose
        if pose is None:
            return
        rep, _recon = self._active_interaction_report(self._current_ligand.id, pose.pose_id)
        if rep is not None:
            self._show_plip_report(rep)
        else:
            self._current_report = None
            src_lbl = self.interaction_source_combo.currentText()
            self.plip_summary_lbl.setText(
                f"No {src_lbl} report yet for {self._current_ligand.id} ({self._current_ligand.name}) pose {pose.pose_id}."
            )
            self._refresh_plip_table()
            self._update_viewer_and_evidence(self._current_ligand, pose=pose, plip_report=None)

    def register_prolif_report(self, report: PLIPReport) -> dict[str, Any] | None:
        key = (report.ligand_id, report.pose_id)
        self._prolif_cache[key] = report
        plip_rep = self._reports_cache.get(key)
        recon: dict[str, Any] | None = None
        if plip_rep is not None:
            recon = reconcile_interactions(plip_rep, report)
            self._reconciliation_cache[key] = recon
            if self._project is not None:
                lig = self._project.get_ligand(report.ligand_id)
                if lig is not None:
                    for pose in (*lig.target_poses, *(p for ep in lig.engine_poses.values() for p in ep)):
                        if pose.pose_id == report.pose_id:
                            pose.prolif_reconciliation = dict(recon)
        if self._current_ligand and self._current_ligand.id == report.ligand_id:
            self._populate_poses(self._current_ligand, select_pose_id=report.pose_id)
            active_rep, _ = self._active_interaction_report(report.ligand_id, report.pose_id)
            self._show_plip_report(active_rep or report)
        self.sar_panel.set_data(self._project, self._collect_all_interaction_reports())
        return recon

    def register_plip_report(self, report: PLIPReport) -> None:
        key = (report.ligand_id, report.pose_id)
        self._reports_cache[key] = report
        prolif_rep = self._prolif_cache.get(key)
        if prolif_rep is not None:
            recon = reconcile_interactions(report, prolif_rep)
            self._reconciliation_cache[key] = recon
            if self._project is not None:
                lig = self._project.get_ligand(report.ligand_id)
                if lig is not None:
                    for pose in (*lig.target_poses, *(p for ep in lig.engine_poses.values() for p in ep)):
                        if pose.pose_id == report.pose_id:
                            pose.prolif_reconciliation = dict(recon)
        prev_lig_id = self._current_ligand.id if self._current_ligand else None
        selected_poses = self._selected_poses()
        prev_pose_id = selected_poses[0].pose_id if selected_poses else None

        self.refresh_ranking(select_ligand_id=prev_lig_id or report.ligand_id, recompute_rmsd=False)
        if self._current_ligand and self._current_ligand.id == report.ligand_id:
            self._populate_poses(self._current_ligand, select_pose_id=report.pose_id)
            active_rep, _ = self._active_interaction_report(report.ligand_id, report.pose_id)
            self._show_plip_report(active_rep or report)
        elif self._current_ligand and prev_pose_id is not None:
            self._populate_poses(self._current_ligand, select_pose_id=prev_pose_id)

    def sync_ligand_names(self, project: Project | None) -> None:
        """Propagate renamed ligand labels into cached reports, ranking table, ADMET, and SAR views."""
        if project is None:
            return
        for cache in (self._reports_cache, self._prolif_cache):
            for (lig_id, _pid), rep in cache.items():
                lig = project.get_ligand(lig_id)
                if lig is not None:
                    rep.ligand_name = lig.name
        if self._current_report is not None:
            cur_lig = project.get_ligand(self._current_report.ligand_id)
            if cur_lig is not None:
                self._current_report.ligand_name = cur_lig.name
        if self._project is project:
            sel_id = self._current_ligand.id if self._current_ligand is not None else None
            self.refresh_ranking(select_ligand_id=sel_id, recompute_rmsd=False)
            self.sar_panel.set_data(project, self._collect_all_interaction_reports())
            if hasattr(self, "admet_panel"):
                self.admet_panel.set_project(project)

    def refresh_ranking(
        self,
        select_ligand_id: str | None = None,
        *,
        recompute_rmsd: bool = True,
    ) -> None:
        populate_ranking_table(self, select_ligand_id=select_ligand_id, recompute_rmsd=recompute_rmsd)

    _fit_columns = staticmethod(fit_table_columns)

    def _update_viewer_and_evidence(
        self,
        lig: LigandItem | None,
        pose: PoseResult | None = None,
        plip_report: PLIPReport | None = None,
    ) -> None:
        if lig is None:
            self.viewer_3d.clear()
            self.interaction_2d.clear()
            self.evidence_panel.clear()
            self.pose_context_changed.emit(None, None, None)
            return
        active_pose = pose or (self._selected_poses()[0] if self._selected_poses() else lig.best_target_pose)
        active_rep = plip_report
        recon: dict[str, Any] | None = None
        if active_pose is not None:
            cached_rep, recon = self._active_interaction_report(lig.id, active_pose.pose_id)
            if active_rep is None:
                active_rep = cached_rep
        profile = build_compound_evidence(
            lig,
            pose=active_pose,
            plip_report=active_rep,
            project=self._project,
            prolif_reconciliation=recon,
        )
        self.evidence_panel.set_profile(profile)

        rec_pdb: Path | None = None
        ref_file: Path | None = None
        if self._project is not None:
            if self._project.target is not None:
                cand = self._project.target.prepared_pdb or self._project.target.source_path
                if cand and Path(cand).is_file():
                    rec_pdb = Path(cand)
            if self._project.reference_ligand and Path(self._project.reference_ligand).is_file():
                ref_file = Path(self._project.reference_ligand)

        pose_file: Path | None = None
        if active_pose is not None:
            for cand in (active_pose.sdf_path, active_pose.pdb_path):
                if cand and Path(cand).is_file():
                    pose_file = Path(cand)
                    break

        consensus_files: list[Path | str] = []
        if len(lig.engine_poses) >= 2:
            for eng_name in lig.engine_poses:
                ep = lig.best_pose_for_engine(eng_name)
                if ep is None:
                    continue
                for cand in (ep.sdf_path, ep.pdb_path):
                    if cand and Path(cand).is_file():
                        if pose_file is None or Path(cand) != pose_file:
                            consensus_files.append(Path(cand))
                        break

        from carbondock.gui.viewers.right_inspector import serialize_plip_for_3d

        inter_payload = serialize_plip_for_3d(active_rep, theme=self._theme)
        title = f"{lig.name} ({lig.id})"
        if active_pose is not None:
            title += f" • Pose #{active_pose.pose_id} ({active_pose.affinity_kcal:.2f} kcal/mol)"
        self.viewer_3d.load_scene(
            rec_pdb,
            pose_file,
            ref_path=ref_file,
            consensus_poses=consensus_files,
            interactions=inter_payload,
            title=title,
            mode="results",
        )
        self.interaction_2d.set_interactions(
            lig,
            active_rep,
            pose_id=active_pose.pose_id if active_pose is not None else None,
        )
        self.pose_context_changed.emit(lig, active_pose, active_rep)

    def _on_plip_row_selected(self) -> None:
        rows = self.plip_table.selectionModel().selectedRows()
        if not rows:
            self.viewer_3d.highlight_interaction(None)
            return
        cell = self.plip_table.item(rows[0].row(), 0)
        inter = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        if inter is None:
            return
        self.viewer_3d.highlight_interaction(
            {
                "chain": str(getattr(inter, "res_chain", "")),
                "resi": str(getattr(inter, "res_nr", "")),
                "resn": str(getattr(inter, "res_type", "")),
                "kind": str(getattr(inter, "kind", "")),
                "label": f"{getattr(inter, 'res_type', '')}{getattr(inter, 'res_nr', '')} ({getattr(inter, 'kind', '')})",
            }
        )

    def _on_ligand_selected(self) -> None:
        rows = self.ranking_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.ranking_table.item(rows[0].row(), 0)
        lig = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        if isinstance(lig, LigandItem):
            self._current_ligand = lig
            self.preview_widget.set_ligand(lig)
            self.admet_panel.set_selected_ligand(lig)
            self.sar_panel.set_selected_ligand(lig)
            self._sync_pose_engine_combo(lig)
            self._populate_poses(self._current_ligand)
            self._update_viewer_and_evidence(lig)

    def _sync_pose_engine_combo(self, lig: LigandItem) -> None:
        prev = self.pose_engine_combo.currentText()
        eng_keys = list(lig.engine_poses.keys())
        self.pose_engine_combo.blockSignals(True)
        self.pose_engine_combo.clear()
        for k in eng_keys:
            self.pose_engine_combo.addItem(k)
        if prev and prev in eng_keys:
            self.pose_engine_combo.setCurrentText(prev)
        self.pose_engine_combo.blockSignals(False)

    def _on_pose_engine_changed(self) -> None:
        if self._current_ligand is not None:
            self._populate_poses(self._current_ligand)

    def _active_poses_for_ligand(self, lig: LigandItem) -> list[PoseResult]:
        if lig.engine_poses and self.pose_engine_combo.count() > 0:
            eng = self.pose_engine_combo.currentText()
            if eng in lig.engine_poses:
                return sort_poses(lig.engine_poses[eng])
        return sort_poses(lig.target_poses)

    def _rebuild_pose_chips(self, lig: LigandItem, poses: list[PoseResult], active_pose_id: int | None = None) -> None:
        for btn in self._pose_chips:
            self._pose_chip_group.removeButton(btn)
            self._pose_chip_host_lay.removeWidget(btn)
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()
        self._pose_chips.clear()
        self.pose_chip_title.setText(f"Poses · {lig.name[:16]}:")
        for pose in poses[:8]:
            lbl = f"#{pose.pose_id} ({pose.affinity_kcal:.1f}"
            if pose.cnn_score is not None:
                lbl += f" · {pose.cnn_score:.2f}"
            lbl += ")"
            chip = QPushButton(lbl, self.pose_chip_bar)
            chip.setObjectName(f"results_pose_chip_{pose.pose_id}")
            chip.setProperty("pose_chip", True)
            chip.setCheckable(True)
            chip.setChecked(active_pose_id == pose.pose_id)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, pid=pose.pose_id: self._select_pose_by_id(pid))
            self._pose_chip_group.addButton(chip)
            self._pose_chip_host_lay.addWidget(chip)
            self._pose_chips.append(chip)

    def _select_pose_by_id(self, pose_id: int) -> None:
        for row in range(self.poses_table.rowCount()):
            cell = self.poses_table.item(row, 0)
            row_pose = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
            if isinstance(row_pose, PoseResult) and row_pose.pose_id == pose_id:
                self.poses_table.selectRow(row)
                break

    def _populate_poses(self, lig: LigandItem, select_pose_id: int | None = None) -> None:
        populate_poses_table(self, lig, select_pose_id=select_pose_id)

    def _selected_poses(self) -> list[PoseResult]:
        selected: list[PoseResult] = []
        for idx in self.poses_table.selectionModel().selectedRows():
            cell = self.poses_table.item(idx.row(), 0)
            if cell is not None:
                pose = cell.data(Qt.ItemDataRole.UserRole)
                if isinstance(pose, PoseResult):
                    selected.append(pose)
        return selected

    def _on_pose_selected(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses()
        if not poses:
            return
        pose = poses[0]
        for chip in self._pose_chips:
            chip.setChecked(chip.objectName() == f"results_pose_chip_{pose.pose_id}")
        cached = self._reports_cache.get((self._current_ligand.id, pose.pose_id))
        if cached is not None:
            active_rep, _ = self._active_interaction_report(self._current_ligand.id, pose.pose_id)
            self._show_plip_report(active_rep or cached)
            return
        if pose.plip_report_path and Path(pose.plip_report_path).is_file():
            rep = parse_plip_xml(
                pose.plip_report_path,
                ligand_id=self._current_ligand.id,
                ligand_name=self._current_ligand.name,
                receptor_name=self._project.target.name if (self._project and self._project.target) else "",
                pose_id=pose.pose_id,
            )
            self._reports_cache[(self._current_ligand.id, pose.pose_id)] = rep
            self._show_plip_report(rep)
        else:
            self._current_report = None
            self.plip_summary_lbl.setText(
                f"No PLIP report yet for {self._current_ligand.id} ({self._current_ligand.name}) pose {pose.pose_id}. "
                "Click 'Run PLIP (Selected Pose)'."
            )
            self._refresh_plip_table()
            self._update_viewer_and_evidence(self._current_ligand, pose=pose, plip_report=None)

    def _show_plip_report(self, report: PLIPReport) -> None:
        self._current_report = report
        c = report.total_counts()
        lig_label = f"{report.ligand_id} ({report.ligand_name})" if report.ligand_id else report.ligand_name
        self.plip_summary_lbl.setText(
            f"{lig_label} (Pose {report.pose_id}): Total={c['total']} | "
            f"H-Bonds={c['hbonds']} | Hydrophobic={c['hydrophobics']} | "
            f"pi-Stack={c['pistacks']} | Salt={c['sbridges']} | Metal={c['metal']}"
        )
        self._refresh_plip_table()
        if self._project is not None:
            self.exports_panel.set_project(
                self._project,
                self._config,
                reports=self._collect_all_interaction_reports(),
            )
        if self._current_ligand is not None:
            poses = self._selected_poses()
            self._update_viewer_and_evidence(
                self._current_ligand,
                pose=poses[0] if poses else None,
                plip_report=report,
            )

    def _refresh_plip_table(self) -> None:
        populate_interactions_table(self)

    def _emit_run_plip_pose(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses()
        pose_id = poses[0].pose_id if poses else 1
        self.run_plip_pose_requested.emit(self._current_ligand, pose_id)

    def _emit_run_prolif_pose(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses()
        pose_id = poses[0].pose_id if poses else 1
        self.run_prolif_pose_requested.emit(self._current_ligand, pose_id)

    def _emit_open_pymol(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses() or self._active_poses_for_ligand(self._current_ligand)[:1]
        self.open_pymol_requested.emit(self._current_ligand, poses)

    def _emit_open_pymol_redock(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses() or self._active_poses_for_ligand(self._current_ligand)[:1]
        self.open_pymol_redock_requested.emit(self._current_ligand, poses)

    def _emit_open_pymol_consensus(self) -> None:
        if self._current_ligand is not None:
            self.open_pymol_consensus_requested.emit(self._current_ligand)

    def _export_repro_bundle(self) -> None:
        self._exporter.export_repro_bundle()

    def _load_project_dialog(self) -> None:
        self._exporter.load_project_dialog()

    def _save_project(self) -> None:
        self._exporter.save_project()

    def _save_as_default(self) -> None:
        self._exporter.save_as_default()

    def _collect_all_plip_reports(self) -> list[PLIPReport]:
        return self._exporter.collect_all_plip_reports()

    def _collect_all_interaction_reports(self) -> list[PLIPReport]:
        """Collect all on-disk/cached PLIP reports plus any unique ProLIF reports across all ligands."""
        reports = list(self._collect_all_plip_reports())
        seen_keys = {(r.ligand_id, r.pose_id) for r in reports}
        for key, rep in self._prolif_cache.items():
            if key not in seen_keys:
                seen_keys.add(key)
                reports.append(rep)
        if self._project is not None:
            rank_order = {lig.id: idx for idx, lig in enumerate(self._ranked_ligands or self._project.ligands)}
            reports.sort(key=lambda r: (rank_order.get(r.ligand_id, 10**9), r.pose_id))
        return reports

    def _on_sar_project_data_changed(self) -> None:
        """Sync SAR Analytics, Evidence & Exports after inline ADMET/assay edits."""
        if self._project is None:
            return
        self.sar_panel._refresh_sar_analytics()
        self.exports_panel.set_project(
            self._project,
            self._config,
            reports=self._collect_all_interaction_reports(),
        )
        if self._current_ligand is not None:
            poses = self._selected_poses()
            active_pose = poses[0] if poses else self._current_ligand.best_target_pose
            active_rep = None
            recon = None
            if active_pose is not None:
                active_rep, recon = self._active_interaction_report(self._current_ligand.id, active_pose.pose_id)
            profile = build_compound_evidence(
                self._current_ligand,
                pose=active_pose,
                plip_report=active_rep,
                project=self._project,
                prolif_reconciliation=recon,
            )
            self.evidence_panel.set_profile(profile)

    def _export_selected_artifacts(self, selection: dict[str, bool]) -> None:
        self._exporter.export_selected_artifacts(selection)

    def _export_series(self) -> None:
        self._exporter.export_series()

    def _export_html_report(self) -> None:
        self._exporter.export_html_report()

    def _export_citations(self) -> None:
        self._exporter.export_citations()


ResultsPanel = ResultsTab
__all__ = ["ResultsPanel", "ResultsTab", "_ExportOptionsDialog"]
