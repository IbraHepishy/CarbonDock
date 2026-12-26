"""Tests for configuration, ToolRegistry discovery, installer plans, downloads, and packaging specs."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from carbondock.core.config import CarbonDockConfig, get_default_config_path
from carbondock.core.paths import ToolRegistry, check_python_dependencies
import importlib.util
import sys
import types
from unittest.mock import patch
from carbondock.cli import main as cli_main
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingBox, LigandDescriptors, LigandItem, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.engines.base import DockingJob
from carbondock.engines.vina_engine import VinaEngine
import contextlib
import io
import json
import logging
import os
import urllib.error
from carbondock.chemistry.pdb_fetch import (
    fetch_alphafold_from_ebi,
    is_uniprot_id,
    normalize_uniprot_id,
)
from carbondock.chemistry.pockets import (
    PocketInfo,
    detect_and_rank_pockets,
    detect_pockets_consensus,
    merge_consensus_pockets,
    parse_p2rank_output,
)
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.citations import get_citation
from carbondock.core.installer import build_install_plan, install_component
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS, ToolRegistry
import zipfile
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
from carbondock.analysis.pose_audit import (
    AUDIT_DISCLAIMER,
    audit_pose,
    audit_project_poses,
    compute_contact_recovery,
    format_audit_tooltip,
)
from carbondock.analysis.rmsd import compute_heavy_atom_rmsd
from carbondock.chemistry.receptor_prep import (
    inspect_missing_receptor_features,
    repair_receptor_with_pdbfixer,
)
from carbondock.core.cache import DockingCache, compute_docking_cache_key, sha256_file
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_db import (
    load_project_db,
    query_compound_lineage,
    record_provenance,
    save_project_db,
)
from carbondock.core.project_io import create_project_dirs, load_project, save_project
from carbondock.core.repro import (
    export_reproducibility_bundle,
    format_citations_bibtex,
    generate_methods_paragraph,
    verify_reproducibility_bundle,
)
from carbondock.engines.ad4_engine import AD4Engine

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

    def test_load_missing_returns_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loaded = CarbonDockConfig.load(Path(tmp) / "nonexistent.json")
            self.assertEqual(loaded.pdb2pqr.forcefield, "AMBER")
            self.assertEqual(loaded.vina.exhaustiveness, 8)
            self.assertEqual(loaded.vina.seed, 42)
            self.assertEqual(loaded.ad4.ga_run, 10)
            self.assertTrue(loaded.protonation.enabled)
            self.assertEqual(loaded.protonation.program, "auto")

    def test_default_config_path_is_path(self) -> None:
        path = get_default_config_path()
        self.assertIsInstance(path, Path)
        self.assertEqual(path.name, "config.json")
        self.assertIn("carbondock", str(path).lower())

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

    def test_check_python_dependencies_returns_expected_keys(self) -> None:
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

    def test_constructor_recipe_and_workflow_assets(self) -> None:
        recipe_dir = REPO_ROOT / "packaging" / "constructor"
        construct_yaml = recipe_dir / "construct.yaml"
        post_sh = recipe_dir / "post_install.sh"
        post_bat = recipe_dir / "post_install.bat"
        workflow_yml = REPO_ROOT / ".github" / "workflows" / "release-installers.yml"

        for path in (construct_yaml, post_sh, post_bat, workflow_yml):
            self.assertTrue(path.is_file(), f"Missing packaging asset: {path}")

        yaml_text = construct_yaml.read_text(encoding="utf-8")
        self.assertIn("name: CarbonDock", yaml_text)
        self.assertIn("pyside6>=6.6", yaml_text)
        self.assertIn("qt6-webengine", yaml_text)
        self.assertIn("rdkit>=2024.3", yaml_text)
        self.assertIn("openbabel>=3.1.1", yaml_text)
        self.assertIn("vina>=1.2.5", yaml_text)
        self.assertIn("pymol-open-source", yaml_text)
        self.assertIn("installer_type: exe", yaml_text)
        self.assertIn("installer_type: pkg", yaml_text)
        self.assertIn("installer_type: sh", yaml_text)
        self.assertIn("extra_files:", yaml_text)

        sh_text = post_sh.read_text(encoding="utf-8")
        bat_text = post_bat.read_text(encoding="utf-8")
        for script_text in (sh_text, bat_text):
            self.assertIn("meeko>=0.5", script_text)
            self.assertIn("dimorphite-dl>=1.3", script_text)
            self.assertIn("pdb2pqr>=3.6", script_text)
            self.assertIn("pyKVFinder>=0.6", script_text)
            self.assertIn("plip>=2.3.0", script_text)
            self.assertIn("--no-index", script_text)

        wf_text = workflow_yml.read_text(encoding="utf-8")
        self.assertIn("ubuntu-latest", wf_text)
        self.assertIn("windows-latest", wf_text)
        self.assertTrue("macos-15" in wf_text or "macos-latest" in wf_text)
        self.assertIn("packaging/build_constructor.py", wf_text)

        cmd = build_constructor_command(recipe_dir=recipe_dir, output_dir=REPO_ROOT / "dist" / "installers")
        self.assertEqual(cmd[0], "constructor")
        self.assertEqual(cmd[1], str(recipe_dir))
        self.assertTrue(cmd[2].startswith("--output-dir="))
        self.assertEqual(_CONSTRUCTOR_MOD.main(["--dry-run", "--skip-wheel"]), 0)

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

        plan_gnina_win = build_install_plan("gnina", platform_name="win32")
        self.assertFalse(plan_gnina_win.supported)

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

if __name__ == "__main__":
    unittest.main()
