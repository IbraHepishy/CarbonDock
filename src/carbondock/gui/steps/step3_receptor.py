"""Step 3 — Focused-target receptor loading, chains, cofactors/metals/waters curation, and health checks."""

from __future__ import annotations

from pathlib import Path
import re

from PySide6.QtCore import Qt, QThreadPool, Signal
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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.pdb_fetch import (
    fetch_alphafold_from_ebi,
    fetch_pdb_from_rcsb,
    is_uniprot_id,
    normalize_pdb_code,
    normalize_uniprot_id,
)
from carbondock.chemistry.receptor_prep import (
    has_pdbfixer,
    inspect_missing_receptor_features,
    repair_receptor_with_pdbfixer,
)
from carbondock.chemistry.structure import HetResidueInfo, StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingBox, DockingMode, Project, Receptor
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.shell.table_utils import fit_adaptive_table_columns, install_adaptive_table_columns
from carbondock.gui.steps.receptor_repair_dialog import ReceptorRepairDialog
from carbondock.gui.theme import get_palette, normalize_theme, repolish
from carbondock.gui.controllers.workers import FunctionWorker

__all__ = ["ReceptorRepairDialog", "ReceptorStepWidget"]


class ReceptorStepWidget(QWidget):
    """Step 3: Target/Off-Target loading, chain focus, HETATM & water curation, health diagnostics."""

    receptor_updated = Signal()
    reference_ligand_set = Signal(object)  # Path
    install_component_requested = Signal(str)
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step3_receptor")
        self._config = config
        self._project: Project | None = None
        self._target_info: StructureInfo | None = None
        self._chain_checkboxes: dict[str, QCheckBox] = {}
        self._cofactor_rows: list[tuple[QCheckBox, HetResidueInfo]] = []
        self._metal_rows: list[tuple[QCheckBox, QDoubleSpinBox, HetResidueInfo]] = []
        self._ligand_items: list[HetResidueInfo] = []
        self._ligand_buttons: list[tuple[QPushButton, HetResidueInfo]] = []
        self._active_workers: list[FunctionWorker] = []
        self._repair_acknowledged_path: Path | None = None
        self._repair_acknowledged_summary: str = ""
        self._theme = "light"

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

        title = QLabel("3. Receptor Loading & Curation", body)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Load a PDB/PDBQT or fetch from RCSB, choose chains to focus on, curate cofactors/metals/waters, and inspect structural health.",
            body,
        )
        subtitle.setProperty("role", "muted")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Target / Off-Target loading
        load_box = QGroupBox("Receptor Structure(s)", body)
        load_form = QFormLayout(load_box)

        t_row = QHBoxLayout()
        self.target_edit = QLineEdit(load_box)
        self.target_edit.setObjectName("step3_target_edit")
        self.target_edit.setReadOnly(True)
        self.target_edit.setPlaceholderText("Browse a .pdb/.ent/.pdbqt file or enter a 4-char RCSB PDB ID")
        self.target_browse_btn = QPushButton("Browse...", load_box)
        self.target_browse_btn.setObjectName("step3_btn_browse_target")
        self.target_pdb_edit = QLineEdit(load_box)
        self.target_pdb_edit.setObjectName("step3_target_pdb_edit")
        self.target_pdb_edit.setPlaceholderText("PDB / UniProt")
        self.target_pdb_edit.setFixedWidth(130)
        self.target_fetch_btn = QPushButton("Fetch PDB / AF", load_box)
        self.target_fetch_btn.setObjectName("step3_btn_fetch_pdb")
        t_row.addWidget(self.target_edit, 1)
        t_row.addWidget(self.target_browse_btn)
        t_row.addWidget(self.target_pdb_edit)
        t_row.addWidget(self.target_fetch_btn)
        load_form.addRow("Target Protein:", t_row)

        self.offtarget_toggle_cb = QCheckBox("Include optional Off-Target receptor for selectivity docking", load_box)
        self.offtarget_toggle_cb.setObjectName("step3_chk_offtarget")
        load_form.addRow("", self.offtarget_toggle_cb)

        self.offtarget_row_w = QWidget(load_box)
        o_row = QHBoxLayout(self.offtarget_row_w)
        o_row.setContentsMargins(0, 0, 0, 0)
        self.offtarget_edit = QLineEdit(self.offtarget_row_w)
        self.offtarget_edit.setObjectName("step3_offtarget_edit")
        self.offtarget_edit.setReadOnly(True)
        self.offtarget_edit.setPlaceholderText("Browse an off-target .pdb/.pdbqt or fetch PDB ID")
        self.offtarget_browse_btn = QPushButton("Browse...", self.offtarget_row_w)
        self.offtarget_browse_btn.setObjectName("step3_btn_browse_offtarget")
        self.offtarget_pdb_edit = QLineEdit(self.offtarget_row_w)
        self.offtarget_pdb_edit.setObjectName("step3_offtarget_pdb_edit")
        self.offtarget_pdb_edit.setPlaceholderText("PDB / UniProt")
        self.offtarget_pdb_edit.setFixedWidth(130)
        self.offtarget_fetch_btn = QPushButton("Fetch PDB / AF", self.offtarget_row_w)
        self.offtarget_fetch_btn.setObjectName("step3_btn_fetch_offtarget")
        o_row.addWidget(self.offtarget_edit, 1)
        o_row.addWidget(self.offtarget_browse_btn)
        o_row.addWidget(self.offtarget_pdb_edit)
        o_row.addWidget(self.offtarget_fetch_btn)
        self.offtarget_label = QLabel("Off-Target:", load_box)
        load_form.addRow(self.offtarget_label, self.offtarget_row_w)
        self.offtarget_label.hide()
        self.offtarget_row_w.hide()
        layout.addWidget(load_box)

        # Health warnings banner
        self.health_banner = QFrame(body)
        self.health_banner.setProperty("health_ok", True)
        hb_lay = QHBoxLayout(self.health_banner)
        hb_lay.setContentsMargins(12, 8, 12, 8)
        self.health_icon_lbl = QLabel("✓", self.health_banner)
        self.health_icon_lbl.setProperty("role", "health_icon")
        self.health_text_lbl = QLabel("Load a Target receptor to inspect chains, cofactors, metals, waters, and structural health.", self.health_banner)
        self.health_text_lbl.setWordWrap(True)
        self.repair_btn = QPushButton("Repair Missing Atoms (PDBFixer)...", self.health_banner)
        self.repair_btn.setObjectName("step3_btn_repair")
        self.repair_btn.setToolTip("Opt-in repair using optional PDBFixer + OpenMM (never modifies active site silently)")
        self.repair_btn.clicked.connect(self._repair_target_receptor)
        hb_lay.addWidget(self.health_icon_lbl)
        hb_lay.addWidget(self.health_text_lbl, 1)
        hb_lay.addWidget(self.repair_btn)
        layout.addWidget(self.health_banner)

        # Chains to focus on
        self.chains_box = QGroupBox("Chains to Focus On", body)
        ch_lay = QVBoxLayout(self.chains_box)
        ch_top = QHBoxLayout()
        self.chain_a_btn = QPushButton("Chain A Only", self.chains_box)
        self.chain_a_btn.setObjectName("step3_btn_chain_a")
        self.all_chains_btn = QPushButton("Select All Chains", self.chains_box)
        self.all_chains_btn.setObjectName("step3_btn_all_chains")
        self.chains_summary_lbl = QLabel("No receptor loaded.", self.chains_box)
        self.chains_summary_lbl.setProperty("role", "muted")
        ch_top.addWidget(self.chain_a_btn)
        ch_top.addWidget(self.all_chains_btn)
        ch_top.addWidget(self.chains_summary_lbl, 1)
        ch_lay.addLayout(ch_top)

        self.chains_container = QHBoxLayout()
        self.chains_container.setSpacing(14)
        ch_lay.addLayout(self.chains_container)
        layout.addWidget(self.chains_box)

        # HETATM Curation: Cofactors & Metals side-by-side
        het_row = QHBoxLayout()
        het_row.setSpacing(12)

        cof_box = QGroupBox("Biological Cofactors (Keep vs Drop)", body)
        cof_lay = QVBoxLayout(cof_box)
        self.cofactor_table = QTableWidget(0, 4, cof_box)
        self.cofactor_table.setObjectName("step3_table_cofactors")
        self.cofactor_table.setHorizontalHeaderLabels(["Keep", "Chain", "Residue", "Atoms"])
        install_adaptive_table_columns(self.cofactor_table, padding=14)
        self.cofactor_table.verticalHeader().setVisible(False)
        self.cofactor_table.setMinimumHeight(130)
        cof_lay.addWidget(self.cofactor_table)
        het_row.addWidget(cof_box, 1)

        met_box = QGroupBox("Metal Ions (Individual Charge && Retention)", body)
        met_lay = QVBoxLayout(met_box)
        self.metal_table = QTableWidget(0, 4, met_box)
        self.metal_table.setObjectName("step3_table_metals")
        self.metal_table.setHorizontalHeaderLabels(["Keep", "Chain", "Ion", "Charge"])
        install_adaptive_table_columns(self.metal_table, padding=14)
        self.metal_table.verticalHeader().setVisible(False)
        self.metal_table.setMinimumHeight(130)
        met_lay.addWidget(self.metal_table)
        het_row.addWidget(met_box, 1)
        layout.addLayout(het_row)

        # Co-Crystal Ligands & Waters
        cc_box = QGroupBox("Co-Crystal Ligands && Crystallographic Waters", body)
        cc_lay = QVBoxLayout(cc_box)
        self.ligand_het_table = QTableWidget(0, 4, cc_box)
        self.ligand_het_table.setObjectName("step3_table_ligands")
        self.ligand_het_table.setHorizontalHeaderLabels(["Chain", "Residue", "Heavy Atoms", "Action"])
        install_adaptive_table_columns(self.ligand_het_table, padding=14)
        self.ligand_het_table.verticalHeader().setVisible(False)
        self.ligand_het_table.setMinimumHeight(120)
        cc_lay.addWidget(self.ligand_het_table)

        wat_row = QHBoxLayout()
        self.keep_waters_cb = QCheckBox("Retain crystallographic waters within distance of co-crystal / site", cc_box)
        self.keep_waters_cb.setObjectName("step3_chk_keep_waters")
        self.water_cutoff_spin = QDoubleSpinBox(cc_box)
        self.water_cutoff_spin.setObjectName("step3_water_cutoff_spin")
        self.water_cutoff_spin.setRange(2.0, 10.0)
        self.water_cutoff_spin.setSingleStep(0.5)
        self.water_cutoff_spin.setValue(self._config.receptor_prep.water_distance_cutoff)
        self.water_count_lbl = QLabel("0 waters matched", cc_box)
        self.water_count_lbl.setProperty("pill", "neutral")
        wat_row.addWidget(self.keep_waters_cb)
        wat_row.addWidget(QLabel("Cutoff (Å):", cc_box))
        wat_row.addWidget(self.water_cutoff_spin)
        wat_row.addWidget(self.water_count_lbl)
        wat_row.addStretch(1)
        cc_lay.addLayout(wat_row)
        layout.addWidget(cc_box)

        # Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 3 Settings — Receptor Preparation Defaults", body)
        sf = QFormLayout()
        self.ff_combo = QComboBox(self.settings_panel.body_widget)
        self.ff_combo.setObjectName("step3_ff_combo")
        self.ff_combo.addItems(["AMBER", "CHARMM", "PARSE", "TYL06", "PEOEPB", "SWANSON"])
        self.default_cof_cb = QCheckBox("Keep biological cofactors by default", self.settings_panel.body_widget)
        self.default_cof_cb.setObjectName("step3_chk_default_cof")
        self.default_met_cb = QCheckBox("Keep non-Zn metal ions by default", self.settings_panel.body_widget)
        self.default_met_cb.setObjectName("step3_chk_default_met")
        sf.addRow("PDB2PQR Force Field:", self.ff_combo)
        sf.addRow(self.default_cof_cb)
        sf.addRow(self.default_met_cb)
        self.settings_panel.body_layout.addLayout(sf)
        layout.addWidget(self.settings_panel)

        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        # Signals
        self.target_browse_btn.clicked.connect(lambda: self._browse_receptor(False))
        self.target_fetch_btn.clicked.connect(lambda: self._fetch_pdb(False))
        self.target_pdb_edit.returnPressed.connect(lambda: self._fetch_pdb(False))
        self.offtarget_toggle_cb.toggled.connect(self._on_offtarget_toggled)
        self.offtarget_browse_btn.clicked.connect(lambda: self._browse_receptor(True))
        self.offtarget_fetch_btn.clicked.connect(lambda: self._fetch_pdb(True))
        self.offtarget_pdb_edit.returnPressed.connect(lambda: self._fetch_pdb(True))
        self.chain_a_btn.clicked.connect(self._select_chain_a_only)
        self.all_chains_btn.clicked.connect(self._select_all_chains)
        self.keep_waters_cb.toggled.connect(self._sync_to_receptor)
        self.water_cutoff_spin.valueChanged.connect(self._sync_to_receptor)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self.apply_theme("light")

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.ff_combo.setCurrentText(cfg.pdb2pqr.forcefield)
        self.default_cof_cb.setChecked(cfg.receptor_prep.keep_cofactors_by_default)
        self.default_met_cb.setChecked(cfg.receptor_prep.keep_metals_by_default)
        if self._project is None or self._project.target is None:
            self.keep_waters_cb.setChecked(cfg.receptor_prep.keep_waters)
            self.water_cutoff_spin.setValue(cfg.receptor_prep.water_distance_cutoff)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.target_fetch_btn.setIcon(svg_icon("download", color=p["primary"], size=14, theme=self._theme))
        self.offtarget_fetch_btn.setIcon(svg_icon("download", color=p["primary"], size=14, theme=self._theme))
        self.target_browse_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.offtarget_browse_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.settings_panel.apply_theme(self._theme)

    def set_project(self, project: Project | None) -> None:
        self._project = project
        if project is None:
            self.reset()
            return
        is_off = project.mode == DockingMode.OFF_TARGET or project.offtarget is not None
        self.offtarget_toggle_cb.blockSignals(True)
        self.offtarget_toggle_cb.setChecked(is_off)
        self.offtarget_toggle_cb.blockSignals(False)
        self.offtarget_label.setVisible(is_off)
        self.offtarget_row_w.setVisible(is_off)

        if project.target is not None:
            self.target_edit.setText(str(project.target.source_path))
            if Path(project.target.source_path).is_file():
                self._inspect_target(project.target.source_path, preserve_existing=True)
        else:
            self.target_edit.clear()
            self._clear_inspection()

        self.offtarget_edit.setText(str(project.offtarget.source_path) if project.offtarget else "")

    def _repair_target_receptor(self) -> None:
        if self._project is None or self._project.target is None:
            QMessageBox.warning(self, "No Target", "Load a Target receptor first.")
            return
        src = Path(self._project.target.source_path)
        if not src.is_file():
            QMessageBox.warning(self, "Missing File", f"Receptor file not found: {src}")
            return
        if not has_pdbfixer():
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setWindowTitle("PDBFixer Not Installed")
            msg.setText(
                "Controlled receptor repair requires optional PDBFixer + OpenMM.\n\n"
                "Click 'Install Now...' to install via conda-forge, or run manually:\n"
                "  conda install -c conda-forge pdbfixer openmm"
            )
            install_btn = msg.addButton("Install Now...", QMessageBox.ButtonRole.AcceptRole)
            msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()
            if msg.clickedButton() is install_btn:
                self.install_component_requested.emit("pdbfixer")
            return
        diag = inspect_missing_receptor_features(
            src,
            site_coords=self._resolve_site_ref_coords() or None,
            selected_chains=self._chain_filter(),
        )
        dlg = ReceptorRepairDialog(diag, receptor_name=src.name, parent=self)
        if dlg.exec() != ReceptorRepairDialog.DialogCode.Accepted:
            return
        opts = dlg.selected_options()
        base_name = re.sub(r"(_repaired)+$", "", self._project.target.name)
        n_breaks = len(diag.get("chain_breaks") or [])
        skipped_note = f"; left {n_breaks} chain break(s) untouched" if (n_breaks and not opts["add_missing_residues"]) else ""

        if not any(opts.values()):
            self._repair_acknowledged_path = src.resolve()
            self._repair_acknowledged_summary = (
                f"No repairs applied to {src.name} — remaining notices acknowledged"
                + (f" ({n_breaks} chain break(s) kept untouched)" if n_breaks else "")
                + "."
            )
            self.log_message.emit("info", f"Receptor check acknowledged for {src.name}{skipped_note}.")
            self._update_health_and_waters()
            return

        out_pdb = self._project.receptors_dir / f"{base_name}_repaired.pdb"
        try:
            repaired, actions = repair_receptor_with_pdbfixer(
                src,
                out_pdb,
                add_missing_atoms=opts["add_missing_atoms"],
                add_missing_residues=opts["add_missing_residues"],
                replace_nonstandard=opts["replace_nonstandard"],
                resolve_altlocs_first=opts["resolve_altlocs_first"],
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Repair Failed", str(exc))
            return
        detail = "; ".join(actions) if actions else "no changes needed"
        summary = f"PDBFixer repair {src.name} → {repaired.name}: {detail}{skipped_note}"
        self.log_message.emit("success", summary)
        self._repair_acknowledged_path = repaired.resolve()
        self._repair_acknowledged_summary = f"Repair applied ({repaired.name}) — {detail}{skipped_note}."
        self.load_receptor_path(repaired, is_offtarget=False, _preserve_ack=True)

    def _on_offtarget_toggled(self, checked: bool) -> None:
        self.offtarget_label.setVisible(checked)
        self.offtarget_row_w.setVisible(checked)
        if self._project is not None:
            if checked:
                self._project.mode = DockingMode.OFF_TARGET
            elif self._project.mode == DockingMode.OFF_TARGET:
                self._project.mode = DockingMode.BATCH if len(self._project.ligands) > 1 else DockingMode.SIMPLE
                self._project.offtarget = None
                self.offtarget_edit.clear()
        self.receptor_updated.emit()

    def _browse_receptor(self, is_offtarget: bool) -> None:
        if self._project is None:
            QMessageBox.warning(self, "Project Required", "Create or open a project in Step 1 first.")
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Off-Target Receptor" if is_offtarget else "Select Target Receptor",
            "",
            "Protein Structures (*.pdb *.ent *.cif *.mmcif *.pdbqt)",
        )
        if chosen:
            self.load_receptor_path(Path(chosen), is_offtarget=is_offtarget)

    def _fetch_pdb(self, is_offtarget: bool) -> None:
        if self._project is None:
            QMessageBox.warning(self, "Project Required", "Create or open a project in Step 1 first.")
            return
        code_edit = self.offtarget_pdb_edit if is_offtarget else self.target_pdb_edit
        btn = self.offtarget_fetch_btn if is_offtarget else self.target_fetch_btn
        raw_id = code_edit.text().strip()
        is_af = raw_id.lower().startswith(("af:", "alphafold:", "uniprot:")) or (
            len(raw_id) >= 6 and is_uniprot_id(raw_id)
        )
        try:
            if is_af:
                code = normalize_uniprot_id(raw_id)
                fetch_fn = fetch_alphafold_from_ebi
                src_label = f"AlphaFold DB '{code}'"
            else:
                code = normalize_pdb_code(raw_id)
                fetch_fn = fetch_pdb_from_rcsb
                src_label = f"RCSB PDB '{code}'"
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid PDB / UniProt ID", str(exc))
            return
        code_edit.setText(code)
        btn.setEnabled(False)
        btn.setText("Fetching...")
        self.log_message.emit("info", f"Downloading {'Off-Target' if is_offtarget else 'Target'} {src_label}...")
        worker = FunctionWorker(f"fetch:{code}", fetch_fn, code, self._project.receptors_dir)
        self._active_workers.append(worker)

        def _done(path: Path) -> None:
            btn.setEnabled(True)
            btn.setText("Fetch PDB / AF")
            if worker in self._active_workers:
                self._active_workers.remove(worker)
            self.load_receptor_path(Path(path), is_offtarget=is_offtarget)

        def _err(msg: str) -> None:
            btn.setEnabled(True)
            btn.setText("Fetch PDB / AF")
            if worker in self._active_workers:
                self._active_workers.remove(worker)
            first = msg.strip().splitlines()[0] if msg.strip() else "Download failed"
            self.log_message.emit("error", f"Fetch failed for '{code}': {first}")
            QMessageBox.warning(self, "Fetch Failed", f"Could not fetch '{code}':\n{first}")

        worker.signals.finished.connect(_done)
        worker.signals.error.connect(_err)
        QThreadPool.globalInstance().start(worker)

    def load_receptor_path(self, src: Path, is_offtarget: bool = False, *, _preserve_ack: bool = False) -> None:
        if self._project is None:
            return
        rec = Receptor(
            name=src.stem.replace(" ", "_"),
            source_path=src,
            keep_metals=self._config.receptor_prep.keep_metals_by_default,
            keep_waters=self._config.receptor_prep.keep_waters,
            water_distance_cutoff=self._config.receptor_prep.water_distance_cutoff,
            needs_preparation=(src.suffix.lower() != ".pdbqt"),
        )
        if is_offtarget:
            self._project.offtarget = rec
            self._project.mode = DockingMode.OFF_TARGET
            self.offtarget_edit.setText(str(src))
            self.log_message.emit("success", f"Loaded Off-Target receptor: {src.name}")
        else:
            if not _preserve_ack:
                self._repair_acknowledged_path = None
                self._repair_acknowledged_summary = ""
            self._project.target = rec
            self._project.reference_ligand = None
            self._project.reference_ligand_selection = ""
            self._project.target_box = DockingBox()
            self.target_edit.setText(str(src))
            self._inspect_target(src, preserve_existing=False)
            self.log_message.emit("success", f"Loaded Target receptor: {src.name}")
        self.receptor_updated.emit()

    def _clear_inspection(self) -> None:
        self._target_info = None
        while self.chains_container.count():
            item = self.chains_container.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._chain_checkboxes.clear()
        self._cofactor_rows.clear()
        self._metal_rows.clear()
        self._ligand_items.clear()
        self._ligand_buttons.clear()
        self.cofactor_table.setRowCount(0)
        self.metal_table.setRowCount(0)
        self.ligand_het_table.setRowCount(0)
        self.chains_summary_lbl.setText("No receptor loaded.")
        self.water_count_lbl.setText("0 waters matched")
        self.health_banner.setProperty("health_ok", True)
        self.health_banner.setProperty("health_banner", False)
        repolish(self.health_banner)
        self.health_icon_lbl.setText("✓")
        self.health_text_lbl.setText("Load a Target receptor to inspect chains, cofactors, metals, waters, and structural health.")
        self.repair_btn.setText("Repair Missing Atoms (PDBFixer)...")

    def _inspect_target(self, pdb_path: Path, *, preserve_existing: bool = False) -> None:
        self._clear_inspection()
        try:
            info = StructureInfo.from_cache(pdb_path)
        except Exception as exc:  # noqa: BLE001
            self.log_message.emit("error", f"Failed to parse receptor {pdb_path.name}: {exc}")
            return
        self._target_info = info
        rec = self._project.target if self._project else None

        # Populate chain checkboxes
        chain_rows = info.chain_summary()
        existing_chains = set(rec.selected_chains) if (preserve_existing and rec and rec.selected_chains) else None
        for row in chain_rows:
            ch = row["chain"] or "(blank)"
            cb = QCheckBox(f"Chain {ch} ({row['protein_residues']} res)", self.chains_box)
            cb.setChecked(True if existing_chains is None else (row["chain"] in existing_chains))
            cb.setProperty("chain_code", row["chain"])
            cb.toggled.connect(self._on_chains_changed)
            self._chain_checkboxes[row["chain"]] = cb
            self.chains_container.addWidget(cb)
        self.chains_container.addStretch(1)

        self._rebuild_het_tables(preserve_existing=preserve_existing)
        self._update_health_and_waters()

    def _selected_chain_codes(self) -> list[str]:
        selected = [code for code, cb in self._chain_checkboxes.items() if cb.isChecked()]
        if not selected and self._chain_checkboxes:
            return []
        return selected

    def _select_chain_a_only(self) -> None:
        if not self._chain_checkboxes:
            return
        target_key = "A" if "A" in self._chain_checkboxes else next(iter(self._chain_checkboxes))
        for code, cb in self._chain_checkboxes.items():
            cb.blockSignals(True)
            cb.setChecked(code == target_key)
            cb.blockSignals(False)
        self._on_chains_changed()

    def _select_all_chains(self) -> None:
        for cb in self._chain_checkboxes.values():
            cb.blockSignals(True)
            cb.setChecked(True)
            cb.blockSignals(False)
        self._on_chains_changed()

    def _on_chains_changed(self) -> None:
        self._rebuild_het_tables(preserve_existing=False)
        self._update_health_and_waters()
        self._sync_to_receptor()

    def _rebuild_het_tables(self, *, preserve_existing: bool = False) -> None:
        if self._target_info is None:
            return
        rec = self._project.target if self._project else None
        chains = self._selected_chain_codes()
        all_chains = list(self._chain_checkboxes.keys())
        chain_filter = None if (not chains or len(chains) == len(all_chains)) else chains
        classified = self._target_info.classify_hetatms(chain_filter)

        # Cofactors
        self._cofactor_rows.clear()
        cofactors = classified["cofactors"]
        self.cofactor_table.setRowCount(len(cofactors))
        for r, item in enumerate(cofactors):
            cb = QCheckBox(self.cofactor_table)
            default_keep = (
                item.selection in rec.kept_cofactors
                if (preserve_existing and rec and rec.kept_cofactors)
                else self._config.receptor_prep.keep_cofactors_by_default
            )
            cb.setChecked(default_keep)
            cb.toggled.connect(self._sync_to_receptor)
            self._cofactor_rows.append((cb, item))
            self.cofactor_table.setCellWidget(r, 0, cb)
            self.cofactor_table.setItem(r, 1, QTableWidgetItem(item.chain or "-"))
            self.cofactor_table.setItem(r, 2, QTableWidgetItem(f"{item.res_name}{item.res_seq}"))
            self.cofactor_table.setItem(r, 3, QTableWidgetItem(str(item.atom_count)))

        # Metals
        self._metal_rows.clear()
        metals = classified["metals"]
        self.metal_table.setRowCount(len(metals))
        for r, item in enumerate(metals):
            cb = QCheckBox(self.metal_table)
            if preserve_existing and rec and rec.metal_selection_explicit:
                keep = item.selection in rec.kept_metals
            else:
                keep = item.res_name.upper() == "ZN" or self._config.receptor_prep.keep_metals_by_default
            cb.setChecked(keep)
            cb.toggled.connect(self._sync_to_receptor)
            chg_spin = QDoubleSpinBox(self.metal_table)
            chg_spin.setRange(-4.0, 6.0)
            chg_spin.setDecimals(2)
            chg_spin.setSingleStep(0.5)
            init_chg = (
                rec.custom_metal_charges.get(item.selection, rec.custom_metal_charges.get(item.res_name.upper(), item.default_charge))
                if (preserve_existing and rec)
                else item.default_charge
            )
            chg_spin.setValue(float(init_chg))
            chg_spin.valueChanged.connect(self._sync_to_receptor)
            self._metal_rows.append((cb, chg_spin, item))
            self.metal_table.setCellWidget(r, 0, cb)
            self.metal_table.setItem(r, 1, QTableWidgetItem(item.chain or "-"))
            self.metal_table.setItem(r, 2, QTableWidgetItem(f"{item.res_name}{item.res_seq}"))
            self.metal_table.setCellWidget(r, 3, chg_spin)

        # Co-crystal ligands
        self._ligand_items = classified["ligands"]
        self._ligand_buttons.clear()
        self.ligand_het_table.setRowCount(len(self._ligand_items))
        for r, item in enumerate(self._ligand_items):
            self.ligand_het_table.setItem(r, 0, QTableWidgetItem(item.chain or "-"))
            self.ligand_het_table.setItem(r, 1, QTableWidgetItem(f"{item.res_name}{item.res_seq}"))
            self.ligand_het_table.setItem(r, 2, QTableWidgetItem(str(item.atom_count)))
            btn = QPushButton("Redock Co-Crystal", self.ligand_het_table)
            btn.setToolTip(
                "Extract co-crystal ligand, set as redocking RMSD reference, "
                "and add to Step 4 Ligands for preparation & docking"
            )
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, h=item: self._extract_as_reference(h))
            self._ligand_buttons.append((btn, item))
            self.ligand_het_table.setCellWidget(r, 3, btn)
        self.refresh_reference_buttons()
        fit_adaptive_table_columns(self.cofactor_table, padding=14)
        fit_adaptive_table_columns(self.metal_table, padding=14)
        fit_adaptive_table_columns(self.ligand_het_table, padding=14)

        self.chains_summary_lbl.setText(
            f"Active chains: {', '.join(chains) if chains else 'All'} | "
            f"{len(cofactors)} cofactor(s), {len(metals)} metal(s), {len(self._ligand_items)} co-crystal ligand(s)"
        )
        self._sync_to_receptor()

    def _chain_filter(self) -> list[str] | None:
        chains = self._selected_chain_codes()
        all_chains = list(self._chain_checkboxes.keys())
        return None if (not chains or len(chains) == len(all_chains)) else chains

    def _resolve_site_ref_coords(self) -> list[tuple[float, float, float]]:
        if self._target_info is None:
            return []
        valid_sels = [h.selection for h in self._ligand_items]
        water_ref_sel = ""
        if self._project and self._project.reference_ligand_selection in valid_sels:
            water_ref_sel = self._project.reference_ligand_selection
        elif (
            self._project
            and self._project.target
            and self._project.target.water_reference_selection in valid_sels
        ):
            water_ref_sel = self._project.target.water_reference_selection
        elif valid_sels:
            water_ref_sel = valid_sels[0]
        if water_ref_sel:
            coords = self._target_info.coords_for_selection(water_ref_sel)
            if coords:
                return coords
        if self._project and self._project.target_box and self._project.target_box.center is not None:
            cx, cy, cz = self._project.target_box.center
            return [(float(cx), float(cy), float(cz))]
        return []

    def _update_health_and_waters(self) -> None:
        if self._target_info is None:
            return
        chain_filter = self._chain_filter()
        ref_coords = self._resolve_site_ref_coords()
        health = self._target_info.inspect_health(chain_filter, site_coords=ref_coords or None)

        cur_resolved = (
            Path(self._project.target.source_path).resolve()
            if (self._project and self._project.target and Path(self._project.target.source_path).exists())
            else None
        )
        is_acknowledged = (
            self._repair_acknowledged_path is not None
            and cur_resolved is not None
            and cur_resolved == self._repair_acknowledged_path
        )

        if is_acknowledged:
            self.health_banner.setProperty("health_ok", True)
            self.health_banner.setProperty("health_banner", False)
            self.health_icon_lbl.setText("✓")
            rem_note = (
                f"\nRemaining notices (acknowledged): {'; '.join(health.warnings)}"
                if health.warnings
                else ""
            )
            self.health_text_lbl.setText(
                f"{self._repair_acknowledged_summary}{rem_note}"
            )
            self.repair_btn.setText("Re-open Repair Options…")
        elif health.repair_recommendation == "recommended":
            self.health_banner.setProperty("health_banner", True)
            self.health_banner.setProperty("health_ok", False)
            self.health_icon_lbl.setText("⚠")
            self.health_text_lbl.setText(
                "Receptor Health — Binding-Site Repair Recommended:\n• " + "\n• ".join(health.warnings)
            )
            self.repair_btn.setText("Repair Missing Atoms (Recommended)...")
        elif health.warnings and health.repair_recommendation == "not_needed":
            self.health_banner.setProperty("health_ok", True)
            self.health_banner.setProperty("health_banner", False)
            self.health_icon_lbl.setText("✓")
            self.health_text_lbl.setText(
                "Receptor Pocket Clean (Distal Notes Only — Safe to Ignore):\n• " + "\n• ".join(health.warnings)
            )
            self.repair_btn.setText("Repair Missing Atoms (PDBFixer)...")
        elif health.warnings:
            self.health_banner.setProperty("health_banner", True)
            self.health_banner.setProperty("health_ok", False)
            self.health_icon_lbl.setText("⚠")
            hint = ""
            if not health.site_reference_used:
                hint = "\nTip: Select a co-crystal ligand or pocket box to classify proximity to the binding site."
            self.health_text_lbl.setText(
                "Receptor Health Warnings:\n• " + "\n• ".join(health.warnings) + hint
            )
            self.repair_btn.setText("Repair Missing Atoms (PDBFixer)...")
        else:
            self.health_banner.setProperty("health_ok", True)
            self.health_banner.setProperty("health_banner", False)
            self.health_icon_lbl.setText("✓")
            self.health_text_lbl.setText(
                f"Structure looks clean — no altlocs, chain breaks, or missing atoms detected. "
                f"({health.water_count} crystallographic water(s) present)"
            )
            self.repair_btn.setText("Repair Missing Atoms (PDBFixer)...")
        repolish(self.health_banner)
        if self._project and self._project.target:
            self._project.target.health_warnings = list(health.warnings)

        # Count waters within cutoff of reference or primary co-crystal ligand
        matched = self._target_info.waters_within_distance(
            ref_coords,
            cutoff=self.water_cutoff_spin.value(),
            selected_chains=chain_filter,
        )
        self.water_count_lbl.setText(f"{len(matched)} water(s) within {self.water_cutoff_spin.value():.1f} Å")

    def refresh_reference_buttons(self) -> None:
        active_sel = self._project.reference_ligand_selection if self._project else ""
        for btn, item in self._ligand_buttons:
            is_active = bool(active_sel) and active_sel == item.selection
            btn.setText("✓ Active Reference" if is_active else "Redock Co-Crystal")

    def _sync_to_receptor(self) -> None:
        if self._project is None or self._project.target is None:
            return
        rec = self._project.target
        chains = self._selected_chain_codes()
        all_chains = list(self._chain_checkboxes.keys())
        rec.selected_chains = [] if len(chains) == len(all_chains) else chains
        rec.kept_cofactors = [item.selection for cb, item in self._cofactor_rows if cb.isChecked()]
        rec.kept_metals = [item.selection for cb, _sp, item in self._metal_rows if cb.isChecked()]
        rec.metal_selection_explicit = True
        rec.keep_metals = bool(rec.kept_metals)
        rec.custom_metal_charges = {item.selection: float(sp.value()) for cb, sp, item in self._metal_rows if cb.isChecked()}
        rec.keep_waters = self.keep_waters_cb.isChecked()
        rec.water_distance_cutoff = float(self.water_cutoff_spin.value())
        valid_sels = {h.selection for h in self._ligand_items}
        if rec.water_reference_selection not in valid_sels:
            if self._project.reference_ligand_selection in valid_sels:
                rec.water_reference_selection = self._project.reference_ligand_selection
            elif self._ligand_items:
                rec.water_reference_selection = self._ligand_items[0].selection
            else:
                rec.water_reference_selection = ""
        self._update_health_and_waters()
        self.receptor_updated.emit()

    def _extract_as_reference(self, het: HetResidueInfo) -> None:
        if self._project is None or self._project.target is None or self._target_info is None:
            return
        safe_tag = het.selection.replace(":", "_")
        out_pdb = self._project.receptors_dir / f"{self._project.target.name}_cocrystal_{safe_tag}.pdb"
        self._target_info.extract_het_ligand(het.selection, out_pdb)
        self._project.reference_ligand = out_pdb
        self._project.reference_ligand_selection = het.selection
        self._project.target.water_reference_selection = het.selection
        self.refresh_reference_buttons()
        self._update_health_and_waters()
        self.log_message.emit("success", f"Set '{het.selection}' as redocking reference -> {out_pdb.name}")
        self.reference_ligand_set.emit(out_pdb)

    def _save_as_default(self) -> None:
        self._config.pdb2pqr.forcefield = self.ff_combo.currentText()
        self._config.receptor_prep.keep_cofactors_by_default = self.default_cof_cb.isChecked()
        self._config.receptor_prep.keep_metals_by_default = self.default_met_cb.isChecked()
        self._config.receptor_prep.keep_waters = self.keep_waters_cb.isChecked()
        self._config.receptor_prep.water_distance_cutoff = float(self.water_cutoff_spin.value())
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 3 receptor curation defaults to config.json.")

    def reset(self) -> None:
        self._project = None
        self._repair_acknowledged_path = None
        self._repair_acknowledged_summary = ""
        self.target_edit.clear()
        self.target_pdb_edit.clear()
        self.offtarget_edit.clear()
        self.offtarget_pdb_edit.clear()
        self.offtarget_toggle_cb.setChecked(False)
        self.keep_waters_cb.setChecked(self._config.receptor_prep.keep_waters)
        self.water_cutoff_spin.setValue(self._config.receptor_prep.water_distance_cutoff)
        self._clear_inspection()
