"""Cross-platform configuration management for CarbonDock."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import json
import os
from pathlib import Path
import sys
from typing import Any, TypeVar


_DC = TypeVar("_DC")


def _filter_dataclass_kwargs(cls: type[_DC], raw: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    allowed = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return {k: v for k, v in raw.items() if k in allowed}


def _default_cpu_count() -> int:
    count = os.cpu_count() or 1
    return min(8, max(1, count))


def get_default_config_path() -> Path:
    """Return the cross-platform user configuration file path."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "CarbonDock" / "config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CarbonDock" / "config.json"
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else (Path.home() / ".config")
    return base / "carbondock" / "config.json"


@dataclass
class ProjectDefaultsConfig:
    default_ph: float = 7.4
    default_mode: str = "batch"  # "batch" | "simple" | "offtarget" | "scoring"
    rename_on_collision: bool = True
    default_directory: str = ""


@dataclass
class BoxDefaultsConfig:
    spacing_autodock: float = 0.375
    default_pocket_backend: str = "auto"  # "auto" | "consensus" | "pykvfinder" | "fpocket" | "p2rank" | "builtin"
    default_box_size: float = 22.0


@dataclass
class MedChemFilterConfig:
    max_mw: float = 500.0
    max_logp: float = 5.0
    max_hbd: int = 5
    max_hba: int = 10
    max_rot_bonds: int = 10
    max_heavy_atoms: int = 100
    min_qed: float = 0.0
    min_fsp3: float = 0.0
    exclude_pains: bool = False
    exclude_brenk: bool = False


@dataclass
class PDB2PQRConfig:
    forcefield: str = "AMBER"


@dataclass
class VinaConfig:
    cpu: int = field(default_factory=_default_cpu_count)
    exhaustiveness: int = 8
    num_poses: int = 9
    scoring: str = "vina"
    seed: int | None = 42


@dataclass
class AD4Config:
    cpu: int = field(default_factory=_default_cpu_count)
    ga_num_eval: int = 2500000
    ga_run: int = 20
    rmstol: float = 2.0
    seed: int | None = 42


@dataclass
class ProtonationConfig:
    enabled: bool = True
    program: str = "auto"  # "auto" | "dimorphite_dl" | "obabel"
    strip_salts: bool = True
    standardize_tautomers: bool = True
    enumerate_undefined_stereo: bool = False
    max_stereoisomers: int = 4


@dataclass
class ReceptorPrepConfig:
    keep_cofactors_by_default: bool = True
    keep_metals_by_default: bool = False
    keep_waters: bool = False
    water_distance_cutoff: float = 4.5


@dataclass
class SminaConfig:
    cpu: int = field(default_factory=_default_cpu_count)
    exhaustiveness: int = 8
    num_poses: int = 9
    scoring: str = "vinardo"
    seed: int | None = 42


@dataclass
class GninaConfig:
    cpu: int = field(default_factory=_default_cpu_count)
    exhaustiveness: int = 8
    num_poses: int = 9
    scoring: str = "default"
    cnn_scoring: str = "rescore"
    cnn_model: str = "default"
    no_gpu: bool = False
    seed: int | None = 42


@dataclass
class ConsensusConfig:
    method: str = "ecr"  # "ecr" | "mean_rank" | "zscore"
    ecr_sigma: float = 0.05
    pose_rmsd_cutoff: float = 2.0
    cnn_rescore_pooled: bool = False
    strain_gate_kcal: float = 10.0


@dataclass
class PLIPConfig:
    enabled: bool = True
    generate_xlsx: bool = True
    generate_xml: bool = True
    generate_pse: bool = False
    top_n_poses: int = 1


@dataclass
class ProLIFConfig:
    interaction_preset: str = "default"  # "default" | "extended" | "all"
    vicinity_cutoff: float = 6.0
    count: bool = False
    implicit_hydrogens: bool = False


@dataclass
class ADMETConfig:
    backend: str = "auto"  # "auto" | "admet-ai" | "rdkit"
    use_cache: bool = True
    timeout_s: int = 300
    high_risk_cutoff: float = 0.70
    low_solubility_cutoff: float = -5.0


@dataclass
class BatchConfig:
    max_parallel_ligands: int = 1
    box_sizing: str = "largest_ligand"
    skip_failed: bool = True
    refine_poses: bool = False
    refine_max_disp: float = 0.20
    adaptive_exhaustiveness: bool = False


@dataclass
class LogConfig:
    show_window: bool = True
    level: int = 2


@dataclass
class UIConfig:
    theme: str = "light"  # "light" | "dark"
    ui_mode: str = "basic"  # "basic" | "advanced"
    recent_projects: list[str] = field(default_factory=list)
    animations_enabled: bool = True
    inspector_dock: str = "right"  # "right" | "left" | "bottom" | "float"
    check_updates_on_startup: bool = True
    skipped_update_version: str = ""
    first_run_check_done: bool = False


@dataclass
class CarbonDockConfig:
    project: ProjectDefaultsConfig = field(default_factory=ProjectDefaultsConfig)
    pdb2pqr: PDB2PQRConfig = field(default_factory=PDB2PQRConfig)
    receptor_prep: ReceptorPrepConfig = field(default_factory=ReceptorPrepConfig)
    medchem_filter: MedChemFilterConfig = field(default_factory=MedChemFilterConfig)
    box: BoxDefaultsConfig = field(default_factory=BoxDefaultsConfig)
    vina: VinaConfig = field(default_factory=VinaConfig)
    smina: SminaConfig = field(default_factory=SminaConfig)
    gnina: GninaConfig = field(default_factory=GninaConfig)
    ad4: AD4Config = field(default_factory=AD4Config)
    consensus: ConsensusConfig = field(default_factory=ConsensusConfig)
    protonation: ProtonationConfig = field(default_factory=ProtonationConfig)
    plip: PLIPConfig = field(default_factory=PLIPConfig)
    prolif: ProLIFConfig = field(default_factory=ProLIFConfig)
    admet: ADMETConfig = field(default_factory=ADMETConfig)
    batch: BatchConfig = field(default_factory=BatchConfig)
    log: LogConfig = field(default_factory=LogConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    tool_paths: dict[str, str] = field(default_factory=dict)

    def add_recent_project(self, path: str | Path, max_items: int = 6) -> None:
        """Normalize, deduplicate by project folder, and prepend a project file path to recent_projects."""
        norm_path = Path(path).expanduser().resolve(strict=False)
        normalized = str(norm_path)

        def _proj_key(p_str: str) -> str:
            p = Path(p_str).expanduser().resolve(strict=False)
            if p.name.lower() == "project.carbondock.json" or p.suffix.lower() == ".cdock":
                return str(p.parent)
            return str(p)

        new_key = _proj_key(normalized)
        existing = [p for p in self.ui.recent_projects if p and _proj_key(p) != new_key]
        self.ui.recent_projects = [normalized, *existing][: max(1, max_items)]

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CarbonDockConfig:
        """Construct a CarbonDockConfig from a dictionary, applying defaults for missing keys."""
        raw_tools = data.get("tool_paths") or {}
        tool_paths = {str(k): str(v) for k, v in raw_tools.items() if v}
        raw_ui = data.get("ui") or {}
        theme_val = str(raw_ui.get("theme", "light")).strip().lower()
        theme = "dark" if theme_val == "dark" else "light"
        mode_val = str(raw_ui.get("ui_mode", "basic")).strip().lower()
        ui_mode = "advanced" if mode_val == "advanced" else "basic"
        raw_recent = raw_ui.get("recent_projects") or []
        recent_projects = [str(p) for p in raw_recent if p] if isinstance(raw_recent, list) else []
        anim_val = bool(raw_ui.get("animations_enabled", True))
        dock_raw = str(raw_ui.get("inspector_dock", "right")).strip().lower()
        inspector_dock = dock_raw if dock_raw in {"right", "left", "bottom", "float"} else "right"
        return cls(
            project=ProjectDefaultsConfig(**_filter_dataclass_kwargs(ProjectDefaultsConfig, data.get("project"))),
            pdb2pqr=PDB2PQRConfig(**_filter_dataclass_kwargs(PDB2PQRConfig, data.get("pdb2pqr"))),
            receptor_prep=ReceptorPrepConfig(**_filter_dataclass_kwargs(ReceptorPrepConfig, data.get("receptor_prep"))),
            medchem_filter=MedChemFilterConfig(**_filter_dataclass_kwargs(MedChemFilterConfig, data.get("medchem_filter"))),
            box=BoxDefaultsConfig(**_filter_dataclass_kwargs(BoxDefaultsConfig, data.get("box"))),
            vina=VinaConfig(**_filter_dataclass_kwargs(VinaConfig, data.get("vina"))),
            smina=SminaConfig(**_filter_dataclass_kwargs(SminaConfig, data.get("smina"))),
            gnina=GninaConfig(**_filter_dataclass_kwargs(GninaConfig, data.get("gnina"))),
            ad4=AD4Config(**_filter_dataclass_kwargs(AD4Config, data.get("ad4"))),
            consensus=ConsensusConfig(**_filter_dataclass_kwargs(ConsensusConfig, data.get("consensus"))),
            protonation=ProtonationConfig(**_filter_dataclass_kwargs(ProtonationConfig, data.get("protonation"))),
            plip=PLIPConfig(**_filter_dataclass_kwargs(PLIPConfig, data.get("plip"))),
            prolif=ProLIFConfig(**_filter_dataclass_kwargs(ProLIFConfig, data.get("prolif"))),
            admet=ADMETConfig(**_filter_dataclass_kwargs(ADMETConfig, data.get("admet"))),
            batch=BatchConfig(**_filter_dataclass_kwargs(BatchConfig, data.get("batch"))),
            log=LogConfig(**_filter_dataclass_kwargs(LogConfig, data.get("log"))),
            ui=UIConfig(
                theme=theme,
                ui_mode=ui_mode,
                recent_projects=recent_projects,
                animations_enabled=anim_val,
                inspector_dock=inspector_dock,
                check_updates_on_startup=bool(raw_ui.get("check_updates_on_startup", True)),
                skipped_update_version=str(raw_ui.get("skipped_update_version") or "").strip(),
                first_run_check_done=bool(raw_ui.get("first_run_check_done", False)),
            ),
            tool_paths=tool_paths,
        )

    def save(self, path: Path | str | None = None) -> Path:
        """Persist configuration as JSON and return the target path."""
        target = Path(path) if path is not None else get_default_config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | str | None = None) -> CarbonDockConfig:
        """Load configuration from JSON, returning defaults if the file does not exist."""
        target = Path(path) if path is not None else get_default_config_path()
        if not target.exists():
            return cls()
        data = json.loads(target.read_text(encoding="utf-8"))
        return cls.from_dict(data)
