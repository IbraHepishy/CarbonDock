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
            pdb_info = StructureInfo(rec.prepared_pdb)
            qt_info = StructureInfo(rec.prepared_pdbqt)
            qt_text = rec.prepared_pdbqt.read_text(encoding="utf-8")
            # Co-crystallized ligand (JXM) and waters must be stripped from prepared receptor
            self.assertNotIn("JXM", {a.res_name.upper() for a in pdb_info.atoms})
            self.assertNotIn("JXM", {a.res_name.upper() for a in qt_info.atoms})
            # Rigid receptor PDBQT must not contain ligand ROOT records
            self.assertNotIn("ROOT", qt_text)

    def test_prepare_zinc_receptor_retains_zn(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        src_pdb = REPO_ROOT / "Doc/Tutorials/III_Scoring/hFTase.pdb"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="hFTase", source_path=src_pdb)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors", ph=7.4)
            pdb_info = StructureInfo(rec.prepared_pdb)
            self.assertIn("ZN", {a.res_name.upper() for a in pdb_info.atoms})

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

    def test_chain_cofactor_metal_water_curation_and_health(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        pdb_text = (
            "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  0.60 10.00           C\n"
            "ATOM      3  CA BALA A   1       1.500   0.100   0.000  0.40 10.00           C\n"
            "ATOM      4  C   ALA A   1       2.009   1.420   0.000  1.00 10.00           C\n"
            "ATOM      5  O   ALA A   1       1.251   2.390   0.000  1.00 10.00           O\n"
            "ATOM      6  N   GLY A   5      10.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      7  CA  GLY A   5      11.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM      8  N   VAL B   1      30.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      9  CA  VAL B   1      31.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM     10  C   VAL B   1      32.000   1.400   0.000  1.00 10.00           C\n"
            "ATOM     11  O   VAL B   1      31.200   2.300   0.000  1.00 10.00           O\n"
            "HETATM   12  FE  HEM A 500       5.000   0.000   0.000  1.00 10.00          FE\n"
            "HETATM   13 ZN    ZN A 501       6.000   0.000   0.000  1.00 10.00          ZN\n"
            "HETATM   14 MG    MG A 502       7.000   0.000   0.000  1.00 10.00          MG\n"
            "HETATM   15  C1  DRG A 600       3.000   0.000   0.000  1.00 10.00           C\n"
            "HETATM   16  O   HOH A 701       3.000   3.000   0.000  1.00 10.00           O\n"
            "HETATM   17  O   HOH A 702      20.000  20.000  20.000  1.00 10.00           O\n"
            "END\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp) / "curate.pdb"
            pdb_path.write_text(pdb_text, encoding="utf-8")
            info = StructureInfo(pdb_path)

            classified = info.classify_hetatms(["A"])
            self.assertEqual([c.res_name for c in classified["cofactors"]], ["HEM"])
            self.assertEqual([m.res_name for m in classified["metals"]], ["ZN", "MG"])
            self.assertEqual([l.res_name for l in classified["ligands"]], ["DRG"])

            health = info.inspect_health(["A"])
            self.assertTrue(health.altloc_residues)
            self.assertTrue(health.chain_breaks)
            self.assertTrue(health.missing_backbone_atoms)
            self.assertTrue(len(health.warnings) >= 3)

            near_waters = info.waters_within_distance([(3.0, 0.0, 0.0)], cutoff=4.5, selected_chains=["A"])
            self.assertEqual(near_waters, [("A", "HOH", "701")])

            # Prepare Chain A only, keep HEM & MG (drop ZN via explicit selection), keep waters <= 4.5 A
            rec = Receptor(
                name="curate",
                source_path=pdb_path,
                selected_chains=["A"],
                kept_cofactors=["A:HEM:500"],
                kept_metals=["A:MG:502"],
                metal_selection_explicit=True,
                custom_metal_charges={"A:MG:502": 1.5},
                keep_waters=True,
                water_distance_cutoff=4.5,
                water_reference_selection="A:DRG:600",
            )
            prepare_receptor(rec, output_dir=Path(tmp) / "out", ph=7.4)
            out_info = StructureInfo(rec.prepared_pdb)
            out_residues = {a.residue_key for a in out_info.atoms}
            out_chains = {a.chain for a in out_info.atoms if a.chain}
            self.assertEqual(out_chains, {"A"})
            self.assertIn(("A", "HEM", "500"), out_residues)
            self.assertIn(("A", "MG", "502"), out_residues)
            self.assertNotIn(("A", "ZN", "501"), out_residues)
            self.assertNotIn(("A", "DRG", "600"), out_residues)
            self.assertIn(("A", "HOH", "701"), out_residues)
            self.assertNotIn(("A", "HOH", "702"), out_residues)


if __name__ == "__main__":
    unittest.main()


def test_sequence_and_pocket_residue_extraction(tmp_path: Path) -> None:
    """Verify headless 1-letter sequence extraction, gap detection, and pocket radial mapping."""
    from carbondock.chemistry.sequence_pocket import extract_chain_sequences, extract_pocket_residues

    pdb = tmp_path / "seq_test.pdb"
    lines = [
        "ATOM      1  CA  LEU A 694       1.000   0.000   0.000  1.00 20.00           C\n",
        "ATOM      2  CA  GLY A 695       4.200   0.000   0.000  1.00 20.00           C\n",
        "ATOM      3  CA  MET A 769       0.000   3.800   0.000  1.00 20.00           C\n",
        "ATOM      4  CA  ASP A 831      -3.500  -1.000   0.000  1.00 20.00           C\n",
        "ATOM      5  CA  ALA B  10      25.000  25.000  25.000  1.00 20.00           C\n",
        "END\n",
    ]
    pdb.write_text("".join(lines), encoding="utf-8")
    info = StructureInfo.from_cache(pdb)

    chains = extract_chain_sequences(info, site_coords=[(0.0, 0.0, 0.0)], pocket_cutoff=5.0)
    assert [c["chain"] for c in chains] == ["A", "B"]
    ch_a = chains[0]
    assert "".join(r["code"] for r in ch_a["residues"]) == "LGMD"
    assert ch_a["gaps"] == [(696, 768), (770, 830)]
    assert ch_a["pocket_count"] == 4
    assert chains[1]["pocket_count"] == 0

    pocket_res = extract_pocket_residues(info, center=(0.0, 0.0, 0.0), cutoff=6.0, selected_chains=["A"])
    assert len(pocket_res) == 4
    assert pocket_res[0]["resn"] == "LEU"
    assert pocket_res[0]["role"] == "hydrophobic"
    assert pocket_res[0]["distance"] == 1.0
    assert any(r["resn"] == "ASP" and r["role"] == "charged_neg" for r in pocket_res)

