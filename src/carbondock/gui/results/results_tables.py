"""Table population helpers for ranking, poses, and interactions inside Step 8 ResultsTab."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QTableWidget

from carbondock.analysis.consensus import compute_consensus_ranking, compute_efficiency_indices
from carbondock.analysis.pose_audit import format_audit_tooltip
from carbondock.core.models import (
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    compute_score_gap,
    rank_ligands,
)
from carbondock.gui.shell.table_utils import SortableTableWidgetItem, ki_to_molar
from carbondock.gui.theme import INTERACTION_COLORS, get_palette, repolish


_HEADER_TOOLTIPS: dict[str, str] = {
    "ECR Score": (
        "Exponential Consensus Rank (Palacio-Rodríguez et al. 2019): "
        "rank-based aggregation Σ (1/σ)·exp(-rank/σ) across all engines. Higher is better."
    ),
    "Mean Rank": "Average 1-based rank across all completed docking engines. Lower is better.",
    "Z-Score": "Mean standardized score across all completed docking engines. Higher is better.",
    "Pose RMSD (Å)": (
        "Mean pairwise heavy-atom RMSD between each engine's top pose. "
        "≤ 2.0 Å is labeled High Pose Agreement (agreement ≠ experimental affinity)."
    ),
    "Best Affinity (kcal/mol)": (
        "Best empirical docking score for the target receptor. "
        "More negative values indicate stronger predicted binding (computational estimate)."
    ),
    "Score Ki*": (
        "Computational Ki estimated from ΔG_dock = R·T·ln(Ki) at 298.15 K. "
        "Docking-score-derived only — NOT an experimental Ki measurement."
    ),
    "cLE": (
        "Computational Ligand Efficiency: -ΔG_dock / heavy atoms (kcal/mol/HA). "
        "Adapted from Hopkins et al. (2004); docking-derived, not experimental."
    ),
    "cLLE": (
        "Computational Lipophilic Ligand Efficiency (LipE): pKi_dock - cLogP. "
        "Adapted from Leeson & Springthorpe (2007); docking-derived, not experimental."
    ),
    "cBEI": (
        "Computational Binding Efficiency Index: pKi_dock / (MW / 1000). "
        "Adapted from Abad-Zapatero & Metz (2005); docking-derived, not experimental."
    ),
    "cSEI": (
        "Computational Surface Efficiency Index: pKi_dock / (TPSA / 100). "
        "Adapted from Abad-Zapatero & Metz (2005); docking-derived, not experimental."
    ),
    "QED": (
        "Quantitative Estimate of Drug-likeness (Bickerton et al. 2012), 0 to 1. "
        "Higher values reflect closer alignment to oral drug-like property distributions."
    ),
    "Ref RMSD (A)": (
        "Symmetry-corrected heavy-atom RMSD vs. co-crystal reference ligand. "
        "Redock Gate pass threshold: ≤ 2.0 Å."
    ),
    "H-Bonds": "Count of hydrogen-bond interactions detected by PLIP (Salentin et al. 2015).",
    "Total PLIP": "Total non-covalent protein–ligand contacts detected by PLIP (Salentin et al. 2015).",
    "ΔScore (Off-Tgt)": (
        "Computational docking score gap between target and off-target receptors. "
        "Not an experimental ΔΔG or selectivity ratio."
    ),
    "Pose Audit": (
        "5-layer pose QA: (1) Chemical Identity, (2) Structural Fit, (3) PoseBusters, "
        "(4) MMFF94s Strain, (5) Binding-Mode Evidence. Hover each row's badge for details."
    ),
}

if TYPE_CHECKING:
    from carbondock.gui.results.results_panel import ResultsTab


def fit_table_columns(
    table: QTableWidget,
    padding: int = 12,
    min_widths: dict[int, int] | None = None,
    skip_cols: set[int] | None = None,
) -> None:
    """Auto-size table columns with consistent horizontal padding and optional minimums."""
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


def populate_ranking_table(
    tab: ResultsTab,
    select_ligand_id: str | None = None,
    *,
    recompute_rmsd: bool = True,
) -> None:
    """Populate the single/consensus ligand ranking table and refresh downstream SAR/exports views."""
    if tab._project is None:
        tab._ranked_ligands = []
        tab._consensus_by_id = {}
        tab.ranking_table.setRowCount(0)
        tab.poses_table.setRowCount(0)
        tab.plip_table.setRowCount(0)
        tab.consensus_badge.setText("No Project")
        tab.consensus_badge.setProperty("pill", "neutral")
        repolish(tab.consensus_badge)
        tab.pymol_overlay_btn.setVisible(False)
        tab._pymol_overlay_action.setVisible(False)
        return

    eng_names = tab._engine_names_for_project()
    is_consensus = len(eng_names) >= 2
    tab._active_engine_cols = eng_names if is_consensus else []
    cutoff = float(tab.rmsd_cutoff_spin.value())
    method = str(tab.consensus_method_combo.currentData() or tab._project.consensus_method or "ecr")

    tab.pymol_overlay_btn.setVisible(False)
    tab._pymol_overlay_action.setVisible(is_consensus)
    tab.consensus_label.setVisible(is_consensus)
    tab.consensus_method_combo.setVisible(is_consensus)
    tab.pose_engine_label.setVisible(is_consensus)
    tab.pose_engine_combo.setVisible(is_consensus)
    hint_txt = (
        f"Live re-ranking without re-docking • High pose agreement ≤ {cutoff:.1f} Å RMSD (agreement ≠ experimental affinity)"
        if is_consensus
        else "Single-engine docking results • cLE/cLLE/cBEI/cSEI & Score Ki* are computational score-derived metrics"
    )
    tab.consensus_hint.setText(hint_txt)
    tab.consensus_hint.hide()
    tab.consensus_badge.setToolTip(hint_txt)
    tab.consensus_method_combo.setToolTip(hint_txt)
    if is_consensus:
        tab.consensus_badge.setText(f"Consensus • {len(eng_names)} Engines")
        tab.consensus_badge.setProperty("pill", "consensus")
    else:
        tab.consensus_badge.setText(f"Single • {eng_names[0] if eng_names else tab._project.program.value}")
        tab.consensus_badge.setProperty("pill", "info")
    repolish(tab.consensus_badge)

    # Compute consensus ranking (also updates LE/LLE/BEI/SEI in lig.consensus_metrics)
    cons_results = compute_consensus_ranking(
        tab._project.ligands,
        eng_names,
        method=method,
        ecr_sigma=tab._config.consensus.ecr_sigma,
        pose_rmsd_cutoff=cutoff,
        compute_pose_rmsd=recompute_rmsd,
    )
    tab._consensus_by_id = {r.ligand_id: r for r in cons_results}
    by_id = {lig.id: lig for lig in tab._project.ligands}

    if is_consensus:
        ranked = [by_id[r.ligand_id] for r in cons_results if r.ligand_id in by_id]
    else:
        ranked = rank_ligands(tab._project.ligands)
    tab._ranked_ligands = ranked

    # Build column list dynamically (showing ALL GNINA scores whenever GNINA is present)
    has_gnina = (
        DockingProgram.GNINA.value in eng_names
        or any(
            (p.cnn_score is not None or p.cnn_affinity is not None or p.cnn_vs is not None)
            for lig in tab._project.ligands
            for p in (*lig.target_poses, *(pp for ep in lig.engine_poses.values() for pp in ep))
        )
    )
    has_intramol = any(
        p.intramol_kcal is not None
        for lig in tab._project.ligands
        for p in (*lig.target_poses, *(pp for ep in lig.engine_poses.values() for pp in ep))
    )

    headers: list[str] = ["Rank", "Ligand Name"]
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
    headers.extend(
        [
            "Ref RMSD (A)", "Pose Audit", "cLE", "cLLE", "H-Bonds", "Total PLIP",
            "QED", "Score Ki*", "cBEI", "cSEI", "ΔScore (Off-Tgt)", "Status", "Ligand ID",
        ]
    )

    # Update Redock Gate pill
    ref_rmsds = [
        lig.best_target_pose.ref_rmsd
        for lig in tab._project.ligands
        if lig.best_target_pose is not None and lig.best_target_pose.ref_rmsd is not None
    ]
    if tab._project.reference_ligand is not None and ref_rmsds:
        best_r = min(ref_rmsds)
        if best_r <= cutoff:
            tab.redock_gate_badge.setText(f"Redock Gate: PASS ({best_r:.2f} Å)")
            tab.redock_gate_badge.setProperty("pill", "ready")
        else:
            tab.redock_gate_badge.setText(f"Redock Gate: WARN ({best_r:.2f} Å)")
            tab.redock_gate_badge.setProperty("pill", "warn")
        repolish(tab.redock_gate_badge)
        tab.redock_gate_badge.show()
    else:
        tab.redock_gate_badge.hide()

    p = get_palette(tab._theme)
    was_sorting = tab.ranking_table.isSortingEnabled()
    tab.ranking_table.setSortingEnabled(False)
    try:
        tab.ranking_table.setColumnCount(len(headers))
        tab.ranking_table.setHorizontalHeaderLabels(headers)
        for col, hdr in enumerate(headers):
            tip = _HEADER_TOOLTIPS.get(hdr)
            if tip:
                h_item = tab.ranking_table.horizontalHeaderItem(col)
                if h_item is not None:
                    h_item.setToolTip(tip)
        r_header = tab.ranking_table.horizontalHeader()
        for col in range(len(headers)):
            r_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)

        tab.ranking_table.setRowCount(len(ranked))
        for row, lig in enumerate(ranked):
            best = lig.best_target_pose
            best_off = lig.best_offtarget_pose
            cres = tab._consensus_by_id.get(lig.id)
            sel_val: float | None = None
            if tab._project.mode == DockingMode.OFF_TARGET and best and best_off:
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
                (lig.name, lig.name, None),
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
                ref_col = (
                    QColor(p["success"])
                    if rmsd_sort_val <= 2.0
                    else (QColor(p["warning"]) if rmsd_sort_val <= 3.0 else QColor(p["danger"]))
                )
            ref_rmsd_col_idx = len(cells)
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
            audit_col_idx = ref_rmsd_col_idx + 1
            status_col = (
                QColor(p["success"])
                if lig.status == LigandStatus.COMPLETED
                else (
                    QColor(p["danger"])
                    if lig.status == LigandStatus.FAILED
                    else (QColor(p["warning"]) if lig.status == LigandStatus.SKIPPED else None)
                )
            )
            cells.extend([
                (rmsd_txt, rmsd_sort_val, ref_col),
                (audit_status, audit_status if audit_status != "-" else None, audit_col),
                (f"{eff['le']:.3f}" if eff["le"] is not None else "-", eff["le"], None),
                (f"{eff['lle']:.2f}" if eff["lle"] is not None else "-", eff["lle"], None),
                (str(hb_val) if hb_val is not None else "-", hb_val, None),
                (str(tot_val) if tot_val is not None else "-", tot_val, None),
                (f"{lig.descriptors.qed:.2f}" if lig.descriptors.qed is not None else "-", lig.descriptors.qed, None),
                (ki_txt, ki_to_molar(best.estimated_ki, best.ki_unit) if best else None, None),
                (f"{eff['bei']:.1f}" if eff["bei"] is not None else "-", eff["bei"], None),
                (f"{eff['sei']:.1f}" if eff["sei"] is not None else "-", eff["sei"], None),
                (f"{sel_val:.1f}" if sel_val is not None else "-", sel_val, None),
                (lig.status.value, lig.status.value, status_col),
                (lig.id, lig.id, None),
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
                tab.ranking_table.setItem(row, col, item)
    finally:
        tab.ranking_table.setSortingEnabled(was_sorting)
        r_hdr = tab.ranking_table.horizontalHeader()
        r_hdr.blockSignals(True)
        r_hdr.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        r_hdr.blockSignals(False)
        tab.ranking_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    fit_table_columns(tab.ranking_table, padding=14, min_widths={1: 125})
    if ranked:
        target_row = 0
        if select_ligand_id is not None:
            for row in range(tab.ranking_table.rowCount()):
                cell = tab.ranking_table.item(row, 0)
                row_lig = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
                if isinstance(row_lig, LigandItem) and row_lig.id == select_ligand_id:
                    target_row = row
                    break
        tab.ranking_table.selectRow(target_row)
        tab._on_ligand_selected()
    all_reports = tab._collect_all_interaction_reports()
    tab.admet_panel.set_project(tab._project)
    tab.sar_panel.set_data(tab._project, all_reports)
    tab.exports_panel.set_project(tab._project, tab._config, reports=all_reports)


def populate_poses_table(tab: ResultsTab, lig: LigandItem, select_pose_id: int | None = None) -> None:
    """Populate the per-ligand poses table and rebuild the synchronized pose selector chips."""
    eng_note = f" [{tab.pose_engine_combo.currentText()}]" if (lig.engine_poses and len(lig.engine_poses) >= 2) else ""
    tab.poses_box.setTitle(f"Poses for {lig.id} — {lig.name}{eng_note}")
    poses = sorted(tab._active_poses_for_ligand(lig), key=lambda x: x.pose_id)

    was_sorting = tab.poses_table.isSortingEnabled()
    tab.poses_table.setSortingEnabled(False)
    try:
        tab.poses_table.setRowCount(len(poses))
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
            p = get_palette(tab._theme)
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
                tab.poses_table.setItem(row, col, item)
    finally:
        p_hdr = tab.poses_table.horizontalHeader()
        p_hdr.blockSignals(True)
        p_hdr.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        p_hdr.blockSignals(False)
        tab.poses_table.setSortingEnabled(was_sorting)
        tab.poses_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    fit_table_columns(tab.poses_table, padding=12)
    if poses:
        target_row = 0
        if select_pose_id is not None:
            for row in range(tab.poses_table.rowCount()):
                cell = tab.poses_table.item(row, 0)
                row_pose = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
                if isinstance(row_pose, PoseResult) and row_pose.pose_id == select_pose_id:
                    target_row = row
                    break
        tab.poses_table.selectRow(target_row)
        tab._on_pose_selected()
        active_cell = tab.poses_table.item(target_row, 0)
        active_p = active_cell.data(Qt.ItemDataRole.UserRole) if active_cell is not None else None
        tab._rebuild_pose_chips(lig, poses, active_p.pose_id if isinstance(active_p, PoseResult) else None)
    else:
        tab._rebuild_pose_chips(lig, [], None)
        tab._current_report = None
        tab._refresh_plip_table()


def populate_interactions_table(tab: ResultsTab) -> None:
    """Populate the PLIP / ProLIF / Consensus interactions table using the active type filter."""
    if tab._current_report is None:
        tab.plip_table.setRowCount(0)
        return
    kind_filter = tab.plip_filter.currentText()
    interactions = sorted(
        (
            inter
            for inter in tab._current_report.all_interactions()
            if kind_filter == "All" or inter.kind == kind_filter
        ),
        key=lambda i: (
            i.kind,
            int(i.res_nr) if i.res_nr.lstrip("-").isdigit() else 10**9,
            i.res_chain,
            i.distance,
        ),
    )
    was_sorting = tab.plip_table.isSortingEnabled()
    tab.plip_table.setSortingEnabled(False)
    try:
        tab.plip_table.setRowCount(len(interactions))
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
            inter_colors = INTERACTION_COLORS.get(tab._theme, INTERACTION_COLORS["light"])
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
                tab.plip_table.setItem(row, col, cell)
    finally:
        tab.plip_table.setSortingEnabled(was_sorting)
    fit_table_columns(
        tab.plip_table,
        padding=14,
        min_widths={0: 110, 1: 80, 2: 55, 3: 90, 4: 85},
        skip_cols={5},
    )
