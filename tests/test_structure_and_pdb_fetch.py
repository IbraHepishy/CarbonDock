"""Tests for PDB/mmCIF structure inspection, LRU caching, RCSB/AlphaFold fetch, and CCD HETNAM lookup."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from carbondock.chemistry.structure import StructureInfo, _parse_pqr_line, merge_metals_into_pqr
from unittest.mock import patch
import urllib.error
from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, is_pdb_code, normalize_pdb_code
from carbondock.core.workflow import _resolve_receptor_source
import contextlib
import importlib.util
import io
import json
import logging
import os
import sys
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
from carbondock.chemistry import pdb_fetch
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_ccd_ligand_name,
    resolve_cocrystal_name,
)
from carbondock.core.autopilot import evaluate_autopilot_plan, format_autopilot_summary
from carbondock.core.models import (
    BoxMode,
    LigandItem,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs
import ast
import sqlite3
import threading
from carbondock.chemistry import filters
from carbondock.core.models import DockingBox, LigandItem, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_db import init_project_db
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingJob

REPO_ROOT = Path(__file__).resolve().parents[1]

_FETCH_SAMPLE_PDB = (
    "ATOM      1  N   ALA A   1      10.000  11.000  12.000  1.00 20.00           N  \n"
    "ATOM      2  CA  ALA A   1      11.000  11.500  12.500  1.00 20.00           C  \n"
    "END\n"
)

class _FakeHTTPResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False

_HOLO_PDB_WITH_HETNAM = """\
HETNAM     AQ4 N-(3-ETHYNYLPHENYL)-6,7-BIS(2-METHOXYETHOXY)QUINAZOLIN-4-
HETNAM   2 AQ4 AMINE
HETSYN     AQ4 ERLOTINIB; OSI-774
ATOM      1  CA  ALA A  10       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A  11       4.000   2.000   3.000  1.00 20.00           C
HETATM    3  C1  AQ4 A 999      10.000  11.000  12.000  1.00 20.00           C
HETATM    4  C2  AQ4 A 999      11.000  11.000  12.000  1.00 20.00           C
HETATM    5  N1  AQ4 A 999      12.000  11.000  12.000  1.00 20.00           N
HETATM    6  O1  AQ4 A 999      13.000  11.000  12.000  1.00 20.00           O
HETATM    7  C3  AQ4 A 999      14.000  11.000  12.000  1.00 20.00           C
HETATM    8  C4  AQ4 A 999      15.000  11.000  12.000  1.00 20.00           C
END
"""

_APO_PDB = """\
ATOM      1  CA  ALA A  10       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A  11       4.000   2.000   3.000  1.00 20.00           C
END
"""

_LRU_SAMPLE_PDB = """\
ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C
END
"""

_LRU_SAMPLE_PDB_V2 = """\
ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C
ATOM      2  CA  GLY A   2       4.000   2.000   3.000  1.00 20.00           C
END
"""

class TestStructureAndPdbFetch(unittest.TestCase):
    def test_inspect_4uwh_protein_and_hetero(self) -> None:
        pdb_path = REPO_ROOT / "Doc" / "Tutorials" / "II_Off-Target_Docking" / "4uwh.pdb"
        info = StructureInfo(pdb_path)
        self.assertGreater(len(info.protein_residues), 100)
        self.assertTrue(any("JXM" in res for _ch, res in info.het_residues))
        size, center = info.protein_bounding_box()
        self.assertEqual(len(size), 3)
        self.assertTrue(all(dim > 10 for dim in size))
        self.assertEqual(len(center), 3)

    def test_inspect_hftase_zinc_metalloprotein(self) -> None:
        pdb_path = REPO_ROOT / "Doc" / "Tutorials" / "III_Scoring" / "hFTase.pdb"
        info = StructureInfo(pdb_path)
        self.assertTrue(len(info.zn_atoms) >= 1, "Expected ZN atom in hFTase.pdb")
        self.assertEqual(info.zn_atoms[0][0], "B")
        self.assertIn("ZN", info.zn_atoms[0][1])

    def test_ligand_descriptors_and_pdbqt_to_pdb(self) -> None:
        lig_path = REPO_ROOT / "Doc" / "Tutorials" / "I_Simple_Docking" / "1.Custom_Box" / "L-778_123.pdb"
        lig = StructureInfo(lig_path)
        self.assertGreater(lig.heavy_atom_count(), 20)
        rg = lig.radius_of_gyration()
        self.assertGreater(rg, 1.0)
        self.assertGreaterEqual(lig.optimal_box_size(), 10)

        pdbqt_path = REPO_ROOT / "Doc" / "Tutorials" / "I_Simple_Docking" / "1.Custom_Box" / "hFTase.pdbqt"
        pdbqt = StructureInfo(pdbqt_path)
        self.assertTrue(pdbqt.is_pdbqt)
        self.assertGreater(pdbqt.heavy_atom_count(), 1000)

        with tempfile.TemporaryDirectory() as tmp:
            out_pdb = Path(tmp) / "converted.pdb"
            pdbqt.save_as_pdb(out_pdb)
            self.assertTrue(out_pdb.is_file())
            reloaded = StructureInfo(out_pdb)
            self.assertEqual(len(reloaded.atoms), len(pdbqt.atoms))

    def test_abutting_pdb_coordinates_and_selection(self) -> None:
        pdb_text = (
            "ATOM      1  N   ALA A   1     -10.123-102.456  12.345  1.00 20.00           N\n"
            "ATOM      2  CA  ALA A   1     -11.123-101.456  13.345  1.00 20.00           C\n"
            "END\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tight.pdb"
            p.write_text(pdb_text, encoding="utf-8")
            info = StructureInfo(p)
            self.assertEqual(len(info.atoms), 2)
            self.assertAlmostEqual(info.atoms[0].y, -102.456, places=3)
            self.assertTrue(info.validate_selection("A:ALA:1"))
            self.assertFalse(info.validate_selection("A:GLY:999"))
            cx, cy, cz = info.selection_center("A:ALA:1")
            self.assertAlmostEqual(cx, -10.623, places=3)
            self.assertAlmostEqual(cy, -101.956, places=3)
            self.assertAlmostEqual(cz, 12.845, places=3)

    def test_merge_metals_into_pqr_strips_clashing_hydrogens(self) -> None:
        orig_pdb = (
            "ATOM      1  SG  CYS A  10       0.000   0.000   0.000  1.00 10.00           S  \n"
            "HETATM    2 ZN    ZN B 100       2.300   0.000   0.000  1.00 10.00          ZN  \n"
            "END\n"
        )
        pqr_text = (
            "ATOM      1  SG  CYS A  10       0.000   0.000   0.000 -0.500 1.800\n"
            "ATOM      2  HG  CYS A  10       1.200   0.000   0.000  0.200 1.200\n"
            "ATOM      3  HB2 CYS A  10      10.000   0.000   0.000  0.100 1.200\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            orig_path = tdir / "orig.pdb"
            pqr_path = tdir / "prot.pqr"
            out_path = tdir / "prot_h.pdb"
            orig_path.write_text(orig_pdb, encoding="utf-8")
            pqr_path.write_text(pqr_text, encoding="utf-8")

            merge_metals_into_pqr(orig_path, pqr_path, out_path, metals=[("B", "ZN100", 2.0)])
            merged = StructureInfo(out_path)
            names = [a.name.strip() for a in merged.atoms]
            # HG at x=1.2 is 1.1 A from ZN at x=2.3 (< 2.8 A), so it must be removed; HB2 kept; ZN added
            self.assertNotIn("HG", names)
            self.assertIn("HB2", names)
            self.assertIn("ZN", names)

    def test_extract_het_ligand_from_4uwh(self) -> None:
        rec_pdb = REPO_ROOT / "Doc/Tutorials/II_Off-Target_Docking/4uwh.pdb"
        info = StructureInfo(rec_pdb)
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "jxm1.pdb"
            out2 = Path(tmp) / "jxm2.pdb"
            info.extract_het_ligand("A:JXM:1876", out1)
            info.extract_het_ligand("A:JXM1876", out2)
            self.assertTrue(out1.is_file())
            self.assertEqual(out1.read_text(encoding="utf-8"), out2.read_text(encoding="utf-8"))
            lig_info = StructureInfo(out1)
            self.assertGreater(lig_info.heavy_atom_count(), 15)
            self.assertTrue(all(a.record == "HETATM" for a in lig_info.atoms))

    def test_parse_pqr_and_merge_residues_over_1000(self) -> None:
        # Spaced 3-digit, merged 4-digit chain+resSeq (e.g. PDB2PQR A1000 / A1046),
        # merged HETATM+5-digit serial, chainless 4-digit, insertion codes, negative resSeq.
        direct_cases = [
            ("ATOM      1  CA  GLY A 999     -10.000   5.000   1.000  0.100 1.700", "A", "GLY", "999", ""),
            ("ATOM      2  CA  ASP A1000     -11.000   6.000   2.000 -0.200 1.700", "A", "ASP", "1000", ""),
            ("ATOM      3  OD1 ASP A1046     -24.600  -0.300 -10.900 -0.760 1.500", "A", "ASP", "1046", ""),
            ("ATOM      4  CE1 PHE B1171      12.345  -4.567   8.901 -0.100 1.700", "B", "PHE", "1171", ""),
            ("HETATM10001  ZN   ZN A2001       1.000   2.000   3.000  2.000 1.700", "A", "ZN", "2001", ""),
            ("ATOM      5  CA  VAL  1046       4.000   5.000   6.000  0.000 1.700", "", "VAL", "1046", ""),
            ("ATOM      6  CA  SER A 100A      7.000   8.000   9.000  0.000 1.700", "A", "SER", "100", "A"),
            ("ATOM      7  CA  ALA A1046B     10.000  11.000  12.000  0.000 1.700", "A", "ALA", "1046", "B"),
            ("ATOM      8  CA  THR A-12       13.000  14.000  15.000  0.000 1.700", "A", "THR", "-12", ""),
        ]
        for line, exp_chain, exp_res, exp_seq, exp_icode in direct_cases:
            atom = _parse_pqr_line(line)
            self.assertIsNotNone(atom, f"Failed to parse line: {line}")
            assert atom is not None
            self.assertEqual((atom.chain, atom.res_name, atom.res_seq, atom.icode), (exp_chain, exp_res, exp_seq, exp_icode))

        orig_pdb = (
            "ATOM      1  CA  GLY A 999     -10.000   5.000   1.000  1.00 10.00           C  \n"
            "ATOM      2  OD1 ASP A1046     -24.600  -0.300 -10.900  1.00 10.00           O  \n"
            "ATOM      3  CE1 PHE B1171      12.345  -4.567   8.901  1.00 10.00           C  \n"
            "END\n"
        )
        pqr_text = (
            "ATOM      1  CA  GLY A 999     -10.000   5.000   1.000  0.100 1.700\n"
            "ATOM      2  OD1 ASP A1046     -24.600  -0.300 -10.900 -0.760 1.500\n"
            "ATOM      3  CE1 PHE B1171      12.345  -4.567   8.901 -0.100 1.700\n"
            "ATOM      4  CA  VAL  1046       4.000   5.000   6.000  0.000 1.700\n"
            "ATOM      5  CA  ALA A1046B     10.000  11.000  12.000  0.000 1.700\n"
            "ATOM      6  CA  THR A-12       13.000  14.000  15.000  0.000 1.700\n"
            "HETATM10001  ZN   ZN A2001       1.000   2.000   3.000  2.000 1.700\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            orig_path = tdir / "orig.pdb"
            pqr_path = tdir / "prot.pqr"
            out_path = tdir / "prot_h.pdb"
            orig_path.write_text(orig_pdb, encoding="utf-8")
            pqr_path.write_text(pqr_text, encoding="utf-8")

            merge_metals_into_pqr(orig_path, pqr_path, out_path, metals=[])
            merged = StructureInfo(out_path)
            self.assertEqual(len(merged.atoms), 7)

            asp1046 = merged.atoms[1]
            self.assertEqual((asp1046.chain, asp1046.res_name, asp1046.res_seq), ("A", "ASP", "1046"))
            self.assertNotEqual(asp1046.res_seq, "0")
            self.assertAlmostEqual(asp1046.x, -24.600, places=3)
            self.assertAlmostEqual(asp1046.y, -0.300, places=3)
            self.assertAlmostEqual(asp1046.z, -10.900, places=3)

            phe1171 = merged.atoms[2]
            self.assertEqual((phe1171.chain, phe1171.res_name, phe1171.res_seq), ("B", "PHE", "1171"))

            val1046 = merged.atoms[3]
            self.assertEqual((val1046.chain, val1046.res_name, val1046.res_seq), ("", "VAL", "1046"))

            ala1046b = merged.atoms[4]
            self.assertEqual((ala1046b.chain, ala1046b.res_name, ala1046b.res_seq, ala1046b.icode), ("A", "ALA", "1046", "B"))

            thr_neg = merged.atoms[5]
            self.assertEqual((thr_neg.chain, thr_neg.res_name, thr_neg.res_seq), ("A", "THR", "-12"))

            zn2001 = merged.atoms[6]
            self.assertEqual((zn2001.chain, zn2001.res_name, zn2001.res_seq), ("A", "ZN", "2001"))

            # Protein alpha-carbons (CA) must be inferred as element C (not Ca) and right-padded as " CA "
            gly999_ca = merged.atoms[0]
            self.assertEqual(gly999_ca.element, "C")
            ala1046b_ca = merged.atoms[4]
            self.assertEqual(ala1046b_ca.element, "C")
            out_lines = out_path.read_text(encoding="utf-8").splitlines()
            self.assertIn(" CA  GLY A 999", out_lines[0])
            self.assertTrue(out_lines[0].rstrip().endswith("C"))

            # HETATM calcium ion named CA in residue CA must still be inferred as Ca
            ca_ion = _parse_pqr_line("HETATM    9  CA   CA A3001       1.000   2.000   3.000  2.000 1.973")
            self.assertIsNotNone(ca_ion)
            assert ca_ion is not None
            self.assertEqual(ca_ion.element, "Ca")

    def test_is_pdb_code_and_normalize(self) -> None:
        self.assertTrue(is_pdb_code("4ASD"))
        self.assertTrue(is_pdb_code("4asd"))
        self.assertTrue(is_pdb_code(" pdb:1abc "))
        self.assertEqual(normalize_pdb_code("4asd"), "4ASD")
        self.assertEqual(normalize_pdb_code("pdb:1a2b"), "1A2B")

        for bad in ("", "ABCD", "4AS", "4ASDX", "/tmp/4asd.pdb", "4ASD.pdb"):
            self.assertFalse(is_pdb_code(bad), f"Expected invalid PDB code: {bad}")
            with self.assertRaises(ValueError):
                normalize_pdb_code(bad)

    def test_fetch_pdb_from_rcsb_success_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "receptors"

            with patch(
                "carbondock.chemistry.pdb_fetch.urllib.request.urlopen",
                return_value=_FakeHTTPResponse(_FETCH_SAMPLE_PDB.encode("utf-8")),
            ) as mock_open:
                out = fetch_pdb_from_rcsb("4asd", dest)
                self.assertEqual(out, dest / "4ASD.pdb")
                self.assertTrue(out.is_file())
                self.assertIn("ALA A   1", out.read_text(encoding="utf-8"))
                req = mock_open.call_args[0][0]
                self.assertEqual(req.full_url, "https://files.rcsb.org/download/4ASD.pdb")

            # Reject HTML / non-PDB response
            with patch(
                "carbondock.chemistry.pdb_fetch.urllib.request.urlopen",
                return_value=_FakeHTTPResponse(b"<html><body>Not a PDB</body></html>"),
            ):
                with self.assertRaises(ValueError):
                    fetch_pdb_from_rcsb("1abc", dest)

            # 404 on both .pdb and .cif raises FileNotFoundError
            err_404 = urllib.error.HTTPError(
                url="https://files.rcsb.org/download/9ZZZ.pdb",
                code=404,
                msg="Not Found",
                hdrs=None,  # type: ignore[arg-type]
                fp=None,
            )
            with patch(
                "carbondock.chemistry.pdb_fetch.urllib.request.urlopen",
                side_effect=err_404,
            ):
                with self.assertRaises(FileNotFoundError):
                    fetch_pdb_from_rcsb("9ZZZ", dest)

    def test_workflow_resolve_receptor_source_local_vs_pdb_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_file = root / "local_rec.pdb"
            local_file.write_text(_FETCH_SAMPLE_PDB, encoding="utf-8")
            rec_dir = root / "receptors"

            # Existing local file takes precedence without network fetch
            with patch("carbondock.core.workflow.fetch_pdb_from_rcsb") as mock_fetch:
                resolved = _resolve_receptor_source("local_rec.pdb", root, rec_dir)
                self.assertEqual(resolved, local_file.resolve())
                mock_fetch.assert_not_called()

            # Valid 4-char PDB code triggers RCSB fetch into receptors_dir
            fetched_path = rec_dir / "4ASD.pdb"
            with patch("carbondock.core.workflow.fetch_pdb_from_rcsb", return_value=fetched_path) as mock_fetch:
                resolved_code = _resolve_receptor_source("4asd", root, rec_dir)
                self.assertEqual(resolved_code, fetched_path)
                mock_fetch.assert_called_once_with("4asd", rec_dir)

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

    def test_ccd_hetnam_offline_and_mocked_online_lookup(self) -> None:
        pdb_fetch._CCD_NAME_CACHE.clear()
        with tempfile.TemporaryDirectory() as tmp:
            holo = Path(tmp) / "holo.pdb"
            holo.write_text(_HOLO_PDB_WITH_HETNAM, encoding="utf-8")

            # 1. Offline HETNAM/HETSYN parsing prefers concise drug synonym
            local = extract_pdb_hetnam(holo)
            self.assertEqual(local.get("AQ4"), "Erlotinib")

            # 2. Offline fallback when network is unavailable
            with patch(
                "carbondock.chemistry.pdb_fetch._download_text",
                side_effect=urllib.error.URLError("offline"),
            ):
                self.assertEqual(fetch_ccd_ligand_name("XYZ"), "")
                self.assertEqual(resolve_cocrystal_name("AQ4", holo, allow_online=True), "Erlotinib")

            # 3. Mocked RCSB CCD REST JSON lookup returns concise synonym & caches
            ccd_json = json.dumps(
                {
                    "chem_comp": {"name": "N-(3-ethynylphenyl)-6,7-bis(2-methoxyethoxy)quinazolin-4-amine"},
                    "rcsb_chem_comp_synonyms": [{"name": "OSI-774"}, {"name": "Erlotinib"}],
                }
            )
            with patch("carbondock.chemistry.pdb_fetch._download_text", return_value=ccd_json) as mock_dl:
                name1 = fetch_ccd_ligand_name("1M1")
                name2 = fetch_ccd_ligand_name("1M1")
                self.assertEqual(name1, "Erlotinib")
                self.assertEqual(name2, "Erlotinib")
                self.assertEqual(mock_dl.call_count, 1)

            # 4. AutopilotPlan defaults to co-crystal with resolved name on holo PDB
            proj_holo = Project(
                name="HoloTest",
                location=Path(tmp),
                target=Receptor(name="holo", source_path=holo),
            )
            plan_holo = evaluate_autopilot_plan(proj_holo, preset="balanced", allow_online_lookup=False)
            self.assertEqual(plan_holo.box_mode, BoxMode.HETERO.value)
            self.assertEqual(plan_holo.box_selection, "A:AQ4:999")
            self.assertEqual(plan_holo.box_selection_name, "Erlotinib")
            summary = "\n".join(format_autopilot_summary(plan_holo))
            self.assertIn("A:AQ4:999 — Erlotinib", summary)

            # 5. AutopilotPlan falls back to Auto-Pocket on apo PDB (no co-crystal)
            apo = Path(tmp) / "apo.pdb"
            apo.write_text(_APO_PDB, encoding="utf-8")
            proj_apo = Project(
                name="ApoTest",
                location=Path(tmp),
                target=Receptor(name="apo", source_path=apo),
            )
            plan_apo = evaluate_autopilot_plan(proj_apo, preset="balanced", allow_online_lookup=False)
            self.assertEqual(plan_apo.box_mode, BoxMode.AUTOMATIC.value)
            self.assertEqual(plan_apo.box_selection, "")

    def test_structure_info_lru_cache_hit_invalidation_and_clear(self) -> None:
        StructureInfo.clear_cache()
        with tempfile.TemporaryDirectory() as tmp:
            pdb = Path(tmp) / "rec.pdb"
            pdb.write_text(_LRU_SAMPLE_PDB, encoding="utf-8")

            s1 = StructureInfo.from_cache(pdb)
            s2 = StructureInfo.from_cache(pdb)
            self.assertIs(s1, s2)
            self.assertEqual(len(s1.atoms), 1)

            # Modifying file changes size/mtime -> automatic cache invalidation
            pdb.write_text(_LRU_SAMPLE_PDB_V2, encoding="utf-8")
            s3 = StructureInfo.from_cache(pdb)
            self.assertIsNot(s1, s3)
            self.assertEqual(len(s3.atoms), 2)

            StructureInfo.clear_cache()
            s4 = StructureInfo.from_cache(pdb)
            self.assertIsNot(s3, s4)

if __name__ == "__main__":
    unittest.main()
