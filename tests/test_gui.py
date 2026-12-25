import ast
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
GUI_DIR = REPO_ROOT / "src" / "carbondock" / "gui"


class TestGui(unittest.TestCase):
    def test_all_gui_modules_compile_without_legacy_qt_or_chdir(self) -> None:
        gui_files = sorted(GUI_DIR.rglob("*.py"))
        self.assertGreaterEqual(len(gui_files), 15)
        for py_file in gui_files:
            source = py_file.read_text(encoding="utf-8")
            ast.parse(source, filename=str(py_file))
            compile(source, str(py_file), "exec")
            self.assertNotIn("PyQt4", source, f"Legacy PyQt4 reference in {py_file}")
            self.assertNotIn("QString", source, f"Legacy QString reference in {py_file}")
            self.assertNotIn("os.chdir", source, f"Unsafe os.chdir in {py_file}")

    def test_entry_point_handles_missing_or_present_pyside6(self) -> None:
        has_pyside6 = importlib.util.find_spec("PySide6") is not None
        if not has_pyside6:
            env = dict(os.environ)
            env["PYTHONPATH"] = str(REPO_ROOT / "src")
            proc = subprocess.run(
                [sys.executable, "-m", "carbondock"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("PySide6 is not installed", proc.stderr)

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_main_window_offscreen_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.icons import svg_icon
        from carbondock.gui.main_window import MainWindow, _AboutDialog
        from carbondock.gui.theme import build_stylesheet, load_app_icon

        app = QApplication.instance() or QApplication([])
        self.assertFalse(load_app_icon().isNull())
        light_qss = build_stylesheet("light")
        dark_qss = build_stylesheet("dark")
        self.assertIn("QMainWindow", light_qss)
        self.assertIn("#0F172A", dark_qss)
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

            # Toggle theme live without persisting to user config
            win._apply_ui_theme("dark")
            self.assertEqual(win.top_header.theme_btn.text(), "Light")
            win._apply_ui_theme("light")
            self.assertEqual(win.top_header.theme_btn.text(), "Dark")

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
            app.processEvents()

    def test_icon_assets_and_ui_config_roundtrip(self) -> None:
        from carbondock.core.config import CarbonDockConfig

        icon_png = REPO_ROOT / "src" / "carbondock" / "data" / "carbondock_icon.png"
        icon_ico = REPO_ROOT / "src" / "carbondock" / "data" / "carbondock_icon.ico"
        self.assertTrue(icon_png.is_file())
        self.assertTrue(icon_ico.is_file())

        # Config dict without "ui" defaults cleanly
        default_cfg = CarbonDockConfig.from_dict({})
        self.assertEqual(default_cfg.ui.theme, "light")
        self.assertEqual(default_cfg.ui.recent_projects, [])

        default_cfg.ui.theme = "dark"
        default_cfg.add_recent_project("/tmp/proj_a/project.carbondock.json")
        default_cfg.add_recent_project("/tmp/proj_b/project.carbondock.json")
        default_cfg.add_recent_project("/tmp/proj_a/project.carbondock.json")
        restored = CarbonDockConfig.from_dict(default_cfg.to_dict())
        self.assertEqual(restored.ui.theme, "dark")
        self.assertEqual(len(restored.ui.recent_projects), 2)
        self.assertTrue(Path(restored.ui.recent_projects[0]).as_posix().endswith("proj_a/project.carbondock.json"))

    def test_pyinstaller_includes_platform_icons(self) -> None:
        import importlib.util as ilu

        spec = ilu.spec_from_file_location("build_pyinstaller", REPO_ROOT / "packaging" / "build_pyinstaller.py")
        assert spec and spec.loader
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)

        win_cmd = " ".join(mod.build_pyinstaller_command(platform_tag="win", repo_root=REPO_ROOT))
        linux_cmd = " ".join(mod.build_pyinstaller_command(platform_tag="linux", repo_root=REPO_ROOT))
        self.assertIn("carbondock_icon.ico", win_cmd)
        self.assertIn("carbondock_icon.png", win_cmd)
        self.assertIn("--icon=", win_cmd)
        self.assertIn("carbondock_icon.png", linux_cmd)

    @unittest.skipUnless(
        importlib.util.find_spec("PySide6") is not None and importlib.util.find_spec("rdkit") is not None,
        "PySide6 and RDKit required",
    )
    def test_mol_preview_perceives_aromatic_bonds_from_pdb(self) -> None:
        from carbondock.core.models import LigandItem
        from carbondock.gui.mol_preview import _load_rdkit_mol, _render_mol_png

        lig_pdb = REPO_ROOT / "Doc" / "Tutorials" / "I_Simple_Docking" / "2.Box_Hetero" / "2.1.re-Docking" / "ligand.pdb"
        if not lig_pdb.is_file():
            self.skipTest("Tutorial ligand.pdb not present")

        lig = LigandItem(id="lig_0001", name="4uwh_ligand", source_path=lig_pdb, format="pdb")
        mol = _load_rdkit_mol(lig)
        self.assertIsNotNone(mol)
        self.assertTrue(any(a.GetIsAromatic() for a in mol.GetAtoms()), f"Expected aromatic atoms in {lig_pdb.name}")
        png_light = _render_mol_png(mol, 400, 300, dark=False)
        png_dark = _render_mol_png(mol, 400, 300, dark=True)
        self.assertTrue(png_light and png_light.startswith(b"\x89PNG"))
        self.assertTrue(png_dark and png_dark.startswith(b"\x89PNG"))

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.mol_preview import _LigandImageDialog
        from carbondock.gui.theme import build_qpalette, build_stylesheet

        _app = QApplication.instance() or QApplication([])
        dark_pal = build_qpalette("dark")
        self.assertNotEqual(dark_pal.window().color().name(), "#ffffff")
        dark_qss = build_stylesheet("dark")
        self.assertIn("QTreeView", dark_qss)
        self.assertIn("QListView", dark_qss)
        self.assertIn("QFileDialog QToolButton", dark_qss)

        dlg = _LigandImageDialog(mol, "lig_0001 — test", "MW 400.0 • LogP 2.50", dark=True)
        try:
            self.assertFalse(dlg.img_label.pixmap().isNull())
        finally:
            dlg.close()

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_results_tab_collects_on_disk_plip_reports_for_svg_export(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import tempfile
        from PySide6.QtWidgets import QApplication
        from carbondock.analysis.analytics import export_ifp_heatmap_svg
        from carbondock.core.models import LigandItem, LigandStatus, PoseResult, Project, Receptor
        from carbondock.gui.results_tab import ResultsTab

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
                self.assertEqual(tab._reports_cache, {})
                found = tab._collect_all_plip_reports()
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0].ligand_name, "Alpha")
                svg_out = root / "ifp_heatmap.svg"
                export_ifp_heatmap_svg(found, svg_out)
                self.assertTrue(svg_out.is_file())
                self.assertIn("ASP112_A:hbond", svg_out.read_text(encoding="utf-8"))
            finally:
                tab.close()

    def test_table_sort_keys_and_ki_to_molar(self) -> None:
        from carbondock.gui.table_utils import ki_to_molar, make_sort_key

        self.assertIsNone(ki_to_molar(None, "nM"))
        self.assertLess(ki_to_molar(50.0, "nM"), ki_to_molar(1.0, "uM"))
        self.assertLess(ki_to_molar(500.0, "uM"), ki_to_molar(1.0, "mM"))
        self.assertLess(ki_to_molar(500.0, "mM"), ki_to_molar(1.0, "M"))

        affinities = [
            make_sort_key(-7.2, "-7.20"),
            make_sort_key(-11.68, "-11.68"),
            make_sort_key(None, "-"),
            make_sort_key(-9.5, "-9.50"),
        ]
        self.assertEqual(
            [k[1] if k[0] == 0 else None for k in sorted(affinities)],
            [-11.68, -9.5, -7.2, None],
        )

        residues = [
            make_sort_key((1044, "ASP"), "ASP1044"),
            make_sort_key((868, "GLU"), "GLU868"),
            make_sort_key((919, "CYS"), "CYS919"),
        ]
        self.assertEqual([int(k[1]) for k in sorted(residues)], [868, 919, 1044])

        mixed = [
            make_sort_key(None, "-"),
            make_sort_key(10, "10"),
            make_sort_key("alpha", "alpha"),
            make_sort_key(2, "2"),
        ]
        sorted_mixed = sorted(mixed)
        self.assertEqual(sorted_mixed[0], (0, 2.0, ""))
        self.assertEqual(sorted_mixed[1], (0, 10.0, ""))
        self.assertEqual(sorted_mixed[2], (1, 0.0, "alpha"))
        self.assertEqual(sorted_mixed[3], (2, 0.0, ""))

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_step6_cocrystal_selection_and_redock_rmsd(self) -> None:
        import tempfile
        from unittest.mock import patch

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.chemistry.structure import StructureInfo
        from carbondock.core.models import (
            BoxMode,
            DockingProgram,
            LigandItem,
            LigandStatus,
            PoseResult,
            Project,
        )
        from carbondock.core.project_io import create_project_dirs, load_project, save_project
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
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
