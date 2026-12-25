# Changelog

## [Unreleased]
- Planned for `v2.0.0`: PoseBusters/MMFF94s pose audit, molecular-state sensitivity, consensus pocket detection (with optional `P2Rank` plugin), `.cdock` SQLite project store, Dual Basic/Advanced UI, embedded `3Dmol.js`, PROTAC exit-vector assistant, RDKit SAR suite, and optional `admet-ai` plugin.

## Version 1.1.0
- **Phase 0 — Scientific Integrity & License Gate**:
  - Added `gemmi>=0.6` to environment and packaging specs (`environment.yml`, `environment-linux-macos.yml`, `pyproject.toml`, `construct.yaml`), unblocking Meeko.
  - Added `chemistry/pose_reconstruct.py` preserving exact bond orders, aromaticity, formal charges, and `CONECT` records across the PDBQT docking boundary into per-pose `.sdf` and `.pdb` files (Meeko metadata reconstruction + authoritative prepared-SDF graph-isomorphism fallback handling arbitrary atom reordering across Vina, Smina, GNINA, AD4, and AD4Zn).
  - Wired `pose.sdf_path` / `CONECT` propagation into `complex_builder.py`, `plip_service.py`, `rmsd.py`, and `consensus.py`.
  - Added 3-level parent–child molecular identity (`parent_id`, `inchikey`, `original_smiles`, `state_label`, `prepared_sdf`) across `models.py`, `project_io.py`, `ligand_prep.py`, `consensus.py`, and `plip_export.py` (backward-compatible with v1.0 manifests).
  - Corrected scientific metric terminology across GUI, SVG SAR charts, CSV exports, and HTML reports: `High Pose Agreement` / `Pose Agree` (instead of `High Conf`), `cLE`/`cLLE`/`cBEI`/`cSEI` (computational basis), `Score Ki*`, `ΔScore (Off-Tgt)` via `compute_score_gap()`, and explicit computational vs. experimental disclaimer notes.
  - Completed GPLv3 compatibility and third-party license audit in `Doc/LICENCES/README.txt` (including `Gemmi`, `PoseBusters`, `spyrmsd`, `P2Rank`, and `admet-ai` excluding separately licensed DrugBank reference stats).
  - Added Phase 0 regression suite (`tests/test_phase0_integrity.py`).

## Version 1.0.0
- **Initial public release of CarbonDock**, a cross-platform Python 3.10+ / PySide6 molecular docking, multi-engine consensus, SAR analytics, and protein-ligand interaction profiling suite for Windows, Linux, and macOS.
- **Unified 8-Step Guided GUI & Per-Step Settings**:
  - Slim top header bar (project pill, engine/consensus badge, Global Default Settings, Environment, Light/Dark theme toggle, New/Reset, About), collapsible left vertical stepper rail with live status badges, minimized 32 px bottom activity log bar with expandable drawer, and collapsible per-step `Step Settings` panels synced with `config.json` and `project.carbondock.json` (schema v1.1, backward-compatible with v1.0).
  - Steps: **1. Project**, **2. Engines & Consensus**, **3. Receptor**, **4. Ligands**, **5. Preparation & QC**, **6. Pocket & Search Box**, **7. Run Docking**, **8. Results Analysis**.
- **Multi-Engine & Consensus Docking**:
  - Run 1 engine or 2+ selected engines (**AutoDock Vina 1.2.x** CLI/Python API with sequential affinity-map reuse, **AutoDock4 / AutoDock4Zn** with shared AutoGrid4 map cache, **Smina**, and **GNINA (CNN)** with selectable CNN models, `--no_gpu`, deterministic `seed = 42`, `exhaustiveness = 32`).
  - Live ligand×engine progress matrix, cancel, and re-run failed ligands.
  - Multi-engine consensus analysis (`analysis/consensus.py`) with live re-ranking (**ECR** default, **Mean Rank**, **Z-Score**), cross-engine heavy-atom pose agreement RMSD, MedChem efficiency indices (**LE**, **LLE**, **BEI**, **SEI**), full GNINA score columns (`CNNscore`, `CNNaffinity`, `CNN_VS`, `intramol`), engine pose switcher, and PyMOL consensus pose overlay.
- **Focused-Target Receptor Curation & Co-Crystal Redocking**:
  - Local file or 4-character **RCSB PDB ID** fetch (with mmCIF fallback), optional Off-Target receptor, per-chain focus checkboxes, HETATM classification into **Biological Cofactors**, **Metal Ions** (editable charges), and **Co-Crystal Ligands** (one-click **Redock Co-Crystal**), distance-based crystallographic water retention, altloc resolution, and pre-prep receptor health warnings.
  - Persistent `reference_ligand_selection` synced across Steps 3, 4, and 6 (using proper `CHAIN:RESNAME:RESSEQ` keys and preserving pocket/hetero selections across navigation), symmetry-corrected heavy-atom in-pocket RMSD (`Ref RMSD`) that prompts for the reference ligand and clears stale values across all engines, and **Align Co-Crystal in PyMOL** superposition.
- **Multi-Format Ligand Ingestion, Paste SMILES & MedChem Descriptors**:
  - Ingest `.sdf`/`.sd`, `.mol`, `.mol2`, `.smi`/`.smiles`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`, and folders, plus a dedicated embedded **Paste SMILES** drawer (live RDKit validation, canonical deduplication, optional undefined stereoisomer enumeration off by default with warning badge).
  - Built-in **protein/macromolecule ingestion validator**, salt/counterion stripping, stereo-preserving tautomer canonicalization, two-step 3D + pH `7.4` protonation into Meeko/Open Babel PDBQT, extended descriptors (`MW`, `LogP`, `HBD`, `HBA`, `TPSA`, `QED`, `Fsp3`, `PAINS`, `Brenk`, `unspecified_chiral_centers`, Morgan `tanimoto_ref`), Lipinski/Veber/MedChem filters, and RDKit **2D ligand structure preview** (Kekulé aromatic rings, Dark mode, PNG export).
- **Automatic Binding-Site Detection, PLIP Profiling, SAR Charts & HTML Report**:
  - Cavity detection via **`pyKVFinder`**, optional **`fpocket`**, and a built-in geometric cavity detector scored for ligand volume fit, with PyMOL box preview.
  - Native in-process **PLIP** interaction profiling and **Batch PLIP (Top N Poses)** with target-/engine-prefixed CSV summaries, IFP matrices, styled `.xlsx` workbooks, standalone **SVG IFP heatmaps**, and paper-only `citations.txt`.
  - Pure-Python SVG 1.2 Tiny SAR charts (`analysis/sar_charts.py`) and self-contained offline interactive HTML report (`analysis/html_report.py`), integrated in Step 8's **SAR Charts & Analytics** tab.
- **Headless CLI (`carbondock-cli`) & Cross-Platform Packaging**:
  - Full CLI parity including `inspect` (chain summary, cofactors, metals, co-crystal ligands, waters, health warnings), `prep-receptor` (`--chains`, `--keep-cofactors`, `--keep-waters`, `--water-cutoff`, `--water-ref`), `report`, and `run workflow.json` (multi-engine consensus, receptor curation, inline `smiles`, `extract_cocrystal` + `redock_cocrystal`, extended MedChem filters, and automatic HTML report export).
  - Cross-platform **Conda `constructor`** native installers (`.exe`, `.pkg`, `.sh`), optional PyInstaller packaging, `pytest` suite configuration, and cross-platform GitHub Actions CI (Linux, macOS, Windows).
