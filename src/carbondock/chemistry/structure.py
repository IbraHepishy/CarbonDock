"""Pure-Python PDB / PDBQT / PQR structure parser replacing MolKit PDBINFO & Fix_PQR."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Iterable


STANDARD_AA = frozenset(
    {
        "CYS", "ILE", "SER", "VAL", "GLN", "LYS", "ASN", "PRO", "THR", "PHE",
        "ALA", "HIS", "GLY", "ASP", "LEU", "ARG", "TRP", "GLU", "TYR", "MET",
        "HID", "HSP", "HIE", "HIP", "CYX", "CSS", "MSE", "SEC", "PYL",
    }
)

WATER_RESIDUES = frozenset({"HOH", "WAT", "SOL", "TIP3", "TIP4", "DOD"})

# Default metal ion charge and radius
METAL_PROPERTIES: dict[str, tuple[float, float]] = {
    "MG": (2.000, 1.700),
    "AL": (3.000, 2.050),
    "SI": (4.000, 2.000),
    "CA": (2.000, 1.973),
    "MN": (2.000, 1.700),
    "FE": (2.000, 1.700),
    "CO": (2.000, 1.700),
    "NI": (3.000, 1.700),
    "CU": (2.000, 1.700),
    "ZN": (2.000, 1.700),
}

DETECTABLE_METALS = frozenset({"MN", "MG", "CA", "FE", "CO", "NI", "CU", "AL"})

_AD4_TYPE_TO_ELEMENT = {
    "HD": "H",
    "HS": "H",
    "A": "C",
    "OA": "O",
    "OS": "O",
    "NA": "N",
    "NS": "N",
    "SA": "S",
}


def _infer_element(raw_tail: str, atom_name: str, is_pdbqt: bool, res_name: str = "") -> str:
    """Infer chemical element symbol from PDB cols 77-78, PDBQT type, or atom name."""
    token = raw_tail.strip()
    if is_pdbqt and token in _AD4_TYPE_TO_ELEMENT:
        return _AD4_TYPE_TO_ELEMENT[token]
    if token:
        cleaned = re.sub(r"[^A-Za-z]", "", token)
        if is_pdbqt and cleaned in _AD4_TYPE_TO_ELEMENT:
            return _AD4_TYPE_TO_ELEMENT[cleaned]
        if cleaned:
            if len(cleaned) == 1:
                return cleaned.upper()
            return cleaned[0].upper() + cleaned[1:].lower()
    # Fallback to atom name
    stripped = re.sub(r"[^A-Za-z]", "", atom_name.strip())
    if not stripped:
        return "C"
    res_upper = res_name.strip().upper()
    if res_upper in STANDARD_AA:
        if res_upper == "MSE" and stripped.upper() == "SE":
            return "Se"
        return stripped[0].upper()
    if len(stripped) >= 2 and stripped[:2].upper() in {"CL", "BR", "ZN", "MG", "FE", "CA", "MN", "CU", "NI", "CO", "AL", "NA"}:
        return stripped[:2].capitalize()
    return stripped[0].upper()


@dataclass
class AtomRecord:
    record: str  # "ATOM" or "HETATM"
    serial: int
    name: str
    alt_loc: str
    res_name: str
    chain: str
    res_seq: str
    icode: str
    x: float
    y: float
    z: float
    occupancy: float = 1.0
    b_factor: float = 0.0
    element: str = ""
    charge: float | None = None
    ad4_type: str = ""

    @property
    def coords(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    @property
    def is_hydrogen(self) -> bool:
        return self.element.upper() in {"H", "D"} or self.ad4_type.upper() in {"H", "HD", "HS"}

    @property
    def residue_key(self) -> tuple[str, str, str]:
        return (self.chain, self.res_name, self.res_seq)

    def format_pdb_line(self) -> str:
        """Format this record as a standard 80-column PDB ATOM/HETATM line."""
        atom_name = self.name.strip()
        if len(atom_name) < 4 and len(self.element.strip()) == 1:
            name_field = f" {atom_name:<3}"[:4]
        else:
            name_field = f"{atom_name:<4}"[:4]
        alt = self.alt_loc or " "
        res_name = f"{self.res_name:>3}"[:3]
        chain = (self.chain.strip() or " ")[:1]
        res_seq = f"{self.res_seq.strip():>4}"[:4]
        icode = self.icode or " "
        elem = f"{self.element:>2}"[:2]
        serial = self.serial % 100000
        return (
            f"{self.record:<6}{serial:>5d} {name_field}{alt}{res_name} {chain}{res_seq}{icode}   "
            f"{self.x:8.3f}{self.y:8.3f}{self.z:8.3f}{self.occupancy:6.2f}{self.b_factor:6.2f}          {elem}  \n"
        )


def _parse_pdb_line(line: str, is_pdbqt: bool) -> AtomRecord | None:
    record = line[:6].strip()
    if record not in {"ATOM", "HETATM"}:
        return None
    if len(line) < 54:
        return None
    serial_str = line[6:11].strip()
    serial = int(serial_str) if serial_str.lstrip("-").isdigit() else 0
    name = line[12:16]
    alt_loc = line[16:17].strip()
    res_name = line[17:20].strip()
    chain = line[21:22].strip()
    res_seq = line[22:26].strip()
    icode = line[26:27].strip()
    x = float(line[30:38])
    y = float(line[38:46])
    z = float(line[46:54])

    occ_raw = line[54:60].strip() if len(line) >= 60 else ""
    bfac_raw = line[60:66].strip() if len(line) >= 66 else ""
    occupancy = float(occ_raw) if occ_raw else 1.0
    b_factor = float(bfac_raw) if bfac_raw else 0.0

    charge: float | None = None
    ad4_type = ""
    if is_pdbqt:
        chg_raw = line[70:76].strip() if len(line) >= 76 else ""
        if chg_raw:
            try:
                charge = float(chg_raw)
            except ValueError:
                charge = None
        ad4_type = line[77:79].strip() if len(line) >= 78 else ""
        element = _infer_element(ad4_type, name, is_pdbqt=True, res_name=res_name)
    else:
        elem_raw = line[76:80].strip() if len(line) > 76 else ""
        element = _infer_element(elem_raw, name, is_pdbqt=False, res_name=res_name)

    return AtomRecord(
        record=record,
        serial=serial,
        name=name,
        alt_loc=alt_loc,
        res_name=res_name,
        chain=chain,
        res_seq=res_seq,
        icode=icode,
        x=x,
        y=y,
        z=z,
        occupancy=occupancy,
        b_factor=b_factor,
        element=element,
        charge=charge,
        ad4_type=ad4_type,
    )


_CHAIN_RESSEQ_RE = re.compile(r"^([A-Za-z])(-?\d+)([A-Za-z]?)$")
_PLAIN_RESSEQ_RE = re.compile(r"^(-?\d+)([A-Za-z]?)$")


def _split_chain_resseq(token: str) -> tuple[str, str, str]:
    """Split a PQR chain/resSeq token such as 'A1046', 'A1046B', or '1046' into (chain, res_seq, icode)."""
    tok = token.strip()
    m = _CHAIN_RESSEQ_RE.match(tok)
    if m:
        return m.group(1), m.group(2), m.group(3)
    m = _PLAIN_RESSEQ_RE.match(tok)
    if m:
        return "", m.group(1), m.group(2)
    return "", tok, ""


def _parse_pqr_line(line: str) -> AtomRecord | None:
    """Parse a PQR ATOM/HETATM line (handles fixed-width, merged chain+resSeq >= 1000, and whitespace PQR)."""
    record = line[:6].strip()
    if record not in {"ATOM", "HETATM"}:
        return None
    # Split after the 6-char record tag so merged 5-digit serials (e.g. HETATM10001) don't shift tokens.
    rest = line[6:].split()
    icode = ""
    try:
        # Tokens after record: serial name resName [chain] resSeq x y z charge radius
        if len(rest) >= 10:
            serial = int(rest[0])
            name = rest[1]
            res_name = rest[2]
            chain = rest[3]
            _, res_seq, icode = _split_chain_resseq(rest[4])
            x, y, z = float(rest[5]), float(rest[6]), float(rest[7])
            charge = float(rest[8])
            radius = float(rest[9])
        elif len(rest) == 9:
            serial = int(rest[0])
            name = rest[1]
            res_name = rest[2]
            chain, res_seq, icode = _split_chain_resseq(rest[3])
            x, y, z = float(rest[4]), float(rest[5]), float(rest[6])
            charge = float(rest[7])
            radius = float(rest[8])
        else:
            return _parse_pdb_line(line, is_pdbqt=False)
    except ValueError:
        return _parse_pdb_line(line, is_pdbqt=False)

    element = _infer_element("", name, is_pdbqt=False, res_name=res_name)
    return AtomRecord(
        record=record,
        serial=serial,
        name=name,
        alt_loc="",
        res_name=res_name,
        chain=chain,
        res_seq=res_seq,
        icode=icode,
        x=x,
        y=y,
        z=z,
        occupancy=1.0,
        b_factor=radius,
        element=element,
        charge=charge,
    )


class StructureInfo:
    """Parse and inspect PDB / PDBQT files without MolKit."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.is_pdbqt = self.path.suffix.lower() == ".pdbqt"
        self.atoms: list[AtomRecord] = []
        self.chains: list[str] = []
        self.protein_residues: list[tuple[str, str, str]] = []
        self.het_residues: list[tuple[str, str]] = []
        self.zn_atoms: list[tuple[str, str, float]] = []
        self.metals: list[tuple[str, str, float]] = []
        self._residue_atoms: dict[tuple[str, str, str], list[AtomRecord]] = {}
        self._load()

    def _load(self) -> None:
        seen_chains: set[str] = set()
        seen_prot: set[tuple[str, str, str]] = set()
        seen_het: set[tuple[str, str, str]] = set()
        seen_zn: set[tuple[str, str, str]] = set()
        seen_metals: set[tuple[str, str, str]] = set()

        text = self.path.read_text(encoding="utf-8", errors="replace")
        for raw_line in text.splitlines():
            atom = _parse_pdb_line(raw_line, is_pdbqt=self.is_pdbqt)
            if atom is None:
                continue
            self.atoms.append(atom)
            key = atom.residue_key
            self._residue_atoms.setdefault(key, []).append(atom)

            if atom.chain not in seen_chains:
                seen_chains.add(atom.chain)
                self.chains.append(atom.chain)

            res_upper = atom.res_name.upper()
            if res_upper in WATER_RESIDUES:
                continue

            if res_upper == "ZN":
                if key not in seen_zn:
                    seen_zn.add(key)
                    chg = atom.charge if atom.charge is not None else 0.0
                    self.zn_atoms.append((atom.chain, f"{atom.res_name}{atom.res_seq}", chg))
            elif res_upper in DETECTABLE_METALS:
                if key not in seen_metals:
                    seen_metals.add(key)
                    chg = atom.charge if atom.charge is not None else 0.0
                    self.metals.append((atom.chain, f"{atom.res_name}{atom.res_seq}", chg))
            elif atom.record == "HETATM":
                if key not in seen_het:
                    seen_het.add(key)
                    self.het_residues.append((atom.chain, f"{atom.res_name}{atom.res_seq}"))
            elif res_upper in STANDARD_AA:
                if key not in seen_prot:
                    seen_prot.add(key)
                    self.protein_residues.append(key)

    def heavy_atom_count(self) -> int:
        return sum(1 for atom in self.atoms if not atom.is_hydrogen)

    def geometric_center(self, atoms: Iterable[AtomRecord] | None = None) -> tuple[float, float, float]:
        pool = list(atoms) if atoms is not None else self.atoms
        if not pool:
            raise ValueError(f"No atoms available to compute center in {self.path}")
        n = float(len(pool))
        return (
            sum(a.x for a in pool) / n,
            sum(a.y for a in pool) / n,
            sum(a.z for a in pool) / n,
        )

    def protein_bounding_box(
        self,
        padding: float = 5.0,
    ) -> tuple[tuple[int, int, int], tuple[float, float, float]]:
        """Return ((size_x, size_y, size_z), (center_x, center_y, center_z)) over protein residues."""
        prot_atoms = [a for a in self.atoms if a.res_name.upper() in STANDARD_AA]
        if not prot_atoms:
            prot_atoms = self.atoms
        if not prot_atoms:
            raise ValueError(f"No protein atoms found in {self.path}")
        min_x = min(a.x for a in prot_atoms) - padding
        min_y = min(a.y for a in prot_atoms) - padding
        min_z = min(a.z for a in prot_atoms) - padding
        max_x = max(a.x for a in prot_atoms) + padding
        max_y = max(a.y for a in prot_atoms) + padding
        max_z = max(a.z for a in prot_atoms) + padding
        size = (int(max_x - min_x), int(max_y - min_y), int(max_z - min_z))
        center = ((min_x + max_x) / 2.0, (min_y + max_y) / 2.0, (min_z + max_z) / 2.0)
        return size, center

    def _parse_selection(self, selection: str) -> list[tuple[str, str, str]]:
        parsed: list[tuple[str, str, str]] = []
        for token in selection.split(";"):
            token = token.strip()
            if not token:
                continue
            parts = [p.strip() for p in token.split(":")]
            if len(parts) != 3:
                return []
            key = (parts[0], parts[1], parts[2])
            if key not in parsed:
                parsed.append(key)
        return parsed

    def validate_selection(self, selection: str) -> bool:
        """Validate a semicolon-delimited 'CHAIN:RESNAME:RESSEQ' residue selection."""
        keys = self._parse_selection(selection)
        if not keys:
            return False
        prot_set = set(self.protein_residues)
        return all(key in prot_set for key in keys)

    def selection_center(self, selection: str) -> tuple[float, float, float]:
        """Compute rounded (4 decimal places) geometric center of selected residues."""
        keys = self._parse_selection(selection)
        if not keys:
            raise ValueError(f"Invalid residue selection: {selection!r}")
        selected_atoms: list[AtomRecord] = []
        for key in keys:
            selected_atoms.extend(self._residue_atoms.get(key, []))
        if not selected_atoms:
            raise ValueError(f"No atoms matched selection {selection!r} in {self.path}")
        cx, cy, cz = self.geometric_center(selected_atoms)
        return (round(cx, 4), round(cy, 4), round(cz, 4))

    def radius_of_gyration(self) -> float:
        """Compute heavy-atom radius of gyration (used for optimal box size)."""
        heavy = [a for a in self.atoms if not a.is_hydrogen]
        if not heavy:
            raise ValueError(f"No heavy atoms found in {self.path}")
        cx, cy, cz = self.geometric_center(heavy)
        sq_sum = sum((a.x - cx) ** 2 + (a.y - cy) ** 2 + (a.z - cz) ** 2 for a in heavy)
        return math.sqrt(sq_sum / len(heavy))

    def optimal_box_size(self, aspect_ratio: float = 0.21) -> int:
        """Compute optimal cubic docking box dimension (Feinstein & Brylinski 2015)."""
        return int(math.ceil(self.radius_of_gyration() / aspect_ratio))

    def extract_residue_pdb(self, selection: str, output_path: Path | str) -> Path:
        """Write atoms matching 'CHAIN:RESNAME:RESSEQ' to a standalone PDB file."""
        keys = self._parse_selection(selection)
        if not keys:
            raise ValueError(f"Invalid residue selection: {selection!r}")
        atoms: list[AtomRecord] = []
        for key in keys:
            for atom in self._residue_atoms.get(key, []):
                if atom.res_name.upper() not in WATER_RESIDUES:
                    atoms.append(atom)
        if not atoms:
            raise ValueError(f"No atoms found for selection {selection!r}")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(a.format_pdb_line() for a in atoms) + "END\n", encoding="utf-8")
        return out

    def extract_het_ligand(self, selection: str, output_path: Path | str) -> Path:
        """Extract a co-crystallized HETATM ligand ('CHAIN:RESNAME:RESSEQ' or 'CHAIN:RESLABEL') to PDB."""
        parts = [p.strip() for p in selection.split(":")]
        if len(parts) == 3:
            chain, res_name, res_seq = parts
        elif len(parts) == 2:
            chain, res_label = parts
            match = re.match(r"^([A-Za-z0-9]+?)(-?\d+[A-Za-z]?)$", res_label)
            if not match:
                raise ValueError(f"Invalid co-crystal selection: {selection!r}")
            res_name, res_seq = match.group(1), match.group(2)
        else:
            raise ValueError(f"Invalid co-crystal selection: {selection!r}")

        key = (chain, res_name, res_seq)
        pool = list(self._residue_atoms.get(key, []))
        het_atoms = [a for a in pool if a.record == "HETATM" and a.res_name.upper() not in WATER_RESIDUES]
        chosen = het_atoms or [a for a in pool if a.res_name.upper() not in WATER_RESIDUES]
        if not chosen:
            raise ValueError(f"No co-crystallized ligand atoms matched {selection!r} in {self.path}")

        lines: list[str] = []
        for serial, atom in enumerate(chosen, start=1):
            rec = AtomRecord(
                record="HETATM",
                serial=serial,
                name=atom.name,
                alt_loc=atom.alt_loc,
                res_name=atom.res_name,
                chain=atom.chain,
                res_seq=atom.res_seq,
                icode=atom.icode,
                x=atom.x,
                y=atom.y,
                z=atom.z,
                occupancy=atom.occupancy,
                b_factor=atom.b_factor,
                element=atom.element,
                charge=atom.charge,
            )
            lines.append(rec.format_pdb_line())
        lines.append("END\n")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(lines), encoding="utf-8")
        return out

    def save_as_pdb(self, output_path: Path | str) -> Path:
        """Write all ATOM/HETATM records cleanly as a standard PDB file."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(a.format_pdb_line() for a in self.atoms) + "END\n", encoding="utf-8")
        return out


def merge_metals_into_pqr(
    original_pdb: Path | str,
    pqr_file: Path | str,
    output_pdb: Path | str,
    metals: list[tuple[str, str, float]],
    clash_cutoff: float = 2.8,
) -> Path:
    """Re-insert metal ions from original_pdb into pqr_file and strip clashing hydrogens.

    Normalize PQR atom names, charges, and element columns.
    """
    orig = StructureInfo(original_pdb)
    pqr_lines = Path(pqr_file).read_text(encoding="utf-8", errors="replace").splitlines()
    pqr_atoms: list[AtomRecord] = []
    for line in pqr_lines:
        parsed = _parse_pqr_line(line)
        if parsed is not None:
            pqr_atoms.append(parsed)

    if metals:
        charge_by_elem: dict[str, float] = {}
        for _chain, res_label, charge in metals:
            elem = re.sub(r"[^A-Za-z]", "", res_label[:3]).lower()
            if elem and elem not in charge_by_elem:
                charge_by_elem[elem] = float(charge)

        metal_atoms = [
            AtomRecord(
                record="HETATM",
                serial=a.serial,
                name=a.name,
                alt_loc=a.alt_loc,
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
                charge=charge_by_elem[a.element.lower()],
            )
            for a in orig.atoms
            if a.element.lower() in charge_by_elem
        ]

        cutoff_sq = clash_cutoff * clash_cutoff
        filtered_pqr: list[AtomRecord] = []
        for patom in pqr_atoms:
            if patom.is_hydrogen and any(
                (patom.x - m.x) ** 2 + (patom.y - m.y) ** 2 + (patom.z - m.z) ** 2 < cutoff_sq
                for m in metal_atoms
            ):
                continue
            filtered_pqr.append(patom)
        pqr_atoms = filtered_pqr + metal_atoms

    out = Path(output_pdb)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for idx, atom in enumerate(pqr_atoms, start=1):
        atom.serial = idx
        lines.append(atom.format_pdb_line())
    lines.append("END\n")
    out.write_text("".join(lines), encoding="utf-8")
    return out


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
