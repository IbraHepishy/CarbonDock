"""Unit and offscreen GUI tests for Phase 2A (params, autopilot, ProLIF, evidence, 3Dmol.js)."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

from carbondock.analysis.evidence import build_compound_evidence
from carbondock.analysis.plip_models import BindingSiteProfile, InteractionRecord, PLIPReport
from carbondock.analysis.prolif_service import (
    PROLIF_TO_CANONICAL_KIND,
    build_report_from_prolif_records,
    reconcile_interactions,
)
from carbondock.core.autopilot import (
    evaluate_autopilot_plan,
    format_autopilot_summary,
    is_preset_unlocked,
)
from carbondock.core.citations import get_citation
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import INSTALLABLE_KEYS, build_install_plan
from carbondock.core.models import (
    DockingProgram,
    LigandDescriptors,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
    Receptor,
)
from carbondock.core.params import (
    PARAMETER_REGISTRY,
    ParameterTracker,
    validate_parameter_value,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import load_project, save_project
from carbondock.core.repro import generate_methods_paragraph


def _atom_line(rec: str, serial: int, name: str, res: str, ch: str, seq: int, x: float, y: float, z: float, elem: str) -> str:
    return (
        f"{rec:<6}{serial:>5d}  {name:<3} {res:>3} {ch}{seq:>4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2}  \n"
    )


class TestPhase2ACore(unittest.TestCase):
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

    def test_autopilot_rules_presets_and_protocol_validated_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Holo receptor with co-crystal ligand, active-site Zn, and truncated LYS near pocket (4 A)
            holo_pdb = root / "holo_metal_missing.pdb"
            holo_pdb.write_text(
                _atom_line("ATOM", 1, "N", "LYS", "A", 10, 4.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "LYS", "A", 10, 4.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "LYS", "A", 10, 5.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "LYS", "A", 10, 5.5, 0.0, 0.0, "O")
                + _atom_line("ATOM", 5, "CB", "LYS", "A", 10, 4.5, 1.2, 0.0, "C")
                + _atom_line("HETATM", 6, "ZN", "ZN", "A", 500, 2.0, 0.0, 0.0, "ZN")
                + _atom_line("HETATM", 7, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C")
                + "END\n",
                encoding="utf-8",
            )
            proj = Project(
                name="AutoHolo",
                location=root,
                target=Receptor(name="holo", source_path=holo_pdb),
                ligands=[
                    LigandItem(
                        id="lig_0001",
                        name="ChiralLig",
                        source_path=root / "c.smi",
                        format="smi",
                        descriptors=LigandDescriptors(unspecified_chiral_centers=2),
                    )
                ],
            )
            # Protocol-Validated locked without reference redock
            unlocked, reason = is_preset_unlocked("protocol_validated", proj)
            self.assertFalse(unlocked)
            self.assertIn("Redock", reason)

            plan = evaluate_autopilot_plan(proj, tools=ToolRegistry(), preset="protocol_validated")
            rule_ids = {d.rule_id for d in plan.decisions}
            self.assertIn("preset_locked_fallback", rule_ids)
            self.assertIn("cocrystal_hetero_box", rule_ids)
            self.assertIn("metal_review_required", rule_ids)
            self.assertIn("near_pocket_repair_review", rule_ids)
            self.assertIn("undefined_stereo_warning", rule_ids)
            self.assertEqual(plan.box_mode, "hetero")
            self.assertTrue(format_autopilot_summary(plan))

            # Unlock Protocol-Validated after redock <= 2.0 A
            ref_pdb = root / "ref.pdb"
            ref_pdb.write_text(_atom_line("HETATM", 1, "C1", "LIG", "A", 999, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
            proj.reference_ligand = ref_pdb
            proj.ligands[0].target_poses = [PoseResult(pose_id=1, affinity_kcal=-8.2, ref_rmsd=1.45)]
            unlocked_ok, ok_reason = is_preset_unlocked("protocol_validated", proj)
            self.assertTrue(unlocked_ok)
            self.assertIn("Unlocked", ok_reason)

            # Apo receptor with distal missing gap > 15 A
            apo_pdb = root / "apo_distal.pdb"
            apo_pdb.write_text(
                _atom_line("ATOM", 1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, "N")
                + _atom_line("ATOM", 2, "CA", "ALA", "A", 1, 0.5, 0.0, 0.0, "C")
                + _atom_line("ATOM", 3, "C", "ALA", "A", 1, 1.0, 0.0, 0.0, "C")
                + _atom_line("ATOM", 4, "O", "ALA", "A", 1, 1.5, 0.0, 0.0, "O")
                + "END\n",
                encoding="utf-8",
            )
            proj_apo = Project(name="AutoApo", location=root, target=Receptor(name="apo", source_path=apo_pdb))
            apo_plan = evaluate_autopilot_plan(proj_apo, tools=ToolRegistry(), preset="quick_screen")
            apo_rules = {d.rule_id for d in apo_plan.decisions}
            self.assertIn("apo_pocket_detection", apo_rules)
            self.assertEqual(apo_plan.parameter_updates["docking.exhaustiveness"], 4)

    def test_prolif_backend_reconciliation_installer_and_citations(self) -> None:
        self.assertIn("prolif", INSTALLABLE_KEYS)
        plan = build_install_plan("prolif")
        self.assertTrue(plan.supported)
        self.assertEqual(plan.method, "pip")
        self.assertIsNotNone(get_citation("prolif"))
        self.assertIsNotNone(get_citation("3dmol"))
        self.assertEqual(get_citation("3dmol.js").key, "3dmol")
        self.assertEqual(PROLIF_TO_CANONICAL_KIND["HBDonor"], "hbond")

        plip_rep = PLIPReport(
            ligand_id="lig_1",
            ligand_name="A1",
            receptor_name="rec",
            binding_sites=[
                BindingSiteProfile(
                    bsid="1",
                    ligand_name="A1",
                    ligand_type="SMALLMOLECULE",
                    chain="A",
                    position="1",
                    interactions=[
                        InteractionRecord(kind="hbond", res_type="ASP", res_nr="112", res_chain="A", distance=2.8),
                        InteractionRecord(kind="hydrophobic", res_type="PHE", res_nr="204", res_chain="A", distance=3.7),
                    ],
                )
            ],
        )
        prolif_rep = build_report_from_prolif_records(
            [
                {"residue": "ASP112.A", "interaction": "HBDonor", "distance": 2.9},
                {"residue": "TYR300.A", "interaction": "PiStacking", "distance": 4.2},
            ],
            ligand_id="lig_1",
            ligand_name="A1",
            receptor_name="rec",
        )
        rec = reconcile_interactions(plip_rep, prolif_rep)
        self.assertEqual(rec["agreed"], ["A:112:hbond"])
        self.assertEqual(rec["plip_only"], ["A:204:hydrophobic"])
        self.assertEqual(rec["prolif_only"], ["A:300:pi_stack"])
        self.assertAlmostEqual(rec["agreement_pct"], 33.3, places=1)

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

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_3dmol_offline_bundle_and_step8_viewer_evidence_wiring(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from carbondock.gui.main_window import _EnvironmentTab
        from carbondock.gui.results_tab import ResultsTab
        from carbondock.gui.viewer_3d import build_3dmol_html, get_3dmol_js_path

        js_path = get_3dmol_js_path()
        self.assertTrue(js_path.is_file())
        self.assertGreater(js_path.stat().st_size, 100_000)
        js_txt = js_path.read_text(encoding="utf-8")
        self.assertIn("$3Dmol", js_txt)

        html = build_3dmol_html(dark=True)
        self.assertIn("cdLoadScene", html)
        self.assertIn("cdHighlightInteraction", html)
        self.assertNotIn("https://3dmol.org", html)
        self.assertNotIn("cdnjs.cloudflare.com", html)

        # Embedded QWebEngineView HTML stays compact using external local 3Dmol-min.js
        html_ext = build_3dmol_html(dark=False, inline_js=False)
        self.assertIn('<script src="3Dmol-min.js"></script>', html_ext)
        self.assertLess(len(html_ext), 20_000)

        _app = QApplication.instance() or QApplication([])
        cfg = CarbonDockConfig()
        rt = ResultsTab(config=cfg)
        env = _EnvironmentTab(cfg, ToolRegistry.from_config(cfg))
        try:
            self.assertTrue(hasattr(rt, "viewer_3d"))
            self.assertTrue(hasattr(rt, "evidence_panel"))
            tab_labels = [rt.inner_tabs.tabText(i) for i in range(rt.inner_tabs.count())]
            self.assertTrue(any("3D View" in t for t in tab_labels))
            detail_labels = [rt.detail_tabs.tabText(i) for i in range(rt.detail_tabs.count())]
            self.assertTrue(any("Evidence" in t for t in detail_labels))
            self.assertFalse(rt.viewer_3d.isHidden())
            self.assertTrue(rt.toggle_3d_btn.isHidden())
            # Autopilot toggle hook shows/hides 3D viewer cleanly
            rt.set_3d_toggle_available(True)
            self.assertFalse(rt.toggle_3d_btn.isHidden())
            rt.set_3d_viewer_visible(False)
            self.assertTrue(rt.viewer_3d.isHidden())
            rt.set_3d_toggle_available(False)
            self.assertFalse(rt.viewer_3d.isHidden())
            self.assertNotIn("High-Confidence", rt.settings_panel.body_widget.findChildren(object).__repr__())

            plugin_names = [
                env.plugins_table.item(r, 1).text()
                for r in range(env.plugins_table.rowCount())
                if env.plugins_table.item(r, 1) is not None
            ]
            self.assertIn("prolif", plugin_names)

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                rec = root / "rec.pdb"
                rec.write_text(_atom_line("ATOM", 1, "CA", "ALA", "A", 1, 0.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
                pose_p = root / "pose1.pdb"
                pose_p.write_text(_atom_line("HETATM", 1, "C1", "LIG", "Z", 1, 1.0, 0.0, 0.0, "C") + "END\n", encoding="utf-8")
                proj = Project(
                    name="ViewerWire",
                    location=root,
                    selected_engines=[DockingProgram.VINA],
                    target=Receptor(name="rec", source_path=rec),
                )
                proj.add_ligand(
                    LigandItem(
                        id="lig_0001",
                        name="LigA",
                        source_path=pose_p,
                        format="pdb",
                        status=LigandStatus.COMPLETED,
                        descriptors=LigandDescriptors(mw=300.0, logp=2.0, qed=0.7),
                        target_poses=[PoseResult(pose_id=1, affinity_kcal=-8.4, pdb_path=pose_p, bond_order_preserved=True)],
                    )
                )
                rt.set_project(proj)
                self.assertIn("LigA", rt.evidence_panel.heading_lbl.text())
                self.assertEqual(len(rt.evidence_panel._cards), 6)
                self.assertIn("LigA", rt.viewer_3d._last_title)

                rt.apply_theme("dark")
                self.assertEqual(rt.viewer_3d._theme, "dark")
                self.assertEqual(rt.evidence_panel._theme, "dark")
        finally:
            rt.close()
            env.close()

    @unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "PySide6 not installed")
    def test_webengine_abi_import_error_falls_back_cleanly(self) -> None:
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication
        import carbondock.gui.viewer_3d as v3d

        _app = QApplication.instance() or QApplication([])
        orig_probed, orig_cls, orig_err = v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR
        try:
            v3d._WEBENGINE_PROBED = False
            v3d._WEBENGINE_CLS = None
            v3d._WEBENGINE_ERROR = ""
            with patch.dict("os.environ", {"QT_QPA_PLATFORM": "xcb"}), \
                 patch("builtins.__import__", side_effect=ImportError("/lib/x86_64-linux-gnu/libQt6Positioning.so.6: undefined symbol")):
                self.assertFalse(v3d.has_webengine())
            self.assertIn("libQt6Positioning", v3d.get_webengine_error())

            # Widget initializes cleanly onto fallback card without raising
            w = v3d.Embedded3DViewerWidget()
            try:
                self.assertIsNone(w.web_view)
                self.assertIsNotNone(w.fallback_card)
                self.assertTrue(hasattr(w, "browser_btn"))
            finally:
                w.close()
        finally:
            v3d._WEBENGINE_PROBED, v3d._WEBENGINE_CLS, v3d._WEBENGINE_ERROR = orig_probed, orig_cls, orig_err

        # build_3dmol_html embeds initial_payload cleanly for offline browser viewing
        html = v3d.build_3dmol_html(dark=False, initial_payload={"title": "TestScene", "pose": {"data": "END", "fmt": "pdb"}})
        self.assertIn('"TestScene"', html)
        self.assertNotIn("https://3dmol.org", html)

        # Installer plan for PySide6-WebEngine is supported (conda qt6-webengine in Conda, else pip)
        we_plan = build_install_plan("PySide6-WebEngine")
        self.assertTrue(we_plan.supported)
        self.assertIn("PySide6-WebEngine", INSTALLABLE_KEYS)


if __name__ == "__main__":
    unittest.main()
