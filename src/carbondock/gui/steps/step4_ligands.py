"""Step 4 — Multi-format ligand ingestion, embedded Paste SMILES drawer, MedChem filters & 2D preview."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.filters import (
    annotate_tanimoto_vs_reference,
    compute_descriptors,
    evaluate_filter,
    has_brenk_alert,
    has_pains_alert,
)
from carbondock.chemistry.ligand_prep import (
    SUPPORTED_LIGAND_FORMATS,
    ingest_ligands,
    ingest_pasted_smiles,
    parse_pasted_smiles,
)
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import BoxMode, DockingMode, LigandItem, LigandStatus, Project
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.viewers.molecule_2d_preview import LigandPreviewWidget
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.steps.medchem_filter_dialog import _MedChemFilterDialog
from carbondock.gui.shell.table_utils import SortableTableWidgetItem
from carbondock.gui.theme import get_palette, normalize_theme, repolish

__all__ = ["LigandsStepWidget", "_MedChemFilterDialog"]


class LigandsStepWidget(QWidget):
    """Step 4: Multi-format ligand ingestion, embedded Paste SMILES drawer, MedChem descriptors & 2D preview."""

    ligands_changed = Signal()
    ligand_selected = Signal(str)  # ligand_id
    reference_ligand_set = Signal(object)  # Path
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step4_ligands")
        self._config = config
        self._project: Project | None = None
        self._theme = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 12)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        t_col = QVBoxLayout()
        title = QLabel("4. Ligands & Medicinal Chemistry Screening", self)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Add SDF/MOL2/SMI/CSV/PDB files, paste SMILES directly, inspect QED/Fsp3/PAINS/Brenk/chiral warnings, and preview 2D structures.",
            self,
        )
        subtitle.setProperty("role", "muted")
        t_col.addWidget(title)
        t_col.addWidget(subtitle)
        hdr.addLayout(t_col, 1)
        self.count_pill = QLabel("0 ligands", self)
        self.count_pill.setProperty("pill", "neutral")
        hdr.addWidget(self.count_pill)
        root.addLayout(hdr)

        # Toolbar
        toolbar = QHBoxLayout()
        self.add_files_btn = QPushButton("Add Files...", self)
        self.add_files_btn.setObjectName("step4_btn_add_files")
        self.add_dir_btn = QPushButton("Add Folder...", self)
        self.add_dir_btn.setObjectName("step4_btn_add_dir")
        self.paste_smiles_btn = QPushButton("Paste SMILES", self)
        self.paste_smiles_btn.setObjectName("step4_btn_paste_smiles")
        self.paste_smiles_btn.setCheckable(True)
        self.paste_smiles_btn.setProperty("variant", "primary")
        self.redock_btn = QPushButton("Redock Co-Crystal...", self)
        self.redock_btn.setObjectName("step4_btn_redock")
        self.redock_btn.setToolTip(
            "Extract a co-crystallized ligand from the Target PDB, set as redocking reference, "
            "and add it to this ligand library"
        )
        self.filter_btn = QPushButton("MedChem Filter...", self)
        self.filter_btn.setObjectName("step4_btn_filter")
        self.rename_btn = QPushButton("Rename...", self)
        self.rename_btn.setObjectName("step4_btn_rename")
        self.rename_btn.setToolTip("Rename the selected ligand so charts, tables, and exports use a clean name")
        self.remove_btn = QPushButton("Remove Selected", self)
        self.remove_btn.setObjectName("step4_btn_remove")
        self.clear_btn = QPushButton("Clear", self)
        self.clear_btn.setObjectName("step4_btn_clear")
        toolbar.addWidget(self.add_files_btn)
        toolbar.addWidget(self.add_dir_btn)
        toolbar.addWidget(self.paste_smiles_btn)
        toolbar.addWidget(self.redock_btn)
        toolbar.addWidget(self.filter_btn)
        toolbar.addWidget(self.rename_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(self.remove_btn)
        toolbar.addWidget(self.clear_btn)
        root.addLayout(toolbar)

        # Embedded Paste SMILES Drawer (collapsible)
        self.smiles_drawer = QFrame(self)
        self.smiles_drawer.setProperty("smiles_drawer", True)
        self.smiles_drawer.hide()
        sd_lay = QHBoxLayout(self.smiles_drawer)
        sd_lay.setContentsMargins(12, 10, 12, 10)
        sd_lay.setSpacing(12)

        sd_left = QVBoxLayout()
        sd_hdr = QHBoxLayout()
        sd_title = QLabel("Paste SMILES  (SMILES [name], CSV/TSV or whitespace tolerated)", self.smiles_drawer)
        sd_title.setProperty("role", "section_title")
        self.smiles_status_lbl = QLabel("0 valid • 0 invalid • 0 dup", self.smiles_drawer)
        self.smiles_status_lbl.setProperty("pill", "neutral")
        sd_hdr.addWidget(sd_title, 1)
        sd_hdr.addWidget(self.smiles_status_lbl)
        sd_left.addLayout(sd_hdr)

        self.smiles_text = QTextEdit(self.smiles_drawer)
        self.smiles_text.setObjectName("step4_smiles_text")
        self.smiles_text.setPlaceholderText(
            "Examples:\n"
            "CC(=O)Oc1ccccc1C(=O)O aspirin\n"
            "Cn1cnc2n(C)c(=O)n(C)c(=O)c12,caffeine\n"
            "CC(O)C(=O)O\tlactic_acid"
        )
        self.smiles_text.setMinimumHeight(96)
        self.smiles_text.setMaximumHeight(140)
        self.smiles_text.setProperty("mono", True)
        sd_left.addWidget(self.smiles_text)

        sd_opts = QHBoxLayout()
        self.dedup_cb = QCheckBox("Canonical SMILES deduplication", self.smiles_drawer)
        self.dedup_cb.setObjectName("step4_chk_dedup")
        self.dedup_cb.setChecked(True)
        self.enum_stereo_cb = QCheckBox("Auto-enumerate up to 4 stereoisomers (off by default)", self.smiles_drawer)
        self.enum_stereo_cb.setObjectName("step4_chk_enum_stereo")
        self.enum_stereo_cb.setChecked(self._config.protonation.enumerate_undefined_stereo)
        self.add_smiles_btn = QPushButton("Add Valid SMILES", self.smiles_drawer)
        self.add_smiles_btn.setObjectName("step4_btn_add_smiles")
        self.add_smiles_btn.setProperty("variant", "primary")
        self.clear_smiles_btn = QPushButton("Clear", self.smiles_drawer)
        self.clear_smiles_btn.setObjectName("step4_btn_clear_smiles")
        sd_opts.addWidget(self.dedup_cb)
        sd_opts.addWidget(self.enum_stereo_cb)
        sd_opts.addStretch(1)
        sd_opts.addWidget(self.clear_smiles_btn)
        sd_opts.addWidget(self.add_smiles_btn)
        sd_left.addLayout(sd_opts)
        sd_lay.addLayout(sd_left, 3)

        self.smiles_preview = LigandPreviewWidget(self.smiles_drawer, canvas_width=190, canvas_height=120)
        sd_lay.addWidget(self.smiles_preview, 1)
        root.addWidget(self.smiles_drawer)

        # Table + 2D Kekule preview
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.ligand_table = QTableWidget(0, 13, splitter)
        self.ligand_table.setObjectName("step4_table_ligands")
        self.ligand_table.setHorizontalHeaderLabels(
            ["Use", "ID", "Name", "Fmt", "HA", "MW", "LogP", "QED", "Fsp3", "Alerts", "Chiral ?", "Tc (Ref)", "Status"]
        )
        hdr_v = self.ligand_table.horizontalHeader()
        for col in range(13):
            hdr_v.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        self.ligand_table.setColumnWidth(0, 42)
        self.ligand_table.setColumnWidth(1, 76)
        self.ligand_table.setColumnWidth(2, 145)
        self.ligand_table.setColumnWidth(3, 52)
        for col in (4, 5, 6, 7, 8, 10, 11):
            self.ligand_table.setColumnWidth(col, 66)
        self.ligand_table.setColumnWidth(9, 86)
        self.ligand_table.setColumnWidth(12, 86)
        hdr_v.setStretchLastSection(True)
        self.ligand_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ligand_table.setAlternatingRowColors(True)
        self.ligand_table.verticalHeader().setVisible(False)
        self.ligand_table.setSortingEnabled(True)

        self.preview_widget = LigandPreviewWidget(splitter, canvas_width=230, canvas_height=175)
        splitter.addWidget(self.ligand_table)
        splitter.addWidget(self.preview_widget)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

        # Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 4 Settings — Standardization && Stereochemistry", self)
        sf = QFormLayout()
        self.strip_salts_cb = QCheckBox("Strip salts && counterions (keep largest fragment)", self.settings_panel.body_widget)
        self.strip_salts_cb.setObjectName("step4_chk_strip_salts")
        self.tautomers_cb = QCheckBox("Canonicalize tautomers (RDKit)", self.settings_panel.body_widget)
        self.tautomers_cb.setObjectName("step4_chk_tautomers")
        self.protonate_cb = QCheckBox("Enable pH-based protonation", self.settings_panel.body_widget)
        self.protonate_cb.setObjectName("step4_chk_protonate")
        self.prot_backend_combo = QComboBox(self.settings_panel.body_widget)
        self.prot_backend_combo.setObjectName("step4_prot_backend_combo")
        self.prot_backend_combo.addItems(["auto", "dimorphite_dl", "obabel"])
        self.max_stereo_spin = QSpinBox(self.settings_panel.body_widget)
        self.max_stereo_spin.setObjectName("step4_max_stereo_spin")
        self.max_stereo_spin.setRange(1, 16)
        sf.addRow(self.strip_salts_cb)
        sf.addRow(self.tautomers_cb)
        sf.addRow(self.protonate_cb)
        sf.addRow("Protonation Backend:", self.prot_backend_combo)
        sf.addRow("Max Stereoisomers (when enabled):", self.max_stereo_spin)
        self.settings_panel.body_layout.addLayout(sf)
        root.addWidget(self.settings_panel)

        # Signals
        self.add_files_btn.clicked.connect(self._add_files)
        self.add_dir_btn.clicked.connect(self._add_folder)
        self.paste_smiles_btn.toggled.connect(self.smiles_drawer.setVisible)
        self.redock_btn.clicked.connect(self._extract_cocrystal_for_redock)
        self.smiles_text.textChanged.connect(self._validate_smiles_live)
        self.smiles_text.cursorPositionChanged.connect(self._preview_cursor_smiles)
        self.dedup_cb.toggled.connect(self._validate_smiles_live)
        self.add_smiles_btn.clicked.connect(self._commit_pasted_smiles)
        self.clear_smiles_btn.clicked.connect(self.smiles_text.clear)
        self.filter_btn.clicked.connect(self._apply_filter_dialog)
        self.rename_btn.clicked.connect(self._rename_selected_ligand)
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn.clicked.connect(self._clear_all)
        self.ligand_table.itemChanged.connect(self._on_table_item_changed)
        self.ligand_table.itemSelectionChanged.connect(self._update_preview)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self.apply_theme("light")

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.strip_salts_cb.setChecked(cfg.protonation.strip_salts)
        self.tautomers_cb.setChecked(cfg.protonation.standardize_tautomers)
        self.protonate_cb.setChecked(cfg.protonation.enabled)
        if self.prot_backend_combo.findText(cfg.protonation.program) >= 0:
            self.prot_backend_combo.setCurrentText(cfg.protonation.program)
        else:
            self.prot_backend_combo.setCurrentText("auto")
        self.enum_stereo_cb.setChecked(cfg.protonation.enumerate_undefined_stereo)
        self.max_stereo_spin.setValue(cfg.protonation.max_stereoisomers)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.add_files_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.add_dir_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.redock_btn.setIcon(svg_icon("target", color=p["primary"], size=14, theme=self._theme))
        self.filter_btn.setIcon(svg_icon("sliders", color=p["text"], size=14, theme=self._theme))
        self.preview_widget.set_theme(self._theme)
        self.smiles_preview.set_theme(self._theme)
        self.settings_panel.apply_theme(self._theme)
        self.refresh_ligand_table()

    def set_project(self, project: Project | None) -> None:
        self._project = project
        self.refresh_ligand_table()

    def set_smiles_drawer_open(self, opened: bool) -> None:
        self.paste_smiles_btn.setChecked(opened)
        self.smiles_drawer.setVisible(opened)

    def set_inline_preview_visible(self, visible: bool) -> None:
        """Hide inline 2D preview when RightMolecularInspector owns 2D rendering."""
        self.preview_widget.setVisible(bool(visible))

    def _existing_canonical_smiles(self) -> set[str]:
        if self._project is None:
            return set()
        return {lig.smiles for lig in self._project.ligands if lig.smiles}

    def _validate_smiles_live(self) -> None:
        raw = self.smiles_text.toPlainText()
        if not raw.strip():
            self.smiles_status_lbl.setText("0 valid • 0 invalid • 0 dup")
            self.smiles_status_lbl.setProperty("pill", "neutral")
            repolish(self.smiles_status_lbl)
            self.smiles_preview.clear("Type or paste SMILES to preview.")
            return
        entries = parse_pasted_smiles(
            raw,
            deduplicate=self.dedup_cb.isChecked(),
            existing_canonical_smiles=self._existing_canonical_smiles(),
        )
        n_valid = sum(1 for e in entries if e.valid and e.duplicate_of is None)
        n_dup = sum(1 for e in entries if e.valid and e.duplicate_of is not None)
        n_inv = sum(1 for e in entries if not e.valid)
        n_chiral = sum(1 for e in entries if e.valid and e.duplicate_of is None and e.unspecified_chiral_centers > 0)
        parts = [f"{n_valid} valid", f"{n_inv} invalid", f"{n_dup} dup"]
        if n_chiral:
            parts.append(f"{n_chiral} chiral?")
        self.smiles_status_lbl.setText(" • ".join(parts))
        self.smiles_status_lbl.setProperty("pill", "warn" if (n_inv > 0 or n_chiral > 0) else ("ok" if n_valid > 0 else "neutral"))
        repolish(self.smiles_status_lbl)
        self._preview_cursor_smiles()

    def _preview_cursor_smiles(self) -> None:
        block = self.smiles_text.textCursor().block().text().strip()
        if not block or block.startswith("#"):
            return
        entries = parse_pasted_smiles(block, deduplicate=False)
        if not entries or not entries[0].valid:
            self.smiles_preview.clear("Invalid SMILES on active line.")
            return
        entry = entries[0]
        dummy = LigandItem(
            id="preview",
            name=entry.name,
            source_path=Path("preview.smi"),
            format="smi",
            smiles=entry.canonical_smiles or entry.smiles,
        )
        self.smiles_preview.set_ligand(dummy)

    def _commit_pasted_smiles(self) -> None:
        if self._project is None:
            QMessageBox.warning(self, "Project Required", "Create or open a project in Step 1 first.")
            return
        text = self.smiles_text.toPlainText().strip()
        if not text:
            return
        start_idx = len(self._project.ligands) + 1
        items, parsed = ingest_pasted_smiles(
            text,
            self._project.ligands_dir,
            deduplicate=self.dedup_cb.isChecked(),
            start_index=start_idx,
            enumerate_stereoisomers=self.enum_stereo_cb.isChecked(),
            max_stereoisomers=self.max_stereo_spin.value(),
            existing_canonical_smiles=self._existing_canonical_smiles(),
            reference_path=self._project.reference_ligand,
        )
        for item in items:
            self._project.add_ligand(item)
        if len(self._project.ligands) > 1 and self._project.mode == DockingMode.SIMPLE:
            self._project.mode = DockingMode.BATCH
        n_inv = sum(1 for e in parsed if not e.valid)
        n_dup = sum(1 for e in parsed if e.valid and e.duplicate_of is not None)
        n_chiral = sum(1 for i in items if i.descriptors.unspecified_chiral_centers > 0)
        msg = f"Added {len(items)} SMILES ligand(s)"
        if n_dup:
            msg += f", skipped {n_dup} duplicate(s)"
        if n_inv:
            msg += f", skipped {n_inv} invalid line(s)"
        if n_chiral and not self.enum_stereo_cb.isChecked():
            msg += f" — Warning: {n_chiral} have undefined chiral center(s)"
        self.log_message.emit("warning" if (n_inv or n_chiral) else "success", msg)
        self.refresh_ligand_table()
        self.ligands_changed.emit()

    def _extract_cocrystal_for_redock(self) -> None:
        if self._project is None or self._project.target is None:
            QMessageBox.warning(
                self,
                "Missing Target",
                "Load a Target receptor PDB containing a co-crystallized ligand in Step 3 first.",
            )
            return
        rec_src = Path(self._project.target.source_path)
        if not rec_src.is_file():
            QMessageBox.warning(self, "Receptor Not Found", f"Target file does not exist: {rec_src}")
            return
        info = StructureInfo.from_cache(rec_src)
        chain_filter = (self._project.target.selected_chains or None) if self._project.target else None
        het_ligs = info.classify_hetatms(chain_filter)["ligands"]
        if not het_ligs and chain_filter:
            het_ligs = info.classify_hetatms()["ligands"]
        if not het_ligs:
            QMessageBox.information(
                self,
                "No Co-Crystallized Ligand",
                f"No non-water/non-cofactor HETATM ligand residues were found in {rec_src.name}.",
            )
            return

        labels = [f"{h.selection}  ({h.atom_count} heavy atoms)" for h in het_ligs]
        label_to_sel = {lbl: h.selection for lbl, h in zip(labels, het_ligs)}
        preferred_sel = self._project.reference_ligand_selection or (
            self._project.target_box.selection if self._project.target_box.mode == BoxMode.HETERO else ""
        )
        default_idx = 0
        for idx, h in enumerate(het_ligs):
            if preferred_sel and h.selection == preferred_sel:
                default_idx = idx
                break

        if len(het_ligs) == 1:
            selected = het_ligs[0].selection
        else:
            chosen_lbl, ok = QInputDialog.getItem(
                self,
                "Select Co-Crystallized Ligand",
                "Choose the co-crystallized ligand to extract and redock:",
                labels,
                default_idx,
                False,
            )
            if not ok or not chosen_lbl:
                return
            selected = label_to_sel[chosen_lbl]

        safe_tag = selected.replace(":", "_")
        out_pdb = self._project.receptors_dir / f"{self._project.target.name}_cocrystal_{safe_tag}.pdb"
        info.extract_het_ligand(selected, out_pdb)
        self._project.reference_ligand = out_pdb
        self._project.reference_ligand_selection = selected
        self._project.target.water_reference_selection = selected
        self.add_reference_ligand_if_missing(out_pdb)
        annotate_tanimoto_vs_reference(self._project.ligands, out_pdb)
        self.refresh_ligand_table()
        self.log_message.emit(
            "success",
            f"Extracted co-crystal ligand '{selected}' -> {out_pdb.name} (set as reference & added to Step 4 Ligands).",
        )
        self.reference_ligand_set.emit(out_pdb)
        self.ligands_changed.emit()

    def add_reference_ligand_if_missing(self, ref_path: Path) -> bool:
        """Ingest ref_path into project.ligands if no matching ligand is already present."""
        if self._project is None or not Path(ref_path).is_file():
            return False
        resolved_ref = Path(ref_path).expanduser().resolve(strict=False)
        ref_stem = resolved_ref.stem
        for existing in self._project.ligands:
            try:
                if Path(existing.source_path).expanduser().resolve(strict=False) == resolved_ref:
                    return False
            except Exception:
                pass
            if existing.name == ref_stem:
                return False
        self.ingest_paths([resolved_ref])
        return True

    def _add_files(self) -> None:
        if self._project is None:
            QMessageBox.warning(self, "Project Required", "Create or open a project in Step 1 first.")
            return
        exts = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_LIGAND_FORMATS))
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Ligand File(s) or Libraries",
            "",
            f"Ligand Files ({exts});;All Files (*)",
        )
        if paths:
            self.ingest_paths([Path(p) for p in paths])

    def _add_folder(self) -> None:
        if self._project is None:
            QMessageBox.warning(self, "Project Required", "Create or open a project in Step 1 first.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Ligand Folder")
        if folder:
            self.ingest_paths([Path(folder)])

    def ingest_paths(self, paths: list[Path]) -> None:
        if self._project is None:
            return
        receptor_paths: set[Path] = set()
        for rec in (self._project.target, self._project.offtarget):
            if rec is None:
                continue
            for rp in (rec.source_path, rec.prepared_pdb, rec.prepared_pdbqt):
                if rp is not None:
                    receptor_paths.add(Path(rp).expanduser().resolve(strict=False))
        rejected: list[tuple[Path, str]] = []
        filtered: list[Path] = []
        for p in paths:
            if p.is_file() and p.expanduser().resolve(strict=False) in receptor_paths:
                rejected.append((p, f"{p.name}: matches the currently loaded Target/Off-Target receptor."))
            else:
                filtered.append(p)

        start_idx = len(self._project.ligands) + 1
        new_items = (
            ingest_ligands(
                filtered,
                self._project.ligands_dir,
                start_index=start_idx,
                validate_ligands=True,
                rejected=rejected,
            )
            if filtered
            else []
        )
        for item in new_items:
            if item.descriptors.mw is None:
                item.descriptors = compute_descriptors(
                    ligand_path=item.source_path,
                    smiles=item.smiles,
                    reference_path=self._project.reference_ligand,
                )
            self._project.add_ligand(item)

        if self._project.reference_ligand is not None:
            annotate_tanimoto_vs_reference(new_items, self._project.reference_ligand)
        if len(self._project.ligands) > 1 and self._project.mode == DockingMode.SIMPLE:
            self._project.mode = DockingMode.BATCH
        self.refresh_ligand_table()
        if new_items:
            self.log_message.emit("info", f"Ingested {len(new_items)} ligand(s) (total: {len(self._project.ligands)}).")
            self.ligands_changed.emit()
        if rejected:
            for _, reason in rejected:
                self.log_message.emit("warning", f"Skipped non-ligand file: {reason}")
            preview = "\n".join(f"• {reason}" for _, reason in rejected[:10])
            QMessageBox.warning(
                self,
                "Protein / Non-Ligand File Skipped",
                f"Skipped {len(rejected)} file(s) that are not valid small-molecule ligands:\n\n{preview}",
            )

    def refresh_ligand_table(self) -> None:
        self.ligand_table.blockSignals(True)
        was_sorting = self.ligand_table.isSortingEnabled()
        self.ligand_table.setSortingEnabled(False)
        p = get_palette(self._theme)
        try:
            ligands = self._project.ligands if self._project else []
            self.count_pill.setText(f"{len(ligands)} ligand(s)")
            self.ligand_table.setRowCount(len(ligands))
            for row, lig in enumerate(ligands):
                is_checked = lig.status != LigandStatus.SKIPPED
                use_item = SortableTableWidgetItem("", sort_value=1 if is_checked else 0)
                use_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                use_item.setCheckState(Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked)
                use_item.setData(Qt.ItemDataRole.UserRole, lig.id)
                self.ligand_table.setItem(row, 0, use_item)

                d = lig.descriptors
                alert_parts: list[str] = []
                if d.pains_alerts:
                    alert_parts.append(f"P:{len(d.pains_alerts)}")
                if d.brenk_alerts:
                    alert_parts.append(f"B:{len(d.brenk_alerts)}")
                alert_str = " ".join(alert_parts) if alert_parts else "-"
                chiral_str = f"⚠ {d.unspecified_chiral_centers}" if d.unspecified_chiral_centers > 0 else "-"

                cells: list[tuple[str, object]] = [
                    (lig.id, lig.id),
                    (lig.name, lig.name),
                    (lig.format, lig.format),
                    (str(d.heavy_atoms) if d.heavy_atoms else "-", d.heavy_atoms or None),
                    (f"{d.mw:.1f}" if d.mw is not None else "-", d.mw),
                    (f"{d.logp:.2f}" if d.logp is not None else "-", d.logp),
                    (f"{d.qed:.2f}" if d.qed is not None else "-", d.qed),
                    (f"{d.fsp3:.2f}" if d.fsp3 is not None else "-", d.fsp3),
                    (alert_str, len(d.pains_alerts) + len(d.brenk_alerts)),
                    (chiral_str, d.unspecified_chiral_centers),
                    (f"{d.tanimoto_ref:.2f}" if d.tanimoto_ref is not None else "-", d.tanimoto_ref),
                    (lig.status.value, lig.status.value),
                ]
                for col, (text, sort_val) in enumerate(cells, start=1):
                    cell = SortableTableWidgetItem(text, sort_value=sort_val)
                    if col == 2:
                        # Allow inline renaming of ligand display names directly in Step 4
                        cell.setFlags(cell.flags() | Qt.ItemFlag.ItemIsEditable)
                        cell.setToolTip("Double-click to rename ligand (updates charts, IFP, tables & exports)")
                    else:
                        cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == 9 and (d.pains_alerts or d.brenk_alerts):
                        cell.setForeground(QColor(p["warning"]))
                        tips = []
                        if d.pains_alerts:
                            tips.append("PAINS: " + ", ".join(d.pains_alerts))
                        if d.brenk_alerts:
                            tips.append("Brenk: " + ", ".join(d.brenk_alerts))
                        cell.setToolTip("\n".join(tips))
                    elif col == 10 and d.unspecified_chiral_centers > 0:
                        cell.setForeground(QColor(p["warning"]))
                        cell.setToolTip(f"{d.unspecified_chiral_centers} unspecified chiral center(s)")
                    elif col == 12:
                        if lig.status in {LigandStatus.READY, LigandStatus.COMPLETED}:
                            cell.setForeground(QColor(p["success"]))
                        elif lig.status == LigandStatus.FAILED:
                            cell.setForeground(QColor(p["danger"]))
                        elif lig.status == LigandStatus.SKIPPED:
                            cell.setForeground(QColor(p["warning"]))
                    self.ligand_table.setItem(row, col, cell)
        finally:
            self.ligand_table.setSortingEnabled(was_sorting)
            self.ligand_table.blockSignals(False)
        if not ligands:
            self.preview_widget.clear()

    def rename_ligand(self, lig_id: str, new_name: str) -> bool:
        """Rename a ligand cleanly so tables, SAR charts, IFP matrices, and exports update."""
        if self._project is None:
            return False
        lig = self._project.get_ligand(lig_id)
        if lig is None:
            return False
        clean_name = " ".join(str(new_name).strip().splitlines()).strip()
        if not clean_name or clean_name == lig.name:
            self.refresh_ligand_table()
            return False
        old_name = lig.name
        lig.name = clean_name
        self.refresh_ligand_table()
        self.log_message.emit("info", f"Renamed ligand {lig.id}: '{old_name}' → '{clean_name}'")
        self.ligands_changed.emit()
        return True

    def _rename_selected_ligand(self) -> None:
        if self._project is None:
            return
        rows = self.ligand_table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "Select Ligand", "Select a ligand row first to rename it.")
            return
        cell = self.ligand_table.item(rows[0].row(), 0)
        lig_id = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        lig = self._project.get_ligand(lig_id) if isinstance(lig_id, str) else None
        if lig is None:
            return
        new_name, ok = QInputDialog.getText(
            self,
            "Rename Ligand",
            f"Enter a display name for {lig.id} (used in SAR charts, IFP, tables & exports):",
            text=lig.name,
        )
        if ok:
            self.rename_ligand(lig.id, new_name)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._project is None:
            return
        if item.column() == 2:
            id_cell = self.ligand_table.item(item.row(), 0)
            lig_id = id_cell.data(Qt.ItemDataRole.UserRole) if id_cell is not None else None
            if isinstance(lig_id, str):
                self.rename_ligand(lig_id, item.text())
            return
        if item.column() != 0:
            return
        lig_id = item.data(Qt.ItemDataRole.UserRole)
        lig = self._project.get_ligand(lig_id)
        if lig is None:
            return
        if item.checkState() == Qt.CheckState.Unchecked:
            lig.status = LigandStatus.SKIPPED
        elif lig.status == LigandStatus.SKIPPED:
            lig.status = LigandStatus.READY if lig.prepared_pdbqt else LigandStatus.PENDING
        self.refresh_ligand_table()
        self.ligands_changed.emit()

    def _update_preview(self) -> None:
        if self._project is None:
            self.preview_widget.clear()
            return
        rows = self.ligand_table.selectionModel().selectedRows()
        if not rows:
            return
        cell = self.ligand_table.item(rows[0].row(), 0)
        lig_id = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        lig = self._project.get_ligand(lig_id) if isinstance(lig_id, str) else None
        self.preview_widget.set_ligand(lig)
        if lig is not None:
            self.ligand_selected.emit(lig.id)

    def _apply_filter_dialog(self) -> None:
        if self._project is None or not self._project.ligands:
            return
        dlg = _MedChemFilterDialog(self, defaults=self._config)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        criteria = dlg.criteria()
        skipped = 0
        for lig in self._project.ligands:
            pains = (has_pains_alert(lig.source_path, lig.smiles) or bool(lig.descriptors.pains_alerts)) if criteria.exclude_pains else False
            brenk = (has_brenk_alert(lig.source_path, lig.smiles) or bool(lig.descriptors.brenk_alerts)) if criteria.exclude_brenk else False
            passed, reasons = evaluate_filter(lig.descriptors, criteria, pains_match=pains, brenk_match=brenk)
            if not passed:
                lig.status = LigandStatus.SKIPPED
                lig.error = "; ".join(reasons)
                skipped += 1
        self.refresh_ligand_table()
        self.log_message.emit("info", f"MedChem filter applied: {skipped} ligand(s) marked skipped.")
        self.ligands_changed.emit()

    def _remove_selected(self) -> None:
        if self._project is None:
            return
        selected_ids = {
            cell.data(Qt.ItemDataRole.UserRole)
            for idx in self.ligand_table.selectionModel().selectedRows()
            if (cell := self.ligand_table.item(idx.row(), 0)) is not None
        }
        if selected_ids:
            self._project.ligands = [l for l in self._project.ligands if l.id not in selected_ids]
        self.refresh_ligand_table()
        self.ligands_changed.emit()

    def _clear_all(self) -> None:
        if self._project is None:
            return
        self._project.ligands.clear()
        self.refresh_ligand_table()
        self.ligands_changed.emit()

    def _save_as_default(self) -> None:
        self._config.protonation.strip_salts = self.strip_salts_cb.isChecked()
        self._config.protonation.standardize_tautomers = self.tautomers_cb.isChecked()
        self._config.protonation.enabled = self.protonate_cb.isChecked()
        self._config.protonation.program = self.prot_backend_combo.currentText()
        self._config.protonation.enumerate_undefined_stereo = self.enum_stereo_cb.isChecked()
        self._config.protonation.max_stereoisomers = self.max_stereo_spin.value()
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 4 standardization defaults to config.json.")

    def reset(self) -> None:
        self._project = None
        self.smiles_text.clear()
        self.smiles_drawer.hide()
        self.paste_smiles_btn.setChecked(False)
        self.preview_widget.clear()
        self.refresh_ligand_table()
