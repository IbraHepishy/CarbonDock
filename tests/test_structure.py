from pathlib import Path
import tempfile
import unittest

from carbondock.chemistry.structure import StructureInfo, _parse_pqr_line, merge_metals_into_pqr


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestStructure(unittest.TestCase):
    def test_inspect_4uwh_protein_and_hetero(self) -> None:
        pdb_path = REPO_ROOT / "Doc" / "Tutorials" / "II_Off-Target_Docking" / "4uwh.pdb"
        info = StructureInfo(pdb_path)
        self.assertGreater(len(info.protein_residues), 100)
        self.assertTrue(any("JXM" in res for _ch, res in info.het_residues))
        size, center = info.protein_bounding_box()
        self.assertEqual(len(size), 3)
        self.assertTrue(all(dim > 10 for dim in size))
        self.assertEqual(len(center), 3)

    def test_inspect_hftase_zinc_metalloprotein(self) -> None:
        pdb_path = REPO_ROOT / "Doc" / "Tutorials" / "III_Scoring" / "hFTase.pdb"
        info = StructureInfo(pdb_path)
        self.assertTrue(len(info.zn_atoms) >= 1, "Expected ZN atom in hFTase.pdb")
        self.assertEqual(info.zn_atoms[0][0], "B")
        self.assertIn("ZN", info.zn_atoms[0][1])

    def test_ligand_descriptors_and_pdbqt_to_pdb(self) -> None:
        lig_path = REPO_ROOT / "Doc" / "Tutorials" / "I_Simple_Docking" / "1.Custom_Box" / "L-778_123.pdb"
        lig = StructureInfo(lig_path)
        self.assertGreater(lig.heavy_atom_count(), 20)
        rg = lig.radius_of_gyration()
        self.assertGreater(rg, 1.0)
        self.assertGreaterEqual(lig.optimal_box_size(), 10)

        pdbqt_path = REPO_ROOT / "Doc" / "Tutorials" / "I_Simple_Docking" / "1.Custom_Box" / "hFTase.pdbqt"
        pdbqt = StructureInfo(pdbqt_path)
        self.assertTrue(pdbqt.is_pdbqt)
        self.assertGreater(pdbqt.heavy_atom_count(), 1000)

        with tempfile.TemporaryDirectory() as tmp:
            out_pdb = Path(tmp) / "converted.pdb"
            pdbqt.save_as_pdb(out_pdb)
            self.assertTrue(out_pdb.is_file())
            reloaded = StructureInfo(out_pdb)
            self.assertEqual(len(reloaded.atoms), len(pdbqt.atoms))

    def test_abutting_pdb_coordinates_and_selection(self) -> None:
        pdb_text = (
            "ATOM      1  N   ALA A   1     -10.123-102.456  12.345  1.00 20.00           N\n"
            "ATOM      2  CA  ALA A   1     -11.123-101.456  13.345  1.00 20.00           C\n"
            "END\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tight.pdb"
            p.write_text(pdb_text, encoding="utf-8")
            info = StructureInfo(p)
            self.assertEqual(len(info.atoms), 2)
            self.assertAlmostEqual(info.atoms[0].y, -102.456, places=3)
            self.assertTrue(info.validate_selection("A:ALA:1"))
            self.assertFalse(info.validate_selection("A:GLY:999"))
            cx, cy, cz = info.selection_center("A:ALA:1")
            self.assertAlmostEqual(cx, -10.623, places=3)
            self.assertAlmostEqual(cy, -101.956, places=3)
            self.assertAlmostEqual(cz, 12.845, places=3)

    def test_merge_metals_into_pqr_strips_clashing_hydrogens(self) -> None:
        orig_pdb = (
            "ATOM      1  SG  CYS A  10       0.000   0.000   0.000  1.00 10.00           S  \n"
            "HETATM    2 ZN    ZN B 100       2.300   0.000   0.000  1.00 10.00          ZN  \n"
            "END\n"
        )
        pqr_text = (
            "ATOM      1  SG  CYS A  10       0.000   0.000   0.000 -0.500 1.800\n"
            "ATOM      2  HG  CYS A  10       1.200   0.000   0.000  0.200 1.200\n"
            "ATOM      3  HB2 CYS A  10      10.000   0.000   0.000  0.100 1.200\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            orig_path = tdir / "orig.pdb"
            pqr_path = tdir / "prot.pqr"
            out_path = tdir / "prot_h.pdb"
            orig_path.write_text(orig_pdb, encoding="utf-8")
            pqr_path.write_text(pqr_text, encoding="utf-8")

            merge_metals_into_pqr(orig_path, pqr_path, out_path, metals=[("B", "ZN100", 2.0)])
            merged = StructureInfo(out_path)
            names = [a.name.strip() for a in merged.atoms]
            # HG at x=1.2 is 1.1 A from ZN at x=2.3 (< 2.8 A), so it must be removed; HB2 kept; ZN added
            self.assertNotIn("HG", names)
            self.assertIn("HB2", names)
            self.assertIn("ZN", names)

    def test_extract_het_ligand_from_4uwh(self) -> None:
        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        info = StructureInfo(rec_pdb)
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "jxm1.pdb"
            out2 = Path(tmp) / "jxm2.pdb"
            info.extract_het_ligand("A:JXM:1876", out1)
            info.extract_het_ligand("A:JXM1876", out2)
            self.assertTrue(out1.is_file())
            self.assertEqual(out1.read_text(encoding="utf-8"), out2.read_text(encoding="utf-8"))
            lig_info = StructureInfo(out1)
            self.assertGreater(lig_info.heavy_atom_count(), 15)
            self.assertTrue(all(a.record == "HETATM" for a in lig_info.atoms))

    def test_parse_pqr_and_merge_residues_over_1000(self) -> None:
        # Spaced 3-digit, merged 4-digit chain+resSeq (e.g. PDB2PQR A1000 / A1046),
        # merged HETATM+5-digit serial, chainless 4-digit, insertion codes, negative resSeq.
        direct_cases = [
            ("ATOM      1  CA  GLY A 999     -10.000   5.000   1.000  0.100 1.700", "A", "GLY", "999", ""),
            ("ATOM      2  CA  ASP A1000     -11.000   6.000   2.000 -0.200 1.700", "A", "ASP", "1000", ""),
            ("ATOM      3  OD1 ASP A1046     -24.600  -0.300 -10.900 -0.760 1.500", "A", "ASP", "1046", ""),
            ("ATOM      4  CE1 PHE B1171      12.345  -4.567   8.901 -0.100 1.700", "B", "PHE", "1171", ""),
            ("HETATM10001  ZN   ZN A2001       1.000   2.000   3.000  2.000 1.700", "A", "ZN", "2001", ""),
            ("ATOM      5  CA  VAL  1046       4.000   5.000   6.000  0.000 1.700", "", "VAL", "1046", ""),
            ("ATOM      6  CA  SER A 100A      7.000   8.000   9.000  0.000 1.700", "A", "SER", "100", "A"),
            ("ATOM      7  CA  ALA A1046B     10.000  11.000  12.000  0.000 1.700", "A", "ALA", "1046", "B"),
            ("ATOM      8  CA  THR A-12       13.000  14.000  15.000  0.000 1.700", "A", "THR", "-12", ""),
        ]
        for line, exp_chain, exp_res, exp_seq, exp_icode in direct_cases:
            atom = _parse_pqr_line(line)
            self.assertIsNotNone(atom, f"Failed to parse line: {line}")
            assert atom is not None
            self.assertEqual((atom.chain, atom.res_name, atom.res_seq, atom.icode), (exp_chain, exp_res, exp_seq, exp_icode))

        orig_pdb = (
            "ATOM      1  CA  GLY A 999     -10.000   5.000   1.000  1.00 10.00           C  \n"
            "ATOM      2  OD1 ASP A1046     -24.600  -0.300 -10.900  1.00 10.00           O  \n"
            "ATOM      3  CE1 PHE B1171      12.345  -4.567   8.901  1.00 10.00           C  \n"
            "END\n"
        )
        pqr_text = (
            "ATOM      1  CA  GLY A 999     -10.000   5.000   1.000  0.100 1.700\n"
            "ATOM      2  OD1 ASP A1046     -24.600  -0.300 -10.900 -0.760 1.500\n"
            "ATOM      3  CE1 PHE B1171      12.345  -4.567   8.901 -0.100 1.700\n"
            "ATOM      4  CA  VAL  1046       4.000   5.000   6.000  0.000 1.700\n"
            "ATOM      5  CA  ALA A1046B     10.000  11.000  12.000  0.000 1.700\n"
            "ATOM      6  CA  THR A-12       13.000  14.000  15.000  0.000 1.700\n"
            "HETATM10001  ZN   ZN A2001       1.000   2.000   3.000  2.000 1.700\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            orig_path = tdir / "orig.pdb"
            pqr_path = tdir / "prot.pqr"
            out_path = tdir / "prot_h.pdb"
            orig_path.write_text(orig_pdb, encoding="utf-8")
            pqr_path.write_text(pqr_text, encoding="utf-8")

            merge_metals_into_pqr(orig_path, pqr_path, out_path, metals=[])
            merged = StructureInfo(out_path)
            self.assertEqual(len(merged.atoms), 7)

            asp1046 = merged.atoms[1]
            self.assertEqual((asp1046.chain, asp1046.res_name, asp1046.res_seq), ("A", "ASP", "1046"))
            self.assertNotEqual(asp1046.res_seq, "0")
            self.assertAlmostEqual(asp1046.x, -24.600, places=3)
            self.assertAlmostEqual(asp1046.y, -0.300, places=3)
            self.assertAlmostEqual(asp1046.z, -10.900, places=3)

            phe1171 = merged.atoms[2]
            self.assertEqual((phe1171.chain, phe1171.res_name, phe1171.res_seq), ("B", "PHE", "1171"))

            val1046 = merged.atoms[3]
            self.assertEqual((val1046.chain, val1046.res_name, val1046.res_seq), ("", "VAL", "1046"))

            ala1046b = merged.atoms[4]
            self.assertEqual((ala1046b.chain, ala1046b.res_name, ala1046b.res_seq, ala1046b.icode), ("A", "ALA", "1046", "B"))

            thr_neg = merged.atoms[5]
            self.assertEqual((thr_neg.chain, thr_neg.res_name, thr_neg.res_seq), ("A", "THR", "-12"))

            zn2001 = merged.atoms[6]
            self.assertEqual((zn2001.chain, zn2001.res_name, zn2001.res_seq), ("A", "ZN", "2001"))

            # Protein alpha-carbons (CA) must be inferred as element C (not Ca) and right-padded as " CA "
            gly999_ca = merged.atoms[0]
            self.assertEqual(gly999_ca.element, "C")
            ala1046b_ca = merged.atoms[4]
            self.assertEqual(ala1046b_ca.element, "C")
            out_lines = out_path.read_text(encoding="utf-8").splitlines()
            self.assertIn(" CA  GLY A 999", out_lines[0])
            self.assertTrue(out_lines[0].rstrip().endswith("C"))

            # HETATM calcium ion named CA in residue CA must still be inferred as Ca
            ca_ion = _parse_pqr_line("HETATM    9  CA   CA A3001       1.000   2.000   3.000  2.000 1.973")
            self.assertIsNotNone(ca_ion)
            assert ca_ion is not None
            self.assertEqual(ca_ion.element, "Ca")


if __name__ == "__main__":
    unittest.main()
