"""AutoDock Vina 1.2.x docking engine (single, off-target, scoring, and batch)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import threading
from typing import Any

from carbondock.chemistry.structure import sanitize_ligand_pdbqt, sanitize_receptor_pdbqt
from carbondock.core.config import VinaConfig
from carbondock.core.paths import ToolRegistry, has_python_vina
from carbondock.core.runner import OutputCallback, TaskRunner, TaskSpec
from carbondock.engines.base import BatchProgressCallback, DockingEngine, DockingJob, DockingOutcome
from carbondock.engines.result_parser import parse_vina_pdbqt, parse_vina_score_log


class VinaEngine(DockingEngine):
    """Execute AutoDock Vina docking or score_only jobs without os.chdir()."""

    name = "AutoDock Vina"

    def __init__(
        self,
        config: VinaConfig | None = None,
        tools: ToolRegistry | None = None,
        cancel_event: threading.Event | None = None,
        on_output: OutputCallback | None = None,
    ) -> None:
        self.config = config or VinaConfig()
        self.tools = tools or ToolRegistry()
        self.cancel_event = cancel_event or threading.Event()
        self.on_output = on_output
        self._cached_vina: Any = None
        self._cached_map_key: tuple[Any, ...] | None = None

    def _vina_bin(self) -> Path:
        exe = self.tools.find_executable("vina")
        if exe is None:
            raise RuntimeError("AutoDock Vina ('vina') executable not found in PATH or bundled tools")
        return exe

    def build_command(
        self,
        job: DockingJob,
        vina_exec: Path | str | None = None,
        *,
        cpu_override: int | None = None,
    ) -> list[str]:
        """Build the Vina CLI argument list for docking or score_only mode."""
        exe = str(vina_exec) if vina_exec is not None else str(self._vina_bin())
        if job.receptor.prepared_pdbqt is None:
            raise ValueError(f"Receptor '{job.receptor.name}' has no prepared PDBQT")
        if job.ligand.prepared_pdbqt is None:
            raise ValueError(f"Ligand '{job.ligand.name}' has no prepared PDBQT")

        cmd = [
            exe,
            "--receptor",
            str(job.receptor.prepared_pdbqt),
            "--ligand",
            str(job.ligand.prepared_pdbqt),
        ]
        if job.score_only:
            cmd.append("--score_only")
            return cmd

        if job.box.center is None or job.box.size is None:
            raise ValueError(f"Docking box center/size must be resolved for '{job.ligand.name}'")

        cx, cy, cz = job.box.center
        sx, sy, sz = job.box.size
        out_pdbqt = job.output_dir / f"{job.ligand.name}_{job.receptor.name}_out.pdbqt"

        cpu_val = cpu_override if cpu_override is not None else self.config.cpu
        cmd.extend(
            [
                "--center_x",
                f"{cx:.4f}",
                "--center_y",
                f"{cy:.4f}",
                "--center_z",
                f"{cz:.4f}",
                "--size_x",
                f"{sx:.2f}",
                "--size_y",
                f"{sy:.2f}",
                "--size_z",
                f"{sz:.2f}",
                "--cpu",
                str(cpu_val),
                "--num_modes",
                str(self.config.num_poses),
                "--exhaustiveness",
                str(self.config.exhaustiveness),
                "--out",
                str(out_pdbqt),
            ]
        )
        if self.config.scoring and self.config.scoring != "vina":
            cmd.extend(["--scoring", self.config.scoring])
        if self.config.seed is not None and self.config.seed != 0:
            cmd.extend(["--seed", str(self.config.seed)])
        return cmd

    def _validate_job_inputs(self, job: DockingJob) -> None:
        if job.receptor.prepared_pdbqt is None:
            raise ValueError(f"Receptor '{job.receptor.name}' has no prepared PDBQT")
        if job.ligand.prepared_pdbqt is None:
            raise ValueError(f"Ligand '{job.ligand.name}' has no prepared PDBQT")
        if not job.score_only and (job.box.center is None or job.box.size is None):
            raise ValueError(f"Docking box center/size must be resolved for '{job.ligand.name}'")

    def _emit_output(self, line: str) -> None:
        if self.on_output is not None:
            self.on_output("vina-api", line)

    def _dock_job_python_api(
        self,
        job: DockingJob,
        out_pdbqt: Path,
        log_path: Path,
        *,
        cpu_override: int | None = None,
        reuse_maps: bool = True,
    ) -> DockingOutcome:
        """Execute AutoDock Vina via the in-process ``vina`` Python package."""
        try:
            self._validate_job_inputs(job)
            if self.cancel_event.is_set():
                return DockingOutcome(
                    ligand_id=job.ligand.id,
                    receptor_name=job.receptor.name,
                    ok=False,
                    error="Docking cancelled before start",
                )

            from vina import Vina  # type: ignore[import-not-found]

            scoring = self.config.scoring or "vina"
            cpu_val = cpu_override if cpu_override is not None else self.config.cpu
            seed_val = int(self.config.seed) if (self.config.seed is not None and self.config.seed != 0) else 0
            ha = job.ligand.descriptors.heavy_atoms

            if job.score_only:
                self._emit_output(f"[vina-api] Initializing Vina(sf_name={scoring}, cpu={cpu_val}, seed={seed_val})")
                v = Vina(sf_name=scoring, cpu=cpu_val, seed=seed_val)
                v.set_receptor(str(job.receptor.prepared_pdbqt))
                v.set_ligand_from_file(str(job.ligand.prepared_pdbqt))
                energies = v.score()
                score_val = float(energies[0]) if isinstance(energies, (list, tuple)) or hasattr(energies, "__getitem__") else float(energies)
                log_text = f"AutoDock Vina Python API (score_only)\nAffinity: {score_val:.4f} (kcal/mol)\n"
                log_path.write_text(log_text, encoding="utf-8")
                self._emit_output(f"[vina-api] Affinity: {score_val:.4f} kcal/mol")
                poses = parse_vina_score_log(log_path, heavy_atoms=ha)
                return DockingOutcome(
                    ligand_id=job.ligand.id,
                    receptor_name=job.receptor.name,
                    ok=True,
                    poses=poses,
                    raw_output_path=None,
                    log_path=log_path,
                )

            if self.cancel_event.is_set():
                return DockingOutcome(
                    ligand_id=job.ligand.id,
                    receptor_name=job.receptor.name,
                    ok=False,
                    error="Docking cancelled",
                )

            assert job.box.center is not None and job.box.size is not None
            assert job.receptor.prepared_pdbqt is not None
            cx, cy, cz = job.box.center
            sx, sy, sz = job.box.size
            map_key = (
                str(Path(job.receptor.prepared_pdbqt).resolve()),
                scoring,
                cpu_val,
                seed_val,
                round(float(cx), 4),
                round(float(cy), 4),
                round(float(cz), 4),
                round(float(sx), 2),
                round(float(sy), 2),
                round(float(sz), 2),
            )
            if reuse_maps and self._cached_vina is not None and self._cached_map_key == map_key:
                v = self._cached_vina
                self._emit_output(
                    f"[vina-api] Reusing cached affinity maps center=({cx:.3f}, {cy:.3f}, {cz:.3f}) size=({sx:.2f}, {sy:.2f}, {sz:.2f})"
                )
            else:
                self._emit_output(f"[vina-api] Initializing Vina(sf_name={scoring}, cpu={cpu_val}, seed={seed_val})")
                v = Vina(sf_name=scoring, cpu=cpu_val, seed=seed_val)
                v.set_receptor(str(job.receptor.prepared_pdbqt))
                self._emit_output(f"[vina-api] Computing maps center=({cx:.3f}, {cy:.3f}, {cz:.3f}) size=({sx:.2f}, {sy:.2f}, {sz:.2f})")
                v.compute_vina_maps(center=[float(cx), float(cy), float(cz)], box_size=[float(sx), float(sy), float(sz)])
                if reuse_maps:
                    self._cached_vina = v
                    self._cached_map_key = map_key

            if self.cancel_event.is_set():
                return DockingOutcome(
                    ligand_id=job.ligand.id,
                    receptor_name=job.receptor.name,
                    ok=False,
                    error="Docking cancelled",
                )

            v.set_ligand_from_file(str(job.ligand.prepared_pdbqt))
            self._emit_output(
                f"[vina-api] Docking {job.ligand.name} (exhaustiveness={self.config.exhaustiveness}, n_poses={self.config.num_poses})"
            )
            v.dock(exhaustiveness=self.config.exhaustiveness, n_poses=self.config.num_poses)
            v.write_poses(str(out_pdbqt), n_poses=self.config.num_poses, overwrite=True)

            poses = parse_vina_pdbqt(
                out_pdbqt,
                heavy_atoms=ha,
                output_dir=job.output_dir,
                prefix=f"{job.ligand.name}_{job.receptor.name}",
                template_sdf=job.ligand.prepared_sdf,
            )
            summary_lines = [
                "AutoDock Vina Python API",
                f"receptor={job.receptor.prepared_pdbqt}",
                f"ligand={job.ligand.prepared_pdbqt}",
                f"scoring={scoring} cpu={cpu_val} seed={seed_val} exhaustiveness={self.config.exhaustiveness} num_poses={self.config.num_poses}",
            ]
            for p in poses:
                summary_lines.append(f"Pose {p.pose_id}: Affinity = {p.affinity_kcal:.3f} kcal/mol")
            log_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

            return DockingOutcome(
                ligand_id=job.ligand.id,
                receptor_name=job.receptor.name,
                ok=True,
                poses=poses,
                raw_output_path=out_pdbqt,
                log_path=log_path,
            )
        except Exception as exc:  # noqa: BLE001
            if reuse_maps:
                self._cached_vina = None
                self._cached_map_key = None
            return DockingOutcome(
                ligand_id=job.ligand.id,
                receptor_name=job.receptor.name,
                ok=False,
                log_path=log_path if log_path.exists() else None,
                error=str(exc),
            )

    def dock_job(
        self,
        job: DockingJob,
        *,
        cpu_override: int | None = None,
        reuse_maps: bool = True,
    ) -> DockingOutcome:
        job.output_dir.mkdir(parents=True, exist_ok=True)
        log_path = job.output_dir / f"{job.ligand.name}_{job.receptor.name}_vina.log"
        out_pdbqt = job.output_dir / f"{job.ligand.name}_{job.receptor.name}_out.pdbqt"

        if job.receptor.prepared_pdbqt is not None and Path(job.receptor.prepared_pdbqt).is_file():
            sanitize_receptor_pdbqt(job.receptor.prepared_pdbqt)
        if job.ligand.prepared_pdbqt is not None and Path(job.ligand.prepared_pdbqt).is_file():
            sanitize_ligand_pdbqt(job.ligand.prepared_pdbqt)

        if self.tools.find_executable("vina") is None and has_python_vina():
            return self._dock_job_python_api(
                job,
                out_pdbqt,
                log_path,
                cpu_override=cpu_override,
                reuse_maps=reuse_maps,
            )

        try:
            cmd = self.build_command(job, cpu_override=cpu_override)
            runner = TaskRunner(cancel_event=self.cancel_event)
            res = runner.run(
                TaskSpec(name=f"vina:{job.ligand.id}:{job.receptor.name}", command=cmd, cwd=job.output_dir),
                on_stdout=self.on_output,
                on_stderr=self.on_output,
            )
            log_path.write_text(res.stdout + ("\n" + res.stderr if res.stderr else ""), encoding="utf-8")

            if not res.ok:
                return DockingOutcome(
                    ligand_id=job.ligand.id,
                    receptor_name=job.receptor.name,
                    ok=False,
                    log_path=log_path,
                    error=res.error or res.stderr or "Vina execution failed",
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
            futs = {
                pool.submit(self.dock_job, job, cpu_override=per_job_cpu, reuse_maps=False): idx
                for idx, job in enumerate(jobs)
            }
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
