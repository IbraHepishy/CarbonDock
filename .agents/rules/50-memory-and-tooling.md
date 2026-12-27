---
trigger: always_on
---

# Memory, Code Graph & Live GUI Tooling Rules

Use each local tool for its distinct job—do not duplicate data across them.

- **`graphify` (`graphify-out/`) — Structural Code Graph**:
  - **When to read**: Before grepping or opening raw files for definitions, callers/callees, call chains, importers, tests, or module layout (`graphify def NAME`, `graphify callers NAME`, `graphify callees NAME`, `graphify chain FROM TO`, `graphify importers FILE`, `graphify tests NAME`, `graphify outline FILE`, `graphify query "<question>"`, `graphify explain "<concept>"`).
  - **When to update**: Run `graphify update .` (AST-only, no API key needed) after meaningful code edits under `src/` or `tests/`.
  - **Never** skip `graphify` just because `graphify-out/` is dirty or gitignored.

- **`mempalace` (wing `carbondock`) — Cross-Session Decision & Bug Memory**:
  - **When to read**: Before revisiting architectural decisions, platform quirks, or recurring bugs, call `palace_query` (`target`: `search`, `kg_query`, `diary_read`, or `status`).
  - **When to update**: Call `palace_exec` (`action`: `add_drawer`, `checkpoint`, `kg_add`, `kg_supersede`, `kg_invalidate`, `diary_write`, or `sync`) via `/checkpoint-memory`. Always supersede or invalidate outdated facts rather than duplicating contradictory entries.
  - **Rooms**: `architecture-decisions`, `chemistry-integrity`, `dual-ui-design`, `bugs-and-fixes`, `publication-benchmarks`.
  - **Do NOT** store raw code call graphs, secrets, or tokens in MemPalace (structural lookups belong in `graphify`).

- **`pyside6` MCP — Live GUI Verification**:
  - **When to use**: After modifying `src/carbondock/gui/`, run `/ui-verify` using `launch_app` with `/home/ihepishy/miniforge3/envs/carbondock/bin/python -m carbondock`, plus `get_widget_tree`, `get_logs`, and `screenshot` across Light & Dark themes.

## Mandatory Pre-Commit Auto-Update

Before **every** `git commit`:
1. Run `graphify update .` (AST-only, no API key) whenever files under `src/` or `tests/` changed.
2. Checkpoint decisions, phase completions, ADRs, or non-obvious bug root causes in MemPalace via `palace_exec` under wing `carbondock` (using `kg_supersede`/`kg_invalidate` when facts change, and `sync` when files moved, deleted, or became gitignored).

## Mandatory Pre-Push Documentation Sync

Before **any** `git push`:
- Review changed files and update **only** the Markdown docs affected by those changes (avoid unnecessary churn).
- Keep `README.md` focused strictly on **scientific relevance, key features, and installation**.
- Place comprehensive desktop and CLI usage instructions, flags, recipes, and troubleshooting in `Doc/GUI_GUIDE.md` and `Doc/CLI_GUIDE.md`.
