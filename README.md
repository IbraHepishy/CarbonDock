# CarbonDock

**CarbonDock (`v1.3.0`)** is a cross-platform (**Windows, Linux, macOS**), local-first, GPLv3 **Medicinal Chemistry Docking & Analysis Workbench** designed for transparent, reproducible structure-based design.

Conventional docking wrappers often obscure bond-order loss across the PDBQT boundary, conflate empirical docking scores with experimental affinity, or scatter provenance across ad-hoc scripts. CarbonDock addresses these gaps by pairing an approachable bench-chemist interface with a **single auditable pipeline**, **8-level molecular identity lineage**, a **5-layer Pose Audit & Redock Gate**, **multi-engine consensus docking**, and **verifiable `.carbondock.zip` reproducibility bundles** — all working locally without mandatory cloud services.

---

## Core Capabilities

- **One Core, Dual Interface (`Basic` Autopilot & `Advanced` Workbench):** Run the exact same computational pipeline, `.cdock` SQLite project store, and declarative `PARAMETER_REGISTRY` through a calm 3-screen **Basic Autopilot** (`Quick Screen`, `Balanced`, Redock-Gate-locked `Protocol-Validated`), a full 8-step **Advanced Workbench** with persistent context-aware **3D (`3Dmol.js`) + 2D** inspection, or the headless `carbondock-cli`.
- **Multi-Engine Consensus Docking:** Screen with one engine or combine 2+ engines (**AutoDock Vina 1.2.x**, **AutoDock4 / AutoDock4Zn**, **Smina**, and **GNINA**) with live re-ranking (**ECR**, **Mean Rank**, **Z-Score**), cross-engine **Pose Agreement RMSD** (labeled honestly as *High Pose Agreement* at `≤ 2.0 Å`, never experimental confidence), and **SHA-256 content-addressed caching**.
- **Trustworthy Chemistry & 5-Layer Pose Audit:** Map docked coordinates back onto the authoritative prepared SDF (preserving bond orders and emitting `CONECT` records), track **8-level identity** (`compound_id` → `pose_id` with refreshed `InChIKey`), and audit every pose across Chemical Identity, Structural Compatibility, optional `PoseBusters`, heavy-atom-tethered `MMFF94s` strain, and Binding-Mode Evidence (Redock Gate `≤ 2.0 Å`, contact recovery, cross-engine RMSD).
- **Honest Typed Metrics:** Keep empirical energies (`kcal/mol`), GNINA neural metrics (`CNN Score`, `CNN Affinity`, `CNN_VS`, `Intramol`), ML predictions, and experimental `IC50`/`Ki`/`Kd` strictly separated, tagging efficiency indices (`cLE`, `cLLE`, `cBEI`, `cSEI`) with computational provenance.
- **Focused Receptor Curation & Pocket-Proximity Health:** Ingest local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` (`Gemmi`) or opt-in fetches from **RCSB PDB** / **AlphaFold DB**, curate chains/cofactors/metals/waters, classify missing atoms by distance to the binding site (`≤ 8 Å` repair recommended vs. `> 15 Å` safe to ignore), and run opt-in **`PDBFixer`** repair.
- **Ligand Standardization & MedChem Profiling:** Multi-format ingestion and **Paste SMILES** with RDKit validation, canonical deduplication, optional stereoisomer enumeration, protein-as-ligand rejection, **`Dimorphite-DL`** pH protonation, Kekulé 2D previews, `QED`/`Fsp³`/`PAINS`/`Brenk`/Tanimoto descriptors, and `Meeko` PDBQT generation.
- **Pocket Detection, Interactions & Reporting:** Consensus pocket detection (**`pyKVFinder` + `fpocket`**) plus standalone **`P2Rank`** plugin; symmetry-corrected heavy-atom RMSD (optional `spyrmsd`); in-process **PLIP** and optional **ProLIF** profiling with organic **2D Interaction Diagrams**, **SAR charts**, **Residue IFP Matrix**, **4-sheet `.xlsx`**, interactive **`.html` reports**, **PyMOL** scripts, and verifiable **`.carbondock.zip`** bundles.

---

## Installation

### Option A: Native Installer (Recommended for End Users)
Download the installer for your OS from **[CarbonDock GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)**:
- **Windows:** `CarbonDock-*-Windows-x86_64.exe` (launch via `Launch_CarbonDock.bat`)
- **macOS:** `CarbonDock-*-MacOSX-*.pkg` (launch via `CarbonDock.command`)
- **Linux:** `CarbonDock-*-Linux-x86_64.sh` (creates a desktop launcher)

### Option B: Conda / Mamba (From Source)
```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
conda env create -f environment.yml              # Windows, Linux, macOS
# Linux / macOS with bundled Vina, AutoDock4, AutoGrid4, and fpocket:
conda env create -f environment-linux-macos.yml
conda activate carbondock
```

### Option C: Virtual Environment (`pip`)
```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -e ".[all,dev]"
```

> **Optional Plugins & Standalone Engines:** `smina`, `gnina`, `p2rank`, `pdbfixer` (`pdbfixer + openmm`), `posebusters`, `spyrmsd`, `prolif`, and `admet-ai` remain modular and can be installed from the GUI **Environment** manager or via `carbondock-cli install-tool <name>`.

### Quick Launch
```bash
carbondock                  # Launch the Desktop GUI
carbondock-cli check-env    # Verify Python dependencies and docking engines
carbondock-cli --help       # Inspect CLI subcommands
```

---

## Documentation
- **[Desktop GUI User Guide](Doc/GUI_GUIDE.md)** — Complete walkthrough of the Start Lobby, Basic Autopilot, Advanced 8-step Workbench, 3D+2D inspector, Activity Log, Environment/Settings, Pose Audit, exports, and troubleshooting.
- **[CLI User Guide (`carbondock-cli`)](Doc/CLI_GUIDE.md)** — End-to-end recipes, all 16 subcommands, `workflow.json` schemas, HPC execution, benchmarking, testing, and installer build commands.
- **[CarbonDock Manual Index](Doc/README.md)** · **[Step-by-Step Tutorials (I–VI)](Doc/Tutorials/README.md)** · **[Changelog](CHANGELOG.md)**

---

## Citing Scientific Tools
CarbonDock exports run-specific `citations.txt` and BibTeX entries (and inside `.carbondock.zip` bundles) covering only the scientific software actually invoked in that run (AutoDock Vina, AutoDock4/4Zn, Smina, GNINA, PDB2PQR, PDBFixer, Dimorphite-DL, Gemmi, Open Babel, Meeko, `pyKVFinder`, `fpocket`, `P2Rank`, `PoseBusters`, `spyrmsd`, PLIP, ProLIF, AlphaFold DB, RDKit). You can also copy citations from **Environment** or **Step 8 → Exports & Reproducibility**.

## License & Author
- **License:** GNU General Public License v3.0 ([LICENSE.txt](LICENSE.txt)). Third-party tools retain their upstream licenses ([Doc/LICENCES/README.txt](Doc/LICENCES/README.txt)).
- **Author:** Ibrahim Hepishy — [github.com/IbraHepishy/CarbonDock](https://github.com/IbraHepishy/CarbonDock)
