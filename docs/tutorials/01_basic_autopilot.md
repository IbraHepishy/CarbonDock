# Tutorial 1 — Basic Autopilot (`4ASD` VEGFR-2 Kinase)

Run your first validated docking workflow in under 4 minutes using the **Basic Autopilot** interface and the bundled **`4ASD` VEGFR-2** dataset.

## Goal
Re-dock the co-crystallized inhibitor **sorafenib (`BAX`)** alongside five other clinically approved VEGFR-2 inhibitors, verify the **Redock Gate (`≤ 2.0 Å`)**, and inspect binding contacts in 3D and 2D.

---

## Steps in the Desktop GUI

1. **Open the bundled example from the Start Lobby**
   - Launch `carbondock`.
   - Keep **Basic** selected in the top mode cards.
   - In the bottom **Guided Example** strip, click **Launch Walkthrough**.
   - CarbonDock creates `Guided_4ASD_VEGFR2` inside your projects folder, loads `4asd.pdb`, extracts `A:BAX:1500` as the redocking reference, and imports the 6 inhibitors from `vegfr2_inhibitors.smi`.

2. **Check the 4 setup cards on Screen 1**
   - **1. Receptor:** Confirm `4ASD (VEGFR-2)` is loaded.
   - **2. Ligands:** Confirm 6 inhibitors are listed (hover or select any row to check its 2D Kekulé preview and basic descriptors).
   - **3. Binding Pocket:** Keep **Co-Crystal Ligand** selected on **`A:BAX:1500`**. Toggle **Add selected co-crystal to ligands for Redock Gate** if you want to re-dock `BAX` inside a custom project.
   - **4. Docking Preset:** Choose one of three auditable presets:
     - **Quick Screen** — fast check (`exhaustiveness = 4`, `num_poses = 5`, `seed = 42`).
     - **Balanced** *(recommended here)* — standard reproducible run (`exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, PLIP on top pose, 5-layer Pose Audit).
     - **Protocol-Validated** — locked until a co-crystal redock passes `≤ 2.0 Å` heavy-atom RMSD.

3. **Run & monitor Screen 2**
   - Click **Run Autopilot** to move to the execution screen.
   - Review the read-only **Run Summary** card and live stage progress (Receptor Prep → Ligand Prep → Pocket Box → Docking → PLIP → Pose Audit).

4. **Inspect Screen 3 (Results)**
   - Confirm **`Redock Gate: PASS`** (`sorafenib_BAX` redocks near `0.72 Å` RMSD with `5.92 kcal/mol` strain in the `v1.4.0` reference run).
   - Check the **Pose Audit** column (`Evidence Consistent`, `Review Required`, or `QC Failed`). With tethered in-pocket `MMFF94s` refinement enabled (`≤ 0.20 Å`), 5 of 6 inhibitors clear strain checks as `Evidence Consistent` (`cabozantinib` stays `Review Required` at `17.6 kcal/mol` strain rather than being auto-rejected).
   - Toggle **3D View** (`3Dmol.js`) and **2D View** (atom-linked interaction diagram with hydrophobic pocket contours) to verify key VEGFR-2 DFG-out contacts:
     - `CYS919` hinge H-bond
     - `GLU885` bidentate urea H-bonds
     - `ASP1046` DFG-out backbone H-bond
     - `VAL899` halogen bond

5. **Switch to Advanced mode anytime**
   - Click **Advanced** in the top header bar. Your current `4ASD` project and results stay loaded so you can jump straight into **ADMET & Developability**, **SAR & MedChem**, or **Exports & Reproducibility** without re-docking.

---

## Equivalent CLI Command

```bash
carbondock-cli run docs/examples/4asd_vegfr2_example/workflow.json
```

Compare your numbers against [`../examples/4asd_vegfr2_example/summary.csv`](../examples/4asd_vegfr2_example/summary.csv).
