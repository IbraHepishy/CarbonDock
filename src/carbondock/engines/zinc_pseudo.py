"""Python 3 port of AutoDock4Zn zinc_pseudo.py (Santos-Martins et al., 2014).

Places tetrahedral zinc pseudo-atoms (TZ) around 3-coordinated receptor Zn atoms
and zeros Zn partial charges as required by the AutoDock4Zn force field.
"""

from __future__ import annotations

from copy import deepcopy
import math
from pathlib import Path
import sys


def _dist(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(min(len(a), len(b)))))


def _angle(a: tuple[float, ...], b: tuple[float, ...], c: tuple[float, ...]) -> float:
    d12 = _dist(a, b)
    d13 = _dist(a, c)
    d23 = _dist(b, c)
    val = round((d12**2 + d13**2 - d23**2) / (2.0 * d12 * d13), 7)
    val = max(-1.0, min(1.0, val))
    return math.acos(val)


def _angled(a: tuple[float, ...], b: tuple[float, ...], c: tuple[float, ...]) -> float:
    return _angle(a, b, c) * 180.0 / math.pi


def _raw_vec(a: tuple[float, ...], b: tuple[float, ...]) -> list[float]:
    n = min(len(a), len(b))
    return [b[i] - a[i] for i in range(n)]


def _dot_prod(a: list[float], b: list[float]) -> float:
    return sum(a[i] * b[i] for i in range(min(len(a), len(b))))


def _cross_prod(a: list[float], b: list[float]) -> list[float]:
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def _dihedral(
    a: tuple[float, ...],
    b: tuple[float, ...],
    c: tuple[float, ...],
    d: tuple[float, ...],
) -> float:
    v1 = [b[i] - a[i] for i in range(3)]
    v2 = [c[i] - b[i] for i in range(3)]
    v3 = [d[i] - c[i] for i in range(3)]
    v2_len = _dist((0.0, 0.0, 0.0), tuple(v2))
    temp = [v2_len * v1[i] for i in range(3)]
    y = _dot_prod(temp, _cross_prod(v2, v3))
    x = _dot_prod(_cross_prod(v1, v2), _cross_prod(v2, v3))
    return math.atan2(y, x) * (180.0 / math.pi)


class PDBQTAtom:
    """Representation of a single PDBQT ATOM/HETATM line."""

    _VDW = {
        1: 2.0, 6: 4.0, 7: 3.5, 8: 3.2, 9: 3.1, 12: 1.3, 15: 4.2,
        16: 4.0, 17: 4.1, 20: 2.0, 25: 1.3, 26: 1.3, 30: 1.5, 35: 4.3, 53: 4.7,
    }
    _ATYPE_TO_NUM = {
        "H": 1, "HD": 1, "HS": 1, "C": 6, "A": 6, "N": 7, "NA": 7, "NS": 7,
        "OA": 8, "OS": 8, "F": 9, "MG": 12, "P": 15, "S": 16, "SA": 16,
        "CL": 17, "CA": 20, "MN": 25, "FE": 26, "ZN": 30, "BR": 35, "I": 53,
        "G": 6, "J": 6, "Z": 6, "GA": 6, "Q": 6, "TZ": -1,
    }

    def __init__(self, line: str) -> None:
        self.keyword = line[0:6]
        self.serial = int(line[6:11])
        self.name = line[12:16]
        self.alt_loc = line[16:17]
        self.res_name = line[17:20]
        self.chain = line[21:22]
        self.res_num = int(line[22:26])
        self.icode = line[26:27]
        self.x = float(line[30:38])
        self.y = float(line[38:46])
        self.z = float(line[46:54])
        occ = line[54:60].strip()
        bfac = line[60:66].strip()
        self.occupancy = float(occ) if occ else 1.0
        self.bfact = float(bfac) if bfac else 0.0
        chg = line[68:76].strip()
        self.charge = float(chg) if chg else 0.0
        self.atype = line[77:79].strip().upper()
        self.atomnr = self._ATYPE_TO_NUM.get(self.atype, -1)

    def getcoords(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def dist(self, other: PDBQTAtom) -> float:
        return _dist(self.getcoords(), other.getcoords())

    def angle(self, a: PDBQTAtom, b: PDBQTAtom) -> float:
        return _angled(self.getcoords(), a.getcoords(), b.getcoords())

    def isbound(self, other: PDBQTAtom, cut_off_percent: float = 0.5) -> bool:
        if self.atomnr not in self._VDW or other.atomnr not in self._VDW:
            return False
        threshold = cut_off_percent * (0.5 * self._VDW[self.atomnr] + 0.5 * self._VDW[other.atomnr])
        return self.dist(other) < threshold

    def getline(self) -> str:
        return (
            f"{self.keyword:6s}{self.serial:5d} {self.name:4s}{self.alt_loc:1s}"
            f"{self.res_name:3s} {self.chain:1s}{self.res_num:4d}{self.icode:1s}   "
            f"{self.x:8.3f}{self.y:8.3f}{self.z:8.3f}{self.occupancy:6.2f}{self.bfact:6.2f}"
            f"  {self.charge:8.3f} {self.atype:>2s}\n"
        )


def load_pdbqt(filename: Path | str) -> tuple[list[PDBQTAtom], int, int, dict[int | str, list[str]]]:
    atoms_list: list[PDBQTAtom] = []
    max_id = 0
    num_tz = 0
    non_atom_text: dict[int | str, list[str]] = {}
    counter = 0

    with open(filename, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.startswith("ATOM  ") or line.startswith("HETATM"):
                atom = PDBQTAtom(line)
                if atom.atype == "TZ":
                    num_tz += 1
                else:
                    counter += 1
                    if atom.atype == "ZN":
                        atom.charge = 0.0
                    atoms_list.append(atom)
                    max_id = max(max_id, atom.serial)
            else:
                non_atom_text.setdefault(counter, []).append(line)

    if counter in non_atom_text:
        non_atom_text["last"] = non_atom_text.pop(counter)
    return atoms_list, num_tz, max_id, non_atom_text


def brute_nearby_atoms(
    atoms_list: list[PDBQTAtom],
    atype: str = "ZN",
    cutoff: float = 4.5,
) -> list[list[PDBQTAtom]]:
    target = atype.upper()
    metals = [a for a in atoms_list if a.atype == target]
    all_nearby: list[list[PDBQTAtom]] = []
    for metal in metals:
        indexed = [
            (i, atom.dist(metal))
            for i, atom in enumerate(atoms_list)
            if atom.dist(metal) < cutoff
        ]
        indexed.sort(key=lambda pair: pair[1])
        all_nearby.append([atoms_list[i] for i, _ in indexed])
    return all_nearby


class ZnShell:
    """Process coordination sphere around a Zn atom and compute tetrahedral TZ pseudo-atom."""

    _VALID_BINDERS = {"O", "OA", "NA", "N", "S", "SA", "MG", "MN", "ZN", "CA", "FE", "CU"}

    def __init__(self, zn_atom: PDBQTAtom, cutoff_dist: float = 2.5, carboxy_exp: float = 0.5) -> None:
        self.zn = zn_atom
        self.c = cutoff_dist
        self.e = carboxy_exp
        self.rec: list[PDBQTAtom] = []

    def proc_rec(self, near_atoms: list[PDBQTAtom]) -> None:
        atoms = list(near_atoms)
        connect, n_conn = self._get_bonds(atoms)
        carboxy_idx = self._get_carboxy_oxy_idx(atoms, connect, n_conn)
        oxys = [(atoms[o1], atoms[o2]) for _c, o1, o2 in carboxy_idx]
        atoms = self._rm_carboxy(atoms, carboxy_idx)
        connect, _ = self._get_bonds(atoms)
        reach3 = self._build13(connect)
        atoms = self._select_binders(atoms, reach3)
        atoms += self._avg_carboxy(oxys)
        self.rec = self._rm_too_far(atoms)

    def _get_bonds(self, atoms: list[PDBQTAtom]) -> tuple[list[tuple[int, int]], list[int]]:
        n = len(atoms)
        n_conn = [0] * n
        connect: list[tuple[int, int]] = []
        for i in range(n):
            for j in range(i + 1, n):
                if atoms[i].isbound(atoms[j]):
                    connect.append((i, j))
                    n_conn[i] += 1
                    n_conn[j] += 1
        return connect, n_conn

    def _get_carboxy_oxy_idx(
        self,
        atoms: list[PDBQTAtom],
        connect: list[tuple[int, int]],
        n_conn: list[int],
    ) -> list[tuple[int, int, int]]:
        co: list[tuple[int, int]] = []
        for i, j in connect:
            if atoms[i].atype in {"O", "OA"} and atoms[j].atype in {"C", "A"} and n_conn[i] == 1:
                co.append((j, i))
            if atoms[j].atype in {"O", "OA"} and atoms[i].atype in {"C", "A"} and n_conn[j] == 1:
                co.append((i, j))
        coo: list[tuple[int, int, int]] = []
        for i in range(len(co)):
            for j in range(i + 1, len(co)):
                if co[i][0] == co[j][0]:
                    o1, o2 = co[i][1], co[j][1]
                    coo.append((co[i][0], min(o1, o2), max(o1, o2)))
        return coo

    def _rm_carboxy(self, atoms: list[PDBQTAtom], idx_pairs: list[tuple[int, int, int]]) -> list[PDBQTAtom]:
        to_remove = sorted({x for triple in idx_pairs for x in triple}, reverse=True)
        for idx in to_remove:
            atoms.pop(idx)
        return atoms

    def _avg_carboxy(self, oxys: list[tuple[PDBQTAtom, PDBQTAtom]]) -> list[PDBQTAtom]:
        if self.e < 0:
            return [o for pair in oxys for o in pair]
        avgs: list[PDBQTAtom] = []
        for o1_atom, o2_atom in oxys:
            pseudo = deepcopy(o1_atom)
            o1, zn, o2 = o1_atom.getcoords(), self.zn.getcoords(), o2_atom.getcoords()
            d1 = _dist(o1, zn)
            d2 = _dist(o2, zn)
            oo = _dist(o1, o2)
            ratio = ((d2 - d1) / oo) ** self.e if oo > 0 else 0.0
            weight = (1.0 - ratio) / 2.0
            v12 = _raw_vec(o1, o2)
            pseudo.x, pseudo.y, pseudo.z = (o1[i] + v12[i] * weight for i in range(3))
            pseudo.name = " AVG"
            pseudo.atype = "OC"
            avgs.append(pseudo)
        return avgs

    def _build13(self, connect: list[tuple[int, int]]) -> dict[int, list[int]]:
        connect13: set[tuple[int, int]] = set()
        for i, j in connect:
            for x, y in connect:
                if j == x and i != y:
                    connect13.add((min(i, y), max(i, y)))
                if j == y and i != x:
                    connect13.add((min(i, x), max(i, x)))
                if i == x and j != y:
                    connect13.add((min(j, y), max(j, y)))
                if i == y and j != x:
                    connect13.add((min(j, x), max(j, x)))
        reach3: dict[int, list[int]] = {}
        for i, j in connect + sorted(connect13):
            reach3.setdefault(i, []).append(j)
            reach3.setdefault(j, []).append(i)
        return reach3

    def _rm_too_far(self, atoms: list[PDBQTAtom]) -> list[PDBQTAtom]:
        return [a for a in atoms if a.dist(self.zn) <= self.c]

    def _select_binders(self, near_atoms: list[PDBQTAtom], reach3: dict[int, list[int]]) -> list[PDBQTAtom]:
        remove: set[int] = set()
        for i, atom in enumerate(near_atoms):
            invalid = atom.atype not in self._VALID_BINDERS
            too_far = atom.dist(self.zn) > self.c
            connected = i in reach3
            if invalid or too_far:
                remove.add(i)
            elif i not in remove and connected:
                remove.update(reach3[i])
        return [atom for i, atom in enumerate(near_atoms) if i not in remove]

    def tetrahedral_pseudo(self, distance: float = 2.0) -> PDBQTAtom | None:
        if len(self.rec) != 3:
            return None
        zn = self.zn.getcoords()
        pseudo = deepcopy(self.zn)
        pseudo.name = " TZ "
        pseudo.atype = "TZ"
        a, b, c = (atom.getcoords() for atom in self.rec)
        w = 2 * int(_dihedral(a, b, c, zn) > 0) - 1
        nv = _cross_prod(_raw_vec(a, b), _raw_vec(b, c))
        nv_len = _dist(tuple(nv), (0.0, 0.0, 0.0))
        if nv_len == 0:
            return None
        nvn = [w * distance * nv[i] / nv_len for i in range(3)]
        pseudo.x, pseudo.y, pseudo.z = (zn[i] + nvn[i] for i in range(3))
        return pseudo


def add_zinc_pseudoatoms(
    input_pdbqt: Path | str,
    output_pdbqt: Path | str | None = None,
    distance: float = 2.0,
    carboxy: float = 0.5,
    cutoff: float = 2.5,
) -> tuple[Path, int]:
    """Generate a *_TZ.pdbqt receptor file with tetrahedral TZ pseudo-atoms."""
    in_path = Path(input_pdbqt)
    out_path = Path(output_pdbqt) if output_pdbqt is not None else in_path.with_name(f"{in_path.stem}_TZ{in_path.suffix}")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    atoms, _num_tz, last_serial, non_atom_text = load_pdbqt(in_path)
    atoms_by_zn = brute_nearby_atoms(atoms)

    tz_list: list[PDBQTAtom] = []
    for alist in atoms_by_zn:
        shell = ZnShell(alist[0], cutoff_dist=cutoff, carboxy_exp=carboxy)
        shell.proc_rec(alist[1:])
        tz = shell.tetrahedral_pseudo(distance=distance)
        if tz is not None:
            tz_list.append(tz)

    for tz in tz_list:
        last_serial += 1
        tz.serial = last_serial
        atoms.append(tz)

    with open(out_path, "w", encoding="utf-8") as handle:
        for counter, atom in enumerate(atoms):
            if counter in non_atom_text:
                handle.writelines(non_atom_text[counter])
            handle.write(atom.getline())
        if "last" in non_atom_text:
            handle.writelines(non_atom_text["last"])

    return out_path, len(tz_list)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m carbondock.engines.zinc_pseudo <receptor.pdbqt> [output_TZ.pdbqt]")
        raise SystemExit(2)
    out, count = add_zinc_pseudoatoms(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(f"Wrote {count} TZ atoms on {out}.")
