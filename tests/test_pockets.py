"""Tests for pocket detection backends (builtin, pyKVFinder, fpocket, P2Rank) and consensus merging."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.pockets import (
    PocketInfo,
    detect_pockets_builtin,
    detect_pockets_pykvfinder,
    parse_fpocket_output,
    rank_pockets_for_ligands,
    score_pocket_for_ligand,
)
from carbondock.chemistry.structure import StructureInfo
from carbondock.cli import main as cli_main
from carbondock.core.models import BoxMode, DockingBox, LigandDescriptors, LigandItem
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
from carbondock.core.citations import get_citation
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import build_install_plan, install_component
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS, ToolRegistry

REPO_ROOT = Path(__file__).resolve().parents[1]

def _write_hollow_sphere_pdb(path: Path) -> None:
    """Create a synthetic spherical protein shell around (0, 0, 0) with a central cavity."""
    lines: list[str] = []
    serial = 1
    res_seq = 1
    # Place dense shell atoms at radius 8.5..10.5 A using spherical grid
    for theta_deg in range(0, 181, 20):
        theta = math.radians(theta_deg)
        sin_t = math.sin(theta)
        cos_t = math.cos(theta)
        phi_step = 25 if sin_t > 0.2 else 90
        for phi_deg in range(0, 360, phi_step):
            phi = math.radians(phi_deg)
            for r in (8.5, 10.5):
                x = r * sin_t * math.cos(phi)
                y = r * sin_t * math.sin(phi)
                z = r * cos_t
                lines.append(
                    f"ATOM  {serial:5d}  CA  ALA A{res_seq:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00           C\n"
                )
                serial += 1
            res_seq += 1
    lines.append("END\n")
    path.write_text("".join(lines), encoding="utf-8")

class PocketDetectionTests(unittest.TestCase):
    def test_builtin_pocket_detector_finds_central_cavity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp) / "hollow_sphere.pdb"
            _write_hollow_sphere_pdb(pdb_path)

            pockets = detect_pockets_builtin(pdb_path, step=1.5, min_volume=50.0)
            self.assertGreaterEqual(len(pockets), 1)
            top = pockets[0]
            self.assertEqual(top.backend, "builtin")
            self.assertGreater(top.volume, 50.0)
            self.assertLess(abs(top.center[0]), 2.5)
            self.assertLess(abs(top.center[1]), 2.5)
            self.assertLess(abs(top.center[2]), 2.5)
            self.assertGreater(len(top.residues), 0)

    def test_pykvfinder_backend_with_mocked_module(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp) / "dummy.pdb"
            pdb_path.write_text(
                "ATOM      1  CA  ASP A 112       1.000   2.000   3.000  1.00 20.00           C\nEND\n",
                encoding="utf-8",
            )

            # 4x4x4 grid: voxel label 2 (KAA) at (2,2,2), label 3 (KAB) at (1,1,1)
            grid = [[[0 for _ in range(4)] for _ in range(4)] for _ in range(4)]
            grid[2][2][2] = 2
            grid[2][2][3] = 2
            grid[1][1][1] = 3

            class FakeResults:
                volume = {"KAA": 420.0, "KAB": 180.0}
                area = {"KAA": 310.0, "KAB": 140.0}
                avg_depth = {"KAA": 8.5, "KAB": 4.2}
                max_depth = {"KAA": 14.0, "KAB": 7.0}
                avg_hydropathy = {"KAA": 0.4, "KAB": -0.2}
                cavities = grid
                vertices = [
                    [10.0, 20.0, 30.0],
                    [12.0, 20.0, 30.0],
                    [10.0, 22.0, 30.0],
                    [10.0, 20.0, 32.0],
                ]
                residues = {
                    "KAA": [["112", "A", "ASP"], ["204", "A", "HIS"]],
                    "KAB": [["50", "B", "LEU"]],
                }

            fake_mod = types.ModuleType("pyKVFinder")
            fake_mod.run_workflow = lambda *args, **kwargs: FakeResults()  # type: ignore[attr-defined]
            fake_mod.__spec__ = importlib.util.spec_from_loader("pyKVFinder", loader=None)

            with patch.dict(sys.modules, {"pyKVFinder": fake_mod}):
                pockets = detect_pockets_pykvfinder(pdb_path, step=0.5)

            self.assertEqual(len(pockets), 2)
            self.assertEqual(pockets[0].pocket_id, "KAA")
            self.assertEqual(pockets[0].backend, "pyKVFinder")
            self.assertAlmostEqual(pockets[0].volume, 420.0)
            # Label 2 voxels at (2,2,2) and (2,2,3) with step=0.5 & origin=(10,20,30) -> (11.0, 21.0, 31.25)
            self.assertAlmostEqual(pockets[0].center[0], 11.0, places=2)
            self.assertAlmostEqual(pockets[0].center[1], 21.0, places=2)
            self.assertAlmostEqual(pockets[0].center[2], 31.25, places=2)
            self.assertEqual(pockets[0].residues, ["A:ASP:112", "A:HIS:204"])

    def test_parse_fpocket_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "prot_out"
            pockets_dir = out_dir / "pockets"
            pockets_dir.mkdir(parents=True)

            (out_dir / "prot_info.txt").write_text(
                "Pocket 1 :\n"
                "\tScore : \t0.750\n"
                "\tDruggability Score : \t0.812\n"
                "\tVolume : \t512.4\n"
                "\n"
                "Pocket 2 :\n"
                "\tScore : \t0.320\n"
                "\tDruggability Score : \t0.210\n"
                "\tVolume : \t240.0\n",
                encoding="utf-8",
            )
            (pockets_dir / "pocket1_atm.pdb").write_text(
                "ATOM      1  CA  TYR A  90      12.000  14.000  16.000  1.00  0.00           C\n"
                "ATOM      2  CG  PHE A  95      14.000  16.000  18.000  1.00  0.00           C\n",
                encoding="utf-8",
            )
            (pockets_dir / "pocket2_atm.pdb").write_text(
                "ATOM      1  CA  VAL B  10       2.000   4.000   6.000  1.00  0.00           C\n",
                encoding="utf-8",
            )

            pockets = parse_fpocket_output(out_dir)
            self.assertEqual(len(pockets), 2)
            self.assertEqual(pockets[0].pocket_id, "pocket1")
            self.assertEqual(pockets[0].backend, "fpocket")
            self.assertAlmostEqual(pockets[0].druggability_score or 0.0, 0.812)
            self.assertAlmostEqual(pockets[0].volume, 512.4)
            self.assertAlmostEqual(pockets[0].center[0], 13.0)
            self.assertEqual(pockets[0].residues, ["A:TYR:90", "A:PHE:95"])

    def test_score_and_rank_pockets_for_ligand(self) -> None:
        small = PocketInfo("small", 1, "builtin", (0.0, 0.0, 0.0), (8.0, 8.0, 8.0), volume=150.0)
        ideal = PocketInfo("ideal", 2, "builtin", (5.0, 5.0, 5.0), (14.0, 12.0, 12.0), volume=1100.0)
        huge = PocketInfo("huge", 3, "builtin", (10.0, 0.0, 0.0), (30.0, 28.0, 25.0), volume=5000.0)

        # 25 heavy atoms -> est_vol = 450 A^3
        # small ratio=0.33 (Too small), ideal ratio=2.44 (Good fit), huge ratio=11.11 (Large cavity)
        score_pocket_for_ligand(small, heavy_atoms=25, radius_of_gyration=4.2)
        score_pocket_for_ligand(ideal, heavy_atoms=25, radius_of_gyration=4.2)
        score_pocket_for_ligand(huge, heavy_atoms=25, radius_of_gyration=4.2)

        self.assertEqual(small.ligand_fit_status, "Too small")
        self.assertEqual(ideal.ligand_fit_status, "Good fit")
        self.assertEqual(huge.ligand_fit_status, "Large cavity")
        self.assertIsNotNone(ideal.recommended_box_size)
        self.assertGreaterEqual(ideal.recommended_box_size[0], 20.0)

        lig = LigandItem(
            id="lig1",
            name="lig1",
            source_path=Path("lig1.pdb"),
            format="pdb",
            descriptors=LigandDescriptors(heavy_atoms=25, radius_of_gyration=4.2),
        )
        ranked = rank_pockets_for_ligands([small, huge, ideal], ligands=[lig])
        self.assertEqual(ranked[0].pocket_id, "ideal")
        self.assertEqual(ranked[0].rank, 1)

    def test_binding_site_auto_detect_and_cli_detect_pockets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp) / "hollow_sphere.pdb"
            _write_hollow_sphere_pdb(pdb_path)
            info = StructureInfo(pdb_path)
            lig = LigandItem(
                id="lig1",
                name="lig1",
                source_path=pdb_path,
                format="pdb",
                descriptors=LigandDescriptors(heavy_atoms=22, radius_of_gyration=3.8),
            )
            boxes = compute_series_box(
                info,
                DockingBox(mode=BoxMode.AUTOMATIC),
                [lig],
                auto_detect_pocket=True,
            )
            self.assertIn("lig1", boxes)
            b = boxes["lig1"]
            self.assertIsNotNone(b.center)
            self.assertLess(abs(b.center[0]), 2.5)

        tut_4uwh = REPO_ROOT / "Doc" / "Tutorials" / "II_Off-Target_Docking" / "4uwh.pdb"
        if tut_4uwh.is_file():
            rc = cli_main(["detect-pockets", str(tut_4uwh), "--backend", "builtin", "--top", "3"])
            self.assertEqual(rc, 0)

    def test_pykvfinder_subprocess_helper_and_crash_fallback(self) -> None:
        from carbondock.chemistry.pockets import _run_pykvfinder_in_subprocess, detect_and_rank_pockets, has_pykvfinder

        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp) / "hollow_sphere.pdb"
            _write_hollow_sphere_pdb(pdb_path)

            tut_4uwh = REPO_ROOT / "Doc" / "Tutorials" / "II_Off-Target_Docking" / "4uwh.pdb"
            if has_pykvfinder() and tut_4uwh.is_file():
                pockets = _run_pykvfinder_in_subprocess(tut_4uwh, step=0.6, volume_cutoff=50.0, max_pockets=5)
                self.assertGreaterEqual(len(pockets), 1)
                self.assertEqual(pockets[0].backend, "pyKVFinder")
                self.assertGreater(pockets[0].volume, 50.0)
                self.assertGreater(len(pockets[0].residues), 0)

            with patch(
                "carbondock.chemistry.pockets.detect_pockets_pykvfinder",
                side_effect=RuntimeError("pyKVFinder subprocess aborted (exit -6)"),
            ):
                fallback = detect_and_rank_pockets(pdb_path, backend="auto")
            self.assertGreaterEqual(len(fallback), 1)
            self.assertIn(fallback[0].backend, {"fpocket", "builtin"})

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

if __name__ == "__main__":
    unittest.main()
