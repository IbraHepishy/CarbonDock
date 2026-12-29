"""Controller for the persistent 3D+2D RightMolecularInspector and SelectionStore sync."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QVBoxLayout

from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.models import DockingBox, LigandItem, PoseResult

if TYPE_CHECKING:
    from carbondock.gui.main_window import MainWindow


class InspectorController:
    """Manages RightMolecularInspector dock modes, visibility, and step-aware 3D+2D sync."""

    def __init__(self, mw: MainWindow) -> None:
        self._mw = mw

    def mount_results_tab(self, mode: str) -> None:
        mw = self._mw
        normalized = "advanced" if mode == "advanced" else "basic"
        if normalized == "advanced":
            if mw.results_tab.parent() is not mw._adv_results_host:
                mw.results_tab.setParent(mw._adv_results_host)
            if mw._adv_results_layout.indexOf(mw.results_tab) < 0:
                mw._adv_results_layout.addWidget(mw.results_tab, 1)
            mw.results_tab.show()
            mw.results_tab.set_3d_toggle_available(False)
            mw.right_inspector.mount_3d_viewer(mw.results_tab.viewer_3d)
            mw.results_tab.viewer_3d.show()
        else:
            mw.results_tab.reclaim_3d_viewer()
            mw.basic_autopilot.mount_results_widget(mw.results_tab)
            mw.results_tab.set_3d_toggle_available(True)
            mw.results_tab.set_3d_viewer_visible(mw._basic_3d_visible)
            mw.results_tab.set_2d_viewer_visible(mw._basic_2d_visible)

    def on_inspector_float_closed(self) -> None:
        if self._mw._inspector_dock_mode != "float":
            return
        self.set_dock_mode("right", persist=True)

    def set_dock_mode(self, mode: str, *, persist: bool = True) -> None:
        mw = self._mw
        target = mode if mode in {"right", "left", "bottom", "float"} else "right"
        mw._inspector_dock_mode = target
        if persist:
            mw.config.ui.inspector_dock = target
            mw.config.save()

        # Close/detach floating window when docking back into main workspace
        if target != "float" and mw._inspector_float_dlg is not None:
            dlg = mw._inspector_float_dlg
            mw._inspector_float_dlg = None
            mw.right_inspector.setParent(mw.advanced_splitter)
            dlg.blockSignals(True)
            dlg.close()
            dlg.deleteLater()

        was_visible = (
            mw.right_inspector.isVisible()
            or (mw._inspector_user_override is True)
            or (
                mw._inspector_user_override is None
                and mw._ui_mode == "advanced"
                and mw.step_stack.currentIndex() in {2, 3, 4, 5, 7}
            )
        )

        if target == "float":
            if mw._inspector_float_dlg is None:
                dlg = QDialog(mw)
                dlg.setObjectName("inspector_float_dialog")
                dlg.setWindowTitle("CarbonDock — Molecular Inspector (3D + 2D)")
                dlg.resize(560, 760)
                d_lay = QVBoxLayout(dlg)
                d_lay.setContentsMargins(0, 0, 0, 0)
                d_lay.setSpacing(0)
                mw.right_inspector.setParent(dlg)
                d_lay.addWidget(mw.right_inspector, 1)
                dlg.finished.connect(lambda _r=0: self.on_inspector_float_closed())
                mw._inspector_float_dlg = dlg
            mw.right_inspector.set_dock_orientation("float")
            mw.right_inspector.setVisible(True)
            if was_visible or mw._ui_mode == "advanced":
                mw._inspector_float_dlg.show()
                mw._inspector_float_dlg.raise_()
        elif target == "bottom":
            mw.advanced_v_splitter.addWidget(mw.right_inspector)
            mw.advanced_v_splitter.setStretchFactor(0, 3)
            mw.advanced_v_splitter.setStretchFactor(1, 2)
            mw.right_inspector.set_dock_orientation("bottom")
            mw.right_inspector.setVisible(was_visible)
            if was_visible:
                total_h = max(600, mw.advanced_v_splitter.height())
                mw.advanced_v_splitter.setSizes([int(total_h * 0.58), max(240, int(total_h * 0.42))])
        else:
            if target == "left":
                mw.advanced_splitter.insertWidget(0, mw.right_inspector)
                mw.advanced_splitter.setStretchFactor(0, 2)
                mw.advanced_splitter.setStretchFactor(1, 3)
                total_w = max(900, mw.advanced_splitter.width())
                mw.advanced_splitter.setSizes([max(340, int(total_w * 0.36)), max(480, int(total_w * 0.64))])
            else:
                mw.advanced_splitter.addWidget(mw.right_inspector)
                mw.advanced_splitter.setStretchFactor(0, 3)
                mw.advanced_splitter.setStretchFactor(1, 2)
                total_w = max(900, mw.advanced_splitter.width())
                mw.advanced_splitter.setSizes([max(480, int(total_w * 0.64)), max(340, int(total_w * 0.36))])
            mw.right_inspector.set_dock_orientation(target)
            mw.right_inspector.setVisible(was_visible)

        if was_visible:
            self.refresh_for_step(mw.step_stack.currentIndex())

    def on_inspector_toggled(self, visible: bool) -> None:
        mw = self._mw
        show = bool(visible)
        mw._inspector_user_override = show
        if mw._inspector_dock_mode == "float" and mw._inspector_float_dlg is not None:
            mw._inspector_float_dlg.setVisible(show)
        mw.right_inspector.setVisible(show)
        mw.stepper_rail.inspector_toggle_btn.blockSignals(True)
        mw.stepper_rail.inspector_toggle_btn.setChecked(show)
        mw.stepper_rail.inspector_toggle_btn.blockSignals(False)
        mw.step4_ligands.set_inline_preview_visible(not show)
        mw.stepper_rail.apply_theme(mw.config.ui.theme)
        if show:
            if mw._inspector_dock_mode == "float" and mw._inspector_float_dlg is None:
                self.set_dock_mode("float", persist=False)
            self.refresh_for_step(mw.step_stack.currentIndex())

    def refresh_for_step(self, step_index: int) -> None:
        mw = self._mw
        if step_index == 2:
            chains = (
                mw.step3_receptor._selected_chain_codes()
                if hasattr(mw.step3_receptor, "_selected_chain_codes")
                else None
            )
            mw.right_inspector.show_receptor_context(mw.project, selected_chains=chains)
        elif step_index in (3, 4):
            lig = (
                mw.project.get_ligand(mw.selection.ligand_id)
                if (mw.project and mw.selection.ligand_id)
                else None
            )
            if lig is None and mw.project and mw.project.ligands:
                lig = mw.project.ligands[0]
            mw.right_inspector.show_ligand_context(lig)
        elif step_index == 5:
            box = mw.step6_pocket._to_box() if hasattr(mw.step6_pocket, "_to_box") else None
            pocket = mw.step6_pocket._selected_pocket() if hasattr(mw.step6_pocket, "_selected_pocket") else None
            mw.right_inspector.show_pocket_context(
                mw.project,
                box=box,
                pocket=pocket,
                cocrystal_names=mw._cocrystal_names,
            )
        elif step_index == 7:
            lig = mw.results_tab._current_ligand
            poses = mw.results_tab._selected_poses() if hasattr(mw.results_tab, "_selected_poses") else []
            pose = poses[0] if poses else (lig.best_target_pose if lig else None)
            rep = mw.results_tab._current_report
            mw.right_inspector.show_results_context(mw.project, lig, pose, rep)
            mw.results_tab.viewer_3d.set_scene_mode("results")
        else:
            mw.right_inspector.set_step_mode(step_index)

    def on_selection_ligand_changed(self, ligand_id: str) -> None:
        mw = self._mw
        if mw._ui_mode != "advanced" or mw.project is None:
            return
        if mw.step_stack.currentIndex() in (3, 4):
            lig = mw.project.get_ligand(ligand_id)
            if lig is not None:
                mw.right_inspector.show_ligand_context(lig)

    def on_pocket_preview_changed(self, box: object, pocket: object) -> None:
        mw = self._mw
        if mw._ui_mode != "advanced" or mw.step_stack.currentIndex() != 5:
            return
        mw.right_inspector.show_pocket_context(
            mw.project,
            box=box if isinstance(box, DockingBox) else None,
            pocket=pocket,  # type: ignore[arg-type]
            cocrystal_names=mw._cocrystal_names,
        )

    def on_results_pose_context_changed(self, lig: object, pose: object, report: object) -> None:
        mw = self._mw
        if mw._ui_mode != "advanced" or mw.step_stack.currentIndex() != 7:
            return
        mw.right_inspector.show_results_context(
            mw.project,
            lig if isinstance(lig, LigandItem) else None,
            pose if isinstance(pose, PoseResult) else None,
            report if isinstance(report, PLIPReport) else None,
        )

    def on_residue_clicked(self, chain: str, resi: int, resn: str) -> None:
        mw = self._mw
        mw.selection.set_residue(chain, resi, resn)
        if resi >= 0:
            mw.results_tab.viewer_3d.highlight_interaction(
                {
                    "chain": chain,
                    "resi": str(resi),
                    "resn": resn,
                    "label": f"{resn}{resi}",
                }
            )
