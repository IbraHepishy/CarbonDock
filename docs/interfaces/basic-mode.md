---
icon: lucide/sparkles
---

# Basic Mode (Autopilot)

Basic Mode provides a calm, **3-screen guided workflow** over the exact same pipeline, `.cdock` store, and validation rules used by the Advanced Workbench and `carbondock-cli`.

## Start Lobby

Every launch opens the **Start Lobby**:

- **Top Mode Selector:** Switch between **Basic (Autopilot)** and **Advanced (Workbench)**; your last choice is remembered.
- **New / Open Project:** Create a project folder (`project.carbondock.json` + `<project>.cdock`) or open an existing campaign.
- **Recent Projects:** Searchable history with timestamps and target metadata.
- **Guided Example Strip:** Click **Launch Walkthrough** to open the bundled **`4ASD` VEGFR-2** kinase example offline (receptor, `BAX` co-crystal pocket, and 6 approved VEGFR-2 inhibitors).

Switch between **Basic** and **Advanced** anytime from the top header bar without losing loaded structures, boxes, or results.

---

## Screen 1: Setup & Preset

![Basic Autopilot setup screen](../images/basic_autopilot.png)

1. **Receptor:** Load a local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` file, or fetch by 4-letter **RCSB PDB ID** or **UniProt ID** (AlphaFold DB v6 with pLDDT warnings). When a co-crystal ligand exists, CarbonDock centers the box on it and resolves RCSB CCD chemical names asynchronously.
2. **Ligands:** Drop/browse ligand files (`.sdf`, `.mol`, `.mol2`, `.smi`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`) or use **Paste SMILES**. A live RDKit 2D thumbnail previews `MW`, `logP`, and `QED`.
3. **Binding Pocket:** Defaults to the co-crystal ligand (or **Auto-Pocket** on apo structures). Choose explicitly whether to add the co-crystal ligand for redocking validation.
4. **Docking Preset:**

| Preset | Engine(s) | Exhaustiveness | Poses | Adaptive / Refine | PLIP |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **`Quick Screen`** | Vina (single) | `4` | `5` | Off / Off | Off |
| **`Balanced`** *(default)* | Consensus when ≥ 2 engines | `8` | `9` | Off / Off | Top `3` |
| **`Protocol-Validated`** | Consensus when ≥ 2 engines | `16` | `9` | On / On (`≤ 0.20 Å`) | Top `3` |

> **`Protocol-Validated` unlock rule:** Remains locked until a co-crystal redocking run passes **`RMSD ≤ 2.0 Å`**. Note that `Protocol-Validated` does **not** enable pooled GNINA CNN reranking (`cnn_rescore_pooled = False`); toggle that in [Advanced Mode](advanced-mode.md) Step 2 or Settings if desired.

The right-hand **Run Summary** displays exact resolved parameters and readiness badges. Click **Run Autopilot** to start.

---

## Screen 2: Run Autopilot

- **Left:** Live 4-stage pipeline checklist (Prep, Dock, Audit, PLIP) with progress bar, elapsed timer, and **Cancel**.
- **Right:** Read-only mirror of your resolved receptor, ligand count, preset, and protocol parameters.

---

## Screen 3: Results & Evidence

Opens the exact same 4-tab [Results Analysis](results-and-viewers.md) view used in Advanced Mode (`Docking & Poses`, `ADMET & Developability`, `SAR & MedChem`, `Exports & Reproducibility`).

- **Toggleable 3D & 2D Views:** Start collapsed to keep tables wide. Click **Show 3D View** for `3Dmol.js` or **2D View** for the organic interaction diagram.
- **Next step:** Try [Tutorial 1 — Basic Autopilot (`4ASD` VEGFR-2)](../tutorials/01_basic_autopilot.md).
