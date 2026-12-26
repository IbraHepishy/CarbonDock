# CarbonDock — Agent Guide

**CarbonDock** is a local-first, GPLv3 **Medicinal Chemistry Docking & Analysis Workbench** supporting multi-engine docking (Vina, AutoDock4, AutoDock4Zn, Smina, GNINA), receptor/ligand curation, bond-order-safe pose auditing, PLIP/ProLIF interaction profiling, offline `3Dmol.js` visualization, SAR analytics, and reproducible reporting.

## Architecture: One Core, Dual UI

CarbonDock exposes two interfaces over **one computational engine**, **one project store** (`<project>.cdock` SQLite 3 + backward-compatible `project.carbondock.json` schema v1.1), and **one declarative Parameter Registry** (`src/carbondock/core/params.py`):
- **Basic (Autopilot)**: Start Lobby + 3-screen workflow (`quick_screen`, `balanced`, Redock-Gate-locked `protocol_validated`), default co-crystal pocket + CCD name lookup, and toggleable 3D viewer.
- **Advanced (Workbench)**: 8-step guided PySide6 GUI with per-step settings, consensus docking, full Step 8 analytics, and always-visible offline `3Dmol.js` viewer.
- **Headless CLI**: `carbondock-cli` sharing the exact same workflow spec and service APIs.

## Directory Map

```text
src/carbondock/
  core/       models, params, autopilot, project_db, project_io, cache, repro,
              runner, workflow, config, paths, installer, citations
  chemistry/  pose_reconstruct, ligand_prep, receptor_prep, structure,
              pdb_fetch, pockets, binding_site, filters
  engines/    base, vina_engine, smina_engine, ad4_engine, zinc_pseudo, result_parser
  analysis/   pose_audit, evidence, consensus, rmsd, complex_builder, plip_service,
              prolif_service, plip_export, plip_models, analytics, sar_charts,
              html_report, pymol_bridge
  gui/        main_window, start_lobby, basic_autopilot, top_header, stepper_rail,
              steps/step1..7*.py, results_tab, viewer_3d, evidence_panel, sar_panel,
              mol_preview, settings_tab, step_settings, activity_log, theme, workers, icons
  data/       3Dmol-min.js (BSD-3-Clause), AD4Zn.dat, icons & SVG assets
  cli.py      Headless CLI entry point (carbondock-cli)
tests/        23 pytest modules (132+ passing tests; offscreen Qt compatible)
benchmarks/   run_redock_benchmark.py (separate from unit tests)
Doc/          User guides (GUI_GUIDE.md, CLI_GUIDE.md), tutorials, LICENCES/
docs/         Engineering ADRs (docs/adr/) and Antigravity setup (docs/antigravity-setup.md)
```

## Canonical Commands (`carbondock` Conda Env)

```bash
# Run full test suite (offscreen Qt)
QT_QPA_PLATFORM=offscreen pytest -v

# Legacy unittest fallback
python -m unittest discover -s tests

# Launch GUI
carbondock                  # or: python -m carbondock

# Headless CLI checks
carbondock-cli --help
carbondock-cli env
carbondock-cli run <workflow.json>
```

## Top 6 Non-Negotiable Invariants

1. **Bond-Order Preservation**: Never reconstruct RDKit/PLIP/ProLIF/PoseBusters/RMSD ligands solely from docked PDBQT bond perception. Map coordinates back onto the authoritative prepared SDF via `chemistry/pose_reconstruct.py` and emit `CONECT` records in `analysis/complex_builder.py`.
2. **8-Level Molecular Identity**: Maintain parent-to-child traceability (`compound_id` -> `original_smiles` -> `standardized_smiles` -> `inchikey` -> `state_id` -> `conformer_id` -> `atom_map_id` -> `pose_id`) and refresh `inchikey` from the prepared SDF.
3. **Honest Typed Metrics**: Keep Vina, Vinardo, AD4, GNINA `CNNscore`, GNINA `CNNaffinity`, ML predictions, and experimental `IC50`/`Ki`/`Kd` distinct. Never auto-convert docking energies into experimental `pKi`. Tag LE/LLE/BEI/SEI with computational vs. experimental basis. Label cross-engine `RMSD <= 2.0 A` as **High Pose Agreement** (never "High Confidence").
4. **Strict GUI / Core Separation**: Zero scientific algorithms in `gui/`. Use centralized `gui/theme.py` tokens (no hardcoded inline colors), descriptive `objectName` on interactive widgets, no Python enums inside `Signal(list)`, and ABI-safe offline `3Dmol.js` (`baseUrl` + offscreen fallback).
5. **Local-First, GPLv3-Clean & Docs Sync**: Offline by default; external fetches are opt-in; heavy ML/GPU/QM tools belong in optional plugin environments; record licenses in `Doc/LICENCES/README.txt`. Update `README.md` and `Doc/` before pushing releases or feature phases.
6. **Cross-Platform Deterministic Tests**: Support Linux (`ubuntu-latest`), Windows (`windows-latest`), and macOS ARM64 (`macos-15`). Use `.resolve()` for temp path checks, POSIX slashes where needed, `Library\bin` over `Scripts` on Windows, and deterministic SQLite connection close (`@contextmanager _connect()`).

## Workspace Customization Pointers

- **Rules**: [.agents/rules/](.agents/rules/) (`00-architecture`, `10-chemistry-integrity`, `20-pyside6-gui`, `30-testing-and-ci`, `40-storage-and-cache`, `50-memory-and-tooling`, `graphify`)
- **Skills**: [.agents/skills/](.agents/skills/) (`bond-order-audit`, `parameter-registry`, `qt-widget-design`, `modern-desktop-ui`, `add-plugin-backend`)
- **Subagents**: [.agents/agents/](.agents/agents/) (`chem-auditor`, `qt-architect`, `test-engineer`)
- **Workflows**: [.agents/workflows/](.agents/workflows/) (`/refresh-graph`, `/ui-verify`, `/test-suite`, `/checkpoint-memory`)
- **ADRs & Tooling**: [docs/adr/](docs/adr/) and [docs/antigravity-setup.md](docs/antigravity-setup.md)

## Persistent Memory (MemPalace)

- Use **MemPalace** (wing `carbondock`) via `palace_query` / `palace_exec` for cross-session decisions, ADR outcomes, and non-obvious bug root causes—not raw code graphs (those stay in `graphify`).
- Search (`palace_query`) before re-auditing past decisions; checkpoint via `/checkpoint-memory` using rooms `architecture-decisions`, `chemistry-integrity`, `dual-ui-design`, `bugs-and-fixes`, and `publication-benchmarks`.
- **Mandatory pre-commit**: Before every `git commit`, run `graphify update .` (when `src/` or `tests/` changed) and checkpoint relevant decisions/fixes in MemPalace (`palace_exec`); see [.agents/rules/50-memory-and-tooling.md](.agents/rules/50-memory-and-tooling.md).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- When graphify-out/graph.json exists, use the graph before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. For a precise structural lookup, run a terse `file:line` command — `graphify def NAME`, `graphify callers NAME` / `graphify callees NAME` (add `--depth 3` for callers of callers), `graphify chain FROM TO`, `graphify importers FILE`, `graphify tests NAME`, or `graphify outline FILE`; `callers` already cross-checks with rg, so do not grep again to confirm. Use `graphify query "<question>"` for a broad question about how a feature spans files. Read raw files only for the lines these commands point to. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.
