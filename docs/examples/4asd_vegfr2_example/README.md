---
icon: lucide/flask-conical
---

# Example Run: `4ASD` VEGFR-2 Kinase (Sorafenib Redock + 6 Approved Inhibitors)

This folder holds a complete, offline-reproducible **AutoDock Vina** run on human VEGFR-2 kinase (`PDB: 4ASD`, DFG-out conformation; McTigue et al. 2012) with its co-crystallized inhibitor **sorafenib (`BAX`)** and five other clinically approved VEGFR-2 inhibitors using the `v1.4.0` optimized settings: `exhaustiveness = 8` (adaptive scaling up to `16` for `7–10` rotatable bonds), `num_poses = 9`, `seed = 42`, `pH = 7.4` (`PDB2PQR + PROPKA`: `HID=8`, `HIE=2`), heavy-atom-tethered in-pocket `MMFF94s` (`ε=4r`) refinement (`≤ 0.20 Å`), PLIP top pose, live `PoseBusters`, and 5-layer Pose Audit.

## Reproduce It

**CLI:**
```bash
carbondock-cli run docs/examples/4asd_vegfr2_example/workflow.json
```

**GUI:**
1. Launch `carbondock` and load [`4asd.pdb`](4asd.pdb) as the receptor.
2. Add [`vegfr2_inhibitors.smi`](vegfr2_inhibitors.smi) as ligands.
3. Select **Co-Crystal Ligand `A:BAX:1500`** (sorafenib) and extract it as the redocking reference.
4. Pick **Balanced** (or **Protocol-Validated** once Redock Gate passes to enable adaptive exhaustiveness and `≤ 0.20 Å` tethered `MMFF94s` refinement automatically) and click **Run Autopilot**.

## Real Output (`summary.csv`)

Total CPU wall-clock time (receptor prep, 6-ligand prep, adaptive-exhaustiveness Vina docking, in-pocket `MMFF94s` refinement, PLIP profiling, live `PoseBusters`, and 5-layer Pose Audit): **346 s**.

| Ligand | Type | Vina (`kcal/mol`) | `Ref RMSD` (`Å`) | `cLE` | `cLLE` | `cBEI` | `cSEI` | `QED` | H-Bonds | Total PLIP | `MMFF94s` Strain (`kcal/mol`) | `PoseBusters` | Pose Audit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `sorafenib_BAX` *(co-crystal)* | Type II | -10.96 | **0.72** | 0.343 | 2.484 | 17.29 | 8.70 | 0.461 | 4 | 14 | 5.92 | pass | Evidence Consistent |
| `lenvatinib` | Type II | -9.84 | — | 0.328 | 3.141 | 16.90 | 6.24 | 0.549 | 5 | 13 | 5.20 | pass | Evidence Consistent |
| `axitinib` | Type I/II | -9.57 | — | 0.342 | 2.376 | 18.15 | 9.93 | 0.524 | 3 | 12 | 4.28 | pass | Evidence Consistent |
| `pazopanib` | Type I | -9.40 | — | 0.303 | 3.751 | 15.75 | 5.79 | 0.492 | 5 | 10 | 7.64 | pass | Evidence Consistent |
| `cabozantinib` | Type II | -9.27 | — | 0.251 | 1.255 | 13.55 | 6.88 | 0.308 | 1 | 7 | 17.59 | pass | Review Required |
| `sunitinib` | Type I | -8.17 | — | 0.282 | 4.029 | 15.03 | 7.12 | 0.491 | 3 | 10 | 1.93 | pass | Evidence Consistent |

## MedChem / CompChem Perspective

1. **Co-crystal Redock Gate passed at `0.72 Å` RMSD:** Top-ranked `sorafenib_BAX` (`-10.96 kcal/mol`) reproduces the experimental crystal binding mode tightly (`0.72 Å` heavy-atom RMSD, `PoseBusters: pass`, `5.92 kcal/mol` strain, `Evidence Consistent`) and recovers the hallmark VEGFR-2 DFG-out interactions detected by PLIP:
   - **Hinge H-bond:** `CYS919` (`3.34 Å`)
   - **αC-helix bidentate urea H-bonds:** `GLU885` (`2.97 Å` and `3.28 Å`)
   - **DFG-out backbone H-bond:** `ASP1046` (`2.72 Å`)
   - **Halogen bond:** `VAL899` (`3.84 Å`)
   - **Hydrophobic pocket contacts:** `VAL848`, `ALA866`, `LYS868`, `LEU889`, `VAL916`, `LEU1035`, `ASP1046`, `PHE1047` (×2)
2. **Receptor conformation matters:** `4ASD` is crystallized in the inactive **DFG-out** conformation. The Type II DFG-out binders **sorafenib** (`-10.96 kcal/mol`) and **lenvatinib** (`-9.84 kcal/mol`) rank #1 and #2, whereas **sunitinib** (a classic Type I DFG-in inhibitor) ranks last (`-8.17 kcal/mol`).
3. **Why in-pocket `MMFF94s` refinement helps:** Tethered in-pocket relaxation (`ε=4r`, `≤ 0.20 Å` heavy-atom drift) with untampered native Vina scores lowers tethered `MMFF94s` conformational strain across every inhibitor — moving **5 of 6** ligands to **`Evidence Consistent`** (`sorafenib_BAX` `5.92`, `lenvatinib` `5.20`, `axitinib` `4.28`, `pazopanib` `7.64`, `sunitinib` `1.93 kcal/mol`) while keeping **6/6** passing live `PoseBusters` and bond-order checks.
4. **Why efficiency and QA flags still add context:** Raw score favors the largest ligands, while `cLE` highlights **sorafenib** (`0.343`) and **axitinib** (`0.342`), and `cLLE` highlights lower-lipophilicity inhibitors (`sunitinib`, `cLogP = 1.96`; `pazopanib`, `cLogP = 3.14`). Meanwhile, `cabozantinib` (`8` rotatable bonds, adaptive `exhaustiveness = 16`) is still flagged **`Review Required`** for elevated conformational strain (`17.6 kcal/mol`) — illustrating why CarbonDock surfaces strain warnings instead of silently discarding or trusting poses.

*(All `cLE`, `cLLE`, `cBEI`, `cSEI`, and `Score Ki*` values are computational docking-derived metrics — never experimental binding affinities.)*

## Exported 2D Interaction Diagram (`sorafenib_BAX` Pose 1)

![Sorafenib BAX Pose 1 2D interaction diagram in 4ASD](interaction_2d.svg)

## Files in This Folder
- [`4asd.pdb`](4asd.pdb) — human VEGFR-2 kinase receptor (DFG-out, co-crystal ligand `A:BAX:1500`).
- [`vegfr2_inhibitors.smi`](vegfr2_inhibitors.smi) — SMILES for the 6 clinically approved VEGFR-2 inhibitors.
- [`workflow.json`](workflow.json) — headless CLI workflow definition (`v1.4.0` optimized parameters).
- [`summary.csv`](summary.csv) — raw results table from the run above.
- [`interaction_2d.svg`](interaction_2d.svg) — vector SVG exported directly from CarbonDock's 2D interaction view.
