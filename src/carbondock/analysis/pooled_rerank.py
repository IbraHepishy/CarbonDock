"""Pooled cross-engine GNINA CNN rescoring and strain-gated pose reranking."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import tempfile

from carbondock.analysis.pose_audit import _compute_mmff_strain
from carbondock.analysis.rmsd import compute_heavy_atom_rmsd
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import LigandItem, LigandStatus, PoseResult, Project
from carbondock.core.paths import ToolRegistry

_CNN_SCORE_RE = re.compile(r"^\s*CNNscore:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", re.MULTILINE)
_CNN_AFF_RE = re.compile(r"^\s*CNNaffinity:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", re.MULTILINE)
_AFFINITY_LINE_RE = re.compile(r"^\s*Affinity:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", re.MULTILINE)


@dataclass
class PooledPoseCandidate:
    """One deduplicated pose drawn from any engine with CNN, strain, and agreement metrics."""

    source_engine: str
    pose: PoseResult
    cnn_score: float | None
    cnn_affinity: float | None
    strain_kcal: float | None
    cluster_support: int
    tier_score: float


def parse_gnina_multi_score_output(text: str) -> list[tuple[float | None, float | None]]:
    """Parse ordered (CNNscore, CNNaffinity) pairs from ``gnina --score_only`` stdout."""
    results: list[tuple[float | None, float | None]] = []
    # Split on each "Affinity:" block emitted once per SDF record
    starts = [m.start() for m in _AFFINITY_LINE_RE.finditer(text)]
    if not starts:
        s_m = _CNN_SCORE_RE.search(text)
        a_m = _CNN_AFF_RE.search(text)
        if s_m or a_m:
            results.append(
                (
                    float(s_m.group(1)) if s_m else None,
                    float(a_m.group(1)) if a_m else None,
                )
            )
        return results
    for idx, start in enumerate(starts):
        end = starts[idx + 1] if idx + 1 < len(starts) else len(text)
        chunk = text[start:end]
        s_m = _CNN_SCORE_RE.search(chunk)
        a_m = _CNN_AFF_RE.search(chunk)
        results.append(
            (
                float(s_m.group(1)) if s_m else None,
                float(a_m.group(1)) if a_m else None,
            )
        )
    return results


def score_multi_sdf_with_gnina(
    receptor_pdbqt: Path | str,
    multi_sdf: Path | str,
    *,
    tools: ToolRegistry | None = None,
    cnn_model: str = "fast",
    no_gpu: bool = False,
    cpu: int = 2,
    timeout: float = 180.0,
) -> list[tuple[float | None, float | None]]:
    """Score a multi-pose SDF in one batched ``gnina --score_only`` subprocess call."""
    reg = tools or ToolRegistry()
    gnina_bin = reg.find_executable("gnina")
    rec = Path(receptor_pdbqt)
    lig_sdf = Path(multi_sdf)
    if gnina_bin is None or not rec.is_file() or not lig_sdf.is_file():
        return []

    cmd = [
        str(gnina_bin),
        "--receptor",
        str(rec),
        "--ligand",
        str(lig_sdf),
        "--score_only",
        "--cnn_scoring",
        "rescore",
        "--cpu",
        str(max(1, int(cpu))),
    ]
    if cnn_model and cnn_model != "default":
        cmd.extend(["--cnn", str(cnn_model)])
    if no_gpu:
        cmd.append("--no_gpu")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception:  # noqa: BLE001
        return []
    if proc.returncode != 0:
        return []
    return parse_gnina_multi_score_output(proc.stdout)


def _write_multi_sdf(sdf_paths: list[Path], out_path: Path) -> bool:
    try:
        from rdkit import Chem

        writer = Chem.SDWriter(str(out_path))
        wrote = 0
        for p in sdf_paths:
            mol = Chem.MolFromMolFile(str(p), removeHs=False)
            if mol is not None and mol.GetNumConformers() > 0:
                writer.write(mol)
                wrote += 1
        writer.close()
        return wrote == len(sdf_paths) and wrote > 0
    except Exception:  # noqa: BLE001
        return False


def rerank_pooled_engine_poses(
    ligand: LigandItem,
    receptor_pdbqt: Path | None,
    receptor_pdb: Path | None = None,
    *,
    tools: ToolRegistry | None = None,
    gnina_cnn_model: str = "fast",
    gnina_no_gpu: bool = False,
    strain_gate_kcal: float = 10.0,
    rmsd_cutoff: float = 2.0,
    dedup_rmsd: float = 0.35,
    max_per_engine: int = 9,
    cpu: int = 2,
) -> list[PooledPoseCandidate]:
    """Pool poses across engines, rescore missing poses with GNINA CNN, and apply strain gating.

    Native engine affinities (``pose.affinity_kcal``) are never modified.
    """
    _ = receptor_pdb  # Reserved for future pocket-aware rescoring extensions
    all_items: list[tuple[str, PoseResult, Path]] = []
    engine_names: list[str] = []
    for eng_name, poses in ligand.engine_poses.items():
        if not poses:
            continue
        engine_names.append(eng_name)
        for pose in list(poses)[: max(1, int(max_per_engine))]:
            if pose.sdf_path is not None and Path(pose.sdf_path).is_file():
                all_items.append((eng_name, pose, Path(pose.sdf_path)))

    if not all_items:
        return []

    # Deduplicate near-identical poses (< dedup_rmsd) preferring poses that already have CNN scores
    ordered_items = sorted(all_items, key=lambda t: (0 if t[1].cnn_score is not None else 1, t[1].pose_id))
    kept: list[tuple[str, PoseResult, Path]] = []
    for item in ordered_items:
        _eng, _pose, p_path = item
        is_dup = False
        for _k_eng, _k_pose, k_path in kept:
            try:
                if compute_heavy_atom_rmsd(p_path, k_path) < dedup_rmsd:
                    is_dup = True
                    break
            except Exception:  # noqa: BLE001
                continue
        if not is_dup:
            kept.append(item)

    # Batch-score only poses missing cnn_score in one GNINA subprocess call
    cnn_map: dict[int, tuple[float | None, float | None]] = {}
    need_score_idxs = [i for i, (_e, p, _fp) in enumerate(kept) if p.cnn_score is None]
    if need_score_idxs and receptor_pdbqt is not None and Path(receptor_pdbqt).is_file():
        with tempfile.NamedTemporaryFile(suffix=".sdf", delete=False) as tf:
            tmp_sdf = Path(tf.name)
        try:
            batch_paths = [kept[i][2] for i in need_score_idxs]
            if _write_multi_sdf(batch_paths, tmp_sdf):
                scored = score_multi_sdf_with_gnina(
                    receptor_pdbqt,
                    tmp_sdf,
                    tools=tools,
                    cnn_model=gnina_cnn_model,
                    no_gpu=gnina_no_gpu,
                    cpu=cpu,
                )
                if len(scored) == len(need_score_idxs):
                    for idx, pair in zip(need_score_idxs, scored):
                        cnn_map[idx] = pair
        finally:
            tmp_sdf.unlink(missing_ok=True)

    # Build transparent cross-engine support + strain-gated score
    n_engines = max(1, len(engine_names))
    candidates: list[PooledPoseCandidate] = []
    for i, (eng_name, pose, p_path) in enumerate(kept):
        supporting_engines: set[str] = {eng_name}
        for other_eng, _other_pose, other_path in all_items:
            if other_eng in supporting_engines:
                continue
            try:
                if compute_heavy_atom_rmsd(p_path, other_path) <= rmsd_cutoff:
                    supporting_engines.add(other_eng)
            except Exception:  # noqa: BLE001
                continue
        support = len(supporting_engines)

        if pose.cnn_score is not None:
            cnn_s: float | None = float(pose.cnn_score)
            cnn_a: float | None = float(pose.cnn_affinity) if pose.cnn_affinity is not None else None
        else:
            cnn_s, cnn_a = cnn_map.get(i, (None, None))

        aud = pose.audit if isinstance(pose.audit, dict) else {}
        strain_raw = (aud.get("conformational_strain") or {}).get("strain_kcal")
        if strain_raw is None:
            strain_raw = _compute_mmff_strain(p_path).get("strain_kcal")
        strain_val = float(strain_raw) if isinstance(strain_raw, (int, float)) else None

        base = cnn_s if cnn_s is not None else (support / float(n_engines))
        bonus = 0.08 * max(0, support - 1)
        penalty = 0.0
        if strain_val is not None:
            if strain_val > 2.0 * strain_gate_kcal:
                penalty += 0.30
            elif strain_val > strain_gate_kcal:
                penalty += 0.15
        if str(aud.get("status") or "") == "QC Failed":
            penalty += 0.50
        pb_status = str((aud.get("physical_plausibility") or {}).get("status") or "").lower()
        if pb_status == "fail":
            penalty += 0.50

        tier_score = round(base + bonus - penalty, 4)
        candidates.append(
            PooledPoseCandidate(
                source_engine=eng_name,
                pose=pose,
                cnn_score=round(cnn_s, 4) if cnn_s is not None else None,
                cnn_affinity=round(cnn_a, 3) if cnn_a is not None else None,
                strain_kcal=round(strain_val, 2) if strain_val is not None else None,
                cluster_support=support,
                tier_score=tier_score,
            )
        )

    candidates.sort(
        key=lambda c: (
            c.tier_score,
            c.cluster_support,
            -(c.strain_kcal if c.strain_kcal is not None else 999.0),
            c.cnn_score if c.cnn_score is not None else -1.0,
        ),
        reverse=True,
    )
    return candidates


def apply_pooled_rerank_to_project(
    project: Project,
    config: CarbonDockConfig,
    *,
    tools: ToolRegistry | None = None,
    strain_gate_kcal: float | None = None,
    rmsd_cutoff: float | None = None,
) -> int:
    """Apply pooled cross-engine GNINA CNN + strain-gated reranking across project ligands.

    Stores transparent selection metadata in ``lig.consensus_metrics['pooled_rerank']`` and
    promotes the winning pose in ``lig.target_poses`` without altering raw per-engine poses
    in ``lig.engine_poses``.
    """
    if project.target is None:
        return 0
    reg = tools or ToolRegistry.from_config(config)
    rec_qt = project.target.prepared_pdbqt
    rec_pdb = project.target.prepared_pdb or project.target.source_path
    eff_gate = float(config.consensus.strain_gate_kcal if strain_gate_kcal is None else strain_gate_kcal)
    eff_cutoff = float(config.consensus.pose_rmsd_cutoff if rmsd_cutoff is None else rmsd_cutoff)
    gnina_avail = reg.find_executable("gnina") is not None

    reranked = 0
    for lig in project.ligands:
        if lig.status != LigandStatus.COMPLETED:
            continue
        active_engines = sum(1 for poses in lig.engine_poses.values() if poses)
        if active_engines < 2 and not (gnina_avail and sum(len(p) for p in lig.engine_poses.values()) >= 2):
            continue
        cands = rerank_pooled_engine_poses(
            lig,
            rec_qt,
            rec_pdb,
            tools=reg,
            gnina_cnn_model=config.gnina.cnn_model,
            gnina_no_gpu=config.gnina.no_gpu,
            strain_gate_kcal=eff_gate,
            rmsd_cutoff=eff_cutoff,
            cpu=config.gnina.cpu,
        )
        if not cands:
            continue
        top = cands[0]
        lig.consensus_metrics["pooled_rerank"] = {
            "source_engine": top.source_engine,
            "pose_id": top.pose.pose_id,
            "cnn_score": top.cnn_score,
            "cnn_affinity": top.cnn_affinity,
            "strain_kcal": top.strain_kcal,
            "cluster_support": top.cluster_support,
            "tier_score": top.tier_score,
            "strain_gate_kcal": eff_gate,
        }
        lig.target_poses = [top.pose] + [p for p in lig.target_poses if p is not top.pose]
        reranked += 1
    return reranked
