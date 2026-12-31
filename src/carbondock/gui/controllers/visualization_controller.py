"""Controller for PLIP analysis, PyMOL script generation/launching, and redock RMSD alignment."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.plip_service import PLIPService
from carbondock.analysis.pymol_bridge import (
    generate_box_preview_pml,
    generate_consensus_pymol_script,
    generate_redock_pymol_script,
    generate_results_pml,
    launch_pymol,
)
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.filters import annotate_tanimoto_vs_reference
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import BoxMode, LigandItem, PoseResult, Project
from carbondock.core.project_io import save_project
from carbondock.gui.controllers.workers import FunctionWorker

if TYPE_CHECKING:
    from carbondock.gui.main_window import MainWindow


class VisualizationController:
    """Coordinates PLIP/ProLIF jobs, PyMOL launchers, and redocking reference RMSD workflows."""

    def __init__(self, mw: MainWindow) -> None:
        self._mw = mw

    def run_plip_single(self, ligand: LigandItem, pose_id: int) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            return
        pool = list(ligand.target_poses)
        for e_poses in ligand.engine_poses.values():
            pool.extend(e_poses)
        pose = next((p for p in pool if p.pose_id == pose_id), None)
        if pose is None or pose.pdb_path is None:
            QMessageBox.warning(mw, "Pose Missing", "Selected pose has no PDB file for PLIP analysis.")
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        rec_name = proj.target.name
        pose_pdb = pose.pdb_path
        pose_sdf = pose.sdf_path
        out_dir = proj.ligand_results_dir(ligand.id) / "plip" / f"pose_{pose.pose_id:02d}"
        plip_cfg = mw.config.plip
        tools = mw.tools
        cancel_event = mw._cancel_event
        mw.results_tab.set_plip_running(True, f"Running PLIP for {ligand.id} ({ligand.name}) pose {pose.pose_id}...")

        def _task() -> PLIPReport:
            svc = PLIPService(config=plip_cfg, tools=tools, cancel_event=cancel_event)
            rep = svc.analyze_pose(
                receptor_pdb=rec_pdb,
                ligand_pose_path=pose_pdb,
                output_dir=out_dir,
                ligand_id=ligand.id,
                ligand_name=ligand.name,
                receptor_name=rec_name,
                pose_id=pose.pose_id,
                project=proj,
                ligand_sdf_path=pose_sdf,
            )
            pose.plip_report_path = rep.xml_path
            ligand.plip_summary = rep.total_counts()
            save_project(proj)
            return rep

        def _done(rep: PLIPReport) -> None:
            mw.results_tab.set_plip_running(False)
            mw.results_tab.register_plip_report(rep)
            mw.activity_log.append_log("success", f"PLIP complete for {ligand.id} pose {pose_id}.")

        mw._submit_worker(FunctionWorker(f"plip:{ligand.id}:{pose_id}", _task), on_finished=_done)

    def run_plip_batch(self, top_k_poses: int) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            return
        plip_cfg = mw.config.plip
        tools = mw.tools
        cancel_event = mw._cancel_event
        max_workers = mw.config.batch.max_parallel_ligands
        mw.results_tab.set_plip_running(True, f"Running batch PLIP (top {top_k_poses} pose(s) each)...")

        def _task() -> list[PLIPReport]:
            svc = PLIPService(config=plip_cfg, tools=tools, cancel_event=cancel_event)
            reps = svc.analyze_batch(
                proj,
                top_n_ligands=None,
                top_k_poses=top_k_poses,
                max_workers=max_workers,
            )
            save_project(proj)
            return reps

        def _done(reps: list[PLIPReport]) -> None:
            mw.results_tab.set_plip_running(False)
            for rep in reps:
                mw.results_tab.register_plip_report(rep)
            mw.activity_log.append_log("success", f"Batch PLIP finished: {len(reps)} report(s).")

        mw._submit_worker(FunctionWorker("plip_batch", _task), on_finished=_done)

    def run_prolif_single(self, ligand: LigandItem, pose_id: int) -> None:
        from carbondock.analysis.prolif_service import analyze_pose_prolif, has_prolif

        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            return
        if not has_prolif():
            msg = QMessageBox(mw)
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setWindowTitle("ProLIF Plugin Not Installed")
            msg.setText(
                "Optional ProLIF interaction fingerprinting requires prolif + MDAnalysis.\n"
                "Install it from Environment -> Plugins now?"
            )
            install_btn = msg.addButton("Install Now...", QMessageBox.ButtonRole.AcceptRole)
            msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()
            if msg.clickedButton() is install_btn:
                mw._install_component_interactive("prolif")
            return

        pool = list(ligand.target_poses)
        for e_poses in ligand.engine_poses.values():
            pool.extend(e_poses)
        pose = next((p for p in pool if p.pose_id == pose_id), None)
        if pose is None or (pose.sdf_path is None and pose.pdb_path is None):
            QMessageBox.warning(mw, "Pose Missing", "Selected pose has no SDF/PDB file for ProLIF analysis.")
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        rec_name = proj.target.name
        pose_pdb = pose.pdb_path or pose.sdf_path
        pose_sdf = pose.sdf_path
        assert pose_pdb is not None
        mw.results_tab.set_plip_running(True, f"Running ProLIF for {ligand.id} ({ligand.name}) pose {pose.pose_id}...")

        prolif_preset = str(
            mw.results_tab.prolif_preset_combo.currentData()
            if hasattr(mw.results_tab, "prolif_preset_combo")
            else mw.config.prolif.interaction_preset
        )
        prolif_vicinity = float(
            mw.results_tab.prolif_vicinity_spin.value()
            if hasattr(mw.results_tab, "prolif_vicinity_spin")
            else mw.config.prolif.vicinity_cutoff
        )
        prolif_count = bool(mw.config.prolif.count)
        prolif_imp_h = bool(mw.config.prolif.implicit_hydrogens)

        def _task() -> PLIPReport:
            rep = analyze_pose_prolif(
                rec_pdb,
                pose_pdb,
                ligand_sdf_path=pose_sdf,
                ligand_id=ligand.id,
                ligand_name=ligand.name,
                receptor_name=rec_name,
                pose_id=pose.pose_id,
                interaction_preset=prolif_preset,
                vicinity_cutoff=prolif_vicinity,
                count=prolif_count,
                implicit_hydrogens=prolif_imp_h,
            )
            pose.prolif_summary = rep.total_counts()
            proj.record_tool("prolif")
            save_project(proj)
            return rep

        def _done(rep: PLIPReport) -> None:
            mw.results_tab.set_plip_running(False)
            recon = mw.results_tab.register_prolif_report(rep)
            if recon is not None:
                save_project(proj)
                mw.activity_log.append_log(
                    "success",
                    f"ProLIF complete for {ligand.id} pose {pose_id} "
                    f"(PLIP/ProLIF agreement: {recon.get('agreement_pct', 0.0):.1f}%).",
                    source="PLIP / ProLIF",
                )
            else:
                mw.activity_log.append_log(
                    "success",
                    f"ProLIF complete for {ligand.id} pose {pose_id}.",
                    source="PLIP / ProLIF",
                )

        mw._submit_worker(FunctionWorker(f"prolif:{ligand.id}:{pose_id}", _task), on_finished=_done)

    def run_admet_batch(self) -> None:
        from carbondock.analysis.admet_service import has_admet_ai, predict_admet_for_project

        mw = self._mw
        proj = mw.project
        if proj is None or not proj.ligands:
            QMessageBox.warning(mw, "No Ligands", "Load a project with ligands before running ADMET.")
            return
        cfg = mw.config
        admet_cfg = cfg.admet
        requested_backend = str(
            (
                mw.results_tab.admet_backend_combo.currentData()
                if hasattr(mw.results_tab, "admet_backend_combo")
                else None
            )
            or admet_cfg.backend
            or "auto"
        ).strip().lower()
        ml_installed = has_admet_ai(cfg)
        if requested_backend == "admet-ai" and not ml_installed:
            QMessageBox.warning(
                mw,
                "ADMET-AI Not Installed",
                "ADMET-AI is selected in Settings → ADMET, but the optional plugin is not installed.\n\n"
                "Install it via Environment → Plugins or switch the backend to Auto / RDKit Empirical.",
            )
            return
        use_ml = (requested_backend != "rdkit") and ml_installed
        cancel_event = mw._cancel_event
        mw.results_tab.set_admet_running(
            True,
            "ADMET-AI: Running…" if use_ml else "ADMET (RDKit): Running…",
        )

        def _task() -> dict[str, dict]:
            return predict_admet_for_project(
                proj,
                config=cfg,
                backend=requested_backend,
                use_cache=admet_cfg.use_cache,
                timeout_sec=float(admet_cfg.timeout_s),
                high_risk_cutoff=admet_cfg.high_risk_cutoff,
                low_sol_cutoff=admet_cfg.low_solubility_cutoff,
                cancel_event=cancel_event,
                save=True,
            )

        def _done(results: dict[str, dict]) -> None:
            mw.results_tab.set_admet_running(False)
            mw.results_tab.refresh_ranking(
                select_ligand_id=mw.results_tab._current_ligand.id if mw.results_tab._current_ligand else None,
                recompute_rmsd=False,
            )
            if use_ml:
                mw.activity_log.append_log(
                    "success",
                    f"ADMET-AI (ML) predictions complete for {len(results)}/{len(proj.ligands)} ligand(s).",
                    source="RDKit / Prep",
                )
            elif requested_backend == "rdkit":
                mw.activity_log.append_log(
                    "success",
                    f"Computed RDKit Empirical ADMET (selected in ADMET settings) "
                    f"(ESOL, BOILED-Egg, Pfizer 3/75, PAINS/Brenk) for {len(results)}/{len(proj.ligands)} ligand(s).",
                    source="RDKit / Prep",
                )
            else:
                mw.activity_log.append_log(
                    "info",
                    f"ADMET-AI plugin not installed — computed RDKit Empirical ADMET "
                    f"(ESOL, BOILED-Egg, Pfizer 3/75, PAINS/Brenk) for {len(results)}/{len(proj.ligands)} ligand(s). "
                    "Install ADMET-AI via Environment -> Plugins for deep-learning predictions.",
                    source="RDKit / Prep",
                )

        mw._submit_worker(
            FunctionWorker("admet_batch", _task),
            busy_message="Running ADMET-AI (ML)..." if use_ml else "Computing RDKit Empirical ADMET...",
            on_finished=_done,
        )

    def import_experimental_assays(self, table_path: str) -> None:
        from carbondock.analysis.medchem_sar import import_experimental_assays

        mw = self._mw
        proj = mw.project
        if proj is None or not proj.ligands:
            QMessageBox.warning(mw, "No Ligands", "Load a project with ligands before importing bioactivity data.")
            return
        try:
            summary = import_experimental_assays(proj, table_path)
            save_project(proj)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(mw, "Assay Import Failed", str(exc))
            return
        mw.results_tab.refresh_ranking(
            select_ligand_id=mw.results_tab._current_ligand.id if mw.results_tab._current_ligand else None,
            recompute_rmsd=False,
        )
        msg = (
            f"Imported experimental assays: {summary['matched']} matched, "
            f"{summary['unmatched']} unmatched, {summary['skipped']} skipped."
        )
        mw.activity_log.append_log("success" if summary["matched"] else "warning", msg, source="App")
        QMessageBox.information(mw, "Experimental Assays Imported", msg)

    def launch_pymol_script(self, task_name: str, pml_path: Path, label: str) -> None:
        mw = self._mw

        def _done(res: object) -> None:
            ok = bool(getattr(res, "ok", False))
            if ok:
                mw.activity_log.append_log("success", f"Launched PyMOL: {label} ({pml_path.name})")
            else:
                err = str(getattr(res, "error", None) or getattr(res, "stderr", None) or "Unknown PyMOL error").strip()
                mw.activity_log.append_log("error", f"PyMOL launch failed ({label}): {err}")
                QMessageBox.warning(
                    mw,
                    "PyMOL Launch Failed",
                    f"Could not launch PyMOL for {label}.\n\n{err[:600]}",
                )

        mw._submit_worker(
            FunctionWorker(task_name, launch_pymol, pml_path, mw.tools),
            busy_message=f"Launching PyMOL ({label})...",
            on_finished=_done,
        )

    def preview_box_in_pymol(
        self,
        center: tuple[float, float, float],
        size: tuple[float, float, float],
        residues: list[str],
    ) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            QMessageBox.warning(mw, "No Receptor", "Load a Target receptor first.")
            return
        if not mw._ensure_tools(["pymol"]):
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pml_path = proj.work_dir / "box_preview.pml"
        generate_box_preview_pml(rec_pdb, center, size, pml_path, pocket_residues=residues or None)
        proj.record_tool("pymol")
        save_project(proj)
        self.launch_pymol_script("pymol_box", pml_path, "Search Box Preview")

    def open_pymol(self, ligand: LigandItem, poses: list[PoseResult]) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            return
        if not mw._ensure_tools(["pymol"]):
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pose_paths: list[Path | str] = [p.pdb_path for p in poses if p.pdb_path and Path(p.pdb_path).is_file()]
        if not pose_paths:
            QMessageBox.warning(mw, "No Poses", "No pose PDB files found to open in PyMOL.")
            return
        pml_path = proj.ligand_results_dir(ligand.id) / f"{ligand.name}_view.pml"
        generate_results_pml(rec_pdb, pose_paths, pml_path)
        proj.record_tool("pymol")
        save_project(proj)
        self.launch_pymol_script("pymol", pml_path, f"{ligand.name} poses")

    def open_pymol_consensus(self, ligand: LigandItem) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            return
        if not mw._ensure_tools(["pymol"]):
            return
        engine_pose_paths: dict[str, Path | str] = {}
        for eng_name in ligand.engine_poses:
            best = ligand.best_pose_for_engine(eng_name)
            if best is not None and best.pdb_path and Path(best.pdb_path).is_file():
                engine_pose_paths[eng_name] = Path(best.pdb_path)
        if not engine_pose_paths:
            QMessageBox.warning(mw, "No Poses", "No multi-engine pose files found to overlay.")
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pml_path = proj.ligand_results_dir(ligand.id) / f"{ligand.name}_consensus_overlay.pml"
        generate_consensus_pymol_script(
            rec_pdb,
            engine_pose_paths,
            pml_path,
            reference_ligand_pdb=proj.reference_ligand if (proj.reference_ligand and Path(proj.reference_ligand).is_file()) else None,
        )
        proj.record_tool("pymol")
        save_project(proj)
        self.launch_pymol_script("pymol_consensus", pml_path, f"{ligand.name} engine overlay")

    def resolve_or_pick_reference_ligand(self, proj: Project, *, force_prompt: bool = False) -> Path | None:
        mw = self._mw
        if not force_prompt and proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
            return Path(proj.reference_ligand)

        het_ligs = []
        rec_info: StructureInfo | None = None
        if proj.target is not None and Path(proj.target.source_path).is_file():
            rec_info = StructureInfo.from_cache(proj.target.source_path)
            chain_filter = proj.target.selected_chains or None
            het_ligs = rec_info.classify_hetatms(chain_filter)["ligands"]
            if not het_ligs and chain_filter:
                het_ligs = rec_info.classify_hetatms()["ligands"]

        labels: list[str] = []
        actions: list[tuple[str, str]] = []
        auto_names = (
            {f"{proj.target.name}_cocrystal_{h.selection.replace(':', '_')}.pdb" for h in het_ligs}
            if proj.target is not None
            else set()
        )
        if proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
            ref_name = Path(proj.reference_ligand).name
            if ref_name not in auto_names:
                labels.append(f"Current file: {ref_name}")
                actions.append(("current", str(proj.reference_ligand)))

        for h in het_ligs:
            labels.append(f"{h.selection}  ({h.atom_count} heavy atoms)")
            actions.append(("het", h.selection))

        if labels:
            labels.append("Browse external ligand file...")
            actions.append(("browse", ""))

            default_idx = 0
            preferred_sels: list[str] = []
            if proj.reference_ligand_selection:
                preferred_sels.append(proj.reference_ligand_selection)
            if proj.target_box.mode == BoxMode.HETERO and proj.target_box.selection:
                preferred_sels.append(proj.target_box.selection)
            if proj.target and proj.target.water_reference_selection:
                preferred_sels.append(proj.target.water_reference_selection)
            matched = False
            for cand in preferred_sels:
                for idx, (kind, val) in enumerate(actions):
                    if kind == "het" and val == cand:
                        default_idx = idx
                        matched = True
                        break
                if matched:
                    break

            chosen_lbl, ok = QInputDialog.getItem(
                mw,
                "Select Co-Crystal Reference Ligand",
                "Choose reference ligand for RMSD calculation:",
                labels,
                default_idx,
                False,
            )
            if not ok or not chosen_lbl:
                return None
            action_kind, action_val = actions[labels.index(chosen_lbl)]
            if action_kind == "current":
                return Path(action_val)
            if action_kind == "het" and rec_info is not None and proj.target is not None:
                out_pdb = proj.receptors_dir / f"{proj.target.name}_cocrystal_{action_val.replace(':', '_')}.pdb"
                rec_info.extract_het_ligand(action_val, out_pdb)
                proj.reference_ligand = out_pdb
                proj.reference_ligand_selection = action_val
                proj.target.water_reference_selection = action_val
                if proj.ligands:
                    annotate_tanimoto_vs_reference(proj.ligands, out_pdb)
                mw.step3_receptor.refresh_reference_buttons()
                mw.step4_ligands.refresh_ligand_table()
                return out_pdb

        chosen, _ = QFileDialog.getOpenFileName(
            mw,
            "Select Reference Ligand",
            str(proj.receptors_dir),
            "Ligand Structures (*.pdb *.sdf *.mol2 *.mol);;All Files (*)",
        )
        if not chosen:
            return None
        proj.reference_ligand = Path(chosen)
        proj.reference_ligand_selection = ""
        mw.step3_receptor.refresh_reference_buttons()
        return Path(chosen)

    def compute_redock_rmsd(self) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            QMessageBox.warning(mw, "No Project", "Load or run a docking project first.")
            return
        ref_path = self.resolve_or_pick_reference_ligand(proj, force_prompt=True)
        if ref_path is None:
            return
        rmsd_rows: list[str] = []
        for lig in proj.ligands:
            if lig.target_poses:
                annotate_poses_with_ref_rmsd(lig.target_poses, ref_path)
            for e_poses in lig.engine_poses.values():
                annotate_poses_with_ref_rmsd(e_poses, ref_path)
            top_pose = lig.best_target_pose
            all_poses = (*lig.target_poses, *(p for ep in lig.engine_poses.values() for p in ep))
            matched = [p for p in all_poses if p.ref_rmsd is not None]
            if matched:
                min_pose = min(matched, key=lambda p: p.ref_rmsd)  # type: ignore[arg-type, return-value]
                if top_pose is not None and top_pose.ref_rmsd is not None and (top_pose.ref_rmsd - min_pose.ref_rmsd) > 0.05:  # type: ignore[operator]
                    eng_tag = f" [{min_pose.engine}]" if min_pose.engine else ""
                    rmsd_rows.append(
                        f"• {lig.id} ({lig.name}): top pose (#{top_pose.pose_id}) = {top_pose.ref_rmsd:.3f} Å"
                        f" | best pose (#{min_pose.pose_id}{eng_tag}) = {min_pose.ref_rmsd:.3f} Å"
                    )
                elif top_pose is not None and top_pose.ref_rmsd is not None:
                    rmsd_rows.append(
                        f"• {lig.id} ({lig.name}): top & best pose (#{top_pose.pose_id}) = {top_pose.ref_rmsd:.3f} Å"
                    )
                else:
                    rmsd_rows.append(
                        f"• {lig.id} ({lig.name}): best pose (#{min_pose.pose_id}) = {min_pose.ref_rmsd:.3f} Å"
                    )
        save_project(proj)
        mw.results_tab.refresh_ranking(
            select_ligand_id=mw.results_tab._current_ligand.id if mw.results_tab._current_ligand else None,
            recompute_rmsd=False,
        )
        ref_label = proj.reference_ligand_selection or ref_path.name
        if rmsd_rows:
            lines = "\n".join(rmsd_rows[:10])
            QMessageBox.information(mw, "Redocking RMSD Computed", f"Reference: {ref_label}\n\n{lines}")
        else:
            QMessageBox.warning(mw, "No Matching Poses", f"No poses matched heavy-atom count of {ref_label}.")

    def open_pymol_redock(self, ligand: LigandItem, poses: list[PoseResult]) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            return
        if not mw._ensure_tools(["pymol"]):
            return
        ref_path = self.resolve_or_pick_reference_ligand(proj, force_prompt=False)
        if ref_path is None:
            return
        pose_objs = [p for p in poses if p.pdb_path and Path(p.pdb_path).is_file()]
        if not pose_objs:
            QMessageBox.warning(mw, "No Poses", "No pose PDB files found to align in PyMOL.")
            return
        annotate_poses_with_ref_rmsd(pose_objs, ref_path)
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pml_path = proj.ligand_results_dir(ligand.id) / f"{proj.target.name}_{ligand.name}_redock_align.pml"
        generate_redock_pymol_script(
            target_pdb=rec_pdb,
            reference_ligand_pdb=ref_path,
            docked_poses=[p.pdb_path for p in pose_objs if p.pdb_path is not None],
            output_pml=pml_path,
            pose_rmsds=[p.ref_rmsd for p in pose_objs],
        )
        proj.record_tool("pymol")
        save_project(proj)
        self.launch_pymol_script("pymol_redock", pml_path, f"{ligand.name} redock alignment")
