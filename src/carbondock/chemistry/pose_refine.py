"""Opt-in in-pocket MMFF94s (ε=4r) ligand pose refinement with receptor steric clash guard."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any

from carbondock.chemistry.pose_reconstruct import write_rdkit_pose_pdb_with_conect
from carbondock.chemistry.structure import StructureInfo


@dataclass
class RefinementResult:
    """Structured outcome from opt-in in-pocket MMFF94s local pose refinement."""

    ok: bool
    sdf_path: Path | None = None
    pdb_path: Path | None = None
    heavy_rmsd_shift: float = 0.0
    pre_strain_kcal: float | None = None
    post_strain_kcal: float | None = None
    min_receptor_dist: float | None = None
    applied_max_disp: float = 0.0
    method: str = "MMFF94s-InPocket (ε=4r)"
    note: str = ""


def _heavy_coords(mol: Any) -> list[tuple[float, float, float]]:
    conf = mol.GetConformer()
    out: list[tuple[float, float, float]] = []
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() > 1:
            pos = conf.GetAtomPosition(atom.GetIdx())
            out.append((float(pos.x), float(pos.y), float(pos.z)))
    return out


def _min_distance_to_coords(
    lig_coords: list[tuple[float, float, float]],
    rec_coords: list[tuple[float, float, float]],
) -> float | None:
    if not lig_coords or not rec_coords:
        return None
    best_d2 = float("inf")
    for lx, ly, lz in lig_coords:
        for rx, ry, rz in rec_coords:
            dx = lx - rx
            dy = ly - ry
            dz = lz - rz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
    return math.sqrt(best_d2) if math.isfinite(best_d2) else None


def _pocket_receptor_coords(
    receptor_pdb: Path | None,
    lig_coords: list[tuple[float, float, float]],
    cutoff: float = 6.0,
) -> list[tuple[float, float, float]]:
    if receptor_pdb is None or not receptor_pdb.is_file() or not lig_coords:
        return []
    xs = [c[0] for c in lig_coords]
    ys = [c[1] for c in lig_coords]
    zs = [c[2] for c in lig_coords]
    x0, x1 = min(xs) - cutoff, max(xs) + cutoff
    y0, y1 = min(ys) - cutoff, max(ys) + cutoff
    z0, z1 = min(zs) - cutoff, max(zs) + cutoff
    out: list[tuple[float, float, float]] = []
    for atom in StructureInfo.from_cache(receptor_pdb).atoms:
        if atom.is_hydrogen:
            continue
        if x0 <= atom.x <= x1 and y0 <= atom.y <= y1 and z0 <= atom.z <= z1:
            out.append((atom.x, atom.y, atom.z))
    return out


def _heavy_rmsd_between(
    coords_a: list[tuple[float, float, float]],
    coords_b: list[tuple[float, float, float]],
) -> float:
    if not coords_a or len(coords_a) != len(coords_b):
        return 0.0
    total = sum(
        (ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2
        for (ax, ay, az), (bx, by, bz) in zip(coords_a, coords_b)
    )
    return math.sqrt(total / len(coords_a))


def _measure_tethered_strain(mol: Any, allchem: Any, props: Any) -> float | None:
    """Measure heavy-atom-tethered MMFF94s (ε=4r, 0.05 Å) strain matching pose_audit.py."""
    from rdkit import Chem

    bound_mol = Chem.Mol(mol)
    ff_bound = allchem.MMFFGetMoleculeForceField(bound_mol, props)
    if ff_bound is None:
        return None
    for atom in bound_mol.GetAtoms():
        if atom.GetAtomicNum() > 1:
            ff_bound.MMFFAddPositionConstraint(atom.GetIdx(), 0.05, 100.0)
    ff_bound.Minimize(maxIts=200)
    ff_eval = allchem.MMFFGetMoleculeForceField(bound_mol, props)
    if ff_eval is None:
        return None
    e_bound = float(ff_eval.CalcEnergy())

    relaxed = Chem.Mol(bound_mol)
    ff_rel = allchem.MMFFGetMoleculeForceField(relaxed, props)
    if ff_rel is None:
        return None
    ff_rel.Minimize(maxIts=500)
    e_rel = float(ff_rel.CalcEnergy())
    return round(max(0.0, e_bound - e_rel), 2)


def refine_pose_in_pocket(
    pose_sdf: Path | str,
    receptor_pdb: Path | str | None,
    out_sdf: Path | str,
    *,
    out_pdb: Path | str | None = None,
    max_heavy_disp: float = 0.20,
    remark: str = "",
) -> RefinementResult:
    """Locally relax a docked SDF pose with MMFF94s (ε=4r) and a receptor steric clash guard.

    Tries descending heavy-atom tether radii ``[max_heavy_disp, max_heavy_disp * 0.5, 0.05]``
    and accepts the first displacement that never worsens the minimum heavy-atom distance
    to nearby pocket residues past ``min(before_min_dist - 0.10, 2.35) Å``.
    Native docking scores are never modified.
    """
    src = Path(pose_sdf)
    if not src.is_file():
        return RefinementResult(ok=False, note=f"Pose SDF not found: {src}")

    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem
    except ImportError:
        return RefinementResult(ok=False, note="RDKit unavailable for pose refinement.")

    try:
        mol = Chem.MolFromMolFile(str(src), removeHs=False)
        if mol is None or mol.GetNumConformers() == 0:
            return RefinementResult(ok=False, note="Could not load ligand pose with 3D coordinates.")
        work = Chem.AddHs(Chem.Mol(mol), addCoords=True)
        allchem: Any = AllChem
        if not allchem.MMFFHasAllMoleculeParams(work):
            return RefinementResult(ok=False, note="MMFF94s parameters unavailable for this chemotype.")
        props = allchem.MMFFGetMoleculeProperties(work, mmffVariant="MMFF94s")
        if props is None:
            return RefinementResult(ok=False, note="MMFF94s properties unavailable.")
        props.SetMMFFDielectricModel(2)
        props.SetMMFFDielectricConstant(4.0)

        base_coords = _heavy_coords(work)
        pre_strain = _measure_tethered_strain(work, allchem, props)
        rec_path = Path(receptor_pdb) if receptor_pdb is not None else None
        pocket_coords = _pocket_receptor_coords(rec_path, base_coords, cutoff=6.0)
        before_min_dist = _min_distance_to_coords(base_coords, pocket_coords)
        clash_floor = min(before_min_dist - 0.10, 2.35) if before_min_dist is not None else None

        hi = max(0.05, min(0.50, float(max_heavy_disp)))
        radii: list[float] = []
        for r in (hi, round(hi * 0.5, 4), 0.05):
            if r >= 0.05 and all(abs(r - prev) > 1e-4 for prev in radii):
                radii.append(r)

        chosen_mol: Any = None
        chosen_disp = 0.0
        chosen_min_dist = before_min_dist
        chosen_shift = 0.0

        for disp in radii:
            cand = Chem.Mol(work)
            ff = allchem.MMFFGetMoleculeForceField(cand, props)
            if ff is None:
                continue
            for atom in cand.GetAtoms():
                if atom.GetAtomicNum() > 1:
                    ff.MMFFAddPositionConstraint(atom.GetIdx(), disp, 100.0)
            ff.Minimize(maxIts=250)
            cand_coords = _heavy_coords(cand)
            after_min_dist = _min_distance_to_coords(cand_coords, pocket_coords)
            if clash_floor is not None and after_min_dist is not None and after_min_dist < clash_floor:
                continue
            chosen_mol = cand
            chosen_disp = disp
            chosen_min_dist = after_min_dist
            chosen_shift = _heavy_rmsd_between(base_coords, cand_coords)
            break

        if chosen_mol is None:
            return RefinementResult(
                ok=False,
                pre_strain_kcal=pre_strain,
                min_receptor_dist=round(before_min_dist, 3) if before_min_dist is not None else None,
                note="All tether radii violated receptor steric clash guard; kept raw pose.",
            )

        post_strain = _measure_tethered_strain(chosen_mol, allchem, props)
        dest_sdf = Path(out_sdf)
        dest_sdf.parent.mkdir(parents=True, exist_ok=True)
        writer = Chem.SDWriter(str(dest_sdf))
        writer.write(chosen_mol)
        writer.close()
        if not dest_sdf.is_file() or dest_sdf.stat().st_size == 0:
            return RefinementResult(ok=False, note="Failed to write refined SDF.")

        dest_pdb: Path | None = None
        if out_pdb is not None:
            dest_pdb = write_rdkit_pose_pdb_with_conect(
                chosen_mol,
                out_pdb,
                remark=remark or f"Refined MMFF94s (eps=4r, tether={chosen_disp:.2f} A)",
            )

        return RefinementResult(
            ok=True,
            sdf_path=dest_sdf,
            pdb_path=dest_pdb,
            heavy_rmsd_shift=round(chosen_shift, 3),
            pre_strain_kcal=pre_strain,
            post_strain_kcal=post_strain,
            min_receptor_dist=round(chosen_min_dist, 3) if chosen_min_dist is not None else None,
            applied_max_disp=chosen_disp,
            method="MMFF94s-InPocket (ε=4r)",
            note=f"Tether {chosen_disp:.2f} Å, shift {chosen_shift:.3f} Å.",
        )
    except Exception as exc:  # noqa: BLE001
        return RefinementResult(ok=False, note=f"Refinement skipped ({exc}).")
