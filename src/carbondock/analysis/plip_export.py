"""Multi-format PLIP reporting (JSON, CSV, IFP matrix, and styled Excel workbooks)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import re
from typing import Any

from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.models import DockingMode, DockingProgram, Project, rank_ligands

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


def _series_summary_rows(project: Project, reports: list[PLIPReport]) -> list[dict[str, Any]]:
    rep_by_lig: dict[str, PLIPReport] = {}
    for rep in reports:
        if rep.ligand_id and rep.ligand_id not in rep_by_lig:
            rep_by_lig[rep.ligand_id] = rep

    sorted_ligands = rank_ligands(project.ligands)

    rows: list[dict[str, Any]] = []
    for rank, lig in enumerate(sorted_ligands, start=1):
        best = lig.best_target_pose
        rep = rep_by_lig.get(lig.id)
        counts = rep.total_counts() if rep else {}
        cm = getattr(lig, "consensus_metrics", None) or {}
        d = lig.descriptors
        rows.append(
            {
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
                "heavy_atoms": d.heavy_atoms,
                "mw": d.mw,
                "logp": d.logp,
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
                "brenk_count": len(d.brenk_alerts),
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
            }
        )
    return rows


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
    summary_fields = [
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
    ]
    with open(summary_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields)
        writer.writeheader()
        for row in summary_rows:
            writer.writerow(row)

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
            "font_color": "white", "align": "center", "border": 2,
        }),
        "section_header": workbook.add_format({
            "bold": True, "font_size": 11, "font_color": "white",
            "bg_color": "#132fa1", "align": "center", "border": 1,
        }),
        "col_header": workbook.add_format({
            "bold": True, "font_size": 10, "bg_color": "#D0D8E8",
            "align": "center", "border": 1,
        }),
        "normal": workbook.add_format({"font_size": 10, "align": "left"}),
        "number": workbook.add_format({"font_size": 10, "align": "center", "num_format": "0.00"}),
        "integer": workbook.add_format({"font_size": 10, "align": "center", "num_format": "0"}),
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
        ws.set_column("A:A", 24)
        ws.set_column("B:B", 16)
        ws.set_column("C:C", 20)
        ws.set_column("D:D", 16)
        ws.set_column("E:E", 24)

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


def export_series_xlsx(
    project: Project,
    reports: list[PLIPReport],
    output_path: Path | str,
) -> Path:
    """Export a multi-sheet Excel workbook (Executive Summary, IFP Matrix, Detailed Interactions)."""
    import xlsxwriter

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    workbook = xlsxwriter.Workbook(str(out))
    try:
        fmt = _xlsx_formats(workbook)

        # Sheet 1: Executive Summary
        ws1 = workbook.add_worksheet("Executive Summary")
        summary_rows = _series_summary_rows(project, reports)
        if summary_rows:
            headers = list(summary_rows[0].keys())
            ws1.merge_range(0, 0, 0, len(headers) - 1, f"CarbonDock Series Summary: {project.name}", fmt["header"])
            for col, h in enumerate(headers):
                ws1.write(1, col, h, fmt["col_header"])
                ws1.set_column(col, col, 16)
            for r_idx, row_data in enumerate(summary_rows, start=2):
                for c_idx, key in enumerate(headers):
                    val = row_data[key]
                    if isinstance(val, int):
                        ws1.write(r_idx, c_idx, val, fmt["integer"])
                    elif isinstance(val, float):
                        ws1.write(r_idx, c_idx, val, fmt["number"])
                    else:
                        ws1.write(r_idx, c_idx, "" if val is None else str(val), fmt["normal"])

        # Sheet 2: Interaction Fingerprint
        ws2 = workbook.add_worksheet("Interaction Fingerprint")
        feature_keys, ifp_rows = build_interaction_fingerprint(reports)
        ifp_headers = ["ligand_id", "ligand_name", "receptor_name", "pose_id", "total_interactions", *feature_keys]
        ws2.merge_range(0, 0, 0, max(1, len(ifp_headers) - 1), "Interaction Fingerprint Matrix", fmt["header"])
        for col, h in enumerate(ifp_headers):
            ws2.write(1, col, h, fmt["col_header"])
            ws2.set_column(col, col, 18)
        for r_idx, row_data in enumerate(ifp_rows, start=2):
            for c_idx, key in enumerate(ifp_headers):
                val = row_data.get(key, 0)
                ws2.write(r_idx, c_idx, val, fmt["integer"] if isinstance(val, int) else fmt["normal"])

        # Sheet 3: Detailed Interactions
        ws3 = workbook.add_worksheet("Detailed Interactions")
        det_headers = ["ligand_id", "ligand_name", "receptor_name", "pose_id", "bsid", "kind", "residue", "chain", "distance", "angle", "detail"]
        ws3.merge_range(0, 0, 0, len(det_headers) - 1, "All PLIP Interactions", fmt["header"])
        for col, h in enumerate(det_headers):
            ws3.write(1, col, h, fmt["col_header"])
            ws3.set_column(col, col, 16)
        r_idx = 2
        for rep in reports:
            for bs in rep.binding_sites:
                for inter in bs.interactions:
                    vals = [
                        rep.ligand_id,
                        rep.ligand_name,
                        rep.receptor_name,
                        rep.pose_id,
                        bs.bsid,
                        inter.kind,
                        f"{inter.res_type}{inter.res_nr}",
                        inter.res_chain,
                        inter.distance,
                        inter.angle,
                        inter.detail,
                    ]
                    for c_idx, val in enumerate(vals):
                        if isinstance(val, int):
                            ws3.write(r_idx, c_idx, val, fmt["integer"])
                        elif isinstance(val, float):
                            ws3.write(r_idx, c_idx, val, fmt["number"])
                        else:
                            ws3.write(r_idx, c_idx, "" if val is None else str(val), fmt["normal"])
                    r_idx += 1
    finally:
        workbook.close()
    return out
