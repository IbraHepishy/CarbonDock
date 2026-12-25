"""Unified Python 3 PyMOL bridge (results visualization, protein alignment, .pse sessions)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import TaskResult, TaskRunner, TaskSpec


def _pymol_path(p: Path | str) -> str:
    return Path(p).resolve().as_posix()


def generate_results_pml(
    target_pdb: Path | str,
    target_poses: list[Path | str],
    output_pml: Path | str,
    offtarget_pdb: Path | str | None = None,
    offtarget_poses: list[Path | str] | None = None,
) -> Path:
    """Generate a cross-platform PyMOL .pml script for Target and optional Off-Target poses."""
    pml = Path(output_pml)
    pml.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "from pymol import cmd, util\n",
        "from pymol.preset import ligand_cartoon\n",
        "cmd.bg_color('white')\n",
        f"cmd.load('{_pymol_path(target_pdb)}', 'Target')\n",
    ]

    for pose in target_poses:
        lines.append(f"cmd.load('{_pymol_path(pose)}', 'T_poses')\n")
    if target_poses:
        lines.extend(
            [
                "ligand_cartoon('(T_poses or Target)')\n",
                "try:\n",
                "    cmd.set_name('polar_contacts', 'T_polar_contacts')\n",
                "except Exception:\n",
                "    pass\n",
                "util.cbag('(T_poses or Target)')\n",
            ]
        )

    if offtarget_pdb is not None:
        lines.append(f"cmd.load('{_pymol_path(offtarget_pdb)}', 'Off-Target')\n")
        for pose in offtarget_poses or []:
            lines.append(f"cmd.load('{_pymol_path(pose)}', 'O_poses')\n")
        if offtarget_poses:
            lines.extend(
                [
                    "ligand_cartoon('(O_poses or Off-Target)')\n",
                    "try:\n",
                    "    cmd.set_name('polar_contacts', 'O_polar_contacts')\n",
                    "except Exception:\n",
                    "    pass\n",
                    "util.cbam('(O_poses or Off-Target)')\n",
                ]
            )

    lines.append("cmd.remove('all & hydro & not nbr. (don.|acc.)')\n")
    lines.append("cmd.zoom('T_poses' if 'T_poses' in cmd.get_names() else 'Target')\n")

    pml.write_text("".join(lines), encoding="utf-8")
    return pml


def generate_align_script(
    target_pdb: Path | str,
    offtarget_pdb: Path | str,
    output_py: Path | str,
) -> Path:
    """Generate a Python 3 PyMOL alignment script (port of protein_align_pymol.py)."""
    out = Path(output_py)
    out.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "import sys\n"
        "from pymol import cmd\n\n"
        f"cmd.load('{_pymol_path(target_pdb)}', 'target')\n"
        f"cmd.load('{_pymol_path(offtarget_pdb)}', 'offtarget')\n"
        "data = cmd.align('offtarget', 'target')\n"
        f"cmd.save('{_pymol_path(offtarget_pdb)}', 'offtarget')\n"
        "print(f'ALIGN > {data[0]:10.2f} RMSD after refinement')\n"
        "print(f'ALIGN > {int(data[1]):10d} Number of aligned atoms after refinement')\n"
        "print(f'ALIGN > {int(data[2]):10d} Number of refinement cycles')\n"
        "print(f'ALIGN > {data[3]:10.2f} RMSD before refinement')\n"
        "print(f'ALIGN > {int(data[4]):10d} Number of aligned atoms before refinement')\n"
        "print(f'ALIGN > {data[5]:10.1f} Raw alignment score')\n"
        "print(f'ALIGN > {int(data[6]):10d} Number of residues aligned')\n"
    )
    out.write_text(script, encoding="utf-8")
    return out


def generate_redock_pymol_script(
    target_pdb: Path | str,
    reference_ligand_pdb: Path | str,
    docked_poses: list[Path | str],
    output_pml: Path | str,
    *,
    pose_rmsds: list[float | None] | None = None,
) -> Path:
    """Generate a PyMOL .pml script superposing & aligning docked pose(s) onto a co-crystal ligand."""
    pml = Path(output_pml)
    pml.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "from pymol import cmd, util\n",
        "from pymol.preset import ligand_cartoon\n",
        "cmd.bg_color('white')\n",
        f"cmd.load('{_pymol_path(target_pdb)}', 'Target')\n",
        f"cmd.load('{_pymol_path(reference_ligand_pdb)}', 'CoCrystal_Ref')\n",
        "cmd.show('cartoon', 'Target')\n",
        "cmd.color('gray80', 'Target and elem C')\n",
        "cmd.show('sticks', 'CoCrystal_Ref')\n",
        "util.cbag('CoCrystal_Ref')\n",
        "cmd.set('stick_radius', 0.22, 'CoCrystal_Ref')\n",
    ]

    pose_objs: list[str] = []
    for idx, pose_path in enumerate(docked_poses, start=1):
        obj = f"Docked_pose{idx:02d}"
        pose_objs.append(obj)
        lines.append(f"cmd.load('{_pymol_path(pose_path)}', '{obj}')\n")
        lines.append(f"cmd.show('sticks', '{obj}')\n")
        lines.append(f"util.cbac('{obj}')\n")
        lines.append(f"cmd.set('stick_radius', 0.18, '{obj}')\n")

    if pose_objs:
        joined = " or ".join(pose_objs)
        lines.extend(
            [
                f"ligand_cartoon('(Target or CoCrystal_Ref or {joined})')\n",
                "cmd.show('sticks', 'CoCrystal_Ref')\n",
                "util.cbag('CoCrystal_Ref')\n",
            ]
        )
        for obj in pose_objs:
            lines.append(f"cmd.show('sticks', '{obj}')\n")
            lines.append(f"util.cbac('{obj}')\n")

        # Create an aligned copy of the top pose onto the co-crystallized reference ligand
        top_obj = pose_objs[0]
        lines.extend(
            [
                f"cmd.create('Aligned_on_Ref', '{top_obj}')\n",
                "util.cbam('Aligned_on_Ref')\n",
                "try:\n",
                "    aln = cmd.align('Aligned_on_Ref and not hydro', 'CoCrystal_Ref and not hydro')\n",
                "    print(f'PYMOL ALIGN (Aligned_on_Ref -> CoCrystal_Ref) RMSD: {aln[0]:.3f} A ({int(aln[1])} atoms)')\n",
                "except Exception as exc:\n",
                "    print(f'PYMOL align skipped: {exc}')\n",
                "cmd.disable('Aligned_on_Ref')\n",
            ]
        )

        # Print in-pocket heavy-atom RMSDs (both CarbonDock precomputed and PyMOL rms_cur)
        for idx, obj in enumerate(pose_objs):
            if pose_rmsds and idx < len(pose_rmsds) and pose_rmsds[idx] is not None:
                lines.append(f"print('CarbonDock Redocking Heavy-Atom RMSD ({obj} vs CoCrystal_Ref): {pose_rmsds[idx]:.3f} A')\n")
            lines.extend(
                [
                    "try:\n",
                    f"    r_cur = cmd.rms_cur('{obj} and not hydro', 'CoCrystal_Ref and not hydro')\n",
                    f"    print(f'PyMOL In-Pocket RMSD ({obj} vs CoCrystal_Ref): {{r_cur:.3f}} A')\n",
                    "except Exception:\n",
                    "    pass\n",
                ]
            )

    lines.extend(
        [
            "cmd.remove('all & hydro & not nbr. (don.|acc.)')\n",
            "cmd.zoom('CoCrystal_Ref', 6)\n",
        ]
    )
    pml.write_text("".join(lines), encoding="utf-8")
    return pml


def generate_consensus_pymol_script(
    target_pdb: Path | str,
    engine_poses: dict[str, Path | str],
    output_pml: Path | str,
    *,
    reference_ligand_pdb: Path | str | None = None,
) -> Path:
    """Generate a PyMOL .pml script overlaying top poses from multiple docking engines."""
    pml = Path(output_pml)
    pml.parent.mkdir(parents=True, exist_ok=True)
    color_fns = ["util.cbac", "util.cbam", "util.cbay", "util.cbao", "util.cbas"]

    lines: list[str] = [
        "from pymol import cmd, util\n",
        "cmd.bg_color('white')\n",
        f"cmd.load('{_pymol_path(target_pdb)}', 'Target')\n",
        "cmd.show('cartoon', 'Target')\n",
        "cmd.color('gray80', 'Target and elem C')\n",
    ]
    if reference_ligand_pdb is not None:
        lines.extend(
            [
                f"cmd.load('{_pymol_path(reference_ligand_pdb)}', 'CoCrystal_Ref')\n",
                "cmd.show('sticks', 'CoCrystal_Ref')\n",
                "util.cbag('CoCrystal_Ref')\n",
                "cmd.set('stick_radius', 0.22, 'CoCrystal_Ref')\n",
            ]
        )

    pose_objs: list[tuple[str, str]] = []
    for idx, (eng_name, pose_path) in enumerate(engine_poses.items()):
        safe = "".join(ch if ch.isalnum() else "_" for ch in eng_name).strip("_") or f"eng{idx + 1}"
        obj = f"Pose_{safe}"
        pose_objs.append((eng_name, obj))
        cfn = color_fns[idx % len(color_fns)]
        lines.extend(
            [
                f"cmd.load('{_pymol_path(pose_path)}', '{obj}')\n",
                f"cmd.show('sticks', '{obj}')\n",
                f"{cfn}('{obj}')\n",
                f"cmd.set('stick_radius', 0.18, '{obj}')\n",
            ]
        )

    for i in range(len(pose_objs)):
        e1, o1 = pose_objs[i]
        for j in range(i + 1, len(pose_objs)):
            e2, o2 = pose_objs[j]
            lines.extend(
                [
                    "try:\n",
                    f"    _r = cmd.rms_cur('{o1} and not hydro', '{o2} and not hydro')\n",
                    f"    print(f'Consensus RMSD ({e1} vs {e2}): {{_r:.3f}} A')\n",
                    "except Exception:\n",
                    "    pass\n",
                ]
            )

    lines.append("cmd.remove('all & hydro & not nbr. (don.|acc.)')\n")
    zoom_target = "CoCrystal_Ref" if reference_ligand_pdb is not None else (pose_objs[0][1] if pose_objs else "Target")
    lines.append(f"cmd.zoom('{zoom_target}', 6)\n")
    pml.write_text("".join(lines), encoding="utf-8")
    return pml


def generate_box_preview_pml(
    target_pdb: Path | str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    output_pml: Path | str,
    *,
    pocket_residues: list[str] | None = None,
) -> Path:
    """Generate a PyMOL .pml script previewing the receptor and docking search box wireframe."""
    pml = Path(output_pml)
    pml.parent.mkdir(parents=True, exist_ok=True)
    cx, cy, cz = center
    sx, sy, sz = size
    x0, x1 = cx - sx / 2.0, cx + sx / 2.0
    y0, y1 = cy - sy / 2.0, cy + sy / 2.0
    z0, z1 = cz - sz / 2.0, cz + sz / 2.0

    lines: list[str] = [
        "from pymol import cmd\n",
        "from pymol.cgo import BEGIN, COLOR, END, LINEWIDTH, LINES, VERTEX\n",
        "cmd.bg_color('white')\n",
        f"cmd.load('{_pymol_path(target_pdb)}', 'Target')\n",
        "cmd.show('cartoon', 'Target')\n",
        "cmd.color('gray80', 'Target')\n",
        "box_cgo = [\n",
        "    LINEWIDTH, 2.5,\n",
        "    BEGIN, LINES,\n",
        "    COLOR, 0.06, 0.46, 0.43,\n",
        f"    VERTEX, {x0:.3f}, {y0:.3f}, {z0:.3f}, VERTEX, {x1:.3f}, {y0:.3f}, {z0:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y1:.3f}, {z0:.3f}, VERTEX, {x1:.3f}, {y1:.3f}, {z0:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y0:.3f}, {z1:.3f}, VERTEX, {x1:.3f}, {y0:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y1:.3f}, {z1:.3f}, VERTEX, {x1:.3f}, {y1:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y0:.3f}, {z0:.3f}, VERTEX, {x0:.3f}, {y1:.3f}, {z0:.3f},\n",
        f"    VERTEX, {x1:.3f}, {y0:.3f}, {z0:.3f}, VERTEX, {x1:.3f}, {y1:.3f}, {z0:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y0:.3f}, {z1:.3f}, VERTEX, {x0:.3f}, {y1:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x1:.3f}, {y0:.3f}, {z1:.3f}, VERTEX, {x1:.3f}, {y1:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y0:.3f}, {z0:.3f}, VERTEX, {x0:.3f}, {y0:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x1:.3f}, {y0:.3f}, {z0:.3f}, VERTEX, {x1:.3f}, {y0:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x0:.3f}, {y1:.3f}, {z0:.3f}, VERTEX, {x0:.3f}, {y1:.3f}, {z1:.3f},\n",
        f"    VERTEX, {x1:.3f}, {y1:.3f}, {z0:.3f}, VERTEX, {x1:.3f}, {y1:.3f}, {z1:.3f},\n",
        "    END,\n",
        "]\n",
        "cmd.load_cgo(box_cgo, 'Docking_Box')\n",
    ]
    if pocket_residues:
        sel_parts = []
        for token in pocket_residues[:30]:
            parts = token.split(":")
            if len(parts) == 3:
                sel_parts.append(f"(chain {parts[0]} and resi {parts[2]})")
        if sel_parts:
            sel_expr = " or ".join(sel_parts)
            lines.extend(
                [
                    f"cmd.select('Pocket_Res', 'Target and ({sel_expr})')\n",
                    "cmd.show('sticks', 'Pocket_Res')\n",
                    "cmd.color('tv_orange', 'Pocket_Res and elem C')\n",
                ]
            )
    lines.append("cmd.zoom('Docking_Box', 6)\n")
    pml.write_text("".join(lines), encoding="utf-8")
    return pml


def _clean_pymol_env(headless: bool = False) -> dict[str, str]:
    """Return a subprocess env without PySide6/Qt variables that can break PyMOL's PyQt5 UI."""
    env = dict(os.environ)
    for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QT_API", "PYSIDE6_OPTION_PYTHON_ENUM"):
        env.pop(key, None)
    if not headless:
        env.pop("QT_QPA_PLATFORM", None)
    return env


def launch_pymol(
    script_path: Path | str,
    tools: ToolRegistry | None = None,
    runner: TaskRunner | None = None,
    headless: bool = False,
) -> TaskResult:
    """Launch unified Python 3 PyMOL on a script without os.chdir()."""
    tools = tools or ToolRegistry()
    pymol_bin = tools.find_executable("pymol")
    if pymol_bin is None:
        return TaskResult(
            name="pymol",
            returncode=-1,
            error="PyMOL executable not found in PATH or bundled tools",
        )
    s_path = Path(script_path)
    cmd = [str(pymol_bin)]
    if headless:
        cmd.append("-qc")
    cmd.extend(["-r", str(s_path)])
    env = _clean_pymol_env(headless=headless)

    if headless or runner is not None:
        return (runner or TaskRunner()).run(
            TaskSpec(name=f"pymol:{s_path.name}", command=cmd, cwd=s_path.parent, env=env)
        )

    log_path = s_path.with_suffix(".pymol.log")
    popen_kwargs: dict[str, object] = {
        "cwd": str(s_path.parent),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    try:
        log_fh = open(log_path, "w", encoding="utf-8", errors="replace")
    except OSError:
        log_fh = None

    try:
        if log_fh is not None:
            popen_kwargs["stdout"] = log_fh
            popen_kwargs["stderr"] = subprocess.STDOUT
        proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
    except OSError as exc:
        if log_fh is not None:
            log_fh.close()
        return TaskResult(
            name=f"pymol:{s_path.name}",
            returncode=-1,
            error=f"Failed to start PyMOL ({pymol_bin}): {exc}",
        )

    if log_fh is not None:
        log_fh.close()

    try:
        rc = proc.wait(timeout=0.8)
    except subprocess.TimeoutExpired:
        return TaskResult(
            name=f"pymol:{s_path.name}",
            returncode=0,
            stdout=f"PyMOL launched ({pymol_bin})",
        )

    log_text = ""
    if log_path.is_file():
        try:
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    if rc != 0:
        lines = [ln.strip() for ln in log_text.splitlines() if ln.strip()]
        tail = lines[-1] if lines else "no output"
        return TaskResult(
            name=f"pymol:{s_path.name}",
            returncode=rc,
            stderr=log_text,
            error=f"PyMOL exited with code {rc}: {tail}",
        )
    return TaskResult(name=f"pymol:{s_path.name}", returncode=0, stdout=log_text or f"PyMOL finished ({pymol_bin})")
