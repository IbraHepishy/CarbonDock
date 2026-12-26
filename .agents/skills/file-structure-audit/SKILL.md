---
name: file-structure-audit
description: >-
  Audit CarbonDock's file naming conventions, module boundaries, directory
  organization, god-file splits, headless GUI/core separation, inline
  stylesheet hotspots, and startup/runtime performance optimizations. Use
  before refactors, new UI passes, or releases when revising file structure,
  renaming modules, or diagnosing startup/UI slowdowns.
---

# File Structure, Naming & Performance Audit

Use this skill to keep CarbonDock's modules expressively named, cleanly organized, fast to start, and strictly separated between headless scientific code and PySide6 presentation.

## Steps

1. **Run the static structure, naming & startup audit script**
   ```bash
   python3 .agents/skills/file-structure-audit/scripts/audit_structure.py
   ```
   Inspect:
   - **Naming anti-patterns**: vague bucket filenames (`utils.py`, `helpers.py`, `misc.py`, `analytics.py`, `common.py`), legacy `*_tab.py` views inside `gui/`, or `phase*`/`pass*` source filenames.
   - **LOC tiers**: `>=900` LOC = `SPLIT` candidate; `600-899` LOC = `REVIEW`.
   - **Headless boundary leaks**: zero `PySide6` imports inside `src/carbondock/{core,chemistry,engines,analysis}/`.
   - **Inline styling hotspots**: `.setStyleSheet(` calls under `src/carbondock/gui/` outside `theme.py`.
   - **Eager startup widgets**: secondary dialog widgets constructed eagerly inside `MainWindow.__init__`.

2. **Check dependency & mock coupling via `graphify` before renaming or splitting**
   - `graphify outline FILE`
   - `graphify importers FILE`
   - `graphify callers NAME`
   Confirm whether tests use `unittest.mock.patch(...)` against symbols in the file; preserve backward-compatible class aliases and `__all__` exports when renaming or splitting.

3. **Apply CarbonDock Naming, Organization & Performance Patterns**
   - **Naming Conventions**:
     - Use descriptive domain-noun `snake_case` names describing *what the module does* (e.g. `ifp_heatmap.py`, never `analytics.py`).
     - GUI views: `*_panel.py` for persistent/embedded panels (`results_panel.py`, `settings_panel.py`, `evidence_panel.py`, `sar_panel.py`), `*_dialog.py` for modals (`about_dialog.py`, `environment_dialog.py`, `medchem_filter_dialog.py`), `*_2d*.py` / `viewer_3d.py` for visualizations (`molecule_2d_preview.py`, `viewer_3d.py`).
     - Wizard steps: `gui/steps/stepN_<domain>.py`.
     - Docking engines: `engines/<engine>_engine.py` (one module per engine: `vina_engine.py`, `smina_engine.py`, `gnina_engine.py`, `ad4_engine.py`).
   - **Directory Organization**:
     - Split by **cohesive responsibility** (orchestration vs. dialogs vs. I/O vs. view panels), never into fragmented micro-files of tightly coupled helpers.
     - Keep zero scientific algorithms inside `src/carbondock/gui/`.
     - Pair structural splits with the feature pass that touches them (e.g. extract `export_dialog.py` during Pass 3D).
   - **Performance Optimizations**:
     - **Lazy-initialize** secondary dialogs (`SettingsTab`, `_EnvironmentTab`, export previews) via `@property` getters on first open rather than inside `MainWindow.__init__`.
     - Keep `apply_theme(..., force=False)` idempotent so startup does not re-parse QSS twice.
     - Use `StructureInfo.from_cache()` in GUI views to avoid redundant PDB/mmCIF reparsing.
     - Eliminate inline `.setStyleSheet()` and hardcoded hex colors outside `theme.py` / `icons.py`; use semantic QSS properties (`role`, `surface`, `status`, `mono`, `pill`).

4. **Verify after any rename, split, or optimization**
   - Run `graphify update .`.
   - Run targeted tests for all importers (`graphify tests NAME`).
   - Checkpoint architectural decisions in MemPalace (`architecture-decisions`).
