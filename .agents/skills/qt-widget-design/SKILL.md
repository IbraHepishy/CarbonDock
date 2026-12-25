---
name: qt-widget-design
description: >-
  Build or refactor PySide6 GUI panels for CarbonDock's Start Lobby, Basic
  (Autopilot), and Advanced (8-Step Workbench) modes while preserving theme
  tokens, objectName discipline, thread safety, and offline 3Dmol.js
  compatibility. Use when editing anything under src/carbondock/gui/.
---

# CarbonDock PySide6 Widget Design Checklist

## 1. Visual Styling & Theme Parity
- Import palette tokens from `src/carbondock/gui/theme.py` via `get_palette(theme)` (e.g., `p["surface_bg"]`).
- Never hardcode inline hex colors for surfaces, text, or borders.
- Implement `apply_theme(theme: str)` on custom panels and test both **Light** and **Dark** themes.

## 2. Deterministic Targeting (`objectName`)
- Give every interactive widget (buttons, toggles, combo boxes, inputs, tables, stacked pages) a descriptive, unique `objectName`:
  - `header_mode_toggle`, `lobby_btn_new_project`, `basic_preset_selector`, `step3_btn_fetch_pdb`, `viewer3d_btn_pymol`.
- Required so `pyside6-mcp` and `pytest-qt` can inspect and drive UI states reliably.

## 3. Threading & Signal Safety
- Never run docking, RDKit prep, PLIP/ProLIF, or network I/O on the Qt main thread.
- Route background tasks through `src/carbondock/gui/workers.py` with cancellation hooks.
- **Do NOT put Python `Enum` objects inside `Signal(list)`**—pass primitives, strings, or dataclasses to prevent Qt coercion errors.

## 4. Dual-UI & 3D Viewer Rules
- Keep scientific logic out of `gui/`; read/write settings through service APIs and `ParameterTracker`.
- Store UI-only prefs in `QSettings`/`config.json`; never let global defaults overwrite project manifests.
- `gui/viewer_3d.py` (`Embedded3DViewerWidget`):
  - Keep bundled `data/3Dmol-min.js` loaded via `<script src="3Dmol-min.js">` + `QUrl.fromLocalFile` `baseUrl`.
  - Preserve ABI-safe `_load_qwebengineview_cls()` and offscreen / `Open 3D in Browser` fallback.
  - Always visible in Step 8 Advanced Mode; toggleable in Basic Autopilot.

## Verification
1. Offscreen GUI tests:
   ```bash
   QT_QPA_PLATFORM=offscreen pytest tests/test_gui.py tests/test_phase2a_core.py -v
   ```
2. Visual verification: run `/ui-verify` to inspect Light & Dark renders and check for clipped/overlapping controls or Qt warnings.
