"""Lightweight 30 FPS QPainter molecular processing spinner with global pause/resume control."""

from __future__ import annotations

import math
import weakref

from PySide6.QtCore import QEvent, QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPaintEvent, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from carbondock.gui.theme import get_palette, normalize_theme

_ANIMATIONS_ENABLED = True
_ACTIVE_SPINNERS: weakref.WeakSet[MolecularSpinnerWidget] = weakref.WeakSet()


def are_animations_enabled() -> bool:
    """Return whether lightweight UI processing animations are globally enabled."""
    return _ANIMATIONS_ENABLED


def set_animations_enabled(enabled: bool) -> None:
    """Enable or pause all registered processing animations immediately."""
    global _ANIMATIONS_ENABLED
    _ANIMATIONS_ENABLED = bool(enabled)
    for spinner in list(_ACTIVE_SPINNERS):
        try:
            spinner._sync_timer()
        except RuntimeError:
            pass


class MolecularSpinnerWidget(QWidget):
    """Low-CPU rotating Pine-Emerald aromatic ring indicator (0% CPU when idle or paused)."""

    def __init__(self, parent: QWidget | None = None, *, size: int = 18) -> None:
        super().__init__(parent)
        self._size = max(12, int(size))
        self.setFixedSize(self._size, self._size)
        self._theme = "light"
        self._angle = 0.0
        self._running = False
        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS, stopped completely when idle or paused
        self._timer.timeout.connect(self._tick)
        _ACTIVE_SPINNERS.add(self)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def is_running(self) -> bool:
        return self._running

    def is_animating(self) -> bool:
        return self._timer.isActive()

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self.setVisible(self._running)
        self._sync_timer()

    def start(self) -> None:
        self.set_running(True)

    def stop(self) -> None:
        self.set_running(False)

    def _sync_timer(self) -> None:
        if self._running and _ANIMATIONS_ENABLED:
            if not self._timer.isActive():
                self._timer.start()
        else:
            if self._timer.isActive():
                self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._angle = (self._angle + 11.0) % 360.0
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        cx, cy = w * 0.5, h * 0.5
        pad = 2.0
        rect = QRectF(pad, pad, w - 2.0 * pad, h - 2.0 * pad)

        # Calm static track ring
        track_col = QColor(p["border"])
        painter.setPen(QPen(track_col, 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)

        if self._running and _ANIMATIONS_ENABLED:
            # Smooth rotating Pine-Emerald arc + orbiting node dot
            arc_col = QColor(p["primary"])
            pen = QPen(arc_col, 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            start_16 = int((-self._angle) * 16)
            painter.drawArc(rect, start_16, 115 * 16)

            r = (w - 2.0 * pad) * 0.5
            rad = math.radians(self._angle)
            dot = QPointF(cx + math.cos(rad) * r, cy + math.sin(rad) * r)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["ligand_amber"] if self._theme == "dark" else p["primary"]))
            painter.drawEllipse(dot, 2.0, 2.0)
        elif self._running:
            # Static calm dot when animations are paused by user
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["primary"]))
            painter.drawEllipse(QPointF(cx, cy), max(2.2, w * 0.14), max(2.2, h * 0.14))
        painter.end()


class LoadingOverlayWidget(QFrame):
    """Translucent centered workspace loading overlay with 36px spinner and Stop Animation control."""

    animations_stopped = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("workspace_loading_overlay")
        self.setProperty("loading_overlay", True)
        self._theme = "light"
        self.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)

        self.card = QFrame(self)
        self.card.setObjectName("loading_overlay_card")
        self.card.setProperty("loading_overlay_card", True)
        self.card.setMinimumWidth(290)
        self.card.setMaximumWidth(420)
        c_lay = QVBoxLayout(self.card)
        c_lay.setContentsMargins(26, 22, 26, 18)
        c_lay.setSpacing(10)

        spin_row = QHBoxLayout()
        spin_row.addStretch(1)
        self.spinner = MolecularSpinnerWidget(self.card, size=36)
        spin_row.addWidget(self.spinner)
        spin_row.addStretch(1)
        c_lay.addLayout(spin_row)

        self.msg_lbl = QLabel("Loading…", self.card)
        self.msg_lbl.setObjectName("loading_overlay_msg")
        self.msg_lbl.setProperty("role", "loading_msg")
        self.msg_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.msg_lbl.setWordWrap(True)
        c_lay.addWidget(self.msg_lbl)

        self.detail_lbl = QLabel("", self.card)
        self.detail_lbl.setObjectName("loading_overlay_detail")
        self.detail_lbl.setProperty("role", "loading_detail")
        self.detail_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_lbl.setWordWrap(True)
        self.detail_lbl.hide()
        c_lay.addWidget(self.detail_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.stop_anim_btn = QPushButton("Stop Animation", self.card)
        self.stop_anim_btn.setObjectName("loading_overlay_stop_btn")
        self.stop_anim_btn.setProperty("anim_stop", True)
        self.stop_anim_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_anim_btn.clicked.connect(self._on_stop_clicked)
        btn_row.addWidget(self.stop_anim_btn)
        btn_row.addStretch(1)
        c_lay.addLayout(btn_row)

        row.addWidget(self.card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

        if parent is not None:
            parent.installEventFilter(self)

    def eventFilter(self, watched, event: QEvent) -> bool:  # type: ignore[override]
        if watched is self.parent() and event.type() == QEvent.Type.Resize:
            self.sync_to_parent()
        return super().eventFilter(watched, event)

    def sync_to_parent(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())

    def show_loading(self, message: str, detail: str = "") -> None:
        self.update_message(message, detail)
        self.sync_to_parent()
        self.spinner.set_running(True)
        self.stop_anim_btn.setVisible(_ANIMATIONS_ENABLED)
        self.show()
        self.raise_()

    def update_message(self, message: str, detail: str = "") -> None:
        self.msg_lbl.setText(str(message or "Loading…"))
        if detail:
            self.detail_lbl.setText(str(detail))
            self.detail_lbl.show()
        else:
            self.detail_lbl.hide()

    def hide_loading(self) -> None:
        self.spinner.set_running(False)
        self.hide()

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.spinner.apply_theme(self._theme)

    def _on_stop_clicked(self) -> None:
        set_animations_enabled(False)
        self.stop_anim_btn.hide()
        self.animations_stopped.emit()
