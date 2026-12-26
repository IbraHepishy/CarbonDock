---
name: modern-desktop-ui
description: >-
  Apply modern, native, anti-AI-slop scientific desktop UI design principles
  aligned with docs/DESIGN.md when building or redesigning PySide6 views in
  CarbonDock (Start Lobby, Basic Autopilot, Advanced 8-Step Workbench,
  RightMolecularInspector, Results Analysis, Activity Log, and theme.py QSS).
---

# Modern Scientific Desktop UI Skill (CarbonDock Precision Instrument)

Follow [docs/DESIGN.md](../../../docs/DESIGN.md) so CarbonDock feels like a **precision native instrument** (calm laboratory workbench aesthetic), never a generic web-template dashboard.

## 1. Reject AI-Slop Patterns
- **No** oversized saturated gradient hero banners or decorative fluff eating vertical viewport height.
- **No** nested card-inside-card borders (e.g., `QGroupBox` inside rounded `QFrame` with heavy padding).
- **No** rainbow pill badges on every row — reserve semantic color strictly for scientific status (`Evidence Consistent`, `Review Required`, `QC Failed`, active selection).
- **No** mixed emoji/unicode arrows (`→`, `▲`, `⚠`) alongside SVG icons — use palette-reactive monochrome SVGs via `ThemedIconEngine` (`gui/icons.py`, bypassing `carbondock_icon.png` / `pymol.svg`).
- **No** scattered inline `.setStyleSheet()` overrides or hardcoded hex colors outside `gui/theme.py` and `gui/icons.py`.
- **No** redundant `"offline"` text in visible UI labels, titles, or tooltips (say `"3D Molecular Viewer"`, `"Standalone interactive HTML report"`).

## 2. Canonical Palette & Typography (Light & Dark Parity)
- **Pine-Emerald Brand Accent** (sampled from `carbondock_icon.png`):
  - Light: `#167E73` primary (`#16736B` mid, `#154D47` deep) on `#F1F4F7` window / `#FFFFFF` surface.
  - Dark: `#26B8A8` mint-emerald on `#111315` charcoal-graphite / `#16191C` elevated panel (avoid blue-tinted neon dark mode).
  - Semantic accents: Ligand Amber `#FAB017` / `#D97706` (warning / `Review Required`), Pocket Sky-Blue `#3EAEDE` / `#0369A1` (info / pocket cues), 3D viewport stage `#0F1419`.
- **Typography & Density**:
  - `IBM Plex Sans` (UI chrome/prose) + `IBM Plex Mono` (PDB IDs, SMILES, energies `kcal/mol`, `CNNscore`/`CNNaffinity`, `RMSD Å`, `LE/LLE/BEI/SEI`, `InChIKey`, timestamped logs) with right-aligned tabular numerals.
  - Disciplined `4 / 8 / 12 / 16 / 24px` spacing grid; `32–44px` compact bars; `8px` panel radius, `4–6px` controls, `1px` hairline borders.

## 3. Dual-UI & Workspace Layout Rules
- **Start Lobby**: Optimized compact **`Basic | Advanced`** selector at the **very top**, clean 2-column New/Open/Recent middle, and dismissible **Tutorials / `1M17` Guided Example** footer strip separated at the **very bottom**.
- **Basic Autopilot**: Uncluttered 3-screen bench-chemist flow (`Setup → Run → Results`) with toggleable (hidden-by-default) 3D+2D inspector.
- **Advanced Workbench (`bottom-in-lateral`)**: Keep center tables full height; stack the persistent **`3D` viewport (top)** over the **context-aware `2D` panel (bottom)** on the right (Receptor → 3D protein + 2D sequence; Ligands/Prep → 3D conformer + 2D Kekulé; Pocket → 3D box/pocket + 2D pocket diagram; Results → labeled 3D & 2D PLIP/ProLIF).
- **Results Analysis (3 Sub-Pages)**: `Docking & Poses` | `SAR & MedChem` (high-value plots only) | `Exports & Reproducibility`.
- **Multi-App Activity Log**: Collapsed `32px` bar expanding to a drawer with independent show/hide chips per source tool (`App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`), severity toggles, search, clear, and export.

## 4. Verification Checklist
1. Zero inline hex colors outside `gui/theme.py`/`gui/icons.py`; zero visible `"offline"`, `"Pre-MD"`, or `"High Confidence"` UI strings.
2. Check Light & Dark contrast (WCAG AA) and zero clipped labels at `1440×900` and `1280×720`.
3. Inspect screenshots via `/ui-verify` and run `QT_QPA_PLATFORM=offscreen pytest tests/test_gui_workbench.py tests/test_gui_dual_mode_autopilot.py -v`.
