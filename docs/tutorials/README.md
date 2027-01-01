---
icon: lucide/graduation-cap
---

# CarbonDock Tutorials

Short, self-contained walkthroughs for **CarbonDock `v1.4.0`**. Every sample input lives locally inside this repository.

> **Fastest start:** Launch `carbondock` and click **Launch Walkthrough** on the Start Lobby to load the bundled **`4ASD` VEGFR-2** example (`0.72 Å` redock RMSD, 6/6 PoseBusters pass — see [worked output](../examples/4asd_vegfr2_example/README.md)).

## Tutorial Map

| # | Tutorial | Mode | Dataset | Time |
| :--- | :--- | :--- | :--- | :---: |
| 1 | **[Basic Autopilot (`4ASD` VEGFR-2)](01_basic_autopilot.md)** | Basic GUI | Bundled `4asd.pdb` + `vegfr2_inhibitors.smi` | ~5 min |
| 2 | **[Advanced Workbench & Pockets](02_advanced_workbench_pockets.md)** | 8-Step GUI | `hFTase.pdb`, `L-778_123.pdb`, `4uwh.pdb` | ~10 min |
| 3 | **[Consensus & Selectivity](03_consensus_and_selectivity.md)** | GUI + CLI | `4asd.pdb`, `4uwh.pdb`, `3apf.pdb` | ~10 min |
| 4 | **[ADMET, SAR & Reproducible CLI](04_admet_sar_and_cli.md)** | Step 8 + CLI | `sample_series.smi` / `4ASD` results | ~8 min |

## Sample Datasets (`datasets/`)

| File | Description |
| :--- | :--- |
| `4uwh.pdb` | Human Vps34 kinase with co-crystal ligand `A:JXM:1876` |
| `3apf.pdb` | Human PI3Kγ kinase (off-target control for Vps34) |
| `sar405.pdb` | Selective Vps34 inhibitor |
| `hFTase.pdb` | Human protein farnesyltransferase (zinc metalloprotein) |
| `L-778_123.pdb` | Farnesyltransferase inhibitor |
| `sample_series.smi` | 5-compound drug SMILES set |
| `workflow_4asd_consensus.json` | Vina + Smina consensus CLI workflow |
| `workflow_4uwh_selectivity.json` | Vps34 vs. PI3Kγ selectivity CLI workflow |

*(For the `4ASD` VEGFR-2 example inputs and outputs, see [`../examples/4asd_vegfr2_example/`](../examples/4asd_vegfr2_example/README.md).)*
