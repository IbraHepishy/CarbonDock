"""Dedicated PySide6 tab for Smina and GNINA docking (enabled only when binaries exist)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig, VinaConfig
from carbondock.core.models import DockingBox, DockingProgram, Project
from carbondock.core.paths import ToolRegistry
from carbondock.gui.docking_panel import DockingPanel
from carbondock.gui.grid_panel import GridPanel
from carbondock.gui.input_panel import InputPanel


class SminaGninaTab(QWidget):
    """Full 3-step workflow tab dedicated to Smina and GNINA executables."""

    project_created = Signal(object)  # Project
    prepare_requested = Signal()
    boxes_ready = Signal(dict, dict)
    start_docking_requested = Signal()
    rerun_failed_requested = Signal()
    cancel_requested = Signal()
    log_message = Signal(str, str)

    def __init__(
        self,
        config: CarbonDockConfig | None = None,
        tools: ToolRegistry | None = None,
        parent: QWidget | None = None,
        *,
        fixed_program: DockingProgram | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("smina_gnina_tab")
        self._config = config or CarbonDockConfig()
        self._tools = tools or ToolRegistry()
        if fixed_program is not None and fixed_program not in {DockingProgram.SMINA, DockingProgram.GNINA}:
            raise ValueError(f"SminaGninaTab only supports Smina or GNINA, got {fixed_program!r}")
        self._fixed_program = fixed_program
        self._exec_paths: dict[DockingProgram, Path] = {}

        root = QVBoxLayout(self)

        title = (
            "GNINA Engine Settings"
            if fixed_program == DockingProgram.GNINA
            else ("Smina Engine Settings" if fixed_program == DockingProgram.SMINA else "Smina / GNINA Engine Settings")
        )
        self.settings_box = QGroupBox(title, self)
        form = QFormLayout(self.settings_box)

        eng_row = QHBoxLayout()
        self.engine_combo = QComboBox(self.settings_box)
        self.exec_label = QLabel("No executable detected", self.settings_box)
        self.exec_label.setProperty("role", "muted")
        eng_row.addWidget(self.engine_combo)
        eng_row.addWidget(self.exec_label, 1)
        form.addRow("Active Engine:", eng_row)

        opts_row = QHBoxLayout()
        self.scoring_combo = QComboBox(self.settings_box)
        self.scoring_combo.addItems(["default", "vina", "vinardo", "ad4_scoring", "dkoes_scoring", "dkoes_fast"])
        if self._config.vina.scoring in {"default", "vina", "vinardo", "ad4_scoring", "dkoes_scoring", "dkoes_fast"}:
            self.scoring_combo.setCurrentText(self._config.vina.scoring)

        self.cnn_label = QLabel("CNN Scoring:", self.settings_box)
        self.cnn_combo = QComboBox(self.settings_box)
        self.cnn_combo.addItems(["rescore", "refinement", "all", "none"])

        self.cnn_model_label = QLabel("CNN Model:", self.settings_box)
        self.cnn_model_combo = QComboBox(self.settings_box)
        self.cnn_model_combo.addItems(["default", "fast", "crossdock_default2018", "dense"])
        self.cnn_model_combo.setToolTip(
            "Select 'fast' for single-model CNN scoring (~3-5x faster on CPU) or 'default' for the ensemble"
        )

        self.no_gpu_cb = QCheckBox("CPU only (--no_gpu)", self.settings_box)
        self.no_gpu_cb.setToolTip("Skip CUDA GPU initialization when running GNINA on CPU-only machines")

        self.cpu_spin = QSpinBox(self.settings_box)
        self.cpu_spin.setRange(1, max(1, (os.cpu_count() or 8) * 2))
        self.cpu_spin.setValue(max(1, self._config.vina.cpu))

        self.exh_spin = QSpinBox(self.settings_box)
        self.exh_spin.setRange(1, 64)
        self.exh_spin.setValue(max(1, self._config.vina.exhaustiveness))

        self.poses_spin = QSpinBox(self.settings_box)
        self.poses_spin.setRange(1, 50)
        self.poses_spin.setValue(max(1, self._config.vina.num_poses))

        self.seed_spin = QSpinBox(self.settings_box)
        self.seed_spin.setRange(0, 2147483647)
        self.seed_spin.setSpecialValueText("Random (0)")
        self.seed_spin.setToolTip("Random seed for reproducible docking (0 = random)")
        self.seed_spin.setValue(int(self._config.vina.seed) if self._config.vina.seed else 0)

        opts_row.addWidget(QLabel("Scoring:", self.settings_box))
        opts_row.addWidget(self.scoring_combo)
        opts_row.addWidget(self.cnn_label)
        opts_row.addWidget(self.cnn_combo)
        opts_row.addWidget(self.cnn_model_label)
        opts_row.addWidget(self.cnn_model_combo)
        opts_row.addWidget(self.no_gpu_cb)
        opts_row.addWidget(QLabel("CPU:", self.settings_box))
        opts_row.addWidget(self.cpu_spin)
        opts_row.addWidget(QLabel("Exhaustiveness:", self.settings_box))
        opts_row.addWidget(self.exh_spin)
        opts_row.addWidget(QLabel("Poses:", self.settings_box))
        opts_row.addWidget(self.poses_spin)
        opts_row.addWidget(QLabel("Seed:", self.settings_box))
        opts_row.addWidget(self.seed_spin)
        opts_row.addStretch(1)
        form.addRow("Parameters:", opts_row)

        root.addWidget(self.settings_box)

        self.workflow_tabs = QTabWidget(self)
        self.input_panel = InputPanel(self.workflow_tabs)
        self.grid_panel = GridPanel(self.workflow_tabs)
        self.grid_panel.set_tools(self._tools)
        self.docking_panel = DockingPanel(self.workflow_tabs)

        self.workflow_tabs.addTab(self.input_panel, "1. Project && Inputs")
        self.workflow_tabs.addTab(self.grid_panel, "2. Search Space")
        self.workflow_tabs.addTab(self.docking_panel, "3. Run && Progress")
        root.addWidget(self.workflow_tabs, 1)

        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        self.input_panel.project_created.connect(self.project_created.emit)
        self.input_panel.prepare_requested.connect(self.prepare_requested.emit)
        self.input_panel.log_message.connect(self.log_message.emit)
        self.grid_panel.boxes_ready.connect(self.boxes_ready.emit)
        self.grid_panel.log_message.connect(self.log_message.emit)
        self.docking_panel.start_docking_requested.connect(self.start_docking_requested.emit)
        self.docking_panel.rerun_failed_requested.connect(self.rerun_failed_requested.emit)
        self.docking_panel.cancel_requested.connect(self.cancel_requested.emit)

        self.refresh_availability(self._tools)

    def set_tools(self, tools: ToolRegistry) -> None:
        self._tools = tools
        self.grid_panel.set_tools(tools)
        self.refresh_availability(tools)

    def apply_theme(self, theme_name: str) -> None:
        from carbondock.gui.icons import svg_icon
        from carbondock.gui.theme import get_palette, normalize_theme

        resolved = normalize_theme(theme_name)
        p = get_palette(resolved)
        for idx, name in ((0, "folder"), (1, "grid"), (2, "play")):
            self.workflow_tabs.setTabIcon(idx, svg_icon(name, color=p["primary"], size=15, theme=resolved))
        self.input_panel.apply_theme(resolved)
        self.docking_panel.apply_theme(resolved)

    def refresh_availability(self, tools: ToolRegistry | None = None) -> bool:
        reg = tools or self._tools
        self._tools = reg
        self.grid_panel.set_tools(reg)

        check_smina = self._fixed_program in {None, DockingProgram.SMINA}
        check_gnina = self._fixed_program in {None, DockingProgram.GNINA}
        smina_bin = reg.find_executable("smina") if check_smina else None
        gnina_bin = reg.find_executable("gnina") if check_gnina else None

        prev_prog = self.current_program() if self.engine_combo.count() > 0 else None
        self._exec_paths.clear()
        self.engine_combo.blockSignals(True)
        self.engine_combo.clear()
        if check_smina and (smina_bin is not None or self._fixed_program == DockingProgram.SMINA):
            if smina_bin is not None:
                self._exec_paths[DockingProgram.SMINA] = smina_bin
            self.engine_combo.addItem("Smina", DockingProgram.SMINA)
        if check_gnina and (gnina_bin is not None or self._fixed_program == DockingProgram.GNINA):
            if gnina_bin is not None:
                self._exec_paths[DockingProgram.GNINA] = gnina_bin
            self.engine_combo.addItem("GNINA (CNN)", DockingProgram.GNINA)
        if self._fixed_program is None and prev_prog is not None:
            idx = self.engine_combo.findData(prev_prog)
            if idx < 0:
                idx = self.engine_combo.findData(prev_prog.value)
            if idx >= 0:
                self.engine_combo.setCurrentIndex(idx)
        self.engine_combo.setEnabled(self._fixed_program is None and self.engine_combo.count() > 1)
        self.engine_combo.blockSignals(False)

        available = bool(self._exec_paths)
        self._on_engine_changed()
        return available

    def current_program(self) -> DockingProgram:
        if self._fixed_program is not None:
            return self._fixed_program
        if self.engine_combo.count() == 0:
            return DockingProgram.SMINA
        raw = self.engine_combo.currentData()
        return raw if isinstance(raw, DockingProgram) else DockingProgram(str(raw))

    def current_cnn_scoring(self) -> str:
        return self.cnn_combo.currentText()

    def current_cnn_model(self) -> str:
        return self.cnn_model_combo.currentText()

    def current_no_gpu(self) -> bool:
        return self.no_gpu_cb.isChecked()

    def build_vina_config(self) -> VinaConfig:
        return VinaConfig(
            cpu=self.cpu_spin.value(),
            exhaustiveness=self.exh_spin.value(),
            num_poses=self.poses_spin.value(),
            scoring=self.scoring_combo.currentText(),
            seed=self.seed_spin.value() or None,
        )

    def apply_config(self, config: CarbonDockConfig) -> None:
        self._config = config
        self.cpu_spin.setValue(max(1, config.vina.cpu))
        self.exh_spin.setValue(max(1, config.vina.exhaustiveness))
        self.poses_spin.setValue(max(1, config.vina.num_poses))
        self.seed_spin.setValue(int(config.vina.seed) if config.vina.seed else 0)
        idx = self.scoring_combo.findText(config.vina.scoring)
        if idx >= 0:
            self.scoring_combo.setCurrentIndex(idx)

    def set_project(self, project: Project | None) -> None:
        if project is None:
            return
        idx = self.engine_combo.findData(project.program)
        if idx < 0:
            idx = self.engine_combo.findData(project.program.value)
        if idx >= 0:
            self.engine_combo.setCurrentIndex(idx)
        self.input_panel.set_project(project)
        self.grid_panel.sync_from_project(project)
        self.docking_panel.refresh_from_project(project)

    def reset(self) -> None:
        """Reinitialize all 3 workflow sub-panels for a fresh docking project."""
        self.input_panel.reset()
        self.grid_panel.reset()
        self.docking_panel.reset()
        self.workflow_tabs.setCurrentIndex(0)

    def _on_engine_changed(self) -> None:
        prog = self.current_program()
        is_gnina = prog == DockingProgram.GNINA
        self.cnn_label.setVisible(is_gnina)
        self.cnn_combo.setVisible(is_gnina)
        self.cnn_model_label.setVisible(is_gnina)
        self.cnn_model_combo.setVisible(is_gnina)
        self.no_gpu_cb.setVisible(is_gnina)
        self.input_panel.set_program(prog)

        if not self._exec_paths:
            missing_name = "gnina" if is_gnina else ("smina" if self._fixed_program == DockingProgram.SMINA else "smina or gnina")
            self.exec_label.setText(f"'{missing_name}' executable not found (locate in Environment tab)")
            return

        exe = self._exec_paths.get(prog)
        self.exec_label.setText(str(exe) if exe is not None else "NOT FOUND")
