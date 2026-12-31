"""Engine factory, callbacks, result types, and preparation helpers for the docking pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
import threading
import time
from typing import Any, Callable

from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.pose_audit import PoseAuditResult
from carbondock.chemistry.ligand_prep import expand_undefined_stereoisomers, prepare_ligand_batch
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.core.config import AD4Config, CarbonDockConfig, GninaConfig, SminaConfig, VinaConfig
from carbondock.core.models import (
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    Project,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import save_project
from carbondock.core.runner import OutputCallback, TaskRunner
from carbondock.engines.ad4_engine import AD4Engine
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
    on_process_output: OutputCallback | None = None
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
    engine_runtimes_s: dict[str, float] = field(default_factory=dict)


def build_docking_engine(
    program: DockingProgram,
    config: CarbonDockConfig,
    *,
    para_file: Path | None = None,
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
    on_output: OutputCallback | None = None,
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


def compute_effective_exhaustiveness(
    base_exhaustiveness: int,
    rot_bonds: int | None,
    *,
    adaptive: bool = False,
) -> int:
    """Scale docking exhaustiveness for flexible ligands when adaptive mode is enabled."""
    base = max(1, int(base_exhaustiveness))
    if not adaptive or rot_bonds is None or rot_bonds <= 6:
        return base
    if rot_bonds <= 10:
        return max(base, 16)
    return max(base, min(32, max(24, base)))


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
