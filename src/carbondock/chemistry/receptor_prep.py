"""Cross-platform receptor preparation (PDB2PQR 3.x + metals + Meeko/OpenBabel PDBQT)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil

from carbondock.chemistry.structure import (
    METAL_PROPERTIES,
    STANDARD_AA,
    StructureInfo,
    merge_metals_into_pqr,
    sanitize_receptor_pdbqt,
)
from carbondock.core.models import Project, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import TaskRunner, TaskSpec


def _resolve_metals_to_keep(receptor: Receptor, info: StructureInfo) -> list[tuple[str, str, float]]:
    """Build list of (chain, res_label, charge) for Zn and optionally kept metals."""
    selected: list[tuple[str, str, float]] = []

    def _charge_for(res_label: str, existing: float) -> float:
        elem = re.sub(r"[^A-Za-z]", "", res_label[:3]).upper()
        if elem in receptor.custom_metal_charges:
            return float(receptor.custom_metal_charges[elem])
        if existing != 0.0:
            return existing
        if elem in METAL_PROPERTIES:
            return METAL_PROPERTIES[elem][0]
        return 0.0

    for chain, res_label, chg in info.zn_atoms:
        selected.append((chain, res_label, _charge_for(res_label, chg)))

    if receptor.keep_metals:
        for chain, res_label, chg in info.metals:
            selected.append((chain, res_label, _charge_for(res_label, chg)))

    return selected


def _write_clean_receptor_pdb(
    info: StructureInfo,
    out_pdb: Path,
    metals_to_keep: list[tuple[str, str, float]],
) -> Path:
    """Keep standard protein residues and explicitly selected metal ions; drop waters & HETATM ligands."""
    keep_metal_keys = {(chain, res_label) for chain, res_label, _chg in metals_to_keep}
    kept = []
    for atom in info.atoms:
        res_upper = atom.res_name.upper()
        if atom.record == "ATOM" and res_upper in STANDARD_AA:
            kept.append(atom)
        elif (atom.chain, f"{atom.res_name}{atom.res_seq}") in keep_metal_keys:
            kept.append(atom)

    lines = []
    for idx, atom in enumerate(kept, start=1):
        atom.serial = idx
        lines.append(atom.format_pdb_line())
    lines.append("END\n")
    out_pdb.write_text("".join(lines), encoding="utf-8")
    return out_pdb


def prepare_receptor(
    receptor: Receptor,
    output_dir: Path | str,
    ph: float = 7.4,
    forcefield: str = "AMBER",
    tools: ToolRegistry | None = None,
    runner: TaskRunner | None = None,
    project: Project | None = None,
) -> Receptor:
    """Prepare a receptor PDB/PDBQT for docking without calling os.chdir()."""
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

    if src.suffix.lower() == ".pdbqt" or not receptor.needs_preparation:
        receptor.needs_preparation = False
        target_pdbqt = out_dir / f"{receptor.name}.pdbqt"
        if src.resolve() != target_pdbqt.resolve():
            shutil.copy2(src, target_pdbqt)
        target_pdb = out_dir / f"{receptor.name}_h.pdb"
        info.save_as_pdb(target_pdb)
        receptor.prepared_pdbqt = target_pdbqt
        receptor.prepared_pdb = target_pdb
        return receptor

    metals_to_keep = _resolve_metals_to_keep(receptor, info)
    clean_src = out_dir / f"{receptor.name}_input.pdb"
    _write_clean_receptor_pdb(info, clean_src, metals_to_keep)

    prepared_pdb = out_dir / f"{receptor.name}_h.pdb"
    pqr_path = out_dir / f"{receptor.name}_h.pqr"

    pdb2pqr = tools.find_executable("pdb2pqr") or tools.find_executable("pdb2pqr30")
    obabel = tools.find_executable("obabel")

    obabel_env = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "1")}

    used_pdb2pqr = False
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
            merge_metals_into_pqr(clean_src, pqr_path, prepared_pdb, metals=metals_to_keep)
            receptor.pqr_path = pqr_path
            used_pdb2pqr = True
            if project is not None:
                project.record_tool("pdb2pqr")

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
            if project is not None:
                project.record_tool("obabel")
        else:
            shutil.copy2(clean_src, prepared_pdb)

    prepared_pdbqt = out_dir / f"{receptor.name}_h.pdbqt"
    mk_rec = tools.find_executable("mk_prepare_receptor.py") or tools.find_executable("mk_prepare_receptor")
    converted = False
    if mk_rec is not None:
        out_prefix = out_dir / f"{receptor.name}_h"
        cmd_mk = [str(mk_rec), "-i", str(prepared_pdb), "-o", str(out_prefix), "-p"]
        res_mk = runner.run(TaskSpec(name=f"meeko_rec:{receptor.name}", command=cmd_mk, cwd=out_dir))
        if res_mk.ok and prepared_pdbqt.is_file() and prepared_pdbqt.stat().st_size > 0:
            converted = True
            if project is not None:
                project.record_tool("meeko")

    if not converted:
        if obabel is None:
            raise RuntimeError("Neither mk_prepare_receptor nor obabel is available to create receptor PDBQT")
        cmd_qt = [str(obabel), str(prepared_pdb), "-O", str(prepared_pdbqt), "-xr"]
        res_qt = runner.run(TaskSpec(name=f"obabel_rec_pdbqt:{receptor.name}", command=cmd_qt, cwd=out_dir, env=obabel_env))
        if not res_qt.ok or not prepared_pdbqt.is_file() or prepared_pdbqt.stat().st_size == 0:
            raise RuntimeError(res_qt.stderr or res_qt.error or "Failed to generate receptor PDBQT")
        if project is not None:
            project.record_tool("obabel")

    sanitize_receptor_pdbqt(prepared_pdbqt)
    receptor.prepared_pdb = prepared_pdb
    receptor.prepared_pdbqt = prepared_pdbqt
    return receptor
