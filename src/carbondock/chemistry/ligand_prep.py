"""Multi-format ligand ingestion, splitting, 3D generation, protonation, and PDBQT prep."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
from typing import Callable

from carbondock.chemistry.filters import compute_descriptors, perceive_smiles
from carbondock.chemistry.pose_reconstruct import compute_inchikey
from carbondock.chemistry.structure import (
    STANDARD_AA,
    StructureInfo,
    sanitize_ligand_pdbqt,
)
from carbondock.core.models import LigandItem, LigandStatus, Project
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import BatchExecutor, TaskResult, TaskRunner, TaskSpec


SUPPORTED_LIGAND_FORMATS: frozenset[str] = frozenset(
    {
        ".sdf",
        ".sd",
        ".mol",
        ".mol2",
        ".smi",
        ".smiles",
        ".csv",
        ".tsv",
        ".pdb",
        ".pdbqt",
        ".xyz",
        ".cml",
    }
)


def _sanitize_name(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw.strip()).strip("_")
    return cleaned or fallback


def _unique_name(candidate: str, seen: set[str]) -> str:
    if candidate not in seen:
        seen.add(candidate)
        return candidate
    idx = 2
    while f"{candidate}_{idx}" in seen:
        idx += 1
    unique = f"{candidate}_{idx}"
    seen.add(unique)
    return unique


def _expand_inputs(inputs: list[Path | str]) -> list[Path]:
    files: list[Path] = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in SUPPORTED_LIGAND_FORMATS:
                    files.append(child)
        elif p.is_file():
            if p.suffix.lower() not in SUPPORTED_LIGAND_FORMATS:
                raise ValueError(f"Unsupported ligand format '{p.suffix}': {p}")
            files.append(p)
        else:
            raise FileNotFoundError(f"Ligand input not found: {p}")
    return files


def _split_sdf(src: Path) -> list[tuple[str, str]]:
    text = src.read_text(encoding="utf-8", errors="replace")
    records: list[tuple[str, str]] = []
    for idx, block in enumerate(text.split("$$$$"), start=1):
        stripped = block.strip("\r\n")
        if not stripped.strip():
            continue
        lines = stripped.splitlines()
        title = lines[0].strip() if lines else ""
        if not title:
            title = f"{src.stem}_{idx}"
        records.append((title, stripped + "\n$$$$\n"))
    return records


def _split_mol2(src: Path) -> list[tuple[str, str]]:
    text = src.read_text(encoding="utf-8", errors="replace")
    marker = "@<TRIPOS>MOLECULE"
    chunks = text.split(marker)
    records: list[tuple[str, str]] = []
    for idx, chunk in enumerate(chunks[1:], start=1):
        lines = chunk.splitlines()
        title = lines[1].strip() if len(lines) > 1 else ""
        if not title or title == "*****":
            title = f"{src.stem}_{idx}"
        records.append((title, marker + chunk))
    return records


def _parse_smiles_file(src: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for idx, raw in enumerate(src.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        smiles = parts[0]
        name = parts[1] if len(parts) > 1 else f"{src.stem}_{idx}"
        entries.append((name, smiles))
    return entries


def _parse_tabular_smiles(src: Path, smiles_col: str, name_col: str) -> list[tuple[str, str]]:
    delimiter = "\t" if src.suffix.lower() == ".tsv" else ","
    text = src.read_text(encoding="utf-8", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    # Auto-sniff if comma/tab mismatch
    if delimiter == "," and "\t" in lines[0] and "," not in lines[0]:
        delimiter = "\t"
    reader = csv.DictReader(lines, delimiter=delimiter)
    if not reader.fieldnames:
        return []

    lower_map = {col.strip().lower(): col for col in reader.fieldnames}
    smi_key = None
    for cand in (smiles_col.lower(), "smiles", "smi", "canonical_smiles"):
        if cand in lower_map:
            smi_key = lower_map[cand]
            break
    if smi_key is None:
        raise ValueError(f"Could not locate SMILES column in {src} (headers: {reader.fieldnames})")

    name_key = None
    for cand in (name_col.lower(), "name", "id", "title", "compound_id", "ligand"):
        if cand in lower_map:
            name_key = lower_map[cand]
            break

    entries: list[tuple[str, str]] = []
    for idx, row in enumerate(reader, start=1):
        smi = (row.get(smi_key) or "").strip()
        if not smi:
            continue
        raw_name = (row.get(name_key) or "").strip() if name_key else ""
        name = raw_name or f"{src.stem}_{idx}"
        entries.append((name, smi))
    return entries


_NUCLEIC_RESIDUES: frozenset[str] = frozenset({"DA", "DT", "DG", "DC", "DU", "A", "T", "G", "C", "U"})
_BIOPOLYMER_MOL2_TYPES: frozenset[str] = frozenset({"PROTEIN", "BIOPOLYMER", "NUCLEIC_ACID"})


def _validate_mol2_block(
    block: str,
    label: str,
    *,
    max_protein_residues: int = 20,
    max_heavy_atoms: int = 500,
) -> tuple[bool, str | None]:
    """Validate a single @<TRIPOS>MOLECULE MOL2 block is a small-molecule ligand."""
    lines = block.splitlines()
    mol_type = ""
    section = ""
    heavy_atoms = 0
    aa_residues: set[str] = set()
    molecule_header_idx = -1

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("@<TRIPOS>"):
            section = stripped.upper()
            if section == "@<TRIPOS>MOLECULE":
                molecule_header_idx = 0
            continue
        if section == "@<TRIPOS>MOLECULE":
            molecule_header_idx += 1
            if molecule_header_idx == 3:
                mol_type = stripped.upper()
        elif section == "@<TRIPOS>ATOM":
            parts = stripped.split()
            if len(parts) >= 6:
                atype = parts[5].upper().split(".")[0]
                if atype != "H":
                    heavy_atoms += 1
        elif section == "@<TRIPOS>SUBSTRUCTURE":
            parts = stripped.split()
            if len(parts) >= 2:
                res_name = re.sub(r"[^A-Za-z]", "", parts[1]).upper()
                if res_name in STANDARD_AA:
                    aa_residues.add(parts[1])

    if mol_type in _BIOPOLYMER_MOL2_TYPES:
        return (
            False,
            f"{label}: MOL2 molecule type is '{mol_type}'. Load proteins under Target / Off-Target Protein instead.",
        )
    if len(aa_residues) >= max_protein_residues:
        return (
            False,
            f"{label}: detected protein structure ({len(aa_residues)} amino-acid residues, {heavy_atoms} heavy atoms). "
            "Load proteins under Target / Off-Target Protein instead.",
        )
    if heavy_atoms >= max_heavy_atoms:
        return (
            False,
            f"{label}: too large for a small-molecule ligand ({heavy_atoms} heavy atoms >= {max_heavy_atoms}). "
            "Load proteins under Target / Off-Target Protein instead.",
        )
    return True, None


def _validate_sdf_block(
    block: str,
    label: str,
    *,
    max_heavy_atoms: int = 500,
) -> tuple[bool, str | None]:
    """Validate a single SDF/MOL block is not a macromolecular structure."""
    lines = block.splitlines()
    if len(lines) < 4:
        return True, None
    counts_line = lines[3]
    heavy_atoms = 0
    if "V3000" in counts_line.upper():
        in_atom = False
        for line in lines[4:]:
            up = line.strip().upper()
            if "BEGIN ATOM" in up:
                in_atom = True
                continue
            if "END ATOM" in up:
                break
            if in_atom:
                parts = line.split()
                if len(parts) >= 4 and parts[3].upper() != "H":
                    heavy_atoms += 1
    else:
        try:
            natoms = int(counts_line[0:3].strip())
        except ValueError:
            return True, None
        for atom_line in lines[4 : 4 + natoms]:
            parts = atom_line.split()
            elem = parts[3].upper() if len(parts) >= 4 else ""
            if elem and elem != "H":
                heavy_atoms += 1

    if heavy_atoms >= max_heavy_atoms:
        return (
            False,
            f"{label}: too large for a small-molecule ligand ({heavy_atoms} heavy atoms >= {max_heavy_atoms}). "
            "Load proteins under Target / Off-Target Protein instead.",
        )
    return True, None


def validate_ligand_file(
    path: Path | str,
    *,
    max_protein_residues: int = 20,
    max_heavy_atoms: int = 500,
) -> tuple[bool, str | None]:
    """Return (is_valid, reason) checking that a candidate ligand file is not a protein/macromolecule."""
    p = Path(path)
    if not p.is_file():
        return False, f"{p.name}: file not found."
    ext = p.suffix.lower()

    if ext in {".pdb", ".pdbqt"}:
        info = StructureInfo(p)
        if not info.atoms:
            return False, f"{p.name}: file contains no atomic coordinates."

        n_prot = len(info.protein_residues)
        n_heavy = info.heavy_atom_count()

        if n_prot >= max_protein_residues:
            return (
                False,
                f"{p.name}: detected protein structure ({n_prot} amino-acid residues, {n_heavy} heavy atoms). "
                "Load proteins under Target / Off-Target Protein instead.",
            )

        raw_text = p.read_text(encoding="utf-8", errors="replace")
        has_torsion_tree = any(
            ln.startswith(("ROOT", "ENDROOT", "TORSDOF")) for ln in raw_text.splitlines()
        )
        if ext == ".pdbqt" and n_prot >= 5 and not has_torsion_tree:
            return (
                False,
                f"{p.name}: detected rigid receptor PDBQT ({n_prot} protein residues without ligand ROOT/TORSDOF records). "
                "Load proteins under Target / Off-Target Protein instead.",
            )

        nucleic_residues: set[tuple[str, str, str]] = {
            atom.residue_key for atom in info.atoms if atom.res_name.upper() in _NUCLEIC_RESIDUES
        }
        has_macro_records = any(
            ln.startswith(("SEQRES", "HELIX ", "SHEET ")) for ln in raw_text.splitlines()
        )
        if has_macro_records and (n_prot >= 10 or len(nucleic_residues) >= 10):
            return (
                False,
                f"{p.name}: detected macromolecular structure (SEQRES/HELIX/SHEET records with "
                f"{n_prot} protein / {len(nucleic_residues)} nucleic-acid residues). "
                "Load receptors under Target / Off-Target Protein instead.",
            )
        if len(nucleic_residues) >= max_protein_residues:
            return (
                False,
                f"{p.name}: detected nucleic-acid macromolecule ({len(nucleic_residues)} residues, {n_heavy} heavy atoms).",
            )
        if n_heavy >= max_heavy_atoms:
            return (
                False,
                f"{p.name}: too large for a small-molecule ligand ({n_heavy} heavy atoms >= {max_heavy_atoms}). "
                "Load proteins under Target / Off-Target Protein instead.",
            )
        return True, None

    if ext == ".mol2":
        text = p.read_text(encoding="utf-8", errors="replace")
        blocks = _split_mol2(p)
        if not blocks:
            return _validate_mol2_block(
                text, p.name, max_protein_residues=max_protein_residues, max_heavy_atoms=max_heavy_atoms
            )
        for title, block in blocks:
            ok, reason = _validate_mol2_block(
                block, f"{p.name} ({title})", max_protein_residues=max_protein_residues, max_heavy_atoms=max_heavy_atoms
            )
            if not ok:
                return False, reason
        return True, None

    if ext in {".sdf", ".sd", ".mol"}:
        blocks = _split_sdf(p)
        if not blocks:
            return _validate_sdf_block(
                p.read_text(encoding="utf-8", errors="replace"), p.name, max_heavy_atoms=max_heavy_atoms
            )
        for title, block in blocks:
            ok, reason = _validate_sdf_block(block, f"{p.name} ({title})", max_heavy_atoms=max_heavy_atoms)
            if not ok:
                return False, reason
        return True, None

    return True, None


def ingest_ligands(
    inputs: list[Path | str],
    output_dir: Path | str,
    smiles_col: str = "smiles",
    name_col: str = "name",
    start_index: int = 1,
    *,
    validate_ligands: bool = True,
    rejected: list[tuple[Path, str]] | None = None,
) -> list[LigandItem]:
    """Ingest single files, multi-molecule libraries (SDF/MOL2/SMI/CSV/TSV), or folders.

    Splits multi-molecule files into isolated per-ligand directories under output_dir/<lig_id>/.
    When ``validate_ligands`` is True, protein/macromolecular structures are rejected.
    """
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    files = _expand_inputs(inputs)

    items: list[LigandItem] = []
    skipped_reasons: list[tuple[Path, str]] = []
    seen_names: set[str] = set()
    counter = start_index

    def _record_reject(src_path: Path, reason: str) -> None:
        skipped_reasons.append((src_path, reason))
        if rejected is not None:
            rejected.append((src_path, reason))

    def _next_id() -> str:
        nonlocal counter
        lig_id = f"lig_{counter:04d}"
        counter += 1
        return lig_id

    for src in files:
        ext = src.suffix.lower()
        fmt = ext.lstrip(".")

        if ext in {".sdf", ".sd"}:
            for raw_name, block in _split_sdf(src):
                if validate_ligands:
                    ok, reason = _validate_sdf_block(block, f"{src.name} ({raw_name})")
                    if not ok:
                        _record_reject(src, reason or "Rejected macromolecular SDF record.")
                        continue
                lig_id = _next_id()
                name = _unique_name(_sanitize_name(raw_name, lig_id), seen_names)
                lig_dir = out_root / lig_id
                lig_dir.mkdir(parents=True, exist_ok=True)
                dest = lig_dir / f"{name}.sdf"
                dest.write_text(block, encoding="utf-8")
                items.append(
                    LigandItem(
                        id=lig_id,
                        name=name,
                        source_path=dest,
                        format="sdf",
                        parent_id=lig_id,
                        inchikey=compute_inchikey(mol_path=dest),
                        state_label="parent",
                    )
                )

        elif ext == ".mol2":
            blocks = _split_mol2(src)
            if not blocks:
                if validate_ligands:
                    ok, reason = validate_ligand_file(src)
                    if not ok:
                        _record_reject(src, reason or "Rejected non-ligand MOL2 file.")
                        continue
                lig_id = _next_id()
                name = _unique_name(_sanitize_name(src.stem, lig_id), seen_names)
                lig_dir = out_root / lig_id
                lig_dir.mkdir(parents=True, exist_ok=True)
                dest = lig_dir / f"{name}.mol2"
                shutil.copy2(src, dest)
                items.append(
                    LigandItem(
                        id=lig_id,
                        name=name,
                        source_path=dest,
                        format="mol2",
                        parent_id=lig_id,
                        inchikey=compute_inchikey(mol_path=dest),
                        state_label="parent",
                    )
                )
            else:
                for raw_name, block in blocks:
                    if validate_ligands:
                        ok, reason = _validate_mol2_block(block, f"{src.name} ({raw_name})")
                        if not ok:
                            _record_reject(src, reason or "Rejected protein/macromolecular MOL2 record.")
                            continue
                    lig_id = _next_id()
                    name = _unique_name(_sanitize_name(raw_name, lig_id), seen_names)
                    lig_dir = out_root / lig_id
                    lig_dir.mkdir(parents=True, exist_ok=True)
                    dest = lig_dir / f"{name}.mol2"
                    dest.write_text(block, encoding="utf-8")
                    items.append(
                        LigandItem(
                            id=lig_id,
                            name=name,
                            source_path=dest,
                            format="mol2",
                            parent_id=lig_id,
                            inchikey=compute_inchikey(mol_path=dest),
                            state_label="parent",
                        )
                    )

        elif ext in {".smi", ".smiles"}:
            for raw_name, smi in _parse_smiles_file(src):
                lig_id = _next_id()
                name = _unique_name(_sanitize_name(raw_name, lig_id), seen_names)
                lig_dir = out_root / lig_id
                lig_dir.mkdir(parents=True, exist_ok=True)
                dest = lig_dir / f"{name}.smi"
                dest.write_text(f"{smi} {name}\n", encoding="utf-8")
                items.append(
                    LigandItem(
                        id=lig_id,
                        name=name,
                        source_path=dest,
                        format="smi",
                        smiles=smi,
                        parent_id=lig_id,
                        original_smiles=smi,
                        inchikey=compute_inchikey(smiles=smi),
                        state_label="parent",
                    )
                )

        elif ext in {".csv", ".tsv"}:
            for raw_name, smi in _parse_tabular_smiles(src, smiles_col=smiles_col, name_col=name_col):
                lig_id = _next_id()
                name = _unique_name(_sanitize_name(raw_name, lig_id), seen_names)
                lig_dir = out_root / lig_id
                lig_dir.mkdir(parents=True, exist_ok=True)
                dest = lig_dir / f"{name}.smi"
                dest.write_text(f"{smi} {name}\n", encoding="utf-8")
                items.append(
                    LigandItem(
                        id=lig_id,
                        name=name,
                        source_path=dest,
                        format="smi",
                        smiles=smi,
                        parent_id=lig_id,
                        original_smiles=smi,
                        inchikey=compute_inchikey(smiles=smi),
                        state_label="parent",
                    )
                )

        else:
            if validate_ligands:
                ok, reason = validate_ligand_file(src)
                if not ok:
                    _record_reject(src, reason or "Rejected protein/non-ligand file.")
                    continue
            lig_id = _next_id()
            name = _unique_name(_sanitize_name(src.stem, lig_id), seen_names)
            lig_dir = out_root / lig_id
            lig_dir.mkdir(parents=True, exist_ok=True)
            dest = lig_dir / f"{name}{ext}"
            shutil.copy2(src, dest)
            items.append(
                LigandItem(
                    id=lig_id,
                    name=name,
                    source_path=dest,
                    format=fmt,
                    needs_preparation=(ext != ".pdbqt"),
                    parent_id=lig_id,
                    inchikey=compute_inchikey(mol_path=dest),
                    state_label="parent",
                )
            )

    if rejected is None and skipped_reasons and not items:
        details = "\n".join(f"• {reason}" for _, reason in skipped_reasons)
        raise ValueError(f"No valid ligands were added. Rejected file(s):\n{details}")

    return items


@dataclass
class ParsedSmilesEntry:
    """Validation and deduplication metadata for a single pasted SMILES line."""

    line_number: int
    raw_line: str
    smiles: str
    canonical_smiles: str | None
    name: str
    valid: bool
    error: str | None = None
    duplicate_of: str | None = None
    unspecified_chiral_centers: int = 0


def _split_pasted_smiles_line(line: str, idx: int, default_prefix: str) -> tuple[str, str]:
    """Parse a CSV, TSV, or whitespace-delimited SMILES [name] line."""
    if "\t" in line:
        parts = [p.strip().strip('"') for p in line.split("\t") if p.strip()]
    elif "," in line:
        parts = [p.strip().strip('"') for p in next(csv.reader([line])) if p.strip()]
    else:
        parts = line.split()
    if not parts:
        return "", f"{default_prefix}_{idx}"
    smi = parts[0]
    name = parts[1] if len(parts) > 1 else f"{default_prefix}_{idx}"
    return smi, name


def parse_pasted_smiles(
    text: str,
    *,
    deduplicate: bool = True,
    default_prefix: str = "cpd",
    existing_canonical_smiles: set[str] | None = None,
) -> list[ParsedSmilesEntry]:
    """Parse, validate, canonicalize, and optionally deduplicate pasted SMILES text."""
    try:
        from rdkit import Chem, RDLogger

        has_rdkit = True
    except ImportError:
        Chem = None  # type: ignore[assignment]
        RDLogger = None  # type: ignore[assignment]
        has_rdkit = False

    entries: list[ParsedSmilesEntry] = []
    seen_canonical: dict[str, str] = {s: "existing library" for s in (existing_canonical_smiles or set()) if s}
    name_is_first = False
    header_checked = False
    seq = 0

    for line_no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if not header_checked:
            header_checked = True
            low = stripped.lower()
            if any(sep in stripped for sep in (",", "\t")) and ("smiles" in low or low.startswith("smi")):
                if "\t" in stripped:
                    hdr = [p.strip().lower() for p in stripped.split("\t")]
                else:
                    hdr = [p.strip().lower() for p in next(csv.reader([stripped]))]
                if len(hdr) >= 2 and hdr[0] in {"name", "id", "title", "compound_id", "ligand"} and hdr[1] in {"smiles", "smi", "canonical_smiles"}:
                    name_is_first = True
                    continue
                if hdr[0] in {"smiles", "smi", "canonical_smiles"}:
                    continue

        seq += 1
        smi, name = _split_pasted_smiles_line(stripped, seq, default_prefix)
        if name_is_first and any(sep in stripped for sep in (",", "\t")):
            sep_char = "\t" if "\t" in stripped else ","
            parts = [p.strip().strip('"') for p in (stripped.split("\t") if sep_char == "\t" else next(csv.reader([stripped])))]
            if len(parts) >= 2:
                name, smi = parts[0], parts[1]

        if not smi:
            entries.append(
                ParsedSmilesEntry(
                    line_number=line_no,
                    raw_line=raw,
                    smiles="",
                    canonical_smiles=None,
                    name=name,
                    valid=False,
                    error="Empty SMILES",
                )
            )
            continue

        if has_rdkit and Chem is not None and RDLogger is not None:
            RDLogger.DisableLog("rdApp.error")
            try:
                mol = Chem.MolFromSmiles(smi)
            finally:
                RDLogger.EnableLog("rdApp.error")
            if mol is None:
                entries.append(
                    ParsedSmilesEntry(
                        line_number=line_no,
                        raw_line=raw,
                        smiles=smi,
                        canonical_smiles=None,
                        name=name,
                        valid=False,
                        error="Invalid SMILES syntax",
                    )
                )
                continue
            can = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
            centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True)
            unspec = sum(1 for _i, lbl in centers if lbl == "?")
        else:
            can = smi
            unspec = 0

        dup_of: str | None = None
        if deduplicate and can in seen_canonical:
            dup_of = seen_canonical[can]
        else:
            seen_canonical[can] = name

        entries.append(
            ParsedSmilesEntry(
                line_number=line_no,
                raw_line=raw,
                smiles=smi,
                canonical_smiles=can,
                name=name,
                valid=True,
                duplicate_of=dup_of,
                unspecified_chiral_centers=unspec,
            )
        )
    return entries


def enumerate_stereoisomers_smiles(smiles: str, max_isomers: int = 4) -> list[str]:
    """Enumerate up to max_isomers unique stereoisomers for a SMILES with undefined chiral centers."""
    try:
        from rdkit import Chem
    except ImportError:
        return [smiles]

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return [smiles]
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True)
    if not any(lbl == "?" for _i, lbl in centers):
        return [Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)]

    limit = max(1, int(max_isomers))
    isomers: list = []
    try:
        from rdkit.Chem.rdEnumerateStereoisomers import (
            StereoEnumerationOptions,
            StereoisomerEnumerator,
        )

        opts = StereoEnumerationOptions()
        opts.tryEmbedding = False
        opts.unique = True
        opts.maxIsomers = limit
        enumerator = StereoisomerEnumerator(mol, opts)
        isomers = list(iter(enumerator.next, None))
    except ImportError:
        try:
            from rdkit.Chem.EnumerateStereoisomers import (
                EnumerateStereoisomers,
                StereoEnumerationOptions,
            )

            opts = StereoEnumerationOptions(
                tryEmbedding=False,
                unique=True,
                maxIsomers=limit,
            )
            isomers = list(EnumerateStereoisomers(mol, options=opts))
        except ImportError:
            return [smiles]

    if not isomers:
        return [Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)]
    return [Chem.MolToSmiles(iso, canonical=True, isomericSmiles=True) for iso in isomers[:limit]]


def ingest_pasted_smiles(
    text: str,
    output_dir: Path | str,
    *,
    deduplicate: bool = True,
    start_index: int = 1,
    enumerate_stereoisomers: bool = False,
    max_stereoisomers: int = 4,
    existing_canonical_smiles: set[str] | None = None,
    reference_path: Path | str | None = None,
) -> tuple[list[LigandItem], list[ParsedSmilesEntry]]:
    """Ingest pasted SMILES lines into isolated ligand folders with live MedChem descriptors."""
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    parsed = parse_pasted_smiles(
        text,
        deduplicate=deduplicate,
        existing_canonical_smiles=existing_canonical_smiles,
    )
    items: list[LigandItem] = []
    seen_names: set[str] = set()
    counter = start_index

    for entry in parsed:
        if not entry.valid or entry.duplicate_of is not None:
            continue
        base_smi = entry.canonical_smiles or entry.smiles
        if enumerate_stereoisomers and entry.unspecified_chiral_centers > 0:
            iso_list = enumerate_stereoisomers_smiles(base_smi, max_isomers=max_stereoisomers)
        else:
            iso_list = [base_smi]

        entry_parent_id = f"lig_{counter:04d}"
        for iso_idx, iso_smi in enumerate(iso_list, start=1):
            lig_id = f"lig_{counter:04d}"
            counter += 1
            raw_name = f"{entry.name}_iso{iso_idx}" if len(iso_list) > 1 else entry.name
            name = _unique_name(_sanitize_name(raw_name, lig_id), seen_names)
            lig_dir = out_root / lig_id
            lig_dir.mkdir(parents=True, exist_ok=True)
            dest = lig_dir / f"{name}.smi"
            dest.write_text(f"{iso_smi} {name}\n", encoding="utf-8")
            item = LigandItem(
                id=lig_id,
                name=name,
                source_path=dest,
                format="smi",
                smiles=iso_smi,
                parent_id=entry_parent_id,
                original_smiles=entry.smiles,
                inchikey=compute_inchikey(smiles=iso_smi),
                state_label=f"iso{iso_idx}" if len(iso_list) > 1 else "parent",
                descriptors=compute_descriptors(
                    smiles=iso_smi,
                    reference_path=reference_path,
                ),
            )
            items.append(item)

    return items, parsed


def expand_undefined_stereoisomers(
    items: list[LigandItem],
    output_dir: Path | str,
    *,
    max_stereoisomers: int = 4,
) -> list[LigandItem]:
    """Return expanded ligand list enumerating undefined chiral centers (up to max_stereoisomers)."""
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    seen_names = {i.name for i in items}
    next_idx = len(items) + 1
    for existing in items:
        m = re.search(r"(\d+)$", existing.id)
        if m:
            next_idx = max(next_idx, int(m.group(1)) + 1)

    expanded: list[LigandItem] = []
    for item in items:
        if item.smiles and item.descriptors.unspecified_chiral_centers > 0:
            iso_list = enumerate_stereoisomers_smiles(item.smiles, max_isomers=max_stereoisomers)
            if len(iso_list) > 1:
                parent_id = item.parent_id or item.id
                orig_smi = item.original_smiles or (item.smiles or "")
                item.parent_id = parent_id
                item.original_smiles = orig_smi
                item.state_label = "iso1"
                item.smiles = iso_list[0]
                item.inchikey = compute_inchikey(smiles=iso_list[0])
                item.descriptors = compute_descriptors(smiles=iso_list[0])
                expanded.append(item)
                for iso_idx, iso_smi in enumerate(iso_list[1:], start=2):
                    lig_id = f"lig_{next_idx:04d}"
                    next_idx += 1
                    name = _unique_name(_sanitize_name(f"{item.name}_iso{iso_idx}", lig_id), seen_names)
                    lig_dir = out_root / lig_id
                    lig_dir.mkdir(parents=True, exist_ok=True)
                    dest = lig_dir / f"{name}.smi"
                    dest.write_text(f"{iso_smi} {name}\n", encoding="utf-8")
                    expanded.append(
                        LigandItem(
                            id=lig_id,
                            name=name,
                            source_path=dest,
                            format="smi",
                            smiles=iso_smi,
                            parent_id=parent_id,
                            original_smiles=orig_smi,
                            inchikey=compute_inchikey(smiles=iso_smi),
                            state_label=f"iso{iso_idx}",
                            descriptors=compute_descriptors(smiles=iso_smi),
                        )
                    )
                continue
        expanded.append(item)
    return expanded


def _standardize_rdkit_mol(
    mol,
    *,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
):
    """Normalize functional groups, optionally strip counterions, and canonicalize tautomer."""
    try:
        from rdkit.Chem.MolStandardize import rdMolStandardize

        mol = rdMolStandardize.Cleanup(mol)
        if strip_salts:
            mol = rdMolStandardize.LargestFragmentChooser(preferOrganic=True).choose(mol)
        if standardize_tautomers:
            te = rdMolStandardize.TautomerEnumerator()
            te.SetRemoveSp3Stereo(False)
            te.SetRemoveBondStereo(False)
            te.SetMaxTautomers(256)
            te.SetMaxTransforms(256)
            mol = te.Canonicalize(mol)
    except Exception:  # noqa: BLE001
        pass
    return mol


def _rdkit_embed_3d_sdf(
    smiles: str | None,
    src: Path,
    out_sdf: Path,
    *,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
) -> bool:
    """Standardize and use RDKit ETKDGv3 + MMFF94/UFF when available to generate a 3D SDF."""
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem
    except ImportError:
        return False

    try:
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None and src.suffix.lower() in {".sdf", ".sd", ".mol"}:
            mol = Chem.MolFromMolFile(str(src), removeHs=False)
        if mol is None:
            return False

        mol = _standardize_rdkit_mol(
            mol,
            strip_salts=strip_salts,
            standardize_tautomers=standardize_tautomers,
        )
        mol = Chem.AddHs(mol)
        params = AllChem.ETKDGv3()
        params.randomSeed = 42
        if AllChem.EmbedMolecule(mol, params) != 0:
            if AllChem.EmbedMolecule(mol, useRandomCoords=True) != 0:
                return False
        if AllChem.MMFFHasAllMoleculeParams(mol):
            AllChem.MMFFOptimizeMolecule(mol)
        else:
            AllChem.UFFOptimizeMolecule(mol)

        writer = Chem.SDWriter(str(out_sdf))
        writer.write(mol)
        writer.close()
        return out_sdf.is_file() and out_sdf.stat().st_size > 0
    except Exception:  # noqa: BLE001
        return False


def _is_2d_mol_file(path: Path) -> bool:
    """Detect whether an MDL .sdf / .mol file lacks 3D Z coordinates."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 5:
        return False
    if len(lines[1]) >= 22 and lines[1][20:22].strip().upper() == "2D":
        return True
    counts_line = lines[3]
    try:
        num_atoms = int(counts_line[:3].strip())
    except ValueError:
        return False
    z_coords: list[float] = []
    for atom_line in lines[4 : 4 + num_atoms]:
        parts = atom_line.split()
        if len(parts) >= 3:
            try:
                z_coords.append(float(parts[2]))
            except ValueError:
                pass
    return bool(z_coords) and all(abs(z) < 1e-6 for z in z_coords)


def _meeko_pdbqt_with_reason(input_sdf_or_pdb: Path, out_pdbqt: Path) -> tuple[bool, str | None]:
    """Generate PDBQT with Meeko if RDKit + Meeko are installed, returning (ok, reason)."""
    try:
        from meeko import MoleculePreparation, PDBQTWriterLegacy
        from rdkit import Chem
    except ImportError as exc:
        return False, f"missing dependency ({exc})"

    try:
        ext = input_sdf_or_pdb.suffix.lower()
        mol = None
        if ext in {".sdf", ".sd", ".mol"}:
            mol = Chem.MolFromMolFile(str(input_sdf_or_pdb), removeHs=False)
        elif ext == ".pdb":
            mol = Chem.MolFromPDBFile(str(input_sdf_or_pdb), removeHs=False)
        if mol is None:
            return False, f"RDKit could not parse {input_sdf_or_pdb.name}"

        prep = MoleculePreparation()
        setups = prep.prepare(mol)
        if not setups:
            return False, "Meeko returned no molecule setup"
        pdbqt_str, is_ok, err = PDBQTWriterLegacy.write_string(setups[0])
        if not is_ok or not pdbqt_str.strip():
            return False, f"Meeko write failed ({err or 'empty output'})"
        out_pdbqt.write_text(pdbqt_str, encoding="utf-8")
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _meeko_pdbqt(input_sdf_or_pdb: Path, out_pdbqt: Path) -> bool:
    """Generate PDBQT with Meeko if RDKit + Meeko are installed."""
    ok, _reason = _meeko_pdbqt_with_reason(input_sdf_or_pdb, out_pdbqt)
    return ok


def _standardize_smiles_rdkit(
    smiles: str,
    *,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
) -> str:
    """Standardize a SMILES string (salt stripping + canonical tautomer) via RDKit if available."""
    if not smiles or not smiles.strip():
        return smiles
    try:
        from rdkit import Chem

        mol = Chem.MolFromSmiles(smiles.strip())
        if mol is None:
            return smiles.strip()
        mol = _standardize_rdkit_mol(
            mol,
            strip_salts=strip_salts,
            standardize_tautomers=standardize_tautomers,
        )
        return Chem.MolToSmiles(mol, isomericSmiles=True)
    except Exception:  # noqa: BLE001
        return smiles.strip()


def _protonate_smiles_dimorphite(smiles: str, ph: float) -> tuple[str | None, str | None]:
    """Protonate SMILES at target pH using dimorphite_dl (v2 or v1), returning (smiles, error)."""
    if not smiles or not smiles.strip():
        return None, "no SMILES available"
    try:
        import dimorphite_dl  # type: ignore[import-not-found]
    except ImportError as exc:
        return None, f"dimorphite-dl not installed ({exc})"

    ph_min = max(0.0, float(ph) - 0.5)
    ph_max = min(14.0, float(ph) + 0.5)
    try:
        if hasattr(dimorphite_dl, "protonate_smiles"):
            variants = dimorphite_dl.protonate_smiles(
                smiles.strip(),
                ph_min=ph_min,
                ph_max=ph_max,
                max_variants=1,
            )
            if variants and variants[0]:
                return str(variants[0]).strip(), None
            return None, "dimorphite-dl returned no protonation variants"
        if hasattr(dimorphite_dl, "DimorphiteDL"):
            dl = dimorphite_dl.DimorphiteDL(min_ph=ph_min, max_ph=ph_max, max_variants=1)
            variants = dl.protonate(smiles.strip())
            if variants and variants[0]:
                return str(variants[0]).strip(), None
            return None, "dimorphite-dl returned no protonation variants"
        return None, "unsupported dimorphite-dl API"
    except Exception as exc:  # noqa: BLE001
        return None, f"dimorphite-dl failed ({exc})"


def prepare_ligand(
    item: LigandItem,
    work_dir: Path | str,
    ph: float = 7.4,
    protonate: bool = True,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
    protonation_backend: str = "auto",
    tools: ToolRegistry | None = None,
    runner: TaskRunner | None = None,
    project: Project | None = None,
) -> LigandItem:
    """Prepare a single LigandItem into standardized/protonated 3D SDF, PDB, PDBQT, and descriptors."""
    wdir = Path(work_dir)
    wdir.mkdir(parents=True, exist_ok=True)
    tools = tools or ToolRegistry()
    runner = runner or TaskRunner()
    item.status = LigandStatus.PREPARING
    item.error = None
    item.prep_note = ""

    try:
        src = Path(item.source_path)
        if not src.is_file():
            raise FileNotFoundError(f"Missing ligand file: {src}")

        if item.format == "pdbqt" and not item.needs_preparation:
            prepared_pdbqt = wdir / f"{item.name}.pdbqt"
            if src.resolve() != prepared_pdbqt.resolve():
                shutil.copy2(src, prepared_pdbqt)
            sanitize_ligand_pdbqt(prepared_pdbqt)
            prepared_pdb = wdir / f"{item.name}_h.pdb"
            StructureInfo(prepared_pdbqt).save_as_pdb(prepared_pdb)
            item.prepared_pdbqt = prepared_pdbqt
            item.prepared_pdb = prepared_pdb
            item.protonation_backend = "prebuilt"
            item.prep_backend = "prebuilt"
            item.prep_note = ""
            obabel_bin = tools.find_executable("obabel")
            if not item.smiles:
                item.smiles = perceive_smiles(prepared_pdb, obabel_bin=obabel_bin) or perceive_smiles(
                    prepared_pdbqt, obabel_bin=obabel_bin
                )
            item.descriptors = compute_descriptors(
                ligand_path=prepared_pdb,
                smiles=item.smiles,
                structure_path=prepared_pdbqt,
                obabel_bin=obabel_bin,
                reference_path=project.reference_ligand if project is not None else None,
            )
            item.status = LigandStatus.READY
            return item

        obabel = tools.find_executable("obabel")
        if obabel is None:
            raise RuntimeError("Open Babel ('obabel') executable not found in PATH or bundled tools")

        req_prot_backend = (protonation_backend or "auto").strip().lower()
        notes: list[str] = []
        used_dimorphite = False
        dimorphite_sdf: Path | None = None

        if not protonate:
            item.protonation_backend = "disabled"
        elif req_prot_backend in {"auto", "dimorphite_dl"}:
            cand_smi = item.smiles or perceive_smiles(src, obabel_bin=obabel)
            std_smi = _standardize_smiles_rdkit(
                cand_smi or "",
                strip_salts=strip_salts,
                standardize_tautomers=standardize_tautomers,
            )
            prot_smi, dl_err = _protonate_smiles_dimorphite(std_smi, ph)
            if prot_smi:
                dl_out = wdir / f"{item.name}_dimorphite_3d.sdf"
                if _rdkit_embed_3d_sdf(
                    prot_smi,
                    src,
                    dl_out,
                    strip_salts=strip_salts,
                    standardize_tautomers=False,
                ):
                    used_dimorphite = True
                    dimorphite_sdf = dl_out
                    item.protonation_backend = "dimorphite_dl"
                    if not item.original_smiles and cand_smi:
                        item.original_smiles = cand_smi
                    item.smiles = _standardize_smiles_rdkit(
                        prot_smi,
                        strip_salts=strip_salts,
                        standardize_tautomers=False,
                    )
                    if project is not None:
                        project.record_tool("dimorphite-dl")
                        project.record_tool("rdkit")
                elif req_prot_backend == "dimorphite_dl":
                    notes.append("Dimorphite-DL fallback: RDKit 3D embedding failed")
            elif req_prot_backend == "dimorphite_dl" and dl_err:
                notes.append(f"Dimorphite-DL fallback: {dl_err}")

        obabel_env = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "1")}
        prepared_sdf = wdir / f"{item.name}_h.sdf"
        has_prepared_sdf = False
        current_input = src
        needs_3d = item.format in {"smi", "smiles", "csv", "tsv", "cml"}

        if used_dimorphite and dimorphite_sdf is not None:
            shutil.copy2(dimorphite_sdf, prepared_sdf)
            has_prepared_sdf = True
            needs_3d = False
            current_input = prepared_sdf
        else:
            if protonate:
                item.protonation_backend = "obabel"
            is_mdl = item.format in {"sdf", "sd", "mol"}
            is_2d_mdl = is_mdl and _is_2d_mol_file(src)
            if needs_3d or is_2d_mdl:
                rdkit_sdf = wdir / f"{item.name}_3d.sdf"
                if _rdkit_embed_3d_sdf(
                    item.smiles,
                    src,
                    rdkit_sdf,
                    strip_salts=strip_salts,
                    standardize_tautomers=standardize_tautomers,
                ):
                    current_input = rdkit_sdf
                    needs_3d = False
                    if project is not None:
                        project.record_tool("rdkit")
                elif is_2d_mdl:
                    needs_3d = True

            # Open Babel ignores -p deprotonation when --gen3d runs in the same command, so
            # materialize 3D coordinates first when RDKit embedding did not run.
            if needs_3d:
                obabel_3d_sdf = wdir / f"{item.name}_3d.sdf"
                cmd_3d = [str(obabel), str(current_input), "-O", str(obabel_3d_sdf), "--gen3d"]
                if strip_salts:
                    cmd_3d.append("-r")
                res_3d = runner.run(TaskSpec(name=f"obabel_3d:{item.id}", command=cmd_3d, cwd=wdir, env=obabel_env))
                if (
                    res_3d.ok
                    and obabel_3d_sdf.is_file()
                    and obabel_3d_sdf.stat().st_size > 0
                    and "M  END" in obabel_3d_sdf.read_text(encoding="utf-8", errors="replace")
                ):
                    current_input = obabel_3d_sdf
                    needs_3d = False
                    if project is not None:
                        project.record_tool("obabel")

            # Generate pH-protonated (and optionally desalted) 3D SDF first so Meeko receives
            # the exact protonated 3D state with full bond orders; then derive PDB from it.
            cmd_sdf = [str(obabel), str(current_input), "-O", str(prepared_sdf)]
            if needs_3d:
                cmd_sdf.append("--gen3d")
            if strip_salts:
                cmd_sdf.append("-r")
            if protonate:
                cmd_sdf.extend(["-p", f"{ph:.2f}"])
            else:
                cmd_sdf.append("-h")

            res_sdf = runner.run(TaskSpec(name=f"obabel_sdf:{item.id}", command=cmd_sdf, cwd=wdir, env=obabel_env))
            has_prepared_sdf = (
                res_sdf.ok
                and prepared_sdf.is_file()
                and prepared_sdf.stat().st_size > 0
                and "M  END" in prepared_sdf.read_text(encoding="utf-8", errors="replace")
            )

        prepared_pdb = wdir / f"{item.name}_h.pdb"
        if has_prepared_sdf:
            cmd_pdb = [str(obabel), str(prepared_sdf), "-O", str(prepared_pdb)]
        else:
            cmd_pdb = [str(obabel), str(current_input), "-O", str(prepared_pdb)]
            if needs_3d:
                cmd_pdb.append("--gen3d")
            if strip_salts:
                cmd_pdb.append("-r")
            if protonate:
                cmd_pdb.extend(["-p", f"{ph:.2f}"])
            else:
                cmd_pdb.append("-h")

        res_pdb = runner.run(TaskSpec(name=f"obabel_pdb:{item.id}", command=cmd_pdb, cwd=wdir, env=obabel_env))
        if not res_pdb.ok or not prepared_pdb.is_file() or prepared_pdb.stat().st_size == 0:
            raise RuntimeError(res_pdb.stderr or res_pdb.error or "Failed to generate 3D PDB")
        if project is not None:
            project.record_tool("obabel")

        prepared_pdbqt = wdir / f"{item.name}_h.pdbqt"
        qt_source = prepared_sdf if has_prepared_sdf else prepared_pdb
        meeko_ok, meeko_reason = _meeko_pdbqt_with_reason(qt_source, prepared_pdbqt)
        if meeko_ok:
            item.prep_backend = "meeko"
            if project is not None:
                project.record_tool("meeko")
        else:
            cmd_pdbqt = [str(obabel), str(qt_source), "-O", str(prepared_pdbqt)]
            res_qt = runner.run(TaskSpec(name=f"obabel_pdbqt:{item.id}", command=cmd_pdbqt, cwd=wdir, env=obabel_env))
            if not res_qt.ok or not prepared_pdbqt.is_file() or prepared_pdbqt.stat().st_size == 0:
                raise RuntimeError(res_qt.stderr or res_qt.error or "Failed to generate PDBQT")
            item.prep_backend = "obabel"
            notes.append(f"Meeko fallback: {meeko_reason}" if meeko_reason else "Meeko fallback")
            if project is not None:
                project.record_tool("obabel")
        item.prep_note = "; ".join(notes)

        sanitize_ligand_pdbqt(prepared_pdbqt)
        item.prepared_pdb = prepared_pdb
        item.prepared_sdf = prepared_sdf if has_prepared_sdf else None
        item.prepared_pdbqt = prepared_pdbqt
        desc_src = prepared_sdf if has_prepared_sdf else src
        perceived = perceive_smiles(desc_src, obabel_bin=obabel) or perceive_smiles(prepared_pdb, obabel_bin=obabel)
        if not item.original_smiles and item.smiles:
            item.original_smiles = item.smiles
        if perceived and not used_dimorphite and (not item.smiles or strip_salts or standardize_tautomers):
            item.smiles = perceived
        if not item.parent_id:
            item.parent_id = item.id
        if not item.state_label:
            item.state_label = "parent"
        if item.smiles:
            item.standardized_smiles = item.smiles
        if not item.state_id:
            item.state_id = f"{item.effective_parent_id}:{item.state_label}"
        if not item.conformer_id:
            item.conformer_id = "conf_01"
        if not item.atom_map_id:
            basis = (item.standardized_smiles or item.smiles or "") + "|"
            if has_prepared_sdf and prepared_sdf.is_file():
                basis += prepared_sdf.read_text(encoding="utf-8", errors="replace")[:4000]
            item.atom_map_id = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]
        refreshed_ik = ""
        if has_prepared_sdf:
            refreshed_ik = compute_inchikey(mol_path=desc_src)
        if not refreshed_ik:
            refreshed_ik = compute_inchikey(smiles=item.smiles, mol_path=desc_src)
        if refreshed_ik:
            item.inchikey = refreshed_ik
        item.descriptors = compute_descriptors(
            ligand_path=desc_src,
            smiles=item.smiles,
            structure_path=prepared_pdb,
            obabel_bin=obabel,
            reference_path=project.reference_ligand if project is not None else None,
        )
        item.status = LigandStatus.READY
        return item

    except Exception as exc:  # noqa: BLE001
        item.status = LigandStatus.FAILED
        item.error = str(exc)
        return item


def prepare_ligand_batch(
    items: list[LigandItem],
    project: Project,
    ph: float = 7.4,
    protonate: bool = True,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
    protonation_backend: str = "auto",
    max_workers: int = 1,
    skip_failed: bool = True,
    tools: ToolRegistry | None = None,
    cancel_event: Any | None = None,
    on_progress: Callable[[int, int, TaskResult], None] | None = None,
) -> list[LigandItem]:
    """Prepare a series of ligands concurrently or sequentially via BatchExecutor."""
    tools = tools or ToolRegistry()
    executor = BatchExecutor(max_workers=max_workers, skip_failed=skip_failed, cancel_event=cancel_event)
    tasks: list[TaskSpec] = []
    for item in items:
        if item.status == LigandStatus.SKIPPED:
            continue
        work_dir = project.ligand_input_dir(item.id)
        tasks.append(
            TaskSpec(
                name=f"prep_ligand:{item.id}",
                callable_fn=prepare_ligand,
                args=(item, work_dir),
                kwargs={
                    "ph": ph,
                    "protonate": protonate,
                    "strip_salts": strip_salts,
                    "standardize_tautomers": standardize_tautomers,
                    "protonation_backend": protonation_backend,
                    "tools": tools,
                    "project": project,
                },
            )
        )
    executor.run_all(tasks, on_progress=on_progress)
    return items
