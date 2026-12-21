"""Modular Project, Receptor, and Multi-Ligand Library input panel."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.filters import FilterCriteria, evaluate_filter, has_pains_alert
from carbondock.chemistry.ligand_prep import SUPPORTED_LIGAND_FORMATS, ingest_ligands
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, normalize_pdb_code
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import (
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs
from carbondock.gui.icons import svg_icon
from carbondock.gui.mol_preview import LigandPreviewWidget
from carbondock.gui.table_utils import SortableTableWidgetItem
from carbondock.gui.theme import get_palette, normalize_theme
from carbondock.gui.workers import FunctionWorker


class _FilterDialog(QDialog):
    """Dialog for configuring Lipinski / Veber / PAINS ligand library filters."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Filter Ligand Library")
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.max_mw = QDoubleSpinBox(self)
        self.max_mw.setRange(50.0, 5000.0)
        self.max_mw.setValue(500.0)
        self.max_logp = QDoubleSpinBox(self)
        self.max_logp.setRange(-5.0, 20.0)
        self.max_logp.setValue(5.0)
        self.max_hbd = QSpinBox(self)
        self.max_hbd.setRange(0, 50)
        self.max_hbd.setValue(5)
        self.max_hba = QSpinBox(self)
        self.max_hba.setRange(0, 50)
        self.max_hba.setValue(10)
        self.max_rot = QSpinBox(self)
        self.max_rot.setRange(0, 100)
        self.max_rot.setValue(10)
        self.max_ha = QSpinBox(self)
        self.max_ha.setRange(1, 500)
        self.max_ha.setValue(100)
        self.exclude_pains = QCheckBox("Exclude PAINS alerts (requires RDKit)", self)

        form.addRow("Max MW:", self.max_mw)
        form.addRow("Max LogP:", self.max_logp)
        form.addRow("Max HBD:", self.max_hbd)
        form.addRow("Max HBA:", self.max_hba)
        form.addRow("Max Rotatable Bonds:", self.max_rot)
        form.addRow("Max Heavy Atoms:", self.max_ha)
        form.addRow(self.exclude_pains)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def criteria(self) -> FilterCriteria:
        return FilterCriteria(
            max_mw=self.max_mw.value(),
            max_logp=self.max_logp.value(),
            max_hbd=self.max_hbd.value(),
            max_hba=self.max_hba.value(),
            max_rot_bonds=self.max_rot.value(),
            max_heavy_atoms=self.max_ha.value(),
            exclude_pains=self.exclude_pains.isChecked(),
        )


class InputPanel(QWidget):
    """Project setup, target/off-target receptors, and multi-ligand library manager."""

    project_created = Signal(object)  # Project
    prepare_requested = Signal()
    log_message = Signal(str, str)  # (level, msg)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("input_panel")
        self.project: Project | None = None
        self._program: DockingProgram = DockingProgram.VINA
        self._active_workers: list[FunctionWorker] = []

        root = QVBoxLayout(self)

        # 1. Project Group
        proj_box = QGroupBox("1. Project && Simulation Mode", self)
        proj_form = QFormLayout(proj_box)

        name_loc_row = QHBoxLayout()
        self.project_name_edit = QLineEdit("Project_Docking", proj_box)
        self.location_edit = QLineEdit(str(Path.home()), proj_box)
        self.browse_loc_btn = QPushButton("Location...", proj_box)
        self.create_proj_btn = QPushButton("Create Project", proj_box)
        name_loc_row.addWidget(self.project_name_edit, 1)
        name_loc_row.addWidget(self.location_edit, 2)
        name_loc_row.addWidget(self.browse_loc_btn)
        name_loc_row.addWidget(self.create_proj_btn)
        proj_form.addRow("Project Name / Dir:", name_loc_row)

        mode_row = QHBoxLayout()
        self.mode_combo = QComboBox(proj_box)
        self.mode_combo.addItem("Simple Docking (Single Ligand)", DockingMode.SIMPLE)
        self.mode_combo.addItem("Batch Series Docking (Multiple Ligands)", DockingMode.BATCH)
        self.mode_combo.addItem("Off-Target Selectivity", DockingMode.OFF_TARGET)
        self.mode_combo.addItem("Scoring Only", DockingMode.SCORING)
        self.ph_spin = QDoubleSpinBox(proj_box)
        self.ph_spin.setRange(0.0, 14.0)
        self.ph_spin.setSingleStep(0.1)
        self.ph_spin.setValue(7.4)
        mode_row.addWidget(self.mode_combo, 2)
        mode_row.addWidget(QLabel("pH:", proj_box))
        mode_row.addWidget(self.ph_spin)
        proj_form.addRow("Docking Mode:", mode_row)

        param_row = QHBoxLayout()
        self.para_edit = QLineEdit(proj_box)
        self.para_edit.setPlaceholderText("Optional custom AD4 parameter file (*.dat)")
        self.para_edit.setReadOnly(True)
        self.para_btn = QPushButton("AD4 Parameter File...", proj_box)
        param_row.addWidget(self.para_edit, 1)
        param_row.addWidget(self.para_btn)
        proj_form.addRow("Custom AD4 .dat:", param_row)

        root.addWidget(proj_box)

        # 2. Receptors Group
        rec_box = QGroupBox("2. Protein Receptor(s)", self)
        rec_form = QFormLayout(rec_box)

        t_row = QHBoxLayout()
        self.target_edit = QLineEdit(rec_box)
        self.target_edit.setReadOnly(True)
        self.target_edit.setPlaceholderText("Browse a .pdb/.pdbqt file or fetch a PDB ID")
        self.target_btn = QPushButton("Browse...", rec_box)
        self.target_pdb_edit = QLineEdit(rec_box)
        self.target_pdb_edit.setPlaceholderText("PDB ID (e.g. 4ASD)")
        self.target_pdb_edit.setMaxLength(8)
        self.target_pdb_edit.setFixedWidth(130)
        self.target_fetch_btn = QPushButton("Fetch PDB", rec_box)
        self.target_fetch_btn.setToolTip("Download the receptor structure from RCSB PDB by 4-character PDB code")
        t_row.addWidget(self.target_edit, 1)
        t_row.addWidget(self.target_btn)
        t_row.addWidget(self.target_pdb_edit)
        t_row.addWidget(self.target_fetch_btn)
        rec_form.addRow("Target Protein:", t_row)

        o_row = QHBoxLayout()
        self.offtarget_edit = QLineEdit(rec_box)
        self.offtarget_edit.setReadOnly(True)
        self.offtarget_edit.setPlaceholderText("Browse a .pdb/.pdbqt file or fetch a PDB ID")
        self.offtarget_btn = QPushButton("Browse...", rec_box)
        self.offtarget_pdb_edit = QLineEdit(rec_box)
        self.offtarget_pdb_edit.setPlaceholderText("PDB ID (e.g. 3APF)")
        self.offtarget_pdb_edit.setMaxLength(8)
        self.offtarget_pdb_edit.setFixedWidth(130)
        self.offtarget_fetch_btn = QPushButton("Fetch PDB", rec_box)
        self.offtarget_fetch_btn.setToolTip("Download the off-target receptor from RCSB PDB by 4-character PDB code")
        o_row.addWidget(self.offtarget_edit, 1)
        o_row.addWidget(self.offtarget_btn)
        o_row.addWidget(self.offtarget_pdb_edit)
        o_row.addWidget(self.offtarget_fetch_btn)
        self.offtarget_row_widget = QWidget(rec_box)
        self.offtarget_row_widget.setLayout(o_row)
        self.offtarget_label = QLabel("Off-Target Protein:", rec_box)
        rec_form.addRow(self.offtarget_label, self.offtarget_row_widget)
        self.offtarget_label.hide()
        self.offtarget_row_widget.hide()

        metal_row = QHBoxLayout()
        self.keep_metals_cb = QCheckBox("Keep non-Zn metals", rec_box)
        self.metal_charges_edit = QLineEdit(rec_box)
        self.metal_charges_edit.setPlaceholderText("Optional charges e.g. MG:2.0,FE:2.0")
        metal_row.addWidget(self.keep_metals_cb)
        metal_row.addWidget(self.metal_charges_edit, 1)
        rec_form.addRow("Metals:", metal_row)

        root.addWidget(rec_box)

        # 3. Ligand Library Manager
        lig_box = QGroupBox("3. Ligand Library (Single or Series)", self)
        lig_layout = QVBoxLayout(lig_box)

        toolbar = QHBoxLayout()
        self.add_files_btn = QPushButton("Add Ligands...", lig_box)
        self.add_dir_btn = QPushButton("Add Folder...", lig_box)
        self.redock_btn = QPushButton("Redock Co-Crystal...", lig_box)
        self.redock_btn.setToolTip(
            "Extract a co-crystallized ligand from the Target receptor PDB and set it as the redocking reference"
        )
        self.filter_btn = QPushButton("Filter Library...", lig_box)
        self.remove_btn = QPushButton("Remove Selected", lig_box)
        self.clear_btn = QPushButton("Clear", lig_box)
        self.prepare_btn = QPushButton("Prepare Receptors && Ligands", lig_box)
        self.prepare_btn.setProperty("variant", "primary")
        self._theme = "light"

        toolbar.addWidget(self.add_files_btn)
        toolbar.addWidget(self.add_dir_btn)
        toolbar.addWidget(self.redock_btn)
        toolbar.addWidget(self.filter_btn)
        toolbar.addWidget(self.remove_btn)
        toolbar.addWidget(self.clear_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(self.prepare_btn)
        lig_layout.addLayout(toolbar)

        lig_splitter = QSplitter(Qt.Orientation.Horizontal, lig_box)
        self.ligand_table = QTableWidget(0, 9, lig_splitter)
        self.ligand_table.setHorizontalHeaderLabels(
            ["Use", "ID", "Name", "Format", "Heavy Atoms", "Rg (A)", "MW", "LogP", "Status"]
        )
        self.ligand_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ligand_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ligand_table.setAlternatingRowColors(True)
        self.ligand_table.verticalHeader().setVisible(False)
        self.ligand_table.setSortingEnabled(True)

        self.preview_widget = LigandPreviewWidget(lig_splitter, canvas_width=220, canvas_height=160)
        lig_splitter.addWidget(self.ligand_table)
        lig_splitter.addWidget(self.preview_widget)
        lig_splitter.setStretchFactor(0, 4)
        lig_splitter.setStretchFactor(1, 1)
        lig_layout.addWidget(lig_splitter, 1)

        root.addWidget(lig_box, 1)

        # Signals
        self.browse_loc_btn.clicked.connect(self._choose_location)
        self.create_proj_btn.clicked.connect(self._create_project)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.para_btn.clicked.connect(self._choose_para_file)
        self.target_btn.clicked.connect(lambda: self._load_receptor(is_offtarget=False))
        self.target_fetch_btn.clicked.connect(lambda: self._fetch_receptor_pdb(is_offtarget=False))
        self.target_pdb_edit.returnPressed.connect(lambda: self._fetch_receptor_pdb(is_offtarget=False))
        self.offtarget_btn.clicked.connect(lambda: self._load_receptor(is_offtarget=True))
        self.offtarget_fetch_btn.clicked.connect(lambda: self._fetch_receptor_pdb(is_offtarget=True))
        self.offtarget_pdb_edit.returnPressed.connect(lambda: self._fetch_receptor_pdb(is_offtarget=True))
        self.add_files_btn.clicked.connect(self._add_ligand_files)
        self.add_dir_btn.clicked.connect(self._add_ligand_folder)
        self.redock_btn.clicked.connect(self._extract_cocrystal_for_redock)
        self.filter_btn.clicked.connect(self._apply_filter_dialog)
        self.remove_btn.clicked.connect(self._remove_selected_ligands)
        self.clear_btn.clicked.connect(self._clear_ligands)
        self.prepare_btn.clicked.connect(self.prepare_requested.emit)
        self.ligand_table.itemChanged.connect(self._on_table_item_changed)
        self.ligand_table.itemSelectionChanged.connect(self._update_selected_preview)
        self.apply_theme("light")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.target_fetch_btn.setIcon(svg_icon("download", color=p["primary"], size=14, theme=self._theme))
        self.offtarget_fetch_btn.setIcon(svg_icon("download", color=p["primary"], size=14, theme=self._theme))
        self.add_files_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.prepare_btn.setIcon(svg_icon("flask", color=p["primary_text"], size=15, theme=self._theme))
        self.preview_widget.set_theme(self._theme)
        self.refresh_ligand_table()

    def _update_selected_preview(self) -> None:
        if self.project is None:
            self.preview_widget.clear()
            return
        rows = self.ligand_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.ligand_table.item(rows[0].row(), 0)
        lig_id = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        lig = self.project.get_ligand(lig_id) if isinstance(lig_id, str) else None
        self.preview_widget.set_ligand(lig)

    def set_preparing(self, running: bool) -> None:
        self.prepare_btn.setEnabled(not running)
        self.prepare_btn.setText("Preparing..." if running else "Prepare Receptors && Ligands")

    def reset(self) -> None:
        """Clear loaded project, receptors, and ligand library for a fresh docking run."""
        self.project = None
        self.project_name_edit.setText("Project_Docking")
        self.target_edit.clear()
        self.target_pdb_edit.clear()
        self.offtarget_edit.clear()
        self.offtarget_pdb_edit.clear()
        self.para_edit.clear()
        self.metal_charges_edit.clear()
        self.keep_metals_cb.setChecked(False)
        self.ph_spin.setValue(7.4)
        idx = self.mode_combo.findData(DockingMode.SIMPLE)
        if idx < 0:
            idx = self.mode_combo.findData(DockingMode.SIMPLE.value)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.set_preparing(False)
        self.preview_widget.clear()
        self.refresh_ligand_table()

    def set_program(self, program: DockingProgram) -> None:
        self._program = program
        if self.project is not None:
            self.project.program = program

    def _current_mode(self) -> DockingMode:
        raw = self.mode_combo.currentData()
        return raw if isinstance(raw, DockingMode) else DockingMode(str(raw))

    def set_project(self, project: Project) -> None:
        self.project = project
        self.project_name_edit.setText(project.name)
        self.location_edit.setText(str(project.location))
        self.ph_spin.setValue(project.ph)
        idx = self.mode_combo.findData(project.mode)
        if idx < 0:
            idx = self.mode_combo.findData(project.mode.value)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.target_edit.setText(str(project.target.source_path) if project.target else "")
        self.offtarget_edit.setText(str(project.offtarget.source_path) if project.offtarget else "")
        self.refresh_ligand_table()

    def _on_mode_changed(self) -> None:
        mode = self._current_mode()
        is_od = mode == DockingMode.OFF_TARGET
        self.offtarget_label.setVisible(is_od)
        self.offtarget_row_widget.setVisible(is_od)
        if self.project is not None:
            self.project.mode = mode

    def _choose_location(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Parent Directory", self.location_edit.text())
        if folder:
            self.location_edit.setText(folder)

    def _create_project(self) -> None:
        name = self.project_name_edit.text().strip() or "Project_Docking"
        loc = Path(self.location_edit.text().strip() or str(Path.home()))
        mode = self._current_mode()
        proj = Project(
            name=name,
            location=loc,
            program=self._program,
            mode=mode,
            ph=self.ph_spin.value(),
        )
        if proj.work_dir.exists():
            reply = QMessageBox.question(
                self,
                "Existing Directory",
                f"'{proj.work_dir}' already exists. Rename existing folder with timestamp and create new?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        create_project_dirs(proj, rename_existing=True)
        self.project = proj
        self.log_message.emit("success", f"Created project directory: {proj.work_dir}")
        self.project_created.emit(proj)

    def _ensure_project(self) -> Project | None:
        if self.project is None:
            QMessageBox.warning(self, "Project Required", "Please create or load a project first.")
            return None
        self.project.ph = self.ph_spin.value()
        self.project.mode = self._current_mode()
        return self.project

    def _choose_para_file(self) -> None:
        proj = self._ensure_project()
        if proj is None:
            return
        path_str, _ = QFileDialog.getOpenFileName(self, "Select AD4 Parameter File", "", "DAT Files (*.dat)")
        if path_str:
            proj.para_file = Path(path_str)
            self.para_edit.setText(path_str)

    def _parse_custom_metal_charges(self) -> dict[str, float]:
        charges: dict[str, float] = {}
        raw = self.metal_charges_edit.text().strip()
        if not raw:
            return charges
        for token in raw.split(","):
            if ":" in token:
                elem, val = token.split(":", 1)
                try:
                    charges[elem.strip().upper()] = float(val.strip())
                except ValueError:
                    pass
        return charges

    def _set_receptor_from_path(
        self,
        proj: Project,
        src: Path,
        is_offtarget: bool,
        source_label: str = "Loaded",
    ) -> None:
        rec = Receptor(
            name=src.stem.replace(" ", "_"),
            source_path=src,
            keep_metals=self.keep_metals_cb.isChecked(),
            custom_metal_charges=self._parse_custom_metal_charges(),
            needs_preparation=(src.suffix.lower() != ".pdbqt"),
        )
        if is_offtarget:
            proj.offtarget = rec
            self.offtarget_edit.setText(str(src))
            self.log_message.emit("info", f"{source_label} Off-Target receptor: {src.name}")
        else:
            proj.target = rec
            self.target_edit.setText(str(src))
            self.log_message.emit("info", f"{source_label} Target receptor: {src.name}")

    def _load_receptor(self, is_offtarget: bool) -> None:
        proj = self._ensure_project()
        if proj is None:
            return
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Off-Target Receptor" if is_offtarget else "Select Target Receptor",
            "",
            "Protein Structures (*.pdb *.ent *.pdbqt)",
        )
        if not path_str:
            return
        self._set_receptor_from_path(proj, Path(path_str), is_offtarget=is_offtarget, source_label="Loaded")

    def _fetch_receptor_pdb(self, is_offtarget: bool) -> None:
        proj = self._ensure_project()
        if proj is None:
            return
        code_edit = self.offtarget_pdb_edit if is_offtarget else self.target_pdb_edit
        fetch_btn = self.offtarget_fetch_btn if is_offtarget else self.target_fetch_btn
        raw_code = code_edit.text().strip()
        try:
            code = normalize_pdb_code(raw_code)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid PDB ID", str(exc))
            return

        code_edit.setText(code)
        fetch_btn.setEnabled(False)
        fetch_btn.setText("Fetching...")
        label = "Off-Target" if is_offtarget else "Target"
        self.log_message.emit("info", f"Downloading {label} receptor '{code}' from RCSB PDB...")

        worker = FunctionWorker(f"fetch_pdb:{code}", fetch_pdb_from_rcsb, code, proj.receptors_dir)
        self._active_workers.append(worker)

        def _cleanup() -> None:
            fetch_btn.setEnabled(True)
            fetch_btn.setText("Fetch PDB")
            if worker in self._active_workers:
                self._active_workers.remove(worker)

        def _on_done(pdb_path: Path) -> None:
            _cleanup()
            self._set_receptor_from_path(
                proj,
                Path(pdb_path),
                is_offtarget=is_offtarget,
                source_label=f"Fetched ({code})",
            )

        def _on_err(err_msg: str) -> None:
            _cleanup()
            first_line = err_msg.strip().splitlines()[0] if err_msg.strip() else "Download failed"
            self.log_message.emit("error", f"Failed to fetch PDB '{code}': {first_line}")
            QMessageBox.warning(self, "PDB Fetch Failed", f"Could not fetch '{code}' from RCSB PDB:\n{first_line}")

        worker.signals.finished.connect(_on_done)
        worker.signals.error.connect(_on_err)
        QThreadPool.globalInstance().start(worker)

    def _add_ligand_files(self) -> None:
        proj = self._ensure_project()
        if proj is None:
            return
        exts = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_LIGAND_FORMATS))
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Ligand File(s) or Libraries",
            "",
            f"Ligand Files ({exts});;All Files (*)",
        )
        if paths:
            self._ingest_paths([Path(p) for p in paths])

    def _add_ligand_folder(self) -> None:
        proj = self._ensure_project()
        if proj is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Ligand Folder")
        if folder:
            self._ingest_paths([Path(folder)])

    def _extract_cocrystal_for_redock(self) -> None:
        proj = self._ensure_project()
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "Missing Target", "Load a Target receptor PDB containing a co-crystallized ligand first.")
            return
        rec_src = proj.target.source_path
        if not rec_src.is_file():
            QMessageBox.warning(self, "Receptor Not Found", f"Target file does not exist: {rec_src}")
            return
        info = StructureInfo(rec_src)
        options = [f"{ch}:{res[:3].strip()}:{res[3:].strip()}" for ch, res in info.het_residues]
        if not options:
            QMessageBox.information(
                self,
                "No Co-Crystallized Ligand",
                f"No non-water/non-metal HETATM ligand residues were found in {rec_src.name}.",
            )
            return

        if len(options) == 1:
            selected = options[0]
        else:
            selected, ok = QInputDialog.getItem(
                self,
                "Select Co-Crystallized Ligand",
                "Choose the co-crystallized HETATM ligand to extract and redock:",
                options,
                0,
                False,
            )
            if not ok or not selected:
                return

        safe_tag = selected.replace(":", "_")
        out_pdb = proj.receptors_dir / f"{proj.target.name}_cocrystal_{safe_tag}.pdb"
        info.extract_het_ligand(selected, out_pdb)
        proj.reference_ligand = out_pdb
        self._ingest_paths([out_pdb])
        self.log_message.emit(
            "success",
            f"Extracted co-crystallized ligand '{selected}' -> {out_pdb} (set as redocking RMSD reference).",
        )

    def _ingest_paths(self, paths: list[Path]) -> None:
        assert self.project is not None
        receptor_paths: set[Path] = set()
        for rec in (self.project.target, self.project.offtarget):
            if rec is None:
                continue
            for rp in (rec.source_path, rec.prepared_pdb, rec.prepared_pdbqt):
                if rp is not None:
                    receptor_paths.add(Path(rp).expanduser().resolve(strict=False))

        rejected: list[tuple[Path, str]] = []
        filtered_paths: list[Path] = []
        for p in paths:
            resolved = Path(p).expanduser().resolve(strict=False)
            if p.is_file() and resolved in receptor_paths:
                rejected.append((p, f"{p.name}: matches the currently loaded Target/Off-Target receptor."))
            else:
                filtered_paths.append(p)

        start_idx = len(self.project.ligands) + 1
        new_items = (
            ingest_ligands(
                filtered_paths,
                self.project.ligands_dir,
                start_index=start_idx,
                validate_ligands=True,
                rejected=rejected,
            )
            if filtered_paths
            else []
        )
        for item in new_items:
            self.project.add_ligand(item)
        if len(self.project.ligands) > 1 and self.project.mode == DockingMode.SIMPLE:
            idx = self.mode_combo.findData(DockingMode.BATCH)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
        self.refresh_ligand_table()
        if new_items:
            self.log_message.emit("info", f"Ingested {len(new_items)} ligand(s) (total: {len(self.project.ligands)}).")
        if rejected:
            for _, reason in rejected:
                self.log_message.emit("warning", f"Skipped non-ligand file: {reason}")
            preview = "\n".join(f"• {reason}" for _, reason in rejected[:10])
            if len(rejected) > 10:
                preview += f"\n• ...and {len(rejected) - 10} more."
            QMessageBox.warning(
                self,
                "Protein / Non-Ligand File Skipped",
                f"Skipped {len(rejected)} file(s) that are not valid small-molecule ligands:\n\n"
                f"{preview}\n\n"
                "Please load protein receptors under '2. Protein Receptor(s)' instead.",
            )

    def refresh_ligand_table(self) -> None:
        self.ligand_table.blockSignals(True)
        was_sorting = self.ligand_table.isSortingEnabled()
        self.ligand_table.setSortingEnabled(False)
        try:
            ligands = self.project.ligands if self.project else []
            self.ligand_table.setRowCount(len(ligands))
            for row, lig in enumerate(ligands):
                is_checked = lig.status != LigandStatus.SKIPPED
                use_item = SortableTableWidgetItem("", sort_value=1 if is_checked else 0)
                use_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                use_item.setCheckState(
                    Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked
                )
                use_item.setData(Qt.ItemDataRole.UserRole, lig.id)
                self.ligand_table.setItem(row, 0, use_item)

                d = lig.descriptors
                cells: list[tuple[str, object]] = [
                    (lig.id, lig.id),
                    (lig.name, lig.name),
                    (lig.format, lig.format),
                    (str(d.heavy_atoms) if d.heavy_atoms else "-", d.heavy_atoms if d.heavy_atoms else None),
                    (
                        f"{d.radius_of_gyration:.2f}" if d.radius_of_gyration else "-",
                        d.radius_of_gyration if d.radius_of_gyration else None,
                    ),
                    (f"{d.mw:.1f}" if d.mw is not None else "-", d.mw),
                    (f"{d.logp:.2f}" if d.logp is not None else "-", d.logp),
                    (lig.status.value, lig.status.value),
                ]
                p = get_palette(self._theme)
                for col, (text, sort_val) in enumerate(cells, start=1):
                    cell = SortableTableWidgetItem(text, sort_value=sort_val)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == 8:
                        if lig.status in {LigandStatus.READY, LigandStatus.COMPLETED}:
                            cell.setForeground(QColor(p["success"]))
                        elif lig.status == LigandStatus.FAILED:
                            cell.setForeground(QColor(p["danger"]))
                        elif lig.status == LigandStatus.SKIPPED:
                            cell.setForeground(QColor(p["warning"]))
                        elif lig.status in {LigandStatus.PREPARING, LigandStatus.DOCKING}:
                            cell.setForeground(QColor(p["primary"]))
                    self.ligand_table.setItem(row, col, cell)
        finally:
            self.ligand_table.setSortingEnabled(was_sorting)
            self.ligand_table.blockSignals(False)
        if not ligands:
            self.preview_widget.clear()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0 or self.project is None:
            return
        lig_id = item.data(Qt.ItemDataRole.UserRole)
        lig = self.project.get_ligand(lig_id)
        if lig is None:
            return
        if item.checkState() == Qt.CheckState.Unchecked:
            lig.status = LigandStatus.SKIPPED
        elif lig.status == LigandStatus.SKIPPED:
            lig.status = LigandStatus.READY if lig.prepared_pdbqt else LigandStatus.PENDING
        self.refresh_ligand_table()

    def _apply_filter_dialog(self) -> None:
        if self.project is None or not self.project.ligands:
            return
        dlg = _FilterDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        criteria = dlg.criteria()
        skipped = 0
        for lig in self.project.ligands:
            pains = has_pains_alert(lig.source_path, lig.smiles) if criteria.exclude_pains else False
            passed, reasons = evaluate_filter(lig.descriptors, criteria, pains_match=pains)
            if not passed:
                lig.status = LigandStatus.SKIPPED
                lig.error = "; ".join(reasons)
                skipped += 1
        self.refresh_ligand_table()
        self.log_message.emit("info", f"Filter applied: {skipped} ligand(s) marked skipped.")

    def _remove_selected_ligands(self) -> None:
        if self.project is None:
            return
        selected_ids: set[str] = set()
        for idx in self.ligand_table.selectionModel().selectedRows():
            cell = self.ligand_table.item(idx.row(), 0)
            lig_id = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
            if isinstance(lig_id, str):
                selected_ids.add(lig_id)
        if selected_ids:
            self.project.ligands = [lig for lig in self.project.ligands if lig.id not in selected_ids]
        self.refresh_ligand_table()

    def _clear_ligands(self) -> None:
        if self.project is None:
            return
        self.project.ligands.clear()
        self.refresh_ligand_table()
