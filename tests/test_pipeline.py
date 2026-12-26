"""Tests for unified headless core/pipeline.py and dialog splits from main_window.py."""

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


class TestUnifiedPipeline(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
