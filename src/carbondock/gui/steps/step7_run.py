"""Step 7 — Single-engine or multi-engine live ligand x engine docking progress matrix."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingProgram, LigandStatus, Project
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.shell.table_utils import (
    SortableTableWidgetItem,
    fit_adaptive_table_columns,
    install_adaptive_table_columns,
)
from carbondock.gui.theme import get_palette, normalize_theme, repolish


class RunDockingStepWidget(QWidget):
    """Step 7: Launch, cancel, re-run failed, and monitor ligand x engine docking matrix."""

    start_docking_requested = Signal()
    cancel_requested = Signal()
    rerun_failed_requested = Signal()
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step7_run")
        self._config = config
        self._project: Project | None = None
        self._theme = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        t_col = QVBoxLayout()
        title = QLabel("7. Run Docking", self)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Execute single-engine or multi-engine consensus docking sequentially/in batch with live per-ligand matrix tracking.",
            self,
        )
        subtitle.setProperty("role", "muted")
        t_col.addWidget(title)
        t_col.addWidget(subtitle)
        hdr.addLayout(t_col, 1)

        self.mode_pill = QLabel("Single Engine", self)
        self.mode_pill.setProperty("pill", "info")
        self.mode_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mode_pill.setFixedHeight(26)
        hdr.addWidget(self.mode_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(hdr)

        # Controls
        btn_row = QHBoxLayout()
        self.start_btn = QPushButton("Start Docking", self)
        self.start_btn.setObjectName("step7_btn_start")
        self.start_btn.setProperty("variant", "primary")
        self.start_btn.setMinimumHeight(34)
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("step7_btn_cancel")
        self.cancel_btn.setProperty("variant", "danger")
        self.cancel_btn.setMinimumHeight(34)
        self.cancel_btn.setEnabled(False)
        self.rerun_btn = QPushButton("Re-run Failed", self)
        self.rerun_btn.setObjectName("step7_btn_rerun")
        self.rerun_btn.setMinimumHeight(34)
        btn_row.addWidget(self.start_btn)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.rerun_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_lbl = QLabel("Idle — ready to dock.", self)
        self.status_lbl.setProperty("role", "muted")
        root.addWidget(self.progress_bar)
        root.addWidget(self.status_lbl)

        # Live Ligand x Engine Matrix
        self.matrix_table = QTableWidget(0, 5, self)
        self.matrix_table.setObjectName("step7_table_matrix")
        self.matrix_table.setHorizontalHeaderLabels(["Ligand ID", "Name", "AutoDock Vina", "Overall", "Message"])
        install_adaptive_table_columns(self.matrix_table, padding=14)
        self.matrix_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.matrix_table.setAlternatingRowColors(True)
        self.matrix_table.verticalHeader().setVisible(False)
        self.matrix_table.setSortingEnabled(True)
        root.addWidget(self.matrix_table, 1)

        # Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 7 Settings — Execution && Post-Docking PLIP", self)
        sf = QFormLayout()
        self.parallel_spin = QSpinBox(self.settings_panel.body_widget)
        self.parallel_spin.setObjectName("step7_parallel_spin")
        self.parallel_spin.setRange(1, max(1, os.cpu_count() or 1))
        self.skip_failed_cb = QCheckBox("Continue series if individual ligands fail", self.settings_panel.body_widget)
        self.skip_failed_cb.setObjectName("step7_chk_skip_failed")
        self.use_cache_cb = QCheckBox("Reuse verified SHA-256 cached poses (uncheck to force re-run)", self.settings_panel.body_widget)
        self.use_cache_cb.setObjectName("step7_chk_use_cache")
        self.use_cache_cb.setChecked(True)
        self.auto_plip_cb = QCheckBox("Run PLIP interaction profiling automatically after docking", self.settings_panel.body_widget)
        self.auto_plip_cb.setObjectName("step7_chk_auto_plip")
        self.plip_top_n_spin = QSpinBox(self.settings_panel.body_widget)
        self.plip_top_n_spin.setObjectName("step7_plip_top_n_spin")
        self.plip_top_n_spin.setRange(1, 20)
        sf.addRow("Concurrent Ligands:", self.parallel_spin)
        sf.addRow(self.skip_failed_cb)
        sf.addRow(self.use_cache_cb)
        sf.addRow(self.auto_plip_cb)
        sf.addRow("PLIP Top Poses per Ligand:", self.plip_top_n_spin)
        self.settings_panel.body_layout.addLayout(sf)
        root.addWidget(self.settings_panel)

        self.start_btn.clicked.connect(self.start_docking_requested.emit)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.rerun_btn.clicked.connect(self.rerun_failed_requested.emit)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self.apply_theme("light")

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.parallel_spin.setValue(cfg.batch.max_parallel_ligands)
        self.skip_failed_cb.setChecked(cfg.batch.skip_failed)
        self.auto_plip_cb.setChecked(cfg.plip.enabled)
        self.plip_top_n_spin.setValue(cfg.plip.top_n_poses)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.start_btn.setIcon(svg_icon("play", color=p["primary_text"], size=15, theme=self._theme))
        self.cancel_btn.setIcon(svg_icon("stop", color=p["danger"], size=14, theme=self._theme))
        self.rerun_btn.setIcon(svg_icon("refresh", color=p["text"], size=14, theme=self._theme))
        self.settings_panel.apply_theme(self._theme)
        if self._project is not None:
            self.refresh_from_project(self._project)

    def set_running(self, running: bool, message: str | None = None) -> None:
        self.start_btn.setEnabled(not running)
        self.rerun_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if message is not None:
            self.status_lbl.setText(message)

    def update_progress(self, completed: int, total: int, message: str) -> None:
        pct = int((completed / total) * 100) if total > 0 else 0
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(pct)
        self.status_lbl.setText(f"[{completed}/{total}] {message}")

    def refresh_from_project(self, project: Project | None) -> None:
        self._project = project
        p = get_palette(self._theme)
        engines = project.effective_engines() if project is not None else [DockingProgram.VINA]
        eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in engines]

        if len(eng_names) >= 2:
            self.mode_pill.setText(f"Consensus • {len(eng_names)} Engines")
            self.mode_pill.setProperty("pill", "consensus")
        else:
            self.mode_pill.setText(f"Single • {eng_names[0]}")
            self.mode_pill.setProperty("pill", "info")
        repolish(self.mode_pill)

        headers = ["Ligand ID", "Name", *eng_names, "Overall", "Message"]
        was_sort = self.matrix_table.isSortingEnabled()
        self.matrix_table.setSortingEnabled(False)
        try:
            self.matrix_table.setColumnCount(len(headers))
            self.matrix_table.setHorizontalHeaderLabels(headers)
            ligs = project.ligands if project else []
            self.matrix_table.setRowCount(len(ligs))
            for row, lig in enumerate(ligs):
                row_items: list[tuple[str, object, QColor | None]] = [
                    (lig.id, lig.id, None),
                    (lig.name, lig.name, None),
                ]
                for eng in eng_names:
                    best = lig.best_pose_for_engine(eng)
                    st = lig.engine_statuses.get(eng, "")
                    if best is not None:
                        if eng == DockingProgram.GNINA.value and best.cnn_score is not None:
                            txt = f"{best.affinity_kcal:.2f} | CNN {best.cnn_score:.2f}"
                        else:
                            txt = f"{best.affinity_kcal:.2f} kcal/mol"
                        row_items.append((txt, best.affinity_kcal, QColor(p["success"])))
                    elif st == "running":
                        row_items.append(("Running...", 100, QColor(p["primary"])))
                    elif st == "failed":
                        row_items.append(("Failed", 200, QColor(p["danger"])))
                    elif lig.status == LigandStatus.SKIPPED:
                        row_items.append(("Skipped", 300, QColor(p["warning"])))
                    else:
                        row_items.append(("Pending", 400, QColor(p["muted"])))

                ov_color = (
                    QColor(p["success"])
                    if lig.status == LigandStatus.COMPLETED
                    else (
                        QColor(p["danger"])
                        if lig.status == LigandStatus.FAILED
                        else (QColor(p["warning"]) if lig.status == LigandStatus.SKIPPED else QColor(p["primary"]))
                    )
                )
                row_items.append((lig.status.value, lig.status.value, ov_color))
                msg = lig.error or ("OK" if lig.status == LigandStatus.COMPLETED else "")
                row_items.append((msg, msg, None))

                for col, (txt, sval, fg) in enumerate(row_items):
                    cell = SortableTableWidgetItem(txt, sort_value=sval)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if col != len(row_items) - 1:
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if fg is not None:
                        cell.setForeground(fg)
                    self.matrix_table.setItem(row, col, cell)
        finally:
            self.matrix_table.setSortingEnabled(was_sort)
        fit_adaptive_table_columns(self.matrix_table, padding=14)

    def _save_as_default(self) -> None:
        self._config.batch.max_parallel_ligands = self.parallel_spin.value()
        self._config.batch.skip_failed = self.skip_failed_cb.isChecked()
        self._config.plip.enabled = self.auto_plip_cb.isChecked()
        self._config.plip.top_n_poses = self.plip_top_n_spin.value()
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 7 execution defaults to config.json.")

    def reset(self) -> None:
        self._project = None
        self.progress_bar.setValue(0)
        self.set_running(False, "Idle — ready to dock.")
        self.refresh_from_project(None)
