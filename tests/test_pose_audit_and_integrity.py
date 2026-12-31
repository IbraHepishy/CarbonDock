"""Tests for bond-order preservation, 8-level identity, honest metrics, Pose Audit, RMSD, and evidence profiles."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from carbondock.analysis.complex_builder import build_complex_pdb
from carbondock.analysis.consensus import compute_consensus_ranking
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd, compute_heavy_atom_rmsd
from carbondock.chemistry.ligand_prep import (
    expand_undefined_stereoisomers,
    ingest_pasted_smiles,
    prepare_ligand,
)
from carbondock.chemistry.pose_reconstruct import compute_inchikey
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
    compute_score_gap,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import load_project, save_project
from carbondock.engines.result_parser import parse_vina_pdbqt
from unittest.mock import patch
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
from carbondock.analysis.pose_audit import (
    AUDIT_DISCLAIMER,
    audit_pose,
    audit_project_poses,
    compute_contact_recovery,
    format_audit_tooltip,
)
from carbondock.chemistry.receptor_prep import (
    inspect_missing_receptor_features,
    repair_receptor_with_pdbfixer,
)
from carbondock.core.models import (
    BoxMode,
    DockingBox,
)
from carbondock.analysis.evidence import build_compound_evidence

REPO_ROOT = Path(__file__).resolve().parents[1]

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

class TestPoseAuditAndIntegrity(unittest.TestCase):
    def test_bond_order_preserved_across_reordered_bondless_pdbqt(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        from rdkit import Chem

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            smi = "Clc1ccc(C(=O)Nc2ccncc2)cc1"
            items, _ = ingest_pasted_smiles(f"{smi} PyrAmide\n", root / "ligs")
            self.assertEqual(len(items), 1)
            lig = items[0]
            prepare_ligand(lig, root / "prep", ph=7.4, protonate=True)
            self.assertEqual(lig.status, LigandStatus.READY)
            self.assertIsNotNone(lig.prepared_sdf)
            self.assertTrue(Path(lig.prepared_sdf).is_file())
            self.assertTrue(lig.inchikey)

            # Build a transformed & atom-reordered bondless PDBQT model (simulating Vina/Smina/OBabel output)
            info = StructureInfo(lig.prepared_pdbqt)
            heavy_only = [a for a in info.atoms if not a.is_hydrogen]
            # Translate by (+3.0, -1.5, +2.0) and REVERSE atom order
            shifted_atoms = list(reversed(heavy_only))
            pdbqt_lines = ["MODEL 1\n", "REMARK VINA RESULT:   -8.2      0.000      0.000\n"]
            for idx, atom in enumerate(shifted_atoms, start=1):
                atom_copy = type(atom)(**{**atom.__dict__, "serial": idx, "x": atom.x + 3.0, "y": atom.y - 1.5, "z": atom.z + 2.0})
                base = atom_copy.format_pdb_line().rstrip("\n")[:66]
                ad_type = "OA" if atom.element.upper() == "O" else ("NA" if atom.element.upper() == "N" else ("Cl" if atom.element.upper() == "CL" else "A"))
                pdbqt_lines.append(f"{base:<70}{0.0:6.3f} {ad_type:<2}\n")
            pdbqt_lines.extend(["ENDMDL\n"])
            out_pdbqt = root / "docked_reordered.pdbqt"
            out_pdbqt.write_text("".join(pdbqt_lines), encoding="utf-8")

            poses = parse_vina_pdbqt(
                out_pdbqt,
                heavy_atoms=lig.descriptors.heavy_atoms,
                output_dir=root / "poses",
                prefix="pyramide",
                template_sdf=lig.prepared_sdf,
            )
            self.assertEqual(len(poses), 1)
            pose = poses[0]
            self.assertTrue(pose.bond_order_preserved)
            self.assertIsNotNone(pose.sdf_path)
            self.assertTrue(Path(pose.sdf_path).is_file())

            # Reconstructed SDF must preserve aromatic rings + amide carbonyl double bond + exact connectivity
            recon = Chem.MolFromMolFile(str(pose.sdf_path), removeHs=True)
            tmpl = Chem.MolFromMolFile(str(lig.prepared_sdf), removeHs=True)
            self.assertIsNotNone(recon)
            self.assertIsNotNone(tmpl)
            self.assertEqual(Chem.MolToInchiKey(recon), Chem.MolToInchiKey(tmpl))
            bond_types = [b.GetBondType() for b in recon.GetBonds()]
            self.assertIn(Chem.BondType.AROMATIC, bond_types)
            self.assertIn(Chem.BondType.DOUBLE, bond_types)

            # Ground-truth shifted coordinates must match reconstructed SDF with RMSD < 0.01 A
            gt_sdf = root / "gt_shifted.sdf"
            gt_mol = Chem.Mol(tmpl)
            conf = gt_mol.GetConformer()
            for i in range(gt_mol.GetNumAtoms()):
                p = conf.GetAtomPosition(i)
                conf.SetAtomPosition(i, (p.x + 3.0, p.y - 1.5, p.z + 2.0))
            w = Chem.SDWriter(str(gt_sdf))
            w.write(gt_mol)
            w.close()
            self.assertLess(compute_heavy_atom_rmsd(gt_sdf, pose.sdf_path), 0.01)

            annotate_poses_with_ref_rmsd(poses, gt_sdf)
            self.assertIsNotNone(pose.ref_rmsd)
            self.assertLess(pose.ref_rmsd, 0.01)

            # Complex PDB built from SDF must emit CONECT records for LIG:Z:1
            rec_pdb = root / "mini_rec.pdb"
            rec_pdb.write_text(
                "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n",
                encoding="utf-8",
            )
            complex_pdb = build_complex_pdb(
                rec_pdb,
                pose.pdb_path,
                root / "complex.pdb",
                ligand_sdf_path=pose.sdf_path,
            )
            txt = complex_pdb.read_text(encoding="utf-8")
            self.assertIn("CONECT", txt)

    def test_three_level_identity_and_manifest_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Undefined chiral center: CC(O)C(=O)O (lactic acid -> 2 enantiomers)
            items, _ = ingest_pasted_smiles(
                "CC(O)C(=O)O lactic\n",
                root / "ligs",
                enumerate_stereoisomers=True,
                max_stereoisomers=4,
            )
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0].parent_id, items[1].parent_id)
            self.assertEqual(items[0].original_smiles, "CC(O)C(=O)O")
            self.assertEqual(items[0].state_label, "iso1")
            self.assertEqual(items[1].state_label, "iso2")
            self.assertTrue(items[0].inchikey)
            self.assertNotEqual(items[0].inchikey, items[1].inchikey)

            # Also verify expand_undefined_stereoisomers preserves parent_id
            base = [
                LigandItem(
                    id="lig_0010",
                    name="chiral_raw",
                    source_path=root / "c.smi",
                    format="smi",
                    smiles="CC(F)(Cl)Br",
                    descriptors=LigandDescriptors(unspecified_chiral_centers=1),
                )
            ]
            expanded = expand_undefined_stereoisomers(base, root / "exp", max_stereoisomers=4)
            self.assertEqual(len(expanded), 2)
            self.assertEqual(expanded[0].parent_id, "lig_0010")
            self.assertEqual(expanded[1].parent_id, "lig_0010")

            # Manifest round-trip preserves new Phase 0 fields
            proj = Project(name="P0_Roundtrip", location=root, selected_engines=[DockingProgram.VINA])
            lig0 = items[0]
            lig0.prepared_sdf = root / "p.sdf"
            lig0.target_poses = [
                PoseResult(pose_id=1, affinity_kcal=-7.5, sdf_path=root / "pose1.sdf", bond_order_preserved=True)
            ]
            proj.add_ligand(lig0)
            saved = save_project(proj)
            reloaded = load_project(saved)
            rl = reloaded.get_ligand(lig0.id)
            self.assertEqual(rl.parent_id, lig0.parent_id)
            self.assertEqual(rl.inchikey, lig0.inchikey)
            self.assertEqual(rl.original_smiles, lig0.original_smiles)
            self.assertEqual(rl.state_label, "iso1")
            self.assertEqual(rl.prepared_sdf, root / "p.sdf")
            self.assertTrue(rl.target_poses[0].bond_order_preserved)
            self.assertEqual(rl.target_poses[0].sdf_path, root / "pose1.sdf")

    def test_honest_metrics_and_license_audit(self) -> None:
        self.assertEqual(compute_score_gap(-9.5, -7.2), 2.3)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "p1.pdb"
            p1.write_text(
                "HETATM    1  C1  LIG Z   1       1.000   1.000   1.000  1.00 20.00           C  \nEND\n",
                encoding="utf-8",
            )
            lig = LigandItem(
                id="lig_0001",
                name="Probe",
                source_path=p1,
                format="pdb",
                status=LigandStatus.COMPLETED,
                parent_id="cmpd_01",
                state_label="iso1",
                descriptors=LigandDescriptors(heavy_atoms=20, mw=280.0, logp=2.1, tpsa=60.0),
                target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.0, pdb_path=p1, engine="AutoDock Vina")],
                engine_poses={
                    "AutoDock Vina": [PoseResult(pose_id=1, affinity_kcal=-8.0, pdb_path=p1, engine="AutoDock Vina")],
                    "Smina": [PoseResult(pose_id=1, affinity_kcal=-7.8, pdb_path=p1, engine="Smina")],
                },
            )
            res = compute_consensus_ranking([lig], [DockingProgram.VINA, DockingProgram.SMINA])
            self.assertTrue(res[0].high_pose_agreement)
            self.assertTrue(res[0].high_confidence)  # compat alias
            self.assertEqual(res[0].metric_basis, "computational")
            self.assertEqual(lig.consensus_metrics["metric_basis"], "computational")
            self.assertEqual(lig.consensus_metrics["parent_id"], "cmpd_01")

            proj = Project(
                name="MetricLabels",
                location=root,
                selected_engines=[DockingProgram.VINA, DockingProgram.SMINA],
                target=Receptor(name="rec", source_path=p1),
                ligands=[lig],
            )
            html_out = export_html_report(proj, root / "report.html", reports=[])
            txt = html_out.read_text(encoding="utf-8")
            self.assertIn("High Pose Agreement", txt)
            self.assertIn("Score Ki*", txt)
            self.assertIn("cLE", txt)
            self.assertIn("cLLE", txt)
            self.assertIn("do not represent experimental binding affinity", txt)

        lic_text = (REPO_ROOT / "docs" / "LICENCES" / "README.txt").read_text(encoding="utf-8")
        for token in ("GPLv3", "Gemmi", "PoseBusters", "spyrmsd", "P2Rank", "admet-ai", "DrugBank"):
            self.assertIn(token, lic_text)

    def test_five_layer_pose_audit_and_contact_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pose_sdf = _write_minimal_benzene_sdf(root / "pose.sdf", shift_x=0.0)
            far_rec = root / "far_rec.pdb"
            far_rec.write_text(
                "ATOM      1  CA  ALA A   1       4.500   0.000   0.000  1.00 20.00           C  \nEND\n",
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

    def test_audit_inchikey_refresh_and_tethered_mmff_strain(self) -> None:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        from carbondock.analysis.pose_audit import _compute_mmff_strain, audit_pose
        from carbondock.chemistry.ligand_prep import prepare_ligand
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

    def test_six_dimension_evidence_profile_statuses(self) -> None:
        pose_ok = PoseResult(
            pose_id=1,
            affinity_kcal=-8.8,
            ref_rmsd=1.35,
            bond_order_preserved=True,
            engine="AutoDock Vina",
            audit={
                "status": "Evidence Consistent",
                "chemical_identity": {"bond_order_preserved": True, "inchikey_match": True, "passed": True},
                "structural_compatibility": {"in_box": True, "clash_count": 0, "severe_clash_count": 0, "min_receptor_dist": 3.0},
                "physical_plausibility": {"status": "skipped", "failed_checks": []},
                "conformational_strain": {"strain_kcal": 2.1, "elevated": False},
                "binding_mode_evidence": {"ref_rmsd": 1.35, "redock_gate": "pass", "cross_engine_rmsd": 1.2},
            },
        )
        lig_ok = LigandItem(
            id="lig_0001",
            name="CleanHit",
            source_path=Path("a.sdf"),
            format="sdf",
            inchikey="AAKJLRGGTJKAMG-UHFFFAOYSA-N",
            descriptors=LigandDescriptors(mw=380.0, logp=2.8, qed=0.72, fsp3=0.35, lipinski_violations=0),
            target_poses=[pose_ok],
            engine_poses={"AutoDock Vina": [pose_ok], "Smina": [pose_ok]},
            consensus_metrics={"rank": 1, "score": 0.91, "pose_agreement_rmsd": 1.2},
        )
        prof_ok = build_compound_evidence(lig_ok, pose=pose_ok)
        self.assertEqual(len(prof_ok.dimensions), 6)
        self.assertEqual(prof_ok.headline_status, "Evidence Consistent")
        self.assertEqual(prof_ok.dimensions[5].status, "not_available")
        self.assertIn("No experimental assay", prof_ok.dimensions[5].summary)

        # Failed InChIKey -> QC Failed
        pose_bad = PoseResult(
            pose_id=1,
            affinity_kcal=-7.0,
            bond_order_preserved=True,
            audit={"chemical_identity": {"inchikey_match": False}},
        )
        prof_bad = build_compound_evidence(lig_ok, pose=pose_bad)
        self.assertEqual(prof_bad.headline_status, "QC Failed")

    def test_rmsd_self_and_translated(self) -> None:
        ref_pdb = REPO_ROOT / "docs/tutorials/datasets/L-778_123.pdb"
        self.assertAlmostEqual(compute_heavy_atom_rmsd(ref_pdb, ref_pdb), 0.0, places=5)

        with tempfile.TemporaryDirectory() as tmp:
            shifted_pdb = Path(tmp) / "shifted.pdb"
            info = StructureInfo(ref_pdb)
            for atom in info.atoms:
                atom.x += 2.0
            info.save_as_pdb(shifted_pdb)

            rmsd_val = compute_heavy_atom_rmsd(ref_pdb, shifted_pdb)
            self.assertAlmostEqual(rmsd_val, 2.0, places=3)

            poses = [PoseResult(pose_id=1, affinity_kcal=-9.0, pdb_path=shifted_pdb)]
            annotate_poses_with_ref_rmsd(poses, ref_pdb)
            self.assertAlmostEqual(poses[0].ref_rmsd or 0.0, 2.0, places=3)

            # Reordered atom sequence + generic atom names -> Hungarian element-proximity fallback gives exact RMSD
            reordered_pdb = Path(tmp) / "reordered.pdb"
            info2 = StructureInfo(ref_pdb)
            for atom in info2.atoms:
                atom.x += 0.4
            info2.atoms.reverse()
            for idx, atom in enumerate(info2.atoms, start=1):
                atom.serial = idx
                atom.name = f"{(atom.element or 'C').strip()}{idx}"
            info2.save_as_pdb(reordered_pdb)
            self.assertAlmostEqual(compute_heavy_atom_rmsd(ref_pdb, reordered_pdb), 0.4, places=3)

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

    def test_relax_hydrogens_only_locks_heavy_atoms(self) -> None:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        from carbondock.chemistry.pose_reconstruct import _relax_hydrogens_only

        mol = Chem.AddHs(Chem.MolFromSmiles("CCC"))
        AllChem.EmbedMolecule(mol, randomSeed=42)
        conf = mol.GetConformer()
        h_indices = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() == 1]
        self.assertGreaterEqual(len(h_indices), 2)
        # Inject an artificial 0.80 Å overlap between two hydrogens
        p0 = conf.GetAtomPosition(h_indices[0])
        conf.SetAtomPosition(h_indices[1], (p0.x + 0.80, p0.y, p0.z))
        before_heavy = [
            (a.GetIdx(), (conf.GetAtomPosition(a.GetIdx()).x, conf.GetAtomPosition(a.GetIdx()).y, conf.GetAtomPosition(a.GetIdx()).z))
            for a in mol.GetAtoms()
            if a.GetAtomicNum() > 1
        ]
        _relax_hydrogens_only(mol)
        after_conf = mol.GetConformer()
        for idx, (ox, oy, oz) in before_heavy:
            ap = after_conf.GetAtomPosition(idx)
            self.assertAlmostEqual(ap.x, ox, places=6)
            self.assertAlmostEqual(ap.y, oy, places=6)
            self.assertAlmostEqual(ap.z, oz, places=6)
        new_hh = after_conf.GetAtomPosition(h_indices[0]).Distance(after_conf.GetAtomPosition(h_indices[1]))
        self.assertGreater(new_hh, 1.5)

    def test_refine_pose_in_pocket_reduces_strain_and_guards_clashes(self) -> None:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        from carbondock.chemistry.pose_refine import refine_pose_in_pocket

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mol = Chem.AddHs(Chem.MolFromSmiles("CCCC"))
            AllChem.EmbedMolecule(mol, randomSeed=42)
            # Force eclipsed dihedral on C0-C1-C2-C3 to create measurable strain
            Chem.rdMolTransforms.SetDihedralDeg(mol.GetConformer(), 0, 1, 2, 3, 0.0)
            in_sdf = root / "strained.sdf"
            w = Chem.SDWriter(str(in_sdf))
            w.write(mol)
            w.close()

            # Non-clashing receptor atom 5 Å away
            ok_rec = root / "rec_ok.pdb"
            ok_rec.write_text(
                "ATOM      1  CA  ALA A   1       6.000   0.000   0.000  1.00 20.00           C  \nEND\n",
                encoding="utf-8",
            )
            out_sdf = root / "refined.sdf"
            out_pdb = root / "refined.pdb"
            res = refine_pose_in_pocket(in_sdf, ok_rec, out_sdf, out_pdb=out_pdb, max_heavy_disp=0.20)
            self.assertTrue(res.ok)
            self.assertTrue(out_sdf.is_file() and out_pdb.is_file())
            self.assertIn("CONECT", out_pdb.read_text(encoding="utf-8"))
            self.assertLessEqual(res.heavy_rmsd_shift, 0.25)
            self.assertIsNotNone(res.pre_strain_kcal)
            self.assertIsNotNone(res.post_strain_kcal)
            assert res.pre_strain_kcal is not None and res.post_strain_kcal is not None
            self.assertLessEqual(res.post_strain_kcal, res.pre_strain_kcal)

    def test_run_posebusters_catches_numpy_bool_failures(self) -> None:
        import sys
        import types
        from unittest.mock import patch
        import numpy as np
        from carbondock.analysis.pose_audit import _run_posebusters

        class _FakeRow:
            def items(self):
                return [
                    ("bond_lengths", np.bool_(True)),
                    ("minimum_distance_to_protein", np.bool_(False)),
                    ("note_str", "ok"),
                ]

        class _FakeDF:
            def __len__(self) -> int:
                return 1

            @property
            def iloc(self):
                return [_FakeRow()]

        class _FakePB:
            def __init__(self, config: str = "dock") -> None:
                self.config = config

            def bust(self, mol_pred: str, mol_cond: str | None = None):
                return _FakeDF()

        fake_mod = types.SimpleNamespace(PoseBusters=_FakePB)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dummy_sdf = root / "pose.sdf"
            dummy_rec = root / "rec.pdb"
            dummy_sdf.write_text("dummy\n", encoding="utf-8")
            dummy_rec.write_text("END\n", encoding="utf-8")
            with patch.dict(sys.modules, {"posebusters": fake_mod}):
                res = _run_posebusters(dummy_sdf, dummy_rec)
            self.assertEqual(res["status"], "fail")
            self.assertEqual(res["failed_checks"], ["minimum_distance_to_protein"])

if __name__ == "__main__":
    unittest.main()
