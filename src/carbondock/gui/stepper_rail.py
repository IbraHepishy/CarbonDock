"""Collapsible left vertical 8-step navigation rail with live status indicators."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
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


class _StepRow(QFrame):
    """Single clickable numbered row inside the StepperRail."""

    clicked = Signal(int)

    def __init__(self, index: int, title: str, icon_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.title = title
        self.icon_name = icon_name
        self._status = "pending"
        self._active = False
        self._collapsed = False
        self._theme = "light"
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._btn = QPushButton(self)
        self._btn.setProperty("step_item", True)
        self._btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn.setMinimumHeight(42)

        inner = QHBoxLayout(self._btn)
        inner.setContentsMargins(8, 4, 8, 4)
        inner.setSpacing(8)

        self.badge = QLabel(str(index + 1), self._btn)
        self.badge.setFixedSize(22, 22)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setProperty("badge", "step_num")
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        inner.addWidget(self.badge)

        self.text_col = QWidget(self._btn)
        self.text_col.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        t_lay = QVBoxLayout(self.text_col)
        t_lay.setContentsMargins(0, 0, 0, 0)
        t_lay.setSpacing(0)

        self.title_lbl = QLabel(title, self.text_col)
        self.title_lbl.setStyleSheet("font-size: 9pt; font-weight: 600;")
        self.sub_lbl = QLabel("", self.text_col)
        self.sub_lbl.setProperty("role", "muted")
        self.sub_lbl.setStyleSheet("font-size: 7.8pt;")
        self.sub_lbl.hide()

        t_lay.addWidget(self.title_lbl)
        t_lay.addWidget(self.sub_lbl)
        inner.addWidget(self.text_col, 1)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._btn)

        self._btn.clicked.connect(lambda: self.clicked.emit(self.index))
        self.setToolTip(f"{index + 1}. {title}")

    def set_state(self, *, active: bool | None = None, status: str | None = None, subtitle: str | None = None) -> None:
        if active is not None:
            self._active = active
        if status is not None:
            self._status = status
        if subtitle is not None:
            self.sub_lbl.setText(subtitle)
            self.sub_lbl.setVisible(bool(subtitle) and not self._collapsed)
        self._refresh_visuals()

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.text_col.setVisible(not collapsed)
        self.sub_lbl.setVisible(bool(self.sub_lbl.text()) and not collapsed)
        self.setToolTip(
            f"{self.index + 1}. {self.title}" + (f"\n{self.sub_lbl.text()}" if self.sub_lbl.text() else "")
        )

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

        if self._status == "done":
            self.badge.setText("✓")
            self.badge.setProperty("badge", "step_num_done")
        elif self._status == "warning":
            self.badge.setText("!")
            self.badge.setProperty("badge", "step_num_warn")
        elif self._status == "error":
            self.badge.setText("✕")
            self.badge.setProperty("badge", "step_num_err")
        elif self._status == "running":
            self.badge.setText("●")
            self.badge.setProperty("badge", "step_num_active")
        elif self._active:
            self.badge.setText(str(self.index + 1))
            self.badge.setProperty("badge", "step_num_active")
        else:
            self.badge.setText(str(self.index + 1))
            self.badge.setProperty("badge", "step_num")
        repolish(self.badge)


class StepperRail(QFrame):
    """Collapsible vertical rail presenting CarbonDock's 8 guided workflow steps."""

    step_selected = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("stepper_rail")
        self.setProperty("stepper_rail", True)
        self._collapsed = False
        self._current = 0
        self._theme = "light"
        self.setFixedWidth(228)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(2, 0, 2, 4)
        self.hdr_lbl = QLabel("WORKFLOW", self)
        self.hdr_lbl.setProperty("role", "muted")
        self.hdr_lbl.setStyleSheet("font-size: 7.5pt; font-weight: 700; letter-spacing: 0.8px;")
        self.collapse_btn = QPushButton(self)
        self.collapse_btn.setProperty("variant", "ghost")
        self.collapse_btn.setFixedSize(26, 26)
        self.collapse_btn.setToolTip("Collapse / expand navigation rail")
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hdr.addWidget(self.hdr_lbl, 1)
        hdr.addWidget(self.collapse_btn)
        layout.addLayout(hdr)

        self.rows: list[_StepRow] = []
        for idx, (title, icon_name) in enumerate(STEP_DEFINITIONS):
            row = _StepRow(idx, title, icon_name, self)
            row.clicked.connect(self.step_selected.emit)
            self.rows.append(row)
            layout.addWidget(row)

        layout.addStretch(1)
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
        self.hdr_lbl.setVisible(not self._collapsed)
        self.setFixedWidth(56 if self._collapsed else 228)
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
        self.collapse_btn.setIcon(svg_icon(icon_name, color=p["muted"], size=14, theme=self._theme))
        for row in self.rows:
            row.apply_theme(self._theme)
