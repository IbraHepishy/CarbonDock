---
description: Refresh the local Graphify AST/docs knowledge graph and report architectural hotspots, cycles, or orphaned modules.
---

# /refresh-graph

Update CarbonDock's local code knowledge graph (`graphify-out/`, gitignored) after major refactors or new phases.

## Steps
1. Confirm `graphify` is installed (`which graphify`). If missing, install locally following [docs/antigravity-setup.md](../../docs/antigravity-setup.md).
2. Run Graphify on the repository root (AST-only, no LLM API key required):
   ```bash
   graphify . --code-only --output graphify-out
   ```
   *(For subsequent incremental code updates, run `graphify update .`. Full doc/PDF/image semantic indexing requires an LLM API key such as `GEMINI_API_KEY`, or invoking `/graphify .` interactively.)*
3. Inspect the generated summary report in `graphify-out/` for:
   - High-coupling **god nodes** (e.g., `main_window.py`, `results_panel.py`, `models.py`).
   - **Circular imports** across `core/`, `chemistry/`, `engines/`, `analysis/`, and `gui/`.
   - **Orphaned modules** or dead helpers with zero inbound imports.
4. Confirm `git status --short` does NOT stage `graphify-out/`.
5. Summarize the top structural findings and recommended refactors (if any).
