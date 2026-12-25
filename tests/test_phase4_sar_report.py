"""Tests for Phase 4 pure-Python SAR SVG charts, offline HTML report, and CLI report subcommand."""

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


class TestPhase4SarAndReport(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
