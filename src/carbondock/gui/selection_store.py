"""Shared cross-panel selection bus for CarbonDock PySide6 views."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class SelectionStore(QObject):
    """Coordinates active ligand, pose, residue, chain, pocket, and step selection.

    All setters are idempotent so connected inspectors, tables, and 2D/3D viewers
    stay synchronized without redundant repaints or signal loops.
    """

    ligand_changed = Signal(str)
    pose_changed = Signal(str, int)
    residue_changed = Signal(str, int, str)
    chain_changed = Signal(str)
    pocket_changed = Signal(int)
    step_changed = Signal(int)
    cleared = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ligand_id: str = ""
        self._pose_id: int = -1
        self._residue: tuple[str, int, str] = ("", -1, "")
        self._chain: str = ""
        self._pocket_id: int = -1
        self._step_index: int = -1

    @property
    def ligand_id(self) -> str:
        return self._ligand_id

    @property
    def pose_id(self) -> int:
        return self._pose_id

    @property
    def residue(self) -> tuple[str, int, str]:
        return self._residue

    @property
    def chain(self) -> str:
        return self._chain

    @property
    def pocket_id(self) -> int:
        return self._pocket_id

    @property
    def step_index(self) -> int:
        return self._step_index

    def set_ligand(self, ligand_id: str) -> None:
        clean = str(ligand_id or "")
        if clean == self._ligand_id:
            return
        self._ligand_id = clean
        self.ligand_changed.emit(clean)

    def set_pose(self, ligand_id: str, pose_id: int) -> None:
        clean_lig = str(ligand_id or "")
        clean_pose = int(pose_id)
        lig_changed = clean_lig != self._ligand_id
        pose_changed = lig_changed or (clean_pose != self._pose_id)
        if not pose_changed:
            return
        self._ligand_id = clean_lig
        self._pose_id = clean_pose
        if lig_changed:
            self.ligand_changed.emit(clean_lig)
        self.pose_changed.emit(clean_lig, clean_pose)

    def set_residue(self, chain: str, resi: int, resn: str = "") -> None:
        nxt = (str(chain or ""), int(resi), str(resn or ""))
        if nxt == self._residue:
            return
        self._residue = nxt
        self.residue_changed.emit(nxt[0], nxt[1], nxt[2])

    def set_chain(self, chain: str) -> None:
        clean = str(chain or "")
        if clean == self._chain:
            return
        self._chain = clean
        self.chain_changed.emit(clean)

    def set_pocket(self, pocket_id: int) -> None:
        clean = int(pocket_id)
        if clean == self._pocket_id:
            return
        self._pocket_id = clean
        self.pocket_changed.emit(clean)

    def set_step(self, step_index: int) -> None:
        clean = int(step_index)
        if clean == self._step_index:
            return
        self._step_index = clean
        self.step_changed.emit(clean)

    def clear(self) -> None:
        changed = any(
            (
                self._ligand_id != "",
                self._pose_id != -1,
                self._residue != ("", -1, ""),
                self._chain != "",
                self._pocket_id != -1,
                self._step_index != -1,
            )
        )
        self._ligand_id = ""
        self._pose_id = -1
        self._residue = ("", -1, "")
        self._chain = ""
        self._pocket_id = -1
        self._step_index = -1
        if changed:
            self.cleared.emit()
