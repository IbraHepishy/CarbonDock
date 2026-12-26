# Changelog

All notable changes to **CarbonDock** are documented in this file.

## [v1.2.0] — 2026-12-26

### Added (Pass 3 — Precision Workbench UI)
- **Design System Foundation (Pass 3A):** Pine-Emerald Light (`#167E73`) & Dark (`#26B8A8`) design tokens in `gui/theme.py`, bundled **IBM Plex Sans & Mono** TTF fonts, dynamic `ThemedIconEngine` in `gui/icons.py`, `SelectionStore` signal bus in `gui/selection_store.py`, and headless structured terminal diagnostics in `core/logging_setup.py` (`CARBONDOCK_LOG_LEVEL`).
- **Start Lobby, Shell & Activity Log (Pass 3B):** Compact `42px` `TopHeaderBar`, Start Lobby with top `Basic | Advanced` mode cards (descriptions below), 2-column New/Open + searchable/filterable **Recent Projects** table with async loading banner, separate dismissible bottom `4UWH` guided example strip, horizontal `40px` 8-stage `StepperRail`, and per-app filterable dark console `ActivityLogBar` drawer.
- **Persistent Context-Aware 3D+2D Inspector (Pass 3C):** `RightMolecularInspector` hosting the shared `3Dmol.js` viewer (top) and step-aware 2D panels (bottom): `SequenceViewerWidget` (Step 3), `LigandPreviewWidget` (Steps 4–5), radial `PocketDiagram2DWidget` (Step 6), and LigPlot-style `InteractionDiagram2DWidget` + 6-Dim Evidence toggle (Step 8).
- **Basic Autopilot & 3-Page Results (Pass 3D):** Stitch-aligned 7:5 Basic Setup canvas with numbered cards and live **Auditable Run Summary**, zero-inline-QSS `EvidenceProfileWidget`, 3-page Step 8 (`Docking & Poses`, `SAR & MedChem` with IFP matrix & developability strip, `Exports & Reproducibility` with live Methods + BibTeX via `ExportsReproPanel`), and automatic hiding of duplicate inline 2D previews in Advanced mode.
- **Pass 3E Exit Criteria:** Zero inline `.setStyleSheet()` calls across all `src/carbondock/gui/` modules (outside `theme.py`), full `objectName` coverage across Steps 1–7 / Step 8 / 3D Viewer / SAR / Settings, zero visible `"offline"`/`"Pre-MD"`/`"High Confidence"` UI copy, offscreen 3D fallback layout fix, and `1280×720` / `1440×900` Light & Dark visual verification.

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
