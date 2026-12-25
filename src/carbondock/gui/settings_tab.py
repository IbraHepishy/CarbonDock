"""PySide6 Configuration tab bound to CarbonDockConfig."""

from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig, get_default_config_path


class SettingsTab(QWidget):
    """Manage PDB2PQR, Vina, AD4, Protonation, PLIP, Batch, and Log settings."""

    config_changed = Signal(object)  # CarbonDockConfig

    def __init__(self, config: CarbonDockConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settings_tab")
        self._config = config or CarbonDockConfig.load()

        outer = QVBoxLayout(self)

        action_bar = QHBoxLayout()
        self.save_btn = QPushButton("Save Configuration", self)
        self.save_btn.setProperty("variant", "primary")
        self.reset_btn = QPushButton("Reset Defaults", self)
        action_bar.addWidget(self.save_btn)
        action_bar.addWidget(self.reset_btn)
        action_bar.addStretch(1)
        outer.addLayout(action_bar)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("scroll_viewport")
        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        layout = QVBoxLayout(body)

        # Appearance
        ui_box = QGroupBox("Appearance", body)
        f_ui = QFormLayout(ui_box)
        self.theme_combo = QComboBox(ui_box)
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.addItem("Dark", "dark")
        f_ui.addRow("Color Theme:", self.theme_combo)
        layout.addWidget(ui_box)

        # Receptor Prep Defaults
        rec_box = QGroupBox("Receptor Preparation (PDB2PQR && Curation)", body)
        f_pdb2pqr = QFormLayout(rec_box)
        self.ff_combo = QComboBox(rec_box)
        self.ff_combo.addItems(["AMBER", "CHARMM", "PARSE", "TYL06", "PEOEPB", "SWANSON"])
        self.rec_keep_cofactors = QCheckBox("Keep biological cofactors by default (HEM, NAD, FAD, ATP, etc.)", rec_box)
        self.rec_keep_metals = QCheckBox("Keep non-Zn metal ions by default", rec_box)
        self.rec_keep_waters = QCheckBox("Retain crystallographic waters near binding site", rec_box)
        self.rec_water_cutoff = QDoubleSpinBox(rec_box)
        self.rec_water_cutoff.setRange(2.0, 10.0)
        self.rec_water_cutoff.setSingleStep(0.5)
        f_pdb2pqr.addRow("Force Field:", self.ff_combo)
        f_pdb2pqr.addRow(self.rec_keep_cofactors)
        f_pdb2pqr.addRow(self.rec_keep_metals)
        f_pdb2pqr.addRow(self.rec_keep_waters)
        f_pdb2pqr.addRow("Water Distance Cutoff (Å):", self.rec_water_cutoff)
        layout.addWidget(rec_box)

        # Vina
        vina_box = QGroupBox("AutoDock Vina", body)
        f_vina = QFormLayout(vina_box)
        self.vina_cpu = QSpinBox(vina_box)
        self.vina_cpu.setRange(1, max(1, (os.cpu_count() or 1) * 2))
        self.vina_exh = QSpinBox(vina_box)
        self.vina_exh.setRange(1, 128)
        self.vina_poses = QSpinBox(vina_box)
        self.vina_poses.setRange(1, 50)
        self.vina_scoring = QComboBox(vina_box)
        self.vina_scoring.addItems(["vina", "vinardo", "ad4"])
        self.vina_seed = QSpinBox(vina_box)
        self.vina_seed.setRange(0, 2147483647)
        self.vina_seed.setSpecialValueText("Random (0)")
        self.vina_seed.setToolTip("Random seed for reproducible docking (0 = random, e.g. 42 = deterministic)")
        f_vina.addRow("CPUs per Job:", self.vina_cpu)
        f_vina.addRow("Exhaustiveness:", self.vina_exh)
        f_vina.addRow("Number of Poses:", self.vina_poses)
        f_vina.addRow("Scoring Function:", self.vina_scoring)
        f_vina.addRow("Random Seed:", self.vina_seed)
        layout.addWidget(vina_box)

        # Smina
        smina_box = QGroupBox("Smina", body)
        f_smina = QFormLayout(smina_box)
        self.smina_cpu = QSpinBox(smina_box)
        self.smina_cpu.setRange(1, max(1, (os.cpu_count() or 1) * 2))
        self.smina_exh = QSpinBox(smina_box)
        self.smina_exh.setRange(1, 128)
        self.smina_poses = QSpinBox(smina_box)
        self.smina_poses.setRange(1, 50)
        self.smina_scoring = QComboBox(smina_box)
        self.smina_scoring.addItems(["default", "vina", "vinardo", "ad4_scoring", "dkoes_scoring", "dkoes_fast"])
        self.smina_seed = QSpinBox(smina_box)
        self.smina_seed.setRange(0, 2147483647)
        self.smina_seed.setSpecialValueText("Random (0)")
        f_smina.addRow("CPUs per Job:", self.smina_cpu)
        f_smina.addRow("Exhaustiveness:", self.smina_exh)
        f_smina.addRow("Number of Poses:", self.smina_poses)
        f_smina.addRow("Scoring Function:", self.smina_scoring)
        f_smina.addRow("Random Seed:", self.smina_seed)
        layout.addWidget(smina_box)

        # GNINA
        gnina_box = QGroupBox("GNINA (CNN)", body)
        f_gnina = QFormLayout(gnina_box)
        self.gnina_cpu = QSpinBox(gnina_box)
        self.gnina_cpu.setRange(1, max(1, (os.cpu_count() or 1) * 2))
        self.gnina_exh = QSpinBox(gnina_box)
        self.gnina_exh.setRange(1, 128)
        self.gnina_poses = QSpinBox(gnina_box)
        self.gnina_poses.setRange(1, 50)
        self.gnina_scoring = QComboBox(gnina_box)
        self.gnina_scoring.addItems(["default", "vina", "vinardo", "ad4_scoring", "dkoes_scoring", "dkoes_fast"])
        self.gnina_cnn_scoring = QComboBox(gnina_box)
        self.gnina_cnn_scoring.addItems(["rescore", "refinement", "all", "none"])
        self.gnina_cnn_model = QComboBox(gnina_box)
        self.gnina_cnn_model.addItems(["default", "fast", "crossdock_default2018", "dense"])
        self.gnina_no_gpu = QCheckBox("CPU only (--no_gpu)", gnina_box)
        self.gnina_seed = QSpinBox(gnina_box)
        self.gnina_seed.setRange(0, 2147483647)
        self.gnina_seed.setSpecialValueText("Random (0)")
        f_gnina.addRow("CPUs per Job:", self.gnina_cpu)
        f_gnina.addRow("Exhaustiveness:", self.gnina_exh)
        f_gnina.addRow("Number of Poses:", self.gnina_poses)
        f_gnina.addRow("Scoring Function:", self.gnina_scoring)
        f_gnina.addRow("CNN Scoring:", self.gnina_cnn_scoring)
        f_gnina.addRow("CNN Model:", self.gnina_cnn_model)
        f_gnina.addRow(self.gnina_no_gpu)
        f_gnina.addRow("Random Seed:", self.gnina_seed)
        layout.addWidget(gnina_box)

        # Consensus
        cons_box = QGroupBox("Multi-Engine Consensus", body)
        f_cons = QFormLayout(cons_box)
        self.cons_method = QComboBox(cons_box)
        self.cons_method.addItem("Exponential Consensus Rank (ECR)", "ecr")
        self.cons_method.addItem("Mean Rank", "mean_rank")
        self.cons_method.addItem("Z-Score", "zscore")
        self.cons_sigma = QDoubleSpinBox(cons_box)
        self.cons_sigma.setRange(0.01, 50.0)
        self.cons_sigma.setSingleStep(0.05)
        self.cons_rmsd_cutoff = QDoubleSpinBox(cons_box)
        self.cons_rmsd_cutoff.setRange(0.5, 5.0)
        self.cons_rmsd_cutoff.setSingleStep(0.25)
        f_cons.addRow("Default Method:", self.cons_method)
        f_cons.addRow("ECR Sigma (fraction or rank):", self.cons_sigma)
        f_cons.addRow("High-Confidence Pose RMSD (Å):", self.cons_rmsd_cutoff)
        layout.addWidget(cons_box)

        # AD4
        ad4_box = QGroupBox("AutoDock4 / AutoDock4Zn", body)
        f_ad4 = QFormLayout(ad4_box)
        self.ad4_eval = QSpinBox(ad4_box)
        self.ad4_eval.setRange(100000, 20000000)
        self.ad4_eval.setSingleStep(100000)
        self.ad4_runs = QSpinBox(ad4_box)
        self.ad4_runs.setRange(1, 1000)
        self.ad4_rmstol = QDoubleSpinBox(ad4_box)
        self.ad4_rmstol.setRange(0.5, 5.0)
        self.ad4_rmstol.setSingleStep(0.5)
        f_ad4.addRow("GA Energy Evaluations:", self.ad4_eval)
        f_ad4.addRow("GA Runs:", self.ad4_runs)
        f_ad4.addRow("Cluster RMSD Tolerance (A):", self.ad4_rmstol)
        layout.addWidget(ad4_box)

        # Standardization & Protonation
        prot_box = QGroupBox("Ligand Standardization && Protonation", body)
        f_prot = QFormLayout(prot_box)
        self.prot_strip_salts = QCheckBox("Strip salts && counterions (keep largest fragment)", prot_box)
        self.prot_tautomers = QCheckBox("Canonicalize tautomers (RDKit, 1D/2D inputs)", prot_box)
        self.prot_enabled = QCheckBox("Enable pH-based ligand protonation", prot_box)
        self.prot_prog = QComboBox(prot_box)
        self.prot_prog.addItems(["obabel", "meeko"])
        self.prot_enum_stereo = QCheckBox("Auto-enumerate undefined chiral centers (off by default)", prot_box)
        self.prot_max_stereo = QSpinBox(prot_box)
        self.prot_max_stereo.setRange(1, 16)
        f_prot.addRow(self.prot_strip_salts)
        f_prot.addRow(self.prot_tautomers)
        f_prot.addRow(self.prot_enabled)
        f_prot.addRow("Backend:", self.prot_prog)
        f_prot.addRow(self.prot_enum_stereo)
        f_prot.addRow("Max Stereoisomers:", self.prot_max_stereo)
        layout.addWidget(prot_box)

        # PLIP
        plip_box = QGroupBox("PLIP Interaction Profiling", body)
        f_plip = QFormLayout(plip_box)
        self.plip_enabled = QCheckBox("Enable native PLIP analysis", plip_box)
        self.plip_xlsx = QCheckBox("Generate styled Excel (.xlsx) reports", plip_box)
        self.plip_xml = QCheckBox("Save PLIP XML report", plip_box)
        self.plip_pse = QCheckBox("Generate PyMOL session (.pse)", plip_box)
        self.plip_top_n = QSpinBox(plip_box)
        self.plip_top_n.setRange(1, 20)
        f_plip.addRow(self.plip_enabled)
        f_plip.addRow(self.plip_xlsx)
        f_plip.addRow(self.plip_xml)
        f_plip.addRow(self.plip_pse)
        f_plip.addRow("Top Poses per Ligand:", self.plip_top_n)
        layout.addWidget(plip_box)

        # Batch
        batch_box = QGroupBox("Batch Ligand Series Screening", body)
        f_batch = QFormLayout(batch_box)
        self.batch_parallel = QSpinBox(batch_box)
        self.batch_parallel.setRange(1, max(1, os.cpu_count() or 1))
        self.batch_box_strategy = QComboBox(batch_box)
        self.batch_box_strategy.addItems(["largest_ligand", "fixed", "per_ligand"])
        self.batch_skip_failed = QCheckBox("Continue series if individual ligands fail", batch_box)
        f_batch.addRow("Concurrent Ligands:", self.batch_parallel)
        f_batch.addRow("Series Box Sizing:", self.batch_box_strategy)
        f_batch.addRow(self.batch_skip_failed)
        layout.addWidget(batch_box)

        # Log
        log_box = QGroupBox("Logging", body)
        f_log = QFormLayout(log_box)
        self.log_show = QCheckBox("Show Log Dock Window", log_box)
        self.log_level = QComboBox(log_box)
        self.log_level.addItems(["1 - Actions only", "2 - Full output"])
        f_log.addRow(self.log_show)
        f_log.addRow("Verbosity:", self.log_level)
        layout.addWidget(log_box)

        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.apply_config(self._config)

        self.save_btn.clicked.connect(self._save_config)
        self.reset_btn.clicked.connect(self._reset_defaults)

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.ff_combo.setCurrentText(cfg.pdb2pqr.forcefield)
        self.rec_keep_cofactors.setChecked(cfg.receptor_prep.keep_cofactors_by_default)
        self.rec_keep_metals.setChecked(cfg.receptor_prep.keep_metals_by_default)
        self.rec_keep_waters.setChecked(cfg.receptor_prep.keep_waters)
        self.rec_water_cutoff.setValue(cfg.receptor_prep.water_distance_cutoff)
        self.vina_cpu.setValue(cfg.vina.cpu)
        self.vina_exh.setValue(cfg.vina.exhaustiveness)
        self.vina_poses.setValue(cfg.vina.num_poses)
        self.vina_scoring.setCurrentText(cfg.vina.scoring)
        self.vina_seed.setValue(int(cfg.vina.seed) if cfg.vina.seed else 0)
        self.smina_cpu.setValue(cfg.smina.cpu)
        self.smina_exh.setValue(cfg.smina.exhaustiveness)
        self.smina_poses.setValue(cfg.smina.num_poses)
        self.smina_scoring.setCurrentText(cfg.smina.scoring)
        self.smina_seed.setValue(int(cfg.smina.seed) if cfg.smina.seed else 0)
        self.gnina_cpu.setValue(cfg.gnina.cpu)
        self.gnina_exh.setValue(cfg.gnina.exhaustiveness)
        self.gnina_poses.setValue(cfg.gnina.num_poses)
        self.gnina_scoring.setCurrentText(cfg.gnina.scoring)
        self.gnina_cnn_scoring.setCurrentText(cfg.gnina.cnn_scoring)
        self.gnina_cnn_model.setCurrentText(cfg.gnina.cnn_model)
        self.gnina_no_gpu.setChecked(cfg.gnina.no_gpu)
        self.gnina_seed.setValue(int(cfg.gnina.seed) if cfg.gnina.seed else 0)
        idx_cm = self.cons_method.findData(cfg.consensus.method)
        self.cons_method.setCurrentIndex(idx_cm if idx_cm >= 0 else 0)
        self.cons_sigma.setValue(cfg.consensus.ecr_sigma)
        self.cons_rmsd_cutoff.setValue(cfg.consensus.pose_rmsd_cutoff)
        self.ad4_eval.setValue(cfg.ad4.ga_num_eval)
        self.ad4_runs.setValue(cfg.ad4.ga_run)
        self.ad4_rmstol.setValue(cfg.ad4.rmstol)
        self.prot_strip_salts.setChecked(cfg.protonation.strip_salts)
        self.prot_tautomers.setChecked(cfg.protonation.standardize_tautomers)
        self.prot_enabled.setChecked(cfg.protonation.enabled)
        self.prot_prog.setCurrentText(cfg.protonation.program)
        self.prot_enum_stereo.setChecked(cfg.protonation.enumerate_undefined_stereo)
        self.prot_max_stereo.setValue(cfg.protonation.max_stereoisomers)
        self.plip_enabled.setChecked(cfg.plip.enabled)
        self.plip_xlsx.setChecked(cfg.plip.generate_xlsx)
        self.plip_xml.setChecked(cfg.plip.generate_xml)
        self.plip_pse.setChecked(cfg.plip.generate_pse)
        self.plip_top_n.setValue(cfg.plip.top_n_poses)
        self.batch_parallel.setValue(cfg.batch.max_parallel_ligands)
        self.batch_box_strategy.setCurrentText(cfg.batch.box_sizing)
        self.batch_skip_failed.setChecked(cfg.batch.skip_failed)
        self.log_show.setChecked(cfg.log.show_window)
        self.log_level.setCurrentIndex(0 if cfg.log.level <= 1 else 1)
        idx_theme = self.theme_combo.findData(str(cfg.ui.theme).lower())
        self.theme_combo.setCurrentIndex(idx_theme if idx_theme >= 0 else 0)

    def current_config(self) -> CarbonDockConfig:
        cfg = self._config
        cfg.pdb2pqr.forcefield = self.ff_combo.currentText()
        cfg.receptor_prep.keep_cofactors_by_default = self.rec_keep_cofactors.isChecked()
        cfg.receptor_prep.keep_metals_by_default = self.rec_keep_metals.isChecked()
        cfg.receptor_prep.keep_waters = self.rec_keep_waters.isChecked()
        cfg.receptor_prep.water_distance_cutoff = self.rec_water_cutoff.value()
        cfg.vina.cpu = self.vina_cpu.value()
        cfg.vina.exhaustiveness = self.vina_exh.value()
        cfg.vina.num_poses = self.vina_poses.value()
        cfg.vina.scoring = self.vina_scoring.currentText()
        cfg.vina.seed = self.vina_seed.value() or None
        cfg.smina.cpu = self.smina_cpu.value()
        cfg.smina.exhaustiveness = self.smina_exh.value()
        cfg.smina.num_poses = self.smina_poses.value()
        cfg.smina.scoring = self.smina_scoring.currentText()
        cfg.smina.seed = self.smina_seed.value() or None
        cfg.gnina.cpu = self.gnina_cpu.value()
        cfg.gnina.exhaustiveness = self.gnina_exh.value()
        cfg.gnina.num_poses = self.gnina_poses.value()
        cfg.gnina.scoring = self.gnina_scoring.currentText()
        cfg.gnina.cnn_scoring = self.gnina_cnn_scoring.currentText()
        cfg.gnina.cnn_model = self.gnina_cnn_model.currentText()
        cfg.gnina.no_gpu = self.gnina_no_gpu.isChecked()
        cfg.gnina.seed = self.gnina_seed.value() or None
        cfg.consensus.method = str(self.cons_method.currentData() or "ecr")
        cfg.consensus.ecr_sigma = self.cons_sigma.value()
        cfg.consensus.pose_rmsd_cutoff = self.cons_rmsd_cutoff.value()
        cfg.ad4.ga_num_eval = self.ad4_eval.value()
        cfg.ad4.ga_run = self.ad4_runs.value()
        cfg.ad4.rmstol = self.ad4_rmstol.value()
        cfg.protonation.strip_salts = self.prot_strip_salts.isChecked()
        cfg.protonation.standardize_tautomers = self.prot_tautomers.isChecked()
        cfg.protonation.enabled = self.prot_enabled.isChecked()
        cfg.protonation.program = self.prot_prog.currentText()
        cfg.protonation.enumerate_undefined_stereo = self.prot_enum_stereo.isChecked()
        cfg.protonation.max_stereoisomers = self.prot_max_stereo.value()
        cfg.plip.enabled = self.plip_enabled.isChecked()
        cfg.plip.generate_xlsx = self.plip_xlsx.isChecked()
        cfg.plip.generate_xml = self.plip_xml.isChecked()
        cfg.plip.generate_pse = self.plip_pse.isChecked()
        cfg.plip.top_n_poses = self.plip_top_n.value()
        cfg.batch.max_parallel_ligands = self.batch_parallel.value()
        cfg.batch.box_sizing = self.batch_box_strategy.currentText()
        cfg.batch.skip_failed = self.batch_skip_failed.isChecked()
        cfg.log.show_window = self.log_show.isChecked()
        cfg.log.level = 1 if self.log_level.currentIndex() == 0 else 2
        cfg.ui.theme = str(self.theme_combo.currentData() or "light")
        return cfg

    def _save_config(self) -> None:
        cfg = self.current_config()
        cfg.save(get_default_config_path())
        self.config_changed.emit(cfg)

    def _reset_defaults(self) -> None:
        cfg = CarbonDockConfig()
        cfg.tool_paths = dict(self._config.tool_paths)
        self.apply_config(cfg)
        self.config_changed.emit(cfg)
