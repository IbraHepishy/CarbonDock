"""Core domain models for CarbonDock (single and multi-ligand batch docking)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from pathlib import Path
from typing import Any


GAS_CONSTANT_KCAL = 0.001987207  # kcal / (mol * K)
DEFAULT_TEMPERATURE_K = 298.15


class DockingProgram(str, Enum):
    VINA = "AutoDock Vina"
    AD4 = "AutoDock4"
    AD4ZN = "AutoDockZn"
    SMINA = "Smina"
    GNINA = "GNINA"


class DockingMode(str, Enum):
    SIMPLE = "simple"
    OFF_TARGET = "off_target"
    SCORING = "scoring"
    BATCH = "batch"


class BoxMode(str, Enum):
    AUTOMATIC = "automatic"
    RESIDUES = "residues"
    HETERO = "hetero"
    CUSTOM = "custom"


class LigandStatus(str, Enum):
    PENDING = "pending"
    PREPARING = "preparing"
    READY = "ready"
    DOCKING = "docking"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


def format_ki(ki_molar: float) -> tuple[float, str]:
    """Convert Ki in Molar to a human-readable value and unit (M, mM, uM, nM)."""
    if ki_molar <= 0:
        return ki_molar, "-"
    if ki_molar >= 0.1:
        if ki_molar < 1.0:
            return ki_molar, "M"
        return ki_molar, "-"
    # Scale to M, mM, uM, nM
    if ki_molar >= 1e-2:
        return ki_molar, "M"
    if ki_molar >= 1e-5:
        return ki_molar * 1e3, "mM"
    if ki_molar >= 1e-7:
        return ki_molar * 1e6, "uM"
    if ki_molar >= 1e-11:
        return ki_molar * 1e9, "nM"
    return ki_molar, "-"


def compute_ki_and_le(
    affinity_kcal: float,
    heavy_atoms: int,
    temperature: float = DEFAULT_TEMPERATURE_K,
) -> tuple[float, str, float | None]:
    """Compute estimated Ki (value, unit) and Ligand Efficiency from binding affinity."""
    ki_molar = math.exp(float(affinity_kcal) / (GAS_CONSTANT_KCAL * temperature))
    ki_val, ki_unit = format_ki(ki_molar)
    le = (float(affinity_kcal) / heavy_atoms) if heavy_atoms > 0 else None
    return ki_val, ki_unit, le


def compute_score_gap(
    target_score: float,
    offtarget_score: float,
) -> float:
    """Compute computational score gap (offtarget - target) in kcal/mol.

    Positive values indicate a more favorable score on the target than on the
    off-target. This is a computational ranking difference, NOT an experimental
    thermodynamic ddG.
    """
    return round(float(offtarget_score) - float(target_score), 3)


def compute_selectivity(
    target_affinity: float,
    offtarget_affinity: float,
    temperature: float = 298.0,
) -> float:
    """Approximate score-derived ratio exp((dG_offtarget - dG_target) / RT).

    Retained for backward compatibility; this is a score transform, not an
    experimental thermodynamic selectivity measurement.
    """
    return math.exp((offtarget_affinity - target_affinity) / (GAS_CONSTANT_KCAL * temperature))


@dataclass
class DockingBox:
    mode: BoxMode = BoxMode.AUTOMATIC
    center: tuple[float, float, float] | None = None
    size: tuple[float, float, float] | None = None
    spacing: float = 0.375
    selection: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.mode, BoxMode):
            self.mode = BoxMode(self.mode)


@dataclass
class Receptor:
    name: str
    source_path: Path
    prepared_pdb: Path | None = None
    prepared_pdbqt: Path | None = None
    pqr_path: Path | None = None
    tz_pdbqt: Path | None = None
    het_residues: list[tuple[str, str]] = field(default_factory=list)
    zn_atoms: list[tuple[str, str, float]] = field(default_factory=list)
    metals: list[tuple[str, str, float]] = field(default_factory=list)
    custom_metal_charges: dict[str, float] = field(default_factory=dict)
    keep_metals: bool = False
    needs_preparation: bool = True
    selected_chains: list[str] = field(default_factory=list)
    kept_cofactors: list[str] = field(default_factory=list)
    kept_metals: list[str] = field(default_factory=list)
    metal_selection_explicit: bool = False
    keep_waters: bool = False
    water_distance_cutoff: float = 4.5
    water_reference_selection: str = ""
    health_warnings: list[str] = field(default_factory=list)
    titration_log: dict[str, Any] = field(default_factory=dict)


@dataclass
class LigandDescriptors:
    heavy_atoms: int = 0
    radius_of_gyration: float = 0.0
    mw: float | None = None
    logp: float | None = None
    hbd: int | None = None
    hba: int | None = None
    tpsa: float | None = None
    rot_bonds: int | None = None
    lipinski_violations: int | None = None
    qed: float | None = None
    fsp3: float | None = None
    pains_alerts: list[str] = field(default_factory=list)
    brenk_alerts: list[str] = field(default_factory=list)
    unspecified_chiral_centers: int = 0
    tanimoto_ref: float | None = None


@dataclass
class PoseResult:
    pose_id: int
    affinity_kcal: float
    estimated_ki: float | None = None
    ki_unit: str = "-"
    ligand_efficiency: float | None = None
    rmsd_lb: float | None = None
    rmsd_ub: float | None = None
    ref_rmsd: float | None = None
    pdb_path: Path | None = None
    sdf_path: Path | None = None
    bond_order_preserved: bool = False
    plip_report_path: Path | None = None
    cnn_score: float | None = None
    cnn_affinity: float | None = None
    cnn_vs: float | None = None
    intramol_kcal: float | None = None
    engine: str = ""
    audit: dict[str, Any] = field(default_factory=dict)
    prolif_summary: dict[str, Any] = field(default_factory=dict)
    prolif_reconciliation: dict[str, Any] = field(default_factory=dict)


def sort_poses(poses: list[PoseResult]) -> list[PoseResult]:
    """Return poses ordered by GNINA CNN pose score (desc) when available, else affinity (asc)."""
    if any(p.cnn_score is not None for p in poses):
        return sorted(
            poses,
            key=lambda p: (-(p.cnn_score if p.cnn_score is not None else -1.0), p.affinity_kcal, p.pose_id),
        )
    return sorted(poses, key=lambda p: (p.affinity_kcal, p.pose_id))


def rank_ligands(ligands: list[LigandItem]) -> list[LigandItem]:
    """Return ligands ranked by best CNN pose score (desc) when present, else best affinity (asc).

    Undocked or failed ligands (without a best_target_pose) are always placed last.
    """
    has_cnn = any(
        lig.best_target_pose is not None and lig.best_target_pose.cnn_score is not None
        for lig in ligands
    )
    if has_cnn:
        return sorted(
            ligands,
            key=lambda lig: (
                0 if lig.best_target_pose is not None else 1,
                -(
                    lig.best_target_pose.cnn_score
                    if (lig.best_target_pose is not None and lig.best_target_pose.cnn_score is not None)
                    else -1.0
                ),
                lig.best_target_pose.affinity_kcal if lig.best_target_pose is not None else float("inf"),
                lig.id,
            ),
        )
    return sorted(
        ligands,
        key=lambda lig: (
            0 if lig.best_target_pose is not None else 1,
            lig.best_target_pose.affinity_kcal if lig.best_target_pose is not None else float("inf"),
            lig.id,
        ),
    )


@dataclass
class LigandItem:
    id: str
    name: str
    source_path: Path
    format: str
    smiles: str | None = None
    status: LigandStatus = LigandStatus.PENDING
    error: str | None = None
    needs_preparation: bool = True
    prepared_pdb: Path | None = None
    prepared_sdf: Path | None = None
    prepared_pdbqt: Path | None = None
    protonation_backend: str = ""
    prep_backend: str = ""
    prep_note: str = ""
    parent_id: str = ""
    inchikey: str = ""
    original_smiles: str = ""
    standardized_smiles: str = ""
    state_label: str = ""
    state_id: str = ""
    conformer_id: str = ""
    atom_map_id: str = ""
    descriptors: LigandDescriptors = field(default_factory=LigandDescriptors)
    target_poses: list[PoseResult] = field(default_factory=list)
    offtarget_poses: list[PoseResult] = field(default_factory=list)
    plip_summary: dict[str, Any] = field(default_factory=dict)
    engine_poses: dict[str, list[PoseResult]] = field(default_factory=dict)
    offtarget_engine_poses: dict[str, list[PoseResult]] = field(default_factory=dict)
    engine_statuses: dict[str, str] = field(default_factory=dict)
    engine_errors: dict[str, str] = field(default_factory=dict)
    consensus_metrics: dict[str, Any] = field(default_factory=dict)
    admet_profile: dict[str, Any] = field(default_factory=dict)
    experimental_assay: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.status, LigandStatus):
            self.status = LigandStatus(self.status)

    @property
    def effective_parent_id(self) -> str:
        """Return parent compound ID (falls back to this item's own ID)."""
        return self.parent_id or self.id

    @property
    def best_target_pose(self) -> PoseResult | None:
        if not self.target_poses:
            return None
        return sort_poses(self.target_poses)[0]

    @property
    def best_offtarget_pose(self) -> PoseResult | None:
        if not self.offtarget_poses:
            return None
        return sort_poses(self.offtarget_poses)[0]

    def poses_for_engine(self, engine_key: str | None = None) -> list[PoseResult]:
        """Return target poses for a given engine key (or default target_poses)."""
        if not engine_key:
            return list(self.target_poses)
        if engine_key in self.engine_poses:
            return list(self.engine_poses[engine_key])
        if self.target_poses and all(p.engine == engine_key for p in self.target_poses):
            return list(self.target_poses)
        return []

    def best_pose_for_engine(self, engine_key: str | None = None) -> PoseResult | None:
        """Return the highest-ranked pose for a specific engine key."""
        poses = self.poses_for_engine(engine_key)
        if not poses:
            return None
        return sort_poses(poses)[0]


@dataclass
class Project:
    name: str = "Project_Docking"
    location: Path = field(default_factory=Path.cwd)
    program: DockingProgram = DockingProgram.VINA
    mode: DockingMode = DockingMode.SIMPLE
    ph: float = 7.4
    para_file: Path | None = None
    reference_ligand: Path | None = None
    reference_ligand_selection: str = ""
    target: Receptor | None = None
    offtarget: Receptor | None = None
    ligands: list[LigandItem] = field(default_factory=list)
    target_box: DockingBox = field(default_factory=DockingBox)
    offtarget_box: DockingBox = field(default_factory=DockingBox)
    spacing_autoligand: float = 1.0
    spacing_autodock: float = 0.375
    used_tools: list[str] = field(default_factory=list)
    selected_engines: list[DockingProgram] = field(default_factory=list)
    consensus_method: str = "ecr"
    step_settings: dict[str, Any] = field(default_factory=dict)
    parameter_provenance: dict[str, Any] = field(default_factory=dict)
    autopilot_log: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.program, DockingProgram):
            self.program = DockingProgram(self.program)
        if not isinstance(self.mode, DockingMode):
            self.mode = DockingMode(self.mode)
        coerced_engines: list[DockingProgram] = []
        for eng in self.selected_engines:
            e = eng if isinstance(eng, DockingProgram) else DockingProgram(eng)
            if e not in coerced_engines:
                coerced_engines.append(e)
        self.selected_engines = coerced_engines
        if self.selected_engines:
            self.program = self.selected_engines[0]

    def effective_engines(self) -> list[DockingProgram]:
        """Return deduplicated list of selected engines, falling back to [self.program]."""
        raw = self.selected_engines if self.selected_engines else [self.program]
        coerced: list[DockingProgram] = []
        for item in raw:
            eng = item if isinstance(item, DockingProgram) else DockingProgram(item)
            if eng not in coerced:
                coerced.append(eng)
        return coerced

    @property
    def is_consensus(self) -> bool:
        """True when two or more docking engines are selected."""
        return len(self.effective_engines()) >= 2

    @property
    def work_dir(self) -> Path:
        return Path(self.location) / self.name

    @property
    def input_dir(self) -> Path:
        return self.work_dir / "input"

    @property
    def receptors_dir(self) -> Path:
        return self.input_dir / "receptors"

    @property
    def ligands_dir(self) -> Path:
        return self.input_dir / "ligands"

    @property
    def results_dir(self) -> Path:
        return self.work_dir / "results"

    @property
    def manifest_path(self) -> Path:
        return self.work_dir / "project.carbondock.json"

    @property
    def db_path(self) -> Path:
        return self.work_dir / f"{self.name}.cdock"

    @property
    def log_path(self) -> Path:
        return self.work_dir / f"{self.name}.log"

    def ligand_input_dir(self, lig_id: str) -> Path:
        return self.ligands_dir / lig_id

    def ligand_results_dir(self, lig_id: str) -> Path:
        return self.results_dir / lig_id

    def add_ligand(self, item: LigandItem) -> LigandItem:
        if any(existing.id == item.id for existing in self.ligands):
            raise ValueError(f"Duplicate ligand id: {item.id}")
        self.ligands.append(item)
        return item

    def get_ligand(self, lig_id: str) -> LigandItem | None:
        for item in self.ligands:
            if item.id == lig_id:
                return item
        return None

    def record_tool(self, tool_key: str) -> None:
        """Record an external tool or Python library used during this project."""
        clean = (tool_key or "").strip()
        if clean and clean not in self.used_tools:
            self.used_tools.append(clean)
