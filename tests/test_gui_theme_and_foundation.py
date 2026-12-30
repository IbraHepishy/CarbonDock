"""GUI foundation tests: theme tokens, IBM Plex fonts, ThemedIconEngine, SelectionStore, 3Dmol.js bundle, and worker safety."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication
from carbondock.core.config import CarbonDockConfig
from carbondock.gui.theme.icons import _KEEP_COLOR, ThemedIconEngine, themed_icon
from carbondock.gui.controllers.selection_store import SelectionStore
from carbondock.gui.theme import (
    PALETTES,
    apply_theme,
    build_stylesheet,
    get_palette,
    register_bundled_fonts,
)
from carbondock.gui.viewers.viewer_3d import build_3dmol_html
import importlib.util
import subprocess
import tempfile
from carbondock.core.models import (
    LigandItem,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.installer import INSTALLABLE_KEYS, build_install_plan
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandStatus,
)
from carbondock.core.paths import ToolRegistry

REPO_ROOT = Path(__file__).resolve().parents[1]

FONTS_DIR = REPO_ROOT / "src" / "carbondock" / "data" / "fonts"

def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app  # type: ignore[return-value]

GUI_DIR = REPO_ROOT / "src" / "carbondock" / "gui"

def _atom_line(rec: str, serial: int, name: str, res: str, ch: str, seq: int, x: float, y: float, z: float, elem: str) -> str:
    return (
        f"{rec:<6}{serial:>5d}  {name:<3} {res:>3} {ch}{seq:>4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2}  \n"
    )

class TestGuiThemeAndFoundation(unittest.TestCase):
    def test_bundled_ibm_plex_fonts_and_metadata(self) -> None:
        expected = [
            "IBMPlexSans-Regular.ttf",
            "IBMPlexSans-Medium.ttf",
            "IBMPlexSans-SemiBold.ttf",
            "IBMPlexSans-Bold.ttf",
            "IBMPlexMono-Regular.ttf",
            "IBMPlexMono-Medium.ttf",
        ]
        for fname in expected:
            fpath = FONTS_DIR / fname
            self.assertTrue(fpath.is_file(), f"Missing font file: {fpath}")
            data = fpath.read_bytes()
            self.assertGreater(len(data), 20_000, f"Font unexpectedly small: {fname}")
            self.assertIn(data[:4], (b"\x00\x01\x00\x00", b"OTTO"), f"Invalid TTF/OTF magic: {fname}")

        pyproject_txt = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('"data/fonts/*"', pyproject_txt)

        lic_txt = (REPO_ROOT / "Doc" / "LICENCES" / "README.txt").read_text(encoding="utf-8")
        self.assertIn("IBM Plex Sans", lic_txt)
        self.assertIn("IBM Plex Mono", lic_txt)
        self.assertIn("SIL Open Font License 1.1", lic_txt)

    def test_theme_pine_emerald_tokens_fonts_and_qss_selectors(self) -> None:
        light = get_palette("light")
        dark = get_palette("dark")
        self.assertEqual(light["primary"], "#167E73")
        self.assertEqual(light["primary_deep"], "#154D47")
        self.assertEqual(light["window_bg"], "#F1F4F7")
        self.assertEqual(dark["primary"], "#26B8A8")
        self.assertEqual(dark["window_bg"], "#111315")
        self.assertEqual(dark["surface_bg"], "#16191C")
        self.assertEqual(dark["viewport_bg"], "#0F1419")

        for mode in ("light", "dark"):
            for legacy_key in ("hero_start", "hero_end", "hero_text", "hero_muted", "hero_pill_bg", "hero_pill_fg"):
                self.assertIn(legacy_key, PALETTES[mode])

        qss = build_stylesheet("light")
        self.assertIn('"IBM Plex Sans"', qss)
        self.assertIn('"IBM Plex Mono"', qss)
        for sel in (
            '[mono="true"]',
            '[role="mono"]',
            '[surface="card"]',
            '[surface="subtle"]',
            '[surface="footer_strip"]',
            '[mode_segment="true"]',
            '[log_chip="true"]',
            '[inspector_header="true"]',
        ):
            self.assertIn(sel, qss, f"Missing semantic selector: {sel}")

        app = _ensure_qapp()
        families = register_bundled_fonts()
        self.assertTrue(any("IBM Plex Sans" in f for f in families), f"Loaded fonts: {families}")
        self.assertTrue(any("IBM Plex Mono" in f for f in families), f"Loaded fonts: {families}")
        self.assertEqual(register_bundled_fonts(), families)
        self.assertEqual(apply_theme(app, "dark"), "dark")
        self.assertEqual(apply_theme(app, "light"), "light")

    def test_themed_icon_engine_and_keep_color_bypass(self) -> None:
        _ensure_qapp()
        self.assertIn("carbondock_icon.png", _KEEP_COLOR)
        self.assertIn("carbondock_icon.ico", _KEEP_COLOR)
        self.assertIn("pymol.svg", _KEEP_COLOR)

        ico = themed_icon("vina", color_role=QPalette.ColorRole.ButtonText)
        self.assertIsInstance(ico, QIcon)
        pm_norm = ico.pixmap(QSize(24, 24), QIcon.Mode.Normal, QIcon.State.Off)
        pm_dis = ico.pixmap(QSize(24, 24), QIcon.Mode.Disabled, QIcon.State.Off)
        self.assertFalse(pm_norm.isNull())
        self.assertFalse(pm_dis.isNull())

        eng = ThemedIconEngine("home")
        cloned = eng.clone()
        self.assertIsInstance(cloned, ThemedIconEngine)

        brand_path = REPO_ROOT / "src" / "carbondock" / "data" / "carbondock_icon.png"
        brand_eng = ThemedIconEngine(asset_path=brand_path)
        self.assertTrue(brand_eng._keep_original_color())
        brand_pm = brand_eng.pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.Off)
        self.assertFalse(brand_pm.isNull())

        # Disabled alpha check: max alpha of disabled icon pixmap should be <= normal max alpha
        img_n = pm_norm.toImage()
        img_d = pm_dis.toImage()
        max_n = max(QColor(img_n.pixelColor(x, y)).alpha() for x in range(img_n.width()) for y in range(img_n.height()))
        max_d = max(QColor(img_d.pixelColor(x, y)).alpha() for x in range(img_d.width()) for y in range(img_d.height()))
        self.assertGreater(max_n, 150)
        self.assertLess(max_d, max_n)

    def test_selection_store_idempotent_signals_and_main_window_attr(self) -> None:
        store = SelectionStore()
        events: list[tuple] = []
        store.ligand_changed.connect(lambda lid: events.append(("lig", lid)))
        store.pose_changed.connect(lambda lid, pid: events.append(("pose", lid, pid)))
        store.residue_changed.connect(lambda ch, resi, resn: events.append(("res", ch, resi, resn)))
        store.chain_changed.connect(lambda ch: events.append(("chain", ch)))
        store.pocket_changed.connect(lambda pk: events.append(("pocket", pk)))
        store.step_changed.connect(lambda st: events.append(("step", st)))
        store.cleared.connect(lambda: events.append(("cleared",)))

        store.set_ligand("LIG_1")
        store.set_ligand("LIG_1")
        store.set_pose("LIG_1", 2)
        store.set_pose("LIG_1", 2)
        store.set_pose("LIG_2", 1)
        store.set_residue("A", 855, "MET")
        store.set_residue("A", 855, "MET")
        store.set_chain("A")
        store.set_chain("A")
        store.set_pocket(1)
        store.set_pocket(1)
        store.set_step(5)
        store.set_step(5)
        store.clear()
        store.clear()

        self.assertEqual(
            events,
            [
                ("lig", "LIG_1"),
                ("pose", "LIG_1", 2),
                ("lig", "LIG_2"),
                ("pose", "LIG_2", 1),
                ("res", "A", 855, "MET"),
                ("chain", "A"),
                ("pocket", 1),
                ("step", 5),
                ("cleared",),
            ],
        )

    def test_no_visible_offline_ui_labels_and_dark_viewport_stage(self) -> None:
        html_dark = build_3dmol_html(dark=True, inline_js=False)
        self.assertIn("#0F1419", html_dark)
        self.assertNotIn("#0F172A", html_dark)

        for rel in ("viewers/viewer_3d.py", "results/results_panel.py", "shell/start_lobby.py"):
            fpath = REPO_ROOT / "src" / "carbondock" / "gui" / rel
            tree = ast.parse(fpath.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn_name = ""
                    if isinstance(node.func, ast.Name):
                        fn_name = node.func.id
                    elif isinstance(node.func, ast.Attribute):
                        fn_name = node.func.attr
                    if fn_name in {"QLabel", "QPushButton", "setText", "setToolTip", "setWindowTitle"}:
                        for arg in node.args:
                            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                                self.assertNotIn(
                                    "offline",
                                    arg.value.lower(),
                                    f"Visible 'offline' text in {rel}:{node.lineno}: {arg.value!r}",
                                )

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

    def test_molecule_2d_preview_perceives_aromatic_bonds_from_pdb(self) -> None:
        from carbondock.core.models import LigandItem
        from carbondock.gui.viewers.molecule_2d_preview import _load_rdkit_mol, _render_mol_png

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
        from carbondock.gui.viewers.molecule_2d_preview import _LigandImageDialog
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

    def test_table_sort_keys_and_ki_to_molar(self) -> None:
        from carbondock.gui.shell.table_utils import ki_to_molar, make_sort_key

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

    def test_ui_config_mode_roundtrip_and_default(self) -> None:
        cfg_default = CarbonDockConfig.from_dict({})
        self.assertEqual(cfg_default.ui.ui_mode, "basic")

        cfg = CarbonDockConfig()
        cfg.ui.ui_mode = "advanced"
        loaded = CarbonDockConfig.from_dict(cfg.to_dict())
        self.assertEqual(loaded.ui.ui_mode, "advanced")

    def test_3dmol_offline_bundle_and_step8_viewer_evidence_wiring(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.main_window import _EnvironmentTab
        from carbondock.gui.results.results_panel import ResultsTab
        from carbondock.gui.viewers.viewer_3d import build_3dmol_html, get_3dmol_js_path

        js_path = get_3dmol_js_path()
        self.assertTrue(js_path.is_file())
        self.assertGreater(js_path.stat().st_size, 100_000)
        js_txt = js_path.read_text(encoding="utf-8")
        self.assertIn("$3Dmol", js_txt)

        html = build_3dmol_html(dark=True)
        self.assertIn("cdLoadScene", html)
        self.assertIn("cdHighlightInteraction", html)
        self.assertNotIn("https://3dmol.org", html)
        self.assertNotIn("cdnjs.cloudflare.com", html)

        # Embedded QWebEngineView HTML stays compact using external local 3Dmol-min.js
        html_ext = build_3dmol_html(dark=False, inline_js=False)
        self.assertIn('<script src="3Dmol-min.js"></script>', html_ext)
        self.assertLess(len(html_ext), 20_000)

        _app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        rt = ResultsTab(config=cfg)
        env = _EnvironmentTab(cfg, ToolRegistry.from_config(cfg))
        try:
            self.assertTrue(hasattr(rt, "viewer_3d"))
            self.assertTrue(hasattr(rt, "evidence_panel"))
            tab_labels = [rt.inner_tabs.tabText(i) for i in range(rt.inner_tabs.count())]
            self.assertEqual(
                tab_labels,
                ["Docking && Poses", "ADMET && Developability", "SAR && MedChem", "Exports && Reproducibility"],
            )
            detail_labels = [rt.detail_tabs.tabText(i) for i in range(rt.detail_tabs.count())]
            self.assertTrue(any("Evidence" in t for t in detail_labels))
            self.assertFalse(rt.viewer_3d.isHidden())
            self.assertTrue(rt.toggle_3d_btn.isHidden())
            # Autopilot toggle hook shows/hides 3D viewer cleanly
            rt.set_3d_toggle_available(True)
            self.assertFalse(rt.toggle_3d_btn.isHidden())
            rt.set_3d_viewer_visible(False)
            self.assertTrue(rt.viewer_3d.isHidden())
            rt.set_3d_toggle_available(False)
            self.assertFalse(rt.viewer_3d.isHidden())
            self.assertNotIn("High-Confidence", rt.settings_panel.body_widget.findChildren(object).__repr__())

            plugin_names = [
                env.plugins_table.item(r, 1).text()
                for r in range(env.plugins_table.rowCount())
                if env.plugins_table.item(r, 1) is not None
            ]
            self.assertIn("prolif", plugin_names)

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                rec = root / "rec.pdb"
                rec.write_text(_atom_line("ATOM", 1, "CA", "ALA", "A", 1, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
                pose_p = root / "pose1.pdb"
                pose_p.write_text(_atom_line("HETATM", 1, "C1", "LIG", "Z", 1, 1.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
                proj = Project(
                    name="ViewerWire",
                    location=root,
                    selected_engines=[DockingProgram.VINA],
                    target=Receptor(name="rec", source_path=rec),
                )
                proj.add_ligand(
                    LigandItem(
                        id="lig_0001",
                        name="LigA",
                        source_path=pose_p,
                        format="pdb",
                        status=LigandStatus.COMPLETED,
                        descriptors=LigandDescriptors(mw=300.0, logp=2.0, qed=0.7),
                        target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.4, pdb_path=pose_p, bond_order_preserved=True)],
                    )
                )
                rt.set_project(proj)
                self.assertIn("LigA", rt.evidence_panel.heading_lbl.text())
                self.assertEqual(len(rt.evidence_panel._cards), 6)
                self.assertIn("LigA", rt.viewer_3d._last_title)

                rt.apply_theme("dark")
                self.assertEqual(rt.viewer_3d._theme, "dark")
                self.assertEqual(rt.evidence_panel._theme, "dark")
        finally:
            rt.close()
            env.close()

    def test_webengine_abi_import_error_falls_back_cleanly(self) -> None:
        from PySide6.QtWidgets import QApplication
        import carbondock.gui.viewers.viewer_3d as v3d

        _app = QApplication.instance() or QApplication([])
        orig_probed, orig_cls, orig_err = v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR
        try:
            v3d._WEBENGINE_PROBED = False
            v3d._WEBENGINE_CLS = None
            v3d._WEBENGINE_ERROR = ""
            with patch.dict("os.environ", {"QT_QPA_PLATFORM": "xcb"}), \
                 patch("builtins.__import__", side_effect=ImportError("/lib/x86_64-linux-gnu/libQt6Positioning.so.6: undefined symbol")):
                self.assertFalse(v3d.has_webengine())
            self.assertIn("libQt6Positioning", v3d.get_webengine_error())

            # Widget initializes cleanly onto fallback card without raising
            w = v3d.Embedded3DViewerWidget()
            try:
                self.assertIsNone(w.web_view)
                self.assertIsNotNone(w.fallback_card)
                self.assertTrue(hasattr(w, "browser_btn"))
            finally:
                w.close()
        finally:
            v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR = orig_probed, orig_cls, orig_err

        # build_3dmol_html embeds initial_payload cleanly for offline browser viewing
        html = v3d.build_3dmol_html(dark=False, initial_payload={"title": "TestScene", "pose": {"data": "END", "fmt": "pdb"}})
        self.assertIn('"TestScene"', html)
        self.assertNotIn("https://3dmol.org", html)

        # Installer plan for PySide6-WebEngine is supported (conda qt6-webengine in Conda, else pip)
        we_plan = build_install_plan("PySide6-WebEngine")
        self.assertTrue(we_plan.supported)
        self.assertIn("PySide6-WebEngine", INSTALLABLE_KEYS)

    def test_main_window_worker_tasks_have_no_widget_accesses(self) -> None:
        gui_dir = Path(__file__).resolve().parent.parent / "src" / "carbondock" / "gui"
        widget_names = (
            "step1_project",
            "step2_engines",
            "step3_receptor",
            "step4_ligands",
            "step5_prep",
            "step6_pocket",
            "step7_run",
            "results_tab",
            "basic_autopilot",
            "start_lobby",
            "top_header",
            "_build_engine_for",
            "build_engine_for",
        )
        forbidden = tuple(f"{pfx}.{name}" for pfx in ("self", "mw", "self._mw") for name in widget_names)
        checked: list[str] = []
        for fname in ("main_window.py", "controllers/execution_controller.py"):
            src = (gui_dir / fname).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in {"_dock_task", "_autopilot_task", "_prep_task"}:
                    checked.append(node.name)
                    seg = ast.get_source_segment(src, node) or ""
                    for token in forbidden:
                        self.assertNotIn(token, seg, f"Forbidden GUI access '{token}' inside {fname}:{node.name}")
        self.assertEqual(sorted(checked), ["_autopilot_task", "_dock_task", "_prep_task"])

if __name__ == "__main__":
    unittest.main()


def test_qtbot_selection_store_signal_and_activity_log_click(qtbot) -> None:
    """Exercise SelectionStore signal delivery and ActivityLogBar toggle via pytest-qt."""
    from PySide6.QtCore import Qt
    from carbondock.gui.shell.activity_log import ActivityLogBar

    store = SelectionStore()
    with qtbot.waitSignal(store.ligand_changed, timeout=1000) as blocker:
        store.set_ligand("LIG_QTBOT")
    assert blocker.args == ["LIG_QTBOT"]

    bar = ActivityLogBar()
    qtbot.addWidget(bar)
    assert not bar.is_expanded
    qtbot.mouseClick(bar.expand_btn, Qt.MouseButton.LeftButton)
    assert bar.is_expanded
    qtbot.mouseClick(bar.expand_btn, Qt.MouseButton.LeftButton)
    assert not bar.is_expanded


def test_qtbot_activity_log_per_app_and_severity_filtering(qtbot) -> None:
    """Verify per-app source filtering, legacy prefix auto-tagging, search, and zero inline QSS."""
    from PySide6.QtCore import Qt
    from carbondock.gui.shell.activity_log import ActivityLogBar, classify_log_source
    from carbondock.gui.shell.stepper_rail import StepperRail
    from carbondock.gui.shell.top_header import TopHeaderBar

    # Zero inline .setStyleSheet() across all 4 Pass 3B modules
    for rel in ("shell/start_lobby.py", "shell/top_header.py", "shell/stepper_rail.py", "shell/activity_log.py"):
        src = (REPO_ROOT / "src" / "carbondock" / "gui" / rel).read_text(encoding="utf-8")
        assert ".setStyleSheet(" not in src, f"Unexpected inline .setStyleSheet() in {rel}"

    # Header & horizontal Stepper dimensions + objectNames + dark console QSS
    hdr = TopHeaderBar()
    qtbot.addWidget(hdr)
    assert hdr.height() == 42
    rail = StepperRail()
    qtbot.addWidget(rail)
    assert rail.height() == 46
    assert rail.collapse_btn.objectName() == "stepper_btn_collapse"
    assert rail.rows[0].title_lbl.text() == "Project"
    rail.set_collapsed(True)
    assert rail.is_collapsed
    assert rail.rows[0].title_lbl.text() == "1"
    rail.set_collapsed(False)
    assert rail.rows[0].title_lbl.text() == "Project"
    assert "QTextEdit#log_text_edit" in build_stylesheet("light")
    assert "#0F1419" in build_stylesheet("light")

    # Per-app classification
    assert classify_log_source("[AutoDock Vina] lig_01: OK") == "Vina"
    assert classify_log_source("[GNINA] CNN affinity 7.2") == "GNINA"
    assert classify_log_source("Running PLIP interaction analysis") == "PLIP / ProLIF"
    assert classify_log_source("pyKVFinder found 3 cavities") == "Pockets"
    assert classify_log_source("Workspace ready") == "App"

    bar = ActivityLogBar()
    qtbot.addWidget(bar)
    bar.append_log("info", "Workspace ready", source="App")
    bar.append_log("process", "[AutoDock Vina] docking lig_A")
    bar.append_log("warning", "[GNINA] slow CPU mode")
    bar.append_log("error", "PLIP XML missing")
    assert bar.source_counts["Vina"] == 1
    assert bar.source_counts["GNINA"] == 1
    assert bar.source_counts["PLIP / ProLIF"] == 1
    assert "(1)" in bar.source_chips["Vina"].text()

    bar.set_expanded(True)
    # Hide Vina chip via real click
    qtbot.mouseClick(bar.source_chips["Vina"], Qt.MouseButton.LeftButton)
    plain = bar.text_edit.toPlainText()
    assert "docking lig_A" not in plain
    assert "slow CPU mode" in plain
    assert "PLIP XML missing" in plain

    # Restore all sources & filter by search text
    qtbot.mouseClick(bar.all_sources_btn, Qt.MouseButton.LeftButton)
    bar.search_edit.clear()
    qtbot.keyClicks(bar.search_edit, "lig_A")
    plain_search = bar.text_edit.toPlainText()
    assert "docking lig_A" in plain_search
    assert "PLIP XML missing" not in plain_search

    # Click Err pill -> shows only error
    bar.search_edit.clear()
    qtbot.mouseClick(bar.err_pill, Qt.MouseButton.LeftButton)
    plain_err = bar.text_edit.toPlainText()
    assert "PLIP XML missing" in plain_err
    assert "slow CPU mode" not in plain_err


def test_qtbot_right_inspector_context_switching_and_selection_sync(qtbot, tmp_path: Path) -> None:
    """Verify Pass 3C RightMolecularInspector 3D+2D context switching, SVG export, and zero inline QSS."""
    from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
    from carbondock.core.models import BoxMode, DockingBox
    from carbondock.core.project_io import create_project_dirs
    from carbondock.gui.main_window import MainWindow

    # Zero inline .setStyleSheet() in all Pass 3C modules
    for rel in (
        "viewers/viewer_3d.py",
        "viewers/right_inspector.py",
        "viewers/sequence_viewer.py",
        "viewers/pocket_diagram_2d.py",
        "viewers/interaction_diagram_2d.py",
    ):
        src = (REPO_ROOT / "src" / "carbondock" / "gui" / rel).read_text(encoding="utf-8")
        assert ".setStyleSheet(" not in src, f"Unexpected inline .setStyleSheet() in {rel}"

    holo = tmp_path / "holo_3c.pdb"
    holo.write_text(
        "".join(
            [
                _atom_line("ATOM", 1, "CA", "LEU", "A", 694, 1.0, 0.0, 0.0, "C"),
                _atom_line("ATOM", 2, "CA", "MET", "A", 769, 0.0, 3.4, 0.0, "C"),
                _atom_line("ATOM", 3, "CA", "ASP", "A", 831, -3.5, 0.0, 0.0, "C"),
                _atom_line("HETATM", 4, "C1", "AQ4", "A", 999, 0.0, 0.0, 0.0, "C"),
                _atom_line("HETATM", 5, "N1", "AQ4", "A", 999, 1.4, 0.0, 0.0, "N"),
                "END\n",
            ]
        ),
        encoding="utf-8",
    )
    lig_smi = tmp_path / "aq4.smi"
    lig_smi.write_text("c1ccccc1 AQ4\n", encoding="utf-8")

    proj = Project(
        name="Pass3CProj",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA],
        target=Receptor(name="holo_3c", source_path=holo),
        target_box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(18.0, 18.0, 18.0)),
    )
    create_project_dirs(proj)
    lig = LigandItem(
        id="lig_0001",
        name="Erlotinib",
        source_path=lig_smi,
        format="smi",
        smiles="c1ccccc1",
        status=LigandStatus.COMPLETED,
        target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.8, pdb_path=holo)],
    )
    proj.add_ligand(lig)

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "advanced"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win._on_project_created(proj, target_mode="advanced")
        # Step 3 -> 2D Sequence Viewer + 3D receptor mode
        win.go_to_step(2)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.sequence_viewer
        assert win.results_tab.viewer_3d._scene_mode == "receptor"
        assert not win.right_inspector.isHidden()

        # Step 4 -> 2D Ligand preview + 3D ligand mode
        win.go_to_step(3)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.ligand_2d_preview
        assert win.results_tab.viewer_3d._scene_mode == "ligand"

        # Step 6 -> 2D Pocket diagram + 3D pocket+box mode
        win.go_to_step(5)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.pocket_diagram
        assert win.results_tab.viewer_3d._scene_mode == "pocket"
        assert win.results_tab.viewer_3d._pending_payload is not None
        assert win.results_tab.viewer_3d._pending_payload["box"] is not None

        pk_svg = win.right_inspector.pocket_diagram.export_svg(tmp_path / "pocket.svg")
        assert pk_svg.is_file() and "<svg" in pk_svg.read_text(encoding="utf-8")

        # Residue click updates SelectionStore
        with qtbot.waitSignal(win.selection.residue_changed, timeout=1000) as blocker:
            win.right_inspector.residue_clicked.emit("A", 769, "MET")
        assert blocker.args == ["A", 769, "MET"]

        # Step 8 -> 2D PLIP/ProLIF diagram + toggleable 6-Dim Evidence + 3D PLIP payload
        rep = PLIPReport(
            ligand_id="lig_0001",
            ligand_name="Erlotinib",
            receptor_name="holo_3c",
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
        win.right_inspector.show_results_context(proj, lig, lig.target_poses[0], rep)
        assert win.right_inspector.stack_2d.currentWidget() is win.right_inspector.results_2d_page
        assert win.right_inspector.results_2d_inner.currentIndex() == 0
        win.right_inspector.btn_tab_6d_ev.click()
        assert win.right_inspector.results_2d_inner.currentIndex() == 1
        win.right_inspector.btn_tab_2d_inter.click()
        assert win.right_inspector.results_2d_inner.currentIndex() == 0

        inter_svg = win.right_inspector.interaction_diagram.export_svg(tmp_path / "inter.svg")
        assert inter_svg.is_file() and "MET769" in inter_svg.read_text(encoding="utf-8")

        # Switching to Basic reclaims the SINGLE shared viewer_3d back into ResultsTab
        win.set_ui_mode("basic", persist=False)
        assert win.results_tab.viewer_3d.parent() is win.results_tab.basic_viz_splitter
        assert win.results_tab.basic_viz_splitter.parent() is win.results_tab.main_results_splitter
        win.set_ui_mode("advanced", persist=False)
        assert win.results_tab.viewer_3d.parent() is win.right_inspector.viewer_3d_host

        # Theme parity check
        win._apply_ui_theme("dark")
        win._apply_ui_theme("light")
    finally:
        win.close()
        win.deleteLater()


def test_qtbot_pass3e_exit_criteria_zero_inline_qss_object_names_and_1280x720(qtbot, tmp_path: Path) -> None:
    """Verify Pass 3E exit criteria: 0 inline QSS, 0 banned strings, objectNames, and 1280x720 inspector fit."""
    import re
    from PySide6.QtWidgets import QLabel, QPushButton
    from carbondock.core.config import CarbonDockConfig
    from carbondock.core.models import Project, Receptor
    from carbondock.core.project_io import create_project_dirs
    from carbondock.gui.main_window import MainWindow
    from carbondock.gui.results.results_panel import _ExportOptionsDialog

    assert _ExportOptionsDialog is not None

    gui_root = REPO_ROOT / "src" / "carbondock" / "gui"
    banned_copy = re.compile(r"Pre-MD|High-Confidence|High Confidence")
    for py_file in sorted(gui_root.rglob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        if py_file.name != "theme.py" and not (py_file.parent.name == "theme" and py_file.name == "__init__.py"):
            assert ".setStyleSheet(" not in src, f"Inline setStyleSheet left in {py_file}"
        assert not banned_copy.search(src), f"Banned copy string found in {py_file}"

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "advanced"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win.resize(1280, 720)
        win.show()
        holo = tmp_path / "holo_3e.pdb"
        holo.write_text(
            _atom_line("ATOM", 1, "CA", "ALA", "A", 10, 0.0, 0.0, 0.0, "C")
            + _atom_line("HETATM", 2, "C1", "AQ4", "A", 999, 5.0, 5.0, 5.0, "C")
            + "END\n",
            encoding="utf-8",
        )
        proj = Project(
            name="Pass3E",
            location=tmp_path,
            target=Receptor(name="holo_3e", source_path=holo, selected_chains=["A"]),
        )
        create_project_dirs(proj)
        win._on_project_created(proj, target_mode="advanced")

        # Zero visible "offline" strings across primary views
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

        # Key objectName coverage across Steps 1-7, Results, 3D Viewer, Inspector, Log, Header, Lobby
        required_names = (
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
        )
        for obj_name in required_names:
            assert win.findChild(object, obj_name) is not None, f"Missing objectName: {obj_name}"

        # 1280x720 clean switching with RightMolecularInspector visible and non-zero geometry
        for step_idx in (2, 3, 5, 7):
            win.go_to_step(step_idx)
            qtbot.wait(20)
            assert not win.right_inspector.isHidden()
            assert win.right_inspector.width() > 200
            assert win.right_inspector.height() > 200
    finally:
        win.close()
        win.deleteLater()


def test_qtbot_ui_polish_diagrams_docks_animations_and_results(qtbot, tmp_path: Path) -> None:
    from PySide6.QtCore import Qt

    from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
    from carbondock.chemistry.structure import StructureInfo
    from carbondock.core.models import (
        BoxMode,
        DockingBox,
        LigandDescriptors,
        LigandItem,
        LigandStatus,
        PoseResult,
        Project,
        Receptor,
    )
    from carbondock.core.project_io import create_project_dirs
    from carbondock.gui.shell.busy_indicator import MolecularSpinnerWidget, are_animations_enabled, set_animations_enabled
    from carbondock.gui.main_window import MainWindow

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "advanced"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win.resize(1440, 900)
        win.show()

        # 1) Basic | Advanced pill geometry fixed (no squared-inside-oval)
        assert win.top_header.mode_switch_frame.height() == 28
        assert win.top_header.basic_mode_btn.height() == 22
        assert win.top_header.advanced_mode_btn.height() == 22

        # Build miniature holo project with real tutorial ligand if available, else SMILES
        holo = tmp_path / "holo_polish.pdb"
        holo.write_text(
            _atom_line("ATOM", 1, "CA", "LEU", "A", 718, 2.0, 2.0, 0.0, "C")
            + _atom_line("ATOM", 2, "NZ", "LYS", "A", 745, -2.5, 1.5, 0.0, "N")
            + _atom_line("ATOM", 3, "N", "MET", "A", 793, 0.0, -3.0, 0.0, "N")
            + _atom_line("ATOM", 4, "OD1", "ASP", "A", 855, 3.0, -2.0, 0.0, "O")
            + _atom_line("HETATM", 5, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
            + _atom_line("HETATM", 6, "C2", "LIG", "A", 999, 1.4, 0.0, 0.0, "C")
            + _atom_line("HETATM", 7, "O1", "LIG", "A", 999, 2.1, 1.2, 0.0, "O")
            + "END\n",
            encoding="utf-8",
        )
        proj = Project(
            name="PolishTest",
            location=tmp_path,
            target=Receptor(name="holo_polish", source_path=holo, selected_chains=["A"]),
        )
        create_project_dirs(proj)
        lig = LigandItem(
            id="lig_0001",
            name="Gefitinib",
            source_path=holo,
            format="pdb",
            smiles="COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1",
            status=LigandStatus.COMPLETED,
            descriptors=LigandDescriptors(mw=446.9, logp=3.8, qed=0.62),
            target_poses=[
                PoseResult(pose_id=1, affinity_kcal=-9.4, cnn_score=0.81, pdb_path=holo, bond_order_preserved=True),
                PoseResult(pose_id=2, affinity_kcal=-8.6, cnn_score=0.64, pdb_path=holo, bond_order_preserved=True),
            ],
        )
        proj.add_ligand(lig)
        win._on_project_created(proj, target_mode="advanced")

        # 2) RightMolecularInspector default 3D viewport is NOT collapsed
        win.go_to_step(7)
        qtbot.wait(30)
        assert not win.right_inspector.isHidden()
        assert win.right_inspector.top_3d_card.height() >= 200
        assert win.right_inspector.bottom_2d_card.height() >= 160

        # 3) Independent close/restore sub-panels + all 4 dock modes
        win.right_inspector.set_subpanel_visible("3d", False)
        assert win.right_inspector.top_3d_card.isHidden()
        assert not win.right_inspector.restore_bar.isHidden()
        win.right_inspector.btn_restore_3d.click()
        assert not win.right_inspector.top_3d_card.isHidden()
        assert win.right_inspector.restore_bar.isHidden()

        win._set_inspector_dock_mode("bottom", persist=False)
        qtbot.wait(20)
        assert win.right_inspector.vertical_splitter.orientation() == Qt.Orientation.Horizontal

        win._set_inspector_dock_mode("left", persist=False)
        qtbot.wait(20)
        assert win.advanced_splitter.indexOf(win.right_inspector) == 0

        win._set_inspector_dock_mode("float", persist=False)
        qtbot.wait(20)
        assert win._inspector_float_dlg is not None and not win._inspector_float_dlg.isHidden()

        win._set_inspector_dock_mode("right", persist=False)
        qtbot.wait(20)
        assert win._inspector_float_dlg is None
        assert win.advanced_splitter.indexOf(win.right_inspector) == 1

        # 4) 2D Interactions (no ugly square frame) & 2D Pocket (real RDKit structure, not ligand-name box)
        rep = PLIPReport(
            ligand_id="lig_0001",
            ligand_name="Gefitinib",
            receptor_name="holo_polish",
            pose_id=1,
            binding_sites=[
                BindingSiteProfile(
                    bsid="AQ4:A:999",
                    ligand_name="AQ4",
                    ligand_type="SMALLMOLECULE",
                    chain="A",
                    position="999",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="MET", res_nr="793", res_chain="A", distance=2.9),
                        InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="718", res_chain="A", distance=3.7),
                        InteractionRecord(kind="salt_bridge", res_type="LYS", res_nr="745", res_chain="A", distance=3.4),
                    ],
                )
            ],
        )
        win.right_inspector.interaction_diagram.set_interactions(lig, rep, pose_id=1)
        inter_pm = win.right_inspector.interaction_diagram.canvas._ligand_pm
        assert inter_pm is not None and not inter_pm.isNull()
        inter_svg = win.right_inspector.interaction_diagram.export_svg(tmp_path / "inter.svg").read_text(encoding="utf-8")
        assert "<svg" in inter_svg and "MET793" in inter_svg and "LEU718" in inter_svg

        info = StructureInfo.from_cache(holo)
        box = DockingBox(mode=BoxMode.HETERO, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0), selection="A:LIG:999")
        win.right_inspector.pocket_diagram.set_pocket_context(info, box=box, ligand_label="AQ4", fallback_ligand=lig)
        pocket_pm = win.right_inspector.pocket_diagram.canvas._ligand_pm
        assert pocket_pm is not None and not pocket_pm.isNull()
        pocket_svg = win.right_inspector.pocket_diagram.export_svg(tmp_path / "pocket.svg").read_text(encoding="utf-8")
        assert "<svg" in pocket_svg
        assert ">AQ4<" not in pocket_svg  # no ligand-name square replacing 2D structure
        assert win.results_tab.pymol_btn.isHidden()

        # 5) Lightweight spinner + global pause / Stop Anim button
        set_animations_enabled(True)
        assert are_animations_enabled()
        sp = MolecularSpinnerWidget(win)
        sp.set_running(True)
        assert sp._timer.isActive()
        win.activity_log.set_busy(True, "Working…")
        assert not win.activity_log.stop_anim_btn.isHidden()
        win.activity_log.stop_anim_btn.click()
        assert not are_animations_enabled()
        assert not sp._timer.isActive()
        assert win.activity_log.stop_anim_btn.isHidden()
        set_animations_enabled(True)

        # 6) Stitch Step 8 pose selector chip bar & collapsible detail drawer
        win.results_tab.set_project(proj)
        assert len(win.results_tab._pose_chips) == 2
        win.results_tab._pose_chips[1].click()
        qtbot.wait(10)
        sel = win.results_tab._selected_poses()
        assert sel and sel[0].pose_id == 2
        win.results_tab.toggle_details_btn.setChecked(False)
        assert win.results_tab.detail_splitter.isHidden()
        win.results_tab.toggle_details_btn.setChecked(True)
        assert not win.results_tab.detail_splitter.isHidden()
    finally:
        set_animations_enabled(True)
        win.close()
        win.deleteLater()


def test_qtbot_6_polish_tweaks_overlay_overflow_pocket_loading_stepper_basic(qtbot, tmp_path: Path) -> None:
    """Verify the 6 polish tweaks: Overlay menu action, 1280x720 fit, pocket 3D+2D, LoadingOverlay, StepperRail icons, Basic graphics."""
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
    from carbondock.core.project_io import create_project_dirs
    from carbondock.gui.shell.busy_indicator import are_animations_enabled, set_animations_enabled
    from carbondock.gui.main_window import MainWindow

    cfg = CarbonDockConfig()
    cfg.ui.ui_mode = "basic"
    win = MainWindow(config=cfg)
    qtbot.addWidget(win)
    try:
        win.resize(1280, 720)
        win.show()

        holo = tmp_path / "holo_6tw.pdb"
        holo.write_text(
            _atom_line("ATOM", 1, "CA", "LEU", "A", 718, 2.0, 2.0, 0.0, "C")
            + _atom_line("ATOM", 2, "NZ", "LYS", "A", 745, -2.5, 1.5, 0.0, "N")
            + _atom_line("ATOM", 3, "N", "MET", "A", 793, 0.0, -3.0, 0.0, "N")
            + _atom_line("HETATM", 4, "C1", "AQ4", "A", 999, 0.0, 0.0, 0.0, "C")
            + _atom_line("HETATM", 5, "C2", "AQ4", "A", 999, 1.4, 0.0, 0.0, "C")
            + _atom_line("HETATM", 6, "O1", "AQ4", "A", 999, 2.1, 1.2, 0.0, "O")
            + "END\n",
            encoding="utf-8",
        )
        proj = Project(
            name="SixTweaksProj",
            location=tmp_path,
            selected_engines=[DockingProgram.VINA, DockingProgram.GNINA],
            target=Receptor(name="holo_6tw", source_path=holo, selected_chains=["A"]),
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
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.5, cnn_score=0.82, pdb_path=holo, bond_order_preserved=True)],
        )
        lig.engine_poses = {
            DockingProgram.VINA.value: [PoseResult(pose_id=1, affinity_kcal=-9.5, engine="AutoDock Vina", pdb_path=holo)],
            DockingProgram.GNINA.value: [PoseResult(pose_id=1, affinity_kcal=-9.2, cnn_score=0.82, engine="GNINA", pdb_path=holo)],
        }
        proj.add_ligand(lig)
        win._on_project_created(proj, target_mode="basic")
        qtbot.wait(20)

        # 6) Basic Autopilot graphical banner, preset icons, readiness pills, live 2D preview, elapsed timer
        assert win.basic_autopilot.pipeline_banner.isVisible()
        assert len(win.basic_autopilot._preset_icon_lbls) == 3
        pm = win.basic_autopilot.basic_mol_preview_lbl.pixmap()
        assert pm is not None and not pm.isNull()
        assert "MW 393" in win.basic_autopilot.basic_mol_props_lbl.text()
        assert win.basic_autopilot.ready_rec_pill.property("pill") == "readiness_ok"
        assert win.basic_autopilot.ready_lig_pill.property("pill") == "readiness_ok"
        assert win.basic_autopilot.width() <= win.width()

        # Screen 2 Run Summary card mirrors Screen 1 and contains zero buttons
        from PySide6.QtWidgets import QPushButton

        assert win.basic_autopilot.run_summary_card.findChildren(QPushButton) == []
        assert win.basic_autopilot.run_sum_receptor_lbl.text() == win.basic_autopilot.sum_receptor_lbl.text()
        assert win.basic_autopilot.run_sum_ligands_lbl.text() == win.basic_autopilot.sum_ligands_lbl.text()
        assert win.basic_autopilot.run_plan_preview.toPlainText() == win.basic_autopilot.plan_preview.toPlainText()

        # Start Lobby equal height check between left panel (Open/Create + Info) and Recent Projects
        win.show_start_lobby()
        qtbot.wait(25)
        assert abs(win.start_lobby.left_panel.height() - win.start_lobby.open_card.height()) <= 4

        # Switch to Advanced Step 8 Consensus Results
        win.set_ui_mode("advanced", persist=False)
        win.go_to_step(7)
        qtbot.wait(30)

        # 1) Overlay button stays hidden; menu action is visible in consensus mode
        assert win.results_tab.pymol_overlay_btn.isHidden()
        assert win.results_tab._pymol_overlay_action.isVisible()

        # 2) Zero horizontal overflow at 1280x720
        assert win.advanced_workspace.width() <= win.width()
        assert win.stepper_rail.width() <= win.width()

        # 5) StepperRail icons on all 8 rows & compact mode active below 1360px
        assert win.stepper_rail.step_count() == 8
        assert win.stepper_rail._compact is True
        for row in win.stepper_rail.rows:
            r_pm = row.icon_lbl.pixmap()
            assert r_pm is not None and not r_pm.isNull()

        # 3) Step 6 Pocket: auto-extracts co-crystal ref for 3Dmol + box, 2D pocket has NO distances / lines
        win.go_to_step(5)
        qtbot.wait(30)
        payload = win.results_tab.viewer_3d._pending_payload
        assert payload is not None
        assert payload["mode"] == "pocket"
        assert payload["receptor"] is not None
        assert payload["ref"] is not None and "AQ4" in payload["ref"]["data"]
        assert payload["box"] is not None and len(payload["box"]["center"]) == 3 and len(payload["box"]["size"]) == 3

        html_standalone = build_3dmol_html(dark=True, initial_payload={"title": "</script>"}, inline_js=True)
        assert "document.readyState" in html_standalone
        assert "predicate:" in html_standalone
        assert "<\\/script>" in html_standalone

        pocket_svg = win.right_inspector.pocket_diagram.export_svg(tmp_path / "pocket_nodist.svg").read_text(encoding="utf-8")
        assert "<svg" in pocket_svg
        assert "Å" not in pocket_svg
        assert "<line" not in pocket_svg

        # 4) LoadingOverlayWidget spins when enabled and pauses via Stop Animation button
        set_animations_enabled(True)
        win.loading_overlay.show_loading("Opening project…", "Hydrating workspace…")
        assert win.loading_overlay.isVisible()
        assert win.loading_overlay.spinner.is_animating()
        win.loading_overlay.stop_anim_btn.click()
        assert not are_animations_enabled()
        assert not win.loading_overlay.spinner.is_animating()
        win.loading_overlay.hide_loading()
        assert not win.loading_overlay.isVisible()
    finally:
        set_animations_enabled(True)
        win.close()
        win.deleteLater()


def test_3dmol_html_brave_webgl_resilience_and_fallback(tmp_path: Path) -> None:
    """Ensure 3Dmol HTML bypasses OffscreenCanvas WebGL2 bugs, stays compact embedded, and falls back standalone."""
    import re
    import shutil
    import subprocess
    from carbondock.gui.viewers import viewer_3d

    # Backward-compatible re-exports from viewer_3d.py
    for name in ("build_3dmol_html", "get_3dmol_js_path", "_serve_3d_html", "_read_struct_payload", "Embedded3DViewerWidget"):
        assert hasattr(viewer_3d, name), f"Missing re-export {name} on viewer_3d"

    payload = {"mode": "pocket", "title": "Brave Test", "box": {"center": [0, 0, 0], "size": [20, 20, 20]}}
    html_ext = viewer_3d.build_3dmol_html(dark=True, initial_payload=payload, inline_js=False)
    assert len(html_ext) < 20_000
    assert "OffscreenCanvas" in html_ext
    assert "viewportReady" in html_ext
    assert "cdSyncViewport" in html_ext
    assert "withWebGLResilience" in html_ext
    assert "created.destroy" in html_ext
    assert "failIfMajorPerformanceCaveat: false" in html_ext
    assert "webglcontextlost" in html_ext
    assert "brave://settings/system" in html_ext
    assert "Lower Shields".lower() in html_ext.lower()
    assert "resGroups" in html_ext
    assert "minSep" in html_ext
    assert "inFront: true" in html_ext
    assert "radius: 0.035" in html_ext
    for token in ("__BG__", "__INIT_JSON__", "__SCRIPT_TAG__", "__FALLBACK_JS__"):
        assert token not in html_ext

    html_full = viewer_3d.build_3dmol_html(dark=True, initial_payload=payload, inline_js=True)
    assert "cd-fallback-canvas" in html_full
    assert "createCanvasFallback" in html_full
    assert "parsePDB" in html_full
    assert "parseSDF" in html_full
    for token in ("__BG__", "__INIT_JSON__", "__SCRIPT_TAG__", "__FALLBACK_JS__"):
        assert token not in html_full

    # Verify extracted app inline scripts pass node --check when node is available
    scripts_ext = re.findall(r"<script>\s*(.*?)\s*</script>", html_ext, flags=re.DOTALL)
    scripts_full = re.findall(r"<script>\s*(.*?)\s*</script>", html_full, flags=re.DOTALL)
    assert len(scripts_ext) == 1
    assert len(scripts_full) >= 2
    node = shutil.which("node")
    if node is not None:
        for idx, js_src in enumerate((scripts_ext[0], scripts_full[-1])):
            js_file = tmp_path / f"viewer_check_{idx}.js"
            js_file.write_text(js_src, encoding="utf-8")
            proc = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True, check=False)
            assert proc.returncode == 0, f"JS syntax error in script {idx}:\n{proc.stderr}"


def test_qtbot_viewer_3d_browser_btn_only_visible_as_fallback(qtbot) -> None:
    """browser_btn is shown only when embedded QtWebEngine is unavailable."""
    from unittest.mock import MagicMock
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QWidget
    from carbondock.gui.viewers import viewer_3d

    # Offscreen / no WebEngine -> fallback visible
    w_fb = viewer_3d.Embedded3DViewerWidget()
    qtbot.addWidget(w_fb)
    try:
        assert w_fb.web_view is None
        assert not w_fb.browser_btn.isHidden()
    finally:
        w_fb.close()
        w_fb.deleteLater()

    # Simulated active QtWebEngine -> browser_btn hidden from toolbar and show triggers cdSyncViewport
    js_calls: list[str] = []

    class _FakePage:
        def runJavaScript(self, code: str, *_args) -> None:  # noqa: N802
            js_calls.append(code)

    class _FakeWebView(QWidget):
        loadFinished = Signal(bool)

        def __init__(self, parent=None):
            super().__init__(parent)
            self._settings = MagicMock()
            self._page = _FakePage()

        def settings(self):
            return self._settings

        def page(self):
            return self._page

        def setHtml(self, _html, _base_url):
            pass

    with (
        patch("carbondock.gui.viewers.viewer_3d.has_webengine", return_value=True),
        patch("carbondock.gui.viewers.viewer_3d._load_qwebengineview_cls", return_value=_FakeWebView),
    ):
        w_we = viewer_3d.Embedded3DViewerWidget()
        qtbot.addWidget(w_we)
        try:
            assert w_we.web_view is not None
            assert w_we.browser_btn.isHidden()
            w_we.web_view.loadFinished.emit(True)
            w_we.show()
            w_we._sync_viewport()
            assert any("cdSyncViewport" in code for code in js_calls)
        finally:
            w_we.close()
            w_we.deleteLater()


def test_windows_icon_and_runtime_bootstrap(tmp_path: Path, monkeypatch) -> None:
    """Ensure multi-size .ico loads cleanly and Windows runtime bootstrap wires DLL/Qt6 plugin paths."""
    from carbondock.__main__ import _bootstrap_windows_runtime
    from carbondock.gui.theme import app_ico_path, load_app_icon

    _ensure_qapp()
    assert app_ico_path().is_file()
    icon = load_app_icon()
    assert not icon.isNull()

    lib_bin = tmp_path / "Library" / "bin"
    qt_plugins = tmp_path / "Library" / "lib" / "qt6" / "plugins"
    lib_bin.mkdir(parents=True)
    qt_plugins.mkdir(parents=True)

    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("QT_PLUGIN_PATH", "")
    found = _bootstrap_windows_runtime(prefix=tmp_path, force=True)
    assert qt_plugins in found
    assert str(lib_bin) in os.environ["PATH"]
    assert str(qt_plugins) in os.environ["QT_PLUGIN_PATH"]


def test_qtbot_2d_svg_embeds_rdkit_structure_and_results_vertical_splitter(qtbot, tmp_path: Path) -> None:
    """Verify exported 2D SVGs embed real vector RDKit structures and Results PLIP panel is vertically resizable."""
    from PySide6.QtCore import Qt
    from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
    from carbondock.chemistry.structure import StructureInfo
    from carbondock.core.models import BoxMode, DockingBox
    from carbondock.gui.results.results_panel import ResultsTab
    from carbondock.gui.viewers.interaction_diagram_2d import InteractionDiagram2DWidget
    from carbondock.gui.viewers.pocket_diagram_2d import PocketDiagram2DWidget

    _ensure_qapp()
    lig_smi = tmp_path / "aspirin.smi"
    lig_smi.write_text("CC(=O)Oc1ccccc1C(=O)O Aspirin\n", encoding="utf-8")
    lig = LigandItem(id="lig_1", name="Aspirin", source_path=lig_smi, format="smi", smiles="CC(=O)Oc1ccccc1C(=O)O")
    rep = PLIPReport(
        ligand_id="lig_1",
        ligand_name="Aspirin",
        receptor_name="rec",
        pose_id=1,
        binding_sites=[
            BindingSiteProfile(
                bsid="1",
                ligand_name="ASP",
                ligand_type="SMALLMOLECULE",
                chain="A",
                position="1",
                interactions=[
                    InteractionRecord(kind="hbond", res_type="MET", res_nr="769", res_chain="A", distance=2.9),
                    InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="694", res_chain="A", distance=3.7),
                ],
            )
        ],
    )

    iw = InteractionDiagram2DWidget()
    qtbot.addWidget(iw)
    try:
        iw.set_interactions(lig, rep)
        svg_txt = iw.export_svg(tmp_path / "inter_vec.svg").read_text(encoding="utf-8")
        assert 'viewBox="0 0 920 560"' in svg_txt
        assert '<g transform="translate(' in svg_txt  # SVG 1.2 Tiny safe embedded RDKit structure
        assert svg_txt.count("<svg") == 1
        assert "MET769 (A)" in svg_txt
        assert "LEU694 (A)" in svg_txt
        assert "2.9 Å" in svg_txt
        assert "bond-" in svg_txt  # real RDKit SVG bond paths
    finally:
        iw.close()
        iw.deleteLater()

    holo = tmp_path / "holo_svg.pdb"
    holo.write_text(
        "".join(
            [
                _atom_line("ATOM", 1, "CA", "LEU", "A", 694, 1.0, 0.0, 0.0, "C"),
                _atom_line("ATOM", 2, "CA", "MET", "A", 769, 0.0, 3.4, 0.0, "C"),
                "END\n",
            ]
        ),
        encoding="utf-8",
    )
    pw = PocketDiagram2DWidget()
    qtbot.addWidget(pw)
    try:
        pw.set_pocket_context(
            StructureInfo(holo),
            box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0)),
            fallback_ligand=lig,
        )
        pk_svg = pw.export_svg(tmp_path / "pocket_vec.svg").read_text(encoding="utf-8")
        assert 'viewBox="0 0 880 520"' in pk_svg
        assert '<g transform="translate(' in pk_svg  # SVG 1.2 Tiny safe embedded RDKit structure
        assert pk_svg.count("<svg") == 1
        assert "Å" not in pk_svg
        assert "<line" not in pk_svg
    finally:
        pw.close()
        pw.deleteLater()

    rt = ResultsTab()
    qtbot.addWidget(rt)
    try:
        assert rt.ranking_detail_splitter.orientation() == Qt.Orientation.Vertical
        assert not rt.ranking_detail_splitter.childrenCollapsible()
        assert not rt.detail_splitter.childrenCollapsible()
        assert rt.detail_splitter.parent() is rt.ranking_detail_splitter
        assert rt.plip_table.minimumHeight() >= 120
    finally:
        rt.close()
        rt.deleteLater()


def test_preset_chips_and_ranking_header_tooltips(qtbot) -> None:
    """Verify Autopilot quick_screen chip matches exhaustiveness=4 and ranking headers explain metrics."""
    from carbondock.core.autopilot import AUTOPILOT_PRESETS
    from carbondock.core.models import DockingProgram, LigandItem, PoseResult, Project
    from carbondock.gui.results.results_panel import ResultsTab
    from carbondock.gui.shell.basic_autopilot_screens import _PRESET_CHIPS, _PRESET_TOOLTIPS

    expected_exh = AUTOPILOT_PRESETS["quick_screen"]["exhaustiveness"]
    assert f"Exh {expected_exh}" in _PRESET_CHIPS["quick_screen"]
    for pid in ("quick_screen", "balanced", "protocol_validated"):
        assert pid in _PRESET_TOOLTIPS and len(_PRESET_TOOLTIPS[pid]) > 30

    rt = ResultsTab()
    qtbot.addWidget(rt)
    try:
        proj = Project(name="TipTest", location=Path("/tmp"), program=DockingProgram.VINA)
        lig = LigandItem(id="L1", name="Mol1", source_path=Path("/tmp/m.sdf"), format="sdf")
        lig.target_poses = [PoseResult(pose_id=1, affinity_kcal=-8.2)]
        proj.add_ligand(lig)
        rt.set_project(proj)
        tips = {}
        for col in range(rt.ranking_table.columnCount()):
            h = rt.ranking_table.horizontalHeaderItem(col)
            if h is not None:
                tips[h.text()] = h.toolTip()
        for key in ("cLE", "cLLE", "cBEI", "cSEI", "Score Ki*", "Pose Audit"):
            assert key in tips and len(tips[key]) > 25, f"Missing tooltip for {key}"
    finally:
        rt.close()
        rt.deleteLater()
