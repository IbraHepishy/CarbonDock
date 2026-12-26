"""Series interaction hotspot analytics and pure-Python SVG IFP heatmap."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from carbondock.analysis.plip_export import build_interaction_fingerprint
from carbondock.analysis.plip_models import PLIPReport


def compute_residue_frequencies(reports: list[PLIPReport]) -> list[dict[str, Any]]:
    """Aggregate residue-interaction contact frequencies across a ligand series."""
    if not reports:
        return []

    total_ligands = len(reports)
    stats: dict[str, dict[str, Any]] = {}

    for rep in reports:
        seen_in_rep: set[str] = set()
        for inter in rep.all_interactions():
            key = inter.fingerprint_key
            if key not in stats:
                stats[key] = {
                    "fingerprint_key": key,
                    "residue": f"{inter.res_type}{inter.res_nr}",
                    "chain": inter.res_chain,
                    "kind": inter.kind,
                    "contact_count": 0,
                    "ligand_count": 0,
                    "frequency_pct": 0.0,
                }
            stats[key]["contact_count"] += 1
            if key not in seen_in_rep:
                stats[key]["ligand_count"] += 1
                seen_in_rep.add(key)

    rows = list(stats.values())
    for row in rows:
        row["frequency_pct"] = round((row["ligand_count"] / total_ligands) * 100.0, 2)

    rows.sort(key=lambda r: (-r["ligand_count"], -r["contact_count"], r["fingerprint_key"]))
    return rows


def _heat_color(count: int, max_count: int) -> str:
    if count <= 0:
        return "#f3f4f6"
    ratio = min(1.0, count / max(1, max_count))
    # Light blue (#93c5fd) -> deep navy/crimson (#1d4ed8 / #1e3a8a)
    r = int(147 - (117 * ratio))
    g = int(197 - (139 * ratio))
    b = int(253 - (115 * ratio))
    return f"#{r:02x}{g:02x}{b:02x}"


def export_ifp_heatmap_svg(
    reports: list[PLIPReport],
    output_svg: Path | str,
    top_n_features: int = 25,
) -> Path:
    """Render a standalone SVG Interaction Fingerprint heatmap without matplotlib."""
    out = Path(output_svg)
    out.parent.mkdir(parents=True, exist_ok=True)

    freqs = compute_residue_frequencies(reports)
    top_keys = [item["fingerprint_key"] for item in freqs[:top_n_features]]
    _all_keys, ifp_rows = build_interaction_fingerprint(reports)

    max_count = 1
    for row in ifp_rows:
        for key in top_keys:
            val = int(row.get(key, 0))
            if val > max_count:
                max_count = val

    max_label_len = max(
        (len(f"{row['ligand_name']} (P{row['pose_id']})") for row in ifp_rows),
        default=12,
    )
    left_margin = max(160, max_label_len * 7 + 20)
    top_margin = 150
    cell_w = 28
    cell_h = 26
    right_margin = 40
    bottom_margin = 40

    n_cols = max(1, len(top_keys))
    n_rows = max(1, len(ifp_rows))
    width = left_margin + n_cols * cell_w + right_margin
    height = top_margin + n_rows * cell_h + bottom_margin

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">\n',
        '<rect width="100%" height="100%" fill="#ffffff"/>\n',
        '<text x="16" y="26" font-family="sans-serif" font-size="16" font-weight="bold" fill="#111827">'
        'CarbonDock Interaction Fingerprint (IFP) Heatmap</text>\n',
    ]

    # Column labels (rotated)
    for c_idx, key in enumerate(top_keys):
        cx = left_margin + c_idx * cell_w + cell_w / 2
        cy = top_margin - 8
        safe_key = html.escape(key)
        parts.append(
            f'<text x="{cx:.1f}" y="{cy:.1f}" font-family="monospace" font-size="10" fill="#1f2937" '
            f'text-anchor="start" transform="rotate(-55 {cx:.1f},{cy:.1f})">{safe_key}</text>\n'
        )

    # Rows and cells
    for r_idx, row in enumerate(ifp_rows):
        ry = top_margin + r_idx * cell_h
        label = html.escape(f"{row['ligand_name']} (P{row['pose_id']})")
        parts.append(
            f'<text x="{left_margin - 8}" y="{ry + 17}" font-family="sans-serif" font-size="11" '
            f'fill="#111827" text-anchor="end">{label}</text>\n'
        )
        for c_idx, key in enumerate(top_keys):
            val = int(row.get(key, 0))
            cx = left_margin + c_idx * cell_w
            fill = _heat_color(val, max_count)
            parts.append(
                f'<rect x="{cx}" y="{ry}" width="{cell_w - 2}" height="{cell_h - 2}" '
                f'rx="3" fill="{fill}" stroke="#e5e7eb" stroke-width="1"/>\n'
            )
            if val > 0:
                txt_color = "#ffffff" if val >= max_count / 2 else "#111827"
                parts.append(
                    f'<text x="{cx + (cell_w - 2) / 2:.1f}" y="{ry + 17}" font-family="sans-serif" '
                    f'font-size="10" font-weight="bold" fill="{txt_color}" text-anchor="middle">{val}</text>\n'
                )

    parts.append("</svg>\n")
    out.write_text("".join(parts), encoding="utf-8")
    return out
