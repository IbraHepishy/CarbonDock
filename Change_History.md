# Changelog

## Version 1.0.0
- Initial release of **CarbonDock**, a cross-platform Python 3.10+ / PySide6 molecular docking and protein-ligand interaction profiling suite for Windows, Linux, and macOS
- Multi-engine docking workflows: **AutoDock Vina 1.2.x** (CLI and Python API with sequential affinity-map reuse), **AutoDock4 / AutoDock4Zn** (shared AutoGrid4 map cache), **Smina**, and **GNINA (CNN)** with selectable CNN models (`default`, `fast`, `crossdock_default2018`, `dense`), `--no_gpu`, deterministic `seed = 42`, and optimal defaults (`exhaustiveness = 32`, `AMBER`, pH `7.4`)
- Multi-ligand series screening with broad chemical format ingestion (`.sdf`/`.sd`, `.mol`, `.mol2`, `.smi`/`.smiles`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`, folders), **protein/macromolecule ingestion validator**, salt/counterion stripping, stereo-preserving tautomer canonicalization (1D/2D inputs), two-step 3D + pH protonation into Meeko/Open Babel PDBQT, neutral physicochemical descriptors, and Lipinski/Veber/PAINS filtering
- Native in-process **PLIP** interaction profiling, **Batch PLIP (Top N Poses)**, automatic and GUI-exported target-/engine-prefixed CSV summaries, IFP matrices, styled `.xlsx` workbooks, standalone **SVG IFP heatmaps**, and automatic paper-only `citations.txt` generation
- Automatic binding-site detection via **`pyKVFinder`**, optional **`fpocket`**, and a built-in geometric cavity detector scored for ligand volume fit
- Target/Off-Target receptor input by local file or 4-character **RCSB PDB ID** (with mmCIF fallback), one-click **Redock Co-Crystal...** extraction, symmetry-corrected heavy-atom in-pocket RMSD (`Ref RMSD`), and **Align Co-Crystal in PyMOL** superposition
- Headless CLI (`carbondock-cli`) for reproducible JSON workflows, tool path registration/scanning, pocket detection, structure preparation, PLIP export, heatmap generation, and RMSD calculation
- Cross-platform **Conda `constructor`** native installers (`.exe`, `.pkg`, `.sh`) with GitHub Actions release automation and optional PyInstaller packaging
- Modern PySide6 workspace with **Light & Dark themes**, recent projects dashboard, Environment citation links, and optional RDKit **2D ligand structure preview** (Kekulé aromatic rings, high-contrast Dark mode, resizable viewer, OS image viewer launch, and PNG export)
