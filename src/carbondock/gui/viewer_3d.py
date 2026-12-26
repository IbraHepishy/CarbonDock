"""Embedded local 3Dmol.js interactive molecular viewer with Browser & PyMOL fallbacks."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any
from urllib.parse import urlparse
import webbrowser

from PySide6.QtCore import Qt, QUrl, Signal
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

from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme


_WEBENGINE_PROBED = False
_WEBENGINE_CLS: Any = None
_WEBENGINE_ERROR: str = ""

_LOCAL_SERVER_LOCK = threading.Lock()
_LOCAL_SERVER: ThreadingHTTPServer | None = None
_LOCAL_SERVER_PORT = 0
_LOCAL_HTML_BYTES = b""
_LOCAL_HTML_SEQ = 0


def _serve_3d_html(html_text: str) -> str:
    """Serve standalone 3Dmol HTML over loopback 127.0.0.1 so Flatpak/Snap browsers load cleanly."""
    global _LOCAL_SERVER, _LOCAL_SERVER_PORT, _LOCAL_HTML_BYTES, _LOCAL_HTML_SEQ
    with _LOCAL_SERVER_LOCK:
        _LOCAL_HTML_BYTES = html_text.encode("utf-8")
        _LOCAL_HTML_SEQ += 1
        seq = _LOCAL_HTML_SEQ
        if _LOCAL_SERVER is None:

            class _Handler(BaseHTTPRequestHandler):
                def do_GET(self) -> None:  # noqa: N802
                    path = urlparse(self.path).path
                    if path in ("/", "/carbondock_3d_view.html"):
                        with _LOCAL_SERVER_LOCK:
                            body = _LOCAL_HTML_BYTES
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(body)
                    else:
                        self.send_response(404)
                        self.end_headers()

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    return

            server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            _LOCAL_SERVER_PORT = int(server.server_address[1])
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            _LOCAL_SERVER = server
        port = _LOCAL_SERVER_PORT
    return f"http://127.0.0.1:{port}/carbondock_3d_view.html?v={seq}"


def get_3dmol_js_path() -> Path:
    """Return the path to the locally bundled 3Dmol-min.js library."""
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
    """Build self-contained HTML using bundled 3Dmol-min.js (zero external CDN URLs).

    Use inline_js=False with QWebEngineView.setHtml(html, baseUrl) to stay well under
    Chromium's 2 MB data-URL limit; use inline_js=True for standalone browser export.
    """
    if inline_js:
        js_path = get_3dmol_js_path()
        js_code = js_path.read_text(encoding="utf-8") if js_path.is_file() else ""
        script_tag = f"<script>\n{js_code}\n</script>"
    else:
        script_tag = '<script src="3Dmol-min.js"></script>'
    bg = "#0F1419" if dark else "#F4F7FA"
    fg = "#E2E8F0" if dark else "#181C1E"
    init_json = (
        json.dumps(initial_payload).replace("</", "<\\/")
        if initial_payload is not None
        else "null"
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>CarbonDock 3Dmol.js Viewer</title>
<style>
  html, body {{ margin: 0; padding: 0; width: 100vw; height: 100vh; overflow: hidden; background: {bg}; color: {fg}; font-family: system-ui, -apple-system, sans-serif; }}
  #viewport {{ position: relative; width: 100vw; height: 100vh; }}
  #overlay {{
    position: absolute; top: 8px; left: 8px; z-index: 10;
    font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 5px;
    background: {'rgba(15, 20, 25, 0.72)' if dark else 'rgba(255, 255, 255, 0.80)'};
    border: 1px solid {'rgba(45, 51, 57, 0.85)' if dark else 'rgba(201, 207, 214, 0.90)'};
    pointer-events: none; max-width: calc(100% - 24px); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
</style>
{script_tag}
</head>
<body>
<div id="overlay"></div>
<div id="viewport"></div>
<script>
(function() {{
  let viewer = null;
  let resizeRaf = null;
  let state = {{
    cartoon: true,
    surface: false,
    pocketSticks: true,
    showRef: true,
    showConsensus: true,
    showBox: true,
    showPlip3D: true,
    dark: {'true' if dark else 'false'},
    payload: {init_json},
    highlightRes: null
  }};

  function bgHex() {{
    return state.dark ? '#0F1419' : '#F4F7FA';
  }}

  function ensureViewer() {{
    if (!window.$3Dmol) {{
      document.getElementById('overlay').textContent = '3Dmol.js failed to load from local bundle.';
      return null;
    }}
    if (!viewer) {{
      viewer = $3Dmol.createViewer(document.getElementById('viewport'), {{
        backgroundColor: bgHex(),
        antialias: true,
        cartoonQuality: 10
      }});
      if (window.ResizeObserver) {{
        const ro = new ResizeObserver(function() {{
          if (resizeRaf) cancelAnimationFrame(resizeRaf);
          resizeRaf = requestAnimationFrame(function() {{
            if (viewer) {{ viewer.resize(); viewer.render(); }}
          }});
        }});
        ro.observe(document.getElementById('viewport'));
      }}
    }}
    return viewer;
  }}

  function atomCentroid(atoms) {{
    if (!atoms || !atoms.length) return null;
    let sx = 0, sy = 0, sz = 0;
    for (let i = 0; i < atoms.length; i++) {{
      sx += atoms[i].x; sy += atoms[i].y; sz += atoms[i].z;
    }}
    return {{ x: sx / atoms.length, y: sy / atoms.length, z: sz / atoms.length }};
  }}

  function nearestAtomPair(resAtoms, poseAtoms) {{
    if (!resAtoms || !resAtoms.length || !poseAtoms || !poseAtoms.length) return null;
    let best = null, bestD2 = Infinity;
    for (let i = 0; i < resAtoms.length; i++) {{
      const a = resAtoms[i];
      if (a.elem === 'H') continue;
      for (let j = 0; j < poseAtoms.length; j++) {{
        const b = poseAtoms[j];
        if (b.elem === 'H') continue;
        const dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
        const d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < bestD2) {{
          bestD2 = d2;
          best = {{ start: {{x: a.x, y: a.y, z: a.z}}, end: {{x: b.x, y: b.y, z: b.z}} }};
        }}
      }}
    }}
    return best;
  }}

  function drawSearchBox(v, box) {{
    if (!box || !box.center || !box.size) return;
    const cx = box.center[0], cy = box.center[1], cz = box.center[2];
    const hx = box.size[0] * 0.5, hy = box.size[1] * 0.5, hz = box.size[2] * 0.5;
    const corners = [
      {{x: cx - hx, y: cy - hy, z: cz - hz}},
      {{x: cx + hx, y: cy - hy, z: cz - hz}},
      {{x: cx + hx, y: cy + hy, z: cz - hz}},
      {{x: cx - hx, y: cy + hy, z: cz - hz}},
      {{x: cx - hx, y: cy - hy, z: cz + hz}},
      {{x: cx + hx, y: cy - hy, z: cz + hz}},
      {{x: cx + hx, y: cy + hy, z: cz + hz}},
      {{x: cx - hx, y: cy + hy, z: cz + hz}}
    ];
    const edges = [
      [0,1],[1,2],[2,3],[3,0],
      [4,5],[5,6],[6,7],[7,4],
      [0,4],[1,5],[2,6],[3,7]
    ];
    edges.forEach(function(e) {{
      v.addCylinder({{
        start: corners[e[0]],
        end: corners[e[1]],
        radius: 0.14,
        color: '#3EAEDE',
        fromCap: 1,
        toCap: 1
      }});
    }});
    v.addLabel(
      'Box: ' + Number(box.size[0]).toFixed(1) + ' × ' + Number(box.size[1]).toFixed(1) + ' × ' + Number(box.size[2]).toFixed(1) + ' Å',
      {{
        position: {{x: cx - hx, y: cy + hy + 1.0, z: cz + hz}},
        fontSize: 11,
        fontColor: '#E0F2FE',
        backgroundColor: '#0F2936',
        backgroundOpacity: 0.88,
        borderColor: '#3EAEDE',
        borderThickness: 1
      }}
    );
  }}

  function renderScene() {{
    try {{
    const v = ensureViewer();
    if (!v) return;
    v.clear();
    v.setBackgroundColor(bgHex());
    const p = state.payload;
    if (!p) {{
      document.getElementById('overlay').textContent = 'Select a structure or pose to view in 3D';
      v.render();
      return;
    }}
    const mode = (p.mode || 'results').toLowerCase();
    document.getElementById('overlay').textContent = p.title || '';

    let recModel = null;
    let poseModel = null;
    let refModel = null;

    if (mode !== 'ligand' && p.receptor && p.receptor.data) {{
      recModel = v.addModel(p.receptor.data, p.receptor.fmt || 'pdb');
      if (state.cartoon) {{
        recModel.setStyle({{}}, {{cartoon: {{style: 'oval', thickness: 0.36, color: state.dark ? '#6E8898' : '#7B92A3', opacity: 0.84}}}});
      }} else {{
        recModel.setStyle({{}}, {{line: {{color: state.dark ? '#475569' : '#CBD5E1', opacity: 0.6}}}});
      }}
      if (mode === 'receptor') {{
        v.addStyle({{model: recModel.getID(), hetflag: true}}, {{stick: {{radius: 0.16, colorscheme: 'default'}}}});
      }}
      if (state.surface) {{
        v.addSurface($3Dmol.SurfaceType.VDW, {{opacity: 0.25, color: state.dark ? '#334155' : '#D5E0E8'}}, {{model: recModel.getID()}});
      }}
    }}

    if (mode !== 'receptor' && p.pose && p.pose.data) {{
      poseModel = v.addModel(p.pose.data, p.pose.fmt || 'sdf');
      poseModel.setStyle({{}}, {{
        stick: {{radius: 0.24, colorscheme: mode === 'ligand' ? 'Jmol' : 'cyanCarbon'}},
        sphere: {{scale: 0.22, colorscheme: mode === 'ligand' ? 'Jmol' : 'cyanCarbon'}}
      }});
    }}

    if (mode === 'pocket') {{
      if (p.pocket && p.pocket.center) {{
        const pc = p.pocket.center;
        const rad = Number(p.pocket.radius || 6.0);
        v.addSphere({{
          center: {{x: pc[0], y: pc[1], z: pc[2]}},
          radius: rad,
          color: '#26B8A8',
          opacity: 0.22
        }});
      }}
      if (state.showBox && p.box && p.box.center && p.box.size) {{
        drawSearchBox(v, p.box);
      }}
      if (recModel) {{
        // Always show non-water co-crystallized HETATM ligands inside the receptor
        v.addStyle(
          {{model: recModel.getID(), hetflag: true, predicate: function(a) {{ return a.resn !== 'HOH' && a.resn !== 'WAT'; }}}},
          {{stick: {{radius: 0.20, colorscheme: 'orangeCarbon'}}}}
        );
        if (p.box && p.box.center && p.box.size) {{
          const bc = p.box.center;
          const hx = p.box.size[0] * 0.5, hy = p.box.size[1] * 0.5, hz = p.box.size[2] * 0.5;
          v.addStyle(
            {{model: recModel.getID(), hetflag: false, predicate: function(a) {{
              return Math.abs(a.x - bc[0]) <= hx && Math.abs(a.y - bc[1]) <= hy && Math.abs(a.z - bc[2]) <= hz;
            }}}},
            {{stick: {{radius: 0.11, colorscheme: 'grayCarbon'}}}}
          );
        }}
      }}
    }}

    if (mode === 'results' && recModel && state.pocketSticks && poseModel) {{
      v.addStyle(
        {{model: recModel.getID(), within: {{distance: 5.0, sel: {{model: poseModel.getID()}}}}}},
        {{stick: {{radius: 0.11, colorscheme: 'grayCarbon'}}}}
      );
    }}

    if (mode === 'results' && recModel && poseModel && state.showPlip3D && p.interactions && p.interactions.length) {{
      const poseAtoms = poseModel.selectedAtoms({{}});
      p.interactions.forEach(function(inter) {{
        const resiInt = parseInt(inter.resi, 10);
        if (isNaN(resiInt)) return;
        const resSel = inter.chain
          ? {{model: recModel.getID(), chain: inter.chain, resi: resiInt}}
          : {{model: recModel.getID(), resi: resiInt}};
        const resAtoms = recModel.selectedAtoms(resSel);
        if (!resAtoms || !resAtoms.length) return;
        const col = inter.color || '#26B8A8';
        v.addStyle(resSel, {{stick: {{radius: 0.18, colorscheme: 'grayCarbon'}}}});
        const pair = nearestAtomPair(resAtoms, poseAtoms);
        if (pair) {{
          v.addCylinder({{
            start: pair.start,
            end: pair.end,
            radius: 0.08,
            dashed: true,
            dashLength: 0.28,
            gapLength: 0.18,
            color: col
          }});
        }}
        const lblText = inter.label || ((inter.resn || '') + inter.resi + (inter.distance ? ' ' + Number(inter.distance).toFixed(1) + ' Å' : ''));
        v.addLabel(lblText, {{
          position: atomCentroid(resAtoms),
          fontSize: 10,
          fontColor: '#E2E8F0',
          backgroundColor: '#152826',
          backgroundOpacity: 0.85,
          borderColor: col,
          borderThickness: 1
        }});
      }});
    }}

    if (state.showRef && p.ref && p.ref.data && mode !== 'ligand') {{
      refModel = v.addModel(p.ref.data, p.ref.fmt || 'pdb');
      if (mode === 'pocket') {{
        refModel.setStyle({{}}, {{
          stick: {{radius: 0.22, colorscheme: 'orangeCarbon'}},
          sphere: {{scale: 0.20, colorscheme: 'orangeCarbon'}}
        }});
      }} else {{
        refModel.setStyle({{}}, {{stick: {{radius: 0.18, colorscheme: 'greenCarbon', opacity: 0.80}}}});
      }}
    }}

    if (mode === 'results' && state.showConsensus && p.consensus && p.consensus.length) {{
      const colors = ['magentaCarbon', 'yellowCarbon', 'orangeCarbon', 'blueCarbon'];
      p.consensus.forEach(function(item, idx) {{
        if (item && item.data) {{
          const m = v.addModel(item.data, item.fmt || 'sdf');
          m.setStyle({{}}, {{stick: {{radius: 0.15, colorscheme: colors[idx % colors.length], opacity: 0.78}}}});
        }}
      }});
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
    }} else if (mode === 'pocket' && refModel) {{
      v.zoomTo({{model: refModel.getID()}});
      v.zoom(0.65);
    }} else if (mode === 'pocket' && recModel && p.box && p.box.center && p.box.size) {{
      const bc = p.box.center;
      const hx = p.box.size[0] * 0.5, hy = p.box.size[1] * 0.5, hz = p.box.size[2] * 0.5;
      const boxPred = function(a) {{
        return Math.abs(a.x - bc[0]) <= hx && Math.abs(a.y - bc[1]) <= hy && Math.abs(a.z - bc[2]) <= hz;
      }};
      const boxSel = {{model: recModel.getID(), predicate: boxPred}};
      const nearAtoms = recModel.selectedAtoms({{predicate: boxPred}});
      if (nearAtoms && nearAtoms.length) {{
        v.zoomTo(boxSel);
      }} else {{
        v.zoomTo({{model: recModel.getID()}});
      }}
    }} else if (poseModel) {{
      v.zoomTo({{model: poseModel.getID()}});
    }} else if (recModel) {{
      v.zoomTo({{model: recModel.getID()}});
    }}

    v.render();
    }} catch (err) {{
      const ov = document.getElementById('overlay');
      if (ov) ov.textContent = '3Dmol render error: ' + err;
    }}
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
    document.body.style.background = bgHex();
    document.body.style.color = state.dark ? '#E2E8F0' : '#181C1E';
    const ov = document.getElementById('overlay');
    if (ov) {{
      ov.style.background = state.dark ? 'rgba(15, 20, 25, 0.72)' : 'rgba(255, 255, 255, 0.80)';
      ov.style.borderColor = state.dark ? 'rgba(45, 51, 57, 0.85)' : 'rgba(201, 207, 214, 0.90)';
    }}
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

  function bootScene() {{
    renderScene();
    requestAnimationFrame(function() {{
      if (viewer) {{ viewer.resize(); viewer.render(); }}
    }});
  }}
  if (document.readyState === 'loading') {{
    document.addEventListener('DOMContentLoaded', bootScene);
  }} else {{
    bootScene();
  }}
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
