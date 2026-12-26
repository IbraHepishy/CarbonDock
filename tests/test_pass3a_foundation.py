"""Tests for Pass 3A foundation: bundled fonts, logging, tokens, icons, SelectionStore, and UI copy."""

from __future__ import annotations

import ast
import io
import logging
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from carbondock.core.config import CarbonDockConfig
from carbondock.core.logging_setup import (
    configure_terminal_logging,
    log_project_event,
    log_shutdown,
    log_startup_environment,
)
from carbondock.gui.icons import _KEEP_COLOR, ThemedIconEngine, themed_icon
from carbondock.gui.selection_store import SelectionStore
from carbondock.gui.theme import (
    PALETTES,
    apply_theme,
    build_stylesheet,
    get_palette,
    register_bundled_fonts,
)
from carbondock.gui.viewer_3d import build_3dmol_html

REPO_ROOT = Path(__file__).resolve().parents[1]
FONTS_DIR = REPO_ROOT / "src" / "carbondock" / "data" / "fonts"


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app  # type: ignore[return-value]


class TestPass3AFoundation(unittest.TestCase):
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

    def test_logging_setup_headless_idempotent_and_helpers(self) -> None:
        log_py = REPO_ROOT / "src" / "carbondock" / "core" / "logging_setup.py"
        tree = ast.parse(log_py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(alias.name.startswith("PySide6"))
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertFalse(node.module.startswith("PySide6"))

        buf = io.StringIO()
        logger = configure_terminal_logging("INFO", stream=buf)
        count_before = len([h for h in logger.handlers if getattr(h, "_carbondock_console", False)])
        self.assertEqual(count_before, 1)
        self.assertFalse(logger.propagate)

        # Calling again must not duplicate console handlers
        logger2 = configure_terminal_logging("DEBUG", stream=buf)
        count_after = len([h for h in logger2.handlers if getattr(h, "_carbondock_console", False)])
        self.assertEqual(count_after, 1)
        self.assertEqual(logger2.level, logging.DEBUG)

        # Env var overrides default when level=None
        with patch.dict(os.environ, {"CARBONDOCK_LOG_LEVEL": "WARNING"}, clear=False):
            logger3 = configure_terminal_logging(stream=buf)
            self.assertEqual(logger3.level, logging.WARNING)

        # Reset back to INFO and verify lifecycle helpers
        configure_terminal_logging("INFO", stream=buf)
        log_startup_environment(
            "1.2.0",
            mode="gui",
            fonts_loaded=["IBM Plex Sans", "IBM Plex Mono"],
            webengine_ok=False,
            webengine_error="offscreen mode",
        )
        log_project_event("created", name="demo", path=REPO_ROOT, project_id="proj-1")
        log_shutdown(0)

        out = buf.getvalue()
        self.assertIn("CarbonDock v1.2.0 starting", out)
        self.assertIn("IBM Plex Mono, IBM Plex Sans", out)
        self.assertIn("fallback mode (offscreen mode)", out)
        self.assertIn("Project created (name=demo, id=proj-1", out)
        self.assertIn("CarbonDock exiting (code=0).", out)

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

        _ensure_qapp()
        from carbondock.gui.main_window import MainWindow

        win = MainWindow(config=CarbonDockConfig())
        try:
            self.assertIsInstance(win.selection, SelectionStore)
        finally:
            win.close()

    def test_no_visible_offline_ui_labels_and_dark_viewport_stage(self) -> None:
        html_dark = build_3dmol_html(dark=True, inline_js=False)
        self.assertIn("#0F1419", html_dark)
        self.assertNotIn("#0F172A", html_dark)

        for rel in ("viewer_3d.py", "results_tab.py", "start_lobby.py"):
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


if __name__ == "__main__":
    unittest.main()
