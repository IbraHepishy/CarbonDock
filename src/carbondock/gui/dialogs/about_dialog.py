"""Branded About CarbonDock dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
from carbondock.gui.theme import get_palette, load_app_pixmap


class _AboutDialog(QDialog):
    """Branded About CarbonDock dialog with icon, attribution, and citation copy."""

    def __init__(self, parent: QWidget | None = None, theme_name: str = "light") -> None:
        super().__init__(parent)
        self.setWindowTitle("About CarbonDock")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(14)
        icon_lbl = QLabel(self)
        pm = load_app_pixmap(72)
        if not pm.isNull():
            icon_lbl.setPixmap(pm)
        icon_lbl.setFixedSize(72, 72)
        header.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        name_lbl = QLabel(f"CarbonDock  v{__version__}", self)
        name_lbl.setProperty("role", "lobby_title")
        tag_lbl = QLabel("Cross-Platform Molecular Docking & Interaction Profiling Suite", self)
        tag_lbl.setProperty("role", "muted")
        repo_lbl = QLabel(
            f'<a href="https://github.com/IbraHepishy/CarbonDock" style="color:{get_palette(theme_name)["info"]};">github.com/IbraHepishy/CarbonDock</a>',
            self,
        )
        repo_lbl.setOpenExternalLinks(True)
        title_col.addWidget(name_lbl)
        title_col.addWidget(tag_lbl)
        title_col.addWidget(repo_lbl)
        header.addLayout(title_col, 1)
        layout.addLayout(header)

        body = QLabel(
            "Dual-UI medicinal chemistry docking workbench (Basic Autopilot + Advanced 8-Step Workbench) "
            "supporting AutoDock Vina, AutoDock4/4Zn, Smina, GNINA (CNN), multi-engine consensus ranking "
            "(ECR / Mean Rank / Z-Score), 5-layer Pose Audit, persistent 3Dmol.js + 2D inspection, "
            "and native PLIP / optional ProLIF interaction profiling.\n\n"
            "Authored by Ibrahim Hepishy. Licensed under GNU GPLv3.",
            self,
        )
        body.setWordWrap(True)
        body.setProperty("role", "muted")
        layout.addWidget(body)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("Copy Citation", self)
        close_btn = QPushButton("Close", self)
        close_btn.setProperty("variant", "primary")
        btn_row.addWidget(copy_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        copy_btn.clicked.connect(self._copy_citation)
        close_btn.clicked.connect(self.accept)

    def _copy_citation(self) -> None:
        text = (
            f"Hepishy I. CarbonDock v{__version__}: Cross-Platform Molecular Docking "
            "& Interaction Profiling Suite. https://github.com/IbraHepishy/CarbonDock"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        QMessageBox.information(self, "Citation Copied", f"Copied citation:\n\n{text}")
