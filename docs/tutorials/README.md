# CarbonDock Tutorials

Hands-on walkthroughs built for **CarbonDock `v1.4.0`** across **Basic Autopilot**, the **Advanced 8-Step Workbench**, and **`carbondock-cli`**. All sample files are stored locally so every tutorial runs without external downloads.

> **Fastest way to start:** Click **Launch Walkthrough** on the Start Lobby to load the bundled **`4ASD` VEGFR-2 kinase** example (receptor, co-crystal sorafenib `BAX` pocket, and 6 approved VEGFR-2 inhibitors). See [`../examples/4asd_vegfr2_example/README.md`](../examples/4asd_vegfr2_example/README.md) for the complete worked output (`0.72 Å` redock RMSD, 6/6 PoseBusters pass).

---

## Tutorial Map

| # | Tutorial | Interface | Dataset | What You Learn |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **[Basic Autopilot (`4ASD` VEGFR-2)](01_basic_autopilot.md)** | Basic GUI | Bundled `4asd.pdb` + `vegfr2_inhibitors.smi` | Co-crystal pocket, Autopilot presets, Redock Gate, 5-layer Pose Audit, 3D/2D view |
| 2 | **[Advanced Workbench & Pockets](02_advanced_workbench_pockets.md)** | 8-Step GUI | `datasets/hFTase.pdb`, `datasets/L-778_123.pdb`, `datasets/4uwh.pdb` | Receptor curation, pocket-proximity health, zinc docking (`AD4Zn`), 4 pocket modes, dockable inspector |
| 3 | **[Consensus & Off-Target Selectivity](03_consensus_and_selectivity.md)** | GUI + CLI | `workflow_4asd_consensus.json`, `workflow_4uwh_selectivity.json` | Multi-engine consensus (ECR / Mean-Rank / Z-Score), Pose Agreement, `ΔScore (Off-Tgt)` |
| 4 | **[ADMET, SAR & Reproducible CLI](04_admet_sar_and_cli.md)** | Step 8 + CLI | `datasets/sample_series.smi` / `4ASD` results | BOILED-Egg, Oral Radar, IFP matrix, Pareto MPO, activity cliffs, assays, `.carbondock.zip` |

---

## Included Datasets (`datasets/`)

| File | Description |
| :--- | :--- |
| `4uwh.pdb` | Human Vps34 kinase with co-crystal ligand `A:JXM:1876` |
| `3apf.pdb` | Human PI3Kγ kinase (related off-target control for Vps34) |
| `sar405.pdb` | Selective Vps34 inhibitor (small-molecule ligand) |
| `hFTase.pdb` | Human protein farnesyltransferase (zinc metalloprotein) |
| `L-778_123.pdb` | Farnesyltransferase inhibitor (small-molecule ligand) |
| `sample_series.smi` | 5-compound drug SMILES set for quick batch testing |
| `workflow_4uwh_selectivity.json` | Ready-to-run off-target selectivity CLI workflow |
| `workflow_4asd_consensus.json` | Ready-to-run Vina + Smina consensus CLI workflow |

*(For the main VEGFR-2 benchmark dataset — `4asd.pdb`, `vegfr2_inhibitors.smi`, `workflow.json`, `summary.csv`, and `interaction_2d.svg` — see [`../examples/4asd_vegfr2_example/`](../examples/4asd_vegfr2_example/README.md).)*

---

## Related Docs
- **[Desktop GUI User Guide](../GUI_GUIDE.md)** — Full control-by-control reference.
- **[CLI User Guide (`carbondock-cli`)](../CLI_GUIDE.md)** — All subcommands and `workflow.json` schema.
- **[Methodology & Validation Rules](../METHODOLOGY_AND_RULES.md)** — Exact preset values, Pose Audit thresholds, metric glossary, and citations.
