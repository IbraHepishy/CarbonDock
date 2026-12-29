"""Interactive resizable 2x2 HiDPI SVG SAR Charts, IFP Matrix, ADMET & MedChem Analytics panel."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QByteArray, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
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
from carbondock.gui.results.sar_analytics_views import (
    apply_analytics_theme,
    build_admet_card,
    build_sar_analytics_card,
    export_admet_to_path,
    refresh_admet_table,
    refresh_assays_table,
    refresh_cliffs_table,
    refresh_pareto_table,
    refresh_rgroup_table,
)
from carbondock.gui.theme import get_palette, normalize_theme, repolish
from carbondock.gui.theme.icons import svg_icon

if TYPE_CHECKING:
    from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QTabWidget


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
        self.img_lbl.setMinimumSize(180, 120)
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
        w = self.img_lbl.width() if self.img_lbl.width() >= 180 else 500
        h = self.img_lbl.height() if self.img_lbl.height() >= 120 else 285
        pm = _render_svg_to_pixmap(self._svg_xml, w, h)
        if not pm.isNull():
            self.img_lbl.setPixmap(pm)
        else:
            self.img_lbl.setText("Install PySide6 QtSvg to render charts.")

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._svg_xml:
            self._redraw()


def _make_splitter(orientation: Qt.Orientation, object_name: str, parent: QWidget) -> QSplitter:
    sp = QSplitter(orientation, parent)
    sp.setObjectName(object_name)
    sp.setHandleWidth(6)
    sp.setChildrenCollapsible(False)
    return sp


class SARChartsPanel(QWidget):
    """Resizable 2x2 SVG SAR charts, IFP heatmap, editable ADMET table, and MedChem SAR analytics."""

    export_html_requested = Signal()
    run_admet_requested = Signal()
    run_plip_batch_requested = Signal(int)
    import_assays_requested = Signal(str)
    project_data_changed = Signal()
    log_message = Signal(str, str)

    if TYPE_CHECKING:
        admet_title_lbl: QLabel
        admet_basis_pill: QLabel
        export_admet_btn: QPushButton
        admet_tox_spin: QDoubleSpinBox
        admet_sol_spin: QDoubleSpinBox
        admet_reset_thresh_btn: QPushButton
        admet_table: QTableWidget
        sar_basis_pill: QLabel
        sar_analytics_tabs: QTabWidget
        pareto_basis_combo: QComboBox
        pareto_qed_cb: QCheckBox
        pareto_geom_cb: QCheckBox
        pareto_herg_cb: QCheckBox
        pareto_table: QTableWidget
        cliff_tc_spin: QDoubleSpinBox
        cliff_high_tc_spin: QDoubleSpinBox
        cliff_delta_spin: QDoubleSpinBox
        cliff_exact_cb: QCheckBox
        cliffs_table: QTableWidget
        core_smarts_edit: QLineEdit
        rgroup_run_btn: QPushButton
        rgroup_reset_btn: QPushButton
        rgroup_note_lbl: QLabel
        rgroup_table: QTableWidget
        assays_import_btn: QPushButton
        assays_clear_btn: QPushButton
        assays_export_btn: QPushButton
        assays_note_lbl: QLabel
        assays_table: QTableWidget

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sar_charts_panel")
        self._project: Project | None = None
        self._reports: list[PLIPReport] = []
        self._records: list[dict[str, Any]] = []
        self._selected_ligand: LigandItem | None = None
        self._theme = "light"
        self._populating_admet = False
        self._populating_assays = False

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
        root.setSpacing(8)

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

        # Primary vertical splitter: Top 2x2 Charts vs Bottom Developability / IFP / ADMET / MedChem SAR
        self.main_splitter = _make_splitter(Qt.Orientation.Vertical, "sar_main_splitter", body)

        # Top pane — resizable 2x2 SVG chart grid via nested splitters
        self.charts_v_splitter = _make_splitter(Qt.Orientation.Vertical, "sar_charts_v_splitter", self.main_splitter)
        self.charts_top_splitter = _make_splitter(
            Qt.Orientation.Horizontal, "sar_charts_top_splitter", self.charts_v_splitter
        )
        self.charts_bottom_splitter = _make_splitter(
            Qt.Orientation.Horizontal, "sar_charts_bottom_splitter", self.charts_v_splitter
        )
        self.eff_card = _SvgCard(self.charts_top_splitter)
        self.corr_card = _SvgCard(self.charts_top_splitter)
        self.dist_card = _SvgCard(self.charts_bottom_splitter)
        self.hotspot_card = _SvgCard(self.charts_bottom_splitter)
        self.charts_top_splitter.addWidget(self.eff_card)
        self.charts_top_splitter.addWidget(self.corr_card)
        self.charts_top_splitter.setStretchFactor(0, 1)
        self.charts_top_splitter.setStretchFactor(1, 1)
        self.charts_bottom_splitter.addWidget(self.dist_card)
        self.charts_bottom_splitter.addWidget(self.hotspot_card)
        self.charts_bottom_splitter.setStretchFactor(0, 1)
        self.charts_bottom_splitter.setStretchFactor(1, 1)
        self.charts_v_splitter.addWidget(self.charts_top_splitter)
        self.charts_v_splitter.addWidget(self.charts_bottom_splitter)
        self.charts_v_splitter.setStretchFactor(0, 1)
        self.charts_v_splitter.setStretchFactor(1, 1)
        self.main_splitter.addWidget(self.charts_v_splitter)

        # Bottom pane — Developability strip + resizable (IFP | ADMET) / MedChem SAR Analytics
        bottom_pane = QWidget(self.main_splitter)
        bot_lay = QVBoxLayout(bottom_pane)
        bot_lay.setContentsMargins(0, 0, 0, 0)
        bot_lay.setSpacing(8)

        dev_card = QFrame(bottom_pane)
        dev_card.setProperty("surface", "card")
        dl = QHBoxLayout(dev_card)
        dl.setContentsMargins(14, 8, 14, 8)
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
        self.run_admet_btn.setToolTip(
            "Run ADMET predictions (ADMET-AI ML if installed, otherwise RDKit Empirical ESOL/BOILED-Egg/Alerts)"
        )
        dl.addWidget(self.run_admet_btn)
        bot_lay.addWidget(dev_card)

        self.lower_splitter = _make_splitter(Qt.Orientation.Vertical, "sar_lower_splitter", bottom_pane)
        self.ifp_admet_splitter = _make_splitter(Qt.Orientation.Horizontal, "sar_ifp_admet_splitter", self.lower_splitter)

        # Left upper pane — IFP Matrix with live filter & column count control
        self.ifp_card = QFrame(self.ifp_admet_splitter)
        self.ifp_card.setProperty("surface", "card")
        il = QVBoxLayout(self.ifp_card)
        il.setContentsMargins(12, 10, 12, 10)
        il.setSpacing(6)

        ifp_hdr = QHBoxLayout()
        ifp_hdr.setSpacing(6)
        ifp_title = QLabel("Residue Interaction Fingerprint (IFP) Matrix", self.ifp_card)
        ifp_title.setProperty("role", "card_title")
        self.ifp_filter_edit = QLineEdit(self.ifp_card)
        self.ifp_filter_edit.setObjectName("sar_ifp_filter_edit")
        self.ifp_filter_edit.setPlaceholderText("Filter residue / contact…")
        self.ifp_filter_edit.setMaximumWidth(170)
        self.ifp_max_cols_spin = QSpinBox(self.ifp_card)
        self.ifp_max_cols_spin.setObjectName("sar_ifp_max_cols_spin")
        self.ifp_max_cols_spin.setRange(5, 60)
        self.ifp_max_cols_spin.setValue(12)
        self.ifp_max_cols_spin.setPrefix("Cols: ")
        self.ifp_pill = QLabel("PLIP Bit-Vector", self.ifp_card)
        self.ifp_pill.setProperty("pill", "info")
        self.ifp_batch_btn = QPushButton("Profile All Ligands (PLIP)", self.ifp_card)
        self.ifp_batch_btn.setObjectName("sar_btn_ifp_batch_plip")
        self.ifp_batch_btn.setProperty("header_btn", "bordered")
        self.ifp_batch_btn.setToolTip("Run PLIP on top pose for every completed ligand to populate the full IFP matrix")
        self.ifp_batch_btn.hide()
        ifp_hdr.addWidget(ifp_title, 1)
        ifp_hdr.addWidget(self.ifp_filter_edit)
        ifp_hdr.addWidget(self.ifp_max_cols_spin)
        ifp_hdr.addWidget(self.ifp_batch_btn)
        ifp_hdr.addWidget(self.ifp_pill)
        il.addLayout(ifp_hdr)

        self.ifp_table = QTableWidget(0, 1, self.ifp_card)
        self.ifp_table.setObjectName("sar_ifp_table")
        self.ifp_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ifp_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ifp_table.setAlternatingRowColors(True)
        self.ifp_table.verticalHeader().setVisible(False)
        self.ifp_table.setMinimumHeight(110)
        il.addWidget(self.ifp_table, 1)

        self.admet_card = build_admet_card(self, self.ifp_admet_splitter)
        self.ifp_admet_splitter.addWidget(self.ifp_card)
        self.ifp_admet_splitter.addWidget(self.admet_card)
        self.ifp_admet_splitter.setStretchFactor(0, 42)
        self.ifp_admet_splitter.setStretchFactor(1, 58)
        self.ifp_admet_splitter.setSizes([380, 520])

        self.sar_analytics_card = build_sar_analytics_card(self, self.lower_splitter)
        self.lower_splitter.addWidget(self.ifp_admet_splitter)
        self.lower_splitter.addWidget(self.sar_analytics_card)
        self.lower_splitter.setStretchFactor(0, 45)
        self.lower_splitter.setStretchFactor(1, 55)
        self.lower_splitter.setSizes([200, 240])
        bot_lay.addWidget(self.lower_splitter, 1)

        self.main_splitter.addWidget(bottom_pane)
        self.main_splitter.setStretchFactor(0, 45)
        self.main_splitter.setStretchFactor(1, 55)
        self.main_splitter.setSizes([340, 440])
        root.addWidget(self.main_splitter, 1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.x_combo.currentIndexChanged.connect(self.refresh_charts)
        self.y_combo.currentIndexChanged.connect(self.refresh_charts)
        self.eng_x_combo.currentIndexChanged.connect(self.refresh_charts)
        self.eng_y_combo.currentIndexChanged.connect(self.refresh_charts)
        self.ifp_filter_edit.textChanged.connect(lambda _t: self._refresh_ifp_table())
        self.ifp_max_cols_spin.valueChanged.connect(lambda _v: self._refresh_ifp_table())
        self.import_assays_btn.clicked.connect(self._browse_assays_file)
        self.export_svg_btn.clicked.connect(self._export_svgs)
        self.export_html_btn.clicked.connect(self.export_html_requested.emit)
        self.run_admet_btn.clicked.connect(self.run_admet_requested.emit)
        self.ifp_batch_btn.clicked.connect(lambda: self.run_plip_batch_requested.emit(1))

        self.eng_x_lbl.hide()
        self.eng_x_combo.hide()
        self.eng_y_lbl.hide()
        self.eng_y_combo.hide()
        self.apply_theme("light")

    def export_admet_to_path(self, output_path: Path | str) -> Path:
        """Export the active project's ADMET predictions to CSV or XLSX."""
        return export_admet_to_path(self, output_path)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.export_svg_btn.setIcon(svg_icon("export", color=p["text"], size=14, theme=self._theme))
        self.export_html_btn.setIcon(svg_icon("export", color=p["primary_text"], size=14, theme=self._theme))
        apply_analytics_theme(self, p, self._theme)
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
        refresh_admet_table(self, sync_thresholds=True)
        self._refresh_sar_analytics()

    def _reload_records_and_charts(self) -> None:
        self._records = extract_sar_records(self._project, self._reports) if self._project is not None else []
        self.refresh_charts()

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
        filter_tok = self.ifp_filter_edit.text().strip().lower()
        filtered_keys = [k for k in feature_keys if filter_tok in k.lower()] if filter_tok else feature_keys
        max_cols = max(5, int(self.ifp_max_cols_spin.value()))
        shown_keys = filtered_keys[:max_cols]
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

        max_cnt = max((int(r.get(k, 0)) for r in rows for k in shown_keys), default=1) or 1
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
        self.ifp_table.resizeColumnsToContents()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for col in range(1, len(headers)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            if self.ifp_table.columnWidth(col) < 92:
                self.ifp_table.setColumnWidth(col, 92)
        hdr.setStretchLastSection(True)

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
        refresh_admet_table(self, sync_thresholds=False)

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
        refresh_pareto_table(self)
        refresh_cliffs_table(self)
        refresh_rgroup_table(self)
        refresh_assays_table(self)

    def _refresh_pareto_table(self) -> None:
        refresh_pareto_table(self)

    def _refresh_cliffs_table(self) -> None:
        refresh_cliffs_table(self)

    def _refresh_rgroup_table(self) -> None:
        refresh_rgroup_table(self)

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
