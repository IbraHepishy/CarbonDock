"""Abstract docking engine interface and job/outcome models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from carbondock.core.models import DockingBox, LigandItem, PoseResult, Receptor


@dataclass
class DockingJob:
    ligand: LigandItem
    receptor: Receptor
    box: DockingBox
    output_dir: Path
    is_offtarget: bool = False
    score_only: bool = False


@dataclass
class DockingOutcome:
    ligand_id: str
    receptor_name: str
    ok: bool
    poses: list[PoseResult] = field(default_factory=list)
    raw_output_path: Path | None = None
    log_path: Path | None = None
    error: str | None = None


BatchProgressCallback = Callable[[int, int, DockingOutcome], None]


class DockingEngine(ABC):
    """Common interface for docking backends (Vina, AutoDock4, AutoDock4Zn)."""

    name: str = "base"

    @abstractmethod
    def dock_job(self, job: DockingJob) -> DockingOutcome:
        """Execute a single ligand-receptor docking (or scoring) job."""

    def dock_batch(
        self,
        jobs: list[DockingJob],
        max_workers: int = 1,
        skip_failed: bool = True,
        on_progress: BatchProgressCallback | None = None,
    ) -> list[DockingOutcome]:
        """Run a batch of docking jobs sequentially by default."""
        outcomes: list[DockingOutcome] = []
        total = len(jobs)
        cancel_ev = getattr(self, "cancel_event", None)
        for idx, job in enumerate(jobs, start=1):
            if cancel_ev is not None and cancel_ev.is_set():
                break
            outcome = self.dock_job(job)
            outcomes.append(outcome)
            if on_progress is not None:
                on_progress(idx, total, outcome)
            if not outcome.ok and not skip_failed:
                break
        return outcomes
