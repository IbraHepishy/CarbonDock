"""Tests for unified headless pipeline, Autopilot rules/presets, workflow runner, and CLI commands."""

from __future__ import annotations

import ast
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.pipeline import (
    PipelineCallbacks,
    build_docking_engine,
    engine_dir_tag,
    extract_engine_cache_params,
    run_autopilot_pipeline,
    run_docking_pipeline,
)
from carbondock.core.project_io import create_project_dirs
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingOutcome
from carbondock.engines.smina_engine import SminaEngine
from carbondock.engines.vina_engine import VinaEngine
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
from carbondock.core.project_io import load_project, save_project
from carbondock.core.repro import generate_methods_paragraph
import json
import xml.etree.ElementTree as ET
from carbondock.analysis.ifp_heatmap import compute_residue_frequencies, export_ifp_heatmap_svg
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
from carbondock.core.project_io import load_project
from carbondock.core.workflow import run_headless_workflow
from carbondock.engines.base import DockingJob
from unittest.mock import patch
import urllib.error
from carbondock.chemistry import pdb_fetch
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_ccd_ligand_name,
    resolve_cocrystal_name,
)
from carbondock.core.autopilot import evaluate_autopilot_plan, format_autopilot_summary
from carbondock.core.models import (
    BoxMode,
    LigandItem,
    PoseResult,
    Project,
    Receptor,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _atom_line(rec: str, serial: int, name: str, res: str, ch: str, seq: int, x: float, y: float, z: float, elem: str) -> str:
    return (
        f"{rec:<6}{serial:>5d}  {name:<3} {res:>3} {ch}{seq:>4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2}  \n"
    )

_MIN_PDB = """\
ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C
END
"""

_MIN_PDBQT = """\
ATOM      1  C1  UNL     1       1.000   2.000   3.000  0.00  0.00     0.000 C
END
"""

def _make_project(tmp_dir: Path, engines: list[DockingProgram]) -> tuple[Project, Path, Path]:
    rec_path = tmp_dir / "rec.pdb"
    rec_path.write_text(_MIN_PDB, encoding="utf-8")
    lig_qt = tmp_dir / "lig1.pdbqt"
    lig_qt.write_text(_MIN_PDBQT, encoding="utf-8")
    lig_pdb = tmp_dir / "lig1.pdb"
    lig_pdb.write_text(_MIN_PDB, encoding="utf-8")

    proj = Project(
        name="PipelineTest",
        location=tmp_dir / "proj",
        program=engines[0],
        selected_engines=list(engines),
        target=Receptor(
            name="rec",
            source_path=rec_path,
            prepared_pdb=rec_path,
            prepared_pdbqt=lig_qt,
            needs_preparation=False,
        ),
        target_box=DockingBox(mode=BoxMode.CUSTOM, center=(1.0, 2.0, 3.0), size=(16.0, 16.0, 16.0)),
    )
    create_project_dirs(proj, rename_existing=True)
    proj.add_ligand(
        LigandItem(
            id="lig_001",
            name="lig1",
            source_path=lig_pdb,
            format="pdb",
            prepared_pdb=lig_pdb,
            prepared_pdbqt=lig_qt,
            status=LigandStatus.READY,
        )
    )
    return proj, rec_path, lig_pdb

_HOLO_PDB_WITH_HETNAM = """\
HETNAM     AQ4 N-(3-ETHYNYLPHENYL)-6,7-BIS(2-METHOXYETHOXY)QUINAZOLIN-4-
HETNAM   2 AQ4 AMINE
HETSYN     AQ4 ERLOTINIB; OSI-774
ATOM      1  CA  ALA A  10       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A  11       4.000   2.000   3.000  1.00 20.00           C
HETATM    3  C1  AQ4 A 999      10.000  11.000  12.000  1.00 20.00           C
HETATM    4  C2  AQ4 A 999      11.000  11.000  12.000  1.00 20.00           C
HETATM    5  N1  AQ4 A 999      12.000  11.000  12.000  1.00 20.00           N
HETATM    6  O1  AQ4 A 999      13.000  11.000  12.000  1.00 20.00           O
HETATM    7  C3  AQ4 A 999      14.000  11.000  12.000  1.00 20.00           C
HETATM    8  C4  AQ4 A 999      15.000  11.000  12.000  1.00 20.00           C
END
"""

class TestPipelineAndCli(unittest.TestCase):
    def test_pipeline_module_has_zero_pyside6_imports(self) -> None:
        pipeline_path = Path(__file__).resolve().parent.parent / "src" / "carbondock" / "core" / "pipeline.py"
        tree = ast.parse(pipeline_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(alias.name.startswith("PySide6"), f"Unexpected Qt import: {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                self.assertFalse(mod.startswith("PySide6"), f"Unexpected Qt import from: {mod}")

    def test_build_docking_engine_supports_all_five_engines(self) -> None:
        cfg = CarbonDockConfig()
        tools = ToolRegistry()
        expected = {
            DockingProgram.VINA: (VinaEngine, "vina"),
            DockingProgram.SMINA: (SminaEngine, "smina"),
            DockingProgram.GNINA: (SminaEngine, "gnina"),
            DockingProgram.AD4: (AD4Engine, "ad4"),
            DockingProgram.AD4ZN: (AD4Engine, "ad4zn"),
        }
        for prog, (cls, tag) in expected.items():
            impl = build_docking_engine(prog, cfg, tools=tools)
            self.assertIsInstance(impl, cls)
            self.assertEqual(engine_dir_tag(prog), tag)
            params = extract_engine_cache_params(prog, impl)
            self.assertIsInstance(params, dict)
            if prog == DockingProgram.GNINA:
                self.assertTrue(getattr(impl, "use_gnina", False))
                self.assertIn("cnn_scoring", params)
                self.assertIn("cnn_model", params)
            if prog == DockingProgram.AD4ZN:
                self.assertTrue(getattr(impl, "is_zn", False))

    def test_run_docking_pipeline_consensus_and_cache_hit(self) -> None:
        cfg = CarbonDockConfig()
        engines = [DockingProgram.VINA, DockingProgram.SMINA]
        with tempfile.TemporaryDirectory() as tmp:
            proj, _rec_pdb, lig_pdb = _make_project(Path(tmp), engines)
            call_counts = {"vina": 0, "smina": 0}

            def _make_fake_engine(eng: DockingProgram):
                fake = MagicMock()
                fake.config = cfg.vina

                def _dock_batch(jobs, max_workers=1, skip_failed=True, on_progress=None):
                    key = engine_dir_tag(eng)
                    call_counts[key] += len(jobs)
                    outs = []
                    for j in jobs:
                        aff = -8.2 if eng == DockingProgram.VINA else -7.6
                        out = DockingOutcome(
                            ligand_id=j.ligand.id,
                            receptor_name=j.receptor.name,
                            ok=True,
                            poses=[PoseResult(pose_id=1, affinity_kcal=aff, pdb_path=lig_pdb)],
                        )
                        outs.append(out)
                        if on_progress:
                            on_progress(1, len(jobs), out)
                    return outs

                fake.dock_batch.side_effect = _dock_batch
                return fake

            impls = [(e, _make_fake_engine(e)) for e in engines]
            logs: list[tuple[str, str]] = []
            cb = PipelineCallbacks(on_log=lambda lvl, msg: logs.append((lvl, msg)))

            # First run: cache misses -> docks both engines + computes consensus + pose audit
            res1 = run_docking_pipeline(
                proj,
                cfg,
                engines,
                engine_impls=impls,
                target_boxes={proj.ligands[0].id: proj.target_box},
                use_cache=True,
                run_plip=False,
                run_pose_audit=True,
                save=True,
                callbacks=cb,
            )
            self.assertFalse(res1.cancelled)
            self.assertEqual(res1.completed_ligands, 1)
            self.assertEqual(res1.cache_hits, 0)
            self.assertEqual(call_counts, {"vina": 1, "smina": 1})
            self.assertIn(proj.ligands[0].id, res1.audits)
            self.assertIn("AutoDock Vina", proj.ligands[0].engine_poses)
            self.assertIn("Smina", proj.ligands[0].engine_poses)
            self.assertEqual(proj.ligands[0].consensus_metrics.get("method"), "ecr")

            # Second run with same inputs/box/params -> both engines hit SHA-256 cache
            proj.ligands[0].status = LigandStatus.READY
            res2 = run_docking_pipeline(
                proj,
                cfg,
                engines,
                engine_impls=impls,
                target_boxes={proj.ligands[0].id: proj.target_box},
                use_cache=True,
                run_plip=False,
                run_pose_audit=False,
                save=False,
                callbacks=cb,
            )
            self.assertFalse(res2.cancelled)
            self.assertEqual(res2.cache_hits, 2)
            self.assertEqual(call_counts, {"vina": 1, "smina": 1})
            self.assertTrue(any("CACHE HIT" in msg for _, msg in logs))

    def test_run_docking_pipeline_respects_cancel_event(self) -> None:
        cfg = CarbonDockConfig()
        engines = [DockingProgram.VINA]
        with tempfile.TemporaryDirectory() as tmp:
            proj, _rec_pdb, _lig_pdb = _make_project(Path(tmp), engines)
            cancel_ev = threading.Event()
            cancel_ev.set()
            fake_engine = MagicMock()
            fake_engine.config = cfg.vina

            res = run_docking_pipeline(
                proj,
                cfg,
                engines,
                engine_impls=[(DockingProgram.VINA, fake_engine)],
                target_boxes={proj.ligands[0].id: proj.target_box},
                use_cache=False,
                run_plip=False,
                cancel_event=cancel_ev,
            )
            self.assertTrue(res.cancelled)
            fake_engine.dock_batch.assert_not_called()

    def test_run_autopilot_pipeline_emits_stages_plip_and_audit(self) -> None:
        cfg = CarbonDockConfig()
        engines = [DockingProgram.VINA]
        with tempfile.TemporaryDirectory() as tmp:
            proj, _rec_pdb, lig_pdb = _make_project(Path(tmp), engines)
            proj.ligands[0].status = LigandStatus.READY

            fake_engine = MagicMock()
            fake_engine.config = cfg.vina
            fake_engine.dock_batch.return_value = [
                DockingOutcome(
                    ligand_id=proj.ligands[0].id,
                    receptor_name=proj.target.name,
                    ok=True,
                    poses=[PoseResult(pose_id=1, affinity_kcal=-8.0, pdb_path=lig_pdb)],
                )
            ]

            stages: list[tuple[int, str]] = []
            cb = PipelineCallbacks(on_stage=lambda idx, st, _msg: stages.append((idx, st)))
            fake_report = MagicMock()

            with patch("carbondock.core.pipeline.PLIPService") as mock_plip_cls, \
                 patch("carbondock.core.pipeline.audit_project_poses", return_value={"lig_001": MagicMock()}) as mock_audit:
                mock_plip_cls.return_value.analyze_batch.return_value = [fake_report]
                res = run_autopilot_pipeline(
                    proj,
                    cfg,
                    engines,
                    engine_impls=[(DockingProgram.VINA, fake_engine)],
                    use_cache=False,
                    plip_top_n=1,
                    callbacks=cb,
                )

            self.assertFalse(res.cancelled)
            self.assertEqual(res.completed_ligands, 1)
            self.assertEqual(res.plip_reports, [fake_report])
            self.assertIn("lig_001", res.audits)
            mock_audit.assert_called_once()
            for idx in (0, 1, 2, 3):
                self.assertIn((idx, "running"), stages)
                self.assertIn((idx, "done"), stages)

    def test_main_window_dialog_reexports_intact(self) -> None:
        from carbondock.gui import about_dialog, environment_dialog, main_window

        self.assertIs(main_window._AboutDialog, about_dialog._AboutDialog)
        self.assertIs(main_window._EnvironmentTab, environment_dialog._EnvironmentTab)
        self.assertIs(main_window._InstallProgressDialog, environment_dialog._InstallProgressDialog)
        self.assertIs(main_window._OPTIONAL_TOOLS, environment_dialog._OPTIONAL_TOOLS)

    def test_chemistry_module_splits_reexports_and_import_order(self) -> None:
        import subprocess
        import sys

        from carbondock.chemistry import (
            ligand_ingest,
            ligand_prep,
            pocket_backends,
            pockets,
            structure,
            structure_io,
        )

        self.assertIs(ligand_prep.ingest_ligands, ligand_ingest.ingest_ligands)
        self.assertIs(ligand_prep.ingest_pasted_smiles, ligand_ingest.ingest_pasted_smiles)
        self.assertIs(ligand_prep.validate_ligand_file, ligand_ingest.validate_ligand_file)
        self.assertIs(ligand_prep.expand_undefined_stereoisomers, ligand_ingest.expand_undefined_stereoisomers)
        self.assertIs(ligand_prep.SUPPORTED_LIGAND_FORMATS, ligand_ingest.SUPPORTED_LIGAND_FORMATS)

        self.assertIs(pockets.PocketInfo, pocket_backends.PocketInfo)
        self.assertIs(pockets.has_pykvfinder, pocket_backends.has_pykvfinder)
        self.assertIs(pockets.detect_pockets_pykvfinder, pocket_backends.detect_pockets_pykvfinder)
        self.assertIs(pockets.detect_pockets_fpocket, pocket_backends.detect_pockets_fpocket)
        self.assertIs(pockets.detect_pockets_p2rank, pocket_backends.detect_pockets_p2rank)
        self.assertIs(pockets.detect_pockets_builtin, pocket_backends.detect_pockets_builtin)

        self.assertIs(structure.resolve_altlocs, structure_io.resolve_altlocs)
        self.assertIs(structure.merge_metals_into_pqr, structure_io.merge_metals_into_pqr)
        self.assertIs(structure.sanitize_ligand_pdbqt, structure_io.sanitize_ligand_pdbqt)
        self.assertIs(structure.sanitize_receptor_pdbqt, structure_io.sanitize_receptor_pdbqt)

        # Verify importing structure_io before structure in a fresh interpreter has zero circularity.
        res = subprocess.run(
            [
                sys.executable,
                "-c",
                "import carbondock.chemistry.structure_io, carbondock.chemistry.structure, "
                "carbondock.chemistry.ligand_ingest, carbondock.chemistry.pocket_backends",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_autopilot_rules_presets_and_protocol_validated_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Holo receptor with co-crystal ligand, active-site Zn, and truncated LYS near pocket (4 A)
            holo_pdb = root / "holo_metal_missing.pdb"
            holo_pdb.write_text(
                _atom_line("ATOM", 1, "N", "LYS", "A", 10, 4.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "LYS", "A", 10, 4.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "LYS", "A", 10, 5.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "LYS", "A", 10, 5.5, 0.0, 0.0, "O")
                + _atom_line("ATOM", 5, "CB", "LYS", "A", 10, 4.5, 1.2, 0.0, "C")
                + _atom_line("HETATM", 6, "ZN", "ZN", "A", 500, 2.0, 0.0, 0.0, "ZN")
                + _atom_line("HETATM", 7, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
                + "END\n",
                encoding="utf-8",
            )
            proj = Project(
                name="AutoHolo",
                location=root,
                target=Receptor(name="holo", source_path=holo_pdb),
                ligands=[
                    LigandItem(
                        id="lig_0001",
                        name="ChiralLig",
                        source_path=root / "c.smi",
                        format="smi",
                        descriptors=LigandDescriptors(unspecified_chiral_centers=2),
                    )
                ],
            )
            # Protocol-Validated locked without reference redock
            unlocked, reason = is_preset_unlocked("protocol_validated", proj)
            self.assertFalse(unlocked)
            self.assertIn("Redock", reason)

            plan = evaluate_autopilot_plan(proj, tools=ToolRegistry(), preset="protocol_validated")
            rule_ids = {d.rule_id for d in plan.decisions}
            self.assertIn("preset_locked_fallback", rule_ids)
            self.assertIn("cocrystal_hetero_box", rule_ids)
            self.assertIn("metal_review_required", rule_ids)
            self.assertIn("near_pocket_repair_review", rule_ids)
            self.assertIn("undefined_stereo_warning", rule_ids)
            self.assertEqual(plan.box_mode, "hetero")
            self.assertTrue(format_autopilot_summary(plan))

            # Unlock Protocol-Validated after redock <= 2.0 A
            ref_pdb = root / "ref.pdb"
            ref_pdb.write_text(_atom_line("HETATM", 1, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
            proj.reference_ligand = ref_pdb
            proj.ligands[0].target_poses = [PoseResult(pose_id=1, affinity_kcal=-8.2, ref_rmsd=1.45)]
            unlocked_ok, ok_reason = is_preset_unlocked("protocol_validated", proj)
            self.assertTrue(unlocked_ok)
            self.assertIn("Unlocked", ok_reason)

            # Apo receptor with distal missing gap > 15 A
            apo_pdb = root / "apo_distal.pdb"
            apo_pdb.write_text(
                _atom_line("ATOM", 1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "ALA", "A", 1, 0.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "ALA", "A", 1, 1.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "ALA", "A", 1, 1.5, 0.0, 0.0, "O")
                + "END\n",
                encoding="utf-8",
            )
            proj_apo = Project(name="AutoApo", location=root, target=Receptor(name="apo", source_path=apo_pdb))
            apo_plan = evaluate_autopilot_plan(proj_apo, tools=ToolRegistry(), preset="quick_screen")
            apo_rules = {d.rule_id for d in apo_plan.decisions}
            self.assertIn("apo_pocket_detection", apo_rules)
            self.assertEqual(apo_plan.parameter_updates["docking.exhaustiveness"], 4)

    def test_headless_workflow_prep_only(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        synth_holo_pdb = (
            "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM      3  C   ALA A   1       2.009   1.420   0.000  1.00 10.00           C\n"
            "ATOM      4  O   ALA A   1       1.251   2.390   0.000  1.00 10.00           O\n"
            "ATOM      5  N   GLY A   2       3.310   1.550   0.000  1.00 10.00           N\n"
            "ATOM      6  CA  GLY A   2       3.950   2.850   0.000  1.00 10.00           C\n"
            "ATOM      7  C   GLY A   2       5.460   2.750   0.000  1.00 10.00           C\n"
            "ATOM      8  O   GLY A   2       6.050   1.680   0.000  1.00 10.00           O\n"
            "HETATM    9  C1  JXM A1876       3.000   0.000   0.000  1.00 10.00           C\n"
            "END\n"
        )
        lig_mol2 = REPO_ROOT / "Doc/Tutorials/V_Additional_Tutorials/2.Docking_to_allosteric_binding_sites/lig1.mol2"

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            rec_pdb = tdir / "synth_holo.pdb"
            rec_pdb.write_text(synth_holo_pdb, encoding="utf-8")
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

    def test_headless_workflow_consensus_and_html_report(self) -> None:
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

        synth_two_chain_pdb = (
            "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM      3  C   ALA A   1       2.009   1.420   0.000  1.00 10.00           C\n"
            "ATOM      4  O   ALA A   1       1.251   2.390   0.000  1.00 10.00           O\n"
            "ATOM      5  N   VAL B   1      20.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      6  CA  VAL B   1      21.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM      7  C   VAL B   1      22.000   1.400   0.000  1.00 10.00           C\n"
            "ATOM      8  O   VAL B   1      21.200   2.300   0.000  1.00 10.00           O\n"
            "END\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            synth_pdb = tdir / "two_chain.pdb"
            synth_pdb.write_text(synth_two_chain_pdb, encoding="utf-8")
            out_dir = tdir / "rec_out"
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = cli_main(["prep-receptor", str(synth_pdb), "--out", str(out_dir), "--chains", "A"])
            self.assertEqual(rc2, 0)
            self.assertIn("Chains kept   : A", buf2.getvalue())
            prep_pdb = next(out_dir.glob("*.pdb"))
            prep_info = StructureInfo(prep_pdb)
            self.assertEqual(prep_info.chains, ["A"])

    def test_run_autopilot_uses_max_parallel_ligands_not_max_workers(self) -> None:
        import threading
        from carbondock.core import pipeline as pipeline_mod
        from carbondock.core.models import DockingProgram
        from carbondock.gui import main_window as mw_mod

        # Regression guard: neither MainWindow nor pipeline may reference removed batch.max_workers.
        for mod in (mw_mod, pipeline_mod):
            src = Path(mod.__file__).read_text(encoding="utf-8")
            self.assertNotIn("batch.max_workers", src, f"Stale batch.max_workers reference in {mod.__name__}")

        cfg = CarbonDockConfig()
        cfg.batch.max_parallel_ligands = 3
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            holo = tp / "holo.pdb"
            holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
            smi = tp / "a.smi"
            smi.write_text("CCO ethanol\n", encoding="utf-8")
            proj = Project(
                name="BatchCfgTest",
                location=tp,
                target=Receptor(name="holo", source_path=holo),
                ligands=[LigandItem(id="lig_1", name="Ethanol", source_path=smi, format="smi", smiles="CCO")],
            )
            create_project_dirs(proj)
            cancel = threading.Event()
            cancel.set()  # Stop immediately after verifying worker resolution
            with patch("carbondock.core.pipeline.prepare_project") as mock_prep:
                pipeline_mod.run_autopilot_pipeline(
                    proj,
                    cfg,
                    [DockingProgram.VINA],
                    cancel_event=cancel,
                )
                self.assertEqual(mock_prep.call_args.kwargs.get("max_workers"), 3)

if __name__ == "__main__":
    unittest.main()
