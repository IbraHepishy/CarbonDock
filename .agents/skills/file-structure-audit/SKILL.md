---
name: file-structure-audit
description: >-
  Audit CarbonDock's module boundaries, file sizes (god-file splits), headless
  GUI/core separation, inline stylesheet hotspots, eager MainWindow startup
  cost, and phase-splitting strategy. Use before refactors, new UI passes, or
  releases when revising file structure or diagnosing startup/UI slowdowns.
---

# File Structure & Architecture Audit

Use this skill to evaluate whether CarbonDock's files and phase splits remain cohesive, fast to load, and cleanly separated between headless scientific code and PySide6 presentation.

## Steps

1. **Run the static structure audit script**
   ```bash
   python3 .agents/skills/file-structure-audit/scripts/audit_structure.py
   ```
   Inspect:
   - **LOC tiers**: `>=900` LOC = `SPLIT` candidate; `600-899` LOC = `REVIEW`.
   - **Headless boundary leaks**: zero `PySide6` imports permitted inside `src/carbondock/{core,chemistry,engines,analysis}/`.
   - **Inline styling hotspots**: `.setStyleSheet(` calls under `src/carbondock/gui/` outside `theme.py`.
   - **Eager startup widgets**: dialog or secondary widgets constructed eagerly in `MainWindow.__init__` instead of lazily on first open.

2. **Check dependency & mock coupling via `graphify` before proposing splits**
   - `graphify outline FILE`
   - `graphify importers FILE`
   - `graphify callers NAME`
   Confirm whether tests use `unittest.mock.patch(...)` against symbols in the file being split; preserve backward-compatible re-exports and `__all__` when extracting submodules.

3. **Apply CarbonDock splitting guidelines**
   - Split by **cohesive responsibility** (orchestration vs. dialogs vs. I/O vs. view panels), never into fragmented micro-files of tightly coupled helpers.
   - Keep zero scientific algorithms inside `src/carbondock/gui/`.
   - Prefer **lazy instantiation** for secondary dialogs (`SettingsTab`, `_EnvironmentTab`, export previews) and single-pass `apply_theme()` during startup.
   - When planning multi-step work, pair each structural split with the feature pass that touches it (e.g. extract `export_dialog.py` inside Pass 3D rather than as an unrelated churn commit).

4. **Verify after any structural split**
   - Run `graphify update .`.
   - Run targeted tests for all importers (`graphify tests NAME`).
   - Checkpoint architectural decisions in MemPalace (`architecture-decisions`).
