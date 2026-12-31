"""Step 5 — Dedicated receptor & ligand preparation with pre-docking QC summary."""

from __future__ import annotations

import csv
import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import LigandStatus, Project
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.shell.table_utils import SortableTableWidgetItem
from carbondock.gui.theme import get_palette, normalize_theme, repolish


def _make_kpi_card(title: str, value: str, parent: QWidget) -> tuple[QFrame, QLabel]:
    card = QFrame(parent)
    card.setProperty("card", True)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 10, 14, 10)
    lay.setSpacing(2)
    t_lbl = QLabel(title, card)
    t_lbl.setProperty("role", "kpi_label")
    v_lbl = QLabel(value, card)
    v_lbl.setProperty("role", "kpi_value")
    lay.addWidget(t_lbl)
    lay.addWidget(v_lbl)
    return card, v_lbl


class PrepQCStepWidget(QWidget):
    """Step 5: Run receptor + ligand preparation and inspect pre-docking QC summary."""

    prepare_requested = Signal()
    reprepare_failed_requested = Signal()
    ligand_selected = Signal(str)  # ligand_id
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step5_prep")
        self._config = config
        self._project: Project | None = None
        self._theme = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        t_col = QVBoxLayout()
        title = QLabel("5. Preparation & Pre-Docking QC", self)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Protonate and convert the curated receptor(s) and ligand library to PDBQT, then verify QC metrics before box setup.",
            self,
        )
        subtitle.setProperty("role", "muted")
        t_col.addWidget(title)
        t_col.addWidget(subtitle)
        hdr.addLayout(t_col, 1)

        self.prepare_btn = QPushButton("Prepare Receptor(s) && Ligands", self)
        self.prepare_btn.setObjectName("step5_btn_prepare")
        self.prepare_btn.setProperty("variant", "primary")
        self.prepare_btn.setMinimumHeight(34)
        self.reprep_btn = QPushButton("Re-prepare Failed", self)
        self.reprep_btn.setObjectName("step5_btn_reprep")
        self.reprep_btn.setMinimumHeight(34)
        hdr.addWidget(self.reprep_btn)
        hdr.addWidget(self.prepare_btn)
        root.addLayout(hdr)

        # Progress bar
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_lbl = QLabel("Ready to prepare receptor(s) and ligands.", self)
        self.status_lbl.setProperty("role", "muted")
        root.addWidget(self.progress_bar)
        root.addWidget(self.status_lbl)

        # KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        c1, self.kpi_rec = _make_kpi_card("RECEPTOR", "Pending", self)
        c2, self.kpi_ready = _make_kpi_card("LIGANDS READY", "0 / 0", self)
        c3, self.kpi_alerts = _make_kpi_card("PAINS / BRENK ALERTS", "0", self)
        c4, self.kpi_chiral = _make_kpi_card("UNDEFINED CHIRAL", "0", self)
        c5, self.kpi_failed = _make_kpi_card("FAILED / SKIPPED", "0", self)
        for c in (c1, c2, c3, c4, c5):
            kpi_row.addWidget(c, 1)
        root.addLayout(kpi_row)

        # Receptor QC summary card
        self.rec_qc_frame = QFrame(self)
        self.rec_qc_frame.setProperty("strip", True)
        rq_lay = QHBoxLayout(self.rec_qc_frame)
        rq_lay.setContentsMargins(12, 8, 12, 8)
        self.rec_qc_badge = QLabel("PENDING", self.rec_qc_frame)
        self.rec_qc_badge.setProperty("pill", "neutral")
        self.rec_qc_lbl = QLabel("No receptor loaded.", self.rec_qc_frame)
        self.rec_qc_lbl.setWordWrap(True)
        rq_lay.addWidget(self.rec_qc_badge)
        rq_lay.addWidget(self.rec_qc_lbl, 1)
        root.addWidget(self.rec_qc_frame)

        # Resizable vertical splitter: Ligand QC + Receptor Titration & PROPKA Log
        self.qc_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.qc_splitter.setObjectName("step5_qc_splitter")
        self.qc_splitter.setChildrenCollapsible(False)
        self.qc_splitter.setHandleWidth(6)

        qc_box = QGroupBox("Ligand Preparation && QC Details", self.qc_splitter)
        qc_lay = QVBoxLayout(qc_box)
        self.qc_table = QTableWidget(0, 9, qc_box)
        self.qc_table.setObjectName("step5_table_qc")
        self.qc_table.setHorizontalHeaderLabels(
            ["ID", "Name", "Status", "HA", "Rg (Å)", "QED", "Alerts", "Chiral ?", "Message / Output"]
        )
        hdr_v = self.qc_table.horizontalHeader()
        for col in range(8):
            hdr_v.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr_v.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self.qc_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.qc_table.setAlternatingRowColors(True)
        self.qc_table.verticalHeader().setVisible(False)
        self.qc_table.setSortingEnabled(True)
        qc_lay.addWidget(self.qc_table)

        # Receptor Titration & PROPKA Log panel
        self.titration_box = QGroupBox("Receptor Titration && PROPKA Log", self.qc_splitter)
        self.titration_box.setObjectName("step5_titration_box")
        tit_lay = QVBoxLayout(self.titration_box)
        tit_lay.setContentsMargins(10, 8, 10, 8)
        tit_lay.setSpacing(6)
        tit_bar = QHBoxLayout()
        self.titration_pill = QLabel("Pending", self.titration_box)
        self.titration_pill.setObjectName("step5_titration_pill")
        self.titration_pill.setProperty("pill", "neutral")
        self.titration_shifted_cb = QCheckBox("Show Histidines, Non-Canonical && Borderline Only", self.titration_box)
        self.titration_shifted_cb.setObjectName("step5_chk_titration_shifted")
        self.titration_shifted_cb.setChecked(True)
        self.view_propka_btn = QPushButton("View Full Log…", self.titration_box)
        self.view_propka_btn.setObjectName("step5_btn_view_propka_log")
        self.export_titration_btn = QPushButton("Export CSV", self.titration_box)
        self.export_titration_btn.setObjectName("step5_btn_export_titration")
        tit_bar.addWidget(self.titration_pill)
        tit_bar.addStretch(1)
        tit_bar.addWidget(self.titration_shifted_cb)
        tit_bar.addWidget(self.view_propka_btn)
        tit_bar.addWidget(self.export_titration_btn)
        tit_lay.addLayout(tit_bar)

        self.titration_table = QTableWidget(0, 7, self.titration_box)
        self.titration_table.setObjectName("step5_table_titration")
        self.titration_table.setHorizontalHeaderLabels(
            ["Residue", "Chain", "State", "pKa", "Model pKa", "ΔpKa", "Note"]
        )
        t_hdr = self.titration_table.horizontalHeader()
        for col in range(6):
            t_hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        t_hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.titration_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.titration_table.setAlternatingRowColors(True)
        self.titration_table.verticalHeader().setVisible(False)
        self.titration_table.setSortingEnabled(True)
        self.titration_table.setMinimumHeight(110)
        tit_lay.addWidget(self.titration_table, 1)

        self.qc_splitter.addWidget(qc_box)
        self.qc_splitter.addWidget(self.titration_box)
        self.qc_splitter.setStretchFactor(0, 3)
        self.qc_splitter.setStretchFactor(1, 2)
        root.addWidget(self.qc_splitter, 1)

        # Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 5 Settings — Preparation Parameters", self)
        sf = QFormLayout()
        self.ff_combo = QComboBox(self.settings_panel.body_widget)
        self.ff_combo.setObjectName("step5_ff_combo")
        self.ff_combo.addItems(["AMBER", "CHARMM", "PARSE", "TYL06", "PEOEPB", "SWANSON"])
        self.ph_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.ph_spin.setObjectName("step5_ph_spin")
        self.ph_spin.setRange(0.0, 14.0)
        self.ph_spin.setSingleStep(0.1)
        self.ph_spin.setValue(7.4)
        self.protonate_cb = QCheckBox("Enable pH protonation", self.settings_panel.body_widget)
        self.protonate_cb.setObjectName("step5_chk_protonate")
        self.strip_salts_cb = QCheckBox("Strip salts && counterions", self.settings_panel.body_widget)
        self.strip_salts_cb.setObjectName("step5_chk_strip_salts")
        self.tautomers_cb = QCheckBox("Canonicalize tautomers", self.settings_panel.body_widget)
        self.tautomers_cb.setObjectName("step5_chk_tautomers")
        self.enum_stereo_cb = QCheckBox("Auto-enumerate undefined chiral centers (up to 4)", self.settings_panel.body_widget)
        self.enum_stereo_cb.setObjectName("step5_chk_enum_stereo")
        self.workers_spin = QSpinBox(self.settings_panel.body_widget)
        self.workers_spin.setObjectName("step5_workers_spin")
        self.workers_spin.setRange(1, max(1, os.cpu_count() or 1))
        sf.addRow("PDB2PQR Force Field:", self.ff_combo)
        sf.addRow("Protonation pH:", self.ph_spin)
        sf.addRow(self.protonate_cb)
        sf.addRow(self.strip_salts_cb)
        sf.addRow(self.tautomers_cb)
        sf.addRow(self.enum_stereo_cb)
        sf.addRow("Parallel Workers:", self.workers_spin)
        self.settings_panel.body_layout.addLayout(sf)
        root.addWidget(self.settings_panel)

        self.prepare_btn.clicked.connect(self.prepare_requested.emit)
        self.reprep_btn.clicked.connect(self.reprepare_failed_requested.emit)
        self.qc_table.itemSelectionChanged.connect(self._on_qc_row_selected)
        self.titration_shifted_cb.toggled.connect(lambda _c: self._refresh_titration_table())
        self.view_propka_btn.clicked.connect(self._open_full_propka_log)
        self.export_titration_btn.clicked.connect(self._export_titration_csv)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self.apply_theme("light")

    def _on_qc_row_selected(self) -> None:
        rows = self.qc_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.qc_table.item(rows[0].row(), 0)
        if cell is not None and cell.text().strip():
            self.ligand_selected.emit(cell.text().strip())

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.ff_combo.setCurrentText(cfg.pdb2pqr.forcefield)
        if self._project is None:
            self.ph_spin.setValue(cfg.project.default_ph)
        self.protonate_cb.setChecked(cfg.protonation.enabled)
        self.strip_salts_cb.setChecked(cfg.protonation.strip_salts)
        self.tautomers_cb.setChecked(cfg.protonation.standardize_tautomers)
        self.enum_stereo_cb.setChecked(cfg.protonation.enumerate_undefined_stereo)
        self.workers_spin.setValue(cfg.batch.max_parallel_ligands)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.prepare_btn.setIcon(svg_icon("flask", color=p["primary_text"], size=15, theme=self._theme))
        self.reprep_btn.setIcon(svg_icon("refresh", color=p["text"], size=14, theme=self._theme))
        self.settings_panel.apply_theme(self._theme)
        if self._project is not None:
            self.refresh_from_project(self._project)

    def set_running(self, running: bool, message: str | None = None) -> None:
        self.prepare_btn.setEnabled(not running)
        self.reprep_btn.setEnabled(not running)
        self.prepare_btn.setText("Preparing..." if running else "Prepare Receptor(s) && Ligands")
        if message is not None:
            self.status_lbl.setText(message)

    def update_progress(self, done: int, total: int, message: str) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(done, total))
        else:
            self.progress_bar.setRange(0, 0)
        self.status_lbl.setText(message)

    def set_project(self, project: Project | None) -> None:
        self._project = project
        if project is not None:
            self.ph_spin.setValue(project.ph)
        self.refresh_from_project(project)

    def refresh_from_project(self, project: Project | None) -> None:
        self._project = project
        p = get_palette(self._theme)
        if project is None:
            self.kpi_rec.setText("Pending")
            self.kpi_ready.setText("0 / 0")
            self.kpi_alerts.setText("0")
            self.kpi_chiral.setText("0")
            self.kpi_failed.setText("0")
            self.rec_qc_badge.setText("PENDING")
            self.rec_qc_badge.setProperty("pill", "neutral")
            repolish(self.rec_qc_badge)
            self.rec_qc_lbl.setText("No receptor loaded.")
            self.qc_table.setRowCount(0)
            self._refresh_titration_table()
            return

        # Receptor QC
        rec = project.target
        if rec is None:
            self.kpi_rec.setText("Missing")
            self.rec_qc_badge.setText("MISSING")
            self.rec_qc_badge.setProperty("pill", "warn")
            self.rec_qc_lbl.setText("Load a Target receptor in Step 3.")
        else:
            chains_txt = ",".join(rec.selected_chains) if rec.selected_chains else "All"
            ready_rec = rec.prepared_pdbqt is not None and Path(rec.prepared_pdbqt).is_file()
            self.kpi_rec.setText("Ready" if ready_rec else "Pending")
            self.rec_qc_badge.setText("READY" if ready_rec else "PENDING")
            self.rec_qc_badge.setProperty("pill", "ok" if ready_rec else "info")
            warn_note = f" • {len(rec.health_warnings)} warning(s)" if rec.health_warnings else ""
            self.rec_qc_lbl.setText(
                f"{rec.name} — Chains: {chains_txt} • Cofactors kept: {len(rec.kept_cofactors)} "
                f"• Metals kept: {len(rec.kept_metals) if rec.metal_selection_explicit else len(rec.zn_atoms)} "
                f"• Waters: {'on (' + f'{rec.water_distance_cutoff:.1f} Å)' if rec.keep_waters else 'off'}{warn_note}"
            )
        repolish(self.rec_qc_badge)

        # Ligand QC
        ligs = project.ligands
        ready_n = sum(1 for l in ligs if l.status in {LigandStatus.READY, LigandStatus.COMPLETED})
        fail_n = sum(1 for l in ligs if l.status == LigandStatus.FAILED)
        skip_n = sum(1 for l in ligs if l.status == LigandStatus.SKIPPED)
        alert_n = sum(1 for l in ligs if l.descriptors.pains_alerts or l.descriptors.brenk_alerts)
        chiral_n = sum(1 for l in ligs if l.descriptors.unspecified_chiral_centers > 0)
        self.kpi_ready.setText(f"{ready_n} / {len(ligs)}")
        self.kpi_alerts.setText(str(alert_n))
        self.kpi_chiral.setText(str(chiral_n))
        self.kpi_failed.setText(f"{fail_n} / {skip_n}")

        was_sort = self.qc_table.isSortingEnabled()
        self.qc_table.setSortingEnabled(False)
        try:
            self.qc_table.setRowCount(len(ligs))
            for row, lig in enumerate(ligs):
                d = lig.descriptors
                alerts = ", ".join([*(f"PAINS:{a}" for a in d.pains_alerts[:1]), *(f"Brenk:{a}" for a in d.brenk_alerts[:1])]) or "-"
                chiral = f"⚠ {d.unspecified_chiral_centers}" if d.unspecified_chiral_centers > 0 else "-"
                msg = lig.error or (lig.prepared_pdbqt.name if lig.prepared_pdbqt else "Awaiting preparation")
                cells: list[tuple[str, object]] = [
                    (lig.id, lig.id),
                    (lig.name, lig.name),
                    (lig.status.value, lig.status.value),
                    (str(d.heavy_atoms) if d.heavy_atoms else "-", d.heavy_atoms or None),
                    (f"{d.radius_of_gyration:.2f}" if d.radius_of_gyration else "-", d.radius_of_gyration or None),
                    (f"{d.qed:.2f}" if d.qed is not None else "-", d.qed),
                    (alerts, len(d.pains_alerts) + len(d.brenk_alerts)),
                    (chiral, d.unspecified_chiral_centers),
                    (msg, msg),
                ]
                for col, (text, sval) in enumerate(cells):
                    item = SortableTableWidgetItem(text, sort_value=sval)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if col != 8:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == 2:
                        if lig.status in {LigandStatus.READY, LigandStatus.COMPLETED}:
                            item.setForeground(QColor(p["success"]))
                        elif lig.status == LigandStatus.FAILED:
                            item.setForeground(QColor(p["danger"]))
                        elif lig.status == LigandStatus.SKIPPED:
                            item.setForeground(QColor(p["warning"]))
                    elif col == 6 and (d.pains_alerts or d.brenk_alerts):
                        item.setForeground(QColor(p["warning"]))
                    elif col == 7 and d.unspecified_chiral_centers > 0:
                        item.setForeground(QColor(p["warning"]))
                    self.qc_table.setItem(row, col, item)
        finally:
            self.qc_table.setSortingEnabled(was_sort)
        self._refresh_titration_table()

    def _refresh_titration_table(self) -> None:
        p = get_palette(self._theme)
        tlog = (self._project.target.titration_log or {}) if (self._project and self._project.target) else {}
        backend = str(tlog.get("backend") or "")
        all_rows: list[dict[str, object]] = list(tlog.get("residues") or [])
        if backend == "PDB2PQR + PROPKA":
            sc = tlog.get("summary_counts") or {}
            pi_part = f" • pI {tlog['folded_pi']:.2f}" if tlog.get("folded_pi") is not None else ""
            ver_part = f" v{tlog['propka_version']}" if tlog.get("propka_version") else ""
            n_warn = len(tlog.get("warnings") or [])
            warn_part = f" • {n_warn} log note(s)" if n_warn else ""
            self.titration_pill.setText(
                f"PROPKA{ver_part} pH {float(tlog.get('ph', 7.4)):.1f}{pi_part} | "
                f"HID={sc.get('HID', 0)} HIE={sc.get('HIE', 0)} HIP={sc.get('HIP', 0)} "
                f"ASH={sc.get('ASH', 0)} GLH={sc.get('GLH', 0)} • "
                f"{int(tlog.get('borderline_count') or 0)} borderline{warn_part}"
            )
            if n_warn:
                self.titration_pill.setToolTip(
                    f"{n_warn} PDB2PQR/PROPKA log note(s) recorded.\n"
                    "Routine backbone-amide (BBN) and 'Unable to debump' messages are usually benign "
                    "for rigid docking and do not invalidate titratable side-chain pKa values. "
                    "Click 'View Full Log…' to inspect."
                )
            else:
                self.titration_pill.setToolTip("All PDB2PQR/PROPKA predictions completed without warnings.")
            self.titration_pill.setProperty("pill", "warn" if int(tlog.get("borderline_count") or 0) > 0 else "ok")
        elif backend == "Open Babel fallback":
            self.titration_pill.setText(f"Open Babel fallback (pH {float(tlog.get('ph', 7.4)):.1f})")
            self.titration_pill.setProperty("pill", "warn")
        elif backend == "prebuilt PDBQT":
            self.titration_pill.setText("Prebuilt PDBQT — skipped titration")
            self.titration_pill.setProperty("pill", "info")
        else:
            self.titration_pill.setText("Pending")
            self.titration_pill.setProperty("pill", "neutral")
        repolish(self.titration_pill)

        only_shifted = self.titration_shifted_cb.isChecked()
        shown = [
            r for r in all_rows
            if (not only_shifted) or bool(r.get("non_canonical")) or bool(r.get("borderline"))
        ]
        self.view_propka_btn.setEnabled(bool(tlog))
        self.export_titration_btn.setEnabled(bool(all_rows))

        was_sort = self.titration_table.isSortingEnabled()
        self.titration_table.setSortingEnabled(False)
        try:
            self.titration_table.setRowCount(len(shown))
            for row, r in enumerate(shown):
                res_lbl = f"{r.get('res_name', '')}{r.get('res_seq', '')}"
                chain = str(r.get("chain", ""))
                state = str(r.get("assigned_state", ""))
                pka_val = float(r.get("pka", 0.0))  # type: ignore[arg-type]
                mpka_val = float(r.get("model_pka", 0.0))  # type: ignore[arg-type]
                dpka_val = float(r.get("delta_pka", 0.0))  # type: ignore[arg-type]
                notes: list[str] = []
                if state in {"HIP", "ASH", "GLH", "CYM", "LYN", "TYM"}:
                    notes.append("Non-canonical")
                elif str(r.get("res_name", "")) in {"HIS", "HID", "HIE", "HIP"}:
                    notes.append("His tautomer")
                if bool(r.get("borderline")):
                    notes.append("Borderline (|pKa−pH| ≤ 1.0)")
                note_txt = " · ".join(notes) or "Standard"
                cells: list[tuple[str, object]] = [
                    (res_lbl, (int("".join(ch for ch in str(r.get("res_seq", "0")) if ch.isdigit()) or 0), res_lbl)),
                    (chain, chain),
                    (state, state),
                    (f"{pka_val:.2f}", pka_val),
                    (f"{mpka_val:.2f}", mpka_val),
                    (f"{dpka_val:+.2f}", dpka_val),
                    (note_txt, note_txt),
                ]
                for col, (txt, sval) in enumerate(cells):
                    item = SortableTableWidgetItem(txt, sort_value=sval)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if col != 6:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == 2 and state in {"HIP", "ASH", "GLH", "CYM", "LYN", "TYM"}:
                        item.setForeground(QColor(p["primary"]))
                    elif col == 6 and bool(r.get("borderline")):
                        item.setForeground(QColor(p["warning"]))
                    self.titration_table.setItem(row, col, item)
        finally:
            self.titration_table.setSortingEnabled(was_sort)

    def _open_full_propka_log(self) -> None:
        tlog = (self._project.target.titration_log or {}) if (self._project and self._project.target) else {}
        log_path_s = str(tlog.get("log_path") or "")
        log_p = Path(log_path_s) if log_path_s else None
        log_warnings: list[str] = list(tlog.get("warnings") or [])
        if log_p is not None and log_p.is_file():
            raw_text = log_p.read_text(encoding="utf-8", errors="replace")
            if log_warnings:
                header_lines = [
                    f"=== Summary of PDB2PQR / PROPKA Warnings ({len(log_warnings)}) ===",
                    *(f"  • {w}" for w in log_warnings),
                    "Note: BBN/debump notices are common around chain breaks or tight loops and do not",
                    "usually invalidate ASP/GLU/HIS/LYS/ARG side-chain pKa assignments.",
                    "=" * 64,
                    "",
                ]
                text = "\n".join(header_lines) + raw_text
            else:
                text = raw_text
            title = f"PDB2PQR / PROPKA Log — {log_p.name}"
        else:
            lines = [f"Backend: {tlog.get('backend', 'Unknown')}", f"pH: {tlog.get('ph', '')}"]
            if tlog.get("note"):
                lines.append(f"Note: {tlog['note']}")
            for w in (tlog.get("warnings") or []):
                lines.append(f"WARNING: {w}")
            text = "\n".join(lines)
            title = "Receptor Titration Summary"

        dlg = QDialog(self)
        dlg.setObjectName("propka_log_dialog")
        dlg.setWindowTitle(title)
        dlg.resize(780, 520)
        lay = QVBoxLayout(dlg)
        editor = QPlainTextEdit(dlg)
        editor.setReadOnly(True)
        editor.setProperty("mono", True)
        editor.setPlainText(text)
        lay.addWidget(editor, 1)
        close_btn = QPushButton("Close", dlg)
        close_btn.clicked.connect(dlg.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)
        dlg.exec()

    def _export_titration_csv(self) -> None:
        tlog = (self._project.target.titration_log or {}) if (self._project and self._project.target) else {}
        rows = list(tlog.get("residues") or [])
        if not rows:
            return
        default_dir = str(self._project.results_dir) if self._project else str(Path.home())
        default_name = f"{self._project.target.name}_titration.csv" if (self._project and self._project.target) else "titration.csv"
        out_str, _ = QFileDialog.getSaveFileName(self, "Export Titrated Residues CSV", str(Path(default_dir) / default_name), "CSV Files (*.csv)")
        if not out_str:
            return
        self.export_titration_to_path(Path(out_str))

    def export_titration_to_path(self, out_path: Path) -> Path:
        tlog = (self._project.target.titration_log or {}) if (self._project and self._project.target) else {}
        rows = list(tlog.get("residues") or [])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cols = ["res_name", "res_seq", "chain", "assigned_state", "pka", "model_pka", "delta_pka", "non_canonical", "borderline"]
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=cols)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: r.get(k, "") for k in cols})
        return out_path

    def _save_as_default(self) -> None:
        self._config.pdb2pqr.forcefield = self.ff_combo.currentText()
        self._config.protonation.enabled = self.protonate_cb.isChecked()
        self._config.protonation.strip_salts = self.strip_salts_cb.isChecked()
        self._config.protonation.standardize_tautomers = self.tautomers_cb.isChecked()
        self._config.protonation.enumerate_undefined_stereo = self.enum_stereo_cb.isChecked()
        self._config.batch.max_parallel_ligands = self.workers_spin.value()
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 5 preparation defaults to config.json.")

    def reset(self) -> None:
        self._project = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.set_running(False, "Ready to prepare receptor(s) and ligands.")
        self.refresh_from_project(None)
