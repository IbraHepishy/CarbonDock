from pathlib import Path
import tempfile
import unittest

from carbondock.core.paths import ToolRegistry, check_python_dependencies


class TestPaths(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
