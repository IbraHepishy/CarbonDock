"""Start Lobby: Stitch-aligned mode card buttons, 2-column launcher, Recent Projects table, async load."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.pdb_fetch import extract_pdb_hetnam
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingMode, Project
from carbondock.core.project_io import create_project_dirs, load_project, save_project
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish
from carbondock.gui.workers import FunctionWorker

_MODE_LABELS: dict[str, str] = {
    "basic": "Basic — Autopilot",
    "advanced": "Advanced — Workbench",
}


class _ModeCardButton(QPushButton):
    """Clickable mode card button displaying icon, title, audience tag, and description below."""

    def __init__(
        self,
        title: str,
        tag: str,
        description: str,
        icon_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._theme = "light"
        self.setCheckable(True)
        self.setProperty("mode_card", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.icon_lbl = QLabel(self)
        self.icon_lbl.setFixedSize(18, 18)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hdr.addWidget(self.icon_lbl)

        self.title_lbl = QLabel(title, self)
        self.title_lbl.setProperty("role", "mode_card_title")
        self.title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hdr.addWidget(self.title_lbl)
        hdr.addStretch(1)

        self.tag_lbl = QLabel(tag, self)
        self.tag_lbl.setProperty("pill", "mode_tag")
        self.tag_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hdr.addWidget(self.tag_lbl)
        lay.addLayout(hdr)

        self.desc_lbl = QLabel(description, self)
        self.desc_lbl.setProperty("role", "mode_card_desc")
        self.desc_lbl.setWordWrap(True)
        self.desc_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.desc_lbl)

        self.toggled.connect(self._refresh_visuals)
        self.apply_theme("light")

    def sizeHint(self) -> QSize:
        lay = self.layout()
        if lay is not None:
            sh = lay.sizeHint()
            return QSize(max(260, sh.width()), max(88, sh.height()))
        return QSize(320, 88)

    def minimumSizeHint(self) -> QSize:
        lay = self.layout()
        if lay is not None:
            mh = lay.minimumSize()
            return QSize(max(240, mh.width()), max(84, mh.height()))
        return QSize(240, 84)

    def _refresh_visuals(self) -> None:
        checked = self.isChecked()
        self.tag_lbl.setProperty("pill", "mode_tag_active" if checked else "mode_tag")
        repolish(self.tag_lbl)
        p = get_palette(self._theme)
        icon_col = p["primary"] if checked else p["muted"]
        self.icon_lbl.setPixmap(svg_icon(self._icon_name, color=icon_col, size=17, theme=self._theme).pixmap(17, 17))
        repolish(self)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self._refresh_visuals()


class StartLobbyWidget(QWidget):
    """Startup landing page matching the approved Stitch layout (zero inline QSS)."""

    project_created = Signal(object, str)  # (Project, "basic" | "advanced")
    project_opened = Signal(object, str, str)  # (Project, path_str, "basic" | "advanced")
    mode_preference_changed = Signal(str)  # "basic" | "advanced"
    guided_example_requested = Signal()
    tutorials_guide_requested = Signal()

    def __init__(self, config: CarbonDockConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("start_lobby")
        self._config = config
        self._theme = normalize_theme(config.ui.theme)
        self._selected_mode = "advanced" if config.ui.ui_mode == "advanced" else "basic"
        self._recent_paths: list[str] = []
        self._recent_meta_cache: dict[tuple[str, int], dict[str, str]] = {}
        self._recent_mode_filter = "all"
        self._active_workers: set[FunctionWorker] = set()
        self._cursor_overridden = False
        self._loading = False
        self._thread_pool = QThreadPool.globalInstance()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Scrollable main workspace body
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        container = QWidget(scroll)
        container.setObjectName("scroll_body")
        center_row = QHBoxLayout(container)
        center_row.setContentsMargins(28, 22, 28, 16)
        center_row.addStretch(1)

        inner = QWidget(container)
        inner.setMaximumWidth(1160)
        inner.setMinimumWidth(780)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(20)

        # 1. Top Prominent Section — Interface Mode Card Buttons (title + description below)
        mode_section = QVBoxLayout()
        mode_section.setSpacing(10)

        mode_hdr = QHBoxLayout()
        mode_hdr.setSpacing(12)
        mode_h1 = QLabel("1. Choose Interface Mode", inner)
        mode_h1.setProperty("role", "lobby_section_h1")
        mode_hdr.addWidget(mode_h1)
        mode_sub = QLabel(
            "Two interfaces over one shared local computational engine · Switchable anytime",
            inner,
        )
        mode_sub.setProperty("role", "muted")
        mode_hdr.addWidget(mode_sub, 1)
        mode_section.addLayout(mode_hdr)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)

        self.basic_card = _ModeCardButton(
            "Basic — Autopilot",
            "Bench Chemists",
            "Guided receptor loading, SMILES drop, and 3 validated presets without exposed engine parameters.",
            "sparkles",
            inner,
        )
        self.basic_card.setObjectName("lobby_mode_basic")

        self.advanced_card = _ModeCardButton(
            "Advanced — Workbench",
            "Computational Chemists",
            "Full 8-stage pipeline control, multi-engine consensus matrix, PLIP/ProLIF interactions, and 3Dmol.js viewport.",
            "sliders",
            inner,
        )
        self.advanced_card.setObjectName("lobby_mode_advanced")

        cards_row.addWidget(self.basic_card, 1)
        cards_row.addWidget(self.advanced_card, 1)
        mode_section.addLayout(cards_row)
        layout.addLayout(mode_section)

        # Non-blocking loading indicator banner (hidden unless opening/creating a project)
        self.loading_bar_frame = QFrame(inner)
        self.loading_bar_frame.setObjectName("lobby_loading_banner")
        self.loading_bar_frame.setProperty("loading_banner", True)
        self.loading_bar_frame.hide()
        lb_lay = QHBoxLayout(self.loading_bar_frame)
        lb_lay.setContentsMargins(14, 8, 14, 8)
        lb_lay.setSpacing(12)
        self.loading_label = QLabel("Opening project…", self.loading_bar_frame)
        self.loading_label.setProperty("role", "step_title")
        lb_lay.addWidget(self.loading_label, 1)
        self.loading_progress = QProgressBar(self.loading_bar_frame)
        self.loading_progress.setRange(0, 0)
        self.loading_progress.setTextVisible(False)
        self.loading_progress.setFixedHeight(8)
        self.loading_progress.setFixedWidth(180)
        lb_lay.addWidget(self.loading_progress)
        layout.addWidget(self.loading_bar_frame)

        # 2. Middle 5:7 Split — Open or Create Project | Searchable Recent Projects Table
        mid_row = QHBoxLayout()
        mid_row.setSpacing(20)

        # Left column (stretch=5): Section heading + Folder Card + Contextual Launch Button
        left_col = QVBoxLayout()
        left_col.setSpacing(12)

        sec2_h1 = QLabel("2. Open or Create Project", inner)
        sec2_h1.setProperty("role", "lobby_section_h1")
        left_col.addWidget(sec2_h1)

        sec2_sub = QLabel(
            "Select a recent docking campaign on the right, or initialize a new local project directory.",
            inner,
        )
        sec2_sub.setProperty("role", "muted")
        sec2_sub.setWordWrap(True)
        left_col.addWidget(sec2_sub)

        self.new_card = QFrame(inner)
        self.new_card.setObjectName("lobby_new_card")
        self.new_card.setProperty("surface", "card")
        nc_lay = QVBoxLayout(self.new_card)
        nc_lay.setContentsMargins(16, 14, 16, 14)
        nc_lay.setSpacing(10)

        nc_lay.addWidget(QLabel("Project Name:", self.new_card))
        self.project_name_edit = QLineEdit("docking_study", self.new_card)
        self.project_name_edit.setObjectName("lobby_project_name")
        self.project_name_edit.setPlaceholderText("e.g. egfr_series")
        nc_lay.addWidget(self.project_name_edit)

        ws_hdr = QHBoxLayout()
        ws_lbl = QLabel("Workspace Directory:", self.new_card)
        ws_lbl.setProperty("role", "muted")
        ws_hdr.addWidget(ws_lbl)
        ws_hdr.addStretch(1)
        nc_lay.addLayout(ws_hdr)

        loc_row = QHBoxLayout()
        loc_row.setSpacing(6)
        default_dir = config.project.default_directory or str(Path.home() / "CarbonDock_Projects")
        self.location_edit = QLineEdit(default_dir, self.new_card)
        self.location_edit.setObjectName("lobby_project_location")
        self.location_edit.setProperty("mono", True)
        self.location_edit.setCursorPosition(0)
        self.browse_dir_btn = QPushButton("Browse…", self.new_card)
        self.browse_dir_btn.setObjectName("lobby_btn_browse_dir")
        loc_row.addWidget(self.location_edit, 1)
        loc_row.addWidget(self.browse_dir_btn)
        nc_lay.addLayout(loc_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.create_btn = QPushButton("New Project Folder", self.new_card)
        self.create_btn.setObjectName("lobby_btn_new_project")
        self.create_btn.setProperty("variant", "primary")
        self.create_btn.setMinimumHeight(34)
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.open_btn = QPushButton("Open Existing", self.new_card)
        self.open_btn.setObjectName("lobby_btn_open_project")
        self.open_btn.setMinimumHeight(34)
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        btn_row.addWidget(self.create_btn, 1)
        btn_row.addWidget(self.open_btn, 1)
        nc_lay.addLayout(btn_row)
        left_col.addWidget(self.new_card)

        self.open_recent_btn = QPushButton(f"Select a recent project to open in {_MODE_LABELS[self._selected_mode]}", inner)
        self.open_recent_btn.setObjectName("lobby_btn_open_recent")
        self.open_recent_btn.setProperty("variant", "primary")
        self.open_recent_btn.setMinimumHeight(38)
        self.open_recent_btn.setEnabled(False)
        self.open_recent_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        left_col.addWidget(self.open_recent_btn)

        left_col.addStretch(1)
        mid_row.addLayout(left_col, 5)

        # Right column (stretch=7): Searchable & Filterable Recent Projects Table
        self.open_card = QFrame(inner)
        self.open_card.setObjectName("lobby_open_card")
        self.open_card.setProperty("surface", "card")
        oc_lay = QVBoxLayout(self.open_card)
        oc_lay.setContentsMargins(0, 0, 0, 0)
        oc_lay.setSpacing(0)

        rc_hdr = QHBoxLayout()
        rc_hdr.setContentsMargins(16, 12, 16, 10)
        rc_hdr.setSpacing(8)

        open_title = QLabel("Recent Projects", self.open_card)
        open_title.setProperty("role", "lobby_section_h1")
        rc_hdr.addWidget(open_title)

        self.recent_count_lbl = QLabel("0", self.open_card)
        self.recent_count_lbl.setProperty("pill", "neutral")
        self.recent_count_lbl.setProperty("mono", True)
        rc_hdr.addWidget(self.recent_count_lbl)
        rc_hdr.addStretch(1)

        filter_box = QFrame(self.open_card)
        filter_box.setProperty("filter_group", True)
        fb_lay = QHBoxLayout(filter_box)
        fb_lay.setContentsMargins(2, 2, 2, 2)
        fb_lay.setSpacing(2)

        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        self.filter_all_btn = QPushButton("All", filter_box)
        self.filter_basic_btn = QPushButton("Basic", filter_box)
        self.filter_adv_btn = QPushButton("Advanced", filter_box)
        for key, btn in (
            ("all", self.filter_all_btn),
            ("basic", self.filter_basic_btn),
            ("advanced", self.filter_adv_btn),
        ):
            btn.setObjectName(f"lobby_filter_{key}")
            btn.setProperty("filter_chip", True)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._filter_group.addButton(btn)
            fb_lay.addWidget(btn)
        self.filter_all_btn.setChecked(True)
        rc_hdr.addWidget(filter_box)

        self.recent_search_edit = QLineEdit(self.open_card)
        self.recent_search_edit.setObjectName("lobby_recent_search")
        self.recent_search_edit.setPlaceholderText("Search project or PDB…")
        self.recent_search_edit.setClearButtonEnabled(True)
        self.recent_search_edit.setMinimumWidth(160)
        self.recent_search_edit.setMaximumWidth(210)
        rc_hdr.addWidget(self.recent_search_edit)
        oc_lay.addLayout(rc_hdr)

        self.recent_table = QTableWidget(0, 5, self.open_card)
        self.recent_table.setObjectName("lobby_recent_table")
        self.recent_table.setHorizontalHeaderLabels(["Project Name", "Target PDB", "Last Mode", "Ligands", "Date"])
        self.recent_table.verticalHeader().setVisible(False)
        self.recent_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.recent_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.recent_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.recent_table.setShowGrid(False)
        self.recent_table.setAlternatingRowColors(True)
        self.recent_table.setMinimumHeight(210)
        hh = self.recent_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        oc_lay.addWidget(self.recent_table, 1)

        card_footer = QFrame(self.open_card)
        card_footer.setProperty("card_footer", True)
        cf_lay = QHBoxLayout(card_footer)
        cf_lay.setContentsMargins(16, 8, 16, 8)
        cf_lay.setSpacing(12)
        self.engines_footer_lbl = QLabel(
            "Engines: Vina · Smina · GNINA · AD4 · RDKit · PLIP",
            card_footer,
        )
        self.engines_footer_lbl.setProperty("role", "muted")
        cf_lay.addWidget(self.engines_footer_lbl, 1)
        ws_mode_lbl = QLabel("Local Workspace", card_footer)
        ws_mode_lbl.setProperty("mono", True)
        ws_mode_lbl.setProperty("role", "muted")
        cf_lay.addWidget(ws_mode_lbl)
        oc_lay.addWidget(card_footer)

        mid_row.addWidget(self.open_card, 7)
        layout.addLayout(mid_row)
        layout.addStretch(1)

        center_row.addWidget(inner, 4)
        center_row.addStretch(1)
        scroll.setWidget(container)
        outer.addWidget(scroll, 1)

        # 3. Separate Dismissible Bottom Tutorials Strip
        self.tutorial_footer = QFrame(self)
        self.tutorial_footer.setObjectName("lobby_footer_tutorial")
        self.tutorial_footer.setProperty("surface", "footer_strip")
        tf_lay = QHBoxLayout(self.tutorial_footer)
        tf_lay.setContentsMargins(20, 9, 16, 9)
        tf_lay.setSpacing(10)

        icon_box = QFrame(self.tutorial_footer)
        icon_box.setProperty("tutorial_icon_box", True)
        icon_box.setFixedSize(28, 28)
        ib_lay = QHBoxLayout(icon_box)
        ib_lay.setContentsMargins(0, 0, 0, 0)
        self.tutorial_icon_lbl = QLabel(icon_box)
        self.tutorial_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ib_lay.addWidget(self.tutorial_icon_lbl)
        tf_lay.addWidget(icon_box)

        tut_title = QLabel("Try Guided Example — 4UWH Kinase Redocking", self.tutorial_footer)
        tut_title.setProperty("role", "step_title")
        tf_lay.addWidget(tut_title)

        self.tutorial_text_lbl = QLabel(
            "· 1-click walkthrough with bundled kinase structure and binding-site setup.",
            self.tutorial_footer,
        )
        self.tutorial_text_lbl.setProperty("role", "muted")
        tf_lay.addWidget(self.tutorial_text_lbl, 1)

        self.guided_example_btn = QPushButton("Launch Walkthrough", self.tutorial_footer)
        self.guided_example_btn.setObjectName("lobby_btn_guided_example")
        self.guided_example_btn.setProperty("header_btn", "bordered")
        self.guided_example_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tf_lay.addWidget(self.guided_example_btn)

        self.tutorials_guide_btn = QPushButton("Tutorials Guide", self.tutorial_footer)
        self.tutorials_guide_btn.setObjectName("lobby_btn_tutorials_guide")
        self.tutorials_guide_btn.setProperty("header_btn", "ghost")
        self.tutorials_guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tf_lay.addWidget(self.tutorials_guide_btn)

        self.dismiss_tutorial_btn = QPushButton(self.tutorial_footer)
        self.dismiss_tutorial_btn.setObjectName("lobby_btn_dismiss_tutorial")
        self.dismiss_tutorial_btn.setProperty("header_btn", "ghost")
        self.dismiss_tutorial_btn.setFixedSize(26, 26)
        self.dismiss_tutorial_btn.setToolTip("Dismiss tutorials strip")
        self.dismiss_tutorial_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tf_lay.addWidget(self.dismiss_tutorial_btn)

        outer.addWidget(self.tutorial_footer)

        # Wire events
        self.basic_card.clicked.connect(lambda: self._on_mode_clicked("basic"))
        self.advanced_card.clicked.connect(lambda: self._on_mode_clicked("advanced"))
        self.browse_dir_btn.clicked.connect(self._browse_parent_dir)
        self.create_btn.clicked.connect(self._create_project)
        self.open_btn.clicked.connect(self._open_project_dialog)
        self.open_recent_btn.clicked.connect(self._open_selected_recent)
        self.recent_search_edit.textChanged.connect(lambda _q: self._refresh_recent_table())
        self.filter_all_btn.clicked.connect(lambda: self._set_mode_filter("all"))
        self.filter_basic_btn.clicked.connect(lambda: self._set_mode_filter("basic"))
        self.filter_adv_btn.clicked.connect(lambda: self._set_mode_filter("advanced"))
        self.recent_table.itemSelectionChanged.connect(self._update_launch_cta)
        self.recent_table.itemDoubleClicked.connect(lambda _item: self._open_selected_recent())
        self.guided_example_btn.clicked.connect(self.guided_example_requested.emit)
        self.tutorials_guide_btn.clicked.connect(self.tutorials_guide_requested.emit)
        self.dismiss_tutorial_btn.clicked.connect(self.tutorial_footer.hide)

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
        self.basic_card._refresh_visuals()
        self.advanced_card._refresh_visuals()
        self._update_launch_cta()

    def _on_mode_clicked(self, mode: str) -> None:
        self.set_selected_mode(mode)
        self.mode_preference_changed.emit(self._selected_mode)

    def _set_mode_filter(self, filt: str) -> None:
        self._recent_mode_filter = filt
        self._refresh_recent_table()

    def set_detected_engines(self, names: list[str]) -> None:
        short_map = {
            "AutoDock Vina": "Vina",
            "AutoDock4": "AD4",
        }
        compact = [short_map.get(n, n) for n in names]
        if compact:
            self.engines_footer_lbl.setText(f"Engines: {' · '.join(compact)}")
        else:
            self.engines_footer_lbl.setText("Engines: open Environment / Plugins to install")

    def set_loading(self, busy: bool, message: str = "") -> None:
        """Toggle non-blocking loading banner and disable interactive launcher actions."""
        self._loading = bool(busy)
        if message:
            self.loading_label.setText(message)
        self.loading_bar_frame.setVisible(self._loading)
        for w in (
            self.basic_card,
            self.advanced_card,
            self.create_btn,
            self.open_btn,
            self.guided_example_btn,
            self.recent_table,
            self.browse_dir_btn,
        ):
            w.setEnabled(not self._loading)
        if self._loading:
            self.open_recent_btn.setEnabled(False)
            if not self._cursor_overridden and QApplication.instance() is not None:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                self._cursor_overridden = True
        else:
            self._update_launch_cta()
            if self._cursor_overridden:
                QApplication.restoreOverrideCursor()
                self._cursor_overridden = False

    def _read_recent_meta(self, path: Path) -> dict[str, str]:
        """Read lightweight metadata from a recent project JSON without loading heavy structures."""
        default_name = path.parent.name if path.name == "project.carbondock.json" else path.stem
        fallback = {"name": default_name, "target": "—", "mode": "—", "ligands": "—", "date": "—"}
        try:
            st = path.stat()
        except OSError:
            return fallback
        key = (str(path), st.st_mtime_ns)
        cached = self._recent_meta_cache.get(key)
        if cached is not None:
            return cached
        meta = dict(fallback)
        meta["date"] = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
        if path.suffix.lower() == ".json":
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    meta["name"] = str(raw.get("name") or default_name)
                    tgt = raw.get("target")
                    if isinstance(tgt, dict) and tgt.get("name"):
                        meta["target"] = str(tgt["name"])
                    ligs = raw.get("ligands")
                    if isinstance(ligs, list):
                        meta["ligands"] = str(len(ligs))
                    ui_m = str(raw.get("ui_mode") or "").strip().lower()
                    if ui_m in ("basic", "advanced"):
                        meta["mode"] = ui_m.capitalize()
                    else:
                        meta["mode"] = "Advanced" if len(raw.get("selected_engines") or []) > 1 else "Basic"
            except Exception:  # noqa: BLE001
                pass
        self._recent_meta_cache[key] = meta
        return meta

    def set_recent_projects(self, paths: list[str]) -> None:
        self._recent_paths = list(paths)
        self._refresh_recent_table()

    def _refresh_recent_table(self) -> None:
        needle = self.recent_search_edit.text().strip().lower()
        self.recent_table.setRowCount(0)
        visible = 0
        for raw in self._recent_paths:
            p = Path(raw)
            meta = self._read_recent_meta(p)
            hay = f"{meta['name']} {meta['target']} {p}".lower()
            if needle and needle not in hay:
                continue
            if self._recent_mode_filter != "all" and meta["mode"].lower() != self._recent_mode_filter:
                continue
            row = self.recent_table.rowCount()
            self.recent_table.insertRow(row)

            name_item = QTableWidgetItem(meta["name"])
            name_item.setData(Qt.ItemDataRole.UserRole, str(p))
            name_item.setToolTip(str(p))

            tgt_item = QTableWidgetItem(meta["target"])
            tgt_item.setToolTip(meta["target"])

            mode_item = QTableWidgetItem(meta["mode"])

            lig_item = QTableWidgetItem(meta["ligands"])
            lig_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            date_item = QTableWidgetItem(meta["date"])
            date_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self.recent_table.setItem(row, 0, name_item)
            self.recent_table.setItem(row, 1, tgt_item)
            self.recent_table.setItem(row, 2, mode_item)
            self.recent_table.setItem(row, 3, lig_item)
            self.recent_table.setItem(row, 4, date_item)
            self.recent_table.setRowHeight(row, 34)
            visible += 1

        self.recent_count_lbl.setText(str(visible))
        if visible > 0 and self.recent_table.currentRow() < 0:
            self.recent_table.selectRow(0)
        self._update_launch_cta()

    def _selected_recent_entry(self) -> tuple[str, str] | None:
        row = self.recent_table.currentRow()
        if row < 0:
            return None
        item = self.recent_table.item(row, 0)
        if item is None:
            return None
        path_str = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not path_str:
            return None
        return item.text(), path_str

    def _update_launch_cta(self) -> None:
        mode_lbl = _MODE_LABELS[self._selected_mode]
        sel = self._selected_recent_entry()
        if sel is not None and not self._loading:
            self.open_recent_btn.setText(f"Open {sel[0]} in {mode_lbl}")
            self.open_recent_btn.setEnabled(True)
        else:
            self.open_recent_btn.setText(f"Select a recent project to open in {mode_lbl}")
            self.open_recent_btn.setEnabled(False)

    def apply_config(self, config: CarbonDockConfig) -> None:
        self._config = config
        if config.project.default_directory and not self.location_edit.text().strip():
            self.location_edit.setText(config.project.default_directory)
        self.set_recent_projects(config.ui.recent_projects)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.basic_card.apply_theme(self._theme)
        self.advanced_card.apply_theme(self._theme)
        self.browse_dir_btn.setIcon(svg_icon("folder", color=p["muted"], size=13, theme=self._theme))
        self.create_btn.setIcon(svg_icon("folder-plus", color=p["primary_text"], size=14, theme=self._theme))
        self.open_btn.setIcon(svg_icon("folder", color=p["muted"], size=14, theme=self._theme))
        self.open_recent_btn.setIcon(svg_icon("arrow-right", color=p["primary_text"], size=14, theme=self._theme))
        self.tutorial_icon_lbl.setPixmap(svg_icon("flask", color=p["primary"], size=15, theme=self._theme).pixmap(15, 15))
        self.dismiss_tutorial_btn.setIcon(svg_icon("x", color=p["muted"], size=13, theme=self._theme))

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
        self.set_loading(True, f"Creating project '{name}'…")
        if QApplication.instance() is not None:
            QApplication.processEvents()
        try:
            create_project_dirs(proj, rename_existing=self._config.project.rename_on_collision)
            save_project(proj)
            self.project_created.emit(proj, self._selected_mode)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Failed to Create Project", str(exc))
        finally:
            self.set_loading(False)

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
        sel = self._selected_recent_entry()
        if sel is None:
            return
        self._load_and_emit(Path(sel[1]))

    def _load_and_emit(self, path: Path) -> None:
        if path.is_dir():
            cand = path / "project.carbondock.json"
            if cand.is_file():
                path = cand
        if not path.is_file():
            QMessageBox.warning(self, "Project Not Found", f"Project file does not exist:\n{path}")
            return

        display_name = path.parent.name if path.name == "project.carbondock.json" else path.name
        mode_snapshot = self._selected_mode
        self.set_loading(True, f"Opening {display_name}…")
        if QApplication.instance() is not None:
            QApplication.processEvents()

        def _load_worker() -> Project:
            proj = load_project(path)
            if proj.target is not None and proj.target.source_path:
                tp = Path(proj.target.source_path)
                if tp.is_file():
                    try:
                        StructureInfo.from_cache(tp)
                        extract_pdb_hetnam(tp)
                    except Exception:  # noqa: BLE001
                        pass
            return proj

        worker = FunctionWorker("lobby_load_project", _load_worker)
        self._active_workers.add(worker)

        def _on_done(proj: Project) -> None:
            self._active_workers.discard(worker)
            try:
                self.project_opened.emit(proj, str(path), mode_snapshot)
            finally:
                self.set_loading(False)

        def _on_err(err: str) -> None:
            self._active_workers.discard(worker)
            self.set_loading(False)
            QMessageBox.critical(self, "Failed to Open Project", err.splitlines()[0] if err else "Unknown error")

        worker.signals.finished.connect(_on_done)
        worker.signals.error.connect(_on_err)
        self._thread_pool.start(worker)
