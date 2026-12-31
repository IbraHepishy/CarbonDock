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


def _spec(
    key: str,
    data_type: str,
    default_value: Any,
    *,
    unit: str = "",
    basic: bool = False,
    policy: str = "fixed_default",
    rule: str = "",
    deps: tuple[str, ...] = (),
    template: str = "",
    source: str = "CarbonDock optimal default",
) -> ParameterSpec:
    return ParameterSpec(
        key=key,
        data_type=data_type,
        default_value=default_value,
        unit=unit,
        basic_visibility=basic,
        advanced_visibility=True,
        auto_policy=policy,
        validation_rule=rule,
        dependencies=deps,
        rationale_template=template,
        source_of_default=source,
    )


PARAMETER_REGISTRY: dict[str, ParameterSpec] = {
    # --- Project defaults ---
    "project.ph": _spec("project.ph", "float", 7.4, unit="pH", basic=True, policy="physiological_ph", rule="0.0<=x<=14.0", template="Target ionization pH set to {value}.", source="Physiological pH 7.4"),
    "project.default_mode": _spec("project.default_mode", "str", "batch", rule="enum:batch,simple,offtarget,scoring", template="Default docking workflow mode: {value}.", source="Batch series docking baseline"),
    "project.rename_on_collision": _spec("project.rename_on_collision", "bool", True, template="Auto-rename project folder on collision: {value}.", source="Prevents overwriting existing studies"),
    # --- Receptor preparation ---
    "pdb2pqr.forcefield": _spec("pdb2pqr.forcefield", "str", "AMBER", rule="enum:AMBER,CHARMM,PARSE,PEOEPB,SWANSON,TYL06", template="Receptor titration force field: {value}.", source="PDB2PQR recommended default"),
    "receptor.selected_chains": _spec("receptor.selected_chains", "list[str]", [], policy="keep_all_unless_focused", template="Selected receptor chain(s): {value}.", source="All chains retained by default"),
    "receptor.keep_cofactors_by_default": _spec("receptor.keep_cofactors_by_default", "bool", True, template="Retain organic cofactors by default: {value}.", source="Preserves catalytically essential cofactors"),
    "receptor.keep_metals_by_default": _spec("receptor.keep_metals_by_default", "bool", False, template="Retain structural metals by default: {value}.", source="Opt-in except catalytic zinc (auto-retained for AD4Zn)"),
    "receptor.keep_waters": _spec("receptor.keep_waters", "bool", False, policy="strip_waters_by_default", template="Crystallographic water retention: {value}.", source="Standard dry-receptor docking baseline"),
    "receptor.water_distance_cutoff": _spec("receptor.water_distance_cutoff", "float", 4.5, unit="Å", rule="1.0<=x<=10.0", deps=("receptor.keep_waters",), template="Water retention cutoff set to {value} Å.", source="First-shell bridging water cutoff"),
    # --- Ligand preparation & protonation ---
    "protonation.enabled": _spec("protonation.enabled", "bool", True, template="Ligand protonation enabled: {value}.", source="Physiological protonation before docking"),
    "protonation.program": _spec("protonation.program", "str", "auto", policy="prefer_dimorphite_dl", rule="enum:auto,dimorphite_dl,obabel", template="Ligand protonation backend: {value}.", source="Uses Dimorphite-DL when installed, else Open Babel"),
    "protonation.strip_salts": _spec("protonation.strip_salts", "bool", True, template="Salt/counter-ion stripping: {value}.", source="Retains largest organic component"),
    "protonation.standardize_tautomers": _spec("protonation.standardize_tautomers", "bool", True, template="Tautomer standardization: {value}.", source="Canonical tautomer before 3D embedding"),
    "protonation.enumerate_undefined_stereo": _spec("protonation.enumerate_undefined_stereo", "bool", False, policy="warn_only_opt_in", template="Undefined stereoisomer enumeration: {value}.", source="Off by default with warning badge"),
    "protonation.max_stereoisomers": _spec("protonation.max_stereoisomers", "int", 4, rule="1<=x<=32", deps=("protonation.enumerate_undefined_stereo",), template="Maximum stereoisomers per ligand: {value}.", source="Limits combinatorial explosion"),
    # --- Medicinal chemistry filters ---
    "medchem.max_mw": _spec("medchem.max_mw", "float", 500.0, unit="Da", rule="50.0<=x<=2000.0", template="Max molecular weight filter: {value} Da.", source="Lipinski Ro5 upper limit"),
    "medchem.max_logp": _spec("medchem.max_logp", "float", 5.0, rule="-5.0<=x<=15.0", template="Max cLogP filter: {value}.", source="Lipinski Ro5 upper limit"),
    "medchem.max_hbd": _spec("medchem.max_hbd", "int", 5, rule="0<=x<=20", template="Max H-bond donors filter: {value}.", source="Lipinski Ro5 upper limit"),
    "medchem.max_hba": _spec("medchem.max_hba", "int", 10, rule="0<=x<=30", template="Max H-bond acceptors filter: {value}.", source="Lipinski Ro5 upper limit"),
    "medchem.max_rot_bonds": _spec("medchem.max_rot_bonds", "int", 10, rule="0<=x<=40", template="Max rotatable bonds filter: {value}.", source="Veber oral bioavailability rule"),
    "medchem.max_heavy_atoms": _spec("medchem.max_heavy_atoms", "int", 100, rule="1<=x<=250", template="Max heavy atoms filter: {value}.", source="Excludes large peptides/polymers"),
    "medchem.min_qed": _spec("medchem.min_qed", "float", 0.0, rule="0.0<=x<=1.0", template="Min QED drug-likeness threshold: {value}.", source="Flag-only (disabled) by default"),
    "medchem.min_fsp3": _spec("medchem.min_fsp3", "float", 0.0, rule="0.0<=x<=1.0", template="Min Fsp3 saturation threshold: {value}.", source="Flag-only (disabled) by default"),
    "medchem.exclude_pains": _spec("medchem.exclude_pains", "bool", False, template="Exclude PAINS alert compounds: {value}.", source="Flag rather than silently drop"),
    "medchem.exclude_brenk": _spec("medchem.exclude_brenk", "bool", False, template="Exclude Brenk alert compounds: {value}.", source="Flag rather than silently drop"),
    # --- Binding pocket & search box ---
    "box.pocket_backend": _spec("box.pocket_backend", "str", "auto", policy="prefer_consensus_pockets", rule="enum:auto,consensus,pykvfinder,fpocket,p2rank,builtin", template="Pocket detection backend: {value}.", source="Consensus (pyKVFinder + fpocket) when both available"),
    "box.spacing_autodock": _spec("box.spacing_autodock", "float", 0.375, unit="Å", rule="0.1<=x<=1.0", template="AutoGrid spacing set to {value} Å.", source="AutoDock4 standard grid spacing"),
    "box.default_box_size": _spec("box.default_box_size", "float", 22.0, unit="Å", rule="6.0<=x<=60.0", template="Default cubic box edge: {value} Å.", source="Typical drug-like orthosteric pocket"),
    # --- Shared docking controls & engines ---
    "docking.engines": _spec("docking.engines", "list[str]", ["AutoDock Vina"], basic=True, policy="consensus_when_multi_engine", template="Docking engine(s): {value}.", source="AutoDock Vina baseline"),
    "docking.exhaustiveness": _spec("docking.exhaustiveness", "int", 8, policy="preset_scaled", rule="1<=x<=64", template="Search exhaustiveness set to {value}.", source="Vina balanced default (8)"),
    "docking.num_poses": _spec("docking.num_poses", "int", 9, unit="poses", policy="preset_scaled", rule="1<=x<=50", template="Maximum saved poses per ligand: {value}.", source="Standard top-9 pose sampling"),
    "docking.seed": _spec("docking.seed", "int", 42, policy="fixed_reproducible", rule="0<=x<=2147483647", template="Random seed fixed to {value} for reproducibility.", source="Deterministic seed 42"),
    "docking.use_cache": _spec("docking.use_cache", "bool", True, basic=True, policy="enabled_by_default", template="SHA-256 docking cache enabled: {value}.", source="Deterministic cache reuse"),
    "vina.cpu": _spec("vina.cpu", "int", 1, rule="1<=x<=256", template="Vina CPU threads: {value}.", source="Capped at min(8, host CPUs) to match exhaustiveness=8 without oversubscription"),
    "vina.scoring": _spec("vina.scoring", "str", "vina", rule="enum:vina,vinardo,ad4", template="Vina scoring function: {value}.", source="Standard AutoDock Vina scoring"),
    "smina.cpu": _spec("smina.cpu", "int", 1, rule="1<=x<=256", template="Smina CPU threads: {value}.", source="Capped at min(8, host CPUs) to match exhaustiveness=8 without oversubscription"),
    "smina.exhaustiveness": _spec("smina.exhaustiveness", "int", 8, rule="1<=x<=64", template="Smina exhaustiveness: {value}.", source="Balanced Smina default"),
    "smina.num_poses": _spec("smina.num_poses", "int", 9, unit="poses", rule="1<=x<=50", template="Smina saved poses: {value}.", source="Standard top-9 pose sampling"),
    "smina.scoring": _spec("smina.scoring", "str", "vinardo", rule="enum:vinardo,vina,default,ad4_scoring,dkoes_fast,dkoes_scoring", template="Smina scoring function: {value}.", source="Vinardo improves virtual screening diversity"),
    "smina.seed": _spec("smina.seed", "int", 42, rule="0<=x<=2147483647", template="Smina random seed: {value}.", source="Deterministic seed 42"),
    "gnina.cpu": _spec("gnina.cpu", "int", 1, rule="1<=x<=256", template="GNINA CPU threads: {value}.", source="Capped at min(8, host CPUs) to match exhaustiveness=8 without oversubscription"),
    "gnina.exhaustiveness": _spec("gnina.exhaustiveness", "int", 8, rule="1<=x<=64", template="GNINA exhaustiveness: {value}.", source="Balanced GNINA default"),
    "gnina.num_poses": _spec("gnina.num_poses", "int", 9, unit="poses", rule="1<=x<=50", template="GNINA saved poses: {value}.", source="Standard top-9 pose sampling"),
    "gnina.scoring": _spec("gnina.scoring", "str", "default", rule="enum:default,vina,vinardo,ad4_scoring", template="GNINA empirical scoring: {value}.", source="GNINA default Vina scoring"),
    "gnina.cnn_scoring": _spec("gnina.cnn_scoring", "str", "rescore", rule="enum:none,rescore,refinement,all", template="GNINA CNN mode: {value}.", source="Balances CNN accuracy and speed"),
    "gnina.cnn_model": _spec("gnina.cnn_model", "str", "default", rule="enum:default,fast,crossdock_default2018,dense", template="GNINA CNN model: {value}.", source="GNINA default ensemble"),
    "gnina.no_gpu": _spec("gnina.no_gpu", "bool", False, template="Force GNINA CPU execution: {value}.", source="Uses GPU automatically when available"),
    "gnina.seed": _spec("gnina.seed", "int", 42, rule="0<=x<=2147483647", template="GNINA random seed: {value}.", source="Deterministic seed 42"),
    "ad4.cpu": _spec("ad4.cpu", "int", 1, rule="1<=x<=256", template="AutoDock4 parallel LGA workers: {value}.", source="Splits independent LGA runs across CPU cores sharing one AutoGrid4 map set"),
    "ad4.ga_num_eval": _spec("ad4.ga_num_eval", "int", 2500000, rule="10000<=x<=50000000", template="AutoDock4 GA energy evaluations: {value}.", source="Standard AD4 medium search"),
    "ad4.ga_run": _spec("ad4.ga_run", "int", 20, unit="runs", rule="1<=x<=200", template="AutoDock4 LGA runs: {value}.", source="Morris et al. (2009) / AutoDock4Zn recommended sampling depth"),
    "ad4.rmstol": _spec("ad4.rmstol", "float", 2.0, unit="Å", rule="0.1<=x<=5.0", template="AutoDock4 cluster RMSD tolerance: {value} Å.", source="Standard AD4 clustering cutoff"),
    "ad4.seed": _spec("ad4.seed", "int", 42, rule="0<=x<=2147483647", template="AutoDock4 random seed: {value}.", source="Deterministic seed 42"),
    # --- Consensus, interactions, batch & audit ---
    "consensus.method": _spec("consensus.method", "str", "ecr", rule="enum:ecr,mean_rank,zscore", template="Consensus ranking method: {value}.", source="Exponential Consensus Rank (ECR)"),
    "consensus.ecr_sigma": _spec("consensus.ecr_sigma", "float", 0.05, rule="0.005<=x<=1.0", deps=("consensus.method",), template="ECR decay parameter sigma: {value}.", source="Palacio-Rodríguez et al. (2019)"),
    "consensus.pose_rmsd_cutoff": _spec("consensus.pose_rmsd_cutoff", "float", 2.0, unit="Å", rule="0.5<=x<=5.0", template="Pose agreement / Redock Gate RMSD cutoff: {value} Å.", source="Standard 2.0 Å heavy-atom redocking threshold"),
    "consensus.cnn_rescore_pooled": _spec("consensus.cnn_rescore_pooled", "bool", False, template="Pooled cross-engine GNINA CNN rescoring: {value}.", source="Opt-in pooled reranking across all engines"),
    "consensus.strain_gate_kcal": _spec("consensus.strain_gate_kcal", "float", 10.0, unit="kcal/mol", rule="2.0<=x<=50.0", deps=("consensus.cnn_rescore_pooled",), template="Pose strain gate cutoff: {value} kcal/mol.", source="Perola & Charifson (2004) bound-ligand strain threshold"),
    "plip.enabled": _spec("plip.enabled", "bool", True, template="Automated PLIP interaction profiling: {value}.", source="Runs post-docking contact profiling"),
    "plip.generate_xlsx": _spec("plip.generate_xlsx", "bool", True, template="Export PLIP Excel summary: {value}.", source="Produces formatted Excel reports"),
    "plip.generate_xml": _spec("plip.generate_xml", "bool", True, template="Save PLIP XML report: {value}.", source="Canonical machine-readable contact source"),
    "plip.generate_pse": _spec("plip.generate_pse", "bool", False, template="Generate PyMOL .pse session: {value}.", source="Opt-in when PyMOL is installed"),
    "plip.top_n_poses": _spec("plip.top_n_poses", "int", 1, unit="poses", policy="preset_scaled", rule="1<=x<=50", template="Auto-PLIP inspects top {value} pose(s) per ligand.", source="Balanced interaction profiling depth"),
    "prolif.interaction_preset": _spec("prolif.interaction_preset", "str", "default", rule="enum:default,extended,all", template="ProLIF interaction preset: {value}.", source="ProLIF Fingerprint interaction set"),
    "prolif.vicinity_cutoff": _spec("prolif.vicinity_cutoff", "float", 6.0, unit="Å", rule="3.0<=x<=12.0", template="ProLIF vicinity cutoff: {value} Å.", source="ProLIF default residue selection cutoff"),
    "prolif.count": _spec("prolif.count", "bool", False, template="ProLIF count multiple contacts per pair: {value}.", source="ProLIF Fingerprint count mode"),
    "prolif.implicit_hydrogens": _spec("prolif.implicit_hydrogens", "bool", False, template="ProLIF implicit hydrogens: {value}.", source="ProLIF hydrogens handling fallback"),
    "admet.backend": _spec("admet.backend", "str", "auto", rule="enum:auto,admet-ai,rdkit", template="ADMET prediction backend: {value}.", source="Use ADMET-AI ML when installed, else RDKit empirical"),
    "admet.use_cache": _spec("admet.use_cache", "bool", True, template="Cache ADMET predictions by SMILES: {value}.", source="Avoid recomputing identical ligands"),
    "admet.timeout_s": _spec("admet.timeout_s", "int", 300, unit="s", rule="30<=x<=1800", template="ADMET-AI subprocess timeout: {value} s.", source="Bounded IPC runtime for large batches"),
    "admet.high_risk_cutoff": _spec("admet.high_risk_cutoff", "float", 0.70, rule="0.10<=x<=0.95", template="ADMET high-risk toxicity cutoff: ≥ {value}.", source="Default probability cutoff for hERG/AMES/DILI/ClinTox"),
    "admet.low_solubility_cutoff": _spec("admet.low_solubility_cutoff", "float", -5.0, unit="logS", rule="-9.0<=x<=0.0", template="ADMET solubility caution cutoff: ≤ {value} logS.", source="Low aqueous solubility warning threshold"),
    "batch.max_parallel_ligands": _spec("batch.max_parallel_ligands", "int", 1, rule="1<=x<=64", template="Max parallel batch ligands: {value}.", source="Safe default avoiding CPU oversubscription"),
    "batch.box_sizing": _spec("batch.box_sizing", "str", "largest_ligand", rule="enum:largest_ligand,per_ligand,fixed", template="Batch box sizing strategy: {value}.", source="Consistent pocket box across series"),
    "batch.skip_failed": _spec("batch.skip_failed", "bool", True, template="Continue batch when a ligand fails: {value}.", source="Prevents one bad record halting a screen"),
    "batch.refine_poses": _spec("batch.refine_poses", "bool", False, template="Post-docking in-pocket MMFF94s refinement: {value}.", source="Opt-in local strain relaxation preserving native scores"),
    "batch.refine_max_disp": _spec("batch.refine_max_disp", "float", 0.20, unit="Å", rule="0.05<=x<=0.5", deps=("batch.refine_poses",), template="Max heavy-atom tether displacement: {value} Å.", source="Conservative pocket-preserving relaxation tether"),
    "batch.adaptive_exhaustiveness": _spec("batch.adaptive_exhaustiveness", "bool", False, template="Adaptive exhaustiveness for flexible ligands: {value}.", source="Opt-in scaling (16 for 7-10 torsions, 24-32 for >10)"),
    "audit.qc_policy": _spec("audit.qc_policy", "str", "flag", basic=True, policy="flag_transparently", rule="enum:flag,exclude", template="Pose QC policy set to '{value}'.", source="Flag failed poses transparently without silent deletion"),
}


CONFIG_FIELD_TO_PARAM_KEY: dict[tuple[str, str], str] = {
    ("project", "default_ph"): "project.ph",
    ("project", "default_mode"): "project.default_mode",
    ("project", "rename_on_collision"): "project.rename_on_collision",
    ("pdb2pqr", "forcefield"): "pdb2pqr.forcefield",
    ("receptor_prep", "keep_cofactors_by_default"): "receptor.keep_cofactors_by_default",
    ("receptor_prep", "keep_metals_by_default"): "receptor.keep_metals_by_default",
    ("receptor_prep", "keep_waters"): "receptor.keep_waters",
    ("receptor_prep", "water_distance_cutoff"): "receptor.water_distance_cutoff",
    ("medchem_filter", "max_mw"): "medchem.max_mw",
    ("medchem_filter", "max_logp"): "medchem.max_logp",
    ("medchem_filter", "max_hbd"): "medchem.max_hbd",
    ("medchem_filter", "max_hba"): "medchem.max_hba",
    ("medchem_filter", "max_rot_bonds"): "medchem.max_rot_bonds",
    ("medchem_filter", "max_heavy_atoms"): "medchem.max_heavy_atoms",
    ("medchem_filter", "min_qed"): "medchem.min_qed",
    ("medchem_filter", "min_fsp3"): "medchem.min_fsp3",
    ("medchem_filter", "exclude_pains"): "medchem.exclude_pains",
    ("medchem_filter", "exclude_brenk"): "medchem.exclude_brenk",
    ("box", "spacing_autodock"): "box.spacing_autodock",
    ("box", "default_pocket_backend"): "box.pocket_backend",
    ("box", "default_box_size"): "box.default_box_size",
    ("vina", "cpu"): "vina.cpu",
    ("vina", "exhaustiveness"): "docking.exhaustiveness",
    ("vina", "num_poses"): "docking.num_poses",
    ("vina", "scoring"): "vina.scoring",
    ("vina", "seed"): "docking.seed",
    ("smina", "cpu"): "smina.cpu",
    ("smina", "exhaustiveness"): "smina.exhaustiveness",
    ("smina", "num_poses"): "smina.num_poses",
    ("smina", "scoring"): "smina.scoring",
    ("smina", "seed"): "smina.seed",
    ("gnina", "cpu"): "gnina.cpu",
    ("gnina", "exhaustiveness"): "gnina.exhaustiveness",
    ("gnina", "num_poses"): "gnina.num_poses",
    ("gnina", "scoring"): "gnina.scoring",
    ("gnina", "cnn_scoring"): "gnina.cnn_scoring",
    ("gnina", "cnn_model"): "gnina.cnn_model",
    ("gnina", "no_gpu"): "gnina.no_gpu",
    ("gnina", "seed"): "gnina.seed",
    ("ad4", "cpu"): "ad4.cpu",
    ("ad4", "ga_num_eval"): "ad4.ga_num_eval",
    ("ad4", "ga_run"): "ad4.ga_run",
    ("ad4", "rmstol"): "ad4.rmstol",
    ("ad4", "seed"): "ad4.seed",
    ("consensus", "method"): "consensus.method",
    ("consensus", "ecr_sigma"): "consensus.ecr_sigma",
    ("consensus", "pose_rmsd_cutoff"): "consensus.pose_rmsd_cutoff",
    ("consensus", "cnn_rescore_pooled"): "consensus.cnn_rescore_pooled",
    ("consensus", "strain_gate_kcal"): "consensus.strain_gate_kcal",
    ("protonation", "enabled"): "protonation.enabled",
    ("protonation", "program"): "protonation.program",
    ("protonation", "strip_salts"): "protonation.strip_salts",
    ("protonation", "standardize_tautomers"): "protonation.standardize_tautomers",
    ("protonation", "enumerate_undefined_stereo"): "protonation.enumerate_undefined_stereo",
    ("protonation", "max_stereoisomers"): "protonation.max_stereoisomers",
    ("plip", "enabled"): "plip.enabled",
    ("plip", "generate_xlsx"): "plip.generate_xlsx",
    ("plip", "generate_xml"): "plip.generate_xml",
    ("plip", "generate_pse"): "plip.generate_pse",
    ("plip", "top_n_poses"): "plip.top_n_poses",
    ("prolif", "interaction_preset"): "prolif.interaction_preset",
    ("prolif", "vicinity_cutoff"): "prolif.vicinity_cutoff",
    ("prolif", "count"): "prolif.count",
    ("prolif", "implicit_hydrogens"): "prolif.implicit_hydrogens",
    ("admet", "backend"): "admet.backend",
    ("admet", "use_cache"): "admet.use_cache",
    ("admet", "timeout_s"): "admet.timeout_s",
    ("admet", "high_risk_cutoff"): "admet.high_risk_cutoff",
    ("admet", "low_solubility_cutoff"): "admet.low_solubility_cutoff",
    ("batch", "max_parallel_ligands"): "batch.max_parallel_ligands",
    ("batch", "box_sizing"): "batch.box_sizing",
    ("batch", "skip_failed"): "batch.skip_failed",
    ("batch", "refine_poses"): "batch.refine_poses",
    ("batch", "refine_max_disp"): "batch.refine_max_disp",
    ("batch", "adaptive_exhaustiveness"): "batch.adaptive_exhaustiveness",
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
    out: dict[str, Any] = {
        "receptor.selected_chains": [],
        "docking.engines": ["AutoDock Vina"],
        "docking.use_cache": True,
        "audit.qc_policy": "flag",
    }
    for (section, attr), key in CONFIG_FIELD_TO_PARAM_KEY.items():
        val = getattr(getattr(cfg, section), attr)
        if attr == "seed" and val is None:
            val = 0
        out[key] = val
    return out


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
                resolved[key] = ResolvedParameter(key=key, value=val, source="autopilot", rationale=note)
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
