"""Step 8 sub-page 3 — Exports, Auto-Generated Methods & Reproducibility Bundle panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.admet_service import project_has_admet
from carbondock.core.citations import collect_used_citations, format_citations_text
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import Project
from carbondock.core.repro import format_citations_bibtex, generate_methods_paragraph
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish


_ARTIFACT_SPECS: tuple[tuple[str, str, str, str, bool], ...] = (
    (
        "xlsx",
        "Consensus & SAR Excel Workbook",
        "Sheets: Docking Results, Ligand Properties, Interaction Matrix, MedChem QC, and ADMET Predictions.",
        ".xlsx",
        True,
    ),
    (
        "html",
        "Standalone Interactive HTML Report",
        "Self-contained 3Dmol.js pose viewer, sortable consensus table, SAR plots, and ADMET table.",
        ".html",
        True,
    ),
    (
        "figures_pymol",
        "Publication Figures & PyMOL Session",
        "Vector SAR charts, IFP heatmap SVG, and styled PyMOL script (.pml).",
        ".pml / .svg",
        True,
    ),
    (
        "repro_bundle",
        "Reproducibility Bundle",
        "SHA-256 input hashes, random seeds, engine versions, Methods text & BibTeX.",
        ".carbondock.zip",
        True,
    ),
    (
        "admet_csv",
        "ADMET Predictions Table",
        "All 12 predicted ADMET endpoints (ML or RDKit Empirical), applicability domain, flags & review notes.",
        ".csv",
        False,
    ),
    (
        "csv_raw",
        "Optional Raw CSV Tables",
        "Plain-text summary, IFP, and ADMET CSV files for R, Python, DataWarrior, or KNIME.",
        ".csv / .sdf",
        False,
    ),
)


class _ArtifactRow(QFrame):
    """Selectable campaign artifact row matching Stitch Exports & Reproducibility layout."""

    toggled = Signal()

    def __init__(
        self,
        key: str,
        title: str,
        desc: str,
        fmt_badge: str,
        checked: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName(f"exports_row_{key}")
        self.setProperty("artifact_row", "selected" if checked else "true")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(10)

        self.checkbox = QCheckBox(self)
        self.checkbox.setObjectName(f"exports_chk_{key}")
        self.checkbox.setChecked(checked)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.title_lbl = QLabel(title, self)
        self.title_lbl.setProperty("role", "artifact_title")
        self.desc_lbl = QLabel(desc, self)
        self.desc_lbl.setProperty("role", "artifact_desc")
        self.desc_lbl.setWordWrap(True)
        text_col.addWidget(self.title_lbl)
        text_col.addWidget(self.desc_lbl)

        self.fmt_pill = QLabel(fmt_badge, self)
        self.fmt_pill.setProperty("pill", "source")

        lay.addWidget(self.checkbox)
        lay.addLayout(text_col, 1)
        lay.addWidget(self.fmt_pill)

        self.checkbox.toggled.connect(self._on_toggled)

    def _on_toggled(self, checked: bool) -> None:
        self.setProperty("artifact_row", "selected" if checked else "true")
        repolish(self)
        self.toggled.emit()

    def is_selected(self) -> bool:
        return self.checkbox.isEnabled() and self.checkbox.isChecked()


class ExportsReproPanel(QWidget):
    """Unified export selection, live Methods text, BibTeX preview, and one-click bundle export."""

    export_selected_requested = Signal(dict)  # dict[str, bool]
    copy_bibtex_requested = Signal()
    save_citations_requested = Signal()

    def __init__(self, parent: QWidget | None = None, config: CarbonDockConfig | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("exports_repro_panel")
        self._config = config or CarbonDockConfig()
        self._project: Project | None = None
        self._theme = "light"
        self._bibtex_text = ""
        self._formatted_citations_text = ""
        self._last_reports: list | None = None
        self._has_xlsx = True
        self._rows: dict[str, _ArtifactRow] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        # Card 1 — Exportable Campaign Artifacts
        art_card = QFrame(body)
        art_card.setProperty("surface", "card")
        al = QVBoxLayout(art_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(8)

        art_hdr = QHBoxLayout()
        art_title = QLabel("Exportable Campaign Artifacts", art_card)
        art_title.setProperty("role", "card_title")
        self.dest_lbl = QLabel("Destination: —", art_card)
        self.dest_lbl.setProperty("role", "muted")
        self.dest_lbl.setProperty("mono", True)
        art_hdr.addWidget(art_title, 1)
        art_hdr.addWidget(self.dest_lbl)
        al.addLayout(art_hdr)

        for key, title, desc, fmt_badge, checked in _ARTIFACT_SPECS:
            row = _ArtifactRow(key, title, desc, fmt_badge, checked, parent=art_card)
            row.toggled.connect(self._update_selected_count)
            self._rows[key] = row
            al.addWidget(row)
        admet_row = self._rows.get("admet_csv")
        if admet_row is not None:
            admet_row.checkbox.setEnabled(False)
            admet_row.setToolTip("Run ADMET on the ADMET & Developability tab first.")
        lay.addWidget(art_card)

        # Card 2 — Auto-Generated Methods & Citations Preview
        meth_card = QFrame(body)
        meth_card.setProperty("surface", "card")
        ml = QVBoxLayout(meth_card)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(8)

        meth_hdr = QHBoxLayout()
        meth_title = QLabel("Auto-Generated Methods & Citations Preview", meth_card)
        meth_title.setProperty("role", "card_title")
        self.copy_bib_btn = QPushButton("Copy BibTeX", meth_card)
        self.copy_bib_btn.setObjectName("exports_btn_copy_bibtex")
        self.save_cit_btn = QPushButton("Save Citations…", meth_card)
        self.save_cit_btn.setObjectName("exports_btn_save_citations")
        meth_hdr.addWidget(meth_title, 1)
        meth_hdr.addWidget(self.copy_bib_btn)
        meth_hdr.addWidget(self.save_cit_btn)
        ml.addLayout(meth_hdr)

        self.methods_preview = QTextEdit(meth_card)
        self.methods_preview.setObjectName("exports_methods_preview")
        self.methods_preview.setReadOnly(True)
        self.methods_preview.setMinimumHeight(105)
        self.methods_preview.setMaximumHeight(160)
        ml.addWidget(self.methods_preview)

        cit_hdr = QHBoxLayout()
        self.citations_title_lbl = QLabel("Citations Preview", meth_card)
        self.citations_title_lbl.setProperty("role", "muted")
        self.cit_fmt_btn = QPushButton("Formatted", meth_card)
        self.cit_fmt_btn.setObjectName("exports_btn_cit_formatted")
        self.cit_fmt_btn.setCheckable(True)
        self.cit_fmt_btn.setChecked(True)
        self.cit_bib_btn = QPushButton("BibTeX", meth_card)
        self.cit_bib_btn.setObjectName("exports_btn_cit_bibtex")
        self.cit_bib_btn.setCheckable(True)
        self._cit_mode_group = QButtonGroup(self)
        self._cit_mode_group.setExclusive(True)
        self._cit_mode_group.addButton(self.cit_fmt_btn)
        self._cit_mode_group.addButton(self.cit_bib_btn)
        cit_hdr.addWidget(self.citations_title_lbl, 1)
        cit_hdr.addWidget(self.cit_fmt_btn)
        cit_hdr.addWidget(self.cit_bib_btn)
        ml.addLayout(cit_hdr)

        self.citations_preview = QTextEdit(meth_card)
        self.citations_preview.setObjectName("exports_citations_preview")
        self.citations_preview.setReadOnly(True)
        self.citations_preview.setMinimumHeight(120)
        self.citations_preview.setMaximumHeight(210)
        ml.addWidget(self.citations_preview)

        self.bibtex_keys_lbl = QLabel("", meth_card)
        self.bibtex_keys_lbl.setObjectName("exports_bibtex_keys")
        self.bibtex_keys_lbl.setProperty("role", "muted")
        self.bibtex_keys_lbl.setProperty("mono", True)
        self.bibtex_keys_lbl.setWordWrap(True)
        ml.addWidget(self.bibtex_keys_lbl)
        lay.addWidget(meth_card)
        lay.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # Sticky footer strip
        footer = QFrame(self)
        footer.setProperty("surface", "footer_strip")
        footer.setFixedHeight(48)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(16, 6, 16, 6)
        fl.setSpacing(10)
        self.selected_count_lbl = QLabel("4 artifacts selected · self-contained bundle", footer)
        self.selected_count_lbl.setObjectName("exports_selected_count")
        self.selected_count_lbl.setProperty("role", "muted")
        self.export_selected_btn = QPushButton("Export Selected Artifacts (4)", footer)
        self.export_selected_btn.setObjectName("exports_btn_run_selected")
        self.export_selected_btn.setProperty("variant", "primary")
        self.export_selected_btn.setMinimumHeight(32)
        self.export_selected_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fl.addWidget(self.selected_count_lbl, 1)
        fl.addWidget(self.export_selected_btn)
        root.addWidget(footer)

        self.copy_bib_btn.clicked.connect(self._copy_bibtex)
        self.save_cit_btn.clicked.connect(self.save_citations_requested.emit)
        self.export_selected_btn.clicked.connect(self._emit_export_selected)
        self.cit_fmt_btn.toggled.connect(lambda _c: self._sync_citations_preview())
        self.cit_bib_btn.toggled.connect(lambda _c: self._sync_citations_preview())

        self._update_selected_count()
        self.apply_theme("light")

    def selected_artifacts(self) -> dict[str, bool]:
        return {key: row.is_selected() for key, row in self._rows.items()}

    def set_xlsx_available(self, available: bool) -> None:
        self._has_xlsx = bool(available)
        row = self._rows.get("xlsx")
        if row is None:
            return
        row.checkbox.setEnabled(self._has_xlsx)
        if not self._has_xlsx:
            row.checkbox.setChecked(False)
            row.setToolTip("Requires XlsxWriter (install via Environment -> Python (pip)).")
        else:
            row.setToolTip("")
        self._update_selected_count()

    def _sync_citations_preview(self) -> None:
        if self._project is None:
            self.citations_preview.setPlainText(
                "Open or run a docking project to preview formatted citations and BibTeX entries."
            )
            return
        if self.cit_bib_btn.isChecked():
            self.citations_preview.setPlainText(self._bibtex_text or "No BibTeX entries recorded yet.")
        else:
            self.citations_preview.setPlainText(self._formatted_citations_text or "No tool citations recorded yet.")

    def set_project(
        self,
        project: Project | None,
        config: CarbonDockConfig | None = None,
        *,
        reports: list | None = None,
    ) -> None:
        self._project = project
        if config is not None:
            self._config = config
        if reports is not None:
            self._last_reports = reports
        elif project is None:
            self._last_reports = None
        if project is None:
            self.dest_lbl.setText("Destination: —")
            self.methods_preview.setPlainText(
                "Open or run a docking project to generate the Methods paragraph and paper-only BibTeX citations."
            )
            self.citations_title_lbl.setText("Citations Preview")
            self.bibtex_keys_lbl.setText("")
            self._bibtex_text = ""
            self._formatted_citations_text = ""
            self.copy_bib_btn.setText("Copy BibTeX")
            self._sync_citations_preview()
            admet_row = self._rows.get("admet_csv")
            if admet_row is not None:
                admet_row.checkbox.setEnabled(False)
                admet_row.checkbox.setChecked(False)
                admet_row.setToolTip("Run ADMET on the ADMET & Developability tab first.")
            self._update_selected_count()
            return

        self.dest_lbl.setText(f"Destination: {project.results_dir}")
        self.methods_preview.setPlainText(generate_methods_paragraph(project, self._config))
        admet_row = self._rows.get("admet_csv")
        if admet_row is not None:
            has_admet = project_has_admet(project)
            was_enabled = admet_row.checkbox.isEnabled()
            admet_row.checkbox.setEnabled(has_admet)
            if has_admet:
                if not was_enabled:
                    admet_row.checkbox.setChecked(True)
                admet_row.setToolTip("")
            else:
                admet_row.checkbox.setChecked(False)
                admet_row.setToolTip("Run ADMET on the ADMET & Developability tab first.")
        include_xlsx = bool(self._rows.get("xlsx") and self._rows["xlsx"].is_selected())
        entries = collect_used_citations(project, reports=self._last_reports, include_xlsx=include_xlsx)
        if not entries:
            entries = collect_used_citations(project, reports=self._last_reports, papers_only=False)
        self._formatted_citations_text = format_citations_text(entries, project_name=project.name) if entries else ""
        self._bibtex_text = format_citations_bibtex(entries)
        noun = "reference" if len(entries) == 1 else "references"
        self.citations_title_lbl.setText(f"Citations Preview ({len(entries)} {noun})")
        keys = [f"@misc{{{e.key.replace('-', '_').replace('.', '_')}}}" for e in entries]
        self.bibtex_keys_lbl.setText(" · ".join(keys) if keys else "No tool citations recorded yet.")
        self.copy_bib_btn.setText(f"Copy BibTeX ({len(entries)})" if entries else "Copy BibTeX")
        self._sync_citations_preview()
        self._update_selected_count()

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.copy_bib_btn.setIcon(svg_icon("clipboard", color=p["text"], size=14, theme=self._theme))
        self.save_cit_btn.setIcon(svg_icon("save", color=p["text"], size=14, theme=self._theme))
        self.export_selected_btn.setIcon(svg_icon("arrow-down-to-line", color=p["primary_text"], size=14, theme=self._theme))
        for row in self._rows.values():
            repolish(row)

    def _update_selected_count(self) -> None:
        count = sum(1 for row in self._rows.values() if row.is_selected())
        noun = "artifact" if count == 1 else "artifacts"
        self.selected_count_lbl.setText(f"{count} {noun} selected · self-contained bundle")
        self.export_selected_btn.setText(f"Export Selected Artifacts ({count})")
        self.export_selected_btn.setEnabled(count > 0)

    def _copy_bibtex(self) -> None:
        if self._bibtex_text:
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(self._bibtex_text)
        self.copy_bibtex_requested.emit()

    def _emit_export_selected(self) -> None:
        self.export_selected_requested.emit(self.selected_artifacts())
