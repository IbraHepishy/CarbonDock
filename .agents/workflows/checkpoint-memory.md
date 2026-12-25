---
description: Checkpoint completed milestones, bug root causes, and superseded design decisions into MemPalace under wing carbondock.
---

# /checkpoint-memory

Persist high-signal architectural and scientific memory in MemPalace so future sessions stay grounded without re-auditing resolved decisions. Runs **automatically before every `git commit`** that introduces architectural, chemistry, UI, or bug-fix changes.

## Wing & Rooms
- **Wing**: `carbondock`
- **Rooms**:
  - `architecture-decisions` — ADR outcomes, module boundaries, Parameter Registry, phase milestones.
  - `chemistry-integrity` — bond-order mapping, 8-level identity, Pose Audit, metric/labeling invariants.
  - `dual-ui-design` — Start Lobby, Basic Autopilot, Advanced 8-Step Workbench, `3Dmol.js`, theme tokens.
  - `bugs-and-fixes` — non-obvious root causes (e.g., Windows `WinError 32`, `qt6-webengine` ABI/baseUrl, tethered MMFF94s strain).
  - `publication-benchmarks` — redocking/benchmark results, journal positioning, citations, release notes.

## Steps
1. Check existing memories first with `palace_query` (`target`: `search` or `kg_query`, `wing`: `carbondock`) so you do not duplicate or contradict prior entries.
2. Summarize the completed milestone concisely:
   - What changed (commit hash + key files).
   - Decisions made and any superseded designs.
   - Root cause + regression test for resolved bugs.
   - Exact next step awaiting user approval.
3. Persist updates under wing `carbondock` via `palace_exec`:
   - New milestone notes / root causes: `action: "add_drawer"` (or batch `action: "checkpoint"`) into the matching room.
   - Structured facts: `action: "kg_add"`.
   - Replaced/outdated facts: `action: "kg_supersede"` or `action: "kg_invalidate"`.
   - Session continuity note: `action: "diary_write"` (`agent_name: "antigravity"`).
4. Run `palace_exec` with `action: "sync"` and `project: "/home/ihepishy/Desktop/CarbonDock"` when source files moved, were deleted, or became gitignored.
5. Confirm stored entries contain **no** secrets, tokens, or raw code call graphs (structural code maps belong in `graphify`).
