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
| **AutoDockZn** | 2 | 50.0% | 100.0% | 3.28 (1.76) Å | 100.0% | 100.0% (2/2) | 100.0% | 14.2 kcal/mol | 202.1 s |
| **Consensus ECR** | 15 | 80.0% | 100.0% | 0.85 (0.90) Å | 100.0% | 100.0% (15/15) | 100.0% | 9.0 kcal/mol | 500.4 s |
| **Tier-Higher (CNN+Refine)** | 15 | 93.3% | 100.0% | 0.78 (0.73) Å | 100.0% | 100.0% (15/15) | 100.0% | 3.2 kcal/mol | 514.9 s |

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
