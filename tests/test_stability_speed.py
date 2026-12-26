"""Regression tests for Pass 1: stability, thread safety, cancellation, caching, and DB indexes."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from carbondock.chemistry import filters
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import DockingBox, LigandItem, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_db import init_project_db
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingJob


_SAMPLE_PDB = """\
ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C
END
"""

_SAMPLE_PDB_V2 = """\
ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A   2       4.000   2.000   3.000  1.00 20.00           C
END
"""


class TestStabilityAndSpeedPass(unittest.TestCase):
    def test_structure_info_lru_cache_hit_invalidation_and_clear(self) -> None:
        StructureInfo.clear_cache()
        with tempfile.TemporaryDirectory() as tmp:
            pdb = Path(tmp) / "rec.pdb"
            pdb.write_text(_SAMPLE_PDB, encoding="utf-8")

            s1 = StructureInfo.from_cache(pdb)
            s2 = StructureInfo.from_cache(pdb)
            self.assertIs(s1, s2)
            self.assertEqual(len(s1.atoms), 1)

            # Modifying file changes size/mtime -> automatic cache invalidation
            pdb.write_text(_SAMPLE_PDB_V2, encoding="utf-8")
            s3 = StructureInfo.from_cache(pdb)
            self.assertIsNot(s1, s3)
            self.assertEqual(len(s3.atoms), 2)

            StructureInfo.clear_cache()
            s4 = StructureInfo.from_cache(pdb)
            self.assertIsNot(s3, s4)

    def test_project_db_creates_expected_indexes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = init_project_db(Path(tmp) / "study.cdock")
            conn = sqlite3.connect(str(db))
            try:
                rows = conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
                names = {r[0] for r in rows}
            finally:
                conn.close()
            for expected in (
                "idx_compounds_compound_id",
                "idx_compounds_inchikey",
                "idx_poses_ligand_id",
                "idx_poses_engine",
                "idx_provenance_event",
            ):
                self.assertIn(expected, names)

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

    def test_main_window_worker_tasks_have_no_widget_accesses(self) -> None:
        mw_path = Path(__file__).resolve().parent.parent / "src" / "carbondock" / "gui" / "main_window.py"
        src = mw_path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        forbidden = (
            "self.step1_project",
            "self.step2_engines",
            "self.step3_receptor",
            "self.step4_ligands",
            "self.step5_prep",
            "self.step6_pocket",
            "self.step7_run",
            "self.results_tab",
            "self.basic_autopilot",
            "self.start_lobby",
            "self.top_header",
            "self._build_engine_for",
        )
        checked = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in {"_dock_task", "_autopilot_task", "_prep_task"}:
                checked.append(node.name)
                seg = ast.get_source_segment(src, node) or ""
                for token in forbidden:
                    self.assertNotIn(token, seg, f"Forbidden GUI access '{token}' inside {node.name}")
        self.assertEqual(sorted(checked), ["_autopilot_task", "_dock_task", "_prep_task"])

    def test_filters_logs_debug_on_fallback_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_pdb = Path(tmp) / "bad.pdb"
            bad_pdb.write_text("ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C\n", encoding="utf-8")
            with patch("carbondock.chemistry.filters.StructureInfo", side_effect=RuntimeError("boom")):
                with self.assertLogs("carbondock.chemistry.filters", level="DEBUG") as cm:
                    filters.compute_descriptors(ligand_path=bad_pdb, structure_path=bad_pdb)
            self.assertTrue(any("StructureInfo descriptor fallback failed" in msg for msg in cm.output))


if __name__ == "__main__":
    unittest.main()
