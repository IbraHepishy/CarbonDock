"""Pure-Python SVG 1.2 Tiny BOILED-Egg, Oral Bioavailability Radar & MedChem rule profiles.

Headless module (zero Qt imports) compatible with ``QSvgRenderer``, standalone HTML
reports, and direct SVG export.
"""

from __future__ import annotations

import html
import math
from pathlib import Path
from typing import Any

from carbondock.analysis.sar_charts import CHART_PALETTES
from carbondock.core.models import LigandItem, Project

# Daina & Zoete (2016), ChemMedChem 11, 1117-1121 approximate ellipse envelopes
_YOLK_CENTER = (38.0, 2.65)  # (TPSA, WLOGP/cLogP)
_YOLK_RADII = (39.5, 2.95)
_WHITE_CENTER = (66.0, 2.15)
_WHITE_RADII = (65.6, 3.73)


def _palette(theme: str | None) -> dict[str, str]:
    return CHART_PALETTES["dark" if str(theme or "").strip().lower() == "dark" else "light"]


def classify_boiled_egg(tpsa: float | None, logp: float | None) -> str:
    """Classify a molecule into Daina & Zoete (2016) BOILED-Egg passive permeability zones."""
    if tpsa is None or logp is None:
        return "—"
    dy_x = (float(tpsa) - _YOLK_CENTER[0]) / _YOLK_RADII[0]
    dy_y = (float(logp) - _YOLK_CENTER[1]) / _YOLK_RADII[1]
    if float(tpsa) <= 79.0 and (dy_x * dy_x + dy_y * dy_y) <= 1.0:
        return "BBB (Yolk)"
    dw_x = (float(tpsa) - _WHITE_CENTER[0]) / _WHITE_RADII[0]
    dw_y = (float(logp) - _WHITE_CENTER[1]) / _WHITE_RADII[1]
    if float(tpsa) <= 131.6 and (dw_x * dw_x + dw_y * dw_y) <= 1.0:
        return "HIA (White)"
    return "Low GI"


def _estimate_esol(mw: float | None, logp: float | None, rot_bonds: int | None) -> float | None:
    """Delaney (2004) ESOL approximation when no ADMET solubility prediction is stored."""
    if mw is None or logp is None:
        return None
    rb = int(rot_bonds or 0)
    # Approximate aromatic proportion term as 0.35 when full ring table isn't passed
    val = 0.16 - 0.63 * float(logp) - 0.0062 * float(mw) + 0.066 * rb - 0.74 * 0.35
    return round(max(-12.0, min(2.0, val)), 2)


def compute_medchem_rule_profile(ligand: LigandItem) -> dict[str, Any]:
    """Compute physicochemical descriptors and drug-likeness rules for a single ligand."""
    d = ligand.descriptors
    mw = float(d.mw) if d.mw is not None else None
    logp = float(d.logp) if d.logp is not None else None
    tpsa = float(d.tpsa) if d.tpsa is not None else None
    hbd = int(d.hbd) if d.hbd is not None else None
    hba = int(d.hba) if d.hba is not None else None
    rot_bonds = int(d.rot_bonds) if d.rot_bonds is not None else None
    fsp3 = float(d.fsp3) if d.fsp3 is not None else None
    qed = float(d.qed) if d.qed is not None else None
    heavy = int(d.heavy_atoms) if d.heavy_atoms else None

    admet = ligand.admet_profile if isinstance(ligand.admet_profile, dict) else {}
    raw_preds = admet.get("predictions")
    preds: dict[str, Any] = raw_preds if isinstance(raw_preds, dict) else {}
    raw_emp = admet.get("empirical_rules")
    emp: dict[str, Any] = raw_emp if isinstance(raw_emp, dict) else {}

    esol_raw = preds.get("Solubility_AqSolDB")
    if isinstance(esol_raw, (int, float)):
        esol_logs: float | None = round(float(esol_raw), 2)
    else:
        esol_logs = _estimate_esol(mw, logp, rot_bonds)

    zone = classify_boiled_egg(tpsa, logp)

    # Rule-of-5 (Lipinski 1997)
    lip_v = 0
    if mw is not None and mw > 500.0:
        lip_v += 1
    if logp is not None and logp > 5.0:
        lip_v += 1
    if hbd is not None and hbd > 5:
        lip_v += 1
    if hba is not None and hba > 10:
        lip_v += 1
    has_lip_data = any(v is not None for v in (mw, logp, hbd, hba))
    lipinski_label = ("Pass" if lip_v <= 1 else f"Fail ({lip_v})") if has_lip_data else "—"

    veber_pass = (tpsa <= 140.0 and rot_bonds <= 10) if (tpsa is not None and rot_bonds is not None) else None
    ghose_pass = (
        (160.0 <= mw <= 480.0 and -0.4 <= logp <= 5.6 and 20 <= heavy <= 70)
        if (mw is not None and logp is not None and heavy is not None)
        else None
    )
    egan_pass = (tpsa <= 131.6 and logp <= 5.88) if (tpsa is not None and logp is not None) else None
    pfizer_pass = (not (logp > 3.0 and tpsa < 75.0)) if (logp is not None and tpsa is not None) else None
    gsk_pass = (not (logp > 4.0 and mw > 400.0)) if (logp is not None and mw is not None) else None

    abbott_raw = emp.get("abbott_bioavailability")
    if isinstance(abbott_raw, (int, float)):
        abbott_score: float | None = round(float(abbott_raw), 2)
    elif has_lip_data:
        abbott_score = 0.55 if lip_v <= 1 else 0.17
    else:
        abbott_score = None

    pains_n = len(d.pains_alerts)
    brenk_n = len(d.brenk_alerts)
    alerts_total = pains_n + brenk_n
    alerts_label = "0 Alerts" if alerts_total == 0 else f"PAINS:{pains_n} Brenk:{brenk_n}"

    return {
        "ligand_id": ligand.id,
        "name": ligand.name or ligand.id,
        "mw": mw,
        "logp": logp,
        "tpsa": tpsa,
        "hbd": hbd,
        "hba": hba,
        "rot_bonds": rot_bonds,
        "fsp3": fsp3,
        "qed": qed,
        "heavy_atoms": heavy,
        "esol_logs": esol_logs,
        "boiled_egg_zone": zone,
        "lipinski_violations": lip_v,
        "lipinski_label": lipinski_label,
        "veber_pass": veber_pass,
        "ghose_pass": ghose_pass,
        "egan_pass": egan_pass,
        "pfizer_3_75_pass": pfizer_pass,
        "gsk_4_400_pass": gsk_pass,
        "abbott_score": abbott_score,
        "alerts_count": alerts_total,
        "alerts_label": alerts_label,
    }


def _empty_svg(title: str, subtitle: str, message: str, theme: str, width: int, height: int) -> str:
    p = _palette(theme)
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>'
        f'<text x="16" y="24" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>'
        f'<text x="16" y="40" font-family="sans-serif" font-size="10" fill="{p["muted"]}">{html.escape(subtitle)}</text>'
        f'<text x="{width / 2:.1f}" y="{height / 2 + 8:.1f}" font-family="sans-serif" font-size="11.5" fill="{p["muted"]}" text-anchor="middle">{html.escape(message)}</text>'
        f"</svg>"
    )


def _repel_labels(items: list[dict[str, Any]], x_min: float, x_max: float, y_min: float, y_max: float) -> None:
    """Simple iterative screen-space label repulsion to avoid text overlaps."""
    lh = 13.0
    for it in items:
        it["lx"] = float(it["px"]) + 8.0
        it["ly"] = float(it["py"]) - 6.0
        it["lw"] = max(28.0, len(it["short"]) * 5.6 + 6.0)
    for _ in range(28):
        for i in range(len(items)):
            a = items[i]
            for j in range(i + 1, len(items)):
                b = items[j]
                dx = b["lx"] - a["lx"]
                dy = b["ly"] - a["ly"]
                ox = (a["lw"] + b["lw"]) * 0.5 + 3.0 - abs(dx)
                oy = lh + 2.0 - abs(dy)
                if ox > 0 and oy > 0:
                    if oy <= ox:
                        s = 1.0 if dy >= 0 else -1.0
                        a["ly"] -= s * oy * 0.5
                        b["ly"] += s * oy * 0.5
                    else:
                        s = 1.0 if dx >= 0 else -1.0
                        a["lx"] -= s * ox * 0.5
                        b["lx"] += s * ox * 0.5
            half_w = a["lw"] * 0.5
            a["lx"] = max(x_min + half_w + 2, min(x_max - half_w - 2, a["lx"]))
            a["ly"] = max(y_min + lh + 2, min(y_max - 4, a["ly"]))


def render_boiled_egg_svg(
    project: Project | None,
    *,
    selected_ligand_id: str | None = None,
    theme: str = "light",
    width: int = 560,
    height: int = 330,
) -> str:
    """Render Daina & Zoete (2016) BOILED-Egg passive GI/BBB permeation SVG plot."""
    title = "BOILED-Egg Permeability Map"
    subtitle = "Daina & Zoete (2016) — Passive GI (White) & BBB (Yolk)"
    if project is None or not project.ligands:
        return _empty_svg(title, subtitle, "Load ligands to plot TPSA vs. cLogP permeation zones.", theme, width, height)

    points: list[dict[str, Any]] = []
    for lig in project.ligands:
        d = lig.descriptors
        if d.tpsa is None or d.logp is None:
            continue
        zone = classify_boiled_egg(d.tpsa, d.logp)
        points.append(
            {
                "id": lig.id,
                "name": lig.name or lig.id,
                "short": (lig.name or lig.id)[:16],
                "tpsa": float(d.tpsa),
                "logp": float(d.logp),
                "zone": zone,
            }
        )

    if not points:
        return _empty_svg(title, subtitle, "TPSA and cLogP descriptors unavailable for current ligands.", theme, width, height)

    p = _palette(theme)
    ml, mr, mt, mb = 52.0, 20.0, 56.0, 46.0
    pw = width - ml - mr
    ph = height - mt - mb

    x_lo = 0.0
    x_hi = max(180.0, max(pt["tpsa"] for pt in points) + 18.0)
    y_lo = min(-2.0, math.floor(min(pt["logp"] for pt in points)) - 0.5)
    y_hi = max(7.5, math.ceil(max(pt["logp"] for pt in points)) + 0.5)

    def sx(tpsa: float) -> float:
        return ml + (tpsa - x_lo) / (x_hi - x_lo) * pw

    def sy(logp: float) -> float:
        return mt + ph - (logp - y_lo) / (y_hi - y_lo) * ph

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<defs><clipPath id="egg_clip"><rect x="{ml:.1f}" y="{mt:.1f}" width="{pw:.1f}" height="{ph:.1f}"/></clipPath></defs>',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="16" y="22" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
        f'<text x="16" y="38" font-family="sans-serif" font-size="10" fill="{p["muted"]}">{html.escape(subtitle)}</text>',
    ]

    # Plot background (Low GI region)
    outer_fill = "#1E293B" if theme == "dark" else "#E2E8F0"
    white_fill = "#0F172A" if theme == "dark" else "#FFFFFF"
    white_stroke = "#64748B" if theme == "dark" else "#94A3B8"
    yolk_fill = "#F59E0B"
    yolk_stroke = "#D97706"

    parts.append(
        f'<rect x="{ml:.1f}" y="{mt:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="{outer_fill}" stroke="{p["border"]}" stroke-width="1"/>'
    )

    # Clipped ellipses (White = HIA, Yolk = BBB)
    w_cx, w_cy = sx(_WHITE_CENTER[0]), sy(_WHITE_CENTER[1])
    w_rx = _WHITE_RADII[0] / (x_hi - x_lo) * pw
    w_ry = _WHITE_RADII[1] / (y_hi - y_lo) * ph
    y_cx, y_cy = sx(_YOLK_CENTER[0]), sy(_YOLK_CENTER[1])
    y_rx = _YOLK_RADII[0] / (x_hi - x_lo) * pw
    y_ry = _YOLK_RADII[1] / (y_hi - y_lo) * ph

    parts.append(
        f'<g clip-path="url(#egg_clip)">'
        f'<ellipse cx="{w_cx:.1f}" cy="{w_cy:.1f}" rx="{w_rx:.1f}" ry="{w_ry:.1f}" '
        f'fill="{white_fill}" stroke="{white_stroke}" stroke-width="1.3"/>'
        f'<ellipse cx="{y_cx:.1f}" cy="{y_cy:.1f}" rx="{y_rx:.1f}" ry="{y_ry:.1f}" '
        f'fill="{yolk_fill}" fill-opacity="0.34" stroke="{yolk_stroke}" stroke-width="1.4"/>'
        f'</g>'
    )

    # Subtle gridlines & ticks
    for i in range(5):
        xv = x_lo + (x_hi - x_lo) * i / 4.0
        xp = sx(xv)
        parts.append(
            f'<line x1="{xp:.1f}" y1="{mt:.1f}" x2="{xp:.1f}" y2="{mt + ph:.1f}" '
            f'stroke="{p["grid"]}" stroke-width="0.6" stroke-dasharray="3 3"/>'
        )
        parts.append(
            f'<text x="{xp:.1f}" y="{mt + ph + 14:.1f}" font-family="sans-serif" font-size="9.5" '
            f'fill="{p["muted"]}" text-anchor="middle">{xv:.0f}</text>'
        )

    for i in range(5):
        yv = y_lo + (y_hi - y_lo) * i / 4.0
        yp = sy(yv)
        parts.append(
            f'<line x1="{ml:.1f}" y1="{yp:.1f}" x2="{ml + pw:.1f}" y2="{yp:.1f}" '
            f'stroke="{p["grid"]}" stroke-width="0.6" stroke-dasharray="3 3"/>'
        )
        parts.append(
            f'<text x="{ml - 7:.1f}" y="{yp + 3.2:.1f}" font-family="sans-serif" font-size="9.5" '
            f'fill="{p["muted"]}" text-anchor="end">{yv:.1f}</text>'
        )

    # Axis titles
    parts.append(
        f'<text x="{ml + pw / 2:.1f}" y="{height - 10:.1f}" font-family="sans-serif" font-size="10.5" '
        f'font-weight="bold" fill="{p["text"]}" text-anchor="middle">TPSA (Å²)</text>'
    )
    parts.append(
        f'<text x="15" y="{mt + ph / 2:.1f}" font-family="sans-serif" font-size="10.5" '
        f'font-weight="bold" fill="{p["text"]}" text-anchor="middle" '
        f'transform="rotate(-90 15 {mt + ph / 2:.1f})">cLogP / WLOGP</text>'
    )

    # Legend row at top-right
    leg_items = [
        (yolk_stroke, "Yolk: BBB+"),
        (p["secondary"], "White: HIA+"),
        (p["danger"], "Outside: Low GI"),
    ]
    lx_cur = width - mr
    for col, txt in reversed(leg_items):
        w_est = len(txt) * 5.6 + 18
        lx_cur -= w_est
        parts.append(
            f'<circle cx="{lx_cur + 5:.1f}" cy="24" r="4" fill="{col}"/>'
            f'<text x="{lx_cur + 13:.1f}" y="27.2" font-family="sans-serif" font-size="9.2" fill="{p["muted"]}">{html.escape(txt)}</text>'
        )

    # Points + repelled labels
    for pt in points:
        pt["px"] = sx(pt["tpsa"])
        pt["py"] = sy(pt["logp"])
    _repel_labels(points, ml, ml + pw, mt, mt + ph)

    zone_color = {
        "BBB (Yolk)": yolk_stroke,
        "HIA (White)": p["secondary"],
        "Low GI": p["danger"],
    }
    for pt in points:
        is_sel = selected_ligand_id is not None and pt["id"] == selected_ligand_id
        col = zone_color.get(pt["zone"], p["primary"])
        px, py = pt["px"], pt["py"]
        lx, ly = pt["lx"], pt["ly"]
        if math.hypot(lx - px, ly - py) > 16:
            parts.append(
                f'<line x1="{px:.1f}" y1="{py:.1f}" x2="{lx:.1f}" y2="{ly - 3:.1f}" '
                f'stroke="{col}" stroke-opacity="0.55" stroke-width="0.9"/>'
            )
        if is_sel:
            parts.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="8.5" fill="{p["primary"]}" fill-opacity="0.22" '
                f'stroke="{p["primary"]}" stroke-width="1.8"/>'
            )
        parts.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{"5.2" if is_sel else "4.4"}" fill="{col}" '
            f'stroke="{p["bg"]}" stroke-width="1.2">'
            f'<title>{html.escape(pt["name"])} — TPSA={pt["tpsa"]:.1f}, cLogP={pt["logp"]:.2f} ({pt["zone"]})</title>'
            f'</circle>'
        )
        weight = "bold" if is_sel else "normal"
        txt_col = p["text"] if is_sel else p["muted"]
        parts.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" font-family="sans-serif" font-size="9.2" '
            f'font-weight="{weight}" fill="{txt_col}" text-anchor="middle">{html.escape(pt["short"])}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def render_bioavailability_radar_svg(
    ligand: LigandItem | None,
    *,
    theme: str = "light",
    width: int = 440,
    height: int = 330,
) -> str:
    """Render a 6-axis SwissADME-style oral bioavailability radar SVG for the active ligand."""
    title = "Oral Bioavailability Radar"
    if ligand is None:
        return _empty_svg(title, "6 physicochemical axes", "Select a compound to inspect its drug-like profile.", theme, width, height)

    prof = compute_medchem_rule_profile(ligand)
    p = _palette(theme)

    # (label, raw_value, lo_opt, hi_opt, plot_min, plot_max, fmt_str)
    axes: list[tuple[str, float | None, float, float, float, float, str]] = [
        ("LIPO (cLogP)", prof["logp"], -0.7, 5.0, -2.0, 7.0, "{:.1f}"),
        ("SIZE (MW)", prof["mw"], 150.0, 500.0, 50.0, 650.0, "{:.0f}"),
        ("POLAR (TPSA)", prof["tpsa"], 20.0, 130.0, 0.0, 180.0, "{:.0f}"),
        ("INSOLU (logS)", prof["esol_logs"], -6.0, 0.0, -9.0, 1.0, "{:.1f}"),
        ("INSATU (Fsp³)", prof["fsp3"], 0.25, 1.0, 0.0, 1.0, "{:.2f}"),
        ("FLEX (RotB)", float(prof["rot_bonds"]) if prof["rot_bonds"] is not None else None, 0.0, 9.0, 0.0, 14.0, "{:.0f}"),
    ]

    cx = width * 0.50
    cy = height * 0.54
    radius = min(width, height) * 0.30

    def norm(val: float | None, lo: float, hi: float) -> float:
        if val is None or hi <= lo:
            return 0.0
        return max(0.05, min(1.0, (val - lo) / (hi - lo)))

    def pt_at(idx: int, frac: float) -> tuple[float, float]:
        ang = -math.pi / 2.0 + idx * (2.0 * math.pi / 6.0)
        return cx + math.cos(ang) * radius * frac, cy + math.sin(ang) * radius * frac

    subtitle = f"{ligand.name or ligand.id} — Optimal oral drug-like band shaded"
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="16" y="22" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
        f'<text x="16" y="38" font-family="sans-serif" font-size="10" fill="{p["muted"]}">{html.escape(subtitle[:58])}</text>',
    ]

    # Concentric guide hexagons
    for frac in (0.25, 0.50, 0.75, 1.0):
        pts = " ".join(f"{pt_at(i, frac)[0]:.1f},{pt_at(i, frac)[1]:.1f}" for i in range(6))
        parts.append(
            f'<polygon points="{pts}" fill="none" stroke="{p["grid"]}" stroke-width="{"1.1" if frac == 1.0 else "0.7"}"/>'
        )

    # Optimal oral bioavailability polygon band (hi boundary minus lo boundary via stroke or translucent ring)
    hi_pts = " ".join(f"{pt_at(i, norm(a[3], a[4], a[5]))[0]:.1f},{pt_at(i, norm(a[3], a[4], a[5]))[1]:.1f}" for i, a in enumerate(axes))
    lo_pts = " ".join(f"{pt_at(i, norm(a[2], a[4], a[5]))[0]:.1f},{pt_at(i, norm(a[2], a[4], a[5]))[1]:.1f}" for i, a in enumerate(axes))
    parts.append(
        f'<polygon points="{hi_pts}" fill="{p["primary"]}" fill-opacity="0.14" stroke="{p["primary"]}" '
        f'stroke-opacity="0.45" stroke-width="1.0" stroke-dasharray="4 3"/>'
    )
    parts.append(
        f'<polygon points="{lo_pts}" fill="{p["bg"]}" fill-opacity="0.65" stroke="{p["primary"]}" '
        f'stroke-opacity="0.25" stroke-width="0.8"/>'
    )

    # Spokes & axis labels
    out_of_range = 0
    lig_pts: list[tuple[float, float, bool, str]] = []
    for i, (lbl, val, lo_opt, hi_opt, pmin, pmax, fmt_s) in enumerate(axes):
        ex, ey = pt_at(i, 1.0)
        parts.append(f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="{p["grid"]}" stroke-width="0.9"/>')
        lx, ly = pt_at(i, 1.24)
        val_txt = fmt_s.format(val) if val is not None else "—"
        in_opt = val is not None and lo_opt <= val <= hi_opt
        if val is not None and not in_opt:
            out_of_range += 1
        parts.append(
            f'<text x="{lx:.1f}" y="{ly - 2:.1f}" font-family="sans-serif" font-size="9.5" font-weight="bold" '
            f'fill="{p["text"] if in_opt or val is None else p["danger"]}" text-anchor="middle">{html.escape(lbl)}</text>'
        )
        parts.append(
            f'<text x="{lx:.1f}" y="{ly + 10:.1f}" font-family="sans-serif" font-size="9.2" '
            f'fill="{p["muted"] if in_opt or val is None else p["danger"]}" text-anchor="middle">{html.escape(val_txt)}</text>'
        )
        px, py = pt_at(i, norm(val, pmin, pmax))
        lig_pts.append((px, py, in_opt, f"{lbl}: {val_txt} (opt {lo_opt:g}–{hi_opt:g})"))

    poly = " ".join(f"{pt[0]:.1f},{pt[1]:.1f}" for pt in lig_pts)
    stroke_col = p["primary"] if out_of_range == 0 else p["accent"]
    parts.append(
        f'<polygon points="{poly}" fill="{stroke_col}" fill-opacity="0.22" stroke="{stroke_col}" stroke-width="2.0"/>'
    )
    for px, py, in_opt, tip in lig_pts:
        dot_col = p["primary"] if in_opt else p["danger"]
        parts.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.0" fill="{dot_col}" stroke="{p["bg"]}" stroke-width="1.2">'
            f'<title>{html.escape(tip)}</title></circle>'
        )

    # Compact status note at bottom
    status_txt = "All 6 properties in optimal range" if out_of_range == 0 else f"{out_of_range} of 6 properties outside optimal range"
    status_col = p["success"] if out_of_range == 0 else p["accent"]
    parts.append(
        f'<text x="{width / 2:.1f}" y="{height - 10:.1f}" font-family="sans-serif" font-size="9.8" '
        f'font-weight="bold" fill="{status_col}" text-anchor="middle">{html.escape(status_txt)}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def export_admet_chart_svg(svg_xml: str, output_path: Path | str) -> Path:
    """Write a generated ADMET chart SVG string cleanly to disk."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg_xml, encoding="utf-8")
    return out
