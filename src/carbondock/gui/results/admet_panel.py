"""Dedicated ADMET Predictions, BOILED-Egg, Oral Bioavailability Radar & Drug-Likeness Rules panel."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.admet_charts import (
    classify_boiled_egg,
    compute_medchem_rule_profile,
    export_admet_chart_svg,
    render_bioavailability_radar_svg,
    render_boiled_egg_svg,
)
from carbondock.analysis.admet_service import (
    ADMET_ENDPOINTS,
    export_admet_csv,
    export_admet_xlsx,
    project_has_admet,
    recompute_admet_flags,
)
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import LigandItem, Project
from carbondock.core.project_io import save_project
from carbondock.gui.shell.table_utils import fit_adaptive_table_columns, install_adaptive_table_columns
from carbondock.gui.theme import get_palette, normalize_theme, repolish
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.viewers.image_viewer_dialog import SvgChartCard

_SHORT_EP_LABELS: dict[str, str] = {
    "Solubility_AqSolDB": "Sol (logS)",
    "Caco2_Wang": "Caco-2",
    "HIA_Hou": "HIA",
    "Bioavailability_Ma": "Bioavail.",
    "BBB_Martins": "BBB",
    "PPBR_AZ": "PPBR (%)",
    "CYP2D6_Veith": "CYP2D6",
    "CYP3A4_Veith": "CYP3A4",
    "hERG": "hERG",
    "AMES": "AMES",
    "DILI": "DILI",
    "ClinTox": "ClinTox",
}

_EP_TOOLTIPS: dict[str, str] = {
    "Ligand": "Compound name or identifier.",
    "Domain": "Applicability domain status relative to predictor chemical space.",
    "Sol (logS)": "Aqueous solubility (log mol/L); ≤ -5.0 flagged as caution.",
    "Caco-2": "Caco-2 intestinal permeability (log cm/s); ≤ -5.5 flagged as caution.",
    "HIA": "Human intestinal absorption probability; ≤ 0.50 flagged as caution.",
    "Bioavail.": "Oral bioavailability probability; ≤ 0.50 flagged as caution.",
    "BBB": "Blood-brain barrier permeability probability.",
    "PPBR (%)": "Plasma protein binding rate (%).",
    "CYP2D6": "CYP2D6 inhibition probability; ≥ 0.70 flagged as caution.",
    "CYP3A4": "CYP3A4 inhibition probability; ≥ 0.70 flagged as caution.",
    "hERG": "hERG cardiotoxicity blockade probability.",
    "AMES": "Ames mutagenicity probability.",
    "DILI": "Drug-induced liver injury probability.",
    "ClinTox": "Clinical trial toxicity probability.",
    "Flags": "High-risk and caution flags evaluated against the active thresholds.",
    "Review Notes": "Double-click to record editable medicinal chemistry review notes.",
}

_PARAMS_HEADERS = [
    "Ligand",
    "MW",
    "cLogP",
    "TPSA",
    "HBD",
    "HBA",
    "RotB",
    "Fsp³",
    "QED",
    "ESOL logS",
    "BOILED-Egg",
    "Lipinski",
    "Veber",
    "Ghose",
    "Egan",
    "Pfizer 3/75",
    "GSK 4/400",
    "Abbott F",
    "Alerts",
]


def _make_splitter(orientation: Qt.Orientation, object_name: str, parent: QWidget) -> QSplitter:
    sp = QSplitter(orientation, parent)
    sp.setObjectName(object_name)
    sp.setHandleWidth(6)
    sp.setChildrenCollapsible(False)
    return sp


class ADMETPanel(QWidget):
    """Comprehensive Step 8 tab: BOILED-Egg, Oral Radar, 12 ADMET Endpoints & Drug-Likeness Rules."""

    run_admet_requested = Signal()
    project_data_changed = Signal()
    log_message = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("admet_panel")
        self._project: Project | None = None
        self._config: CarbonDockConfig | None = None
        self._selected_ligand: LigandItem | None = None
        self._theme = "light"
        self._populating_admet = False
        self._active_ep_specs = list(ADMET_ENDPOINTS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        root = QVBoxLayout(body)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)

        # Top 2-Row MedChem Developability & Actions Card
        self.dev_card = QFrame(body)
        self.dev_card.setObjectName("admet_dev_card")
        self.dev_card.setProperty("surface", "card")
        dev_outer = QVBoxLayout(self.dev_card)
        dev_outer.setContentsMargins(14, 9, 14, 9)
        dev_outer.setSpacing(6)

        dev_top = QHBoxLayout()
        dev_top.setSpacing(6)
        self.dev_heading_lbl = QLabel("MedChem Developability:", self.dev_card)
        self.dev_heading_lbl.setProperty("role", "title_md")
        dev_top.addWidget(self.dev_heading_lbl, 1)

        self.run_admet_btn = QPushButton("Run ADMET", self.dev_card)
        self.run_admet_btn.setObjectName("admet_btn_run")
        self.run_admet_btn.setProperty("variant", "primary")
        self.run_admet_btn.setToolTip(
            "Run ADMET predictions (ADMET-AI ML if installed, otherwise RDKit Empirical ESOL/BOILED-Egg/Alerts)"
        )
        self.save_svg_btn = QPushButton("Save SVGs…", self.dev_card)
        self.save_svg_btn.setObjectName("admet_btn_save_svgs")
        self.save_svg_btn.setProperty("header_btn", "bordered")
        self.save_svg_btn.setToolTip("Export BOILED-Egg and Oral Bioavailability Radar SVG charts")
        self.export_admet_btn = QPushButton("Export ADMET…", self.dev_card)
        self.export_admet_btn.setObjectName("admet_btn_export")
        self.export_admet_btn.setProperty("header_btn", "bordered")
        self.export_admet_btn.setToolTip("Export ADMET predictions, flags, and review notes to CSV or Excel (.xlsx)")
        self.export_admet_btn.setEnabled(False)
        dev_top.addWidget(self.run_admet_btn)
        dev_top.addWidget(self.save_svg_btn)
        dev_top.addWidget(self.export_admet_btn)
        dev_outer.addLayout(dev_top)

        dl = QHBoxLayout()
        dl.setSpacing(10)

        def _metric_pair(caption: str) -> QLabel:
            lbl = QLabel(caption, self.dev_card)
            lbl.setProperty("role", "dev_metric_lbl")
            val = QLabel("—", self.dev_card)
            val.setProperty("role", "dev_metric_val")
            dl.addWidget(lbl)
            dl.addWidget(val)
            return val

        self.dev_qed_lbl = _metric_pair("QED:")
        self.dev_fsp3_lbl = _metric_pair("Fsp³:")
        self.dev_strain_lbl = _metric_pair("Strain:")
        dl.addStretch(1)
        self.dev_alerts_lbl = QLabel("PAINS / Brenk: —", self.dev_card)
        self.dev_alerts_lbl.setProperty("pill", "neutral")
        self.dev_admet_pill = QLabel("ADMET: Not Run", self.dev_card)
        self.dev_admet_pill.setObjectName("admet_status_pill")
        self.dev_admet_pill.setProperty("pill", "neutral")
        dl.addWidget(self.dev_alerts_lbl)
        dl.addWidget(self.dev_admet_pill)
        dev_outer.addLayout(dl)
        root.addWidget(self.dev_card)

        # Campaign KPI Summary Strip
        kpi_strip = QFrame(body)
        kpi_strip.setObjectName("admet_kpi_strip")
        kpi_strip.setProperty("surface", "subtle")
        kl = QHBoxLayout(kpi_strip)
        kl.setContentsMargins(10, 5, 10, 5)
        kl.setSpacing(6)

        self.summary_profiled_pill = QLabel("Profiled: 0/0", kpi_strip)
        self.summary_profiled_pill.setObjectName("admet_kpi_profiled")
        self.summary_profiled_pill.setProperty("pill", "info")
        self.summary_bbb_pill = QLabel("BBB+ (Yolk): 0", kpi_strip)
        self.summary_bbb_pill.setObjectName("admet_kpi_bbb")
        self.summary_bbb_pill.setProperty("pill", "neutral")
        self.summary_hia_pill = QLabel("HIA+ (White): 0", kpi_strip)
        self.summary_hia_pill.setObjectName("admet_kpi_hia")
        self.summary_hia_pill.setProperty("pill", "neutral")
        self.summary_risk_pill = QLabel("High-Risk: 0", kpi_strip)
        self.summary_risk_pill.setObjectName("admet_kpi_high_risk")
        self.summary_risk_pill.setProperty("pill", "neutral")
        self.summary_domain_pill = QLabel("OOD: 0", kpi_strip)
        self.summary_domain_pill.setObjectName("admet_kpi_out_of_domain")
        self.summary_domain_pill.setProperty("pill", "neutral")
        self.admet_basis_pill = QLabel("Not Run", kpi_strip)
        self.admet_basis_pill.setObjectName("admet_basis_pill")
        self.admet_basis_pill.setProperty("pill", "neutral")

        for pill in (
            self.summary_profiled_pill,
            self.summary_bbb_pill,
            self.summary_hia_pill,
            self.summary_risk_pill,
            self.summary_domain_pill,
        ):
            kl.addWidget(pill)
        kl.addStretch(1)
        kl.addWidget(self.admet_basis_pill)
        root.addWidget(kpi_strip)

        # Primary vertical splitter: Top Tables (generous height) vs Bottom Charts (BOILED-Egg | Oral Radar)
        self.admet_main_splitter = _make_splitter(Qt.Orientation.Vertical, "admet_main_splitter", body)

        # Top Sub-Tabs: 12 ADMET Endpoints | Physicochemical & Drug-Likeness Rules
        self.admet_sub_tabs = QTabWidget(self.admet_main_splitter)
        self.admet_sub_tabs.setObjectName("admet_sub_tabs")
        self.admet_sub_tabs.setMinimumHeight(335)

        # Sub-tab 1: ADMET Endpoints (12)
        self.admet_card = QFrame(self.admet_sub_tabs)
        self.admet_card.setObjectName("admet_card")
        self.admet_card.setProperty("surface", "card")
        al = QVBoxLayout(self.admet_card)
        al.setContentsMargins(12, 10, 12, 10)
        al.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.admet_title_lbl = QLabel("ADMET Predictions", self.admet_card)
        self.admet_title_lbl.setProperty("role", "card_title")
        self.admet_category_combo = QComboBox(self.admet_card)
        self.admet_category_combo.setObjectName("admet_category_combo")
        for lbl, key in (
            ("All (12)", "All"),
            ("Absorption (4)", "Absorption"),
            ("Distribution (2)", "Distribution"),
            ("Metabolism (2)", "Metabolism"),
            ("Toxicity (4)", "Toxicity"),
        ):
            self.admet_category_combo.addItem(lbl, key)
        hint_lbl = QLabel("Double-click Review Notes", self.admet_card)
        hint_lbl.setProperty("role", "muted")
        hdr.addWidget(self.admet_title_lbl, 1)
        hdr.addWidget(self.admet_category_combo)
        hdr.addWidget(hint_lbl)
        al.addLayout(hdr)

        tbar = QHBoxLayout()
        tbar.setSpacing(8)
        tox_lbl = QLabel("Tox High-Risk ≥", self.admet_card)
        tox_lbl.setProperty("role", "muted")
        self.admet_tox_spin = QDoubleSpinBox(self.admet_card)
        self.admet_tox_spin.setObjectName("admet_tox_spin")
        self.admet_tox_spin.setRange(0.10, 0.95)
        self.admet_tox_spin.setSingleStep(0.05)
        self.admet_tox_spin.setDecimals(2)
        self.admet_tox_spin.setValue(0.70)
        self.admet_tox_spin.setMaximumWidth(74)
        self.admet_tox_spin.setToolTip(
            "Re-evaluate hERG/AMES/DILI/ClinTox high-risk flags without altering raw predictions"
        )
        sol_lbl = QLabel("Sol Caution ≤", self.admet_card)
        sol_lbl.setProperty("role", "muted")
        self.admet_sol_spin = QDoubleSpinBox(self.admet_card)
        self.admet_sol_spin.setObjectName("admet_sol_spin")
        self.admet_sol_spin.setRange(-9.0, 0.0)
        self.admet_sol_spin.setSingleStep(0.5)
        self.admet_sol_spin.setDecimals(1)
        self.admet_sol_spin.setValue(-5.0)
        self.admet_sol_spin.setMaximumWidth(74)
        self.admet_sol_spin.setToolTip("Re-evaluate Solubility (logS) caution flag without altering raw predictions")
        self.admet_reset_thresh_btn = QPushButton("Reset", self.admet_card)
        self.admet_reset_thresh_btn.setObjectName("admet_btn_reset_thresh")
        self.admet_reset_thresh_btn.setProperty("header_btn", "bordered")
        self.admet_reset_thresh_btn.setToolTip("Restore default ADMET flagging thresholds (0.70 / -5.0)")
        tbar.addWidget(tox_lbl)
        tbar.addWidget(self.admet_tox_spin)
        tbar.addWidget(sol_lbl)
        tbar.addWidget(self.admet_sol_spin)
        tbar.addWidget(self.admet_reset_thresh_btn)
        tbar.addStretch(1)
        al.addLayout(tbar)

        self.admet_empty_lbl = QLabel(
            "No ADMET predictions yet. Click Run ADMET above to compute all 12 endpoints with ADMET-AI "
            "(when installed) or RDKit empirical rules (ESOL, BOILED-Egg, structural alerts).",
            self.admet_card,
        )
        self.admet_empty_lbl.setObjectName("admet_empty_lbl")
        self.admet_empty_lbl.setProperty("role", "step_sub")
        self.admet_empty_lbl.setWordWrap(True)
        al.addWidget(self.admet_empty_lbl)

        self.admet_table = QTableWidget(0, 4, self.admet_card)
        self.admet_table.setObjectName("admet_table")
        self.admet_table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.admet_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.admet_table.setAlternatingRowColors(True)
        self.admet_table.verticalHeader().setVisible(False)
        self.admet_table.setMinimumHeight(215)
        install_adaptive_table_columns(self.admet_table, padding=14)
        al.addWidget(self.admet_table, 1)

        # Sub-tab 2: Physicochemical & Drug-Likeness Rules
        params_card = QFrame(self.admet_sub_tabs)
        params_card.setObjectName("admet_params_card")
        params_card.setProperty("surface", "card")
        pl = QVBoxLayout(params_card)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(6)
        p_note = QLabel(
            "Computed directly from ligand structures: Lipinski Ro5, Veber, Ghose, Egan, Pfizer 3/75, GSK 4/400, "
            "Abbott Bioavailability Score, ESOL logS & BOILED-Egg zone.",
            params_card,
        )
        p_note.setProperty("role", "muted")
        p_note.setWordWrap(True)
        pl.addWidget(p_note)

        self.params_table = QTableWidget(0, len(_PARAMS_HEADERS), params_card)
        self.params_table.setObjectName("admet_params_table")
        self.params_table.setHorizontalHeaderLabels(_PARAMS_HEADERS)
        self.params_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.params_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.params_table.setAlternatingRowColors(True)
        self.params_table.verticalHeader().setVisible(False)
        self.params_table.setMinimumHeight(215)
        install_adaptive_table_columns(self.params_table, padding=14)
        pl.addWidget(self.params_table, 1)

        self.admet_sub_tabs.addTab(self.admet_card, "ADMET Endpoints (12)")
        self.admet_sub_tabs.addTab(params_card, "Physicochemical && Drug-Likeness Rules")
        self.admet_main_splitter.addWidget(self.admet_sub_tabs)

        # Bottom Charts: spacious side-by-side clickable SVG cards (click to zoom & save)
        self.charts_splitter = _make_splitter(Qt.Orientation.Horizontal, "admet_charts_splitter", self.admet_main_splitter)
        self.charts_splitter.setMinimumHeight(305)
        self.boiled_egg_card = SvgChartCard(
            "BOILED-Egg Permeability Map",
            default_stem="boiled_egg",
            theme=self._theme,
            parent=self.charts_splitter,
        )
        self.boiled_egg_card.setObjectName("admet_boiled_egg_card")
        self.boiled_egg_card.setMinimumHeight(295)
        self.radar_card = SvgChartCard(
            "Oral Bioavailability Radar",
            default_stem="bioavailability_radar",
            theme=self._theme,
            parent=self.charts_splitter,
        )
        self.radar_card.setObjectName("admet_radar_card")
        self.radar_card.setMinimumHeight(295)
        self.charts_splitter.addWidget(self.boiled_egg_card)
        self.charts_splitter.addWidget(self.radar_card)
        self.charts_splitter.setStretchFactor(0, 56)
        self.charts_splitter.setStretchFactor(1, 44)
        self.charts_splitter.setSizes([470, 370])
        self.admet_main_splitter.addWidget(self.charts_splitter)

        self.admet_main_splitter.setStretchFactor(0, 52)
        self.admet_main_splitter.setStretchFactor(1, 48)
        self.admet_main_splitter.setSizes([355, 320])
        root.addWidget(self.admet_main_splitter, 1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.run_admet_btn.clicked.connect(self.run_admet_requested.emit)
        self.save_svg_btn.clicked.connect(self._export_svgs_dialog)
        self.export_admet_btn.clicked.connect(self._export_admet_dialog)
        self.admet_category_combo.currentIndexChanged.connect(lambda _i: self._refresh_admet_table(sync_thresholds=False))
        self.admet_tox_spin.valueChanged.connect(lambda _v: self._on_thresholds_changed())
        self.admet_sol_spin.valueChanged.connect(lambda _v: self._on_thresholds_changed())
        self.admet_reset_thresh_btn.clicked.connect(self._reset_thresholds)
        self.admet_table.itemChanged.connect(self._on_admet_item_changed)
        self.admet_table.itemSelectionChanged.connect(self._on_admet_row_selected)
        self.params_table.itemSelectionChanged.connect(self._on_params_row_selected)
        self.apply_theme("light")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.run_admet_btn.setIcon(svg_icon("sparkles", color=p["primary_text"], size=14, theme=self._theme))
        self.save_svg_btn.setIcon(svg_icon("export", color=p["text"], size=14, theme=self._theme))
        self.export_admet_btn.setIcon(svg_icon("export", color=p["text"], size=14, theme=self._theme))
        self.boiled_egg_card.apply_theme(self._theme)
        self.radar_card.apply_theme(self._theme)
        self._refresh_charts()
        self._refresh_developability_strip()
        self._refresh_admet_table(sync_thresholds=False)
        self._refresh_params_table()

    def set_config(self, config: CarbonDockConfig) -> None:
        self._config = config
        self._refresh_admet_table(sync_thresholds=True)

    def set_project(self, project: Project | None) -> None:
        self._project = project
        if self._selected_ligand is None and project is not None and project.ligands:
            self._selected_ligand = project.ligands[0]
        elif project is None:
            self._selected_ligand = None
        elif self._selected_ligand is not None:
            found = project.get_ligand(self._selected_ligand.id)
            self._selected_ligand = found if found is not None else (project.ligands[0] if project.ligands else None)
        self._refresh_charts()
        self._refresh_developability_strip()
        self._refresh_admet_table(sync_thresholds=True)
        self._refresh_params_table()

    def set_selected_ligand(self, ligand: LigandItem | None) -> None:
        self._selected_ligand = ligand
        self._refresh_charts()
        self._refresh_developability_strip()

    def set_admet_running(self, running: bool, message: str = "") -> None:
        self.run_admet_btn.setEnabled(not running)
        if running:
            self.dev_admet_pill.setText(message or "ADMET: Running…")
            self.dev_admet_pill.setProperty("pill", "info")
            repolish(self.dev_admet_pill)
        else:
            self._refresh_developability_strip()

    def export_admet_to_path(self, output_path: Path | str) -> Path:
        """Export the active project's ADMET predictions to CSV or XLSX based on file extension."""
        if self._project is None or not project_has_admet(self._project):
            raise ValueError("No ADMET predictions available to export.")
        out = Path(output_path)
        if out.suffix.lower() == ".xlsx":
            return export_admet_xlsx(self._project, out)
        return export_admet_csv(self._project, out)

    def _refresh_charts(self) -> None:
        sel_id = self._selected_ligand.id if self._selected_ligand is not None else None
        radar_title = (
            f"Oral Bioavailability Radar — {self._selected_ligand.name}"
            if self._selected_ligand is not None and self._selected_ligand.name
            else "Oral Bioavailability Radar"
        )
        self.radar_card.set_title(radar_title)
        self.boiled_egg_card.set_svg(
            render_boiled_egg_svg(self._project, selected_ligand_id=sel_id, theme=self._theme, width=560, height=330)
        )
        self.radar_card.set_svg(
            render_bioavailability_radar_svg(self._selected_ligand, theme=self._theme, width=440, height=330)
        )

    def _on_admet_row_selected(self) -> None:
        if self._project is None or self._populating_admet:
            return
        rows = self.admet_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.admet_table.item(rows[0].row(), 0)
        lig = self._project.get_ligand(str(cell.data(Qt.ItemDataRole.UserRole) or "")) if cell is not None else None
        if lig is not None:
            self.set_selected_ligand(lig)

    def _on_params_row_selected(self) -> None:
        if self._project is None:
            return
        rows = self.params_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.params_table.item(rows[0].row(), 0)
        lig = self._project.get_ligand(str(cell.data(Qt.ItemDataRole.UserRole) or "")) if cell is not None else None
        if lig is not None:
            self.set_selected_ligand(lig)

    def _persist_project_safely(self) -> None:
        if self._project is None:
            return
        try:
            save_project(self._project)
        except Exception as exc:  # noqa: BLE001
            self.log_message.emit("warning", f"Could not save project after ADMET edit: {exc}")

    def _sync_threshold_spinboxes(self, rows: list[tuple[LigandItem, dict[str, Any]]]) -> None:
        default_hr = float(self._config.admet.high_risk_cutoff) if self._config is not None else 0.70
        default_sol = float(self._config.admet.low_solubility_cutoff) if self._config is not None else -5.0
        custom: dict[str, Any] = {}
        for _lig, prof in rows:
            if isinstance(prof.get("custom_thresholds"), dict):
                custom = prof["custom_thresholds"]
                break
        hr = float(custom.get("high_risk", default_hr)) if custom else default_hr
        sol = float(custom.get("low_solubility", default_sol)) if custom else default_sol
        self.admet_tox_spin.blockSignals(True)
        self.admet_sol_spin.blockSignals(True)
        self.admet_tox_spin.setValue(hr)
        self.admet_sol_spin.setValue(sol)
        self.admet_tox_spin.blockSignals(False)
        self.admet_sol_spin.blockSignals(False)

    def _refresh_developability_strip(self) -> None:
        lig = self._selected_ligand
        if lig is None:
            self.dev_heading_lbl.setText("MedChem Developability:")
            self.dev_qed_lbl.setText("—")
            self.dev_fsp3_lbl.setText("—")
            self.dev_strain_lbl.setText("—")
            self.dev_alerts_lbl.setText("PAINS / Brenk: —")
            self.dev_alerts_lbl.setProperty("pill", "neutral")
            self.dev_admet_pill.setText("ADMET: Not Run")
            self.dev_admet_pill.setProperty("pill", "neutral")
            repolish(self.dev_alerts_lbl)
            repolish(self.dev_admet_pill)
            return

        d = lig.descriptors
        self.dev_heading_lbl.setText(f"MedChem Developability ({lig.name}):")
        self.dev_qed_lbl.setText(f"{d.qed:.2f}" if d.qed is not None else "—")
        self.dev_fsp3_lbl.setText(f"{d.fsp3:.2f}" if d.fsp3 is not None else "—")
        best = lig.best_target_pose
        strain_val = (
            best.audit.get("conformational_strain", {}).get("strain_kcal")
            if (best is not None and isinstance(best.audit, dict) and isinstance(best.audit.get("conformational_strain"), dict))
            else None
        )
        if isinstance(strain_val, (int, float)):
            self.dev_strain_lbl.setText(f"{strain_val:.1f} kcal/mol")
            self.dev_strain_lbl.setProperty("role", "dev_metric_warn" if strain_val > 10.0 else "dev_metric_ok")
        else:
            self.dev_strain_lbl.setText("—")
            self.dev_strain_lbl.setProperty("role", "dev_metric_val")
        repolish(self.dev_strain_lbl)

        n_alerts = len(d.pains_alerts) + len(d.brenk_alerts)
        if n_alerts == 0:
            self.dev_alerts_lbl.setText("PAINS / Brenk: 0 Alerts")
            self.dev_alerts_lbl.setProperty("pill", "ok")
        else:
            self.dev_alerts_lbl.setText(f"PAINS: {len(d.pains_alerts)} · Brenk: {len(d.brenk_alerts)}")
            self.dev_alerts_lbl.setProperty("pill", "warn")
        repolish(self.dev_alerts_lbl)

        admet = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
        preds = admet.get("predictions") if isinstance(admet.get("predictions"), dict) else {}
        if preds:
            high_n = len(admet.get("high_risk_flags") or [])
            dom = str((admet.get("applicability") or {}).get("domain_status") or "in_domain")
            self.dev_admet_pill.setText(f"ADMET: {'Review' if (high_n or dom == 'out_of_domain') else 'OK'} ({dom})")
            self.dev_admet_pill.setProperty("pill", "warn" if (high_n or dom == "out_of_domain") else "ok")
        else:
            self.dev_admet_pill.setText("ADMET: Not Run")
            self.dev_admet_pill.setProperty("pill", "neutral")
        repolish(self.dev_admet_pill)

    def _refresh_kpis(self, rows: list[tuple[LigandItem, dict[str, Any]]]) -> None:
        ligs = self._project.ligands if self._project is not None else []
        bbb_n = sum(1 for l in ligs if classify_boiled_egg(l.descriptors.tpsa, l.descriptors.logp) == "BBB (Yolk)")
        hia_n = sum(1 for l in ligs if classify_boiled_egg(l.descriptors.tpsa, l.descriptors.logp) == "HIA (White)")
        self.summary_profiled_pill.setText(f"Profiled: {len(rows)}/{len(ligs)}")
        self.summary_bbb_pill.setText(f"BBB+ (Yolk): {bbb_n}")
        self.summary_bbb_pill.setProperty("pill", "warn" if bbb_n else "neutral")
        self.summary_hia_pill.setText(f"HIA+ (White): {hia_n}")
        self.summary_hia_pill.setProperty("pill", "info" if hia_n else "neutral")
        high_n = sum(1 for _l, pr in rows if pr.get("high_risk_flags"))
        ood_n = sum(1 for _l, pr in rows if str((pr.get("applicability") or {}).get("domain_status") or "") == "out_of_domain")
        self.summary_risk_pill.setText(f"High-Risk: {high_n}")
        self.summary_risk_pill.setProperty("pill", "warn" if high_n else ("ok" if rows else "neutral"))
        self.summary_domain_pill.setText(f"OOD: {ood_n}")
        self.summary_domain_pill.setProperty("pill", "warn" if ood_n else ("ok" if rows else "neutral"))
        for w in (self.summary_bbb_pill, self.summary_hia_pill, self.summary_risk_pill, self.summary_domain_pill):
            repolish(w)

    def _refresh_admet_table(self, *, sync_thresholds: bool = False) -> None:
        cat = str(self.admet_category_combo.currentData() or "All")
        ep_specs = list(ADMET_ENDPOINTS) if cat == "All" else [e for e in ADMET_ENDPOINTS if e.category == cat]
        self._active_ep_specs = ep_specs
        headers = ["Ligand", "Domain", *(_SHORT_EP_LABELS.get(e.key, e.label) for e in ep_specs), "Flags", "Review Notes"]

        rows: list[tuple[LigandItem, dict[str, Any]]] = []
        if self._project is not None:
            for lig in self._project.ligands:
                prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
                if isinstance(prof.get("predictions"), dict) and prof["predictions"]:
                    rows.append((lig, prof))
        self._refresh_kpis(rows)

        self._populating_admet = True
        try:
            self.admet_table.clear()
            self.admet_table.setColumnCount(len(headers))
            self.admet_table.setHorizontalHeaderLabels(headers)
            for col, h_txt in enumerate(headers):
                hi = self.admet_table.horizontalHeaderItem(col)
                if hi is not None and h_txt in _EP_TOOLTIPS:
                    hi.setToolTip(_EP_TOOLTIPS[h_txt])

            if sync_thresholds:
                self._sync_threshold_spinboxes(rows)

            if not rows:
                self.admet_table.setRowCount(0)
                self.export_admet_btn.setEnabled(False)
                self.admet_empty_lbl.show()
                self.admet_basis_pill.setText("Not Run")
                self.admet_basis_pill.setProperty("pill", "neutral")
                self.admet_title_lbl.setText("ADMET Predictions")
                repolish(self.admet_basis_pill)
                return

            bases = {str(prof.get("basis") or "ml_prediction") for _lig, prof in rows}
            if bases == {"rdkit_empirical"}:
                self.admet_title_lbl.setText("ADMET Predictions (RDKit Empirical)")
                self.admet_basis_pill.setText("RDKit Empirical (Rule-Based)")
            elif "rdkit_empirical" in bases:
                self.admet_title_lbl.setText("ADMET Predictions (Mixed)")
                self.admet_basis_pill.setText("Mixed (ML + RDKit)")
            else:
                self.admet_title_lbl.setText("ADMET-AI Predictions")
                self.admet_basis_pill.setText("ADMET-AI (ML Prediction)")
            self.admet_basis_pill.setProperty("pill", "info")
            repolish(self.admet_basis_pill)
            self.admet_empty_lbl.hide()
            self.export_admet_btn.setEnabled(True)

            p = get_palette(self._theme)
            self.admet_table.setRowCount(len(rows))
            last_col = len(headers) - 1
            flags_col = last_col - 1
            for r_idx, (lig, prof) in enumerate(rows):
                preds = prof["predictions"]
                dom = str((prof.get("applicability") or {}).get("domain_status") or "-")
                flags = [*list(prof.get("high_risk_flags") or []), *list(prof.get("caution_flags") or [])]
                notes = str(prof.get("user_notes") or "")
                vals: list[str] = [lig.name or lig.id, dom]
                for sp in ep_specs:
                    v = preds.get(sp.key)
                    vals.append(f"{float(v):.1f}" if (sp.unit == "%" and isinstance(v, (int, float))) else (f"{float(v):.2f}" if isinstance(v, (int, float)) else "-"))
                vals.extend(["; ".join(str(f) for f in flags) if flags else "None", notes])

                for c_idx, txt in enumerate(vals):
                    item = QTableWidgetItem(txt)
                    if c_idx == 0:
                        item.setData(Qt.ItemDataRole.UserRole, lig.id)
                    if c_idx < last_col:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    else:
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(
                        (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                        if c_idx in (0, flags_col, last_col)
                        else Qt.AlignmentFlag.AlignCenter
                    )
                    if c_idx == 1 and dom == "out_of_domain":
                        item.setForeground(QColor(p["warning"]))
                    if c_idx == flags_col and prof.get("high_risk_flags"):
                        item.setForeground(QColor(p["danger"]))
                    item.setToolTip(txt or ("Double-click to add review notes" if c_idx == last_col else ""))
                    self.admet_table.setItem(r_idx, c_idx, item)
        finally:
            self._populating_admet = False

        fit_adaptive_table_columns(
            self.admet_table,
            padding=14,
            min_widths={len(headers) - 1: 120},
        )

    def _refresh_params_table(self) -> None:
        ligs = self._project.ligands if self._project is not None else []
        p = get_palette(self._theme)
        self.params_table.setRowCount(len(ligs))
        for r_idx, lig in enumerate(ligs):
            prof = compute_medchem_rule_profile(lig)

            def _f(val: float | None, fmt: str) -> str:
                return fmt.format(val) if val is not None else "—"

            def _pf(val: bool | None) -> str:
                return "—" if val is None else ("Pass" if val else "Fail")

            vals = [
                prof["name"],
                _f(prof["mw"], "{:.1f}"),
                _f(prof["logp"], "{:.2f}"),
                _f(prof["tpsa"], "{:.1f}"),
                str(prof["hbd"]) if prof["hbd"] is not None else "—",
                str(prof["hba"]) if prof["hba"] is not None else "—",
                str(prof["rot_bonds"]) if prof["rot_bonds"] is not None else "—",
                _f(prof["fsp3"], "{:.2f}"),
                _f(prof["qed"], "{:.2f}"),
                _f(prof["esol_logs"], "{:.2f}"),
                prof["boiled_egg_zone"],
                prof["lipinski_label"],
                _pf(prof["veber_pass"]),
                _pf(prof["ghose_pass"]),
                _pf(prof["egan_pass"]),
                _pf(prof["pfizer_3_75_pass"]),
                _pf(prof["gsk_4_400_pass"]),
                _f(prof["abbott_score"], "{:.2f}"),
                prof["alerts_label"],
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, lig.id)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    if c_idx in (0, 18)
                    else Qt.AlignmentFlag.AlignCenter
                )
                if txt.startswith("Fail"):
                    item.setForeground(QColor(p["danger"]))
                elif txt == "Pass" or txt == "0 Alerts":
                    item.setForeground(QColor(p["success"]))
                elif txt == "BBB (Yolk)":
                    item.setForeground(QColor(p["warning"]))
                elif txt == "HIA (White)":
                    item.setForeground(QColor(p["primary"]))
                elif txt == "Low GI":
                    item.setForeground(QColor(p["danger"]))
                elif c_idx == 18 and prof["alerts_count"] > 0:
                    item.setForeground(QColor(p["warning"]))
                self.params_table.setItem(r_idx, c_idx, item)
        fit_adaptive_table_columns(self.params_table, padding=14)

    def _on_thresholds_changed(self) -> None:
        if self._project is None or self._populating_admet:
            return
        hr = float(self.admet_tox_spin.value())
        sol = float(self.admet_sol_spin.value())
        changed = False
        for lig in self._project.ligands:
            prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
            if isinstance(prof.get("predictions"), dict) and prof["predictions"]:
                recompute_admet_flags(prof, high_risk_cutoff=hr, low_sol_cutoff=sol)
                changed = True
        if not changed:
            return
        self._persist_project_safely()
        self._refresh_admet_table(sync_thresholds=False)
        self._refresh_developability_strip()
        self.project_data_changed.emit()

    def _reset_thresholds(self) -> None:
        default_hr = float(self._config.admet.high_risk_cutoff) if self._config is not None else 0.70
        default_sol = float(self._config.admet.low_solubility_cutoff) if self._config is not None else -5.0
        self.admet_tox_spin.blockSignals(True)
        self.admet_sol_spin.blockSignals(True)
        self.admet_tox_spin.setValue(default_hr)
        self.admet_sol_spin.setValue(default_sol)
        self.admet_tox_spin.blockSignals(False)
        self.admet_sol_spin.blockSignals(False)
        self._on_thresholds_changed()

    def _on_admet_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating_admet or self._project is None:
            return
        if item.column() != self.admet_table.columnCount() - 1:
            return
        id_cell = self.admet_table.item(item.row(), 0)
        lig_id = str(id_cell.data(Qt.ItemDataRole.UserRole) or "") if id_cell is not None else ""
        lig = self._project.get_ligand(lig_id)
        if lig is None or not isinstance(lig.admet_profile, dict):
            return
        text = item.text().strip()
        if text:
            lig.admet_profile["user_notes"] = text
        else:
            lig.admet_profile.pop("user_notes", None)
        item.setToolTip(text or "Double-click to add review notes")
        self._persist_project_safely()
        self.project_data_changed.emit()

    def _export_svgs_dialog(self) -> None:
        default_dir = str(self._project.results_dir) if self._project is not None else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Save ADMET SVG Charts", default_dir)
        if not folder:
            return
        out_dir = Path(folder)
        prefix = self._project.name if self._project is not None else "carbondock"
        export_admet_chart_svg(self.boiled_egg_card.svg_xml(), out_dir / f"{prefix}_boiled_egg.svg")
        export_admet_chart_svg(self.radar_card.svg_xml(), out_dir / f"{prefix}_bioavailability_radar.svg")
        self.log_message.emit("success", f"Saved ADMET SVG charts to {out_dir}")

    def _export_admet_dialog(self) -> None:
        if self._project is None or not project_has_admet(self._project):
            QMessageBox.information(self, "No ADMET Predictions", "Run ADMET predictions first before exporting.")
            return
        default_path = str(self._project.results_dir / f"{self._project.name}_admet.csv")
        chosen, selected_filter = QFileDialog.getSaveFileName(
            self,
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
            written = self.export_admet_to_path(out)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "ADMET Export Failed", str(exc))
            return
        self.log_message.emit("success", f"Exported ADMET predictions: {written}")
        QMessageBox.information(self, "ADMET Exported", f"Saved ADMET predictions to:\n{written}")
