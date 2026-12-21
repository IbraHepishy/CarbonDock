from pathlib import Path
import tempfile
import unittest

from carbondock.core.config import VinaConfig
from carbondock.core.models import BoxMode, DockingBox, LigandDescriptors, LigandItem, Receptor
from carbondock.engines.ad4_engine import extract_pdbqt_atom_types, write_dpf, write_gpf
from carbondock.engines.base import DockingJob
from carbondock.engines.result_parser import parse_ad4_dlg, parse_vina_pdbqt, parse_vina_score_log
from carbondock.engines.vina_engine import VinaEngine
from carbondock.engines.zinc_pseudo import add_zinc_pseudoatoms


REPO_ROOT = Path(__file__).resolve().parents[1]

_VINA_OUT_PDBQT = """\
MODEL 1
REMARK VINA RESULT:    -9.2      0.000      0.000
ROOT
ATOM      1  C1  LIG A   1      10.000  20.000  30.000  1.00  0.00     0.100 C
ATOM      2 CL1  LIG A   1      11.700  20.000  30.000  1.00  0.00    -0.100 Cl
ENDROOT
TORSDOF 0
ENDMDL
MODEL 2
REMARK VINA RESULT:    -7.8      1.500      2.800
ROOT
ATOM      1  C1  LIG A   1      12.000  22.000  32.000  1.00  0.00     0.100 C
ATOM      2 CL1  LIG A   1      13.700  22.000  32.000  1.00  0.00    -0.100 Cl
ENDROOT
TORSDOF 0
ENDMDL
"""

_AD4_DLG = """\
DOCKED: MODEL        1
DOCKED: USER    Run = 1
DOCKED: USER    Estimated Free Energy of Binding    =   -8.65 kcal/mol  [=(1)+(2)+(3)-(4)]
DOCKED: ROOT
DOCKED: ATOM      1  C1  LIG     1      10.000  20.000  30.000  1.00  0.00    +0.100 C
DOCKED: ATOM      2  O1  LIG     1      11.200  20.000  30.000  1.00  0.00    -0.400 OA
DOCKED: ENDROOT
DOCKED: ENDMDL
"""


class TestEngines(unittest.TestCase):
    def test_parse_vina_pdbqt_and_score_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            out_qt = tdir / "out.pdbqt"
            out_qt.write_text(_VINA_OUT_PDBQT, encoding="utf-8")

            poses = parse_vina_pdbqt(out_qt, heavy_atoms=20, output_dir=tdir, prefix="lig_rec")
            self.assertEqual(len(poses), 2)
            self.assertAlmostEqual(poses[0].affinity_kcal, -9.2)
            self.assertAlmostEqual(poses[0].rmsd_lb or 0.0, 0.0)
            self.assertTrue(poses[0].pdb_path.is_file())
            # Verify Cl element column was preserved accurately
            pdb_txt = poses[0].pdb_path.read_text(encoding="utf-8")
            self.assertIn("Cl", pdb_txt)

            score_log = tdir / "score.log"
            score_log.write_text("Affinity: -6.45 (kcal/mol)\n", encoding="utf-8")
            s_poses = parse_vina_score_log(score_log, heavy_atoms=20)
            self.assertEqual(len(s_poses), 1)
            self.assertAlmostEqual(s_poses[0].affinity_kcal, -6.45)

    def test_parse_gnina_pdbqt_and_score_log(self) -> None:
        gnina_pdbqt = (
            "MODEL 1\n"
            "REMARK minimizedAffinity -8.45\n"
            "REMARK CNNscore 0.8750\n"
            "REMARK CNNaffinity 7.200\n"
            "REMARK CNN_VS 6.300\n"
            "REMARK intramol -0.45\n"
            "HETATM    1  C1  LIG L   1       1.000   2.000   3.000  0.00  0.00     0.000 C\n"
            "ENDMDL\n"
            "MODEL 2\n"
            "REMARK minimizedAffinity -9.10\n"
            "REMARK CNNscore 0.5100\n"
            "REMARK CNNaffinity 6.000\n"
            "REMARK intramol -0.20\n"
            "HETATM    1  C1  LIG L   1       2.000   2.000   3.000  0.00  0.00     0.000 C\n"
            "ENDMDL\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            gnina_qt = tdir / "gnina_out.pdbqt"
            gnina_qt.write_text(gnina_pdbqt, encoding="utf-8")

            poses = parse_vina_pdbqt(gnina_qt, heavy_atoms=20, output_dir=tdir, prefix="gnina")
            self.assertEqual(len(poses), 2)
            # Preserves GNINA CNN-ranked pose order (pose 1 first)
            self.assertEqual(poses[0].pose_id, 1)
            self.assertAlmostEqual(poses[0].affinity_kcal, -8.45)
            self.assertAlmostEqual(poses[0].cnn_score or 0.0, 0.875)
            self.assertAlmostEqual(poses[0].cnn_affinity or 0.0, 7.2)
            self.assertAlmostEqual(poses[0].cnn_vs or 0.0, 6.3)
            self.assertAlmostEqual(poses[0].intramol_kcal or 0.0, -0.45)
            # Computed fallback CNN_VS when absent in REMARK
            self.assertAlmostEqual(poses[1].cnn_vs or 0.0, round(0.51 * 6.0, 4))

            gnina_log = tdir / "gnina_score.log"
            gnina_log.write_text(
                "Affinity: -7.80 (kcal/mol)\n"
                "Intramolecular energy: -0.35\n"
                "CNNscore: 0.9123\n"
                "CNNaffinity: 7.500\n"
                "CNN_VS: 6.842\n",
                encoding="utf-8",
            )
            scored = parse_vina_score_log(gnina_log, heavy_atoms=20)
            self.assertEqual(len(scored), 1)
            self.assertAlmostEqual(scored[0].cnn_score or 0.0, 0.9123)
            self.assertAlmostEqual(scored[0].cnn_affinity or 0.0, 7.5)
            self.assertAlmostEqual(scored[0].cnn_vs or 0.0, 6.842)
            self.assertAlmostEqual(scored[0].intramol_kcal or 0.0, -0.35)

    def test_parse_ad4_dlg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            dlg = tdir / "test.dlg"
            dlg.write_text(_AD4_DLG, encoding="utf-8")

            poses = parse_ad4_dlg(dlg, heavy_atoms=20, output_dir=tdir, prefix="lig_rec")
            self.assertEqual(len(poses), 1)
            self.assertAlmostEqual(poses[0].affinity_kcal, -8.65)
            self.assertTrue(poses[0].pdb_path.is_file())

    def test_vina_command_builder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            rec = Receptor(name="rec", source_path=tdir / "r.pdb", prepared_pdbqt=tdir / "r.pdbqt")
            lig = LigandItem(
                id="lig_0001", name="cpd", source_path=tdir / "l.pdb", format="pdb",
                prepared_pdbqt=tdir / "l.pdbqt", descriptors=LigandDescriptors(heavy_atoms=15),
            )
            box = DockingBox(mode=BoxMode.CUSTOM, center=(1.0, 2.0, 3.0), size=(20.0, 20.0, 20.0))
            eng = VinaEngine()

            cmd_dock = eng.build_command(DockingJob(lig, rec, box, tdir), vina_exec="vina")
            self.assertIn("--center_x", cmd_dock)
            self.assertIn("--exhaustiveness", cmd_dock)
            self.assertIn("32", cmd_dock)
            self.assertIn("--seed", cmd_dock)
            self.assertIn("42", cmd_dock)
            self.assertNotIn("--log", cmd_dock)

            eng_random = VinaEngine(config=VinaConfig(seed=None))
            cmd_random = eng_random.build_command(DockingJob(lig, rec, box, tdir), vina_exec="vina")
            self.assertNotIn("--seed", cmd_random)

            eng_zero = VinaEngine(config=VinaConfig(seed=0))
            cmd_zero = eng_zero.build_command(DockingJob(lig, rec, box, tdir), vina_exec="vina")
            self.assertNotIn("--seed", cmd_zero)

            cmd_score = eng.build_command(DockingJob(lig, rec, box, tdir, score_only=True), vina_exec="vina")
            self.assertIn("--score_only", cmd_score)
            self.assertNotIn("--out", cmd_score)
            self.assertNotIn("--seed", cmd_score)

    def test_zinc_pseudo_and_gpf_dpf_generation(self) -> None:
        rec_pdbqt = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/hFTase.pdbqt"
        lig_pdbqt = REPO_ROOT / "Doc/Tutorials/V_Additional_Tutorials/3.Input_a_customized_AD4_parameter_file/lig.pdbqt"

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            tz_pdbqt, tz_count = add_zinc_pseudoatoms(rec_pdbqt, tdir / "hFTase_TZ.pdbqt")
            self.assertTrue(tz_pdbqt.is_file())
            self.assertGreaterEqual(tz_count, 1)
            self.assertIn("TZ", tz_pdbqt.read_text(encoding="utf-8"))

            lig_types = extract_pdbqt_atom_types(lig_pdbqt)
            self.assertTrue(len(lig_types) >= 2)

            box = DockingBox(mode=BoxMode.CUSTOM, center=(18.0, 132.0, 5.0), size=(22.0, 22.0, 22.0))
            gpf = write_gpf(tz_pdbqt, lig_types, box, tdir / "hFTase_TZ.gpf", is_zn=True)
            gpf_txt = gpf.read_text(encoding="utf-8")
            self.assertIn("parameter_file AD4Zn.dat", gpf_txt)
            self.assertEqual(gpf_txt.count("nbp_r_eps"), 6)

            huge_box = DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(120.0, 120.0, 120.0))
            huge_gpf = write_gpf(tz_pdbqt, lig_types, huge_box, tdir / "huge.gpf")
            self.assertIn("npts 126 126 126", huge_gpf.read_text(encoding="utf-8"))

            dpf = write_dpf(tz_pdbqt, lig_pdbqt, lig_types, tdir / "lig_hFTase.dpf", ga_run=5)
            dpf_txt = dpf.read_text(encoding="utf-8")
            self.assertIn("ga_run 5", dpf_txt)
            self.assertIn("analysis", dpf_txt)


if __name__ == "__main__":
    unittest.main()
