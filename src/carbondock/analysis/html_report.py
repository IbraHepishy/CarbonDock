"""Self-contained interactive offline HTML report generator for CarbonDock."""

from __future__ import annotations

import base64
from datetime import datetime
import html
from pathlib import Path
from typing import Any

from carbondock import __version__
from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.sar_charts import (
    extract_sar_records,
    render_descriptor_distribution_svg,
    render_efficiency_scatter_svg,
    render_engine_correlation_svg,
    render_hotspot_bar_svg,
)
from carbondock.core.citations import collect_used_citations
from carbondock.core.models import DockingProgram, LigandItem, Project


def _render_2d_b64(ligand: LigandItem, width: int = 120, height: int = 80) -> str | None:
    """Render an RDKit 2D Kekule PNG as a base64 string (None if RDKit unavailable)."""
    try:
        from rdkit import Chem
        from rdkit.Chem import rdDepictor
        from rdkit.Chem.Draw import rdMolDraw2D
    except ImportError:
        return None
    if not ligand.smiles:
        return None
    try:
        mol = Chem.MolFromSmiles(ligand.smiles)
        if mol is None:
            return None
        mol = Chem.RemoveHs(mol)
        rdDepictor.Compute2DCoords(mol)
        drawer = rdMolDraw2D.MolDraw2DCairo(width, height)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "setBackgroundColour"):
            opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
        drawer.DrawMolecule(mol)
        drawer.FinishDrawing()
        raw = bytes(drawer.GetDrawingText())
        return base64.b64encode(raw).decode("ascii")
    except Exception:  # noqa: BLE001
        return None


def _fmt(val: Any, digits: int = 2) -> str:
    if val is None or val == "":
        return "-"
    if isinstance(val, float):
        return f"{val:.{digits}f}"
    return html.escape(str(val))


def _ifp_svg_inline(reports: list[PLIPReport]) -> str:
    if not reports:
        return ""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="cd_ifp_") as tmp:
        svg_path = export_ifp_heatmap_svg(reports, Path(tmp) / "ifp.svg")
        text = svg_path.read_text(encoding="utf-8")
        if text.startswith("<?xml"):
            idx = text.find("<svg")
            if idx >= 0:
                text = text[idx:]
        return text


def export_html_report(
    project: Project,
    output_html: Path | str,
    *,
    reports: list[PLIPReport] | None = None,
    include_2d_structures: bool = True,
    theme: str = "light",
) -> Path:
    """Export a single standalone offline interactive HTML report with zero external CDN links."""
    out = Path(output_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    plip_reports = list(reports or [])
    records = extract_sar_records(project, plip_reports)
    by_id = {lig.id: lig for lig in project.ligands}

    eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in project.effective_engines()]
    for lig in project.ligands:
        for k in lig.engine_poses:
            if k not in eng_names:
                eng_names.append(k)
    is_consensus = len(eng_names) >= 2
    has_gnina = (
        DockingProgram.GNINA.value in eng_names
        or any(r.get("cnn_score") is not None or r.get("cnn_vs") is not None for r in records)
    )

    total_ligs = len(project.ligands)
    completed_ligs = len(records)
    high_conf_n = sum(1 for r in records if r.get("high_pose_agreement", r.get("high_confidence")))
    alert_n = sum(1 for r in records if (r.get("pains_count", 0) + r.get("brenk_count", 0)) > 0)
    qeds = [float(r["qed"]) for r in records if r.get("qed") is not None]
    mean_qed = f"{sum(qeds) / len(qeds):.2f}" if qeds else "-"
    top_hit_txt = "-"
    if records:
        top = records[0]
        if is_consensus and top.get("consensus_score") is not None:
            top_hit_txt = f"{top['name']} ({top['consensus_score']:.3f})"
        elif top.get("cnn_score") is not None:
            top_hit_txt = f"{top['name']} (CNN {top['cnn_score']:.2f})"
        elif top.get("affinity_kcal") is not None:
            top_hit_txt = f"{top['name']} ({top['affinity_kcal']:.2f})"

    rec = project.target
    rec_summary = "No receptor attached"
    if rec is not None:
        chains_s = ", ".join(rec.selected_chains) if rec.selected_chains else "All"
        rec_summary = (
            f"{rec.name} | Chains: {chains_s} | Cofactors: {len(rec.kept_cofactors)} | "
            f"Waters: {'on (' + f'{rec.water_distance_cutoff:.1f} Å)' if rec.keep_waters else 'off'}"
        )

    svg_eff = render_efficiency_scatter_svg(records, x_key="logp", y_key="pki", theme="light", width=560, height=320)
    svg_corr = render_engine_correlation_svg(records, theme="light", width=560, height=320)
    svg_dist = render_descriptor_distribution_svg(records, theme="light", width=560, height=320)
    svg_hot = render_hotspot_bar_svg(plip_reports, theme="light", width=560, height=320)
    svg_ifp = _ifp_svg_inline(plip_reports)

    def _strip_xml(s: str) -> str:
        idx = s.find("<svg")
        return s[idx:] if idx >= 0 else s

    citations = collect_used_citations(project, reports=plip_reports)

    # Optional ADMET prediction section (ADMET-AI ML or RDKit Empirical fallback)
    admet_rows_html: list[str] = []
    admet_bases: set[str] = set()
    for lig_obj in project.ligands:
        prof = lig_obj.admet_profile if isinstance(lig_obj.admet_profile, dict) else {}
        raw_preds = prof.get("predictions")
        if not isinstance(raw_preds, dict) or not raw_preds:
            continue
        admet_bases.add(str(prof.get("basis") or "ml_prediction"))
        preds: dict[str, Any] = raw_preds
        raw_app = prof.get("applicability")
        app_info: dict[str, Any] = raw_app if isinstance(raw_app, dict) else {}
        dom = str(app_info.get("domain_status") or "-")
        flags = [*list(prof.get("high_risk_flags") or []), *list(prof.get("caution_flags") or [])]
        flag_txt = "; ".join(str(f) for f in flags) if flags else "None"
        admet_rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(lig_obj.id)}</code></td>"
            f'<td class="name-col">{html.escape(lig_obj.name)}</td>'
            f"<td>{html.escape(dom)}</td>"
            f"<td>{_fmt(preds.get('hERG'), 2)}</td>"
            f"<td>{_fmt(preds.get('AMES'), 2)}</td>"
            f"<td>{_fmt(preds.get('DILI'), 2)}</td>"
            f"<td>{_fmt(preds.get('Solubility_AqSolDB'), 2)}</td>"
            f"<td>{_fmt(preds.get('BBB_Martins'), 2)}</td>"
            f"<td>{_fmt(preds.get('CYP3A4_Veith'), 2)}</td>"
            f'<td class="name-col">{html.escape(flag_txt)}</td>'
            "</tr>"
        )
    admet_section_html = ""
    if admet_rows_html:
        if admet_bases == {"rdkit_empirical"}:
            admet_title = "ADMET Predictions (RDKit Empirical)"
            admet_note = (
                "Empirical physicochemical &amp; rule-based ADMET estimate "
                "(RDKit: ESOL, BOILED-Egg, Abbott, Pfizer 3/75, PAINS/Brenk/Mutagen SMARTS) "
                "&mdash; requires experimental confirmation."
            )
            col_tag = "RDKit"
        elif "rdkit_empirical" in admet_bases:
            admet_title = "ADMET Predictions (Mixed: ML &amp; RDKit Empirical)"
            admet_note = "Mixed ADMET-AI (ML) and RDKit Empirical estimates &mdash; requires experimental confirmation."
            col_tag = "Est."
        else:
            admet_title = "ADMET-AI Predictions (ML)"
            admet_note = "Computational ML ADMET prediction (ADMET-AI) &mdash; requires experimental confirmation."
            col_tag = "ML"
        admet_section_html = (
            '<section class="card" style="margin-bottom:18px;">'
            f'<h2 class="section-title">{admet_title}</h2>'
            f'<div class="muted" style="margin-bottom:8px;">{admet_note}</div>'
            '<div class="table-wrap"><table>'
            "<thead><tr>"
            f"<th>Ligand</th><th>Name</th><th>Domain</th><th>hERG ({col_tag})</th>"
            f"<th>AMES ({col_tag})</th><th>DILI ({col_tag})</th><th>Solubility logS ({col_tag})</th>"
            f"<th>BBB ({col_tag})</th><th>CYP3A4 ({col_tag})</th><th>Flags</th>"
            "</tr></thead>"
            f"<tbody>{''.join(admet_rows_html)}</tbody>"
            "</table></div></section>"
        )

    # Build table rows
    header_cols = ["Rank", "2D", "Ligand", "Name"]
    if is_consensus:
        header_cols.extend(["Consensus", "Pose RMSD (Å)"])
    header_cols.append("Affinity (kcal/mol)")
    if has_gnina:
        header_cols.extend(["CNN Score", "CNN Affinity", "CNN_VS", "Intramol"])
    header_cols.extend(["Score Ki*", "cLE", "cLLE", "cBEI", "cSEI", "QED", "Fsp3", "MW", "cLogP", "Tc (Ref)", "Alerts", "PLIP"])

    rows_html: list[str] = []
    for r in records:
        lig_obj = by_id.get(r["id"])
        img_cell = "-"
        if include_2d_structures and lig_obj is not None:
            b64 = _render_2d_b64(lig_obj)
            if b64:
                img_cell = f'<img class="mol2d" src="data:image/png;base64,{b64}" alt="{html.escape(r["name"])}"/>'
        has_alert = (r.get("pains_count", 0) + r.get("brenk_count", 0)) > 0
        alert_txt = (
            f"P:{r['pains_count']} B:{r['brenk_count']}" if has_alert else "OK"
        )
        alert_cls = "pill-warn" if has_alert else "pill-ok"
        hi_agree = bool(r.get("high_pose_agreement", r.get("high_confidence")))
        hi_flag = "1" if hi_agree else "0"
        al_flag = "1" if has_alert else "0"

        cells = [
            f"<td>{r['rank']}</td>",
            f"<td>{img_cell}</td>",
            f"<td><code>{html.escape(r['id'])}</code></td>",
            f"<td class=\"name-col\">{html.escape(r['name'])}</td>",
        ]
        if is_consensus:
            cells.append(f"<td>{_fmt(r.get('consensus_score'), 4)}</td>")
            pr = r.get("pose_agreement_rmsd")
            if pr is not None and hi_agree:
                cells.append(f'<td><span class="pill-ok">{pr:.2f} ★ Agree</span></td>')
            else:
                cells.append(f"<td>{_fmt(pr, 2)}</td>")
        cells.append(f"<td>{_fmt(r.get('affinity_kcal'), 2)}</td>")
        if has_gnina:
            cells.append(f"<td>{_fmt(r.get('cnn_score'), 4)}</td>")
            cells.append(f"<td>{_fmt(r.get('cnn_affinity'), 3)}</td>")
            cells.append(f"<td>{_fmt(r.get('cnn_vs'), 3)}</td>")
            cells.append(f"<td>{_fmt(r.get('intramol_kcal'), 2)}</td>")
        ki_str = f"{r['estimated_ki']:.2f} {r['ki_unit']}" if r.get("estimated_ki") is not None else "-"
        cells.extend(
            [
                f"<td>{html.escape(ki_str)}</td>",
                f"<td>{_fmt(r.get('le'), 3)}</td>",
                f"<td>{_fmt(r.get('lle'), 2)}</td>",
                f"<td>{_fmt(r.get('bei'), 1)}</td>",
                f"<td>{_fmt(r.get('sei'), 1)}</td>",
                f"<td>{_fmt(r.get('qed'), 2)}</td>",
                f"<td>{_fmt(r.get('fsp3'), 2)}</td>",
                f"<td>{_fmt(r.get('mw'), 1)}</td>",
                f"<td>{_fmt(r.get('logp'), 2)}</td>",
                f"<td>{_fmt(r.get('tanimoto_ref'), 2)}</td>",
                f'<td><span class="{alert_cls}">{alert_txt}</span></td>',
                f"<td>{r.get('hbonds', 0)}/{r.get('total_interactions', 0)}</td>",
            ]
        )
        rows_html.append(f'<tr data-alert="{al_flag}" data-hiconf="{hi_flag}">{"".join(cells)}</tr>')

    cit_items = "".join(
        f'<li><strong>{html.escape(c.name)}</strong>: {html.escape(c.citation)} '
        f'<span class="muted">({html.escape(c.url)})</span></li>'
        for c in citations
    )
    init_dark = "dark" if str(theme).lower() == "dark" else "light"
    gen_ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Optional Experimental Bioactivity & Pareto MPO section
    exp_rows_html: list[str] = []
    has_exp_assays = any(
        isinstance(lig_obj.experimental_assay, dict) and lig_obj.experimental_assay.get("p_activity") is not None
        for lig_obj in project.ligands
    )
    if has_exp_assays:
        from carbondock.analysis.medchem_sar import compute_pareto_mpo

        pareto_by_id = {r["ligand_id"]: r for r in compute_pareto_mpo(project.ligands)}
        for lig_obj in project.ligands:
            assay = lig_obj.experimental_assay if isinstance(lig_obj.experimental_assay, dict) else {}
            if assay.get("p_activity") is None:
                continue
            pr = pareto_by_id.get(lig_obj.id) or {}
            front_txt = f"F{pr['pareto_front']}" if pr.get("pareto_front") is not None else "-"
            opt_txt = "Yes" if pr.get("pareto_optimal") else ("No" if pr else "-")
            val_txt = f"{assay.get('relation', '=')}{assay.get('value', '')} {assay.get('unit', '')}".strip()
            exp_rows_html.append(
                "<tr>"
                f"<td><code>{html.escape(lig_obj.id)}</code></td>"
                f'<td class="name-col">{html.escape(lig_obj.name)}</td>'
                f"<td>{html.escape(str(assay.get('assay_type') or '-'))}</td>"
                f"<td>{html.escape(val_txt)}</td>"
                f"<td>{_fmt(assay.get('p_activity'), 2)}</td>"
                f"<td>{_fmt(assay.get('e_le'), 3)}</td>"
                f"<td>{_fmt(assay.get('e_lle'), 2)}</td>"
                f"<td>{html.escape(front_txt)}</td>"
                f"<td>{html.escape(opt_txt)}</td>"
                "</tr>"
            )
    exp_section_html = ""
    if exp_rows_html:
        exp_section_html = (
            '<section class="card" style="margin-bottom:18px;">'
            '<h2 class="section-title">Experimental Bioactivity &amp; Pareto MPO</h2>'
            '<div class="muted" style="margin-bottom:8px;">'
            "Experimental IC50/Ki/Kd/pActivity data kept strictly separate from computational docking scores."
            "</div>"
            '<div class="table-wrap"><table>'
            "<thead><tr>"
            "<th>Ligand</th><th>Name</th><th>Assay</th><th>Reported</th>"
            "<th>pActivity (Exp)</th><th>eLE (Exp)</th><th>eLLE (Exp)</th>"
            "<th>Pareto Front</th><th>Optimal</th>"
            "</tr></thead>"
            f"<tbody>{''.join(exp_rows_html)}</tbody>"
            "</table></div></section>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en" data-theme="{init_dark}">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>CarbonDock Report — {html.escape(project.name)}</title>
<style>
  :root {{
    --bg: #F1F5F9; --surface: #FFFFFF; --subtle: #F8FAFC; --border: #CBD5E1;
    --text: #0F172A; --muted: #475569; --primary: #0F766E; --ok-bg: #DCFCE7;
    --ok-fg: #15803D; --warn-bg: #FEF3C7; --warn-fg: #B45309; --head-bg: #E2E8F0;
  }}
  html[data-theme="dark"] {{
    --bg: #0F172A; --surface: #1E293B; --subtle: #172033; --border: #334155;
    --text: #F1F5F9; --muted: #94A3B8; --primary: #14B8A6; --ok-bg: #14532D;
    --ok-fg: #4ADE80; --warn-bg: #451A03; --warn-fg: #FBBF24; --head-bg: #273549;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); }}
  header {{ background: var(--surface); border-bottom: 1px solid var(--border); padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }}
  header h1 {{ margin: 0; font-size: 20px; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  main {{ max-width: 1420px; margin: 0 auto; padding: 18px 24px 40px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-bottom: 18px; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
  .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: var(--muted); font-weight: 700; }}
  .kpi-val {{ font-size: 20px; font-weight: 700; margin-top: 4px; color: var(--primary); }}
  .chart-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(520px, 1fr)); gap: 14px; margin-bottom: 18px; }}
  .chart-card svg {{ width: 100%; height: auto; display: block; border-radius: 8px; }}
  .controls {{ display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; }}
  input[type="search"] {{ padding: 6px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface); color: var(--text); min-width: 240px; }}
  button {{ padding: 6px 12px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface); color: var(--text); cursor: pointer; font-weight: 600; }}
  button:hover {{ border-color: var(--primary); }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ padding: 6px 8px; border-bottom: 1px solid var(--border); text-align: center; white-space: nowrap; }}
  th {{ background: var(--head-bg); cursor: pointer; user-select: none; position: sticky; top: 0; }}
  td.name-col {{ text-align: left; font-weight: 600; }}
  tr:nth-child(even) {{ background: var(--subtle); }}
  img.mol2d {{ width: 96px; height: 64px; object-fit: contain; border-radius: 4px; background: #fff; border: 1px solid #cbd5e1; }}
  .pill-ok {{ background: var(--ok-bg); color: var(--ok-fg); padding: 2px 7px; border-radius: 10px; font-weight: 700; font-size: 11px; }}
  .pill-warn {{ background: var(--warn-bg); color: var(--warn-fg); padding: 2px 7px; border-radius: 10px; font-weight: 700; font-size: 11px; }}
  .section-title {{ margin: 0 0 10px; font-size: 15px; color: var(--primary); }}
  ol.citations {{ margin: 0; padding-left: 20px; font-size: 12.5px; line-height: 1.6; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>CarbonDock Report — {html.escape(project.name)}</h1>
    <div class="muted">v{__version__} • {html.escape(', '.join(eng_names))} ({'Consensus: ' + project.consensus_method.upper() if is_consensus else 'Single Engine'}) • {html.escape(rec_summary)} • {gen_ts}</div>
  </div>
  <button id="themeBtn" onclick="toggleTheme()">Toggle Theme</button>
</header>
<main>
  <section class="kpi-grid">
    <div class="card"><div class="kpi-label">Completed / Total</div><div class="kpi-val">{completed_ligs} / {total_ligs}</div></div>
    <div class="card"><div class="kpi-label">Top Hit</div><div class="kpi-val" style="font-size:14px;">{html.escape(top_hit_txt)}</div></div>
    <div class="card"><div class="kpi-label">High Pose Agreement</div><div class="kpi-val">{high_conf_n if is_consensus else 'N/A'}</div></div>
    <div class="card"><div class="kpi-label">Mean QED</div><div class="kpi-val">{mean_qed}</div></div>
    <div class="card"><div class="kpi-label">PAINS / Brenk Alerts</div><div class="kpi-val">{alert_n}</div></div>
    <div class="card"><div class="kpi-label">PLIP Reports</div><div class="kpi-val">{len(plip_reports)}</div></div>
  </section>

  <section class="chart-grid">
    <div class="card chart-card">{_strip_xml(svg_eff)}</div>
    <div class="card chart-card">{_strip_xml(svg_corr)}</div>
    <div class="card chart-card">{_strip_xml(svg_dist)}</div>
    <div class="card chart-card">{_strip_xml(svg_hot)}</div>
  </section>

  {f'<section class="card chart-card" style="margin-bottom:18px; overflow-x:auto;"><h2 class="section-title">Interaction Fingerprint (IFP) Heatmap</h2>{svg_ifp}</section>' if svg_ifp else ''}

  <section class="card" style="margin-bottom:18px;">
    <h2 class="section-title">Ranked Ligand Results</h2>
    <div class="controls">
      <input type="search" id="searchBox" placeholder="Filter by ligand ID or name..." oninput="filterRows()"/>
      <label><input type="checkbox" id="hideAlerts" onchange="filterRows()"/> Hide PAINS/Brenk alerts</label>
      <label><input type="checkbox" id="hiConfOnly" onchange="filterRows()"/> High pose agreement only</label>
    </div>
    <div class="muted" style="margin-bottom:8px;">* Note: <strong>Score Ki*</strong>, <strong>cLE/cLLE/cBEI/cSEI</strong>, and <strong>High Pose Agreement</strong> (cross-engine RMSD) are computational docking-score metrics and do not represent experimental binding affinity.</div>
    <div class="table-wrap">
      <table id="resultsTable">
        <thead><tr>{"".join(f'<th onclick="sortTable({i})">{html.escape(h)}</th>' for i, h in enumerate(header_cols))}</tr></thead>
        <tbody>{"".join(rows_html)}</tbody>
      </table>
    </div>
  </section>

  {admet_section_html}
  {exp_section_html}

  <section class="card">
    <h2 class="section-title">Citations</h2>
    <ol class="citations">{cit_items}</ol>
  </section>
</main>
<script>
function toggleTheme() {{
  const root = document.documentElement;
  root.setAttribute("data-theme", root.getAttribute("data-theme") === "dark" ? "light" : "dark");
}}
function filterRows() {{
  const q = document.getElementById("searchBox").value.toLowerCase().trim();
  const hideAl = document.getElementById("hideAlerts").checked;
  const hiOnly = document.getElementById("hiConfOnly").checked;
  const rows = document.querySelectorAll("#resultsTable tbody tr");
  rows.forEach(tr => {{
    const txt = tr.innerText.toLowerCase();
    let show = !q || txt.includes(q);
    if (hideAl && tr.dataset.alert === "1") show = false;
    if (hiOnly && tr.dataset.hiconf !== "1") show = false;
    tr.style.display = show ? "" : "none";
  }});
}}
let sortDir = {{}};
function sortTable(col) {{
  const tbody = document.querySelector("#resultsTable tbody");
  const rows = Array.from(tbody.querySelectorAll("tr"));
  const asc = !sortDir[col];
  sortDir[col] = asc;
  rows.sort((a, b) => {{
    const ta = (a.children[col]?.innerText || "").trim();
    const tb = (b.children[col]?.innerText || "").trim();
    const na = parseFloat(ta.replace(/[^0-9eE.+-]/g, ""));
    const nb = parseFloat(tb.replace(/[^0-9eE.+-]/g, ""));
    if (!isNaN(na) && !isNaN(nb)) return asc ? na - nb : nb - na;
    return asc ? ta.localeCompare(tb) : tb.localeCompare(ta);
  }});
  rows.forEach(r => tbody.appendChild(r));
}}
</script>
</body>
</html>
"""
    out.write_text(doc, encoding="utf-8")
    return out
