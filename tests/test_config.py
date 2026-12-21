from pathlib import Path
import tempfile
import unittest

from carbondock.core.config import CarbonDockConfig, get_default_config_path


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestConfig(unittest.TestCase):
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
            self.assertEqual(loaded.vina.exhaustiveness, 32)
            self.assertEqual(loaded.vina.seed, 42)
            self.assertEqual(loaded.ad4.ga_run, 10)
            self.assertTrue(loaded.protonation.enabled)
            self.assertEqual(loaded.protonation.program, "obabel")

    def test_default_config_path_is_path(self) -> None:
        path = get_default_config_path()
        self.assertIsInstance(path, Path)
        self.assertEqual(path.name, "config.json")
        self.assertIn("carbondock", str(path).lower())


if __name__ == "__main__":
    unittest.main()
