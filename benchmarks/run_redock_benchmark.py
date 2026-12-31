"""CarbonDock Multi-Engine Redocking, PoseBusters, Agreement & Cache Benchmark Harness.

Usage:
    python benchmarks/run_redock_benchmark.py --offline-only --out benchmark_out/
    python benchmarks/run_redock_benchmark.py --manifest benchmarks/manifests/astex_posebusters_subset.json --out benchmark_out/
    python benchmarks/run_redock_benchmark.py --pdb 4asd.pdb --het A:BAX:1500 --engines "AutoDock Vina,Smina" --out out/
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any

# Allow running directly as `python benchmarks/run_redock_benchmark.py`
_BENCH_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _BENCH_DIR.parent
if str(_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BENCH_DIR))

from benchmark_report import export_benchmark_artifacts  # noqa: E402
from carbondock.analysis.pooled_rerank import rerank_pooled_engine_poses  # noqa: E402
from carbondock.analysis.pose_audit import audit_pose  # noqa: E402
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd, compute_heavy_atom_rmsd  # noqa: E402
from carbondock.chemistry.ligand_prep import ingest_ligands  # noqa: E402
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb  # noqa: E402
from carbondock.chemistry.pose_refine import refine_pose_in_pocket  # noqa: E402
from carbondock.chemistry.structure import StructureInfo  # noqa: E402
from carbondock.core.config import CarbonDockConfig  # noqa: E402
from carbondock.core.models import (  # noqa: E402
    BoxMode,
    DockingBox,
    DockingProgram,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.paths import ToolRegistry, has_python_vina  # noqa: E402
from carbondock.core.pipeline import prepare_project, resolve_project_box, run_docking_pipeline  # noqa: E402
from carbondock.core.project_io import create_project_dirs  # noqa: E402

DEFAULT_MANIFEST = _BENCH_DIR / "manifests" / "astex_posebusters_subset.json"
DEFAULT_ENGINES = "AutoDock Vina,Smina,GNINA,AutoDock4"


def resolve_manifest_pdb(entry: dict[str, Any], cache_dir: Path, *, allow_fetch: bool = True) -> Path:
    """Resolve a manifest entry's receptor PDB path from local path, cache, or RCSB PDB."""
    for key in ("local_path", "pdb"):
        raw = entry.get(key)
        if not raw:
            continue
        p = Path(str(raw))
        if p.is_file():
            return p.resolve()
        rel = _REPO_ROOT / p
        if rel.is_file():
            return rel.resolve()
    pdb_id = str(entry.get("pdb_id") or "").strip().upper()
    if pdb_id:
        cached = cache_dir / f"{pdb_id}.pdb"
        if cached.is_file():
            return cached.resolve()
        if allow_fetch:
            return fetch_pdb_from_rcsb(pdb_id, cache_dir).resolve()
    raise FileNotFoundError(f"Could not resolve PDB for manifest entry: {entry}")


def resolve_manifest_het_selection(info: StructureInfo, entry: dict[str, Any]) -> str:
    """Return a valid CHAIN:RESNAME:RESSEQ co-crystal selection for a manifest entry."""
    explicit = str(entry.get("het") or "").strip()
    if explicit and bool(info.coords_for_selection(explicit)):
        return explicit
    chains = [str(c).strip() for c in (entry.get("chains") or []) if str(c).strip()] or None
    lig_hets = info.classify_hetatms(chains)["ligands"]
    resname = str(entry.get("het_resname") or "").strip().upper()
    if resname:
        for h in lig_hets:
            if h.res_name.strip().upper() == resname:
                return h.selection
    if lig_hets:
        return lig_hets[0].selection
    raise ValueError(f"No valid co-crystal ligand found for entry {entry.get('pdb_id') or entry.get('pdb')}")


def filter_available_engines(requested: list[str], tools: ToolRegistry) -> tuple[list[DockingProgram], list[str]]:
    """Filter requested engine names to those installed locally."""
    available: list[DockingProgram] = []
    skipped: list[str] = []
    for raw in requested:
        try:
            prog = DockingProgram(raw)
        except ValueError:
            skipped.append(raw)
            continue
        if prog == DockingProgram.VINA:
            ok = tools.find_executable("vina") is not None or has_python_vina()
        elif prog == DockingProgram.SMINA:
            ok = tools.find_executable("smina") is not None
        elif prog == DockingProgram.GNINA:
            ok = tools.find_executable("gnina") is not None
        elif prog in {DockingProgram.AD4, DockingProgram.AD4ZN}:
            ok = (
                tools.find_executable("autodock4") is not None
                and tools.find_executable("autogrid4") is not None
            )
        else:
            ok = False
        if ok:
            available.append(prog)
        else:
            skipped.append(raw)
    return available, skipped


def _pose_file(pose: PoseResult) -> Path | None:
    if pose.sdf_path is not None and Path(pose.sdf_path).is_file():
        return Path(pose.sdf_path)
    if pose.pdb_path is not None and Path(pose.pdb_path).is_file():
        return Path(pose.pdb_path)
    return None


def select_consensus_ecr_pose(
    engine_top_poses: dict[str, PoseResult],
    *,
    rmsd_cutoff: float = 2.0,
    ecr_sigma: float = 0.05,
) -> tuple[str, PoseResult, dict[str, float]] | None:
    """Select the Consensus ECR top pose by cross-engine cluster support and pose agreement."""
    usable = [(eng, p, _pose_file(p)) for eng, p in engine_top_poses.items()]
    if len(usable) < 2:
        return None
    n_eng = len(usable)
    sigma = float(ecr_sigma) if ecr_sigma >= 1.0 else max(2.0, float(ecr_sigma) * n_eng)

    pairwise: dict[str, float] = {}
    support_scores: dict[str, float] = {}
    partner_rmsds: dict[str, list[float]] = {e: [] for e, _p, _f in usable}
    for i, (e1, _p1, f1) in enumerate(usable):
        # Rank-1 self term plus agreement bonus for each partner engine within rmsd_cutoff
        score = (1.0 / sigma) * math.exp(-1.0 / sigma)
        for j, (e2, _p2, f2) in enumerate(usable):
            if i == j or f1 is None or f2 is None:
                continue
            key = f"{e1} vs {e2}" if i < j else f"{e2} vs {e1}"
            if key not in pairwise:
                try:
                    pairwise[key] = round(compute_heavy_atom_rmsd(f1, f2), 3)
                except Exception:  # noqa: BLE001
                    continue
            if key in pairwise and pairwise[key] <= rmsd_cutoff:
                score += (1.0 / sigma) * math.exp(-1.0 / sigma)
                partner_rmsds[e1].append(pairwise[key])
        support_scores[e1] = score

    def _medoid_key(ep: tuple[str, PoseResult]) -> tuple[float, int, float, int]:
        e_name, pose = ep
        aud = pose.audit if isinstance(pose.audit, dict) else {}
        not_qc_failed = 0 if str(aud.get("status") or "") == "QC Failed" else 1
        pr = partner_rmsds.get(e_name) or []
        mean_cluster_rmsd = (sum(pr) / len(pr)) if pr else float("inf")
        # Deterministic engine tie-break avoids mixing Vina / Vinardo / AD4 energy scales
        eng_priority = {"GNINA": 3, "Smina": 2, "AutoDock Vina": 1, "AutoDock4": 1, "AutoDockZn": 1}.get(e_name, 0)
        return (support_scores[e_name], not_qc_failed, -mean_cluster_rmsd, eng_priority)

    winner_eng, winner_pose = max(
        ((e, p) for e, p, _f in usable),
        key=_medoid_key,
    )
    return winner_eng, winner_pose, pairwise


def _extract_pb_status(audit_dict: dict[str, Any] | None) -> str:
    if not isinstance(audit_dict, dict):
        return "skipped"
    pb = audit_dict.get("physical_plausibility") or audit_dict.get("posebusters") or {}
    st = str(pb.get("status") or "").strip().lower()
    if st in {"pass", "passed", "ok"}:
        return "passed"
    if st in {"fail", "failed", "error"}:
        return "failed"
    return "skipped"


def _agreement_category(cross_rmsd: float, rmsd_a: float | None, rmsd_b: float | None, cutoff: float) -> str:
    agreed = cross_rmsd <= cutoff
    a_ok = rmsd_a is not None and rmsd_a <= cutoff
    b_ok = rmsd_b is not None and rmsd_b <= cutoff
    if agreed:
        return "agreed_accurate" if (a_ok and b_ok) else "agreed_wrong"
    if a_ok or b_ok:
        return "disagreed_one_accurate"
    return "disagreed_both_wrong"


def _summarize_titration(titration_log: dict[str, Any]) -> str:
    backend = str(titration_log.get("backend") or "unknown")
    if backend != "PDB2PQR + PROPKA":
        return backend
    sc = titration_log.get("summary_counts") or {}
    pi_s = f", pI={titration_log['folded_pi']:.2f}" if titration_log.get("folded_pi") is not None else ""
    return (
        f"PROPKA pH {float(titration_log.get('ph', 7.4)):.1f}{pi_s} "
        f"(HID={sc.get('HID', 0)}, HIE={sc.get('HIE', 0)}, HIP={sc.get('HIP', 0)}, "
        f"ASH={sc.get('ASH', 0)}, GLH={sc.get('GLH', 0)}, borderline={int(titration_log.get('borderline_count') or 0)})"
    )


def run_benchmark_entry(
    pdb_path: Path,
    het_selection: str,
    engines: list[DockingProgram],
    out_root: Path,
    *,
    pdb_id: str = "",
    benchmark_set: str = "",
    chains: list[str] | None = None,
    exhaustiveness: int = 8,
    seed: int = 42,
    gnina_no_gpu: bool = False,
    gnina_cnn_model: str = "default",
    ad4_runs: int | None = None,
    rmsd_cutoff: float = 2.0,
    run_cache_bench: bool = True,
    tools: ToolRegistry | None = None,
    work_root: Path | None = None,
    cpu_per_engine: int | None = None,
    adaptive_exhaustiveness: bool = False,
    pooled_cnn_rerank: bool = False,
    refine_poses: bool = False,
    refine_max_disp: float = 0.20,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None, str]:
    """Run one complex across all requested engines, Consensus ECR, and optional warm-cache pass."""
    cfg = CarbonDockConfig()
    if cpu_per_engine is not None:
        eff_cpu = max(1, int(cpu_per_engine))
        cfg.vina.cpu = eff_cpu
        cfg.smina.cpu = eff_cpu
        cfg.gnina.cpu = eff_cpu
        cfg.ad4.cpu = eff_cpu
    cfg.vina.exhaustiveness = exhaustiveness
    cfg.vina.seed = seed
    cfg.smina.exhaustiveness = exhaustiveness
    cfg.smina.seed = seed
    cfg.gnina.exhaustiveness = exhaustiveness
    cfg.gnina.seed = seed
    cfg.gnina.no_gpu = gnina_no_gpu
    cfg.gnina.cnn_model = gnina_cnn_model
    cfg.ad4.seed = seed
    if ad4_runs is not None:
        cfg.ad4.ga_run = int(ad4_runs)
    cfg.consensus.pose_rmsd_cutoff = rmsd_cutoff
    reg = tools or ToolRegistry.from_config(cfg)

    label_id = pdb_id or pdb_path.stem.upper()
    proj = Project(
        name=f"bench_{label_id}_{het_selection.replace(':', '_')}",
        location=(work_root or out_root) / "runs",
        program=engines[0],
        selected_engines=list(engines),
        ph=7.4,
    )
    create_project_dirs(proj, rename_existing=True)

    info = StructureInfo.from_cache(pdb_path)
    ref_pdb = proj.receptors_dir / f"{label_id}_{het_selection.replace(':', '_')}_ref.pdb"
    info.extract_het_ligand(het_selection, ref_pdb)
    proj.reference_ligand = ref_pdb
    proj.reference_ligand_selection = het_selection
    proj.target = Receptor(name=label_id, source_path=pdb_path, selected_chains=list(chains or []))

    for lig in ingest_ligands([ref_pdb], proj.ligands_dir):
        proj.add_ligand(lig)
    if not proj.ligands:
        raise RuntimeError(f"Failed to ingest extracted reference ligand from {pdb_path} ({het_selection})")

    prepare_project(proj, cfg, tools=reg, ph=7.4, forcefield=cfg.pdb2pqr.forcefield)
    box_map, _box_lbl = resolve_project_box(
        proj,
        cfg,
        base_box=DockingBox(mode=BoxMode.HETERO, selection=het_selection),
        box_strategy="largest_ligand",
        tools=reg,
    )
    titration_summary = _summarize_titration(proj.target.titration_log)

    # Cold pass (populates SHA-256 cache inside .cdock)
    t_cold = time.monotonic()
    cold_res = run_docking_pipeline(
        proj,
        cfg,
        list(engines),
        tools=reg,
        target_boxes=box_map,
        max_workers=1,
        use_cache=True,
        consensus_method="ecr",
        pose_rmsd_cutoff=rmsd_cutoff,
        run_plip=False,
        run_pose_audit=True,
        adaptive_exhaustiveness=adaptive_exhaustiveness,
        refine_poses=False,
        save=False,
        record_tools=False,
    )
    cold_dock_s = round(time.monotonic() - t_cold, 3)

    lig = proj.ligands[0]
    rows: list[dict[str, Any]] = []
    engine_top_poses: dict[str, PoseResult] = {}
    rec_audit_pdb = proj.target.prepared_pdb or proj.target.source_path
    per_eng_time = round(cold_dock_s / max(1, len(engines)), 2)
    eng_times: dict[str, float] = dict(getattr(cold_res, "engine_runtimes_s", None) or {})

    for eng in engines:
        eng_name = eng.value
        eng_runtime_s = round(float(eng_times.get(eng_name, per_eng_time)), 2)
        poses = list(lig.engine_poses.get(eng_name) or [])
        if not poses and len(engines) == 1:
            poses = list(lig.target_poses)
        if not poses:
            rows.append(
                {
                    "pdb_id": label_id,
                    "benchmark_set": benchmark_set,
                    "het": het_selection,
                    "engine": eng_name,
                    "status": "failed",
                    "rmsd_top1": None,
                    "rmsd_best": None,
                    "redock_pass": False,
                    "audit_status": "QC Failed",
                    "posebusters_status": "skipped",
                    "bond_order_preserved": False,
                    "strain_kcal": None,
                    "runtime_s": eng_runtime_s,
                }
            )
            continue
        top = poses[0]
        engine_top_poses[eng_name] = top
        valid_rmsds = [float(p.ref_rmsd) for p in poses if p.ref_rmsd is not None]
        aud_dict = top.audit if isinstance(top.audit, dict) else {}
        if not aud_dict:
            aud_res = audit_pose(
                top,
                ligand=lig,
                receptor_pdb=rec_audit_pdb,
                box=box_map.get(lig.id, proj.target_box),
                pose_rmsd_cutoff=rmsd_cutoff,
            )
            aud_dict = aud_res.to_dict()
            top.audit = aud_dict
        rows.append(
            {
                "pdb_id": label_id,
                "benchmark_set": benchmark_set,
                "het": het_selection,
                "engine": eng_name,
                "status": "ok",
                "rmsd_top1": round(float(top.ref_rmsd), 3) if top.ref_rmsd is not None else None,
                "rmsd_best": round(min(valid_rmsds), 3) if valid_rmsds else None,
                "redock_pass": bool(top.ref_rmsd is not None and top.ref_rmsd <= rmsd_cutoff),
                "audit_status": str(aud_dict.get("status") or "unknown"),
                "posebusters_status": _extract_pb_status(aud_dict),
                "bond_order_preserved": bool(top.bond_order_preserved),
                "strain_kcal": (aud_dict.get("conformational_strain") or {}).get("strain_kcal"),
                "runtime_s": eng_runtime_s,
            }
        )

    # Cross-engine Agreement vs. Accuracy pairs + Consensus ECR row
    agreement_rows: list[dict[str, Any]] = []
    if len(engine_top_poses) >= 2:
        cons = select_consensus_ecr_pose(engine_top_poses, rmsd_cutoff=rmsd_cutoff, ecr_sigma=cfg.consensus.ecr_sigma)
        if cons is not None:
            _win_eng, win_pose, pairwise = cons
            for pair_key, cross_r in pairwise.items():
                ea, eb = pair_key.split(" vs ", 1)
                ra = engine_top_poses[ea].ref_rmsd if ea in engine_top_poses else None
                rb = engine_top_poses[eb].ref_rmsd if eb in engine_top_poses else None
                agreement_rows.append(
                    {
                        "pdb_id": label_id,
                        "engine_a": ea,
                        "engine_b": eb,
                        "cross_rmsd": cross_r,
                        "high_pose_agreement": cross_r <= rmsd_cutoff,
                        "rmsd_a": round(float(ra), 3) if ra is not None else None,
                        "rmsd_b": round(float(rb), 3) if rb is not None else None,
                        "category": _agreement_category(cross_r, ra, rb, rmsd_cutoff),
                    }
                )
            all_valid = [float(p.ref_rmsd) for ep in lig.engine_poses.values() for p in ep if p.ref_rmsd is not None]
            w_aud = win_pose.audit if isinstance(win_pose.audit, dict) else {}
            rows.append(
                {
                    "pdb_id": label_id,
                    "benchmark_set": benchmark_set,
                    "het": het_selection,
                    "engine": "Consensus ECR",
                    "status": "ok",
                    "rmsd_top1": round(float(win_pose.ref_rmsd), 3) if win_pose.ref_rmsd is not None else None,
                    "rmsd_best": round(min(all_valid), 3) if all_valid else None,
                    "redock_pass": bool(win_pose.ref_rmsd is not None and win_pose.ref_rmsd <= rmsd_cutoff),
                    "audit_status": str(w_aud.get("status") or "unknown"),
                    "posebusters_status": _extract_pb_status(w_aud),
                    "bond_order_preserved": bool(win_pose.bond_order_preserved),
                    "strain_kcal": (w_aud.get("conformational_strain") or {}).get("strain_kcal"),
                    "runtime_s": cold_dock_s,
                }
            )

    # Optional Tier-Higher row: pooled GNINA CNN + strain-gated rerank + in-pocket MMFF94s refinement
    if (pooled_cnn_rerank or refine_poses) and any(lig.engine_poses.values()):
        t_tier = time.monotonic()
        chosen_pose: PoseResult | None = None
        if pooled_cnn_rerank:
            cands = rerank_pooled_engine_poses(
                lig,
                proj.target.prepared_pdbqt,
                rec_audit_pdb,
                tools=reg,
                gnina_cnn_model=gnina_cnn_model,
                gnina_no_gpu=gnina_no_gpu,
                strain_gate_kcal=cfg.consensus.strain_gate_kcal,
                rmsd_cutoff=rmsd_cutoff,
                cpu=cfg.gnina.cpu,
            )
            if cands:
                chosen_pose = cands[0].pose
        if chosen_pose is None and engine_top_poses:
            chosen_pose = next(iter(engine_top_poses.values()))

        if chosen_pose is not None:
            th_pose = PoseResult(
                pose_id=chosen_pose.pose_id,
                affinity_kcal=chosen_pose.affinity_kcal,
                pdb_path=chosen_pose.pdb_path,
                sdf_path=chosen_pose.sdf_path,
                bond_order_preserved=chosen_pose.bond_order_preserved,
                ref_rmsd=chosen_pose.ref_rmsd,
                cnn_score=chosen_pose.cnn_score,
                cnn_affinity=chosen_pose.cnn_affinity,
                engine="Tier-Higher (CNN+Refine)",
            )
            if refine_poses and th_pose.sdf_path is not None and Path(th_pose.sdf_path).is_file():
                src_sdf = Path(th_pose.sdf_path)
                th_dir = proj.ligand_results_dir(lig.id) / "_tier_higher"
                th_dir.mkdir(parents=True, exist_ok=True)
                ref_sdf = th_dir / f"{src_sdf.stem}_tier_refined.sdf"
                ref_pdb = th_dir / f"{src_sdf.stem}_tier_refined.pdb"
                r_res = refine_pose_in_pocket(
                    src_sdf,
                    rec_audit_pdb,
                    ref_sdf,
                    out_pdb=ref_pdb,
                    max_heavy_disp=refine_max_disp,
                )
                if r_res.ok and r_res.sdf_path is not None:
                    th_pose.sdf_path = r_res.sdf_path
                    if r_res.pdb_path is not None:
                        th_pose.pdb_path = r_res.pdb_path
                    if proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
                        annotate_poses_with_ref_rmsd([th_pose], Path(proj.reference_ligand))

            th_aud = audit_pose(
                th_pose,
                ligand=lig,
                receptor_pdb=rec_audit_pdb,
                box=box_map.get(lig.id, proj.target_box),
                pose_rmsd_cutoff=rmsd_cutoff,
            ).to_dict()
            tier_extra_s = round(time.monotonic() - t_tier, 2)
            all_valid = [float(p.ref_rmsd) for ep in lig.engine_poses.values() for p in ep if p.ref_rmsd is not None]
            rows.append(
                {
                    "pdb_id": label_id,
                    "benchmark_set": benchmark_set,
                    "het": het_selection,
                    "engine": "Tier-Higher (CNN+Refine)",
                    "status": "ok",
                    "rmsd_top1": round(float(th_pose.ref_rmsd), 3) if th_pose.ref_rmsd is not None else None,
                    "rmsd_best": round(min(all_valid), 3) if all_valid else None,
                    "redock_pass": bool(th_pose.ref_rmsd is not None and th_pose.ref_rmsd <= rmsd_cutoff),
                    "audit_status": str(th_aud.get("status") or "unknown"),
                    "posebusters_status": _extract_pb_status(th_aud),
                    "bond_order_preserved": bool(th_pose.bond_order_preserved),
                    "strain_kcal": (th_aud.get("conformational_strain") or {}).get("strain_kcal"),
                    "runtime_s": round(cold_dock_s + tier_extra_s, 2),
                }
            )

    # Warm pass (SHA-256 cache speedup measurement)
    cache_row: dict[str, Any] | None = None
    if run_cache_bench:
        t_warm = time.monotonic()
        warm_res = run_docking_pipeline(
            proj,
            cfg,
            list(engines),
            tools=reg,
            candidates=list(proj.ligands),
            target_boxes=box_map,
            max_workers=1,
            use_cache=True,
            consensus_method="ecr",
            pose_rmsd_cutoff=rmsd_cutoff,
            run_plip=False,
            run_pose_audit=False,
            adaptive_exhaustiveness=adaptive_exhaustiveness,
            save=False,
            record_tools=False,
        )
        warm_dock_s = round(time.monotonic() - t_warm, 3)
        cache_row = {
            "pdb_id": label_id,
            "cold_dock_s": cold_dock_s,
            "warm_dock_s": warm_dock_s,
            "warm_cache_hits": warm_res.cache_hits,
            "total_engine_jobs": len(engines),
            "hit_rate_pct": round(100.0 * warm_res.cache_hits / max(1, len(engines)), 1),
            "speedup_x": round(cold_dock_s / max(warm_dock_s, 1e-4), 1),
        }

    return rows, agreement_rows, cache_row, titration_summary


def _run_entry_worker(task: dict[str, Any]) -> dict[str, Any]:
    """Top-level picklable worker executing one benchmark complex."""
    try:
        r_list, a_list, c_row, t_sum = run_benchmark_entry(
            Path(task["pdb_path"]),
            str(task["het_sel"]),
            [DockingProgram(e) for e in task["use_engines"]],
            Path(task["out_root"]),
            pdb_id=str(task["pdb_id"]),
            benchmark_set=str(task["benchmark_set"]),
            chains=task["chains"],
            exhaustiveness=int(task["exhaustiveness"]),
            seed=int(task["seed"]),
            gnina_no_gpu=bool(task["gnina_no_gpu"]),
            gnina_cnn_model=str(task["gnina_cnn_model"]),
            ad4_runs=task["ad4_runs"],
            rmsd_cutoff=float(task["rmsd_cutoff"]),
            run_cache_bench=bool(task["run_cache_bench"]),
            tools=ToolRegistry(),
            work_root=Path(task["work_root"]),
            cpu_per_engine=task["cpu_per_engine"],
            adaptive_exhaustiveness=bool(task["adaptive_exhaustiveness"]),
            pooled_cnn_rerank=bool(task["pooled_cnn_rerank"]),
            refine_poses=bool(task["refine_poses"]),
            refine_max_disp=float(task["refine_max_disp"]),
        )
        return {
            "idx": int(task["idx"]),
            "pdb_id": str(task["pdb_id"]),
            "ok": True,
            "rows": r_list,
            "agreement": a_list,
            "cache": c_row,
            "titration": t_sum,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "idx": int(task["idx"]),
            "pdb_id": str(task["pdb_id"]),
            "ok": False,
            "error": str(exc),
        }


def run_entry(
    pdb_path: Path,
    het_selection: str,
    engines: list[str],
    out_root: Path,
    *,
    exhaustiveness: int = 8,
    seed: int = 42,
) -> dict[str, Any]:
    """Backward-compatible single-entry wrapper returning a compact summary dictionary."""
    progs = [DockingProgram(e) for e in engines]
    rows, _ag, _cs, _ts = run_benchmark_entry(
        pdb_path,
        het_selection,
        progs,
        out_root,
        exhaustiveness=exhaustiveness,
        seed=seed,
        run_cache_bench=False,
    )
    return rows[0] if rows else {"pdb_id": pdb_path.stem.upper(), "het": het_selection, "redock_pass": False}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CarbonDock Astex/PoseBusters multi-engine redocking & audit benchmark")
    ap.add_argument("--manifest", type=Path, help=f"JSON manifest (default: {DEFAULT_MANIFEST})")
    ap.add_argument("--pdb", type=Path, help="Single receptor PDB path")
    ap.add_argument("--het", type=str, help="Co-crystal selection for --pdb (e.g. A:BAX:1500)")
    ap.add_argument("--engines", default=DEFAULT_ENGINES, help="Comma-separated engine names")
    ap.add_argument("--out", type=Path, default=Path("benchmark_out"), help="Output directory")
    ap.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Scratch directory for PDB cache & docking runs (default: <out>/_work)",
    )
    ap.add_argument("--exhaustiveness", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--rmsd-cutoff", type=float, default=2.0)
    ap.add_argument("--gnina-no-gpu", action="store_true")
    ap.add_argument("--gnina-cnn-model", default="default")
    ap.add_argument("--ad4-runs", type=int, default=None, help="Override AD4 LGA runs (default: optimal 20)")
    ap.add_argument("--offline-only", action="store_true", help="Run only bundled offline_local manifest entries")
    ap.add_argument("--skip-cache-bench", action="store_true", help="Skip warm SHA-256 cache speedup pass")
    ap.add_argument("--max-entries", type=int, default=None, help="Limit number of manifest entries")
    ap.add_argument(
        "--parallel-entries",
        type=int,
        default=1,
        help="Complexes to run in parallel via ProcessPoolExecutor",
    )
    ap.add_argument(
        "--cpu-per-engine",
        type=int,
        default=None,
        help="Override CPU threads per multi-threaded engine",
    )
    ap.add_argument("--adaptive-exhaustiveness", action="store_true", help="Scale exhaustiveness for flexible ligands")
    ap.add_argument("--pooled-cnn-rerank", action="store_true", help="Pool poses across engines with GNINA CNN + strain gate")
    ap.add_argument("--refine-poses", action="store_true", help="In-pocket MMFF94s (ε=4r) refinement on Tier-Higher winner")
    ap.add_argument("--refine-max-disp", type=float, default=0.20, help="Max heavy-atom tether displacement (Å)")
    ap.add_argument(
        "--tier-higher",
        action="store_true",
        help="Enable --adaptive-exhaustiveness, --pooled-cnn-rerank, and --refine-poses",
    )
    args = ap.parse_args(argv)
    eff_adaptive = bool(args.adaptive_exhaustiveness or args.tier_higher)
    eff_pooled = bool(args.pooled_cnn_rerank or args.tier_higher)
    eff_refine = bool(args.refine_poses or args.tier_higher)

    tools = ToolRegistry()
    req_engines = [e.strip() for e in args.engines.split(",") if e.strip()]
    avail_engines, skipped_engines = filter_available_engines(req_engines, tools)
    if not avail_engines:
        print(f"Error: none of requested engines {req_engines} are installed locally.", file=sys.stderr)
        return 1

    entries: list[dict[str, Any]] = []
    manifest_label = "single_pdb"
    if args.pdb and args.het:
        entries = [{"pdb_id": args.pdb.stem.upper(), "pdb": str(args.pdb), "het": args.het, "benchmark_set": "Custom"}]
    else:
        manifest_path = args.manifest or DEFAULT_MANIFEST
        if not manifest_path.is_file():
            ap.error(f"Manifest not found: {manifest_path}")
        raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = list(raw_manifest["entries"]) if isinstance(raw_manifest, dict) else list(raw_manifest)
        manifest_label = str(manifest_path)
        if args.offline_only:
            entries = [e for e in entries if e.get("offline_local")]
        if args.max_entries is not None:
            entries = entries[: max(1, int(args.max_entries))]

    args.out.mkdir(parents=True, exist_ok=True)
    work_root = args.work_dir or (args.out / "_work")
    pdb_cache = work_root / "pdb_cache"
    pdb_cache.mkdir(parents=True, exist_ok=True)

    all_rows: list[dict[str, Any]] = []
    all_agreement: list[dict[str, Any]] = []
    all_cache: list[dict[str, Any]] = []
    titration_summaries: list[dict[str, str]] = []
    failed_entries: list[dict[str, str]] = []

    # Phase A: Resolve PDBs & co-crystal selections sequentially (avoids cache races)
    tasks: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        pdb_id = str(entry.get("pdb_id") or Path(str(entry.get("pdb", "entry"))).stem).upper()
        try:
            pdb_path = resolve_manifest_pdb(entry, pdb_cache, allow_fetch=not args.offline_only)
            info = StructureInfo.from_cache(pdb_path)
            het_sel = resolve_manifest_het_selection(info, entry)
        except Exception as exc:  # noqa: BLE001
            print(f"[SKIP] {pdb_id}: {exc}", file=sys.stderr, flush=True)
            failed_entries.append({"pdb_id": pdb_id, "error": str(exc)})
            continue

        use_engines = list(avail_engines)
        if entry.get("use_zn") and DockingProgram.AD4 in use_engines and DockingProgram.AD4ZN not in use_engines:
            use_engines = [DockingProgram.AD4ZN if e == DockingProgram.AD4 else e for e in use_engines]

        print(f"[READY] {pdb_id} ({het_sel}) — engines={[e.value for e in use_engines]}", flush=True)
        tasks.append(
            {
                "idx": idx,
                "pdb_id": pdb_id,
                "pdb_path": str(pdb_path),
                "het_sel": het_sel,
                "use_engines": [e.value for e in use_engines],
                "out_root": str(args.out),
                "work_root": str(work_root),
                "benchmark_set": str(entry.get("benchmark_set") or ""),
                "chains": entry.get("chains"),
                "exhaustiveness": args.exhaustiveness,
                "seed": args.seed,
                "gnina_no_gpu": args.gnina_no_gpu,
                "gnina_cnn_model": args.gnina_cnn_model,
                "ad4_runs": args.ad4_runs,
                "rmsd_cutoff": args.rmsd_cutoff,
                "run_cache_bench": not args.skip_cache_bench,
                "adaptive_exhaustiveness": eff_adaptive,
                "pooled_cnn_rerank": eff_pooled,
                "refine_poses": eff_refine,
                "refine_max_disp": args.refine_max_disp,
            }
        )

    # Phase B: Execute complexes sequentially or in parallel via ProcessPoolExecutor
    parallel = max(1, int(args.parallel_entries))
    eff_cpu = (
        args.cpu_per_engine
        if args.cpu_per_engine is not None
        else (max(1, (os.cpu_count() or 4) // parallel) if parallel > 1 else None)
    )
    for task in tasks:
        task["cpu_per_engine"] = eff_cpu

    results: list[dict[str, Any]] = []
    total_n = len(tasks)
    if parallel == 1:
        for task in tasks:
            print(f"[RUN] {task['pdb_id']} ({task['het_sel']}) — engines={task['use_engines']}", flush=True)
            res = _run_entry_worker(task)
            results.append(res)
            if res["ok"]:
                print(f"[DONE] {res['pdb_id']} ({sum(1 for r in results if r['ok'])}/{total_n})", flush=True)
            else:
                print(f"[ERROR] {res['pdb_id']}: {res['error']}", file=sys.stderr, flush=True)
    elif tasks:
        print(
            f"[POOL] Launching {total_n} complexes with parallel_entries={parallel}, cpu_per_engine={eff_cpu}",
            flush=True,
        )
        with ProcessPoolExecutor(max_workers=parallel) as pool:
            futures = {pool.submit(_run_entry_worker, task): task for task in tasks}
            done_n = 0
            for fut in as_completed(futures):
                task = futures[fut]
                done_n += 1
                try:
                    res = fut.result()
                except Exception as exc:  # noqa: BLE001
                    res = {"idx": task["idx"], "pdb_id": task["pdb_id"], "ok": False, "error": str(exc)}
                results.append(res)
                if res["ok"]:
                    print(f"[DONE] {res['pdb_id']} ({done_n}/{total_n})", flush=True)
                else:
                    print(f"[ERROR] {res['pdb_id']}: {res['error']} ({done_n}/{total_n})", file=sys.stderr, flush=True)

    for res in sorted(results, key=lambda r: int(r["idx"])):
        if res["ok"]:
            all_rows.extend(res["rows"])
            all_agreement.extend(res["agreement"])
            if res["cache"] is not None:
                all_cache.append(res["cache"])
            titration_summaries.append({"pdb_id": res["pdb_id"], "summary": res["titration"]})
        else:
            failed_entries.append({"pdb_id": res["pdb_id"], "error": res["error"]})

    metadata = {
        "manifest": manifest_label,
        "n_entries": len(titration_summaries),
        "engines": [e.value for e in avail_engines],
        "skipped_engines": skipped_engines,
        "failed_entries": failed_entries,
        "exhaustiveness": args.exhaustiveness,
        "seed": args.seed,
        "gnina_cnn_model": args.gnina_cnn_model,
        "gnina_no_gpu": bool(args.gnina_no_gpu),
        "ad4_runs": args.ad4_runs or CarbonDockConfig().ad4.ga_run,
        "parallel_entries": parallel,
        "tier_higher": bool(eff_adaptive or eff_pooled or eff_refine),
        "adaptive_exhaustiveness": eff_adaptive,
        "pooled_cnn_rerank": eff_pooled,
        "refine_poses": eff_refine,
        "refine_max_disp": float(args.refine_max_disp),
        "titration_summaries": titration_summaries,
    }
    artifacts = export_benchmark_artifacts(
        args.out,
        all_rows,
        all_agreement,
        all_cache,
        metadata=metadata,
        rmsd_cutoff=args.rmsd_cutoff,
    )
    print(f"Exported {len(artifacts)} benchmark artifacts to {args.out}:")
    for k, p in artifacts.items():
        print(f"  {k}: {p.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
