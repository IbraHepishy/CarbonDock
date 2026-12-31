"""Reproducible headless JSON batch workflow runner for CLI and HPC execution."""

from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
from typing import Any

from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.plip_export import series_export_prefix
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.chemistry.filters import FilterCriteria, evaluate_filter, has_brenk_alert, has_pains_alert
from carbondock.chemistry.ligand_prep import (
    ingest_ligands,
    ingest_pasted_smiles,
)
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, is_pdb_code
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.citations import export_citations_txt
from carbondock.core.config import CarbonDockConfig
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
from carbondock.core.pipeline import (
    build_docking_engine,
    engine_dir_tag,
    prepare_project,
    resolve_project_box,
    run_docking_pipeline,
)
from carbondock.core.project_io import create_project_dirs, save_project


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
    return build_docking_engine(program, cfg, para_file=para_file, tools=tools)


def _engine_slug(program: DockingProgram) -> str:
    return engine_dir_tag(program)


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

    _raw_rp = spec.get("receptor_prep")
    rec_prep_raw: dict[str, Any] = _raw_rp if isinstance(_raw_rp, dict) else {}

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
        t_info = StructureInfo.from_cache(target_src)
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

    prepare_project(
        project,
        cfg,
        tools=tools,
        ph=project.ph,
        forcefield=cfg.pdb2pqr.forcefield,
        enum_stereo=enum_stereo,
        max_stereo=max_stereo,
        max_workers=cfg.batch.max_parallel_ligands,
        skip_failed=cfg.batch.skip_failed,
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

    box_strategy = str(spec.get("box_strategy", cfg.batch.box_sizing))
    target_boxes, _box_label = resolve_project_box(
        project,
        cfg,
        base_box=base_box,
        pocket_backend=str(box_raw.get("pocket_backend", "auto")),
        pocket_rank=max(1, int(box_raw.get("pocket_rank", 1))),
        box_strategy=box_strategy,
        tools=tools,
    )

    if prep_only:
        save_project(project)
        return project

    score_only = mode == DockingMode.SCORING
    pipe_res = run_docking_pipeline(
        project,
        cfg,
        engines,
        tools=tools,
        target_boxes=target_boxes,
        offtarget_base_box=base_box if offtarget is not None else None,
        box_strategy=box_strategy,
        max_workers=cfg.batch.max_parallel_ligands,
        skip_failed=cfg.batch.skip_failed,
        use_cache=bool(spec.get("use_cache", True)),
        score_only=score_only,
        consensus_method=consensus_method,
        ecr_sigma=ecr_sigma,
        pose_rmsd_cutoff=pose_rmsd_cutoff,
        run_plip=bool(spec.get("run_plip", cfg.plip.enabled)),
        plip_top_n=cfg.plip.top_n_poses,
        run_pose_audit=bool(spec.get("run_pose_audit", True)),
        adaptive_exhaustiveness=bool(spec.get("adaptive_exhaustiveness", cfg.batch.adaptive_exhaustiveness)),
        refine_poses=bool(spec.get("refine_poses", cfg.batch.refine_poses)),
        refine_max_disp=float(spec.get("refine_max_disp", cfg.batch.refine_max_disp)),
        cnn_rescore_pooled=bool(spec.get("cnn_rescore_pooled", cfg.consensus.cnn_rescore_pooled)),
        strain_gate_kcal=float(spec.get("strain_gate_kcal", cfg.consensus.strain_gate_kcal)),
        save=False,
        record_tools=False,
    )
    reports = pipe_res.plip_reports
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
