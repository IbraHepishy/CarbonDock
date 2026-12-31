"""Cross-platform receptor preparation (PDB2PQR 3.x + metals + Meeko/OpenBabel PDBQT)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
from typing import Any, Callable

from carbondock.chemistry.structure import (
    METAL_PROPERTIES,
    STANDARD_AA,
    StructureInfo,
    _parse_sel_key,
    merge_metals_into_pqr,
    resolve_altlocs,
    sanitize_receptor_pdbqt,
)
from carbondock.core.models import Project, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import TaskRunner, TaskSpec


def _resolve_metals_to_keep(receptor: Receptor, info: StructureInfo) -> list[tuple[str, str, float]]:
    """Build list of (chain, res_label, charge) for selected Zn and non-Zn metal ions."""
    selected: list[tuple[str, str, float]] = []
    chain_filter = set(receptor.selected_chains) if receptor.selected_chains else None

    def _charge_for(chain: str, res_name: str, res_seq: str, existing: float) -> float:
        res_label = f"{res_name}{res_seq}"
        sel_key = f"{chain}:{res_name}:{res_seq}"
        elem = re.sub(r"[^A-Za-z]", "", res_label[:3]).upper()
        if sel_key in receptor.custom_metal_charges:
            return float(receptor.custom_metal_charges[sel_key])
        if elem in receptor.custom_metal_charges:
            return float(receptor.custom_metal_charges[elem])
        if existing != 0.0:
            return existing
        if elem in METAL_PROPERTIES:
            return METAL_PROPERTIES[elem][0]
        return 0.0

    if receptor.metal_selection_explicit:
        het_metals = info.classify_hetatms(receptor.selected_chains or None)["metals"]
        kept_keys = {k for s in receptor.kept_metals if (k := _parse_sel_key(s)) is not None}
        for m in het_metals:
            key = (m.chain, m.res_name, m.res_seq)
            if key in kept_keys:
                res_label = f"{m.res_name}{m.res_seq}"
                selected.append((m.chain, res_label, _charge_for(m.chain, m.res_name, m.res_seq, m.default_charge)))
        return selected

    for chain, res_label, chg in info.zn_atoms:
        if chain_filter is not None and chain not in chain_filter:
            continue
        match = re.match(r"^([A-Za-z]+)(-?\d+[A-Za-z]?)$", res_label)
        rn, rs = (match.group(1), match.group(2)) if match else (res_label[:2], res_label[2:])
        selected.append((chain, res_label, _charge_for(chain, rn, rs, chg)))

    if receptor.keep_metals:
        for chain, res_label, chg in info.metals:
            if chain_filter is not None and chain not in chain_filter:
                continue
            match = re.match(r"^([A-Za-z]+)(-?\d+[A-Za-z]?)$", res_label)
            rn, rs = (match.group(1), match.group(2)) if match else (res_label[:2], res_label[2:])
            selected.append((chain, res_label, _charge_for(chain, rn, rs, chg)))

    return selected


def _resolve_waters_to_keep(
    receptor: Receptor,
    info: StructureInfo,
    project: Project | None = None,
) -> list[tuple[str, str, str]]:
    """Identify crystallographic water residues within receptor.water_distance_cutoff of the site."""
    if not receptor.keep_waters:
        return []
    chain_list = receptor.selected_chains or None
    ref_coords: list[tuple[float, float, float]] = []

    if receptor.water_reference_selection:
        ref_coords = info.coords_for_selection(receptor.water_reference_selection)

    if not ref_coords and project is not None and project.reference_ligand is not None:
        ref_path = Path(project.reference_ligand)
        if ref_path.is_file():
            ref_info = StructureInfo(ref_path)
            ref_coords = [a.coords for a in ref_info.atoms if not a.is_hydrogen]

    if not ref_coords:
        ligs = info.classify_hetatms(chain_list)["ligands"]
        if ligs:
            ref_coords = info.coords_for_selection(ligs[0].selection)

    if not ref_coords:
        return []

    return info.waters_within_distance(
        ref_coords,
        cutoff=receptor.water_distance_cutoff,
        selected_chains=chain_list,
    )


def _write_clean_receptor_pdb(
    info: StructureInfo,
    out_pdb: Path,
    metals_to_keep: list[tuple[str, str, float]],
    *,
    selected_chains: list[str] | None = None,
    kept_cofactors: list[str] | None = None,
    kept_waters: list[tuple[str, str, str]] | None = None,
) -> Path:
    """Keep selected protein chains, cofactors, metals, and waters; drop ligands & resolve altlocs."""
    chain_filter = set(selected_chains) if selected_chains else None
    keep_metal_keys = {(chain, res_label) for chain, res_label, _chg in metals_to_keep}
    keep_cof_keys = {k for s in (kept_cofactors or []) if (k := _parse_sel_key(s)) is not None}
    keep_wat_keys = set(kept_waters or [])

    raw_kept = []
    for atom in info.atoms:
        if chain_filter is not None and atom.chain not in chain_filter:
            continue
        res_upper = atom.res_name.upper()
        if atom.record == "ATOM" and res_upper in STANDARD_AA:
            raw_kept.append(atom)
        elif (atom.chain, f"{atom.res_name}{atom.res_seq}") in keep_metal_keys:
            raw_kept.append(atom)
        elif atom.residue_key in keep_cof_keys:
            raw_kept.append(atom)
        elif atom.residue_key in keep_wat_keys:
            raw_kept.append(atom)

    kept = resolve_altlocs(raw_kept)
    lines = []
    for idx, atom in enumerate(kept, start=1):
        atom.serial = idx
        lines.append(atom.format_pdb_line())
    lines.append("END\n")
    out_pdb.write_text("".join(lines), encoding="utf-8")
    return out_pdb


def has_pdbfixer() -> bool:
    """Return True if optional PDBFixer + OpenMM are importable."""
    import importlib.util

    try:
        return (
            importlib.util.find_spec("pdbfixer") is not None
            and importlib.util.find_spec("openmm") is not None
        )
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def inspect_missing_receptor_features(
    pdb_path: Path | str,
    *,
    site_coords: list[tuple[float, float, float]] | None = None,
    selected_chains: list[str] | None = None,
) -> dict[str, Any]:
    """Inspect missing atoms, chain breaks, altlocs, and non-standard residues (uses PDBFixer if available)."""
    src = Path(pdb_path)
    info = StructureInfo(src)
    health = info.inspect_health(selected_chains, site_coords=site_coords)
    altloc_warnings = [w for w in health.warnings if "altloc" in w.lower() or "alternate" in w.lower()]
    chain_break_warnings = [w for w in health.warnings if "break" in w.lower() or "gap" in w.lower()]
    result: dict[str, Any] = {
        "pdbfixer_available": has_pdbfixer(),
        "missing_residues": [],
        "missing_atoms": [],
        "nonstandard_residues": [],
        "altloc_residues": list(health.altloc_residues),
        "altloc_warnings": altloc_warnings,
        "chain_break_warnings": chain_break_warnings,
        "chain_breaks": list(health.chain_breaks),
        "missing_sidechain_atoms": list(health.missing_sidechain_atoms),
        "pocket_issues": list(health.pocket_issues),
        "distal_issues": list(health.distal_issues),
        "repair_recommendation": health.repair_recommendation,
        "site_reference_used": health.site_reference_used,
    }
    if not result["pdbfixer_available"] or not src.is_file():
        return result
    try:
        from pdbfixer import PDBFixer  # type: ignore[import-not-found]

        fixer = PDBFixer(filename=str(src))
        fixer.findMissingResidues()
        fixer.findNonstandardResidues()
        fixer.findMissingAtoms()
        result["missing_residues"] = [
            {"chain": str(k[0]), "position": int(k[1]), "residues": list(v)}
            for k, v in (fixer.missingResidues or {}).items()
        ]
        result["missing_atoms"] = [
            f"{res.chain.id}:{res.name}{res.id} ({', '.join(a.name for a in atoms)})"
            for res, atoms in (fixer.missingAtoms or {}).items()
        ]
        result["nonstandard_residues"] = [
            f"{res.chain.id}:{res.name}{res.id} -> {std}"
            for res, std in (fixer.nonstandardResidues or [])
        ]
    except Exception:  # noqa: BLE001
        pass
    return result


def _format_sample(items: list[str], limit: int = 5) -> str:
    if not items:
        return ""
    preview = ", ".join(items[:limit])
    return f"{preview}, +{len(items) - limit} more" if len(items) > limit else preview


def repair_receptor_with_pdbfixer(
    input_pdb: Path | str,
    output_pdb: Path | str,
    *,
    add_missing_atoms: bool = True,
    add_missing_residues: bool = False,
    replace_nonstandard: bool = False,
    resolve_altlocs_first: bool = False,
) -> tuple[Path, list[str]]:
    """Explicit opt-in receptor repair via PDBFixer (never mutates active site silently)."""
    if not has_pdbfixer():
        raise RuntimeError(
            "PDBFixer and OpenMM are not installed. Install with: conda install -c conda-forge pdbfixer openmm"
        )
    src = Path(input_pdb)
    out = Path(output_pdb)
    if not src.is_file():
        raise FileNotFoundError(f"Receptor file not found: {src}")

    from openmm.app import PDBFile  # type: ignore[import-not-found]
    from pdbfixer import PDBFixer  # type: ignore[import-not-found]

    actions: list[str] = []
    out.parent.mkdir(parents=True, exist_ok=True)
    work_src = src
    tmp_altloc: Path | None = None

    try:
        if resolve_altlocs_first:
            info = StructureInfo(src)
            health = info.inspect_health()
            n_alt = len(health.altloc_residues)
            if n_alt > 0:
                kept = resolve_altlocs(list(info.atoms))
                tmp_altloc = out.parent / f".{out.stem}_altloc_tmp.pdb"
                lines = []
                for idx, atom in enumerate(kept, start=1):
                    atom.serial = idx
                    lines.append(atom.format_pdb_line())
                lines.append("END\n")
                tmp_altloc.write_text("".join(lines), encoding="utf-8")
                work_src = tmp_altloc
                actions.append(
                    f"Resolved alternate conformations on {n_alt} residue(s) [{_format_sample(health.altloc_residues)}]"
                )
            else:
                actions.append("No alternate conformations found to resolve")

        fixer = PDBFixer(filename=str(work_src))
        if replace_nonstandard:
            fixer.findNonstandardResidues()
            ns_list = list(fixer.nonstandardResidues or [])
            if ns_list:
                labels = [f"{res.chain.id}:{res.name}{res.id}->{std}" for res, std in ns_list]
                fixer.replaceNonstandardResidues()
                actions.append(f"Replaced {len(ns_list)} non-standard residue(s) [{_format_sample(labels)}]")
            else:
                actions.append("No non-standard residues found to replace")

        if add_missing_residues:
            fixer.findMissingResidues()
            n_seg = len(fixer.missingResidues or {})
            if n_seg > 0:
                seg_labels = [
                    f"{k[0]}:{k[1]}({len(v)} res)"
                    for k, v in (fixer.missingResidues or {}).items()
                ]
                actions.append(
                    f"Built {n_seg} missing residue segment(s) [{_format_sample(seg_labels)}]"
                )
            else:
                actions.append("No missing residue segments found to build")
        else:
            # Critical: explicitly clear missingResidues so addMissingAtoms() never
            # silently grafts unminimized clashing loop segments.
            fixer.missingResidues = {}

        if add_missing_atoms or add_missing_residues:
            fixer.findMissingAtoms()
            miss_map = dict(fixer.missingAtoms or {})
            n_miss = len(miss_map)
            miss_labels = [f"{res.chain.id}:{res.name}{res.id}" for res in miss_map]
            fixer.addMissingAtoms()
            if add_missing_atoms:
                if n_miss > 0:
                    actions.append(
                        f"Added missing heavy atoms on {n_miss} residue(s) [{_format_sample(miss_labels)}]"
                    )
                else:
                    actions.append("No missing heavy atoms found")

        with open(out, "w", encoding="utf-8") as handle:
            PDBFile.writeFile(fixer.topology, fixer.positions, handle, keepIds=True)
    finally:
        if tmp_altloc is not None and tmp_altloc.exists():
            tmp_altloc.unlink(missing_ok=True)
    return out, actions


_PROPKA_SUMMARY_RE = re.compile(
    r"^\s*([A-Z]{3}|N\+|C\-)\s*(-?\d+[A-Za-z]?)\s+([A-Za-z0-9_])\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)"
)
_PROPKA_PI_RE = re.compile(
    r"The pI is\s+(-?\d+\.\d+)\s+\(folded\)\s+and\s+(-?\d+\.\d+)\s+\(unfolded\)"
)
_PROPKA_VER_RE = re.compile(r"\bpropka\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)\b", re.IGNORECASE)


def _infer_applied_state(res_name: str, atom_names: set[str], pka: float, ph: float) -> str:
    """Infer protonation/tautomer state applied by PDB2PQR from PQR atom names."""
    rn = res_name.strip().upper()
    if rn in {"HIS", "HID", "HIE", "HIP"}:
        has_hd1 = "HD1" in atom_names
        has_he2 = "HE2" in atom_names
        if has_hd1 and has_he2:
            return "HIP"
        if has_hd1:
            return "HID"
        if has_he2:
            return "HIE"
        return rn
    if rn in {"ASP", "ASH"}:
        return "ASH" if ("HD1" in atom_names or "HD2" in atom_names) else "ASP"
    if rn in {"GLU", "GLH"}:
        return "GLH" if ("HE1" in atom_names or "HE2" in atom_names) else "GLU"
    if rn in {"CYS", "CYM", "CYX"}:
        if "HG" in atom_names:
            return "CYS"
        return "CYM" if pka < ph else "CYX"
    if rn in {"LYS", "LYN"}:
        hz = {a for a in atom_names if a.startswith("HZ")}
        return "LYN" if (hz and len(hz) < 3) else "LYS"
    if rn in {"TYR", "TYM"}:
        if atom_names and "HH" not in atom_names:
            return "TYM"
        return "TYR"
    return rn


def parse_pdb2pqr_titration_log(
    pqr_path: Path | str,
    log_path: Path | str | None = None,
    *,
    ph: float = 7.4,
    forcefield: str = "AMBER",
) -> dict[str, Any]:
    """Parse PDB2PQR/PROPKA .log and output .pqr into a structured titration summary."""
    pp = Path(pqr_path)
    lp = Path(log_path) if log_path is not None else pp.with_suffix(".log")

    # Collect applied atom names per (chain, res_seq) from output PQR
    pqr_atoms: dict[tuple[str, str], set[str]] = {}
    if pp.is_file():
        for ln in pp.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.startswith(("ATOM  ", "HETATM")):
                continue
            atom_name = ln[12:16].strip().upper()
            chain = ln[21:22].strip()
            res_seq = ln[22:27].strip()
            if atom_name and res_seq:
                pqr_atoms.setdefault((chain, res_seq), set()).add(atom_name)
                # Also index digits-only key in case insertion code formatting varies
                digits = re.match(r"^-?\d+", res_seq)
                if digits and digits.group(0) != res_seq:
                    pqr_atoms.setdefault((chain, digits.group(0)), set()).add(atom_name)

    propka_version = ""
    folded_pi: float | None = None
    unfolded_pi: float | None = None
    warnings: list[str] = []
    seen_warn: set[str] = set()
    residues: list[dict[str, Any]] = []
    summary_counts: dict[str, int] = {
        "HID": 0, "HIE": 0, "HIP": 0, "ASH": 0, "GLH": 0, "CYM": 0, "CYX": 0, "LYN": 0, "TYM": 0,
    }
    in_summary = False
    if lp.is_file():
        for raw in lp.read_text(encoding="utf-8", errors="replace").splitlines():
            if not propka_version:
                vm = _PROPKA_VER_RE.search(raw)
                if vm:
                    propka_version = vm.group(1)
            pm = _PROPKA_PI_RE.search(raw)
            if pm:
                folded_pi = float(pm.group(1))
                unfolded_pi = float(pm.group(2))
            if "WARNING:" in raw and len(warnings) < 25:
                wtxt = raw.split("WARNING:", 1)[1].strip()
                # Drop trailing Python module:lineno:func prefix if present
                wtxt = re.sub(r"^[A-Za-z0-9_]+\.py:\d+:[A-Za-z0-9_]+:", "", wtxt).strip()
                if wtxt and wtxt not in seen_warn:
                    seen_warn.add(wtxt)
                    warnings.append(wtxt)
            if "SUMMARY OF THIS PREDICTION" in raw:
                in_summary = True
                continue
            if in_summary:
                if raw.strip().startswith("---") or "Free energy of" in raw or "The pI is" in raw:
                    if residues:
                        in_summary = False
                    continue
                if "model-pKa" in raw:
                    continue
                rm = _PROPKA_SUMMARY_RE.match(raw)
                if not rm:
                    continue
                rname, rseq, chain, pka_s, mpka_s = rm.groups()
                pka_val = float(pka_s)
                mpka_val = float(mpka_s)
                rname_u = rname.strip().upper()
                # Skip heteroatom ligand entries (not titratable protein states)
                if rname_u not in {"ASP", "GLU", "HIS", "CYS", "LYS", "TYR", "ARG", "N+", "C-", "ASH", "GLH", "HID", "HIE", "HIP", "CYM", "CYX", "LYN", "TYM"}:
                    continue
                atoms = pqr_atoms.get((chain, rseq), set())
                state = _infer_applied_state(rname_u, atoms, pka_val, ph)
                if state in summary_counts:
                    summary_counts[state] += 1
                non_canon = state in {"HIP", "ASH", "GLH", "CYM", "LYN", "TYM"} or rname_u in {"HIS", "HID", "HIE", "HIP"}
                borderline = abs(pka_val - ph) <= 1.0
                residues.append(
                    {
                        "res_name": rname_u,
                        "res_seq": rseq,
                        "chain": chain,
                        "assigned_state": state,
                        "pka": round(pka_val, 2),
                        "model_pka": round(mpka_val, 2),
                        "delta_pka": round(pka_val - mpka_val, 2),
                        "non_canonical": non_canon,
                        "borderline": borderline,
                    }
                )

    non_canonical_count = sum(1 for r in residues if r["non_canonical"])
    borderline_count = sum(1 for r in residues if r["borderline"])
    return {
        "backend": "PDB2PQR + PROPKA",
        "ph": round(float(ph), 2),
        "forcefield": forcefield,
        "propka_version": propka_version,
        "log_path": str(lp) if lp.is_file() else "",
        "folded_pi": folded_pi,
        "unfolded_pi": unfolded_pi,
        "total_titrated": len(residues),
        "summary_counts": summary_counts,
        "non_canonical_count": non_canonical_count,
        "borderline_count": borderline_count,
        "residues": residues,
        "warnings": warnings,
    }


def _apply_pqr_charges_to_pdbqt(pqr_path: Path, pdbqt_path: Path) -> int:
    """Transfer PDB2PQR AMBER partial charges onto zero-charged lines of a fallback PDBQT."""
    if not pqr_path.is_file() or not pdbqt_path.is_file():
        return 0

    by_full: dict[tuple[str, str, str], float] = {}
    by_res_atom: dict[tuple[str, str], float] = {}
    for line in pqr_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(("ATOM  ", "HETATM")) or len(line) < 54:
            continue
        atom_name = line[12:16].strip().upper()
        chain = line[21:22].strip().upper()
        res_seq = line[22:26].strip()
        tail = line[54:].split()
        if len(tail) < 2:
            # Handle lines where coordinates abut without spaces via whitespace fallback
            parts = line.split()
            if len(parts) < 4:
                continue
            charge_tok = parts[-2]
        else:
            charge_tok = tail[0]
        try:
            chg = float(charge_tok)
        except ValueError:
            continue
        if atom_name and res_seq:
            by_full[(chain, res_seq, atom_name)] = chg
            by_res_atom.setdefault((res_seq, atom_name), chg)

    if not by_full and not by_res_atom:
        return 0

    updated = 0
    out_lines: list[str] = []
    for line in pdbqt_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(("ATOM  ", "HETATM")) and len(line) >= 76:
            try:
                cur_chg = float(line[70:76].strip() or "0")
            except ValueError:
                cur_chg = 0.0
            if abs(cur_chg) < 1e-5:
                atom_name = line[12:16].strip().upper()
                chain = line[21:22].strip().upper()
                res_seq = line[22:26].strip()
                new_chg = by_full.get((chain, res_seq, atom_name))
                if new_chg is None:
                    new_chg = by_res_atom.get((res_seq, atom_name))
                if new_chg is not None and abs(new_chg) >= 1e-5:
                    line = f"{line[:70]}{new_chg:6.3f}{line[76:]}"
                    updated += 1
        out_lines.append(line)

    if updated > 0:
        pdbqt_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return updated


def prepare_receptor(
    receptor: Receptor,
    output_dir: Path | str,
    ph: float = 7.4,
    forcefield: str = "AMBER",
    tools: ToolRegistry | None = None,
    runner: TaskRunner | None = None,
    project: Project | None = None,
    on_log: Callable[[str, str], None] | None = None,
) -> Receptor:
    """Prepare a receptor PDB/PDBQT for docking without calling os.chdir()."""
    def _log(level: str, msg: str) -> None:
        if on_log is not None:
            on_log(level, msg)

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tools = tools or ToolRegistry()
    runner = runner or TaskRunner()

    src = Path(receptor.source_path)
    if not src.is_file():
        raise FileNotFoundError(f"Receptor file not found: {src}")

    info = StructureInfo(src)
    receptor.het_residues = info.het_residues
    receptor.zn_atoms = info.zn_atoms
    receptor.metals = info.metals
    receptor.health_warnings = info.inspect_health(receptor.selected_chains or None).warnings

    if src.suffix.lower() == ".pdbqt" or not receptor.needs_preparation:
        receptor.needs_preparation = False
        target_pdbqt = out_dir / f"{receptor.name}.pdbqt"
        if src.resolve() != target_pdbqt.resolve():
            shutil.copy2(src, target_pdbqt)
        target_pdb = out_dir / f"{receptor.name}_h.pdb"
        info.save_as_pdb(target_pdb)
        receptor.prepared_pdbqt = target_pdbqt
        receptor.prepared_pdb = target_pdb
        receptor.titration_log = {
            "backend": "prebuilt PDBQT",
            "ph": round(float(ph), 2),
            "note": "Skipped protonation (prebuilt PDBQT input)",
            "total_titrated": 0,
            "summary_counts": {},
            "non_canonical_count": 0,
            "borderline_count": 0,
            "residues": [],
            "warnings": [],
        }
        _log("info", f"Receptor '{receptor.name}': using prebuilt PDBQT (skipped protonation).")
        return receptor

    selected_chains = receptor.selected_chains or None
    metals_to_keep = _resolve_metals_to_keep(receptor, info)
    kept_cofactors = list(receptor.kept_cofactors)
    kept_waters = _resolve_waters_to_keep(receptor, info, project=project)

    chain_desc = ", ".join(selected_chains) if selected_chains else "all"
    _log(
        "process",
        f"Receptor '{receptor.name}' curation: chains=[{chain_desc}], "
        f"cofactors={len(kept_cofactors)}, metals={len(metals_to_keep)}, waters={len(kept_waters)}"
        + (f", warnings={len(receptor.health_warnings)}" if receptor.health_warnings else ""),
    )

    clean_src = out_dir / f"{receptor.name}_input.pdb"
    _write_clean_receptor_pdb(
        info,
        clean_src,
        metals_to_keep,
        selected_chains=selected_chains,
        kept_cofactors=kept_cofactors,
        kept_waters=kept_waters,
    )

    prepared_pdb = out_dir / f"{receptor.name}_h.pdb"
    pqr_path = out_dir / f"{receptor.name}_h.pqr"

    pdb2pqr = tools.find_executable("pdb2pqr") or tools.find_executable("pdb2pqr30")
    obabel = tools.find_executable("obabel")

    obabel_env = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "1")}

    used_pdb2pqr = False
    pdb2pqr_err = ""
    if pdb2pqr is not None:
        cmd = [
            str(pdb2pqr),
            f"--ff={forcefield}",
            "--titration-state-method=propka",
            f"--with-ph={ph:.2f}",
            "--drop-water",
            "--keep-chain",
            str(clean_src),
            str(pqr_path),
        ]
        res = runner.run(TaskSpec(name=f"pdb2pqr:{receptor.name}", command=cmd, cwd=out_dir))
        if res.ok and pqr_path.is_file() and pqr_path.stat().st_size > 0:
            merge_metals_into_pqr(
                clean_src,
                pqr_path,
                prepared_pdb,
                metals=metals_to_keep,
                kept_cofactors=kept_cofactors,
                kept_waters=kept_waters,
                selected_chains=selected_chains,
            )
            receptor.pqr_path = pqr_path
            receptor.titration_log = parse_pdb2pqr_titration_log(pqr_path, ph=ph, forcefield=forcefield)
            used_pdb2pqr = True
            sc = receptor.titration_log.get("summary_counts", {})
            _log(
                "process",
                f"Receptor '{receptor.name}' protonation: PDB2PQR + PROPKA ({forcefield}, pH {ph:.2f})"
                f" | HID={sc.get('HID', 0)} HIE={sc.get('HIE', 0)} HIP={sc.get('HIP', 0)} "
                f"ASH={sc.get('ASH', 0)} GLH={sc.get('GLH', 0)} borderline={receptor.titration_log.get('borderline_count', 0)}",
            )
            if project is not None:
                project.record_tool("pdb2pqr")
        else:
            last_err = (res.stderr or res.error or "failed").strip().splitlines()
            pdb2pqr_err = last_err[-1] if last_err else "failed"
    else:
        pdb2pqr_err = "pdb2pqr not found"

    if not used_pdb2pqr:
        if obabel is not None:
            cmd = [
                str(obabel),
                str(clean_src),
                "-O",
                str(prepared_pdb),
                "-p",
                f"{ph:.2f}",
            ]
            res = runner.run(TaskSpec(name=f"obabel_rec_h:{receptor.name}", command=cmd, cwd=out_dir, env=obabel_env))
            if not res.ok or not prepared_pdb.is_file() or prepared_pdb.stat().st_size == 0:
                raise RuntimeError(res.stderr or res.error or "Receptor protonation via obabel failed")
            receptor.titration_log = {
                "backend": "Open Babel fallback",
                "ph": round(float(ph), 2),
                "forcefield": forcefield,
                "note": pdb2pqr_err,
                "total_titrated": 0,
                "summary_counts": {},
                "non_canonical_count": 0,
                "borderline_count": 0,
                "residues": [],
                "warnings": [],
            }
            _log(
                "warning",
                f"Receptor '{receptor.name}' protonation: Open Babel fallback (pH {ph:.2f}; PDB2PQR: {pdb2pqr_err})",
            )
            if project is not None:
                project.record_tool("obabel")
        else:
            shutil.copy2(clean_src, prepared_pdb)
            _log("warning", f"Receptor '{receptor.name}' protonation skipped (neither PDB2PQR nor Open Babel found).")

    prepared_pdbqt = out_dir / f"{receptor.name}_h.pdbqt"
    mk_rec = tools.find_executable("mk_prepare_receptor.py") or tools.find_executable("mk_prepare_receptor")
    converted = False
    mk_reason = ""
    if mk_rec is not None:
        out_prefix = out_dir / f"{receptor.name}_h"
        cmd_mk = [str(mk_rec), "-i", str(prepared_pdb), "-o", str(out_prefix), "-p"]
        res_mk = runner.run(TaskSpec(name=f"meeko_rec:{receptor.name}", command=cmd_mk, cwd=out_dir))
        if res_mk.ok and prepared_pdbqt.is_file() and prepared_pdbqt.stat().st_size > 0:
            converted = True
            _log("process", f"Receptor '{receptor.name}' PDBQT: Meeko (mk_prepare_receptor)")
            if project is not None:
                project.record_tool("meeko")
        else:
            last_mk = (res_mk.stderr or res_mk.error or "failed").strip().splitlines()
            mk_reason = last_mk[-1] if last_mk else "failed"
    else:
        mk_reason = "mk_prepare_receptor not installed"

    if not converted:
        if obabel is None:
            raise RuntimeError("Neither mk_prepare_receptor nor obabel is available to create receptor PDBQT")
        cmd_qt = [str(obabel), str(prepared_pdb), "-O", str(prepared_pdbqt), "-xr"]
        res_qt = runner.run(TaskSpec(name=f"obabel_rec_pdbqt:{receptor.name}", command=cmd_qt, cwd=out_dir, env=obabel_env))
        if not res_qt.ok or not prepared_pdbqt.is_file() or prepared_pdbqt.stat().st_size == 0:
            raise RuntimeError(res_qt.stderr or res_qt.error or "Failed to generate receptor PDBQT")
        if used_pdb2pqr and pqr_path.is_file():
            n_chg = _apply_pqr_charges_to_pdbqt(pqr_path, prepared_pdbqt)
            if n_chg > 0:
                _log("process", f"Receptor '{receptor.name}' PDBQT: transferred {n_chg} AMBER partial charges from PQR.")
        _log("process", f"Receptor '{receptor.name}' PDBQT: Open Babel (-xr; {mk_reason})")
        if project is not None:
            project.record_tool("obabel")

    sanitize_receptor_pdbqt(prepared_pdbqt)
    receptor.prepared_pdb = prepared_pdb
    receptor.prepared_pdbqt = prepared_pdbqt
    return receptor
