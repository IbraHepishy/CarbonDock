"""Pre-preparation receptor structure health diagnostics and pocket proximity checks."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from carbondock.chemistry.structure import StructureInfo
    from carbondock.chemistry.structure_parsers import AtomRecord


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


def inspect_receptor_health(
    info: StructureInfo,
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

    for key in info.protein_residues:
        chain, res_name, res_seq = key
        if chain_filter is not None and chain not in chain_filter:
            continue
        atoms = info._residue_atoms.get(key, [])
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
                p_ca = next((a for a in info._residue_atoms.get(prev_key, []) if a.name.strip().upper() == "CA"), None)
                c_ca = next((a for a in info._residue_atoms.get(curr_key, []) if a.name.strip().upper() == "CA"), None)
                if p_ca is not None and c_ca is not None:
                    dist = math.sqrt((p_ca.x - c_ca.x) ** 2 + (p_ca.y - c_ca.y) ** 2 + (p_ca.z - c_ca.z) ** 2)
                    if dist > 4.5:
                        gap_detected = True
            if gap_detected:
                brk = f"{chain}:{p_name}{p_seq} -> {c_name}{c_seq}"
                chain_breaks.append(brk)
                if has_site:
                    pair_atoms = info._residue_atoms.get(prev_key, []) + info._residue_atoms.get(curr_key, [])
                    brk_dist = _min_dist_to_site(pair_atoms, site_pts)
                    _classify_issue(f"Chain break {brk}", brk_dist)

    water_count = sum(
        1 for ch, _rn, _rs in info.water_residues if chain_filter is None or ch in chain_filter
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
    if info.is_alphafold_model():
        avg_plddt = info.mean_plddt(selected_chains)
        if has_site and pocket_res_keys:
            pocket_mean_plddt = info.mean_plddt(selected_chains, residue_keys=pocket_res_keys)
        ca_vals: list[float] = []
        for key in info.protein_residues:
            if chain_filter is not None and key[0] not in chain_filter:
                continue
            ca = next((a for a in info._residue_atoms.get(key, []) if a.name.strip().upper() == "CA"), None)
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
