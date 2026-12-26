"""Lightweight 30 FPS QPainter molecular processing spinner with global pause/resume control."""

from __future__ import annotations

import math
import weakref

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPaintEvent, QPainter, QPen
from PySide6.QtWidgets import QWidget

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
