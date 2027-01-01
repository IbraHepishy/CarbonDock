"""Tests for core data models, project I/O, SQLite .cdock store, cache, parameter registry, and citations."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
    compute_ki_and_le,
    compute_selectivity,
    rank_ligands,
    sort_poses,
)
from carbondock.core.project_io import (
    create_project_dirs,
    load_project,
    save_project,
)
from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.citations import (
    collect_used_citations,
    export_citations_txt,
    get_citation,
)
from carbondock.core.paths import KNOWN_TOOLS, _PYTHON_DEPS
from carbondock.core.cache import DockingCache, compute_docking_cache_key, sha256_file
from carbondock.core.config import CarbonDockConfig
from carbondock.core.project_db import (
    query_compound_lineage,
    record_provenance,
)
from carbondock.core.repro import (
    generate_methods_paragraph,
)
from carbondock.core.params import (
    PARAMETER_REGISTRY,
    ParameterTracker,
    validate_parameter_value,
)
import sqlite3
from carbondock.core.project_db import init_project_db

REPO_ROOT = Path(__file__).resolve().parents[1]

class TestModelsStorageCache(unittest.TestCase):
    def test_ki_le_and_selectivity(self) -> None:
        ki_val, ki_unit, le = compute_ki_and_le(-9.5, heavy_atoms=25)
        self.assertGreater(ki_val, 0.0)
        self.assertIn(ki_unit, {"nM", "uM", "mM", "M", "-"})
        self.assertAlmostEqual(le or 0.0, -9.5 / 25.0, places=5)
        sel = compute_selectivity(-10.0, -8.0)
        self.assertGreater(sel, 10.0)

    def test_project_dirs_and_collision_rename(self) -> None:
        cwd_before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            proj = Project(name="BatchScreen", location=loc, mode=DockingMode.BATCH)
            work1 = create_project_dirs(proj)
            self.assertTrue(work1.is_dir())
            self.assertTrue(proj.receptors_dir.is_dir())
            self.assertTrue(proj.ligands_dir.is_dir())
            self.assertTrue(proj.results_dir.is_dir())

            marker = work1 / "sentinel.txt"
            marker.write_text("old", encoding="utf-8")

            work2 = create_project_dirs(proj, rename_existing=True)
            self.assertEqual(work2, work1)
            self.assertFalse(marker.exists())
            backups = list(loc.glob("BatchScreen_old_*"))
            self.assertEqual(len(backups), 1)
            self.assertTrue((backups[0] / "sentinel.txt").is_file())
        self.assertEqual(os.getcwd(), cwd_before)

    def test_multi_ligand_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            proj = Project(
                name="SeriesTest",
                location=loc,
                program=DockingProgram.VINA,
                mode=DockingMode.BATCH,
                target=Receptor(
                    name="4uwh",
                    source_path=loc / "4uwh.pdb",
                    zn_atoms=[],
                    het_residues=[("A", "JXM1876")],
                ),
                target_box=DockingBox(mode=BoxMode.CUSTOM, center=(1.0, 2.0, 3.0), size=(20, 20, 20)),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="cpd_a",
                    source_path=loc / "series.sdf",
                    format="sdf",
                    smiles="c1ccccc1",
                    status=LigandStatus.COMPLETED,
                    descriptors=LigandDescriptors(heavy_atoms=6, radius_of_gyration=1.4, mw=78.11),
                    target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.4, estimated_ki=0.69, ki_unit="uM")],
                )
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0002",
                    name="cpd_b",
                    source_path=loc / "series.sdf",
                    format="sdf",
                    smiles="CCO",
                    status=LigandStatus.FAILED,
                    error="3D conformer failed",
                )
            )

            with self.assertRaises(ValueError):
                proj.add_ligand(LigandItem(id="lig_0001", name="dup", source_path=loc / "a.pdb", format="pdb"))

            saved = save_project(proj)
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.name, "project.carbondock.json")
            loaded = load_project(saved)
            self.assertEqual(loaded.name, "SeriesTest")
            self.assertEqual(loaded.mode, DockingMode.BATCH)
            self.assertEqual(loaded.target.name, "4uwh")
            self.assertEqual(len(loaded.ligands), 2)
            self.assertEqual(loaded.get_ligand("lig_0001").best_target_pose.affinity_kcal, -8.4)
            self.assertEqual(loaded.get_ligand("lig_0002").status, LigandStatus.FAILED)

    def test_string_enum_coercion_and_save_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            proj = Project(
                name="CoerceTest",
                location=loc,
                program="AutoDock Vina",  # type: ignore[arg-type]
                mode="batch",  # type: ignore[arg-type]
                target_box=DockingBox(mode="automatic"),  # type: ignore[arg-type]
            )
            self.assertIs(proj.program, DockingProgram.VINA)
            self.assertIs(proj.mode, DockingMode.BATCH)
            self.assertIs(proj.target_box.mode, BoxMode.AUTOMATIC)

            # Simulate plain str assignment (e.g. from Qt QComboBox variant) before save_project()
            proj.mode = "simple"  # type: ignore[assignment]
            saved = save_project(proj)
            loaded = load_project(saved)
            self.assertEqual(loaded.mode, DockingMode.SIMPLE)

    def test_sort_poses_vina_vs_gnina_cnn(self) -> None:
        vina_poses = [
            PoseResult(pose_id=1, affinity_kcal=-7.2),
            PoseResult(pose_id=2, affinity_kcal=-8.4),
            PoseResult(pose_id=3, affinity_kcal=-6.9),
        ]
        self.assertEqual([p.pose_id for p in sort_poses(vina_poses)], [2, 1, 3])
        lig_vina = LigandItem(id="lig_1", name="v", source_path=Path("v.sdf"), format="sdf", target_poses=vina_poses)
        self.assertEqual(lig_vina.best_target_pose.pose_id, 2)

        gnina_poses = [
            PoseResult(pose_id=1, affinity_kcal=-7.08, cnn_score=0.8087, cnn_affinity=6.617),
            PoseResult(pose_id=8, affinity_kcal=-7.72, cnn_score=0.7415, cnn_affinity=6.799),
            PoseResult(pose_id=2, affinity_kcal=-7.25, cnn_score=0.8020, cnn_affinity=6.716),
        ]
        self.assertEqual([p.pose_id for p in sort_poses(gnina_poses)], [1, 2, 8])
        lig_gnina = LigandItem(
            id="lig_2",
            name="g",
            source_path=Path("g.sdf"),
            format="sdf",
            target_poses=gnina_poses,
            offtarget_poses=list(reversed(gnina_poses)),
        )
        self.assertEqual(lig_gnina.best_target_pose.pose_id, 1)
        self.assertEqual(lig_gnina.best_offtarget_pose.pose_id, 1)

    def test_rank_ligands_vina_vs_gnina(self) -> None:
        v_low = LigandItem(
            id="lig_2",
            name="best_vina",
            source_path=Path("v2.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.4)],
        )
        v_mid = LigandItem(
            id="lig_1",
            name="mid_vina",
            source_path=Path("v1.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-7.2)],
        )
        v_none = LigandItem(
            id="lig_3",
            name="failed_vina",
            source_path=Path("v3.sdf"),
            format="sdf",
            status=LigandStatus.FAILED,
        )
        self.assertEqual([l.id for l in rank_ligands([v_none, v_mid, v_low])], ["lig_2", "lig_1", "lig_3"])

        g_top = LigandItem(
            id="lig_3",
            name="best_cnn",
            source_path=Path("g3.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-7.5, cnn_score=0.95)],
        )
        g_low = LigandItem(
            id="lig_1",
            name="low_cnn",
            source_path=Path("g1.sdf"),
            format="sdf",
            target_poses=[PoseResult(pose_id=1, affinity_kcal=-10.2, cnn_score=0.45)],
        )
        g_none = LigandItem(
            id="lig_2",
            name="failed_gnina",
            source_path=Path("g2.sdf"),
            format="sdf",
            status=LigandStatus.FAILED,
        )
        self.assertEqual([l.id for l in rank_ligands([g_none, g_low, g_top])], ["lig_3", "lig_1", "lig_2"])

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
            self.assertEqual(keys[0], "carbondock")
            self.assertIn("vina", keys)
            # Website-only third-party utilities remain excluded from papers_only exports
            all_keys = [e.key for e in collect_used_citations(proj, papers_only=False)]
            self.assertIn("carbondock", all_keys)
            for unused in ("smina", "gnina", "autodock4", "autodock4zn", "plip", "fpocket", "pdb2pqr", "xlsxwriter"):
                self.assertNotIn(unused, keys)
            # admet_ai fallback detects backend == "admet-ai" even without record_tool
            proj.ligands[0].admet_profile = {"basis": "ml_prediction", "backend": "admet-ai"}
            self.assertIn("admet_ai", [e.key for e in collect_used_citations(proj)])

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
            self.assertEqual(keys[0], "carbondock")
            for expected in ("carbondock", "gnina", "pdb2pqr", "pykvfinder", "plip", "obabel"):
                self.assertIn(expected, keys)
            # Unused engines/tools AND website-only third-party packages must be excluded
            for excluded in ("vina", "smina", "autodock4", "fpocket", "pymol", "rdkit", "meeko", "lxml", "xlsxwriter", "pandas", "pyside6"):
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
            self.assertIn("Hepishy IM. CarbonDock", txt)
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

    def test_cdock_sqlite_roundtrip_and_8level_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="TrustProj",
                location=root,
                program=DockingProgram.VINA,
                target=Receptor(name="rec", source_path=root / "rec.pdb"),
                target_box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0)),
            )
            create_project_dirs(proj)
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="aspirin",
                    source_path=root / "asp.smi",
                    format="smi",
                    smiles="CC(=O)Oc1ccccc1C(=O)[O-]",
                    original_smiles="CC(=O)Oc1ccccc1C(=O)O",
                    standardized_smiles="CC(=O)Oc1ccccc1C(=O)[O-]",
                    parent_id="CMPD_01",
                    inchikey="BSYNRYMUTXBXSQ-UHFFFAOYSA-M",
                    state_label="deprot",
                    state_id="CMPD_01:deprot",
                    conformer_id="conf_01",
                    atom_map_id="0123456789abcdef",
                    protonation_backend="dimorphite_dl",
                    prep_backend="meeko",
                    status=LigandStatus.COMPLETED,
                    target_poses=[
                        PoseResult(
                            pose_id=1,
                            affinity_kcal=-7.8,
                            bond_order_preserved=True,
                            audit={"status": "Evidence Consistent"},
                        )
                    ],
                )
            )
            save_project(proj)
            self.assertTrue(proj.manifest_path.is_file())
            self.assertTrue(proj.db_path.is_file())

            record_provenance(proj.db_path, "test_event", {"note": "ok"})
            loaded_db = load_project(proj.db_path)
            self.assertEqual(loaded_db.name, "TrustProj")
            l1 = loaded_db.get_ligand("lig_0001")
            assert l1 is not None
            self.assertEqual(l1.standardized_smiles, "CC(=O)Oc1ccccc1C(=O)[O-]")
            self.assertEqual(l1.state_id, "CMPD_01:deprot")
            self.assertEqual(l1.conformer_id, "conf_01")
            self.assertEqual(l1.atom_map_id, "0123456789abcdef")
            self.assertEqual(l1.target_poses[0].audit.get("status"), "Evidence Consistent")

            lineage = query_compound_lineage(proj.db_path)
            self.assertEqual(len(lineage), 1)
            self.assertEqual(lineage[0]["compound_id"], "CMPD_01")
            self.assertEqual(lineage[0]["inchikey"], "BSYNRYMUTXBXSQ-UHFFFAOYSA-M")

    def test_sha256_docking_cache_hit_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rec = root / "r.pdbqt"
            lig = root / "l.pdbqt"
            pose_pdb = root / "pose1.pdb"
            rec.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n", encoding="utf-8")
            lig.write_text("ATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n", encoding="utf-8")
            pose_pdb.write_text("HETATM    1  C1  LIG Z   1       0.000   0.000   0.000  1.00  0.00           C  \nEND\n", encoding="utf-8")
            box = DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0))

            self.assertEqual(len(sha256_file(rec)), 64)
            k1 = compute_docking_cache_key(rec, lig, box, "AutoDock Vina", {"exhaustiveness": 8, "seed": 42})
            k2 = compute_docking_cache_key(rec, lig, box, "AutoDock Vina", {"seed": 42, "exhaustiveness": 8})
            k3 = compute_docking_cache_key(rec, lig, box, "AutoDock Vina", {"exhaustiveness": 16, "seed": 42})
            self.assertEqual(k1, k2)
            self.assertNotEqual(k1, k3)

            cache = DockingCache(root / "proj.cdock")
            self.assertIsNone(cache.get(k1))
            cache.put(k1, [PoseResult(pose_id=1, affinity_kcal=-8.2, pdb_path=pose_pdb)])
            hit = cache.get(k1)
            assert hit is not None
            self.assertEqual(len(hit), 1)
            self.assertAlmostEqual(hit[0].affinity_kcal, -8.2)

            # Deleting referenced pose file automatically invalidates cache hit
            pose_pdb.unlink()
            self.assertIsNone(cache.get(k1))
            self.assertEqual(cache.clear(), 1)

    def test_parameter_registry_validation_overrides_and_project_roundtrip(self) -> None:
        self.assertIn("docking.exhaustiveness", PARAMETER_REGISTRY)
        self.assertIn("audit.qc_policy", PARAMETER_REGISTRY)
        self.assertTrue(validate_parameter_value("docking.exhaustiveness", 8)[0])
        self.assertFalse(validate_parameter_value("docking.exhaustiveness", 999)[0])
        self.assertTrue(validate_parameter_value("consensus.method", "ecr")[0])
        self.assertFalse(validate_parameter_value("consensus.method", "bogus")[0])

        cfg = CarbonDockConfig()
        tracker = ParameterTracker.resolve(
            cfg,
            autopilot_updates={"docking.exhaustiveness": (4, "Quick Screen")},
            overrides={"pdb2pqr.forcefield": "CHARMM"},
        )
        self.assertEqual(tracker.resolved["docking.exhaustiveness"].source, "autopilot")
        self.assertEqual(tracker.resolved["pdb2pqr.forcefield"].source, "user_override")
        self.assertTrue(tracker.has_advanced_overrides())
        self.assertIn("pdb2pqr.forcefield", tracker.advanced_overrides())

        # Strict parity: every scientific/workflow field in CarbonDockConfig maps to PARAMETER_REGISTRY
        from dataclasses import fields as dc_fields
        from carbondock.core.params import CONFIG_FIELD_TO_PARAM_KEY, _defaults_from_config

        excluded_sections = {"ui", "log", "tool_paths"}
        excluded_fields = {("project", "default_directory")}
        expected_pairs: set[tuple[str, str]] = set()
        for f in dc_fields(cfg):
            if f.name in excluded_sections:
                continue
            sub = getattr(cfg, f.name)
            for sf in dc_fields(sub):
                pair = (f.name, sf.name)
                if pair not in excluded_fields:
                    expected_pairs.add(pair)
        self.assertEqual(set(CONFIG_FIELD_TO_PARAM_KEY.keys()), expected_pairs)
        defaults = _defaults_from_config(cfg)
        for pair, key in CONFIG_FIELD_TO_PARAM_KEY.items():
            self.assertIn(key, PARAMETER_REGISTRY, f"Missing registry entry for {pair} -> {key}")
            self.assertIn(key, defaults, f"Missing default value for {key}")
            ok, err = validate_parameter_value(key, defaults[key])
            self.assertTrue(ok, f"Default for {key} failed validation: {err}")

        # Bundled 4ASD guided example is discoverable and included in package-data
        from carbondock.core.paths import get_bundled_guided_example_dir

        ex_dir = get_bundled_guided_example_dir()
        self.assertIsNotNone(ex_dir)
        assert ex_dir is not None
        self.assertTrue((ex_dir / "4asd.pdb").is_file())
        self.assertTrue((ex_dir / "vegfr2_inhibitors.smi").is_file())
        self.assertIn(
            "data/examples/4asd_vegfr2/*",
            (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"),
        )

        restored_tracker = ParameterTracker.from_dict(tracker.to_dict())
        self.assertEqual(restored_tracker.get("pdb2pqr.forcefield"), "CHARMM")
        self.assertTrue(restored_tracker.has_advanced_overrides())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="ParamRoundtrip",
                location=root,
                parameter_provenance=tracker.to_dict(),
                autopilot_log=[{"rule_id": "cocrystal_hetero_box", "title": "Co-crystal box proposed"}],
            )
            save_project(proj)
            loaded_json = load_project(proj.manifest_path)
            loaded_db = load_project(proj.db_path)
            self.assertEqual(loaded_json.parameter_provenance["pdb2pqr.forcefield"]["value"], "CHARMM")
            self.assertEqual(loaded_db.autopilot_log[0]["rule_id"], "cocrystal_hetero_box")

            methods = generate_methods_paragraph(loaded_json, config=cfg)
            self.assertIn("Automated protocol rules recorded 1 decision(s)", methods)

    def test_project_db_creates_expected_indexes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = init_project_db(Path(tmp) / "study.cdock")
            conn = sqlite3.connect(str(db))
            try:
                rows = conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
                names = {r[0] for r in rows}
            finally:
                conn.close()
            for expected in (
                "idx_compounds_compound_id",
                "idx_compounds_inchikey",
                "idx_poses_ligand_id",
                "idx_poses_engine",
                "idx_provenance_event",
            ):
                self.assertIn(expected, names)

    def test_cdock_resolve_heal_relocate_and_recent_dedup(self) -> None:
        from carbondock.core.config import CarbonDockConfig
        from carbondock.core.project_io import resolve_project_path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = Project(name="CdockProj", location=root, program=DockingProgram.VINA)
            save_project(proj)
            self.assertTrue(proj.db_path.is_file())

            # Directory containing only .cdock resolves cleanly
            proj.manifest_path.unlink()
            self.assertEqual(resolve_project_path(proj.work_dir), proj.db_path)
            loaded_dir = load_project(proj.work_dir)
            self.assertEqual(loaded_dir.name, "CdockProj")

            # Heal cache-only .cdock (no project_json) from sibling project.carbondock.json
            save_project(proj)
            stale_db = proj.work_dir / "heal.cdock"
            init_project_db(stale_db)
            healed = load_project(stale_db)
            self.assertEqual(healed.name, "CdockProj")
            # Now stale_db itself holds project_json and loads standalone
            proj.manifest_path.unlink()
            self.assertEqual(load_project(stale_db).name, "CdockProj")

            # Relocate moved project directory transparently
            moved_root = root / "moved"
            moved_root.mkdir()
            moved_dir = moved_root / "CdockProj"
            proj.work_dir.rename(moved_dir)
            relocated = load_project(moved_dir / "CdockProj.cdock")
            self.assertEqual(relocated.location.resolve(), moved_root.resolve())

            # Recent projects deduplicate .cdock and project.carbondock.json for same folder
            cfg = CarbonDockConfig()
            cfg.add_recent_project(moved_dir / "project.carbondock.json")
            cfg.add_recent_project(moved_dir / "CdockProj.cdock")
            self.assertEqual(len(cfg.ui.recent_projects), 1)
            self.assertTrue(cfg.ui.recent_projects[0].endswith("CdockProj.cdock"))

if __name__ == "__main__":
    unittest.main()
