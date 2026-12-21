import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from carbondock.analysis.complex_builder import build_complex_pdb
from carbondock.analysis.plip_export import (
    build_interaction_fingerprint,
    export_report_csv,
    export_report_json,
    export_series_csv,
    pose_export_prefix,
    series_export_prefix,
)
from carbondock.analysis.plip_models import parse_plip_xml
from carbondock.analysis.plip_service import PLIPService
from carbondock.analysis.pymol_bridge import (
    generate_align_script,
    generate_redock_pymol_script,
    generate_results_pml,
)
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import PLIPConfig
from carbondock.core.models import (
    DockingMode,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)


REPO_ROOT = Path(__file__).resolve().parents[1]

_SAMPLE_PLIP_XML = """\
<?xml version='1.0' encoding='ASCII'?>
<report>
  <plipversion>2.3.0</plipversion>
  <pdbid>COMPLEX</pdbid>
  <bindingsite id="LIG:Z:1">
    <identifiers>
      <longname>LIG</longname>
      <hetid>LIG</hetid>
      <chain>Z</chain>
      <position>1</position>
      <ligtype>SMALLMOLECULE</ligtype>
    </identifiers>
    <lig_properties>
      <molweight>312.35</molweight>
      <smiles>c1ccccc1C(=O)O</smiles>
    </lig_properties>
    <interactions>
      <hydrophobic_interactions>
        <hydrophobic_interaction>
          <restype>PHE</restype><resnr>204</resnr><reschain>A</reschain>
          <dist>3.72</dist><ligcarbonidx>5</ligcarbonidx><protcarbonidx>120</protcarbonidx>
        </hydrophobic_interaction>
      </hydrophobic_interactions>
      <hydrogen_bonds>
        <hydrogen_bond>
          <restype>ASP</restype><resnr>112</resnr><reschain>A</reschain>
          <dist_d-a>2.85</dist_d-a><don_angle>162.4</don_angle><sidechain>True</sidechain><protisdon>False</protisdon>
        </hydrogen_bond>
        <hydrogen_bond>
          <restype>GLY</restype><resnr>115</resnr><reschain>A</reschain>
          <dist_d-a>3.05</dist_d-a><don_angle>148.1</don_angle><sidechain>False</sidechain><protisdon>True</protisdon>
        </hydrogen_bond>
      </hydrogen_bonds>
      <water_bridges>
        <water_bridge>
          <restype>SER</restype><resnr>99</resnr><reschain>A</reschain>
          <dist_a-w>2.90</dist_a-w><dist_d-w>2.75</dist_d-w><don_angle>151.0</don_angle>
        </water_bridge>
      </water_bridges>
      <salt_bridges>
        <salt_bridge>
          <restype>ARG</restype><resnr>88</resnr><reschain>A</reschain>
          <dist>3.45</dist><protispos>True</protispos><lig_group>Carboxylate</lig_group>
        </salt_bridge>
      </salt_bridges>
      <pi_stacks>
        <pi_stack>
          <restype>TRP</restype><resnr>150</resnr><reschain>A</reschain>
          <centdist>4.10</centdist><angle>12.5</angle><offset>0.85</offset><type>P</type>
        </pi_stack>
      </pi_stacks>
      <pi_cation_interactions>
        <pi_cation_interaction>
          <restype>LYS</restype><resnr>77</resnr><reschain>A</reschain>
          <dist>4.50</dist><offset>0.40</offset><protcharged>True</protcharged>
        </pi_cation_interaction>
      </pi_cation_interactions>
      <halogen_bonds>
        <halogen_bond>
          <restype>TYR</restype><resnr>210</resnr><reschain>A</reschain>
          <dist>3.18</dist><don_angle>168.0</don_angle><acc_angle>122.0</acc_angle>
        </halogen_bond>
      </halogen_bonds>
      <metal_complexes>
        <metal_complex>
          <restype>ZN</restype><resnr>1001</resnr><reschain>B</reschain>
          <dist>2.12</dist><metal_type>ZN</metal_type><geometry>tetrahedral</geometry>
        </metal_complex>
      </metal_complexes>
    </interactions>
  </bindingsite>
</report>
"""


class TestPlipAndAnalysis(unittest.TestCase):
    def test_build_complex_pdb_from_tutorial_files(self) -> None:
        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        lig_pdb = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb"

        rec_count = len(StructureInfo(rec_pdb).atoms)
        lig_count = len(StructureInfo(lig_pdb).atoms)

        with tempfile.TemporaryDirectory() as tmp:
            out_complex = Path(tmp) / "complex.pdb"
            build_complex_pdb(rec_pdb, lig_pdb, out_complex)
            self.assertTrue(out_complex.is_file())

            text = out_complex.read_text(encoding="utf-8")
            self.assertIn("\nTER\n", text)
            info = StructureInfo(out_complex)
            self.assertEqual(len(info.atoms), rec_count + lig_count)

            lig_atoms = [a for a in info.atoms if a.chain == "Z" and a.res_name == "LIG"]
            self.assertEqual(len(lig_atoms), lig_count)
            self.assertTrue(all(a.record == "HETATM" for a in lig_atoms))
            # Sequential atom serials 1..N
            self.assertEqual(info.atoms[-1].serial, rec_count + lig_count)

    def test_parse_plip_xml_all_interaction_types(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml_file = Path(tmp) / "report.xml"
            xml_file.write_text(_SAMPLE_PLIP_XML, encoding="utf-8")
            rep = parse_plip_xml(xml_file, ligand_id="lig_0001", ligand_name="cpd_1", receptor_name="4uwh", pose_id=1)

            self.assertEqual(rep.version, "2.3.0")
            self.assertEqual(len(rep.binding_sites), 1)
            counts = rep.total_counts()
            self.assertEqual(counts["hbonds"], 2)
            self.assertEqual(counts["hbond_back"], 1)
            self.assertEqual(counts["hbond_nonback"], 1)
            self.assertEqual(counts["hydrophobics"], 1)
            self.assertEqual(counts["wbridges"], 1)
            self.assertEqual(counts["sbridges"], 1)
            self.assertEqual(counts["pistacks"], 1)
            self.assertEqual(counts["pications"], 1)
            self.assertEqual(counts["halogens"], 1)
            self.assertEqual(counts["metal"], 1)
            self.assertEqual(counts["total"], 9)

    def test_exports_and_ifp_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            xml_file = tdir / "report.xml"
            xml_file.write_text(_SAMPLE_PLIP_XML, encoding="utf-8")

            rep1 = parse_plip_xml(xml_file, ligand_id="lig_0001", ligand_name="alpha", receptor_name="rec", pose_id=1)
            rep2 = parse_plip_xml(xml_file, ligand_id="lig_0002", ligand_name="beta", receptor_name="rec", pose_id=1)

            json_out = export_report_json(rep1, tdir / "rep1.json")
            data = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertEqual(data["total_counts"]["total"], 9)

            csv_out = export_report_csv(rep1, tdir / "rep1.csv")
            with open(csv_out, encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(csv_rows), 9)

            keys, ifp_rows = build_interaction_fingerprint([rep1, rep2])
            self.assertIn("ASP112_A:hbond", keys)
            self.assertIn("PHE204_A:hydrophobic", keys)
            self.assertEqual(len(ifp_rows), 2)
            self.assertEqual(ifp_rows[0]["ASP112_A:hbond"], 1)

            proj = Project(name="Batch", location=tdir, target=Receptor(name="rec", source_path=tdir / "rec.pdb"))
            proj.add_ligand(
                LigandItem(
                    id="lig_0001", name="alpha", source_path=tdir / "a.pdb", format="pdb",
                    status=LigandStatus.COMPLETED, descriptors=LigandDescriptors(heavy_atoms=20, mw=300.0, logp=2.1),
                    target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.1, estimated_ki=0.2, ki_unit="uM", ligand_efficiency=-0.45)],
                )
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0002", name="beta", source_path=tdir / "b.pdb", format="pdb",
                    status=LigandStatus.COMPLETED, descriptors=LigandDescriptors(heavy_atoms=18, mw=260.0, logp=1.8),
                    target_poses=[PoseResult(pose_id=1, affinity_kcal=-7.5, estimated_ki=3.1, ki_unit="uM", ligand_efficiency=-0.41)],
                )
            )
            summary_csv, ifp_csv = export_series_csv(proj, [rep1, rep2], tdir / "results")
            self.assertEqual(summary_csv.name, "rec_vina_summary.csv")
            self.assertEqual(ifp_csv.name, "rec_vina_interaction_fingerprint.csv")
            self.assertTrue(summary_csv.is_file())
            self.assertTrue(ifp_csv.is_file())

            gnina_proj = Project(
                name="Screen",
                location=tdir,
                program=DockingProgram.GNINA,
                target=Receptor(name="4ASD", source_path=tdir / "4ASD.pdb"),
            )
            gnina_csv, gnina_ifp = export_series_csv(gnina_proj, [rep1], tdir / "results")
            self.assertEqual(gnina_csv.name, "4ASD_gnina_summary.csv")
            self.assertEqual(gnina_ifp.name, "4ASD_gnina_interaction_fingerprint.csv")

            off_proj = Project(
                name="Selectivity",
                location=tdir,
                program=DockingProgram.VINA,
                mode=DockingMode.OFF_TARGET,
                target=Receptor(name="4uwh", source_path=tdir / "4uwh.pdb"),
                offtarget=Receptor(name="3apf", source_path=tdir / "3apf.pdb"),
            )
            self.assertEqual(series_export_prefix(off_proj), "4uwh_vs_3apf_vina")
            self.assertEqual(pose_export_prefix("4ASD", "BAX", "lig_0001", 1), "4ASD_BAX_pose01")
            with open(summary_csv, encoding="utf-8") as fh:
                s_rows = list(csv.DictReader(fh))
            self.assertEqual(s_rows[0]["ligand_name"], "alpha")
            self.assertEqual(s_rows[0]["hbonds"], "2")

    def test_plip_service_analyze_pose_race_free(self) -> None:
        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        lig_pdb = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb"

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "plip_out"
            svc = PLIPService(config=PLIPConfig(generate_xlsx=False))

            def fake_cli_plip(complex_pdb: Path, target_dir: Path, runner) -> Path:
                # Assert complex_pdb ALREADY exists synchronously before PLIP starts (no race!)
                self.assertTrue(complex_pdb.is_file())
                self.assertGreater(complex_pdb.stat().st_size, 1000)
                xml_path = target_dir / "report.xml"
                xml_path.write_text(_SAMPLE_PLIP_XML, encoding="utf-8")
                return xml_path

            with patch("carbondock.analysis.plip_service._has_inprocess_plip", return_value=False), \
                 patch.object(svc, "_run_cli_plip", side_effect=fake_cli_plip):
                report = svc.analyze_pose(
                    receptor_pdb=rec_pdb,
                    ligand_pose_path=lig_pdb,
                    output_dir=out_dir,
                    ligand_id="lig_0001",
                    ligand_name="L778",
                    receptor_name="4uwh",
                    pose_id=1,
                )

            self.assertEqual(report.total_counts()["total"], 9)
            self.assertTrue((out_dir / "4uwh_L778_pose01_plip.json").is_file())
            self.assertTrue((out_dir / "4uwh_L778_pose01_plip.csv").is_file())
            self.assertTrue((out_dir / "4uwh_L778_pose01_citations.txt").is_file())
            self.assertTrue(report.complex_pdb.is_file())

    def test_plip_service_analyze_batch_writes_svg_heatmap(self) -> None:
        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        lig_pdb = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="BatchSvg",
                location=root,
                target=Receptor(name="4uwh", source_path=rec_pdb),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="L778",
                    source_path=lig_pdb,
                    format="pdb",
                    status=LigandStatus.COMPLETED,
                    target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.9, pdb_path=lig_pdb)],
                )
            )
            svc = PLIPService(config=PLIPConfig(generate_xlsx=False, top_n_poses=1))

            def fake_cli_plip(complex_pdb: Path, target_dir: Path, runner) -> Path:
                xml_path = target_dir / "report.xml"
                xml_path.write_text(_SAMPLE_PLIP_XML, encoding="utf-8")
                return xml_path

            with patch("carbondock.analysis.plip_service._has_inprocess_plip", return_value=False), \
                 patch.object(svc, "_run_cli_plip", side_effect=fake_cli_plip):
                reports = svc.analyze_batch(proj, top_k_poses=1, max_workers=1)

            self.assertEqual(len(reports), 1)
            svg_path = proj.results_dir / "4uwh_vina_ifp_heatmap.svg"
            self.assertTrue(svg_path.is_file(), f"Expected SVG heatmap at {svg_path}")
            self.assertIn("<svg", svg_path.read_text(encoding="utf-8"))
            self.assertTrue((proj.results_dir / "4uwh_vina_summary.csv").is_file())
            self.assertTrue((proj.results_dir / "4uwh_vina_citations.txt").is_file())

    def test_pymol_bridge_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            pml = generate_results_pml(
                target_pdb=tdir / "target.pdb",
                target_poses=[tdir / "pose1.pdb"],
                output_pml=tdir / "view.pml",
                offtarget_pdb=tdir / "offtarget.pdb",
                offtarget_poses=[tdir / "opose1.pdb"],
            )
            pml_txt = pml.read_text(encoding="utf-8")
            self.assertIn("Target", pml_txt)
            self.assertIn("Off-Target", pml_txt)

            redock_pml = generate_redock_pymol_script(
                target_pdb=tdir / "target.pdb",
                reference_ligand_pdb=tdir / "cocrystal.pdb",
                docked_poses=[tdir / "pose1.pdb"],
                output_pml=tdir / "redock_align.pml",
                pose_rmsds=[0.842],
            )
            r_txt = redock_pml.read_text(encoding="utf-8")
            self.assertIn("CoCrystal_Ref", r_txt)
            self.assertIn("Docked_pose01", r_txt)
            self.assertIn("Aligned_on_Ref", r_txt)
            self.assertIn("cmd.align", r_txt)
            self.assertIn("0.842 A", r_txt)
            compile(pml_txt, str(pml), "exec")

            aln = generate_align_script(tdir / "target.pdb", tdir / "offtarget.pdb", tdir / "align.py")
            aln_txt = aln.read_text(encoding="utf-8")
            self.assertIn("cmd.align", aln_txt)
            compile(aln_txt, str(aln), "exec")

    def test_run_inprocess_plip_writes_xml_via_as_string(self) -> None:
        import sys
        import types

        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        lig_pdb = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb"

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "plip_inproc"
            out_dir.mkdir(parents=True)

            class FakePDBComplex:
                def __init__(self) -> None:
                    self.output_path = ""
                    self.ligands: list[str] = []
                    self.interaction_sets: dict[str, object] = {}

                def load_pdb(self, path: str) -> None:
                    self.ligands = ["LIG:Z:1"]

                def characterize_complex(self, ligand: str) -> None:
                    self.interaction_sets[ligand] = object()

            class FakeStructureReport:
                def __init__(self, mol: FakePDBComplex, outputprefix: str = "report") -> None:
                    self.mol = mol
                    self.outputprefix = outputprefix

                def write_xml(self, as_string: bool = False) -> str | None:
                    if as_string:
                        return _SAMPLE_PLIP_XML
                    return None

            plip_pkg = types.ModuleType("plip")
            plip_basic = types.ModuleType("plip.basic")
            plip_cfg = types.ModuleType("plip.basic.config")
            plip_cfg.OUTPATH = "."  # type: ignore[attr-defined]
            plip_cfg.PYMOL = False  # type: ignore[attr-defined]
            plip_exchange = types.ModuleType("plip.exchange")
            plip_report = types.ModuleType("plip.exchange.report")
            plip_report.StructureReport = FakeStructureReport  # type: ignore[attr-defined]
            plip_struct = types.ModuleType("plip.structure")
            plip_prep = types.ModuleType("plip.structure.preparation")
            plip_prep.PDBComplex = FakePDBComplex  # type: ignore[attr-defined]

            fake_mods = {
                "plip": plip_pkg,
                "plip.basic": plip_basic,
                "plip.basic.config": plip_cfg,
                "plip.exchange": plip_exchange,
                "plip.exchange.report": plip_report,
                "plip.structure": plip_struct,
                "plip.structure.preparation": plip_prep,
            }

            svc = PLIPService(config=PLIPConfig(generate_xlsx=False, generate_pse=False))
            with patch.dict(sys.modules, fake_mods), patch(
                "carbondock.analysis.plip_service._has_inprocess_plip", return_value=True
            ):
                report = svc.analyze_pose(
                    receptor_pdb=rec_pdb,
                    ligand_pose_path=lig_pdb,
                    output_dir=out_dir,
                    ligand_id="lig_0005",
                    ligand_name="BAX",
                    receptor_name="4ASD",
                    pose_id=1,
                )

            self.assertTrue((out_dir / "report.xml").is_file())
            self.assertEqual(plip_cfg.OUTPATH, str(out_dir))
            self.assertEqual(report.ligand_id, "lig_0005")
            self.assertEqual(report.ligand_name, "BAX")
            self.assertEqual(report.total_counts()["total"], 9)

    def test_run_inprocess_plip_captures_stdout_xml(self) -> None:
        import sys
        import types

        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        lig_pdb = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb"

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "plip_stdout"
            out_dir.mkdir(parents=True)

            class FakePDBComplex:
                def __init__(self) -> None:
                    self.output_path = ""
                    self.ligands: list[str] = []
                    self.interaction_sets: dict[str, object] = {}

                def load_pdb(self, path: str) -> None:
                    self.ligands = ["LIG:Z:1"]

                def characterize_complex(self, ligand: str) -> None:
                    self.interaction_sets[ligand] = object()

            class FakeStdoutStructureReport:
                def __init__(self, mol: FakePDBComplex, outputprefix: str = "report") -> None:
                    self.mol = mol
                    self.outputprefix = outputprefix

                def write_xml(self, as_string: bool = False) -> None:
                    if as_string:
                        print(_SAMPLE_PLIP_XML)
                    return None

            plip_pkg = types.ModuleType("plip")
            plip_basic = types.ModuleType("plip.basic")
            plip_cfg = types.ModuleType("plip.basic.config")
            plip_cfg.OUTPATH = "."  # type: ignore[attr-defined]
            plip_cfg.PYMOL = False  # type: ignore[attr-defined]
            plip_exchange = types.ModuleType("plip.exchange")
            plip_report = types.ModuleType("plip.exchange.report")
            plip_report.StructureReport = FakeStdoutStructureReport  # type: ignore[attr-defined]
            plip_struct = types.ModuleType("plip.structure")
            plip_prep = types.ModuleType("plip.structure.preparation")
            plip_prep.PDBComplex = FakePDBComplex  # type: ignore[attr-defined]

            fake_mods = {
                "plip": plip_pkg,
                "plip.basic": plip_basic,
                "plip.basic.config": plip_cfg,
                "plip.exchange": plip_exchange,
                "plip.exchange.report": plip_report,
                "plip.structure": plip_struct,
                "plip.structure.preparation": plip_prep,
            }

            svc = PLIPService(config=PLIPConfig(generate_xlsx=False, generate_pse=False))
            with patch.dict(sys.modules, fake_mods), patch(
                "carbondock.analysis.plip_service._has_inprocess_plip", return_value=True
            ):
                report = svc.analyze_pose(
                    receptor_pdb=rec_pdb,
                    ligand_pose_path=lig_pdb,
                    output_dir=out_dir,
                    ligand_id="lig_0001",
                    ligand_name="lig1",
                    receptor_name="4uwh",
                    pose_id=1,
                )

            self.assertTrue((out_dir / "report.xml").is_file())
            self.assertEqual(report.total_counts()["total"], 9)


if __name__ == "__main__":
    unittest.main()
