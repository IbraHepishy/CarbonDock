"""Unit tests for the curated Astex/PoseBusters benchmark manifest, Consensus ECR, and SVG/LaTeX exports."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import benchmark_report as br  # noqa: E402
import run_redock_benchmark as rrb  # noqa: E402
from carbondock.chemistry.structure import StructureInfo  # noqa: E402
from carbondock.core.models import DockingProgram, PoseResult  # noqa: E402


@pytest.mark.unit
def test_astex_posebusters_manifest_and_offline_resolution() -> None:
    manifest_path = BENCH_DIR / "manifests" / "astex_posebusters_subset.json"
    assert manifest_path.is_file()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = data["entries"]
    assert len(entries) == 15
    pdb_ids = {e["pdb_id"] for e in entries}
    assert {"4ASD", "4UWH", "1M17", "1HSG", "7L11", "7QPP"}.issubset(pdb_ids)

    offline = [e for e in entries if e.get("offline_local")]
    assert len(offline) >= 2
    for entry in offline:
        pdb_path = rrb.resolve_manifest_pdb(entry, BENCH_DIR / "_unused_cache", allow_fetch=False)
        assert pdb_path.is_file()
        info = StructureInfo.from_cache(pdb_path)
        sel = rrb.resolve_manifest_het_selection(info, entry)
        assert bool(info.coords_for_selection(sel))
        assert rrb.resolve_manifest_het_selection(info, {"het": sel}) == sel


@pytest.mark.unit
def test_benchmark_summary_calibration_and_svg_latex_exports(tmp_path: Path) -> None:
    rows = [
        {"pdb_id": "4ASD", "engine": "AutoDock Vina", "status": "ok", "rmsd_top1": 0.51, "rmsd_best": 0.51, "audit_status": "Review Required", "posebusters_status": "passed", "bond_order_preserved": True, "strain_kcal": 11.2, "runtime_s": 12.0},
        {"pdb_id": "4ASD", "engine": "Smina", "status": "ok", "rmsd_top1": 0.88, "rmsd_best": 0.72, "audit_status": "Evidence Consistent", "posebusters_status": "passed", "bond_order_preserved": True, "strain_kcal": 7.5, "runtime_s": 14.0},
        {"pdb_id": "4ASD", "engine": "Consensus ECR", "status": "ok", "rmsd_top1": 0.51, "rmsd_best": 0.51, "audit_status": "Review Required", "posebusters_status": "passed", "bond_order_preserved": True, "strain_kcal": 11.2, "runtime_s": 26.0},
        {"pdb_id": "BAD1", "engine": "AutoDock Vina", "status": "ok", "rmsd_top1": 4.20, "rmsd_best": 3.50, "audit_status": "QC Failed", "posebusters_status": "failed", "bond_order_preserved": True, "strain_kcal": 24.0, "runtime_s": 10.0},
        {"pdb_id": "BAD1", "engine": "Smina", "status": "ok", "rmsd_top1": 4.40, "rmsd_best": 3.90, "audit_status": "QC Failed", "posebusters_status": "failed", "bond_order_preserved": True, "strain_kcal": 25.0, "runtime_s": 11.0},
        {"pdb_id": "BAD1", "engine": "Consensus ECR", "status": "ok", "rmsd_top1": 4.20, "rmsd_best": 3.50, "audit_status": "QC Failed", "posebusters_status": "failed", "bond_order_preserved": True, "strain_kcal": 24.0, "runtime_s": 21.0},
    ]
    agreement_rows = [
        {"pdb_id": "4ASD", "engine_a": "AutoDock Vina", "engine_b": "Smina", "cross_rmsd": 0.65, "high_pose_agreement": True, "rmsd_a": 0.51, "rmsd_b": 0.88, "category": "agreed_accurate"},
        {"pdb_id": "BAD1", "engine_a": "AutoDock Vina", "engine_b": "Smina", "cross_rmsd": 0.90, "high_pose_agreement": True, "rmsd_a": 4.20, "rmsd_b": 4.40, "category": "agreed_wrong"},
    ]
    cache_rows = [
        {"pdb_id": "4ASD", "cold_dock_s": 26.0, "warm_dock_s": 0.2, "warm_cache_hits": 2, "total_engine_jobs": 2, "hit_rate_pct": 100.0, "speedup_x": 130.0},
    ]

    summary = br.summarize_benchmark_rows(rows, agreement_rows, cache_rows, rmsd_cutoff=2.0)
    vina = next(e for e in summary["summary_by_engine"] if e["engine"] == "AutoDock Vina")
    assert vina["top1_success_pct"] == 50.0
    assert vina["posebusters_pass_pct"] == 50.0
    assert summary["agreement_vs_accuracy"]["agreed_accurate"] == 1
    assert summary["agreement_vs_accuracy"]["agreed_wrong"] == 1
    assert summary["agreement_vs_accuracy"]["agreement_precision_pct"] == 50.0
    assert summary["cache_speedup"]["speedup_x"] == 130.0

    artifacts = br.export_benchmark_artifacts(
        tmp_path,
        rows,
        agreement_rows,
        cache_rows,
        metadata={"manifest": "test.json", "n_entries": 2, "engines": ["AutoDock Vina", "Smina"], "exhaustiveness": 8, "seed": 42, "titration_summaries": [{"pdb_id": "4ASD", "summary": "PROPKA pH 7.4"}]},
    )
    assert set(artifacts.keys()) == {"json", "csv", "markdown", "latex", "fig_success", "fig_rmsd", "fig_agreement"}
    for key in ("fig_success", "fig_rmsd", "fig_agreement"):
        svg_txt = artifacts[key].read_text(encoding="utf-8")
        assert "<svg" in svg_txt and "rgba(" not in svg_txt
        ET.fromstring(svg_txt)  # Must parse as valid XML
    md_txt = artifacts["markdown"].read_text(encoding="utf-8")
    assert "false consensus" in md_txt.lower() and "PROPKA pH 7.4" in md_txt
    tex_txt = artifacts["latex"].read_text(encoding="utf-8")
    assert r"\begin{table}" in tex_txt and "Consensus ECR" in tex_txt


@pytest.mark.unit
def test_select_consensus_ecr_pose_and_mocked_cache_speedup(tmp_path: Path) -> None:
    p1 = tmp_path / "p1.pdb"
    p2 = tmp_path / "p2.pdb"
    p3 = tmp_path / "p3.pdb"
    atom = "HETATM    1  C1  LIG Z   1      {x:6.3f}   0.000   0.000  1.00 20.00           C\nEND\n"
    p1.write_text(atom.format(x=0.0), encoding="utf-8")
    p2.write_text(atom.format(x=0.5), encoding="utf-8")
    p3.write_text(atom.format(x=9.0), encoding="utf-8")

    # Vina and Smina agree tightly; GNINA is an outlier -> scale-honest medoid tie-break picks Smina (never mixes score scales)
    top_map = {
        "AutoDock Vina": PoseResult(pose_id=1, affinity_kcal=-9.5, pdb_path=p1, ref_rmsd=0.8),
        "Smina": PoseResult(pose_id=1, affinity_kcal=-8.9, pdb_path=p2, ref_rmsd=1.1),
        "GNINA": PoseResult(pose_id=1, affinity_kcal=-10.2, pdb_path=p3, ref_rmsd=5.2),
    }
    res = rrb.select_consensus_ecr_pose(top_map, rmsd_cutoff=2.0)
    assert res is not None
    winner_eng, winner_pose, pairwise = res
    assert winner_eng == "Smina" and winner_pose.ref_rmsd == 1.1
    assert pairwise["AutoDock Vina vs Smina"] == pytest.approx(0.5, abs=1e-2)

    # Mocked run_benchmark_entry verifies cold + warm cache path
    rec = tmp_path / "tiny.pdb"
    rec.write_text(
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
        "HETATM    2  C1  LIG A  10       2.000   0.000   0.000  1.00 20.00           C\nEND\n",
        encoding="utf-8",
    )

    class _FakePipeRes:
        def __init__(self, hits: int, engine_runtimes_s: dict[str, float] | None = None) -> None:
            self.cache_hits = hits
            self.engine_runtimes_s = engine_runtimes_s or {}

    call_n = {"i": 0}

    def _fake_dock(proj, *_a, **_kw):
        call_n["i"] += 1
        lig = proj.ligands[0]
        if call_n["i"] == 1:
            lig.engine_poses = {
                "AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-8.5, pdb_path=p1, ref_rmsd=0.7, bond_order_preserved=True, audit={"status": "Evidence Consistent"})],
                "Smina": [PoseResult(pose_id=1, affinity_kcal=-8.1, pdb_path=p2, ref_rmsd=0.9, bond_order_preserved=True, audit={"status": "Evidence Consistent"})],
            }
            lig.target_poses = list(lig.engine_poses["AutoDock Vina"])
            return _FakePipeRes(hits=0, engine_runtimes_s={"AutoDock Vina": 1.25, "Smina": 2.75})
        return _FakePipeRes(hits=2)

    def _fake_prep(proj, *_a, **_kw):
        proj.target.prepared_pdb = rec
        proj.target.titration_log = {"backend": "PDB2PQR + PROPKA", "ph": 7.4, "summary_counts": {"HID": 1}, "borderline_count": 0}

    with patch.object(rrb, "prepare_project", side_effect=_fake_prep), \
         patch.object(rrb, "resolve_project_box", return_value=({}, "A:LIG:10")), \
         patch.object(rrb, "run_docking_pipeline", side_effect=_fake_dock):
        rows, ag_rows, c_row, t_sum = rrb.run_benchmark_entry(
            rec, "A:LIG:10", [DockingProgram.VINA, DockingProgram.SMINA], tmp_path, run_cache_bench=True
        )
    assert {r["engine"] for r in rows} == {"AutoDock Vina", "Smina", "Consensus ECR"}
    assert next(r for r in rows if r["engine"] == "AutoDock Vina")["runtime_s"] == 1.25
    assert next(r for r in rows if r["engine"] == "Smina")["runtime_s"] == 2.75
    assert len(ag_rows) == 1 and ag_rows[0]["category"] == "agreed_accurate"
    assert c_row is not None and c_row["warm_cache_hits"] == 2 and c_row["hit_rate_pct"] == 100.0
    assert "PROPKA pH 7.4" in t_sum
    assert rrb._extract_pb_status({"physical_plausibility": {"status": "pass"}}) == "passed"
    assert rrb._extract_pb_status({"physical_plausibility": {"status": "fail"}}) == "failed"
