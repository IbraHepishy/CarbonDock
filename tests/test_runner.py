import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from carbondock.core.runner import BatchExecutor, TaskRunner, TaskSpec


class TestRunner(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
