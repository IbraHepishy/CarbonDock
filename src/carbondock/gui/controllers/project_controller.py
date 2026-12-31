"""Controller for project lifecycle, recent projects, guided example, CCD lookup, and input sync."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

from carbondock.chemistry.filters import annotate_tanimoto_vs_reference
from carbondock.chemistry.ligand_prep import ingest_ligands
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_alphafold_from_ebi,
    fetch_pdb_from_rcsb,
    is_pdb_code,
    is_uniprot_id,
    resolve_cocrystal_name,
)
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.logging_setup import log_project_event
from carbondock.core.models import BoxMode, DockingBox, DockingMode, DockingProgram, LigandStatus, Project, Receptor
from carbondock.core.paths import get_bundled_guided_example_dir
from carbondock.core.project_io import create_project_dirs, load_project, resolve_project_path, save_project
from carbondock.gui.controllers.workers import FunctionWorker

if TYPE_CHECKING:
    from carbondock.gui.main_window import MainWindow


class ProjectController:
    """Coordinates project creation/loading, Basic Autopilot inputs, and step synchronization."""

    def __init__(self, mw: MainWindow) -> None:
        self._mw = mw

    # ------------------------------------------------------------------
    # Lobby & Recent Project Lifecycle
    # ------------------------------------------------------------------

    def on_lobby_project_created(self, project: Project, mode: str) -> None:
        self.on_project_created(project, target_mode=mode)

    def on_lobby_project_opened(self, project: Project, path_str: str, mode: str) -> None:
        mw = self._mw
        mw.loading_overlay.show_loading(f"Opening {project.name}…", "Preparing workspace view…")
        if QApplication.instance() is not None:
            QApplication.processEvents()

        def _finish_open() -> None:
            try:
                self.on_project_loaded(project, sync_ui=False, source_path=path_str)
                mw.set_ui_mode(mode, persist=True)
                has_poses = any(lig.target_poses or lig.engine_poses for lig in project.ligands)
                if mode == "basic":
                    mw.basic_autopilot.go_to_screen(2 if has_poses else 0)
                else:
                    mw.go_to_step(7 if has_poses else 0)
                mw.activity_log.append_log("success", f"Loaded project: {path_str}")
            finally:
                mw.loading_overlay.hide_loading()

        QTimer.singleShot(15, _finish_open)

    def launch_guided_example(self) -> None:
        mw = self._mw
        example_dir = get_bundled_guided_example_dir()
        if example_dir is None or not (example_dir / "4asd.pdb").is_file():
            QMessageBox.information(
                mw,
                "Guided Example Unavailable",
                "Bundled 4ASD VEGFR-2 guided example files could not be located in this installation.",
            )
            return

        src_pdb = example_dir / "4asd.pdb"
        src_smi = example_dir / "vegfr2_inhibitors.smi"
        mode = mw.start_lobby.selected_mode()
        base_dir = Path(mw.config.project.default_directory or (Path.home() / "CarbonDock_Projects")).expanduser()
        default_ph = float(mw.config.project.default_ph)
        mw.start_lobby.set_loading(True, "Loading 4ASD VEGFR-2 guided example…")
        if QApplication.instance() is not None:
            QApplication.processEvents()

        def _prep_example() -> Project:
            proj = Project(
                name="Guided_4ASD_VEGFR2",
                location=base_dir,
                mode=DockingMode.BATCH,
                ph=default_ph,
            )
            create_project_dirs(proj, rename_existing=True)
            rec_dest = proj.receptors_dir / "4asd.pdb"
            shutil.copy2(src_pdb, rec_dest)
            proj.target = Receptor(name="4ASD (VEGFR-2)", source_path=rec_dest)

            info = StructureInfo.from_cache(rec_dest)
            extract_pdb_hetnam(rec_dest)
            het_ligs = info.classify_hetatms().get("ligands", [])
            het_sel = next((h.selection for h in het_ligs if "BAX" in h.selection.upper()), "")
            if not het_sel and het_ligs:
                het_sel = het_ligs[0].selection
            if het_sel:
                ref_pdb = proj.receptors_dir / "4asd_BAX_1500_ref.pdb"
                info.extract_het_ligand(het_sel, ref_pdb)
                proj.reference_ligand = ref_pdb
                proj.reference_ligand_selection = het_sel
                proj.target_box = DockingBox(mode=BoxMode.HETERO, selection=het_sel)

            if src_smi.is_file():
                for lig in ingest_ligands([src_smi], proj.ligands_dir):
                    proj.add_ligand(lig)
            save_project(proj)
            return proj

        worker = FunctionWorker("launch_guided_example", _prep_example)
        mw._running_workers.add(worker)

        def _done(proj: Project) -> None:
            mw._running_workers.discard(worker)
            try:
                self.on_project_loaded(proj, sync_ui=True)
                mw.set_ui_mode(mode, persist=True)
                if mode == "basic":
                    mw.basic_autopilot.go_to_screen(0)
                else:
                    mw.go_to_step(2)
                mw.activity_log.append_log(
                    "success",
                    f"Loaded guided 4ASD VEGFR-2 example ({len(proj.ligands)} ligands, BAX pocket)",
                    source="App",
                )
            finally:
                mw.start_lobby.set_loading(False)

        def _err(err: str) -> None:
            mw._running_workers.discard(worker)
            mw.start_lobby.set_loading(False)
            QMessageBox.critical(mw, "Guided Example Failed", err.splitlines()[0] if err else "Unknown error")

        worker.signals.finished.connect(_done)
        worker.signals.error.connect(_err)
        mw.thread_pool.start(worker)

    def open_tutorials_guide(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        example_dir = get_bundled_guided_example_dir()
        candidates = [repo_root / "docs" / "tutorials" / "README.md"]
        if example_dir is not None:
            candidates.append(example_dir / "README.md")
        guide = next((p for p in candidates if p.is_file()), None)
        if guide is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide)))
        else:
            QDesktopServices.openUrl(QUrl("https://github.com/IbraHepishy/CarbonDock/tree/main/docs/tutorials"))

    def record_recent_project(self, project: Project | None, explicit_path: Path | str | None = None) -> None:
        mw = self._mw
        target = Path(explicit_path) if explicit_path is not None else (project.manifest_path if project else None)
        if target is None:
            return
        mw.config.add_recent_project(target)
        mw.config.save()
        mw.step1_project.set_recent_projects(mw.config.ui.recent_projects)
        mw.start_lobby.set_recent_projects(mw.config.ui.recent_projects)

    def open_project_path(self, path_str: Path | str, *, target_mode: str | None = None) -> None:
        mw = self._mw
        try:
            p = resolve_project_path(path_str)
        except FileNotFoundError:
            QMessageBox.warning(mw, "Project Not Found", f"Project file no longer exists:\n{path_str}")
            return
        if not p.is_file():
            QMessageBox.warning(mw, "Project Not Found", f"Project file no longer exists:\n{p}")
            return
        if p.name == "project.carbondock.json":
            label = p.parent.name
        elif p.suffix.lower() == ".cdock":
            label = p.stem
        else:
            label = p.name
        mode = target_mode or mw._ui_mode
        mw.loading_overlay.show_loading(f"Opening {label}…", "Loading structures & results…")

        def _load_bg() -> Project:
            proj = load_project(p)
            if proj.target is not None and proj.target.source_path:
                tp = Path(proj.target.source_path)
                if tp.is_file():
                    try:
                        StructureInfo.from_cache(tp)
                        extract_pdb_hetnam(tp)
                    except Exception:  # noqa: BLE001
                        pass
            return proj

        def _done(proj: Project) -> None:
            try:
                self.on_project_loaded(proj, sync_ui=False, source_path=p)
                mw.set_ui_mode(mode, persist=False)
                has_poses = any(lig.target_poses or lig.engine_poses for lig in proj.ligands)
                if mode == "basic":
                    mw.basic_autopilot.go_to_screen(2 if has_poses else 0)
                else:
                    mw.go_to_step(7 if has_poses else 0)
                mw._update_header_badges()
                mw._update_step_statuses()
                mw.activity_log.append_log("success", f"Loaded project: {p}")
            finally:
                mw.loading_overlay.hide_loading()

        def _err(err: str) -> None:
            mw.loading_overlay.hide_loading()
            QMessageBox.critical(mw, "Failed to Open Project", err.splitlines()[0] if err else "Unknown error")

        worker = FunctionWorker("open_project_path", _load_bg)
        mw._running_workers.add(worker)
        worker.signals.finished.connect(lambda proj: (mw._running_workers.discard(worker), _done(proj)))
        worker.signals.error.connect(lambda err: (mw._running_workers.discard(worker), _err(err)))
        mw.thread_pool.start(worker)

    def open_recent_project(self, path_str: str) -> None:
        self.open_project_path(path_str, target_mode="advanced")

    def on_project_created(self, project: Project, target_mode: str | None = None) -> None:
        mw = self._mw
        raw_engines = mw.step2_engines.selected_engines()
        engines = [e if isinstance(e, DockingProgram) else DockingProgram(e) for e in raw_engines]
        if engines:
            project.selected_engines = list(engines)
            project.program = engines[0]
        project.consensus_method = mw.step2_engines.consensus_method()
        mw.project = project
        mw._cocrystal_names = {}
        mw._target_boxes.clear()
        mw._offtarget_boxes.clear()
        mw._last_adv_setup_step = None
        mw._advanced_steps_dirty = True
        self.record_recent_project(project)
        log_project_event("created", name=project.name, path=project.work_dir)
        mode = target_mode or mw._ui_mode
        if target_mode is not None:
            mw.set_ui_mode(mode, persist=True)
            if mode == "basic":
                mw.basic_autopilot.go_to_screen(0)
            else:
                mw.go_to_step(1)
        else:
            self.sync_all_steps_from_project()
            mw.go_to_step(1)

    def on_project_loaded(
        self,
        project: Project,
        *,
        sync_ui: bool = True,
        source_path: Path | str | None = None,
    ) -> None:
        mw = self._mw
        mw.project = project
        mw._cocrystal_names = {}
        mw._last_adv_setup_step = None
        if project.target_box.center and project.target_box.size:
            mw._target_boxes = {lig.id: project.target_box for lig in project.ligands}
        mw._advanced_steps_dirty = True
        if sync_ui:
            self.sync_all_steps_from_project()
        else:
            mw._dirty_steps = set(range(8))
        self.record_recent_project(project, source_path)
        log_project_event("loaded", name=project.name, path=project.work_dir)
        if project.target is not None and project.target.source_path:
            self.trigger_cocrystal_name_lookup(Path(project.target.source_path))

    def sync_all_steps_from_project(self) -> None:
        mw = self._mw
        mw.step1_project.set_project(mw.project)
        mw.step2_engines.set_project(mw.project)
        mw.step3_receptor.set_project(mw.project)
        mw.step4_ligands.set_project(mw.project)
        mw.step5_prep.set_project(mw.project)
        mw.step6_pocket.set_project(mw.project)
        mw.step7_run.refresh_from_project(mw.project)
        mw.basic_autopilot.set_project(mw.project)
        if mw._cocrystal_names:
            mw.step6_pocket.set_cocrystal_names(mw._cocrystal_names)
            mw.basic_autopilot.set_cocrystal_names(mw._cocrystal_names)
        mw.results_tab.set_project(mw.project)
        mw._dirty_steps.clear()
        mw._advanced_steps_dirty = False
        mw._update_header_badges()
        mw._update_step_statuses()

    # ------------------------------------------------------------------
    # Co-Crystal CCD Name Lookup
    # ------------------------------------------------------------------

    def on_cocrystal_lookup_state(self, fetching: bool, message: str) -> None:
        mw = self._mw
        mw.basic_autopilot.set_ccd_lookup_status(fetching, message)
        mw.step6_pocket.set_ccd_lookup_status(fetching, message)
        if fetching and message:
            mw.activity_log.append_log("process", message)

    def trigger_cocrystal_name_lookup(self, pdb_path: Path | None) -> None:
        mw = self._mw
        if pdb_path is None or not pdb_path.is_file():
            mw._cocrystal_lookup_state.emit(False, "")
            return
        local_names = extract_pdb_hetnam(pdb_path)
        if local_names:
            self.on_cocrystal_names_ready(local_names)
        if mw._skip_online_ccd_lookup:
            mw._cocrystal_lookup_state.emit(False, "")
            return

        mw._cocrystal_lookup_state.emit(True, "Fetching co-crystal ligand chemical name(s)...")
        state_sig = mw._cocrystal_lookup_state

        def _fetch_names() -> dict[str, str]:
            try:
                lig_hets = StructureInfo.from_cache(pdb_path).classify_hetatms()["ligands"]
                codes = sorted({h.res_name.strip().upper() for h in lig_hets if h.res_name.strip()})
                resolved: dict[str, str] = {}
                for code in codes:
                    name = resolve_cocrystal_name(code, pdb_path, allow_online=True, timeout=3.0)
                    if name:
                        resolved[code] = name
                return resolved
            finally:
                state_sig.emit(False, "")

        worker = FunctionWorker("ccd_name_lookup", _fetch_names)
        worker.signals.finished.connect(lambda res: mw._cocrystal_names_ready.emit(res) if res else None)
        worker.signals.error.connect(lambda _err: state_sig.emit(False, ""))
        mw.thread_pool.start(worker)

    def on_cocrystal_names_ready(self, names: dict[str, str]) -> None:
        mw = self._mw
        if not isinstance(names, dict) or not names:
            return
        mw._cocrystal_names.update({str(k).upper(): str(v) for k, v in names.items() if k and v})
        mw.step6_pocket.set_cocrystal_names(mw._cocrystal_names)
        mw.basic_autopilot.set_cocrystal_names(mw._cocrystal_names)

    # ------------------------------------------------------------------
    # Basic (Autopilot) Input Handlers
    # ------------------------------------------------------------------

    def on_basic_receptor_file(self, path_str: str) -> None:
        mw = self._mw
        if mw.project is None:
            return
        if mw.step3_receptor._project is not mw.project:
            mw.step3_receptor.set_project(mw.project)
        mw.step3_receptor.load_receptor_path(Path(path_str), is_offtarget=False)
        mw._advanced_steps_dirty = True
        mw.basic_autopilot.refresh_from_project(mw.project)

    def on_basic_fetch_receptor(self, code: str) -> None:
        mw = self._mw
        if mw.project is None:
            return
        raw = code.strip()
        if not raw:
            return
        dest = mw.project.receptors_dir

        def _fetch() -> Path:
            if is_pdb_code(raw):
                return fetch_pdb_from_rcsb(raw, dest)
            if is_uniprot_id(raw):
                return fetch_alphafold_from_ebi(raw, dest)
            raise ValueError(f"Unrecognized identifier '{raw}'. Enter a 4-char PDB ID or UniProt ID.")

        def _done(path: Path) -> None:
            if mw.step3_receptor._project is not mw.project:
                mw.step3_receptor.set_project(mw.project)
            mw.step3_receptor.load_receptor_path(Path(path), is_offtarget=False)
            mw._advanced_steps_dirty = True
            mw.basic_autopilot.refresh_from_project(mw.project)
            mw.activity_log.append_log("success", f"Fetched receptor: {Path(path).name}")

        worker = FunctionWorker("basic_fetch_receptor", _fetch)
        mw._submit_worker(worker, busy_message=f"Fetching receptor {raw}...", on_finished=_done)

    def on_basic_cocrystal_changed(self, selection: str) -> None:
        mw = self._mw
        if mw.project is None or mw.project.target is None or not selection:
            return
        mw.project.target_box.mode = BoxMode.HETERO
        mw.project.target_box.selection = selection
        mw.project.target.water_reference_selection = selection
        mw.step6_pocket.sync_reference_selection(selection, switch_to_hetero=True)
        mw.basic_autopilot.refresh_from_project(mw.project)

    def on_basic_pocket_config_changed(self, box: object, backend: str, rank: int) -> None:
        mw = self._mw
        _ = (backend, rank)
        if mw.project is None or not isinstance(box, DockingBox):
            return
        mw.project.target_box = box
        if box.mode == BoxMode.HETERO and box.selection:
            mw.project.reference_ligand_selection = box.selection
            mw.step6_pocket.sync_reference_selection(box.selection, switch_to_hetero=True)
        mw._advanced_steps_dirty = True

    def on_basic_add_cocrystal_to_ligands(self, selection: str) -> None:
        mw = self._mw
        if mw.project is None or mw.project.target is None or not selection:
            return
        src = Path(mw.project.target.source_path)
        if not src.is_file():
            return
        try:
            info = StructureInfo.from_cache(src)
            safe_tag = selection.replace(":", "_")
            out_pdb = mw.project.receptors_dir / f"{mw.project.target.name}_cocrystal_{safe_tag}.pdb"
            info.extract_het_ligand(selection, out_pdb)
            mw.project.reference_ligand = out_pdb
            mw.project.reference_ligand_selection = selection
            mw.project.target.water_reference_selection = selection
            self.on_reference_ligand_set(out_pdb)
        except Exception as exc:  # noqa: BLE001
            mw.activity_log.append_log("warning", f"Could not extract co-crystal {selection}: {exc}")
        mw.basic_autopilot.refresh_from_project(mw.project)

    def on_basic_redock_toggled(self, checked: bool) -> None:
        if checked:
            sel = str(self._mw.basic_autopilot.cocrystal_combo.currentData() or "").strip()
            if sel:
                self.on_basic_add_cocrystal_to_ligands(sel)

    def on_basic_ligand_files(self, paths: list[str]) -> None:
        mw = self._mw
        if mw.project is None or not paths:
            return
        if mw.step4_ligands._project is not mw.project:
            mw.step4_ligands.set_project(mw.project)
        mw.step4_ligands.ingest_paths([Path(p) for p in paths])
        mw._advanced_steps_dirty = True
        mw.basic_autopilot.refresh_from_project(mw.project)

    def on_basic_smiles_import(self, text: str) -> None:
        mw = self._mw
        if mw.project is None or not text.strip():
            return
        if mw.step4_ligands._project is not mw.project:
            mw.step4_ligands.set_project(mw.project)
        mw.step4_ligands.smiles_text.setPlainText(text)
        mw.step4_ligands._commit_pasted_smiles()
        mw._advanced_steps_dirty = True
        mw.basic_autopilot.refresh_from_project(mw.project)

    def on_basic_ligands_cleared(self) -> None:
        mw = self._mw
        if mw.project is None:
            return
        if mw.step4_ligands._project is not mw.project:
            mw.step4_ligands.set_project(mw.project)
        mw.step4_ligands._clear_all()
        mw._advanced_steps_dirty = True
        mw.basic_autopilot.refresh_from_project(mw.project)

    # ------------------------------------------------------------------
    # Advanced Step Change Handlers
    # ------------------------------------------------------------------

    def on_engines_changed(self, engines: list[DockingProgram]) -> None:
        mw = self._mw
        coerced = [e if isinstance(e, DockingProgram) else DockingProgram(e) for e in engines]
        if mw.project is not None and coerced:
            mw.project.selected_engines = list(coerced)
            mw.project.program = coerced[0]
        mw._update_header_badges()
        mw._update_step_statuses()
        mw.step7_run.refresh_from_project(mw.project)

    def on_consensus_changed(self, method: str, rmsd_cutoff: float) -> None:
        self._mw.results_tab.set_consensus_method(method, rmsd_cutoff=rmsd_cutoff)

    def on_receptor_updated(self) -> None:
        mw = self._mw
        mw._update_step_statuses()
        mw.step5_prep.refresh_from_project(mw.project)
        mw.step6_pocket.set_project(mw.project)
        mw.basic_autopilot.refresh_from_project(mw.project)
        if mw.project is not None and mw.project.target is not None and mw.project.target.source_path:
            self.trigger_cocrystal_name_lookup(Path(mw.project.target.source_path))
        if mw._ui_mode == "advanced" and mw.step_stack.currentIndex() in (2, 5):
            mw._refresh_right_inspector_for_step(mw.step_stack.currentIndex())

    def on_reference_ligand_set(self, ref_path: Path) -> None:
        mw = self._mw
        if mw.project is not None:
            if mw.step4_ligands._project is not mw.project:
                mw.step4_ligands.set_project(mw.project)
            added = mw.step4_ligands.add_reference_ligand_if_missing(Path(ref_path))
            if mw.project.ligands:
                annotate_tanimoto_vs_reference(mw.project.ligands, ref_path)
            mw.step3_receptor.refresh_reference_buttons()
            mw.step4_ligands.refresh_ligand_table()
            mw.step5_prep.refresh_from_project(mw.project)
            mw.step6_pocket.set_project(mw.project)
            if mw.project.reference_ligand_selection:
                mw.step6_pocket.sync_reference_selection(
                    mw.project.reference_ligand_selection,
                    switch_to_hetero=True,
                )
            mw.step7_run.refresh_from_project(mw.project)
            if added:
                mw.activity_log.append_log(
                    "success",
                    f"Co-crystal ligand '{Path(ref_path).name}' set as redocking reference and added to Step 4 Ligands.",
                )
        mw._update_step_statuses()

    def on_ligands_changed(self) -> None:
        mw = self._mw
        mw._update_step_statuses()
        mw.step5_prep.refresh_from_project(mw.project)
        mw.step7_run.refresh_from_project(mw.project)
        mw.basic_autopilot.refresh_from_project(mw.project)
        if mw.project is not None and hasattr(mw.results_tab, "sync_ligand_names"):
            mw.results_tab.sync_ligand_names(mw.project)

    def on_boxes_ready(
        self,
        target_boxes: dict[str, DockingBox],
        offtarget_boxes: dict[str, DockingBox],
    ) -> None:
        mw = self._mw
        mw._target_boxes = target_boxes
        mw._offtarget_boxes = offtarget_boxes
        mw._update_step_statuses()
        mw.step7_run.refresh_from_project(mw.project)
        mw.go_to_step(6)

    # ------------------------------------------------------------------
    # Header Badges, Stepper Statuses & Workspace Reset
    # ------------------------------------------------------------------

    def update_header_badges(self) -> None:
        mw = self._mw
        mw.top_header.set_project_info(mw.project.name if mw.project else None)
        engines = mw.step2_engines.selected_engines()
        eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in engines]
        if len(eng_names) >= 2:
            mw.top_header.set_engine_badge(f"Consensus • {len(eng_names)} Engines", consensus=True)
        elif len(eng_names) == 1:
            mw.top_header.set_engine_badge(f"Single • {eng_names[0]}", consensus=False)
        else:
            mw.top_header.set_engine_badge("No Engine Selected", consensus=False)

    def update_step_statuses(self) -> None:
        mw = self._mw
        proj = mw.project
        if proj is None:
            mw.stepper_rail.set_step_status(0, "pending", "")
            engines = mw.step2_engines.selected_engines()
            mw.stepper_rail.set_step_status(
                1,
                "done" if engines else "warning",
                f"{len(engines)} selected" if engines else "Pick engine",
            )
            for idx in range(2, 8):
                mw.stepper_rail.set_step_status(idx, "pending", "")
            return

        mw.stepper_rail.set_step_status(0, "done", proj.name)
        engines = proj.effective_engines()
        eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in engines]
        mw.stepper_rail.set_step_status(
            1,
            "done" if eng_names else "warning",
            f"Consensus ({len(eng_names)})" if len(eng_names) >= 2 else (eng_names[0] if eng_names else "Pick engine"),
        )
        if proj.target is not None:
            has_warn = bool(proj.target.health_warnings)
            mw.stepper_rail.set_step_status(
                2,
                "warning" if has_warn else "done",
                f"{proj.target.name}" + (" (warn)" if has_warn else ""),
            )
        else:
            mw.stepper_rail.set_step_status(2, "pending", "")

        n_lig = len(proj.ligands)
        n_chiral = sum(1 for lig in proj.ligands if lig.descriptors.unspecified_chiral_centers > 0)
        mw.stepper_rail.set_step_status(
            3,
            ("warning" if n_chiral > 0 else "done") if n_lig > 0 else "pending",
            (f"{n_lig} lig" + (f" • {n_chiral} chiral?" if n_chiral else "")) if n_lig > 0 else "",
        )

        ready_n = sum(1 for lig in proj.ligands if lig.status in {LigandStatus.READY, LigandStatus.COMPLETED})
        fail_n = sum(1 for lig in proj.ligands if lig.status == LigandStatus.FAILED)
        rec_ready = proj.target is not None and proj.target.prepared_pdbqt is not None and Path(proj.target.prepared_pdbqt).is_file()
        if rec_ready and ready_n > 0:
            mw.stepper_rail.set_step_status(4, "warning" if fail_n else "done", f"{ready_n}/{n_lig} ready")
        elif fail_n:
            mw.stepper_rail.set_step_status(4, "error", f"{fail_n} failed")
        else:
            mw.stepper_rail.set_step_status(4, "pending", "")

        has_box = bool(mw._target_boxes) or (proj.target_box.center is not None and proj.target_box.size is not None)
        mw.stepper_rail.set_step_status(5, "done" if has_box else "pending", "Box ready" if has_box else "")

        done_n = sum(1 for lig in proj.ligands if lig.status == LigandStatus.COMPLETED)
        if done_n > 0:
            mw.stepper_rail.set_step_status(6, "done", f"{done_n}/{n_lig} done")
            mw.stepper_rail.set_step_status(7, "done", f"{done_n} ranked")
        else:
            mw.stepper_rail.set_step_status(6, "pending", "")
            mw.stepper_rail.set_step_status(7, "pending", "")

    def reset_for_new_docking(self) -> None:
        mw = self._mw
        if mw._active_workers > 0:
            reply = QMessageBox.question(
                mw,
                "Tasks Running",
                "Background tasks are still running. Cancel them and reset?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            mw._cancel_event.set()
        mw.project = None
        mw._cocrystal_names = {}
        mw._target_boxes.clear()
        mw._offtarget_boxes.clear()
        for step in (
            mw.step1_project,
            mw.step2_engines,
            mw.step3_receptor,
            mw.step4_ligands,
            mw.step5_prep,
            mw.step6_pocket,
            mw.step7_run,
        ):
            step.reset()
        mw.basic_autopilot.set_project(None)
        mw.results_tab.set_project(None)
        mw.stepper_rail.reset_statuses()
        self.update_header_badges()
        mw.show_start_lobby()
        mw.activity_log.append_log("info", "Workspace reset — returned to Start Lobby.")
