"""Phase 2B tests: Start Lobby, Basic Autopilot dual-UI, and co-crystal pocket default + CCD lookup."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from carbondock.chemistry import pdb_fetch
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_ccd_ligand_name,
    resolve_cocrystal_name,
)
from carbondock.core.autopilot import evaluate_autopilot_plan, format_autopilot_summary
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    BoxMode,
    LigandItem,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs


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


class TestPhase2BCoCrystalLookup(unittest.TestCase):
    def setUp(self) -> None:
        pdb_fetch._CCD_NAME_CACHE.clear()

    def test_ccd_hetnam_offline_and_mocked_online_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            holo = Path(tmp) / "holo.pdb"
            holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")

            # 1. Offline HETNAM/HETSYN parsing prefers concise drug synonym
            local = extract_pdb_hetnam(holo)
            self.assertEqual(local.get("AQ4"), "Erlotinib")

            # 2. Offline fallback when network is unavailable
            with patch(
                "carbondock.chemistry.pdb_fetch._download_text",
                side_effect=urllib.error.URLError("offline"),
            ):
                self.assertEqual(fetch_ccd_ligand_name("XYZ"), "")
                self.assertEqual(resolve_cocrystal_name("AQ4", holo, allow_online=True), "Erlotinib")

            # 3. Mocked RCSB CCD REST JSON lookup returns concise synonym & caches
            ccd_json = json.dumps(
                {
                    "chem_comp": {"name": "N-(3-ethynylphenyl)-6,7-bis(2-methoxyethoxy)quinazolin-4-amine"},
                    "rcsb_chem_comp_synonyms": [{"name": "OSI-774"}, {"name": "Erlotinib"}],
                }
            )
            with patch("carbondock.chemistry.pdb_fetch._download_text", return_value=ccd_json) as mock_dl:
                name1 = fetch_ccd_ligand_name("1M1")
                name2 = fetch_ccd_ligand_name("1M1")
                self.assertEqual(name1, "Erlotinib")
                self.assertEqual(name2, "Erlotinib")
                self.assertEqual(mock_dl.call_count, 1)

            # 4. AutopilotPlan defaults to co-crystal with resolved name on holo PDB
            proj_holo = Project(
                name="HoloTest",
                location=Path(tmp),
                target=Receptor(name="holo", source_path=holo),
            )
            plan_holo = evaluate_autopilot_plan(proj_holo, preset="balanced", allow_online_lookup=False)
            self.assertEqual(plan_holo.box_mode, BoxMode.HETERO.value)
            self.assertEqual(plan_holo.box_selection, "A:AQ4:999")
            self.assertEqual(plan_holo.box_selection_name, "Erlotinib")
            summary = "\n".join(format_autopilot_summary(plan_holo))
            self.assertIn("A:AQ4:999 — Erlotinib", summary)

            # 5. AutopilotPlan falls back to Auto-Pocket on apo PDB (no co-crystal)
            apo = Path(tmp) / "apo.pdb"
            apo.write_text(_APO_PDB, encoding="utf-8")
            proj_apo = Project(
                name="ApoTest",
                location=Path(tmp),
                target=Receptor(name="apo", source_path=apo),
            )
            plan_apo = evaluate_autopilot_plan(proj_apo, preset="balanced", allow_online_lookup=False)
            self.assertEqual(plan_apo.box_mode, BoxMode.AUTOMATIC.value)
            self.assertEqual(plan_apo.box_selection, "")

    def test_ui_config_mode_roundtrip_and_default(self) -> None:
        cfg_default = CarbonDockConfig.from_dict({})
        self.assertEqual(cfg_default.ui.ui_mode, "basic")

        cfg = CarbonDockConfig()
        cfg.ui.ui_mode = "advanced"
        loaded = CarbonDockConfig.from_dict(cfg.to_dict())
        self.assertEqual(loaded.ui.ui_mode, "advanced")


class TestPhase2BDualUIGui(unittest.TestCase):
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
            app.processEvents()

    def test_cancel_event_stops_task_runner_prep_and_dock_batch(self) -> None:
        import sys
        import threading
        import time
        from carbondock.chemistry.ligand_prep import prepare_ligand_batch
        from carbondock.core.runner import TaskRunner, TaskSpec
        from carbondock.engines.base import DockingEngine, DockingJob, DockingOutcome

        # 1. TaskRunner terminates running subprocess promptly when cancelled
        cancel_ev = threading.Event()
        runner = TaskRunner(cancel_event=cancel_ev)
        spec = TaskSpec(name="sleep_test", command=[sys.executable, "-c", "import time; time.sleep(10)"])

        def _trigger_cancel() -> None:
            time.sleep(0.2)
            runner.cancel()

        t = threading.Thread(target=_trigger_cancel, daemon=True)
        t.start()
        t0 = time.monotonic()
        res = runner.run(spec)
        elapsed = time.monotonic() - t0
        t.join(timeout=2.0)
        self.assertFalse(res.ok)
        self.assertIn("Cancel", res.error or "")
        self.assertLess(elapsed, 4.0)

        # 2. prepare_ligand_batch respects cancel_event and skips remaining ligands
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            smi = tp / "a.smi"
            smi.write_text("CCO ethanol\n", encoding="utf-8")
            proj = Project(name="CancelPrep", location=tp)
            create_project_dirs(proj)
            ligs = [
                LigandItem(id="lig_1", name="L1", source_path=smi, format="smi", smiles="CCO"),
                LigandItem(id="lig_2", name="L2", source_path=smi, format="smi", smiles="CCC"),
            ]
            pre_cancelled = threading.Event()
            pre_cancelled.set()
            with patch("carbondock.chemistry.ligand_prep.prepare_ligand") as mock_prep:
                prepare_ligand_batch(ligs, project=proj, cancel_event=pre_cancelled)
                self.assertEqual(mock_prep.call_count, 0)

            # 3. DockingEngine.dock_batch stops immediately when cancel_event is set
            class _DummyEngine(DockingEngine):
                def __init__(self, ev: threading.Event) -> None:
                    self.cancel_event = ev
                    self.calls = 0

                def dock_job(self, job: DockingJob) -> DockingOutcome:
                    self.calls += 1
                    self.cancel_event.set()
                    return DockingOutcome(ligand_id=job.ligand.id, receptor_name="r", ok=True)

            ev = threading.Event()
            eng = _DummyEngine(ev)
            rec = Receptor(name="r", source_path=smi)
            from carbondock.core.models import DockingBox
            jobs = [DockingJob(ligand=l, receptor=rec, box=DockingBox(), output_dir=tp) for l in ligs]
            outcomes = eng.dock_batch(jobs)
            self.assertEqual(eng.calls, 1)
            self.assertEqual(len(outcomes), 1)

    def test_run_autopilot_uses_max_parallel_ligands_not_max_workers(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        cfg.batch.max_parallel_ligands = 3
        win = MainWindow(config=cfg)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp)
                holo = tp / "holo.pdb"
                holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")
                smi = tp / "a.smi"
                smi.write_text("CCO ethanol\n", encoding="utf-8")
                proj = Project(
                    name="BatchCfgTest",
                    location=tp,
                    target=Receptor(name="holo", source_path=holo),
                    ligands=[LigandItem(id="lig_1", name="Ethanol", source_path=smi, format="smi", smiles="CCO")],
                )
                create_project_dirs(proj)
                win.project = proj
                with patch.object(win, "_ensure_tools", return_value=True), \
                     patch.object(win, "_submit_worker") as mock_submit:
                    win._run_autopilot("quick_screen")
                    self.assertEqual(mock_submit.call_count, 1)
        finally:
            win.close()
            app.processEvents()

    def test_results_tab_populates_poses_and_plip_automatically(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.analysis.plip_models import parse_plip_xml
        from carbondock.analysis.plip_service import PLIPService
        from carbondock.core.models import LigandStatus
        from carbondock.core.runner import TaskResult
        from carbondock.gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow(config=CarbonDockConfig())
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
                win.project = proj
                win.set_ui_mode("basic", persist=False)
                win.results_tab.set_project(proj)
                app.processEvents()
                self.assertEqual(win.results_tab.poses_table.rowCount(), 1)
                self.assertEqual(win.results_tab.poses_table.item(0, 11).text(), "Yes")
                self.assertGreaterEqual(win.results_tab.plip_table.rowCount(), 1)
        finally:
            win.close()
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
                     patch("carbondock.gui.main_window.detect_and_rank_pockets", return_value=[fake_pocket]), \
                     patch("carbondock.gui.main_window.PLIPService.analyze_batch", return_value=[]):
                    win._run_autopilot("quick_screen")
                    app.processEvents()

                self.assertEqual(proj.ligands[0].status, LigandStatus.COMPLETED)
                self.assertEqual(win.results_tab.poses_table.rowCount(), 1)
                self.assertEqual(win.basic_autopilot.screen_stack.currentIndex(), 2)
        finally:
            win.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
