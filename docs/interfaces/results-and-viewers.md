---
icon: lucide/microscope
---

# Results, Viewers & Settings

Step 8 **Results Analysis** is identical in Basic Mode (Screen 3) and Advanced Mode (Step 8), organized into four dedicated tabs.

---

## Step 8 Tabs

### 1. Docking & Poses
![4ASD VEGFR-2 results view](../images/workbench_results_3d_2d.png)

- **Ranking & Pose Table:** Live switching between **ECR**, **Mean Rank**, and **Z-Score** without re-docking. Shows engine scores, GNINA columns (`CNN Score`, `CNN Affinity`, `CNN_VS`, `Intramol`), `Score Ki*`, `cLE`/`cLLE`/`cBEI`/`cSEI`, `QED`, `Ref RMSD (Å)`, and **Pose Audit** badge.
- **Lower Detail Split:** **`Poses`** sits beside **`Interactions`** (`PLIP`, `ProLIF`, or reconciled `Consensus`) and **`6-Dim Evidence`**.
- **Honest Labels:** Cross-engine `RMSD ≤ 2.0 Å` is reported as **High Pose Agreement** (never "High Confidence"). Docking scores are computational estimates, not experimental binding affinities.
- **PyMOL Actions:** Open Pose, **Align Ref**, and **Overlay Engines** (consensus mode).

### 2. ADMET & Developability
![ADMET and Developability panel](../images/admet_developability.png)

- Top **Developability Card** (`QED`, `Fsp³`, `Strain`, `PAINS/Brenk`, `Run ADMET`, `Save SVGs…`, `Export ADMET…`) and KPI strip (`Profiled`, `BBB+`, `HIA+`, `High-Risk`, `OOD`, basis).
- **Sub-tabs:** **ADMET Endpoints (12)** (category filter, editable flagging cutoffs, double-click review notes, CSV/XLSX export) and **Physicochemical & Drug-Likeness Rules** (Lipinski, Veber, Ghose, Egan, Pfizer 3/75, GSK 4/400, Abbott F, ESOL logS, BOILED-Egg zone).
- **Bottom Charts:** Resizable **BOILED-Egg Permeability Map** and **Oral Bioavailability Radar** synced to the active ligand. Uses optional **ADMET-AI** when installed, or built-in **RDKit empirical fallback**.

### 3. SAR & MedChem
![SAR and MedChem dark theme](../images/sar_medchem_dark.png)

- **Charts & Distributions:** 2×2 resizable HiDPI SVG plots with favorable-zone shading and **Good vs. Caution** guides.
- **Interaction Fingerprint (IFP):** Full-series filterable residue contact matrix.
- **MedChem Analytics:** **Pareto MPO**, **Activity Cliffs & MMPs**, **R-Group Series**, and editable **Experimental Assays** (`IC50`/`Ki` → separate `eLE` / `eLLE`).

### 4. Exports & Reproducibility

Checkbox export selector for the **4-sheet Excel workbook (`.xlsx`)**, interactive **HTML report**, **IFP SVG heatmap**, **`.pml` figures**, **`.carbondock.zip` reproducibility bundle**, **ADMET CSV/XLSX**, and **`citations.txt` / BibTeX** (always including CarbonDock itself alongside the used tool papers).

---

## Persistent 3D+2D Inspector

Docked inside Advanced Mode (`Right`, `Left`, `Bottom`, or `Float` — independently closable and resizable) and synced to every table via `SelectionStore`:

- **Step 3 (Receptor):** 3D protein + 1-letter sequence viewer with gap/pocket highlights.
- **Steps 4–5 (Ligands / Prep):** 3D conformer + 2D Kekulé structure.
- **Step 6 (Pocket & Box):** 3D box + co-crystal + draggable 2D pocket diagram.
- **Step 8 (Results):** Labeled 3D pose (`3Dmol.js`, bundled locally) + organic 2D interaction diagram (vector SVG export).
- **Open 3D in Browser:** Serves the scene temporarily on loopback `127.0.0.1` for Chromium/Brave WebGL compatibility.
- **Unified Image Viewer:** Every chart and 2D diagram opens with vector SVG zoom, pan, clipboard copy, and PNG/SVG save.

## Tables, Activity Log & Settings

- **Adaptive Table Columns:** Every table sizes columns to fit content (horizontal scroll when narrow) and expands all visible columns **equally** when the window is wider, while preserving manual column drags.
- **Activity Log Drawer:** Bottom `32px` summary bar expanding into a dark monospace console with per-tool source chips (`App`, `Vina`, `Smina`, `GNINA`, `AutoDock4`, `RDKit / Prep`, `PDB2PQR / PDBFixer`, `Pockets`, `PLIP / ProLIF`), severity filters, live search, `Full Page`, and `.log` export.
- **Global Default Settings (8 categories):** `General & Project`, `Receptor Prep`, `Ligand Prep & Filters`, `Pocket & Search Box`, `Docking Engines`, `Consensus & Batch`, **`Interactions`** (PLIP + ProLIF preset, vicinity cutoff, count, implicit H), and **`ADMET`** (backend `auto`/`admet-ai`/`rdkit`, cache, timeout, toxicity/solubility cutoffs). Applies to **new** projects only; per-project overrides live in each step's collapsible **Step Settings**.
