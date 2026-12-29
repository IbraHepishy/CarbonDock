"""PocketInfo dataclass, shared geometry helpers, and pure-Python LIGSITE-style cavity detector."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any

from carbondock.chemistry.structure import WATER_RESIDUES, AtomRecord, StructureInfo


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
    agreement_count: int = 1
    agreement_total: int = 1
    source_backends: list[str] = field(default_factory=list)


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


def _coords_stats(
    coords: list[tuple[float, float, float]],
    pad: float = 1.0,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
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
