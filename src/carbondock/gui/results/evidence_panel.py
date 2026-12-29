"""Six-Dimension Compound Evidence Profile panel for Step 8 and Basic Autopilot."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.evidence import CompoundEvidenceProfile, EVIDENCE_DISCLAIMER, EvidenceDimension
from carbondock.gui.theme import normalize_theme, repolish


_STATUS_META: dict[str, tuple[str, str]] = {
    "consistent": ("Consistent", "success"),
    "review": ("Review", "warning"),
    "failed": ("Failed", "danger"),
    "not_available": ("N/A", "neutral"),
}


class _DimensionCard(QFrame):
    """Compact styled card rendering a single evidence dimension."""

    def __init__(self, dim: EvidenceDimension, theme: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dim = dim
        status_key = dim.status if dim.status in _STATUS_META else "not_available"
        self.setProperty("evidence_card", status_key)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.title_lbl = QLabel(dim.title, self)
        self.title_lbl.setProperty("role", "dim_title")

        self.cat_pill = QLabel(dim.category, self)
        self.cat_pill.setProperty("pill", "info" if dim.category == "Structural" else "neutral")

        lbl_text, pill_kind = _STATUS_META.get(dim.status, ("N/A", "neutral"))
        self.status_pill = QLabel(lbl_text, self)
        self.status_pill.setProperty("pill", pill_kind)

        top.addWidget(self.title_lbl, 1)
        top.addWidget(self.cat_pill)
        top.addWidget(self.status_pill)
        lay.addLayout(top)

        self.summary_lbl = QLabel(dim.summary, self)
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setProperty("role", "dim_summary")
        lay.addWidget(self.summary_lbl)

        if dim.details:
            self.details_lbl = QLabel(" • ".join(dim.details), self)
            self.details_lbl.setWordWrap(True)
            self.details_lbl.setProperty("role", "dim_details")
            lay.addWidget(self.details_lbl)
        else:
            self.details_lbl = None

        self.apply_theme(theme)

    def apply_theme(self, theme_name: str) -> None:
        _ = normalize_theme(theme_name)
        status_key = self._dim.status if self._dim.status in _STATUS_META else "not_available"
        self.setProperty("evidence_card", status_key)
        repolish(self)
        repolish(self.cat_pill)
        repolish(self.status_pill)


class EvidenceProfileWidget(QWidget):
    """Scrollable 6-dimension Evidence Profile card view with headline status & disclaimer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._profile: CompoundEvidenceProfile | None = None
        self._cards: list[_DimensionCard] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QHBoxLayout()
        self.heading_lbl = QLabel("Compound Evidence Profile", self)
        self.heading_lbl.setProperty("role", "evidence_heading")
        self.headline_pill = QLabel("No Ligand", self)
        self.headline_pill.setProperty("pill", "neutral")
        header.addWidget(self.heading_lbl, 1)
        header.addWidget(self.headline_pill)
        root.addLayout(header)

        self.reasons_lbl = QLabel("", self)
        self.reasons_lbl.setWordWrap(True)
        self.reasons_lbl.setProperty("role", "muted")
        self.reasons_lbl.hide()
        root.addWidget(self.reasons_lbl)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_host = QWidget(self.scroll_area)
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 0, 4, 0)
        self.cards_layout.setSpacing(6)
        self.empty_lbl = QLabel(
            "Select a docked ligand or pose to inspect its 6-dimension computational, structural, and experimental evidence.",
            self.cards_host,
        )
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setProperty("role", "muted")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cards_layout.addWidget(self.empty_lbl)
        self.cards_layout.addStretch(1)
        self.scroll_area.setWidget(self.cards_host)
        root.addWidget(self.scroll_area, 1)

        self.disclaimer_lbl = QLabel(EVIDENCE_DISCLAIMER, self)
        self.disclaimer_lbl.setWordWrap(True)
        self.disclaimer_lbl.setProperty("role", "disclaimer")
        root.addWidget(self.disclaimer_lbl)

    def _clear_cards(self) -> None:
        self._cards.clear()
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None and w is not self.empty_lbl:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def clear(self) -> None:
        self._profile = None
        self._clear_cards()
        self.heading_lbl.setText("Compound Evidence Profile")
        self.headline_pill.setText("No Ligand")
        self.headline_pill.setProperty("pill", "neutral")
        repolish(self.headline_pill)
        self.reasons_lbl.hide()
        self.empty_lbl.show()
        self.cards_layout.addWidget(self.empty_lbl)
        self.cards_layout.addStretch(1)

    def set_profile(self, profile: CompoundEvidenceProfile | None) -> None:
        if profile is None:
            self.clear()
            return
        self._profile = profile
        self._clear_cards()
        self.empty_lbl.hide()
        self.heading_lbl.setText(f"{profile.ligand_name} ({profile.ligand_id})")

        pill_map = {
            "Evidence Consistent": "success",
            "Review Required": "warning",
            "QC Failed": "danger",
        }
        self.headline_pill.setText(profile.headline_status)
        self.headline_pill.setProperty("pill", pill_map.get(profile.headline_status, "neutral"))
        repolish(self.headline_pill)

        if profile.reasons:
            self.reasons_lbl.setText("• " + "\n• ".join(profile.reasons))
            self.reasons_lbl.show()
        else:
            self.reasons_lbl.hide()

        for dim in profile.dimensions:
            card = _DimensionCard(dim, theme=self._theme, parent=self.cards_host)
            self._cards.append(card)
            self.cards_layout.addWidget(card)
        self.cards_layout.addStretch(1)
        self.disclaimer_lbl.setText(profile.disclaimer or EVIDENCE_DISCLAIMER)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        for card in self._cards:
            card.apply_theme(self._theme)
        repolish(self.headline_pill)
