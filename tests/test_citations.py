from pathlib import Path
import tempfile
import unittest

from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.citations import (
    collect_used_citations,
    export_citations_txt,
    get_citation,
)
from carbondock.core.models import (
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS
from carbondock.core.project_io import load_project, save_project


class TestCitations(unittest.TestCase):
    def test_all_environment_tools_and_packages_have_citations(self) -> None:
        cd_cit = get_citation("CarbonDock")
        self.assertIsNotNone(cd_cit)
        self.assertEqual(cd_cit.key, "carbondock")
        self.assertFalse(cd_cit.is_paper)
        self.assertIn("Hepishy", cd_cit.citation)
        self.assertEqual(cd_cit.url, "https://github.com/IbraHepishy/CarbonDock")
        for tool in KNOWN_TOOLS:
            entry = get_citation(tool)
            self.assertIsNotNone(entry, f"Missing citation entry for tool: {tool}")
            self.assertTrue(entry.citation.strip())
            self.assertTrue(entry.url.startswith("https://"))

        for pkg in _PYTHON_DEPS:
            entry = get_citation(pkg)
            self.assertIsNotNone(entry, f"Missing citation entry for package: {pkg}")
            self.assertTrue(entry.citation.strip())
            self.assertTrue(entry.url.startswith("https://"))

        pandas_cit = get_citation("pandas")
        self.assertIsNotNone(pandas_cit)
        self.assertEqual(pandas_cit.url, "https://pandas.pydata.org/")
        self.assertFalse(pandas_cit.is_paper)

    def test_collect_used_citations_vina_only_excludes_unused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="VinaOnly",
                location=root,
                program=DockingProgram.VINA,
                mode=DockingMode.SIMPLE,
                target=Receptor(name="rec", source_path=root / "rec.pdbqt", needs_preparation=False),
                ligands=[
                    LigandItem(
                        id="lig_0001",
                        name="lig1",
                        source_path=root / "lig1.pdbqt",
                        format="pdbqt",
                        needs_preparation=False,
                        status=LigandStatus.COMPLETED,
                        target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.4)],
                    )
                ],
            )
            keys = [e.key for e in collect_used_citations(proj)]
            self.assertIn("vina", keys)
            # Website-only entries like carbondock are excluded from papers_only exports
            self.assertNotIn("carbondock", keys)
            all_keys = [e.key for e in collect_used_citations(proj, papers_only=False)]
            self.assertIn("carbondock", all_keys)
            for unused in ("smina", "gnina", "autodock4", "autodock4zn", "plip", "fpocket", "pdb2pqr", "xlsxwriter"):
                self.assertNotIn(unused, keys)

    def test_collect_and_export_citations_gnina_plip_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="GninaSeries",
                location=root,
                program=DockingProgram.GNINA,
                mode=DockingMode.BATCH,
                target=Receptor(
                    name="4asd",
                    source_path=root / "4asd.pdb",
                    pqr_path=root / "4asd_h.pqr",
                ),
            )
            proj.record_tool("pdb2pqr")
            proj.record_tool("rdkit")
            proj.record_tool("pykvfinder")
            proj.record_tool("pyKVFinder")  # duplicate alias should deduplicate

            rep = PLIPReport(ligand_id="lig_0001", ligand_name="BAX", receptor_name="4asd", pose_id=1)
            entries = collect_used_citations(proj, reports=[rep], include_xlsx=True)
            keys = [e.key for e in entries]
            self.assertEqual(len(keys), len(set(keys)))
            for expected in ("gnina", "pdb2pqr", "pykvfinder", "plip", "obabel"):
                self.assertIn(expected, keys)
            # Unused engines/tools AND website-only packages must be excluded from paper citations export
            for excluded in ("carbondock", "vina", "smina", "autodock4", "fpocket", "pymol", "rdkit", "meeko", "lxml", "xlsxwriter", "pandas", "pyside6"):
                self.assertNotIn(excluded, keys)

            cit_file = export_citations_txt(
                proj,
                root / "exports" / "citations.txt",
                reports=[rep],
                include_xlsx=True,
            )
            self.assertTrue(cit_file.is_file())
            txt = cit_file.read_text(encoding="utf-8")
            self.assertIn("CarbonDock — Citations for Used Scientific Tools", txt)
            self.assertIn("GNINA", txt)
            self.assertIn("https://doi.org/10.1186/s13321-021-00522-2", txt)
            self.assertIn("PLIP", txt)
            self.assertNotIn("XlsxWriter", txt)
            self.assertNotIn("RDKit", txt)
            self.assertNotIn("lxml", txt)
            self.assertNotIn("fpocket", txt)

    def test_project_used_tools_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(name="ProvenanceProj", location=root, program=DockingProgram.AD4ZN)
            proj.record_tool("pdb2pqr")
            proj.record_tool("pyKVFinder")
            proj.record_tool("plip")
            saved = save_project(proj)
            loaded = load_project(saved)
            self.assertEqual(loaded.used_tools, ["pdb2pqr", "pyKVFinder", "plip"])
            keys = [e.key for e in collect_used_citations(loaded)]
            self.assertIn("autodock4", keys)
            self.assertIn("autodock4zn", keys)
            self.assertIn("pdb2pqr", keys)
            self.assertIn("pykvfinder", keys)
            self.assertIn("plip", keys)


if __name__ == "__main__":
    unittest.main()
