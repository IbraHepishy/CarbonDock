"""Pure-Python PDB / PDBQT / mmCIF structure model replacing MolKit PDBINFO & Fix_PQR."""

from __future__ import annotations

from collections import OrderedDict
import math
from pathlib import Path
import re
import threading
from typing import Any, Iterable

from carbondock.chemistry.structure_health import (
    ReceptorHealthReport,
    _STANDARD_AA_SIDECHAIN_ATOMS,
    _min_dist_to_site,
    inspect_receptor_health,
)
from carbondock.chemistry.structure_parsers import (
    BIOLOGICAL_COFACTORS,
    DETECTABLE_METALS,
    METAL_PROPERTIES,
    STANDARD_AA,
    WATER_RESIDUES,
    AtomRecord,
    HetResidueInfo,
    _AD4_TYPE_TO_ELEMENT,
    _infer_element,
    _parse_pdb_line,
    _parse_pqr_line,
    _split_chain_resseq,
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
        return inspect_receptor_health(
            self,
            selected_chains,
            site_coords=site_coords,
            pocket_cutoff=pocket_cutoff,
            distal_cutoff=distal_cutoff,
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


# Re-export PQR/altloc/PDBQT post-processing helpers from structure_io for compatibility.
from carbondock.chemistry.structure_io import (  # noqa: E402,F401
    _LIGAND_PDBQT_TAGS,
    _RECEPTOR_PDBQT_TAGS,
    _parse_sel_key,
    _sanitize_pdbqt,
    merge_metals_into_pqr,
    resolve_altlocs,
    sanitize_ligand_pdbqt,
    sanitize_receptor_pdbqt,
)

__all__ = [
    "AtomRecord",
    "BIOLOGICAL_COFACTORS",
    "DETECTABLE_METALS",
    "HetResidueInfo",
    "METAL_PROPERTIES",
    "ReceptorHealthReport",
    "STANDARD_AA",
    "StructureInfo",
    "WATER_RESIDUES",
    "_AD4_TYPE_TO_ELEMENT",
    "_LIGAND_PDBQT_TAGS",
    "_RECEPTOR_PDBQT_TAGS",
    "_STANDARD_AA_SIDECHAIN_ATOMS",
    "_infer_element",
    "_min_dist_to_site",
    "_parse_pdb_line",
    "_parse_pqr_line",
    "_parse_sel_key",
    "_sanitize_pdbqt",
    "_split_chain_resseq",
    "inspect_receptor_health",
    "merge_metals_into_pqr",
    "resolve_altlocs",
    "sanitize_ligand_pdbqt",
    "sanitize_receptor_pdbqt",
]
