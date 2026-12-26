# Changelog

All notable changes to **CarbonDock** are documented in this file.

## [v1.3.0] — 2026-12-26

### Added (Pass 3 — Precision Dual-UI Workbench, Organic 2D/3D Inspectors & Animations)
- **Design System Foundation (Pass 3A):** Pine-Emerald Light (`#167E73`) & Dark (`#26B8A8`) design tokens in `gui/theme.py`, bundled **IBM Plex Sans & Mono** TTF fonts, dynamic `ThemedIconEngine` in `gui/icons.py`, `SelectionStore` signal bus in `gui/selection_store.py`, and headless structured terminal diagnostics in `core/logging_setup.py` (`CARBONDOCK_LOG_LEVEL`).
- **Equal-Height Start Lobby & Shell (Pass 3B + Polish):** Compact `42px` `TopHeaderBar` with expandable `Tools (ready/total)` popover & fixed rounded `Basic | Advanced` mode switch (`28px` / `22px`), `ChemistryBackdropWidget` lattice watermark, framed `Basic | Advanced` mode icon badges, aligned equal-height `Open/Create + Capabilities` and searchable **Recent Projects** cards (`CarbonDock_Projects` default Open directory), separate dismissible bottom `4UWH` guided example strip, and bounded per-app filterable dark console `ActivityLogBar` drawer.
- **46px Icon-Enhanced Responsive Stepper Rail:** Domain SVG icons per stage transitioning to green checkmarks / warning / error badges, bottom emerald active indicator bar, chevron dividers, and automatic compact labels below `1360px` to prevent screen overflow across `1280×720` and `1440×900` displays.
- **Enriched Basic Autopilot (`gui/basic_autopilot.py`):** Subtle `ChemistryBackdropWidget`, top 3-stage visual pipeline readiness banner, receptor metadata chips, embedded **live RDKit 2D ligand preview thumbnail** with `MW / logP / QED`, framed SVG preset icons & parameter chips, 3-pill readiness checklist, and a balanced 7:5 **Screen 2** Pairing Running Autopilot Pipeline (stage icons, active highlight, live elapsed timer) with a mirrored read-only **Run Summary** card (without redundant `Run Docking` button).
- **Redistributable Context-Aware 3D+2D Inspector (`gui/right_inspector.py`):** Non-collapsed default `3Dmol.js` viewport (`≥ 210px` top / `≥ 170px` bottom), independent 3D/2D close buttons + auto-hiding restore strip, and 4 dock modes (`Right`, `Left`, `Bottom` horizontal `3D | 2D`, `Float` window) persisted in `config.ui.inspector_dock`.
- **Organic 2D Diagrams & Pocket 3D Co-Crystal Fix:**
  - `InteractionDiagram2DWidget`: Floating transparent RDKit Kekulé ligand (no square frame), LigPlot-style spoked hydrophobic eyelash arcs, smooth quadratic Bezier curves anchored outside full-capsule residue pills (`rx = 15`), and floating distance halos.
  - `PocketDiagram2DWidget`: Real 2D RDKit ligand structure (no ligand-name square; empty dotted ring for apo) surrounded by **residue-only** pocket/box capsule pills (`Chain` + role class — zero distance/interaction clutter) powered by `extract_pocket_residues(..., strict_box=True)`.
  - `viewer_3d.py` & `right_inspector.py`: Auto-extracts active/first co-crystal HETATM ligand when `reference_ligand` is unset, fixes 3Dmol.js pocket selection/zoom via valid `predicate` functions, frames the orange co-crystal inside the cyan search box, and serves standalone **Open 3D in Browser** scenes via a lazy loopback `127.0.0.1` HTTP server (fixes blank tabs in Flatpak/Snap browsers such as Brave).
- **Stitch-Aligned Step 8 Results & Non-Blocking Loading:** Sub-page tabs first (`Docking & Poses`, `SAR & MedChem` with IFP matrix & developability strip, `Exports & Reproducibility` with live Methods + BibTeX), compact consensus bar with `PyMOL` dropdown (`Overlay All Engines` menu action — fixes shifted button) & `Details` drawer toggle, bidirectionally synced **Pose Selector Chip Bar**, lightweight 30 FPS `MolecularSpinnerWidget` + centered `LoadingOverlayWidget` with **Stop Animation** control and header toggle, lazy `_dirty_steps` hydration, off-thread consensus RMSD pre-warming, and async Step 1 Open / Step 6 Detect Pockets.
- **Pass 3E Exit Criteria & QA Suite:** Zero inline `.setStyleSheet()` calls across all `src/carbondock/gui/` modules (outside `theme.py`), full `objectName` coverage, zero visible `"offline"`/`"Pre-MD"`/`"High Confidence"` UI copy, clamped `availableGeometry()` window sizing, 16 expressive domain test modules (`162` tests) with `pytest-qt`, `ruff`, `pyright`, on-demand `pytest-cov`, and hardened release workflow (publishes release cleanly when all OS test jobs pass even if a hosted runner experiences a transient cancellation).

## [v1.2.0] — 2026-12-26

### Added (Phase 2A + Phase 2B)
- **Start Lobby & Basic (Autopilot) Dual-UI (`gui/start_lobby.py`, `gui/basic_autopilot.py`):** Clean startup landing page to pick project folder and `Basic | Advanced` mode (remembered via `UIConfig.ui_mode`), 3-screen Autopilot workflow (`Setup & Preset` → `Live Run` → `Results & Evidence`), persistent header mode switch, and shared single `ResultsTab` instance.
- **Co-Crystal Default Pocket & Chemical Name Lookup (`chemistry/pdb_fetch.py`, `core/autopilot.py`, `gui/steps/step6_pocket.py`):** Defaults binding pocket selection to the co-crystallized ligand (resolving readable names from local PDB `HETNAM`/`HETSYN` and optional background RCSB CCD REST lookup when online), falling back automatically to Auto-Pocket (`pyKVFinder` + `fpocket` consensus / built-in) on apo targets.
- **Declarative `PARAMETER_REGISTRY` & Autopilot Decision Engine (`core/params.py`, `core/autopilot.py`):** Single source of truth driving Basic presets (`quick_screen`, `balanced`, Redock-Gate-locked `protocol_validated`), Advanced Workbench, and provenance logs.
- **Offline Bundled `3Dmol.js` v3.0.0 Viewer (`gui/viewer_3d.py`, `data/3Dmol-min.js`):** Always visible in Step 8 Advanced Mode, toggleable (starts hidden) in Basic Autopilot Screen 3; loads via `QUrl.fromLocalFile` `baseUrl` with ABI-safe WebEngine probe and `Open 3D in Browser` fallback; `qt6-webengine` bundled by default in Conda/constructor specs.
- **6-Dimension Compound Evidence Profile & Optional `ProLIF` Backend (`analysis/evidence.py`, `gui/evidence_panel.py`, `analysis/prolif_service.py`).**

### Improved (Stability, Performance & Architecture)
- **Unified Headless Pipeline (`core/pipeline.py`):** Shared orchestration layer driving Basic Autopilot, Advanced Workbench (Steps 5 & 7), `carbondock-cli run` (now with SHA-256 `use_cache` and 5-layer Pose Audit enabled by default), and `benchmarks/run_redock_benchmark.py` (now supporting all 5 engines).
- **Stability, Cancellation & Caching:** Main-thread widget snapshotting before background docking tasks, POSIX process-group cancellation with AutoDock4 sequential/parallel cancel checks, `StructureInfo.from_cache()` LRU cache, 5 SQLite `.cdock` indexes, and `filters.py` debug logging.
- **Cohesive Modular Splits:** Extracted `gui/about_dialog.py`, `gui/environment_dialog.py`, `chemistry/ligand_ingest.py`, `chemistry/pocket_backends.py`, and `chemistry/structure_io.py` with 100% backward-compatible re-exports (`144` passing `pytest` tests).

## [v1.1.0] — 2026-12-25

### What's New

#### Trustworthy Chemistry, Pose Audit & Reproducibility (Phase 0 + Phase 1B)
- **Bond-Order-Preserving Pose Reconstruction:** Reconstructs docked poses across the PDBQT docking boundary into full-valence `.sdf` and `CONECT`-annotated `.pdb` files using Meeko metadata / template graph isomorphism.
- **Transactional `.cdock` SQLite 3 Storage & 8-Level Identity Lineage:** Persists `compound_id`, `original_smiles`, `standardized_smiles`, `inchikey`, `state_id`, `conformer_id`, `atom_map_id`, and `pose_id` alongside pose audits and provenance events.
- **Content-Addressed SHA-256 Docking Cache:** Reuses unchanged docking results safely from `.cdock` when receptor, ligand, box, engine, and parameters match (verifying pose files still exist on disk).
- **5-Layer Pose Audit & Redock Gate (`≤ 2.0 Å`):**
  1. Chemical Identity (bond orders + InChIKey connectivity match against prepared SDF, refreshing stale raw-PDB InChIKeys)
  2. Structural Compatibility (search-box containment & receptor steric clashes)
  3. Physical Plausibility (optional `PoseBusters` plugin)
  4. Conformational Strain (heavy-atom-tethered `MMFF94s` local relaxation vs. unconstrained energy)
  5. Binding-Mode Evidence (Redock Gate, PLIP contact recovery %, cross-engine RMSD)
- **Honest Scientific Labels:** Relabeled cross-engine pose agreement (`≤ 2.0 Å`) as **High Pose Agreement** (not experimental confidence) and distinguished computational score gaps from experimental $\Delta\Delta G$.
- **Optional `spyrmsd` Symmetry-Corrected RMSD:** Uses `spyrmsd` when installed with RDKit / element-grouped fallback.
- **AD4 Parallel Batch Execution:** Bounded multi-ligand parallelism after shared AutoGrid4 map generation.
- **Reproducibility Bundles (`.carbondock.zip`):** Export and SHA-256 verify projects, manifests, versions, BibTeX citations, and auto-generated Methods text via GUI (**Repro Bundle...**) or CLI (`carbondock-cli bundle` / `reproduce --verify-only`).
- **Gate 1.5 Benchmark Runner:** Added `benchmarks/run_redock_benchmark.py`.

#### Structure Prep, Consensus Pockets & Plugin Manager (Phase 1A)
- **Gemmi mmCIF Support & AlphaFold DB v6 Fetch:** Load local `.cif`/`.mmcif` structures and fetch latest AlphaFold models by UniProt ID with pLDDT confidence warnings.
- **Pocket-Proximity Receptor Health Classifier:** Detects missing backbone/side-chain heavy atoms and chain breaks relative to the binding site (`≤ 8 Å` **Repair Recommended** vs. `> 15 Å` **Safe to Ignore** for rigid docking).
- **Opt-In `PDBFixer` Receptor Repair:** Controlled repair writing `_repaired.pdb` copies (never silently mutates the original), installable via **Environment → Plugins** or **"Install Now..."** popup.
- **`Dimorphite-DL` pH Protonation:** Default `protonation.program = "auto"` uses `Dimorphite-DL` when installed (with Open Babel fallback), plus detailed protein/ligand preparation backend logs.
- **Consensus Pocket Detection & Standalone `P2Rank` Plugin:** `auto` uses **Consensus (`pyKVFinder` + `fpocket`)** when both are installed; `P2Rank` is a standalone optional plugin (requires Java 11+).
- **3-Tab Environment Manager & 1-Click Installer:** Organized into **Conda / Binaries**, **Python (pip)**, and **Plugins**, with resumable verified downloads, live progress dialog, and **"Install Now..."** buttons in missing-dependency popups.
- **7-Category Settings with Optimal Defaults:** Left-sidebar Settings dialog (`exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, `AMBER`, pH `7.4`, `ECR`).

#### Exports, Documentation & Cross-Platform CI
- **4-Sheet Formatted Excel Workbook (`.xlsx`) & Export Options Dialog:** Separates **Docking Results**, **Ligand Properties**, **Interaction Fingerprint**, and **Detailed Interactions** with frozen headers, auto-fitted widths, and `Yes`/`No` booleans. Plain-text CSV is now optional (unchecked by default) for R/Python/DataWarrior/KNIME.
- **Comprehensive Documentation:** Added [Doc/GUI_GUIDE.md](Doc/GUI_GUIDE.md), [Doc/CLI_GUIDE.md](Doc/CLI_GUIDE.md), and updated [Doc/README.md](Doc/README.md) & [README.md](README.md).
- **Cross-Platform Fixes:** Windows `Library\bin\obabel.exe` lookup priority, POSIX path normalization, deterministic SQLite connection closing, Windows PyMOL detached stub handling, `.resolve()` path checks for macOS `/private/var` & Windows `RUNNER~1`, RDKit `rdEnumerateStereoisomers` deprecation fix, `dimorphite-dl` added to offline constructor wheels, `pytest` configuration (`118` tests), and PEP 639 SPDX license metadata.

## [v1.0.0] — Initial Public Release

- Unified 8-step guided PySide6 GUI with Light/Dark themes and minimized bottom activity log bar.
- Five docking engines (**AutoDock Vina**, **AutoDock4**, **AutoDock4Zn**, **Smina**, **GNINA**) with multi-engine consensus docking (**ECR**, **Mean Rank**, **Z-Score**).
- Chain/cofactor/metal/water receptor curation, embedded **Paste SMILES** drawer, MedChem descriptors (`QED`, `Fsp3`, `PAINS`, `Brenk`, Tanimoto), and Kekulé 2D structure preview.
- Native in-process **PLIP** interaction profiling, SVG IFP heatmaps, SAR SVG charts, offline HTML reports, PyMOL visualization, headless `carbondock-cli` workflows, and native Conda `constructor` installers.
