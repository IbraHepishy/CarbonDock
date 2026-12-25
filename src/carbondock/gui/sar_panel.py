"""Interactive 2x2 HiDPI SVG SAR Charts & Analytics panel for Step 8."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtSvg import QSvgRenderer

    _HAS_QT_SVG = True
except Exception:  # pragma: no cover
    QSvgRenderer = None  # type: ignore[assignment]
    _HAS_QT_SVG = False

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
from carbondock.core.models import Project
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme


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
        self.setProperty("card", True)
        self._svg_xml = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.img_lbl = QLabel(self)
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setMinimumSize(360, 220)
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
        h = self.img_lbl.height() if self.img_lbl.height() >= 150 else 285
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
    """2x2 pure-Python SVG SAR chart dashboard integrated into Step 8 Results Analysis."""

    export_html_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sar_charts_panel")
        self._project: Project | None = None
        self._reports: list[PLIPReport] = []
        self._records: list[dict[str, Any]] = []
        self._theme = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(8)

        # Controls toolbar
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(QLabel("X:", self))
        self.x_combo = QComboBox(self)
        self.x_combo.setMaximumWidth(145)
        for key, label in SCATTER_X_AXES:
            self.x_combo.addItem(label, key)
        bar.addWidget(self.x_combo)

        bar.addWidget(QLabel("Y:", self))
        self.y_combo = QComboBox(self)
        self.y_combo.setMaximumWidth(155)
        for key, label in SCATTER_Y_AXES:
            self.y_combo.addItem(label, key)
        bar.addWidget(self.y_combo)

        self.eng_x_lbl = QLabel("Eng X:", self)
        self.eng_x_combo = QComboBox(self)
        self.eng_x_combo.setMaximumWidth(135)
        self.eng_y_lbl = QLabel("Y:", self)
        self.eng_y_combo = QComboBox(self)
        self.eng_y_combo.setMaximumWidth(135)
        bar.addWidget(self.eng_x_lbl)
        bar.addWidget(self.eng_x_combo)
        bar.addWidget(self.eng_y_lbl)
        bar.addWidget(self.eng_y_combo)
        bar.addStretch(1)

        self.export_svg_btn = QPushButton("Save SVGs...", self)
        self.export_html_btn = QPushButton("HTML Report...", self)
        self.export_html_btn.setProperty("variant", "primary")
        bar.addWidget(self.export_svg_btn)
        bar.addWidget(self.export_html_btn)
        root.addLayout(bar)

        # 2x2 SVG Grid
        grid = QGridLayout()
        grid.setSpacing(10)
        self.eff_card = _SvgCard(self)
        self.corr_card = _SvgCard(self)
        self.dist_card = _SvgCard(self)
        self.hotspot_card = _SvgCard(self)
        grid.addWidget(self.eff_card, 0, 0)
        grid.addWidget(self.corr_card, 0, 1)
        grid.addWidget(self.dist_card, 1, 0)
        grid.addWidget(self.hotspot_card, 1, 1)
        root.addLayout(grid, 1)

        self.x_combo.currentIndexChanged.connect(self.refresh_charts)
        self.y_combo.currentIndexChanged.connect(self.refresh_charts)
        self.eng_x_combo.currentIndexChanged.connect(self.refresh_charts)
        self.eng_y_combo.currentIndexChanged.connect(self.refresh_charts)
        self.export_svg_btn.clicked.connect(self._export_svgs)
        self.export_html_btn.clicked.connect(self.export_html_requested.emit)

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

    def set_data(self, project: Project | None, reports: list[PLIPReport]) -> None:
        self._project = project
        self._reports = list(reports)
        self._records = extract_sar_records(project, self._reports) if project is not None else []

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
