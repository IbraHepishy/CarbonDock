"""Unified headless docking, preparation, box-resolution, and audit pipeline.

Shared by Basic Autopilot, Advanced Workbench (Steps 5 & 7), ``carbondock-cli``,
and ``benchmarks/`` so scientific orchestration lives in exactly one place.
Zero ``PySide6`` imports are permitted in this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import inspect
import logging
from pathlib import Path
import threading
import time
from typing import Any, Callable

from carbondock.analysis.consensus import compute_consensus_ranking
from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.plip_service import PLIPService
from carbondock.analysis.pose_audit import PoseAuditResult, audit_project_poses
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.ligand_prep import expand_undefined_stereoisomers, prepare_ligand_batch
from carbondock.chemistry.pockets import detect_and_rank_pockets
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.cache import DockingCache, compute_docking_cache_key
from carbondock.core.config import AD4Config, CarbonDockConfig, GninaConfig, SminaConfig, VinaConfig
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
from carbondock.core.project_io import save_project
from carbondock.core.runner import TaskRunner
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingJob, DockingOutcome
from carbondock.engines.gnina_engine import GninaEngine
from carbondock.engines.smina_engine import SminaEngine
from carbondock.engines.vina_engine import VinaEngine

_log = logging.getLogger("carbondock.pipeline")

ENGINE_DIR_TAGS: dict[DockingProgram, str] = {
    DockingProgram.VINA: "vina",
    DockingProgram.SMINA: "smina",
    DockingProgram.GNINA: "gnina",
    DockingProgram.AD4: "ad4",
    DockingProgram.AD4ZN: "ad4zn",
}


def engine_dir_tag(program: DockingProgram) -> str:
    """Return the canonical filesystem slug for a docking engine."""
    return ENGINE_DIR_TAGS.get(program, program.value.lower().replace(" ", "_").replace("-", "_"))


@dataclass
class PipelineCallbacks:
    """Optional thread-safe callbacks bridging headless pipelines to GUI/CLI progress."""

    on_log: Callable[[str, str], None] | None = None
    on_progress: Callable[[int, int, str], None] | None = None
    on_stage: Callable[[int, str, str], None] | None = None
    on_process_output: Callable[[str], None] | None = None
    on_runner_created: Callable[[TaskRunner], None] | None = None
    on_runner_finished: Callable[[TaskRunner], None] | None = None

    def log(self, level: str, message: str) -> None:
        if self.on_log is not None:
            self.on_log(level, message)

    def progress(self, done: int, total: int, text: str) -> None:
        if self.on_progress is not None:
            self.on_progress(done, total, text)

    def stage(self, idx: int, state: str, message: str) -> None:
        if self.on_stage is not None:
            self.on_stage(idx, state, message)

    def register_runner(self, runner: TaskRunner) -> None:
        if self.on_runner_created is not None:
            self.on_runner_created(runner)

    def unregister_runner(self, runner: TaskRunner) -> None:
        if self.on_runner_finished is not None:
            self.on_runner_finished(runner)


@dataclass
class PipelineResult:
    """Structured result returned by docking and autopilot pipelines."""

    project: Project
    plip_reports: list[PLIPReport] = field(default_factory=list)
    audits: dict[str, PoseAuditResult] = field(default_factory=dict)
    cancelled: bool = False
    completed_ligands: int = 0
    cache_hits: int = 0
    target_boxes: dict[str, DockingBox] = field(default_factory=dict)


def build_docking_engine(
    program: DockingProgram,
    config: CarbonDockConfig,
    *,
    para_file: Path | None = None,
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
    on_output: Callable[[str], None] | None = None,
    vina_override: VinaConfig | None = None,
    smina_override: SminaConfig | None = None,
    gnina_override: GninaConfig | None = None,
    ad4_override: AD4Config | None = None,
) -> VinaEngine | SminaEngine | GninaEngine | AD4Engine:
    """Instantiate a docking engine for any supported ``DockingProgram``."""
    reg = tools or ToolRegistry.from_config(config)
    if program == DockingProgram.VINA:
        return VinaEngine(
            config=vina_override or config.vina,
            tools=reg,
            cancel_event=cancel_event,
            on_output=on_output,
        )
    if program == DockingProgram.SMINA:
        sc = smina_override or config.smina
        vcfg = VinaConfig(
            cpu=sc.cpu,
            exhaustiveness=sc.exhaustiveness,
            num_poses=sc.num_poses,
            scoring=sc.scoring,
            seed=sc.seed,
        )
        return SminaEngine(
            use_gnina=False,
            config=vcfg,
            tools=reg,
            cancel_event=cancel_event,
            on_output=on_output,
        )
    if program == DockingProgram.GNINA:
        gc = gnina_override or config.gnina
        vcfg = VinaConfig(
            cpu=gc.cpu,
            exhaustiveness=gc.exhaustiveness,
            num_poses=gc.num_poses,
            scoring=gc.scoring,
            seed=gc.seed,
        )
        return GninaEngine(
            cnn_scoring=gc.cnn_scoring,
            cnn_model=gc.cnn_model,
            no_gpu=gc.no_gpu,
            config=vcfg,
            tools=reg,
            cancel_event=cancel_event,
            on_output=on_output,
        )
    return AD4Engine(
        is_zn=(program == DockingProgram.AD4ZN),
        config=ad4_override or config.ad4,
        parameter_file=para_file,
        tools=reg,
        cancel_event=cancel_event,
        on_output=on_output,
    )


def extract_engine_cache_params(program: DockingProgram, engine_impl: Any) -> dict[str, Any]:
    """Extract canonical engine parameter dict for SHA-256 docking cache keys."""
    eng_cfg = getattr(engine_impl, "config", None)
    params: dict[str, Any] = {}
    if eng_cfg is not None:
        for attr in ("scoring", "exhaustiveness", "num_poses", "seed", "ga_num_eval", "ga_run", "rmstol"):
            if hasattr(eng_cfg, attr):
                params[attr] = getattr(eng_cfg, attr)
    if program == DockingProgram.GNINA:
        params["cnn_scoring"] = getattr(engine_impl, "cnn_scoring", "")
        params["cnn_model"] = getattr(engine_impl, "cnn_model", "")
    return params


def _format_ligand_prep_log(done: int, total: int, lig: LigandItem, ph: float) -> tuple[str, str]:
    if lig.status == LigandStatus.READY:
        prot_lbl = {
            "dimorphite_dl": f"Dimorphite-DL (pH {ph:.1f})",
            "obabel": f"Open Babel (pH {ph:.1f})",
            "disabled": "disabled",
            "prebuilt": "prebuilt",
        }.get(lig.protonation_backend, lig.protonation_backend or "default")
        pdbqt_lbl = {"meeko": "Meeko", "obabel": "Open Babel", "prebuilt": "prebuilt"}.get(
            lig.prep_backend, lig.prep_backend or "default"
        )
        note = f" [{lig.prep_note}]" if lig.prep_note else ""
        return (
            "process",
            f"Prepared [{done}/{total}] {lig.id} ({lig.name}) — Protonation: {prot_lbl} | PDBQT: {pdbqt_lbl}{note}",
        )
    return ("warning", f"Ligand failed [{done}/{total}] {lig.id}: {lig.error or 'error'}")


def prepare_project(
    project: Project,
    config: CarbonDockConfig,
    *,
    tools: ToolRegistry | None = None,
    ph: float | None = None,
    forcefield: str | None = None,
    protonate: bool | None = None,
    strip_salts: bool | None = None,
    standardize_tautomers: bool | None = None,
    protonation_backend: str | None = None,
    enum_stereo: bool = False,
    max_stereo: int | None = None,
    max_workers: int | None = None,
    skip_failed: bool | None = None,
    failed_only: bool = False,
    skip_ready: bool = False,
    include_offtarget: bool = True,
    save: bool = False,
    cancel_event: threading.Event | None = None,
    callbacks: PipelineCallbacks | None = None,
) -> Project:
    """Prepare target (and optional off-target) receptor(s) and ligands."""
    assert project.target is not None
    reg = tools or ToolRegistry.from_config(config)
    cb = callbacks or PipelineCallbacks()
    ev = cancel_event or threading.Event()
    eff_ph = float(project.ph if ph is None else ph)
    eff_ff = str(config.pdb2pqr.forcefield if forcefield is None else forcefield)
    eff_protonate = bool(config.protonation.enabled if protonate is None else protonate)
    eff_strip_salts = bool(config.protonation.strip_salts if strip_salts is None else strip_salts)
    eff_tautomers = bool(config.protonation.standardize_tautomers if standardize_tautomers is None else standardize_tautomers)
    eff_prot_backend = str(config.protonation.program if protonation_backend is None else protonation_backend)
    eff_max_stereo = int(config.protonation.max_stereoisomers if max_stereo is None else max_stereo)
    eff_workers = max(1, int(config.batch.max_parallel_ligands if max_workers is None else max_workers))
    eff_skip_failed = bool(config.batch.skip_failed if skip_failed is None else skip_failed)

    runner = TaskRunner(cancel_event=ev)
    cb.register_runner(runner)
    _t_prep = time.perf_counter()
    _log.info("Preparation started: target=%s ligands=%d pH=%.2f", project.target.name, len(project.ligands), eff_ph)
    try:
        if not failed_only:
            needs_rec = (not skip_ready) or project.target.needs_preparation or not (
                project.target.prepared_pdbqt and Path(project.target.prepared_pdbqt).is_file()
            )
            if needs_rec:
                cb.log("process", f"Preparing target receptor: {project.target.name} (pH {eff_ph:.2f})...")
                cb.progress(0, 0, f"Preparing receptor {project.target.name}...")
                prepare_receptor(
                    project.target,
                    output_dir=project.receptors_dir,
                    ph=eff_ph,
                    forcefield=eff_ff,
                    tools=reg,
                    runner=runner,
                    project=project,
                    on_log=cb.log,
                )
                if ev.is_set():
                    return project
                cb.log("success", f"Target receptor ready: {project.target.name}")

            if include_offtarget and project.mode == DockingMode.OFF_TARGET and project.offtarget is not None:
                needs_off = (not skip_ready) or project.offtarget.needs_preparation or not (
                    project.offtarget.prepared_pdbqt and Path(project.offtarget.prepared_pdbqt).is_file()
                )
                if needs_off:
                    cb.log("process", f"Preparing off-target receptor: {project.offtarget.name}...")
                    prepare_receptor(
                        project.offtarget,
                        output_dir=project.receptors_dir,
                        ph=eff_ph,
                        forcefield=eff_ff,
                        tools=reg,
                        runner=runner,
                        project=project,
                        on_log=cb.log,
                    )
                    if ev.is_set():
                        return project
                    cb.log("success", f"Off-target receptor ready: {project.offtarget.name}")

            if enum_stereo:
                project.ligands = expand_undefined_stereoisomers(
                    project.ligands,
                    project.ligands_dir,
                    max_stereoisomers=eff_max_stereo,
                )

        if failed_only:
            target_ligs = [lig for lig in project.ligands if lig.status == LigandStatus.FAILED]
        elif skip_ready:
            target_ligs = [
                lig
                for lig in project.ligands
                if lig.status != LigandStatus.READY or not (lig.prepared_pdbqt and Path(lig.prepared_pdbqt).is_file())
            ]
        else:
            target_ligs = list(project.ligands)

        if target_ligs:
            def _on_lig_prog(done: int, total: int, res: Any) -> None:
                lig = res.value if isinstance(getattr(res, "value", None), LigandItem) else None
                if lig is not None:
                    lvl, msg = _format_ligand_prep_log(done, total, lig, eff_ph)
                    cb.log(lvl, msg)
                    cb.progress(done, total, f"Preparing ligands [{done}/{total}]: {lig.name}")

            prepare_ligand_batch(
                target_ligs,
                project=project,
                ph=eff_ph,
                protonate=eff_protonate,
                strip_salts=eff_strip_salts,
                standardize_tautomers=eff_tautomers,
                protonation_backend=eff_prot_backend,
                max_workers=eff_workers,
                skip_failed=eff_skip_failed,
                tools=reg,
                cancel_event=ev,
                on_progress=_on_lig_prog,
            )

        if save and not ev.is_set():
            save_project(project)
        if ev.is_set():
            _log.info("Preparation cancelled after %.2fs", time.perf_counter() - _t_prep)
        else:
            ready_n = sum(1 for lig in project.ligands if lig.status == LigandStatus.READY)
            _log.info(
                "Preparation finished in %.2fs (%d/%d ligand(s) ready)",
                time.perf_counter() - _t_prep,
                ready_n,
                len(project.ligands),
            )
        return project
    finally:
        cb.unregister_runner(runner)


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
        box = DockingBox(
            mode=BoxMode.HETERO,
            selection=chosen_het_sel,
            center=(cx, cy, cz),
            size=(eff_default_size,) * 3,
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
            auto_base = DockingBox(mode=BoxMode.AUTOMATIC, size=(eff_default_size,) * 3)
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
                    size=(eff_default_size,) * 3,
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
    cache = DockingCache(project.db_path) if use_cache else None

    for eng_idx, (eng, engine_impl) in enumerate(eff_engine_impls):
        if ev.is_set():
            break
        eng_key = eng.value
        eng_tag = engine_dir_tag(eng)
        if record_tools:
            project.record_tool("autodock4" if eng in {DockingProgram.AD4, DockingProgram.AD4ZN} else eng_tag)
            if eng == DockingProgram.AD4ZN:
                project.record_tool("autodock4zn")

        eng_params = extract_engine_cache_params(eng, engine_impl)
        jobs: list[DockingJob] = []
        job_cache_keys: dict[tuple[str, str], str] = {}

        for lig in eff_candidates:
            lig.status = LigandStatus.DOCKING
            lig.engine_statuses[eng_key] = "running"
            box = t_boxes.get(lig.id, project.target_box)
            base_out = project.ligand_results_dir(lig.id) / eng_tag if is_consensus else project.ligand_results_dir(lig.id)

            tgt_ck = (
                compute_docking_cache_key(
                    project.target.prepared_pdbqt or project.target.source_path,
                    lig.prepared_pdbqt or lig.source_path,
                    box,
                    eng_key,
                    eng_params,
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

        if jobs:
            dock_fn = engine_impl.dock_batch
            try:
                sig = inspect.signature(dock_fn)
                accepts_progress = "on_progress" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (TypeError, ValueError):
                accepts_progress = True
            if accepts_progress:
                outcomes = dock_fn(
                    jobs,
                    max_workers=eff_workers,
                    skip_failed=eff_skip_failed,
                    on_progress=_on_prog,
                )
            else:
                outcomes = dock_fn(
                    jobs,
                    max_workers=eff_workers,
                    skip_failed=eff_skip_failed,
                )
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

        if progress_span > 0:
            pct = progress_base + int(progress_span * (eng_idx + 1) / max(1, len(eff_engine_impls)))
            cb.progress(pct, 100, f"Finished {eng_key}")

    if ev.is_set():
        _log.info("Docking cancelled after %.2fs (cache_hits=%d)", time.perf_counter() - _t_dock, cache_hits)
        return PipelineResult(project=project, cancelled=True, cache_hits=cache_hits, target_boxes=dict(t_boxes))

    completed_n = 0
    for lig in eff_candidates:
        if any(lig.engine_poses.get(eng.value) for eng, _ in eff_engine_impls):
            lig.status = LigandStatus.COMPLETED
            completed_n += 1
        else:
            lig.status = LigandStatus.FAILED
            lig.error = "; ".join(f"{k}: {v}" for k, v in lig.engine_errors.items()) or "All engines failed"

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
    )


def run_autopilot_pipeline(
    project: Project,
    config: CarbonDockConfig,
    engines: list[DockingProgram],
    *,
    tools: ToolRegistry | None = None,
    engine_impls: list[tuple[DockingProgram, Any]] | None = None,
    chosen_het_sel: str = "",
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
        base_box=None,
        chosen_het_sel=chosen_het_sel,
        pocket_backend=pocket_backend,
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
            if hasattr(impl, "config"):
                if hasattr(impl.config, "exhaustiveness"):
                    impl.config.exhaustiveness = int(exhaustiveness)
                if hasattr(impl.config, "num_poses"):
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
