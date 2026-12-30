"""Shared pytest configuration, fixtures, and automatic test markers for CarbonDock."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Always run Qt tests headless in pytest unless the caller explicitly overrides QT_QPA_PLATFORM.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_INTEGRATION_KEYWORDS: tuple[str, ...] = (
    "prepare_ligand_batch",
    "standardize_salt",
    "prepare_pdb_receptor",
    "prepare_zinc_receptor",
    "curation_and_health",
    "headless_workflow",
    "cli_inspect_and_prep",
    "plip_service",
    "auto_detect",
    "subprocess_helper",
    "bond_order_preserved",
    "pykvfinder_heavy_atom_strip",
    "pymol_env_scrubbing",
    "dimorphite_protonation",
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Auto-classify tests into gui, integration, or unit when not explicitly marked."""
    explicit_markers = {"unit", "gui", "integration", "benchmark"}
    for item in items:
        existing = {m.name for m in item.iter_markers()}
        if existing & explicit_markers:
            continue
        node = item.nodeid.lower()
        if "test_gui_" in node:
            item.add_marker(pytest.mark.gui)
        elif any(kw in node for kw in _INTEGRATION_KEYWORDS):
            item.add_marker(pytest.mark.integration)
        else:
            item.add_marker(pytest.mark.unit)


@pytest.fixture(autouse=True)
def _cleanup_qt_top_level_widgets():
    """Close and deleteLater any Qt top-level widgets leaked by a test (handles lazy PySide6 imports)."""
    import gc
    import sys

    before: set[object] = set()
    if "PySide6.QtWidgets" in sys.modules:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            before = set(app.topLevelWidgets())
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    for w in list(app.topLevelWidgets()):
        if w not in before:
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Return the CarbonDock repository root path."""
    return Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def fixtures_dir(repo_root: Path) -> Path:
    """Return the compact tests/fixtures/ directory."""
    return repo_root / "tests" / "fixtures"


@pytest.fixture(scope="session")
def datasets_dir(repo_root: Path) -> Path:
    """Return the deduplicated docs/tutorials/datasets/ directory."""
    return repo_root / "docs" / "tutorials" / "datasets"


@pytest.fixture(scope="session")
def sample_4uwh_pdb(datasets_dir: Path) -> Path:
    """Return the tutorial 4uwh.pdb path (skipping if missing)."""
    pdb_path = datasets_dir / "4uwh.pdb"
    if not pdb_path.is_file():
        pytest.skip(f"Tutorial fixture not found: {pdb_path}")
    return pdb_path


@pytest.fixture(scope="session")
def qapp():
    """Provide a shared offscreen QApplication instance (skips if PySide6 unavailable)."""
    PySide6 = pytest.importorskip("PySide6")  # noqa: F841
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def temp_project(tmp_path: Path):
    """Create a fresh initialized CarbonDock Project inside pytest's tmp_path."""
    from carbondock.core.models import DockingProgram, Project
    from carbondock.core.project_io import create_project_dirs

    proj = Project(
        name="PytestProject",
        location=tmp_path,
        program=DockingProgram.VINA,
    )
    create_project_dirs(proj, rename_existing=False)
    return proj
