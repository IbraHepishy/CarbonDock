<div align="center">

<img src="src/carbondock/data/carbondock_icon.png" alt="CarbonDock Logo" width="128" />

<h1>CarbonDock</h1>

<p><strong>Local-First Medicinal Chemistry Docking &amp; Analysis Workbench</strong></p>

<p>
  <a href="https://github.com/IbraHepishy/CarbonDock/releases"><img src="https://img.shields.io/github/v/release/IbraHepishy/CarbonDock?style=flat-square&color=167E73&label=release" alt="Release" /></a>
  <a href="https://github.com/IbraHepishy/CarbonDock/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/IbraHepishy/CarbonDock/ci.yml?style=flat-square&color=167E73&label=CI" alt="CI Status" /></a>
  <a href="LICENSE.txt"><img src="https://img.shields.io/badge/license-GPLv3-167E73?style=flat-square" alt="License GPLv3" /></a>
  <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-167E73?style=flat-square" alt="Platforms" />
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/PySide6-Qt6-41CD52?style=flat-square&logo=qt&logoColor=white" alt="PySide6" />
  <img src="https://img.shields.io/badge/RDKit-cheminformatics-26B8A8?style=flat-square" alt="RDKit" />
  <img src="https://img.shields.io/badge/Open%20Babel-3.1%2B-26B8A8?style=flat-square" alt="Open Babel" />
  <img src="https://img.shields.io/badge/3Dmol.js-embedded%203D-167E73?style=flat-square" alt="3Dmol.js" />
  <img src="https://img.shields.io/badge/SQLite-.cdock%20store-0F1419?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite .cdock" />
</p>

<p>
  <a href="#scientific-relevance">Scientific Relevance</a> &middot;
  <a href="#core-capabilities">Core Capabilities</a> &middot;
  <a href="#scientific--software-stack">Stack</a> &middot;
  <a href="#installation">Installation</a> &middot;
  <a href="#documentation">Documentation</a> &middot;
  <a href="#citing-scientific-tools">Citations</a>
</p>

</div>

---

## Scientific Relevance

Conventional docking wrappers frequently obscure bond-order loss across the PDBQT boundary, conflate empirical docking scores with experimental affinity, or scatter provenance across ad-hoc scripts. **CarbonDock** addresses these challenges by uniting bench-chemist usability with computational rigor — driving one local-first pipeline, one transactional `.cdock` SQLite project store, and one declarative parameter registry across both desktop workflows and headless CLI automation.

| Scientific Guarantee | How CarbonDock Enforces It |
| :--- | :--- |
| **Bond-Order Preservation** | Maps docked coordinates back onto the authoritative prepared SDF template instead of perceiving bonds from PDBQT alone, emitting `CONECT` records for downstream RDKit, PLIP, ProLIF, and RMSD analysis. |
| **8-Level Molecular Identity** | Tracks parent-to-child lineage (`compound_id` &rarr; `original_smiles` &rarr; `standardized_smiles` &rarr; `inchikey` &rarr; `state_id` &rarr; `conformer_id` &rarr; `atom_map_id` &rarr; `pose_id`) with `InChIKey` refreshed from the prepared SDF. |
| **5-Layer Pose Audit &amp; Redock Gate** | Evaluates every pose across Chemical Identity, Structural Compatibility (box containment &amp; steric clashes), Physical Plausibility (optional `PoseBusters`), heavy-atom-tethered `MMFF94s` strain, and Binding-Mode Evidence (Redock Gate `≤ 2.0 Å`, contact recovery %, cross-engine RMSD). |
| **Honest Typed Metrics** | Keeps empirical energies (`kcal/mol`), GNINA neural metrics (`CNN Score`, `CNN Affinity`, `CNN_VS`, `Intramol`), ML predictions, and experimental `IC50`/`Ki`/`Kd` strictly separated. Cross-engine `RMSD ≤ 2.0 Å` is labeled **High Pose Agreement**, never experimental confidence. |

---

## Core Capabilities

- **One Core, Dual Interface:** Run the exact same pipeline via a 3-screen **Basic Autopilot** (`Quick Screen`, `Balanced`, Redock-Gate-locked `Protocol-Validated`), a full 8-step **Advanced Workbench** with persistent context-aware **3D (`3Dmol.js`) + 2D** inspection, or the headless `carbondock-cli`.
- **Multi-Engine Consensus Docking:** Execute a single engine or combine 2+ engines (**AutoDock Vina 1.2.x**, **AutoDock4 / AutoDock4Zn**, **Smina**, **GNINA**) with live re-ranking (**ECR**, **Mean Rank**, **Z-Score**), cross-engine pose agreement RMSD, computational efficiency indices (`cLE`, `cLLE`, `cBEI`, `cSEI`), and **SHA-256 content-addressed caching**.
- **Focused Receptor Curation &amp; Pocket-Proximity Health:** Ingest local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` (`Gemmi`) or opt-in fetches from **RCSB PDB** / **AlphaFold DB**, curate chains/cofactors/metals/waters, classify missing heavy atoms and chain breaks relative to the binding site (`≤ 8 Å` repair recommended vs. `> 15 Å` safe to ignore), and run opt-in **`PDBFixer`** repair.
- **Ligand Standardization &amp; MedChem Profiling:** Multi-format ingestion and **Paste SMILES** with RDKit validation, canonical deduplication, optional stereoisomer enumeration, protein-as-ligand rejection, **`Dimorphite-DL`** pH protonation, Kekulé 2D depictions, `QED`/`Fsp³`/`PAINS`/`Brenk`/Tanimoto descriptors, and `Meeko` PDBQT generation.
- **Consensus Pocket Detection &amp; Co-Crystal Redocking:** Runs consensus **`pyKVFinder` + `fpocket`** when both are available (with standalone **`P2Rank`** ML plugin support), symmetry-corrected heavy-atom RMSD (optional `spyrmsd`), and PyMOL box/pose/overlay visualization.
- **3D/2D Interaction Profiling &amp; SAR Analytics:** In-process **PLIP** and optional **ProLIF** profiling, organic **2D Interaction Diagrams**, residue-only **2D Pocket Diagrams**, **SAR SVG charts**, scrollable **Residue IFP Matrix**, **4-sheet `.xlsx`**, interactive **`.html` reports**, and verifiable **`.carbondock.zip`** reproducibility bundles.

---

## Scientific &amp; Software Stack

| Layer | Technologies |
| :--- | :--- |
| **Docking Engines** | AutoDock Vina 1.2.x, AutoDock4 / AutoDock4Zn, Smina, GNINA (CNN) |
| **Chemistry &amp; Preparation** | RDKit, Open Babel 3.1+, Meeko, Gemmi, PDB2PQR / PROPKA, Dimorphite-DL, Biopython |
| **Pocket Detection &amp; Pose QC** | `pyKVFinder` + `fpocket` (consensus), built-in cavity detector, `MMFF94s` tethered strain |
| **Visualization &amp; Profiling** | PySide6 (Qt 6), embedded `3Dmol.js` (BSD-3-Clause), PLIP, pure-Python SVG charts, PyMOL bridge |
| **Persistence &amp; Packaging** | SQLite 3 (`.cdock`) + JSON manifest v1.1, `XlsxWriter`, Conda `constructor` (`.exe`/`.pkg`/`.sh`) |
| **Optional Modular Plugins** | `P2Rank` (Java 11+), `PDBFixer` + OpenMM, `PoseBusters`, `spyrmsd`, `ProLIF`, isolated `admet-ai` |

---

## Installation

### Option A — Native Installer (Recommended for End Users)
Download the installer matching your OS from **[CarbonDock GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)**:
- **Windows:** `CarbonDock-*-Windows-x86_64.exe` (launch via `Launch_CarbonDock.bat`)
- **macOS:** `CarbonDock-*-MacOSX-*.pkg` (launch via `CarbonDock.command`)
- **Linux:** `CarbonDock-*-Linux-x86_64.sh` (creates a desktop launcher)

### Option B — Conda / Mamba (From Source)
```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
conda env create -f environment.yml              # Windows, Linux, macOS
# Linux / macOS with bundled Vina, AutoDock4, AutoGrid4, and fpocket:
conda env create -f environment-linux-macos.yml
conda activate carbondock
```

### Option C — Virtual Environment (`pip`)
```bash
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows:       .venv\Scripts\activate
pip install -e ".[all,dev]"
```

> **Optional Plugins &amp; Standalone Engines:** `smina`, `gnina`, `p2rank`, `pdbfixer` (`pdbfixer + openmm`), `posebusters`, `spyrmsd`, `prolif`, and `admet-ai` remain modular and can be installed from the GUI **Environment** manager or via `carbondock-cli install-tool <name>`.

### Quick Launch
```bash
carbondock                  # Launch the Desktop GUI
carbondock-cli check-env    # Verify Python dependencies and docking engines
carbondock-cli --help       # Inspect CLI subcommands
```

---

## Documentation

| Resource | Description |
| :--- | :--- |
| **[Desktop GUI User Guide](Doc/GUI_GUIDE.md)** | Complete walkthrough of the Start Lobby, Basic Autopilot, Advanced 8-step Workbench, 3D+2D inspector, Activity Log, Environment/Settings, Pose Audit, exports, and troubleshooting. |
| **[CLI User Guide (`carbondock-cli`)](Doc/CLI_GUIDE.md)** | End-to-end recipes, all 16 subcommands, `workflow.json` schemas, HPC execution, benchmarking, testing, and installer builds. |
| **[Manual Index](Doc/README.md)** | Architectural and scientific summary across desktop and CLI workflows. |
| **[Tutorials (I–VI)](Doc/Tutorials/README.md)** | Bundled sample structures and step-by-step docking exercises. |
| **[Changelog](CHANGELOG.md)** | Release history and feature notes. |

---

## Citing Scientific Tools

CarbonDock exports run-specific `citations.txt` and BibTeX entries (standalone and inside `.carbondock.zip` bundles) listing only the scientific software invoked in that run — including AutoDock Vina, AutoDock4/4Zn, Smina, GNINA, PDB2PQR, PDBFixer, Dimorphite-DL, Gemmi, Open Babel, Meeko, `pyKVFinder`, `fpocket`, `P2Rank`, `PoseBusters`, `spyrmsd`, PLIP, ProLIF, AlphaFold DB, and RDKit. Citations are also browseable inside **Environment** and **Step 8 → Exports &amp; Reproducibility**.

## License &amp; Author

- **License:** GNU General Public License v3.0 ([LICENSE.txt](LICENSE.txt)). Third-party scientific tools retain their respective upstream licenses ([Doc/LICENCES/README.txt](Doc/LICENCES/README.txt)).
- **Author:** Ibrahim Hepishy &mdash; [github.com/IbraHepishy/CarbonDock](https://github.com/IbraHepishy/CarbonDock)
