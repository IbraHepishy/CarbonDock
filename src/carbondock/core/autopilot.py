"""Auditable Autopilot decision engine driving Basic mode & provenance logs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from carbondock.chemistry.pdb_fetch import resolve_cocrystal_name
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import BoxMode, DockingProgram, Project
from carbondock.core.params import ParameterTracker
from carbondock.core.paths import ToolRegistry, has_python_vina


AUTOPILOT_PRESETS: dict[str, dict[str, Any]] = {
    "quick_screen": {
        "id": "quick_screen",
        "title": "Quick Screen",
        "subtitle": "Fast single-engine Vina triage for rapid library ranking.",
        "exhaustiveness": 4,
        "num_poses": 5,
        "use_cache": True,
        "auto_plip": False,
        "plip_top_n": 1,
        "prefer_consensus": False,
        "adaptive_exhaustiveness": False,
        "refine_poses": False,
        "cnn_rescore_pooled": False,
    },
    "balanced": {
        "id": "balanced",
        "title": "Balanced",
        "subtitle": "Routine multi-engine docking (when ≥ 2 engines available) with 5-layer Pose Audit & PLIP.",
        "exhaustiveness": 8,
        "num_poses": 9,
        "use_cache": True,
        "auto_plip": True,
        "plip_top_n": 3,
        "prefer_consensus": True,
        "adaptive_exhaustiveness": False,
        "refine_poses": False,
        "cnn_rescore_pooled": False,
    },
    "protocol_validated": {
        "id": "protocol_validated",
        "title": "Protocol-Validated",
        "subtitle": "Multi-engine protocol with adaptive exhaustiveness & in-pocket MMFF94s refinement (unlocked after Redock Gate ≤ 2.0 Å).",
        "exhaustiveness": 16,
        "num_poses": 9,
        "use_cache": True,
        "auto_plip": True,
        "plip_top_n": 3,
        "prefer_consensus": True,
        "adaptive_exhaustiveness": True,
        "refine_poses": True,
        "cnn_rescore_pooled": False,
    },
}


@dataclass
class AutopilotDecision:
    """Single auditable rule fired by CarbonDock Autopilot."""

    rule_id: str
    category: str  # "preset" | "engine" | "box" | "receptor" | "ligand" | "qc"
    title: str
    summary: str
    severity: str = "info"  # "info" | "warning" | "action_required"
    parameter_updates: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AutopilotPlan:
    """Complete resolved execution plan produced by evaluate_autopilot_plan."""

    preset_id: str
    preset_unlocked: bool
    lock_reason: str
    engines: list[str] = field(default_factory=list)
    box_mode: str = BoxMode.AUTOMATIC.value
    box_selection: str = ""
    box_selection_name: str = ""
    decisions: list[AutopilotDecision] = field(default_factory=list)
    parameter_updates: dict[str, Any] = field(default_factory=dict)
    resolved_params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "preset_id": self.preset_id,
            "preset_unlocked": self.preset_unlocked,
            "lock_reason": self.lock_reason,
            "engines": list(self.engines),
            "box_mode": self.box_mode,
            "box_selection": self.box_selection,
            "box_selection_name": self.box_selection_name,
            "decisions": [d.to_dict() for d in self.decisions],
            "parameter_updates": dict(self.parameter_updates),
            "resolved_params": dict(self.resolved_params),
        }


def is_preset_unlocked(
    preset_id: str,
    project: Project | None,
    *,
    rmsd_cutoff: float = 2.0,
) -> tuple[bool, str]:
    """Return (unlocked, reason). 'protocol_validated' unlocks only after Redock Gate passes."""
    if preset_id != "protocol_validated":
        return True, ""
    if project is None or project.reference_ligand is None:
        return False, "Requires a passed co-crystal Redock Gate (RMSD ≤ 2.0 Å) first."
    best_rmsd: float | None = None
    for lig in project.ligands:
        for p in lig.target_poses:
            if p.ref_rmsd is not None:
                best_rmsd = p.ref_rmsd if best_rmsd is None else min(best_rmsd, p.ref_rmsd)
        for ep in lig.engine_poses.values():
            for p in ep:
                if p.ref_rmsd is not None:
                    best_rmsd = p.ref_rmsd if best_rmsd is None else min(best_rmsd, p.ref_rmsd)
    if best_rmsd is None:
        return False, "Redock the co-crystal reference ligand first to verify RMSD ≤ 2.0 Å."
    if best_rmsd <= rmsd_cutoff:
        return True, f"Unlocked — redocking passed ({best_rmsd:.2f} Å ≤ {rmsd_cutoff:.1f} Å)."
    return False, f"Locked — best redocking RMSD ({best_rmsd:.2f} Å) exceeds {rmsd_cutoff:.1f} Å gate."


def _available_engines(tools: ToolRegistry | None) -> list[str]:
    reg = tools or ToolRegistry()
    avail: list[str] = []
    if reg.find_executable("vina") is not None or has_python_vina():
        avail.append(DockingProgram.VINA.value)
    if reg.find_executable("smina") is not None:
        avail.append(DockingProgram.SMINA.value)
    if reg.find_executable("gnina") is not None:
        avail.append(DockingProgram.GNINA.value)
    if reg.find_executable("autodock4") is not None and reg.find_executable("autogrid4") is not None:
        avail.append(DockingProgram.AD4.value)
    return avail or [DockingProgram.VINA.value]


def evaluate_autopilot_plan(
    project: Project,
    tools: ToolRegistry | None = None,
    *,
    preset: str = "balanced",
    config: CarbonDockConfig | None = None,
    cocrystal_names: dict[str, str] | None = None,
    allow_online_lookup: bool = False,
) -> AutopilotPlan:
    """Evaluate explicit Autopilot rules against project inputs without silently mutating structures."""
    cfg = config or CarbonDockConfig()
    preset_id = preset if preset in AUTOPILOT_PRESETS else "balanced"
    preset_meta = AUTOPILOT_PRESETS[preset_id]
    cutoff = float(cfg.consensus.pose_rmsd_cutoff)
    unlocked, lock_reason = is_preset_unlocked(preset_id, project, rmsd_cutoff=cutoff)

    active_preset = preset_meta if unlocked else AUTOPILOT_PRESETS["balanced"]
    decisions: list[AutopilotDecision] = []
    param_updates: dict[str, tuple[Any, str]] = {}

    if not unlocked:
        decisions.append(
            AutopilotDecision(
                rule_id="preset_locked_fallback",
                category="preset",
                title="Protocol-Validated preset locked",
                summary=f"{lock_reason} Falling back to Balanced protocol.",
                severity="warning",
            )
        )
    else:
        decisions.append(
            AutopilotDecision(
                rule_id=f"preset_{preset_id}",
                category="preset",
                title=f"Using {active_preset['title']} preset",
                summary=active_preset["subtitle"],
                severity="info",
                parameter_updates={
                    "docking.exhaustiveness": active_preset["exhaustiveness"],
                    "docking.num_poses": active_preset["num_poses"],
                    "docking.use_cache": active_preset["use_cache"],
                    "plip.top_n_poses": active_preset["plip_top_n"],
                    "batch.adaptive_exhaustiveness": bool(active_preset.get("adaptive_exhaustiveness", False)),
                    "batch.refine_poses": bool(active_preset.get("refine_poses", False)),
                },
            )
        )

    param_updates["docking.exhaustiveness"] = (
        int(active_preset["exhaustiveness"]),
        f"Set by {active_preset['title']} preset.",
    )
    param_updates["docking.num_poses"] = (
        int(active_preset["num_poses"]),
        f"Set by {active_preset['title']} preset.",
    )
    param_updates["docking.use_cache"] = (bool(active_preset["use_cache"]), "Enabled for reproducible reuse.")
    param_updates["plip.top_n_poses"] = (
        int(active_preset["plip_top_n"]),
        f"Set by {active_preset['title']} preset.",
    )
    param_updates["batch.adaptive_exhaustiveness"] = (
        bool(active_preset.get("adaptive_exhaustiveness", False)),
        f"Set by {active_preset['title']} preset.",
    )
    param_updates["batch.refine_poses"] = (
        bool(active_preset.get("refine_poses", False)),
        f"Set by {active_preset['title']} preset.",
    )

    # Engine selection rule
    avail = _available_engines(tools)
    if active_preset["prefer_consensus"] and len(avail) >= 2:
        chosen_engines = avail[:2]
        decisions.append(
            AutopilotDecision(
                rule_id="multi_engine_consensus",
                category="engine",
                title=f"Selected consensus docking ({len(chosen_engines)} engines)",
                summary=f"Enabled {', '.join(chosen_engines)} with ECR ranking and {cutoff:.1f} Å pose agreement check.",
                severity="info",
                parameter_updates={"docking.engines": list(chosen_engines), "consensus.method": "ecr"},
            )
        )
        param_updates["consensus.method"] = ("ecr", "Default Exponential Consensus Rank.")
    else:
        chosen_engines = [avail[0]]
        note = "Quick Screen prioritizes single-engine speed." if not active_preset["prefer_consensus"] else "Only one engine detected locally."
        decisions.append(
            AutopilotDecision(
                rule_id="single_engine_mode",
                category="engine",
                title=f"Selected single engine: {chosen_engines[0]}",
                summary=note,
                severity="info",
                parameter_updates={"docking.engines": list(chosen_engines)},
            )
        )
    param_updates["docking.engines"] = (list(chosen_engines), "Selected automatically by Autopilot.")

    # Receptor inspection rules (box, metals, pocket-proximity health)
    box_mode = BoxMode.AUTOMATIC.value
    box_selection = ""
    box_selection_name = ""
    if project.target is not None and Path(project.target.source_path).is_file():
        info = StructureInfo(project.target.source_path)
        chain_filter = project.target.selected_chains or None
        classified = info.classify_hetatms(chain_filter)
        lig_hets = classified["ligands"]
        metal_hets = classified["metals"]

        site_coords: list[tuple[float, float, float]] = []
        if project.reference_ligand_selection:
            site_coords = info.coords_for_selection(project.reference_ligand_selection)
        user_box = project.target_box
        if user_box.mode == BoxMode.CUSTOM and user_box.center is not None:
            box_mode = BoxMode.CUSTOM.value
            box_selection = f"({user_box.center[0]:.1f}, {user_box.center[1]:.1f}, {user_box.center[2]:.1f})"
            sz_txt = (
                f"{user_box.size[0]:.1f}×{user_box.size[1]:.1f}×{user_box.size[2]:.1f} Å"
                if user_box.size is not None
                else "auto"
            )
            decisions.append(
                AutopilotDecision(
                    rule_id="user_custom_box",
                    category="box",
                    title=f"Using custom docking box {box_selection}",
                    summary=f"Explicit user-defined box size {sz_txt}.",
                    severity="info",
                    parameter_updates={"box.mode": BoxMode.CUSTOM.value},
                )
            )
        elif user_box.mode == BoxMode.RESIDUES and user_box.selection:
            box_mode = BoxMode.RESIDUES.value
            box_selection = user_box.selection
            site_coords = info.coords_for_selection(user_box.selection) or site_coords
            sz_val = f"{user_box.size[0]:.1f} Å" if user_box.size is not None else "auto"
            decisions.append(
                AutopilotDecision(
                    rule_id="user_residue_box",
                    category="box",
                    title=f"Centered on residue(s) {box_selection}",
                    summary=f"Box centered on selected residue(s) with {sz_val} edge.",
                    severity="info",
                    parameter_updates={"box.selection": user_box.selection},
                )
            )
        elif user_box.mode == BoxMode.AUTOMATIC and user_box.selection == "__auto__":
            box_mode = BoxMode.AUTOMATIC.value
            box_selection = "__auto__"
            decisions.append(
                AutopilotDecision(
                    rule_id="user_auto_pocket",
                    category="box",
                    title="Auto-pocket detection selected",
                    summary="Pocket center and box dimensions will be detected automatically.",
                    severity="info",
                    parameter_updates={"box.mode": BoxMode.AUTOMATIC.value},
                )
            )
        elif lig_hets:
            chosen_het = (
                next((h for h in lig_hets if h.selection == project.reference_ligand_selection), lig_hets[0])
            )
            box_mode = BoxMode.HETERO.value
            box_selection = chosen_het.selection
            comp_id = chosen_het.res_name.strip().upper()
            if cocrystal_names and cocrystal_names.get(comp_id):
                box_selection_name = str(cocrystal_names[comp_id]).strip()
            else:
                box_selection_name = resolve_cocrystal_name(
                    comp_id,
                    project.target.source_path,
                    allow_online=allow_online_lookup,
                )
            display_sel = f"{chosen_het.selection} — {box_selection_name}" if box_selection_name else chosen_het.selection
            if not site_coords:
                site_coords = info.coords_for_selection(chosen_het.selection)
            decisions.append(
                AutopilotDecision(
                    rule_id="cocrystal_hetero_box",
                    category="box",
                    title=f"Co-crystal binding site detected ({display_sel})",
                    summary=(
                        f"Default pocket centered on {display_sel} with automatic Redock Gate "
                        f"(warns if RMSD > {cutoff:.1f} Å)."
                    ),
                    severity="info",
                    parameter_updates={"box.selection": chosen_het.selection},
                )
            )
        else:
            decisions.append(
                AutopilotDecision(
                    rule_id="apo_pocket_detection",
                    category="box",
                    title="No co-crystal ligand found — using pocket detection",
                    summary=(
                        "Will detect pockets automatically (Consensus pyKVFinder + fpocket when available). "
                        "Note: experimental redocking validation is unavailable on this apo structure."
                    ),
                    severity="warning",
                    parameter_updates={"box.pocket_backend": "auto"},
                )
            )
            param_updates["box.pocket_backend"] = ("auto", "Consensus pyKVFinder + fpocket when both available.")

        if metal_hets:
            names = ", ".join(h.selection for h in metal_hets[:4])
            decisions.append(
                AutopilotDecision(
                    rule_id="metal_review_required",
                    category="receptor",
                    title="Active-site metal ion(s) detected",
                    summary=(
                        f"Found {names}. Review metal retention and partial charges — CarbonDock will never "
                        "silently force AutoDock4Zn."
                    ),
                    severity="action_required",
                )
            )

        health = info.inspect_health(chain_filter, site_coords=site_coords or None)
        if health.repair_recommendation == "recommended":
            decisions.append(
                AutopilotDecision(
                    rule_id="near_pocket_repair_review",
                    category="receptor",
                    title="Missing heavy atoms near binding pocket",
                    summary=(
                        f"Detected {len(health.pocket_issues)} issue(s) ≤ 8 Å from the site. "
                        "Controlled opt-in PDBFixer repair is recommended before docking."
                    ),
                    severity="action_required",
                )
            )
        elif health.distal_issues:
            decisions.append(
                AutopilotDecision(
                    rule_id="distal_gaps_ignored",
                    category="receptor",
                    title="Distal missing atoms/gaps ignored",
                    summary=(
                        f"{len(health.distal_issues)} issue(s) lie > 15 Å from the pocket and are safe to ignore "
                        "for rigid-receptor docking."
                    ),
                    severity="info",
                )
            )

    # Ligand stereochemistry rule
    n_chiral = sum(1 for lig in project.ligands if lig.descriptors.unspecified_chiral_centers > 0)
    if n_chiral > 0:
        decisions.append(
            AutopilotDecision(
                rule_id="undefined_stereo_warning",
                category="ligand",
                title=f"{n_chiral} ligand(s) have undefined stereocenters",
                summary="Stereoisomer enumeration stays off by default; enable explicitly in Step 4 if needed.",
                severity="warning",
            )
        )

    # Transparent QC policy
    decisions.append(
        AutopilotDecision(
            rule_id="qc_flag_policy",
            category="qc",
            title="5-layer Pose Audit enabled (flag mode)",
            summary="Poses failing physical or identity QC are flagged transparently with plain-English reasons.",
            severity="info",
            parameter_updates={"audit.qc_policy": "flag"},
        )
    )
    param_updates["audit.qc_policy"] = ("flag", "Flag failed poses transparently.")

    tracker = ParameterTracker.resolve(cfg, autopilot_updates=param_updates)
    flat_updates = {k: v[0] for k, v in param_updates.items()}

    return AutopilotPlan(
        preset_id=preset_id,
        preset_unlocked=unlocked,
        lock_reason=lock_reason,
        engines=chosen_engines,
        box_mode=box_mode,
        box_selection=box_selection,
        box_selection_name=box_selection_name,
        decisions=decisions,
        parameter_updates=flat_updates,
        resolved_params=tracker.to_dict(),
    )


def format_autopilot_summary(plan: AutopilotPlan) -> list[str]:
    """Format an AutopilotPlan into concise bullets for 'What CarbonDock Did Automatically'."""
    bullets: list[str] = []
    if plan.box_mode == BoxMode.HETERO.value and plan.box_selection:
        lbl = f"{plan.box_selection} — {plan.box_selection_name}" if plan.box_selection_name else plan.box_selection
        bullets.append(f"• Default Pocket: Centered on co-crystal ligand ({lbl})")
    else:
        bullets.append("• Default Pocket: Auto-Pocket detection (Consensus pyKVFinder + fpocket / built-in)")
    prefix_map = {"info": "•", "warning": "⚠", "action_required": "Action needed:"}
    for dec in plan.decisions:
        tag = prefix_map.get(dec.severity, "•")
        bullets.append(f"{tag} {dec.title} — {dec.summary}")
    return bullets
