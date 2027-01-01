# CarbonDock Redocking, Pose Audit & Consensus Benchmark Report

- **Manifest:** `benchmarks/manifests/astex_posebusters_subset.json`
- **Entries evaluated:** 15
- **Engines compared:** AutoDock Vina, Smina, GNINA, AutoDock4
- **Settings:** `exhaustiveness = 8`, `seed = 42`, `gnina_cnn = fast (CPU)`, `ad4_runs = 20`, `tier_higher = adaptive_ex+pooled_cnn+refine(0.2Å)`, Redock Gate `RMSD ≤ 2.0 Å`

## 1. Per-Engine Performance Summary

| Engine | `n` | Top-1 ≤ 2 Å | Best-of-N ≤ 2 Å | Median RMSD (IQR) | Audit Non-Failed | PoseBusters Pass | Bond Orders | Median Strain | Mean Time |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AutoDock Vina** | 15 | 80.0% | 93.3% | 0.85 (0.95) Å | 100.0% | 100.0% (15/15) | 100.0% | 8.9 kcal/mol | 81.3 s |
| **Smina** | 15 | 73.3% | 100.0% | 0.85 (2.09) Å | 100.0% | 100.0% (15/15) | 100.0% | 9.2 kcal/mol | 99.7 s |
| **GNINA** | 15 | 86.7% | 93.3% | 0.91 (0.83) Å | 100.0% | 100.0% (15/15) | 100.0% | 8.4 kcal/mol | 74.0 s |
| **AutoDock4** | 13 | 69.2% | 92.3% | 1.21 (1.99) Å | 100.0% | 100.0% (13/13) | 100.0% | 9.2 kcal/mol | 246.5 s |
| **AutoDock4Zn** | 2 | 50.0% | 100.0% | 3.28 (1.76) Å | 100.0% | 100.0% (2/2) | 100.0% | 14.2 kcal/mol | 202.1 s |
| **Consensus ECR** | 15 | 80.0% | 100.0% | 0.85 (0.90) Å | 100.0% | 100.0% (15/15) | 100.0% | 9.0 kcal/mol | 500.4 s |
| **Tier-Higher (CNN+Refine)** | 15 | 93.3% | 100.0% | 0.78 (0.73) Å | 100.0% | 100.0% (15/15) | 100.0% | 3.2 kcal/mol | 514.9 s |

### Dataset Breakdown & GNINA Temporal Split

The 15 complexes comprise **9 Astex Diverse** entries, **4 post-2021 PoseBusters** holdouts (`7L11`, `7PRI`, `7QPP`, `7VNR`), and **2 bundled kinase examples** (`4ASD`, `4UWH`). Note that the GUI `Protocol-Validated` preset uses `exhaustiveness = 16`, adaptive exhaustiveness, and `≤ 0.20 Å` refinement with `cnn_rescore_pooled = False`, whereas the benchmark's **Tier-Higher** row used base `exhaustiveness = 8` with `cnn_rescore_pooled = True`.

GNINA solved 11/11 complexes released before 2021 and 2/4 post-2021 PoseBusters complexes; the misses are a zinc site (`7PRI`) and a membrane channel (`7VNR`). Tier-Higher also uses the GNINA CNN. Direct overlap between GNINA's training lists and these complexes was not checked:

| Engine | Pre-2021 (`n = 11`) Top-1 ≤ 2 Å (Med RMSD) | Post-2021 PoseBusters (`n = 4`) Top-1 ≤ 2 Å (Med RMSD) |
| :--- | :---: | :---: |
| **AutoDock Vina** | 9/11 — 81.8% (0.81 Å) | 3/4 — 75.0% (1.29 Å) |
| **Smina (`vinardo`)** | 9/11 — 81.8% (0.74 Å) | 2/4 — 50.0% (2.76 Å) |
| **GNINA (`fast`)** | 11/11 — 100.0% (0.90 Å) | 2/4 — 50.0% (2.92 Å) |
| **AutoDock4** | 7/11 — 63.6% (1.18 Å) | 2/2 — 100.0% (1.39 Å) |
| **AutoDock4Zn** | — | 1/2 — 50.0% (3.28 Å) |
| **Consensus ECR** | 10/11 — 90.9% (0.81 Å) | 2/4 — 50.0% (2.92 Å) |
| **Tier-Higher (CNN+Refine)** | 11/11 — 100.0% (0.78 Å) | 3/4 — 75.0% (1.07 Å) |

## 2. Cross-Engine Pose Agreement vs. Accuracy

| Category | Pair Count | Share |
| :--- | :---: | :---: |
| Agreed (`≤ 2.0 Å`) & Both Accurate | 61 | 67.8% |
| Agreed (`≤ 2.0 Å`) & Both Wrong *(false consensus)* | 5 | 5.6% |
| Disagreed & One Accurate | 16 | 17.8% |
| Disagreed & Both Wrong | 8 | 8.9% |

- **Precision when engines agree:** 92.4% (false consensus rate: 7.6%).

## 3. SHA-256 Docking Cache Speedup

| Metric | Value |
| :--- | :---: |
| Entries benchmarked | 15 |
| Total cold docking time | 7505.400 s |
| Total warm cache time | 3.022 s |
| Cache hit rate | 100.0% (60/60 jobs) |
| Speedup | 2483.6× |

## 4. Figures

![Redocking Success and Audit](fig_redock_success_and_audit.svg)

![Top-1 RMSD Distribution](fig_rmsd_distribution.svg)

![Agreement vs Accuracy and Cache Speedup](fig_agreement_vs_accuracy.svg)

## 5. Receptor PDB2PQR / PROPKA Titration Summary

- **4ASD:** PROPKA pH 7.4, pI=7.37 (HID=8, HIE=2, HIP=0, ASH=0, GLH=0, borderline=4)
- **4UWH:** PROPKA pH 7.4, pI=6.23 (HID=9, HIE=1, HIP=0, ASH=0, GLH=0, borderline=6)
- **1M17:** PROPKA pH 7.4, pI=5.89 (HID=6, HIE=2, HIP=0, ASH=1, GLH=0, borderline=5)
- **1HSG:** PROPKA pH 7.4, pI=9.48 (HID=2, HIE=0, HIP=0, ASH=1, GLH=0, borderline=1)
- **1KE5:** PROPKA pH 7.4, pI=9.60 (HID=5, HIE=4, HIP=0, ASH=0, GLH=0, borderline=2)
- **1LPZ:** PROPKA pH 7.4, pI=7.70 (HID=4, HIE=2, HIP=0, ASH=1, GLH=0, borderline=8)
- **1SJ0:** PROPKA pH 7.4, pI=6.30 (HID=8, HIE=5, HIP=0, ASH=0, GLH=0, borderline=4)
- **1UNL:** PROPKA pH 7.4, pI=8.29 (HID=4, HIE=3, HIP=0, ASH=0, GLH=0, borderline=2)
- **1V48:** PROPKA pH 7.4, pI=5.57 (HID=4, HIE=1, HIP=0, ASH=0, GLH=0, borderline=2)
- **1Z95:** PROPKA pH 7.4, pI=8.77 (HID=8, HIE=0, HIP=0, ASH=0, GLH=0, borderline=1)
- **2BR1:** PROPKA pH 7.4, pI=6.82 (HID=4, HIE=3, HIP=0, ASH=0, GLH=0, borderline=4)
- **7L11:** PROPKA pH 7.4, pI=5.61 (HID=5, HIE=2, HIP=0, ASH=0, GLH=0, borderline=1)
- **7PRI:** PROPKA pH 7.4, pI=6.52 (HID=5, HIE=3, HIP=0, ASH=0, GLH=1, borderline=3)
- **7QPP:** PROPKA pH 7.4, pI=6.23 (HID=5, HIE=3, HIP=1, ASH=0, GLH=0, borderline=4)
- **7VNR:** PROPKA pH 7.4, pI=6.77 (HID=35, HIE=1, HIP=0, ASH=1, GLH=4, borderline=16)
