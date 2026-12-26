---
trigger: always_on
---

# CarbonDock Architecture Rules

- **Modular Monolith & Separation of Concerns**: Keep PySide6 presentation strictly inside `src/carbondock/gui/`. Headless scientific logic, I/O, and orchestration live in `core/`, `chemistry/`, `engines/`, and `analysis/` and must remain importable without Qt.
- **Single Engine, Single Schema, Single Parameter Registry**:
  - Start Lobby + Basic (Autopilot, `core/autopilot.py`), Advanced (8-Step Workbench), and `carbondock-cli` all drive the same workflow spec, project store (`<project>.cdock` SQLite 3 + `project.carbondock.json`), and declarative `PARAMETER_REGISTRY` (`core/params.py`).
  - Never fork scientific logic between GUI modes or CLI commands.
- **Local-First & Offline-Capable**: Core docking, preparation, auditing, interaction analysis, and `3Dmol.js` visualization must work offline. External network APIs (RCSB PDB, AlphaFold DB, PubChem, etc.) must be strictly opt-in and mockable in tests.
- **Isolated Optional Plugins**: Heavy ML/GPU/QM dependencies (`admet-ai`, `PoseBusters`, `ProLIF`, `P2Rank`, future `Chemprop`/`Uni-Dock`/`AIMNet2`/`Boltz-2`) must remain optional plugins or isolated environments communicating via JSON/SDF IPC—never bloated into mandatory core dependencies.
- **GPLv3 License Hygiene**: Before adding any dependency or bundled asset, verify GPLv3 compatibility and document its license in `Doc/LICENCES/README.txt`. Never bundle non-commercial or restricted datasets (e.g., restricted DrugBank files).
- **Documentation Sync**: Update `README.md` and relevant files under `Doc/` before pushing releases or completing feature phases.
- **Publication Rigor & Niche Focus**: Design every feature for publishable medicinal chemistry credibility (*J. Chem. Inf. Model.*, *J. Cheminformatics*, *J. Med. Chem.*): bench-chemist simplicity in Basic Autopilot backed by reproducible computational depth, validated benchmarks under `benchmarks/`, and **one shared headless pipeline** (never duplicate prep/dock/audit loops across Basic, Advanced, CLI, and benchmarks).
- **Product Naming**: Describe CarbonDock as the **Local-First Medicinal Chemistry Docking & Analysis Workbench** (avoid the phrase "Pre-MD").
