"""Widget construction helper for Step 8 ResultsTab (Stitch layout & signal wiring)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.consensus import CONSENSUS_METHODS
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.gui.results.admet_panel import ADMETPanel
from carbondock.gui.results.evidence_panel import EvidenceProfileWidget
from carbondock.gui.results.exports_panel import ExportsReproPanel
from carbondock.gui.viewers.interaction_diagram_2d import InteractionDiagram2DWidget
from carbondock.gui.viewers.molecule_2d_preview import LigandPreviewWidget
from carbondock.gui.results.sar_panel import SARChartsPanel
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.shell.table_utils import install_adaptive_table_columns
from carbondock.gui.viewers.viewer_3d import Embedded3DViewerWidget

if TYPE_CHECKING:
    from carbondock.gui.results.results_panel import ResultsTab


def build_results_tab_ui(tab: ResultsTab) -> None:
    """Build all child widgets, layouts, objectNames, and signal connections for ResultsTab."""
    root = QVBoxLayout(tab)
    root.setContentsMargins(12, 8, 12, 8)
    root.setSpacing(6)

    # Compatibility buttons kept live & wired (grouped cleanly into compact Stitch menus below)
    tab.load_btn = QPushButton("Load", tab)
    tab.load_btn.setObjectName("results_btn_load")
    tab.save_btn = QPushButton("Save", tab)
    tab.save_btn.setObjectName("results_btn_save")
    tab.export_btn = QPushButton("Export…", tab)
    tab.export_btn.setObjectName("results_btn_export")
    tab.export_btn.setToolTip("Export XLSX, HTML Report, SVG IFP Heatmap & Citations")
    tab.export_btn.setProperty("variant", "primary")
    tab.export_html_btn = QPushButton("HTML Report...", tab)
    tab.export_html_btn.setObjectName("results_btn_export_html")
    tab.export_html_btn.setToolTip("Export standalone interactive HTML report")
    tab.export_html_btn.hide()
    tab.repro_bundle_btn = QPushButton("Repro Bundle...", tab)
    tab.repro_bundle_btn.setObjectName("results_btn_repro_bundle")
    tab.repro_bundle_btn.setToolTip("Export verifiable .carbondock.zip reproducibility bundle")
    tab.repro_bundle_btn.hide()
    tab.export_cit_btn = QPushButton("Citations...", tab)
    tab.export_cit_btn.setObjectName("results_btn_citations")
    tab.export_cit_btn.hide()
    tab.redock_rmsd_btn = QPushButton("Redock", tab)
    tab.redock_rmsd_btn.setObjectName("results_btn_redock_rmsd")
    tab.redock_rmsd_btn.setToolTip("Compute symmetry-corrected RMSD against co-crystal reference ligand")
    tab.pymol_align_btn = QPushButton("Align Ref", tab)
    tab.pymol_align_btn.setObjectName("results_btn_pymol_align")
    tab.pymol_align_btn.hide()
    tab.pymol_overlay_btn = QPushButton("Overlay Engines", tab)
    tab.pymol_overlay_btn.setObjectName("results_btn_pymol_overlay")
    tab.pymol_overlay_btn.hide()
    tab.pymol_btn = QPushButton("PyMOL", tab)
    tab.pymol_btn.setObjectName("results_btn_pymol")
    tab.pymol_btn.setToolTip("Open selected pose(s) in PyMOL")
    tab.pymol_btn.hide()
    tab.toggle_3d_btn = QPushButton("3D View", tab)
    tab.toggle_3d_btn.setObjectName("results_btn_toggle_3d")
    tab.toggle_3d_btn.setCheckable(True)
    tab.toggle_3d_btn.setChecked(True)
    tab.toggle_3d_btn.setToolTip("Show or hide the embedded 3Dmol.js viewer")
    tab.toggle_3d_btn.hide()
    tab.toggle_2d_btn = QPushButton("2D View", tab)
    tab.toggle_2d_btn.setObjectName("results_btn_toggle_2d")
    tab.toggle_2d_btn.setCheckable(True)
    tab.toggle_2d_btn.setChecked(False)
    tab.toggle_2d_btn.setToolTip("Show or hide the interactive 2D Interactions diagram")
    tab.toggle_2d_btn.hide()
    tab.new_docking_btn = QPushButton("Reset", tab)
    tab.new_docking_btn.setObjectName("results_btn_new_docking")
    tab.new_docking_btn.setProperty("variant", "danger")
    tab.new_docking_btn.hide()

    # Stitch Top Hierarchy: 3 sub-page tabs FIRST
    tab.inner_tabs = QTabWidget(tab)
    tab.inner_tabs.setObjectName("results_inner_tabs")
    tab.main_results_splitter = QSplitter(Qt.Orientation.Horizontal, tab.inner_tabs)
    tab.ranking_page = QWidget(tab.main_results_splitter)
    rp_lay = QVBoxLayout(tab.ranking_page)
    rp_lay.setContentsMargins(0, 6, 0, 0)
    rp_lay.setSpacing(6)

    # Compact Stitch Consensus Header Bar (replaces noisy double-row 10-button wall)
    bar_frame = QFrame(tab.ranking_page)
    bar_frame.setProperty("surface", "subtle")
    tab.consensus_bar = QHBoxLayout(bar_frame)
    tab.consensus_bar.setContentsMargins(8, 5, 8, 5)
    tab.consensus_bar.setSpacing(5)

    tab.consensus_badge = QLabel("Single Engine", bar_frame)
    tab.consensus_badge.setProperty("pill", "info")
    tab.redock_gate_badge = QLabel("", bar_frame)
    tab.redock_gate_badge.setProperty("pill", "neutral")
    tab.redock_gate_badge.hide()
    tab.consensus_label = QLabel("Method:", bar_frame)
    tab.consensus_method_combo = QComboBox(bar_frame)
    tab.consensus_method_combo.setObjectName("results_consensus_method")
    for key, label in CONSENSUS_METHODS:
        tab.consensus_method_combo.addItem(label, key)
    idx_cm = tab.consensus_method_combo.findData(tab._config.consensus.method)
    if idx_cm >= 0:
        tab.consensus_method_combo.setCurrentIndex(idx_cm)
    tab.consensus_hint = QLabel("", bar_frame)
    tab.consensus_hint.setProperty("role", "step_sub")
    tab.consensus_hint.setMinimumWidth(0)
    tab.consensus_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    tab.consensus_hint.setToolTip("Vina/Smina kcal/mol distinct from GNINA CNN")
    tab.consensus_hint.hide()

    tab.pymol_menu_btn = QPushButton("PyMOL", bar_frame)
    tab.pymol_menu_btn.setObjectName("results_btn_pymol_menu")
    tab.pymol_menu_btn.setProperty("header_btn", "bordered")
    tab.pymol_menu = QMenu(tab.pymol_menu_btn)
    tab.pymol_menu.addAction("Open Selected Pose", tab._emit_open_pymol)
    tab.pymol_menu.addAction("Align to Co-Crystal Reference", tab._emit_open_pymol_redock)
    tab._pymol_overlay_action = tab.pymol_menu.addAction("Overlay All Engines", tab._emit_open_pymol_consensus)
    tab._pymol_overlay_action.setVisible(False)
    tab.pymol_menu_btn.setMenu(tab.pymol_menu)

    tab.toggle_details_btn = QPushButton("Details", bar_frame)
    tab.toggle_details_btn.setObjectName("results_btn_toggle_details")
    tab.toggle_details_btn.setProperty("inspector_tab", True)
    tab.toggle_details_btn.setCheckable(True)
    tab.toggle_details_btn.setChecked(True)
    tab.toggle_details_btn.setToolTip("Show or hide Poses & Interactions detail drawer")

    tab.consensus_bar.addWidget(tab.consensus_badge)
    tab.consensus_bar.addWidget(tab.redock_gate_badge)
    tab.consensus_bar.addWidget(tab.consensus_label)
    tab.consensus_bar.addWidget(tab.consensus_method_combo)
    tab.consensus_bar.addStretch(1)
    tab.consensus_bar.addWidget(tab.load_btn)
    tab.consensus_bar.addWidget(tab.save_btn)
    tab.consensus_bar.addWidget(tab.redock_rmsd_btn)
    tab.consensus_bar.addWidget(tab.toggle_3d_btn)
    tab.consensus_bar.addWidget(tab.toggle_2d_btn)
    tab.consensus_bar.addWidget(tab.pymol_menu_btn)
    tab.consensus_bar.addWidget(tab.export_btn)
    tab.consensus_bar.addWidget(tab.toggle_details_btn)
    rp_lay.addWidget(bar_frame)

    # Vertical resizable splitter separating top Ranking + Pose Chips from lower Poses + Interactions drawer
    tab.ranking_detail_splitter = QSplitter(Qt.Orientation.Vertical, tab.ranking_page)
    tab.ranking_detail_splitter.setObjectName("results_vertical_splitter")
    tab.ranking_detail_splitter.setChildrenCollapsible(False)
    tab.ranking_detail_splitter.setHandleWidth(6)

    top_results_pane = QWidget(tab.ranking_detail_splitter)
    top_lay = QVBoxLayout(top_results_pane)
    top_lay.setContentsMargins(0, 0, 0, 0)
    top_lay.setSpacing(4)

    # Clean Stitch Surface Card for Consensus Ranking Table
    rank_card = QFrame(top_results_pane)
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

    tab.ranking_table = QTableWidget(0, 14, rank_card)
    tab.ranking_table.setObjectName("results_table_ranking")
    tab.ranking_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tab.ranking_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    tab.ranking_table.setAlternatingRowColors(True)
    tab.ranking_table.verticalHeader().setVisible(False)
    tab.ranking_table.setSortingEnabled(True)
    install_adaptive_table_columns(tab.ranking_table, padding=14, min_widths={1: 125})
    tab.preview_widget = LigandPreviewWidget(rank_card, canvas_width=200, canvas_height=140)
    tab.preview_widget.hide()
    rc_lay.addWidget(tab.ranking_table, 1)
    top_lay.addWidget(rank_card, 1)

    # Stitch Pose Selector Chip Bar directly below ranking table
    tab.pose_chip_bar = QFrame(top_results_pane)
    tab.pose_chip_bar.setObjectName("results_pose_chip_bar")
    tab.pose_chip_bar.setProperty("pose_chip_bar", True)
    pcb_lay = QHBoxLayout(tab.pose_chip_bar)
    pcb_lay.setContentsMargins(10, 4, 10, 4)
    pcb_lay.setSpacing(6)
    tab.pose_chip_title = QLabel("Poses:", tab.pose_chip_bar)
    tab.pose_chip_title.setProperty("role", "step_title")
    pcb_lay.addWidget(tab.pose_chip_title)
    tab._pose_chip_host_lay = QHBoxLayout()
    tab._pose_chip_host_lay.setSpacing(5)
    pcb_lay.addLayout(tab._pose_chip_host_lay)
    pcb_lay.addStretch(1)
    tab._pose_chip_group = QButtonGroup(tab)
    tab._pose_chip_group.setExclusive(True)
    top_lay.addWidget(tab.pose_chip_bar)

    # Closable & resizable Lower Detail Splitter: Poses (left) + Tabbed PLIP / 6-Dim Evidence (right)
    tab.detail_splitter = QSplitter(Qt.Orientation.Horizontal, tab.ranking_detail_splitter)
    tab.detail_splitter.setObjectName("results_detail_splitter")
    tab.detail_splitter.setChildrenCollapsible(False)
    tab.detail_splitter.setHandleWidth(6)
    splitter = tab.detail_splitter

    tab.poses_box = QGroupBox("Poses for Selected Ligand", splitter)
    tab.poses_box.setMinimumWidth(200)
    poses_layout = QVBoxLayout(tab.poses_box)

    pose_top_bar = QHBoxLayout()
    tab.pose_engine_label = QLabel("Pose Engine:", tab.poses_box)
    tab.pose_engine_combo = QComboBox(tab.poses_box)
    tab.pose_engine_combo.setObjectName("results_pose_engine_combo")
    tab.pose_engine_combo.setMinimumWidth(140)
    pose_top_bar.addWidget(tab.pose_engine_label)
    pose_top_bar.addWidget(tab.pose_engine_combo)
    pose_top_bar.addStretch(1)
    poses_layout.addLayout(pose_top_bar)

    tab.poses_table = QTableWidget(0, 13, tab.poses_box)
    tab.poses_table.setObjectName("results_table_poses")
    tab.poses_table.setHorizontalHeaderLabels(
        [
            "Pose", "Affinity (kcal/mol)", "CNN Score", "CNN Aff", "CNN_VS", "Intramol",
            "Score Ki*", "Unit", "cLE", "RMSD l.b.", "Ref RMSD (A)", "PLIP", "Audit",
        ]
    )
    install_adaptive_table_columns(tab.poses_table, padding=12)
    tab.poses_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tab.poses_table.setAlternatingRowColors(True)
    tab.poses_table.verticalHeader().setVisible(False)
    tab.poses_table.setSortingEnabled(True)
    poses_layout.addWidget(tab.poses_table)

    tab.detail_tabs = QTabWidget(splitter)
    tab.detail_tabs.setObjectName("results_detail_tabs")
    tab.detail_tabs.setMinimumWidth(240)
    plip_box = QWidget(tab.detail_tabs)
    plip_layout = QVBoxLayout(plip_box)
    plip_layout.setContentsMargins(6, 4, 6, 4)
    plip_layout.setSpacing(4)

    plip_bar = QHBoxLayout()
    plip_bar.setSpacing(4)
    tab.interaction_source_combo = QComboBox(plip_box)
    tab.interaction_source_combo.setObjectName("results_interaction_source_combo")
    tab.interaction_source_combo.setToolTip("Interaction source: PLIP, ProLIF, or reconciled Consensus")
    tab.interaction_source_combo.addItem("PLIP", "plip")
    tab.interaction_source_combo.addItem("ProLIF", "prolif")
    tab.interaction_source_combo.addItem("Consensus", "consensus")
    plip_bar.addWidget(tab.interaction_source_combo)
    tab.plip_filter = QComboBox(plip_box)
    tab.plip_filter.setObjectName("results_plip_filter")
    tab.plip_filter.setToolTip("Filter interactions by type")
    tab.plip_filter.addItems(
        ["All", "hbond", "hydrophobic", "pi_stack", "pi_cation", "salt_bridge", "water_bridge", "halogen", "metal"]
    )
    tab.plip_pose_btn = QPushButton("PLIP", plip_box)
    tab.plip_pose_btn.setObjectName("results_btn_plip_pose")
    tab.plip_pose_btn.setToolTip("Run PLIP interaction profiling on selected pose")
    tab.plip_pose_btn.setProperty("variant", "primary")
    tab.prolif_pose_btn = QPushButton("ProLIF", plip_box)
    tab.prolif_pose_btn.setObjectName("results_btn_prolif_pose")
    tab.prolif_pose_btn.setProperty("header_btn", "bordered")
    tab.prolif_pose_btn.setToolTip("Run optional ProLIF interaction fingerprinting on selected pose")
    tab.plip_batch_spin = QSpinBox(plip_box)
    tab.plip_batch_spin.setObjectName("results_plip_batch_spin")
    tab.plip_batch_spin.setRange(1, 50)
    tab.plip_batch_spin.setValue(max(1, tab._config.plip.top_n_poses))
    tab.plip_batch_btn = QPushButton("Batch", plip_box)
    tab.plip_batch_btn.setObjectName("results_btn_plip_batch")
    tab.plip_batch_btn.setToolTip("Run Batch PLIP on top N poses per ligand")
    plip_bar.addWidget(tab.plip_filter)
    plip_bar.addStretch(1)
    plip_bar.addWidget(tab.plip_pose_btn)
    plip_bar.addWidget(tab.prolif_pose_btn)
    plip_bar.addWidget(tab.plip_batch_spin)
    plip_bar.addWidget(tab.plip_batch_btn)
    plip_layout.addLayout(plip_bar)

    tab.plip_summary_lbl = QLabel("Select a pose to view or run PLIP / ProLIF interactions.", plip_box)
    tab.plip_summary_lbl.setProperty("role", "muted")
    plip_layout.addWidget(tab.plip_summary_lbl)

    tab.plip_table = QTableWidget(0, 6, plip_box)
    tab.plip_table.setObjectName("results_table_plip")
    tab.plip_table.setHorizontalHeaderLabels(
        ["Type", "Residue", "Chain", "Distance (A)", "Angle (deg)", "Detail"]
    )
    install_adaptive_table_columns(
        tab.plip_table,
        padding=14,
        min_widths={0: 110, 1: 80, 2: 55, 3: 90, 4: 85},
    )
    tab.plip_table.setWordWrap(False)
    tab.plip_table.setTextElideMode(Qt.TextElideMode.ElideRight)
    tab.plip_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tab.plip_table.setAlternatingRowColors(True)
    tab.plip_table.verticalHeader().setVisible(False)
    tab.plip_table.setSortingEnabled(True)
    tab.plip_table.setMinimumHeight(140)
    plip_layout.addWidget(tab.plip_table, 1)

    tab.evidence_panel = EvidenceProfileWidget(tab.detail_tabs)
    tab.detail_tabs.addTab(plip_box, "Interactions")
    tab.detail_tabs.addTab(tab.evidence_panel, "6-Dim Evidence")

    splitter.addWidget(tab.poses_box)
    splitter.addWidget(tab.detail_tabs)
    splitter.setStretchFactor(0, 4)
    splitter.setStretchFactor(1, 6)

    tab.ranking_detail_splitter.addWidget(top_results_pane)
    tab.ranking_detail_splitter.addWidget(splitter)
    tab.ranking_detail_splitter.setStretchFactor(0, 45)
    tab.ranking_detail_splitter.setStretchFactor(1, 55)
    rp_lay.addWidget(tab.ranking_detail_splitter, 1)

    # Right Pane (Basic mode): Vertical splitter with toggleable 3Dmol.js (top) + 2D Interactions (bottom)
    tab.basic_viz_splitter = QSplitter(Qt.Orientation.Vertical, tab.main_results_splitter)
    tab.basic_viz_splitter.setObjectName("results_basic_viz_splitter")
    tab.basic_viz_splitter.setChildrenCollapsible(False)
    tab.viewer_3d = Embedded3DViewerWidget(tab.basic_viz_splitter)
    tab.viewer_3d.setMinimumWidth(340)
    tab.interaction_2d = InteractionDiagram2DWidget(tab.basic_viz_splitter)
    tab.interaction_2d.setObjectName("results_interaction_2d")
    tab.interaction_2d.setMinimumWidth(320)
    tab.interaction_2d.hide()
    tab.basic_viz_splitter.addWidget(tab.viewer_3d)
    tab.basic_viz_splitter.addWidget(tab.interaction_2d)
    tab.basic_viz_splitter.setStretchFactor(0, 3)
    tab.basic_viz_splitter.setStretchFactor(1, 2)
    tab.main_results_splitter.addWidget(tab.ranking_page)
    tab.main_results_splitter.addWidget(tab.basic_viz_splitter)
    tab.main_results_splitter.setStretchFactor(0, 3)
    tab.main_results_splitter.setStretchFactor(1, 2)

    tab.admet_panel = ADMETPanel(tab.inner_tabs)
    tab.sar_panel = SARChartsPanel(tab.inner_tabs)
    tab.exports_panel = ExportsReproPanel(tab.inner_tabs, config=tab._config)
    tab.exports_panel.set_xlsx_available(_has_xlsxwriter())
    tab.inner_tabs.addTab(tab.main_results_splitter, "Docking && Poses")
    tab.inner_tabs.addTab(tab.admet_panel, "ADMET && Developability")
    tab.inner_tabs.addTab(tab.sar_panel, "SAR && MedChem")
    tab.inner_tabs.addTab(tab.exports_panel, "Exports && Reproducibility")
    root.addWidget(tab.inner_tabs, 1)

    # Collapsible Step Settings
    tab.settings_panel = CollapsibleSettingsPanel("Step 8 Settings — Results Analysis && Interactions", tab)
    sf = QFormLayout()
    tab.plip_xlsx_cb = QCheckBox("Generate styled Excel (.xlsx) reports", tab.settings_panel.body_widget)
    tab.plip_xlsx_cb.setObjectName("results_chk_plip_xlsx")
    tab.plip_xml_cb = QCheckBox("Save PLIP XML report", tab.settings_panel.body_widget)
    tab.plip_xml_cb.setObjectName("results_chk_plip_xml")
    tab.plip_pse_cb = QCheckBox("Generate PyMOL session (.pse)", tab.settings_panel.body_widget)
    tab.plip_pse_cb.setObjectName("results_chk_plip_pse")
    tab.rmsd_cutoff_spin = QDoubleSpinBox(tab.settings_panel.body_widget)
    tab.rmsd_cutoff_spin.setObjectName("results_rmsd_cutoff_spin")
    tab.rmsd_cutoff_spin.setRange(0.5, 5.0)
    tab.rmsd_cutoff_spin.setSingleStep(0.25)
    tab.prolif_preset_combo = QComboBox(tab.settings_panel.body_widget)
    tab.prolif_preset_combo.setObjectName("results_prolif_preset_combo")
    tab.prolif_preset_combo.addItem("Default (9 standard types)", "default")
    tab.prolif_preset_combo.addItem("Extended (+ Halogen & Metal)", "extended")
    tab.prolif_preset_combo.addItem("All Available (17 types)", "all")
    tab.prolif_vicinity_spin = QDoubleSpinBox(tab.settings_panel.body_widget)
    tab.prolif_vicinity_spin.setObjectName("results_prolif_vicinity_spin")
    tab.prolif_vicinity_spin.setRange(3.0, 12.0)
    tab.prolif_vicinity_spin.setSingleStep(0.5)
    tab.prolif_vicinity_spin.setDecimals(1)
    tab.admet_backend_combo = QComboBox(tab.settings_panel.body_widget)
    tab.admet_backend_combo.setObjectName("res_admet_backend_combo")
    tab.admet_backend_combo.addItem("Auto (ADMET-AI if installed, else RDKit)", "auto")
    tab.admet_backend_combo.addItem("ADMET-AI (Deep Learning Plugin)", "admet-ai")
    tab.admet_backend_combo.addItem("RDKit Empirical (ESOL / BOILED-Egg / Alerts)", "rdkit")
    sf.addRow(tab.plip_xlsx_cb)
    sf.addRow(tab.plip_xml_cb)
    sf.addRow(tab.plip_pse_cb)
    sf.addRow("Pose Agreement RMSD Cutoff (Å):", tab.rmsd_cutoff_spin)
    sf.addRow("ProLIF Interaction Preset:", tab.prolif_preset_combo)
    sf.addRow("ProLIF Vicinity Cutoff (Å):", tab.prolif_vicinity_spin)
    sf.addRow("ADMET Backend:", tab.admet_backend_combo)
    tab.settings_panel.body_layout.addLayout(sf)
    root.addWidget(tab.settings_panel)

    # Signals
    tab.load_btn.clicked.connect(tab._load_project_dialog)
    tab.save_btn.clicked.connect(tab._save_project)
    tab.export_btn.clicked.connect(tab._export_series)
    tab.export_html_btn.clicked.connect(tab._export_html_report)
    tab.repro_bundle_btn.clicked.connect(tab._export_repro_bundle)
    tab.export_cit_btn.clicked.connect(tab._export_citations)
    tab.admet_panel.run_admet_requested.connect(tab.run_admet_requested.emit)
    tab.admet_panel.project_data_changed.connect(tab._on_sar_project_data_changed)
    tab.admet_panel.log_message.connect(tab.log_message.emit)
    tab.sar_panel.export_html_requested.connect(tab._export_html_report)
    tab.sar_panel.run_plip_batch_requested.connect(tab.run_plip_batch_requested.emit)
    tab.sar_panel.import_assays_requested.connect(tab.import_assays_requested.emit)
    tab.sar_panel.project_data_changed.connect(tab._on_sar_project_data_changed)
    tab.sar_panel.log_message.connect(tab.log_message.emit)
    tab.exports_panel.export_selected_requested.connect(tab._export_selected_artifacts)
    tab.exports_panel.copy_bibtex_requested.connect(
        lambda: tab.log_message.emit("info", "Copied BibTeX citations to clipboard.")
    )
    tab.exports_panel.save_citations_requested.connect(tab._export_citations)
    tab.inner_tabs.currentChanged.connect(
        lambda idx: tab.exports_panel.set_project(
            tab._project,
            tab._config,
            reports=tab._collect_all_interaction_reports(),
        )
        if idx == tab.inner_tabs.indexOf(tab.exports_panel) and tab._project is not None
        else None
    )
    tab.redock_rmsd_btn.clicked.connect(tab.compute_redock_rmsd_requested.emit)
    tab.pymol_align_btn.clicked.connect(tab._emit_open_pymol_redock)
    tab.pymol_overlay_btn.clicked.connect(tab._emit_open_pymol_consensus)
    tab.pymol_btn.clicked.connect(tab._emit_open_pymol)
    tab.new_docking_btn.clicked.connect(tab.new_docking_requested.emit)
    tab.consensus_method_combo.currentIndexChanged.connect(tab._on_consensus_method_changed)
    tab.rmsd_cutoff_spin.valueChanged.connect(tab._on_consensus_method_changed)
    tab.pose_engine_combo.currentIndexChanged.connect(tab._on_pose_engine_changed)
    tab.ranking_table.itemSelectionChanged.connect(tab._on_ligand_selected)
    tab.poses_table.itemSelectionChanged.connect(tab._on_pose_selected)
    tab.plip_filter.currentTextChanged.connect(tab._refresh_plip_table)
    tab.interaction_source_combo.currentIndexChanged.connect(tab._on_interaction_source_changed)
    tab.plip_table.itemSelectionChanged.connect(tab._on_plip_row_selected)
    tab.plip_pose_btn.clicked.connect(tab._emit_run_plip_pose)
    tab.prolif_pose_btn.clicked.connect(tab._emit_run_prolif_pose)
    tab.plip_batch_btn.clicked.connect(lambda: tab.run_plip_batch_requested.emit(tab.plip_batch_spin.value()))
    tab.viewer_3d.open_pymol_requested.connect(tab._emit_open_pymol)
    tab.viewer_3d.install_component_requested.connect(tab.install_component_requested.emit)
    tab.interaction_2d.residue_clicked.connect(
        lambda ch, resi, resn: tab.viewer_3d.highlight_interaction(
            {"chain": ch, "resi": str(resi), "resn": resn, "label": f"{resn}{resi}"}
        )
        if resi >= 0
        else None
    )
    tab.toggle_3d_btn.toggled.connect(tab.set_3d_viewer_visible)
    tab.toggle_2d_btn.toggled.connect(tab.set_2d_viewer_visible)
    tab.toggle_details_btn.toggled.connect(tab.detail_splitter.setVisible)
    tab.settings_panel.save_as_default_requested.connect(tab._save_as_default)
    tab.settings_panel.reset_to_default_requested.connect(lambda: tab.apply_config(tab._config))
