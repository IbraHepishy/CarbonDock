"""Tests for multi-engine consensus docking, pose agreement RMSD, efficiency indices, and manifest IO."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from carbondock.analysis.consensus import (
    compute_consensus_ranking,
    compute_cross_engine_pose_rmsd,
    compute_efficiency_indices,
)
from carbondock.analysis.plip_export import export_series_csv, series_export_prefix
from carbondock.analysis.pymol_bridge import generate_box_preview_pml, generate_consensus_pymol_script
from carbondock.core.citations import collect_used_citations
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import load_project, save_project


def _write_mini_pdb(path: Path, shift_x: float = 0.0) -> Path:
    lines = [
        f"HETATM    1  C1  LIG Z   1    {0.0 + shift_x:8.3f}{0.0:8.3f}{0.0:8.3f}  1.00  0.00           C\n",
        f"HETATM    2  O1  LIG Z   1    {1.4 + shift_x:8.3f}{0.0:8.3f}{0.0:8.3f}  1.00  0.00           O\n",
        f"HETATM    3  N1  LIG Z   1    {0.0 + shift_x:8.3f}{1.4:8.3f}{0.0:8.3f}  1.00  0.00           N\n",
        "END\n",
    ]
    path.write_text("".join(lines), encoding="utf-8")
    return path


class TestConsensus(unittest.TestCase):
    def test_efficiency_indices(self) -> None:
        desc = LigandDescriptors(heavy_atoms=25, mw=350.0, logp=2.5, tpsa=75.0)
        eff = compute_efficiency_indices(-9.5, desc)
        self.assertIsNotNone(eff["pki"])
        self.assertGreater(eff["pki"], 6.0)
        self.assertAlmostEqual(eff["le"], 9.5 / 25.0, places=3)
        self.assertAlmostEqual(eff["lle"], round(eff["pki"] - 2.5, 3), places=3)
        self.assertAlmostEqual(eff["bei"], round(eff["pki"] / 0.35, 3), places=2)
        self.assertAlmostEqual(eff["sei"], round(eff["pki"] / 0.75, 3), places=2)

    def test_ecr_mean_rank_zscore_and_pose_rmsd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_close_a = _write_mini_pdb(root / "a_vina.pdb", shift_x=0.0)
            p_close_b = _write_mini_pdb(root / "a_smina.pdb", shift_x=0.8)  # RMSD = 0.8 A (<= 2.0 A High Conf)
            p_far_a = _write_mini_pdb(root / "b_vina.pdb", shift_x=0.0)
            p_far_b = _write_mini_pdb(root / "b_smina.pdb", shift_x=3.5)    # RMSD = 3.5 A (> 2.0 A)

            lig_a = LigandItem(
                id="lig_0001",
                name="HitA",
                source_path=p_close_a,
                format="pdb",
                status=LigandStatus.COMPLETED,
                descriptors=LigandDescriptors(heavy_atoms=20, mw=300.0, logp=2.0, tpsa=60.0),
                target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.2, pdb_path=p_close_a, engine="AutoDock Vina")],
                engine_poses={
                    "AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-9.2, pdb_path=p_close_a, engine="AutoDock Vina")],
                    "Smina": [PoseResult(pose_id=1, affinity_kcal=-8.8, pdb_path=p_close_b, engine="Smina")],
                },
            )
            lig_b = LigandItem(
                id="lig_0002",
                name="HitB",
                source_path=p_far_a,
                format="pdb",
                status=LigandStatus.COMPLETED,
                descriptors=LigandDescriptors(heavy_atoms=22, mw=320.0, logp=3.0, tpsa=55.0),
                target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.0, pdb_path=p_far_a, engine="AutoDock Vina")],
                engine_poses={
                    "AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-8.0, pdb_path=p_far_a, engine="AutoDock Vina")],
                    "Smina": [PoseResult(pose_id=1, affinity_kcal=-9.5, pdb_path=p_far_b, engine="Smina")],
                },
            )
            lig_c = LigandItem(
                id="lig_0003",
                name="WeakC",
                source_path=p_far_a,
                format="pdb",
                status=LigandStatus.COMPLETED,
                descriptors=LigandDescriptors(heavy_atoms=18, mw=250.0, logp=1.5, tpsa=40.0),
                target_poses=[PoseResult(pose_id=1, affinity_kcal=-5.0, pdb_path=p_far_a, engine="AutoDock Vina")],
                engine_poses={
                    "AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-5.0, pdb_path=p_far_a, engine="AutoDock Vina")],
                },
            )
            lig_fail = LigandItem(
                id="lig_0004",
                name="FailedD",
                source_path=p_far_a,
                format="pdb",
                status=LigandStatus.FAILED,
            )

            engines = [DockingProgram.VINA, DockingProgram.SMINA]
            mean_rmsd, pairwise = compute_cross_engine_pose_rmsd(lig_a, engines)
            self.assertAlmostEqual(mean_rmsd, 0.8, places=2)
            self.assertIn("AutoDock Vina vs Smina", pairwise)

            ecr_res = compute_consensus_ranking([lig_a, lig_b, lig_c, lig_fail], engines, method="ecr", pose_rmsd_cutoff=2.0)
            self.assertEqual(ecr_res[-1].ligand_id, "lig_0004")
            by_id = {r.ligand_id: r for r in ecr_res}
            self.assertTrue(by_id["lig_0001"].high_confidence)
            self.assertFalse(by_id["lig_0002"].high_confidence)
            self.assertEqual(by_id["lig_0003"].engines_completed, 1)
            self.assertIsNotNone(by_id["lig_0001"].le)
            self.assertIsNotNone(by_id["lig_0001"].lle)

            # Live re-ranking without recomputing pose RMSD
            mr_res = compute_consensus_ranking([lig_a, lig_b, lig_c, lig_fail], engines, method="mean_rank", compute_pose_rmsd=False)
            self.assertEqual(mr_res[0].method, "mean_rank")
            self.assertEqual(mr_res[-1].ligand_id, "lig_0004")
            self.assertAlmostEqual(mr_res[0].pose_agreement_rmsd, 0.8, places=2)

            zs_res = compute_consensus_ranking([lig_a, lig_b, lig_c, lig_fail], engines, method="zscore", compute_pose_rmsd=False)
            self.assertEqual(zs_res[0].method, "zscore")
            self.assertEqual(zs_res[-1].ligand_id, "lig_0004")

    def test_consensus_manifest_roundtrip_and_v1_backward_compat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="ConsensusProj",
                location=root,
                selected_engines=[DockingProgram.VINA, DockingProgram.SMINA],
                consensus_method="zscore",
                step_settings={"step2": {"ecr_sigma": 0.1}},
                target=Receptor(
                    name="4uwh",
                    source_path=root / "4uwh.pdb",
                    selected_chains=["A"],
                    kept_cofactors=["A:HEM:500"],
                    kept_metals=["A:ZN:501"],
                    metal_selection_explicit=True,
                    keep_waters=True,
                    water_distance_cutoff=4.5,
                    health_warnings=["1 altloc"],
                ),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="Alpha",
                    source_path=root / "a.smi",
                    format="smi",
                    smiles="CCO",
                    status=LigandStatus.COMPLETED,
                    descriptors=LigandDescriptors(
                        heavy_atoms=3, qed=0.41, fsp3=1.0, pains_alerts=[], brenk_alerts=["aliphatic_oh"],
                        unspecified_chiral_centers=0, tanimoto_ref=0.25,
                    ),
                    engine_poses={"AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-5.1, engine="AutoDock Vina")]},
                    engine_statuses={"AutoDock Vina": "completed"},
                    consensus_metrics={"rank": 1, "score": 0.5, "pose_agreement_rmsd": 1.2, "high_confidence": True},
                )
            )
            saved = save_project(proj)
            loaded = load_project(saved)
            self.assertTrue(loaded.is_consensus)
            self.assertEqual(loaded.selected_engines, [DockingProgram.VINA, DockingProgram.SMINA])
            self.assertEqual(loaded.consensus_method, "zscore")
            self.assertEqual(loaded.target.selected_chains, ["A"])
            self.assertEqual(loaded.target.kept_cofactors, ["A:HEM:500"])
            self.assertTrue(loaded.target.keep_waters)
            lig = loaded.get_ligand("lig_0001")
            self.assertAlmostEqual(lig.descriptors.qed, 0.41, places=2)
            self.assertEqual(lig.descriptors.brenk_alerts, ["aliphatic_oh"])
            self.assertIn("AutoDock Vina", lig.engine_poses)
            self.assertEqual(series_export_prefix(loaded), "4uwh_consensus")
            cits = {c.key for c in collect_used_citations(loaded)}
            self.assertIn("vina", cits)
            self.assertIn("smina", cits)

            sum_csv, _ = export_series_csv(loaded, [], root / "exports")
            hdr = sum_csv.read_text(encoding="utf-8").splitlines()[0]
            for col in ("qed", "fsp3", "le_hopkins", "lle", "bei", "sei", "consensus_score", "pose_agreement_rmsd"):
                self.assertIn(col, hdr)

            # Backward compat with minimal v1.0 manifest
            v1_path = root / "legacy.carbondock.json"
            v1_path.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "name": "OldProj",
                        "location": str(root),
                        "program": "AutoDock Vina",
                        "mode": "simple",
                        "target": {"name": "rec", "source_path": str(root / "rec.pdb")},
                        "ligands": [],
                    }
                ),
                encoding="utf-8",
            )
            legacy = load_project(v1_path)
            self.assertEqual(legacy.name, "OldProj")
            self.assertFalse(legacy.is_consensus)
            self.assertEqual(legacy.effective_engines(), [DockingProgram.VINA])
            self.assertEqual(legacy.consensus_method, "ecr")

    def test_pymol_consensus_and_box_preview_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = _write_mini_pdb(root / "e1.pdb", 0.0)
            p2 = _write_mini_pdb(root / "e2.pdb", 0.5)
            pml = generate_consensus_pymol_script(
                root / "rec.pdb",
                {"AutoDock Vina": p1, "Smina": p2},
                root / "overlay.pml",
                reference_ligand_pdb=p1,
            )
            txt = pml.read_text(encoding="utf-8")
            self.assertIn("Pose_AutoDock_Vina", txt)
            self.assertIn("Pose_Smina", txt)
            self.assertIn("CoCrystal_Ref", txt)
            compile(txt, str(pml), "exec")

            box_pml = generate_box_preview_pml(
                root / "rec.pdb",
                (1.0, 2.0, 3.0),
                (20.0, 22.0, 24.0),
                root / "box.pml",
                pocket_residues=["A:ASP:112", "A:HIS:204"],
            )
            btxt = box_pml.read_text(encoding="utf-8")
            self.assertIn("Docking_Box", btxt)
            self.assertIn("Pocket_Res", btxt)
            compile(btxt, str(box_pml), "exec")


if __name__ == "__main__":
    unittest.main()
