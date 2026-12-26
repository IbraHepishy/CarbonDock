"""Tests for TaskRunner subprocess isolation, cancellation, batch execution, and terminal logging."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from carbondock.core.runner import BatchExecutor, TaskRunner, TaskSpec
import json
from unittest.mock import patch
import urllib.error
from carbondock.chemistry import pdb_fetch
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_ccd_ligand_name,
    resolve_cocrystal_name,
)
from carbondock.core.autopilot import evaluate_autopilot_plan, format_autopilot_summary
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    BoxMode,
    LigandItem,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs
import ast
import io
import logging
from carbondock.core.logging_setup import (
    configure_terminal_logging,
    log_project_event,
    log_shutdown,
    log_startup_environment,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

_APO_PDB = """\
ATOM      1  CA  ALA A  10       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A  11       4.000   2.000   3.000  1.00 20.00           C
END
"""

class TestRunnerAndLogging(unittest.TestCase):
    def test_subprocess_uses_explicit_cwd_without_mutating_process_cwd(self) -> None:
        cwd_before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            target_dir = Path(tmp).resolve()
            runner = TaskRunner()
            res = runner.run(
                TaskSpec(
                    name="print-cwd",
                    command=[sys.executable, "-c", "import os; print(os.getcwd())"],
                    cwd=target_dir,
                )
            )
            self.assertTrue(res.ok, res.error)
            self.assertEqual(Path(res.stdout.strip()).resolve(), target_dir)
        self.assertEqual(os.getcwd(), cwd_before)

    def test_cancellation_terminates_subprocess(self) -> None:
        cancel_event = threading.Event()
        runner = TaskRunner(cancel_event=cancel_event)
        timer = threading.Timer(0.15, runner.cancel)
        timer.start()
        try:
            res = runner.run(
                TaskSpec(
                    name="sleep",
                    command=[sys.executable, "-c", "import time; time.sleep(10)"],
                )
            )
        finally:
            timer.cancel()
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "Cancelled")

    def test_batch_executor_skip_failed_isolates_errors(self) -> None:
        def ok_fn(x: int) -> int:
            return x * 2

        def fail_fn() -> None:
            raise RuntimeError("boom")

        tasks = [
            TaskSpec(name="t1", callable_fn=ok_fn, args=(3,)),
            TaskSpec(name="t2", callable_fn=fail_fn),
            TaskSpec(name="t3", callable_fn=ok_fn, args=(5,)),
        ]
        progress_events: list[tuple[int, int, str]] = []
        executor = BatchExecutor(max_workers=2, skip_failed=True)
        results = executor.run_all(
            tasks,
            on_progress=lambda done, total, res: progress_events.append((done, total, res.name)),
        )
        self.assertEqual(len(results), 3)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].value, 6)
        self.assertFalse(results[1].ok)
        self.assertIn("RuntimeError: boom", results[1].error or "")
        self.assertTrue(results[2].ok)
        self.assertEqual(results[2].value, 10)
        self.assertEqual(len(progress_events), 3)

    def test_failing_stream_callback_does_not_cause_sigpipe(self) -> None:
        runner = TaskRunner()

        def broken_cb(_task: str, _line: str) -> None:
            raise TypeError("simulated callback signature error")

        res = runner.run(
            TaskSpec(
                name="burst-output",
                command=[sys.executable, "-c", "for i in range(500): print('line', i)"],
            ),
            on_stdout=broken_cb,
        )
        self.assertTrue(res.ok, f"Expected subprocess to survive broken callback, got: {res.returncode} {res.error}")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(len(res.stdout.splitlines()), 500)

    def test_cancel_event_stops_task_runner_prep_and_dock_batch(self) -> None:
        import sys
        import threading
        import time
        from carbondock.chemistry.ligand_prep import prepare_ligand_batch
        from carbondock.core.runner import TaskRunner, TaskSpec
        from carbondock.engines.base import DockingEngine, DockingJob, DockingOutcome

        # 1. TaskRunner terminates running subprocess promptly when cancelled
        cancel_ev = threading.Event()
        runner = TaskRunner(cancel_event=cancel_ev)
        spec = TaskSpec(name="sleep_test", command=[sys.executable, "-c", "import time; time.sleep(10)"])

        def _trigger_cancel() -> None:
            time.sleep(0.2)
            runner.cancel()

        t = threading.Thread(target=_trigger_cancel, daemon=True)
        t.start()
        t0 = time.monotonic()
        res = runner.run(spec)
        elapsed = time.monotonic() - t0
        t.join(timeout=2.0)
        self.assertFalse(res.ok)
        self.assertIn("Cancel", res.error or "")
        self.assertLess(elapsed, 4.0)

        # 2. prepare_ligand_batch respects cancel_event and skips remaining ligands
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            smi = tp / "a.smi"
            smi.write_text("CCO ethanol\n", encoding="utf-8")
            proj = Project(name="CancelPrep", location=tp)
            create_project_dirs(proj)
            ligs = [
                LigandItem(id="lig_1", name="L1", source_path=smi, format="smi", smiles="CCO"),
                LigandItem(id="lig_2", name="L2", source_path=smi, format="smi", smiles="CCC"),
            ]
            pre_cancelled = threading.Event()
            pre_cancelled.set()
            with patch("carbondock.chemistry.ligand_prep.prepare_ligand") as mock_prep:
                prepare_ligand_batch(ligs, project=proj, cancel_event=pre_cancelled)
                self.assertEqual(mock_prep.call_count, 0)

            # 3. DockingEngine.dock_batch stops immediately when cancel_event is set
            class _DummyEngine(DockingEngine):
                def __init__(self, ev: threading.Event) -> None:
                    self.cancel_event = ev
                    self.calls = 0

                def dock_job(self, job: DockingJob) -> DockingOutcome:
                    self.calls += 1
                    self.cancel_event.set()
                    return DockingOutcome(ligand_id=job.ligand.id, receptor_name="r", ok=True)

            ev = threading.Event()
            eng = _DummyEngine(ev)
            rec = Receptor(name="r", source_path=smi)
            from carbondock.core.models import DockingBox
            jobs = [DockingJob(ligand=l, receptor=rec, box=DockingBox(), output_dir=tp) for l in ligs]
            outcomes = eng.dock_batch(jobs)
            self.assertEqual(eng.calls, 1)
            self.assertEqual(len(outcomes), 1)

    def test_logging_setup_headless_idempotent_and_helpers(self) -> None:
        log_py = REPO_ROOT / "src" / "carbondock" / "core" / "logging_setup.py"
        tree = ast.parse(log_py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(alias.name.startswith("PySide6"))
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertFalse(node.module.startswith("PySide6"))

        buf = io.StringIO()
        logger = configure_terminal_logging("INFO", stream=buf)
        count_before = len([h for h in logger.handlers if getattr(h, "_carbondock_console", False)])
        self.assertEqual(count_before, 1)
        self.assertFalse(logger.propagate)

        # Calling again must not duplicate console handlers
        logger2 = configure_terminal_logging("DEBUG", stream=buf)
        count_after = len([h for h in logger2.handlers if getattr(h, "_carbondock_console", False)])
        self.assertEqual(count_after, 1)
        self.assertEqual(logger2.level, logging.DEBUG)

        # Env var overrides default when level=None
        with patch.dict(os.environ, {"CARBONDOCK_LOG_LEVEL": "WARNING"}, clear=False):
            logger3 = configure_terminal_logging(stream=buf)
            self.assertEqual(logger3.level, logging.WARNING)

        # Reset back to INFO and verify lifecycle helpers
        configure_terminal_logging("INFO", stream=buf)
        log_startup_environment(
            "1.2.0",
            mode="gui",
            fonts_loaded=["IBM Plex Sans", "IBM Plex Mono"],
            webengine_ok=False,
            webengine_error="offscreen mode",
        )
        log_project_event("created", name="demo", path=REPO_ROOT, project_id="proj-1")
        log_shutdown(0)

        out = buf.getvalue()
        self.assertIn("CarbonDock v1.2.0 starting", out)
        self.assertIn("IBM Plex Mono, IBM Plex Sans", out)
        self.assertIn("fallback mode (offscreen mode)", out)
        self.assertIn("Project created (name=demo, id=proj-1", out)
        self.assertIn("CarbonDock exiting (code=0).", out)

if __name__ == "__main__":
    unittest.main()
