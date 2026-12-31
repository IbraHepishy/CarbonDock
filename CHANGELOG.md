# Changelog

All notable changes to **CarbonDock** are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [v1.4.0] — 2026-12-31

### Added
- **Parallel AutoDock4 / AutoDock4Zn LGA Execution (`ad4.cpu`) & 15-Complex Benchmark:** Splits independent `ga_run` trajectories across CPU cores sharing one AutoGrid4 map set (`2.6×` faster AD4 mean `645.0 s → 246.5 s`, `2.7×` faster AD4Zn `551.8 s → 202.1 s`). Shipped curated 15-complex Astex Diverse / PoseBusters benchmark results in [`benchmarks/results/astex_posebusters_v1.4/`](benchmarks/results/astex_posebusters_v1.4/benchmark_summary.md) (`93.3%` Tier-Higher Top-1, `100%` live PoseBusters across all `90/90` rows, `0.78 Å` median RMSD, `3.2 kcal/mol` median strain, `92.4%` High Pose Agreement precision).
- **Opt-In Precision Controls (`Tier-Higher`):** Added `batch.refine_poses` (in-pocket MMFF94s `ε=4r` relaxation with receptor steric clash guard preserving native docking scores), `batch.adaptive_exhaustiveness`, and `consensus.cnn_rescore_pooled` (cross-engine GNINA CNN + strain-gated rerank) wired across Step 2, Settings, `Protocol-Validated` Autopilot preset, CLI, and auto-generated Methods.
- **Transparent PDB2PQR / PROPKA Titration Panel & Selective PDBFixer Dialog:** Added resizable Step 5 titration table (`pKa`, `model-pKa`, `ΔpKa`, folded `pI`, `HID`/`HIE`/`HIP`, `ASH`/`GLH`/`CYM`/`LYN`/`TYM`, borderline residues, CSV export, warning-count tooltip, and warning-summarized **View Full Log…**). Replaced one-shot repair prompt with checkbox `ReceptorRepairDialog` (heavy atoms, non-standard residues, altlocs, optional unminimized loop building unchecked by default) and acknowledged health-banner clearing.
- **Activity Log & SAR Usability:** Added **`Reset Filters`** and **`Full Page`** toggle to `ActivityLogBar`, inline/button **Ligand Renaming** in Step 4 synced immediately to PLIP/ProLIF reports, ranking table, ADMET, and SAR charts, plus color-coded SVG 1.2 Tiny legends, favorable-zone shading, and **Good vs. Caution** guidance on all 4 SAR charts.
- **Comprehensive `ADMET & Developability` Tab & Reorganized `SAR & MedChem`:** Isolated ADMET into its own Step 8 tab directly after `Docking & Poses` with tables placed spaciously on top (**all 12 ADMET endpoints** with category filter, editable thresholds/notes, CSV/XLSX export + **Physicochemical & Drug-Likeness Rules** covering Lipinski, Veber, Ghose, Egan, Pfizer 3/75, GSK 4/400, Abbott F, ESOL), campaign KPI pills (`Profiled`, `BBB+`, `HIA+`, `High-Risk`, `OOD`), and a Daina & Zoete (2016) **BOILED-Egg** permeability map + 6-axis **Oral Bioavailability Radar** below. Reorganized `SAR & MedChem` into 3 full-height sub-tabs (`Charts & Distributions`, `Interaction Fingerprint (IFP)`, `MedChem Analytics`).
- **Unified Zoomable & Saveable Image Viewer Across All Charts & 2D Diagrams:** Added shared `ImageViewerDialog` and clickable `SvgChartCard` (`src/carbondock/gui/viewers/image_viewer_dialog.py`) wired across BOILED-Egg, Oral Bioavailability Radar, all 4 SAR charts, 2D Interactions, 2D Pocket, 2D Ligand Preview, and Basic Autopilot's 2D thumbnail with vector SVG zoom (`+`/`−`/wheel/`Fit`/`100%`), drag-to-pan, clipboard copy, system viewer launch, and high-res PNG/SVG export. Fixed SVG 1.2 Tiny nested `<svg>` tags in 2D interaction and pocket exports using `<g transform="translate(...)">`.
- **Bundled `4ASD` Guided Example in Installed Packages:** Shipped the compact `4ASD` VEGFR-2 kinase receptor, `vegfr2_inhibitors.smi` (6 inhibitors), `workflow.json`, and `README.md` inside `src/carbondock/data/examples/4asd_vegfr2/` so `Launch Walkthrough` works offline in `pip`/wheel/installer builds, with graceful fallback to the GitHub tutorials URL.
- **Full `PARAMETER_REGISTRY` ↔ `config.py` Parity:** Expanded `src/carbondock/core/params.py` with `CONFIG_FIELD_TO_PARAM_KEY` covering all 75 scientific and workflow fields across the 15 non-UI dataclasses in `CarbonDockConfig` (79 total registered parameters), verified by automated parity tests.
- **4-Tab Setup Guide, ProLIF/ADMET Settings & Adaptive Table Columns:** Upgraded the first-start Setup Guide into 4 tabs (`Core Required`, `Recommended Engines & Validation`, `Optional Extras`, `All Tools`), added **Interactions** (`ProLIFConfig`) and **ADMET** (`ADMETConfig`: backend, cache, timeout, risk cutoffs) settings synced across Global Settings and Step 8, restored Step 8's `Poses | Interactions & 6-Dim Evidence` lower split, and introduced adaptive content-fit + equal-expansion column sizing across all 18 GUI tables (`gui/shell/table_utils.py`).
- **Labeled Dual-Interface Workflow GIFs & Start Lobby Showcase:** Added `docs/images/start_lobby.png`, `docs/images/workflow_basic_autopilot.gif` (4 labeled frames), and `docs/images/workflow_advanced_workbench.gif` (9 labeled frames) directly to `README.md`.
- **Worked `4ASD` VEGFR-2 Example & Live Screenshots:** Updated [`docs/examples/4asd_vegfr2_example/`](docs/examples/4asd_vegfr2_example/README.md) (`4asd.pdb`, 6 approved VEGFR-2 inhibitors, `v1.4.0` optimized `workflow.json`, refreshed `summary.csv`, and `interaction_2d.svg`: Sorafenib `BAX` redocking at `0.72 Å` RMSD, `5.92 kcal/mol` strain, 6/6 live PoseBusters pass) alongside real GUI screenshots under `docs/images/`.
- **Methodology, Rules & Installer Trust Docs:** Added [`docs/METHODOLOGY_AND_RULES.md`](docs/METHODOLOGY_AND_RULES.md) (exact Autopilot presets, 5-layer Pose Audit thresholds, plain-English formulas for `cLE`/`cLLE`/`cBEI`/`cSEI`/`ECR`/`QED`/`PAINS`/`Brenk`, citations, and limitations) and [`docs/BUILD_INSTALLER.md`](docs/BUILD_INSTALLER.md).
- **Release Provenance:** Added `SHA256SUMS.txt` generation and `actions/attest-build-provenance@v2` to `.github/workflows/release-installers.yml`.
- **Autopilot Pocket Step, Updater & UX Upgrades:** Added Basic mini-step 3 Binding Pocket selector, Basic `2D View` button, HiDPI/draggable 2D pocket diagrams, vector RDKit 2D SVG exports, GitHub update checker, first-start library check dialog, `.cdock` file association, Windows Start Menu/desktop shortcuts and icons, and relative Basic ↔ Advanced mode switching.
- **Slimmer Packaging & Windows WSL2 GNINA Bridge:** Tier 2 slim `construct.yaml` (`micromamba` + `prune_prefix.py` + PyPI `PySide6-WebEngine`), isolated `conda-forge` `smina_env`/`pymol_env`, CI native `AutoDock4`/`AutoGrid4` builds, and 1-click private `CarbonDock-GNINA` WSL2 runtime (`wsl://` bridge).
- **Metric & Preset Tooltips:** Added plain-English hover tooltips with formulas and citations on Autopilot preset cards and Step 8 ranking table headers.

### Changed
- **GUI Modularization:** Reorganized `src/carbondock/gui/` into 7 domain subpackages (`theme/`, `controllers/`, `shell/`, `steps/`, `results/`, `viewers/`, `dialogs/`), migrated RDKit fingerprints to cached `MorganGenerator`, and switched CI test jobs to `mamba-org/setup-micromamba@v2`.

### Fixed
- **Chemistry, Protonation & AutoDock4 Hardening:** Added canonical AutoDock 4.2.6 `write_dpf()` LGA block (`set_ga`, `set_psw1`, `unbound_model bound`), physiological `Dimorphite-DL` protomer selection, multi-conformer `ETKDGv3` (`10` confs) + MMFF94s (`ε=4r`) embedding, heavy-atom-locked hydrogen-only relaxation (`0.0000 Å` heavy-atom drift → `100%` PoseBusters pass), solvent-screened MMFF94s (`ε=4r`) strain audit, PDB2PQR AMBER partial-charge transfer on Open Babel `-xr` fallback, `gemmi` mmCIF chain-name shortening, Feinstein–Brylinski `[22, 30] Å` co-crystal box floor, and `PDBFixer` `missingResidues` clearing to prevent silent clashing loop grafting and repeated `_repaired` filename stacking.
- **Embedded 3Dmol.js & Chromium WebGL Resilience:** Fixed `0×0` hidden startup initialization bug where `3Dmol.js` v3.0.0 skipped `initGL()` and permanently latched the Canvas 2D fallback; bypassed `OffscreenCanvas` WebGL2 crashes in Chrome-based browsers with relaxed `getContext` fallback and non-overlapping 3D interaction labels.
- **Basic Autopilot Overflow & Preset Chip:** Fixed `cocrystal_combo` horizontal overflow when PDB ligands have long IUPAC CCD names (preventing the right Run Summary card from clipping) and corrected the `Quick Screen` chip label from `Exh 8` to `Exh 4`.
- **ProLIF, IFP Matrix & Citations:** Fixed ProLIF explicit hydrogen valence crash, ensured Residue IFP covers the entire docked series, fixed live citations preview, and added lazy tool probing on startup.

---

## [v1.3.0] — 2026-12-27

### Added
- **Design System Foundation:** Pine-Emerald Light (`#167E73`) & Dark (`#26B8A8`) design tokens, bundled **IBM Plex Sans & Mono** TTF fonts, dynamic `ThemedIconEngine`, `SelectionStore` signal bus, and structured terminal diagnostics (`CARBONDOCK_LOG_LEVEL`).
- **Refined Start Lobby & Shell:** Compact `42px` `TopHeaderBar` with expandable `Tools (ready/total)` popover and rounded `Basic | Advanced` switch, `ChemistryBackdropWidget`, aligned equal-height `Open/Create` and searchable **Recent Projects** cards, dismissible `4UWH` guided example strip, and bounded per-app filterable dark console `ActivityLogBar`.
- **Responsive `46px` Icon `StepperRail`:** Domain SVG icons per stage with completion/warning/error badges and automatic compact labels below `1360px` to eliminate overflow at `1280×720`.
- **Redistributable 3D+2D Inspector:** Non-collapsed default `3Dmol.js` viewport, independent 3D/2D close & restore strip, and 4 persisted dock modes (`Right`, `Left`, `Bottom`, `Float`).
- **Organic 2D Diagrams & Pocket Fixes:** Floating transparent RDKit Kekulé centers, LigPlot-style hydrophobic eyelash arcs, residue-only `PocketDiagram2DWidget`, auto-extracted co-crystal ligand display in `3Dmol.js`, and temporary loopback `127.0.0.1` server for **Open 3D in Browser**.
- **Redesigned Step 8 & Loading Overlay:** Sub-page tabs (`Docking & Poses`, `SAR & MedChem`, `Exports & Reproducibility`), pose selector chip bar, `MolecularSpinnerWidget` + `LoadingOverlayWidget` with **Stop Animation** control, lazy `_dirty_steps` hydration, and off-thread consensus RMSD pre-warming.
- **Quality Tooling:** Zero inline `.setStyleSheet()` across GUI modules outside `theme.py`, full `objectName` coverage, 16 domain test modules (`162` tests) with `pytest-qt`, `ruff`, `pyright`, and on-demand `pytest-cov`.

### Changed
- **Modular `MainWindow` Split:** Extracted `ProjectController`, `ExecutionController`, `InspectorController`, and `VisualizationController` from `MainWindow`.
- **README Redesign & Release Hardening:** Added hero header and stack badges to `README.md` and hardened macOS `release-installers.yml` publishing.

### Fixed
- **Chemistry, Protonation & AutoDock4 Hardening:** Added canonical AutoDock 4.2.6 `write_dpf()` LGA block (`set_ga`, `set_psw1`, `unbound_model bound`), physiological `Dimorphite-DL` protomer selection, multi-conformer `ETKDGv3` (`10` confs) + MMFF94s (`ε=4r`) embedding, heavy-atom-locked hydrogen-only relaxation (`0.0000 Å` heavy-atom drift → `100%` PoseBusters pass), solvent-screened MMFF94s (`ε=4r`) strain audit, PDB2PQR AMBER partial-charge transfer on Open Babel `-xr` fallback, `gemmi` mmCIF chain-name shortening, Feinstein–Brylinski `[22, 30] Å` co-crystal box floor, and `PDBFixer` `missingResidues` clearing to prevent silent clashing loop grafting and repeated `_repaired` filename stacking.
- Resolved `QStackedWidget` min-width overflow at `1280×720`, Windows `StepperRail` compact mode test, and Pyright RDKit/`xlsxwriter`/Biopython typing issues.

---

## [v1.2.0] — 2026-12-26

### Added
- **Start Lobby & Basic (Autopilot) Dual-UI:** Startup landing page with `Basic | Advanced` mode toggle, 3-screen Autopilot flow (`Setup & Preset` → `Live Run` → `Results & Evidence`), persistent header mode switch, and shared `ResultsTab`.
- **Co-Crystal Default Pocket & CCD Lookup:** Defaults binding pocket to the co-crystallized ligand with local `HETNAM`/`HETSYN` and async RCSB CCD chemical name lookup, falling back to Auto-Pocket on apo targets.
- **Declarative `PARAMETER_REGISTRY` & Autopilot Engine:** Single source of truth driving Basic presets (`quick_screen`, `balanced`, Redock-Gate-locked `protocol_validated`), Advanced Workbench, and provenance logs.
- **Bundled `3Dmol.js` v3.0.0 Viewer:** Local `baseUrl` loading with ABI-safe WebEngine probe and browser fallback; `qt6-webengine` included in Conda/constructor specs.
- **6-Dimension Evidence Profile & Optional `ProLIF` Backend:** Integrated multi-dimensional compound evidence panel and optional `ProLIF` interaction profiling.

### Changed
- **Unified Headless Pipeline:** Consolidated Basic Autopilot, Advanced Steps 5 & 7, `carbondock-cli run`, and `benchmarks/run_redock_benchmark.py` onto `core/pipeline.py` (with SHA-256 caching and Pose Audit on by default).
- **Modular Splits:** Extracted `about_dialog.py`, `environment_dialog.py`, `ligand_ingest.py`, `pocket_backends.py`, and `structure_io.py` with backward-compatible re-exports (`144` tests).

### Fixed
- **Chemistry, Protonation & AutoDock4 Hardening:** Added canonical AutoDock 4.2.6 `write_dpf()` LGA block (`set_ga`, `set_psw1`, `unbound_model bound`), physiological `Dimorphite-DL` protomer selection, multi-conformer `ETKDGv3` (`10` confs) + MMFF94s (`ε=4r`) embedding, heavy-atom-locked hydrogen-only relaxation (`0.0000 Å` heavy-atom drift → `100%` PoseBusters pass), solvent-screened MMFF94s (`ε=4r`) strain audit, PDB2PQR AMBER partial-charge transfer on Open Babel `-xr` fallback, `gemmi` mmCIF chain-name shortening, Feinstein–Brylinski `[22, 30] Å` co-crystal box floor, and `PDBFixer` `missingResidues` clearing to prevent silent clashing loop grafting and repeated `_repaired` filename stacking.
- Hardened worker thread snapshotting, POSIX process-group cancellation with AD4 cancel checks, `StructureInfo.from_cache()` LRU caching, 5 SQLite `.cdock` indexes, and `filters.py` debug logging.
- Fixed macOS/Windows CI flakiness by parsing prepared PDB residues via `StructureInfo` instead of raw substring checks.

---

## [v1.1.0] — 2026-12-25

### Added
- **Bond-Order-Preserving Pose Reconstruction:** Maps docked PDBQT coordinates back onto authoritative prepared SDF templates and writes `CONECT`-annotated `.pdb` files for downstream RDKit, PLIP, ProLIF, and RMSD analysis.
- **Transactional `.cdock` SQLite Store & 8-Level Identity:** Persists `compound_id` → `original_smiles` → `standardized_smiles` → `inchikey` → `state_id` → `conformer_id` → `atom_map_id` → `pose_id`, pose audits, and provenance events.
- **Content-Addressed SHA-256 Docking Cache:** Reuses unchanged docking results safely from `.cdock` when receptor, ligand, box, engine, and parameters match.
- **5-Layer Pose Audit & Redock Gate (`≤ 2.0 Å`):** Chemical identity (bond orders + InChIKey), structural compatibility (box containment & clashes), optional `PoseBusters`, heavy-atom-tethered `MMFF94s` strain, and binding-mode evidence.
- **Optional `spyrmsd`, `PDBFixer`, `P2Rank` & `Dimorphite-DL`:** Symmetry-corrected RMSD, opt-in `_repaired.pdb` receptor repair, standalone ML pocket plugin, and default pH 7.4 protonation.
- **Gemmi mmCIF, AlphaFold DB v6 & Pocket-Proximity Health:** Local `.cif`/`.mmcif` loading, AlphaFold fetching with pLDDT warnings, and binding-site-distance health classification (`≤ 8 Å` repair recommended vs. `> 15 Å` safe to ignore).
- **Consensus Pocket Detection & 3-Tab Environment Manager:** `pyKVFinder` + `fpocket` consensus mode, resumable tool downloads, and `Install Now...` popups.
- **4-Sheet `.xlsx` Export & `.carbondock.zip` Repro Bundles:** Formatted Excel workbook (optional CSV), SHA-256-verifiable reproducibility bundles, auto-generated Methods text, BibTeX citations, `benchmarks/run_redock_benchmark.py`, `docs/GUI_GUIDE.md`, and `docs/CLI_GUIDE.md`.

### Changed
- Relabeled cross-engine `RMSD ≤ 2.0 Å` honestly as **High Pose Agreement** (not experimental confidence) and separated computational score gaps from experimental $\Delta\Delta G$.
- Added bounded multi-ligand parallel execution for AutoDock4 after shared AutoGrid4 map generation.

### Fixed
- **Chemistry, Protonation & AutoDock4 Hardening:** Added canonical AutoDock 4.2.6 `write_dpf()` LGA block (`set_ga`, `set_psw1`, `unbound_model bound`), physiological `Dimorphite-DL` protomer selection, multi-conformer `ETKDGv3` (`10` confs) + MMFF94s (`ε=4r`) embedding, heavy-atom-locked hydrogen-only relaxation (`0.0000 Å` heavy-atom drift → `100%` PoseBusters pass), solvent-screened MMFF94s (`ε=4r`) strain audit, PDB2PQR AMBER partial-charge transfer on Open Babel `-xr` fallback, `gemmi` mmCIF chain-name shortening, Feinstein–Brylinski `[22, 30] Å` co-crystal box floor, and `PDBFixer` `missingResidues` clearing to prevent silent clashing loop grafting and repeated `_repaired` filename stacking.
- Windows `Library\bin\obabel.exe` lookup priority, POSIX path normalization, deterministic SQLite connection closing, Windows `WinError 32` detached PyMOL lock, macOS `pyKVFinder` subprocess isolation, RDKit `rdEnumerateStereoisomers` deprecation, and `dimorphite-dl` offline constructor wheel bundling.

---

## [v1.0.0] — 2026-12-25

### Added
- **Initial Public Release:** 8-step guided PySide6 desktop GUI (Light/Dark themes) and headless `carbondock-cli` with parity workflows.
- **Multi-Engine Consensus Docking:** AutoDock Vina, AutoDock4, AutoDock4Zn, Smina, and GNINA with **ECR**, **Mean Rank**, and **Z-Score** consensus ranking.
- **Receptor & Ligand Curation:** Chain/cofactor/metal/water curation, embedded **Paste SMILES** drawer, MedChem descriptors (`QED`, `Fsp³`, `PAINS`, `Brenk`, Tanimoto), and Kekulé 2D previews.
- **Analysis & Reporting:** In-process **PLIP** interaction profiling, SVG IFP heatmaps, SAR SVG charts, offline HTML reports, PyMOL visualization bridge, and Conda `constructor` native installers.

---

[v1.4.0]: https://github.com/IbraHepishy/CarbonDock/compare/v1.3.0...v1.4.0
[v1.3.0]: https://github.com/IbraHepishy/CarbonDock/compare/v1.2.0...v1.3.0
[v1.2.0]: https://github.com/IbraHepishy/CarbonDock/compare/v1.1.0...v1.2.0
[v1.1.0]: https://github.com/IbraHepishy/CarbonDock/compare/v1.0.0...v1.1.0
[v1.0.0]: https://github.com/IbraHepishy/CarbonDock/releases/tag/v1.0.0
