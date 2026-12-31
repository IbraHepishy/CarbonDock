"""5-Layer Pose Audit & Redock Validation Gate for trustworthy docking QA."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from pathlib import Path
from typing import Any

from carbondock.analysis.plip_models import PLIPReport
from carbondock.chemistry.pose_reconstruct import compute_inchikey
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import DockingBox, LigandItem, PoseResult, Project

AUDIT_DISCLAIMER = (
    "Computational pose audit — pose validity and docking agreement are not experimental binding affinity."
)


@dataclass
class PoseAuditResult:
    """Five separate pose-validation dimensions plus a disciplined summary label."""

    status: str  # "Evidence Consistent" | "Review Required" | "QC Failed"
    chemical_identity: dict[str, Any] = field(default_factory=dict)
    structural_compatibility: dict[str, Any] = field(default_factory=dict)
    physical_plausibility: dict[str, Any] = field(default_factory=dict)
    conformational_strain: dict[str, Any] = field(default_factory=dict)
    binding_mode_evidence: dict[str, Any] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    disclaimer: str = AUDIT_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def format_audit_tooltip(audit: dict[str, Any] | PoseAuditResult | None) -> str:
    """Render a concise multi-line tooltip summarizing all 5 audit layers."""
    if audit is None:
        return "Pose audit not run yet."
    d = audit.to_dict() if isinstance(audit, PoseAuditResult) else audit
    if not d:
        return "Pose audit not run yet."
    ci = d.get("chemical_identity") or {}
    sc = d.get("structural_compatibility") or {}
    pp = d.get("physical_plausibility") or {}
    cs = d.get("conformational_strain") or {}
    bm = d.get("binding_mode_evidence") or {}

    lines = [f"Audit Status: {d.get('status', 'Unknown')}"]
    lines.append(
        f"1. Chemical Identity: bond orders={'OK' if ci.get('bond_order_preserved') else 'dropped'}, "
        f"InChIKey={ci.get('inchikey_match')}"
    )
    lines.append(
        f"2. Structural Fit: in_box={sc.get('in_box')}, clashes={sc.get('clash_count', 0)} "
        f"(severe={sc.get('severe_clash_count', 0)}), min_dist={sc.get('min_receptor_dist')} Å"
    )
    lines.append(
        f"3. Physical (PoseBusters): {pp.get('status', 'skipped')}"
        + (f" ({', '.join(pp.get('failed_checks', []))})" if pp.get("failed_checks") else "")
    )
    strain_val = cs.get("strain_kcal")
    lines.append(
        f"4. Strain (MMFF94s): {f'{strain_val:.2f} kcal/mol' if isinstance(strain_val, (int, float)) else 'n/a'}"
        + (" [elevated]" if cs.get("elevated") else "")
    )
    lines.append(
        f"5. Binding Mode: redock_gate={bm.get('redock_gate', 'n/a')}, "
        f"ref_rmsd={bm.get('ref_rmsd')}, contact_recovery={bm.get('contact_recovery_pct')}%"
    )
    reasons = d.get("reasons") or []
    if reasons:
        lines.append("Notes: " + "; ".join(str(r) for r in reasons[:4]))
    lines.append(str(d.get("disclaimer") or AUDIT_DISCLAIMER))
    return "\n".join(lines)


def _plip_contact_set(report: PLIPReport) -> set[tuple[str, str, int]]:
    contacts: set[tuple[str, str, int]] = set()
    inters = report.all_interactions() if hasattr(report, "all_interactions") else (getattr(report, "interactions", []) or [])
    for inter in inters:
        kind = str(getattr(inter, "kind", "")).strip().lower()
        chain = str(getattr(inter, "res_chain", "")).strip().upper()
        try:
            res_nr = int(getattr(inter, "res_nr", 0))
        except (TypeError, ValueError):
            res_nr = 0
        if kind and res_nr:
            contacts.add((kind, chain, res_nr))
    return contacts


def compute_contact_recovery(ref_report: PLIPReport, pose_report: PLIPReport) -> float | None:
    """Return % of reference PLIP interactions recovered by pose_report (0–100)."""
    ref_set = _plip_contact_set(ref_report)
    if not ref_set:
        return None
    pose_set = _plip_contact_set(pose_report)
    return round(100.0 * len(ref_set & pose_set) / float(len(ref_set)), 1)


def _load_pose_rdkit_mol(pose_path: Path):
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        return None
    rd_logger: Any = RDLogger
    rd_logger.DisableLog("rdApp.warning")
    rd_logger.DisableLog("rdApp.error")
    try:
        ext = pose_path.suffix.lower()
        if ext in {".sdf", ".sd", ".mol"}:
            return Chem.MolFromMolFile(str(pose_path), removeHs=False)
        if ext == ".pdb":
            return Chem.MolFromPDBFile(str(pose_path), removeHs=False)
    except Exception:  # noqa: BLE001
        return None
    finally:
        rd_logger.EnableLog("rdApp.warning")
        rd_logger.EnableLog("rdApp.error")
    return None


def _compute_mmff_strain(pose_path: Path) -> dict[str, Any]:
    """Estimate bound-vs-relaxed internal strain energy using RDKit MMFF94s."""
    mol = _load_pose_rdkit_mol(pose_path)
    if mol is None or mol.GetNumConformers() == 0:
        return {
            "strain_kcal": None,
            "basis": "MMFF94s",
            "elevated": False,
            "note": "Pose structure unavailable for MMFF94s strain estimate.",
        }
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem

        allchem: Any = AllChem
        work = Chem.AddHs(Chem.Mol(mol), addCoords=True)
        if not allchem.MMFFHasAllMoleculeParams(work):
            return {
                "strain_kcal": None,
                "basis": "MMFF94s",
                "elevated": False,
                "note": "MMFF94s parameters unavailable for this chemotype.",
            }
        props = allchem.MMFFGetMoleculeProperties(work, mmffVariant="MMFF94s")
        if props is None:
            return {
                "strain_kcal": None,
                "basis": "MMFF94s",
                "elevated": False,
                "note": "MMFF94s properties unavailable for this chemotype.",
            }
        # Solvent-screened distance-dependent dielectric (ε = 4r) avoids gas-phase
        # salt-bridge collapse on charged ligands during unconstrained relaxation.
        props.SetMMFFDielectricModel(2)
        props.SetMMFFDielectricConstant(4.0)
        bound_mol = Chem.Mol(work)
        ff_bound = allchem.MMFFGetMoleculeForceField(bound_mol, props)
        if ff_bound is None:
            return {
                "strain_kcal": None,
                "basis": "MMFF94s",
                "elevated": False,
                "note": "Could not build MMFF94s force field.",
            }
        # Tether heavy atoms so added hydrogens and tiny bond/angle force-field
        # mismatches relax without shifting the docked binding conformation.
        for atom in bound_mol.GetAtoms():
            if atom.GetAtomicNum() > 1:
                ff_bound.MMFFAddPositionConstraint(atom.GetIdx(), 0.05, 100.0)
        ff_bound.Minimize(maxIts=200)
        ff_bound_eval = allchem.MMFFGetMoleculeForceField(bound_mol, props)
        if ff_bound_eval is None:
            return {
                "strain_kcal": None,
                "basis": "MMFF94s",
                "elevated": False,
                "note": "Could not evaluate MMFF94s energy for tethered pose.",
            }
        e_bound = float(ff_bound_eval.CalcEnergy())
        relaxed = Chem.Mol(bound_mol)
        ff_rel = allchem.MMFFGetMoleculeForceField(relaxed, props)
        if ff_rel is None:
            return {
                "strain_kcal": None,
                "basis": "MMFF94s",
                "elevated": False,
                "note": "Could not build MMFF94s force field for relaxed conformer.",
            }
        ff_rel.Minimize(maxIts=500)
        e_relaxed = float(ff_rel.CalcEnergy())
        strain = max(0.0, e_bound - e_relaxed)
        return {
            "strain_kcal": round(strain, 2),
            "basis": "MMFF94s",
            "elevated": strain > 10.0,
            "note": "Heavy-atom-tethered MMFF94s (ε=4r) local relaxation (0.05 Å tolerance) minus relaxed energy.",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "strain_kcal": None,
            "basis": "MMFF94s",
            "elevated": False,
            "note": f"Strain estimate unavailable ({exc}).",
        }


def _run_posebusters(pose_sdf: Path | None, receptor_pdb: Path | None) -> dict[str, Any]:
    """Run optional PoseBusters physical plausibility checks if installed."""
    if pose_sdf is None or not pose_sdf.is_file():
        return {"status": "skipped", "failed_checks": [], "note": "No SDF pose available for PoseBusters."}
    try:
        from posebusters import PoseBusters  # type: ignore[import-not-found]
    except ImportError:
        return {"status": "skipped", "failed_checks": [], "note": "PoseBusters not installed (optional plugin)."}

    try:
        config_name = "dock" if (receptor_pdb is not None and receptor_pdb.is_file()) else "mol"
        pb = PoseBusters(config=config_name)
        df = pb.bust(
            mol_pred=str(pose_sdf),
            mol_cond=str(receptor_pdb) if config_name == "dock" else None,
        )
        if df is None or len(df) == 0:
            return {"status": "skipped", "failed_checks": [], "note": "PoseBusters returned no rows."}
        row = df.iloc[0]
        bool_types: tuple[type[Any], ...] = (bool,)
        try:
            import numpy as np

            bool_types = (bool, np.bool_)
        except ImportError:
            pass
        failed = [
            str(col)
            for col, val in row.items()
            if isinstance(val, bool_types) and not bool(val)
        ]
        return {
            "status": "fail" if failed else "pass",
            "failed_checks": failed,
            "note": "Passed all PoseBusters checks." if not failed else f"Failed: {', '.join(failed[:6])}",
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "skipped", "failed_checks": [], "note": f"PoseBusters skipped ({exc})."}


def _extract_heavy_coords(path: Path) -> list[tuple[float, float, float]]:
    """Extract heavy-atom 3D coordinates from SDF/MOL (via RDKit) or PDB/PDBQT/mmCIF."""
    ext = path.suffix.lower()
    if ext in {".sdf", ".sd", ".mol"}:
        mol = _load_pose_rdkit_mol(path)
        if mol is not None and mol.GetNumConformers() > 0:
            conf = mol.GetConformer()
            coords: list[tuple[float, float, float]] = []
            for atom in mol.GetAtoms():
                if atom.GetAtomicNum() <= 1:
                    continue
                pos = conf.GetAtomPosition(atom.GetIdx())
                coords.append((float(pos.x), float(pos.y), float(pos.z)))
            return coords
    return [(a.x, a.y, a.z) for a in StructureInfo(path).atoms if not a.is_hydrogen]


def _check_structural_compatibility(
    pose_path: Path,
    receptor_pdb: Path | None,
    box: DockingBox | None,
) -> dict[str, Any]:
    """Check search-box containment and receptor heavy-atom steric clashes."""
    pose_coords = _extract_heavy_coords(pose_path)
    if not pose_coords:
        return {
            "in_box": None,
            "clash_count": 0,
            "severe_clash_count": 0,
            "min_receptor_dist": None,
            "passed": False,
        }

    in_box: bool | None = None
    if box is not None and box.center is not None and box.size is not None:
        cx = sum(c[0] for c in pose_coords) / len(pose_coords)
        cy = sum(c[1] for c in pose_coords) / len(pose_coords)
        cz = sum(c[2] for c in pose_coords) / len(pose_coords)
        bx, by, bz = box.center
        sx, sy, sz = box.size
        margin = 2.0
        in_box = (
            abs(cx - bx) <= (sx / 2.0 + margin)
            and abs(cy - by) <= (sy / 2.0 + margin)
            and abs(cz - bz) <= (sz / 2.0 + margin)
        )

    clash_count = 0
    severe_clash_count = 0
    min_dist: float | None = None
    if receptor_pdb is not None and receptor_pdb.is_file():
        rec_atoms = [a for a in StructureInfo(receptor_pdb).atoms if not a.is_hydrogen]
        if rec_atoms:
            xs = [c[0] for c in pose_coords]
            ys = [c[1] for c in pose_coords]
            zs = [c[2] for c in pose_coords]
            pad = 4.5
            x0, x1 = min(xs) - pad, max(xs) + pad
            y0, y1 = min(ys) - pad, max(ys) + pad
            z0, z1 = min(zs) - pad, max(zs) + pad
            nearby = [
                ra
                for ra in rec_atoms
                if x0 <= ra.x <= x1 and y0 <= ra.y <= y1 and z0 <= ra.z <= z1
            ]
            best_d2 = float("inf")
            for px, py, pz in pose_coords:
                for ra in nearby:
                    d2 = (px - ra.x) ** 2 + (py - ra.y) ** 2 + (pz - ra.z) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                    if d2 < 4.0:  # < 2.0 A
                        clash_count += 1
                    if d2 < 3.24:  # < 1.8 A
                        severe_clash_count += 1
            if best_d2 < float("inf"):
                min_dist = round(math.sqrt(best_d2), 3)

    passed = (in_box is not False) and (severe_clash_count < 5)
    return {
        "in_box": in_box,
        "clash_count": clash_count,
        "severe_clash_count": severe_clash_count,
        "min_receptor_dist": min_dist,
        "passed": passed,
    }


def audit_pose(
    pose: PoseResult,
    ligand: LigandItem,
    *,
    receptor_pdb: Path | str | None = None,
    box: DockingBox | None = None,
    ref_plip: PLIPReport | None = None,
    pose_plip: PLIPReport | None = None,
    cross_engine_rmsd: float | None = None,
    pose_rmsd_cutoff: float = 2.0,
) -> PoseAuditResult:
    """Run the 5-layer Pose Audit on a single PoseResult and attach summary status."""
    pose_sdf = Path(pose.sdf_path) if (pose.sdf_path and Path(pose.sdf_path).is_file()) else None
    pose_pdb = Path(pose.pdb_path) if (pose.pdb_path and Path(pose.pdb_path).is_file()) else None
    active_pose = pose_sdf or pose_pdb
    rec_path = Path(receptor_pdb) if receptor_pdb is not None else None

    reasons: list[str] = []

    # Layer 1: Chemical Identity
    expected_ik = ""
    if ligand.prepared_sdf is not None and Path(ligand.prepared_sdf).is_file():
        expected_ik = compute_inchikey(mol_path=ligand.prepared_sdf)
    if not expected_ik:
        expected_ik = ligand.inchikey or ""
    inchikey_match: bool | None = None
    if active_pose is not None and expected_ik:
        pose_ik = compute_inchikey(mol_path=active_pose)
        if pose_ik:
            inchikey_match = pose_ik.split("-")[0] == expected_ik.split("-")[0]
            if not inchikey_match:
                reasons.append("InChIKey connectivity mismatch between docked pose and prepared ligand")
    if not pose.bond_order_preserved:
        reasons.append("Pose bond orders were not reconstructed from prepared template")
    chem_id = {
        "bond_order_preserved": bool(pose.bond_order_preserved),
        "inchikey_match": inchikey_match,
        "passed": inchikey_match is not False,
    }

    # Layer 2: Structural Compatibility
    if active_pose is not None:
        struct_compat = _check_structural_compatibility(active_pose, rec_path, box)
    else:
        struct_compat = {
            "in_box": None,
            "clash_count": 0,
            "severe_clash_count": 0,
            "min_receptor_dist": None,
            "passed": True,
        }
    if struct_compat.get("in_box") is False:
        reasons.append("Pose centroid lies outside the docking search box")
    if struct_compat.get("severe_clash_count", 0) >= 5:
        reasons.append(f"Severe receptor steric clashes ({struct_compat['severe_clash_count']} pairs < 1.8 Å)")
    elif struct_compat.get("clash_count", 0) >= 1:
        reasons.append(f"Close receptor contacts ({struct_compat['clash_count']} pairs < 2.0 Å)")

    # Layer 3: Physical Plausibility (optional PoseBusters)
    phys = _run_posebusters(pose_sdf, rec_path)
    if phys["status"] == "fail":
        reasons.append(f"PoseBusters failed: {', '.join(phys.get('failed_checks', [])[:4])}")

    # Layer 4: Conformational Strain (MMFF94s baseline)
    strain = _compute_mmff_strain(active_pose) if active_pose is not None else {
        "strain_kcal": None,
        "basis": "MMFF94s",
        "elevated": False,
        "note": "No pose file available.",
    }
    if strain.get("elevated"):
        reasons.append(f"Elevated MMFF94s conformational strain ({strain['strain_kcal']:.1f} kcal/mol)")

    # Layer 5: Binding-Mode Evidence & Redock Gate
    if pose.ref_rmsd is not None:
        redock_gate = "pass" if pose.ref_rmsd <= pose_rmsd_cutoff else "warn"
        if redock_gate == "warn":
            reasons.append(f"Redock RMSD {pose.ref_rmsd:.2f} Å exceeds {pose_rmsd_cutoff:.1f} Å gate")
    else:
        redock_gate = "not_applicable"
    recovery_pct = compute_contact_recovery(ref_plip, pose_plip) if (ref_plip and pose_plip) else None
    pose_agree = (
        bool(cross_engine_rmsd <= pose_rmsd_cutoff)
        if cross_engine_rmsd is not None
        else None
    )
    binding_mode = {
        "ref_rmsd": round(pose.ref_rmsd, 4) if pose.ref_rmsd is not None else None,
        "redock_gate": redock_gate,
        "contact_recovery_pct": recovery_pct,
        "cross_engine_rmsd": round(cross_engine_rmsd, 4) if cross_engine_rmsd is not None else None,
        "pose_agreement": pose_agree,
    }

    # Disciplined headline status
    if (
        phys["status"] == "fail"
        or struct_compat.get("severe_clash_count", 0) >= 5
        or struct_compat.get("in_box") is False
        or inchikey_match is False
    ):
        status = "QC Failed"
    elif (
        struct_compat.get("clash_count", 0) >= 1
        or strain.get("elevated")
        or redock_gate == "warn"
        or not pose.bond_order_preserved
    ):
        status = "Review Required"
    else:
        status = "Evidence Consistent"

    result = PoseAuditResult(
        status=status,
        chemical_identity=chem_id,
        structural_compatibility=struct_compat,
        physical_plausibility=phys,
        conformational_strain=strain,
        binding_mode_evidence=binding_mode,
        reasons=reasons,
    )
    pose.audit = result.to_dict()
    return result


def audit_project_poses(
    project: Project,
    plip_reports: list[PLIPReport] | None = None,
    *,
    ref_plip: PLIPReport | None = None,
    pose_rmsd_cutoff: float = 2.0,
) -> dict[str, PoseAuditResult]:
    """Run 5-layer Pose Audit on every ligand's top pose (and attach dicts on PoseResult.audit)."""
    rec_pdb: Path | None = None
    if project.target is not None:
        if project.target.prepared_pdb and Path(project.target.prepared_pdb).is_file():
            rec_pdb = Path(project.target.prepared_pdb)
        elif Path(project.target.source_path).is_file():
            rec_pdb = Path(project.target.source_path)

    rep_map: dict[tuple[str, int], PLIPReport] = {}
    for rep in plip_reports or []:
        rep_map[(rep.ligand_id, int(rep.pose_id))] = rep

    results: dict[str, PoseAuditResult] = {}
    for lig in project.ligands:
        best = lig.best_target_pose
        if best is None:
            continue
        x_rmsd = None
        if lig.consensus_metrics:
            raw_x = lig.consensus_metrics.get("pose_agreement_rmsd")
            if isinstance(raw_x, (int, float)):
                x_rmsd = float(raw_x)
        pose_rep = rep_map.get((lig.id, int(best.pose_id)))
        res = audit_pose(
            best,
            lig,
            receptor_pdb=rec_pdb,
            box=project.target_box,
            ref_plip=ref_plip,
            pose_plip=pose_rep,
            cross_engine_rmsd=x_rmsd,
            pose_rmsd_cutoff=pose_rmsd_cutoff,
        )
        results[lig.id] = res
    return results
