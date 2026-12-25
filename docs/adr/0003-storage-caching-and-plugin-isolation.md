# ADR 0003: Project Storage, Content-Addressed Caching & Plugin Isolation

- **Status**: Accepted (Core implemented in Phases 1A & 2A; isolated ADMET plugin scheduled for Phase 3)
- **Date**: 2026-12-25

## Context
CarbonDock projects must stay portable, Windows/macOS/Linux lock-safe, backward compatible with existing JSON manifests, fast to re-run without repeating identical calculations, and lean enough to install cleanly offline without bundling multi-gigabyte ML/GPU stacks.

## Decision
1. **Transactional Store + Portable Manifests (`core/project_db.py`, `core/project_io.py`, `core/repro.py`)**:
   - Use **`<project>.cdock` (SQLite 3)** as the canonical transactional project database.
   - Always open SQLite connections via `@contextmanager _connect()` so connections deterministically commit/rollback and close (preventing Windows `WinError 32` file locks).
   - Retain backward-compatible **`project.carbondock.json` (schema v1.1)** import/export and self-contained **`.carbondock.zip` Reproducibility Bundles** containing manifests, hashes, and generated Methods text.
   - Defer DuckDB/Parquet analytics strictly until large screening libraries (>10,000 ligands) require columnar scans.
2. **Content-Addressed Caching (`core/cache.py`)**:
   - Compute canonical SHA-256 keys across receptor hash, ligand state + coordinates, box spec, engine + version, parameters, seed, prep pipeline, and plugin/model versions.
3. **Bounded Parallel Scheduling (`core/runner.py`)**:
   - Cap ligand-level concurrency against explicit CPU/GPU/memory budgets so parallel workers do not oversubscribe inner docking engine threads.
4. **Conda-Aware Bundling & Isolated Optional Plugins (`core/installer.py`, `packaging/constructor/`)**:
   - Bundle core interactive essentials including **`qt6-webengine`** (for offline `3Dmol.js` v3.0.0 loaded via `QUrl.fromLocalFile` `baseUrl`), `rdkit`, `gemmi`, `meeko`, `dimorphite-dl`, `pyKVFinder`, and `fpocket`.
   - Keep heavy or specialized tools (`admet-ai`, `PoseBusters`, `ProLIF`, `P2Rank`, future `Chemprop`/`Uni-Dock`/`AIMNet2`/`Boltz-2`) optional via Conda-vs-pip-aware `InstallPlan` entries and isolated JSON/SDF IPC subprocess environments where appropriate.
   - Resolve Conda native binaries on Windows with `Library\bin` prioritized ahead of `Scripts`.

## Consequences
- Fast, reproducible re-runs with zero stale cache hits.
- Reliable file cleanup across Linux, Windows, and macOS ARM64 (`macos-15`).
- Lean core installer with clear upgrade paths for ML/GPU plugins in Phase 3+.
