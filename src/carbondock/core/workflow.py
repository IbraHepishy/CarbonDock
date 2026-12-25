"""Reproducible headless JSON batch workflow runner for CLI and HPC execution."""

from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
from typing import Any

from carbondock.analysis.analytics import export_ifp_heatmap_svg
from carbondock.analysis.consensus import compute_consensus_ranking
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.plip_export import series_export_prefix
from carbondock.analysis.plip_service import PLIPService, _has_xlsxwriter
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.filters import FilterCriteria, evaluate_filter, has_brenk_alert, has_pains_alert
from carbondock.chemistry.ligand_prep import (
    expand_undefined_stereoisomers,
    ingest_ligands,
    ingest_pasted_smiles,
    prepare_ligand_batch,
)
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, is_pdb_code
from carbondock.chemistry.pockets import detect_and_rank_pockets
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.citations import export_citations_txt
from carbondock.core.config import CarbonDockConfig, VinaConfig
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandStatus,
    Project,
    Receptor,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import create_project_dirs, save_project
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingJob
from carbondock.engines.smina_engine import SminaEngine
from carbondock.engines.vina_engine import VinaEngine


def _resolve_path(raw: str | Path, base_dir: Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base_dir / p).resolve()


def _resolve_receptor_source(raw: str | Path, base_dir: Path, dest_dir: Path) -> Path:
    """Resolve a receptor as a local file path or fetch it from RCSB PDB by 4-char PDB code."""
    local = _resolve_path(raw, base_dir)
    if local.is_file():
        return local
    if is_pdb_code(str(raw)):
        return fetch_pdb_from_rcsb(str(raw), dest_dir)
    return local


def _parse_program(raw: str) -> DockingProgram:
    norm = raw.strip().lower()
    mapping = {
        "vina": DockingProgram.VINA,
        "autodock vina": DockingProgram.VINA,
        "ad4": DockingProgram.AD4,
        "autodock4": DockingProgram.AD4,
        "ad4zn": DockingProgram.AD4ZN,
        "autodockzn": DockingProgram.AD4ZN,
        "autodock4zn": DockingProgram.AD4ZN,
        "smina": DockingProgram.SMINA,
        "gnina": DockingProgram.GNINA,
    }
    if norm in mapping:
        return mapping[norm]
    return DockingProgram(raw)


def _select_engine(program: DockingProgram, cfg: CarbonDockConfig, para_file: Path | None, tools: ToolRegistry):
    if program == DockingProgram.VINA:
        return VinaEngine(config=cfg.vina, tools=tools)
    if program == DockingProgram.SMINA:
        smina_vcfg = VinaConfig(
            cpu=cfg.smina.cpu,
            exhaustiveness=cfg.smina.exhaustiveness,
            num_poses=cfg.smina.num_poses,
            scoring=cfg.smina.scoring,
            seed=cfg.smina.seed,
        )
        return SminaEngine(use_gnina=False, config=smina_vcfg, tools=tools)
    if program == DockingProgram.GNINA:
        gnina_vcfg = VinaConfig(
            cpu=cfg.gnina.cpu,
            exhaustiveness=cfg.gnina.exhaustiveness,
            num_poses=cfg.gnina.num_poses,
            scoring=cfg.gnina.scoring,
            seed=cfg.gnina.seed,
        )
        return SminaEngine(
            use_gnina=True,
            cnn_scoring=cfg.gnina.cnn_scoring,
            cnn_model=cfg.gnina.cnn_model,
            no_gpu=cfg.gnina.no_gpu,
            config=gnina_vcfg,
            tools=tools,
        )
    return AD4Engine(
        is_zn=(program == DockingProgram.AD4ZN),
        config=cfg.ad4,
        parameter_file=para_file,
        tools=tools,
    )


def _engine_slug(program: DockingProgram) -> str:
    return program.value.lower().replace(" ", "_").replace("-", "_")


def _parse_programs_list(spec: dict[str, Any]) -> list[DockingProgram]:
    raw_list = spec.get("selected_engines") or spec.get("programs")
    if isinstance(raw_list, list) and raw_list:
        parsed: list[DockingProgram] = []
        for entry in raw_list:
            eng = _parse_program(str(entry))
            if eng not in parsed:
                parsed.append(eng)
        if parsed:
            return parsed
    return [_parse_program(str(spec.get("program", "AutoDock Vina")))]


def run_headless_workflow(
    spec_path: Path | str,
    prep_only: bool = False,
    tools: ToolRegistry | None = None,
) -> Project:
    """Execute a complete reproducible docking + consensus + PLIP + HTML report workflow from JSON."""
    spec_file = Path(spec_path).resolve()
    base_dir = spec_file.parent
    spec: dict[str, Any] = json.loads(spec_file.read_text(encoding="utf-8"))

    tools = tools or ToolRegistry()
    cfg = CarbonDockConfig.from_dict(spec.get("config", {})) if "config" in spec else CarbonDockConfig()

    engines = _parse_programs_list(spec)
    program = engines[0]
    is_consensus = len(engines) >= 2
    consensus_method = str(spec.get("consensus_method", cfg.consensus.method))
    ecr_sigma = float(spec.get("ecr_sigma", cfg.consensus.ecr_sigma))
    pose_rmsd_cutoff = float(spec.get("pose_rmsd_cutoff", cfg.consensus.pose_rmsd_cutoff))
    mode = DockingMode(spec.get("mode", DockingMode.BATCH.value))
    location = _resolve_path(spec.get("location", base_dir), base_dir)
    para_file = _resolve_path(spec["para_file"], base_dir) if spec.get("para_file") else None

    project = Project(
        name=str(spec.get("project_name", "CarbonDock_Workflow")),
        location=location,
        program=program,
        selected_engines=engines,
        consensus_method=consensus_method,
        mode=mode,
        ph=float(spec.get("ph", 7.4)),
        para_file=para_file,
    )
    create_project_dirs(project, rename_existing=bool(spec.get("rename_existing", True)))

    rec_prep_raw: dict[str, Any] = spec.get("receptor_prep") if isinstance(spec.get("receptor_prep"), dict) else {}

    def _rec_opt(key: str, default: Any = None) -> Any:
        if key in rec_prep_raw:
            return rec_prep_raw[key]
        if key in spec:
            return spec[key]
        return default

    target_src = _resolve_receptor_source(spec["target"], base_dir, project.receptors_dir)
    selected_chains_raw = _rec_opt("selected_chains", []) or []
    kept_cofactors_raw = _rec_opt("kept_cofactors", []) or []
    has_explicit_metals = ("kept_metals" in rec_prep_raw) or ("kept_metals" in spec)
    kept_metals_raw = _rec_opt("kept_metals", []) or []
    custom_metal_charges_raw = _rec_opt("custom_metal_charges", {}) or {}
    keep_waters_val = bool(_rec_opt("keep_waters", cfg.receptor_prep.keep_waters))
    water_cutoff_val = float(_rec_opt("water_distance_cutoff", cfg.receptor_prep.water_distance_cutoff))
    water_ref_val = str(_rec_opt("water_reference_selection", "") or "")

    target = Receptor(
        name=target_src.stem.replace(" ", "_"),
        source_path=target_src,
        keep_metals=bool(kept_metals_raw) if has_explicit_metals else bool(_rec_opt("keep_metals", False)),
        needs_preparation=(target_src.suffix.lower() != ".pdbqt"),
        selected_chains=[str(c) for c in selected_chains_raw],
        kept_cofactors=[str(c) for c in kept_cofactors_raw],
        kept_metals=[str(m) for m in kept_metals_raw],
        metal_selection_explicit=has_explicit_metals,
        custom_metal_charges={str(k): float(v) for k, v in custom_metal_charges_raw.items()},
        keep_waters=keep_waters_val,
        water_distance_cutoff=water_cutoff_val,
        water_reference_selection=water_ref_val,
    )
    project.target = target

    # Optional co-crystal extraction for redocking and/or reference RMSD
    extracted_cocrystal: Path | None = None
    extract_sel = str(spec.get("extract_cocrystal", "") or "").strip()
    if extract_sel and target_src.is_file():
        t_info = StructureInfo(target_src)
        safe_tag = extract_sel.replace(":", "_")
        extracted_cocrystal = project.receptors_dir / f"{target.name}_cocrystal_{safe_tag}.pdb"
        t_info.extract_het_ligand(extract_sel, extracted_cocrystal)
        project.reference_ligand = extracted_cocrystal
        project.reference_ligand_selection = extract_sel
        if not target.water_reference_selection:
            target.water_reference_selection = extract_sel
    elif spec.get("reference_ligand"):
        project.reference_ligand = _resolve_path(spec["reference_ligand"], base_dir)

    offtarget = None
    if mode == DockingMode.OFF_TARGET and spec.get("offtarget"):
        off_src = _resolve_receptor_source(spec["offtarget"], base_dir, project.receptors_dir)
        offtarget = Receptor(
            name=off_src.stem.replace(" ", "_"),
            source_path=off_src,
            keep_metals=bool(_rec_opt("keep_metals", False)),
            needs_preparation=(off_src.suffix.lower() != ".pdbqt"),
        )
        project.offtarget = offtarget

    prepare_receptor(
        target,
        output_dir=project.receptors_dir,
        ph=project.ph,
        forcefield=cfg.pdb2pqr.forcefield,
        tools=tools,
        project=project,
    )
    if offtarget is not None:
        prepare_receptor(
            offtarget,
            output_dir=project.receptors_dir,
            ph=project.ph,
            forcefield=cfg.pdb2pqr.forcefield,
            tools=tools,
            project=project,
        )

    lig_inputs = [_resolve_path(p, base_dir) for p in spec.get("ligands", [])]
    if bool(spec.get("redock_cocrystal", False)) and extracted_cocrystal is not None:
        lig_inputs.append(extracted_cocrystal)

    smiles_raw = spec.get("smiles")
    smiles_text = ""
    if isinstance(smiles_raw, list):
        smiles_text = "\n".join(str(line) for line in smiles_raw if str(line).strip())
    elif isinstance(smiles_raw, str):
        smiles_text = smiles_raw.strip()

    if not lig_inputs and not smiles_text:
        raise ValueError("Workflow specification requires at least one entry in 'ligands', 'smiles', or 'extract_cocrystal' with 'redock_cocrystal': true")

    enum_stereo = bool(spec.get("enumerate_undefined_stereo", cfg.protonation.enumerate_undefined_stereo))
    max_stereo = int(spec.get("max_stereoisomers", cfg.protonation.max_stereoisomers))

    if lig_inputs:
        items = ingest_ligands(lig_inputs, project.ligands_dir)
        for item in items:
            project.add_ligand(item)

    if smiles_text:
        smi_items, _parsed = ingest_pasted_smiles(
            smiles_text,
            project.ligands_dir,
            start_index=len(project.ligands) + 1,
            enumerate_stereoisomers=enum_stereo,
            max_stereoisomers=max_stereo,
            reference_path=project.reference_ligand,
        )
        for item in smi_items:
            project.add_ligand(item)

    if enum_stereo:
        project.ligands = expand_undefined_stereoisomers(
            project.ligands,
            project.ligands_dir,
            max_stereoisomers=max_stereo,
        )

    prepare_ligand_batch(
        project.ligands,
        project=project,
        ph=project.ph,
        protonate=cfg.protonation.enabled,
        strip_salts=cfg.protonation.strip_salts,
        standardize_tautomers=cfg.protonation.standardize_tautomers,
        max_workers=cfg.batch.max_parallel_ligands,
        skip_failed=cfg.batch.skip_failed,
        tools=tools,
    )

    if "filter" in spec and spec["filter"]:
        allowed_filter_keys = {f.name for f in fields(FilterCriteria)}
        filter_kwargs = {k: v for k, v in spec["filter"].items() if k in allowed_filter_keys}
        criteria = FilterCriteria(**filter_kwargs)
        for lig in project.ligands:
            if lig.status != LigandStatus.READY:
                continue
            pains = has_pains_alert(lig.source_path, lig.smiles) if criteria.exclude_pains else False
            brenk = has_brenk_alert(lig.source_path, lig.smiles) if criteria.exclude_brenk else False
            passed, reasons = evaluate_filter(lig.descriptors, criteria, pains_match=pains, brenk_match=brenk)
            if not passed:
                lig.status = LigandStatus.SKIPPED
                lig.error = "; ".join(reasons)

    box_raw = spec.get("box", {})
    base_box = DockingBox(
        mode=BoxMode(box_raw.get("mode", BoxMode.AUTOMATIC.value)),
        center=tuple(float(v) for v in box_raw["center"]) if box_raw.get("center") else None,  # type: ignore[arg-type]
        size=tuple(float(v) for v in box_raw["size"]) if box_raw.get("size") else None,  # type: ignore[arg-type]
        spacing=float(box_raw.get("spacing", 0.375)),
        selection=str(box_raw.get("selection", "")),
    )

    rec_pdb = target.source_path if target.source_path.is_file() else (target.prepared_pdb or target.source_path)
    rec_info = StructureInfo(rec_pdb)
    box_strategy = str(spec.get("box_strategy", cfg.batch.box_sizing))
    selected_pocket = None
    if base_box.mode == BoxMode.AUTOMATIC and base_box.center is None:
        detected_pockets = detect_and_rank_pockets(
            rec_pdb,
            ligands=project.ligands,
            backend=str(box_raw.get("pocket_backend", "auto")),
            tools=tools,
        )
        if detected_pockets:
            pocket_rank = max(1, int(box_raw.get("pocket_rank", 1)))
            selected_pocket = (
                detected_pockets[pocket_rank - 1]
                if pocket_rank <= len(detected_pockets)
                else detected_pockets[0]
            )
            if selected_pocket.backend in {"pykvfinder", "fpocket"}:
                project.record_tool(selected_pocket.backend)
    target_boxes = compute_series_box(
        rec_info,
        base_box,
        project.ligands,
        strategy=box_strategy,
        pocket=selected_pocket,
        tools=tools,
    )
    if target_boxes:
        project.target_box = next(iter(target_boxes.values()))

    if prep_only:
        save_project(project)
        return project

    score_only = mode == DockingMode.SCORING
    ready_ligs = [l for l in project.ligands if l.status == LigandStatus.READY]
    by_lig = {l.id: l for l in ready_ligs}
    offtarget_name = offtarget.name if offtarget is not None else None

    for lig in ready_ligs:
        lig.status = LigandStatus.DOCKING

    for eng in engines:
        eng_key = eng.value
        eng_slug = _engine_slug(eng)
        engine = _select_engine(eng, cfg, project.para_file, tools)
        jobs: list[DockingJob] = []
        for lig in ready_ligs:
            t_out = (
                project.ligand_results_dir(lig.id) / "target" / eng_slug
                if is_consensus
                else project.ligand_results_dir(lig.id) / "target"
            )
            jobs.append(
                DockingJob(
                    ligand=lig,
                    receptor=target,
                    box=target_boxes.get(lig.id, project.target_box),
                    output_dir=t_out,
                    score_only=score_only,
                )
            )
            if offtarget is not None:
                off_pdb = offtarget.source_path if offtarget.source_path.is_file() else (offtarget.prepared_pdb or offtarget.source_path)
                off_boxes = compute_series_box(StructureInfo(off_pdb), base_box, [lig], strategy=box_strategy)
                o_out = (
                    project.ligand_results_dir(lig.id) / "offtarget" / eng_slug
                    if is_consensus
                    else project.ligand_results_dir(lig.id) / "offtarget"
                )
                jobs.append(
                    DockingJob(
                        ligand=lig,
                        receptor=offtarget,
                        box=off_boxes.get(lig.id, project.target_box),
                        output_dir=o_out,
                        is_offtarget=True,
                    )
                )

        outcomes = engine.dock_batch(
            jobs,
            max_workers=cfg.batch.max_parallel_ligands,
            skip_failed=cfg.batch.skip_failed,
        )
        for out in outcomes:
            lig = by_lig.get(out.ligand_id)
            if lig is None:
                continue
            is_off = offtarget_name is not None and out.receptor_name == offtarget_name
            if out.ok:
                for pose in out.poses:
                    pose.engine = eng_key
                if is_off:
                    lig.offtarget_engine_poses[eng_key] = out.poses
                    if not lig.offtarget_poses or eng == engines[0]:
                        lig.offtarget_poses = out.poses
                else:
                    lig.engine_poses[eng_key] = out.poses
                    lig.engine_statuses[eng_key] = "completed"
                    if not lig.target_poses or eng == engines[0]:
                        lig.target_poses = out.poses
            else:
                if not is_off:
                    lig.engine_statuses[eng_key] = "failed"
                    lig.engine_errors[eng_key] = out.error or "error"

    for lig in ready_ligs:
        if any(lig.engine_poses.get(e.value) for e in engines):
            lig.status = LigandStatus.COMPLETED
        else:
            lig.status = LigandStatus.FAILED
            lig.error = "; ".join(f"{k}: {v}" for k, v in lig.engine_errors.items()) or "All engines failed"

    if project.reference_ligand is not None and Path(project.reference_ligand).is_file():
        ref_lig = Path(project.reference_ligand)
        for lig in ready_ligs:
            if lig.target_poses:
                annotate_poses_with_ref_rmsd(lig.target_poses, ref_lig)
            for e_poses in lig.engine_poses.values():
                annotate_poses_with_ref_rmsd(e_poses, ref_lig)

    if is_consensus:
        compute_consensus_ranking(
            project.ligands,
            [e.value for e in engines],
            method=consensus_method,
            ecr_sigma=ecr_sigma,
            pose_rmsd_cutoff=pose_rmsd_cutoff,
            compute_pose_rmsd=True,
        )

    reports = []
    if bool(spec.get("run_plip", cfg.plip.enabled)) and not score_only:
        svc = PLIPService(config=cfg.plip, tools=tools)
        reports = svc.analyze_batch(
            project,
            top_k_poses=cfg.plip.top_n_poses,
            max_workers=cfg.batch.max_parallel_ligands,
            skip_failed=True,
        )
    prefix = series_export_prefix(project, reports)
    if reports:
        export_ifp_heatmap_svg(reports, project.results_dir / f"{prefix}_ifp_heatmap.svg")

    if bool(spec.get("generate_html_report", True)):
        export_html_report(project, project.results_dir / f"{prefix}_report.html", reports=reports)

    export_citations_txt(
        project,
        project.results_dir / f"{prefix}_citations.txt",
        reports=reports,
        include_xlsx=bool(reports and cfg.plip.generate_xlsx and _has_xlsxwriter()),
    )
    save_project(project)
    return project
