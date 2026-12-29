"""Reusable collapsible per-step Settings panel with 'Save as Default' support."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme


class CollapsibleSettingsPanel(QFrame):
    """Collapsible panel embedded inside each workflow step for project-level settings."""

    save_as_default_requested = Signal()
    reset_to_default_requested = Signal()

    def __init__(
        self,
        title: str = "Step Settings",
        parent: QWidget | None = None,
        *,
        expanded: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setProperty("step_settings", True)
        self._title = title
        self._expanded = bool(expanded)
        self._theme = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 6, 10, 6)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.toggle_btn = QPushButton(f"  {title}", self)
        self.toggle_btn.setObjectName("step_settings_btn_toggle")
        self.toggle_btn.setProperty("variant", "ghost")
        self.toggle_btn.setProperty("step_settings_toggle", True)
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.hint_lbl = QLabel("Initialized from global defaults • saved per project", self)
        self.hint_lbl.setProperty("role", "step_sub")

        self.reset_default_btn = QPushButton("Reset to Default", self)
        self.reset_default_btn.setObjectName("step_settings_btn_reset")
        self.reset_default_btn.setFixedHeight(26)
        self.reset_default_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.save_default_btn = QPushButton("Save as Default", self)
        self.save_default_btn.setObjectName("step_settings_btn_save")
        self.save_default_btn.setFixedHeight(26)
        self.save_default_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_default_btn.setToolTip("Persist these step settings into global config.json for new projects")

        hdr.addWidget(self.toggle_btn)
        hdr.addWidget(self.hint_lbl, 1)
        hdr.addWidget(self.reset_default_btn)
        hdr.addWidget(self.save_default_btn)
        root.addLayout(hdr)

        self.body_widget = QWidget(self)
        self.body_layout = QVBoxLayout(self.body_widget)
        self.body_layout.setContentsMargins(6, 4, 6, 4)
        self.body_layout.setSpacing(8)
        self.body_widget.setVisible(self._expanded)
        root.addWidget(self.body_widget)

        self.toggle_btn.clicked.connect(lambda: self.set_expanded(not self._expanded))
        self.save_default_btn.clicked.connect(self.save_as_default_requested.emit)
        self.reset_default_btn.clicked.connect(self.reset_to_default_requested.emit)
        self.apply_theme("light")

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.body_widget.setVisible(self._expanded)
        self.apply_theme(self._theme)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        chev = "chevron-down" if self._expanded else "chevron-right"
        self.toggle_btn.setIcon(svg_icon(chev, color=p["primary"], size=14, theme=self._theme))
        self.save_default_btn.setIcon(svg_icon("save", color=p["primary"], size=13, theme=self._theme))
