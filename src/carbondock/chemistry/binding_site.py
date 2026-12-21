"""Search space (docking box) calculation for single ligands and ligand series."""

from __future__ import annotations

import math

from carbondock.chemistry.pockets import PocketInfo, detect_and_rank_pockets
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import BoxMode, DockingBox, LigandItem, LigandStatus
from carbondock.core.paths import ToolRegistry


def optimal_box_dimension(radius_of_gyration: float, aspect_ratio: float = 0.21) -> int:
    """Calculate optimal cubic box edge length (Angstroms) from heavy-atom Rg."""
    if radius_of_gyration <= 0:
        return 20
    return max(10, int(math.ceil(radius_of_gyration / aspect_ratio)))


def resolve_box_center(
    receptor_info: StructureInfo,
    box: DockingBox,
    pocket: PocketInfo | None = None,
) -> tuple[float, float, float]:
    """Resolve docking box center coordinates based on BoxMode."""
    if box.mode == BoxMode.CUSTOM:
        if box.center is None:
            raise ValueError("Custom box mode requires box.center coordinates")
        return box.center

    if box.mode in {BoxMode.RESIDUES, BoxMode.HETERO}:
        if not box.selection:
            raise ValueError(f"Box mode '{box.mode.value}' requires a residue/hetero selection")
        return receptor_info.selection_center(box.selection)

    # BoxMode.AUTOMATIC: explicit center -> detected pocket -> protein bounding box center
    if box.center is not None:
        return box.center
    if pocket is not None:
        return pocket.center
    _size, center = receptor_info.protein_bounding_box()
    return center


def compute_box_for_ligand(
    receptor_info: StructureInfo,
    box: DockingBox,
    ligand_rg: float | None = None,
    aspect_ratio: float = 0.21,
    pocket: PocketInfo | None = None,
) -> DockingBox:
    """Resolve a concrete DockingBox (center + size) for a single ligand."""
    center = resolve_box_center(receptor_info, box, pocket=pocket)
    if box.size is not None:
        size = box.size
    elif box.mode == BoxMode.AUTOMATIC and pocket is not None and box.center is None:
        base_size = pocket.recommended_box_size or (20.0, 20.0, 20.0)
        if ligand_rg is not None and ligand_rg > 0:
            edge = float(optimal_box_dimension(ligand_rg, aspect_ratio=aspect_ratio))
            size = (
                round(max(base_size[0], edge), 2),
                round(max(base_size[1], edge), 2),
                round(max(base_size[2], edge), 2),
            )
        else:
            size = base_size
    elif box.mode == BoxMode.AUTOMATIC and ligand_rg is None:
        bbox_size, _ = receptor_info.protein_bounding_box()
        size = (float(bbox_size[0]), float(bbox_size[1]), float(bbox_size[2]))
    else:
        edge = float(optimal_box_dimension(ligand_rg or 0.0, aspect_ratio=aspect_ratio))
        size = (edge, edge, edge)

    return DockingBox(
        mode=box.mode,
        center=center,
        size=size,
        spacing=box.spacing,
        selection=box.selection,
    )


def compute_series_box(
    receptor_info: StructureInfo,
    base_box: DockingBox,
    ligands: list[LigandItem],
    strategy: str = "largest_ligand",
    aspect_ratio: float = 0.21,
    pocket: PocketInfo | None = None,
    auto_detect_pocket: bool = False,
    tools: ToolRegistry | None = None,
) -> dict[str, DockingBox]:
    """Compute docking boxes for every active ligand in a series.

    Strategies:
      - 'largest_ligand': uniform cubic box sized to the maximum Rg across the series.
      - 'fixed': uses base_box.size verbatim (recommended when sharing AD4 grid maps).
      - 'per_ligand': adaptive cubic box per ligand from each ligand's Rg.
    """
    active = [lig for lig in ligands if lig.status not in {LigandStatus.FAILED, LigandStatus.SKIPPED}]
    if not active:
        return {}

    valid_strategies = {"largest_ligand", "fixed", "per_ligand"}
    if strategy not in valid_strategies:
        raise ValueError(f"Unknown series box strategy {strategy!r}; expected one of {valid_strategies}")

    if base_box.mode == BoxMode.AUTOMATIC and base_box.center is None and pocket is None and auto_detect_pocket:
        detected = detect_and_rank_pockets(receptor_info.path, ligands=active, tools=tools)
        if detected:
            pocket = detected[0]

    if strategy == "fixed":
        if base_box.size is None:
            raise ValueError("Fixed box strategy requires base_box.size to be set")
        resolved = compute_box_for_ligand(receptor_info, base_box, aspect_ratio=aspect_ratio, pocket=pocket)
        return {lig.id: resolved for lig in active}

    if strategy == "largest_ligand":
        max_rg = max((lig.descriptors.radius_of_gyration for lig in active), default=0.0)
        resolved = compute_box_for_ligand(
            receptor_info,
            base_box,
            ligand_rg=max_rg if max_rg > 0 else None,
            aspect_ratio=aspect_ratio,
            pocket=pocket,
        )
        return {lig.id: resolved for lig in active}

    # per_ligand
    boxes: dict[str, DockingBox] = {}
    for lig in active:
        rg = lig.descriptors.radius_of_gyration
        boxes[lig.id] = compute_box_for_ligand(
            receptor_info,
            base_box,
            ligand_rg=rg if rg > 0 else None,
            aspect_ratio=aspect_ratio,
            pocket=pocket,
        )
    return boxes
