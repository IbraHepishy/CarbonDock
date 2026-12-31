"""Controller for background execution, workers, cancellation, tool checks, prep, docking, and Autopilot."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtWidgets import QFileDialog, QMessageBox

from carbondock.analysis.plip_models import PLIPReport
from carbondock.core.autopilot import evaluate_autopilot_plan
from carbondock.core.config import VinaConfig
from carbondock.core.installer import build_install_plan
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandStatus,
    Project,
)
from carbondock.core.pipeline import (
    PipelineCallbacks,
    build_docking_engine,
    prepare_project,
    run_autopilot_pipeline,
    run_docking_pipeline,
)
from carbondock.core.project_io import save_project
from carbondock.core.runner import TaskRunner
from carbondock.gui.controllers.workers import FunctionWorker

if TYPE_CHECKING:
    from carbondock.gui.main_window import MainWindow


class ExecutionController:
    """Manages worker lifecycle, tool checks, pocket detection, prep, docking, and Autopilot runs."""

    def __init__(self, mw: MainWindow) -> None:
        self._mw = mw

    # ------------------------------------------------------------------
    # Worker Pool, Progress & Cancellation
    # ------------------------------------------------------------------

    def emit_process_output(self, *args: Any) -> None:
        if len(args) >= 2:
            task, line = str(args[0]), str(args[1]).strip()
        elif args:
            task, line = "", str(args[0]).strip()
        else:
            return
        if line:
            self._mw._live_log.emit("process", f"[{task}] {line}" if task else line)

    def on_busy_progress(self, done: int, total: int, message: str) -> None:
        mw = self._mw
        mw.activity_log.set_progress(done, total, message)
        mw.step5_prep.update_progress(done, total, message)

    def on_docking_progress(self, done: int, total: int, message: str) -> None:
        mw = self._mw
        mw.step7_run.update_progress(done, total, message)
        mw.step7_run.refresh_from_project(mw.project)
        mw.activity_log.set_progress(done, total, f"Docking [{done}/{total}]: {message}")

    def submit_worker(
        self,
        worker: FunctionWorker,
        busy_message: str | None = None,
        on_finished: Callable[[Any], None] | None = None,
    ) -> None:
        mw = self._mw
        mw._running_workers.add(worker)
        mw._active_workers += 1
        label = busy_message or f"Running {worker.name}..."
        mw.activity_log.set_progress(0, 0, label)
        mw.activity_log.set_busy(True, label)
        worker.signals.log.connect(mw.activity_log.append_log)

        def _handle_finished(res: Any, w: FunctionWorker = worker) -> None:
            try:
                if on_finished is not None:
                    on_finished(res)
            except Exception as exc:  # noqa: BLE001
                mw.activity_log.append_log("error", f"Post-task UI update failed: {exc}")
            finally:
                self.on_worker_done(w)

        def _handle_error(err_text: str, w: FunctionWorker = worker) -> None:
            self.on_worker_error(err_text, w)

        worker.signals.error.connect(_handle_error)
        worker.signals.finished.connect(_handle_finished)
        mw.thread_pool.start(worker)

    def on_worker_done(self, worker: FunctionWorker | None = None) -> None:
        mw = self._mw
        if worker is not None:
            mw._running_workers.discard(worker)
        mw._active_workers = max(0, mw._active_workers - 1)
        if mw._active_workers == 0:
            mw.activity_log.clear_progress()
            mw.activity_log.set_busy(False)

    def register_runner(self, runner: TaskRunner) -> None:
        mw = self._mw
        with mw._runners_lock:
            mw._active_runners.add(runner)

    def unregister_runner(self, runner: TaskRunner) -> None:
        mw = self._mw
        with mw._runners_lock:
            mw._active_runners.discard(runner)

    def on_worker_error(self, err_text: str, worker: FunctionWorker | None = None) -> None:
        mw = self._mw
        if worker is not None:
            mw._running_workers.discard(worker)
        mw._active_workers = max(0, mw._active_workers - 1)
        if mw._active_workers == 0:
            mw.activity_log.clear_progress()
            mw.activity_log.set_busy(False)
        mw.step5_prep.set_running(False, "Preparation failed — check Activity Log.")
        mw.step7_run.set_running(False, "Docking failed — check Activity Log.")
        mw.basic_autopilot.set_running(False, "Execution failed — check Activity Log.")
        mw.results_tab.set_plip_running(False)
        mw.activity_log.append_log("error", err_text)
        QMessageBox.critical(mw, "Execution Error", err_text.splitlines()[0])

    def cancel_active(self) -> None:
        mw = self._mw
        mw._cancel_event.set()
        with mw._runners_lock:
            runners = list(mw._active_runners)
        for runner in runners:
            runner.cancel()
        mw.basic_autopilot.set_running(False, "Cancelling active task...")
        mw.step5_prep.status_lbl.setText("Cancelling preparation...")
        mw.step7_run.status_lbl.setText("Cancelling docking...")
        mw.activity_log.append_log("warning", "Cancellation requested — stopping active task(s)...")

    # ------------------------------------------------------------------
    # Tool Verification & Engine Factory
    # ------------------------------------------------------------------

    def required_tools_for_program(self, program: DockingProgram) -> list[str]:
        if program == DockingProgram.VINA:
            return ["vina"]
        if program == DockingProgram.SMINA:
            return ["smina"]
        if program == DockingProgram.GNINA:
            return ["gnina"]
        if program == DockingProgram.AD4ZN:
            return ["autodock4", "autogrid4", "AD4Zn.dat"]
        return ["autodock4", "autogrid4"]

    def ensure_tools(self, required: list[str]) -> bool:
        mw = self._mw
        dedup = list(dict.fromkeys(required))
        missing = mw.tools.missing_tools(dedup)
        while missing:
            msg = QMessageBox(mw)
            msg.setIcon(QMessageBox.Icon.Warning)
            msg.setWindowTitle("Missing External Tool(s)")
            msg.setText(
                "The following required tool(s) could not be found:\n\n"
                + "\n".join(f"• {name}" for name in missing)
            )
            target_tool = missing[0]
            plan = build_install_plan(target_tool)
            install_btn = None
            if plan.supported:
                install_btn = msg.addButton("Install Now...", QMessageBox.ButtonRole.AcceptRole)
            browse_btn = msg.addButton(f"Browse for {target_tool}...", QMessageBox.ButtonRole.ActionRole)
            scan_btn = msg.addButton("Scan Folder...", QMessageBox.ButtonRole.ActionRole)
            cancel_btn = msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()
            clicked = msg.clickedButton()
            if clicked is cancel_btn or clicked is None:
                return False
            if install_btn is not None and clicked is install_btn:
                mw.env_tab.install_component_interactive(target_tool)
                mw.step2_engines.refresh_availability(mw.tools)
            elif clicked is browse_btn:
                file_filter = "AD4Zn parameter file (AD4Zn.dat);;All Files (*)" if target_tool == "AD4Zn.dat" else "All Files (*)"
                chosen, _ = QFileDialog.getOpenFileName(mw, f"Locate {target_tool}", str(Path.home()), file_filter)
                if chosen:
                    path = Path(chosen)
                    mw.tools.overrides[target_tool] = path
                    mw.config.tool_paths[target_tool] = str(path)
                    mw.config.save()
                    mw.step2_engines.refresh_availability(mw.tools)
            elif clicked is scan_btn:
                folder = QFileDialog.getExistingDirectory(mw, "Select Folder Containing Binaries", str(Path.home()))
                if folder:
                    found = mw.tools.scan_directory(folder)
                    for k, v in found.items():
                        mw.config.tool_paths[k] = str(v)
                    if found:
                        mw.config.save()
                        mw.step2_engines.refresh_availability(mw.tools)
            missing = mw.tools.missing_tools(dedup)
        return True

    def build_engine_for(self, program: DockingProgram, proj: Project):
        mw = self._mw
        return build_docking_engine(
            program,
            mw.config,
            para_file=proj.para_file,
            tools=mw.tools,
            cancel_event=mw._cancel_event,
            on_output=self.emit_process_output,
            vina_override=mw.step2_engines.build_vina_config() if program == DockingProgram.VINA else None,
            smina_override=mw.step2_engines.build_smina_config() if program == DockingProgram.SMINA else None,
            gnina_override=mw.step2_engines.build_gnina_config() if program == DockingProgram.GNINA else None,
            ad4_override=(
                mw.step2_engines.build_ad4_config()
                if program in {DockingProgram.AD4, DockingProgram.AD4ZN}
                else None
            ),
        )

    # ------------------------------------------------------------------
    # Async Pocket Detection
    # ------------------------------------------------------------------

    def detect_pockets_async(self) -> None:
        mw = self._mw
        proj = mw.project
        if mw.step6_pocket._target_info is None or proj is None:
            QMessageBox.warning(mw, "Receptor Required", "Load a Target receptor in Step 3 first.")
            return
        from carbondock.chemistry.pockets import detect_and_rank_pockets

        backend = str(mw.step6_pocket.backend_combo.currentData() or mw.step6_pocket.backend_combo.currentText())
        detect_pdb = mw.step6_pocket._target_info.path
        if proj.target and proj.target.prepared_pdb:
            prep_p = Path(proj.target.prepared_pdb)
            if prep_p.is_file():
                detect_pdb = prep_p
        ligs = list(proj.ligands)
        tools = mw.tools
        mw.loading_overlay.show_loading("Detecting Binding Pockets…", f"Running backend: {backend}")

        def _run() -> list[Any]:
            return detect_and_rank_pockets(detect_pdb, ligands=ligs, backend=backend, tools=tools)

        def _done(pockets: list[Any]) -> None:
            try:
                mw.step6_pocket.apply_detected_pockets(pockets)
                mw._refresh_right_inspector_for_step(5)
            finally:
                mw.loading_overlay.hide_loading()

        def _err(err_txt: str) -> None:
            mw.loading_overlay.hide_loading()
            low = err_txt.lower()
            missing_key: str | None = None
            if any(tok in low for tok in ("not found", "not installed", "no module named")):
                if backend == "p2rank" or "p2rank" in low or "prank" in low:
                    missing_key = "p2rank"
                elif backend == "fpocket" or "fpocket" in low:
                    missing_key = "fpocket"
                elif backend == "pykvfinder" or "pykvfinder" in low:
                    missing_key = "pyKVFinder"
            if missing_key is not None:
                msg = QMessageBox(mw)
                msg.setIcon(QMessageBox.Icon.Warning)
                msg.setWindowTitle("Pocket Backend Not Installed")
                msg.setText(err_txt.splitlines()[0] if err_txt else "Backend missing.")
                install_btn = msg.addButton("Install Now...", QMessageBox.ButtonRole.AcceptRole)
                msg.addButton(QMessageBox.StandardButton.Cancel)
                msg.exec()
                if msg.clickedButton() is install_btn:
                    mw._install_component_interactive(missing_key)
            else:
                QMessageBox.warning(mw, "Pocket Detection Failed", err_txt.splitlines()[0] if err_txt else "Unknown error")

        worker = FunctionWorker("detect_pockets", _run)
        mw._running_workers.add(worker)
        worker.signals.finished.connect(lambda pks: (mw._running_workers.discard(worker), _done(pks)))
        worker.signals.error.connect(lambda err: (mw._running_workers.discard(worker), _err(err)))
        mw.thread_pool.start(worker)

    # ------------------------------------------------------------------
    # Autopilot Execution
    # ------------------------------------------------------------------

    def run_autopilot(self, preset_id: str) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None or not Path(proj.target.source_path).is_file():
            QMessageBox.warning(mw, "Missing Receptor", "Load or fetch a receptor structure first.")
            mw.basic_autopilot.go_to_screen(0)
            return
        if not proj.ligands:
            QMessageBox.warning(mw, "Missing Ligands", "Add at least one ligand file or paste SMILES first.")
            mw.basic_autopilot.go_to_screen(0)
            return

        plan = evaluate_autopilot_plan(
            proj,
            mw.tools,
            preset=preset_id,
            config=mw.config,
            cocrystal_names=mw._cocrystal_names,
            allow_online_lookup=False,
        )
        engines = [DockingProgram(e) for e in plan.engines]
        required: list[str] = []
        for eng in engines:
            required.extend(self.required_tools_for_program(eng))
        if not mw._ensure_tools(required):
            mw.basic_autopilot.go_to_screen(0)
            return

        proj.selected_engines = list(engines)
        proj.program = engines[0]
        proj.consensus_method = str(plan.parameter_updates.get("consensus.method", "ecr"))
        proj.parameter_provenance = dict(plan.resolved_params)
        proj.autopilot_log = [d.to_dict() for d in plan.decisions]
        save_project(proj)

        mw._cancel_event.clear()
        mw.basic_autopilot.reset_run_stages()
        mw.basic_autopilot.set_running(True, f"Starting Autopilot ({plan.preset_id})...")

        # Snapshot all config/widget state on the Qt main thread before spawning worker.
        cfg = mw.config
        tools = mw.tools
        cancel_event = mw._cancel_event
        exhaust = int(plan.parameter_updates.get("docking.exhaustiveness", 8))
        num_poses = int(plan.parameter_updates.get("docking.num_poses", 9))
        use_cache = bool(plan.parameter_updates.get("docking.use_cache", True))
        plip_top_n = int(plan.parameter_updates.get("plip.top_n_poses", 0))
        max_workers = max(1, int(cfg.batch.max_parallel_ligands))
        rmsd_cutoff = float(cfg.consensus.pose_rmsd_cutoff)
        default_box_size = float(cfg.box.default_box_size)
        box_strategy = str(cfg.batch.box_sizing)
        adaptive_ex = bool(plan.parameter_updates.get("batch.adaptive_exhaustiveness", cfg.batch.adaptive_exhaustiveness))
        refine_p = bool(plan.parameter_updates.get("batch.refine_poses", cfg.batch.refine_poses))
        refine_disp = float(cfg.batch.refine_max_disp)
        pooled_cnn = bool(cfg.consensus.cnn_rescore_pooled)
        engine_impls: list[tuple[DockingProgram, Any]] = []
        for eng in engines:
            eng_impl = mw._build_engine_for(eng, proj)
            eng_cfg = getattr(eng_impl, "config", None)
            if isinstance(eng_cfg, VinaConfig):
                eng_cfg.exhaustiveness = exhaust
                eng_cfg.num_poses = num_poses
            engine_impls.append((eng, eng_impl))

        chosen_het_sel = ""
        base_box: DockingBox | None = None
        pocket_backend = "auto"
        pocket_rank = 1
        if hasattr(mw.basic_autopilot, "pocket_selection_config"):
            pmode, pbox, pback, prank = mw.basic_autopilot.pocket_selection_config()
            pocket_backend = pback
            pocket_rank = prank
            if pmode == "hetero" and pbox is not None and pbox.selection:
                chosen_het_sel = pbox.selection
            elif pmode in ("residue", "custom") and pbox is not None:
                base_box = pbox
        if not chosen_het_sel and base_box is None:
            chosen_het_sel = (
                proj.target_box.selection
                if (proj.target_box.mode == BoxMode.HETERO and proj.target_box.selection)
                else (plan.box_selection if plan.box_mode == BoxMode.HETERO.value else "")
            )
        box_label_override = (
            f"{chosen_het_sel} — {plan.box_selection_name}"
            if (chosen_het_sel and plan.box_selection_name)
            else ""
        )
        live_log = mw._live_log
        autopilot_progress = mw._autopilot_progress
        autopilot_stage = mw._autopilot_stage
        callbacks = PipelineCallbacks(
            on_log=lambda lvl, msg: live_log.emit(lvl, msg),
            on_progress=lambda done, _total, _txt: autopilot_progress.emit(done),
            on_stage=lambda idx, st, msg: autopilot_stage.emit(idx, st, msg),
            on_process_output=self.emit_process_output,
            on_runner_created=self.register_runner,
            on_runner_finished=self.unregister_runner,
        )

        def _autopilot_task() -> tuple[Project, list[PLIPReport], dict[str, DockingBox]]:
            res = run_autopilot_pipeline(
                proj,
                cfg,
                engines,
                tools=tools,
                engine_impls=engine_impls,
                chosen_het_sel=chosen_het_sel,
                base_box=base_box,
                pocket_rank=pocket_rank,
                box_label_override=box_label_override,
                exhaustiveness=exhaust,
                num_poses=num_poses,
                use_cache=use_cache,
                plip_top_n=plip_top_n,
                max_workers=max_workers,
                pose_rmsd_cutoff=rmsd_cutoff,
                default_box_size=default_box_size,
                box_strategy=box_strategy,
                pocket_backend=pocket_backend,
                adaptive_exhaustiveness=adaptive_ex,
                refine_poses=refine_p,
                refine_max_disp=refine_disp,
                cnn_rescore_pooled=pooled_cnn,
                cancel_event=cancel_event,
                callbacks=callbacks,
            )
            return res.project, res.plip_reports, res.target_boxes

        def _on_autopilot_done(payload: tuple[Project, list[PLIPReport], dict[str, DockingBox]]) -> None:
            done_proj, reports, target_boxes = payload
            if target_boxes:
                mw._target_boxes = target_boxes
            if mw._cancel_event.is_set():
                mw.basic_autopilot.set_running(False, "Autopilot cancelled by user.")
                for idx in range(4):
                    if mw.basic_autopilot.stage_badges[idx].text() == "Running…":
                        mw.basic_autopilot.set_run_stage(idx, "skipped", "Cancelled by user.")
                mw.basic_autopilot.refresh_from_project(done_proj)
                mw.activity_log.append_log("warning", "Autopilot run cancelled by user.")
                return
            done_cnt = sum(1 for lig in done_proj.ligands if lig.status == LigandStatus.COMPLETED)
            mw.basic_autopilot.set_running(
                False,
                f"Autopilot complete — {done_cnt}/{len(done_proj.ligands)} docked, {len(reports)} PLIP report(s)."
                if done_cnt > 0
                else "Autopilot finished with 0 docked ligands — check Activity Log.",
            )
            mw._sync_all_steps_from_project()
            for rep in reports:
                mw.results_tab.register_plip_report(rep)
            mw.results_tab.refresh_ranking()
            mw.basic_autopilot.refresh_from_project(done_proj)
            if done_cnt > 0 and mw._ui_mode == "basic":
                mw.basic_autopilot.go_to_screen(2)
            mw.activity_log.append_log(
                "success" if done_cnt > 0 else "warning",
                f"Autopilot run finished: {done_cnt}/{len(done_proj.ligands)} ligand(s), {len(reports)} PLIP report(s).",
            )

        worker = FunctionWorker("autopilot_run", _autopilot_task)
        mw._submit_worker(worker, busy_message="Running Autopilot...", on_finished=_on_autopilot_done)

    # ------------------------------------------------------------------
    # Preparation & Batch Docking Execution
    # ------------------------------------------------------------------

    def run_preparation(self, *, failed_only: bool = False) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            QMessageBox.warning(
                mw,
                "Missing Receptor",
                "Create a project (Step 1) and load a Target receptor (Step 3) first.",
            )
            return
        if not proj.ligands:
            QMessageBox.warning(mw, "Missing Ligands", "Add at least one ligand in Step 4 first.")
            return
        if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is None:
            QMessageBox.warning(mw, "Missing Off-Target", "Off-Target mode requires an Off-Target receptor in Step 3.")
            return

        mw._cancel_event.clear()
        proj.ph = mw.step5_prep.ph_spin.value()
        cfg = mw.config
        tools = mw.tools
        cancel_event = mw._cancel_event
        ph = proj.ph
        ff = mw.step5_prep.ff_combo.currentText()
        enum_stereo = mw.step5_prep.enum_stereo_cb.isChecked() or mw.step4_ligands.enum_stereo_cb.isChecked()
        max_stereo = mw.step4_ligands.max_stereo_spin.value()
        protonate = mw.step5_prep.protonate_cb.isChecked()
        strip_salts = mw.step5_prep.strip_salts_cb.isChecked()
        tautomers = mw.step5_prep.tautomers_cb.isChecked()
        prot_backend = mw.step4_ligands.prot_backend_combo.currentText()
        max_workers = mw.step5_prep.workers_spin.value()
        skip_failed = cfg.batch.skip_failed

        mw.step5_prep.set_running(True, f"Preparing receptor(s) and {len(proj.ligands)} ligand(s)...")
        mw.stepper_rail.set_step_status(4, "running", "Preparing...")

        live_log = mw._live_log
        busy_progress = mw._busy_progress
        callbacks = PipelineCallbacks(
            on_log=lambda lvl, msg: live_log.emit(lvl, msg),
            on_progress=lambda done, total, txt: busy_progress.emit(done, total, txt),
            on_runner_created=self.register_runner,
            on_runner_finished=self.unregister_runner,
        )

        def _prep_task() -> Project:
            return prepare_project(
                proj,
                cfg,
                tools=tools,
                ph=ph,
                forcefield=ff,
                protonate=protonate,
                strip_salts=strip_salts,
                standardize_tautomers=tautomers,
                protonation_backend=prot_backend,
                enum_stereo=enum_stereo,
                max_stereo=max_stereo,
                max_workers=max_workers,
                skip_failed=skip_failed,
                failed_only=failed_only,
                save=True,
                cancel_event=cancel_event,
                callbacks=callbacks,
            )

        worker = FunctionWorker("prepare_all", _prep_task)
        mw._submit_worker(
            worker,
            busy_message=f"Preparing {len(proj.ligands)} ligand(s)...",
            on_finished=self.on_prep_finished,
        )

    def on_prep_finished(self, proj: Project) -> None:
        mw = self._mw
        mw.step5_prep.set_running(False)
        mw.step4_ligands.refresh_ligand_table()
        mw.step5_prep.refresh_from_project(proj)
        mw.step6_pocket.set_project(proj)
        mw.step7_run.refresh_from_project(proj)
        mw._update_step_statuses()
        if mw._cancel_event.is_set():
            msg = "Preparation cancelled by user."
            mw.step5_prep.status_lbl.setText(msg)
            mw.activity_log.append_log("warning", msg)
            return
        ready = sum(1 for lig in proj.ligands if lig.status == LigandStatus.READY)
        dl_cnt = sum(1 for lig in proj.ligands if lig.status == LigandStatus.READY and lig.protonation_backend == "dimorphite_dl")
        ob_prot_cnt = sum(1 for lig in proj.ligands if lig.status == LigandStatus.READY and lig.protonation_backend == "obabel")
        meeko_cnt = sum(1 for lig in proj.ligands if lig.status == LigandStatus.READY and lig.prep_backend == "meeko")
        obabel_cnt = sum(1 for lig in proj.ligands if lig.status == LigandStatus.READY and lig.prep_backend == "obabel")
        backend_parts = []
        if dl_cnt:
            backend_parts.append(f"Dimorphite-DL: {dl_cnt}")
        if ob_prot_cnt:
            backend_parts.append(f"OBabel-pH: {ob_prot_cnt}")
        if meeko_cnt:
            backend_parts.append(f"Meeko: {meeko_cnt}")
        if obabel_cnt:
            backend_parts.append(f"OBabel-QT: {obabel_cnt}")
        tally = f" ({', '.join(backend_parts)})" if backend_parts else ""
        summary = f"Preparation complete: {ready}/{len(proj.ligands)} ligand(s) ready{tally}."
        mw.step5_prep.status_lbl.setText(summary)
        mw.activity_log.append_log("success", summary)

    def run_docking(self, rerun_failed_only: bool) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None or proj.target is None:
            QMessageBox.warning(mw, "Not Ready", "Prepare project, receptor, and ligands first.")
            return
        engines = mw.step2_engines.selected_engines()
        if not engines:
            QMessageBox.warning(mw, "No Engine Selected", "Select at least one docking engine in Step 2.")
            return
        proj.selected_engines = list(engines)
        proj.program = engines[0]

        required: list[str] = []
        for eng in engines:
            required.extend(self.required_tools_for_program(eng))
        if not mw._ensure_tools(required):
            return

        score_only = proj.mode == DockingMode.SCORING
        if not score_only and not mw._target_boxes:
            QMessageBox.warning(mw, "Search Space Missing", "Compute search space in Step 6 first.")
            return

        candidates = [
            lig
            for lig in proj.ligands
            if (lig.status == LigandStatus.FAILED if rerun_failed_only else lig.status in {LigandStatus.READY, LigandStatus.FAILED})
        ]
        if not candidates:
            QMessageBox.information(mw, "Nothing to Run", "No eligible ligands to dock.")
            return

        mw._cancel_event.clear()
        eng_summary = ", ".join(e.value for e in engines)
        mw.step7_run.set_running(True, f"Running {eng_summary} on {len(candidates)} ligand(s)...")
        mw.stepper_rail.set_step_status(6, "running", "Docking...")

        # Snapshot widget values & build engine instances on the Qt main thread.
        cfg = mw.config
        tools = mw.tools
        cancel_event = mw._cancel_event
        max_workers = mw.step7_run.parallel_spin.value()
        skip_failed = mw.step7_run.skip_failed_cb.isChecked()
        use_cache = mw.step7_run.use_cache_cb.isChecked()
        auto_plip = mw.step7_run.auto_plip_cb.isChecked()
        plip_top_n = mw.step7_run.plip_top_n_spin.value()
        ecr_sigma = float(mw.step2_engines.ecr_sigma())
        pose_rmsd_cutoff = float(mw.step2_engines.pose_rmsd_cutoff())
        adaptive_ex = mw.step2_engines.adaptive_exhaustiveness()
        refine_p = mw.step2_engines.refine_poses()
        refine_disp = mw.step2_engines.refine_max_disp()
        pooled_cnn = mw.step2_engines.cnn_rescore_pooled()
        strain_gate = mw.step2_engines.strain_gate_kcal()
        engine_impls = [(eng, mw._build_engine_for(eng, proj)) for eng in engines]
        target_boxes_snap = dict(mw._target_boxes)
        offtarget_boxes_snap = dict(mw._offtarget_boxes)
        consensus_method = proj.consensus_method
        live_log = mw._live_log
        batch_progress = mw._batch_progress
        callbacks = PipelineCallbacks(
            on_log=lambda lvl, msg: live_log.emit(lvl, msg),
            on_progress=lambda done, total, txt: batch_progress.emit(done, total, txt),
        )

        def _dock_task() -> tuple[Project, list[PLIPReport]]:
            res = run_docking_pipeline(
                proj,
                cfg,
                engines,
                tools=tools,
                engine_impls=engine_impls,
                candidates=candidates,
                target_boxes=target_boxes_snap,
                offtarget_boxes=offtarget_boxes_snap,
                max_workers=max_workers,
                skip_failed=skip_failed,
                use_cache=use_cache,
                score_only=score_only,
                consensus_method=consensus_method,
                ecr_sigma=ecr_sigma,
                pose_rmsd_cutoff=pose_rmsd_cutoff,
                run_plip=auto_plip,
                plip_top_n=plip_top_n,
                run_pose_audit=True,
                adaptive_exhaustiveness=adaptive_ex,
                refine_poses=refine_p,
                refine_max_disp=refine_disp,
                cnn_rescore_pooled=pooled_cnn,
                strain_gate_kcal=strain_gate,
                save=True,
                record_tools=True,
                cancel_event=cancel_event,
                callbacks=callbacks,
            )
            return res.project, res.plip_reports

        worker = FunctionWorker("dock_batch", _dock_task)
        mw._submit_worker(
            worker,
            busy_message=f"Docking {len(candidates)} ligand(s) with {eng_summary}...",
            on_finished=self.on_docking_finished,
        )

    def on_docking_finished(self, payload: tuple[Project, list[PLIPReport]]) -> None:
        mw = self._mw
        proj, reports = payload
        mw.step7_run.set_running(False, "Docking finished.")
        mw.step7_run.refresh_from_project(proj)
        mw.results_tab.set_project(proj)
        for rep in reports:
            mw.results_tab.register_plip_report(rep)
        mw._update_step_statuses()
        if mw._cancel_event.is_set():
            msg = "Docking cancelled by user."
            mw.step7_run.status_lbl.setText(msg)
            mw.activity_log.append_log("warning", msg)
            return
        done_cnt = sum(1 for lig in proj.ligands if lig.status == LigandStatus.COMPLETED)
        summary = f"Docking finished: {done_cnt}/{len(proj.ligands)} completed, {len(reports)} PLIP report(s)."
        mw.activity_log.append_log("success", summary)
        mw.go_to_step(7)
