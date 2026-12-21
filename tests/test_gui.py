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
        gui_files = sorted(GUI_DIR.glob("*.py"))
        self.assertGreaterEqual(len(gui_files), 9)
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
            self.assertEqual(win.tabs.count(), 7)
            self.assertEqual(win.workflow_tabs.count(), 3)
            self.assertIsNotNone(win.log_dock)
            self.assertIn("CarbonDock", win.windowTitle())
            self.assertFalse(win.windowIcon().isNull())

            # Toggle theme live without persisting to user config
            win._apply_ui_theme("dark")
            self.assertEqual(win.theme_btn.text(), "Light")
            win._apply_ui_theme("light")
            self.assertEqual(win.theme_btn.text(), "Dark")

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
        self.assertTrue(restored.ui.recent_projects[0].endswith("proj_a/project.carbondock.json"))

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


if __name__ == "__main__":
    unittest.main()
