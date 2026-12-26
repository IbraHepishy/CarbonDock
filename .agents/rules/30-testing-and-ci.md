---
trigger: glob
globs: "tests/**"
---

# Testing & Cross-Platform CI Rules

- **Test Organization**: Run with `pytest` + `pytest-qt` (`qt_api = "pyside6"`) and keep test layers distinct: unit tests, integration tests, GUI tests (`QT_QPA_PLATFORM=offscreen`, prefer `qtbot.addWidget` / `mouseClick` / `keyClicks` / `waitSignal` for new interactive widget tests), scientific regression tests (crystal redocking, bond-order round-trip, Pose Audit, PoseBusters), and standalone scripts under `benchmarks/`.
- **Static Quality Gates**: Run `ruff check src/ tests/` (`E4, E7, E9, F, B023` catching undefined names, duplicate/unused imports, and closure bugs) and `pyright` (`typeCheckingMode = "basic"` over `src/carbondock`) before commits and in Linux CI. Always declare `__all__` on re-export facade modules so `ruff --fix` (`F401`) never strips intentional re-exports. Use `pytest-cov` strictly on demand to audit `core`/`chemistry`/`analysis` coverage — never enforce a global CI `%` threshold across GUI boilerplate.
- **Markers & Determinism**: Mark optional live-network tests with `@pytest.mark.network` and mock external HTTP calls (RCSB, AlphaFold, PubChem) by default. Fix random seeds wherever conformer generation or docking is exercised.
- **Regression-First Bug Fixes**: Every bug fix under `core/`, `chemistry/`, `engines/`, or `analysis/` must add a regression test reproducing the original failure mode.
- **Cross-Platform CI Parity** (`ubuntu-latest`, `windows-latest`, `macos-15` ARM64):
  - Always compare temporary filesystem paths with `.resolve()` (handles Windows `RUNNER~1` 8.3 short paths and macOS `/private/var` symlinks).
  - Use `Path(...).as_posix()` when asserting serialized/script paths across OSes.
  - On Windows, prefer `Library\bin` over `Scripts` when resolving Conda native binaries (`paths.py`) and use `.bat` stubs rather than Unix shebang scripts in tests.
  - Close SQLite connections deterministically via context managers (`@contextmanager _connect()`) to avoid Windows `WinError 32` file locks.
  - Use `TemporaryDirectory(ignore_cleanup_errors=True)` when tests spawn detached background processes holding log files.
  - Never assert residue presence/absence with raw substring checks (`assertIn("701", pdb_text)` / `assertNotIn("702", pdb_text)`) on PDB text — coordinates (e.g. `0.702`) or `COMPND` temp paths vary across OSes and Open Babel versions. Always parse with `StructureInfo` and assert against `residue_key` tuples.
  - Keep macOS CI pinned to `macos-15` (Apple Silicon ARM64 Sequoia) rather than `macos-latest`.
