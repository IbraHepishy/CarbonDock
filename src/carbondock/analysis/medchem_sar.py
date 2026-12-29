"""Headless MedChem SAR engine: experimental assay import, R-groups, activity cliffs, and Pareto MPO."""

from __future__ import annotations

import csv
import math
from pathlib import Path
import re
from typing import Any

from carbondock.core.models import LigandDescriptors, LigandItem, Project

_QUALIFIER_RE = re.compile(r"^\s*(<=|>=|<|>|=)?\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*$")

_UNIT_OFFSETS: dict[str, float] = {
    "pm": 12.0,
    "nm": 9.0,
    "um": 6.0,
    "µm": 6.0,
    "μm": 6.0,
    "mm": 3.0,
    "m": 0.0,
}

_DIRECT_P_UNITS = frozenset({"p", "log", "-logm", "logm", "pic50", "pki", "pkd", "pec50", "pactivity"})

_TYPED_ACTIVITY_COLS: tuple[tuple[str, str, str], ...] = (
    ("pic50", "pIC50", "pIC50"),
    ("pki", "pKi", "pKi"),
    ("pkd", "pKd", "pKd"),
    ("pec50", "pEC50", "pEC50"),
    ("pactivity", "pActivity", "pActivity"),
    ("ic50_nm", "IC50", "nM"),
    ("ki_nm", "Ki", "nM"),
    ("kd_nm", "Kd", "nM"),
    ("ec50_nm", "EC50", "nM"),
    ("ic50_um", "IC50", "uM"),
    ("ki_um", "Ki", "uM"),
    ("kd_um", "Kd", "uM"),
    ("ec50_um", "EC50", "uM"),
    ("ic50", "IC50", "nM"),
    ("ki", "Ki", "nM"),
    ("kd", "Kd", "nM"),
    ("ec50", "EC50", "nM"),
)


def _canonical_smiles(smiles: str) -> str:
    smi = str(smiles or "").strip()
    if not smi:
        return ""
    try:
        from rdkit import Chem

        mol = Chem.MolFromSmiles(smi)
        return Chem.MolToSmiles(mol, canonical=True) if mol is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def _parse_activity_token(raw_value: Any, explicit_relation: str = "") -> tuple[str, float | None]:
    rel = str(explicit_relation or "").strip()
    if isinstance(raw_value, (int, float)):
        return rel or "=", float(raw_value)
    text = str(raw_value or "").strip()
    if not text:
        return rel or "=", None
    m = _QUALIFIER_RE.match(text)
    if not m:
        return rel or "=", None
    token_rel = m.group(1) or ""
    try:
        num = float(m.group(2))
    except ValueError:
        return rel or "=", None
    return (token_rel or rel or "="), num


def convert_activity_to_pactivity(value: float, unit: str, assay_type: str = "") -> float | None:
    """Convert a molar bioactivity value or p-scale measurement to pActivity (-log10 M)."""
    try:
        val = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(val) or math.isinf(val):
        return None

    u_norm = str(unit or "").strip().lower()
    a_norm = str(assay_type or "").strip().lower()
    if a_norm.startswith("p") and a_norm in {"pic50", "pki", "pkd", "pec50", "pactivity"}:
        return round(val, 4)
    if u_norm in _DIRECT_P_UNITS:
        return round(val, 4)
    offset = _UNIT_OFFSETS.get(u_norm)
    if offset is None or val <= 0.0:
        return None
    return round(offset - math.log10(val), 4)


def compute_experimental_efficiency(
    p_activity: float,
    descriptors: LigandDescriptors,
) -> dict[str, float | None]:
    """Compute experimental LE, LLE, BEI, and SEI strictly from experimental pActivity."""
    p = float(p_activity)
    ha = int(descriptors.heavy_atoms or 0)
    logp = descriptors.logp
    mw = descriptors.mw
    tpsa = descriptors.tpsa

    e_le = (1.37 * p / ha) if ha > 0 else None
    e_lle = (p - float(logp)) if logp is not None else None
    e_bei = (p / (float(mw) / 1000.0)) if (mw is not None and mw > 0) else None
    e_sei = (p / (float(tpsa) / 100.0)) if (tpsa is not None and tpsa > 0) else None

    return {
        "e_le": round(e_le, 3) if e_le is not None else None,
        "e_lle": round(e_lle, 3) if e_lle is not None else None,
        "e_bei": round(e_bei, 2) if e_bei is not None else None,
        "e_sei": round(e_sei, 2) if e_sei is not None else None,
    }


def _build_ligand_lookup(ligands: list[LigandItem]) -> tuple[
    dict[str, LigandItem],
    dict[str, LigandItem],
    dict[str, LigandItem],
    dict[str, LigandItem],
    dict[str, LigandItem],
]:
    by_id: dict[str, LigandItem] = {}
    by_name: dict[str, LigandItem] = {}
    by_ik_full: dict[str, LigandItem] = {}
    by_ik_block: dict[str, LigandItem] = {}
    by_smiles: dict[str, LigandItem] = {}

    for lig in ligands:
        if lig.id:
            by_id[lig.id.strip().lower()] = lig
        if lig.name:
            by_name[lig.name.strip().lower()] = lig
        if lig.inchikey:
            ik = lig.inchikey.strip().upper()
            by_ik_full[ik] = lig
            by_ik_block[ik.split("-", 1)[0]] = lig
        for raw_smi in (lig.standardized_smiles, lig.smiles, lig.original_smiles):
            if raw_smi:
                canon = _canonical_smiles(raw_smi)
                if canon and canon not in by_smiles:
                    by_smiles[canon] = lig
    return by_id, by_name, by_ik_full, by_ik_block, by_smiles


def _match_ligand(
    row: dict[str, str],
    lookups: tuple[
        dict[str, LigandItem],
        dict[str, LigandItem],
        dict[str, LigandItem],
        dict[str, LigandItem],
        dict[str, LigandItem],
    ],
) -> LigandItem | None:
    by_id, by_name, by_ik_full, by_ik_block, by_smiles = lookups
    for col in ("ligand_id", "id", "compound_id"):
        tok = row.get(col, "").strip().lower()
        if tok and tok in by_id:
            return by_id[tok]
    for col in ("name", "ligand_name", "compound_name"):
        tok = row.get(col, "").strip().lower()
        if tok and tok in by_name:
            return by_name[tok]
    ik_tok = row.get("inchikey", "").strip().upper()
    if ik_tok:
        if ik_tok in by_ik_full:
            return by_ik_full[ik_tok]
        blk = ik_tok.split("-", 1)[0]
        if blk in by_ik_block:
            return by_ik_block[blk]
    smi_tok = row.get("smiles", "").strip()
    if smi_tok:
        canon = _canonical_smiles(smi_tok)
        if canon and canon in by_smiles:
            return by_smiles[canon]
    return None


def import_experimental_assays(project: Project, table_path: Path | str) -> dict[str, Any]:
    """Import experimental IC50/Ki/Kd/EC50/pActivity records from CSV or TSV into project ligands."""
    path = Path(table_path)
    if not path.is_file():
        raise FileNotFoundError(f"Assay table not found: {path}")

    raw_text = path.read_text(encoding="utf-8-sig")
    if not raw_text.strip():
        return {"matched": 0, "unmatched": 0, "skipped": 0, "assay_types": []}

    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    if path.suffix.lower() not in {".tsv", ".csv"}:
        try:
            dialect = csv.Sniffer().sniff(raw_text[:2048], delimiters=",\t;")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","

    reader = csv.DictReader(raw_text.splitlines(), delimiter=delimiter)
    lookups = _build_ligand_lookup(project.ligands)
    matched = 0
    unmatched = 0
    skipped = 0
    assay_types: set[str] = set()

    for raw_row in reader:
        row = {str(k).strip().lower(): str(v).strip() for k, v in raw_row.items() if k is not None}
        if not any(row.values()):
            continue
        lig = _match_ligand(row, lookups)
        if lig is None:
            unmatched += 1
            continue

        explicit_rel = row.get("relation", "")
        assay_type = ""
        unit = ""
        raw_val: str = ""

        if "value" in row and row["value"]:
            assay_type = row.get("assay_type") or row.get("type") or "Activity"
            unit = row.get("unit") or ("pActivity" if assay_type.lower().startswith("p") else "nM")
            raw_val = row["value"]
        else:
            for col_name, a_type, a_unit in _TYPED_ACTIVITY_COLS:
                if row.get(col_name):
                    assay_type = a_type
                    unit = row.get("unit") or a_unit
                    raw_val = row[col_name]
                    break

        rel, num = _parse_activity_token(raw_val, explicit_rel)
        if num is None:
            skipped += 1
            continue

        p_act = convert_activity_to_pactivity(num, unit, assay_type)
        if p_act is None:
            skipped += 1
            continue

        censored = rel in {"<", "<=", ">", ">="}
        eff = compute_experimental_efficiency(p_act, lig.descriptors)
        lig.experimental_assay = {
            "assay_type": assay_type,
            "value": num,
            "unit": unit,
            "relation": rel,
            "p_activity": p_act,
            "censored": censored,
            "assay_id": row.get("assay_id", ""),
            "source": row.get("source") or path.name,
            "basis": "experimental",
            **eff,
        }
        assay_types.add(assay_type)
        matched += 1

    return {
        "matched": matched,
        "unmatched": unmatched,
        "skipped": skipped,
        "assay_types": sorted(assay_types),
    }


def set_ligand_experimental_assay(
    lig: LigandItem,
    *,
    assay_type: str,
    value: float | str | None,
    unit: str = "",
    relation: str = "=",
    source: str = "Manual Entry",
    assay_id: str = "",
) -> dict[str, Any] | None:
    """Create, update, or clear a strictly typed experimental bioactivity record on a ligand."""
    if value is None or str(value).strip() == "":
        lig.experimental_assay = {}
        return None

    rel, num = _parse_activity_token(value, relation)
    if num is None:
        raise ValueError(f"Invalid experimental value: {value!r}")

    eff_type = str(assay_type or "IC50").strip() or "IC50"
    eff_unit = str(unit or ("pActivity" if eff_type.lower().startswith("p") else "nM")).strip()
    p_act = convert_activity_to_pactivity(num, eff_unit, eff_type)
    if p_act is None:
        raise ValueError(
            f"Could not convert {value!r} {eff_unit!r} ({eff_type}) to pActivity. "
            "Use positive molar units (pM, nM, uM, mM, M) or a p-scale value."
        )

    eff = compute_experimental_efficiency(p_act, lig.descriptors)
    record: dict[str, Any] = {
        "assay_type": eff_type,
        "value": num,
        "unit": eff_unit,
        "relation": rel,
        "p_activity": p_act,
        "censored": rel in {"<", "<=", ">", ">="},
        "assay_id": str(assay_id or "").strip(),
        "source": str(source or "Manual Entry").strip(),
        "basis": "experimental",
        **eff,
    }
    lig.experimental_assay = record
    return record


def export_experimental_assays_csv(project: Project, output_path: Path | str) -> Path:
    """Export all recorded experimental bioactivity rows and derived eLE/eLLE/eBEI/eSEI to CSV."""
    fieldnames = [
        "ligand_id",
        "ligand_name",
        "inchikey",
        "smiles",
        "assay_type",
        "relation",
        "value",
        "unit",
        "p_activity",
        "censored",
        "e_le",
        "e_lle",
        "e_bei",
        "e_sei",
        "assay_id",
        "source",
        "basis",
    ]
    rows: list[dict[str, Any]] = []
    for lig in project.ligands:
        assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
        if assay.get("p_activity") is None:
            continue
        rows.append(
            {
                "ligand_id": lig.id,
                "ligand_name": lig.name,
                "inchikey": str(lig.inchikey or ""),
                "smiles": _ligand_smiles(lig),
                "assay_type": str(assay.get("assay_type") or ""),
                "relation": str(assay.get("relation") or "="),
                "value": assay.get("value"),
                "unit": str(assay.get("unit") or ""),
                "p_activity": assay.get("p_activity"),
                "censored": "Yes" if assay.get("censored") else "No",
                "e_le": assay.get("e_le"),
                "e_lle": assay.get("e_lle"),
                "e_bei": assay.get("e_bei"),
                "e_sei": assay.get("e_sei"),
                "assay_id": str(assay.get("assay_id") or ""),
                "source": str(assay.get("source") or ""),
                "basis": "experimental",
            }
        )
    if not rows:
        raise ValueError("No experimental bioactivity records available to export.")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return out


def _ligand_smiles(lig: LigandItem) -> str:
    return str(lig.standardized_smiles or lig.smiles or lig.original_smiles or "").strip()


def _best_strain(lig: LigandItem) -> float | None:
    best = lig.best_target_pose
    if best is None or not isinstance(best.audit, dict):
        return None
    cs = best.audit.get("conformational_strain")
    if isinstance(cs, dict) and isinstance(cs.get("strain_kcal"), (int, float)):
        return float(cs["strain_kcal"])
    return None


def compute_rgroup_decomposition(
    ligands: list[LigandItem],
    *,
    core_smarts: str | None = None,
) -> dict[str, Any]:
    """Perform RDKit MCS / Murcko-based R-group decomposition across a ligand series."""
    from rdkit import Chem
    from rdkit.Chem import rdFMCS as _rdFMCS, rdRGroupDecomposition as _rdRGD
    from rdkit.Chem.Scaffolds import MurckoScaffold as _Murcko

    fmcs: Any = _rdFMCS
    rgd: Any = _rdRGD
    murcko: Any = _Murcko

    valid: list[tuple[LigandItem, Any]] = []
    unmatched_ids: list[str] = []
    for lig in ligands:
        smi = _ligand_smiles(lig)
        mol = Chem.MolFromSmiles(smi) if smi else None
        if mol is not None:
            valid.append((lig, mol))
        else:
            unmatched_ids.append(lig.id)

    if len(valid) < 2 and not core_smarts:
        return {
            "core_smarts": "",
            "core_smiles": "",
            "rgroup_labels": [],
            "matched_count": 0,
            "unmatched_ids": [lig.id for lig in ligands],
            "rows": [],
            "note": "Need at least 2 valid SMILES ligands (or an explicit core SMARTS).",
        }

    core_mol: Any = None
    used_smarts = str(core_smarts or "").strip()
    if used_smarts:
        core_mol = Chem.MolFromSmarts(used_smarts)
        if core_mol is None:
            core_mol = Chem.MolFromSmiles(used_smarts)
        if core_mol is None:
            return {
                "core_smarts": used_smarts,
                "core_smiles": "",
                "rgroup_labels": [],
                "matched_count": 0,
                "unmatched_ids": [lig.id for lig in ligands],
                "rows": [],
                "note": f"Invalid core SMARTS/SMILES: {used_smarts}",
            }
    else:
        mols = [m for _, m in valid]
        mcs_res = fmcs.FindMCS(
            mols,
            ringMatchesRingOnly=True,
            completeRingsOnly=True,
            timeout=2,
        )
        if mcs_res and mcs_res.smartsString and int(mcs_res.numAtoms or 0) >= 6:
            core_mol = Chem.MolFromSmarts(mcs_res.smartsString)
            used_smarts = mcs_res.smartsString
        if core_mol is None:
            counts: dict[str, int] = {}
            for _, m in valid:
                scaf = murcko.GetScaffoldForMol(m)
                scaf_smi = Chem.MolToSmiles(scaf) if scaf is not None and scaf.GetNumAtoms() >= 3 else ""
                if scaf_smi:
                    counts[scaf_smi] = counts.get(scaf_smi, 0) + 1
            if counts:
                best_scaf = max(counts.items(), key=lambda kv: (kv[1], len(kv[0])))[0]
                core_mol = Chem.MolFromSmiles(best_scaf)
                used_smarts = best_scaf

    if core_mol is None:
        return {
            "core_smarts": "",
            "core_smiles": "",
            "rgroup_labels": [],
            "matched_count": 0,
            "unmatched_ids": [lig.id for lig in ligands],
            "rows": [],
            "note": "No common core scaffold found across the series.",
        }

    core_smiles = Chem.MolToSmiles(core_mol) if core_mol is not None else ""
    params = rgd.RGroupDecompositionParameters()
    params.onlyMatchAtRGroups = False
    decomp = rgd.RGroupDecomposition([core_mol], params)

    matched_ligs: list[LigandItem] = []
    for lig, mol in valid:
        try:
            idx = decomp.Add(mol)
        except Exception:  # noqa: BLE001
            idx = -1
        if idx >= 0:
            matched_ligs.append(lig)
        else:
            unmatched_ids.append(lig.id)

    if not matched_ligs:
        return {
            "core_smarts": used_smarts,
            "core_smiles": core_smiles,
            "rgroup_labels": [],
            "matched_count": 0,
            "unmatched_ids": unmatched_ids,
            "rows": [],
            "note": "No ligands matched the selected core scaffold.",
        }

    decomp.Process()
    rg_rows = decomp.GetRGroupsAsRows(asSmiles=True)
    r_labels = sorted(
        {k for r in rg_rows for k in r if k.startswith("R")},
        key=lambda s: int(s[1:]) if s[1:].isdigit() else 999,
    )

    out_rows: list[dict[str, Any]] = []
    for lig, rg in zip(matched_ligs, rg_rows):
        best = lig.best_target_pose
        assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
        entry: dict[str, Any] = {
            "ligand_id": lig.id,
            "ligand_name": lig.name,
            "Core": str(rg.get("Core") or core_smiles),
            "affinity_kcal": best.affinity_kcal if best is not None else None,
            "p_activity": assay.get("p_activity"),
            "assay_type": assay.get("assay_type", ""),
            "e_le": assay.get("e_le"),
            "e_lle": assay.get("e_lle"),
        }
        for lbl in r_labels:
            entry[lbl] = str(rg.get(lbl) or "")
        out_rows.append(entry)

    return {
        "core_smarts": used_smarts,
        "core_smiles": core_smiles,
        "rgroup_labels": r_labels,
        "matched_count": len(out_rows),
        "unmatched_ids": unmatched_ids,
        "rows": out_rows,
        "note": "",
    }


def compute_activity_cliffs(
    ligands: list[LigandItem],
    *,
    min_tanimoto: float = 0.55,
    cliff_tanimoto: float = 0.65,
    cliff_delta: float | None = None,
    exact_only: bool = True,
) -> dict[str, Any]:
    """Identify Activity Cliffs & MMP candidates using experimental pActivity (or docking fallback)."""
    from rdkit import Chem, DataStructs
    from carbondock.chemistry.filters import morgan_fingerprint

    exp_count = 0
    for lig in ligands:
        assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
        if assay.get("p_activity") is not None and (not exact_only or not assay.get("censored")):
            exp_count += 1

    use_exp = exp_count >= 2
    basis = "experimental" if use_exp else "computational"
    metric_label = "ΔpActivity" if use_exp else "|ΔAffinity| (kcal/mol)"
    eff_cliff_delta = float(cliff_delta) if cliff_delta is not None else (1.0 if use_exp else 1.5)

    entries: list[tuple[LigandItem, Any, float, int]] = []
    for lig in ligands:
        smi = _ligand_smiles(lig)
        mol = Chem.MolFromSmiles(smi) if smi else None
        if mol is None:
            continue
        if use_exp:
            assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
            pval = assay.get("p_activity")
            if pval is None or (exact_only and assay.get("censored")):
                continue
            metric = float(pval)
        else:
            best = lig.best_target_pose
            if best is None:
                continue
            metric = float(best.affinity_kcal)
        fp = morgan_fingerprint(mol)
        ha = int(lig.descriptors.heavy_atoms or mol.GetNumHeavyAtoms())
        entries.append((lig, fp, metric, ha))

    pairs: list[dict[str, Any]] = []
    for i in range(len(entries)):
        lig_a, fp_a, val_a, ha_a = entries[i]
        for j in range(i + 1, len(entries)):
            lig_b, fp_b, val_b, ha_b = entries[j]
            tc = float(DataStructs.TanimotoSimilarity(fp_a, fp_b))
            if tc < min_tanimoto:
                continue
            delta = abs(val_a - val_b)
            sali = delta / max(0.01, 1.0 - tc)
            is_cliff = tc >= cliff_tanimoto and delta >= eff_cliff_delta
            is_mmp = tc >= 0.70 and abs(ha_a - ha_b) <= 6
            pairs.append(
                {
                    "ligand_a_id": lig_a.id,
                    "ligand_a_name": lig_a.name,
                    "ligand_b_id": lig_b.id,
                    "ligand_b_name": lig_b.name,
                    "tanimoto": round(tc, 3),
                    "delta_metric": round(delta, 3),
                    "sali": round(sali, 2),
                    "is_cliff": is_cliff,
                    "is_mmp_candidate": is_mmp,
                    "metric_basis": basis,
                    "metric_label": metric_label,
                }
            )

    pairs.sort(key=lambda r: (not r["is_cliff"], -r["sali"], -r["tanimoto"]))
    return {
        "metric_basis": basis,
        "metric_label": metric_label,
        "cliff_threshold": eff_cliff_delta,
        "cliff_tanimoto": cliff_tanimoto,
        "pairs": pairs,
    }


def _dominates(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return all(x >= y for x, y in zip(a, b)) and any(x > y for x, y in zip(a, b))


def compute_pareto_mpo(
    ligands: list[LigandItem],
    *,
    include_qed: bool = True,
    include_geometry: bool = True,
    include_herg: bool = True,
    force_basis: str = "auto",
) -> list[dict[str, Any]]:
    """Compute non-dominated Pareto-front MPO ranking across potency, QED, geometry, and optional ADMET."""
    fb = str(force_basis or "auto").strip().lower()
    if fb == "experimental":
        potency_basis = "experimental"
    elif fb == "computational":
        potency_basis = "computational"
    else:
        exp_exact = sum(
            1
            for lig in ligands
            if isinstance(lig.experimental_assay, dict)
            and lig.experimental_assay.get("p_activity") is not None
            and not lig.experimental_assay.get("censored")
        )
        potency_basis = "experimental" if exp_exact >= 2 else "computational"

    has_herg = include_herg and any(
        isinstance(lig.admet_profile, dict)
        and isinstance(lig.admet_profile.get("predictions"), dict)
        and "hERG" in lig.admet_profile["predictions"]
        for lig in ligands
    )

    items: list[tuple[dict[str, Any], tuple[float, ...]]] = []
    for lig in ligands:
        best = lig.best_target_pose
        assay = lig.experimental_assay if isinstance(lig.experimental_assay, dict) else {}
        if potency_basis == "experimental":
            pot_val = assay.get("p_activity")
            if pot_val is None or assay.get("censored"):
                continue
            pot_obj = float(pot_val)
            pot_display = pot_obj
        else:
            if best is None:
                continue
            pot_obj = -float(best.affinity_kcal)
            pot_display = float(best.affinity_kcal)

        qed = float(lig.descriptors.qed) if lig.descriptors.qed is not None else 0.0
        strain = _best_strain(lig)
        if strain is not None:
            geom_obj = -strain
        else:
            lip = int(lig.descriptors.lipinski_violations or 0)
            geom_obj = -float(lip)

        vec: list[float] = [pot_obj]
        if include_qed:
            vec.append(qed)
        if include_geometry:
            vec.append(geom_obj)
        herg_val: float | None = None
        if has_herg:
            prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
            raw_preds = prof.get("predictions")
            preds: dict[str, Any] = raw_preds if isinstance(raw_preds, dict) else {}
            raw_h = preds.get("hERG")
            herg_val = float(raw_h) if isinstance(raw_h, (int, float)) else 0.5
            vec.append(-herg_val)

        items.append(
            (
                {
                    "ligand_id": lig.id,
                    "ligand_name": lig.name,
                    "potency_basis": potency_basis,
                    "potency_value": round(pot_display, 3),
                    "qed": round(qed, 3) if lig.descriptors.qed is not None else None,
                    "strain_kcal": round(strain, 2) if strain is not None else None,
                    "herg": round(herg_val, 3) if herg_val is not None else None,
                    "_sort_pot": pot_obj,
                },
                tuple(vec),
            )
        )

    remaining = list(range(len(items)))
    front_idx = 1
    ranked: list[dict[str, Any]] = []
    while remaining:
        front: list[int] = []
        for idx in remaining:
            _, vec_i = items[idx]
            if not any(_dominates(items[other][1], vec_i) for other in remaining if other != idx):
                front.append(idx)
        for idx in front:
            row = dict(items[idx][0])
            row["pareto_front"] = front_idx
            row["pareto_optimal"] = front_idx == 1
            ranked.append(row)
        front_set = set(front)
        remaining = [idx for idx in remaining if idx not in front_set]
        front_idx += 1

    ranked.sort(key=lambda r: (r["pareto_front"], -r["_sort_pot"]))
    for r in ranked:
        r.pop("_sort_pot", None)
    return ranked
