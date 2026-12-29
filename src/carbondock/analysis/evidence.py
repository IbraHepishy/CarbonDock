"""Six-dimension Compound Evidence Profile synthesizing computational, structural, and experimental evidence."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.models import LigandItem, PoseResult, Project

EVIDENCE_DISCLAIMER = (
    "Computational evidence profile — docking scores, pose validity, and cross-engine agreement "
    "are not experimental binding affinities."
)


@dataclass
class EvidenceDimension:
    """One audited evidence dimension inside a CompoundEvidenceProfile."""

    key: str
    title: str
    category: str  # "Computational" | "Structural" | "Experimental"
    status: str  # "consistent" | "review" | "failed" | "not_available"
    summary: str
    details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CompoundEvidenceProfile:
    """Transparent 6-dimension profile replacing opaque single docking scores."""

    ligand_id: str
    ligand_name: str
    headline_status: str  # "Evidence Consistent" | "Review Required" | "QC Failed"
    dimensions: list[EvidenceDimension] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    disclaimer: str = EVIDENCE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        return {
            "ligand_id": self.ligand_id,
            "ligand_name": self.ligand_name,
            "headline_status": self.headline_status,
            "dimensions": [d.to_dict() for d in self.dimensions],
            "reasons": list(self.reasons),
            "disclaimer": self.disclaimer,
        }


def build_compound_evidence(
    ligand: LigandItem,
    *,
    pose: PoseResult | None = None,
    plip_report: PLIPReport | None = None,
    project: Project | None = None,
    prolif_reconciliation: dict[str, Any] | None = None,
) -> CompoundEvidenceProfile:
    """Build the disciplined 6-dimension CompoundEvidenceProfile for a ligand/pose."""
    active_pose = pose or ligand.best_target_pose
    audit = active_pose.audit if (active_pose is not None and isinstance(active_pose.audit, dict)) else {}
    ci = audit.get("chemical_identity") or {}
    sc = audit.get("structural_compatibility") or {}
    pp = audit.get("physical_plausibility") or {}
    cs = audit.get("conformational_strain") or {}
    bm = audit.get("binding_mode_evidence") or {}
    cm = ligand.consensus_metrics if isinstance(ligand.consensus_metrics, dict) else {}
    d = ligand.descriptors

    reasons: list[str] = []

    # 1. Structure & State Quality (Computational)
    d1_details: list[str] = []
    if ligand.protonation_backend:
        d1_details.append(f"Protonation: {ligand.protonation_backend}")
    if ligand.prep_backend:
        d1_details.append(f"PDBQT backend: {ligand.prep_backend}")
    if ligand.inchikey:
        d1_details.append(f"InChIKey: {ligand.inchikey[:14]}...")
    if d.unspecified_chiral_centers > 0:
        d1_details.append(f"{d.unspecified_chiral_centers} undefined chiral center(s)")

    ik_match = ci.get("inchikey_match")
    if ik_match is False:
        d1_status = "failed"
        d1_summary = "InChIKey connectivity mismatch between docked pose and prepared ligand."
        reasons.append(d1_summary)
    elif (active_pose is not None and not active_pose.bond_order_preserved) or d.unspecified_chiral_centers > 0:
        d1_status = "review"
        parts = []
        if active_pose is not None and not active_pose.bond_order_preserved:
            parts.append("bond orders not reconstructed")
        if d.unspecified_chiral_centers > 0:
            parts.append(f"{d.unspecified_chiral_centers} undefined stereocenter(s)")
        d1_summary = "Review needed: " + "; ".join(parts) + "."
        reasons.append(d1_summary)
    else:
        d1_status = "consistent"
        d1_summary = "Bond orders preserved and chemical identity verified."

    dim_structure = EvidenceDimension(
        key="structure_state",
        title="Structure & State Quality",
        category="Computational",
        status=d1_status,
        summary=d1_summary,
        details=d1_details,
    )

    # 2. Pose Geometry & Strain (Computational)
    d2_details: list[str] = []
    pb_status = str(pp.get("status", "skipped"))
    strain_val = cs.get("strain_kcal")
    if sc.get("min_receptor_dist") is not None:
        d2_details.append(f"Min receptor distance: {sc['min_receptor_dist']} Å")
    if sc.get("clash_count", 0) or sc.get("severe_clash_count", 0):
        d2_details.append(f"Contacts < 2.0 Å: {sc.get('clash_count', 0)} (severe < 1.8 Å: {sc.get('severe_clash_count', 0)})")
    if isinstance(strain_val, (int, float)):
        d2_details.append(f"MMFF94s strain: {strain_val:.2f} kcal/mol")
    d2_details.append(f"PoseBusters: {pb_status}")

    if pb_status == "fail" or sc.get("severe_clash_count", 0) >= 5 or sc.get("in_box") is False:
        d2_status = "failed"
        d2_summary = "Physical geometry or steric check failed."
        reasons.append(d2_summary)
    elif sc.get("clash_count", 0) >= 1 or cs.get("elevated"):
        d2_status = "review"
        d2_summary = "Minor receptor clashes or elevated MMFF94s strain detected."
        reasons.append(d2_summary)
    elif active_pose is None:
        d2_status = "not_available"
        d2_summary = "No docked pose available yet."
    else:
        d2_status = "consistent"
        d2_summary = "No severe clashes and acceptable force-field strain."

    dim_geometry = EvidenceDimension(
        key="pose_geometry",
        title="Pose Geometry & Strain",
        category="Computational",
        status=d2_status,
        summary=d2_summary,
        details=d2_details,
    )

    # 3. Docking Agreement (Computational)
    d3_details: list[str] = []
    agree_rmsd = cm.get("pose_agreement_rmsd")
    if agree_rmsd is None:
        agree_rmsd = bm.get("cross_engine_rmsd")
    is_multi = bool(project.is_consensus) if project is not None else (len(ligand.engine_poses) >= 2)
    if active_pose is not None:
        d3_details.append(f"Top score: {active_pose.affinity_kcal:.2f} kcal/mol ({active_pose.engine or 'single'})")
    if cm.get("rank") is not None:
        d3_details.append(f"Consensus rank: #{cm['rank']} (score {cm.get('score', '-')})")
    if isinstance(agree_rmsd, (int, float)):
        d3_details.append(f"Cross-engine RMSD: {agree_rmsd:.2f} Å")

    if not is_multi:
        d3_status = "not_available"
        d3_summary = "Single-engine run — add a 2nd engine for pose agreement."
    elif isinstance(agree_rmsd, (int, float)) and agree_rmsd <= 2.0:
        d3_status = "consistent"
        d3_summary = f"High Pose Agreement ({agree_rmsd:.2f} Å ≤ 2.0 Å across engines)."
    elif isinstance(agree_rmsd, (int, float)):
        d3_status = "review"
        d3_summary = f"Engines diverged ({agree_rmsd:.2f} Å > 2.0 Å cross-engine RMSD)."
        reasons.append(d3_summary)
    else:
        d3_status = "not_available"
        d3_summary = "Cross-engine pose RMSD not computed yet."

    dim_agreement = EvidenceDimension(
        key="docking_agreement",
        title="Docking Agreement",
        category="Computational",
        status=d3_status,
        summary=d3_summary,
        details=d3_details,
    )

    # 4. Interaction & Structural Fit (Structural)
    d4_details: list[str] = []
    redock_gate = str(bm.get("redock_gate", "not_applicable"))
    if bm.get("ref_rmsd") is not None:
        d4_details.append(f"Redock RMSD: {bm['ref_rmsd']:.2f} Å (gate: {redock_gate})")
    if bm.get("contact_recovery_pct") is not None:
        d4_details.append(f"Co-crystal contact recovery: {bm['contact_recovery_pct']:.1f}%")
    if plip_report is not None:
        counts = plip_report.total_counts()
        d4_details.append(
            f"PLIP contacts: {counts['total']} (H-bond {counts['hbonds']}, Hydrophobic {counts['hydrophobics']}, "
            f"π-Stack {counts['pistacks']}, Salt {counts['sbridges']}, Metal {counts['metal']})"
        )
    if prolif_reconciliation is None and active_pose is not None and active_pose.prolif_reconciliation:
        prolif_reconciliation = active_pose.prolif_reconciliation
    if prolif_reconciliation is not None:
        d4_details.append(f"PLIP/ProLIF agreement: {prolif_reconciliation.get('agreement_pct', 0.0):.1f}%")

    if redock_gate == "warn":
        d4_status = "review"
        d4_summary = f"Redock Gate warning ({bm.get('ref_rmsd')} Å > 2.0 Å)."
        reasons.append(d4_summary)
    elif redock_gate == "pass":
        d4_status = "consistent"
        d4_summary = "Redock Gate passed with structural contacts profiled." if plip_report else "Redock Gate passed (≤ 2.0 Å)."
    elif plip_report is not None and plip_report.total_counts()["total"] > 0:
        d4_status = "consistent"
        d4_summary = f"{plip_report.total_counts()['total']} protein–ligand interaction(s) detected."
    else:
        d4_status = "not_available"
        d4_summary = "Run PLIP or redock a co-crystal reference to evaluate contacts."

    dim_interaction = EvidenceDimension(
        key="interaction_fit",
        title="Interaction & Structural Fit",
        category="Structural",
        status=d4_status,
        summary=d4_summary,
        details=d4_details,
    )

    # 5. ADMET & Applicability (Computational)
    d5_details: list[str] = []
    if d.mw is not None:
        d5_details.append(f"MW: {d.mw:.1f} Da")
    if d.logp is not None:
        d5_details.append(f"cLogP: {d.logp:.2f}")
    if d.qed is not None:
        d5_details.append(f"QED: {d.qed:.2f}")
    if d.fsp3 is not None:
        d5_details.append(f"Fsp3: {d.fsp3:.2f}")
    if d.lipinski_violations is not None:
        d5_details.append(f"Lipinski violations: {d.lipinski_violations}")
    n_pains = len(d.pains_alerts)
    n_brenk = len(d.brenk_alerts)
    if n_pains or n_brenk:
        d5_details.append(f"Alerts: {n_pains} PAINS, {n_brenk} Brenk")

    admet = ligand.admet_profile if isinstance(ligand.admet_profile, dict) else {}
    raw_preds = admet.get("predictions")
    admet_preds: dict[str, Any] = raw_preds if isinstance(raw_preds, dict) else {}
    raw_app = admet.get("applicability")
    admet_app: dict[str, Any] = raw_app if isinstance(raw_app, dict) else {}
    admet_high = list(admet.get("high_risk_flags") or [])
    admet_caution = list(admet.get("caution_flags") or [])
    domain_status = str(admet_app.get("domain_status") or "")
    has_admet = bool(admet_preds)
    admet_basis = str(admet.get("basis") or "ml_prediction")
    is_rdkit_emp = admet_basis == "rdkit_empirical"
    basis_tag = "RDKit Empirical" if is_rdkit_emp else "ML"

    if has_admet:
        if domain_status:
            d5_details.append(f"Applicability domain: {domain_status}")
        for ep_key, ep_label in (
            ("hERG", "hERG"),
            ("AMES", "AMES"),
            ("DILI", "DILI"),
            ("Solubility_AqSolDB", "Solubility logS"),
            ("BBB_Martins", "BBB"),
            ("CYP3A4_Veith", "CYP3A4"),
        ):
            if ep_key in admet_preds:
                d5_details.append(f"{ep_label} ({basis_tag}): {float(admet_preds[ep_key]):.2f}")
        for flag in admet_high:
            d5_details.append(f"High risk ({basis_tag}): {flag}")
        for flag in admet_caution:
            d5_details.append(f"Caution ({basis_tag}): {flag}")

    if n_pains > 0:
        d5_status = "review"
        d5_summary = f"{n_pains} PAINS structural alert(s) flagged."
        reasons.append(d5_summary)
    elif has_admet and (admet_high or domain_status == "out_of_domain"):
        review_bits = []
        if admet_high:
            review_bits.append(f"{len(admet_high)} high-risk {basis_tag} flag(s)")
        if domain_status == "out_of_domain":
            review_bits.append("out-of-domain")
        d5_status = "review"
        d5_summary = f"{basis_tag} ADMET review: " + "; ".join(review_bits) + "."
        reasons.append(d5_summary)
    elif n_brenk > 0 or (d.lipinski_violations is not None and d.lipinski_violations > 1):
        d5_status = "review"
        d5_summary = "MedChem liabilities or Brenk alert(s) require review."
        reasons.append(d5_summary)
    elif has_admet:
        d5_status = "consistent"
        if is_rdkit_emp:
            d5_summary = "RDKit Empirical ADMET profile consistent (ESOL, BOILED-Egg, structural alerts)."
        else:
            d5_summary = "RDKit & ADMET-AI (ML) profile consistent within applicability domain."
    elif d.mw is not None or d.qed is not None:
        d5_status = "consistent"
        d5_summary = "Clean RDKit drug-likeness profile (optional ADMET-AI plugin available)."
    else:
        d5_status = "not_available"
        d5_summary = "Compute ligand descriptors during preparation."

    dim_admet = EvidenceDimension(
        key="admet_applicability",
        title="ADMET & Applicability",
        category="Computational",
        status=d5_status,
        summary=d5_summary,
        details=d5_details,
    )

    # 6. Experimental SAR Support (Experimental)
    assay = ligand.experimental_assay if isinstance(ligand.experimental_assay, dict) else {}
    p_act = assay.get("p_activity")
    if isinstance(p_act, (int, float)):
        a_type = str(assay.get("assay_type") or "Activity")
        rel = str(assay.get("relation") or "=")
        val = assay.get("value")
        unit = str(assay.get("unit") or "")
        censored = bool(assay.get("censored"))
        d6_details = [f"{a_type}: {rel}{val} {unit} (pActivity = {float(p_act):.2f}) [Experimental]"]
        for k, lbl in (("e_le", "eLE"), ("e_lle", "eLLE"), ("e_bei", "eBEI"), ("e_sei", "eSEI")):
            ev_val = assay.get(k)
            if isinstance(ev_val, (int, float)):
                d6_details.append(f"{lbl} (Experimental): {float(ev_val):.2f}")
        if assay.get("assay_id"):
            d6_details.append(f"Assay ID: {assay['assay_id']}")
        if assay.get("source"):
            d6_details.append(f"Source: {assay['source']}")
        if censored:
            d6_status = "review"
            d6_summary = f"Censored experimental value ({a_type} {rel}{val} {unit})."
            reasons.append(d6_summary)
        else:
            d6_status = "consistent"
            d6_summary = f"Linked {a_type} assay (pActivity = {float(p_act):.2f})."
        dim_sar = EvidenceDimension(
            key="experimental_sar",
            title="Experimental SAR Support",
            category="Experimental",
            status=d6_status,
            summary=d6_summary,
            details=d6_details,
        )
    else:
        dim_sar = EvidenceDimension(
            key="experimental_sar",
            title="Experimental SAR Support",
            category="Experimental",
            status="not_available",
            summary="No experimental assay linked yet.",
            details=["Import CSV/TSV bioactivity data in Step 8 (SAR & MedChem) or via carbondock-cli import-assays."],
        )

    dims = [dim_structure, dim_geometry, dim_agreement, dim_interaction, dim_admet, dim_sar]

    # Headline status (disciplined 3-state summary)
    if any(dim.status == "failed" for dim in dims):
        headline = "QC Failed"
    elif any(dim.status == "review" for dim in dims):
        headline = "Review Required"
    else:
        headline = "Evidence Consistent"

    # Preserve unique reason ordering
    dedup_reasons: list[str] = []
    for r in reasons:
        if r and r not in dedup_reasons:
            dedup_reasons.append(r)

    return CompoundEvidenceProfile(
        ligand_id=ligand.id,
        ligand_name=ligand.name,
        headline_status=headline,
        dimensions=dims,
        reasons=dedup_reasons,
    )
