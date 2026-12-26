# Antigravity Multi-Agent Setup Guide for CarbonDock

This guide configures optional local developer tooling (**Graphify**, **MemPalace**, and **PySide6 MCP**) to complement the workspace rules, skills, subagents, and workflows checked into this repository.

> **Note:** No global configuration files (such as `~/.gemini/antigravity/mcp_config.json`) were modified automatically. Review and apply the snippets below manually.

## 1. Local Tool Availability (Checked on 2026-12-25)

| Tool | Status | Notes |
| --- | --- | --- |
| `uv` / `uvx` | Installed | `~/.local/bin/uv`, `~/.local/bin/uvx` |
| `conda` / `pytest` | Installed | Inside `/home/ihepishy/miniforge3/envs/carbondock` |
| `ruff` | Not installed | Optional (`uv tool install ruff` or `pip install ruff`) |
| `graphify` | Not installed | Optional local AST/docs knowledge graph |
| `mempalace` | Not installed | Optional persistent cross-session MCP memory |
| `pyside6-mcp` | Not installed | Optional GUI inspection & screenshot MCP server |
| `pixi` | Not installed | Optional isolated env manager for future plugins |

## 2. Install Graphify Locally (Zero MCP Schema Overhead)

Running Graphify as a local CLI/project skill avoids adding permanent MCP tool-schema tokens to every conversation.

```bash
uv tool install graphifyy
cd /home/ihepishy/Desktop/CarbonDock
graphify antigravity install
graphify . --code-only --output graphify-out
```

- Use `graphify antigravity install` (not plain `graphify install --project`, which defaults to Claude's `.claude/` directory).
- `--code-only` performs fast local AST indexing of all Python code **without needing an LLM API key**.
- For subsequent incremental code updates, run `graphify update .`.
- Indexing docs/PDFs/images semantically requires an LLM API key (e.g., `GEMINI_API_KEY` or `ANTHROPIC_API_KEY`) or running `/graphify .` interactively.
- `graphify-out/` is already listed in `.gitignore`. Refresh it after major refactors with `/refresh-graph`.

## 3. Ready-to-Copy `~/.gemini/antigravity/mcp_config.json` Snippet

Merge the entries below into `~/.gemini/antigravity/mcp_config.json`, then restart Antigravity / reload MCP servers. Using the full `/home/ihepishy/.local/bin/uvx` path ensures GUI-launched Antigravity locates `uvx` even when `~/.local/bin` is not in its PATH.

```json
{
  "mcpServers": {
    "mempalace": {
      "command": "/home/ihepishy/.local/bin/mempalace-light-mcp",
      "args": [
        "--palace",
        "/home/ihepishy/Desktop/CarbonDock/.mempalace"
      ]
    },
    "pyside6": {
      "command": "/home/ihepishy/.local/bin/uvx",
      "args": ["pyside6-mcp"]
    }
  }
}
```

*(Uses `mempalace-light-mcp` — 3 consolidated tools, ~92% fewer schema tokens. Swap to `/home/ihepishy/.local/bin/mempalace-mcp` if you want the full tool surface.)*

### MemPalace Quickstart CLI (Optional Pre-Seeding)
```bash
uv tool install mempalace
cd /home/ihepishy/Desktop/CarbonDock
mempalace --palace .mempalace init . --no-llm
mempalace --palace .mempalace mine . --wing carbondock
```

### How `pyside6-mcp` Launches CarbonDock
`pyside6-mcp` injects its ephemeral HTTP bridge automatically via `PYTHONPATH` without modifying `src/` or `pyproject.toml`. When invoking its `launch_app` tool, point it to your Conda interpreter:
`/home/ihepishy/miniforge3/envs/carbondock/bin/python -m carbondock`

### Optional: Context7 (Up-to-Date Docs Lookup)
Uncomment inside `"mcpServers"` if desired (also available via the Agent Marketplace plugin):

```json
"context7": {
  "command": "npx",
  "args": ["-y", "@upstash/context7-mcp"]
}
```

### Headless Linux CI / SSH Note (`qt-pilot` + `Xvfb`)
If running GUI verification over SSH or headless Linux CI without a display server, wrap `pyside6-mcp` / `carbondock` with `xvfb-run -a` (or pair with `qt-pilot`) so QtWebEngine (`3Dmol.js`) renders with a virtual framebuffer.

### Optional Pre-Installs
```bash
# Optional linter for /test-suite
uv tool install ruff
```

## 4. Initial MemPalace Seed Block (Current Progress — Post Phase 2A)

After enabling `mempalace`, ingest the summary below under wing **`carbondock`** using rooms:
`architecture-decisions`, `chemistry-integrity`, `dual-ui-design`, `bugs-and-fixes`, `publication-benchmarks`.

```text
[WING: carbondock]

ROOM: architecture-decisions
- Product Identity: CarbonDock — Local-First, GPLv3 Medicinal Chemistry Docking & Analysis Workbench (do NOT use the phrase "Pre-MD").
- Live Release: v1.2.0 (tag v1.2.0, installers built for Linux x86_64 .sh, Windows x86_64 .exe, macOS ARM64 .pkg on macos-15).
- Completed Phases:
  * Phase 0 (commit b5c2a64): Bond-order-preserving pose reconstruction (chemistry/pose_reconstruct.py + CONECT in complex_builder.py), 8-level identity model, typed score separation, High Pose Agreement relabeling, dead legacy GUI files removed, pytest migration (994d821).
  * Phase 1A (commit 50de3b5): Core reliability — project_db.py (<project>.cdock SQLite 3), cache.py (SHA-256 DockingCache), repro.py (.carbondock.zip bundles), Gemmi mmCIF + AlphaFold v6, consensus pockets (pyKVFinder + fpocket ONLY; P2Rank standalone), Dimorphite-DL, Environment Conda/pip/Plugins tabs.
  * Phase 1B (commit eacb383): 5-layer Pose Audit (pose_audit.py, refreshed prepared InChIKey + heavy-atom-tethered MMFF94s strain baseline), optional spyrmsd, opt-in PDBFixer, pocket-proximity health warnings, 4-sheet XLSX export.
  * Phase 2A (commit cc2c1e8): Declarative PARAMETER_REGISTRY (core/params.py), Autopilot Decision Engine (core/autopilot.py: quick_screen, balanced, Redock-Gate-locked protocol_validated), optional ProLIF (analysis/prolif_service.py), 6-Dimension Compound Evidence Profile (analysis/evidence.py, gui/evidence_panel.py), bundled 3Dmol.js v3.0.0 (data/3Dmol-min.js, gui/viewer_3d.py), qt6-webengine bundled in Conda/constructor specs, Change_History.md removed.
  * Phase 2B & Unified Pipeline (v1.2.0, commits up to 36ab311): Start Lobby + Basic 3-screen Autopilot GUI, single core/pipeline.py driving GUI/CLI/benchmarks, StructureInfo.from_cache(), 5 SQLite indexes, macOS/Windows CI fixes.
  * Pass 3A Foundation & Domain Refactor (commit be6735c + current refactor): docs/DESIGN.md Pine-Emerald tokens, bundled IBM Plex Sans/Mono fonts, core/logging_setup.py, ThemedIconEngine, SelectionStore, lazy MainWindow dialogs, zero inline QSS in gui/steps/, expressive module names (ifp_heatmap.py, gnina_engine.py, results_panel.py, molecule_2d_preview.py, settings_panel.py, medchem_filter_dialog.py), and 16 domain pytest modules.
- Test Status: 150 pytest tests passing across 16 domain modules (QT_QPA_PLATFORM=offscreen). 3-OS CI pinned to ubuntu-latest, windows-latest, macos-15.
- Upcoming Roadmap (require user plan approval before implementing each new phase):
  * Pass 3B–3E: Lobby/Header/Stepper/Multi-App Activity Log, RightMolecularInspector (3D+2D), Basic polish & 3-page Results Analysis, objectName audit & Light/Dark screenshots.
  * Offline ADMET plugin (admet-ai isolated IPC + applicability domain + alerts).
  * Experimental SAR/QSAR (R-group decomposition, MMPs, activity cliffs, Pareto MPO, scaffold-split QSAR).
  * Publication benchmarks (run_redock_benchmark.py) & v2.0.0 release package.

ROOM: chemistry-integrity
- PDBQT drops bond orders/H; always map docked coordinates back onto prepared RDKit SDF (pose_reconstruct.py) and emit CONECT records (complex_builder.py).
- Always refresh item.inchikey from prepared SDF after protonation/tautomerization so Pose Audit Layer 1 matches.
- Consensus pockets = pyKVFinder + fpocket ONLY; P2Rank stays standalone plugin/browse.
- Never auto-convert docking energies into experimental pKi; tag computational vs experimental indices; cross-engine RMSD <= 2.0 A = "High Pose Agreement" (never "High Confidence").
- Standing rule: PDBFixer is strictly opt-in; PDB2PQR/PROPKA is protonation diagnostics, not universal AutoDock PDBQT generation.

ROOM: dual-ui-design
- Startup target (Phase 2B): Start Lobby selecting folder AND Basic (Autopilot) vs Advanced (8-Step Workbench), plus persistent header mode toggle.
- 3Dmol.js v3.0.0 viewer is always visible in Step 8 Advanced Mode and toggleable in Basic Autopilot; uses <script src="3Dmol-min.js"> + QUrl.fromLocalFile baseUrl (avoids Chromium 2 MB data: URL limit).
- Theme tokens live in gui/theme.py (get_palette, e.g., surface_bg); no hardcoded inline colors; every interactive widget needs a descriptive objectName; no Python enums inside Signal(list).

ROOM: bugs-and-fixes
- Windows CI: Library\bin prioritized over Scripts in paths.py (fixes broken Scripts\obabel.exe shim); deterministic SQLite close via @contextmanager _connect() fixes WinError 32; .resolve() fixes RUNNER~1 / /private/var temp paths; .bat stubs on win32; ignore_cleanup_errors=True for detached subprocess logs.
- QtWebEngine ABI crash on Linux: fixed via real-import _load_qwebengineview_cls(), Conda qt6-webengine install plan, and Open 3D in Browser fallback.
- Chromium DBus stderr noise on Linux: silenced in src/carbondock/__main__.py by setting DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/dbus/system_bus_socket when unset.
- Pose Audit false QC Failed on valid 1.47 A redock: fixed by refreshing item.inchikey from prepared SDF and heavy-atom-tethered MMFF94s strain relaxation (0.05 A, k=100.0).
- Standing rule: always update README.md and Doc/ before pushing to GitHub.
```
