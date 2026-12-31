"""Publication-ready tables (CSV, JSON, Markdown, LaTeX) and SVG figures for CarbonDock benchmarks."""

from __future__ import annotations

import csv
from html import escape
import json
import math
from pathlib import Path
import statistics
from typing import Any


ENGINE_ORDER: tuple[str, ...] = (
    "AutoDock Vina",
    "Smina",
    "GNINA",
    "AutoDock4",
    "AutoDockZn",
    "Consensus ECR",
    "Tier-Higher (CNN+Refine)",
)

# Colorblind-safe Pine-Emerald + Okabe-Ito publication palette (no rgba())
_C_BG = "#FFFFFF"
_C_TEXT = "#181C1E"
_C_MUTED = "#55606B"
_C_GRID = "#E2E8F0"
_C_AXIS = "#94A3B8"
_C_TOP1 = "#167E73"
_C_TOPN = "#3EAEDE"
_C_AUDIT = "#0284C7"
_C_PB = "#D97706"
_C_OK = "#16A34A"
_C_WARN = "#D97706"
_C_ERR = "#DC2626"
_C_NEUTRAL = "#64748B"


def _pct(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return round(100.0 * num / den, 1)


def _fmt_num(val: Any, fmt: str = ".2f", suffix: str = "") -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return "—"
    return f"{float(val):{fmt}}{suffix}"


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def summarize_benchmark_rows(
    rows: list[dict[str, Any]],
    agreement_rows: list[dict[str, Any]],
    cache_rows: list[dict[str, Any]],
    *,
    rmsd_cutoff: float = 2.0,
) -> dict[str, Any]:
    """Compute per-engine metrics, 2x2 agreement-vs-accuracy calibration, and cache speedup."""
    seen_engines: list[str] = []
    for e in ENGINE_ORDER:
        if any(r.get("engine") == e for r in rows):
            seen_engines.append(e)
    for r in rows:
        eng = str(r.get("engine") or "")
        if eng and eng not in seen_engines:
            seen_engines.append(eng)

    by_engine: list[dict[str, Any]] = []
    for eng in seen_engines:
        sub = [r for r in rows if r.get("engine") == eng]
        completed = [r for r in sub if r.get("status", "ok") == "ok"]
        top1_vals = sorted(float(r["rmsd_top1"]) for r in completed if r.get("rmsd_top1") is not None)
        best_vals = sorted(float(r["rmsd_best"]) for r in completed if r.get("rmsd_best") is not None)
        strains = sorted(float(r["strain_kcal"]) for r in completed if r.get("strain_kcal") is not None)
        runtimes = [float(r["runtime_s"]) for r in completed if r.get("runtime_s") is not None]

        top1_pass = sum(1 for v in top1_vals if v <= rmsd_cutoff)
        best_pass = sum(1 for v in best_vals if v <= rmsd_cutoff)
        aud_consistent = sum(1 for r in completed if str(r.get("audit_status") or "") == "Evidence Consistent")
        aud_failed = sum(1 for r in completed if str(r.get("audit_status") or "") == "QC Failed")
        aud_non_failed = len(completed) - aud_failed
        bo_ok = sum(1 for r in completed if r.get("bond_order_preserved") is True)

        pb_eval = [r for r in completed if str(r.get("posebusters_status") or "") in {"passed", "failed"}]
        pb_pass = sum(1 for r in pb_eval if str(r.get("posebusters_status") or "") == "passed")

        iqr = round(_quantile(top1_vals, 0.75) - _quantile(top1_vals, 0.25), 3) if len(top1_vals) >= 2 else (0.0 if top1_vals else None)
        by_engine.append(
            {
                "engine": eng,
                "n_entries": len(sub),
                "n_completed": len(completed),
                "top1_success_n": top1_pass,
                "top1_success_pct": _pct(top1_pass, len(top1_vals)),
                "topn_success_n": best_pass,
                "topn_success_pct": _pct(best_pass, len(best_vals)),
                "median_rmsd_top1": round(statistics.median(top1_vals), 3) if top1_vals else None,
                "iqr_rmsd_top1": iqr,
                "mean_rmsd_top1": round(statistics.mean(top1_vals), 3) if top1_vals else None,
                "audit_consistent_pct": _pct(aud_consistent, len(completed)),
                "audit_non_failed_pct": _pct(aud_non_failed, len(completed)),
                "audit_failed_pct": _pct(aud_failed, len(completed)),
                "bond_order_preserved_pct": _pct(bo_ok, len(completed)),
                "posebusters_evaluated": len(pb_eval),
                "posebusters_passed": pb_pass,
                "posebusters_pass_pct": _pct(pb_pass, len(pb_eval)),
                "median_strain_kcal": round(statistics.median(strains), 2) if strains else None,
                "mean_runtime_s": round(statistics.mean(runtimes), 2) if runtimes else None,
            }
        )

    # 2x2 cross-engine agreement vs. redock accuracy
    counts = {
        "agreed_accurate": 0,
        "agreed_wrong": 0,
        "disagreed_one_accurate": 0,
        "disagreed_both_wrong": 0,
    }
    for ar in agreement_rows:
        cat = str(ar.get("category") or "")
        if cat in counts:
            counts[cat] += 1
    n_pairs = sum(counts.values())
    n_agreed = counts["agreed_accurate"] + counts["agreed_wrong"]
    agreement_summary = {
        "n_pairs": n_pairs,
        **counts,
        "n_agreed": n_agreed,
        "agreement_rate_pct": _pct(n_agreed, n_pairs),
        "agreement_precision_pct": _pct(counts["agreed_accurate"], n_agreed),
        "false_consensus_rate_pct": _pct(counts["agreed_wrong"], n_agreed),
    }

    # SHA-256 cache speedup
    cold_vals = [float(c["cold_dock_s"]) for c in cache_rows if c.get("cold_dock_s") is not None]
    warm_vals = [float(c["warm_dock_s"]) for c in cache_rows if c.get("warm_dock_s") is not None]
    total_hits = sum(int(c.get("warm_cache_hits") or 0) for c in cache_rows)
    total_jobs = sum(int(c.get("total_engine_jobs") or 0) for c in cache_rows)
    total_cold = sum(cold_vals)
    total_warm = sum(warm_vals)
    cache_summary = {
        "entries_tested": len(cache_rows),
        "total_cold_s": round(total_cold, 3),
        "total_warm_s": round(total_warm, 3),
        "mean_cold_s": round(statistics.mean(cold_vals), 3) if cold_vals else None,
        "mean_warm_s": round(statistics.mean(warm_vals), 3) if warm_vals else None,
        "total_cache_hits": total_hits,
        "total_engine_jobs": total_jobs,
        "hit_rate_pct": _pct(total_hits, total_jobs),
        "speedup_x": round(total_cold / max(total_warm, 1e-4), 1) if (cold_vals and warm_vals) else None,
    }

    return {
        "rmsd_cutoff": rmsd_cutoff,
        "summary_by_engine": by_engine,
        "agreement_vs_accuracy": agreement_summary,
        "cache_speedup": cache_summary,
    }


def _svg_header(w: int, h: int, title: str, subtitle: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        f'<rect width="{w}" height="{h}" fill="{_C_BG}"/>',
        f'<text x="28" y="30" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="15" font-weight="700">{escape(title)}</text>',
        f'<text x="28" y="48" fill="{_C_MUTED}" font-family="IBM Plex Sans, sans-serif" font-size="11">{escape(subtitle)}</text>',
    ]


def render_redock_success_svg(summary: dict[str, Any]) -> str:
    """Grouped bar chart of Top-1, Best-of-N, Pose Audit non-failed, and PoseBusters pass rates."""
    engines = summary["summary_by_engine"]
    cutoff = summary.get("rmsd_cutoff", 2.0)
    w, h = 860, 390
    pad_l, pad_r, pad_t, pad_b = 58, 28, 84, 78
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    lines = _svg_header(
        w, h,
        "Redocking Success, 5-Layer Pose Audit & PoseBusters Pass Rate",
        f"Heavy-atom symmetry-corrected RMSD threshold ≤ {cutoff:.1f} Å · Higher is better",
    )

    # Legend
    legend = [
        (f"Top-1 ≤ {cutoff:.1f} Å", _C_TOP1),
        (f"Best-of-N ≤ {cutoff:.1f} Å", _C_TOPN),
        ("Audit Non-Failed", _C_AUDIT),
        ("PoseBusters Pass", _C_PB),
    ]
    lx = 28
    for lbl, col in legend:
        lines.append(f'<rect x="{lx}" y="60" width="11" height="11" rx="2" fill="{col}"/>')
        lines.append(f'<text x="{lx + 16}" y="70" fill="{_C_MUTED}" font-family="IBM Plex Sans, sans-serif" font-size="10.5">{escape(lbl)}</text>')
        lx += 165

    # Y grid
    for tick in (0, 25, 50, 75, 100):
        y = pad_t + ph - (tick / 100.0) * ph
        lines.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + pw}" y2="{y:.1f}" stroke="{_C_GRID}" stroke-width="1"/>')
        lines.append(f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" fill="{_C_MUTED}" font-family="IBM Plex Mono, monospace" font-size="10">{tick}%</text>')
    lines.append(f'<line x1="{pad_l}" y1="{pad_t + ph}" x2="{pad_l + pw}" y2="{pad_t + ph}" stroke="{_C_AXIS}" stroke-width="1.2"/>')

    if engines:
        group_w = pw / len(engines)
        bar_w = min(28.0, (group_w * 0.72) / 4.0)
        gap = 4.0
        for idx, e in enumerate(engines):
            cx = pad_l + group_w * (idx + 0.5)
            metrics = [
                (e["top1_success_pct"], _C_TOP1),
                (e["topn_success_pct"], _C_TOPN),
                (e["audit_non_failed_pct"], _C_AUDIT),
                (e["posebusters_pass_pct"], _C_PB),
            ]
            total_bw = 4 * bar_w + 3 * gap
            start_x = cx - total_bw / 2.0
            for m_i, (val, col) in enumerate(metrics):
                bx = start_x + m_i * (bar_w + gap)
                if val is None:
                    lines.append(f'<text x="{bx + bar_w / 2:.1f}" y="{pad_t + ph - 4:.1f}" text-anchor="end" fill="{_C_NEUTRAL}" font-family="IBM Plex Mono, monospace" font-size="8.5" transform="rotate(-90 {bx + bar_w / 2:.1f} {pad_t + ph - 4:.1f})">n/a</text>')
                    continue
                bh = max(1.5, (float(val) / 100.0) * ph)
                by = pad_t + ph - bh
                lines.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="2" fill="{col}"/>')
                lines.append(f'<text x="{bx + bar_w / 2:.1f}" y="{by - 4:.1f}" text-anchor="middle" fill="{_C_TEXT}" font-family="IBM Plex Mono, monospace" font-size="8.5">{float(val):.0f}</text>')
            lines.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 18:.1f}" text-anchor="middle" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="11" font-weight="600">{escape(e["engine"])}</text>')
            lines.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 33:.1f}" text-anchor="middle" fill="{_C_MUTED}" font-family="IBM Plex Mono, monospace" font-size="9.5">n={e["n_completed"]}</text>')

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_rmsd_distribution_svg(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    """Per-engine Top-1 heavy-atom RMSD strip plot with median marker and 2.0 A Redock Gate line."""
    engines = [e["engine"] for e in summary["summary_by_engine"]]
    cutoff = float(summary.get("rmsd_cutoff", 2.0))
    all_rmsds = [float(r["rmsd_top1"]) for r in rows if r.get("rmsd_top1") is not None and r.get("status", "ok") == "ok"]
    y_max = max(6.0, math.ceil(max(all_rmsds, default=4.0) + 0.5))

    w, h = 860, 380
    pad_l, pad_r, pad_t, pad_b = 58, 28, 72, 64
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    lines = _svg_header(
        w, h,
        "Top-1 Redocking RMSD Distribution Across Engines",
        f"Points = individual complexes · Diamond = median · Dashed line = {cutoff:.1f} Å Redock Gate",
    )

    def _y(v: float) -> float:
        return pad_t + ph - (min(max(v, 0.0), y_max) / y_max) * ph

    step = 1.0 if y_max <= 8.0 else 2.0
    t = 0.0
    while t <= y_max + 1e-6:
        yy = _y(t)
        lines.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{pad_l + pw}" y2="{yy:.1f}" stroke="{_C_GRID}" stroke-width="1"/>')
        lines.append(f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" fill="{_C_MUTED}" font-family="IBM Plex Mono, monospace" font-size="10">{t:.0f} Å</text>')
        t += step

    gy = _y(cutoff)
    lines.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{pad_l + pw}" y2="{gy:.1f}" stroke="{_C_ERR}" stroke-width="1.4" stroke-dasharray="6 4"/>')
    lines.append(f'<text x="{pad_l + pw - 4}" y="{gy - 6:.1f}" text-anchor="end" fill="{_C_ERR}" font-family="IBM Plex Sans, sans-serif" font-size="9.5" font-weight="600">Redock Gate ({cutoff:.1f} Å)</text>')
    lines.append(f'<line x1="{pad_l}" y1="{pad_t + ph}" x2="{pad_l + pw}" y2="{pad_t + ph}" stroke="{_C_AXIS}" stroke-width="1.2"/>')

    if engines:
        gw = pw / len(engines)
        for idx, eng in enumerate(engines):
            cx = pad_l + gw * (idx + 0.5)
            vals = sorted(float(r["rmsd_top1"]) for r in rows if r.get("engine") == eng and r.get("rmsd_top1") is not None and r.get("status", "ok") == "ok")
            if vals:
                q1, q3 = _quantile(vals, 0.25), _quantile(vals, 0.75)
                med = statistics.median(vals)
                lines.append(f'<line x1="{cx:.1f}" y1="{_y(q1):.1f}" x2="{cx:.1f}" y2="{_y(q3):.1f}" stroke="{_C_TOP1}" stroke-width="2.5"/>')
                for j, val in enumerate(vals):
                    jx = cx + ((j % 5) - 2) * 5.0 if len(vals) > 1 else cx
                    col = _C_OK if val <= cutoff else _C_WARN
                    lines.append(f'<circle cx="{jx:.1f}" cy="{_y(val):.1f}" r="4.2" fill="{col}" stroke="#FFFFFF" stroke-width="1"/>')
                my = _y(med)
                lines.append(f'<polygon points="{cx:.1f},{my - 6:.1f} {cx + 6:.1f},{my:.1f} {cx:.1f},{my + 6:.1f} {cx - 6:.1f},{my:.1f}" fill="{_C_TEXT}" stroke="#FFFFFF" stroke-width="1"/>')
                lines.append(f'<text x="{cx + 12:.1f}" y="{my + 3.5:.1f}" fill="{_C_TEXT}" font-family="IBM Plex Mono, monospace" font-size="9.5">{med:.2f} Å</text>')
            lines.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 20:.1f}" text-anchor="middle" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="11" font-weight="600">{escape(eng)}</text>')

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_agreement_and_cache_svg(summary: dict[str, Any]) -> str:
    """Two-panel publication figure: Pose Agreement vs. Accuracy (left) & SHA-256 Cache Speedup (right)."""
    ag = summary["agreement_vs_accuracy"]
    cs = summary["cache_speedup"]
    w, h = 880, 350
    lines = _svg_header(
        w, h,
        "Cross-Engine Pose Agreement vs. Accuracy & SHA-256 Cache Speedup",
        "High Pose Agreement (≤ 2.0 Å) does not guarantee accuracy — false consensus pairs are shown separately",
    )

    # Left panel: 2x2 calibration horizontal bars
    lp_x, lp_y, lp_w, lp_h = 34, 82, 410, 232
    lines.append(f'<rect x="{lp_x}" y="{lp_y}" width="{lp_w}" height="{lp_h}" rx="6" fill="#F8FAFC" stroke="{_C_GRID}"/>')
    lines.append(f'<text x="{lp_x + 14}" y="{lp_y + 22}" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="12" font-weight="700">Pose Agreement vs. Crystal Accuracy (n={ag["n_pairs"]} pairs)</text>')
    cats = [
        ("Agreed & Both Accurate", ag["agreed_accurate"], _C_OK),
        ("Agreed & Both Wrong*", ag["agreed_wrong"], _C_ERR),
        ("Disagreed (1 Accurate)", ag["disagreed_one_accurate"], _C_WARN),
        ("Disagreed (Both Wrong)", ag["disagreed_both_wrong"], _C_NEUTRAL),
    ]
    max_c = max(1, *(c[1] for c in cats))
    by = lp_y + 48
    for lbl, cnt, col in cats:
        bw = (cnt / max_c) * 190.0
        lines.append(f'<text x="{lp_x + 14}" y="{by + 14}" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="10.5">{escape(lbl)}</text>')
        lines.append(f'<rect x="{lp_x + 172}" y="{by + 2}" width="{max(2.0, bw) if cnt else 0:.1f}" height="16" rx="3" fill="{col}"/>')
        pct = _pct(cnt, ag["n_pairs"])
        pct_s = f"{cnt} ({pct:.0f}%)" if pct is not None else "0"
        lines.append(f'<text x="{lp_x + 178 + (bw if cnt else 0):.1f}" y="{by + 14}" fill="{_C_MUTED}" font-family="IBM Plex Mono, monospace" font-size="9.5">{escape(pct_s)}</text>')
        by += 38
    prec_txt = _fmt_num(ag["agreement_precision_pct"], ".1f", "%")
    lines.append(f'<text x="{lp_x + 14}" y="{lp_y + lp_h - 14}" fill="{_C_MUTED}" font-family="IBM Plex Sans, sans-serif" font-size="9.5">*False consensus = agreed wrong · Precision when agreeing: {prec_txt}</text>')

    # Right panel: Cold vs Warm SHA-256 cache runtime
    rp_x, rp_y, rp_w, rp_h = 468, 82, 384, 232
    lines.append(f'<rect x="{rp_x}" y="{rp_y}" width="{rp_w}" height="{rp_h}" rx="6" fill="#F8FAFC" stroke="{_C_GRID}"/>')
    lines.append(f'<text x="{rp_x + 14}" y="{rp_y + 22}" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="12" font-weight="700">SHA-256 Docking Cache Speedup</text>')
    cold_t = float(cs["total_cold_s"] or 0.0)
    warm_t = float(cs["total_warm_s"] or 0.0)
    max_t = max(cold_t, warm_t, 1e-3)
    base_y = rp_y + 186
    bar_max_h = 112.0
    for idx, (lbl, val, col) in enumerate((("Cold Run", cold_t, _C_NEUTRAL), ("Warm Cache", warm_t, _C_TOP1))):
        bx = rp_x + 68 + idx * 140
        bh = (val / max_t) * bar_max_h if cs["entries_tested"] else 0.0
        lines.append(f'<rect x="{bx}" y="{base_y - bh:.1f}" width="72" height="{max(2.0, bh) if val > 0 else 0:.1f}" rx="3" fill="{col}"/>')
        lines.append(f'<text x="{bx + 36}" y="{base_y - bh - 6:.1f}" text-anchor="middle" fill="{_C_TEXT}" font-family="IBM Plex Mono, monospace" font-size="10.5">{val:.2f} s</text>')
        lines.append(f'<text x="{bx + 36}" y="{base_y + 16}" text-anchor="middle" fill="{_C_TEXT}" font-family="IBM Plex Sans, sans-serif" font-size="10.5" font-weight="600">{lbl}</text>')
    lines.append(f'<line x1="{rp_x + 36}" y1="{base_y}" x2="{rp_x + rp_w - 36}" y2="{base_y}" stroke="{_C_AXIS}" stroke-width="1.2"/>')
    sp_txt = f"{cs['speedup_x']:.1f}×" if cs.get("speedup_x") is not None else "—"
    hr_txt = _fmt_num(cs.get("hit_rate_pct"), ".0f", "%")
    lines.append(f'<text x="{rp_x + rp_w / 2:.1f}" y="{rp_y + lp_h - 14}" text-anchor="middle" fill="{_C_TOP1}" font-family="IBM Plex Sans, sans-serif" font-size="10.5" font-weight="700">Speedup: {sp_txt} · Hit rate: {hr_txt} ({cs["total_cache_hits"]}/{cs["total_engine_jobs"]} jobs)</text>')

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_markdown_report(summary: dict[str, Any], metadata: dict[str, Any] | None = None) -> str:
    """Generate a publication-ready Markdown summary table + analysis."""
    meta = metadata or {}
    cutoff = summary.get("rmsd_cutoff", 2.0)
    settings_parts = [
        f"`exhaustiveness = {meta.get('exhaustiveness', '—')}`",
        f"`seed = {meta.get('seed', '—')}`",
    ]
    if meta.get("gnina_cnn_model"):
        dev = "CPU" if meta.get("gnina_no_gpu") else "GPU/auto"
        settings_parts.append(f"`gnina_cnn = {meta['gnina_cnn_model']} ({dev})`")
    if meta.get("ad4_runs") is not None:
        settings_parts.append(f"`ad4_runs = {meta['ad4_runs']}`")
    if meta.get("tier_higher"):
        th_flags: list[str] = []
        if meta.get("adaptive_exhaustiveness"):
            th_flags.append("adaptive_ex")
        if meta.get("pooled_cnn_rerank"):
            th_flags.append("pooled_cnn")
        if meta.get("refine_poses"):
            th_flags.append(f"refine({meta.get('refine_max_disp', 0.20)}Å)")
        settings_parts.append(f"`tier_higher = {'+'.join(th_flags) or 'on'}`")
    settings_parts.append(f"Redock Gate `RMSD ≤ {cutoff:.1f} Å`")
    lines = [
        "# CarbonDock Redocking, Pose Audit & Consensus Benchmark Report",
        "",
        f"- **Manifest:** `{meta.get('manifest', 'custom')}`",
        f"- **Entries evaluated:** {meta.get('n_entries', '—')}",
        f"- **Engines compared:** {', '.join(meta.get('engines', [])) or '—'}",
        f"- **Settings:** {', '.join(settings_parts)}",
        "",
        "## 1. Per-Engine Performance Summary",
        "",
        "| Engine | `n` | Top-1 ≤ 2 Å | Best-of-N ≤ 2 Å | Median RMSD (IQR) | Audit Non-Failed | PoseBusters Pass | Bond Orders | Median Strain | Mean Time |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for e in summary["summary_by_engine"]:
        iqr_s = _fmt_num(e["iqr_rmsd_top1"], ".2f")
        med_s = _fmt_num(e["median_rmsd_top1"], ".2f")
        rmsd_cell = f"{med_s} ({iqr_s}) Å" if e["median_rmsd_top1"] is not None else "—"
        pb_cell = (
            f"{e['posebusters_pass_pct']:.1f}% ({e['posebusters_passed']}/{e['posebusters_evaluated']})"
            if e["posebusters_pass_pct"] is not None
            else "skipped"
        )
        lines.append(
            f"| **{e['engine']}** | {e['n_completed']} | {_fmt_num(e['top1_success_pct'], '.1f', '%')} | "
            f"{_fmt_num(e['topn_success_pct'], '.1f', '%')} | {rmsd_cell} | "
            f"{_fmt_num(e['audit_non_failed_pct'], '.1f', '%')} | {pb_cell} | "
            f"{_fmt_num(e['bond_order_preserved_pct'], '.1f', '%')} | "
            f"{_fmt_num(e['median_strain_kcal'], '.1f', ' kcal/mol')} | "
            f"{_fmt_num(e['mean_runtime_s'], '.1f', ' s')} |"
        )

    ag = summary["agreement_vs_accuracy"]
    cs = summary["cache_speedup"]
    lines.extend(
        [
            "",
            "## 2. Cross-Engine Pose Agreement vs. Accuracy",
            "",
            "| Category | Pair Count | Share |",
            "| :--- | :---: | :---: |",
            f"| Agreed (`≤ {cutoff:.1f} Å`) & Both Accurate | {ag['agreed_accurate']} | {_fmt_num(_pct(ag['agreed_accurate'], ag['n_pairs']), '.1f', '%')} |",
            f"| Agreed (`≤ {cutoff:.1f} Å`) & Both Wrong *(false consensus)* | {ag['agreed_wrong']} | {_fmt_num(_pct(ag['agreed_wrong'], ag['n_pairs']), '.1f', '%')} |",
            f"| Disagreed & One Accurate | {ag['disagreed_one_accurate']} | {_fmt_num(_pct(ag['disagreed_one_accurate'], ag['n_pairs']), '.1f', '%')} |",
            f"| Disagreed & Both Wrong | {ag['disagreed_both_wrong']} | {_fmt_num(_pct(ag['disagreed_both_wrong'], ag['n_pairs']), '.1f', '%')} |",
            "",
            f"- **Precision when engines agree:** {_fmt_num(ag['agreement_precision_pct'], '.1f', '%')} "
            f"(false consensus rate: {_fmt_num(ag['false_consensus_rate_pct'], '.1f', '%')}).",
            "",
            "## 3. SHA-256 Docking Cache Speedup",
            "",
            "| Metric | Value |",
            "| :--- | :---: |",
            f"| Entries benchmarked | {cs['entries_tested']} |",
            f"| Total cold docking time | {cs['total_cold_s']:.3f} s |",
            f"| Total warm cache time | {cs['total_warm_s']:.3f} s |",
            f"| Cache hit rate | {_fmt_num(cs['hit_rate_pct'], '.1f', '%')} ({cs['total_cache_hits']}/{cs['total_engine_jobs']} jobs) |",
            f"| Speedup | {_fmt_num(cs['speedup_x'], '.1f', '×')} |",
            "",
            "## 4. Figures",
            "",
            "![Redocking Success and Audit](fig_redock_success_and_audit.svg)",
            "",
            "![Top-1 RMSD Distribution](fig_rmsd_distribution.svg)",
            "",
            "![Agreement vs Accuracy and Cache Speedup](fig_agreement_vs_accuracy.svg)",
        ]
    )
    if meta.get("titration_summaries"):
        lines.extend(["", "## 5. Receptor PDB2PQR / PROPKA Titration Summary", ""])
        for ts in meta["titration_summaries"]:
            lines.append(f"- **{ts.get('pdb_id', '')}:** {ts.get('summary', '')}")
    if meta.get("failed_entries"):
        lines.extend(["", "## 6. Failed / Skipped Entries", ""])
        for fe in meta["failed_entries"]:
            lines.append(f"- **{fe.get('pdb_id', '')}:** {fe.get('error', '')}")
    return "\n".join(lines) + "\n"


def render_latex_table(summary: dict[str, Any]) -> str:
    """Generate a booktabs LaTeX table ready for JCIM / J. Cheminformatics / J. Med. Chem."""
    cutoff = summary.get("rmsd_cutoff", 2.0)
    lines = [
        r"\begin{table}[htbp]",
        r"\centering",
        rf"\caption{{Multi-engine redocking accuracy (heavy-atom RMSD $\leq {cutoff:.1f}\,\text{{\AA}}$), 5-layer Pose Audit, and PoseBusters pass rates.}}",
        r"\label{tab:carbondock-benchmark}",
        r"\begin{tabular}{lccccccc}",
        r"\toprule",
        r"Engine & $n$ & Top-1 (\%) & Best-of-$N$ (\%) & Med.\ RMSD (\AA) & Audit OK (\%) & PoseBusters (\%) & Mean $t$ (s) \\",
        r"\midrule",
    ]
    for e in summary["summary_by_engine"]:
        eng = str(e["engine"]).replace("_", r"\_")
        t1 = _fmt_num(e["top1_success_pct"], ".1f")
        tn = _fmt_num(e["topn_success_pct"], ".1f")
        mr = _fmt_num(e["median_rmsd_top1"], ".2f")
        au = _fmt_num(e["audit_non_failed_pct"], ".1f")
        pb = _fmt_num(e["posebusters_pass_pct"], ".1f") if e["posebusters_pass_pct"] is not None else "—"
        rt = _fmt_num(e["mean_runtime_s"], ".1f")
        lines.append(f"{eng} & {e['n_completed']} & {t1} & {tn} & {mr} & {au} & {pb} & {rt} \\\\")
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}"])
    return "\n".join(lines) + "\n"


def export_benchmark_artifacts(
    out_dir: Path | str,
    rows: list[dict[str, Any]],
    agreement_rows: list[dict[str, Any]],
    cache_rows: list[dict[str, Any]],
    *,
    metadata: dict[str, Any] | None = None,
    rmsd_cutoff: float = 2.0,
) -> dict[str, Path]:
    """Write CSV, JSON, Markdown, LaTeX, and 3 publication SVG figures into out_dir."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize_benchmark_rows(rows, agreement_rows, cache_rows, rmsd_cutoff=rmsd_cutoff)
    payload = {
        "metadata": metadata or {},
        "summary": summary,
        "rows": rows,
        "agreement_pairs": agreement_rows,
        "cache_runs": cache_rows,
    }

    paths: dict[str, Path] = {
        "json": out / "benchmark_summary.json",
        "csv": out / "benchmark_results.csv",
        "markdown": out / "benchmark_summary.md",
        "latex": out / "benchmark_table.tex",
        "fig_success": out / "fig_redock_success_and_audit.svg",
        "fig_rmsd": out / "fig_rmsd_distribution.svg",
        "fig_agreement": out / "fig_agreement_vs_accuracy.svg",
    }
    paths["json"].write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if rows:
        fieldnames: list[str] = []
        for r in rows:
            for k in r:
                if k not in fieldnames:
                    fieldnames.append(k)
        with open(paths["csv"], "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    else:
        paths["csv"].write_text("", encoding="utf-8")
    paths["markdown"].write_text(render_markdown_report(summary, metadata=metadata), encoding="utf-8")
    paths["latex"].write_text(render_latex_table(summary), encoding="utf-8")
    paths["fig_success"].write_text(render_redock_success_svg(summary), encoding="utf-8")
    paths["fig_rmsd"].write_text(render_rmsd_distribution_svg(rows, summary), encoding="utf-8")
    paths["fig_agreement"].write_text(render_agreement_and_cache_svg(summary), encoding="utf-8")
    return paths
