"""Cross-platform protein binding-site / pocket detection and ligand-fit scoring."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Any, Iterable

from carbondock.chemistry.structure import WATER_RESIDUES, AtomRecord, StructureInfo
from carbondock.core.models import LigandItem, LigandStatus
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import TaskRunner, TaskSpec


@dataclass
class PocketInfo:
    """Detected binding pocket geometry, physicochemical metrics, and ligand suitability."""

    pocket_id: str
    rank: int
    backend: str
    center: tuple[float, float, float]
    dimensions: tuple[float, float, float]
    volume: float
    area: float | None = None
    avg_depth: float | None = None
    max_depth: float | None = None
    hydropathy: float | None = None
    druggability_score: float | None = None
    residues: list[str] = field(default_factory=list)
    ligand_fit_score: float | None = None
    ligand_fit_status: str = ""
    recommended_box_size: tuple[float, float, float] | None = None


def has_pykvfinder() -> bool:
    """Return True if the ``pyKVFinder`` package is importable."""
    if sys.modules.get("pyKVFinder") is not None:
        return True
    try:
        return importlib.util.find_spec("pyKVFinder") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _format_residue_label(chain: str, res_name: str, res_seq: str) -> str:
    c = chain.strip() or "_"
    return f"{c}:{res_name.strip()}:{res_seq.strip()}"


def _optimal_box_edge(radius_of_gyration: float, aspect_ratio: float = 0.21) -> int:
    if radius_of_gyration <= 0:
        return 20
    return max(10, int(math.ceil(radius_of_gyration / aspect_ratio)))


def _unit_vec(v: tuple[float, float, float], fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    norm = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if norm < 1e-8:
        return fallback
    return (v[0] / norm, v[1] / norm, v[2] / norm)


def _iter_cavity_voxel_indices(cavities: Any, target_label: int) -> list[tuple[int, int, int]]:
    """Extract (i, j, k) voxel indices equal to target_label from numpy ndarray or nested lists."""
    # Fast numpy path when available
    try:
        import numpy as np  # type: ignore[import-not-found]

        arr = np.asarray(cavities)
        if arr.ndim == 3:
            ii, jj, kk = np.where(arr == target_label)
            return [(int(a), int(b), int(c)) for a, b, c in zip(ii, jj, kk)]
    except Exception:  # noqa: BLE001
        pass

    indices: list[tuple[int, int, int]] = []
    for i, plane in enumerate(cavities):
        for j, row in enumerate(plane):
            for k, val in enumerate(row):
                if int(val) == target_label:
                    indices.append((i, j, k))
    return indices


def _coords_stats(coords: list[tuple[float, float, float]], pad: float = 1.0) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    if not coords:
        return (0.0, 0.0, 0.0), (18.0, 18.0, 18.0)
    n = float(len(coords))
    cx = sum(p[0] for p in coords) / n
    cy = sum(p[1] for p in coords) / n
    cz = sum(p[2] for p in coords) / n
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    zs = [p[2] for p in coords]
    dx = max(4.0, (max(xs) - min(xs)) + pad)
    dy = max(4.0, (max(ys) - min(ys)) + pad)
    dz = max(4.0, (max(zs) - min(zs)) + pad)
    return (round(cx, 3), round(cy, 3), round(cz, 3)), (round(dx, 2), round(dy, 2), round(dz, 2))


_PYKVFINDER_SUBPROCESS_SCRIPT = r"""
import json, math, sys
import pyKVFinder

pdb_path = sys.argv[1]
step = float(sys.argv[2])
probe_in = float(sys.argv[3])
probe_out = float(sys.argv[4])
volume_cutoff = float(sys.argv[5])
max_pockets = int(sys.argv[6])

results = pyKVFinder.run_workflow(
    pdb_path,
    step=step,
    probe_in=probe_in,
    probe_out=probe_out,
    volume_cutoff=volume_cutoff,
    include_depth=True,
    include_hydropathy=True,
    nthreads=1,
)
volumes = dict(getattr(results, "volume", {}) or {}) if results is not None else {}
if not volumes:
    print("[]")
    raise SystemExit(0)

areas = dict(getattr(results, "area", {}) or {})
avg_depths = dict(getattr(results, "avg_depth", {}) or {})
max_depths = dict(getattr(results, "max_depth", {}) or {})
hydropathy = dict(getattr(results, "avg_hydropathy", {}) or {})
raw_residues = dict(getattr(results, "residues", {}) or {})
cavities = getattr(results, "cavities", None)
vertices = getattr(results, "vertices", None)

def unit(v, fallback):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return fallback if n < 1e-8 else (v[0] / n, v[1] / n, v[2] / n)

origin = (0.0, 0.0, 0.0)
ux, uy, uz = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
if vertices is not None and len(vertices) >= 4:
    p1 = tuple(float(x) for x in vertices[0])
    p2 = tuple(float(x) for x in vertices[1])
    p3 = tuple(float(x) for x in vertices[2])
    p4 = tuple(float(x) for x in vertices[3])
    origin = p1
    ux = unit((p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]), (1.0, 0.0, 0.0))
    uy = unit((p3[0] - p1[0], p3[1] - p1[1], p3[2] - p1[2]), (0.0, 1.0, 0.0))
    uz = unit((p4[0] - p1[0], p4[1] - p1[1], p4[2] - p1[2]), (0.0, 0.0, 1.0))

def iter_idx(cav, target):
    try:
        import numpy as np
        arr = np.asarray(cav)
        if arr.ndim == 3:
            ii, jj, kk = np.where(arr == target)
            return [(int(a), int(b), int(c)) for a, b, c in zip(ii, jj, kk)]
    except Exception:
        pass
    out = []
    for i, plane in enumerate(cav):
        for j, row in enumerate(plane):
            for k, val in enumerate(row):
                if int(val) == target:
                    out.append((i, j, k))
    return out

out = []
for idx, key in enumerate(sorted(volumes.keys())):
    label = idx + 2
    coords = []
    if cavities is not None:
        for i, j, k in iter_idx(cavities, label):
            coords.append((
                origin[0] + step * (i * ux[0] + j * uy[0] + k * uz[0]),
                origin[1] + step * (i * ux[1] + j * uy[1] + k * uz[1]),
                origin[2] + step * (i * ux[2] + j * uy[2] + k * uz[2]),
            ))
    res_list = []
    seen = set()
    for entry in raw_residues.get(key, []):
        if isinstance(entry, (list, tuple)) and len(entry) >= 3:
            ch = str(entry[1]).strip() or "_"
            lbl = f"{ch}:{str(entry[2]).strip()}:{str(entry[0]).strip()}"
        else:
            lbl = str(entry)
        if lbl not in seen:
            seen.add(lbl)
            res_list.append(lbl)
    if coords:
        n = float(len(coords))
        xs = [p[0] for p in coords]
        ys = [p[1] for p in coords]
        zs = [p[2] for p in coords]
        center = [round(sum(xs) / n, 3), round(sum(ys) / n, 3), round(sum(zs) / n, 3)]
        dims = [round(max(4.0, (max(xs) - min(xs)) + step), 2), round(max(4.0, (max(ys) - min(ys)) + step), 2), round(max(4.0, (max(zs) - min(zs)) + step), 2)]
    else:
        center = [0.0, 0.0, 0.0]
        dims = [18.0, 18.0, 18.0]
    out.append({
        "pocket_id": key,
        "center": center,
        "dimensions": dims,
        "volume": float(volumes[key]),
        "area": float(areas[key]) if key in areas else None,
        "avg_depth": float(avg_depths[key]) if key in avg_depths else None,
        "max_depth": float(max_depths[key]) if key in max_depths else None,
        "hydropathy": float(hydropathy[key]) if key in hydropathy else None,
        "residues": res_list,
    })

out.sort(key=lambda p: p["volume"], reverse=True)
print(json.dumps(out[:max_pockets]))
"""


def _is_mocked_pykvfinder() -> bool:
    mod = sys.modules.get("pyKVFinder")
    if mod is None:
        return False
    mod_file = getattr(mod, "__file__", None)
    return not mod_file


def _run_pykvfinder_in_subprocess(
    pdb_file: Path,
    *,
    step: float = 0.6,
    probe_in: float = 1.4,
    probe_out: float = 4.0,
    volume_cutoff: float = 50.0,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Run pyKVFinder in an isolated interpreter to avoid macOS OpenMP runtime conflicts."""
    env = {
        **os.environ,
        "OMP_NUM_THREADS": "1",
        "KMP_DUPLICATE_LIB_OK": "TRUE",
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            _PYKVFINDER_SUBPROCESS_SCRIPT,
            str(pdb_file),
            str(step),
            str(probe_in),
            str(probe_out),
            str(volume_cutoff),
            str(max_pockets),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = detail[-1] if detail else f"exit code {proc.returncode}"
        raise RuntimeError(f"pyKVFinder subprocess failed (exit {proc.returncode}): {msg}")

    stdout_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if not stdout_lines:
        return []
    raw_list = json.loads(stdout_lines[-1])
    pockets: list[PocketInfo] = []
    for rank, item in enumerate(raw_list, start=1):
        pockets.append(
            PocketInfo(
                pocket_id=str(item["pocket_id"]),
                rank=rank,
                backend="pyKVFinder",
                center=(float(item["center"][0]), float(item["center"][1]), float(item["center"][2])),
                dimensions=(float(item["dimensions"][0]), float(item["dimensions"][1]), float(item["dimensions"][2])),
                volume=float(item["volume"]),
                area=item.get("area"),
                avg_depth=item.get("avg_depth"),
                max_depth=item.get("max_depth"),
                hydropathy=item.get("hydropathy"),
                residues=[str(r) for r in item.get("residues", [])],
            )
        )
    return pockets


def detect_pockets_pykvfinder(
    pdb_path: Path | str,
    step: float = 0.6,
    probe_in: float = 1.4,
    probe_out: float = 4.0,
    volume_cutoff: float = 50.0,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Detect and characterize cavities using ``pyKVFinder.run_workflow``."""
    src = Path(pdb_path)
    if sys.platform == "darwin" and not _is_mocked_pykvfinder():
        if src.suffix.lower() == ".pdbqt":
            info = StructureInfo(src)
            with tempfile.TemporaryDirectory(prefix="carbondock_kvf_") as tmp:
                tmp_pdb = Path(tmp) / f"{src.stem}.pdb"
                tmp_pdb.write_text("".join(a.format_pdb_line() for a in info.atoms) + "END\n", encoding="utf-8")
                return _run_pykvfinder_in_subprocess(
                    tmp_pdb,
                    step=step,
                    probe_in=probe_in,
                    probe_out=probe_out,
                    volume_cutoff=volume_cutoff,
                    max_pockets=max_pockets,
                )
        return _run_pykvfinder_in_subprocess(
            src,
            step=step,
            probe_in=probe_in,
            probe_out=probe_out,
            volume_cutoff=volume_cutoff,
            max_pockets=max_pockets,
        )

    import pyKVFinder  # type: ignore[import-not-found]

    src = Path(pdb_path)
    if src.suffix.lower() == ".pdbqt":
        info = StructureInfo(src)
        with tempfile.TemporaryDirectory(prefix="carbondock_kvf_") as tmp:
            tmp_pdb = Path(tmp) / f"{src.stem}.pdb"
            pdb_lines = [a.format_pdb_line() for a in info.atoms] + ["END\n"]
            tmp_pdb.write_text("".join(pdb_lines), encoding="utf-8")
            results = pyKVFinder.run_workflow(
                str(tmp_pdb),
                step=step,
                probe_in=probe_in,
                probe_out=probe_out,
                volume_cutoff=volume_cutoff,
                include_depth=True,
                include_hydropathy=True,
            )
    else:
        results = pyKVFinder.run_workflow(
            str(src),
            step=step,
            probe_in=probe_in,
            probe_out=probe_out,
            volume_cutoff=volume_cutoff,
            include_depth=True,
            include_hydropathy=True,
        )
    if results is None:
        return []

    volumes: dict[str, float] = dict(getattr(results, "volume", {}) or {})
    if not volumes:
        return []

    areas: dict[str, float] = dict(getattr(results, "area", {}) or {})
    avg_depths: dict[str, float] = dict(getattr(results, "avg_depth", {}) or {})
    max_depths: dict[str, float] = dict(getattr(results, "max_depth", {}) or {})
    hydropathy: dict[str, float] = dict(getattr(results, "avg_hydropathy", {}) or {})
    raw_residues: dict[str, list[Any]] = dict(getattr(results, "residues", {}) or {})
    cavities = getattr(results, "cavities", None)
    vertices = getattr(results, "vertices", None)

    origin = (0.0, 0.0, 0.0)
    ux = (1.0, 0.0, 0.0)
    uy = (0.0, 1.0, 0.0)
    uz = (0.0, 0.0, 1.0)
    if vertices is not None and len(vertices) >= 4:
        p1 = tuple(float(x) for x in vertices[0])
        p2 = tuple(float(x) for x in vertices[1])
        p3 = tuple(float(x) for x in vertices[2])
        p4 = tuple(float(x) for x in vertices[3])
        origin = p1
        ux = _unit_vec((p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]), (1.0, 0.0, 0.0))
        uy = _unit_vec((p3[0] - p1[0], p3[1] - p1[1], p3[2] - p1[2]), (0.0, 1.0, 0.0))
        uz = _unit_vec((p4[0] - p1[0], p4[1] - p1[1], p4[2] - p1[2]), (0.0, 0.0, 1.0))

    pockets: list[PocketInfo] = []
    # pyKVFinder encodes cavity 'KAA', 'KAB', ... in sorted alphabetical order starting at integer label 2
    for idx, key in enumerate(sorted(volumes.keys())):
        vol = volumes[key]
        label = idx + 2
        coords: list[tuple[float, float, float]] = []
        if cavities is not None:
            for i, j, k in _iter_cavity_voxel_indices(cavities, label):
                x = origin[0] + step * (i * ux[0] + j * uy[0] + k * uz[0])
                y = origin[1] + step * (i * ux[1] + j * uy[1] + k * uz[1])
                z = origin[2] + step * (i * ux[2] + j * uy[2] + k * uz[2])
                coords.append((x, y, z))

        res_list: list[str] = []
        seen_res: set[str] = set()
        for entry in raw_residues.get(key, []):
            if isinstance(entry, (list, tuple)) and len(entry) >= 3:
                lbl = _format_residue_label(str(entry[1]), str(entry[2]), str(entry[0]))
            else:
                lbl = str(entry)
            if lbl not in seen_res:
                seen_res.add(lbl)
                res_list.append(lbl)

        # Fallback center from receptor residue atoms if cavity voxel grid was unavailable
        if not coords and res_list and src.is_file():
            info = StructureInfo(src)
            for lbl in res_list:
                parts = lbl.split(":")
                if len(parts) == 3:
                    chain_q = "" if parts[0] == "_" else parts[0]
                    atoms = info._residue_atoms.get((chain_q, parts[1], parts[2]), [])
                    coords.extend((a.x, a.y, a.z) for a in atoms)

        center, dims = _coords_stats(coords, pad=step)
        pockets.append(
            PocketInfo(
                pocket_id=key,
                rank=idx + 1,
                backend="pyKVFinder",
                center=center,
                dimensions=dims,
                volume=float(vol),
                area=float(areas[key]) if key in areas else None,
                avg_depth=float(avg_depths[key]) if key in avg_depths else None,
                max_depth=float(max_depths[key]) if key in max_depths else None,
                hydropathy=float(hydropathy[key]) if key in hydropathy else None,
                residues=res_list,
            )
        )

    pockets.sort(key=lambda p: p.volume, reverse=True)
    for r, pocket in enumerate(pockets, start=1):
        pocket.rank = r
    return pockets[:max_pockets]


def parse_fpocket_output(out_dir: Path | str, max_pockets: int = 10) -> list[PocketInfo]:
    """Parse fpocket output directory (``*_info.txt`` and ``pockets/pocketN_atm.pdb``)."""
    root = Path(out_dir)
    info_files = sorted(root.glob("*_info.txt"))
    if not info_files:
        return []

    text = info_files[0].read_text(encoding="utf-8", errors="replace")
    metrics_by_num: dict[int, dict[str, float]] = {}
    cur_num: int | None = None
    for raw_line in text.splitlines():
        m_head = re.match(r"^\s*Pocket\s+(\d+)\s*:", raw_line)
        if m_head:
            cur_num = int(m_head.group(1))
            metrics_by_num[cur_num] = {}
            continue
        if cur_num is None:
            continue
        if ":" in raw_line:
            key_part, val_part = raw_line.split(":", 1)
            key_norm = key_part.strip().lower()
            try:
                val = float(val_part.strip().split()[0])
            except (ValueError, IndexError):
                continue
            metrics_by_num[cur_num][key_norm] = val

    pockets_dir = root / "pockets"
    pockets: list[PocketInfo] = []
    for num in sorted(metrics_by_num):
        m = metrics_by_num[num]
        atm_pdb = pockets_dir / f"pocket{num}_atm.pdb"
        coords: list[tuple[float, float, float]] = []
        residues: list[str] = []
        seen_res: set[str] = set()
        if atm_pdb.is_file():
            info = StructureInfo(atm_pdb)
            for atom in info.atoms:
                coords.append((atom.x, atom.y, atom.z))
                if atom.res_name.upper() not in WATER_RESIDUES:
                    lbl = _format_residue_label(atom.chain, atom.res_name, atom.res_seq)
                    if lbl not in seen_res:
                        seen_res.add(lbl)
                        residues.append(lbl)

        center, dims = _coords_stats(coords, pad=2.0)
        pockets.append(
            PocketInfo(
                pocket_id=f"pocket{num}",
                rank=num,
                backend="fpocket",
                center=center,
                dimensions=dims,
                volume=float(m.get("volume", 0.0)),
                area=m.get("total sasa") or m.get("surface area"),
                druggability_score=m.get("druggability score"),
                residues=residues,
            )
        )

    pockets.sort(
        key=lambda p: (p.druggability_score if p.druggability_score is not None else 0.0, p.volume),
        reverse=True,
    )
    for r, pocket in enumerate(pockets, start=1):
        pocket.rank = r
    return pockets[:max_pockets]


def detect_pockets_fpocket(
    pdb_path: Path | str,
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Run external ``fpocket`` executable inside an isolated temporary directory."""
    src = Path(pdb_path).resolve()
    registry = tools or ToolRegistry()
    exe = registry.find_executable("fpocket")
    if exe is None:
        raise RuntimeError("fpocket executable not found")

    with tempfile.TemporaryDirectory(prefix="carbondock_fpocket_") as tmp:
        tmp_path = Path(tmp)
        local_pdb = tmp_path / src.name
        shutil.copy2(src, local_pdb)
        runner = TaskRunner(cancel_event=cancel_event)
        res = runner.run(TaskSpec(name="fpocket", command=[str(exe), "-f", local_pdb.name], cwd=tmp_path))
        if not res.ok:
            raise RuntimeError(res.error or res.stderr or "fpocket failed")
        out_dir = tmp_path / f"{local_pdb.stem}_out"
        return parse_fpocket_output(out_dir, max_pockets=max_pockets)


def detect_pockets_builtin(
    pdb_path: Path | str,
    step: float = 1.5,
    min_volume: float = 50.0,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Pure-Python LIGSITE-style geometric cavity detector using 6-direction burial."""
    info = StructureInfo(pdb_path)
    prot_atoms: list[AtomRecord] = [
        a for a in info.atoms if a.record == "ATOM" and a.res_name.upper() not in WATER_RESIDUES and not a.is_hydrogen
    ]
    if not prot_atoms:
        prot_atoms = [a for a in info.atoms if a.res_name.upper() not in WATER_RESIDUES and not a.is_hydrogen]
    if not prot_atoms:
        return []

    xs = [a.x for a in prot_atoms]
    ys = [a.y for a in prot_atoms]
    zs = [a.z for a in prot_atoms]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)

    max_span = max(max_x - min_x, max_y - min_y, max_z - min_z)
    if max_span > 80.0 and step < 2.0:
        step = 2.0

    nx = max(3, int(math.ceil((max_x - min_x) / step)) + 1)
    ny = max(3, int(math.ceil((max_y - min_y) / step)) + 1)
    nz = max(3, int(math.ceil((max_z - min_z) / step)) + 1)

    # Mark protein vdW occupancy on 3D grid (radius ~2.4 A)
    grid = bytearray(nx * ny * nz)
    vdw_r = 2.4
    vdw_sq = vdw_r * vdw_r
    r_cells = int(math.ceil(vdw_r / step))
    nyz = ny * nz

    for atom in prot_atoms:
        gx = int(round((atom.x - min_x) / step))
        gy = int(round((atom.y - min_y) / step))
        gz = int(round((atom.z - min_z) / step))
        x0, x1 = max(0, gx - r_cells), min(nx - 1, gx + r_cells)
        y0, y1 = max(0, gy - r_cells), min(ny - 1, gy + r_cells)
        z0, z1 = max(0, gz - r_cells), min(nz - 1, gz + r_cells)
        for ix in range(x0, x1 + 1):
            dx = (min_x + ix * step) - atom.x
            dx2 = dx * dx
            base_x = ix * nyz
            for iy in range(y0, y1 + 1):
                dy = (min_y + iy * step) - atom.y
                dxy2 = dx2 + dy * dy
                if dxy2 > vdw_sq:
                    continue
                base_xy = base_x + iy * nz
                for iz in range(z0, z1 + 1):
                    dz = (min_z + iz * step) - atom.z
                    if dxy2 + dz * dz <= vdw_sq:
                        grid[base_xy + iz] = 1

    # Ray cast along +-X, +-Y, +-Z up to 10.0 A looking for protein walls
    max_ray_steps = max(2, int(round(10.0 / step)))
    cavity_burial: dict[int, int] = {}

    for ix in range(1, nx - 1):
        base_x = ix * nyz
        for iy in range(1, ny - 1):
            base_xy = base_x + iy * nz
            for iz in range(1, nz - 1):
                idx = base_xy + iz
                if grid[idx] != 0:
                    continue

                hits = 0
                min_hit_dist = max_ray_steps + 1

                for s in range(1, min(max_ray_steps + 1, nx - ix)):
                    if grid[idx + s * nyz]:
                        hits += 1
                        if s < min_hit_dist:
                            min_hit_dist = s
                        break
                for s in range(1, min(max_ray_steps + 1, ix + 1)):
                    if grid[idx - s * nyz]:
                        hits += 1
                        if s < min_hit_dist:
                            min_hit_dist = s
                        break
                for s in range(1, min(max_ray_steps + 1, ny - iy)):
                    if grid[idx + s * nz]:
                        hits += 1
                        if s < min_hit_dist:
                            min_hit_dist = s
                        break
                for s in range(1, min(max_ray_steps + 1, iy + 1)):
                    if grid[idx - s * nz]:
                        hits += 1
                        if s < min_hit_dist:
                            min_hit_dist = s
                        break
                for s in range(1, min(max_ray_steps + 1, nz - iz)):
                    if grid[idx + s]:
                        hits += 1
                        if s < min_hit_dist:
                            min_hit_dist = s
                        break
                for s in range(1, min(max_ray_steps + 1, iz + 1)):
                    if grid[idx - s]:
                        hits += 1
                        if s < min_hit_dist:
                            min_hit_dist = s
                        break

                if hits >= 4 and min_hit_dist * step <= 6.5:
                    cavity_burial[idx] = hits

    if not cavity_burial:
        return []

    # Build 4.0 A spatial hash of protein atoms for fast lining-residue lookup
    cell_size = 4.0
    atom_hash: dict[tuple[int, int, int], list[AtomRecord]] = {}
    for atom in prot_atoms:
        key = (
            int(math.floor(atom.x / cell_size)),
            int(math.floor(atom.y / cell_size)),
            int(math.floor(atom.z / cell_size)),
        )
        atom_hash.setdefault(key, []).append(atom)

    # Cluster 6-connected cavity voxels via BFS
    visited: set[int] = set()
    voxel_vol = step ** 3
    pockets: list[PocketInfo] = []

    for start_idx in cavity_burial:
        if start_idx in visited:
            continue
        queue = deque([start_idx])
        visited.add(start_idx)
        cluster: list[int] = []
        while queue:
            cur = queue.popleft()
            cluster.append(cur)
            ix = cur // nyz
            rem = cur % nyz
            iy = rem // nz
            iz = rem % nz
            for nb_ix, nb_iy, nb_iz in (
                (ix + 1, iy, iz),
                (ix - 1, iy, iz),
                (ix, iy + 1, iz),
                (ix, iy - 1, iz),
                (ix, iy, iz + 1),
                (ix, iy, iz - 1),
            ):
                if 0 <= nb_ix < nx and 0 <= nb_iy < ny and 0 <= nb_iz < nz:
                    nb_idx = nb_ix * nyz + nb_iy * nz + nb_iz
                    if nb_idx in cavity_burial and nb_idx not in visited:
                        visited.add(nb_idx)
                        queue.append(nb_idx)

        vol = len(cluster) * voxel_vol
        if vol < min_volume:
            continue

        coords: list[tuple[float, float, float]] = []
        burials: list[int] = []
        res_seen: set[str] = set()
        residues: list[str] = []
        lin_r2 = 5.0 * 5.0

        for cur in cluster:
            ix = cur // nyz
            rem = cur % nyz
            iy = rem // nz
            iz = rem % nz
            px = min_x + ix * step
            py = min_y + iy * step
            pz = min_z + iz * step
            coords.append((px, py, pz))
            burials.append(cavity_burial[cur])

            cx_i = int(math.floor(px / cell_size))
            cy_i = int(math.floor(py / cell_size))
            cz_i = int(math.floor(pz / cell_size))
            for ox in (-1, 0, 1):
                for oy in (-1, 0, 1):
                    for oz in (-1, 0, 1):
                        for atom in atom_hash.get((cx_i + ox, cy_i + oy, cz_i + oz), ()):
                            dx = px - atom.x
                            dy = py - atom.y
                            dz = pz - atom.z
                            if dx * dx + dy * dy + dz * dz <= lin_r2:
                                lbl = _format_residue_label(atom.chain, atom.res_name, atom.res_seq)
                                if lbl not in res_seen:
                                    res_seen.add(lbl)
                                    residues.append(lbl)

        center, dims = _coords_stats(coords, pad=step)
        avg_burial = sum(burials) / float(len(burials))
        pockets.append(
            PocketInfo(
                pocket_id=f"P{len(pockets) + 1:02d}",
                rank=len(pockets) + 1,
                backend="builtin",
                center=center,
                dimensions=dims,
                volume=round(vol, 2),
                avg_depth=round(avg_burial * 2.5, 2),
                max_depth=round(max(burials) * 2.5, 2),
                residues=residues,
            )
        )

    pockets.sort(key=lambda p: (p.volume * (p.avg_depth or 1.0)), reverse=True)
    for r, pocket in enumerate(pockets, start=1):
        pocket.rank = r
        pocket.pocket_id = f"P{r:02d}"
    return pockets[:max_pockets]


def estimate_ligand_volume(heavy_atoms: int = 0, radius_of_gyration: float = 0.0) -> float:
    """Estimate ligand molecular volume in A^3 from heavy-atom count or radius of gyration."""
    if heavy_atoms > 0:
        return max(80.0, float(heavy_atoms) * 18.0)
    if radius_of_gyration > 0:
        return max(120.0, (4.0 / 3.0) * math.pi * (float(radius_of_gyration) ** 3))
    return 300.0


def score_pocket_for_ligand(
    pocket: PocketInfo,
    heavy_atoms: int = 0,
    radius_of_gyration: float = 0.0,
    aspect_ratio: float = 0.21,
) -> PocketInfo:
    """Evaluate how well a pocket's volume and depth accommodate a ligand (0-100 score)."""
    est_vol = estimate_ligand_volume(heavy_atoms, radius_of_gyration)
    ratio = pocket.volume / max(1.0, est_vol)

    if ratio < 0.85:
        status = "Too small"
        base = max(5.0, 45.0 * ratio)
    elif ratio < 1.3:
        status = "Tight fit"
        base = 55.0 + 25.0 * ((ratio - 0.85) / 0.45)
    elif ratio <= 5.0:
        status = "Good fit"
        base = 85.0 + 15.0 * (1.0 - abs(ratio - 2.5) / 2.5)
    else:
        status = "Large cavity"
        base = max(55.0, 82.0 - 3.0 * (ratio - 5.0))

    bonus = 0.0
    if pocket.druggability_score is not None:
        bonus = max(0.0, min(10.0, float(pocket.druggability_score) * 10.0))
    elif pocket.avg_depth is not None:
        bonus = max(0.0, min(10.0, float(pocket.avg_depth) * 0.5))

    score = round(min(100.0, max(0.0, base + bonus)), 1)
    lig_edge = float(_optimal_box_edge(radius_of_gyration, aspect_ratio=aspect_ratio)) if radius_of_gyration > 0 else 20.0
    dx, dy, dz = pocket.dimensions
    rec_box = (
        round(max(lig_edge, min(dx + 6.0, 42.0)), 2),
        round(max(lig_edge, min(dy + 6.0, 42.0)), 2),
        round(max(lig_edge, min(dz + 6.0, 42.0)), 2),
    )

    pocket.ligand_fit_score = score
    pocket.ligand_fit_status = status
    pocket.recommended_box_size = rec_box
    return pocket


def rank_pockets_for_ligands(
    pockets: list[PocketInfo],
    ligands: Iterable[LigandItem] | None = None,
    aspect_ratio: float = 0.21,
) -> list[PocketInfo]:
    """Score and rank pockets against the largest active ligand in a series (or default box sizing)."""
    active = [
        lig
        for lig in (ligands or ())
        if lig.status not in {LigandStatus.FAILED, LigandStatus.SKIPPED}
    ]
    if active:
        max_ha = max((lig.descriptors.heavy_atoms for lig in active), default=0)
        max_rg = max((lig.descriptors.radius_of_gyration for lig in active), default=0.0)
        for pocket in pockets:
            score_pocket_for_ligand(pocket, heavy_atoms=max_ha, radius_of_gyration=max_rg, aspect_ratio=aspect_ratio)
        pockets.sort(
            key=lambda p: (
                p.ligand_fit_score if p.ligand_fit_score is not None else 0.0,
                p.druggability_score if p.druggability_score is not None else 0.0,
                p.volume,
            ),
            reverse=True,
        )
    else:
        for pocket in pockets:
            dx, dy, dz = pocket.dimensions
            pocket.recommended_box_size = (
                round(max(18.0, min(dx + 6.0, 42.0)), 2),
                round(max(18.0, min(dy + 6.0, 42.0)), 2),
                round(max(18.0, min(dz + 6.0, 42.0)), 2),
            )
        pockets.sort(
            key=lambda p: (
                p.druggability_score if p.druggability_score is not None else 0.0,
                p.volume,
            ),
            reverse=True,
        )

    for idx, pocket in enumerate(pockets, start=1):
        pocket.rank = idx
    return pockets


def detect_and_rank_pockets(
    pdb_path: Path | str,
    ligands: Iterable[LigandItem] | None = None,
    backend: str = "auto",
    tools: ToolRegistry | None = None,
    cancel_event: threading.Event | None = None,
    max_pockets: int = 10,
) -> list[PocketInfo]:
    """Detect binding pockets using the best available backend and rank them for the ligand(s)."""
    chosen = backend.strip().lower()
    if chosen == "auto":
        pockets: list[PocketInfo] | None = None
        if has_pykvfinder():
            try:
                pockets = detect_pockets_pykvfinder(pdb_path, max_pockets=max_pockets)
            except Exception:  # noqa: BLE001
                pockets = None
        if pockets is None and (tools or ToolRegistry()).find_executable("fpocket") is not None:
            try:
                pockets = detect_pockets_fpocket(pdb_path, tools=tools, cancel_event=cancel_event, max_pockets=max_pockets)
            except Exception:  # noqa: BLE001
                pockets = None
        if pockets is None:
            pockets = detect_pockets_builtin(pdb_path, max_pockets=max_pockets)
    elif chosen == "pykvfinder":
        pockets = detect_pockets_pykvfinder(pdb_path, max_pockets=max_pockets)
    elif chosen == "fpocket":
        pockets = detect_pockets_fpocket(pdb_path, tools=tools, cancel_event=cancel_event, max_pockets=max_pockets)
    elif chosen == "builtin":
        pockets = detect_pockets_builtin(pdb_path, max_pockets=max_pockets)
    else:
        raise ValueError(f"Unknown pocket detection backend: {backend!r}")

    return rank_pockets_for_ligands(pockets, ligands=ligands)
