# CarbonDock Tutorials

All tutorial datasets in `Doc/Tutorials/` work across **Windows, Linux, and macOS** in **CarbonDock**. Follow any section below using the GUI (`carbondock`) or headless CLI (`carbondock-cli`).

---

## Tutorial VI: Multi-Ligand Batch Screening, SMILES Lists, GNINA CNN & Batch PLIP (`VI_Batch_PLIP_and_GNINA/`)
- **Files**: `sample_series.smi` (5 small drug-like molecules) and `workflow_batch.json`.

### GUI Walkthrough (Vina, Smina, or GNINA)
1. Open the **Docking Workflow**, **Smina**, or **GNINA (CNN)** tab (configure `smina` or `gnina` in **Environment** if needed; on CPU-only machines, select **CNN Model = `fast`** and optionally **Force CPU (`--no_gpu`)** in **GNINA (CNN)**).
2. In **1. Project & Inputs**, set Mode to `Batch Series`, Target Receptor to `Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb` (or fetch `4uwh` / `4ASD` via **Fetch PDB**), and add `Doc/Tutorials/VI_Batch_PLIP_and_GNINA/sample_series.smi` (or any `.smi`/`.smiles` file with `SMILES [name]` per line, or `.csv`/`.tsv` with a `smiles` column and optional `name` column).
   - CarbonDock automatically blocks protein/receptor PDB, PDBQT, or MOL2 files from being added as ligands (even inside mixed folders).
   - Use **Filter Library...** to apply Lipinski / Veber / PAINS filters, then click **Prepare Receptors & Ligands** (strips salts/counterions, canonicalizes tautomers, builds RDKit 3D conformers, runs two-step pH 7.4 protonation into Meeko/Open Babel PDBQT, and computes neutral physicochemical descriptors).
   - Select any ligand row to inspect its RDKit **2D Structure Preview** (click **Open** for full size, background toggle, OS viewer launch, or PNG export).
3. In **2. Search Space**, select `Hetero` (`A:JXM:1876`) with `Largest Ligand` strategy and click **Compute Search Space**.
4. In **3. Run & Progress**, click **Start Docking**. Watch live progress and engine logs in the **Log Dock**.
5. In **Results & PLIP**:
   - Click **Batch PLIP (Top N Poses)** (e.g., `N = 1` or `3`) to profile all ligands; this automatically writes target-/engine-prefixed CSV, IFP matrix, XLSX (when `xlsxwriter` is installed), **SVG IFP heatmap** (`*_ifp_heatmap.svg`), and paper-only `citations.txt`.
   - Click **Export Series (CSV / IFP / XLSX / SVG)...** at any time — CarbonDock automatically discovers on-disk `report.xml` files even after reopening a saved project.

### Headless CLI Walkthrough
```bash
# Dry-run preparation & box calculation only:
carbondock-cli run Doc/Tutorials/VI_Batch_PLIP_and_GNINA/workflow_batch.json --prep-only

# Full preparation, docking, PLIP profiling, CSV/IFP/XLSX export, and SVG heatmap:
carbondock-cli run Doc/Tutorials/VI_Batch_PLIP_and_GNINA/workflow_batch.json
```

---

## Tutorial I: Simple Docking (`I_Simple_Docking/`)

### 1.1 Custom Box & Zinc Metalloprotein (`1.Custom_Box/`)
- **Files**: `hFTase.pdbqt` (pre-prepared Zn-containing receptor), `L-778_123.pdb` (ligand), `complex.pdb` (crystal reference).
- **Steps**:
  1. Launch `carbondock` and select **AutoDock Vina** (or **AutoDock4 / AutoDock4Zn**).
  2. In **1. Project & Inputs**, set Mode to `Simple`, load Target Receptor `hFTase.pdbqt` (`.pdbqt` skips re-preparation), and add Ligand `L-778_123.pdb`, then click **Prepare Inputs**.
  3. In **2. Search Space**, choose `Custom` and enter the active-site coordinates around Zn (or compare against `complex.pdb`), then click **Apply / Compute Search Space**.
  4. In **3. Run & Progress**, click **Start Docking**.
  5. Open **Results & PLIP**, select Pose 1, click **Run PLIP (Selected Pose)** to inspect Zn coordination / H-bonds / hydrophobic contacts, and verify redocking accuracy:
     ```bash
     carbondock-cli rmsd Doc/Tutorials/I_Simple_Docking/1.Custom_Box/L-778_123.pdb <your_pose_01.pdb>
     ```

### 1.2 Hetero Ligand Centering & Co-Crystal Redocking (`2.Box_Hetero/`)
- **Files**: `2.1.re-Docking/4uwh.pdb` + `ligand.pdb` (or `2.2.Similar_Ligand/4uwh.pdb` + `ligand.pdb`).
- **Steps**:
  1. Load `4uwh.pdb` as Target Receptor (or enter `4uwh` in the **PDB ID** box and click **Fetch PDB** to download directly from RCSB PDB).
  2. For **one-click co-crystal redocking**, click **Redock Co-Crystal...** in **1. Project & Inputs** and select `A:JXM:1876` (extracts the bound ligand as both the docking input and heavy-atom RMSD reference), or load `ligand.pdb` manually.
  3. Prepare inputs and, in **2. Search Space**, select `Hetero Ligand` and pick `A:JXM:1876`.
  4. Run docking, then in **Results & PLIP** inspect `Ref RMSD (A)` (symmetry-corrected heavy-atom RMSD) and PLIP interactions. Click **Align Co-Crystal in PyMOL** to visualize the docked pose superposed onto the crystal reference (or compute via CLI with `carbondock-cli rmsd`).

### 1.3 Residue-Centered Box (`3.Box_Residues/`)
- **Files**: `4uwh.pdb` and `ligand.pdb`.
- **Steps**:
  1. Load `4uwh.pdb` and `ligand.pdb` and prepare inputs.
  2. In **2. Search Space**, choose `Residues` and select key pocket residues (chain `A`), or specify residue identifiers directly.
  3. Confirm the computed center/box dimensions and run docking.

### 1.4 Automatic Binding-Site Detection (`4.Box_Auto/`)
- **Files**: `4uwh.pdb` and `ligand.pdb`.
- CarbonDock uses **`pyKVFinder`**, optional **`fpocket`**, and a built-in geometric cavity detector that automatically ranks cavities by volume and **Ligand Fit (%)**.
- **Steps**:
  1. Load `4uwh.pdb` and `ligand.pdb` and prepare inputs.
  2. In **2. Search Space**, choose `Automatic`, select backend `auto` (or `pykvfinder` / `fpocket` / `builtin`), and click **Detect Binding Pockets**.
  3. Review the pocket table (rank, volume, center, recommended box, and ligand fit score), pick the top pocket, and run docking.
  - CLI preview:
    ```bash
    carbondock-cli detect-pockets Doc/Tutorials/I_Simple_Docking/4.Box_Auto/4uwh.pdb --ligand Doc/Tutorials/I_Simple_Docking/4.Box_Auto/ligand.pdb
    ```

---

## Tutorial II: Off-Target Selectivity Docking (`II_Off-Target_Docking/`)
- **Files**: `4uwh.pdb` (Target, Vps34), `3apf.pdb` (Off-Target, PI3Kγ), `sar405.pdb` (Ligand).
- **Steps**:
  1. Set Mode to `Off-Target` in **1. Project & Inputs**.
  2. Load `4uwh.pdb` as **Target Receptor**, `3apf.pdb` as **Off-Target Receptor**, and `sar405.pdb` as **Ligand**, then click **Prepare Inputs**.
  3. Configure both Target and Off-Target search spaces in **2. Search Space**.
  4. Run docking and review the **Selectivity** ratio ($K_{i,\text{off-target}} / K_{i,\text{target}}$) in **Results & PLIP → Ligand Series Ranking**.

---

## Tutorial III: Score-Only Evaluation (`III_Scoring/`)
- **Files**: `hFTase.pdb`, `hFTase_W102T.pdb`, `FPP_CVLS.pdb`, `GGPP_CVLS.pdb` (and background paper PDF).
- **Steps**:
  1. Choose Mode `Score Only` in **1. Project & Inputs**.
  2. Load wild-type `hFTase.pdb` (or mutant `hFTase_W102T.pdb`) and ligand `FPP_CVLS.pdb` / `GGPP_CVLS.pdb` without moving their bound coordinates.
  3. Run scoring to evaluate in-place binding affinity without conformational search.

---

## Tutorial IV: Search Space & Pocket Sizing (`IV_Box_Builder/`)
- **Files**: `4uwh.pdb`, `ligand.pdb`.
- **Steps**:
  1. Inspect optimal ligand-derived box size ($R_g$-based) from the CLI or GUI Search Space tab:
     ```bash
     carbondock-cli inspect Doc/Tutorials/IV_Box_Builder/ligand.pdb
     carbondock-cli detect-pockets Doc/Tutorials/IV_Box_Builder/4uwh.pdb --ligand Doc/Tutorials/IV_Box_Builder/ligand.pdb
     ```
  2. Verify how box size adapts automatically for single ligands (`per_ligand`) vs. ligand series (`largest_ligand` or `fixed`).

---

## Tutorial V: Additional Tutorials (`V_Additional_Tutorials/`)

### 5.1 Multi-Chain Complexes (`1.In_unity_strength/`)
- **Files**: `6w63.pdb`, `ligand.pdb`, `complex.pdb`.
- Demonstrates receptor preparation across multi-chain assemblies and hetero-site selection.

### 5.2 Allosteric Site & Multi-Ligand `.mol2` Screening (`2.Docking_to_allosteric_binding_sites/`)
- **Files**: `rec.pdb`, `lig1.mol2`, `lig2.mol2`.
- Load `rec.pdb` and both `lig1.mol2` + `lig2.mol2` in `Batch` mode; CarbonDock handles uppercase SYBYL atom elements (`CL`/`BR`) and filters lipophilic/MW properties cleanly.

### 5.3 Customized AutoDock4 Parameter File (`3.Input_a_customized_AD4_parameter_file/`)
- **Files**: `rec.pdb`, `lig.pdbqt`, `AD4_customized.dat`, `complex.pdb`.
- Select **AutoDock4** in **1. Project & Inputs**, attach `AD4_customized.dat` as the custom parameter file, and run AutoGrid4 + AutoDock4.
