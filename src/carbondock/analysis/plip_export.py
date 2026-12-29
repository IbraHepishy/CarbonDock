"""Multi-format PLIP reporting (JSON, CSV, IFP matrix, and styled Excel workbooks)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import re
from typing import Any

from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.models import DockingMode, DockingProgram, Project, compute_score_gap, rank_ligands

_PROG_TAGS: dict[DockingProgram, str] = {
    DockingProgram.VINA: "vina",
    DockingProgram.SMINA: "smina",
    DockingProgram.GNINA: "gnina",
    DockingProgram.AD4: "ad4",
    DockingProgram.AD4ZN: "ad4zn",
}


def sanitize_export_token(raw: str, fallback: str = "export") -> str:
    """Normalize a target/ligand/program identifier into a safe filename token."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (raw or "").strip()).strip("._-")
    return cleaned or fallback


def series_export_prefix(
    project: Project | None,
    reports: list[PLIPReport] | None = None,
) -> str:
    """Build a descriptive target- and engine-specific prefix for series export filenames."""
    target_name = ""
    offtarget_name = ""
    if project is not None:
        if project.target is not None and project.target.name:
            target_name = project.target.name
        if project.mode == DockingMode.OFF_TARGET and project.offtarget is not None and project.offtarget.name:
            offtarget_name = project.offtarget.name
        if not target_name and project.name:
            target_name = project.name
    if not target_name and reports:
        for rep in reports:
            if rep.receptor_name:
                target_name = rep.receptor_name
                break

    base = sanitize_export_token(target_name, fallback="CarbonDock")
    if offtarget_name:
        base = f"{base}_vs_{sanitize_export_token(offtarget_name, fallback='offtarget')}"
    if project is not None:
        if getattr(project, "is_consensus", False):
            return f"{base}_consensus"
        prog_tag = _PROG_TAGS.get(project.program, sanitize_export_token(project.program.value.lower(), "dock"))
        return f"{base}_{prog_tag}"
    return f"{base}_plip"


def pose_export_prefix(
    receptor_name: str,
    ligand_name: str,
    ligand_id: str,
    pose_id: int,
) -> str:
    """Build a descriptive per-pose interaction report filename prefix."""
    rec = sanitize_export_token(receptor_name, fallback="") if receptor_name else ""
    lig = sanitize_export_token(ligand_name or ligand_id, fallback="pose")
    parts = [p for p in (rec, lig, f"pose{pose_id:02d}") if p]
    return "_".join(parts)


def export_report_json(report: PLIPReport, output_path: Path | str) -> Path:
    """Write a PLIPReport to formatted JSON."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return out


def export_report_csv(report: PLIPReport, output_path: Path | str) -> Path:
    """Write one row per detected interaction to CSV."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "ligand_id",
        "ligand_name",
        "receptor_name",
        "pose_id",
        "bsid",
        "kind",
        "res_type",
        "res_nr",
        "res_chain",
        "distance",
        "angle",
        "detail",
        "fingerprint_key",
    ]
    with open(out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for bs in report.binding_sites:
            for inter in bs.interactions:
                writer.writerow(
                    {
                        "ligand_id": report.ligand_id,
                        "ligand_name": report.ligand_name,
                        "receptor_name": report.receptor_name,
                        "pose_id": report.pose_id,
                        "bsid": bs.bsid,
                        "kind": inter.kind,
                        "res_type": inter.res_type,
                        "res_nr": inter.res_nr,
                        "res_chain": inter.res_chain,
                        "distance": f"{inter.distance:.3f}",
                        "angle": f"{inter.angle:.2f}" if inter.angle is not None else "",
                        "detail": inter.detail,
                        "fingerprint_key": inter.fingerprint_key,
                    }
                )
    return out


def build_interaction_fingerprint(
    reports: list[PLIPReport],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Build an Interaction Fingerprint (IFP) count matrix across a series of PLIPReports.

    Returns (sorted_feature_keys, rows) where each row maps metadata + each feature_key to count.
    """
    all_keys: set[str] = set()
    for rep in reports:
        for inter in rep.all_interactions():
            all_keys.add(inter.fingerprint_key)

    feature_keys = sorted(all_keys)
    rows: list[dict[str, Any]] = []
    for rep in reports:
        counts: dict[str, int] = {k: 0 for k in feature_keys}
        for inter in rep.all_interactions():
            counts[inter.fingerprint_key] += 1
        row: dict[str, Any] = {
            "ligand_id": rep.ligand_id,
            "ligand_name": rep.ligand_name,
            "receptor_name": rep.receptor_name,
            "pose_id": rep.pose_id,
            "total_interactions": rep.total_counts()["total"],
        }
        row.update(counts)
        rows.append(row)
    return feature_keys, rows


def _series_engine_names(project: Project) -> list[str]:
    names: list[str] = []
    if hasattr(project, "effective_engines"):
        for eng in project.effective_engines():
            val = eng.value if isinstance(eng, DockingProgram) else str(eng)
            if val and val not in names:
                names.append(val)
    for lig in project.ligands:
        for eng_key in (lig.engine_poses or {}):
            if eng_key and eng_key not in names:
                names.append(eng_key)
    return names


def _series_summary_rows(project: Project, reports: list[PLIPReport]) -> list[dict[str, Any]]:
    rep_by_lig: dict[str, PLIPReport] = {}
    for rep in reports:
        if rep.ligand_id and rep.ligand_id not in rep_by_lig:
            rep_by_lig[rep.ligand_id] = rep

    sorted_ligands = rank_ligands(project.ligands)
    eng_names = _series_engine_names(project)
    include_per_engine = len(eng_names) >= 2 or bool(getattr(project, "is_consensus", False))

    rows: list[dict[str, Any]] = []
    for rank, lig in enumerate(sorted_ligands, start=1):
        best = lig.best_target_pose
        best_off = lig.best_offtarget_pose
        rep = rep_by_lig.get(lig.id)
        counts = rep.total_counts() if rep else {}
        cm = getattr(lig, "consensus_metrics", None) or {}
        d = lig.descriptors

        rmsds = [p.ref_rmsd for p in lig.target_poses if p.ref_rmsd is not None]
        best_ref_rmsd = min(rmsds) if rmsds else None

        audit = best.audit if (best is not None and isinstance(best.audit, dict)) else {}
        _raw_strain = audit.get("conformational_strain")
        strain_info: dict[str, Any] = _raw_strain if isinstance(_raw_strain, dict) else {}
        _raw_bme = audit.get("binding_mode_evidence")
        bme_info: dict[str, Any] = _raw_bme if isinstance(_raw_bme, dict) else {}

        offtarget_delta = (
            compute_score_gap(best.affinity_kcal, best_off.affinity_kcal)
            if (project.mode == DockingMode.OFF_TARGET and best is not None and best_off is not None)
            else None
        )

        row: dict[str, Any] = {
            "rank": rank,
            "ligand_id": lig.id,
            "ligand_name": lig.name,
            "status": lig.status.value,
            "smiles": lig.smiles or "",
            "affinity_kcal": best.affinity_kcal if best else None,
            "cnn_score": best.cnn_score if best else None,
            "cnn_affinity": best.cnn_affinity if best else None,
            "cnn_vs": best.cnn_vs if best else None,
            "intramol_kcal": best.intramol_kcal if best else None,
            "estimated_ki": best.estimated_ki if best else None,
            "ki_unit": best.ki_unit if best else "-",
            "ligand_efficiency": best.ligand_efficiency if best else None,
            "ref_rmsd": best.ref_rmsd if best else None,
            "best_ref_rmsd": best_ref_rmsd,
            "bond_order_preserved": bool(best.bond_order_preserved) if best else None,
            "audit_status": audit.get("status", ""),
            "strain_kcal": strain_info.get("strain_kcal"),
            "redock_gate": bme_info.get("redock_gate", ""),
            "offtarget_delta": offtarget_delta,
            "heavy_atoms": d.heavy_atoms,
            "mw": d.mw,
            "logp": d.logp,
            "hbd": d.hbd,
            "hba": d.hba,
            "tpsa": d.tpsa,
            "rot_bonds": d.rot_bonds,
            "radius_of_gyration": d.radius_of_gyration,
            "lipinski_violations": d.lipinski_violations,
            "hbonds": counts.get("hbonds", 0),
            "hydrophobics": counts.get("hydrophobics", 0),
            "pistacks": counts.get("pistacks", 0),
            "pications": counts.get("pications", 0),
            "sbridges": counts.get("sbridges", 0),
            "halogens": counts.get("halogens", 0),
            "metal": counts.get("metal", 0),
            "wbridges": counts.get("wbridges", 0),
            "total_interactions": counts.get("total", 0),
            "qed": d.qed,
            "fsp3": d.fsp3,
            "pains_count": len(d.pains_alerts),
            "pains_alerts": "; ".join(d.pains_alerts),
            "brenk_count": len(d.brenk_alerts),
            "brenk_alerts": "; ".join(d.brenk_alerts),
            "unspecified_chiral_centers": d.unspecified_chiral_centers,
            "tanimoto_ref": d.tanimoto_ref,
            "le_hopkins": cm.get("le"),
            "lle": cm.get("lle"),
            "bei": cm.get("bei"),
            "sei": cm.get("sei"),
            "consensus_rank": cm.get("rank"),
            "consensus_score": cm.get("score"),
            "pose_agreement_rmsd": cm.get("pose_agreement_rmsd"),
            "high_pose_agreement": cm.get("high_pose_agreement", cm.get("high_confidence")),
            "high_confidence": cm.get("high_confidence"),
            "metric_basis": cm.get("metric_basis", "computational"),
            "parent_id": lig.effective_parent_id,
            "inchikey": lig.inchikey,
            "state_label": lig.state_label,
            "state_id": lig.state_id,
            "original_smiles": lig.original_smiles,
            "standardized_smiles": lig.standardized_smiles,
            "protonation_backend": lig.protonation_backend,
            "prep_backend": lig.prep_backend,
        }
        if include_per_engine:
            for eng_name in eng_names:
                ep = lig.best_pose_for_engine(eng_name)
                slug = sanitize_export_token(eng_name.lower(), "eng")
                row[f"eng_{slug}_affinity"] = ep.affinity_kcal if ep is not None else None
                if "gnina" in eng_name.lower():
                    row[f"eng_{slug}_cnn_score"] = ep.cnn_score if ep is not None else None
                    row[f"eng_{slug}_cnn_affinity"] = ep.cnn_affinity if ep is not None else None
        rows.append(row)
    return rows


def _format_bool_cell(val: Any) -> Any:
    if isinstance(val, bool):
        return "Yes" if val else "No"
    return val


def export_series_csv(
    project: Project,
    reports: list[PLIPReport],
    output_dir: Path | str,
    prefix: str | None = None,
) -> tuple[Path, Path]:
    """Export ranked ligand series <prefix>_summary.csv and <prefix>_interaction_fingerprint.csv."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = sanitize_export_token(prefix, fallback=series_export_prefix(project, reports)) if prefix else series_export_prefix(project, reports)

    summary_path = out_dir / f"{stem}_summary.csv"
    summary_rows = _series_summary_rows(project, reports)
    base_fields = [
        "rank", "ligand_id", "ligand_name", "status", "smiles",
        "affinity_kcal", "cnn_score", "cnn_affinity", "cnn_vs", "intramol_kcal",
        "estimated_ki", "ki_unit", "ligand_efficiency", "ref_rmsd",
        "heavy_atoms", "mw", "logp",
        "hbonds", "hydrophobics", "pistacks", "pications", "sbridges",
        "halogens", "metal", "wbridges", "total_interactions",
        "qed", "fsp3", "pains_count", "brenk_count", "tanimoto_ref",
        "le_hopkins", "lle", "bei", "sei",
        "consensus_rank", "consensus_score", "pose_agreement_rmsd", "high_pose_agreement", "high_confidence",
        "metric_basis", "parent_id", "inchikey", "state_label",
        # Appended enriched fields (backward-compatible)
        "best_ref_rmsd", "bond_order_preserved", "audit_status", "strain_kcal", "redock_gate", "offtarget_delta",
        "hbd", "hba", "tpsa", "rot_bonds", "radius_of_gyration", "lipinski_violations",
        "pains_alerts", "brenk_alerts", "unspecified_chiral_centers",
        "state_id", "original_smiles", "standardized_smiles", "protonation_backend", "prep_backend",
    ]
    extra_eng_fields: list[str] = []
    if summary_rows:
        for k in summary_rows[0].keys():
            if k not in base_fields:
                extra_eng_fields.append(k)
    summary_fields = [*base_fields, *extra_eng_fields]
    with open(summary_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields, extrasaction="ignore")
        writer.writeheader()
        for row in summary_rows:
            writer.writerow({k: _format_bool_cell(row.get(k)) for k in summary_fields})

    ifp_path = out_dir / f"{stem}_interaction_fingerprint.csv"
    feature_keys, ifp_rows = build_interaction_fingerprint(reports)
    ifp_fields = ["ligand_id", "ligand_name", "receptor_name", "pose_id", "total_interactions", *feature_keys]
    with open(ifp_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ifp_fields)
        writer.writeheader()
        for row in ifp_rows:
            writer.writerow(row)

    return summary_path, ifp_path


def _xlsx_formats(workbook: Any) -> dict[str, Any]:
    """Styled PLIP Excel theme (#980000 / #132fa1 / #D0D8E8)."""
    return {
        "header": workbook.add_format({
            "bold": True, "font_size": 12, "bg_color": "#980000",
            "font_color": "white", "align": "center", "valign": "vcenter", "border": 2,
        }),
        "section_header": workbook.add_format({
            "bold": True, "font_size": 11, "font_color": "white",
            "bg_color": "#132fa1", "align": "center", "valign": "vcenter", "border": 1,
        }),
        "col_header": workbook.add_format({
            "bold": True, "font_size": 10, "bg_color": "#D0D8E8",
            "align": "center", "valign": "vcenter", "text_wrap": True, "border": 1,
        }),
        "normal": workbook.add_format({"font_size": 10, "align": "left", "valign": "vcenter"}),
        "center": workbook.add_format({"font_size": 10, "align": "center", "valign": "vcenter"}),
        "number": workbook.add_format({"font_size": 10, "align": "center", "valign": "vcenter", "num_format": "0.00"}),
        "number3": workbook.add_format({"font_size": 10, "align": "center", "valign": "vcenter", "num_format": "0.000"}),
        "integer": workbook.add_format({"font_size": 10, "align": "center", "valign": "vcenter", "num_format": "0"}),
    }


def export_report_xlsx(report: PLIPReport, output_path: Path | str) -> Path:
    """Export a single PLIPReport to a styled Excel workbook (requires XlsxWriter)."""
    import xlsxwriter

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    workbook = xlsxwriter.Workbook(str(out))
    try:
        ws = workbook.add_worksheet("Report")
        fmt = _xlsx_formats(workbook)
        ws.set_column(0, 0, 24)
        ws.set_column(1, 1, 16)
        ws.set_column(2, 2, 20)
        ws.set_column(3, 3, 16)
        ws.set_column(4, 4, 24)

        row = 0
        ws.merge_range(row, 0, row, 4, "PLIP Analysis Report", fmt["header"])
        row += 1
        ws.merge_range(row, 0, row, 4, "General Information", fmt["section_header"])
        row += 1

        meta = [
            ("Ligand ID", report.ligand_id),
            ("Ligand Name", report.ligand_name),
            ("Receptor", report.receptor_name),
            ("Pose ID", report.pose_id),
            ("PLIP Version", report.version),
            ("Binding Sites", len(report.binding_sites)),
        ]
        for label, val in meta:
            ws.write(row, 0, label, fmt["normal"])
            ws.write(row, 1, val, fmt["integer"] if isinstance(val, int) else fmt["normal"])
            row += 1
        row += 1

        for bs in report.binding_sites:
            ws.merge_range(row, 0, row, 4, f"Binding Site: {bs.bsid}", fmt["header"])
            row += 1
            counts = bs.counts()
            ws.merge_range(row, 0, row, 4, "Interaction Summary", fmt["section_header"])
            row += 1
            for col, h in enumerate(("Interaction Type", "Count", "Details")):
                ws.write(row, col, h, fmt["col_header"])
            row += 1

            summary_items = [
                ("Hydrogen Bonds", counts["hbonds"], f"Backbone: {counts['hbond_back']}, Sidechain: {counts['hbond_nonback']}"),
                ("Hydrophobic", counts["hydrophobics"], ""),
                ("Water Bridges", counts["wbridges"], ""),
                ("Salt Bridges", counts["sbridges"], ""),
                ("pi-Stacking", counts["pistacks"], ""),
                ("pi-Cation", counts["pications"], ""),
                ("Halogen Bonds", counts["halogens"], ""),
                ("Metal Complexes", counts["metal"], ""),
                ("Total Interactions", counts["total"], ""),
            ]
            for label, cnt, note in summary_items:
                ws.write(row, 0, label, fmt["normal"])
                ws.write(row, 1, cnt, fmt["integer"])
                ws.write(row, 2, note, fmt["normal"])
                row += 1
            row += 1

            if bs.interactions:
                ws.merge_range(row, 0, row, 4, "Interaction Details", fmt["section_header"])
                row += 1
                for col, h in enumerate(("Kind", "Residue", "Chain", "Distance (A)", "Detail")):
                    ws.write(row, col, h, fmt["col_header"])
                row += 1
                for inter in bs.interactions:
                    ws.write(row, 0, inter.kind, fmt["normal"])
                    ws.write(row, 1, f"{inter.res_type}{inter.res_nr}", fmt["normal"])
                    ws.write(row, 2, inter.res_chain, fmt["normal"])
                    ws.write(row, 3, inter.distance, fmt["number"])
                    ws.write(row, 4, inter.detail, fmt["normal"])
                    row += 1
                row += 1
    finally:
        workbook.close()
    return out


def _write_xlsx_table_sheet(
    ws: Any,
    title: str,
    columns: list[tuple[str, str]],
    rows: list[dict[str, Any]],
    fmt: dict[str, Any],
    *,
    num3_keys: set[str] | None = None,
    center_keys: set[str] | None = None,
) -> None:
    """Write a styled, frozen-header, auto-fitted data sheet to an XlsxWriter worksheet."""
    n_cols = max(1, len(columns))
    ws.set_row(0, 24)
    ws.set_row(1, 22)
    if n_cols >= 2:
        ws.merge_range(0, 0, 0, n_cols - 1, title, fmt["header"])
    else:
        ws.write(0, 0, title, fmt["header"])

    col_widths: list[int] = []
    for c_idx, (_key, header_label) in enumerate(columns):
        ws.write(1, c_idx, header_label, fmt["col_header"])
        col_widths.append(min(42, max(12, len(header_label) + 4)))

    n3 = num3_keys or set()
    ck = center_keys or set()
    for r_idx, row_data in enumerate(rows, start=2):
        for c_idx, (key, _label) in enumerate(columns):
            val = row_data.get(key)
            if isinstance(val, bool):
                text = "Yes" if val else "No"
                ws.write(r_idx, c_idx, text, fmt["center"])
                w_cand = len(text) + 3
            elif isinstance(val, int):
                ws.write(r_idx, c_idx, val, fmt["integer"])
                w_cand = len(str(val)) + 3
            elif isinstance(val, float):
                cell_fmt = fmt["number3"] if key in n3 else fmt["number"]
                ws.write(r_idx, c_idx, val, cell_fmt)
                w_cand = len(f"{val:.3f}") + 3
            else:
                text = "" if val is None else str(val)
                ws.write(r_idx, c_idx, text, fmt["center"] if key in ck else fmt["normal"])
                w_cand = len(text) + 3
            if w_cand > col_widths[c_idx]:
                col_widths[c_idx] = min(44, w_cand)

    for c_idx, width in enumerate(col_widths):
        ws.set_column(c_idx, c_idx, width)
    ws.freeze_panes(2, 0)


def export_series_xlsx(
    project: Project,
    reports: list[PLIPReport],
    output_path: Path | str,
) -> Path:
    """Export a 4-sheet formatted Excel workbook:
    Docking Results, Ligand Properties, Interaction Fingerprint, and Detailed Interactions.
    """
    import xlsxwriter

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    workbook = xlsxwriter.Workbook(str(out))
    try:
        fmt = _xlsx_formats(workbook)
        summary_rows = _series_summary_rows(project, reports)
        eng_names = _series_engine_names(project)
        is_consensus = len(eng_names) >= 2 or bool(getattr(project, "is_consensus", False))
        has_consensus_vals = is_consensus or any(
            r.get("consensus_rank") is not None or r.get("consensus_score") is not None for r in summary_rows
        )

        # Sheet 1: Docking Results
        dock_cols: list[tuple[str, str]] = [
            ("rank", "Rank"),
            ("ligand_id", "Ligand ID"),
            ("ligand_name", "Ligand Name"),
            ("status", "Status"),
            ("affinity_kcal", "Best Affinity (kcal/mol)"),
            ("cnn_score", "CNN Score"),
            ("cnn_affinity", "CNN Affinity"),
            ("cnn_vs", "CNN VS"),
            ("intramol_kcal", "Intramol (kcal/mol)"),
            ("estimated_ki", "Est. Ki"),
            ("ki_unit", "Ki Unit"),
            ("ligand_efficiency", "LE (kcal/mol/HA)"),
            ("ref_rmsd", "Top Pose RMSD (Å)"),
            ("best_ref_rmsd", "Best Ref RMSD (Å)"),
            ("bond_order_preserved", "Bond Order Preserved"),
            ("audit_status", "Pose Audit"),
            ("strain_kcal", "Strain (kcal/mol)"),
            ("redock_gate", "Redock Gate"),
        ]
        if project.mode == DockingMode.OFF_TARGET:
            dock_cols.append(("offtarget_delta", "Off-Target Score Gap (kcal/mol)"))
        if is_consensus:
            for eng_name in eng_names:
                slug = sanitize_export_token(eng_name.lower(), "eng")
                dock_cols.append((f"eng_{slug}_affinity", f"{eng_name} Affinity (kcal/mol)"))
                if "gnina" in eng_name.lower():
                    dock_cols.append((f"eng_{slug}_cnn_score", f"{eng_name} CNN Score"))
                    dock_cols.append((f"eng_{slug}_cnn_affinity", f"{eng_name} CNN Affinity"))
        if has_consensus_vals:
            dock_cols.extend([
                ("consensus_rank", "Consensus Rank"),
                ("consensus_score", "Consensus Score"),
                ("pose_agreement_rmsd", "Pose Agreement RMSD (Å)"),
                ("high_pose_agreement", "High Pose Agreement"),
            ])
        dock_cols.extend([
            ("le_hopkins", "LE (Hopkins)"),
            ("lle", "LLE (LipE)"),
            ("bei", "BEI"),
            ("sei", "SEI"),
            ("metric_basis", "Metric Basis"),
            ("hbonds", "H-Bonds"),
            ("hydrophobics", "Hydrophobic"),
            ("pistacks", "pi-Stacking"),
            ("pications", "pi-Cation"),
            ("sbridges", "Salt Bridges"),
            ("halogens", "Halogen Bonds"),
            ("metal", "Metal Complexes"),
            ("wbridges", "Water Bridges"),
            ("total_interactions", "Total Interactions"),
        ])
        ws1 = workbook.add_worksheet("Docking Results")
        _write_xlsx_table_sheet(
            ws1,
            f"CarbonDock Docking Results — {project.name}",
            dock_cols,
            summary_rows,
            fmt,
            num3_keys={"cnn_score", "cnn_vs", "ref_rmsd", "best_ref_rmsd", "pose_agreement_rmsd", "consensus_score", "ligand_efficiency"},
            center_keys={"status", "ki_unit", "audit_status", "redock_gate", "metric_basis"},
        )

        # Sheet 2: Ligand Properties
        prop_cols: list[tuple[str, str]] = [
            ("rank", "Rank"),
            ("ligand_id", "Ligand ID"),
            ("ligand_name", "Ligand Name"),
            ("parent_id", "Parent ID"),
            ("state_label", "State Label"),
            ("state_id", "State ID"),
            ("inchikey", "InChIKey"),
            ("smiles", "SMILES"),
            ("standardized_smiles", "Standardized SMILES"),
            ("original_smiles", "Original SMILES"),
            ("heavy_atoms", "Heavy Atoms"),
            ("mw", "MW (Da)"),
            ("logp", "cLogP"),
            ("hbd", "HBD"),
            ("hba", "HBA"),
            ("tpsa", "TPSA (Å²)"),
            ("rot_bonds", "Rotatable Bonds"),
            ("radius_of_gyration", "Radius of Gyration (Å)"),
            ("lipinski_violations", "Lipinski Violations"),
            ("qed", "QED"),
            ("fsp3", "Fsp3"),
            ("tanimoto_ref", "Tanimoto vs Ref"),
            ("pains_count", "PAINS Count"),
            ("pains_alerts", "PAINS Alerts"),
            ("brenk_count", "Brenk Count"),
            ("brenk_alerts", "Brenk Alerts"),
            ("unspecified_chiral_centers", "Unspecified Chiral Centers"),
            ("protonation_backend", "Protonation Backend"),
            ("prep_backend", "Prep Backend"),
        ]
        ws2 = workbook.add_worksheet("Ligand Properties")
        _write_xlsx_table_sheet(
            ws2,
            f"CarbonDock Ligand Properties & Provenance — {project.name}",
            prop_cols,
            summary_rows,
            fmt,
            num3_keys={"qed", "fsp3", "tanimoto_ref"},
            center_keys={"state_label", "protonation_backend", "prep_backend"},
        )

        # Sheet 3: Interaction Fingerprint
        ws3 = workbook.add_worksheet("Interaction Fingerprint")
        feature_keys, ifp_rows = build_interaction_fingerprint(reports)
        ifp_cols: list[tuple[str, str]] = [
            ("ligand_id", "Ligand ID"),
            ("ligand_name", "Ligand Name"),
            ("receptor_name", "Receptor"),
            ("pose_id", "Pose ID"),
            ("total_interactions", "Total Interactions"),
            *((k, k) for k in feature_keys),
        ]
        _write_xlsx_table_sheet(ws3, "Interaction Fingerprint Matrix", ifp_cols, ifp_rows, fmt)

        # Sheet 4: Detailed Interactions
        ws4 = workbook.add_worksheet("Detailed Interactions")
        det_cols: list[tuple[str, str]] = [
            ("ligand_id", "Ligand ID"),
            ("ligand_name", "Ligand Name"),
            ("receptor_name", "Receptor"),
            ("pose_id", "Pose ID"),
            ("bsid", "Binding Site"),
            ("kind", "Interaction Kind"),
            ("residue", "Residue"),
            ("chain", "Chain"),
            ("distance", "Distance (Å)"),
            ("angle", "Angle (°)"),
            ("detail", "Detail"),
        ]
        det_rows: list[dict[str, Any]] = []
        for rep in reports:
            for bs in rep.binding_sites:
                for inter in bs.interactions:
                    det_rows.append(
                        {
                            "ligand_id": rep.ligand_id,
                            "ligand_name": rep.ligand_name,
                            "receptor_name": rep.receptor_name,
                            "pose_id": rep.pose_id,
                            "bsid": bs.bsid,
                            "kind": inter.kind,
                            "residue": f"{inter.res_type}{inter.res_nr}",
                            "chain": inter.res_chain,
                            "distance": inter.distance,
                            "angle": inter.angle,
                            "detail": inter.detail,
                        }
                    )
        _write_xlsx_table_sheet(
            ws4,
            "All PLIP Interactions",
            det_cols,
            det_rows,
            fmt,
            center_keys={"bsid", "kind", "residue", "chain"},
        )

        # Optional Sheet 5: ADMET Predictions (ADMET-AI ML or RDKit Empirical fallback)
        admet_rows: list[dict[str, Any]] = []
        admet_bases: set[str] = set()
        for lig in project.ligands:
            prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
            raw_preds = prof.get("predictions")
            if not isinstance(raw_preds, dict) or not raw_preds:
                continue
            basis = str(prof.get("basis") or "ml_prediction")
            admet_bases.add(basis)
            preds: dict[str, Any] = raw_preds
            raw_app = prof.get("applicability")
            app_info: dict[str, Any] = raw_app if isinstance(raw_app, dict) else {}
            flags = [*list(prof.get("high_risk_flags") or []), *list(prof.get("caution_flags") or [])]
            admet_rows.append(
                {
                    "ligand_id": lig.id,
                    "ligand_name": lig.name,
                    "basis": basis,
                    "status": str(prof.get("status") or ""),
                    "domain": str(app_info.get("domain_status") or ""),
                    "hERG": preds.get("hERG"),
                    "AMES": preds.get("AMES"),
                    "DILI": preds.get("DILI"),
                    "ClinTox": preds.get("ClinTox"),
                    "Solubility_AqSolDB": preds.get("Solubility_AqSolDB"),
                    "Caco2_Wang": preds.get("Caco2_Wang"),
                    "HIA_Hou": preds.get("HIA_Hou"),
                    "BBB_Martins": preds.get("BBB_Martins"),
                    "CYP2D6_Veith": preds.get("CYP2D6_Veith"),
                    "CYP3A4_Veith": preds.get("CYP3A4_Veith"),
                    "risk_flags": "; ".join(str(f) for f in flags),
                    "disclaimer": str(prof.get("disclaimer") or "Computational ADMET estimate — requires experimental confirmation."),
                }
            )
        if admet_rows:
            if admet_bases == {"rdkit_empirical"}:
                col_tag = "RDKit"
                sheet_title = f"ADMET Predictions (RDKit Empirical) — {project.name}"
            elif "rdkit_empirical" in admet_bases:
                col_tag = "Est."
                sheet_title = f"ADMET Predictions (Mixed ML + RDKit) — {project.name}"
            else:
                col_tag = "ML"
                sheet_title = f"ADMET-AI ML Predictions — {project.name}"
            admet_cols: list[tuple[str, str]] = [
                ("ligand_id", "Ligand ID"),
                ("ligand_name", "Ligand Name"),
                ("basis", "Basis"),
                ("status", "Status"),
                ("domain", "Applicability Domain"),
                ("hERG", f"hERG ({col_tag})"),
                ("AMES", f"AMES ({col_tag})"),
                ("DILI", f"DILI ({col_tag})"),
                ("ClinTox", f"ClinTox ({col_tag})"),
                ("Solubility_AqSolDB", f"Solubility logS ({col_tag})"),
                ("Caco2_Wang", f"Caco-2 ({col_tag})"),
                ("HIA_Hou", f"HIA ({col_tag})"),
                ("BBB_Martins", f"BBB ({col_tag})"),
                ("CYP2D6_Veith", f"CYP2D6 ({col_tag})"),
                ("CYP3A4_Veith", f"CYP3A4 ({col_tag})"),
                ("risk_flags", "Risk Flags"),
                ("disclaimer", "Disclaimer"),
            ]
            ws5 = workbook.add_worksheet("ADMET Predictions")
            _write_xlsx_table_sheet(
                ws5,
                sheet_title,
                admet_cols,
                admet_rows,
                fmt,
                center_keys={"basis", "status", "domain"},
            )

        # Optional Sheet: Experimental SAR (only added when experimental assays exist)
        exp_rows: list[dict[str, Any]] = []
        for lig in project.ligands:
            assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
            if assay.get("p_activity") is None:
                continue
            exp_rows.append(
                {
                    "ligand_id": lig.id,
                    "ligand_name": lig.name,
                    "assay_type": str(assay.get("assay_type") or ""),
                    "relation": str(assay.get("relation") or "="),
                    "value": assay.get("value"),
                    "unit": str(assay.get("unit") or ""),
                    "p_activity": assay.get("p_activity"),
                    "censored": "Yes" if assay.get("censored") else "No",
                    "e_le": assay.get("e_le"),
                    "e_lle": assay.get("e_lle"),
                    "e_bei": assay.get("e_bei"),
                    "e_sei": assay.get("e_sei"),
                    "assay_id": str(assay.get("assay_id") or ""),
                    "source": str(assay.get("source") or ""),
                    "metric_basis": "experimental",
                }
            )
        if exp_rows:
            exp_cols: list[tuple[str, str]] = [
                ("ligand_id", "Ligand ID"),
                ("ligand_name", "Ligand Name"),
                ("assay_type", "Assay Type"),
                ("relation", "Relation"),
                ("value", "Value"),
                ("unit", "Unit"),
                ("p_activity", "pActivity (Exp)"),
                ("censored", "Censored"),
                ("e_le", "eLE (Exp)"),
                ("e_lle", "eLLE (Exp)"),
                ("e_bei", "eBEI (Exp)"),
                ("e_sei", "eSEI (Exp)"),
                ("assay_id", "Assay ID"),
                ("source", "Source"),
                ("metric_basis", "Metric Basis"),
            ]
            ws_exp = workbook.add_worksheet("Experimental SAR")
            _write_xlsx_table_sheet(
                ws_exp,
                f"Experimental Bioactivity & Efficiency — {project.name}",
                exp_cols,
                exp_rows,
                fmt,
                num3_keys={"p_activity", "e_le", "e_lle"},
                center_keys={"assay_type", "relation", "unit", "censored", "metric_basis"},
            )
    finally:
        workbook.close()
    return out
