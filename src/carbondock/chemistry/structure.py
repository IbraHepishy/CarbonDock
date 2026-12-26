"""Pure-Python PDB / PDBQT / PQR structure parser replacing MolKit PDBINFO & Fix_PQR."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
import threading
from typing import Any, Iterable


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


_STANDARD_AA_SIDECHAIN_ATOMS: dict[str, frozenset[str]] = {
    "GLY": frozenset(),
    "ALA": frozenset({"CB"}),
    "VAL": frozenset({"CB", "CG1", "CG2"}),
    "LEU": frozenset({"CB", "CG", "CD1", "CD2"}),
    "ILE": frozenset({"CB", "CG1", "CG2", "CD1"}),
    "PRO": frozenset({"CB", "CG", "CD"}),
    "PHE": frozenset({"CB", "CG", "CD1", "CD2", "CE1", "CE2", "CZ"}),
    "TRP": frozenset({"CB", "CG", "CD1", "CD2", "NE1", "CE2", "CE3", "CZ2", "CZ3", "CH2"}),
    "MET": frozenset({"CB", "CG", "SD", "CE"}),
    "CYS": frozenset({"CB", "SG"}),
    "CYX": frozenset({"CB", "SG"}),
    "CSS": frozenset({"CB", "SG"}),
    "SER": frozenset({"CB", "OG"}),
    "THR": frozenset({"CB", "OG1", "CG2"}),
    "TYR": frozenset({"CB", "CG", "CD1", "CD2", "CE1", "CE2", "CZ", "OH"}),
    "ASN": frozenset({"CB", "CG", "OD1", "ND2"}),
    "GLN": frozenset({"CB", "CG", "CD", "OE1", "NE2"}),
    "ASP": frozenset({"CB", "CG", "OD1", "OD2"}),
    "GLU": frozenset({"CB", "CG", "CD", "OE1", "OE2"}),
    "LYS": frozenset({"CB", "CG", "CD", "CE", "NZ"}),
    "ARG": frozenset({"CB", "CG", "CD", "NE", "CZ", "NH1", "NH2"}),
    "HIS": frozenset({"CB", "CG", "ND1", "CD2", "CE1", "NE2"}),
    "HID": frozenset({"CB", "CG", "ND1", "CD2", "CE1", "NE2"}),
    "HIE": frozenset({"CB", "CG", "ND1", "CD2", "CE1", "NE2"}),
    "HIP": frozenset({"CB", "CG", "ND1", "CD2", "CE1", "NE2"}),
    "HSP": frozenset({"CB", "CG", "ND1", "CD2", "CE1", "NE2"}),
}


@dataclass
class ReceptorHealthReport:
    """Pre-preparation receptor structure health diagnostics."""

    altloc_residues: list[str] = field(default_factory=list)
    chain_breaks: list[str] = field(default_factory=list)
    missing_backbone_atoms: list[str] = field(default_factory=list)
    missing_sidechain_atoms: list[str] = field(default_factory=list)
    pocket_issues: list[str] = field(default_factory=list)
    distal_issues: list[str] = field(default_factory=list)
    repair_recommendation: str = "not_needed"  # "recommended" | "optional" | "not_needed"
    site_reference_used: bool = False
    pocket_mean_plddt: float | None = None
    water_count: int = 0
    warnings: list[str] = field(default_factory=list)


def _min_dist_to_site(
    atoms: Iterable[AtomRecord],
    site_coords: list[tuple[float, float, float]],
) -> float | None:
    """Return minimum Euclidean distance (Å) from heavy atoms to any site coordinate."""
    if not site_coords:
        return None
    atom_list = list(atoms)
    heavy = [a for a in atom_list if not a.is_hydrogen] or atom_list
    if not heavy:
        return None
    best_sq = float("inf")
    for a in heavy:
        ax, ay, az = a.x, a.y, a.z
        for sx, sy, sz in site_coords:
            d2 = (ax - sx) ** 2 + (ay - sy) ** 2 + (az - sz) ** 2
            if d2 < best_sq:
                best_sq = d2
    return math.sqrt(best_sq) if best_sq < float("inf") else None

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


_STRUCTURE_CACHE_LOCK = threading.Lock()
_STRUCTURE_CACHE: OrderedDict[tuple[str, int, int], StructureInfo] = OrderedDict()
_STRUCTURE_CACHE_MAX = 8


class StructureInfo:
    """Parse and inspect PDB, PDBQT, and mmCIF (.cif/.mmcif via Gemmi) files without MolKit."""

    @classmethod
    def from_cache(cls, path: Path | str) -> StructureInfo:
        """Return a cached StructureInfo keyed by (resolved path, mtime_ns, size)."""
        p = Path(path)
        try:
            st = p.stat()
            key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            return cls(p)
        with _STRUCTURE_CACHE_LOCK:
            cached = _STRUCTURE_CACHE.get(key)
            if cached is not None:
                _STRUCTURE_CACHE.move_to_end(key)
                return cached
        info = cls(p)
        with _STRUCTURE_CACHE_LOCK:
            _STRUCTURE_CACHE[key] = info
            _STRUCTURE_CACHE.move_to_end(key)
            while len(_STRUCTURE_CACHE) > _STRUCTURE_CACHE_MAX:
                _STRUCTURE_CACHE.popitem(last=False)
        return info

    @classmethod
    def clear_cache(cls) -> None:
        """Clear the in-memory StructureInfo LRU cache."""
        with _STRUCTURE_CACHE_LOCK:
            _STRUCTURE_CACHE.clear()

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        suffix = self.path.suffix.lower()
        self.is_pdbqt = suffix == ".pdbqt"
        self.is_mmcif = suffix in {".cif", ".mmcif"}
        self.atoms: list[AtomRecord] = []
        self.chains: list[str] = []
        self.protein_residues: list[tuple[str, str, str]] = []
        self.het_residues: list[tuple[str, str]] = []
        self.zn_atoms: list[tuple[str, str, float]] = []
        self.metals: list[tuple[str, str, float]] = []
        self.water_residues: list[tuple[str, str, str]] = []
        self._residue_atoms: dict[tuple[str, str, str], list[AtomRecord]] = {}
        self._load()

    def _register_atom(
        self,
        atom: AtomRecord,
        seen_chains: set[str],
        seen_prot: set[tuple[str, str, str]],
        seen_het: set[tuple[str, str, str]],
        seen_zn: set[tuple[str, str, str]],
        seen_metals: set[tuple[str, str, str]],
        seen_waters: set[tuple[str, str, str]],
    ) -> None:
        self.atoms.append(atom)
        key = atom.residue_key
        self._residue_atoms.setdefault(key, []).append(atom)

        if atom.chain not in seen_chains:
            seen_chains.add(atom.chain)
            self.chains.append(atom.chain)

        res_upper = atom.res_name.upper()
        if res_upper in WATER_RESIDUES:
            if key not in seen_waters:
                seen_waters.add(key)
                self.water_residues.append(key)
            return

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

    def _iter_mmcif_atoms(self) -> list[AtomRecord]:
        # 1. Preferred: Gemmi (fast, full biological/mmCIF fidelity)
        try:
            import gemmi  # type: ignore[import-not-found]

            st = gemmi.read_structure(str(self.path))
            atoms: list[AtomRecord] = []
            serial = 0
            if len(st) > 0:
                model = st[0]
                for chain in model:
                    ch_name = str(chain.name or "").strip()[:1]
                    for res in chain:
                        rname = str(res.name or "").strip()[:3]
                        rseq = str(res.seqid.num)
                        icode = str(res.seqid.icode or "").strip()[:1]
                        is_het = (rname.upper() not in STANDARD_AA)
                        rec_type = "HETATM" if is_het else "ATOM"
                        for atom in res:
                            serial += 1
                            elem = str(atom.element.name or "").strip()
                            alt = "" if atom.altloc in ("\x00", " ", "") else str(atom.altloc)
                            atoms.append(
                                AtomRecord(
                                    record=rec_type,
                                    serial=serial,
                                    name=str(atom.name),
                                    alt_loc=alt,
                                    res_name=rname,
                                    chain=ch_name,
                                    res_seq=rseq,
                                    icode=icode,
                                    x=float(atom.pos.x),
                                    y=float(atom.pos.y),
                                    z=float(atom.pos.z),
                                    occupancy=float(atom.occ),
                                    b_factor=float(atom.b_iso),
                                    element=elem or _infer_element("", str(atom.name), False, rname),
                                )
                            )
            if atoms:
                return atoms
        except Exception:  # noqa: BLE001
            pass

        # 2. Fallback: minimal pure-Python _atom_site mmCIF loop parser
        atoms = []
        cols: list[str] = []
        in_atom_site = False
        serial = 0
        text = self.path.read_text(encoding="utf-8", errors="replace")
        for raw in text.splitlines():
            s = raw.strip()
            if not s or s.startswith("#"):
                if in_atom_site and cols and not s:
                    in_atom_site = False
                continue
            if s.startswith("loop_"):
                cols = []
                in_atom_site = False
                continue
            if s.startswith("_atom_site."):
                cols.append(s.split(".", 1)[1].split()[0])
                in_atom_site = True
                continue
            if in_atom_site and s.startswith("_"):
                in_atom_site = False
                continue
            if in_atom_site and cols:
                parts = s.split()
                if len(parts) < len(cols):
                    continue
                row = dict(zip(cols, parts))
                rec_type = row.get("group_PDB", "ATOM").upper()
                if rec_type not in {"ATOM", "HETATM"}:
                    continue
                try:
                    x = float(row["Cartn_x"])
                    y = float(row["Cartn_y"])
                    z = float(row["Cartn_z"])
                except (KeyError, ValueError):
                    continue
                serial += 1
                aname = row.get("auth_atom_id") or row.get("label_atom_id") or "C"
                rname = (row.get("auth_comp_id") or row.get("label_comp_id") or "UNK")[:3]
                ch = (row.get("auth_asym_id") or row.get("label_asym_id") or "A")[:1]
                rseq = row.get("auth_seq_id") or row.get("label_seq_id") or "1"
                alt_raw = row.get("label_alt_id", ".")
                alt = "" if alt_raw in {".", "?", ""} else alt_raw[:1]
                elem_raw = row.get("type_symbol", "")
                occ_raw = row.get("occupancy", "1.0")
                bfac_raw = row.get("B_iso_or_equiv", "0.0")
                try:
                    occ = float(occ_raw) if occ_raw not in {".", "?"} else 1.0
                except ValueError:
                    occ = 1.0
                try:
                    bfac = float(bfac_raw) if bfac_raw not in {".", "?"} else 0.0
                except ValueError:
                    bfac = 0.0
                atoms.append(
                    AtomRecord(
                        record=rec_type,
                        serial=serial,
                        name=aname,
                        alt_loc=alt,
                        res_name=rname,
                        chain=ch,
                        res_seq=rseq,
                        icode="",
                        x=x,
                        y=y,
                        z=z,
                        occupancy=occ,
                        b_factor=bfac,
                        element=_infer_element(elem_raw, aname, False, rname),
                    )
                )
        return atoms

    def _load(self) -> None:
        seen_chains: set[str] = set()
        seen_prot: set[tuple[str, str, str]] = set()
        seen_het: set[tuple[str, str, str]] = set()
        seen_zn: set[tuple[str, str, str]] = set()
        seen_metals: set[tuple[str, str, str]] = set()
        seen_waters: set[tuple[str, str, str]] = set()

        if self.is_mmcif:
            for atom in self._iter_mmcif_atoms():
                self._register_atom(atom, seen_chains, seen_prot, seen_het, seen_zn, seen_metals, seen_waters)
            return

        text = self.path.read_text(encoding="utf-8", errors="replace")
        for raw_line in text.splitlines():
            atom = _parse_pdb_line(raw_line, is_pdbqt=self.is_pdbqt)
            if atom is None:
                continue
            self._register_atom(atom, seen_chains, seen_prot, seen_het, seen_zn, seen_metals, seen_waters)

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

    def chain_summary(self) -> list[dict[str, Any]]:
        """Summarize protein residues, heavy atoms, cofactors, metals, ligands, and waters per chain."""
        classified = self.classify_hetatms()
        rows: list[dict[str, Any]] = []
        for chain in self.chains:
            prot_count = sum(1 for ch, _rn, _rs in self.protein_residues if ch == chain)
            heavy_count = sum(1 for a in self.atoms if a.chain == chain and not a.is_hydrogen)
            cof_count = sum(1 for h in classified["cofactors"] if h.chain == chain)
            met_count = sum(1 for h in classified["metals"] if h.chain == chain)
            lig_count = sum(1 for h in classified["ligands"] if h.chain == chain)
            wat_count = sum(1 for ch, _rn, _rs in self.water_residues if ch == chain)
            rows.append(
                {
                    "chain": chain,
                    "protein_residues": prot_count,
                    "heavy_atoms": heavy_count,
                    "cofactors": cof_count,
                    "metals": met_count,
                    "ligands": lig_count,
                    "waters": wat_count,
                }
            )
        return rows

    def classify_hetatms(self, selected_chains: list[str] | None = None) -> dict[str, list[HetResidueInfo]]:
        """Classify non-water HETATMs into biological cofactors, metal ions, and co-crystal ligands."""
        chain_filter = set(selected_chains) if selected_chains else None
        cofactors: list[HetResidueInfo] = []
        metals: list[HetResidueInfo] = []
        ligands: list[HetResidueInfo] = []

        for key, atoms in self._residue_atoms.items():
            chain, res_name, res_seq = key
            if chain_filter is not None and chain not in chain_filter:
                continue
            res_upper = res_name.upper()
            if res_upper in WATER_RESIDUES:
                continue
            is_het = any(a.record == "HETATM" for a in atoms)
            if not is_het and res_upper not in METAL_PROPERTIES:
                continue
            if not is_het and res_upper in STANDARD_AA:
                continue
            heavy_cnt = sum(1 for a in atoms if not a.is_hydrogen) or len(atoms)
            if res_upper in METAL_PROPERTIES:
                existing_chg = next((a.charge for a in atoms if a.charge is not None and a.charge != 0.0), None)
                chg = float(existing_chg) if existing_chg is not None else float(METAL_PROPERTIES[res_upper][0])
                metals.append(
                    HetResidueInfo(
                        chain=chain,
                        res_name=res_name,
                        res_seq=res_seq,
                        category="metal",
                        atom_count=heavy_cnt,
                        default_charge=chg,
                    )
                )
            elif res_upper in BIOLOGICAL_COFACTORS:
                cofactors.append(
                    HetResidueInfo(
                        chain=chain,
                        res_name=res_name,
                        res_seq=res_seq,
                        category="cofactor",
                        atom_count=heavy_cnt,
                    )
                )
            else:
                ligands.append(
                    HetResidueInfo(
                        chain=chain,
                        res_name=res_name,
                        res_seq=res_seq,
                        category="ligand",
                        atom_count=heavy_cnt,
                    )
                )

        ligands.sort(key=lambda h: (-h.atom_count, h.chain, h.res_name, h.res_seq))
        return {
            "cofactors": cofactors,
            "metals": metals,
            "ligands": ligands,
        }

    def is_alphafold_model(self) -> bool:
        """Heuristically identify AlphaFold DB predicted models."""
        if self.path.name.upper().startswith("AF-"):
            return True
        try:
            head = self.path.read_text(encoding="utf-8", errors="replace")[:4000].upper()
        except Exception:  # noqa: BLE001
            return False
        return "ALPHAFOLD" in head

    def mean_plddt(
        self,
        selected_chains: list[str] | None = None,
        residue_keys: set[tuple[str, str, str]] | None = None,
    ) -> float | None:
        """Return mean CA B-factor (pLDDT on AlphaFold models) across selected chains or residues."""
        chain_filter = set(selected_chains) if selected_chains else None
        vals: list[float] = []
        for key in self.protein_residues:
            if chain_filter is not None and key[0] not in chain_filter:
                continue
            if residue_keys is not None and key not in residue_keys:
                continue
            ca = next((a for a in self._residue_atoms.get(key, []) if a.name.strip().upper() == "CA"), None)
            if ca is not None:
                vals.append(float(ca.b_factor))
        if not vals:
            return None
        return round(sum(vals) / len(vals), 2)

    def inspect_health(
        self,
        selected_chains: list[str] | None = None,
        *,
        site_coords: list[tuple[float, float, float]] | None = None,
        pocket_cutoff: float = 8.0,
        distal_cutoff: float = 15.0,
    ) -> ReceptorHealthReport:
        """Detect altlocs, missing backbone/side-chain atoms, and chain breaks with optional pocket proximity."""
        chain_filter = set(selected_chains) if selected_chains else None
        has_site = bool(site_coords)
        site_pts = list(site_coords) if site_coords else []

        altloc_residues: list[str] = []
        altloc_near_pocket = 0
        missing_backbone: list[str] = []
        missing_sidechain: list[str] = []
        chain_breaks: list[str] = []
        pocket_issues: list[str] = []
        mid_issues: list[str] = []
        distal_issues: list[str] = []
        pocket_res_keys: set[tuple[str, str, str]] = set()
        by_chain: dict[str, list[tuple[str, str, str]]] = {}

        def _classify_issue(label: str, dist: float | None) -> None:
            if not has_site or dist is None:
                return
            if dist <= pocket_cutoff:
                pocket_issues.append(f"{label} ({dist:.1f} Å from pocket)")
            elif dist > distal_cutoff:
                distal_issues.append(f"{label} ({dist:.1f} Å from pocket)")
            else:
                mid_issues.append(f"{label} ({dist:.1f} Å from pocket)")

        for key in self.protein_residues:
            chain, res_name, res_seq = key
            if chain_filter is not None and chain not in chain_filter:
                continue
            atoms = self._residue_atoms.get(key, [])
            by_chain.setdefault(chain, []).append(key)
            res_dist = _min_dist_to_site(atoms, site_pts) if has_site else None
            if has_site and res_dist is not None and res_dist <= pocket_cutoff:
                pocket_res_keys.add(key)

            alt_codes = {a.alt_loc for a in atoms if a.alt_loc}
            if alt_codes:
                altloc_residues.append(f"{chain}:{res_name}{res_seq}")
                if has_site and res_dist is not None and res_dist <= pocket_cutoff:
                    altloc_near_pocket += 1

            atom_names = {a.name.strip().upper() for a in atoms if not a.is_hydrogen}
            missing_bb = [bb for bb in ("N", "CA", "C", "O") if bb not in atom_names]
            if missing_bb:
                lbl = f"{chain}:{res_name}{res_seq} ({','.join(missing_bb)})"
                missing_backbone.append(lbl)
                _classify_issue(f"Missing backbone atoms at {lbl}", res_dist)

            expected_sc = _STANDARD_AA_SIDECHAIN_ATOMS.get(res_name.upper())
            if expected_sc:
                missing_sc = sorted(expected_sc - atom_names)
                if missing_sc:
                    lbl = f"{chain}:{res_name}{res_seq} ({','.join(missing_sc)})"
                    missing_sidechain.append(lbl)
                    _classify_issue(f"Missing side-chain atoms at {lbl}", res_dist)

        for chain, res_keys in by_chain.items():
            for prev_key, curr_key in zip(res_keys, res_keys[1:]):
                _, p_name, p_seq = prev_key
                _, c_name, c_seq = curr_key
                gap_detected = False
                if p_seq.lstrip("-").isdigit() and c_seq.lstrip("-").isdigit():
                    if int(c_seq) - int(p_seq) > 1:
                        gap_detected = True
                if not gap_detected:
                    p_ca = next((a for a in self._residue_atoms.get(prev_key, []) if a.name.strip().upper() == "CA"), None)
                    c_ca = next((a for a in self._residue_atoms.get(curr_key, []) if a.name.strip().upper() == "CA"), None)
                    if p_ca is not None and c_ca is not None:
                        dist = math.sqrt((p_ca.x - c_ca.x) ** 2 + (p_ca.y - c_ca.y) ** 2 + (p_ca.z - c_ca.z) ** 2)
                        if dist > 4.5:
                            gap_detected = True
                if gap_detected:
                    brk = f"{chain}:{p_name}{p_seq} -> {c_name}{c_seq}"
                    chain_breaks.append(brk)
                    if has_site:
                        pair_atoms = self._residue_atoms.get(prev_key, []) + self._residue_atoms.get(curr_key, [])
                        brk_dist = _min_dist_to_site(pair_atoms, site_pts)
                        _classify_issue(f"Chain break {brk}", brk_dist)

        water_count = sum(
            1 for ch, _rn, _rs in self.water_residues if chain_filter is None or ch in chain_filter
        )
        warnings: list[str] = []
        if has_site:
            if pocket_issues:
                preview = "; ".join(pocket_issues[:5])
                suffix = f" (+{len(pocket_issues) - 5} more)" if len(pocket_issues) > 5 else ""
                warnings.append(
                    f"Near pocket (≤ {pocket_cutoff:.0f} Å) — PDBFixer repair recommended: {preview}{suffix}"
                )
            if mid_issues:
                preview = "; ".join(mid_issues[:4])
                suffix = f" (+{len(mid_issues) - 4} more)" if len(mid_issues) > 4 else ""
                warnings.append(
                    f"Near/mid-range ({pocket_cutoff:.0f}–{distal_cutoff:.0f} Å from pocket): {preview}{suffix}"
                )
            if distal_issues:
                preview = "; ".join(distal_issues[:4])
                suffix = f" (+{len(distal_issues) - 4} more)" if len(distal_issues) > 4 else ""
                warnings.append(
                    f"Distal (> {distal_cutoff:.0f} Å from pocket — safe to ignore for rigid docking): {preview}{suffix}"
                )
            if altloc_residues:
                preview = ", ".join(altloc_residues[:5])
                suffix = f" (+{len(altloc_residues) - 5} more)" if len(altloc_residues) > 5 else ""
                near_note = f" ({altloc_near_pocket} within {pocket_cutoff:.0f} Å of pocket)" if altloc_near_pocket else ""
                warnings.append(
                    f"{len(altloc_residues)} residue(s) have alternate conformations (altlocs){near_note}: {preview}{suffix}"
                )
            if pocket_issues:
                repair_rec = "recommended"
            elif mid_issues:
                repair_rec = "optional"
            else:
                repair_rec = "not_needed"
        else:
            if altloc_residues:
                preview = ", ".join(altloc_residues[:5])
                suffix = f" (+{len(altloc_residues) - 5} more)" if len(altloc_residues) > 5 else ""
                warnings.append(f"{len(altloc_residues)} residue(s) have alternate conformations (altlocs): {preview}{suffix}")
            if chain_breaks:
                preview = ", ".join(chain_breaks[:4])
                suffix = f" (+{len(chain_breaks) - 4} more)" if len(chain_breaks) > 4 else ""
                warnings.append(f"{len(chain_breaks)} chain break(s) detected: {preview}{suffix}")
            if missing_backbone:
                preview = ", ".join(missing_backbone[:5])
                suffix = f" (+{len(missing_backbone) - 5} more)" if len(missing_backbone) > 5 else ""
                warnings.append(f"{len(missing_backbone)} residue(s) missing backbone atoms: {preview}{suffix}")
            if missing_sidechain:
                preview = ", ".join(missing_sidechain[:5])
                suffix = f" (+{len(missing_sidechain) - 5} more)" if len(missing_sidechain) > 5 else ""
                warnings.append(f"{len(missing_sidechain)} residue(s) missing side-chain heavy atoms: {preview}{suffix}")
            repair_rec = "optional" if (missing_backbone or missing_sidechain or chain_breaks) else "not_needed"

        pocket_mean_plddt: float | None = None
        if self.is_alphafold_model():
            avg_plddt = self.mean_plddt(selected_chains)
            if has_site and pocket_res_keys:
                pocket_mean_plddt = self.mean_plddt(selected_chains, residue_keys=pocket_res_keys)
            ca_vals: list[float] = []
            for key in self.protein_residues:
                if chain_filter is not None and key[0] not in chain_filter:
                    continue
                ca = next((a for a in self._residue_atoms.get(key, []) if a.name.strip().upper() == "CA"), None)
                if ca is not None:
                    ca_vals.append(float(ca.b_factor))
            low_70 = sum(1 for v in ca_vals if v < 70.0)
            low_50 = sum(1 for v in ca_vals if v < 50.0)
            if pocket_mean_plddt is not None and pocket_mean_plddt < 70.0:
                warnings.append(
                    f"AlphaFold pocket low confidence: pocket mean pLDDT={pocket_mean_plddt:.1f} "
                    f"(≤ {pocket_cutoff:.0f} Å of site) — verify active-site geometry."
                )
            elif avg_plddt is not None and (avg_plddt < 70.0 or (ca_vals and low_50 / len(ca_vals) > 0.10)):
                warnings.append(
                    f"AlphaFold model low confidence: mean pLDDT={avg_plddt:.1f} "
                    f"({low_70} res < 70, {low_50} res < 50) — inspect binding-site reliability."
                )

        return ReceptorHealthReport(
            altloc_residues=altloc_residues,
            chain_breaks=chain_breaks,
            missing_backbone_atoms=missing_backbone,
            missing_sidechain_atoms=missing_sidechain,
            pocket_issues=pocket_issues,
            distal_issues=distal_issues,
            repair_recommendation=repair_rec,
            site_reference_used=has_site,
            pocket_mean_plddt=pocket_mean_plddt,
            water_count=water_count,
            warnings=warnings,
        )

    def coords_for_selection(self, selection: str) -> list[tuple[float, float, float]]:
        """Return heavy-atom coordinates for a 'CHAIN:RESNAME:RESSEQ' selection (semicolon-separated allowed)."""
        keys = self._parse_selection(selection)
        if not keys:
            parts = [p.strip() for p in selection.split(":")]
            if len(parts) == 2:
                match = re.match(r"^([A-Za-z0-9]+?)(-?\d+[A-Za-z]?)$", parts[1])
                if match:
                    keys = [(parts[0], match.group(1), match.group(2))]
        coords: list[tuple[float, float, float]] = []
        for key in keys:
            for atom in self._residue_atoms.get(key, []):
                if not atom.is_hydrogen:
                    coords.append(atom.coords)
        return coords

    def waters_within_distance(
        self,
        ref_coords: list[tuple[float, float, float]],
        cutoff: float = 4.5,
        selected_chains: list[str] | None = None,
    ) -> list[tuple[str, str, str]]:
        """Return unique water residue keys within cutoff Angstroms of any reference coordinate."""
        if not ref_coords or cutoff <= 0:
            return []
        chain_filter = set(selected_chains) if selected_chains else None
        cutoff_sq = float(cutoff) * float(cutoff)
        matched: list[tuple[str, str, str]] = []
        for key in self.water_residues:
            chain, _rn, _rs = key
            if chain_filter is not None and chain not in chain_filter:
                continue
            atoms = self._residue_atoms.get(key, [])
            heavy = [a for a in atoms if not a.is_hydrogen] or atoms
            if any(
                (a.x - rx) ** 2 + (a.y - ry) ** 2 + (a.z - rz) ** 2 <= cutoff_sq
                for a in heavy
                for rx, ry, rz in ref_coords
            ):
                matched.append(key)
        return matched


def resolve_altlocs(atoms: Iterable[AtomRecord]) -> list[AtomRecord]:
    """Keep a single deterministic conformer per (chain, res_name, res_seq, icode, atom_name)."""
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
