"""Phase 4 tests: experimental bioactivity import, eLE/eLLE, R-groups, activity cliffs, Pareto MPO, exports, CLI & GUI."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import zipfile

import pytest

from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.medchem_sar import (
    compute_activity_cliffs,
    compute_experimental_efficiency,
    compute_pareto_mpo,
    compute_rgroup_decomposition,
    convert_activity_to_pactivity,
    import_experimental_assays,
)
from carbondock.analysis.plip_export import export_series_xlsx
from carbondock.analysis.sar_charts import extract_sar_records
from carbondock.cli import main as cli_main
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


def _build_quinazoline_project(tmp_path: Path) -> Project:
    rec = tmp_path / "rec.pdb"
    rec.write_text("ATOM      1  CA  LEU A 718       0.000   0.000   0.000  1.00  0.00           C\nEND\n", encoding="utf-8")
    pose_pdb = tmp_path / "pose.pdb"
    pose_pdb.write_text("HETATM    1  C1  LIG Z   1       1.000   0.000   0.000  1.00  0.00           C\nEND\n", encoding="utf-8")

    proj = Project(
        name="Phase4SAR",
        location=tmp_path,
        selected_engines=[DockingProgram.VINA],
        target=Receptor(name="EGFR", source_path=rec),
    )
    create_project_dirs(proj)

    series = [
        ("lig_1", "Core-H", "Nc1ncnc2ccccc12", "IKAAAAAA-BBBBBB-N", 11, 145.2, 1.5, 51.6, -7.2, 0.62, 2.0),
        ("lig_2", "Core-F", "Fc1ccc(Nc2ncnc3ccccc23)cc1", "IKCCCCCC-DDDDDD-N", 18, 239.3, 2.9, 37.8, -9.1, 0.78, 3.0),
        ("lig_3", "Core-Cl", "Clc1ccc(Nc2ncnc3ccccc23)cc1", "IKEEEEEE-FFFFFF-N", 18, 255.7, 3.4, 37.8, -8.8, 0.74, 4.5),
        ("lig_4", "Core-OMe", "COc1ccc(Nc2ncnc3ccccc23)cc1", "IKGGGGGG-HHHHHH-N", 19, 251.3, 2.7, 47.0, -8.2, 0.81, 1.8),
    ]
    for lid, name, smi, ik, ha, mw, logp, tpsa, aff, qed, strain in series:
        proj.add_ligand(
            LigandItem(
                id=lid,
                name=name,
                source_path=pose_pdb,
                format="pdb",
                smiles=smi,
                standardized_smiles=smi,
                inchikey=ik,
                status=LigandStatus.COMPLETED,
                descriptors=LigandDescriptors(heavy_atoms=ha, mw=mw, logp=logp, tpsa=tpsa, qed=qed, fsp3=0.15),
                target_poses=[
                    PoseResult(
                        pose_id=1,
                        affinity_kcal=aff,
                        pdb_path=pose_pdb,
                        bond_order_preserved=True,
                        audit={"conformational_strain": {"strain_kcal": strain}},
                    )
                ],
            )
        )
    save_project(proj)
    return proj


@pytest.mark.unit
def test_activity_unit_conversions_and_efficiency() -> None:
    assert convert_activity_to_pactivity(10.0, "nM", "IC50") == pytest.approx(8.0, abs=1e-4)
    assert convert_activity_to_pactivity(1.0, "uM", "Ki") == pytest.approx(6.0, abs=1e-4)
    assert convert_activity_to_pactivity(1.0, "µM", "Kd") == pytest.approx(6.0, abs=1e-4)
    assert convert_activity_to_pactivity(0.001, "mM", "EC50") == pytest.approx(6.0, abs=1e-4)
    assert convert_activity_to_pactivity(1e-9, "M", "Ki") == pytest.approx(9.0, abs=1e-4)
    assert convert_activity_to_pactivity(7.45, "pIC50", "pIC50") == pytest.approx(7.45, abs=1e-4)
    assert convert_activity_to_pactivity(0.0, "nM", "IC50") is None
    assert convert_activity_to_pactivity(-5.0, "uM", "IC50") is None
    assert convert_activity_to_pactivity(5.0, "mg/L", "IC50") is None

    eff = compute_experimental_efficiency(
        8.0,
        LigandDescriptors(heavy_atoms=20, mw=400.0, logp=3.0, tpsa=80.0),
    )
    assert eff["e_le"] == pytest.approx(1.37 * 8.0 / 20.0, abs=1e-3)
    assert eff["e_lle"] == pytest.approx(5.0, abs=1e-3)
    assert eff["e_bei"] == pytest.approx(20.0, abs=1e-2)
    assert eff["e_sei"] == pytest.approx(10.0, abs=1e-2)


@pytest.mark.unit
def test_assay_import_matching_persistence_evidence_and_exports(tmp_path: Path) -> None:
    proj = _build_quinazoline_project(tmp_path)

    # No Experimental SAR sheet before import
    xlsx_before = export_series_xlsx(proj, [], tmp_path / "before.xlsx")
    with zipfile.ZipFile(xlsx_before) as zf:
        assert "Experimental SAR" not in zf.read("xl/workbook.xml").decode("utf-8")

    # CSV mixing match by ID, Name, InChIKey (14-char block), SMILES, plus censored ">10000" and unmatched row
    csv_path = tmp_path / "assays.csv"
    csv_path.write_text(
        "ligand_id,name,inchikey,smiles,assay_type,value,unit,assay_id,source\n"
        "lig_1,,,,IC50,>10000,nM,A1,Lab\n"
        ",Core-F,,,IC50,10,nM,A1,Lab\n"
        ",,IKEEEEEE-XXXXXX-N,,IC50,250,nM,A1,Lab\n"
        ",,,COc1ccc(Nc2ncnc3ccccc23)cc1,IC50,100,nM,A1,Lab\n"
        "lig_missing,Nope,,,IC50,50,nM,A1,Lab\n",
        encoding="utf-8",
    )
    summary = import_experimental_assays(proj, csv_path)
    assert summary["matched"] == 4
    assert summary["unmatched"] == 1
    assert summary["skipped"] == 0
    assert summary["assay_types"] == ["IC50"]

    assert proj.get_ligand("lig_1").experimental_assay["censored"] is True
    assert proj.get_ligand("lig_1").experimental_assay["p_activity"] == pytest.approx(5.0, abs=1e-3)
    assert proj.get_ligand("lig_2").experimental_assay["p_activity"] == pytest.approx(8.0, abs=1e-3)
    assert proj.get_ligand("lig_3").experimental_assay["p_activity"] == pytest.approx(6.6021, abs=1e-3)
    assert proj.get_ligand("lig_4").experimental_assay["p_activity"] == pytest.approx(7.0, abs=1e-3)

    save_project(proj)
    reloaded = load_project(proj.manifest_path)
    assert reloaded.get_ligand("lig_2").experimental_assay["e_lle"] == pytest.approx(5.1, abs=1e-3)
    assert "Experimental bioactivity data" in generate_methods_paragraph(reloaded)

    # Evidence Dimension 6 (exact = consistent, censored = review)
    ev_exact = build_compound_evidence(reloaded.get_ligand("lig_2"), project=reloaded)
    d6_exact = next(d for d in ev_exact.dimensions if d.key == "experimental_sar")
    assert d6_exact.status == "consistent"
    assert any("eLE (Experimental)" in s for s in d6_exact.details)

    ev_cens = build_compound_evidence(reloaded.get_ligand("lig_1"), project=reloaded)
    d6_cens = next(d for d in ev_cens.dimensions if d.key == "experimental_sar")
    assert d6_cens.status == "review"

    # SAR chart records include experimental fields
    recs = extract_sar_records(reloaded, [])
    rec_f = next(r for r in recs if r["id"] == "lig_2")
    assert rec_f["p_activity"] == pytest.approx(8.0, abs=1e-3)
    assert rec_f["e_lle"] == pytest.approx(5.1, abs=1e-3)

    # Conditional XLSX sheet & HTML section
    xlsx_after = export_series_xlsx(reloaded, [], tmp_path / "after.xlsx")
    with zipfile.ZipFile(xlsx_after) as zf:
        assert "Experimental SAR" in zf.read("xl/workbook.xml").decode("utf-8")

    html_out = export_html_report(reloaded, tmp_path / "report.html", reports=[])
    assert "Experimental Bioactivity &amp; Pareto MPO" in html_out.read_text(encoding="utf-8")


@pytest.mark.unit
def test_rgroup_cliffs_and_pareto_mpo(tmp_path: Path) -> None:
    proj = _build_quinazoline_project(tmp_path)

    # Computational fallback before assays imported
    cliffs_comp = compute_activity_cliffs(proj.ligands, min_tanimoto=0.4)
    assert cliffs_comp["metric_basis"] == "computational"
    assert len(cliffs_comp["pairs"]) >= 1

    # Import assays so experimental basis activates
    csv_path = tmp_path / "exp.tsv"
    csv_path.write_text(
        "ligand_id\tic50_nm\n"
        "lig_1\t>10000\n"
        "lig_2\t10\n"
        "lig_3\t500\n"
        "lig_4\t100\n",
        encoding="utf-8",
    )
    import_experimental_assays(proj, csv_path)

    # Experimental cliffs (Core-F vs Core-Cl share high Tc and ΔpActivity ~ 1.7 > 1.0)
    cliffs_exp = compute_activity_cliffs(proj.ligands, min_tanimoto=0.5, exact_only=True)
    assert cliffs_exp["metric_basis"] == "experimental"
    assert all(p["ligand_a_id"] != "lig_1" and p["ligand_b_id"] != "lig_1" for p in cliffs_exp["pairs"])
    assert any(p["is_cliff"] for p in cliffs_exp["pairs"])

    # Pareto MPO excludes censored lig_1 and ranks Core-F & Core-OMe on front 1
    pareto = compute_pareto_mpo(proj.ligands)
    assert all(r["ligand_id"] != "lig_1" for r in pareto)
    assert all(r["potency_basis"] == "experimental" for r in pareto)
    f1_ids = {r["ligand_id"] for r in pareto if r["pareto_optimal"]}
    assert "lig_2" in f1_ids

    # R-group decomposition (both auto-MCS and explicit core SMARTS)
    rg_auto = compute_rgroup_decomposition(proj.ligands)
    assert rg_auto["matched_count"] >= 3
    assert len(rg_auto["rgroup_labels"]) >= 1

    rg_explicit = compute_rgroup_decomposition(proj.ligands[1:], core_smarts="c1ccc(Nc2ncnc3ccccc23)cc1")
    assert rg_explicit["matched_count"] == 3
    assert len(rg_explicit["rgroup_labels"]) >= 1


@pytest.mark.unit
def test_cli_import_assays_and_sar(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    proj = _build_quinazoline_project(tmp_path)
    csv_path = tmp_path / "cli_assays.csv"
    csv_path.write_text(
        "ligand_id,pIC50\n"
        "lig_2,8.1\n"
        "lig_3,6.4\n"
        "lig_4,7.2\n",
        encoding="utf-8",
    )
    with patch("carbondock.core.logging_setup.configure_terminal_logging"):
        assert cli_main(["import-assays", str(proj.manifest_path), str(csv_path)]) == 0
    assert "matched=3" in capsys.readouterr().out

    with patch("carbondock.core.logging_setup.configure_terminal_logging"):
        assert cli_main(["sar", str(proj.manifest_path), "--min-tanimoto", "0.4"]) == 0
    out = capsys.readouterr().out
    assert "Pareto MPO" in out and "Activity Cliffs" in out and "R-Group Series" in out


@pytest.mark.unit
def test_manual_assay_edit_export_and_sar_parameter_controls(tmp_path: Path) -> None:
    import csv
    from carbondock.analysis.medchem_sar import export_experimental_assays_csv, set_ligand_experimental_assay

    proj = _build_quinazoline_project(tmp_path)
    lig_f = proj.get_ligand("lig_2")
    lig_cl = proj.get_ligand("lig_3")
    assert lig_f is not None and lig_cl is not None

    rec = set_ligand_experimental_assay(lig_f, assay_type="IC50", value="10", unit="nM", source="Manual Lab")
    assert rec is not None and rec["p_activity"] == pytest.approx(8.0, abs=1e-3)
    assert rec["basis"] == "experimental"
    set_ligand_experimental_assay(lig_cl, assay_type="Ki", value=">500", unit="nM")
    assert lig_cl.experimental_assay["censored"] is True

    with pytest.raises(ValueError):
        set_ligand_experimental_assay(lig_f, assay_type="IC50", value="-5", unit="nM")

    csv_out = export_experimental_assays_csv(proj, tmp_path / "exp_out.csv")
    with open(csv_out, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert {r["ligand_id"] for r in rows} == {"lig_2", "lig_3"}

    # Clearing removes record
    assert set_ligand_experimental_assay(lig_cl, assay_type="Ki", value="") is None
    assert lig_cl.experimental_assay == {}

    # Custom cliff & pareto parameter overrides
    cliffs = compute_activity_cliffs(proj.ligands, min_tanimoto=0.5, cliff_tanimoto=0.55, cliff_delta=0.2)
    assert cliffs["cliff_threshold"] == pytest.approx(0.2)
    pareto_no_qed = compute_pareto_mpo(proj.ligands, include_qed=False, include_geometry=True, force_basis="computational")
    assert pareto_no_qed and all(r["potency_basis"] == "computational" for r in pareto_no_qed)


@pytest.mark.unit
def test_sar_svg_charts_have_legends_guidance_and_valid_xml(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET
    from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
    from carbondock.analysis.sar_charts import (
        extract_sar_records,
        render_descriptor_distribution_svg,
        render_efficiency_scatter_svg,
        render_engine_correlation_svg,
        render_hotspot_bar_svg,
    )

    proj = _build_quinazoline_project(tmp_path)
    proj.ligands[0].name = "Erlotinib_Renamed"
    proj.ligands[0].engine_poses = {
        "AutoDock Vina": proj.ligands[0].target_poses,
        "Smina": proj.ligands[0].target_poses,
    }
    proj.ligands[1].engine_poses = {
        "AutoDock Vina": proj.ligands[1].target_poses,
        "Smina": proj.ligands[1].target_poses,
    }
    rep = PLIPReport(
        ligand_id=proj.ligands[0].id,
        ligand_name="Erlotinib_Renamed",
        receptor_name="4ASD",
        pose_id=1,
        binding_sites=[
            BindingSiteProfile(
                bsid="UNL:A:1",
                ligand_name="Erlotinib_Renamed",
                ligand_type="SMALLMOLECULE",
                chain="A",
                position="1",
                interactions=[
                    InteractionRecord(
                        kind="hbond",
                        res_type="CYS",
                        res_nr="919",
                        res_chain="A",
                        distance=2.9,
                        angle=160.0,
                    )
                ],
            )
        ],
    )
    recs = extract_sar_records(proj, [rep])

    svgs = {
        "eff": render_efficiency_scatter_svg(recs, x_key="logp", y_key="pki"),
        "corr": render_engine_correlation_svg(recs, engine_x="AutoDock Vina", engine_y="Smina"),
        "bar": render_engine_correlation_svg(
            [{**r, "engine_affinities": {"AutoDock Vina": r["affinity_kcal"]}} for r in recs]
        ),
        "dist": render_descriptor_distribution_svg(recs),
        "hot": render_hotspot_bar_svg([rep]),
    }
    for key, xml_str in svgs.items():
        assert "rgba(" not in xml_str, f"{key} contains rgba("
        ET.fromstring(xml_str)
        assert "Good" in xml_str, f"{key} missing Good vs Caution guide"
    assert "Sweet Spot" in svgs["eff"] and "Pose Agree" in svgs["eff"]
    assert "Linear fit" in svgs["corr"] and "Caution:" in svgs["corr"]
    assert "Top 3" in svgs["bar"] and "Erlotinib_Renamed" in svgs["bar"]
    assert "Green zone = favorable" in svgs["dist"]
    assert "H-Bond" in svgs["hot"] and "conserved binding-site anchor" in svgs["hot"]


@pytest.mark.unit
def test_admet_config_roundtrip_and_predict_settings(tmp_path: Path) -> None:
    """Verify ADMETConfig JSON round-trip and predict_admet_for_project honors backend, cache & cutoffs."""
    from carbondock.analysis.admet_service import predict_admet_for_project
    from carbondock.core.config import ADMETConfig, CarbonDockConfig
    from carbondock.core.models import LigandItem, Project
    from carbondock.core.project_io import create_project_dirs

    cfg = CarbonDockConfig(
        admet=ADMETConfig(
            backend="rdkit",
            use_cache=False,
            timeout_s=120,
            high_risk_cutoff=0.40,
            low_solubility_cutoff=-2.0,
        )
    )
    loaded = CarbonDockConfig.from_dict(cfg.to_dict())
    assert loaded.admet == cfg.admet

    proj = Project(name="ADMETSettingsTest", location=tmp_path)
    create_project_dirs(proj)
    lig = LigandItem(
        id="lig_1",
        name="Aspirin",
        source_path=tmp_path / "l1.sdf",
        format="sdf",
        smiles="CC(=O)Oc1ccccc1C(=O)O",
    )
    proj.add_ligand(lig)

    results = predict_admet_for_project(proj, config=loaded, save=False)
    assert "lig_1" in results
    prof = results["lig_1"]
    assert prof["basis"] == "rdkit_empirical"
    assert prof.get("custom_thresholds") == {
        "high_risk": 0.4,
        "caution": 0.2,
        "low_solubility": -2.0,
    }
