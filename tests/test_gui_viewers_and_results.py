"""GUI tests for 2D/3D viewers, RightMolecularInspector, ImageViewerDialog, ResultsTab, ADMETPanel, and SARPanel."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import pytest

from carbondock.analysis.admet_service import summarize_admet_profile
from carbondock.analysis.medchem_sar import import_experimental_assays
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport, parse_plip_xml
from carbondock.analysis.prolif_service import build_report_from_prolif_records
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs, save_project

REPO_ROOT = Path(__file__).resolve().parents[1]


def _atom_line(rec: str, serial: int, name: str, res: str, ch: str, seq: int, x: float, y: float, z: float, elem: str) -> str:
    return (
        f"{rec:<6}{serial:>5d}  {name:<3} {res:>3} {ch}{seq:>4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2}  \n"
    )


def _sample_erlotinib_project(tmp_path: Path) -> Project:
    rec = tmp_path / "rec.pdb"
    rec.write_text(_atom_line("ATOM", 1, "CA", "LEU", "A", 718, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
    pose_pdb = tmp_path / "pose1.pdb"
    pose_pdb.write_text(_atom_line("HETATM", 1, "C1", "LIG", "Z", 1, 1.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
    proj = Project(
        name="ViewerResultsProj",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA],
        target=Receptor(name="EGFR", source_path=rec),
    )
    create_project_dirs(proj)
    smi = "COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC"
    proj.add_ligand(
        LigandItem(
            id="lig_0001",
            name="Erlotinib",
            source_path=pose_pdb,
            format="pdb",
            smiles=smi,
            standardized_smiles=smi,
            status=LigandStatus.COMPLETED,
            descriptors=LigandDescriptors(mw=393.4, logp=3.2, tpsa=74.7, rot_bonds=10, qed=0.68, fsp3=0.35),
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.9, pdb_path=pose_pdb, bond_order_preserved=True)],
        )
    )
    return proj


def _build_quinazoline_project(tmp_path: Path) -> Project:
    rec = tmp_path / "rec_sar.pdb"
    rec.write_text(_atom_line("ATOM", 1, "CA", "LEU", "A", 718, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
    pose_pdb = tmp_path / "pose_sar.pdb"
    pose_pdb.write_text(_atom_line("HETATM", 1, "C1", "LIG", "Z", 1, 1.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
    proj = Project(
        name="GuiSAR",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA],
        target=Receptor(name="EGFR", source_path=rec),
    )
    create_project_dirs(proj)
    series = [
        ("lig_1", "Core-H", "Nc1ncnc2ccccc12", "IKAAAAAA-BBBBBB-N", 11, 145.2, 1.5, 51.6, -7.2, 0.62, 2.0),
        ("lig_2", "Core-F", "Fc1ccc(Nc2ncnc3ccccc23)cc1", "IKCCCCCC-DDDDDD-N", 18, 239.3, 2.9, 37.8, -9.1, 0.78, 3.0),
        ("lig_3", "Core-Cl", "Clc1ccc(Nc2ncnc3ccccc23)cc1", "IKEEEEEE-FFFFFF-N", 18, 255.7, 3.4, 37.8, -8.8, 0.74, 4.5),
        ("lig_4", "Core-OMe", "COc1ccc(Nc2ncnc3ccccc23)cc1", "IKGGGGGG-HHHHHH-N", 19, 251.3, 2.7, 47.0, -8.2, 0.81, 1.8),
    ]
    for lid, name, smi, ik, ha, mw, logp, tpsa, aff, qed, strain in series:
        proj.add_ligand(
            LigandItem(
                id=lid,
                name=name,
                source_path=pose_pdb,
                format="pdb",
                smiles=smi,
                standardized_smiles=smi,
                inchikey=ik,
                status=LigandStatus.COMPLETED,
                descriptors=LigandDescriptors(heavy_atoms=ha, mw=mw, logp=logp, tpsa=tpsa, qed=qed, fsp3=0.15),
                target_poses=[
                    PoseResult(
                        pose_id=1,
                        affinity_kcal=aff,
                        pdb_path=pose_pdb,
                        bond_order_preserved=True,
                        audit={"conformational_strain": {"strain_kcal": strain}},
                    )
                ],
            )
        )
    save_project(proj)
    return proj


@pytest.mark.gui
def test_qtbot_right_inspector_docks_loading_and_1280x720_invariants(qtbot, tmp_path: Path) -> None:
    """Single consolidated MainWindow test covering objectNames, zero 'offline' labels, RightMolecularInspector
    context switching, dock modes, close/restore, Step 6 pocket 3D+2D, LoadingOverlay/animations, pose chips, and 1280x720 fit."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QPushButton
    from carbondock.gui.main_window import MainWindow
    from carbondock.gui.results.results_panel import _ExportOptionsDialog
    from carbondock.gui.shell.busy_indicator import MolecularSpinnerWidget, are_animations_enabled, set_animations_enabled

    assert _ExportOptionsDialog is not None

    holo = tmp_path / "holo_insp.pdb"
    holo.write_text(
        "".join(
            [
                _atom_line("ATOM", 1, "CA", "LEU", "A", 694, 2.0, 2.0, 0.0, "C"),
                _atom_line("ATOM", 2, "NZ", "LYS", "A", 745, -2.5, 1.5, 0.0, "N"),
                _atom_line("ATOM", 3, "CA", "MET", "A", 769, 0.0, -3.0, 0.0, "C"),
                _atom_line("ATOM", 4, "CA", "ASP", "A", 831, -3.5, 0.0, 0.0, "C"),
                _atom_line("HETATM", 5, "C1", "AQ4", "A", 999, 0.0, 0.0, 0.0, "C"),
                _atom_line("HETATM", 6, "C2", "AQ4", "A", 999, 1.4, 0.0, 0.0, "C"),
                _atom_line("HETATM", 7, "O1", "AQ4", "A", 999, 2.1, 1.2, 0.0, "O"),
                "END\n",
            ]
        ),
        encoding="utf-8",
    )
    proj = Project(
        name="InspectorProj",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA, DockingProgram.GNINA],
        target=Receptor(name="holo_insp", source_path=holo, selected_chains=["A"]),
        target_box=DockingBox(mode=BoxMode.HETERO, selection="A:AQ4:999"),
    )
    create_project_dirs(proj)
    lig = LigandItem(
        id="lig_0001",
        name="Erlotinib",
        source_path=holo,
        format="pdb",
        smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
        status=LigandStatus.COMPLETED,
        descriptors=LigandDescriptors(mw=393.4, logp=3.2, qed=0.68),
        target_poses=[
            PoseResult(pose_id=1, affinity_kcal=-9.5, cnn_score=0.82, pdb_path=holo, bond_order_preserved=True),
            PoseResult(pose_id=2, affinity_kcal=-8.6, cnn_score=0.64, pdb_path=holo, bond_order_preserved=True),
        ],
    )
    lig.engine_poses = {
        DockingProgram.VINA.value: [
            PoseResult(pose_id=1, affinity_kcal=-9.5, engine="AutoDock Vina", pdb_path=holo),
            PoseResult(pose_id=2, affinity_kcal=-8.6, engine="AutoDock Vina", pdb_path=holo),
        ],
        DockingProgram.GNINA.value: [PoseResult(pose_id=1, affinity_kcal=-9.2, cnn_score=0.82, engine="GNINA", pdb_path=holo)],
    }
    proj.add_ligand(lig)

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "advanced"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win.resize(1280, 720)
        win.show()
        win._on_project_created(proj, target_mode="advanced")
        qtbot.wait(20)

        # 1) Zero visible "offline" strings across primary views
        for container in (
            win.start_lobby,
            win.basic_autopilot,
            win.results_tab,
            win.results_tab.viewer_3d,
            win.results_tab.admet_panel,
            win.results_tab.sar_panel,
            win.results_tab.exports_panel,
        ):
            for w in (*container.findChildren(QLabel), *container.findChildren(QPushButton)):
                assert "offline" not in w.text().lower(), f"Found 'offline' in UI label: {w.text()!r}"
                assert "offline" not in w.toolTip().lower(), f"Found 'offline' in tooltip: {w.toolTip()!r}"

        # 2) Key objectName coverage across primary views
        for obj_name in (
            "lobby_mode_basic", "lobby_mode_advanced", "lobby_btn_new_project", "lobby_btn_open_project",
            "header_mode_basic", "header_mode_advanced", "header_btn_lobby",
            "step1_name_edit", "step1_btn_create", "step1_btn_open",
            "step2_vina_exh", "step2_consensus_method", "step2_rmsd_cutoff",
            "step3_target_edit", "step3_btn_fetch_pdb", "step3_btn_repair",
            "step4_btn_add_files", "step4_btn_paste_smiles", "step4_table_ligands",
            "step5_btn_prepare", "step5_table_qc",
            "step6_strategy_combo", "step6_backend_combo", "step6_btn_detect", "step6_table_pockets",
            "step7_btn_start", "step7_btn_cancel", "step7_table_matrix", "step7_chk_use_cache",
            "results_inner_tabs", "results_table_ranking", "results_table_poses", "results_table_plip",
            "results_btn_export", "results_btn_repro_bundle",
            "viewer3d_btn_cartoon", "viewer3d_btn_plip", "viewer3d_btn_pymol",
            "sar_x_combo", "sar_y_combo", "sar_btn_export_svg", "sar_ifp_table",
            "exports_btn_run_selected", "exports_btn_copy_bibtex",
            "log_text_edit",
        ):
            assert win.findChild(object, obj_name) is not None, f"Missing objectName: {obj_name}"

        # 3) StepperRail icons present on all 8 rows & zero horizontal overflow at 1280x720
        assert win.stepper_rail.step_count() == 8
        assert win.advanced_workspace.width() <= win.width()
        assert win.stepper_rail.width() <= win.width()
        for row in win.stepper_rail.rows:
            r_pm = row.icon_lbl.pixmap()
            assert r_pm is not None and not r_pm.isNull()

        # 4) Context switching across Steps 3, 4, 6, 8 + non-zero geometry at 1280x720
        win.go_to_step(2)
        qtbot.wait(15)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.sequence_viewer
        assert win.results_tab.viewer_3d._scene_mode == "receptor"
        assert not win.right_inspector.isHidden() and win.right_inspector.width() > 200

        win.go_to_step(3)
        qtbot.wait(15)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.ligand_2d_preview
        assert win.results_tab.viewer_3d._scene_mode == "ligand"

        # Step 6: co-crystal 3D payload + residue-only 2D pocket SVG (no distances/lines)
        win.go_to_step(5)
        qtbot.wait(25)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.pocket_diagram
        payload = win.results_tab.viewer_3d._pending_payload
        assert payload is not None and payload["mode"] == "pocket"
        assert payload["receptor"] is not None and payload["box"] is not None
        assert payload["ref"] is not None and "AQ4" in payload["ref"]["data"]
        pocket_svg = win.right_inspector.pocket_diagram.export_svg(tmp_path / "pocket.svg").read_text(encoding="utf-8")
        assert "<svg" in pocket_svg and "Å" not in pocket_svg and "<line" not in pocket_svg

        # Residue click updates SelectionStore
        with qtbot.waitSignal(win.selection.residue_changed, timeout=1000) as blocker:
            win.right_inspector.residue_clicked.emit("A", 769, "MET")
        assert blocker.args == ["A", 769, "MET"]

        # Step 8: 2D interactions, 6-Dim Evidence toggle, consensus overlay menu action, pose chips, drawer toggle
        rep = PLIPReport(
            ligand_id="lig_0001",
            ligand_name="Erlotinib",
            receptor_name="holo_insp",
            pose_id=1,
            binding_sites=[
                BindingSiteProfile(
                    bsid="1",
                    ligand_name="AQ4",
                    ligand_type="SMALLMOLECULE",
                    chain="A",
                    position="999",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="MET", res_nr="769", res_chain="A", distance=2.9),
                        InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="694", res_chain="A", distance=3.7),
                    ],
                )
            ],
        )
        win.go_to_step(7)
        qtbot.wait(20)
        win.right_inspector.show_results_context(proj, lig, lig.target_poses[0], rep)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.results_2d_page
        assert win.right_inspector.top_3d_card.height() >= 180
        assert win.right_inspector.bottom_2d_card.height() >= 140
        assert win.results_tab.pymol_overlay_btn.isHidden()
        assert win.results_tab._pymol_overlay_action.isVisible()
        assert len(win.results_tab._pose_chips) == 2
        win.results_tab._pose_chips[1].click()
        qtbot.wait(10)
        sel = win.results_tab._selected_poses()
        assert sel and sel[0].pose_id == 2
        win.results_tab.toggle_details_btn.setChecked(False)
        assert win.results_tab.detail_splitter.isHidden()
        win.results_tab.toggle_details_btn.setChecked(True)
        assert not win.results_tab.detail_splitter.isHidden()

        assert not hasattr(win.right_inspector, "btn_tab_6d_ev")
        assert win.results_tab.detail_tabs.count() == 2
        assert win.results_tab.poses_box.parentWidget() is win.results_tab.detail_splitter
        win.right_inspector.show_results_context(proj, lig, lig.target_poses[0], rep)
        inter_svg = win.right_inspector.interaction_diagram.export_svg(tmp_path / "inter.svg").read_text(encoding="utf-8")
        assert "<svg" in inter_svg and "MET769" in inter_svg

        # 5) Close/restore 3D sub-panel + all 4 dock modes
        win.right_inspector.set_subpanel_visible("3d", False)
        assert win.right_inspector.top_3d_card.isHidden()
        assert not win.right_inspector.restore_bar.isHidden()
        win.right_inspector.btn_restore_3d.click()
        assert not win.right_inspector.top_3d_card.isHidden()
        assert win.right_inspector.restore_bar.isHidden()

        win._set_inspector_dock_mode("bottom", persist=False)
        assert win.right_inspector.vertical_splitter.orientation() == Qt.Orientation.Horizontal
        win._set_inspector_dock_mode("left", persist=False)
        assert win.advanced_splitter.indexOf(win.right_inspector) == 0
        win._set_inspector_dock_mode("float", persist=False)
        assert win._inspector_float_dlg is not None and not win._inspector_float_dlg.isHidden()
        win._set_inspector_dock_mode("right", persist=False)
        assert win._inspector_float_dlg is None
        assert win.advanced_splitter.indexOf(win.right_inspector) == 1

        # 6) LoadingOverlay + MolecularSpinner + global Stop Animation toggle
        set_animations_enabled(True)
        sp = MolecularSpinnerWidget(win)
        sp.set_running(True)
        assert sp._timer.isActive()
        win.loading_overlay.show_loading("Opening project…", "Hydrating workspace…")
        assert win.loading_overlay.isVisible() and win.loading_overlay.spinner.is_animating()
        win.loading_overlay.stop_anim_btn.click()
        assert not are_animations_enabled()
        assert not win.loading_overlay.spinner.is_animating()
        assert not sp._timer.isActive()
        win.loading_overlay.hide_loading()
        assert not win.loading_overlay.isVisible()
        set_animations_enabled(True)

        # Single shared viewer_3d moves between Basic and Advanced
        win.set_ui_mode("basic", persist=False)
        assert win.results_tab.viewer_3d.parent() is win.results_tab.basic_viz_splitter
        win.set_ui_mode("advanced", persist=False)
        assert win.results_tab.viewer_3d.parent() is win.right_inspector.viewer_3d_host
        # Run summary mirrors Screen 1 with zero buttons
        assert win.basic_autopilot.run_summary_card.findChildren(QPushButton) == []
        assert win.basic_autopilot.run_sum_receptor_lbl.text() == win.basic_autopilot.sum_receptor_lbl.text()
        assert win.basic_autopilot.run_sum_ligands_lbl.text() == win.basic_autopilot.sum_ligands_lbl.text()
    finally:
        set_animations_enabled(True)
        win.close()
        win.deleteLater()


@pytest.mark.gui
def test_2d_viewers_aromatic_preview_collision_free_and_pocket_drag(qtbot, tmp_path: Path) -> None:
    """Verify aromatic bond perception from PDB, zero-overlap pill solver, and 2D pocket residue drag/reset."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from carbondock.gui.theme import build_qpalette, build_stylesheet
    from carbondock.gui.viewers.diagram_2d_utils import resolve_pill_collisions
    from carbondock.gui.viewers.molecule_2d_preview import _LigandImageDialog, _load_rdkit_mol, _render_mol_png
    from carbondock.gui.viewers.pocket_diagram_2d import PocketDiagram2DWidget

    lig_pdb = REPO_ROOT / "docs" / "tutorials" / "datasets" / "sar405.pdb"
    if not lig_pdb.is_file():
        pytest.skip("Tutorial dataset sar405.pdb not present")
    lig = LigandItem(id="lig_0001", name="sar405", source_path=lig_pdb, format="pdb")
    mol = _load_rdkit_mol(lig)
    assert mol is not None and any(a.GetIsAromatic() for a in mol.GetAtoms())
    png_light = _render_mol_png(mol, 400, 300, dark=False)
    png_dark = _render_mol_png(mol, 400, 300, dark=True)
    assert png_light and png_light.startswith(b"\x89PNG")
    assert png_dark and png_dark.startswith(b"\x89PNG")
    assert build_qpalette("dark").window().color().name() != "#ffffff"
    assert "QTreeView" in build_stylesheet("dark")

    dlg = _LigandImageDialog(mol, "lig_0001 — sar405", "MW ~430", dark=True)
    qtbot.addWidget(dlg)
    try:
        assert not dlg.img_label.pixmap().isNull()
    finally:
        dlg.close()
        dlg.deleteLater()

    # Zero-overlap pill collision solver
    out = resolve_pill_collisions([(10.0, 10.0)] * 12, [(92.0, 30.0)] * 12, (-280.0, -200.0, 280.0, 200.0), exclusion_rect=(-65.0, -45.0, 65.0, 45.0), margin=6.0, iterations=120)
    assert len(out) == 12
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            assert abs(out[i][0] - out[j][0]) >= 92.0 or abs(out[i][1] - out[j][1]) >= 30.0

    # Pocket 2D drag & reset
    pdb = tmp_path / "pk.pdb"
    pdb.write_text(
        "".join(_atom_line("ATOM", i + 1, "CA", r, "A", i + 10, i * 2.0, 0.0, 0.0, "C") for i, r in enumerate(("ALA", "GLY", "VAL", "LEU", "SER", "ASP"))) + "END\n",
        encoding="utf-8",
    )
    w = PocketDiagram2DWidget()
    w.resize(520, 320)
    w.show()
    qtbot.addWidget(w)
    qtbot.waitExposed(w)
    try:
        w.set_pocket_context(StructureInfo(pdb), box=DockingBox(mode=BoxMode.CUSTOM, center=(5.0, 0.0, 0.0), size=(22.0, 22.0, 22.0)))
        w.canvas.grab()
        assert len(w.canvas._hit_boxes) >= 3
        start_pt = w.canvas._hit_boxes[0][0].center()
        end_pt = QPointF(start_pt.x() + 42.0, start_pt.y() + 24.0)
        for etype, pt, btn, btns in (
            (QEvent.Type.MouseButtonPress, start_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, end_pt, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, end_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
        ):
            w.canvas.event(QMouseEvent(etype, pt, pt, btn, btns, Qt.KeyboardModifier.NoModifier))
        assert len(w.canvas._custom_offsets) == 1
        w.canvas.reset_layout()
        assert len(w.canvas._custom_offsets) == 0
    finally:
        w.close()
        w.deleteLater()


@pytest.mark.gui
def test_qtbot_image_viewer_dialog_2d_svg_and_hydrophobic_contours(qtbot, tmp_path: Path) -> None:
    """Verify ImageViewerDialog zoom/save/copy, SVG 1.2 Tiny RDKit embedding, PLIP ligcoo/atom links, and hydrophobic arcs."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from rdkit import Chem
    from carbondock.gui.results.results_panel import ResultsTab
    from carbondock.gui.viewers.diagram_2d_utils import render_ligand_svg_with_coords
    from carbondock.gui.viewers.image_viewer_dialog import ImageViewerDialog
    from carbondock.gui.viewers.interaction_diagram_2d import InteractionDiagram2DWidget, _capsule_sdf, _place_hydrophobic_arc
    from carbondock.gui.viewers.interaction_diagram_svg import build_hydrophobic_contour_arcs, resolve_interaction_anchors
    from carbondock.gui.viewers.molecule_2d_preview import LigandPreviewWidget
    from carbondock.gui.viewers.pocket_diagram_2d import PocketDiagram2DWidget

    sample_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 260" width="400" height="260"><rect width="400" height="260" fill="#ffffff"/><circle cx="200" cy="130" r="60" fill="#167e73"/></svg>'
    dlg = ImageViewerDialog(title="Test Chart", svg_xml=sample_svg, default_stem="test_chart", theme="light")
    qtbot.addWidget(dlg)
    try:
        assert dlg.objectName() == "image_viewer_dialog" and dlg.is_fit_mode() is True and dlg.has_svg() is True
        dlg.reset_zoom()
        assert not dlg.is_fit_mode() and dlg.zoom_factor() == pytest.approx(1.0)
        dlg.zoom_in()
        assert dlg.zoom_factor() > 1.1
        dlg.zoom_out()
        assert dlg.zoom_factor() == pytest.approx(1.0, abs=0.05)
        dlg.fit_to_window()
        assert dlg.is_fit_mode() is True
        assert dlg.save_svg(tmp_path / "out.svg").is_file()
        assert dlg.save_png(tmp_path / "out.png").stat().st_size > 100
        assert dlg.copy_to_clipboard() is True
    finally:
        dlg.close()
        dlg.deleteLater()

    pm = QPixmap(120, 80)
    pm.fill()
    rdlg = ImageViewerDialog(title="Raster", pixmap=pm, default_stem="raster")
    qtbot.addWidget(rdlg)
    try:
        assert not rdlg.has_svg() and not rdlg.save_svg_btn.isEnabled()
        assert rdlg.save_png(tmp_path / "raster.png").stat().st_size > 0
    finally:
        rdlg.close()
        rdlg.deleteLater()

    for deg in range(0, 360, 15):
        ang = math.radians(deg)
        ux, uy = math.cos(ang), math.sin(ang)
        ax, ay = _place_hydrophobic_arc(0.0, 0.0, ux, uy, hw=64.0, hh=16.0, arc_r=15.0, half_span=0.90, gap=6.0)
        for frac in (-1.0, -0.5, 0.0, 0.5, 1.0):
            sa = ang + frac * 0.90
            assert _capsule_sdf(ax + math.cos(sa) * 15.0, ay + math.sin(sa) * 15.0, 64.0, 16.0) >= 6.0 - 1e-6

    c_items = [
        InteractionRecord(kind="hydrophobic", res_type="VAL", res_nr="1", res_chain="A", distance=3.5),
        InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="2", res_chain="A", distance=3.6),
        InteractionRecord(kind="hbond", res_type="ASP", res_nr="3", res_chain="A", distance=2.8),
        InteractionRecord(kind="hydrophobic", res_type="ALA", res_nr="4", res_chain="A", distance=3.7),
    ]
    arcs = build_hydrophobic_contour_arcs(c_items, [(-100.0, 15.0), (-100.0, -15.0), (0.0, -100.0), (100.0, 0.0)])
    assert len(arcs) == 2 and sorted(len(m) for _a0, _a1, m in arcs) == [1, 2]

    proj = _sample_erlotinib_project(tmp_path)
    aspirin_smi = tmp_path / "aspirin.smi"
    aspirin_smi.write_text("CC(=O)Oc1ccccc1C(=O)O Aspirin\n", encoding="utf-8")
    lig = LigandItem(id="lig_vec", name="Aspirin", source_path=aspirin_smi, format="smi", smiles="CC(=O)Oc1ccccc1C(=O)O")
    rep = PLIPReport(
        ligand_id=lig.id,
        ligand_name=lig.name,
        receptor_name="EGFR",
        pose_id=1,
        binding_sites=[
            BindingSiteProfile(
                bsid="b1",
                ligand_name=lig.name,
                ligand_type="SMALLMOLECULE",
                chain="Z",
                position="1",
                interactions=[
                    InteractionRecord(kind="hbond", res_type="MET", res_nr="793", res_chain="A", distance=2.8, extra={"protisdon": True, "lig_atom_type": "N2"}),
                    InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="844", res_chain="A", distance=3.6, extra={"lig_atom_type": "C"}),
                ],
            )
        ],
    )
    iw = InteractionDiagram2DWidget()
    qtbot.addWidget(iw)
    try:
        assert iw.open_viewer_btn.objectName() == "inter_2d_btn_open"
        iw.set_interactions(lig, rep)
        svg_xml = iw.export_svg(tmp_path / "inter_vec.svg").read_text(encoding="utf-8")
        assert 'viewBox="0 0 920 560"' in svg_xml
        assert '<g transform="translate(' in svg_xml and svg_xml.count("<svg") == 1
        assert "bond-" in svg_xml and "rgba(" not in svg_xml
        assert "MET793 (A)" in svg_xml and "LEU844 (A)" in svg_xml and "2.8 Å" in svg_xml
        assert "Linked Ligand Atom" in svg_xml and "Hydrophobic Pocket" in svg_xml and "H-Bond (D → A)" in svg_xml
        idlg = iw.create_viewer_dialog()
        assert idlg is not None and idlg.has_svg()
        idlg.close()
        idlg.deleteLater()
    finally:
        iw.close()
        iw.deleteLater()

    plip_xml = tmp_path / "plip_coords.xml"
    plip_xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><report><plipversion>3.0.2</plipversion>'
        '<bindingsite id="1"><identifiers><hetid>LIG</hetid><chain>Z</chain><position>1</position></identifiers>'
        "<interactions><hydrogen_bonds><hydrogen_bond><resnr>1046</resnr><restype>ASP</restype><reschain>A</reschain>"
        "<dist_d-a>2.80</dist_d-a><don_angle>169.0</don_angle><sidechain>False</sidechain><protisdon>True</protisdon>"
        "<acceptortype>O2</acceptortype><ligcoo><x>1.25</x><y>2.50</y><z>-0.75</z></ligcoo></hydrogen_bond></hydrogen_bonds>"
        "<halogen_bonds><halogen_bond><resnr>1044</resnr><restype>ILE</restype><reschain>A</reschain>"
        "<dist>3.11</dist><donortype>F</donortype><ligcoo><x>3.0</x><y>0.0</y><z>1.0</z></ligcoo></halogen_bond></halogen_bonds>"
        "</interactions></bindingsite></report>",
        encoding="utf-8",
    )
    p_inters = parse_plip_xml(plip_xml).all_interactions()
    assert p_inters[0].extra["lig_coord"] == (1.25, 2.5, -0.75) and p_inters[0].extra["lig_atom_type"] == "O2"
    assert p_inters[1].extra["lig_atom_type"] == "F"

    sample_mol = Chem.MolFromSmiles("CC(=O)Nc1ccc(F)cc1")
    _frag, c_px, _m2d = render_ligand_svg_with_coords(sample_mol, 360, 215)
    c_norm = {k: (v[0] / 360.0, v[1] / 215.0) for k, v in c_px.items()}
    fb_anchors = resolve_interaction_anchors(
        [
            InteractionRecord(kind="halogen", res_type="ILE", res_nr="1044", res_chain="A", distance=3.1),
            InteractionRecord(kind="hbond", res_type="ASP", res_nr="1046", res_chain="A", distance=2.8),
        ],
        sample_mol,
        c_norm,
    )
    assert fb_anchors["A:ILE1044:halogen"].atom_label == "F"
    assert fb_anchors["A:ASP1046:hbond"].atom_label in {"C=O", "NH", "O", "N"}

    pw = PocketDiagram2DWidget()
    qtbot.addWidget(pw)
    try:
        assert pw.open_viewer_btn.objectName() == "pocket_2d_btn_open"
        pw.set_pocket_context(StructureInfo(proj.target.source_path), box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(14.0, 14.0, 14.0)), fallback_ligand=lig)
        pk_svg = pw.export_svg(tmp_path / "pocket_vec.svg").read_text(encoding="utf-8")
        assert '<g transform="translate(' in pk_svg and pk_svg.count("<svg") == 1 and "Å" not in pk_svg and "<line" not in pk_svg
        pdlg = pw.create_viewer_dialog()
        assert pdlg is not None and pdlg.has_svg()
        pdlg.close()
        pdlg.deleteLater()
    finally:
        pw.close()
        pw.deleteLater()

    prev_w = LigandPreviewWidget()
    qtbot.addWidget(prev_w)
    try:
        assert prev_w.open_btn.objectName() == "mol2d_btn_open"
        prev_w.set_ligand(lig)
        ldlg = prev_w.create_viewer_dialog()
        if ldlg is not None:
            assert ldlg.atom_nums_btn.objectName() == "mol2d_btn_atom_nums"
            assert ldlg.bg_btn.objectName() == "mol2d_btn_bg"
            assert ldlg.copy_smiles_btn.objectName() == "mol2d_btn_copy_smiles"
            assert ldlg.save_svg_btn.isEnabled()
            ldlg.close()
            ldlg.deleteLater()
    finally:
        prev_w.close()
        prev_w.deleteLater()

    rt = ResultsTab()
    qtbot.addWidget(rt)
    try:
        assert rt.ranking_detail_splitter.orientation() == Qt.Orientation.Vertical
        assert not rt.ranking_detail_splitter.childrenCollapsible()
        assert not rt.detail_splitter.childrenCollapsible()
        assert rt.plip_table.minimumHeight() >= 120
    finally:
        rt.close()
        rt.deleteLater()


@pytest.mark.gui
def test_qtbot_results_prolif_ifp_and_tooltips(qtbot, tmp_path: Path) -> None:
    """Verify full-series IFP loading from disk, ProLIF/consensus toggle, preset chips, and honest header tooltips."""
    from carbondock.core.autopilot import AUTOPILOT_PRESETS
    from carbondock.gui.results.results_panel import ResultsTab
    from carbondock.gui.shell.basic_autopilot_screens import _PRESET_CHIPS, _PRESET_TOOLTIPS

    expected_exh = AUTOPILOT_PRESETS["quick_screen"]["exhaustiveness"]
    assert f"Exh {expected_exh}" in _PRESET_CHIPS["quick_screen"]
    for pid in ("quick_screen", "balanced", "protocol_validated"):
        assert pid in _PRESET_TOOLTIPS and len(_PRESET_TOOLTIPS[pid]) > 30

    rec = tmp_path / "rec.pdb"
    rec.write_text(_atom_line("ATOM", 1, "CA", "ALA", "A", 1, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
    proj = Project(name="MultiIFP", location=tmp_path, selected_engines=[DockingProgram.VINA], target=Receptor(name="EGFR", source_path=rec))
    create_project_dirs(proj)
    xml_tpl = (
        '<?xml version="1.0" encoding="UTF-8"?><report><plipversion>2.3.0</plipversion>'
        '<bindingsite id="1"><identifiers><hetid>LIG</hetid><chain>Z</chain><position>1</position>'
        "<composite>False</composite></identifiers><interactions><hydrogen_bonds><hydrogen_bond>"
        "<resnr>{resnr}</resnr><restype>{restype}</restype><reschain>A</reschain>"
        "<dist_h-a>2.10</dist_h-a><dist_d-a>2.95</dist_d-a><don_angle>160.0</don_angle>"
        "<sidechain>False</sidechain><protisdon>True</protisdon>"
        "</hydrogen_bond></hydrogen_bonds></interactions></bindingsite></report>"
    )
    for idx, (lid, name, resnr, restype) in enumerate((("lig_0001", "Cocrystal", "10", "MET"), ("lig_0002", "AnalogA", "12", "ASP"), ("lig_0003", "AnalogB", "14", "GLU")), start=1):
        pose_pdb = tmp_path / f"{lid}.pdb"
        pose_pdb.write_text(_atom_line("HETATM", 1, "C1", "LIG", "Z", 1, 1.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
        xml_path = proj.ligand_results_dir(lid) / "plip" / "pose_01" / "report.xml"
        xml_path.parent.mkdir(parents=True, exist_ok=True)
        xml_path.write_text(xml_tpl.format(resnr=resnr, restype=restype), encoding="utf-8")
        proj.add_ligand(
            LigandItem(
                id=lid,
                name=name,
                source_path=pose_pdb,
                format="pdb",
                smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                standardized_smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                status=LigandStatus.COMPLETED,
                target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.0 + idx * 0.5, pdb_path=pose_pdb, plip_report_path=xml_path)],
            )
        )
    proj.ligands[0].admet_profile = summarize_admet_profile(
        proj.ligands[0].standardized_smiles,
        {"hERG": 0.85, "AMES": 0.09, "DILI": 0.21, "Solubility_AqSolDB": -3.4, "BBB_Martins": 0.22, "CYP3A4_Veith": 0.35},
    )
    save_project(proj)

    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        tab.set_project(proj)
        assert tab.sar_panel.ifp_table.rowCount() == 3
        labels = [tab.sar_panel.ifp_table.item(r, 0).text() for r in range(3)]
        assert any("Cocrystal" in lbl for lbl in labels) and any("AnalogA" in lbl for lbl in labels) and any("AnalogB" in lbl for lbl in labels)
        assert "3/3 Ligand(s)" in tab.sar_panel.ifp_pill.text() and tab.sar_panel.ifp_batch_btn.isHidden()

        assert [tab.inner_tabs.tabText(i) for i in range(tab.inner_tabs.count())] == [
            "Docking && Poses",
            "ADMET && Developability",
            "SAR && MedChem",
            "Exports && Reproducibility",
        ]
        assert tab.interaction_source_combo.objectName() == "results_interaction_source_combo"
        assert tab.prolif_pose_btn.objectName() == "results_btn_prolif_pose"
        assert "Review" in tab.admet_panel.dev_admet_pill.text()

        tips = {tab.ranking_table.horizontalHeaderItem(c).text(): tab.ranking_table.horizontalHeaderItem(c).toolTip() for c in range(tab.ranking_table.columnCount()) if tab.ranking_table.horizontalHeaderItem(c) is not None}
        for key in ("cLE", "cLLE", "cBEI", "cSEI", "Score Ki*", "Pose Audit"):
            assert key in tips and len(tips[key]) > 25, f"Missing tooltip for {key}"

        plip_rep = PLIPReport(
            ligand_id="lig_0001", ligand_name="Cocrystal", receptor_name="EGFR", pose_id=1,
            binding_sites=[BindingSiteProfile(bsid="b1", ligand_name="Cocrystal", ligand_type="SMALLMOLECULE", chain="Z", position="1", interactions=[InteractionRecord(kind="hbond", res_type="MET", res_nr="793", res_chain="A", distance=2.9)])],
        )
        prolif_rep = build_report_from_prolif_records(
            [{"residue": "MET793.A", "interaction": "HBAcceptor", "distance": 2.9}, {"residue": "VAL726.A", "interaction": "Hydrophobic", "distance": 3.8}],
            ligand_id="lig_0001", ligand_name="Cocrystal", receptor_name="EGFR", pose_id=1,
        )
        tab.register_plip_report(plip_rep)
        recon = tab.register_prolif_report(prolif_rep)
        assert recon is not None and recon["agreement_pct"] == pytest.approx(50.0)
        tab.interaction_source_combo.setCurrentIndex(tab.interaction_source_combo.findData("consensus"))
        qtbot.wait(10)
        assert tab.plip_table.rowCount() == 2
        tab.interaction_source_combo.setCurrentIndex(tab.interaction_source_combo.findData("prolif"))
        qtbot.wait(10)
        assert tab.plip_table.rowCount() == 2
        assert proj.ligands[0].target_poses[0].prolif_reconciliation["agreement_pct"] == pytest.approx(50.0)
    finally:
        tab.close()
        tab.deleteLater()


@pytest.mark.gui
def test_qtbot_admet_panel_resizing_editing_charts_and_export(qtbot, tmp_path: Path) -> None:
    """Verify dedicated ADMET panel tables-top layout, BOILED-Egg/Radar cards, ImageViewerDialog wiring, inline notes, thresholds, and export."""
    from PySide6.QtWidgets import QSplitter
    from carbondock.gui.results.results_panel import ResultsTab

    proj = _sample_erlotinib_project(tmp_path)
    proj.ligands[0].admet_profile = summarize_admet_profile(
        proj.ligands[0].standardized_smiles,
        {"hERG": 0.45, "AMES": 0.12, "DILI": 0.18, "Solubility_AqSolDB": -3.1, "BBB_Martins": 0.25, "CYP3A4_Veith": 0.30},
    )
    save_project(proj)

    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        tab.set_project(proj)
        admet = tab.admet_panel
        sar = tab.sar_panel

        assert admet.boiled_egg_card.has_pixmap() and admet.radar_card.has_pixmap()
        assert admet.admet_main_splitter.widget(0) is admet.admet_sub_tabs
        assert admet.admet_main_splitter.widget(1) is admet.charts_splitter
        assert admet.admet_table.minimumHeight() >= 200 and admet.params_table.minimumHeight() >= 200
        assert admet.charts_splitter.minimumHeight() >= 280

        for card in (admet.boiled_egg_card, admet.radar_card, sar.eff_card, sar.corr_card, sar.dist_card, sar.hotspot_card):
            dlg = card.create_viewer_dialog()
            assert dlg is not None and dlg.has_svg() and dlg.save_svg_btn.isEnabled()
            dlg.close()
            dlg.deleteLater()

        for owner, sp_name in ((admet, "admet_main_splitter"), (admet, "charts_splitter"), (sar, "charts_v_splitter"), (sar, "charts_top_splitter"), (sar, "charts_bottom_splitter")):
            sp = getattr(owner, sp_name)
            assert isinstance(sp, QSplitter) and not sp.childrenCollapsible() and sp.handleWidth() >= 6

        assert [sar.sar_section_tabs.tabText(i) for i in range(sar.sar_section_tabs.count())] == ["Charts && Distributions", "Interaction Fingerprint (IFP)", "MedChem Analytics"]
        assert admet.admet_table.columnCount() == 16
        admet.admet_category_combo.setCurrentIndex(admet.admet_category_combo.findData("Toxicity"))
        qtbot.wait(10)
        assert [admet.admet_table.horizontalHeaderItem(c).text() for c in range(admet.admet_table.columnCount())] == ["Ligand", "Domain", "hERG", "AMES", "DILI", "ClinTox", "Flags", "Review Notes"]
        admet.admet_category_combo.setCurrentIndex(0)
        qtbot.wait(10)

        assert admet.params_table.objectName() == "admet_params_table" and admet.params_table.columnCount() == 19
        for tbl in (admet.admet_table, admet.params_table, sar.ifp_table, sar.pareto_table, sar.cliffs_table, sar.rgroup_table, sar.assays_table):
            assert tbl.maximumHeight() > 1000

        assert tab.exports_panel._rows["admet_csv"].checkbox.isEnabled()
        assert tab.exports_panel._rows["admet_csv"].checkbox.isChecked()

        admet.admet_table.item(0, admet.admet_table.columnCount() - 1).setText("Follow up with manual patch-clamp")
        qtbot.wait(10)
        assert proj.ligands[0].admet_profile["user_notes"] == "Follow up with manual patch-clamp"
        assert "OK" in admet.dev_admet_pill.text()
        admet.admet_tox_spin.setValue(0.40)
        qtbot.wait(10)
        assert "Review" in admet.dev_admet_pill.text()

        out_csv = admet.export_admet_to_path(tmp_path / "sar_admet_out.csv")
        with open(out_csv, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        assert rows[0]["user_notes"] == "Follow up with manual patch-clamp"
        assert "hERG high risk" in rows[0]["risk_flags"]

        proj.ligands[0].admet_profile = {}
        tab.exports_panel.set_project(proj, CarbonDockConfig())
        assert not tab.exports_panel._rows["admet_csv"].checkbox.isEnabled()
        assert not tab.exports_panel._rows["admet_csv"].checkbox.isChecked()
    finally:
        tab.close()
        tab.deleteLater()


@pytest.mark.gui
def test_qtbot_sar_panel_assays_editing_and_live_controls(qtbot, tmp_path: Path) -> None:
    """Verify inline experimental assay editing, live SAR parameter updates, and imported assay Evidence Dim 6."""
    from carbondock.gui.results.results_panel import ResultsTab

    proj = _build_quinazoline_project(tmp_path)
    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        tab.set_project(proj)
        sar = tab.sar_panel
        assert sar.import_assays_btn.objectName() == "sar_btn_import_assays"
        assert sar.pareto_table.objectName() == "sar_pareto_table"
        assert sar.cliffs_table.objectName() == "sar_cliffs_table"
        assert sar.rgroup_table.objectName() == "sar_rgroup_table"
        assert sar.assays_table.rowCount() == 4
        assert "Computational" in sar.sar_basis_pill.text()

        # Inline edit IC50 -> live experimental basis, Pareto MPO, and cliffs
        sar.assays_table.item(1, 3).setText("10")
        sar.assays_table.item(2, 3).setText("500")
        qtbot.wait(10)
        assert proj.get_ligand("lig_2").experimental_assay["p_activity"] == pytest.approx(8.0, abs=1e-2)
        assert sar.assays_table.item(1, 5).text() == "8.00"
        assert "Experimental" in sar.sar_basis_pill.text()
        assert sar.pareto_table.rowCount() == 2

        sar.pareto_qed_cb.setChecked(False)
        sar.cliff_tc_spin.setValue(0.45)
        sar.cliff_delta_spin.setValue(0.5)
        qtbot.wait(10)
        assert sar.cliffs_table.rowCount() >= 1

        # CSV import path & Evidence Dim 6 refresh
        csv_path = tmp_path / "gui_assays.csv"
        csv_path.write_text("ligand_id,ic50_nm\nlig_2,10\nlig_3,500\nlig_4,100\n", encoding="utf-8")
        import_experimental_assays(proj, csv_path)
        tab.set_project(proj)
        assert sar.pareto_table.rowCount() == 3 and sar.rgroup_table.rowCount() >= 3
        tab.refresh_ranking(select_ligand_id="lig_2", recompute_rmsd=False)
        qtbot.wait(10)
        assert tab.evidence_panel._cards
    finally:
        tab.close()
        tab.deleteLater()


@pytest.mark.gui
def test_qtbot_settings_admet_page_and_results_backend_sync(qtbot) -> None:
    """Verify Global Settings ADMET page and ResultsTab Step 8 ADMET backend combo stay synced."""
    from carbondock.gui.dialogs.settings_panel import SettingsTab
    from carbondock.gui.results.results_panel import ResultsTab

    cfg = CarbonDockConfig()
    settings = SettingsTab(config=cfg)
    qtbot.addWidget(settings)
    res_tab = ResultsTab(config=cfg)
    qtbot.addWidget(res_tab)
    try:
        labels = [settings.category_list.item(i).text() for i in range(settings.category_list.count())]
        assert "ADMET" in labels
        settings.category_list.setCurrentRow(labels.index("ADMET"))
        assert settings.admet_backend.objectName() == "settings_admet_backend"
        settings.admet_backend.setCurrentIndex(settings.admet_backend.findData("rdkit"))
        settings.admet_use_cache.setChecked(False)
        settings.admet_timeout.setValue(180)
        settings.admet_high_risk.setValue(0.55)
        settings.admet_low_sol.setValue(-4.0)

        updated = settings.current_config()
        assert updated.admet.backend == "rdkit"
        assert updated.admet.use_cache is False
        assert updated.admet.timeout_s == 180
        assert updated.admet.high_risk_cutoff == pytest.approx(0.55)
        assert updated.admet.low_solubility_cutoff == pytest.approx(-4.0)

        res_tab.apply_config(updated)
        assert res_tab.admet_backend_combo.currentData() == "rdkit"
        assert res_tab.admet_panel.admet_tox_spin.value() == pytest.approx(0.55)
        assert res_tab.admet_panel.admet_sol_spin.value() == pytest.approx(-4.0)
    finally:
        settings.close()
        settings.deleteLater()
        res_tab.close()
        res_tab.deleteLater()
