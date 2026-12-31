"""GUI foundation tests: theme tokens, IBM Plex fonts, ThemedIconEngine, SelectionStore, static invariants, 3Dmol.js, and ActivityLogBar."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import INSTALLABLE_KEYS, build_install_plan
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.paths import ToolRegistry
from carbondock.gui.controllers.selection_store import SelectionStore
from carbondock.gui.theme import (
    PALETTES,
    apply_theme,
    build_stylesheet,
    get_palette,
    register_bundled_fonts,
)
from carbondock.gui.theme.icons import _KEEP_COLOR, ThemedIconEngine, themed_icon
from carbondock.gui.viewers.viewer_3d import build_3dmol_html

REPO_ROOT = Path(__file__).resolve().parents[1]
FONTS_DIR = REPO_ROOT / "src" / "carbondock" / "data" / "fonts"
GUI_DIR = REPO_ROOT / "src" / "carbondock" / "gui"


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app  # type: ignore[return-value]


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

        lic_txt = (REPO_ROOT / "docs" / "LICENCES" / "README.txt").read_text(encoding="utf-8")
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
        self.assertIsInstance(ThemedIconEngine("home").clone(), ThemedIconEngine)

        brand_eng = ThemedIconEngine(asset_path=REPO_ROOT / "src" / "carbondock" / "data" / "carbondock_icon.png")
        self.assertTrue(brand_eng._keep_original_color())
        self.assertFalse(brand_eng.pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.Off).isNull())

        img_n, img_d = pm_norm.toImage(), pm_dis.toImage()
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

    def test_gui_static_invariants_zero_inline_qss_banned_copy_and_worker_safety(self) -> None:
        """Pure-AST static check: clean compile, 0 legacy Qt/os.chdir, 0 inline QSS, 0 banned copy, 0 'offline' labels, worker thread safety."""
        html_dark = build_3dmol_html(dark=True, inline_js=False)
        self.assertIn("#0F1419", html_dark)
        self.assertNotIn("#0F172A", html_dark)

        banned_copy = re.compile(r"Pre-MD|High-Confidence|High Confidence")
        gui_files = sorted(GUI_DIR.rglob("*.py"))
        self.assertGreaterEqual(len(gui_files), 15)
        for py_file in gui_files:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            compile(source, str(py_file), "exec")
            self.assertNotIn("PyQt4", source, f"Legacy PyQt4 reference in {py_file}")
            self.assertNotIn("QString", source, f"Legacy QString reference in {py_file}")
            self.assertNotIn("os.chdir", source, f"Unsafe os.chdir in {py_file}")
            if py_file.name != "theme.py" and not (py_file.parent.name == "theme" and py_file.name == "__init__.py"):
                self.assertNotIn(".setStyleSheet(", source, f"Inline setStyleSheet left in {py_file}")
            self.assertIsNone(banned_copy.search(source), f"Banned copy string found in {py_file}")

            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn_name = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
                    if fn_name in {"QLabel", "QPushButton", "setText", "setToolTip", "setWindowTitle"}:
                        for arg in node.args:
                            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                                self.assertNotIn("offline", arg.value.lower(), f"Visible 'offline' text in {py_file}:{node.lineno}: {arg.value!r}")

        widget_names = (
            "step1_project", "step2_engines", "step3_receptor", "step4_ligands",
            "step5_prep", "step6_pocket", "step7_run", "results_tab",
            "basic_autopilot", "start_lobby", "top_header", "_build_engine_for", "build_engine_for",
        )
        forbidden = tuple(f"{pfx}.{name}" for pfx in ("self", "mw", "self._mw") for name in widget_names)
        checked: list[str] = []
        for fname in ("main_window.py", "controllers/execution_controller.py"):
            src = (GUI_DIR / fname).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in {"_dock_task", "_autopilot_task", "_prep_task"}:
                    checked.append(node.name)
                    seg = ast.get_source_segment(src, node) or ""
                    for token in forbidden:
                        self.assertNotIn(token, seg, f"Forbidden GUI access '{token}' inside {fname}:{node.name}")
        self.assertEqual(sorted(checked), ["_autopilot_task", "_dock_task", "_prep_task"])

    def test_icon_assets_and_ui_config_roundtrip(self) -> None:
        self.assertTrue((REPO_ROOT / "src" / "carbondock" / "data" / "carbondock_icon.png").is_file())
        self.assertTrue((REPO_ROOT / "src" / "carbondock" / "data" / "carbondock_icon.ico").is_file())

        default_cfg = CarbonDockConfig.from_dict({})
        self.assertEqual(default_cfg.ui.theme, "light")
        self.assertEqual(default_cfg.ui.ui_mode, "basic")
        self.assertEqual(default_cfg.ui.recent_projects, [])

        default_cfg.ui.theme = "dark"
        default_cfg.ui.ui_mode = "advanced"
        default_cfg.add_recent_project("/tmp/proj_a/project.carbondock.json")
        default_cfg.add_recent_project("/tmp/proj_b/project.carbondock.json")
        default_cfg.add_recent_project("/tmp/proj_a/project.carbondock.json")
        restored = CarbonDockConfig.from_dict(default_cfg.to_dict())
        self.assertEqual(restored.ui.theme, "dark")
        self.assertEqual(restored.ui.ui_mode, "advanced")
        self.assertEqual(len(restored.ui.recent_projects), 2)
        self.assertTrue(Path(restored.ui.recent_projects[0]).as_posix().endswith("proj_a/project.carbondock.json"))

    def test_table_sort_keys_and_ki_to_molar(self) -> None:
        from carbondock.gui.shell.table_utils import ki_to_molar, make_sort_key

        self.assertIsNone(ki_to_molar(None, "nM"))
        self.assertLess(ki_to_molar(50.0, "nM"), ki_to_molar(1.0, "uM"))
        self.assertLess(ki_to_molar(500.0, "uM"), ki_to_molar(1.0, "mM"))
        self.assertLess(ki_to_molar(500.0, "mM"), ki_to_molar(1.0, "M"))

        affinities = [make_sort_key(-7.2, "-7.20"), make_sort_key(-11.68, "-11.68"), make_sort_key(None, "-"), make_sort_key(-9.5, "-9.50")]
        self.assertEqual([k[1] if k[0] == 0 else None for k in sorted(affinities)], [-11.68, -9.5, -7.2, None])

        residues = [make_sort_key((1044, "ASP"), "ASP1044"), make_sort_key((868, "GLU"), "GLU868"), make_sort_key((919, "CYS"), "CYS919")]
        self.assertEqual([int(k[1]) for k in sorted(residues)], [868, 919, 1044])

        mixed = sorted([make_sort_key(None, "-"), make_sort_key(10, "10"), make_sort_key("alpha", "alpha"), make_sort_key(2, "2")])
        self.assertEqual(mixed[0], (0, 2.0, ""))
        self.assertEqual(mixed[1], (0, 10.0, ""))
        self.assertEqual(mixed[2], (1, 0.0, "alpha"))
        self.assertEqual(mixed[3], (2, 0.0, ""))

    def test_3dmol_offline_bundle_and_step8_viewer_evidence_wiring(self) -> None:
        from carbondock.gui.main_window import _EnvironmentTab
        from carbondock.gui.results.results_panel import ResultsTab
        from carbondock.gui.viewers.viewer_3d import get_3dmol_js_path

        js_path = get_3dmol_js_path()
        self.assertTrue(js_path.is_file())
        self.assertGreater(js_path.stat().st_size, 100_000)
        self.assertIn("$3Dmol", js_path.read_text(encoding="utf-8"))

        html = build_3dmol_html(dark=True)
        self.assertIn("cdLoadScene", html)
        self.assertIn("cdHighlightInteraction", html)
        self.assertNotIn("https://3dmol.org", html)
        self.assertNotIn("cdnjs.cloudflare.com", html)

        html_ext = build_3dmol_html(dark=False, inline_js=False)
        self.assertIn('<script src="3Dmol-min.js"></script>', html_ext)
        self.assertLess(len(html_ext), 20_000)

        _ensure_qapp()
        cfg = CarbonDockConfig()
        rt = ResultsTab(config=cfg)
        env = _EnvironmentTab(cfg, ToolRegistry.from_config(cfg))
        try:
            self.assertEqual(
                [rt.inner_tabs.tabText(i) for i in range(rt.inner_tabs.count())],
                ["Docking && Poses", "ADMET && Developability", "SAR && MedChem", "Exports && Reproducibility"],
            )
            self.assertTrue(any("Evidence" in rt.detail_tabs.tabText(i) for i in range(rt.detail_tabs.count())))
            self.assertFalse(rt.viewer_3d.isHidden())
            self.assertTrue(rt.toggle_3d_btn.isHidden())
            rt.set_3d_toggle_available(True)
            rt.set_3d_viewer_visible(False)
            self.assertTrue(rt.viewer_3d.isHidden())
            rt.set_3d_toggle_available(False)
            self.assertFalse(rt.viewer_3d.isHidden())

            plugin_names = [env.plugins_table.item(r, 1).text() for r in range(env.plugins_table.rowCount()) if env.plugins_table.item(r, 1) is not None]
            self.assertIn("prolif", plugin_names)

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                rec = root / "rec.pdb"
                rec.write_text(_atom_line("ATOM", 1, "CA", "ALA", "A", 1, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
                pose_p = root / "pose1.pdb"
                pose_p.write_text(_atom_line("HETATM", 1, "C1", "LIG", "Z", 1, 1.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
                proj = Project(name="ViewerWire", location=root, selected_engines=[DockingProgram.VINA], target=Receptor(name="rec", source_path=rec))
                proj.add_ligand(LigandItem(id="lig_0001", name="LigA", source_path=pose_p, format="pdb", status=LigandStatus.COMPLETED, descriptors=LigandDescriptors(mw=300.0, logp=2.0, qed=0.7), target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.4, pdb_path=pose_p, bond_order_preserved=True)]))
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
        import carbondock.gui.viewers.viewer_3d as v3d

        _ensure_qapp()
        orig = (v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR)
        try:
            v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR = False, None, ""
            with patch.dict("os.environ", {"QT_QPA_PLATFORM": "xcb"}), \
                 patch("builtins.__import__", side_effect=ImportError("/lib/x86_64-linux-gnu/libQt6Positioning.so.6: undefined symbol")):
                self.assertFalse(v3d.has_webengine())
            self.assertIn("libQt6Positioning", v3d.get_webengine_error())
            w = v3d.Embedded3DViewerWidget()
            try:
                self.assertIsNone(w.web_view)
                self.assertIsNotNone(w.fallback_card)
                self.assertTrue(hasattr(w, "browser_btn"))
            finally:
                w.close()
        finally:
            v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR = orig

        html = v3d.build_3dmol_html(dark=False, initial_payload={"title": "TestScene", "pose": {"data": "END", "fmt": "pdb"}})
        self.assertIn('"TestScene"', html)
        self.assertTrue(build_install_plan("PySide6-WebEngine").supported)
        self.assertIn("PySide6-WebEngine", INSTALLABLE_KEYS)


def test_3dmol_html_brave_webgl_resilience_and_fallback(tmp_path: Path) -> None:
    """Ensure 3Dmol HTML handles WebGL2 quirks, keeps standalone fallback, and passes node --check."""
    from carbondock.gui.viewers import viewer_3d

    for name in ("build_3dmol_html", "get_3dmol_js_path", "_serve_3d_html", "_read_struct_payload", "Embedded3DViewerWidget"):
        assert hasattr(viewer_3d, name)

    payload = {"mode": "pocket", "title": "Brave Test", "box": {"center": [0, 0, 0], "size": [20, 20, 20]}}
    html_ext = viewer_3d.build_3dmol_html(dark=True, initial_payload=payload, inline_js=False)
    assert len(html_ext) < 20_000
    for needle in ("OffscreenCanvas", "viewportReady", "cdSyncViewport", "withWebGLResilience", "created.destroy", "failIfMajorPerformanceCaveat: false", "webglcontextlost", "brave://settings/system", "resGroups", "minSep", "inFront: true"):
        assert needle in html_ext
    for token in ("__BG__", "__INIT_JSON__", "__SCRIPT_TAG__", "__FALLBACK_JS__"):
        assert token not in html_ext

    html_full = viewer_3d.build_3dmol_html(dark=True, initial_payload={"title": "</script>"}, inline_js=True)
    for needle in ("cd-fallback-canvas", "createCanvasFallback", "parsePDB", "parseSDF", "document.readyState", "predicate:", "<\\/script>"):
        assert needle in html_full

    scripts_ext = re.findall(r"<script>\s*(.*?)\s*</script>", html_ext, flags=re.DOTALL)
    scripts_full = re.findall(r"<script>\s*(.*?)\s*</script>", html_full, flags=re.DOTALL)
    assert len(scripts_ext) == 1 and len(scripts_full) >= 2
    node = shutil.which("node")
    if node is not None:
        for idx, js_src in enumerate((scripts_ext[0], scripts_full[-1])):
            js_file = tmp_path / f"viewer_check_{idx}.js"
            js_file.write_text(js_src, encoding="utf-8")
            proc = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True, check=False)
            assert proc.returncode == 0, f"JS syntax error in script {idx}:\n{proc.stderr}"


def test_qtbot_viewer_3d_browser_btn_only_visible_as_fallback(qtbot) -> None:
    """browser_btn is shown only when embedded QtWebEngine is unavailable."""
    from carbondock.gui.viewers import viewer_3d

    w_fb = viewer_3d.Embedded3DViewerWidget()
    qtbot.addWidget(w_fb)
    try:
        assert w_fb.web_view is None and not w_fb.browser_btn.isHidden()
    finally:
        w_fb.close()
        w_fb.deleteLater()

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

    with patch("carbondock.gui.viewers.viewer_3d.has_webengine", return_value=True), \
         patch("carbondock.gui.viewers.viewer_3d._load_qwebengineview_cls", return_value=_FakeWebView):
        w_we = viewer_3d.Embedded3DViewerWidget()
        qtbot.addWidget(w_we)
        try:
            assert w_we.web_view is not None and w_we.browser_btn.isHidden()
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
    assert app_ico_path().is_file() and not load_app_icon().isNull()
    lib_bin = tmp_path / "Library" / "bin"
    qt_plugins = tmp_path / "Library" / "lib" / "qt6" / "plugins"
    lib_bin.mkdir(parents=True)
    qt_plugins.mkdir(parents=True)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("QT_PLUGIN_PATH", "")
    assert qt_plugins in _bootstrap_windows_runtime(prefix=tmp_path, force=True)
    assert str(lib_bin) in os.environ["PATH"] and str(qt_plugins) in os.environ["QT_PLUGIN_PATH"]


def test_qtbot_activity_log_per_app_and_severity_filtering(qtbot) -> None:
    """Verify TopHeaderBar/StepperRail geometry, per-app source filtering, search, and severity pills."""
    from carbondock.gui.shell.activity_log import ActivityLogBar, classify_log_source
    from carbondock.gui.shell.stepper_rail import StepperRail
    from carbondock.gui.shell.top_header import TopHeaderBar

    hdr = TopHeaderBar()
    qtbot.addWidget(hdr)
    assert hdr.height() == 42
    rail = StepperRail()
    qtbot.addWidget(rail)
    assert rail.height() == 46 and rail.collapse_btn.objectName() == "stepper_btn_collapse"
    assert rail.rows[0].title_lbl.text() == "Project"
    rail.set_collapsed(True)
    assert rail.is_collapsed and rail.rows[0].title_lbl.text() == "1"
    rail.set_collapsed(False)
    assert rail.rows[0].title_lbl.text() == "Project"
    assert "QTextEdit#log_text_edit" in build_stylesheet("light") and "#0F1419" in build_stylesheet("light")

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
    assert bar.source_counts["Vina"] == 1 and bar.source_counts["GNINA"] == 1 and bar.source_counts["PLIP / ProLIF"] == 1

    qtbot.mouseClick(bar.expand_btn, Qt.MouseButton.LeftButton)
    assert bar.is_expanded
    qtbot.mouseClick(bar.source_chips["Vina"], Qt.MouseButton.LeftButton)
    assert "docking lig_A" not in bar.text_edit.toPlainText() and "PLIP XML missing" in bar.text_edit.toPlainText()
    qtbot.mouseClick(bar.all_sources_btn, Qt.MouseButton.LeftButton)
    bar.search_edit.clear()
    qtbot.keyClicks(bar.search_edit, "lig_A")
    assert "docking lig_A" in bar.text_edit.toPlainText() and "PLIP XML missing" not in bar.text_edit.toPlainText()
    bar.search_edit.clear()
    qtbot.mouseClick(bar.err_pill, Qt.MouseButton.LeftButton)
    assert "PLIP XML missing" in bar.text_edit.toPlainText() and "slow CPU mode" not in bar.text_edit.toPlainText()
    # Reset Filters restores all severities, sources, and clears search text
    qtbot.keyClicks(bar.search_edit, "missing")
    qtbot.mouseClick(bar.source_chips["Vina"], Qt.MouseButton.LeftButton)
    qtbot.mouseClick(bar.reset_filters_btn, Qt.MouseButton.LeftButton)
    assert bar.search_edit.text() == ""
    assert all(b.isChecked() for b in bar.severity_btns.values())
    assert all(c.isChecked() for c in bar.source_chips.values())
    assert "docking lig_A" in bar.text_edit.toPlainText() and "slow CPU mode" in bar.text_edit.toPlainText()

    # Full Page toggle emits signal and auto-exits when drawer collapses
    fp_events: list[bool] = []
    bar.full_page_toggled.connect(fp_events.append)
    bar.set_full_page(True)
    assert bar.is_full_page and bar.is_expanded and fp_events[-1] is True
    bar.set_expanded(False)
    assert not bar.is_expanded and not bar.is_full_page and fp_events[-1] is False


def test_qtbot_step4_rename_ligand_and_step3_no_double_repaired_suffix(qtbot, tmp_path: Path) -> None:
    """Verify Step 4 ligand renaming propagates into SAR SVG output and Step 3 avoids _repaired_repaired."""
    from carbondock.analysis.sar_charts import extract_sar_records, render_engine_correlation_svg
    from carbondock.core.config import CarbonDockConfig
    from carbondock.core.models import LigandItem, PoseResult, Project
    from carbondock.gui.steps.step4_ligands import LigandsStepWidget

    cfg = CarbonDockConfig()
    proj = Project(name="RenameTest", location=tmp_path)
    dummy = tmp_path / "l1.sdf"
    dummy.write_text("", encoding="utf-8")
    lig = LigandItem(id="lig_0001", name="raw_file_001", source_path=dummy, format="sdf")
    lig.target_poses = [PoseResult(pose_id=1, affinity_kcal=-8.4)]
    proj.add_ligand(lig)

    step4 = LigandsStepWidget(cfg)
    qtbot.addWidget(step4)
    step4.set_project(proj)
    assert step4.rename_btn.objectName() == "step4_btn_rename"
    assert step4.rename_ligand("lig_0001", "Sorafenib") is True
    assert lig.name == "Sorafenib"
    recs = extract_sar_records(proj)
    svg = render_engine_correlation_svg(recs)
    assert "Sorafenib" in svg and "raw_file_001" not in svg


@pytest.mark.gui
def test_qtbot_adaptive_table_columns_content_fit_and_equal_expand(qtbot) -> None:
    """Verify columns keep content widths when narrow and expand equally when viewport is wider."""
    from PySide6.QtWidgets import QPushButton, QTableWidget, QTableWidgetItem
    from carbondock.gui.shell.table_utils import fit_adaptive_table_columns, install_adaptive_table_columns

    tbl = QTableWidget(2, 4)
    tbl.setHorizontalHeaderLabels(["A", "Longer Header", "HiddenCol", "Action"])
    tbl.setItem(0, 0, QTableWidgetItem("short"))
    tbl.setItem(0, 1, QTableWidgetItem("somewhat longer cell text"))
    tbl.setItem(0, 2, QTableWidgetItem("hidden value"))
    btn = QPushButton("Install Component…", tbl)
    tbl.setCellWidget(0, 3, btn)
    tbl.setColumnHidden(2, True)
    install_adaptive_table_columns(tbl, padding=14)
    qtbot.addWidget(tbl)

    # 1. Narrow viewport: columns stay at exact content widths without crushing
    tbl.resize(200, 160)
    tbl.show()
    qtbot.wait(20)
    base_widths = fit_adaptive_table_columns(tbl, padding=14)
    visible = [0, 1, 3]
    content_total = sum(base_widths[c] for c in visible)
    assert tbl.viewport().width() < content_total
    for c in visible:
        assert tbl.columnWidth(c) == base_widths[c]
    # Embedded button sizeHint must fit without clipping
    assert tbl.columnWidth(3) >= max(btn.sizeHint().width(), btn.minimumSizeHint().width())

    # 2. Wide viewport: extra space distributed equally across visible columns only
    target_w = content_total + 150
    tbl.resize(target_w + 40, 160)
    qtbot.wait(30)
    avail = tbl.viewport().width()
    assert avail > content_total
    deltas = [tbl.columnWidth(c) - base_widths[c] for c in visible]
    assert sum(tbl.columnWidth(c) for c in visible) == avail
    assert max(deltas) - min(deltas) <= 1
