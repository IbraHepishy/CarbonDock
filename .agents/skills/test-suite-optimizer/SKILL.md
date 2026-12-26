---
name: test-suite-optimizer
description: >-
  Audit, profile, deduplicate, and optimize CarbonDock's pytest suite (slowest
  tests, zombie Qt widget leaks, phase-era test sprawl, repeated heavy chemistry
  runs, and pytest marker coverage) while preserving scientific invariants and
  cross-platform CI parity. Use when tests slow down or when revising tests/.
---

# Test Suite Audit & Optimizer

Use this skill to keep CarbonDock's test suite fast, domain-organized, leak-free, and scientifically rigorous across Linux, Windows, and macOS ARM64 (`macos-15`).

## Steps

1. **Run the static test inventory & hygiene audit**
   ```bash
   python3 .agents/skills/test-suite-optimizer/scripts/audit_tests.py
   ```
   Review:
   - Total files, test count, LOC, and phase-era filenames (`test_phase*`, `test_pass*`).
   - Files importing `PySide6` or constructing `MainWindow(` without `deleteLater()`.
   - Heavy chemistry/external-tool call counts (`prepare_receptor`, `prepare_ligand_batch`, `detect_and_rank_pockets`, `PLIPService`).
   - `tests/conftest.py` marker gaps (every Qt-importing file should be classified as `gui`).

2. **Profile real runtime bottlenecks**
   ```bash
   QT_QPA_PLATFORM=offscreen pytest --durations=30 -q
   ```
   Target budgets: fast unit suite (`pytest -m unit`) `<8s`; full offscreen suite `<60s`.

3. **Apply optimization checklist (never drop unique invariants)**
   - **Eliminate Qt zombie widget leaks**: `win.close()` hides without destroying C++ widgets. Wrap `MainWindow` / heavy widget creation in a `conftest.py` factory fixture that calls `widget.close(); widget.deleteLater(); app.processEvents()` in teardown so `app.setStyleSheet()` never suffers O(N^2) repolishing.
   - **Deduplicate heavy chemistry runs**: Use minimal synthetic PDBs for plumbing/flag/logging tests; keep one real holo (`4uwh.pdb`) and one real metalloprotein (`hftase`) integration test.
   - **Fix `conftest.py` auto-markers**: Mark every Qt-importing module/test as `gui` and real-binary/external-tool tests as `integration`.
   - **Consolidate phase-era sprawl**: Merge `test_phase*` / `test_pass*` files into domain-named modules (`test_gui_*`, `test_pockets.py`, `test_pose_audit.py`, `test_storage_cache.py`, `test_cli_workflow.py`) while preserving every unique assertion.
   - **Protect scientific & CI invariants**: Keep bond-order preservation, 8-level identity, Pose Audit, `.resolve()` temp-path comparisons, `StructureInfo` residue assertions (never raw PDB numeric substrings), deterministic SQLite close, and Windows `.bat` stubs intact.

4. **Verify after optimizing**
   - `QT_QPA_PLATFORM=offscreen pytest -m unit -q`
   - `QT_QPA_PLATFORM=offscreen pytest --durations=15 -q`
   - Run `graphify update .` and checkpoint findings in MemPalace (`bugs-and-fixes` or `publication-benchmarks`).
