"""Standalone HTML/JS builder and loopback server for CarbonDock's 3Dmol.js viewer.

Includes two-layer Brave/Chromium WebGL resilience:
1. Bypasses 3Dmol.js v3.0.0's OffscreenCanvas-only WebGL2 path (which crashes with
   ``Cannot read properties of null (reading 'clearDepth')`` when Brave Shields or
   GPU drivers block OffscreenCanvas WebGL2) and retries ``getContext`` with relaxed
   attributes (``antialias: false, failIfMajorPerformanceCaveat: false``) plus WebGL1.
2. When WebGL is completely disabled in the browser, renders an interactive pure
   HTML5 Canvas2D 3D perspective fallback (orbit, zoom, reset, PDB/SDF parsing,
   box wireframe, and PLIP interaction lines) with a dismissible Brave troubleshooting tip.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any
from urllib.parse import urlparse

from carbondock.gui.viewers.viewer_3d_fallback import CANVAS2D_FALLBACK_JS, COMPACT_FALLBACK_JS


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
    return Path(__file__).resolve().parents[2] / "data" / "3Dmol-min.js"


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


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>CarbonDock 3Dmol.js Viewer</title>
<style>
  html, body { margin: 0; padding: 0; width: 100vw; height: 100vh; overflow: hidden; background: __BG__; color: __FG__; font-family: system-ui, -apple-system, sans-serif; }
  #viewport { position: relative; width: 100vw; height: 100vh; }
  #overlay {
    position: absolute; top: 8px; left: 8px; z-index: 10;
    font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 5px;
    background: __OV_BG__;
    border: 1px solid __OV_BD__;
    pointer-events: none; max-width: calc(100% - 24px); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  #webgl-notice {
    display: none; position: absolute; top: 8px; right: 8px; z-index: 20;
    max-width: 420px; font-size: 11px; line-height: 1.35; padding: 7px 10px;
    border-radius: 6px; background: rgba(251, 191, 36, 0.16); color: __FG__;
    border: 1px solid rgba(217, 119, 6, 0.55); backdrop-filter: blur(4px);
  }
  #webgl-notice.visible { display: flex; align-items: flex-start; gap: 8px; }
  #webgl-notice button {
    border: none; background: transparent; color: inherit; cursor: pointer;
    font-weight: 700; font-size: 13px; line-height: 1; padding: 0 2px; opacity: 0.8;
  }
  #webgl-notice button:hover { opacity: 1; }
  #cd-fallback-canvas { width: 100%; height: 100%; display: block; cursor: grab; }
  #cd-fallback-canvas:active { cursor: grabbing; }
</style>
__SCRIPT_TAG__
</head>
<body>
<div id="overlay"></div>
<div id="webgl-notice" role="status">
  <span id="webgl-notice-text"></span>
  <button id="webgl-notice-close" type="button" title="Dismiss notice">&times;</button>
</div>
<div id="viewport"></div>
<script>
(function() {
  let viewer = null;
  let resizeRaf = null;
  let webglFailed = false;
  let fallback = null;
  let state = {
    cartoon: true,
    surface: false,
    pocketSticks: true,
    showRef: true,
    showConsensus: true,
    showBox: true,
    showPlip3D: true,
    dark: __DARK_BOOL__,
    payload: __INIT_JSON__,
    highlightRes: null
  };

  function bgHex() {
    return state.dark ? '#0F1419' : '#F4F7FA';
  }

  function fgHex() {
    return state.dark ? '#E2E8F0' : '#181C1E';
  }

  function showNotice(msg) {
    const box = document.getElementById('webgl-notice');
    const txt = document.getElementById('webgl-notice-text');
    if (txt) txt.textContent = msg;
    if (box) box.classList.add('visible');
  }

  const noticeClose = document.getElementById('webgl-notice-close');
  if (noticeClose) {
    noticeClose.addEventListener('click', function() {
      const box = document.getElementById('webgl-notice');
      if (box) box.classList.remove('visible');
    });
  }

  function braveFallbackMsg(reason) {
    const prefix = reason ? (reason + ' — ') : '';
    return prefix + 'WebGL unavailable in this browser — using interactive Canvas 3D fallback. In Brave: lower Shields (Fingerprinting) for 127.0.0.1 or enable Graphics Acceleration in brave://settings/system.';
  }

  function releaseProbeContext(gl) {
    if (!gl) return;
    try {
      const ext = gl.getExtension && gl.getExtension('WEBGL_lose_context');
      if (ext && ext.loseContext) ext.loseContext();
    } catch (_e) {}
  }

  function probeWebGL() {
    const types = ['webgl2', 'webgl', 'experimental-webgl'];
    const attrSets = [
      { alpha: true, depth: true, antialias: true },
      { alpha: true, depth: true, antialias: false, failIfMajorPerformanceCaveat: false }
    ];
    for (let i = 0; i < types.length; i++) {
      for (let j = 0; j < attrSets.length; j++) {
        let gl = null;
        try {
          const c = document.createElement('canvas');
          c.width = 16;
          c.height = 16;
          gl = c.getContext(types[i], attrSets[j]);
          if (gl && typeof gl.clearDepth === 'function') {
            releaseProbeContext(gl);
            return { ok: true, type: types[i], antialias: !!attrSets[j].antialias };
          }
        } catch (_e) {
          gl = null;
        }
        releaseProbeContext(gl);
      }
    }
    return { ok: false, type: null, antialias: false };
  }

  function create3DmolViewerSafe(container) {
    const probe = probeWebGL();
    if (!probe.ok) {
      return { viewer: null, reason: 'WebGL context blocked' };
    }
    const origOffscreen = window.OffscreenCanvas;
    const proto = window.HTMLCanvasElement && window.HTMLCanvasElement.prototype;
    const origGetContext = proto ? proto.getContext : null;
    const hadOwnOffscreen = Object.prototype.hasOwnProperty.call(window, 'OffscreenCanvas');
    let created = null;
    let errMsg = '';
    try {
      // Bypass 3Dmol.js v3.0.0's OffscreenCanvas-only webgl2 branch, which returns null
      // and crashes in setDefaultGLState() -> clearDepth() under Brave Shields / WebGL1-only GPUs.
      try {
        window.OffscreenCanvas = undefined;
      } catch (_e) {
        try {
          Object.defineProperty(window, 'OffscreenCanvas', { value: undefined, configurable: true, writable: true });
        } catch (_e2) {}
      }
      if (proto && origGetContext) {
        proto.getContext = function(type, attrs) {
          const norm = String(type || '').toLowerCase();
          if (norm !== 'webgl2' && norm !== 'webgl' && norm !== 'experimental-webgl') {
            return origGetContext.call(this, type, attrs);
          }
          const base = Object.assign({ alpha: true, depth: true }, attrs || {});
          const relaxed = Object.assign({}, base, { antialias: false, failIfMajorPerformanceCaveat: false });
          const order = norm === 'webgl2'
            ? ['webgl2', 'webgl', 'experimental-webgl']
            : [norm, 'webgl', 'experimental-webgl'];
          const seen = {};
          for (let i = 0; i < order.length; i++) {
            const t = order[i];
            if (seen[t]) continue;
            seen[t] = true;
            let ctx = origGetContext.call(this, t, base);
            if (ctx && typeof ctx.clearDepth === 'function') return ctx;
            ctx = origGetContext.call(this, t, relaxed);
            if (ctx && typeof ctx.clearDepth === 'function') return ctx;
          }
          return null;
        };
      }
      created = $3Dmol.createViewer(container, {
        backgroundColor: bgHex(),
        antialias: probe.antialias,
        cartoonQuality: 10
      });
      const r = created && created.renderer;
      const gl = (r && typeof r.getContext === 'function') ? r.getContext() : null;
      const isLost = (r && typeof r.isLost === 'function') ? r.isLost() : false;
      if (!created || isLost || (r && !gl)) {
        created = null;
        errMsg = 'WebGL renderer unavailable';
      } else {
        const cvs = container.querySelector('canvas');
        if (cvs && !cvs.__cdLostHooked) {
          cvs.__cdLostHooked = true;
          cvs.addEventListener('webglcontextlost', function(ev) {
            if (ev && ev.preventDefault) ev.preventDefault();
            showNotice('WebGL context lost — reload page or click Reset. In Brave, check Shields / Graphics Acceleration.');
          }, false);
        }
      }
    } catch (err) {
      created = null;
      errMsg = String(err && err.message ? err.message : err);
    } finally {
      if (proto && origGetContext) {
        proto.getContext = origGetContext;
      }
      try {
        if (hadOwnOffscreen) {
          window.OffscreenCanvas = origOffscreen;
        } else if (origOffscreen !== undefined) {
          window.OffscreenCanvas = origOffscreen;
        }
      } catch (_e) {}
    }
    return { viewer: created, reason: errMsg };
  }

__FALLBACK_JS__
  function ensureFallback(reason) {
    webglFailed = true;
    if (!fallback) {
      fallback = createCanvasFallback(document.getElementById('viewport'));
      showNotice(braveFallbackMsg(reason));
    }
    return fallback;
  }

  function ensureViewer() {
    if (webglFailed) return null;
    if (!window.$3Dmol) {
      document.getElementById('overlay').textContent = '3Dmol.js failed to load from local bundle.';
      return null;
    }
    if (!viewer) {
      const vp = document.getElementById('viewport');
      const res = create3DmolViewerSafe(vp);
      if (!res.viewer) {
        ensureFallback(res.reason);
        return null;
      }
      viewer = res.viewer;
      if (window.ResizeObserver) {
        const ro = new ResizeObserver(function() {
          if (resizeRaf) cancelAnimationFrame(resizeRaf);
          resizeRaf = requestAnimationFrame(function() {
            if (viewer) { viewer.resize(); viewer.render(); }
            else if (fallback) { fallback.render(); }
          });
        });
        ro.observe(vp);
      }
    }
    return viewer;
  }

  function atomCentroid(atoms) {
    if (!atoms || !atoms.length) return null;
    let sx = 0, sy = 0, sz = 0;
    for (let i = 0; i < atoms.length; i++) {
      sx += atoms[i].x; sy += atoms[i].y; sz += atoms[i].z;
    }
    return { x: sx / atoms.length, y: sy / atoms.length, z: sz / atoms.length };
  }

  function nearestAtomPair(resAtoms, poseAtoms) {
    if (!resAtoms || !resAtoms.length || !poseAtoms || !poseAtoms.length) return null;
    let best = null, bestD2 = Infinity;
    for (let i = 0; i < resAtoms.length; i++) {
      const a = resAtoms[i];
      if (a.elem === 'H') continue;
      for (let j = 0; j < poseAtoms.length; j++) {
        const b = poseAtoms[j];
        if (b.elem === 'H') continue;
        const dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
        const d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < bestD2) {
          bestD2 = d2;
          best = { start: {x: a.x, y: a.y, z: a.z}, end: {x: b.x, y: b.y, z: b.z} };
        }
      }
    }
    return best;
  }

  function drawSearchBox(v, box) {
    if (!box || !box.center || !box.size) return;
    const cx = box.center[0], cy = box.center[1], cz = box.center[2];
    const hx = box.size[0] * 0.5, hy = box.size[1] * 0.5, hz = box.size[2] * 0.5;
    const corners = [
      {x: cx - hx, y: cy - hy, z: cz - hz},
      {x: cx + hx, y: cy - hy, z: cz - hz},
      {x: cx + hx, y: cy + hy, z: cz - hz},
      {x: cx - hx, y: cy + hy, z: cz - hz},
      {x: cx - hx, y: cy - hy, z: cz + hz},
      {x: cx + hx, y: cy - hy, z: cz + hz},
      {x: cx + hx, y: cy + hy, z: cz + hz},
      {x: cx - hx, y: cy + hy, z: cz + hz}
    ];
    const edges = [
      [0,1],[1,2],[2,3],[3,0],
      [4,5],[5,6],[6,7],[7,4],
      [0,4],[1,5],[2,6],[3,7]
    ];
    edges.forEach(function(e) {
      v.addCylinder({
        start: corners[e[0]],
        end: corners[e[1]],
        radius: 0.14,
        color: '#3EAEDE',
        fromCap: 1,
        toCap: 1
      });
    });
    v.addLabel(
      'Box: ' + Number(box.size[0]).toFixed(1) + ' × ' + Number(box.size[1]).toFixed(1) + ' × ' + Number(box.size[2]).toFixed(1) + ' Å',
      {
        position: {x: cx - hx, y: cy + hy + 1.0, z: cz + hz},
        fontSize: 11,
        fontColor: '#E0F2FE',
        backgroundColor: '#0F2936',
        backgroundOpacity: 0.88,
        borderColor: '#3EAEDE',
        borderThickness: 1
      }
    );
  }

  function renderScene() {
    try {
      const v = ensureViewer();
      if (!v) {
        if (fallback) fallback.render();
        return;
      }
      v.clear();
      v.setBackgroundColor(bgHex());
      const p = state.payload;
      if (!p) {
        document.getElementById('overlay').textContent = 'Select a structure or pose to view in 3D';
        v.render();
        return;
      }
      const mode = (p.mode || 'results').toLowerCase();
      document.getElementById('overlay').textContent = p.title || '';

      let recModel = null;
      let poseModel = null;
      let refModel = null;

      if (mode !== 'ligand' && p.receptor && p.receptor.data) {
        recModel = v.addModel(p.receptor.data, p.receptor.fmt || 'pdb');
        if (state.cartoon) {
          recModel.setStyle({}, {cartoon: {style: 'oval', thickness: 0.36, color: state.dark ? '#6E8898' : '#7B92A3', opacity: 0.84}});
        } else {
          recModel.setStyle({}, {line: {color: state.dark ? '#475569' : '#CBD5E1', opacity: 0.6}});
        }
        if (mode === 'receptor') {
          v.addStyle({model: recModel.getID(), hetflag: true}, {stick: {radius: 0.16, colorscheme: 'default'}});
        }
        if (state.surface) {
          v.addSurface($3Dmol.SurfaceType.VDW, {opacity: 0.25, color: state.dark ? '#334155' : '#D5E0E8'}, {model: recModel.getID()});
        }
      }

      if (mode !== 'receptor' && p.pose && p.pose.data) {
        poseModel = v.addModel(p.pose.data, p.pose.fmt || 'sdf');
        poseModel.setStyle({}, {
          stick: {radius: 0.24, colorscheme: mode === 'ligand' ? 'Jmol' : 'cyanCarbon'},
          sphere: {scale: 0.22, colorscheme: mode === 'ligand' ? 'Jmol' : 'cyanCarbon'}
        });
      }

      if (mode === 'pocket') {
        if (p.pocket && p.pocket.center) {
          const pc = p.pocket.center;
          const rad = Number(p.pocket.radius || 6.0);
          v.addSphere({
            center: {x: pc[0], y: pc[1], z: pc[2]},
            radius: rad,
            color: '#26B8A8',
            opacity: 0.22
          });
        }
        if (state.showBox && p.box && p.box.center && p.box.size) {
          drawSearchBox(v, p.box);
        }
        if (recModel) {
          v.addStyle(
            {model: recModel.getID(), hetflag: true, predicate: function(a) { return a.resn !== 'HOH' && a.resn !== 'WAT'; }},
            {stick: {radius: 0.20, colorscheme: 'orangeCarbon'}}
          );
          if (p.box && p.box.center && p.box.size) {
            const bc = p.box.center;
            const hx = p.box.size[0] * 0.5, hy = p.box.size[1] * 0.5, hz = p.box.size[2] * 0.5;
            v.addStyle(
              {model: recModel.getID(), hetflag: false, predicate: function(a) {
                return Math.abs(a.x - bc[0]) <= hx && Math.abs(a.y - bc[1]) <= hy && Math.abs(a.z - bc[2]) <= hz;
              }},
              {stick: {radius: 0.11, colorscheme: 'grayCarbon'}}
            );
          }
        }
      }

      if (mode === 'results' && recModel && state.pocketSticks && poseModel) {
        v.addStyle(
          {model: recModel.getID(), within: {distance: 5.0, sel: {model: poseModel.getID()}}},
          {stick: {radius: 0.11, colorscheme: 'grayCarbon'}}
        );
      }

      if (mode === 'results' && recModel && poseModel && state.showPlip3D && p.interactions && p.interactions.length) {
        const poseAtoms = poseModel.selectedAtoms({}), resGroups = {}, gL = [];
        p.interactions.forEach(function(it) {
          const ri = parseInt(it.resi, 10); if (isNaN(ri)) return;
          const rk = (it.chain || '') + ':' + ri;
          const rs = it.chain ? {model: recModel.getID(), chain: it.chain, resi: ri} : {model: recModel.getID(), resi: ri};
          const ra = recModel.selectedAtoms(rs); if (!ra || !ra.length) return;
          const col = it.color || '#26B8A8';
          v.addStyle(rs, {stick: {radius: 0.18, colorscheme: 'grayCarbon'}});
          const pr = nearestAtomPair(ra, poseAtoms);
          if (pr) v.addCylinder({start: pr.start, end: pr.end, radius: 0.08, dashed: true, dashLength: 0.28, gapLength: 0.18, color: col});
          const dv = (it.distance != null && it.distance !== '') ? Number(it.distance) : null;
          if (!resGroups[rk]) {
            const orig = atomCentroid(ra); if (!orig) return;
            resGroups[rk] = {o: orig, p: {x: orig.x, y: orig.y, z: orig.z}, r: (it.resn || '') + ri, c: col, d: dv, n: 1};
            gL.push(resGroups[rk]);
          } else {
            const g = resGroups[rk]; g.n++;
            if (dv !== null && (g.d === null || dv < g.d)) { g.d = dv; g.c = col; }
          }
        });
        if (gL.length) {
          let ctr = atomCentroid(poseAtoms);
          if (!ctr) {
            ctr = {x: 0, y: 0, z: 0};
            gL.forEach(function(g) { ctr.x += g.o.x; ctr.y += g.o.y; ctr.z += g.o.z; });
            ctr.x /= gL.length; ctr.y /= gL.length; ctr.z /= gL.length;
          }
          gL.forEach(function(g, i) {
            let vx = g.o.x - ctr.x, vy = g.o.y - ctr.y, vz = g.o.z - ctr.z, l = Math.hypot(vx, vy, vz);
            if (l < 0.01) { const t = i * 2.4; vx = Math.cos(t); vy = Math.sin(t); vz = ((i % 3) - 1) * 0.5; l = Math.hypot(vx, vy, vz) || 1; }
            g.p = {x: g.o.x + vx / l * 2.8, y: g.o.y + vy / l * 2.8, z: g.o.z + vz / l * 2.8};
          });
          const minSep = 4.2, minC = 3.4, maxO = 7.5;
          for (let k = 0; k < 35; k++) {
            for (let i = 0; i < gL.length; i++) {
              const a = gL[i];
              for (let j = i + 1; j < gL.length; j++) {
                const b = gL[j];
                let dx = b.p.x - a.p.x, dy = b.p.y - a.p.y, dz = b.p.z - a.p.z, d = Math.hypot(dx, dy, dz);
                if (d < minSep) {
                  if (d < 0.01) { dx = 1; dy = 0.2 * (j - i); dz = 0.1; d = Math.hypot(dx, dy, dz); }
                  const q = (minSep - d) * 0.5 / d;
                  a.p.x -= dx * q; a.p.y -= dy * q; a.p.z -= dz * q; b.p.x += dx * q; b.p.y += dy * q; b.p.z += dz * q;
                }
              }
              let cx = a.p.x - ctr.x, cy = a.p.y - ctr.y, cz = a.p.z - ctr.z, cd = Math.hypot(cx, cy, cz);
              if (cd > 0.01 && cd < minC) { const s = minC / cd; a.p.x = ctr.x + cx * s; a.p.y = ctr.y + cy * s; a.p.z = ctr.z + cz * s; }
              let ox = a.p.x - a.o.x, oy = a.p.y - a.o.y, oz = a.p.z - a.o.z, od = Math.hypot(ox, oy, oz);
              if (od > maxO) { const s = maxO / od; a.p.x = a.o.x + ox * s; a.p.y = a.o.y + oy * s; a.p.z = a.o.z + oz * s; }
            }
          }
          gL.forEach(function(g) {
            if (Math.hypot(g.p.x - g.o.x, g.p.y - g.o.y, g.p.z - g.o.z) > 1.2)
              v.addCylinder({start: g.o, end: g.p, radius: 0.035, opacity: 0.55, color: g.c});
            const lbl = g.r + (g.d !== null && !isNaN(g.d) ? ' ' + g.d.toFixed(1) + ' Å' : '') + (g.n > 1 ? ' (×' + g.n + ')' : '');
            v.addLabel(lbl, {position: g.p, fontSize: 10, inFront: true, fontColor: '#E2E8F0', backgroundColor: '#152826', backgroundOpacity: 0.88, borderColor: g.c, borderThickness: 1});
          });
        }
      }

      if (state.showRef && p.ref && p.ref.data && mode !== 'ligand') {
        refModel = v.addModel(p.ref.data, p.ref.fmt || 'pdb');
        if (mode === 'pocket') {
          refModel.setStyle({}, {
            stick: {radius: 0.22, colorscheme: 'orangeCarbon'},
            sphere: {scale: 0.20, colorscheme: 'orangeCarbon'}
          });
        } else {
          refModel.setStyle({}, {stick: {radius: 0.18, colorscheme: 'greenCarbon', opacity: 0.80}});
        }
      }

      if (mode === 'results' && state.showConsensus && p.consensus && p.consensus.length) {
        const colors = ['magentaCarbon', 'yellowCarbon', 'orangeCarbon', 'blueCarbon'];
        p.consensus.forEach(function(item, idx) {
          if (item && item.data) {
            const m = v.addModel(item.data, item.fmt || 'sdf');
            m.setStyle({}, {stick: {radius: 0.15, colorscheme: colors[idx % colors.length], opacity: 0.78}});
          }
        });
      }

      if (recModel && state.highlightRes) {
        const h = state.highlightRes;
        const resiInt = parseInt(h.resi, 10);
        if (!isNaN(resiInt)) {
          const hSel = h.chain
            ? {model: recModel.getID(), chain: h.chain, resi: resiInt}
            : {model: recModel.getID(), resi: resiInt};
          v.addStyle(hSel, {stick: {radius: 0.24, color: '#F59E0B'}});
          v.addLabel(
            h.label || (h.resn + h.resi),
            {
              fontSize: 12,
              fontColor: state.dark ? '#FDE68A' : '#92400E',
              backgroundColor: state.dark ? '#181E24' : '#FEF3C7',
              backgroundOpacity: 0.85
            },
            hSel
          );
          v.zoomTo(hSel, 400);
        }
      } else if (mode === 'pocket' && refModel) {
        v.zoomTo({model: refModel.getID()});
        v.zoom(0.65);
      } else if (mode === 'pocket' && recModel && p.box && p.box.center && p.box.size) {
        const bc = p.box.center;
        const hx = p.box.size[0] * 0.5, hy = p.box.size[1] * 0.5, hz = p.box.size[2] * 0.5;
        const boxPred = function(a) {
          return Math.abs(a.x - bc[0]) <= hx && Math.abs(a.y - bc[1]) <= hy && Math.abs(a.z - bc[2]) <= hz;
        };
        const boxSel = {model: recModel.getID(), predicate: boxPred};
        const nearAtoms = recModel.selectedAtoms({predicate: boxPred});
        if (nearAtoms && nearAtoms.length) {
          v.zoomTo(boxSel);
        } else {
          v.zoomTo({model: recModel.getID()});
        }
      } else if (poseModel) {
        v.zoomTo({model: poseModel.getID()});
      } else if (recModel) {
        v.zoomTo({model: recModel.getID()});
      }

      v.render();
    } catch (err) {
      const msg = String(err && err.message ? err.message : err);
      if (msg.indexOf('clearDepth') !== -1 || msg.indexOf('WebGL') !== -1 || !viewer) {
        viewer = null;
        ensureFallback(msg).render();
        return;
      }
      const ov = document.getElementById('overlay');
      if (ov) ov.textContent = '3Dmol render error: ' + err;
    }
  }

  window.cdLoadScene = function(payload) {
    state.payload = payload;
    state.highlightRes = null;
    renderScene();
  };

  window.cdHighlightInteraction = function(resInfo) {
    state.highlightRes = resInfo || null;
    renderScene();
  };

  window.cdSetStyle = function(opts) {
    if (opts) {
      Object.keys(opts).forEach(function(k) { state[k] = opts[k]; });
    }
    renderScene();
  };

  window.cdSetTheme = function(isDark) {
    state.dark = !!isDark;
    document.body.style.background = bgHex();
    document.body.style.color = fgHex();
    const ov = document.getElementById('overlay');
    if (ov) {
      ov.style.background = state.dark ? 'rgba(15, 20, 25, 0.72)' : 'rgba(255, 255, 255, 0.80)';
      ov.style.borderColor = state.dark ? 'rgba(45, 51, 57, 0.85)' : 'rgba(201, 207, 214, 0.90)';
    }
    renderScene();
  };

  window.cdResetView = function() {
    state.highlightRes = null;
    if (fallback) { fallback.reset(); return; }
    renderScene();
  };

  window.cdPngDataUrl = function() {
    if (fallback && fallback.canvas) return fallback.canvas.toDataURL('image/png');
    const v = ensureViewer();
    return v ? v.pngURI() : '';
  };

  window.addEventListener('resize', function() {
    if (viewer) {
      viewer.resize();
      viewer.render();
    } else if (fallback) {
      fallback.render();
    }
  });

  function bootScene() {
    renderScene();
    requestAnimationFrame(function() {
      if (viewer) { viewer.resize(); viewer.render(); }
      else if (fallback) { fallback.render(); }
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bootScene);
  } else {
    bootScene();
  }
})();
</script>
</body>
</html>
"""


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
    ov_bg = "rgba(15, 20, 25, 0.72)" if dark else "rgba(255, 255, 255, 0.80)"
    ov_bd = "rgba(45, 51, 57, 0.85)" if dark else "rgba(201, 207, 214, 0.90)"
    init_json = (
        json.dumps(initial_payload).replace("</", "<\\/")
        if initial_payload is not None
        else "null"
    )
    html = (
        _HTML_TEMPLATE
        .replace("__BG__", bg)
        .replace("__FG__", fg)
        .replace("__OV_BG__", ov_bg)
        .replace("__OV_BD__", ov_bd)
        .replace("__SCRIPT_TAG__", script_tag)
        .replace("__DARK_BOOL__", "true" if dark else "false")
        .replace("__FALLBACK_JS__", CANVAS2D_FALLBACK_JS if inline_js else COMPACT_FALLBACK_JS)
        .replace("__INIT_JSON__", init_json)
    )
    if not inline_js:
        # Keep embedded QWebEngineView HTML compact (<20 KB) while preserving line breaks for inline comments.
        html = (
            "\n".join(
                s for line in html.splitlines() if (s := line.strip()) and not s.startswith("//")
            )
            + "\n"
        )
    return html
