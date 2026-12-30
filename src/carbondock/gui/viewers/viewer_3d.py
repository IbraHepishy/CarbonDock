"""Embedded local 3Dmol.js interactive molecular viewer with Browser & PyMOL fallbacks."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
from typing import Any
import webbrowser

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme
from carbondock.gui.viewers.viewer_3d_html import (
    _read_struct_payload,
    _serve_3d_html,
    build_3dmol_html,
    get_3dmol_js_path,
)


_WEBENGINE_PROBED = False
_WEBENGINE_CLS: Any = None
_WEBENGINE_ERROR: str = ""


def _load_qwebengineview_cls() -> Any:
    """Actually import QWebEngineView once, catching missing libraries or Qt6 ABI mismatches."""
    global _WEBENGINE_PROBED, _WEBENGINE_CLS, _WEBENGINE_ERROR
    if _WEBENGINE_PROBED:
        return _WEBENGINE_CLS
    _WEBENGINE_PROBED = True
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView

        _WEBENGINE_CLS = QWebEngineView
        _WEBENGINE_ERROR = ""
    except Exception as exc:  # noqa: BLE001
        _WEBENGINE_CLS = None
        _WEBENGINE_ERROR = str(exc)
    return _WEBENGINE_CLS


def get_webengine_error() -> str:
    """Return the diagnostic error message if QWebEngineView failed to load."""
    _load_qwebengineview_cls()
    return _WEBENGINE_ERROR


def has_webengine() -> bool:
    """Return True if QWebEngineView imports cleanly and we are not running offscreen."""
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return False
    return _load_qwebengineview_cls() is not None


class Embedded3DViewerWidget(QWidget):
    """Local 3Dmol.js viewer supporting receptor, ligand, pocket+box, and PLIP 3D modes."""

    open_pymol_requested = Signal()
    install_component_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("embedded_3d_viewer")
        self._theme = "light"
        self._scene_mode = "results"
        self._use_webengine = has_webengine() and get_3dmol_js_path().is_file()
        self._page_ready = False
        self._pending_payload: dict[str, Any] | None = None
        self._last_title = ""
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(30)
        self._sync_timer.timeout.connect(self._sync_viewport)
        self._styles = {
            "cartoon": True,
            "surface": False,
            "pocketSticks": True,
            "showRef": True,
            "showConsensus": True,
            "showBox": True,
            "showPlip3D": True,
        }

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        # Single compact icon-only toolbar row with rich tooltips (zero text wrapping)
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QSizePolicy

        toolbar = QHBoxLayout()
        toolbar.setSpacing(3)
        self.cartoon_btn = self._icon_toggle("viewer3d_btn_cartoon", "Toggle protein ribbon cartoon", True)
        self.surface_btn = self._icon_toggle("viewer3d_btn_surface", "Toggle molecular VDW surface", False)
        self.pocket_btn = self._icon_toggle("viewer3d_btn_pocket", "Toggle binding-pocket residue sticks (5 Å)", True)
        self.box_btn = self._icon_toggle("viewer3d_btn_box", "Toggle docking search box wireframe", True)
        self.plip_3d_btn = self._icon_toggle("viewer3d_btn_plip", "Toggle 3D PLIP interaction cylinders & labels", True)
        self.ref_btn = self._icon_toggle("viewer3d_btn_ref", "Toggle co-crystal reference ligand", True)
        self.consensus_btn = self._icon_toggle("viewer3d_btn_consensus", "Toggle consensus engine pose overlay", True)
        for b in (
            self.cartoon_btn,
            self.surface_btn,
            self.pocket_btn,
            self.box_btn,
            self.plip_3d_btn,
            self.ref_btn,
            self.consensus_btn,
        ):
            toolbar.addWidget(b)

        toolbar.addStretch(1)
        sep = QFrame(self)
        sep.setProperty("viewer3d_sep", True)
        sep.setFixedHeight(18)
        toolbar.addWidget(sep)

        self.reset_btn = self._icon_action("viewer3d_btn_reset", "Reset 3D camera & highlight", QSize(28, 26))
        self.browser_btn = self._icon_action("viewer3d_btn_browser", "Open interactive 3Dmol.js scene in web browser", QSize(28, 26))
        self.png_btn = self._icon_action("viewer3d_btn_png", "Save 3D viewport snapshot as PNG", QSize(28, 26))
        self.pymol_btn = QPushButton("", self)
        self.pymol_btn.setObjectName("viewer3d_btn_pymol")
        self.pymol_btn.setProperty("variant", "primary")
        self.pymol_btn.setFixedSize(30, 26)
        self.pymol_btn.setIconSize(QSize(15, 15))
        self.pymol_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pymol_btn.setToolTip("Open scene in PyMOL")
        for b in (self.reset_btn, self.browser_btn, self.png_btn, self.pymol_btn):
            toolbar.addWidget(b)
        root.addLayout(toolbar)

        self.web_view = None
        self.fallback_card: QFrame | None = None
        webengine_init_err = ""
        if self._use_webengine:
            try:
                view_cls = _load_qwebengineview_cls()
                if view_cls is not None:
                    from PySide6.QtCore import QUrl
                    from PySide6.QtWebEngineCore import QWebEngineSettings

                    self.web_view = view_cls(self)
                    settings = self.web_view.settings()
                    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
                    settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
                    settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
                    self.web_view.loadFinished.connect(self._on_load_finished)
                    base_url = QUrl.fromLocalFile(str(get_3dmol_js_path().parent.resolve()) + "/")
                    self.web_view.setHtml(build_3dmol_html(dark=False, inline_js=False), base_url)
                    root.addWidget(self.web_view, 1)
            except Exception as exc:  # noqa: BLE001
                self.web_view = None
                webengine_init_err = str(exc)

        if self.web_view is None:
            card = QFrame(self)
            card.setProperty("surface", "card")
            clay = QVBoxLayout(card)
            clay.setContentsMargins(12, 8, 12, 8)
            clay.setSpacing(5)
            clay.addStretch(1)
            self.fallback_title = QLabel("3Dmol.js Interactive Viewer", card)
            self.fallback_title.setProperty("role", "step_title")
            self.fallback_title.setWordWrap(True)
            self.fallback_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            self.fallback_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
            diag_err = webengine_init_err or (_WEBENGINE_ERROR if not is_offscreen else "")
            if is_offscreen:
                msg = "Live WebGL paused in headless mode. Open in Browser or PyMOL."
            else:
                msg = "QtWebEngine unavailable — open in Browser, launch PyMOL, or install qt6-webengine."
            self.fallback_lbl = QLabel(msg, card)
            self.fallback_lbl.setWordWrap(True)
            self.fallback_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            self.fallback_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.fallback_lbl.setProperty("role", "step_sub")
            clay.addWidget(self.fallback_title)
            clay.addWidget(self.fallback_lbl)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            fb_browser_btn = QPushButton("Open 3D in Browser", card)
            fb_browser_btn.setProperty("variant", "primary")
            fb_browser_btn.clicked.connect(self.open_in_browser)
            btn_row.addWidget(fb_browser_btn)
            if not is_offscreen:
                fb_install_btn = QPushButton("Install Embedded 3D (WebEngine)...", card)
                fb_install_btn.clicked.connect(lambda: self.install_component_requested.emit("PySide6-WebEngine"))
                btn_row.addWidget(fb_install_btn)
            clay.addLayout(btn_row)

            if diag_err:
                detail = QLabel(f"Detail: {diag_err[:220]}", card)
                detail.setWordWrap(True)
                detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
                detail.setProperty("role", "step_sub")
                clay.addWidget(detail)

            clay.addStretch(1)
            self.fallback_card = card
            root.addWidget(card, 1)

        # Keep the toolbar uncluttered when embedded QtWebEngine is active; expose browser launch only as a fallback.
        self.browser_btn.setVisible(self.web_view is None)

        # Wire toolbar
        self.cartoon_btn.toggled.connect(lambda v: self._set_style("cartoon", v))
        self.surface_btn.toggled.connect(lambda v: self._set_style("surface", v))
        self.pocket_btn.toggled.connect(lambda v: self._set_style("pocketSticks", v))
        self.box_btn.toggled.connect(lambda v: self._set_style("showBox", v))
        self.plip_3d_btn.toggled.connect(lambda v: self._set_style("showPlip3D", v))
        self.ref_btn.toggled.connect(lambda v: self._set_style("showRef", v))
        self.consensus_btn.toggled.connect(lambda v: self._set_style("showConsensus", v))
        for b in (
            self.cartoon_btn,
            self.surface_btn,
            self.pocket_btn,
            self.box_btn,
            self.plip_3d_btn,
            self.ref_btn,
            self.consensus_btn,
        ):
            b.toggled.connect(lambda _v: self._refresh_toolbar_icons())
        self.reset_btn.clicked.connect(self._reset_view)
        self.browser_btn.clicked.connect(self.open_in_browser)
        self.png_btn.clicked.connect(self._save_png)
        self.pymol_btn.clicked.connect(self.open_pymol_requested.emit)
        self.set_scene_mode("results")
        self.apply_theme("light")

    def _icon_toggle(self, obj_name: str, tooltip: str, checked: bool) -> QPushButton:
        from PySide6.QtCore import QSize

        btn = QPushButton("", self)
        btn.setObjectName(obj_name)
        btn.setProperty("viewer3d_icon", True)
        btn.setCheckable(True)
        btn.setChecked(checked)
        btn.setFixedSize(28, 26)
        btn.setIconSize(QSize(15, 15))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tooltip)
        return btn

    def _icon_action(self, obj_name: str, tooltip: str, size) -> QPushButton:
        from PySide6.QtCore import QSize

        btn = QPushButton("", self)
        btn.setObjectName(obj_name)
        btn.setProperty("viewer3d_icon", True)
        btn.setFixedSize(size)
        btn.setIconSize(QSize(14, 14))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tooltip)
        return btn

    def _refresh_toolbar_icons(self) -> None:
        p = get_palette(self._theme)
        toggle_map = (
            (self.cartoon_btn, "ribbon"),
            (self.surface_btn, "surface"),
            (self.pocket_btn, "target"),
            (self.box_btn, "cube"),
            (self.plip_3d_btn, "interactions"),
            (self.ref_btn, "hexagon-ref"),
            (self.consensus_btn, "layers"),
        )
        for btn, icon_name in toggle_map:
            col = p["primary"] if btn.isChecked() else p["muted"]
            btn.setIcon(svg_icon(icon_name, color=col, size=15, theme=self._theme))
        self.reset_btn.setIcon(svg_icon("reset", color=p["text"], size=14, theme=self._theme))
        self.browser_btn.setIcon(svg_icon("external-link", color=p["text"], size=14, theme=self._theme))
        self.png_btn.setIcon(svg_icon("camera", color=p["text"], size=14, theme=self._theme))
        self.pymol_btn.setIcon(svg_icon("eye", color=p["primary_text"], size=15, theme=self._theme))

    def set_scene_mode(self, mode: str) -> None:
        """Show only context-relevant 3D style controls for the active workflow step."""
        m = str(mode or "results").strip().lower()
        self._scene_mode = m if m in {"receptor", "ligand", "pocket", "results"} else "results"
        is_rec = self._scene_mode == "receptor"
        is_lig = self._scene_mode == "ligand"
        is_pk = self._scene_mode == "pocket"
        is_res = self._scene_mode == "results"
        self.cartoon_btn.setVisible(not is_lig)
        self.surface_btn.setVisible(not is_lig)
        self.pocket_btn.setVisible(is_res)
        self.box_btn.setVisible(is_pk)
        self.plip_3d_btn.setVisible(is_res)
        self.ref_btn.setVisible(is_rec or is_pk or is_res)
        self.consensus_btn.setVisible(is_res)
        self.pymol_btn.setVisible(is_res or is_pk or is_rec)

    def _sync_viewport(self) -> None:
        if self.web_view is not None and self._page_ready and self.isVisible():
            self._run_js("window.cdSyncViewport && window.cdSyncViewport();")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.web_view is not None and self._page_ready:
            self._sync_timer.start()

    def _on_load_finished(self, ok: bool) -> None:
        self._page_ready = bool(ok)
        if self._page_ready and self._pending_payload is not None:
            self._push_payload(self._pending_payload)
        if self._page_ready and self.isVisible():
            self._sync_timer.start()

    def _run_js(self, code: str, callback=None) -> None:
        if self.web_view is None or not self._page_ready:
            return
        if callback is not None:
            self.web_view.page().runJavaScript(code, callback)
        else:
            self.web_view.page().runJavaScript(code)

    def _push_payload(self, payload: dict[str, Any] | None) -> None:
        if self.web_view is None:
            return
        if not self._page_ready:
            self._pending_payload = payload
            return
        js_arg = json.dumps(payload)
        self._run_js(f"window.cdLoadScene({js_arg});")

    def _set_style(self, key: str, value: bool) -> None:
        self._styles[key] = bool(value)
        if self.web_view is not None and self._page_ready:
            self._run_js(f"window.cdSetStyle({json.dumps({key: bool(value)})});")

    def _reset_view(self) -> None:
        self._run_js("window.cdResetView();")

    def open_in_browser(self) -> Path | None:
        """Write standalone 3Dmol.js HTML and serve it over loopback 127.0.0.1 for reliable browser rendering."""
        html = build_3dmol_html(dark=(self._theme == "dark"), initial_payload=self._pending_payload)
        out_path = Path(tempfile.gettempdir()) / "carbondock_3d_view.html"
        out_path.write_text(html, encoding="utf-8")
        try:
            url = _serve_3d_html(html)
        except OSError:
            url = out_path.as_uri()
        opened = False
        try:
            opened = bool(QDesktopServices.openUrl(QUrl(url)))
        except Exception:  # noqa: BLE001
            opened = False
        if not opened:
            webbrowser.open(url)
        return out_path

    def _save_png(self) -> None:
        if self.web_view is None or not self._page_ready:
            QMessageBox.information(
                self,
                "Snapshot Unavailable",
                "Embedded 3D viewport is not active in this session. Use 'Open 3D in Browser' or 'Open in PyMOL'.",
            )
            return

        def _on_data(data_url: str) -> None:
            if not data_url or "," not in data_url:
                QMessageBox.warning(self, "Snapshot Failed", "Could not capture 3D viewport image.")
                return
            path_str, _ = QFileDialog.getSaveFileName(
                self, "Save 3D Snapshot", "carbondock_3d_pose.png", "PNG Images (*.png)"
            )
            if not path_str:
                return
            raw = base64.b64decode(data_url.split(",", 1)[1])
            Path(path_str).write_bytes(raw)

        self._run_js("window.cdPngDataUrl();", _on_data)

    def load_scene(
        self,
        receptor_pdb: Path | str | None,
        pose_path: Path | str | None,
        *,
        ref_path: Path | str | None = None,
        consensus_poses: list[Path | str] | None = None,
        interactions: list[dict[str, Any]] | None = None,
        title: str = "",
        mode: str = "results",
        box: dict[str, Any] | None = None,
        pocket: dict[str, Any] | None = None,
    ) -> None:
        """Load receptor, ligand, pocket+box, or docked pose with 3D PLIP interactions."""
        self.set_scene_mode(mode)
        self._last_title = title
        payload: dict[str, Any] = {
            "mode": self._scene_mode,
            "title": title,
            "receptor": _read_struct_payload(receptor_pdb),
            "pose": _read_struct_payload(pose_path),
            "ref": _read_struct_payload(ref_path),
            "consensus": [p for item in (consensus_poses or []) if (p := _read_struct_payload(item)) is not None],
            "interactions": list(interactions or []),
            "box": box,
            "pocket": pocket,
        }
        self._pending_payload = payload
        if self.fallback_card is not None:
            self.fallback_title.setText(title or "3Dmol.js Interactive Viewer")
        self._push_payload(payload)

    def highlight_interaction(self, interaction: dict[str, Any] | None) -> None:
        """Zoom and highlight a residue/interaction selected from the 2D panel or PLIP table."""
        if self.web_view is not None and self._page_ready:
            self._run_js(f"window.cdHighlightInteraction({json.dumps(interaction)});")

    def clear(self) -> None:
        self._pending_payload = None
        self._last_title = ""
        if self.fallback_card is not None:
            self.fallback_title.setText("3Dmol.js Interactive Viewer")
        self._push_payload(None)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self._refresh_toolbar_icons()
        if self.web_view is not None and self._page_ready:
            self._run_js(f"window.cdSetTheme({'true' if self._theme == 'dark' else 'false'});")
