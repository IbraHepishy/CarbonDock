"""Step 1 — Project creation, opening existing manifests, and recent projects."""

from __future__ import annotations

from pathlib import Path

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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingMode, DockingProgram, Project
from carbondock.core.project_io import create_project_dirs, save_project
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.shell.step_settings import CollapsibleSettingsPanel
from carbondock.gui.theme import get_palette, normalize_theme


class ProjectStepWidget(QWidget):
    """Step 1: Create a new docking project or open an existing project.carbondock.json."""

    project_created = Signal(object)  # Project
    open_project_requested = Signal(str)
    config_default_saved = Signal(object)  # CarbonDockConfig
    log_message = Signal(str, str)

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step1_project")
        self._config = config
        self._project: Project | None = None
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
        layout.setSpacing(14)

        title = QLabel("1. Project Setup", body)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Create a new workspace directory or open an existing project.carbondock.json manifest.",
            body,
        )
        subtitle.setProperty("role", "muted")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Create New Project Card
        create_box = QGroupBox("Create New Project", body)
        form = QFormLayout(create_box)
        form.setSpacing(10)

        self.name_edit = QLineEdit("Project_Docking", create_box)
        self.name_edit.setObjectName("step1_name_edit")
        form.addRow("Project Name:", self.name_edit)

        loc_row = QHBoxLayout()
        self.location_edit = QLineEdit(str(Path.home()), create_box)
        self.location_edit.setObjectName("step1_location_edit")
        self.browse_loc_btn = QPushButton("Browse...", create_box)
        self.browse_loc_btn.setObjectName("step1_btn_browse")
        loc_row.addWidget(self.location_edit, 1)
        loc_row.addWidget(self.browse_loc_btn)
        form.addRow("Parent Folder:", loc_row)

        mode_row = QHBoxLayout()
        self.mode_combo = QComboBox(create_box)
        self.mode_combo.setObjectName("step1_mode_combo")
        self.mode_combo.addItem("Batch Series Docking (Recommended)", DockingMode.BATCH)
        self.mode_combo.addItem("Simple Docking (Single Ligand)", DockingMode.SIMPLE)
        self.mode_combo.addItem("Off-Target Selectivity", DockingMode.OFF_TARGET)
        self.mode_combo.addItem("Scoring Only", DockingMode.SCORING)
        self.ph_spin = QDoubleSpinBox(create_box)
        self.ph_spin.setObjectName("step1_ph_spin")
        self.ph_spin.setRange(0.0, 14.0)
        self.ph_spin.setSingleStep(0.1)
        self.ph_spin.setValue(7.4)
        mode_row.addWidget(self.mode_combo, 2)
        mode_row.addWidget(QLabel("Physiological pH:", create_box))
        mode_row.addWidget(self.ph_spin)
        form.addRow("Workflow Mode:", mode_row)

        action_row = QHBoxLayout()
        self.create_btn = QPushButton("Create Project", create_box)
        self.create_btn.setObjectName("step1_btn_create")
        self.create_btn.setProperty("variant", "primary")
        self.create_btn.setMinimumHeight(34)
        self.status_lbl = QLabel("No project active yet.", create_box)
        self.status_lbl.setProperty("role", "muted")
        action_row.addWidget(self.create_btn)
        action_row.addWidget(self.status_lbl, 1)
        form.addRow("", action_row)

        layout.addWidget(create_box)

        # Open Existing & Recent Projects
        open_box = QGroupBox("Open Existing Project", body)
        open_lay = QVBoxLayout(open_box)
        open_lay.setSpacing(10)

        open_row = QHBoxLayout()
        self.open_btn = QPushButton("Open project.carbondock.json...", open_box)
        self.open_btn.setObjectName("step1_btn_open")
        self.open_btn.setMinimumHeight(34)
        open_row.addWidget(self.open_btn)
        open_row.addStretch(1)
        open_lay.addLayout(open_row)

        recent_hdr = QLabel("Recent Projects:", open_box)
        recent_hdr.setProperty("role", "section_title")
        open_lay.addWidget(recent_hdr)

        self.recent_frame = QFrame(open_box)
        self.recent_frame.setProperty("strip", True)
        self.recent_layout = QHBoxLayout(self.recent_frame)
        self.recent_layout.setContentsMargins(10, 8, 10, 8)
        self.recent_layout.setSpacing(8)
        open_lay.addWidget(self.recent_frame)

        layout.addWidget(open_box)

        # Per-Step Collapsible Settings
        self.settings_panel = CollapsibleSettingsPanel("Step 1 Settings — Project Defaults", body)
        sf = QFormLayout()
        self.default_ph_spin = QDoubleSpinBox(self.settings_panel.body_widget)
        self.default_ph_spin.setObjectName("step1_default_ph_spin")
        self.default_ph_spin.setRange(0.0, 14.0)
        self.default_ph_spin.setSingleStep(0.1)
        self.default_ph_spin.setValue(7.4)
        self.rename_collision_cb = QCheckBox(
            "Timestamp-backup existing project folder on name collision",
            self.settings_panel.body_widget,
        )
        self.rename_collision_cb.setChecked(True)
        sf.addRow("Default pH:", self.default_ph_spin)
        sf.addRow(self.rename_collision_cb)
        self.settings_panel.body_layout.addLayout(sf)
        layout.addWidget(self.settings_panel)

        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        self.browse_loc_btn.clicked.connect(self._browse_location)
        self.create_btn.clicked.connect(self._create_project)
        self.open_btn.clicked.connect(self._open_project_dialog)
        self.default_ph_spin.valueChanged.connect(lambda v: self.ph_spin.setValue(v))
        self.settings_panel.save_as_default_requested.connect(self._save_as_default)
        self.settings_panel.reset_to_default_requested.connect(self._reset_to_default)

        self.apply_config(self._config)
        self.apply_theme("light")

    def apply_config(self, cfg: CarbonDockConfig) -> None:
        self._config = cfg
        self.default_ph_spin.setValue(cfg.project.default_ph)
        self.rename_collision_cb.setChecked(cfg.project.rename_on_collision)
        if self._project is None:
            self.ph_spin.setValue(cfg.project.default_ph)
            idx_m = self.mode_combo.findData(DockingMode(cfg.project.default_mode)) if cfg.project.default_mode in {m.value for m in DockingMode} else -1
            if idx_m >= 0:
                self.mode_combo.setCurrentIndex(idx_m)
            if cfg.project.default_directory:
                self.location_edit.setText(cfg.project.default_directory)
        self.set_recent_projects(cfg.ui.recent_projects)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.browse_loc_btn.setIcon(svg_icon("folder", color=p["text"], size=14, theme=self._theme))
        self.open_btn.setIcon(svg_icon("folder", color=p["primary"], size=14, theme=self._theme))
        self.create_btn.setIcon(svg_icon("check", color=p["primary_text"], size=14, theme=self._theme))
        self.settings_panel.apply_theme(self._theme)

    def set_recent_projects(self, paths: list[str]) -> None:
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        valid = [p for p in paths if p][:6]
        if not valid:
            lbl = QLabel("No recent projects yet — create or open a project to populate quick links.", self.recent_frame)
            lbl.setProperty("role", "muted")
            self.recent_layout.addWidget(lbl)
            self.recent_layout.addStretch(1)
            return
        for p_str in valid:
            p = Path(p_str)
            if p.name.lower() == "project.carbondock.json" and p.parent.name:
                chip_label = p.parent.name
            elif p.suffix.lower() == ".cdock":
                chip_label = p.stem
            else:
                chip_label = p.name or p_str
            btn = QPushButton(chip_label, self.recent_frame)
            btn.setProperty("pill", "recent")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(str(p))
            btn.clicked.connect(lambda _checked=False, target=str(p): self.open_project_requested.emit(target))
            self.recent_layout.addWidget(btn)
        self.recent_layout.addStretch(1)

    def set_project(self, project: Project | None) -> None:
        self._project = project
        if project is None:
            self.status_lbl.setText("No project active yet.")
            return
        self.name_edit.setText(project.name)
        self.location_edit.setText(str(project.location))
        self.ph_spin.setValue(project.ph)
        idx = self.mode_combo.findData(project.mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.status_lbl.setText(f"Active: {project.work_dir}")

    def current_mode(self) -> DockingMode:
        raw = self.mode_combo.currentData()
        return raw if isinstance(raw, DockingMode) else DockingMode(str(raw))

    def _browse_location(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Parent Directory", self.location_edit.text())
        if folder:
            self.location_edit.setText(folder)

    def _open_project_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open CarbonDock Project",
            self.location_edit.text(),
            "CarbonDock Projects (*.cdock *.carbondock.json *.json);;All Files (*)",
        )
        if path_str:
            self.open_project_requested.emit(path_str)

    def _create_project(self) -> None:
        name = self.name_edit.text().strip() or "Project_Docking"
        loc = Path(self.location_edit.text().strip() or str(Path.home()))
        mode = self.current_mode()
        proj = Project(
            name=name,
            location=loc,
            program=DockingProgram.VINA,
            mode=mode,
            ph=self.ph_spin.value(),
        )
        proj.step_settings["step1"] = {
            "default_ph": self.default_ph_spin.value(),
            "rename_existing": self.rename_collision_cb.isChecked(),
        }
        rename_existing = self.rename_collision_cb.isChecked()
        if proj.work_dir.exists():
            reply = QMessageBox.question(
                self,
                "Existing Directory",
                f"'{proj.work_dir}' already exists. "
                + (
                    "Backup existing folder with a timestamp and create new?"
                    if rename_existing
                    else "Overwrite? (Select No to cancel.)"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        create_project_dirs(proj, rename_existing=True)
        save_project(proj)
        self.set_project(proj)
        self.log_message.emit("success", f"Created project directory: {proj.work_dir}")
        self.project_created.emit(proj)

    def _save_as_default(self) -> None:
        self._config.project.default_ph = self.default_ph_spin.value()
        self._config.project.default_mode = self.current_mode().value
        self._config.project.rename_on_collision = self.rename_collision_cb.isChecked()
        self._config.project.default_directory = self.location_edit.text().strip()
        if self._project is not None:
            self._project.step_settings["step1"] = {
                "default_ph": self.default_ph_spin.value(),
                "rename_existing": self.rename_collision_cb.isChecked(),
            }
        self._config.save()
        self.config_default_saved.emit(self._config)
        self.log_message.emit("info", "Saved Step 1 defaults to config.json.")

    def _reset_to_default(self) -> None:
        self.default_ph_spin.setValue(self._config.project.default_ph)
        self.ph_spin.setValue(self._config.project.default_ph)
        self.rename_collision_cb.setChecked(self._config.project.rename_on_collision)

    def reset(self) -> None:
        self._project = None
        self.name_edit.setText("Project_Docking")
        self.ph_spin.setValue(self.default_ph_spin.value())
        idx = self.mode_combo.findData(DockingMode.BATCH)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.status_lbl.setText("No project active yet.")
