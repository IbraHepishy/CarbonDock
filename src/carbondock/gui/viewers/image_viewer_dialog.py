"""Shared zoomable/saveable image & vector SVG lightbox viewer and clickable chart cards."""

from __future__ import annotations

from pathlib import Path
import re
import tempfile

from PySide6.QtCore import QByteArray, QEvent, QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPixmap,
    QShortcut,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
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

from carbondock.gui.theme import get_palette, normalize_theme
from carbondock.gui.theme.icons import svg_icon


def _safe_filename(stem: str, fallback: str = "carbondock_image") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return cleaned or fallback


def render_svg_to_pixmap(svg_xml: str, target_w: int, target_h: int, *, dpr: int = 2) -> QPixmap:
    """Render SVG XML crisply at HiDPI preserving aspect ratio."""
    if not _HAS_QT_SVG or QSvgRenderer is None or not svg_xml:
        return QPixmap()
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    if not renderer.isValid():
        return QPixmap()
    vb = renderer.viewBoxF()
    aspect = (vb.width() / vb.height()) if (vb.width() > 0 and vb.height() > 0) else (560.0 / 330.0)
    tw = max(120, int(target_w))
    th = max(80, int(target_h))
    if tw / th > aspect:
        draw_h = th
        draw_w = int(round(th * aspect))
    else:
        draw_w = tw
        draw_h = int(round(tw / aspect))
    scale_dpr = max(1, int(dpr))
    pm = QPixmap(max(1, draw_w * scale_dpr), max(1, draw_h * scale_dpr))
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter)
    painter.end()
    pm.setDevicePixelRatio(float(scale_dpr))
    return pm


def _svg_base_size(svg_xml: str) -> tuple[float, float]:
    """Return intrinsic viewBox dimensions of an SVG XML payload."""
    if _HAS_QT_SVG and QSvgRenderer is not None and svg_xml:
        renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
        if renderer.isValid():
            vb = renderer.viewBoxF()
            if vb.width() > 0 and vb.height() > 0:
                return float(vb.width()), float(vb.height())
            ds = renderer.defaultSize()
            if ds.width() > 0 and ds.height() > 0:
                return float(ds.width()), float(ds.height())
    return 640.0, 420.0


class _ZoomScrollArea(QScrollArea):
    """Scroll area supporting wheel zoom, drag-to-pan, and double-click Fit/100% toggle."""

    zoom_step_requested = Signal(float)
    double_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._panning = False
        self._last_pos = QPoint()
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        delta_y = event.angleDelta().y()
        if delta_y != 0:
            self.zoom_step_requested.emit(1.15 if delta_y > 0 else (1.0 / 1.15))
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._panning = True
            self._last_pos = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._panning:
            cur = event.position().toPoint()
            delta = cur - self._last_pos
            self._last_pos = cur
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self._panning:
            self._panning = False
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ImageViewerDialog(QDialog):
    """Crisp, theme-aware full-size viewer for any SVG chart, 2D diagram, or raster image."""

    def __init__(
        self,
        *,
        title: str,
        svg_xml: str = "",
        pixmap: QPixmap | None = None,
        subtitle: str = "",
        default_stem: str = "carbondock_image",
        theme: str = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("image_viewer_dialog")
        self._title = title or "Image Viewer"
        self._svg_xml = svg_xml or ""
        self._source_pixmap = QPixmap(pixmap) if (pixmap is not None and not pixmap.isNull()) else QPixmap()
        self._default_stem = _safe_filename(default_stem)
        self._theme = normalize_theme(theme)
        self._fit_mode = True
        self._zoom = 1.0
        self._base_w, self._base_h = self._compute_base_size()
        self.setWindowTitle(self._title)
        self._apply_initial_size()

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        # Top toolbar
        self.toolbar = QFrame(self)
        self.toolbar.setObjectName("image_viewer_toolbar")
        self.toolbar.setProperty("image_viewer_bar", True)
        tb = QHBoxLayout(self.toolbar)
        tb.setContentsMargins(8, 6, 8, 6)
        tb.setSpacing(5)

        self.zoom_out_btn = QPushButton(self.toolbar)
        self.zoom_out_btn.setObjectName("image_viewer_btn_zoom_out")
        self.zoom_out_btn.setProperty("header_btn", "bordered")
        self.zoom_out_btn.setFixedWidth(30)
        self.zoom_out_btn.setToolTip("Zoom out (Ctrl+-)")

        self.zoom_lbl = QLabel("Fit", self.toolbar)
        self.zoom_lbl.setObjectName("image_viewer_zoom_lbl")
        self.zoom_lbl.setProperty("role", "zoom_pill")
        self.zoom_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_lbl.setMinimumWidth(84)

        self.zoom_in_btn = QPushButton(self.toolbar)
        self.zoom_in_btn.setObjectName("image_viewer_btn_zoom_in")
        self.zoom_in_btn.setProperty("header_btn", "bordered")
        self.zoom_in_btn.setFixedWidth(30)
        self.zoom_in_btn.setToolTip("Zoom in (Ctrl++)")

        self.fit_btn = QPushButton("Fit", self.toolbar)
        self.fit_btn.setObjectName("image_viewer_btn_fit")
        self.fit_btn.setProperty("header_btn", "bordered")
        self.fit_btn.setToolTip("Fit image to window (Ctrl+0)")

        self.reset_btn = QPushButton("100%", self.toolbar)
        self.reset_btn.setObjectName("image_viewer_btn_reset")
        self.reset_btn.setProperty("header_btn", "bordered")
        self.reset_btn.setToolTip("Reset to 100% actual size (Ctrl+1)")

        tb.addWidget(self.zoom_out_btn)
        tb.addWidget(self.zoom_lbl)
        tb.addWidget(self.zoom_in_btn)
        tb.addWidget(self.fit_btn)
        tb.addWidget(self.reset_btn)

        # Hook for subclasses (e.g., _LigandImageDialog) to inject extra controls
        self.extra_toolbar_layout = QHBoxLayout()
        self.extra_toolbar_layout.setContentsMargins(6, 0, 0, 0)
        self.extra_toolbar_layout.setSpacing(5)
        tb.addLayout(self.extra_toolbar_layout)

        tb.addStretch(1)

        self.copy_btn = QPushButton("Copy", self.toolbar)
        self.copy_btn.setObjectName("image_viewer_btn_copy")
        self.copy_btn.setProperty("header_btn", "bordered")
        self.copy_btn.setToolTip("Copy image to clipboard")

        self.open_ext_btn = QPushButton("System Viewer", self.toolbar)
        self.open_ext_btn.setObjectName("image_viewer_btn_open_ext")
        self.open_ext_btn.setProperty("header_btn", "bordered")
        self.open_ext_btn.setToolTip("Open rendered PNG in your default system viewer")

        self.save_svg_btn = QPushButton("Save SVG…", self.toolbar)
        self.save_svg_btn.setObjectName("image_viewer_btn_save_svg")
        self.save_svg_btn.setProperty("header_btn", "bordered")
        self.save_svg_btn.setToolTip("Save lossless vector SVG file")
        self.save_svg_btn.setEnabled(bool(self._svg_xml))

        self.save_png_btn = QPushButton("Save PNG…", self.toolbar)
        self.save_png_btn.setObjectName("image_viewer_btn_save_png")
        self.save_png_btn.setProperty("variant", "primary")
        self.save_png_btn.setToolTip("Save high-resolution PNG image")

        self.close_btn = QPushButton("Close", self.toolbar)
        self.close_btn.setObjectName("image_viewer_btn_close")
        self.close_btn.setProperty("header_btn", "bordered")

        for btn in (
            self.copy_btn,
            self.open_ext_btn,
            self.save_svg_btn,
            self.save_png_btn,
            self.close_btn,
        ):
            tb.addWidget(btn)
        root.addWidget(self.toolbar)

        # Scrollable zoomable canvas
        self.scroll_area = _ZoomScrollArea(self)
        self.scroll_area.setObjectName("image_viewer_scroll")
        self.scroll_area.setWidgetResizable(False)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        self.img_lbl = QLabel(self.scroll_area)
        self.img_lbl.setObjectName("image_viewer_canvas_lbl")
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setWidget(self.img_lbl)
        root.addWidget(self.scroll_area, 1)

        self.subtitle_lbl = QLabel(subtitle, self)
        self.subtitle_lbl.setObjectName("image_viewer_subtitle_lbl")
        self.subtitle_lbl.setProperty("role", "muted")
        self.subtitle_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_lbl.setWordWrap(True)
        self.subtitle_lbl.setVisible(bool(subtitle))
        root.addWidget(self.subtitle_lbl)

        # Connections
        self.zoom_out_btn.clicked.connect(self.zoom_out)
        self.zoom_in_btn.clicked.connect(self.zoom_in)
        self.fit_btn.clicked.connect(self.fit_to_window)
        self.reset_btn.clicked.connect(self.reset_zoom)
        self.copy_btn.clicked.connect(self._on_copy_clicked)
        self.open_ext_btn.clicked.connect(self._open_in_system_viewer)
        self.save_svg_btn.clicked.connect(self._save_svg_dialog)
        self.save_png_btn.clicked.connect(self._save_png_dialog)
        self.close_btn.clicked.connect(self.accept)
        self.scroll_area.zoom_step_requested.connect(self._scale_by)
        self.scroll_area.double_clicked.connect(self._toggle_fit_or_actual)

        # Keyboard shortcuts
        for seq, slot in (
            ("Ctrl++", self.zoom_in),
            ("Ctrl+=", self.zoom_in),
            ("Ctrl+-", self.zoom_out),
            ("Ctrl+0", self.fit_to_window),
            ("Ctrl+1", self.reset_zoom),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(slot)

        self.apply_theme(self._theme)
        self._render()

    def _apply_initial_size(self) -> None:
        w, h = 980, 700
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = min(w, max(640, int(avail.width() * 0.88)))
            h = min(h, max(480, int(avail.height() * 0.88)))
        self.resize(w, h)

    def _compute_base_size(self) -> tuple[float, float]:
        if self._svg_xml:
            return _svg_base_size(self._svg_xml)
        if not self._source_pixmap.isNull():
            dpr = max(1.0, float(self._source_pixmap.devicePixelRatio()))
            return self._source_pixmap.width() / dpr, self._source_pixmap.height() / dpr
        return 640.0, 420.0

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.zoom_out_btn.setIcon(svg_icon("zoom-out", color=p["text"], size=14, theme=self._theme))
        self.zoom_in_btn.setIcon(svg_icon("zoom-in", color=p["text"], size=14, theme=self._theme))
        self.copy_btn.setIcon(svg_icon("copy", color=p["text"], size=13, theme=self._theme))
        self.open_ext_btn.setIcon(svg_icon("external-link", color=p["text"], size=13, theme=self._theme))
        self.save_svg_btn.setIcon(svg_icon("download", color=p["text"], size=13, theme=self._theme))
        self.save_png_btn.setIcon(svg_icon("download", color=p["primary_text"], size=13, theme=self._theme))

    def set_content(
        self,
        *,
        svg_xml: str | None = None,
        pixmap: QPixmap | None = None,
        subtitle: str | None = None,
    ) -> None:
        if svg_xml is not None:
            self._svg_xml = svg_xml
        if pixmap is not None:
            self._source_pixmap = QPixmap(pixmap) if not pixmap.isNull() else QPixmap()
        if subtitle is not None:
            self.subtitle_lbl.setText(subtitle)
            self.subtitle_lbl.setVisible(bool(subtitle))
        self._base_w, self._base_h = self._compute_base_size()
        self.save_svg_btn.setEnabled(bool(self._svg_xml))
        self._render()

    def has_svg(self) -> bool:
        return bool(self._svg_xml)

    def zoom_factor(self) -> float:
        return self._zoom

    def is_fit_mode(self) -> bool:
        return self._fit_mode

    def set_zoom(self, factor: float) -> None:
        self._fit_mode = False
        self._zoom = max(0.25, min(5.0, float(factor)))
        self._render()

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom * 1.25)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom / 1.25)

    def fit_to_window(self) -> None:
        self._fit_mode = True
        self._render()

    def reset_zoom(self) -> None:
        self._fit_mode = False
        self._zoom = 1.0
        self._render()

    def _scale_by(self, multiplier: float) -> None:
        self.set_zoom(self._zoom * multiplier)

    def _toggle_fit_or_actual(self) -> None:
        if self._fit_mode:
            self.reset_zoom()
        else:
            self.fit_to_window()

    def _compute_render_pixmap(self, target_w: int, target_h: int, *, dpr: int = 2) -> QPixmap:
        if self._svg_xml:
            return render_svg_to_pixmap(self._svg_xml, target_w, target_h, dpr=dpr)
        if not self._source_pixmap.isNull():
            tw = max(40, int(target_w * dpr))
            th = max(40, int(target_h * dpr))
            scaled = self._source_pixmap.scaled(
                tw,
                th,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(float(dpr))
            return scaled
        return QPixmap()

    def _render(self) -> None:
        vp = self.scroll_area.viewport()
        vw = max(240, vp.width() - 24) if vp.width() >= 200 else max(240, self.width() - 56)
        vh = max(180, vp.height() - 24) if vp.height() >= 150 else max(180, self.height() - 120)

        if self._fit_mode:
            sx = vw / max(1.0, self._base_w)
            sy = vh / max(1.0, self._base_h)
            self._zoom = max(0.25, min(5.0, min(sx, sy)))
            self.zoom_lbl.setText(f"Fit · {int(round(self._zoom * 100))}%")
        else:
            self.zoom_lbl.setText(f"{int(round(self._zoom * 100))}%")

        draw_w = max(80, int(round(self._base_w * self._zoom)))
        draw_h = max(60, int(round(self._base_h * self._zoom)))
        pm = self._compute_render_pixmap(draw_w, draw_h, dpr=2)
        if pm.isNull():
            self.img_lbl.clear()
            self.img_lbl.setText("Image preview unavailable.")
            self.img_lbl.resize(max(240, vw), max(160, vh))
            return
        self.img_lbl.setText("")
        self.img_lbl.setPixmap(pm)
        dpr = max(1.0, float(pm.devicePixelRatio()))
        self.img_lbl.resize(QSize(int(round(pm.width() / dpr)), int(round(pm.height() / dpr))))

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._fit_mode:
            self._render()

    def save_svg(self, path: Path | str) -> Path:
        if not self._svg_xml:
            raise ValueError("No vector SVG data is available for this image.")
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(self._svg_xml, encoding="utf-8")
        return out

    def save_png(self, path: Path | str, *, scale: float = 2.5) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if self._svg_xml:
            w = max(240, int(round(self._base_w * scale)))
            h = max(180, int(round(self._base_h * scale)))
            pm = render_svg_to_pixmap(self._svg_xml, w, h, dpr=1)
            if pm.isNull():
                raise RuntimeError("Could not render SVG to PNG (PySide6 QtSvg may be unavailable).")
            pm.save(str(out), "PNG")
            return out
        if not self._source_pixmap.isNull():
            self._source_pixmap.save(str(out), "PNG")
            return out
        raise ValueError("No image data is available to export.")

    def copy_to_clipboard(self) -> bool:
        cb = QApplication.clipboard()
        if cb is None:
            return False
        pm = self._compute_render_pixmap(
            max(480, int(round(self._base_w * 2.0))),
            max(320, int(round(self._base_h * 2.0))),
            dpr=1,
        )
        if pm.isNull():
            return False
        cb.setPixmap(pm)
        return True

    def _on_copy_clicked(self) -> None:
        if self.copy_to_clipboard():
            self.copy_btn.setText("Copied!")

    def _open_in_system_viewer(self) -> None:
        out_path = Path(tempfile.gettempdir()) / f"carbondock_{self._default_stem}.png"
        try:
            self.save_png(out_path, scale=2.5)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_path)))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Could Not Open Viewer", str(exc))

    def _save_svg_dialog(self) -> None:
        if not self._svg_xml:
            return
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            f"Save SVG — {self._title}",
            f"{self._default_stem}.svg",
            "SVG Images (*.svg);;All Files (*)",
        )
        if chosen:
            try:
                self.save_svg(chosen)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "SVG Save Failed", str(exc))

    def _save_png_dialog(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            f"Save PNG — {self._title}",
            f"{self._default_stem}.png",
            "PNG Images (*.png);;All Files (*)",
        )
        if chosen:
            try:
                self.save_png(chosen, scale=2.5)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "PNG Save Failed", str(exc))


class SvgChartCard(QFrame):
    """Reusable HiDPI SVG chart card with click-to-open zoom/save lightbox viewer."""

    open_requested = Signal()

    def __init__(
        self,
        title: str = "Chart",
        *,
        default_stem: str = "carbondock_chart",
        theme: str = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._default_stem = _safe_filename(default_stem)
        self._theme = normalize_theme(theme)
        self._svg_xml = ""
        self.setProperty("surface", "card")
        self.setProperty("clickable_chart_card", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip("Click to open full-size viewer (zoom & save)")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.img_lbl = QLabel(self)
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setMinimumSize(180, 130)
        self.img_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.img_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.img_lbl.setToolTip("Click to open full-size viewer (zoom & save)")
        self.img_lbl.installEventFilter(self)
        lay.addWidget(self.img_lbl, 1)

        # Floating corner expand button (takes zero vertical layout space)
        self.expand_btn = QPushButton(self)
        self.expand_btn.setObjectName(f"{self._default_stem}_btn_expand")
        self.expand_btn.setProperty("inspector_ctrl", True)
        self.expand_btn.setFixedSize(24, 24)
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.setToolTip("Open full-size viewer (zoom & save)")
        self.expand_btn.clicked.connect(self._emit_and_open)
        self.expand_btn.raise_()
        self._reposition_expand_btn()
        self.apply_theme(self._theme)

    def _reposition_expand_btn(self) -> None:
        self.expand_btn.move(max(6, self.width() - self.expand_btn.width() - 8), 8)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.expand_btn.setIcon(svg_icon("maximize", color=p["muted"], size=13, theme=self._theme))

    def set_title(self, title: str) -> None:
        self._title = title or "Chart"

    def set_svg(self, svg_xml: str) -> None:
        self._svg_xml = svg_xml
        self.expand_btn.setEnabled(bool(svg_xml))
        self.img_lbl.setCursor(Qt.CursorShape.PointingHandCursor if svg_xml else Qt.CursorShape.ArrowCursor)
        self._redraw()

    def svg_xml(self) -> str:
        return self._svg_xml

    def has_pixmap(self) -> bool:
        pm = self.img_lbl.pixmap()
        return pm is not None and not pm.isNull()

    def create_viewer_dialog(self) -> ImageViewerDialog | None:
        if not self._svg_xml:
            return None
        return ImageViewerDialog(
            title=self._title,
            svg_xml=self._svg_xml,
            default_stem=self._default_stem,
            theme=self._theme,
            parent=self,
        )

    def open_viewer(self) -> None:
        dlg = self.create_viewer_dialog()
        if dlg is not None:
            dlg.exec()

    def _emit_and_open(self) -> None:
        if not self._svg_xml:
            return
        self.open_requested.emit()
        self.open_viewer()

    def eventFilter(self, watched, event: QEvent) -> bool:  # type: ignore[override]
        if (
            watched is self.img_lbl
            and event.type() == QEvent.Type.MouseButtonRelease
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
            and self._svg_xml
        ):
            self._emit_and_open()
            return True
        return super().eventFilter(watched, event)

    def _redraw(self) -> None:
        if not self._svg_xml:
            self.img_lbl.clear()
            return
        w = self.img_lbl.width() if self.img_lbl.width() >= 180 else 500
        h = self.img_lbl.height() if self.img_lbl.height() >= 130 else 300
        pm = render_svg_to_pixmap(self._svg_xml, w, h, dpr=2)
        if not pm.isNull():
            self.img_lbl.setPixmap(pm)
        else:
            self.img_lbl.setText("Install PySide6 QtSvg to render charts.")

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._reposition_expand_btn()
        self.expand_btn.raise_()
        if self._svg_xml:
            self._redraw()
