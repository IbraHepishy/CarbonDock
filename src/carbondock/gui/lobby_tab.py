"""PySide6 Lobby dashboard for selecting docking backend, viewing tool readiness, and reopening projects."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
from carbondock.core.models import DockingProgram
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, load_app_pixmap, repolish


class LobbyTab(QWidget):
    """Modern landing dashboard for choosing docking engine or reopening recent projects."""

    program_selected = Signal(object)  # DockingProgram
    analyze_requested = Signal()
    open_recent_requested = Signal(str)
    open_environment_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("lobby_tab")
        self._theme = "light"
        self._has_smina = False
        self._has_gnina = False
        self._card_icon_labels: dict[str, QLabel] = {}
        self._card_buttons: dict[str, QPushButton] = {}
        self._card_labels: dict[str, QLabel] = {}
        self._status_pills: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        # Hero Banner
        hero = QFrame(self)
        hero.setProperty("hero", True)
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(24, 18, 24, 18)
        hero_layout.setSpacing(18)

        self.logo_label = QLabel(hero)
        pm = load_app_pixmap(76)
        if not pm.isNull():
            self.logo_label.setPixmap(pm)
        self.logo_label.setFixedSize(76, 76)
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(self.logo_label)

        title_col = QVBoxLayout()
        title_col.setSpacing(6)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title = QLabel("CarbonDock", hero)
        title.setProperty("role", "title")
        version_pill = QLabel(f"v{__version__}", hero)
        version_pill.setProperty("pill", "version")
        version_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_row.addWidget(title)
        title_row.addWidget(version_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        subtitle = QLabel(
            "Cross-platform molecular docking for single ligands, off-target selectivity, "
            "and multi-ligand series screening with AutoDock Vina, AutoDock4/4Zn, Smina, GNINA, and native PLIP profiling.",
            hero,
        )
        subtitle.setProperty("role", "subtitle")
        subtitle.setWordWrap(True)

        title_col.addLayout(title_row)
        title_col.addWidget(subtitle)
        hero_layout.addLayout(title_col, 1)
        root.addWidget(hero)

        # Engine & Analysis Cards (2x3)
        grid = QGridLayout()
        grid.setSpacing(14)

        cards = [
            (
                "vina",
                "AutoDock Vina",
                "Open Vina Workflow",
                "• Single & batch ligand-series docking\n• Off-target selectivity & scoring\n• Vina, Vinardo & AD4 force fields",
                lambda: self.program_selected.emit(DockingProgram.VINA),
                True,
                0,
                0,
            ),
            (
                "ad4",
                "AutoDock4",
                "Open AutoDock4",
                "• AutoGrid4 + AutoDock4 GA-LS\n• Shared grid-map cache for series\n• Off-target & scoring modes",
                lambda: self.program_selected.emit(DockingProgram.AD4),
                False,
                0,
                1,
            ),
            (
                "ad4zn",
                "AutoDock4Zn",
                "Open AutoDock4Zn",
                "• Zinc metalloprotein force field\n• Tetrahedral TZ pseudo-atoms\n• Shared grid-map optimization",
                lambda: self.program_selected.emit(DockingProgram.AD4ZN),
                False,
                0,
                2,
            ),
            (
                "smina",
                "Smina",
                "Open Smina Tab",
                "• Dedicated Smina workflow tab\n• Vinardo, AD4 & dkoes scoring\n• Uses user-supplied smina binary",
                lambda: self.program_selected.emit(DockingProgram.SMINA),
                False,
                1,
                0,
            ),
            (
                "gnina",
                "GNINA (CNN)",
                "Open GNINA Tab",
                "• Deep-learning CNN rescoring & refinement\n• CNN pose score, affinity & CNN_VS\n• Uses user-supplied gnina binary",
                lambda: self.program_selected.emit(DockingProgram.GNINA),
                False,
                1,
                1,
            ),
            (
                "results",
                "Analyze Results & PLIP",
                "Open Results && PLIP",
                "• Load project.carbondock.json files\n• Ranking, RMSD & PyMOL alignment\n• Batch PLIP, XLSX & SVG heatmaps",
                self.analyze_requested.emit,
                True,
                1,
                2,
            ),
        ]

        for key, heading, cta, desc, callback, is_primary, row, col in cards:
            card = QFrame(self)
            card.setProperty("card", True)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(16, 14, 16, 14)
            card_layout.setSpacing(10)

            header_row = QHBoxLayout()
            header_row.setSpacing(8)
            icon_lbl = QLabel(card)
            icon_lbl.setFixedSize(24, 24)
            icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._card_icon_labels[key] = icon_lbl

            title_lbl = QLabel(heading, card)
            title_lbl.setProperty("role", "card_title")

            header_row.addWidget(icon_lbl)
            header_row.addWidget(title_lbl, 1)

            if key in {"smina", "gnina"}:
                pill = QPushButton("Not Found", card)
                pill.setProperty("pill", "missing")
                pill.setCursor(Qt.CursorShape.PointingHandCursor)
                pill.setToolTip(f"Click to configure '{key}' in the Environment tab.")
                pill.clicked.connect(self.open_environment_requested.emit)
                header_row.addWidget(pill)
                self._status_pills[key] = pill
            else:
                pill = QLabel("Ready", card)
                pill.setProperty("pill", "ready")
                header_row.addWidget(pill)

            lbl = QLabel(desc, card)
            lbl.setProperty("role", "muted")
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

            btn = QPushButton(cta, card)
            btn.setMinimumHeight(34)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if is_primary:
                btn.setProperty("variant", "primary")
            btn.clicked.connect(callback)

            self._card_buttons[key] = btn
            self._card_labels[key] = lbl

            card_layout.addLayout(header_row)
            card_layout.addWidget(lbl, 1)
            card_layout.addWidget(btn)
            grid.addWidget(card, row, col)

        self.smina_btn = self._card_buttons["smina"]
        self.smina_desc = self._card_labels["smina"]
        self.gnina_btn = self._card_buttons["gnina"]
        self.gnina_desc = self._card_labels["gnina"]

        root.addLayout(grid, 1)

        # Recent Projects Strip
        recent_frame = QFrame(self)
        recent_frame.setProperty("strip", True)
        self._recent_frame = recent_frame
        self._recent_layout = QHBoxLayout(recent_frame)
        self._recent_layout.setContentsMargins(14, 10, 14, 10)
        self._recent_layout.setSpacing(8)
        recent_title = QLabel("Recent Projects:", recent_frame)
        recent_title.setProperty("role", "section_title")
        self._recent_layout.addWidget(recent_title)
        self._recent_container = QHBoxLayout()
        self._recent_container.setSpacing(6)
        self._recent_layout.addLayout(self._recent_container, 1)
        root.addWidget(recent_frame)

        self.set_recent_projects([])
        self.apply_theme_icons("light")

    def apply_theme_icons(self, theme_name: str) -> None:
        self._theme = "dark" if str(theme_name).lower() == "dark" else "light"
        p = get_palette(self._theme)
        for key, lbl in self._card_icon_labels.items():
            color = p["accent"] if key == "gnina" else p["primary"]
            ic = svg_icon(key, color=color, size=22, theme=self._theme)
            lbl.setPixmap(ic.pixmap(22, 22))

    def set_optional_engines(self, has_smina: bool, has_gnina: bool) -> None:
        self._has_smina = has_smina
        self._has_gnina = has_gnina

        for key, available, label in (
            ("smina", has_smina, "Smina"),
            ("gnina", has_gnina, "GNINA (CNN)"),
        ):
            btn = self._card_buttons[key]
            btn.setEnabled(available)
            btn.setToolTip(
                f"Open the {label} docking tab"
                if available
                else f"Disabled: locate '{key}' in the Environment tab to enable."
            )
            pill = self._status_pills[key]
            if available:
                pill.setText("Ready")
                pill.setProperty("pill", "ready")
                pill.setToolTip(f"{label} binary detected — click to view Environment.")
            else:
                pill.setText("Configure")
                pill.setProperty("pill", "missing")
                pill.setToolTip(f"'{key}' not found — click to browse in the Environment tab.")
            repolish(pill)

    def set_recent_projects(self, paths: list[str]) -> None:
        while self._recent_container.count():
            item = self._recent_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        valid_paths = [p for p in paths if p][:5]
        if not valid_paths:
            hint = QLabel("No recent projects yet — create or load a project to see quick links here.", self._recent_frame)
            hint.setProperty("role", "muted")
            self._recent_container.addWidget(hint)
            self._recent_container.addStretch(1)
            return

        for p_str in valid_paths:
            p = Path(p_str)
            if p.name.lower() == "project.carbondock.json" and p.parent.name:
                label = p.parent.name
            else:
                label = p.name if p.name else p_str
            chip = QPushButton(label, self._recent_frame)
            chip.setProperty("pill", "recent")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(str(p))
            chip.clicked.connect(lambda _checked=False, target=str(p): self.open_recent_requested.emit(target))
            self._recent_container.addWidget(chip)
        self._recent_container.addStretch(1)
