# CarbonDock CLI User Guide (`carbondock-cli`)

Complete command-line reference for headless batch docking, automation, HPC execution, structure preparation, pocket detection, pose validation, reporting, and reproducibility verification (`v1.1.0`).

---

## 1. Getting Started

Activate the `carbondock` environment (or install via `pip install -e .`):
```bash
conda activate carbondock
carbondock-cli --version
carbondock-cli --help
```

Without installing console scripts:
```bash
# Linux / macOS
PYTHONPATH=src python3 -m carbondock.cli --help
# Windows (PowerShell)
$env:PYTHONPATH="src"; python -m carbondock.cli --help
```

---

## 2. Subcommand Reference (16 Commands)

### Environment, Tool Paths & Installer

#### `check-env`
Inspect Python version, OS, external docking/chemistry binaries, and Python package versions.
```bash
carbondock-cli check-env
```

#### `set-tool <name> <path>`
Persist a custom path for a tool or parameter file in `config.json`.
```bash
carbondock-cli set-tool gnina /path/to/gnina
carbondock-cli set-tool smina /path/to/smina
carbondock-cli set-tool p2rank /path/to/p2rank_2.4.2/prank
```
Known names: `vina`, `smina`, `gnina`, `autodock4`, `autogrid4`, `fpocket`, `p2rank`, `obabel`, `pdb2pqr`, `pymol`, `AD4Zn.dat`.

#### `scan-tools <directory>`
Recursively scan a directory tree (depth up to 4) for CarbonDock tools and save discovered paths.
```bash
carbondock-cli scan-tools /opt/docking-tools
```

#### `install-tool <name> [--dry-run]`
Print the OS-aware install plan or install an optional engine, Python package, or plugin (`vina`, `smina`, `gnina`, `autodock4`, `autogrid4`, `fpocket`, `p2rank`, `gemmi`, `posebusters`, `spyrmsd`, `dimorphite-dl`, `pdbfixer`, `admet-ai`, `meeko`, `plip`, `pyKVFinder`, `pdb2pqr`, `scipy`).
```bash
carbondock-cli install-tool pdbfixer --dry-run
carbondock-cli install-tool p2rank
carbondock-cli install-tool dimorphite-dl
```

---

### Structure Inspection, Preparation & Pocket Detection

#### `inspect <structure.pdb|pdbqt|cif>`
Inspect atom counts, chains, biological cofactors, metal ions, co-crystal ligands, waters, radius of gyration, optimal box size, and receptor health warnings.
```bash
carbondock-cli inspect Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb
```

#### `detect-pockets <receptor.pdb|pdbqt> [--ligand <file>] [--backend ...] [--top 5]`
Detect and rank binding pockets, optionally scoring ligand volume fit.
- `--backend`: `auto` *(default — runs consensus `pyKVFinder + fpocket` when both exist)*, `consensus`, `pykvfinder`, `fpocket`, `p2rank` *(standalone plugin)*, `builtin`.
- `--top`: Maximum pockets displayed (default: `5`).
```bash
carbondock-cli detect-pockets 4uwh.pdb --ligand sar405.pdb --backend auto --top 5
carbondock-cli detect-pockets 4uwh.pdb --backend p2rank --top 3
```

#### `prep-receptor <receptor.pdb|pdbqt|PDB_ID> --out <dir> [options]`
Prepare a local receptor structure or fetch directly by 4-character RCSB PDB ID.
- `--ph` (default: `7.4`)
- `--ff` PDB2PQR force field (default: `AMBER`)
- `--chains A,B` comma-separated chain filter
- `--keep-cofactors A:HEM:500` comma-separated cofactors to retain
- `--keep-metals` keep non-Zn metal ions
- `--keep-waters` retain crystallographic waters near the site
- `--water-cutoff 4.5` distance cutoff in Å (default: `4.5`)
- `--water-ref A:JXM:1876` reference selection for water retention
```bash
carbondock-cli prep-receptor 1M17 --out ./prep --chains A --keep-waters --water-cutoff 4.5 --water-ref A:AQ4:999
```

#### `prep-ligands <files_or_folders...> --out <dir> [--ph 7.4] [--no-protonate] [--workers 1]`
Split multi-molecule libraries (`.sdf`, `.mol2`, `.smi`, `.csv`, `.tsv`, etc.), reject protein/macromolecular inputs, strip salts, canonicalize tautomers, protonate (`Dimorphite-DL` / Open Babel), generate 3D conformers, and write PDBQT + prepared SDF.
```bash
carbondock-cli prep-ligands ligands.sdf pasted.smi --out ./prep_project --ph 7.4 --workers 4
```

---

### Analysis, RMSD & Reporting

#### `build-complex <receptor.pdb|pdbqt> <ligand_pose.pdb|pdbqt> --out <complex.pdb>`
Assemble a normalized protein-ligand complex PDB ready for PLIP.
```bash
carbondock-cli build-complex rec_h.pdb pose01.pdb --out complex.pdb
```

#### `rmsd <reference.pdb|sdf|mol2> <pose.pdb|sdf|mol2>`
Compute heavy-atom RMSD (uses optional `spyrmsd` when installed, else RDKit symmetry-corrected `CalcRMS` / element-grouped assignment fallback).
```bash
carbondock-cli rmsd cocrystal_ref.pdb docked_pose01.sdf
```

#### `export-plip <report.xml...> --out <dir>`
Export one or more PLIP XML reports into JSON, CSV, Interaction Fingerprint (IFP) matrix, and styled Excel workbooks (`.xlsx`).
```bash
carbondock-cli export-plip results/*/plip/pose_01/report.xml --out ./exports
```

#### `ifp-heatmap <report.xml...> --out <heatmap.svg> [--top 25]`
Render a standalone Interaction Fingerprint SVG heatmap.
```bash
carbondock-cli ifp-heatmap results/*/plip/pose_01/report.xml --out ./exports/ifp_heatmap.svg --top 25
```

#### `report <project.carbondock.json> [--out <report.html>]`
Generate a self-contained offline interactive HTML report with embedded SAR SVG charts.
```bash
carbondock-cli report ./runs/Kinase_Series/project.carbondock.json --out ./report.html
```

---

### Reproducibility Bundles

#### `bundle <project.carbondock.json|.cdock> [--out <file.carbondock.zip>]`
Package the project manifest, workflow JSON, tool/library versions, SHA-256 checksums, structures, results, BibTeX citations, and an auto-generated Methods paragraph into a verifiable `.carbondock.zip` archive.
```bash
carbondock-cli bundle ./runs/Kinase_Series/project.carbondock.json --out Kinase_Series.carbondock.zip
```

#### `reproduce <bundle.carbondock.zip> [--verify-only]`
Verify SHA-256 hashes of every archived file and report any missing files or package version drift without silently substituting tools. Returns exit code `0` when integrity passes and `1` on mismatch.
```bash
carbondock-cli reproduce Kinase_Series.carbondock.zip --verify-only
```

---

## 3. Headless Workflow Runner (`carbondock-cli run`)

Execute complete reproducible pipelines from a JSON specification:
```bash
carbondock-cli run workflow.json
# Dry-run preparation & box sizing only:
carbondock-cli run workflow.json --prep-only
```

### Full Consensus + Co-Crystal Redocking Example (`workflow.json`)
```json
{
  "project_name": "EGFR_Consensus",
  "location": "./runs",
  "programs": ["AutoDock Vina", "Smina"],
  "consensus_method": "ecr",
  "mode": "batch",
  "ph": 7.4,
  "target": "1M17",
  "receptor_prep": {
    "selected_chains": ["A"],
    "kept_cofactors": [],
    "kept_metals": [],
    "keep_waters": true,
    "water_distance_cutoff": 4.5
  },
  "extract_cocrystal": "A:AQ4:999",
  "redock_cocrystal": true,
  "smiles": [
    "COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC erlotinib"
  ],
  "ligands": [
    "path/to/series.sdf"
  ],
  "box": {
    "mode": "hetero",
    "selection": "A:AQ4:999"
  },
  "box_strategy": "largest_ligand",
  "filter": {
    "max_mw": 500.0,
    "max_logp": 5.0,
    "max_hbd": 5,
    "max_hba": 10,
    "max_rot_bonds": 10,
    "max_heavy_atoms": 60,
    "min_qed": 0.3,
    "min_fsp3": 0.0,
    "exclude_pains": false,
    "exclude_brenk": false
  },
  "run_plip": true,
  "generate_html_report": true
}
```

### Single-Engine Off-Target Selectivity Example
```json
{
  "project_name": "Selectivity_Panel",
  "location": "./runs",
  "program": "AutoDock Vina",
  "mode": "offtarget",
  "ph": 7.4,
  "target": "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb",
  "offtarget": "Doc/Tutorials/II_Off-Target_Docking/3apf.pdb",
  "ligands": ["Doc/Tutorials/II_Off-Target_Docking/sar405.pdb"],
  "box": {
    "mode": "hetero",
    "selection": "A:JXM:1876"
  },
  "run_plip": false,
  "generate_html_report": true
}
```

### Key `workflow.json` Fields
| Field | Description |
| :--- | :--- |
| `project_name` | Name of the output project folder and `.cdock` database |
| `location` | Parent directory where the project folder is created |
| `program` / `programs` | Single engine string or list of 2+ engines for consensus docking (`"AutoDock Vina"`, `"Smina"`, `"GNINA"`, `"AutoDock4"`, `"AutoDock4Zn"`) |
| `consensus_method` | `"ecr"` *(default)*, `"mean_rank"`, or `"zscore"` |
| `mode` | `"batch"`, `"simple"`, `"offtarget"`, or `"scoring"` |
| `target` / `offtarget` | Local `.pdb`/`.cif`/`.pdbqt` path or 4-character RCSB PDB ID |
| `receptor_prep` | `selected_chains`, `kept_cofactors`, `kept_metals`, `keep_waters`, `water_distance_cutoff` |
| `extract_cocrystal` | HETATM selection (e.g. `"A:AQ4:999"`) extracted as redocking reference |
| `redock_cocrystal` | If `true`, also adds the extracted co-crystal ligand to the docking batch |
| `smiles` | Inline list of `"SMILES [name]"` entries |
| `ligands` | List of ligand files or directories |
| `box` | `{ "mode": "automatic" \| "hetero" \| "residues" \| "custom", ... }` |
| `box_strategy` | `"largest_ligand"`, `"per_ligand"`, or `"fixed"` |
| `filter` | MedChem property & structural-alert filter thresholds |
| `run_plip` | Run post-docking PLIP profiling & generate SVG IFP heatmap |
| `generate_html_report` | Export standalone offline HTML report |

---

## 4. Running Redocking Benchmarks (Gate 1.5)

Evaluate redocking accuracy (RMSD ≤ 2.0 Å success rate) and 5-layer Pose Audit statistics across a JSON manifest of targets:
```bash
python benchmarks/run_redock_benchmark.py --manifest benchmarks/targets.json --out benchmarks/out
```
Outputs both a structured JSON summary and a flat CSV table for reproducible reporting.
