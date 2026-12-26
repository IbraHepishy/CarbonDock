"""Embedded offline 3Dmol.js interactive molecular viewer with Browser & PyMOL fallbacks."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
from typing import Any
import webbrowser

from PySide6.QtCore import Qt, Signal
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

from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme


_WEBENGINE_PROBED = False
_WEBENGINE_CLS: Any = None
_WEBENGINE_ERROR: str = ""


def get_3dmol_js_path() -> Path:
    """Return the path to the locally bundled offline 3Dmol-min.js library."""
    return Path(__file__).resolve().parents[1] / "data" / "3Dmol-min.js"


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


def build_3dmol_html(
    *,
    dark: bool = False,
    initial_payload: dict[str, Any] | None = None,
    inline_js: bool = True,
) -> str:
    """Build self-contained offline HTML using bundled 3Dmol-min.js (zero external CDN URLs).

    Use inline_js=False with QWebEngineView.setHtml(html, baseUrl) to stay well under
    Chromium's 2 MB data-URL limit; use inline_js=True for standalone browser export.
    """
    if inline_js:
        js_path = get_3dmol_js_path()
        js_code = js_path.read_text(encoding="utf-8") if js_path.is_file() else ""
        script_tag = f"<script>\n{js_code}\n</script>"
    else:
        script_tag = '<script src="3Dmol-min.js"></script>'
    bg = "#0F1419" if dark else "#FFFFFF"
    fg = "#E2E8F0" if dark else "#181C1E"
    init_json = json.dumps(initial_payload) if initial_payload is not None else "null"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>CarbonDock 3Dmol.js Viewer</title>
<style>
  html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: {bg}; color: {fg}; font-family: sans-serif; }}
  #viewport {{ position: relative; width: 100%; height: 100%; }}
  #overlay {{ position: absolute; top: 8px; left: 10px; z-index: 10; font-size: 12px; opacity: 0.88; pointer-events: none; }}
</style>
{script_tag}
</head>
<body>
<div id="overlay"></div>
<div id="viewport"></div>
<script>
(function() {{
  let viewer = null;
  let state = {{
    cartoon: true,
    surface: false,
    pocketSticks: true,
    showRef: true,
    showConsensus: true,
    dark: {'true' if dark else 'false'},
    payload: {init_json},
    highlightRes: null
  }};

  function ensureViewer() {{
    if (!window.$3Dmol) {{
      document.getElementById('overlay').textContent = '3Dmol.js failed to load from local bundle.';
      return null;
    }}
    if (!viewer) {{
      viewer = $3Dmol.createViewer(document.getElementById('viewport'), {{
        backgroundColor: state.dark ? '#0F1419' : '#FFFFFF'
      }});
    }}
    return viewer;
  }}

  function renderScene() {{
    const v = ensureViewer();
    if (!v) return;
    v.clear();
    v.setBackgroundColor(state.dark ? '#0F1419' : '#FFFFFF');
    const p = state.payload;
    if (!p) {{
      document.getElementById('overlay').textContent = 'Select a ligand pose to view in 3D';
      v.render();
      return;
    }}
    document.getElementById('overlay').textContent = p.title || '';

    let recModel = null;
    let poseModel = null;

    if (p.receptor && p.receptor.data) {{
      recModel = v.addModel(p.receptor.data, p.receptor.fmt || 'pdb');
      if (state.cartoon) {{
        recModel.setStyle({{}}, {{cartoon: {{color: state.dark ? '#64748B' : '#94A3B8', opacity: 0.88}}}});
      }} else {{
        recModel.setStyle({{}}, {{line: {{color: state.dark ? '#475569' : '#CBD5E1', opacity: 0.6}}}});
      }}
      if (state.surface) {{
        v.addSurface($3Dmol.SurfaceType.VDW, {{opacity: 0.30, color: state.dark ? '#334155' : '#E2E8F0'}}, {{model: recModel.getID()}});
      }}
    }}

    if (p.pose && p.pose.data) {{
      poseModel = v.addModel(p.pose.data, p.pose.fmt || 'sdf');
      poseModel.setStyle({{}}, {{stick: {{radius: 0.22, colorscheme: 'cyanCarbon'}}}});
    }}

    if (recModel && state.pocketSticks && poseModel) {{
      v.addStyle(
        {{model: recModel.getID(), within: {{distance: 5.0, sel: {{model: poseModel.getID()}}}}}},
        {{stick: {{radius: 0.12, colorscheme: 'grayCarbon'}}}}
      );
    }}

    if (recModel && state.highlightRes) {{
      const h = state.highlightRes;
      const resiInt = parseInt(h.resi, 10);
      if (!isNaN(resiInt)) {{
        const hSel = h.chain
          ? {{model: recModel.getID(), chain: h.chain, resi: resiInt}}
          : {{model: recModel.getID(), resi: resiInt}};
        v.addStyle(hSel, {{stick: {{radius: 0.24, color: '#F59E0B'}}}});
        v.addLabel(
          h.label || (h.resn + h.resi),
          {{
            fontSize: 12,
            fontColor: state.dark ? '#FDE68A' : '#92400E',
            backgroundColor: state.dark ? '#181E24' : '#FEF3C7',
            backgroundOpacity: 0.85
          }},
          hSel
        );
        v.zoomTo(hSel, 400);
      }}
    }} else if (poseModel) {{
      v.zoomTo({{model: poseModel.getID()}});
    }} else if (recModel) {{
      v.zoomTo({{model: recModel.getID()}});
    }}

    if (state.showRef && p.ref && p.ref.data) {{
      const refModel = v.addModel(p.ref.data, p.ref.fmt || 'pdb');
      refModel.setStyle({{}}, {{stick: {{radius: 0.18, colorscheme: 'greenCarbon', opacity: 0.85}}}});
    }}

    if (state.showConsensus && p.consensus && p.consensus.length) {{
      const colors = ['magentaCarbon', 'yellowCarbon', 'orangeCarbon', 'blueCarbon'];
      p.consensus.forEach(function(item, idx) {{
        if (item && item.data) {{
          const m = v.addModel(item.data, item.fmt || 'sdf');
          m.setStyle({{}}, {{stick: {{radius: 0.15, colorscheme: colors[idx % colors.length], opacity: 0.78}}}});
        }}
      }});
    }}

    v.render();
  }}

  window.cdLoadScene = function(payload) {{
    state.payload = payload;
    state.highlightRes = null;
    renderScene();
  }};

  window.cdHighlightInteraction = function(resInfo) {{
    state.highlightRes = resInfo || null;
    renderScene();
  }};

  window.cdSetStyle = function(opts) {{
    if (opts) {{
      Object.keys(opts).forEach(function(k) {{ state[k] = opts[k]; }});
    }}
    renderScene();
  }};

  window.cdSetTheme = function(isDark) {{
    state.dark = !!isDark;
    document.body.style.background = state.dark ? '#0F1419' : '#FFFFFF';
    document.body.style.color = state.dark ? '#E2E8F0' : '#181C1E';
    renderScene();
  }};

  window.cdResetView = function() {{
    state.highlightRes = null;
    renderScene();
  }};

  window.cdPngDataUrl = function() {{
    const v = ensureViewer();
    return v ? v.pngURI() : '';
  }};

  window.addEventListener('resize', function() {{
    if (viewer) {{
      viewer.resize();
      viewer.render();
    }}
  }});

  document.addEventListener('DOMContentLoaded', renderScene);
}})();
</script>
</body>
</html>
"""


def _read_struct_payload(path: Path | str | None) -> dict[str, str] | None:
    if path is None:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    ext = p.suffix.lower().lstrip(".")
    fmt = "sdf" if ext in {"sdf", "sd", "mol"} else ("mol2" if ext == "mol2" else "pdb")
    try:
        data = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return {"data": data, "fmt": fmt}


class Embedded3DViewerWidget(QWidget):
    """Offline 3Dmol.js viewer widget with Browser & PyMOL handoff and ABI-safe fallback."""

    open_pymol_requested = Signal()
    install_component_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._use_webengine = has_webengine() and get_3dmol_js_path().is_file()
        self._page_ready = False
        self._pending_payload: dict[str, Any] | None = None
        self._last_title = ""
        self._styles = {
            "cartoon": True,
            "surface": False,
            "pocketSticks": True,
            "showRef": True,
            "showConsensus": True,
        }

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        # Toolbar
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.cartoon_btn = self._toggle_btn("Cartoon", True)
        self.surface_btn = self._toggle_btn("Surface", False)
        self.pocket_btn = self._toggle_btn("Pocket", True)
        self.ref_btn = self._toggle_btn("Ref", True)
        self.consensus_btn = self._toggle_btn("Consensus", True)
        self.reset_btn = QPushButton("Reset", self)
        self.browser_btn = QPushButton("Open 3D in Browser", self)
        self.png_btn = QPushButton("Save PNG", self)
        self.pymol_btn = QPushButton("Open in PyMOL", self)
        self.pymol_btn.setProperty("variant", "primary")
        for b in (
            self.cartoon_btn,
            self.surface_btn,
            self.pocket_btn,
            self.ref_btn,
            self.consensus_btn,
        ):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.reset_btn)
        bar.addWidget(self.browser_btn)
        bar.addWidget(self.png_btn)
        bar.addWidget(self.pymol_btn)
        root.addLayout(bar)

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
            card.setProperty("card", True)
            clay = QVBoxLayout(card)
            clay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            clay.setSpacing(10)
            self.fallback_title = QLabel("3Dmol.js Interactive Viewer", card)
            self.fallback_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
            self.fallback_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
            diag_err = webengine_init_err or (_WEBENGINE_ERROR if not is_offscreen else "")
            if is_offscreen:
                msg = (
                    "Running in headless/offscreen mode — live WebGL viewport is disabled.\n"
                    "Click 'Open 3D in Browser' or 'Open in PyMOL' to inspect poses interactively."
                )
            else:
                msg = (
                    "Embedded QtWebEngine viewport is unavailable in this Qt6 environment.\n"
                    "You can view the exact 3Dmol.js scene with 'Open 3D in Browser', "
                    "launch PyMOL, or install matching conda-forge qt6-webengine."
                )
            self.fallback_lbl = QLabel(msg, card)
            self.fallback_lbl.setWordWrap(True)
            self.fallback_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.fallback_lbl.setProperty("role", "muted")
            clay.addWidget(self.fallback_title)
            clay.addWidget(self.fallback_lbl)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            fb_browser_btn = QPushButton("Open 3D in Browser", card)
            fb_browser_btn.setProperty("variant", "primary")
            fb_browser_btn.clicked.connect(self.open_in_browser)
            fb_install_btn = QPushButton("Install Embedded 3D (WebEngine)...", card)
            fb_install_btn.clicked.connect(lambda: self.install_component_requested.emit("PySide6-WebEngine"))
            btn_row.addWidget(fb_browser_btn)
            if not is_offscreen:
                btn_row.addWidget(fb_install_btn)
            clay.addLayout(btn_row)

            if diag_err:
                detail = QLabel(f"Detail: {diag_err[:220]}", card)
                detail.setWordWrap(True)
                detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
                detail.setProperty("role", "muted")
                detail.setStyleSheet("font-size: 8pt;")
                clay.addWidget(detail)

            self.fallback_card = card
            root.addWidget(card, 1)

        # Wire toolbar
        self.cartoon_btn.toggled.connect(lambda v: self._set_style("cartoon", v))
        self.surface_btn.toggled.connect(lambda v: self._set_style("surface", v))
        self.pocket_btn.toggled.connect(lambda v: self._set_style("pocketSticks", v))
        self.ref_btn.toggled.connect(lambda v: self._set_style("showRef", v))
        self.consensus_btn.toggled.connect(lambda v: self._set_style("showConsensus", v))
        self.reset_btn.clicked.connect(self._reset_view)
        self.browser_btn.clicked.connect(self.open_in_browser)
        self.png_btn.clicked.connect(self._save_png)
        self.pymol_btn.clicked.connect(self.open_pymol_requested.emit)
        self.apply_theme("light")

    def _toggle_btn(self, label: str, checked: bool) -> QPushButton:
        btn = QPushButton(label, self)
        btn.setCheckable(True)
        btn.setChecked(checked)
        return btn

    def _on_load_finished(self, ok: bool) -> None:
        self._page_ready = bool(ok)
        if self._page_ready and self._pending_payload is not None:
            self._push_payload(self._pending_payload)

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
        """Write a self-contained offline 3Dmol.js HTML scene and open it in the default browser."""
        html = build_3dmol_html(dark=(self._theme == "dark"), initial_payload=self._pending_payload)
        out_path = Path(tempfile.gettempdir()) / "carbondock_3d_view.html"
        out_path.write_text(html, encoding="utf-8")
        webbrowser.open(out_path.as_uri())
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
    ) -> None:
        """Load receptor + docked pose (+ optional co-crystal ref / consensus overlay) into 3Dmol.js."""
        self._last_title = title
        payload: dict[str, Any] = {
            "title": title,
            "receptor": _read_struct_payload(receptor_pdb),
            "pose": _read_struct_payload(pose_path),
            "ref": _read_struct_payload(ref_path),
            "consensus": [p for item in (consensus_poses or []) if (p := _read_struct_payload(item)) is not None],
            "interactions": list(interactions or []),
        }
        self._pending_payload = payload
        if self.fallback_card is not None:
            self.fallback_title.setText(title or "3Dmol.js Interactive Viewer")
        self._push_payload(payload)

    def highlight_interaction(self, interaction: dict[str, Any] | None) -> None:
        """Zoom and highlight a residue/interaction selected from the PLIP table."""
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
        p = get_palette(self._theme)
        self.pymol_btn.setIcon(svg_icon("eye", color=p["primary_text"], size=14, theme=self._theme))
        self.reset_btn.setIcon(svg_icon("reset", color=p["text"], size=14, theme=self._theme))
        if self.web_view is not None and self._page_ready:
            self._run_js(f"window.cdSetTheme({'true' if self._theme == 'dark' else 'false'});")
