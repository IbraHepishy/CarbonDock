"""Tests for ligand ingestion, standardization, protonation backends, filters, and descriptors."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from carbondock.chemistry.filters import (
    FilterCriteria,
    _normalize_mol2_text,
    compute_descriptors,
    evaluate_filter,
    perceive_smiles,
)
from carbondock.chemistry.ligand_prep import ingest_ligands, prepare_ligand_batch, validate_ligand_file
from carbondock.chemistry.structure import (
    StructureInfo,
    sanitize_ligand_pdbqt,
    sanitize_receptor_pdbqt,
)
from carbondock.core.models import LigandDescriptors, LigandStatus, Project
from carbondock.core.paths import ToolRegistry
from unittest.mock import patch
from carbondock.chemistry import filters
from carbondock.core.models import LigandItem, Receptor

REPO_ROOT = Path(__file__).resolve().parents[1]

_MINI_SDF = """\
{title}
  Mrv2014 01012000002D

  2  1  0  0  0  0            999 V2000
    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
    1.5000    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0
  1  2  1  0  0  0  0
M  END
$$$$
"""

_MINI_MOL2 = """\
@<TRIPOS>MOLECULE
{title}
 2 1 0 0 0
SMALL
NO_CHARGES

@<TRIPOS>ATOM
      1 C1          0.0000    0.0000    0.0000 C.3       1 LIG       0.0000
      2 O1          1.4300    0.0000    0.0000 O.3       1 LIG       0.0000
@<TRIPOS>BOND
     1     1     2    1
"""

class TestLigandPrep(unittest.TestCase):
    def test_evaluate_filter(self) -> None:
        crit = FilterCriteria(max_mw=500.0, max_heavy_atoms=50)
        ok, reasons = evaluate_filter(
            LigandDescriptors(heavy_atoms=20, mw=320.0, logp=2.5, hbd=2, hba=4, lipinski_violations=0),
            crit,
        )
        self.assertTrue(ok)
        self.assertEqual(reasons, [])

        ok_bad, reasons_bad = evaluate_filter(
            LigandDescriptors(heavy_atoms=65, mw=610.0, lipinski_violations=2),
            crit,
        )
        self.assertFalse(ok_bad)
        self.assertEqual(len(reasons_bad), 3)

    def test_ingest_splits_multi_sdf_mol2_smi_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            sdf = tdir / "series.sdf"
            sdf.write_text(
                _MINI_SDF.format(title="mol_alpha") + _MINI_SDF.format(title="mol_beta"),
                encoding="utf-8",
            )
            mol2 = tdir / "series.mol2"
            mol2.write_text(
                _MINI_MOL2.format(title="m2_one") + _MINI_MOL2.format(title="m2_two"),
                encoding="utf-8",
            )
            smi = tdir / "series.smi"
            smi.write_text("# comment\nCCO ethanol\nc1ccccc1 benzene\n", encoding="utf-8")
            csv_file = tdir / "series.csv"
            csv_file.write_text("name,smiles\naspirin,CC(=O)Oc1ccccc1C(=O)O\ncaffeine,Cn1cnc2n(C)c(=O)n(C)c(=O)c12\n", encoding="utf-8")

            out_dir = tdir / "ligands"
            items = ingest_ligands([sdf, mol2, smi, csv_file], out_dir)
            self.assertEqual(len(items), 8)
            names = [i.name for i in items]
            self.assertEqual(names, ["mol_alpha", "mol_beta", "m2_one", "m2_two", "ethanol", "benzene", "aspirin", "caffeine"])
            self.assertEqual(items[4].smiles, "CCO")
            self.assertEqual(items[6].smiles, "CC(=O)Oc1ccccc1C(=O)O")
            for item in items:
                self.assertTrue(item.source_path.is_file())

    def test_prepare_ligand_batch_with_obabel_and_tutorial_fixtures(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            smi = tdir / "hits.smi"
            smi.write_text("CC(=O)Oc1ccccc1C(=O)O aspirin\nCCO ethanol\n", encoding="utf-8")

            sdf = tdir / "mini.sdf"
            sdf.write_text(_MINI_SDF.format(title="methanol_2d"), encoding="utf-8")

            tut_mol2 = REPO_ROOT / "tests/fixtures/lig1.mol2"
            tut_pdb = REPO_ROOT / "docs/tutorials/datasets/L-778_123.pdb"
            tut_pdbqt = REPO_ROOT / "tests/fixtures/lig.pdbqt"

            proj = Project(name="BatchPrep", location=tdir)
            items = ingest_ligands([smi, sdf, tut_mol2, tut_pdb, tut_pdbqt], proj.ligands_dir)
            self.assertEqual(len(items), 6)
            for item in items:
                proj.add_ligand(item)

            prepare_ligand_batch(items, proj, ph=7.4, protonate=True, max_workers=2)
            for item in items:
                self.assertEqual(item.status, LigandStatus.READY, f"{item.name} failed: {item.error}")
                self.assertIsNotNone(item.prepared_pdb)
                self.assertTrue(item.prepared_pdb.is_file())
                self.assertIsNotNone(item.prepared_pdbqt)
                self.assertTrue(item.prepared_pdbqt.is_file())
                self.assertGreater(item.descriptors.heavy_atoms, 0)
                self.assertGreater(item.descriptors.radius_of_gyration, 0.0)
                pdbqt_txt = item.prepared_pdbqt.read_text(encoding="utf-8")
                self.assertIn("ROOT", pdbqt_txt)
                self.assertNotIn("COMPND", pdbqt_txt)
                self.assertNotIn("AUTHOR", pdbqt_txt)
                if item.name == "methanol_2d":
                    z_vals = [abs(a.z) for a in StructureInfo(item.prepared_pdb).atoms]
                    self.assertTrue(any(z > 1e-4 for z in z_vals), "2D SDF should have non-zero 3D Z coords")

    def test_normalize_mol2_text_two_letter_elements(self) -> None:
        sample = """\
@<TRIPOS>MOLECULE
chloro_test
 6 0 0 0 0
SMALL
@<TRIPOS>ATOM
      1 C1          0.0000    0.0000    0.0000 C.ar      1 LIG     0.0000
      2 N1          1.2000    0.0000    0.0000 N.am      1 LIG     0.0000
      3 CL1         2.4000    0.0000    0.0000 CL        1 LIG     0.0000
      4 BR1         3.6000    0.0000    0.0000 BR        1 LIG     0.0000
      5 SI1         4.8000    0.0000    0.0000 SI.3      1 LIG     0.0000
      6 NA1         6.0000    0.0000    0.0000 NA        1 LIG     0.0000
@<TRIPOS>BOND
"""
        normalized = _normalize_mol2_text(sample)
        self.assertIn(" C.ar ", normalized)
        self.assertIn(" N.am ", normalized)
        self.assertIn(" Cl ", normalized)
        self.assertIn(" Br ", normalized)
        self.assertIn(" Si.3 ", normalized)
        self.assertIn(" Na ", normalized)
        self.assertNotIn(" CL ", normalized)
        self.assertNotIn(" BR ", normalized)
        self.assertNotIn(" SI.3 ", normalized)
        self.assertNotIn(" NA ", normalized)

    def test_sanitize_ligand_and_receptor_pdbqt_strips_vina_incompatible_tags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            lig_qt = tdir / "lig.pdbqt"
            lig_qt.write_text(
                "COMPND    BAX\n"
                "AUTHOR    GENERATED BY OPEN BABEL 3.1.1\n"
                "REMARK  VINA TEST\n"
                "ROOT\n"
                "ATOM      1  C1  LIG L   1       0.000   0.000   0.000  0.00  0.00     0.000 C\n"
                "ENDROOT\n"
                "BRANCH   1   2\n"
                "HETATM    2  O1  LIG L   1       1.200   0.000   0.000  0.00  0.00     0.000 OA\n"
                "ENDBRANCH   1   2\n"
                "TORSDOF 1\n"
                "CONECT    1    2\n"
                "MASTER        0\n"
                "END\n",
                encoding="utf-8",
            )
            sanitize_ligand_pdbqt(lig_qt)
            cleaned_lig = lig_qt.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                [line.split()[0] for line in cleaned_lig],
                ["REMARK", "ROOT", "ATOM", "ENDROOT", "BRANCH", "HETATM", "ENDBRANCH", "TORSDOF"],
            )

            rec_qt = tdir / "rec.pdbqt"
            rec_qt.write_text(
                "COMPND    4ASD\n"
                "AUTHOR    OPEN BABEL\n"
                "REMARK  RECEPTOR\n"
                "ROOT\n"
                "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00     0.000 C\n"
                "TER\n"
                "HETATM    2 ZN    ZN Z   1       2.000   0.000   0.000  1.00  0.00     2.000 Zn\n"
                "END\n",
                encoding="utf-8",
            )
            sanitize_receptor_pdbqt(rec_qt)
            cleaned_rec = rec_qt.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                [line.split()[0] for line in cleaned_rec],
                ["REMARK", "ATOM", "TER", "HETATM"],
            )

    def test_pdb_and_2d_sdf_descriptor_accuracy(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        tut_pdb = REPO_ROOT / "docs/tutorials/datasets/L-778_123.pdb"
        smi = perceive_smiles(tut_pdb)
        self.assertIsNotNone(smi)
        assert smi is not None
        self.assertTrue("C#N" in smi or "N#C" in smi, f"Expected nitrile in SMILES: {smi}")
        self.assertIn("Cl", smi)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            sdf_2d = tdir / "flat_2d.sdf"
            sdf_2d.write_text(_MINI_SDF.format(title="methanol_2d"), encoding="utf-8")

            # 2D SDF without 3D structure_path must not populate bogus 2D radius_of_gyration
            desc_2d_only = compute_descriptors(ligand_path=sdf_2d)
            self.assertEqual(desc_2d_only.radius_of_gyration, 0.0)

            # With RDKit available, PDB descriptors must match neutral SMILES ground truth
            try:
                from rdkit import Chem  # noqa: F401
            except ImportError:
                return

            desc_pdb = compute_descriptors(ligand_path=tut_pdb)
            desc_smi = compute_descriptors(smiles=smi)
            self.assertIsNotNone(desc_pdb.mw)
            self.assertIsNotNone(desc_smi.mw)
            assert desc_pdb.mw is not None and desc_smi.mw is not None
            # Neutral L-778,123 (C22H20ClN5O) MW ~ 405.9 Da (single-bond bug inflated it > 425 Da)
            self.assertLess(desc_pdb.mw, 410.0)
            self.assertAlmostEqual(desc_pdb.mw, desc_smi.mw, delta=0.05)
            assert desc_pdb.logp is not None and desc_smi.logp is not None
            self.assertAlmostEqual(desc_pdb.logp, desc_smi.logp, delta=0.05)
            self.assertEqual(desc_pdb.hbd, desc_smi.hbd)
            self.assertEqual(desc_pdb.hba, desc_smi.hba)
            assert desc_pdb.tpsa is not None and desc_smi.tpsa is not None
            self.assertAlmostEqual(desc_pdb.tpsa, desc_smi.tpsa, delta=0.05)
            self.assertEqual(desc_pdb.rot_bonds, desc_smi.rot_bonds)
            self.assertGreater(desc_pdb.radius_of_gyration, 0.0)

    def test_standardize_salt_stripping_tautomer_and_ph_protonation(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            smi_file = tdir / "std_test.smi"
            smi_file.write_text(
                "CCN(CC)CC.Cl triethylamine_hcl\n"
                "c1ccccc1C(=O)O benzoic_acid\n"
                "Oc1ccccn1 hydroxypyridine\n"
                "O=c1cccc[nH]1 pyridone\n",
                encoding="utf-8",
            )
            proj = Project(name="StdPrep", location=tdir)
            items = ingest_ligands([smi_file], proj.ligands_dir)
            for item in items:
                proj.add_ligand(item)

            prepare_ligand_batch(
                items,
                proj,
                ph=7.4,
                protonate=True,
                strip_salts=True,
                standardize_tautomers=True,
                max_workers=1,
            )
            by_name = {i.name: i for i in items}
            for item in items:
                self.assertEqual(item.status, LigandStatus.READY, f"{item.name} failed: {item.error}")

            # 1) Salt stripping: triethylamine HCl must drop Cl counterion -> 7 heavy atoms
            tea = by_name["triethylamine_hcl"]
            assert tea.prepared_pdb is not None and tea.prepared_pdbqt is not None
            self.assertEqual(tea.descriptors.heavy_atoms, 7)
            self.assertFalse(
                any(a.element.upper() == "CL" for a in StructureInfo(tea.prepared_pdb).atoms),
                "Cl counterion must be stripped",
            )
            self.assertNotIn("Cl", tea.prepared_pdbqt.read_text(encoding="utf-8"))

            # 2) pH 7.4 protonation propagated to PDBQT (benzoate deprotonated -> no AD4 HD polar H)
            benz = by_name["benzoic_acid"]
            assert benz.prepared_pdbqt is not None
            qt_types = [
                line.split()[-1]
                for line in benz.prepared_pdbqt.read_text(encoding="utf-8").splitlines()
                if line.startswith(("ATOM", "HETATM"))
            ]
            self.assertNotIn("HD", qt_types)

            # 3) Tautomer canonicalization when RDKit is installed:
            # 2-hydroxypyridine and 2-pyridone must converge to the exact same canonical SMILES
            try:
                from rdkit import Chem  # noqa: F401
            except ImportError:
                return
            self.assertEqual(
                by_name["hydroxypyridine"].smiles,
                by_name["pyridone"].smiles,
            )

    def test_validate_ligand_rejects_proteins_and_accepts_ligands(self) -> None:
        import shutil

        ds_dir = REPO_ROOT / "docs" / "tutorials" / "datasets"
        fix_dir = REPO_ROOT / "tests" / "fixtures"
        if not ds_dir.is_dir():
            self.skipTest("Tutorial datasets not present")

        # Real protein PDBs must be rejected
        for rel in ("4uwh.pdb", "3apf.pdb", "hFTase.pdb"):
            ok, reason = validate_ligand_file(ds_dir / rel)
            self.assertFalse(ok, f"Expected protein rejection for {rel}")
            self.assertIsNotNone(reason)

        # Real small-molecule ligands must be accepted
        for lig_file in (ds_dir / "sar405.pdb", ds_dir / "L-778_123.pdb", fix_dir / "lig1.mol2"):
            ok, reason = validate_ligand_file(lig_file)
            self.assertTrue(ok, f"Unexpected rejection for ligand {lig_file}: {reason}")

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            mixed_dir = tdir / "mixed_in"
            mixed_dir.mkdir()
            shutil.copy2(ds_dir / "4uwh.pdb", mixed_dir / "4uwh.pdb")
            shutil.copy2(ds_dir / "sar405.pdb", mixed_dir / "sar405.pdb")

            # Rigid receptor PDBQT (protein residues without ROOT/TORSDOF)
            rec_pdbqt = tdir / "rec.pdbqt"
            rec_pdbqt.write_text(
                "\n".join(
                    f"ATOM  {i:5d}  CA  ALA A{i:4d}       1.000   2.000   3.000  1.00  0.00     0.000 C "
                    for i in range(1, 8)
                )
                + "\n",
                encoding="utf-8",
            )
            ok, reason = validate_ligand_file(rec_pdbqt)
            self.assertFalse(ok)
            self.assertIn("receptor PDBQT", reason or "")

            # Valid ligand PDBQT with ROOT/TORSDOF
            lig_pdbqt = tdir / "lig.pdbqt"
            lig_pdbqt.write_text(
                "ROOT\n"
                "HETATM    1  C1  LIG A   1       1.000   2.000   3.000  1.00  0.00     0.000 C \n"
                "ENDROOT\n"
                "TORSDOF 0\n",
                encoding="utf-8",
            )
            self.assertTrue(validate_ligand_file(lig_pdbqt)[0])

            # PROTEIN-type MOL2 must be rejected
            prot_mol2 = tdir / "prot.mol2"
            prot_mol2.write_text(
                "@<TRIPOS>MOLECULE\n"
                "MY_PROT\n"
                "1 0 0 0 0\n"
                "PROTEIN\n"
                "NO_CHARGES\n"
                "@<TRIPOS>ATOM\n"
                "1 CA 0.0 0.0 0.0 C.3 1 ALA1 0.0\n",
                encoding="utf-8",
            )
            ok, reason = validate_ligand_file(prot_mol2)
            self.assertFalse(ok)
            self.assertIn("PROTEIN", reason or "")

            # ingest_ligands raises ValueError when ONLY protein files are supplied without rejected list
            with self.assertRaises(ValueError):
                ingest_ligands([mixed_dir / "4uwh.pdb"], tdir / "only_prot")

            # ingest_ligands skips proteins and keeps ligands when given a mixed folder + rejected=[]
            rejected: list[tuple[Path, str]] = []
            items = ingest_ligands([mixed_dir], tdir / "mixed_out", rejected=rejected)
            self.assertEqual([i.name for i in items], ["sar405"])
            rejected_names = {p.name for p, _ in rejected}
            self.assertIn("4uwh.pdb", rejected_names)

    def test_paste_smiles_dedup_stereo_and_medchem_descriptors(self) -> None:
        try:
            from rdkit import Chem  # noqa: F401
        except ImportError:
            self.skipTest("RDKit not available")

        from carbondock.chemistry.ligand_prep import ingest_pasted_smiles, parse_pasted_smiles

        text = (
            "# comment\n"
            "CC(=O)Oc1ccccc1C(=O)O aspirin\n"
            "O=C(O)c1ccccc1OC(C)=O,aspirin_dup\n"
            "NOT_A_SMILES bad_line\n"
            "CC(O)C(=O)O\tlactic_acid\n"
            "CC(O)C(N)C(=O)O threonine\n"
        )
        parsed = parse_pasted_smiles(text, deduplicate=True)
        self.assertEqual(len(parsed), 5)
        self.assertTrue(parsed[0].valid and parsed[0].duplicate_of is None)
        self.assertTrue(parsed[1].valid and parsed[1].duplicate_of == "aspirin")
        self.assertFalse(parsed[2].valid)
        self.assertEqual(parsed[3].unspecified_chiral_centers, 1)
        self.assertEqual(parsed[4].unspecified_chiral_centers, 2)

        with tempfile.TemporaryDirectory() as tmp:
            # Default: stereo enumeration OFF
            items_off, _ = ingest_pasted_smiles(text, Path(tmp) / "off", deduplicate=True, enumerate_stereoisomers=False)
            self.assertEqual(len(items_off), 3)
            by_name = {i.name: i for i in items_off}
            self.assertIsNotNone(by_name["aspirin"].descriptors.qed)
            self.assertIsNotNone(by_name["aspirin"].descriptors.fsp3)
            self.assertEqual(by_name["lactic_acid"].descriptors.unspecified_chiral_centers, 1)

            # Tanimoto vs reference
            d_ref = compute_descriptors(smiles="CC(=O)Oc1ccccc1C(=O)O", reference_smiles="CC(=O)Oc1ccccc1C(=O)O")
            self.assertAlmostEqual(d_ref.tanimoto_ref, 1.0, places=3)

            # PAINS alert (rhodanine-like) & Brenk alert (nitro)
            d_nitro = compute_descriptors(smiles="O=[N+]([O-])c1ccccc1")
            self.assertTrue(bool(d_nitro.brenk_alerts))
            d_pains = compute_descriptors(smiles="O=C1NC(=S)S/C1=C/c1ccccc1")
            self.assertTrue(bool(d_pains.pains_alerts))

            # Filter rejects Brenk & low QED
            ok_b, reasons_b = evaluate_filter(d_nitro, FilterCriteria(exclude_brenk=True))
            self.assertFalse(ok_b)
            self.assertIn("Brenk alert", reasons_b)

            # Opt-in stereoisomer enumeration (max 4 per molecule)
            items_on, _ = ingest_pasted_smiles(
                "CC(O)C(N)C(=O)O threonine\n",
                Path(tmp) / "on",
                enumerate_stereoisomers=True,
                max_stereoisomers=4,
            )
            self.assertEqual(len(items_on), 4)

    def test_ligand_prep_records_meeko_and_fallback_backend(self) -> None:
        from carbondock.chemistry.ligand_prep import prepare_ligand
        from carbondock.core.models import LigandStatus, Project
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

    def test_dimorphite_protonation_and_receptor_logs(self) -> None:
        from carbondock.chemistry.ligand_prep import prepare_ligand
        from carbondock.chemistry.receptor_prep import prepare_receptor
        from carbondock.core.models import LigandStatus, Project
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

    def test_filters_logs_debug_on_fallback_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_pdb = Path(tmp) / "bad.pdb"
            bad_pdb.write_text("ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C\n", encoding="utf-8")
            with patch("carbondock.chemistry.filters.StructureInfo", side_effect=RuntimeError("boom")):
                with self.assertLogs("carbondock.chemistry.filters", level="DEBUG") as cm:
                    filters.compute_descriptors(ligand_path=bad_pdb, structure_path=bad_pdb)
            self.assertTrue(any("StructureInfo descriptor fallback failed" in msg for msg in cm.output))

    def test_dimorphite_physiological_protomer_selection(self) -> None:
        from rdkit import Chem
        from carbondock.chemistry.ligand_prep import _protonate_smiles_dimorphite

        # Ibuprofen carboxylic acid stays deprotonated (-1)
        ibu, err = _protonate_smiles_dimorphite("CC(C)Cc1ccc(C(C)C(=O)O)cc1", 7.4)
        if err and "not installed" in err:
            self.skipTest(err)
        self.assertIsNotNone(ibu)
        self.assertEqual(Chem.GetFormalCharge(Chem.MolFromSmiles(ibu)), -1)

        # Isolated tertiary amine stays protonated (+1)
        amine, _ = _protonate_smiles_dimorphite("CCN(CC)CC", 7.4)
        self.assertIsNotNone(amine)
        self.assertEqual(Chem.GetFormalCharge(Chem.MolFromSmiles(amine)), 1)

        # 1SJ0 (ER-alpha): neutral phenols + protonated piperidine (+1), never unactivated phenoxide
        e4d, _ = _protonate_smiles_dimorphite("Oc1ccc([C@H]2Sc3cc(O)ccc3O[C@H]2c2ccc(OCCN3CCCCC3)cc2)cc1", 7.4)
        self.assertIsNotNone(e4d)
        self.assertNotIn("[O-]", e4d or "")
        self.assertEqual(Chem.GetFormalCharge(Chem.MolFromSmiles(e4d)), 1)

        # 1HSG (Indinavir): piperazine never doubly protonated (+2)
        mk1, _ = _protonate_smiles_dimorphite(
            "CC(C)(C)NC(=O)[C@@H]1CN(Cc2cccnc2)CCN1C[C@@H](O)C[C@@H](Cc1ccccc1)C(=O)N[C@H]1c2ccccc2C[C@H]1O",
            7.4,
        )
        self.assertIsNotNone(mk1)
        self.assertLessEqual(Chem.GetFormalCharge(Chem.MolFromSmiles(mk1)), 1)

        # 4-Nitrophenol (activated phenol) is allowed to deprotonate (charge -1 or 0)
        np_smi, _ = _protonate_smiles_dimorphite("O=[N+]([O-])c1ccc(O)cc1", 7.4)
        self.assertIsNotNone(np_smi)
        self.assertIn(Chem.GetFormalCharge(Chem.MolFromSmiles(np_smi)), {-1, 0})

if __name__ == "__main__":
    unittest.main()
