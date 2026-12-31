"""GUI tests for the Advanced 8-step workbench, settings/environment dialogs, exports, and results analysis."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import unittest
import tempfile
from unittest.mock import patch
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import build_install_plan
from carbondock.core.paths import ToolRegistry
from carbondock.chemistry.receptor_prep import (
    inspect_missing_receptor_features,
)
from carbondock.core.models import (
    BoxMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs, load_project, save_project

REPO_ROOT = Path(__file__).resolve().parents[1]

def _write_minimal_benzene_sdf(path: Path, shift_x: float = 0.0) -> Path:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("c1ccccc1"))
    AllChem.EmbedMolecule(mol, randomSeed=42)
    conf = mol.GetConformer()
    for i in range(mol.GetNumAtoms()):
        p = conf.GetAtomPosition(i)
        conf.SetAtomPosition(i, (p.x + shift_x, p.y, p.z))
    w = Chem.SDWriter(str(path))
    w.write(mol)
    w.close()
    return path

class TestGuiWorkbench(unittest.TestCase):
    def test_main_window_offscreen_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.theme.icons import svg_icon
        from carbondock.gui.main_window import MainWindow, _AboutDialog
        from carbondock.gui.controllers.selection_store import SelectionStore
        from carbondock.gui.theme import build_stylesheet, load_app_icon

        app = QApplication.instance() or QApplication([])
        self.assertFalse(load_app_icon().isNull())
        light_qss = build_stylesheet("light")
        dark_qss = build_stylesheet("dark")
        self.assertIn("QMainWindow", light_qss)
        self.assertIn("#111315", dark_qss)
        for qss, mode in ((light_qss, "light"), (dark_qss, "dark")):
            self.assertIn("QComboBox::down-arrow", qss)
            self.assertIn("QSpinBox::up-arrow", qss)
            self.assertIn("QSpinBox::down-arrow", qss)
            self.assertIn(f"chevron_down_{mode}.svg", qss)
            self.assertIn(f"chevron_up_{mode}.svg", qss)
            self.assertTrue((REPO_ROOT / "src" / "carbondock" / "data" / f"chevron_down_{mode}.svg").is_file())
            self.assertTrue((REPO_ROOT / "src" / "carbondock" / "data" / f"chevron_up_{mode}.svg").is_file())
        self.assertFalse(svg_icon("home", theme="light").isNull())

        win = MainWindow()
        try:
            self.assertIsInstance(win.selection, SelectionStore)
            self.assertIsNone(win._settings_tab)
            self.assertIsNone(win._env_tab)
            self.assertEqual(win.step_stack.count(), 8)
            self.assertEqual(win.stepper_rail.step_count(), 8)
            self.assertIsNotNone(win.activity_log)
            self.assertEqual(win.activity_log.bar.height(), 32)
            self.assertFalse(win.activity_log.is_expanded)
            self.assertIn("CarbonDock", win.windowTitle())
            self.assertFalse(win.windowIcon().isNull())

            # Activity log bar counts warnings/errors and expands/collapses drawer
            win.activity_log.append_log("warning", "Test warning")
            win.activity_log.append_log("error", "Test error")
            self.assertEqual(win.activity_log.warn_count, 1)
            self.assertEqual(win.activity_log.err_count, 1)
            win.activity_log.set_expanded(True)
            self.assertTrue(win.activity_log.is_expanded)
            win.activity_log.set_expanded(False)
            self.assertFalse(win.activity_log.is_expanded)

            # Collapsible stepper rail
            win.stepper_rail.set_collapsed(True)
            self.assertTrue(win.stepper_rail.is_collapsed)
            win.stepper_rail.set_collapsed(False)
            self.assertFalse(win.stepper_rail.is_collapsed)

            # Navigate through all 8 steps & toggle per-step settings
            for idx in range(8):
                win.go_to_step(idx)
                self.assertEqual(win.step_stack.currentIndex(), idx)
            win.step1_project.settings_panel.set_expanded(True)
            self.assertTrue(win.step1_project.settings_panel.is_expanded)
            win.step1_project.settings_panel.set_expanded(False)

            # Embedded Paste SMILES drawer live validation on Step 4
            win.go_to_step(3)
            win.step4_ligands.set_smiles_drawer_open(True)
            win.step4_ligands.smiles_text.setPlainText("CCO ethanol\nBAD_SMI oops\n")
            app.processEvents()
            self.assertIn("1 valid", win.step4_ligands.smiles_status_lbl.text())
            self.assertIn("1 invalid", win.step4_ligands.smiles_status_lbl.text())

            # Live consensus re-ranking on Step 8 ("Results Analysis") + ALL GNINA columns + SAR charts
            from carbondock.core.models import DockingProgram, LigandDescriptors, LigandItem, LigandStatus, PoseResult, Project, Receptor
            self.assertEqual(win.stepper_rail.rows[7].title, "Results Analysis")

            # Regression: Step 5 refresh_from_project with prepared receptor (Path import fix)
            import tempfile
            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp)
                rec_qt = tp / "rec_h.pdbqt"
                rec_qt.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00     0.000 C\n", encoding="utf-8")
                proj = Project(
                    name="GuiConsensus",
                    location=tp,
                    selected_engines=[DockingProgram.VINA, DockingProgram.GNINA],
                    target=Receptor(name="4uwh", source_path=tp / "4uwh.pdb", prepared_pdbqt=rec_qt, needs_preparation=False),
                )
                # Ensure Step 2 engines_changed emits DockingProgram enums without str AttributeError
                emitted_payloads = []
                win.step2_engines.engines_changed.connect(emitted_payloads.append)
                win.step2_engines._on_selection_changed()
                self.assertTrue(emitted_payloads)
                self.assertTrue(all(isinstance(e, DockingProgram) for e in emitted_payloads[-1]))

                proj.add_ligand(
                    LigandItem(
                        id="lig_0001", name="Hit1", source_path=tp / "a.smi", format="smi", smiles="CCO",
                        status=LigandStatus.COMPLETED, descriptors=LigandDescriptors(heavy_atoms=20, mw=300.0, logp=2.0, qed=0.72),
                        prepared_pdbqt=rec_qt,
                        target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.0, engine="AutoDock Vina")],
                        engine_poses={
                            "AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-9.0, engine="AutoDock Vina")],
                            "GNINA": [PoseResult(pose_id=1, affinity_kcal=-8.7, cnn_score=0.88, cnn_affinity=7.4, cnn_vs=6.512, intramol_kcal=-0.4, engine="GNINA")],
                        },
                    )
                )
                win.step5_prep.refresh_from_project(proj)
                self.assertEqual(win.step5_prep.kpi_rec.text(), "Ready")
                self.assertEqual(win.step5_prep.qc_table.item(0, 8).text(), "rec_h.pdbqt")
                # Step 5 titration & PROPKA log widgets present & filterable
                self.assertIsNotNone(win.step5_prep.findChild(object, "step5_titration_box"))
                self.assertIsNotNone(win.step5_prep.findChild(object, "step5_table_titration"))
                self.assertIsNotNone(win.step5_prep.findChild(object, "step5_chk_titration_shifted"))
                self.assertIsNotNone(win.step5_prep.findChild(object, "step5_btn_view_propka_log"))
                self.assertIsNotNone(win.step5_prep.findChild(object, "step5_btn_export_titration"))
                self.assertIsNotNone(win.step2_engines.findChild(object, "step2_ad4_seed"))
                proj.target.titration_log = {
                    "backend": "PDB2PQR + PROPKA",
                    "ph": 7.4,
                    "forcefield": "AMBER",
                    "propka_version": "3.5.1",
                    "folded_pi": 7.32,
                    "summary_counts": {"HID": 1, "HIE": 0, "HIP": 0, "ASH": 1, "GLH": 0},
                    "borderline_count": 1,
                    "residues": [
                        {"res_name": "ASP", "res_seq": "1046", "chain": "A", "assigned_state": "ASH", "pka": 7.55, "model_pka": 3.80, "delta_pka": 3.75, "non_canonical": True, "borderline": True},
                        {"res_name": "ASP", "res_seq": "809", "chain": "A", "assigned_state": "ASP", "pka": 3.82, "model_pka": 3.80, "delta_pka": 0.02, "non_canonical": False, "borderline": False},
                    ],
                }
                win.step5_prep.refresh_from_project(proj)
                self.assertEqual(win.step5_prep.titration_table.rowCount(), 1)
                win.step5_prep.titration_shifted_cb.setChecked(False)
                self.assertEqual(win.step5_prep.titration_table.rowCount(), 2)
                win.step5_prep.titration_shifted_cb.setChecked(True)
                t_csv = win.step5_prep.export_titration_to_path(tp / "t_out.csv")
                self.assertTrue(t_csv.is_file() and "ASH" in t_csv.read_text(encoding="utf-8"))

                win.results_tab.set_project(proj)
                headers = [
                    win.results_tab.ranking_table.horizontalHeaderItem(c).text()
                    for c in range(win.results_tab.ranking_table.columnCount())
                ]
                for req_col in ("GNINA Affinity", "CNN Score", "CNN Affinity", "CNN_VS", "GNINA Intramol"):
                    self.assertIn(req_col, headers, f"Missing GNINA column {req_col} in {headers}")

                win.results_tab.set_consensus_method("mean_rank")
                self.assertEqual(proj.consensus_method, "mean_rank")
                win.results_tab.set_consensus_method("zscore")
                self.assertEqual(proj.consensus_method, "zscore")

                # Phase 4 SAR Charts panel renders non-null HiDPI pixmaps in Light & Dark
                win.results_tab.inner_tabs.setCurrentWidget(win.results_tab.sar_panel)
                win._apply_ui_theme("dark")
                app.processEvents()
                self.assertTrue(win.results_tab.sar_panel.eff_card.has_pixmap())
                self.assertTrue(win.results_tab.sar_panel.corr_card.has_pixmap())
                self.assertTrue(win.results_tab.sar_panel.dist_card.has_pixmap())
                self.assertTrue(win.results_tab.sar_panel.hotspot_card.has_pixmap())

                # Regression: Step 3 co-crystal redock extraction auto-adds ligand to Step 4 without duplicating
                cocryst = tp / "4uwh_cocrystal_A_JXM_1876.pdb"
                cocryst.write_text(
                    "HETATM    1  C1  JXM A1876       0.000   0.000   0.000  1.00  0.00           C\n"
                    "HETATM    2  O1  JXM A1876       1.400   0.000   0.000  1.00  0.00           O\nEND\n",
                    encoding="utf-8",
                )
                win.project = proj
                win.step4_ligands.set_project(proj)
                win._on_reference_ligand_set(cocryst)
                win._on_reference_ligand_set(cocryst)  # idempotent
                self.assertEqual(len(proj.ligands), 2)
                self.assertTrue(any(l.name == cocryst.stem for l in proj.ligands))

            about = _AboutDialog(win)
            self.assertIn("CarbonDock", about.windowTitle())
            about.close()
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_results_tab_collects_on_disk_plip_reports_for_svg_export(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import tempfile
        from PySide6.QtWidgets import QApplication
        from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
        from carbondock.core.models import LigandItem, LigandStatus, PoseResult, Project, Receptor
        from carbondock.gui.results.results_panel import ResultsTab

        _app = QApplication.instance() or QApplication([])
        sample_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<report><bindingsite id='1' has_interactions='True'>"
            "<identifiers><hetid>LIG</hetid><chain>Z</chain><position>1</position>"
            "<composite>LIG:Z:1</composite><ligand_type>SMALLMOLECULE</ligand_type></identifiers>"
            "<interactions><hydrogen_bonds><hydrogen_bond id='1'>"
            "<resnr>112</resnr><restype>ASP</restype><reschain>A</reschain>"
            "<dist_h-a>2.1</dist_h-a><dist_d-a>2.9</dist_d-a><don_angle>165.0</don_angle>"
            "<protisdon>False</protisdon><sidechain>True</sidechain>"
            "</hydrogen_bond></hydrogen_bonds></interactions></bindingsite></report>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="SvgDiscoveryTest",
                location=root,
                target=Receptor(name="4uwh", source_path=root / "4uwh.pdb"),
            )
            xml_path = proj.ligand_results_dir("lig_0001") / "plip" / "pose_01" / "report.xml"
            xml_path.parent.mkdir(parents=True, exist_ok=True)
            xml_path.write_text(sample_xml, encoding="utf-8")
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="Alpha",
                    source_path=root / "alpha.pdb",
                    format="pdb",
                    status=LigandStatus.COMPLETED,
                    target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.5)],  # plip_report_path intentionally None
                )
            )
            tab = ResultsTab()
            try:
                tab.set_project(proj)
                # set_project() eagerly discovers on-disk PLIP reports for the full-series SAR IFP matrix
                self.assertIn(("lig_0001", 1), tab._reports_cache)
                found = tab._collect_all_plip_reports()
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0].ligand_name, "Alpha")
                svg_out = root / "ifp_heatmap.svg"
                export_ifp_heatmap_svg(found, svg_out)
                self.assertTrue(svg_out.is_file())
                self.assertIn("ASP112_A:hbond", svg_out.read_text(encoding="utf-8"))
            finally:
                tab.close()

    def test_step6_cocrystal_selection_and_redock_rmsd(self) -> None:
        import tempfile
        from unittest.mock import patch

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.core.models import (
            DockingProgram,
            LigandItem,
            LigandStatus,
            PoseResult,
            Project,
        )
        from carbondock.gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])

        # Build a multi-chain PDB with:
        # - A:NA:100 (small ion)
        # - A:LIG:201 (12 heavy atoms around (10, 10, 10))
        # - A:DRG:202 (8 heavy atoms around (30, 30, 30))
        # - B:OTH:301 (20 heavy atoms around (50, 50, 50))
        lines: list[str] = []
        serial = 1
        for ch, res_seq, base in (("A", 1, 0.0), ("B", 1, 40.0)):
            for i in range(3):
                rnum = res_seq + i
                lines.append(
                    f"ATOM  {serial:5d}  N   ALA {ch}{rnum:4d}    {base + i * 3.8:8.3f}{base:8.3f}{base:8.3f}  1.00 20.00           N  "
                )
                serial += 1
                lines.append(
                    f"ATOM  {serial:5d}  CA  ALA {ch}{rnum:4d}    {base + i * 3.8 + 1.0:8.3f}{base:8.3f}{base:8.3f}  1.00 20.00           C  "
                )
                serial += 1
                lines.append(
                    f"ATOM  {serial:5d}  C   ALA {ch}{rnum:4d}    {base + i * 3.8 + 2.0:8.3f}{base:8.3f}{base:8.3f}  1.00 20.00           C  "
                )
                serial += 1
        lines.append(
            f"HETATM{serial:5d} NA    NA A 100    {2.000:8.3f}{2.000:8.3f}{2.000:8.3f}  1.00 20.00          NA  "
        )
        serial += 1
        for i in range(12):
            lines.append(
                f"HETATM{serial:5d}  C{i + 1:<2d} LIG A 201    {10.0 + i * 0.1:8.3f}{10.000:8.3f}{10.000:8.3f}  1.00 20.00           C  "
            )
            serial += 1
        for i in range(8):
            lines.append(
                f"HETATM{serial:5d}  C{i + 1:<2d} DRG A 202    {30.0 + i * 0.1:8.3f}{30.000:8.3f}{30.000:8.3f}  1.00 20.00           C  "
            )
            serial += 1
        for i in range(20):
            lines.append(
                f"HETATM{serial:5d}  C{i + 1:<2d} OTH B 301    {50.0 + i * 0.1:8.3f}{50.000:8.3f}{50.000:8.3f}  1.00 20.00           C  "
            )
            serial += 1
        lines.append("END")

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            pdb_path = tdir / "multi_het.pdb"
            pdb_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            win = MainWindow()
            proj = Project(
                name="CoCrystalTest",
                location=tdir / "runs",
                program=DockingProgram.VINA,
                selected_engines=[DockingProgram.VINA, DockingProgram.SMINA],
            )
            create_project_dirs(proj, rename_existing=False)
            win.project = proj
            win._sync_all_steps_from_project()

            # Load target and restrict to Chain A
            win.step3_receptor.load_receptor_path(pdb_path, is_offtarget=False)
            win.step3_receptor._select_chain_a_only()
            self.assertEqual(proj.target.selected_chains, ["A"])

            # Verify Step 6 hetero combo excludes Chain B ligand and uses proper CHAIN:RESNAME:RESSEQ keys
            win.go_to_step(5)
            het_keys = [
                win.step6_pocket.hetero_combo.itemData(i)
                for i in range(win.step6_pocket.hetero_combo.count())
            ]
            self.assertIn("A:LIG:201", het_keys)
            self.assertIn("A:DRG:202", het_keys)
            self.assertNotIn("B:OTH:301", het_keys)

            # Choose A:DRG:202 in Step 3 via its Redock Co-Crystal button
            drg_item = next(h for h in win.step3_receptor._ligand_items if h.selection == "A:DRG:202")
            win.step3_receptor._extract_as_reference(drg_item)
            self.assertEqual(proj.reference_ligand_selection, "A:DRG:202")
            self.assertEqual(win.step6_pocket.selected_hetero_selection(), "A:DRG:202")
            self.assertEqual(win.step6_pocket._current_mode(), BoxMode.HETERO)
            self.assertAlmostEqual(win.step6_pocket.cx.value(), 30.35, delta=0.5)
            self.assertAlmostEqual(win.step6_pocket.cy.value(), 30.0, delta=0.5)
            self.assertAlmostEqual(win.step6_pocket.cz.value(), 30.0, delta=0.5)

            # Navigating away and back to Step 6 must preserve A:DRG:202 (never reset to index 0)
            win.go_to_step(3)
            win.go_to_step(5)
            self.assertEqual(win.step6_pocket.selected_hetero_selection(), "A:DRG:202")

            # Compute boxes must use A:DRG:202 center around (30, 30, 30)
            win.step6_pocket.compute_boxes()
            self.assertEqual(proj.target_box.mode, BoxMode.HETERO)
            self.assertEqual(proj.target_box.selection, "A:DRG:202")
            self.assertAlmostEqual(proj.target_box.center[0], 30.35, delta=0.5)

            # Save/load round-trip preserves reference_ligand_selection
            save_project(proj)
            reloaded = load_project(proj.manifest_path)
            self.assertEqual(reloaded.reference_ligand_selection, "A:DRG:202")

            # Extract A:LIG:201 and set as WRONG initial reference; add a pose matching A:DRG:202 (8 atoms)
            # and a pose matching A:LIG:201 (12 atoms) with stale ref_rmsd
            lig_info = StructureInfo(pdb_path)
            wrong_ref = proj.receptors_dir / "wrong_lig.pdb"
            drg_pose_pdb = proj.results_dir / "drg_pose.pdb"
            lig_info.extract_het_ligand("A:LIG:201", wrong_ref)
            lig_info.extract_het_ligand("A:DRG:202", drg_pose_pdb)
            proj.reference_ligand = wrong_ref
            proj.reference_ligand_selection = "A:LIG:201"

            p_main = PoseResult(pose_id=1, affinity_kcal=-8.0, pdb_path=drg_pose_pdb, ref_rmsd=9.99, engine="AutoDock Vina")
            p_smina = PoseResult(pose_id=1, affinity_kcal=-7.8, pdb_path=drg_pose_pdb, ref_rmsd=8.88, engine="Smina")
            p_mismatch = PoseResult(pose_id=2, affinity_kcal=-7.0, pdb_path=wrong_ref, ref_rmsd=7.77, engine="AutoDock Vina")
            proj.ligands = [
                LigandItem(
                    id="lig_0001",
                    name="drg_test",
                    source_path=drg_pose_pdb,
                    format="pdb",
                    status=LigandStatus.COMPLETED,
                    target_poses=[p_main, p_mismatch],
                    engine_poses={"AutoDock Vina": [p_main, p_mismatch], "Smina": [p_smina]},
                )
            ]

            def _fake_get_item(_parent, _title, _label, items, current, _editable):
                # Must prompt and include A:DRG:202; user selects A:DRG:202
                chosen = next(it for it in items if "A:DRG:202" in it)
                return chosen, True

            with patch("carbondock.gui.main_window.QInputDialog.getItem", side_effect=_fake_get_item) as mock_item, \
                 patch("carbondock.gui.main_window.QMessageBox.information") as mock_info:
                win._compute_redock_rmsd()
                self.assertTrue(mock_item.called)
                self.assertTrue(mock_info.called)
                info_msg = mock_info.call_args[0][2]
                self.assertIn("A:DRG:202", info_msg)

            self.assertEqual(proj.reference_ligand_selection, "A:DRG:202")
            self.assertAlmostEqual(p_main.ref_rmsd or 0.0, 0.0, places=3)
            self.assertAlmostEqual(p_smina.ref_rmsd or 0.0, 0.0, places=3)
            # Non-matching pose must have stale RMSD cleared to None
            self.assertIsNone(p_mismatch.ref_rmsd)

            win.close()
            win.deleteLater()
            app.processEvents()

    def test_results_pose_order_rmsd_display_and_settings_roundtrip(self) -> None:
        from PySide6.QtWidgets import QApplication
        from carbondock.core.models import LigandItem, LigandStatus, PoseResult, Project, Receptor
        from carbondock.gui.results.results_panel import ResultsTab
        from carbondock.gui.dialogs.settings_panel import SettingsTab

        _app = QApplication.instance() or QApplication([])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="PoseOrderRmsdTest",
                location=root,
                target=Receptor(name="1m17", source_path=root / "1m17.pdb"),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="AQ4",
                    source_path=root / "aq4.pdb",
                    format="pdb",
                    status=LigandStatus.COMPLETED,
                    target_poses=[
                        PoseResult(pose_id=3, affinity_kcal=-8.1, ref_rmsd=1.50),
                        PoseResult(pose_id=1, affinity_kcal=-9.2, ref_rmsd=5.00),
                        PoseResult(pose_id=2, affinity_kcal=-8.7, ref_rmsd=3.40),
                    ],
                )
            )
            tab = ResultsTab()
            try:
                tab.set_project(proj)
                pose_ids = [tab.poses_table.item(r, 0).text() for r in range(tab.poses_table.rowCount())]
                self.assertEqual(pose_ids, ["1", "2", "3"])

                headers = [tab.ranking_table.horizontalHeaderItem(c).text() for c in range(tab.ranking_table.columnCount())]
                rmsd_col = headers.index("Ref RMSD (A)")
                cell = tab.ranking_table.item(0, rmsd_col)
                self.assertIn("5.00", cell.text())
                self.assertIn("min 1.50", cell.text())
                self.assertIn("pose (#1)", cell.toolTip())
                self.assertIn("pose (#3)", cell.toolTip())
            finally:
                tab.close()

            cfg = CarbonDockConfig()
            cfg.project.default_ph = 6.8
            cfg.project.default_mode = "offtarget"
            cfg.project.rename_on_collision = False
            cfg.project.default_directory = str(root)
            cfg.box.default_pocket_backend = "consensus"
            cfg.box.spacing_autodock = 0.5
            cfg.box.default_box_size = 26.0
            cfg.medchem_filter.max_mw = 450.0
            cfg.medchem_filter.exclude_pains = True
            cfg.medchem_filter.min_qed = 0.4
            cfg.protonation.program = "dimorphite_dl"

            st = SettingsTab(config=cfg)
            try:
                out_cfg = st.current_config()
                roundtrip = CarbonDockConfig.from_dict(out_cfg.to_dict())
                self.assertAlmostEqual(roundtrip.project.default_ph, 6.8)
                self.assertEqual(roundtrip.project.default_mode, "offtarget")
                self.assertFalse(roundtrip.project.rename_on_collision)
                self.assertEqual(roundtrip.project.default_directory, str(root))
                self.assertEqual(roundtrip.box.default_pocket_backend, "consensus")
                self.assertAlmostEqual(roundtrip.box.spacing_autodock, 0.5)
                self.assertAlmostEqual(roundtrip.box.default_box_size, 26.0)
                self.assertAlmostEqual(roundtrip.medchem_filter.max_mw, 450.0)
                self.assertTrue(roundtrip.medchem_filter.exclude_pains)
                self.assertAlmostEqual(roundtrip.medchem_filter.min_qed, 0.4)
                self.assertEqual(roundtrip.protonation.program, "dimorphite_dl")
            finally:
                st.close()

    def test_ad4_missing_autogrid_settings_sidebar_and_env_tabs(self) -> None:
        import threading
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.main_window import _EnvironmentTab, _InstallProgressDialog
        from carbondock.gui.dialogs.settings_panel import SettingsTab
        from carbondock.gui.steps.step2_engines import EnginesStepWidget

        _app = QApplication.instance() or QApplication([])

        # Bioconda plan installs BOTH autodock and autogrid
        ad4_plan = build_install_plan("autodock4", platform_name="linux")
        self.assertIn("autodock", ad4_plan.command)
        self.assertIn("autogrid", ad4_plan.command)

        # AD4 badge reports missing autogrid4 explicitly
        fake_reg = ToolRegistry(overrides={"autodock4": Path("/usr/bin/autodock4")})
        with patch.object(ToolRegistry, "find_executable", side_effect=lambda n: Path("/usr/bin/autodock4") if n == "autodock4" else None), \
             patch.object(ToolRegistry, "resolve_tool", return_value=Path("/data/AD4Zn.dat")):
            step2 = EnginesStepWidget(CarbonDockConfig(), fake_reg)
            try:
                step2.refresh_availability(fake_reg)
                self.assertEqual(step2._pills[DockingProgram.AD4].text(), "Missing autogrid4")
                self.assertIn("autogrid4", step2._pills[DockingProgram.AD4].toolTip())
                self.assertEqual(step2._pills[DockingProgram.AD4ZN].text(), "Missing autogrid4")
                self.assertIn("Found: autodock4, AD4Zn.dat", step2._pills[DockingProgram.AD4ZN].toolTip())
            finally:
                step2.close()

        # Settings sidebar has 8 categories synced with QStackedWidget & optimized defaults
        default_cfg = CarbonDockConfig()
        st = SettingsTab(config=default_cfg)
        try:
            self.assertEqual(st.category_list.count(), 8)
            self.assertEqual(st.pages_stack.count(), 8)
            for idx in range(8):
                st.category_list.setCurrentRow(idx)
                self.assertEqual(st.pages_stack.currentIndex(), idx)
            self.assertEqual(st.vina_exh.value(), 8)
            self.assertEqual(st.smina_exh.value(), 8)
            self.assertEqual(st.gnina_exh.value(), 8)
            self.assertEqual(st.ad4_runs.value(), 20)
            self.assertEqual(st.ad4_seed.value(), 42)
            self.assertEqual(st.prot_prog.currentText(), "auto")
        finally:
            st.close()

        # Environment tab has 3 tabs and install progress dialog updates cleanly
        env_tab = _EnvironmentTab(CarbonDockConfig(), ToolRegistry())
        try:
            titles = [env_tab.env_tabs.tabText(i) for i in range(env_tab.env_tabs.count())]
            self.assertEqual(titles, ["Conda / Binaries", "Python (pip)", "Plugins"])
            self.assertGreater(env_tab.conda_table.rowCount(), 0)
            self.assertGreater(env_tab.pip_table.rowCount(), 0)
            self.assertGreater(env_tab.plugins_table.rowCount(), 0)
        finally:
            env_tab.close()

        dlg = _InstallProgressDialog("TestPkg", "pip", threading.Event())
        try:
            dlg.append_line("Downloading...")
            dlg.mark_finished(True, "Done.")
            self.assertEqual(dlg.status_lbl.text(), "Completed")
            self.assertEqual(dlg.action_btn.text(), "Close")
            self.assertIn("Downloading...", dlg.log_view.toPlainText())
        finally:
            dlg.close()

    def test_results_evidence_and_repro_gui_controls(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.results.results_panel import ResultsTab
        from carbondock.gui.steps.step3_receptor import ReceptorStepWidget
        from carbondock.gui.steps.step7_run import RunDockingStepWidget

        _app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()

        s3 = ReceptorStepWidget(cfg)
        s7 = RunDockingStepWidget(cfg)
        rt = ResultsTab(config=cfg)
        try:
            self.assertTrue(hasattr(s3, "repair_btn"))
            self.assertTrue(s7.use_cache_cb.isChecked())
            self.assertTrue(hasattr(rt, "repro_bundle_btn"))
            self.assertTrue(hasattr(rt, "redock_gate_badge"))
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                proj = Project(
                    name="GuiAudit",
                    location=root,
                    reference_ligand=root / "ref.pdb",
                    target=Receptor(name="rec", source_path=root / "rec.pdb"),
                )
                proj.add_ligand(
                    LigandItem(
                        id="lig_0001",
                        name="A1",
                        source_path=root / "a.pdb",
                        format="pdb",
                        status=LigandStatus.COMPLETED,
                        target_poses=[
                            PoseResult(
                                pose_id=1,
                                affinity_kcal=-8.4,
                                ref_rmsd=1.35,
                                bond_order_preserved=True,
                                audit={"status": "Evidence Consistent"},
                            )
                        ],
                    )
                )
                rt.set_project(proj)
                self.assertIn("PASS", rt.redock_gate_badge.text())
                headers = [rt.ranking_table.horizontalHeaderItem(c).text() for c in range(rt.ranking_table.columnCount())]
                self.assertIn("Pose Audit", headers)
                audit_col = headers.index("Pose Audit")
                self.assertEqual(rt.ranking_table.item(0, audit_col).text(), "Evidence Consistent")
        finally:
            s3.close()
            s7.close()
            rt.close()

    def test_environment_pdbfixer_install_now_and_export_dialog(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.core.paths import ToolRegistry
        from carbondock.gui.main_window import _EnvironmentTab
        from carbondock.gui.results.results_panel import _ExportOptionsDialog
        from carbondock.gui.steps.step3_receptor import ReceptorStepWidget

        _app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        tools = ToolRegistry.from_config(cfg)

        env = _EnvironmentTab(cfg, tools)
        try:
            plugin_names = [
                env.plugins_table.item(r, 1).text()
                for r in range(env.plugins_table.rowCount())
                if env.plugins_table.item(r, 1) is not None
            ]
            self.assertIn("pdbfixer", plugin_names)
        finally:
            env.close()

        dlg = _ExportOptionsDialog(None, has_xlsx=True, has_reports=True)
        try:
            opts = dlg.selected_options()
            self.assertTrue(opts["xlsx"])
            self.assertTrue(opts["html"])
            self.assertTrue(opts["svg"])
            self.assertTrue(opts["citations"])
            self.assertFalse(opts["csv"])
        finally:
            dlg.close()

        s3 = ReceptorStepWidget(cfg)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                rec_file = Path(tmp) / "rec.pdb"
                rec_file.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
                proj = Project(
                    name="PopupTest",
                    location=Path(tmp),
                    target=Receptor(name="rec", source_path=rec_file),
                )
                s3.set_project(proj)
                emitted: list[str] = []
                s3.install_component_requested.connect(emitted.append)

                class FakeMsgBox:
                    class Icon:
                        Information = 1

                    class ButtonRole:
                        AcceptRole = 0

                    class StandardButton:
                        Cancel = 0

                    def __init__(self, _parent=None) -> None:
                        self._buttons: list[object] = []

                    def setIcon(self, _icon) -> None:
                        pass

                    def setWindowTitle(self, _title) -> None:
                        pass

                    def setText(self, _text) -> None:
                        pass

                    def addButton(self, label, _role=None):
                        btn = object() if isinstance(label, int) else label
                        self._buttons.append(btn)
                        return btn

                    def exec(self) -> int:
                        return 0

                    def clickedButton(self):
                        return self._buttons[0]

                with patch("carbondock.gui.steps.step3_receptor.has_pdbfixer", return_value=False), \
                     patch("carbondock.gui.steps.step3_receptor.QMessageBox", FakeMsgBox):
                    s3._repair_target_receptor()
                self.assertEqual(emitted, ["pdbfixer"])
        finally:
            s3.close()

        import threading
        from carbondock.gui.main_window import _InstallProgressDialog

        dlg_prog = _InstallProgressDialog("P2Rank", "github_release", threading.Event())
        try:
            dlg_prog.append_line("Downloading: 50.0 / 100.0 MB (50%)")
            self.assertEqual(dlg_prog.progress_bar.maximum(), 100)
            self.assertEqual(dlg_prog.progress_bar.value(), 50)
            dlg_prog.append_line("Extracting archive...")
            self.assertEqual(dlg_prog.progress_bar.maximum(), 0)
        finally:
            dlg_prog.close()

    def test_pocket_proximity_receptor_health_and_step3_gui(self) -> None:
        from carbondock.chemistry.structure import StructureInfo

        def _atom_line(rec: str, serial: int, name: str, res: str, ch: str, seq: int, x: float, y: float, z: float, elem: str) -> str:
            return (
                f"{rec:<6}{serial:>5d}  {name:<3} {res:>3} {ch}{seq:>4d}    "
                f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2}  \n"
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Truncated LYS (missing CG, CD, CE, NZ) at x=4.0 (4 A from site at x=0.0)
            near_pdb = root / "near_missing.pdb"
            near_pdb.write_text(
                _atom_line("ATOM", 1, "N", "LYS", "A", 10, 4.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "LYS", "A", 10, 4.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "LYS", "A", 10, 5.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "LYS", "A", 10, 5.5, 0.0, 0.0, "O")
                + _atom_line("ATOM", 5, "CB", "LYS", "A", 10, 4.5, 1.2, 0.0, "C")
                + _atom_line("HETATM", 6, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
                + "END\n",
                encoding="utf-8",
            )
            near_info = StructureInfo(near_pdb)
            near_health = near_info.inspect_health(site_coords=[(0.0, 0.0, 0.0)])
            self.assertTrue(near_health.site_reference_used)
            self.assertTrue(near_health.missing_sidechain_atoms)
            self.assertTrue(near_health.pocket_issues)
            self.assertEqual(near_health.repair_recommendation, "recommended")
            self.assertTrue(any("repair recommended" in w.lower() for w in near_health.warnings))

            # Receptor prep helper exposes proximity keys
            diag = inspect_missing_receptor_features(near_pdb, site_coords=[(0.0, 0.0, 0.0)])
            self.assertEqual(diag["repair_recommendation"], "recommended")
            self.assertTrue(diag["pocket_issues"])
            self.assertTrue(diag["missing_sidechain_atoms"])

            # Without site_coords: site_reference_used is False and warnings are preserved
            no_site_health = near_info.inspect_health()
            self.assertFalse(no_site_health.site_reference_used)
            self.assertEqual(no_site_health.repair_recommendation, "optional")
            self.assertTrue(no_site_health.missing_sidechain_atoms)
            self.assertTrue(no_site_health.warnings)

            # Truncated LYS + chain break 25 A away from site at x=0.0
            distal_pdb = root / "distal_missing.pdb"
            distal_pdb.write_text(
                _atom_line("ATOM", 1, "N", "LYS", "A", 10, 25.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "LYS", "A", 10, 25.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "LYS", "A", 10, 26.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "LYS", "A", 10, 26.5, 0.0, 0.0, "O")
                + _atom_line("ATOM", 5, "CB", "LYS", "A", 10, 25.5, 1.2, 0.0, "C")
                + _atom_line("ATOM", 6, "N", "ALA", "A", 20, 30.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 7, "CA", "ALA", "A", 20, 30.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 8, "C", "ALA", "A", 20, 31.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 9, "O", "ALA", "A", 20, 31.5, 0.0, 0.0, "O")
                + _atom_line("HETATM", 10, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
                + "END\n",
                encoding="utf-8",
            )
            distal_health = StructureInfo(distal_pdb).inspect_health(site_coords=[(0.0, 0.0, 0.0)])
            self.assertEqual(distal_health.pocket_issues, [])
            self.assertTrue(distal_health.distal_issues)
            self.assertEqual(distal_health.repair_recommendation, "not_needed")
            self.assertTrue(any("safe to ignore" in w.lower() for w in distal_health.warnings))

            if importlib.util.find_spec("PySide6") is not None:
                os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
                from PySide6.QtWidgets import QApplication
                from carbondock.gui.steps.step3_receptor import ReceptorStepWidget

                _app = QApplication.instance() or QApplication([])
                cfg = CarbonDockConfig()
                s3 = ReceptorStepWidget(cfg)
                try:
                    proj = Project(name="HealthGui", location=root)
                    s3.set_project(proj)
                    s3.load_receptor_path(near_pdb, is_offtarget=False)
                    self.assertIn("Recommended", s3.repair_btn.text())
                    self.assertIn("Repair Recommended", s3.health_text_lbl.text())

                    s3.load_receptor_path(distal_pdb, is_offtarget=False)
                    self.assertEqual(s3.repair_btn.text(), "Repair Missing Atoms (PDBFixer)...")
                    self.assertIn("Safe to Ignore", s3.health_text_lbl.text())
                finally:
                    s3.close()

if __name__ == "__main__":
    unittest.main()


def test_qtbot_startup_environment_dialog(qtbot) -> None:
    """Verify 4-tab StartupEnvironmentDialog tiers required, recommended, optional, and all tools."""
    from carbondock.gui.dialogs.startup_check_dialog import StartupEnvironmentDialog, inspect_startup_components

    cfg, tools = CarbonDockConfig(), ToolRegistry()
    data = inspect_startup_components(cfg, tools)
    assert len(data["required"]) >= 9 and len(data["recommended"]) >= 6 and len(data["optional"]) >= 4
    assert len(data["all"]) == len(data["required"]) + len(data["recommended"]) + len(data["optional"])
    rec_keys = {item["key"] for item in data["recommended"]}
    opt_keys = {item["key"] for item in data["optional"]}
    assert {"gnina", "smina", "autodock4", "autogrid4", "posebusters", "spyrmsd", "pdbfixer", "fpocket"}.issubset(rec_keys)
    assert rec_keys.isdisjoint(opt_keys) and {"prolif", "admet-ai", "p2rank", "pymol"}.issubset(opt_keys)
    dlg = StartupEnvironmentDialog(cfg, tools)
    qtbot.addWidget(dlg)
    try:
        assert dlg.tabs.count() == 4 and dlg.required_table.rowCount() == len(data["required"])
        assert dlg.recommended_table.rowCount() == len(data["recommended"])
        assert dlg.optional_table.rowCount() == len(data["optional"]) and dlg.all_table.rowCount() == len(data["all"])
        dlg.search_edit.setText("gnina")
        assert sum(not dlg.all_table.isRowHidden(r) for r in range(dlg.all_table.rowCount())) == 1
        dlg.search_edit.clear()
        dlg.show_again_cb.setChecked(False)
        with patch.object(cfg, "save") as mock_save:
            dlg.accept()
        assert cfg.ui.first_run_check_done is True and mock_save.call_count == 1
    finally:
        dlg.close()
        dlg.deleteLater()


def test_mainwindow_startup_does_not_eagerly_import_prolif_or_mdanalysis() -> None:
    """Ensure MainWindow startup probes optional tools via find_spec without importing prolif/MDAnalysis."""
    import subprocess
    import sys

    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env.pop("PYTEST_CURRENT_TEST", None)
    code = (
        "import sys\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from carbondock.core.config import CarbonDockConfig\n"
        "from carbondock.gui.main_window import MainWindow\n"
        "app = QApplication([])\n"
        "w = MainWindow(config=CarbonDockConfig())\n"
        "w.close()\n"
        "assert 'prolif' not in sys.modules, 'prolif was eagerly imported at startup'\n"
        "assert 'MDAnalysis' not in sys.modules, 'MDAnalysis was eagerly imported at startup'\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"Startup probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "MDAnalysis.topology.tables" not in proc.stderr, proc.stderr

