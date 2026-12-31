"""Unified headless docking, preparation, box-resolution, and audit pipeline.

Shared by Basic Autopilot, Advanced Workbench (Steps 5 & 7), ``carbondock-cli``,
and ``benchmarks/`` so scientific orchestration lives in exactly one place.
Zero ``PySide6`` imports are permitted in this module.
"""

from __future__ import annotations

import inspect
import logging
from pathlib import Path
import threading
import time
from typing import Any

from carbondock.analysis.consensus import compute_consensus_ranking
from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.plip_service import PLIPService
from carbondock.analysis.pooled_rerank import apply_pooled_rerank_to_project
from carbondock.analysis.pose_audit import PoseAuditResult, audit_project_poses
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.binding_site import compute_series_box, optimal_box_dimension
from carbondock.chemistry.pockets import detect_and_rank_pockets
from carbondock.chemistry.pose_refine import refine_pose_in_pocket
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.cache import DockingCache, compute_docking_cache_key
from carbondock.core.config import CarbonDockConfig, VinaConfig
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    Project,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.pipeline_prep import (
    ENGINE_DIR_TAGS,
    PipelineCallbacks,
    PipelineResult,
    _format_ligand_prep_log,
    build_docking_engine,
    compute_effective_exhaustiveness,
    engine_dir_tag,
    extract_engine_cache_params,
    prepare_project,
)
from carbondock.core.project_io import save_project
from carbondock.engines.base import DockingJob, DockingOutcome

_log = logging.getLogger("carbondock.pipeline")

__all__ = [
    "ENGINE_DIR_TAGS",
    "PipelineCallbacks",
    "PipelineResult",
    "_format_ligand_prep_log",
    "build_docking_engine",
    "engine_dir_tag",
    "extract_engine_cache_params",
    "prepare_project",
    "resolve_project_box",
    "run_autopilot_pipeline",
    "run_docking_pipeline",
]


def resolve_project_box(
    project: Project,
    config: CarbonDockConfig,
    *,
    base_box: DockingBox | None = None,
    chosen_het_sel: str = "",
    pocket_backend: str = "auto",
    pocket_rank: int = 1,
    box_strategy: str | None = None,
    default_box_size: float | None = None,
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[dict[str, DockingBox], str]:
    """Resolve docking search box(es) for explicit-box or Autopilot mode.

    Returns ``(target_boxes_by_ligand_id, human_readable_label)``.
    """
    assert project.target is not None
    reg = tools or ToolRegistry.from_config(config)
    ev = cancel_event or threading.Event()
    eff_strategy = str(config.batch.box_sizing if box_strategy is None else box_strategy)
    eff_default_size = float(config.box.default_box_size if default_box_size is None else default_box_size)

    rec_pdb = (
        Path(project.target.source_path)
        if Path(project.target.source_path).is_file()
        else Path(project.target.prepared_pdb or project.target.source_path)
    )
    info = StructureInfo.from_cache(rec_pdb)

    if base_box is not None:
        selected_pocket = None
        if base_box.mode == BoxMode.AUTOMATIC and base_box.center is None:
            detected_pockets = detect_and_rank_pockets(
                rec_pdb,
                ligands=project.ligands,
                backend=pocket_backend,
                tools=reg,
                cancel_event=ev,
            )
            if ev.is_set():
                return {}, "Cancelled"
            if detected_pockets:
                rank_idx = max(1, int(pocket_rank))
                selected_pocket = (
                    detected_pockets[rank_idx - 1]
                    if rank_idx <= len(detected_pockets)
                    else detected_pockets[0]
                )
                if selected_pocket.backend in {"pykvfinder", "fpocket"}:
                    project.record_tool(selected_pocket.backend)
        target_boxes = compute_series_box(
            info,
            base_box,
            project.ligands,
            strategy=eff_strategy,
            pocket=selected_pocket,
            tools=reg,
        )
        if base_box.mode == BoxMode.HETERO and base_box.size is None:
            lo_edge = float(eff_default_size)
            clamped: dict[str, DockingBox] = {}
            for lid, b in target_boxes.items():
                if b.size is not None:
                    sx, sy, sz = b.size
                    clamped[lid] = DockingBox(
                        mode=b.mode,
                        center=b.center,
                        size=(
                            round(min(30.0, max(lo_edge, float(sx))), 2),
                            round(min(30.0, max(lo_edge, float(sy))), 2),
                            round(min(30.0, max(lo_edge, float(sz))), 2),
                        ),
                        spacing=b.spacing,
                        selection=b.selection,
                    )
                else:
                    clamped[lid] = b
            target_boxes = clamped
        if target_boxes:
            project.target_box = next(iter(target_boxes.values()))
        label = (
            selected_pocket.pocket_id
            if selected_pocket is not None
            else (project.target_box.selection or project.target_box.mode.value)
        )
        return target_boxes, label

    # Autopilot resolution mode: co-crystal hetero -> ranked auto-pocket -> geometric center fallback
    box: DockingBox | None = None
    if chosen_het_sel:
        cx, cy, cz = info.selection_center(chosen_het_sel)
        max_rg = max(
            (lig.descriptors.radius_of_gyration for lig in project.ligands if lig.descriptors.radius_of_gyration > 0),
            default=0.0,
        )
        edge = (
            float(min(30, max(int(round(eff_default_size)), optimal_box_dimension(max_rg))))
            if max_rg > 0
            else eff_default_size
        )
        box = DockingBox(
            mode=BoxMode.HETERO,
            selection=chosen_het_sel,
            center=(cx, cy, cz),
            size=(edge, edge, edge),
        )
        label = chosen_het_sel
    else:
        pockets = detect_and_rank_pockets(
            rec_pdb,
            ligands=project.ligands,
            backend=pocket_backend,
            tools=reg,
            cancel_event=ev,
        )
        if ev.is_set():
            return {}, "Cancelled"
        if pockets:
            top_p = pockets[0]
            if top_p.backend in {"pykvfinder", "fpocket"}:
                project.record_tool(top_p.backend)
            box = DockingBox(
                mode=BoxMode.AUTOMATIC,
                selection=top_p.pocket_id,
                center=top_p.center,
                size=top_p.recommended_box_size,
            )
            label = top_p.pocket_id
        else:
            auto_base = DockingBox(mode=BoxMode.AUTOMATIC, size=(eff_default_size, eff_default_size, eff_default_size))
            box_map = compute_series_box(
                info,
                auto_base,
                project.ligands,
                strategy=eff_strategy,
                auto_detect_pocket=True,
                tools=reg,
            )
            box = next(
                iter(box_map.values()),
                DockingBox(
                    mode=BoxMode.AUTOMATIC,
                    center=info.geometric_center(),
                    size=(eff_default_size, eff_default_size, eff_default_size),
                ),
            )
            label = box.selection or "Auto-Pocket"

    project.target_box = box
    return {lig.id: box for lig in project.ligands}, label


def run_docking_pipeline(
    project: Project,
    config: CarbonDockConfig,
    engines: list[DockingProgram],
    *,
    tools: ToolRegistry | None = None,
    engine_impls: list[tuple[DockingProgram, Any]] | None = None,
    candidates: list[LigandItem] | None = None,
    target_boxes: dict[str, DockingBox] | None = None,
    offtarget_boxes: dict[str, DockingBox] | None = None,
    offtarget_base_box: DockingBox | None = None,
    box_strategy: str | None = None,
    max_workers: int | None = None,
    skip_failed: bool | None = None,
    use_cache: bool = True,
    score_only: bool | None = None,
    consensus_method: str | None = None,
    ecr_sigma: float | None = None,
    pose_rmsd_cutoff: float | None = None,
    run_plip: bool = True,
    plip_top_n: int | None = None,
    run_pose_audit: bool = True,
    adaptive_exhaustiveness: bool | None = None,
    refine_poses: bool | None = None,
    refine_max_disp: float | None = None,
    cnn_rescore_pooled: bool | None = None,
    strain_gate_kcal: float | None = None,
    save: bool = True,
    record_tools: bool = True,
    progress_base: int = 0,
    progress_span: int = 0,
    cancel_event: threading.Event | None = None,
    callbacks: PipelineCallbacks | None = None,
) -> PipelineResult:
    """Execute cache lookup, multi-engine docking, ref RMSD, consensus, PLIP, and Pose Audit."""
    assert project.target is not None
    reg = tools or ToolRegistry.from_config(config)
    cb = callbacks or PipelineCallbacks()
    ev = cancel_event or threading.Event()
    eff_score_only = (project.mode == DockingMode.SCORING) if score_only is None else bool(score_only)
    eff_workers = max(1, int(config.batch.max_parallel_ligands if max_workers is None else max_workers))
    eff_skip_failed = bool(config.batch.skip_failed if skip_failed is None else skip_failed)
    eff_box_strategy = str(config.batch.box_sizing if box_strategy is None else box_strategy)
    eff_consensus_method = str(consensus_method or project.consensus_method or config.consensus.method)
    eff_ecr_sigma = float(config.consensus.ecr_sigma if ecr_sigma is None else ecr_sigma)
    eff_rmsd_cutoff = float(config.consensus.pose_rmsd_cutoff if pose_rmsd_cutoff is None else pose_rmsd_cutoff)
    eff_plip_top_n = int(config.plip.top_n_poses if plip_top_n is None else plip_top_n)
    eff_adaptive = bool(
        config.batch.adaptive_exhaustiveness if adaptive_exhaustiveness is None else adaptive_exhaustiveness
    )
    eff_refine_poses = bool(config.batch.refine_poses if refine_poses is None else refine_poses)
    eff_refine_max_disp = float(config.batch.refine_max_disp if refine_max_disp is None else refine_max_disp)
    eff_cnn_pooled = bool(config.consensus.cnn_rescore_pooled if cnn_rescore_pooled is None else cnn_rescore_pooled)
    eff_strain_gate = float(config.consensus.strain_gate_kcal if strain_gate_kcal is None else strain_gate_kcal)
    t_boxes = target_boxes or {}
    o_boxes = offtarget_boxes or {}

    eff_candidates = (
        [lig for lig in project.ligands if lig.status == LigandStatus.READY]
        if candidates is None
        else list(candidates)
    )
    if not eff_candidates:
        return PipelineResult(project=project, target_boxes=dict(t_boxes))

    _t_dock = time.perf_counter()
    _log.info(
        "Docking started: engines=%s ligands=%d workers=%d cache=%s",
        [e.value for e in engines],
        len(eff_candidates),
        eff_workers,
        use_cache,
    )

    eff_engine_impls = (
        list(engine_impls)
        if engine_impls is not None
        else [
            (
                eng,
                build_docking_engine(
                    eng,
                    config,
                    para_file=project.para_file,
                    tools=reg,
                    cancel_event=ev,
                    on_output=cb.on_process_output,
                ),
            )
            for eng in engines
        ]
    )

    is_consensus = len(eff_engine_impls) >= 2
    by_lig = {lig.id: lig for lig in eff_candidates}
    offtarget_name = project.offtarget.name if project.offtarget is not None else None
    has_offtarget = project.mode == DockingMode.OFF_TARGET and project.offtarget is not None
    total_ops = len(eff_candidates) * len(eff_engine_impls) * (2 if has_offtarget else 1)
    done_ops = 0
    cache_hits = 0
    engine_runtimes_s: dict[str, float] = {}
    cache = DockingCache(project.db_path) if use_cache else None

    for eng_idx, (eng, engine_impl) in enumerate(eff_engine_impls):
        if ev.is_set():
            break
        _t_eng = time.perf_counter()
        eng_key = eng.value
        eng_tag = engine_dir_tag(eng)
        if record_tools:
            project.record_tool("autodock4" if eng in {DockingProgram.AD4, DockingProgram.AD4ZN} else eng_tag)
            if eng == DockingProgram.AD4ZN:
                project.record_tool("autodock4zn")

        eng_params = extract_engine_cache_params(eng, engine_impl)
        jobs: list[DockingJob] = []
        job_cache_keys: dict[tuple[str, str], str] = {}
        eff_ex_by_lig: dict[str, int] = {}
        is_ex_engine = eng in {DockingProgram.VINA, DockingProgram.SMINA, DockingProgram.GNINA}
        base_ex = int(getattr(getattr(engine_impl, "config", None), "exhaustiveness", 8))

        for lig in eff_candidates:
            lig.status = LigandStatus.DOCKING
            lig.engine_statuses[eng_key] = "running"
            box = t_boxes.get(lig.id, project.target_box)
            base_out = project.ligand_results_dir(lig.id) / eng_tag if is_consensus else project.ligand_results_dir(lig.id)

            lig_params = dict(eng_params)
            if eff_adaptive and is_ex_engine:
                lig_ex = compute_effective_exhaustiveness(base_ex, lig.descriptors.rot_bonds, adaptive=True)
                lig_params["exhaustiveness"] = lig_ex
                eff_ex_by_lig[lig.id] = lig_ex
            else:
                eff_ex_by_lig[lig.id] = base_ex

            tgt_ck = (
                compute_docking_cache_key(
                    project.target.prepared_pdbqt or project.target.source_path,
                    lig.prepared_pdbqt or lig.source_path,
                    box,
                    eng_key,
                    lig_params,
                    score_only=eff_score_only,
                )
                if cache is not None
                else ""
            )
            cached_tgt = cache.get(tgt_ck) if (cache is not None and tgt_ck) else None
            if cached_tgt is not None:
                for cp in cached_tgt:
                    cp.engine = eng_key
                lig.engine_poses[eng_key] = cached_tgt
                lig.engine_statuses[eng_key] = "completed"
                if not lig.target_poses or eng_idx == 0:
                    lig.target_poses = cached_tgt
                done_ops += 1
                cache_hits += 1
                cb.log("info", f"[{eng_key}] {lig.id}: [CACHE HIT] ({len(cached_tgt)} pose(s))")
                cb.progress(done_ops, total_ops, f"[{eng_key}] {lig.id} — CACHE HIT")
            else:
                jobs.append(
                    DockingJob(
                        ligand=lig,
                        receptor=project.target,
                        box=box,
                        output_dir=base_out / "target",
                        score_only=eff_score_only,
                    )
                )
                if tgt_ck:
                    job_cache_keys[(lig.id, project.target.name)] = tgt_ck

            if has_offtarget and project.offtarget is not None:
                if lig.id in o_boxes:
                    box_b = o_boxes[lig.id]
                elif offtarget_base_box is not None:
                    off_pdb = (
                        Path(project.offtarget.source_path)
                        if Path(project.offtarget.source_path).is_file()
                        else Path(project.offtarget.prepared_pdb or project.offtarget.source_path)
                    )
                    off_info = StructureInfo.from_cache(off_pdb)
                    computed_off = compute_series_box(off_info, offtarget_base_box, [lig], strategy=eff_box_strategy)
                    box_b = computed_off.get(lig.id, project.offtarget_box or project.target_box)
                else:
                    box_b = project.offtarget_box

                off_ck = (
                    compute_docking_cache_key(
                        project.offtarget.prepared_pdbqt or project.offtarget.source_path,
                        lig.prepared_pdbqt or lig.source_path,
                        box_b,
                        eng_key,
                        eng_params,
                        score_only=False,
                    )
                    if cache is not None
                    else ""
                )
                cached_off = cache.get(off_ck) if (cache is not None and off_ck) else None
                if cached_off is not None:
                    for cp in cached_off:
                        cp.engine = eng_key
                    lig.offtarget_engine_poses[eng_key] = cached_off
                    if not lig.offtarget_poses or eng_idx == 0:
                        lig.offtarget_poses = cached_off
                    done_ops += 1
                    cache_hits += 1
                    cb.log("info", f"[{eng_key}] {lig.id} (off-target): [CACHE HIT]")
                    cb.progress(done_ops, total_ops, f"[{eng_key}] {lig.id} (off-target) — CACHE HIT")
                else:
                    jobs.append(
                        DockingJob(
                            ligand=lig,
                            receptor=project.offtarget,
                            box=box_b,
                            output_dir=base_out / "offtarget",
                            is_offtarget=True,
                            score_only=False,
                        )
                    )
                    if off_ck:
                        job_cache_keys[(lig.id, project.offtarget.name)] = off_ck

        def _on_prog(_d: int, _t: int, out: DockingOutcome, ek: str = eng_key) -> None:
            nonlocal done_ops
            done_ops += 1
            st_txt = "OK" if out.ok else f"FAILED: {out.error or 'error'}"
            cb.log("success" if out.ok else "warning", f"[{ek}] {out.ligand_id}: {st_txt}")
            cb.progress(done_ops, total_ops, f"[{ek}] {out.ligand_id} — {st_txt}")

        def _run_jobs_with_impl(impl_obj: Any, sub_jobs: list[DockingJob]) -> list[DockingOutcome]:
            dock_fn = impl_obj.dock_batch
            try:
                sig = inspect.signature(dock_fn)
                accepts_progress = "on_progress" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (TypeError, ValueError):
                accepts_progress = True
            if accepts_progress:
                return dock_fn(
                    sub_jobs,
                    max_workers=eff_workers,
                    skip_failed=eff_skip_failed,
                    on_progress=_on_prog,
                )
            return dock_fn(
                sub_jobs,
                max_workers=eff_workers,
                skip_failed=eff_skip_failed,
            )

        if jobs:
            if eff_adaptive and is_ex_engine:
                grouped: dict[int, list[DockingJob]] = {}
                for j in jobs:
                    grouped.setdefault(eff_ex_by_lig.get(j.ligand.id, base_ex), []).append(j)
                outcomes = []
                orig_cfg = getattr(engine_impl, "config", None)
                for ex_val, sub_jobs in sorted(grouped.items()):
                    if ex_val != base_ex and orig_cfg is not None:
                        cb.log("process", f"[{eng_key}] Adaptive exhaustiveness={ex_val} for {len(sub_jobs)} flexible job(s)")
                        cloned_cfg = VinaConfig(
                            cpu=orig_cfg.cpu,
                            exhaustiveness=ex_val,
                            num_poses=orig_cfg.num_poses,
                            scoring=orig_cfg.scoring,
                            seed=orig_cfg.seed,
                        )
                        try:
                            engine_impl.config = cloned_cfg
                            outcomes.extend(_run_jobs_with_impl(engine_impl, sub_jobs))
                        finally:
                            engine_impl.config = orig_cfg
                    else:
                        outcomes.extend(_run_jobs_with_impl(engine_impl, sub_jobs))
            else:
                outcomes = _run_jobs_with_impl(engine_impl, jobs)
        else:
            outcomes = []

        for out in outcomes:
            lig = by_lig.get(out.ligand_id)
            if lig is None:
                continue
            is_off = offtarget_name is not None and out.receptor_name == offtarget_name
            if out.ok:
                for pose in out.poses:
                    pose.engine = eng_key
                ck_hit = job_cache_keys.get((out.ligand_id, out.receptor_name))
                if cache is not None and ck_hit:
                    cache.put(ck_hit, out.poses, meta={"engine": eng_key, "ligand_id": out.ligand_id})
                if is_off:
                    lig.offtarget_engine_poses[eng_key] = out.poses
                    if not lig.offtarget_poses or eng_idx == 0:
                        lig.offtarget_poses = out.poses
                else:
                    lig.engine_poses[eng_key] = out.poses
                    lig.engine_statuses[eng_key] = "completed"
                    if not lig.target_poses or eng_idx == 0:
                        lig.target_poses = out.poses
            else:
                if not is_off:
                    lig.engine_statuses[eng_key] = "failed"
                    lig.engine_errors[eng_key] = out.error or "error"

        engine_runtimes_s[eng_key] = round(time.perf_counter() - _t_eng, 3)

        if progress_span > 0:
            pct = progress_base + int(progress_span * (eng_idx + 1) / max(1, len(eff_engine_impls)))
            cb.progress(pct, 100, f"Finished {eng_key}")

    if ev.is_set():
        _log.info("Docking cancelled after %.2fs (cache_hits=%d)", time.perf_counter() - _t_dock, cache_hits)
        return PipelineResult(
            project=project,
            cancelled=True,
            cache_hits=cache_hits,
            target_boxes=dict(t_boxes),
            engine_runtimes_s=engine_runtimes_s,
        )

    completed_n = 0
    for lig in eff_candidates:
        if any(lig.engine_poses.get(eng.value) for eng, _ in eff_engine_impls):
            lig.status = LigandStatus.COMPLETED
            completed_n += 1
        else:
            lig.status = LigandStatus.FAILED
            lig.error = "; ".join(f"{k}: {v}" for k, v in lig.engine_errors.items()) or "All engines failed"

    if eff_refine_poses and not eff_score_only and not ev.is_set():
        rec_ref_pdb = project.target.prepared_pdb or project.target.source_path
        for lig in eff_candidates:
            for e_poses in lig.engine_poses.values():
                if not e_poses:
                    continue
                top_pose = e_poses[0]
                if top_pose.sdf_path is None or not Path(top_pose.sdf_path).is_file():
                    continue
                src_sdf = Path(top_pose.sdf_path)
                ref_sdf = src_sdf.with_name(f"{src_sdf.stem}_refined.sdf")
                ref_pdb = src_sdf.with_name(f"{src_sdf.stem}_refined.pdb")
                r_res = refine_pose_in_pocket(
                    src_sdf,
                    rec_ref_pdb,
                    ref_sdf,
                    out_pdb=ref_pdb,
                    max_heavy_disp=eff_refine_max_disp,
                )
                if r_res.ok and r_res.sdf_path is not None:
                    top_pose.sdf_path = r_res.sdf_path
                    if r_res.pdb_path is not None:
                        top_pose.pdb_path = r_res.pdb_path
                    aud_d = top_pose.audit if isinstance(top_pose.audit, dict) else {}
                    aud_d["refinement"] = {
                        "method": r_res.method,
                        "heavy_rmsd_shift": r_res.heavy_rmsd_shift,
                        "pre_strain_kcal": r_res.pre_strain_kcal,
                        "post_strain_kcal": r_res.post_strain_kcal,
                        "applied_max_disp": r_res.applied_max_disp,
                    }
                    top_pose.audit = aud_d

    if project.reference_ligand is not None and Path(project.reference_ligand).is_file():
        ref_path = Path(project.reference_ligand)
        for lig in eff_candidates:
            if lig.target_poses:
                annotate_poses_with_ref_rmsd(lig.target_poses, ref_path)
            for e_poses in lig.engine_poses.values():
                annotate_poses_with_ref_rmsd(e_poses, ref_path)

    if is_consensus:
        compute_consensus_ranking(
            project.ligands,
            [eng.value for eng, _ in eff_engine_impls],
            method=eff_consensus_method,
            ecr_sigma=eff_ecr_sigma,
            pose_rmsd_cutoff=eff_rmsd_cutoff,
            compute_pose_rmsd=True,
        )

    plip_reports: list[PLIPReport] = []
    if run_plip and eff_plip_top_n > 0 and not eff_score_only and not ev.is_set():
        svc = PLIPService(config=config.plip, tools=reg, cancel_event=ev)
        cb.log("process", "Running post-docking PLIP interaction profiling...")
        try:
            plip_reports = svc.analyze_batch(
                project,
                top_k_poses=eff_plip_top_n,
                max_workers=eff_workers,
                skip_failed=True,
            )
        except Exception as exc:  # noqa: BLE001
            cb.log("warning", f"Post-docking PLIP skipped: {exc}")

    if ev.is_set():
        return PipelineResult(
            project=project,
            plip_reports=plip_reports,
            cancelled=True,
            completed_ligands=completed_n,
            cache_hits=cache_hits,
            target_boxes=dict(t_boxes),
            engine_runtimes_s=engine_runtimes_s,
        )

    audits: dict[str, PoseAuditResult] = {}
    if run_pose_audit:
        try:
            audits = audit_project_poses(
                project,
                plip_reports=plip_reports,
                pose_rmsd_cutoff=eff_rmsd_cutoff,
            )
        except Exception as exc:  # noqa: BLE001
            cb.log("warning", f"5-layer Pose Audit skipped: {exc}")

    if eff_cnn_pooled and not eff_score_only and not ev.is_set():
        try:
            rr_n = apply_pooled_rerank_to_project(
                project, config, tools=reg, strain_gate_kcal=eff_strain_gate, rmsd_cutoff=eff_rmsd_cutoff
            )
            if rr_n:
                cb.log("process", f"Pooled GNINA CNN + strain-gated reranking applied to {rr_n} ligand(s).")
        except Exception as exc:  # noqa: BLE001
            cb.log("warning", f"Pooled CNN reranking skipped: {exc}")

    if save:
        save_project(project)

    _log.info(
        "Docking finished in %.2fs (completed=%d/%d, cache_hits=%d, plip_reports=%d)",
        time.perf_counter() - _t_dock,
        completed_n,
        len(eff_candidates),
        cache_hits,
        len(plip_reports),
    )
    return PipelineResult(
        project=project,
        plip_reports=plip_reports,
        audits=audits,
        cancelled=False,
        completed_ligands=completed_n,
        cache_hits=cache_hits,
        target_boxes=dict(t_boxes),
        engine_runtimes_s=engine_runtimes_s,
    )


def run_autopilot_pipeline(
    project: Project,
    config: CarbonDockConfig,
    engines: list[DockingProgram],
    *,
    tools: ToolRegistry | None = None,
    engine_impls: list[tuple[DockingProgram, Any]] | None = None,
    chosen_het_sel: str = "",
    base_box: DockingBox | None = None,
    pocket_rank: int = 1,
    box_label_override: str = "",
    exhaustiveness: int = 8,
    num_poses: int = 9,
    use_cache: bool = True,
    plip_top_n: int = 0,
    max_workers: int | None = None,
    pose_rmsd_cutoff: float | None = None,
    default_box_size: float | None = None,
    box_strategy: str | None = None,
    pocket_backend: str = "auto",
    adaptive_exhaustiveness: bool | None = None,
    refine_poses: bool | None = None,
    refine_max_disp: float | None = None,
    cnn_rescore_pooled: bool | None = None,
    cancel_event: threading.Event | None = None,
    callbacks: PipelineCallbacks | None = None,
) -> PipelineResult:
    """Run the 4-stage Autopilot pipeline (Prep -> Pocket -> Dock -> PLIP + Pose Audit)."""
    reg = tools or ToolRegistry.from_config(config)
    cb = callbacks or PipelineCallbacks()
    ev = cancel_event or threading.Event()
    eff_workers = max(1, int(config.batch.max_parallel_ligands if max_workers is None else max_workers))
    eff_rmsd_cutoff = float(config.consensus.pose_rmsd_cutoff if pose_rmsd_cutoff is None else pose_rmsd_cutoff)
    _t_auto = time.perf_counter()
    _log.info(
        "Autopilot started: engines=%s ligands=%d pocket_backend=%s",
        [e.value for e in engines],
        len(project.ligands),
        pocket_backend,
    )

    # Stage 0: Prepare receptor & ligands
    cb.stage(0, "running", "Preparing receptor and ligands...")
    cb.progress(10, 100, "Preparing receptor and ligands...")
    prepare_project(
        project,
        config,
        tools=reg,
        ph=project.ph,
        max_workers=eff_workers,
        skip_failed=True,
        skip_ready=True,
        include_offtarget=False,
        save=False,
        cancel_event=ev,
        callbacks=cb,
    )
    if ev.is_set():
        return PipelineResult(project=project, cancelled=True)

    ready_n = sum(1 for lig in project.ligands if lig.prepared_pdbqt and Path(lig.prepared_pdbqt).is_file())
    cb.log("process", f"Autopilot prep complete: {ready_n}/{len(project.ligands)} ligand(s) ready.")
    cb.stage(0, "done", f"Preparation complete ({ready_n}/{len(project.ligands)} ready).")
    cb.progress(28, 100, "Resolving binding pocket...")

    # Stage 1: Resolve pocket
    cb.stage(1, "running", "Resolving binding pocket...")
    target_boxes, resolved_lbl = resolve_project_box(
        project,
        config,
        base_box=base_box,
        chosen_het_sel=chosen_het_sel,
        pocket_backend=pocket_backend,
        pocket_rank=pocket_rank,
        box_strategy=box_strategy,
        default_box_size=default_box_size,
        tools=reg,
        cancel_event=ev,
    )
    if ev.is_set():
        return PipelineResult(project=project, cancelled=True, target_boxes=target_boxes)

    lbl = box_label_override or resolved_lbl
    box = project.target_box
    cb.log("process", f"Autopilot pocket resolved: {lbl} center={box.center} size={box.size}")
    cb.stage(1, "done", f"Pocket resolved: {lbl}")
    cb.progress(42, 100, "Starting docking...")

    # Stage 2: Check candidates & dock
    candidates = [lig for lig in project.ligands if lig.prepared_pdbqt and Path(lig.prepared_pdbqt).is_file()]
    if not candidates:
        msg = "No prepared ligands available for docking."
        cb.log("error", msg)
        cb.stage(2, "failed", msg)
        return PipelineResult(project=project, target_boxes=target_boxes)

    if engine_impls is None:
        eff_impls: list[tuple[DockingProgram, Any]] = []
        for eng in engines:
            impl = build_docking_engine(
                eng,
                config,
                para_file=project.para_file,
                tools=reg,
                cancel_event=ev,
                on_output=cb.on_process_output,
            )
            if isinstance(impl.config, VinaConfig):
                impl.config.exhaustiveness = int(exhaustiveness)
                impl.config.num_poses = int(num_poses)
            eff_impls.append((eng, impl))
    else:
        eff_impls = list(engine_impls)

    eng_names = ", ".join(e.value for e, _ in eff_impls)
    cb.stage(2, "running", f"Docking {len(candidates)} ligand(s) with {eng_names}...")

    # Split docking vs post-processing so Stage 2 and Stage 3 report distinct states cleanly.
    dock_res = run_docking_pipeline(
        project,
        config,
        [e for e, _ in eff_impls],
        tools=reg,
        engine_impls=eff_impls,
        candidates=candidates,
        target_boxes=target_boxes,
        max_workers=eff_workers,
        skip_failed=True,
        use_cache=use_cache,
        score_only=False,
        consensus_method=project.consensus_method,
        pose_rmsd_cutoff=eff_rmsd_cutoff,
        run_plip=False,
        plip_top_n=0,
        run_pose_audit=False,
        adaptive_exhaustiveness=adaptive_exhaustiveness,
        refine_poses=refine_poses,
        refine_max_disp=refine_max_disp,
        cnn_rescore_pooled=False,
        save=False,
        record_tools=False,
        progress_base=42,
        progress_span=34,
        cancel_event=ev,
        callbacks=cb,
    )
    if dock_res.cancelled:
        return dock_res

    if dock_res.completed_ligands == 0:
        cb.stage(2, "failed", "All docking jobs failed — check Activity Log.")
        save_project(project)
        return dock_res

    cb.stage(2, "done", f"Docking finished ({dock_res.completed_ligands}/{len(candidates)} completed).")

    # Stage 3: PLIP + 5-layer Pose Audit
    cb.stage(3, "running", "Running Pose Audit & interactions...")
    plip_reports: list[PLIPReport] = []
    if plip_top_n > 0 and not ev.is_set():
        try:
            svc = PLIPService(config=config.plip, tools=reg, cancel_event=ev)
            plip_reports = svc.analyze_batch(
                project,
                top_k_poses=plip_top_n,
                max_workers=eff_workers,
                skip_failed=True,
            )
        except Exception as exc:  # noqa: BLE001
            cb.log("warning", f"Autopilot PLIP skipped: {exc}")

    if ev.is_set():
        return PipelineResult(
            project=project,
            plip_reports=plip_reports,
            cancelled=True,
            completed_ligands=dock_res.completed_ligands,
            cache_hits=dock_res.cache_hits,
            target_boxes=target_boxes,
        )

    audits: dict[str, PoseAuditResult] = {}
    try:
        audits = audit_project_poses(
            project,
            plip_reports=plip_reports,
            pose_rmsd_cutoff=eff_rmsd_cutoff,
        )
    except Exception as exc:  # noqa: BLE001
        cb.log("warning", f"Autopilot Pose Audit skipped: {exc}")

    if (config.consensus.cnn_rescore_pooled if cnn_rescore_pooled is None else cnn_rescore_pooled) and not ev.is_set():
        try:
            apply_pooled_rerank_to_project(project, config, tools=reg, rmsd_cutoff=eff_rmsd_cutoff)
        except Exception as exc:  # noqa: BLE001
            cb.log("warning", f"Autopilot pooled CNN reranking skipped: {exc}")

    save_project(project)
    _log.info(
        "Autopilot finished in %.2fs (completed=%d, plip_reports=%d, cache_hits=%d)",
        time.perf_counter() - _t_auto,
        dock_res.completed_ligands,
        len(plip_reports),
        dock_res.cache_hits,
    )
    cb.stage(3, "done", f"Evidence profile ready ({len(plip_reports)} PLIP report(s)).")
    cb.progress(100, 100, "Autopilot complete.")

    return PipelineResult(
        project=project,
        plip_reports=plip_reports,
        audits=audits,
        cancelled=False,
        completed_ligands=dock_res.completed_ligands,
        cache_hits=dock_res.cache_hits,
        target_boxes=target_boxes,
    )
