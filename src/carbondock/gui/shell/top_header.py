"""Slim 42px Stitch-aligned top application header bar with expandable local engines popover."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QWidget

from carbondock import __version__
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, load_app_pixmap, normalize_theme, repolish


class TopHeaderBar(QFrame):
    """Slim 42px top instrument bar with expandable local engines menu (zero inline QSS)."""

    settings_requested = Signal()
    environment_requested = Signal()
    theme_toggled = Signal()
    reset_requested = Signal()
    about_requested = Signal()
    mode_changed = Signal(str)  # "basic" | "advanced"
    lobby_requested = Signal()
    animations_toggled = Signal(bool)
    update_clicked = Signal()
    startup_check_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("top_header_bar")
        self.setProperty("top_header", True)
        self.setFixedHeight(42)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._theme = "light"
        self._ui_mode = "basic"
        self._in_lobby = True
        self._tools_status: list[tuple[str, bool]] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 4, 16, 4)
        layout.setSpacing(10)

        # Left group: Lobby back button (hidden in lobby), Brand + Version, context
        self.lobby_btn = QPushButton("Lobby", self)
        self.lobby_btn.setObjectName("header_btn_lobby")
        self.lobby_btn.setProperty("header_btn", "bordered")
        self.lobby_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lobby_btn.setToolTip("Return to Start Lobby to create or open a project")
        layout.addWidget(self.lobby_btn)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(6)
        self.logo_lbl = QLabel(self)
        pm = load_app_pixmap(22)
        if not pm.isNull():
            self.logo_lbl.setPixmap(pm)
        self.logo_lbl.setFixedSize(22, 22)
        self.logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_row.addWidget(self.logo_lbl)

        self.brand_lbl = QLabel("CarbonDock", self)
        self.brand_lbl.setProperty("role", "brand_title")
        brand_row.addWidget(self.brand_lbl)

        self.version_pill = QLabel(f"v{__version__}", self)
        self.version_pill.setProperty("mono", True)
        self.version_pill.setProperty("role", "muted")
        self.version_lbl = self.version_pill
        brand_row.addWidget(self.version_pill)

        self.update_btn = QPushButton("", self)
        self.update_btn.setObjectName("header_btn_update")
        self.update_btn.setProperty("header_tools", True)
        self.update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_btn.setToolTip("A newer CarbonDock release is available on GitHub")
        self.update_btn.hide()
        brand_row.addWidget(self.update_btn)
        layout.addLayout(brand_row)

        # Expandable Local Engines & Tools Popover Pill (spares space in both Lobby & Workspace)
        self.tools_btn = QPushButton("Local Tools", self)
        self.tools_btn.setObjectName("header_btn_tools")
        self.tools_btn.setProperty("header_tools", True)
        self.tools_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tools_btn.setToolTip("Click to inspect available local docking engines & chemistry tools")
        self.tools_menu = QMenu(self.tools_btn)
        self.tools_menu.setObjectName("header_tools_menu")
        self.tools_btn.setMenu(self.tools_menu)
        layout.addWidget(self.tools_btn)

        # Hidden backward-compatible alias for legacy checks
        self.ready_frame = QFrame(self)
        self.ready_frame.hide()
        self.ready_lbl = QLabel("Local Engine Ready", self.ready_frame)

        # Workspace-only divider + quiet mono project & engine chip
        self.ctx_divider = QLabel("|", self)
        self.ctx_divider.setProperty("role", "header_divider")
        layout.addWidget(self.ctx_divider)

        self.project_pill = QLabel("No Project", self)
        self.project_pill.setObjectName("header_project_pill")
        self.project_pill.setProperty("mono", True)
        self.project_pill.setMaximumWidth(180)
        self.project_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.project_pill.setToolTip("Active project")
        layout.addWidget(self.project_pill)

        self.mode_pill = QLabel("Single • AutoDock Vina", self)
        self.mode_pill.setObjectName("header_engine_pill")
        self.mode_pill.setProperty("pill", "pdb_chip")
        self.mode_pill.setProperty("mono", True)
        self.mode_pill.setMaximumWidth(180)
        self.mode_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.mode_pill.setToolTip("Active docking engine(s) and mode")
        layout.addWidget(self.mode_pill)

        layout.addStretch(1)

        # Right group: Mode switch (workspace only), Env, Settings, Theme, Reset (workspace only), About
        self.mode_switch_frame = QFrame(self)
        self.mode_switch_frame.setObjectName("header_mode_switch")
        self.mode_switch_frame.setProperty("header_mode_switch", True)
        self.mode_switch_frame.setFixedHeight(28)
        ms_lay = QHBoxLayout(self.mode_switch_frame)
        ms_lay.setContentsMargins(2, 2, 2, 2)
        ms_lay.setSpacing(2)

        self.basic_mode_btn = QPushButton("Basic", self.mode_switch_frame)
        self.basic_mode_btn.setObjectName("header_mode_basic")
        self.basic_mode_btn.setProperty("mode_segment", True)
        self.basic_mode_btn.setCheckable(True)
        self.basic_mode_btn.setFixedHeight(22)
        self.basic_mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.basic_mode_btn.setToolTip("Switch to Basic (Autopilot) 3-screen workflow")

        self.advanced_mode_btn = QPushButton("Advanced", self.mode_switch_frame)
        self.advanced_mode_btn.setObjectName("header_mode_advanced")
        self.advanced_mode_btn.setProperty("mode_segment", True)
        self.advanced_mode_btn.setCheckable(True)
        self.advanced_mode_btn.setFixedHeight(22)
        self.advanced_mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced_mode_btn.setToolTip("Switch to Advanced 8-step Workbench")

        ms_lay.addWidget(self.basic_mode_btn)
        ms_lay.addWidget(self.advanced_mode_btn)
        layout.addWidget(self.mode_switch_frame)

        self.env_btn = QPushButton("Environment / Plugins", self)
        self.env_btn.setObjectName("header_btn_env")
        self.env_btn.setProperty("header_btn", "ghost")
        self.env_btn.setToolTip("Check binaries, Python packages, optional plugins, and citations")

        self.settings_btn = QPushButton("Settings", self)
        self.settings_btn.setObjectName("header_btn_settings")
        self.settings_btn.setProperty("header_btn", "ghost")
        self.settings_btn.setToolTip("Configure global defaults for new projects (config.json)")

        self.anim_btn = QPushButton(self)
        self.anim_btn.setObjectName("header_btn_animations")
        self.anim_btn.setProperty("header_btn", "ghost")
        self.anim_btn.setCheckable(True)
        self.anim_btn.setChecked(True)
        self.anim_btn.setFixedSize(28, 28)
        self.anim_btn.setToolTip("UI processing animations: ON (click to pause)")

        self.theme_btn = QPushButton("Dark", self)
        self.theme_btn.setObjectName("header_btn_theme")
        self.theme_btn.setProperty("header_btn", "bordered")
        self.theme_btn.setToolTip("Toggle Light / Dark theme")

        self.reset_btn = QPushButton(self)
        self.reset_btn.setObjectName("header_btn_reset")
        self.reset_btn.setProperty("header_btn", "ghost")
        self.reset_btn.setFixedSize(28, 28)
        self.reset_btn.setToolTip("Reset workspace / start a new docking project")

        self.about_btn = QPushButton(self)
        self.about_btn.setObjectName("header_btn_about")
        self.about_btn.setProperty("header_btn", "ghost")
        self.about_btn.setFixedSize(28, 28)
        self.about_btn.setToolTip("About CarbonDock, version & citations")

        for btn in (self.env_btn, self.settings_btn, self.anim_btn, self.theme_btn, self.reset_btn, self.about_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(btn)

        self.basic_mode_btn.clicked.connect(lambda: self._emit_mode("basic"))
        self.advanced_mode_btn.clicked.connect(lambda: self._emit_mode("advanced"))
        self.lobby_btn.clicked.connect(self.lobby_requested.emit)
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        self.env_btn.clicked.connect(self.environment_requested.emit)
        self.anim_btn.toggled.connect(self._on_anim_toggled)
        self.theme_btn.clicked.connect(self.theme_toggled.emit)
        self.reset_btn.clicked.connect(self.reset_requested.emit)
        self.about_btn.clicked.connect(self.about_requested.emit)
        self.update_btn.clicked.connect(self.update_clicked.emit)

        self.set_ui_mode("basic", in_lobby=True)
        self.apply_theme("light")

    def _emit_mode(self, mode: str) -> None:
        self.set_ui_mode(mode, in_lobby=self._in_lobby)
        self.mode_changed.emit(mode)

    def set_detected_tools(self, tools_status: list[tuple[str, bool]]) -> None:
        """Populate the expandable local engines/tools dropdown menu in the top header."""
        self._tools_status = list(tools_status)
        ready_count = sum(1 for _name, ok in self._tools_status if ok)
        total_count = len(self._tools_status)
        if total_count == 0:
            self.tools_btn.setText("Local Tools")
        else:
            self.tools_btn.setText(f"Tools ({ready_count}/{total_count})")
        self._rebuild_tools_menu()

    def set_update_available(self, version: str | None, url: str = "") -> None:
        """Show or hide the compact update-available pill next to the brand version."""
        clean = str(version or "").strip().lstrip("vV")
        if clean:
            self.update_btn.setText(f"Update v{clean}")
            self.update_btn.setToolTip(f"CarbonDock v{clean} is available on GitHub — click to view release notes" + (f"\n{url}" if url else ""))
            self.update_btn.show()
        else:
            self.update_btn.hide()

    def _rebuild_tools_menu(self) -> None:
        self.tools_menu.clear()
        p = get_palette(self._theme)
        check_ic = svg_icon("check", color=p["success"], size=13, theme=self._theme)
        miss_ic = svg_icon("x", color=p["muted"], size=13, theme=self._theme)
        for name, ok in self._tools_status:
            label = f"{name}  —  {'Ready' if ok else 'Not installed'}"
            act = self.tools_menu.addAction(check_ic if ok else miss_ic, label)
            act.setEnabled(False)
        if self._tools_status:
            self.tools_menu.addSeparator()
        check_act = self.tools_menu.addAction(
            svg_icon("shield-check", color=p["primary"], size=13, theme=self._theme),
            "Run Library Readiness Check…",
        )
        check_act.triggered.connect(self.startup_check_requested.emit)
        manage_act = self.tools_menu.addAction(
            svg_icon("puzzle", color=p["primary"], size=13, theme=self._theme),
            "Manage Environment / Plugins…",
        )
        manage_act.triggered.connect(self.environment_requested.emit)

    def set_ui_mode(self, mode: str, *, in_lobby: bool = False) -> None:
        normalized = "advanced" if str(mode).lower() == "advanced" else "basic"
        self._ui_mode = normalized
        self._in_lobby = bool(in_lobby)
        self.basic_mode_btn.blockSignals(True)
        self.advanced_mode_btn.blockSignals(True)
        self.basic_mode_btn.setChecked(normalized == "basic")
        self.advanced_mode_btn.setChecked(normalized == "advanced")
        repolish(self.basic_mode_btn)
        repolish(self.advanced_mode_btn)
        self.basic_mode_btn.blockSignals(False)
        self.advanced_mode_btn.blockSignals(False)

        self.tools_btn.setVisible(True)
        self.lobby_btn.setVisible(not self._in_lobby)
        self.ctx_divider.setVisible(not self._in_lobby)
        self.project_pill.setVisible(not self._in_lobby)
        self.mode_pill.setVisible(not self._in_lobby)
        self.mode_switch_frame.setVisible(not self._in_lobby)
        self.reset_btn.setVisible(not self._in_lobby)
        self.env_btn.setText("Environment / Plugins" if self._in_lobby else "Environment")

    def set_project_info(self, name: str | None) -> None:
        if name:
            self.project_pill.setText(name)
            self.project_pill.setToolTip(f"Active project: {name}")
        else:
            self.project_pill.setText("No Project")
            self.project_pill.setToolTip("Create or open a project in the Start Lobby")

    def set_engine_badge(self, text: str, *, consensus: bool = False) -> None:
        self.mode_pill.setText(text)
        self.mode_pill.setProperty("pill", "consensus" if consensus else "pdb_chip")
        repolish(self.mode_pill)

    def set_animations_enabled(self, enabled: bool) -> None:
        self.anim_btn.blockSignals(True)
        self.anim_btn.setChecked(bool(enabled))
        self.anim_btn.blockSignals(False)
        self._refresh_anim_icon()

    def _on_anim_toggled(self, checked: bool) -> None:
        self._refresh_anim_icon()
        self.animations_toggled.emit(bool(checked))

    def _refresh_anim_icon(self) -> None:
        p = get_palette(self._theme)
        on = self.anim_btn.isChecked()
        self.anim_btn.setIcon(
            svg_icon("motion" if on else "pause", color=p["primary"] if on else p["muted"], size=14, theme=self._theme)
        )
        self.anim_btn.setToolTip(
            "UI processing animations: ON (click to pause)" if on else "UI processing animations: PAUSED (click to resume)"
        )

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.lobby_btn.setIcon(svg_icon("arrow-left", color=p["muted"], size=13, theme=self._theme))
        self.tools_btn.setIcon(svg_icon("cpu", color=p["primary"], size=13, theme=self._theme))
        self.env_btn.setIcon(svg_icon("puzzle", color=p["muted"], size=14, theme=self._theme))
        self.settings_btn.setIcon(svg_icon("settings", color=p["muted"], size=14, theme=self._theme))
        self._refresh_anim_icon()
        if self._theme == "dark":
            self.theme_btn.setText("Light")
            self.theme_btn.setIcon(svg_icon("sun", color=p["accent"], size=14, theme=self._theme))
        else:
            self.theme_btn.setText("Dark")
            self.theme_btn.setIcon(svg_icon("moon", color=p["primary"], size=14, theme=self._theme))
        self.reset_btn.setIcon(svg_icon("reset", color=p["muted"], size=14, theme=self._theme))
        self.about_btn.setIcon(svg_icon("info", color=p["muted"], size=14, theme=self._theme))
        self._rebuild_tools_menu()
