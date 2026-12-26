"""Horizontal 40px 8-stage workflow navigation bar matching the approved Stitch mockups."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish


STEP_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("Project", "folder"),
    ("Engines & Consensus", "layers"),
    ("Receptor", "protein"),
    ("Ligands", "sparkles"),
    ("Preparation & QC", "shield-check"),
    ("Pocket & Search Box", "target"),
    ("Run Docking", "play"),
    ("Results Analysis", "results"),
)


class _StepButton(QPushButton):
    """QPushButton that derives its sizeHint from its internal dot+label QHBoxLayout."""

    def sizeHint(self) -> QSize:
        lay = self.layout()
        if lay is not None:
            sh = lay.sizeHint()
            return QSize(max(38, sh.width()), max(28, sh.height()))
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()


class _StepRow(QFrame):
    """Single clickable stage button with a crisp 8px status dot inside StepperRail."""

    clicked = Signal(int)

    def __init__(self, index: int, title: str, icon_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.title = title
        self.icon_name = icon_name
        self._status = "pending"
        self._subtitle = ""
        self._active = False
        self._collapsed = False
        self._theme = "light"

        self._btn = _StepButton(self)
        self._btn.setObjectName(f"step_rail_btn_{index}")
        self._btn.setProperty("step_item", True)
        self._btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn.setFixedHeight(28)

        inner = QHBoxLayout(self._btn)
        inner.setContentsMargins(10, 0, 10, 0)
        inner.setSpacing(6)

        self.dot = QLabel(self._btn)
        self.dot.setFixedSize(8, 8)
        self.dot.setProperty("step_dot", "pending")
        self.dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        inner.addWidget(self.dot)

        self.title_lbl = QLabel(title, self._btn)
        self.title_lbl.setProperty("role", "step_title")
        self.title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        inner.addWidget(self.title_lbl)

        self.badge = self.dot  # lightweight compatibility reference

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._btn)

        self._btn.clicked.connect(lambda: self.clicked.emit(self.index))
        self._refresh_tooltip()
        self._update_btn_width()

    def _update_btn_width(self) -> None:
        if self._collapsed:
            self.title_lbl.setText(str(self.index + 1))
        else:
            self.title_lbl.setText(self.title)
        self._btn.updateGeometry()
        self.updateGeometry()

    def _refresh_tooltip(self) -> None:
        tip = f"{self.index + 1}. {self.title}"
        if self._subtitle:
            tip += f"\n{self._subtitle}"
        self.setToolTip(tip)
        self._btn.setToolTip(tip)

    def set_state(self, *, active: bool | None = None, status: str | None = None, subtitle: str | None = None) -> None:
        if active is not None:
            self._active = active
        if status is not None:
            self._status = status
        if subtitle is not None:
            self._subtitle = subtitle
        self._refresh_tooltip()
        self._refresh_visuals()

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        self._update_btn_width()
        self._refresh_tooltip()

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self._refresh_visuals()

    def _refresh_visuals(self) -> None:
        if self._active:
            self._btn.setProperty("step_item", False)
            self._btn.setProperty("step_active", True)
        else:
            self._btn.setProperty("step_active", False)
            self._btn.setProperty("step_item", True)
        repolish(self._btn)

        if self._status in ("done", "warning", "error", "running"):
            dot_key = self._status
        elif self._active:
            dot_key = "active"
        else:
            dot_key = "pending"
        self.dot.setProperty("step_dot", dot_key)
        repolish(self.dot)
        repolish(self.title_lbl)


class StepperRail(QFrame):
    """Horizontal 40px 8-stage workflow navigation bar (zero inline QSS)."""

    step_selected = Signal(int)
    inspector_toggled = Signal(bool)

    BAR_HEIGHT = 40

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("stepper_rail")
        self.setProperty("stepper_rail", True)
        self._collapsed = False
        self._current = 0
        self._theme = "light"
        self.setFixedHeight(self.BAR_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 4, 14, 4)
        layout.setSpacing(4)

        self.rows: list[_StepRow] = []
        for idx, (title, icon_name) in enumerate(STEP_DEFINITIONS):
            row = _StepRow(idx, title, icon_name, self)
            row.clicked.connect(self.step_selected.emit)
            self.rows.append(row)
            layout.addWidget(row)

        layout.addStretch(1)

        self.inspector_toggle_btn = QPushButton("Inspector", self)
        self.inspector_toggle_btn.setObjectName("stepper_btn_inspector")
        self.inspector_toggle_btn.setProperty("header_btn", "ghost")
        self.inspector_toggle_btn.setCheckable(True)
        self.inspector_toggle_btn.setChecked(False)
        self.inspector_toggle_btn.setFixedHeight(26)
        self.inspector_toggle_btn.setToolTip("Show / hide right 3D + 2D molecular inspector")
        self.inspector_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.inspector_toggle_btn)

        self.collapse_btn = QPushButton(self)
        self.collapse_btn.setObjectName("stepper_btn_collapse")
        self.collapse_btn.setProperty("header_btn", "ghost")
        self.collapse_btn.setFixedSize(26, 26)
        self.collapse_btn.setToolTip("Toggle compact step labels")
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.collapse_btn)

        self.inspector_toggle_btn.toggled.connect(self.inspector_toggled.emit)
        self.collapse_btn.clicked.connect(lambda: self.set_collapsed(not self._collapsed))
        self.set_current_step(0)
        self.apply_theme("light")

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def step_count(self) -> int:
        return len(self.rows)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        for row in self.rows:
            row.set_collapsed(self._collapsed)
        self.apply_theme(self._theme)

    def set_current_step(self, index: int) -> None:
        self._current = max(0, min(len(self.rows) - 1, index))
        for idx, row in enumerate(self.rows):
            row.set_state(active=(idx == self._current))

    def set_step_status(self, index: int, status: str, subtitle: str | None = None) -> None:
        if 0 <= index < len(self.rows):
            self.rows[index].set_state(status=status, subtitle=subtitle)

    def reset_statuses(self) -> None:
        for row in self.rows:
            row.set_state(status="pending", subtitle="")
        self.set_current_step(0)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        icon_name = "chevron-right" if self._collapsed else "chevron-left"
        self.collapse_btn.setIcon(svg_icon(icon_name, color=p["muted"], size=13, theme=self._theme))
        insp_col = p["primary"] if self.inspector_toggle_btn.isChecked() else p["muted"]
        self.inspector_toggle_btn.setIcon(svg_icon("panel-left", color=insp_col, size=13, theme=self._theme))
        for row in self.rows:
            row.apply_theme(self._theme)
