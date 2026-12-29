"""Thread-safe PySide6 worker utilities using QRunnable and Qt Signals."""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Signal, Slot


class WorkerSignals(QObject):
    """Qt signals emitted by background QRunnable workers."""

    started = Signal(str)
    progress = Signal(int, int, str)
    log = Signal(str, str)  # (level, message)
    finished = Signal(object)
    error = Signal(str)


class FunctionWorker(QRunnable):
    """Execute a Python callable on QThreadPool and marshal results via Qt signals."""

    def __init__(
        self,
        name: str,
        fn: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__()
        self.name = name
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()
        # Prevent C++/Qt from destroying the QRunnable before queued signals deliver.
        self.setAutoDelete(False)

    @Slot()
    def run(self) -> None:
        self.signals.started.emit(self.name)
        try:
            result = self.fn(*self.args, **self.kwargs)
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}")
        else:
            self.signals.finished.emit(result)
