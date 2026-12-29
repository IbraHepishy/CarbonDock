"""Pure-local empirical & rule-based ADMET estimation fallback using RDKit.

Used automatically when the optional isolated ``admet-ai`` deep-learning plugin
is not installed. All values are explicitly tagged ``basis="rdkit_empirical"``
so they are never confused with ML predictions or experimental measurements.
"""

from __future__ import annotations

import math
from typing import Any

RDKIT_ADMET_DISCLAIMER = (
    "Empirical physicochemical & rule-based ADMET estimate (RDKit: ESOL, BOILED-Egg, "
    "Abbott, Pfizer 3/75, PAINS/Brenk/Mutagen SMARTS) — not an ML model; requires "
    "experimental confirmation."
)

# Curated Kazius / Benigni-Bossa inspired structural alerts for mutagenicity heuristics
_MUTAGEN_SMARTS: tuple[tuple[str, str], ...] = (
    ("nitroaromatic", "[$(c[N+](=O)[O-]),$(c[N](=O)=O)]"),
    ("aromatic_amine", "c[NH2]"),
    ("epoxide_aziridine", "C1[O,N]C1"),
    ("alkyl_halide", "[CX4;H1,H2][Cl,Br,I]"),
    ("michael_acceptor", "[CX3]=[CX3][CX3]=[OX1]"),
    ("hydrazine", "[NX3][NX3]"),
    ("azide", "[NX1]~[NX2]~[NX2-]"),
    ("nitrosamine", "[NX3][NX2]=[OX1]"),
    ("aldehyde", "[CX3H1](=O)[#6]"),
    ("sulfonyl_ester", "[SX4](=O)(=O)[OX2][CX4]"),
)

_BASIC_AMINE_SMARTS = "[NX3;H2,H1,H0;!$(NC=O);!$(Nc);!$(N[SX4]=O);!$(N[NX2])]"
_HERG_PHARMACOPHORE_CACHE: dict[str, Any] = {}


def _compiled_smarts(key: str, pattern: str, chem_mod: Any) -> Any:
    if key not in _HERG_PHARMACOPHORE_CACHE:
        _HERG_PHARMACOPHORE_CACHE[key] = chem_mod.MolFromSmarts(pattern)
    return _HERG_PHARMACOPHORE_CACHE[key]


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _boiled_egg_bbb_prob(wlogp: float, tpsa: float) -> float:
    """Smooth normalized distance to Daina & Zoete (2016) BOILED-Egg yolk (BBB) ellipse."""
    # Center approx (wlogp=2.3, tpsa=40), radii (wlogp_r=2.5, tpsa_r=40)
    dx = (wlogp - 2.3) / 2.5
    dy = (tpsa - 40.0) / 40.0
    d2 = dx * dx + dy * dy
    if tpsa > 79.0 or wlogp < -0.5 or wlogp > 6.0:
        return round(_clamp(0.45 * math.exp(-0.6 * max(0.0, d2 - 1.0)), 0.02, 0.45), 4)
    if d2 <= 1.0:
        return round(_clamp(0.90 - 0.25 * d2, 0.65, 0.92), 4)
    return round(_clamp(0.60 * math.exp(-0.7 * (d2 - 1.0)), 0.08, 0.60), 4)


def _boiled_egg_hia_prob(wlogp: float, tpsa: float) -> float:
    """Smooth normalized score for Daina & Zoete (2016) BOILED-Egg white (HIA) ellipse."""
    # Center approx (wlogp=2.0, tpsa=65), radii (wlogp_r=4.2, tpsa_r=70)
    dx = (wlogp - 2.0) / 4.2
    dy = (tpsa - 65.0) / 70.0
    d2 = dx * dx + dy * dy
    if tpsa > 142.0:
        return round(_clamp(0.35 * math.exp(-0.04 * (tpsa - 142.0)), 0.05, 0.35), 4)
    if d2 <= 1.0:
        return round(_clamp(0.96 - 0.16 * d2, 0.78, 0.96), 4)
    return round(_clamp(0.76 * math.exp(-0.65 * (d2 - 1.0)), 0.08, 0.76), 4)


def predict_admet_rdkit(
    smiles: str,
    *,
    reference_smiles: list[str] | None = None,
) -> dict[str, Any]:
    """Compute empirical physicochemical & rule-based ADMET estimates locally with RDKit."""
    from carbondock.analysis.admet_service import ADMET_ENDPOINTS, assess_admet_applicability

    smi = str(smiles or "").strip()
    if not smi:
        raise ValueError("Cannot compute RDKit empirical ADMET for empty SMILES.")

    import rdkit
    from rdkit import Chem
    from rdkit.Chem import (
        Crippen as _Crippen,
        Descriptors as _Descriptors,
        FilterCatalog as _FilterCatalog,
        Lipinski as _Lipinski,
        rdMolDescriptors as _rdMolDescriptors,
    )

    desc: Any = _Descriptors
    lip: Any = _Lipinski
    rd_desc: Any = _rdMolDescriptors
    crippen: Any = _Crippen

    mol = Chem.MolFromSmiles(smi)
    if mol is None:
        raise ValueError(f"RDKit could not parse SMILES for empirical ADMET: {smi}")

    mw = float(desc.MolWt(mol))
    clogp = float(crippen.MolLogP(mol))
    tpsa = float(desc.TPSA(mol))
    rot_bonds = int(lip.NumRotatableBonds(mol))
    hbd = int(lip.NumHDonors(mol))
    hba = int(lip.NumHAcceptors(mol))
    arom_atoms = sum(1 for a in mol.GetAtoms() if a.GetIsAromatic())
    heavy_atoms = max(1, int(mol.GetNumHeavyAtoms()))
    arom_prop = arom_atoms / float(heavy_atoms)
    arom_rings = int(rd_desc.CalcNumAromaticRings(mol))
    formal_charge = int(Chem.GetFormalCharge(mol))

    # 1. ESOL aqueous solubility (Delaney 2004, J. Chem. Inf. Comput. Sci. 44, 1000-1005)
    esol_logs = 0.16 - 0.63 * clogp - 0.0062 * mw + 0.066 * rot_bonds - 0.74 * arom_prop
    esol_logs = round(_clamp(esol_logs, -12.0, 2.0), 4)

    # 2. BOILED-Egg passive HIA & BBB (Daina & Zoete 2016)
    hia_prob = _boiled_egg_hia_prob(clogp, tpsa)
    bbb_prob = _boiled_egg_bbb_prob(clogp, tpsa)

    # 3. Abbott Oral Bioavailability Score (Martin 2005)
    lipinski_viol = int(mw > 500.0) + int(clogp > 5.0) + int(hbd > 5) + int(hba > 10)
    if formal_charge < 0:
        if tpsa <= 75.0:
            abbott_f = 0.85
        elif tpsa <= 150.0:
            abbott_f = 0.56
        else:
            abbott_f = 0.11
    else:
        abbott_f = 0.55 if lipinski_viol <= 1 else 0.17

    # 4. Empirical Caco-2 permeability (log cm/s) & plasma protein binding (%)
    caco2_log = round(_clamp(-4.35 - 0.014 * tpsa - 0.08 * hbd - 0.001 * max(0.0, mw - 300.0), -7.5, -4.0), 4)
    ppbr_pct = round(_clamp(42.0 + 13.5 * clogp + 0.03 * mw - 0.15 * tpsa, 5.0, 99.5), 2)

    # 5. PAINS & Brenk structural alert catalogs
    pains_params = _FilterCatalog.FilterCatalogParams()
    pains_params.AddCatalog(_FilterCatalog.FilterCatalogParams.FilterCatalogs.PAINS)
    pains_cat = _FilterCatalog.FilterCatalog(pains_params)
    pains_hits = [e.GetDescription() for e in pains_cat.GetMatches(mol)]

    brenk_params = _FilterCatalog.FilterCatalogParams()
    brenk_params.AddCatalog(_FilterCatalog.FilterCatalogParams.FilterCatalogs.BRENK)
    brenk_cat = _FilterCatalog.FilterCatalog(brenk_params)
    brenk_hits = [e.GetDescription() for e in brenk_cat.GetMatches(mol)]

    # 6. Mutagenicity structural alert heuristic (Kazius / Benigni-Bossa SMARTS)
    mutagen_hits: list[str] = []
    for alert_name, smarts in _MUTAGEN_SMARTS:
        pat = _compiled_smarts(f"mut:{alert_name}", smarts, Chem)
        if pat is not None and mol.HasSubstructMatch(pat):
            mutagen_hits.append(alert_name)
    ames_prob = 0.10 + 0.25 * min(3, len(mutagen_hits)) + (0.08 if brenk_hits else 0.0)
    ames_prob = round(_clamp(ames_prob, 0.05, 0.92), 4)

    # 7. hERG pharmacophore liability heuristic (basic amine + lipophilicity + aromatics + MW)
    basic_pat = _compiled_smarts("basic_amine", _BASIC_AMINE_SMARTS, Chem)
    has_basic_amine = bool(basic_pat is not None and mol.HasSubstructMatch(basic_pat))
    herg_score = 0.12
    if has_basic_amine:
        herg_score += 0.28
    if clogp >= 3.5:
        herg_score += 0.22
    elif clogp >= 2.5:
        herg_score += 0.10
    if arom_rings >= 2:
        herg_score += 0.16
    if mw >= 400.0:
        herg_score += 0.10
    if formal_charge < 0:
        herg_score -= 0.18
    herg_prob = round(_clamp(herg_score, 0.05, 0.90), 4)

    # 8. Pfizer 3/75 & GSK 4/400 toxicity rules -> DILI / ClinTox heuristics
    pfizer_3_75_fail = (clogp > 3.0) and (tpsa < 75.0)
    gsk_4_400_fail = (clogp > 4.0) and (mw > 400.0)
    dili_score = 0.14
    if pfizer_3_75_fail:
        dili_score += 0.28
    if gsk_4_400_fail:
        dili_score += 0.20
    if brenk_hits:
        dili_score += 0.16
    if pains_hits:
        dili_score += 0.12
    dili_prob = round(_clamp(dili_score, 0.08, 0.88), 4)

    clintox_score = 0.08 + (0.24 if pains_hits else 0.0) + (0.18 if pfizer_3_75_fail else 0.0) + (0.15 if len(mutagen_hits) >= 1 else 0.0)
    clintox_prob = round(_clamp(clintox_score, 0.05, 0.85), 4)

    # 9. CYP3A4 / CYP2D6 empirical liability heuristics
    cyp3a4_prob = round(
        _clamp(0.14 + (0.28 if clogp >= 3.5 else 0.10 if clogp >= 2.5 else 0.0) + (0.22 if mw >= 420.0 else 0.0) + (0.14 if arom_rings >= 3 else 0.0), 0.08, 0.88),
        4,
    )
    cyp2d6_prob = round(
        _clamp(0.10 + (0.36 if has_basic_amine else 0.0) + (0.20 if arom_rings >= 2 else 0.0) + (0.12 if clogp >= 3.0 else 0.0), 0.06, 0.86),
        4,
    )

    preds: dict[str, float] = {
        "Solubility_AqSolDB": esol_logs,
        "Caco2_Wang": caco2_log,
        "HIA_Hou": hia_prob,
        "Bioavailability_Ma": round(abbott_f, 4),
        "BBB_Martins": bbb_prob,
        "PPBR_AZ": ppbr_pct,
        "CYP2D6_Veith": cyp2d6_prob,
        "CYP3A4_Veith": cyp3a4_prob,
        "hERG": herg_prob,
        "AMES": ames_prob,
        "DILI": dili_prob,
        "ClinTox": clintox_prob,
    }

    high_risk_flags: list[str] = []
    caution_flags: list[str] = []
    for spec in ADMET_ENDPOINTS:
        if spec.key not in preds:
            continue
        val = preds[spec.key]
        if spec.high_risk is not None and val >= spec.high_risk:
            high_risk_flags.append(f"{spec.key} high risk ({val:.2f})")
        elif spec.caution_high is not None and val >= spec.caution_high:
            caution_flags.append(f"{spec.key} elevated ({val:.2f})")
        if spec.low_warn is not None and val <= spec.low_warn:
            caution_flags.append(f"{spec.key} low ({val:.2f})")

    if pfizer_3_75_fail:
        caution_flags.append("Pfizer 3/75 rule (cLogP > 3, TPSA < 75)")
    if gsk_4_400_fail:
        caution_flags.append("GSK 4/400 rule (cLogP > 4, MW > 400)")
    if mutagen_hits:
        caution_flags.append(f"Mutagen alert(s): {', '.join(mutagen_hits[:3])}")
    if pains_hits:
        caution_flags.append(f"PAINS alert(s): {len(pains_hits)}")

    applicability = assess_admet_applicability(smi, reference_smiles=reference_smiles)
    domain_status = str(applicability.get("domain_status", "in_domain"))
    status = "review" if (high_risk_flags or domain_status == "out_of_domain") else "consistent"

    return {
        "smiles": smi,
        "basis": "rdkit_empirical",
        "backend": "rdkit_empirical",
        "plugin_version": f"RDKit {getattr(rdkit, '__version__', '')}".strip(),
        "status": status,
        "predictions": preds,
        "high_risk_flags": high_risk_flags,
        "caution_flags": caution_flags,
        "empirical_rules": {
            "esol_logs": esol_logs,
            "boiled_egg_hia": hia_prob >= 0.65,
            "boiled_egg_bbb": bbb_prob >= 0.60,
            "abbott_bioavailability": abbott_f,
            "pfizer_3_75": "fail" if pfizer_3_75_fail else "pass",
            "gsk_4_400": "fail" if gsk_4_400_fail else "pass",
            "has_basic_amine": has_basic_amine,
            "mutagen_alerts": mutagen_hits,
            "pains_count": len(pains_hits),
            "brenk_count": len(brenk_hits),
        },
        "applicability": applicability,
        "disclaimer": RDKIT_ADMET_DISCLAIMER,
    }
