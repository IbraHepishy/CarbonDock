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
  <a href="#installation">Installation</a> &middot;
  <a href="#quick-start">Quick Start</a> &middot;
  <a href="#features">Features</a> &middot;
  <a href="#benchmark">Benchmark</a> &middot;
  <a href="#limitations">Limitations</a> &middot;
  <a href="#documentation">Docs</a>
</p>

</div>

CarbonDock docks ligand series with AutoDock Vina, AutoDock4/AutoDock4Zn, Smina and GNINA, from a desktop app or `carbondock-cli`. It prepares, docks, audits every pose, then analyzes interactions, ADMET and SAR. Each project is one local `.cdock` file that stores everything.

Structures are never uploaded. Network use is limited to GET requests for RCSB/AlphaFold downloads, ligand-name lookups, tool installs and an optional update check.

![4ASD VEGFR-2 docking results with pose audit, 3D view and 2D interaction diagram](docs/images/workbench_results_3d_2d.png)

## Installation

### Native installers

Download `.exe`, `.pkg` or `.sh` from [GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases). See [Build and Verify Installers](docs/BUILD_INSTALLER.md) for checksums, provenance and building from source.

### From source (micromamba)

```bash
git clone https://github.com/IbraHepishy/CarbonDock.git && cd CarbonDock
micromamba env create -f environment-linux-macos.yml  # Windows: environment.yml
micromamba activate carbondock && carbondock
```

### From source (pip)

```bash
python -m venv .venv && source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[all]" && carbondock
```

### Included tools and add-ons

Shared Python core: `RDKit`, `Meeko`, `Open Babel`, `PDB2PQR`, `PLIP`, `pyKVFinder`. See [full matrix](docs/README.md#3-managing-external-engines--plugins).

| Route | Vina | AutoDock4 | fpocket | PyMOL |
| :--- | :---: | :---: | :---: | :---: |
| Installers | yes | if CI build succeeds | Linux/macOS | no |
| `environment-linux-macos.yml` | yes | yes | yes | yes |
| `environment.yml` (Windows) | no | no | no | yes |
| `pip install -e ".[all]"` | Linux/macOS | no | no | no |

Add extra tools via Setup Guide, **Environment**, or `carbondock-cli install-tool <name>`:

- **Recommended:** `vina` (`vina.exe` 1.2.7 on Windows), `gnina` (Linux/WSL2; no native macOS), `smina`, `autodock4`, `autogrid4`, `fpocket` (WSL2 on Windows), `posebusters`, `spyrmsd`, `pdbfixer`.
- **Optional:** `prolif`, `admet-ai` (RDKit fallback), `p2rank` (Java 11+), `pymol`.

## Quick Start

- **GUI:** click **Launch Walkthrough** for the bundled `4ASD` example.
- **CLI** (repo root; writes `./runs`): `carbondock-cli run docs/examples/4asd_vegfr2_example/workflow.json`.

## Features

- **Bond-order fidelity:** maps PDBQT coordinates back onto the prepared SDF before analysis and writes `CONECT` records.
- **Pose Audit:** checks connectivity, clashes, optional `PoseBusters` validity, `MMFF94s` strain, and redocking RMSD.
- **Consensus:** ranks via ECR; cross-engine poses within `2.0 Å` RMSD are labeled High Pose Agreement.
- **Analysis:** ADMET (BOILED-Egg, bioavailability radar, drug-likeness rules) and SAR views.
- **Caching & reproducibility:** reuses unchanged jobs by SHA-256 key; exports reports, `citations.txt`, BibTeX and `.carbondock.zip` bundles.
- **Dual UI & CLI:** switch between **Basic Autopilot** (`Quick Screen`, `Balanced`, `Protocol-Validated` — unlocks after a passing redock) and the **Advanced 8-Step Workbench**, or run the same 19-subcommand pipeline headless via `carbondock-cli`.

![Basic Autopilot workflow](docs/images/workflow_basic_autopilot.gif)

For the Advanced Workbench GIF, pocket/ADMET/SAR screenshots, and all thresholds and formulas, see [GUI Guide](docs/GUI_GUIDE.md) and [Methodology](docs/METHODOLOGY_AND_RULES.md).

## Benchmark

CarbonDock **1.4.0** self-redocking on 15 holo complexes: 9 Astex Diverse, 4 post-2021 PoseBusters (`7L11`, `7PRI`, `7QPP`, `7VNR`), and 2 bundled examples (`4ASD`, `4UWH`) — 5 protein kinases, 1 lipid kinase, 1 glucokinase, 3 proteases, 2 nuclear receptors, 2 zinc metalloenzymes (`AutoDock4Zn`), and 1 ion channel. Settings: `exhaustiveness = 8`, `seed = 42`, `gnina_cnn = fast` (CPU), `ad4_runs = 20`, PoseBusters 0.7.1, `RMSD ≤ 2.0 Å`.

| Engine | n | Top-1 ≤ 2 Å | Best-of-N ≤ 2 Å | Median RMSD (IQR), Å | PoseBusters pass | Median strain, kcal/mol | Mean time, s |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| AutoDock Vina | 15 | 80.0% | 93.3% | 0.85 (0.95) | 15/15 | 8.9 | 81.3 |
| Smina (`vinardo`) | 15 | 73.3% | 100.0% | 0.85 (2.09) | 15/15 | 9.2 | 99.7 |
| GNINA (`fast`) | 15 | 86.7% | 93.3% | 0.91 (0.83) | 15/15 | 8.4 | 74.0 |
| AutoDock4 | 13 | 69.2% | 92.3% | 1.21 (1.99) | 13/13 | 9.2 | 246.5 |
| AutoDock4Zn | 2 | 50.0% | 100.0% | 3.28 (1.76) | 2/2 | 14.2 | 202.1 |
| Consensus ECR | 15 | 80.0% | 100.0% | 0.85 (0.90) | 15/15 | 9.0 | 500.4 |
| Tier-Higher (CNN + refinement) | 15 | 93.3% | 100.0% | 0.78 (0.73) | 15/15 | 3.2 | 514.9 |

- **Tier-Higher:** enables `adaptive_exhaustiveness` (16 for 7–10 torsions; 24 for >10), `cnn_rescore_pooled` (10.0 kcal/mol strain gate) and `refine_poses` (≤ 0.20 Å `MMFF94s`, `ε = 4r`) via Step 2, Settings, `workflow.json`, or benchmark-only `--tier-higher`. `Protocol-Validated` uses `exhaustiveness = 16`, adaptive scaling and refinement, without pooled CNN reranking.
- **Strain & cache:** `MMFF94s` (`ε = 4r`, 0.05 Å tether) on all rows; only Tier-Higher relaxed poses first. Warm cache: `3.0 s` vs. `7,505.4 s`.
- **Pose agreement:** 61/66 agreeing pairs (92.4%; 90 total) were both ≤ 2.0 Å from crystal (5 false consensus); ECR tied Vina (80.0%) and trailed GNINA (86.7%).
- **Scope:** holo self-redocking (`n = 15`; 1 = 6.7%). GNINA solved 11/11 pre-2021 and 2/4 PoseBusters complexes (misses: zinc site `7PRI`, channel `7VNR`). Tier-Higher uses GNINA CNN; training overlap was not checked. [Full report](benchmarks/results/astex_posebusters_v1.4/benchmark_summary.md).

```bash
python benchmarks/run_redock_benchmark.py \
  --manifest benchmarks/manifests/astex_posebusters_subset.json \
  --engines "AutoDock Vina,Smina,GNINA,AutoDock4" \
  --exhaustiveness 8 --seed 42 --gnina-cnn-model fast --gnina-no-gpu \
  --ad4-runs 20 --parallel-entries 2 --cpu-per-engine 4 --tier-higher \
  --out benchmarks/results/astex_posebusters_v1.4
```

## Limitations

- Docking scores are not binding affinities (typical error ~2–3 kcal/mol).
- Rigid receptor; induced fit, cryptic pockets and loop movement are not modeled.
- No covalent docking, QM metal treatment or protein–ligand co-folding.
- ML plugins (ADMET-AI, P2Rank, GNINA) are less reliable outside drug-like small-molecule training domains.

## Documentation

[Methodology](docs/METHODOLOGY_AND_RULES.md) · [Tutorials](docs/tutorials/README.md) · [GUI Guide](docs/GUI_GUIDE.md) · [CLI Guide](docs/CLI_GUIDE.md) · [4ASD Example](docs/examples/4asd_vegfr2_example/README.md) · [Changelog](CHANGELOG.md)

## License

GPLv3 ([LICENSE.txt](LICENSE.txt)). Third-party tools keep their own [licenses](docs/LICENCES/README.txt).

Cite CarbonDock as: `Ibrahim Mohammed Hepishy. CarbonDock (version 1.4.0). https://github.com/IbraHepishy/CarbonDock`

Author: [Ibrahim Mohammed Hepishy](https://github.com/IbraHepishy)
