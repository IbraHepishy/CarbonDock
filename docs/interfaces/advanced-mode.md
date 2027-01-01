---
icon: lucide/sliders-horizontal
---

# Advanced Mode (8-Step Workbench)

The Advanced Workbench exposes full medicinal and computational chemistry controls across an 8-stage horizontal `StepperRail`, paired with a persistent [3D+2D inspector](results-and-viewers.md#persistent-3d2d-inspector) and filterable Activity Log drawer.

---

## Step 1: Project

Create a new project folder (`project.carbondock.json` v1.1, `<project>.cdock` SQLite 3 store, `input/`, `results/`), open an existing `.cdock`/JSON file, or pick from Recent Projects.

## Step 2: Engines & Consensus

- **Engines:** Select 1 (Single mode) or 2+ (Consensus mode):
  - **AutoDock Vina** (default)
  - **Smina** (`vinardo` default, `vina`, or custom scoring)
  - **GNINA** (CNN model selector: `default`, `fast`, `crossdock_default2018`, `dense`; `Force CPU --no_gpu`)
  - **AutoDock4 / AutoDock4Zn** (requires `autodock4` + `autogrid4`; parallel LGA runs via `ad4.cpu` sharing one AutoGrid4 map set)
- **Defaults:** `exhaustiveness = 8`, `num_poses = 9`, `seed = 42`, `ad4_runs = 20`, CPU capped at `min(8, host CPUs)`.
- **Consensus (2+ engines):** Live method (`ECR` default, `Mean Rank`, `Z-Score`), `ECR sigma`, and `Pose Agreement RMSD cutoff` (`2.0 Å`).
- **Opt-in precision controls (Step 2 Settings & Global Settings, off by default):**
  - `adaptive_exhaustiveness`: scales exhaustiveness (`16` for 7–10 torsions, `24–32` for >10).
  - `refine_poses`: tethered `≤ 0.20 Å` in-pocket `MMFF94s` (`ε = 4r`) relaxation with steric clash guard (native docking scores preserved).
  - `cnn_rescore_pooled`: cross-engine GNINA CNN rescoring with `10.0 kcal/mol` strain gate (auto-disabled if GNINA is absent).

## Step 3: Receptor

- Load local `.pdb`/`.ent`/`.cif`/`.mmcif`/`.pdbqt` via `Gemmi`, fetch **RCSB PDB ID**, or fetch **AlphaFold DB v6** by UniProt ID (flags low pLDDT regions). Optional off-target receptor enables selectivity scoring.
- **Curation:** Filter chains, retain/drop biological cofactors, set individual metal-ion charges, keep crystallographic waters within a distance cutoff (`4.5 Å` default), and click **Redock Co-Crystal** to extract the bound ligand as RMSD reference.
- **Pocket-Proximity Health Banner:** Classifies missing atoms, altlocs, and chain breaks by distance to the binding site (`≤ 8 Å` repair recommended, `8–15 Å` warning, `> 15 Å` distal/safe to ignore).
- **Selective PDBFixer Repair:** Checkbox dialog for missing heavy atoms, non-standard residues, altlocs, and optional internal loops (**unchecked** by default). Writes one clean `*_repaired.pdb` without stacking `_repaired` suffixes.

## Step 4: Ligands

- Add files or folders (`.sdf`, `.sd`, `.mol`, `.mol2`, `.smi`, `.csv`/`.tsv`, `.pdb`, `.pdbqt`, `.xyz`, `.cml`). Macromolecular/protein inputs are rejected automatically.
- **Paste SMILES Drawer:** Tolerates CSV/TSV/whitespace `SMILES [name]` with live RDKit validation, deduplication, chiral warnings, and optional stereoisomer enumeration (off by default; max `4`).
- **Descriptors & Renaming:** Computes `MW`, `cLogP`, `HBD`/`HBA`, `TPSA`, `RotBonds`, `QED`, `Fsp³`, `PAINS`/`Brenk`, unspecified chiral centers, and Morgan Tanimoto vs. reference. Inline rename propagates to tables, reports, ADMET, and SAR charts.

## Step 5: Preparation & QC

- **Receptor Prep:** Altloc resolution, curation, **PDB2PQR + PROPKA** (`AMBER`, target pH; Open Babel fallback), and **Meeko** `mk_prepare_receptor` (or Open Babel `-xr`).
- **Titration & PROPKA Log Panel:** Displays predicted `pKa`, `model-pKa`, `ΔpKa`, folded `pI`, histidine tautomers (`HID`/`HIE`/`HIP`), non-canonical states (`ASH`/`GLH`/`CYM`/`LYN`/`TYM`), borderline residues (`|pKa − pH| ≤ 1.0`), warning count, **View Full Log…**, and **Export CSV**.
- **Ligand Prep:** Salt stripping, tautomer canonicalization, `Dimorphite-DL` pH protonation (`auto` default; else Open Babel), multi-conformer `ETKDGv3` + `MMFF94s` (`ε = 4r`) embedding with heavy-atom-locked H-relaxation, and **Meeko** PDBQT export.
- Persists the **8-level molecular identity lineage** inside `.cdock`.

## Step 6: Pocket & Search Box

![Pocket and search box 3D+2D](../images/pocket_3d_2d.png)

Four box modes:

1. **Auto / Pocket Detection:** `auto` runs **Consensus (`pyKVFinder` + `fpocket`)** when both exist; also supports `pyKVFinder`, `fpocket`, `P2Rank` (Java 11+), or `builtin`.
2. **Co-Crystal Hetero:** Synced with the Step 3 reference ligand (Feinstein–Brylinski `[22, 30] Å` box floor).
3. **Residue Picker:** `Chain:ResName:Number` selection with live validation.
4. **Custom Box:** Manual center `(X, Y, Z)`, size `(X, Y, Z)`, and spacing (`0.375 Å`).

## Step 7: Run Docking

- Live **Ligand × Engine** status matrix with **Start**, **Cancel**, and **Re-run Failed**.
- **SHA-256 Docking Cache** *(default: on)* reuses unchanged completed jobs instantly.
- Auto-runs bond-order-preserving pose reconstruction (`.sdf` + `CONECT` `.pdb`), RMSD calculation, consensus ranking, **5-Layer Pose Audit**, and optional Top-N PLIP.

Proceed to Step 8 in [Results, Viewers & Settings](results-and-viewers.md).
