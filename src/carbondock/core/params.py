"""Declarative Parameter Registry & per-project override provenance tracking."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from carbondock.core.config import CarbonDockConfig


VALID_PARAM_SOURCES = frozenset({"autopilot", "project_default", "user_override", "imported_workflow"})


@dataclass(frozen=True)
class ParameterSpec:
    """Metadata describing a single scientific or workflow parameter."""

    key: str
    data_type: str  # "float" | "int" | "str" | "bool" | "list[str]"
    default_value: Any
    unit: str = ""
    basic_visibility: bool = False
    advanced_visibility: bool = True
    auto_policy: str = "fixed_default"
    validation_rule: str = ""
    dependencies: tuple[str, ...] = ()
    rationale_template: str = ""
    source_of_default: str = "CarbonDock optimal default"


@dataclass
class ResolvedParameter:
    """Resolved value for a parameter alongside where that value originated."""

    key: str
    value: Any
    source: str = "project_default"  # "autopilot" | "project_default" | "user_override" | "imported_workflow"
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PARAMETER_REGISTRY: dict[str, ParameterSpec] = {
    "project.ph": ParameterSpec(
        key="project.ph",
        data_type="float",
        default_value=7.4,
        unit="pH",
        basic_visibility=True,
        advanced_visibility=True,
        auto_policy="physiological_ph",
        validation_rule="0.0<=x<=14.0",
        rationale_template="Target ionization pH set to {value}.",
        source_of_default="Physiological pH 7.4",
    ),
    "pdb2pqr.forcefield": ParameterSpec(
        key="pdb2pqr.forcefield",
        data_type="str",
        default_value="AMBER",
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="fixed_default",
        validation_rule="enum:AMBER,CHARMM,PARSE,PEOEPB,SWANSON,TYL06",
        rationale_template="Receptor titration force field: {value}.",
        source_of_default="PDB2PQR recommended default",
    ),
    "receptor.selected_chains": ParameterSpec(
        key="receptor.selected_chains",
        data_type="list[str]",
        default_value=[],
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="keep_all_unless_focused",
        rationale_template="Selected receptor chain(s): {value}.",
        source_of_default="All chains retained by default",
    ),
    "receptor.keep_waters": ParameterSpec(
        key="receptor.keep_waters",
        data_type="bool",
        default_value=False,
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="strip_waters_by_default",
        rationale_template="Crystallographic water retention: {value}.",
        source_of_default="Standard dry-receptor docking baseline",
    ),
    "receptor.water_distance_cutoff": ParameterSpec(
        key="receptor.water_distance_cutoff",
        data_type="float",
        default_value=4.5,
        unit="Å",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="fixed_default",
        validation_rule="1.0<=x<=10.0",
        dependencies=("receptor.keep_waters",),
        rationale_template="Water retention cutoff set to {value} Å.",
        source_of_default="First-shell bridging water cutoff",
    ),
    "protonation.program": ParameterSpec(
        key="protonation.program",
        data_type="str",
        default_value="auto",
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="prefer_dimorphite_dl",
        validation_rule="enum:auto,dimorphite_dl,obabel",
        rationale_template="Ligand protonation backend: {value}.",
        source_of_default="Uses Dimorphite-DL when installed, else Open Babel",
    ),
    "protonation.enumerate_undefined_stereo": ParameterSpec(
        key="protonation.enumerate_undefined_stereo",
        data_type="bool",
        default_value=False,
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="warn_only_opt_in",
        rationale_template="Undefined stereoisomer enumeration: {value}.",
        source_of_default="Off by default with warning badge",
    ),
    "box.pocket_backend": ParameterSpec(
        key="box.pocket_backend",
        data_type="str",
        default_value="auto",
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="prefer_consensus_pockets",
        validation_rule="enum:auto,consensus,pykvfinder,fpocket,p2rank,builtin",
        rationale_template="Pocket detection backend: {value}.",
        source_of_default="Consensus (pyKVFinder + fpocket) when both available",
    ),
    "docking.engines": ParameterSpec(
        key="docking.engines",
        data_type="list[str]",
        default_value=["AutoDock Vina"],
        unit="",
        basic_visibility=True,
        advanced_visibility=True,
        auto_policy="consensus_when_multi_engine",
        rationale_template="Docking engine(s): {value}.",
        source_of_default="AutoDock Vina baseline",
    ),
    "docking.exhaustiveness": ParameterSpec(
        key="docking.exhaustiveness",
        data_type="int",
        default_value=8,
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="preset_scaled",
        validation_rule="1<=x<=64",
        rationale_template="Search exhaustiveness set to {value}.",
        source_of_default="Vina balanced default (8)",
    ),
    "docking.num_poses": ParameterSpec(
        key="docking.num_poses",
        data_type="int",
        default_value=9,
        unit="poses",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="preset_scaled",
        validation_rule="1<=x<=50",
        rationale_template="Maximum saved poses per ligand: {value}.",
        source_of_default="Standard top-9 pose sampling",
    ),
    "docking.seed": ParameterSpec(
        key="docking.seed",
        data_type="int",
        default_value=42,
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="fixed_reproducible",
        validation_rule="0<=x<=2147483647",
        rationale_template="Random seed fixed to {value} for reproducibility.",
        source_of_default="Deterministic seed 42",
    ),
    "gnina.cnn_model": ParameterSpec(
        key="gnina.cnn_model",
        data_type="str",
        default_value="default",
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="fixed_default",
        validation_rule="enum:default,fast,crossdock_default2018,dense",
        rationale_template="GNINA CNN model: {value}.",
        source_of_default="GNINA default ensemble",
    ),
    "consensus.method": ParameterSpec(
        key="consensus.method",
        data_type="str",
        default_value="ecr",
        unit="",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="fixed_default",
        validation_rule="enum:ecr,mean_rank,zscore",
        rationale_template="Consensus ranking method: {value}.",
        source_of_default="Exponential Consensus Rank (ECR)",
    ),
    "consensus.pose_rmsd_cutoff": ParameterSpec(
        key="consensus.pose_rmsd_cutoff",
        data_type="float",
        default_value=2.0,
        unit="Å",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="fixed_default",
        validation_rule="0.5<=x<=5.0",
        rationale_template="Pose agreement / Redock Gate RMSD cutoff: {value} Å.",
        source_of_default="Standard 2.0 Å heavy-atom redocking threshold",
    ),
    "docking.use_cache": ParameterSpec(
        key="docking.use_cache",
        data_type="bool",
        default_value=True,
        unit="",
        basic_visibility=True,
        advanced_visibility=True,
        auto_policy="enabled_by_default",
        rationale_template="SHA-256 docking cache enabled: {value}.",
        source_of_default="Deterministic cache reuse",
    ),
    "plip.top_n_poses": ParameterSpec(
        key="plip.top_n_poses",
        data_type="int",
        default_value=3,
        unit="poses",
        basic_visibility=False,
        advanced_visibility=True,
        auto_policy="preset_scaled",
        validation_rule="1<=x<=50",
        rationale_template="Auto-PLIP inspects top {value} pose(s) per ligand.",
        source_of_default="Balanced interaction profiling depth",
    ),
    "audit.qc_policy": ParameterSpec(
        key="audit.qc_policy",
        data_type="str",
        default_value="flag",
        unit="",
        basic_visibility=True,
        advanced_visibility=True,
        auto_policy="flag_transparently",
        validation_rule="enum:flag,exclude",
        rationale_template="Pose QC policy set to '{value}'.",
        source_of_default="Flag failed poses transparently without silent deletion",
    ),
}


def validate_parameter_value(key: str, value: Any) -> tuple[bool, str | None]:
    """Validate a parameter value against its declarative rule in PARAMETER_REGISTRY."""
    spec = PARAMETER_REGISTRY.get(key)
    if spec is None:
        return True, None
    rule = (spec.validation_rule or "").strip()
    if not rule:
        return True, None
    if rule.startswith("enum:"):
        allowed = [tok.strip() for tok in rule[5:].split(",") if tok.strip()]
        if str(value) not in allowed:
            return False, f"{key}: '{value}' must be one of {', '.join(allowed)}"
        return True, None
    if "<=x<=" in rule:
        lo_s, hi_s = rule.split("<=x<=", 1)
        try:
            num = float(value)
            lo, hi = float(lo_s), float(hi_s)
        except (TypeError, ValueError):
            return False, f"{key}: expected numeric value, got {value!r}"
        if not (lo <= num <= hi):
            return False, f"{key}: {num} is outside allowed range [{lo}, {hi}]"
        return True, None
    return True, None


def _defaults_from_config(cfg: CarbonDockConfig) -> dict[str, Any]:
    return {
        "project.ph": cfg.project.default_ph,
        "pdb2pqr.forcefield": cfg.pdb2pqr.forcefield,
        "receptor.selected_chains": [],
        "receptor.keep_waters": cfg.receptor_prep.keep_waters,
        "receptor.water_distance_cutoff": cfg.receptor_prep.water_distance_cutoff,
        "protonation.program": cfg.protonation.program,
        "protonation.enumerate_undefined_stereo": cfg.protonation.enumerate_undefined_stereo,
        "box.pocket_backend": cfg.box.default_pocket_backend,
        "docking.engines": ["AutoDock Vina"],
        "docking.exhaustiveness": cfg.vina.exhaustiveness,
        "docking.num_poses": cfg.vina.num_poses,
        "docking.seed": cfg.vina.seed if cfg.vina.seed is not None else 0,
        "gnina.cnn_model": cfg.gnina.cnn_model,
        "consensus.method": cfg.consensus.method,
        "consensus.pose_rmsd_cutoff": cfg.consensus.pose_rmsd_cutoff,
        "docking.use_cache": True,
        "plip.top_n_poses": cfg.plip.top_n_poses,
        "audit.qc_policy": "flag",
    }


@dataclass
class ParameterTracker:
    """Resolved parameter map with origin tracking for Basic/Advanced parity."""

    resolved: dict[str, ResolvedParameter] = field(default_factory=dict)

    @classmethod
    def resolve(
        cls,
        config: CarbonDockConfig | None = None,
        *,
        overrides: dict[str, Any] | None = None,
        autopilot_updates: dict[str, tuple[Any, str]] | None = None,
        imported: bool = False,
    ) -> ParameterTracker:
        cfg = config or CarbonDockConfig()
        base = _defaults_from_config(cfg)
        resolved: dict[str, ResolvedParameter] = {}
        for key, spec in PARAMETER_REGISTRY.items():
            val = base.get(key, spec.default_value)
            rationale = spec.rationale_template.format(value=val) if spec.rationale_template else spec.source_of_default
            resolved[key] = ResolvedParameter(
                key=key,
                value=val,
                source="imported_workflow" if imported else "project_default",
                rationale=rationale,
            )
        if autopilot_updates:
            for key, (val, note) in autopilot_updates.items():
                ok, err = validate_parameter_value(key, val)
                if not ok:
                    raise ValueError(err)
                resolved[key] = ResolvedParameter(
                    key=key,
                    value=val,
                    source="autopilot",
                    rationale=note,
                )
        if overrides:
            src = "imported_workflow" if imported else "user_override"
            for key, val in overrides.items():
                ok, err = validate_parameter_value(key, val)
                if not ok:
                    raise ValueError(err)
                spec = PARAMETER_REGISTRY.get(key)
                rat = spec.rationale_template.format(value=val) if (spec and spec.rationale_template) else f"Custom override: {val}"
                resolved[key] = ResolvedParameter(key=key, value=val, source=src, rationale=rat)
        return cls(resolved=resolved)

    def get(self, key: str, default: Any = None) -> Any:
        entry = self.resolved.get(key)
        return entry.value if entry is not None else default

    def set_override(self, key: str, value: Any, *, source: str = "user_override", rationale: str = "") -> None:
        if source not in VALID_PARAM_SOURCES:
            raise ValueError(f"Invalid parameter source: {source!r}")
        ok, err = validate_parameter_value(key, value)
        if not ok:
            raise ValueError(err)
        spec = PARAMETER_REGISTRY.get(key)
        rat = rationale or (spec.rationale_template.format(value=value) if (spec and spec.rationale_template) else "")
        self.resolved[key] = ResolvedParameter(key=key, value=value, source=source, rationale=rat)

    def advanced_overrides(self) -> dict[str, ResolvedParameter]:
        """Return user-overridden parameters that are hidden in Basic Autopilot mode."""
        out: dict[str, ResolvedParameter] = {}
        for key, entry in self.resolved.items():
            if entry.source != "user_override":
                continue
            spec = PARAMETER_REGISTRY.get(key)
            if spec is None or not spec.basic_visibility:
                out[key] = entry
        return out

    def has_advanced_overrides(self) -> bool:
        return bool(self.advanced_overrides())

    def to_dict(self) -> dict[str, Any]:
        return {k: v.to_dict() for k, v in self.resolved.items()}

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> ParameterTracker:
        if not isinstance(raw, dict):
            return cls()
        resolved: dict[str, ResolvedParameter] = {}
        for key, payload in raw.items():
            if not isinstance(payload, dict):
                continue
            src = str(payload.get("source", "project_default"))
            if src not in VALID_PARAM_SOURCES:
                src = "project_default"
            resolved[str(key)] = ResolvedParameter(
                key=str(key),
                value=payload.get("value"),
                source=src,
                rationale=str(payload.get("rationale", "")),
            )
        return cls(resolved=resolved)
