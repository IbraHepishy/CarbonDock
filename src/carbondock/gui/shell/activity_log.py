"""Minimized 32px bottom activity log bar with Stitch dark monospace multi-app console drawer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import html
from pathlib import Path
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.gui.shell.busy_indicator import MolecularSpinnerWidget, are_animations_enabled, set_animations_enabled
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish

LOG_SOURCES: tuple[str, ...] = (
    "App",
    "Vina",
    "Smina",
    "GNINA",
    "AutoDock4",
    "RDKit / Prep",
    "PDB2PQR / PDBFixer",
    "Pockets",
    "PLIP / ProLIF",
)

LOG_SEVERITIES: tuple[str, ...] = ("info", "process", "success", "warning", "error")

_SOURCE_SLUGS: dict[str, str] = {
    "App": "app",
    "Vina": "vina",
    "Smina": "smina",
    "GNINA": "gnina",
    "AutoDock4": "autodock4",
    "RDKit / Prep": "rdkit_prep",
    "PDB2PQR / PDBFixer": "pdb2pqr_pdbfixer",
    "Pockets": "pockets",
    "PLIP / ProLIF": "plip_prolif",
}

_SOURCE_LOWER: dict[str, str] = {s.lower(): s for s in LOG_SOURCES}

_PREFIX_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\[?\bgnina\b", re.IGNORECASE), "GNINA"),
    (re.compile(r"\[?\bsmina\b", re.IGNORECASE), "Smina"),
    (re.compile(r"\[?\b(autodock\s*vina|vina)\b", re.IGNORECASE), "Vina"),
    (re.compile(r"\[?\b(autodock4zn|autodock4|autogrid4|ad4zn|ad4)\b", re.IGNORECASE), "AutoDock4"),
    (re.compile(r"\b(plip|prolif)\b", re.IGNORECASE), "PLIP / ProLIF"),
    (re.compile(r"\b(pdb2pqr|pdbfixer|propka|openmm)\b", re.IGNORECASE), "PDB2PQR / PDBFixer"),
    (re.compile(r"\b(pykvfinder|fpocket|p2rank|pocket)\b", re.IGNORECASE), "Pockets"),
    (re.compile(r"\b(rdkit|meeko|dimorphite|obabel|open babel|ligand|admet)\b", re.IGNORECASE), "RDKit / Prep"),
)

# Dark viewport console colors (matches Stitch #0F1419 console regardless of Light/Dark app chrome)
_CONSOLE_TS = "#7D858E"
_CONSOLE_FG = "#E2E8F0"
_CONSOLE_SOURCE_OK = "#26B8A8"
_CONSOLE_SOURCE_WARN = "#FAB017"
_CONSOLE_SOURCE_ERR = "#FFB4AB"
_CONSOLE_LEVEL_STYLE: dict[str, tuple[str, str | None]] = {
    "info": ("#3EAEDE", None),
    "process": ("#26B8A8", None),
    "success": ("#6EE7B7", None),
    "warning": ("#FAB017", None),
    "error": ("#FFDAD6", "#5C1216"),
}


@dataclass(frozen=True)
class LogEntry:
    """Structured log entry tagged with originating tool source and severity."""

    timestamp: str
    level: str
    source: str
    message: str


def classify_log_source(message: str, explicit_source: str | None = None) -> str:
    """Normalize an explicit source tag or auto-classify legacy prefixed messages."""
    if explicit_source:
        raw = str(explicit_source).strip()
        if raw.lower() in _SOURCE_LOWER:
            return _SOURCE_LOWER[raw.lower()]
        for pat, canonical in _PREFIX_PATTERNS:
            if pat.search(raw):
                return canonical
        return "App"
    text = str(message or "")
    for pat, canonical in _PREFIX_PATTERNS:
        if pat.search(text):
            return canonical
    return "App"


class ActivityLogBar(QWidget):
    """Compact 32px bottom log bar paired with a Stitch-style dark monospace console drawer."""

    drawer_toggled = Signal(bool)
    full_page_toggled = Signal(bool)
    animations_stopped = Signal()

    BAR_HEIGHT = 32
    DRAWER_MIN_HEIGHT = 110

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("activity_log_bar")
        self._theme = "light"
        self._expanded = False
        self._full_page = False
        self._entries: list[LogEntry] = []
        self._sev_counts: dict[str, int] = {s: 0 for s in LOG_SEVERITIES}
        self._source_counts: dict[str, int] = {s: 0 for s in LOG_SOURCES}
        self._source_warns: dict[str, int] = {s: 0 for s in LOG_SOURCES}
        self._source_errs: dict[str, int] = {s: 0 for s in LOG_SOURCES}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Expandable Drawer (hidden by default)
        self.drawer = QFrame(self)
        self.drawer.setObjectName("log_drawer")
        self.drawer.setProperty("log_drawer", True)
        self.drawer.setMinimumHeight(self.DRAWER_MIN_HEIGHT)
        self.drawer.hide()

        d_lay = QVBoxLayout(self.drawer)
        d_lay.setContentsMargins(0, 0, 0, 0)
        d_lay.setSpacing(0)

        # Row 1: Toolbar (Title, Severity Toggles, Search, Auto-scroll, Clear, Export, Collapse)
        toolbar_frame = QFrame(self.drawer)
        toolbar_frame.setProperty("log_toolbar", True)
        toolbar = QHBoxLayout(toolbar_frame)
        toolbar.setContentsMargins(14, 6, 10, 6)
        toolbar.setSpacing(8)

        self.drawer_icon_lbl = QLabel(toolbar_frame)
        self.drawer_icon_lbl.setFixedSize(16, 16)
        self.drawer_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        toolbar.addWidget(self.drawer_icon_lbl)

        d_title = QLabel("Multi-App Activity Log", toolbar_frame)
        d_title.setProperty("role", "title_md")
        toolbar.addWidget(d_title)

        self.severity_btns: dict[str, QPushButton] = {}
        for sev in LOG_SEVERITIES:
            btn = QPushButton(f"{sev.capitalize()} (0)", toolbar_frame)
            btn.setObjectName(f"log_sev_{sev}")
            btn.setProperty("sev_chip", sev)
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.severity_btns[sev] = btn
            toolbar.addWidget(btn)

        toolbar.addStretch(1)

        self.search_edit = QLineEdit(toolbar_frame)
        self.search_edit.setObjectName("log_search_edit")
        self.search_edit.setPlaceholderText("Filter logs, PDB, or ligand…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(180)
        self.search_edit.setMaximumWidth(230)
        toolbar.addWidget(self.search_edit)

        self.reset_filters_btn = QPushButton("Reset Filters", toolbar_frame)
        self.reset_filters_btn.setObjectName("log_btn_reset_filters")
        self.reset_filters_btn.setProperty("header_btn", "bordered")
        self.reset_filters_btn.setToolTip("Clear search text and re-enable all severity & tool source filters")
        self.reset_filters_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.reset_filters_btn)

        self.autoscroll_btn = QPushButton("Auto-scroll", toolbar_frame)
        self.autoscroll_btn.setObjectName("log_btn_autoscroll")
        self.autoscroll_btn.setProperty("sev_chip", "process")
        self.autoscroll_btn.setCheckable(True)
        self.autoscroll_btn.setChecked(True)
        self.autoscroll_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.autoscroll_btn)

        self.clear_btn = QPushButton("Clear", toolbar_frame)
        self.clear_btn.setObjectName("log_btn_clear")
        self.clear_btn.setProperty("header_btn", "bordered")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.clear_btn)

        self.save_btn = QPushButton("Export", toolbar_frame)
        self.save_btn.setObjectName("log_btn_save")
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.save_btn)

        self.full_page_btn = QPushButton("Full Page", toolbar_frame)
        self.full_page_btn.setObjectName("log_btn_full_page")
        self.full_page_btn.setProperty("header_btn", "bordered")
        self.full_page_btn.setCheckable(True)
        self.full_page_btn.setToolTip("Toggle full-page view of the Activity Log")
        self.full_page_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.full_page_btn)

        self.collapse_drawer_btn = QPushButton(toolbar_frame)
        self.collapse_drawer_btn.setObjectName("log_btn_collapse_drawer")
        self.collapse_drawer_btn.setProperty("header_btn", "ghost")
        self.collapse_drawer_btn.setFixedSize(26, 26)
        self.collapse_drawer_btn.setToolTip("Collapse Activity Log")
        self.collapse_drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.collapse_drawer_btn)
        d_lay.addWidget(toolbar_frame)

        # Row 2: Per-App Source Filter Chips with live counts & W/E annotations
        src_frame = QFrame(self.drawer)
        src_frame.setProperty("log_sources_bar", True)
        src_row = QHBoxLayout(src_frame)
        src_row.setContentsMargins(14, 5, 14, 5)
        src_row.setSpacing(6)

        self.all_sources_btn = QPushButton("All (0)", src_frame)
        self.all_sources_btn.setObjectName("log_chip_all")
        self.all_sources_btn.setProperty("log_chip_all", True)
        self.all_sources_btn.setProperty("all_active", True)
        self.all_sources_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_sources_btn.setToolTip("Show logs from all tools")
        src_row.addWidget(self.all_sources_btn)

        self.source_chips: dict[str, QPushButton] = {}
        for src in LOG_SOURCES:
            chip = QPushButton(src, src_frame)
            chip.setObjectName(f"log_chip_{_SOURCE_SLUGS[src]}")
            chip.setProperty("log_chip", True)
            chip.setCheckable(True)
            chip.setChecked(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(f"Show/hide {src} messages")
            self.source_chips[src] = chip
            src_row.addWidget(chip)

        src_row.addStretch(1)
        d_lay.addWidget(src_frame)

        # Dark Monospace Console Stream (#0F1419 via QSS)
        self.text_edit = QTextEdit(self.drawer)
        self.text_edit.setObjectName("log_text_edit")
        self.text_edit.setProperty("mono", True)
        self.text_edit.setReadOnly(True)
        self.text_edit.setMinimumHeight(56)
        self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        d_lay.addWidget(self.text_edit, 1)
        root.addWidget(self.drawer, 1)

        # Minimized 32px Single-Line Status Bar
        self.bar = QFrame(self)
        self.bar.setObjectName("log_status_bar")
        self.bar.setProperty("log_bar", True)
        self.bar.setFixedHeight(self.BAR_HEIGHT)

        b_lay = QHBoxLayout(self.bar)
        b_lay.setContentsMargins(14, 2, 12, 2)
        b_lay.setSpacing(8)

        self.bar_icon_lbl = QLabel(self.bar)
        self.bar_icon_lbl.setFixedSize(14, 14)
        self.bar_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b_lay.addWidget(self.bar_icon_lbl)

        bar_title = QLabel("Activity Log", self.bar)
        bar_title.setProperty("role", "step_title")
        b_lay.addWidget(bar_title)

        self.info_pill = QPushButton("0 Info", self.bar)
        self.info_pill.setObjectName("log_bar_info")
        self.info_pill.setProperty("bar_count", "info")
        self.info_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.info_pill.setFixedHeight(20)
        b_lay.addWidget(self.info_pill)

        self.process_pill = QPushButton("0 Process", self.bar)
        self.process_pill.setObjectName("log_bar_process")
        self.process_pill.setProperty("bar_count", "process")
        self.process_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.process_pill.setFixedHeight(20)
        b_lay.addWidget(self.process_pill)

        self.warn_pill = QPushButton("0 Warn", self.bar)
        self.warn_pill.setObjectName("log_btn_warn")
        self.warn_pill.setProperty("bar_count", "warn")
        self.warn_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.warn_pill.setToolTip("Open log filtered to Warnings & Errors")
        self.warn_pill.setFixedHeight(20)
        b_lay.addWidget(self.warn_pill)

        self.err_pill = QPushButton("0 Error", self.bar)
        self.err_pill.setObjectName("log_btn_err")
        self.err_pill.setProperty("bar_count", "err")
        self.err_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.err_pill.setToolTip("Open log filtered to Errors only")
        self.err_pill.setFixedHeight(20)
        b_lay.addWidget(self.err_pill)

        # Compatibility attributes kept hidden to preserve clean Stitch bar layout
        self.latest_badge = QLabel("INFO", self.bar)
        self.latest_badge.hide()
        self.latest_source_lbl = QLabel("App", self.bar)
        self.latest_source_lbl.hide()

        self.latest_msg = QLabel("Ready — CarbonDock initialized.", self.bar)
        self.latest_msg.setProperty("mono", True)
        self.latest_msg.setProperty("role", "log_summary")
        b_lay.addWidget(self.latest_msg, 1)

        self.busy_spinner = MolecularSpinnerWidget(self.bar, size=16)
        self.busy_spinner.hide()
        b_lay.addWidget(self.busy_spinner)

        self.stop_anim_btn = QPushButton("Stop Anim", self.bar)
        self.stop_anim_btn.setObjectName("log_btn_stop_anim")
        self.stop_anim_btn.setProperty("anim_stop", True)
        self.stop_anim_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_anim_btn.setToolTip("Stop processing animation (work continues in background)")
        self.stop_anim_btn.setFixedHeight(20)
        self.stop_anim_btn.hide()
        b_lay.addWidget(self.stop_anim_btn)

        self.progress_bar = QProgressBar(self.bar)
        self.progress_bar.setFixedWidth(150)
        self.progress_bar.setFixedHeight(14)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.hide()
        b_lay.addWidget(self.progress_bar)

        self.expand_btn = QPushButton("Expand Log", self.bar)
        self.expand_btn.setObjectName("log_btn_expand")
        self.expand_btn.setProperty("header_btn", "ghost")
        self.expand_btn.setProperty("role", "log_toggle")
        self.expand_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.setFixedHeight(24)
        b_lay.addWidget(self.expand_btn)

        root.addWidget(self.bar)

        # Wire events
        self.expand_btn.clicked.connect(lambda: self.set_expanded(not self._expanded))
        self.collapse_drawer_btn.clicked.connect(lambda: self.set_expanded(False))
        self.info_pill.clicked.connect(lambda: self._open_severity_filter({"info"}))
        self.process_pill.clicked.connect(lambda: self._open_severity_filter({"process"}))
        self.warn_pill.clicked.connect(lambda: self._open_severity_filter({"warning", "error"}))
        self.err_pill.clicked.connect(lambda: self._open_severity_filter({"error"}))
        self.all_sources_btn.clicked.connect(self._enable_all_sources)
        self.reset_filters_btn.clicked.connect(self.reset_filters)
        self.full_page_btn.clicked.connect(lambda checked: self.set_full_page(bool(checked)))
        self.search_edit.textChanged.connect(self._rebuild_view)
        for btn in self.severity_btns.values():
            btn.toggled.connect(self._rebuild_view)
        for chip in self.source_chips.values():
            chip.toggled.connect(self._on_source_chip_toggled)
        self.clear_btn.clicked.connect(self.clear_logs)
        self.save_btn.clicked.connect(self._save_log)
        self.stop_anim_btn.clicked.connect(self._on_stop_anim_clicked)

        self.setMinimumHeight(self.BAR_HEIGHT)
        self.setMaximumHeight(self.BAR_HEIGHT)
        self.apply_theme("light")

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def is_full_page(self) -> bool:
        return self._full_page

    @property
    def warn_count(self) -> int:
        return self._sev_counts.get("warning", 0)

    @property
    def err_count(self) -> int:
        return self._sev_counts.get("error", 0)

    @property
    def entries(self) -> list[LogEntry]:
        return list(self._entries)

    @property
    def source_counts(self) -> dict[str, int]:
        return dict(self._source_counts)

    def _refresh_all_btn_state(self) -> None:
        all_checked = all(c.isChecked() for c in self.source_chips.values())
        self.all_sources_btn.setProperty("all_active", "true" if all_checked else "false")
        self.all_sources_btn.setText(f"All ({len(self._entries)})")
        repolish(self.all_sources_btn)

    def _on_source_chip_toggled(self, _checked: bool) -> None:
        self._refresh_all_btn_state()
        self._rebuild_view()

    def _enable_all_sources(self) -> None:
        for chip in self.source_chips.values():
            chip.blockSignals(True)
            chip.setChecked(True)
            chip.blockSignals(False)
        self._refresh_all_btn_state()
        self._rebuild_view()

    def reset_filters(self) -> None:
        """Clear search text and re-enable all severity and tool source filters."""
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        for btn in self.severity_btns.values():
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)
        for chip in self.source_chips.values():
            chip.blockSignals(True)
            chip.setChecked(True)
            chip.blockSignals(False)
        self._refresh_all_btn_state()
        self._rebuild_view()

    def set_full_page(self, enabled: bool) -> None:
        """Expand or restore the Activity Log drawer to full main-window height."""
        want = bool(enabled)
        if want and not self._expanded:
            self.set_expanded(True)
        if self._full_page == want:
            self.full_page_btn.blockSignals(True)
            self.full_page_btn.setChecked(want)
            self.full_page_btn.blockSignals(False)
            return
        self._full_page = want
        p = get_palette(self._theme)
        self.full_page_btn.blockSignals(True)
        self.full_page_btn.setChecked(want)
        self.full_page_btn.blockSignals(False)
        self.full_page_btn.setText("Exit Full Page" if want else "Full Page")
        self.full_page_btn.setIcon(
            svg_icon("minimize" if want else "maximize", color=p["text"], size=13, theme=self._theme)
        )
        self.full_page_toggled.emit(want)

    def _open_severity_filter(self, allowed: set[str]) -> None:
        for sev, btn in self.severity_btns.items():
            btn.blockSignals(True)
            btn.setChecked(sev in allowed)
            btn.blockSignals(False)
        self._enable_all_sources()
        self.set_expanded(True)

    def set_expanded(self, expanded: bool) -> None:
        new_exp = bool(expanded)
        if not new_exp and self._full_page:
            self._full_page = False
            p_fp = get_palette(self._theme)
            self.full_page_btn.blockSignals(True)
            self.full_page_btn.setChecked(False)
            self.full_page_btn.blockSignals(False)
            self.full_page_btn.setText("Full Page")
            self.full_page_btn.setIcon(svg_icon("maximize", color=p_fp["text"], size=13, theme=self._theme))
            self.full_page_toggled.emit(False)
        self._expanded = new_exp
        self.drawer.setVisible(self._expanded)
        p = get_palette(self._theme)
        if self._expanded:
            self.setMaximumHeight(16777215)
            self.setMinimumHeight(self.BAR_HEIGHT + self.DRAWER_MIN_HEIGHT)
            self.expand_btn.setText("Collapse")
            self.expand_btn.setIcon(svg_icon("chevron-down", color=p["primary"], size=13, theme=self._theme))
            if self.autoscroll_btn.isChecked():
                sb = self.text_edit.verticalScrollBar()
                sb.setValue(sb.maximum())
        else:
            self.setMinimumHeight(self.BAR_HEIGHT)
            self.setMaximumHeight(self.BAR_HEIGHT)
            self.expand_btn.setText("Expand Log")
            self.expand_btn.setIcon(svg_icon("chevron-up", color=p["primary"], size=13, theme=self._theme))
        self.drawer_toggled.emit(self._expanded)

    def set_busy(self, busy: bool, message: str | None = None) -> None:
        """Show/hide lightweight processing spinner and Stop Anim button."""
        is_busy = bool(busy)
        self.busy_spinner.set_running(is_busy)
        self.stop_anim_btn.setVisible(is_busy and are_animations_enabled())
        if message:
            self.latest_msg.setText(self._single_line(message))
            self.latest_msg.setToolTip(message)

    def _on_stop_anim_clicked(self) -> None:
        set_animations_enabled(False)
        self.stop_anim_btn.hide()
        self.animations_stopped.emit()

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
        self._sev_counts = {s: 0 for s in LOG_SEVERITIES}
        self._source_counts = {s: 0 for s in LOG_SOURCES}
        self._source_warns = {s: 0 for s in LOG_SOURCES}
        self._source_errs = {s: 0 for s in LOG_SOURCES}
        self._refresh_counts_ui()
        self.text_edit.clear()
        self.latest_badge.setText("INFO")
        self.latest_source_lbl.setText("App")
        self.latest_msg.setText("Log cleared.")

    def _refresh_counts_ui(self) -> None:
        self.info_pill.setText(f"{self._sev_counts['info']} Info")
        self.process_pill.setText(f"{self._sev_counts['process']} Process")
        self.warn_pill.setText(f"{self._sev_counts['warning']} Warn")
        self.err_pill.setText(f"{self._sev_counts['error']} Error")
        for sev, btn in self.severity_btns.items():
            btn.setText(f"{sev.capitalize()} ({self._sev_counts.get(sev, 0)})")
        for src, chip in self.source_chips.items():
            n = self._source_counts.get(src, 0)
            w = self._source_warns.get(src, 0)
            e = self._source_errs.get(src, 0)
            if n == 0:
                chip.setText(src)
            else:
                parts = [str(n)]
                if w:
                    parts.append(f"{w}W")
                if e:
                    parts.append(f"{e}E")
                chip.setText(f"{src} ({' · '.join(parts)})")
        self._refresh_all_btn_state()

    @staticmethod
    def _single_line(text: str) -> str:
        first = " ".join(str(text).strip().splitlines())
        return first if len(first) <= 130 else first[:127] + "..."

    def _entry_html(self, entry: LogEntry) -> str:
        lvl = entry.level.lower()
        lvl_fg, lvl_bg = _CONSOLE_LEVEL_STYLE.get(lvl, (_CONSOLE_FG, None))
        src_col = _CONSOLE_SOURCE_OK
        if lvl == "warning":
            src_col = _CONSOLE_SOURCE_WARN
        elif lvl == "error":
            src_col = _CONSOLE_SOURCE_ERR

        src_tag = f"[{entry.source}]".ljust(20)
        lvl_tag = f"[{lvl.upper()}]"
        safe_src = html.escape(src_tag).replace(" ", "&nbsp;")
        safe_lvl = html.escape(lvl_tag)
        safe_msg = html.escape(entry.message).replace("\n", "<br/>")

        if lvl_bg:
            lvl_pad = "&nbsp;" * max(1, 10 - len(lvl_tag) - 1)
            lvl_span = (
                f'<span style="background-color:{lvl_bg}; color:{lvl_fg}; font-weight:600;">'
                f"{safe_lvl}&nbsp;</span>{lvl_pad}"
            )
        else:
            lvl_pad = "&nbsp;" * max(1, 10 - len(lvl_tag))
            lvl_span = f'<span style="color:{lvl_fg}; font-weight:600;">{safe_lvl}</span>{lvl_pad}'

        return (
            f'<span style="color:{_CONSOLE_TS};">{entry.timestamp}</span>&nbsp;&nbsp;'
            f'<span style="color:{src_col}; font-weight:500;">{safe_src}</span>&nbsp;'
            f"{lvl_span}"
            f'<span style="color:{_CONSOLE_FG};">{safe_msg}</span>'
        )

    def _matches_filter(self, entry: LogEntry) -> bool:
        sev_btn = self.severity_btns.get(entry.level.lower())
        if sev_btn is not None and not sev_btn.isChecked():
            return False
        src_chip = self.source_chips.get(entry.source)
        if src_chip is not None and not src_chip.isChecked():
            return False
        needle = self.search_edit.text().strip().lower()
        if needle and needle not in entry.message.lower() and needle not in entry.source.lower():
            return False
        return True

    def _rebuild_view(self) -> None:
        self.text_edit.clear()
        for entry in self._entries:
            if self._matches_filter(entry):
                self.text_edit.append(self._entry_html(entry))
        if self.autoscroll_btn.isChecked():
            sb = self.text_edit.verticalScrollBar()
            sb.setValue(sb.maximum())

    def append_log(self, level: str, message: str, source: str | None = None) -> None:
        """Append a log entry (accepts both 2-arg Qt Signal(str, str) and explicit source)."""
        lvl = level.lower().strip() or "info"
        if lvl not in self._sev_counts:
            lvl = "info"
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg_str = str(message)
        src = classify_log_source(msg_str, explicit_source=source)
        entry = LogEntry(timestamp=ts, level=lvl, source=src, message=msg_str)
        self._entries.append(entry)

        self._sev_counts[lvl] += 1
        self._source_counts[src] = self._source_counts.get(src, 0) + 1
        if lvl == "warning":
            self._source_warns[src] = self._source_warns.get(src, 0) + 1
        elif lvl == "error":
            self._source_errs[src] = self._source_errs.get(src, 0) + 1
        self._refresh_counts_ui()

        self.latest_badge.setText(lvl.upper())
        self.latest_source_lbl.setText(src)
        short_ts = ts[:8]
        summary = f"[{short_ts}] [{src}] {self._single_line(msg_str)}"
        self.latest_msg.setText(summary)
        self.latest_msg.setToolTip(msg_str)

        if self._matches_filter(entry):
            self.text_edit.append(self._entry_html(entry))
            if self.autoscroll_btn.isChecked():
                sb = self.text_edit.verticalScrollBar()
                sb.setValue(sb.maximum())

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.busy_spinner.apply_theme(self._theme)
        self.bar_icon_lbl.setPixmap(svg_icon("terminal", color=p["muted"], size=14, theme=self._theme).pixmap(14, 14))
        self.drawer_icon_lbl.setPixmap(svg_icon("terminal", color=p["primary"], size=15, theme=self._theme).pixmap(15, 15))
        self.autoscroll_btn.setIcon(svg_icon("arrow-down-to-line", color=p["primary"], size=13, theme=self._theme))
        self.reset_filters_btn.setIcon(svg_icon("reset", color=p["text"], size=13, theme=self._theme))
        self.save_btn.setIcon(svg_icon("download", color=p["primary_text"], size=13, theme=self._theme))
        self.full_page_btn.setIcon(
            svg_icon("minimize" if self._full_page else "maximize", color=p["text"], size=13, theme=self._theme)
        )
        self.collapse_drawer_btn.setIcon(svg_icon("chevron-down", color=p["muted"], size=14, theme=self._theme))
        chev = "chevron-down" if self._expanded else "chevron-up"
        self.expand_btn.setIcon(svg_icon(chev, color=p["primary"], size=13, theme=self._theme))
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
