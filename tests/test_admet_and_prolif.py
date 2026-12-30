"""Phase 3 tests: isolated ADMET-AI IPC, applicability domain, ProLIF reconciliation, evidence, exports, CLI & GUI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from carbondock.analysis.admet_service import (
    ADMET_DISCLAIMER,
    assess_admet_applicability,
    predict_admet_for_project,
    run_admet_ipc,
    summarize_admet_profile,
)
from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.plip_export import export_series_xlsx
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
from carbondock.analysis.prolif_service import (
    analyze_pose_prolif,
    build_consensus_interaction_report,
    build_report_from_prolif_records,
)
from carbondock.cli import main as cli_main
from carbondock.core.cache import ADMETCache, compute_admet_cache_key
from carbondock.core.citations import collect_used_citations
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.project_io import create_project_dirs, load_project, save_project
from carbondock.core.repro import generate_methods_paragraph


def _make_fake_admet_script(tmp_path: Path, preds_by_smiles: dict[str, dict[str, float]], version: str = "1.4.0") -> Path:
    """Create a cross-platform Python wrapper script simulating an isolated admet-ai venv interpreter."""
    data_file = tmp_path / "fake_admet_db.json"
    data_file.write_text(json.dumps({"preds": preds_by_smiles, "version": version}), encoding="utf-8")
    # Provide a small python file executed instead of `-c`? Wait: run_admet_ipc passes `-c <script> <in> <out>`.
    # Using a tiny fake `admet_ai` package on PYTHONPATH via real sys.executable is 100% cross-platform!
    pkg_dir = tmp_path / "admet_ai"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "__init__.py").write_text(
        "import json\n"
        f"_DB = json.loads(open({str(data_file)!r}, encoding='utf-8').read())\n"
        "class ADMETModel:\n"
        "    def __init__(self, drugbank_path=None):\n"
        "        self.drugbank_path = drugbank_path\n"
        "    def predict(self, smiles):\n"
        "        return [_DB['preds'].get(s, {}) for s in smiles]\n",
        encoding="utf-8",
    )
    return pkg_dir


def _sample_project(tmp_path: Path) -> Project:
    rec = tmp_path / "rec.pdb"
    rec.write_text(
        "ATOM      1  CA  LEU A 718       0.000   0.000   0.000  1.00  0.00           C\nEND\n",
        encoding="utf-8",
    )
    pose_pdb = tmp_path / "pose1.pdb"
    pose_pdb.write_text(
        "HETATM    1  C1  LIG Z   1       1.000   0.000   0.000  1.00  0.00           C\nEND\n",
        encoding="utf-8",
    )
    proj = Project(
        name="Phase3Proj",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA],
        target=Receptor(name="EGFR", source_path=rec),
    )
    create_project_dirs(proj)
    lig = LigandItem(
        id="lig_0001",
        name="Erlotinib",
        source_path=pose_pdb,
        format="pdb",
        smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
        standardized_smiles="COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC",
        status=LigandStatus.COMPLETED,
        descriptors=LigandDescriptors(mw=393.4, logp=3.2, tpsa=74.7, rot_bonds=10, qed=0.68, fsp3=0.35),
        target_poses=[PoseResult(pose_id=1, affinity_kcal=-9.1, pdb_path=pose_pdb, bond_order_preserved=True)],
    )
    proj.add_ligand(lig)
    save_project(proj)
    return proj


@pytest.mark.unit
def test_applicability_domain_and_risk_flags() -> None:
    dom_ok = assess_admet_applicability("CC(=O)Oc1ccccc1C(=O)O")
    assert dom_ok["domain_status"] == "in_domain"

    dom_metal = assess_admet_applicability("[Pt](Cl)(Cl)(N)N")
    assert dom_metal["domain_status"] == "out_of_domain"
    assert any("Pt" in r for r in dom_metal["reasons"])

    macro_smi = "C" * 70  # MW > 800 Da
    dom_big = assess_admet_applicability(macro_smi)
    assert dom_big["domain_status"] == "out_of_domain"

    ref_tc = assess_admet_applicability("CC(=O)Oc1ccccc1C(=O)O", reference_smiles=["CC(=O)Oc1ccccc1C(=O)O"])
    assert ref_tc["metrics"]["max_ref_tanimoto"] == pytest.approx(1.0, abs=1e-3)

    prof = summarize_admet_profile(
        "CC(=O)Oc1ccccc1C(=O)O",
        {"hERG": 0.82, "AMES": 0.12, "DILI": 0.25, "Solubility_AqSolDB": -5.6, "BBB_Martins": 0.4},
        plugin_version="1.4.0",
    )
    assert prof["basis"] == "ml_prediction"
    assert prof["disclaimer"] == ADMET_DISCLAIMER
    assert prof["status"] == "review"
    assert any("hERG" in f for f in prof["high_risk_flags"])
    assert any("Solubility_AqSolDB" in f for f in prof["caution_flags"])


@pytest.mark.unit
def test_admet_ipc_cache_roundtrip_citations_and_exports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = _sample_project(tmp_path)
    lig = proj.ligands[0]
    smi = lig.standardized_smiles

    # Before ADMET runs: 4-sheet XLSX and admet_ai NOT cited
    xlsx_before = export_series_xlsx(proj, [], tmp_path / "before.xlsx")
    import zipfile

    with zipfile.ZipFile(xlsx_before) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
    assert "ADMET Predictions" not in wb_xml
    assert "admet_ai" not in {c.key for c in collect_used_citations(proj)}

    # Fake isolated admet_ai module on PYTHONPATH
    _make_fake_admet_script(
        tmp_path,
        {
            smi: {
                "hERG": 0.82,
                "AMES": 0.11,
                "DILI": 0.22,
                "ClinTox": 0.05,
                "Solubility_AqSolDB": -3.25,
                "Caco2_Wang": -4.8,
                "HIA_Hou": 0.94,
                "BBB_Martins": 0.31,
                "CYP2D6_Veith": 0.18,
                "CYP3A4_Veith": 0.74,
            }
        },
        version="1.4.0",
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path) + os.pathsep + os.environ.get("PYTHONPATH", ""))

    # 1) IPC subprocess execution
    preds, ver = run_admet_ipc({"lig_0001": smi}, python_exe=sys.executable)
    assert preds["lig_0001"]["hERG"] == pytest.approx(0.82)
    assert ver == "" or ver == "1.4.0"

    # 2) Project prediction + .cdock ADMETCache + persistence round-trip
    out = predict_admet_for_project(proj, python_exe=sys.executable, use_cache=True, save=True)
    assert "lig_0001" in out
    assert "admet_ai" in proj.used_tools
    assert "admet_ai" in {c.key for c in collect_used_citations(proj)}
    assert "ADMET-AI" in generate_methods_paragraph(proj)

    cache = ADMETCache(proj.db_path)
    cached_prof = cache.get(compute_admet_cache_key(smi))
    assert cached_prof is not None and cached_prof["predictions"]["hERG"] == pytest.approx(0.82)

    reloaded = load_project(proj.manifest_path)
    assert reloaded.ligands[0].admet_profile["predictions"]["AMES"] == pytest.approx(0.11)

    # Cache hit skips IPC entirely
    reloaded.ligands[0].admet_profile = {}
    with patch("carbondock.analysis.admet_service.run_admet_ipc", side_effect=AssertionError("Should hit cache!")):
        cached_res = predict_admet_for_project(reloaded, python_exe=sys.executable, use_cache=True, save=False)
    assert cached_res["lig_0001"]["predictions"]["hERG"] == pytest.approx(0.82)

    # 3) Evidence Dimension 5 picks up ML ADMET risk
    ev = build_compound_evidence(reloaded.ligands[0], project=reloaded)
    dim5 = next(d for d in ev.dimensions if d.key == "admet_applicability")
    assert dim5.status == "review"
    assert any("(ML)" in item for item in dim5.details)

    # 4) Conditional 5-sheet XLSX + HTML ADMET section
    xlsx_after = export_series_xlsx(reloaded, [], tmp_path / "after.xlsx")
    with zipfile.ZipFile(xlsx_after) as zf:
        wb_xml_after = zf.read("xl/workbook.xml").decode("utf-8")
    assert "ADMET Predictions" in wb_xml_after

    html_out = export_html_report(reloaded, tmp_path / "report.html", reports=[])
    html_txt = html_out.read_text(encoding="utf-8")
    assert "ADMET-AI Predictions (ML)" in html_txt
    assert "0.82" in html_txt


@pytest.mark.unit
def test_prolif_sdf_preference_consensus_and_evidence(tmp_path: Path) -> None:
    plip_rep = PLIPReport(
        ligand_id="lig_0001",
        ligand_name="Erlotinib",
        receptor_name="EGFR",
        pose_id=1,
        binding_sites=[
            BindingSiteProfile(
                bsid="b1",
                ligand_name="Erlotinib",
                ligand_type="SMALLMOLECULE",
                chain="Z",
                position="1",
                interactions=[
                    InteractionRecord(kind="hbond", res_type="MET", res_nr="793", res_chain="A", distance=2.9),
                    InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="718", res_chain="A", distance=3.7),
                ],
            )
        ],
    )
    prolif_rep = build_report_from_prolif_records(
        [
            {"residue": "MET793.A", "interaction": "HBAcceptor", "distance": 2.9},
            {"residue": "VAL726.A", "interaction": "Hydrophobic", "distance": 3.8},
        ],
        ligand_id="lig_0001",
        ligand_name="Erlotinib",
        receptor_name="EGFR",
        pose_id=1,
    )
    cons_rep, recon = build_consensus_interaction_report(plip_rep, prolif_rep)
    assert cons_rep.version == "consensus"
    assert recon["agreement_pct"] == pytest.approx(33.3, abs=0.1)
    flags = {i.extra.get("agreement") for i in cons_rep.all_interactions()}
    assert flags == {"agreed", "plip_only", "prolif_only"}

    # Evidence Dimension 4 reads persisted pose.prolif_reconciliation
    pose = PoseResult(pose_id=1, affinity_kcal=-9.0, bond_order_preserved=True, prolif_reconciliation=recon)
    lig = LigandItem(id="lig_0001", name="Erlotinib", source_path=tmp_path / "x.pdb", format="pdb", target_poses=[pose])
    ev = build_compound_evidence(lig, pose=pose, plip_report=plip_rep)
    dim4 = next(d for d in ev.dimensions if d.key == "interaction_fit")
    assert any("PLIP/ProLIF agreement: 33.3%" in item for item in dim4.details)

    # Verify analyze_pose_prolif prefers ligand_sdf_path over ligand_pose_path
    rec_f = tmp_path / "rec.pdb"
    pdb_f = tmp_path / "pose.pdb"
    sdf_f = tmp_path / "pose.sdf"
    rec_f.write_text("END\n", encoding="utf-8")
    pdb_f.write_text("END\n", encoding="utf-8")
    sdf_f.write_text("SDF\n", encoding="utf-8")

    seen_calls: list[str] = []

    class _FakeDF:
        def __len__(self) -> int:
            return 0

    class _FakeFP:
        def run_from_iterable(self, _ligs, _prot) -> None:
            return None

        def to_dataframe(self) -> _FakeDF:
            return _FakeDF()

    fake_mda = SimpleNamespace(Universe=lambda p: p)
    fake_plf = SimpleNamespace(
        Molecule=SimpleNamespace(from_mda=lambda u: u, from_rdkit=lambda m: m),
        Fingerprint=lambda: _FakeFP(),
    )
    fake_chem = SimpleNamespace(
        MolFromMolFile=lambda p, removeHs=False: (seen_calls.append(f"mol:{p}") or object()),
        MolFromMol2File=lambda p, removeHs=False: (seen_calls.append(f"mol2:{p}") or object()),
        MolFromPDBFile=lambda p, removeHs=False: (seen_calls.append(f"pdb:{p}") or object()),
    )
    with patch("carbondock.analysis.prolif_service.has_prolif", return_value=True), \
         patch.dict(sys.modules, {"MDAnalysis": fake_mda, "prolif": fake_plf}), \
         patch("rdkit.Chem", fake_chem):
        analyze_pose_prolif(rec_f, pdb_f, ligand_sdf_path=sdf_f, ligand_id="lig_0001", pose_id=1)
    assert seen_calls == [f"mol:{sdf_f}"]


@pytest.mark.unit
def test_cli_admet_missing_and_mocked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    proj = _sample_project(tmp_path)
    # Strict --backend admet-ai fails clearly when plugin is absent
    with patch("carbondock.core.logging_setup.configure_terminal_logging"), \
         patch("carbondock.analysis.admet_service.has_admet_ai", return_value=False):
        rc = cli_main(["admet", str(proj.manifest_path), "--backend", "admet-ai"])
    assert rc == 1
    assert "install-tool admet-ai" in capsys.readouterr().err

    # Default --backend auto falls back cleanly to RDKit Empirical
    with patch("carbondock.core.logging_setup.configure_terminal_logging"), \
         patch("carbondock.analysis.admet_service.has_admet_ai", return_value=False), \
         patch("carbondock.analysis.admet_service.resolve_admet_python", return_value=None):
        rc_auto = cli_main(["admet", str(proj.manifest_path)])
    assert rc_auto == 0
    out_auto = capsys.readouterr().out
    assert "lig_0001" in out_auto and "rdkit_empirical" in out_auto and "Empirical RDKit ADMET" in out_auto

    fake_prof = {
        "lig_0001": summarize_admet_profile(
            proj.ligands[0].standardized_smiles,
            {"hERG": 0.42, "AMES": 0.10, "DILI": 0.15, "Solubility_AqSolDB": -3.1},
        )
    }
    with patch("carbondock.core.logging_setup.configure_terminal_logging"), \
         patch("carbondock.analysis.admet_service.has_admet_ai", return_value=True), \
         patch("carbondock.analysis.admet_service.predict_admet_for_project", return_value=fake_prof):
        rc_ok = cli_main(["admet", str(proj.manifest_path)])
    assert rc_ok == 0
    out = capsys.readouterr().out
    assert "lig_0001" in out and "0.42" in out and "ML ADMET" in out


@pytest.mark.unit
def test_prolif_repairs_overvalent_hydrogens_on_receptor(tmp_path: Path) -> None:
    from carbondock.analysis.prolif_service import has_prolif

    if not has_prolif():
        pytest.skip("ProLIF / MDAnalysis not installed in this environment")

    rec_pdb = tmp_path / "close_h.pdb"
    rec_pdb.write_text(
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00  0.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00  0.00           C\n"
        "ATOM      3  C   ALA A   1       2.009   1.420   0.000  1.00  0.00           C\n"
        "ATOM      4  O   ALA A   1       1.251   2.390   0.000  1.00  0.00           O\n"
        "ATOM      5  H1  ALA A   1       0.000   0.950   0.000  1.00  0.00           H\n"
        "ATOM      6  H2  ALA A   1       0.350   0.950   0.000  1.00  0.00           H\n"
        "END\n",
        encoding="utf-8",
    )
    lig_pdb = tmp_path / "lig.pdb"
    lig_pdb.write_text(
        "HETATM    1  O1  LIG Z   1       0.000   2.800   0.000  1.00  0.00           O\n"
        "HETATM    2  H1  LIG Z   1       0.000   3.760   0.000  1.00  0.00           H\n"
        "HETATM    3  C1  LIG Z   1       1.200   2.800   0.000  1.00  0.00           C\n"
        "END\n",
        encoding="utf-8",
    )
    rep = analyze_pose_prolif(rec_pdb, lig_pdb, ligand_id="lig_0001", ligand_name="TestLig", pose_id=1)
    assert rep.version == "prolif"
    assert any(i.res_type == "ALA" and i.res_nr == "1" and i.res_chain == "A" for i in rep.all_interactions())


@pytest.mark.unit
def test_rdkit_empirical_admet_fallback_and_exports(tmp_path: Path) -> None:
    import zipfile
    from carbondock.analysis.admet_service import RDKIT_ADMET_DISCLAIMER, predict_admet_rdkit

    # Aniline/nitroaromatic with basic amine + high lipophilicity should flag alerts
    prof = predict_admet_rdkit("CC(=O)Oc1ccccc1C(=O)O")
    assert prof["basis"] == "rdkit_empirical"
    assert prof["disclaimer"] == RDKIT_ADMET_DISCLAIMER
    assert "Solubility_AqSolDB" in prof["predictions"]
    assert "HIA_Hou" in prof["predictions"]
    assert "BBB_Martins" in prof["predictions"]
    assert "hERG" in prof["predictions"]
    assert "AMES" in prof["predictions"]
    assert "DILI" in prof["predictions"]
    assert prof["empirical_rules"]["pfizer_3_75"] in {"pass", "fail"}

    proj = _sample_project(tmp_path)
    with patch("carbondock.analysis.admet_service.resolve_admet_python", return_value=None):
        out = predict_admet_for_project(proj, backend="auto", use_cache=True, save=True)
    assert "lig_0001" in out
    assert out["lig_0001"]["basis"] == "rdkit_empirical"
    assert "admet_ai" not in proj.used_tools
    assert "admet_ai" not in {c.key for c in collect_used_citations(proj)}

    # Separate cache namespace: ML cache key must not collide with RDKit Empirical
    cache = ADMETCache(proj.db_path)
    smi = proj.ligands[0].standardized_smiles
    assert cache.get(compute_admet_cache_key(smi, "rdkit_empirical")) is not None
    assert cache.get(compute_admet_cache_key(smi)) is None

    # Honest Evidence Dimension 5 & export headers
    ev = build_compound_evidence(proj.ligands[0], project=proj)
    dim5 = next(d for d in ev.dimensions if d.key == "admet_applicability")
    assert any("(RDKit Empirical)" in item for item in dim5.details)

    xlsx_out = export_series_xlsx(proj, [], tmp_path / "emp.xlsx")
    with zipfile.ZipFile(xlsx_out) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        shared = zf.read("xl/sharedStrings.xml").decode("utf-8")
    assert "ADMET Predictions" in wb_xml
    assert "RDKit Empirical" in shared

    html_out = export_html_report(proj, tmp_path / "emp.html", reports=[])
    html_txt = html_out.read_text(encoding="utf-8")
    assert "ADMET Predictions (RDKit Empirical)" in html_txt


@pytest.mark.gui
def test_qtbot_sar_ifp_matrix_loads_all_ligands_from_disk(qtbot, tmp_path: Path) -> None:
    from carbondock.gui.results.results_panel import ResultsTab

    rec = tmp_path / "rec.pdb"
    rec.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\nEND\n", encoding="utf-8")
    proj = Project(
        name="MultiIFP",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA],
        target=Receptor(name="Target", source_path=rec),
    )
    create_project_dirs(proj)

    xml_template = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<report><plipversion>2.3.0</plipversion>"
        '<bindingsite id="1"><identifiers><hetid>LIG</hetid><chain>Z</chain><position>1</position>'
        "<composite>False</composite></identifiers><interactions>"
        "<hydrogen_bonds><hydrogen_bond>"
        "<resnr>{resnr}</resnr><restype>{restype}</restype><reschain>A</reschain>"
        "<dist_h-a>2.10</dist_h-a><dist_d-a>2.95</dist_d-a><don_angle>160.0</don_angle>"
        "<sidechain>False</sidechain><protisdon>True</protisdon>"
        "</hydrogen_bond></hydrogen_bonds>"
        "</interactions></bindingsite></report>"
    )
    for idx, (lig_id, name, resnr, restype) in enumerate(
        (
            ("lig_0001", "Cocrystal", "10", "MET"),
            ("lig_0002", "AnalogA", "12", "ASP"),
            ("lig_0003", "AnalogB", "14", "GLU"),
        ),
        start=1,
    ):
        pose_pdb = tmp_path / f"{lig_id}.pdb"
        pose_pdb.write_text(
            "HETATM    1  C1  LIG Z   1       1.000   0.000   0.000  1.00  0.00           C\nEND\n",
            encoding="utf-8",
        )
        plip_dir = proj.ligand_results_dir(lig_id) / "plip" / "pose_01"
        plip_dir.mkdir(parents=True, exist_ok=True)
        xml_path = plip_dir / "report.xml"
        xml_path.write_text(xml_template.format(resnr=resnr, restype=restype), encoding="utf-8")
        proj.add_ligand(
            LigandItem(
                id=lig_id,
                name=name,
                source_path=pose_pdb,
                format="pdb",
                status=LigandStatus.COMPLETED,
                target_poses=[
                    PoseResult(
                        pose_id=1,
                        affinity_kcal=-9.0 + idx * 0.5,
                        pdb_path=pose_pdb,
                        plip_report_path=xml_path,
                    )
                ],
            )
        )
    save_project(proj)

    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        # Must populate ALL 3 ligands in the IFP matrix without clicking rows 2 & 3!
        tab.set_project(proj)
        assert tab.sar_panel.ifp_table.rowCount() == 3
        labels = [tab.sar_panel.ifp_table.item(r, 0).text() for r in range(3)]
        assert any("Cocrystal" in lbl for lbl in labels)
        assert any("AnalogA" in lbl for lbl in labels)
        assert any("AnalogB" in lbl for lbl in labels)
        assert "3/3 Ligand(s)" in tab.sar_panel.ifp_pill.text()
        assert tab.sar_panel.ifp_batch_btn.isHidden()
    finally:
        tab.close()
        tab.deleteLater()


@pytest.mark.gui
def test_qtbot_results_prolif_toggle_and_admet_panel(qtbot, tmp_path: Path) -> None:
    from carbondock.gui.results.results_panel import ResultsTab

    proj = _sample_project(tmp_path)
    proj.ligands[0].admet_profile = summarize_admet_profile(
        proj.ligands[0].standardized_smiles,
        {"hERG": 0.85, "AMES": 0.09, "DILI": 0.21, "Solubility_AqSolDB": -3.4, "BBB_Martins": 0.22, "CYP3A4_Veith": 0.35},
    )

    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        tab.set_project(proj)
        assert tab.interaction_source_combo.objectName() == "results_interaction_source_combo"
        assert tab.prolif_pose_btn.objectName() == "results_btn_prolif_pose"
        tab_labels = [tab.inner_tabs.tabText(i) for i in range(tab.inner_tabs.count())]
        assert tab_labels == [
            "Docking && Poses",
            "ADMET && Developability",
            "SAR && MedChem",
            "Exports && Reproducibility",
        ]
        assert tab.admet_panel.admet_table.objectName() == "admet_table"
        assert not tab.admet_panel.admet_card.isHidden()
        assert tab.admet_panel.admet_table.rowCount() == 1
        assert "Review" in tab.admet_panel.dev_admet_pill.text()

        plip_rep = PLIPReport(
            ligand_id="lig_0001",
            ligand_name="Erlotinib",
            receptor_name="EGFR",
            pose_id=1,
            binding_sites=[
                BindingSiteProfile(
                    bsid="b1",
                    ligand_name="Erlotinib",
                    ligand_type="SMALLMOLECULE",
                    chain="Z",
                    position="1",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="MET", res_nr="793", res_chain="A", distance=2.9),
                    ],
                )
            ],
        )
        prolif_rep = build_report_from_prolif_records(
            [
                {"residue": "MET793.A", "interaction": "HBAcceptor", "distance": 2.9},
                {"residue": "VAL726.A", "interaction": "Hydrophobic", "distance": 3.8},
            ],
            ligand_id="lig_0001",
            ligand_name="Erlotinib",
            receptor_name="EGFR",
            pose_id=1,
        )
        tab.register_plip_report(plip_rep)
        recon = tab.register_prolif_report(prolif_rep)
        assert recon is not None and recon["agreement_pct"] == pytest.approx(50.0)

        idx_cons = tab.interaction_source_combo.findData("consensus")
        tab.interaction_source_combo.setCurrentIndex(idx_cons)
        qtbot.wait(10)
        assert tab.plip_table.rowCount() == 2

        idx_prolif = tab.interaction_source_combo.findData("prolif")
        tab.interaction_source_combo.setCurrentIndex(idx_prolif)
        qtbot.wait(10)
        assert tab.plip_table.rowCount() == 2
        assert proj.ligands[0].target_poses[0].prolif_reconciliation["agreement_pct"] == pytest.approx(50.0)
    finally:
        tab.close()
        tab.deleteLater()


@pytest.mark.unit
def test_admet_cache_independent_entry(tmp_path: Path) -> None:
    proj = _sample_project(tmp_path)
    cache = ADMETCache(proj.db_path)
    key = compute_admet_cache_key("CCO", "1.0")
    assert cache.get(key) is None
    cache.put(key, {"predictions": {"hERG": 0.1}, "basis": "ml_prediction"})
    assert cache.get(key) == {"predictions": {"hERG": 0.1}, "basis": "ml_prediction"}
    with tempfile.TemporaryDirectory():
        pass


@pytest.mark.unit
def test_admet_flag_recomputation_and_csv_xlsx_exports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import csv
    import zipfile
    from carbondock.analysis.admet_service import (
        export_admet_csv,
        export_admet_xlsx,
        predict_admet_rdkit,
        project_has_admet,
        recompute_admet_flags,
    )

    proj = _sample_project(tmp_path)
    assert not project_has_admet(proj)
    lig = proj.ligands[0]
    prof = predict_admet_rdkit(lig.standardized_smiles)
    orig_herg = prof["predictions"]["hERG"]
    prof["caution_flags"] = [*prof.get("caution_flags", []), "Pfizer 3/75 rule (custom check)"]
    prof["user_notes"] = "Check hERG patch-clamp"

    # Tighten threshold below current hERG to ensure flag flips while raw score stays identical
    recompute_admet_flags(prof, high_risk_cutoff=0.20, low_sol_cutoff=-2.0)
    assert prof["predictions"]["hERG"] == pytest.approx(orig_herg)
    assert prof["status"] == "review"
    assert any("Pfizer 3/75 rule (custom check)" in f for f in prof["caution_flags"])
    assert prof["custom_thresholds"]["high_risk"] == pytest.approx(0.20)

    lig.admet_profile = prof
    save_project(proj)
    assert project_has_admet(proj)

    csv_out = export_admet_csv(proj, tmp_path / "admet_export.csv")
    with open(csv_out, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["basis"] == "rdkit_empirical"
    assert rows[0]["user_notes"] == "Check hERG patch-clamp"
    assert "hERG" in rows[0] and "ClinTox" in rows[0] and "PPBR_AZ" in rows[0]
    assert "disclaimer" in rows[0] and rows[0]["disclaimer"]

    xlsx_out = export_admet_xlsx(proj, tmp_path / "admet_export.xlsx")
    with zipfile.ZipFile(xlsx_out) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        shared = zf.read("xl/sharedStrings.xml").decode("utf-8")
    assert "ADMET Predictions" in wb_xml
    assert "Check hERG patch-clamp" in shared

    cli_csv = tmp_path / "cli_admet.csv"
    with patch("carbondock.core.logging_setup.configure_terminal_logging"), \
         patch("carbondock.analysis.admet_service.has_admet_ai", return_value=False), \
         patch("carbondock.analysis.admet_service.resolve_admet_python", return_value=None):
        rc = cli_main(["admet", str(proj.manifest_path), "--backend", "rdkit", "--out", str(cli_csv)])
    assert rc == 0
    assert cli_csv.is_file()
    assert "Exported ADMET table:" in capsys.readouterr().out


@pytest.mark.unit
def test_boiled_egg_radar_svg_and_medchem_rules(tmp_path: Path) -> None:
    """Ensure headless admet_charts computes rules, BOILED-Egg zones, and valid SVGs without Qt."""
    from carbondock.analysis import admet_charts

    src = Path(admet_charts.__file__).read_text(encoding="utf-8")
    assert "PySide6" not in src
    assert "QtWidgets" not in src

    assert admet_charts.classify_boiled_egg(30.0, 2.5) == "BBB (Yolk)"
    assert admet_charts.classify_boiled_egg(105.0, 2.0) == "HIA (White)"
    assert admet_charts.classify_boiled_egg(160.0, 1.0) == "Low GI"

    proj = _sample_project(tmp_path)
    lig = proj.ligands[0]
    lig.descriptors.mw = 393.4
    lig.descriptors.logp = 3.2
    lig.descriptors.tpsa = 74.7
    lig.descriptors.hbd = 1
    lig.descriptors.hba = 7
    lig.descriptors.rot_bonds = 10
    lig.descriptors.fsp3 = 0.36
    lig.descriptors.qed = 0.52
    lig.descriptors.heavy_atoms = 29

    prof = admet_charts.compute_medchem_rule_profile(lig)
    assert prof["boiled_egg_zone"] == "BBB (Yolk)"
    assert prof["lipinski_label"] == "Pass"
    assert prof["veber_pass"] is True
    assert prof["ghose_pass"] is True
    assert prof["egan_pass"] is True
    assert prof["pfizer_3_75_pass"] is False  # cLogP > 3 and TPSA < 75
    assert prof["gsk_4_400_pass"] is True

    for theme in ("light", "dark"):
        egg_svg = admet_charts.render_boiled_egg_svg(proj, selected_ligand_id=lig.id, theme=theme)
        radar_svg = admet_charts.render_bioavailability_radar_svg(lig, theme=theme)
        assert "<svg" in egg_svg and "BOILED-Egg" in egg_svg and "rgba(" not in egg_svg
        assert "<svg" in radar_svg and "Oral Bioavailability Radar" in radar_svg and "rgba(" not in radar_svg


@pytest.mark.gui
def test_qtbot_admet_sar_resizing_editing_and_export(qtbot, tmp_path: Path) -> None:
    import csv
    from PySide6.QtWidgets import QSplitter
    from carbondock.gui.results.results_panel import ResultsTab

    proj = _sample_project(tmp_path)
    proj.ligands[0].admet_profile = summarize_admet_profile(
        proj.ligands[0].standardized_smiles,
        {"hERG": 0.45, "AMES": 0.12, "DILI": 0.18, "Solubility_AqSolDB": -3.1, "BBB_Martins": 0.25, "CYP3A4_Veith": 0.30},
    )
    save_project(proj)

    tab = ResultsTab(config=CarbonDockConfig())
    qtbot.addWidget(tab)
    try:
        tab.set_project(proj)
        admet = tab.admet_panel
        sar = tab.sar_panel

        # ADMET BOILED-Egg & Oral Bioavailability Radar render live pixmaps
        assert admet.boiled_egg_card.has_pixmap()
        assert admet.radar_card.has_pixmap()

        # Tables sit on TOP with generous height; charts sit BELOW with generous height
        assert admet.admet_main_splitter.widget(0) is admet.admet_sub_tabs
        assert admet.admet_main_splitter.widget(1) is admet.charts_splitter
        assert admet.admet_table.minimumHeight() >= 200
        assert admet.params_table.minimumHeight() >= 200
        assert admet.charts_splitter.minimumHeight() >= 280

        # All ADMET & SAR chart cards open in unified ImageViewerDialog
        for card in (
            admet.boiled_egg_card,
            admet.radar_card,
            sar.eff_card,
            sar.corr_card,
            sar.dist_card,
            sar.hotspot_card,
        ):
            dlg = card.create_viewer_dialog()
            assert dlg is not None
            assert dlg.has_svg()
            assert dlg.save_svg_btn.isEnabled()
            dlg.close()
            dlg.deleteLater()

        # Resizable non-collapsible splitters with draggable handles
        for owner, sp_name in (
            (admet, "admet_main_splitter"),
            (admet, "charts_splitter"),
            (sar, "charts_v_splitter"),
            (sar, "charts_top_splitter"),
            (sar, "charts_bottom_splitter"),
        ):
            sp = getattr(owner, sp_name)
            assert isinstance(sp, QSplitter)
            assert sp.childrenCollapsible() is False
            assert sp.handleWidth() >= 6

        # Reorganized 3-sub-tab SAR workspace
        sar_tabs = [sar.sar_section_tabs.tabText(i) for i in range(sar.sar_section_tabs.count())]
        assert sar_tabs == ["Charts && Distributions", "Interaction Fingerprint (IFP)", "MedChem Analytics"]

        # All 12 ADMET endpoints visible in All mode; category filter narrows columns
        assert admet.admet_table.columnCount() == 16
        admet.admet_category_combo.setCurrentIndex(admet.admet_category_combo.findData("Toxicity"))
        qtbot.wait(10)
        tox_hdrs = [admet.admet_table.horizontalHeaderItem(c).text() for c in range(admet.admet_table.columnCount())]
        assert tox_hdrs == ["Ligand", "Domain", "hERG", "AMES", "DILI", "ClinTox", "Flags", "Review Notes"]
        admet.admet_category_combo.setCurrentIndex(0)
        qtbot.wait(10)

        # Physicochemical & Drug-Likeness Rules table populated
        assert admet.params_table.objectName() == "admet_params_table"
        assert admet.params_table.rowCount() == 1
        assert admet.params_table.columnCount() == 19

        # No fixed small maximumHeight ceiling on any SAR / ADMET table
        for tbl in (admet.admet_table, admet.params_table):
            assert tbl.maximumHeight() > 1000
        for tbl_name in (
            "ifp_table",
            "pareto_table",
            "cliffs_table",
            "rgroup_table",
            "assays_table",
        ):
            tbl = getattr(sar, tbl_name)
            assert tbl.maximumHeight() > 1000

        # Exports panel enables & checks ADMET CSV when predictions exist
        assert tab.exports_panel._rows["admet_csv"].checkbox.isEnabled()
        assert tab.exports_panel._rows["admet_csv"].checkbox.isChecked()

        # Inline editing Review Notes (always last column) persists & exports
        notes_col = admet.admet_table.columnCount() - 1
        notes_item = admet.admet_table.item(0, notes_col)
        assert notes_item is not None
        notes_item.setText("Follow up with manual patch-clamp")
        qtbot.wait(10)
        assert proj.ligands[0].admet_profile["user_notes"] == "Follow up with manual patch-clamp"

        # Lowering Tox threshold flags previously consistent ligand as review
        assert "OK" in admet.dev_admet_pill.text()
        admet.admet_tox_spin.setValue(0.40)
        qtbot.wait(10)
        assert "Review" in admet.dev_admet_pill.text()

        # Direct export from ADMET panel includes edited review note
        out_csv = admet.export_admet_to_path(tmp_path / "sar_admet_out.csv")
        with open(out_csv, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        assert rows[0]["user_notes"] == "Follow up with manual patch-clamp"
        assert "hERG high risk" in rows[0]["risk_flags"]

        # Clearing ADMET disables export row
        proj.ligands[0].admet_profile = {}
        tab.exports_panel.set_project(proj, CarbonDockConfig())
        assert not tab.exports_panel._rows["admet_csv"].checkbox.isEnabled()
        assert not tab.exports_panel._rows["admet_csv"].checkbox.isChecked()
    finally:
        tab.close()
        tab.deleteLater()


@pytest.mark.gui
def test_qtbot_image_viewer_dialog_zoom_save_and_all_surfaces(qtbot, tmp_path: Path) -> None:
    """Verify ImageViewerDialog zoom/pan/export controls and wiring across 2D diagrams."""
    import math
    from PySide6.QtGui import QPixmap
    from carbondock.chemistry.structure import StructureInfo
    from carbondock.core.models import DockingBox
    from carbondock.gui.viewers.image_viewer_dialog import ImageViewerDialog
    from carbondock.gui.viewers.interaction_diagram_2d import InteractionDiagram2DWidget
    from carbondock.gui.viewers.molecule_2d_preview import LigandPreviewWidget
    from carbondock.gui.viewers.pocket_diagram_2d import PocketDiagram2DWidget

    sample_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 260" width="400" height="260">'
        '<rect width="400" height="260" fill="#ffffff"/>'
        '<circle cx="200" cy="130" r="60" fill="#167e73"/>'
        "</svg>"
    )
    dlg = ImageViewerDialog(title="Test Chart", svg_xml=sample_svg, default_stem="test_chart", theme="light")
    qtbot.addWidget(dlg)
    try:
        assert dlg.objectName() == "image_viewer_dialog"
        assert dlg.is_fit_mode() is True
        assert dlg.has_svg() is True
        assert dlg.save_svg_btn.isEnabled() is True

        dlg.reset_zoom()
        assert dlg.is_fit_mode() is False
        assert dlg.zoom_factor() == pytest.approx(1.0)
        dlg.zoom_in()
        assert dlg.zoom_factor() > 1.1
        dlg.zoom_out()
        assert dlg.zoom_factor() == pytest.approx(1.0, abs=0.05)
        dlg.fit_to_window()
        assert dlg.is_fit_mode() is True

        svg_out = dlg.save_svg(tmp_path / "out.svg")
        assert svg_out.is_file() and "<svg" in svg_out.read_text(encoding="utf-8")
        png_out = dlg.save_png(tmp_path / "out.png")
        assert png_out.is_file() and png_out.stat().st_size > 100
        assert dlg.copy_to_clipboard() is True
    finally:
        dlg.close()
        dlg.deleteLater()

    # Raster QPixmap-only mode disables SVG export but allows PNG export
    pm = QPixmap(120, 80)
    pm.fill()
    raster_dlg = ImageViewerDialog(title="Raster", pixmap=pm, default_stem="raster")
    qtbot.addWidget(raster_dlg)
    try:
        assert raster_dlg.has_svg() is False
        assert raster_dlg.save_svg_btn.isEnabled() is False
        r_png = raster_dlg.save_png(tmp_path / "raster.png")
        assert r_png.is_file() and r_png.stat().st_size > 0
    finally:
        raster_dlg.close()
        raster_dlg.deleteLater()

    # 2D Interaction Diagram viewer dialog + hydrophobic pocket contour clustering + atom-linked SVG
    from carbondock.gui.viewers.interaction_diagram_2d import _capsule_sdf, _place_hydrophobic_arc
    from carbondock.gui.viewers.interaction_diagram_svg import (
        build_hydrophobic_contour_arcs,
        resolve_interaction_anchors,
    )
    from carbondock.gui.viewers.diagram_2d_utils import render_ligand_svg_with_coords

    for deg in range(0, 360, 10):
        ang = math.radians(deg)
        ux, uy = math.cos(ang), math.sin(ang)
        ax, ay = _place_hydrophobic_arc(0.0, 0.0, ux, uy, hw=64.0, hh=16.0, arc_r=15.0, half_span=0.90, gap=6.0)
        for frac in (-1.0, -0.5, 0.0, 0.5, 1.0):
            sa = ang + frac * 0.90
            assert _capsule_sdf(ax + math.cos(sa) * 15.0, ay + math.sin(sa) * 15.0, 64.0, 16.0) >= 6.0 - 1e-6

    # Contiguous wraparound across ±π merges left-side hydrophobic contacts into one arc,
    # while a directional polar contact splits the right-side pocket cleanly.
    c_items = [
        InteractionRecord(kind="hydrophobic", res_type="VAL", res_nr="1", res_chain="A", distance=3.5),
        InteractionRecord(kind="hydrophobic", res_type="LEU", res_nr="2", res_chain="A", distance=3.6),
        InteractionRecord(kind="hbond", res_type="ASP", res_nr="3", res_chain="A", distance=2.8),
        InteractionRecord(kind="hydrophobic", res_type="ALA", res_nr="4", res_chain="A", distance=3.7),
    ]
    c_centers = [(-100.0, 15.0), (-100.0, -15.0), (0.0, -100.0), (100.0, 0.0)]
    arcs = build_hydrophobic_contour_arcs(c_items, c_centers)
    assert len(arcs) == 2
    assert all(a1 > a0 for a0, a1, _m in arcs)
    assert sorted(len(m) for _a0, _a1, m in arcs) == [1, 2]

    proj = _sample_project(tmp_path)
    lig = proj.ligands[0]
    rep = PLIPReport(
        ligand_id=lig.id,
        ligand_name=lig.name,
        receptor_name="EGFR",
        pose_id=1,
        binding_sites=[
            BindingSiteProfile(
                bsid="b1",
                ligand_name=lig.name,
                ligand_type="SMALLMOLECULE",
                chain="Z",
                position="1",
                interactions=[
                    InteractionRecord(
                        kind="hbond",
                        res_type="MET",
                        res_nr="793",
                        res_chain="A",
                        distance=2.8,
                        extra={"protisdon": True, "lig_atom_type": "N2"},
                    ),
                    InteractionRecord(
                        kind="hydrophobic",
                        res_type="LEU",
                        res_nr="844",
                        res_chain="A",
                        distance=3.6,
                        extra={"lig_atom_type": "C"},
                    ),
                ],
            )
        ],
    )
    inter_w = InteractionDiagram2DWidget()
    qtbot.addWidget(inter_w)
    try:
        assert inter_w.open_viewer_btn.objectName() == "inter_2d_btn_open"
        inter_w.set_interactions(lig, rep)
        svg_xml = inter_w.build_svg_xml()
        assert svg_xml.count("<svg") == 1
        assert "rgba(" not in svg_xml
        assert "Linked Ligand Atom" in svg_xml
        assert "Hydrophobic Pocket" in svg_xml
        assert "H-Bond (D → A)" in svg_xml
        assert "H-Bond · " in svg_xml
        idlg = inter_w.create_viewer_dialog()
        assert idlg is not None and idlg.has_svg()
        idlg.close()
        idlg.deleteLater()
    finally:
        inter_w.close()
        inter_w.deleteLater()

    # Verify parse_plip_xml captures lig_coord and lig_atom_type & coordinate-free anchor fallback works
    from carbondock.analysis.plip_models import parse_plip_xml

    plip_xml = tmp_path / "plip_coords.xml"
    plip_xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<report><plipversion>3.0.2</plipversion>"
        '<bindingsite id="1"><identifiers><hetid>LIG</hetid><chain>Z</chain><position>1</position></identifiers>'
        "<interactions><hydrogen_bonds><hydrogen_bond>"
        "<resnr>1046</resnr><restype>ASP</restype><reschain>A</reschain>"
        "<dist_d-a>2.80</dist_d-a><don_angle>169.0</don_angle><sidechain>False</sidechain>"
        "<protisdon>True</protisdon><acceptortype>O2</acceptortype>"
        "<ligcoo><x>1.25</x><y>2.50</y><z>-0.75</z></ligcoo>"
        "</hydrogen_bond></hydrogen_bonds>"
        "<halogen_bonds><halogen_bond>"
        "<resnr>1044</resnr><restype>ILE</restype><reschain>A</reschain>"
        "<dist>3.11</dist><donortype>F</donortype>"
        "<ligcoo><x>3.0</x><y>0.0</y><z>1.0</z></ligcoo>"
        "</halogen_bond></halogen_bonds></interactions></bindingsite></report>",
        encoding="utf-8",
    )
    parsed = parse_plip_xml(plip_xml)
    p_inters = parsed.all_interactions()
    assert p_inters[0].extra["lig_coord"] == (1.25, 2.5, -0.75)
    assert p_inters[0].extra["lig_atom_type"] == "O2"
    assert p_inters[1].extra["lig_atom_type"] == "F"

    from rdkit import Chem

    sample_mol = Chem.MolFromSmiles("CC(=O)Nc1ccc(F)cc1")
    _frag, c_px, _m2d = render_ligand_svg_with_coords(sample_mol, 360, 215)
    c_norm = {k: (v[0] / 360.0, v[1] / 215.0) for k, v in c_px.items()}
    fb_anchors = resolve_interaction_anchors(
        [
            InteractionRecord(kind="halogen", res_type="ILE", res_nr="1044", res_chain="A", distance=3.1),
            InteractionRecord(kind="hbond", res_type="ASP", res_nr="1046", res_chain="A", distance=2.8),
        ],
        sample_mol,
        c_norm,
    )
    assert fb_anchors["A:ILE1044:halogen"].atom_label == "F"
    assert fb_anchors["A:ASP1046:hbond"].atom_label in {"C=O", "NH", "O", "N"}

    # 2D Pocket Diagram viewer dialog
    rec_pdb = tmp_path / "rec_p.pdb"
    rec_pdb.write_text(
        "ATOM      1  CA  ALA A   1       1.000   0.000   0.000  1.00  0.00           C\n"
        "ATOM      2  CA  MET A   2       0.000   2.000   0.000  1.00  0.00           C\nEND\n",
        encoding="utf-8",
    )
    info = StructureInfo(rec_pdb)
    pocket_w = PocketDiagram2DWidget()
    qtbot.addWidget(pocket_w)
    try:
        assert pocket_w.open_viewer_btn.objectName() == "pocket_2d_btn_open"
        pocket_w.set_pocket_context(info, box=DockingBox(center=(0.0, 0.0, 0.0), size=(14.0, 14.0, 14.0)))
        pdlg = pocket_w.create_viewer_dialog()
        assert pdlg is not None and pdlg.has_svg()
        pdlg.close()
        pdlg.deleteLater()
    finally:
        pocket_w.close()
        pocket_w.deleteLater()

    # 2D Ligand Preview viewer dialog (subclass with Atom #, Bg toggle, Copy SMILES)
    prev_w = LigandPreviewWidget()
    qtbot.addWidget(prev_w)
    try:
        assert prev_w.open_btn.objectName() == "mol2d_btn_open"
        prev_w.set_ligand(lig)
        ldlg = prev_w.create_viewer_dialog()
        if ldlg is not None:
            assert ldlg.atom_nums_btn.objectName() == "mol2d_btn_atom_nums"
            assert ldlg.bg_btn.objectName() == "mol2d_btn_bg"
            assert ldlg.copy_smiles_btn.objectName() == "mol2d_btn_copy_smiles"
            assert ldlg.save_svg_btn.isEnabled()
            ldlg.close()
            ldlg.deleteLater()
    finally:
        prev_w.close()
        prev_w.deleteLater()
