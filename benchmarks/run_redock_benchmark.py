"""Gate 1.5 Benchmark Harness: Redocking, Multi-Engine Consensus & 5-Layer Pose Audit.

Usage:
    python benchmarks/run_redock_benchmark.py --manifest entries.json --out benchmark_out/
    python benchmarks/run_redock_benchmark.py --pdb 1M17.pdb --het A:AQ4:1010 --engines vina --out out/
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import time
from typing import Any

from carbondock.chemistry.ligand_prep import ingest_ligands
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import BoxMode, DockingBox, DockingProgram, Project, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.pipeline import prepare_project, resolve_project_box, run_docking_pipeline
from carbondock.core.project_io import create_project_dirs


def run_entry(
    pdb_path: Path,
    het_selection: str,
    engines: list[str],
    out_root: Path,
    *,
    exhaustiveness: int = 8,
    seed: int = 42,
) -> dict[str, Any]:
    t0 = time.monotonic()
    cfg = CarbonDockConfig()
    cfg.vina.exhaustiveness = exhaustiveness
    cfg.vina.seed = seed
    cfg.smina.exhaustiveness = exhaustiveness
    cfg.smina.seed = seed
    cfg.gnina.exhaustiveness = exhaustiveness
    cfg.gnina.seed = seed
    cfg.ad4.seed = seed
    tools = ToolRegistry.from_config(cfg)

    eng_programs = [DockingProgram(e) for e in engines]
    proj_name = f"bench_{pdb_path.stem}_{het_selection.replace(':', '_')}"
    proj = Project(
        name=proj_name,
        location=out_root,
        program=eng_programs[0],
        selected_engines=eng_programs,
        ph=7.4,
    )
    create_project_dirs(proj, rename_existing=True)

    info = StructureInfo.from_cache(pdb_path)
    ref_pdb = proj.receptors_dir / f"{pdb_path.stem}_{het_selection.replace(':', '_')}.pdb"
    info.extract_het_ligand(het_selection, ref_pdb)
    proj.reference_ligand = ref_pdb
    proj.reference_ligand_selection = het_selection

    rec = Receptor(name=pdb_path.stem, source_path=pdb_path)
    proj.target = rec

    ligs = ingest_ligands([ref_pdb], proj.ligands_dir)
    for lig in ligs:
        proj.add_ligand(lig)

    prepare_project(proj, cfg, tools=tools, ph=7.4, forcefield=cfg.pdb2pqr.forcefield)
    box_map, _box_lbl = resolve_project_box(
        proj,
        cfg,
        base_box=DockingBox(mode=BoxMode.HETERO, selection=het_selection),
        box_strategy="largest_ligand",
        tools=tools,
    )

    pipe_res = run_docking_pipeline(
        proj,
        cfg,
        eng_programs,
        tools=tools,
        target_boxes=box_map,
        max_workers=1,
        use_cache=False,
        consensus_method="ecr",
        pose_rmsd_cutoff=2.0,
        run_plip=False,
        run_pose_audit=True,
        save=False,
        record_tools=False,
    )
    top = ligs[0].best_target_pose
    all_poses = (*ligs[0].target_poses, *(p for ep in ligs[0].engine_poses.values() for p in ep))
    valid_rmsds = [p.ref_rmsd for p in all_poses if p.ref_rmsd is not None]
    aud = pipe_res.audits.get(ligs[0].id)

    return {
        "pdb": pdb_path.name,
        "het": het_selection,
        "engines": ",".join(engines),
        "rmsd_top1": round(top.ref_rmsd, 3) if (top and top.ref_rmsd is not None) else None,
        "rmsd_best": round(min(valid_rmsds), 3) if valid_rmsds else None,
        "redock_pass": bool(top and top.ref_rmsd is not None and top.ref_rmsd <= 2.0),
        "audit_status": aud.status if aud else "unknown",
        "strain_kcal": aud.conformational_strain.get("strain_kcal") if aud else None,
        "runtime_s": round(time.monotonic() - t0, 2),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CarbonDock Gate 1.5 redocking & pose-audit benchmark")
    ap.add_argument("--manifest", type=Path, help="JSON list of {pdb, het} benchmark entries")
    ap.add_argument("--pdb", type=Path, help="Single receptor PDB path")
    ap.add_argument("--het", type=str, help="Co-crystal selection (e.g. A:AQ4:1010)")
    ap.add_argument("--engines", default="AutoDock Vina", help="Comma-separated engine values")
    ap.add_argument("--out", type=Path, default=Path("benchmark_out"), help="Output directory")
    ap.add_argument("--exhaustiveness", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args(argv)

    entries: list[dict[str, str]] = []
    if args.manifest and args.manifest.is_file():
        entries = json.loads(args.manifest.read_text(encoding="utf-8"))
    elif args.pdb and args.het:
        entries = [{"pdb": str(args.pdb), "het": args.het}]
    else:
        ap.error("Provide either --manifest or both --pdb and --het.")

    args.out.mkdir(parents=True, exist_ok=True)
    eng_list = [e.strip() for e in args.engines.split(",") if e.strip()]
    rows = [
        run_entry(
            Path(e["pdb"]),
            e["het"],
            eng_list,
            args.out,
            exhaustiveness=args.exhaustiveness,
            seed=args.seed,
        )
        for e in entries
    ]
    (args.out / "benchmark_summary.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    if rows:
        with open(args.out / "benchmark_summary.csv", "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    print(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
