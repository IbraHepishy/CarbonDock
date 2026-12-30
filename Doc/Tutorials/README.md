# CarbonDock Tutorials

Hands-on walkthroughs using the sample structures bundled inside `Doc/Tutorials/`. Each tutorial works on **Windows, Linux, and macOS** in either **Basic Autopilot**, the **Advanced 8-Step Workbench**, or `carbondock-cli`.

> **New here?** Start with the **`4UWH` Guided Example** right on the Start Lobby — it loads the kinase structure, extracts its co-crystal ligand, and centers the pocket automatically. For a full worked example with real output numbers and a passing co-crystal redock (`0.51 Å` RMSD), see [`examples/4asd_vegfr2_example/`](../../examples/4asd_vegfr2_example/README.md).

---

## 1. Co-Crystal Redocking & Small Series (`4UWH` Vps34 Kinase)
*Best first run — validates your pocket, setup, and scoring in under 2 minutes.*

- **Files:** `II_Off-Target_Docking/4uwh.pdb` and `VI_Batch_PLIP_and_GNINA/sample_series.smi` (`5` known drugs).

### Quick Path (Basic Autopilot)
1. Launch `carbondock`. Pick **Basic** on the Start Lobby and create a project (e.g., `4UWH_Check`).
2. **1. Receptor:** Browse to `Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb`.
3. **2. Ligands:** Add `Doc/Tutorials/VI_Batch_PLIP_and_GNINA/sample_series.smi`.
4. **3. Binding Pocket:** Keep **Co-Crystal Ligand** selected on **`A:JXM:1876`**, and check **Add selected co-crystal to ligands for Redock Gate** so the crystal inhibitor gets re-docked alongside the series.
5. **4. Docking Preset:** Pick **Balanced** (`exhaustiveness = 8`, `seed = 42`, `5-layer Pose Audit`, PLIP on top `3` poses) and click **Run Autopilot**.
6. **What to check in Results:**
   - Look for the **`Redock Gate: PASS`** badge (`JXM` redocked within `≤ 2.0 Å` heavy-atom RMSD of the crystal pose).
   - Click **Show 3D View** / **2D View** to inspect contacts around the hinge region.

### CLI Path
```bash
carbondock-cli run Doc/Tutorials/VI_Batch_PLIP_and_GNINA/workflow_batch.json --prep-only
carbondock-cli run Doc/Tutorials/VI_Batch_PLIP_and_GNINA/workflow_batch.json
```

---

## 2. Custom Box & Zinc Metalloprotein (`I_Simple_Docking/1.Custom_Box/`)
*Good for metalloenzymes using AutoDock4Zn or Vina.*

- **Files:** `hFTase.pdbqt` (pre-prepared Zn-containing receptor), `L-778_123.pdb` (ligand), `complex.pdb` (crystal reference).
- **Advanced Workbench steps:**
  1. **Step 1 (Project):** Create a project.
  2. **Step 2 (Engines):** Pick **AutoDock Vina** (or **AutoDock4 / AutoDock4Zn** if `autodock4` and `autogrid4` are installed).
  3. **Step 3 (Receptor):** Load `hFTase.pdbqt` (already `.pdbqt`, so receptor prep is skipped).
  4. **Step 4 (Ligands):** Add `L-778_123.pdb`.
  5. **Step 5 (Prep & QC):** Click **Prepare Inputs**.
  6. **Step 6 (Pocket & Box):** Choose **Custom Box**, center on the active-site Zn pocket, and inspect the box in the right **3D+2D Inspector**.
  7. **Step 7 (Run):** Start docking.
  8. **Step 8 (Results):** Select Pose 1, run **PLIP / ProLIF** to check Zn coordination and H-bonds, and verify RMSD from the terminal if desired:
     ```bash
     carbondock-cli rmsd Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb <pose_01.pdb>
     ```

---

## 3. Hetero, Residue-Centered & Automatic Pocket Detection (`I_Simple_Docking/`)

| Folder | Box Mode (Step 6) | What you learn |
| :--- | :--- | :--- |
| `2.Box_Hetero/2.1.re-Docking/` | **Co-Crystal Hetero** (`A:JXM:1876`) | One-click redocking reference + `Ref RMSD (A)` validation |
| `2.Box_Hetero/2.2.Similar_Ligand/` | **Co-Crystal Hetero** (`A:JXM:1876`) | Cross-docking an analog into a bound pocket |
| `3.Box_Residues/` | **Residues** (Chain `A` pocket residues) | Defining a binding site without a bound ligand |
| `4.Box_Auto/` | **Automatic** (`auto`: `pyKVFinder + fpocket` consensus, `P2Rank` plugin, or built-in) | Ranking apo cavities by volume and ligand fit |

Preview automatic pocket detection from the CLI anytime:
```bash
carbondock-cli detect-pockets Doc/Tutorials/I_Simple_Docking/4.Box_Auto/4uwh.pdb \
  --ligand Doc/Tutorials/I_Simple_Docking/4.Box_Auto/ligand.pdb --backend auto --top 5
```

---

## 4. Target vs. Off-Target Selectivity (`II_Off-Target_Docking/`)
*Compare computational score gaps across two related kinases.*

- **Files:** `4uwh.pdb` (Target, Vps34), `3apf.pdb` (Off-Target, PI3Kγ), `sar405.pdb` (Ligand).
- **Advanced Workbench steps:**
  1. **Step 3 (Receptor):** Switch project mode to **Off-Target**, load `4uwh.pdb` as **Target** and `3apf.pdb` as **Off-Target**.
  2. **Step 4 (Ligands):** Add `sar405.pdb`, then prepare inputs in **Step 5**.
  3. **Step 6 (Pocket & Box):** Confirm search boxes for both Target and Off-Target.
  4. **Step 7 (Run) → Step 8 (Results):** Inspect **`ΔScore (Off-Tgt)`**. *(Remember: this is a computational docking score difference, not an experimental $\Delta\Delta G$ or selectivity ratio.)*

---

## 5. Score-Only Evaluation (`III_Scoring/`)
*Rescore pre-positioned complexes without searching for new poses.*

- **Files:** `hFTase.pdb`, `hFTase_W102T.pdb`, `FPP_CVLS.pdb`, `GGPP_CVLS.pdb` (plus the reference PDF).
- Set project mode to **Score Only** in **Step 1 / Step 3**, load wild-type or mutant receptor + pre-aligned ligand, skip box optimization, and compare empirical scores and PLIP interactions in **Step 8**.

---

## 6. Box Builder & Multi-Engine Consensus (`IV_Box_Builder/` & `V_Additional_Tutorials/`)
- **`IV_Box_Builder/`** (`4uwh.pdb`, `ligand.pdb`): Experiment with `largest_ligand` vs. fixed padding in **Step 6** and see how pocket size affects box volume and pose sampling.
- **`V_Additional_Tutorials/1.In_unity_strength/`:** Practice multi-engine consensus docking in **Step 2** (select 2+ engines such as Vina + Smina + GNINA) and compare **ECR**, **Mean Rank**, and **Z-Score** live in **Step 8** without re-docking.
- **`V_Additional_Tutorials/2.Docking_to_allosteric_binding_sites/`** (`rec.pdb`, `lig1.mol2`): Detect and dock into a secondary allosteric pocket using Automatic detection in **Step 6**.
- **`V_Additional_Tutorials/3.Input_a_customized_AD4_parameter_file/`** (`lig.pdbqt`, custom `.dat`): Pass custom AutoDock4 parameter files via **Step 2 → AutoDock4**.

---

## 7. Next Steps
- Want exact equations, preset thresholds, and papers? Read [`Doc/METHODOLOGY_AND_RULES.md`](../METHODOLOGY_AND_RULES.md).
- Need full GUI or CLI reference? See [`Doc/GUI_GUIDE.md`](../GUI_GUIDE.md) and [`Doc/CLI_GUIDE.md`](../CLI_GUIDE.md).
