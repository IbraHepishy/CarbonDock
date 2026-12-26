"""Headless protein sequence and binding-pocket residue extraction (zero Qt imports)."""

from __future__ import annotations

import math
import re
from typing import Any

from carbondock.chemistry.structure import StructureInfo, _min_dist_to_site

AA_3TO1: dict[str, str] = {
    "ALA": "A",
    "ARG": "R",
    "ASN": "N",
    "ASP": "D",
    "CYS": "C",
    "CYX": "C",
    "CSS": "C",
    "GLN": "Q",
    "GLU": "E",
    "GLY": "G",
    "HIS": "H",
    "HID": "H",
    "HIE": "H",
    "HIP": "H",
    "HSP": "H",
    "ILE": "I",
    "LEU": "L",
    "LYS": "K",
    "MET": "M",
    "MSE": "M",
    "PHE": "F",
    "PRO": "P",
    "PYL": "O",
    "SEC": "U",
    "SER": "S",
    "THR": "T",
    "TRP": "W",
    "TYR": "Y",
    "VAL": "V",
}

RESIDUE_ROLES: dict[str, str] = {
    "ALA": "hydrophobic",
    "VAL": "hydrophobic",
    "LEU": "hydrophobic",
    "ILE": "hydrophobic",
    "MET": "hydrophobic",
    "MSE": "hydrophobic",
    "PRO": "special",
    "GLY": "special",
    "PHE": "aromatic",
    "TYR": "aromatic",
    "TRP": "aromatic",
    "SER": "polar",
    "THR": "polar",
    "ASN": "polar",
    "GLN": "polar",
    "CYS": "polar",
    "CYX": "polar",
    "CSS": "polar",
    "SEC": "polar",
    "LYS": "charged_pos",
    "ARG": "charged_pos",
    "HIS": "charged_pos",
    "HID": "charged_pos",
    "HIE": "charged_pos",
    "HIP": "charged_pos",
    "HSP": "charged_pos",
    "PYL": "charged_pos",
    "ASP": "charged_neg",
    "GLU": "charged_neg",
}

_INT_PREFIX_RE = re.compile(r"(-?\d+)")


def _parse_resi(res_seq: str, fallback: int) -> int:
    m = _INT_PREFIX_RE.search(str(res_seq or ""))
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return fallback


def residue_role(res_name: str) -> str:
    """Classify a 3-letter residue code into a medicinal-chemistry role bucket."""
    return RESIDUE_ROLES.get(str(res_name or "").strip().upper(), "polar")


def extract_chain_sequences(
    info: StructureInfo,
    *,
    selected_chains: list[str] | None = None,
    site_coords: list[tuple[float, float, float]] | None = None,
    pocket_cutoff: float = 5.5,
) -> list[dict[str, Any]]:
    """Extract chain-grouped 1-letter protein sequences with numbering, gaps, and pocket flags."""
    chain_filter = set(selected_chains) if selected_chains else None
    per_chain: dict[str, list[tuple[int, str, str, list[Any]]]] = {}
    fallback_idx = 0

    for key in info.protein_residues:
        chain, res_name, res_seq = key
        if chain_filter is not None and chain not in chain_filter:
            continue
        atoms = info._residue_atoms.get(key, [])
        fallback_idx += 1
        resi = _parse_resi(res_seq, fallback_idx)
        per_chain.setdefault(chain, []).append((resi, res_seq, res_name.upper(), atoms))

    result: list[dict[str, Any]] = []
    for chain in sorted(per_chain.keys()):
        entries = sorted(per_chain[chain], key=lambda item: (item[0], item[1]))
        residues_out: list[dict[str, Any]] = []
        gaps: list[tuple[int, int]] = []
        pocket_count = 0
        prev_resi: int | None = None
        seen_keys: set[tuple[int, str]] = set()

        for resi, res_seq, resn, atoms in entries:
            uniq = (resi, res_seq)
            if uniq in seen_keys:
                continue
            seen_keys.add(uniq)

            gap_before = 0
            if prev_resi is not None and resi - prev_resi > 1:
                gap_before = resi - prev_resi - 1
                gaps.append((prev_resi + 1, resi - 1))

            in_pocket = False
            if site_coords and atoms:
                d = _min_dist_to_site(atoms, site_coords)
                if d is not None and d <= pocket_cutoff:
                    in_pocket = True
                    pocket_count += 1

            residues_out.append(
                {
                    "resi": resi,
                    "res_seq": res_seq,
                    "resn": resn,
                    "code": AA_3TO1.get(resn, "X"),
                    "in_pocket": in_pocket,
                    "gap_before": gap_before,
                    "role": residue_role(resn),
                }
            )
            prev_resi = resi

        if not residues_out:
            continue
        result.append(
            {
                "chain": chain,
                "start_resi": residues_out[0]["resi"],
                "end_resi": residues_out[-1]["resi"],
                "residue_count": len(residues_out),
                "pocket_count": pocket_count,
                "gaps": gaps,
                "residues": residues_out,
            }
        )
    return result


def extract_pocket_residues(
    info: StructureInfo,
    center: tuple[float, float, float],
    *,
    size: tuple[float, float, float] | None = None,
    cutoff: float = 6.0,
    selected_chains: list[str] | None = None,
    max_residues: int = 12,
    strict_box: bool = False,
) -> list[dict[str, Any]]:
    """Return nearest protein residues around a pocket center or strictly inside a docking box."""
    cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    half_x = half_y = half_z = None
    if size is not None:
        pad = 0.0 if strict_box else 2.0
        half_x = abs(float(size[0])) * 0.5 + pad
        half_y = abs(float(size[1])) * 0.5 + pad
        half_z = abs(float(size[2])) * 0.5 + pad

    chain_filter = set(selected_chains) if selected_chains else None
    candidates: list[dict[str, Any]] = []
    fallback_idx = 0

    for key in info.protein_residues:
        chain, res_name, res_seq = key
        if chain_filter is not None and chain not in chain_filter:
            continue
        atoms = info._residue_atoms.get(key, [])
        if not atoms:
            continue
        heavy = [a for a in atoms if not a.is_hydrogen] or atoms
        min_d = min(math.sqrt((a.x - cx) ** 2 + (a.y - cy) ** 2 + (a.z - cz) ** 2) for a in heavy)
        in_box = True
        if half_x is not None and half_y is not None and half_z is not None:
            in_box = any(
                abs(a.x - cx) <= half_x and abs(a.y - cy) <= half_y and abs(a.z - cz) <= half_z
                for a in heavy
            )
        if strict_box and size is not None:
            if not in_box:
                continue
        elif min_d > cutoff and not (size is not None and in_box and min_d <= max(cutoff, 10.0)):
            continue
        rx = sum(a.x for a in heavy) / len(heavy)
        ry = sum(a.y for a in heavy) / len(heavy)
        rz = sum(a.z for a in heavy) / len(heavy)
        fallback_idx += 1
        resn = res_name.upper()
        candidates.append(
            {
                "chain": chain,
                "resi": _parse_resi(res_seq, fallback_idx),
                "res_seq": res_seq,
                "resn": resn,
                "code": AA_3TO1.get(resn, "X"),
                "distance": round(min_d, 2),
                "role": residue_role(resn),
                "x": rx,
                "y": ry,
                "z": rz,
                "angle_rad": math.atan2(ry - cy, rx - cx),
            }
        )

    if strict_box and size is not None:
        candidates.sort(key=lambda item: (item["chain"], item["resi"]))
    else:
        candidates.sort(key=lambda item: (item["distance"], item["chain"], item["resi"]))
    return candidates[: max(1, int(max_residues))]
