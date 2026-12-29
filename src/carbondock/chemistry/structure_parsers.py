"""Residue/metal constants, AtomRecord, and PDB/PDBQT/PQR line parsers."""

from __future__ import annotations

from dataclasses import dataclass
import re


STANDARD_AA = frozenset(
    {
        "CYS", "ILE", "SER", "VAL", "GLN", "LYS", "ASN", "PRO", "THR", "PHE",
        "ALA", "HIS", "GLY", "ASP", "LEU", "ARG", "TRP", "GLU", "TYR", "MET",
        "HID", "HSP", "HIE", "HIP", "CYX", "CSS", "MSE", "SEC", "PYL",
    }
)

WATER_RESIDUES = frozenset({"HOH", "WAT", "SOL", "TIP3", "TIP4", "DOD"})

BIOLOGICAL_COFACTORS: frozenset[str] = frozenset(
    {
        "HEM", "HEC", "HEA", "HEB",
        "NAD", "NAP", "NDP", "NAI",
        "FAD", "FMN",
        "ATP", "ADP", "AMP", "ANP", "ACP",
        "GTP", "GDP", "GMP", "GNP",
        "SAM", "SAH",
        "PLP", "PMP",
        "COA", "ACO",
        "GSH", "GSS",
        "TPP", "THF", "B12", "BTN",
        "SF4", "FES", "F3S",
        "UDP", "UMP", "UTP",
        "CTP", "CDP", "CMP",
        "MGD", "PQQ", "RET", "BCL", "CLA",
    }
)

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


@dataclass
class HetResidueInfo:
    """Classified non-water HETATM residue metadata for receptor curation."""

    chain: str
    res_name: str
    res_seq: str
    category: str  # "cofactor" | "metal" | "ligand"
    atom_count: int
    default_charge: float = 0.0

    @property
    def selection(self) -> str:
        return f"{self.chain}:{self.res_name}:{self.res_seq}"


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
