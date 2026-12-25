---
trigger: model_decision
description: "Apply when modifying project_db.py, project_io.py, models.py, cache.py, repro.py, runner.py, workflow.py, or database/storage/caching/parallel scheduling code."
---

# Storage, Caching & Parallel Scheduling Rules

- **Project Store Architecture**:
  - The canonical transactional store is **`<project>.cdock` (SQLite 3)** managed by `src/carbondock/core/project_db.py`, paired with backward-compatible **`project.carbondock.json` (schema v1.1)** via `core/project_io.py`.
  - Always open SQLite connections through `@contextmanager _connect()` so transactions commit/rollback cleanly and `conn.close()` always executes (critical on Windows to prevent `WinError 32`).
  - Keep `.carbondock.zip` Reproducibility Bundles (`core/repro.py`) self-contained with manifests, hashes, and auto-generated Methods text.
  - Reserve optional DuckDB/Parquet analytics strictly for future very large screening libraries (>10,000 ligands) rather than complicating small/medium projects.
- **Backward Compatibility**: New fields on `models.py` dataclasses and `project.carbondock.json` (e.g., `parameter_provenance`, `autopilot_log`) must carry defaults so older schema v1.0/v1.1 manifests load cleanly.
- **Content-Addressed Caching (`core/cache.py`)**: Compute canonical SHA-256 keys over receptor content hash, ligand state + coordinates, box specification, engine + version, relevant parameters, random seed, preparation pipeline, and plugin/model versions. Invalidate cleanly when any input changes.
- **Bounded Parallel Scheduling (`core/runner.py`)**: Enforce explicit CPU/GPU/memory budgets for ligand-level concurrency. Never allow `N` parallel workers to each spawn all host CPU threads inside Vina/Smina/GNINA (prevent nested oversubscription).
