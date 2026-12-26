"""PDB/PQR post-processing writers and AutoDock Vina PDBQT sanitizers."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from carbondock.chemistry.structure import AtomRecord


_LIGAND_PDBQT_TAGS: tuple[str, ...] = (
    "REMARK",
    "ROOT",
    "ENDROOT",
    "BRANCH",
    "ENDBRANCH",
    "TORSDOF",
    "ATOM  ",
    "HETATM",
)
_RECEPTOR_PDBQT_TAGS: tuple[str, ...] = ("REMARK", "ATOM  ", "HETATM", "TER ")


def resolve_altlocs(atoms: Iterable[AtomRecord]) -> list[AtomRecord]:
    """Keep a single deterministic conformer per (chain, res_name, res_seq, icode, atom_name)."""
    from carbondock.chemistry.structure import AtomRecord

    best: dict[tuple[str, str, str, str, str], AtomRecord] = {}
    order: list[tuple[str, str, str, str, str]] = []
    for atom in atoms:
        key = (atom.chain, atom.res_name, atom.res_seq, atom.icode, atom.name.strip().upper())
        if key not in best:
            best[key] = atom
            order.append(key)
            continue
        cur = best[key]
        if atom.occupancy > cur.occupancy or (
            atom.occupancy == cur.occupancy
            and cur.alt_loc not in {"", "A"}
            and atom.alt_loc in {"", "A"}
        ):
            best[key] = atom
    resolved: list[AtomRecord] = []
    for key in order:
        a = best[key]
        resolved.append(
            AtomRecord(
                record=a.record,
                serial=a.serial,
                name=a.name,
                alt_loc="",
                res_name=a.res_name,
                chain=a.chain,
                res_seq=a.res_seq,
                icode=a.icode,
                x=a.x,
                y=a.y,
                z=a.z,
                occupancy=a.occupancy,
                b_factor=a.b_factor,
                element=a.element,
                charge=a.charge,
                ad4_type=a.ad4_type,
            )
        )
    return resolved


def _parse_sel_key(selection: str) -> tuple[str, str, str] | None:
    parts = [p.strip() for p in selection.split(":")]
    if len(parts) == 3:
        return (parts[0], parts[1], parts[2])
    if len(parts) == 2:
        match = re.match(r"^([A-Za-z0-9]+?)(-?\d+[A-Za-z]?)$", parts[1])
        if match:
            return (parts[0], match.group(1), match.group(2))
    return None


def merge_metals_into_pqr(
    original_pdb: Path | str,
    pqr_file: Path | str,
    output_pdb: Path | str,
    metals: list[tuple[str, str, float]],
    clash_cutoff: float = 2.8,
    *,
    kept_cofactors: list[str] | None = None,
    kept_waters: list[tuple[str, str, str]] | None = None,
    selected_chains: list[str] | None = None,
) -> Path:
    """Re-insert metal ions, optional cofactors, and waters from original_pdb into pqr_file.

    Normalize PQR atom names, charges, and element columns, and strip clashing hydrogens.
    """
    from carbondock.chemistry.structure import (
        METAL_PROPERTIES,
        AtomRecord,
        StructureInfo,
        _parse_pqr_line,
    )

    orig = StructureInfo(original_pdb)
    chain_filter = set(selected_chains) if selected_chains else None
    pqr_lines = Path(pqr_file).read_text(encoding="utf-8", errors="replace").splitlines()
    pqr_atoms: list[AtomRecord] = []
    for line in pqr_lines:
        parsed = _parse_pqr_line(line)
        if parsed is not None:
            if chain_filter is not None and parsed.record == "ATOM" and parsed.chain not in chain_filter:
                continue
            pqr_atoms.append(parsed)

    extra_atoms: list[AtomRecord] = []
    metal_atoms: list[AtomRecord] = []
    if metals:
        charge_by_key: dict[tuple[str, str], float] = {}
        charge_by_elem: dict[str, float] = {}
        for chain, res_label, charge in metals:
            charge_by_key[(chain, res_label)] = float(charge)
            elem = re.sub(r"[^A-Za-z]", "", res_label[:3]).lower()
            if elem and elem not in charge_by_elem:
                charge_by_elem[elem] = float(charge)

        for a in orig.atoms:
            if chain_filter is not None and a.chain not in chain_filter:
                continue
            rlabel = f"{a.res_name}{a.res_seq}"
            chg = charge_by_key.get((a.chain, rlabel))
            if chg is None and a.element.lower() in charge_by_elem and a.res_name.upper() in METAL_PROPERTIES:
                chg = charge_by_elem[a.element.lower()]
            if chg is not None:
                metal_atoms.append(
                    AtomRecord(
                        record="HETATM",
                        serial=a.serial,
                        name=a.name,
                        alt_loc="",
                        res_name=a.res_name,
                        chain=a.chain,
                        res_seq=a.res_seq,
                        icode=a.icode,
                        x=a.x,
                        y=a.y,
                        z=a.z,
                        occupancy=a.occupancy,
                        b_factor=a.b_factor,
                        element=a.element,
                        charge=chg,
                    )
                )
        metal_atoms = resolve_altlocs(metal_atoms)
        extra_atoms.extend(metal_atoms)

    if kept_cofactors:
        cof_keys = {k for s in kept_cofactors if (k := _parse_sel_key(s)) is not None}
        cof_atoms = [
            a for a in orig.atoms
            if a.residue_key in cof_keys and (chain_filter is None or a.chain in chain_filter)
        ]
        extra_atoms.extend(resolve_altlocs(cof_atoms))

    if kept_waters:
        wat_keys = set(kept_waters)
        wat_atoms = [
            a for a in orig.atoms
            if a.residue_key in wat_keys and (chain_filter is None or a.chain in chain_filter)
        ]
        extra_atoms.extend(resolve_altlocs(wat_atoms))

    if extra_atoms:
        cutoff_sq = clash_cutoff * clash_cutoff
        filtered_pqr: list[AtomRecord] = []
        clash_targets = metal_atoms
        for patom in pqr_atoms:
            if clash_targets and patom.is_hydrogen and any(
                (patom.x - m.x) ** 2 + (patom.y - m.y) ** 2 + (patom.z - m.z) ** 2 < cutoff_sq
                for m in clash_targets
            ):
                continue
            filtered_pqr.append(patom)
        pqr_atoms = filtered_pqr + extra_atoms

    out = Path(output_pdb)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for idx, atom in enumerate(pqr_atoms, start=1):
        atom.serial = idx
        lines.append(atom.format_pdb_line())
    lines.append("END\n")
    out.write_text("".join(lines), encoding="utf-8")
    return out


def _sanitize_pdbqt(
    pdbqt_path: Path | str,
    allowed_prefixes: tuple[str, ...],
    exact_lines: frozenset[str] = frozenset(),
) -> Path:
    path = Path(pdbqt_path)
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    kept: list[str] = []
    changed = False
    for line in raw_lines:
        if not line.strip():
            changed = True
            continue
        if line.startswith(allowed_prefixes) or line.strip() in exact_lines:
            kept.append(line)
        else:
            changed = True
    if changed:
        path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return path


def sanitize_ligand_pdbqt(pdbqt_path: Path | str) -> Path:
    """Strip tags rejected by AutoDock Vina 1.2+ (e.g. COMPND/AUTHOR/END/CONECT) from ligand PDBQT."""
    return _sanitize_pdbqt(pdbqt_path, _LIGAND_PDBQT_TAGS)


def sanitize_receptor_pdbqt(pdbqt_path: Path | str) -> Path:
    """Strip tags rejected by AutoDock Vina 1.2+ (e.g. COMPND/AUTHOR/ROOT/END) from receptor PDBQT."""
    return _sanitize_pdbqt(pdbqt_path, _RECEPTOR_PDBQT_TAGS, exact_lines=frozenset({"TER"}))
