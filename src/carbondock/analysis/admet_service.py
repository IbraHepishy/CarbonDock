"""Offline ADMET-AI isolated subprocess IPC service with RDKit applicability-domain checks."""

from __future__ import annotations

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
    from rdkit.Chem import AllChem as _AllChem, Descriptors as _Descriptors, Lipinski as _Lipinski

    allchem: Any = _AllChem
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
        fp_q = allchem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
        for ref_smi in reference_smiles:
            ref_mol = Chem.MolFromSmiles(str(ref_smi or "").strip())
            if ref_mol is None:
                continue
            fp_r = allchem.GetMorganFingerprintAsBitVect(ref_mol, 2, nBits=2048)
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


def predict_admet_for_project(
    project: Project,
    *,
    config: CarbonDockConfig | None = None,
    python_exe: Path | str | None = None,
    backend: str = "auto",
    use_cache: bool = True,
    cancel_event: threading.Event | None = None,
    save: bool = True,
) -> dict[str, dict[str, Any]]:
    """Predict and cache ADMET profiles using ADMET-AI (ML) or RDKit Empirical fallback.

    Args:
        backend: ``"auto"`` (ADMET-AI if installed, else RDKit Empirical),
            ``"admet-ai"`` (require ADMET-AI plugin), or ``"rdkit"`` (always use RDKit Empirical).
    """
    eff_backend = str(backend or "auto").strip().lower()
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

    cache = ADMETCache(project.db_path) if use_cache else None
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
                    lig.admet_profile = cached
                    results[lig.id] = cached
                    continue
            try:
                profile = predict_admet_rdkit(smi)
            except Exception:  # noqa: BLE001
                continue
            lig.admet_profile = profile
            results[lig.id] = profile
            if cache is not None:
                cache.put(cache_key, profile)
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
                lig.admet_profile = cached
                results[lig.id] = cached
                continue
        to_compute[lig.id] = smi

    if to_compute:
        raw_preds, plugin_ver = run_admet_ipc(
            to_compute,
            python_exe=py_exe,
            cancel_event=cancel_event,
        )
        for lig in project.ligands:
            if lig.id not in to_compute:
                continue
            smi = to_compute[lig.id]
            pred_map = raw_preds.get(lig.id)
            if not isinstance(pred_map, dict) or not pred_map:
                continue
            profile = summarize_admet_profile(smi, pred_map, plugin_version=plugin_ver)
            lig.admet_profile = profile
            results[lig.id] = profile
            if cache is not None:
                cache.put(compute_admet_cache_key(smi), profile)
                if plugin_ver:
                    cache.put(compute_admet_cache_key(smi, plugin_ver), profile)

    if results:
        project.record_tool("admet_ai")
    if save:
        save_project(project)
    return results


__all__ = [
    "ADMET_DISCLAIMER",
    "ADMET_ENDPOINTS",
    "ADMETEndpointSpec",
    "RDKIT_ADMET_DISCLAIMER",
    "assess_admet_applicability",
    "has_admet_ai",
    "predict_admet_for_project",
    "predict_admet_rdkit",
    "resolve_admet_python",
    "run_admet_ipc",
    "summarize_admet_profile",
]
