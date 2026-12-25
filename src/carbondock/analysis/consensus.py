"""Multi-engine consensus docking ranking, pose agreement RMSD, and MedChem efficiency indices."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Sequence

from carbondock.analysis.rmsd import compute_heavy_atom_rmsd
from carbondock.core.models import (
    DEFAULT_TEMPERATURE_K,
    GAS_CONSTANT_KCAL,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
)


CONSENSUS_METHODS: tuple[tuple[str, str], ...] = (
    ("ecr", "Exponential Consensus Rank (ECR)"),
    ("mean_rank", "Mean Rank"),
    ("zscore", "Z-Score"),
)


def affinity_to_pki(
    affinity_kcal: float,
    temperature: float = DEFAULT_TEMPERATURE_K,
) -> float:
    """Convert binding free energy dG (kcal/mol) to pKi = -log10(Ki_M)."""
    return -float(affinity_kcal) / (math.log(10.0) * GAS_CONSTANT_KCAL * temperature)


def compute_efficiency_indices(
    affinity_kcal: float,
    descriptors: LigandDescriptors,
    temperature: float = DEFAULT_TEMPERATURE_K,
) -> dict[str, float | None]:
    """Compute pKi, Hopkins LE (kcal/mol/HA), LLE (LipE), BEI, and SEI."""
    pki = affinity_to_pki(affinity_kcal, temperature=temperature)
    ha = descriptors.heavy_atoms
    mw = descriptors.mw
    tpsa = descriptors.tpsa
    logp = descriptors.logp

    le = (-float(affinity_kcal) / ha) if ha > 0 else None
    lle = (pki - float(logp)) if logp is not None else None
    bei = (pki / (float(mw) / 1000.0)) if (mw is not None and mw > 0) else None
    sei = (pki / (float(tpsa) / 100.0)) if (tpsa is not None and tpsa > 0) else None

    return {
        "pki": round(pki, 3),
        "le": round(le, 3) if le is not None else None,
        "lle": round(lle, 3) if lle is not None else None,
        "bei": round(bei, 3) if bei is not None else None,
        "sei": round(sei, 3) if sei is not None else None,
    }


@dataclass
class ConsensusLigandResult:
    """Aggregated multi-engine consensus docking metrics for a single ligand."""

    ligand_id: str
    ligand_name: str
    consensus_rank: int
    consensus_score: float | None
    method: str
    engine_scores: dict[str, float] = field(default_factory=dict)
    engine_affinities: dict[str, float] = field(default_factory=dict)
    engine_ranks: dict[str, int] = field(default_factory=dict)
    engines_completed: int = 0
    pose_agreement_rmsd: float | None = None
    pairwise_rmsds: dict[str, float] = field(default_factory=dict)
    high_pose_agreement: bool = False
    high_confidence: bool = False  # deprecated backward-compat alias for high_pose_agreement
    parent_id: str = ""
    state_label: str = ""
    metric_basis: str = "computational"
    pki: float | None = None
    le: float | None = None
    lle: float | None = None
    bei: float | None = None
    sei: float | None = None

    def __post_init__(self) -> None:
        if self.high_pose_agreement and not self.high_confidence:
            self.high_confidence = True
        elif self.high_confidence and not self.high_pose_agreement:
            self.high_pose_agreement = True


def _normalize_engine_names(engines: Sequence[str | DockingProgram]) -> list[str]:
    names: list[str] = []
    for eng in engines:
        val = eng.value if isinstance(eng, DockingProgram) else str(eng)
        if val and val not in names:
            names.append(val)
    return names


def _tie_averaged_ranks(values: dict[str, float], *, higher_is_better: bool) -> dict[str, float]:
    """Compute 1-based tie-averaged ranks across ligand_id -> score mappings."""
    if not values:
        return {}
    ordered = sorted(
        values.items(),
        key=lambda kv: (-kv[1] if higher_is_better else kv[1], kv[0]),
    )
    ranks: dict[str, float] = {}
    i = 0
    n = len(ordered)
    while i < n:
        j = i + 1
        while j < n and abs(ordered[j][1] - ordered[i][1]) < 1e-12:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[ordered[k][0]] = avg_rank
        i = j
    return ranks


def compute_cross_engine_pose_rmsd(
    ligand: LigandItem,
    engines: Sequence[str | DockingProgram],
) -> tuple[float | None, dict[str, float]]:
    """Compute pairwise and mean heavy-atom RMSD across each engine's best target pose."""
    eng_names = _normalize_engine_names(engines)
    pose_files: list[tuple[str, Path]] = []
    for eng in eng_names:
        best = ligand.best_pose_for_engine(eng)
        if best is None:
            continue
        pose_file: Path | None = None
        if best.sdf_path is not None and Path(best.sdf_path).is_file():
            pose_file = Path(best.sdf_path)
        elif best.pdb_path is not None and Path(best.pdb_path).is_file():
            pose_file = Path(best.pdb_path)
        if pose_file is not None:
            pose_files.append((eng, pose_file))

    if len(pose_files) < 2:
        return None, {}

    pairwise: dict[str, float] = {}
    for i in range(len(pose_files)):
        e1, p1 = pose_files[i]
        for j in range(i + 1, len(pose_files)):
            e2, p2 = pose_files[j]
            try:
                val = compute_heavy_atom_rmsd(p1, p2)
                pairwise[f"{e1} vs {e2}"] = round(val, 3)
            except Exception:  # noqa: BLE001
                continue

    if not pairwise:
        return None, {}
    mean_rmsd = sum(pairwise.values()) / len(pairwise)
    return round(mean_rmsd, 3), pairwise


def compute_consensus_ranking(
    ligands: list[LigandItem],
    engines: Sequence[str | DockingProgram],
    *,
    method: str = "ecr",
    ecr_sigma: float = 0.05,
    pose_rmsd_cutoff: float = 2.0,
    compute_pose_rmsd: bool = True,
) -> list[ConsensusLigandResult]:
    """Rank ligands across one or more engines using ECR, Mean Rank, or Z-Score.

    Updates each ligand's ``consensus_metrics`` dictionary in place so results can
    be inspected, persisted, or live re-ranked without re-docking.
    """
    norm_method = method.strip().lower()
    if norm_method not in {"ecr", "mean_rank", "zscore"}:
        raise ValueError(f"Unsupported consensus method: {method!r} (expected 'ecr', 'mean_rank', or 'zscore')")

    eng_names = _normalize_engine_names(engines)
    if not eng_names:
        inferred: list[str] = []
        for lig in ligands:
            for k in lig.engine_poses:
                if k not in inferred:
                    inferred.append(k)
        eng_names = inferred or [DockingProgram.VINA.value]

    # Collect per-engine best pose scores and affinities
    raw_scores_by_engine: dict[str, dict[str, float]] = {e: {} for e in eng_names}
    raw_aff_by_engine: dict[str, dict[str, float]] = {e: {} for e in eng_names}
    higher_is_better_by_engine: dict[str, bool] = {}

    for eng in eng_names:
        uses_cnn = False
        for lig in ligands:
            best = lig.best_pose_for_engine(eng)
            if best is None:
                continue
            raw_aff_by_engine[eng][lig.id] = float(best.affinity_kcal)
            if eng == DockingProgram.GNINA.value and best.cnn_score is not None:
                uses_cnn = True
        higher_is_better_by_engine[eng] = uses_cnn

        for lig in ligands:
            best = lig.best_pose_for_engine(eng)
            if best is None:
                continue
            if uses_cnn and best.cnn_score is not None:
                raw_scores_by_engine[eng][lig.id] = float(best.cnn_score)
            else:
                raw_scores_by_engine[eng][lig.id] = float(best.affinity_kcal)

    # Single-engine fallback if poses were stored only on ligand.target_poses
    if len(eng_names) == 1 and not raw_scores_by_engine[eng_names[0]]:
        only = eng_names[0]
        uses_cnn = any(
            lig.best_target_pose is not None and lig.best_target_pose.cnn_score is not None
            for lig in ligands
        )
        higher_is_better_by_engine[only] = uses_cnn
        for lig in ligands:
            best = lig.best_target_pose
            if best is None:
                continue
            raw_aff_by_engine[only][lig.id] = float(best.affinity_kcal)
            if uses_cnn and best.cnn_score is not None:
                raw_scores_by_engine[only][lig.id] = float(best.cnn_score)
            else:
                raw_scores_by_engine[only][lig.id] = float(best.affinity_kcal)

    # Per-engine tie-averaged ranks & z-scores
    ranks_by_engine: dict[str, dict[str, float]] = {}
    zscores_by_engine: dict[str, dict[str, float]] = {}
    for eng in eng_names:
        vals = raw_scores_by_engine[eng]
        hib = higher_is_better_by_engine[eng]
        ranks_by_engine[eng] = _tie_averaged_ranks(vals, higher_is_better=hib)
        if vals:
            oriented = {lid: (v if hib else -v) for lid, v in vals.items()}
            mean_v = sum(oriented.values()) / len(oriented)
            var = sum((v - mean_v) ** 2 for v in oriented.values()) / len(oriented)
            std = math.sqrt(var)
            if std < 1e-9:
                zscores_by_engine[eng] = {lid: 0.0 for lid in oriented}
            else:
                zscores_by_engine[eng] = {lid: (v - mean_v) / std for lid, v in oriented.items()}
        else:
            zscores_by_engine[eng] = {}

    ranked_ids = {lid for eng in eng_names for lid in raw_scores_by_engine[eng]}
    n_ranked = max(1, len(ranked_ids))
    num_engines = len(eng_names)
    sigma = float(ecr_sigma) if ecr_sigma >= 1.0 else max(2.0, float(ecr_sigma) * n_ranked)

    results: list[ConsensusLigandResult] = []
    for lig in ligands:
        eng_scores: dict[str, float] = {}
        eng_affs: dict[str, float] = {}
        eng_ranks_int: dict[str, int] = {}
        for eng in eng_names:
            if lig.id in raw_scores_by_engine[eng]:
                eng_scores[eng] = raw_scores_by_engine[eng][lig.id]
            if lig.id in raw_aff_by_engine[eng]:
                eng_affs[eng] = raw_aff_by_engine[eng][lig.id]
            if lig.id in ranks_by_engine[eng]:
                eng_ranks_int[eng] = int(round(ranks_by_engine[eng][lig.id]))

        completed = len(eng_scores)
        c_score: float | None
        if completed == 0:
            c_score = None
        elif norm_method == "ecr":
            total_ecr = sum(
                (1.0 / sigma) * math.exp(-ranks_by_engine[eng][lig.id] / sigma)
                for eng in eng_names
                if lig.id in ranks_by_engine[eng]
            )
            c_score = round(total_ecr / num_engines, 6)
        elif norm_method == "mean_rank":
            total_r = sum(
                ranks_by_engine[eng].get(lig.id, float(n_ranked + 1))
                for eng in eng_names
            )
            c_score = round(total_r / num_engines, 3)
        else:  # zscore
            zs = [zscores_by_engine[eng][lig.id] for eng in eng_names if lig.id in zscores_by_engine[eng]]
            c_score = round(sum(zs) / len(zs), 4) if zs else None

        if compute_pose_rmsd:
            pose_rmsd, pairwise = compute_cross_engine_pose_rmsd(lig, eng_names)
        else:
            prev_rmsd = lig.consensus_metrics.get("pose_agreement_rmsd") if lig.consensus_metrics else None
            pose_rmsd = float(prev_rmsd) if prev_rmsd is not None else None
            pairwise = dict((lig.consensus_metrics or {}).get("pairwise_rmsds") or {})

        high_agree = pose_rmsd is not None and pose_rmsd <= float(pose_rmsd_cutoff)

        mean_aff: float | None = None
        if eng_affs:
            mean_aff = sum(eng_affs.values()) / len(eng_affs)
        elif lig.best_target_pose is not None:
            mean_aff = float(lig.best_target_pose.affinity_kcal)

        eff = (
            compute_efficiency_indices(mean_aff, lig.descriptors)
            if mean_aff is not None
            else {"pki": None, "le": None, "lle": None, "bei": None, "sei": None}
        )

        results.append(
            ConsensusLigandResult(
                ligand_id=lig.id,
                ligand_name=lig.name,
                consensus_rank=0,
                consensus_score=c_score,
                method=norm_method,
                engine_scores=eng_scores,
                engine_affinities=eng_affs,
                engine_ranks=eng_ranks_int,
                engines_completed=completed,
                pose_agreement_rmsd=pose_rmsd,
                pairwise_rmsds=pairwise,
                high_pose_agreement=high_agree,
                high_confidence=high_agree,
                parent_id=lig.effective_parent_id,
                state_label=lig.state_label,
                metric_basis="computational",
                pki=eff["pki"],
                le=eff["le"],
                lle=eff["lle"],
                bei=eff["bei"],
                sei=eff["sei"],
            )
        )

    def _sort_key(res: ConsensusLigandResult):
        has_score = 0 if res.consensus_score is not None else 1
        if res.consensus_score is None:
            return (has_score, 0.0, res.ligand_id)
        if norm_method == "mean_rank":
            return (has_score, res.consensus_score, res.ligand_id)
        return (has_score, -res.consensus_score, res.ligand_id)

    results.sort(key=_sort_key)
    by_id = {lig.id: lig for lig in ligands}
    for rank, res in enumerate(results, start=1):
        res.consensus_rank = rank
        lig = by_id.get(res.ligand_id)
        if lig is not None:
            lig.consensus_metrics = {
                "rank": res.consensus_rank,
                "score": res.consensus_score,
                "method": res.method,
                "engine_scores": dict(res.engine_scores),
                "engine_affinities": dict(res.engine_affinities),
                "engine_ranks": dict(res.engine_ranks),
                "engines_completed": res.engines_completed,
                "pose_agreement_rmsd": res.pose_agreement_rmsd,
                "pairwise_rmsds": dict(res.pairwise_rmsds),
                "high_pose_agreement": res.high_pose_agreement,
                "high_confidence": res.high_pose_agreement,
                "metric_basis": "computational",
                "parent_id": lig.effective_parent_id,
                "state_label": lig.state_label,
                "pki": res.pki,
                "le": res.le,
                "lle": res.lle,
                "bei": res.bei,
                "sei": res.sei,
            }

    return results
