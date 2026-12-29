"""Zero-WebGL HTML5 Canvas2D 3D fallback renderer for standalone browser 3Dmol exports."""

from __future__ import annotations

COMPACT_FALLBACK_JS = r"""  function createCanvasFallback(container) {
    container.innerHTML = '';
    const msg = document.createElement('div');
    msg.style.cssText = 'display:flex;align-items:center;justify-content:center;height:100%;padding:24px;text-align:center;font-size:12px;opacity:0.85;';
    msg.textContent = 'WebGL unavailable in this viewport. Click Open 3D in Browser for the interactive fallback or launch PyMOL.';
    container.appendChild(msg);
    return { canvas: null, render: function() {}, reset: function() {} };
  }
"""

CANVAS2D_FALLBACK_JS = r"""  // ---- Pure HTML5 Canvas2D 3D Fallback Renderer (Zero-WebGL) ----
  const ELEM_COLORS = {
    C: '#94A3B8', N: '#3B82F6', O: '#EF4444', S: '#EAB308',
    P: '#F97316', F: '#22C55E', CL: '#16A34A', BR: '#A16207', I: '#7C3AED', H: '#CBD5E1'
  };

  function parsePDB(text) {
    const ca = [];
    const het = [];
    const lines = String(text || '').split(/\r?\n/);
    for (let i = 0; i < lines.length; i++) {
      const ln = lines[i];
      const rec = ln.slice(0, 6).trim();
      if (rec !== 'ATOM' && rec !== 'HETATM') continue;
      const x = parseFloat(ln.slice(30, 38));
      const y = parseFloat(ln.slice(38, 46));
      const z = parseFloat(ln.slice(46, 54));
      if (isNaN(x) || isNaN(y) || isNaN(z)) continue;
      const name = ln.slice(12, 16).trim();
      const resn = ln.slice(17, 20).trim();
      const chain = ln.slice(21, 22).trim() || 'A';
      const resi = parseInt(ln.slice(22, 26).trim(), 10);
      const elem = (ln.slice(76, 78).trim() || name.replace(/[0-9]/g, '').slice(0, 1) || 'C').toUpperCase();
      if (elem === 'H') continue;
      if (rec === 'ATOM' && name === 'CA') {
        ca.push({ x: x, y: y, z: z, chain: chain, resn: resn, resi: resi });
      } else if (rec === 'HETATM' && resn !== 'HOH' && resn !== 'WAT') {
        het.push({ x: x, y: y, z: z, elem: elem, resn: resn, chain: chain, resi: resi });
      }
    }
    return { ca: ca, het: het };
  }

  function parseSDF(text) {
    const atoms = [];
    const bonds = [];
    const lines = String(text || '').split(/\r?\n/);
    if (lines.length < 4) return { atoms: atoms, bonds: bonds };
    const counts = lines[3];
    const nAtoms = parseInt(counts.slice(0, 3).trim(), 10);
    const nBonds = parseInt(counts.slice(3, 6).trim(), 10);
    if (isNaN(nAtoms) || nAtoms <= 0) return { atoms: atoms, bonds: bonds };
    const start = 4;
    for (let i = 0; i < nAtoms && start + i < lines.length; i++) {
      const ln = lines[start + i];
      const x = parseFloat(ln.slice(0, 10));
      const y = parseFloat(ln.slice(10, 20));
      const z = parseFloat(ln.slice(20, 30));
      const elem = (ln.slice(31, 34).trim() || 'C').toUpperCase();
      if (!isNaN(x) && !isNaN(y) && !isNaN(z)) {
        atoms.push({ x: x, y: y, z: z, elem: elem });
      } else {
        atoms.push(null);
      }
    }
    const bStart = start + nAtoms;
    const nb = isNaN(nBonds) ? 0 : nBonds;
    for (let i = 0; i < nb && bStart + i < lines.length; i++) {
      const ln = lines[bStart + i];
      const a1 = parseInt(ln.slice(0, 3).trim(), 10) - 1;
      const a2 = parseInt(ln.slice(3, 6).trim(), 10) - 1;
      if (!isNaN(a1) && !isNaN(a2) && atoms[a1] && atoms[a2]) {
        bonds.push([a1, a2]);
      }
    }
    return { atoms: atoms.filter(Boolean), bonds: bonds, rawAtoms: atoms };
  }

  function parseStruct(obj) {
    if (!obj || !obj.data) return null;
    const fmt = String(obj.fmt || 'pdb').toLowerCase();
    if (fmt === 'sdf' || fmt === 'sd' || fmt === 'mol') {
      return { kind: 'sdf', data: parseSDF(obj.data) };
    }
    return { kind: 'pdb', data: parsePDB(obj.data) };
  }

  function createCanvasFallback(container) {
    container.innerHTML = '';
    const canvas = document.createElement('canvas');
    canvas.id = 'cd-fallback-canvas';
    container.appendChild(canvas);
    const ctx = canvas.getContext('2d');
    const fb = {
      canvas: canvas,
      yaw: 0.45,
      pitch: 0.28,
      zoom: 1.0,
      panX: 0,
      panY: 0,
      dragging: false,
      lastX: 0,
      lastY: 0
    };

    function sizeCanvas() {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.max(100, container.clientWidth || window.innerWidth);
      const h = Math.max(100, container.clientHeight || window.innerHeight);
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { w: w, h: h };
    }

    function project(pt, center, scale, w, h) {
      const dx = pt.x - center[0];
      const dy = pt.y - center[1];
      const dz = pt.z - center[2];
      const cy = Math.cos(fb.yaw), sy = Math.sin(fb.yaw);
      const cp = Math.cos(fb.pitch), sp = Math.sin(fb.pitch);
      const rx = dx * cy - dz * sy;
      const rz1 = dx * sy + dz * cy;
      const ry = dy * cp - rz1 * sp;
      const rz = dy * sp + rz1 * cp;
      const persp = 1.0 / (1.0 + rz * 0.012);
      return {
        x: w * 0.5 + fb.panX + rx * scale * persp,
        y: h * 0.5 + fb.panY - ry * scale * persp,
        z: rz
      };
    }

    function collectCenterAndRadius(p) {
      const pts = [];
      if (p.box && p.box.center) {
        pts.push({ x: p.box.center[0], y: p.box.center[1], z: p.box.center[2] });
      }
      const addList = function(arr) {
        for (let i = 0; i < arr.length; i++) pts.push(arr[i]);
      };
      const poseS = parseStruct(p.pose);
      const refS = parseStruct(p.ref);
      const recS = parseStruct(p.receptor);
      if (poseS && poseS.kind === 'sdf') addList(poseS.data.atoms);
      else if (poseS && poseS.kind === 'pdb') addList(poseS.data.het.length ? poseS.data.het : poseS.data.ca);
      if (p.mode === 'pocket' && refS) {
        if (refS.kind === 'sdf') addList(refS.data.atoms);
        else addList(refS.data.het.length ? refS.data.het : refS.data.ca);
      }
      if (!pts.length && recS && recS.kind === 'pdb') {
        addList(recS.data.ca.length ? recS.data.ca : recS.data.het);
      }
      if (!pts.length) return { center: [0, 0, 0], radius: 12 };
      let sx = 0, sy = 0, sz = 0;
      for (let i = 0; i < pts.length; i++) { sx += pts[i].x; sy += pts[i].y; sz += pts[i].z; }
      const cx = sx / pts.length, cy = sy / pts.length, cz = sz / pts.length;
      let maxR = 4.0;
      for (let i = 0; i < pts.length; i++) {
        const d = Math.hypot(pts[i].x - cx, pts[i].y - cy, pts[i].z - cz);
        if (d > maxR) maxR = d;
      }
      if (p.box && p.box.size) {
        const br = 0.65 * Math.hypot(p.box.size[0], p.box.size[1], p.box.size[2]);
        if (br > maxR) maxR = br;
      }
      return { center: [cx, cy, cz], radius: maxR };
    }

    function drawBondsAndAtoms(parsed, center, scale, w, h, carbonCol) {
      if (!parsed) return;
      if (parsed.kind === 'sdf') {
        const raw = parsed.data.rawAtoms || [];
        ctx.lineWidth = 2.6;
        ctx.lineCap = 'round';
        for (let i = 0; i < parsed.data.bonds.length; i++) {
          const b = parsed.data.bonds[i];
          const a1 = raw[b[0]], a2 = raw[b[1]];
          if (!a1 || !a2 || a1.elem === 'H' || a2.elem === 'H') continue;
          const p1 = project(a1, center, scale, w, h);
          const p2 = project(a2, center, scale, w, h);
          ctx.strokeStyle = carbonCol;
          ctx.beginPath();
          ctx.moveTo(p1.x, p1.y);
          ctx.lineTo(p2.x, p2.y);
          ctx.stroke();
        }
        const sorted = parsed.data.atoms
          .filter(function(a) { return a.elem !== 'H'; })
          .map(function(a) { return { a: a, p: project(a, center, scale, w, h) }; })
          .sort(function(u, v) { return u.p.z - v.p.z; });
        for (let i = 0; i < sorted.length; i++) {
          const it = sorted[i];
          ctx.fillStyle = it.a.elem === 'C' ? carbonCol : (ELEM_COLORS[it.a.elem] || '#94A3B8');
          ctx.beginPath();
          ctx.arc(it.p.x, it.p.y, it.a.elem === 'C' ? 3.2 : 4.2, 0, Math.PI * 2);
          ctx.fill();
        }
      } else {
        const list = parsed.data.het.length ? parsed.data.het : parsed.data.ca;
        const sorted = list
          .map(function(a) { return { a: a, p: project(a, center, scale, w, h) }; })
          .sort(function(u, v) { return u.p.z - v.p.z; });
        for (let i = 0; i < sorted.length; i++) {
          const it = sorted[i];
          const el = it.a.elem || 'C';
          ctx.fillStyle = el === 'C' ? carbonCol : (ELEM_COLORS[el] || '#94A3B8');
          ctx.beginPath();
          ctx.arc(it.p.x, it.p.y, 3.6, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }

    fb.render = function() {
      const dim = sizeCanvas();
      const w = dim.w, h = dim.h;
      ctx.fillStyle = bgHex();
      ctx.fillRect(0, 0, w, h);
      const p = state.payload;
      const ov = document.getElementById('overlay');
      if (!p) {
        if (ov) ov.textContent = 'Select a structure or pose to view in 3D';
        return;
      }
      if (ov) ov.textContent = p.title || '';
      const info = collectCenterAndRadius(p);
      const scale = (Math.min(w, h) * 0.36 / Math.max(4, info.radius)) * fb.zoom;
      const recS = (p.mode !== 'ligand') ? parseStruct(p.receptor) : null;
      const poseS = (p.mode !== 'receptor') ? parseStruct(p.pose) : null;
      const refS = (state.showRef && p.mode !== 'ligand') ? parseStruct(p.ref) : null;

      if (recS && recS.kind === 'pdb' && recS.data.ca.length > 1) {
        ctx.lineWidth = state.cartoon ? 2.2 : 1.0;
        ctx.strokeStyle = state.dark ? 'rgba(110, 136, 152, 0.48)' : 'rgba(100, 116, 139, 0.42)';
        ctx.beginPath();
        let prev = null;
        for (let i = 0; i < recS.data.ca.length; i++) {
          const cur = recS.data.ca[i];
          const pp = project(cur, info.center, scale, w, h);
          if (!prev || prev.chain !== cur.chain || (cur.resi - prev.resi > 2)) {
            ctx.moveTo(pp.x, pp.y);
          } else {
            ctx.lineTo(pp.x, pp.y);
          }
          prev = cur;
        }
        ctx.stroke();
      }

      if (state.showBox && p.box && p.box.center && p.box.size) {
        const bc = p.box.center;
        const hx = p.box.size[0] * 0.5, hy = p.box.size[1] * 0.5, hz = p.box.size[2] * 0.5;
        const c = [
          [bc[0]-hx, bc[1]-hy, bc[2]-hz], [bc[0]+hx, bc[1]-hy, bc[2]-hz],
          [bc[0]+hx, bc[1]+hy, bc[2]-hz], [bc[0]-hx, bc[1]+hy, bc[2]-hz],
          [bc[0]-hx, bc[1]-hy, bc[2]+hz], [bc[0]+hx, bc[1]-hy, bc[2]+hz],
          [bc[0]+hx, bc[1]+hy, bc[2]+hz], [bc[0]-hx, bc[1]+hy, bc[2]+hz]
        ].map(function(v) { return project({ x: v[0], y: v[1], z: v[2] }, info.center, scale, w, h); });
        const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
        ctx.strokeStyle = '#3EAEDE';
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        for (let i = 0; i < edges.length; i++) {
          ctx.moveTo(c[edges[i][0]].x, c[edges[i][0]].y);
          ctx.lineTo(c[edges[i][1]].x, c[edges[i][1]].y);
        }
        ctx.stroke();
      }

      if (refS) {
        drawBondsAndAtoms(refS, info.center, scale, w, h, p.mode === 'pocket' ? '#F59E0B' : '#22C55E');
      }
      if (poseS) {
        drawBondsAndAtoms(poseS, info.center, scale, w, h, '#26B8A8');
      }

      if (state.showPlip3D && recS && recS.kind === 'pdb' && p.interactions && p.interactions.length) {
        ctx.font = '600 10px system-ui, sans-serif';
        const groups = {};
        const gList = [];
        p.interactions.forEach(function(inter) {
          const ri = parseInt(inter.resi, 10);
          const match = recS.data.ca.find(function(a) {
            return a.resi === ri && (!inter.chain || a.chain === inter.chain);
          });
          if (!match) return;
          const key = (inter.chain || '') + ':' + ri;
          const rp = project(match, info.center, scale, w, h);
          const col = inter.color || '#26B8A8';
          ctx.strokeStyle = col;
          ctx.setLineDash([4, 3]);
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(w * 0.5 + fb.panX, h * 0.5 + fb.panY);
          ctx.lineTo(rp.x, rp.y);
          ctx.stroke();
          ctx.setLineDash([]);
          const dVal = (inter.distance !== undefined && inter.distance !== null && inter.distance !== '') ? Number(inter.distance) : null;
          if (!groups[key]) {
            const g = {
              ax: rp.x, ay: rp.y, x: rp.x + 8, y: rp.y - 6,
              resn: inter.resn || '', resi: ri, color: col, dist: dVal, count: 1
            };
            groups[key] = g;
            gList.push(g);
          } else {
            const g = groups[key];
            g.count += 1;
            if (dVal !== null && (g.dist === null || dVal < g.dist)) { g.dist = dVal; g.color = col; }
          }
        });
        // Screen-space repulsion so fallback residue labels never overlap
        const lh = 14;
        gList.forEach(function(g) {
          g.text = g.resn + g.resi + (g.dist !== null && !isNaN(g.dist) ? ' ' + g.dist.toFixed(1) + ' Å' : '') + (g.count > 1 ? ' (×' + g.count + ')' : '');
          g.tw = ctx.measureText(g.text).width + 8;
        });
        for (let it = 0; it < 20; it++) {
          for (let i = 0; i < gList.length; i++) {
            const a = gList[i];
            for (let j = i + 1; j < gList.length; j++) {
              const b = gList[j];
              const ox = (a.tw + b.tw) * 0.5 + 4 - Math.abs(b.x - a.x);
              const oy = lh + 4 - Math.abs(b.y - a.y);
              if (ox > 0 && oy > 0) {
                if (oy < ox) {
                  const s = b.y >= a.y ? 1 : -1;
                  a.y -= s * oy * 0.5;
                  b.y += s * oy * 0.5;
                } else {
                  const s = b.x >= a.x ? 1 : -1;
                  a.x -= s * ox * 0.5;
                  b.x += s * ox * 0.5;
                }
              }
            }
            a.x = Math.max(a.tw * 0.5 + 6, Math.min(w - a.tw * 0.5 - 6, a.x));
            a.y = Math.max(lh + 6, Math.min(h - 8, a.y));
          }
        }
        gList.forEach(function(g) {
          if (Math.hypot(g.x - g.ax, g.y - g.ay) > 10) {
            ctx.strokeStyle = g.color;
            ctx.globalAlpha = 0.55;
            ctx.lineWidth = 0.9;
            ctx.beginPath();
            ctx.moveTo(g.ax, g.ay);
            ctx.lineTo(g.x, g.y - lh * 0.35);
            ctx.stroke();
            ctx.globalAlpha = 1.0;
          }
          ctx.fillStyle = fgHex();
          ctx.textAlign = 'center';
          ctx.fillText(g.text, g.x, g.y);
        });
        ctx.textAlign = 'left';
      }
    };

    fb.reset = function() {
      fb.yaw = 0.45; fb.pitch = 0.28; fb.zoom = 1.0; fb.panX = 0; fb.panY = 0;
      fb.render();
    };

    canvas.addEventListener('pointerdown', function(ev) {
      fb.dragging = true; fb.lastX = ev.clientX; fb.lastY = ev.clientY;
    });
    window.addEventListener('pointermove', function(ev) {
      if (!fb.dragging) return;
      const dx = ev.clientX - fb.lastX;
      const dy = ev.clientY - fb.lastY;
      fb.lastX = ev.clientX; fb.lastY = ev.clientY;
      if (ev.shiftKey) {
        fb.panX += dx; fb.panY += dy;
      } else {
        fb.yaw += dx * 0.01;
        fb.pitch = Math.max(-1.5, Math.min(1.5, fb.pitch + dy * 0.01));
      }
      fb.render();
    });
    window.addEventListener('pointerup', function() { fb.dragging = false; });
    canvas.addEventListener('wheel', function(ev) {
      ev.preventDefault();
      fb.zoom = Math.max(0.25, Math.min(8.0, fb.zoom * (ev.deltaY < 0 ? 1.12 : 0.89)));
      fb.render();
    }, { passive: false });
    canvas.addEventListener('dblclick', fb.reset);
    return fb;
  }

"""
