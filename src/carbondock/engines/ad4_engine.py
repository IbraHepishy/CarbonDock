"""AutoDock4 and AutoDock4Zn engine with pure-Python GPF/DPF builders and shared AutoGrid4 maps."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import shutil
import threading

from carbondock.core.config import AD4Config
from carbondock.core.models import DockingBox
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import OutputCallback, TaskRunner, TaskSpec
from carbondock.engines.base import BatchProgressCallback, DockingEngine, DockingJob, DockingOutcome
from carbondock.engines.result_parser import parse_ad4_dlg
from carbondock.engines.zinc_pseudo import add_zinc_pseudoatoms

_AD4ZN_POTENTIALS = (
    "nbp_r_eps 0.25 3.8581 12 6 NA TZ\n"
    "nbp_r_eps 2.1  0.6391 12 6 OA Zn\n"
    "nbp_r_eps 2.25 1.2617 12 6 SA Zn\n"
    "nbp_r_eps 1.0  0.0    12 6 HD Zn\n"
    "nbp_r_eps 2.0  0.001  12 6 NA Zn\n"
    "nbp_r_eps 2.0  0.0493 12 6  N Zn\n"
)


def extract_pdbqt_atom_types(pdbqt_path: Path | str) -> list[str]:
    """Extract unique AutoDock atom types from column 78-79 of a PDBQT file in encounter order."""
    types: list[str] = []
    seen: set[str] = set()
    for line in Path(pdbqt_path).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("ATOM  ") or line.startswith("HETATM"):
            atype = line[77:79].strip() if len(line) >= 78 else ""
            if atype and atype not in seen:
                seen.add(atype)
                types.append(atype)
    return types


def write_gpf(
    receptor_pdbqt: Path | str,
    ligand_types: list[str],
    box: DockingBox,
    output_gpf: Path | str,
    parameter_file: Path | str | None = None,
    is_zn: bool = False,
) -> Path:
    """Write an AutoGrid4 .gpf file without MGLTools."""
    rec_path = Path(receptor_pdbqt)
    gpf_path = Path(output_gpf)
    gpf_path.parent.mkdir(parents=True, exist_ok=True)

    if box.center is None or box.size is None:
        raise ValueError("DockingBox center and size must be set before generating GPF")

    rec_types = extract_pdbqt_atom_types(rec_path) or ["A", "C", "HD", "N", "NA", "OA", "SA"]
    npts = [max(2, int(round(s / box.spacing))) for s in box.size]
    # AutoGrid4 requires even npts and standard binaries enforce <= 126 per axis
    npts = [min(126, n if n % 2 == 0 else n + 1) for n in npts]

    rec_name = rec_path.name
    rec_stem = rec_path.stem
    cx, cy, cz = box.center

    lines: list[str] = []
    if parameter_file is not None:
        lines.append(f"parameter_file {Path(parameter_file).name}\n")
    elif is_zn:
        lines.append("parameter_file AD4Zn.dat\n")

    lines.extend(
        [
            f"npts {npts[0]} {npts[1]} {npts[2]}                        # num.grid points in xyz\n",
            f"gridfld {rec_stem}.maps.fld                  # grid_data_file\n",
            f"spacing {box.spacing:.3f}                        # spacing(A)\n",
            f"receptor_types {' '.join(rec_types)}         # receptor atom types\n",
            f"ligand_types {' '.join(ligand_types)}        # ligand atom types\n",
            f"receptor {rec_name}                          # macromolecule\n",
            f"gridcenter {cx:.4f} {cy:.4f} {cz:.4f}        # xyz-coordinates or auto\n",
            "smooth 0.5                                   # store minimum energy w/in rad(A)\n",
        ]
    )
    for atype in ligand_types:
        lines.append(f"map {rec_stem}.{atype}.map                 # atom-specific affinity map\n")
    lines.extend(
        [
            f"elecmap {rec_stem}.e.map                     # electrostatic potential map\n",
            f"dsolvmap {rec_stem}.d.map                    # desolvation potential map\n",
            "dielectric -0.1465                           # <0, AD4 distance-dep.diel;>0, constant\n",
        ]
    )
    if is_zn:
        lines.append(_AD4ZN_POTENTIALS)

    gpf_path.write_text("".join(lines), encoding="utf-8")
    return gpf_path


def write_dpf(
    receptor_pdbqt: Path | str,
    ligand_pdbqt: Path | str,
    ligand_types: list[str],
    output_dpf: Path | str,
    ga_run: int = 20,
    ga_num_evals: int = 2500000,
    rmstol: float = 2.0,
    parameter_file: Path | str | None = None,
    score_only: bool = False,
    seed: int | None = 42,
) -> Path:
    """Write an AutoDock4 .dpf file without MGLTools."""
    rec_stem = Path(receptor_pdbqt).stem
    lig_name = Path(ligand_pdbqt).name
    dpf_path = Path(output_dpf)
    dpf_path.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = ["autodock_parameter_version 4.2       # used by autodock to validate parameter set\n"]
    if parameter_file is not None:
        lines.append(f"parameter_file {Path(parameter_file).name}\n")
    seed_line = (
        f"seed {int(seed)}                         # fixed reproducible seed\n"
        if (seed is not None and int(seed) > 0)
        else "seed pid time                        # seeds for random generator\n"
    )
    lines.extend(
        [
            "outlev 1                             # diagnostic output level\n",
            "intelec                              # calculate internal electrostatics\n",
            seed_line,
            f"ligand_types {' '.join(ligand_types)}        # atoms types in ligand\n",
            f"fld {rec_stem}.maps.fld              # grid_data_file\n",
        ]
    )
    for atype in ligand_types:
        lines.append(f"map {rec_stem}.{atype}.map         # atom-specific affinity map\n")
    lines.extend(
        [
            f"elecmap {rec_stem}.e.map             # electrostatics map\n",
            f"desolvmap {rec_stem}.d.map           # desolvation map\n",
            f"move {lig_name}                      # small molecule\n",
            "about 0.0 0.0 0.0                    # small molecule center\n",
        ]
    )
    if score_only:
        lines.append("epdb                                 # evaluate ligand specified by move\n")
    else:
        lines.extend(
            [
                "tran0 random                         # initial coordinates/A or random\n",
                "quaternion0 random                   # initial orientation\n",
                "dihe0 random                         # initial dihedrals (relative) or random\n",
                f"rmstol {rmstol:.2f}                         # cluster_tolerance/A\n",
                "ga_pop_size 150                      # number of individuals in population\n",
                f"ga_num_evals {ga_num_evals}                 # maximum number of energy evaluations\n",
                "ga_num_generations 27000             # maximum number of generations\n",
                "ga_elitism 1                         # number of top individuals to survive\n",
                "ga_mutation_rate 0.02                # rate of gene mutation\n",
                "ga_crossover_rate 0.8                # rate of crossover\n",
                "ga_window_size 10                    # window size for linear ranking\n",
                "ga_cauchy_alpha 0.0                  # Alpha parameter of Cauchy distribution\n",
                "ga_cauchy_beta 1.0                   # Beta parameter of Cauchy distribution\n",
                "set_ga                               # set the above parameters for GA or LGA\n",
                "sw_max_its 300                       # iterations of Solis & Wets local search\n",
                "sw_max_succ 4                        # consecutive successes before changing rho\n",
                "sw_max_fail 4                        # consecutive failures before changing rho\n",
                "sw_rho 1.0                           # size of local search space to sample\n",
                "sw_lb_rho 0.01                       # lower bound on rho\n",
                "ls_search_freq 0.06                  # probability of performing local search\n",
                "set_psw1                             # set the above pseudo-Solis & Wets parameters\n",
                "unbound_model bound                  # state of unbound ligand\n",
                f"ga_run {ga_run}                             # do this many hybrid GA-LS runs\n",
                "analysis                             # perform a ranked cluster analysis\n",
            ]
        )

    dpf_path.write_text("".join(lines), encoding="utf-8")
    return dpf_path


class AD4Engine(DockingEngine):
    """Execute AutoDock4 or AutoDock4Zn jobs with shared AutoGrid4 map caching."""

    def __init__(
        self,
        is_zn: bool = False,
        config: AD4Config | None = None,
        parameter_file: Path | None = None,
        tools: ToolRegistry | None = None,
        cancel_event: threading.Event | None = None,
        on_output: OutputCallback | None = None,
    ) -> None:
        self.is_zn = is_zn
        self.name = "AutoDockZn" if is_zn else "AutoDock4"
        self.config = config or AD4Config()
        self.parameter_file = parameter_file
        self.tools = tools or ToolRegistry()
        self.cancel_event = cancel_event or threading.Event()
        self.on_output = on_output

    def _prepare_receptor_for_ad4(self, job: DockingJob, work_dir: Path) -> Path:
        if job.receptor.prepared_pdbqt is None:
            raise ValueError(f"Receptor '{job.receptor.name}' has no prepared PDBQT")
        rec_src = job.receptor.prepared_pdbqt
        if self.is_zn:
            tz_dest = work_dir / f"{rec_src.stem}_TZ.pdbqt"
            if not tz_dest.exists():
                add_zinc_pseudoatoms(rec_src, tz_dest)
            ad4zn_dat = self.parameter_file or self.tools.find_ad4zn_dat()
            if ad4zn_dat is not None and ad4zn_dat.is_file():
                target_dat = work_dir / ad4zn_dat.name
                if not target_dat.exists():
                    shutil.copy2(ad4zn_dat, target_dat)
            return tz_dest

        rec_dest = work_dir / rec_src.name
        if not rec_dest.exists():
            shutil.copy2(rec_src, rec_dest)
        if self.parameter_file is not None and self.parameter_file.is_file():
            target_dat = work_dir / self.parameter_file.name
            if not target_dat.exists():
                shutil.copy2(self.parameter_file, target_dat)
        return rec_dest

    def _run_autogrid(
        self,
        rec_pdbqt: Path,
        ligand_types: list[str],
        box: DockingBox,
        grid_dir: Path,
    ) -> Path:
        autogrid = self.tools.find_executable("autogrid4")
        if autogrid is None:
            raise RuntimeError("AutoGrid4 ('autogrid4') executable not found")
        gpf_path = grid_dir / f"{rec_pdbqt.stem}.gpf"
        glg_path = grid_dir / f"{rec_pdbqt.stem}.glg"
        param_file = self.parameter_file or (self.tools.find_ad4zn_dat() if self.is_zn else None)
        write_gpf(rec_pdbqt, ligand_types, box, gpf_path, parameter_file=param_file, is_zn=self.is_zn)

        runner = TaskRunner(cancel_event=self.cancel_event)
        res = runner.run(
            TaskSpec(
                name=f"autogrid4:{rec_pdbqt.stem}",
                command=[str(autogrid), "-p", gpf_path.name, "-l", glg_path.name],
                cwd=grid_dir,
            ),
            on_stdout=self.on_output,
            on_stderr=self.on_output,
        )
        if not res.ok:
            raise RuntimeError(res.error or res.stderr or "AutoGrid4 execution failed")
        return gpf_path

    def dock_job(self, job: DockingJob) -> DockingOutcome:
        return self.dock_batch([job], max_workers=1, skip_failed=True)[0]

    def dock_batch(
        self,
        jobs: list[DockingJob],
        max_workers: int = 1,
        skip_failed: bool = True,
        on_progress: BatchProgressCallback | None = None,
    ) -> list[DockingOutcome]:
        if not jobs:
            return []

        autodock = self.tools.find_executable("autodock4")
        if autodock is None:
            return [
                DockingOutcome(
                    ligand_id=j.ligand.id,
                    receptor_name=j.receptor.name,
                    ok=False,
                    error="AutoDock4 ('autodock4') executable not found",
                )
                for j in jobs
            ]

        # Group jobs sharing the exact same (receptor, box center, box size, spacing)
        # so AutoGrid4 computes affinity maps ONCE for the union of all ligand types.
        groups: dict[tuple[str, tuple[float, float, float] | None, tuple[float, float, float] | None, float], list[DockingJob]] = {}
        for job in jobs:
            key = (job.receptor.name, job.box.center, job.box.size, job.box.spacing)
            groups.setdefault(key, []).append(job)

        outcomes: list[DockingOutcome] = []
        completed = 0
        total = len(jobs)

        for _key, group_jobs in groups.items():
            if self.cancel_event.is_set():
                return outcomes
            # Compute union of ligand atom types across the group
            union_types: list[str] = []
            seen_types: set[str] = set()
            for gj in group_jobs:
                if gj.ligand.prepared_pdbqt is not None and gj.ligand.prepared_pdbqt.is_file():
                    for at in extract_pdbqt_atom_types(gj.ligand.prepared_pdbqt):
                        if at not in seen_types:
                            seen_types.add(at)
                            union_types.append(at)

            first_job = group_jobs[0]
            shared_grid_dir = first_job.output_dir.parent.parent / "_shared_grid" / first_job.receptor.name
            shared_grid_dir.mkdir(parents=True, exist_ok=True)

            try:
                rec_in_grid = self._prepare_receptor_for_ad4(first_job, shared_grid_dir)
                self._run_autogrid(rec_in_grid, union_types, first_job.box, shared_grid_dir)
            except Exception as exc:  # noqa: BLE001
                for gj in group_jobs:
                    out = DockingOutcome(
                        ligand_id=gj.ligand.id,
                        receptor_name=gj.receptor.name,
                        ok=False,
                        error=str(exc),
                    )
                    outcomes.append(out)
                    completed += 1
                    if on_progress is not None:
                        on_progress(completed, total, out)
                if not skip_failed:
                    break
                continue

            eff_workers = max(1, min(int(max_workers), len(group_jobs)))
            per_job_cpu = max(1, int(getattr(self.config, "cpu", 1) or 1) // eff_workers)

            def _run_one_ad4(
                gj: DockingJob,
                _shared_grid_dir: Path = shared_grid_dir,
                _rec_in_grid: Path = rec_in_grid,
                _per_job_cpu: int = per_job_cpu,
            ) -> DockingOutcome:
                if self.cancel_event.is_set():
                    return DockingOutcome(
                        ligand_id=gj.ligand.id,
                        receptor_name=gj.receptor.name,
                        ok=False,
                        error="Docking cancelled",
                    )
                gj.output_dir.mkdir(parents=True, exist_ok=True)
                base_stem = f"{gj.ligand.name}_{gj.receptor.name}"
                dlg_path = gj.output_dir / f"{base_stem}_out.dlg"
                dpf_path = gj.output_dir / f"{base_stem}.dpf"
                try:
                    if gj.ligand.prepared_pdbqt is None:
                        raise ValueError(f"Ligand '{gj.ligand.name}' has no prepared PDBQT")
                    lig_copy = gj.output_dir / gj.ligand.prepared_pdbqt.name
                    if gj.ligand.prepared_pdbqt.resolve() != lig_copy.resolve():
                        shutil.copy2(gj.ligand.prepared_pdbqt, lig_copy)
                    for map_file in _shared_grid_dir.glob(f"{_rec_in_grid.stem}.*"):
                        dest_map = gj.output_dir / map_file.name
                        if not dest_map.exists():
                            shutil.copy2(map_file, dest_map)
                    for dat_file in _shared_grid_dir.glob("*.dat"):
                        dest_dat = gj.output_dir / dat_file.name
                        if not dest_dat.exists():
                            shutil.copy2(dat_file, dest_dat)

                    lig_types = extract_pdbqt_atom_types(lig_copy)
                    param_file = self.parameter_file or (self.tools.find_ad4zn_dat() if self.is_zn else None)
                    total_runs = max(1, int(self.config.ga_run))
                    n_chunks = 1 if (gj.score_only or total_runs <= 1 or _per_job_cpu <= 1) else min(_per_job_cpu, total_runs)

                    if n_chunks == 1:
                        write_dpf(
                            _rec_in_grid,
                            lig_copy,
                            lig_types,
                            dpf_path,
                            ga_run=self.config.ga_run,
                            ga_num_evals=self.config.ga_num_eval,
                            rmstol=self.config.rmstol,
                            parameter_file=param_file,
                            score_only=gj.score_only,
                            seed=self.config.seed,
                        )
                        runner = TaskRunner(cancel_event=self.cancel_event)
                        res = runner.run(
                            TaskSpec(
                                name=f"autodock4:{gj.ligand.id}:{gj.receptor.name}",
                                command=[str(autodock), "-p", dpf_path.name, "-l", dlg_path.name],
                                cwd=gj.output_dir,
                            ),
                            on_stdout=self.on_output,
                            on_stderr=self.on_output,
                        )
                        if not res.ok:
                            raise RuntimeError(res.error or res.stderr or "AutoDock4 execution failed")
                        poses = parse_ad4_dlg(
                            dlg_path,
                            heavy_atoms=gj.ligand.descriptors.heavy_atoms,
                            output_dir=gj.output_dir,
                            prefix=base_stem,
                            score_only=gj.score_only,
                            template_sdf=gj.ligand.prepared_sdf,
                        )
                    else:
                        base_r, rem = divmod(total_runs, n_chunks)
                        chunk_runs_list = [base_r + (1 if i < rem else 0) for i in range(n_chunks)]
                        base_seed = int(self.config.seed) if (self.config.seed is not None and int(self.config.seed) > 0) else None

                        def _run_chunk(c_idx: int, c_runs: int) -> tuple[int, Path, str]:
                            if self.cancel_event.is_set():
                                raise RuntimeError("Docking cancelled")
                            c_dpf = gj.output_dir / f"{base_stem}_c{c_idx}.dpf"
                            c_dlg = gj.output_dir / f"{base_stem}_c{c_idx}_out.dlg"
                            c_seed = (base_seed + c_idx * 1000) if base_seed is not None else None
                            write_dpf(
                                _rec_in_grid,
                                lig_copy,
                                lig_types,
                                c_dpf,
                                ga_run=c_runs,
                                ga_num_evals=self.config.ga_num_eval,
                                rmstol=self.config.rmstol,
                                parameter_file=param_file,
                                score_only=False,
                                seed=c_seed,
                            )
                            c_runner = TaskRunner(cancel_event=self.cancel_event)
                            c_res = c_runner.run(
                                TaskSpec(
                                    name=f"autodock4:{gj.ligand.id}:{gj.receptor.name}:c{c_idx}",
                                    command=[str(autodock), "-p", c_dpf.name, "-l", c_dlg.name],
                                    cwd=gj.output_dir,
                                ),
                                on_stdout=self.on_output,
                                on_stderr=self.on_output,
                            )
                            if not c_res.ok:
                                raise RuntimeError(c_res.error or c_res.stderr or f"AutoDock4 chunk {c_idx} failed")
                            return c_idx, c_dlg, f"{base_stem}_c{c_idx}"

                        chunk_results: list[tuple[int, Path, str]] = []
                        with ThreadPoolExecutor(max_workers=n_chunks) as chunk_pool:
                            c_futs = [
                                chunk_pool.submit(_run_chunk, c_idx, c_runs)
                                for c_idx, c_runs in enumerate(chunk_runs_list)
                            ]
                            for fut in as_completed(c_futs):
                                chunk_results.append(fut.result())

                        chunk_results.sort(key=lambda t: t[0])
                        merged_dlg_parts: list[str] = []
                        poses = []
                        for c_idx, c_dlg, c_prefix in chunk_results:
                            if c_dlg.is_file():
                                merged_dlg_parts.append(
                                    f"===== CARBON_DOCK AD4 CHUNK {c_idx} ({c_dlg.name}) =====\n"
                                    + c_dlg.read_text(encoding="utf-8", errors="replace")
                                )
                                poses.extend(
                                    parse_ad4_dlg(
                                        c_dlg,
                                        heavy_atoms=gj.ligand.descriptors.heavy_atoms,
                                        output_dir=gj.output_dir,
                                        prefix=c_prefix,
                                        score_only=False,
                                        template_sdf=gj.ligand.prepared_sdf,
                                    )
                                )
                        dlg_path.write_text("\n".join(merged_dlg_parts), encoding="utf-8")
                        poses.sort(key=lambda p: p.affinity_kcal)
                        for p_rank, pose_obj in enumerate(poses, start=1):
                            pose_obj.pose_id = p_rank

                    return DockingOutcome(
                        ligand_id=gj.ligand.id,
                        receptor_name=gj.receptor.name,
                        ok=True,
                        poses=poses,
                        raw_output_path=dlg_path,
                        log_path=dlg_path,
                    )
                except Exception as exc:  # noqa: BLE001
                    return DockingOutcome(
                        ligand_id=gj.ligand.id,
                        receptor_name=gj.receptor.name,
                        ok=False,
                        log_path=dlg_path if dlg_path.exists() else None,
                        error=str(exc),
                    )

            if eff_workers == 1:
                for gj in group_jobs:
                    if self.cancel_event.is_set():
                        return outcomes
                    out = _run_one_ad4(gj)
                    outcomes.append(out)
                    completed += 1
                    if on_progress is not None:
                        on_progress(completed, total, out)
                    if not out.ok and not skip_failed:
                        return outcomes
            else:
                group_ordered: list[DockingOutcome | None] = [None] * len(group_jobs)
                lock = threading.Lock()
                with ThreadPoolExecutor(max_workers=eff_workers) as pool:
                    futs = {pool.submit(_run_one_ad4, gj): i for i, gj in enumerate(group_jobs)}
                    for fut in as_completed(futs):
                        i = futs[fut]
                        out = fut.result()
                        group_ordered[i] = out
                        with lock:
                            completed += 1
                            cnt = completed
                        if on_progress is not None:
                            on_progress(cnt, total, out)
                        if not out.ok and not skip_failed:
                            self.cancel_event.set()
                outcomes.extend(o for o in group_ordered if o is not None)
                if not skip_failed and any(not o.ok for o in group_ordered if o is not None):
                    return outcomes

        return outcomes
