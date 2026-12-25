# ADR 0001: Dual-Interface UI & Single Declarative Parameter Registry

- **Status**: Accepted (Backend implemented in Phase 2A; Start Lobby & Basic Autopilot UI scheduled for Phase 2B)
- **Date**: 2026-12-25

## Context
CarbonDock serves two audiences:
1. **Bench medicinal chemists** who want a fast, guided, defensible docking workflow without configuring dozens of solver knobs.
2. **Computational chemists** who need full inspection, multi-engine tuning, per-step overrides, and publication-grade reproducibility.

Forking separate engines or parameter schemas for "Easy" vs. "Expert" modes would create silent divergence between UI runs and headless `carbondock-cli` pipelines.

## Decision
1. **One Engine, One Registry, One Project Store**:
   - Declare all configurable parameters once in `src/carbondock/core/params.py` (`PARAMETER_REGISTRY`, `ParameterSpec`, `ResolvedParameter`, `ParameterTracker`).
   - Track origin (`autopilot`, `project_default`, `user_override`, `imported_workflow`) in `project.parameter_provenance` and include key decisions in auto-generated Methods text (`core/repro.py`).
2. **Autopilot Decision Engine (`src/carbondock/core/autopilot.py`)**:
   - Three auditable presets:
     - `quick_screen` (fast single-engine Vina triage, exhaustiveness 4, 5 poses).
     - `balanced` (multi-engine consensus when >= 2 engines available, exhaustiveness 8, 9 poses, 5-layer Pose Audit + PLIP top-3).
     - `protocol_validated` (exhaustiveness 12, 9 poses; **unlocked only after co-crystal Redock Gate passes with RMSD <= 2.0 Å**).
3. **Start Lobby + Persistent Mode Switch** *(Phase 2B UI)*:
   - Launch into a clean **Start Lobby** where users choose New/Open project folder **and** select **Basic (Autopilot)** vs. **Advanced (8-Step Workbench)**.
   - Maintain a persistent `Basic | Advanced` switcher in the top header bar.
   - **3Dmol.js viewer (`gui/viewer_3d.py`)**: always visible in Advanced Mode (Step 8) and toggleable in Basic Autopilot.

## Consequences
- Every GUI run and `carbondock-cli` workflow share identical validation, defaults, and provenance.
- Global `config.json` / `QSettings` provide defaults and UI prefs only—never silently overriding an existing project's recorded parameters.
