---
name: qt-widget-design
description: >-
  Build or refactor PySide6 GUI panels for CarbonDock's Start Lobby, Basic
  (Autopilot), Advanced (8-Step Workbench), RightMolecularInspector, Results
  Analysis, and ActivityLogBar while preserving docs/DESIGN.md tokens,
  SelectionStore sync, ThemedIconEngine, objectName discipline, thread safety,
  and bundled 3Dmol.js compatibility. Use when editing src/carbondock/gui/.
---

# CarbonDock PySide6 Widget Design Checklist

## 1. Visual Styling, Icons & Copy Discipline
- Follow [docs/DESIGN.md](../../../docs/DESIGN.md) tokens via `gui/theme.py` (`get_palette(theme)` — Pine-Emerald `#167E73` Light / `#26B8A8` Dark). Never hardcode inline hex colors for surfaces, text, or borders.
- Load monochrome icons via `ThemedIconEngine` (`gui/icons.py`) so icons repaint automatically from `QApplication.palette()`; explicitly bypass fixed-color brand assets (`carbondock_icon.png`, `pymol.svg`).
- Implement `apply_theme(theme: str)` on custom panels and verify both **Light** and **Dark** themes.
- **No `"offline"` clutter in visible UI strings** (labels, titles, tooltips) — local-first capability is implicit.

## 2. Shared Selection & Context-Aware Inspector Contract
- Use `SelectionStore` (`gui/selection_store.py`) to synchronize selected ligand, pose, residue, chain, and pocket across tables, `RightMolecularInspector`, and SAR charts without piling signal plumbing into `main_window.py`.
- `RightMolecularInspector` (`gui/right_inspector.py`, `3D` top / `2D` bottom) adapts by active Advanced step:
  - Step 3 (Receptor): 3D protein only + 2D sequence viewer only.
  - Steps 4–5 (Ligands / Prep): 3D conformer + 2D Kekulé structure.
  - Step 6 (Pocket & Box): 3D box/pocket + 2D pocket-residue diagram.
  - Step 8 (Results): 3D active pose with labeled PLIP/ProLIF interactions + 2D LigPlot-style PLIP/ProLIF diagram (toggleable with 6-Dim Evidence Profile).
- Keep Step 8 organized into 3 sub-tabs: `Docking & Poses`, `SAR & MedChem`, and `Exports & Reproducibility`.

## 3. Source-Tagged Activity Log & Deterministic Targeting
- Route log messages through `ActivityLogBar.append_log(level, message, source=...)` using canonical sources (`App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`).
- Give every interactive widget a unique, descriptive `objectName` (e.g., `lobby_mode_basic`, `lobby_footer_tutorial`, `log_chip_vina`, `results_panel_sar`, `inspector_2d_stack`) for `pyside6-mcp` and `pytest-qt`.

## 4. Threading, Signals & 3Dmol.js Safety
- Never run docking, RDKit prep, PLIP/ProLIF, or network I/O on the Qt main thread — use `gui/workers.py` with cancellation hooks.
- **Never put Python `Enum` objects inside `Signal(list)`** — pass primitives, strings, or dataclasses.
- Keep `gui/viewer_3d.py` (`Embedded3DViewerWidget`) loading bundled `data/3Dmol-min.js` via `<script src="3Dmol-min.js">` + `QUrl.fromLocalFile` `baseUrl`, preserving ABI-safe `_load_qwebengineview_cls()`, offscreen fallback, and `Open 3D in Browser`.
- Always visible in Advanced Mode; toggleable (hidden by default) in Basic Autopilot.

## Verification
```bash
QT_QPA_PLATFORM=offscreen pytest tests/test_gui_theme_and_foundation.py tests/test_gui_workbench.py tests/test_gui_dual_mode_autopilot.py -v
```
Then visually verify Light & Dark renders via `/ui-verify`.
