"""Tests for SAR SVG charts, standalone HTML reports, and multi-sheet Excel exports."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.plip_models import parse_plip_xml
from carbondock.analysis.sar_charts import (
    export_sar_chart_svg,
    extract_sar_records,
    render_descriptor_distribution_svg,
    render_efficiency_scatter_svg,
    render_engine_correlation_svg,
    render_hotspot_bar_svg,
)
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
from carbondock.core.project_io import save_project
import contextlib
import importlib.util
import io
import json
import os
import sys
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

REPO_ROOT = Path(__file__).resolve().parents[1]

_SAMPLE_PLIP_XML = """\
<?xml version='1.0' encoding='ASCII'?>
<report>
  <plipversion>3.0.2</plipversion>
  <bindingsite id="LIG:Z:1">
    <identifiers><hetid>LIG</hetid><chain>Z</chain><position>1</position></identifiers>
    <interactions>
      <hydrogen_bonds>
        <hydrogen_bond>
          <restype>ASP</restype><resnr>112</resnr><reschain>A</reschain>
          <dist_d-a>2.8</dist_d-a><don_angle>160.0</don_angle><sidechain>True</sidechain>
        </hydrogen_bond>
      </hydrogen_bonds>
      <hydrophobic_interactions>
        <hydrophobic_interaction>
          <restype>PHE</restype><resnr>204</resnr><reschain>A</reschain><dist>3.6</dist>
        </hydrophobic_interaction>
      </hydrophobic_interactions>
    </interactions>
  </bindingsite>
</report>
"""

def _build_consensus_project(root: Path) -> Project:
    proj = Project(
        name="Phase4_Test",
        location=root,
        selected_engines=[DockingProgram.VINA, DockingProgram.GNINA],
        consensus_method="ecr",
        target=Receptor(
            name="4uwh",
            source_path=root / "4uwh.pdb",
            selected_chains=["A"],
            keep_waters=True,
            water_distance_cutoff=4.5,
        ),
    )
    items = [
        ("lig_0001", "HitA", "CC(=O)Oc1ccccc1C(=O)O", -9.2, -9.0, 0.88, 7.65, 6.732, -0.42, 320.0, 2.2, 0.72, 0.35, [], 0.9),
        ("lig_0002", "HitB", "Cn1cnc2n(C)c(=O)n(C)c(=O)c12", -7.5, -7.8, 0.64, 6.51, 4.166, -0.18, 280.0, 1.4, 0.61, 0.25, [], 1.5),
        ("lig_0003", "AlertC", "O=C1NC(=S)S/C1=C/c1ccccc1", -6.1, -5.9, 0.31, 5.10, 1.581, 0.15, 221.0, 2.9, 0.48, 0.10, ["rhodanine"], 3.1),
    ]
    for lid, name, smi, v_aff, g_aff, cnn_s, cnn_a, cnn_vs, intra, mw, logp, qed, fsp3, pains, prmsd in items:
        p_v = PoseResult(pose_id=1, affinity_kcal=v_aff, estimated_ki=150.0, ki_unit="nM", engine="AutoDock Vina")
        p_g = PoseResult(
            pose_id=1, affinity_kcal=g_aff, estimated_ki=180.0, ki_unit="nM",
            cnn_score=cnn_s, cnn_affinity=cnn_a, cnn_vs=cnn_vs, intramol_kcal=intra, engine="GNINA",
        )
        proj.add_ligand(
            LigandItem(
                id=lid, name=name, source_path=root / f"{name}.smi", format="smi", smiles=smi,
                status=LigandStatus.COMPLETED,
                descriptors=LigandDescriptors(
                    heavy_atoms=20, mw=mw, logp=logp, tpsa=65.0, qed=qed, fsp3=fsp3,
                    pains_alerts=pains, tanimoto_ref=0.55,
                ),
                target_poses=[p_v],
                engine_poses={"AutoDock Vina": [p_v], "GNINA": [p_g]},
                engine_statuses={"AutoDock Vina": "completed", "GNINA": "completed"},
                consensus_metrics={"pose_agreement_rmsd": prmsd, "high_confidence": prmsd <= 2.0},
            )
        )
    return proj

class TestReportsAndExports(unittest.TestCase):
    def test_sar_svg_charts_light_and_dark_valid_xml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_file = root / "report.xml"
            xml_file.write_text(_SAMPLE_PLIP_XML, encoding="utf-8")
            rep = parse_plip_xml(xml_file, ligand_id="lig_0001", ligand_name="HitA", receptor_name="4uwh", pose_id=1)
            proj = _build_consensus_project(root)
            recs = extract_sar_records(proj, [rep])
            self.assertEqual(len(recs), 3)
            self.assertAlmostEqual(recs[0]["cnn_vs"], 6.732, places=3)

            for theme in ("light", "dark"):
                s_eff = render_efficiency_scatter_svg(recs, x_key="logp", y_key="pki", theme=theme)
                s_corr = render_engine_correlation_svg(recs, theme=theme)
                s_dist = render_descriptor_distribution_svg(recs, theme=theme)
                s_hot = render_hotspot_bar_svg([rep], theme=theme)
                for svg in (s_eff, s_corr, s_dist, s_hot):
                    parsed = ET.fromstring(svg)
                    self.assertTrue(parsed.tag.endswith("svg"))
                self.assertIn("LLE=", s_eff)
                self.assertIn("r =", s_corr)
                self.assertIn("ASP112_A", s_hot)

            # Empty states remain valid XML SVGs
            self.assertTrue(ET.fromstring(render_efficiency_scatter_svg([])).tag.endswith("svg"))
            self.assertTrue(ET.fromstring(render_hotspot_bar_svg([])).tag.endswith("svg"))

            out_svg = export_sar_chart_svg(s_eff, root / "eff.svg")
            self.assertTrue(out_svg.is_file())

    def test_html_report_self_contained_and_cli_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = _build_consensus_project(root)
            xml_path = proj.ligand_results_dir("lig_0001") / "plip" / "pose_01" / "report.xml"
            xml_path.parent.mkdir(parents=True, exist_ok=True)
            xml_path.write_text(_SAMPLE_PLIP_XML, encoding="utf-8")
            rep = parse_plip_xml(xml_path, ligand_id="lig_0001", ligand_name="HitA", receptor_name="4uwh", pose_id=1)

            html_path = export_html_report(proj, root / "report.html", reports=[rep])
            self.assertTrue(html_path.is_file())
            txt = html_path.read_text(encoding="utf-8")
            # Zero external CDN dependencies
            self.assertNotIn('<script src="http', txt)
            self.assertNotIn('<link href="http', txt)
            self.assertIn("Phase4_Test", txt)
            self.assertIn("CNN_VS", txt)
            self.assertIn("6.732", txt)
            self.assertIn("GNINA", txt)
            self.assertIn("<svg", txt)
            self.assertIn("Citations", txt)
            self.assertIn("toggleTheme()", txt)

            # CLI report subcommand
            manifest = save_project(proj)
            cli_out = root / "cli_report.html"
            rc = cli_main(["report", str(manifest), "--out", str(cli_out)])
            self.assertEqual(rc, 0)
            self.assertTrue(cli_out.is_file())
            self.assertIn("HitA", cli_out.read_text(encoding="utf-8"))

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

if __name__ == "__main__":
    unittest.main()
