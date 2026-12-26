CarbonDock is distributed under the GNU General Public License v3.0 (see LICENSE.txt in the repository root).

External and third-party open-source packages and tools used or supported by CarbonDock retain their respective upstream licenses:

Core Dependencies (GPLv3-Compatible Audit)
- PySide6 (LGPLv3 / GPLv3) — compatible with GPLv3 desktop distribution
- RDKit (BSD-3-Clause) — permissive, GPLv3-compatible
- Gemmi (MPL-2.0 / LGPL-3.0) — compatible with GPLv3
- Open Babel (GPLv2) — invoked via CLI / standard library; verify GPLv2-only vs. GPLv2+ linking if bundling statically
- Meeko & AutoDock Vina (Apache-2.0) — compatible with GPLv3
- PDB2PQR / PROPKA (BSD-3-Clause) — permissive, GPLv3-compatible
- PLIP (GPLv2) — compatible as runtime tool / service
- pyKVFinder (GPLv3) — directly GPLv3-compatible
- PyMOL Open-Source (Custom BSD-like / Python license) — external launcher, GPLv3-compatible
- 3Dmol.js (BSD-3-Clause) — bundled offline in src/carbondock/data/3Dmol-min.js, GPLv3-compatible
- IBM Plex Sans & IBM Plex Mono (SIL Open Font License 1.1) — bundled in src/carbondock/data/fonts/, GPLv3-compatible
- XlsxWriter (BSD-2-Clause), lxml (BSD-3-Clause), NumPy (BSD-3-Clause), Pandas (BSD-3-Clause), BioPython (Biopython License / BSD-like) — permissive, GPLv3-compatible

Optional External Engines & Planned Plugins (Not Bundled in Base Installer)
- AutoDock4 / AutoGrid4 (GPLv2) — optional external binaries
- Smina (GPLv2) — optional external binary
- GNINA (GPLv2 / Apache-2.0) — optional external binary
- fpocket (MIT) — optional external binary
- PDBFixer / OpenMM (MIT) — optional receptor repair plugin
- ProLIF (Apache-2.0) — optional interaction fingerprinting backend (GPLv3-compatible)
- PoseBusters (BSD-3-Clause) — permissive, GPLv3-compatible (optional plugin)
- spyrmsd (MIT) — permissive, GPLv3-compatible (optional plugin)
- P2Rank (MIT) — optional external plugin via ToolRegistry (requires user-provided Java)
- admet-ai (MIT) — optional isolated plugin environment; NOTE: DrugBank reference statistics distributed separately by ADMET-AI are NOT bundled with CarbonDock default builds due to separate licensing terms.

Development & QA Tools (Not Bundled in Installers)
- pytest (MIT) — automated test runner
- pytest-qt (MIT) — Qt event-loop and widget interaction testing plugin
- pytest-cov (MIT) — on-demand coverage reporting for scientific modules
- Ruff (MIT) — linter and formatter
- Pyright (MIT) — static type checker
