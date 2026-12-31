"""Verifiable reproducibility bundles (.carbondock.zip) & auto-generated Methods text."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import platform
import sys
from typing import Any
import zipfile

from carbondock import __version__
from carbondock.core.citations import CitationEntry, collect_used_citations, format_citations_text
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import Project, rank_ligands
from carbondock.core.paths import check_python_dependencies
from carbondock.core.project_db import save_project_db
from carbondock.core.project_io import build_project_payload


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def format_citations_bibtex(entries: list[CitationEntry]) -> str:
    """Format CitationEntry records into a clean BibTeX file."""
    blocks: list[str] = []
    for entry in entries:
        year = "2024"
        for tok in entry.short_ref.replace("(", " ").replace(")", " ").split():
            if tok.isdigit() and len(tok) == 4:
                year = tok
                break
        key = entry.key.replace("-", "_").replace(".", "_")
        title = entry.name.replace("{", "").replace("}", "")
        note = entry.citation.replace("{", "").replace("}", "")
        blocks.append(
            f"@misc{{{key}_{year},\n"
            f"  title = {{{title}}},\n"
            f"  note = {{{note}}},\n"
            f"  year = {{{year}}},\n"
            f"  url = {{{entry.url}}}\n"
            "}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def generate_methods_paragraph(project: Project, config: CarbonDockConfig | None = None) -> str:
    """Generate a concise, publication-ready Methods paragraph matching the project's actual settings."""
    cfg = config or CarbonDockConfig()
    engines = [e.value for e in project.effective_engines()]
    eng_text = ", ".join(engines) if engines else "AutoDock Vina"
    rec_name = project.target.name if project.target else "the target receptor"
    chains = (
        f"chains {', '.join(project.target.selected_chains)}"
        if (project.target and project.target.selected_chains)
        else "all protein chains"
    )
    box = project.target_box
    if box.center and box.size:
        box_desc = (
            f"a search box centered at ({box.center[0]:.2f}, {box.center[1]:.2f}, {box.center[2]:.2f}) Å "
            f"with dimensions ({box.size[0]:.1f} × {box.size[1]:.1f} × {box.size[2]:.1f}) Å"
        )
    else:
        box_desc = f"a search space determined in {box.mode.value} mode"

    prot_backends = sorted({l.protonation_backend for l in project.ligands if l.protonation_backend})
    prep_backends = sorted({l.prep_backend for l in project.ligands if l.prep_backend})
    prot_str = ", ".join(prot_backends) if prot_backends else cfg.protonation.program
    prep_str = ", ".join(prep_backends) if prep_backends else "Meeko / Open Babel"

    tlog = (project.target.titration_log or {}) if project.target else {}
    t_backend = str(tlog.get("backend") or "")
    if t_backend == "PDB2PQR + PROPKA":
        pv = f" v{tlog['propka_version']}" if tlog.get("propka_version") else ""
        ff_used = str(tlog.get("forcefield") or cfg.pdb2pqr.forcefield)
        pi_txt = f" (folded pI = {tlog['folded_pi']:.2f})" if tlog.get("folded_pi") is not None else ""
        sc = tlog.get("summary_counts") or {}
        his_txt = f"HID={sc.get('HID', 0)}, HIE={sc.get('HIE', 0)}, HIP={sc.get('HIP', 0)}"
        non_std_items = [
            f"{r.get('assigned_state')} {r.get('chain')}:{r.get('res_seq')}"
            for r in (tlog.get("residues") or [])
            if r.get("assigned_state") in {"HIP", "ASH", "GLH", "CYM", "LYN", "TYM"}
        ]
        non_std_txt = (
            f"; non-canonical states ({len(non_std_items)}): {', '.join(non_std_items[:10])}"
            + ("…" if len(non_std_items) > 10 else "")
            if non_std_items
            else "; no non-canonical protonation states assigned"
        )
        borderline_n = int(tlog.get("borderline_count") or 0)
        rec_sentence = (
            f"Receptor structure {rec_name} ({chains}) was curated and titrated at pH {project.ph:.1f} "
            f"using PDB2PQR/PROPKA{pv} ({ff_used}){pi_txt}: histidines {his_txt}{non_std_txt}, "
            f"with {borderline_n} borderline residue(s) (|pKa − pH| ≤ 1.0)."
        )
    elif t_backend == "Open Babel fallback":
        rec_sentence = (
            f"Receptor structure {rec_name} ({chains}) was curated and protonated at pH {project.ph:.1f} "
            "using Open Babel fallback (PDB2PQR/PROPKA unavailable)."
        )
    elif t_backend == "prebuilt PDBQT":
        rec_sentence = f"Receptor structure {rec_name} ({chains}) was supplied as a prebuilt PDBQT without re-titration."
    else:
        rec_sentence = (
            f"Receptor structure {rec_name} ({chains}) was curated and prepared at pH {project.ph:.1f} "
            f"using force field {cfg.pdb2pqr.forcefield} (PDB2PQR/PROPKA when available, with Open Babel fallback)."
        )

    seed_parts = [f"Vina exhaustiveness = {cfg.vina.exhaustiveness}, seed = {cfg.vina.seed or 'random'}"]
    if any(e in {"AutoDock4", "AutoDockZn"} for e in engines):
        seed_parts.append(f"AD4 ga_run = {cfg.ad4.ga_run}, seed = {cfg.ad4.seed or 'random'}")
    parts = [
        f"Molecular docking studies were performed using CarbonDock v{__version__} "
        f"(Python {sys.version.split()[0]}, {platform.system()} {platform.machine()}).",
        rec_sentence,
        f"The ligand series (n = {len(project.ligands)}) was standardized (salt stripping, tautomer canonicalization), "
        f"protonated at pH {project.ph:.1f} via {prot_str}, and parameterized into PDBQT via {prep_str}.",
        f"Docking was executed with {eng_text} using {box_desc} ({'; '.join(seed_parts)}).",
    ]
    if len(engines) >= 2:
        parts.append(
            f"Multi-engine results were combined using the {project.consensus_method.upper()} consensus method, "
            f"with cross-engine heavy-atom pose agreement evaluated at a {cfg.consensus.pose_rmsd_cutoff:.1f} Å RMSD threshold."
        )
    if project.autopilot_log:
        titles = [str(item.get("title") or item.get("summary") or "").strip() for item in project.autopilot_log[:4]]
        titles = [t for t in titles if t]
        if titles:
            parts.append(
                f"Automated protocol rules recorded {len(project.autopilot_log)} decision(s) "
                f"(including: {'; '.join(titles)})."
            )
    used = {str(t).strip().lower() for t in project.used_tools}
    interaction_text = "Protein–ligand interactions were profiled with PLIP"
    if "prolif" in used:
        interaction_text += " and orthogonally cross-checked with ProLIF fingerprints"
    interaction_text += "."
    if "admet_ai" in used or "admet-ai" in used:
        interaction_text += (
            " ADMET endpoints were estimated locally via the isolated ADMET-AI plugin "
            "(machine-learning predictions with RDKit applicability-domain checks; experimental confirmation required)."
        )
    exp_assays = [
        lig.experimental_assay
        for lig in project.ligands
        if isinstance(lig.experimental_assay, dict) and lig.experimental_assay.get("p_activity") is not None
    ]
    if exp_assays:
        assay_types = sorted({str(a.get("assay_type") or "Activity") for a in exp_assays})
        parts.append(
            f"Experimental bioactivity data ({len(exp_assays)} compound(s); {', '.join(assay_types)}) "
            "were imported separately from computational docking scores to calculate experimental efficiency "
            "metrics (eLE, eLLE, eBEI, eSEI) and SAR analytics."
        )
    prov = project.parameter_provenance if isinstance(project.parameter_provenance, dict) else {}
    prov_adaptive = bool((prov.get("batch.adaptive_exhaustiveness") or {}).get("value", False))
    if cfg.batch.adaptive_exhaustiveness or prov_adaptive:
        parts.append(
            "Adaptive exhaustiveness scaling was enabled for flexible ligands "
            "(16 for 7–10 rotatable bonds; 24–32 for >10 rotatable bonds)."
        )
    has_refinement = cfg.batch.refine_poses or any(
        isinstance(p.audit, dict) and bool(p.audit.get("refinement"))
        for lig in project.ligands
        for p in ([*lig.target_poses, *(pp for ep in lig.engine_poses.values() for pp in ep)])
    )
    if has_refinement:
        parts.append(
            f"Top poses underwent in-pocket heavy-atom-tethered MMFF94s (ε = 4r) local refinement "
            f"(max displacement {cfg.batch.refine_max_disp:.2f} Å) with a receptor steric clash guard; "
            "native docking energies were preserved unaltered."
        )
    has_pooled = cfg.consensus.cnn_rescore_pooled or any(
        isinstance(lig.consensus_metrics, dict) and bool(lig.consensus_metrics.get("pooled_rerank"))
        for lig in project.ligands
    )
    if has_pooled:
        parts.append(
            "Pooled cross-engine poses were rescored with GNINA CNN and strain-gated "
            f"(cutoff {cfg.consensus.strain_gate_kcal:.1f} kcal/mol) without altering raw per-engine rankings."
        )
    parts.append(
        "Docked poses were evaluated with CarbonDock's 5-layer Pose Audit (chemical identity, box/steric compatibility, "
        "optional PoseBusters plausibility, MMFF94s conformational strain estimate, and redocking/interaction evidence). "
        f"{interaction_text} Note that docking scores, pose validity, and cross-engine "
        "agreement are computational metrics rather than experimental binding affinities."
    )
    return " ".join(parts)


def _build_ranking_csv_bytes(project: Project) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "rank", "ligand_id", "compound_id", "name", "inchikey", "status",
            "best_affinity_kcal", "cnn_score", "cnn_affinity", "ref_rmsd",
            "bond_order_preserved", "audit_status", "protonation_backend", "prep_backend",
        ]
    )
    for idx, lig in enumerate(rank_ligands(project.ligands), start=1):
        best = lig.best_target_pose
        writer.writerow(
            [
                idx,
                lig.id,
                lig.effective_parent_id,
                lig.name,
                lig.inchikey,
                lig.status.value,
                f"{best.affinity_kcal:.3f}" if best else "",
                f"{best.cnn_score:.4f}" if (best and best.cnn_score is not None) else "",
                f"{best.cnn_affinity:.3f}" if (best and best.cnn_affinity is not None) else "",
                f"{best.ref_rmsd:.3f}" if (best and best.ref_rmsd is not None) else "",
                best.bond_order_preserved if best else "",
                best.audit.get("status", "") if (best and isinstance(best.audit, dict)) else "",
                lig.protonation_backend,
                lig.prep_backend,
            ]
        )
    return buf.getvalue().encode("utf-8")


def export_reproducibility_bundle(
    project: Project,
    output_zip: Path | str,
    *,
    config: CarbonDockConfig | None = None,
) -> Path:
    """Package project metadata, .cdock store, structures, Methods text, citations, and SHA-256 manifest."""
    cfg = config or CarbonDockConfig()
    out = Path(output_zip)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Ensure fresh .cdock snapshot exists if work_dir is writable
    db_file = project.db_path
    try:
        if project.work_dir.is_dir():
            save_project_db(project, db_file)
    except Exception:  # noqa: BLE001
        pass

    citations = collect_used_citations(project)
    methods_text = generate_methods_paragraph(project, cfg)
    file_entries: list[tuple[str, bytes]] = [
        ("project.carbondock.json", (json.dumps(build_project_payload(project), indent=2) + "\n").encode("utf-8")),
        ("methods.txt", (methods_text + "\n").encode("utf-8")),
        ("citations.txt", format_citations_text(citations).encode("utf-8")),
        ("citations.bib", format_citations_bibtex(citations).encode("utf-8")),
        ("results/ranking.csv", _build_ranking_csv_bytes(project)),
    ]
    if db_file.is_file():
        file_entries.append((f"{project.name}.cdock", db_file.read_bytes()))

    seen_arc: set[str] = {name for name, _ in file_entries}

    def _add_file(src: Path | None, arc_prefix: str) -> None:
        if src is None:
            return
        p = Path(src)
        if not p.is_file():
            return
        arc = f"{arc_prefix}/{p.name}"
        if arc in seen_arc:
            return
        seen_arc.add(arc)
        file_entries.append((arc, p.read_bytes()))

    if project.target is not None:
        _add_file(project.target.source_path, "structures/receptor")
        _add_file(project.target.prepared_pdb, "structures/receptor")
        tlog_path = (project.target.titration_log or {}).get("log_path")
        if tlog_path:
            _add_file(Path(str(tlog_path)), "structures/receptor")
        elif project.target.pqr_path is not None:
            _add_file(Path(project.target.pqr_path).with_suffix(".log"), "structures/receptor")
    if project.reference_ligand is not None:
        _add_file(project.reference_ligand, "structures/reference")
    for lig in project.ligands:
        best = lig.best_target_pose
        if best is not None:
            _add_file(best.sdf_path, f"structures/poses/{lig.id}")
            _add_file(best.pdb_path, f"structures/poses/{lig.id}")

    hashes = {arc: _sha256_bytes(data) for arc, data in file_entries}
    repro_manifest = {
        "bundle_schema": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "carbondock_version": __version__,
        "python_version": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.machine()}",
        "project_name": project.name,
        "engines": [e.value for e in project.effective_engines()],
        "seeds": {
            "vina": cfg.vina.seed,
            "smina": cfg.smina.seed,
            "gnina": cfg.gnina.seed,
            "ad4": cfg.ad4.seed,
        },
        "python_dependencies": check_python_dependencies(),
        "files_sha256": hashes,
    }

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc, data in file_entries:
            zf.writestr(arc, data)
        zf.writestr("repro_manifest.json", json.dumps(repro_manifest, indent=2) + "\n")
    return out


def verify_reproducibility_bundle(bundle_zip: Path | str) -> dict[str, Any]:
    """Verify SHA-256 checksums and report any tool/package version drift without mutating anything."""
    src = Path(bundle_zip)
    if not src.is_file():
        raise FileNotFoundError(f"Reproducibility bundle not found: {src}")

    with zipfile.ZipFile(src, "r") as zf:
        names = set(zf.namelist())
        if "repro_manifest.json" not in names:
            raise ValueError(f"Bundle '{src}' is missing repro_manifest.json")
        manifest = json.loads(zf.read("repro_manifest.json").decode("utf-8"))
        expected: dict[str, str] = dict(manifest.get("files_sha256") or {})

        verified: list[str] = []
        missing: list[str] = []
        mismatches: list[dict[str, str]] = []
        for arc, exp_hash in sorted(expected.items()):
            if arc not in names:
                missing.append(arc)
                continue
            actual = _sha256_bytes(zf.read(arc))
            if actual != exp_hash:
                mismatches.append({"file": arc, "expected": exp_hash, "actual": actual})
            else:
                verified.append(arc)

        methods_text = zf.read("methods.txt").decode("utf-8", errors="replace").strip() if "methods.txt" in names else ""

    recorded_deps: dict[str, str | None] = dict(manifest.get("python_dependencies") or {})
    current_deps = check_python_dependencies()
    version_diffs: list[dict[str, Any]] = []
    for pkg, rec_ver in sorted(recorded_deps.items()):
        cur_ver = current_deps.get(pkg)
        if rec_ver != cur_ver:
            version_diffs.append({"package": pkg, "recorded": rec_ver, "current": cur_ver})

    ok = not missing and not mismatches
    return {
        "ok": ok,
        "bundle": str(src),
        "verified_files": len(verified),
        "missing_files": missing,
        "hash_mismatches": mismatches,
        "version_diffs": version_diffs,
        "methods_text": methods_text,
        "manifest": manifest,
    }
