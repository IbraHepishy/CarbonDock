---
icon: lucide/shield-check
---

# Methodology, Autopilot Presets, Validation Rules & Metrics

This document explains what CarbonDock runs under the hood, why the default parameters were chosen, which checks are configurable, and where each metric comes from in the literature.

---

## 1. Autopilot Presets (`Basic` Mode)

CarbonDock's Basic Autopilot applies a fixed, auditable parameter set from [`core/autopilot.py`](https://github.com/IbraHepishy/CarbonDock/blob/main/src/carbondock/core/autopilot.py) — the same pipeline invoked by the Advanced Workbench and `carbondock-cli`.

| Parameter | `Quick Screen` | `Balanced` (Default) | `Protocol-Validated` |
| :--- | :---: | :---: | :---: |
| **Engine selection** | AutoDock Vina only | Consensus if ≥ 2 engines installed, else Vina | Consensus if ≥ 2 engines installed, else Vina |
| **Exhaustiveness** | `4` | `8` | `16` |
| **Poses per ligand** | `5` | `9` | `9` |
| **Random seed** | `42` | `42` | `42` |
| **AutoDock4 defaults** | `ga_run = 20`, `cpu = min(8, CPUs)`, `seed = 42` | `ga_run = 20`, `cpu = min(8, CPUs)`, `seed = 42` | `ga_run = 20`, `cpu = min(8, CPUs)`, `seed = 42` |
| **Ligand pH (protonation)** | `7.4` | `7.4` | `7.4` |
| **Reuse cached poses** | Yes | Yes | Yes |
| **5-layer Pose Audit** | Yes | Yes | Yes |
| **Automatic PLIP profiling** | Off | Top `3` poses | Top `3` poses |
| **Adaptive exhaustiveness** | Off | Off | On (`> 6` torsions) |
| **In-pocket MMFF94s refinement** | Off | Off | On (`≤ 0.20 Å`) |
| **Unlock condition** | Always available | Always available | Co-crystal redock RMSD ≤ `2.0 Å` |

**Why these defaults?**
- **Exhaustiveness 4 / 8 / 16 & 9 poses:** AutoDock Vina's default is `exhaustiveness = 8` and `num_modes = 9` (Trott & Olson 2010; Eberhardt et al. 2021). Lowering to `4` speeds up initial library triage; raising to `16` provides publication-grade sampling once a protocol has recovered a known crystal binding mode. Default CPU threads are capped at `min(8, host CPUs)` to prevent oversubscription during parallel batch runs.
- **Box sizing around co-crystal ligands:** When a co-crystallized ligand is present, CarbonDock centers the search box on it and sizes it adaptively from ligand radius of gyration (Feinstein & Brylinski 2015, floor `22 Å`, cap `30 Å`). On apo structures without a bound ligand, it falls back to cavity detection (`pyKVFinder` + `fpocket` consensus when both are installed, else single detector or built-in cavity search).
- **Transparent titration at pH 7.4:** Receptor protonation via `PDB2PQR/PROPKA` (with `AMBER` force field) records every predicted `pKa`, folded `pI`, histidine tautomer (`HID`/`HIE`/`HIP`), non-canonical state (`ASH`/`GLH`/`CYM`/`LYN`/`TYM`), and borderline residue (`|pKa − pH| ≤ 1.0`) in Step 5, `Methods`, and `.carbondock.zip` bundles. Ligand protonation uses `Dimorphite-DL` (Ropp et al. 2019) when installed (falling back to Open Babel `-p`).
- **Why `Protocol-Validated` is locked at first:** Higher exhaustiveness does not fix a bad receptor setup, wrong protonation state, or poorly centered box. Requiring a co-crystal redock (`RMSD ≤ 2.0 Å`) before unlocking that preset encourages verifying the setup against an experimental pose first.
- **Fixed seed (`42`):** Makes re-runs reproducible by default. You can randomize or change the seed in Advanced mode or `workflow.json`.

---

## 2. 5-Layer Pose Audit & Validation Rules

Every docked pose is evaluated across five separate checks in [`analysis/pose_audit.py`](https://github.com/IbraHepishy/CarbonDock/blob/main/src/carbondock/analysis/pose_audit.py). Rather than collapsing everything into one opaque score, CarbonDock reports each layer separately and assigns an overall label: **`Evidence Consistent`**, **`Review Required`**, or **`QC Failed`**.

| Layer | What is checked | Current rule / threshold | Result impact | Reference |
| :--- | :--- | :--- | :--- | :--- |
| **1. Chemical Identity** | Bond-order reconstruction from prepared SDF + InChIKey connectivity block (first 14 chars) | Connectivity block must match the prepared input ligand; bond orders mapped onto authoritative template (not inferred from PDBQT alone) | Mismatch → **`QC Failed`**; lost bond orders → **`Review Required`** | Heller et al. (2015) InChI; Eberhardt et al. (2021) |
| **2. Structural Compatibility** | Pose centroid vs. docking box + heavy-atom steric clashes vs. receptor | Centroid inside box (`+2.0 Å` margin); close contact `< 2.0 Å`; severe clash `< 1.8 Å` | Outside box or `≥ 5` severe clashes → **`QC Failed`**; `≥ 1` close contact → **`Review Required`** | Standard rigid-receptor geometry checks |
| **3. Physical Plausibility** | Optional **`PoseBusters`** (`dock` or `mol` config) — bond lengths/angles, planarity, internal clashes, volume overlap | All installed PoseBusters checks pass (marked `skipped` if plugin is not installed) | Any failed check → **`QC Failed`** | Buttenschoen et al. (2024) |
| **4. Conformational Strain** | Bound pose vs. relaxed conformer internal energy via RDKit `MMFF94s (ε = 4r)` | Heavy atoms tethered (`0.05 Å`, `k = 100`) with solvent-screened distance-dependent dielectric (`ε = 4r`) to relax added H/bond quirks, then minimized freely; elevated if `ΔE > 10.0 kcal/mol` | `> 10.0 kcal/mol` → **`Review Required`** | Halgren (1996); Perola & Charifson (2004); Sellers et al. (2017) |
| **5. Binding-Mode Evidence** | Co-crystal redock RMSD, PLIP contact recovery %, and cross-engine pose RMSD | Redock Gate `RMSD ≤ 2.0 Å` (configurable); cross-engine `RMSD ≤ 2.0 Å` labeled **High Pose Agreement** | Redock `> cutoff` → **`Review Required`** | Verdonk et al. (2003); Salentin et al. (2015) |

### Configuring Validation Thresholds
- **Redock Gate / Pose Agreement cutoff:** Adjustable in Step 8 (`RMSD cutoff`, default `2.0 Å`), **Settings → Consensus**, or `workflow.json` (`pose_rmsd_cutoff`).
- **Ligand filtering rules (before docking):** Lipinski, Veber, MW/cLogP/HBD/HBA/TPSA/RotBonds, heavy atoms, and `PAINS`/`Brenk` structural alerts can be customized in **Step 4 → Filter Library…** or `workflow.json` (`filter`).
- **Pocket-proximity receptor health & selective repair:** Missing heavy atoms and chain breaks are classified by distance from the active binding site (`≤ 8 Å` repair recommended with opt-in `PDBFixer`; `8–15 Å` mid-range warning; `> 15 Å` distal note, usually safe to ignore for rigid docking). The `PDBFixer` dialog offers per-fix checkboxes (heavy atoms, non-standard residues, altlocs) and keeps missing-loop building **off** by default so unminimized clashing loops are never grafted silently.

### Tier-Higher Options, Strain Measurement & Agreement Criterion
- **Adaptive exhaustiveness (`batch.adaptive_exhaustiveness`):** Scales Vina/Smina/GNINA `exhaustiveness` for flexible ligands (`16` for `7–10` rotatable bonds, `24–32` for `> 10`). Enabled automatically in `Protocol-Validated`, or manually in Step 2, Settings, `workflow.json` (`adaptive_exhaustiveness`), or `--tier-higher`.
- **In-pocket `MMFF94s` refinement (`batch.refine_poses`, `batch.refine_max_disp`):** Relaxes the top pose per engine in the receptor pocket using `MMFF94s (ε = 4r)` with a heavy-atom tether (default `≤ 0.20 Å`) and steric clash check while leaving native docking scores unchanged. Enabled automatically in `Protocol-Validated`, or manually in Step 2, Settings, `workflow.json` (`refine_poses`), or `--tier-higher`.
- **Pooled GNINA CNN + strain-gated reranking (`consensus.cnn_rescore_pooled`, `consensus.strain_gate_kcal`):** Rescores pooled poses across engines with `gnina --score_only`, adds cross-engine support, and penalizes poses exceeding the strain gate (`10.0 kcal/mol`). Opt-in via Step 2, Settings, `workflow.json` (`cnn_rescore_pooled`), or `--tier-higher`.
- **Benchmark strain comparison:** All benchmark rows use the same `MMFF94s (ε = 4r, 0.05 Å tether)` strain audit. Individual engines and Consensus ECR are evaluated on unrefined poses (`refine_poses = False`); the `Tier-Higher` row first runs `≤ 0.20 Å` in-pocket `MMFF94s` relaxation before auditing strain.
- **High Pose Agreement accuracy criterion:** Unordered pairs of top-1 poses from different engines within `≤ 2.0 Å` heavy-atom RMSD of each other are labeled **High Pose Agreement**. A pair is counted as accurate only when **both** engines' top-1 poses are also `≤ 2.0 Å` from the co-crystal ligand; otherwise it is counted as false consensus.

---

## 3. Scoring & Efficiency Metrics Glossary

Docking scores are **not** experimental binding free energies. Whenever CarbonDock derives an efficiency index from a docking score instead of measured `IC50` / `Ki` / `Kd`, it prefixes the metric with **`c`** (*computational*) and keeps it separate from **`e`** (*experimental*) metrics.

| Column / Metric | Formula | Units / Range | Reference |
| :--- | :--- | :--- | :--- |
| **`Best Affinity`** | Raw empirical docking score (`ΔG_dock`) | `kcal/mol` (more negative is stronger) | Trott & Olson (2010) |
| **`Score Ki*`** | `exp(ΔG_dock / (R · T))` at `T = 298.15 K` | `nM` / `µM` / `mM` *(computational only)* | Thermodynamic conversion of score |
| **`pKi_dock`** | `-ΔG_dock / (ln(10) · R · T)` at `298.15 K` | log units *(computational only)* | — |
| **`cLE`** | `-ΔG_dock / HA` (`HA` = heavy atom count) | `kcal/mol/HA` (rule of thumb `≥ 0.3`) | Hopkins et al. (2004) |
| **`cLLE` (`LipE`)** | `pKi_dock - cLogP` | unitless (higher = less lipophilicity-driven) | Leeson & Springthorpe (2007) |
| **`cBEI`** | `pKi_dock / (MW / 1000)` | `pKi` per kDa | Abad-Zapatero & Metz (2005) |
| **`cSEI`** | `pKi_dock / (TPSA / 100)` | `pKi` per `100 Å²` polar surface area | Abad-Zapatero & Metz (2005) |
| **`eLE` / `eLLE`** | Same definitions using **imported experimental** `IC50`/`Ki`/`Kd` | Separate columns in `SAR & MedChem` | Hopkins et al. (2004); Leeson & Springthorpe (2007) |
| **`ECR Score`** | `Σ (1 / σ) · exp(-rank_e / σ)` over engines `e` (`σ` configurable) | unitless (higher is better) | Palacio-Rodríguez et al. (2019) |
| **`Pose RMSD`** | Mean pairwise heavy-atom RMSD between engines' top poses | `Å` (`≤ 2.0 Å` = High Pose Agreement) | Cross-engine pose consensus |
| **`QED`** | Weighted desirability over MW, logP, HBD, HBA, PSA, RotB, ArRings, alerts | `0` (poor) – `1` (drug-like) | Bickerton et al. (2012) |
| **`PAINS` / `Brenk`** | Substructure alert matching for frequent hitters / reactive motifs | Alert count & names | Baell & Holloway (2010); Brenk et al. (2008) |
| **`BOILED-Egg`** | `TPSA` vs. `cLogP` ellipse zones (`Yolk`: BBB+, `White`: HIA+, outside: Low GI) | Categorical zone | Daina & Zoete (2016) |
| **`ESOL logS`** | `0.16 − 0.63·cLogP − 0.0062·MW + 0.066·RB − 0.74·AP` | `log mol/L` (`≤ −5.0` caution) | Delaney (2004) |
| **`Lipinski / Veber / Ghose / Egan`** | Classic oral drug-likeness envelopes (Ro5, `TPSA ≤ 140 & RB ≤ 10`, MW/logP/HA, `TPSA ≤ 131.6 & cLogP ≤ 5.88`) | Pass / Fail | Lipinski (1997); Veber (2002); Ghose (1999); Egan (2000) |
| **`Pfizer 3/75` & `GSK 4/400`** | Off-target / promiscuity risk rules (`cLogP > 3 & TPSA < 75`; `cLogP > 4 & MW > 400`) | Pass / Fail | Hughes et al. (2008); Gleeson (2008) |
| **`Abbott F`** | Oral bioavailability score (F > 10% probability class) | `0.11 / 0.17 / 0.55 / 0.56 / 0.85` | Martin (2005) |

> **Important note on consensus agreement:** If two scoring functions place the same ligand in the same orientation (`RMSD ≤ 2.0 Å`), that means their poses agree — it does **not** prove the ligand actually binds tightly in vitro.

---

## 4. Scope & Known Limitations

- **Rigid-receptor docking:** Default workflows keep the receptor rigid (outside optional `PDBFixer` missing-atom repair). Induced fit, cryptic pockets, and major loop rearrangements are not modeled.
- **Waters & cofactors:** Crystallographic waters are removed by default unless explicitly retained near the binding site. Water-displacement thermodynamics are not explicitly scored.
- **Metals & covalent ligands:** `AutoDock4Zn` adds specialized zinc pseudo-atoms, and cofactors can be retained, but general covalent docking and quantum-level metal coordination are outside CarbonDock's current scope.
- **Empirical scoring error:** Typical docking scores correlate weakly to moderately with potency across diverse scaffolds and have `~2–3 kcal/mol` RMS error; treat rankings as hypothesis generation, ideally verified against congeneric SAR and experimental assays.
- **Optional ML plugins (`ADMET-AI`, `P2Rank`, `GNINA`):** Predictions depend on training-set applicability domain; always inspect CarbonDock's applicability-domain flags when extrapolating to unusual chemotypes.

---

## References

- **Abad-Zapatero C, Metz JT.** Ligand efficiency indices as guideposts for drug discovery. *Drug Discov. Today* **2005**, 10(7), 464–469.
- **Baell JB, Holloway GA.** New substructure filters for removal of pan assay interference compounds (PAINS). *J. Med. Chem.* **2010**, 53(7), 2719–2740.
- **Bickerton GR, Paolini GV, Besnard J, Muresan S, Hopkins AL.** Quantifying the chemical beauty of drugs. *Nature Chemistry* **2012**, 4, 90–98.
- **Bouysset C, Fiorucci S.** ProLIF: a library to encode molecular interactions as fingerprints. *J. Cheminformatics* **2021**, 13, 72.
- **Brenk R, et al.** Lessons learnt from assembling screening libraries for drug discovery for neglected diseases. *ChemMedChem* **2008**, 3(3), 435–444.
- **Buttenschoen M, Morris GM, Deane CM.** PoseBusters: AI-based docking methods fail to generate physically valid poses or generalise to novel sequences. *Chem. Sci.* **2024**, 15, 3130–3139.
- **Daina A, Zoete V.** A BOILED-Egg to predict gastrointestinal absorption and brain penetration of small molecules. *ChemMedChem* **2016**, 11(11), 1117–1121.
- **Delaney JS.** ESOL: estimating aqueous solubility directly from molecular structure. *J. Chem. Inf. Comput. Sci.* **2004**, 44(3), 1000–1005.
- **Eberhardt J, Santos-Martins D, Tillack AF, Forli S.** AutoDock Vina 1.2.0: New docking methods, expanded force field, and Python bindings. *J. Chem. Inf. Model.* **2021**, 61(8), 3891–3898.
- **Egan WJ, Merz KM, Baldwin JJ.** Prediction of drug absorption using multivariate statistics. *J. Med. Chem.* **2000**, 43(21), 3867–3877.
- **Feinstein WP, Brylinski M.** Calculating an optimal box size for ligand docking and virtual screening against experimental and predicted binding pockets. *J. Cheminformatics* **2015**, 7, 18.
- **Ghose AK, Viswanadhan VN, Wendoloski JJ.** A knowledge-based approach in designing combinatorial or medicinal chemistry libraries for drug discovery. *J. Comb. Chem.* **1999**, 1(1), 55–68.
- **Gleeson MP.** Generation of a set of simple, interpretable ADMET rules of thumb. *J. Med. Chem.* **2008**, 51(4), 817–834.
- **Halgren TA.** Merck molecular force field. I. Basis, form, scope, parameterization, and performance of MMFF94. *J. Comput. Chem.* **1996**, 17(5–6), 490–519.
- **Hopkins AL, Groom CR, Alex A.** Ligand efficiency: a useful metric for lead selection. *Drug Discov. Today* **2004**, 9(10), 430–431.
- **Hughes JD, et al.** Physiochemical drug properties associated with in vivo toxicological outcomes. *Bioorg. Med. Chem. Lett.* **2008**, 18(17), 4872–4875.
- **Leeson PD, Springthorpe B.** The influence of drug-like concepts on decision-making in medicinal chemistry. *Nat. Rev. Drug Discov.* **2007**, 6, 881–890.
- **Lipinski CA, Lombardo F, Dominy BW, Feeney PJ.** Experimental and computational approaches to estimate solubility and permeability in drug discovery and development settings. *Adv. Drug Deliv. Rev.* **1997**, 23(1–3), 3–25.
- **Martin YC.** A bioavailability score. *J. Med. Chem.* **2005**, 48(9), 3164–3170.
- **Palacio-Rodríguez K, Lans I, Cavasotto CN, Cossio P.** Exponential consensus ranking improves the outcome in docking and receptor ensemble docking. *Sci. Rep.* **2019**, 9, 5142.
- **Perola E, Charifson PS.** Conformational analysis of drug-like molecules bound to proteins: an extensive study of ligand reorganization upon binding. *J. Med. Chem.* **2004**, 47(10), 2499–2510.
- **Ropp PJ, Kaminsky JC, Yablonski S, Durrant JD.** Dimorphite-DL: an open-source program for enumerating the ionization states of drug-like small molecules. *J. Cheminformatics* **2019**, 11, 14.
- **Salentin S, Schreiber S, Haupt VJ, Adasme MF, Schroeder M.** PLIP: fully automated protein-ligand interaction profiler. *Nucleic Acids Res.* **2015**, 43(W1), W443–W447.
- **Trott O, Olson AJ.** AutoDock Vina: improving the speed and accuracy of docking with a new scoring function, efficient optimization, and multithreading. *J. Comput. Chem.* **2010**, 31(2), 455–461.
- **Veber DF, et al.** Molecular properties that influence the oral bioavailability of drug candidates. *J. Med. Chem.* **2002**, 45(12), 2615–2623.
- **Verdonk ML, Cole JC, Hartshorn MJ, Murray CW, Taylor RD.** Improved protein-ligand docking using GOLD. *Proteins* **2003**, 52(4), 609–623.
