"""Pure-Python SVG 1.2 Tiny compatible SAR charts for GUI and HTML reports."""

from __future__ import annotations

import html
import math
from pathlib import Path
from typing import Any

from carbondock.analysis.ifp_heatmap import compute_residue_frequencies
from carbondock.analysis.consensus import compute_consensus_ranking, compute_efficiency_indices
from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.models import DockingProgram, LigandStatus, Project, rank_ligands


CHART_PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#FFFFFF",
        "panel": "#F8FAFC",
        "border": "#CBD5E1",
        "grid": "#E2E8F0",
        "text": "#0F172A",
        "muted": "#475569",
        "primary": "#0F766E",
        "secondary": "#0369A1",
        "accent": "#D97706",
        "success": "#15803D",
        "danger": "#B91C1C",
        "sweet": "#DCFCE7",
    },
    "dark": {
        "bg": "#1E293B",
        "panel": "#172033",
        "border": "#334155",
        "grid": "#283548",
        "text": "#F1F5F9",
        "muted": "#94A3B8",
        "primary": "#14B8A6",
        "secondary": "#38BDF8",
        "accent": "#F59E0B",
        "success": "#4ADE80",
        "danger": "#F87171",
        "sweet": "#14532D",
    },
}

INTERACTION_SVG_COLORS: dict[str, dict[str, str]] = {
    "light": {
        "hbond": "#0369A1",
        "hydrophobic": "#B45309",
        "pi_stack": "#6D28D9",
        "pi_cation": "#9333EA",
        "salt_bridge": "#B91C1C",
        "water_bridge": "#0E7490",
        "halogen": "#15803D",
        "metal": "#475569",
    },
    "dark": {
        "hbond": "#38BDF8",
        "hydrophobic": "#FBBF24",
        "pi_stack": "#A78BFA",
        "pi_cation": "#C084FC",
        "salt_bridge": "#F87171",
        "water_bridge": "#22D3EE",
        "halogen": "#4ADE80",
        "metal": "#CBD5E1",
    },
}

SCATTER_X_AXES: tuple[tuple[str, str], ...] = (
    ("logp", "cLogP"),
    ("mw", "MW (Da)"),
    ("tpsa", "TPSA (Å²)"),
    ("heavy_atoms", "Heavy Atoms"),
    ("qed", "QED"),
    ("fsp3", "Fsp3"),
    ("tanimoto_ref", "Tanimoto (Tc vs Ref)"),
)

SCATTER_Y_AXES: tuple[tuple[str, str], ...] = (
    ("pki", "Predicted pKi"),
    ("p_activity", "Experimental pActivity"),
    ("affinity_kcal", "Affinity (kcal/mol)"),
    ("le", "LE (kcal/mol/HA)"),
    ("lle", "LLE (LipE)"),
    ("e_le", "eLE (Experimental)"),
    ("e_lle", "eLLE (Experimental)"),
    ("bei", "BEI"),
    ("sei", "SEI"),
    ("cnn_score", "GNINA CNN Score"),
    ("cnn_affinity", "GNINA CNN Affinity"),
    ("cnn_vs", "GNINA CNN_VS"),
    ("consensus_score", "Consensus Score"),
)

_AXIS_LABELS: dict[str, str] = {k: v for k, v in (*SCATTER_X_AXES, *SCATTER_Y_AXES)}


def _palette(theme: str | None) -> dict[str, str]:
    return CHART_PALETTES["dark" if str(theme or "").strip().lower() == "dark" else "light"]


def _fmt_num(val: float, span: float) -> str:
    if span >= 100:
        return f"{val:.0f}"
    if span >= 10:
        return f"{val:.1f}"
    return f"{val:.2f}"


def _nice_range(values: list[float], pad_frac: float = 0.08) -> tuple[float, float]:
    lo = min(values)
    hi = max(values)
    if abs(hi - lo) < 1e-9:
        pad = max(1.0, abs(lo) * 0.1)
        return lo - pad, hi + pad
    pad = (hi - lo) * pad_frac
    return lo - pad, hi + pad


def _empty_svg(title: str, message: str, theme: str, width: int, height: int) -> str:
    p = _palette(theme)
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>'
        f'<text x="20" y="28" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>'
        f'<text x="{width / 2:.1f}" y="{height / 2:.1f}" font-family="sans-serif" font-size="12" fill="{p["muted"]}" text-anchor="middle">{html.escape(message)}</text>'
        f"</svg>"
    )


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx < 1e-12 or dy < 1e-12:
        return None
    return num / (dx * dy)


def _ranks(values: list[float]) -> list[float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    out = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        while j < n and abs(indexed[j][1] - indexed[i][1]) < 1e-12:
            j += 1
        avg = (i + 1 + j) / 2.0
        for k in range(i, j):
            out[indexed[k][0]] = avg
        i = j
    return out


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    return _pearson(_ranks(xs), _ranks(ys))


def extract_sar_records(
    project: Project,
    reports: list[PLIPReport] | None = None,
) -> list[dict[str, Any]]:
    """Extract normalized per-ligand SAR records from a Project and optional PLIP reports."""
    rep_by_lig: dict[str, PLIPReport] = {}
    for rep in reports or []:
        if rep.ligand_id and rep.ligand_id not in rep_by_lig:
            rep_by_lig[rep.ligand_id] = rep

    eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in project.effective_engines()]
    for lig in project.ligands:
        for k in lig.engine_poses:
            if k not in eng_names:
                eng_names.append(k)

    is_consensus = len(eng_names) >= 2
    cons_results = compute_consensus_ranking(
        project.ligands,
        eng_names,
        method=project.consensus_method or "ecr",
        compute_pose_rmsd=False,
    )
    cons_by_id = {r.ligand_id: r for r in cons_results}
    by_id = {lig.id: lig for lig in project.ligands}
    ordered = (
        [by_id[r.ligand_id] for r in cons_results if r.ligand_id in by_id]
        if is_consensus
        else rank_ligands(project.ligands)
    )

    records: list[dict[str, Any]] = []
    for rank, lig in enumerate(ordered, start=1):
        best = lig.best_target_pose
        if best is None and lig.status != LigandStatus.COMPLETED:
            continue
        cres = cons_by_id.get(lig.id)
        d = lig.descriptors
        gnina_best = lig.best_pose_for_engine(DockingProgram.GNINA.value)
        cnn_src = gnina_best if gnina_best is not None else best

        eff = (
            {
                "pki": cres.pki,
                "le": cres.le,
                "lle": cres.lle,
                "bei": cres.bei,
                "sei": cres.sei,
            }
            if cres is not None and cres.pki is not None
            else (
                compute_efficiency_indices(best.affinity_kcal, d)
                if best is not None
                else {"pki": None, "le": None, "lle": None, "bei": None, "sei": None}
            )
        )

        rep = rep_by_lig.get(lig.id)
        counts = rep.total_counts() if rep is not None else (lig.plip_summary or {})
        eng_affs: dict[str, float] = {}
        eng_scores: dict[str, float] = {}
        for eng in eng_names:
            eb = lig.best_pose_for_engine(eng)
            if eb is None:
                continue
            eng_affs[eng] = float(eb.affinity_kcal)
            eng_scores[eng] = float(eb.cnn_score if (eng == DockingProgram.GNINA.value and eb.cnn_score is not None) else eb.affinity_kcal)
        if not eng_affs and best is not None and eng_names:
            eng_affs[eng_names[0]] = float(best.affinity_kcal)
            eng_scores[eng_names[0]] = float(best.cnn_score if (eng_names[0] == DockingProgram.GNINA.value and best.cnn_score is not None) else best.affinity_kcal)

        assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
        records.append(
            {
                "rank": rank,
                "id": lig.id,
                "name": lig.name,
                "smiles": lig.smiles or "",
                "status": lig.status.value,
                "affinity_kcal": best.affinity_kcal if best else None,
                "estimated_ki": best.estimated_ki if best else None,
                "ki_unit": best.ki_unit if best else "-",
                "cnn_score": cnn_src.cnn_score if cnn_src else None,
                "cnn_affinity": cnn_src.cnn_affinity if cnn_src else None,
                "cnn_vs": cnn_src.cnn_vs if cnn_src else None,
                "intramol_kcal": cnn_src.intramol_kcal if cnn_src else None,
                "consensus_score": cres.consensus_score if cres else None,
                "pose_agreement_rmsd": cres.pose_agreement_rmsd if cres else None,
                "high_pose_agreement": bool(cres.high_pose_agreement) if cres else False,
                "high_confidence": bool(cres.high_pose_agreement) if cres else False,
                "metric_basis": "computational",
                "pki": eff["pki"],
                "le": eff["le"],
                "lle": eff["lle"],
                "bei": eff["bei"],
                "sei": eff["sei"],
                "p_activity": assay.get("p_activity"),
                "e_le": assay.get("e_le"),
                "e_lle": assay.get("e_lle"),
                "e_bei": assay.get("e_bei"),
                "e_sei": assay.get("e_sei"),
                "assay_type": assay.get("assay_type", ""),
                "assay_censored": bool(assay.get("censored", False)),
                "mw": d.mw,
                "logp": d.logp,
                "tpsa": d.tpsa,
                "heavy_atoms": d.heavy_atoms or None,
                "qed": d.qed,
                "fsp3": d.fsp3,
                "tanimoto_ref": d.tanimoto_ref,
                "ref_rmsd": best.ref_rmsd if best else None,
                "pains_count": len(d.pains_alerts),
                "brenk_count": len(d.brenk_alerts),
                "pains_alerts": list(d.pains_alerts),
                "brenk_alerts": list(d.brenk_alerts),
                "unspecified_chiral_centers": d.unspecified_chiral_centers,
                "hbonds": int(counts.get("hbonds", 0) or 0),
                "total_interactions": int(counts.get("total", 0) or 0),
                "engine_affinities": eng_affs,
                "engine_scores": eng_scores,
            }
        )
    return records


def render_efficiency_scatter_svg(
    records: list[dict[str, Any]],
    *,
    x_key: str = "logp",
    y_key: str = "pki",
    theme: str = "light",
    width: int = 560,
    height: int = 340,
) -> str:
    """Render an interactive SVG SAR scatter plot with optional iso-LLE contours."""
    x_label = _AXIS_LABELS.get(x_key, x_key)
    y_label = _AXIS_LABELS.get(y_key, y_key)
    title = f"SAR Efficiency: {y_label} vs {x_label}"
    pts = [
        r for r in records
        if r.get(x_key) is not None and r.get(y_key) is not None
    ]
    if not pts:
        return _empty_svg(title, f"No data for {x_key} vs {y_key} yet.", theme, width, height)

    p = _palette(theme)
    ml, mr, mt, mb = 60, 26, 56, 62
    pw = width - ml - mr
    ph = height - mt - mb

    xs = [float(r[x_key]) for r in pts]
    ys = [float(r[y_key]) for r in pts]
    x_min, x_max = _nice_range(xs)
    y_min, y_max = _nice_range(ys)
    if x_key == "logp" and y_key == "pki":
        x_min = min(x_min, -0.5)
        x_max = max(x_max, 5.5)
        y_min = min(y_min, 3.0)
        y_max = max(y_max, 8.5)

    def _sx(v: float) -> float:
        return ml + ((v - x_min) / max(1e-9, x_max - x_min)) * pw

    def _sy(v: float) -> float:
        return mt + ph - ((v - y_min) / max(1e-9, y_max - y_min)) * ph

    out: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="18" y="25" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
        f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="{p["panel"]}" stroke="{p["border"]}" stroke-width="1"/>',
    ]

    # Grid lines & ticks
    for i in range(5):
        frac = i / 4.0
        gx = ml + frac * pw
        gy = mt + ph - frac * ph
        xv = x_min + frac * (x_max - x_min)
        yv = y_min + frac * (y_max - y_min)
        out.append(f'<line x1="{gx:.1f}" y1="{mt}" x2="{gx:.1f}" y2="{mt + ph}" stroke="{p["grid"]}" stroke-width="1"/>')
        out.append(f'<line x1="{ml}" y1="{gy:.1f}" x2="{ml + pw}" y2="{gy:.1f}" stroke="{p["grid"]}" stroke-width="1"/>')
        out.append(
            f'<text x="{gx:.1f}" y="{mt + ph + 16}" font-family="sans-serif" font-size="10" fill="{p["muted"]}" text-anchor="middle">{_fmt_num(xv, x_max - x_min)}</text>'
        )
        out.append(
            f'<text x="{ml - 8}" y="{gy + 3:.1f}" font-family="sans-serif" font-size="10" fill="{p["muted"]}" text-anchor="end">{_fmt_num(yv, y_max - y_min)}</text>'
        )

    # MedChem sweet spot + iso-LLE contours (pKi = cLogP + LLE)
    if x_key == "logp" and y_key == "pki":
        sx0 = max(ml, _sx(0.0))
        sx1 = min(ml + pw, _sx(3.0))
        sy_top = mt
        sy_bot = min(mt + ph, _sy(5.0))
        if sx1 > sx0 and sy_bot > sy_top:
            out.append(
                f'<rect x="{sx0:.1f}" y="{sy_top:.1f}" width="{sx1 - sx0:.1f}" height="{sy_bot - sy_top:.1f}" '
                f'fill="{p["sweet"]}" fill-opacity="0.45"/>'
            )
        for lle_val in (3, 5, 7):
            seg_pts: list[tuple[float, float]] = []
            for step in range(40):
                cx = x_min + (step / 39.0) * (x_max - x_min)
                cy = cx + lle_val
                if y_min <= cy <= y_max:
                    seg_pts.append((_sx(cx), _sy(cy)))
            if len(seg_pts) >= 2:
                x1, y1 = seg_pts[0]
                x2, y2 = seg_pts[-1]
                out.append(
                    f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                    f'stroke="{p["primary"]}" stroke-width="1" stroke-dasharray="4,4"/>'
                )
                out.append(
                    f'<text x="{x2 - 4:.1f}" y="{max(mt + 12, y2 - 4):.1f}" font-family="sans-serif" '
                    f'font-size="9" fill="{p["primary"]}" text-anchor="end">cLLE={lle_val}</text>'
                )

    # Data points
    used_labels: list[tuple[float, float]] = []
    for idx, r in enumerate(pts):
        cx = _sx(float(r[x_key]))
        cy = _sy(float(r[y_key]))
        has_alert = (r.get("pains_count", 0) + r.get("brenk_count", 0)) > 0
        if r.get("high_pose_agreement", r.get("high_confidence")):
            fill = p["success"]
        elif r.get("qed") is not None and float(r["qed"]) >= 0.55:
            fill = p["primary"]
        else:
            fill = p["secondary"]
        stroke = p["accent"] if has_alert else p["bg"]
        sw = "2.2" if has_alert else "1.2"
        tip = (
            f"{r['name']} ({r['id']}) | {x_label}={float(r[x_key]):.2f}, {y_label}={float(r[y_key]):.2f}"
            + (f" | QED={r['qed']:.2f}" if r.get("qed") is not None else "")
            + (" | ALERT" if has_alert else "")
        )
        out.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5.5" fill="{fill}" stroke="{stroke}" stroke-width="{sw}">'
            f"<title>{html.escape(tip)}</title></circle>"
        )
        if idx < 6 and all(abs(cx - lx) > 48 or abs(cy - ly) > 14 for lx, ly in used_labels):
            used_labels.append((cx, cy))
            anchor = "end" if cx > ml + pw * 0.72 else "start"
            dx = -7 if anchor == "end" else 7
            lbl = html.escape(str(r["name"])[:14])
            out.append(
                f'<text x="{cx + dx:.1f}" y="{cy + 3:.1f}" font-family="sans-serif" font-size="9" '
                f'fill="{p["text"]}" text-anchor="{anchor}">{lbl}</text>'
            )

    # Axis titles & color-coded legend
    out.append(
        f'<text x="{ml + pw / 2:.1f}" y="{height - 28}" font-family="sans-serif" font-size="11" '
        f'font-weight="bold" fill="{p["text"]}" text-anchor="middle">{html.escape(x_label)}</text>'
    )
    out.append(
        f'<text x="16" y="{mt + ph / 2:.1f}" font-family="sans-serif" font-size="11" font-weight="bold" '
        f'fill="{p["text"]}" text-anchor="middle" transform="rotate(-90 16,{mt + ph / 2:.1f})">{html.escape(y_label)}</text>'
    )
    # Compact SVG swatch legend row under title
    ly = 42
    lx = 18.0
    legend_items: list[tuple[str, str, str, str]] = [
        ("circle", p["success"], p["bg"], "Pose Agree"),
        ("circle", p["primary"], p["bg"], "QED ≥ 0.55"),
        ("circle", p["secondary"], p["bg"], "Other"),
        ("circle", p["panel"], p["accent"], "PAINS/Brenk"),
    ]
    if x_key == "logp" and y_key == "pki":
        legend_items.append(("rect", p["sweet"], p["primary"], "Sweet Spot"))
    for shape, fill_c, stroke_c, lbl_t in legend_items:
        if shape == "rect":
            out.append(f'<rect x="{lx:.1f}" y="{ly - 8:.1f}" width="10" height="9" rx="2" fill="{fill_c}" stroke="{stroke_c}" stroke-width="0.9"/>')
        else:
            sw_l = "1.8" if stroke_c == p["accent"] else "1.0"
            out.append(f'<circle cx="{lx + 5:.1f}" cy="{ly - 3.5:.1f}" r="4.2" fill="{fill_c}" stroke="{stroke_c}" stroke-width="{sw_l}"/>')
        out.append(f'<text x="{lx + 14:.1f}" y="{ly:.1f}" font-family="sans-serif" font-size="9" fill="{p["muted"]}">{html.escape(lbl_t)}</text>')
        lx += 18 + len(lbl_t) * 5.6 + 10

    if x_key == "logp" and y_key == "pki":
        guide = "Good: top-left (high cLLE ≥ 5, cLogP 0–3) · Caution: bottom-right (high cLogP, low efficiency)"
    elif y_key == "affinity_kcal":
        guide = "Good: lower Y (more negative kcal/mol) with green Pose Agree · Caution: alert borders"
    else:
        guide = f"Good: higher {y_label} with green Pose Agree (≤ 2 Å) · Caution: alert borders (PAINS/Brenk)"
    out.append(
        f'<text x="{width / 2:.1f}" y="{height - 10}" font-family="sans-serif" font-size="8.8" '
        f'fill="{p["muted"]}" text-anchor="middle">{html.escape(guide)}</text>'
    )
    out.append("</svg>")
    return "".join(out)


def render_engine_correlation_svg(
    records: list[dict[str, Any]],
    engine_x: str | None = None,
    engine_y: str | None = None,
    *,
    theme: str = "light",
    width: int = 560,
    height: int = 340,
) -> str:
    """Render Engine X vs Y correlation scatter (multi-engine) or Top-12 score bar chart (single-engine)."""
    p = _palette(theme)
    all_engines: list[str] = []
    for r in records:
        for eng in (r.get("engine_affinities") or {}):
            if eng not in all_engines:
                all_engines.append(eng)

    if len(all_engines) >= 2:
        ex = engine_x if (engine_x in all_engines) else all_engines[0]
        ey = engine_y if (engine_y in all_engines and engine_y != ex) else next(e for e in all_engines if e != ex)
        title = f"Engine Correlation: {ex} vs {ey}"
        pts = [
            r for r in records
            if ex in (r.get("engine_affinities") or {}) and ey in (r.get("engine_affinities") or {})
        ]
        if not pts:
            return _empty_svg(title, "No ligands completed on both selected engines.", theme, width, height)

        ml, mr, mt, mb = 60, 26, 56, 62
        pw = width - ml - mr
        ph = height - mt - mb
        xs = [float(r["engine_affinities"][ex]) for r in pts]
        ys = [float(r["engine_affinities"][ey]) for r in pts]
        x_min, x_max = _nice_range(xs)
        y_min, y_max = _nice_range(ys)

        def _sx(v: float) -> float:
            return ml + ((v - x_min) / max(1e-9, x_max - x_min)) * pw

        def _sy(v: float) -> float:
            return mt + ph - ((v - y_min) / max(1e-9, y_max - y_min)) * ph

        r_val = _pearson(xs, ys)
        rho_val = _spearman(xs, ys)
        stat_txt = (
            f"r = {r_val:.2f} | ρ = {rho_val:.2f}"
            if (r_val is not None and rho_val is not None)
            else f"n = {len(pts)}"
        )

        out = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
            f'<text x="18" y="25" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
            f'<text x="{width - mr}" y="25" font-family="sans-serif" font-size="10" font-weight="bold" fill="{p["primary"]}" text-anchor="end">{html.escape(stat_txt)}</text>',
            f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="{p["panel"]}" stroke="{p["border"]}" stroke-width="1"/>',
        ]
        for i in range(5):
            frac = i / 4.0
            gx = ml + frac * pw
            gy = mt + ph - frac * ph
            xv = x_min + frac * (x_max - x_min)
            yv = y_min + frac * (y_max - y_min)
            out.append(f'<line x1="{gx:.1f}" y1="{mt}" x2="{gx:.1f}" y2="{mt + ph}" stroke="{p["grid"]}" stroke-width="1"/>')
            out.append(f'<line x1="{ml}" y1="{gy:.1f}" x2="{ml + pw}" y2="{gy:.1f}" stroke="{p["grid"]}" stroke-width="1"/>')
            out.append(f'<text x="{gx:.1f}" y="{mt + ph + 16}" font-family="sans-serif" font-size="10" fill="{p["muted"]}" text-anchor="middle">{xv:.1f}</text>')
            out.append(f'<text x="{ml - 8}" y="{gy + 3:.1f}" font-family="sans-serif" font-size="10" fill="{p["muted"]}" text-anchor="end">{yv:.1f}</text>')

        # Regression line
        if len(xs) >= 2:
            mx = sum(xs) / len(xs)
            my = sum(ys) / len(ys)
            denom = sum((x - mx) ** 2 for x in xs)
            if denom > 1e-9:
                slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
                intercept = my - slope * mx
                ly1 = slope * x_min + intercept
                ly2 = slope * x_max + intercept
                out.append(
                    f'<line x1="{_sx(x_min):.1f}" y1="{max(mt, min(mt + ph, _sy(ly1))):.1f}" '
                    f'x2="{_sx(x_max):.1f}" y2="{max(mt, min(mt + ph, _sy(ly2))):.1f}" '
                    f'stroke="{p["primary"]}" stroke-width="1.5" stroke-dasharray="5,4"/>'
                )

        for r in pts:
            vx = float(r["engine_affinities"][ex])
            vy = float(r["engine_affinities"][ey])
            col = p["success"] if r.get("high_pose_agreement", r.get("high_confidence")) else p["accent"]
            pr = r.get("pose_agreement_rmsd")
            tip = f"{r['name']} | {ex}={vx:.2f}, {ey}={vy:.2f}" + (f" | RMSD={pr:.2f} Å" if pr is not None else "")
            out.append(
                f'<circle cx="{_sx(vx):.1f}" cy="{_sy(vy):.1f}" r="5.5" fill="{col}" stroke="{p["bg"]}" stroke-width="1.2">'
                f"<title>{html.escape(tip)}</title></circle>"
            )

        out.append(
            f'<text x="{ml + pw / 2:.1f}" y="{height - 28}" font-family="sans-serif" font-size="11" font-weight="bold" fill="{p["text"]}" text-anchor="middle">{html.escape(ex)} (kcal/mol)</text>'
        )
        out.append(
            f'<text x="16" y="{mt + ph / 2:.1f}" font-family="sans-serif" font-size="11" font-weight="bold" fill="{p["text"]}" text-anchor="middle" transform="rotate(-90 16,{mt + ph / 2:.1f})">{html.escape(ey)} (kcal/mol)</text>'
        )
        out.append(
            f'<circle cx="23" cy="39" r="4.2" fill="{p["success"]}"/>'
            f'<text x="32" y="42" font-family="sans-serif" font-size="9" fill="{p["muted"]}">Pose Agree (≤ 2 Å)</text>'
            f'<circle cx="136" cy="39" r="4.2" fill="{p["accent"]}"/>'
            f'<text x="145" y="42" font-family="sans-serif" font-size="9" fill="{p["muted"]}">Disagree (&gt; 2 Å)</text>'
            f'<line x1="238" y1="39" x2="256" y2="39" stroke="{p["primary"]}" stroke-width="1.5" stroke-dasharray="4,3"/>'
            f'<text x="261" y="42" font-family="sans-serif" font-size="9" fill="{p["muted"]}">Linear fit</text>'
        )
        out.append(
            f'<text x="{width / 2:.1f}" y="{height - 10}" font-family="sans-serif" font-size="8.8" fill="{p["muted"]}" text-anchor="middle">'
            f'Good: bottom-left green (strong score + engines agree) · Caution: amber outliers (inspect pose)</text>'
        )
        out.append("</svg>")
        return "".join(out)

    # Single-engine Top-12 horizontal bar chart
    has_cnn = any(r.get("cnn_vs") is not None for r in records)
    metric_key = "cnn_vs" if has_cnn else "affinity_kcal"
    metric_label = "CNN_VS" if has_cnn else "Binding Affinity (kcal/mol)"
    title = f"Top Ranked Ligands ({metric_label})"
    scored = [r for r in records if r.get(metric_key) is not None][:12]
    if not scored:
        return _empty_svg(title, "Run docking to populate top-ligand ranking chart.", theme, width, height)

    ml, mr, mt, mb = 128, 56, 54, 34
    pw = width - ml - mr
    ph = height - mt - mb
    vals = [float(r[metric_key]) if has_cnn else abs(float(r[metric_key])) for r in scored]
    max_v = max(vals) if vals else 1.0
    max_v = max(1e-6, max_v)
    row_h = ph / max(1, len(scored))
    bar_h = max(8.0, min(20.0, row_h * 0.68))

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="18" y="25" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
        f'<rect x="18" y="34" width="10" height="8" rx="2" fill="{p["primary"]}"/>'
        f'<text x="32" y="42" font-family="sans-serif" font-size="9" fill="{p["muted"]}">Top 3</text>'
        f'<rect x="74" y="34" width="10" height="8" rx="2" fill="{p["secondary"]}"/>'
        f'<text x="88" y="42" font-family="sans-serif" font-size="9" fill="{p["muted"]}">Rank 4–12</text>',
    ]
    for idx, (r, mag) in enumerate(zip(scored, vals)):
        ry = mt + idx * row_h + (row_h - bar_h) / 2.0
        bw = (mag / max_v) * pw
        col = p["primary"] if idx < 3 else p["secondary"]
        lbl = html.escape(str(r["name"])[:16])
        raw_v = float(r[metric_key])
        tip = f"{r['name']} | {metric_label}={raw_v:.2f}" + (f" | LE={r['le']:.2f}" if r.get("le") is not None else "")
        out.append(
            f'<text x="{ml - 8}" y="{ry + bar_h * 0.72:.1f}" font-family="sans-serif" font-size="10" fill="{p["text"]}" text-anchor="end">{lbl}</text>'
        )
        out.append(
            f'<rect x="{ml}" y="{ry:.1f}" width="{max(2.0, bw):.1f}" height="{bar_h:.1f}" rx="3" fill="{col}">'
            f"<title>{html.escape(tip)}</title></rect>"
        )
        out.append(
            f'<text x="{ml + bw + 6:.1f}" y="{ry + bar_h * 0.72:.1f}" font-family="sans-serif" font-size="9.5" fill="{p["muted"]}">{raw_v:.2f}</text>'
        )
    bar_guide = (
        "Good: higher CNN_VS with Pose Audit PASS · Caution: high strain or failed contacts"
        if has_cnn
        else "Good: more negative kcal/mol with low strain &amp; Pose Audit PASS"
    )
    out.append(
        f'<text x="{width / 2:.1f}" y="{height - 10}" font-family="sans-serif" font-size="8.8" fill="{p["muted"]}" text-anchor="middle">{bar_guide}</text>'
    )
    out.append("</svg>")
    return "".join(out)


def render_descriptor_distribution_svg(
    records: list[dict[str, Any]],
    *,
    theme: str = "light",
    width: int = 560,
    height: int = 340,
) -> str:
    """Render a 2x2 descriptor histogram dashboard (MW, cLogP, QED, Fsp3) with MedChem cutoffs."""
    p = _palette(theme)
    title = "MedChem Descriptor Distributions"
    if not records:
        return _empty_svg(title, "No ligand descriptors available yet.", theme, width, height)

    panels = [
        ("mw", "MW (Da)", 500.0, (100.0, 700.0), p["secondary"], True),
        ("logp", "cLogP", 5.0, (-1.0, 7.0), p["primary"], True),
        ("qed", "QED", 0.50, (0.0, 1.0), p["success"], False),
        ("fsp3", "Fsp3", 0.30, (0.0, 1.0), p["accent"], False),
    ]

    pains_total = sum(1 for r in records if (r.get("pains_count", 0) or 0) > 0)
    brenk_total = sum(1 for r in records if (r.get("brenk_count", 0) or 0) > 0)

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="18" y="25" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
        f'<text x="{width - 18}" y="25" font-family="sans-serif" font-size="9.5" fill="{p["accent"]}" text-anchor="end">PAINS: {pains_total}  |  Brenk: {brenk_total}</text>',
    ]

    gap_x, gap_y = 22, 18
    top_y, bot_pad, side_pad = 40, 28, 20
    cw = (width - side_pad * 2 - gap_x) / 2.0
    ch = (height - top_y - bot_pad - gap_y) / 2.0
    nbins = 8

    for idx, (key, label, cutoff, (d_lo, d_hi), bar_color, lower_is_good) in enumerate(panels):
        col = idx % 2
        row = idx // 2
        ox = side_pad + col * (cw + gap_x)
        oy = top_y + row * (ch + gap_y)
        vals = [float(r[key]) for r in records if r.get(key) is not None]

        out.append(f'<rect x="{ox:.1f}" y="{oy:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="5" fill="{p["panel"]}" stroke="{p["border"]}" stroke-width="1"/>')
        out.append(f'<text x="{ox + 10:.1f}" y="{oy + 16:.1f}" font-family="sans-serif" font-size="10.5" font-weight="bold" fill="{p["text"]}">{html.escape(label)}</text>')
        if not vals:
            out.append(f'<text x="{ox + cw / 2:.1f}" y="{oy + ch / 2 + 4:.1f}" font-family="sans-serif" font-size="10" fill="{p["muted"]}" text-anchor="middle">No data</text>')
            continue

        lo = min(d_lo, min(vals))
        hi = max(d_hi, max(vals))
        span = max(1e-6, hi - lo)
        bins = [0] * nbins
        for v in vals:
            bi = int(((v - lo) / span) * (nbins - 1))
            bins[max(0, min(nbins - 1, bi))] += 1
        max_b = max(1, max(bins))

        plot_x = ox + 12
        plot_y = oy + 24
        plot_w = cw - 24
        plot_h = ch - 44
        bw = plot_w / nbins

        cut_x = plot_x + ((cutoff - lo) / span) * plot_w
        if plot_x <= cut_x <= plot_x + plot_w:
            fav_x = plot_x if lower_is_good else cut_x
            fav_w = (cut_x - plot_x) if lower_is_good else (plot_x + plot_w - cut_x)
            out.append(
                f'<rect x="{fav_x:.1f}" y="{plot_y:.1f}" width="{max(0.0, fav_w):.1f}" height="{plot_h:.1f}" '
                f'fill="{p["sweet"]}" fill-opacity="0.35"/>'
            )

        for b_idx, cnt in enumerate(bins):
            bh = (cnt / max_b) * plot_h
            bx = plot_x + b_idx * bw + 1.5
            by = plot_y + plot_h - bh
            if cnt > 0:
                out.append(
                    f'<rect x="{bx:.1f}" y="{by:.1f}" width="{max(2.0, bw - 3):.1f}" height="{bh:.1f}" rx="2" fill="{bar_color}">'
                    f"<title>{label}: {cnt} ligand(s)</title></rect>"
                )

        # Cutoff dashed vertical line
        if plot_x <= cut_x <= plot_x + plot_w:
            out.append(
                f'<line x1="{cut_x:.1f}" y1="{plot_y:.1f}" x2="{cut_x:.1f}" y2="{plot_y + plot_h:.1f}" '
                f'stroke="{p["danger"]}" stroke-width="1.2" stroke-dasharray="3,3"/>'
            )

        dir_sym = "≤" if lower_is_good else "≥"
        out.append(f'<text x="{plot_x:.1f}" y="{oy + ch - 7:.1f}" font-family="sans-serif" font-size="8.5" fill="{p["muted"]}">{_fmt_num(lo, span)}</text>')
        out.append(f'<text x="{plot_x + plot_w:.1f}" y="{oy + ch - 7:.1f}" font-family="sans-serif" font-size="8.5" fill="{p["muted"]}" text-anchor="end">{_fmt_num(hi, span)}</text>')
        out.append(f'<text x="{ox + cw - 10:.1f}" y="{oy + 16:.1f}" font-family="sans-serif" font-size="8.8" fill="{p["success"]}" text-anchor="end">Good {dir_sym} {_fmt_num(cutoff, span)}</text>')

    out.append(
        f'<text x="{width / 2:.1f}" y="{height - 10}" font-family="sans-serif" font-size="8.8" fill="{p["muted"]}" text-anchor="middle">'
        f'Red dashed = MedChem cutoff · Green zone = favorable (MW/cLogP left; QED/Fsp3 right)</text>'
    )
    out.append("</svg>")
    return "".join(out)


def render_hotspot_bar_svg(
    reports: list[PLIPReport],
    *,
    top_n: int = 12,
    theme: str = "light",
    width: int = 560,
    height: int = 340,
) -> str:
    """Render top PLIP interacting residues ranked by ligand contact frequency (%)."""
    title = "Binding-Site Interaction Hotspots"
    freqs = compute_residue_frequencies(reports)[:top_n]
    if not freqs:
        return _empty_svg(title, "Run PLIP (Step 8) to view residue contact hotspots.", theme, width, height)

    p = _palette(theme)
    ic = INTERACTION_SVG_COLORS["dark" if str(theme).lower() == "dark" else "light"]
    kind_labels = {
        "hbond": "H-Bond",
        "hydrophobic": "Hydrophobic",
        "pi_stack": "π-Stack",
        "pi_cation": "π-Cation",
        "salt_bridge": "Salt Bridge",
        "water_bridge": "Water Bridge",
        "halogen": "Halogen",
        "metal": "Metal",
    }
    present_kinds: list[str] = []
    for row in freqs:
        k = str(row["kind"])
        if k not in present_kinds and k in ic:
            present_kinds.append(k)

    ml, mr, mt, mb = 148, 56, 54, 34
    pw = width - ml - mr
    ph = height - mt - mb
    row_h = ph / max(1, len(freqs))
    bar_h = max(8.0, min(20.0, row_h * 0.68))

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="18" y="25" font-family="sans-serif" font-size="13" font-weight="bold" fill="{p["text"]}">{html.escape(title)}</text>',
        f'<text x="{width - 18}" y="25" font-family="sans-serif" font-size="9.5" fill="{p["muted"]}" text-anchor="end">{len(reports)} PLIP report(s)</text>',
    ]
    lx = 18.0
    for k in present_kinds[:6]:
        lbl_k = kind_labels.get(k, k)
        out.append(f'<rect x="{lx:.1f}" y="34" width="10" height="8" rx="2" fill="{ic[k]}"/>')
        out.append(f'<text x="{lx + 14:.1f}" y="42" font-family="sans-serif" font-size="8.8" fill="{p["muted"]}">{html.escape(lbl_k)}</text>')
        lx += 16 + len(lbl_k) * 5.2 + 10
    for idx, row in enumerate(freqs):
        ry = mt + idx * row_h + (row_h - bar_h) / 2.0
        pct = float(row["frequency_pct"])
        bw = (min(100.0, max(0.0, pct)) / 100.0) * pw
        kind = str(row["kind"])
        col = ic.get(kind, p["primary"])
        label = html.escape(f"{row['residue']}_{row['chain']} ({kind[:5]})")
        tip = f"{row['fingerprint_key']} — {pct:.1f}% ({row['ligand_count']} / {len(reports)} reports)"
        out.append(
            f'<text x="{ml - 8}" y="{ry + bar_h * 0.72:.1f}" font-family="monospace" font-size="9.5" fill="{p["text"]}" text-anchor="end">{label}</text>'
        )
        out.append(
            f'<rect x="{ml}" y="{ry:.1f}" width="{max(2.0, bw):.1f}" height="{bar_h:.1f}" rx="3" fill="{col}">'
            f"<title>{html.escape(tip)}</title></rect>"
        )
        out.append(
            f'<text x="{ml + bw + 6:.1f}" y="{ry + bar_h * 0.72:.1f}" font-family="sans-serif" font-size="9.5" fill="{p["muted"]}">{pct:.0f}%</text>'
        )
    out.append(
        f'<text x="{width / 2:.1f}" y="{height - 10}" font-family="sans-serif" font-size="8.8" fill="{p["muted"]}" text-anchor="middle">'
        f'Good: high % indicates a conserved binding-site anchor across the ligand series</text>'
    )
    out.append("</svg>")
    return "".join(out)


def export_sar_chart_svg(svg_xml: str, output_path: Path | str) -> Path:
    """Persist an SVG chart XML string to disk."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg_xml, encoding="utf-8")
    return out
