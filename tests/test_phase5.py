import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from carbondock.analysis.analytics import compute_residue_frequencies, export_ifp_heatmap_svg
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd, compute_heavy_atom_rmsd
from carbondock.chemistry.structure import StructureInfo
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
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import load_project
from carbondock.core.workflow import run_headless_workflow
from carbondock.engines.base import DockingJob
from carbondock.engines.smina_engine import SminaEngine


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPhase5(unittest.TestCase):
    def test_rmsd_self_and_translated(self) -> None:
        ref_pdb = REPO_ROOT / "Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb"
        self.assertAlmostEqual(compute_heavy_atom_rmsd(ref_pdb, ref_pdb), 0.0, places=5)

        with tempfile.TemporaryDirectory() as tmp:
            shifted_pdb = Path(tmp) / "shifted.pdb"
            info = StructureInfo(ref_pdb)
            for atom in info.atoms:
                atom.x += 2.0
            info.save_as_pdb(shifted_pdb)

            rmsd_val = compute_heavy_atom_rmsd(ref_pdb, shifted_pdb)
            self.assertAlmostEqual(rmsd_val, 2.0, places=3)

            poses = [PoseResult(pose_id=1, affinity_kcal=-9.0, pdb_path=shifted_pdb)]
            annotate_poses_with_ref_rmsd(poses, ref_pdb)
            self.assertAlmostEqual(poses[0].ref_rmsd or 0.0, 2.0, places=3)

            # Reordered atom sequence + generic atom names -> Hungarian element-proximity fallback gives exact RMSD
            reordered_pdb = Path(tmp) / "reordered.pdb"
            info2 = StructureInfo(ref_pdb)
            for atom in info2.atoms:
                atom.x += 0.4
            info2.atoms.reverse()
            for idx, atom in enumerate(info2.atoms, start=1):
                atom.serial = idx
                atom.name = f"{(atom.element or 'C').strip()}{idx}"
            info2.save_as_pdb(reordered_pdb)
            self.assertAlmostEqual(compute_heavy_atom_rmsd(ref_pdb, reordered_pdb), 0.4, places=3)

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

    def test_smina_and_gnina_command_builder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            rec = Receptor(name="rec", source_path=tdir / "r.pdb", prepared_pdbqt=tdir / "r.pdbqt")
            lig = LigandItem(
                id="lig_0001", name="cpd", source_path=tdir / "l.pdb", format="pdb",
                prepared_pdbqt=tdir / "l.pdbqt", descriptors=LigandDescriptors(heavy_atoms=15),
            )
            box = DockingBox(mode=BoxMode.CUSTOM, center=(1.0, 2.0, 3.0), size=(20.0, 20.0, 20.0))
            job = DockingJob(lig, rec, box, tdir)

            smina_cmd = SminaEngine(
                use_gnina=False,
                config=VinaConfig(scoring="vinardo", seed=777),
            ).build_command(job, executable="smina")
            self.assertEqual(smina_cmd[0], "smina")
            self.assertNotIn("--cnn_scoring", smina_cmd)
            self.assertIn("--scoring", smina_cmd)
            self.assertIn("vinardo", smina_cmd)
            self.assertIn("--seed", smina_cmd)
            self.assertIn("777", smina_cmd)

            gnina_cmd = SminaEngine(use_gnina=True, cnn_scoring="rescore").build_command(job, executable="gnina")
            self.assertEqual(gnina_cmd[0], "gnina")
            self.assertIn("--cnn_scoring", gnina_cmd)
            self.assertIn("rescore", gnina_cmd)
            self.assertIn("--seed", gnina_cmd)
            self.assertIn("42", gnina_cmd)

            gnina_random = SminaEngine(
                use_gnina=True,
                config=VinaConfig(seed=None),
            ).build_command(job, executable="gnina")
            self.assertNotIn("--seed", gnina_random)
            self.assertNotIn("--cnn", gnina_random)
            self.assertNotIn("--no_gpu", gnina_random)

            gnina_fast = SminaEngine(
                use_gnina=True,
                cnn_scoring="rescore",
                cnn_model="fast",
                no_gpu=True,
                config=VinaConfig(cpu=8, seed=42),
            ).build_command(job, executable="gnina", cpu_override=2)
            self.assertIn("--cnn", gnina_fast)
            self.assertIn("fast", gnina_fast)
            self.assertIn("--no_gpu", gnina_fast)
            self.assertEqual(gnina_fast[gnina_fast.index("--cpu") + 1], "2")

    def test_headless_workflow_prep_only(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        lig_mol2 = REPO_ROOT / "Doc/Tutorials/V_Additional_Tutorials/2.Docking_to_allosteric_binding_sites/lig1.mol2"

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            smi = tdir / "extra.smi"
            smi.write_text("CCO ethanol\n", encoding="utf-8")

            spec = {
                "project_name": "HeadlessSmoke",
                "location": str(tdir / "runs"),
                "program": "AutoDock Vina",
                "mode": "batch",
                "ph": 7.4,
                "target": str(rec_pdb),
                "ligands": [str(lig_mol2), str(smi)],
                "box": {"mode": "hetero", "selection": "A:JXM:1876"},
                "box_strategy": "largest_ligand",
                "run_plip": False,
            }
            spec_path = tdir / "workflow.json"
            spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            proj = run_headless_workflow(spec_path, prep_only=True)
            self.assertEqual(proj.program, DockingProgram.VINA)
            self.assertTrue(proj.manifest_path.is_file())
            self.assertTrue(proj.target.prepared_pdbqt.is_file())
            self.assertEqual(len(proj.ligands), 2)
            for lig in proj.ligands:
                self.assertEqual(lig.status, LigandStatus.READY)
                self.assertTrue(lig.prepared_pdbqt.is_file())

            reloaded = load_project(proj.manifest_path)
            self.assertEqual(reloaded.name, "HeadlessSmoke")
            self.assertEqual(len(reloaded.ligands), 2)
            self.assertIsNotNone(reloaded.target_box.center)
            self.assertIsNotNone(reloaded.target_box.size)

    def test_headless_workflow_phase5_consensus_and_html_report(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        from unittest.mock import patch
        from carbondock.engines.base import DockingOutcome

        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"

        def _fake_dock_batch(self_engine, jobs, max_workers=1, skip_failed=True, on_progress=None):
            outs = []
            for idx, job in enumerate(jobs):
                aff = -8.5 - idx * 0.5 if self_engine.name == "AutoDock Vina" else -7.9 - idx * 0.4
                outs.append(
                    DockingOutcome(
                        ligand_id=job.ligand.id,
                        receptor_name=job.receptor.name,
                        ok=True,
                        poses=[PoseResult(pose_id=1, affinity_kcal=aff, pdb_path=job.ligand.prepared_pdb)],
                    )
                )
            return outs

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            spec = {
                "project_name": "ConsensusPhase5",
                "location": str(tdir / "runs"),
                "programs": ["AutoDock Vina", "Smina"],
                "consensus_method": "ecr",
                "mode": "batch",
                "target": str(rec_pdb),
                "receptor_prep": {
                    "selected_chains": ["A"],
                    "keep_waters": False,
                },
                "extract_cocrystal": "A:JXM:1876",
                "redock_cocrystal": True,
                "smiles": ["CCO ethanol", "CC(=O)O acetic_acid"],
                "box": {"mode": "hetero", "selection": "A:JXM:1876"},
                "filter": {"max_mw": 800.0, "min_qed": 0.0, "exclude_brenk": False},
                "run_plip": False,
                "generate_html_report": True,
            }
            spec_path = tdir / "workflow_consensus.json"
            spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            with patch("carbondock.engines.vina_engine.VinaEngine.dock_batch", new=_fake_dock_batch), \
                 patch("carbondock.engines.smina_engine.SminaEngine.dock_batch", new=_fake_dock_batch):
                proj = run_headless_workflow(spec_path, prep_only=False)

            self.assertTrue(proj.is_consensus)
            self.assertEqual(proj.reference_ligand_selection, "A:JXM:1876")
            self.assertEqual(len(proj.ligands), 3)  # extracted co-crystal + 2 inline SMILES
            self.assertEqual(proj.target.selected_chains, ["A"])
            for lig in proj.ligands:
                self.assertEqual(lig.status, LigandStatus.COMPLETED)
                self.assertIn("AutoDock Vina", lig.engine_poses)
                self.assertIn("Smina", lig.engine_poses)
                self.assertEqual(lig.consensus_metrics.get("method"), "ecr")
                self.assertIn("score", lig.consensus_metrics)
            reports = list(proj.results_dir.glob("*_report.html"))
            self.assertTrue(reports, "Expected automatic HTML report to be generated")

    def test_cli_inspect_and_prep_receptor_chains(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        import contextlib
        import io
        from carbondock.cli import main as cli_main

        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["inspect", str(rec_pdb)])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("Chain Summary:", out)
        self.assertIn("Co-Crystal Ligands:", out)
        self.assertIn("A:JXM:1876", out)
        self.assertIn("Receptor Health:", out)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "rec_out"
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = cli_main(["prep-receptor", str(rec_pdb), "--out", str(out_dir), "--chains", "A"])
            self.assertEqual(rc2, 0)
            self.assertIn("Chains kept   : A", buf2.getvalue())
            prep_pdb = next(out_dir.glob("*.pdb"))
            prep_info = StructureInfo(prep_pdb)
            self.assertEqual(prep_info.chains, ["A"])


if __name__ == "__main__":
    unittest.main()
