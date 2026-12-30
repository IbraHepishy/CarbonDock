# Example Run: `4ASD` VEGFR-2 Kinase (Sorafenib Redock + 6 Approved Inhibitors)

This folder holds a complete, offline-reproducible **AutoDock Vina** benchmark run on human VEGFR-2 kinase (`PDB: 4ASD`, DFG-out conformation; McTigue et al. 2012) with its co-crystallized inhibitor **sorafenib (`BAX`)** and five other clinically approved VEGFR-2 inhibitors (`exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, `pH = 7.4`, PLIP top pose, 5-layer Pose Audit).

## Reproduce It

**CLI:**
```bash
carbondock-cli run docs/examples/4asd_vegfr2_example/workflow.json
```

**GUI:**
1. Launch `carbondock` and load [`4asd.pdb`](4asd.pdb) as the receptor.
2. Add [`vegfr2_inhibitors.smi`](vegfr2_inhibitors.smi) as ligands.
3. Select **Co-Crystal Ligand `A:BAX:1500`** (sorafenib) and extract it as the redocking reference.
4. Pick **Balanced** (`exhaustiveness = 8`, `num_poses = 9`, `seed = 42`) and click **Run Autopilot**.

## Real Output (`summary.csv`)

Total CPU wall-clock time (receptor prep, 6-ligand prep, docking, PLIP profiling, and Pose Audit): **186 s**.

| Ligand | Type | Vina (`kcal/mol`) | `Ref RMSD` (`Å`) | `cLE` | `cLLE` | `cBEI` | `cSEI` | `QED` | H-Bonds | Total PLIP | `MMFF94s` Strain (`kcal/mol`) | Pose Audit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `sorafenib_BAX` *(co-crystal)* | Type II | -10.99 | **0.51** | 0.343 | 2.506 | 17.33 | 8.72 | 0.461 | 4 | 14 | 11.22 | Review Required |
| `cabozantinib` | Type II | -10.24 | — | 0.277 | 1.969 | 14.97 | 7.60 | 0.308 | 5 | 15 | 20.15 | Review Required |
| `axitinib` | Type I/II | -9.67 | — | 0.345 | 2.450 | 18.34 | 10.03 | 0.524 | 3 | 9 | 8.34 | Evidence Consistent |
| `pazopanib` | Type I | -9.50 | — | 0.306 | 3.825 | 15.92 | 5.85 | 0.492 | 5 | 11 | 11.08 | Review Required |
| `lenvatinib` | Type II | -9.14 | — | 0.305 | 2.630 | 15.70 | 5.80 | 0.549 | 1 | 13 | 14.05 | Review Required |
| `sunitinib` | Type I | -8.41 | — | 0.290 | 4.202 | 15.46 | 7.32 | 0.491 | 2 | 9 | 30.58 | Review Required |

## MedChem / CompChem Perspective

1. **Co-crystal Redock Gate passed at `0.51 Å` RMSD:** Top-ranked `sorafenib_BAX` (`-10.99 kcal/mol`) reproduces the experimental crystal binding mode tightly (`0.51 Å` heavy-atom RMSD) and recovers every hallmark VEGFR-2 DFG-out interaction detected by PLIP:
   - **Hinge H-bond:** `CYS919` (`3.38 Å`)
   - **αC-helix bidentate urea H-bonds:** `GLU885` (`2.82 Å` and `3.36 Å`)
   - **DFG-out backbone H-bond:** `ASP1046` (`2.80 Å`)
   - **Halogen bond:** `ILE1044` (`3.11 Å`)
   - **Hydrophobic pocket contacts:** `VAL848`, `ALA866`, `GLU885`, `LEU889`, `VAL916`, `LEU1035`, `PHE1047`
2. **Receptor conformation matters:** `4ASD` is crystallized in the inactive **DFG-out** conformation. The Type II DFG-out binders **sorafenib** (`-10.99 kcal/mol`) and **cabozantinib** (`-10.24 kcal/mol`) rank #1 and #2, whereas **sunitinib** (a classic Type I DFG-in inhibitor) ranks last (`-8.41 kcal/mol`) with high internal `MMFF94s` strain (`30.6 kcal/mol`).
3. **Why efficiency metrics add context:** Raw score favors the largest ligands (`cabozantinib`, MW `501.5`; `sorafenib`, MW `464.8`). Looking at `cLE` highlights **axitinib** (`0.345`) alongside sorafenib (`0.343`), while `cLLE` highlights lower-lipophilicity inhibitors (`pazopanib`, `cLogP = 3.14`; `sunitinib`, `cLogP = 1.96`) compared with the more lipophilic Type II scaffolds (`cLogP ≈ 5.5`).
4. **Honest strain caveats:** Notice that gas-phase `MMFF94s` strain (`bound − freely relaxed`) slightly exceeds the default `10 kcal/mol` warning cutoff on `sorafenib_BAX` (`11.2 kcal/mol`) even though it matches the crystal pose to `0.51 Å` — because free gas-phase minimization folds extended urea-linked Type II inhibitors. That is why CarbonDock flags these as `Review Required` rather than auto-rejecting them as `QC Failed`.

*(All `cLE`, `cLLE`, `cBEI`, `cSEI`, and `Score Ki*` values are computational docking-derived metrics — never experimental binding affinities.)*

## Exported 2D Interaction Diagram (`sorafenib_BAX` Pose 1)

![Sorafenib BAX Pose 1 2D interaction diagram in 4ASD](interaction_2d.svg)

## Files in This Folder
- [`4asd.pdb`](4asd.pdb) — human VEGFR-2 kinase receptor (DFG-out, co-crystal ligand `A:BAX:1500`).
- [`vegfr2_inhibitors.smi`](vegfr2_inhibitors.smi) — SMILES for the 6 clinically approved VEGFR-2 inhibitors.
- [`workflow.json`](workflow.json) — headless CLI workflow definition.
- [`summary.csv`](summary.csv) — raw results table from the run above.
- [`interaction_2d.svg`](interaction_2d.svg) — vector SVG exported directly from CarbonDock's 2D interaction view.
