---
trigger: glob
globs: "src/carbondock/chemistry/**, src/carbondock/engines/**, src/carbondock/analysis/**"
---

# Chemistry & Scientific Integrity Rules

- **Bond-Order Preservation**: Never reconstruct RDKit, PLIP, ProLIF, PoseBusters, or RMSD ligands solely from docked PDBQT bond perception. Treat the prepared RDKit molecule (`.sdf`) as the authoritative chemical graph, map docked coordinates back via `chemistry/pose_reconstruct.py` (Meeko metadata / validated atom mapping), and emit `CONECT` records in `analysis/complex_builder.py`.
- **8-Level Molecular Identity Lineage**: Preserve explicit parent-to-child traceability: `compound_id` -> `original_smiles` -> `standardized_smiles` -> `inchikey` -> `state_id` -> `conformer_id` -> `atom_map_id` -> `pose_id`. Refresh `inchikey` from the prepared SDF after standardization/protonation/tautomerization so state variants never confuse identity checks.
- **Receptor Prep vs. Parameterization**:
  - Use `PDB2PQR`/`PROPKA` for protonation and pKa diagnostics—not as a universal AutoDock PDBQT generator. Enforce validated, engine-specific parameterization pathways.
  - Keep `PDBFixer` strictly opt-in; report pocket-proximity health warnings before modifying coordinates.
  - Consensus pocket detection uses **`pyKVFinder` + `fpocket` ONLY**. `P2Rank` is a standalone plugin/browse backend and must never be merged into consensus pocket scoring.
- **Typed Metrics & Honest Labeling**:
  - Store Vina energy, Vinardo energy, AD4 energy, GNINA `CNNscore`, GNINA `CNNaffinity` (preserving rescoring vs. refinement vs. docking mode), ML predictions, and experimental `IC50`/`Ki`/`Kd` as strictly distinct typed fields.
  - Never auto-convert docking energies (`kcal/mol`) into experimental `pKi`.
  - Tag efficiency indices (`LE`, `LLE`, `BEI`, `SEI`) with their computational vs. experimental input provenance.
  - Report cross-target score differences as **computational ranking differences**, never thermodynamic ΔΔG.
- **Pose Agreement & Evidence Discipline**:
  - Cross-engine `RMSD <= 2.0 Å` indicates **High Pose Agreement**, never "High Confidence" (two engines can agree on a wrong pose).
  - Evaluate poses with the 5-layer Pose Audit (`analysis/pose_audit.py`, using heavy-atom-tethered MMFF94s strain baseline) and summarize compounds with the 6-Dimension Compound Evidence Profile (`analysis/evidence.py`) using 3 disciplined statuses: *Evidence Consistent*, *Review Required*, and *Quality Control Failed*.
