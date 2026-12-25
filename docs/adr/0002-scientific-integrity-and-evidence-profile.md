# ADR 0002: Scientific Integrity, 5-Layer Pose Audit & 6-Dimension Evidence Profile

- **Status**: Accepted & Implemented (Phases 0, 1B, and 2A)
- **Date**: 2026-12-25

## Context
Standard docking pipelines frequently introduce silent scientific errors: PDBQT strips bond orders and carbon-bound hydrogens, state enumeration blurs parent compounds with protomers/tautomers, docking energies are casually mislabeled as experimental `pKi`, and cross-engine consensus agreement is often overstated as binding "confidence."

## Decision
1. **Bond-Order-Preserving Pose Reconstruction (`chemistry/pose_reconstruct.py`, `analysis/complex_builder.py`)**:
   - Treat the prepared RDKit `.sdf` as the authoritative chemical graph.
   - Map docked coordinates back via Meeko/atom mapping and emit explicit `CONECT` records into assembled complex PDBs for PLIP, ProLIF, and PyMOL.
2. **8-Level Molecular Identity Lineage**:
   - Maintain `compound_id` -> `original_smiles` -> `standardized_smiles` -> `inchikey` -> `state_id` -> `conformer_id` -> `atom_map_id` -> `pose_id`.
   - Refresh `item.inchikey` from the prepared `.sdf` after standardization/protonation so chemical identity checks match prepared states.
3. **Strict Receptor Prep & Pocket Rules**:
   - Use `PDB2PQR`/`PROPKA` for protonation/pKa diagnostics, keep `PDBFixer` strictly opt-in, and emit pocket-proximity health warnings before modifying structures.
   - Consensus pocket detection uses **`pyKVFinder` + `fpocket` ONLY**. `P2Rank` remains a standalone plugin/browse backend.
4. **Typed Metrics & Honest Labeling (`analysis/consensus.py`)**:
   - Store Vina, Vinardo, AD4, GNINA `CNNscore`, GNINA `CNNaffinity`, ML predictions, and experimental `IC50`/`Ki`/`Kd` as separate typed fields.
   - Tag computed efficiency indices (`LE`, `LLE`, `BEI`, `SEI`) with `metric_basis="computational"` (distinct from experimental assay inputs).
   - Report cross-engine `RMSD <= 2.0 Å` as **High Pose Agreement** (`high_pose_agreement`), keeping `high_confidence` only as a deprecated backward-compat alias.
5. **5-Layer Pose Audit (`analysis/pose_audit.py`) & Optional `ProLIF` (`analysis/prolif_service.py`)**:
   - Audit (1) chemical identity, (2) structural compatibility (in-box, clashes), (3) optional PoseBusters physical plausibility, (4) conformational strain via heavy-atom-tethered MMFF94s relaxation baseline, and (5) binding-mode evidence (redock gate, contact recovery, cross-engine RMSD).
   - Map optional `ProLIF` interactions to canonical `PLIPReport` with `reconcile_interactions()`.
6. **6-Dimension Compound Evidence Profile (`analysis/evidence.py`, `gui/evidence_panel.py`)**:
   - Aggregate `Structure & State Quality`, `Pose Geometry & Strain`, `Docking Agreement`, `Interaction & Structural Fit`, `ADMET & Applicability`, and `Experimental SAR Support` into three disciplined statuses: *Evidence Consistent*, *Review Required*, and *Quality Control Failed*.

## Consequences
- Valid redocked poses pass chemical identity and strain checks without false positives from raw PDBQT parsing or unrelaxed bond-length artifacts.
- Publication outputs carry defensible provenance and honest uncertainty language.
