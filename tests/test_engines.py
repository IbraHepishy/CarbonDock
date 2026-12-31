"""Tests for Vina, Smina, GNINA, AD4/AD4Zn docking engines, command builders, and parsers."""

from __future__ import annotations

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
from carbondock.core.models import (
    DockingProgram,
    LigandStatus,
    PoseResult,
)
from carbondock.core.paths import ToolRegistry
from carbondock.engines.smina_engine import SminaEngine
import importlib.util
import sys
import types
from unittest.mock import patch
from carbondock.cli import main as cli_main
import threading
from carbondock.engines.ad4_engine import AD4Engine
import contextlib
import io
import zipfile
from carbondock.core.models import (
    Project,
)
from carbondock.core.project_io import create_project_dirs, save_project
from carbondock.core.repro import (
    export_reproducibility_bundle,
    format_citations_bibtex,
    generate_methods_paragraph,
    verify_reproducibility_bundle,
)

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
            self.assertIn("8", cmd_dock)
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
        rec_pdbqt = REPO_ROOT / "tests/fixtures/zn_site.pdbqt"
        lig_pdbqt = REPO_ROOT / "tests/fixtures/lig.pdbqt"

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

            dpf = write_dpf(tz_pdbqt, lig_pdbqt, lig_types, tdir / "lig_hFTase.dpf", ga_run=5, seed=42)
            dpf_txt = dpf.read_text(encoding="utf-8")
            self.assertIn("set_ga", dpf_txt)
            self.assertIn("set_psw1", dpf_txt)
            self.assertIn("unbound_model bound", dpf_txt)
            self.assertLess(dpf_txt.index("set_ga"), dpf_txt.index("ga_run 5"))
            self.assertLess(dpf_txt.index("set_psw1"), dpf_txt.index("ga_run 5"))
            self.assertIn("ga_run 5", dpf_txt)
            self.assertIn("seed 42", dpf_txt)
            self.assertIn("analysis", dpf_txt)
            dpf_rand = write_dpf(tz_pdbqt, lig_pdbqt, lig_types, tdir / "lig_rand.dpf", ga_run=5, seed=None)
            self.assertIn("seed pid time", dpf_rand.read_text(encoding="utf-8"))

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
        from carbondock.engines.gnina_engine import GninaEngine
        g_eng = GninaEngine(cnn_scoring='fast', no_gpu=True)
        self.assertIsInstance(g_eng, SminaEngine)
        self.assertTrue(g_eng.use_gnina)
        self.assertEqual(g_eng.name, 'GNINA')

    def test_vina_engine_python_api_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rec_pdbqt = root / "rec.pdbqt"
            lig_pdbqt = root / "lig.pdbqt"
            out_dir = root / "out"
            rec_pdbqt.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00     0.000 C\n", encoding="utf-8")
            lig_pdbqt.write_text("HETATM    1  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00     0.000 C\n", encoding="utf-8")

            calls: list[tuple[str, object]] = []

            class FakeVina:
                def __init__(self, sf_name: str = "vina", cpu: int = 0, seed: int = 0) -> None:
                    calls.append(("init", (sf_name, cpu, seed)))

                def set_receptor(self, path: str) -> None:
                    calls.append(("receptor", path))

                def set_ligand_from_file(self, path: str) -> None:
                    calls.append(("ligand", path))

                def compute_vina_maps(self, center: list[float], box_size: list[float]) -> None:
                    calls.append(("maps", (center, box_size)))

                def dock(self, exhaustiveness: int = 8, n_poses: int = 10) -> None:
                    calls.append(("dock", (exhaustiveness, n_poses)))

                def write_poses(self, path: str, n_poses: int = 10, overwrite: bool = True) -> None:
                    calls.append(("write_poses", (path, n_poses, overwrite)))
                    Path(path).write_text(
                        "MODEL 1\n"
                        "REMARK VINA RESULT:   -8.200      0.000      0.000\n"
                        "HETATM    1  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00     0.000 C\n"
                        "ENDMDL\n",
                        encoding="utf-8",
                    )

                def score(self) -> list[float]:
                    calls.append(("score", True))
                    return [-6.75, -5.0, -1.75, 0.0, 0.0]

            fake_mod = types.ModuleType("vina")
            fake_mod.Vina = FakeVina  # type: ignore[attr-defined]
            fake_mod.__spec__ = importlib.util.spec_from_loader("vina", loader=None)

            reg = ToolRegistry()
            engine = VinaEngine(tools=reg)
            rec = Receptor(name="target", source_path=rec_pdbqt, prepared_pdbqt=rec_pdbqt)
            lig = LigandItem(
                id="lig1",
                name="lig1",
                source_path=lig_pdbqt,
                format="pdbqt",
                prepared_pdbqt=lig_pdbqt,
                descriptors=LigandDescriptors(heavy_atoms=10),
            )
            box = DockingBox(center=(1.0, 2.0, 3.0), size=(20.0, 20.0, 20.0))

            with patch.object(reg, "find_executable", return_value=None), patch.dict(sys.modules, {"vina": fake_mod}):
                outcome = engine.dock_job(DockingJob(ligand=lig, receptor=rec, box=box, output_dir=out_dir))
                self.assertTrue(outcome.ok, outcome.error)
                self.assertEqual(len(outcome.poses), 1)
                self.assertAlmostEqual(outcome.poses[0].affinity_kcal, -8.2)
                self.assertTrue(any(c[0] == "dock" for c in calls))
                self.assertIn(("init", ("vina", engine.config.cpu, 42)), calls)

                score_out = engine.dock_job(
                    DockingJob(ligand=lig, receptor=rec, box=box, output_dir=out_dir / "score", score_only=True)
                )
                self.assertTrue(score_out.ok, score_out.error)
                self.assertEqual(len(score_out.poses), 1)
                self.assertAlmostEqual(score_out.poses[0].affinity_kcal, -6.75)

                # Batch map reuse: docking 2 ligands sequentially with the same receptor + box computes maps once
                calls.clear()
                lig2 = LigandItem(
                    id="lig2",
                    name="lig2",
                    source_path=lig_pdbqt,
                    format="pdbqt",
                    prepared_pdbqt=lig_pdbqt,
                    descriptors=LigandDescriptors(heavy_atoms=10),
                )
                batch_engine = VinaEngine(tools=reg)
                outcomes = batch_engine.dock_batch(
                    [
                        DockingJob(ligand=lig, receptor=rec, box=box, output_dir=out_dir / "b1"),
                        DockingJob(ligand=lig2, receptor=rec, box=box, output_dir=out_dir / "b2"),
                    ],
                    max_workers=1,
                )
                self.assertEqual(len(outcomes), 2)
                self.assertTrue(all(o.ok for o in outcomes))
                self.assertEqual(sum(1 for c in calls if c[0] == "maps"), 1)
                self.assertEqual(sum(1 for c in calls if c[0] == "dock"), 2)

                # Changing the box invalidates the map cache and recomputes once
                box2 = DockingBox(center=(5.0, 2.0, 3.0), size=(22.0, 22.0, 22.0))
                out3 = batch_engine.dock_job(
                    DockingJob(ligand=lig2, receptor=rec, box=box2, output_dir=out_dir / "b3")
                )
                self.assertTrue(out3.ok)
                self.assertEqual(sum(1 for c in calls if c[0] == "maps"), 2)

    def test_ad4_dock_batch_respects_cancel_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            fake_exe = tp / "fake_ad4"
            fake_exe.write_text("", encoding="utf-8")
            lig_qt = tp / "lig.pdbqt"
            lig_qt.write_text("ATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00     0.000 C\n", encoding="utf-8")
            reg = ToolRegistry(overrides={"autodock4": fake_exe, "autogrid4": fake_exe})
            rec = Receptor(name="rec", source_path=lig_qt, prepared_pdbqt=lig_qt)
            box = DockingBox(center=(0.0, 0.0, 0.0), size=(16.0, 16.0, 16.0))
            jobs = [
                DockingJob(
                    ligand=LigandItem(id=f"lig_{i}", name=f"L{i}", source_path=lig_qt, format="pdbqt", prepared_pdbqt=lig_qt),
                    receptor=rec,
                    box=box,
                    output_dir=tp / f"out_{i}",
                )
                for i in range(2)
            ]

            for workers in (1, 2):
                cancel_ev = threading.Event()
                cancel_ev.set()
                eng = AD4Engine(tools=reg, cancel_event=cancel_ev)
                with patch.object(eng, "_run_autogrid") as mock_grid:
                    outcomes = eng.dock_batch(jobs, max_workers=workers)
                self.assertEqual(outcomes, [])
                mock_grid.assert_not_called()

    def test_ad4_parallel_batch_and_repro_bundle_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="BundleProj",
                location=root,
                program=DockingProgram.AD4,
                target=Receptor(name="rec", source_path=root / "rec.pdb", prepared_pdbqt=root / "rec.pdbqt"),
                target_box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0)),
            )
            create_project_dirs(proj)
            Path(proj.target.source_path).write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
            Path(proj.target.prepared_pdbqt).write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n", encoding="utf-8")

            lig_qt = root / "lig.pdbqt"
            lig_qt.write_text("ROOT\nATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \nENDROOT\nTORSDOF 0\n", encoding="utf-8")
            l1 = LigandItem(id="lig_0001", name="L1", source_path=lig_qt, format="pdbqt", prepared_pdbqt=lig_qt, status=LigandStatus.COMPLETED)
            l2 = LigandItem(id="lig_0002", name="L2", source_path=lig_qt, format="pdbqt", prepared_pdbqt=lig_qt, status=LigandStatus.COMPLETED)
            l1.target_poses = [PoseResult(pose_id=1, affinity_kcal=-8.1, bond_order_preserved=True, audit={"status": "Evidence Consistent"})]
            proj.add_ligand(l1)
            proj.add_ligand(l2)
            save_project(proj)

            # AD4 parallel batch execution with mocked autogrid/autodock
            fake_bin = root / "fake_ad4"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            reg = ToolRegistry(overrides={"autodock4": fake_bin, "autogrid4": fake_bin})
            eng = AD4Engine(tools=reg)
            from carbondock.core.runner import TaskResult

            def _fake_ad4_run(spec, **_kwargs):
                if spec.command and "-l" in spec.command and spec.cwd:
                    dlg = Path(spec.cwd) / spec.command[spec.command.index("-l") + 1]
                    dlg.write_text(
                        "    1 |     -7.50 |   1 |     -7.50 |     0.00 | x\n"
                        "DOCKED: MODEL        1\n"
                        "DOCKED: ATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n"
                        "DOCKED: ENDMDL\n",
                        encoding="utf-8",
                    )
                return TaskResult(name=spec.name, returncode=0)

            jobs = [
                DockingJob(l1, proj.target, proj.target_box, proj.ligand_results_dir("lig_0001") / "target"),
                DockingJob(l2, proj.target, proj.target_box, proj.ligand_results_dir("lig_0002") / "target"),
            ]
            with patch("carbondock.engines.ad4_engine.TaskRunner.run", side_effect=_fake_ad4_run):
                outs = eng.dock_batch(jobs, max_workers=2)
            self.assertEqual(len(outs), 2)
            self.assertTrue(all(o.ok for o in outs))

            # Reproducibility bundle + tamper verification + CLI
            methods = generate_methods_paragraph(proj)
            self.assertIn("CarbonDock", methods)
            self.assertIn("5-layer Pose Audit", methods)
            bundle = root / "BundleProj.carbondock.zip"
            export_reproducibility_bundle(proj, bundle)
            self.assertTrue(bundle.is_file())
            ver = verify_reproducibility_bundle(bundle)
            self.assertTrue(ver["ok"], ver)
            self.assertGreaterEqual(ver["verified_files"], 5)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["reproduce", str(bundle), "--verify-only"])
            self.assertEqual(rc, 0)
            self.assertIn("Integrity status: OK", buf.getvalue())

            # Tamper a file inside the zip and confirm SHA-256 mismatch detection
            tampered = root / "tampered.carbondock.zip"
            with zipfile.ZipFile(bundle, "r") as z_in, zipfile.ZipFile(tampered, "w") as z_out:
                for info in z_in.infolist():
                    data = z_in.read(info.filename)
                    if info.filename == "methods.txt":
                        data = b"TAMPERED CONTENT\n"
                    z_out.writestr(info, data)
            ver_bad = verify_reproducibility_bundle(tampered)
            self.assertFalse(ver_bad["ok"])
            self.assertTrue(any(m["file"] == "methods.txt" for m in ver_bad["hash_mismatches"]))

            # BibTeX formatter sanity
            from carbondock.core.citations import get_citation

            bib = format_citations_bibtex([get_citation("vina")])  # type: ignore[list-item]
            self.assertIn("@misc{", bib)

    def test_ad4_parallel_lga_chunking_merges_and_sorts_poses(self) -> None:
        from unittest.mock import patch

        from carbondock.core.config import AD4Config
        from carbondock.core.models import DockingBox, LigandItem, Project, Receptor
        from carbondock.core.params import PARAMETER_REGISTRY
        from carbondock.core.paths import ToolRegistry
        from carbondock.core.project_io import create_project_dirs
        from carbondock.core.runner import TaskResult
        from carbondock.engines.ad4_engine import AD4Engine
        from carbondock.engines.base import DockingJob

        self.assertIn("ad4.cpu", PARAMETER_REGISTRY)
        cfg = AD4Config(cpu=4, ga_run=20, seed=42)
        self.assertEqual(cfg.cpu, 4)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            rec_qt = root / "rec.pdbqt"
            rec_qt.write_text("ATOM      1  C   ALA A   1       0.000   0.000   0.000  1.00  0.00     0.000 C \n", encoding="utf-8")
            lig_qt = root / "lig.pdbqt"
            lig_qt.write_text("ATOM      1  C1  UNL     1       0.000   0.000   0.000  1.00  0.00     0.000 C \n", encoding="utf-8")
            proj = Project(
                name="AD4Par",
                location=root,
                target=Receptor(name="rec", source_path=rec_qt, prepared_pdbqt=rec_qt),
                target_box=DockingBox(center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0)),
            )
            create_project_dirs(proj)
            lig = LigandItem(id="lig_0001", name="L1", source_path=lig_qt, format="pdbqt", prepared_pdbqt=lig_qt)
            proj.add_ligand(lig)
            job = DockingJob(lig, proj.target, proj.target_box, proj.ligand_results_dir("lig_0001") / "target")

            seen_seeds: list[str] = []
            seen_runs: list[str] = []

            def _fake_run(spec, **_kwargs):
                if spec.command and "-p" in spec.command and spec.cwd:
                    cmd_name = Path(spec.command[0]).name
                    if "autodock4" in cmd_name:
                        dpf = Path(spec.cwd) / spec.command[spec.command.index("-p") + 1]
                        dlg = Path(spec.cwd) / spec.command[spec.command.index("-l") + 1]
                        dpf_txt = dpf.read_text(encoding="utf-8")
                        for ln in dpf_txt.splitlines():
                            if ln.startswith("seed "):
                                seen_seeds.append(ln.split()[1])
                            if ln.startswith("ga_run "):
                                seen_runs.append(ln.split()[1])
                        c_idx = int(dpf.stem.split("_c")[-1])
                        aff = -6.0 - c_idx * 0.5
                        dlg.write_text(
                            f"    1 |     {aff:.2f} |   1 |     {aff:.2f} |     0.00 | x\n"
                            "DOCKED: MODEL        1\n"
                            f"DOCKED: USER    Estimated Free Energy of Binding   =  {aff:.2f} kcal/mol\n"
                            "DOCKED: ATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n"
                            "DOCKED: ENDMDL\n",
                            encoding="utf-8",
                        )
                return TaskResult(name=spec.name, returncode=0)

            tools = ToolRegistry()
            with (
                patch.object(tools, "find_executable", side_effect=lambda name: Path(f"/usr/bin/{name}")),
                patch("carbondock.engines.ad4_engine.TaskRunner.run", side_effect=_fake_run),
            ):
                eng = AD4Engine(config=cfg, tools=tools)
                outs = eng.dock_batch([job], max_workers=1)

            self.assertEqual(len(outs), 1)
            self.assertTrue(outs[0].ok, outs[0].error)
            self.assertEqual(sorted(seen_runs), ["5", "5", "5", "5"])
            self.assertEqual(sorted(seen_seeds), ["1042", "2042", "3042", "42"])
            self.assertEqual(len(outs[0].poses), 4)
            self.assertEqual([p.pose_id for p in outs[0].poses], [1, 2, 3, 4])
            self.assertAlmostEqual(outs[0].poses[0].affinity_kcal, -7.5, places=2)
            assert outs[0].log_path is not None and outs[0].log_path.is_file()
            self.assertIn("CHUNK 0", outs[0].log_path.read_text(encoding="utf-8"))
            self.assertIn("CHUNK 3", outs[0].log_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
