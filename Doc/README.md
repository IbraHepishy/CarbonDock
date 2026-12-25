# CarbonDock User Manual

**CarbonDock** is a cross-platform (**Windows, Linux, and macOS**) Python 3.10+ / PySide6 molecular docking and protein-ligand interaction profiling suite distributed under the GNU GPLv3 ([LICENSE.txt](../LICENSE.txt)).

---

## 1. Core Docking & Analysis Capabilities

1. **Unified 8-Step Guided GUI & Per-Step Settings**: Collapsible left vertical stepper rail, slim top header bar, minimized 32 px bottom activity log bar with expandable drawer, Light/Dark themes, and collapsible per-step `Step Settings` synchronized with `config.json` and `project.carbondock.json` (schema v1.1, backward-compatible with v1.0).
2. **Multi-Engine & Consensus Docking**: Run 1 engine or 2+ selected engines (**AutoDock Vina 1.2.x**, **AutoDock4 / AutoDock4Zn**, **Smina**, **GNINA (CNN)**) with selectable CNN models (`default`, `fast`, `crossdock_default2018`, `dense`), `--no_gpu`, reproducible `seed = 42`, `exhaustiveness = 32`, live ligand×engine progress matrix, ECR/Mean-Rank/Z-Score live consensus re-ranking, cross-engine pose agreement RMSD, LE/LLE/BEI/SEI indices, and PyMOL consensus pose overlay.
3. **Focused-Target Receptor Curation, Paste SMILES & MedChem Descriptors**: Fetch Target/Off-Target receptors locally or by 4-character **RCSB PDB ID** (with mmCIF fallback), filter chains, curate cofactors/metals (editable charges)/waters, inspect receptor health warnings, ingest `.sdf`/`.sd`/`.mol`/`.mol2`/`.smi`/`.smiles`/`.csv`/`.tsv`/`.pdb`/`.pdbqt`/`.xyz`/`.cml`/folders or paste SMILES directly with live RDKit validation & deduplication, block proteins dropped as ligands, compute `QED`/`Fsp3`/`PAINS`/`Brenk`/chiral warnings/Tanimoto similarity, and preview 2D structures (Kekulé aromatic rings, Dark mode, PNG export).
4. **Native In-Process PLIP Profiling, SAR Charts & Offline HTML Report**: Execute single-pose or **Batch PLIP (Top N Poses)** across completed ligands with target-/engine-prefixed CSV summaries, IFP matrices, styled `.xlsx` workbooks, standalone **SVG IFP heatmaps**, pure-Python **SAR Charts**, self-contained offline interactive **HTML reports**, and paper-only `citations.txt`.
5. **Automatic Binding-Site Detection & Co-Crystal Redocking Validation**: Detect cavities with **`pyKVFinder`**, optional **`fpocket`**, or the built-in geometric cavity detector scored for ligand volume fit, extract bound ligands with **Redock Co-Crystal** (synced across Steps 3, 4, and 6), compute symmetry-corrected heavy-atom `Ref RMSD (A)`, and visualize superpositions via **Align Co-Crystal in PyMOL**.
6. **Headless CLI Automation & Cross-Platform Packaging**: Reproducible JSON workflows (`carbondock-cli run`) supporting consensus docking, receptor curation, inline SMILES, and HTML reports, standalone CLI utilities, native Conda `constructor` installers (`.exe`/`.pkg`/`.sh`), and cross-platform GitHub Actions CI.

---

## 2. Graphical Workflow Overview

CarbonDock provides a unified **8-Step Guided Shell** with a slim top header bar (**Project pill**, **Engine/Consensus badge**, **Default Settings**, **Environment**, **Light/Dark toggle**, **New/Reset**, **About**), a collapsible left vertical **Stepper Rail** with live status icons, and a minimized 32 px bottom **Activity Log Bar** (with Warn/Err counters and an expandable drawer). Each step includes a collapsible **Step Settings** panel initialized from `config.json` with a **Save as Default** action:

1. **Project**: Create a new project folder/name or open an existing `project.carbondock.json` / Recent Projects entry.
2. **Engines & Consensus**: Select 1 engine (**Single**) or 2+ engines (**Consensus**) from **AutoDock Vina**, **AutoDock4**, **AutoDock4Zn**, **Smina**, and **GNINA**, with inline per-engine parameter cards (scoring function, CNN model/scoring, `--no_gpu`, exhaustiveness, seed, CPU count) and consensus settings (ECR, Mean Rank, Z-Score, pose RMSD cutoff).
3. **Receptor**: Browse local `.pdb`/`.pdbqt` files or fetch by 4-character **RCSB PDB ID**, optionally enable an Off-Target receptor, select chains to focus on, classify & curate **Biological Cofactors**, **Metal Ions** (editable charges), **Co-Crystal Ligands** (one-click **Redock Co-Crystal**), and distance-based crystallographic waters, and review pre-prep structural health warnings (altlocs, chain breaks, missing backbone atoms).
4. **Ligands**: Add multi-format files/folders or use the embedded **Paste SMILES** drawer (live RDKit validation, canonical SMILES deduplication, optional undefined stereoisomer enumeration off by default with warning badge), inspect MedChem descriptors (`MW`, `LogP`, `QED`, `Fsp3`, `PAINS`/`Brenk`, chiral centers, Tanimoto vs. reference), apply MedChem library filters, and view **2D Structure Previews**.
5. **Preparation & QC**: Run receptor + ligand preparation (salt stripping, tautomer canonicalization, RDKit 3D embedding, pH `7.4` protonation, Meeko/Open Babel PDBQT) and review pre-docking QC readiness.
6. **Pocket & Search Box**: Detect and rank binding pockets via **`pyKVFinder`**, optional **`fpocket`**, or the built-in detector scored for **Ligand Fit (%)**, select a co-crystal hetero ligand (automatically synced to the Step 3/4 chosen reference), pick residues (`Chain:Res:Number`), or set a custom box, and preview the box in **PyMOL**.
7. **Run Docking**: Execute single-engine or sequential multi-engine batch docking with a live ligand×engine progress matrix, streaming log output, cancel, re-run failed ligands, and optional automatic post-docking PLIP.
8. **Results Analysis**: Unified single or consensus ranking table (with all GNINA score columns: `Affinity`, `CNN Score`, `CNN Affinity`, `CNN_VS`, `Intramol`, plus `Est. Ki`, `LE`, `LLE`, `BEI`, `SEI`, `QED`, `Ref RMSD (A)`, PLIP counts, and Selectivity), engine pose switcher, interactive **Redock RMSD...** confirmation & **Align Co-Crystal in PyMOL**, **PyMOL Consensus Overlay**, embedded **PLIP** interactions & **Batch PLIP (Top N Poses)**, integrated **SAR Charts & Analytics** tab, and exports (**CSV**, **IFP**, **XLSX**, **SVG IFP heatmap**, **offline HTML report**, and `citations.txt`).

Global **Default Settings** (appearance, PDB2PQR force field, per-engine defaults, protonation, consensus, PLIP, batch) and **Environment** (live dependency audit, tool path browser/scanner, clickable scientific citations) are accessible anytime from the top header bar.

---

## 3. Understanding Affinity, CNN Scores, Redocking RMSD, and Reproducibility

- **Reproducibility (`seed`)**: AutoDock Vina, Smina, and GNINA use stochastic Monte Carlo optimization. CarbonDock sets a default fixed `seed = 42` and `exhaustiveness = 32` so repeated runs on the same machine reproduce poses and energies cleanly; set `seed = 0` for unseeded random trajectories.
- **Vina vs. GNINA Affinities**:
  - `Affinity (kcal/mol)`: Empirical free-energy estimate (more negative = stronger). Even on identical inputs, Vina 1.2.x and GNINA (forked from Smina / Vina 1.1.2) differ slightly due to scoring potential and grid differences.
  - `CNN Score`: GNINA's 0–1 neural probability that a pose is within 2 Å RMSD of a native crystal binding mode. GNINA and CarbonDock rank GNINA poses by `CNN Score` (pose 1 is the highest-CNN pose, even if another pose has a slightly lower Vina energy).
  - `CNN Affinity`: GNINA's neural-predicted binding potency in $pK_d / pK_i$ units (higher positive = stronger; e.g., `8.0` corresponds to ~`10 nM`).
- **Heavy-Atom Redocking RMSD**: Computed on heavy atoms only (all hydrogens excluded) via RDKit symmetry-corrected in-place `CalcRMS` (with a pure-Python element-grouped assignment fallback). A redocked pose within **< 2.0 Å** of the co-crystallized ligand is the standard benchmark for reproducing a native binding mode.
- **GNINA CPU Performance**: On CPU-only systems, select **CNN Model = `fast`** (or enable **Force CPU (`--no_gpu`)** to skip CUDA probing) to significantly reduce per-ligand scoring time.

---

## 4. Managing External Engines & Tools

CarbonDock searches `CARBONDOCK_BIN_DIR`, bundled `bin/<win|linux|macos>/`, your Python/Conda `Scripts` or `Library/bin` (Windows), system `PATH`, and user-saved overrides in `config.json`:

| Tool | Role | Notes |
| :--- | :--- | :--- |
| **`vina` / Python `vina`** | AutoDock Vina 1.2.x | Built-in Python API fallback if no `vina` CLI binary is found |
| **`smina`** | Smina docking & custom scoring | Standalone binary; optional |
| **`gnina`** | GNINA CNN-scored docking | Standalone binary; optional |
| **`autodock4` / `autogrid4`** | AutoDock4 & AutoDock4Zn | AutoGrid4 maps are cached across batch ligands |
| **`obabel`** | Structure conversion & protonation | Used alongside RDKit & Meeko |
| **`pdb2pqr`** | Receptor protonation via PROPKA | Uses `AMBER` force field by default |
| **`pymol`** | 3D visualization launcher | Optional for launching sessions from Results |
| **`fpocket`** | Optional cavity detector | Built-in `pyKVFinder` and pure-Python fallback need no external binary |
| **`AD4Zn.dat`** | AutoDock4Zn zinc parameters | Bundled inside `src/carbondock/data/AD4Zn.dat` |

To configure any missing binary:
- **GUI**: Open the **Environment** tab → click **Browse...** next to a tool or **Scan Folder for Tools...** to search a folder recursively.
- **CLI**:
  ```bash
  carbondock-cli set-tool gnina /path/to/gnina
  carbondock-cli scan-tools /path/to/tools
  ```

---

## 5. Cross-Platform Installation & Launch

### Pre-Built Native Installers (End Users — No Conda Required)
Download the installer for your OS from **[CarbonDock GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)** (built with Conda `constructor`):
- **Windows**: `CarbonDock-1.0.0-Windows-x86_64.exe` (launch via `Launch_CarbonDock.bat`)
- **macOS**: `CarbonDock-1.0.0-MacOSX-*.pkg` (launch via `CarbonDock.command`)
- **Linux**: `CarbonDock-1.0.0-Linux-x86_64.sh` (creates a desktop launcher)

### Conda / Mamba (From Source / Cloned Repo)
- **Windows, Linux, and macOS**:
  ```bash
  conda env create -f environment.yml
  conda activate carbondock
  ```
- **Linux and macOS (adds Bioconda `autodock-vina` and `autodock` CLI binaries)**:
  ```bash
  conda env create -f environment-linux-macos.yml
  conda activate carbondock
  ```

### Pip Virtual Environment
```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -e ".[all,dev]"
```

### Building Native Installers (Maintainers)
```bash
conda install -c conda-forge constructor
python packaging/build_constructor.py --offline-wheels --output-dir dist/installers
```
Pushing a `v*` tag triggers `.github/workflows/release-installers.yml` to build and publish Windows, macOS, and Linux installers automatically. For an optional portable bundle, `packaging/build_pyinstaller.py` can be run inside an activated `carbondock` environment.

---

## 6. CLI Quick Reference

```bash
carbondock-cli check-env
carbondock-cli inspect Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb
carbondock-cli detect-pockets Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb --ligand Doc/Tutorials/II_Off-Target_Docking/sar405.pdb
carbondock-cli prep-receptor 4ASD --out ./prep --ph 7.4 --ff AMBER --chains A   # or a local receptor.pdb
carbondock-cli prep-ligands ligands.sdf --out ./prep --ph 7.4
carbondock-cli run Doc/Tutorials/VI_Batch_PLIP_and_GNINA/workflow_batch.json
carbondock-cli export-plip results/*/plip/pose_01/report.xml --out ./export
carbondock-cli ifp-heatmap results/*/plip/pose_01/report.xml --out ./ifp_heatmap.svg
carbondock-cli report runs/MyProject/project.carbondock.json --out ./report.html
carbondock-cli rmsd reference.pdb docked_pose.pdb
```
