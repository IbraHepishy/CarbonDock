"""Project directory management and JSON persistence for CarbonDock."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)

SCHEMA_VERSION = "1.1"


def _path_to_str(value: Path | None) -> str | None:
    return str(value) if value is not None else None


def _str_to_path(value: str | None) -> Path | None:
    return Path(value) if value else None


def create_project_dirs(project: Project, rename_existing: bool = True) -> Path:
    """Create the project directory tree without calling os.chdir().

    If project.work_dir already exists and rename_existing is True, renames the
    existing directory to <name>_old_YYYYMMDD_HHMMSS based on its mtime.
    """
    location = Path(project.location)
    location.mkdir(parents=True, exist_ok=True)
    work_dir = project.work_dir

    if work_dir.exists():
        if not rename_existing:
            raise FileExistsError(f"Project directory already exists: {work_dir}")
        mtime = datetime.fromtimestamp(work_dir.stat().st_mtime)
        backup_name = f"{project.name}_old_{mtime.strftime('%Y%m%d_%H%M%S')}"
        backup_dir = location / backup_name
        counter = 1
        while backup_dir.exists():
            backup_dir = location / f"{backup_name}_{counter}"
            counter += 1
        work_dir.rename(backup_dir)

    project.receptors_dir.mkdir(parents=True, exist_ok=True)
    project.ligands_dir.mkdir(parents=True, exist_ok=True)
    project.results_dir.mkdir(parents=True, exist_ok=True)
    return work_dir


def _enum_val(val: Any) -> str:
    return val.value if hasattr(val, "value") else str(val)


def _serialize_box(box: DockingBox) -> dict[str, Any]:
    return {
        "mode": _enum_val(box.mode),
        "center": list(box.center) if box.center is not None else None,
        "size": list(box.size) if box.size is not None else None,
        "spacing": box.spacing,
        "selection": box.selection,
    }


def _deserialize_box(data: dict[str, Any] | None) -> DockingBox:
    if not data:
        return DockingBox()
    center = tuple(float(v) for v in data["center"]) if data.get("center") else None
    size = tuple(float(v) for v in data["size"]) if data.get("size") else None
    return DockingBox(
        mode=BoxMode(data.get("mode", BoxMode.AUTOMATIC.value)),
        center=center,  # type: ignore[arg-type]
        size=size,  # type: ignore[arg-type]
        spacing=float(data.get("spacing", 0.375)),
        selection=str(data.get("selection", "")),
    )


def _serialize_receptor(rec: Receptor | None) -> dict[str, Any] | None:
    if rec is None:
        return None
    return {
        "name": rec.name,
        "source_path": str(rec.source_path),
        "prepared_pdb": _path_to_str(rec.prepared_pdb),
        "prepared_pdbqt": _path_to_str(rec.prepared_pdbqt),
        "pqr_path": _path_to_str(rec.pqr_path),
        "tz_pdbqt": _path_to_str(rec.tz_pdbqt),
        "het_residues": [list(x) for x in rec.het_residues],
        "zn_atoms": [list(x) for x in rec.zn_atoms],
        "metals": [list(x) for x in rec.metals],
        "custom_metal_charges": rec.custom_metal_charges,
        "keep_metals": rec.keep_metals,
        "needs_preparation": rec.needs_preparation,
        "selected_chains": list(rec.selected_chains),
        "kept_cofactors": list(rec.kept_cofactors),
        "kept_metals": list(rec.kept_metals),
        "metal_selection_explicit": rec.metal_selection_explicit,
        "keep_waters": rec.keep_waters,
        "water_distance_cutoff": rec.water_distance_cutoff,
        "water_reference_selection": rec.water_reference_selection,
        "health_warnings": list(rec.health_warnings),
        "titration_log": dict(rec.titration_log),
    }


def _deserialize_receptor(data: dict[str, Any] | None) -> Receptor | None:
    if not data:
        return None
    return Receptor(
        name=data["name"],
        source_path=Path(data["source_path"]),
        prepared_pdb=_str_to_path(data.get("prepared_pdb")),
        prepared_pdbqt=_str_to_path(data.get("prepared_pdbqt")),
        pqr_path=_str_to_path(data.get("pqr_path")),
        tz_pdbqt=_str_to_path(data.get("tz_pdbqt")),
        het_residues=[(str(x[0]), str(x[1])) for x in data.get("het_residues", [])],
        zn_atoms=[(str(x[0]), str(x[1]), float(x[2])) for x in data.get("zn_atoms", [])],
        metals=[(str(x[0]), str(x[1]), float(x[2])) for x in data.get("metals", [])],
        custom_metal_charges={str(k): float(v) for k, v in data.get("custom_metal_charges", {}).items()},
        keep_metals=bool(data.get("keep_metals", False)),
        needs_preparation=bool(data.get("needs_preparation", True)),
        selected_chains=[str(c) for c in data.get("selected_chains", [])],
        kept_cofactors=[str(x) for x in data.get("kept_cofactors", [])],
        kept_metals=[str(x) for x in data.get("kept_metals", [])],
        metal_selection_explicit=bool(data.get("metal_selection_explicit", False)),
        keep_waters=bool(data.get("keep_waters", False)),
        water_distance_cutoff=float(data.get("water_distance_cutoff", 4.5)),
        water_reference_selection=str(data.get("water_reference_selection", "")),
        health_warnings=[str(w) for w in data.get("health_warnings", [])],
        titration_log=dict(data.get("titration_log") or {}),
    )


def _serialize_pose(pose: PoseResult) -> dict[str, Any]:
    return {
        "pose_id": pose.pose_id,
        "affinity_kcal": pose.affinity_kcal,
        "estimated_ki": pose.estimated_ki,
        "ki_unit": pose.ki_unit,
        "ligand_efficiency": pose.ligand_efficiency,
        "rmsd_lb": pose.rmsd_lb,
        "rmsd_ub": pose.rmsd_ub,
        "ref_rmsd": pose.ref_rmsd,
        "pdb_path": _path_to_str(pose.pdb_path),
        "sdf_path": _path_to_str(pose.sdf_path),
        "bond_order_preserved": bool(pose.bond_order_preserved),
        "plip_report_path": _path_to_str(pose.plip_report_path),
        "cnn_score": pose.cnn_score,
        "cnn_affinity": pose.cnn_affinity,
        "cnn_vs": pose.cnn_vs,
        "intramol_kcal": pose.intramol_kcal,
        "engine": pose.engine,
        "audit": dict(pose.audit) if isinstance(pose.audit, dict) else {},
        "prolif_summary": dict(pose.prolif_summary) if isinstance(pose.prolif_summary, dict) else {},
        "prolif_reconciliation": dict(pose.prolif_reconciliation) if isinstance(pose.prolif_reconciliation, dict) else {},
    }


def _deserialize_pose(data: dict[str, Any]) -> PoseResult:
    return PoseResult(
        pose_id=int(data["pose_id"]),
        affinity_kcal=float(data["affinity_kcal"]),
        estimated_ki=float(data["estimated_ki"]) if data.get("estimated_ki") is not None else None,
        ki_unit=str(data.get("ki_unit", "-")),
        ligand_efficiency=float(data["ligand_efficiency"]) if data.get("ligand_efficiency") is not None else None,
        rmsd_lb=float(data["rmsd_lb"]) if data.get("rmsd_lb") is not None else None,
        rmsd_ub=float(data["rmsd_ub"]) if data.get("rmsd_ub") is not None else None,
        ref_rmsd=float(data["ref_rmsd"]) if data.get("ref_rmsd") is not None else None,
        pdb_path=_str_to_path(data.get("pdb_path")),
        sdf_path=_str_to_path(data.get("sdf_path")),
        bond_order_preserved=bool(data.get("bond_order_preserved", False)),
        plip_report_path=_str_to_path(data.get("plip_report_path")),
        cnn_score=float(data["cnn_score"]) if data.get("cnn_score") is not None else None,
        cnn_affinity=float(data["cnn_affinity"]) if data.get("cnn_affinity") is not None else None,
        cnn_vs=float(data["cnn_vs"]) if data.get("cnn_vs") is not None else None,
        intramol_kcal=float(data["intramol_kcal"]) if data.get("intramol_kcal") is not None else None,
        engine=str(data.get("engine", "")),
        audit=dict(data.get("audit") or {}),
        prolif_summary=dict(data.get("prolif_summary") or {}),
        prolif_reconciliation=dict(data.get("prolif_reconciliation") or {}),
    )


def _serialize_ligand(lig: LigandItem) -> dict[str, Any]:
    d = lig.descriptors
    return {
        "id": lig.id,
        "name": lig.name,
        "source_path": str(lig.source_path),
        "format": lig.format,
        "smiles": lig.smiles,
        "status": _enum_val(lig.status),
        "error": lig.error,
        "needs_preparation": lig.needs_preparation,
        "prepared_pdb": _path_to_str(lig.prepared_pdb),
        "prepared_sdf": _path_to_str(lig.prepared_sdf),
        "prepared_pdbqt": _path_to_str(lig.prepared_pdbqt),
        "protonation_backend": lig.protonation_backend,
        "prep_backend": lig.prep_backend,
        "prep_note": lig.prep_note,
        "parent_id": lig.parent_id,
        "inchikey": lig.inchikey,
        "original_smiles": lig.original_smiles,
        "standardized_smiles": lig.standardized_smiles,
        "state_label": lig.state_label,
        "state_id": lig.state_id,
        "conformer_id": lig.conformer_id,
        "atom_map_id": lig.atom_map_id,
        "descriptors": {
            "heavy_atoms": d.heavy_atoms,
            "radius_of_gyration": d.radius_of_gyration,
            "mw": d.mw,
            "logp": d.logp,
            "hbd": d.hbd,
            "hba": d.hba,
            "tpsa": d.tpsa,
            "rot_bonds": d.rot_bonds,
            "lipinski_violations": d.lipinski_violations,
            "qed": d.qed,
            "fsp3": d.fsp3,
            "pains_alerts": list(d.pains_alerts),
            "brenk_alerts": list(d.brenk_alerts),
            "unspecified_chiral_centers": d.unspecified_chiral_centers,
            "tanimoto_ref": d.tanimoto_ref,
        },
        "target_poses": [_serialize_pose(p) for p in lig.target_poses],
        "offtarget_poses": [_serialize_pose(p) for p in lig.offtarget_poses],
        "plip_summary": lig.plip_summary,
        "engine_poses": {k: [_serialize_pose(p) for p in v] for k, v in lig.engine_poses.items()},
        "offtarget_engine_poses": {k: [_serialize_pose(p) for p in v] for k, v in lig.offtarget_engine_poses.items()},
        "engine_statuses": dict(lig.engine_statuses),
        "engine_errors": dict(lig.engine_errors),
        "consensus_metrics": dict(lig.consensus_metrics),
        "admet_profile": dict(lig.admet_profile) if isinstance(lig.admet_profile, dict) else {},
        "experimental_assay": dict(lig.experimental_assay) if isinstance(lig.experimental_assay, dict) else {},
    }


def _deserialize_ligand(data: dict[str, Any]) -> LigandItem:
    desc_raw = data.get("descriptors", {})
    descriptors = LigandDescriptors(
        heavy_atoms=int(desc_raw.get("heavy_atoms", 0)),
        radius_of_gyration=float(desc_raw.get("radius_of_gyration", 0.0)),
        mw=desc_raw.get("mw"),
        logp=desc_raw.get("logp"),
        hbd=desc_raw.get("hbd"),
        hba=desc_raw.get("hba"),
        tpsa=desc_raw.get("tpsa"),
        rot_bonds=desc_raw.get("rot_bonds"),
        lipinski_violations=desc_raw.get("lipinski_violations"),
        qed=float(desc_raw["qed"]) if desc_raw.get("qed") is not None else None,
        fsp3=float(desc_raw["fsp3"]) if desc_raw.get("fsp3") is not None else None,
        pains_alerts=[str(x) for x in desc_raw.get("pains_alerts", [])],
        brenk_alerts=[str(x) for x in desc_raw.get("brenk_alerts", [])],
        unspecified_chiral_centers=int(desc_raw.get("unspecified_chiral_centers", 0)),
        tanimoto_ref=float(desc_raw["tanimoto_ref"]) if desc_raw.get("tanimoto_ref") is not None else None,
    )
    raw_ep = data.get("engine_poses") or {}
    raw_oep = data.get("offtarget_engine_poses") or {}
    return LigandItem(
        id=data["id"],
        name=data["name"],
        source_path=Path(data["source_path"]),
        format=data["format"],
        smiles=data.get("smiles"),
        status=LigandStatus(data.get("status", LigandStatus.PENDING.value)),
        error=data.get("error"),
        needs_preparation=bool(data.get("needs_preparation", True)),
        prepared_pdb=_str_to_path(data.get("prepared_pdb")),
        prepared_sdf=_str_to_path(data.get("prepared_sdf")),
        prepared_pdbqt=_str_to_path(data.get("prepared_pdbqt")),
        protonation_backend=str(data.get("protonation_backend", "")),
        prep_backend=str(data.get("prep_backend", "")),
        prep_note=str(data.get("prep_note", "")),
        parent_id=str(data.get("parent_id", "")),
        inchikey=str(data.get("inchikey", "")),
        original_smiles=str(data.get("original_smiles", "")),
        standardized_smiles=str(data.get("standardized_smiles", "")),
        state_label=str(data.get("state_label", "")),
        state_id=str(data.get("state_id", "")),
        conformer_id=str(data.get("conformer_id", "")),
        atom_map_id=str(data.get("atom_map_id", "")),
        descriptors=descriptors,
        target_poses=[_deserialize_pose(p) for p in data.get("target_poses", [])],
        offtarget_poses=[_deserialize_pose(p) for p in data.get("offtarget_poses", [])],
        plip_summary=dict(data.get("plip_summary", {})),
        engine_poses={str(k): [_deserialize_pose(p) for p in v] for k, v in raw_ep.items()},
        offtarget_engine_poses={str(k): [_deserialize_pose(p) for p in v] for k, v in raw_oep.items()},
        engine_statuses={str(k): str(v) for k, v in (data.get("engine_statuses") or {}).items()},
        engine_errors={str(k): str(v) for k, v in (data.get("engine_errors") or {}).items()},
        consensus_metrics=dict(data.get("consensus_metrics") or {}),
        admet_profile=dict(data.get("admet_profile") or {}),
        experimental_assay=dict(data.get("experimental_assay") or {}),
    )


def build_project_payload(project: Project) -> dict[str, Any]:
    """Serialize a Project into a JSON-compatible dictionary."""
    return {
        "schema_version": SCHEMA_VERSION,
        "name": project.name,
        "location": str(project.location),
        "program": _enum_val(project.program),
        "mode": _enum_val(project.mode),
        "ph": project.ph,
        "para_file": _path_to_str(project.para_file),
        "reference_ligand": _path_to_str(project.reference_ligand),
        "reference_ligand_selection": project.reference_ligand_selection,
        "target": _serialize_receptor(project.target),
        "offtarget": _serialize_receptor(project.offtarget),
        "ligands": [_serialize_ligand(lig) for lig in project.ligands],
        "target_box": _serialize_box(project.target_box),
        "offtarget_box": _serialize_box(project.offtarget_box),
        "spacing_autoligand": project.spacing_autoligand,
        "spacing_autodock": project.spacing_autodock,
        "used_tools": list(project.used_tools),
        "selected_engines": [_enum_val(e) for e in project.selected_engines],
        "consensus_method": project.consensus_method,
        "step_settings": dict(project.step_settings),
        "parameter_provenance": dict(project.parameter_provenance),
        "autopilot_log": list(project.autopilot_log),
    }


def project_from_payload(data: dict[str, Any]) -> Project:
    """Deserialize a Project from a dictionary payload."""
    raw_engines = data.get("selected_engines") or []
    selected_engines: list[DockingProgram] = []
    for item in raw_engines:
        try:
            eng = DockingProgram(item)
            if eng not in selected_engines:
                selected_engines.append(eng)
        except ValueError:
            pass
    return Project(
        name=data["name"],
        location=Path(data["location"]),
        program=DockingProgram(data.get("program", DockingProgram.VINA.value)),
        mode=DockingMode(data.get("mode", DockingMode.SIMPLE.value)),
        ph=float(data.get("ph", 7.4)),
        para_file=_str_to_path(data.get("para_file")),
        reference_ligand=_str_to_path(data.get("reference_ligand")),
        reference_ligand_selection=str(data.get("reference_ligand_selection", "")),
        target=_deserialize_receptor(data.get("target")),
        offtarget=_deserialize_receptor(data.get("offtarget")),
        ligands=[_deserialize_ligand(item) for item in data.get("ligands", [])],
        target_box=_deserialize_box(data.get("target_box")),
        offtarget_box=_deserialize_box(data.get("offtarget_box")),
        spacing_autoligand=float(data.get("spacing_autoligand", 1.0)),
        spacing_autodock=float(data.get("spacing_autodock", 0.375)),
        used_tools=[str(t) for t in data.get("used_tools", []) if t],
        selected_engines=selected_engines,
        consensus_method=str(data.get("consensus_method", "ecr")),
        step_settings=dict(data.get("step_settings") or {}),
        parameter_provenance=dict(data.get("parameter_provenance") or {}),
        autopilot_log=list(data.get("autopilot_log") or []),
    )


def save_project(project: Project, path: Path | str | None = None, *, sync_db: bool = True) -> Path:
    """Serialize a Project to project.carbondock.json (or .cdock SQLite) and return the path."""
    target = Path(path) if path is not None else project.manifest_path
    if target.suffix.lower() == ".cdock":
        from carbondock.core.project_db import save_project_db

        return save_project_db(project, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = build_project_payload(project)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if sync_db and path is None:
        try:
            from carbondock.core.project_db import save_project_db

            save_project_db(project, project.db_path)
        except Exception:  # noqa: BLE001
            pass
    return target


def resolve_project_path(path: Path | str) -> Path:
    """Resolve a project file or directory to a concrete .cdock or project.carbondock.json path."""
    src = Path(path)
    if src.is_dir():
        manifest = src / "project.carbondock.json"
        if manifest.is_file():
            return manifest
        named_db = src / f"{src.name}.cdock"
        if named_db.is_file():
            return named_db
        dbs = sorted(src.glob("*.cdock"))
        if dbs:
            return dbs[0]
        raise FileNotFoundError(f"No project.carbondock.json or .cdock file found in '{src}'.")
    return src


def load_project(path: Path | str) -> Project:
    """Load a Project from either a .cdock SQLite store, a manifest JSON, or a project directory."""
    src = resolve_project_path(path)
    proj: Project
    if src.suffix.lower() == ".cdock":
        from carbondock.core.project_db import load_project_db, save_project_db

        try:
            proj = load_project_db(src)
        except ValueError:
            sibling = src.parent / "project.carbondock.json"
            if sibling.is_file():
                proj = project_from_payload(json.loads(sibling.read_text(encoding="utf-8")))
                try:
                    save_project_db(proj, src)
                except Exception:  # noqa: BLE001
                    pass
            else:
                raise
    else:
        data = json.loads(src.read_text(encoding="utf-8"))
        proj = project_from_payload(data)

    # Relocate project.location gracefully when a project directory was moved or renamed on disk.
    if not proj.work_dir.exists() and src.parent.name == proj.name and src.parent.is_dir():
        proj.location = src.parent.parent
    return proj
