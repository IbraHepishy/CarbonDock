---
name: test-suite-optimizer
description: >-
  Audit, name, consolidate, profile, and optimize CarbonDock's pytest suite
  (domain-based test naming, merging fragmented/phase-era tests, eliminating
  zombie Qt widget leaks, deduplicating heavy chemistry runs, and keeping
  pytest markers exact) while preserving scientific invariants and
  cross-platform CI parity. Use when adding, revising, or speeding up tests/.
---

# Test Suite Audit, Naming & Optimizer

Use this skill to keep CarbonDock's test suite expressively named by domain, consolidated, leak-free, fast, and scientifically rigorous across Linux, Windows, and macOS ARM64 (`macos-15`).

## Steps

1. **Run the static test naming, consolidation & hygiene audit**
   ```bash
   python3 .agents/skills/test-suite-optimizer/scripts/audit_tests.py
   ```
   Review:
   - Total files, test count, LOC, and any **phase-era filenames** (`test_phase*`, `test_pass*`).
   - Any **Qt-importing test files not named `test_gui_*.py`** (breaks clean `-m unit` / `-m gui` separation).
   - **Tiny fragmented files** (`<=2` tests) or **oversized grab-bags** (`>900` LOC).
   - `MainWindow(` instances lacking `deleteLater()`.
   - Heavy tool/fixture call counts (`prepare_receptor`, `prepare_ligand_batch`, `detect_and_rank_pockets`, `PLIPService`).
   - `tests/conftest.py` marker rule alignment (`"test_gui_" in node`).

2. **Profile real runtime bottlenecks**
   ```bash
   QT_QPA_PLATFORM=offscreen pytest --durations=30 -q
   ```
   Target budgets: fast unit suite (`pytest -m unit`) `<8s`; full offscreen suite `<110s` (with real `pdb2pqr` integration tests).

3. **Apply Naming, Consolidation & Optimization Rules**
   - **Expressive Domain Naming**:
     - Non-GUI modules: `test_<domain>.py` (e.g. `test_models_storage_cache.py`, `test_pose_audit_and_integrity.py`, `test_pipeline_and_cli.py`, `test_interactions_and_pymol.py`).
     - ALL Qt/PySide6 modules: `test_gui_<surface>.py` (e.g. `test_gui_theme_and_foundation.py`, `test_gui_workbench.py`, `test_gui_dual_mode_autopilot.py`).
     - Never create `test_phase*`, `test_pass*`, or `test_fix_*` files — add new tests directly into their matching domain module.
   - **Consolidation Hygiene**:
     - Combine related small modules (`<=2` tests) into cohesive domain files instead of scattering one-off test files.
     - Keep modules focused and readable (`~250-900` LOC); verify exact test count before and after any merge so zero tests are silently dropped.
   - **Eliminate Qt zombie widget leaks & simulate real events**:
     - For new interactive GUI tests, prefer **`pytest-qt`** (`qtbot.addWidget(...)`, `qtbot.mouseClick(...)`, `qtbot.keyClicks(...)`, `qtbot.waitSignal(...)`) so widgets clean up cleanly and async Qt signals never freeze the event loop.
     - For `unittest.TestCase` GUI tests, always pair `win.close()` with `win.deleteLater(); app.processEvents()`.
     - Keep the `autouse=True` `_cleanup_qt_top_level_widgets()` fixture in `tests/conftest.py` lazy-import-safe (check `"PySide6.QtWidgets" in sys.modules` *after* `yield` too).
   - **Deduplicate heavy chemistry & `MainWindow` runs**:
     - Use compact synthetic PDBs for plumbing/flag/CLI-chain tests; reserve full `4uwh.pdb` / `hFTase.pdb` runs for dedicated integration tests.
     - Never spin up a full `MainWindow` when a single widget (`ResultsTab`), pipeline helper, or AST regression check tests the invariant faster.
   - **Protect scientific & CI invariants**:
     - Preserve bond-order round-trips, 8-level identity, Pose Audit, `.resolve()` temp paths, `StructureInfo` residue assertions (never raw PDB numeric substrings), deterministic SQLite close, and Windows `.bat` stubs.
     - Use **`pytest-cov`** on demand only for scientific modules (`pytest -m unit --cov=carbondock.chemistry --cov=carbondock.analysis --cov=carbondock.core --cov-report=term-missing`), never as a global CI `%` gate.

4. **Verify after optimizing or reorganizing**
   - `QT_QPA_PLATFORM=offscreen pytest -m unit -q`
   - `QT_QPA_PLATFORM=offscreen pytest --durations=15 -q`
   - Run `graphify update .` and checkpoint findings in MemPalace (`bugs-and-fixes` or `architecture-decisions`).
