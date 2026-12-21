# CarbonDock User Manual

**CarbonDock** is a cross-platform (**Windows, Linux, and macOS**) Python 3.10+ / PySide6 molecular docking and protein-ligand interaction profiling suite distributed under the GNU GPLv3 ([LICENSE.txt](../LICENSE.txt)).

---

## 1. Core Docking & Analysis Capabilities

1. **Multi-Engine Docking & Deep-Learning Scoring**: Run **AutoDock Vina 1.2.x** (CLI or Python API with affinity-map reuse across sequential batch ligands), **AutoDock4 / AutoDock4Zn** (shared AutoGrid4 map cache), **Smina**, and **GNINA (CNN)** with selectable CNN models (`default`, `fast`, `crossdock_default2018`, `dense`), `--no_gpu`, reproducible `seed = 42`, and `exhaustiveness = 32`.
2. **Multi-Ligand Series Screening, SMILES Lists & Ligand Validation**: Ingest `.sdf`/`.sd`, `.mol`, `.mol2`, `.smi`/`.smiles`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`, and folders. A built-in protein/macromolecule validator blocks receptor PDB/PDBQT/MOL2 files or complexes from being accidentally added as ligands. Automated preparation performs salt/counterion stripping, stereo-preserving tautomer canonicalization (1D/2D inputs), 3D conformer generation, two-step pH protonation into Meeko/Open Babel PDBQT, neutral physicochemical descriptors, and Lipinski/Veber/PAINS filtering.
3. **Native In-Process PLIP Profiling & SVG IFP Heatmaps**: Execute single-pose PLIP or **Batch PLIP (Top N Poses)** across completed ligands. Both Batch PLIP and the GUI **Export Series (CSV / IFP / XLSX / SVG)...** button export target-/engine-prefixed CSV summaries, Interaction Fingerprint (IFP) matrices, styled `.xlsx` workbooks, standalone **SVG IFP heatmaps**, and paper-only `citations.txt`. Exports automatically discover on-disk `report.xml` files even after reopening a saved project.
4. **Automatic Binding-Site Detection & Co-Crystal Redocking Validation**: Detect cavities with **`pyKVFinder`**, optional **`fpocket`**, or the built-in geometric cavity detector scored for ligand volume fit. Fetch Target/Off-Target receptors directly by 4-character **RCSB PDB ID** (e.g., `4ASD`), extract bound ligands with **Redock Co-Crystal...**, compute symmetry-corrected heavy-atom `Ref RMSD (A)`, and visualize superpositions via **Align Co-Crystal in PyMOL**.
5. **Headless CLI Automation (`carbondock-cli`)**: Run complete JSON workflows and standalone chemistry/PLIP/RMSD utilities without opening the GUI.
6. **Cross-Platform Packaging, Tool Discovery & Workspace**: Native Conda `constructor` installers (`.exe`/`.pkg`/`.sh`), Environment tool browser/scanner with clickable citations, Light/Dark themes, and optional RDKit **2D ligand structure preview** (Kekulé aromatic rings, high-contrast Dark mode, resizable viewer, OS image viewer launch, and PNG export).

---

## 2. Graphical Workflow Overview

CarbonDock provides these top-level tabs:
1. **Lobby**: Quick-launch cards for **AutoDock Vina**, **AutoDock4**, **AutoDock4Zn**, **Smina**, **GNINA (CNN)**, and **Results & PLIP**, live optional-engine status pills, and a **Recent Projects** strip.
2. **Docking Workflow (Vina / AD4)**: 3-step pipeline:
   - **1. Project & Inputs**: Set project name, folder, mode (`Simple`, `Off-Target`, `Score Only`, `Batch Series`), physiological pH (`7.4`), target/off-target receptors (browse local `.pdb`/`.pdbqt` files or fetch by 4-character RCSB PDB ID; keep metals / Zn²⁺), and ingest single or multi-molecule ligand libraries (including `.smi`/`.smiles`/`.csv`/`.tsv` SMILES lists). The protein validator rejects receptors/complexes accidentally dropped into the ligand list, while keeping valid ligands in mixed folders. Use **Redock Co-Crystal...** to extract a co-crystallized ligand as both docking input and RMSD reference. When RDKit is installed, selecting a ligand shows a **2D Structure Preview** with Kekulé aromatic rings; click the preview (or **Open**) to view full size, toggle white/dark background, launch in your OS image viewer, or save a PNG.
   - **2. Search Space**: Define the docking grid box via **Automatic (Binding Site Detection)** (`pyKVFinder`, optional `fpocket`, or built-in detector scored for **Ligand Fit (%)**), **Hetero / Co-crystal Ligand**, **Selected Residues** (`Chain:Res:Number`), or **Custom Box**.
   - **3. Run & Progress**: Execute docking, monitor live per-ligand status/affinity/CNN scores and streaming engine output in the **Log Dock**, cancel cleanly, or re-run failed ligands. Parallel Vina/Smina batches automatically budget CPUs per worker, and sequential Vina Python API batches reuse affinity maps across ligands.
3. **Smina** & **GNINA (CNN)** tabs: Always visible in the main tab bar and activated automatically once `smina` or `gnina` executables are configured. Both expose scoring function selection (`default`, `vina`, `vinardo`, `ad4_scoring`, `dkoes_scoring`, `dkoes_fast`), **CNN Scoring** (`rescore`, `refinement`, `all`, `none`), **CNN Model** (`default`, `fast`, `crossdock_default2018`, `dense`), **Force CPU (`--no_gpu`)**, CPU count, exhaustiveness, pose count, and **Seed** right above the 3-step workflow.
4. **Results & PLIP**:
   - **Ligand Series Ranking** & **Poses for Selected Ligand**: Default engine-aware ranking (`CNNscore` descending for GNINA; `affinity_kcal` ascending for Vina/Smina/AD4) with Affinity, CNN Score, CNN Affinity, $K_i$, LE, `Ref RMSD (A)`, H-Bonds, Total PLIP interactions, and Off-Target Selectivity.
   - **Redocking Validation**: Compute symmetry-corrected heavy-atom in-pocket RMSD via **Redock RMSD...** and inspect superposition in 3D via **Align Co-Crystal in PyMOL**.
   - **PLIP Protein-Ligand Interactions & Exports**: Run **PLIP (Selected Pose)** or **Batch PLIP (Top N Poses)** across all completed ligands, filter by interaction type (`hbond`, `hydrophobic`, `pi_stack`, `pi_cation`, `salt_bridge`, `water_bridge`, `halogen`, `metal`), open in PyMOL, or export target-/engine-prefixed **CSV**, **Interaction Fingerprint (IFP)** matrices, styled **XLSX** workbooks, **SVG IFP heatmaps**, and paper-only `citations.txt`. If no PLIP reports exist yet when exporting, the GUI notifies you to run PLIP first.
5. **Configuration**: Customize and persist **Appearance** (`Light` / `Dark` theme), **PDB2PQR Force Field** (`AMBER`), **Vina/Smina/GNINA** defaults (`exhaustiveness = 32`, `seed = 42`, `num_poses = 10`), **AutoDock4** GA settings, **Ligand Standardization & Protonation** (`strip_salts = True`, `standardize_tautomers = True`, `enabled = True` at pH 7.4, `obabel`/`meeko`), **PLIP**, **Batch**, and **Log** preferences.
6. **Environment**: Live dependency audit, tool path browser/scanner, and clickable citation links for CarbonDock and all installed scientific packages and external tools.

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
carbondock-cli detect-pockets Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb --ligand Doc/Tutorials/II_Off-Target_Docking/sar405.pdb
carbondock-cli prep-receptor 4ASD --out ./prep --ph 7.4 --ff AMBER   # or a local receptor.pdb
carbondock-cli prep-ligands ligands.sdf --out ./prep --ph 7.4
carbondock-cli run Doc/Tutorials/VI_Batch_PLIP_and_GNINA/workflow_batch.json
carbondock-cli export-plip results/*/plip/pose_01/report.xml --out ./export
carbondock-cli ifp-heatmap results/*/plip/pose_01/report.xml --out ./ifp_heatmap.svg
carbondock-cli rmsd reference.pdb docked_pose.pdb
```
