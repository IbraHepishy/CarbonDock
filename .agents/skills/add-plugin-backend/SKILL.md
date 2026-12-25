---
name: add-plugin-backend
description: >-
  Wrap an optional scientific backend or external tool (such as admet-ai,
  PoseBusters, ProLIF, P2Rank, Chemprop, Uni-Dock, AIMNet2/xTB, or Boltz-2)
  into CarbonDock's installer, citations, path discovery, and Environment
  Plugins UI without bloating core dependencies. Use when adding or updating
  optional engines, plugins, or external dependencies.
---

# Adding an Optional Plugin Backend

Heavy ML, GPU, or QM packages stay optional—never mandatory in `pyproject.toml` or base Conda specs unless agreed upon as a core UI/chemistry asset (e.g., `qt6-webengine`).

## Integration Checklist
1. **License & GPLv3 Audit**: Confirm the package and any bundled weights/datasets are compatible with GPLv3 redistribution or optional user installation. Record the license in `Doc/LICENCES/README.txt`.
2. **Discovery (`src/carbondock/core/paths.py`)**:
   - Add tool/binary resolution to `ToolRegistry` (handle nested tool directories and Windows `Library\bin` > `Scripts` priority).
   - For Python plugins, probe importability safely without crashing on missing optional deps or ABI mismatches.
3. **Install Plan (`src/carbondock/core/installer.py`)**:
   - Register an `InstallPlan` distinguishing **Conda** (`conda-forge`) vs. **pip** vs. isolated plugin environment (`conda`/`pixi`/`uv`) by platform (`linux`, `win32`, `darwin`).
   - Prefer isolated JSON/SDF IPC subprocesses for heavy ML/GPU stacks (e.g., PyTorch-based `admet-ai`, `Chemprop`, `Boltz-2`).
4. **Citations (`src/carbondock/core/citations.py`)**:
   - Add a bibliographic entry and ensure `collect_used_citations()` only cites the plugin when actually invoked.
5. **UI & Docs**:
   - Surface status/install action under **Environment → Plugins** (or Conda/pip tab) in `gui/main_window.py` with progress dialog support.
   - If packaging in offline installers, update `packaging/build_constructor.py` / `packaging/constructor/construct.yaml`.
   - Record plugin version/hash inside project provenance (`repro.py` / `cache.py`).
   - Remember: **`P2Rank` stays standalone** and is never merged into `pyKVFinder + fpocket` consensus pockets.
6. **Tests**: Add mocked unit tests covering discovery (found/missing), `InstallPlan` generation across OSes, citation inclusion, and graceful fallback when uninstalled.

## Verification
```bash
QT_QPA_PLATFORM=offscreen pytest tests/test_paths.py tests/test_citations.py tests/test_tool_discovery_and_vina_api.py -v
```
