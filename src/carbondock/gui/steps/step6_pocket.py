"""Step 6 — Pocket detection table, co-crystal hetero, residue picker, custom box, and PyMOL preview."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.pdb_fetch import extract_pdb_hetnam
from carbondock.chemistry.pockets import PocketInfo, detect_and_rank_pockets
from carbondock.chemistry.structure import HetResidueInfo, StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import BoxMode, DockingBox, DockingMode, Project
from carbondock.core.paths import ToolRegistry
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.shell.table_utils import SortableTableWidgetItem
from carbondock.gui.theme import get_palette, normalize_theme, repolish


class PocketBoxStepWidget(QWidget):
    """Step 6: Ranked pockets table, hetero/residue/custom box modes, and PyMOL box preview."""

    boxes_ready = Signal(dict, dict)  # (target_boxes, offtarget_boxes)
    box_preview_changed = Signal(object, object)  # (DockingBox, PocketInfo | None)
    preview_box_requested = Signal(tuple, tuple, list)  # (center, size, pocket_residues)
    install_component_requested = Signal(str)
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    def __init__(self, config: CarbonDockConfig, tools: ToolRegistry | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step6_pocket")
        self._config = config
        self._tools = tools
        self._project: Project | None = None
        self._target_info: StructureInfo | None = None
        self._offtarget_info: StructureInfo | None = None
        self._pockets: list[PocketInfo] = []
        self._hetero_items: list[HetResidueInfo] = []
        self._cocrystal_names: dict[str, str] = {}
        self._loaded_target_key: tuple[str, str, tuple[str, ...]] | None = None
        self._theme = "light"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("scroll_viewport")
        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)

        title = QLabel("6. Pocket Detection & Search Box", body)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Detect cavities (pyKVFinder / fpocket / builtin), pick a co-crystal ligand or residues, or set a custom box and preview it in PyMOL.",
            body,
        )
        subtitle.setProperty("role", "muted")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Mode & Strategy
        cfg_box = QGroupBox("Search Space Mode", body)
        cf = QFormLayout(cfg_box)
        mode_row = QHBoxLayout()
        self.mode_combo = QComboBox(cfg_box)
        self.mode_combo.setObjectName("step6_mode_combo")
        self.mode_combo.addItem("Co-Crystal Hetero Ligand (Default when present)", BoxMode.HETERO)
        self.mode_combo.addItem("Automatic (Ranked Pocket Detection)", BoxMode.AUTOMATIC)
        self.mode_combo.addItem("Residue Picker", BoxMode.RESIDUES)
        self.mode_combo.addItem("Custom Box Coordinates", BoxMode.CUSTOM)
        self.strategy_combo = QComboBox(cfg_box)
        self.strategy_combo.setObjectName("step6_strategy_combo")
        self.strategy_combo.addItem("Uniform — Largest Ligand in Series", "largest_ligand")
        self.strategy_combo.addItem("Fixed Box (Shared AD4 Grid Maps)", "fixed")
        self.strategy_combo.addItem("Adaptive Per-Ligand Box", "per_ligand")
        mode_row.addWidget(self.mode_combo, 1)
        mode_row.addWidget(QLabel("Series Strategy:", cfg_box))
        mode_row.addWidget(self.strategy_combo, 1)
        cf.addRow("Box Mode:", mode_row)

        # Pocket detection toolbar + table
        self.pocket_section = QWidget(cfg_box)
        ps_lay = QVBoxLayout(self.pocket_section)
        ps_lay.setContentsMargins(0, 4, 0, 0)
        p_bar = QHBoxLayout()
        self.backend_combo = QComboBox(self.pocket_section)
        self.backend_combo.setObjectName("step6_backend_combo")
        for lbl, key in (
            ("Auto (Consensus if both)", "auto"),
            ("Consensus (pyKVFinder + fpocket)", "consensus"),
            ("pyKVFinder", "pykvfinder"),
            ("fpocket", "fpocket"),
            ("P2Rank (Plugin)", "p2rank"),
            ("Built-in", "builtin"),
        ):
            self.backend_combo.addItem(lbl, key)
        self.detect_btn = QPushButton("Detect Pockets", self.pocket_section)
        self.detect_btn.setObjectName("step6_btn_detect")
        p_bar.addWidget(QLabel("Backend:", self.pocket_section))
        p_bar.addWidget(self.backend_combo)
        p_bar.addWidget(self.detect_btn)
        p_bar.addStretch(1)
        ps_lay.addLayout(p_bar)

        self.pocket_table = QTableWidget(0, 9, self.pocket_section)
        self.pocket_table.setObjectName("step6_table_pockets")
        self.pocket_table.setHorizontalHeaderLabels(
            ["Rank", "ID", "Backend", "Agreement", "Volume (Å³)", "Center", "Recommended Box", "Ligand Fit", "Residues"]
        )
        ph = self.pocket_table.horizontalHeader()
        for col in range(8):
            ph.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        ph.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self.pocket_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pocket_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.pocket_table.setAlternatingRowColors(True)
        self.pocket_table.verticalHeader().setVisible(False)
        self.pocket_table.setMinimumHeight(150)
        ps_lay.addWidget(self.pocket_table)
        cf.addRow(self.pocket_section)

        # Hetero selector
        self.hetero_label = QLabel("Co-Crystal Hetero:", cfg_box)
        self.hetero_combo = QComboBox(cfg_box)
        self.hetero_combo.setObjectName("step6_hetero_combo")
        cf.addRow(self.hetero_label, self.hetero_combo)

        self.ccd_status_lbl = QLabel("", cfg_box)
        self.ccd_status_lbl.setObjectName("step6_ccd_status_lbl")
        self.ccd_status_lbl.setProperty("pill", "info")
        self.ccd_status_lbl.hide()
        cf.addRow("", self.ccd_status_lbl)

        # Residue picker
        self.res_label = QLabel("Residues:", cfg_box)
        self.res_row_w = QWidget(cfg_box)
        rr = QHBoxLayout(self.res_row_w)
        rr.setContentsMargins(0, 0, 0, 0)
        self.res_edit = QLineEdit(self.res_row_w)
        self.res_edit.setObjectName("step6_res_edit")
        self.res_edit.setPlaceholderText("e.g. A:ASP:112;A:HIS:204")
        self.res_status = QLabel("", self.res_row_w)
        rr.addWidget(self.res_edit, 1)
        rr.addWidget(self.res_status)
        cf.addRow(self.res_label, self.res_row_w)

        # Center & Size coordinates
        c_row = QHBoxLayout()
        self.cx = self._coord_spin()
        self.cy = self._coord_spin()
        self.cz = self._coord_spin()
        for lbl_t, sp in (("X:", self.cx), ("Y:", self.cy), ("Z:", self.cz)):
            c_row.addWidget(QLabel(lbl_t, cfg_box))
            c_row.addWidget(sp)
        cf.addRow("Center (Å):", c_row)

        s_row = QHBoxLayout()
        self.sx = self._size_spin()
        self.sy = self._size_spin()
        self.sz = self._size_spin()
        for lbl_t, sp in (("X:", self.sx), ("Y:", self.sy), ("Z:", self.sz)):
            s_row.addWidget(QLabel(lbl_t, cfg_box))
            s_row.addWidget(sp)
        cf.addRow("Size (Å):", s_row)
        layout.addWidget(cfg_box)

        # Action Bar
        act_row = QHBoxLayout()
        self.compute_btn = QPushButton("Compute Search Space", body)
        self.compute_btn.setObjectName("step6_btn_compute")
        self.compute_btn.setProperty("variant", "primary")
        self.compute_btn.setMinimumHeight(34)
        self.preview_btn = QPushButton("Preview Box in PyMOL", body)
        self.preview_btn.setObjectName("step6_btn_preview")
        self.preview_btn.setMinimumHeight(34)
        self.summary_lbl = QLabel("Search space not computed yet.", body)
        self.summary_lbl.setProperty("role", "muted")
        act_row.addWidget(self.compute_btn)
        act_row.addWidget(self.preview_btn)
        act_row.addWidget(self.summary_lbl, 1)
        layout.addLayout(act_row)

        # Step Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 6 Settings — Box && Grid Defaults", body)
        sf = QFormLayout()
        self.spacing_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.spacing_spin.setObjectName("step6_spacing_spin")
        self.spacing_spin.setRange(0.1, 2.0)
        self.spacing_spin.setSingleStep(0.025)
        self.spacing_spin.setValue(0.375)
        self.default_strategy_combo = QComboBox(self.settings_panel.body_widget)
        self.default_strategy_combo.setObjectName("step6_default_strategy_combo")
        self.default_strategy_combo.addItems(["largest_ligand", "fixed", "per_ligand"])
        sf.addRow("AD4 Grid Spacing (Å):", self.spacing_spin)
        sf.addRow("Default Series Strategy:", self.default_strategy_combo)
        self.settings_panel.body_layout.addLayout(sf)
        layout.addWidget(self.settings_panel)

        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        # Signals
        self.mode_combo.currentIndexChanged.connect(self._update_visibility)
        self.mode_combo.currentIndexChanged.connect(lambda _i: self._emit_box_preview())
        self.hetero_combo.currentIndexChanged.connect(self._on_hetero_selected)
        self.detect_btn.clicked.connect(self.detect_pockets)
        self.pocket_table.itemSelectionChanged.connect(self._on_pocket_row_selected)
        for sp in (self.cx, self.cy, self.cz, self.sx, self.sy, self.sz):
            sp.valueChanged.connect(lambda _v: self._emit_box_preview())
        self.res_edit.textChanged.connect(self._validate_residues)
        self.compute_btn.clicked.connect(self.compute_boxes)
        self.preview_btn.clicked.connect(self._emit_preview)
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(lambda: self.apply_config(self._config))

        self.apply_config(self._config)
        self._update_visibility()
        self.apply_theme("light")

    def _coord_spin(self) -> QDoubleSpinBox:
        sb = QDoubleSpinBox(self)
        sb.setRange(-999.0, 999.0)
        sb.setDecimals(3)
        return sb

    def _size_spin(self) -> QDoubleSpinBox:
        sb = QDoubleSpinBox(self)
        sb.setRange(6.0, 150.0)
        sb.setDecimals(1)
        sb.setValue(22.0)
        return sb

    def set_tools(self, tools: ToolRegistry | None) -> None:
        self._tools = tools

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        idx = self.strategy_combo.findData(cfg.batch.box_sizing)
        if idx >= 0:
            self.strategy_combo.setCurrentIndex(idx)
        self.default_strategy_combo.setCurrentText(cfg.batch.box_sizing)
        self.spacing_spin.setValue(cfg.box.spacing_autodock)
        idx_bk = self.backend_combo.findData(cfg.box.default_pocket_backend)
        if idx_bk >= 0:
            self.backend_combo.setCurrentIndex(idx_bk)
        if self._project is None:
            for sp in (self.sx, self.sy, self.sz):
                sp.setValue(cfg.box.default_box_size)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.detect_btn.setIcon(svg_icon("search", color=p["primary"], size=14, theme=self._theme))
        self.preview_btn.setIcon(svg_icon("eye", color=p["primary"], size=14, theme=self._theme))
        self.compute_btn.setIcon(svg_icon("target", color=p["primary_text"], size=14, theme=self._theme))
        self.settings_panel.apply_theme(self._theme)

    def _current_mode(self) -> BoxMode:
        raw = self.mode_combo.currentData()
        return raw if isinstance(raw, BoxMode) else BoxMode(str(raw))

    def selected_hetero_selection(self) -> str:
        data = self.hetero_combo.currentData()
        if data:
            return str(data).strip()
        txt = self.hetero_combo.currentText().strip()
        return txt.split()[0].strip() if txt else ""

    def _format_hetero_label(self, h: HetResidueInfo) -> str:
        name = self._cocrystal_names.get(h.res_name.strip().upper(), "")
        if name:
            short = name if len(name) <= 44 else name[:41] + "..."
            return f"{h.selection} — {short}  ({h.atom_count} heavy atoms)"
        return f"{h.selection}  ({h.atom_count} heavy atoms)"

    def set_cocrystal_names(self, names: dict[str, str]) -> None:
        """Update co-crystal combo labels with resolved chemical names without losing selection."""
        if not names:
            return
        for k, v in names.items():
            if k and v:
                self._cocrystal_names[str(k).strip().upper()] = str(v).strip()
        if not self._hetero_items:
            return
        self.hetero_combo.blockSignals(True)
        for i, h in enumerate(self._hetero_items):
            if i < self.hetero_combo.count():
                self.hetero_combo.setItemText(i, self._format_hetero_label(h))
        self.hetero_combo.blockSignals(False)

    def set_ccd_lookup_status(self, fetching: bool, message: str = "") -> None:
        """Show/hide non-blocking indicator while co-crystal ligand names are being fetched."""
        if fetching:
            self.ccd_status_lbl.setText(message or "Fetching co-crystal ligand name(s)...")
            self.ccd_status_lbl.show()
        else:
            self.ccd_status_lbl.hide()
            self.ccd_status_lbl.setText("")

    def _on_hetero_selected(self) -> None:
        if self._current_mode() != BoxMode.HETERO or self._target_info is None:
            return
        sel = self.selected_hetero_selection()
        if not sel:
            return
        try:
            cx, cy, cz = self._target_info.selection_center(sel)
        except Exception:  # noqa: BLE001
            return
        self.cx.setValue(cx)
        self.cy.setValue(cy)
        self.cz.setValue(cz)
        self._emit_box_preview()

    def _update_visibility(self) -> None:
        mode = self._current_mode()
        self.pocket_section.setVisible(mode == BoxMode.AUTOMATIC)
        self.hetero_label.setVisible(mode == BoxMode.HETERO)
        self.hetero_combo.setVisible(mode == BoxMode.HETERO)
        self.res_label.setVisible(mode == BoxMode.RESIDUES)
        self.res_row_w.setVisible(mode == BoxMode.RESIDUES)
        editable = mode == BoxMode.CUSTOM
        for sp in (self.cx, self.cy, self.cz, self.sx, self.sy, self.sz):
            sp.setEnabled(editable)
        if mode == BoxMode.HETERO:
            self._on_hetero_selected()

    def set_project(self, project: Project | None) -> None:
        if project is None:
            self.reset()
            return
        self._project = project

        target_pdb: Path | None = None
        if project.target is not None:
            src = Path(project.target.source_path) if project.target.source_path else None
            prep = Path(project.target.prepared_pdb) if project.target.prepared_pdb else None
            if src is not None and src.is_file():
                target_pdb = src
            elif prep is not None and prep.is_file():
                target_pdb = prep

        selected_chains = tuple(project.target.selected_chains) if project.target else ()
        new_key = (str(project.work_dir), str(target_pdb or ""), selected_chains)
        same_target = new_key == self._loaded_target_key
        prev_sel = self.selected_hetero_selection() if same_target else ""

        if not same_target:
            self._pockets = []
            self.pocket_table.setRowCount(0)

        self._target_info = StructureInfo.from_cache(target_pdb) if (target_pdb is not None and target_pdb.is_file()) else None
        self._offtarget_info = None
        if project.offtarget is not None:
            src_b = Path(project.offtarget.source_path) if project.offtarget.source_path else None
            prep_b = Path(project.offtarget.prepared_pdb) if project.offtarget.prepared_pdb else None
            pdb_b = src_b if (src_b is not None and src_b.is_file()) else (prep_b if (prep_b is not None and prep_b.is_file()) else None)
            if pdb_b is not None:
                self._offtarget_info = StructureInfo.from_cache(pdb_b)

        self.hetero_combo.blockSignals(True)
        self.hetero_combo.clear()
        self._hetero_items = []
        if self._target_info is not None:
            local_names = extract_pdb_hetnam(target_pdb)
            for k, v in local_names.items():
                self._cocrystal_names.setdefault(k, v)
            het_ligs = self._target_info.classify_hetatms(list(selected_chains) or None)["ligands"]
            if not het_ligs and selected_chains:
                het_ligs = self._target_info.classify_hetatms()["ligands"]
            self._hetero_items = list(het_ligs)
            for h in het_ligs:
                self.hetero_combo.addItem(self._format_hetero_label(h), h.selection)

            candidates: list[str] = []
            if same_target and prev_sel:
                candidates.append(prev_sel)
            if project.target_box.mode == BoxMode.HETERO and project.target_box.selection:
                candidates.append(project.target_box.selection)
            if project.reference_ligand_selection:
                candidates.append(project.reference_ligand_selection)
            if project.target and project.target.water_reference_selection:
                candidates.append(project.target.water_reference_selection)

            chosen_idx = -1
            for cand in candidates:
                idx = self.hetero_combo.findData(cand)
                if idx >= 0:
                    chosen_idx = idx
                    break
            if chosen_idx < 0 and self.hetero_combo.count() > 0:
                chosen_idx = 0
            if chosen_idx >= 0:
                self.hetero_combo.setCurrentIndex(chosen_idx)
        self.hetero_combo.blockSignals(False)

        if not same_target:
            target_mode = BoxMode.AUTOMATIC
            if project.target_box.center is not None or project.target_box.selection:
                target_mode = project.target_box.mode
            elif self.hetero_combo.count() > 0:
                target_mode = BoxMode.HETERO
            mode_idx = self.mode_combo.findData(target_mode)
            if mode_idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(mode_idx)
                self.mode_combo.blockSignals(False)

            if project.target_box.mode == BoxMode.RESIDUES and project.target_box.selection:
                self.res_edit.setText(project.target_box.selection)
            if project.target_box.center and project.target_box.size:
                self.cx.setValue(project.target_box.center[0])
                self.cy.setValue(project.target_box.center[1])
                self.cz.setValue(project.target_box.center[2])
                self.sx.setValue(project.target_box.size[0])
                self.sy.setValue(project.target_box.size[1])
                self.sz.setValue(project.target_box.size[2])
            elif self._current_mode() == BoxMode.HETERO:
                self._on_hetero_selected()

        self._loaded_target_key = new_key
        self._update_visibility()
        self._validate_residues()

    def sync_reference_selection(self, selection: str, *, switch_to_hetero: bool = True) -> None:
        if self._project is not None and (self._target_info is None or self.hetero_combo.count() == 0):
            self.set_project(self._project)
        idx = self.hetero_combo.findData(selection)
        if idx >= 0:
            self.hetero_combo.blockSignals(True)
            self.hetero_combo.setCurrentIndex(idx)
            self.hetero_combo.blockSignals(False)
            if switch_to_hetero:
                mode_idx = self.mode_combo.findData(BoxMode.HETERO)
                if mode_idx >= 0:
                    self.mode_combo.blockSignals(True)
                    self.mode_combo.setCurrentIndex(mode_idx)
                    self.mode_combo.blockSignals(False)
                self._update_visibility()
                self._on_hetero_selected()

    def _validate_residues(self) -> None:
        txt = self.res_edit.text().strip()
        if not txt or self._target_info is None:
            self.res_status.setText("")
            self.res_status.setProperty("status", "")
            repolish(self.res_status)
            return
        if self._target_info.validate_selection(txt):
            self.res_status.setText("Valid")
            self.res_status.setProperty("status", "ok")
        else:
            self.res_status.setText("Invalid")
            self.res_status.setProperty("status", "err")
        repolish(self.res_status)

    def detect_pockets(self) -> list[PocketInfo]:
        if self._target_info is None or self._project is None:
            QMessageBox.warning(self, "Receptor Required", "Load a Target receptor in Step 3 first.")
            return []
        backend = str(self.backend_combo.currentData() or self.backend_combo.currentText())
        detect_pdb = self._target_info.path
        if self._project.target and self._project.target.prepared_pdb:
            prep_p = Path(self._project.target.prepared_pdb)
            if prep_p.is_file():
                detect_pdb = prep_p
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._pockets = detect_and_rank_pockets(
                detect_pdb,
                ligands=self._project.ligands,
                backend=backend,
                tools=self._tools,
            )
        except Exception as exc:  # noqa: BLE001
            err_txt = str(exc)
            low = err_txt.lower()
            missing_key: str | None = None
            if any(tok in low for tok in ("not found", "not installed", "no module named")):
                if backend == "p2rank" or "p2rank" in low or "prank" in low:
                    missing_key = "p2rank"
                elif backend == "fpocket" or "fpocket" in low:
                    missing_key = "fpocket"
                elif backend == "pykvfinder" or "pykvfinder" in low:
                    missing_key = "pyKVFinder"
            if missing_key is not None:
                msg = QMessageBox(self)
                msg.setIcon(QMessageBox.Icon.Warning)
                msg.setWindowTitle("Pocket Backend Not Installed")
                msg.setText(err_txt)
                install_btn = msg.addButton("Install Now...", QMessageBox.ButtonRole.AcceptRole)
                msg.addButton(QMessageBox.StandardButton.Cancel)
                msg.exec()
                if msg.clickedButton() is install_btn:
                    self.install_component_requested.emit(missing_key)
            else:
                QMessageBox.warning(self, "Pocket Detection Failed", err_txt)
            return []
        finally:
            QApplication.restoreOverrideCursor()

        return self.apply_detected_pockets(self._pockets)

    def apply_detected_pockets(self, pockets: list[PocketInfo]) -> list[PocketInfo]:
        """Populate the pocket table from detected pockets (safe to invoke after async worker)."""
        self._pockets = list(pockets)
        p = get_palette(self._theme)
        self.pocket_table.setRowCount(len(self._pockets))
        for r, pk in enumerate(self._pockets):
            box = pk.recommended_box_size or pk.dimensions
            fit_str = f"{pk.ligand_fit_status} ({pk.ligand_fit_score:.0f}%)" if pk.ligand_fit_score is not None else "-"
            res_preview = ", ".join(pk.residues[:6]) + (" ..." if len(pk.residues) > 6 else "")
            agree_str = f"{pk.agreement_count}/{pk.agreement_total}" if pk.agreement_total >= 2 else "1/1"
            vals = [
                (str(pk.rank), pk.rank),
                (pk.pocket_id, pk.pocket_id),
                (pk.backend, pk.backend),
                (agree_str, pk.agreement_count),
                (f"{pk.volume:.1f}", pk.volume),
                (f"({pk.center[0]:.1f}, {pk.center[1]:.1f}, {pk.center[2]:.1f})", pk.rank),
                (f"({box[0]:.1f}, {box[1]:.1f}, {box[2]:.1f})", box[0]),
                (fit_str, pk.ligand_fit_score),
                (res_preview, res_preview),
            ]
            for c, (txt, sval) in enumerate(vals):
                item = SortableTableWidgetItem(txt, sort_value=sval)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, pk)
                if c != 8:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 3 and pk.agreement_total >= 2 and pk.agreement_count >= 2:
                    item.setForeground(QColor(p["success"]))
                self.pocket_table.setItem(r, c, item)
        if self._pockets:
            self.pocket_table.selectRow(0)
            self._apply_pocket(self._pockets[0])
            self.log_message.emit("success", f"Detected {len(self._pockets)} binding pocket(s) via {self._pockets[0].backend}.")
        else:
            self.log_message.emit("warning", "No enclosed cavities detected; protein bounding box will be used.")
        return self._pockets

    def _selected_pocket(self) -> PocketInfo | None:
        rows = self.pocket_table.selectionModel().selectedRows()
        if not rows:
            return self._pockets[0] if self._pockets else None
        cell = self.pocket_table.item(rows[0].row(), 0)
        pk = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        return pk if isinstance(pk, PocketInfo) else None

    def _apply_pocket(self, pk: PocketInfo) -> None:
        self.cx.setValue(pk.center[0])
        self.cy.setValue(pk.center[1])
        self.cz.setValue(pk.center[2])
        box = pk.recommended_box_size or pk.dimensions
        self.sx.setValue(box[0])
        self.sy.setValue(box[1])
        self.sz.setValue(box[2])

    def _on_pocket_row_selected(self) -> None:
        pk = self._selected_pocket()
        if pk is not None:
            self._apply_pocket(pk)
            self._emit_box_preview()

    def _emit_box_preview(self) -> None:
        self.box_preview_changed.emit(self._to_box(), self._selected_pocket())

    def _to_box(self) -> DockingBox:
        mode = self._current_mode()
        sel = ""
        center: tuple[float, float, float] | None = None
        size: tuple[float, float, float] | None = (self.sx.value(), self.sy.value(), self.sz.value())
        if mode == BoxMode.HETERO:
            sel = self.selected_hetero_selection()
            if sel and self._target_info is not None:
                try:
                    center = self._target_info.selection_center(sel)
                except Exception:  # noqa: BLE001
                    center = (self.cx.value(), self.cy.value(), self.cz.value())
            else:
                center = (self.cx.value(), self.cy.value(), self.cz.value())
        elif mode == BoxMode.RESIDUES:
            sel = self.res_edit.text().strip()
            if sel and self._target_info is not None and self._target_info.validate_selection(sel):
                try:
                    center = self._target_info.selection_center(sel)
                except Exception:  # noqa: BLE001
                    center = (self.cx.value(), self.cy.value(), self.cz.value())
            else:
                center = (self.cx.value(), self.cy.value(), self.cz.value())
        elif mode == BoxMode.CUSTOM:
            center = (self.cx.value(), self.cy.value(), self.cz.value())
        else:
            pk = self._selected_pocket()
            if pk is not None:
                center = pk.center
                size = pk.recommended_box_size or pk.dimensions
            elif any(abs(v) > 1e-6 for v in (self.cx.value(), self.cy.value(), self.cz.value())):
                center = (self.cx.value(), self.cy.value(), self.cz.value())
            else:
                center = None
        return DockingBox(mode=mode, center=center, size=size, spacing=self.spacing_spin.value(), selection=sel)

    def compute_boxes(self) -> None:
        if self._project is None or self._target_info is None:
            QMessageBox.warning(self, "Not Ready", "Load a Target receptor and ligands first.")
            return
        strategy = str(self.strategy_combo.currentData() or "largest_ligand")
        base_t = self._to_box()
        if base_t.mode == BoxMode.AUTOMATIC and self._selected_pocket() is None:
            self.detect_pockets()
        pocket = self._selected_pocket() if base_t.mode == BoxMode.AUTOMATIC else None
        if pocket is not None and pocket.backend in {"pykvfinder", "fpocket"}:
            self._project.record_tool(pocket.backend)
        if strategy == "fixed" and base_t.size is None:
            base_t.size = (self.sx.value(), self.sy.value(), self.sz.value())
        try:
            target_boxes = compute_series_box(
                self._target_info,
                base_t,
                self._project.ligands,
                strategy=strategy,
                pocket=pocket,
                auto_detect_pocket=True,
                tools=self._tools,
            )
            offtarget_boxes: dict[str, DockingBox] = {}
            if self._project.mode == DockingMode.OFF_TARGET and self._offtarget_info is not None:
                off_base = DockingBox(mode=BoxMode.AUTOMATIC, spacing=self.spacing_spin.value())
                offtarget_boxes = compute_series_box(
                    self._offtarget_info,
                    off_base,
                    self._project.ligands,
                    strategy=strategy,
                    auto_detect_pocket=True,
                    tools=self._tools,
                )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Box Error", str(exc))
            return

        if target_boxes:
            first = next(iter(target_boxes.values()))
            self._project.target_box = first
            if first.center and first.size:
                self.cx.setValue(first.center[0])
                self.cy.setValue(first.center[1])
                self.cz.setValue(first.center[2])
                self.sx.setValue(first.size[0])
                self.sy.setValue(first.size[1])
                self.sz.setValue(first.size[2])
                self.summary_lbl.setText(
                    f"{len(target_boxes)} box(es) ready — center=({first.center[0]:.2f}, {first.center[1]:.2f}, {first.center[2]:.2f}), "
                    f"size=({first.size[0]:.1f}, {first.size[1]:.1f}, {first.size[2]:.1f})"
                )
        self.log_message.emit("success", self.summary_lbl.text())
        self.boxes_ready.emit(target_boxes, offtarget_boxes)
        self._emit_box_preview()

    def _emit_preview(self) -> None:
        center = (self.cx.value(), self.cy.value(), self.cz.value())
        size = (self.sx.value(), self.sy.value(), self.sz.value())
        pk = self._selected_pocket()
        self.preview_box_requested.emit(
            center,
            size,
            list(pk.residues) if (pk and self._current_mode() == BoxMode.AUTOMATIC) else [],
        )

    def _save_as_default(self) -> None:
        self._config.batch.box_sizing = self.default_strategy_combo.currentText()
        self._config.box.spacing_autodock = self.spacing_spin.value()
        self._config.box.default_pocket_backend = str(self.backend_combo.currentData() or "auto")
        self._config.box.default_box_size = self.sx.value()
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 6 search space defaults to config.json.")

    def reset(self) -> None:
        self._project = None
        self._target_info = None
        self._offtarget_info = None
        self._pockets = []
        self._hetero_items = []
        self._loaded_target_key = None
        self.pocket_table.setRowCount(0)
        self.hetero_combo.clear()
        self.res_edit.clear()
        self.summary_lbl.setText("Search space not computed yet.")
