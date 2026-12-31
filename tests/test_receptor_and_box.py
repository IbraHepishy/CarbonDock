from pathlib import Path
import tempfile
import unittest

from carbondock.chemistry.binding_site import compute_series_box, optimal_box_dimension
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import BoxMode, DockingBox, LigandDescriptors, LigandItem, LigandStatus, Receptor
from carbondock.core.paths import ToolRegistry


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestReceptorAndBox(unittest.TestCase):
    def test_prepare_precomputed_pdbqt_receptor(self) -> None:
        src_pdbqt = REPO_ROOT / "tests/fixtures/zn_site.pdbqt"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="hFTase", source_path=src_pdbqt)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors")
            self.assertFalse(rec.needs_preparation)
            self.assertTrue(rec.prepared_pdbqt.is_file())
            self.assertTrue(rec.prepared_pdb.is_file())
            self.assertTrue(len(rec.zn_atoms) >= 1)

    def test_prepare_pdb_receptor_with_obabel_fallback(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        src_pdb = REPO_ROOT / "docs/tutorials/datasets/4uwh.pdb"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="4uwh", source_path=src_pdb)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors", ph=7.4)
            self.assertTrue(rec.prepared_pdb.is_file())
            self.assertTrue(rec.prepared_pdbqt.is_file())
            pdb_info = StructureInfo(rec.prepared_pdb)
            qt_info = StructureInfo(rec.prepared_pdbqt)
            qt_text = rec.prepared_pdbqt.read_text(encoding="utf-8")
            # Co-crystallized ligand (JXM) and waters must be stripped from prepared receptor
            self.assertNotIn("JXM", {a.res_name.upper() for a in pdb_info.atoms})
            self.assertNotIn("JXM", {a.res_name.upper() for a in qt_info.atoms})
            # Rigid receptor PDBQT must not contain ligand ROOT records
            self.assertNotIn("ROOT", qt_text)

    def test_prepare_zinc_receptor_retains_zn(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        src_pdb = REPO_ROOT / "docs/tutorials/datasets/hFTase.pdb"
        with tempfile.TemporaryDirectory() as tmp:
            rec = Receptor(name="hFTase", source_path=src_pdb)
            prepare_receptor(rec, output_dir=Path(tmp) / "receptors", ph=7.4)
            pdb_info = StructureInfo(rec.prepared_pdb)
            self.assertIn("ZN", {a.res_name.upper() for a in pdb_info.atoms})

    def test_series_box_strategies(self) -> None:
        src_pdb = REPO_ROOT / "docs/tutorials/datasets/4uwh.pdb"
        rec_info = StructureInfo(src_pdb)
        base = DockingBox(mode=BoxMode.CUSTOM, center=(10.0, 20.0, 30.0))

        lig1 = LigandItem(
            id="lig_0001", name="small", source_path=src_pdb, format="pdb",
            status=LigandStatus.READY, descriptors=LigandDescriptors(heavy_atoms=10, radius_of_gyration=2.1),
        )
        lig2 = LigandItem(
            id="lig_0002", name="large", source_path=src_pdb, format="pdb",
            status=LigandStatus.READY, descriptors=LigandDescriptors(heavy_atoms=30, radius_of_gyration=4.2),
        )
        lig3 = LigandItem(
            id="lig_0003", name="bad", source_path=src_pdb, format="pdb",
            status=LigandStatus.FAILED,
        )

        # largest_ligand -> both ready ligands get edge from rg=4.2 (4.2/0.21 = 20)
        boxes_largest = compute_series_box(rec_info, base, [lig1, lig2, lig3], strategy="largest_ligand")
        self.assertEqual(set(boxes_largest.keys()), {"lig_0001", "lig_0002"})
        self.assertEqual(boxes_largest["lig_0001"].size, (20.0, 20.0, 20.0))
        self.assertEqual(boxes_largest["lig_0002"].size, (20.0, 20.0, 20.0))

        # per_ligand -> lig1 gets 10, lig2 gets 20
        boxes_per = compute_series_box(rec_info, base, [lig1, lig2, lig3], strategy="per_ligand")
        self.assertEqual(boxes_per["lig_0001"].size, (float(optimal_box_dimension(2.1)),) * 3)
        self.assertEqual(boxes_per["lig_0002"].size, (20.0, 20.0, 20.0))

        # fixed
        fixed_base = DockingBox(mode=BoxMode.CUSTOM, center=(10.0, 20.0, 30.0), size=(24.0, 24.0, 24.0))
        boxes_fixed = compute_series_box(rec_info, fixed_base, [lig1, lig2], strategy="fixed")
        self.assertEqual(boxes_fixed["lig_0001"].size, (24.0, 24.0, 24.0))

    def test_chain_cofactor_metal_water_curation_and_health(self) -> None:
        if ToolRegistry().find_executable("obabel") is None:
            self.skipTest("obabel binary not available")
        pdb_text = (
            "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  0.60 10.00           C\n"
            "ATOM      3  CA BALA A   1       1.500   0.100   0.000  0.40 10.00           C\n"
            "ATOM      4  C   ALA A   1       2.009   1.420   0.000  1.00 10.00           C\n"
            "ATOM      5  O   ALA A   1       1.251   2.390   0.000  1.00 10.00           O\n"
            "ATOM      6  N   GLY A   5      10.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      7  CA  GLY A   5      11.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM      8  N   VAL B   1      30.000   0.000   0.000  1.00 10.00           N\n"
            "ATOM      9  CA  VAL B   1      31.458   0.000   0.000  1.00 10.00           C\n"
            "ATOM     10  C   VAL B   1      32.000   1.400   0.000  1.00 10.00           C\n"
            "ATOM     11  O   VAL B   1      31.200   2.300   0.000  1.00 10.00           O\n"
            "HETATM   12  FE  HEM A 500       5.000   0.000   0.000  1.00 10.00          FE\n"
            "HETATM   13 ZN    ZN A 501       6.000   0.000   0.000  1.00 10.00          ZN\n"
            "HETATM   14 MG    MG A 502       7.000   0.000   0.000  1.00 10.00          MG\n"
            "HETATM   15  C1  DRG A 600       3.000   0.000   0.000  1.00 10.00           C\n"
            "HETATM   16  O   HOH A 701       3.000   3.000   0.000  1.00 10.00           O\n"
            "HETATM   17  O   HOH A 702      20.000  20.000  20.000  1.00 10.00           O\n"
            "END\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp) / "curate.pdb"
            pdb_path.write_text(pdb_text, encoding="utf-8")
            info = StructureInfo(pdb_path)

            classified = info.classify_hetatms(["A"])
            self.assertEqual([c.res_name for c in classified["cofactors"]], ["HEM"])
            self.assertEqual([m.res_name for m in classified["metals"]], ["ZN", "MG"])
            self.assertEqual([l.res_name for l in classified["ligands"]], ["DRG"])

            health = info.inspect_health(["A"])
            self.assertTrue(health.altloc_residues)
            self.assertTrue(health.chain_breaks)
            self.assertTrue(health.missing_backbone_atoms)
            self.assertTrue(len(health.warnings) >= 3)

            near_waters = info.waters_within_distance([(3.0, 0.0, 0.0)], cutoff=4.5, selected_chains=["A"])
            self.assertEqual(near_waters, [("A", "HOH", "701")])

            # Prepare Chain A only, keep HEM & MG (drop ZN via explicit selection), keep waters <= 4.5 A
            rec = Receptor(
                name="curate",
                source_path=pdb_path,
                selected_chains=["A"],
                kept_cofactors=["A:HEM:500"],
                kept_metals=["A:MG:502"],
                metal_selection_explicit=True,
                custom_metal_charges={"A:MG:502": 1.5},
                keep_waters=True,
                water_distance_cutoff=4.5,
                water_reference_selection="A:DRG:600",
            )
            prepare_receptor(rec, output_dir=Path(tmp) / "out", ph=7.4)
            out_info = StructureInfo(rec.prepared_pdb)
            out_residues = {a.residue_key for a in out_info.atoms}
            out_chains = {a.chain for a in out_info.atoms if a.chain}
            self.assertEqual(out_chains, {"A"})
            self.assertIn(("A", "HEM", "500"), out_residues)
            self.assertIn(("A", "MG", "502"), out_residues)
            self.assertNotIn(("A", "ZN", "501"), out_residues)
            self.assertNotIn(("A", "DRG", "600"), out_residues)
            self.assertIn(("A", "HOH", "701"), out_residues)
            self.assertNotIn(("A", "HOH", "702"), out_residues)


if __name__ == "__main__":
    unittest.main()


def test_sequence_and_pocket_residue_extraction(tmp_path: Path) -> None:
    """Verify headless 1-letter sequence extraction, gap detection, and pocket radial mapping."""
    from carbondock.chemistry.sequence_pocket import extract_chain_sequences, extract_pocket_residues

    pdb = tmp_path / "seq_test.pdb"
    lines = [
        "ATOM      1  CA  LEU A 694       1.000   0.000   0.000  1.00 20.00           C\n",
        "ATOM      2  CA  GLY A 695       4.200   0.000   0.000  1.00 20.00           C\n",
        "ATOM      3  CA  MET A 769       0.000   3.800   0.000  1.00 20.00           C\n",
        "ATOM      4  CA  ASP A 831      -3.500  -1.000   0.000  1.00 20.00           C\n",
        "ATOM      5  CA  ALA B  10      25.000  25.000  25.000  1.00 20.00           C\n",
        "END\n",
    ]
    pdb.write_text("".join(lines), encoding="utf-8")
    info = StructureInfo.from_cache(pdb)

    chains = extract_chain_sequences(info, site_coords=[(0.0, 0.0, 0.0)], pocket_cutoff=5.0)
    assert [c["chain"] for c in chains] == ["A", "B"]
    ch_a = chains[0]
    assert "".join(r["code"] for r in ch_a["residues"]) == "LGMD"
    assert ch_a["gaps"] == [(696, 768), (770, 830)]
    assert ch_a["pocket_count"] == 4
    assert chains[1]["pocket_count"] == 0

    pocket_res = extract_pocket_residues(info, center=(0.0, 0.0, 0.0), cutoff=6.0, selected_chains=["A"])
    assert len(pocket_res) == 4
    assert pocket_res[0]["resn"] == "LEU"
    assert pocket_res[0]["role"] == "hydrophobic"
    assert pocket_res[0]["distance"] == 1.0
    assert any(r["resn"] == "ASP" and r["role"] == "charged_neg" for r in pocket_res)


def test_parse_pdb2pqr_titration_log_and_methods_transparency(tmp_path: Path) -> None:
    """Verify PROPKA titration parsing (incl. abutting ASP1046 A, His tautomers, ASH/GLH/LYN, pI) and Methods output."""
    import zipfile
    from carbondock.chemistry.receptor_prep import parse_pdb2pqr_titration_log
    from carbondock.core.config import CarbonDockConfig
    from carbondock.core.models import Project
    from carbondock.core.project_io import create_project_dirs, load_project, save_project
    from carbondock.core.repro import export_reproducibility_bundle, generate_methods_paragraph

    pqr = tmp_path / "rec_h.pqr"
    pqr.write_text(
        "ATOM      1  HD1 HIS A 100       0.000   0.000   0.000  0.30 1.00\n"
        "ATOM      2  HE2 HIS A 100       1.000   0.000   0.000  0.30 1.00\n"
        "ATOM      3  HD1 HIS A 101       2.000   0.000   0.000  0.30 1.00\n"
        "ATOM      4  HE2 HIS A 102       3.000   0.000   0.000  0.30 1.00\n"
        "ATOM      5  HD2 ASP A1046       4.000   0.000   0.000  0.40 1.00\n"
        "ATOM      6  HE2 GLU A 885       5.000   0.000   0.000  0.40 1.00\n"
        "ATOM      7  HZ1 LYS A 868       6.000   0.000   0.000  0.30 1.00\n"
        "ATOM      8  HZ2 LYS A 868       6.500   0.000   0.000  0.30 1.00\n"
        "ATOM      9  CG  ASP A 809       7.000   0.000   0.000  0.10 1.70\n",
        encoding="utf-8",
    )
    log_p = tmp_path / "rec_h.log"
    log_p.write_text(
        "propka3.5.1 2026-12-30\n"
        "WARNING:biomolecule.py:624:update_bonds:Gap in backbone detected between TYR A 938 and TYR A 996!\n"
        "SUMMARY OF THIS PREDICTION\n"
        "       Group      pKa  model-pKa   ligand atom-type\n"
        "   HIS 100 A     7.80       6.50\n"
        "   HIS 101 A     6.10       6.50\n"
        "   HIS 102 A     5.80       6.50\n"
        "   ASP1046 A     7.55       3.80\n"
        "   GLU 885 A     7.90       4.50\n"
        "   LYS 868 A     7.10      10.50\n"
        "   ASP 809 A     3.82       3.80\n"
        "   BAX1500 A     2.50       2.50\n"
        "The pI is  7.32 (folded) and  7.31 (unfolded)\n",
        encoding="utf-8",
    )
    parsed = parse_pdb2pqr_titration_log(pqr, log_p, ph=7.4, forcefield="AMBER")
    assert parsed["backend"] == "PDB2PQR + PROPKA"
    assert parsed["propka_version"] == "3.5.1"
    assert parsed["folded_pi"] == 7.32
    assert parsed["total_titrated"] == 7  # BAX ligand excluded
    sc = parsed["summary_counts"]
    assert sc["HIP"] == 1 and sc["HID"] == 1 and sc["HIE"] == 1
    assert sc["ASH"] == 1 and sc["GLH"] == 1 and sc["LYN"] == 1
    assert parsed["borderline_count"] == 4  # HIS100, ASP1046, GLU885, LYS868 within +-1.0 of 7.4
    assert any("Gap in backbone" in w for w in parsed["warnings"])

    proj = Project(
        name="TitrationProj",
        location=tmp_path,
        target=Receptor(name="4asd", source_path=pqr, pqr_path=pqr, titration_log=parsed),
    )
    create_project_dirs(proj)
    save_project(proj)
    reloaded = load_project(proj.manifest_path)
    assert reloaded.target is not None
    assert reloaded.target.titration_log["summary_counts"]["ASH"] == 1

    methods = generate_methods_paragraph(reloaded, config=CarbonDockConfig())
    assert "PROPKA v3.5.1" in methods
    assert "folded pI = 7.32" in methods
    assert "HID=1, HIE=1, HIP=1" in methods
    assert "ASH A:1046" in methods
    assert "4 borderline residue(s)" in methods

    bundle = export_reproducibility_bundle(reloaded, tmp_path / "tit.carbondock.zip", config=CarbonDockConfig())
    with zipfile.ZipFile(bundle) as zf:
        assert "structures/receptor/rec_h.log" in zf.namelist()


def test_apply_pqr_charges_to_pdbqt_preserves_columns_and_types(tmp_path: Path) -> None:
    from carbondock.chemistry.receptor_prep import _apply_pqr_charges_to_pdbqt

    pqr = tmp_path / "rec.pqr"
    pqr.write_text(
        "ATOM      1  N   MET A   1      10.000  20.000  30.000 -0.4157 1.8240\n"
        "ATOM      2  CA  MET A   1      11.400  20.000  30.000  0.0337 1.9080\n"
        "ATOM      3  C   MET A   1      12.000  21.400  30.000  0.5973 1.9080\n",
        encoding="utf-8",
    )
    qt = tmp_path / "rec.pdbqt"
    qt.write_text(
        "ATOM      1  N   MET A   1      10.000  20.000  30.000  1.00  0.00    +0.000 N \n"
        "ATOM      2  CA  MET A   1      11.400  20.000  30.000  1.00  0.00    +0.000 C \n"
        "ATOM      3  C   MET A   1      12.000  21.400  30.000  1.00  0.00    +0.000 C \n",
        encoding="utf-8",
    )
    updated = _apply_pqr_charges_to_pdbqt(pqr, qt)
    assert updated == 3
    lines = qt.read_text(encoding="utf-8").splitlines()
    assert lines[0][70:76].strip() == "-0.416"
    assert lines[0][77:79].strip() == "N"
    assert lines[1][70:76].strip() == "0.034"
    assert lines[2][70:76].strip() == "0.597"
    assert lines[2][77:79].strip() == "C"


def test_pdbfixer_clears_missing_residues_and_repair_dialog_options(tmp_path: Path, monkeypatch, qtbot) -> None:
    """Ensure add_missing_residues=False clears fixer.missingResidues and dialog exposes checkboxes."""
    import sys
    import types
    from carbondock.chemistry import receptor_prep
    from carbondock.gui.steps.receptor_repair_dialog import ReceptorRepairDialog

    src = tmp_path / "4WKQ.pdb"
    src.write_text(
        "ATOM      1  N   GLY A 796       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  GLY A 796       1.400   0.000   0.000  1.00 20.00           C\n"
        "ATOM      3  C   GLY A 796       2.000   1.400   0.000  1.00 20.00           C\n"
        "ATOM      4  O   GLY A 796       1.400   2.400   0.000  1.00 20.00           O\n"
        "END\n",
        encoding="utf-8",
    )
    out = tmp_path / "4WKQ_repaired.pdb"
    captured: dict[str, object] = {}

    class _FakeRes:
        class _Ch:
            id = "A"
        chain = _Ch()
        name = "LYS"
        id = "714"

    class _FakeFixer:
        def __init__(self, filename: str) -> None:
            self.missingResidues = {("A", 1): ["ALA", "GLY"]}
            self.missingAtoms = {}
            self.nonstandardResidues = []
            self.topology = object()
            self.positions = object()

        def findMissingResidues(self) -> None:
            self.missingResidues = {("A", 1): ["ALA", "GLY"]}

        def findMissingAtoms(self) -> None:
            captured["missingResidues_at_add"] = dict(self.missingResidues)
            self.missingAtoms = {_FakeRes(): []}

        def addMissingAtoms(self) -> None:
            captured["missingResidues_when_adding"] = dict(self.missingResidues)

    class _FakePDBFile:
        @staticmethod
        def writeFile(_top, _pos, handle, keepIds=True) -> None:
            handle.write("END\n")

    fake_pdbfixer = types.ModuleType("pdbfixer")
    fake_pdbfixer.PDBFixer = _FakeFixer  # type: ignore[attr-defined]
    fake_openmm = types.ModuleType("openmm")
    fake_openmm_app = types.ModuleType("openmm.app")
    fake_openmm_app.PDBFile = _FakePDBFile  # type: ignore[attr-defined]
    monkeypatch.setattr(receptor_prep, "has_pdbfixer", lambda: True)
    monkeypatch.setitem(sys.modules, "pdbfixer", fake_pdbfixer)
    monkeypatch.setitem(sys.modules, "openmm", fake_openmm)
    monkeypatch.setitem(sys.modules, "openmm.app", fake_openmm_app)

    repaired, actions = receptor_prep.repair_receptor_with_pdbfixer(
        src, out, add_missing_atoms=True, add_missing_residues=False
    )
    assert repaired == out and out.is_file()
    assert captured["missingResidues_at_add"] == {}
    assert captured["missingResidues_when_adding"] == {}
    assert any("A:LYS714" in a for a in actions)

    dlg = ReceptorRepairDialog(
        {
            "missing_atoms": ["A:LYS714 (NZ)"],
            "nonstandard_residues": [],
            "altloc_residues": ["A:SER720"],
            "missing_residues": [{"chain": "A", "position": 1, "residues": ["ALA"]}],
            "chain_breaks": ["A:GLY796 -> LEU798"],
            "pocket_issues": [],
            "distal_issues": [],
            "site_reference_used": False,
        },
        receptor_name="4WKQ.pdb",
    )
    qtbot.addWidget(dlg)
    opts = dlg.selected_options()
    assert opts["add_missing_atoms"] is True
    assert opts["resolve_altlocs_first"] is True
    assert opts["replace_nonstandard"] is False
    assert opts["add_missing_residues"] is False



