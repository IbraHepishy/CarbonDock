"""Slim top application header bar for the 8-step CarbonDock shell."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from carbondock import __version__
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, load_app_pixmap, normalize_theme, repolish


class TopHeaderBar(QFrame):
    """Slim header bar displaying logo, active project/mode pills, and global actions."""

    settings_requested = Signal()
    environment_requested = Signal()
    theme_toggled = Signal()
    reset_requested = Signal()
    about_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("top_header_bar")
        self.setProperty("top_header", True)
        self.setFixedHeight(48)
        self._theme = "light"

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
        self.project_pill.setProperty("pill", "neutral")
        self.project_pill.setMaximumWidth(240)
        self.project_pill.setToolTip("Active project")
        layout.addWidget(self.project_pill)

        self.mode_pill = QLabel("Single • AutoDock Vina", self)
        self.mode_pill.setProperty("pill", "info")
        self.mode_pill.setToolTip("Active docking engine(s) and mode")
        layout.addWidget(self.mode_pill)

        layout.addStretch(1)

        self.settings_btn = QPushButton("Default Settings", self)
        self.settings_btn.setProperty("variant", "ghost")
        self.settings_btn.setToolTip("Configure global defaults for new projects (config.json)")

        self.env_btn = QPushButton("Environment", self)
        self.env_btn.setProperty("variant", "ghost")
        self.env_btn.setToolTip("Check binaries, Python packages, and citations")

        self.theme_btn = QPushButton("Dark", self)
        self.theme_btn.setProperty("variant", "ghost")
        self.theme_btn.setToolTip("Toggle Light / Dark theme")

        self.reset_btn = QPushButton("New / Reset", self)
        self.reset_btn.setProperty("variant", "danger")
        self.reset_btn.setToolTip("Reset workspace to start a new docking project")

        self.about_btn = QPushButton("About", self)
        self.about_btn.setProperty("variant", "ghost")
        self.about_btn.setToolTip("About CarbonDock, version & citations")

        for btn in (self.settings_btn, self.env_btn, self.theme_btn, self.reset_btn, self.about_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(btn)

        self.settings_btn.clicked.connect(self.settings_requested.emit)
        self.env_btn.clicked.connect(self.environment_requested.emit)
        self.theme_btn.clicked.connect(self.theme_toggled.emit)
        self.reset_btn.clicked.connect(self.reset_requested.emit)
        self.about_btn.clicked.connect(self.about_requested.emit)

        self.apply_theme("light")

    def set_project_info(self, name: str | None) -> None:
        if name:
            self.project_pill.setText(name)
            self.project_pill.setProperty("pill", "project")
            self.project_pill.setToolTip(f"Active project: {name}")
        else:
            self.project_pill.setText("No Project")
            self.project_pill.setProperty("pill", "neutral")
            self.project_pill.setToolTip("Create or open a project in Step 1")
        repolish(self.project_pill)

    def set_engine_badge(self, text: str, *, consensus: bool = False) -> None:
        self.mode_pill.setText(text)
        self.mode_pill.setProperty("pill", "consensus" if consensus else "info")
        repolish(self.mode_pill)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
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
