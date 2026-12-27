# CarbonDock — Agent Guide

**CarbonDock** is a local-first, GPLv3 **Medicinal Chemistry Docking & Analysis Workbench** supporting multi-engine docking (Vina, AutoDock4, AutoDock4Zn, Smina, GNINA), receptor/ligand curation, bond-order-safe pose auditing, PLIP/ProLIF interaction profiling, embedded `3Dmol.js` + 2D visualization, SAR analytics, and reproducible reporting.

## Architecture: One Core, Dual UI

CarbonDock exposes two interfaces over **one computational pipeline** (`core/pipeline.py`), **one project store** (`<project>.cdock` SQLite 3 + backward-compatible `project.carbondock.json` schema v1.1), and **one declarative Parameter Registry** (`core/params.py`):
- **Start Lobby + Basic (Autopilot)**: Mode selector at top (`Basic | Advanced`), clean 2-column New/Open/Recent middle, separate bottom **Tutorials / `1M17` Guided Example** strip; 3-screen Autopilot flow (`quick_screen`, `balanced`, Redock-Gate-locked `protocol_validated`), default co-crystal pocket + CCD lookup, toggleable 3D+2D inspector.
- **Advanced (Workbench)**: 8-step guided PySide6 GUI following [docs/DESIGN.md](docs/DESIGN.md) (Pine-Emerald `#167E73` Light / `#26B8A8` Dark), persistent context-aware **3D (top) + 2D (bottom)** inspector across steps (Receptor: 3D protein + sequence; Ligands/Prep: 3D conformer + 2D Kekulé; Pocket: 3D box/pocket + 2D pocket diagram; Results: labeled 3D & 2D PLIP/ProLIF), 3-page Step 8 (`Docking & Poses`, `SAR & MedChem`, `Exports & Reproducibility`), and per-app filterable Activity Log drawer.
- **Headless CLI**: `carbondock-cli` sharing the exact same `core/pipeline.py`, workflow spec, SHA-256 cache, and Pose Audit.

## Directory Map

```text
src/carbondock/
  core/       models, params, autopilot, pipeline, project_db, project_io, cache,
              repro, runner, workflow, config, paths, installer, citations
  chemistry/  pose_reconstruct, ligand_ingest, ligand_prep, receptor_prep,
              structure, structure_io, pdb_fetch, pocket_backends, pockets,
              binding_site, filters
  engines/    base, vina_engine, smina_engine, gnina_engine, ad4_engine, zinc_pseudo, result_parser
  analysis/   pose_audit, evidence, consensus, rmsd, complex_builder, plip_service,
              prolif_service, plip_export, plip_models, ifp_heatmap, sar_charts,
              html_report, pymol_bridge
  gui/        main_window, inspector_controller, project_controller,
              execution_controller, visualization_controller, start_lobby,
              basic_autopilot, top_header, stepper_rail, steps/step1..7*.py +
              medchem_filter_dialog, results_panel, viewer_3d, evidence_panel,
              sar_panel, molecule_2d_preview, settings_panel, step_settings,
              activity_log, about_dialog, environment_dialog, selection_store,
              theme, workers, icons
  data/       3Dmol-min.js (BSD-3-Clause), AD4Zn.dat, fonts/ (IBM Plex), icons & SVG assets
  cli.py      Headless CLI entry point (carbondock-cli)
tests/        16 domain pytest modules (150+ passing tests; offscreen Qt + pytest-qt)
benchmarks/   run_redock_benchmark.py (separate from unit tests)
Doc/          User guides (GUI_GUIDE.md, CLI_GUIDE.md), tutorials, LICENCES/
docs/         DESIGN.md, ADRs (docs/adr/), and Antigravity setup (docs/antigravity-setup.md)
```

## Canonical Commands (`carbondock` Conda Env)

```bash
QT_QPA_PLATFORM=offscreen pytest -v          # Full test suite (offscreen Qt + pytest-qt)
QT_QPA_PLATFORM=offscreen pytest -m unit -q  # Fast headless unit tier (<6s)
ruff check src/ tests/                       # Fast lint & bug check (E4,E7,E9,F,B023)
pyright                                      # Static type check (src/carbondock, basic mode)
carbondock                                   # Launch GUI (or: python -m carbondock)
carbondock-cli --help                        # Headless CLI checks
carbondock-cli run <workflow.json>           # Run headless workflow
```

## Top 6 Non-Negotiable Invariants

1. **Bond-Order Preservation**: Never reconstruct RDKit/PLIP/ProLIF/PoseBusters/RMSD ligands solely from docked PDBQT bond perception. Map coordinates back onto the authoritative prepared SDF via `chemistry/pose_reconstruct.py` and emit `CONECT` records in `analysis/complex_builder.py`.
2. **8-Level Molecular Identity**: Maintain parent-to-child traceability (`compound_id` -> `original_smiles` -> `standardized_smiles` -> `inchikey` -> `state_id` -> `conformer_id` -> `atom_map_id` -> `pose_id`) and refresh `inchikey` from the prepared SDF.
3. **Honest Typed Metrics**: Keep Vina, Vinardo, AD4, GNINA `CNNscore`, GNINA `CNNaffinity`, ML predictions, and experimental `IC50`/`Ki`/`Kd` distinct. Never auto-convert docking energies into experimental `pKi`. Tag LE/LLE/BEI/SEI with computational vs. experimental basis. Label cross-engine `RMSD <= 2.0 A` as **High Pose Agreement** (never "High Confidence").
4. **Strict GUI / Core Separation & Design Tokens**: Zero scientific algorithms in `gui/`. Follow [docs/DESIGN.md](docs/DESIGN.md) via centralized `gui/theme.py` tokens and `ThemedIconEngine` (no hardcoded inline colors), descriptive `objectName` on interactive widgets, no Python enums inside `Signal(list)`, no `"offline"` clutter in visible UI labels/tooltips, and ABI-safe bundled `3Dmol.js` (`baseUrl` + offscreen fallback).
5. **Local-First, GPLv3-Clean & Docs Sync**: Offline-capable by default; external fetches are opt-in; heavy ML/GPU/QM tools belong in optional plugin environments; record licenses in `Doc/LICENCES/README.txt`. Before **any `git push`**, review changed files and update **only the necessary** docs/Markdown files: keep `README.md` focused strictly on scientific relevance, core features, and installation; put comprehensive step-by-step usage, flags, and workflows in `Doc/GUI_GUIDE.md` and `Doc/CLI_GUIDE.md`.
6. **Cross-Platform Deterministic Tests**: Support Linux (`ubuntu-latest`), Windows (`windows-latest`), and macOS ARM64 (`macos-15`). Use `.resolve()` for temp paths, parse PDB assertions via `StructureInfo` (never raw numeric substrings), use `Library\bin` over `Scripts` on Windows, and close SQLite deterministically (`@contextmanager _connect()`).

## Workspace Customization Pointers

- **Design System & ADRs**: [docs/DESIGN.md](docs/DESIGN.md), [docs/adr/](docs/adr/), and [docs/antigravity-setup.md](docs/antigravity-setup.md)
- **Rules**: [.agents/rules/](.agents/rules/) (`00-architecture`, `10-chemistry-integrity`, `20-pyside6-gui`, `30-testing-and-ci`, `40-storage-and-cache`, `50-memory-and-tooling`, `graphify`)
- **Skills**: [.agents/skills/](.agents/skills/) (`bond-order-audit`, `parameter-registry`, `qt-widget-design`, `modern-desktop-ui`, `add-plugin-backend`, `file-structure-audit`, `test-suite-optimizer`)
- **Subagents**: [.agents/agents/](.agents/agents/) (`chem-auditor`, `qt-architect`, `test-engineer`)
- **Workflows**: [.agents/workflows/](.agents/workflows/) (`/refresh-graph`, `/ui-verify`, `/test-suite`, `/checkpoint-memory`)

## Persistent Memory (MemPalace)

- Use **MemPalace** (wing `carbondock`) via `palace_query` / `palace_exec` for cross-session decisions, ADR outcomes, and non-obvious bug root causes—not raw code graphs (those stay in `graphify`).
- Rooms: `architecture-decisions`, `chemistry-integrity`, `dual-ui-design`, `bugs-and-fixes`, `publication-benchmarks`.
- **Mandatory pre-commit**: Before every `git commit`, run `graphify update .` (when `src/` or `tests/` changed) and checkpoint relevant decisions/fixes in MemPalace (`palace_exec`); see [.agents/rules/50-memory-and-tooling.md](.agents/rules/50-memory-and-tooling.md).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- When graphify-out/graph.json exists, use the graph before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Use `graphify def NAME`, `graphify callers NAME` / `graphify callees NAME`, `graphify chain FROM TO`, `graphify importers FILE`, `graphify tests NAME`, `graphify outline FILE`, `graphify query "<question>"`, `graphify path "<A>" "<B>"`, `graphify explain "<concept>"`, or `graphify section "<heading>"`.
- Dirty graphify-out/ files are expected after hooks or incremental updates. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
