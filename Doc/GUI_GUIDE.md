# CarbonDock GUI User Guide

A practical, step-by-step manual for running trustworthy single-engine and multi-engine consensus docking studies with the **CarbonDock** desktop application (`v1.3.0`).

---

## 1. Installing & Launching CarbonDock

### Pre-Built Native Installers (Recommended for End Users)
Download the installer matching your OS from **[GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)**:
- **Windows:** `CarbonDock-*-Windows-x86_64.exe` (launch via `Launch_CarbonDock.bat`)
- **macOS:** `CarbonDock-*-MacOSX-*.pkg` (launch via `CarbonDock.command`)
- **Linux:** `CarbonDock-*-Linux-x86_64.sh` (creates a desktop launcher)

### From Source (Conda / Mamba)
```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
conda env create -f environment.yml          # Windows / Linux / macOS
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

---

## 2. Interface Overview (Start Lobby & Dual UI)

CarbonDock launches into a clean **Start Lobby** where you choose your project folder and preferred interface mode (your last-used mode is pre-selected):

- **Basic — Autopilot (3-Screen Guided Workflow):** Designed for bench medicinal chemists:
  1. **Setup & Preset:** Visual 3-stage pipeline readiness banner, load a local PDB/mmCIF or fetch by RCSB PDB / UniProt ID (with metadata chips), add ligand files or paste SMILES with a **live RDKit 2D thumbnail preview** (`MW / logP / QED`), review the default pocket (centered on the co-crystallized ligand with chemical name lookup, or Auto-Pocket fallback on apo targets), choose framed-icon **`Quick Screen`**, **`Balanced`**, or Redock-Gate-locked **`Protocol-Validated`**, and inspect the readiness pills + auditable Autopilot plan.
  2. **Run Autopilot:** Balanced 2-column screen pairing the live 4-stage pipeline checklist (domain icons, active stage highlight, elapsed timer, Cancel support) with a mirrored read-only **Run Summary** card.
  3. **Results & Evidence:** Shares the full ranking, PLIP, 6-Dimension Evidence Profile, and exports view with a **toggleable** `3Dmol.js` panel (starts hidden; click **Show 3D View** to inspect poses in 3D, or open interactively in your browser via loopback `127.0.0.1`).
- **Advanced — 8-Step Workbench:** Full computational control with an **always-visible** offline `3Dmol.js` viewer in Step 8.
- **Persistent Header Mode Switch:** Toggle **`Basic | Advanced`** or click **Lobby** anytime in the slim top header bar without losing project state.

### Shell Components
- **Slim Top Header Bar (`42px`):**
  - **CarbonDock logo & active project pill**
  - **Engine / Consensus badge** (e.g., `Single • AutoDock Vina` or `Consensus • 2 Engines`)
  - **`Basic | Advanced` mode switch & `Lobby` button**
  - **Environment** — opens the 3-tab Environment & Plugin Manager
  - **Settings** — opens the 7-category Global Default Settings dialog (saved to `config.json`)
  - **Light / Dark theme toggle** (Pine-Emerald palette, bundled IBM Plex Sans & Mono fonts, dynamic `ThemedIconEngine` SVGs)
  - **New / Reset** — resets cleanly back to the Start Lobby (asks before cancelling running jobs)
  - **About** — version, license, and citation copy
- **Horizontal 8-Stage Icon Stepper Rail (Advanced, `46px`):** Domain SVG icons per stage (green checkmarks on completion, warning/error badges), active bottom emerald bar, chevron dividers, auto-compacting labels below `1360px`, plus the **Inspector** toggle button.
- **Closable, Resizable & Redistributable 3D+2D Molecular Inspector (Advanced):** Stacks the shared `3Dmol.js` viewport and step-aware 2D panels, synchronized via `SelectionStore`. Independently close/restore 3D or 2D panels, or redistribute the inspector to **Right**, **Left**, **Bottom (horizontal `3D | 2D`)**, or a **Floating Window**:
  - **Step 3 (Receptor):** 3D protein only + 1-letter **Sequence Viewer** with pocket highlights and missing-residue gap markers.
  - **Steps 4–5 (Ligands / Prep):** 3D ligand conformer + **2D Kekulé depiction** (duplicate inline previews automatically hide when the inspector is open).
  - **Step 6 (Pocket & Box):** 3D protein with auto-extracted orange co-crystal ligand framed inside the cyan wireframe search box + **residue-only 2D Pocket Diagram** (real 2D ligand center, `Chain` + role class pills, zero distance/interaction clutter, SVG exportable).
  - **Step 8 (Results):** Labeled 3D PLIP interactions + organic **2D Interaction Diagram** (transparent Kekulé center, LigPlot hydrophobic eyelash arcs, capsule pills) toggleable with the **6-Dimension Evidence Profile**.
- **Loading Overlay & Animations Control:** Lightweight 30 FPS `MolecularSpinnerWidget` and centered `LoadingOverlayWidget` with an inline **Stop Animation** button (plus header toggle persisted in `config.json`) paired with lazy step hydration for smooth transitions.
- **Per-Step Collapsible `Step Settings` Panel:** Every step exposes its relevant settings initialized from `config.json`, stored per-project inside the project manifest (`project.carbondock.json`) and SQLite database (`<project>.cdock`), with a one-click **Save as Default** button.
- **Per-App Filterable Activity Log Bar & Drawer (`32px` collapsed):** Shows tonal `Info / Process / Warn / Error` count chips and expands into a dark monospace console (`#0F1419`) with independent per-tool source filters (`App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`), severity toggles, live search, clear, and `.log` export. Terminal startup/lifecycle diagnostics are controlled via `CARBONDOCK_LOG_LEVEL`.

---

## 3. Environment Manager & Global Default Settings

### Environment Dialog (3 Tabs)
Accessible from the top header bar or automatically offered via **"Install Now..."** popups whenever a required engine or optional plugin is missing:
1. **Conda / Binaries:** `vina`, `smina`, `gnina`, `autodock4`, `autogrid4`, `fpocket`, `obabel`, `pdb2pqr`, `pymol`, `AD4Zn.dat`.
2. **Python (pip):** `PySide6`, `Bio`, `rdkit`, `gemmi`, `meeko`, `openbabel`, `plip`, `pyKVFinder`, `dimorphite-dl`, `scipy`, `pandas`, `lxml`, `xlsxwriter`, `numpy`.
3. **Plugins:** Standalone **`p2rank`** (ML pocket predictor, requires Java JRE 11+), optional **`pdbfixer`** (`pdbfixer + openmm` from `conda-forge`), **`posebusters`**, **`spyrmsd`**, and isolated **`admet-ai`**.

Each row supports **Browse...** (for binaries), **Install... / Reinstall** (with confirmation and a live progress dialog featuring HTTP download resume & cancel), and clickable paper citations. Click **Scan Folder for Tools...** to recursively register binaries in any folder.

### Global Default Settings (Left Sidebar Categories)
Settings changed here apply to **new** projects only (existing projects keep their own saved settings):
- **Optimal defaults out of the box:** `exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, `protonation.program = "auto"` (uses `Dimorphite-DL` when installed, else Open Babel), `PDB2PQR forcefield = AMBER`, `pH = 7.4`, `consensus.method = "ecr"`, `pose_rmsd_cutoff = 2.0 Å`.

---

## 4. Step-by-Step Guided Workflow

### Step 1 — Project
- Create a **New Project** by choosing a folder and project name.
- CarbonDock creates:
  - `project.carbondock.json` (human-readable manifest, schema v1.1, backward-compatible with v1.0)
  - `<project>.cdock` (transactional **SQLite 3** store holding 8-level molecular identity lineage, pose audits, provenance log, and SHA-256 docking cache)
  - `input/` and `results/` folders
- Or click **Open Project...** to load any `.carbondock.json` or `.cdock` file, or pick from **Recent Projects**.

### Step 2 — Engines & Consensus
- Select **1 engine** (Single mode) or **2+ engines** (Consensus mode) from:
  - **AutoDock Vina** (uses CLI `vina` or in-process Python `vina` API)
  - **Smina** (supports `vinardo`, `vina`, and custom scoring)
  - **GNINA** (CNN pose scoring; choose `cnn_model` such as `default` or `fast`, `cnn_scoring`, and **Force CPU `--no_gpu`** on CPU-only machines)
  - **AutoDock4** / **AutoDock4Zn** (requires both `autodock4` and `autogrid4`; shows `"Missing autogrid4"` pill if `autogrid4` is absent)
- Configure inline per-engine parameters (`exhaustiveness`, `num_poses`, `seed`, `CPU`, scoring function).
- When 2+ engines are selected, choose the **Consensus Method** (`ECR` default, `Mean Rank`, or `Z-Score`), `ECR sigma`, and the pose agreement RMSD cutoff (`2.0 Å`).

### Step 3 — Receptor
- **Load Target (and optional Off-Target)** via:
  - **Browse...** for local `.pdb`, `.ent`, `.cif`, `.mmcif`, or `.pdbqt` files (powered by **`Gemmi`** for mmCIF).
  - **Fetch PDB / AF** using either a 4-character **RCSB PDB ID** (e.g., `1M17`, `4ASD`) or a **UniProt ID** (e.g., `P00533`, fetches the latest AlphaFold DB model dynamically and flags low-confidence pLDDT).
- **Chain Focus:** Check specific chains (e.g., **Chain A Only**) or keep **All Chains**.
- **HETATM Curation:**
  - **Biological Cofactors** (`HEM`, `NAD`, `FAD`, `ATP`, `GTP`, `SAM`, `PLP`, `COA`, `GSH`, etc.) — keep in receptor or drop.
  - **Metal Ions** — individual checkboxes and editable partial charges.
  - **Co-Crystal Ligands** — click **Redock Co-Crystal** to extract the bound ligand, set it as the redocking RMSD reference, and automatically add it to Step 4 Ligands.
- **Crystallographic Waters:** Optionally retain waters within a configurable distance (default `4.5 Å`) of the reference/co-crystal ligand.
- **Pocket-Proximity Receptor Health Banner:** Automatically detects altlocs, chain breaks, missing backbone atoms, and missing side-chain heavy atoms, classifying them relative to the selected co-crystal ligand or docking box:
  - **≤ 8 Å (Near Pocket):** Warning banner + **`Repair Missing Atoms (Recommended)...`**.
  - **8–15 Å (Mid-range):** Standard warning banner with optional repair.
  - **> 15 Å (Distal):** Green banner noting **"Distal Notes Only — Safe to Ignore"** for rigid-receptor docking.
  - Click **Repair Missing Atoms (PDBFixer)...** for controlled opt-in repair (writes a `_repaired.pdb` copy and never modifies the original). If `PDBFixer` is not installed, click **Install Now...** in the popup.

### Step 4 — Ligands
- **Add Files / Add Folder:** Supports `.sdf`/`.sd`, `.mol`, `.mol2`, `.smi`/`.smiles`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`. Protein/macromolecular structures are automatically blocked by the ingestion validator.
- **Embedded Paste SMILES Drawer:** Paste `SMILES [name]` (CSV/TSV/whitespace-tolerant) for live RDKit validation, canonical SMILES deduplication, chiral-center warning badges, and instant 2D preview.
  - Undefined chiral centers are flagged **off by default**; optionally enable stereo enumeration (up to `4` stereoisomers).
- **MedChem Descriptors & Filtering:** Computes `MW`, `cLogP`, `HBD`, `HBA`, `TPSA`, `RotBonds`, `QED`, `Fsp3`, `PAINS`, `Brenk` alerts, `unspecified_chiral_centers`, and Morgan `Tanimoto (Tc)` vs. the active reference ligand.
- **2D Structure Preview:** Kekulé aromatic rendering in both Light and Dark themes, resizable viewer, PNG export.

### Step 5 — Preparation & QC
- Runs receptor and ligand preparation sequentially/in parallel with streaming logs showing the exact backend used for each step:
  - **Receptor:** Altloc resolution, chain/cofactor/metal/water curation, **PDB2PQR + PROPKA** (`AMBER`, target pH; Open Babel fallback if unavailable), and **Meeko** `mk_prepare_receptor` (or Open Babel `-xr` fallback) into `.pdbqt`.
  - **Ligands:** Salt stripping, tautomer canonicalization, **Dimorphite-DL** pH protonation (when `auto`/`dimorphite_dl` and installed, else Open Babel `-p`), RDKit 3D embedding, and **Meeko** PDBQT generation (preserving SMILES metadata).
- Records the **8-level molecular identity lineage** (`compound_id`, `original_smiles`, `standardized_smiles`, `inchikey`, `state_id`, `conformer_id`, `atom_map_id`, `pose_id`) inside `<project>.cdock` and displays pre-docking QC readiness.

### Step 6 — Pocket & Search Box
Choose a box mode:
- **Automatic / Pocket Detection:** Runs **`auto`** (uses **Consensus (`pyKVFinder` + `fpocket`)** when both are available, falling back to single detector or built-in), **`consensus`**, **`pyKVFinder`**, **`fpocket`**, standalone **`p2rank`** plugin (requires Java 11+), or **`builtin`**. If a selected backend is missing, click **Install Now...** in the popup.
  - Ranked table shows `Rank`, `Pocket ID`, `Backend`, `Agreement`, `Volume`, `Center`, `Box Size`, `Ligand Fit (%)`, and lining residues.
- **Co-Crystal Hetero:** Automatically synced to the reference ligand chosen in Step 3.
- **Residue Picker:** Enter `Chain:ResName:Number` selections with live validation.
- **Custom Box:** Edit center `(X, Y, Z)`, size `(X, Y, Z)`, and AutoDock spacing (`0.375 Å`).
- Click **Preview in PyMOL** to inspect the receptor, pocket residues, and search-box wireframe in 3D.
- Click **Compute Boxes & Continue** to advance to Step 7.

### Step 7 — Run Docking
- Displays a live **Ligand × Engine** status matrix.
- **Use SHA-256 Docking Cache** (enabled by default): Reuses completed poses from `<project>.cdock` whenever the receptor, ligand, box, engine, and parameters match exactly (and pose files exist on disk).
- **Controls:** Parallel workers, Skip failed ligands, Auto-run PLIP (Top N poses), **Start Docking**, **Cancel**, and **Re-run Failed**.
- After docking completes, CarbonDock reconstructs docked poses with preserved bond orders (`.sdf` + `CONECT` `.pdb`), computes redocking RMSD when a reference ligand is set, calculates consensus rankings (if 2+ engines ran), and executes the **5-Layer Pose Audit**.

### Step 8 — Results Analysis (3 Sub-Pages)
1. **Docking & Poses:** Single or consensus ranking (switch between **ECR**, **Mean Rank**, and **Z-Score** live without re-docking), all **GNINA** columns (`GNINA Affinity`, `CNN Score`, `CNN Affinity`, `CNN_VS`, `GNINA Intramol`), `Est. Ki`, `cLE`/`cLLE`/`cBEI`/`cSEI`, `QED`, `Ref RMSD (Å)`, `Pose Audit`, embedded PLIP/Batch PLIP table, and 6-Dimension Evidence Profile.
2. **SAR & MedChem:** 2×2 HiDPI SVG charts (efficiency scatter, engine correlation, descriptor distributions, interaction hotspots), scrollable **Residue Interaction Fingerprint (IFP) Matrix**, and **MedChem Developability** summary strip (`QED`, `Fsp³`, `MMFF94s Strain`, `PAINS / Brenk`).
3. **Exports & Reproducibility:** Checkable campaign artifacts (**4-sheet `.xlsx`**, **Standalone Interactive `.html`**, **`.pml / .svg` publication figures**, **`.carbondock.zip` reproducibility bundle**, optional **`.csv`**), live auto-generated **Methods** paragraph, and **BibTeX** citation preview/copy.
  - **Honest scientific labels:** Cross-engine `RMSD ≤ 2.0 Å` is reported as **High Pose Agreement** (not experimental affinity or confidence). Cross-target differences are computational score gaps, not thermodynamic $\Delta\Delta G$.
- **5-Layer Pose Audit & Redock Gate:** Hover over any **Pose Audit** cell (`Evidence Consistent`, `Review Required`, or `QC Failed`) to inspect:
  1. Chemical Identity (bond orders & InChIKey connectivity match vs. prepared SDF)
  2. Structural Compatibility (box containment & receptor steric clashes)
  3. Physical Plausibility (optional `PoseBusters` checks)
  4. Conformational Strain (heavy-atom-tethered `MMFF94s` local relaxation vs. unconstrained energy)
  5. Binding-Mode Evidence (Redock Gate `≤ 2.0 Å`, PLIP contact recovery %, cross-engine RMSD)
- **3D Visualization in PyMOL:**
  - **PyMOL** — opens receptor + selected pose(s)
  - **Align Ref** — superposes docked pose(s) onto the co-crystal reference ligand
  - **Overlay Engines** — overlays top poses from every engine in consensus mode
- **Embedded PLIP & Batch PLIP:** Inspect H-bonds, hydrophobic contacts, $\pi$–$\pi$, cation–$\pi$, salt bridges, halogen bonds, metal complexes, and water bridges directly inside the app.
- **SAR Charts & Analytics Tab:** Interactive pure-Python SVG charts (efficiency scatter, correlation, score distribution, interaction hotspots) rendered crisply in Light and Dark themes.
- **Export Series...** opens an **Export Options Dialog**:
  - **Excel Workbook (`.xlsx`)** *(default: on when `XlsxWriter` installed)* — 4 formatted sheets with frozen headers, auto-fitted widths, and `Yes`/`No` booleans:
    1. `Docking Results`
    2. `Ligand Properties`
    3. `Interaction Fingerprint`
    4. `Detailed Interactions`
  - **Interactive HTML Report (`.html`)** *(default: on)*
  - **Interaction Fingerprint Heatmap (`.svg`)** *(default: on when PLIP reports exist)*
  - **Citations (`.txt`)** *(default: on)*
  - **Plain-text CSV tables (`.csv`)** *(default: off — optional for R, Python, DataWarrior, KNIME)*
- **Repro Bundle...:** Exports a verifiable **`.carbondock.zip`** containing the manifest, workflow JSON, tool/package versions, SHA-256 checksums, structures, results, BibTeX citations, and an auto-generated Methods paragraph.

---

## 5. Quick Troubleshooting

- **Missing tool or plugin popup:** Click **Install Now...** directly in the popup, or open **Environment** in the top header bar.
- **`AD4` / `AD4Zn` says `Missing autogrid4`:** Both `autodock4` and `autogrid4` are required on Linux/macOS (install via Bioconda or click **Install...** in Environment).
- **Slow GNINA runs on CPU:** Choose **CNN Model = `fast`** and enable **Force CPU (`--no_gpu`)**, or reduce `exhaustiveness` from `32` to `8` (default).
- **Should I run PDBFixer on every PDB?** No — only click **Repair Missing Atoms** when Step 3 flags missing heavy atoms **≤ 8 Å from the binding pocket**. Distal surface loops/tails (`> 15 Å`) are safe to ignore for rigid docking.
- **Existing project still shows old `QC Failed` after an upgrade:** Re-run **Step 5 (Preparation & QC)** and **Step 7 (Docking)** (or uncheck **Use Cache**) so the refreshed prepared InChIKey and tethered `MMFF94s` strain overwrite the old audit entry.
- **Resetting defaults:** Open **Default Settings**, click **Reset Defaults**, and click **Save Configuration**.
