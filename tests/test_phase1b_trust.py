"""Phase 1B tests: .cdock SQLite store, 8-level identity, SHA-256 cache, 5-layer Pose Audit, PDBFixer, AD4 parallel & repro bundles."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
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
from carbondock.cli import main as cli_main
from carbondock.core.cache import DockingCache, compute_docking_cache_key, sha256_file
from carbondock.core.config import CarbonDockConfig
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
from carbondock.core.paths import ToolRegistry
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
from carbondock.engines.base import DockingJob


def _write_minimal_benzene_sdf(path: Path, shift_x: float = 0.0) -> Path:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("c1ccccc1"))
    AllChem.EmbedMolecule(mol, randomSeed=42)
    conf = mol.GetConformer()
    for i in range(mol.GetNumAtoms()):
        p = conf.GetAtomPosition(i)
        conf.SetAtomPosition(i, (p.x + shift_x, p.y, p.z))
    w = Chem.SDWriter(str(path))
    w.write(mol)
    w.close()
    return path


class TestPhase1BTrust(unittest.TestCase):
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

    def test_five_layer_pose_audit_and_contact_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pose_sdf = _write_minimal_benzene_sdf(root / "pose.sdf", shift_x=0.0)
            far_rec = root / "far_rec.pdb"
            far_rec.write_text(
                "ATOM      1  CA  ALA A   1      20.000  20.000  20.000  1.00 20.00           C  \nEND\n",
                encoding="utf-8",
            )
            box = DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0))

            lig = LigandItem(
                id="lig_0001",
                name="benzene",
                source_path=pose_sdf,
                format="sdf",
                inchikey="UHOVQNZJYSORNB-UHFFFAOYSA-N",
            )
            pose = PoseResult(pose_id=1, affinity_kcal=-6.5, sdf_path=pose_sdf, bond_order_preserved=True, ref_rmsd=1.2)
            aud = audit_pose(pose, lig, receptor_pdb=far_rec, box=box, pose_rmsd_cutoff=2.0)
            self.assertEqual(aud.status, "Evidence Consistent")
            self.assertEqual(aud.binding_mode_evidence["redock_gate"], "pass")
            self.assertEqual(aud.disclaimer, AUDIT_DISCLAIMER)
            self.assertIn("Evidence Consistent", format_audit_tooltip(aud))

            # Out-of-box pose triggers QC Failed
            out_box = DockingBox(mode=BoxMode.CUSTOM, center=(50.0, 50.0, 50.0), size=(10.0, 10.0, 10.0))
            aud_oob = audit_pose(pose, lig, receptor_pdb=far_rec, box=out_box)
            self.assertEqual(aud_oob.status, "QC Failed")
            self.assertFalse(aud_oob.structural_compatibility["in_box"])

            # Redock RMSD > 2.0 triggers Review Required
            pose_warn = PoseResult(pose_id=2, affinity_kcal=-6.1, sdf_path=pose_sdf, bond_order_preserved=True, ref_rmsd=3.4)
            aud_warn = audit_pose(pose_warn, lig, receptor_pdb=far_rec, box=box)
            self.assertEqual(aud_warn.status, "Review Required")
            self.assertEqual(aud_warn.binding_mode_evidence["redock_gate"], "warn")

            # Contact recovery calculation
            ref_rep = PLIPReport(
                ligand_id="ref",
                ligand_name="ref",
                receptor_name="rec",
                binding_sites=[
                    BindingSiteProfile(
                        bsid="1",
                        ligand_name="ref",
                        ligand_type="SMALLMOLECULE",
                        chain="A",
                        position="1",
                        interactions=[
                            InteractionRecord(kind="hbond", res_type="ASP", res_nr="112", res_chain="A", distance=2.8),
                            InteractionRecord(kind="hydrophobic", res_type="PHE", res_nr="210", res_chain="A", distance=3.7),
                        ],
                    )
                ],
            )
            pose_rep = PLIPReport(
                ligand_id="lig_0001",
                ligand_name="benzene",
                receptor_name="rec",
                pose_id=1,
                binding_sites=[
                    BindingSiteProfile(
                        bsid="1",
                        ligand_name="benzene",
                        ligand_type="SMALLMOLECULE",
                        chain="A",
                        position="1",
                        interactions=[
                            InteractionRecord(kind="hbond", res_type="ASP", res_nr="112", res_chain="A", distance=2.9),
                        ],
                    )
                ],
            )
            self.assertAlmostEqual(compute_contact_recovery(ref_rep, pose_rep) or 0.0, 50.0)

            proj = Project(
                name="AuditProj",
                location=root,
                target=Receptor(name="rec", source_path=far_rec),
                target_box=box,
                ligands=[lig],
            )
            lig.target_poses = [pose]
            proj_audits = audit_project_poses(proj, plip_reports=[pose_rep], ref_plip=ref_rep)
            self.assertIn("lig_0001", proj_audits)

    def test_spyrmsd_optional_hook_and_pdbfixer_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = _write_minimal_benzene_sdf(root / "b1.sdf", shift_x=0.0)
            p2 = _write_minimal_benzene_sdf(root / "b2.sdf", shift_x=1.5)
            with patch("carbondock.analysis.rmsd._try_spyrmsd", return_value=1.234) as m_spy:
                val = compute_heavy_atom_rmsd(p1, p2)
            m_spy.assert_called_once()
            self.assertAlmostEqual(val, 1.234)

            rec = root / "rec.pdb"
            rec.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
            diag = inspect_missing_receptor_features(rec)
            self.assertIn("pdbfixer_available", diag)
            with patch("carbondock.chemistry.receptor_prep.has_pdbfixer", return_value=False):
                with self.assertRaises(RuntimeError):
                    repair_receptor_with_pdbfixer(rec, root / "repaired.pdb")

    def test_ad4_parallel_batch_and_repro_bundle_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="BundleProj",
                location=root,
                program=DockingProgram.AD4,
                target=Receptor(name="rec", source_path=root / "rec.pdb", prepared_pdbqt=root / "rec.pdbqt"),
                target_box=DockingBox(mode=BoxMode.CUSTOM, center=(0.0, 0.0, 0.0), size=(20.0, 20.0, 20.0)),
            )
            create_project_dirs(proj)
            Path(proj.target.source_path).write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
            Path(proj.target.prepared_pdbqt).write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n", encoding="utf-8")

            lig_qt = root / "lig.pdbqt"
            lig_qt.write_text("ROOT\nATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \nENDROOT\nTORSDOF 0\n", encoding="utf-8")
            l1 = LigandItem(id="lig_0001", name="L1", source_path=lig_qt, format="pdbqt", prepared_pdbqt=lig_qt, status=LigandStatus.COMPLETED)
            l2 = LigandItem(id="lig_0002", name="L2", source_path=lig_qt, format="pdbqt", prepared_pdbqt=lig_qt, status=LigandStatus.COMPLETED)
            l1.target_poses = [PoseResult(pose_id=1, affinity_kcal=-8.1, bond_order_preserved=True, audit={"status": "Evidence Consistent"})]
            proj.add_ligand(l1)
            proj.add_ligand(l2)
            save_project(proj)

            # AD4 parallel batch execution with mocked autogrid/autodock
            fake_bin = root / "fake_ad4"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            reg = ToolRegistry(overrides={"autodock4": fake_bin, "autogrid4": fake_bin})
            eng = AD4Engine(tools=reg)
            from carbondock.core.runner import TaskResult

            def _fake_ad4_run(spec, **_kwargs):
                if spec.command and "-l" in spec.command and spec.cwd:
                    dlg = Path(spec.cwd) / spec.command[spec.command.index("-l") + 1]
                    dlg.write_text(
                        "    1 |     -7.50 |   1 |     -7.50 |     0.00 | x\n"
                        "DOCKED: MODEL        1\n"
                        "DOCKED: ATOM      1  C1  UNL     1       0.000   0.000   0.000  0.00  0.00    +0.000 C \n"
                        "DOCKED: ENDMDL\n",
                        encoding="utf-8",
                    )
                return TaskResult(name=spec.name, returncode=0)

            jobs = [
                DockingJob(l1, proj.target, proj.target_box, proj.ligand_results_dir("lig_0001") / "target"),
                DockingJob(l2, proj.target, proj.target_box, proj.ligand_results_dir("lig_0002") / "target"),
            ]
            with patch("carbondock.engines.ad4_engine.TaskRunner.run", side_effect=_fake_ad4_run):
                outs = eng.dock_batch(jobs, max_workers=2)
            self.assertEqual(len(outs), 2)
            self.assertTrue(all(o.ok for o in outs))

            # Reproducibility bundle + tamper verification + CLI
            methods = generate_methods_paragraph(proj)
            self.assertIn("CarbonDock", methods)
            self.assertIn("5-layer Pose Audit", methods)
            bundle = root / "BundleProj.carbondock.zip"
            export_reproducibility_bundle(proj, bundle)
            self.assertTrue(bundle.is_file())
            ver = verify_reproducibility_bundle(bundle)
            self.assertTrue(ver["ok"], ver)
            self.assertGreaterEqual(ver["verified_files"], 5)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["reproduce", str(bundle), "--verify-only"])
            self.assertEqual(rc, 0)
            self.assertIn("Integrity status: OK", buf.getvalue())

            # Tamper a file inside the zip and confirm SHA-256 mismatch detection
            tampered = root / "tampered.carbondock.zip"
            with zipfile.ZipFile(bundle, "r") as z_in, zipfile.ZipFile(tampered, "w") as z_out:
                for info in z_in.infolist():
                    data = z_in.read(info.filename)
                    if info.filename == "methods.txt":
                        data = b"TAMPERED CONTENT\n"
                    z_out.writestr(info, data)
            ver_bad = verify_reproducibility_bundle(tampered)
            self.assertFalse(ver_bad["ok"])
            self.assertTrue(any(m["file"] == "methods.txt" for m in ver_bad["hash_mismatches"]))

            # BibTeX formatter sanity
            from carbondock.core.citations import get_citation

            bib = format_citations_bibtex([get_citation("vina")])  # type: ignore[list-item]
            self.assertIn("@misc{", bib)

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_phase1b_gui_controls(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.results_tab import ResultsTab
        from carbondock.gui.steps.step3_receptor import ReceptorStepWidget
        from carbondock.gui.steps.step7_run import RunDockingStepWidget

        _app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()

        s3 = ReceptorStepWidget(cfg)
        s7 = RunDockingStepWidget(cfg)
        rt = ResultsTab(config=cfg)
        try:
            self.assertTrue(hasattr(s3, "repair_btn"))
            self.assertTrue(s7.use_cache_cb.isChecked())
            self.assertTrue(hasattr(rt, "repro_bundle_btn"))
            self.assertTrue(hasattr(rt, "redock_gate_badge"))
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                proj = Project(
                    name="GuiAudit",
                    location=root,
                    reference_ligand=root / "ref.pdb",
                    target=Receptor(name="rec", source_path=root / "rec.pdb"),
                )
                proj.add_ligand(
                    LigandItem(
                        id="lig_0001",
                        name="A1",
                        source_path=root / "a.pdb",
                        format="pdb",
                        status=LigandStatus.COMPLETED,
                        target_poses=[
                            PoseResult(
                                pose_id=1,
                                affinity_kcal=-8.4,
                                ref_rmsd=1.35,
                                bond_order_preserved=True,
                                audit={"status": "Evidence Consistent"},
                            )
                        ],
                    )
                )
                rt.set_project(proj)
                self.assertIn("PASS", rt.redock_gate_badge.text())
                headers = [rt.ranking_table.horizontalHeaderItem(c).text() for c in range(rt.ranking_table.columnCount())]
                self.assertIn("Pose Audit", headers)
                audit_col = headers.index("Pose Audit")
                self.assertEqual(rt.ranking_table.item(0, audit_col).text(), "Evidence Consistent")
        finally:
            s3.close()
            s7.close()
            rt.close()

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

    def test_export_series_xlsx_four_clean_sheets(self) -> None:
        import xml.etree.ElementTree as ET
        from carbondock.analysis.plip_export import export_series_csv, export_series_xlsx
        from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
        from carbondock.analysis.plip_service import _has_xlsxwriter
        from carbondock.core.models import LigandDescriptors

        if not _has_xlsxwriter():
            self.skipTest("XlsxWriter not installed")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project(
                name="FourSheetProj",
                location=root,
                target=Receptor(name="1M17", source_path=root / "1M17.pdb"),
            )
            proj.add_ligand(
                LigandItem(
                    id="lig_0001",
                    name="Erlotinib",
                    source_path=root / "erl.sdf",
                    format="sdf",
                    smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                    standardized_smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                    original_smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
                    inchikey="AAKJLRGGTJKAMG-UHFFFAOYSA-N",
                    state_id="state_01",
                    protonation_backend="dimorphite-dl",
                    prep_backend="meeko",
                    status=LigandStatus.COMPLETED,
                    descriptors=LigandDescriptors(
                        heavy_atoms=29,
                        mw=393.44,
                        logp=3.20,
                        hbd=1,
                        hba=7,
                        tpsa=74.73,
                        rot_bonds=10,
                        lipinski_violations=0,
                        qed=0.612,
                        fsp3=0.318,
                    ),
                    target_poses=[
                        PoseResult(
                            pose_id=1,
                            affinity_kcal=-8.9,
                            ref_rmsd=1.42,
                            bond_order_preserved=True,
                            audit={
                                "status": "Evidence Consistent",
                                "conformational_strain": {"strain_kcal": 2.3},
                                "binding_mode_evidence": {"redock_gate": "pass"},
                            },
                        )
                    ],
                )
            )
            rep = PLIPReport(
                ligand_id="lig_0001",
                ligand_name="Erlotinib",
                receptor_name="1M17",
                pose_id=1,
                binding_sites=[
                    BindingSiteProfile(
                        bsid="1",
                        ligand_name="Erlotinib",
                        ligand_type="SMALLMOLECULE",
                        chain="A",
                        position="1",
                        interactions=[
                            InteractionRecord(kind="hbond", res_type="MET", res_nr="769", res_chain="A", distance=2.81),
                        ],
                    )
                ],
            )
            xlsx_path = export_series_xlsx(proj, [rep], root / "out.xlsx")
            self.assertTrue(xlsx_path.is_file())
            with zipfile.ZipFile(xlsx_path, "r") as zf:
                wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
                root_el = ET.fromstring(wb_xml)
                ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                sheet_names = [el.attrib["name"] for el in root_el.findall(".//m:sheets/m:sheet", ns)]
                self.assertEqual(
                    sheet_names,
                    [
                        "Docking Results",
                        "Ligand Properties",
                        "Interaction Fingerprint",
                        "Detailed Interactions",
                    ],
                )
                shared = zf.read("xl/sharedStrings.xml").decode("utf-8") if "xl/sharedStrings.xml" in zf.namelist() else ""
                s1 = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
                s2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
                self.assertIn("Best Affinity (kcal/mol)", shared)
                self.assertIn("Bond Order Preserved", shared)
                self.assertIn("Yes", shared)
                self.assertIn("InChIKey", shared)
                self.assertIn("TPSA", shared)
                self.assertIn("frozen", s1.lower())
                self.assertIn("frozen", s2.lower())
                self.assertNotIn("AAKJLRGGTJKAMG-UHFFFAOYSA-N", s1)
                self.assertIn("AAKJLRGGTJKAMG-UHFFFAOYSA-N", shared)

                # Confirm Sheet 1 does NOT reference InChIKey / TPSA headers via sharedStrings index lookup
                sst_el = ET.fromstring(shared)
                strings = ["".join(t.text or "" for t in si.findall(".//m:t", ns)) for si in sst_el.findall("m:si", ns)]

                def _sheet_texts(sheet_xml: str) -> set[str]:
                    el = ET.fromstring(sheet_xml)
                    out: set[str] = set()
                    for c in el.findall(".//m:c", ns):
                        if c.attrib.get("t") == "s":
                            v = c.find("m:v", ns)
                            if v is not None and v.text is not None:
                                out.add(strings[int(v.text)])
                    return out

                s1_texts = _sheet_texts(s1)
                s2_texts = _sheet_texts(s2)
                self.assertIn("Best Affinity (kcal/mol)", s1_texts)
                self.assertIn("Evidence Consistent", s1_texts)
                self.assertNotIn("InChIKey", s1_texts)
                self.assertNotIn("MW (Da)", s1_texts)
                self.assertIn("InChIKey", s2_texts)
                self.assertIn("MW (Da)", s2_texts)
                self.assertIn("cLogP", s2_texts)
                self.assertIn("HBD", s2_texts)
                self.assertIn("HBA", s2_texts)
                self.assertIn("TPSA (Å²)", s2_texts)
                self.assertIn("QED", s2_texts)
                self.assertIn("AAKJLRGGTJKAMG-UHFFFAOYSA-N", s2_texts)

            # CSV export keeps Yes/No bool formatting and enriched columns
            summary_csv, _ifp_csv = export_series_csv(proj, [rep], root / "csv_out")
            csv_txt = summary_csv.read_text(encoding="utf-8")
            self.assertIn("bond_order_preserved", csv_txt)
            self.assertIn("Yes", csv_txt)

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_environment_pdbfixer_install_now_and_export_dialog(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.core.paths import ToolRegistry
        from carbondock.gui.main_window import _EnvironmentTab
        from carbondock.gui.results_tab import _ExportOptionsDialog
        from carbondock.gui.steps.step3_receptor import ReceptorStepWidget

        _app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        tools = ToolRegistry.from_config(cfg)

        env = _EnvironmentTab(cfg, tools)
        try:
            plugin_names = [
                env.plugins_table.item(r, 1).text()
                for r in range(env.plugins_table.rowCount())
                if env.plugins_table.item(r, 1) is not None
            ]
            self.assertIn("pdbfixer", plugin_names)
        finally:
            env.close()

        dlg = _ExportOptionsDialog(None, has_xlsx=True, has_reports=True)
        try:
            opts = dlg.selected_options()
            self.assertTrue(opts["xlsx"])
            self.assertTrue(opts["html"])
            self.assertTrue(opts["svg"])
            self.assertTrue(opts["citations"])
            self.assertFalse(opts["csv"])
        finally:
            dlg.close()

        s3 = ReceptorStepWidget(cfg)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                rec_file = Path(tmp) / "rec.pdb"
                rec_file.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n", encoding="utf-8")
                proj = Project(
                    name="PopupTest",
                    location=Path(tmp),
                    target=Receptor(name="rec", source_path=rec_file),
                )
                s3.set_project(proj)
                emitted: list[str] = []
                s3.install_component_requested.connect(emitted.append)

                class FakeMsgBox:
                    class Icon:
                        Information = 1

                    class ButtonRole:
                        AcceptRole = 0

                    class StandardButton:
                        Cancel = 0

                    def __init__(self, _parent=None) -> None:
                        self._buttons: list[object] = []

                    def setIcon(self, _icon) -> None:
                        pass

                    def setWindowTitle(self, _title) -> None:
                        pass

                    def setText(self, _text) -> None:
                        pass

                    def addButton(self, label, _role=None):
                        btn = object() if isinstance(label, int) else label
                        self._buttons.append(btn)
                        return btn

                    def exec(self) -> int:
                        return 0

                    def clickedButton(self):
                        return self._buttons[0]

                with patch("carbondock.gui.steps.step3_receptor.has_pdbfixer", return_value=False), \
                     patch("carbondock.gui.steps.step3_receptor.QMessageBox", FakeMsgBox):
                    s3._repair_target_receptor()
                self.assertEqual(emitted, ["pdbfixer"])
        finally:
            s3.close()

    def test_audit_inchikey_refresh_and_tethered_mmff_strain(self) -> None:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        from carbondock.analysis.pose_audit import _compute_mmff_strain, audit_pose
        from carbondock.chemistry.ligand_prep import prepare_ligand
        from carbondock.chemistry.pose_reconstruct import compute_inchikey
        from carbondock.core.paths import ToolRegistry

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Build a real 3D aromatic+alkyne ligand (phenylacetylene) without CONECT records in PDB
            mol = Chem.AddHs(Chem.MolFromSmiles("C#Cc1ccccc1"))
            AllChem.EmbedMolecule(mol, randomSeed=42)
            AllChem.MMFFOptimizeMolecule(mol)

            # Write SDF (true prepared chemical graph) and PDB (no CONECT)
            prep_sdf = root / "pa_h.sdf"
            w = Chem.SDWriter(str(prep_sdf))
            w.write(mol)
            w.close()
            raw_pdb = root / "pa_raw.pdb"
            Chem.MolToPDBFile(mol, str(raw_pdb), flavor=0)

            true_ik = compute_inchikey(mol_path=prep_sdf)
            # Simulate stale single-bond/wrong-graph InChIKey from raw PDB ingestion
            stale_ik = compute_inchikey(smiles="CCC1CCCCC1")
            self.assertNotEqual(true_ik.split("-")[0], stale_ik.split("-")[0])

            # audit_pose should prioritize ligand.prepared_sdf over stale ligand.inchikey
            lig = LigandItem(
                id="lig_0001",
                name="PA",
                source_path=raw_pdb,
                format="pdb",
                prepared_sdf=prep_sdf,
                inchikey=stale_ik,
            )
            pose = PoseResult(pose_id=1, affinity_kcal=-7.2, sdf_path=prep_sdf, bond_order_preserved=True)
            aud = audit_pose(pose, lig)
            self.assertTrue(aud.chemical_identity["inchikey_match"])
            self.assertTrue(aud.chemical_identity["passed"])
            self.assertNotEqual(aud.status, "QC Failed")

            # prepare_ligand should refresh a stale pre-prep InChIKey when obabel is available
            tools = ToolRegistry()
            if tools.find_executable("obabel") is not None:
                prep_item = LigandItem(
                    id="lig_0002",
                    name="PA_prep",
                    source_path=prep_sdf,
                    format="sdf",
                    smiles="C#Cc1ccccc1",
                    inchikey=stale_ik,
                )
                prepare_ligand(prep_item, root / "prep_work", protonate=False, tools=tools)
                self.assertEqual(prep_item.status, LigandStatus.READY)
                self.assertEqual(prep_item.inchikey.split("-")[0], true_ik.split("-")[0])
                self.assertEqual(prep_item.standardized_smiles, prep_item.smiles)

            # 2. Perturb heavy-atom coordinates slightly (~0.04 A) and strip Hs so _compute_mmff_strain
            # must re-add unminimized hydrogens and handle small bond-length mismatches.
            heavy = Chem.RemoveHs(Chem.Mol(mol))
            conf = heavy.GetConformer()
            for idx in range(heavy.GetNumAtoms()):
                p = conf.GetAtomPosition(idx)
                shift = 0.04 if (idx % 2 == 0) else -0.04
                conf.SetAtomPosition(idx, (p.x + shift, p.y - shift * 0.5, p.z + shift * 0.25))
            jitter_sdf = root / "pa_jitter.sdf"
            wj = Chem.SDWriter(str(jitter_sdf))
            wj.write(heavy)
            wj.close()

            strain_info = _compute_mmff_strain(jitter_sdf)
            self.assertIsNotNone(strain_info["strain_kcal"])
            self.assertLess(strain_info["strain_kcal"], 10.0, strain_info)
            self.assertFalse(strain_info["elevated"], strain_info)

    def test_pocket_proximity_receptor_health_and_step3_gui(self) -> None:
        from carbondock.chemistry.receptor_prep import inspect_missing_receptor_features
        from carbondock.chemistry.structure import StructureInfo

        def _atom_line(rec: str, serial: int, name: str, res: str, ch: str, seq: int, x: float, y: float, z: float, elem: str) -> str:
            return (
                f"{rec:<6}{serial:>5d}  {name:<3} {res:>3} {ch}{seq:>4d}    "
                f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2}  \n"
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Truncated LYS (missing CG, CD, CE, NZ) at x=4.0 (4 A from site at x=0.0)
            near_pdb = root / "near_missing.pdb"
            near_pdb.write_text(
                _atom_line("ATOM", 1, "N", "LYS", "A", 10, 4.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "LYS", "A", 10, 4.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "LYS", "A", 10, 5.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "LYS", "A", 10, 5.5, 0.0, 0.0, "O")
                + _atom_line("ATOM", 5, "CB", "LYS", "A", 10, 4.5, 1.2, 0.0, "C")
                + _atom_line("HETATM", 6, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
                + "END\n",
                encoding="utf-8",
            )
            near_info = StructureInfo(near_pdb)
            near_health = near_info.inspect_health(site_coords=[(0.0, 0.0, 0.0)])
            self.assertTrue(near_health.site_reference_used)
            self.assertTrue(near_health.missing_sidechain_atoms)
            self.assertTrue(near_health.pocket_issues)
            self.assertEqual(near_health.repair_recommendation, "recommended")
            self.assertTrue(any("repair recommended" in w.lower() for w in near_health.warnings))

            # Receptor prep helper exposes proximity keys
            diag = inspect_missing_receptor_features(near_pdb, site_coords=[(0.0, 0.0, 0.0)])
            self.assertEqual(diag["repair_recommendation"], "recommended")
            self.assertTrue(diag["pocket_issues"])
            self.assertTrue(diag["missing_sidechain_atoms"])

            # Without site_coords: site_reference_used is False and warnings are preserved
            no_site_health = near_info.inspect_health()
            self.assertFalse(no_site_health.site_reference_used)
            self.assertEqual(no_site_health.repair_recommendation, "optional")
            self.assertTrue(no_site_health.missing_sidechain_atoms)
            self.assertTrue(no_site_health.warnings)

            # Truncated LYS + chain break 25 A away from site at x=0.0
            distal_pdb = root / "distal_missing.pdb"
            distal_pdb.write_text(
                _atom_line("ATOM", 1, "N", "LYS", "A", 10, 25.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "LYS", "A", 10, 25.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "LYS", "A", 10, 26.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "LYS", "A", 10, 26.5, 0.0, 0.0, "O")
                + _atom_line("ATOM", 5, "CB", "LYS", "A", 10, 25.5, 1.2, 0.0, "C")
                + _atom_line("ATOM", 6, "N", "ALA", "A", 20, 30.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 7, "CA", "ALA", "A", 20, 30.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 8, "C", "ALA", "A", 20, 31.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 9, "O", "ALA", "A", 20, 31.5, 0.0, 0.0, "O")
                + _atom_line("HETATM", 10, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
                + "END\n",
                encoding="utf-8",
            )
            distal_health = StructureInfo(distal_pdb).inspect_health(site_coords=[(0.0, 0.0, 0.0)])
            self.assertEqual(distal_health.pocket_issues, [])
            self.assertTrue(distal_health.distal_issues)
            self.assertEqual(distal_health.repair_recommendation, "not_needed")
            self.assertTrue(any("safe to ignore" in w.lower() for w in distal_health.warnings))

            if importlib.util.find_spec("PySide6") is not None:
                os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
                from PySide6.QtWidgets import QApplication
                from carbondock.gui.steps.step3_receptor import ReceptorStepWidget

                _app = QApplication.instance() or QApplication([])
                cfg = CarbonDockConfig()
                s3 = ReceptorStepWidget(cfg)
                try:
                    proj = Project(name="HealthGui", location=root)
                    s3.set_project(proj)
                    s3.load_receptor_path(near_pdb, is_offtarget=False)
                    self.assertIn("Recommended", s3.repair_btn.text())
                    self.assertIn("Repair Recommended", s3.health_text_lbl.text())

                    s3.load_receptor_path(distal_pdb, is_offtarget=False)
                    self.assertEqual(s3.repair_btn.text(), "Repair Missing Atoms (PDBFixer)...")
                    self.assertIn("Safe to Ignore", s3.health_text_lbl.text())
                finally:
                    s3.close()


if __name__ == "__main__":
    unittest.main()
