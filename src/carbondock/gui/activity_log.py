"""Minimized 32 px bottom activity log bar with an expandable resizable drawer."""

from __future__ import annotations

from datetime import datetime
import html
from pathlib import Path

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish


_LEVEL_COLORS = {
    "info": ("#0369A1", "#FFFFFF"),
    "process": ("#475569", "#FFFFFF"),
    "success": ("#15803D", "#FFFFFF"),
    "warning": ("#B45309", "#FFFFFF"),
    "error": ("#B91C1C", "#FFFFFF"),
}


class ActivityLogBar(QWidget):
    """Compact 32 px bottom log status bar paired with a collapsible log drawer."""

    drawer_toggled = Signal(bool)

    BAR_HEIGHT = 32

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("activity_log_bar")
        self._theme = "light"
        self._expanded = False
        self._warn_count = 0
        self._err_count = 0
        self._entries: list[tuple[str, str, str]] = []  # (ts, level, message)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Expandable Drawer (hidden by default)
        self.drawer = QFrame(self)
        self.drawer.setProperty("log_drawer", True)
        self.drawer.setMinimumHeight(130)
        self.drawer.hide()

        d_lay = QVBoxLayout(self.drawer)
        d_lay.setContentsMargins(10, 6, 10, 6)
        d_lay.setSpacing(5)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        d_title = QLabel("Activity Log", self.drawer)
        d_title.setProperty("role", "section_title")
        self.filter_combo = QComboBox(self.drawer)
        self.filter_combo.addItem("All messages", "all")
        self.filter_combo.addItem("Warnings & Errors", "warn_err")
        self.filter_combo.addItem("Errors only", "err")
        self.clear_btn = QPushButton("Clear", self.drawer)
        self.save_btn = QPushButton("Save Log...", self.drawer)
        toolbar.addWidget(d_title)
        toolbar.addWidget(self.filter_combo)
        toolbar.addStretch(1)
        toolbar.addWidget(self.clear_btn)
        toolbar.addWidget(self.save_btn)
        d_lay.addLayout(toolbar)

        self.text_edit = QTextEdit(self.drawer)
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.text_edit.setStyleSheet(
            'font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; '
            "font-size: 8.5pt;"
        )
        d_lay.addWidget(self.text_edit, 1)
        root.addWidget(self.drawer, 1)

        # Minimized 32 px Status Bar
        self.bar = QFrame(self)
        self.bar.setProperty("log_bar", True)
        self.bar.setFixedHeight(self.BAR_HEIGHT)

        b_lay = QHBoxLayout(self.bar)
        b_lay.setContentsMargins(10, 2, 10, 2)
        b_lay.setSpacing(8)

        self.latest_badge = QLabel("INFO", self.bar)
        self.latest_badge.setProperty("pill", "info")
        self.latest_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b_lay.addWidget(self.latest_badge)

        self.latest_msg = QLabel("Ready — CarbonDock initialized.", self.bar)
        self.latest_msg.setProperty("role", "muted")
        self.latest_msg.setStyleSheet("font-size: 8.5pt;")
        b_lay.addWidget(self.latest_msg, 1)

        self.progress_bar = QProgressBar(self.bar)
        self.progress_bar.setFixedWidth(150)
        self.progress_bar.setFixedHeight(16)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.hide()
        b_lay.addWidget(self.progress_bar)

        self.warn_pill = QPushButton("Warn: 0", self.bar)
        self.warn_pill.setProperty("pill", "warn")
        self.warn_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.warn_pill.setToolTip("Open log filtered to Warnings & Errors")
        self.warn_pill.setFixedHeight(22)
        b_lay.addWidget(self.warn_pill)

        self.err_pill = QPushButton("Err: 0", self.bar)
        self.err_pill.setProperty("pill", "err")
        self.err_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.err_pill.setToolTip("Open log filtered to Errors only")
        self.err_pill.setFixedHeight(22)
        b_lay.addWidget(self.err_pill)

        self.expand_btn = QPushButton("Expand ▲", self.bar)
        self.expand_btn.setProperty("variant", "ghost")
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.setFixedHeight(24)
        self.expand_btn.setStyleSheet("font-size: 8.3pt; font-weight: 600; padding: 2px 8px;")
        b_lay.addWidget(self.expand_btn)

        root.addWidget(self.bar)

        self.expand_btn.clicked.connect(lambda: self.set_expanded(not self._expanded))
        self.warn_pill.clicked.connect(lambda: self._open_filtered("warn_err"))
        self.err_pill.clicked.connect(lambda: self._open_filtered("err"))
        self.filter_combo.currentIndexChanged.connect(self._rebuild_view)
        self.clear_btn.clicked.connect(self.clear_logs)
        self.save_btn.clicked.connect(self._save_log)

        self.setMinimumHeight(self.BAR_HEIGHT)
        self.setMaximumHeight(self.BAR_HEIGHT)
        self.apply_theme("light")

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def warn_count(self) -> int:
        return self._warn_count

    @property
    def err_count(self) -> int:
        return self._err_count

    def _open_filtered(self, mode: str) -> None:
        idx = self.filter_combo.findData(mode)
        if idx >= 0:
            self.filter_combo.setCurrentIndex(idx)
        self.set_expanded(True)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.drawer.setVisible(self._expanded)
        if self._expanded:
            self.setMaximumHeight(16777215)
            self.setMinimumHeight(self.BAR_HEIGHT + 130)
            self.expand_btn.setText("Collapse ▼")
            sb = self.text_edit.verticalScrollBar()
            sb.setValue(sb.maximum())
        else:
            self.setMinimumHeight(self.BAR_HEIGHT)
            self.setMaximumHeight(self.BAR_HEIGHT)
            self.expand_btn.setText("Expand ▲")
        self.drawer_toggled.emit(self._expanded)

    def set_progress(self, done: int, total: int, message: str | None = None) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(done, total))
        else:
            self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        if message:
            self.latest_msg.setText(self._single_line(message))
            self.latest_msg.setToolTip(message)

    def clear_progress(self) -> None:
        self.progress_bar.hide()

    def clear_logs(self) -> None:
        self._entries.clear()
        self._warn_count = 0
        self._err_count = 0
        self.warn_pill.setText("Warn: 0")
        self.err_pill.setText("Err: 0")
        self.text_edit.clear()
        self.latest_badge.setText("INFO")
        self.latest_badge.setProperty("pill", "info")
        repolish(self.latest_badge)
        self.latest_msg.setText("Log cleared.")

    @staticmethod
    def _single_line(text: str) -> str:
        first = " ".join(str(text).strip().splitlines())
        return first if len(first) <= 130 else first[:127] + "..."

    def _entry_html(self, ts: str, level: str, message: str) -> str:
        bg, fg = _LEVEL_COLORS.get(level.lower(), ("#334155", "#FFFFFF"))
        ts_color = get_palette(self._theme)["muted"]
        safe_msg = html.escape(str(message)).replace("\n", "<br/>")
        badge = (
            f'<span style="background-color:{bg}; color:{fg}; font-weight:bold; '
            f'border-radius:3px; padding:1px 5px; font-size:7.5pt;">{level.upper()}</span>'
        )
        return f'<span style="color:{ts_color};">[{ts}]</span> {badge} {safe_msg}'

    def _matches_filter(self, level: str) -> bool:
        mode = str(self.filter_combo.currentData() or "all")
        lvl = level.lower()
        if mode == "err":
            return lvl == "error"
        if mode == "warn_err":
            return lvl in {"warning", "error"}
        return True

    def _rebuild_view(self) -> None:
        self.text_edit.clear()
        for ts, level, message in self._entries:
            if self._matches_filter(level):
                self.text_edit.append(self._entry_html(ts, level, message))
        sb = self.text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    @Slot(str, str)
    def append_log(self, level: str, message: str) -> None:
        lvl = level.lower().strip() or "info"
        ts = datetime.now().strftime("%H:%M:%S")
        msg_str = str(message)
        self._entries.append((ts, lvl, msg_str))
        if lvl == "warning":
            self._warn_count += 1
            self.warn_pill.setText(f"Warn: {self._warn_count}")
        elif lvl == "error":
            self._err_count += 1
            self.err_pill.setText(f"Err: {self._err_count}")

        pill_map = {
            "info": "info",
            "process": "neutral",
            "success": "ok",
            "warning": "warn",
            "error": "err",
        }
        self.latest_badge.setText(lvl.upper())
        self.latest_badge.setProperty("pill", pill_map.get(lvl, "neutral"))
        repolish(self.latest_badge)
        self.latest_msg.setText(self._single_line(msg_str))
        self.latest_msg.setToolTip(msg_str)

        if self._matches_filter(lvl):
            self.text_edit.append(self._entry_html(ts, lvl, msg_str))
            sb = self.text_edit.verticalScrollBar()
            sb.setValue(sb.maximum())

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.clear_btn.setIcon(svg_icon("trash", color=p["muted"], size=13, theme=self._theme))
        self.save_btn.setIcon(svg_icon("save", color=p["primary"], size=13, theme=self._theme))
        self._rebuild_view()

    def _save_log(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save CarbonDock Log",
            "carbondock_session.log",
            "Log Files (*.log *.txt);;All Files (*)",
        )
        if path_str:
            Path(path_str).write_text(self.text_edit.toPlainText(), encoding="utf-8")
