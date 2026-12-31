# CarbonDock User Manual

**CarbonDock (`v1.4.0`)** is a cross-platform (**Windows, Linux, and macOS**) Python 3.10+ / PySide6 local-first Medicinal Chemistry Docking & Analysis Workbench distributed under the GNU GPLv3 ([LICENSE.txt](https://github.com/IbraHepishy/CarbonDock/blob/main/LICENSE.txt)).

---

## Guides & Tutorials
- **[Desktop GUI User Guide](GUI_GUIDE.md)** — Complete walkthrough of the Start Lobby, Basic Autopilot (3 screens), Advanced Workbench (8 steps), persistent 3D+2D inspector, Activity Log, Environment/Plugins, Pose Audit, exports, and troubleshooting.
- **[CLI User Guide (`carbondock-cli`)](CLI_GUIDE.md)** — End-to-end recipes, all 19 subcommands, `workflow.json` schemas, reproducibility bundles, HPC execution, benchmarks, testing, and installer builds.
- **[Methodology & Validation Rules](METHODOLOGY_AND_RULES.md)** — Exact Autopilot presets, 5-layer Pose Audit thresholds, plain-English formulas, citations, and limitations.
- **[Build & Verify Installers](BUILD_INSTALLER.md)** — Build `.exe`/`.pkg`/`.sh` from source and verify checksums and build provenance.
- **[Tutorials (1–4)](tutorials/README.md)** — Hands-on walkthroughs and deduplicated sample datasets.
- **[Worked `4ASD` VEGFR-2 Example](examples/4asd_vegfr2_example/README.md)** — Offline VEGFR-2 run with `v1.4.0` optimized parameters (`0.72 Å` redock RMSD, 6/6 PoseBusters pass), `summary.csv`, and exported 2D SVG.
- **[15-Complex Astex/PoseBusters Benchmark](https://github.com/IbraHepishy/CarbonDock/blob/main/benchmarks/results/astex_posebusters_v1.4/benchmark_summary.md)** — Multi-engine redocking, live PoseBusters (`100%`), strain, agreement precision (`92.4%`), and parallel AD4/4Zn timings.
- **[Third-Party Licenses](LICENCES/README.txt)** — Upstream license audit for core and optional dependencies.

---

## 1. Core Docking, Validation & Analysis Capabilities

1. **Start Lobby, Dual UI & Persistent 3D+2D Inspector**: One shared pipeline (`core/pipeline.py`), schema (`project.carbondock.json` v1.1 + `<project>.cdock` SQLite 3), and `PARAMETER_REGISTRY` powering **Basic Autopilot** (3 screens with toggleable 3D view), **Advanced Workbench** (8-stage horizontal icon `StepperRail`, closable/resizable/redistributable `RightMolecularInspector` in `Right`/`Left`/`Bottom`/`Float`), and per-app filterable dark console Activity Log drawer.
2. **Multi-Engine & Consensus Docking**: Run 1 engine or 2+ selected engines (**AutoDock Vina 1.2.x**, **AutoDock4 / AutoDock4Zn**, **Smina**, **GNINA (CNN)**) with selectable CNN models (`default`, `fast`, `crossdock_default2018`, `dense`), `--no_gpu`, reproducible `seed = 42`, optimal defaults (`exhaustiveness = 8`, `num_poses = 9`), live ligand×engine progress matrix, **SHA-256 docking cache**, ECR/Mean-Rank/Z-Score live consensus re-ranking, cross-engine **Pose Agreement RMSD** (`High Pose Agreement` at `≤ 2.0 Å`), LE/LLE/BEI/SEI indices, and PyMOL consensus pose overlay.
3. **Trustworthy Chemistry, 8-Level Identity & 5-Layer Pose Audit**: Bond-order-preserving pose reconstruction across the PDBQT boundary (`.sdf` + `CONECT` `.pdb`), 8-level molecular identity lineage stored in `.cdock`, **5-Layer Pose Audit** (Chemical Identity, Structural Compatibility, optional `PoseBusters`, heavy-atom-tethered `MMFF94s` strain, Binding-Mode Evidence & Redock Gate `≤ 2.0 Å`), and verifiable **`.carbondock.zip` reproducibility bundles**.
4. **Focused-Target Receptor Curation & Pocket-Proximity Health**: Load local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` via **`Gemmi`**, or fetch by 4-character **RCSB PDB ID** / **UniProt ID (AlphaFold DB v6 with pLDDT warnings)**. Filter chains, curate cofactors/metals (editable charges)/waters, classify missing atoms/chain breaks by distance to the binding site (`≤ 8 Å` repair recommended vs. `> 15 Å` safe to ignore), and run opt-in **PDBFixer** repair.
5. **Paste SMILES, MedChem Descriptors & `Dimorphite-DL`**: Multi-format ingestion + embedded **Paste SMILES** drawer (live RDKit validation, canonical deduplication, optional stereoisomer enumeration), protein-as-ligand rejection guardrail, `Dimorphite-DL` pH protonation (`auto` default), `QED`/`Fsp³`/`PAINS`/`Brenk`/chiral warnings/Tanimoto similarity, and Kekulé 2D structure previews.
6. **Consensus Pocket Detection, Standalone P2Rank & Co-Crystal Redocking**: **`auto`** runs **Consensus (`pyKVFinder` + `fpocket`)** when both are installed (falling back to single or built-in detector). Standalone **`P2Rank`** ML pocket predictor plugin (Java 11+) is installable from **Environment → Plugins**.
7. **Native In-Process PLIP, 4-Page Results & Organized Exports**: Single-pose and **Batch PLIP (Top N Poses)** with organic 2D interaction diagrams, dedicated **ADMET & Developability** panel (`admet-ai` or RDKit empirical fallback with editable notes/thresholds & export), decluttered **SAR & MedChem** charts + full-width IFP matrix, **4-sheet formatted `.xlsx` workbook** (`Docking Results`, `Ligand Properties`, `Interaction Fingerprint`, `Detailed Interactions`), interactive **HTML report**, **SVG IFP heatmap**, paper-only `citations.txt`, and optional **`.csv`** tables.
8. **Cross-Platform Installer, Environment Tabs & CLI**: 3-tab **Environment Manager** (`Conda / Binaries`, `Python (pip)`, `Plugins`) with 1-click installer & `"Install Now..."` popups, 7-category **Global Default Settings**, 19 `carbondock-cli` subcommands, native Conda `constructor` installers (`.exe`/`.pkg`/`.sh`), and cross-platform GitHub Actions CI.

---

## 2. Understanding Affinity, CNN Scores, Pose Agreement, and Redocking RMSD

- **Reproducibility (`seed`)**: Default fixed `seed = 42` and `exhaustiveness = 8` (`num_poses = 9`) keep runs fast and reproducible; raise `exhaustiveness` (e.g., `16–32`) for production screening or set `seed = 0` for unseeded trajectories.
- **Vina vs. GNINA Affinities**:
  - `Affinity (kcal/mol)`: Empirical energy estimate (more negative = stronger). Do not convert docking scores directly into experimental $pK_i$.
  - `CNN Score`: GNINA's 0–1 neural probability that a pose is within 2 Å of a native crystal pose. Ranked highest first for GNINA poses.
  - `CNN Affinity`: Neural-predicted potency in $pK_d / pK_i$ units (higher = stronger).
- **Pose Agreement vs. Confidence**: Cross-engine heavy-atom `RMSD ≤ 2.0 Å` indicates **High Pose Agreement**, not experimental confidence—two engines can agree on the same incorrect binding mode.
- **Heavy-Atom Redocking RMSD**: Uses optional `spyrmsd` when installed, else RDKit symmetry-corrected `CalcRMS` (with element-grouped fallback). `< 2.0 Å` passes the Redock Gate.
- **GNINA CPU Performance**: Select **CNN Model = `fast`** and enable **Force CPU (`--no_gpu`)** on CPU-only machines.

---

## 3. Managing External Engines & Plugins

CarbonDock searches `CARBONDOCK_BIN_DIR`, bundled `bin/<win|linux|macos>/`, Conda `Library/bin` (prioritized on Windows) / `Scripts`, system `PATH`, `~/.config/carbondock/tools/`, and user overrides in `config.json`.

### Included Tools by Install Route & Platform

| Install Route | Windows | Linux | macOS |
| :--- | :--- | :--- | :--- |
| **Native Installer (`.exe`/`.sh`/`.pkg`)** | Core stack + `vina.exe` 1.2.7 + CI-built `autodock4`/`autogrid4`* | Core stack + `vina` + `fpocket` + CI-built `autodock4`/`autogrid4`* | Core stack + `vina` + `fpocket` + CI-built `autodock4`/`autogrid4`* |
| **`environment-linux-macos.yml`** | — | Core stack + `vina`, `autodock4`, `autogrid4`, `fpocket`, `pymol` | Core stack + `vina`, `autodock4`, `autogrid4`, `fpocket`, `pymol` |
| **`environment.yml`** | Core stack + `pymol` (no docking binaries) | Core stack + `pymol` (no docking binaries) | Core stack + `pymol` (no docking binaries) |
| **`pip install -e ".[all]"`** | Core stack (standalone `vina.exe` needed) | Core stack + Python `vina` (no `autodock4`, `fpocket`, `pymol`) | Core stack + Python `vina` (no `autodock4`, `fpocket`, `pymol`) |

*\*CI-built `autodock4`/`autogrid4` and the `macos-15` installer job use `continue-on-error: true` in `.github/workflows/release-installers.yml`. "Core stack" = Python 3.11, PySide6 (+ WebEngine), RDKit, Gemmi, Open Babel, Meeko, Dimorphite-DL, PDB2PQR, pyKVFinder, and PLIP.*

| Component | Tier | Role | Installation |
| :--- | :---: | :--- | :--- |
| **`vina` / Python `vina`** | Core | AutoDock Vina 1.2.x | Bundled / `conda-forge` (Unix) / 1-click installer |
| **`obabel` / `pdb2pqr`** | Core | Conversion & PROPKA protonation | Bundled in `environment.yml` |
| **`smina`** | Recommended | Smina docking & custom scoring | Isolated `micromamba` `smina_env` / standalone binary |
| **`gnina`** | Recommended | GNINA CNN-scored docking | Native Linux binary / 1-click private `CarbonDock-GNINA` WSL2 runtime (Windows) |
| **`autodock4` / `autogrid4`** | Recommended | AutoDock4 & AutoDock4Zn (parallel LGA) | CI native builds / Bioconda (`autodock` + `autogrid`) / 1-click installer |
| **`fpocket`** | Recommended | Cavity detector (Consensus partner) | `conda-forge` (Unix) / Windows WSL2 bridge / 1-click installer |
| **`pdbfixer`** | Recommended | Selective receptor repair (with OpenMM) | 1-click installer (`conda-forge`: `pdbfixer + openmm`) |
| **`posebusters` / `spyrmsd`** | Recommended | Pose QC & symmetry-corrected RMSD | 1-click installer in **Environment → Plugins** |
| **`p2rank`** | Optional | Standalone ML pocket predictor plugin | 1-click installer in **Environment → Plugins** (Java 11+) |
| **`prolif`** | Optional | Secondary interaction profiler | 1-click installer in **Environment → Plugins** |
| **`admet-ai`** | Optional | Isolated ML ADMET plugin | 1-click isolated venv installer (RDKit fallback built in) |
| **`pymol`** | Optional | External 3D session viewer | Isolated `micromamba` `pymol_env` / system install |
| **`AD4Zn.dat`** | Core | Canonical AutoDock4Zn parameters | Bundled inside `src/carbondock/data/AD4Zn.dat` |

---

## 4. Quick CLI Summary

```bash
carbondock-cli check-env
carbondock-cli inspect docs/tutorials/datasets/4uwh.pdb
carbondock-cli detect-pockets docs/tutorials/datasets/4uwh.pdb --ligand docs/tutorials/datasets/sar405.pdb
carbondock-cli prep-receptor 1M17 --out ./prep --chains A --keep-waters --water-cutoff 4.5 --water-ref A:AQ4:999
carbondock-cli prep-ligands ligands.sdf --out ./prep --ph 7.4
carbondock-cli run workflow.json
carbondock-cli report ./runs/Project/project.carbondock.json --out ./report.html
carbondock-cli bundle ./runs/Project/project.carbondock.json --out ./Project.carbondock.zip
carbondock-cli reproduce ./Project.carbondock.zip --verify-only
```

See **[CLI_GUIDE.md](CLI_GUIDE.md)** for full flags and `workflow.json` schemas, and **[GUI_GUIDE.md](GUI_GUIDE.md)** for complete desktop instructions.
