"""Step 2 — Engine selection, inline per-engine parameters, and Consensus Docking configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import AD4Config, CarbonDockConfig, GninaConfig, SminaConfig, VinaConfig
from carbondock.core.models import DockingProgram, Project
from carbondock.core.paths import ToolRegistry, has_python_vina
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.theme import normalize_theme, repolish


_ENGINE_META: tuple[tuple[DockingProgram, str, str, str], ...] = (
    (DockingProgram.VINA, "vina", "AutoDock Vina", "Standard empirical docking (CLI or Python API)"),
    (DockingProgram.SMINA, "smina", "Smina", "Fork of Vina with Vinardo / dkoes / AD4 scoring"),
    (DockingProgram.GNINA, "gnina", "GNINA (CNN)", "Deep-learning CNN pose scoring & refinement"),
    (DockingProgram.AD4, "ad4", "AutoDock4", "AutoGrid4 + LGA with shared grid-map cache"),
    (DockingProgram.AD4ZN, "ad4zn", "AutoDock4Zn", "Zinc metalloprotein force field (TZ pseudo-atoms)"),
)


class EnginesStepWidget(QWidget):
    """Step 2: Select 1 engine (single) or 2+ engines (consensus) with inline per-engine cards."""

    engines_changed = Signal(object)  # list[DockingProgram]
    consensus_changed = Signal(str, float)  # (method, pose_rmsd_cutoff)
    config_default_saved = Signal(object)  # CarbonDockConfig
    open_environment_requested = Signal()
    log_message = Signal(str, str)

    def __init__(
        self,
        config: CarbonDockConfig,
        tools: ToolRegistry,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("step2_engines")
        self._config = config
        self._tools = tools
        self._project: Project | None = None
        self._theme = "light"
        self._cards: dict[DockingProgram, QFrame] = {}
        self._checks: dict[DockingProgram, QCheckBox] = {}
        self._pills: dict[DockingProgram, QPushButton] = {}
        self._param_bodies: dict[DockingProgram, QWidget] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("scroll_viewport")
        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        t_col = QVBoxLayout()
        title = QLabel("2. Engines & Consensus Docking", body)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Select 1 engine for standard docking, or check 2+ engines to enable Consensus Docking with pose agreement RMSD.",
            body,
        )
        subtitle.setProperty("role", "muted")
        t_col.addWidget(title)
        t_col.addWidget(subtitle)
        hdr.addLayout(t_col, 1)

        self.mode_badge = QLabel("Single Engine", body)
        self.mode_badge.setProperty("pill", "info")
        self.mode_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mode_badge.setFixedHeight(26)
        hdr.addWidget(self.mode_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(hdr)

        # Engine Cards
        max_cpu = max(1, (os.cpu_count() or 8) * 2)
        for prog, icon_key, label, desc in _ENGINE_META:
            card = QFrame(body)
            card.setProperty("engine_card", True)
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(14, 10, 14, 10)
            c_lay.setSpacing(8)

            top_row = QHBoxLayout()
            cb = QCheckBox(label, card)
            cb.setProperty("role", "engine_title")
            cb.setChecked(prog == DockingProgram.VINA)
            desc_lbl = QLabel(f"— {desc}", card)
            desc_lbl.setProperty("role", "muted")
            pill = QPushButton("Ready", card)
            pill.setProperty("pill", "ready")
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.clicked.connect(self.open_environment_requested.emit)
            top_row.addWidget(cb)
            top_row.addWidget(desc_lbl, 1)
            top_row.addWidget(pill)
            c_lay.addLayout(top_row)

            p_body = QWidget(card)
            p_form = QHBoxLayout(p_body)
            p_form.setContentsMargins(24, 2, 0, 2)
            p_form.setSpacing(10)

            if prog == DockingProgram.VINA:
                self.vina_scoring = QComboBox(p_body)
                self.vina_scoring.setObjectName("step2_vina_scoring")
                self.vina_scoring.addItems(["vina", "vinardo", "ad4"])
                self.vina_exh = QSpinBox(p_body)
                self.vina_exh.setObjectName("step2_vina_exh")
                self.vina_exh.setRange(1, 128)
                self.vina_poses = QSpinBox(p_body)
                self.vina_poses.setObjectName("step2_vina_poses")
                self.vina_poses.setRange(1, 50)
                self.vina_cpu = QSpinBox(p_body)
                self.vina_cpu.setObjectName("step2_vina_cpu")
                self.vina_cpu.setRange(1, max_cpu)
                self.vina_seed = QSpinBox(p_body)
                self.vina_seed.setObjectName("step2_vina_seed")
                self.vina_seed.setRange(0, 2147483647)
                self.vina_seed.setSpecialValueText("Random")
                for lbl_t, w in (
                    ("Scoring:", self.vina_scoring),
                    ("Exhaustiveness:", self.vina_exh),
                    ("Poses:", self.vina_poses),
                    ("CPU:", self.vina_cpu),
                    ("Seed:", self.vina_seed),
                ):
                    p_form.addWidget(QLabel(lbl_t, p_body))
                    p_form.addWidget(w)
                p_form.addStretch(1)

            elif prog == DockingProgram.SMINA:
                self.smina_scoring = QComboBox(p_body)
                self.smina_scoring.setObjectName("step2_smina_scoring")
                self.smina_scoring.addItems(["default", "vina", "vinardo", "ad4_scoring", "dkoes_scoring", "dkoes_fast"])
                self.smina_exh = QSpinBox(p_body)
                self.smina_exh.setObjectName("step2_smina_exh")
                self.smina_exh.setRange(1, 128)
                self.smina_poses = QSpinBox(p_body)
                self.smina_poses.setObjectName("step2_smina_poses")
                self.smina_poses.setRange(1, 50)
                self.smina_cpu = QSpinBox(p_body)
                self.smina_cpu.setObjectName("step2_smina_cpu")
                self.smina_cpu.setRange(1, max_cpu)
                self.smina_seed = QSpinBox(p_body)
                self.smina_seed.setObjectName("step2_smina_seed")
                self.smina_seed.setRange(0, 2147483647)
                self.smina_seed.setSpecialValueText("Random")
                for lbl_t, w in (
                    ("Scoring:", self.smina_scoring),
                    ("Exhaustiveness:", self.smina_exh),
                    ("Poses:", self.smina_poses),
                    ("CPU:", self.smina_cpu),
                    ("Seed:", self.smina_seed),
                ):
                    p_form.addWidget(QLabel(lbl_t, p_body))
                    p_form.addWidget(w)
                p_form.addStretch(1)

            elif prog == DockingProgram.GNINA:
                p_col = QVBoxLayout()
                row1 = QHBoxLayout()
                row2 = QHBoxLayout()
                self.gnina_scoring = QComboBox(p_body)
                self.gnina_scoring.setObjectName("step2_gnina_scoring")
                self.gnina_scoring.addItems(["default", "vina", "vinardo", "ad4_scoring", "dkoes_scoring", "dkoes_fast"])
                self.gnina_cnn_scoring = QComboBox(p_body)
                self.gnina_cnn_scoring.setObjectName("step2_gnina_cnn_scoring")
                self.gnina_cnn_scoring.addItems(["rescore", "refinement", "all", "none"])
                self.gnina_cnn_model = QComboBox(p_body)
                self.gnina_cnn_model.setObjectName("step2_gnina_cnn_model")
                self.gnina_cnn_model.addItems(["default", "fast", "crossdock_default2018", "dense"])
                self.gnina_no_gpu = QCheckBox("CPU only (--no_gpu)", p_body)
                self.gnina_no_gpu.setObjectName("step2_gnina_no_gpu")
                self.gnina_exh = QSpinBox(p_body)
                self.gnina_exh.setObjectName("step2_gnina_exh")
                self.gnina_exh.setRange(1, 128)
                self.gnina_poses = QSpinBox(p_body)
                self.gnina_poses.setObjectName("step2_gnina_poses")
                self.gnina_poses.setRange(1, 50)
                self.gnina_cpu = QSpinBox(p_body)
                self.gnina_cpu.setObjectName("step2_gnina_cpu")
                self.gnina_cpu.setRange(1, max_cpu)
                self.gnina_seed = QSpinBox(p_body)
                self.gnina_seed.setObjectName("step2_gnina_seed")
                self.gnina_seed.setRange(0, 2147483647)
                self.gnina_seed.setSpecialValueText("Random")
                for lbl_t, w in (
                    ("Scoring:", self.gnina_scoring),
                    ("CNN Mode:", self.gnina_cnn_scoring),
                    ("CNN Model:", self.gnina_cnn_model),
                ):
                    row1.addWidget(QLabel(lbl_t, p_body))
                    row1.addWidget(w)
                row1.addWidget(self.gnina_no_gpu)
                row1.addStretch(1)
                for lbl_t, w in (
                    ("Exhaustiveness:", self.gnina_exh),
                    ("Poses:", self.gnina_poses),
                    ("CPU:", self.gnina_cpu),
                    ("Seed:", self.gnina_seed),
                ):
                    row2.addWidget(QLabel(lbl_t, p_body))
                    row2.addWidget(w)
                row2.addStretch(1)
                p_col.addLayout(row1)
                p_col.addLayout(row2)
                p_form.addLayout(p_col, 1)

            elif prog == DockingProgram.AD4:
                self.ad4_eval = QSpinBox(p_body)
                self.ad4_eval.setObjectName("step2_ad4_eval")
                self.ad4_eval.setRange(100000, 20000000)
                self.ad4_eval.setSingleStep(100000)
                self.ad4_runs = QSpinBox(p_body)
                self.ad4_runs.setObjectName("step2_ad4_runs")
                self.ad4_runs.setRange(1, 1000)
                self.ad4_rmstol = QDoubleSpinBox(p_body)
                self.ad4_rmstol.setObjectName("step2_ad4_rmstol")
                self.ad4_rmstol.setRange(0.5, 5.0)
                self.ad4_rmstol.setSingleStep(0.5)
                self.ad4_cpu = QSpinBox(p_body)
                self.ad4_cpu.setObjectName("step2_ad4_cpu")
                self.ad4_cpu.setRange(1, max_cpu)
                self.ad4_cpu.setToolTip(
                    "Parallel AutoDock4/4Zn worker processes splitting independent GA runs across CPU cores"
                )
                self.ad4_seed = QSpinBox(p_body)
                self.ad4_seed.setObjectName("step2_ad4_seed")
                self.ad4_seed.setRange(0, 2147483647)
                self.ad4_seed.setSpecialValueText("Random")
                for lbl_t, w in (
                    ("GA Evals:", self.ad4_eval),
                    ("GA Runs:", self.ad4_runs),
                    ("RMSD Tol (Å):", self.ad4_rmstol),
                    ("CPU:", self.ad4_cpu),
                    ("Seed:", self.ad4_seed),
                ):
                    p_form.addWidget(QLabel(lbl_t, p_body))
                    p_form.addWidget(w)
                p_form.addStretch(1)

            else:  # AD4ZN
                self.para_edit = QLineEdit(p_body)
                self.para_edit.setObjectName("step2_para_edit")
                self.para_edit.setPlaceholderText("Optional custom AD4Zn.dat parameter file")
                self.para_edit.setReadOnly(True)
                self.para_btn = QPushButton("Browse .dat...", p_body)
                self.para_btn.setObjectName("step2_btn_para")
                self.para_btn.clicked.connect(self._browse_para_file)
                p_form.addWidget(QLabel("AD4Zn.dat:", p_body))
                p_form.addWidget(self.para_edit, 1)
                p_form.addWidget(self.para_btn)

            c_lay.addWidget(p_body)
            layout.addWidget(card)

            self._cards[prog] = card
            self._checks[prog] = cb
            self._pills[prog] = pill
            self._param_bodies[prog] = p_body
            cb.toggled.connect(self._on_selection_changed)

        # Consensus Ranking Card
        self.consensus_box = QGroupBox("Consensus Ranking Configuration (Active when 2+ Engines Selected)", body)
        c_form = QHBoxLayout(self.consensus_box)
        c_form.setSpacing(12)
        self.consensus_method_combo = QComboBox(self.consensus_box)
        self.consensus_method_combo.setObjectName("step2_consensus_method")
        self.consensus_method_combo.addItem("Exponential Consensus Rank (ECR — Default)", "ecr")
        self.consensus_method_combo.addItem("Mean Rank", "mean_rank")
        self.consensus_method_combo.addItem("Z-Score", "zscore")
        self.rmsd_cutoff_spin = QDoubleSpinBox(self.consensus_box)
        self.rmsd_cutoff_spin.setObjectName("step2_rmsd_cutoff")
        self.rmsd_cutoff_spin.setRange(0.5, 5.0)
        self.rmsd_cutoff_spin.setSingleStep(0.25)
        self.rmsd_cutoff_spin.setValue(2.0)
        c_form.addWidget(QLabel("Ranking Method:", self.consensus_box))
        c_form.addWidget(self.consensus_method_combo, 1)
        c_form.addWidget(QLabel("Pose Agreement RMSD ≤ (Å):", self.consensus_box))
        c_form.addWidget(self.rmsd_cutoff_spin)
        layout.addWidget(self.consensus_box)

        # Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 2 Settings — Consensus && Batch Execution", body)
        sf = QFormLayout()
        self.ecr_sigma_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.ecr_sigma_spin.setObjectName("step2_ecr_sigma")
        self.ecr_sigma_spin.setRange(0.01, 50.0)
        self.ecr_sigma_spin.setSingleStep(0.05)
        self.ecr_sigma_spin.setValue(0.05)
        self.max_parallel_spin = QSpinBox(self.settings_panel.body_widget)
        self.max_parallel_spin.setObjectName("step2_max_parallel")
        self.max_parallel_spin.setRange(1, max(1, os.cpu_count() or 1))
        self.skip_failed_cb = QCheckBox("Continue batch if an individual ligand fails", self.settings_panel.body_widget)
        self.skip_failed_cb.setObjectName("step2_chk_skip_failed")
        self.adaptive_exh_cb = QCheckBox(
            "Adaptive exhaustiveness for flexible ligands (> 6 torsions)",
            self.settings_panel.body_widget,
        )
        self.adaptive_exh_cb.setObjectName("step2_chk_adaptive_exh")
        self.adaptive_exh_cb.setToolTip(
            "Scales Vina/Smina/GNINA exhaustiveness to 16 (7–10 rotatable bonds) or 24 (11+ rotatable bonds)."
        )
        self.refine_poses_cb = QCheckBox(
            "In-pocket MMFF94s pose refinement (reduces internal strain)",
            self.settings_panel.body_widget,
        )
        self.refine_poses_cb.setObjectName("step2_chk_refine_poses")
        self.refine_poses_cb.setToolTip(
            "Relaxes top poses locally with MMFF94s (ε=4r) and a receptor clash guard without modifying native docking scores."
        )
        self.refine_max_disp_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.refine_max_disp_spin.setObjectName("step2_refine_max_disp")
        self.refine_max_disp_spin.setRange(0.05, 0.50)
        self.refine_max_disp_spin.setSingleStep(0.05)
        self.refine_max_disp_spin.setDecimals(2)
        self.refine_max_disp_spin.setValue(0.20)
        self.refine_max_disp_spin.setEnabled(False)
        self.refine_poses_cb.toggled.connect(self.refine_max_disp_spin.setEnabled)

        self.pooled_cnn_cb = QCheckBox(
            "Pooled GNINA CNN + strain-gated reranking (2+ engines)",
            self.settings_panel.body_widget,
        )
        self.pooled_cnn_cb.setObjectName("step2_chk_pooled_cnn")
        self.pooled_cnn_cb.setToolTip(
            "Rescores pooled poses across engines with GNINA CNN and penalizes strained poses exceeding the strain gate."
        )
        self.strain_gate_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.strain_gate_spin.setObjectName("step2_strain_gate")
        self.strain_gate_spin.setRange(2.0, 50.0)
        self.strain_gate_spin.setSingleStep(1.0)
        self.strain_gate_spin.setDecimals(1)
        self.strain_gate_spin.setValue(10.0)
        self.strain_gate_spin.setEnabled(False)
        self.pooled_cnn_cb.toggled.connect(self.strain_gate_spin.setEnabled)

        sf.addRow("ECR Sigma (fraction or rank):", self.ecr_sigma_spin)
        sf.addRow("Max Parallel Ligands:", self.max_parallel_spin)
        sf.addRow(self.skip_failed_cb)
        sf.addRow(self.adaptive_exh_cb)
        sf.addRow(self.refine_poses_cb)
        sf.addRow("Refinement Tether Max (Å):", self.refine_max_disp_spin)
        sf.addRow(self.pooled_cnn_cb)
        sf.addRow("Strain Gate Cutoff (kcal/mol):", self.strain_gate_spin)
        self.settings_panel.body_layout.addLayout(sf)
        layout.addWidget(self.settings_panel)

        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        self.consensus_method_combo.currentIndexChanged.connect(self._emit_consensus_changed)
        self.rmsd_cutoff_spin.valueChanged.connect(self._emit_consensus_changed)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self.refresh_availability(self._tools)
        self._on_selection_changed()

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.vina_scoring.setCurrentText(cfg.vina.scoring)
        self.vina_exh.setValue(cfg.vina.exhaustiveness)
        self.vina_poses.setValue(cfg.vina.num_poses)
        self.vina_cpu.setValue(cfg.vina.cpu)
        self.vina_seed.setValue(int(cfg.vina.seed) if cfg.vina.seed else 0)

        self.smina_scoring.setCurrentText(cfg.smina.scoring)
        self.smina_exh.setValue(cfg.smina.exhaustiveness)
        self.smina_poses.setValue(cfg.smina.num_poses)
        self.smina_cpu.setValue(cfg.smina.cpu)
        self.smina_seed.setValue(int(cfg.smina.seed) if cfg.smina.seed else 0)

        self.gnina_scoring.setCurrentText(cfg.gnina.scoring)
        self.gnina_cnn_scoring.setCurrentText(cfg.gnina.cnn_scoring)
        self.gnina_cnn_model.setCurrentText(cfg.gnina.cnn_model)
        self.gnina_no_gpu.setChecked(cfg.gnina.no_gpu)
        self.gnina_exh.setValue(cfg.gnina.exhaustiveness)
        self.gnina_poses.setValue(cfg.gnina.num_poses)
        self.gnina_cpu.setValue(cfg.gnina.cpu)
        self.gnina_seed.setValue(int(cfg.gnina.seed) if cfg.gnina.seed else 0)

        self.ad4_eval.setValue(cfg.ad4.ga_num_eval)
        self.ad4_runs.setValue(cfg.ad4.ga_run)
        self.ad4_rmstol.setValue(cfg.ad4.rmstol)
        self.ad4_cpu.setValue(cfg.ad4.cpu)
        self.ad4_seed.setValue(int(cfg.ad4.seed) if cfg.ad4.seed else 0)

        idx = self.consensus_method_combo.findData(cfg.consensus.method)
        self.consensus_method_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.rmsd_cutoff_spin.setValue(cfg.consensus.pose_rmsd_cutoff)
        self.ecr_sigma_spin.setValue(cfg.consensus.ecr_sigma)
        self.max_parallel_spin.setValue(cfg.batch.max_parallel_ligands)
        self.skip_failed_cb.setChecked(cfg.batch.skip_failed)
        self.adaptive_exh_cb.setChecked(bool(cfg.batch.adaptive_exhaustiveness))
        self.refine_poses_cb.setChecked(bool(cfg.batch.refine_poses))
        self.refine_max_disp_spin.setValue(float(cfg.batch.refine_max_disp))
        self.refine_max_disp_spin.setEnabled(self.refine_poses_cb.isChecked())
        self.pooled_cnn_cb.setChecked(bool(cfg.consensus.cnn_rescore_pooled))
        self.strain_gate_spin.setValue(float(cfg.consensus.strain_gate_kcal))
        self.strain_gate_spin.setEnabled(self.pooled_cnn_cb.isChecked() and self.pooled_cnn_cb.isEnabled())

    def refresh_availability(self, tools: ToolRegistry) -> None:
        self._tools = tools
        vina_exe = tools.find_executable("vina")
        vina_api = has_python_vina()
        smina_exe = tools.find_executable("smina")
        gnina_exe = tools.find_executable("gnina")
        ad4_exe = tools.find_executable("autodock4")
        autogrid_exe = tools.find_executable("autogrid4")
        ad4zn_dat = tools.resolve_tool("AD4Zn.dat")

        def _status(checks: list[tuple[str, object]], fallback_label: str = "Ready") -> tuple[bool, str, str]:
            found = [name for name, val in checks if val]
            missing = [name for name, val in checks if not val]
            if not missing:
                return True, fallback_label, f"Found: {', '.join(found)}"
            if found and len(missing) == 1:
                label = f"Missing {missing[0]}"
            else:
                label = "Configure"
            tip = f"Found: {', '.join(found) or 'none'} | Missing: {', '.join(missing)} — click to open Environment tab"
            return False, label, tip

        avail_map: dict[DockingProgram, tuple[bool, str, str]] = {
            DockingProgram.VINA: (
                (True, "Ready", f"Found: {vina_exe}")
                if vina_exe is not None
                else (
                    (True, "Python API", "Using in-process vina Python package")
                    if vina_api
                    else (False, "Configure", "Missing: vina executable and Python API — click to open Environment tab")
                )
            ),
            DockingProgram.SMINA: _status([("smina", smina_exe)]),
            DockingProgram.GNINA: _status([("gnina", gnina_exe)]),
            DockingProgram.AD4: _status([("autodock4", ad4_exe), ("autogrid4", autogrid_exe)]),
            DockingProgram.AD4ZN: _status([("autodock4", ad4_exe), ("autogrid4", autogrid_exe), ("AD4Zn.dat", ad4zn_dat)]),
        }
        for prog, (ok, text, tooltip) in avail_map.items():
            pill = self._pills[prog]
            pill.setText(text)
            pill.setToolTip(tooltip)
            pill.setProperty("pill", "ready" if ok else "missing")
            repolish(pill)

        has_gnina = gnina_exe is not None
        self.pooled_cnn_cb.setEnabled(has_gnina)
        if has_gnina:
            self.pooled_cnn_cb.setToolTip(
                "Rescores pooled poses across engines with GNINA CNN and penalizes strained poses exceeding the strain gate."
            )
            self.strain_gate_spin.setEnabled(self.pooled_cnn_cb.isChecked())
        else:
            self.pooled_cnn_cb.setChecked(False)
            self.pooled_cnn_cb.setToolTip("Install GNINA in the Environment panel to enable pooled CNN reranking.")
            self.strain_gate_spin.setEnabled(False)

    def selected_engines(self) -> list[DockingProgram]:
        return [prog for prog, cb in self._checks.items() if cb.isChecked()]

    def consensus_method(self) -> str:
        return str(self.consensus_method_combo.currentData() or "ecr")

    def pose_rmsd_cutoff(self) -> float:
        return float(self.rmsd_cutoff_spin.value())

    def ecr_sigma(self) -> float:
        return float(self.ecr_sigma_spin.value())

    def adaptive_exhaustiveness(self) -> bool:
        return bool(self.adaptive_exh_cb.isChecked())

    def refine_poses(self) -> bool:
        return bool(self.refine_poses_cb.isChecked())

    def refine_max_disp(self) -> float:
        return float(self.refine_max_disp_spin.value())

    def cnn_rescore_pooled(self) -> bool:
        return bool(self.pooled_cnn_cb.isChecked() and self.pooled_cnn_cb.isEnabled())

    def strain_gate_kcal(self) -> float:
        return float(self.strain_gate_spin.value())

    def build_vina_config(self) -> VinaConfig:
        return VinaConfig(
            cpu=self.vina_cpu.value(),
            exhaustiveness=self.vina_exh.value(),
            num_poses=self.vina_poses.value(),
            scoring=self.vina_scoring.currentText(),
            seed=self.vina_seed.value() or None,
        )

    def build_smina_config(self) -> SminaConfig:
        return SminaConfig(
            cpu=self.smina_cpu.value(),
            exhaustiveness=self.smina_exh.value(),
            num_poses=self.smina_poses.value(),
            scoring=self.smina_scoring.currentText(),
            seed=self.smina_seed.value() or None,
        )

    def build_gnina_config(self) -> GninaConfig:
        return GninaConfig(
            cpu=self.gnina_cpu.value(),
            exhaustiveness=self.gnina_exh.value(),
            num_poses=self.gnina_poses.value(),
            scoring=self.gnina_scoring.currentText(),
            cnn_scoring=self.gnina_cnn_scoring.currentText(),
            cnn_model=self.gnina_cnn_model.currentText(),
            no_gpu=self.gnina_no_gpu.isChecked(),
            seed=self.gnina_seed.value() or None,
        )

    def build_ad4_config(self) -> AD4Config:
        return AD4Config(
            cpu=self.ad4_cpu.value(),
            ga_num_eval=self.ad4_eval.value(),
            ga_run=self.ad4_runs.value(),
            rmstol=self.ad4_rmstol.value(),
            seed=self.ad4_seed.value() or None,
        )

    def export_step_settings(self) -> dict[str, Any]:
        return {
            "selected_engines": [e.value if isinstance(e, DockingProgram) else str(e) for e in self.selected_engines()],
            "consensus_method": self.consensus_method(),
            "pose_rmsd_cutoff": self.pose_rmsd_cutoff(),
            "ecr_sigma": self.ecr_sigma(),
            "adaptive_exhaustiveness": self.adaptive_exhaustiveness(),
            "refine_poses": self.refine_poses(),
            "refine_max_disp": self.refine_max_disp(),
            "cnn_rescore_pooled": self.cnn_rescore_pooled(),
            "strain_gate_kcal": self.strain_gate_kcal(),
            "vina": {
                "scoring": self.vina_scoring.currentText(),
                "exhaustiveness": self.vina_exh.value(),
                "num_poses": self.vina_poses.value(),
                "cpu": self.vina_cpu.value(),
                "seed": self.vina_seed.value() or None,
            },
            "smina": {
                "scoring": self.smina_scoring.currentText(),
                "exhaustiveness": self.smina_exh.value(),
                "num_poses": self.smina_poses.value(),
                "cpu": self.smina_cpu.value(),
                "seed": self.smina_seed.value() or None,
            },
            "gnina": {
                "scoring": self.gnina_scoring.currentText(),
                "cnn_scoring": self.gnina_cnn_scoring.currentText(),
                "cnn_model": self.gnina_cnn_model.currentText(),
                "no_gpu": self.gnina_no_gpu.isChecked(),
                "exhaustiveness": self.gnina_exh.value(),
                "num_poses": self.gnina_poses.value(),
                "cpu": self.gnina_cpu.value(),
                "seed": self.gnina_seed.value() or None,
            },
            "ad4": {
                "cpu": self.ad4_cpu.value(),
                "ga_num_eval": self.ad4_eval.value(),
                "ga_run": self.ad4_runs.value(),
                "rmstol": self.ad4_rmstol.value(),
                "seed": self.ad4_seed.value() or None,
            },
        }

    def set_project(self, project: Project | None) -> None:
        self._project = project
        if project is None:
            return
        engines = project.effective_engines()
        for prog, cb in self._checks.items():
            cb.blockSignals(True)
            cb.setChecked(prog in engines)
            cb.blockSignals(False)
        idx = self.consensus_method_combo.findData(project.consensus_method)
        if idx >= 0:
            self.consensus_method_combo.setCurrentIndex(idx)
        s2 = project.step_settings.get("step2") if isinstance(project.step_settings, dict) else None
        if isinstance(s2, dict):
            if "adaptive_exhaustiveness" in s2:
                self.adaptive_exh_cb.setChecked(bool(s2["adaptive_exhaustiveness"]))
            if "refine_poses" in s2:
                self.refine_poses_cb.setChecked(bool(s2["refine_poses"]))
            if "refine_max_disp" in s2:
                self.refine_max_disp_spin.setValue(float(s2["refine_max_disp"]))
            if "cnn_rescore_pooled" in s2 and self.pooled_cnn_cb.isEnabled():
                self.pooled_cnn_cb.setChecked(bool(s2["cnn_rescore_pooled"]))
            if "strain_gate_kcal" in s2:
                self.strain_gate_spin.setValue(float(s2["strain_gate_kcal"]))
        self.para_edit.setText(str(project.para_file) if project.para_file else "")
        self._on_selection_changed()

    def _on_selection_changed(self) -> None:
        selected = self.selected_engines()
        for prog, card in self._cards.items():
            is_sel = prog in selected
            card.setProperty("engine_card_selected", is_sel)
            card.setProperty("engine_card", not is_sel)
            self._param_bodies[prog].setVisible(is_sel)
            repolish(card)

        is_cons = len(selected) >= 2
        self.consensus_box.setEnabled(is_cons)
        if len(selected) == 0:
            self.mode_badge.setText("No Engine Selected")
            self.mode_badge.setProperty("pill", "warn")
        elif is_cons:
            self.mode_badge.setText(f"Consensus • {len(selected)} Engines")
            self.mode_badge.setProperty("pill", "consensus")
        else:
            only_name = selected[0].value if isinstance(selected[0], DockingProgram) else str(selected[0])
            self.mode_badge.setText(f"Single • {only_name}")
            self.mode_badge.setProperty("pill", "info")
        repolish(self.mode_badge)

        if self._project is not None and selected:
            self._project.selected_engines = list(selected)
            self._project.program = selected[0]
            self._project.consensus_method = self.consensus_method()
            self._project.step_settings["step2"] = self.export_step_settings()
        self.engines_changed.emit(selected)

    def _emit_consensus_changed(self) -> None:
        method = self.consensus_method()
        cutoff = self.pose_rmsd_cutoff()
        if self._project is not None:
            self._project.consensus_method = method
            self._project.step_settings["step2"] = self.export_step_settings()
        self.consensus_changed.emit(method, cutoff)

    def _browse_para_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(self, "Select AD4Zn Parameter File", "", "DAT Files (*.dat)")
        if chosen:
            self.para_edit.setText(chosen)
            if self._project is not None:
                self._project.para_file = Path(chosen)

    def _save_as_default(self) -> None:
        self._config.vina = self.build_vina_config()
        self._config.smina = self.build_smina_config()
        self._config.gnina = self.build_gnina_config()
        self._config.ad4 = self.build_ad4_config()
        self._config.consensus.method = self.consensus_method()
        self._config.consensus.ecr_sigma = self.ecr_sigma()
        self._config.consensus.pose_rmsd_cutoff = self.pose_rmsd_cutoff()
        self._config.consensus.cnn_rescore_pooled = self.cnn_rescore_pooled()
        self._config.consensus.strain_gate_kcal = self.strain_gate_kcal()
        self._config.batch.max_parallel_ligands = self.max_parallel_spin.value()
        self._config.batch.skip_failed = self.skip_failed_cb.isChecked()
        self._config.batch.adaptive_exhaustiveness = self.adaptive_exhaustiveness()
        self._config.batch.refine_poses = self.refine_poses()
        self._config.batch.refine_max_disp = self.refine_max_disp()
        self._config.save()
        if self._project is not None:
            self._project.step_settings["step2"] = self.export_step_settings()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 2 engine & consensus defaults to config.json.")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.settings_panel.apply_theme(self._theme)

    def reset(self) -> None:
        self._project = None
        for prog, cb in self._checks.items():
            cb.blockSignals(True)
            cb.setChecked(prog == DockingProgram.VINA)
            cb.blockSignals(False)
        self.para_edit.clear()
        self.apply_config(self._config)
        self._on_selection_changed()
