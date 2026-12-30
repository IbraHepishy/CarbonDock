"""Shared collision-avoidance layout, HiDPI RDKit depiction, and PNG export helpers for 2D viewers."""

from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QWidget

try:
    from rdkit import Chem
    from rdkit.Chem import rdDepictor
    from rdkit.Chem.Draw import rdMolDraw2D

    _HAS_RDKIT_DRAW = True
except Exception:  # pragma: no cover
    Chem = None  # type: ignore[assignment]
    rdDepictor = None  # type: ignore[assignment]
    rdMolDraw2D = None  # type: ignore[assignment]
    _HAS_RDKIT_DRAW = False


_DARK_ATOM_PALETTE: dict[int, tuple[float, float, float]] = {
    0: (0.945, 0.961, 0.976),
    6: (0.945, 0.961, 0.976),
    7: (0.376, 0.647, 0.980),
    8: (0.984, 0.443, 0.522),
    9: (0.176, 0.831, 0.749),
    15: (0.753, 0.518, 0.988),
    16: (0.980, 0.800, 0.082),
    17: (0.290, 0.871, 0.502),
    35: (0.984, 0.573, 0.235),
    53: (0.910, 0.475, 0.976),
}


def resolve_pill_collisions(
    centers: list[tuple[float, float]],
    sizes: list[tuple[float, float]],
    bounds: tuple[float, float, float, float],
    exclusion_rect: tuple[float, float, float, float] | None = None,
    *,
    margin: float = 8.0,
    iterations: int = 60,
) -> list[tuple[float, float]]:
    """Iteratively resolve AABB overlaps between 2D residue pills and an optional center exclusion box.

    Args:
        centers: Initial ``(cx, cy)`` coordinates per pill.
        sizes: ``(width, height)`` per pill.
        bounds: ``(min_x, min_y, max_x, max_y)`` canvas bounds.
        exclusion_rect: Optional ``(left, top, right, bottom)`` central ligand exclusion zone.
        margin: Minimum clear gap (px) between neighboring pills.
        iterations: Maximum solver passes.
    """
    n = len(centers)
    if n == 0:
        return []

    bx0, by0, bx1, by1 = bounds
    bcx = (bx0 + bx1) * 0.5
    bcy = (by0 + by1) * 0.5
    pos = [[float(cx), float(cy)] for cx, cy in centers]
    half = [(float(w) * 0.5, float(h) * 0.5) for w, h in sizes]

    # Seed nearly identical points around an ellipse outside any exclusion zone so solver converges cleanly.
    if n > 1:
        spread_x = max(120.0, (bx1 - bx0) * 0.34)
        spread_y = max(84.0, (by1 - by0) * 0.34)
        if exclusion_rect is not None:
            ex0, ey0, ex1, ey1 = exclusion_rect
            spread_x = max(spread_x, (ex1 - ex0) * 0.5 + max(hw for hw, _ in half) + margin + 8.0)
            spread_y = max(spread_y, (ey1 - ey0) * 0.5 + max(hh for _, hh in half) + margin + 8.0)
        for i in range(n):
            too_close = any(
                abs(pos[i][0] - pos[j][0]) < 1.0 and abs(pos[i][1] - pos[j][1]) < 1.0
                for j in range(i)
            )
            if too_close:
                ang = -math.pi * 0.5 + (2.0 * math.pi * i) / n
                pos[i][0] = bcx + math.cos(ang) * spread_x
                pos[i][1] = bcy + math.sin(ang) * spread_y

    def _clamp_all() -> None:
        for i in range(n):
            hw, hh = half[i]
            lo_x, hi_x = bx0 + hw, max(bx0 + hw, bx1 - hw)
            lo_y, hi_y = by0 + hh, max(by0 + hh, by1 - hh)
            pos[i][0] = max(lo_x, min(hi_x, pos[i][0]))
            pos[i][1] = max(lo_y, min(hi_y, pos[i][1]))

    for _ in range(max(1, iterations)):
        moved = False
        # 1. Push every pill outside the central ligand exclusion zone
        if exclusion_rect is not None:
            ex0, ey0, ex1, ey1 = exclusion_rect
            ecx = (ex0 + ex1) * 0.5
            ecy = (ey0 + ey1) * 0.5
            ehw = (ex1 - ex0) * 0.5
            ehh = (ey1 - ey0) * 0.5
            for i in range(n):
                dx = pos[i][0] - ecx
                dy = pos[i][1] - ecy
                ov_x = (half[i][0] + ehw + margin) - abs(dx)
                ov_y = (half[i][1] + ehh + margin) - abs(dy)
                if ov_x > 0.0 and ov_y > 0.0:
                    moved = True
                    if ov_x < ov_y:
                        sign = 1.0 if dx >= 0.0 else -1.0
                        pos[i][0] += sign * ov_x
                    else:
                        sign = 1.0 if dy >= 0.0 else -1.0
                        pos[i][1] += sign * ov_y

        # 2. Pairwise pill-pill minimum-penetration separation
        for i in range(n):
            for j in range(i + 1, n):
                dx = pos[j][0] - pos[i][0]
                dy = pos[j][1] - pos[i][1]
                req_x = half[i][0] + half[j][0] + margin
                req_y = half[i][1] + half[j][1] + margin
                ov_x = req_x - abs(dx)
                ov_y = req_y - abs(dy)
                if ov_x > 0.0 and ov_y > 0.0:
                    moved = True
                    if abs(dx) < 1e-3 and abs(dy) < 1e-3:
                        ang = (i + j + 1) * 1.1
                        pos[j][0] += math.cos(ang) * req_x * 0.55
                        pos[j][1] += math.sin(ang) * req_y * 0.55
                    elif ov_x < ov_y:
                        sign = 1.0 if dx >= 0.0 else -1.0
                        shift = ov_x * 0.52
                        pos[i][0] -= sign * shift
                        pos[j][0] += sign * shift
                    else:
                        sign = 1.0 if dy >= 0.0 else -1.0
                        shift = ov_y * 0.52
                        pos[i][1] -= sign * shift
                        pos[j][1] += sign * shift

        # 3. Clamp inside canvas bounds
        _clamp_all()

        if not moved:
            break

    # 4. Final fallback: if crowded center exclusion caused any residual overlap, run clean ring placement
    has_overlap = any(
        abs(pos[j][0] - pos[i][0]) < (half[i][0] + half[j][0])
        and abs(pos[j][1] - pos[i][1]) < (half[i][1] + half[j][1])
        for i in range(n)
        for j in range(i + 1, n)
    )
    if has_overlap:
        rx = max(120.0, (bx1 - bx0) * 0.5 - max(hw for hw, _ in half) - 4.0)
        ry = max(84.0, (by1 - by0) * 0.5 - max(hh for _, hh in half) - 4.0)
        for i in range(n):
            ang = -math.pi * 0.5 + (2.0 * math.pi * i) / n
            pos[i][0] = bcx + math.cos(ang) * rx
            pos[i][1] = bcy + math.sin(ang) * ry
        for _ in range(iterations):
            moved = False
            for i in range(n):
                for j in range(i + 1, n):
                    dx = pos[j][0] - pos[i][0]
                    dy = pos[j][1] - pos[i][1]
                    req_x = half[i][0] + half[j][0] + margin
                    req_y = half[i][1] + half[j][1] + margin
                    ov_x = req_x - abs(dx)
                    ov_y = req_y - abs(dy)
                    if ov_x > 0.0 and ov_y > 0.0:
                        moved = True
                        if ov_x < ov_y:
                            s = 1.0 if dx >= 0.0 else -1.0
                            pos[i][0] -= s * ov_x * 0.52
                            pos[j][0] += s * ov_x * 0.52
                        else:
                            s = 1.0 if dy >= 0.0 else -1.0
                            pos[i][1] -= s * ov_y * 0.52
                            pos[j][1] += s * ov_y * 0.52
            _clamp_all()
            if not moved:
                break

    return [(round(p[0], 2), round(p[1], 2)) for p in pos]


def render_hidpi_ligand_pixmap(
    mol: Any,
    target_w: int,
    target_h: int,
    *,
    dark: bool,
    transparent: bool = True,
    dpr: int = 2,
    atom_indices: bool = False,
) -> QPixmap:
    """Render a crisp supersampled HiDPI QPixmap of an RDKit molecule."""
    if not _HAS_RDKIT_DRAW or mol is None or rdMolDraw2D is None or rdDepictor is None or Chem is None:
        return QPixmap()
    try:
        mol_2d = Chem.RemoveHs(Chem.Mol(mol))
        try:
            Chem.SanitizeMol(mol_2d)
        except Exception:  # noqa: BLE001
            pass
        mol_2d.RemoveAllConformers()
        rdDepictor.Compute2DCoords(mol_2d)
        try:
            mol_2d = rdMolDraw2D.PrepareMolForDrawing(mol_2d, kekulize=True)
        except Exception:  # noqa: BLE001
            pass
        px_w = max(80, int(round(target_w * dpr)))
        px_h = max(60, int(round(target_h * dpr)))
        drawer = rdMolDraw2D.MolDraw2DCairo(px_w, px_h)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "kekulize"):
            opts.kekulize = True
        if hasattr(opts, "addStereoAnnotation"):
            opts.addStereoAnnotation = True
        if hasattr(opts, "addAtomIndices"):
            opts.addAtomIndices = bool(atom_indices)
        if hasattr(opts, "minFontSize"):
            opts.minFontSize = 14
        if dark:
            rdMolDraw2D.SetDarkMode(opts)
            if hasattr(opts, "updateAtomPalette"):
                opts.updateAtomPalette(_DARK_ATOM_PALETTE)
            if hasattr(opts, "setSymbolColour"):
                opts.setSymbolColour((0.945, 0.961, 0.976, 1.0))
            if hasattr(opts, "bondLineWidth"):
                opts.bondLineWidth = 2.4
            opts.setBackgroundColour((0.0, 0.0, 0.0, 0.0) if transparent else (0.059, 0.090, 0.165, 1.0))
        else:
            opts.setBackgroundColour((0.0, 0.0, 0.0, 0.0) if transparent else (1.0, 1.0, 1.0, 1.0))
            if hasattr(opts, "bondLineWidth"):
                opts.bondLineWidth = 2.2
        if transparent and hasattr(opts, "clearBackground"):
            opts.clearBackground = False
        drawer.DrawMolecule(mol_2d)
        drawer.FinishDrawing()
        png_bytes = bytes(drawer.GetDrawingText())
        img = QImage.fromData(png_bytes)
        pm = QPixmap.fromImage(img)
        if not pm.isNull():
            pm.setDevicePixelRatio(float(dpr))
        return pm
    except Exception:  # noqa: BLE001
        return QPixmap()


def render_ligand_svg_fragment(
    mol: Any,
    width: int,
    height: int,
    *,
    dark: bool = False,
) -> str:
    """Render a transparent vector RDKit SVG inner fragment (strips XML header, outer <svg>, and bg <rect>)."""
    if not _HAS_RDKIT_DRAW or mol is None or rdMolDraw2D is None or rdDepictor is None or Chem is None:
        return ""
    try:
        mol_2d = Chem.RemoveHs(Chem.Mol(mol))
        try:
            Chem.SanitizeMol(mol_2d)
        except Exception:  # noqa: BLE001
            pass
        mol_2d.RemoveAllConformers()
        rdDepictor.Compute2DCoords(mol_2d)
        try:
            mol_2d = rdMolDraw2D.PrepareMolForDrawing(mol_2d, kekulize=True)
        except Exception:  # noqa: BLE001
            pass
        w = max(80, int(width))
        h = max(60, int(height))
        drawer = rdMolDraw2D.MolDraw2DSVG(w, h)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "kekulize"):
            opts.kekulize = True
        if hasattr(opts, "addStereoAnnotation"):
            opts.addStereoAnnotation = True
        if hasattr(opts, "minFontSize"):
            opts.minFontSize = 12
        if hasattr(opts, "bondLineWidth"):
            opts.bondLineWidth = 2.2
        if dark:
            rdMolDraw2D.SetDarkMode(opts)
            if hasattr(opts, "updateAtomPalette"):
                opts.updateAtomPalette(_DARK_ATOM_PALETTE)
            if hasattr(opts, "setSymbolColour"):
                opts.setSymbolColour((0.945, 0.961, 0.976, 1.0))
        if hasattr(opts, "clearBackground"):
            opts.clearBackground = False
        drawer.DrawMolecule(mol_2d)
        drawer.FinishDrawing()
        raw_svg = drawer.GetDrawingText()
        # Strip XML header, outer <svg>...</svg>, and any full-canvas background rect
        raw_svg = re.sub(r"<\?xml[^>]*\?>", "", raw_svg).strip()
        raw_svg = re.sub(r"^<svg[^>]*>", "", raw_svg, count=1).strip()
        raw_svg = re.sub(r"</svg>\s*$", "", raw_svg, count=1).strip()
        raw_svg = re.sub(r"<rect[^>]*style=['\"][^'\"]*opacity:1\.0[^'\"]*['\"][^>]*/>\s*", "", raw_svg, count=1)
        # Ensure zero <line> tags remain (convert simple RDKit lines to <path> if any appear)
        raw_svg = re.sub(
            r"<line\s+[^>]*x1=['\"]([^'\"]+)['\"]\s+y1=['\"]([^'\"]+)['\"]\s+x2=['\"]([^'\"]+)['\"]\s+y2=['\"]([^'\"]+)['\"]([^>]*)/>",
            r'<path d="M \1 \2 L \3 \4"\5/>',
            raw_svg,
        )
        return raw_svg
    except Exception:  # noqa: BLE001
        return ""


def _prepare_2d_mol(mol: Any) -> Any:
    """Prepare a deterministic heavy-atom 2D depiction keeping heavy-atom indices 0..N-1 aligned."""
    if Chem is None or rdDepictor is None or rdMolDraw2D is None:
        return None
    mol_2d = Chem.RemoveHs(Chem.Mol(mol))
    try:
        Chem.SanitizeMol(mol_2d)
    except Exception:  # noqa: BLE001
        pass
    mol_2d.RemoveAllConformers()
    rdDepictor.Compute2DCoords(mol_2d)
    try:
        mol_2d = rdMolDraw2D.PrepareMolForDrawing(mol_2d, kekulize=True)
    except Exception:  # noqa: BLE001
        pass
    return mol_2d


def _strip_svg_wrapper(raw_svg: str) -> str:
    raw_svg = re.sub(r"<\?xml[^>]*\?>", "", raw_svg).strip()
    raw_svg = re.sub(r"^<svg[^>]*>", "", raw_svg, count=1).strip()
    raw_svg = re.sub(r"</svg>\s*$", "", raw_svg, count=1).strip()
    raw_svg = re.sub(r"<rect[^>]*style=['\"][^'\"]*opacity:1\.0[^'\"]*['\"][^>]*/>\s*", "", raw_svg, count=1)
    raw_svg = re.sub(
        r"<line\s+[^>]*x1=['\"]([^'\"]+)['\"]\s+y1=['\"]([^'\"]+)['\"]\s+x2=['\"]([^'\"]+)['\"]\s+y2=['\"]([^'\"]+)['\"]([^>]*)/>",
        r'<path d="M \1 \2 L \3 \4"\5/>',
        raw_svg,
    )
    return raw_svg


def render_hidpi_ligand_with_coords(
    mol: Any,
    target_w: int,
    target_h: int,
    *,
    dark: bool,
    transparent: bool = True,
    dpr: int = 2,
    atom_indices: bool = False,
) -> tuple[QPixmap, dict[int, tuple[float, float]], Any]:
    """Render a crisp supersampled HiDPI QPixmap plus normalized [0..1] heavy-atom 2D coordinates."""
    if not _HAS_RDKIT_DRAW or mol is None or rdMolDraw2D is None or rdDepictor is None or Chem is None:
        return QPixmap(), {}, None
    try:
        mol_2d = _prepare_2d_mol(mol)
        if mol_2d is None or mol_2d.GetNumAtoms() == 0:
            return QPixmap(), {}, None
        px_w = max(80, int(round(target_w * dpr)))
        px_h = max(60, int(round(target_h * dpr)))
        drawer = rdMolDraw2D.MolDraw2DCairo(px_w, px_h)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "kekulize"):
            opts.kekulize = True
        if hasattr(opts, "addStereoAnnotation"):
            opts.addStereoAnnotation = True
        if hasattr(opts, "addAtomIndices"):
            opts.addAtomIndices = bool(atom_indices)
        if hasattr(opts, "minFontSize"):
            opts.minFontSize = 14
        if dark:
            rdMolDraw2D.SetDarkMode(opts)
            if hasattr(opts, "updateAtomPalette"):
                opts.updateAtomPalette(_DARK_ATOM_PALETTE)
            if hasattr(opts, "setSymbolColour"):
                opts.setSymbolColour((0.945, 0.961, 0.976, 1.0))
            if hasattr(opts, "bondLineWidth"):
                opts.bondLineWidth = 2.4
            opts.setBackgroundColour((0.0, 0.0, 0.0, 0.0) if transparent else (0.059, 0.090, 0.165, 1.0))
        else:
            opts.setBackgroundColour((0.0, 0.0, 0.0, 0.0) if transparent else (1.0, 1.0, 1.0, 1.0))
            if hasattr(opts, "bondLineWidth"):
                opts.bondLineWidth = 2.2
        if transparent and hasattr(opts, "clearBackground"):
            opts.clearBackground = False
        drawer.DrawMolecule(mol_2d)
        drawer.FinishDrawing()
        coords_norm: dict[int, tuple[float, float]] = {}
        for idx in range(mol_2d.GetNumAtoms()):
            pt = drawer.GetDrawCoords(idx)
            coords_norm[idx] = (float(pt.x) / px_w, float(pt.y) / px_h)
        png_bytes = bytes(drawer.GetDrawingText())
        img = QImage.fromData(png_bytes)
        pm = QPixmap.fromImage(img)
        if not pm.isNull():
            pm.setDevicePixelRatio(float(dpr))
        return pm, coords_norm, mol_2d
    except Exception:  # noqa: BLE001
        return QPixmap(), {}, None


def render_ligand_svg_with_coords(
    mol: Any,
    width: int,
    height: int,
    *,
    dark: bool = False,
) -> tuple[str, dict[int, tuple[float, float]], Any]:
    """Render a transparent RDKit SVG inner fragment plus exact pixel heavy-atom 2D coordinates."""
    if not _HAS_RDKIT_DRAW or mol is None or rdMolDraw2D is None or rdDepictor is None or Chem is None:
        return "", {}, None
    try:
        mol_2d = _prepare_2d_mol(mol)
        if mol_2d is None or mol_2d.GetNumAtoms() == 0:
            return "", {}, None
        w = max(80, int(width))
        h = max(60, int(height))
        drawer = rdMolDraw2D.MolDraw2DSVG(w, h)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "kekulize"):
            opts.kekulize = True
        if hasattr(opts, "addStereoAnnotation"):
            opts.addStereoAnnotation = True
        if hasattr(opts, "minFontSize"):
            opts.minFontSize = 12
        if hasattr(opts, "bondLineWidth"):
            opts.bondLineWidth = 2.2
        if dark:
            rdMolDraw2D.SetDarkMode(opts)
            if hasattr(opts, "updateAtomPalette"):
                opts.updateAtomPalette(_DARK_ATOM_PALETTE)
            if hasattr(opts, "setSymbolColour"):
                opts.setSymbolColour((0.945, 0.961, 0.976, 1.0))
        if hasattr(opts, "clearBackground"):
            opts.clearBackground = False
        drawer.DrawMolecule(mol_2d)
        drawer.FinishDrawing()
        coords_px: dict[int, tuple[float, float]] = {}
        for idx in range(mol_2d.GetNumAtoms()):
            pt = drawer.GetDrawCoords(idx)
            coords_px[idx] = (float(pt.x), float(pt.y))
        return _strip_svg_wrapper(drawer.GetDrawingText()), coords_px, mol_2d
    except Exception:  # noqa: BLE001
        return "", {}, None


def export_canvas_png(widget: QWidget, path: Path | str, *, scale: float = 2.0) -> Path:
    """Render any QWidget canvas at high resolution (default 2x) to a PNG file."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    w = max(320, widget.width())
    h = max(220, widget.height())
    pm = QPixmap(int(round(w * scale)), int(round(h * scale)))
    pm.setDevicePixelRatio(float(scale))
    pm.fill()
    widget.render(pm)
    pm.save(str(out), "PNG")
    return out
