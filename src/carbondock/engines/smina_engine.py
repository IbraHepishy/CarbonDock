"""Optional Smina and GNINA (CNN-scored) docking engine backend."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import sys
import threading

from carbondock.chemistry.structure import sanitize_ligand_pdbqt, sanitize_receptor_pdbqt
from carbondock.core.config import VinaConfig
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import OutputCallback, TaskRunner, TaskSpec
from carbondock.core.wsl_bridge import build_wsl_exec_command, kill_wsl_process, win_to_wsl_path
from carbondock.engines.base import BatchProgressCallback, DockingEngine, DockingJob, DockingOutcome
from carbondock.engines.result_parser import parse_vina_pdbqt, parse_vina_score_log


class SminaEngine(DockingEngine):
    """Execute Smina or GNINA docking/scoring jobs with Vina-compatible PDBQT output."""

    def __init__(
        self,
        use_gnina: bool = False,
        cnn_scoring: str = "rescore",
        config: VinaConfig | None = None,
        tools: ToolRegistry | None = None,
        cancel_event: threading.Event | None = None,
        on_output: OutputCallback | None = None,
        *,
        cnn_model: str = "default",
        no_gpu: bool = False,
    ) -> None:
        self.use_gnina = use_gnina
        self.cnn_scoring = cnn_scoring
        self.cnn_model = cnn_model
        self.no_gpu = no_gpu
        self.name = "GNINA" if use_gnina else "Smina"
        self.config = config or VinaConfig()
        self.tools = tools or ToolRegistry()
        self.cancel_event = cancel_event or threading.Event()
        self.on_output = on_output

    def _bin_path(self) -> Path:
        exe_name = "gnina" if self.use_gnina else "smina"
        exe = self.tools.find_executable(exe_name)
        if exe is None:
            raise RuntimeError(f"'{exe_name}' executable not found in PATH or bundled tools")
        return exe

    def build_command(
        self,
        job: DockingJob,
        executable: Path | str | None = None,
        *,
        cpu_override: int | None = None,
    ) -> list[str]:
        exe_name = "gnina" if self.use_gnina else "smina"
        wsl_spec = self.tools.resolve_wsl_tool(exe_name) if executable is None else None
        if wsl_spec is not None:
            _distro, exe = wsl_spec
            to_arg = win_to_wsl_path
        else:
            exe = str(executable) if executable is not None else str(self._bin_path())
            to_arg = str
        if job.receptor.prepared_pdbqt is None:
            raise ValueError(f"Receptor '{job.receptor.name}' has no prepared PDBQT")
        if job.ligand.prepared_pdbqt is None:
            raise ValueError(f"Ligand '{job.ligand.name}' has no prepared PDBQT")

        cmd = [
            exe,
            "--receptor",
            to_arg(job.receptor.prepared_pdbqt),
            "--ligand",
            to_arg(job.ligand.prepared_pdbqt),
        ]
        if job.score_only:
            cmd.append("--score_only")
        else:
            if job.box.center is None or job.box.size is None:
                raise ValueError(f"Docking box center/size must be resolved for '{job.ligand.name}'")
            cx, cy, cz = job.box.center
            sx, sy, sz = job.box.size
            out_pdbqt = job.output_dir / f"{job.ligand.name}_{job.receptor.name}_out.pdbqt"
            cpu_val = cpu_override if cpu_override is not None else self.config.cpu
            cmd.extend(
                [
                    "--center_x", f"{cx:.4f}",
                    "--center_y", f"{cy:.4f}",
                    "--center_z", f"{cz:.4f}",
                    "--size_x", f"{sx:.2f}",
                    "--size_y", f"{sy:.2f}",
                    "--size_z", f"{sz:.2f}",
                    "--cpu", str(cpu_val),
                    "--num_modes", str(self.config.num_poses),
                    "--exhaustiveness", str(self.config.exhaustiveness),
                    "--out", to_arg(out_pdbqt),
                ]
            )
        if self.config.scoring and self.config.scoring not in {"default", "vina"}:
            cmd.extend(["--scoring", self.config.scoring])
        if not job.score_only and self.config.seed is not None and self.config.seed != 0:
            cmd.extend(["--seed", str(self.config.seed)])
        if self.use_gnina:
            if self.cnn_scoring:
                cmd.extend(["--cnn_scoring", self.cnn_scoring])
            if self.cnn_model and self.cnn_model != "default":
                cmd.extend(["--cnn", self.cnn_model])
            if self.no_gpu:
                cmd.append("--no_gpu")
        if wsl_spec is not None:
            return build_wsl_exec_command(wsl_spec[0], cmd)
        return cmd

    def _subprocess_env(self) -> dict[str, str] | None:
        if sys.platform != "win32":
            return None
        exe_name = "gnina" if self.use_gnina else "smina"
        if self.tools.resolve_wsl_tool(exe_name) is not None:
            return None
        exe = self.tools.find_executable(exe_name)
        if exe is None:
            return None
        env = dict(os.environ)
        env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
        return env

    def dock_job(self, job: DockingJob, *, cpu_override: int | None = None) -> DockingOutcome:
        job.output_dir.mkdir(parents=True, exist_ok=True)
        tag = "gnina" if self.use_gnina else "smina"
        log_path = job.output_dir / f"{job.ligand.name}_{job.receptor.name}_{tag}.log"
        out_pdbqt = job.output_dir / f"{job.ligand.name}_{job.receptor.name}_out.pdbqt"

        if job.receptor.prepared_pdbqt is not None and Path(job.receptor.prepared_pdbqt).is_file():
            sanitize_receptor_pdbqt(job.receptor.prepared_pdbqt)
        if job.ligand.prepared_pdbqt is not None and Path(job.ligand.prepared_pdbqt).is_file():
            sanitize_ligand_pdbqt(job.ligand.prepared_pdbqt)

        wsl_spec = self.tools.resolve_wsl_tool(tag)
        try:
            cmd = self.build_command(job, cpu_override=cpu_override)
            runner = TaskRunner(cancel_event=self.cancel_event)
            res = runner.run(
                TaskSpec(
                    name=f"{tag}:{job.ligand.id}:{job.receptor.name}",
                    command=cmd,
                    cwd=job.output_dir,
                    env=self._subprocess_env(),
                ),
                on_stdout=self.on_output,
                on_stderr=self.on_output,
            )
            if self.cancel_event.is_set() and wsl_spec is not None:
                kill_wsl_process(wsl_spec[0], tag)
            log_path.write_text(res.stdout + ("\n" + res.stderr if res.stderr else ""), encoding="utf-8")
            if not res.ok:
                return DockingOutcome(
                    ligand_id=job.ligand.id,
                    receptor_name=job.receptor.name,
                    ok=False,
                    log_path=log_path,
                    error=res.error or res.stderr or f"{self.name} execution failed",
                )
            ha = job.ligand.descriptors.heavy_atoms
            if job.score_only:
                poses = parse_vina_score_log(log_path, heavy_atoms=ha)
                raw_out = None
            else:
                poses = parse_vina_pdbqt(
                    out_pdbqt,
                    heavy_atoms=ha,
                    output_dir=job.output_dir,
                    prefix=f"{job.ligand.name}_{job.receptor.name}",
                    template_sdf=job.ligand.prepared_sdf,
                )
                raw_out = out_pdbqt
            return DockingOutcome(
                ligand_id=job.ligand.id,
                receptor_name=job.receptor.name,
                ok=True,
                poses=poses,
                raw_output_path=raw_out,
                log_path=log_path,
            )
        except Exception as exc:  # noqa: BLE001
            return DockingOutcome(
                ligand_id=job.ligand.id,
                receptor_name=job.receptor.name,
                ok=False,
                log_path=log_path if log_path.exists() else None,
                error=str(exc),
            )

    def dock_batch(
        self,
        jobs: list[DockingJob],
        max_workers: int = 1,
        skip_failed: bool = True,
        on_progress: BatchProgressCallback | None = None,
    ) -> list[DockingOutcome]:
        if max_workers <= 1 or len(jobs) <= 1:
            return super().dock_batch(jobs, max_workers=1, skip_failed=skip_failed, on_progress=on_progress)

        total = len(jobs)
        effective_workers = min(max_workers, total)
        per_job_cpu = max(1, self.config.cpu // effective_workers)
        ordered: list[DockingOutcome | None] = [None] * total
        completed = 0
        lock = threading.Lock()
        with ThreadPoolExecutor(max_workers=effective_workers) as pool:
            futs = {pool.submit(self.dock_job, job, cpu_override=per_job_cpu): idx for idx, job in enumerate(jobs)}
            for fut in as_completed(futs):
                idx = futs[fut]
                outcome = fut.result()
                ordered[idx] = outcome
                with lock:
                    completed += 1
                    count = completed
                if on_progress is not None:
                    on_progress(count, total, outcome)
                if not outcome.ok and not skip_failed:
                    self.cancel_event.set()
        return [o for o in ordered if o is not None]
