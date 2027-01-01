---
icon: lucide/terminal
---

# CarbonDock CLI User Guide (`carbondock-cli`)

Complete command-line manual for headless batch docking, automation, HPC execution, structure preparation, pocket detection, pose auditing, reporting, benchmarking, and maintainer commands (`v1.4.0`). See [`METHODOLOGY_AND_RULES.md`](METHODOLOGY_AND_RULES.md) for equations and validation thresholds, and [`BUILD_INSTALLER.md`](BUILD_INSTALLER.md) for building native installers from source.

## Contents
1. [Setup, Entry Points and Logging](#1-setup-entry-points-and-logging)
2. [End-to-End Practical Recipes](#2-end-to-end-practical-recipes)
3. [Subcommand Reference (19 Commands)](#3-subcommand-reference-19-commands)
4. [Headless `workflow.json` Reference](#4-headless-workflowjson-reference)
5. [HPC Execution, Benchmarking and Maintainer Commands](#5-hpc-execution-benchmarking-and-maintainer-commands)

---

## 1. Setup, Entry Points and Logging

Activate the `carbondock` environment (or install via `pip install -e .`):
```bash
conda activate carbondock
carbondock-cli --version
carbondock-cli --help
carbondock-cli check-env
```

Without installing console scripts:
```bash
# Linux / macOS
PYTHONPATH=src python3 -m carbondock.cli --help
# Windows (PowerShell)
$env:PYTHONPATH="src"; python -m carbondock.cli --help
```

- **Logging:** Controlled by `CARBONDOCK_LOG_LEVEL` (CLI defaults to `WARNING`; set `INFO` or `DEBUG` for detailed pipeline diagnostics).
- **Exit codes:** `0` on success (including passing bundle integrity verification); `1` on failure, invalid input, or SHA-256 checksum/bundle drift.

---

## 2. End-to-End Practical Recipes

### Recipe A — Quick Inspect, Prepare & Detect Pockets
```bash
carbondock-cli inspect docs/tutorials/datasets/4uwh.pdb
carbondock-cli detect-pockets docs/tutorials/datasets/4uwh.pdb \
  --ligand docs/tutorials/datasets/sar405.pdb --backend auto --top 5
carbondock-cli prep-receptor 1M17 --out ./prep --chains A \
  --keep-waters --water-cutoff 4.5 --water-ref A:AQ4:999
carbondock-cli prep-ligands ligands.sdf --out ./prep --ph 7.4 --workers 4
```

### Recipe B — Headless Multi-Engine Consensus Run + HTML Report
```bash
carbondock-cli run workflow.json --prep-only   # Validate inputs, protonation, and boxes first
carbondock-cli run workflow.json               # Execute full docking, Pose Audit, PLIP & HTML report
carbondock-cli report ./runs/EGFR_Consensus/project.carbondock.json --out ./EGFR_report.html
```

### Recipe C — Reproducibility Bundle & Verification
```bash
carbondock-cli bundle ./runs/EGFR_Consensus/project.carbondock.json --out EGFR_Consensus.carbondock.zip
carbondock-cli reproduce EGFR_Consensus.carbondock.zip --verify-only
```

---

## 3. Subcommand Reference (19 Commands)

### Environment, Tool Paths & Installer

#### `check-env`
Inspect Python version, OS, external docking/chemistry binaries, and Python package versions.
```bash
carbondock-cli check-env
```

#### `set-tool <name> <path>`
Persist a custom executable or parameter path in `config.json`.
```bash
carbondock-cli set-tool gnina /path/to/gnina
carbondock-cli set-tool smina /path/to/smina
carbondock-cli set-tool p2rank /path/to/p2rank_2.4.2/prank
```
Known tool names: `vina`, `smina`, `gnina`, `autodock4`, `autogrid4`, `fpocket`, `p2rank`, `obabel`, `pdb2pqr`, `pymol`, `AD4Zn.dat`.

#### `scan-tools <directory>`
Recursively scan a folder for docking/chemistry tools and save discovered paths to `config.json`.
```bash
carbondock-cli scan-tools /opt/docking-tools
```

#### `install-tool <name> [--dry-run]`
Display the OS-aware install plan (`--dry-run`) or install an optional engine, Python library, or plugin (`vina`, `smina`, `gnina`, `autodock4`, `autogrid4`, `fpocket`, `p2rank`, `gemmi`, `posebusters`, `spyrmsd`, `dimorphite-dl`, `pdbfixer`, `admet-ai`, `meeko`, `plip`, `pyKVFinder`, `pdb2pqr`, `scipy`).
```bash
carbondock-cli install-tool pdbfixer --dry-run
carbondock-cli install-tool p2rank
carbondock-cli install-tool dimorphite-dl
```

---

### Structure Inspection, Preparation & Pocket Detection

#### `inspect <pdb_file>`
Inspect a `.pdb` or `.pdbqt` file for atom counts, chains, biological cofactors, metal ions, co-crystal ligands, waters, radius of gyration, optimal box dimensions, and receptor health warnings.
```bash
carbondock-cli inspect docs/tutorials/datasets/4uwh.pdb
```

#### `detect-pockets <receptor_pdb> [--ligand <file>] [--backend ...] [--top 5]`
Detect and rank binding pockets, optionally scoring fit against a reference ligand.
| Flag | Default | Description |
| :--- | :--- | :--- |
| `--ligand` | `None` | Optional ligand file to score pocket volume fit |
| `--backend` | `auto` | `auto` (consensus `pyKVFinder + fpocket` when both exist), `consensus`, `pykvfinder`, `fpocket`, `p2rank` (standalone plugin, Java 11+), or `builtin` |
| `--top` | `5` | Maximum ranked pockets to print |
```bash
carbondock-cli detect-pockets 4uwh.pdb --ligand sar405.pdb --backend auto --top 5
carbondock-cli detect-pockets 4uwh.pdb --backend p2rank --top 3
```

#### `prep-receptor <pdb_file> --out <dir> [options]`
Prepare a local receptor `.pdb`/`.pdbqt` or fetch directly by 4-character RCSB PDB ID.
| Flag | Default | Description |
| :--- | :--- | :--- |
| `--out` | *(required)* | Output directory |
| `--ph` | `7.4` | Target protonation pH |
| `--ff` | `AMBER` | PDB2PQR forcefield |
| `--chains` | `""` | Comma-separated chains to retain (e.g. `A,B`) |
| `--keep-cofactors` | `""` | Comma-separated cofactor selections (e.g. `A:HEM:500`) |
| `--keep-metals` | `false` | Retain non-Zn metal ions |
| `--keep-waters` | `false` | Retain crystallographic waters near the binding site |
| `--water-cutoff` | `4.5` | Water retention distance cutoff in Å |
| `--water-ref` | `""` | Reference selection for water retention (e.g. `A:JXM:1876`) |
```bash
carbondock-cli prep-receptor 1M17 --out ./prep --chains A --keep-waters --water-cutoff 4.5 --water-ref A:AQ4:999
```

#### `prep-ligands <inputs...> --out <dir> [options]`
Ingest files or directories (`.sdf`, `.mol`, `.mol2`, `.smi`, `.csv`, `.tsv`, etc.), reject protein/macromolecular inputs, strip salts, canonicalize tautomers, protonate (`Dimorphite-DL` / Open Babel), generate 3D conformers, and write PDBQT + prepared SDF.
| Flag | Default | Description |
| :--- | :--- | :--- |
| `--out` | *(required)* | Output project directory |
| `--ph` | `7.4` | Target protonation pH |
| `--no-protonate` | `false` | Disable pH-based protonation |
| `--workers` | `1` | Parallel worker count |
```bash
carbondock-cli prep-ligands ligands.sdf pasted.smi --out ./prep_project --ph 7.4 --workers 4
```

---

### Analysis, RMSD & Reporting

#### `build-complex <receptor_pdb> <ligand_pose> --out <complex.pdb>`
Assemble a normalized protein-ligand complex PDB (with `CONECT` records preserved from reconstructed poses) suitable for PLIP.
```bash
carbondock-cli build-complex rec_h.pdb pose01.pdb --out complex.pdb
```

#### `rmsd <reference> <pose>`
Compute heavy-atom RMSD between a reference and pose (`.pdb`/`.sdf`/`.mol2`). Uses optional `spyrmsd` when installed, else RDKit symmetry-corrected `CalcRMS` / element-grouped fallback.
```bash
carbondock-cli rmsd cocrystal_ref.pdb docked_pose01.sdf
```

#### `export-plip <xml_files...> --out <dir>`
Export one or more PLIP `report.xml` files into JSON, CSV, Interaction Fingerprint (IFP) matrix, and a styled 4-sheet `.xlsx` workbook.
```bash
carbondock-cli export-plip results/*/plip/pose_01/report.xml --out ./exports
```

#### `ifp-heatmap <xml_files...> --out <heatmap.svg> [--top 25]`
Render a standalone Interaction Fingerprint SVG heatmap (`--top` limits interaction columns; default `25`).
```bash
carbondock-cli ifp-heatmap results/*/plip/pose_01/report.xml --out ./exports/ifp_heatmap.svg --top 25
```

#### `report <project_json> [--out <report.html>]`
Generate a standalone interactive HTML report with embedded SAR SVG charts from `project.carbondock.json`.
```bash
carbondock-cli report ./runs/Kinase_Series/project.carbondock.json --out ./report.html
```

---

### Workflow Execution & Reproducibility Bundles

#### `run <workflow_json> [--prep-only]`
Execute a headless batch docking + Pose Audit + PLIP workflow from a JSON specification. Pass `--prep-only` to validate preparation and box sizing without launching docking.
```bash
carbondock-cli run workflow.json
carbondock-cli run workflow.json --prep-only
```

#### `bundle <project_path> [--out <file.carbondock.zip>]`
Export a verifiable `.carbondock.zip` archive from `project.carbondock.json` or `<project>.cdock`, containing the manifest, workflow JSON, tool/package versions, SHA-256 checksums, structures, results, BibTeX citations, and auto-generated Methods paragraph.
```bash
carbondock-cli bundle ./runs/Kinase_Series/project.carbondock.json --out Kinase_Series.carbondock.zip
```

#### `reproduce <bundle_zip> [--verify-only]`
Verify SHA-256 checksums for every archived file and report missing files or package version drift without silently substituting tools (`0` pass, `1` mismatch).
```bash
carbondock-cli reproduce Kinase_Series.carbondock.zip --verify-only
```

---

## 4. Headless `workflow.json` Reference

### Consensus + Co-Crystal Redocking Example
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
  "ligands": ["path/to/series.sdf"],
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

### Off-Target Selectivity Example
```json
{
  "project_name": "Selectivity_Panel",
  "location": "./runs",
  "program": "AutoDock Vina",
  "mode": "offtarget",
  "ph": 7.4,
  "target": "docs/tutorials/datasets/4uwh.pdb",
  "offtarget": "docs/tutorials/datasets/3apf.pdb",
  "ligands": ["docs/tutorials/datasets/sar405.pdb"],
  "box": {
    "mode": "hetero",
    "selection": "A:JXM:1876"
  },
  "run_plip": false,
  "generate_html_report": true
}
```

### Key Fields
| Field | Description |
| :--- | :--- |
| `project_name` | Output project folder and `.cdock` database name |
| `location` | Parent directory where the project folder is created |
| `program` / `programs` | Single engine string or list of 2+ engines (`"AutoDock Vina"`, `"Smina"`, `"GNINA"`, `"AutoDock4"`, `"AutoDock4Zn"`) |
| `consensus_method` | `"ecr"` *(default)*, `"mean_rank"`, or `"zscore"` |
| `mode` | `"batch"`, `"simple"`, `"offtarget"`, or `"scoring"` |
| `target` / `offtarget` | Local `.pdb`/`.cif`/`.pdbqt` path or 4-character RCSB PDB ID |
| `receptor_prep` | `selected_chains`, `kept_cofactors`, `kept_metals`, `keep_waters`, `water_distance_cutoff` |
| `extract_cocrystal` | HETATM selection (e.g. `"A:AQ4:999"`) extracted as redocking RMSD reference |
| `redock_cocrystal` | If `true`, also adds the extracted co-crystal ligand to the docking batch |
| `smiles` | Inline list of `"SMILES [name]"` entries |
| `ligands` | List of ligand files or directories |
| `box` | `{ "mode": "automatic" \| "hetero" \| "residues" \| "custom", ... }` |
| `box_strategy` | `"largest_ligand"`, `"per_ligand"`, or `"fixed"` |
| `filter` | MedChem property & structural-alert filter thresholds |
| `run_plip` | Run post-docking PLIP profiling & generate SVG IFP heatmap |
| `generate_html_report` | Export standalone interactive HTML report |

---

## 5. HPC Execution, Benchmarking and Maintainer Commands

### Headless Linux / HPC Environment Variables
```bash
export QT_QPA_PLATFORM=offscreen
export OMP_NUM_THREADS=1
export CARBONDOCK_LOG_LEVEL=INFO
export CARBONDOCK_BIN_DIR=/opt/docking-tools/bin
```

### Redocking, PoseBusters & Consensus Benchmark Suite
Run the curated 15-complex **Astex Diverse & PoseBusters** subset (comparing **AutoDock Vina**, **Smina**, **GNINA**, **AutoDock4/4Zn**, and **Consensus ECR** on redock success `≤ 2.0 Å`, 5-layer Pose Audit, PoseBusters pass rate, 2×2 cross-engine agreement vs. accuracy, and cold-vs-warm SHA-256 cache speedup):
```bash
# Offline smoke run on the bundled 4ASD & 4UWH complexes:
python benchmarks/run_redock_benchmark.py --offline-only --out benchmarks/out

# Full 15-complex Astex Diverse + PoseBusters manifest (auto-fetches RCSB PDBs, parallel AD4/4Zn + Tier-Higher):
python benchmarks/run_redock_benchmark.py \
  --manifest benchmarks/manifests/astex_posebusters_subset.json \
  --engines "AutoDock Vina,Smina,GNINA,AutoDock4" \
  --exhaustiveness 8 --seed 42 --gnina-cnn-model fast --gnina-no-gpu \
  --ad4-runs 20 --parallel-entries 2 --cpu-per-engine 4 --tier-higher \
  --work-dir /tmp/bench_work --out benchmarks/results/astex_posebusters_v1.4
```
Pre-computed `v1.4.0` results live in [`benchmarks/results/astex_posebusters_v1.4/benchmark_summary.md`](https://github.com/IbraHepishy/CarbonDock/blob/main/benchmarks/results/astex_posebusters_v1.4/benchmark_summary.md) (`93.3%` Tier-Higher Top-1, `100%` live PoseBusters, `3.2 kcal/mol` median strain). Exports `benchmark_results.csv`, `benchmark_summary.json`, manuscript-ready `benchmark_summary.md`, LaTeX booktabs `benchmark_table.tex`, and 3 vector SVG figures (`fig_redock_success_and_audit.svg`, `fig_rmsd_distribution.svg`, `fig_agreement_vs_accuracy.svg`).

### Running Tests, Linting & Type Checks (Maintainers)
```bash
ruff check src/ tests/ benchmarks/
pyright
QT_QPA_PLATFORM=offscreen pytest -m unit -q   # fast headless unit tier
QT_QPA_PLATFORM=offscreen pytest -v           # full suite + pytest-qt GUI tests
# Optional on-demand coverage audit for scientific modules:
QT_QPA_PLATFORM=offscreen pytest -m unit \
  --cov=carbondock.chemistry --cov=carbondock.analysis --cov=carbondock.core \
  --cov-report=term-missing
```

### Building Native Installers (`constructor`)
```bash
conda install -c conda-forge constructor
python packaging/build_constructor.py --offline-wheels --output-dir dist/installers
```
Pushing a `v*` tag triggers [`.github/workflows/release-installers.yml`](https://github.com/IbraHepishy/CarbonDock/blob/main/.github/workflows/release-installers.yml) to test and publish native installers on GitHub Releases (Linux `.sh`, Windows `.exe`, and non-blocking macOS ARM64 `.pkg`).
