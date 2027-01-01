---
icon: lucide/play
---

# Tutorial 1: Basic Autopilot (`4ASD` VEGFR-2)

**Mode:** Basic Autopilot &nbsp;·&nbsp; **Dataset:** Bundled `4asd.pdb` + `vegfr2_inhibitors.smi` &nbsp;·&nbsp; **Time:** ~5 min

**Goal:** Run co-crystal redocking + 6 approved VEGFR-2 inhibitors, pass the Redock Gate, and inspect Pose Audit, 3D pose, and 2D interactions.

## Steps

1. Launch `carbondock` and click **Launch Walkthrough** on the Start Lobby (loads `4ASD`, co-crystal `BAX`, and 6 VEGFR-2 inhibitors).
2. In **Screen 1 — Setup**, confirm:
   - **Receptor:** `4asd.pdb` (Chain `A`, `BAX` name resolved asynchronously).
   - **Pocket:** Centered on co-crystal **`A:BAX:1500`**, with redocking ligand included.
   - **Preset:** Select **`Balanced`** (`exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, PLIP Top 3).
3. Click **Run Autopilot** and monitor the 4-stage checklist (**Screen 2**).
4. In **Screen 3 — Results**:
   - Check Sorafenib (`BAX`) passes the **Redock Gate** (`≤ 2.0 Å` — `0.72 Å` on the reference run).
   - Toggle **Show 3D View** (`3Dmol.js`) and **2D View** (interaction diagram with vector SVG export).
   - Click **Advanced** in the top header anytime to inspect Steps 1–8 without losing state.

## What to Check

- [ ] `BAX` `Ref RMSD ≤ 2.0 Å` and `Pose Audit` passes (`CONECT` bond orders preserved).
- [ ] Key hinge and halogen contacts appear in both 3D and 2D views.
- [ ] `Protocol-Validated` preset unlocks after the passing redock.

## Equivalent CLI Command

From the repository root (writes outputs to `./runs`):

```bash
carbondock-cli run docs/examples/4asd_vegfr2_example/workflow.json
```
