import os
from pathlib import Path
import tempfile
import unittest

from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
    compute_ki_and_le,
    compute_selectivity,
    rank_ligands,
    sort_poses,
)
from carbondock.core.project_io import (
    create_project_dirs,
    load_project,
    save_project,
)


class TestModelsAndProjectIO(unittest.TestCase):
    def test_ki_le_and_selectivity(self) -> None:
        ki_val, ki_unit, le = compute_ki_and_le(-9.5, heavy_atoms=25)
        self.assertGreater(ki_val, 0.0)
        self.assertIn(ki_unit, {"nM", "uM", "mM", "M", "-"})
        self.assertAlmostEqual(le or 0.0, -9.5 / 25.0, places=5)
        sel = compute_selectivity(-10.0, -8.0)
        self.assertGreater(sel, 10.0)

    def test_project_dirs_and_collision_rename(self) -> None:
        cwd_before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            proj = Project(name="BatchScreen", location=loc, mode=DockingMode.BATCH)
            work1 = create_project_dirs(proj)
            self.assertTrue(work1.is_dir())
            self.assertTrue(proj.receptors_dir.is_dir())
            self.assertTrue(proj.ligands_dir.is_dir())
            self.assertTrue(proj.results_dir.is_dir())

            marker = work1 / "sentinel.txt"
            marker.write_text("old", encoding="utf-8")

            work2 = create_project_dirs(proj, rename_existing=True)
            self.assertEqual(work2, work1)
            self.assertFalse(marker.exists())
            backups = list(loc.glob("BatchScreen_old_*"))
            self.assertEqual(len(backups), 1)
            self.assertTrue((backups[0] / "sentinel.txt").is_file())
        self.assertEqual(os.getcwd(), cwd_before)

    def test_multi_ligand_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            proj = Project(
                name="SeriesTest",
                location=loc,
                program=DockingProgram.VINA,
                mode=DockingMode.BATCH,
                target=Receptor(
                    name="4uwh",
                    source_path=loc / "4uwh.pdb",
                    zn_atoms=[],
                    het_residues=[("A", "JXM1876")],
                ),
                target_box=DockingBox(mode=BoxMode.CUSTOM, center=(1.0, 2.0, 3.0), size=(20, 20, 20)),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="cpd_a",
                    source_path=loc / "series.sdf",
                    format="sdf",
                    smiles="c1ccccc1",
                    status=LigandStatus.COMPLETED,
                    descriptors=LigandDescriptors(heavy_atoms=6, radius_of_gyration=1.4, mw=78.11),
                    target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.4, estimated_ki=0.69, ki_unit="uM")],
                )
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0002",
                    name="cpd_b",
                    source_path=loc / "series.sdf",
                    format="sdf",
                    smiles="CCO",
                    status=LigandStatus.FAILED,
                    error="3D conformer failed",
                )
            )

            with self.assertRaises(ValueError):
                proj.add_ligand(LigandItem(id="lig_0001", name="dup", source_path=loc / "a.pdb", format="pdb"))

            saved = save_project(proj)
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.name, "project.carbondock.json")
            loaded = load_project(saved)
            self.assertEqual(loaded.name, "SeriesTest")
            self.assertEqual(loaded.mode, DockingMode.BATCH)
            self.assertEqual(loaded.target.name, "4uwh")
            self.assertEqual(len(loaded.ligands), 2)
            self.assertEqual(loaded.get_ligand("lig_0001").best_target_pose.affinity_kcal, -8.4)
            self.assertEqual(loaded.get_ligand("lig_0002").status, LigandStatus.FAILED)

    def test_string_enum_coercion_and_save_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            proj = Project(
                name="CoerceTest",
                location=loc,
                program="AutoDock Vina",  # type: ignore[arg-type]
                mode="batch",  # type: ignore[arg-type]
                target_box=DockingBox(mode="automatic"),  # type: ignore[arg-type]
            )
            self.assertIs(proj.program, DockingProgram.VINA)
            self.assertIs(proj.mode, DockingMode.BATCH)
            self.assertIs(proj.target_box.mode, BoxMode.AUTOMATIC)

            # Simulate plain str assignment (e.g. from Qt QComboBox variant) before save_project()
            proj.mode = "simple"  # type: ignore[assignment]
            saved = save_project(proj)
            loaded = load_project(saved)
            self.assertEqual(loaded.mode, DockingMode.SIMPLE)

    def test_sort_poses_vina_vs_gnina_cnn(self) -> None:
        vina_poses = [
            PoseResult(pose_id=1, affinity_kcal=-7.2),
            PoseResult(pose_id=2, affinity_kcal=-8.4),
            PoseResult(pose_id=3, affinity_kcal=-6.9),
        ]
        self.assertEqual([p.pose_id for p in sort_poses(vina_poses)], [2, 1, 3])
        lig_vina = LigandItem(id="lig_1", name="v", source_path=Path("v.sdf"), format="sdf", target_poses=vina_poses)
        self.assertEqual(lig_vina.best_target_pose.pose_id, 2)

        gnina_poses = [
            PoseResult(pose_id=1, affinity_kcal=-7.08, cnn_score=0.8087, cnn_affinity=6.617),
            PoseResult(pose_id=8, affinity_kcal=-7.72, cnn_score=0.7415, cnn_affinity=6.799),
            PoseResult(pose_id=2, affinity_kcal=-7.25, cnn_score=0.8020, cnn_affinity=6.716),
        ]
        self.assertEqual([p.pose_id for p in sort_poses(gnina_poses)], [1, 2, 8])
        lig_gnina = LigandItem(
            id="lig_2",
            name="g",
            source_path=Path("g.sdf"),
            format="sdf",
            target_poses=gnina_poses,
            offtarget_poses=list(reversed(gnina_poses)),
        )
        self.assertEqual(lig_gnina.best_target_pose.pose_id, 1)
        self.assertEqual(lig_gnina.best_offtarget_pose.pose_id, 1)

    def test_rank_ligands_vina_vs_gnina(self) -> None:
        v_low = LigandItem(
            id="lig_2",
            name="best_vina",
            source_path=Path("v2.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.4)],
        )
        v_mid = LigandItem(
            id="lig_1",
            name="mid_vina",
            source_path=Path("v1.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-7.2)],
        )
        v_none = LigandItem(
            id="lig_3",
            name="failed_vina",
            source_path=Path("v3.sdf"),
            format="sdf",
            status=LigandStatus.FAILED,
        )
        self.assertEqual([l.id for l in rank_ligands([v_none, v_mid, v_low])], ["lig_2", "lig_1", "lig_3"])

        g_top = LigandItem(
            id="lig_3",
            name="best_cnn",
            source_path=Path("g3.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-7.5, cnn_score=0.95)],
        )
        g_low = LigandItem(
            id="lig_1",
            name="low_cnn",
            source_path=Path("g1.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-10.2, cnn_score=0.45)],
        )
        g_none = LigandItem(
            id="lig_2",
            name="failed_gnina",
            source_path=Path("g2.sdf"),
            format="sdf",
            status=LigandStatus.FAILED,
        )
        self.assertEqual([l.id for l in rank_ligands([g_none, g_low, g_top])], ["lig_3", "lig_1", "lig_2"])


if __name__ == "__main__":
    unittest.main()
