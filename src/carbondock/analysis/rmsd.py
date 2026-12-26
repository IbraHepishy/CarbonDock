"""Heavy-atom redocking RMSD validation (RDKit symmetry-corrected or pure-Python fallback)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from carbondock.chemistry.filters import _normalize_mol2_text
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import PoseResult


def _load_rdkit_heavy(path: Path):
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        return None

    ext = path.suffix.lower()
    mol = None
    rd_logger: Any = RDLogger
    rd_logger.DisableLog("rdApp.warning")
    try:
        if ext == ".pdb":
            mol = Chem.MolFromPDBFile(str(path), removeHs=True)
        elif ext in {".sdf", ".sd", ".mol"}:
            mol = Chem.MolFromMolFile(str(path), removeHs=True)
        elif ext == ".mol2":
            raw = path.read_text(encoding="utf-8", errors="replace")
            mol = Chem.MolFromMol2Block(_normalize_mol2_text(raw), removeHs=True)
    finally:
        rd_logger.EnableLog("rdApp.warning")
    return mol


def _min_cost_assignment(cost: list[list[float]]) -> list[int]:
    """Solve square linear assignment in pure Python (O(n^3), Jonker-Volgenant/Kuhn-Munkres)."""
    n = len(cost)
    u = [0.0] * (n + 1)
    v = [0.0] * (n + 1)
    p = [0] * (n + 1)
    way = [0] * (n + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [float("inf")] * (n + 1)
        used = [False] * (n + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = float("inf")
            j1 = 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    ans = [0] * n
    for j in range(1, n + 1):
        if p[j] > 0:
            ans[p[j] - 1] = j - 1
    return ans


def _pair_by_element_and_proximity(ref_atoms, pose_atoms) -> list[tuple[Any, Any]] | None:
    """Optimal minimum-distance pairing grouped by element when atom order/names differ."""
    from collections import defaultdict

    def _elem(atom) -> str:
        el = (atom.element or "").strip().upper()
        if el:
            return el
        name = (atom.name or "").strip().lstrip("0123456789")
        return name[:1].upper() or "X"

    ref_groups: dict[str, list[Any]] = defaultdict(list)
    pose_groups: dict[str, list[Any]] = defaultdict(list)
    for a in ref_atoms:
        ref_groups[_elem(a)].append(a)
    for b in pose_atoms:
        pose_groups[_elem(b)].append(b)

    if set(ref_groups.keys()) != set(pose_groups.keys()):
        return None
    if any(len(ref_groups[k]) != len(pose_groups[k]) for k in ref_groups):
        return None

    pairs: list[tuple[Any, Any]] = []
    for elem, r_list in ref_groups.items():
        p_list = pose_groups[elem]
        if len(r_list) == 1:
            pairs.append((r_list[0], p_list[0]))
            continue
        cost = [
            [(ra.x - pb.x) ** 2 + (ra.y - pb.y) ** 2 + (ra.z - pb.z) ** 2 for pb in p_list]
            for ra in r_list
        ]
        assign = _min_cost_assignment(cost)
        for i, j in enumerate(assign):
            pairs.append((r_list[i], p_list[j]))
    return pairs


def _try_spyrmsd(ref_mol: Any, pose_mol: Any) -> float | None:
    """Compute symmetry-corrected heavy-atom RMSD via optional ``spyrmsd`` if installed."""
    try:
        import numpy as np
        from rdkit import Chem
        from spyrmsd import rmsd as spy_rmsd  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        if ref_mol.GetNumConformers() == 0 or pose_mol.GetNumConformers() == 0:
            return None
        ref_coords = np.asarray(ref_mol.GetConformer().GetPositions(), dtype=float)
        pose_coords = np.asarray(pose_mol.GetConformer().GetPositions(), dtype=float)
        if ref_coords.shape != pose_coords.shape or ref_coords.shape[0] == 0:
            return None
        ref_anum = np.asarray([a.GetAtomicNum() for a in ref_mol.GetAtoms()], dtype=int)
        pose_anum = np.asarray([a.GetAtomicNum() for a in pose_mol.GetAtoms()], dtype=int)
        ref_adj = Chem.GetAdjacencyMatrix(ref_mol)
        pose_adj = Chem.GetAdjacencyMatrix(pose_mol)
        val = spy_rmsd.symmrmsd(
            ref_coords,
            pose_coords,
            ref_anum,
            pose_anum,
            ref_adj,
            pose_adj,
            minimize=False,
        )
        return float(val)
    except Exception:  # noqa: BLE001
        return None


def compute_heavy_atom_rmsd(reference_path: Path | str, pose_path: Path | str) -> float:
    """Compute heavy-atom RMSD (Angstroms) between a reference ligand and a docked pose."""
    ref_p = Path(reference_path)
    pose_p = Path(pose_path)
    if not ref_p.is_file():
        raise FileNotFoundError(f"Reference ligand not found: {ref_p}")
    if not pose_p.is_file():
        raise FileNotFoundError(f"Pose file not found: {pose_p}")

    ref_mol = _load_rdkit_heavy(ref_p)
    pose_mol = _load_rdkit_heavy(pose_p)
    if ref_mol is not None and pose_mol is not None:
        spy_val = _try_spyrmsd(ref_mol, pose_mol)
        if spy_val is not None:
            return spy_val
        try:
            from rdkit import RDLogger
            from rdkit.Chem import AllChem, rdMolAlign

            rd_logger: Any = RDLogger
            rd_logger.DisableLog("rdApp.warning")
            try:
                try:
                    return float(rdMolAlign.CalcRMS(ref_mol, pose_mol))
                except Exception:  # noqa: BLE001
                    assigned = AllChem.AssignBondOrdersFromTemplate(ref_mol, pose_mol)
                    return float(rdMolAlign.CalcRMS(ref_mol, assigned))
            finally:
                rd_logger.EnableLog("rdApp.warning")
        except Exception:  # noqa: BLE001
            pass

    ref_atoms = [a for a in StructureInfo(ref_p).atoms if not a.is_hydrogen]
    pose_atoms = [a for a in StructureInfo(pose_p).atoms if not a.is_hydrogen]

    if not ref_atoms or not pose_atoms:
        raise ValueError("Reference or pose contains no heavy atoms")
    if len(ref_atoms) != len(pose_atoms):
        raise ValueError(
            f"Heavy atom count mismatch for RMSD: reference={len(ref_atoms)}, pose={len(pose_atoms)}"
        )

    # Match by atom name when unique and identical, else element-grouped proximity, else positional
    ref_by_name = {a.name.strip(): a for a in ref_atoms}
    pose_by_name = {a.name.strip(): a for a in pose_atoms}
    if len(ref_by_name) == len(ref_atoms) and set(ref_by_name.keys()) == set(pose_by_name.keys()):
        pairs = [(ref_by_name[name], pose_by_name[name]) for name in ref_by_name]
    else:
        pairs = _pair_by_element_and_proximity(ref_atoms, pose_atoms) or list(zip(ref_atoms, pose_atoms))

    sq_sum = sum(
        (a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2
        for a, b in pairs
    )
    return math.sqrt(sq_sum / len(pairs))


def annotate_poses_with_ref_rmsd(
    poses: list[PoseResult],
    reference_path: Path | str,
) -> list[PoseResult]:
    """Populate PoseResult.ref_rmsd, preferring bond-order-exact SDF over PDB."""
    ref_p = Path(reference_path)
    for pose in poses:
        pose.ref_rmsd = None
        pose_file: Path | None = None
        if pose.sdf_path is not None and Path(pose.sdf_path).is_file():
            pose_file = Path(pose.sdf_path)
        elif pose.pdb_path is not None and Path(pose.pdb_path).is_file():
            pose_file = Path(pose.pdb_path)
        if pose_file is not None:
            try:
                pose.ref_rmsd = round(compute_heavy_atom_rmsd(ref_p, pose_file), 4)
            except Exception:  # noqa: BLE001
                pose.ref_rmsd = None
    return poses
