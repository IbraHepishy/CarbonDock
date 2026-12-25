"""Slim top application header bar for CarbonDock Start Lobby, Basic Autopilot, and Advanced Workbench."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from carbondock import __version__
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, load_app_pixmap, normalize_theme, repolish


class TopHeaderBar(QFrame):
    """Slim header bar displaying logo, active project/mode pills, mode switch, and global actions."""

    settings_requested = Signal()
    environment_requested = Signal()
    theme_toggled = Signal()
    reset_requested = Signal()
    about_requested = Signal()
    mode_changed = Signal(str)  # "basic" | "advanced"
    lobby_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("top_header_bar")
        self.setProperty("top_header", True)
        self.setFixedHeight(48)
        self._theme = "light"
        self._ui_mode = "basic"

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(8)

        self.logo_lbl = QLabel(self)
        pm = load_app_pixmap(28)
        if not pm.isNull():
            self.logo_lbl.setPixmap(pm)
        self.logo_lbl.setFixedSize(28, 28)
        self.logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.logo_lbl)

        self.brand_lbl = QLabel("CarbonDock", self)
        self.brand_lbl.setStyleSheet("font-size: 11.5pt; font-weight: 800; letter-spacing: 0.2px;")
        layout.addWidget(self.brand_lbl)

        self.version_pill = QLabel(f"v{__version__}", self)
        self.version_pill.setProperty("pill", "neutral")
        layout.addWidget(self.version_pill)

        layout.addSpacing(8)

        self.project_pill = QLabel("No Project", self)
        self.project_pill.setObjectName("header_project_pill")
        self.project_pill.setProperty("pill", "neutral")
        self.project_pill.setMaximumWidth(220)
        self.project_pill.setToolTip("Active project")
        layout.addWidget(self.project_pill)

        self.mode_pill = QLabel("Single • AutoDock Vina", self)
        self.mode_pill.setObjectName("header_engine_pill")
        self.mode_pill.setProperty("pill", "info")
        self.mode_pill.setToolTip("Active docking engine(s) and mode")
        layout.addWidget(self.mode_pill)

        layout.addStretch(1)

        # Persistent Basic | Advanced mode toggle
        self.mode_switch_frame = QFrame(self)
        self.mode_switch_frame.setObjectName("header_mode_switch")
        ms_lay = QHBoxLayout(self.mode_switch_frame)
        ms_lay.setContentsMargins(2, 2, 2, 2)
        ms_lay.setSpacing(2)

        self.basic_mode_btn = QPushButton("Basic", self.mode_switch_frame)
        self.basic_mode_btn.setObjectName("header_mode_basic")
        self.basic_mode_btn.setCheckable(True)
        self.basic_mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.basic_mode_btn.setToolTip("Switch to Basic (Autopilot) 3-screen workflow")

        self.advanced_mode_btn = QPushButton("Advanced", self.mode_switch_frame)
        self.advanced_mode_btn.setObjectName("header_mode_advanced")
        self.advanced_mode_btn.setCheckable(True)
        self.advanced_mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced_mode_btn.setToolTip("Switch to Advanced 8-step Workbench")

        ms_lay.addWidget(self.basic_mode_btn)
        ms_lay.addWidget(self.advanced_mode_btn)
        layout.addWidget(self.mode_switch_frame)

        self.lobby_btn = QPushButton("Lobby", self)
        self.lobby_btn.setObjectName("header_btn_lobby")
        self.lobby_btn.setProperty("variant", "ghost")
        self.lobby_btn.setToolTip("Return to Start Lobby to create or open a project")

        self.settings_btn = QPushButton("Default Settings", self)
        self.settings_btn.setObjectName("header_btn_settings")
        self.settings_btn.setProperty("variant", "ghost")
        self.settings_btn.setToolTip("Configure global defaults for new projects (config.json)")

        self.env_btn = QPushButton("Environment", self)
        self.env_btn.setObjectName("header_btn_env")
        self.env_btn.setProperty("variant", "ghost")
        self.env_btn.setToolTip("Check binaries, Python packages, and citations")

        self.theme_btn = QPushButton("Dark", self)
        self.theme_btn.setObjectName("header_btn_theme")
        self.theme_btn.setProperty("variant", "ghost")
        self.theme_btn.setToolTip("Toggle Light / Dark theme")

        self.reset_btn = QPushButton("New / Reset", self)
        self.reset_btn.setObjectName("header_btn_reset")
        self.reset_btn.setProperty("variant", "danger")
        self.reset_btn.setToolTip("Reset workspace to start a new docking project")

        self.about_btn = QPushButton("About", self)
        self.about_btn.setObjectName("header_btn_about")
        self.about_btn.setProperty("variant", "ghost")
        self.about_btn.setToolTip("About CarbonDock, version & citations")

        for btn in (self.lobby_btn, self.settings_btn, self.env_btn, self.theme_btn, self.reset_btn, self.about_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(btn)

        self.basic_mode_btn.clicked.connect(lambda: self._emit_mode("basic"))
        self.advanced_mode_btn.clicked.connect(lambda: self._emit_mode("advanced"))
        self.lobby_btn.clicked.connect(self.lobby_requested.emit)
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        self.env_btn.clicked.connect(self.environment_requested.emit)
        self.theme_btn.clicked.connect(self.theme_toggled.emit)
        self.reset_btn.clicked.connect(self.reset_requested.emit)
        self.about_btn.clicked.connect(self.about_requested.emit)

        self.set_ui_mode("basic")
        self.apply_theme("light")

    def _emit_mode(self, mode: str) -> None:
        self.set_ui_mode(mode)
        self.mode_changed.emit(mode)

    def set_ui_mode(self, mode: str, *, in_lobby: bool = False) -> None:
        normalized = "advanced" if str(mode).lower() == "advanced" else "basic"
        self._ui_mode = normalized
        self.basic_mode_btn.blockSignals(True)
        self.advanced_mode_btn.blockSignals(True)
        self.basic_mode_btn.setChecked(normalized == "basic")
        self.advanced_mode_btn.setChecked(normalized == "advanced")
        self.basic_mode_btn.setProperty("variant", "primary" if normalized == "basic" else "ghost")
        self.advanced_mode_btn.setProperty("variant", "primary" if normalized == "advanced" else "ghost")
        repolish(self.basic_mode_btn)
        repolish(self.advanced_mode_btn)
        self.basic_mode_btn.blockSignals(False)
        self.advanced_mode_btn.blockSignals(False)
        self.lobby_btn.setVisible(not in_lobby)

    def set_project_info(self, name: str | None) -> None:
        if name:
            self.project_pill.setText(name)
            self.project_pill.setProperty("pill", "project")
            self.project_pill.setToolTip(f"Active project: {name}")
        else:
            self.project_pill.setText("No Project")
            self.project_pill.setProperty("pill", "neutral")
            self.project_pill.setToolTip("Create or open a project in the Start Lobby")
        repolish(self.project_pill)

    def set_engine_badge(self, text: str, *, consensus: bool = False) -> None:
        self.mode_pill.setText(text)
        self.mode_pill.setProperty("pill", "consensus" if consensus else "info")
        repolish(self.mode_pill)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.mode_switch_frame.setStyleSheet(
            f"QFrame#header_mode_switch {{ background: {p['subtle_bg']}; border: 1px solid {p['border']}; border-radius: 7px; }}"
        )
        self.lobby_btn.setIcon(svg_icon("folder", color=p["muted"], size=14, theme=self._theme))
        self.settings_btn.setIcon(svg_icon("settings", color=p["muted"], size=14, theme=self._theme))
        self.env_btn.setIcon(svg_icon("env", color=p["muted"], size=14, theme=self._theme))
        if self._theme == "dark":
            self.theme_btn.setText("Light")
            self.theme_btn.setIcon(svg_icon("sun", color=p["accent"], size=14, theme=self._theme))
        else:
            self.theme_btn.setText("Dark")
            self.theme_btn.setIcon(svg_icon("moon", color=p["primary"], size=14, theme=self._theme))
        self.reset_btn.setIcon(svg_icon("reset", color=p["danger"], size=14, theme=self._theme))
        self.about_btn.setIcon(svg_icon("info", color=p["muted"], size=14, theme=self._theme))
