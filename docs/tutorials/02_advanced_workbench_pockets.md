---
icon: lucide/crosshair
---

# Tutorial 2: Advanced Workbench and Pocket Modes

**Mode:** Advanced 8-Step Workbench &nbsp;·&nbsp; **Datasets:** `hFTase.pdb`, `L-778_123.pdb`, `4uwh.pdb` &nbsp;·&nbsp; **Time:** ~10 min

**Goal:** Curate a zinc metalloprotein, inspect pocket-proximity receptor health, and compare all 4 binding pocket modes.

## Part A: Zinc Metalloprotein (`hFTase.pdb`)

1. Switch to **Advanced** and create a new project (**Step 1**).
2. In **Step 2**, enable **AutoDock4 / AutoDock4Zn** (or **AutoDock Vina** for comparison) and set `CPU` threads.
3. In **Step 3**, load `docs/tutorials/datasets/hFTase.pdb`:
   - Keep the catalytic **ZN** ion checked and verify its partial charge.
   - Check the **Pocket-Proximity Health Banner** (`≤ 8 Å` recommends PDBFixer repair; `> 15 Å` is distal/safe to ignore).
4. In **Step 4**, add `docs/tutorials/datasets/L-778_123.pdb`.
5. In **Step 5**, run **Prepare All** and inspect the **Titration & PROPKA Log** panel (`HID`/`HIE`/`HIP`, `pI`, borderline residues).

## Part B: Compare All 4 Pocket Modes (`4uwh.pdb`)

In **Step 6**, load `docs/tutorials/datasets/4uwh.pdb` and try each box mode:

1. **Auto / Pocket Detection:** Runs **Consensus (`pyKVFinder` + `fpocket`)** when both exist (or `P2Rank` with Java 11+).
2. **Co-Crystal Hetero:** Select `A:JXM:1876` (Feinstein–Brylinski `[22, 30] Å` box floor).
3. **Residue Picker:** Enter `Chain:ResName:Number` selections with live validation.
4. **Custom Box:** Manually tune center `(X, Y, Z)` and size `(X, Y, Z)`.

Inspect the cyan box in the persistent **3D+2D Inspector** (`Right`/`Left`/`Bottom`/`Float`).

## Part C: Dock & Verify

Run **Step 7** (`Start Docking`) and confirm in **Step 8** that poses preserve bond orders, `ZN` coordination displays in 3D, and **Pose Audit** completes cleanly.

## Equivalent CLI Inspection

```bash
carbondock-cli inspect docs/tutorials/datasets/hFTase.pdb
carbondock-cli detect-pockets docs/tutorials/datasets/4uwh.pdb --ligand docs/tutorials/datasets/sar405.pdb
```
