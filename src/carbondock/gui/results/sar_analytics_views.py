"""Resizable, editable ADMET & MedChem SAR card builders and controllers for SARChartsPanel."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.admet_service import (
    export_admet_csv,
    export_admet_xlsx,
    project_has_admet,
    recompute_admet_flags,
)
from carbondock.analysis.medchem_sar import (
    compute_activity_cliffs,
    compute_pareto_mpo,
    compute_rgroup_decomposition,
    export_experimental_assays_csv,
    set_ligand_experimental_assay,
)
from carbondock.core.models import LigandItem
from carbondock.core.project_io import save_project
from carbondock.gui.theme import get_palette, repolish
from carbondock.gui.theme.icons import svg_icon

if TYPE_CHECKING:
    from carbondock.gui.results.sar_panel import SARChartsPanel


_ADMET_HEADERS = [
    "Ligand",
    "Domain",
    "hERG",
    "AMES",
    "DILI",
    "Sol (logS)",
    "BBB",
    "CYP3A4",
    "Flags",
    "Review Notes",
]

_ASSAY_HEADERS = [
    "Ligand",
    "Assay Type",
    "Relation",
    "Value",
    "Unit",
    "pActivity (Exp)",
    "eLE",
    "eLLE",
    "Source / Notes",
]


def _configure_interactive_table(table: QTableWidget) -> None:
    """Apply consistent selection, zebra striping, and free vertical/column resizing."""
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.setMinimumHeight(110)
    hdr = table.horizontalHeader()
    hdr.setStretchLastSection(True)


def _persist_project_safely(panel: SARChartsPanel) -> None:
    if panel._project is None:
        return
    try:
        save_project(panel._project)
    except Exception as exc:  # noqa: BLE001
        panel.log_message.emit("warning", f"Could not save project after edit: {exc}")


# ---------------------------------------------------------------------------
# ADMET Predictions Card (threshold controls + editable Review Notes + export)
# ---------------------------------------------------------------------------


def build_admet_card(panel: SARChartsPanel, parent: QWidget) -> QFrame:
    """Create the resizable, editable ADMET Predictions card with direct export."""
    card = QFrame(parent)
    card.setObjectName("sar_admet_card")
    card.setProperty("surface", "card")
    al = QVBoxLayout(card)
    al.setContentsMargins(12, 10, 12, 10)
    al.setSpacing(6)

    hdr = QHBoxLayout()
    hdr.setSpacing(6)
    panel.admet_title_lbl = QLabel("ADMET Predictions", card)
    panel.admet_title_lbl.setProperty("role", "card_title")
    panel.export_admet_btn = QPushButton("Export ADMET…", card)
    panel.export_admet_btn.setObjectName("sar_btn_export_admet")
    panel.export_admet_btn.setProperty("header_btn", "bordered")
    panel.export_admet_btn.setToolTip("Export ADMET predictions, flags, and review notes to CSV or Excel (.xlsx)")
    panel.admet_basis_pill = QLabel("ADMET-AI (ML Prediction)", card)
    panel.admet_basis_pill.setProperty("pill", "info")
    hdr.addWidget(panel.admet_title_lbl, 1)
    hdr.addWidget(panel.export_admet_btn)
    hdr.addWidget(panel.admet_basis_pill)
    al.addLayout(hdr)

    # Editable risk-flagging threshold controls (never alters raw ML / RDKit predictions)
    tbar = QHBoxLayout()
    tbar.setSpacing(6)
    tox_lbl = QLabel("Tox High-Risk ≥", card)
    tox_lbl.setProperty("role", "muted")
    panel.admet_tox_spin = QDoubleSpinBox(card)
    panel.admet_tox_spin.setObjectName("sar_admet_tox_spin")
    panel.admet_tox_spin.setRange(0.10, 0.95)
    panel.admet_tox_spin.setSingleStep(0.05)
    panel.admet_tox_spin.setDecimals(2)
    panel.admet_tox_spin.setValue(0.70)
    panel.admet_tox_spin.setMaximumWidth(76)
    panel.admet_tox_spin.setToolTip("Re-evaluate hERG/AMES/DILI/ClinTox high-risk flags without altering raw predictions")

    sol_lbl = QLabel("Sol Caution ≤", card)
    sol_lbl.setProperty("role", "muted")
    panel.admet_sol_spin = QDoubleSpinBox(card)
    panel.admet_sol_spin.setObjectName("sar_admet_sol_spin")
    panel.admet_sol_spin.setRange(-9.0, 0.0)
    panel.admet_sol_spin.setSingleStep(0.5)
    panel.admet_sol_spin.setDecimals(1)
    panel.admet_sol_spin.setValue(-5.0)
    panel.admet_sol_spin.setMaximumWidth(76)
    panel.admet_sol_spin.setToolTip("Re-evaluate Solubility (logS) caution flag without altering raw predictions")

    panel.admet_reset_thresh_btn = QPushButton("Reset", card)
    panel.admet_reset_thresh_btn.setObjectName("sar_btn_admet_reset_thresh")
    panel.admet_reset_thresh_btn.setProperty("header_btn", "bordered")
    panel.admet_reset_thresh_btn.setToolTip("Restore default ADMET flagging thresholds (0.70 / -5.0)")

    edit_hint = QLabel("Double-click Review Notes to edit", card)
    edit_hint.setProperty("role", "muted")

    tbar.addWidget(tox_lbl)
    tbar.addWidget(panel.admet_tox_spin)
    tbar.addWidget(sol_lbl)
    tbar.addWidget(panel.admet_sol_spin)
    tbar.addWidget(panel.admet_reset_thresh_btn)
    tbar.addStretch(1)
    tbar.addWidget(edit_hint)
    al.addLayout(tbar)

    panel.admet_table = QTableWidget(0, len(_ADMET_HEADERS), card)
    panel.admet_table.setObjectName("sar_admet_table")
    panel.admet_table.setHorizontalHeaderLabels(_ADMET_HEADERS)
    panel.admet_table.setEditTriggers(
        QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
    )
    _configure_interactive_table(panel.admet_table)
    al.addWidget(panel.admet_table, 1)
    card.hide()

    panel.export_admet_btn.clicked.connect(lambda: export_admet_dialog(panel))
    panel.admet_tox_spin.valueChanged.connect(lambda _v: on_admet_thresholds_changed(panel))
    panel.admet_sol_spin.valueChanged.connect(lambda _v: on_admet_thresholds_changed(panel))
    panel.admet_reset_thresh_btn.clicked.connect(lambda: reset_admet_thresholds(panel))
    panel.admet_table.itemChanged.connect(lambda item: on_admet_item_changed(panel, item))
    return card


def apply_analytics_theme(panel: SARChartsPanel, p: dict[str, str], theme: str) -> None:
    panel.export_admet_btn.setIcon(svg_icon("export", color=p["text"], size=14, theme=theme))
    panel.assays_export_btn.setIcon(svg_icon("export", color=p["text"], size=14, theme=theme))


def _sync_threshold_spinboxes_from_project(panel: SARChartsPanel, rows: list[tuple[LigandItem, dict[str, Any]]]) -> None:
    custom: dict[str, Any] = {}
    for _lig, prof in rows:
        if isinstance(prof.get("custom_thresholds"), dict):
            custom = prof["custom_thresholds"]
            break
    hr = float(custom.get("high_risk", 0.70)) if custom else 0.70
    sol = float(custom.get("low_solubility", -5.0)) if custom else -5.0
    panel.admet_tox_spin.blockSignals(True)
    panel.admet_sol_spin.blockSignals(True)
    panel.admet_tox_spin.setValue(hr)
    panel.admet_sol_spin.setValue(sol)
    panel.admet_tox_spin.blockSignals(False)
    panel.admet_sol_spin.blockSignals(False)


def refresh_admet_table(panel: SARChartsPanel, *, sync_thresholds: bool = False) -> None:
    if panel._project is None:
        panel.admet_table.setRowCount(0)
        panel.export_admet_btn.setEnabled(False)
        panel.admet_card.hide()
        return

    rows: list[tuple[LigandItem, dict[str, Any]]] = []
    for lig in panel._project.ligands:
        prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
        if isinstance(prof.get("predictions"), dict) and prof["predictions"]:
            rows.append((lig, prof))
    if not rows:
        panel.admet_table.setRowCount(0)
        panel.export_admet_btn.setEnabled(False)
        panel.admet_card.hide()
        return

    if sync_thresholds:
        _sync_threshold_spinboxes_from_project(panel, rows)

    bases = {str(prof.get("basis") or "ml_prediction") for _lig, prof in rows}
    if bases == {"rdkit_empirical"}:
        panel.admet_title_lbl.setText("ADMET Predictions (RDKit Empirical)")
        panel.admet_basis_pill.setText("RDKit Empirical (Rule-Based)")
    elif "rdkit_empirical" in bases:
        panel.admet_title_lbl.setText("ADMET Predictions (Mixed)")
        panel.admet_basis_pill.setText("Mixed (ML + RDKit Empirical)")
    else:
        panel.admet_title_lbl.setText("ADMET-AI Predictions")
        panel.admet_basis_pill.setText("ADMET-AI (ML Prediction)")

    panel.export_admet_btn.setEnabled(True)
    panel.admet_card.show()
    p = get_palette(panel._theme)
    panel._populating_admet = True
    try:
        panel.admet_table.setRowCount(len(rows))
        for r_idx, (lig, prof) in enumerate(rows):
            preds = prof["predictions"]
            dom = str((prof.get("applicability") or {}).get("domain_status") or "-")
            flags = [*list(prof.get("high_risk_flags") or []), *list(prof.get("caution_flags") or [])]
            notes = str(prof.get("user_notes") or "")

            def _fmt_ep(key: str, _p: dict[str, Any] = preds) -> str:
                val = _p.get(key)
                return f"{float(val):.2f}" if isinstance(val, (int, float)) else "-"

            vals = [
                lig.name or lig.id,
                dom,
                _fmt_ep("hERG"),
                _fmt_ep("AMES"),
                _fmt_ep("DILI"),
                _fmt_ep("Solubility_AqSolDB"),
                _fmt_ep("BBB_Martins"),
                _fmt_ep("CYP3A4_Veith"),
                "; ".join(str(f) for f in flags) if flags else "None",
                notes,
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, lig.id)
                if c_idx < 9:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    if c_idx in (0, 8, 9)
                    else Qt.AlignmentFlag.AlignCenter
                )
                if c_idx == 1 and dom == "out_of_domain":
                    item.setForeground(QColor(p["warning"]))
                if c_idx == 8 and prof.get("high_risk_flags"):
                    item.setForeground(QColor(p["danger"]))
                item.setToolTip(txt or ("Double-click to add review notes" if c_idx == 9 else ""))
                panel.admet_table.setItem(r_idx, c_idx, item)
    finally:
        panel._populating_admet = False

    hdr = panel.admet_table.horizontalHeader()
    for col, width in enumerate((125, 92, 62, 62, 62, 82, 62, 70, 175, 160)):
        hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        panel.admet_table.setColumnWidth(col, width)
    hdr.setStretchLastSection(True)


def on_admet_thresholds_changed(panel: SARChartsPanel) -> None:
    if panel._project is None or panel._populating_admet:
        return
    hr = float(panel.admet_tox_spin.value())
    sol = float(panel.admet_sol_spin.value())
    changed = False
    for lig in panel._project.ligands:
        prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
        if isinstance(prof.get("predictions"), dict) and prof["predictions"]:
            recompute_admet_flags(prof, high_risk_cutoff=hr, low_sol_cutoff=sol)
            changed = True
    if not changed:
        return
    _persist_project_safely(panel)
    refresh_admet_table(panel, sync_thresholds=False)
    panel._refresh_developability_strip()
    panel.project_data_changed.emit()


def reset_admet_thresholds(panel: SARChartsPanel) -> None:
    panel.admet_tox_spin.blockSignals(True)
    panel.admet_sol_spin.blockSignals(True)
    panel.admet_tox_spin.setValue(0.70)
    panel.admet_sol_spin.setValue(-5.0)
    panel.admet_tox_spin.blockSignals(False)
    panel.admet_sol_spin.blockSignals(False)
    on_admet_thresholds_changed(panel)


def on_admet_item_changed(panel: SARChartsPanel, item: QTableWidgetItem) -> None:
    if panel._populating_admet or panel._project is None:
        return
    if item.column() != 9:
        return
    id_cell = panel.admet_table.item(item.row(), 0)
    lig_id = str(id_cell.data(Qt.ItemDataRole.UserRole) or "") if id_cell is not None else ""
    lig = panel._project.get_ligand(lig_id)
    if lig is None or not isinstance(lig.admet_profile, dict):
        return
    text = item.text().strip()
    if text:
        lig.admet_profile["user_notes"] = text
    else:
        lig.admet_profile.pop("user_notes", None)
    item.setToolTip(text or "Double-click to add review notes")
    _persist_project_safely(panel)
    panel.project_data_changed.emit()


def export_admet_to_path(panel: SARChartsPanel, output_path: Path | str) -> Path:
    """Export the active project's ADMET table to CSV or XLSX based on file extension."""
    if panel._project is None or not project_has_admet(panel._project):
        raise ValueError("No ADMET predictions available to export.")
    out = Path(output_path)
    if out.suffix.lower() == ".xlsx":
        return export_admet_xlsx(panel._project, out)
    return export_admet_csv(panel._project, out)


def export_admet_dialog(panel: SARChartsPanel) -> None:
    if panel._project is None or not project_has_admet(panel._project):
        QMessageBox.information(panel, "No ADMET Predictions", "Run ADMET predictions first before exporting.")
        return
    default_path = str(panel._project.results_dir / f"{panel._project.name}_admet.csv")
    chosen, selected_filter = QFileDialog.getSaveFileName(
        panel,
        "Export ADMET Predictions",
        default_path,
        "CSV Table (*.csv);;Excel Workbook (*.xlsx)",
    )
    if not chosen:
        return
    out = Path(chosen)
    if not out.suffix:
        out = out.with_suffix(".xlsx" if "xlsx" in selected_filter.lower() else ".csv")
    try:
        written = export_admet_to_path(panel, out)
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(panel, "ADMET Export Failed", str(exc))
        return
    panel.log_message.emit("success", f"Exported ADMET predictions: {written}")
    QMessageBox.information(panel, "ADMET Exported", f"Saved ADMET predictions to:\n{written}")


# ---------------------------------------------------------------------------
# MedChem SAR Analytics Card (Pareto MPO, Cliffs/MMPs, R-Groups, Assays)
# ---------------------------------------------------------------------------


def build_sar_analytics_card(panel: SARChartsPanel, parent: QWidget) -> QFrame:
    """Create the resizable, editable MedChem SAR Analytics tabbed card."""
    card = QFrame(parent)
    card.setObjectName("sar_analytics_card")
    card.setProperty("surface", "card")
    sal = QVBoxLayout(card)
    sal.setContentsMargins(12, 10, 12, 10)
    sal.setSpacing(6)

    sa_hdr = QHBoxLayout()
    sa_title = QLabel("MedChem SAR Analytics", card)
    sa_title.setProperty("role", "card_title")
    panel.sar_basis_pill = QLabel("Basis: Computational", card)
    panel.sar_basis_pill.setObjectName("sar_basis_pill")
    panel.sar_basis_pill.setProperty("pill", "info")
    sa_hdr.addWidget(sa_title, 1)
    sa_hdr.addWidget(panel.sar_basis_pill)
    sal.addLayout(sa_hdr)

    panel.sar_analytics_tabs = QTabWidget(card)
    panel.sar_analytics_tabs.setObjectName("sar_analytics_tabs")

    # Tab 1: Pareto MPO
    pareto_tab = QWidget(panel.sar_analytics_tabs)
    p_lay = QVBoxLayout(pareto_tab)
    p_lay.setContentsMargins(6, 6, 6, 6)
    p_lay.setSpacing(6)
    p_bar = QHBoxLayout()
    p_bar.setSpacing(8)
    p_basis_lbl = QLabel("Basis:", pareto_tab)
    p_basis_lbl.setProperty("role", "muted")
    panel.pareto_basis_combo = QComboBox(pareto_tab)
    panel.pareto_basis_combo.setObjectName("sar_pareto_basis_combo")
    panel.pareto_basis_combo.addItem("Auto (Exp ≥ 2)", "auto")
    panel.pareto_basis_combo.addItem("Computational", "computational")
    panel.pareto_basis_combo.addItem("Experimental", "experimental")
    panel.pareto_qed_cb = QCheckBox("QED", pareto_tab)
    panel.pareto_qed_cb.setObjectName("sar_pareto_chk_qed")
    panel.pareto_qed_cb.setChecked(True)
    panel.pareto_geom_cb = QCheckBox("Strain / Lipinski", pareto_tab)
    panel.pareto_geom_cb.setObjectName("sar_pareto_chk_geom")
    panel.pareto_geom_cb.setChecked(True)
    panel.pareto_herg_cb = QCheckBox("hERG", pareto_tab)
    panel.pareto_herg_cb.setObjectName("sar_pareto_chk_herg")
    panel.pareto_herg_cb.setChecked(True)
    p_bar.addWidget(p_basis_lbl)
    p_bar.addWidget(panel.pareto_basis_combo)
    p_bar.addWidget(panel.pareto_qed_cb)
    p_bar.addWidget(panel.pareto_geom_cb)
    p_bar.addWidget(panel.pareto_herg_cb)
    p_bar.addStretch(1)
    p_lay.addLayout(p_bar)

    panel.pareto_table = QTableWidget(0, 7, pareto_tab)
    panel.pareto_table.setObjectName("sar_pareto_table")
    panel.pareto_table.setHorizontalHeaderLabels(
        ["Front", "Ligand", "Basis", "Potency / Affinity", "QED", "Strain", "Pareto Optimal"]
    )
    panel.pareto_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    _configure_interactive_table(panel.pareto_table)
    p_lay.addWidget(panel.pareto_table, 1)
    panel.sar_analytics_tabs.addTab(pareto_tab, "Pareto MPO")

    # Tab 2: Activity Cliffs & MMPs
    cliffs_tab = QWidget(panel.sar_analytics_tabs)
    c_lay = QVBoxLayout(cliffs_tab)
    c_lay.setContentsMargins(6, 6, 6, 6)
    c_lay.setSpacing(6)
    c_bar = QHBoxLayout()
    c_bar.setSpacing(6)
    panel.cliff_tc_spin = QDoubleSpinBox(cliffs_tab)
    panel.cliff_tc_spin.setObjectName("sar_cliff_tc_spin")
    panel.cliff_tc_spin.setRange(0.20, 0.95)
    panel.cliff_tc_spin.setSingleStep(0.05)
    panel.cliff_tc_spin.setValue(0.55)
    panel.cliff_tc_spin.setPrefix("Min Tc: ")
    panel.cliff_high_tc_spin = QDoubleSpinBox(cliffs_tab)
    panel.cliff_high_tc_spin.setObjectName("sar_cliff_high_tc_spin")
    panel.cliff_high_tc_spin.setRange(0.30, 0.95)
    panel.cliff_high_tc_spin.setSingleStep(0.05)
    panel.cliff_high_tc_spin.setValue(0.65)
    panel.cliff_high_tc_spin.setPrefix("Cliff Tc ≥ ")
    panel.cliff_delta_spin = QDoubleSpinBox(cliffs_tab)
    panel.cliff_delta_spin.setObjectName("sar_cliff_delta_spin")
    panel.cliff_delta_spin.setRange(0.0, 5.0)
    panel.cliff_delta_spin.setSingleStep(0.25)
    panel.cliff_delta_spin.setValue(0.0)
    panel.cliff_delta_spin.setSpecialValueText("Cliff Δ: Auto")
    panel.cliff_delta_spin.setPrefix("Cliff Δ ≥ ")
    panel.cliff_exact_cb = QCheckBox("Exact Only", cliffs_tab)
    panel.cliff_exact_cb.setObjectName("sar_cliff_exact_cb")
    panel.cliff_exact_cb.setChecked(True)
    c_bar.addWidget(panel.cliff_tc_spin)
    c_bar.addWidget(panel.cliff_high_tc_spin)
    c_bar.addWidget(panel.cliff_delta_spin)
    c_bar.addWidget(panel.cliff_exact_cb)
    c_bar.addStretch(1)
    c_lay.addLayout(c_bar)

    panel.cliffs_table = QTableWidget(0, 7, cliffs_tab)
    panel.cliffs_table.setObjectName("sar_cliffs_table")
    panel.cliffs_table.setHorizontalHeaderLabels(
        ["Pair", "Tanimoto", "ΔMetric", "SALI", "Cliff", "MMP?", "Basis"]
    )
    panel.cliffs_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    _configure_interactive_table(panel.cliffs_table)
    c_lay.addWidget(panel.cliffs_table, 1)
    panel.sar_analytics_tabs.addTab(cliffs_tab, "Activity Cliffs && MMPs")

    # Tab 3: R-Group Series
    rg_tab = QWidget(panel.sar_analytics_tabs)
    rg_lay = QVBoxLayout(rg_tab)
    rg_lay.setContentsMargins(6, 6, 6, 6)
    rg_lay.setSpacing(6)
    rg_bar = QHBoxLayout()
    panel.core_smarts_edit = QLineEdit(rg_tab)
    panel.core_smarts_edit.setObjectName("sar_core_smarts_edit")
    panel.core_smarts_edit.setPlaceholderText("Auto MCS / Murcko core (or enter SMARTS)")
    panel.rgroup_run_btn = QPushButton("Decompose", rg_tab)
    panel.rgroup_run_btn.setObjectName("sar_btn_rgroup_run")
    panel.rgroup_run_btn.setProperty("header_btn", "bordered")
    panel.rgroup_reset_btn = QPushButton("Auto Core", rg_tab)
    panel.rgroup_reset_btn.setObjectName("sar_btn_rgroup_reset")
    panel.rgroup_reset_btn.setProperty("header_btn", "bordered")
    rg_bar.addWidget(panel.core_smarts_edit, 1)
    rg_bar.addWidget(panel.rgroup_run_btn)
    rg_bar.addWidget(panel.rgroup_reset_btn)
    rg_lay.addLayout(rg_bar)
    panel.rgroup_note_lbl = QLabel("", rg_tab)
    panel.rgroup_note_lbl.setProperty("role", "muted")
    rg_lay.addWidget(panel.rgroup_note_lbl)
    panel.rgroup_table = QTableWidget(0, 4, rg_tab)
    panel.rgroup_table.setObjectName("sar_rgroup_table")
    panel.rgroup_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    _configure_interactive_table(panel.rgroup_table)
    rg_lay.addWidget(panel.rgroup_table, 1)
    panel.sar_analytics_tabs.addTab(rg_tab, "R-Group Series")

    # Tab 4: Experimental Assays (inline editable bioactivity records)
    assays_tab = QWidget(panel.sar_analytics_tabs)
    a_lay = QVBoxLayout(assays_tab)
    a_lay.setContentsMargins(6, 6, 6, 6)
    a_lay.setSpacing(6)
    a_bar = QHBoxLayout()
    a_bar.setSpacing(6)
    panel.assays_import_btn = QPushButton("Import CSV/TSV…", assays_tab)
    panel.assays_import_btn.setObjectName("sar_btn_assays_import")
    panel.assays_import_btn.setProperty("header_btn", "bordered")
    panel.assays_clear_btn = QPushButton("Clear Selected", assays_tab)
    panel.assays_clear_btn.setObjectName("sar_btn_clear_assay")
    panel.assays_clear_btn.setProperty("header_btn", "bordered")
    panel.assays_export_btn = QPushButton("Export Assays CSV…", assays_tab)
    panel.assays_export_btn.setObjectName("sar_btn_export_assays")
    panel.assays_export_btn.setProperty("header_btn", "bordered")
    panel.assays_note_lbl = QLabel(
        "Double-click Assay Type, Relation, Value, Unit, or Source / Notes to edit experimental data.",
        assays_tab,
    )
    panel.assays_note_lbl.setProperty("role", "muted")
    a_bar.addWidget(panel.assays_import_btn)
    a_bar.addWidget(panel.assays_clear_btn)
    a_bar.addWidget(panel.assays_export_btn)
    a_bar.addSpacing(6)
    a_bar.addWidget(panel.assays_note_lbl, 1)
    a_lay.addLayout(a_bar)

    panel.assays_table = QTableWidget(0, len(_ASSAY_HEADERS), assays_tab)
    panel.assays_table.setObjectName("sar_assays_table")
    panel.assays_table.setHorizontalHeaderLabels(_ASSAY_HEADERS)
    panel.assays_table.setEditTriggers(
        QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
    )
    _configure_interactive_table(panel.assays_table)
    a_lay.addWidget(panel.assays_table, 1)
    panel.sar_analytics_tabs.addTab(assays_tab, "Experimental Assays")

    sal.addWidget(panel.sar_analytics_tabs, 1)

    panel.pareto_basis_combo.currentIndexChanged.connect(lambda _i: refresh_pareto_table(panel))
    panel.pareto_qed_cb.toggled.connect(lambda _c: refresh_pareto_table(panel))
    panel.pareto_geom_cb.toggled.connect(lambda _c: refresh_pareto_table(panel))
    panel.pareto_herg_cb.toggled.connect(lambda _c: refresh_pareto_table(panel))
    panel.cliff_tc_spin.valueChanged.connect(lambda _v: refresh_cliffs_table(panel))
    panel.cliff_high_tc_spin.valueChanged.connect(lambda _v: refresh_cliffs_table(panel))
    panel.cliff_delta_spin.valueChanged.connect(lambda _v: refresh_cliffs_table(panel))
    panel.cliff_exact_cb.toggled.connect(lambda _c: refresh_cliffs_table(panel))
    panel.rgroup_run_btn.clicked.connect(lambda: refresh_rgroup_table(panel))
    panel.rgroup_reset_btn.clicked.connect(lambda: _reset_rgroup_core(panel))
    panel.assays_import_btn.clicked.connect(panel._browse_assays_file)
    panel.assays_clear_btn.clicked.connect(lambda: clear_selected_assay(panel))
    panel.assays_export_btn.clicked.connect(lambda: export_assays_dialog(panel))
    panel.assays_table.itemChanged.connect(lambda item: on_assay_item_changed(panel, item))
    return card


def _reset_rgroup_core(panel: SARChartsPanel) -> None:
    panel.core_smarts_edit.clear()
    refresh_rgroup_table(panel)


def refresh_pareto_table(panel: SARChartsPanel) -> None:
    if panel._project is None or not panel._project.ligands:
        panel.pareto_table.setRowCount(0)
        panel.sar_basis_pill.setText("Basis: —")
        panel.sar_basis_pill.setProperty("pill", "neutral")
        repolish(panel.sar_basis_pill)
        return

    force_basis = str(panel.pareto_basis_combo.currentData() or "auto")
    rows = compute_pareto_mpo(
        panel._project.ligands,
        include_qed=panel.pareto_qed_cb.isChecked(),
        include_geometry=panel.pareto_geom_cb.isChecked(),
        include_herg=panel.pareto_herg_cb.isChecked(),
        force_basis=force_basis,
    )
    basis = rows[0]["potency_basis"] if rows else ("experimental" if force_basis == "experimental" else "computational")
    panel.sar_basis_pill.setText(f"Basis: {basis.capitalize()}")
    panel.sar_basis_pill.setProperty("pill", "ok" if basis == "experimental" else "info")
    repolish(panel.sar_basis_pill)

    panel.pareto_table.setRowCount(len(rows))
    for r_idx, row in enumerate(rows):
        vals = [
            f"F{row['pareto_front']}",
            row["ligand_name"] or row["ligand_id"],
            row["potency_basis"],
            f"{row['potency_value']:.2f}",
            f"{row['qed']:.2f}" if row["qed"] is not None else "-",
            f"{row['strain_kcal']:.1f}" if row["strain_kcal"] is not None else "-",
            "Yes" if row["pareto_optimal"] else "No",
        ]
        for c_idx, txt in enumerate(vals):
            item = QTableWidgetItem(txt)
            item.setTextAlignment(
                (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                if c_idx == 1
                else Qt.AlignmentFlag.AlignCenter
            )
            panel.pareto_table.setItem(r_idx, c_idx, item)
    hdr = panel.pareto_table.horizontalHeader()
    for col, width in enumerate((62, 180, 105, 118, 68, 72, 100)):
        hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        panel.pareto_table.setColumnWidth(col, width)
    hdr.setStretchLastSection(True)


def refresh_cliffs_table(panel: SARChartsPanel) -> None:
    if panel._project is None or len(panel._project.ligands) < 2:
        panel.cliffs_table.setRowCount(0)
        return

    raw_delta = float(panel.cliff_delta_spin.value())
    res = compute_activity_cliffs(
        panel._project.ligands,
        min_tanimoto=float(panel.cliff_tc_spin.value()),
        cliff_tanimoto=float(panel.cliff_high_tc_spin.value()),
        cliff_delta=raw_delta if raw_delta > 0.0 else None,
        exact_only=panel.cliff_exact_cb.isChecked(),
    )
    pairs = res["pairs"]
    panel.cliffs_table.setRowCount(len(pairs))
    p = get_palette(panel._theme)
    for r_idx, pair in enumerate(pairs):
        vals = [
            f"{pair['ligand_a_name']} ↔ {pair['ligand_b_name']}",
            f"{pair['tanimoto']:.2f}",
            f"{pair['delta_metric']:.2f}",
            f"{pair['sali']:.1f}",
            "Yes" if pair["is_cliff"] else "No",
            "Yes" if pair["is_mmp_candidate"] else "No",
            pair["metric_basis"],
        ]
        for c_idx, txt in enumerate(vals):
            item = QTableWidgetItem(txt)
            item.setTextAlignment(
                (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                if c_idx == 0
                else Qt.AlignmentFlag.AlignCenter
            )
            if c_idx == 4 and pair["is_cliff"]:
                item.setForeground(QColor(p["warning"]))
            panel.cliffs_table.setItem(r_idx, c_idx, item)
    hdr = panel.cliffs_table.horizontalHeader()
    for col, width in enumerate((210, 78, 82, 72, 62, 66, 105)):
        hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        panel.cliffs_table.setColumnWidth(col, width)
    hdr.setStretchLastSection(True)


def refresh_rgroup_table(panel: SARChartsPanel) -> None:
    if panel._project is None or not panel._project.ligands:
        panel.rgroup_table.setRowCount(0)
        panel.rgroup_note_lbl.setText("")
        return

    core_txt = panel.core_smarts_edit.text().strip() or None
    res = compute_rgroup_decomposition(panel._project.ligands, core_smarts=core_txt)
    r_labels: list[str] = list(res.get("rgroup_labels") or [])
    rows: list[dict[str, Any]] = list(res.get("rows") or [])
    if not rows:
        panel.rgroup_table.setRowCount(0)
        panel.rgroup_note_lbl.setText(str(res.get("note") or "No matching R-group series found."))
        return
    panel.rgroup_note_lbl.setText(
        f"Core: {res.get('core_smiles') or res.get('core_smarts')}  •  "
        f"Matched: {res['matched_count']}/{len(panel._project.ligands)}"
    )
    headers = ["Ligand", "Core", *r_labels, "pActivity (Exp)", "Affinity (kcal/mol)"]
    panel.rgroup_table.setColumnCount(len(headers))
    panel.rgroup_table.setHorizontalHeaderLabels(headers)
    panel.rgroup_table.setRowCount(len(rows))
    for r_idx, row in enumerate(rows):
        p_act = row.get("p_activity")
        aff = row.get("affinity_kcal")
        vals = [
            str(row.get("ligand_name") or row.get("ligand_id")),
            str(row.get("Core") or ""),
            *(str(row.get(lbl) or "") for lbl in r_labels),
            f"{float(p_act):.2f}" if isinstance(p_act, (int, float)) else "-",
            f"{float(aff):.2f}" if isinstance(aff, (int, float)) else "-",
        ]
        for c_idx, txt in enumerate(vals):
            item = QTableWidgetItem(txt)
            item.setToolTip(txt)
            panel.rgroup_table.setItem(r_idx, c_idx, item)
    hdr = panel.rgroup_table.horizontalHeader()
    panel.rgroup_table.resizeColumnsToContents()
    for col in range(len(headers)):
        hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
    hdr.setStretchLastSection(True)


def refresh_assays_table(panel: SARChartsPanel) -> None:
    if panel._project is None or not panel._project.ligands:
        panel.assays_table.setRowCount(0)
        panel.assays_export_btn.setEnabled(False)
        return

    any_assay = any(
        isinstance(lig.experimental_assay, dict) and lig.experimental_assay.get("p_activity") is not None
        for lig in panel._project.ligands
    )
    panel.assays_export_btn.setEnabled(any_assay)

    panel._populating_assays = True
    try:
        panel.assays_table.setRowCount(len(panel._project.ligands))
        for r_idx, lig in enumerate(panel._project.ligands):
            assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
            p_act = assay.get("p_activity")
            e_le = assay.get("e_le")
            e_lle = assay.get("e_lle")
            raw_val = assay.get("value")
            vals = [
                lig.name or lig.id,
                str(assay.get("assay_type") or "IC50"),
                str(assay.get("relation") or "="),
                "" if raw_val is None else str(raw_val),
                str(assay.get("unit") or "nM"),
                f"{float(p_act):.2f}" if isinstance(p_act, (int, float)) else "-",
                f"{float(e_le):.3f}" if isinstance(e_le, (int, float)) else "-",
                f"{float(e_lle):.2f}" if isinstance(e_lle, (int, float)) else "-",
                str(assay.get("source") or ""),
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, lig.id)
                if c_idx in (0, 5, 6, 7):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    if c_idx in (0, 8)
                    else Qt.AlignmentFlag.AlignCenter
                )
                item.setToolTip(txt)
                panel.assays_table.setItem(r_idx, c_idx, item)
    finally:
        panel._populating_assays = False

    hdr = panel.assays_table.horizontalHeader()
    for col, width in enumerate((140, 82, 64, 86, 66, 98, 68, 68, 150)):
        hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        panel.assays_table.setColumnWidth(col, width)
    hdr.setStretchLastSection(True)


def _cell_text(table: QTableWidget, row: int, col: int) -> str:
    cell = table.item(row, col)
    return cell.text().strip() if cell is not None else ""


def on_assay_item_changed(panel: SARChartsPanel, item: QTableWidgetItem) -> None:
    if panel._populating_assays or panel._project is None:
        return
    if item.column() not in (1, 2, 3, 4, 8):
        return
    row = item.row()
    id_cell = panel.assays_table.item(row, 0)
    lig_id = str(id_cell.data(Qt.ItemDataRole.UserRole) or "") if id_cell is not None else ""
    lig = panel._project.get_ligand(lig_id)
    if lig is None:
        return

    assay_type = _cell_text(panel.assays_table, row, 1) or "IC50"
    relation = _cell_text(panel.assays_table, row, 2) or "="
    val_txt = _cell_text(panel.assays_table, row, 3)
    unit = _cell_text(panel.assays_table, row, 4) or ("pActivity" if assay_type.lower().startswith("p") else "nM")
    source = _cell_text(panel.assays_table, row, 8) or "Manual Entry"

    if not val_txt:
        # Editing Source/Type/Unit on an empty row shouldn't error out
        if item.column() != 3:
            return
        set_ligand_experimental_assay(lig, assay_type=assay_type, value=None)
        panel.assays_note_lbl.setText(f"Cleared experimental assay for {lig.name or lig.id}.")
    else:
        try:
            rec = set_ligand_experimental_assay(
                lig,
                assay_type=assay_type,
                value=val_txt,
                unit=unit,
                relation=relation,
                source=source,
            )
        except ValueError as exc:
            panel.assays_note_lbl.setText(f"Invalid entry for {lig.name or lig.id}: {exc}")
            refresh_assays_table(panel)
            return
        if rec is not None:
            panel.assays_note_lbl.setText(
                f"Updated {lig.name or lig.id}: {rec['assay_type']} {rec['relation']}{rec['value']} {rec['unit']} "
                f"(pActivity = {rec['p_activity']:.2f}, basis: experimental)."
            )

    _persist_project_safely(panel)
    panel._reload_records_and_charts()
    refresh_assays_table(panel)
    refresh_pareto_table(panel)
    refresh_cliffs_table(panel)
    refresh_rgroup_table(panel)
    panel.project_data_changed.emit()


def clear_selected_assay(panel: SARChartsPanel) -> None:
    if panel._project is None:
        return
    selected = panel.assays_table.selectionModel().selectedRows()
    if not selected:
        return
    cleared = 0
    for idx in selected:
        id_cell = panel.assays_table.item(idx.row(), 0)
        lig_id = str(id_cell.data(Qt.ItemDataRole.UserRole) or "") if id_cell is not None else ""
        lig = panel._project.get_ligand(lig_id)
        if lig is not None and lig.experimental_assay:
            set_ligand_experimental_assay(lig, assay_type="", value=None)
            cleared += 1
    if cleared:
        _persist_project_safely(panel)
        panel.assays_note_lbl.setText(f"Cleared experimental assay on {cleared} ligand(s).")
        panel._reload_records_and_charts()
        refresh_assays_table(panel)
        refresh_pareto_table(panel)
        refresh_cliffs_table(panel)
        refresh_rgroup_table(panel)
        panel.project_data_changed.emit()


def export_assays_dialog(panel: SARChartsPanel) -> None:
    if panel._project is None:
        return
    default_path = str(panel._project.results_dir / f"{panel._project.name}_experimental_assays.csv")
    chosen, _ = QFileDialog.getSaveFileName(
        panel,
        "Export Experimental Assays",
        default_path,
        "CSV Table (*.csv);;All Files (*)",
    )
    if not chosen:
        return
    try:
        written = export_experimental_assays_csv(panel._project, chosen)
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(panel, "Export Failed", str(exc))
        return
    panel.log_message.emit("success", f"Exported experimental assays: {written}")
    QMessageBox.information(panel, "Assays Exported", f"Saved experimental assays to:\n{written}")
