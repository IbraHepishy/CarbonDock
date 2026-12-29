"""Headless command-line interface for CarbonDock."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import sys
import tempfile

from carbondock import __version__
from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
from carbondock.analysis.complex_builder import build_complex_pdb
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.plip_export import (
    export_report_csv,
    export_report_json,
    export_report_xlsx,
    export_series_csv,
    export_series_xlsx,
    pose_export_prefix,
    series_export_prefix,
)
from carbondock.analysis.plip_models import PLIPReport, parse_plip_xml
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.analysis.rmsd import compute_heavy_atom_rmsd
from carbondock.chemistry.filters import compute_descriptors
from carbondock.chemistry.ligand_prep import ingest_ligands, prepare_ligand_batch
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, is_pdb_code
from carbondock.chemistry.pockets import detect_and_rank_pockets
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.citations import export_citations_txt
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import INSTALLABLE_KEYS, build_install_plan, install_component
from carbondock.core.models import LigandItem, LigandStatus, PoseResult, Project, Receptor
from carbondock.core.paths import KNOWN_TOOLS, ToolRegistry, check_python_dependencies, has_python_vina
from carbondock.core.project_io import load_project
from carbondock.core.repro import export_reproducibility_bundle, verify_reproducibility_bundle
from carbondock.core.runner import TaskRunner, TaskSpec
from carbondock.core.workflow import run_headless_workflow


def _cmd_check_env() -> int:
    print(f"CarbonDock {__version__}")
    print(f"Python: {sys.version.split()[0]} ({platform.system()} {platform.machine()})")
    print("\nExternal tools:")
    registry = ToolRegistry.from_config(CarbonDockConfig.load())
    py_deps = check_python_dependencies()
    py_vina = has_python_vina()
    for name, path in registry.discover_all().items():
        if path is not None:
            status = str(path)
        elif name == "vina" and py_vina:
            status = f"Python API (vina {py_deps.get('vina') or 'installed'})"
        else:
            status = "NOT FOUND"
        print(f"  {name:<12}: {status}")

    print("\nPython dependencies:")
    for pkg, ver in py_deps.items():
        status = ver if ver is not None else "missing"
        print(f"  {pkg:<12}: {status}")
    return 0


def _cmd_set_tool(name: str, path: Path) -> int:
    if name not in KNOWN_TOOLS:
        print(f"Error: unknown tool '{name}'. Known tools: {', '.join(KNOWN_TOOLS)}", file=sys.stderr)
        return 1
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        print(f"Error: file not found: {resolved}", file=sys.stderr)
        return 1
    cfg = CarbonDockConfig.load()
    cfg.tool_paths[name] = str(resolved)
    cfg_path = cfg.save()
    print(f"Saved {name}: {resolved}")
    print(f"Config: {cfg_path}")
    return 0


def _cmd_scan_tools(directory: Path) -> int:
    resolved_dir = directory.expanduser().resolve()
    if not resolved_dir.is_dir():
        print(f"Error: directory not found: {resolved_dir}", file=sys.stderr)
        return 1
    cfg = CarbonDockConfig.load()
    registry = ToolRegistry.from_config(cfg)
    found = registry.scan_directory(resolved_dir)
    if not found:
        print(f"No matching CarbonDock tools found in {resolved_dir}")
        return 0
    for name, tool_path in sorted(found.items()):
        cfg.tool_paths[name] = str(tool_path)
        print(f"  {name:<12}: {tool_path}")
    cfg_path = cfg.save()
    print(f"Saved {len(found)} tool path(s) to {cfg_path}")
    return 0


def _cmd_inspect(pdb_file: Path) -> int:
    if not pdb_file.is_file():
        print(f"Error: file not found: {pdb_file}", file=sys.stderr)
        return 1
    info = StructureInfo(pdb_file)
    classified = info.classify_hetatms()
    health = info.inspect_health()
    print(f"File           : {info.path}")
    print(f"Format         : {'PDBQT' if info.is_pdbqt else 'PDB'}")
    print(f"Total atoms    : {len(info.atoms)}")
    print(f"Heavy atoms    : {info.heavy_atom_count()}")
    print(f"Chains         : {', '.join(info.chains) if info.chains else '-'}")
    print(f"Protein res    : {len(info.protein_residues)}")
    print(f"Waters         : {health.water_count}")
    print(f"Hetero res     : {info.het_residues}")
    print(f"Zn atoms       : {info.zn_atoms}")
    print(f"Other metals   : {info.metals}")
    if info.heavy_atom_count() > 0:
        print(f"Rg (heavy)     : {info.radius_of_gyration():.3f} A")
        print(f"Optimal box    : {info.optimal_box_size()} A")
    print("\nChain Summary:")
    for row in info.chain_summary():
        ch = row["chain"] or "(blank)"
        print(
            f"  Chain {ch:<3}: {row['protein_residues']} res, {row['heavy_atoms']} heavy atoms, "
            f"{row['cofactors']} cofactor(s), {row['metals']} metal(s), {row['ligands']} ligand(s), {row['waters']} water(s)"
        )
    if classified["cofactors"]:
        print("\nBiological Cofactors:")
        for h in classified["cofactors"]:
            print(f"  {h.selection:<16} ({h.atom_count} heavy atoms)")
    if classified["metals"]:
        print("\nMetal Ions:")
        for h in classified["metals"]:
            print(f"  {h.selection:<16} (default charge {h.default_charge:+.2f})")
    if classified["ligands"]:
        print("\nCo-Crystal Ligands:")
        for h in classified["ligands"]:
            print(f"  {h.selection:<16} ({h.atom_count} heavy atoms)")
    print("\nReceptor Health:")
    if health.warnings:
        for w in health.warnings:
            print(f"  [WARN] {w}")
    else:
        print("  Clean — no altlocs, chain breaks, or missing backbone atoms detected.")
    return 0


def _cmd_prep_ligands(
    inputs: list[Path],
    out_dir: Path,
    ph: float,
    protonate: bool,
    workers: int,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    proj = Project(name=out_dir.name, location=out_dir.parent)
    items = ingest_ligands(inputs, proj.ligands_dir)
    for item in items:
        proj.add_ligand(item)

    cfg = CarbonDockConfig.load()
    prepare_ligand_batch(
        items,
        project=proj,
        ph=ph,
        protonate=protonate,
        strip_salts=cfg.protonation.strip_salts,
        standardize_tautomers=cfg.protonation.standardize_tautomers,
        max_workers=workers,
        tools=ToolRegistry.from_config(cfg),
    )
    ok_count = sum(1 for i in items if i.status == LigandStatus.READY)
    fail_count = sum(1 for i in items if i.status == LigandStatus.FAILED)
    for item in items:
        if item.status == LigandStatus.READY:
            print(
                f"[OK] {item.id} ({item.name}) -> {item.prepared_pdbqt} "
                f"(HA={item.descriptors.heavy_atoms}, Rg={item.descriptors.radius_of_gyration:.2f} A)"
            )
        else:
            print(f"[FAIL] {item.id} ({item.name}): {item.error}", file=sys.stderr)
    print(f"\nPrepared {ok_count}/{len(items)} ligands ({fail_count} failed).")
    return 0 if fail_count == 0 else 1


def _cmd_prep_receptor(
    pdb_file: Path,
    out_dir: Path,
    ph: float,
    forcefield: str,
    keep_metals: bool,
    *,
    chains: str = "",
    keep_cofactors: str = "",
    keep_waters: bool = False,
    water_cutoff: float = 4.5,
    water_ref: str = "",
) -> int:
    if not pdb_file.is_file():
        if is_pdb_code(str(pdb_file)):
            pdb_file = fetch_pdb_from_rcsb(str(pdb_file), out_dir)
            print(f"Fetched PDB   : {pdb_file}")
        else:
            print(f"Error: file not found (and not a valid 4-char PDB ID): {pdb_file}", file=sys.stderr)
            return 1
    selected_chains = [c.strip() for c in chains.split(",") if c.strip()]
    kept_cofactors = [c.strip() for c in keep_cofactors.split(",") if c.strip()]
    rec = Receptor(
        name=pdb_file.stem,
        source_path=pdb_file,
        keep_metals=keep_metals,
        selected_chains=selected_chains,
        kept_cofactors=kept_cofactors,
        keep_waters=keep_waters,
        water_distance_cutoff=water_cutoff,
        water_reference_selection=water_ref.strip(),
    )
    prepare_receptor(rec, output_dir=out_dir, ph=ph, forcefield=forcefield)
    print(f"Receptor PDB  : {rec.prepared_pdb}")
    print(f"Receptor PDBQT: {rec.prepared_pdbqt}")
    if selected_chains:
        print(f"Chains kept   : {', '.join(selected_chains)}")
    if kept_cofactors:
        print(f"Cofactors kept: {', '.join(kept_cofactors)}")
    if keep_waters:
        print(f"Waters kept   : within {water_cutoff:.1f} A of {water_ref.strip() or 'primary ligand'}")
    print(f"Zn atoms      : {rec.zn_atoms}")
    print(f"Other metals  : {rec.metals}")
    return 0


def _cmd_build_complex(receptor_pdb: Path, ligand_pose: Path, out_pdb: Path) -> int:
    if not receptor_pdb.is_file():
        print(f"Error: receptor file not found: {receptor_pdb}", file=sys.stderr)
        return 1
    if not ligand_pose.is_file():
        print(f"Error: ligand pose file not found: {ligand_pose}", file=sys.stderr)
        return 1
    written = build_complex_pdb(receptor_pdb, ligand_pose, out_pdb)
    info = StructureInfo(written)
    print(f"Built complex : {written} ({len(info.atoms)} atoms)")
    return 0


def _cmd_export_plip(xml_files: list[Path], out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    proj = Project(name="PLIP_Export", location=out_dir.parent)
    reports: list[PLIPReport] = []
    for idx, xml_path in enumerate(xml_files, start=1):
        if not xml_path.is_file():
            print(f"Error: XML file not found: {xml_path}", file=sys.stderr)
            return 1
        lig_id = f"lig_{idx:04d}"
        rep = parse_plip_xml(xml_path, ligand_id=lig_id, ligand_name=xml_path.stem)
        reports.append(rep)
        stem = pose_export_prefix(rep.receptor_name, rep.ligand_name, lig_id, rep.pose_id)
        export_report_json(rep, out_dir / f"{stem}_plip.json")
        export_report_csv(rep, out_dir / f"{stem}_plip.csv")
        if _has_xlsxwriter():
            export_report_xlsx(rep, out_dir / f"{stem}_plip.xlsx")
        proj.add_ligand(
            LigandItem(
                id=lig_id,
                name=rep.ligand_name or xml_path.stem,
                source_path=xml_path,
                format="xml",
                status=LigandStatus.COMPLETED,
                target_poses=[PoseResult(pose_id=1, affinity_kcal=0.0)],
            )
        )

    prefix = series_export_prefix(None, reports)
    summary_csv, ifp_csv = export_series_csv(proj, reports, out_dir, prefix=prefix)
    print(f"Series summary CSV: {summary_csv}")
    print(f"IFP matrix CSV    : {ifp_csv}")
    wrote_xlsx = False
    if _has_xlsxwriter():
        xlsx_path = export_series_xlsx(proj, reports, out_dir / f"{prefix}_summary.xlsx")
        wrote_xlsx = True
        print(f"Series workbook   : {xlsx_path}")
    cit_path = export_citations_txt(None, out_dir / f"{prefix}_citations.txt", reports=reports, include_xlsx=wrote_xlsx)
    print(f"Citations TXT     : {cit_path}")
    return 0


def _cmd_rmsd(reference: Path, pose: Path) -> int:
    val = compute_heavy_atom_rmsd(reference, pose)
    print(f"Heavy-atom RMSD: {val:.4f} A")
    return 0


def _cmd_ifp_heatmap(xml_files: list[Path], out_svg: Path, top_n: int) -> int:
    reports: list[PLIPReport] = []
    for idx, xml_path in enumerate(xml_files, start=1):
        if not xml_path.is_file():
            print(f"Error: XML file not found: {xml_path}", file=sys.stderr)
            return 1
        reports.append(parse_plip_xml(xml_path, ligand_id=f"lig_{idx:04d}", ligand_name=xml_path.stem))
    written = export_ifp_heatmap_svg(reports, out_svg, top_n_features=top_n)
    print(f"IFP heatmap SVG: {written}")
    return 0


def _cmd_report(project_json: Path, out_html: Path | None) -> int:
    if not project_json.is_file():
        print(f"Error: project manifest not found: {project_json}", file=sys.stderr)
        return 1
    proj = load_project(project_json)
    reports: list[PLIPReport] = []
    seen_keys: set[tuple[str, int]] = set()
    rec_name = proj.target.name if proj.target else ""
    for lig in proj.ligands:
        for pose in (*lig.target_poses, *lig.offtarget_poses):
            key = (lig.id, pose.pose_id)
            if key in seen_keys:
                continue
            candidates = []
            if pose.plip_report_path:
                candidates.append(Path(pose.plip_report_path))
            candidates.append(proj.ligand_results_dir(lig.id) / "plip" / f"pose_{pose.pose_id:02d}" / "report.xml")
            xml_file = next((c for c in candidates if c.is_file()), None)
            if xml_file is None:
                continue
            try:
                reports.append(
                    parse_plip_xml(
                        xml_file,
                        ligand_id=lig.id,
                        ligand_name=lig.name,
                        receptor_name=rec_name,
                        pose_id=pose.pose_id,
                    )
                )
                seen_keys.add(key)
            except Exception:
                continue
    prefix = series_export_prefix(proj, reports)
    dest = out_html if out_html is not None else (proj.results_dir / f"{prefix}_report.html")
    written = export_html_report(proj, dest, reports=reports)
    print(f"HTML Report: {written} ({len(proj.ligands)} ligands, {len(reports)} PLIP report(s))")
    return 0


def _cmd_run(workflow_json: Path, prep_only: bool) -> int:
    if not workflow_json.is_file():
        print(f"Error: workflow spec not found: {workflow_json}", file=sys.stderr)
        return 1
    registry = ToolRegistry.from_config(CarbonDockConfig.load())
    proj = run_headless_workflow(workflow_json, prep_only=prep_only, tools=registry)
    print(f"Project  : {proj.work_dir}")
    print(f"Manifest : {proj.manifest_path}")
    print(f"Ligands  : {len(proj.ligands)}")
    return 0


def _cmd_detect_pockets(receptor_pdb: Path, ligand: Path | None, backend: str, top: int) -> int:
    if not receptor_pdb.is_file():
        print(f"Error: receptor file not found: {receptor_pdb}", file=sys.stderr)
        return 1

    registry = ToolRegistry.from_config(CarbonDockConfig.load())
    ligands: list[LigandItem] = []
    if ligand is not None:
        if not ligand.is_file():
            print(f"Error: ligand file not found: {ligand}", file=sys.stderr)
            return 1
        with tempfile.TemporaryDirectory(prefix="carbondock_pocket_lig_") as tmp:
            tmp_dir = Path(tmp)
            items = ingest_ligands([ligand], tmp_dir)
            obabel = registry.find_executable("obabel")
            runner = TaskRunner() if obabel is not None else None
            for idx, item in enumerate(items, start=1):
                item.descriptors = compute_descriptors(item.source_path, item.smiles, obabel_bin=obabel)
                if item.descriptors.heavy_atoms <= 0 and obabel is not None and runner is not None:
                    tmp_pdb = tmp_dir / f"lig_{idx}.pdb"
                    res = runner.run(
                        TaskSpec(
                            name=f"obabel:{item.name}",
                            command=[str(obabel), str(item.source_path), "-O", str(tmp_pdb)],
                            cwd=tmp_dir,
                        )
                    )
                    if res.ok and tmp_pdb.is_file():
                        item.descriptors = compute_descriptors(tmp_pdb, item.smiles, obabel_bin=obabel)
            ligands.extend(items)

    pockets = detect_and_rank_pockets(
        receptor_pdb,
        ligands=ligands or None,
        backend=backend,
        tools=registry,
        max_pockets=max(1, top),
    )
    if not pockets:
        print("No binding pockets detected.")
        return 0

    print(f"Detected {len(pockets)} pocket(s) for {receptor_pdb.name}:")
    for p in pockets[:top]:
        fit = (
            f" | Fit: {p.ligand_fit_status} ({p.ligand_fit_score:.1f}%)"
            if p.ligand_fit_score is not None
            else ""
        )
        box = p.recommended_box_size or p.dimensions
        res_str = ", ".join(p.residues[:6]) + (" ..." if len(p.residues) > 6 else "")
        agree_str = f"  agree={p.agreement_count}/{p.agreement_total}" if p.agreement_total >= 2 else ""
        print(
            f"  #{p.rank:<2d} {p.pocket_id:<14s} [{p.backend}]{agree_str} "
            f"vol={p.volume:7.1f} A^3  center=({p.center[0]:.2f}, {p.center[1]:.2f}, {p.center[2]:.2f})  "
            f"box=({box[0]:.1f}, {box[1]:.1f}, {box[2]:.1f}){fit}"
        )
        if res_str:
            print(f"      residues: {res_str}")
    return 0


def _cmd_bundle(project_path: Path, out_zip: Path | None = None) -> int:
    proj = load_project(project_path)
    cfg = CarbonDockConfig.load()
    target = out_zip if out_zip is not None else proj.work_dir / f"{proj.name}.carbondock.zip"
    saved = export_reproducibility_bundle(proj, target, config=cfg)
    print(f"Reproducibility bundle saved: {saved}")
    return 0


def _cmd_reproduce(bundle_zip: Path, *, verify_only: bool = True) -> int:
    result = verify_reproducibility_bundle(bundle_zip)
    print(f"Bundle: {result['bundle']}")
    print(f"Verified files: {result['verified_files']}")
    if result["missing_files"]:
        print("Missing files:")
        for f in result["missing_files"]:
            print(f"  - {f}")
    if result["hash_mismatches"]:
        print("SHA-256 mismatches:")
        for m in result["hash_mismatches"]:
            print(f"  - {m['file']}: expected={m['expected'][:12]} actual={m['actual'][:12]}")
    if result["version_diffs"]:
        print("Environment version differences:")
        for d in result["version_diffs"]:
            print(f"  - {d['package']}: recorded={d['recorded']} current={d['current']}")
    if verify_only:
        print("Integrity status:", "OK" if result["ok"] else "FAILED")
    return 0 if result["ok"] else 1


def _cmd_admet(
    project_path: Path,
    *,
    backend: str = "auto",
    use_cache: bool = True,
    out_path: Path | None = None,
) -> int:
    from carbondock.analysis.admet_service import (
        export_admet_csv,
        export_admet_xlsx,
        has_admet_ai,
        predict_admet_for_project,
    )

    cfg = CarbonDockConfig.load()
    eff_backend = str(backend or "auto").strip().lower()
    if eff_backend == "admet-ai" and not has_admet_ai(cfg):
        print(
            "ADMET-AI plugin is not installed. Run: carbondock-cli install-tool admet-ai",
            file=sys.stderr,
        )
        return 1
    used_ml = eff_backend != "rdkit" and has_admet_ai(cfg)
    proj = load_project(project_path)
    results = predict_admet_for_project(
        proj,
        config=cfg,
        backend=eff_backend,
        use_cache=use_cache,
        save=True,
    )
    if not results:
        print("No SMILES-bearing ligands produced ADMET predictions.")
        return 0
    print(f"{'Ligand':<18} {'Basis':<16} {'Domain':<14} {'hERG':>6} {'AMES':>6} {'DILI':>6} {'Sol':>7}  Flags")
    for lig in proj.ligands:
        prof = results.get(lig.id)
        if not prof:
            continue
        preds = prof.get("predictions") or {}
        basis = str(prof.get("basis") or "-")
        dom = str((prof.get("applicability") or {}).get("domain_status") or "-")
        def _fv(k: str, _p: dict[str, object] = preds) -> str:
            v = _p.get(k)
            return f"{float(v):.2f}" if isinstance(v, (int, float)) else "-"
        flags = "; ".join(list(prof.get("high_risk_flags") or []) + list(prof.get("caution_flags") or [])) or "-"
        print(
            f"{lig.id:<18} {basis:<16} {dom:<14} {_fv('hERG'):>6} {_fv('AMES'):>6} {_fv('DILI'):>6} "
            f"{_fv('Solubility_AqSolDB'):>7}  {flags}"
        )
    if used_ml:
        print("\nNote: Computational ML ADMET predictions (ADMET-AI) — requires experimental confirmation.")
    else:
        print(
            "\nNote: Empirical RDKit ADMET estimates (ESOL, BOILED-Egg, Pfizer 3/75, PAINS/Brenk) — "
            "install ADMET-AI via 'carbondock-cli install-tool admet-ai' for ML predictions."
        )
    if out_path is not None and results:
        if out_path.suffix.lower() == ".xlsx":
            written = export_admet_xlsx(proj, out_path)
        else:
            written = export_admet_csv(proj, out_path)
        print(f"Exported ADMET table: {written}")
    return 0


def _cmd_import_assays(project_path: Path, table_path: Path) -> int:
    from carbondock.analysis.medchem_sar import import_experimental_assays
    from carbondock.core.project_io import save_project

    proj = load_project(project_path)
    summary = import_experimental_assays(proj, table_path)
    save_project(proj)
    print(
        f"Imported experimental assays: matched={summary['matched']}, "
        f"unmatched={summary['unmatched']}, skipped={summary['skipped']}, "
        f"types={', '.join(summary['assay_types']) or '-'}"
    )
    return 0


def _cmd_sar(project_path: Path, *, core_smarts: str | None = None, min_tanimoto: float = 0.55) -> int:
    from carbondock.analysis.medchem_sar import (
        compute_activity_cliffs,
        compute_pareto_mpo,
        compute_rgroup_decomposition,
    )

    proj = load_project(project_path)
    pareto = compute_pareto_mpo(proj.ligands)
    cliffs = compute_activity_cliffs(proj.ligands, min_tanimoto=min_tanimoto)
    rgroup = compute_rgroup_decomposition(proj.ligands, core_smarts=core_smarts)

    print(f"=== Pareto MPO ({len(pareto)} ligand(s)) ===")
    for row in pareto[:10]:
        opt = "*" if row["pareto_optimal"] else " "
        print(
            f"  F{row['pareto_front']}{opt} {row['ligand_id']:<12} {row['ligand_name']:<20} "
            f"[{row['potency_basis']}] val={row['potency_value']} QED={row['qed']}"
        )

    cliff_pairs = cliffs["pairs"]
    n_cliffs = sum(1 for p in cliff_pairs if p["is_cliff"])
    print(f"\n=== Activity Cliffs ({n_cliffs} cliff(s) / {len(cliff_pairs)} pair(s), basis={cliffs['metric_basis']}) ===")
    for p in cliff_pairs[:10]:
        tag = "CLIFF" if p["is_cliff"] else ("MMP" if p["is_mmp_candidate"] else "pair")
        print(
            f"  [{tag:5s}] {p['ligand_a_name']} vs {p['ligand_b_name']}: "
            f"Tc={p['tanimoto']:.3f} {cliffs['metric_label']}={p['delta_metric']:.2f} SALI={p['sali']:.1f}"
        )

    print(f"\n=== R-Group Series (matched={rgroup['matched_count']}, R={','.join(rgroup['rgroup_labels']) or '-'}) ===")
    if rgroup.get("note"):
        print(f"  Note: {rgroup['note']}")
    return 0


def _cmd_install_tool(name: str, *, dry_run: bool = False) -> int:
    plan = build_install_plan(name)
    print(f"Component  : {plan.display_name}")
    print(f"Method     : {plan.method}")
    print(f"Supported  : {plan.supported}")
    if plan.download_url:
        print(f"Source URL : {plan.download_url}")
    if plan.command:
        print(f"Command    : {' '.join(plan.command)}")
    if plan.target_path:
        print(f"Target     : {plan.target_path}")
    if plan.notes:
        print(f"Notes      : {plan.notes}")
    if dry_run:
        return 0 if plan.supported else 1
    cfg = CarbonDockConfig.load()
    reg = ToolRegistry.from_config(cfg)
    res = install_component(name, config=cfg, tools=reg, on_output=print)
    if res.ok:
        print(f"[OK] {res.message}")
        return 0
    print(f"[FAIL] {res.error}", file=sys.stderr)
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="carbondock-cli",
        description="CarbonDock — Cross-Platform Molecular Docking CLI",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("check-env", help="Inspect Python dependencies and external docking binaries")

    set_tool_p = sub.add_parser("set-tool", help="Register a custom path for a missing external tool")
    set_tool_p.add_argument("name", help=f"Tool name ({', '.join(KNOWN_TOOLS)})")
    set_tool_p.add_argument("path", type=Path, help="Path to the executable or parameter file")

    scan_p = sub.add_parser("scan-tools", help="Scan a folder for external docking/chemistry tools and save them")
    scan_p.add_argument("directory", type=Path, help="Directory to scan")

    inspect_p = sub.add_parser("inspect", help="Inspect a PDB or PDBQT structure file")
    inspect_p.add_argument("pdb_file", type=Path, help="Path to a .pdb or .pdbqt file")

    dpock = sub.add_parser("detect-pockets", help="Detect receptor binding pockets and score ligand fit")
    dpock.add_argument("receptor_pdb", type=Path, help="Path to receptor .pdb or .pdbqt")
    dpock.add_argument("--ligand", type=Path, default=None, help="Optional ligand file to score pocket fit")
    dpock.add_argument(
        "--backend",
        choices=["auto", "consensus", "pykvfinder", "fpocket", "p2rank", "builtin"],
        default="auto",
        help="Pocket detection backend (default: auto; consensus uses pyKVFinder + fpocket only)",
    )
    dpock.add_argument("--top", type=int, default=5, help="Maximum number of ranked pockets to show (default: 5)")

    plig = sub.add_parser("prep-ligands", help="Ingest and prepare single or batch ligands into PDBQT")
    plig.add_argument("inputs", nargs="+", type=Path, help="Ligand files or directories")
    plig.add_argument("--out", required=True, type=Path, help="Output project directory")
    plig.add_argument("--ph", type=float, default=7.4, help="Target protonation pH (default: 7.4)")
    plig.add_argument("--no-protonate", action="store_true", help="Disable pH-based protonation")
    plig.add_argument("--workers", type=int, default=1, help="Parallel worker count")

    prec = sub.add_parser("prep-receptor", help="Prepare a receptor PDB/PDBQT or RCSB PDB ID for docking")
    prec.add_argument("pdb_file", type=Path, help="Path to receptor .pdb/.pdbqt or 4-character RCSB PDB ID")
    prec.add_argument("--out", required=True, type=Path, help="Output directory")
    prec.add_argument("--ph", type=float, default=7.4, help="Target protonation pH (default: 7.4)")
    prec.add_argument("--ff", default="AMBER", help="Forcefield for PDB2PQR (default: AMBER)")
    prec.add_argument("--keep-metals", action="store_true", help="Keep non-Zn metal ions")
    prec.add_argument("--chains", default="", help="Comma-separated chains to retain (e.g. A,B)")
    prec.add_argument("--keep-cofactors", default="", help="Comma-separated cofactor selections (e.g. A:HEM:500)")
    prec.add_argument("--keep-waters", action="store_true", help="Retain crystallographic waters near the binding site")
    prec.add_argument("--water-cutoff", type=float, default=4.5, help="Water retention cutoff in Angstroms (default: 4.5)")
    prec.add_argument("--water-ref", default="", help="Reference selection for water retention (e.g. A:JXM:1876)")

    bcomp = sub.add_parser("build-complex", help="Assemble a normalized protein-ligand complex PDB")
    bcomp.add_argument("receptor_pdb", type=Path, help="Receptor PDB/PDBQT path")
    bcomp.add_argument("ligand_pose", type=Path, help="Ligand pose PDB/PDBQT path")
    bcomp.add_argument("--out", required=True, type=Path, help="Output complex PDB path")

    eplip = sub.add_parser("export-plip", help="Export PLIP XML reports to JSON/CSV/IFP/XLSX")
    eplip.add_argument("xml_files", nargs="+", type=Path, help="PLIP report.xml paths")
    eplip.add_argument("--out", required=True, type=Path, help="Output directory")

    rmsd_p = sub.add_parser("rmsd", help="Compute heavy-atom RMSD between reference and pose")
    rmsd_p.add_argument("reference", type=Path, help="Reference ligand PDB/SDF/MOL2")
    rmsd_p.add_argument("pose", type=Path, help="Docked pose PDB/SDF/MOL2")

    hmap = sub.add_parser("ifp-heatmap", help="Generate an SVG Interaction Fingerprint heatmap")
    hmap.add_argument("xml_files", nargs="+", type=Path, help="PLIP report.xml paths")
    hmap.add_argument("--out", required=True, type=Path, help="Output SVG path")
    hmap.add_argument("--top", type=int, default=25, help="Max interaction columns (default: 25)")

    rep_p = sub.add_parser("report", help="Generate a standalone offline HTML report from project.carbondock.json")
    rep_p.add_argument("project_json", type=Path, help="Path to project.carbondock.json")
    rep_p.add_argument("--out", type=Path, default=None, help="Output HTML report path")

    run_p = sub.add_parser("run", help="Run a headless JSON batch docking + PLIP workflow")
    run_p.add_argument("workflow_json", type=Path, help="Path to workflow JSON spec")
    run_p.add_argument("--prep-only", action="store_true", help="Only prepare inputs and boxes")

    bundle_p = sub.add_parser("bundle", help="Export a verifiable .carbondock.zip reproducibility bundle")
    bundle_p.add_argument("project_path", type=Path, help="Path to project.carbondock.json or .cdock")
    bundle_p.add_argument("--out", type=Path, default=None, help="Output .carbondock.zip path")

    repro_p = sub.add_parser("reproduce", help="Verify SHA-256 hashes and versions of a .carbondock.zip bundle")
    repro_p.add_argument("bundle_zip", type=Path, help="Path to .carbondock.zip")
    repro_p.add_argument("--verify-only", action="store_true", help="Only verify integrity and environment drift")

    admet_p = sub.add_parser("admet", help="Run ADMET predictions (ADMET-AI ML or RDKit Empirical fallback)")
    admet_p.add_argument("project_path", type=Path, help="Path to project.carbondock.json or .cdock")
    admet_p.add_argument(
        "--backend",
        choices=("auto", "admet-ai", "rdkit"),
        default="auto",
        help="ADMET backend: auto (ML if installed, else RDKit empirical), admet-ai, or rdkit",
    )
    admet_p.add_argument("--no-cache", action="store_true", help="Bypass cached ADMET predictions in .cdock")
    admet_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output path (.csv or .xlsx) to export ADMET predictions",
    )

    imp_p = sub.add_parser("import-assays", help="Import experimental IC50/Ki/Kd/pActivity CSV/TSV into a project")
    imp_p.add_argument("project_path", type=Path, help="Path to project.carbondock.json or .cdock")
    imp_p.add_argument("table_path", type=Path, help="CSV or TSV bioactivity table")

    sar_p = sub.add_parser("sar", help="Summarize Pareto MPO, activity cliffs, and R-group decomposition")
    sar_p.add_argument("project_path", type=Path, help="Path to project.carbondock.json or .cdock")
    sar_p.add_argument("--core-smarts", default=None, help="Optional core SMARTS/SMILES for R-group decomposition")
    sar_p.add_argument("--min-tanimoto", type=float, default=0.55, help="Minimum Tanimoto cutoff for cliffs (default: 0.55)")

    inst_p = sub.add_parser("install-tool", help="Install an optional engine, Python package, or plugin")
    inst_p.add_argument("name", help=f"Component name ({', '.join(INSTALLABLE_KEYS)})")
    inst_p.add_argument("--dry-run", action="store_true", help="Show install plan without downloading or installing")

    return parser


def main(argv: list[str] | None = None) -> int:
    import os
    from carbondock.core.logging_setup import configure_terminal_logging

    configure_terminal_logging(os.environ.get("CARBONDOCK_LOG_LEVEL") or "WARNING")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check-env":
        return _cmd_check_env()
    if args.command == "set-tool":
        return _cmd_set_tool(args.name, args.path)
    if args.command == "scan-tools":
        return _cmd_scan_tools(args.directory)
    if args.command == "inspect":
        return _cmd_inspect(args.pdb_file)
    if args.command == "detect-pockets":
        return _cmd_detect_pockets(args.receptor_pdb, args.ligand, args.backend, args.top)
    if args.command == "prep-ligands":
        return _cmd_prep_ligands(
            args.inputs,
            out_dir=args.out,
            ph=args.ph,
            protonate=not args.no_protonate,
            workers=args.workers,
        )
    if args.command == "prep-receptor":
        return _cmd_prep_receptor(
            args.pdb_file,
            out_dir=args.out,
            ph=args.ph,
            forcefield=args.ff,
            keep_metals=args.keep_metals,
            chains=args.chains,
            keep_cofactors=args.keep_cofactors,
            keep_waters=args.keep_waters,
            water_cutoff=args.water_cutoff,
            water_ref=args.water_ref,
        )
    if args.command == "build-complex":
        return _cmd_build_complex(args.receptor_pdb, args.ligand_pose, args.out)
    if args.command == "export-plip":
        return _cmd_export_plip(args.xml_files, args.out)
    if args.command == "rmsd":
        return _cmd_rmsd(args.reference, args.pose)
    if args.command == "ifp-heatmap":
        return _cmd_ifp_heatmap(args.xml_files, args.out, args.top)
    if args.command == "report":
        return _cmd_report(args.project_json, out_html=args.out)
    if args.command == "run":
        return _cmd_run(args.workflow_json, prep_only=args.prep_only)
    if args.command == "bundle":
        return _cmd_bundle(args.project_path, out_zip=args.out)
    if args.command == "reproduce":
        return _cmd_reproduce(args.bundle_zip, verify_only=True)
    if args.command == "admet":
        return _cmd_admet(
            args.project_path,
            backend=args.backend,
            use_cache=not args.no_cache,
            out_path=args.out,
        )
    if args.command == "import-assays":
        return _cmd_import_assays(args.project_path, args.table_path)
    if args.command == "sar":
        return _cmd_sar(args.project_path, core_smarts=args.core_smarts, min_tanimoto=args.min_tanimoto)
    if args.command == "install-tool":
        return _cmd_install_tool(args.name, dry_run=args.dry_run)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
