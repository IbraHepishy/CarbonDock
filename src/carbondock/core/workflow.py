"""Reproducible headless JSON batch workflow runner for CLI and HPC execution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from carbondock.analysis.analytics import export_ifp_heatmap_svg
from carbondock.analysis.plip_export import series_export_prefix
from carbondock.analysis.plip_service import PLIPService, _has_xlsxwriter
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.filters import FilterCriteria, evaluate_filter, has_pains_alert
from carbondock.chemistry.ligand_prep import ingest_ligands, prepare_ligand_batch
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, is_pdb_code
from carbondock.chemistry.pockets import detect_and_rank_pockets
from carbondock.chemistry.receptor_prep import prepare_receptor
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
        return SminaEngine(use_gnina=False, config=cfg.vina, tools=tools)
    if program == DockingProgram.GNINA:
        return SminaEngine(use_gnina=True, config=cfg.vina, tools=tools)
    return AD4Engine(
        is_zn=(program == DockingProgram.AD4ZN),
        config=cfg.ad4,
        parameter_file=para_file,
        tools=tools,
    )


def run_headless_workflow(
    spec_path: Path | str,
    prep_only: bool = False,
    tools: ToolRegistry | None = None,
) -> Project:
    """Execute a complete reproducible docking + PLIP workflow from a JSON spec file."""
    spec_file = Path(spec_path).resolve()
    base_dir = spec_file.parent
    spec: dict[str, Any] = json.loads(spec_file.read_text(encoding="utf-8"))

    tools = tools or ToolRegistry()
    cfg = CarbonDockConfig.from_dict(spec.get("config", {})) if "config" in spec else CarbonDockConfig()

    program = _parse_program(str(spec.get("program", "AutoDock Vina")))
    mode = DockingMode(spec.get("mode", DockingMode.BATCH.value))
    location = _resolve_path(spec.get("location", base_dir), base_dir)
    para_file = _resolve_path(spec["para_file"], base_dir) if spec.get("para_file") else None

    project = Project(
        name=str(spec.get("project_name", "CarbonDock_Workflow")),
        location=location,
        program=program,
        mode=mode,
        ph=float(spec.get("ph", 7.4)),
        para_file=para_file,
    )
    create_project_dirs(project, rename_existing=bool(spec.get("rename_existing", True)))

    target_src = _resolve_receptor_source(spec["target"], base_dir, project.receptors_dir)
    target = Receptor(
        name=target_src.stem.replace(" ", "_"),
        source_path=target_src,
        keep_metals=bool(spec.get("keep_metals", False)),
        needs_preparation=(target_src.suffix.lower() != ".pdbqt"),
    )
    project.target = target

    offtarget = None
    if mode == DockingMode.OFF_TARGET and spec.get("offtarget"):
        off_src = _resolve_receptor_source(spec["offtarget"], base_dir, project.receptors_dir)
        offtarget = Receptor(
            name=off_src.stem.replace(" ", "_"),
            source_path=off_src,
            keep_metals=bool(spec.get("keep_metals", False)),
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
    if not lig_inputs:
        raise ValueError("Workflow specification requires at least one entry in 'ligands'")
    items = ingest_ligands(lig_inputs, project.ligands_dir)
    for item in items:
        project.add_ligand(item)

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
        criteria = FilterCriteria(**spec["filter"])
        for lig in project.ligands:
            if lig.status != LigandStatus.READY:
                continue
            pains = has_pains_alert(lig.source_path, lig.smiles) if criteria.exclude_pains else False
            passed, reasons = evaluate_filter(lig.descriptors, criteria, pains_match=pains)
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

    engine = _select_engine(program, cfg, project.para_file, tools)
    score_only = mode == DockingMode.SCORING
    ready_ligs = [l for l in project.ligands if l.status == LigandStatus.READY]

    jobs: list[DockingJob] = []
    for lig in ready_ligs:
        lig.status = LigandStatus.DOCKING
        jobs.append(
            DockingJob(
                ligand=lig,
                receptor=target,
                box=target_boxes.get(lig.id, project.target_box),
                output_dir=project.ligand_results_dir(lig.id) / "target",
                score_only=score_only,
            )
        )
        if offtarget is not None:
            off_pdb = offtarget.source_path if offtarget.source_path.is_file() else (offtarget.prepared_pdb or offtarget.source_path)
            off_boxes = compute_series_box(StructureInfo(off_pdb), base_box, [lig], strategy=box_strategy)
            jobs.append(
                DockingJob(
                    ligand=lig,
                    receptor=offtarget,
                    box=off_boxes.get(lig.id, project.target_box),
                    output_dir=project.ligand_results_dir(lig.id) / "offtarget",
                    is_offtarget=True,
                )
            )

    outcomes = engine.dock_batch(
        jobs,
        max_workers=cfg.batch.max_parallel_ligands,
        skip_failed=cfg.batch.skip_failed,
    )
    by_lig = {l.id: l for l in ready_ligs}
    offtarget_name = offtarget.name if offtarget is not None else None
    for out in outcomes:
        lig = by_lig.get(out.ligand_id)
        if lig is None:
            continue
        is_off = offtarget_name is not None and out.receptor_name == offtarget_name
        if out.ok:
            if is_off:
                lig.offtarget_poses = out.poses
            else:
                lig.target_poses = out.poses
                lig.status = LigandStatus.COMPLETED
        else:
            lig.status = LigandStatus.FAILED
            lig.error = out.error

    ref_lig = _resolve_path(spec["reference_ligand"], base_dir) if spec.get("reference_ligand") else None
    if ref_lig is not None:
        project.reference_ligand = ref_lig
        for lig in ready_ligs:
            if lig.target_poses:
                annotate_poses_with_ref_rmsd(lig.target_poses, ref_lig)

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

    export_citations_txt(
        project,
        project.results_dir / f"{prefix}_citations.txt",
        reports=reports,
        include_xlsx=bool(reports and cfg.plip.generate_xlsx and _has_xlsxwriter()),
    )
    save_project(project)
    return project
