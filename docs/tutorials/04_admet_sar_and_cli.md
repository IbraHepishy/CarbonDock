# Tutorial 4 — ADMET, SAR Analytics & Reproducible CLI Workflows

Analyze a docked series in Step 8's **ADMET & Developability**, **SAR & MedChem**, and **Exports & Reproducibility** tabs, then run and verify a reproducible `.carbondock.zip` bundle from the CLI.

---

## 1. ADMET & Developability (Step 8, Tab 2)

- Click **Run ADMET**. If the optional isolated `admet-ai` plugin is installed, CarbonDock runs ML predictions (`basis: ml_prediction`); otherwise it falls back cleanly to **RDKit Empirical** descriptors/heuristics (`basis: rdkit_empirical`), labeled transparently in both the UI and exports.
- Use the category filter to switch between **All 12 endpoints**, Absorption, Distribution, Metabolism, and Toxicity.
- Switch to the **Physicochemical & Rules** sub-table to check Lipinski, Veber, Ghose, Egan, Pfizer 3/75, and GSK 4/400 status.
- Adjust warning thresholds or add inline **Review Notes** (persisted directly inside `.cdock` and included in CSV/XLSX exports).
- Inspect the **BOILED-Egg** (TPSA vs. WLogP) and **Oral Bioavailability Radar** charts below the tables. Click any chart to open the zoomable **`ImageViewerDialog`** to inspect at full resolution or save as `.svg` / `.png`.

---

## 2. SAR & MedChem (Step 8, Tab 3)

The reorganized SAR workspace splits cleanly into 3 full-height sub-tabs:

1. **Charts & Distributions** — Efficiency scatter (`cLE`/`cLLE`), metric correlations, score distributions, and residue hotspot summaries (all clickable to zoom and export).
2. **Interaction Fingerprint (IFP)** — Full-series residue contact matrix loaded automatically from on-disk PLIP/ProLIF reports across every docked ligand.
3. **MedChem Analytics** —
   - **Experimental Assays:** Import `IC50`/`Ki`/`Kd`/`EC50` from CSV/TSV or type values inline. CarbonDock keeps experimental metrics (`eLE`, `eLLE`) strictly separate from docking-derived metrics (`cLE`, `cLLE`, `Score Ki*`).
   - **Pareto MPO:** Multi-parameter ranking balancing potency, `QED`, lipophilicity, and geometry checks.
   - **Activity Cliffs:** Matched similar pairs with large potency jumps (`ΔpActivity` or computational score gap).
   - **R-Group Decomposition:** Auto-MCS or custom core SMARTS substituent table.

---

## 3. Exports, Citations & `.carbondock.zip` Reproducibility Bundles

In **Step 8 → Exports & Reproducibility**:
- Choose exactly which artifacts to write: **4-sheet `.xlsx` workbook** (plus optional `ADMET Predictions` and `Experimental SAR` sheets when populated), **interactive HTML report**, **IFP SVG heatmap**, **ADMET CSV**, raw **CSV** tables, and paper-only **`citations.txt` / BibTeX**.
- Review the auto-generated **Methods** paragraph (reflecting exact versions, parameters, and engines used).
- Export a **`.carbondock.zip` reproducibility bundle** containing manifests, checksums, and inputs.

---

## 4. Headless CLI Batch & Verification

```bash
# Inspect receptor chains, co-crystals, metals, and pocket-proximity health
carbondock-cli inspect docs/tutorials/datasets/4uwh.pdb

# Run ADMET predictions (auto uses admet-ai if installed, else RDKit empirical fallback)
carbondock-cli admet ./runs/4ASD_VEGFR2_Example/project.carbondock.json --out ./admet.csv

# Import experimental assays and print Pareto MPO, Activity Cliffs & R-Groups
carbondock-cli import-assays ./runs/4ASD_VEGFR2_Example/project.carbondock.json assays.csv
carbondock-cli sar ./runs/4ASD_VEGFR2_Example/project.carbondock.json --min-tanimoto 0.4

# Create and verify a SHA-256 reproducibility bundle
carbondock-cli bundle ./runs/4ASD_VEGFR2_Example/project.carbondock.json --out ./4ASD.carbondock.zip
carbondock-cli reproduce ./4ASD.carbondock.zip --verify-only
```

For full CLI flags and `workflow.json` keys, see **[CLI User Guide (`../CLI_GUIDE.md`)](../CLI_GUIDE.md)**.
