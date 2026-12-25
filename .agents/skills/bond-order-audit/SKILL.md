---
name: bond-order-audit
description: >-
  Audit and verify bond-order preservation, atom mapping, InChIKey lineage,
  tethered MMFF94s strain, and symmetry-corrected RMSD across CarbonDock's
  PDBQT docking boundary. Use when editing pose_reconstruct.py,
  complex_builder.py, pose_audit.py, rmsd.py, plip_service.py, or
  prolif_service.py.
---

# Bond-Order & Pose Integrity Audit

PDBQT drops bond orders and carbon-bound hydrogens. Always preserve the prepared RDKit molecule as the authoritative chemical graph.

## Files to Inspect
- `src/carbondock/chemistry/pose_reconstruct.py` — `compute_inchikey`, `format_conect_lines`, heavy-atom template coordinate mapping.
- `src/carbondock/analysis/complex_builder.py` — `build_complex_pdb(..., ligand_sdf_path=...)` emitting `CONECT` records.
- `src/carbondock/analysis/pose_audit.py` — 5-layer Pose Audit (chemical identity, structural compatibility, optional PoseBusters, tethered MMFF94s strain, redock/contact/cross-engine evidence).
- `src/carbondock/analysis/rmsd.py` — `compute_heavy_atom_rmsd` (`spyrmsd` optional or RDKit symmetry-corrected / pure-Python Kuhn-Munkres fallback).
- `src/carbondock/analysis/plip_service.py` & `src/carbondock/analysis/prolif_service.py` — interaction profiling and `reconcile_interactions()`.

## Audit Checklist
1. **Prepared SDF as Source of Truth**: Confirm `ligand_sdf_path` is passed to `build_complex_pdb()` and preferred over `.pdbqt` bond perception.
2. **InChIKey Refresh**: After ligand standardization, protonation (`Dimorphite-DL`/RDKit), or tautomerization, verify `item.inchikey` is refreshed from the prepared `.sdf` (prevents false Layer 1 `QC Failed`).
3. **CONECT Preservation**: Verify `CONECT` lines are emitted for bond connectivity when building complexes for PLIP, ProLIF, and PyMOL.
4. **Tethered Strain Baseline**: Confirm MMFF94s strain uses heavy-atom-tethered relaxation before measuring unrestrained `E_bound` (prevents inflated bond-length/angle artifacts from docking grids).
5. **Symmetry-Aware RMSD**: Check that symmetric groups (e.g., phenyl rings, carboxylates) are handled by `spyrmsd` or RDKit symmetry matching—never naive atom-order indexing across engines.
6. **Honest Terminology**: Verify cross-engine `RMSD <= 2.0 A` is labeled **High Pose Agreement** (never "High Confidence"), and computational vs. experimental indices carry explicit provenance tags.

## Verification
```bash
QT_QPA_PLATFORM=offscreen pytest tests/test_phase0_integrity.py tests/test_phase1b_trust.py tests/test_plip_and_analysis.py -v
```
