"""Bond-order-preserving pose reconstruction across the PDBQT docking boundary."""

from __future__ import annotations

from collections import Counter
import math
from pathlib import Path
from typing import Any

from carbondock.chemistry.structure import AtomRecord

# Approximate covalent radii (Angstroms) for topology perception of docked heavy atoms.
_COVALENT_RADII: dict[str, float] = {
    "H": 0.31, "B": 0.84, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57,
    "SI": 1.11, "P": 1.07, "S": 1.05, "CL": 1.02, "SE": 1.20, "BR": 1.20,
    "I": 1.39, "FE": 1.32, "ZN": 1.22, "MG": 1.41, "CA": 1.76, "MN": 1.39,
    "CU": 1.32, "NI": 1.24, "CO": 1.26,
}
_DEFAULT_COV_RADIUS = 0.80


def _norm_elem(raw: str, fallback_name: str = "") -> str:
    tok = (raw or "").strip()
    if tok:
        cleaned = "".join(ch for ch in tok if ch.isalpha())
        if cleaned:
            return cleaned[0].upper() + cleaned[1:].lower()
    stripped = "".join(ch for ch in (fallback_name or "").strip() if ch.isalpha())
    if not stripped:
        return "C"
    if len(stripped) >= 2 and stripped[:2].upper() in {"CL", "BR", "SI", "SE"}:
        return stripped[:2].capitalize()
    return stripped[0].upper()


def compute_inchikey(smiles: str | None = None, mol_path: Path | str | None = None) -> str:
    """Compute standard InChIKey from SMILES or structure file ('' if RDKit unavailable)."""
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        return ""

    mol = None
    rd_logger: Any = RDLogger
    rd_logger.DisableLog("rdApp.warning")
    rd_logger.DisableLog("rdApp.error")
    try:
        if smiles:
            mol = Chem.MolFromSmiles(smiles.strip())
        if mol is None and mol_path is not None:
            p = Path(mol_path)
            if p.is_file():
                ext = p.suffix.lower()
                if ext in {".sdf", ".sd", ".mol"}:
                    mol = Chem.MolFromMolFile(str(p), removeHs=True)
                elif ext == ".pdb":
                    mol = Chem.MolFromPDBFile(str(p), removeHs=True)
                elif ext == ".mol2":
                    mol = Chem.MolFromMol2File(str(p), removeHs=True)
        if mol is None:
            return ""
        return str(Chem.MolToInchiKey(mol) or "")
    except Exception:  # noqa: BLE001
        return ""
    finally:
        rd_logger.EnableLog("rdApp.warning")
        rd_logger.EnableLog("rdApp.error")


def format_conect_lines(bonds: list[tuple[int, int]]) -> list[str]:
    """Format PDB CONECT records (1-based serials, max 4 neighbors per record)."""
    adj: dict[int, list[int]] = {}
    for a, b in bonds:
        if a == b:
            continue
        adj.setdefault(a, [])
        adj.setdefault(b, [])
        if b not in adj[a]:
            adj[a].append(b)
        if a not in adj[b]:
            adj[b].append(a)

    lines: list[str] = []
    for src in sorted(adj):
        nbrs = sorted(adj[src])
        for start in range(0, len(nbrs), 4):
            chunk = nbrs[start : start + 4]
            lines.append(f"CONECT{src:5d}" + "".join(f"{n:5d}" for n in chunk) + "\n")
    return lines


def write_rdkit_pose_pdb_with_conect(
    mol: Any,
    out_pdb: Path | str,
    *,
    remark: str = "",
    res_name: str = "LIG",
    chain: str = "Z",
    res_seq: str = "1",
) -> Path:
    """Write an RDKit 3D molecule as an 80-column PDB with explicit CONECT records."""
    out = Path(out_pdb)
    out.parent.mkdir(parents=True, exist_ok=True)
    conf = mol.GetConformer()
    rn = (res_name.strip() or "LIG")[:3]
    ch = (chain.strip() or "Z")[:1]
    rs = (str(res_seq).strip() or "1")[:4]

    lines: list[str] = []
    if remark:
        lines.append(f"REMARK {remark}\n")
    elem_counts: dict[str, int] = {}
    for idx, atom in enumerate(mol.GetAtoms(), start=1):
        sym = atom.GetSymbol()
        elem_counts[sym] = elem_counts.get(sym, 0) + 1
        aname = f"{sym}{elem_counts[sym]}"[:4]
        pos = conf.GetAtomPosition(idx - 1)
        rec = AtomRecord(
            record="HETATM",
            serial=idx,
            name=aname,
            alt_loc="",
            res_name=rn,
            chain=ch,
            res_seq=rs,
            icode="",
            x=float(pos.x),
            y=float(pos.y),
            z=float(pos.z),
            element=sym,
        )
        lines.append(rec.format_pdb_line())

    bonds = [(b.GetBeginAtomIdx() + 1, b.GetEndAtomIdx() + 1) for b in mol.GetBonds()]
    lines.extend(format_conect_lines(bonds))
    lines.append("END\n")
    out.write_text("".join(lines), encoding="utf-8")
    return out


def _build_topology_mol(atoms_elems: list[str], bonds: list[tuple[int, int]]):
    from rdkit import Chem

    rw = Chem.RWMol()
    for elem in atoms_elems:
        rw.AddAtom(Chem.Atom(elem))
    for i, j in bonds:
        if i != j and rw.GetBondBetweenAtoms(i, j) is None:
            rw.AddBond(i, j, Chem.BondType.SINGLE)
    mol = rw.GetMol()
    mol.UpdatePropertyCache(strict=False)
    return mol


def _infer_heavy_bonds_by_distance(heavy_atoms: list[AtomRecord]) -> list[tuple[int, int]]:
    bonds: list[tuple[int, int]] = []
    n = len(heavy_atoms)
    for i in range(n):
        ai = heavy_atoms[i]
        ri = _COVALENT_RADII.get(_norm_elem(ai.element, ai.name).upper(), _DEFAULT_COV_RADIUS)
        for j in range(i + 1, n):
            aj = heavy_atoms[j]
            rj = _COVALENT_RADII.get(_norm_elem(aj.element, aj.name).upper(), _DEFAULT_COV_RADIUS)
            dx = ai.x - aj.x
            dy = ai.y - aj.y
            dz = ai.z - aj.z
            d2 = dx * dx + dy * dy + dz * dz
            max_d = ri + rj + 0.45
            if 0.25 <= d2 <= max_d * max_d:
                bonds.append((i, j))
    return bonds


def _map_pose_onto_template_mol(pose_atoms: list[AtomRecord], template_mol: Any) -> Any | None:
    """Map docked heavy-atom coordinates onto an authoritative RDKit template molecule."""
    from rdkit import Chem

    tmpl_heavy = Chem.RemoveHs(Chem.Mol(template_mol))
    n_tmpl = tmpl_heavy.GetNumAtoms()
    heavy_pose = [a for a in pose_atoms if not a.is_hydrogen]
    if n_tmpl == 0 or len(heavy_pose) != n_tmpl:
        return None

    tmpl_elems = [a.GetSymbol() for a in tmpl_heavy.GetAtoms()]
    pose_elems = [_norm_elem(a.element, a.name) for a in heavy_pose]
    if Counter(tmpl_elems) != Counter(pose_elems):
        return None

    tmpl_bonds = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in tmpl_heavy.GetBonds()]
    tmpl_topo = _build_topology_mol(tmpl_elems, tmpl_bonds)
    pose_bonds = _infer_heavy_bonds_by_distance(heavy_pose)
    pose_topo = _build_topology_mol(pose_elems, pose_bonds)

    # Match maps pose_topo atom index -> tmpl_topo atom index?
    # GetSubstructMatch(query) returns tuple indexed by query atom -> target atom index.
    match = tmpl_topo.GetSubstructMatch(pose_topo)
    pose_idx_for_tmpl: list[int] | None = None
    if len(match) == n_tmpl:
        inv = [0] * n_tmpl
        for pose_i, tmpl_i in enumerate(match):
            inv[tmpl_i] = pose_i
        pose_idx_for_tmpl = inv
    elif tmpl_elems == pose_elems:
        # Fallback when bond distortion breaks distance inference: check template bond lengths directly
        ok = True
        for i, j in tmpl_bonds:
            ai, aj = heavy_pose[i], heavy_pose[j]
            d = math.sqrt((ai.x - aj.x) ** 2 + (ai.y - aj.y) ** 2 + (ai.z - aj.z) ** 2)
            if not (0.75 <= d <= 2.40):
                ok = False
                break
        if ok:
            pose_idx_for_tmpl = list(range(n_tmpl))

    if pose_idx_for_tmpl is None:
        return None

    mapped = Chem.Mol(tmpl_heavy)
    conf = Chem.Conformer(n_tmpl)
    for tmpl_i, pose_i in enumerate(pose_idx_for_tmpl):
        a = heavy_pose[pose_i]
        conf.SetAtomPosition(tmpl_i, (float(a.x), float(a.y), float(a.z)))
    mapped.RemoveAllConformers()
    mapped.AddConformer(conf, assignId=True)
    Chem.AssignStereochemistryFrom3D(mapped)
    with_h = Chem.AddHs(mapped, addCoords=True)
    return with_h


def _try_meeko_reconstruct(raw_pdbqt_block: str) -> Any | None:
    if not raw_pdbqt_block or "REMARK SMILES" not in raw_pdbqt_block:
        return None
    try:
        from meeko import PDBQTMolecule, RDKitMolCreate

        pdbqt_mol = PDBQTMolecule(raw_pdbqt_block, skip_typing=True)
        mols = RDKitMolCreate.from_pdbqt_mol(pdbqt_mol)
        if mols and mols[0] is not None:
            return mols[0]
    except Exception:  # noqa: BLE001
        return None
    return None


def _relax_hydrogens_only(mol: Any) -> Any:
    """Relax only hydrogen positions via MMFF94s (ε=4r), restoring exact heavy-atom coordinates."""
    if mol is None or mol.GetNumConformers() == 0:
        return mol
    try:
        from rdkit.Chem import AllChem

        allchem: Any = AllChem
        if not allchem.MMFFHasAllMoleculeParams(mol):
            return mol
        props = allchem.MMFFGetMoleculeProperties(mol, mmffVariant="MMFF94s")
        if props is None:
            return mol
        props.SetMMFFDielectricModel(2)
        props.SetMMFFDielectricConstant(4.0)
        ff = allchem.MMFFGetMoleculeForceField(mol, props)
        if ff is None:
            return mol

        conf = mol.GetConformer()
        saved_heavy: list[tuple[int, tuple[float, float, float]]] = []
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() > 1:
                idx = atom.GetIdx()
                pos = conf.GetAtomPosition(idx)
                saved_heavy.append((idx, (float(pos.x), float(pos.y), float(pos.z))))
                ff.MMFFAddPositionConstraint(idx, 0.0, 10000.0)
        ff.Minimize(maxIts=150)

        # Guarantee 0.000000 Å drift on docked heavy-atom coordinates
        for idx, xyz in saved_heavy:
            conf.SetAtomPosition(idx, xyz)
    except Exception:  # noqa: BLE001
        pass
    return mol


def refine_pose_mmff94s(
    sdf_path: Path | str,
    out_sdf: Path | str,
    *,
    max_heavy_disp: float = 0.15,
) -> bool:
    """Opt-in constrained MMFF94s (ε=4r) pose refinement helper (never run automatically)."""
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem

        src = Path(sdf_path)
        mol = Chem.MolFromMolFile(str(src), removeHs=False)
        if mol is None or mol.GetNumConformers() == 0:
            return False
        allchem: Any = AllChem
        if not allchem.MMFFHasAllMoleculeParams(mol):
            return False
        props = allchem.MMFFGetMoleculeProperties(mol, mmffVariant="MMFF94s")
        if props is None:
            return False
        props.SetMMFFDielectricModel(2)
        props.SetMMFFDielectricConstant(4.0)
        ff = allchem.MMFFGetMoleculeForceField(mol, props)
        if ff is None:
            return False
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() > 1:
                ff.MMFFAddPositionConstraint(atom.GetIdx(), float(max_heavy_disp), 100.0)
        ff.Minimize(maxIts=250)
        dest = Path(out_sdf)
        dest.parent.mkdir(parents=True, exist_ok=True)
        writer = Chem.SDWriter(str(dest))
        writer.write(mol)
        writer.close()
        return dest.is_file() and dest.stat().st_size > 0
    except Exception:  # noqa: BLE001
        return False


def reconstruct_pose_with_bond_orders(
    pose_atoms: list[AtomRecord],
    template_sdf: Path | str | None,
    out_sdf: Path | str,
    out_pdb: Path | str | None = None,
    *,
    raw_pdbqt_block: str = "",
    remark: str = "",
) -> tuple[Path | None, bool]:
    """Reconstruct a docked pose with exact bond orders, formal charges, and CONECT PDB.

    Tries Meeko's metadata-driven reconstruction first, then maps docked heavy-atom
    coordinates onto the authoritative prepared SDF template via graph isomorphism
    (handling arbitrary atom reordering across Vina, Smina, GNINA, AD4, and Open Babel).
    """
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        return None, False

    rd_logger: Any = RDLogger
    rd_logger.DisableLog("rdApp.warning")
    try:
        mol = _try_meeko_reconstruct(raw_pdbqt_block)

        if mol is None and template_sdf is not None:
            t_path = Path(template_sdf)
            if t_path.is_file():
                tmpl = Chem.MolFromMolFile(str(t_path), removeHs=False)
                if tmpl is not None:
                    mol = _map_pose_onto_template_mol(pose_atoms, tmpl)
    finally:
        rd_logger.EnableLog("rdApp.warning")

    if mol is None:
        return None, False

    try:
        mol = _relax_hydrogens_only(mol)
        sdf_out = Path(out_sdf)
        sdf_out.parent.mkdir(parents=True, exist_ok=True)
        writer = Chem.SDWriter(str(sdf_out))
        writer.write(mol)
        writer.close()
        if not sdf_out.is_file() or sdf_out.stat().st_size == 0:
            return None, False
        if out_pdb is not None:
            write_rdkit_pose_pdb_with_conect(mol, out_pdb, remark=remark)
        return sdf_out, True
    except Exception:  # noqa: BLE001
        return None, False
