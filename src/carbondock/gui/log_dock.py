"""Dockable, thread-safe log viewer widget for PySide6."""

from __future__ import annotations

from datetime import datetime
import html
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme


_LEVEL_COLORS = {
    "info": ("#0369A1", "#FFFFFF"),
    "process": ("#475569", "#FFFFFF"),
    "success": ("#15803D", "#FFFFFF"),
    "warning": ("#B45309", "#FFFFFF"),
    "error": ("#B91C1C", "#FFFFFF"),
}


class LogDockWidget(QDockWidget):
    """Right-dockable log panel receiving all messages via Qt signals."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("CarbonDock Log", parent)
        self.setObjectName("log_dock")
        self._theme = "light"
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)

        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.text_edit = QTextEdit(container)
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.text_edit.setStyleSheet(
            'font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; '
            "font-size: 8.5pt;"
        )
        layout.addWidget(self.text_edit, 1)

        btn_row = QHBoxLayout()
        self.clear_btn = QPushButton("Clear", container)
        self.save_btn = QPushButton("Save Log...", container)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

        self.setWidget(container)

        self.clear_btn.clicked.connect(self.text_edit.clear)
        self.save_btn.clicked.connect(self._save_log)
        self.apply_theme("light")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.clear_btn.setIcon(svg_icon("trash", color=p["muted"], size=14, theme=self._theme))
        self.save_btn.setIcon(svg_icon("save", color=p["primary"], size=14, theme=self._theme))

    @Slot(str, str)
    def append_log(self, level: str, message: str) -> None:
        bg, fg = _LEVEL_COLORS.get(level.lower(), ("#334155", "#FFFFFF"))
        ts_color = get_palette(self._theme)["muted"]
        ts = datetime.now().strftime("%H:%M:%S")
        safe_msg = html.escape(str(message)).replace("\n", "<br/>")
        badge = (
            f'<span style="background-color:{bg}; color:{fg}; font-weight:bold; '
            f'border-radius:3px; padding:1px 5px; font-size:7.5pt;">{level.upper()}</span>'
        )
        self.text_edit.append(f'<span style="color:{ts_color};">[{ts}]</span> {badge} {safe_msg}')
        sb = self.text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _save_log(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save CarbonDock Log",
            "carbondock_session.log",
            "Log Files (*.log *.txt);;All Files (*)",
        )
        if path_str:
            Path(path_str).write_text(self.text_edit.toPlainText(), encoding="utf-8")
