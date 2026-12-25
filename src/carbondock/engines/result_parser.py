"""Unified parser for AutoDock Vina (.pdbqt / log) and AutoDock4 (.dlg) outputs."""

from __future__ import annotations

from pathlib import Path
import re

from carbondock.chemistry.pose_reconstruct import reconstruct_pose_with_bond_orders
from carbondock.chemistry.structure import AtomRecord, _parse_pdb_line
from carbondock.core.models import PoseResult, compute_ki_and_le

_VINA_RESULT_RE = re.compile(
    r"REMARK\s+VINA\s+RESULT:\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)"
)
_MIN_AFF_RE = re.compile(r"REMARK\s+minimizedAffinity\s+([-+]?\d*\.?\d+)", re.IGNORECASE)
_CNN_SCORE_REMARK_RE = re.compile(r"REMARK\s+CNNscore\s+([-+]?\d*\.?\d+)", re.IGNORECASE)
_CNN_AFF_REMARK_RE = re.compile(r"REMARK\s+CNNaffinity\s+([-+]?\d*\.?\d+)", re.IGNORECASE)
_CNN_VS_REMARK_RE = re.compile(r"REMARK\s+CNN_VS\s+([-+]?\d*\.?\d+)", re.IGNORECASE)
_INTRAMOL_REMARK_RE = re.compile(r"REMARK\s+intramol\s+([-+]?\d*\.?\d+)", re.IGNORECASE)

_VINA_SCORE_RE = re.compile(r"(?:Affinity|Minimized Affinity):\s*([-+]?\d*\.?\d+)", re.IGNORECASE)
_CNN_SCORE_LOG_RE = re.compile(r"CNNscore:\s*([-+]?\d*\.?\d+)", re.IGNORECASE)
_CNN_AFF_LOG_RE = re.compile(r"CNNaffinity:\s*([-+]?\d*\.?\d+)", re.IGNORECASE)
_CNN_VS_LOG_RE = re.compile(r"CNN_VS:\s*([-+]?\d*\.?\d+)", re.IGNORECASE)
_INTRAMOL_LOG_RE = re.compile(r"Intramolecular energy:\s*([-+]?\d*\.?\d+)", re.IGNORECASE)
_AD4_ENERGY_RE = re.compile(r"Estimated Free Energy of Binding\s*=\s*([-+]?\d*\.?\d+)")


def _write_pose_pdb(atoms: list[AtomRecord], out_pdb: Path, remark: str) -> Path:
    out_pdb.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"REMARK {remark}\n"]
    for idx, atom in enumerate(atoms, start=1):
        atom.serial = idx
        atom.record = "HETATM"
        lines.append(atom.format_pdb_line())
    lines.append("END\n")
    out_pdb.write_text("".join(lines), encoding="utf-8")
    return out_pdb


def _build_pose_result(
    pose_num: int,
    atoms: list[AtomRecord],
    aff: float,
    heavy_atoms: int,
    out_dir: Path,
    prefix: str,
    rmsd_lb: float | None,
    rmsd_ub: float | None,
    cnn_score: float | None,
    cnn_affinity: float | None,
    cnn_vs: float | None,
    intramol_kcal: float | None,
    *,
    template_sdf: Path | str | None = None,
    raw_pdbqt_block: str = "",
) -> PoseResult:
    pose_pdb = out_dir / f"{prefix}_out{pose_num:02d}.pdb"
    pose_sdf_target = out_dir / f"{prefix}_out{pose_num:02d}.sdf"
    remark = f"Docking pose {pose_num} affinity={aff}"
    _write_pose_pdb(atoms, pose_pdb, remark)
    sdf_out: Path | None = None
    bond_preserved = False
    if template_sdf is not None or ("REMARK SMILES" in raw_pdbqt_block):
        sdf_out, bond_preserved = reconstruct_pose_with_bond_orders(
            atoms,
            template_sdf=template_sdf,
            out_sdf=pose_sdf_target,
            out_pdb=pose_pdb,
            raw_pdbqt_block=raw_pdbqt_block,
            remark=remark,
        )
    ki, unit, le = compute_ki_and_le(aff, heavy_atoms)
    if cnn_vs is None and cnn_score is not None and cnn_affinity is not None:
        cnn_vs = round(cnn_score * cnn_affinity, 4)
    return PoseResult(
        pose_id=pose_num,
        affinity_kcal=aff,
        estimated_ki=ki,
        ki_unit=unit,
        ligand_efficiency=le,
        rmsd_lb=rmsd_lb,
        rmsd_ub=rmsd_ub,
        pdb_path=pose_pdb,
        sdf_path=sdf_out,
        bond_order_preserved=bond_preserved,
        cnn_score=cnn_score,
        cnn_affinity=cnn_affinity,
        cnn_vs=cnn_vs,
        intramol_kcal=intramol_kcal,
    )


def parse_vina_pdbqt(
    pdbqt_path: Path | str,
    heavy_atoms: int,
    output_dir: Path | str,
    prefix: str = "pose",
    *,
    template_sdf: Path | str | None = None,
) -> list[PoseResult]:
    """Parse a multi-model Vina/Smina/GNINA output PDBQT into PoseResults and per-pose SDF/PDBs."""
    src = Path(pdbqt_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    poses: list[PoseResult] = []
    current_atoms: list[AtomRecord] = []
    current_block_lines: list[str] = []
    current_aff: float | None = None
    current_lb: float | None = None
    current_ub: float | None = None
    current_cnn_score: float | None = None
    current_cnn_aff: float | None = None
    current_cnn_vs: float | None = None
    current_intramol: float | None = None
    pose_num = 0
    in_model = False

    for line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("MODEL"):
            in_model = True
            pose_num += 1
            current_atoms = []
            current_block_lines = [line]
            current_aff = current_lb = current_ub = None
            current_cnn_score = current_cnn_aff = current_cnn_vs = current_intramol = None
        elif line.startswith("REMARK VINA RESULT"):
            current_block_lines.append(line)
            match = _VINA_RESULT_RE.search(line)
            if match:
                current_aff = float(match.group(1))
                current_lb = float(match.group(2))
                current_ub = float(match.group(3))
        elif line.startswith("REMARK"):
            current_block_lines.append(line)
            if (m := _MIN_AFF_RE.search(line)) and current_aff is None:
                current_aff = float(m.group(1))
            elif m := _CNN_SCORE_REMARK_RE.search(line):
                current_cnn_score = float(m.group(1))
            elif m := _CNN_AFF_REMARK_RE.search(line):
                current_cnn_aff = float(m.group(1))
            elif m := _CNN_VS_REMARK_RE.search(line):
                current_cnn_vs = float(m.group(1))
            elif m := _INTRAMOL_REMARK_RE.search(line):
                current_intramol = float(m.group(1))
        elif line.startswith("ATOM  ") or line.startswith("HETATM"):
            current_block_lines.append(line)
            atom = _parse_pdb_line(line, is_pdbqt=True)
            if atom is not None:
                current_atoms.append(atom)
        elif line.startswith("ENDMDL"):
            current_block_lines.append(line)
            if in_model and current_aff is not None:
                poses.append(
                    _build_pose_result(
                        pose_num=pose_num,
                        atoms=current_atoms,
                        aff=current_aff,
                        heavy_atoms=heavy_atoms,
                        out_dir=out_dir,
                        prefix=prefix,
                        rmsd_lb=current_lb,
                        rmsd_ub=current_ub,
                        cnn_score=current_cnn_score,
                        cnn_affinity=current_cnn_aff,
                        cnn_vs=current_cnn_vs,
                        intramol_kcal=current_intramol,
                        template_sdf=template_sdf,
                        raw_pdbqt_block="\n".join(current_block_lines) + "\n",
                    )
                )
            in_model = False
        elif in_model:
            current_block_lines.append(line)

    # Handle single-pose PDBQT without MODEL/ENDMDL wrappers
    if not poses and current_atoms and current_aff is not None:
        poses.append(
            _build_pose_result(
                pose_num=1,
                atoms=current_atoms,
                aff=current_aff,
                heavy_atoms=heavy_atoms,
                out_dir=out_dir,
                prefix=prefix,
                rmsd_lb=current_lb,
                rmsd_ub=current_ub,
                cnn_score=current_cnn_score,
                cnn_affinity=current_cnn_aff,
                cnn_vs=current_cnn_vs,
                intramol_kcal=current_intramol,
                template_sdf=template_sdf,
                raw_pdbqt_block="\n".join(current_block_lines) + "\n",
            )
        )

    if any(p.cnn_score is not None for p in poses):
        poses.sort(key=lambda p: p.pose_id)
    else:
        poses.sort(key=lambda p: p.affinity_kcal)
    return poses


def parse_vina_score_log(log_path: Path | str, heavy_atoms: int) -> list[PoseResult]:
    """Parse --score_only Affinity (and GNINA CNN metrics) from a Vina/Smina/GNINA log."""
    text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    match = _VINA_SCORE_RE.search(text)
    if not match:
        return []
    aff = float(match.group(1))
    ki, unit, le = compute_ki_and_le(aff, heavy_atoms)

    cnn_s_m = _CNN_SCORE_LOG_RE.search(text)
    cnn_a_m = _CNN_AFF_LOG_RE.search(text)
    cnn_vs_m = _CNN_VS_LOG_RE.search(text)
    intra_m = _INTRAMOL_LOG_RE.search(text)

    cnn_score = float(cnn_s_m.group(1)) if cnn_s_m else None
    cnn_aff = float(cnn_a_m.group(1)) if cnn_a_m else None
    cnn_vs = float(cnn_vs_m.group(1)) if cnn_vs_m else (
        round(cnn_score * cnn_aff, 4) if (cnn_score is not None and cnn_aff is not None) else None
    )
    intramol = float(intra_m.group(1)) if intra_m else None

    return [
        PoseResult(
            pose_id=1,
            affinity_kcal=aff,
            estimated_ki=ki,
            ki_unit=unit,
            ligand_efficiency=le,
            cnn_score=cnn_score,
            cnn_affinity=cnn_aff,
            cnn_vs=cnn_vs,
            intramol_kcal=intramol,
        )
    ]


def parse_ad4_dlg(
    dlg_path: Path | str,
    heavy_atoms: int,
    output_dir: Path | str,
    prefix: str = "pose",
    score_only: bool = False,
    *,
    template_sdf: Path | str | None = None,
) -> list[PoseResult]:
    """Parse AutoDock4/4Zn .dlg file into sorted PoseResults and per-pose PDBs."""
    src = Path(dlg_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8", errors="replace")

    if score_only:
        match = _AD4_ENERGY_RE.search(text)
        if not match:
            return []
        aff = float(match.group(1))
        ki, unit, le = compute_ki_and_le(aff, heavy_atoms)
        return [
            PoseResult(
                pose_id=1,
                affinity_kcal=aff,
                estimated_ki=ki,
                ki_unit=unit,
                ligand_efficiency=le,
            )
        ]

    poses: list[PoseResult] = []
    current_atoms: list[AtomRecord] = []
    current_aff: float | None = None
    pose_num = 0
    in_model = False

    for raw in text.splitlines():
        if raw.startswith("DOCKED: "):
            line = raw[8:]
        else:
            line = raw

        if line.startswith("MODEL"):
            in_model = True
            pose_num += 1
            current_atoms = []
            current_aff = None
        elif "Estimated Free Energy of Binding" in line:
            match = _AD4_ENERGY_RE.search(line)
            if match:
                current_aff = float(match.group(1))
        elif in_model and (line.startswith("ATOM  ") or line.startswith("HETATM")):
            atom = _parse_pdb_line(line, is_pdbqt=True)
            if atom is not None:
                current_atoms.append(atom)
        elif in_model and line.startswith("ENDMDL"):
            if current_aff is not None:
                pose_pdb = out_dir / f"{prefix}_out{pose_num:02d}.pdb"
                pose_sdf_target = out_dir / f"{prefix}_out{pose_num:02d}.sdf"
                remark = f"AD4 pose {pose_num} affinity={current_aff}"
                _write_pose_pdb(current_atoms, pose_pdb, remark)
                sdf_out: Path | None = None
                bond_preserved = False
                if template_sdf is not None:
                    sdf_out, bond_preserved = reconstruct_pose_with_bond_orders(
                        current_atoms,
                        template_sdf=template_sdf,
                        out_sdf=pose_sdf_target,
                        out_pdb=pose_pdb,
                        remark=remark,
                    )
                ki, unit, le = compute_ki_and_le(current_aff, heavy_atoms)
                poses.append(
                    PoseResult(
                        pose_id=pose_num,
                        affinity_kcal=current_aff,
                        estimated_ki=ki,
                        ki_unit=unit,
                        ligand_efficiency=le,
                        pdb_path=pose_pdb,
                        sdf_path=sdf_out,
                        bond_order_preserved=bond_preserved,
                    )
                )
            in_model = False

    poses.sort(key=lambda p: p.affinity_kcal)
    return poses
