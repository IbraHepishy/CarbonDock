---
name: "CarbonDock Precision Instrument"
description: "A tactile, precision scientific desktop instrument design system for CarbonDock's dual-mode medicinal chemistry docking and analysis workbench."
stitch_project: "https://stitch.google.com/projects/10185908317240885137"
---

# CarbonDock Precision Instrument — Design System (`docs/DESIGN.md`)

Canonical visual and interaction specification for **CarbonDock** (`gui/theme.py`, `gui/icons.py`, and all PySide6 views). Derived from the approved Stitch mockups (`projects/10185908317240885137`) and refined with CarbonDock's brand logo palette and AMDockVS-inspired desktop shell patterns.

## 1. Overview & Calibrated Dual-Density

CarbonDock is a **local-first** desktop instrument for medicinal and computational chemists (note: keep the architecture local-first and offline-capable under the hood, but **omit the word `"offline"` from visible UI chrome, titles, and tooltips**).

Its visual language rejects generic web SaaS dashboards, heavy saturated gradient hero banners, and rainbow pills in favor of a calm laboratory workbench:
- **Basic (Autopilot) & Start Lobby:** Generous whitespace, calm single-decision flow, zero intimidating solver knobs up front.
- **Advanced (8-Step Workbench) & Multi-App Activity Log:** Crisp, hairline-structured multi-pane density maximizing data tables and the persistent **3D + 2D molecular inspector**.

## 2. Color Tokens (Logo Pine-Emerald Palette)

Exact brand colors sampled from `src/carbondock/data/carbondock_icon.png`:
- **Pine-Emerald Green (Primary):** `#167E73` (mid `#16736B`, deep `#154D47`) in Light mode; luminous **Mint-Emerald** `#26B8A8` in Dark mode.
- **Ligand Amber (Warning / `Review Required`):** `#FAB017` / `#D97706`.
- **Pocket Sky-Blue (Info / Pocket Cues):** `#3EAEDE` / `#0369A1`.
- **3D Viewport Stage:** Dedicated deep-graphite `#0F1419` (`#E2E8F0` foreground, `#181E24` elevated controls) so ribbon helices, ligand sticks, boxes, and interaction dashes stay crisp in both themes.

```yaml
colors:
  success: "#15803D"
  on-success: "#FFFFFF"
  success-container: "#DCFCE7"
  on-success-container: "#14532D"
  warning: "#D97706"
  on-warning: "#2A2A2A"
  warning-container: "#FEF3C7"
  on-warning-container: "#78350F"
  ligand-amber: "#FAB017"
  info: "#0369A1"
  on-info: "#FFFFFF"
  info-container: "#E0F2FE"
  on-info-container: "#0C4A6E"
  pocket-sky: "#3EAEDE"
  process: "#16736B"
  on-process: "#FFFFFF"
  process-container: "#E6F4F2"
  on-process-container: "#154D47"
  viewport-surface: "#0F1419"
  viewport-on-surface: "#E2E8F0"
  viewport-surface-elevated: "#181E24"
  light:
    primary: "#167E73"
    on-primary: "#FFFFFF"
    primary-container: "#16736B"
    on-primary-container: "#FFFFFF"
    primary-deep: "#154D47"
    primary-tint: "#E6F4F2"
    on-primary-tint: "#154D47"
    secondary: "#D97706"
    on-secondary: "#2A2A2A"
    secondary-container: "#FEF3C7"
    on-secondary-container: "#78350F"
    tertiary: "#0369A1"
    on-tertiary: "#FFFFFF"
    tertiary-container: "#E0F2FE"
    on-tertiary-container: "#0C4A6E"
    error: "#BA1A1A"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#F1F4F7"
    on-background: "#181C1E"
    surface: "#F7FAFD"
    surface-dim: "#D7DADD"
    surface-bright: "#FFFFFF"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F1F4F7"
    surface-container: "#EBEEF1"
    surface-container-high: "#E5E8EB"
    surface-container-highest: "#E0E3E6"
    on-surface: "#181C1E"
    surface-variant: "#E2E6EA"
    on-surface-variant: "#474D54"
    outline: "#717880"
    outline-variant: "#C9CFD6"
    inverse-surface: "#24292E"
    inverse-on-surface: "#EEF1F4"
  dark:
    primary: "#26B8A8"
    on-primary: "#042622"
    primary-container: "#16736B"
    on-primary-container: "#FFFFFF"
    primary-deep: "#154D47"
    primary-tint: "#152826"
    on-primary-tint: "#A7F3EB"
    secondary: "#FAB017"
    on-secondary: "#2B1B00"
    secondary-container: "#3B2606"
    on-secondary-container: "#FAB017"
    tertiary: "#3EAEDE"
    on-tertiary: "#062330"
    tertiary-container: "#0F2936"
    on-tertiary-container: "#3EAEDE"
    success-container: "#102E1C"
    on-success-container: "#6EE7B7"
    warning-container: "#3B2606"
    on-warning-container: "#FAB017"
    info-container: "#0F2936"
    on-info-container: "#3EAEDE"
    process-container: "#152826"
    on-process-container: "#26B8A8"
    error: "#FFB4AB"
    on-error: "#690005"
    error-container: "#5C1216"
    on-error-container: "#FFDAD6"
    background: "#111315"
    on-background: "#E4E7EA"
    surface: "#111315"
    surface-dim: "#0C0E10"
    surface-bright: "#24292E"
    surface-container-lowest: "#0D0F11"
    surface-container-low: "#16191C"
    surface-container: "#1C2024"
    surface-container-high: "#24292E"
    surface-container-highest: "#2E343B"
    on-surface: "#E4E7EA"
    surface-variant: "#2E343B"
    on-surface-variant: "#A8B0B8"
    outline: "#7D858E"
    outline-variant: "#2D3339"
    inverse-surface: "#E4E7EA"
    inverse-on-surface: "#1C2024"
```

## 3. Typography

- **UI Chrome & Prose:** `IBM Plex Sans` (fallback: `Inter`, `Segoe UI`, `SF Pro Text`, system sans).
- **Scientific Data & Logs:** `IBM Plex Mono` (fallback: `JetBrains Mono`, `Consolas`, `Menlo`, monospace) with right-aligned tabular numerals for PDB IDs, SMILES, energies (`kcal/mol`), `CNNscore`/`CNNaffinity`, `RMSD (Å)`, `LE/LLE/BEI/SEI`, `InChIKey`, and timestamped logs.

```yaml
typography:
  display-sm: { size: "26px", weight: 600, lineHeight: "32px" }
  headline-lg: { size: "20px", weight: 600, lineHeight: "26px" }
  headline-md: { size: "16px", weight: 600, lineHeight: "22px" }
  title-md: { size: "14px", weight: 600, lineHeight: "20px" }
  body-md: { size: "13px", weight: 400, lineHeight: "19px" }
  body-sm: { size: "12px", weight: 400, lineHeight: "17px" }
  label-sm: { size: "12px", weight: 600, lineHeight: "14px" }
  mono-md: { size: "12px", weight: 500, lineHeight: "17px" }
  mono-sm: { size: "12px", weight: 400, lineHeight: "16px" }
```

## 4. Layout, Spacing, Shapes & Elevation

- **Spacing Grid:** `4px` micro-step / `8px` structural grid (`4 / 8 / 12 / 16 / 24 / 32px`).
- **Elevation:** Tonal surface steps + crisp `1px` hairline borders (`outline-variant`). Zero heavy drop shadows, zero nested card-inside-card boxes.
- **Shapes:** `8px` panels/cards, `4–6px` buttons/inputs/badges, `9999px` pills reserved strictly for segmented mode switches and compact status chips.
- **Motion:** Immediate & mechanical (`100ms` state changes, `180ms` drawer toggles).
- **Icons:** Palette-reactive monochrome SVG `QIconEngine` (`gui/icons.py`), bypassing fixed-color brand assets (`carbondock_icon.png`, `pymol.svg`). Zero mixed emoji or unicode arrows (`→`, `▲`, `⚠`) next to SVGs.

## 5. Canonical Screen Anatomy

### A. Start Lobby (`gui/start_lobby.py`)
1. **Top Row — Interface Mode Selector Cards:** Two side-by-side clickable mode card buttons (`Basic — Autopilot` | `Advanced — Workbench`), each showing icon, title, audience tag, and concise description directly below the title with Pine-Emerald active highlight. No oversized hero gradient banner.
2. **Middle Row — Clean 5:7 Split Project Launcher:**
   - *Left:* **New Project** (name + workspace directory + **New Project Folder** / **Open Existing**) and contextual **Open `<project>` in `<mode>`** CTA button below.
   - *Right:* Searchable/filterable **Recent Projects** table (`Project Name`, `Target PDB`, `Last Mode`, `Ligands`, `Date`) with `All | Basic | Advanced` filter chips and a quiet local-engines footer strip.
3. **Bottom Footer Strip — Separate Tutorials & Guided Example:** Full-width, quiet, dismissible footer strip completely separated from Open/Create Project controls, offering **Try Guided Example — `4UWH` Kinase Redocking** and quick docs links.

### B. Basic — Autopilot (`gui/basic_autopilot.py`)
- Calm 3-step horizontal hairline flow (`1 Setup` — `2 Run` — `3 Results`).
- 2-column setup: Target/Ligands on left, auditable Execution Plan & 3 presets (`Quick Screen`, `Balanced`, Redock-Gate-locked `Protocol-Validated`) on right, primary **Run Docking** CTA.
- `3D + 2D` molecular inspector stays **hidden by default and toggleable** in Results so bench chemists stay uncluttered.

### C. Advanced — 8-Step Workbench (`gui/main_window.py` + `gui/right_inspector.py`)
- Slim `42px` top header (`CarbonDock v1.2.0`, active project name, engine/consensus chip, `Basic | Advanced` switch, `Lobby`, `Environment`, `Settings`, Light/Dark toggle, reset icon, info icon).
- Horizontal `40px` 8-stage workflow navigation bar (`StepperRail`) directly beneath the header with `8px` status dots, compact-label toggle, and crisp active stage card highlight.
- **Persistent Right-Hand Context-Aware `3D + 2D` Inspector** (`bottom-in-lateral`, ~38–40% width, resizable splitter, keeping center tables/forms full height):

| Active Step / View | Top (`3Dmol.js` Viewport) | Bottom (`2D` Panel) |
| --- | --- | --- |
| **Step 3 — Receptor** | **3D protein structure only** (ribbon/chains/cofactors) | **2D protein sequence viewer only** (chain-grouped 1-letter strip, numbering, gaps, pocket highlights) |
| **Steps 4–5 — Ligands / Prep & QC** | **3D ligand conformer** | **2D Kekulé molecular structure** |
| **Step 6 — Pocket & Search Box** | **3D protein + search box wireframe & pocket surface** | **2D pocket environment diagram** (ligand surrounded by labeled pocket residues) |
| **Step 8 — Results Analysis** | **Active docked pose + 3D PLIP/ProLIF interactions & residue/distance labels** | **2D LigPlot-style PLIP/ProLIF interaction diagram with labels** (toggleable with 6-Dim Evidence Profile) |

### D. Step 8 — Results Analysis (3 Sub-Pages, Keeping 8 Stepper Steps)
1. **`Docking & Poses`** — Full-height Consensus Ranking Table (keeping `Vina`/`Smina`/`AD4` `kcal/mol` strictly separate from `GNINA` `CNNscore`/`CNNaffinity`, **High Pose Agreement** for RMSD ≤ 2.0 Å, `LE/LLE/BEI/SEI`, 5-Layer Pose Audit statuses) + pose list + linked right 3D/2D PLIP/ProLIF inspector.
2. **`SAR & MedChem`** — High-value plots only: **LE vs. LLE Quadrant**, **Vina vs. GNINA `CNNaffinity` Scatter** (colored by High Pose Agreement), **Residue IFP Heatmap**, and **Developability Summary Strip** (`QED`, `Fsp3`, `MMFF94s Strain`, `PAINS/Brenk`).
3. **`Exports & Reproducibility`** — Selectable export hub with live previews for **4-sheet `.xlsx`**, **Standalone interactive HTML report (`.html`)**, **Publication figures** (PyMOL `.pml`, SVG IFP heatmap, SVG 2D diagram, SVG SAR plots), **Verifiable `.carbondock.zip` bundle** (auto-generated **Methods** + **BibTeX** / paper-only citations), and optional raw **CSV / SDF poses**.

### E. Multi-App Filterable Activity Log Drawer (`gui/activity_log.py`)
- Collapsed `32px` hairline status bar (latest source-tagged message, compact progress indicator, warning/error counts, expand toggle).
- Expanded resizable bottom drawer (`~280–320px`) with:
  - **Independent source app filter chips (with live counts):** `All`, `App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`.
  - **Severity toggles:** `Info`, `Process`, `Warning`, `Error`.
  - Live search input, auto-scroll toggle, clear, and export `.log`.
  - Monospace timestamped lines cleanly tagged by source app.

## 6. Copy & Scientific Terminology Rules
- **No `"offline"` label clutter in visible UI text:** Say `"3D Molecular Viewer"`, `"Standalone interactive HTML report"`, `"Local-first docking workbench"`. (Code comments and architecture docs may still note offline-capable local execution.)
- **Never use `"Pre-MD"`**.
- **Never use `"High Confidence"`** — label cross-engine pose RMSD `≤ 2.0 Å` strictly as **High Pose Agreement**.
- **Sentence case** for body copy, tooltips, and log messages; **Title Case** for workflow steps, presets, and primary action buttons (`Run Docking`, `Export Selected Artifacts`).
