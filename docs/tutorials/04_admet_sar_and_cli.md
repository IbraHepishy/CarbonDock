---
icon: lucide/activity
---

# Tutorial 4: ADMET, SAR and Reproducible CLI

**Mode:** Step 8 + CLI &nbsp;·&nbsp; **Dataset:** `sample_series.smi` / `4ASD` results &nbsp;·&nbsp; **Time:** ~8 min

**Goal:** Run ADMET and drug-likeness profiling, analyze SAR charts and assays, and verify a SHA-256 `.carbondock.zip` bundle.

## 1. ADMET & Developability (Step 8, Tab 2)

1. Open any completed project (e.g., `4ASD`).
2. Click **Run ADMET** (`auto` uses **ADMET-AI** if installed, else the built-in **RDKit empirical fallback**; configure backend, cache, timeout, and cutoffs in **Settings → ADMET**).
3. Inspect **ADMET Endpoints (12)**, **Physicochemical & Drug-Likeness Rules**, **BOILED-Egg**, and **Oral Bioavailability Radar**. Double-click **Review Notes** to annotate hits and export CSV/XLSX or SVGs.

## 2. SAR & MedChem (Step 8, Tab 3)

- **Charts & Distributions:** Resize any of the 2×2 HiDPI SVG plots or click to open the zoomable viewer.
- **Interaction Fingerprint (IFP):** Filter conserved contacts across the full docked series.
- **MedChem Analytics:** Explore **Pareto MPO**, **Activity Cliffs**, **R-Groups**, and import experimental `IC50`/`Ki` CSV tables (`eLE` and `eLLE` stay strictly separate from docking scores).

## 3. Headless CLI & Reproducibility Bundle

```bash
# Inspect receptor chains, metals, and pocket-proximity health
carbondock-cli inspect docs/tutorials/datasets/4uwh.pdb

# Run ADMET predictions (RDKit fallback if admet-ai is absent)
carbondock-cli admet ./runs/4ASD_VEGFR2_Example/project.carbondock.json

# Create and verify a SHA-256 reproducibility bundle
carbondock-cli bundle ./runs/4ASD_VEGFR2_Example/project.carbondock.json --out 4asd.carbondock.zip
carbondock-cli reproduce 4asd.carbondock.zip --verify-only
```

Each bundle includes `project.carbondock.json`, `.cdock`, `methods.txt`, `citations.txt`, `citations.bib`, `results/ranking.csv`, structures, tool versions, seeds, and SHA-256 checksums.
