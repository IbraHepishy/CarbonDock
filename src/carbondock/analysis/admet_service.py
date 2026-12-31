"""Offline ADMET-AI isolated subprocess IPC service with RDKit applicability-domain checks."""

from __future__ import annotations

import copy
import csv
from dataclasses import dataclass
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

from carbondock.analysis.admet_rdkit import RDKIT_ADMET_DISCLAIMER, predict_admet_rdkit
from carbondock.core.cache import ADMETCache, compute_admet_cache_key
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import get_plugins_install_dir
from carbondock.core.models import Project
from carbondock.core.project_io import save_project

ADMET_DISCLAIMER = "Computational ML ADMET prediction (ADMET-AI) — requires experimental confirmation."

_ALLOWED_ORGANIC_ELEMENTS = frozenset({"C", "H", "N", "O", "S", "P", "F", "Cl", "Br", "I", "B", "Si"})


@dataclass(frozen=True)
class ADMETEndpointSpec:
    """Metadata and risk thresholds for a curated ADMET-AI endpoint."""

    key: str
    label: str
    category: str  # "Absorption" | "Distribution" | "Metabolism" | "Toxicity"
    unit: str
    high_risk: float | None = None
    caution_high: float | None = None
    low_warn: float | None = None


ADMET_ENDPOINTS: tuple[ADMETEndpointSpec, ...] = (
    ADMETEndpointSpec("Solubility_AqSolDB", "Solubility (logS)", "Absorption", "log mol/L", low_warn=-5.0),
    ADMETEndpointSpec("Caco2_Wang", "Caco-2 Permeability", "Absorption", "log cm/s", low_warn=-5.5),
    ADMETEndpointSpec("HIA_Hou", "Human Intestinal Absorption", "Absorption", "prob", low_warn=0.50),
    ADMETEndpointSpec("Bioavailability_Ma", "Oral Bioavailability", "Absorption", "prob", low_warn=0.50),
    ADMETEndpointSpec("BBB_Martins", "Blood-Brain Barrier", "Distribution", "prob"),
    ADMETEndpointSpec("PPBR_AZ", "Plasma Protein Binding", "Distribution", "%"),
    ADMETEndpointSpec("CYP2D6_Veith", "CYP2D6 Inhibition", "Metabolism", "prob", caution_high=0.70),
    ADMETEndpointSpec("CYP3A4_Veith", "CYP3A4 Inhibition", "Metabolism", "prob", caution_high=0.70),
    ADMETEndpointSpec("hERG", "hERG Blockade", "Toxicity", "prob", high_risk=0.70, caution_high=0.50),
    ADMETEndpointSpec("AMES", "Ames Mutagenicity", "Toxicity", "prob", high_risk=0.70, caution_high=0.50),
    ADMETEndpointSpec("DILI", "Drug-Induced Liver Injury", "Toxicity", "prob", high_risk=0.70, caution_high=0.50),
    ADMETEndpointSpec("ClinTox", "Clinical Toxicity", "Toxicity", "prob", high_risk=0.70, caution_high=0.50),
)

_ENDPOINT_BY_KEY: dict[str, ADMETEndpointSpec] = {ep.key: ep for ep in ADMET_ENDPOINTS}

_ADMET_WORKER_SCRIPT = r"""
import importlib.metadata
import json
import os
import sys

os.environ.setdefault("ADMET_AI_SKIP_DRUGBANK", "1")
in_path, out_path = sys.argv[1], sys.argv[2]
with open(in_path, "r", encoding="utf-8") as fh:
    payload = json.load(fh)
items = payload.get("smiles_by_id") or {}
ids = list(items.keys())
smiles_list = [items[k] for k in ids]

version = ""
try:
    version = importlib.metadata.version("admet-ai")
except Exception:
    version = ""

preds_out = {}
if smiles_list:
    from admet_ai import ADMETModel
    try:
        model = ADMETModel(drugbank_path=None)
    except TypeError:
        model = ADMETModel()
    raw = model.predict(smiles=smiles_list)
    if hasattr(raw, "to_dict"):
        records = raw.to_dict(orient="records")
        for lig_id, row in zip(ids, records):
            clean = {}
            for k, v in row.items():
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if fv == fv:
                    clean[str(k)] = fv
            preds_out[lig_id] = clean
    elif isinstance(raw, list):
        for lig_id, row in zip(ids, raw):
            if isinstance(row, dict):
                clean = {}
                for k, v in row.items():
                    try:
                        fv = float(v)
                    except (TypeError, ValueError):
                        continue
                    if fv == fv:
                        clean[str(k)] = fv
                preds_out[lig_id] = clean
    elif isinstance(raw, dict):
        if len(ids) == 1:
            clean = {}
            for k, v in raw.items():
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if fv == fv:
                    clean[str(k)] = fv
            preds_out[ids[0]] = clean

with open(out_path, "w", encoding="utf-8") as fh:
    json.dump({"predictions": preds_out, "version": version}, fh)
"""


def resolve_admet_python(config: CarbonDockConfig | None = None) -> Path | None:
    """Locate the Python executable inside the isolated ADMET-AI plugin venv (or current env)."""
    if config is not None:
        raw = str(config.tool_paths.get("admet-ai") or "").strip()
        if raw:
            p = Path(raw)
            if p.is_file():
                return p
            if p.is_dir():
                cand = p / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
                if cand.is_file():
                    return cand

    venv_py = get_plugins_install_dir() / "admet_ai_venv" / (
        "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    )
    if venv_py.is_file():
        return venv_py

    try:
        if importlib.util.find_spec("admet_ai") is not None:
            return Path(sys.executable)
    except (ImportError, ModuleNotFoundError, ValueError):
        pass
    return None


def has_admet_ai(config: CarbonDockConfig | None = None) -> bool:
    """Return True if an ADMET-AI Python runtime is configured or installed."""
    return resolve_admet_python(config) is not None


def assess_admet_applicability(
    smiles: str,
    *,
    reference_smiles: list[str] | None = None,
) -> dict[str, Any]:
    """Assess RDKit physicochemical & structural applicability domain for ML ADMET models."""
    smi = str(smiles or "").strip()
    if not smi:
        return {
            "domain_status": "out_of_domain",
            "reasons": ["Missing SMILES string"],
            "metrics": {},
        }

    from rdkit import Chem, DataStructs
    from rdkit.Chem import Descriptors as _Descriptors, Lipinski as _Lipinski
    from carbondock.chemistry.filters import morgan_fingerprint

    desc: Any = _Descriptors
    lip: Any = _Lipinski

    mol = Chem.MolFromSmiles(smi)
    if mol is None:
        return {
            "domain_status": "out_of_domain",
            "reasons": ["Invalid SMILES — could not parse chemical graph"],
            "metrics": {},
        }

    elements = sorted({atom.GetSymbol() for atom in mol.GetAtoms()})
    disallowed = [el for el in elements if el not in _ALLOWED_ORGANIC_ELEMENTS]
    mw = float(desc.MolWt(mol))
    clogp = float(desc.MolLogP(mol))
    tpsa = float(desc.TPSA(mol))
    rot_bonds = int(lip.NumRotatableBonds(mol))

    metrics: dict[str, Any] = {
        "mw": round(mw, 1),
        "clogp": round(clogp, 2),
        "tpsa": round(tpsa, 1),
        "rot_bonds": rot_bonds,
        "elements": elements,
    }

    max_tc: float | None = None
    if reference_smiles:
        fp_q = morgan_fingerprint(mol)
        for ref_smi in reference_smiles:
            ref_mol = Chem.MolFromSmiles(str(ref_smi or "").strip())
            if ref_mol is None:
                continue
            fp_r = morgan_fingerprint(ref_mol)
            tc = float(DataStructs.TanimotoSimilarity(fp_q, fp_r))
            if max_tc is None or tc > max_tc:
                max_tc = tc
        if max_tc is not None:
            metrics["max_ref_tanimoto"] = round(max_tc, 3)

    out_reasons: list[str] = []
    border_reasons: list[str] = []

    if disallowed:
        out_reasons.append(f"Unsupported inorganic/metal element(s): {', '.join(disallowed)}")
    if mw > 800.0 or mw < 60.0:
        out_reasons.append(f"Molecular weight outside small-molecule range ({mw:.1f} Da)")
    if clogp > 8.0 or clogp < -4.0:
        out_reasons.append(f"cLogP outside model range ({clogp:.2f})")

    if mw > 650.0:
        border_reasons.append(f"High molecular weight ({mw:.1f} Da > 650)")
    if tpsa > 180.0:
        border_reasons.append(f"High TPSA ({tpsa:.1f} Å² > 180)")
    if rot_bonds > 15:
        border_reasons.append(f"High flexibility ({rot_bonds} rotatable bonds > 15)")
    if clogp > 6.0:
        border_reasons.append(f"Elevated lipophilicity (cLogP {clogp:.2f} > 6.0)")

    if out_reasons:
        status = "out_of_domain"
        reasons = out_reasons + border_reasons
    elif border_reasons:
        status = "borderline"
        reasons = border_reasons
    else:
        status = "in_domain"
        reasons = []

    if max_tc is not None:
        reasons.append(f"Max Tanimoto to reference set: {max_tc:.2f}")

    return {
        "domain_status": status,
        "reasons": reasons,
        "metrics": metrics,
    }


def summarize_admet_profile(
    smiles: str,
    raw_predictions: dict[str, float],
    *,
    plugin_version: str = "",
    reference_smiles: list[str] | None = None,
) -> dict[str, Any]:
    """Normalize raw ADMET-AI output into CarbonDock's typed ML prediction profile."""
    clean_preds: dict[str, float] = {}
    for k, v in raw_predictions.items():
        if k in _ENDPOINT_BY_KEY or isinstance(v, (int, float)):
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if fv == fv:
                clean_preds[str(k)] = round(fv, 4)

    high_risk_flags: list[str] = []
    caution_flags: list[str] = []
    for spec in ADMET_ENDPOINTS:
        if spec.key not in clean_preds:
            continue
        val = clean_preds[spec.key]
        if spec.high_risk is not None and val >= spec.high_risk:
            high_risk_flags.append(f"{spec.key} high risk ({val:.2f})")
        elif spec.caution_high is not None and val >= spec.caution_high:
            caution_flags.append(f"{spec.key} elevated ({val:.2f})")
        if spec.low_warn is not None and val <= spec.low_warn:
            caution_flags.append(f"{spec.key} low ({val:.2f})")

    applicability = assess_admet_applicability(smiles, reference_smiles=reference_smiles)
    domain_status = str(applicability.get("domain_status", "in_domain"))
    status = "review" if (high_risk_flags or domain_status == "out_of_domain") else "consistent"

    return {
        "smiles": str(smiles or "").strip(),
        "basis": "ml_prediction",
        "backend": "admet-ai",
        "plugin_version": str(plugin_version or "").strip(),
        "status": status,
        "predictions": clean_preds,
        "high_risk_flags": high_risk_flags,
        "caution_flags": caution_flags,
        "applicability": applicability,
        "disclaimer": ADMET_DISCLAIMER,
    }


def run_admet_ipc(
    smiles_by_id: dict[str, str],
    *,
    python_exe: Path | str,
    timeout_sec: float = 300.0,
    cancel_event: threading.Event | None = None,
) -> tuple[dict[str, dict[str, float]], str]:
    """Run ADMET-AI inference inside an isolated Python environment via JSON temp files."""
    if not smiles_by_id:
        return {}, ""
    py_path = Path(python_exe)
    if not py_path.is_file():
        raise FileNotFoundError(f"ADMET-AI Python runtime not found: {py_path}")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        tmp = Path(tmp_dir)
        in_json = tmp / "input.json"
        out_json = tmp / "output.json"
        in_json.write_text(json.dumps({"smiles_by_id": smiles_by_id}), encoding="utf-8")

        proc = subprocess.Popen(
            [str(py_path), "-c", _ADMET_WORKER_SCRIPT, str(in_json), str(out_json)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + max(5.0, float(timeout_sec))
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise RuntimeError("ADMET-AI prediction cancelled by user.")
            if time.monotonic() > deadline:
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise TimeoutError(f"ADMET-AI prediction timed out after {timeout_sec:.0f}s.")
            time.sleep(0.2)

        stdout, stderr = proc.communicate()
        if proc.returncode != 0:
            err_msg = (stderr or stdout or f"exit code {proc.returncode}").strip()
            raise RuntimeError(f"ADMET-AI subprocess failed: {err_msg[:600]}")
        if not out_json.is_file():
            raise RuntimeError("ADMET-AI subprocess finished without writing output JSON.")
        raw = json.loads(out_json.read_text(encoding="utf-8"))
        preds = raw.get("predictions") if isinstance(raw, dict) else {}
        version = str(raw.get("version") or "") if isinstance(raw, dict) else ""
        return (dict(preds) if isinstance(preds, dict) else {}), version


def _ligand_smiles(lig: Any) -> str:
    return str(lig.standardized_smiles or lig.smiles or lig.original_smiles or "").strip()


def _apply_custom_cutoffs(
    profile: dict[str, Any],
    *,
    high_risk_cutoff: float,
    low_sol_cutoff: float,
) -> dict[str, Any]:
    """Return a copy with recomputed flags when non-default cutoffs are requested."""
    if abs(high_risk_cutoff - 0.70) <= 1e-6 and abs(low_sol_cutoff - (-5.0)) <= 1e-6:
        return profile
    prof_copy = copy.deepcopy(profile)
    return recompute_admet_flags(prof_copy, high_risk_cutoff=high_risk_cutoff, low_sol_cutoff=low_sol_cutoff)


def predict_admet_for_project(
    project: Project,
    *,
    config: CarbonDockConfig | None = None,
    python_exe: Path | str | None = None,
    backend: str | None = None,
    use_cache: bool | None = None,
    timeout_sec: float | None = None,
    high_risk_cutoff: float | None = None,
    low_sol_cutoff: float | None = None,
    cancel_event: threading.Event | None = None,
    save: bool = True,
) -> dict[str, dict[str, Any]]:
    """Predict and cache ADMET profiles using ADMET-AI (ML) or RDKit Empirical fallback.

    Args:
        backend: ``"auto"`` (ADMET-AI if installed, else RDKit Empirical),
            ``"admet-ai"`` (require ADMET-AI plugin), or ``"rdkit"`` (always use RDKit Empirical).
    """
    admet_cfg = config.admet if config is not None else None
    eff_backend = str(
        backend if backend is not None else (admet_cfg.backend if admet_cfg is not None else "auto")
    ).strip().lower()
    eff_use_cache = bool(
        use_cache if use_cache is not None else (admet_cfg.use_cache if admet_cfg is not None else True)
    )
    eff_timeout = float(
        timeout_sec if timeout_sec is not None else (admet_cfg.timeout_s if admet_cfg is not None else 300.0)
    )
    eff_hr = float(
        high_risk_cutoff if high_risk_cutoff is not None else (admet_cfg.high_risk_cutoff if admet_cfg is not None else 0.70)
    )
    eff_sol = float(
        low_sol_cutoff if low_sol_cutoff is not None else (admet_cfg.low_solubility_cutoff if admet_cfg is not None else -5.0)
    )

    if eff_backend not in {"auto", "admet-ai", "rdkit"}:
        raise ValueError(f"Unsupported ADMET backend: {backend!r} (expected 'auto', 'admet-ai', or 'rdkit')")

    py_exe: Path | None = None
    if eff_backend != "rdkit":
        py_exe = Path(python_exe) if python_exe is not None else resolve_admet_python(config)
        if py_exe is not None and not py_exe.is_file():
            py_exe = None
        if eff_backend == "admet-ai" and py_exe is None:
            raise RuntimeError(
                "ADMET-AI plugin is not installed. "
                "Install it from Environment -> Plugins or run: carbondock-cli install-tool admet-ai"
            )
        use_ml = py_exe is not None
    else:
        use_ml = False

    cache = ADMETCache(project.db_path) if eff_use_cache else None
    results: dict[str, dict[str, Any]] = {}

    if not use_ml:
        for lig in project.ligands:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("ADMET prediction cancelled by user.")
            smi = _ligand_smiles(lig)
            if not smi:
                continue
            cache_key = compute_admet_cache_key(smi, "rdkit_empirical")
            if cache is not None:
                cached = cache.get(cache_key)
                if cached is not None and cached.get("predictions"):
                    profile = _apply_custom_cutoffs(cached, high_risk_cutoff=eff_hr, low_sol_cutoff=eff_sol)
                    lig.admet_profile = profile
                    results[lig.id] = profile
                    continue
            try:
                raw_profile = predict_admet_rdkit(smi)
            except Exception:  # noqa: BLE001
                continue
            if cache is not None:
                cache.put(cache_key, raw_profile)
            profile = _apply_custom_cutoffs(raw_profile, high_risk_cutoff=eff_hr, low_sol_cutoff=eff_sol)
            lig.admet_profile = profile
            results[lig.id] = profile
        if save:
            save_project(project)
        return results

    assert py_exe is not None
    to_compute: dict[str, str] = {}
    for lig in project.ligands:
        smi = _ligand_smiles(lig)
        if not smi:
            continue
        if cache is not None:
            cached = cache.get(compute_admet_cache_key(smi))
            if cached is not None and cached.get("predictions") and cached.get("basis") != "rdkit_empirical":
                profile = _apply_custom_cutoffs(cached, high_risk_cutoff=eff_hr, low_sol_cutoff=eff_sol)
                lig.admet_profile = profile
                results[lig.id] = profile
                continue
        to_compute[lig.id] = smi

    if to_compute:
        raw_preds, plugin_ver = run_admet_ipc(
            to_compute,
            python_exe=py_exe,
            timeout_sec=eff_timeout,
            cancel_event=cancel_event,
        )
        for lig in project.ligands:
            if lig.id not in to_compute:
                continue
            smi = to_compute[lig.id]
            pred_map = raw_preds.get(lig.id)
            if not isinstance(pred_map, dict) or not pred_map:
                continue
            raw_profile = summarize_admet_profile(smi, pred_map, plugin_version=plugin_ver)
            if cache is not None:
                cache.put(compute_admet_cache_key(smi), raw_profile)
                if plugin_ver:
                    cache.put(compute_admet_cache_key(smi, plugin_ver), raw_profile)
            profile = _apply_custom_cutoffs(raw_profile, high_risk_cutoff=eff_hr, low_sol_cutoff=eff_sol)
            lig.admet_profile = profile
            results[lig.id] = profile

    if results:
        project.record_tool("admet_ai")
    if save:
        save_project(project)
    return results


def project_has_admet(project: Project | None) -> bool:
    """Return True if at least one ligand in the project carries ADMET predictions."""
    if project is None:
        return False
    for lig in project.ligands:
        prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
        preds = prof.get("predictions")
        if isinstance(preds, dict) and bool(preds):
            return True
    return False


def recompute_admet_flags(
    profile: dict[str, Any],
    *,
    high_risk_cutoff: float = 0.70,
    caution_cutoff: float | None = None,
    low_sol_cutoff: float = -5.0,
) -> dict[str, Any]:
    """Re-evaluate ADMET risk flags & status using custom cutoffs without altering raw predictions."""
    raw_preds = profile.get("predictions")
    preds: dict[str, Any] = raw_preds if isinstance(raw_preds, dict) else {}
    hr_cut = float(high_risk_cutoff)
    eff_caution = max(0.10, round(hr_cut - 0.20, 2)) if caution_cutoff is None else float(caution_cutoff)
    sol_cut = float(low_sol_cutoff)

    endpoint_prefixes = tuple(f"{spec.key} " for spec in ADMET_ENDPOINTS)
    preserved_cautions = [
        str(flag)
        for flag in (profile.get("caution_flags") or [])
        if not str(flag).startswith(endpoint_prefixes)
    ]

    high_risk_flags: list[str] = []
    caution_flags: list[str] = []
    for spec in ADMET_ENDPOINTS:
        raw_val = preds.get(spec.key)
        if not isinstance(raw_val, (int, float)):
            continue
        val = float(raw_val)
        if spec.high_risk is not None:
            if val >= hr_cut:
                high_risk_flags.append(f"{spec.key} high risk ({val:.2f})")
            elif val >= eff_caution:
                caution_flags.append(f"{spec.key} elevated ({val:.2f})")
        elif spec.caution_high is not None and val >= spec.caution_high:
            caution_flags.append(f"{spec.key} elevated ({val:.2f})")
        if spec.low_warn is not None:
            cutoff = sol_cut if spec.key == "Solubility_AqSolDB" else spec.low_warn
            if val <= cutoff:
                caution_flags.append(f"{spec.key} low ({val:.2f})")

    caution_flags.extend(preserved_cautions)

    raw_app = profile.get("applicability")
    app_info: dict[str, Any] = raw_app if isinstance(raw_app, dict) else {}
    domain_status = str(app_info.get("domain_status") or "in_domain")
    profile["high_risk_flags"] = high_risk_flags
    profile["caution_flags"] = caution_flags
    profile["status"] = "review" if (high_risk_flags or domain_status == "out_of_domain") else "consistent"

    is_default = (
        abs(hr_cut - 0.70) < 1e-6
        and abs(eff_caution - 0.50) < 1e-6
        and abs(sol_cut - (-5.0)) < 1e-6
    )
    if is_default:
        profile.pop("custom_thresholds", None)
    else:
        profile["custom_thresholds"] = {
            "high_risk": round(hr_cut, 3),
            "caution": round(eff_caution, 3),
            "low_solubility": round(sol_cut, 3),
        }
    return profile


def build_admet_export_rows(
    project: Project,
) -> tuple[list[tuple[str, str]], list[dict[str, Any]], str]:
    """Build honest, labeled ADMET export columns, row dicts, and sheet title for a project."""
    rows: list[dict[str, Any]] = []
    bases: set[str] = set()
    for lig in project.ligands:
        prof = lig.admet_profile if isinstance(lig.admet_profile, dict) else {}
        raw_preds = prof.get("predictions")
        if not isinstance(raw_preds, dict) or not raw_preds:
            continue
        basis = str(prof.get("basis") or "ml_prediction")
        bases.add(basis)
        preds: dict[str, Any] = raw_preds
        raw_app = prof.get("applicability")
        app_info: dict[str, Any] = raw_app if isinstance(raw_app, dict) else {}
        flags = [*list(prof.get("high_risk_flags") or []), *list(prof.get("caution_flags") or [])]
        row: dict[str, Any] = {
            "ligand_id": lig.id,
            "ligand_name": lig.name,
            "smiles": _ligand_smiles(lig),
            "inchikey": str(lig.inchikey or ""),
            "basis": basis,
            "backend": str(prof.get("backend") or ""),
            "status": str(prof.get("status") or ""),
            "domain": str(app_info.get("domain_status") or ""),
            "risk_flags": "; ".join(str(f) for f in flags),
            "user_notes": str(prof.get("user_notes") or ""),
            "disclaimer": str(
                prof.get("disclaimer")
                or "Computational ADMET estimate — requires experimental confirmation."
            ),
        }
        for spec in ADMET_ENDPOINTS:
            row[spec.key] = preds.get(spec.key)
        rows.append(row)

    if bases == {"rdkit_empirical"}:
        col_tag = "RDKit"
        title = f"ADMET Predictions (RDKit Empirical) — {project.name}"
    elif "rdkit_empirical" in bases:
        col_tag = "Est."
        title = f"ADMET Predictions (Mixed ML + RDKit) — {project.name}"
    else:
        col_tag = "ML"
        title = f"ADMET-AI ML Predictions — {project.name}"

    cols: list[tuple[str, str]] = [
        ("ligand_id", "Ligand ID"),
        ("ligand_name", "Ligand Name"),
        ("smiles", "SMILES"),
        ("inchikey", "InChIKey"),
        ("basis", "Basis"),
        ("backend", "Backend"),
        ("status", "Status"),
        ("domain", "Applicability Domain"),
        *[(spec.key, f"{spec.label} ({col_tag})") for spec in ADMET_ENDPOINTS],
        ("risk_flags", "Risk Flags"),
        ("user_notes", "Review Notes"),
        ("disclaimer", "Disclaimer"),
    ]
    return cols, rows, title


def export_admet_csv(project: Project, output_path: Path | str) -> Path:
    """Export all project ADMET predictions, flags, notes, and disclaimer to UTF-8 CSV."""
    cols, rows, _title = build_admet_export_rows(project)
    if not rows:
        raise ValueError("No ADMET predictions available to export.")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [key for key, _label in cols]
    with open(out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return out


def export_admet_xlsx(project: Project, output_path: Path | str) -> Path:
    """Export all project ADMET predictions, flags, notes, and disclaimer to a styled Excel workbook."""
    cols, rows, sheet_title = build_admet_export_rows(project)
    if not rows:
        raise ValueError("No ADMET predictions available to export.")
    try:
        import xlsxwriter
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("XlsxWriter is required for Excel ADMET export.") from exc
    from carbondock.analysis.plip_export import _write_xlsx_table_sheet, _xlsx_formats

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    workbook = xlsxwriter.Workbook(str(out))
    try:
        fmt = _xlsx_formats(workbook)
        ws = workbook.add_worksheet("ADMET Predictions")
        _write_xlsx_table_sheet(
            ws,
            sheet_title,
            cols,
            rows,
            fmt,
            center_keys={"basis", "backend", "status", "domain"},
        )
    finally:
        workbook.close()
    return out


__all__ = [
    "ADMET_DISCLAIMER",
    "ADMET_ENDPOINTS",
    "ADMETEndpointSpec",
    "RDKIT_ADMET_DISCLAIMER",
    "assess_admet_applicability",
    "build_admet_export_rows",
    "export_admet_csv",
    "export_admet_xlsx",
    "has_admet_ai",
    "predict_admet_for_project",
    "predict_admet_rdkit",
    "project_has_admet",
    "recompute_admet_flags",
    "resolve_admet_python",
    "run_admet_ipc",
    "summarize_admet_profile",
]
