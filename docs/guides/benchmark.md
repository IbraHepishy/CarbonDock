---
icon: lucide/bar-chart-3
---

# v1.4.0 Self-Redocking Benchmark

15 holo complexes: **9 Astex Diverse**, **4 post-2021 PoseBusters** (`7L11`, `7PRI`, `7QPP`, `7VNR`), and **2 bundled examples** (`4ASD`, `4UWH`) — 5 protein kinases, 1 lipid kinase, 1 glucokinase, 3 proteases, 2 nuclear receptors, 2 zinc metalloenzymes (`AutoDock4Zn`), and 1 ion channel.

**Settings:** `exhaustiveness = 8`, `seed = 42`, `gnina_cnn = fast` (CPU), `ad4_runs = 20`, PoseBusters `0.7.1`, Redock Gate `RMSD ≤ 2.0 Å`.

---

## Overall Summary (`n = 15`)

| Engine | `n` | Top-1 ≤ 2 Å | Best-of-N ≤ 2 Å | Median RMSD (IQR) | PoseBusters | Median Strain | Mean Time |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AutoDock Vina** | 15 | 80.0% | 93.3% | 0.85 (0.95) Å | 15/15 | 8.9 kcal/mol | 81.3 s |
| **Smina (`vinardo`)** | 15 | 73.3% | 100.0% | 0.85 (2.09) Å | 15/15 | 9.2 kcal/mol | 99.7 s |
| **GNINA (`fast`)** | 15 | 86.7% | 93.3% | 0.91 (0.83) Å | 15/15 | 8.4 kcal/mol | 74.0 s |
| **AutoDock4** | 13 | 69.2% | 92.3% | 1.21 (1.99) Å | 13/13 | 9.2 kcal/mol | 246.5 s |
| **AutoDock4Zn** | 2 | 50.0% | 100.0% | 3.28 (1.76) Å | 2/2 | 14.2 kcal/mol | 202.1 s |
| **Consensus ECR** | 15 | 80.0% | 100.0% | 0.85 (0.90) Å | 15/15 | 9.0 kcal/mol | 500.4 s |
| **Tier-Higher (CNN+Refine)** | 15 | 93.3% | 100.0% | 0.78 (0.73) Å | 15/15 | 3.2 kcal/mol | 514.9 s |

## Pre-2021 (`n = 11`) vs. Post-2021 PoseBusters (`n = 4`)

GNINA solved 11/11 complexes released before 2021 and 2/4 post-2021 PoseBusters complexes; the misses are a zinc site (`7PRI`) and a membrane channel (`7VNR`). Tier-Higher also uses the GNINA CNN. Direct overlap between GNINA's training lists and these complexes was not checked.

| Engine | Pre-2021 (`n = 11`) | Post-2021 PoseBusters (`n = 4`) |
| :--- | :---: | :---: |
| **AutoDock Vina** | 9/11 — 81.8% (0.81 Å) | 3/4 — 75.0% (1.29 Å) |
| **Smina (`vinardo`)** | 9/11 — 81.8% (0.74 Å) | 2/4 — 50.0% (2.76 Å) |
| **GNINA (`fast`)** | 11/11 — 100.0% (0.90 Å) | 2/4 — 50.0% (2.92 Å) |
| **AutoDock4** | 7/11 — 63.6% (1.18 Å) | 2/2 — 100.0% (1.39 Å) |
| **AutoDock4Zn** | — | 1/2 — 50.0% (3.28 Å) |
| **Consensus ECR** | 10/11 — 90.9% (0.81 Å) | 2/4 — 50.0% (2.92 Å) |
| **Tier-Higher (CNN+Refine)** | 11/11 — 100.0% (0.78 Å) | 3/4 — 75.0% (1.07 Å) |

## Key Takeaways & Caveats

- **Tier-Higher vs. `Protocol-Validated`:** Enables `adaptive_exhaustiveness` (16 for 7–10 torsions; 24 for >10), `cnn_rescore_pooled` (`10.0 kcal/mol` strain gate), and `refine_poses` (`≤ 0.20 Å` `MMFF94s`, `ε = 4r`) via Step 2, Settings, `workflow.json`, or benchmark-only `--tier-higher`. Basic `Protocol-Validated` uses base `exhaustiveness = 16`, adaptive scaling, and refinement **without** pooled CNN reranking.
- **Strain check:** All rows use identical `MMFF94s` (`ε = 4r`, `0.05 Å` tether); only Tier-Higher relaxed poses beforehand.
- **Pose agreement (`61/66`):** Of 90 engine pairs, 66 agreed (`≤ 2.0 Å`); 61 (92.4%) were both `≤ 2.0 Å` from crystal, 5 (7.6%) were false consensus. Consensus ECR tied Vina (80.0%) and trailed GNINA (86.7%).
- **Cache speedup:** 60 cached jobs finished in **`3.022 s` vs. `7,505.400 s`** (`2483.6×`, 100% hits).
- **Scope:** Holo self-redocking only (`n = 15`; 1 complex = 6.7 pts). Rigid receptor; docking scores are not binding affinities (~2–3 kcal/mol error).

## Reproduce

```bash
python benchmarks/run_redock_benchmark.py \
  --manifest benchmarks/manifests/astex_posebusters_subset.json \
  --engines "AutoDock Vina,Smina,GNINA,AutoDock4" \
  --exhaustiveness 8 --seed 42 --gnina-cnn-model fast --gnina-no-gpu \
  --ad4-runs 20 --parallel-entries 2 --cpu-per-engine 4 --tier-higher \
  --out benchmarks/results/astex_posebusters_v1.4
```

Raw CSV outputs and SVG plots: [`benchmarks/results/astex_posebusters_v1.4/`](https://github.com/IbraHepishy/CarbonDock/tree/main/benchmarks/results/astex_posebusters_v1.4).
