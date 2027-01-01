---
icon: lucide/layers
---

# Tutorial 3: Multi-Engine Consensus and Selectivity

**Mode:** Advanced GUI + CLI &nbsp;·&nbsp; **Datasets:** `4asd.pdb`, `4uwh.pdb`, `3apf.pdb` &nbsp;·&nbsp; **Time:** ~10 min

**Goal:** Run multi-engine consensus docking, switch consensus methods live, and score target vs. off-target selectivity.

## Part A: Consensus Docking (`4ASD`: Vina + Smina)

1. From the repo root, run the ready-made consensus workflow:

```bash
carbondock-cli run docs/tutorials/datasets/workflow_4asd_consensus.json
```

2. Open the resulting `.cdock` file in CarbonDock (**Start Lobby → Open Project**).
3. In **Step 8 → Docking & Poses**:
   - Toggle live between **ECR**, **Mean Rank**, and **Z-Score** without re-docking.
   - Check **`Pose RMSD (Å)`**: pairs `≤ 2.0 Å` are labeled **High Pose Agreement** *(agreement ≠ experimental affinity)*.
   - Use **PyMOL → Overlay Engines** (if installed) to visually compare docked poses.

## Part B: Target vs. Off-Target Selectivity (`4UWH` vs. `3APF`)

Run Vps34 (`4uwh.pdb`, target) against PI3Kγ (`3apf.pdb`, off-target):

```bash
carbondock-cli run docs/tutorials/datasets/workflow_4uwh_selectivity.json
```

Inspect **`ΔScore (Off-Tgt)`** in Step 8. Treat it strictly as a computational score difference rather than an experimental ΔΔG.
