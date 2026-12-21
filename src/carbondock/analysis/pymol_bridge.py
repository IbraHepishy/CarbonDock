"""Unified Python 3 PyMOL bridge (results visualization, protein alignment, .pse sessions)."""

from __future__ import annotations

from pathlib import Path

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


def launch_pymol(
    script_path: Path | str,
    tools: ToolRegistry | None = None,
    runner: TaskRunner | None = None,
    headless: bool = False,
) -> TaskResult:
    """Launch unified Python 3 PyMOL on a script without os.chdir()."""
    tools = tools or ToolRegistry()
    runner = runner or TaskRunner()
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
    return runner.run(TaskSpec(name=f"pymol:{s_path.name}", command=cmd, cwd=s_path.parent))
