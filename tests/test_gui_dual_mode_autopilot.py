"""GUI tests for Start Lobby, Basic Autopilot flow, dual-mode switching, and ResultsTab auto-population."""

from __future__ import annotations

from pathlib import Path
import tempfile
from unittest.mock import patch

from carbondock.core.autopilot import evaluate_autopilot_plan
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    BoxMode,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import create_project_dirs, save_project

_HOLO_PDB_WITH_HETNAM = """\
HETNAM     AQ4 N-(3-ETHYNYLPHENYL)-6,7-BIS(2-METHOXYETHOXY)QUINAZOLIN-4-
HETNAM   2 AQ4 AMINE
HETSYN     AQ4 ERLOTINIB; OSI-774
ATOM      1  CA  ALA A  10       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A  11       4.000   2.000   3.000  1.00 20.00           C
HETATM    3  C1  AQ4 A 999      10.000  11.000  12.000  1.00 20.00           C
HETATM    4  C2  AQ4 A 999      11.000  11.000  12.000  1.00 20.00           C
HETATM    5  N1  AQ4 A 999      12.000  11.000  12.000  1.00 20.00           N
HETATM    6  O1  AQ4 A 999      13.000  11.000  12.000  1.00 20.00           O
HETATM    7  C3  AQ4 A 999      14.000  11.000  12.000  1.00 20.00           C
HETATM    8  C4  AQ4 A 999      15.000  11.000  12.000  1.00 20.00           C
END
"""

_APO_PDB = """\
ATOM      1  CA  ALA A  10       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A  11       4.000   2.000   3.000  1.00 20.00           C
END
"""


def test_qtbot_start_lobby_interactions_search_and_tutorial(qtbot, tmp_path: Path) -> None:
    """Verify StartLobbyWidget mode toggle, descriptions, project input, recent search, backdrop, and dismissible tutorial."""
    from PySide6.QtCore import Qt
    from carbondock.gui.shell.start_lobby import StartLobbyWidget

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    cfg.ui.default_project_dir = str(tmp_path)
    cfg.ui.recent_projects = [
        str(tmp_path / "egfr_1m17" / "project.carbondock.json"),
        str(tmp_path / "kinase_4uwh" / "project.carbondock.json"),
    ]
    lobby = StartLobbyWidget(cfg)
    qtbot.addWidget(lobby)
    lobby.show()

    assert lobby.backdrop is not None
    assert lobby.recent_table.columnCount() == 4
    assert lobby.findChild(object, "lobby_filter_all") is None
    assert lobby.findChild(object, "lobby_filter_basic") is None
    assert lobby.findChild(object, "lobby_filter_advanced") is None
    assert lobby.open_card.isAncestorOf(lobby.open_recent_btn)
    assert "Basic — Autopilot" in lobby.open_recent_btn.text()
    assert lobby.basic_card.icon_box.property("mode_icon_box") == "active"
    assert lobby.advanced_card.icon_box.property("mode_icon_box") == "inactive"
    assert lobby._default_projects_dir().exists()
    assert "Guided receptor loading" in lobby.basic_card.desc_lbl.text()
    assert "8-stage pipeline control" in lobby.advanced_card.desc_lbl.text()

    with qtbot.waitSignal(lobby.mode_preference_changed, timeout=1000) as blocker:
        qtbot.mouseClick(lobby.advanced_card, Qt.MouseButton.LeftButton)
    assert blocker.args == ["advanced"]

    lobby.project_name_edit.clear()
    qtbot.keyClicks(lobby.project_name_edit, "egfr_qtbot")
    assert lobby.project_name_edit.text() == "egfr_qtbot"

    assert lobby.recent_table.rowCount() == 2
    qtbot.keyClicks(lobby.recent_search_edit, "4uwh")
    assert lobby.recent_table.rowCount() == 1
    assert "4uwh" in lobby.recent_table.item(0, 0).text()

    with qtbot.waitSignal(lobby.guided_example_requested, timeout=1000):
        qtbot.mouseClick(lobby.guided_example_btn, Qt.MouseButton.LeftButton)

    assert not lobby.tutorial_footer.isHidden()
    qtbot.mouseClick(lobby.dismiss_tutorial_btn, Qt.MouseButton.LeftButton)
    assert lobby.tutorial_footer.isHidden()


def test_qtbot_lobby_async_open_shows_loading_and_emits_project(qtbot, tmp_path: Path) -> None:
    """Verify non-blocking loading banner and async FunctionWorker project loading in StartLobbyWidget."""
    from carbondock.gui.shell.start_lobby import StartLobbyWidget

    proj = Project(name="AsyncOpenTest", location=tmp_path)
    create_project_dirs(proj)
    manifest = save_project(proj)

    lobby = StartLobbyWidget(CarbonDockConfig())
    qtbot.addWidget(lobby)
    lobby.show()

    assert lobby.loading_bar_frame.isHidden()
    lobby.set_loading(True, "Opening AsyncOpenTest…")
    assert not lobby.loading_bar_frame.isHidden() and not lobby.create_btn.isEnabled()
    lobby.set_loading(False)
    assert lobby.loading_bar_frame.isHidden() and lobby.create_btn.isEnabled()

    with qtbot.waitSignal(lobby.project_opened, timeout=5000) as blocker:
        lobby._load_and_emit(manifest)
    loaded_proj, loaded_path, mode = blocker.args
    assert loaded_proj.name == "AsyncOpenTest"
    assert Path(loaded_path) == manifest
    assert mode == lobby.selected_mode()
    assert lobby.loading_bar_frame.isHidden()


def test_qtbot_autopilot_pocket_step3_and_modes(qtbot, tmp_path: Path) -> None:
    """Verify Basic Autopilot Step 3 pocket modes: co-crystal (holo), custom, residue, and auto (apo)."""
    from carbondock.gui.shell.basic_autopilot import BasicAutopilotWidget

    cfg = CarbonDockConfig()
    widget = BasicAutopilotWidget(cfg, ToolRegistry())
    qtbot.addWidget(widget)
    try:
        assert widget.pocket_mode_combo.objectName() == "basic_pocket_mode_combo"
        holo = tmp_path / "holo.pdb"
        holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
        proj_holo = Project(name="HoloP", location=tmp_path, target=Receptor(name="holo", source_path=holo))
        create_project_dirs(proj_holo)
        widget.set_project(proj_holo)
        assert widget.pocket_mode_combo.currentData() == "hetero" and not widget.pocket_hetero_panel.isHidden()

        widget.pocket_mode_combo.setCurrentIndex(widget.pocket_mode_combo.findData("custom"))
        widget.basic_cx_spin.setValue(12.5)
        widget.basic_cy_spin.setValue(-4.0)
        widget.basic_cz_spin.setValue(8.0)
        pmode, box, _b, _r = widget.pocket_selection_config()
        assert pmode == "custom" and box is not None and box.center == (12.5, -4.0, 8.0)
        proj_holo.target_box = box
        assert evaluate_autopilot_plan(proj_holo, ToolRegistry(), preset="balanced", config=cfg).box_mode == BoxMode.CUSTOM.value

        widget.pocket_mode_combo.setCurrentIndex(widget.pocket_mode_combo.findData("residue"))
        widget.basic_residue_edit.setText("A:ALA:10")
        rmode, rbox, _rb, _rr = widget.pocket_selection_config()
        assert rmode == "residue" and rbox is not None and rbox.selection == "A:ALA:10"
        proj_holo.target_box = rbox
        assert evaluate_autopilot_plan(proj_holo, ToolRegistry(), preset="balanced", config=cfg).box_mode == BoxMode.RESIDUES.value

        apo = tmp_path / "apo.pdb"
        apo.write_text(_APO_PDB, encoding="utf-8")
        proj_apo = Project(name="ApoP", location=tmp_path, target=Receptor(name="apo", source_path=apo))
        create_project_dirs(proj_apo)
        widget.set_project(proj_apo)
        assert widget.pocket_mode_combo.currentData() == "auto" and not widget.pocket_auto_panel.isHidden()
        assert "No co-crystal" in widget.pocket_summary_lbl.text()
    finally:
        widget.close()
        widget.deleteLater()


def test_results_tab_populates_poses_and_plip_automatically(qtbot, tmp_path: Path) -> None:
    """Ensure PLIPService mirrors report paths across target/engine poses and ResultsTab auto-populates."""
    from carbondock.analysis.plip_models import parse_plip_xml
    from carbondock.analysis.plip_service import PLIPService
    from carbondock.core.runner import TaskResult
    from carbondock.gui.results.results_panel import ResultsTab

    rec = tmp_path / "rec.pdb"
    rec.write_text(_APO_PDB, encoding="utf-8")
    pose_pdb = tmp_path / "pose_01.pdb"
    pose_pdb.write_text("HETATM    1  C1  LIG Z   1       1.000   2.000   3.000  1.00 20.00           C\nEND\n", encoding="utf-8")
    xml_path = tmp_path / "report.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><report><bindingsite id="1" has_interactions="True"><interactions>'
        '<hydrogen_bonds><hydrogen_bond id="1"><resnr>10</resnr><restype>ALA</restype><reschain>A</reschain>'
        "<dist_h-a>2.10</dist_h-a><dist_d-a>2.95</dist_d-a><don_angle>165.0</don_angle>"
        "<protisdon>True</protisdon><sidechain>False</sidechain></hydrogen_bond></hydrogen_bonds>"
        "</interactions></bindingsite></report>",
        encoding="utf-8",
    )
    pose1 = PoseResult(pose_id=1, affinity_kcal=-8.2, pdb_path=pose_pdb, engine="AutoDock Vina")
    pose1_eng = PoseResult(pose_id=1, affinity_kcal=-8.2, pdb_path=pose_pdb, engine="AutoDock Vina")
    lig = LigandItem(id="lig_0001", name="TestLig", source_path=pose_pdb, format="pdb", status=LigandStatus.COMPLETED, target_poses=[pose1], engine_poses={"AutoDock Vina": [pose1_eng]})
    proj = Project(name="ResSync", location=tmp_path, target=Receptor(name="rec", source_path=rec), ligands=[lig])
    create_project_dirs(proj)
    rep = parse_plip_xml(xml_path, ligand_id=lig.id, ligand_name=lig.name, receptor_name="rec", pose_id=1)

    with patch("carbondock.analysis.plip_service.BatchExecutor.run_all", return_value=[TaskResult(name="plip", returncode=0, value=rep)]), \
         patch("carbondock.analysis.plip_service.export_series_csv"), \
         patch("carbondock.analysis.plip_service.export_series_xlsx"), \
         patch("carbondock.analysis.plip_service.export_ifp_heatmap_svg"), \
         patch("carbondock.analysis.plip_service.export_citations_txt"):
        PLIPService().analyze_batch(proj, top_k_poses=1)

    assert pose1.plip_report_path == xml_path and pose1_eng.plip_report_path == xml_path

    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        tab.set_3d_toggle_available(True)
        tab.set_3d_viewer_visible(False)
        tab.set_project(proj)
        assert tab.poses_table.rowCount() == 1
        assert tab.poses_table.item(0, 11).text() == "Yes"
        assert tab.plip_table.rowCount() >= 1
    finally:
        tab.close()
        tab.deleteLater()


def test_qtbot_dual_mode_autopilot_flow_and_mode_switching(qtbot, tmp_path: Path) -> None:
    """Consolidated MainWindow test for Lobby->Basic->Advanced flow, co-crystal non-auto-add, CCD status,
    Redock Gate lock/unlock, relative mode switching, header popover, icon-only 3D toolbar, bounded log drawer, and env search."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton
    from carbondock.gui.main_window import MainWindow

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    cfg.ui.recent_projects = [str(tmp_path / "egfr_basic" / "project.carbondock.json")]
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win.resize(1280, 720)
        win.show()
        assert win.workspace_stack.currentWidget() is win.start_lobby
        assert win.start_lobby.selected_mode() == "basic"

        # Header popover, icon-only 3D toolbar, bounded Activity Log drawer, Env search, Settings icons
        assert not win.top_header.tools_btn.isHidden() and win.top_header.tools_menu is not None and len(win.top_header.tools_menu.actions()) >= 1
        v3 = win.results_tab.viewer_3d
        for btn in (v3.cartoon_btn, v3.surface_btn, v3.pocket_btn, v3.box_btn, v3.plip_3d_btn, v3.ref_btn, v3.consensus_btn, v3.reset_btn, v3.browser_btn, v3.png_btn, v3.pymol_btn):
            assert isinstance(btn, QPushButton) and btn.text() == "" and btn.toolTip().strip() != "" and not btn.icon().isNull()

        init_h = win.height()
        win.activity_log.set_expanded(True)
        qtbot.wait(30)
        assert win.height() == init_h
        assert win.activity_log.mapTo(win, win.activity_log.bar.geometry().bottomLeft()).y() <= win.height() + 2
        win.activity_log.set_expanded(False)

        env = win.env_tab
        assert env.findChild(object, "env_search_edit") is not None
        env.env_search_edit.setText("rdkit")
        assert sum(1 for r in range(env.conda_table.rowCount()) if env.conda_table.isRowHidden(r)) >= 1
        env.env_search_edit.clear()
        win.settings_tab.apply_theme("dark")
        assert not win.settings_tab.category_list.item(0).icon().isNull()

        # Basic flow: load holo receptor -> co-crystal NOT auto-added, CCD lookup status works
        holo = tmp_path / "holo.pdb"
        holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
        apo = tmp_path / "apo.pdb"
        apo.write_text(_APO_PDB, encoding="utf-8")
        proj = Project(name="DualUIProj", location=tmp_path)
        create_project_dirs(proj)
        win._on_project_created(proj, target_mode="basic")
        win._on_basic_receptor_file(str(holo))
        assert len(proj.ligands) == 0 and not win.basic_autopilot.redock_ref_cb.isChecked()
        assert "A:AQ4:999 — Erlotinib" in win.basic_autopilot.pocket_summary_lbl.text()
        assert win.basic_autopilot.preset_badge_lbls["protocol_validated"].text() == "Locked"

        win._on_basic_cocrystal_changed("A:AQ4:999")
        assert proj.target_box.selection == "A:AQ4:999" and len(proj.ligands) == 0
        win._on_cocrystal_lookup_state(True, "Fetching co-crystal ligand chemical name(s)...")
        assert not win.basic_autopilot.ccd_status_lbl.isHidden() and not win.step6_pocket.ccd_status_lbl.isHidden()
        win._on_cocrystal_lookup_state(False, "")
        assert win.basic_autopilot.ccd_status_lbl.isHidden() and win.step6_pocket.ccd_status_lbl.isHidden()

        win._on_basic_add_cocrystal_to_ligands("A:AQ4:999")
        assert len(proj.ligands) == 1

        # Presets update summary & Basic Screen 2 toggles 2D/3D cleanly
        qtbot.mouseClick(win.basic_autopilot.preset_btns["quick_screen"], Qt.MouseButton.LeftButton)
        assert win.basic_autopilot.summary_preset_pill.text() == "Quick Screen"
        qtbot.mouseClick(win.basic_autopilot.preset_btns["balanced"], Qt.MouseButton.LeftButton)
        assert win.basic_autopilot.summary_preset_pill.text() == "Balanced"

        win.basic_autopilot.go_to_screen(2)
        assert win.results_tab.preview_widget.isHidden()
        assert not win.results_tab.toggle_2d_btn.isHidden() and not win.results_tab.toggle_3d_btn.isHidden()
        assert win.results_tab.viewer_3d.isHidden()
        win.results_tab.toggle_2d_btn.setChecked(True)
        qtbot.wait(10)
        assert not win.results_tab.interaction_2d.isHidden()
        win.results_tab.toggle_2d_btn.setChecked(False)

        # Mode switch preserves relative step/screen & hides duplicate previews in Advanced
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 7
        assert win.results_tab.toggle_3d_btn.isHidden() and not win.results_tab.viewer_3d.isHidden()
        assert win.results_tab.preview_widget.isHidden()

        # Exports Methods/BibTeX preview
        ep = win.results_tab.exports_panel
        assert "CarbonDock" in ep.methods_preview.toPlainText()
        assert "AutoDock Vina" in ep.citations_preview.toPlainText()
        ep.cit_bib_btn.click()
        assert "@misc{" in ep.citations_preview.toPlainText()
        ep.cit_fmt_btn.click()

        # Relative step preservation
        win.set_ui_mode("basic", persist=False)
        assert win.basic_autopilot.screen_stack.currentIndex() == 2
        win.basic_autopilot.go_to_screen(1)
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 6
        win.go_to_step(3)
        assert not win.right_inspector.isHidden() and win.step4_ligands.preview_widget.isHidden()
        win._on_inspector_toggled(False)
        assert not win.step4_ligands.preview_widget.isHidden()
        win._on_inspector_toggled(True)
        win.set_ui_mode("basic", persist=False)
        assert win.basic_autopilot.screen_stack.currentIndex() == 0
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 3

        # Step 6 defaults to HETERO on holo, AUTOMATIC on apo
        win.go_to_step(5)
        assert win.step6_pocket._current_mode() == BoxMode.HETERO and "Erlotinib" in win.step6_pocket.hetero_combo.currentText()
        proj_apo = Project(name="ApoProj", location=tmp_path, target=Receptor(name="apo", source_path=apo))
        create_project_dirs(proj_apo)
        win.step6_pocket.set_project(proj_apo)
        assert win.step6_pocket._current_mode() == BoxMode.AUTOMATIC

        # Unlock Protocol-Validated when Redock Gate passes (RMSD <= 2.0 A)
        proj.reference_ligand = holo
        proj.add_ligand(LigandItem(id="lig_ref", name="AQ4", source_path=holo, format="pdb", target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.1, ref_rmsd=1.25)]))
        win.set_ui_mode("basic", persist=False)
        assert win.basic_autopilot.preset_badge_lbls["protocol_validated"].text() == "Unlocked"
        win.show_start_lobby()
        assert win.workspace_stack.currentWidget() is win.start_lobby
    finally:
        win.close()
        win.deleteLater()


def test_autopilot_pipeline_executes_apo_and_holo_end_to_end(qtbot) -> None:
    """Exercise full Basic Autopilot execution worker synchronously from Start to Screen 2 Results."""
    from carbondock.chemistry.pockets import PocketInfo
    from carbondock.engines.base import DockingOutcome
    from carbondock.gui.main_window import MainWindow

    cfg = CarbonDockConfig()
    cfg.plip.top_n_poses = 1
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            apo = tp / "apo.pdb"
            apo.write_text(_APO_PDB, encoding="utf-8")
            smi = tp / "a.smi"
            smi.write_text("CCO ethanol\n", encoding="utf-8")
            lig_qt = tp / "ethanol_h.pdbqt"
            lig_qt.write_text("HETATM    1  C1  UNL     1       1.000   2.000   3.000  0.00  0.00     0.000 C\n", encoding="utf-8")
            pose_pdb = tp / "out01.pdb"
            pose_pdb.write_text("HETATM    1  C1  LIG Z   1       1.000   2.000   3.000  1.00 20.00           C\nEND\n", encoding="utf-8")

            proj = Project(
                name="AutoE2E",
                location=tp,
                target=Receptor(name="apo", source_path=apo, prepared_pdb=apo, prepared_pdbqt=lig_qt, needs_preparation=False),
                ligands=[LigandItem(id="lig_1", name="Ethanol", source_path=smi, format="smi", smiles="CCO", prepared_pdbqt=lig_qt, status=LigandStatus.READY, descriptors=LigandDescriptors(mw=46.1))],
            )
            create_project_dirs(proj)
            win.project = proj
            win._ui_mode = "basic"

            fake_pose = PoseResult(pose_id=1, affinity_kcal=-7.5, pdb_path=pose_pdb)
            fake_pocket = PocketInfo(rank=1, pocket_id="P1", backend="builtin", center=(1.0, 2.0, 3.0), dimensions=(12.0, 12.0, 12.0), volume=350.0, recommended_box_size=(18.0, 18.0, 18.0))

            class _FakeEng:
                def __init__(self) -> None:
                    self.config = type("C", (), {"exhaustiveness": 4, "num_poses": 5})()

                def dock_batch(self, jobs, max_workers=1, skip_failed=True):
                    return [DockingOutcome(ligand_id=j.ligand.id, receptor_name="apo", ok=True, poses=[fake_pose]) for j in jobs]

            def _run_sync(worker, busy_message="", on_finished=None):
                res = worker.fn()
                if on_finished is not None:
                    on_finished(res)

            with patch.object(win, "_ensure_tools", return_value=True), \
                 patch.object(win, "_build_engine_for", return_value=_FakeEng()), \
                 patch.object(win, "_submit_worker", side_effect=_run_sync), \
                 patch("carbondock.core.pipeline.detect_and_rank_pockets", return_value=[fake_pocket]), \
                 patch("carbondock.core.pipeline.PLIPService.analyze_batch", return_value=[]):
                win._run_autopilot("quick_screen")

            assert proj.ligands[0].status == LigandStatus.COMPLETED
            assert win.results_tab.poses_table.rowCount() == 1
            assert win.basic_autopilot.screen_stack.currentIndex() == 2
    finally:
        win.close()
        win.deleteLater()


def test_tier_higher_step2_and_settings_roundtrip(tmp_path: Path) -> None:
    """Verify opt-in Tier-Higher controls in Step 2 and SettingsTab round-trip cleanly."""
    from PySide6.QtWidgets import QApplication
    from carbondock.gui.dialogs.settings_panel import SettingsTab
    from carbondock.gui.steps.step2_engines import EnginesStepWidget

    _app = QApplication.instance() or QApplication([])
    cfg = CarbonDockConfig()
    tools = ToolRegistry()

    s2 = EnginesStepWidget(cfg, tools)
    st = SettingsTab(config=cfg)
    try:
        # Defaults stay False with dependent spinboxes disabled
        assert s2.adaptive_exh_cb.objectName() == "step2_chk_adaptive_exh"
        assert s2.refine_poses_cb.objectName() == "step2_chk_refine_poses"
        assert s2.refine_max_disp_spin.objectName() == "step2_refine_max_disp"
        assert s2.pooled_cnn_cb.objectName() == "step2_chk_pooled_cnn"
        assert s2.strain_gate_spin.objectName() == "step2_strain_gate"
        assert s2.adaptive_exhaustiveness() is False
        assert s2.refine_poses() is False
        assert s2.refine_max_disp_spin.isEnabled() is False
        assert s2.cnn_rescore_pooled() is False
        assert s2.strain_gate_spin.isEnabled() is False

        # Toggling checkboxes enables dependent spinboxes and updates exported step settings
        s2.adaptive_exh_cb.setChecked(True)
        s2.refine_poses_cb.setChecked(True)
        s2.refine_max_disp_spin.setValue(0.25)
        assert s2.refine_max_disp_spin.isEnabled() is True
        if s2.pooled_cnn_cb.isEnabled():
            s2.pooled_cnn_cb.setChecked(True)
            s2.strain_gate_spin.setValue(8.0)
            assert s2.strain_gate_spin.isEnabled() is True
        exported = s2.export_step_settings()
        assert exported["adaptive_exhaustiveness"] is True
        assert exported["refine_poses"] is True
        assert exported["refine_max_disp"] == 0.25

        # SettingsTab round-trip
        assert st.batch_adaptive_exh.objectName() == "settings_chk_adaptive_exh"
        assert st.batch_refine_poses.objectName() == "settings_chk_refine_poses"
        assert st.batch_refine_max_disp.objectName() == "settings_refine_max_disp"
        assert st.cons_cnn_pooled.objectName() == "settings_chk_cnn_pooled"
        assert st.cons_strain_gate.objectName() == "settings_strain_gate"
        assert st.batch_refine_max_disp.isEnabled() is False
        assert st.cons_strain_gate.isEnabled() is False

        st.batch_adaptive_exh.setChecked(True)
        st.batch_refine_poses.setChecked(True)
        st.batch_refine_max_disp.setValue(0.30)
        st.cons_cnn_pooled.setChecked(True)
        st.cons_strain_gate.setValue(12.5)
        assert st.batch_refine_max_disp.isEnabled() is True
        assert st.cons_strain_gate.isEnabled() is True

        saved = st.current_config()
        assert saved.batch.adaptive_exhaustiveness is True
        assert saved.batch.refine_poses is True
        assert saved.batch.refine_max_disp == 0.30
        assert saved.consensus.cnn_rescore_pooled is True
        assert saved.consensus.strain_gate_kcal == 12.5
    finally:
        s2.close()
        s2.deleteLater()
        st.close()
        st.deleteLater()

