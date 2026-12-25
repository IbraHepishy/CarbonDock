"""Phase 0 (v1.1.0) scientific integrity & license gate regression tests."""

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

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPhase0Integrity(unittest.TestCase):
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

        lic_text = (REPO_ROOT / "Doc" / "LICENCES" / "README.txt").read_text(encoding="utf-8")
        for token in ("GPLv3", "Gemmi", "PoseBusters", "spyrmsd", "P2Rank", "admet-ai", "DrugBank"):
            self.assertIn(token, lic_text)


if __name__ == "__main__":
    unittest.main()
