"""GUI tests for Start Lobby dual-mode selector, Basic Autopilot flow, and ResultsPanel auto-population."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    BoxMode,
    LigandItem,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs

REPO_ROOT = Path(__file__).resolve().parents[1]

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

class TestGuiDualModeAutopilot(unittest.TestCase):
    def test_start_lobby_dual_ui_and_pocket_defaults(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        cfg.ui.ui_mode = "basic"
        win = MainWindow(config=cfg)
        try:
            # Always launches into Start Lobby with configured mode pre-selected
            self.assertIs(win.workspace_stack.currentWidget(), win.start_lobby)
            self.assertEqual(win.start_lobby.selected_mode(), "basic")

            # Descriptive objectNames exist on key interactive controls
            for obj_name in (
                "lobby_mode_basic",
                "lobby_mode_advanced",
                "lobby_btn_new_project",
                "lobby_btn_open_project",
                "header_mode_basic",
                "header_mode_advanced",
                "header_btn_lobby",
                "basic_preset_quick_screen",
                "basic_preset_balanced",
                "basic_preset_protocol_validated",
                "basic_btn_go_run",
                "step6_mode_combo",
                "step6_hetero_combo",
            ):
                self.assertIsNotNone(win.findChild(object, obj_name), f"Missing objectName: {obj_name}")

            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp)
                holo = tp / "holo.pdb"
                holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
                apo = tp / "apo.pdb"
                apo.write_text(_APO_PDB, encoding="utf-8")

                proj = Project(
                    name="DualUIProj",
                    location=tp,
                    target=Receptor(name="holo", source_path=holo),
                )
                create_project_dirs(proj)
                win._on_project_created(proj, target_mode="basic")
                app.processEvents()

                # Basic mode active, default pocket centered on co-crystal with chemical name
                self.assertIs(win.workspace_stack.currentWidget(), win.basic_autopilot)
                self.assertIn("A:AQ4:999 — Erlotinib", win.basic_autopilot.pocket_summary_lbl.text())

                # Protocol-Validated locked initially (no redock RMSD yet)
                self.assertEqual(win.basic_autopilot.preset_badge_lbls["protocol_validated"].text(), "Locked")

                # 3Dmol.js starts HIDDEN in Basic mode with toggle button visible
                win.basic_autopilot.go_to_screen(2)
                app.processEvents()
                self.assertFalse(win.results_tab.toggle_3d_btn.isHidden())
                self.assertTrue(win.results_tab.viewer_3d.isHidden())

                # Switch to Advanced mode: same project preserved, 3Dmol.js ALWAYS visible & toggle hidden
                win.set_ui_mode("advanced", persist=False)
                app.processEvents()
                self.assertIs(win.workspace_stack.currentWidget(), win.advanced_workspace)
                self.assertIs(win.project, proj)
                self.assertTrue(win.results_tab.toggle_3d_btn.isHidden())
                self.assertFalse(win.results_tab.viewer_3d.isHidden())

                # Step 6 defaults to HETERO on holo PDB with Erlotinib name
                win.go_to_step(5)
                app.processEvents()
                self.assertEqual(win.step6_pocket._current_mode(), BoxMode.HETERO)
                self.assertIn("Erlotinib", win.step6_pocket.hetero_combo.currentText())

                # Step 6 falls back to AUTOMATIC on apo PDB
                proj_apo = Project(
                    name="ApoProj",
                    location=tp,
                    target=Receptor(name="apo", source_path=apo),
                )
                create_project_dirs(proj_apo)
                win.step6_pocket.set_project(proj_apo)
                app.processEvents()
                self.assertEqual(win.step6_pocket._current_mode(), BoxMode.AUTOMATIC)

                # Unlock Protocol-Validated when redock gate passes (RMSD <= 2.0 A)
                proj.reference_ligand = holo
                proj.add_ligand(
                    LigandItem(
                        id="lig_ref",
                        name="AQ4",
                        source_path=holo,
                        format="pdb",
                        target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.1, ref_rmsd=1.25)],
                    )
                )
                win.set_ui_mode("basic", persist=False)
                app.processEvents()
                self.assertEqual(win.basic_autopilot.preset_badge_lbls["protocol_validated"].text(), "Unlocked")

                # Return cleanly to Start Lobby
                win.show_start_lobby()
                self.assertIs(win.workspace_stack.currentWidget(), win.start_lobby)
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_basic_receptor_load_does_not_auto_add_cocrystal_and_ccd_status(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow(config=CarbonDockConfig())
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp)
                holo = tp / "holo.pdb"
                holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
                proj = Project(name="NoAutoLig", location=tp)
                create_project_dirs(proj)
                win._on_project_created(proj, target_mode="basic")
                win._on_basic_receptor_file(str(holo))
                app.processEvents()

                # Never auto-adds co-crystal ligand to project.ligands
                self.assertEqual(len(proj.ligands), 0)
                self.assertFalse(win.basic_autopilot.redock_ref_cb.isChecked())
                self.assertFalse(win.basic_autopilot.cocrystal_combo.isHidden())
                self.assertFalse(win.basic_autopilot.add_cocrystal_btn.isHidden())

                # Selecting co-crystal combo updates pocket ONLY, still 0 ligands
                win._on_basic_cocrystal_changed("A:AQ4:999")
                self.assertEqual(proj.target_box.selection, "A:AQ4:999")
                self.assertEqual(len(proj.ligands), 0)

                # Explicit add button adds the chosen co-crystal ligand
                win._on_basic_add_cocrystal_to_ligands("A:AQ4:999")
                self.assertEqual(len(proj.ligands), 1)

                # Non-blocking CCD fetch status shows and clears cleanly on both widgets
                win._on_cocrystal_lookup_state(True, "Fetching co-crystal ligand chemical name(s)...")
                self.assertFalse(win.basic_autopilot.ccd_status_lbl.isHidden())
                self.assertFalse(win.step6_pocket.ccd_status_lbl.isHidden())
                win._on_cocrystal_lookup_state(False, "")
                self.assertTrue(win.basic_autopilot.ccd_status_lbl.isHidden())
                self.assertTrue(win.step6_pocket.ccd_status_lbl.isHidden())
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_results_tab_populates_poses_and_plip_automatically(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.analysis.plip_models import parse_plip_xml
        from carbondock.analysis.plip_service import PLIPService
        from carbondock.core.models import LigandStatus
        from carbondock.core.runner import TaskResult
        from carbondock.gui.results.results_panel import ResultsTab

        app = QApplication.instance() or QApplication([])
        tab = ResultsTab(config=CarbonDockConfig())
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp)
                rec = tp / "rec.pdb"
                rec.write_text(_APO_PDB, encoding="utf-8")
                pose_pdb = tp / "pose_01.pdb"
                pose_pdb.write_text("HETATM    1  C1  LIG Z   1       1.000   2.000   3.000  1.00 20.00           C\nEND\n", encoding="utf-8")
                xml_path = tp / "report.xml"
                xml_path.write_text(
                    """<?xml version="1.0" encoding="UTF-8"?>
<report>
  <bindingsite id="1" has_interactions="True">
    <interactions>
      <hydrogen_bonds>
        <hydrogen_bond id="1">
          <resnr>10</resnr><restype>ALA</restype><reschain>A</reschain>
          <dist_h-a>2.10</dist_h-a><dist_d-a>2.95</dist_d-a><don_angle>165.0</don_angle>
          <protisdon>True</protisdon><sidechain>False</sidechain>
        </hydrogen_bond>
      </hydrogen_bonds>
    </interactions>
  </bindingsite>
</report>""",
                    encoding="utf-8",
                )
                pose1 = PoseResult(pose_id=1, affinity_kcal=-8.2, pdb_path=pose_pdb, engine="AutoDock Vina")
                pose1_eng = PoseResult(pose_id=1, affinity_kcal=-8.2, pdb_path=pose_pdb, engine="AutoDock Vina")
                lig = LigandItem(
                    id="lig_0001",
                    name="TestLig",
                    source_path=pose_pdb,
                    format="pdb",
                    status=LigandStatus.COMPLETED,
                    target_poses=[pose1],
                    engine_poses={"AutoDock Vina": [pose1_eng]},
                )
                proj = Project(name="ResSync", location=tp, target=Receptor(name="rec", source_path=rec), ligands=[lig])
                create_project_dirs(proj)

                rep = parse_plip_xml(
                    xml_path,
                    ligand_id=lig.id,
                    ligand_name=lig.name,
                    receptor_name="rec",
                    pose_id=1,
                )
                svc = PLIPService()
                with patch("carbondock.analysis.plip_service.BatchExecutor.run_all", return_value=[TaskResult(name="plip", returncode=0, value=rep)]), \
                     patch("carbondock.analysis.plip_service.export_series_csv"), \
                     patch("carbondock.analysis.plip_service.export_series_xlsx"), \
                     patch("carbondock.analysis.plip_service.export_ifp_heatmap_svg"), \
                     patch("carbondock.analysis.plip_service.export_citations_txt"):
                    svc.analyze_batch(proj, top_k_poses=1)

                # Mirror synced to BOTH target_poses and engine_poses
                self.assertEqual(pose1.plip_report_path, xml_path)
                self.assertEqual(pose1_eng.plip_report_path, xml_path)

                # ResultsTab populates poses AND PLIP automatically even in Basic mode
                tab.set_3d_toggle_available(True)
                tab.set_3d_viewer_visible(False)
                tab.set_project(proj)
                app.processEvents()
                self.assertEqual(tab.poses_table.rowCount(), 1)
                self.assertEqual(tab.poses_table.item(0, 11).text(), "Yes")
                self.assertGreaterEqual(tab.plip_table.rowCount(), 1)
        finally:
            tab.close()
            tab.deleteLater()
            app.processEvents()

    def test_autopilot_pipeline_executes_apo_and_holo_end_to_end(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.chemistry.pockets import PocketInfo
        from carbondock.engines.base import DockingOutcome
        from carbondock.gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        cfg.plip.top_n_poses = 1
        win = MainWindow(config=cfg)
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

                from carbondock.core.models import LigandStatus
                proj = Project(
                    name="AutoE2E",
                    location=tp,
                    target=Receptor(name="apo", source_path=apo, prepared_pdb=apo, prepared_pdbqt=lig_qt, needs_preparation=False),
                    ligands=[LigandItem(id="lig_1", name="Ethanol", source_path=smi, format="smi", smiles="CCO", prepared_pdbqt=lig_qt, status=LigandStatus.READY)],
                )
                create_project_dirs(proj)
                win.project = proj
                win._ui_mode = "basic"

                fake_pose = PoseResult(pose_id=1, affinity_kcal=-7.5, pdb_path=pose_pdb)
                fake_pocket = PocketInfo(
                    rank=1,
                    pocket_id="P1",
                    backend="builtin",
                    center=(1.0, 2.0, 3.0),
                    dimensions=(12.0, 12.0, 12.0),
                    volume=350.0,
                    recommended_box_size=(18.0, 18.0, 18.0),
                )

                class _FakeEng:
                    def __init__(self) -> None:
                        self.config = type("C", (), {"exhaustiveness": 4, "num_poses": 5})()

                    def dock_batch(self, jobs, max_workers=1, skip_failed=True):
                        return [DockingOutcome(ligand_id=j.ligand.id, receptor_name="apo", ok=True, poses=[fake_pose]) for j in jobs]

                captured = {}

                def _run_sync(worker, busy_message="", on_finished=None):
                    res = worker.fn()
                    captured["res"] = res
                    if on_finished is not None:
                        on_finished(res)

                with patch.object(win, "_ensure_tools", return_value=True), \
                     patch.object(win, "_build_engine_for", return_value=_FakeEng()), \
                     patch.object(win, "_submit_worker", side_effect=_run_sync), \
                     patch("carbondock.core.pipeline.detect_and_rank_pockets", return_value=[fake_pocket]), \
                     patch("carbondock.core.pipeline.PLIPService.analyze_batch", return_value=[]):
                    win._run_autopilot("quick_screen")
                    app.processEvents()

                self.assertEqual(proj.ligands[0].status, LigandStatus.COMPLETED)
                self.assertEqual(win.results_tab.poses_table.rowCount(), 1)
                self.assertEqual(win.basic_autopilot.screen_stack.currentIndex(), 2)
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

if __name__ == "__main__":
    unittest.main()


def test_qtbot_start_lobby_mode_toggle_and_project_input(qtbot, tmp_path) -> None:
    """Simulate real clicks and typing in StartLobbyWidget via pytest-qt."""
    from PySide6.QtCore import Qt
    from carbondock.gui.shell.start_lobby import StartLobbyWidget

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    cfg.ui.default_project_dir = str(tmp_path)
    lobby = StartLobbyWidget(cfg)
    qtbot.addWidget(lobby)
    lobby.show()

    with qtbot.waitSignal(lobby.mode_preference_changed, timeout=1000) as blocker:
        qtbot.mouseClick(lobby.advanced_card, Qt.MouseButton.LeftButton)
    assert blocker.args == ["advanced"]

    lobby.project_name_edit.clear()
    qtbot.keyClicks(lobby.project_name_edit, "egfr_qtbot")
    assert lobby.project_name_edit.text() == "egfr_qtbot"


def test_qtbot_lobby_recent_search_and_dismissible_tutorial(qtbot, tmp_path) -> None:
    """Verify mode card descriptions, searchable Recent Projects table, mode chips, and tutorial strip."""
    from PySide6.QtCore import Qt
    from carbondock.gui.shell.start_lobby import StartLobbyWidget

    cfg = CarbonDockConfig()
    cfg.ui.recent_projects = [
        str(tmp_path / "egfr_1m17" / "project.carbondock.json"),
        str(tmp_path / "kinase_4uwh" / "project.carbondock.json"),
    ]
    lobby = StartLobbyWidget(cfg)
    qtbot.addWidget(lobby)
    lobby.show()

    # Mode buttons display their description directly below title
    assert "Guided receptor loading" in lobby.basic_card.desc_lbl.text()
    assert "8-stage pipeline control" in lobby.advanced_card.desc_lbl.text()

    assert lobby.recent_table.rowCount() == 2
    qtbot.keyClicks(lobby.recent_search_edit, "4uwh")
    assert lobby.recent_table.rowCount() == 1
    assert "4uwh" in lobby.recent_table.item(0, 0).text()

    with qtbot.waitSignal(lobby.guided_example_requested, timeout=1000):
        qtbot.mouseClick(lobby.guided_example_btn, Qt.MouseButton.LeftButton)

    assert not lobby.tutorial_footer.isHidden()
    qtbot.mouseClick(lobby.dismiss_tutorial_btn, Qt.MouseButton.LeftButton)
    assert lobby.tutorial_footer.isHidden()


def test_qtbot_lobby_async_open_shows_loading_and_emits_project(qtbot, tmp_path) -> None:
    """Verify non-blocking loading banner and async FunctionWorker project loading in StartLobbyWidget."""
    from carbondock.core.project_io import save_project
    from carbondock.gui.shell.start_lobby import StartLobbyWidget

    proj = Project(name="AsyncOpenTest", location=tmp_path)
    create_project_dirs(proj)
    manifest = save_project(proj)

    cfg = CarbonDockConfig()
    lobby = StartLobbyWidget(cfg)
    qtbot.addWidget(lobby)
    lobby.show()

    assert lobby.loading_bar_frame.isHidden()
    lobby.set_loading(True, "Opening AsyncOpenTest…")
    assert not lobby.loading_bar_frame.isHidden()
    assert not lobby.create_btn.isEnabled()
    lobby.set_loading(False)
    assert lobby.loading_bar_frame.isHidden()
    assert lobby.create_btn.isEnabled()

    with qtbot.waitSignal(lobby.project_opened, timeout=5000) as blocker:
        lobby._load_and_emit(manifest)
    loaded_proj, loaded_path, mode = blocker.args
    assert loaded_proj.name == "AsyncOpenTest"
    assert Path(loaded_path) == manifest
    assert mode == lobby.selected_mode()
    assert lobby.loading_bar_frame.isHidden()


def test_qtbot_pass3d_basic_autopilot_and_three_page_results(qtbot, tmp_path) -> None:
    """Verify Pass 3D zero-inline-QSS, zero-'offline' copy, 3-page ResultsTab, SAR IFP, Exports, and preview dedup."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QPushButton
    from carbondock.gui.main_window import MainWindow

    # 1. Zero inline setStyleSheet() in the 4 Pass 3D modules
    gui_dir = REPO_ROOT / "src" / "carbondock" / "gui"
    for fname in ("shell/basic_autopilot.py", "results/admet_panel.py", "results/evidence_panel.py", "results/exports_panel.py", "results/sar_panel.py"):
        src = (gui_dir / fname).read_text(encoding="utf-8")
        assert ".setStyleSheet(" not in src, f"Unexpected inline setStyleSheet in {fname}"

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        holo = tmp_path / "holo.pdb"
        holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
        proj = Project(
            name="Pass3DProj",
            location=tmp_path,
            target=Receptor(name="holo", source_path=holo),
        )
        create_project_dirs(proj)
        proj.add_ligand(
            LigandItem(
                id="lig_0001",
                name="Erlotinib",
                source_path=holo,
                format="pdb",
                smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.9, ref_rmsd=1.2)],
            )
        )
        win._on_project_created(proj, target_mode="basic")

        # 2. Zero visible "offline" text in Basic Autopilot and ResultsTab sub-pages
        for container in (win.basic_autopilot, win.results_tab.admet_panel, win.results_tab.exports_panel, win.results_tab.sar_panel):
            for w in (*container.findChildren(QLabel), *container.findChildren(QPushButton)):
                assert "offline" not in w.text().lower(), f"Found 'offline' in UI text: {w.text()!r}"
                assert "offline" not in w.toolTip().lower(), f"Found 'offline' in tooltip: {w.toolTip()!r}"

        # 3. Preset selection updates Auditable Run Summary live
        qtbot.mouseClick(win.basic_autopilot.preset_btns["quick_screen"], Qt.MouseButton.LeftButton)
        assert win.basic_autopilot.summary_preset_pill.text() == "Quick Screen"
        qtbot.mouseClick(win.basic_autopilot.preset_btns["balanced"], Qt.MouseButton.LeftButton)
        assert win.basic_autopilot.summary_preset_pill.text() == "Balanced"

        # 4. Basic mode shows inline 2D preview in ResultsTab; Advanced mode hides duplicate previews
        win.basic_autopilot.go_to_screen(2)
        # Basic mode: mini 2D preview is removed; 2D View & 3D View toggles are visible
        assert win.results_tab.preview_widget.isHidden()
        assert not win.results_tab.toggle_2d_btn.isHidden()
        assert not win.results_tab.toggle_3d_btn.isHidden()
        win.results_tab.toggle_2d_btn.setChecked(True)
        qtbot.wait(10)
        assert not win.results_tab.interaction_2d.isHidden()
        win.results_tab.toggle_2d_btn.setChecked(False)
        qtbot.wait(10)
        assert win.results_tab.interaction_2d.isHidden()

        win.set_ui_mode("advanced", persist=False)
        win.go_to_step(3)
        assert not win.right_inspector.isHidden()
        assert win.step4_ligands.preview_widget.isHidden()
        win._on_inspector_toggled(False)
        assert not win.step4_ligands.preview_widget.isHidden()
        win._on_inspector_toggled(True)
        assert win.step4_ligands.preview_widget.isHidden()

        win.go_to_step(7)
        assert win.results_tab.preview_widget.isHidden()

        # 5. Three Stitch sub-pages exist with live SAR IFP/developability and Exports Methods/BibTeX
        rt = win.results_tab
        tabs = [rt.inner_tabs.tabText(i) for i in range(rt.inner_tabs.count())]
        assert tabs == ["Docking && Poses", "ADMET && Developability", "SAR && MedChem", "Exports && Reproducibility"]

        assert rt.sar_panel.ifp_table.rowCount() >= 1
        assert "Erlotinib" in rt.admet_panel.dev_heading_lbl.text()

        ep = rt.exports_panel
        assert "CarbonDock" in ep.methods_preview.toPlainText()
        assert ep.citations_preview.toPlainText().strip() != ""
        assert "AutoDock Vina" in ep.citations_preview.toPlainText()
        ep.cit_bib_btn.click()
        assert "@misc{" in ep.citations_preview.toPlainText()
        ep.cit_fmt_btn.click()
        assert "AutoDock Vina" in ep.citations_preview.toPlainText()
        init_count = sum(1 for v in ep.selected_artifacts().values() if v)
        assert f"({init_count})" in ep.export_selected_btn.text()
        ep._rows["csv_raw"].checkbox.setChecked(True)
        assert f"({init_count + 1})" in ep.export_selected_btn.text()
    finally:
        win.close()
        win.deleteLater()


def test_qtbot_gui_tweaks_lobby_header_3d_log_env_settings(qtbot, tmp_path) -> None:
    """Verify all 11 GUI tweaks: CarbonDock_Projects default, Recent Projects cleanup, header tools popover,
    icon-only 3D toolbar, bounded Activity Log drawer, Environment search, and Settings sidebar icons."""
    from PySide6.QtWidgets import QPushButton
    from carbondock.gui.main_window import MainWindow

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    cfg.ui.recent_projects = [
        str(tmp_path / "egfr_basic" / "project.carbondock.json"),
    ]
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win.resize(1280, 720)
        win.show()
        qtbot.wait(20)

        # 1. Lobby: CarbonDock_Projects default dir, chemistry backdrop, 4-col Recent table, no filter chips
        lobby = win.start_lobby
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

        # 2. TopHeader: expandable tools popover visible in both Lobby & Advanced
        assert not win.top_header.tools_btn.isHidden()
        assert win.top_header.tools_menu is not None
        assert len(win.top_header.tools_menu.actions()) >= 1

        # 3. 3D viewer: single-row icon-only toolbar with tooltips
        v3 = win.results_tab.viewer_3d
        for btn in (
            v3.cartoon_btn, v3.surface_btn, v3.pocket_btn, v3.box_btn,
            v3.plip_3d_btn, v3.ref_btn, v3.consensus_btn,
            v3.reset_btn, v3.browser_btn, v3.png_btn, v3.pymol_btn,
        ):
            assert isinstance(btn, QPushButton)
            assert btn.text() == "", f"Expected icon-only button, got text {btn.text()!r}"
            assert btn.toolTip().strip() != ""
            assert not btn.icon().isNull()

        # 4. Activity Log drawer stays strictly within 1280x720 window bounds on expand & collapse
        init_h = win.height()
        win.activity_log.set_expanded(True)
        qtbot.wait(40)
        assert win.height() == init_h
        bottom_y = win.activity_log.mapTo(win, win.activity_log.bar.geometry().bottomLeft()).y()
        assert bottom_y <= win.height() + 2
        win.activity_log.set_expanded(False)
        qtbot.wait(40)
        assert win.height() == init_h
        bottom_y2 = win.activity_log.mapTo(win, win.activity_log.bar.geometry().bottomLeft()).y()
        assert bottom_y2 <= win.height() + 2

        # 5. Environment search filter & Settings sidebar icons
        env = win.env_tab
        assert env.findChild(object, "env_search_edit") is not None
        env.env_search_edit.setText("rdkit")
        hidden_conda = sum(1 for r in range(env.conda_table.rowCount()) if env.conda_table.isRowHidden(r))
        assert hidden_conda >= 1
        env.env_search_edit.clear()

        st = win.settings_tab
        st.apply_theme("dark")
        assert not st.category_list.item(0).icon().isNull()
    finally:
        win.close()
        win.deleteLater()


def test_qtbot_mode_switch_preserves_relative_panel(qtbot, tmp_path: Path) -> None:
    """Switching Basic <-> Advanced opens the corresponding relative step/screen instead of resetting to step 1."""
    from carbondock.core.models import DockingBox, BoxMode, LigandItem, Project, Receptor
    from carbondock.core.project_io import create_project_dirs
    from carbondock.gui.main_window import MainWindow

    holo = tmp_path / "holo_rel.pdb"
    holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
    lig_smi = tmp_path / "rel.smi"
    lig_smi.write_text("c1ccccc1 Benz\n", encoding="utf-8")
    proj = Project(
        name="RelModeProj",
        location=tmp_path,
        target=Receptor(name="holo_rel", source_path=holo),
        target_box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0)),
    )
    create_project_dirs(proj)
    proj.add_ligand(LigandItem(id="lig_1", name="Benz", source_path=lig_smi, format="smi", smiles="c1ccccc1"))

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win._on_project_created(proj, target_mode="basic")

        # 1. Basic Setup with receptor + ligands + box -> Advanced opens Step 6 (Pocket, index 5)
        win.basic_autopilot.go_to_screen(0)
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 5

        # 2. Basic Screen 2 (Results) -> Advanced opens Step 8 (Results, index 7)
        win.set_ui_mode("basic", persist=False)
        win.basic_autopilot.go_to_screen(2)
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 7

        # 3. Advanced Step 8 -> Basic returns to Screen 2 (Results)
        win.set_ui_mode("basic", persist=False)
        assert win.basic_autopilot.screen_stack.currentIndex() == 2

        # 4. Basic Screen 1 (Run) -> Advanced opens Step 7 (Run, index 6)
        win.basic_autopilot.go_to_screen(1)
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 6

        # 5. Advanced Step 4 (Ligands, index 3) -> Basic Screen 0 -> back to Advanced restores Step 4 (3)
        win.go_to_step(3)
        win.set_ui_mode("basic", persist=False)
        assert win.basic_autopilot.screen_stack.currentIndex() == 0
        win.set_ui_mode("advanced", persist=False)
        assert win.step_stack.currentIndex() == 3
    finally:
        win.close()
        win.deleteLater()
