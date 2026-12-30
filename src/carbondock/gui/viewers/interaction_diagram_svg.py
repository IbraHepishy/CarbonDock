"""Atom-linked 2D interaction anchor mapping, anti-crossing layout, and SVG 1.2 Tiny renderer."""

from __future__ import annotations

from dataclasses import dataclass
import html
import math
from pathlib import Path
from typing import Any

from carbondock.analysis.plip_models import InteractionRecord, PLIPReport
from carbondock.core.models import LigandItem
from carbondock.gui.theme import INTERACTION_COLORS, get_palette
from carbondock.gui.viewers.diagram_2d_utils import (
    render_ligand_svg_with_coords,
    resolve_pill_collisions,
)
from carbondock.gui.viewers.molecule_2d_preview import _load_rdkit_mol

try:
    from rdkit import Chem
except Exception:  # pragma: no cover
    Chem = None  # type: ignore[assignment]


KIND_LABELS: dict[str, str] = {
    "hbond": "H-Bond",
    "hydrophobic": "Hydrophobic",
    "water_bridge": "Water-Bridge",
    "salt_bridge": "Salt Bridge",
    "pi_stack": "π-Stack",
    "pi_cation": "Cation-π",
    "halogen": "Halogen",
    "metal": "Metal",
}

_KIND_ORDER: tuple[str, ...] = (
    "hbond",
    "water_bridge",
    "salt_bridge",
    "pi_stack",
    "pi_cation",
    "halogen",
    "metal",
    "hydrophobic",
)


def inter_key(inter: InteractionRecord) -> str:
    return f"{inter.res_chain}:{inter.res_type}{inter.res_nr}:{inter.kind}"


def capsule_sdf(qx: float, qy: float, hw: float, hh: float) -> float:
    """Signed distance from (qx, qy) to a horizontal stadium capsule centered at (0, 0)."""
    seg_half = max(0.0, hw - hh)
    cx_seg = max(-seg_half, min(seg_half, qx))
    return math.hypot(qx - cx_seg, qy) - hh


def place_hydrophobic_arc(
    px: float,
    py: float,
    ux: float,
    uy: float,
    *,
    hw: float,
    hh: float,
    arc_r: float,
    half_span: float = 0.90,
    gap: float = 5.0,
) -> tuple[float, float]:
    """Return arc center along inward unit vector (ux, uy) so the entire arc clears the capsule."""
    ang_to_c = math.atan2(uy, ux)
    sample_angles = [ang_to_c + frac * half_span for frac in (-1.0, -0.5, 0.0, 0.5, 1.0)]
    t_box = min(hw / max(abs(ux), 1e-4), hh / max(abs(uy), 1e-4))
    t = max(0.0, t_box - arc_r * math.cos(half_span) + gap)
    for _ in range(80):
        ax, ay = ux * t, uy * t
        if all(capsule_sdf(ax + math.cos(a) * arc_r, ay + math.sin(a) * arc_r, hw, hh) >= gap for a in sample_angles):
            break
        t += 1.0
    return px + ux * t, py + uy * t


@dataclass
class AtomAnchor:
    """2D anchor tying an interaction record to its real ligand atom & chemical label."""

    atom_idx: int | None
    xy_norm: tuple[float, float]
    outward_dir: tuple[float, float]
    atom_label: str
    matched_3d: bool = False


def _load_pose_file(path: Path | str | None) -> Any:
    if not path or Chem is None:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    ext = p.suffix.lower()
    try:
        if ext in {".sdf", ".sd", ".mol"}:
            return Chem.MolFromMolFile(str(p), removeHs=False)
        if ext == ".mol2":
            return Chem.MolFromMol2File(str(p), removeHs=False)
        if ext == ".pdb":
            return Chem.MolFromPDBFile(str(p), removeHs=False)
    except Exception:  # noqa: BLE001
        return None
    return None


def load_pose_rdkit_mol(
    ligand: LigandItem | None,
    report: PLIPReport | None,
    pose_id: int | None = None,
) -> Any:
    """Load the exact docked pose RDKit molecule (preferring SDF for preserved bond orders & 3D coords)."""
    if ligand is not None:
        target_pid = pose_id if pose_id is not None else (report.pose_id if report is not None else None)
        candidates = list(ligand.target_poses or [])
        for eng_poses in (ligand.engine_poses or {}).values():
            candidates.extend(eng_poses)
        matched = next((ps for ps in candidates if target_pid is not None and ps.pose_id == target_pid), None)
        if matched is None and ligand.best_target_pose is not None:
            matched = ligand.best_target_pose
        if matched is not None:
            for path in (matched.sdf_path, matched.pdb_path):
                mol = _load_pose_file(path)
                if mol is not None:
                    return mol
        return _load_rdkit_mol(ligand)
    return None


def _strip_hs_keep_3d(mol: Any) -> Any:
    if mol is None or Chem is None:
        return None
    try:
        no_h = Chem.RemoveHs(Chem.Mol(mol))
        if no_h is not None and no_h.GetNumAtoms() > 0:
            return no_h
    except Exception:  # noqa: BLE001
        pass
    return mol


def _fallback_atom_type(inter: InteractionRecord) -> str:
    raw = str(inter.extra.get("lig_atom_type") or "").strip()
    mapping = {
        "O2": "C=O",
        "O3": "OH",
        "O.co2": "COO⁻",
        "Nam": "NH",
        "N2": "N",
        "Nar": "N",
        "N3": "NH",
        "N4": "N+",
        "Hal": "Hal",
    }
    if raw in mapping:
        return mapping[raw]
    if raw in {"F", "Cl", "Br", "I", "S", "P", "N", "O", "C", "Ring", "Anion", "Cation"}:
        return raw
    if inter.kind == "pi_stack":
        return "Ring"
    if inter.kind == "hydrophobic":
        return "C"
    if inter.kind == "pi_cation":
        return "Ring" if inter.extra.get("protcharged") else "N+"
    if inter.kind == "salt_bridge":
        return "COO⁻" if inter.extra.get("protispos") else "N+"
    return ""


def format_ligand_atom_label(inter: InteractionRecord, mol_no_h: Any, atom_idx: int | None) -> str:
    """Return a concise, human-friendly medicinal chemistry ligand atom label."""
    if inter.kind == "pi_stack":
        return "Ring"
    if inter.kind == "pi_cation" and inter.extra.get("protcharged"):
        return "Ring"
    if mol_no_h is None or atom_idx is None or atom_idx < 0 or atom_idx >= mol_no_h.GetNumAtoms():
        return _fallback_atom_type(inter)
    atom = mol_no_h.GetAtomWithIdx(atom_idx)
    sym = str(atom.GetSymbol())
    if inter.kind == "halogen":
        return sym
    if inter.kind == "hydrophobic":
        return "Ar-C" if atom.GetIsAromatic() else sym
    if inter.kind in ("hbond", "water_bridge"):
        if sym == "O":
            for b in atom.GetBonds():
                other = b.GetOtherAtom(atom)
                if other.GetSymbol() == "C" and float(b.GetBondTypeAsDouble()) >= 1.9:
                    return "C=O"
            return "OH" if atom.GetTotalNumHs(includeNeighbors=True) > 0 else "O"
        if sym == "N":
            if atom.GetTotalNumHs(includeNeighbors=True) > 0 or str(inter.extra.get("lig_atom_type") or "") == "Nam":
                return "NH"
            return "N"
        return sym
    if inter.kind == "salt_bridge":
        if atom.GetFormalCharge() > 0 or sym == "N":
            return "N+"
        if sym == "O" or atom.GetFormalCharge() < 0:
            return "COO⁻"
        return sym
    return sym


def _outward_vec(
    atom_idx: int | None, xy: tuple[float, float], mol_no_h: Any,
    coords: dict[int, tuple[float, float]], *, kind: str = "",
) -> tuple[float, float]:
    cx, cy = xy[0] - 0.5, xy[1] - 0.5
    c_len = math.hypot(cx, cy)
    rcx, rcy = (cx / c_len, cy / c_len) if c_len > 1e-4 else (0.0, -1.0)
    if kind == "hydrophobic" or mol_no_h is None or atom_idx is None or not (0 <= atom_idx < mol_no_h.GetNumAtoms()):
        return rcx, rcy
    atom = mol_no_h.GetAtomWithIdx(atom_idx)
    nbs = [coords[nb.GetIdx()] for nb in atom.GetNeighbors() if nb.GetIdx() in coords]
    if not nbs:
        return rcx, rcy
    mx = sum(p[0] for p in nbs) / len(nbs)
    my = sum(p[1] for p in nbs) / len(nbs)
    dx, dy = xy[0] - mx, xy[1] - my
    d_len = math.hypot(dx, dy)
    if d_len < 1e-4:
        return rcx, rcy
    # Only polar/terminal atoms near the center blend heavily with bonded-neighbor-away
    w_nb = 0.72 if (c_len < 0.09 or atom.GetDegree() <= 1) else 0.14
    w_rad = 1.0 - w_nb
    bx, by = (dx / d_len) * w_nb + rcx * w_rad, (dy / d_len) * w_nb + rcy * w_rad
    b_len = math.hypot(bx, by)
    return (bx / b_len, by / b_len) if b_len > 1e-4 else (rcx, rcy)


def build_hydrophobic_contour_arcs(
    items: list[InteractionRecord],
    centers: list[tuple[float, float]],
    *,
    cx: float = 0.0,
    cy: float = 0.0,
    max_gap_rad: float = 1.08,
) -> list[tuple[float, float, list[int]]]:
    """Group contiguous hydrophobic residues into smooth pocket-wall contour arcs (wrapping ±π)."""
    n = len(items)
    if n == 0 or len(centers) != n:
        return []
    ordered = sorted(
        [(math.atan2(centers[i][1] - cy, centers[i][0] - cx), i) for i in range(n)],
        key=lambda t: t[0],
    )
    non_hy_pos = next((pos for pos, (_a, idx) in enumerate(ordered) if items[idx].kind != "hydrophobic"), None)
    if non_hy_pos is None:
        # All contacts are hydrophobic: draw one calm continuous contour ring
        return [(0.0, 2.0 * math.pi, [idx for _a, idx in ordered])]

    # Walk clockwise starting right at a non-hydrophobic item so wraparound runs stay contiguous
    walk: list[tuple[float, int]] = []
    prev_a: float | None = None
    for step in range(n + 1):
        a, idx = ordered[(non_hy_pos + step) % n]
        if prev_a is not None:
            while a < prev_a:
                a += 2.0 * math.pi
        walk.append((a, idx))
        prev_a = a

    arcs: list[tuple[float, float, list[int]]] = []
    run_idx: list[int] = []
    run_ang: list[float] = []
    left_bound: float | None = None

    def _flush(right_bound: float | None) -> None:
        if not run_idx:
            return
        base_pad = 0.22 if len(run_ang) == 1 else 0.14
        pad_l = min(base_pad, 0.40 * (run_ang[0] - left_bound)) if left_bound is not None else base_pad
        pad_r = min(base_pad, 0.40 * (right_bound - run_ang[-1])) if right_bound is not None else base_pad
        a0 = run_ang[0] - max(0.06, pad_l)
        a1 = run_ang[-1] + max(0.06, pad_r)
        if a1 <= a0:
            mid = (a0 + a1) * 0.5
            a0, a1 = mid - 0.10, mid + 0.10
        arcs.append((a0, a1, list(run_idx)))
        run_idx.clear()
        run_ang.clear()

    for a, idx in walk:
        if items[idx].kind == "hydrophobic":
            if run_ang and (a - run_ang[-1]) > max_gap_rad:
                mid_split = (run_ang[-1] + a) * 0.5
                _flush(mid_split)
                left_bound = mid_split
            run_idx.append(idx)
            run_ang.append(a)
        else:
            _flush(a)
            left_bound = a
    _flush(None)
    return arcs


def sample_ellipse_arc(
    cx: float, cy: float, rx: float, ry: float, a_start: float, a_end: float, *, step_rad: float = 0.07,
) -> list[tuple[float, float]]:
    """Sample smooth points along an elliptical arc from a_start to a_end."""
    span = max(0.0, a_end - a_start)
    steps = max(5, int(math.ceil(span / max(0.02, step_rad))))
    return [(cx + math.cos(a_start + span * (k / steps)) * rx, cy + math.sin(a_start + span * (k / steps)) * ry) for k in range(steps + 1)]


def _aromatic_ring_centroids(mol_no_h: Any, conf: Any, coords: dict[int, tuple[float, float]]) -> list[tuple[tuple[float, float, float], tuple[float, float], tuple[int, ...]]]:
    if mol_no_h is None:
        return []
    out = []
    try:
        ri = mol_no_h.GetRingInfo()
        for ring in ri.AtomRings():
            if not ring or not all(mol_no_h.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
                continue
            pts2 = [coords[i] for i in ring if i in coords]
            if not pts2:
                continue
            c2 = (sum(p[0] for p in pts2) / len(pts2), sum(p[1] for p in pts2) / len(pts2))
            if conf is not None:
                c3 = (
                    sum(float(conf.GetAtomPosition(i).x) for i in ring) / len(ring),
                    sum(float(conf.GetAtomPosition(i).y) for i in ring) / len(ring),
                    sum(float(conf.GetAtomPosition(i).z) for i in ring) / len(ring),
                )
            else:
                c3 = (0.0, 0.0, 0.0)
            out.append((c3, c2, tuple(ring)))
    except Exception:  # noqa: BLE001
        pass
    return out


def resolve_interaction_anchors(
    interactions: list[InteractionRecord],
    mol_3d: Any,
    atom_coords_norm: dict[int, tuple[float, float]],
) -> dict[str, AtomAnchor]:
    """Map every interaction record to its real 2D ligand atom coordinate, outward vector & atom label."""
    anchors: dict[str, AtomAnchor] = {}
    mol_no_h = _strip_hs_keep_3d(mol_3d)
    conf = mol_no_h.GetConformer() if (mol_no_h is not None and mol_no_h.GetNumConformers() > 0) else None
    rings = _aromatic_ring_centroids(mol_no_h, conf, atom_coords_norm)
    used_fallback: set[int] = set()

    for idx, inter in enumerate(interactions):
        key = inter_key(inter)
        lig_coord = inter.extra.get("lig_coord")
        matched_idx: int | None = None
        matched_xy: tuple[float, float] | None = None
        matched_3d = False

        if (
            mol_no_h is not None
            and conf is not None
            and isinstance(lig_coord, (tuple, list))
            and len(lig_coord) == 3
            and atom_coords_norm
        ):
            lx, ly, lz = float(lig_coord[0]), float(lig_coord[1]), float(lig_coord[2])
            if (inter.kind == "pi_stack" or (inter.kind == "pi_cation" and inter.extra.get("protcharged"))) and rings:
                best_ring = min(
                    rings,
                    key=lambda r: math.sqrt((r[0][0] - lx) ** 2 + (r[0][1] - ly) ** 2 + (r[0][2] - lz) ** 2),
                )
                r_dist = math.sqrt((best_ring[0][0] - lx) ** 2 + (best_ring[0][1] - ly) ** 2 + (best_ring[0][2] - lz) ** 2)
                if r_dist <= 1.25:
                    matched_idx = best_ring[2][0]
                    matched_xy = best_ring[1]
                    matched_3d = True
            if not matched_3d:
                best_atom = None
                best_dist = 999.0
                for a_idx in range(mol_no_h.GetNumAtoms()):
                    if a_idx not in atom_coords_norm:
                        continue
                    pos = conf.GetAtomPosition(a_idx)
                    d = math.sqrt((float(pos.x) - lx) ** 2 + (float(pos.y) - ly) ** 2 + (float(pos.z) - lz) ** 2)
                    if d < best_dist:
                        best_dist = d
                        best_atom = a_idx
                if best_atom is not None and best_dist <= 0.85:
                    matched_idx = best_atom
                    matched_xy = atom_coords_norm[best_atom]
                    matched_3d = True

        if not matched_3d and mol_no_h is not None and atom_coords_norm:
            if (inter.kind == "pi_stack" or (inter.kind == "pi_cation" and inter.extra.get("protcharged"))) and rings:
                matched_idx = rings[0][2][0]
                matched_xy = rings[0][1]
            else:
                want_syms = (
                    {"F", "Cl", "Br", "I"} if inter.kind == "halogen"
                    else {"N", "O", "S"} if inter.kind in ("hbond", "water_bridge", "salt_bridge", "metal")
                    else {"C"}
                )
                cands = [
                    i for i in range(mol_no_h.GetNumAtoms())
                    if i in atom_coords_norm and mol_no_h.GetAtomWithIdx(i).GetSymbol() in want_syms
                ]
                unused = [i for i in cands if i not in used_fallback]
                pool = unused or cands
                if pool:
                    # Prefer outer atoms (further from centroid) for hydrophobic contacts
                    if inter.kind == "hydrophobic":
                        chosen = max(pool, key=lambda i: math.hypot(atom_coords_norm[i][0] - 0.5, atom_coords_norm[i][1] - 0.5))
                    else:
                        chosen = pool[0]
                    matched_idx = chosen
                    matched_xy = atom_coords_norm[chosen]
                    used_fallback.add(chosen)

        if matched_xy is not None:
            out_dir = _outward_vec(matched_idx, matched_xy, mol_no_h, atom_coords_norm, kind=inter.kind)
            lbl = format_ligand_atom_label(inter, mol_no_h, matched_idx)
            anchors[key] = AtomAnchor(
                atom_idx=matched_idx,
                xy_norm=matched_xy,
                outward_dir=out_dir,
                atom_label=lbl,
                matched_3d=matched_3d,
            )
        else:
            ang = -math.pi * 0.5 + (2.0 * math.pi * idx) / max(1, len(interactions))
            anchors[key] = AtomAnchor(
                atom_idx=None,
                xy_norm=(0.5 + math.cos(ang) * 0.35, 0.5 + math.sin(ang) * 0.35),
                outward_dir=(math.cos(ang), math.sin(ang)),
                atom_label=_fallback_atom_type(inter),
                matched_3d=False,
            )
    return anchors


def compute_atom_guided_layout(
    items: list[InteractionRecord],
    anchors: dict[str, AtomAnchor],
    *,
    rx: float,
    ry: float,
    pill_w: float,
    pill_h: float,
    half_w: float,
    half_h: float,
    excl: tuple[float, float, float, float],
    custom_offsets: dict[str, tuple[float, float]],
    margin: float = 10.0,
) -> list[tuple[float, float]]:
    """Place residue pills near their linked ligand atoms while preventing crossings and overlaps."""
    n = len(items)
    if n == 0:
        return []

    raw_angles: list[float] = []
    for idx, inter in enumerate(items):
        anc = anchors.get(inter_key(inter))
        if anc is not None:
            raw_angles.append(math.atan2(anc.outward_dir[1], anc.outward_dir[0]))
        else:
            raw_angles.append(-math.pi * 0.5 + (2.0 * math.pi * idx) / n)

    # Order clockwise by desired atom angle and gently enforce minimum angular separation
    ordered = sorted(range(n), key=lambda i: raw_angles[i])
    spread = [raw_angles[i] for i in ordered]
    min_step = (2.0 * math.pi) / max(n * 1.28, 1.0)
    for _pass in range(4):
        for k in range(n):
            nxt = (k + 1) % n
            diff = spread[nxt] - spread[k]
            if nxt == 0:
                diff += 2.0 * math.pi
            if diff < min_step:
                push = (min_step - diff) * 0.5
                spread[k] -= push
                spread[nxt] += push
        spread = [((a + math.pi) % (2.0 * math.pi)) - math.pi for a in spread]
        order_zip = sorted(zip(ordered, spread), key=lambda kv: kv[1])
        ordered = [kv[0] for kv in order_zip]
        spread = [kv[1] for kv in order_zip]

    final_angles = [0.0] * n
    for idx_i, ang in zip(ordered, spread):
        final_angles[idx_i] = ang

    raw_centers: list[tuple[float, float]] = []
    sizes: list[tuple[float, float]] = []
    for idx, inter in enumerate(items):
        key = inter_key(inter)
        if key in custom_offsets:
            raw_centers.append(custom_offsets[key])
        else:
            a = final_angles[idx]
            raw_centers.append((math.cos(a) * rx, math.sin(a) * ry))
        sizes.append((pill_w, pill_h))

    resolved = resolve_pill_collisions(
        raw_centers,
        sizes,
        (-half_w + 10.0, -half_h + 10.0, half_w - 10.0, half_h - 10.0),
        exclusion_rect=excl,
        margin=margin,
        iterations=85,
    )
    return [
        raw_centers[i] if inter_key(items[i]) in custom_offsets else resolved[i]
        for i in range(n)
    ]


def _separate_distance_badges(badges: list[list[float]], min_w: float = 46.0, min_h: float = 20.0) -> None:
    """Nudge nearby distance pills apart so adjacent bonds never overlap."""
    n = len(badges)
    for _ in range(18):
        moved = False
        for i in range(n):
            for j in range(i + 1, n):
                dx, dy = badges[j][0] - badges[i][0], badges[j][1] - badges[i][1]
                ox = min_w - abs(dx)
                oy = min_h - abs(dy)
                if ox > 0.0 and oy > 0.0:
                    moved = True
                    if oy <= ox:
                        s = 1.0 if dy >= 0 else -1.0
                        badges[i][1] -= s * oy * 0.55
                        badges[j][1] += s * oy * 0.55
                    else:
                        s = 1.0 if dx >= 0 else -1.0
                        badges[i][0] -= s * ox * 0.55
                        badges[j][0] += s * ox * 0.55
        if not moved:
            break


def _arrow_head_svg(x1: float, y1: float, x2: float, y2: float, col: str, size: float = 6.5) -> str:
    dx, dy = x2 - x1, y2 - y1
    d = max(1e-4, math.hypot(dx, dy))
    ux, uy = dx / d, dy / d
    px, py = -uy, ux
    bx, by = x2 - ux * size, y2 - uy * size
    p1x, p1y = bx + px * (size * 0.52), by + py * (size * 0.52)
    p2x, p2y = bx - px * (size * 0.52), by - py * (size * 0.52)
    return f'<polygon points="{x2:.1f},{y2:.1f} {p1x:.1f},{p1y:.1f} {p2x:.1f},{p2y:.1f}" fill="{col}"/>'


def build_interaction_svg(
    items: list[InteractionRecord],
    *,
    ligand_label: str,
    mol_3d: Any,
    theme: str,
    show_dist: bool = True,
    custom_offsets_world: dict[str, tuple[float, float]] | None = None,
) -> str:
    """Build a publication-grade SVG 1.2 Tiny 2D interaction map with linked ligand atoms & swatch legend."""
    p = get_palette(theme)
    ic = INTERACTION_COLORS.get(theme, INTERACTION_COLORS["light"])
    is_dark = theme == "dark"
    w, h = 920.0, 560.0
    hdr_h, ftr_h = 40.0, 44.0
    cy = hdr_h + (h - hdr_h - ftr_h) * 0.5
    cx = w * 0.5
    mol_w, mol_h = 360.0, 215.0
    mol_x0, mol_y0 = cx - mol_w * 0.5, cy - mol_h * 0.5
    pill_w, pill_h = 138.0, 36.0
    hy_hw, hy_hh = 59.0, 15.0
    wall_rx, wall_ry = mol_w * 0.535, mol_h * 0.555

    mol_frag, coords_px, _mol_2d = render_ligand_svg_with_coords(
        mol_3d, int(mol_w), int(mol_h), dark=is_dark
    )
    coords_norm = {idx: (px / mol_w, py / mol_h) for idx, (px, py) in coords_px.items()}
    anchors = resolve_interaction_anchors(items, mol_3d, coords_norm)

    excl = (-mol_w * 0.5 - 12.0, -mol_h * 0.5 - 8.0, mol_w * 0.5 + 12.0, mol_h * 0.5 + 18.0)
    centers = compute_atom_guided_layout(
        items,
        anchors,
        rx=322.0,
        ry=166.0,
        pill_w=pill_w,
        pill_h=pill_h,
        half_w=w * 0.5 - 8.0,
        half_h=(h - hdr_h - ftr_h) * 0.5 - 8.0,
        excl=excl,
        custom_offsets=custom_offsets_world or {},
        margin=11.0,
    )

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" width="{int(w)}" height="{int(h)}">',
        f'<rect width="{int(w)}" height="{int(h)}" fill="{p["surface_bg"]}"/>',
        # Top header strip
        f'<rect x="0" y="0" width="{int(w)}" height="{int(hdr_h)}" fill="{p["header_bg"]}" fill-opacity="0.55"/>',
        f'<path d="M 0 {hdr_h:.1f} L {w:.1f} {hdr_h:.1f}" stroke="{p["border"]}" stroke-width="1"/>',
        f'<text x="18" y="25" fill="{p["text"]}" font-family="IBM Plex Sans, sans-serif" font-size="13.5" font-weight="700">'
        f'{html.escape((ligand_label or "Ligand")[:34])}</text>',
        f'<text x="{min(360, 26 + len((ligand_label or "Ligand")[:34]) * 8.2):.1f}" y="24.5" fill="{p["muted"]}" '
        f'font-family="IBM Plex Sans, sans-serif" font-size="10.5">·  2D Interaction Map</text>',
    ]

    # Active interaction count chips in header
    counts: dict[str, int] = {}
    for it in items:
        counts[it.kind] = counts.get(it.kind, 0) + 1
    chip_x = w - 16.0
    for kind in reversed([k for k in _KIND_ORDER if counts.get(k, 0) > 0]):
        col = ic.get(kind, p["primary"])
        label = f"{counts[kind]} {KIND_LABELS.get(kind, kind)}"
        cw = max(62.0, len(label) * 6.3 + 22.0)
        chip_x -= cw
        parts.append(
            f'<rect x="{chip_x:.1f}" y="9" width="{cw:.1f}" height="22" rx="11" '
            f'fill="{col}" fill-opacity="{"0.20" if is_dark else "0.12"}" stroke="{col}" stroke-width="1"/>'
        )
        parts.append(f'<circle cx="{chip_x + 11:.1f}" cy="20" r="3" fill="{col}"/>')
        parts.append(
            f'<text x="{chip_x + cw * 0.5 + 5:.1f}" y="23.5" text-anchor="middle" fill="{p["text"]}" '
            f'font-family="IBM Plex Sans, sans-serif" font-size="9.5" font-weight="600">{html.escape(label)}</text>'
        )
        chip_x -= 7.0

    # Ultra-faint binding-pocket boundary halo
    parts.append(
        f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{wall_rx:.1f}" ry="{wall_ry:.1f}" '
        f'fill="{p["primary"]}" fill-opacity="{"0.025" if is_dark else "0.018"}" '
        f'stroke="{p["border"]}" stroke-width="0.9" stroke-dasharray="4 4" stroke-opacity="0.26"/>'
    )

    # Pre-clamp placed residue centers so pocket contours & tethers align identically
    placed: list[tuple[float, float]] = [
        (
            max(pill_w * 0.5 + 10.0, min(w - pill_w * 0.5 - 10.0, cx + dx)),
            max(hdr_h + pill_h * 0.5 + 10.0, min(h - ftr_h - pill_h * 0.5 - 10.0, cy + dy)),
        )
        for dx, dy in centers
    ]

    # Smooth PoseView/Maestro-style hydrophobic pocket contour ribbons hugging the ligand wall
    hydro_col = ic.get("hydrophobic", p["warning"])
    contour_arcs = build_hydrophobic_contour_arcs(items, placed, cx=cx, cy=cy, max_gap_rad=1.08)
    for a0, a1, _members in contour_arcs:
        pts = sample_ellipse_arc(cx, cy, wall_rx, wall_ry, a0, a1, step_rad=0.07)
        d_str = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
        parts.append(
            f'<path d="{d_str}" fill="none" stroke="{hydro_col}" stroke-width="11" '
            f'stroke-opacity="{"0.22" if is_dark else "0.14"}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
        parts.append(
            f'<path d="{d_str}" fill="none" stroke="{hydro_col}" stroke-width="2.2" '
            f'stroke-opacity="0.86" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    # Atom halos beneath ligand bonds/letters (directional overrides hydrophobic on shared atoms)
    halo_by_atom: dict[int, tuple[float, float, str, bool]] = {}
    for inter in items:
        anc = anchors.get(inter_key(inter))
        if anc is None or anc.atom_idx is None:
            continue
        ax, ay = mol_x0 + anc.xy_norm[0] * mol_w, mol_y0 + anc.xy_norm[1] * mol_h
        is_dir = inter.kind != "hydrophobic"
        prev = halo_by_atom.get(anc.atom_idx)
        if prev is None or (is_dir and not prev[3]):
            halo_by_atom[anc.atom_idx] = (ax, ay, ic.get(inter.kind, p["primary"]), is_dir)
    for ax, ay, col, is_dir in halo_by_atom.values():
        if is_dir:
            parts.append(
                f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="9.5" fill="{col}" fill-opacity="{"0.24" if is_dark else "0.16"}" '
                f'stroke="{col}" stroke-width="1.25" stroke-opacity="0.78"/>'
            )
        else:
            parts.append(
                f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="4.6" fill="{col}" fill-opacity="{"0.26" if is_dark else "0.18"}"/>'
            )

    # Connectors + clean pocket-wall hydrophobic tethers
    dist_badges: list[list[float]] = []
    dist_meta: list[tuple[str, str]] = []
    for inter, (px, py) in zip(items, placed):
        anc = anchors.get(inter_key(inter))
        if anc is not None and mol_frag:
            ax, ay = mol_x0 + anc.xy_norm[0] * mol_w, mol_y0 + anc.xy_norm[1] * mol_h
        else:
            a_fb = math.atan2(py - cy, px - cx)
            ax, ay = cx + math.cos(a_fb) * 110.0, cy + math.sin(a_fb) * 70.0
        col = ic.get(inter.kind, p["primary"])

        if inter.kind == "hydrophobic":
            theta = math.atan2(py - cy, px - cx)
            wx, wy = cx + math.cos(theta) * wall_rx, cy + math.sin(theta) * wall_ry
            tdx, tdy = wx - px, wy - py
            td = max(1e-4, math.hypot(tdx, tdy))
            tux, tuy = tdx / td, tdy / td
            t_edge = min((hy_hw + 1.5) / max(abs(tux), 1e-4), (hy_hh + 1.5) / max(abs(tuy), 1e-4))
            bx, by = px + tux * t_edge, py + tuy * t_edge
            if td > t_edge + 3.0:
                parts.append(
                    f'<path d="M {bx:.1f} {by:.1f} L {wx:.1f} {wy:.1f}" fill="none" stroke="{col}" '
                    f'stroke-width="1.15" stroke-dasharray="2.5 2.5" stroke-opacity="0.62" stroke-linecap="round"/>'
                )
            parts.append(f'<circle cx="{wx:.1f}" cy="{wy:.1f}" r="3.2" fill="{col}"/>')
            continue

        dx_a, dy_a = ax - px, ay - py
        d_a = max(1e-4, math.hypot(dx_a, dy_a))
        ux, uy = dx_a / d_a, dy_a / d_a

        # Directional connector: start just outside the atom halo, end at residue pill edge
        sx, sy = ax - ux * 11.5, ay - uy * 11.5
        t_pill = min((pill_w * 0.5 + 2.0) / max(abs(ux), 1e-4), (pill_h * 0.5 + 2.0) / max(abs(uy), 1e-4))
        ex, ey = px + ux * t_pill, py + uy * t_pill
        ctrl_x = (sx + ex) * 0.5 - uy * 7.5
        ctrl_y = (sy + ey) * 0.5 + ux * 7.5
        dash = "6 4" if inter.kind in ("hbond", "water_bridge") else "7 3 2 3"
        parts.append(
            f'<path d="M {sx:.1f} {sy:.1f} Q {ctrl_x:.1f} {ctrl_y:.1f} {ex:.1f} {ey:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="1.9" stroke-dasharray="{dash}" stroke-linecap="round"/>'
        )
        if inter.kind == "hbond":
            if bool(inter.extra.get("protisdon", False)):
                parts.append(_arrow_head_svg(ctrl_x, ctrl_y, sx, sy, col))
                parts.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="2.8" fill="{col}"/>')
            else:
                parts.append(_arrow_head_svg(ctrl_x, ctrl_y, ex, ey, col))
                parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="2.6" fill="{col}"/>')
        else:
            parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="2.6" fill="{col}"/>')
            parts.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="2.6" fill="{col}"/>')

        if show_dist and inter.distance > 0:
            mx = 0.23 * sx + 0.50 * ctrl_x + 0.27 * ex
            my = 0.23 * sy + 0.50 * ctrl_y + 0.27 * ey
            dist_badges.append([mx, my])
            dist_meta.append((col, f"{inter.distance:.1f} Å"))

    # Separate nearby distance badges cleanly before drawing
    _separate_distance_badges(dist_badges)
    for (mx, my), (col, txt) in zip(dist_badges, dist_meta):
        parts.append(
            f'<rect x="{mx - 21:.1f}" y="{my - 8.5:.1f}" width="42" height="17" rx="8.5" '
            f'fill="{p["surface_bg"]}" stroke="{col}" stroke-width="0.95"/>'
        )
        parts.append(
            f'<text x="{mx:.1f}" y="{my + 3.2:.1f}" text-anchor="middle" fill="{col}" '
            f'font-family="IBM Plex Mono, monospace" font-size="9.5" font-weight="600">{txt}</text>'
        )

    # Center RDKit vector structure on top of halo underlay
    if mol_frag:
        parts.append(f'<g transform="translate({mol_x0:.1f},{mol_y0:.1f})">{mol_frag}</g>')
    else:
        cl = html.escape((ligand_label or "Ligand")[:20])
        parts.append(
            f'<rect x="{cx - 72:.1f}" y="{cy - 20:.1f}" width="144" height="40" rx="20" '
            f'fill="{p["primary_tint"]}" stroke="{p["primary"]}" stroke-width="1.5"/>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy + 4.5:.1f}" text-anchor="middle" fill="{p["selection_fg"]}" '
            f'font-family="IBM Plex Mono, monospace" font-size="12" font-weight="600">{cl}</text>'
        )

    # Residue badges with linked ligand atom type
    for inter, (px, py) in zip(items, placed):
        col = ic.get(inter.kind, p["primary"])
        res_lbl = html.escape(f"{inter.res_type}{inter.res_nr} ({inter.res_chain})")
        anc = anchors.get(inter_key(inter))
        atom_tag = anc.atom_label if (anc is not None and anc.atom_label) else ""

        if inter.kind == "hydrophobic":
            sub_bits = []
            if atom_tag:
                sub_bits.append(atom_tag)
            if show_dist and inter.distance > 0:
                sub_bits.append(f"{inter.distance:.1f} Å")
            sub_txt = html.escape(" · ".join(sub_bits) or "Hydrophobic")
            parts.append(
                f'<rect x="{px - hy_hw:.1f}" y="{py - hy_hh:.1f}" width="{hy_hw * 2:.1f}" height="{hy_hh * 2:.1f}" rx="{hy_hh:.1f}" '
                f'fill="{p["surface_bg"]}" stroke="{col}" stroke-width="1.05" stroke-opacity="0.72"/>'
            )
            parts.append(
                f'<rect x="{px - hy_hw:.1f}" y="{py - hy_hh:.1f}" width="{hy_hw * 2:.1f}" height="{hy_hh * 2:.1f}" rx="{hy_hh:.1f}" '
                f'fill="{col}" fill-opacity="{"0.13" if is_dark else "0.07"}"/>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py - 1.5:.1f}" text-anchor="middle" fill="{p["text"]}" '
                f'font-family="IBM Plex Mono, monospace" font-size="10.4" font-weight="600">{res_lbl}</text>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{py + 10.2:.1f}" text-anchor="middle" fill="{col}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="8.9" font-weight="500">{sub_txt}</text>'
            )
        else:
            kind_txt = KIND_LABELS.get(inter.kind, inter.kind)
            sub_txt = html.escape(f"{kind_txt} · {atom_tag}" if atom_tag else kind_txt)
            parts.append(
                f'<rect x="{px - pill_w * 0.5:.1f}" y="{py - pill_h * 0.5:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h * 0.5:.1f}" '
                f'fill="{p["surface_bg"]}" stroke="{col}" stroke-width="1.5"/>'
            )
            parts.append(
                f'<rect x="{px - pill_w * 0.5:.1f}" y="{py - pill_h * 0.5:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h * 0.5:.1f}" '
                f'fill="{col}" fill-opacity="{"0.16" if is_dark else "0.09"}"/>'
            )
            parts.append(f'<circle cx="{px - pill_w * 0.5 + 14:.1f}" cy="{py:.1f}" r="3.8" fill="{col}"/>')
            parts.append(
                f'<text x="{px + 5:.1f}" y="{py - 2:.1f}" text-anchor="middle" fill="{p["text"]}" '
                f'font-family="IBM Plex Mono, monospace" font-size="11.2" font-weight="600">{res_lbl}</text>'
            )
            parts.append(
                f'<text x="{px + 5:.1f}" y="{py + 12:.1f}" text-anchor="middle" fill="{col}" '
                f'font-family="IBM Plex Sans, sans-serif" font-size="9.5" font-weight="600">{sub_txt}</text>'
            )

    # Bottom vector-swatch legend bar
    fy = h - ftr_h
    parts.append(f'<rect x="0" y="{fy:.1f}" width="{w:.1f}" height="{ftr_h:.1f}" fill="{p["header_bg"]}" fill-opacity="0.65"/>')
    parts.append(f'<path d="M 0 {fy:.1f} L {w:.1f} {fy:.1f}" stroke="{p["border"]}" stroke-width="1"/>')
    active_kinds = [k for k in _KIND_ORDER if counts.get(k, 0) > 0] or ["hbond", "hydrophobic", "halogen", "pi_stack"]
    entries: list[tuple[str, str]] = [
        (
            k,
            "H-Bond (D → A)"
            if k == "hbond"
            else ("Hydrophobic Pocket" if k == "hydrophobic" else KIND_LABELS.get(k, k)),
        )
        for k in active_kinds
    ]
    entries.append(("atom_halo", "Linked Ligand Atom"))
    widths = [max(96.0, 38.0 + len(lbl) * 6.0) for _k, lbl in entries]
    gap_l = 18.0
    total_w = sum(widths) + gap_l * max(0, len(entries) - 1)
    lx = (w - total_w) * 0.5
    ly = fy + ftr_h * 0.5
    for (k, lbl), ew in zip(entries, widths):
        if k == "atom_halo":
            col = p["primary"]
            parts.append(
                f'<circle cx="{lx + 11:.1f}" cy="{ly:.1f}" r="6.5" fill="{col}" fill-opacity="0.18" '
                f'stroke="{col}" stroke-width="1.2"/>'
            )
        elif k == "hydrophobic":
            col = ic.get(k, p["primary"])
            parts.append(
                f'<path d="M {lx + 1:.1f} {ly + 3.5:.1f} Q {lx + 11.5:.1f} {ly - 6.5:.1f} {lx + 22:.1f} {ly + 3.5:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="7.5" stroke-opacity="{"0.24" if is_dark else "0.16"}" stroke-linecap="round"/>'
            )
            parts.append(
                f'<path d="M {lx + 1:.1f} {ly + 3.5:.1f} Q {lx + 11.5:.1f} {ly - 6.5:.1f} {lx + 22:.1f} {ly + 3.5:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="2.0" stroke-linecap="round"/>'
            )
            parts.append(f'<circle cx="{lx + 11.5:.1f}" cy="{ly - 1.5:.1f}" r="2.4" fill="{col}"/>')
        elif k == "hbond":
            col = ic.get(k, p["primary"])
            parts.append(
                f'<path d="M {lx + 1:.1f} {ly:.1f} L {lx + 21:.1f} {ly:.1f}" '
                f'stroke="{col}" stroke-width="1.9" stroke-dasharray="4 3" stroke-linecap="round"/>'
            )
            parts.append(_arrow_head_svg(lx + 1, ly, lx + 24, ly, col, size=5.5))
        else:
            col = ic.get(k, p["primary"])
            dash = "4 3" if k == "water_bridge" else "6 2.5 1.8 2.5"
            parts.append(
                f'<path d="M {lx + 1:.1f} {ly:.1f} L {lx + 22:.1f} {ly:.1f}" '
                f'stroke="{col}" stroke-width="1.9" stroke-dasharray="{dash}" stroke-linecap="round"/>'
            )
            parts.append(f'<circle cx="{lx + 22:.1f}" cy="{ly:.1f}" r="2.4" fill="{col}"/>')
        parts.append(
            f'<text x="{lx + 30:.1f}" y="{ly + 3.5:.1f}" fill="{p["muted"]}" '
            f'font-family="IBM Plex Sans, sans-serif" font-size="10" font-weight="600">{html.escape(lbl)}</text>'
        )
        lx += ew + gap_l

    parts.append("</svg>")
    return "\n".join(parts)
