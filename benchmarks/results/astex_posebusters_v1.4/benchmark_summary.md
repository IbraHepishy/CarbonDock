# CarbonDock Redocking, Pose Audit & Consensus Benchmark Report

- **Manifest:** `benchmarks/manifests/astex_posebusters_subset.json`
- **Entries evaluated:** 13
- **Engines compared:** AutoDock Vina, Smina, GNINA, AutoDock4
- **Settings:** `exhaustiveness = 8`, `seed = 42`, `gnina_cnn = fast (CPU)`, `ad4_runs = 20`, Redock Gate `RMSD ≤ 2.0 Å`

## 1. Per-Engine Performance Summary

| Engine | `n` | Top-1 ≤ 2 Å | Best-of-N ≤ 2 Å | Median RMSD (IQR) | Audit Non-Failed | PoseBusters Pass | Bond Orders | Median Strain | Mean Time |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AutoDock Vina** | 13 | 53.8% | 84.6% | 1.90 (4.62) Å | 100.0% | skipped | 100.0% | 17.0 kcal/mol | 96.8 s |
| **Smina** | 13 | 61.5% | 84.6% | 1.08 (5.11) Å | 100.0% | skipped | 100.0% | 11.9 kcal/mol | 99.3 s |
| **GNINA** | 13 | 76.9% | 100.0% | 1.20 (1.14) Å | 100.0% | skipped | 100.0% | 10.8 kcal/mol | 83.7 s |
| **AutoDock4** | 10 | 60.0% | 80.0% | 1.46 (2.77) Å | 100.0% | skipped | 100.0% | 12.2 kcal/mol | 645.0 s |
| **AutoDockZn** | 1 | 100.0% | 100.0% | 1.20 (0.00) Å | 100.0% | skipped | 100.0% | 14.2 kcal/mol | 551.8 s |
| **Consensus ECR** | 13 | 69.2% | 100.0% | 1.20 (4.64) Å | 100.0% | skipped | 100.0% | 12.3 kcal/mol | 819.0 s |

## 2. Cross-Engine Pose Agreement vs. Accuracy

| Category | Pair Count | Share |
| :--- | :---: | :---: |
| Agreed (`≤ 2.0 Å`) & Both Accurate | 36 | 50.0% |
| Agreed (`≤ 2.0 Å`) & Both Wrong *(false consensus)* | 7 | 9.7% |
| Disagreed & One Accurate | 20 | 27.8% |
| Disagreed & Both Wrong | 9 | 12.5% |

- **Precision when engines agree:** 83.7% (false consensus rate: 16.3%).

## 3. SHA-256 Docking Cache Speedup

| Metric | Value |
| :--- | :---: |
| Entries benchmarked | 13 |
| Total cold docking time | 10646.675 s |
| Total warm cache time | 3.160 s |
| Cache hit rate | 96.2% (50/52 jobs) |
| Speedup | 3369.2× |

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
- **1SJ0:** PROPKA pH 7.4, pI=6.30 (HID=8, HIE=5, HIP=0, ASH=0, GLH=0, borderline=4)
- **1UNL:** PROPKA pH 7.4, pI=8.29 (HID=4, HIE=3, HIP=0, ASH=0, GLH=0, borderline=2)
- **1V48:** PROPKA pH 7.4, pI=5.57 (HID=4, HIE=1, HIP=0, ASH=0, GLH=0, borderline=2)
- **1Z95:** PROPKA pH 7.4, pI=8.77 (HID=8, HIE=0, HIP=0, ASH=0, GLH=0, borderline=1)
- **2BR1:** PROPKA pH 7.4, pI=6.82 (HID=4, HIE=3, HIP=0, ASH=0, GLH=0, borderline=4)
- **7L11:** PROPKA pH 7.4, pI=5.61 (HID=5, HIE=2, HIP=0, ASH=0, GLH=0, borderline=1)
- **7QPP:** PROPKA pH 7.4, pI=6.23 (HID=5, HIE=3, HIP=1, ASH=0, GLH=0, borderline=4)
- **7VNR:** PROPKA pH 7.4, pI=10.22 (HID=8, HIE=0, HIP=0, ASH=0, GLH=0, borderline=2)

## 6. Failed / Skipped Entries

- **1LPZ:** No valid co-crystal ligand found for entry 1LPZ
- **7PRI:** PDB entry '7PRI' has no legacy .pdb file on RCSB PDB and could not be converted from mmCIF.
