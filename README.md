# CarbonDock

**CarbonDock** is a cross-platform (**Windows, Linux, and macOS**) Python 3.10+ & **PySide6** molecular docking, multi-engine consensus, SAR analytics, and protein-ligand interaction profiling suite supporting **AutoDock Vina**, **AutoDock4**, **AutoDock4Zn**, **Smina**, and **GNINA**, with an **8-step guided medicinal chemistry workflow**, **multi-ligand series screening**, **Paste SMILES & MedChem alerts**, **native in-process PLIP profiling with SVG IFP heatmaps**, **standalone offline HTML reports**, **co-crystal redocking validation**, and **RCSB PDB fetching**.

---

## Key Features (Ordered by Importance)

1. **Unified 8-Step Guided Medicinal Chemistry Workflow & Per-Step Settings**
   - Collapsible left vertical stepper rail with live status badges guiding users through **1. Project → 2. Engines & Consensus → 3. Receptor → 4. Ligands → 5. Preparation & QC → 6. Pocket & Search Box → 7. Run Docking → 8. Results Analysis**, paired with a slim top header bar and minimized 32 px bottom activity log bar with an expandable drawer.
   - Collapsible per-step **Step Settings** panels initialized from `config.json`, stored per-project in `project.carbondock.json` (schema v1.1, backward-compatible with v1.0), with one-click **Save as Default**.

2. **Multi-Engine Consensus Docking & Deep-Learning Scoring**
   - Select 1 engine or 2+ engines (**AutoDock Vina 1.2.x**, **AutoDock4 / AutoDock4Zn**, **Smina**, **GNINA (CNN)**) for sequential batch consensus docking with a live ligand×engine progress matrix.
   - Live consensus re-ranking without re-docking using **Exponential Consensus Rank (ECR, default)**, **Mean Rank**, or **Z-Score**, cross-engine heavy-atom **Pose Agreement RMSD** (`≤ 2.0 Å` High Confidence badge), MedChem efficiency indices (**LE**, **LLE**, **BEI**, **SEI**), engine pose switcher, and **PyMOL consensus overlay**.
   - Parses, ranks, and exports `CNNscore`, `CNNaffinity`, `CNN_VS`, and `intramol` alongside empirical Vina affinity (`CNNscore` prioritized for GNINA top-pose selection and post-docking PLIP profiling), with selectable CNN models (`default`, `fast`, `crossdock_default2018`, `dense`), CPU-only execution (`--no_gpu`), reproducible `seed = 42`, and `AMBER` receptor parameterization at pH `7.4`.

3. **Focused-Target Receptor Curation, Paste SMILES & MedChem Descriptors**
   - Per-chain focus checkboxes, HETATM classification into **Biological Cofactors**, **Metal Ions** (with editable charges), and **Co-Crystal Ligands** (one-click **Redock Co-Crystal**), distance-based crystallographic water retention, altloc resolution, and pre-prep receptor health warnings (altlocs, chain breaks, missing backbone atoms).
   - Dedicated embedded **Paste SMILES** drawer with live RDKit validation, canonical SMILES deduplication, optional undefined chiral stereoisomer enumeration (off by default with warning badge), and broad file ingestion (`.sdf`/`.sd`, `.mol`, `.mol2`, `.smi`/`.smiles`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`, folders).
   - Built-in **protein/macromolecule ingestion validator**, salt/counterion stripping, stereo-preserving tautomer canonicalization, two-step 3D + pH protonation into Meeko/Open Babel PDBQT, and extended descriptors (`MW`, `LogP`, `HBD`, `HBA`, `TPSA`, `QED`, `Fsp3`, `PAINS`, `Brenk`, `unspecified_chiral_centers`, Morgan `Tanimoto` similarity vs. reference).

4. **Native In-Process PLIP Profiling, SAR Charts & Offline HTML Reports**
   - Race-free complex assembly (`complex_builder.py`) with interactive single-pose PLIP, **Batch PLIP (Top N Poses)**, target-/engine-prefixed **CSV** summaries, **IFP** matrices, styled **`.xlsx`** workbooks, standalone **SVG IFP heatmaps**, and paper-only `citations.txt`.
   - Step 8 **SAR Charts & Analytics** tab with pure-Python SVG 1.2 Tiny charts and self-contained offline interactive **HTML report** export (`carbondock-cli report`).

5. **Automatic Binding-Site Detection & Co-Crystal Redocking Validation**
   - Cavity detection powered by **`pyKVFinder`**, optional **`fpocket`**, and a built-in geometric cavity detector that scores pockets for ligand volume fit and recommends search boxes.
   - Load Target/Off-Target receptors by browsing local `.pdb`/`.pdbqt` files or fetching directly from **RCSB PDB** by 4-character PDB ID (e.g., `4ASD`).
   - One-click **Redock Co-Crystal** extraction synced across Steps 3, 4, and 6, symmetry-corrected heavy-atom in-pocket RMSD (`Ref RMSD (A)`), interactive reference ligand confirmation on **Redock RMSD**, and **Align Co-Crystal in PyMOL** 3D superposition.

6. **Headless CLI Automation (`carbondock-cli`)**
   - Reproducible JSON batch workflows (`carbondock-cli run workflow.json`) supporting multi-engine consensus, receptor curation (`selected_chains`, `kept_cofactors`, `kept_metals`, `keep_waters`), inline `smiles`, `extract_cocrystal` + `redock_cocrystal`, extended MedChem filters, and automatic HTML report export.

6. **Cross-Platform Packaging, Tool Discovery & Modern PySide6 Workspace**
   - Native full-stack **Conda `constructor`** installers (`.exe`, `.pkg`, `.sh`) with GitHub Actions release automation, plus an **Environment** tab to browse/scan external tools (`smina`, `gnina`, `autodock4`, `autogrid4`, `obabel`, `pdb2pqr`, `pymol`, `AD4Zn.dat`) and view/copy/export scientific tool citations.
   - Clean cross-platform **PySide6** interface featuring **Light & Dark themes**, recent projects dashboard, and optional RDKit **2D ligand structure preview** (Kekulé-rendered aromatic rings, high-contrast Dark mode, resizable viewer, OS image viewer launch, and PNG export).

---

## Installation

### Option A: Pre-Built Native Installer (End Users — Recommended, No Conda Required)
Download the installer for your OS from **[CarbonDock GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)** (built via Conda `constructor` on Windows, macOS, and Linux):
- **Windows**: `CarbonDock-1.0.0-Windows-x86_64.exe` (double-click to install; launch via `Launch_CarbonDock.bat`)
- **macOS**: `CarbonDock-1.0.0-MacOSX-*.pkg` (double-click to install; launch via `CarbonDock.command`)
- **Linux**: `CarbonDock-1.0.0-Linux-x86_64.sh` (`bash CarbonDock-1.0.0-Linux-x86_64.sh`; adds desktop entry)

Each installer bundles the full `carbondock` Python 3.11 runtime (`PySide6`, `RDKit`, `Open Babel`, `PyMOL`, `vina`, `Meeko`, `PDB2PQR`, `pyKVFinder`, and `PLIP`).

### Option B: Conda / Mamba (From Source / Cloned Repo)
```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
conda env create -f environment.yml
conda activate carbondock
```

On **Linux and macOS**, you can use `environment-linux-macos.yml` to also install `autodock-vina` and `autodock` (`autodock4`/`autogrid4`) from `bioconda`:
```bash
conda env create -f environment-linux-macos.yml
conda activate carbondock
```

> **Note on `smina` and `gnina`**: `smina` (older Bioconda `libboost 1.82` conflict with modern `rdkit`) and `gnina` (large CUDA/libtorch footprint) are intentionally not bundled in the default Conda environments. Install either binary standalone if needed on Windows, Linux, or macOS and point CarbonDock to it via **Environment → Browse...** or `carbondock-cli set-tool`.

### Option C: Virtual Environment + `pip`
```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -e ".[all,dev]"
```

Verify your environment and external binaries:
```bash
carbondock-cli check-env
```

### Locating External Tools (Any OS)
- **In the GUI**: Open the **Environment** tab and click **Browse...** next to any tool or **Scan Folder for Tools...** to search a directory. Selected paths are saved automatically in your user config (`~/.config/carbondock/config.json` on Linux, `%APPDATA%\CarbonDock\config.json` on Windows, `~/Library/Application Support/CarbonDock/config.json` on macOS).
- **From the CLI**:
```bash
carbondock-cli set-tool gnina /path/to/gnina
carbondock-cli scan-tools /path/to/docking-tools-folder
```

---

## Running the GUI
```bash
carbondock
# or without installing console scripts:
# Linux/macOS:
PYTHONPATH=src python3 -m carbondock
# Windows (PowerShell):
$env:PYTHONPATH="src"; python -m carbondock
```

---

## Inputting a List of SMILES to Dock
Prepare either a `.smi`/`.smiles` file (`SMILES [optional_name]` per line) or a `.csv`/`.tsv` file with a `smiles` column (and optional `name`/`id`/`title` column):
```text
CNC(=O)c1cc(Oc2ccc(NC(=O)Nc3ccc(Cl)c(C(F)(F)F)c3)cc2)ccn1  Sorafenib
Cc1ccc(NC(=O)c2ccc(CN3CCN(C)CC3)cc2)cc1Nc1nccc(-c2cccnc2)n1  Imatinib
```
In **1. Project & Inputs**, click **Add Ligands...** (or **Add Folder...**) and select the file. CarbonDock splits every row into an individual ligand entry, auto-switches to **Batch Series**, validates inputs, and on **Prepare Receptors & Ligands** strips salts, canonicalizes tautomers, generates 3D conformers, and protonates to PDBQT.

---

## Headless Batch Workflow (`carbondock-cli run`)
Create a `workflow.json`:
```json
{
  "project_name": "Kinase_Series",
  "location": "./runs",
  "programs": ["AutoDock Vina", "Smina"],
  "consensus_method": "ecr",
  "mode": "batch",
  "ph": 7.4,
  "target": "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb",
  "receptor_prep": {
    "selected_chains": ["A"],
    "keep_waters": true,
    "water_distance_cutoff": 4.5
  },
  "extract_cocrystal": "A:JXM:1876",
  "redock_cocrystal": true,
  "smiles": [
    "CCO ethanol"
  ],
  "ligands": [
    "Doc/Tutorials/V_Additional_Tutorials/2.Docking_to_allosteric_binding_sites/lig1.mol2",
    "Doc/Tutorials/V_Additional_Tutorials/2.Docking_to_allosteric_binding_sites/lig2.mol2"
  ],
  "box": {
    "mode": "hetero",
    "selection": "A:JXM:1876"
  },
  "box_strategy": "largest_ligand",
  "filter": {
    "max_mw": 500.0,
    "max_logp": 5.0,
    "max_heavy_atoms": 60,
    "min_qed": 0.3,
    "exclude_brenk": true
  },
  "run_plip": true,
  "generate_html_report": true
}
```
Execute preparation, single or consensus docking, PLIP profiling, Excel/CSV/IFP export, SVG heatmap, and offline HTML report generation:
```bash
carbondock-cli run workflow.json
# Or dry-run preparation & box sizing only:
carbondock-cli run workflow.json --prep-only
```

## Additional CLI Utilities
- `carbondock-cli set-tool <name> <path>` — Persist a custom path for an external tool or parameter file.
- `carbondock-cli scan-tools <directory>` — Scan a directory tree for docking/chemistry tools and save them.
- `carbondock-cli inspect <structure.pdb|pdbqt>` — Inspect chain summary, biological cofactors, metals, co-crystal ligands, waters, health warnings, heavy atoms, and optimal box size.
- `carbondock-cli detect-pockets <receptor.pdb> [--ligand <file>] [--backend auto|pykvfinder|fpocket|builtin]` — Detect binding pockets, score ligand volume fit, and recommend search boxes.
- `carbondock-cli prep-ligands <files_or_folders...> --out <dir>` — Split, validate, and prepare multi-format ligand libraries into PDBQT.
- `carbondock-cli prep-receptor <receptor.pdb|PDB_ID> --out <dir> [--chains A,B] [--keep-cofactors A:HEM:500] [--keep-waters] [--water-cutoff 4.5] [--water-ref A:JXM:1876]` — Prepare local receptor structures (or fetch by 4-character RCSB PDB ID) with optional chain/cofactor/water curation.
- `carbondock-cli build-complex <receptor.pdb> <pose.pdb> --out <complex.pdb>` — Assemble a normalized complex PDB for PLIP.
- `carbondock-cli export-plip <report.xml...> --out <dir>` — Generate JSON, CSV, IFP matrix, and styled `.xlsx` workbooks.
- `carbondock-cli ifp-heatmap <report.xml...> --out <heatmap.svg>` — Render a standalone Interaction Fingerprint SVG heatmap.
- `carbondock-cli report <project.carbondock.json> [--out <report.html>]` — Generate a self-contained offline interactive HTML report with embedded SAR SVG charts.
- `carbondock-cli rmsd <reference.pdb> <pose.pdb>` — Compute heavy-atom redocking RMSD.

---

## Repository Structure
```text
├── src/carbondock/       # Cross-platform CarbonDock source package
├── tests/                # Unit and integration tests
├── packaging/            # Conda constructor recipe & optional PyInstaller helper
├── .github/workflows/    # Cross-platform native installer release workflow
├── Doc/                  # CarbonDock manual, tutorials, and sample structures
├── environment.yml       # Cross-platform Conda environment (Win/Linux/macOS)
├── environment-linux-macos.yml
└── pyproject.toml        # Package metadata and entry points
```

---

## Documentation & Tutorials
- **CarbonDock User Manual**: [Doc/README.md](Doc/README.md)
- **Step-by-Step Tutorials (I–VI + Batch/GNINA/PLIP)**: [Doc/Tutorials/README.md](Doc/Tutorials/README.md)

---

## Testing & Building Installers (Maintainers)
Run the unit and integration test suite:
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
Build a **native full-stack installer** (bundles Python, PySide6, RDKit, Open Babel, PyMOL, Vina, Meeko, PDB2PQR, `pyKVFinder`, and PLIP via Conda `constructor`):
```bash
conda install -c conda-forge constructor
python packaging/build_constructor.py --offline-wheels --output-dir dist/installers
```
Pushing a `v*` tag triggers [`.github/workflows/release-installers.yml`](.github/workflows/release-installers.yml) to build and publish `.exe` (Windows), `.pkg` (macOS), and `.sh` (Linux) installers automatically on GitHub Releases.

Optionally, build a portable PyInstaller bundle (after activating the full `carbondock` environment; excludes `gnina`):
```bash
pip install pyinstaller
python packaging/build_pyinstaller.py
```

---

## Citing Scientific Tools
CarbonDock automatically generates a paper-only `citations.txt` alongside series exports listing the peer-reviewed docking, preparation, pocket-detection, and interaction-profiling tools used in your run (e.g., AutoDock Vina, AutoDock4/4Zn, Smina, GNINA, PDB2PQR, Open Babel, `pyKVFinder`, `fpocket`, PLIP). You can also browse, copy, or export citations from the **Environment** tab.

---

## License & Author
- **License**: GNU General Public License v3.0 ([LICENSE.txt](LICENSE.txt)). Third-party scientific tools retain their respective upstream licenses ([Doc/LICENCES/README.txt](Doc/LICENCES/README.txt)).
- **Author**: Ibrahim Hepishy — [github.com/IbraHepishy/CarbonDock](https://github.com/IbraHepishy/CarbonDock)
