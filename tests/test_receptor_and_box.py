from pathlib import Path
import tempfile
import unittest

from carbondock.chemistry.binding_site import compute_series_box, optimal_box_dimension
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import BoxMode, DockingBox, LigandDescriptors, LigandItem, LigandStatus, Receptor
from carbondock.core.paths import ToolRegistry


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestReceptorAndBox(unittest.TestCase):
    def test_prepare_precomputed_pdbqt_receptor(self) -> None:
        src_pdbqt = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/hFTase.pdbqt"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="hFTase", source_path=src_pdbqt)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors")
            self.assertFalse(rec.needs_preparation)
            self.assertTrue(rec.prepared_pdbqt.is_file())
            self.assertTrue(rec.prepared_pdb.is_file())
            self.assertTrue(len(rec.zn_atoms) >= 1)

    def test_prepare_pdb_receptor_with_obabel_fallback(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        src_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="4uwh", source_path=src_pdb)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors", ph=7.4)
            self.assertTrue(rec.prepared_pdb.is_file())
            self.assertTrue(rec.prepared_pdbqt.is_file())
            pdb_text = rec.prepared_pdb.read_text(encoding="utf-8")
            qt_text = rec.prepared_pdbqt.read_text(encoding="utf-8")
            # Co-crystallized ligand (JXM) and waters must be stripped from prepared receptor
            self.assertNotIn("JXM", pdb_text)
            self.assertNotIn("JXM", qt_text)
            # Rigid receptor PDBQT must not contain ligand ROOT records
            self.assertNotIn("ROOT", qt_text)

    def test_prepare_zinc_receptor_retains_zn(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        src_pdb = REPO_ROOT / "Doc/Tutorials/III_Scoring/hFTase.pdb"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="hFTase", source_path=src_pdb)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors", ph=7.4)
            pdb_text = rec.prepared_pdb.read_text(encoding="utf-8")
            self.assertIn("ZN", pdb_text)

    def test_series_box_strategies(self) -> None:
        src_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        rec_info = StructureInfo(src_pdb)
        base = DockingBox(mode=BoxMode.CUSTOM, center=(10.0, 20.0, 30.0))

        lig1 = LigandItem(
            id="lig_0001", name="small", source_path=src_pdb, format="pdb",
            status=LigandStatus.READY, descriptors=LigandDescriptors(heavy_atoms=10, radius_of_gyration=2.1),
        )
        lig2 = LigandItem(
            id="lig_0002", name="large", source_path=src_pdb, format="pdb",
            status=LigandStatus.READY, descriptors=LigandDescriptors(heavy_atoms=30, radius_of_gyration=4.2),
        )
        lig3 = LigandItem(
            id="lig_0003", name="bad", source_path=src_pdb, format="pdb",
            status=LigandStatus.FAILED,
        )

        # largest_ligand -> both ready ligands get edge from rg=4.2 (4.2/0.21 = 20)
        boxes_largest = compute_series_box(rec_info, base, [lig1, lig2, lig3], strategy="largest_ligand")
        self.assertEqual(set(boxes_largest.keys()), {"lig_0001", "lig_0002"})
        self.assertEqual(boxes_largest["lig_0001"].size, (20.0, 20.0, 20.0))
        self.assertEqual(boxes_largest["lig_0002"].size, (20.0, 20.0, 20.0))

        # per_ligand -> lig1 gets 10, lig2 gets 20
        boxes_per = compute_series_box(rec_info, base, [lig1, lig2, lig3], strategy="per_ligand")
        self.assertEqual(boxes_per["lig_0001"].size, (float(optimal_box_dimension(2.1)),) * 3)
        self.assertEqual(boxes_per["lig_0002"].size, (20.0, 20.0, 20.0))

        # fixed
        fixed_base = DockingBox(mode=BoxMode.CUSTOM, center=(10.0, 20.0, 30.0), size=(24.0, 24.0, 24.0))
        boxes_fixed = compute_series_box(rec_info, fixed_base, [lig1, lig2], strategy="fixed")
        self.assertEqual(boxes_fixed["lig_0001"].size, (24.0, 24.0, 24.0))


if __name__ == "__main__":
    unittest.main()
