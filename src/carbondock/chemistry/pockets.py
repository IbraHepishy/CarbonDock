"""Binding-pocket scoring, pyKVFinder+fpocket consensus merging, and dispatcher.

Detector implementations (pyKVFinder, fpocket, P2Rank, builtin) live in
``carbondock.chemistry.pocket_backends`` and are re-exported here so existing
imports and ``unittest.mock.patch("carbondock.chemistry.pockets.*")`` targets stay intact.
"""

from __future__ import annotations

import math
from pathlib import Path
import threading
from typing import Iterable

from carbondock.chemistry.pocket_backends import (
    PocketInfo,
    _PYKVFINDER_SUBPROCESS_SCRIPT,
    _PyKVFinderDictNoiseFilter,
    _coords_stats,
    _format_residue_label,
    _is_mocked_pykvfinder,
    _iter_cavity_voxel_indices,
    _optimal_box_edge,
    _run_pykvfinder_in_subprocess,
    _unit_vec,
    _write_heavy_atom_pdb_for_pykvfinder,
    detect_pockets_builtin,
    detect_pockets_fpocket,
    detect_pockets_p2rank,
    detect_pockets_pykvfinder,
    has_pykvfinder,
    parse_fpocket_output,
    parse_p2rank_output,
)
from carbondock.core.models import LigandItem, LigandStatus
from carbondock.core.paths import ToolRegistry

__all__ = [
    "PocketInfo",
    "_PYKVFINDER_SUBPROCESS_SCRIPT",
    "_PyKVFinderDictNoiseFilter",
    "_coords_stats",
    "_format_residue_label",
    "_is_mocked_pykvfinder",
    "_iter_cavity_voxel_indices",
    "_optimal_box_edge",
    "_run_pykvfinder_in_subprocess",
    "_unit_vec",
    "_write_heavy_atom_pdb_for_pykvfinder",
    "detect_and_rank_pockets",
    "detect_pockets_builtin",
    "detect_pockets_consensus",
    "detect_pockets_fpocket",
    "detect_pockets_p2rank",
    "detect_pockets_pykvfinder",
    "estimate_ligand_volume",
    "has_pykvfinder",
    "merge_consensus_pockets",
    "parse_fpocket_output",
    "parse_p2rank_output",
    "score_pocket_for_ligand",
]


def estimate_ligand_volume(heavy_atoms: int = 0, radius_of_gyration: float = 0.0) -> float:
    """Estimate ligand molecular volume in A^3 from heavy-atom count or radius of gyration."""
    if heavy_atoms > 0:
        return max(80.0, float(heavy_atoms) * 18.0)
    if radius_of_gyration > 0:
        return max(120.0, (4.0 / 3.0) * math.pi * (float(radius_of_gyration) ** 3))
    return 300.0


def score_pocket_for_ligand(
    pocket: PocketInfo,
    heavy_atoms: int = 0,
    radius_of_gyration: float = 0.0,
    aspect_ratio: float = 0.21,
) -> PocketInfo:
    """Evaluate how well a pocket's volume and depth accommodate a ligand (0-100 score)."""
    est_vol = estimate_ligand_volume(heavy_atoms, radius_of_gyration)
    ratio = pocket.volume / max(1.0, est_vol)

    if ratio < 0.85:
        status = "Too small"
        base = max(5.0, 45.0 * ratio)
    elif ratio < 1.3:
        status = "Tight fit"
        base = 55.0 + 25.0 * ((ratio - 0.85) / 0.45)
    elif ratio <= 5.0:
        status = "Good fit"
        base = 85.0 + 15.0 * (1.0 - abs(ratio - 2.5) / 2.5)
    else:
        status = "Large cavity"
        base = max(55.0, 82.0 - 3.0 * (ratio - 5.0))

    bonus = 0.0
    if pocket.druggability_score is not None:
        bonus = max(0.0, min(10.0, float(pocket.druggability_score) * 10.0))
    elif pocket.avg_depth is not None:
        bonus = max(0.0, min(10.0, float(pocket.avg_depth) * 0.5))

    score = round(min(100.0, max(0.0, base + bonus)), 1)
    lig_edge = float(_optimal_box_edge(radius_of_gyration, aspect_ratio=aspect_ratio)) if radius_of_gyration > 0 else 20.0
    dx, dy, dz = pocket.dimensions
    rec_box = (
        round(max(lig_edge, min(dx + 6.0, 42.0)), 2),
        round(max(lig_edge, min(dy + 6.0, 42.0)), 2),
        round(max(lig_edge, min(dz + 6.0, 42.0)), 2),
    )

    pocket.ligand_fit_score = score
    pocket.ligand_fit_status = status
    pocket.recommended_box_size = rec_box
    return pocket


def rank_pockets_for_ligands(
    pockets: list[PocketInfo],
    ligands: Iterable[LigandItem] | None = None,
    aspect_ratio: float = 0.21,
) -> list[PocketInfo]:
    """Score and rank pockets against the largest active ligand in a series (or default box sizing)."""
    active = [
        lig
        for lig in (ligands or ())
        if lig.status not in {LigandStatus.FAILED, LigandStatus.SKIPPED}
    ]
    if active:
        max_ha = max((lig.descriptors.heavy_atoms for lig in active), default=0)
        max_rg = max((lig.descriptors.radius_of_gyration for lig in active), default=0.0)
        for pocket in pockets:
            score_pocket_for_ligand(pocket, heavy_atoms=max_ha, radius_of_gyration=max_rg, aspect_ratio=aspect_ratio)
        pockets.sort(
            key=lambda p: (
                p.agreement_count,
                p.ligand_fit_score if p.ligand_fit_score is not None else 0.0,
                p.druggability_score if p.druggability_score is not None else 0.0,
                p.volume,
            ),
            reverse=True,
        )
    else:
        for pocket in pockets:
            dx, dy, dz = pocket.dimensions
            pocket.recommended_box_size = (
                round(max(18.0, min(dx + 6.0, 42.0)), 2),
                round(max(18.0, min(dy + 6.0, 42.0)), 2),
                round(max(18.0, min(dz + 6.0, 42.0)), 2),
            )
        pockets.sort(
            key=lambda p: (
                p.agreement_count,
                p.druggability_score if p.druggability_score is not None else 0.0,
                p.volume,
            ),
            reverse=True,
        )

    for idx, pocket in enumerate(pockets, start=1):
        pocket.rank = idx
    return pockets


def _residue_jaccard(res_a: Iterable[str], res_b: Iterable[str]) -> float:
    sa = set(res_a)
    sb = set(res_b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def _centroid_dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def merge_consensus_pockets(
    kv_pockets: list[PocketInfo],
    fp_pockets: list[PocketInfo],
    *,
    distance_cutoff: float = 6.0,
    jaccard_cutoff: float = 0.25,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Merge pyKVFinder and fpocket cavities (ONLY these two detectors) taking the best of both.

    Matched 2/2 pockets retain pyKVFinder geometry (volume, area, depth, hydropathy,
    center/dimensions) plus fpocket's druggability_score and the union of lining residues.
    """
    candidates: list[tuple[float, float, int, int]] = []
    for i, kv in enumerate(kv_pockets):
        for j, fp in enumerate(fp_pockets):
            dist = _centroid_dist(kv.center, fp.center)
            jac = _residue_jaccard(kv.residues, fp.residues)
            if dist <= distance_cutoff or jac >= jaccard_cutoff:
                candidates.append((jac, -dist, i, j))
    candidates.sort(reverse=True)

    used_kv: set[int] = set()
    used_fp: set[int] = set()
    merged: list[PocketInfo] = []

    for _jac, _neg_d, i, j in candidates:
        if i in used_kv or j in used_fp:
            continue
        used_kv.add(i)
        used_fp.add(j)
        kv = kv_pockets[i]
        fp = fp_pockets[j]
        union_res: list[str] = []
        seen: set[str] = set()
        for r in (*kv.residues, *fp.residues):
            if r not in seen:
                seen.add(r)
                union_res.append(r)
        merged.append(
            PocketInfo(
                pocket_id=f"{kv.pocket_id}+{fp.pocket_id}",
                rank=0,
                backend="consensus (pyKVFinder+fpocket)",
                center=kv.center,
                dimensions=kv.dimensions,
                volume=kv.volume,
                area=kv.area,
                avg_depth=kv.avg_depth,
                max_depth=kv.max_depth,
                hydropathy=kv.hydropathy,
                druggability_score=fp.druggability_score,
                residues=union_res,
                agreement_count=2,
                agreement_total=2,
                source_backends=["pyKVFinder", "fpocket"],
            )
        )

    for i, kv in enumerate(kv_pockets):
        if i in used_kv:
            continue
        merged.append(
            PocketInfo(
                pocket_id=kv.pocket_id,
                rank=0,
                backend="pyKVFinder",
                center=kv.center,
                dimensions=kv.dimensions,
                volume=kv.volume,
                area=kv.area,
                avg_depth=kv.avg_depth,
                max_depth=kv.max_depth,
                hydropathy=kv.hydropathy,
                druggability_score=kv.druggability_score,
                residues=list(kv.residues),
                agreement_count=1,
                agreement_total=2,
                source_backends=["pyKVFinder"],
            )
        )

    for j, fp in enumerate(fp_pockets):
        if j in used_fp:
            continue
        merged.append(
            PocketInfo(
                pocket_id=fp.pocket_id,
                rank=0,
                backend="fpocket",
                center=fp.center,
                dimensions=fp.dimensions,
                volume=fp.volume,
                area=fp.area,
                avg_depth=fp.avg_depth,
                max_depth=fp.max_depth,
                hydropathy=fp.hydropathy,
                druggability_score=fp.druggability_score,
                residues=list(fp.residues),
                agreement_count=1,
                agreement_total=2,
                source_backends=["fpocket"],
            )
        )

    merged.sort(
        key=lambda p: (
            p.agreement_count,
            p.druggability_score if p.druggability_score is not None else 0.0,
            p.volume,
        ),
        reverse=True,
    )
    for r, pk in enumerate(merged, start=1):
        pk.rank = r
    return merged[:max_pockets]


def detect_pockets_consensus(
    pdb_path: Path | str,
    *,
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Run consensus pocket detection using ONLY pyKVFinder and fpocket (never P2Rank)."""
    reg = tools or ToolRegistry()
    kv_pockets: list[PocketInfo] | None = None
    fp_pockets: list[PocketInfo] | None = None

    if has_pykvfinder():
        try:
            kv_pockets = detect_pockets_pykvfinder(pdb_path, max_pockets=max_pockets)
        except Exception:  # noqa: BLE001
            kv_pockets = None

    if reg.find_executable("fpocket") is not None:
        try:
            fp_pockets = detect_pockets_fpocket(pdb_path, tools=reg, cancel_event=cancel_event, max_pockets=max_pockets)
        except Exception:  # noqa: BLE001
            fp_pockets = None

    if kv_pockets and fp_pockets:
        return merge_consensus_pockets(kv_pockets, fp_pockets, max_pockets=max_pockets)
    if kv_pockets:
        for pk in kv_pockets:
            pk.agreement_count = 1
            pk.agreement_total = 1
            pk.source_backends = ["pyKVFinder"]
        return kv_pockets
    if fp_pockets:
        for pk in fp_pockets:
            pk.agreement_count = 1
            pk.agreement_total = 1
            pk.source_backends = ["fpocket"]
        return fp_pockets
    return detect_pockets_builtin(pdb_path, max_pockets=max_pockets)


def detect_and_rank_pockets(
    pdb_path: Path | str,
    ligands: Iterable[LigandItem] | None = None,
    backend: str = "auto",
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Detect binding pockets using the requested backend and rank them for the ligand(s)."""
    chosen = backend.strip().lower()
    if chosen == "auto":
        reg = tools or ToolRegistry()
        kv_avail = has_pykvfinder()
        fp_avail = reg.find_executable("fpocket") is not None
        pockets: list[PocketInfo] | None = None
        if kv_avail and fp_avail:
            try:
                pockets = detect_pockets_consensus(pdb_path, tools=reg, cancel_event=cancel_event, max_pockets=max_pockets)
            except Exception:  # noqa: BLE001
                pockets = None
        if not pockets and kv_avail:
            try:
                pockets = detect_pockets_pykvfinder(pdb_path, max_pockets=max_pockets)
            except Exception:  # noqa: BLE001
                pockets = None
        if not pockets and fp_avail:
            try:
                pockets = detect_pockets_fpocket(pdb_path, tools=reg, cancel_event=cancel_event, max_pockets=max_pockets)
            except Exception:  # noqa: BLE001
                pockets = None
        if not pockets:
            pockets = detect_pockets_builtin(pdb_path, max_pockets=max_pockets)
    elif chosen == "consensus":
        pockets = detect_pockets_consensus(pdb_path, tools=tools, cancel_event=cancel_event, max_pockets=max_pockets)
    elif chosen == "pykvfinder":
        pockets = detect_pockets_pykvfinder(pdb_path, max_pockets=max_pockets)
    elif chosen == "fpocket":
        pockets = detect_pockets_fpocket(pdb_path, tools=tools, cancel_event=cancel_event, max_pockets=max_pockets)
    elif chosen == "p2rank":
        pockets = detect_pockets_p2rank(pdb_path, tools=tools, cancel_event=cancel_event, max_pockets=max_pockets)
    elif chosen == "builtin":
        pockets = detect_pockets_builtin(pdb_path, max_pockets=max_pockets)
    else:
        raise ValueError(f"Unknown pocket detection backend: {backend!r}")

    return rank_pockets_for_ligands(pockets, ligands=ligands)
