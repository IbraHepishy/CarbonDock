"""PySide6 Global Default Settings tab with left-sidebar navigation bound to CarbonDockConfig."""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig, get_default_config_path
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme


_SETTINGS_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("General & Project", "sliders"),
    ("Receptor Prep", "protein"),
    ("Ligand Prep & Filters", "flask"),
    ("Pocket & Search Box", "target"),
    ("Docking Engines", "cpu"),
    ("Consensus & Batch", "layers"),
    ("PLIP Analysis", "results"),
)


class SettingsTab(QWidget):
    """Manage all CarbonDock default settings organized by left-sidebar categories."""

    config_changed = Signal(object)  # CarbonDockConfig
    check_updates_requested = Signal()
    startup_check_requested = Signal()

    def __init__(self, config: CarbonDockConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settings_panel")
        self._config = config or CarbonDockConfig.load()
        self._theme = normalize_theme(self._config.ui.theme)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(10)

        action_bar = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Global Default Settings", self)
        title_lbl.setProperty("role", "page_title")
        sub_lbl = QLabel("Saved to config.json — applied to new projects without altering existing ones.", self)
        sub_lbl.setProperty("role", "muted")
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        self.save_btn = QPushButton("Save Configuration", self)
        self.save_btn.setObjectName("settings_btn_save")
        self.save_btn.setProperty("variant", "primary")
        self.reset_btn = QPushButton("Reset Defaults", self)
        self.reset_btn.setObjectName("settings_btn_reset")
        action_bar.addLayout(title_col, 1)
        action_bar.addWidget(self.save_btn)
        action_bar.addWidget(self.reset_btn)
        outer.addLayout(action_bar)

        split = QHBoxLayout()
        split.setSpacing(14)

        self.category_list = QListWidget(self)
        self.category_list.setObjectName("settings_sidebar")
        self.category_list.setFixedWidth(220)
        self.category_list.setIconSize(QSize(15, 15))
        self.category_list.setSpacing(2)
        for label, _ic in _SETTINGS_CATEGORIES:
            self.category_list.addItem(label)

        self.pages_stack = QStackedWidget(self)
        self.pages_stack.setObjectName("settings_pages")

        split.addWidget(self.category_list)
        split.addWidget(self.pages_stack, 1)
        outer.addLayout(split, 1)

        # Page 0: General & Project
        p_gen, l_gen = self._make_scroll_page()
        ui_box = QGroupBox("Appearance", p_gen)
        f_ui = QFormLayout(ui_box)
        self.theme_combo = QComboBox(ui_box)
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.addItem("Dark", "dark")
        f_ui.addRow("Color Theme:", self.theme_combo)
        l_gen.addWidget(ui_box)

        proj_box = QGroupBox("Project Defaults", p_gen)
        f_proj = QFormLayout(proj_box)
        self.proj_ph = QDoubleSpinBox(proj_box)
        self.proj_ph.setRange(0.0, 14.0)
        self.proj_ph.setSingleStep(0.1)
        self.proj_mode = QComboBox(proj_box)
        self.proj_mode.addItem("Batch Series Docking", "batch")
        self.proj_mode.addItem("Simple Docking (Single Ligand)", "simple")
        self.proj_mode.addItem("Off-Target Selectivity", "offtarget")
        self.proj_mode.addItem("Scoring Only", "scoring")
        self.proj_rename_collision = QCheckBox("Timestamp-backup existing project folder on name collision", proj_box)
        dir_row = QHBoxLayout()
        self.proj_dir_edit = QLineEdit(proj_box)
        self.proj_dir_edit.setPlaceholderText("Default parent directory (blank = home directory)")
        self.proj_dir_browse = QPushButton("Browse...", proj_box)
        self.proj_dir_browse.clicked.connect(self._browse_project_dir)
        dir_row.addWidget(self.proj_dir_edit, 1)
        dir_row.addWidget(self.proj_dir_browse)
        f_proj.addRow("Default Physiological pH:", self.proj_ph)
        f_proj.addRow("Default Workflow Mode:", self.proj_mode)
        f_proj.addRow(self.proj_rename_collision)
        f_proj.addRow("Default Parent Folder:", dir_row)
        l_gen.addWidget(proj_box)

        log_box = QGroupBox("Logging", p_gen)
        f_log = QFormLayout(log_box)
        self.log_show = QCheckBox("Show Activity Log bar by default", log_box)
        self.log_level = QComboBox(log_box)
        self.log_level.addItems(["1 - Actions only", "2 - Full output"])
        f_log.addRow(self.log_show)
        f_log.addRow("Verbosity:", self.log_level)
        l_gen.addWidget(log_box)

        upd_box = QGroupBox("Updates && Startup Checks", p_gen)
        f_upd = QFormLayout(upd_box)
        self.chk_updates_cb = QCheckBox("Automatically check GitHub for updates on startup", upd_box)
        self.chk_updates_cb.setObjectName("settings_chk_updates_startup")
        upd_btns = QHBoxLayout()
        self.check_updates_now_btn = QPushButton("Check for Updates Now", upd_box)
        self.check_updates_now_btn.setObjectName("settings_btn_check_updates")
        self.run_startup_check_btn = QPushButton("Run Startup Library Check…", upd_box)
        self.run_startup_check_btn.setObjectName("settings_btn_startup_check")
        upd_btns.addWidget(self.check_updates_now_btn)
        upd_btns.addWidget(self.run_startup_check_btn)
        upd_btns.addStretch(1)
        f_upd.addRow(self.chk_updates_cb)
        f_upd.addRow(upd_btns)
        l_gen.addWidget(upd_box)
        self.check_updates_now_btn.clicked.connect(self.check_updates_requested.emit)
        self.run_startup_check_btn.clicked.connect(self.startup_check_requested.emit)
        l_gen.addStretch(1)

        # Page 1: Receptor Prep
        p_rec, l_rec = self._make_scroll_page()
        rec_box = QGroupBox("Receptor Preparation (PDB2PQR / PROPKA && Curation)", p_rec)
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
        l_rec.addWidget(rec_box)
        rec_note = QLabel(
            "Optimal default: AMBER force field with PROPKA titration at pH 7.4, keeping biological cofactors "
            "and removing bulk waters unless a conserved catalytic water is known.",
            p_rec,
        )
        rec_note.setWordWrap(True)
        rec_note.setProperty("role", "muted")
        l_rec.addWidget(rec_note)
        l_rec.addStretch(1)

        # Page 2: Ligand Prep & Filters
        p_lig, l_lig = self._make_scroll_page()
        prot_box = QGroupBox("Ligand Standardization && pH Protonation", p_lig)
        f_prot = QFormLayout(prot_box)
        self.prot_strip_salts = QCheckBox("Strip salts && counterions (keep largest fragment)", prot_box)
        self.prot_tautomers = QCheckBox("Canonicalize tautomers (RDKit, 1D/2D inputs)", prot_box)
        self.prot_enabled = QCheckBox("Enable pH-based ligand protonation", prot_box)
        self.prot_prog = QComboBox(prot_box)
        self.prot_prog.addItems(["auto", "dimorphite_dl", "obabel"])
        self.prot_prog.setToolTip(
            "'auto' uses Dimorphite-DL when installed (fallback: Open Babel). "
            "PDBQT parameterization always prefers Meeko with Open Babel fallback."
        )
        self.prot_enum_stereo = QCheckBox("Auto-enumerate undefined chiral centers (off by default)", prot_box)
        self.prot_max_stereo = QSpinBox(prot_box)
        self.prot_max_stereo.setRange(1, 16)
        f_prot.addRow(self.prot_strip_salts)
        f_prot.addRow(self.prot_tautomers)
        f_prot.addRow(self.prot_enabled)
        f_prot.addRow("Protonation Backend:", self.prot_prog)
        f_prot.addRow(self.prot_enum_stereo)
        f_prot.addRow("Max Stereoisomers:", self.prot_max_stereo)
        l_lig.addWidget(prot_box)

        flt_box = QGroupBox("MedChem Library Filter Defaults", p_lig)
        f_flt = QFormLayout(flt_box)
        self.flt_max_mw = QDoubleSpinBox(flt_box)
        self.flt_max_mw.setRange(50.0, 5000.0)
        self.flt_max_logp = QDoubleSpinBox(flt_box)
        self.flt_max_logp.setRange(-5.0, 20.0)
        self.flt_max_hbd = QSpinBox(flt_box)
        self.flt_max_hbd.setRange(0, 50)
        self.flt_max_hba = QSpinBox(flt_box)
        self.flt_max_hba.setRange(0, 50)
        self.flt_max_rot = QSpinBox(flt_box)
        self.flt_max_rot.setRange(0, 100)
        self.flt_max_ha = QSpinBox(flt_box)
        self.flt_max_ha.setRange(1, 500)
        self.flt_min_qed = QDoubleSpinBox(flt_box)
        self.flt_min_qed.setRange(0.0, 1.0)
        self.flt_min_qed.setSingleStep(0.05)
        self.flt_min_fsp3 = QDoubleSpinBox(flt_box)
        self.flt_min_fsp3.setRange(0.0, 1.0)
        self.flt_min_fsp3.setSingleStep(0.05)
        self.flt_excl_pains = QCheckBox("Exclude PAINS structural alerts by default", flt_box)
        self.flt_excl_brenk = QCheckBox("Exclude Brenk structural alerts by default", flt_box)
        f_flt.addRow("Max MW:", self.flt_max_mw)
        f_flt.addRow("Max LogP:", self.flt_max_logp)
        f_flt.addRow("Max HBD:", self.flt_max_hbd)
        f_flt.addRow("Max HBA:", self.flt_max_hba)
        f_flt.addRow("Max Rotatable Bonds:", self.flt_max_rot)
        f_flt.addRow("Max Heavy Atoms:", self.flt_max_ha)
        f_flt.addRow("Min QED:", self.flt_min_qed)
        f_flt.addRow("Min Fsp3:", self.flt_min_fsp3)
        f_flt.addRow(self.flt_excl_pains)
        f_flt.addRow(self.flt_excl_brenk)
        l_lig.addWidget(flt_box)
        l_lig.addStretch(1)

        # Page 3: Pocket & Search Box
        p_box, l_box = self._make_scroll_page()
        box_box = QGroupBox("Search Space && Pocket Detection", p_box)
        f_box = QFormLayout(box_box)
        self.box_backend = QComboBox(box_box)
        for lbl, key in (
            ("Auto (Consensus if pyKVFinder + fpocket found)", "auto"),
            ("Consensus (pyKVFinder + fpocket)", "consensus"),
            ("pyKVFinder", "pykvfinder"),
            ("fpocket", "fpocket"),
            ("P2Rank (Plugin)", "p2rank"),
            ("Built-in", "builtin"),
        ):
            self.box_backend.addItem(lbl, key)
        self.box_spacing = QDoubleSpinBox(box_box)
        self.box_spacing.setRange(0.1, 2.0)
        self.box_spacing.setSingleStep(0.025)
        self.box_spacing.setDecimals(3)
        self.box_default_size = QDoubleSpinBox(box_box)
        self.box_default_size.setRange(6.0, 150.0)
        self.box_default_size.setSingleStep(1.0)
        self.box_default_size.setDecimals(1)
        self.batch_box_strategy = QComboBox(box_box)
        self.batch_box_strategy.addItems(["largest_ligand", "fixed", "per_ligand"])
        f_box.addRow("Default Pocket Backend:", self.box_backend)
        f_box.addRow("AD4 Grid Spacing (Å):", self.box_spacing)
        f_box.addRow("Default Box Size (Å):", self.box_default_size)
        f_box.addRow("Series Box Sizing:", self.batch_box_strategy)
        l_box.addWidget(box_box)
        l_box.addStretch(1)

        # Page 4: Docking Engines
        p_eng, l_eng = self._make_scroll_page()
        eng_tip = QLabel(
            "Optimal defaults use exhaustiveness = 8 and num_poses = 9 (standard Vina/Smina/GNINA balance of "
            "speed & accuracy, ~4× faster than exhaustiveness 32). Raise to 16–32 only for final validation/redocking.",
            p_eng,
        )
        eng_tip.setWordWrap(True)
        eng_tip.setProperty("role", "muted")
        l_eng.addWidget(eng_tip)

        max_cpu = max(1, (os.cpu_count() or 1) * 2)

        vina_box = QGroupBox("AutoDock Vina", p_eng)
        f_vina = QFormLayout(vina_box)
        self.vina_cpu = QSpinBox(vina_box)
        self.vina_cpu.setRange(1, max_cpu)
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
        l_eng.addWidget(vina_box)

        smina_box = QGroupBox("Smina", p_eng)
        f_smina = QFormLayout(smina_box)
        self.smina_cpu = QSpinBox(smina_box)
        self.smina_cpu.setRange(1, max_cpu)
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
        l_eng.addWidget(smina_box)

        gnina_box = QGroupBox("GNINA (CNN)", p_eng)
        f_gnina = QFormLayout(gnina_box)
        self.gnina_cpu = QSpinBox(gnina_box)
        self.gnina_cpu.setRange(1, max_cpu)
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
        l_eng.addWidget(gnina_box)

        ad4_box = QGroupBox("AutoDock4 / AutoDock4Zn", p_eng)
        f_ad4 = QFormLayout(ad4_box)
        self.ad4_eval = QSpinBox(ad4_box)
        self.ad4_eval.setRange(100000, 20000000)
        self.ad4_eval.setSingleStep(100000)
        self.ad4_runs = QSpinBox(ad4_box)
        self.ad4_runs.setRange(1, 1000)
        self.ad4_rmstol = QDoubleSpinBox(ad4_box)
        self.ad4_rmstol.setRange(0.5, 5.0)
        self.ad4_rmstol.setSingleStep(0.5)
        self.ad4_cpu = QSpinBox(ad4_box)
        self.ad4_cpu.setObjectName("settings_ad4_cpu")
        self.ad4_cpu.setRange(1, max(1, os.cpu_count() or 1))
        self.ad4_cpu.setToolTip(
            "Parallel AutoDock4/4Zn worker processes splitting independent GA runs across CPU cores"
        )
        self.ad4_seed = QSpinBox(ad4_box)
        self.ad4_seed.setObjectName("settings_ad4_seed")
        self.ad4_seed.setRange(0, 2147483647)
        self.ad4_seed.setSpecialValueText("Random (0)")
        f_ad4.addRow("CPUs per Job (Parallel LGA):", self.ad4_cpu)
        f_ad4.addRow("GA Energy Evaluations:", self.ad4_eval)
        f_ad4.addRow("GA Runs:", self.ad4_runs)
        f_ad4.addRow("Cluster RMSD Tolerance (Å):", self.ad4_rmstol)
        f_ad4.addRow("Random Seed:", self.ad4_seed)
        l_eng.addWidget(ad4_box)
        l_eng.addStretch(1)

        # Page 5: Consensus & Batch
        p_cons, l_cons = self._make_scroll_page()
        cons_box = QGroupBox("Multi-Engine Consensus", p_cons)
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
        self.cons_cnn_pooled = QCheckBox("Pooled GNINA CNN + strain-gated reranking", cons_box)
        self.cons_cnn_pooled.setObjectName("settings_chk_cnn_pooled")
        self.cons_strain_gate = QDoubleSpinBox(cons_box)
        self.cons_strain_gate.setObjectName("settings_strain_gate")
        self.cons_strain_gate.setRange(2.0, 50.0)
        self.cons_strain_gate.setSingleStep(1.0)
        self.cons_strain_gate.setDecimals(1)
        self.cons_strain_gate.setEnabled(False)
        self.cons_cnn_pooled.toggled.connect(self.cons_strain_gate.setEnabled)
        f_cons.addRow("Default Method:", self.cons_method)
        f_cons.addRow("ECR Sigma (fraction or rank):", self.cons_sigma)
        f_cons.addRow("High Pose Agreement RMSD (Å):", self.cons_rmsd_cutoff)
        f_cons.addRow(self.cons_cnn_pooled)
        f_cons.addRow("Strain Gate Cutoff (kcal/mol):", self.cons_strain_gate)
        l_cons.addWidget(cons_box)

        batch_box = QGroupBox("Batch Ligand Series Execution", p_cons)
        f_batch = QFormLayout(batch_box)
        self.batch_parallel = QSpinBox(batch_box)
        self.batch_parallel.setRange(1, max(1, os.cpu_count() or 1))
        self.batch_skip_failed = QCheckBox("Continue series if individual ligands fail", batch_box)
        self.batch_adaptive_exh = QCheckBox(
            "Adaptive exhaustiveness for flexible ligands (> 6 torsions)",
            batch_box,
        )
        self.batch_adaptive_exh.setObjectName("settings_chk_adaptive_exh")
        self.batch_refine_poses = QCheckBox("Post-docking in-pocket MMFF94s pose refinement", batch_box)
        self.batch_refine_poses.setObjectName("settings_chk_refine_poses")
        self.batch_refine_max_disp = QDoubleSpinBox(batch_box)
        self.batch_refine_max_disp.setObjectName("settings_refine_max_disp")
        self.batch_refine_max_disp.setRange(0.05, 0.50)
        self.batch_refine_max_disp.setSingleStep(0.05)
        self.batch_refine_max_disp.setDecimals(2)
        self.batch_refine_max_disp.setEnabled(False)
        self.batch_refine_poses.toggled.connect(self.batch_refine_max_disp.setEnabled)
        f_batch.addRow("Concurrent Ligands:", self.batch_parallel)
        f_batch.addRow(self.batch_skip_failed)
        f_batch.addRow(self.batch_adaptive_exh)
        f_batch.addRow(self.batch_refine_poses)
        f_batch.addRow("Refinement Tether Max (Å):", self.batch_refine_max_disp)
        l_cons.addWidget(batch_box)
        l_cons.addStretch(1)

        # Page 6: PLIP Analysis
        p_plip, l_plip = self._make_scroll_page()
        plip_box = QGroupBox("PLIP Interaction Profiling", p_plip)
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
        l_plip.addWidget(plip_box)
        l_plip.addStretch(1)

        self.category_list.currentRowChanged.connect(self.pages_stack.setCurrentIndex)
        self.category_list.setCurrentRow(0)

        self.apply_config(self._config)
        self.apply_theme(self._theme)
        self.save_btn.clicked.connect(self._save_config)
        self.reset_btn.clicked.connect(self._reset_defaults)

    def _make_scroll_page(self) -> tuple[QWidget, QVBoxLayout]:
        scroll = QScrollArea(self.pages_stack)
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("scroll_viewport")
        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        scroll.setWidget(body)
        self.pages_stack.addWidget(scroll)
        return body, lay

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.proj_ph.setValue(cfg.project.default_ph)
        idx_pm = self.proj_mode.findData(cfg.project.default_mode)
        self.proj_mode.setCurrentIndex(idx_pm if idx_pm >= 0 else 0)
        self.proj_rename_collision.setChecked(cfg.project.rename_on_collision)
        self.proj_dir_edit.setText(cfg.project.default_directory)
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
        self.cons_cnn_pooled.setChecked(bool(cfg.consensus.cnn_rescore_pooled))
        self.cons_strain_gate.setValue(float(cfg.consensus.strain_gate_kcal))
        self.cons_strain_gate.setEnabled(self.cons_cnn_pooled.isChecked())
        idx_bb = self.box_backend.findData(cfg.box.default_pocket_backend)
        self.box_backend.setCurrentIndex(idx_bb if idx_bb >= 0 else 0)
        self.box_spacing.setValue(cfg.box.spacing_autodock)
        self.box_default_size.setValue(cfg.box.default_box_size)
        self.ad4_cpu.setValue(cfg.ad4.cpu)
        self.ad4_eval.setValue(cfg.ad4.ga_num_eval)
        self.ad4_runs.setValue(cfg.ad4.ga_run)
        self.ad4_rmstol.setValue(cfg.ad4.rmstol)
        self.ad4_seed.setValue(int(cfg.ad4.seed) if cfg.ad4.seed else 0)
        self.prot_strip_salts.setChecked(cfg.protonation.strip_salts)
        self.prot_tautomers.setChecked(cfg.protonation.standardize_tautomers)
        self.prot_enabled.setChecked(cfg.protonation.enabled)
        if self.prot_prog.findText(cfg.protonation.program) >= 0:
            self.prot_prog.setCurrentText(cfg.protonation.program)
        else:
            self.prot_prog.setCurrentText("auto")
        self.prot_enum_stereo.setChecked(cfg.protonation.enumerate_undefined_stereo)
        self.prot_max_stereo.setValue(cfg.protonation.max_stereoisomers)
        self.flt_max_mw.setValue(cfg.medchem_filter.max_mw)
        self.flt_max_logp.setValue(cfg.medchem_filter.max_logp)
        self.flt_max_hbd.setValue(cfg.medchem_filter.max_hbd)
        self.flt_max_hba.setValue(cfg.medchem_filter.max_hba)
        self.flt_max_rot.setValue(cfg.medchem_filter.max_rot_bonds)
        self.flt_max_ha.setValue(cfg.medchem_filter.max_heavy_atoms)
        self.flt_min_qed.setValue(cfg.medchem_filter.min_qed)
        self.flt_min_fsp3.setValue(cfg.medchem_filter.min_fsp3)
        self.flt_excl_pains.setChecked(cfg.medchem_filter.exclude_pains)
        self.flt_excl_brenk.setChecked(cfg.medchem_filter.exclude_brenk)
        self.plip_enabled.setChecked(cfg.plip.enabled)
        self.plip_xlsx.setChecked(cfg.plip.generate_xlsx)
        self.plip_xml.setChecked(cfg.plip.generate_xml)
        self.plip_pse.setChecked(cfg.plip.generate_pse)
        self.plip_top_n.setValue(cfg.plip.top_n_poses)
        self.batch_parallel.setValue(cfg.batch.max_parallel_ligands)
        self.batch_box_strategy.setCurrentText(cfg.batch.box_sizing)
        self.batch_skip_failed.setChecked(cfg.batch.skip_failed)
        self.batch_adaptive_exh.setChecked(bool(cfg.batch.adaptive_exhaustiveness))
        self.batch_refine_poses.setChecked(bool(cfg.batch.refine_poses))
        self.batch_refine_max_disp.setValue(float(cfg.batch.refine_max_disp))
        self.batch_refine_max_disp.setEnabled(self.batch_refine_poses.isChecked())
        self.log_show.setChecked(cfg.log.show_window)
        self.log_level.setCurrentIndex(0 if cfg.log.level <= 1 else 1)
        idx_theme = self.theme_combo.findData(str(cfg.ui.theme).lower())
        self.theme_combo.setCurrentIndex(idx_theme if idx_theme >= 0 else 0)
        self.chk_updates_cb.setChecked(bool(getattr(cfg.ui, "check_updates_on_startup", True)))

    def current_config(self) -> CarbonDockConfig:
        cfg = self._config
        cfg.project.default_ph = self.proj_ph.value()
        cfg.project.default_mode = str(self.proj_mode.currentData() or "batch")
        cfg.project.rename_on_collision = self.proj_rename_collision.isChecked()
        cfg.project.default_directory = self.proj_dir_edit.text().strip()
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
        cfg.consensus.cnn_rescore_pooled = self.cons_cnn_pooled.isChecked()
        cfg.consensus.strain_gate_kcal = self.cons_strain_gate.value()
        cfg.box.default_pocket_backend = str(self.box_backend.currentData() or "auto")
        cfg.box.spacing_autodock = self.box_spacing.value()
        cfg.box.default_box_size = self.box_default_size.value()
        cfg.ad4.cpu = self.ad4_cpu.value()
        cfg.ad4.ga_num_eval = self.ad4_eval.value()
        cfg.ad4.ga_run = self.ad4_runs.value()
        cfg.ad4.rmstol = self.ad4_rmstol.value()
        cfg.ad4.seed = self.ad4_seed.value() or None
        cfg.protonation.strip_salts = self.prot_strip_salts.isChecked()
        cfg.protonation.standardize_tautomers = self.prot_tautomers.isChecked()
        cfg.protonation.enabled = self.prot_enabled.isChecked()
        cfg.protonation.program = self.prot_prog.currentText()
        cfg.protonation.enumerate_undefined_stereo = self.prot_enum_stereo.isChecked()
        cfg.protonation.max_stereoisomers = self.prot_max_stereo.value()
        cfg.medchem_filter.max_mw = self.flt_max_mw.value()
        cfg.medchem_filter.max_logp = self.flt_max_logp.value()
        cfg.medchem_filter.max_hbd = self.flt_max_hbd.value()
        cfg.medchem_filter.max_hba = self.flt_max_hba.value()
        cfg.medchem_filter.max_rot_bonds = self.flt_max_rot.value()
        cfg.medchem_filter.max_heavy_atoms = self.flt_max_ha.value()
        cfg.medchem_filter.min_qed = self.flt_min_qed.value()
        cfg.medchem_filter.min_fsp3 = self.flt_min_fsp3.value()
        cfg.medchem_filter.exclude_pains = self.flt_excl_pains.isChecked()
        cfg.medchem_filter.exclude_brenk = self.flt_excl_brenk.isChecked()
        cfg.plip.enabled = self.plip_enabled.isChecked()
        cfg.plip.generate_xlsx = self.plip_xlsx.isChecked()
        cfg.plip.generate_xml = self.plip_xml.isChecked()
        cfg.plip.generate_pse = self.plip_pse.isChecked()
        cfg.plip.top_n_poses = self.plip_top_n.value()
        cfg.batch.max_parallel_ligands = self.batch_parallel.value()
        cfg.batch.box_sizing = self.batch_box_strategy.currentText()
        cfg.batch.skip_failed = self.batch_skip_failed.isChecked()
        cfg.batch.adaptive_exhaustiveness = self.batch_adaptive_exh.isChecked()
        cfg.batch.refine_poses = self.batch_refine_poses.isChecked()
        cfg.batch.refine_max_disp = self.batch_refine_max_disp.value()
        cfg.log.show_window = self.log_show.isChecked()
        cfg.log.level = 1 if self.log_level.currentIndex() == 0 else 2
        cfg.ui.theme = str(self.theme_combo.currentData() or "light")
        cfg.ui.check_updates_on_startup = self.chk_updates_cb.isChecked()
        return cfg

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        for idx, (_label, icon_name) in enumerate(_SETTINGS_CATEGORIES):
            item = self.category_list.item(idx)
            if item is not None:
                item.setIcon(svg_icon(icon_name, color=p["primary"], size=15, theme=self._theme))
        self.save_btn.setIcon(svg_icon("save", color=p["primary_text"], size=14, theme=self._theme))
        self.reset_btn.setIcon(svg_icon("reset", color=p["muted"], size=14, theme=self._theme))

    def _browse_project_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Default Project Folder", self.proj_dir_edit.text().strip() or "")
        if folder:
            self.proj_dir_edit.setText(folder)

    def _save_config(self) -> None:
        cfg = self.current_config()
        cfg.save(get_default_config_path())
        self.config_changed.emit(cfg)

    def _reset_defaults(self) -> None:
        cfg = CarbonDockConfig()
        cfg.tool_paths = dict(self._config.tool_paths)
        self.apply_config(cfg)
        self.config_changed.emit(cfg)


SettingsPanel = SettingsTab
__all__ = ["SettingsPanel", "SettingsTab"]
