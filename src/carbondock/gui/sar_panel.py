"""Interactive 2x2 HiDPI SVG SAR Charts, IFP Heatmap & MedChem Developability panel for Step 8."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtSvg import QSvgRenderer

    _HAS_QT_SVG = True
except Exception:  # pragma: no cover
    QSvgRenderer = None  # type: ignore[assignment]
    _HAS_QT_SVG = False

from carbondock.analysis.plip_export import build_interaction_fingerprint
from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.sar_charts import (
    SCATTER_X_AXES,
    SCATTER_Y_AXES,
    export_sar_chart_svg,
    extract_sar_records,
    render_descriptor_distribution_svg,
    render_efficiency_scatter_svg,
    render_engine_correlation_svg,
    render_hotspot_bar_svg,
)
from carbondock.core.models import LigandItem, Project
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish


def _render_svg_to_pixmap(svg_xml: str, target_w: int, target_h: int) -> QPixmap:
    if not _HAS_QT_SVG or QSvgRenderer is None or not svg_xml:
        return QPixmap()
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    vb = renderer.viewBoxF()
    aspect = (vb.width() / vb.height()) if (vb.width() > 0 and vb.height() > 0) else (560.0 / 320.0)
    tw = max(120, target_w)
    th = max(80, target_h)
    if tw / th > aspect:
        draw_h = th
        draw_w = int(round(th * aspect))
    else:
        draw_w = tw
        draw_h = int(round(tw / aspect))
    dpr = 2
    pm = QPixmap(draw_w * dpr, draw_h * dpr)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


class _SvgCard(QFrame):
    """Resizable card displaying a single HiDPI SVG chart."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("surface", "card")
        self._svg_xml = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.img_lbl = QLabel(self)
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setMinimumSize(320, 195)
        self.img_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        lay.addWidget(self.img_lbl, 1)

    def set_svg(self, svg_xml: str) -> None:
        self._svg_xml = svg_xml
        self._redraw()

    def svg_xml(self) -> str:
        return self._svg_xml

    def has_pixmap(self) -> bool:
        pm = self.img_lbl.pixmap()
        return pm is not None and not pm.isNull()

    def _redraw(self) -> None:
        if not self._svg_xml:
            self.img_lbl.clear()
            return
        w = self.img_lbl.width() if self.img_lbl.width() >= 200 else 500
        h = self.img_lbl.height() if self.img_lbl.height() >= 140 else 285
        pm = _render_svg_to_pixmap(self._svg_xml, w, h)
        if not pm.isNull():
            self.img_lbl.setPixmap(pm)
        else:
            self.img_lbl.setText("Install PySide6 QtSvg to render charts.")

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._svg_xml:
            self._redraw()


class SARChartsPanel(QWidget):
    """2x2 pure-Python SVG SAR chart dashboard + IFP heatmap + MedChem developability strip."""

    export_html_requested = Signal()
    run_admet_requested = Signal()
    run_plip_batch_requested = Signal(int)
    import_assays_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sar_charts_panel")
        self._project: Project | None = None
        self._reports: list[PLIPReport] = []
        self._records: list[dict[str, Any]] = []
        self._selected_ligand: LigandItem | None = None
        self._theme = "light"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        root = QVBoxLayout(body)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(10)

        # Controls toolbar
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(QLabel("X:", body))
        self.x_combo = QComboBox(body)
        self.x_combo.setObjectName("sar_x_combo")
        self.x_combo.setMaximumWidth(145)
        for key, label in SCATTER_X_AXES:
            self.x_combo.addItem(label, key)
        bar.addWidget(self.x_combo)

        bar.addWidget(QLabel("Y:", body))
        self.y_combo = QComboBox(body)
        self.y_combo.setObjectName("sar_y_combo")
        self.y_combo.setMaximumWidth(155)
        for key, label in SCATTER_Y_AXES:
            self.y_combo.addItem(label, key)
        bar.addWidget(self.y_combo)

        self.eng_x_lbl = QLabel("Eng X:", body)
        self.eng_x_combo = QComboBox(body)
        self.eng_x_combo.setObjectName("sar_eng_x_combo")
        self.eng_x_combo.setMaximumWidth(135)
        self.eng_y_lbl = QLabel("Y:", body)
        self.eng_y_combo = QComboBox(body)
        self.eng_y_combo.setObjectName("sar_eng_y_combo")
        self.eng_y_combo.setMaximumWidth(135)
        bar.addWidget(self.eng_x_lbl)
        bar.addWidget(self.eng_x_combo)
        bar.addWidget(self.eng_y_lbl)
        bar.addWidget(self.eng_y_combo)
        bar.addStretch(1)

        self.import_assays_btn = QPushButton("Import Assays…", body)
        self.import_assays_btn.setObjectName("sar_btn_import_assays")
        self.import_assays_btn.setProperty("header_btn", "bordered")
        self.import_assays_btn.setToolTip("Import experimental IC50/Ki/Kd/pActivity table (CSV or TSV)")
        self.export_svg_btn = QPushButton("Save SVGs...", body)
        self.export_svg_btn.setObjectName("sar_btn_export_svg")
        self.export_html_btn = QPushButton("HTML Report...", body)
        self.export_html_btn.setObjectName("sar_btn_export_html")
        self.export_html_btn.setProperty("variant", "primary")
        bar.addWidget(self.import_assays_btn)
        bar.addWidget(self.export_svg_btn)
        bar.addWidget(self.export_html_btn)
        root.addLayout(bar)

        # 2x2 SVG Grid
        grid = QGridLayout()
        grid.setSpacing(10)
        self.eff_card = _SvgCard(body)
        self.corr_card = _SvgCard(body)
        self.dist_card = _SvgCard(body)
        self.hotspot_card = _SvgCard(body)
        grid.addWidget(self.eff_card, 0, 0)
        grid.addWidget(self.corr_card, 0, 1)
        grid.addWidget(self.dist_card, 1, 0)
        grid.addWidget(self.hotspot_card, 1, 1)
        root.addLayout(grid, 2)

        # Card 3 — Residue Interaction Fingerprint (IFP) Heatmap Table
        ifp_card = QFrame(body)
        ifp_card.setProperty("surface", "card")
        il = QVBoxLayout(ifp_card)
        il.setContentsMargins(12, 10, 12, 10)
        il.setSpacing(6)

        ifp_hdr = QHBoxLayout()
        ifp_title = QLabel("Residue Interaction Fingerprint (IFP) Matrix", ifp_card)
        ifp_title.setProperty("role", "card_title")
        self.ifp_pill = QLabel("PLIP Bit-Vector", ifp_card)
        self.ifp_pill.setProperty("pill", "info")
        self.ifp_batch_btn = QPushButton("Profile All Ligands (PLIP)", ifp_card)
        self.ifp_batch_btn.setObjectName("sar_btn_ifp_batch_plip")
        self.ifp_batch_btn.setProperty("header_btn", "bordered")
        self.ifp_batch_btn.setToolTip("Run PLIP on top pose for every completed ligand to populate the full IFP matrix")
        self.ifp_batch_btn.hide()
        ifp_hdr.addWidget(ifp_title, 1)
        ifp_hdr.addWidget(self.ifp_batch_btn)
        ifp_hdr.addWidget(self.ifp_pill)
        il.addLayout(ifp_hdr)

        self.ifp_table = QTableWidget(0, 1, ifp_card)
        self.ifp_table.setObjectName("sar_ifp_table")
        self.ifp_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ifp_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ifp_table.setAlternatingRowColors(True)
        self.ifp_table.verticalHeader().setVisible(False)
        self.ifp_table.setMinimumHeight(110)
        self.ifp_table.setMaximumHeight(200)
        il.addWidget(self.ifp_table)
        root.addWidget(ifp_card)

        # Card 4 — MedChem Developability Summary Strip
        dev_card = QFrame(body)
        dev_card.setProperty("surface", "card")
        dl = QHBoxLayout(dev_card)
        dl.setContentsMargins(14, 9, 14, 9)
        dl.setSpacing(14)

        self.dev_heading_lbl = QLabel("MedChem Developability:", dev_card)
        self.dev_heading_lbl.setProperty("role", "title_md")
        dl.addWidget(self.dev_heading_lbl)

        def _metric_pair(caption: str) -> QLabel:
            lbl = QLabel(caption, dev_card)
            lbl.setProperty("role", "dev_metric_lbl")
            val = QLabel("—", dev_card)
            val.setProperty("role", "dev_metric_val")
            dl.addWidget(lbl)
            dl.addWidget(val)
            return val

        self.dev_qed_lbl = _metric_pair("QED:")
        self.dev_fsp3_lbl = _metric_pair("Fsp³:")
        self.dev_strain_lbl = _metric_pair("MMFF94s Strain:")
        dl.addStretch(1)
        self.dev_alerts_lbl = QLabel("PAINS / Brenk: —", dev_card)
        self.dev_alerts_lbl.setProperty("pill", "neutral")
        dl.addWidget(self.dev_alerts_lbl)

        self.dev_admet_pill = QLabel("ADMET: Not Run", dev_card)
        self.dev_admet_pill.setObjectName("sar_admet_pill")
        self.dev_admet_pill.setProperty("pill", "neutral")
        dl.addWidget(self.dev_admet_pill)

        self.run_admet_btn = QPushButton("Run ADMET", dev_card)
        self.run_admet_btn.setObjectName("sar_btn_run_admet")
        self.run_admet_btn.setProperty("header_btn", "bordered")
        self.run_admet_btn.setToolTip("Run ADMET predictions (ADMET-AI ML if installed, otherwise RDKit Empirical ESOL/BOILED-Egg/Alerts)")
        dl.addWidget(self.run_admet_btn)
        root.addWidget(dev_card)

        # Card 5 — ADMET-AI ML Predictions Table (shown once predictions exist)
        self.admet_card = QFrame(body)
        self.admet_card.setObjectName("sar_admet_card")
        self.admet_card.setProperty("surface", "card")
        al = QVBoxLayout(self.admet_card)
        al.setContentsMargins(12, 10, 12, 10)
        al.setSpacing(6)

        admet_hdr = QHBoxLayout()
        self.admet_title_lbl = QLabel("ADMET Predictions", self.admet_card)
        self.admet_title_lbl.setProperty("role", "card_title")
        self.admet_basis_pill = QLabel("ADMET-AI (ML Prediction)", self.admet_card)
        self.admet_basis_pill.setProperty("pill", "info")
        admet_hdr.addWidget(self.admet_title_lbl, 1)
        admet_hdr.addWidget(self.admet_basis_pill)
        al.addLayout(admet_hdr)

        self.admet_table = QTableWidget(0, 9, self.admet_card)
        self.admet_table.setObjectName("sar_admet_table")
        self.admet_table.setHorizontalHeaderLabels(
            ["Ligand", "Domain", "hERG", "AMES", "DILI", "Sol (logS)", "BBB", "CYP3A4", "Flags"]
        )
        self.admet_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.admet_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.admet_table.setAlternatingRowColors(True)
        self.admet_table.verticalHeader().setVisible(False)
        self.admet_table.setMinimumHeight(96)
        self.admet_table.setMaximumHeight(220)
        al.addWidget(self.admet_table)
        self.admet_card.hide()
        root.addWidget(self.admet_card)

        # Card 6 — MedChem SAR Analytics (Pareto MPO, Activity Cliffs/MMPs, R-Group Series)
        self.sar_analytics_card = QFrame(body)
        self.sar_analytics_card.setObjectName("sar_analytics_card")
        self.sar_analytics_card.setProperty("surface", "card")
        sal = QVBoxLayout(self.sar_analytics_card)
        sal.setContentsMargins(12, 10, 12, 10)
        sal.setSpacing(6)

        sa_hdr = QHBoxLayout()
        sa_title = QLabel("MedChem SAR Analytics", self.sar_analytics_card)
        sa_title.setProperty("role", "card_title")
        self.sar_basis_pill = QLabel("Basis: Computational", self.sar_analytics_card)
        self.sar_basis_pill.setObjectName("sar_basis_pill")
        self.sar_basis_pill.setProperty("pill", "info")
        sa_hdr.addWidget(sa_title, 1)
        sa_hdr.addWidget(self.sar_basis_pill)
        sal.addLayout(sa_hdr)

        self.sar_analytics_tabs = QTabWidget(self.sar_analytics_card)
        self.sar_analytics_tabs.setObjectName("sar_analytics_tabs")

        # Tab 1: Pareto MPO
        self.pareto_table = QTableWidget(0, 7, self.sar_analytics_tabs)
        self.pareto_table.setObjectName("sar_pareto_table")
        self.pareto_table.setHorizontalHeaderLabels(
            ["Front", "Ligand", "Basis", "Potency / Affinity", "QED", "Strain", "Pareto Optimal"]
        )
        self.pareto_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pareto_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pareto_table.setAlternatingRowColors(True)
        self.pareto_table.verticalHeader().setVisible(False)
        self.pareto_table.setMinimumHeight(110)
        self.pareto_table.setMaximumHeight(240)
        self.sar_analytics_tabs.addTab(self.pareto_table, "Pareto MPO")

        # Tab 2: Activity Cliffs & MMPs
        self.cliffs_table = QTableWidget(0, 7, self.sar_analytics_tabs)
        self.cliffs_table.setObjectName("sar_cliffs_table")
        self.cliffs_table.setHorizontalHeaderLabels(
            ["Pair", "Tanimoto", "ΔMetric", "SALI", "Cliff", "MMP?", "Basis"]
        )
        self.cliffs_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.cliffs_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.cliffs_table.setAlternatingRowColors(True)
        self.cliffs_table.verticalHeader().setVisible(False)
        self.cliffs_table.setMinimumHeight(110)
        self.cliffs_table.setMaximumHeight(240)
        self.sar_analytics_tabs.addTab(self.cliffs_table, "Activity Cliffs && MMPs")

        # Tab 3: R-Group Series
        rg_tab = QWidget(self.sar_analytics_tabs)
        rg_lay = QVBoxLayout(rg_tab)
        rg_lay.setContentsMargins(6, 6, 6, 6)
        rg_lay.setSpacing(6)
        rg_bar = QHBoxLayout()
        self.core_smarts_edit = QLineEdit(rg_tab)
        self.core_smarts_edit.setObjectName("sar_core_smarts_edit")
        self.core_smarts_edit.setPlaceholderText("Auto MCS / Murcko core (or enter SMARTS)")
        self.rgroup_run_btn = QPushButton("Decompose", rg_tab)
        self.rgroup_run_btn.setObjectName("sar_btn_rgroup_run")
        self.rgroup_run_btn.setProperty("header_btn", "bordered")
        rg_bar.addWidget(self.core_smarts_edit, 1)
        rg_bar.addWidget(self.rgroup_run_btn)
        rg_lay.addLayout(rg_bar)
        self.rgroup_note_lbl = QLabel("", rg_tab)
        self.rgroup_note_lbl.setProperty("role", "muted")
        rg_lay.addWidget(self.rgroup_note_lbl)
        self.rgroup_table = QTableWidget(0, 4, rg_tab)
        self.rgroup_table.setObjectName("sar_rgroup_table")
        self.rgroup_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rgroup_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rgroup_table.setAlternatingRowColors(True)
        self.rgroup_table.verticalHeader().setVisible(False)
        self.rgroup_table.setMinimumHeight(110)
        self.rgroup_table.setMaximumHeight(240)
        rg_lay.addWidget(self.rgroup_table)
        self.sar_analytics_tabs.addTab(rg_tab, "R-Group Series")

        sal.addWidget(self.sar_analytics_tabs)
        root.addWidget(self.sar_analytics_card)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.x_combo.currentIndexChanged.connect(self.refresh_charts)
        self.y_combo.currentIndexChanged.connect(self.refresh_charts)
        self.eng_x_combo.currentIndexChanged.connect(self.refresh_charts)
        self.eng_y_combo.currentIndexChanged.connect(self.refresh_charts)
        self.import_assays_btn.clicked.connect(self._browse_assays_file)
        self.export_svg_btn.clicked.connect(self._export_svgs)
        self.export_html_btn.clicked.connect(self.export_html_requested.emit)
        self.run_admet_btn.clicked.connect(self.run_admet_requested.emit)
        self.ifp_batch_btn.clicked.connect(lambda: self.run_plip_batch_requested.emit(1))
        self.rgroup_run_btn.clicked.connect(self._refresh_rgroup_table)

        self.eng_x_lbl.hide()
        self.eng_x_combo.hide()
        self.eng_y_lbl.hide()
        self.eng_y_combo.hide()
        self.apply_theme("light")

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.export_svg_btn.setIcon(svg_icon("export", color=p["text"], size=14, theme=self._theme))
        self.export_html_btn.setIcon(svg_icon("export", color=p["primary_text"], size=14, theme=self._theme))
        self.refresh_charts()
        self._refresh_ifp_table()
        self._refresh_developability_strip()
        self._refresh_admet_table()
        self._refresh_sar_analytics()

    def set_data(self, project: Project | None, reports: list[PLIPReport]) -> None:
        self._project = project
        self._reports = list(reports)
        self._records = extract_sar_records(project, self._reports) if project is not None else []
        if self._selected_ligand is None and project is not None and project.ligands:
            self._selected_ligand = project.ligands[0]
        elif project is None:
            self._selected_ligand = None

        engines: list[str] = []
        for r in self._records:
            for e in (r.get("engine_affinities") or {}):
                if e not in engines:
                    engines.append(e)
        multi = len(engines) >= 2
        self.eng_x_lbl.setVisible(multi)
        self.eng_x_combo.setVisible(multi)
        self.eng_y_lbl.setVisible(multi)
        self.eng_y_combo.setVisible(multi)
        self.eng_x_combo.blockSignals(True)
        self.eng_y_combo.blockSignals(True)
        self.eng_x_combo.clear()
        self.eng_y_combo.clear()
        if multi:
            self.eng_x_combo.addItems(engines)
            self.eng_y_combo.addItems(engines)
            self.eng_y_combo.setCurrentIndex(1)
        self.eng_x_combo.blockSignals(False)
        self.eng_y_combo.blockSignals(False)
        self.refresh_charts()
        self._refresh_ifp_table()
        self._refresh_developability_strip()
        self._refresh_admet_table()
        self._refresh_sar_analytics()

    def set_admet_running(self, running: bool, message: str = "") -> None:
        self.run_admet_btn.setEnabled(not running)
        if running:
            self.dev_admet_pill.setText(message or "ADMET: Running…")
            self.dev_admet_pill.setProperty("pill", "info")
            repolish(self.dev_admet_pill)
        else:
            self._refresh_developability_strip()

    def set_selected_ligand(self, ligand: LigandItem | None) -> None:
        self._selected_ligand = ligand
        self._refresh_developability_strip()

    def refresh_charts(self) -> None:
        x_key = str(self.x_combo.currentData() or "logp")
        y_key = str(self.y_combo.currentData() or "pki")
        ex = self.eng_x_combo.currentText() or None
        ey = self.eng_y_combo.currentText() or None

        self.eff_card.set_svg(
            render_efficiency_scatter_svg(self._records, x_key=x_key, y_key=y_key, theme=self._theme, width=560, height=320)
        )
        self.corr_card.set_svg(
            render_engine_correlation_svg(self._records, engine_x=ex, engine_y=ey, theme=self._theme, width=560, height=320)
        )
        self.dist_card.set_svg(
            render_descriptor_distribution_svg(self._records, theme=self._theme, width=560, height=320)
        )
        self.hotspot_card.set_svg(
            render_hotspot_bar_svg(self._reports, theme=self._theme, width=560, height=320)
        )

    def _refresh_ifp_table(self) -> None:
        p = get_palette(self._theme)
        docked_ids = (
            {lig.id for lig in self._project.ligands if lig.target_poses or lig.engine_poses}
            if self._project is not None
            else set()
        )
        if not self._reports:
            self.ifp_table.clear()
            self.ifp_table.setColumnCount(1)
            self.ifp_table.setHorizontalHeaderLabels(["Residue Interaction Fingerprint"])
            self.ifp_table.setRowCount(1)
            empty = QTableWidgetItem("Run PLIP on docked poses to populate the residue IFP matrix.")
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setForeground(QColor(p["muted"]))
            self.ifp_table.setItem(0, 0, empty)
            self.ifp_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.ifp_pill.setText(f"0/{len(docked_ids)} Ligand(s)" if docked_ids else "0 Reports")
            self.ifp_batch_btn.setVisible(bool(docked_ids))
            return

        feature_keys, rows = build_interaction_fingerprint(self._reports)
        shown_keys = feature_keys[:12]
        display_headers = [k.replace(":", "\n").replace("_", " ") for k in shown_keys]
        headers = ["Compound (Pose)", *display_headers]
        self.ifp_table.clear()
        self.ifp_table.setColumnCount(len(headers))
        self.ifp_table.setHorizontalHeaderLabels(headers)
        self.ifp_table.setRowCount(len(rows))
        profiled_ids = {str(r.get("ligand_id") or "") for r in rows if r.get("ligand_id")}
        n_profiled = len(profiled_ids & docked_ids) if docked_ids else len(profiled_ids)
        if docked_ids:
            self.ifp_pill.setText(
                f"{n_profiled}/{len(docked_ids)} Ligand(s) · {len(rows)} Report(s) · {len(feature_keys)} Contact(s)"
            )
            self.ifp_batch_btn.setVisible(len(docked_ids) > n_profiled)
        else:
            self.ifp_pill.setText(f"{len(rows)} Report(s) · {len(feature_keys)} Contact(s)")
            self.ifp_batch_btn.hide()

        max_cnt = max(
            (int(r.get(k, 0)) for r in rows for k in shown_keys),
            default=1,
        ) or 1
        base_tint = QColor(p["primary"])
        for r_idx, row in enumerate(rows):
            name = str(row.get("ligand_name") or row.get("ligand_id") or f"Row {r_idx + 1}")
            pose_id = row.get("pose_id")
            label_item = QTableWidgetItem(f"{name} (#{pose_id})" if pose_id is not None else name)
            self.ifp_table.setItem(r_idx, 0, label_item)
            for c_idx, key in enumerate(shown_keys, start=1):
                cnt = int(row.get(key, 0))
                cell = QTableWidgetItem(str(cnt))
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if cnt > 0:
                    alpha = int(55 + 145 * min(1.0, cnt / max_cnt))
                    bg = QColor(base_tint.red(), base_tint.green(), base_tint.blue(), alpha)
                    cell.setBackground(bg)
                    if alpha >= 150:
                        cell.setForeground(QColor(p["primary_text"]))
                else:
                    cell.setForeground(QColor(p["muted"]))
                self.ifp_table.setItem(r_idx, c_idx, cell)
        hdr = self.ifp_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, len(headers)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.ifp_table.setColumnWidth(col, 108)

    def _refresh_developability_strip(self) -> None:
        lig = self._selected_ligand
        if lig is None:
            self.dev_heading_lbl.setText("MedChem Developability:")
            self.dev_qed_lbl.setText("—")
            self.dev_fsp3_lbl.setText("—")
            self.dev_strain_lbl.setText("—")
            self.dev_alerts_lbl.setText("PAINS / Brenk: —")
            self.dev_alerts_lbl.setProperty("pill", "neutral")
            repolish(self.dev_alerts_lbl)
            return

        d = lig.descriptors
        self.dev_heading_lbl.setText(f"MedChem Developability ({lig.name}):")
        self.dev_qed_lbl.setText(f"{d.qed:.2f}" if d.qed is not None else "—")
        self.dev_fsp3_lbl.setText(f"{d.fsp3:.2f}" if d.fsp3 is not None else "—")

        best = lig.best_target_pose
        strain_val = None
        if best is not None and isinstance(best.audit, dict):
            cs = best.audit.get("conformational_strain")
            if isinstance(cs, dict):
                strain_val = cs.get("strain_kcal")
        if isinstance(strain_val, (int, float)):
            self.dev_strain_lbl.setText(f"{strain_val:.1f} kcal/mol")
            self.dev_strain_lbl.setProperty("role", "dev_metric_warn" if strain_val > 10.0 else "dev_metric_ok")
        else:
            self.dev_strain_lbl.setText("—")
            self.dev_strain_lbl.setProperty("role", "dev_metric_val")
        repolish(self.dev_strain_lbl)

        n_alerts = len(d.pains_alerts) + len(d.brenk_alerts)
        if n_alerts == 0:
            self.dev_alerts_lbl.setText("PAINS / Brenk: 0 Alerts")
            self.dev_alerts_lbl.setProperty("pill", "ok")
        else:
            self.dev_alerts_lbl.setText(f"PAINS: {len(d.pains_alerts)} · Brenk: {len(d.brenk_alerts)}")
            self.dev_alerts_lbl.setProperty("pill", "warn")
        repolish(self.dev_alerts_lbl)

        admet = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
        preds = admet.get("predictions") if isinstance(admet.get("predictions"), dict) else {}
        if preds:
            high_n = len(admet.get("high_risk_flags") or [])
            dom = str((admet.get("applicability") or {}).get("domain_status") or "in_domain")
            if high_n or dom == "out_of_domain":
                self.dev_admet_pill.setText(f"ADMET: Review ({dom})")
                self.dev_admet_pill.setProperty("pill", "warn")
            else:
                self.dev_admet_pill.setText(f"ADMET: OK ({dom})")
                self.dev_admet_pill.setProperty("pill", "ok")
        else:
            self.dev_admet_pill.setText("ADMET: Not Run")
            self.dev_admet_pill.setProperty("pill", "neutral")
        repolish(self.dev_admet_pill)

    def _refresh_admet_table(self) -> None:
        if self._project is None:
            self.admet_table.setRowCount(0)
            self.admet_card.hide()
            return
        rows: list[tuple[LigandItem, dict[str, Any]]] = []
        for lig in self._project.ligands:
            prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
            if isinstance(prof.get("predictions"), dict) and prof["predictions"]:
                rows.append((lig, prof))
        if not rows:
            self.admet_table.setRowCount(0)
            self.admet_card.hide()
            return
        bases = {str(prof.get("basis") or "ml_prediction") for _lig, prof in rows}
        if bases == {"rdkit_empirical"}:
            self.admet_title_lbl.setText("ADMET Predictions (RDKit Empirical)")
            self.admet_basis_pill.setText("RDKit Empirical (Rule-Based)")
        elif "rdkit_empirical" in bases:
            self.admet_title_lbl.setText("ADMET Predictions (Mixed)")
            self.admet_basis_pill.setText("Mixed (ML + RDKit Empirical)")
        else:
            self.admet_title_lbl.setText("ADMET-AI Predictions")
            self.admet_basis_pill.setText("ADMET-AI (ML Prediction)")
        self.admet_card.show()
        self.admet_table.setRowCount(len(rows))
        p = get_palette(self._theme)
        for r_idx, (lig, prof) in enumerate(rows):
            preds = prof["predictions"]
            dom = str((prof.get("applicability") or {}).get("domain_status") or "-")
            flags = [*list(prof.get("high_risk_flags") or []), *list(prof.get("caution_flags") or [])]

            def _fmt_ep(key: str, _p: dict[str, Any] = preds) -> str:
                val = _p.get(key)
                return f"{float(val):.2f}" if isinstance(val, (int, float)) else "-"

            vals = [
                lig.name or lig.id,
                dom,
                _fmt_ep("hERG"),
                _fmt_ep("AMES"),
                _fmt_ep("DILI"),
                _fmt_ep("Solubility_AqSolDB"),
                _fmt_ep("BBB_Martins"),
                _fmt_ep("CYP3A4_Veith"),
                "; ".join(str(f) for f in flags) if flags else "None",
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    if c_idx in (0, 8)
                    else Qt.AlignmentFlag.AlignCenter
                )
                if c_idx == 1 and dom == "out_of_domain":
                    item.setForeground(QColor(p["warning"]))
                if c_idx == 8 and prof.get("high_risk_flags"):
                    item.setForeground(QColor(p["danger"]))
                item.setToolTip(txt)
                self.admet_table.setItem(r_idx, c_idx, item)
        hdr = self.admet_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, 8):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.admet_table.setColumnWidth(col, 92)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)

    def _browse_assays_file(self) -> None:
        default_dir = str(self._project.work_dir) if self._project is not None else str(Path.home())
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Import Experimental Bioactivity Table",
            default_dir,
            "CSV/TSV Files (*.csv *.tsv);;All Files (*)",
        )
        if path_str:
            self.import_assays_requested.emit(path_str)

    def _refresh_sar_analytics(self) -> None:
        self._refresh_pareto_table()
        self._refresh_cliffs_table()
        self._refresh_rgroup_table()

    def _refresh_pareto_table(self) -> None:
        if self._project is None or not self._project.ligands:
            self.pareto_table.setRowCount(0)
            self.sar_basis_pill.setText("Basis: —")
            self.sar_basis_pill.setProperty("pill", "neutral")
            repolish(self.sar_basis_pill)
            return
        from carbondock.analysis.medchem_sar import compute_pareto_mpo

        rows = compute_pareto_mpo(self._project.ligands)
        basis = rows[0]["potency_basis"] if rows else "computational"
        self.sar_basis_pill.setText(f"Basis: {basis.capitalize()}")
        self.sar_basis_pill.setProperty("pill", "ok" if basis == "experimental" else "info")
        repolish(self.sar_basis_pill)

        self.pareto_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            vals = [
                f"F{row['pareto_front']}",
                row["ligand_name"] or row["ligand_id"],
                row["potency_basis"],
                f"{row['potency_value']:.2f}",
                f"{row['qed']:.2f}" if row["qed"] is not None else "-",
                f"{row['strain_kcal']:.1f}" if row["strain_kcal"] is not None else "-",
                "Yes" if row["pareto_optimal"] else "No",
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    if c_idx == 1
                    else Qt.AlignmentFlag.AlignCenter
                )
                self.pareto_table.setItem(r_idx, c_idx, item)
        hdr = self.pareto_table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3, 4, 5, 6):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

    def _refresh_cliffs_table(self) -> None:
        if self._project is None or len(self._project.ligands) < 2:
            self.cliffs_table.setRowCount(0)
            return
        from carbondock.analysis.medchem_sar import compute_activity_cliffs

        res = compute_activity_cliffs(self._project.ligands)
        pairs = res["pairs"]
        self.cliffs_table.setRowCount(len(pairs))
        p = get_palette(self._theme)
        for r_idx, pair in enumerate(pairs):
            vals = [
                f"{pair['ligand_a_name']} ↔ {pair['ligand_b_name']}",
                f"{pair['tanimoto']:.2f}",
                f"{pair['delta_metric']:.2f}",
                f"{pair['sali']:.1f}",
                "Yes" if pair["is_cliff"] else "No",
                "Yes" if pair["is_mmp_candidate"] else "No",
                pair["metric_basis"],
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    if c_idx == 0
                    else Qt.AlignmentFlag.AlignCenter
                )
                if c_idx == 4 and pair["is_cliff"]:
                    item.setForeground(QColor(p["warning"]))
                self.cliffs_table.setItem(r_idx, c_idx, item)
        hdr = self.cliffs_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 7):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

    def _refresh_rgroup_table(self) -> None:
        if self._project is None or not self._project.ligands:
            self.rgroup_table.setRowCount(0)
            self.rgroup_note_lbl.setText("")
            return
        from carbondock.analysis.medchem_sar import compute_rgroup_decomposition

        core_txt = self.core_smarts_edit.text().strip() or None
        res = compute_rgroup_decomposition(self._project.ligands, core_smarts=core_txt)
        r_labels: list[str] = list(res.get("rgroup_labels") or [])
        rows: list[dict[str, Any]] = list(res.get("rows") or [])
        if not rows:
            self.rgroup_table.setRowCount(0)
            self.rgroup_note_lbl.setText(str(res.get("note") or "No matching R-group series found."))
            return
        self.rgroup_note_lbl.setText(
            f"Core: {res.get('core_smiles') or res.get('core_smarts')}  •  Matched: {res['matched_count']}/{len(self._project.ligands)}"
        )
        headers = ["Ligand", "Core", *r_labels, "pActivity (Exp)", "Affinity (kcal/mol)"]
        self.rgroup_table.setColumnCount(len(headers))
        self.rgroup_table.setHorizontalHeaderLabels(headers)
        self.rgroup_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            p_act = row.get("p_activity")
            aff = row.get("affinity_kcal")
            vals = [
                str(row.get("ligand_name") or row.get("ligand_id")),
                str(row.get("Core") or ""),
                *(str(row.get(lbl) or "") for lbl in r_labels),
                f"{float(p_act):.2f}" if isinstance(p_act, (int, float)) else "-",
                f"{float(aff):.2f}" if isinstance(aff, (int, float)) else "-",
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setToolTip(txt)
                self.rgroup_table.setItem(r_idx, c_idx, item)
        self.rgroup_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    def _export_svgs(self) -> None:
        default_dir = str(self._project.results_dir) if self._project is not None else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Save SAR Chart SVGs", default_dir)
        if not folder:
            return
        out_dir = Path(folder)
        prefix = self._project.name if self._project is not None else "carbondock"
        mapping = {
            f"{prefix}_efficiency_scatter.svg": self.eff_card.svg_xml(),
            f"{prefix}_engine_correlation.svg": self.corr_card.svg_xml(),
            f"{prefix}_descriptor_dist.svg": self.dist_card.svg_xml(),
            f"{prefix}_interaction_hotspots.svg": self.hotspot_card.svg_xml(),
        }
        for fname, xml in mapping.items():
            if xml:
                export_sar_chart_svg(xml, out_dir / fname)
