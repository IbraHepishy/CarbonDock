---
icon: lucide/monitor
---

# CarbonDock Desktop GUI User Guide

A comprehensive, step-by-step manual for using the **CarbonDock** desktop application (`v1.4.0`) across **Start Lobby**, **Basic (Autopilot)**, and **Advanced (8-Step Workbench)**. See [`METHODOLOGY_AND_RULES.md`](METHODOLOGY_AND_RULES.md) for preset parameters, validation thresholds, and metric formulas, and [`BUILD_INSTALLER.md`](BUILD_INSTALLER.md) to build installers from source.

## Contents
1. [Installing and Launching](#1-installing-and-launching)
2. [Start Lobby and Switching Modes](#2-start-lobby-and-switching-modes)
3. [Basic Mode: Autopilot (3-Screen Guided Workflow)](#3-basic-mode-autopilot-3-screen-guided-workflow)
4. [Shell Controls, 3D and 2D Inspector and Activity Log](#4-shell-controls-3d-and-2d-inspector-and-activity-log)
5. [Environment Manager, Plugins and Settings](#5-environment-manager-plugins-and-settings)
6. [Advanced Mode: 8-Step Workbench Walkthrough](#6-advanced-mode-8-step-workbench-walkthrough)
7. [Practical Tips and Troubleshooting](#7-practical-tips-and-troubleshooting)

---

## 1. Installing and Launching

### Pre-Built Native Installers (End Users)
Download the installer for your OS from **[GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)**:
- **Windows:** `CarbonDock-*-Windows-x86_64.exe` (launch via `Launch_CarbonDock.bat`)
- **macOS:** `CarbonDock-*-MacOSX-*.pkg` (launch via `CarbonDock.command`)
- **Linux:** `CarbonDock-*-Linux-x86_64.sh` (creates a desktop launcher)

### From Source (Conda / Mamba)
```bash
conda env create -f environment.yml              # Windows / Linux / macOS
# OR on Linux / macOS (adds autodock-vina, autodock4, autogrid4, fpocket):
conda env create -f environment-linux-macos.yml
conda activate carbondock
carbondock
```

Without installing console scripts:
```bash
# Linux / macOS
PYTHONPATH=src python3 -m carbondock
# Windows (PowerShell)
$env:PYTHONPATH="src"; python -m carbondock
```

### Terminal Diagnostic Logging
CarbonDock emits structured startup timing, Qt/WebEngine probe, and project lifecycle messages to the terminal. Control verbosity with `CARBONDOCK_LOG_LEVEL` (`DEBUG`, `INFO`, `WARNING`, `ERROR`):
```bash
CARBONDOCK_LOG_LEVEL=DEBUG carbondock
```

### Local-First Network Behavior
User structures and docking results are never uploaded. Outbound read-only GET requests are limited to user-requested RCSB PDB / AlphaFold downloads, async RCSB CCD 3-letter code-to-name lookups when loading PDBs with HET ligands, user-initiated tool installs, and the optional startup GitHub version check (toggleable in **Settings → General & Project**; disabled in CLI).

---

## 2. Start Lobby and Switching Modes

Every launch opens the **Start Lobby**, designed to keep project selection and workflow mode choice clear before docking starts:

| Start Lobby | Basic Autopilot |
| :---: | :---: |
| ![Start Lobby](images/start_lobby.png) | ![Basic Autopilot](images/basic_autopilot.png) |
| **Pocket & Search Box** | **ADMET & Developability** |
| ![Pocket and search box](images/pocket_3d_2d.png) | ![ADMET panel](images/admet_developability.png) |
| **SAR & MedChem (Dark theme)** | **Advanced Workbench Overview** |
| ![SAR panel](images/sar_medchem_dark.png) | ![Advanced Workbench workflow](images/workflow_advanced_workbench.gif) |

1. **Top Mode Selector (`Basic | Advanced`):** Choose your starting workspace via two icon cards with short descriptions directly below. Your last-used mode is pre-selected.
2. **New / Open Project (Left Column):**
   - **New Project:** Select a parent folder (defaults to `CarbonDock_Projects`) and project name. Creates `project.carbondock.json` (schema v1.1, backward-compatible with v1.0), `<project>.cdock` (transactional SQLite 3 store), `input/`, and `results/`.
   - **Open Project:** Browse to an existing `.carbondock.json` or `.cdock` file (opens asynchronously with the loading overlay).
3. **Recent Projects (Right Column, Equal Height):** Searchable list of recent projects with timestamps and quick open. Both Basic and Advanced can open any project interchangeably.
4. **Bottom Tutorials & Guided Example Strip (Dismissible):** Separate from New/Open/Recent, click **Launch Walkthrough** to open the bundled **`4ASD` VEGFR-2 Kinase** guided example (receptor, co-crystal `BAX` pocket, and 6 approved VEGFR-2 inhibitors — included directly inside installed packages as well as source checkouts), or click **Tutorials Guide** to open the local README (or online tutorials when running an installed binary).

**Switching Modes Mid-Project:** Toggle **`Basic | Advanced`** or click **Lobby** anytime in the slim `42px` top header bar without losing loaded receptors, ligands, boxes, or results.

---

## 3. Basic Mode: Autopilot (3-Screen Guided Workflow)

Basic mode is built for fast, publication-credible bench-chemist runs with minimal configuration:

### Screen 1 — Setup & Preset
A visual **3-stage pipeline readiness banner** sits at the top, followed by a 7:5 setup layout:
- **Card 1 — Receptor:** Load a local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` file, or fetch by 4-character **RCSB PDB ID** (e.g., `1M17`, `4ASD`) or **UniProt ID** (AlphaFold DB v6 with pLDDT warnings). Metadata chips summarize chains, ligands, and pocket status.
  - **Co-Crystal Pocket Default:** When a co-crystallized ligand is present, CarbonDock centers the search box on it and fetches RCSB CCD chemical names asynchronously (with a live lookup indicator — no UI freeze). On apo targets without HET ligands, it falls back to **Auto-Pocket** detection.
  - **Optional Co-Crystal Redocking:** Choose explicitly whether to add the co-crystallized ligand to the ligand list for redocking validation (CarbonDock does **not** silently add it).
- **Card 2 — Ligands:** Drag/drop or browse ligand files (`.sdf`, `.mol`, `.mol2`, `.smi`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`) or use **Paste SMILES**. A **live RDKit 2D thumbnail preview** renders the active structure alongside `MW`, `logP`, and `QED`.
- **Card 3 — Binding Pocket:** When a co-crystallized ligand is present, CarbonDock centers the search box on it and fetches RCSB CCD chemical names asynchronously (no UI freeze). You can also switch to **Auto-Pocket Detection**, **Center on Residues**, or **Custom Box**, and explicitly choose whether to add the co-crystal ligand for Redock Gate validation.
- **Card 4 — Docking Preset:** Choose one of three framed-icon preset cards (hover any card for exact parameters):
  - **`Quick Screen`:** Single-engine Vina (`exhaustiveness = 4`, `5` poses, `seed = 42`, PLIP off) for fast triage.
  - **`Balanced`:** Default reproducible setup (`exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, pH `7.4`, consensus when ≥ 2 engines installed, PLIP top `3`).
  - **`Protocol-Validated`:** Multi-engine (`exhaustiveness = 16`, adaptive for flexible ligands, with in-pocket `MMFF94s` `ε = 4r` pose refinement) unlocked only after co-crystal redocking passes the **Redock Gate** (`RMSD ≤ 2.0 Å`).
- **Right Column — Readiness Pills & Auditable Run Summary:** Shows receptor/ligand/pocket readiness status badges (`readiness_ok` when ready) and a human-readable **Run Summary** listing the exact parameters Autopilot will apply. Click **Run Autopilot** when ready.

### Screen 2 — Run Autopilot
Balanced 2-column execution screen:
- **Left:** Live **4-stage pipeline checklist** (domain icons, active stage highlight, progress bar, elapsed timer, and **Cancel** button).
- **Right:** Read-only **Run Summary** card mirroring your Screen 1 receptor, ligand count, preset, and protocol plan (contains no duplicate action buttons).

### Screen 3 — Results & Evidence
Displays the exact same Step 8 **Results Analysis** widget used in Advanced mode (`Docking & Poses`, `ADMET & Developability`, `SAR & MedChem`, `Exports & Reproducibility`).
- **Toggleable 3D & 2D Views:** Starts collapsed in Basic mode to keep tables roomy; click **Show 3D View** for `3Dmol.js` or **2D View** for the organic interaction diagram (with vector SVG export).
- Click **`Advanced`** in the header anytime to switch to the corresponding Workbench step without losing your place or data.

---

## 4. Shell Controls, 3D and 2D Inspector and Activity Log

### Slim Top Header Bar (`42px`)
- **`Lobby` button** — returns to Start Lobby.
- **Brand, version & expandable `Local Tools` popover** — click to view detected local engines & Python libraries (`Vina`, `Smina`, `GNINA`, `AutoDock4`, `PyMOL`, `RDKit`, `PLIP`, `ProLIF`) without cluttering the header.
- **Active project & engine/consensus badge** — e.g., `Single • AutoDock Vina` or `Consensus • 2 Engines`.
- **`Basic | Advanced` pill switch** — seamless mode toggle.
- **`Environment`**, **`Settings`**, **Theme (`Light / Dark`, Pine-Emerald + bundled IBM Plex fonts)**, **Animation toggle**, **`Reset`**, and **`About`**.

### Horizontal 8-Stage `StepperRail` (Advanced, `46px`)
- Displays domain SVG icons for Steps 1–8 with completion checkmarks, warning/error indicators, active emerald underline, and chevron dividers.
- Automatically compacts labels below `1360px` window width so zero horizontal overflow occurs at `1280×720`.
- Right-side **Inspector** button toggles the persistent 3D+2D inspector.

### Closable, Resizable & Redistributable 3D+2D Molecular Inspector
The shared **`RightMolecularInspector`** stays synchronized across tables and steps via `SelectionStore`. You can independently close/restore the **3D** or **2D** sub-panel, or redistribute the inspector to:
- **Right** (default vertical stack: 3D on top, 2D below)
- **Left**
- **Bottom** (horizontal `3D | 2D` split)
- **Float** (standalone floating window)

Context adapts automatically per step:
| Step | 3D Viewport (`3Dmol.js`) | 2D Context Panel |
| :--- | :--- | :--- |
| **Step 3 — Receptor** | 3D protein structure only | 1-letter **Sequence Viewer** with pocket highlights & missing-residue gaps |
| **Steps 4–5 — Ligands / Prep** | 3D ligand conformer | **2D Kekulé depiction** (duplicate inline previews hide while inspector is open) |
| **Step 6 — Pocket & Box** | 3D protein + auto-extracted orange co-crystal ligand + cyan wireframe search box | **Residue-only 2D Pocket Diagram** (real 2D ligand center, `Chain` + role class pills, **no** distance lines/Å clutter, SVG exportable) |
| **Step 8 — Results** | Always-visible 3D pose with labeled PLIP/ProLIF interactions | Organic **2D Interaction Diagram** (transparent Kekulé center, LigPlot hydrophobic eyelash arcs, capsule pills) |

> **Open 3D in Browser:** Renders the active scene inside a full-viewport (`100vw × 100vh`) HTML page served temporarily via loopback `127.0.0.1` so Chromium/Brave browsers render WebGL reliably without `file://` restrictions.

### Loading Overlay & Animations
- Long operations (opening projects, fetching RCSB/CCD names, running pocket detection) run asynchronously with a lightweight 30 FPS **`MolecularSpinnerWidget`** / **`LoadingOverlayWidget`**.
- Click **`Stop Animation`** on the overlay/log bar (or use the header toggle persisted in `config.json`) to pause animations anytime.

### Per-App Filterable Activity Log Bar & Drawer
- Collapsed **`32px` bottom bar** shows tonal counts for `Info`, `Process`, `Warn`, and `Error`.
- Click to expand into a **`#0F1419` dark monospace console** with:
  - **Per-tool source filter chips:** `App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`.
  - **Severity filter toggles**, **live text search**, **`Reset Filters`** (clears search & restores all severity/source chips), **`Full Page`** (expands log over the workspace; collapsing auto-restores), **Clear**, and **Export `.log`**.

---

## 5. Environment Manager, Plugins and Settings

### First-Start Setup & Tool Readiness Guide (4 Tabs)
On first launch (or anytime from **Settings → Run Startup Library Check…** / header info menu), CarbonDock opens a 4-tab Setup Guide categorizing every dependency by tier:
1. **`Core Required`:** `AutoDock Vina`, `RDKit`, `Open Babel`, `Meeko`, `PDB2PQR / PROPKA`, `PLIP`, `Gemmi`, `Dimorphite-DL`, `pyKVFinder`, `PySide6 WebEngine`, `XlsxWriter`.
2. **`Recommended Engines & Validation`:** `GNINA`, `Smina`, `AutoDock4`, `AutoGrid4`, `PoseBusters`, `spyrmsd`, `PDBFixer`, and `fpocket`.
3. **`Optional Extras`:** `ProLIF`, `ADMET-AI` (RDKit empirical fallback built in), `P2Rank` (Java 11+), and `PyMOL`.
4. **`All Tools`:** Searchable unified table showing every component with tier, purpose, status, and 1-click install action.

### Environment Manager (3 Tabs)
Open from the header **Environment** button or click **`Install Now...`** inside any missing-dependency popup:
1. **`Conda / Binaries`:** `vina`, `smina`, `gnina`, `autodock4`, `autogrid4`, `fpocket`, `obabel`, `pdb2pqr`, `AD4Zn.dat`. On **Windows**, CarbonDock supports a 1-click private **`CarbonDock-GNINA` WSL2 runtime** (`wsl://` bridge) and isolated `micromamba` `smina_env` / `pymol_env` environments.
2. **`Python (pip)`:** `PySide6`, `Bio`, `rdkit`, `gemmi`, `meeko`, `openbabel`, `plip`, `pyKVFinder`, `dimorphite-dl`, `scipy`, `pandas`, `lxml`, `xlsxwriter`, `numpy`.
3. **`Plugins`:** Recommended tools (`pdbfixer` with `openmm`, `posebusters`, `spyrmsd`, `PySide6-WebEngine`) and optional plugins (`p2rank` requiring Java 11+, `prolif`, isolated `admet-ai` with RDKit fallback, and `pymol`).

Features: **Browse...** custom binary paths, **Install... / Reinstall** with resumable download progress & cancel, **Scan Folder for Tools...** (recursive discovery), and clickable paper citations.

### Global Defaults vs. Per-Project `Step Settings`
- **Global Default Settings** (header **Settings**, 8 sidebar categories including **Interactions** for PLIP + ProLIF and **ADMET** for backend/cache/timeout/threshold defaults) writes `~/.config/carbondock/config.json` and applies to **new** projects only.
- **Collapsible `Step Settings`** on each Advanced step displays the parameters active for the **current** project (stored inside `project.carbondock.json` and `<project>.cdock`) so changing defaults never silently mutates existing projects. Click **`Save as Default`** to promote a step's settings to `config.json`.
- **Key Out-of-the-Box Defaults:** `exhaustiveness = 8`, `num_poses = 9`, `seed = 42` across Vina/Smina/GNINA/AD4 (`AD4 ga_run = 20`, CPU threads capped at `min(8, host CPUs)`), `protonation.program = "auto"` (`Dimorphite-DL` if installed, else Open Babel), `PDB2PQR forcefield = AMBER`, `pH = 7.4`, `consensus.method = "ecr"`, `pose_rmsd_cutoff = 2.0 Å`.

---

## 6. Advanced Mode: 8-Step Workbench Walkthrough

### Step 1 — Project
Create a new project folder (`project.carbondock.json` + `<project>.cdock` SQLite store + `input/` + `results/`), open an existing project, or pick from Recent Projects.

### Step 2 — Engines & Consensus
- Pick **1 engine** (Single mode) or **2+ engines** (Consensus mode): **AutoDock Vina**, **Smina** (`vinardo`/`vina`/custom scoring), **GNINA** (CNN scoring; select `cnn_model` such as `default`/`fast`, `cnn_scoring`, and **Force CPU `--no_gpu`**), and **AutoDock4 / AutoDock4Zn** (requires both `autodock4` and `autogrid4`; splits independent `ga_run` runs across CPU cores via `CPU` / `ad4.cpu` sharing one AutoGrid4 map set).
- Edit inline parameters (`exhaustiveness`, `num_poses`, `seed`, `CPU`, scoring function).
- For 2+ engines, choose the **Consensus Method** (`ECR` default, `Mean Rank`, or `Z-Score`), `ECR sigma`, and the **Pose Agreement RMSD cutoff** (`2.0 Å`).
- **Optional precision controls** (inside **Step 2 Settings** and **Settings → Consensus & Batch**, all off by default): *Adaptive exhaustiveness* (`> 6` torsions), *In-pocket MMFF94s (`ε = 4r`) pose refinement* (with receptor steric clash guard and configurable tether `0.05–0.50 Å`, preserving native docking scores), and *Pooled GNINA CNN + strain-gated reranking* (auto-disabled when GNINA is missing).

### Step 3 — Receptor
- **Load Target (and optional Off-Target):** Browse local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` (`Gemmi`), fetch by **RCSB PDB ID**, or fetch **AlphaFold DB v6** by UniProt ID (flags low-confidence pLDDT regions).
- **Curation Controls:**
  - **Chains:** Keep specific chains (e.g., Chain A only) or all chains.
  - **Biological Cofactors:** Retain or drop `HEM`, `NAD`, `FAD`, `ATP`, `GTP`, `SAM`, `PLP`, `COA`, `GSH`, etc.
  - **Metal Ions:** Per-ion checkboxes with editable partial charges.
  - **Co-Crystal Ligands:** Click **Redock Co-Crystal** to extract the bound ligand, set it as the RMSD reference, and add it to Step 4 Ligands.
  - **Crystallographic Waters:** Optionally retain waters within a distance cutoff (default `4.5 Å`) of the reference ligand.
- **Pocket-Proximity Receptor Health Banner:** Classifies missing backbone/side-chain heavy atoms, altlocs, and chain breaks relative to the selected ligand/box:
  - **`≤ 8 Å` (Near Pocket):** Warning banner + **`Repair Missing Atoms (Recommended)...`**.
  - **`8–15 Å` (Mid-Range):** Standard warning with optional repair.
  - **`> 15 Å` (Distal):** Green banner — **Distal Notes Only — Safe to Ignore** for rigid-receptor docking.
  - Clicking **Repair Missing Atoms (PDBFixer)...** opens a selective checkbox dialog (**missing heavy atoms**, **non-standard residues**, **altlocs**, and optional **missing internal loop residues** — left **unchecked** by default so unminimized loops are never silently grafted). Applying writes a single clean `*_repaired.pdb` copy (no repeated `_repaired` suffixes), logs exact counts/residues, and marks remaining notices acknowledged. Missing `PDBFixer` triggers an **`Install Now...`** popup.

### Step 4 — Ligands
- **Add Files / Add Folder:** `.sdf`/`.sd`, `.mol`, `.mol2`, `.smi`/`.smiles`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`. Protein/macromolecular structures are automatically rejected.
- **Paste SMILES Drawer:** Paste `SMILES [name]` (CSV/TSV/whitespace-tolerant) for live RDKit validation, canonical deduplication, chiral-center warnings, and optional stereoisomer enumeration (off by default; up to `4` isomers).
- **Descriptors, Renaming & Filtering:** Computes `MW`, `cLogP`, `HBD`, `HBA`, `TPSA`, `RotBonds`, `QED`, `Fsp³`, `PAINS`, `Brenk`, `unspecified_chiral_centers`, and Morgan `Tanimoto (Tc)` vs. the active reference ligand. Click **`Rename...`** or double-click any **Name** cell to give ligands clean display labels — changes propagate immediately to cached PLIP/ProLIF reports, ranking tables, ADMET tables, and SAR charts.

### Step 5 — Preparation & QC
- **Receptor Prep & Titration Log:** Altloc resolution, chain/cofactor/metal/water curation, **PDB2PQR + PROPKA** (`AMBER`, target pH; Open Babel fallback), and **Meeko** `mk_prepare_receptor` (or Open Babel `-xr` fallback) to `.pdbqt`. The resizable **Receptor Titration & PROPKA Log** panel surfaces predicted `pKa`, `model-pKa`, `ΔpKa`, folded `pI`, histidine tautomers (`HID`/`HIE`/`HIP`), non-canonical states (`ASH`/`GLH`/`CYM`/`LYN`/`TYM`), borderline residues (`|pKa − pH| ≤ 1.0`), and log-note counts (hover for benign `BBN`/debump explanation), with **View Full Log…** (warning summary prepended at top) and **Export CSV** actions.
- **Ligand Prep:** Salt stripping, tautomer canonicalization, **`Dimorphite-DL`** pH protonation (when `auto`/`dimorphite_dl` is installed; else Open Babel `-p`), RDKit 3D embedding, and **Meeko** PDBQT export with SMILES metadata.
- Stores the **8-level molecular identity lineage** (`compound_id`, `original_smiles`, `standardized_smiles`, `inchikey`, `state_id`, `conformer_id`, `atom_map_id`, `pose_id`) inside `<project>.cdock` and refreshes `inchikey` from the prepared SDF.

### Step 6 — Pocket & Search Box
Choose one box mode:
- **Automatic / Pocket Detection (async):**
  - `auto` *(default)* — uses **Consensus (`pyKVFinder` + `fpocket`)** when both exist, falling back to a single detector or built-in cavity finder.
  - Explicit options: `consensus`, `pyKVFinder`, `fpocket`, standalone `p2rank` plugin (Java 11+), or `builtin`.
  - Ranked table reports `Rank`, `Pocket ID`, `Backend`, `Agreement`, `Volume`, `Center`, `Box Size`, `Ligand Fit (%)`, and lining residues.
- **Co-Crystal Hetero:** Synced with the Step 3 reference ligand.
- **Residue Picker:** Enter `Chain:ResName:Number` selections with live validation.
- **Custom Box:** Edit center `(X, Y, Z)`, size `(X, Y, Z)`, and spacing (`0.375 Å`).
- Inspect the box & co-crystal in the right **3D+2D inspector** or click **Preview in PyMOL**, then click **Compute Boxes & Continue**.

### Step 7 — Run Docking
- Monitor progress in the live **Ligand × Engine** status matrix.
- **Use SHA-256 Docking Cache** *(default: on)*: Reuses completed poses from `<project>.cdock` whenever receptor, ligand, box, engine, and parameters match exactly and pose files remain on disk.
- Controls: parallel workers, skip failed ligands, auto-run PLIP (Top N poses), **Start Docking**, **Cancel**, and **Re-run Failed**.
- Post-docking automatically performs **bond-order-preserving pose reconstruction** (`.sdf` + `CONECT` `.pdb`), redocking RMSD calculation, consensus ranking (for 2+ engines), and the **5-Layer Pose Audit**.

### Step 8 — Results Analysis (4 Pages)
1. **`Docking & Poses`:**
   - Single or consensus ranking table (switch between **ECR**, **Mean Rank**, and **Z-Score** live without re-docking).
   - Pose chip selector bar, GNINA columns (`GNINA Affinity`, `CNN Score`, `CNN Affinity`, `CNN_VS`, `GNINA Intramol`), `Est. Ki`, computational efficiency indices (`cLE`, `cLLE`, `cBEI`, `cSEI`), `QED`, `Ref RMSD (Å)`, and **Pose Audit** badge.
   - Collapsible bottom detail drawer placing **`Poses`** beside **`Interactions` (`PLIP` / `ProLIF` / `Consensus`)** and **`6-Dim Evidence`**, with adaptive content-fit table columns that widen equally on wider windows.
   - **PyMOL Menu:** Open Pose in PyMOL, **Align Ref**, and **Overlay Engines** (visible in consensus mode).
   - **Honest Labels:** Cross-engine `RMSD ≤ 2.0 Å` is reported as **High Pose Agreement** (never "High Confidence"). Cross-target gaps are computational score differences, not experimental $\Delta\Delta G$.
2. **`ADMET & Developability`:**
   - Top 2-row **MedChem Developability** card (`QED`, `Fsp³`, `MMFF94s Strain`, `PAINS / Brenk`, **`Run ADMET`**, **`Save SVGs…`**, **`Export ADMET…`**) and campaign KPI strip (`Profiled`, `BBB+ (Yolk)`, `HIA+ (White)`, `High-Risk`, `OOD`, predictor basis).
   - Spacious top sub-tabs: **`ADMET Endpoints (12)`** (category filter for Absorption/Distribution/Metabolism/Toxicity, editable flagging thresholds, double-click **Review Notes**, CSV/XLSX export) and **`Physicochemical & Drug-Likeness Rules`** (MW, cLogP, TPSA, HBD/HBA, RotB, Fsp³, QED, ESOL logS, BOILED-Egg zone, Lipinski, Veber, Ghose, Egan, Pfizer 3/75, GSK 4/400, Abbott F, Alerts).
   - Generously sized, resizable **`BOILED-Egg` Permeability Map** (Daina & Zoete 2016) and **6-Axis Oral Bioavailability Radar** positioned **below** the tables (live-synced to the selected ligand, SVG exportable; scroll or click any chart / expand icon to open the full-size viewer).
   - Every chart and 2D diagram across CarbonDock (BOILED-Egg, Oral Radar, all 4 SAR charts, 2D Interactions, 2D Pocket, 2D Ligand Preview, and Basic Autopilot's 2D thumbnail) opens in the unified **Image Viewer** with vector SVG zoom (`+` / `−` / wheel / `Fit` / `100%`), drag-to-pan, clipboard copy, system viewer launch, and high-res **PNG / SVG** export.
3. **`SAR & MedChem`:**
   - Reorganized into 3 full-height sub-tabs: **`Charts & Distributions`** (2×2 resizable HiDPI SVG plots with color-coded legends, favorable-zone shading, and a **Good vs. Caution** threshold strip), **`Interaction Fingerprint (IFP)`** (full-height filterable residue matrix), and **`MedChem Analytics`** (**Pareto MPO**, **Activity Cliffs & MMPs**, **R-Group Series**, **Experimental Assays**).
4. **`Exports & Reproducibility`:**
   - Selectable artifacts via checkboxes / **Export Series...**:
     - **4-sheet Excel Workbook (`.xlsx`)** *(default: on when `XlsxWriter` installed)*: `Docking Results`, `Ligand Properties`, `Interaction Fingerprint`, `Detailed Interactions`.
     - **Interactive HTML Report (`.html`)** *(default: on)*.
     - **SVG IFP Heatmap (`.svg`) & `.pml` figures** *(default: on when PLIP reports exist)*.
     - **`.carbondock.zip` Reproducibility Bundle** (manifest, workflow JSON, tool/package versions, SHA-256 checksums, structures, results, BibTeX, Methods paragraph).
     - **Citations (`.txt`)** *(default: on)*.
     - **Plain-text CSV tables (`.csv`)** *(default: off — optional for R, Python, DataWarrior, KNIME)*.
   - Live auto-generated **Methods** paragraph and copyable **BibTeX** references.

#### Reading the 5-Layer Pose Audit
Hover any **Pose Audit** badge (`Evidence Consistent`, `Review Required`, or `QC Failed`) to inspect:
1. **Chemical Identity:** Bond-order preservation & refreshed InChIKey connectivity match vs. prepared SDF.
2. **Structural Compatibility:** Search-box containment & receptor steric clashes.
3. **Physical Plausibility:** Optional `PoseBusters` checks (marked skipped when not installed).
4. **Conformational Strain:** Heavy-atom-tethered `MMFF94s` local relaxation vs. unconstrained energy.
5. **Binding-Mode Evidence:** Redock Gate (`≤ 2.0 Å`), PLIP contact recovery %, and cross-engine RMSD.

---

## 7. Practical Tips and Troubleshooting

| Issue | Resolution |
| :--- | :--- |
| **Missing tool / plugin popup** | Click **`Install Now...`** directly in the popup, or open **Environment** in the top header. |
| **`AD4` / `AD4Zn` reports `Missing autogrid4`** | Both `autodock4` and `autogrid4` are required (install via Bioconda or Environment on Linux/macOS). |
| **Slow GNINA docking on CPU** | Choose **CNN Model = `fast`**, enable **Force CPU (`--no_gpu`)**, and keep `exhaustiveness = 8`. |
| **Should I run PDBFixer on every PDB?** | No — only repair when Step 3 flags missing heavy atoms **`≤ 8 Å` from the binding pocket**. Distal loops (`> 15 Å`) are safe to ignore for rigid docking. |
| **3D view blank or `Open 3D in Browser` issue** | Ensure `qt6-webengine` is installed in the environment, or use **Open 3D in Browser** (uses loopback `127.0.0.1`). |
| **Old project still shows `QC Failed` after upgrade** | Re-run **Step 5 (Prep)** and **Step 7 (Docking)** with **Use Cache** unchecked so refreshed InChIKey and tethered `MMFF94s` strain update the audit. |
| **Inspector or log drawer feels cramped** | Dock the inspector to **Bottom** or **Float**, close the 2D or 3D sub-panel independently, or collapse the Activity Log drawer back to `32px`. |
| **Resetting global defaults** | Open **Settings → Reset Defaults → Save Configuration**. |
