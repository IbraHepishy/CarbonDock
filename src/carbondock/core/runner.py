"""Thread-safe subprocess and batch task execution (no os.chdir)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Callable


@dataclass
class TaskSpec:
    name: str
    command: list[str] | None = None
    callable_fn: Callable[..., Any] | None = None
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)
    cwd: Path | str | None = None
    env: dict[str, str] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskResult:
    name: str
    returncode: int
    stdout: str = ""
    stderr: str = ""
    value: Any = None
    error: str | None = None
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and self.error is None


OutputCallback = Callable[[str, str], None]  # (task_name, line)
ProgressCallback = Callable[[int, int, TaskResult], None]


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    """Terminate a subprocess (and its POSIX process group) promptly."""
    if proc.poll() is not None:
        return
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:
        try:
            proc.terminate()
        except OSError:
            return
    try:
        proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        try:
            if os.name != "nt":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass


class TaskRunner:
    """Execute a single TaskSpec (subprocess or callable) with cooperative cancellation."""

    def __init__(self, cancel_event: threading.Event | None = None) -> None:
        self.cancel_event = cancel_event or threading.Event()
        self._lock = threading.Lock()
        self._active_procs: list[subprocess.Popen[str]] = []

    def cancel(self) -> None:
        """Signal cancellation and terminate any active subprocesses immediately."""
        self.cancel_event.set()
        with self._lock:
            procs = list(self._active_procs)
        for proc in procs:
            _terminate_process(proc)

    def run(
        self,
        spec: TaskSpec,
        on_stdout: OutputCallback | None = None,
        on_stderr: OutputCallback | None = None,
    ) -> TaskResult:
        """Run either an external command or a Python callable."""
        start = time.monotonic()
        if self.cancel_event.is_set():
            return TaskResult(name=spec.name, returncode=-1, error="Cancelled before start")

        if spec.command is not None and spec.callable_fn is not None:
            raise ValueError(f"TaskSpec '{spec.name}' cannot define both command and callable_fn")
        if spec.command is None and spec.callable_fn is None:
            raise ValueError(f"TaskSpec '{spec.name}' must define either command or callable_fn")

        if spec.callable_fn is not None:
            return self._run_callable(spec, start)
        return self._run_subprocess(spec, start, on_stdout=on_stdout, on_stderr=on_stderr)

    def _run_callable(self, spec: TaskSpec, start: float) -> TaskResult:
        assert spec.callable_fn is not None
        try:
            value = spec.callable_fn(*spec.args, **spec.kwargs)
            return TaskResult(
                name=spec.name,
                returncode=0,
                value=value,
                duration_s=time.monotonic() - start,
            )
        except Exception as exc:  # noqa: BLE001
            return TaskResult(
                name=spec.name,
                returncode=1,
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}",
                duration_s=time.monotonic() - start,
            )

    def _run_subprocess(
        self,
        spec: TaskSpec,
        start: float,
        on_stdout: OutputCallback | None,
        on_stderr: OutputCallback | None,
    ) -> TaskResult:
        assert spec.command is not None
        cwd = str(spec.cwd) if spec.cwd is not None else None
        stdout_lines: list[str] = []
        stderr_lines: list[str] = []

        popen_kwargs: dict[str, Any] = {
            "cwd": cwd,
            "env": spec.env,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            popen_kwargs["start_new_session"] = True

        try:
            proc = subprocess.Popen(spec.command, **popen_kwargs)
        except OSError as exc:
            return TaskResult(
                name=spec.name,
                returncode=-1,
                error=f"Failed to start command {spec.command!r}: {exc}",
                duration_s=time.monotonic() - start,
            )

        with self._lock:
            self._active_procs.append(proc)

        def _drain(stream: Any, bucket: list[str], cb: OutputCallback | None) -> None:
            if stream is None:
                return
            try:
                for line in iter(stream.readline, ""):
                    bucket.append(line)
                    if cb is not None:
                        try:
                            cb(spec.name, line)
                        except Exception:  # noqa: BLE001
                            pass
            finally:
                stream.close()

        t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_lines, on_stdout), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_lines, on_stderr), daemon=True)
        t_out.start()
        t_err.start()

        try:
            while proc.poll() is None:
                if self.cancel_event.is_set():
                    _terminate_process(proc)
                    break
                time.sleep(0.05)

            returncode = proc.wait()
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)
        finally:
            with self._lock:
                if proc in self._active_procs:
                    self._active_procs.remove(proc)

        err_msg: str | None = None
        if self.cancel_event.is_set():
            err_msg = "Cancelled"
            if returncode == 0:
                returncode = -1
        elif returncode != 0:
            err_msg = f"Process exited with code {returncode}"

        return TaskResult(
            name=spec.name,
            returncode=returncode,
            stdout="".join(stdout_lines),
            stderr="".join(stderr_lines),
            error=err_msg,
            duration_s=time.monotonic() - start,
        )


class BatchExecutor:
    """Run a list of TaskSpecs sequentially or concurrently with fault isolation."""

    def __init__(
        self,
        max_workers: int = 1,
        skip_failed: bool = True,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.max_workers = max(1, max_workers)
        self.skip_failed = skip_failed
        self.runner = TaskRunner(cancel_event=cancel_event)

    def cancel(self) -> None:
        self.runner.cancel()

    def run_all(
        self,
        tasks: list[TaskSpec],
        on_progress: ProgressCallback | None = None,
        on_stdout: OutputCallback | None = None,
        on_stderr: OutputCallback | None = None,
    ) -> list[TaskResult]:
        total = len(tasks)
        if total == 0:
            return []

        if self.max_workers == 1:
            results: list[TaskResult] = []
            for idx, spec in enumerate(tasks, start=1):
                res = self.runner.run(spec, on_stdout=on_stdout, on_stderr=on_stderr)
                results.append(res)
                if on_progress is not None:
                    on_progress(idx, total, res)
                if not res.ok and not self.skip_failed:
                    break
                if self.runner.cancel_event.is_set():
                    break
            return results

        ordered: list[TaskResult | None] = [None] * total
        completed = 0
        lock = threading.Lock()

        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            future_map = {
                pool.submit(self.runner.run, spec, on_stdout, on_stderr): idx
                for idx, spec in enumerate(tasks)
            }
            for fut in as_completed(future_map):
                idx = future_map[fut]
                res = fut.result()
                ordered[idx] = res
                with lock:
                    completed += 1
                    count = completed
                if on_progress is not None:
                    on_progress(count, total, res)
                if not res.ok and not self.skip_failed:
                    self.cancel()

        return [r for r in ordered if r is not None]
