---
trigger: glob
globs: "src/carbondock/gui/**"
---

# PySide6 GUI & Dual-UI Rules

- **Canonical Design System (`docs/DESIGN.md`)**: Style pure-Python PySide6 widgets strictly via centralized QSS tokens and semantic property selectors in `gui/theme.py` (`get_palette(...)`) — **Pine-Emerald Green (`#167E73` Light / `#26B8A8` Dark)** on quiet neutral slate (`#F1F4F7`) or deep charcoal-graphite (`#111315`), **Ligand Amber (`#FAB017` / `#D97706`)** for warnings/`Review Required`, **Pocket Sky-Blue (`#3EAEDE` / `#0369A1`)** for info/pocket cues, and `#0F1419` 3D viewport stage. Never hardcode inline hex colors outside `theme.py`/`icons.py`, avoid inline `.setStyleSheet()` calls, and maintain full Light & Dark parity.
- **Modern Native Craft (Anti-AI-Slop)**: Follow `modern-desktop-ui` and `docs/DESIGN.md` — IBM Plex Sans + IBM Plex Mono (tabular right-aligned numerics), `4/8px` spacing grid, flat hairline dividers (no gradient hero banners or nested card-inside-card boxes), and palette-reactive SVG icons via `ThemedIconEngine` (bypassing fixed-color assets `carbondock_icon.png` / `pymol.svg`; zero mixed emoji/unicode arrows).
- **Start Lobby & Dual-UI Anatomy**:
  - **Start Lobby (`gui/start_lobby.py`)**: Compact **`Basic | Advanced`** mode selector at the **very top**, clean 2-column New/Open/Recent middle, and dismissible **Tutorials / `1M17` Guided Example** footer strip separated at the **very bottom** (never under Open/Create Project controls).
  - **Basic (Autopilot)**: Calm 3-screen bench-chemist workflow; 3D+2D inspector hidden by default and toggleable.
  - **Advanced (Workbench)**: 8-step `StepperRail`, persistent context-aware right inspector (`bottom-in-lateral`: **3D top / 2D bottom** — Step 3: 3D protein + 2D sequence; Steps 4–5: 3D conformer + 2D Kekulé; Step 6: 3D box/pocket + 2D pocket-residue diagram; Step 8: labeled 3D + 2D PLIP/ProLIF), and 3-page Step 8 (`Docking & Poses`, `SAR & MedChem`, `Exports & Reproducibility`).
- **Multi-App Filterable Activity Log (`gui/activity_log.py`)**: Emit source-tagged `LogEntry` records (`App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`) with independent show/hide chips, live counts, severity toggles, search, clear, and export.
- **Clean UI Copy**: Omit `"offline"` from visible UI labels, titles, and tooltips (local-first execution remains implicit). Never use `"Pre-MD"` or `"High Confidence"` (use **High Pose Agreement**).
- **Shared Selection Bus & Thread Safety**: Route cross-panel ligand/pose/residue/pocket selection through `SelectionStore` (`gui/selection_store.py`). Keep scientific logic out of `gui/`, run heavy work via `gui/workers.py` with cancellation, never pass Python `Enum` instances inside `Signal(list)`, and assign unique descriptive `objectName` attributes to every interactive widget.
- **Embedded `3Dmol.js` (`gui/viewer_3d.py`)**: Load bundled `src/carbondock/data/3Dmol-min.js` via `<script src="3Dmol-min.js">` + `QUrl.fromLocalFile` `baseUrl` (never inline into a `data:` URL). Preserve ABI-safe `_load_qwebengineview_cls()`, `QT_QPA_PLATFORM=offscreen` fallback, and `Open 3D in Browser`.
- **Preferences vs. Project State & Visual Verification**: Store only UI prefs/defaults in `QSettings`/`config.json`; scientific run parameters live in `<project>.cdock` / `project.carbondock.json`. Verify changes with `/ui-verify` across Light & Dark themes at `1440×900` and `1280×720`.
