---
trigger: always_on
---

# CarbonDock Architecture Rules

- **Modular Monolith & Separation of Concerns**: Keep PySide6 presentation strictly inside `src/carbondock/gui/`. Headless scientific logic, I/O, and orchestration live in `core/`, `chemistry/`, `engines/`, and `analysis/` and must remain importable without Qt.
- **Single Engine, Single Pipeline, Single Schema, Single Parameter Registry**:
  - Start Lobby + Basic (Autopilot, `core/autopilot.py`), Advanced (8-Step Workbench), `carbondock-cli`, and `benchmarks/` all drive the same headless orchestration (`core/pipeline.py`), workflow spec, project store (`<project>.cdock` SQLite 3 + `project.carbondock.json`), and declarative `PARAMETER_REGISTRY` (`core/params.py`).
  - Never fork scientific logic between GUI modes, CLI commands, or benchmarks.
- **Canonical Design System**: Follow `docs/DESIGN.md` for all PySide6 GUI styling, dual-density layouts, persistent context-aware 3D+2D inspection, and clean copy (omit `"offline"` clutter from visible UI chrome while staying local-first and offline-capable under the hood).
- **Local-First & Offline-Capable**: Core docking, preparation, auditing, interaction analysis, and `3Dmol.js` visualization must work offline. External network APIs (RCSB PDB, AlphaFold DB, PubChem, etc.) must be strictly opt-in and mockable in tests.
- **Isolated Optional Plugins**: Heavy ML/GPU/QM dependencies (`admet-ai`, `PoseBusters`, `ProLIF`, `P2Rank`, future `Chemprop`/`Uni-Dock`/`AIMNet2`/`Boltz-2`) must remain optional plugins or isolated environments communicating via JSON/SDF IPC—never bloated into mandatory core dependencies.
- **GPLv3 License Hygiene**: Before adding any dependency or bundled asset, verify GPLv3 compatibility and document its license in `Doc/LICENCES/README.txt`. Never bundle non-commercial or restricted datasets (e.g., restricted DrugBank files).
- **Documentation Sync**: Before **any `git push`**, review changed files and update **only the necessary** docs/Markdown files (no unnecessary churn). Keep `README.md` focused strictly on scientific relevance, core features, and installation; put comprehensive step-by-step usage, flags, and workflows in `Doc/GUI_GUIDE.md` and `Doc/CLI_GUIDE.md`.
- **Publication Rigor & Niche Focus**: Design every feature for publishable medicinal chemistry credibility (*J. Chem. Inf. Model.*, *J. Cheminformatics*, *J. Med. Chem.*): bench-chemist simplicity in Basic Autopilot backed by reproducible computational depth, validated benchmarks under `benchmarks/`, and **one shared headless pipeline** (never duplicate prep/dock/audit loops across Basic, Advanced, CLI, and benchmarks).
- **Product Naming**: Describe CarbonDock as the **Local-First Medicinal Chemistry Docking & Analysis Workbench** (avoid the phrase "Pre-MD").
