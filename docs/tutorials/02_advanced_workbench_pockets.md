# Tutorial 2 — Advanced Workbench, Receptor Curation & Pocket Modes

Learn the **8-step Advanced Workbench** using a zinc metalloprotein (`hFTase.pdb` + `L-778_123.pdb`) and a holo kinase (`4uwh.pdb`).

---

## Part A — Zinc Metalloprotein Setup (`hFTase.pdb`)

1. **Step 1 (Project):** Choose **Advanced** on the Start Lobby and create a project named `hFTase_Tutorial`.
2. **Step 2 (Engines):** Select **AutoDock Vina** (or **AutoDock4Zn** if `autodock4` and `autogrid4` are installed — CarbonDock bundles `AD4Zn.dat` automatically).
3. **Step 3 (Receptor):** Browse to `docs/tutorials/datasets/hFTase.pdb`.
   - Inspect **Chains**, **Metals** (confirm catalytic `ZN` is retained), **Cofactors**, and **Waters**.
   - Check the **Receptor Health** panel. CarbonDock classifies missing sidechain/backbone atoms and chain breaks by distance to the binding site (`≤ 8 Å` repair recommended vs. `> 15 Å` safe to ignore). If needed, run opt-in **Repair Missing Atoms (PDBFixer)**.
4. **Step 4 (Ligands):** Add `docs/tutorials/datasets/L-778_123.pdb`. Check the right **3D + 2D Inspector** to verify Kekulé bond orders and descriptors.
5. **Step 5 (Prep & QC):** Click **Prepare Inputs**. CarbonDock protonates the receptor via `PDB2PQR`/`PROPKA` (retaining `ZN` without clashing hydrogens) and prepares ligands using `Meeko` (with `Dimorphite-DL` pH protonation when enabled) while preserving authoritative `.sdf` templates.

---

## Part B — Exploring All 4 Binding Pocket Modes (Step 6)

Switch to **Step 6 (Pocket & Box)** to test each pocket strategy:

| Mode | When to Use | Example Setting |
| :--- | :--- | :--- |
| **Co-Crystal Hetero** | Holo PDB with a bound ligand | Load `datasets/4uwh.pdb` → select `A:JXM:1876` |
| **Residues** | Known active-site residues, no bound ligand | Enter key chain/residue IDs (e.g., zinc-coordinating residues on `hFTase`) |
| **Custom Box** | Exact coordinates from literature or external tool | Set `(x, y, z)` center and box dimensions directly |
| **Automatic** | Apo structures or cryptic/allosteric site search | Choose `auto` (`pyKVFinder` + `fpocket` consensus when both exist), `p2rank` (Java 11+ plugin), or `builtin` |

Try automatic pocket detection on `4uwh.pdb` from the terminal:
```bash
carbondock-cli detect-pockets docs/tutorials/datasets/4uwh.pdb \
  --ligand docs/tutorials/datasets/sar405.pdb --backend auto --top 5
```

- Notice how the **Right Molecular Inspector** updates contextually across steps:
  - **Step 3:** 3D protein + interactive sequence viewer
  - **Step 4 / 5:** 3D ligand conformer + 2D Kekulé structure
  - **Step 6:** 3D receptor + search box + co-crystal + residue-only draggable 2D pocket diagram
  - **Step 8:** 3D complex with interaction vectors + atom-linked 2D interaction diagram
- Use the dock/collapse controls to move the inspector to **Right**, **Left**, **Bottom**, or **Float**, or close either sub-panel to free screen space.

---

## Part C — Dock & Verify (Steps 7–8)

1. **Step 7 (Run):** Confirm caching is enabled (re-running unchanged inputs hits the `.cdock` SHA-256 cache) and click **Start Docking**.
2. **Step 8 (Results):** Check pose scores, **Pose Audit**, and **PLIP / ProLIF** interactions (for `hFTase`, inspect metal-coordination records around catalytic `ZN`). Click any 2D diagram to open the zoomable **`ImageViewerDialog`** for SVG/PNG export.
