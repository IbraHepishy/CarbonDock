"""PySide6 Batch Docking execution & live progress panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.models import LigandStatus, Project
from carbondock.gui.icons import svg_icon
from carbondock.gui.table_utils import SortableTableWidgetItem, ki_to_molar
from carbondock.gui.theme import get_palette, normalize_theme


class DockingPanel(QWidget):
    """Run, cancel, and monitor single or batch ligand docking jobs."""

    start_docking_requested = Signal()
    cancel_requested = Signal()
    rerun_failed_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("docking_panel")
        self._theme = "light"
        self._last_project: Project | None = None

        root = QVBoxLayout(self)

        btn_row = QHBoxLayout()
        self.start_btn = QPushButton("Start Docking", self)
        self.start_btn.setProperty("variant", "primary")
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setProperty("variant", "danger")
        self.cancel_btn.setEnabled(False)
        self.rerun_btn = QPushButton("Re-run Failed", self)

        btn_row.addWidget(self.start_btn)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.rerun_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label = QLabel("Idle — ready to dock.", self)
        self.status_label.setProperty("role", "muted")
        root.addWidget(self.progress_bar)
        root.addWidget(self.status_label)

        self.status_table = QTableWidget(0, 6, self)
        self.status_table.setHorizontalHeaderLabels(
            ["Ligand ID", "Name", "Best Affinity (kcal/mol)", "Est. Ki", "Status", "Message"]
        )
        self.status_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.status_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.status_table.setAlternatingRowColors(True)
        self.status_table.verticalHeader().setVisible(False)
        self.status_table.setSortingEnabled(True)
        root.addWidget(self.status_table, 1)

        self.start_btn.clicked.connect(self.start_docking_requested.emit)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.rerun_btn.clicked.connect(self.rerun_failed_requested.emit)
        self.apply_theme("light")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.start_btn.setIcon(svg_icon("play", color=p["primary_text"], size=15, theme=self._theme))
        self.cancel_btn.setIcon(svg_icon("stop", color=p["danger"], size=14, theme=self._theme))
        self.rerun_btn.setIcon(svg_icon("refresh", color=p["text"], size=14, theme=self._theme))
        if self._last_project is not None:
            self.refresh_from_project(self._last_project)

    def set_running(self, running: bool, message: str | None = None) -> None:
        self.start_btn.setEnabled(not running)
        self.rerun_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if message is not None:
            self.status_label.setText(message)

    def update_progress(self, completed: int, total: int, message: str) -> None:
        pct = int((completed / total) * 100) if total > 0 else 0
        self.progress_bar.setValue(pct)
        self.status_label.setText(f"[{completed}/{total}] {message}")

    def reset(self) -> None:
        """Reset docking progress bar, status label, and per-ligand status table."""
        self.progress_bar.setValue(0)
        self.set_running(False, "Idle — ready to dock.")
        self.refresh_from_project(None)

    def _status_color(self, status: LigandStatus) -> QColor:
        p = get_palette(self._theme)
        if status == LigandStatus.COMPLETED:
            return QColor(p["success"])
        if status == LigandStatus.FAILED:
            return QColor(p["danger"])
        if status in {LigandStatus.DOCKING, LigandStatus.PREPARING, LigandStatus.READY}:
            return QColor(p["primary"])
        if status == LigandStatus.SKIPPED:
            return QColor(p["warning"])
        return QColor(p["muted"])

    def refresh_from_project(self, project: Project | None) -> None:
        self._last_project = project
        ligands = project.ligands if project else []
        was_sorting = self.status_table.isSortingEnabled()
        self.status_table.setSortingEnabled(False)
        try:
            self.status_table.setRowCount(len(ligands))
            for row, lig in enumerate(ligands):
                best = lig.best_target_pose
                aff = f"{best.affinity_kcal:.2f}" if best else "-"
                ki = f"{best.estimated_ki:.2f} {best.ki_unit}" if (best and best.estimated_ki is not None) else "-"
                if lig.error:
                    msg = lig.error
                elif lig.status == LigandStatus.COMPLETED:
                    msg = f"OK | CNN={best.cnn_score:.3f}" if (best and best.cnn_score is not None) else "OK"
                else:
                    msg = ""
                cells: list[tuple[str, object]] = [
                    (lig.id, lig.id),
                    (lig.name, lig.name),
                    (aff, best.affinity_kcal if best else None),
                    (ki, ki_to_molar(best.estimated_ki, best.ki_unit) if best else None),
                    (lig.status.value, lig.status.value),
                    (msg, msg),
                ]
                for col, (text, sort_val) in enumerate(cells):
                    item = SortableTableWidgetItem(text, sort_value=sort_val)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if col == 4:
                        item.setForeground(self._status_color(lig.status))
                    self.status_table.setItem(row, col, item)
        finally:
            self.status_table.setSortingEnabled(was_sorting)
