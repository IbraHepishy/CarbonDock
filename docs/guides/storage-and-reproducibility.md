---
icon: lucide/database
---

# Storage, Caching & Reproducibility

Every CarbonDock campaign lives locally inside one project directory with two synchronized stores:

```text
MyProject/
├── project.carbondock.json   # Human-readable manifest (schema v1.1)
├── MyProject.cdock           # Transactional SQLite 3 project database & caches
├── input/                    # Copied receptors, prepared ligands & references
└── results/                  # Docked SDF/PDBQT/CONECT PDB, PLIP/ProLIF & exports
```

---

## 8-Level Molecular Identity Lineage

Stored inside `.cdock` so stereoisomers, protonation states, and poses never lose traceability across the PDBQT boundary:

```text
compound_id → original_smiles → standardized_smiles → inchikey → state_id → conformer_id → atom_map_id → pose_id
```

`inchikey` is refreshed directly from the authoritative prepared SDF.

## SHA-256 Content-Addressed Caching

- **Docking Cache:** Keys combine receptor, ligand, search box, engine, binary/version, and docking parameters. Re-running 60 unchanged benchmark jobs took **`3.0 s` vs. `7,505.4 s`** (100% cache hits).
- **ADMET Cache:** Separate namespaces for `admet-ai` (ML) and `rdkit_empirical`, keyed by SMILES. Custom risk flagging cutoffs are applied on copies so cached raw predictions remain clean.

## Reproducibility Bundles (`.carbondock.zip`)

Generate and verify self-contained archives from Step 8 (**Exports & Reproducibility**) or the CLI:

```bash
carbondock-cli bundle ./runs/MyProject/project.carbondock.json --out MyProject.carbondock.zip
carbondock-cli reproduce MyProject.carbondock.zip --verify-only
```

Each bundle packages `project.carbondock.json`, `<project>.cdock`, `methods.txt`, `citations.txt`, `citations.bib`, `results/ranking.csv`, prepared structures, manifest metadata (Python/OS/tool versions, random seeds, parameters), and SHA-256 checksums.

## Automatic Citations

CarbonDock always includes **itself** at `[1]` alongside the peer-reviewed papers for only the engines/tools actually used in the project (`citations.txt`, `citations.bib`, GUI Citations Preview, and `.carbondock.zip`). Non-paper utilities (`pandas`, `lxml`, `xlsxwriter`) stay excluded from paper citation exports.

## Local-First Network Behavior

User structures and docking results are never uploaded. Outbound read-only GET requests are strictly limited to:

1. User-requested RCSB PDB or AlphaFold DB fetches.
2. Async RCSB CCD 3-letter code-to-name lookups on loaded PDBs.
3. User-initiated tool/plugin installations.
4. Toggleable startup GitHub version check (**Settings → General & Project**; disabled in CLI).
