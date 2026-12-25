"""Clean Start Lobby for choosing project folder and Basic (Autopilot) vs. Advanced (Workbench) mode."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingMode, Project
from carbondock.core.project_io import create_project_dirs, load_project, save_project
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, load_app_pixmap, normalize_theme, repolish


class StartLobbyWidget(QWidget):
    """Startup landing page: choose mode (Basic vs Advanced) and create/open a project."""

    project_created = Signal(object, str)  # (Project, "basic" | "advanced")
    project_opened = Signal(object, str, str)  # (Project, path_str, "basic" | "advanced")
    mode_preference_changed = Signal(str)  # "basic" | "advanced"

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("start_lobby")
        self._config = config
        self._theme = normalize_theme(config.ui.theme)
        self._selected_mode = "advanced" if config.ui.ui_mode == "advanced" else "basic"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        container = QWidget(scroll)
        container.setObjectName("scroll_body")
        outer_center = QHBoxLayout(container)
        outer_center.setContentsMargins(28, 24, 28, 24)
        outer_center.addStretch(1)

        inner = QWidget(container)
        inner.setMaximumWidth(960)
        inner.setMinimumWidth(680)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        # 1. Hero Banner
        self.hero_frame = QFrame(inner)
        self.hero_frame.setObjectName("lobby_hero")
        h_lay = QHBoxLayout(self.hero_frame)
        h_lay.setContentsMargins(24, 20, 24, 20)
        h_lay.setSpacing(16)

        self.logo_lbl = QLabel(self.hero_frame)
        pm = load_app_pixmap(54)
        if not pm.isNull():
            self.logo_lbl.setPixmap(pm)
        self.logo_lbl.setFixedSize(56, 56)
        self.logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(self.logo_lbl)

        hero_text_col = QVBoxLayout()
        hero_text_col.setSpacing(4)
        title_row = QHBoxLayout()
        self.hero_title = QLabel("CarbonDock", self.hero_frame)
        self.hero_title.setStyleSheet("font-size: 18pt; font-weight: 800;")
        self.hero_ver = QLabel(f"v{__version__}", self.hero_frame)
        self.hero_ver.setProperty("pill", "neutral")
        title_row.addWidget(self.hero_title)
        title_row.addWidget(self.hero_ver)
        title_row.addStretch(1)
        hero_text_col.addLayout(title_row)

        self.hero_subtitle = QLabel(
            "Local-First Medicinal Chemistry Docking & Analysis Workbench — choose your workflow mode and project folder to begin.",
            self.hero_frame,
        )
        self.hero_subtitle.setWordWrap(True)
        hero_text_col.addWidget(self.hero_subtitle)
        h_lay.addLayout(hero_text_col, 1)
        layout.addWidget(self.hero_frame)

        # 2. Choose Workflow Mode
        mode_hdr = QLabel("1. Choose Interface Mode", inner)
        mode_hdr.setProperty("role", "section_title")
        layout.addWidget(mode_hdr)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(14)

        self.basic_card = QPushButton(inner)
        self.basic_card.setObjectName("lobby_mode_basic")
        self.basic_card.setCheckable(True)
        self.basic_card.setCursor(Qt.CursorShape.PointingHandCursor)
        self.basic_card.setMinimumHeight(112)
        bc_lay = QVBoxLayout(self.basic_card)
        bc_lay.setContentsMargins(16, 14, 16, 14)
        bc_lay.setSpacing(4)
        self.basic_title_lbl = QLabel("Basic — Autopilot", self.basic_card)
        self.basic_title_lbl.setStyleSheet("font-size: 12pt; font-weight: 700; background: transparent;")
        self.basic_badge_lbl = QLabel("Recommended for bench medicinal chemists", self.basic_card)
        self.basic_badge_lbl.setProperty("role", "muted")
        self.basic_badge_lbl.setStyleSheet("background: transparent;")
        self.basic_desc_lbl = QLabel(
            "3-screen guided workflow: auto co-crystal pocket detection (with online ligand name lookup), "
            "auditable presets, 6-Dimension Evidence Profile, and toggleable 3D view.",
            self.basic_card,
        )
        self.basic_desc_lbl.setWordWrap(True)
        self.basic_desc_lbl.setStyleSheet("background: transparent;")
        bc_lay.addWidget(self.basic_title_lbl)
        bc_lay.addWidget(self.basic_badge_lbl)
        bc_lay.addWidget(self.basic_desc_lbl)
        bc_lay.addStretch(1)

        self.advanced_card = QPushButton(inner)
        self.advanced_card.setObjectName("lobby_mode_advanced")
        self.advanced_card.setCheckable(True)
        self.advanced_card.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced_card.setMinimumHeight(112)
        ac_lay = QVBoxLayout(self.advanced_card)
        ac_lay.setContentsMargins(16, 14, 16, 14)
        ac_lay.setSpacing(4)
        self.adv_title_lbl = QLabel("Advanced — 8-Step Workbench", self.advanced_card)
        self.adv_title_lbl.setStyleSheet("font-size: 12pt; font-weight: 700; background: transparent;")
        self.adv_badge_lbl = QLabel("Full computational control & tuning", self.advanced_card)
        self.adv_badge_lbl.setProperty("role", "muted")
        self.adv_badge_lbl.setStyleSheet("background: transparent;")
        self.adv_desc_lbl = QLabel(
            "Complete 8-step guided pipeline with per-step settings, multi-engine consensus docking, "
            "manual pocket/curation controls, and always-visible offline 3Dmol.js viewer.",
            self.advanced_card,
        )
        self.adv_desc_lbl.setWordWrap(True)
        self.adv_desc_lbl.setStyleSheet("background: transparent;")
        ac_lay.addWidget(self.adv_title_lbl)
        ac_lay.addWidget(self.adv_badge_lbl)
        ac_lay.addWidget(self.adv_desc_lbl)
        ac_lay.addStretch(1)

        mode_row.addWidget(self.basic_card, 1)
        mode_row.addWidget(self.advanced_card, 1)
        layout.addLayout(mode_row)

        # 3. Create or Open Project
        proj_hdr = QLabel("2. Create or Open Project", inner)
        proj_hdr.setProperty("role", "section_title")
        layout.addWidget(proj_hdr)

        proj_row = QHBoxLayout()
        proj_row.setSpacing(14)

        # Left card: New Project
        self.new_card = QFrame(inner)
        self.new_card.setObjectName("lobby_new_card")
        nc_lay = QVBoxLayout(self.new_card)
        nc_lay.setContentsMargins(18, 16, 18, 16)
        nc_lay.setSpacing(10)

        new_title = QLabel("New Project", self.new_card)
        new_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
        nc_lay.addWidget(new_title)

        nc_lay.addWidget(QLabel("Project Name:", self.new_card))
        self.project_name_edit = QLineEdit("docking_study", self.new_card)
        self.project_name_edit.setObjectName("lobby_project_name")
        self.project_name_edit.setPlaceholderText("e.g. egfr_series")
        nc_lay.addWidget(self.project_name_edit)

        nc_lay.addWidget(QLabel("Parent Folder:", self.new_card))
        loc_row = QHBoxLayout()
        default_dir = config.project.default_directory or str(Path.home() / "CarbonDock_Projects")
        self.location_edit = QLineEdit(default_dir, self.new_card)
        self.location_edit.setObjectName("lobby_project_location")
        self.browse_dir_btn = QPushButton("Browse…", self.new_card)
        self.browse_dir_btn.setObjectName("lobby_btn_browse_dir")
        loc_row.addWidget(self.location_edit, 1)
        loc_row.addWidget(self.browse_dir_btn)
        nc_lay.addLayout(loc_row)

        nc_lay.addStretch(1)
        self.create_btn = QPushButton("Create && Launch →", self.new_card)
        self.create_btn.setObjectName("lobby_btn_new_project")
        self.create_btn.setProperty("variant", "primary")
        self.create_btn.setMinimumHeight(38)
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        nc_lay.addWidget(self.create_btn)

        # Right card: Open & Recent Projects
        self.open_card = QFrame(inner)
        self.open_card.setObjectName("lobby_open_card")
        oc_lay = QVBoxLayout(self.open_card)
        oc_lay.setContentsMargins(18, 16, 18, 16)
        oc_lay.setSpacing(10)

        open_title = QLabel("Open Existing or Recent", self.open_card)
        open_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
        oc_lay.addWidget(open_title)

        self.open_btn = QPushButton("Open Project File / Folder…", self.open_card)
        self.open_btn.setObjectName("lobby_btn_open_project")
        self.open_btn.setMinimumHeight(34)
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        oc_lay.addWidget(self.open_btn)

        recent_lbl = QLabel("Recent Projects:", self.open_card)
        recent_lbl.setProperty("role", "muted")
        oc_lay.addWidget(recent_lbl)

        self.recent_list = QListWidget(self.open_card)
        self.recent_list.setObjectName("lobby_recent_list")
        self.recent_list.setMinimumHeight(110)
        oc_lay.addWidget(self.recent_list, 1)

        self.open_recent_btn = QPushButton("Open Selected", self.open_card)
        self.open_recent_btn.setObjectName("lobby_btn_open_recent")
        self.open_recent_btn.setEnabled(False)
        oc_lay.addWidget(self.open_recent_btn)

        proj_row.addWidget(self.new_card, 1)
        proj_row.addWidget(self.open_card, 1)
        layout.addLayout(proj_row)

        note_lbl = QLabel(
            "You can switch between Basic and Advanced modes anytime in the top header without losing project data.",
            inner,
        )
        note_lbl.setProperty("role", "muted")
        note_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(note_lbl)

        layout.addStretch(1)
        outer_center.addWidget(inner, 4)
        outer_center.addStretch(1)
        scroll.setWidget(container)
        outer.addWidget(scroll)

        # Wire events
        self.basic_card.clicked.connect(lambda: self._on_mode_clicked("basic"))
        self.advanced_card.clicked.connect(lambda: self._on_mode_clicked("advanced"))
        self.browse_dir_btn.clicked.connect(self._browse_parent_dir)
        self.create_btn.clicked.connect(self._create_project)
        self.open_btn.clicked.connect(self._open_project_dialog)
        self.open_recent_btn.clicked.connect(self._open_selected_recent)
        self.recent_list.itemSelectionChanged.connect(
            lambda: self.open_recent_btn.setEnabled(bool(self.recent_list.currentItem()))
        )
        self.recent_list.itemDoubleClicked.connect(lambda _item: self._open_selected_recent())

        self.set_recent_projects(config.ui.recent_projects)
        self.set_selected_mode(self._selected_mode)
        self.apply_theme(self._theme)

    def selected_mode(self) -> str:
        return self._selected_mode

    def set_selected_mode(self, mode: str) -> None:
        self._selected_mode = "advanced" if str(mode).lower() == "advanced" else "basic"
        self.basic_card.blockSignals(True)
        self.advanced_card.blockSignals(True)
        self.basic_card.setChecked(self._selected_mode == "basic")
        self.advanced_card.setChecked(self._selected_mode == "advanced")
        self.basic_card.blockSignals(False)
        self.advanced_card.blockSignals(False)
        self._style_cards()

    def _on_mode_clicked(self, mode: str) -> None:
        self.set_selected_mode(mode)
        self.mode_preference_changed.emit(self._selected_mode)

    def set_recent_projects(self, paths: list[str]) -> None:
        self.recent_list.clear()
        for raw in paths:
            p = Path(raw)
            label = f"{p.parent.name} — {p.name}" if p.name in {"project.carbondock.json"} else p.name
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(p))
            item.setToolTip(str(p))
            self.recent_list.addItem(item)
        self.open_recent_btn.setEnabled(False)

    def apply_config(self, config: CarbonDockConfig) -> None:
        self._config = config
        if config.project.default_directory and not self.location_edit.text().strip():
            self.location_edit.setText(config.project.default_directory)
        self.set_recent_projects(config.ui.recent_projects)

    def _style_cards(self) -> None:
        p = get_palette(self._theme)
        self.hero_frame.setStyleSheet(
            f"QFrame#lobby_hero {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            f"stop:0 {p['hero_start']}, stop:1 {p['hero_end']}); border-radius: 12px; border: none; }}"
        )
        self.hero_title.setStyleSheet(f"font-size: 18pt; font-weight: 800; color: {p['hero_text']}; background: transparent;")
        self.hero_subtitle.setStyleSheet(f"font-size: 9.8pt; color: {p['hero_muted']}; background: transparent;")

        def _mode_qss(obj_name: str, active: bool) -> str:
            border_c = p["primary"] if active else p["border"]
            bg_c = p["selection_bg"] if active else p["surface_bg"]
            bw = "2px" if active else "1px"
            return (
                f"QPushButton#{obj_name} {{ background: {bg_c}; border: {bw} solid {border_c}; "
                f"border-radius: 10px; text-align: left; }}"
                f"QPushButton#{obj_name}:hover {{ border: 2px solid {p['primary_hover']}; }}"
            )

        self.basic_card.setStyleSheet(_mode_qss("lobby_mode_basic", self._selected_mode == "basic"))
        self.advanced_card.setStyleSheet(_mode_qss("lobby_mode_advanced", self._selected_mode == "advanced"))
        self.basic_title_lbl.setStyleSheet(f"font-size: 12pt; font-weight: 700; color: {p['text']}; background: transparent;")
        self.adv_title_lbl.setStyleSheet(f"font-size: 12pt; font-weight: 700; color: {p['text']}; background: transparent;")
        self.basic_desc_lbl.setStyleSheet(f"color: {p['muted']}; background: transparent;")
        self.adv_desc_lbl.setStyleSheet(f"color: {p['muted']}; background: transparent;")

        card_qss = f"background: {p['surface_bg']}; border: 1px solid {p['border']}; border-radius: 10px;"
        self.new_card.setStyleSheet(f"QFrame#lobby_new_card {{ {card_qss} }}")
        self.open_card.setStyleSheet(f"QFrame#lobby_open_card {{ {card_qss} }}")
        repolish(self.basic_card)
        repolish(self.advanced_card)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.browse_dir_btn.setIcon(svg_icon("folder", color=p["muted"], size=14, theme=self._theme))
        self.open_btn.setIcon(svg_icon("folder", color=p["primary"], size=14, theme=self._theme))
        self._style_cards()

    def _browse_parent_dir(self) -> None:
        start = self.location_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Select Project Parent Folder", start)
        if chosen:
            self.location_edit.setText(chosen)

    def _create_project(self) -> None:
        name = self.project_name_edit.text().strip()
        loc = self.location_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Project Name Required", "Please enter a project name.")
            return
        if not loc:
            QMessageBox.warning(self, "Folder Required", "Please choose a parent folder for the project.")
            return
        try:
            default_mode = DockingMode(self._config.project.default_mode)
        except ValueError:
            default_mode = DockingMode.BATCH
        proj = Project(
            name=name,
            location=Path(loc).expanduser(),
            mode=default_mode,
            ph=float(self._config.project.default_ph),
        )
        try:
            create_project_dirs(proj, rename_existing=self._config.project.rename_on_collision)
            save_project(proj)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Failed to Create Project", str(exc))
            return
        self.project_created.emit(proj, self._selected_mode)

    def _open_project_dialog(self) -> None:
        start = self.location_edit.text().strip() or str(Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Open CarbonDock Project",
            start,
            "CarbonDock Projects (project.carbondock.json *.cdock *.json);;All Files (*)",
        )
        if not chosen:
            return
        self._load_and_emit(Path(chosen))

    def _open_selected_recent(self) -> None:
        item = self.recent_list.currentItem()
        if item is None:
            return
        raw = item.data(Qt.ItemDataRole.UserRole)
        if raw:
            self._load_and_emit(Path(str(raw)))

    def _load_and_emit(self, path: Path) -> None:
        if path.is_dir():
            cand = path / "project.carbondock.json"
            if cand.is_file():
                path = cand
        if not path.is_file():
            QMessageBox.warning(self, "Project Not Found", f"Project file does not exist:\n{path}")
            return
        try:
            proj = load_project(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Failed to Open Project", str(exc))
            return
        self.project_opened.emit(proj, str(path), self._selected_mode)
