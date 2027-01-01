---
icon: lucide/rocket
---

# Getting Started with CarbonDock

**CarbonDock (`v1.4.0`)** is a local-first desktop and command-line molecular docking workbench for medicinal and computational chemists. It runs **AutoDock Vina**, **AutoDock4/AutoDock4Zn**, **Smina**, and **GNINA** on Windows, Linux, and macOS, storing every campaign in one portable `.cdock` file. Structures are never uploaded.

!!! note "Cite CarbonDock"
    Hepishy IM. *CarbonDock (version 1.4.0): Local-First Medicinal Chemistry Docking & Analysis Workbench.*
    <https://github.com/IbraHepishy/CarbonDock> &nbsp;·&nbsp;
    [Download BibTeX (`.bib`)](assets/carbondock.bib) &nbsp;·&nbsp;
    [Download RIS (`.ris`)](assets/carbondock.ris) &nbsp;·&nbsp;
    [CITATION.cff](https://github.com/IbraHepishy/CarbonDock/blob/main/CITATION.cff)

## Install

=== "Native Installers"

    Download the `.exe` (Windows), `.pkg` (macOS), or `.sh` (Linux) installer from **[GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)**. See [Build and Verify Installers](BUILD_INSTALLER.md) for SHA-256 checksums, build provenance, and building from source.

=== "Linux / macOS (micromamba)"

    ```bash
    git clone https://github.com/IbraHepishy/CarbonDock.git && cd CarbonDock
    micromamba env create -f environment-linux-macos.yml
    micromamba activate carbondock
    carbondock
    ```

=== "Windows (micromamba)"

    ```powershell
    git clone https://github.com/IbraHepishy/CarbonDock.git
    cd CarbonDock
    micromamba env create -f environment.yml
    micromamba activate carbondock
    carbondock-cli install-tool vina
    carbondock
    ```

=== "pip (from source)"

    ```bash
    python -m venv .venv
    source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -e ".[all]"
    carbondock
    ```

**Windows source installs: `environment.yml` does not include docking binaries—run `carbondock-cli install-tool vina` after activating the environment, or use the native `.exe` installer.**

Launch the desktop app anytime with:

```bash
carbondock
```

## CarbonDock in a nutshell

![4ASD VEGFR-2 docking results with 5-layer Pose Audit, 3Dmol.js pose, and 2D interaction diagram](images/workbench_results_3d_2d.png)

Every project shares one headless pipeline and opens interchangeably in **[Basic Autopilot](interfaces/basic-mode.md)** (a 3-screen guided workflow with `Quick Screen`, `Balanced`, and redock-validated `Protocol-Validated` presets) or the **[Advanced 8-Step Workbench](interfaces/advanced-mode.md)** (full control over [engines and plugins](guides/engines-and-plugins.md), chains, metals, waters, PROPKA titration, pocket modes, consensus scoring, and optional Tier-Higher controls).

Docked PDBQT coordinates are reconstructed onto the authoritative prepared SDF before the **[5-Layer Pose Audit](METHODOLOGY_AND_RULES.md)** (`CONECT` PDBs, clashes, optional PoseBusters, `MMFF94s` strain, RMSD). **[Results & Viewers](interfaces/results-and-viewers.md)** unifies `Docking & Poses` (PLIP, ProLIF, Consensus, 6-Dim Evidence), `ADMET & Developability` (BOILED-Egg, Oral Radar, rules, ADMET-AI / RDKit fallback), `SAR & MedChem`, and `Exports & Reproducibility`. For automation, [storage and reproducibility](guides/storage-and-reproducibility.md), or the [v1.4.0 benchmark](guides/benchmark.md), see **[`carbondock-cli`](CLI_GUIDE.md)** (19 subcommands) and the **[Tutorials](tutorials/README.md)**.

## License

CarbonDock is distributed under the **GNU GPLv3** license ([LICENSE.txt](https://github.com/IbraHepishy/CarbonDock/blob/main/LICENSE.txt)). Third-party tools retain their own licenses in [`LICENCES/README.txt`](LICENCES/README.txt).
