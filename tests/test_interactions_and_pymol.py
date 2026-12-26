"""Tests for complex building, PLIP/ProLIF interaction profiling, IFP heatmaps, and PyMOL bridge."""

from __future__ import annotations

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
import importlib.util
import os
from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
from carbondock.analysis.prolif_service import (
    PROLIF_TO_CANONICAL_KIND,
    build_report_from_prolif_records,
    reconcile_interactions,
)
from carbondock.core.autopilot import (
    evaluate_autopilot_plan,
    format_autopilot_summary,
    is_preset_unlocked,
)
from carbondock.core.citations import get_citation
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import INSTALLABLE_KEYS, build_install_plan
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.params import (
    PARAMETER_REGISTRY,
    ParameterTracker,
    validate_parameter_value,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import load_project, save_project
from carbondock.core.repro import generate_methods_paragraph
import xml.etree.ElementTree as ET
from carbondock.analysis.ifp_heatmap import compute_residue_frequencies, export_ifp_heatmap_svg
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd, compute_heavy_atom_rmsd
from carbondock.core.config import VinaConfig
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Receptor,
)
from carbondock.core.project_io import load_project
from carbondock.core.workflow import run_headless_workflow
from carbondock.engines.base import DockingJob
from carbondock.engines.smina_engine import SminaEngine
import contextlib
import io
import logging
import sys
import urllib.error
from carbondock.chemistry.pdb_fetch import (
    fetch_alphafold_from_ebi,
    is_uniprot_id,
    normalize_uniprot_id,
)
from carbondock.chemistry.pockets import (
    PocketInfo,
    detect_and_rank_pockets,
    detect_pockets_consensus,
    merge_consensus_pockets,
    parse_p2rank_output,
)
from carbondock.cli import main as cli_main
from carbondock.core.installer import build_install_plan, install_component
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS, ToolRegistry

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

class TestInteractionsAndPyMol(unittest.TestCase):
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

    def test_prolif_backend_reconciliation_installer_and_citations(self) -> None:
        self.assertIn("prolif", INSTALLABLE_KEYS)
        plan = build_install_plan("prolif")
        self.assertTrue(plan.supported)
        self.assertEqual(plan.method, "pip")
        self.assertIsNotNone(get_citation("prolif"))
        self.assertIsNotNone(get_citation("3dmol"))
        self.assertEqual(get_citation("3dmol.js").key, "3dmol")
        self.assertEqual(PROLIF_TO_CANONICAL_KIND["HBDonor"], "hbond")

        plip_rep = PLIPReport(
            ligand_id="lig_1",
            ligand_name="A1",
            receptor_name="rec",
            binding_sites=[
                BindingSiteProfile(
                    bsid="1",
                    ligand_name="A1",
                    ligand_type="SMALLMOLECULE",
                    chain="A",
                    position="1",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="ASP", res_nr="112", res_chain="A", distance=2.8),
                        InteractionRecord(kind="hydrophobic", res_type="PHE", res_nr="204", res_chain="A", distance=3.7),
                    ],
                )
            ],
        )
        prolif_rep = build_report_from_prolif_records(
            [
                {"residue": "ASP112.A", "interaction": "HBDonor", "distance": 2.9},
                {"residue": "TYR300.A", "interaction": "PiStacking", "distance": 4.2},
            ],
            ligand_id="lig_1",
            ligand_name="A1",
            receptor_name="rec",
        )
        rec = reconcile_interactions(plip_rep, prolif_rep)
        self.assertEqual(rec["agreed"], ["A:112:hbond"])
        self.assertEqual(rec["plip_only"], ["A:204:hydrophobic"])
        self.assertEqual(rec["prolif_only"], ["A:300:pi_stack"])
        self.assertAlmostEqual(rec["agreement_pct"], 33.3, places=1)

    def test_residue_frequencies_and_svg_heatmap(self) -> None:
        rep1 = PLIPReport(
            ligand_id="lig_0001",
            ligand_name="Alpha & Co",
            receptor_name="4uwh",
            pose_id=1,
            binding_sites=[
                BindingSiteProfile(
                    bsid="LIG:Z:1",
                    ligand_name="LIG",
                    ligand_type="SMALLMOLECULE",
                    chain="Z",
                    position="1",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="ASP", res_nr="112", res_chain="A", distance=2.8),
                        InteractionRecord(kind="hydrophobic", res_type="PHE", res_nr="204", res_chain="A", distance=3.6),
                    ],
                )
            ],
        )
        rep2 = PLIPReport(
            ligand_id="lig_0002",
            ligand_name="Beta<1>",
            receptor_name="4uwh",
            pose_id=1,
            binding_sites=[
                BindingSiteProfile(
                    bsid="LIG:Z:1",
                    ligand_name="LIG",
                    ligand_type="SMALLMOLECULE",
                    chain="Z",
                    position="1",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="ASP", res_nr="112", res_chain="A", distance=2.9),
                    ],
                )
            ],
        )

        freqs = compute_residue_frequencies([rep1, rep2])
        self.assertEqual(freqs[0]["fingerprint_key"], "ASP112_A:hbond")
        self.assertEqual(freqs[0]["ligand_count"], 2)
        self.assertAlmostEqual(freqs[0]["frequency_pct"], 100.0)
        self.assertEqual(freqs[1]["ligand_count"], 1)
        self.assertAlmostEqual(freqs[1]["frequency_pct"], 50.0)

        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "heatmap.svg"
            export_ifp_heatmap_svg([rep1, rep2], svg_path)
            self.assertTrue(svg_path.is_file())
            tree = ET.parse(svg_path)
            self.assertIn("svg", tree.getroot().tag)
            txt = svg_path.read_text(encoding="utf-8")
            self.assertIn("ASP112_A:hbond", txt)
            self.assertIn("Alpha &amp; Co", txt)

    def test_pymol_env_scrubbing_and_detached_launch(self) -> None:
        from carbondock.analysis.pymol_bridge import _clean_pymol_env, launch_pymol

        with patch.dict(
            os.environ,
            {
                "QT_PLUGIN_PATH": "/bad/qt",
                "QT_QPA_PLATFORM_PLUGIN_PATH": "/bad/plat",
                "QT_API": "pyside6",
                "PYSIDE6_OPTION_PYTHON_ENUM": "True",
                "QT_QPA_PLATFORM": "offscreen",
            },
            clear=False,
        ):
            env_gui = _clean_pymol_env(headless=False)
            for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QT_API", "PYSIDE6_OPTION_PYTHON_ENUM", "QT_QPA_PLATFORM"):
                self.assertNotIn(key, env_gui)
            env_hl = _clean_pymol_env(headless=True)
            self.assertEqual(env_hl.get("QT_QPA_PLATFORM"), "offscreen")

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            import time

            root = Path(tmp)
            pml = root / "view.pml"
            pml.write_text("print('ok')\n", encoding="utf-8")
            pml_fail = root / "view_fail.pml"
            pml_fail.write_text("print('fail')\n", encoding="utf-8")
            if sys.platform == "win32":
                stub_ok = root / "fake_pymol_ok.bat"
                stub_ok.write_text(
                    f'@echo off\r\n"{sys.executable}" -c "import time; time.sleep(1.4)"\r\n',
                    encoding="utf-8",
                )
            else:
                stub_ok = root / "fake_pymol_ok.py"
                stub_ok.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(1.4)\n", encoding="utf-8")
                stub_ok.chmod(0o755)
            reg = ToolRegistry(overrides={"pymol": stub_ok})
            res = launch_pymol(pml, tools=reg, headless=False)
            self.assertTrue(res.ok, res.error)

            if sys.platform == "win32":
                stub_fail = root / "fake_pymol_fail.bat"
                stub_fail.write_text(
                    f'@echo off\r\n"{sys.executable}" -c "import sys; sys.stderr.write(\'boom\\n\'); sys.exit(2)"\r\n',
                    encoding="utf-8",
                )
            else:
                stub_fail = root / "fake_pymol_fail.py"
                stub_fail.write_text(f"#!{sys.executable}\nimport sys\nsys.stderr.write('boom\\n')\nsys.exit(2)\n", encoding="utf-8")
                stub_fail.chmod(0o755)
            reg_fail = ToolRegistry(overrides={"pymol": stub_fail})
            res_fail = launch_pymol(pml_fail, tools=reg_fail, headless=False)
            self.assertFalse(res_fail.ok)
            self.assertIn("boom", res_fail.error or "")
            time.sleep(0.8)

if __name__ == "__main__":
    unittest.main()
