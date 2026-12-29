"""Step 8 — Unified Single/Consensus Results Dashboard & Embedded PLIP Interactions Viewer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
from carbondock.analysis.consensus import (
    CONSENSUS_METHODS,
    ConsensusLigandResult,
    compute_consensus_ranking,
    compute_efficiency_indices,
)
from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.pose_audit import format_audit_tooltip
from carbondock.analysis.plip_export import export_series_csv, export_series_xlsx, series_export_prefix
from carbondock.analysis.plip_models import PLIPReport, parse_plip_xml
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.analysis.prolif_service import (
    build_consensus_interaction_report,
    reconcile_interactions,
)
from carbondock.analysis.pymol_bridge import generate_results_pml
from carbondock.analysis.sar_charts import export_sar_chart_svg
from carbondock.core.citations import export_citations_txt
from carbondock.core.repro import export_reproducibility_bundle
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    compute_score_gap,
    rank_ligands,
    sort_poses,
)
from carbondock.core.project_io import load_project, save_project
from carbondock.gui.evidence_panel import EvidenceProfileWidget
from carbondock.gui.exports_panel import ExportsReproPanel
from carbondock.gui.icons import svg_icon
from carbondock.gui.molecule_2d_preview import LigandPreviewWidget
from carbondock.gui.sar_panel import SARChartsPanel
from carbondock.gui.step_settings import CollapsibleSettingsPanel
from carbondock.gui.table_utils import SortableTableWidgetItem, ki_to_molar
from carbondock.gui.theme import INTERACTION_COLORS, get_palette, normalize_theme, repolish
from carbondock.gui.viewer_3d import Embedded3DViewerWidget


class _ExportOptionsDialog(QDialog):
    """Choose which series export files to write (CSV is optional for scripting tools)."""

    def __init__(self, parent: QWidget | None, *, has_xlsx: bool, has_reports: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Series Options")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)

        intro = QLabel(
            "Select the formats to export. Plain-text CSV files are optional and mainly intended "
            "for downstream scripting or cheminformatics tools (R, Python, DataWarrior, KNIME).",
            self,
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.xlsx_cb = QCheckBox(
            "Excel Workbook (.xlsx — Docking Results, Ligand Properties, IFP, Interactions)",
            self,
        )
        self.xlsx_cb.setChecked(has_xlsx)
        self.xlsx_cb.setEnabled(has_xlsx)
        if not has_xlsx:
            self.xlsx_cb.setToolTip("Requires XlsxWriter (install via Environment -> Python (pip)).")

        self.html_cb = QCheckBox("Interactive HTML Report (.html)", self)
        self.html_cb.setChecked(True)

        self.svg_cb = QCheckBox("Interaction Fingerprint Heatmap (.svg)", self)
        self.svg_cb.setChecked(has_reports)
        self.svg_cb.setEnabled(has_reports)
        if not has_reports:
            self.svg_cb.setToolTip("Run PLIP on at least one pose (or Batch PLIP) first.")

        self.cit_cb = QCheckBox("Citations (.txt)", self)
        self.cit_cb.setChecked(True)

        self.csv_cb = QCheckBox("Plain-text CSV tables (.csv — for R / Python / DataWarrior / KNIME)", self)
        self.csv_cb.setChecked(False)

        for cb in (self.xlsx_cb, self.html_cb, self.svg_cb, self.cit_cb, self.csv_cb):
            lay.addWidget(cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def selected_options(self) -> dict[str, bool]:
        return {
            "xlsx": self.xlsx_cb.isChecked(),
            "html": self.html_cb.isChecked(),
            "svg": self.svg_cb.isChecked(),
            "citations": self.cit_cb.isChecked(),
            "csv": self.csv_cb.isChecked(),
        }


class ResultsTab(QWidget):
    """Unified single/consensus multi-ligand ranking table, pose inspector, and PLIP panel."""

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

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)

        # Compatibility buttons kept live & wired (grouped cleanly into compact Stitch menus below)
        self.load_btn = QPushButton("Load", self)
        self.load_btn.setObjectName("results_btn_load")
        self.save_btn = QPushButton("Save", self)
        self.save_btn.setObjectName("results_btn_save")
        self.export_btn = QPushButton("Export…", self)
        self.export_btn.setObjectName("results_btn_export")
        self.export_btn.setToolTip("Export XLSX, HTML Report, SVG IFP Heatmap & Citations")
        self.export_btn.setProperty("variant", "primary")
        self.export_html_btn = QPushButton("HTML Report...", self)
        self.export_html_btn.setObjectName("results_btn_export_html")
        self.export_html_btn.setToolTip("Export standalone interactive HTML report")
        self.export_html_btn.hide()
        self.repro_bundle_btn = QPushButton("Repro Bundle...", self)
        self.repro_bundle_btn.setObjectName("results_btn_repro_bundle")
        self.repro_bundle_btn.setToolTip("Export verifiable .carbondock.zip reproducibility bundle")
        self.repro_bundle_btn.hide()
        self.export_cit_btn = QPushButton("Citations...", self)
        self.export_cit_btn.setObjectName("results_btn_citations")
        self.export_cit_btn.hide()
        self.redock_rmsd_btn = QPushButton("Redock", self)
        self.redock_rmsd_btn.setObjectName("results_btn_redock_rmsd")
        self.redock_rmsd_btn.setToolTip("Compute symmetry-corrected RMSD against co-crystal reference ligand")
        self.pymol_align_btn = QPushButton("Align Ref", self)
        self.pymol_align_btn.setObjectName("results_btn_pymol_align")
        self.pymol_align_btn.hide()
        self.pymol_overlay_btn = QPushButton("Overlay Engines", self)
        self.pymol_overlay_btn.setObjectName("results_btn_pymol_overlay")
        self.pymol_overlay_btn.hide()
        self.pymol_btn = QPushButton("PyMOL", self)
        self.pymol_btn.setObjectName("results_btn_pymol")
        self.pymol_btn.setToolTip("Open selected pose(s) in PyMOL")
        self.pymol_btn.hide()
        self.toggle_3d_btn = QPushButton("3D View", self)
        self.toggle_3d_btn.setObjectName("results_btn_toggle_3d")
        self.toggle_3d_btn.setCheckable(True)
        self.toggle_3d_btn.setChecked(True)
        self.toggle_3d_btn.setToolTip("Show or hide the embedded 3Dmol.js viewer")
        self.toggle_3d_btn.hide()
        self.new_docking_btn = QPushButton("Reset", self)
        self.new_docking_btn.setObjectName("results_btn_new_docking")
        self.new_docking_btn.setProperty("variant", "danger")
        self.new_docking_btn.hide()

        # Stitch Top Hierarchy: 3 sub-page tabs FIRST
        self.inner_tabs = QTabWidget(self)
        self.inner_tabs.setObjectName("results_inner_tabs")
        self.main_results_splitter = QSplitter(Qt.Orientation.Horizontal, self.inner_tabs)
        self.ranking_page = QWidget(self.main_results_splitter)
        rp_lay = QVBoxLayout(self.ranking_page)
        rp_lay.setContentsMargins(0, 6, 0, 0)
        rp_lay.setSpacing(6)

        # Compact Stitch Consensus Header Bar (replaces noisy double-row 10-button wall)
        bar_frame = QFrame(self.ranking_page)
        bar_frame.setProperty("surface", "subtle")
        self.consensus_bar = QHBoxLayout(bar_frame)
        self.consensus_bar.setContentsMargins(8, 5, 8, 5)
        self.consensus_bar.setSpacing(5)

        self.consensus_badge = QLabel("Single Engine", bar_frame)
        self.consensus_badge.setProperty("pill", "info")
        self.redock_gate_badge = QLabel("", bar_frame)
        self.redock_gate_badge.setProperty("pill", "neutral")
        self.redock_gate_badge.hide()
        self.consensus_label = QLabel("Method:", bar_frame)
        self.consensus_method_combo = QComboBox(bar_frame)
        self.consensus_method_combo.setObjectName("results_consensus_method")
        for key, label in CONSENSUS_METHODS:
            self.consensus_method_combo.addItem(label, key)
        idx_cm = self.consensus_method_combo.findData(self._config.consensus.method)
        if idx_cm >= 0:
            self.consensus_method_combo.setCurrentIndex(idx_cm)
        self.consensus_hint = QLabel("", bar_frame)
        self.consensus_hint.setProperty("role", "step_sub")
        self.consensus_hint.setMinimumWidth(0)
        self.consensus_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.consensus_hint.setToolTip("Vina/Smina kcal/mol distinct from GNINA CNN")
        self.consensus_hint.hide()

        self.pymol_menu_btn = QPushButton("PyMOL", bar_frame)
        self.pymol_menu_btn.setObjectName("results_btn_pymol_menu")
        self.pymol_menu_btn.setProperty("header_btn", "bordered")
        self.pymol_menu = QMenu(self.pymol_menu_btn)
        self.pymol_menu.addAction("Open Selected Pose", self._emit_open_pymol)
        self.pymol_menu.addAction("Align to Co-Crystal Reference", self._emit_open_pymol_redock)
        self._pymol_overlay_action = self.pymol_menu.addAction("Overlay All Engines", self._emit_open_pymol_consensus)
        self._pymol_overlay_action.setVisible(False)
        self.pymol_menu_btn.setMenu(self.pymol_menu)

        self.toggle_details_btn = QPushButton("Details", bar_frame)
        self.toggle_details_btn.setObjectName("results_btn_toggle_details")
        self.toggle_details_btn.setProperty("inspector_tab", True)
        self.toggle_details_btn.setCheckable(True)
        self.toggle_details_btn.setChecked(True)
        self.toggle_details_btn.setToolTip("Show or hide Poses & Interactions detail drawer")

        self.consensus_bar.addWidget(self.consensus_badge)
        self.consensus_bar.addWidget(self.redock_gate_badge)
        self.consensus_bar.addWidget(self.consensus_label)
        self.consensus_bar.addWidget(self.consensus_method_combo)
        self.consensus_bar.addStretch(1)
        self.consensus_bar.addWidget(self.load_btn)
        self.consensus_bar.addWidget(self.save_btn)
        self.consensus_bar.addWidget(self.redock_rmsd_btn)
        self.consensus_bar.addWidget(self.toggle_3d_btn)
        self.consensus_bar.addWidget(self.pymol_menu_btn)
        self.consensus_bar.addWidget(self.export_btn)
        self.consensus_bar.addWidget(self.toggle_details_btn)
        rp_lay.addWidget(bar_frame)

        # Clean Stitch Surface Card for Consensus Ranking Table
        rank_card = QFrame(self.ranking_page)
        rank_card.setProperty("surface", "card")
        rc_lay = QVBoxLayout(rank_card)
        rc_lay.setContentsMargins(0, 0, 0, 0)
        rc_lay.setSpacing(0)

        rank_hdr = QFrame(rank_card)
        rank_hdr.setProperty("results_card_hdr", True)
        rh_lay = QHBoxLayout(rank_hdr)
        rh_lay.setContentsMargins(12, 5, 12, 5)
        rh_title = QLabel("Consensus Ranking", rank_hdr)
        rh_title.setProperty("role", "step_title")
        rh_units = QLabel("kcal/mol (Vina/Smina) · pK (CNNaff) · ≤ 2.0 Å = High Pose Agreement", rank_hdr)
        rh_units.setProperty("role", "step_sub")
        rh_lay.addWidget(rh_title)
        rh_lay.addStretch(1)
        rh_lay.addWidget(rh_units)
        rc_lay.addWidget(rank_hdr)

        top_splitter = QSplitter(Qt.Orientation.Horizontal, rank_card)
        self.ranking_table = QTableWidget(0, 14, top_splitter)
        self.ranking_table.setObjectName("results_table_ranking")
        self.ranking_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ranking_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ranking_table.setAlternatingRowColors(True)
        self.ranking_table.verticalHeader().setVisible(False)
        self.ranking_table.setSortingEnabled(True)
        self.preview_widget = LigandPreviewWidget(top_splitter, canvas_width=200, canvas_height=140)
        top_splitter.addWidget(self.ranking_table)
        top_splitter.addWidget(self.preview_widget)
        top_splitter.setStretchFactor(0, 5)
        top_splitter.setStretchFactor(1, 1)
        rc_lay.addWidget(top_splitter, 1)
        rp_lay.addWidget(rank_card, 3)

        # Stitch Pose Selector Chip Bar directly below ranking table
        self.pose_chip_bar = QFrame(self.ranking_page)
        self.pose_chip_bar.setObjectName("results_pose_chip_bar")
        self.pose_chip_bar.setProperty("pose_chip_bar", True)
        pcb_lay = QHBoxLayout(self.pose_chip_bar)
        pcb_lay.setContentsMargins(10, 4, 10, 4)
        pcb_lay.setSpacing(6)
        self.pose_chip_title = QLabel("Poses:", self.pose_chip_bar)
        self.pose_chip_title.setProperty("role", "step_title")
        pcb_lay.addWidget(self.pose_chip_title)
        self._pose_chip_host_lay = QHBoxLayout()
        self._pose_chip_host_lay.setSpacing(5)
        pcb_lay.addLayout(self._pose_chip_host_lay)
        pcb_lay.addStretch(1)
        self._pose_chip_group = QButtonGroup(self)
        self._pose_chip_group.setExclusive(True)
        rp_lay.addWidget(self.pose_chip_bar)

        # Closable Lower Detail Splitter: Poses (left) + Tabbed PLIP / 6-Dim Evidence (right)
        self.detail_splitter = QSplitter(Qt.Orientation.Horizontal, self.ranking_page)
        splitter = self.detail_splitter

        self.poses_box = QGroupBox("Poses for Selected Ligand", splitter)
        poses_layout = QVBoxLayout(self.poses_box)

        pose_top_bar = QHBoxLayout()
        self.pose_engine_label = QLabel("Pose Engine:", self.poses_box)
        self.pose_engine_combo = QComboBox(self.poses_box)
        self.pose_engine_combo.setObjectName("results_pose_engine_combo")
        self.pose_engine_combo.setMinimumWidth(140)
        pose_top_bar.addWidget(self.pose_engine_label)
        pose_top_bar.addWidget(self.pose_engine_combo)
        pose_top_bar.addStretch(1)
        poses_layout.addLayout(pose_top_bar)

        self.poses_table = QTableWidget(0, 13, self.poses_box)
        self.poses_table.setObjectName("results_table_poses")
        self.poses_table.setHorizontalHeaderLabels(
            [
                "Pose", "Affinity (kcal/mol)", "CNN Score", "CNN Aff", "CNN_VS", "Intramol",
                "Score Ki*", "Unit", "cLE", "RMSD l.b.", "Ref RMSD (A)", "PLIP", "Audit",
            ]
        )
        p_header = self.poses_table.horizontalHeader()
        for col in range(13):
            p_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        p_header.setStretchLastSection(True)
        self.poses_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.poses_table.setAlternatingRowColors(True)
        self.poses_table.verticalHeader().setVisible(False)
        self.poses_table.setSortingEnabled(True)
        poses_layout.addWidget(self.poses_table)

        self.detail_tabs = QTabWidget(splitter)
        self.detail_tabs.setObjectName("results_detail_tabs")
        plip_box = QWidget(self.detail_tabs)
        plip_layout = QVBoxLayout(plip_box)
        plip_layout.setContentsMargins(6, 6, 6, 6)

        plip_bar = QHBoxLayout()
        plip_bar.setSpacing(4)
        self.interaction_source_combo = QComboBox(plip_box)
        self.interaction_source_combo.setObjectName("results_interaction_source_combo")
        self.interaction_source_combo.setToolTip("Interaction source: PLIP, ProLIF, or reconciled Consensus")
        self.interaction_source_combo.addItem("PLIP", "plip")
        self.interaction_source_combo.addItem("ProLIF", "prolif")
        self.interaction_source_combo.addItem("Consensus", "consensus")
        plip_bar.addWidget(self.interaction_source_combo)
        self.plip_filter = QComboBox(plip_box)
        self.plip_filter.setObjectName("results_plip_filter")
        self.plip_filter.setToolTip("Filter interactions by type")
        self.plip_filter.addItems(
            ["All", "hbond", "hydrophobic", "pi_stack", "pi_cation", "salt_bridge", "water_bridge", "halogen", "metal"]
        )
        self.plip_pose_btn = QPushButton("PLIP", plip_box)
        self.plip_pose_btn.setObjectName("results_btn_plip_pose")
        self.plip_pose_btn.setToolTip("Run PLIP interaction profiling on selected pose")
        self.plip_pose_btn.setProperty("variant", "primary")
        self.prolif_pose_btn = QPushButton("ProLIF", plip_box)
        self.prolif_pose_btn.setObjectName("results_btn_prolif_pose")
        self.prolif_pose_btn.setProperty("header_btn", "bordered")
        self.prolif_pose_btn.setToolTip("Run optional ProLIF interaction fingerprinting on selected pose")
        self.plip_batch_spin = QSpinBox(plip_box)
        self.plip_batch_spin.setObjectName("results_plip_batch_spin")
        self.plip_batch_spin.setRange(1, 50)
        self.plip_batch_spin.setValue(max(1, self._config.plip.top_n_poses))
        self.plip_batch_btn = QPushButton("Batch", plip_box)
        self.plip_batch_btn.setObjectName("results_btn_plip_batch")
        self.plip_batch_btn.setToolTip("Run Batch PLIP on top N poses per ligand")
        plip_bar.addWidget(self.plip_filter)
        plip_bar.addStretch(1)
        plip_bar.addWidget(self.plip_pose_btn)
        plip_bar.addWidget(self.prolif_pose_btn)
        plip_bar.addWidget(self.plip_batch_spin)
        plip_bar.addWidget(self.plip_batch_btn)
        plip_layout.addLayout(plip_bar)

        self.plip_summary_lbl = QLabel("Select a pose to view or run PLIP / ProLIF interactions.", plip_box)
        self.plip_summary_lbl.setProperty("role", "muted")
        plip_layout.addWidget(self.plip_summary_lbl)

        self.plip_table = QTableWidget(0, 6, plip_box)
        self.plip_table.setObjectName("results_table_plip")
        self.plip_table.setHorizontalHeaderLabels(
            ["Type", "Residue", "Chain", "Distance (A)", "Angle (deg)", "Detail"]
        )
        plip_header = self.plip_table.horizontalHeader()
        for col in range(5):
            plip_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        plip_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        plip_header.setStretchLastSection(True)
        for col, width in enumerate((110, 80, 50, 85, 80)):
            self.plip_table.setColumnWidth(col, width)
        self.plip_table.setWordWrap(False)
        self.plip_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.plip_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.plip_table.setAlternatingRowColors(True)
        self.plip_table.verticalHeader().setVisible(False)
        self.plip_table.setSortingEnabled(True)
        plip_layout.addWidget(self.plip_table)

        self.evidence_panel = EvidenceProfileWidget(self.detail_tabs)
        self.detail_tabs.addTab(plip_box, "Interactions")
        self.detail_tabs.addTab(self.evidence_panel, "6-Dim Evidence")

        splitter.addWidget(self.poses_box)
        splitter.addWidget(self.detail_tabs)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 5)
        rp_lay.addWidget(splitter, 3)

        # Right Pane: Always-visible 3Dmol.js viewer in Advanced Mode (toggleable in Basic Autopilot)
        self.viewer_3d = Embedded3DViewerWidget(self.main_results_splitter)
        self.viewer_3d.setMinimumWidth(340)
        self.main_results_splitter.addWidget(self.ranking_page)
        self.main_results_splitter.addWidget(self.viewer_3d)
        self.main_results_splitter.setStretchFactor(0, 3)
        self.main_results_splitter.setStretchFactor(1, 2)

        self.sar_panel = SARChartsPanel(self.inner_tabs)
        self.exports_panel = ExportsReproPanel(self.inner_tabs, config=self._config)
        self.exports_panel.set_xlsx_available(_has_xlsxwriter())
        self.inner_tabs.addTab(self.main_results_splitter, "Docking && Poses")
        self.inner_tabs.addTab(self.sar_panel, "SAR && MedChem")
        self.inner_tabs.addTab(self.exports_panel, "Exports && Reproducibility")
        root.addWidget(self.inner_tabs, 1)

        # Collapsible Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 8 Settings — Results Analysis && Interactions", self)
        sf = QFormLayout()
        self.plip_xlsx_cb = QCheckBox("Generate styled Excel (.xlsx) reports", self.settings_panel.body_widget)
        self.plip_xlsx_cb.setObjectName("results_chk_plip_xlsx")
        self.plip_xml_cb = QCheckBox("Save PLIP XML report", self.settings_panel.body_widget)
        self.plip_xml_cb.setObjectName("results_chk_plip_xml")
        self.plip_pse_cb = QCheckBox("Generate PyMOL session (.pse)", self.settings_panel.body_widget)
        self.plip_pse_cb.setObjectName("results_chk_plip_pse")
        self.rmsd_cutoff_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.rmsd_cutoff_spin.setObjectName("results_rmsd_cutoff_spin")
        self.rmsd_cutoff_spin.setRange(0.5, 5.0)
        self.rmsd_cutoff_spin.setSingleStep(0.25)
        sf.addRow(self.plip_xlsx_cb)
        sf.addRow(self.plip_xml_cb)
        sf.addRow(self.plip_pse_cb)
        sf.addRow("Pose Agreement RMSD Cutoff (Å):", self.rmsd_cutoff_spin)
        self.settings_panel.body_layout.addLayout(sf)
        root.addWidget(self.settings_panel)

        # Signals
        self.load_btn.clicked.connect(self._load_project_dialog)
        self.save_btn.clicked.connect(self._save_project)
        self.export_btn.clicked.connect(self._export_series)
        self.export_html_btn.clicked.connect(self._export_html_report)
        self.repro_bundle_btn.clicked.connect(self._export_repro_bundle)
        self.export_cit_btn.clicked.connect(self._export_citations)
        self.sar_panel.export_html_requested.connect(self._export_html_report)
        self.sar_panel.run_admet_requested.connect(self.run_admet_requested.emit)
        self.sar_panel.import_assays_requested.connect(self.import_assays_requested.emit)
        self.exports_panel.export_selected_requested.connect(self._export_selected_artifacts)
        self.exports_panel.copy_bibtex_requested.connect(
            lambda: self.log_message.emit("info", "Copied BibTeX citations to clipboard.")
        )
        self.exports_panel.save_citations_requested.connect(self._export_citations)
        self.redock_rmsd_btn.clicked.connect(self.compute_redock_rmsd_requested.emit)
        self.pymol_align_btn.clicked.connect(self._emit_open_pymol_redock)
        self.pymol_overlay_btn.clicked.connect(self._emit_open_pymol_consensus)
        self.pymol_btn.clicked.connect(self._emit_open_pymol)
        self.new_docking_btn.clicked.connect(self.new_docking_requested.emit)
        self.consensus_method_combo.currentIndexChanged.connect(self._on_consensus_method_changed)
        self.rmsd_cutoff_spin.valueChanged.connect(self._on_consensus_method_changed)
        self.pose_engine_combo.currentIndexChanged.connect(self._on_pose_engine_changed)
        self.ranking_table.itemSelectionChanged.connect(self._on_ligand_selected)
        self.poses_table.itemSelectionChanged.connect(self._on_pose_selected)
        self.plip_filter.currentTextChanged.connect(self._refresh_plip_table)
        self.interaction_source_combo.currentIndexChanged.connect(self._on_interaction_source_changed)
        self.plip_table.itemSelectionChanged.connect(self._on_plip_row_selected)
        self.plip_pose_btn.clicked.connect(self._emit_run_plip_pose)
        self.prolif_pose_btn.clicked.connect(self._emit_run_prolif_pose)
        self.plip_batch_btn.clicked.connect(lambda: self.run_plip_batch_requested.emit(self.plip_batch_spin.value()))
        self.viewer_3d.open_pymol_requested.connect(self._emit_open_pymol)
        self.viewer_3d.install_component_requested.connect(self.install_component_requested.emit)
        self.toggle_3d_btn.toggled.connect(self.set_3d_viewer_visible)
        self.toggle_details_btn.toggled.connect(self.detail_splitter.setVisible)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self.apply_theme("light")

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.plip_xlsx_cb.setChecked(cfg.plip.generate_xlsx)
        self.plip_xml_cb.setChecked(cfg.plip.generate_xml)
        self.plip_pse_cb.setChecked(cfg.plip.generate_pse)
        self.plip_batch_spin.setValue(max(1, cfg.plip.top_n_poses))
        self.rmsd_cutoff_spin.setValue(cfg.consensus.pose_rmsd_cutoff)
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
        self.evidence_panel.apply_theme(self._theme)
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

    def reclaim_3d_viewer(self) -> None:
        """Re-attach the shared 3Dmol.js viewer back into ResultsTab for Basic Autopilot."""
        if self.viewer_3d.parent() is not self.main_results_splitter:
            self.viewer_3d.setParent(self.main_results_splitter)
            self.main_results_splitter.addWidget(self.viewer_3d)
            self.main_results_splitter.setStretchFactor(0, 3)
            self.main_results_splitter.setStretchFactor(1, 2)
        self.viewer_3d.set_scene_mode("results")

    def set_3d_toggle_available(self, enabled: bool) -> None:
        """Keep 3D always visible in Advanced Mode; show toggle & inline 2D preview in Basic Autopilot."""
        self.toggle_3d_btn.setVisible(bool(enabled))
        self.preview_widget.setVisible(bool(enabled))
        if not enabled:
            self.set_3d_viewer_visible(True)

    def set_plip_running(self, running: bool, message: str | None = None) -> None:
        self.plip_pose_btn.setEnabled(not running)
        self.prolif_pose_btn.setEnabled(not running)
        self.plip_batch_btn.setEnabled(not running)
        if message is not None:
            self.plip_summary_lbl.setText(message)

    def set_admet_running(self, running: bool, message: str = "") -> None:
        self.sar_panel.set_admet_running(running, message)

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
            self.evidence_panel.clear()
            self.plip_summary_lbl.setText("Select a pose to view or run PLIP / ProLIF interactions.")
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

    def refresh_ranking(
        self,
        select_ligand_id: str | None = None,
        *,
        recompute_rmsd: bool = True,
    ) -> None:
        if self._project is None:
            self._ranked_ligands = []
            self._consensus_by_id = {}
            self.ranking_table.setRowCount(0)
            self.poses_table.setRowCount(0)
            self.plip_table.setRowCount(0)
            self.consensus_badge.setText("No Project")
            self.consensus_badge.setProperty("pill", "neutral")
            repolish(self.consensus_badge)
            self.pymol_overlay_btn.setVisible(False)
            self._pymol_overlay_action.setVisible(False)
            return

        eng_names = self._engine_names_for_project()
        is_consensus = len(eng_names) >= 2
        self._active_engine_cols = eng_names if is_consensus else []
        cutoff = float(self.rmsd_cutoff_spin.value())
        method = str(self.consensus_method_combo.currentData() or self._project.consensus_method or "ecr")

        self.pymol_overlay_btn.setVisible(False)
        self._pymol_overlay_action.setVisible(is_consensus)
        self.consensus_label.setVisible(is_consensus)
        self.consensus_method_combo.setVisible(is_consensus)
        self.pose_engine_label.setVisible(is_consensus)
        self.pose_engine_combo.setVisible(is_consensus)
        hint_txt = (
            f"Live re-ranking without re-docking • High pose agreement ≤ {cutoff:.1f} Å RMSD (agreement ≠ experimental affinity)"
            if is_consensus
            else "Single-engine docking results • cLE/cLLE/cBEI/cSEI & Score Ki* are computational score-derived metrics"
        )
        self.consensus_hint.setText(hint_txt)
        self.consensus_hint.hide()
        self.consensus_badge.setToolTip(hint_txt)
        self.consensus_method_combo.setToolTip(hint_txt)
        if is_consensus:
            self.consensus_badge.setText(f"Consensus • {len(eng_names)} Engines")
            self.consensus_badge.setProperty("pill", "consensus")
        else:
            self.consensus_badge.setText(f"Single • {eng_names[0] if eng_names else self._project.program.value}")
            self.consensus_badge.setProperty("pill", "info")
        repolish(self.consensus_badge)

        # Compute consensus ranking (also updates LE/LLE/BEI/SEI in lig.consensus_metrics)
        cons_results = compute_consensus_ranking(
            self._project.ligands,
            eng_names,
            method=method,
            ecr_sigma=self._config.consensus.ecr_sigma,
            pose_rmsd_cutoff=cutoff,
            compute_pose_rmsd=recompute_rmsd,
        )
        self._consensus_by_id = {r.ligand_id: r for r in cons_results}
        by_id = {lig.id: lig for lig in self._project.ligands}

        if is_consensus:
            ranked = [by_id[r.ligand_id] for r in cons_results if r.ligand_id in by_id]
        else:
            ranked = rank_ligands(self._project.ligands)
        self._ranked_ligands = ranked

        # Build column list dynamically (showing ALL GNINA scores whenever GNINA is present)
        has_gnina = (
            DockingProgram.GNINA.value in eng_names
            or any(
                (p.cnn_score is not None or p.cnn_affinity is not None or p.cnn_vs is not None)
                for lig in self._project.ligands
                for p in (*lig.target_poses, *(pp for ep in lig.engine_poses.values() for pp in ep))
            )
        )
        has_intramol = any(
            p.intramol_kcal is not None
            for lig in self._project.ligands
            for p in (*lig.target_poses, *(pp for ep in lig.engine_poses.values() for pp in ep))
        )

        headers: list[str] = ["Rank", "Ligand ID", "Ligand Name", "Status"]
        if is_consensus:
            cons_hdr = {"ecr": "ECR Score", "mean_rank": "Mean Rank", "zscore": "Z-Score"}.get(method, "Consensus")
            headers.extend([cons_hdr, "Pose RMSD (Å)"])
            for eng in eng_names:
                if eng == DockingProgram.GNINA.value:
                    headers.extend(["GNINA Affinity", "CNN Score", "CNN Affinity", "CNN_VS"])
                    if has_intramol:
                        headers.append("GNINA Intramol")
                else:
                    headers.append(f"{eng} (kcal/mol)")
        else:
            headers.append("Best Affinity (kcal/mol)")
            if has_gnina:
                headers.extend(["CNN Score", "CNN Affinity", "CNN_VS"])
                if has_intramol:
                    headers.append("Intramol")
        headers.extend(["Score Ki*", "cLE", "cLLE", "cBEI", "cSEI", "QED", "Ref RMSD (A)", "H-Bonds", "Total PLIP", "ΔScore (Off-Tgt)", "Pose Audit"])

        # Update Redock Gate pill
        ref_rmsds = [
            lig.best_target_pose.ref_rmsd
            for lig in self._project.ligands
            if lig.best_target_pose is not None and lig.best_target_pose.ref_rmsd is not None
        ]
        if self._project.reference_ligand is not None and ref_rmsds:
            best_r = min(ref_rmsds)
            if best_r <= cutoff:
                self.redock_gate_badge.setText(f"Redock Gate: PASS ({best_r:.2f} Å)")
                self.redock_gate_badge.setProperty("pill", "ready")
            else:
                self.redock_gate_badge.setText(f"Redock Gate: WARN ({best_r:.2f} Å)")
                self.redock_gate_badge.setProperty("pill", "warn")
            repolish(self.redock_gate_badge)
            self.redock_gate_badge.show()
        else:
            self.redock_gate_badge.hide()

        p = get_palette(self._theme)
        was_sorting = self.ranking_table.isSortingEnabled()
        self.ranking_table.setSortingEnabled(False)
        try:
            self.ranking_table.setColumnCount(len(headers))
            self.ranking_table.setHorizontalHeaderLabels(headers)
            r_header = self.ranking_table.horizontalHeader()
            for col in range(len(headers)):
                r_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)

            self.ranking_table.setRowCount(len(ranked))
            for row, lig in enumerate(ranked):
                best = lig.best_target_pose
                best_off = lig.best_offtarget_pose
                cres = self._consensus_by_id.get(lig.id)
                sel_val: float | None = None
                if self._project.mode == DockingMode.OFF_TARGET and best and best_off:
                    sel_val = compute_score_gap(best.affinity_kcal, best_off.affinity_kcal)

                eff = (
                    {
                        "le": cres.le if cres else None,
                        "lle": cres.lle if cres else None,
                        "bei": cres.bei if cres else None,
                        "sei": cres.sei if cres else None,
                    }
                    if cres is not None
                    else (
                        compute_efficiency_indices(best.affinity_kcal, lig.descriptors)
                        if best is not None
                        else {"le": None, "lle": None, "bei": None, "sei": None}
                    )
                )

                hb_raw = lig.plip_summary.get("hbonds") if lig.plip_summary else None
                tot_raw = lig.plip_summary.get("total") if lig.plip_summary else None
                hb_val = int(hb_raw) if isinstance(hb_raw, (int, float)) and not isinstance(hb_raw, bool) else None
                tot_val = int(tot_raw) if isinstance(tot_raw, (int, float)) and not isinstance(tot_raw, bool) else None

                cells: list[tuple[str, object, QColor | None]] = [
                    (str(row + 1), row + 1, None),
                    (lig.id, lig.id, None),
                    (lig.name, lig.name, None),
                    (
                        lig.status.value,
                        lig.status.value,
                        QColor(p["success"])
                        if lig.status == LigandStatus.COMPLETED
                        else (QColor(p["danger"]) if lig.status == LigandStatus.FAILED else (QColor(p["warning"]) if lig.status == LigandStatus.SKIPPED else None)),
                    ),
                ]
                if is_consensus:
                    cs = cres.consensus_score if cres else None
                    cs_txt = f"{cs:.4f}" if (cs is not None and method == "ecr") else (f"{cs:.2f}" if cs is not None else "-")
                    pr = cres.pose_agreement_rmsd if cres else None
                    if pr is not None and cres and cres.high_pose_agreement:
                        pr_txt = f"{pr:.2f} ★ Pose Agree"
                        pr_col = QColor(p["success"])
                    elif pr is not None:
                        pr_txt = f"{pr:.2f}"
                        pr_col = QColor(p["warning"]) if pr <= cutoff + 1.0 else QColor(p["danger"])
                    else:
                        pr_txt = "-"
                        pr_col = None
                    cells.append((cs_txt, cs, None))
                    cells.append((pr_txt, pr, pr_col))
                    for eng in eng_names:
                        eb = lig.best_pose_for_engine(eng)
                        if eng == DockingProgram.GNINA.value:
                            c_col = (
                                QColor(p["success"])
                                if (eb and eb.cnn_score is not None and eb.cnn_score >= 0.70)
                                else (QColor(p["warning"]) if (eb and eb.cnn_score is not None and eb.cnn_score < 0.35) else None)
                            )
                            cells.append((f"{eb.affinity_kcal:.2f}" if eb else "-", eb.affinity_kcal if eb else None, None))
                            cells.append((f"{eb.cnn_score:.4f}" if (eb and eb.cnn_score is not None) else "-", eb.cnn_score if eb else None, c_col))
                            cells.append((f"{eb.cnn_affinity:.3f}" if (eb and eb.cnn_affinity is not None) else "-", eb.cnn_affinity if eb else None, None))
                            cells.append((f"{eb.cnn_vs:.3f}" if (eb and eb.cnn_vs is not None) else "-", eb.cnn_vs if eb else None, None))
                            if has_intramol:
                                cells.append((f"{eb.intramol_kcal:.2f}" if (eb and eb.intramol_kcal is not None) else "-", eb.intramol_kcal if eb else None, None))
                        else:
                            cells.append((f"{eb.affinity_kcal:.2f}" if eb else "-", eb.affinity_kcal if eb else None, None))
                else:
                    cells.append((f"{best.affinity_kcal:.2f}" if best else "-", best.affinity_kcal if best else None, None))
                    if has_gnina:
                        c_col = (
                            QColor(p["success"])
                            if (best and best.cnn_score is not None and best.cnn_score >= 0.70)
                            else (QColor(p["warning"]) if (best and best.cnn_score is not None and best.cnn_score < 0.35) else None)
                        )
                        cells.append((f"{best.cnn_score:.4f}" if (best and best.cnn_score is not None) else "-", best.cnn_score if best else None, c_col))
                        cells.append((f"{best.cnn_affinity:.3f}" if (best and best.cnn_affinity is not None) else "-", best.cnn_affinity if best else None, None))
                        cells.append((f"{best.cnn_vs:.3f}" if (best and best.cnn_vs is not None) else "-", best.cnn_vs if best else None, None))
                        if has_intramol:
                            cells.append((f"{best.intramol_kcal:.2f}" if (best and best.intramol_kcal is not None) else "-", best.intramol_kcal if best else None, None))

                ki_txt = f"{best.estimated_ki:.2f} {best.ki_unit}" if (best and best.estimated_ki is not None) else "-"
                top_rmsd = best.ref_rmsd if best else None
                all_lig_poses = (*lig.target_poses, *(pp for ep in lig.engine_poses.values() for pp in ep))
                min_pose = min(
                    (pp for pp in all_lig_poses if pp.ref_rmsd is not None),
                    key=lambda pp: pp.ref_rmsd,  # type: ignore[arg-type, return-value]
                    default=None,
                )
                rmsd_sort_val = top_rmsd if top_rmsd is not None else (min_pose.ref_rmsd if min_pose is not None else None)
                rmsd_tooltip = "-"
                if (
                    best is not None
                    and top_rmsd is not None
                    and min_pose is not None
                    and min_pose.ref_rmsd is not None
                    and (top_rmsd - min_pose.ref_rmsd) > 0.05
                ):
                    rmsd_txt = f"{top_rmsd:.2f} (min {min_pose.ref_rmsd:.2f})"
                    eng_tag = f" [{min_pose.engine}]" if min_pose.engine else ""
                    rmsd_tooltip = (
                        f"Top-ranked pose (#{best.pose_id}): {top_rmsd:.3f} Å | "
                        f"Best pose (#{min_pose.pose_id}{eng_tag}): {min_pose.ref_rmsd:.3f} Å"
                    )
                elif top_rmsd is not None and best is not None:
                    rmsd_txt = f"{top_rmsd:.3f}"
                    rmsd_tooltip = f"Top-ranked pose (#{best.pose_id}): {top_rmsd:.3f} Å"
                elif min_pose is not None and min_pose.ref_rmsd is not None:
                    rmsd_txt = f"min {min_pose.ref_rmsd:.3f}"
                    rmsd_tooltip = f"Best pose (#{min_pose.pose_id}): {min_pose.ref_rmsd:.3f} Å"
                else:
                    rmsd_txt = "-"
                ref_col = None
                if rmsd_sort_val is not None:
                    ref_col = QColor(p["success"]) if rmsd_sort_val <= 2.0 else (QColor(p["warning"]) if rmsd_sort_val <= 3.0 else QColor(p["danger"]))
                ref_rmsd_col_idx = len(cells) + 6
                audit_dict = best.audit if (best and isinstance(best.audit, dict)) else {}
                audit_status = str(audit_dict.get("status", "")) or "-"
                audit_col = None
                if audit_status == "Evidence Consistent":
                    audit_col = QColor(p["success"])
                elif audit_status == "Review Required":
                    audit_col = QColor(p["warning"])
                elif audit_status == "QC Failed":
                    audit_col = QColor(p["danger"])
                audit_tooltip = format_audit_tooltip(audit_dict)
                audit_col_idx = len(cells) + 10
                cells.extend([
                    (ki_txt, ki_to_molar(best.estimated_ki, best.ki_unit) if best else None, None),
                    (f"{eff['le']:.3f}" if eff["le"] is not None else "-", eff["le"], None),
                    (f"{eff['lle']:.2f}" if eff["lle"] is not None else "-", eff["lle"], None),
                    (f"{eff['bei']:.1f}" if eff["bei"] is not None else "-", eff["bei"], None),
                    (f"{eff['sei']:.1f}" if eff["sei"] is not None else "-", eff["sei"], None),
                    (f"{lig.descriptors.qed:.2f}" if lig.descriptors.qed is not None else "-", lig.descriptors.qed, None),
                    (rmsd_txt, rmsd_sort_val, ref_col),
                    (str(hb_val) if hb_val is not None else "-", hb_val, None),
                    (str(tot_val) if tot_val is not None else "-", tot_val, None),
                    (f"{sel_val:.1f}" if sel_val is not None else "-", sel_val, None),
                    (audit_status, audit_status if audit_status != "-" else None, audit_col),
                ])

                for col, (text, sort_val, fg) in enumerate(cells):
                    item = SortableTableWidgetItem(text, sort_value=sort_val)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == ref_rmsd_col_idx:
                        item.setToolTip(rmsd_tooltip)
                    elif col == audit_col_idx:
                        item.setToolTip(audit_tooltip)
                    else:
                        item.setToolTip(text)
                    item.setData(Qt.ItemDataRole.UserRole, lig)
                    if fg is not None:
                        item.setForeground(fg)
                    self.ranking_table.setItem(row, col, item)
        finally:
            self.ranking_table.setSortingEnabled(was_sorting)
            r_hdr = self.ranking_table.horizontalHeader()
            r_hdr.blockSignals(True)
            r_hdr.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
            r_hdr.blockSignals(False)
            self.ranking_table.sortItems(0, Qt.SortOrder.AscendingOrder)

        self._fit_columns(self.ranking_table, padding=12, min_widths={2: 140})
        if ranked:
            target_row = 0
            if select_ligand_id is not None:
                for row in range(self.ranking_table.rowCount()):
                    cell = self.ranking_table.item(row, 0)
                    row_lig = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
                    if isinstance(row_lig, LigandItem) and row_lig.id == select_ligand_id:
                        target_row = row
                        break
            self.ranking_table.selectRow(target_row)
            self._on_ligand_selected()
        self.sar_panel.set_data(self._project, list(self._reports_cache.values()))
        self.exports_panel.set_project(self._project, self._config)

    @staticmethod
    def _fit_columns(
        table: QTableWidget,
        padding: int = 12,
        min_widths: dict[int, int] | None = None,
        skip_cols: set[int] | None = None,
    ) -> None:
        skip = skip_cols or set()
        mins = min_widths or {}
        for col in range(table.columnCount()):
            if col in skip:
                continue
            table.resizeColumnToContents(col)
            width = table.columnWidth(col) + padding
            if col in mins:
                width = max(mins[col], width)
            table.setColumnWidth(col, width)

    def _update_viewer_and_evidence(
        self,
        lig: LigandItem | None,
        pose: PoseResult | None = None,
        plip_report: PLIPReport | None = None,
    ) -> None:
        if lig is None:
            self.viewer_3d.clear()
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

        from carbondock.gui.right_inspector import serialize_plip_for_3d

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
        eng_note = f" [{self.pose_engine_combo.currentText()}]" if (lig.engine_poses and len(lig.engine_poses) >= 2) else ""
        self.poses_box.setTitle(f"Poses for {lig.id} — {lig.name}{eng_note}")
        poses = sorted(self._active_poses_for_ligand(lig), key=lambda x: x.pose_id)

        was_sorting = self.poses_table.isSortingEnabled()
        self.poses_table.setSortingEnabled(False)
        try:
            self.poses_table.setRowCount(len(poses))
            for row, pose in enumerate(poses):
                has_plip = "Yes" if (pose.plip_report_path and Path(pose.plip_report_path).is_file()) else "-"
                p_audit = pose.audit if isinstance(pose.audit, dict) else {}
                p_audit_txt = str(p_audit.get("status", "")) or "-"
                cells: list[tuple[str, object]] = [
                    (str(pose.pose_id), pose.pose_id),
                    (f"{pose.affinity_kcal:.2f}", pose.affinity_kcal),
                    (f"{pose.cnn_score:.4f}" if pose.cnn_score is not None else "-", pose.cnn_score),
                    (f"{pose.cnn_affinity:.3f}" if pose.cnn_affinity is not None else "-", pose.cnn_affinity),
                    (f"{pose.cnn_vs:.3f}" if pose.cnn_vs is not None else "-", pose.cnn_vs),
                    (f"{pose.intramol_kcal:.2f}" if pose.intramol_kcal is not None else "-", pose.intramol_kcal),
                    (
                        f"{pose.estimated_ki:.2f}" if pose.estimated_ki is not None else "-",
                        ki_to_molar(pose.estimated_ki, pose.ki_unit),
                    ),
                    (pose.ki_unit, pose.ki_unit if pose.ki_unit != "-" else None),
                    (f"{pose.ligand_efficiency:.3f}" if pose.ligand_efficiency is not None else "-", pose.ligand_efficiency),
                    (f"{pose.rmsd_lb:.3f}" if pose.rmsd_lb is not None else "-", pose.rmsd_lb),
                    (f"{pose.ref_rmsd:.3f}" if pose.ref_rmsd is not None else "-", pose.ref_rmsd),
                    (has_plip, 1 if has_plip == "Yes" else 0),
                    (p_audit_txt, p_audit_txt if p_audit_txt != "-" else None),
                ]
                p = get_palette(self._theme)
                for col, (text, sort_val) in enumerate(cells):
                    item = SortableTableWidgetItem(text, sort_value=sort_val)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setToolTip(format_audit_tooltip(p_audit) if col == 12 else text)
                    item.setData(Qt.ItemDataRole.UserRole, pose)
                    if col == 2 and pose.cnn_score is not None:
                        if pose.cnn_score >= 0.70:
                            item.setForeground(QColor(p["success"]))
                        elif pose.cnn_score < 0.35:
                            item.setForeground(QColor(p["warning"]))
                    elif col == 10 and pose.ref_rmsd is not None:
                        if pose.ref_rmsd <= 2.0:
                            item.setForeground(QColor(p["success"]))
                        elif pose.ref_rmsd <= 3.0:
                            item.setForeground(QColor(p["warning"]))
                        else:
                            item.setForeground(QColor(p["danger"]))
                    elif col == 11 and has_plip == "Yes":
                        item.setForeground(QColor(p["primary"]))
                    elif col == 12:
                        if p_audit_txt == "Evidence Consistent":
                            item.setForeground(QColor(p["success"]))
                        elif p_audit_txt == "Review Required":
                            item.setForeground(QColor(p["warning"]))
                        elif p_audit_txt == "QC Failed":
                            item.setForeground(QColor(p["danger"]))
                    self.poses_table.setItem(row, col, item)
        finally:
            p_hdr = self.poses_table.horizontalHeader()
            p_hdr.blockSignals(True)
            p_hdr.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
            p_hdr.blockSignals(False)
            self.poses_table.setSortingEnabled(was_sorting)
            self.poses_table.sortItems(0, Qt.SortOrder.AscendingOrder)

        self._fit_columns(self.poses_table, padding=12)
        if poses:
            target_row = 0
            if select_pose_id is not None:
                for row in range(self.poses_table.rowCount()):
                    cell = self.poses_table.item(row, 0)
                    row_pose = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
                    if isinstance(row_pose, PoseResult) and row_pose.pose_id == select_pose_id:
                        target_row = row
                        break
            self.poses_table.selectRow(target_row)
            self._on_pose_selected()
            active_cell = self.poses_table.item(target_row, 0)
            active_p = active_cell.data(Qt.ItemDataRole.UserRole) if active_cell is not None else None
            self._rebuild_pose_chips(lig, poses, active_p.pose_id if isinstance(active_p, PoseResult) else None)
        else:
            self._rebuild_pose_chips(lig, [], None)
            self._current_report = None
            self._refresh_plip_table()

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
        if self._current_ligand is not None:
            poses = self._selected_poses()
            self._update_viewer_and_evidence(
                self._current_ligand,
                pose=poses[0] if poses else None,
                plip_report=report,
            )

    def _refresh_plip_table(self) -> None:
        if self._current_report is None:
            self.plip_table.setRowCount(0)
            return
        kind_filter = self.plip_filter.currentText()
        interactions = sorted(
            (
                inter
                for inter in self._current_report.all_interactions()
                if kind_filter == "All" or inter.kind == kind_filter
            ),
            key=lambda i: (
                i.kind,
                int(i.res_nr) if i.res_nr.lstrip("-").isdigit() else 10**9,
                i.res_chain,
                i.distance,
            ),
        )
        was_sorting = self.plip_table.isSortingEnabled()
        self.plip_table.setSortingEnabled(False)
        try:
            self.plip_table.setRowCount(len(interactions))
            for row, inter in enumerate(interactions):
                res_sort_nr: int | str = int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else inter.res_nr
                cells: list[tuple[str, object]] = [
                    (inter.kind, inter.kind),
                    (f"{inter.res_type}{inter.res_nr}", (res_sort_nr, inter.res_type)),
                    (inter.res_chain, inter.res_chain),
                    (f"{inter.distance:.2f}", inter.distance),
                    (f"{inter.angle:.1f}" if inter.angle is not None else "-", inter.angle),
                    (inter.detail, inter.detail),
                ]
                inter_colors = INTERACTION_COLORS.get(self._theme, INTERACTION_COLORS["light"])
                for col, (text, sort_val) in enumerate(cells):
                    cell = SortableTableWidgetItem(text, sort_value=sort_val)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    cell.setTextAlignment(
                        (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                        if col in (0, 5)
                        else Qt.AlignmentFlag.AlignCenter
                    )
                    if col == 0 and inter.kind in inter_colors:
                        cell.setForeground(QColor(inter_colors[inter.kind]))
                    if col == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, inter)
                    cell.setToolTip(text)
                    self.plip_table.setItem(row, col, cell)
        finally:
            self.plip_table.setSortingEnabled(was_sorting)
        self._fit_columns(
            self.plip_table,
            padding=14,
            min_widths={0: 110, 1: 80, 2: 55, 3: 90, 4: 85},
            skip_cols={5},
        )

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
        if self._project is None:
            QMessageBox.warning(self, "No Project", "Open or run a docking project first.")
            return
        default_path = str(self._project.work_dir / f"{self._project.name}.carbondock.zip")
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Export Reproducibility Bundle",
            default_path,
            "CarbonDock Repro Bundles (*.carbondock.zip);;Zip Archives (*.zip)",
        )
        if not chosen:
            return
        try:
            saved = export_reproducibility_bundle(self._project, chosen, config=self._config)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Export Failed", str(exc))
            return
        self.log_message.emit("success", f"Exported reproducibility bundle: {saved}")
        QMessageBox.information(
            self,
            "Reproducibility Bundle Exported",
            f"Saved verifiable bundle to:\n{saved}\n\nVerify anytime with:\n  carbondock-cli reproduce \"{saved}\" --verify-only",
        )

    def _load_project_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open CarbonDock Project",
            "",
            "CarbonDock Projects (*.cdock *.carbondock.json *.json);;All Files (*)",
        )
        if not path_str:
            return
        path = Path(path_str)
        proj = load_project(path)
        self.set_project(proj)
        self.project_loaded.emit(proj)
        self.log_message.emit("success", f"Loaded project: {path}")

    def _save_project(self) -> None:
        if self._project is None:
            return
        saved = save_project(self._project)
        self.log_message.emit("success", f"Saved project manifest: {saved}")

    def _save_as_default(self) -> None:
        self._config.plip.generate_xlsx = self.plip_xlsx_cb.isChecked()
        self._config.plip.generate_xml = self.plip_xml_cb.isChecked()
        self._config.plip.generate_pse = self.plip_pse_cb.isChecked()
        self._config.plip.top_n_poses = self.plip_batch_spin.value()
        self._config.consensus.pose_rmsd_cutoff = self.rmsd_cutoff_spin.value()
        self._config.consensus.method = str(self.consensus_method_combo.currentData() or "ecr")
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 8 results & PLIP defaults to config.json.")

    def _collect_all_plip_reports(self) -> list[PLIPReport]:
        """Collect all PLIP reports from cache or on-disk report.xml files for the active project."""
        if self._project is None:
            return list(self._reports_cache.values())

        reports: list[PLIPReport] = []
        seen_keys: set[tuple[str, int]] = set()
        rec_name = self._project.target.name if self._project.target else ""

        for lig in rank_ligands(self._project.ligands):
            for pose in (*lig.target_poses, *lig.offtarget_poses):
                key = (lig.id, pose.pose_id)
                if key in seen_keys:
                    continue
                cached = self._reports_cache.get(key)
                if cached is not None:
                    seen_keys.add(key)
                    reports.append(cached)
                    continue

                candidates: list[Path] = []
                if pose.plip_report_path:
                    candidates.append(Path(pose.plip_report_path))
                candidates.append(
                    self._project.ligand_results_dir(lig.id)
                    / "plip"
                    / f"pose_{pose.pose_id:02d}"
                    / "report.xml"
                )
                xml_file = next((c for c in candidates if c.is_file()), None)
                if xml_file is None:
                    continue
                try:
                    rep = parse_plip_xml(
                        xml_file,
                        ligand_id=lig.id,
                        ligand_name=lig.name,
                        receptor_name=rec_name,
                        pose_id=pose.pose_id,
                    )
                except Exception:
                    continue
                self._reports_cache[key] = rep
                if not pose.plip_report_path:
                    pose.plip_report_path = xml_file
                seen_keys.add(key)
                reports.append(rep)

        for key, rep in self._reports_cache.items():
            if key not in seen_keys:
                seen_keys.add(key)
                reports.append(rep)

        return reports

    def _export_selected_artifacts(self, selection: dict[str, bool]) -> None:
        """Export the artifacts selected inside the Exports & Reproducibility sub-page."""
        if self._project is None:
            QMessageBox.warning(self, "No Project", "Open or run a docking project first.")
            return
        if not any(selection.values()):
            QMessageBox.information(self, "Nothing Selected", "Select at least one artifact to export.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Export Directory", str(self._project.results_dir))
        if not folder:
            return
        out_dir = Path(folder)
        reports = self._collect_all_plip_reports()
        prefix = series_export_prefix(self._project, reports)
        has_xlsx = _has_xlsxwriter()
        exported: list[str] = []
        notes: list[str] = []

        if selection.get("xlsx") and has_xlsx:
            exported.append(str(export_series_xlsx(self._project, reports, out_dir / f"{prefix}_summary.xlsx")))
        if selection.get("html"):
            exported.append(
                str(export_html_report(self._project, out_dir / f"{prefix}_report.html", reports=reports, theme=self._theme))
            )
        if selection.get("figures_pymol"):
            sar_map = {
                f"{prefix}_efficiency_scatter.svg": self.sar_panel.eff_card.svg_xml(),
                f"{prefix}_engine_correlation.svg": self.sar_panel.corr_card.svg_xml(),
                f"{prefix}_descriptor_dist.svg": self.sar_panel.dist_card.svg_xml(),
                f"{prefix}_interaction_hotspots.svg": self.sar_panel.hotspot_card.svg_xml(),
            }
            for fname, xml in sar_map.items():
                if xml:
                    exported.append(str(export_sar_chart_svg(xml, out_dir / fname)))
            if reports:
                exported.append(str(export_ifp_heatmap_svg(reports, out_dir / f"{prefix}_ifp_heatmap.svg")))
            else:
                notes.append("SVG IFP heatmap skipped — run PLIP on at least one pose first.")
            rec_cand = (
                (self._project.target.prepared_pdb or self._project.target.source_path)
                if self._project.target is not None
                else None
            )
            top_poses: list[Path | str] = [
                p_file
                for lig in rank_ligands(self._project.ligands)[:5]
                if lig.best_target_pose is not None
                and (p_file := (lig.best_target_pose.sdf_path or lig.best_target_pose.pdb_path)) is not None
                and Path(p_file).is_file()
            ]
            if rec_cand is not None and Path(rec_cand).is_file() and top_poses:
                exported.append(str(generate_results_pml(rec_cand, top_poses, out_dir / f"{prefix}_results.pml")))
        if selection.get("repro_bundle"):
            exported.append(
                str(export_reproducibility_bundle(self._project, out_dir / f"{prefix}.carbondock.zip", config=self._config))
            )
        if selection.get("csv_raw"):
            summary_csv, ifp_csv = export_series_csv(self._project, reports, out_dir, prefix=prefix)
            exported.extend([str(summary_csv), str(ifp_csv)])

        msg = "Exported:\n" + "\n".join(f"- {p}" for p in exported) if exported else "No files were exported."
        if notes:
            msg += "\n" + "\n".join(f"Note: {n}" for n in notes)
        self.log_message.emit("success", msg)
        QMessageBox.information(self, "Export Complete", msg)

    def _export_series(self) -> None:
        if self._project is None:
            return
        reports = self._collect_all_plip_reports()
        has_xlsx = _has_xlsxwriter()
        dlg = _ExportOptionsDialog(self, has_xlsx=has_xlsx, has_reports=bool(reports))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dlg.selected_options()
        if not any(opts.values()):
            QMessageBox.information(self, "Nothing Selected", "Select at least one export format.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Export Directory", str(self._project.results_dir))
        if not folder:
            return
        out_dir = Path(folder)
        prefix = series_export_prefix(self._project, reports)
        exported: list[str] = []
        notes: list[str] = []

        if opts["xlsx"] and has_xlsx:
            xlsx = export_series_xlsx(self._project, reports, out_dir / f"{prefix}_summary.xlsx")
            exported.append(str(xlsx))
        if opts["csv"]:
            summary_csv, ifp_csv = export_series_csv(self._project, reports, out_dir, prefix=prefix)
            exported.append(str(summary_csv))
            exported.append(str(ifp_csv))
        if opts["svg"]:
            if reports:
                svg_path = export_ifp_heatmap_svg(reports, out_dir / f"{prefix}_ifp_heatmap.svg")
                exported.append(str(svg_path))
            else:
                notes.append("SVG IFP heatmap skipped — run PLIP on at least one pose (or Batch PLIP) first.")
        if opts["citations"]:
            cit_txt = export_citations_txt(
                self._project,
                out_dir / f"{prefix}_citations.txt",
                reports=reports,
                include_xlsx=bool(opts["xlsx"] and has_xlsx),
            )
            exported.append(str(cit_txt))
        if opts["html"]:
            html_path = export_html_report(
                self._project,
                out_dir / f"{prefix}_report.html",
                reports=reports,
                theme=self._theme,
            )
            exported.append(str(html_path))

        msg = "Exported:\n" + "\n".join(f"- {p}" for p in exported) if exported else "No files were exported."
        if notes:
            msg += "\n" + "\n".join(f"Note: {n}" for n in notes)
        self.log_message.emit("success", msg)
        QMessageBox.information(self, "Export Complete", msg)

    def _export_html_report(self) -> None:
        if self._project is None:
            QMessageBox.warning(self, "No Project", "Load or run a docking project first.")
            return
        reports = self._collect_all_plip_reports()
        prefix = series_export_prefix(self._project, reports)
        default_path = self._project.results_dir / f"{prefix}_report.html"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Self-Contained HTML Report",
            str(default_path),
            "HTML Reports (*.html);;All Files (*)",
        )
        if not path_str:
            return
        written = export_html_report(
            self._project,
            path_str,
            reports=reports,
            theme=self._theme,
        )
        msg = f"Exported interactive HTML report:\n- {written}"
        self.log_message.emit("success", msg)
        QMessageBox.information(self, "HTML Report Exported", msg)

    def _export_citations(self) -> None:
        if self._project is None:
            return
        reports = self._collect_all_plip_reports()
        prefix = series_export_prefix(self._project, reports)
        default_path = self._project.results_dir / f"{prefix}_citations.txt"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Citations for Used Packages",
            str(default_path),
            "Text Files (*.txt);;All Files (*)",
        )
        if not path_str:
            return
        cit_txt = export_citations_txt(
            self._project,
            path_str,
            reports=reports,
            include_xlsx=(self._project.results_dir / f"{prefix}_summary.xlsx").is_file(),
        )
        msg = f"Exported citations for used packages:\n- {cit_txt}"
        self.log_message.emit("success", msg)
        QMessageBox.information(self, "Citations Exported", msg)


ResultsPanel = ResultsTab
__all__ = ["ResultsPanel", "ResultsTab", "_ExportOptionsDialog"]
