<div align="center">

<img src="src/carbondock/data/carbondock_icon.png" alt="CarbonDock Logo" width="112" />

<h1>CarbonDock</h1>

<p><strong>A local desktop &amp; CLI docking workbench for medicinal and computational chemists.</strong></p>

<p>
  <a href="https://github.com/IbraHepishy/CarbonDock/releases"><img src="https://img.shields.io/github/v/release/IbraHepishy/CarbonDock?style=flat-square&color=167E73&label=release" alt="Release" /></a>
  <a href="LICENSE.txt"><img src="https://img.shields.io/badge/license-GPLv3-167E73?style=flat-square" alt="License GPLv3" /></a>
  <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-167E73?style=flat-square" alt="Platforms" />
</p>

<p>
  <a href="#workflow-walkthroughs">Workflows</a> &middot;
  <a href="#screenshots">Screenshots</a> &middot;
  <a href="#what-it-does-differently">Why CarbonDock</a> &middot;
  <a href="#quick-example-4asd-vegfr-2-kinase">Example Run</a> &middot;
  <a href="#installation">Installation</a> &middot;
  <a href="#scope--limitations">Limitations</a> &middot;
  <a href="#documentation">Docs</a>
</p>

</div>

CarbonDock wraps **AutoDock Vina**, **AutoDock4 / AutoDock4Zn**, **Smina**, and **GNINA** inside one PySide6 desktop app and one headless CLI (`carbondock-cli`). It keeps your project in a single local SQLite file (`.cdock`), preserves ligand bond orders after docking, flags questionable poses, and exports reproducible reports — without sending structures to external servers unless you explicitly click a PDB/AlphaFold fetch button.

![CarbonDock Advanced Workbench showing 4ASD VEGFR-2 docking results, Redock Gate PASS (0.51 Å), 5-layer Pose Audit, live 3Dmol.js complex with PLIP labels, and 2D interaction diagram](docs/images/workbench_results_3d_2d.png)

---

## Workflow Walkthroughs

One local computational engine powers both interfaces — switch mid-project anytime, or launch the **bundled `4ASD` VEGFR-2 kinase guided example** straight from the Start Lobby (included inside installed packages and source checkouts).

### Basic Autopilot (3-Screen Guided Flow)

For bench chemists and routine screening campaigns: pick a receptor, ligands, co-crystal pocket, and preset (`Quick Screen`, `Balanced`, or Redock-Gate-locked `Protocol-Validated`), run with staged progress, and inspect results with live `3Dmol.js` and atom-linked 2D interaction diagrams.

![CarbonDock Basic Autopilot labeled 4-step workflow GIF](docs/images/workflow_basic_autopilot.gif)

### Advanced Workbench (8-Step Full-Control Flow)

For computational chemists: full control over engines, consensus ranking, chains/metals/waters, ligand preparation & QC, pocket/box geometry, 5-layer Pose Audit, dedicated **ADMET & Developability** (`BOILED-Egg`, Oral Bioavailability Radar, 12 endpoints & drug-likeness rules), **SAR & MedChem** (Light & Dark themes), and reproducible exports.

![CarbonDock Advanced 8-step Workbench labeled workflow GIF](docs/images/workflow_advanced_workbench.gif)

---

## Screenshots

| Start Lobby (Mode switch & bundled `4ASD` walkthrough) | Basic Autopilot (4-card guided setup) |
| :---: | :---: |
| ![CarbonDock Start Lobby with mode cards, recent projects, and bundled 4ASD guided example](docs/images/start_lobby.png) | ![CarbonDock Basic Autopilot setup screen with 4ASD](docs/images/basic_autopilot.png) |
| **Pocket & Search Box (3D + residue-only 2D)** | **ADMET, BOILED-Egg & Bioavailability Radar** |
| ![CarbonDock Step 6 Pocket 3D and 2D view with 4ASD BAX](docs/images/pocket_3d_2d.png) | ![CarbonDock ADMET panel with tables on top, BOILED-Egg, and Oral Bioavailability Radar below](docs/images/admet_developability.png) |
| **SAR & MedChem (3 sub-tabs, Dark theme)** | **Step 8 Docking & Poses (3Dmol + Atom-Linked 2D)** |
| ![CarbonDock reorganized SAR and MedChem dark theme](docs/images/sar_medchem_dark.png) | ![CarbonDock Advanced Workbench Docking & Poses with 3Dmol and atom-linked 2D interaction map](docs/images/workbench_results_3d_2d.png) |

---

## What It Does Differently

Most quick docking wrappers convert ligands to PDBQT, run Vina, and dump a table of scores — quietly losing bond orders, mixing docking energies with experimental potency, and leaving you guessing what parameters actually ran.

CarbonDock tries to fix those specific headaches:

- **Bond orders stay intact:** Docked PDBQT coordinates are mapped back onto your prepared SDF template before RDKit, PLIP, ProLIF, PoseBusters, or RMSD ever touch them (and `CONECT` records are written to output PDBs).
- **Two interfaces, one pipeline:** Use **Basic Autopilot** (`Quick Screen`, `Balanced`, or Redock-Gate-locked `Protocol-Validated`) for routine runs, or switch mid-project to the **8-step Advanced Workbench** for full control over chains, metals, waters, pockets, and engine settings. `carbondock-cli` runs the exact same pipeline headless.
- **Explicit pose QA, not blind rankings:** Every pose goes through a **5-layer Pose Audit** (connectivity match, box fit & receptor clashes, optional `PoseBusters`, heavy-atom-tethered `MMFF94s` strain, and co-crystal redocking RMSD / contact recovery). Full thresholds and literature references live in **[docs/METHODOLOGY_AND_RULES.md](docs/METHODOLOGY_AND_RULES.md)**.
- **Honest labels for computed metrics:** Docking scores are never silently converted into experimental potency. Columns derived from docking scores carry a `c` prefix (`cLE`, `cLLE`, `cBEI`, `cSEI`, `Score Ki*`), kept separate from imported experimental `IC50`/`Ki`/`Kd` (`eLE`, `eLLE`). Cross-engine `RMSD ≤ 2.0 Å` is labeled **High Pose Agreement**, not "High Confidence."
- **Unchanged ligands are skipped on re-runs:** Completed results are cached inside the `.cdock` file keyed by receptor, ligand, box, engine, and parameters, so tweaking analysis or adding new analogs doesn't force re-docking everything.
- **Optional plugins stay isolated:** Heavy ML/GPU/QM tools (`ADMET-AI`, `ProLIF`, `PoseBusters`, `P2Rank`, `PDBFixer`, `Smina`, `GNINA`, `PyMOL`) live outside the core dependency set.

See **[docs/METHODOLOGY_AND_RULES.md](docs/METHODOLOGY_AND_RULES.md)** for the plain-English glossary (`cLE`, `cLLE`, `cBEI`, `cSEI`, `ECR`, `QED`, `PAINS`), exact Autopilot preset values, validation rules, and citations.

---

## Quick Example (`4ASD` VEGFR-2 Kinase)

Run the bundled VEGFR-2 kinase example (`PDB: 4ASD`, DFG-out conformation) with its co-crystal inhibitor **sorafenib (`BAX`)** and five other clinically approved VEGFR-2 inhibitors (AutoDock Vina, `exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, PLIP + Pose Audit):

```bash
carbondock-cli run docs/examples/4asd_vegfr2_example/workflow.json
```

Real output from that run (`186 s` on CPU; full table, PLIP residues, and compchem discussion in **[docs/examples/4asd_vegfr2_example/README.md](docs/examples/4asd_vegfr2_example/README.md)**):

| Ligand | Vina (`kcal/mol`) | `Ref RMSD` (`Å`) | `cLE` | `cLLE` | `QED` | H-Bonds | Total PLIP | `MMFF94s` Strain | Pose Audit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `sorafenib_BAX` *(co-crystal)* | -10.99 | **0.51** | 0.343 | 2.506 | 0.461 | 4 | 14 | 11.2 kcal/mol | Review Required |
| `cabozantinib` | -10.24 | — | 0.277 | 1.969 | 0.308 | 5 | 15 | 20.2 kcal/mol | Review Required |
| `axitinib` | -9.67 | — | 0.345 | 2.450 | 0.524 | 3 | 9 | 8.3 kcal/mol | Evidence Consistent |
| `pazopanib` | -9.50 | — | 0.306 | 3.825 | 0.492 | 5 | 11 | 11.1 kcal/mol | Review Required |
| `lenvatinib` | -9.14 | — | 0.305 | 2.630 | 0.549 | 1 | 13 | 14.1 kcal/mol | Review Required |
| `sunitinib` | -8.41 | — | 0.290 | 4.202 | 0.491 | 2 | 9 | 30.6 kcal/mol | Review Required |

**Takeaway:** `sorafenib_BAX` passes the **Redock Gate at `0.51 Å` RMSD** and recovers the hallmark VEGFR-2 DFG-out contacts (`CYS919` hinge, bidentate `GLU885` urea, `ASP1046` DFG-out, and `ILE1044` halogen bond). Type II DFG-out binders (`sorafenib`, `cabozantinib`) rank #1–#2, while Type I DFG-in **sunitinib** ranks last (`-8.41 kcal/mol`, `30.6 kcal/mol` strain) in the DFG-out crystal structure — a clear illustration of why receptor conformation and pose checks matter.

---

## Installation

### Option A — From Source (Recommended if you want full transparency)

**Conda / Micromamba:**
```bash
git clone https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock
micromamba env create -f environment.yml              # Windows, Linux, macOS
# Linux / macOS with bundled Vina, AutoDock4, AutoGrid4, and fpocket:
micromamba env create -f environment-linux-macos.yml
micromamba activate carbondock
carbondock
```

**Virtual environment (`pip`):**
```bash
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[all,dev]"
carbondock
```

### Option B — Native Installers (`.exe` / `.pkg` / `.sh`)

Pre-built installers are published on **[GitHub Releases](https://github.com/IbraHepishy/CarbonDock/releases)** and compiled directly on GitHub Actions from [`.github/workflows/release-installers.yml`](.github/workflows/release-installers.yml).

- **Don't trust pre-built binaries?** Build the exact same installer yourself in 3 commands or verify `SHA256SUMS.txt` and SLSA build provenance (`gh attestation verify`): **[docs/BUILD_INSTALLER.md](docs/BUILD_INSTALLER.md)**.
- **Optional plugins & engines:** `smina`, `gnina` (with a 1-click private `CarbonDock-GNINA` WSL2 runtime on Windows), `p2rank`, `pdbfixer`, `posebusters`, `spyrmsd`, `prolif`, and `admet-ai` can be installed anytime via the GUI **Environment** manager or `carbondock-cli install-tool <name>`.

---

## Scope & Limitations

- **Rigid-receptor docking by default:** Induced fit, cryptic pocket opening, and large loop rearrangements are not modeled.
- **Waters & metals:** Crystallographic waters are stripped unless you explicitly retain pocket waters; `AutoDock4Zn` helps with zinc sites, but covalent docking and QM-level metal coordination are out of scope.
- **Empirical scoring noise:** Docking energies carry ~2–3 kcal/mol error and rarely rank unrelated scaffolds accurately — combine them with redocking checks, interaction filters, and experimental assays.
- **ML plugin domains:** Optional predictors (`ADMET-AI`, `P2Rank`, `GNINA`) are only as reliable as their training domains; check the applicability-domain flags before acting on unusual chemotypes.
- **No AI co-folding yet:** Protein–ligand co-folding (e.g., `Boltz-2` as an isolated plugin) is on the roadmap rather than shipped today.

---

## Documentation

| Guide | What's inside |
| :--- | :--- |
| **[Methodology & Validation Rules](docs/METHODOLOGY_AND_RULES.md)** | Exact Autopilot preset parameters, 5-layer Pose Audit thresholds, plain-English formulas for `cLE`/`cLLE`/`cBEI`/`cSEI`/`ECR`, citations, and limitations. |
| **[Build & Verify Installers](docs/BUILD_INSTALLER.md)** | Build `.exe`/`.pkg`/`.sh` from source in 3 commands, plus `SHA256SUMS.txt` and `gh attestation verify` instructions. |
| **[Tutorials](docs/tutorials/README.md)** | Step-by-step walkthroughs using the bundled sample datasets (`4UWH`, `hFTase`, off-target selectivity, consensus, score-only). |
| **[Desktop GUI Guide](docs/GUI_GUIDE.md)** | Reference for the Start Lobby, Basic Autopilot, 8-step Workbench, 3D+2D inspector, Activity Log, Environment, and Settings. |
| **[CLI Guide (`carbondock-cli`)](docs/CLI_GUIDE.md)** | All 16 subcommands, `workflow.json` schema, HPC batch execution, and reproducibility bundles. |
| **[Example Run (`4ASD` VEGFR-2)](docs/examples/4asd_vegfr2_example/README.md)** | Worked offline example with `4asd.pdb`, 6 VEGFR-2 inhibitors, real output numbers (`0.51 Å` redock), and exported 2D SVG. |
| **[Changelog](CHANGELOG.md)** | Release-by-release history (`v1.0.0`–`v1.4.0`). |

---

## Citing Scientific Tools & License

CarbonDock exports a run-specific `citations.txt` and BibTeX file citing only the scientific software used in that run (AutoDock Vina, AutoDock4/4Zn, Smina, GNINA, RDKit, Open Babel, Meeko, Gemmi, PDB2PQR, PDBFixer, Dimorphite-DL, `pyKVFinder`, `fpocket`, `P2Rank`, `PoseBusters`, `spyrmsd`, PLIP, ProLIF, AlphaFold DB, `3Dmol.js`).

- **License:** GNU GPLv3 ([LICENSE.txt](LICENSE.txt)). Third-party tools keep their upstream licenses ([docs/LICENCES/README.txt](docs/LICENCES/README.txt)).
- **Author:** Ibrahim Hepishy &mdash; [github.com/IbraHepishy/CarbonDock](https://github.com/IbraHepishy/CarbonDock)
