# ADR 0004: Pass #3 Precision Workbench UI, Context-Aware 3D+2D Inspector & Per-App Log

- **Status**: Accepted (Implementation scheduled in Pass #3A–3E)
- **Date**: 2026-12-26
- **Design Reference**: [docs/DESIGN.md](../DESIGN.md) & Stitch project `10185908317240885137`

## Context
CarbonDock v1.2.0 unified docking orchestration (`core/pipeline.py`) and dual GUI entry points (`StartLobbyWidget` + `BasicAutopilotWidget` + 8-step Advanced Workbench), but its GUI carried visual debt:
- 57 inline `.setStyleSheet()` calls and 34 hardcoded hex colors outside `gui/theme.py`.
- Oversized gradient hero banner and stacked rounded cards in Start Lobby.
- Results Analysis buried 3D/2D viewers, SAR charts, and exports inside nested controls instead of giving tables and visual inspectors clear vertical height.
- `ActivityLogBar` mixed messages from all engines/tools into one flat stream without per-app filtering.
- Visible UI strings repeated the word `"Offline"` even though local execution is already CarbonDock's baseline.

## Decision
1. **Pine-Emerald Brand System (`docs/DESIGN.md`):**
   - Adopt exact logo green (`#167E73` Light / `#26B8A8` Dark) on quiet neutral slate / charcoal-graphite surfaces, with Ligand Amber (`#FAB017` / `#D97706`) and Pocket Sky-Blue (`#3EAEDE` / `#0369A1`).
   - Standardize typography on IBM Plex Sans + IBM Plex Mono (tabular numerals) with system fallbacks.
2. **Optimized Start Lobby Hierarchy:**
   - Place the `Basic | Advanced` GUI mode selector at the **very top** (compact segmented control).
   - Keep New Project / Open Folder / searchable Recent Projects in the clean middle 2-column region.
   - Separate Tutorials / Guided Example (`1M17` EGFR Redocking) into a full-width dismissible footer strip at the **very bottom**.
3. **AMDockVS-Inspired Qt Shell Primitives (Keeping Dual-UI Niche):**
   - **`SelectionStore`** (`gui/selection_store.py`): single shared signal bus keeping selected ligand, pose, residue, chain, and pocket synchronized across tables, 3Dmol.js, 2D panels, and SAR charts.
   - **`ThemedIconEngine`** (`gui/icons.py`): custom `QIconEngine` tinting monochrome SVGs from `QApplication.palette()` at paint time (explicitly bypassing fixed-color assets such as `carbondock_icon.png` and `pymol.svg`).
   - Keep CarbonDock's **Dual-UI** (do NOT replace Basic Autopilot with a free-floating IDE dock shell) and keep **bundled `3Dmol.js` + external PyMOL** rather than embedded PyMOL.
4. **Persistent Context-Aware Right Inspector (`gui/right_inspector.py`):**
   - `bottom-in-lateral` vertical split (`3D` top / `2D` bottom) across all Advanced steps so central tables keep full vertical height:
     - Step 3 (Receptor): 3D protein only + 2D sequence viewer only.
     - Steps 4–5 (Ligands / Prep): 3D conformer + 2D Kekulé structure.
     - Step 6 (Pocket & Box): 3D box/pocket highlight + 2D pocket-residue diagram.
     - Step 8 (Results): 3D active pose with labeled PLIP/ProLIF interactions + 2D LigPlot-style PLIP/ProLIF interaction diagram (toggleable with 6-Dim Evidence Profile).
5. **3-Page Results Analysis (vs. 9th Stepper Step):**
   - Keep the workflow rail at 8 steps. Organize Step 8 into 3 sub-tabs: **`Docking & Poses`**, **`SAR & MedChem`**, and **`Exports & Reproducibility`**.
6. **Multi-App Filterable Activity Log (`gui/activity_log.py`):**
   - Store structured `LogEntry(timestamp, level, source, message)` records tagged by tool (`App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`) with independent show/hide chips, live counts, severity filters, search, auto-scroll, clear, and export.
7. **Clean UI Copy:**
   - Remove `"offline"` from visible UI labels, titles, and tooltips (local-first architecture stays unchanged).
8. **Structured Terminal Startup & Lifecycle Diagnostics (`core/logging_setup.py`):**
   - Emit concise, timestamped, `CARBONDOCK_LOG_LEVEL`-controlled diagnostics to the terminal (CarbonDock/Python/OS/CPU/Qt/WebEngine probe, discovered engines & plugins, startup timings, project open/switch/close, pipeline duration/cache hits, and clean shutdown) with zero duplicate handlers for easier user debugging.

## Consequences
- Eliminates inline QSS drift and manual icon repaint boilerplate.
- Centralizes visual selection across 2D, 3D, and tabular panels without growing `main_window.py`.
- Gives bench chemists a calmer Start Lobby & Autopilot while giving computational chemists a richer, cleaner Advanced Workbench with per-tool diagnostic transparency.
