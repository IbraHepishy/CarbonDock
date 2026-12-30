# Tutorial 3 — Multi-Engine Consensus & Off-Target Selectivity

Use two or more docking engines together and compare computational selectivity across related kinase targets.

---

## Part A — Multi-Engine Consensus (`4ASD`: Vina + Smina)

### CLI Quick Run
```bash
carbondock-cli run docs/tutorials/datasets/workflow_4asd_consensus.json
```

### Desktop GUI Path
1. Open the **`4ASD` VEGFR-2** project (or create a new **Advanced** project with `4asd.pdb` and `vegfr2_inhibitors.smi`).
2. **Step 2 (Engines):** Check **AutoDock Vina** and **Smina** (add **GNINA** or **AutoDock4** if installed). Pick **ECR (Exponential Consensus Ranking)** as the initial consensus method.
3. **Steps 3–7:** Curate receptor, prepare ligands, keep pocket `A:BAX:1500`, and run docking.
4. **Step 8 (Docking & Poses):**
   - Switch between **ECR**, **Mean Rank**, and **Z-Score** live without re-docking.
   - Check the cross-engine heavy-atom RMSD column: **`≤ 2.0 Å`** is labeled **High Pose Agreement** (not "High Confidence" — two empirical engines can still agree on an incorrect binding mode).
   - Inspect individual engine columns (`Vina`, `Smina`, `GNINA CNNscore`, `GNINA CNNaffinity`) separately.
   - Use the **Overlay Consensus Poses in PyMOL** action from the toolbar menu if PyMOL is installed.

---

## Part B — Target vs. Off-Target Selectivity (`4UWH` vs. `3APF`)

Compare **SAR405**, a selective Vps34 inhibitor, against **Vps34 (`4uwh.pdb`, target)** and **PI3Kγ (`3apf.pdb`, off-target)**.

### CLI Quick Run
```bash
carbondock-cli run docs/tutorials/datasets/workflow_4uwh_selectivity.json
```

### Desktop GUI Path
1. **Step 1 (Project):** Create an **Advanced** project and set mode to **Off-Target**.
2. **Step 3 (Receptor):**
   - **Target:** `docs/tutorials/datasets/4uwh.pdb` (Vps34)
   - **Off-Target:** `docs/tutorials/datasets/3apf.pdb` (PI3Kγ)
3. **Step 4 (Ligands):** Add `docs/tutorials/datasets/sar405.pdb`, then prepare inputs in **Step 5**.
4. **Step 6 (Pocket & Box):** Confirm search boxes for both Target (`A:JXM:1876`) and Off-Target.
5. **Steps 7–8:** Run docking and inspect **`ΔScore (Off-Tgt)`**.

> **Interpretation note:** `ΔScore (Off-Tgt)` is the difference between two rigid-receptor docking scores. Treat it as a hypothesis-generation filter — never report it as an experimental `ΔΔG` or selectivity fold-ratio.
