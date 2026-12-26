# CarbonDock

**CarbonDock (`v1.3.0`)** is a cross-platform (**Windows, Linux, and macOS**) Python 3.10+ & **PySide6** local-first Medicinal Chemistry Docking & Analysis Workbench supporting **AutoDock Vina**, **AutoDock4**, **AutoDock4Zn**, **Smina**, and **GNINA** — featuring a **Start Lobby + Dual UI** (**Basic Autopilot** 3-screen workflow & **Advanced** 8-step Workbench) styled in the Pine-Emerald Light/Dark design system (bundled **IBM Plex Sans & Mono** fonts, dynamic `ThemedIconEngine`, zero inline QSS), a shared `SelectionStore` and declarative `PARAMETER_REGISTRY`, persistent context-aware **3D (`3Dmol.js` v3.0.0) + 2D** molecular inspector across steps, **co-crystal default pocket with RCSB CCD chemical name lookup**, **SQLite `.cdock` project storage with SHA-256 caching**, **5-layer Pose Audit & Redock Gate**, **6-Dimension Compound Evidence Profile**, **consensus pocket detection (`pyKVFinder` + `fpocket`) & standalone `P2Rank` plugin**, **native in-process PLIP / optional ProLIF profiling with 3-page Results (`Docking & Poses`, `SAR & MedChem`, `Exports & Reproducibility`)**, **per-app filterable dark console Activity Log drawer**, and **verifiable `.carbondock.zip` reproducibility bundles**.

---

## Key Features

1. **Start Lobby, Precision Dual-UI Workbench & Persistent 3D+2D Inspector**
   - Launches into a clean **Start Lobby** with a subtle chemical lattice backdrop, top **`Basic | Advanced`** mode icon cards (descriptions directly below), aligned **equal-height** New/Open + searchable **Recent Projects** cards (`CarbonDock_Projects` default), async loading overlay, and a separate dismissible bottom **Tutorials / `4UWH` Guided Example** strip.
   - **Basic — Autopilot (3 Screens):** Visual 3-stage pipeline readiness banner, 7:5 Setup canvas with numbered cards (Receptor + metadata chips, Ligands drop zone + Paste SMILES + **live RDKit 2D thumbnail preview**, framed-icon `Quick Screen` / `Balanced` / Redock-Gate-locked `Protocol-Validated` preset cards) + readiness checklist & **Auditable Run Summary**, balanced 2-column Screen 2 pairing live 4-stage pipeline + elapsed timer with a read-only **Run Summary**, and Results with toggleable `3Dmol.js` view.
   - **Advanced — 8-Step Workbench:** Slim `42px` top header with expandable `Tools` popover & rounded `Basic | Advanced` switch, responsive `46px` icon-enhanced **`StepperRail`** (checkmarks, chevrons, auto-compact `<1360px`), and a **closable, resizable, redistributable 3D (`3Dmol.js`) + 2D Inspector** (`Right`, `Left`, `Bottom` horizontal `3D | 2D`, `Float` window) with auto-extracted co-crystal framing in Step 6, residue-only **2D Pocket**, and organic LigPlot-style **2D Interactions** (transparent Kekulé center, hydrophobic eyelash arcs, capsule pills) + loopback `127.0.0.1` **Open 3D in Browser**.
   - **Non-Blocking UX & Per-App Activity Log Drawer:** Lightweight `MolecularSpinnerWidget` + centered `LoadingOverlayWidget` with **Stop Animation** toggle & lazy step hydration, plus collapsed `32px` bar expanding into a `#0F1419` dark monospace console with tool source chips, severity toggles, live search, and `.log` export.
   - **Structured Terminal Diagnostics:** `core/logging_setup.py` emits idempotent startup timing, runtime/WebEngine probe, and project lifecycle logs (controlled via `CARBONDOCK_LOG_LEVEL`).
   - Pine-Emerald Light & Dark themes with bundled **IBM Plex Sans & Mono** fonts, dynamic `ThemedIconEngine`, 7-category **Global Default Settings** (`config.json`), and 3-tab **Environment Manager** (`Conda / Binaries`, `Python (pip)`, `Plugins`).

2. **Trustworthy Docking, 8-Level Identity & 5-Layer Pose Audit**
   - Bond-order-preserving pose reconstruction across the PDBQT docking boundary (`.sdf` + `CONECT` `.pdb`) and relational **8-level molecular identity lineage** in `.cdock`.
   - **5-Layer Pose Audit** (`Evidence Consistent` / `Review Required` / `QC Failed`): Chemical Identity (refreshed InChIKey connectivity match vs. prepared SDF), Structural Compatibility (box containment & steric clashes), Physical Plausibility (optional `PoseBusters`), Conformational Strain (heavy-atom-tethered `MMFF94s` local relaxation), and Binding-Mode Evidence (Redock Gate `≤ 2.0 Å`, PLIP contact recovery %, cross-engine RMSD).
   - **Content-addressed SHA-256 docking cache** inside `.cdock` and verifiable **`.carbondock.zip` reproducibility bundles** (`carbondock-cli bundle` / `reproduce --verify-only`).

3. **Multi-Engine Consensus Docking & Deep-Learning Scoring**
   - Run 1 engine or 2+ engines (**AutoDock Vina 1.2.x**, **AutoDock4 / AutoDock4Zn**, **Smina**, **GNINA (CNN)**) with a live ligand×engine matrix and bounded parallel batch execution (including AutoDock4 after shared AutoGrid4 map generation).
   - Live re-ranking without re-docking via **ECR (default)**, **Mean Rank**, or **Z-Score**, cross-engine **Pose Agreement RMSD** (**High Pose Agreement** at `≤ 2.0 Å` — clearly distinguished from experimental affinity), MedChem efficiency indices (**LE**, **LLE**, **BEI**, **SEI**), full GNINA score columns (`CNN Score`, `CNN Affinity`, `CNN_VS`, `Intramol`), and **PyMOL consensus overlay**.
   - Fast reproducible defaults: `exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, `protonation = auto`, `AMBER` at pH `7.4`.

4. **Focused-Target Receptor Curation, Pocket-Proximity Health & Paste SMILES**
   - Load local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` (via **`Gemmi`**), fetch by **RCSB PDB ID**, or fetch **AlphaFold DB v6** models by UniProt ID (with pLDDT warnings).
   - Per-chain checkboxes, classified **Biological Cofactors**, **Metal Ions** (editable charges), **Co-Crystal Ligands** (one-click **Redock Co-Crystal**), and distance-based crystallographic waters.
   - **Pocket-Proximity Health Banner:** Classifies missing backbone/side-chain heavy atoms and chain breaks relative to the binding site (`≤ 8 Å` repair recommended vs. `> 15 Å` safe to ignore), paired with opt-in **`PDBFixer`** repair.
   - Embedded **Paste SMILES** drawer (live RDKit validation, canonical deduplication, optional stereoisomer enumeration), protein-as-ligand rejection, **`Dimorphite-DL`** pH protonation, extended descriptors (`QED`, `Fsp3`, `PAINS`, `Brenk`, Tanimoto similarity), and Kekulé 2D structure previews.

5. **Consensus Pocket Detection & Co-Crystal Redocking Validation**
   - **`auto`** mode uses **Consensus (`pyKVFinder` + `fpocket`)** whenever both are available, with fallback to single detector or built-in cavity detection.
   - Standalone **`P2Rank`** ML pocket predictor plugin (installable via **Environment → Plugins**, requires Java 11+).
   - Symmetry-corrected heavy-atom RMSD (optional **`spyrmsd`** with RDKit/Hungarian fallback), interactive Redock RMSD selection, and **PyMOL** alignment/box preview.

6. **Native In-Process PLIP, 3-Page Results (`Docking & Poses` / `SAR & MedChem` / `Exports & Reproducibility`)**
   - Single-pose and **Batch PLIP (Top N Poses)** with race-free complex assembly, LigPlot-style 2D interaction diagram, and 3-page Step 8 workspace:
     - **Docking & Poses:** Full-height single/consensus ranking table, pose inspector, PLIP table, and 6-Dimension Evidence Profile.
     - **SAR & MedChem:** 2×2 HiDPI SVG charts (efficiency scatter, engine correlation, descriptor distributions, hotspots), scrollable **Residue IFP Matrix**, and **MedChem Developability** strip (`QED`, `Fsp³`, `MMFF94s Strain`, `PAINS / Brenk`).
     - **Exports & Reproducibility:** Selectable campaign artifacts (**4-sheet `.xlsx`**, **Standalone Interactive `.html`**, **`.pml / .svg` figures**, **`.carbondock.zip` reproducibility bundle**, optional **`.csv`**), live **Methods paragraph**, and BibTeX citation copy.

7. **Headless CLI Automation (`carbondock-cli`)**
   - 16 subcommands covering environment checks, tool installation, inspection, pocket detection, receptor/ligand preparation, batch workflows (`workflow.json`), PLIP/HTML exports, and `.carbondock.zip` verification.

---

## Documentation & Guides
- **[Desktop GUI User Guide](Doc/GUI_GUIDE.md)** — Complete step-by-step manual for all 8 guided steps, settings, Environment/Plugins, Pose Audit, exports, and troubleshooting.
- **[CLI User Guide (`carbondock-cli`)](Doc/CLI_GUIDE.md)** — All 16 subcommands, `workflow.json` schemas, reproducibility bundles, and Gate 1.5 benchmarks.
- **[Release Notes / Changelog](CHANGELOG.md)** — Detailed summary of what's new in `v1.3.0` and earlier releases.
- **[CarbonDock Manual Index](Doc/README.md)**
- **[Step-by-Step Tutorials (I–VI)](Doc/Tutorials/README.md)**

---

## Installation

### Option A: Pre-Built Native Installer (End Users — No Conda Required)
Download the installer for your OS from **[CarbonDock GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)**:
- **Windows:** `CarbonDock-*-Windows-x86_64.exe` (launch via `Launch_CarbonDock.bat`)
- **macOS:** `CarbonDock-*-MacOSX-*.pkg` (launch via `CarbonDock.command`)
- **Linux:** `CarbonDock-*-Linux-x86_64.sh` (creates a desktop launcher)

### Option B: Conda / Mamba (From Source)
```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
conda env create -f environment.yml          # Windows, Linux, and macOS
# On Linux/macOS, to also bundle autodock-vina, autodock4, autogrid4, and fpocket:
conda env create -f environment-linux-macos.yml
conda activate carbondock
carbondock
```

> **Optional Plugins & Standalone Engines:** `smina`, `gnina`, `p2rank`, `pdbfixer` (`pdbfixer + openmm`), `posebusters`, `spyrmsd`, and `admet-ai` are intentionally kept modular and can be installed directly from **Environment** (or `carbondock-cli install-tool <name>`).

### Option C: Virtual Environment + `pip`
```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -e ".[all,dev]"
```

Verify your setup:
```bash
carbondock-cli check-env
```

---

## Running the GUI & CLI
```bash
# Desktop GUI
carbondock
# or without installing console scripts:
PYTHONPATH=src python3 -m carbondock                  # Linux / macOS
$env:PYTHONPATH="src"; python -m carbondock           # Windows (PowerShell)

# Headless CLI batch workflow
carbondock-cli run workflow.json
carbondock-cli bundle ./runs/MyProject/project.carbondock.json
carbondock-cli reproduce ./runs/MyProject/MyProject.carbondock.zip --verify-only
```

See **[Doc/GUI_GUIDE.md](Doc/GUI_GUIDE.md)** and **[Doc/CLI_GUIDE.md](Doc/CLI_GUIDE.md)** for complete instructions and examples.

---

## Repository Structure
```text
├── src/carbondock/       # Cross-platform CarbonDock source package
├── tests/                # 16 domain pytest modules (unit, integration, and offscreen GUI)
├── benchmarks/           # Gate 1.5 redocking & Pose Audit benchmark runner
├── packaging/            # Conda constructor recipe & optional PyInstaller helper
├── .github/workflows/    # Cross-platform CI & native installer release workflows
├── docs/                 # DESIGN.md, ADRs & Antigravity multi-agent setup guide
├── Doc/                  # GUI guide, CLI guide, manual, tutorials & sample data
├── environment.yml       # Cross-platform Conda environment (Win/Linux/macOS)
├── environment-linux-macos.yml
└── pyproject.toml        # Package metadata (v1.3.0) and entry points
```

---

## Testing & Building Installers (Maintainers)
Run linting, static type checks, and the test suite (`pytest` + `pytest-qt`):
```bash
ruff check src/ tests/
pyright
QT_QPA_PLATFORM=offscreen pytest -m unit -q   # fast unit tier
QT_QPA_PLATFORM=offscreen pytest -v           # full suite + qtbot GUI tests
# Optional on-demand coverage audit (scientific modules only — not a CI % gate):
QT_QPA_PLATFORM=offscreen pytest -m unit --cov=carbondock.chemistry --cov=carbondock.analysis --cov=carbondock.core --cov-report=term-missing
```
Build a native full-stack installer with Conda `constructor`:
```bash
conda install -c conda-forge constructor
python packaging/build_constructor.py --offline-wheels --output-dir dist/installers
```
Pushing a `v*` tag triggers [`.github/workflows/release-installers.yml`](.github/workflows/release-installers.yml) to build and publish `.exe`, `.pkg`, and `.sh` installers on GitHub Releases.

---

## Citing Scientific Tools
CarbonDock exports paper-only `citations.txt` and BibTeX references (inside `.carbondock.zip` bundles) listing the tools used in each run (AutoDock Vina, AutoDock4/4Zn, Smina, GNINA, PDB2PQR, PDBFixer, Dimorphite-DL, Gemmi, Open Babel, Meeko, `pyKVFinder`, `fpocket`, `P2Rank`, `PoseBusters`, `spyrmsd`, PLIP, AlphaFold DB, RDKit). You can also browse and copy citations in the **Environment** tab.

---

## License & Author
- **License:** GNU General Public License v3.0 ([LICENSE.txt](LICENSE.txt)). Third-party scientific tools retain their respective upstream licenses ([Doc/LICENCES/README.txt](Doc/LICENCES/README.txt)).
- **Author:** Ibrahim Hepishy — [github.com/IbraHepishy/CarbonDock](https://github.com/IbraHepishy/CarbonDock)
