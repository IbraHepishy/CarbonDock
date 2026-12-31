"""Optional ProLIF interaction fingerprinting backend reconciled into CarbonDock's PLIPReport model."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport


PROLIF_TO_CANONICAL_KIND: dict[str, str] = {
    "HBDonor": "hbond",
    "HBAcceptor": "hbond",
    "Hydrophobic": "hydrophobic",
    "VdWContact": "hydrophobic",
    "PiStacking": "pi_stack",
    "FaceToFace": "pi_stack",
    "EdgeToFace": "pi_stack",
    "PiCation": "pi_cation",
    "CationPi": "pi_cation",
    "Anionic": "salt_bridge",
    "Cationic": "salt_bridge",
    "XBAcceptor": "halogen",
    "XBDonor": "halogen",
    "MetalAcceptor": "metal",
    "MetalDonor": "metal",
}


def has_prolif() -> bool:
    """Return True if optional ProLIF and MDAnalysis packages are importable."""
    try:
        return (
            importlib.util.find_spec("prolif") is not None
            and importlib.util.find_spec("MDAnalysis") is not None
        )
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _split_residue_id(raw_res: str) -> tuple[str, str, str]:
    """Parse ProLIF residue labels such as 'ASP112.A' or 'PHE204' into (res_type, res_nr, chain)."""
    token = str(raw_res or "").strip()
    chain = "A"
    if "." in token:
        token, chain = token.rsplit(".", 1)
    elif ":" in token:
        token, chain = token.rsplit(":", 1)
    res_type = "".join(ch for ch in token if ch.isalpha()).upper() or "RES"
    res_nr = "".join(ch for ch in token if ch.isdigit() or ch == "-") or "0"
    return res_type, res_nr, chain.strip().upper() or "A"


def build_report_from_prolif_records(
    records: list[dict[str, Any]],
    *,
    ligand_id: str = "",
    ligand_name: str = "",
    receptor_name: str = "",
    pose_id: int = 1,
) -> PLIPReport:
    """Convert normalized ProLIF interaction dicts into a canonical CarbonDock PLIPReport."""
    interactions: list[InteractionRecord] = []
    for rec in records:
        raw_kind = str(rec.get("interaction") or rec.get("prolif_type") or "").strip()
        canon_kind = PROLIF_TO_CANONICAL_KIND.get(raw_kind, raw_kind.lower() or "hydrophobic")
        if "res_type" in rec and "res_nr" in rec:
            res_type = str(rec["res_type"]).upper()
            res_nr = str(rec["res_nr"])
            res_chain = str(rec.get("res_chain") or "A").upper()
        else:
            res_type, res_nr, res_chain = _split_residue_id(str(rec.get("residue") or ""))
        dist_raw = rec.get("distance")
        try:
            dist = float(dist_raw) if dist_raw is not None else 0.0
        except (TypeError, ValueError):
            dist = 0.0
        angle_raw = rec.get("angle")
        angle: float | None
        try:
            angle = float(angle_raw) if angle_raw is not None else None
        except (TypeError, ValueError):
            angle = None
        interactions.append(
            InteractionRecord(
                kind=canon_kind,
                res_type=res_type,
                res_nr=res_nr,
                res_chain=res_chain,
                distance=dist,
                angle=angle,
                detail=f"ProLIF {raw_kind}" if raw_kind else "ProLIF contact",
                extra={"backend": "prolif", "prolif_type": raw_kind},
            )
        )
    site = BindingSiteProfile(
        bsid="prolif_1",
        ligand_name=ligand_name or ligand_id or "LIG",
        ligand_type="SMALLMOLECULE",
        chain="Z",
        position="1",
        interactions=interactions,
    )
    return PLIPReport(
        ligand_id=ligand_id,
        ligand_name=ligand_name,
        receptor_name=receptor_name,
        pose_id=pose_id,
        version="prolif",
        binding_sites=[site],
    )


def _repair_mol_for_prolif(mol: Any, chem_mod: Any) -> Any:
    """Prune spurious extra bonds on over-valent hydrogens and sanitize gracefully for ProLIF."""
    if mol is None or not hasattr(mol, "GetAtoms"):
        return mol
    rw = chem_mod.RWMol(mol)
    conf = mol.GetConformer() if mol.GetNumConformers() > 0 else None
    bonds_to_remove: list[tuple[int, int]] = []
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() != 1 or atom.GetDegree() <= 1:
            continue
        h_idx = atom.GetIdx()
        h_pos = conf.GetAtomPosition(h_idx) if conf is not None else None
        neighbors: list[tuple[int, float, int]] = []
        for nb in atom.GetNeighbors():
            nb_idx = nb.GetIdx()
            if h_pos is not None and conf is not None:
                dist = float(h_pos.Distance(conf.GetAtomPosition(nb_idx)))
            else:
                dist = 0.0
            neighbors.append((0 if nb.GetAtomicNum() > 1 else 1, dist, nb_idx))
        neighbors.sort()
        # Keep exactly one shortest bond (preferring a heavy atom)
        for _rank, _dist, drop_idx in neighbors[1:]:
            edge = (min(h_idx, drop_idx), max(h_idx, drop_idx))
            if edge not in bonds_to_remove:
                bonds_to_remove.append(edge)
    for a_idx, b_idx in bonds_to_remove:
        rw.RemoveBond(a_idx, b_idx)

    repaired = rw.GetMol()
    try:
        chem_mod.SanitizeMol(repaired)
    except Exception:  # noqa: BLE001
        sanitize_flags = getattr(chem_mod, "SanitizeFlags", None)
        if sanitize_flags is not None:
            for mask in (
                sanitize_flags.SANITIZE_ALL ^ sanitize_flags.SANITIZE_PROPERTIES,
                sanitize_flags.SANITIZE_ALL ^ sanitize_flags.SANITIZE_PROPERTIES ^ sanitize_flags.SANITIZE_KEKULIZE,
            ):
                try:
                    chem_mod.SanitizeMol(repaired, sanitizeOps=mask)
                    break
                except Exception:  # noqa: BLE001
                    continue
        if hasattr(repaired, "UpdatePropertyCache"):
            repaired.UpdatePropertyCache(strict=False)
    return repaired


def _load_receptor_for_prolif(rec_path: Path, plf: Any, mda: Any, chem_mod: Any) -> Any:
    """Load receptor via MDAnalysis, falling back to RDKit PDB + H-valence repair when guessing fails."""
    try:
        u = mda.Universe(str(rec_path))
        return plf.Molecule.from_mda(u)
    except Exception:  # noqa: BLE001
        rd_rec = chem_mod.MolFromPDBFile(str(rec_path), removeHs=False, sanitize=False)
        if rd_rec is None:
            rd_rec = chem_mod.MolFromPDBFile(
                str(rec_path),
                removeHs=False,
                proximityBonding=False,
                sanitize=False,
            )
        if rd_rec is None:
            raise ValueError(f"RDKit could not parse receptor PDB for ProLIF: {rec_path}")
        rd_rec = _repair_mol_for_prolif(rd_rec, chem_mod)
        return plf.Molecule.from_rdkit(rd_rec)


def _load_ligand_mol(path: Path, chem_mod: Any) -> Any:
    """Load a ligand pose with RDKit, retrying without strict sanitize + H-valence repair if needed."""
    ext = path.suffix.lower()
    if ext in {".sdf", ".sd", ".mol"}:
        rd_mol = chem_mod.MolFromMolFile(str(path), removeHs=False)
        if rd_mol is None:
            try:
                raw = chem_mod.MolFromMolFile(str(path), removeHs=False, sanitize=False)
                if raw is not None:
                    rd_mol = _repair_mol_for_prolif(raw, chem_mod)
            except TypeError:
                pass
        return rd_mol
    if ext == ".mol2":
        rd_mol = chem_mod.MolFromMol2File(str(path), removeHs=False)
        if rd_mol is None:
            try:
                raw = chem_mod.MolFromMol2File(str(path), removeHs=False, sanitize=False)
                if raw is not None:
                    rd_mol = _repair_mol_for_prolif(raw, chem_mod)
            except TypeError:
                pass
        return rd_mol
    rd_mol = chem_mod.MolFromPDBFile(str(path), removeHs=False)
    if rd_mol is None:
        try:
            raw = chem_mod.MolFromPDBFile(str(path), removeHs=False, sanitize=False)
            if raw is not None:
                rd_mol = _repair_mol_for_prolif(raw, chem_mod)
        except TypeError:
            pass
    return rd_mol


def analyze_pose_prolif(
    receptor_pdb: Path | str,
    ligand_pose_path: Path | str,
    *,
    ligand_sdf_path: Path | str | None = None,
    ligand_id: str = "",
    ligand_name: str = "",
    receptor_name: str = "",
    pose_id: int = 1,
    interaction_preset: str = "default",
    vicinity_cutoff: float = 6.0,
    count: bool = False,
    implicit_hydrogens: bool = False,
) -> PLIPReport:
    """Compute standardized protein-ligand interactions using optional ProLIF + MDAnalysis.

    Prefers ``ligand_sdf_path`` (authoritative prepared SDF with preserved bond orders)
    when provided and present on disk.
    """
    if not has_prolif():
        raise RuntimeError(
            "Optional ProLIF backend is not installed (requires prolif + MDAnalysis). "
            "Install it from Environment -> Plugins or run: carbondock-cli install-tool prolif"
        )
    import MDAnalysis as mda  # type: ignore[import-not-found]
    import prolif as plf  # type: ignore[import-not-found]
    from rdkit import Chem

    rec_path = Path(receptor_pdb)
    if not rec_path.is_file():
        raise FileNotFoundError(f"Receptor file not found: {rec_path}")

    sdf_cand = Path(ligand_sdf_path) if ligand_sdf_path is not None else None
    if sdf_cand is not None and sdf_cand.is_file():
        lig_path = sdf_cand
    else:
        lig_path = Path(ligand_pose_path)
    if not lig_path.is_file():
        raise FileNotFoundError(f"Ligand pose file not found: {lig_path}")

    prot = _load_receptor_for_prolif(rec_path, plf, mda, Chem)

    rd_mol = _load_ligand_mol(lig_path, Chem)
    if rd_mol is None and sdf_cand is not None and lig_path == sdf_cand:
        fallback_path = Path(ligand_pose_path)
        if fallback_path.is_file():
            rd_mol = _load_ligand_mol(fallback_path, Chem)
    if rd_mol is None:
        raise ValueError(f"RDKit could not parse ligand pose for ProLIF: {lig_path}")
    rd_mol = _repair_mol_for_prolif(rd_mol, Chem)
    lig_mol = plf.Molecule.from_rdkit(rd_mol)

    preset = str(interaction_preset or "default").strip().lower()
    resolved_interactions: Any = None
    if preset == "all":
        resolved_interactions = "all"
    elif preset == "extended":
        avail = set(plf.Fingerprint.list_available()) if hasattr(plf.Fingerprint, "list_available") else set()
        base_set = [
            "Hydrophobic", "HBDonor", "HBAcceptor", "PiStacking",
            "Anionic", "Cationic", "CationPi", "PiCation", "VdWContact",
            "XBAcceptor", "XBDonor", "MetalAcceptor", "MetalDonor",
        ]
        resolved_interactions = [k for k in base_set if not avail or k in avail]
    fp = plf.Fingerprint(
        interactions=resolved_interactions,
        count=bool(count),
        vicinity_cutoff=float(vicinity_cutoff),
        implicit_hydrogens=bool(implicit_hydrogens),
    )
    fp.run_from_iterable([lig_mol], prot)
    df = fp.to_dataframe()
    records: list[dict[str, Any]] = []
    if len(df) > 0:
        row = df.iloc[0]
        for col, present in row.items():
            if not bool(present):
                continue
            if isinstance(col, tuple) and len(col) >= 3:
                _lig_lbl, prot_lbl, inter_name = col[0], col[1], col[2]
                records.append({"residue": str(prot_lbl), "interaction": str(inter_name), "distance": 0.0})
    return build_report_from_prolif_records(
        records,
        ligand_id=ligand_id,
        ligand_name=ligand_name,
        receptor_name=receptor_name or rec_path.stem,
        pose_id=pose_id,
    )


def _contact_keys(report: PLIPReport) -> set[tuple[str, str, str]]:
    keys: set[tuple[str, str, str]] = set()
    for inter in report.all_interactions():
        keys.add((inter.kind.strip().lower(), inter.res_chain.strip().upper(), str(inter.res_nr).strip()))
    return keys


def reconcile_interactions(plip_report: PLIPReport, prolif_report: PLIPReport) -> dict[str, Any]:
    """Compare PLIP and ProLIF contacts using canonical (kind, chain, res_nr) keys."""
    plip_keys = _contact_keys(plip_report)
    prolif_keys = _contact_keys(prolif_report)
    agreed = sorted(plip_keys & prolif_keys)
    plip_only = sorted(plip_keys - prolif_keys)
    prolif_only = sorted(prolif_keys - plip_keys)
    union_n = len(plip_keys | prolif_keys)
    agreement_pct = round(100.0 * len(agreed) / float(union_n), 1) if union_n else 100.0
    return {
        "agreed": [f"{c}:{r}:{k}" for k, c, r in agreed],
        "plip_only": [f"{c}:{r}:{k}" for k, c, r in plip_only],
        "prolif_only": [f"{c}:{r}:{k}" for k, c, r in prolif_only],
        "agreement_pct": agreement_pct,
        "note": (
            "PLIP and ProLIF use distinct geometric angle/distance cutoffs; minor differences "
            "(especially for hydrophobic vs VdW contacts) are expected."
        ),
    }


def build_consensus_interaction_report(
    plip_report: PLIPReport,
    prolif_report: PLIPReport,
) -> tuple[PLIPReport, dict[str, Any]]:
    """Build a reconciled PLIP+ProLIF consensus report tagging agreed and unique contacts."""
    recon = reconcile_interactions(plip_report, prolif_report)
    agreed_keys = set(recon["agreed"])
    plip_only_keys = set(recon["plip_only"])
    prolif_only_keys = set(recon["prolif_only"])

    def _key_str(inter: InteractionRecord) -> str:
        return f"{inter.res_chain.strip().upper()}:{str(inter.res_nr).strip()}:{inter.kind.strip().lower()}"

    combined: list[InteractionRecord] = []
    for inter in plip_report.all_interactions():
        ks = _key_str(inter)
        if ks in agreed_keys:
            tag, flag = "[Agreed]", "agreed"
        elif ks in plip_only_keys:
            tag, flag = "[PLIP only]", "plip_only"
        else:
            tag, flag = "[PLIP]", "plip_only"
        combined.append(
            InteractionRecord(
                kind=inter.kind,
                res_type=inter.res_type,
                res_nr=inter.res_nr,
                res_chain=inter.res_chain,
                distance=inter.distance,
                angle=inter.angle,
                detail=f"{tag} {inter.detail}".strip(),
                extra={**dict(inter.extra), "agreement": flag},
            )
        )

    for inter in prolif_report.all_interactions():
        if _key_str(inter) not in prolif_only_keys:
            continue
        combined.append(
            InteractionRecord(
                kind=inter.kind,
                res_type=inter.res_type,
                res_nr=inter.res_nr,
                res_chain=inter.res_chain,
                distance=inter.distance,
                angle=inter.angle,
                detail=f"[ProLIF only] {inter.detail}".strip(),
                extra={**dict(inter.extra), "agreement": "prolif_only"},
            )
        )

    site = BindingSiteProfile(
        bsid="consensus_1",
        ligand_name=plip_report.ligand_name or prolif_report.ligand_name or "LIG",
        ligand_type="SMALLMOLECULE",
        chain="Z",
        position="1",
        interactions=combined,
    )
    consensus_report = PLIPReport(
        ligand_id=plip_report.ligand_id or prolif_report.ligand_id,
        ligand_name=plip_report.ligand_name or prolif_report.ligand_name,
        receptor_name=plip_report.receptor_name or prolif_report.receptor_name,
        pose_id=plip_report.pose_id or prolif_report.pose_id,
        version="consensus",
        binding_sites=[site],
    )
    return consensus_report, recon
