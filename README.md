<div align="center">

<img src="src/carbondock/data/carbondock_icon.png" alt="CarbonDock logo" width="112" />

<h1>CarbonDock</h1>

<p><strong>Desktop and command-line molecular docking for medicinal and computational chemists.</strong></p>

<p>
  <a href="https://github.com/IbraHepishy/CarbonDock/releases"><img src="https://img.shields.io/github/v/release/IbraHepishy/CarbonDock?style=flat-square&color=167E73&label=release" alt="Release" /></a>
  <a href="LICENSE.txt"><img src="https://img.shields.io/badge/license-GPLv3-167E73?style=flat-square" alt="License GPLv3" /></a>
  <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-167E73?style=flat-square" alt="Platforms" />
</p>

<p>
  <a href="#features">Features</a> &middot;
  <a href="#workflows">Workflows</a> &middot;
  <a href="#benchmark">Benchmark</a> &middot;
  <a href="#installation">Installation</a> &middot;
  <a href="#limitations">Limitations</a> &middot;
  <a href="#documentation">Docs</a>
</p>

</div>

CarbonDock runs AutoDock Vina, AutoDock4/AutoDock4Zn, Smina and GNINA from a PySide6 desktop app or the headless `carbondock-cli`. Each project is stored in a local SQLite file (`.cdock`). Structures are not sent to external servers; PDB and AlphaFold downloads happen only when you request them.

![4ASD VEGFR-2 docking results with pose audit, 3D view and 2D interaction diagram](docs/images/workbench_results_3d_2d.png)

## Features

- **Bond orders:** docked PDBQT coordinates are mapped back onto the prepared SDF before analysis. Output PDB files include `CONECT` records.
- **Pose Audit:** checks connectivity, box fit and receptor clashes, `PoseBusters` validity (optional), `MMFF94s` strain, and redocking RMSD with contact recovery.
- **Consensus:** Exponential Consensus Ranking (ECR). Poses within 2.0 Å RMSD across engines are labeled High Pose Agreement.
- **Analysis:** ADMET and developability (BOILED-Egg, bioavailability radar, drug-likeness rules) and SAR views.
- **Caching:** completed jobs are reused when receptor, ligand, box, engine and parameters are unchanged.
- **Reproducibility:** exports include reports, parameters, citations for the tools used, and `.carbondock.zip` bundles.
- **CLI:** `carbondock-cli` exposes 19 subcommands running the same pipeline headless.

Thresholds, formulas and preset values are in [Methodology and Validation Rules](docs/METHODOLOGY_AND_RULES.md).

## Workflows

Both modes use the same pipeline, and you can switch between them within a project. A `4ASD` VEGFR-2 example is included and opens from the start screen.

### Basic Autopilot

Select a receptor, ligands, pocket and preset (`Quick Screen`, `Balanced` or `Protocol-Validated`). `Protocol-Validated` requires a passing redocking check.

![Basic Autopilot workflow](docs/images/workflow_basic_autopilot.gif)

### Advanced Workbench

Eight steps with control over engines, chains, metals, waters, ligand preparation, search box and consensus ranking.

![Advanced Workbench workflow](docs/images/workflow_advanced_workbench.gif)

| Pocket and search box | ADMET | SAR |
| :---: | :---: | :---: |
| ![Pocket and search box](docs/images/pocket_3d_2d.png) | ![ADMET panel](docs/images/admet_developability.png) | ![SAR panel](docs/images/sar_medchem_dark.png) |

## Benchmark

CarbonDock **1.4.0** self-redocking on 15 holo complexes from the Astex Diverse and PoseBusters sets (`benchmarks/manifests/astex_posebusters_subset.json`; `exhaustiveness = 8`, `seed = 42`, `gnina_cnn = fast` on CPU, `ad4_runs = 20`, PoseBusters 0.7.1, `RMSD ≤ 2.0 Å`; 13 non-zinc complexes used `AutoDock4` and 2 zinc complexes used `AutoDock4Zn`).

| Engine | n | Top-1 ≤ 2 Å | Best-of-N ≤ 2 Å | Median RMSD (IQR), Å | PoseBusters pass | Median strain, kcal/mol | Mean time, s |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| AutoDock Vina | 15 | 80.0% | 93.3% | 0.85 (0.95) | 15/15 | 8.9 | 81.3 |
| Smina (`vinardo`) | 15 | 73.3% | 100.0% | 0.85 (2.09) | 15/15 | 9.2 | 99.7 |
| GNINA (`fast`) | 15 | 86.7% | 93.3% | 0.91 (0.83) | 15/15 | 8.4 | 74.0 |
| AutoDock4 | 13 | 69.2% | 92.3% | 1.21 (1.99) | 13/13 | 9.2 | 246.5 |
| AutoDock4Zn | 2 | 50.0% | 100.0% | 3.28 (1.76) | 2/2 | 14.2 | 202.1 |
| Consensus ECR | 15 | 80.0% | 100.0% | 0.85 (0.90) | 15/15 | 9.0 | 500.4 |
| Tier-Higher (CNN + refinement) | 15 | 93.3% | 100.0% | 0.78 (0.73) | 15/15 | 3.2 | 514.9 |

- **Tier-Higher:** combines adaptive exhaustiveness (`16` for 7–10 torsions, `24` for >10), pooled GNINA CNN + strain-gated reranking (`10.0 kcal/mol`), and `≤ 0.20 Å` in-pocket `MMFF94s` (`ε = 4r`) relaxation. Run it via Advanced Step 2, Settings, `workflow.json` (`adaptive_exhaustiveness`, `cnn_rescore_pooled`, `refine_poses`), or `--tier-higher`; `Protocol-Validated` enables adaptive exhaustiveness and refinement.
- **Strain:** every row uses the same `MMFF94s` (`ε = 4r`, `0.05 Å` heavy-atom tether) check. Single engines and Consensus ECR were measured on unrefined poses; Tier-Higher ran `≤ 0.20 Å` in-pocket relaxation first.
- **Pose agreement (`61 of 66`):** of 90 unordered engine pairs (6 pairs × 15 complexes), 66 had top-1 poses within `≤ 2.0 Å` of each other (High Pose Agreement). In 61 of those 66 (92.4%), both engines were also `≤ 2.0 Å` from the crystal pose; 5 (7.6%) were false consensus. Consensus ECR matched Vina Top-1 (80.0%) and trailed GNINA (86.7%).
- **Cache and caveats:** re-running 60 cached jobs took `3.0 s` instead of `7,505.4 s` (100% hits). These results cover self-redocking into holo structures only. Cross-docking and apo structures are harder. With `n = 15`, one complex changes a success rate by 6.7 points.

[Full benchmark report](benchmarks/results/astex_posebusters_v1.4/benchmark_summary.md). Reproduce:

```bash
python benchmarks/run_redock_benchmark.py \
  --manifest benchmarks/manifests/astex_posebusters_subset.json \
  --engines "AutoDock Vina,Smina,GNINA,AutoDock4" \
  --exhaustiveness 8 --seed 42 --gnina-cnn-model fast --gnina-no-gpu \
  --ad4-runs 20 --parallel-entries 2 --cpu-per-engine 4 --tier-higher \
  --out benchmarks/results/astex_posebusters_v1.4
```

## Installation

### Installers

Download `.exe`, `.pkg` or `.sh` installers from [GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases). To verify checksums and build provenance, or to build the installers yourself, see [Build and Verify Installers](docs/BUILD_INSTALLER.md).

### From source with micromamba

```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
```

On Linux or macOS (includes Vina, AutoDock4, AutoGrid4 and fpocket):

```bash
micromamba env create -f environment-linux-macos.yml
```

On Windows:

```bash
micromamba env create -f environment.yml
```

Then:

```bash
micromamba activate carbondock
carbondock
```

### From source with pip

From the cloned directory:

```bash
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[all]"
carbondock
```

### Included tools by route and platform

Full table in [docs/README.md](docs/README.md#3-managing-external-engines--plugins).

- **Installers (`.exe` / `.sh` / `.pkg`):** core stack + Vina (`vina.exe` 1.2.7 on Windows; conda `vina` on Unix) + CI-built `autodock4`/`autogrid4` when that step succeeds; `fpocket` on Linux and macOS only.
- **`environment-linux-macos.yml`:** core stack + `vina`, `autodock4`, `autogrid4`, `fpocket` and PyMOL.
- **`environment.yml`:** core stack + PyMOL (no docking binaries).
- **`pip install -e ".[all]"`:** core stack + Python `vina` on Linux/macOS (no `autodock4`, `fpocket` or PyMOL).

### Additional engines and tools

Install via the first-start Setup Guide, the **Environment** manager, or `carbondock-cli install-tool <name>`:

- **Recommended engines & validation:** `gnina` (Linux binary or private WSL2 runtime on Windows; no native macOS binary), `smina`, `autodock4`, `autogrid4`, `fpocket` (WSL2 on Windows), `posebusters`, `spyrmsd`, `pdbfixer`.
- **Optional plugins:** `prolif`, `admet-ai` (RDKit fallback built in), `p2rank` (Java 11+), `pymol`.

## Limitations

- The receptor is rigid. Induced fit, cryptic pockets and loop movements are not modeled.
- Covalent docking and QM treatment of metal coordination are not supported.
- ML plugins (ADMET-AI, P2Rank, GNINA) are trained on typical drug-like small-molecule complexes and are less reliable on unusual chemotypes such as macrocycles, peptides or organometallics.
- Protein–ligand co-folding is not yet supported.

## Documentation

- [Methodology and Validation Rules](docs/METHODOLOGY_AND_RULES.md)
- [Tutorials](docs/tutorials/README.md)
- [Desktop GUI Guide](docs/GUI_GUIDE.md)
- [CLI Guide](docs/CLI_GUIDE.md)
- [4ASD VEGFR-2 worked example](docs/examples/4asd_vegfr2_example/README.md)
- [Changelog](CHANGELOG.md)

## License

GPLv3 ([LICENSE.txt](LICENSE.txt)). Third-party tools keep their own [licenses](docs/LICENCES/README.txt).

Cite CarbonDock as: `Ibrahim Hepishy. CarbonDock (version 1.4.0). https://github.com/IbraHepishy/CarbonDock`

Each run exports `citations.txt` for the tools it used; BibTeX (`citations.bib`) exports from the GUI Exports panel and inside `.carbondock.zip` bundles.

Author: [Ibrahim Hepishy](https://github.com/IbraHepishy/CarbonDock)