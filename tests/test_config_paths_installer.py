"""Tests for configuration, ToolRegistry discovery, installer plans, downloads, and packaging specs."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from carbondock.core.config import CarbonDockConfig, get_default_config_path
from carbondock.core.paths import ToolRegistry, check_python_dependencies
import importlib.util
import sys
from unittest.mock import patch
from carbondock.cli import main as cli_main
import contextlib
import io
from carbondock.core.citations import get_citation
from carbondock.core.installer import build_install_plan, install_component
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS

REPO_ROOT = Path(__file__).resolve().parents[1]

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_BUILD_SPEC = importlib.util.spec_from_file_location(
    "carbondock_build_pyinstaller",
    REPO_ROOT / "packaging" / "build_pyinstaller.py",
)
assert _BUILD_SPEC is not None and _BUILD_SPEC.loader is not None
_BUILD_MOD = importlib.util.module_from_spec(_BUILD_SPEC)
_BUILD_SPEC.loader.exec_module(_BUILD_MOD)
build_pyinstaller_command = _BUILD_MOD.build_pyinstaller_command

_CONSTRUCTOR_SPEC = importlib.util.spec_from_file_location(
    "carbondock_build_constructor",
    REPO_ROOT / "packaging" / "build_constructor.py",
)
assert _CONSTRUCTOR_SPEC is not None and _CONSTRUCTOR_SPEC.loader is not None
_CONSTRUCTOR_MOD = importlib.util.module_from_spec(_CONSTRUCTOR_SPEC)
_CONSTRUCTOR_SPEC.loader.exec_module(_CONSTRUCTOR_MOD)
build_constructor_command = _CONSTRUCTOR_MOD.build_constructor_command

class TestConfigPathsInstaller(unittest.TestCase):
    def test_defaults_and_json_roundtrip(self) -> None:
        cfg = CarbonDockConfig()
        cfg.vina.exhaustiveness = 16
        cfg.vina.seed = 12345
        cfg.plip.generate_pse = True
        cfg.batch.max_parallel_ligands = 4

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "sub" / "config.json"
            saved = cfg.save(cfg_path)
            self.assertEqual(saved, cfg_path)
            loaded = CarbonDockConfig.load(cfg_path)
            self.assertEqual(loaded.vina.exhaustiveness, 16)
            self.assertEqual(loaded.vina.seed, 12345)
            self.assertTrue(loaded.plip.generate_pse)
            self.assertEqual(loaded.batch.max_parallel_ligands, 4)
            self.assertEqual(loaded.pdb2pqr.forcefield, "AMBER")

            cfg.vina.seed = None
            cfg.save(cfg_path)
            loaded_random = CarbonDockConfig.load(cfg_path)
            self.assertIsNone(loaded_random.vina.seed)

            missing = CarbonDockConfig.load(Path(tmp) / "nonexistent.json")
            self.assertEqual(missing.pdb2pqr.forcefield, "AMBER")
            self.assertEqual(missing.vina.exhaustiveness, 8)
            self.assertEqual(missing.vina.seed, 42)
            self.assertEqual(missing.ad4.ga_run, 20)
            self.assertEqual(missing.ad4.seed, 42)
            self.assertLessEqual(missing.vina.cpu, 8)
            self.assertTrue(missing.protonation.enabled)
            self.assertEqual(missing.protonation.program, "auto")

        default_cfg_path = get_default_config_path()
        self.assertIsInstance(default_cfg_path, Path)
        self.assertEqual(default_cfg_path.name, "config.json")
        self.assertIn("carbondock", str(default_cfg_path).lower())

    def test_tool_registry_discover_all_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_vina = Path(tmp) / "vina"
            fake_vina.write_text("#!/bin/sh\n", encoding="utf-8")
            reg = ToolRegistry(overrides={"vina": fake_vina})
            discovered = reg.discover_all()
            self.assertEqual(discovered["vina"], fake_vina)
            self.assertIn("autodock4", discovered)
            self.assertIn("AD4Zn.dat", discovered)
            self.assertIsNotNone(discovered["AD4Zn.dat"])
            self.assertTrue(discovered["AD4Zn.dat"].is_file())
        deps = check_python_dependencies()
        for key in ["PySide6", "Bio", "rdkit", "meeko", "openbabel", "plip", "vina"]:
            self.assertIn(key, deps)

    def test_windows_search_dirs_prefer_library_bin_over_scripts(self) -> None:
        import sys
        from unittest.mock import patch

        reg = ToolRegistry()
        py_dir = Path(sys.executable).resolve().parent
        with patch.object(sys, "platform", "win32"):
            dirs = reg._search_dirs()
        lib_bin = py_dir / "Library" / "bin"
        scripts = py_dir / "Scripts"
        self.assertIn(lib_bin, dirs)
        self.assertIn(scripts, dirs)
        self.assertLess(dirs.index(lib_bin), dirs.index(scripts))

    def test_config_tool_paths_persistence_and_registry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_smina = tmp_path / "custom_smina"
            fake_smina.write_text("#!/bin/sh\n", encoding="utf-8")
            cfg_file = tmp_path / "config.json"

            cfg = CarbonDockConfig()
            cfg.tool_paths["smina"] = str(fake_smina)
            cfg.save(cfg_file)

            loaded = CarbonDockConfig.load(cfg_file)
            self.assertEqual(loaded.tool_paths["smina"], str(fake_smina))

            reg = ToolRegistry.from_config(loaded)
            self.assertEqual(reg.find_executable("smina"), fake_smina)

    def test_scan_directory_and_missing_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "nested" / "bin"
            sub.mkdir(parents=True)
            smina_bin = sub / ("smina.exe" if sys.platform == "win32" else "smina")
            ad4zn = root / "AD4Zn.dat"
            smina_bin.write_text("", encoding="utf-8")
            ad4zn.write_text("AD4Zn params\n", encoding="utf-8")

            reg = ToolRegistry()
            with patch.object(reg, "find_executable", return_value=None):
                with patch("carbondock.core.paths.has_python_vina", return_value=False):
                    self.assertEqual(reg.missing_tools(["vina", "smina"]), ["vina", "smina"])
                with patch("carbondock.core.paths.has_python_vina", return_value=True):
                    self.assertEqual(reg.missing_tools(["vina", "smina"]), ["smina"])

            found = reg.scan_directory(root)
            self.assertEqual(found.get("smina"), smina_bin)
            self.assertEqual(found.get("AD4Zn.dat"), ad4zn)
            self.assertEqual(reg.find_executable("smina"), smina_bin)
            self.assertEqual(reg.find_ad4zn_dat(), ad4zn)

    def test_pyinstaller_command_bundles_bin_and_excludes_gnina(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src" / "carbondock" / "data").mkdir(parents=True)
            (root / "src" / "carbondock" / "__main__.py").write_text("", encoding="utf-8")
            (root / "src" / "carbondock" / "data" / "AD4Zn.dat").write_text("", encoding="utf-8")

            linux_bin = root / "bin" / "linux"
            linux_bin.mkdir(parents=True)
            for name in ("vina", "smina", "gnina"):
                (linux_bin / name).write_text("", encoding="utf-8")

            win_bin = root / "bin" / "win"
            win_bin.mkdir(parents=True)
            for name in ("vina.exe", "smina.exe", "gnina.exe"):
                (win_bin / name).write_text("", encoding="utf-8")

            cmd_linux = build_pyinstaller_command(platform_tag="linux", repo_root=root)
            joined_linux = "\n".join(cmd_linux)
            self.assertIn("bin/linux", joined_linux)
            self.assertIn("smina:bin/linux", joined_linux)
            self.assertIn("vina:bin/linux", joined_linux)
            self.assertNotIn("gnina", joined_linux)

            cmd_win = build_pyinstaller_command(platform_tag="win", repo_root=root)
            joined_win = "\n".join(cmd_win)
            self.assertIn("smina.exe;bin/win", joined_win)
            self.assertIn("vina.exe;bin/win", joined_win)
            self.assertNotIn("gnina", joined_win.lower())

        # Real repo icon bundling check
        real_win = " ".join(build_pyinstaller_command(platform_tag="win", repo_root=REPO_ROOT))
        real_linux = " ".join(build_pyinstaller_command(platform_tag="linux", repo_root=REPO_ROOT))
        self.assertIn("carbondock_icon.ico", real_win)
        self.assertIn("carbondock_icon.png", real_win)
        self.assertIn("--icon=", real_win)
        self.assertIn("carbondock_icon.png", real_linux)

    def test_constructor_recipe_and_workflow_assets(self) -> None:
        recipe_dir = REPO_ROOT / "packaging" / "constructor"
        construct_yaml = recipe_dir / "construct.yaml"
        post_sh = recipe_dir / "post_install.sh"
        post_bat = recipe_dir / "post_install.bat"
        pre_uninst_bat = recipe_dir / "pre_uninstall.bat"
        workflow_yml = REPO_ROOT / ".github" / "workflows" / "release-installers.yml"

        for path in (construct_yaml, post_sh, post_bat, pre_uninst_bat, workflow_yml):
            self.assertTrue(path.is_file(), f"Missing packaging asset: {path}")

        yaml_text = construct_yaml.read_text(encoding="utf-8")
        self.assertIn("name: CarbonDock", yaml_text)
        self.assertIn("icon_image:", yaml_text)
        self.assertIn("pre_uninstall: pre_uninstall.bat", yaml_text)
        self.assertIn("carbondock_icon.ico", yaml_text)
        self.assertIn("carbondock_icon.png", yaml_text)
        self.assertIn("rdkit>=2024.3", yaml_text)
        self.assertIn("openbabel>=3.2", yaml_text)
        self.assertIn("vina>=1.2.5", yaml_text)
        self.assertIn("micromamba", yaml_text)
        self.assertIn("libblas=*=*openblas", yaml_text)
        self.assertIn("prune_prefix.py", yaml_text)
        # Tier 2 slim base: heavy optional/duplicate Conda specs moved to PyPI or isolated plugins
        self.assertNotIn("pymol-open-source", yaml_text)
        self.assertNotIn("pandas", yaml_text)
        self.assertNotIn("qt6-webengine", yaml_text)
        self.assertIn("installer_type: exe", yaml_text)
        self.assertIn("installer_type: pkg", yaml_text)
        self.assertIn("installer_type: sh", yaml_text)
        self.assertIn("extra_files:", yaml_text)

        sh_text = post_sh.read_text(encoding="utf-8")
        bat_text = post_bat.read_text(encoding="utf-8")
        for script_text in (sh_text, bat_text):
            self.assertIn("PySide6-WebEngine>=6.6", script_text)
            self.assertIn("meeko>=0.5", script_text)
            self.assertIn("dimorphite-dl>=1.3", script_text)
            self.assertIn("pdb2pqr>=3.6", script_text)
            self.assertIn("pyKVFinder>=0.6", script_text)
            self.assertIn("plip>=2.3.0", script_text)
            self.assertIn("--no-index", script_text)
            self.assertIn("--no-deps", script_text)
            self.assertIn("--no-cache-dir", script_text)
            self.assertIn("prune_prefix.py", script_text)
        self.assertIn('rm -rf "${WHEEL_DIR}"', sh_text)
        self.assertIn('rmdir /S /Q "%WHEEL_DIR%"', bat_text)

        # Windows shortcuts, launcher, Qt6 plugin path, and .cdock file association
        for token in (
            "launch_carbondock.pyw",
            "QT_PLUGIN_PATH",
            "CreateShortcut",
            "SpecialFolders",
            "carbondock_icon.ico",
            "CarbonDock.Project",
        ):
            self.assertIn(token, bat_text)

        uninst_text = pre_uninst_bat.read_text(encoding="utf-8")
        self.assertIn("carbondock_shortcuts.txt", uninst_text)
        self.assertIn("CarbonDock.Project", uninst_text)

        wf_text = workflow_yml.read_text(encoding="utf-8")
        self.assertIn("ubuntu-latest", wf_text)
        self.assertIn("windows-latest", wf_text)
        self.assertTrue("macos-15" in wf_text or "macos-latest" in wf_text)
        self.assertIn("packaging/build_constructor.py", wf_text)
        self.assertIn("--extra-bin-dir staged_bins", wf_text)
        self.assertIn("ccsb-scripps/AutoDock4", wf_text)
        self.assertIn("ccsb-scripps/AutoGrid", wf_text)
        self.assertIn("pillow", wf_text)
        self.assertIn("actions: write", wf_text)
        self.assertIn("retention-days: 1", wf_text)
        self.assertIn("deleteArtifact", wf_text)

        cmd = build_constructor_command(recipe_dir=recipe_dir, output_dir=REPO_ROOT / "dist" / "installers")
        self.assertEqual(cmd[0], "constructor")
        self.assertEqual(cmd[1], str(recipe_dir))
        self.assertTrue(cmd[2].startswith("--output-dir="))
        self.assertEqual(_CONSTRUCTOR_MOD.main(["--dry-run", "--skip-wheel"]), 0)

    def test_prune_prefix_removes_bloat_and_preserves_carbondock_and_enus(self) -> None:
        prune_spec = importlib.util.spec_from_file_location(
            "carbondock_prune_prefix",
            REPO_ROOT / "packaging" / "constructor" / "prune_prefix.py",
        )
        assert prune_spec is not None and prune_spec.loader is not None
        prune_mod = importlib.util.module_from_spec(prune_spec)
        prune_spec.loader.exec_module(prune_mod)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Bloat items to remove
            for rel in (
                "include/foo.h",
                "Library/include/bar.h",
                "lib/libQt6QmlDom.a",
                "Library/lib/libfoo.lib",
                "share/RDKit/Contrib/demo.py",
                "share/doc/pkg/README",
                "lib/cmake/Pkg/PkgConfig.cmake",
                "Lib/test/test_a.py",
                "Lib/site-packages/numpy/tests/test_x.py",
                "Lib/site-packages/PySide6/translations/qt_fr.qm",
                "Lib/site-packages/PySide6/resources/qtwebengine_locales/fr.pak",
                "Lib/site-packages/PySide6/designer.exe",
            ):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x" * 128)

            # Must-keep items
            keep_enus = root / "Lib/site-packages/PySide6/resources/qtwebengine_locales/en-US.pak"
            keep_enus.parent.mkdir(parents=True, exist_ok=True)
            keep_enus.write_bytes(b"enus")
            keep_cd = root / "Lib/site-packages/carbondock/tests/keep.py"
            keep_cd.parent.mkdir(parents=True, exist_ok=True)
            keep_cd.write_bytes(b"keep")

            stats = prune_mod.prune_prefix(root)
            self.assertGreater(sum(stats.values()), 0)
            self.assertFalse((root / "include").exists())
            self.assertFalse((root / "lib/libQt6QmlDom.a").exists())
            self.assertFalse((root / "Library/lib/libfoo.lib").exists())
            self.assertFalse((root / "share/RDKit/Contrib").exists())
            self.assertFalse((root / "Lib/site-packages/numpy/tests").exists())
            self.assertFalse((root / "Lib/site-packages/PySide6/resources/qtwebengine_locales/fr.pak").exists())
            self.assertFalse((root / "Lib/site-packages/PySide6/designer.exe").exists())
            self.assertTrue(keep_enus.is_file())
            self.assertTrue(keep_cd.is_file())

    def test_cli_set_tool_and_scan_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "carbondock_config.json"
            smina_file = root / ("smina.exe" if sys.platform == "win32" else "smina")
            smina_file.write_text("", encoding="utf-8")
            scan_dir = root / "tools"
            scan_dir.mkdir()
            ad4 = scan_dir / ("autodock4.exe" if sys.platform == "win32" else "autodock4")
            ad4.write_text("", encoding="utf-8")

            with patch("carbondock.core.config.get_default_config_path", return_value=cfg_path):
                rc1 = cli_main(["set-tool", "smina", str(smina_file)])
                self.assertEqual(rc1, 0)
                rc2 = cli_main(["scan-tools", str(scan_dir)])
                self.assertEqual(rc2, 0)

            loaded = CarbonDockConfig.load(cfg_path)
            self.assertEqual(Path(loaded.tool_paths["smina"]), smina_file.resolve())
            self.assertEqual(Path(loaded.tool_paths["autodock4"]), ad4.resolve())

    def test_installer_plans_and_mocked_download(self) -> None:
        self.assertIn("p2rank", KNOWN_TOOLS)
        self.assertIn("gemmi", _PYTHON_DEPS)
        for key in ("p2rank", "gemmi", "posebusters", "spyrmsd", "dimorphite-dl", "admet-ai", "alphafold"):
            self.assertIsNotNone(get_citation(key), f"Missing citation for {key}")

        plan_vina_win = build_install_plan("vina", platform_name="win32")
        self.assertTrue(plan_vina_win.supported)
        self.assertTrue(plan_vina_win.download_url.endswith(".exe"))

        with patch("platform.machine", return_value="arm64"):
            plan_vina_mac_arm = build_install_plan("vina", platform_name="darwin")
        self.assertIn("mac_aarch64", plan_vina_mac_arm.download_url)

        for plat in ("win32", "darwin", "linux"):
            smina_plan = build_install_plan("smina", platform_name=plat)
            self.assertTrue(smina_plan.supported)
            self.assertEqual(smina_plan.method, "isolated_conda")

        pymol_plan = build_install_plan("pymol", platform_name="win32")
        self.assertTrue(pymol_plan.supported)
        self.assertEqual(pymol_plan.method, "isolated_conda")

        plan_gnina_win = build_install_plan("gnina", platform_name="win32")
        self.assertTrue(plan_gnina_win.supported)
        self.assertEqual(plan_gnina_win.method, "wsl2_runtime")

        plan_fpocket_win = build_install_plan("fpocket", platform_name="win32")
        self.assertTrue(plan_fpocket_win.supported)
        self.assertEqual(plan_fpocket_win.method, "wsl2_runtime")

        plan_gnina_mac = build_install_plan("gnina", platform_name="darwin")
        self.assertFalse(plan_gnina_mac.supported)

        plan_p2rank = build_install_plan("p2rank", platform_name="linux")
        self.assertTrue(plan_p2rank.supported)
        self.assertEqual(plan_p2rank.method, "github_release")

        plan_gemmi = build_install_plan("gemmi", platform_name="linux")
        self.assertEqual(plan_gemmi.method, "pip")

        plan_admet = build_install_plan("admet-ai", platform_name="linux")
        self.assertEqual(plan_admet.method, "isolated_venv")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "cfg.json"
            cfg = CarbonDockConfig()
            reg = ToolRegistry()

            def _fake_dl(_url: str, dest: Path, on_output=None, **_kwargs):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text("#!/bin/sh\n", encoding="utf-8")
                return dest

            with patch("carbondock.core.installer.get_tools_install_dir", return_value=root / "tools"), \
                 patch("carbondock.core.installer._download_file", side_effect=_fake_dl), \
                 patch.object(CarbonDockConfig, "save", return_value=cfg_path):
                res = install_component("vina", config=cfg, tools=reg, platform_name="linux")
            self.assertTrue(res.ok)
            self.assertIn("vina", cfg.tool_paths)
            self.assertIn("vina", reg.overrides)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["install-tool", "p2rank", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("P2Rank", buf.getvalue())

    def test_p2rank_nested_and_directory_override_discovery_and_scipy(self) -> None:
        self.assertIn("scipy", _PYTHON_DEPS)
        self.assertIsNotNone(get_citation("scipy"))
        scipy_plan = build_install_plan("scipy", platform_name="linux")
        self.assertTrue(scipy_plan.supported)
        self.assertEqual(scipy_plan.method, "pip")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) Direct prank binary in extra search dir (e.g. conda/bin)
            bin_dir = root / "conda_bin"
            bin_dir.mkdir()
            direct_prank = bin_dir / "prank"
            direct_prank.write_text("#!/bin/sh\n", encoding="utf-8")
            reg_direct = ToolRegistry(extra_search_dirs=[bin_dir])
            self.assertEqual(reg_direct.resolve_tool("p2rank").resolve(), direct_prank.resolve())

            # 2) Nested p2rank_2.4.2/prank folder inside a searched tools/bin directory
            tools_dir = root / "tools"
            nested_dir = tools_dir / "p2rank" / "p2rank_2.4.2"
            nested_dir.mkdir(parents=True)
            nested_prank = nested_dir / "prank"
            nested_prank.write_text("#!/bin/sh\n", encoding="utf-8")
            reg_nested = ToolRegistry(extra_search_dirs=[tools_dir])
            with patch("carbondock.core.config.get_default_config_path", return_value=root / "cfg.json"), \
                 patch.object(ToolRegistry, "find_executable", return_value=None):
                self.assertEqual(reg_nested.resolve_tool("p2rank").resolve(), nested_prank.resolve())

            # 3) Directory override pointing to p2rank_2.4.2/
            reg_ov = ToolRegistry(overrides={"p2rank": nested_dir})
            self.assertEqual(reg_ov.resolve_tool("p2rank").resolve(), nested_prank.resolve())

    def test_download_file_resume_verification_and_progress_bar(self) -> None:
        from carbondock.core.installer import _download_file

        class _FakeResp:
            def __init__(self, payload: bytes, status: int, content_len: int) -> None:
                self._buf = io.BytesIO(payload)
                self.status = status
                self.headers = {"Content-Length": str(content_len)}

            def read(self, n: int = -1) -> bytes:
                return self._buf.read(n)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "p2rank_release.tar.gz"
            part = dest.with_name(dest.name + ".part")
            part.write_bytes(b"HELLO_")
            seen_range: list[str | None] = []
            logs: list[str] = []

            def _fake_open(req, timeout=60):
                seen_range.append(req.get_header("Range"))
                return _FakeResp(b"WORLD", status=206, content_len=5)

            with patch("urllib.request.urlopen", side_effect=_fake_open):
                out = _download_file("https://example.invalid/file.tar.gz", dest, on_output=logs.append)
            self.assertEqual(seen_range, ["bytes=6-"])
            self.assertEqual(out, dest)
            self.assertEqual(dest.read_bytes(), b"HELLO_WORLD")
            self.assertFalse(part.exists())
            self.assertTrue(any("100%" in ln for ln in logs))

            # Truncated stream retries and never promotes incomplete bytes to dest
            dest2 = Path(tmp) / "bad.tar.gz"
            calls = [0]

            def _fake_trunc(_req, timeout=60):
                calls[0] += 1
                return _FakeResp(b"SHORT", status=200, content_len=100)

            with patch("urllib.request.urlopen", side_effect=_fake_trunc):
                with self.assertRaises(RuntimeError):
                    _download_file("https://example.invalid/bad.tar.gz", dest2, max_retries=1)
            self.assertFalse(dest2.exists())
            self.assertGreaterEqual(calls[0], 2)

    def test_pdbfixer_installer_plan_and_citation(self) -> None:
        from carbondock.core.citations import get_citation
        from carbondock.core.installer import INSTALLABLE_KEYS, build_install_plan

        self.assertIn("pdbfixer", INSTALLABLE_KEYS)
        plan = build_install_plan("pdbfixer")
        self.assertTrue(plan.supported)
        self.assertEqual(plan.method, "conda")
        self.assertIn("pdbfixer", plan.command)
        self.assertIn("openmm", plan.command)
        cit = get_citation("pdbfixer")
        self.assertIsNotNone(cit)
        self.assertIn("Eastman", cit.short_ref)

    def test_micromamba_unix_prefix_discovery_and_isolated_conda_reinstall(self) -> None:
        from carbondock.core.installer import (
            _active_conda_prefix,
            _discover_isolated_binary,
            _find_conda_exe,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()

            # 1) Unix layout: <prefix>/bin/python + <prefix>/bin/micromamba + <prefix>/conda-meta
            unix_prefix = root / "unix_env"
            (unix_prefix / "bin").mkdir(parents=True)
            (unix_prefix / "conda-meta").mkdir(parents=True)
            unix_py = unix_prefix / "bin" / "python"
            unix_py.write_text("", encoding="utf-8")
            unix_mm = unix_prefix / "bin" / "micromamba"
            unix_mm.write_text("", encoding="utf-8")
            with patch.object(sys, "executable", str(unix_py)), patch.dict("os.environ", {"CONDA_PREFIX": ""}, clear=False):
                self.assertEqual(Path(_find_conda_exe() or "").resolve(), unix_mm)
                self.assertEqual(Path(_active_conda_prefix() or "").resolve(), unix_prefix)

            # 2) Windows layout: <prefix>/python.exe + <prefix>/Library/bin/micromamba.exe + <prefix>/conda-meta
            win_prefix = root / "win_env"
            (win_prefix / "Library" / "bin").mkdir(parents=True)
            (win_prefix / "conda-meta").mkdir(parents=True)
            win_py = win_prefix / "python.exe"
            win_py.write_text("", encoding="utf-8")
            win_mm = win_prefix / "Library" / "bin" / "micromamba.exe"
            win_mm.write_text("", encoding="utf-8")
            with patch.object(sys, "executable", str(win_py)), patch.dict("os.environ", {"CONDA_PREFIX": ""}, clear=False):
                self.assertEqual(Path(_find_conda_exe() or "").resolve(), win_mm)
                self.assertEqual(Path(_active_conda_prefix() or "").resolve(), win_prefix)

            # 3) Flexible binary lookup finds Scripts/pymol.exe on win32
            pymol_env = root / "pymol_env"
            (pymol_env / "Scripts").mkdir(parents=True)
            pymol_exe = pymol_env / "Scripts" / "pymol.exe"
            pymol_exe.write_text("", encoding="utf-8")
            self.assertEqual(_discover_isolated_binary(pymol_env, "pymol", "win32"), pymol_exe)

            # 4) Isolated conda reinstall clears stale env, creates MAMBA_ROOT_PREFIX, cleans pkgs cache, persists path
            tools_dir = root / "tools"
            plugins_dir = root / "plugins"
            stale_env = tools_dir / "smina_env"
            (stale_env / "stale_marker").mkdir(parents=True)
            stale_file = stale_env / "stale_marker" / "old.txt"
            stale_file.write_text("old", encoding="utf-8")

            seen_env: list[dict[str, str] | None] = []

            def _fake_run_cmd(_cmd, env=None, **_kwargs):
                seen_env.append(env)
                self.assertFalse(stale_file.exists(), "Stale isolated env should be removed before create")
                assert env is not None
                mm_root = Path(env["MAMBA_ROOT_PREFIX"])
                self.assertTrue(mm_root.is_dir())
                pkgs_dir = mm_root / "pkgs"
                pkgs_dir.mkdir(parents=True, exist_ok=True)
                (pkgs_dir / "cached.conda").write_bytes(b"pkg")
                bin_out = stale_env / "bin" / "smina"
                bin_out.parent.mkdir(parents=True, exist_ok=True)
                bin_out.write_text("#!/bin/sh\n", encoding="utf-8")
                return 0, "ok"

            cfg = CarbonDockConfig()
            reg = ToolRegistry()
            with patch("carbondock.core.installer.get_tools_install_dir", return_value=tools_dir), \
                 patch("carbondock.core.installer.get_plugins_install_dir", return_value=plugins_dir), \
                 patch("carbondock.core.installer._find_conda_exe", return_value=str(unix_mm)), \
                 patch("carbondock.core.installer._run_cmd", side_effect=_fake_run_cmd), \
                 patch.dict("os.environ", {"MAMBA_ROOT_PREFIX": ""}, clear=False), \
                 patch.object(CarbonDockConfig, "save", return_value=root / "cfg.json"):
                res = install_component("smina", config=cfg, tools=reg, platform_name="linux")

            self.assertTrue(res.ok)
            self.assertEqual(Path(cfg.tool_paths["smina"]), stale_env / "bin" / "smina")
            self.assertEqual(reg.overrides["smina"], stale_env / "bin" / "smina")
            self.assertFalse((plugins_dir / "mamba_root" / "pkgs").exists())

    def test_updater_semver_and_mocked_github_release(self) -> None:
        import json
        import urllib.error
        from carbondock.core.updater import check_for_github_update, is_newer_version, parse_semver

        self.assertEqual(parse_semver("v1.3.0"), (1, 3, 0))
        self.assertEqual(parse_semver("2.0"), (2, 0))
        self.assertTrue(is_newer_version("v1.4.0", "1.3.0"))
        self.assertFalse(is_newer_version("1.3.0", "v1.3.0"))
        self.assertFalse(is_newer_version("1.2.9", "1.3.0"))

        body = json.dumps(
            {
                "tag_name": "v9.9.0",
                "name": "CarbonDock v9.9.0",
                "html_url": "https://github.com/IbraHepishy/CarbonDock/releases/tag/v9.9.0",
                "body": "Test release notes",
                "published_at": "2026-12-29T00:00:00Z",
            }
        ).encode("utf-8")

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                self.close()

        with patch("urllib.request.urlopen", return_value=_FakeResp(body)):
            res = check_for_github_update("1.3.0")
        self.assertTrue(res.update_available)
        self.assertEqual(res.latest_version, "9.9.0")
        self.assertEqual(res.error, "")
        self.assertIn("v9.9.0", res.release_url)

        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            err_res = check_for_github_update("1.3.0")
        self.assertFalse(err_res.update_available)
        self.assertTrue(bool(err_res.error))

if __name__ == "__main__":
    unittest.main()
