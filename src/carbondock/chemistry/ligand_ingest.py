"""Multi-format ligand ingestion, splitting, validation, Paste SMILES, and stereo expansion."""

from __future__ import annotations

from collections.abc import Sequence
import csv
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from typing import Any

from carbondock.chemistry.filters import compute_descriptors
from carbondock.chemistry.pose_reconstruct import compute_inchikey
from carbondock.chemistry.structure import STANDARD_AA, StructureInfo
from carbondock.core.models import LigandItem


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


def _expand_inputs(inputs: Sequence[Path | str]) -> list[Path]:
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
    inputs: Sequence[Path | str],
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
            rd_logger: Any = RDLogger
            rd_logger.DisableLog("rdApp.error")
            try:
                mol = Chem.MolFromSmiles(smi)
            finally:
                rd_logger.EnableLog("rdApp.error")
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
