"""PySide6 Search Space (docking box) configuration panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.pockets import PocketInfo, detect_and_rank_pockets
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import BoxMode, DockingBox, DockingMode, LigandItem, Project
from carbondock.core.paths import ToolRegistry


class _SingleBoxEditor(QGroupBox):
    """Reusable box mode + coordinates/dimensions editor for Target or Off-Target."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        self._structure: StructureInfo | None = None
        self._ligands: list[LigandItem] = []
        self._tools: ToolRegistry | None = None
        self._pockets: list[PocketInfo] = []
        form = QFormLayout(self)

        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem("Automatic (Pocket Detection)", BoxMode.AUTOMATIC)
        self.mode_combo.addItem("Center on Residue(s)", BoxMode.RESIDUES)
        self.mode_combo.addItem("Center on Co-crystallized Hetero", BoxMode.HETERO)
        self.mode_combo.addItem("Custom Box Coordinates", BoxMode.CUSTOM)
        form.addRow("Box Mode:", self.mode_combo)

        pocket_row = QHBoxLayout()
        self.detect_btn = QPushButton("Detect Binding Pockets", self)
        self.pocket_combo = QComboBox(self)
        pocket_row.addWidget(self.detect_btn)
        pocket_row.addWidget(self.pocket_combo, 1)
        self.pocket_row_w = QWidget(self)
        self.pocket_row_w.setLayout(pocket_row)
        self.pocket_label = QLabel("Binding Pockets:", self)
        form.addRow(self.pocket_label, self.pocket_row_w)

        self.pocket_info_label = QLabel(
            "Click 'Detect Binding Pockets' or compute directly to rank cavities for your ligand(s).",
            self,
        )
        self.pocket_info_label.setWordWrap(True)
        self.pocket_info_label.setProperty("role", "muted")
        self.pocket_info_title = QLabel("Pocket Details:", self)
        form.addRow(self.pocket_info_title, self.pocket_info_label)

        sel_row = QHBoxLayout()
        self.res_edit = QLineEdit(self)
        self.res_edit.setPlaceholderText("e.g. A:ASP:112;A:HIS:204")
        self.res_status = QLabel("", self)
        sel_row.addWidget(self.res_edit, 1)
        sel_row.addWidget(self.res_status)
        self.res_row_w = QWidget(self)
        self.res_row_w.setLayout(sel_row)
        self.res_label = QLabel("Residues:", self)
        form.addRow(self.res_label, self.res_row_w)

        self.hetero_combo = QComboBox(self)
        self.hetero_label = QLabel("Hetero Ligand:", self)
        form.addRow(self.hetero_label, self.hetero_combo)

        center_row = QHBoxLayout()
        self.cx = self._coord_spin()
        self.cy = self._coord_spin()
        self.cz = self._coord_spin()
        center_row.addWidget(QLabel("X:", self))
        center_row.addWidget(self.cx)
        center_row.addWidget(QLabel("Y:", self))
        center_row.addWidget(self.cy)
        center_row.addWidget(QLabel("Z:", self))
        center_row.addWidget(self.cz)
        form.addRow("Center (A):", center_row)

        size_row = QHBoxLayout()
        self.sx = self._size_spin()
        self.sy = self._size_spin()
        self.sz = self._size_spin()
        size_row.addWidget(QLabel("X:", self))
        size_row.addWidget(self.sx)
        size_row.addWidget(QLabel("Y:", self))
        size_row.addWidget(self.sy)
        size_row.addWidget(QLabel("Z:", self))
        size_row.addWidget(self.sz)
        form.addRow("Size (A):", size_row)

        self.mode_combo.currentIndexChanged.connect(self._update_visibility)
        self.res_edit.textChanged.connect(self._validate_residues)
        self.detect_btn.clicked.connect(self.detect_pockets)
        self.pocket_combo.currentIndexChanged.connect(self._on_pocket_selected)
        self._update_visibility()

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

    def set_structure(self, info: StructureInfo | None) -> None:
        self.set_context(info, ligands=self._ligands, tools=self._tools)

    def set_context(
        self,
        info: StructureInfo | None,
        ligands: list[LigandItem] | None = None,
        tools: ToolRegistry | None = None,
    ) -> None:
        self._structure = info
        self._ligands = list(ligands) if ligands is not None else []
        self._tools = tools
        self._pockets = []
        self.pocket_combo.clear()
        self.pocket_info_label.setText(
            "Click 'Detect Binding Pockets' or compute directly to rank cavities for your ligand(s)."
        )
        self.hetero_combo.clear()
        if info is not None:
            for chain, res_label in info.het_residues:
                res_name = res_label[:3].strip()
                res_seq = res_label[3:].strip()
                self.hetero_combo.addItem(f"{chain}:{res_name}:{res_seq}")
        self._validate_residues()

    def detect_pockets(self) -> list[PocketInfo]:
        if self._structure is None:
            return []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._pockets = detect_and_rank_pockets(
                self._structure.path,
                ligands=self._ligands,
                tools=self._tools,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Pocket Detection Failed", str(exc))
            return []
        finally:
            QApplication.restoreOverrideCursor()
        self.pocket_combo.blockSignals(True)
        self.pocket_combo.clear()
        for pocket in self._pockets:
            fit = (
                f" | {pocket.ligand_fit_status} ({pocket.ligand_fit_score:.0f}%)"
                if pocket.ligand_fit_score is not None
                else ""
            )
            label = f"#{pocket.rank} {pocket.pocket_id} — {pocket.volume:.0f} Å³{fit} [{pocket.backend}]"
            self.pocket_combo.addItem(label, pocket)
        self.pocket_combo.blockSignals(False)
        if self._pockets:
            self._on_pocket_selected(0)
        else:
            self.pocket_info_label.setText("No enclosed cavities detected; will use protein bounding box.")
        return self._pockets

    def _on_pocket_selected(self, index: int) -> None:
        pocket = self.pocket_combo.itemData(index)
        if not isinstance(pocket, PocketInfo):
            return
        self.cx.setValue(pocket.center[0])
        self.cy.setValue(pocket.center[1])
        self.cz.setValue(pocket.center[2])
        box_sz = pocket.recommended_box_size or pocket.dimensions
        self.sx.setValue(box_sz[0])
        self.sy.setValue(box_sz[1])
        self.sz.setValue(box_sz[2])
        res_preview = ", ".join(pocket.residues[:8]) + (" ..." if len(pocket.residues) > 8 else "")
        fit_str = (
            f" | Fit: {pocket.ligand_fit_status} ({pocket.ligand_fit_score:.0f}%)"
            if pocket.ligand_fit_score is not None
            else ""
        )
        self.pocket_info_label.setText(
            f"Backend: {pocket.backend} | Volume: {pocket.volume:.1f} Å³{fit_str}\n"
            f"Lining residues: {res_preview or 'n/a'}"
        )

    def selected_pocket(self) -> PocketInfo | None:
        pocket = self.pocket_combo.currentData()
        return pocket if isinstance(pocket, PocketInfo) else None

    def _current_mode(self) -> BoxMode:
        raw = self.mode_combo.currentData()
        return raw if isinstance(raw, BoxMode) else BoxMode(str(raw))

    def _update_visibility(self) -> None:
        mode = self._current_mode()
        is_auto = mode == BoxMode.AUTOMATIC
        self.pocket_label.setVisible(is_auto)
        self.pocket_row_w.setVisible(is_auto)
        self.pocket_info_title.setVisible(is_auto)
        self.pocket_info_label.setVisible(is_auto)
        self.res_label.setVisible(mode == BoxMode.RESIDUES)
        self.res_row_w.setVisible(mode == BoxMode.RESIDUES)
        self.hetero_label.setVisible(mode == BoxMode.HETERO)
        self.hetero_combo.setVisible(mode == BoxMode.HETERO)
        is_custom = mode == BoxMode.CUSTOM
        for w in (self.cx, self.cy, self.cz, self.sx, self.sy, self.sz):
            w.setEnabled(is_custom)

    def _validate_residues(self) -> None:
        txt = self.res_edit.text().strip()
        if not txt or self._structure is None:
            self.res_status.setText("")
            return
        if self._structure.validate_selection(txt):
            self.res_status.setText("Valid")
            self.res_status.setStyleSheet("color: #15803D; font-weight: 600;")
        else:
            self.res_status.setText("Invalid")
            self.res_status.setStyleSheet("color: #B91C1C; font-weight: 600;")

    def to_docking_box(self) -> DockingBox:
        mode = self._current_mode()
        selection = ""
        center = None
        size = None
        if mode == BoxMode.RESIDUES:
            selection = self.res_edit.text().strip()
        elif mode == BoxMode.HETERO:
            selection = self.hetero_combo.currentText().strip()
        elif mode == BoxMode.CUSTOM:
            center = (self.cx.value(), self.cy.value(), self.cz.value())
            size = (self.sx.value(), self.sy.value(), self.sz.value())
        return DockingBox(mode=mode, center=center, size=size, selection=selection)


class GridPanel(QWidget):
    """Search space configuration for single-ligand and series docking."""

    boxes_ready = Signal(dict, dict)  # (target_boxes, offtarget_boxes)
    log_message = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("grid_panel")
        self._project: Project | None = None
        self._tools: ToolRegistry | None = None
        self._target_info: StructureInfo | None = None
        self._offtarget_info: StructureInfo | None = None

        root = QVBoxLayout(self)

        strat_row = QHBoxLayout()
        strat_row.addWidget(QLabel("Series Box Strategy:", self))
        self.strategy_combo = QComboBox(self)
        self.strategy_combo.addItem("Uniform — Largest Ligand in Series", "largest_ligand")
        self.strategy_combo.addItem("Fixed Box (Reuse Shared AD4 Grid Maps)", "fixed")
        self.strategy_combo.addItem("Adaptive Per-Ligand Box (Vina)", "per_ligand")
        strat_row.addWidget(self.strategy_combo, 1)
        root.addLayout(strat_row)

        self.target_editor = _SingleBoxEditor("Target Search Space", self)
        self.offtarget_editor = _SingleBoxEditor("Off-Target Search Space", self)
        self.offtarget_editor.hide()

        root.addWidget(self.target_editor)
        root.addWidget(self.offtarget_editor)

        btn_row = QHBoxLayout()
        self.compute_btn = QPushButton("Compute Search Space", self)
        self.compute_btn.setProperty("variant", "primary")
        self.summary_label = QLabel("Search space not computed yet.", self)
        btn_row.addWidget(self.compute_btn)
        btn_row.addWidget(self.summary_label, 1)
        root.addLayout(btn_row)
        root.addStretch(1)

        self.compute_btn.clicked.connect(self.compute_boxes)

    def set_tools(self, tools: ToolRegistry | None) -> None:
        self._tools = tools

    def reset(self) -> None:
        """Clear target/off-target structure context and computed search spaces."""
        self._project = None
        self._target_info = None
        self._offtarget_info = None
        self.target_editor.set_context(None, ligands=[], tools=self._tools)
        self.offtarget_editor.set_context(None, ligands=[], tools=self._tools)
        self.target_editor.res_edit.clear()
        self.offtarget_editor.res_edit.clear()
        self.offtarget_editor.hide()
        self.summary_label.setText("Search space not computed yet.")

    def sync_from_project(self, project: Project | None) -> None:
        self._project = project
        if project is None:
            return
        self.offtarget_editor.setVisible(project.mode == DockingMode.OFF_TARGET)
        if project.target is not None:
            pdb = project.target.source_path if project.target.source_path.is_file() else project.target.prepared_pdb
            if pdb is not None and pdb.is_file():
                self._target_info = StructureInfo(pdb)
                self.target_editor.set_context(self._target_info, ligands=project.ligands, tools=self._tools)
        if project.offtarget is not None:
            pdb_b = project.offtarget.source_path if project.offtarget.source_path.is_file() else project.offtarget.prepared_pdb
            if pdb_b is not None and pdb_b.is_file():
                self._offtarget_info = StructureInfo(pdb_b)
                self.offtarget_editor.set_context(self._offtarget_info, ligands=project.ligands, tools=self._tools)

    def compute_boxes(self) -> None:
        if self._project is None or self._target_info is None:
            QMessageBox.warning(self, "Not Ready", "Please load and prepare the Target receptor and ligands first.")
            return
        strategy = self.strategy_combo.currentData()
        base_t = self.target_editor.to_docking_box()
        if base_t.mode == BoxMode.AUTOMATIC and self.target_editor.selected_pocket() is None:
            self.target_editor.detect_pockets()
        target_pocket = self.target_editor.selected_pocket()
        if target_pocket is not None and target_pocket.backend in {"pykvfinder", "fpocket"}:
            self._project.record_tool(target_pocket.backend)
        if strategy == "fixed" and base_t.size is None:
            base_t.size = (
                self.target_editor.sx.value(),
                self.target_editor.sy.value(),
                self.target_editor.sz.value(),
            )
        try:
            target_boxes = compute_series_box(
                self._target_info,
                base_t,
                self._project.ligands,
                strategy=strategy,
                pocket=target_pocket,
                auto_detect_pocket=True,
                tools=self._tools,
            )
            offtarget_boxes = {}
            if self._project.mode == DockingMode.OFF_TARGET and self._offtarget_info is not None:
                base_o = self.offtarget_editor.to_docking_box()
                if base_o.mode == BoxMode.AUTOMATIC and self.offtarget_editor.selected_pocket() is None:
                    self.offtarget_editor.detect_pockets()
                off_pocket = self.offtarget_editor.selected_pocket()
                if strategy == "fixed" and base_o.size is None:
                    base_o.size = (
                        self.offtarget_editor.sx.value(),
                        self.offtarget_editor.sy.value(),
                        self.offtarget_editor.sz.value(),
                    )
                offtarget_boxes = compute_series_box(
                    self._offtarget_info,
                    base_o,
                    self._project.ligands,
                    strategy=strategy,
                    pocket=off_pocket,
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
                self.summary_label.setText(
                    f"{len(target_boxes)} ligand box(es) ready — center=({first.center[0]:.2f}, "
                    f"{first.center[1]:.2f}, {first.center[2]:.2f}), size=({first.size[0]:.1f}, "
                    f"{first.size[1]:.1f}, {first.size[2]:.1f})"
                )
        self.log_message.emit("success", self.summary_label.text())
        self.boxes_ready.emit(target_boxes, offtarget_boxes)
