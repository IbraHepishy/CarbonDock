from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from carbondock.cli import main as cli_main
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingBox, LigandDescriptors, LigandItem, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.engines.base import DockingJob
from carbondock.engines.vina_engine import VinaEngine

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


class ToolDiscoveryAndVinaApiTests(unittest.TestCase):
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

    def test_vina_engine_python_api_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rec_pdbqt = root / "rec.pdbqt"
            lig_pdbqt = root / "lig.pdbqt"
            out_dir = root / "out"
            rec_pdbqt.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00     0.000 C\n", encoding="utf-8")
            lig_pdbqt.write_text("HETATM    1  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00     0.000 C\n", encoding="utf-8")

            calls: list[tuple[str, object]] = []

            class FakeVina:
                def __init__(self, sf_name: str = "vina", cpu: int = 0, seed: int = 0) -> None:
                    calls.append(("init", (sf_name, cpu, seed)))

                def set_receptor(self, path: str) -> None:
                    calls.append(("receptor", path))

                def set_ligand_from_file(self, path: str) -> None:
                    calls.append(("ligand", path))

                def compute_vina_maps(self, center: list[float], box_size: list[float]) -> None:
                    calls.append(("maps", (center, box_size)))

                def dock(self, exhaustiveness: int = 8, n_poses: int = 10) -> None:
                    calls.append(("dock", (exhaustiveness, n_poses)))

                def write_poses(self, path: str, n_poses: int = 10, overwrite: bool = True) -> None:
                    calls.append(("write_poses", (path, n_poses, overwrite)))
                    Path(path).write_text(
                        "MODEL 1\n"
                        "REMARK VINA RESULT:   -8.200      0.000      0.000\n"
                        "HETATM    1  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00     0.000 C\n"
                        "ENDMDL\n",
                        encoding="utf-8",
                    )

                def score(self) -> list[float]:
                    calls.append(("score", True))
                    return [-6.75, -5.0, -1.75, 0.0, 0.0]

            fake_mod = types.ModuleType("vina")
            fake_mod.Vina = FakeVina  # type: ignore[attr-defined]
            fake_mod.__spec__ = importlib.util.spec_from_loader("vina", loader=None)

            reg = ToolRegistry()
            engine = VinaEngine(tools=reg)
            rec = Receptor(name="target", source_path=rec_pdbqt, prepared_pdbqt=rec_pdbqt)
            lig = LigandItem(
                id="lig1",
                name="lig1",
                source_path=lig_pdbqt,
                format="pdbqt",
                prepared_pdbqt=lig_pdbqt,
                descriptors=LigandDescriptors(heavy_atoms=10),
            )
            box = DockingBox(center=(1.0, 2.0, 3.0), size=(20.0, 20.0, 20.0))

            with patch.object(reg, "find_executable", return_value=None), patch.dict(sys.modules, {"vina": fake_mod}):
                outcome = engine.dock_job(DockingJob(ligand=lig, receptor=rec, box=box, output_dir=out_dir))
                self.assertTrue(outcome.ok, outcome.error)
                self.assertEqual(len(outcome.poses), 1)
                self.assertAlmostEqual(outcome.poses[0].affinity_kcal, -8.2)
                self.assertTrue(any(c[0] == "dock" for c in calls))
                self.assertIn(("init", ("vina", engine.config.cpu, 42)), calls)

                score_out = engine.dock_job(
                    DockingJob(ligand=lig, receptor=rec, box=box, output_dir=out_dir / "score", score_only=True)
                )
                self.assertTrue(score_out.ok, score_out.error)
                self.assertEqual(len(score_out.poses), 1)
                self.assertAlmostEqual(score_out.poses[0].affinity_kcal, -6.75)

                # Batch map reuse: docking 2 ligands sequentially with the same receptor + box computes maps once
                calls.clear()
                lig2 = LigandItem(
                    id="lig2",
                    name="lig2",
                    source_path=lig_pdbqt,
                    format="pdbqt",
                    prepared_pdbqt=lig_pdbqt,
                    descriptors=LigandDescriptors(heavy_atoms=10),
                )
                batch_engine = VinaEngine(tools=reg)
                outcomes = batch_engine.dock_batch(
                    [
                        DockingJob(ligand=lig, receptor=rec, box=box, output_dir=out_dir / "b1"),
                        DockingJob(ligand=lig2, receptor=rec, box=box, output_dir=out_dir / "b2"),
                    ],
                    max_workers=1,
                )
                self.assertEqual(len(outcomes), 2)
                self.assertTrue(all(o.ok for o in outcomes))
                self.assertEqual(sum(1 for c in calls if c[0] == "maps"), 1)
                self.assertEqual(sum(1 for c in calls if c[0] == "dock"), 2)

                # Changing the box invalidates the map cache and recomputes once
                box2 = DockingBox(center=(5.0, 2.0, 3.0), size=(22.0, 22.0, 22.0))
                out3 = batch_engine.dock_job(
                    DockingJob(ligand=lig2, receptor=rec, box=box2, output_dir=out_dir / "b3")
                )
                self.assertTrue(out3.ok)
                self.assertEqual(sum(1 for c in calls if c[0] == "maps"), 2)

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


if __name__ == "__main__":
    unittest.main()
