"""Phase 1A (v2.0.0-alpha) unit tests: consensus pockets, P2Rank plugin, installer, mmCIF & AlphaFold pLDDT."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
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
from carbondock.cli import main as cli_main
from carbondock.core.citations import get_citation
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import build_install_plan, install_component
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS, ToolRegistry


class TestPhase1ACore(unittest.TestCase):
    def test_consensus_pockets_only_uses_pykvfinder_and_fpocket(self) -> None:
        kv1 = PocketInfo(
            pocket_id="KAA",
            rank=1,
            backend="pyKVFinder",
            center=(10.0, 10.0, 10.0),
            dimensions=(12.0, 10.0, 10.0),
            volume=450.0,
            area=320.0,
            avg_depth=9.2,
            max_depth=14.1,
            hydropathy=0.35,
            residues=["A:ASP:112", "A:HIS:204", "A:PHE:210"],
        )
        kv_only = PocketInfo(
            pocket_id="KAB",
            rank=2,
            backend="pyKVFinder",
            center=(40.0, 40.0, 40.0),
            dimensions=(8.0, 8.0, 8.0),
            volume=180.0,
            residues=["A:LEU:300"],
        )
        fp1 = PocketInfo(
            pocket_id="pocket1",
            rank=1,
            backend="fpocket",
            center=(11.5, 9.8, 10.4),
            dimensions=(13.0, 11.0, 9.0),
            volume=510.0,
            druggability_score=0.84,
            residues=["A:ASP:112", "A:TYR:215"],
        )
        fp_only = PocketInfo(
            pocket_id="pocket2",
            rank=2,
            backend="fpocket",
            center=(-25.0, 5.0, 0.0),
            dimensions=(10.0, 10.0, 10.0),
            volume=260.0,
            druggability_score=0.61,
            residues=["A:VAL:50"],
        )

        merged = merge_consensus_pockets([kv1, kv_only], [fp1, fp_only])
        self.assertEqual(len(merged), 3)
        top = merged[0]
        # Agreed 2/2 pocket ranked first, taking best of both detectors
        self.assertEqual(top.agreement_count, 2)
        self.assertEqual(top.agreement_total, 2)
        self.assertEqual(top.backend, "consensus (pyKVFinder+fpocket)")
        self.assertAlmostEqual(top.volume, 450.0)
        self.assertAlmostEqual(top.avg_depth, 9.2)
        self.assertAlmostEqual(top.druggability_score, 0.84)
        self.assertEqual(set(top.residues), {"A:ASP:112", "A:HIS:204", "A:PHE:210", "A:TYR:215"})
        self.assertEqual(merged[1].agreement_count, 1)

        with tempfile.TemporaryDirectory() as tmp:
            pdb = Path(tmp) / "fake.pdb"
            pdb.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
            with patch("carbondock.chemistry.pockets.has_pykvfinder", return_value=True), \
                 patch("carbondock.chemistry.pockets.detect_pockets_pykvfinder", return_value=[kv1]), \
                 patch("carbondock.chemistry.pockets.detect_pockets_fpocket", return_value=[fp1]), \
                 patch("carbondock.chemistry.pockets.detect_pockets_p2rank", side_effect=AssertionError("P2Rank must NOT run in consensus")), \
                 patch.object(ToolRegistry, "find_executable", return_value=Path("/usr/bin/fpocket")):
                res = detect_pockets_consensus(pdb)
                self.assertEqual(res[0].agreement_count, 2)
                self.assertEqual(res[0].source_backends, ["pyKVFinder", "fpocket"])

    def test_p2rank_parser_and_standalone_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdb = root / "rec.pdb"
            pdb.write_text(
                "ATOM      1  CA  ASP A 112       1.000   2.000   3.000  1.00 20.00           C  \n"
                "ATOM      2  CA  HIS A 204       3.000   4.000   5.000  1.00 20.00           C  \nEND\n",
                encoding="utf-8",
            )
            pred_csv = root / "rec.pdb_predictions.csv"
            pred_csv.write_text(
                "name, rank, score, probability, sas_points, surf_atoms, center_x, center_y, center_z, residue_ids\n"
                "pocket1, 1, 14.2, 0.87, 92, 34, 2.0, 3.0, 4.0, A_112 A_204\n",
                encoding="utf-8",
            )
            pockets = parse_p2rank_output(pred_csv, pdb_path=pdb)
            self.assertEqual(len(pockets), 1)
            self.assertEqual(pockets[0].backend, "p2rank")
            self.assertAlmostEqual(pockets[0].druggability_score, 0.87)
            self.assertEqual(pockets[0].residues, ["A:ASP:112", "A:HIS:204"])

            with patch("carbondock.chemistry.pockets.detect_pockets_p2rank", return_value=pockets):
                ranked = detect_and_rank_pockets(pdb, backend="p2rank")
            self.assertEqual(ranked[0].backend, "p2rank")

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

    def test_mmcif_parsing_and_alphafold_plddt_warning(self) -> None:
        self.assertTrue(is_uniprot_id("P00533"))
        self.assertTrue(is_uniprot_id("AF:p00533"))
        self.assertEqual(normalize_uniprot_id("af:p00533"), "P00533")
        self.assertFalse(is_uniprot_id("4ASD"))

        cif_text = (
            "data_MINI\n"
            "loop_\n"
            "_atom_site.group_PDB\n"
            "_atom_site.id\n"
            "_atom_site.type_symbol\n"
            "_atom_site.label_atom_id\n"
            "_atom_site.label_alt_id\n"
            "_atom_site.label_comp_id\n"
            "_atom_site.label_asym_id\n"
            "_atom_site.label_seq_id\n"
            "_atom_site.Cartn_x\n"
            "_atom_site.Cartn_y\n"
            "_atom_site.Cartn_z\n"
            "_atom_site.occupancy\n"
            "_atom_site.B_iso_or_equiv\n"
            "ATOM 1 N N . ALA A 1 0.0 0.0 0.0 1.0 55.0\n"
            "ATOM 2 C CA . ALA A 1 1.4 0.0 0.0 1.0 52.0\n"
            "ATOM 3 C C . ALA A 1 2.8 0.0 0.0 1.0 50.0\n"
            "ATOM 4 O O . ALA A 1 3.2 1.1 0.0 1.0 48.0\n"
            "HETATM 5 C C1 . LIG A 900 10.0 10.0 10.0 1.0 20.0\n"
            "HETATM 6 O O . HOH A 901 12.0 12.0 12.0 1.0 25.0\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            cif_path = Path(tmp) / "AF-P00533.cif"
            cif_path.write_text(cif_text, encoding="utf-8")
            info = StructureInfo(cif_path)
            self.assertTrue(info.is_mmcif)
            self.assertTrue(info.is_alphafold_model())
            self.assertEqual(len(info.protein_residues), 1)
            self.assertEqual(len(info.water_residues), 1)
            self.assertEqual(info.classify_hetatms()["ligands"][0].selection, "A:LIG:900")
            self.assertAlmostEqual(info.mean_plddt() or 0.0, 52.0, places=1)
            health = info.inspect_health()
            self.assertTrue(any("pLDDT" in w for w in health.warnings))

            fake_af_pdb = (
                "HEADER    ALPHAFOLD MONOMER V2.0\n"
                "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 88.50           C  \nEND\n"
            )

            def _fake_dl(url: str, timeout: float = 30.0) -> str:
                if "/api/prediction/" in url:
                    return json.dumps([
                        {
                            "pdbUrl": "https://alphafold.ebi.ac.uk/files/AF-P00533-F1-model_v6.pdb",
                            "cifUrl": "https://alphafold.ebi.ac.uk/files/AF-P00533-F1-model_v6.cif",
                        }
                    ])
                if "model_v6.pdb" in url:
                    return fake_af_pdb
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)  # type: ignore[arg-type]

            with patch("carbondock.chemistry.pdb_fetch._download_text", side_effect=_fake_dl):
                saved = fetch_alphafold_from_ebi("af:P00533", Path(tmp))
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.name, "AF-P00533.pdb")

            # Fallback when API metadata errors: tries v6 before v4
            seen_urls: list[str] = []

            def _fake_fallback_dl(url: str, timeout: float = 30.0) -> str:
                seen_urls.append(url)
                if "/api/prediction/" in url:
                    raise urllib.error.URLError("offline")
                if "model_v6.pdb" in url:
                    return fake_af_pdb
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)  # type: ignore[arg-type]

            with patch("carbondock.chemistry.pdb_fetch._download_text", side_effect=_fake_fallback_dl):
                saved2 = fetch_alphafold_from_ebi("P00533", Path(tmp))
            self.assertTrue(saved2.is_file())
            self.assertTrue(any("model_v6.pdb" in u for u in seen_urls))

            # API 404 raises FileNotFoundError
            def _fake_404(url: str, timeout: float = 30.0) -> str:
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)  # type: ignore[arg-type]

            with patch("carbondock.chemistry.pdb_fetch._download_text", side_effect=_fake_404):
                with self.assertRaises(FileNotFoundError):
                    fetch_alphafold_from_ebi("P00533", Path(tmp))

    def test_ligand_prep_records_meeko_and_fallback_backend(self) -> None:
        from carbondock.chemistry.ligand_prep import prepare_ligand
        from carbondock.core.models import LigandItem, LigandStatus, Project
        from carbondock.core.runner import TaskResult

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "asp.smi"
            src.write_text("CC(=O)Oc1ccccc1C(=O)O\tasp\n", encoding="utf-8")
            proj = Project(name="PrepBackendTest", location=root)
            item = LigandItem(id="lig_0001", name="asp", source_path=src, format="smi", smiles="CC(=O)Oc1ccccc1C(=O)O")

            def _fake_runner_run(spec, **_kwargs):
                if spec.command and "-O" in spec.command:
                    out_p = Path(spec.command[spec.command.index("-O") + 1])
                    if out_p.suffix == ".sdf":
                        out_p.write_text("asp\n  RDKit          3D\n\n  0  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n", encoding="utf-8")
                    elif out_p.suffix == ".pdb":
                        out_p.write_text("HETATM    1  C1  UNL     1       0.000   0.000   0.000  1.00  0.00           C  \nEND\n", encoding="utf-8")
                    elif out_p.suffix == ".pdbqt":
                        out_p.write_text("ROOT\nATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \nENDROOT\nTORSDOF 0\n", encoding="utf-8")
                return TaskResult(name=spec.name, returncode=0)

            def _fake_meeko_ok(_src: Path, out_qt: Path):
                out_qt.write_text("ROOT\nATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \nENDROOT\nTORSDOF 0\n", encoding="utf-8")
                return True, None

            with patch.object(ToolRegistry, "find_executable", return_value=Path("/usr/bin/obabel")), \
                 patch("carbondock.chemistry.ligand_prep._meeko_pdbqt_with_reason", side_effect=_fake_meeko_ok), \
                 patch("carbondock.core.runner.TaskRunner.run", side_effect=_fake_runner_run):
                res = prepare_ligand(item, root / "work1", project=proj)
            self.assertEqual(res.status, LigandStatus.READY, res.error)
            self.assertEqual(res.prep_backend, "meeko")
            self.assertEqual(res.prep_note, "")
            self.assertIn("meeko", proj.used_tools)

            item2 = LigandItem(id="lig_0002", name="asp2", source_path=src, format="smi", smiles="CC(=O)Oc1ccccc1C(=O)O")
            with patch.object(ToolRegistry, "find_executable", return_value=Path("/usr/bin/obabel")), \
                 patch("carbondock.chemistry.ligand_prep._meeko_pdbqt_with_reason", return_value=(False, "missing dependency (gemmi)")), \
                 patch("carbondock.core.runner.TaskRunner.run", side_effect=_fake_runner_run):
                res2 = prepare_ligand(item2, root / "work2", project=proj)
            self.assertEqual(res2.status, LigandStatus.READY)
            self.assertEqual(res2.prep_backend, "obabel")
            self.assertIn("gemmi", res2.prep_note)

    def test_pymol_env_scrubbing_and_detached_launch(self) -> None:
        from carbondock.analysis.pymol_bridge import _clean_pymol_env, launch_pymol

        with patch.dict(
            os.environ,
            {
                "QT_PLUGIN_PATH": "/bad/qt",
                "QT_QPA_PLATFORM_PLUGIN_PATH": "/bad/plat",
                "QT_API": "pyside6",
                "PYSIDE6_OPTION_PYTHON_ENUM": "True",
                "QT_QPA_PLATFORM": "offscreen",
            },
            clear=False,
        ):
            env_gui = _clean_pymol_env(headless=False)
            for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QT_API", "PYSIDE6_OPTION_PYTHON_ENUM", "QT_QPA_PLATFORM"):
                self.assertNotIn(key, env_gui)
            env_hl = _clean_pymol_env(headless=True)
            self.assertEqual(env_hl.get("QT_QPA_PLATFORM"), "offscreen")

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            import time

            root = Path(tmp)
            pml = root / "view.pml"
            pml.write_text("print('ok')\n", encoding="utf-8")
            pml_fail = root / "view_fail.pml"
            pml_fail.write_text("print('fail')\n", encoding="utf-8")
            if sys.platform == "win32":
                stub_ok = root / "fake_pymol_ok.bat"
                stub_ok.write_text(
                    f'@echo off\r\n"{sys.executable}" -c "import time; time.sleep(1.4)"\r\n',
                    encoding="utf-8",
                )
            else:
                stub_ok = root / "fake_pymol_ok.py"
                stub_ok.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(1.4)\n", encoding="utf-8")
                stub_ok.chmod(0o755)
            reg = ToolRegistry(overrides={"pymol": stub_ok})
            res = launch_pymol(pml, tools=reg, headless=False)
            self.assertTrue(res.ok, res.error)

            if sys.platform == "win32":
                stub_fail = root / "fake_pymol_fail.bat"
                stub_fail.write_text(
                    f'@echo off\r\n"{sys.executable}" -c "import sys; sys.stderr.write(\'boom\\n\'); sys.exit(2)"\r\n',
                    encoding="utf-8",
                )
            else:
                stub_fail = root / "fake_pymol_fail.py"
                stub_fail.write_text(f"#!{sys.executable}\nimport sys\nsys.stderr.write('boom\\n')\nsys.exit(2)\n", encoding="utf-8")
                stub_fail.chmod(0o755)
            reg_fail = ToolRegistry(overrides={"pymol": stub_fail})
            res_fail = launch_pymol(pml_fail, tools=reg_fail, headless=False)
            self.assertFalse(res_fail.ok)
            self.assertIn("boom", res_fail.error or "")
            time.sleep(0.8)

    def test_pykvfinder_heavy_atom_strip_and_noise_filter(self) -> None:
        from carbondock.chemistry.pockets import (
            _PyKVFinderDictNoiseFilter,
            _write_heavy_atom_pdb_for_pykvfinder,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            in_pdb = root / "with_h.pdb"
            in_pdb.write_text(
                "ATOM      1  N   GLY A   1       0.000   0.000   0.000  1.00 20.00           N  \n"
                "ATOM      2  H2  GLY A   1       0.500   0.000   0.000  1.00 20.00           H  \n"
                "ATOM      3  H3  GLY A   1       0.000   0.500   0.000  1.00 20.00           H  \n"
                "ATOM      4  CA  GLY A   1       1.400   0.000   0.000  1.00 20.00           C  \n"
                "ATOM      5  OXT PRO A  10       3.000   0.000   0.000  1.00 20.00           O  \n"
                "END\n",
                encoding="utf-8",
            )
            out_pdb = root / "heavy.pdb"
            _write_heavy_atom_pdb_for_pykvfinder(in_pdb, out_pdb)
            text = out_pdb.read_text(encoding="utf-8")
            self.assertIn(" CA ", text)
            self.assertNotIn(" H2 ", text)
            self.assertNotIn(" H3 ", text)
            self.assertNotIn("OXT", text)

        flt = _PyKVFinderDictNoiseFilter()
        rec_spam = logging.LogRecord("root", logging.WARNING, "", 0, "Atom H2 of residue GLY not found in dictionary.", (), None)
        rec_gen = logging.LogRecord("root", logging.WARNING, "", 0, "Using generic atom H radius: 0.91 Å.", (), None)
        rec_real = logging.LogRecord("root", logging.WARNING, "", 0, "Important pocket warning", (), None)
        self.assertFalse(flt.filter(rec_spam))
        self.assertFalse(flt.filter(rec_gen))
        self.assertTrue(flt.filter(rec_real))

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_results_pose_order_rmsd_display_and_settings_roundtrip(self) -> None:
        from PySide6.QtWidgets import QApplication
        from carbondock.core.models import LigandItem, LigandStatus, PoseResult, Project, Receptor
        from carbondock.gui.results_tab import ResultsTab
        from carbondock.gui.settings_tab import SettingsTab

        _app = QApplication.instance() or QApplication([])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="PoseOrderRmsdTest",
                location=root,
                target=Receptor(name="1m17", source_path=root / "1m17.pdb"),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="AQ4",
                    source_path=root / "aq4.pdb",
                    format="pdb",
                    status=LigandStatus.COMPLETED,
                    target_poses=[
                        PoseResult(pose_id=3, affinity_kcal=-8.1, ref_rmsd=1.50),
                        PoseResult(pose_id=1, affinity_kcal=-9.2, ref_rmsd=5.00),
                        PoseResult(pose_id=2, affinity_kcal=-8.7, ref_rmsd=3.40),
                    ],
                )
            )
            tab = ResultsTab()
            try:
                tab.set_project(proj)
                pose_ids = [tab.poses_table.item(r, 0).text() for r in range(tab.poses_table.rowCount())]
                self.assertEqual(pose_ids, ["1", "2", "3"])

                headers = [tab.ranking_table.horizontalHeaderItem(c).text() for c in range(tab.ranking_table.columnCount())]
                rmsd_col = headers.index("Ref RMSD (A)")
                cell = tab.ranking_table.item(0, rmsd_col)
                self.assertIn("5.00", cell.text())
                self.assertIn("min 1.50", cell.text())
                self.assertIn("pose (#1)", cell.toolTip())
                self.assertIn("pose (#3)", cell.toolTip())
            finally:
                tab.close()

            cfg = CarbonDockConfig()
            cfg.project.default_ph = 6.8
            cfg.project.default_mode = "offtarget"
            cfg.project.rename_on_collision = False
            cfg.project.default_directory = str(root)
            cfg.box.default_pocket_backend = "consensus"
            cfg.box.spacing_autodock = 0.5
            cfg.box.default_box_size = 26.0
            cfg.medchem_filter.max_mw = 450.0
            cfg.medchem_filter.exclude_pains = True
            cfg.medchem_filter.min_qed = 0.4
            cfg.protonation.program = "dimorphite_dl"

            st = SettingsTab(config=cfg)
            try:
                out_cfg = st.current_config()
                roundtrip = CarbonDockConfig.from_dict(out_cfg.to_dict())
                self.assertAlmostEqual(roundtrip.project.default_ph, 6.8)
                self.assertEqual(roundtrip.project.default_mode, "offtarget")
                self.assertFalse(roundtrip.project.rename_on_collision)
                self.assertEqual(roundtrip.project.default_directory, str(root))
                self.assertEqual(roundtrip.box.default_pocket_backend, "consensus")
                self.assertAlmostEqual(roundtrip.box.spacing_autodock, 0.5)
                self.assertAlmostEqual(roundtrip.box.default_box_size, 26.0)
                self.assertAlmostEqual(roundtrip.medchem_filter.max_mw, 450.0)
                self.assertTrue(roundtrip.medchem_filter.exclude_pains)
                self.assertAlmostEqual(roundtrip.medchem_filter.min_qed, 0.4)
                self.assertEqual(roundtrip.protonation.program, "dimorphite_dl")
            finally:
                st.close()

    def test_auto_pocket_uses_consensus_when_both_available(self) -> None:
        pk = PocketInfo(
            pocket_id="KAA+pocket1",
            rank=1,
            backend="consensus (pyKVFinder+fpocket)",
            center=(1.0, 2.0, 3.0),
            dimensions=(10.0, 10.0, 10.0),
            volume=400.0,
            agreement_count=2,
            agreement_total=2,
            source_backends=["pyKVFinder", "fpocket"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            pdb = Path(tmp) / "p.pdb"
            pdb.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
            with patch("carbondock.chemistry.pockets.has_pykvfinder", return_value=True), \
                 patch.object(ToolRegistry, "find_executable", return_value=Path("/usr/bin/fpocket")), \
                 patch("carbondock.chemistry.pockets.detect_pockets_consensus", return_value=[pk]) as m_cons:
                res = detect_and_rank_pockets(pdb, backend="auto")
            m_cons.assert_called_once()
            self.assertEqual(res[0].backend, "consensus (pyKVFinder+fpocket)")

            with patch("carbondock.chemistry.pockets.has_pykvfinder", return_value=True), \
                 patch.object(ToolRegistry, "find_executable", return_value=None), \
                 patch("carbondock.chemistry.pockets.detect_pockets_consensus", side_effect=AssertionError("Should not run consensus with only 1 detector")), \
                 patch("carbondock.chemistry.pockets.detect_pockets_pykvfinder", return_value=[pk]) as m_kv:
                detect_and_rank_pockets(pdb, backend="auto")
            m_kv.assert_called_once()

    def test_dimorphite_protonation_and_receptor_logs(self) -> None:
        from carbondock.chemistry.ligand_prep import prepare_ligand
        from carbondock.chemistry.receptor_prep import prepare_receptor
        from carbondock.core.models import LigandItem, LigandStatus, Project, Receptor
        from carbondock.core.runner import TaskResult

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "acid.smi"
            src.write_text("CC(=O)Oc1ccccc1C(=O)O\tacid\n", encoding="utf-8")
            proj = Project(name="DimoTest", location=root)
            item = LigandItem(id="lig_0001", name="acid", source_path=src, format="smi", smiles="CC(=O)Oc1ccccc1C(=O)O")

            def _fake_runner(spec, **_kwargs):
                if spec.command and "-O" in spec.command:
                    out_p = Path(spec.command[spec.command.index("-O") + 1])
                    if out_p.suffix == ".pdb":
                        out_p.write_text("HETATM    1  C1  UNL     1       0.000   0.000   0.000  1.00  0.00           C  \nEND\n", encoding="utf-8")
                    elif out_p.suffix == ".pdbqt":
                        out_p.write_text("ROOT\nATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \nENDROOT\nTORSDOF 0\n", encoding="utf-8")
                return TaskResult(name=spec.name, returncode=0)

            def _fake_embed(_smi, _src, out_sdf, **_kwargs):
                out_sdf.write_text("acid\n  RDKit          3D\n\n  0  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n", encoding="utf-8")
                return True

            def _fake_meeko(_src, out_qt):
                out_qt.write_text("ROOT\nATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \nENDROOT\nTORSDOF 0\n", encoding="utf-8")
                return True, None

            with patch.object(ToolRegistry, "find_executable", return_value=Path("/usr/bin/obabel")), \
                 patch("carbondock.chemistry.ligand_prep._protonate_smiles_dimorphite", return_value=("CC(=O)Oc1ccccc1C(=O)[O-]", None)), \
                 patch("carbondock.chemistry.ligand_prep._rdkit_embed_3d_sdf", side_effect=_fake_embed), \
                 patch("carbondock.chemistry.ligand_prep._meeko_pdbqt_with_reason", side_effect=_fake_meeko), \
                 patch("carbondock.core.runner.TaskRunner.run", side_effect=_fake_runner):
                res = prepare_ligand(item, root / "w", ph=7.4, protonation_backend="dimorphite_dl", project=proj)
            self.assertEqual(res.status, LigandStatus.READY, res.error)
            self.assertEqual(res.protonation_backend, "dimorphite_dl")
            self.assertEqual(res.prep_backend, "meeko")
            self.assertEqual(res.smiles, "CC(=O)Oc1ccccc1C(=O)[O-]")
            self.assertIn("dimorphite-dl", proj.used_tools)

            rec_pdb = root / "rec.pdb"
            rec_pdb.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
            rec = Receptor(name="rec", source_path=rec_pdb)
            logs: list[tuple[str, str]] = []

            def _fake_rec_runner(spec, **_kwargs):
                if spec.command and "-O" in spec.command:
                    out_p = Path(spec.command[spec.command.index("-O") + 1])
                    if out_p.suffix == ".pdbqt":
                        out_p.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n", encoding="utf-8")
                    else:
                        out_p.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
                return TaskResult(name=spec.name, returncode=0)

            with patch.object(ToolRegistry, "find_executable", side_effect=lambda n: Path("/usr/bin/obabel") if n == "obabel" else None), \
                 patch("carbondock.core.runner.TaskRunner.run", side_effect=_fake_rec_runner):
                prepare_receptor(rec, root / "rec_out", ph=7.4, on_log=lambda lvl, msg: logs.append((lvl, msg)))
            joined = "\n".join(m for _, m in logs)
            self.assertIn("curation:", joined)
            self.assertIn("protonation:", joined)
            self.assertIn("PDBQT:", joined)

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_ad4_missing_autogrid_settings_sidebar_and_env_tabs(self) -> None:
        import threading
        from PySide6.QtWidgets import QApplication
        from carbondock.core.models import DockingProgram
        from carbondock.gui.main_window import _EnvironmentTab, _InstallProgressDialog
        from carbondock.gui.settings_tab import SettingsTab
        from carbondock.gui.steps.step2_engines import EnginesStepWidget

        _app = QApplication.instance() or QApplication([])

        # Bioconda plan installs BOTH autodock and autogrid
        ad4_plan = build_install_plan("autodock4", platform_name="linux")
        self.assertIn("autodock", ad4_plan.command)
        self.assertIn("autogrid", ad4_plan.command)

        # AD4 badge reports missing autogrid4 explicitly
        fake_reg = ToolRegistry(overrides={"autodock4": Path("/usr/bin/autodock4")})
        with patch.object(ToolRegistry, "find_executable", side_effect=lambda n: Path("/usr/bin/autodock4") if n == "autodock4" else None), \
             patch.object(ToolRegistry, "resolve_tool", return_value=Path("/data/AD4Zn.dat")):
            step2 = EnginesStepWidget(CarbonDockConfig(), fake_reg)
            try:
                step2.refresh_availability(fake_reg)
                self.assertEqual(step2._pills[DockingProgram.AD4].text(), "Missing autogrid4")
                self.assertIn("autogrid4", step2._pills[DockingProgram.AD4].toolTip())
                self.assertEqual(step2._pills[DockingProgram.AD4ZN].text(), "Missing autogrid4")
                self.assertIn("Found: autodock4, AD4Zn.dat", step2._pills[DockingProgram.AD4ZN].toolTip())
            finally:
                step2.close()

        # Settings sidebar has 7 categories synced with QStackedWidget & optimized defaults
        default_cfg = CarbonDockConfig()
        st = SettingsTab(config=default_cfg)
        try:
            self.assertEqual(st.category_list.count(), 7)
            self.assertEqual(st.pages_stack.count(), 7)
            for idx in range(7):
                st.category_list.setCurrentRow(idx)
                self.assertEqual(st.pages_stack.currentIndex(), idx)
            self.assertEqual(st.vina_exh.value(), 8)
            self.assertEqual(st.smina_exh.value(), 8)
            self.assertEqual(st.gnina_exh.value(), 8)
            self.assertEqual(st.prot_prog.currentText(), "auto")
        finally:
            st.close()

        # Environment tab has 3 tabs and install progress dialog updates cleanly
        env_tab = _EnvironmentTab(CarbonDockConfig(), ToolRegistry())
        try:
            titles = [env_tab.env_tabs.tabText(i) for i in range(env_tab.env_tabs.count())]
            self.assertEqual(titles, ["Conda / Binaries", "Python (pip)", "Plugins"])
            self.assertGreater(env_tab.conda_table.rowCount(), 0)
            self.assertGreater(env_tab.pip_table.rowCount(), 0)
            self.assertGreater(env_tab.plugins_table.rowCount(), 0)
        finally:
            env_tab.close()

        dlg = _InstallProgressDialog("TestPkg", "pip", threading.Event())
        try:
            dlg.append_line("Downloading...")
            dlg.mark_finished(True, "Done.")
            self.assertEqual(dlg.status_lbl.text(), "Completed")
            self.assertEqual(dlg.action_btn.text(), "Close")
            self.assertIn("Downloading...", dlg.log_view.toPlainText())
        finally:
            dlg.close()

    def test_rmsd_suppresses_rdkit_warnings(self) -> None:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        from carbondock.analysis.rmsd import compute_heavy_atom_rmsd

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mol = Chem.AddHs(Chem.MolFromSmiles("c1ccccc1"))
            AllChem.EmbedMolecule(mol, randomSeed=42)
            ref_pdb = root / "ref.pdb"
            pose_pdb = root / "pose.pdb"
            Chem.MolToPDBFile(mol, str(ref_pdb))
            Chem.MolToPDBFile(mol, str(pose_pdb))
            rmsd_val = compute_heavy_atom_rmsd(ref_pdb, pose_pdb)
            self.assertLess(rmsd_val, 0.01)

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

        if importlib.util.find_spec("PySide6") is not None:
            import threading
            from PySide6.QtWidgets import QApplication
            from carbondock.gui.main_window import _InstallProgressDialog

            _app = QApplication.instance() or QApplication([])
            dlg = _InstallProgressDialog("P2Rank", "github_release", threading.Event())
            try:
                dlg.append_line("Downloading: 50.0 / 100.0 MB (50%)")
                self.assertEqual(dlg.progress_bar.maximum(), 100)
                self.assertEqual(dlg.progress_bar.value(), 50)
                dlg.append_line("Extracting archive...")
                self.assertEqual(dlg.progress_bar.maximum(), 0)
            finally:
                dlg.close()


if __name__ == "__main__":
    unittest.main()
