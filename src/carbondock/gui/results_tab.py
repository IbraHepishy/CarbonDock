"""PySide6 Multi-Ligand Results Dashboard & Embedded PLIP Interactions Viewer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.analytics import export_ifp_heatmap_svg
from carbondock.analysis.plip_export import export_series_csv, export_series_xlsx, series_export_prefix
from carbondock.analysis.plip_models import PLIPReport, parse_plip_xml
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.core.citations import export_citations_txt
from carbondock.core.models import (
    DockingMode,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    compute_selectivity,
    rank_ligands,
    sort_poses,
)
from carbondock.core.project_io import load_project, save_project
from carbondock.gui.icons import svg_icon
from carbondock.gui.mol_preview import LigandPreviewWidget
from carbondock.gui.table_utils import SortableTableWidgetItem, ki_to_molar
from carbondock.gui.theme import INTERACTION_COLORS, get_palette, normalize_theme


class ResultsTab(QWidget):
    """Unified multi-ligand ranking table, pose inspector, and PLIP interaction panel."""

    project_loaded = Signal(object)  # Project
    run_plip_pose_requested = Signal(object, int)  # (LigandItem, pose_id)
    run_plip_batch_requested = Signal(int)  # top_n_ligands
    open_pymol_requested = Signal(object, list)  # (LigandItem, list[PoseResult])
    compute_redock_rmsd_requested = Signal()
    open_pymol_redock_requested = Signal(object, list)  # (LigandItem, list[PoseResult])
    new_docking_requested = Signal()
    log_message = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("results_tab")
        self._project: Project | None = None
        self._ranked_ligands: list[LigandItem] = []
        self._current_ligand: LigandItem | None = None
        self._current_report: PLIPReport | None = None
        self._reports_cache: dict[tuple[str, int], PLIPReport] = {}
        self._theme = "light"

        root = QVBoxLayout(self)

        # Top bar
        top_bar = QHBoxLayout()
        self.load_btn = QPushButton("Load Project...", self)
        self.save_btn = QPushButton("Save Project", self)
        self.export_btn = QPushButton("Export Series (CSV / IFP / XLSX / SVG)...", self)
        self.export_btn.setProperty("variant", "primary")
        self.export_cit_btn = QPushButton("Export Citations...", self)
        self.redock_rmsd_btn = QPushButton("Redock RMSD...", self)
        self.redock_rmsd_btn.setToolTip(
            "Compute heavy-atom RMSD of docked poses against the co-crystallized / reference ligand"
        )
        self.pymol_align_btn = QPushButton("Align Co-Crystal in PyMOL", self)
        self.pymol_align_btn.setToolTip(
            "Open Target, Co-Crystallized Reference, and Docked Pose(s) superposed & aligned in PyMOL"
        )
        self.pymol_btn = QPushButton("Open in PyMOL", self)
        self.new_docking_btn = QPushButton("New Docking / Reset", self)
        self.new_docking_btn.setProperty("variant", "danger")
        self.new_docking_btn.setToolTip("Clear current project results and reinitialize to dock a new target/ligand")
        top_bar.addWidget(self.load_btn)
        top_bar.addWidget(self.save_btn)
        top_bar.addWidget(self.export_btn)
        top_bar.addWidget(self.export_cit_btn)
        top_bar.addStretch(1)
        top_bar.addWidget(self.redock_rmsd_btn)
        top_bar.addWidget(self.pymol_align_btn)
        top_bar.addWidget(self.pymol_btn)
        top_bar.addWidget(self.new_docking_btn)
        root.addLayout(top_bar)

        # Master Ranking Table + 2D Structure Preview
        rank_box = QGroupBox("Ligand Series Ranking", self)
        rank_layout = QHBoxLayout(rank_box)
        top_splitter = QSplitter(Qt.Orientation.Horizontal, rank_box)
        self.ranking_table = QTableWidget(0, 14, top_splitter)
        self.ranking_table.setHorizontalHeaderLabels(
            [
                "Rank", "Ligand ID", "Ligand Name", "Status", "Best Affinity (kcal/mol)",
                "CNN Score", "CNN Affinity",
                "Est. Ki", "Unit", "LE", "Ref RMSD (A)", "H-Bonds", "Total PLIP", "Selectivity",
            ]
        )
        r_header = self.ranking_table.horizontalHeader()
        for col in range(14):
            r_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        self.ranking_table.setColumnWidth(2, 150)
        self.ranking_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ranking_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ranking_table.setAlternatingRowColors(True)
        self.ranking_table.verticalHeader().setVisible(False)
        self.ranking_table.setSortingEnabled(True)
        self.preview_widget = LigandPreviewWidget(top_splitter, canvas_width=210, canvas_height=145)
        top_splitter.addWidget(self.ranking_table)
        top_splitter.addWidget(self.preview_widget)
        top_splitter.setStretchFactor(0, 5)
        top_splitter.setStretchFactor(1, 1)
        rank_layout.addWidget(top_splitter)
        root.addWidget(rank_box, 2)

        # Lower Splitter: Poses (left) + Embedded PLIP Panel (right)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        self.poses_box = QGroupBox("Poses for Selected Ligand", splitter)
        poses_layout = QVBoxLayout(self.poses_box)
        self.poses_table = QTableWidget(0, 11, self.poses_box)
        self.poses_table.setHorizontalHeaderLabels(
            [
                "Pose", "Affinity (kcal/mol)", "CNN Score", "CNN Aff", "CNN_VS",
                "Est. Ki", "Unit", "LE", "RMSD l.b.", "Ref RMSD (A)", "PLIP",
            ]
        )
        p_header = self.poses_table.horizontalHeader()
        for col in range(11):
            p_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        p_header.setStretchLastSection(True)
        self.poses_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.poses_table.setAlternatingRowColors(True)
        self.poses_table.verticalHeader().setVisible(False)
        self.poses_table.setSortingEnabled(True)
        poses_layout.addWidget(self.poses_table)

        plip_box = QGroupBox("PLIP Protein-Ligand Interactions", splitter)
        plip_layout = QVBoxLayout(plip_box)

        plip_bar = QHBoxLayout()
        plip_bar.addWidget(QLabel("Filter:", plip_box))
        self.plip_filter = QComboBox(plip_box)
        self.plip_filter.addItems(
            ["All", "hbond", "hydrophobic", "pi_stack", "pi_cation", "salt_bridge", "water_bridge", "halogen", "metal"]
        )
        self.plip_pose_btn = QPushButton("Run PLIP (Selected Pose)", plip_box)
        self.plip_pose_btn.setProperty("variant", "primary")
        self.plip_batch_spin = QSpinBox(plip_box)
        self.plip_batch_spin.setRange(1, 50)
        self.plip_batch_spin.setValue(3)
        self.plip_batch_spin.setToolTip("Top N poses per ligand to analyze across all completed ligands")
        self.plip_batch_btn = QPushButton("Batch PLIP (Top N Poses)", plip_box)
        self.plip_batch_btn.setToolTip("Run PLIP profiling on the top N poses for every completed ligand")
        plip_bar.addWidget(self.plip_filter)
        plip_bar.addStretch(1)
        plip_bar.addWidget(self.plip_pose_btn)
        plip_bar.addWidget(self.plip_batch_spin)
        plip_bar.addWidget(self.plip_batch_btn)
        plip_layout.addLayout(plip_bar)

        self.plip_summary_lbl = QLabel("Select a pose to view or run PLIP analysis.", plip_box)
        self.plip_summary_lbl.setProperty("role", "muted")
        plip_layout.addWidget(self.plip_summary_lbl)

        self.plip_table = QTableWidget(0, 6, plip_box)
        self.plip_table.setHorizontalHeaderLabels(
            ["Type", "Residue", "Chain", "Distance (A)", "Angle (deg)", "Detail"]
        )
        plip_header = self.plip_table.horizontalHeader()
        for col in range(5):
            plip_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        plip_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        plip_header.setStretchLastSection(True)
        for col, width in enumerate((120, 85, 55, 95, 90)):
            self.plip_table.setColumnWidth(col, width)
        self.plip_table.setWordWrap(False)
        self.plip_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.plip_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.plip_table.setAlternatingRowColors(True)
        self.plip_table.verticalHeader().setVisible(False)
        self.plip_table.setSortingEnabled(True)
        plip_layout.addWidget(self.plip_table)

        splitter.addWidget(self.poses_box)
        splitter.addWidget(plip_box)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 6)
        root.addWidget(splitter, 3)

        # Signals
        self.load_btn.clicked.connect(self._load_project_dialog)
        self.save_btn.clicked.connect(self._save_project)
        self.export_btn.clicked.connect(self._export_series)
        self.export_cit_btn.clicked.connect(self._export_citations)
        self.redock_rmsd_btn.clicked.connect(self.compute_redock_rmsd_requested.emit)
        self.pymol_align_btn.clicked.connect(self._emit_open_pymol_redock)
        self.pymol_btn.clicked.connect(self._emit_open_pymol)
        self.new_docking_btn.clicked.connect(self.new_docking_requested.emit)
        self.ranking_table.itemSelectionChanged.connect(self._on_ligand_selected)
        self.poses_table.itemSelectionChanged.connect(self._on_pose_selected)
        self.plip_filter.currentTextChanged.connect(self._refresh_plip_table)
        self.plip_pose_btn.clicked.connect(self._emit_run_plip_pose)
        self.plip_batch_btn.clicked.connect(lambda: self.run_plip_batch_requested.emit(self.plip_batch_spin.value()))
        self.apply_theme("light")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.load_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.save_btn.setIcon(svg_icon("save", color=p["text"], size=14, theme=self._theme))
        self.export_btn.setIcon(svg_icon("export", color=p["primary_text"], size=14, theme=self._theme))
        self.pymol_btn.setIcon(svg_icon("eye", color=p["primary"], size=14, theme=self._theme))
        self.pymol_align_btn.setIcon(svg_icon("sparkles", color=p["primary"], size=14, theme=self._theme))
        self.plip_pose_btn.setIcon(svg_icon("flask", color=p["primary_text"], size=14, theme=self._theme))
        self.new_docking_btn.setIcon(svg_icon("reset", color=p["danger"], size=14, theme=self._theme))
        self.preview_widget.set_theme(self._theme)
        if self._project is not None:
            sel_id = self._current_ligand.id if self._current_ligand else None
            self.refresh_ranking(select_ligand_id=sel_id)
        if self._current_report is not None:
            self._refresh_plip_table()

    def set_plip_running(self, running: bool, message: str | None = None) -> None:
        self.plip_pose_btn.setEnabled(not running)
        self.plip_batch_btn.setEnabled(not running)
        if message is not None:
            self.plip_summary_lbl.setText(message)

    def set_project(self, project: Project | None) -> None:
        self._project = project
        self._reports_cache.clear()
        self._current_ligand = None
        self._current_report = None
        self.poses_box.setTitle("Poses for Selected Ligand")
        self.set_plip_running(False)
        if project is None:
            self.preview_widget.clear()
            self.plip_summary_lbl.setText("Select a pose to view or run PLIP analysis.")
        self.refresh_ranking()

    def register_plip_report(self, report: PLIPReport) -> None:
        self._reports_cache[(report.ligand_id, report.pose_id)] = report
        prev_lig_id = self._current_ligand.id if self._current_ligand else None
        selected_poses = self._selected_poses()
        prev_pose_id = selected_poses[0].pose_id if selected_poses else None

        self.refresh_ranking(select_ligand_id=prev_lig_id or report.ligand_id)
        if self._current_ligand and self._current_ligand.id == report.ligand_id:
            self._populate_poses(self._current_ligand, select_pose_id=report.pose_id)
            self._show_plip_report(report)
        elif self._current_ligand and prev_pose_id is not None:
            self._populate_poses(self._current_ligand, select_pose_id=prev_pose_id)

    def refresh_ranking(self, select_ligand_id: str | None = None) -> None:
        if self._project is None:
            self._ranked_ligands = []
            self.ranking_table.setRowCount(0)
            self.poses_table.setRowCount(0)
            self.plip_table.setRowCount(0)
            return

        ranked = rank_ligands(self._project.ligands)
        self._ranked_ligands = ranked
        has_cnn = any(
            lig.best_target_pose is not None and lig.best_target_pose.cnn_score is not None
            for lig in ranked
        )
        default_sort_col = 5 if has_cnn else 4
        default_sort_order = Qt.SortOrder.DescendingOrder if has_cnn else Qt.SortOrder.AscendingOrder

        was_sorting = self.ranking_table.isSortingEnabled()
        self.ranking_table.setSortingEnabled(False)
        try:
            self.ranking_table.setRowCount(len(ranked))
            for row, lig in enumerate(ranked):
                best = lig.best_target_pose
                best_off = lig.best_offtarget_pose
                sel_val: float | None = None
                if self._project.mode == DockingMode.OFF_TARGET and best and best_off:
                    sel_val = compute_selectivity(best.affinity_kcal, best_off.affinity_kcal)
                sel_str = f"{sel_val:.1f}" if sel_val is not None else "-"

                hb_raw = lig.plip_summary.get("hbonds") if lig.plip_summary else None
                tot_raw = lig.plip_summary.get("total") if lig.plip_summary else None
                hb_val = int(hb_raw) if isinstance(hb_raw, (int, float)) and not isinstance(hb_raw, bool) else None
                tot_val = int(tot_raw) if isinstance(tot_raw, (int, float)) and not isinstance(tot_raw, bool) else None

                cells: list[tuple[str, object]] = [
                    (str(row + 1), row + 1),
                    (lig.id, lig.id),
                    (lig.name, lig.name),
                    (lig.status.value, lig.status.value),
                    (f"{best.affinity_kcal:.2f}" if best else "-", best.affinity_kcal if best else None),
                    (f"{best.cnn_score:.4f}" if (best and best.cnn_score is not None) else "-", best.cnn_score if best else None),
                    (f"{best.cnn_affinity:.3f}" if (best and best.cnn_affinity is not None) else "-", best.cnn_affinity if best else None),
                    (
                        f"{best.estimated_ki:.2f}" if (best and best.estimated_ki is not None) else "-",
                        ki_to_molar(best.estimated_ki, best.ki_unit) if best else None,
                    ),
                    (best.ki_unit if best else "-", best.ki_unit if best else None),
                    (f"{best.ligand_efficiency:.3f}" if (best and best.ligand_efficiency is not None) else "-", best.ligand_efficiency if best else None),
                    (f"{best.ref_rmsd:.3f}" if (best and best.ref_rmsd is not None) else "-", best.ref_rmsd if best else None),
                    (str(hb_val) if hb_val is not None else "-", hb_val),
                    (str(tot_val) if tot_val is not None else "-", tot_val),
                    (sel_str, sel_val),
                ]
                p = get_palette(self._theme)
                for col, (text, sort_val) in enumerate(cells):
                    item = SortableTableWidgetItem(text, sort_value=sort_val)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setToolTip(text)
                    item.setData(Qt.ItemDataRole.UserRole, lig)
                    if col == 3:
                        if lig.status == LigandStatus.COMPLETED:
                            item.setForeground(QColor(p["success"]))
                        elif lig.status == LigandStatus.FAILED:
                            item.setForeground(QColor(p["danger"]))
                        elif lig.status == LigandStatus.SKIPPED:
                            item.setForeground(QColor(p["warning"]))
                    elif col == 5 and best and best.cnn_score is not None:
                        if best.cnn_score >= 0.70:
                            item.setForeground(QColor(p["success"]))
                        elif best.cnn_score < 0.35:
                            item.setForeground(QColor(p["warning"]))
                    elif col == 10 and best and best.ref_rmsd is not None:
                        if best.ref_rmsd <= 2.0:
                            item.setForeground(QColor(p["success"]))
                        elif best.ref_rmsd <= 3.0:
                            item.setForeground(QColor(p["warning"]))
                        else:
                            item.setForeground(QColor(p["danger"]))
                    self.ranking_table.setItem(row, col, item)
        finally:
            self.ranking_table.setSortingEnabled(was_sorting)
            r_hdr = self.ranking_table.horizontalHeader()
            r_hdr.blockSignals(True)
            r_hdr.setSortIndicator(default_sort_col, default_sort_order)
            r_hdr.blockSignals(False)

        self._fit_columns(self.ranking_table, padding=12, min_widths={2: 150})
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

    def _on_ligand_selected(self) -> None:
        rows = self.ranking_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.ranking_table.item(rows[0].row(), 0)
        lig = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        if isinstance(lig, LigandItem):
            self._current_ligand = lig
            self.preview_widget.set_ligand(lig)
            self._populate_poses(self._current_ligand)

    def _populate_poses(self, lig: LigandItem, select_pose_id: int | None = None) -> None:
        self.poses_box.setTitle(f"Poses for {lig.id} — {lig.name}")
        poses = sort_poses(lig.target_poses)
        has_cnn = any(p.cnn_score is not None for p in poses)
        default_sort_col = 2 if has_cnn else 1
        default_sort_order = Qt.SortOrder.DescendingOrder if has_cnn else Qt.SortOrder.AscendingOrder

        was_sorting = self.poses_table.isSortingEnabled()
        self.poses_table.setSortingEnabled(False)
        try:
            self.poses_table.setRowCount(len(poses))
            for row, pose in enumerate(poses):
                has_plip = "Yes" if (pose.plip_report_path and Path(pose.plip_report_path).is_file()) else "-"
                cells: list[tuple[str, object]] = [
                    (str(pose.pose_id), pose.pose_id),
                    (f"{pose.affinity_kcal:.2f}", pose.affinity_kcal),
                    (f"{pose.cnn_score:.4f}" if pose.cnn_score is not None else "-", pose.cnn_score),
                    (f"{pose.cnn_affinity:.3f}" if pose.cnn_affinity is not None else "-", pose.cnn_affinity),
                    (f"{pose.cnn_vs:.3f}" if pose.cnn_vs is not None else "-", pose.cnn_vs),
                    (
                        f"{pose.estimated_ki:.2f}" if pose.estimated_ki is not None else "-",
                        ki_to_molar(pose.estimated_ki, pose.ki_unit),
                    ),
                    (pose.ki_unit, pose.ki_unit if pose.ki_unit != "-" else None),
                    (f"{pose.ligand_efficiency:.3f}" if pose.ligand_efficiency is not None else "-", pose.ligand_efficiency),
                    (f"{pose.rmsd_lb:.3f}" if pose.rmsd_lb is not None else "-", pose.rmsd_lb),
                    (f"{pose.ref_rmsd:.3f}" if pose.ref_rmsd is not None else "-", pose.ref_rmsd),
                    (has_plip, 1 if has_plip == "Yes" else 0),
                ]
                p = get_palette(self._theme)
                for col, (text, sort_val) in enumerate(cells):
                    item = SortableTableWidgetItem(text, sort_value=sort_val)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setToolTip(text)
                    item.setData(Qt.ItemDataRole.UserRole, pose)
                    if col == 2 and pose.cnn_score is not None:
                        if pose.cnn_score >= 0.70:
                            item.setForeground(QColor(p["success"]))
                        elif pose.cnn_score < 0.35:
                            item.setForeground(QColor(p["warning"]))
                    elif col == 9 and pose.ref_rmsd is not None:
                        if pose.ref_rmsd <= 2.0:
                            item.setForeground(QColor(p["success"]))
                        elif pose.ref_rmsd <= 3.0:
                            item.setForeground(QColor(p["warning"]))
                        else:
                            item.setForeground(QColor(p["danger"]))
                    elif col == 10 and has_plip == "Yes":
                        item.setForeground(QColor(p["primary"]))
                    self.poses_table.setItem(row, col, item)
        finally:
            self.poses_table.setSortingEnabled(was_sorting)
            p_hdr = self.poses_table.horizontalHeader()
            p_hdr.blockSignals(True)
            p_hdr.setSortIndicator(default_sort_col, default_sort_order)
            p_hdr.blockSignals(False)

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
        else:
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
        cached = self._reports_cache.get((self._current_ligand.id, pose.pose_id))
        if cached is not None:
            self._show_plip_report(cached)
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
                res_sort_nr: int | str = (
                    int(inter.res_nr) if inter.res_nr.lstrip("-").isdigit() else inter.res_nr
                )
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
                    if col in (0, 5):
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    else:
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == 0 and inter.kind in inter_colors:
                        cell.setForeground(QColor(inter_colors[inter.kind]))
                    cell.setToolTip(text)
                    self.plip_table.setItem(row, col, cell)
        finally:
            self.plip_table.setSortingEnabled(was_sorting)
            plip_hdr = self.plip_table.horizontalHeader()
            plip_hdr.blockSignals(True)
            plip_hdr.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
            plip_hdr.blockSignals(False)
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

    def _emit_open_pymol(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses() or self._current_ligand.target_poses[:1]
        self.open_pymol_requested.emit(self._current_ligand, poses)

    def _emit_open_pymol_redock(self) -> None:
        if self._current_ligand is None:
            return
        poses = self._selected_poses() or sort_poses(self._current_ligand.target_poses)[:1]
        self.open_pymol_redock_requested.emit(self._current_ligand, poses)

    def _load_project_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open CarbonDock Project",
            "",
            "CarbonDock Projects (*.carbondock.json *.json);;All Files (*)",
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

    def _export_series(self) -> None:
        if self._project is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Export Directory", str(self._project.results_dir))
        if not folder:
            return
        out_dir = Path(folder)
        reports = self._collect_all_plip_reports()
        prefix = series_export_prefix(self._project, reports)
        summary_csv, ifp_csv = export_series_csv(self._project, reports, out_dir, prefix=prefix)
        msg = f"Exported:\n- {summary_csv}\n- {ifp_csv}"
        has_xlsx = _has_xlsxwriter()
        if has_xlsx:
            xlsx = export_series_xlsx(self._project, reports, out_dir / f"{prefix}_summary.xlsx")
            msg += f"\n- {xlsx}"
        if reports:
            svg_path = export_ifp_heatmap_svg(reports, out_dir / f"{prefix}_ifp_heatmap.svg")
            msg += f"\n- {svg_path}"
        else:
            msg += "\nNote: SVG IFP heatmap skipped — run PLIP on at least one pose (or Batch PLIP) first."
        cit_txt = export_citations_txt(
            self._project,
            out_dir / f"{prefix}_citations.txt",
            reports=reports,
            include_xlsx=has_xlsx,
        )
        msg += f"\n- {cit_txt}"
        self.log_message.emit("success", msg)
        QMessageBox.information(self, "Export Complete", msg)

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
