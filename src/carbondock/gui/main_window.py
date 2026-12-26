"""Main PySide6 application window with the unified 8-step CarbonDock guided shell."""

from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Any, Callable

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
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
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_alphafold_from_ebi,
    fetch_pdb_from_rcsb,
    is_pdb_code,
    is_uniprot_id,
    resolve_cocrystal_name,
)
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.autopilot import evaluate_autopilot_plan
from carbondock.core.config import CarbonDockConfig, VinaConfig
from carbondock.core.installer import build_install_plan
from carbondock.core.logging_setup import log_project_event
from carbondock.core.models import (
    BoxMode,
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
)
from carbondock.core.paths import ToolRegistry
from carbondock.core.pipeline import (
    PipelineCallbacks,
    build_docking_engine,
    prepare_project,
    run_autopilot_pipeline,
    run_docking_pipeline,
)
from carbondock.core.project_io import load_project, save_project
from carbondock.core.runner import TaskRunner
from carbondock.gui.about_dialog import _AboutDialog
from carbondock.gui.activity_log import ActivityLogBar
from carbondock.gui.basic_autopilot import BasicAutopilotWidget
from carbondock.gui.busy_indicator import LoadingOverlayWidget, set_animations_enabled
from carbondock.gui.environment_dialog import (
    _OPTIONAL_TOOLS,
    _EnvironmentTab,
    _InstallProgressDialog,
)
from carbondock.gui.icons import svg_icon
from carbondock.gui.results_panel import ResultsTab
from carbondock.gui.right_inspector import RightMolecularInspector
from carbondock.gui.selection_store import SelectionStore
from carbondock.gui.settings_panel import SettingsTab
from carbondock.gui.start_lobby import StartLobbyWidget
from carbondock.gui.stepper_rail import STEP_DEFINITIONS, StepperRail
from carbondock.gui.steps import (
    EnginesStepWidget,
    LigandsStepWidget,
    PocketBoxStepWidget,
    PrepQCStepWidget,
    ProjectStepWidget,
    ReceptorStepWidget,
    RunDockingStepWidget,
)
from carbondock.gui.theme import apply_theme, get_palette, load_app_icon, normalize_theme
from carbondock.gui.top_header import TopHeaderBar
from carbondock.gui.workers import FunctionWorker

__all__ = [
    "MainWindow",
    "_AboutDialog",
    "_EnvironmentTab",
    "_InstallProgressDialog",
    "_OPTIONAL_TOOLS",
]


class MainWindow(QMainWindow):
    """Unified 8-step CarbonDock PySide6 MainWindow."""

    _batch_progress = Signal(int, int, str)
    _live_log = Signal(str, str)
    _busy_progress = Signal(int, int, str)
    _cocrystal_names_ready = Signal(object)  # dict[str, str]
    _cocrystal_lookup_state = Signal(bool, str)  # (fetching, message)
    _autopilot_stage = Signal(int, str, str)  # (stage_idx, state, detail)
    _autopilot_progress = Signal(int)

    def __init__(self, config: CarbonDockConfig | None = None) -> None:
        super().__init__()
        self.config = config or CarbonDockConfig.load()
        self.tools = ToolRegistry.from_config(self.config)
        self.project: Project | None = None
        self.selection = SelectionStore(self)
        self._target_boxes: dict[str, DockingBox] = {}
        self._offtarget_boxes: dict[str, DockingBox] = {}
        self._cocrystal_names: dict[str, str] = {}
        self._skip_online_ccd_lookup = os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        self._ui_mode = "advanced" if self.config.ui.ui_mode == "advanced" else "basic"
        self._basic_3d_visible = False
        self._in_lobby = True
        self._advanced_steps_dirty = True
        self._dirty_steps: set[int] = set()
        self._inspector_user_override: bool | None = None
        _dock_pref = str(getattr(self.config.ui, "inspector_dock", "right") or "right").lower()
        self._inspector_dock_mode: str = _dock_pref if _dock_pref in {"right", "left", "bottom", "float"} else "right"
        self._inspector_float_dlg: QDialog | None = None
        set_animations_enabled(bool(getattr(self.config.ui, "animations_enabled", True)))
        self._cancel_event = threading.Event()
        self._runners_lock = threading.Lock()
        self._active_runners: set[TaskRunner] = set()
        self._active_workers = 0
        self._running_workers: set[FunctionWorker] = set()
        self.thread_pool = QThreadPool.globalInstance()

        self.setWindowTitle(f"CarbonDock v{__version__} — Medicinal Chemistry Docking & Analysis Workbench")
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        screen = QApplication.primaryScreen()
        if screen is not None:
            ag = screen.availableGeometry()
            self.resize(min(1340, max(1024, ag.width() - 40)), min(840, max(660, ag.height() - 60)))
        else:
            self.resize(1280, 780)

        central = QWidget(self)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Slim Top Header Bar
        self.top_header = TopHeaderBar(central)
        root_layout.addWidget(self.top_header)

        # 2. Vertical Splitter: (Start Lobby / Basic Autopilot / Advanced 8-Step) above (Activity Log Bar)
        self.main_splitter = QSplitter(Qt.Orientation.Vertical, central)
        self.main_splitter.setChildrenCollapsible(False)

        self.workspace_stack = QStackedWidget(self.main_splitter)
        self.workspace_stack.setObjectName("workspace_stack")
        self.workspace_stack.setMinimumHeight(180)
        self.workspace_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)

        # Page 0: Start Lobby
        self.start_lobby = StartLobbyWidget(self.config, self.workspace_stack)
        self.workspace_stack.addWidget(self.start_lobby)

        # Page 1: Basic (Autopilot) 3-Screen Workflow
        self.basic_autopilot = BasicAutopilotWidget(self.config, self.tools, self.workspace_stack)
        self.workspace_stack.addWidget(self.basic_autopilot)

        # Page 2: Advanced 8-Step Workbench (40px horizontal stage bar on top)
        self.advanced_workspace = QWidget(self.workspace_stack)
        self.advanced_workspace.setObjectName("advanced_workspace")
        ws_lay = QVBoxLayout(self.advanced_workspace)
        ws_lay.setContentsMargins(0, 0, 0, 0)
        ws_lay.setSpacing(0)

        self.stepper_rail = StepperRail(self.advanced_workspace)
        ws_lay.addWidget(self.stepper_rail)

        content_col = QWidget(self.advanced_workspace)
        content_col.setMinimumWidth(480)
        content_col.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        c_lay = QVBoxLayout(content_col)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)

        self.step_stack = QStackedWidget(content_col)
        self.step_stack.setMinimumWidth(0)
        self.step_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.step1_project = ProjectStepWidget(self.config, self.step_stack)
        self.step2_engines = EnginesStepWidget(self.config, self.tools, self.step_stack)
        self.step3_receptor = ReceptorStepWidget(self.config, self.step_stack)
        self.step4_ligands = LigandsStepWidget(self.config, self.step_stack)
        self.step5_prep = PrepQCStepWidget(self.config, self.step_stack)
        self.step6_pocket = PocketBoxStepWidget(self.config, self.tools, self.step_stack)
        self.step7_run = RunDockingStepWidget(self.config, self.step_stack)

        self._adv_results_host = QWidget(self.step_stack)
        self._adv_results_host.setObjectName("advanced_results_host")
        self._adv_results_layout = QVBoxLayout(self._adv_results_host)
        self._adv_results_layout.setContentsMargins(0, 0, 0, 0)
        self._adv_results_layout.setSpacing(0)
        self.results_tab = ResultsTab(self._adv_results_host, config=self.config)
        self._adv_results_layout.addWidget(self.results_tab, 1)

        for w in (
            self.step1_project,
            self.step2_engines,
            self.step3_receptor,
            self.step4_ligands,
            self.step5_prep,
            self.step6_pocket,
            self.step7_run,
            self._adv_results_host,
        ):
            self.step_stack.addWidget(w)
        c_lay.addWidget(self.step_stack, 1)

        # Slim step footer (Back / Next navigation)
        self.step_footer = QFrame(content_col)
        self.step_footer.setProperty("step_footer", True)
        self.step_footer.setFixedHeight(42)
        f_lay = QHBoxLayout(self.step_footer)
        f_lay.setContentsMargins(16, 4, 16, 4)
        self.back_btn = QPushButton("Back", self.step_footer)
        self.back_btn.setObjectName("step_footer_back")
        self.back_btn.setProperty("header_btn", "bordered")
        self.step_indicator_lbl = QLabel("Step 1 of 8 — Project", self.step_footer)
        self.step_indicator_lbl.setProperty("role", "muted")
        self.next_btn = QPushButton("Next", self.step_footer)
        self.next_btn.setObjectName("step_footer_next")
        self.next_btn.setProperty("variant", "primary")
        self.next_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        f_lay.addWidget(self.back_btn)
        f_lay.addStretch(1)
        f_lay.addWidget(self.step_indicator_lbl)
        f_lay.addStretch(1)
        f_lay.addWidget(self.next_btn)
        c_lay.addWidget(self.step_footer)

        self._adv_content_col = content_col
        self.advanced_v_splitter = QSplitter(Qt.Orientation.Vertical, self.advanced_workspace)
        self.advanced_v_splitter.setObjectName("advanced_v_splitter")
        self.advanced_v_splitter.setChildrenCollapsible(False)

        self.advanced_splitter = QSplitter(Qt.Orientation.Horizontal, self.advanced_v_splitter)
        self.advanced_splitter.setObjectName("advanced_splitter")
        self.advanced_splitter.setChildrenCollapsible(False)
        self.advanced_splitter.addWidget(content_col)

        self.right_inspector = RightMolecularInspector(self.advanced_splitter)
        self.right_inspector.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.advanced_splitter.addWidget(self.right_inspector)
        self.advanced_splitter.setStretchFactor(0, 3)
        self.advanced_splitter.setStretchFactor(1, 2)
        self.advanced_splitter.setSizes([860, 560])
        self.right_inspector.hide()

        self.advanced_v_splitter.addWidget(self.advanced_splitter)
        ws_lay.addWidget(self.advanced_v_splitter, 1)
        self.workspace_stack.addWidget(self.advanced_workspace)
        self.loading_overlay = LoadingOverlayWidget(self.workspace_stack)
        self.main_splitter.addWidget(self.workspace_stack)

        # 3. Minimized 32 px Bottom Activity Log Bar + Expandable Drawer
        self.activity_log = ActivityLogBar(self.main_splitter)
        self.log_dock = self.activity_log  # compatibility alias
        self.main_splitter.addWidget(self.activity_log)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 0)
        root_layout.addWidget(self.main_splitter, 1)

        self.setCentralWidget(central)

        # Lazy-initialized secondary dialogs (created on first open to keep startup fast)
        self._settings_tab: SettingsTab | None = None
        self._env_tab: _EnvironmentTab | None = None

        self._wire_signals()
        self.top_header.set_animations_enabled(bool(getattr(self.config.ui, "animations_enabled", True)))
        self._apply_ui_theme(self.config.ui.theme)
        self._mount_results_tab(self._ui_mode)
        if self._inspector_dock_mode in {"left", "bottom"}:
            self._set_inspector_dock_mode(self._inspector_dock_mode, persist=False)
        self.show_start_lobby()
        self._update_detected_engines_footer()
        self._update_header_badges()
        self._update_step_statuses()

    @property
    def settings_tab(self) -> SettingsTab:
        if self._settings_tab is None:
            self._settings_tab = SettingsTab(self.config, self)
            self._settings_tab.hide()
            self._settings_tab.config_changed.connect(self._on_config_changed)
        return self._settings_tab

    @property
    def env_tab(self) -> _EnvironmentTab:
        if self._env_tab is None:
            self._env_tab = _EnvironmentTab(self.config, self.tools, self)
            self._env_tab.hide()
            self._env_tab.tools_updated.connect(self._on_env_tools_updated)
            self._env_tab.apply_theme_icons(normalize_theme(self.config.ui.theme))
        return self._env_tab

    def _on_env_tools_updated(self) -> None:
        self.step2_engines.refresh_availability(self.tools)
        self._update_detected_engines_footer()

    def _update_detected_engines_footer(self) -> None:
        statuses: list[tuple[str, bool]] = []
        detected: list[str] = []
        for label, key in (
            ("AutoDock Vina", "vina"),
            ("Smina", "smina"),
            ("GNINA", "gnina"),
            ("AutoDock4", "autodock4"),
            ("PyMOL", "pymol"),
        ):
            found = False
            try:
                found = self.tools.resolve_tool(key) is not None
            except Exception:  # noqa: BLE001
                found = False
            statuses.append((label, found))
            if found:
                detected.append(label)
        for label, mod in (("RDKit", "rdkit"), ("PLIP", "plip"), ("ProLIF", "prolif")):
            found = False
            try:
                __import__(mod)
                found = True
            except Exception:  # noqa: BLE001
                found = False
            statuses.append((label, found))
            if found:
                detected.append(label)
        self.top_header.set_detected_tools(statuses)
        self.start_lobby.set_detected_engines(detected)

    def _install_component_interactive(self, component: str) -> None:
        self.env_tab.install_component_interactive(component)

    def _wire_signals(self) -> None:
        # Top Header Bar
        self.top_header.settings_requested.connect(self._open_settings_dialog)
        self.top_header.environment_requested.connect(self._open_environment_dialog)
        self.top_header.theme_toggled.connect(self._toggle_theme)
        self.top_header.reset_requested.connect(self._reset_for_new_docking)
        self.top_header.about_requested.connect(self._show_about_dialog)
        self.top_header.mode_changed.connect(self._on_header_mode_changed)
        self.top_header.lobby_requested.connect(self.show_start_lobby)
        self.top_header.animations_toggled.connect(self._on_animations_toggled)

        # Start Lobby
        self.start_lobby.project_created.connect(self._on_lobby_project_created)
        self.start_lobby.project_opened.connect(self._on_lobby_project_opened)
        self.start_lobby.mode_preference_changed.connect(self._on_lobby_mode_pref_changed)
        self.start_lobby.guided_example_requested.connect(self._launch_guided_example)
        self.start_lobby.tutorials_guide_requested.connect(self._open_tutorials_guide)

        # Basic (Autopilot) 3-screen workflow
        self.basic_autopilot.receptor_file_selected.connect(self._on_basic_receptor_file)
        self.basic_autopilot.receptor_fetch_requested.connect(self._on_basic_fetch_receptor)
        self.basic_autopilot.cocrystal_changed.connect(self._on_basic_cocrystal_changed)
        self.basic_autopilot.add_cocrystal_requested.connect(self._on_basic_add_cocrystal_to_ligands)
        self.basic_autopilot.redock_ref_toggled.connect(self._on_basic_redock_toggled)
        self.basic_autopilot.ligand_files_selected.connect(self._on_basic_ligand_files)
        self.basic_autopilot.smiles_import_requested.connect(self._on_basic_smiles_import)
        self.basic_autopilot.ligands_cleared.connect(self._on_basic_ligands_cleared)
        self.basic_autopilot.run_autopilot_requested.connect(self._run_autopilot)
        self.basic_autopilot.cancel_requested.connect(self._cancel_active)
        self.basic_autopilot.switch_to_advanced_requested.connect(lambda: self.set_ui_mode("advanced"))

        # Track 3D viewer preference in Basic mode
        self.results_tab.toggle_3d_btn.toggled.connect(self._on_results_3d_toggled)

        # Navigation
        self.stepper_rail.step_selected.connect(self.go_to_step)
        self.stepper_rail.inspector_toggled.connect(self._on_inspector_toggled)
        self.back_btn.clicked.connect(lambda: self.go_to_step(self.step_stack.currentIndex() - 1))
        self.next_btn.clicked.connect(lambda: self.go_to_step(self.step_stack.currentIndex() + 1))

        # Right molecular inspector & SelectionStore sync
        self.right_inspector.residue_clicked.connect(self._on_inspector_residue_clicked)
        self.right_inspector.dock_mode_requested.connect(self._set_inspector_dock_mode)
        self.right_inspector.inspector_closed_requested.connect(lambda: self._on_inspector_toggled(False))
        self.selection.ligand_changed.connect(self._on_selection_ligand_changed)

        # Activity log drawer resize in splitter
        self.activity_log.drawer_toggled.connect(self._on_log_drawer_toggled)
        self.activity_log.animations_stopped.connect(lambda: self._on_animations_toggled(False))
        self.loading_overlay.animations_stopped.connect(lambda: self._on_animations_toggled(False))
        self.activity_log.animations_stopped.connect(lambda: self._on_animations_toggled(False))

        # Step 1
        self.step1_project.project_created.connect(self._on_project_created)
        self.step1_project.open_project_requested.connect(self._open_recent_project)
        self.step1_project.config_default_saved.connect(self._on_config_changed)
        self.step1_project.log_message.connect(self.activity_log.append_log)

        # Step 2
        self.step2_engines.engines_changed.connect(self._on_engines_changed)
        self.step2_engines.consensus_changed.connect(self._on_consensus_changed)
        self.step2_engines.config_default_saved.connect(self._on_config_changed)
        self.step2_engines.open_environment_requested.connect(self._open_environment_dialog)
        self.step2_engines.log_message.connect(self.activity_log.append_log)

        # Step 3
        self.step3_receptor.receptor_updated.connect(self._on_receptor_updated)
        self.step3_receptor.reference_ligand_set.connect(self._on_reference_ligand_set)
        self.step3_receptor.install_component_requested.connect(self._install_component_interactive)
        self.step3_receptor.config_default_saved.connect(self._on_config_changed)
        self.step3_receptor.log_message.connect(self.activity_log.append_log)

        # Step 4
        self.step4_ligands.ligands_changed.connect(self._on_ligands_changed)
        self.step4_ligands.ligand_selected.connect(self.selection.set_ligand)
        self.step4_ligands.reference_ligand_set.connect(self._on_reference_ligand_set)
        self.step4_ligands.config_default_saved.connect(self._on_config_changed)
        self.step4_ligands.log_message.connect(self.activity_log.append_log)

        # Step 5
        self.step5_prep.prepare_requested.connect(lambda: self._run_preparation(failed_only=False))
        self.step5_prep.reprepare_failed_requested.connect(lambda: self._run_preparation(failed_only=True))
        self.step5_prep.ligand_selected.connect(self.selection.set_ligand)
        self.step5_prep.config_default_saved.connect(self._on_config_changed)
        self.step5_prep.log_message.connect(self.activity_log.append_log)

        # Step 6
        self.step6_pocket.boxes_ready.connect(self._on_boxes_ready)
        self.step6_pocket.box_preview_changed.connect(self._on_pocket_preview_changed)
        self.step6_pocket.preview_box_requested.connect(self._preview_box_in_pymol)
        self.step6_pocket.install_component_requested.connect(self._install_component_interactive)
        self.step6_pocket.config_default_saved.connect(self._on_config_changed)
        self.step6_pocket.log_message.connect(self.activity_log.append_log)
        try:
            self.step6_pocket.detect_btn.clicked.disconnect(self.step6_pocket.detect_pockets)
        except (TypeError, RuntimeError):
            pass
        self.step6_pocket.detect_btn.clicked.connect(self._detect_pockets_async)

        # Step 7
        self.step7_run.start_docking_requested.connect(lambda: self._run_docking(rerun_failed_only=False))
        self.step7_run.rerun_failed_requested.connect(lambda: self._run_docking(rerun_failed_only=True))
        self.step7_run.cancel_requested.connect(self._cancel_active)
        self.step7_run.config_default_saved.connect(self._on_config_changed)
        self.step7_run.log_message.connect(self.activity_log.append_log)

        # Step 8
        self.results_tab.project_loaded.connect(self._on_project_loaded)
        self.results_tab.run_plip_pose_requested.connect(self._run_plip_single)
        self.results_tab.run_plip_batch_requested.connect(self._run_plip_batch)
        self.results_tab.open_pymol_requested.connect(self._open_pymol)
        self.results_tab.open_pymol_consensus_requested.connect(self._open_pymol_consensus)
        self.results_tab.compute_redock_rmsd_requested.connect(self._compute_redock_rmsd)
        self.results_tab.open_pymol_redock_requested.connect(self._open_pymol_redock)
        self.results_tab.new_docking_requested.connect(self._reset_for_new_docking)
        self.results_tab.pose_context_changed.connect(self._on_results_pose_context_changed)
        self.results_tab.install_component_requested.connect(self._install_component_interactive)
        self.results_tab.config_default_saved.connect(self._on_config_changed)
        self.results_tab.log_message.connect(self.activity_log.append_log)

        # Worker signals
        self._batch_progress.connect(self._on_docking_progress)
        self._live_log.connect(self.activity_log.append_log)
        self._busy_progress.connect(self._on_busy_progress)
        self._cocrystal_names_ready.connect(self._on_cocrystal_names_ready)
        self._cocrystal_lookup_state.connect(self._on_cocrystal_lookup_state)
        self._autopilot_stage.connect(self.basic_autopilot.set_run_stage)
        self._autopilot_progress.connect(self.basic_autopilot.run_progress.setValue)

    # ------------------------------------------------------------------
    # Dual-UI Workspace Switching (Start Lobby / Basic Autopilot / Advanced)
    # ------------------------------------------------------------------

    def _on_results_3d_toggled(self, visible: bool) -> None:
        if self._ui_mode == "basic":
            self._basic_3d_visible = bool(visible)

    def _mount_results_tab(self, mode: str) -> None:
        normalized = "advanced" if mode == "advanced" else "basic"
        if normalized == "advanced":
            if self.results_tab.parent() is not self._adv_results_host:
                self.results_tab.setParent(self._adv_results_host)
            if self._adv_results_layout.indexOf(self.results_tab) < 0:
                self._adv_results_layout.addWidget(self.results_tab, 1)
            self.results_tab.show()
            self.results_tab.set_3d_toggle_available(False)
            self.right_inspector.mount_3d_viewer(self.results_tab.viewer_3d)
            self.results_tab.viewer_3d.show()
        else:
            self.results_tab.reclaim_3d_viewer()
            self.basic_autopilot.mount_results_widget(self.results_tab)
            self.results_tab.set_3d_toggle_available(True)
            self.results_tab.set_3d_viewer_visible(self._basic_3d_visible)

    def _on_animations_toggled(self, enabled: bool) -> None:
        flag = bool(enabled)
        set_animations_enabled(flag)
        self.config.ui.animations_enabled = flag
        self.config.save()
        self.top_header.set_animations_enabled(flag)
        self.activity_log.set_busy(self._active_workers > 0)

    def _on_inspector_float_closed(self) -> None:
        if self._inspector_dock_mode != "float":
            return
        self._set_inspector_dock_mode("right", persist=True)

    def _set_inspector_dock_mode(self, mode: str, *, persist: bool = True) -> None:
        target = mode if mode in {"right", "left", "bottom", "float"} else "right"
        self._inspector_dock_mode = target
        if persist:
            self.config.ui.inspector_dock = target
            self.config.save()

        # Close/detach floating window when docking back into main workspace
        if target != "float" and self._inspector_float_dlg is not None:
            dlg = self._inspector_float_dlg
            self._inspector_float_dlg = None
            self.right_inspector.setParent(self.advanced_splitter)
            dlg.blockSignals(True)
            dlg.close()
            dlg.deleteLater()

        was_visible = self.right_inspector.isVisible() or (
            self._inspector_user_override is True
        ) or (
            self._inspector_user_override is None
            and self._ui_mode == "advanced"
            and self.step_stack.currentIndex() in {2, 3, 4, 5, 7}
        )

        if target == "float":
            if self._inspector_float_dlg is None:
                dlg = QDialog(self)
                dlg.setObjectName("inspector_float_dialog")
                dlg.setWindowTitle("CarbonDock — Molecular Inspector (3D + 2D)")
                dlg.resize(560, 760)
                d_lay = QVBoxLayout(dlg)
                d_lay.setContentsMargins(0, 0, 0, 0)
                d_lay.setSpacing(0)
                self.right_inspector.setParent(dlg)
                d_lay.addWidget(self.right_inspector, 1)
                dlg.finished.connect(lambda _r=0: self._on_inspector_float_closed())
                self._inspector_float_dlg = dlg
            self.right_inspector.set_dock_orientation("float")
            self.right_inspector.setVisible(True)
            if was_visible or self._ui_mode == "advanced":
                self._inspector_float_dlg.show()
                self._inspector_float_dlg.raise_()
        elif target == "bottom":
            self.advanced_v_splitter.addWidget(self.right_inspector)
            self.advanced_v_splitter.setStretchFactor(0, 3)
            self.advanced_v_splitter.setStretchFactor(1, 2)
            self.right_inspector.set_dock_orientation("bottom")
            self.right_inspector.setVisible(was_visible)
            if was_visible:
                total_h = max(600, self.advanced_v_splitter.height())
                self.advanced_v_splitter.setSizes([int(total_h * 0.58), max(240, int(total_h * 0.42))])
        else:
            if target == "left":
                self.advanced_splitter.insertWidget(0, self.right_inspector)
                self.advanced_splitter.setStretchFactor(0, 2)
                self.advanced_splitter.setStretchFactor(1, 3)
                total_w = max(900, self.advanced_splitter.width())
                self.advanced_splitter.setSizes([max(340, int(total_w * 0.36)), max(480, int(total_w * 0.64))])
            else:
                self.advanced_splitter.addWidget(self.right_inspector)
                self.advanced_splitter.setStretchFactor(0, 3)
                self.advanced_splitter.setStretchFactor(1, 2)
                total_w = max(900, self.advanced_splitter.width())
                self.advanced_splitter.setSizes([max(480, int(total_w * 0.64)), max(340, int(total_w * 0.36))])
            self.right_inspector.set_dock_orientation(target)
            self.right_inspector.setVisible(was_visible)

        if was_visible:
            self._refresh_right_inspector_for_step(self.step_stack.currentIndex())

    def _on_inspector_toggled(self, visible: bool) -> None:
        show = bool(visible)
        self._inspector_user_override = show
        if self._inspector_dock_mode == "float" and self._inspector_float_dlg is not None:
            self._inspector_float_dlg.setVisible(show)
        self.right_inspector.setVisible(show)
        self.stepper_rail.inspector_toggle_btn.blockSignals(True)
        self.stepper_rail.inspector_toggle_btn.setChecked(show)
        self.stepper_rail.inspector_toggle_btn.blockSignals(False)
        self.step4_ligands.set_inline_preview_visible(not show)
        self.stepper_rail.apply_theme(self.config.ui.theme)
        if show:
            if self._inspector_dock_mode == "float" and self._inspector_float_dlg is None:
                self._set_inspector_dock_mode("float", persist=False)
            self._refresh_right_inspector_for_step(self.step_stack.currentIndex())

    def _refresh_right_inspector_for_step(self, step_index: int) -> None:
        if step_index == 2:
            chains = self.step3_receptor._selected_chain_codes() if hasattr(self.step3_receptor, "_selected_chain_codes") else None
            self.right_inspector.show_receptor_context(self.project, selected_chains=chains)
        elif step_index in (3, 4):
            lig = self.project.get_ligand(self.selection.ligand_id) if (self.project and self.selection.ligand_id) else None
            if lig is None and self.project and self.project.ligands:
                lig = self.project.ligands[0]
            self.right_inspector.show_ligand_context(lig)
        elif step_index == 5:
            box = self.step6_pocket._to_box() if hasattr(self.step6_pocket, "_to_box") else None
            pocket = self.step6_pocket._selected_pocket() if hasattr(self.step6_pocket, "_selected_pocket") else None
            self.right_inspector.show_pocket_context(
                self.project,
                box=box,
                pocket=pocket,
                cocrystal_names=self._cocrystal_names,
            )
        elif step_index == 7:
            lig = self.results_tab._current_ligand
            poses = self.results_tab._selected_poses() if hasattr(self.results_tab, "_selected_poses") else []
            pose = poses[0] if poses else (lig.best_target_pose if lig else None)
            rep = self.results_tab._current_report
            self.right_inspector.show_results_context(self.project, lig, pose, rep)
            self.results_tab.viewer_3d.set_scene_mode("results")
        else:
            self.right_inspector.set_step_mode(step_index)

    def _on_selection_ligand_changed(self, ligand_id: str) -> None:
        if self._ui_mode != "advanced" or self.project is None:
            return
        if self.step_stack.currentIndex() in (3, 4):
            lig = self.project.get_ligand(ligand_id)
            if lig is not None:
                self.right_inspector.show_ligand_context(lig)

    def _on_pocket_preview_changed(self, box: object, pocket: object) -> None:
        if self._ui_mode != "advanced" or self.step_stack.currentIndex() != 5:
            return
        self.right_inspector.show_pocket_context(
            self.project,
            box=box if isinstance(box, DockingBox) else None,
            pocket=pocket,  # type: ignore[arg-type]
            cocrystal_names=self._cocrystal_names,
        )

    def _on_results_pose_context_changed(self, lig: object, pose: object, report: object) -> None:
        if self._ui_mode != "advanced" or self.step_stack.currentIndex() != 7:
            return
        self.right_inspector.show_results_context(
            self.project,
            lig if isinstance(lig, LigandItem) else None,
            pose if isinstance(pose, PoseResult) else None,
            report if isinstance(report, PLIPReport) else None,
        )

    def _on_inspector_residue_clicked(self, chain: str, resi: int, resn: str) -> None:
        self.selection.set_residue(chain, resi, resn)
        if resi >= 0:
            self.results_tab.viewer_3d.highlight_interaction(
                {
                    "chain": chain,
                    "resi": str(resi),
                    "resn": resn,
                    "label": f"{resn}{resi}",
                }
            )

    def show_start_lobby(self) -> None:
        self._in_lobby = True
        self.start_lobby.set_recent_projects(self.config.ui.recent_projects)
        self.start_lobby.set_selected_mode(self._ui_mode)
        self.top_header.set_ui_mode(self._ui_mode, in_lobby=True)
        self.workspace_stack.setCurrentWidget(self.start_lobby)

    def _on_lobby_mode_pref_changed(self, mode: str) -> None:
        self._ui_mode = "advanced" if mode == "advanced" else "basic"
        self.config.ui.ui_mode = self._ui_mode
        self.config.save()
        self.top_header.set_ui_mode(self._ui_mode, in_lobby=self._in_lobby)

    def _on_header_mode_changed(self, mode: str) -> None:
        if self._in_lobby and self.project is None:
            self._on_lobby_mode_pref_changed(mode)
            self.start_lobby.set_selected_mode(self._ui_mode)
            return
        self.set_ui_mode(mode, persist=True)

    def set_ui_mode(self, mode: str, *, persist: bool = True) -> None:
        normalized = "advanced" if str(mode).lower() == "advanced" else "basic"
        self._ui_mode = normalized
        if persist:
            self.config.ui.ui_mode = normalized
            self.config.save()
        self._in_lobby = False
        self.start_lobby.set_selected_mode(normalized)
        self.top_header.set_ui_mode(normalized, in_lobby=False)
        self._mount_results_tab(normalized)
        if normalized == "basic":
            self.workspace_stack.setCurrentWidget(self.basic_autopilot)
            self.basic_autopilot.set_project(self.project)
            if self._cocrystal_names:
                self.basic_autopilot.set_cocrystal_names(self._cocrystal_names)
            self.results_tab.set_project(self.project)
            self._update_header_badges()
            self._update_step_statuses()
        else:
            self.workspace_stack.setCurrentWidget(self.advanced_workspace)
            if self._advanced_steps_dirty:
                # Hydrate only the visible step immediately; other steps hydrate lazily in go_to_step()
                self._dirty_steps = set(range(8))
                self._hydrate_step_if_dirty(self.step_stack.currentIndex())
                self._advanced_steps_dirty = False
            self._update_header_badges()
            self._update_step_statuses()

    def _hydrate_step_if_dirty(self, step_index: int) -> None:
        if step_index not in self._dirty_steps:
            return
        self._dirty_steps.discard(step_index)
        if step_index == 0:
            self.step1_project.set_project(self.project)
        elif step_index == 1:
            self.step2_engines.set_project(self.project)
        elif step_index == 2:
            self.step3_receptor.set_project(self.project)
        elif step_index == 3:
            self.step4_ligands.set_project(self.project)
        elif step_index == 4:
            self.step5_prep.set_project(self.project)
        elif step_index == 5:
            self.step6_pocket.set_project(self.project)
            if self._cocrystal_names:
                self.step6_pocket.set_cocrystal_names(self._cocrystal_names)
        elif step_index == 6:
            self.step7_run.refresh_from_project(self.project)
        elif step_index == 7:
            self.results_tab.set_project(self.project)

    def _on_lobby_project_created(self, project: Project, mode: str) -> None:
        self._on_project_created(project, target_mode=mode)

    def _on_lobby_project_opened(self, project: Project, path_str: str, mode: str) -> None:
        self.loading_overlay.show_loading(f"Opening {project.name}…", "Preparing workspace view…")
        if QApplication.instance() is not None:
            QApplication.processEvents()

        def _finish_open() -> None:
            try:
                self._on_project_loaded(project, sync_ui=False)
                self._record_recent_project(project, path_str)
                self.set_ui_mode(mode, persist=True)
                if mode == "basic":
                    has_poses = any(l.target_poses or l.engine_poses for l in project.ligands)
                    self.basic_autopilot.go_to_screen(2 if has_poses else 0)
                else:
                    self.go_to_step(7 if any(l.target_poses or l.engine_poses for l in project.ligands) else 0)
                self.activity_log.append_log("success", f"Loaded project: {path_str}")
            finally:
                self.loading_overlay.hide_loading()

        QTimer.singleShot(15, _finish_open)

    def go_to_step(self, index: int) -> None:
        clamped = max(0, min(self.step_stack.count() - 1, index))
        if self.workspace_stack.currentWidget() is not self.advanced_workspace or self._in_lobby:
            self._in_lobby = False
            self._ui_mode = "advanced"
            self.top_header.set_ui_mode("advanced", in_lobby=False)
            self._mount_results_tab("advanced")
            self.workspace_stack.setCurrentWidget(self.advanced_workspace)
        self._hydrate_step_if_dirty(clamped)
        self.step_stack.setCurrentIndex(clamped)
        self.stepper_rail.set_current_step(clamped)
        self.selection.set_step(clamped)
        title = STEP_DEFINITIONS[clamped][0]
        self.step_indicator_lbl.setText(f"Step {clamped + 1} of 8 — {title}")
        self.back_btn.setEnabled(clamped > 0)
        self.next_btn.setEnabled(clamped < self.step_stack.count() - 1)
        if clamped == 4:
            self.step5_prep.refresh_from_project(self.project)
        elif clamped == 5:
            self.step6_pocket.set_project(self.project)
        elif clamped == 6:
            self.step7_run.refresh_from_project(self.project)

        default_show = clamped in {2, 3, 4, 5, 7}
        show_insp = self._inspector_user_override if self._inspector_user_override is not None else default_show
        if self._inspector_dock_mode == "float" and self._inspector_float_dlg is not None:
            self._inspector_float_dlg.setVisible(show_insp)
        elif show_insp and self._inspector_dock_mode == "float" and self._inspector_float_dlg is None:
            self._set_inspector_dock_mode("float", persist=False)
        self.right_inspector.setVisible(show_insp)
        self.step4_ligands.set_inline_preview_visible(not show_insp)
        self.stepper_rail.inspector_toggle_btn.blockSignals(True)
        self.stepper_rail.inspector_toggle_btn.setChecked(show_insp)
        self.stepper_rail.inspector_toggle_btn.blockSignals(False)
        self.stepper_rail.apply_theme(self.config.ui.theme)
        if show_insp:
            self._refresh_right_inspector_for_step(clamped)
        else:
            self.right_inspector.set_step_mode(clamped)

    def _on_log_drawer_toggled(self, expanded: bool) -> None:
        from PySide6.QtCore import QTimer

        def _apply() -> None:
            avail = self.main_splitter.height()
            if avail <= 0:
                avail = max(320, self.height() - self.top_header.height())
            if expanded:
                drawer_h = min(260, max(150, int(avail * 0.34)))
                top_h = max(160, avail - drawer_h)
                self.main_splitter.setSizes([top_h, drawer_h])
            else:
                self.main_splitter.setSizes(
                    [max(160, avail - ActivityLogBar.BAR_HEIGHT), ActivityLogBar.BAR_HEIGHT]
                )

        _apply()
        QTimer.singleShot(0, _apply)

    def _launch_guided_example(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        candidates = (
            repo_root / "Doc" / "Tutorials" / "IV_Box_Builder" / "4uwh.pdb",
            repo_root / "Doc" / "Tutorials" / "II_Off-Target_Docking" / "4uwh.pdb",
        )
        pdb_path = next((p for p in candidates if p.is_file()), None)
        if pdb_path is None:
            QMessageBox.information(
                self,
                "Guided Example Unavailable",
                "Bundled 4UWH tutorial structure was not found in Doc/Tutorials.",
            )
            return
        from carbondock.core.project_io import create_project_dirs

        mode = self.start_lobby.selected_mode()
        base_dir = Path(self.config.project.default_directory or (Path.home() / "CarbonDock_Projects")).expanduser()
        self.start_lobby.set_loading(True, "Loading 4UWH guided example…")
        if QApplication.instance() is not None:
            QApplication.processEvents()

        def _prep_example() -> Project:
            proj = Project(
                name="Guided_4UWH_Example",
                location=base_dir,
                mode=DockingMode.BATCH,
                ph=float(self.config.project.default_ph),
            )
            create_project_dirs(proj, rename_existing=True)
            save_project(proj)
            StructureInfo.from_cache(pdb_path)
            extract_pdb_hetnam(pdb_path)
            return proj

        worker = FunctionWorker("launch_guided_example", _prep_example)
        self._running_workers.add(worker)

        def _done(proj: Project) -> None:
            self._running_workers.discard(worker)
            try:
                self._on_project_created(proj, target_mode=mode)
                if mode == "basic":
                    self._on_basic_receptor_file(str(pdb_path))
                else:
                    self.step3_receptor.load_receptor_path(pdb_path)
                    self.go_to_step(2)
                self.activity_log.append_log("success", f"Loaded guided example: {pdb_path.name}", source="App")
            finally:
                self.start_lobby.set_loading(False)

        def _err(err: str) -> None:
            self._running_workers.discard(worker)
            self.start_lobby.set_loading(False)
            QMessageBox.critical(self, "Guided Example Failed", err.splitlines()[0] if err else "Unknown error")

        worker.signals.finished.connect(_done)
        worker.signals.error.connect(_err)
        self.thread_pool.start(worker)

    def _open_tutorials_guide(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        guide = repo_root / "Doc" / "Tutorials" / "README.md"
        if guide.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide)))
        else:
            QMessageBox.information(self, "Tutorials Guide", f"Tutorials README not found at:\n{guide}")

    def _open_settings_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Global Default Settings (config.json)")
        dlg.resize(840, 640)
        lay = QVBoxLayout(dlg)
        self.settings_tab.apply_config(self.config)
        self.settings_tab.apply_theme(self.config.ui.theme)
        self.settings_tab.setParent(dlg)
        self.settings_tab.show()
        lay.addWidget(self.settings_tab, 1)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("Close", dlg)
        close_btn.clicked.connect(dlg.accept)
        close_row.addWidget(close_btn)
        lay.addLayout(close_row)
        dlg.exec()
        self.settings_tab.setParent(self)
        self.settings_tab.hide()

    def _open_environment_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Environment & Tool Diagnostics")
        dlg.resize(960, 620)
        lay = QVBoxLayout(dlg)
        self.env_tab.refresh()
        self.env_tab.setParent(dlg)
        self.env_tab.show()
        lay.addWidget(self.env_tab, 1)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("Close", dlg)
        close_btn.clicked.connect(dlg.accept)
        close_row.addWidget(close_btn)
        lay.addLayout(close_row)
        dlg.exec()
        self.env_tab.setParent(self)
        self.env_tab.hide()

    def _show_about_dialog(self) -> None:
        _AboutDialog(self, theme_name=self.config.ui.theme).exec()

    def _toggle_theme(self) -> None:
        next_theme = "light" if normalize_theme(self.config.ui.theme) == "dark" else "dark"
        self.config.ui.theme = next_theme
        self.config.save()
        if self._settings_tab is not None:
            self._settings_tab.apply_config(self.config)
        self._apply_ui_theme(next_theme)

    def _apply_ui_theme(self, theme_name: str) -> None:
        app = QApplication.instance()
        resolved = apply_theme(app if isinstance(app, QApplication) else self, theme_name)
        self.top_header.apply_theme(resolved)
        self.start_lobby.apply_theme(resolved)
        self.basic_autopilot.apply_theme(resolved)
        self.stepper_rail.apply_theme(resolved)
        self.activity_log.apply_theme(resolved)
        self.loading_overlay.apply_theme(resolved)
        self.step1_project.apply_theme(resolved)
        self.step2_engines.apply_theme(resolved)
        self.step3_receptor.apply_theme(resolved)
        self.step4_ligands.apply_theme(resolved)
        self.step5_prep.apply_theme(resolved)
        self.step6_pocket.apply_theme(resolved)
        self.step7_run.apply_theme(resolved)
        p = get_palette(resolved)
        self.back_btn.setIcon(svg_icon("arrow-left", color=p["muted"], size=13, theme=resolved))
        self.next_btn.setIcon(svg_icon("arrow-right", color=p["primary_text"], size=13, theme=resolved))
        self.results_tab.apply_theme(resolved)
        self.right_inspector.apply_theme(resolved)
        if self._ui_mode == "advanced" and self.right_inspector.isVisible():
            self._refresh_right_inspector_for_step(self.step_stack.currentIndex())
        if self._env_tab is not None:
            self._env_tab.apply_theme_icons(resolved)
        if self._settings_tab is not None:
            self._settings_tab.apply_theme(resolved)

    def _update_header_badges(self) -> None:
        self.top_header.set_project_info(self.project.name if self.project else None)
        engines = self.step2_engines.selected_engines()
        eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in engines]
        if len(eng_names) >= 2:
            self.top_header.set_engine_badge(f"Consensus • {len(eng_names)} Engines", consensus=True)
        elif len(eng_names) == 1:
            self.top_header.set_engine_badge(f"Single • {eng_names[0]}", consensus=False)
        else:
            self.top_header.set_engine_badge("No Engine Selected", consensus=False)

    def _update_step_statuses(self) -> None:
        proj = self.project
        if proj is None:
            self.stepper_rail.set_step_status(0, "pending", "")
            engines = self.step2_engines.selected_engines()
            self.stepper_rail.set_step_status(
                1,
                "done" if engines else "warning",
                f"{len(engines)} selected" if engines else "Pick engine",
            )
            for idx in range(2, 8):
                self.stepper_rail.set_step_status(idx, "pending", "")
            return

        self.stepper_rail.set_step_status(0, "done", proj.name)
        engines = proj.effective_engines()
        eng_names = [e.value if isinstance(e, DockingProgram) else str(e) for e in engines]
        self.stepper_rail.set_step_status(
            1,
            "done" if eng_names else "warning",
            f"Consensus ({len(eng_names)})" if len(eng_names) >= 2 else (eng_names[0] if eng_names else "Pick engine"),
        )
        if proj.target is not None:
            has_warn = bool(proj.target.health_warnings)
            self.stepper_rail.set_step_status(
                2,
                "warning" if has_warn else "done",
                f"{proj.target.name}" + (" (warn)" if has_warn else ""),
            )
        else:
            self.stepper_rail.set_step_status(2, "pending", "")

        n_lig = len(proj.ligands)
        n_chiral = sum(1 for l in proj.ligands if l.descriptors.unspecified_chiral_centers > 0)
        if n_lig > 0:
            self.stepper_rail.set_step_status(
                3,
                "warning" if n_chiral > 0 else "done",
                f"{n_lig} lig" + (f" • {n_chiral} chiral?" if n_chiral else ""),
            )
        else:
            self.stepper_rail.set_step_status(3, "pending", "")

        ready_n = sum(1 for l in proj.ligands if l.status in {LigandStatus.READY, LigandStatus.COMPLETED})
        fail_n = sum(1 for l in proj.ligands if l.status == LigandStatus.FAILED)
        rec_ready = proj.target is not None and proj.target.prepared_pdbqt is not None and Path(proj.target.prepared_pdbqt).is_file()
        if rec_ready and ready_n > 0:
            self.stepper_rail.set_step_status(4, "warning" if fail_n else "done", f"{ready_n}/{n_lig} ready")
        elif fail_n:
            self.stepper_rail.set_step_status(4, "error", f"{fail_n} failed")
        else:
            self.stepper_rail.set_step_status(4, "pending", "")

        has_box = bool(self._target_boxes) or (proj.target_box.center is not None and proj.target_box.size is not None)
        self.stepper_rail.set_step_status(5, "done" if has_box else "pending", "Box ready" if has_box else "")

        done_n = sum(1 for l in proj.ligands if l.status == LigandStatus.COMPLETED)
        if done_n > 0:
            self.stepper_rail.set_step_status(6, "done", f"{done_n}/{n_lig} done")
            self.stepper_rail.set_step_status(7, "done", f"{done_n} ranked")
        else:
            self.stepper_rail.set_step_status(6, "pending", "")
            self.stepper_rail.set_step_status(7, "pending", "")

    def _record_recent_project(self, project: Project | None, explicit_path: Path | str | None = None) -> None:
        target = Path(explicit_path) if explicit_path is not None else (project.manifest_path if project else None)
        if target is None:
            return
        self.config.add_recent_project(target)
        self.config.save()
        self.step1_project.set_recent_projects(self.config.ui.recent_projects)
        self.start_lobby.set_recent_projects(self.config.ui.recent_projects)

    def _open_recent_project(self, path_str: str) -> None:
        p = Path(path_str)
        if not p.is_file():
            QMessageBox.warning(self, "Project Not Found", f"Project file no longer exists:\n{p}")
            return
        self.loading_overlay.show_loading(f"Opening {p.parent.name if p.name == 'project.carbondock.json' else p.name}…", "Loading structures & results…")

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
                self._on_project_loaded(proj, sync_ui=False)
                self._record_recent_project(proj, p)
                self._dirty_steps = set(range(8))
                self.go_to_step(7)
                self._update_header_badges()
                self._update_step_statuses()
                self.activity_log.append_log("success", f"Loaded project: {p}")
            finally:
                self.loading_overlay.hide_loading()

        def _err(err: str) -> None:
            self.loading_overlay.hide_loading()
            QMessageBox.critical(self, "Failed to Open Project", err.splitlines()[0] if err else "Unknown error")

        worker = FunctionWorker("open_recent_project", _load_bg)
        self._running_workers.add(worker)
        worker.signals.finished.connect(lambda proj: (self._running_workers.discard(worker), _done(proj)))
        worker.signals.error.connect(lambda err: (self._running_workers.discard(worker), _err(err)))
        self.thread_pool.start(worker)

    def _detect_pockets_async(self) -> None:
        proj = self.project
        if self.step6_pocket._target_info is None or proj is None:
            QMessageBox.warning(self, "Receptor Required", "Load a Target receptor in Step 3 first.")
            return
        from carbondock.chemistry.pockets import detect_and_rank_pockets

        backend = str(self.step6_pocket.backend_combo.currentData() or self.step6_pocket.backend_combo.currentText())
        detect_pdb = self.step6_pocket._target_info.path
        if proj.target and proj.target.prepared_pdb:
            prep_p = Path(proj.target.prepared_pdb)
            if prep_p.is_file():
                detect_pdb = prep_p
        ligs = list(proj.ligands)
        tools = self.tools
        self.loading_overlay.show_loading("Detecting Binding Pockets…", f"Running backend: {backend}")

        def _run() -> list[Any]:
            return detect_and_rank_pockets(detect_pdb, ligands=ligs, backend=backend, tools=tools)

        def _done(pockets: list[Any]) -> None:
            try:
                self.step6_pocket.apply_detected_pockets(pockets)
                self._refresh_right_inspector_for_step(5)
            finally:
                self.loading_overlay.hide_loading()

        def _err(err_txt: str) -> None:
            self.loading_overlay.hide_loading()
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
                msg = QMessageBox(self)
                msg.setIcon(QMessageBox.Icon.Warning)
                msg.setWindowTitle("Pocket Backend Not Installed")
                msg.setText(err_txt.splitlines()[0] if err_txt else "Backend missing.")
                install_btn = msg.addButton("Install Now...", QMessageBox.ButtonRole.AcceptRole)
                msg.addButton(QMessageBox.StandardButton.Cancel)
                msg.exec()
                if msg.clickedButton() is install_btn:
                    self._install_component_interactive(missing_key)
            else:
                QMessageBox.warning(self, "Pocket Detection Failed", err_txt.splitlines()[0] if err_txt else "Unknown error")

        worker = FunctionWorker("detect_pockets", _run)
        self._running_workers.add(worker)
        worker.signals.finished.connect(lambda pks: (self._running_workers.discard(worker), _done(pks)))
        worker.signals.error.connect(lambda err: (self._running_workers.discard(worker), _err(err)))
        self.thread_pool.start(worker)

    def _on_project_created(self, project: Project, target_mode: str | None = None) -> None:
        raw_engines = self.step2_engines.selected_engines()
        engines = [e if isinstance(e, DockingProgram) else DockingProgram(e) for e in raw_engines]
        if engines:
            project.selected_engines = list(engines)
            project.program = engines[0]
        project.consensus_method = self.step2_engines.consensus_method()
        self.project = project
        self._cocrystal_names = {}
        self._target_boxes.clear()
        self._offtarget_boxes.clear()
        self._advanced_steps_dirty = True
        self._record_recent_project(project)
        log_project_event("created", name=project.name, path=project.work_dir)
        mode = target_mode or self._ui_mode
        if target_mode is not None:
            self.set_ui_mode(mode, persist=True)
            if mode == "basic":
                self.basic_autopilot.go_to_screen(0)
            else:
                self.go_to_step(1)
        else:
            self._sync_all_steps_from_project()
            self.go_to_step(1)

    def _on_project_loaded(self, project: Project, *, sync_ui: bool = True) -> None:
        self.project = project
        self._cocrystal_names = {}
        if project.target_box.center and project.target_box.size:
            self._target_boxes = {lig.id: project.target_box for lig in project.ligands}
        self._advanced_steps_dirty = True
        if sync_ui:
            self._sync_all_steps_from_project()
        else:
            self._dirty_steps = set(range(8))
        self._record_recent_project(project)
        log_project_event("loaded", name=project.name, path=project.work_dir)
        if project.target is not None and project.target.source_path:
            self._trigger_cocrystal_name_lookup(Path(project.target.source_path))

    def _sync_all_steps_from_project(self) -> None:
        self.step1_project.set_project(self.project)
        self.step2_engines.set_project(self.project)
        self.step3_receptor.set_project(self.project)
        self.step4_ligands.set_project(self.project)
        self.step5_prep.set_project(self.project)
        self.step6_pocket.set_project(self.project)
        self.step7_run.refresh_from_project(self.project)
        self.basic_autopilot.set_project(self.project)
        if self._cocrystal_names:
            self.step6_pocket.set_cocrystal_names(self._cocrystal_names)
            self.basic_autopilot.set_cocrystal_names(self._cocrystal_names)
        self.results_tab.set_project(self.project)
        self._dirty_steps.clear()
        self._advanced_steps_dirty = False
        self._update_header_badges()
        self._update_step_statuses()

    def _on_cocrystal_lookup_state(self, fetching: bool, message: str) -> None:
        self.basic_autopilot.set_ccd_lookup_status(fetching, message)
        self.step6_pocket.set_ccd_lookup_status(fetching, message)
        if fetching and message:
            self.activity_log.append_log("process", message)

    def _trigger_cocrystal_name_lookup(self, pdb_path: Path | None) -> None:
        if pdb_path is None or not pdb_path.is_file():
            self._cocrystal_lookup_state.emit(False, "")
            return
        local_names = extract_pdb_hetnam(pdb_path)
        if local_names:
            self._on_cocrystal_names_ready(local_names)
        if self._skip_online_ccd_lookup:
            self._cocrystal_lookup_state.emit(False, "")
            return

        self._cocrystal_lookup_state.emit(True, "Fetching co-crystal ligand chemical name(s)...")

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
                self._cocrystal_lookup_state.emit(False, "")

        worker = FunctionWorker("ccd_name_lookup", _fetch_names)
        worker.signals.finished.connect(lambda res: self._cocrystal_names_ready.emit(res) if res else None)
        worker.signals.error.connect(lambda _err: self._cocrystal_lookup_state.emit(False, ""))
        self.thread_pool.start(worker)

    def _on_cocrystal_names_ready(self, names: dict[str, str]) -> None:
        if not isinstance(names, dict) or not names:
            return
        self._cocrystal_names.update({str(k).upper(): str(v) for k, v in names.items() if k and v})
        self.step6_pocket.set_cocrystal_names(self._cocrystal_names)
        self.basic_autopilot.set_cocrystal_names(self._cocrystal_names)

    # ------------------------------------------------------------------
    # Basic (Autopilot) Input Handlers & End-to-End Pipeline
    # ------------------------------------------------------------------

    def _on_basic_receptor_file(self, path_str: str) -> None:
        if self.project is None:
            return
        if self.step3_receptor._project is not self.project:
            self.step3_receptor.set_project(self.project)
        self.step3_receptor.load_receptor_path(Path(path_str), is_offtarget=False)
        self._advanced_steps_dirty = True
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_fetch_receptor(self, code: str) -> None:
        if self.project is None:
            return
        raw = code.strip()
        if not raw:
            return
        dest = self.project.receptors_dir

        def _fetch() -> Path:
            if is_pdb_code(raw):
                return fetch_pdb_from_rcsb(raw, dest)
            if is_uniprot_id(raw):
                return fetch_alphafold_from_ebi(raw, dest)
            raise ValueError(f"Unrecognized identifier '{raw}'. Enter a 4-char PDB ID or UniProt ID.")

        def _done(path: Path) -> None:
            if self.step3_receptor._project is not self.project:
                self.step3_receptor.set_project(self.project)
            self.step3_receptor.load_receptor_path(Path(path), is_offtarget=False)
            self._advanced_steps_dirty = True
            self.basic_autopilot.refresh_from_project(self.project)
            self.activity_log.append_log("success", f"Fetched receptor: {Path(path).name}")

        worker = FunctionWorker("basic_fetch_receptor", _fetch)
        self._submit_worker(worker, busy_message=f"Fetching receptor {raw}...", on_finished=_done)

    def _on_basic_cocrystal_changed(self, selection: str) -> None:
        if self.project is None or self.project.target is None or not selection:
            return
        self.project.target_box.mode = BoxMode.HETERO
        self.project.target_box.selection = selection
        self.project.target.water_reference_selection = selection
        self.step6_pocket.sync_reference_selection(selection, switch_to_hetero=True)
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_add_cocrystal_to_ligands(self, selection: str) -> None:
        if self.project is None or self.project.target is None or not selection:
            return
        src = Path(self.project.target.source_path)
        if not src.is_file():
            return
        try:
            info = StructureInfo.from_cache(src)
            safe_tag = selection.replace(":", "_")
            out_pdb = self.project.receptors_dir / f"{self.project.target.name}_cocrystal_{safe_tag}.pdb"
            info.extract_het_ligand(selection, out_pdb)
            self.project.reference_ligand = out_pdb
            self.project.reference_ligand_selection = selection
            self.project.target.water_reference_selection = selection
            self._on_reference_ligand_set(out_pdb)
        except Exception as exc:  # noqa: BLE001
            self.activity_log.append_log("warning", f"Could not extract co-crystal {selection}: {exc}")
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_redock_toggled(self, checked: bool) -> None:
        if checked:
            sel = str(self.basic_autopilot.cocrystal_combo.currentData() or "").strip()
            if sel:
                self._on_basic_add_cocrystal_to_ligands(sel)

    def _on_basic_ligand_files(self, paths: list[str]) -> None:
        if self.project is None or not paths:
            return
        if self.step4_ligands._project is not self.project:
            self.step4_ligands.set_project(self.project)
        self.step4_ligands.ingest_paths([Path(p) for p in paths])
        self._advanced_steps_dirty = True
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_smiles_import(self, text: str) -> None:
        if self.project is None or not text.strip():
            return
        if self.step4_ligands._project is not self.project:
            self.step4_ligands.set_project(self.project)
        self.step4_ligands.smiles_text.setPlainText(text)
        self.step4_ligands._commit_pasted_smiles()
        self._advanced_steps_dirty = True
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_ligands_cleared(self) -> None:
        if self.project is None:
            return
        if self.step4_ligands._project is not self.project:
            self.step4_ligands.set_project(self.project)
        self.step4_ligands._clear_all()
        self._advanced_steps_dirty = True
        self.basic_autopilot.refresh_from_project(self.project)

    def _run_autopilot(self, preset_id: str) -> None:
        proj = self.project
        if proj is None or proj.target is None or not Path(proj.target.source_path).is_file():
            QMessageBox.warning(self, "Missing Receptor", "Load or fetch a receptor structure first.")
            self.basic_autopilot.go_to_screen(0)
            return
        if not proj.ligands:
            QMessageBox.warning(self, "Missing Ligands", "Add at least one ligand file or paste SMILES first.")
            self.basic_autopilot.go_to_screen(0)
            return

        plan = evaluate_autopilot_plan(
            proj,
            self.tools,
            preset=preset_id,
            config=self.config,
            cocrystal_names=self._cocrystal_names,
            allow_online_lookup=False,
        )
        engines = [DockingProgram(e) for e in plan.engines]
        required: list[str] = []
        for eng in engines:
            required.extend(self._required_tools_for_program(eng))
        if not self._ensure_tools(required):
            self.basic_autopilot.go_to_screen(0)
            return

        proj.selected_engines = list(engines)
        proj.program = engines[0]
        proj.consensus_method = str(plan.parameter_updates.get("consensus.method", "ecr"))
        proj.parameter_provenance = dict(plan.resolved_params)
        proj.autopilot_log = [d.to_dict() for d in plan.decisions]
        save_project(proj)

        self._cancel_event.clear()
        self.basic_autopilot.reset_run_stages()
        self.basic_autopilot.set_running(True, f"Starting Autopilot ({plan.preset_id})...")

        exhaust = int(plan.parameter_updates.get("docking.exhaustiveness", 8))
        num_poses = int(plan.parameter_updates.get("docking.num_poses", 9))
        use_cache = bool(plan.parameter_updates.get("docking.use_cache", True))
        plip_top_n = int(plan.parameter_updates.get("plip.top_n_poses", 0))
        max_workers = max(1, int(self.config.batch.max_parallel_ligands))
        rmsd_cutoff = float(self.config.consensus.pose_rmsd_cutoff)
        default_box_size = float(self.config.box.default_box_size)
        box_strategy = str(self.config.batch.box_sizing)
        # Build engines on the Qt main thread (reads step2_engines widget configs safely).
        engine_impls: list[tuple[DockingProgram, Any]] = []
        for eng in engines:
            eng_impl = self._build_engine_for(eng, proj)
            eng_cfg = getattr(eng_impl, "config", None)
            if isinstance(eng_cfg, VinaConfig):
                eng_cfg.exhaustiveness = exhaust
                eng_cfg.num_poses = num_poses
            engine_impls.append((eng, eng_impl))

        # Respect any user-selected co-crystal box already set on the project.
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
        callbacks = PipelineCallbacks(
            on_log=lambda lvl, msg: self._live_log.emit(lvl, msg),
            on_progress=lambda done, _total, _txt: self._autopilot_progress.emit(done),
            on_stage=lambda idx, st, msg: self._autopilot_stage.emit(idx, st, msg),
            on_process_output=self._emit_process_output,
            on_runner_created=self._register_runner,
            on_runner_finished=self._unregister_runner,
        )

        def _autopilot_task() -> tuple[Project, list[PLIPReport]]:
            res = run_autopilot_pipeline(
                proj,
                self.config,
                engines,
                tools=self.tools,
                engine_impls=engine_impls,
                chosen_het_sel=chosen_het_sel,
                box_label_override=box_label_override,
                exhaustiveness=exhaust,
                num_poses=num_poses,
                use_cache=use_cache,
                plip_top_n=plip_top_n,
                max_workers=max_workers,
                pose_rmsd_cutoff=rmsd_cutoff,
                default_box_size=default_box_size,
                box_strategy=box_strategy,
                cancel_event=self._cancel_event,
                callbacks=callbacks,
            )
            if res.target_boxes:
                self._target_boxes = res.target_boxes
            return res.project, res.plip_reports

        def _on_autopilot_done(payload: tuple[Project, list[PLIPReport]]) -> None:
            done_proj, reports = payload
            if self._cancel_event.is_set():
                self.basic_autopilot.set_running(False, "Autopilot cancelled by user.")
                for idx in range(4):
                    if self.basic_autopilot.stage_badges[idx].text() == "Running…":
                        self.basic_autopilot.set_run_stage(idx, "skipped", "Cancelled by user.")
                self.basic_autopilot.refresh_from_project(done_proj)
                self.activity_log.append_log("warning", "Autopilot run cancelled by user.")
                return
            done_cnt = sum(1 for l in done_proj.ligands if l.status == LigandStatus.COMPLETED)
            self.basic_autopilot.set_running(
                False,
                f"Autopilot complete — {done_cnt}/{len(done_proj.ligands)} docked, {len(reports)} PLIP report(s)."
                if done_cnt > 0
                else "Autopilot finished with 0 docked ligands — check Activity Log.",
            )
            self._sync_all_steps_from_project()
            for rep in reports:
                self.results_tab.register_plip_report(rep)
            self.results_tab.refresh_ranking()
            self.basic_autopilot.refresh_from_project(done_proj)
            if done_cnt > 0 and self._ui_mode == "basic":
                self.basic_autopilot.go_to_screen(2)
            self.activity_log.append_log(
                "success" if done_cnt > 0 else "warning",
                f"Autopilot run finished: {done_cnt}/{len(done_proj.ligands)} ligand(s), {len(reports)} PLIP report(s).",
            )

        worker = FunctionWorker("autopilot_run", _autopilot_task)
        self._submit_worker(worker, busy_message="Running Autopilot...", on_finished=_on_autopilot_done)

    def _on_engines_changed(self, engines: list[DockingProgram]) -> None:
        coerced = [e if isinstance(e, DockingProgram) else DockingProgram(e) for e in engines]
        if self.project is not None and coerced:
            self.project.selected_engines = list(coerced)
            self.project.program = coerced[0]
        self._update_header_badges()
        self._update_step_statuses()
        self.step7_run.refresh_from_project(self.project)

    def _on_consensus_changed(self, method: str, rmsd_cutoff: float) -> None:
        self.results_tab.set_consensus_method(method, rmsd_cutoff=rmsd_cutoff)

    def _on_receptor_updated(self) -> None:
        self._update_step_statuses()
        self.step5_prep.refresh_from_project(self.project)
        self.step6_pocket.set_project(self.project)
        self.basic_autopilot.refresh_from_project(self.project)
        if self.project is not None and self.project.target is not None and self.project.target.source_path:
            self._trigger_cocrystal_name_lookup(Path(self.project.target.source_path))
        if self._ui_mode == "advanced" and self.step_stack.currentIndex() in (2, 5):
            self._refresh_right_inspector_for_step(self.step_stack.currentIndex())

    def _on_reference_ligand_set(self, ref_path: Path) -> None:
        if self.project is not None:
            if self.step4_ligands._project is not self.project:
                self.step4_ligands.set_project(self.project)
            added = self.step4_ligands.add_reference_ligand_if_missing(Path(ref_path))
            if self.project.ligands:
                annotate_tanimoto_vs_reference(self.project.ligands, ref_path)
            self.step3_receptor.refresh_reference_buttons()
            self.step4_ligands.refresh_ligand_table()
            self.step5_prep.refresh_from_project(self.project)
            self.step6_pocket.set_project(self.project)
            if self.project.reference_ligand_selection:
                self.step6_pocket.sync_reference_selection(
                    self.project.reference_ligand_selection,
                    switch_to_hetero=True,
                )
            self.step7_run.refresh_from_project(self.project)
            if added:
                self.activity_log.append_log(
                    "success",
                    f"Co-crystal ligand '{Path(ref_path).name}' set as redocking reference and added to Step 4 Ligands.",
                )
        self._update_step_statuses()

    def _on_ligands_changed(self) -> None:
        self._update_step_statuses()
        self.step5_prep.refresh_from_project(self.project)
        self.step7_run.refresh_from_project(self.project)
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_config_changed(self, cfg: CarbonDockConfig) -> None:
        self.config = cfg
        if self._env_tab is not None:
            self._env_tab._config = cfg
        self.step1_project.apply_config(cfg)
        self.step2_engines.apply_config(cfg)
        self.step3_receptor.apply_config(cfg)
        self.step4_ligands.apply_config(cfg)
        self.step5_prep.apply_config(cfg)
        self.step6_pocket.apply_config(cfg)
        self.step7_run.apply_config(cfg)
        self.results_tab.apply_config(cfg)
        anim_flag = bool(getattr(cfg.ui, "animations_enabled", True))
        set_animations_enabled(anim_flag)
        self.top_header.set_animations_enabled(anim_flag)
        self._apply_ui_theme(cfg.ui.theme)
        self.activity_log.append_log("info", "Global configuration updated.")

    def _on_boxes_ready(
        self,
        target_boxes: dict[str, DockingBox],
        offtarget_boxes: dict[str, DockingBox],
    ) -> None:
        self._target_boxes = target_boxes
        self._offtarget_boxes = offtarget_boxes
        self._update_step_statuses()
        self.step7_run.refresh_from_project(self.project)
        self.go_to_step(6)

    def _emit_process_output(self, *args: Any) -> None:
        if len(args) >= 2:
            task, line = str(args[0]), str(args[1]).strip()
        elif args:
            task, line = "", str(args[0]).strip()
        else:
            return
        if line:
            self._live_log.emit("process", f"[{task}] {line}" if task else line)

    def _on_busy_progress(self, done: int, total: int, message: str) -> None:
        self.activity_log.set_progress(done, total, message)
        self.step5_prep.update_progress(done, total, message)

    def _on_docking_progress(self, done: int, total: int, message: str) -> None:
        self.step7_run.update_progress(done, total, message)
        self.step7_run.refresh_from_project(self.project)
        self.activity_log.set_progress(done, total, f"Docking [{done}/{total}]: {message}")

    def _submit_worker(
        self,
        worker: FunctionWorker,
        busy_message: str | None = None,
        on_finished: Callable[[Any], None] | None = None,
    ) -> None:
        self._running_workers.add(worker)
        self._active_workers += 1
        label = busy_message or f"Running {worker.name}..."
        self.activity_log.set_progress(0, 0, label)
        self.activity_log.set_busy(True, label)
        worker.signals.log.connect(self.activity_log.append_log)

        def _handle_finished(res: Any, w: FunctionWorker = worker) -> None:
            try:
                if on_finished is not None:
                    on_finished(res)
            except Exception as exc:  # noqa: BLE001
                self.activity_log.append_log("error", f"Post-task UI update failed: {exc}")
            finally:
                self._on_worker_done(w)

        def _handle_error(err_text: str, w: FunctionWorker = worker) -> None:
            self._on_worker_error(err_text, w)

        worker.signals.error.connect(_handle_error)
        worker.signals.finished.connect(_handle_finished)
        self.thread_pool.start(worker)

    def _on_worker_done(self, worker: FunctionWorker | None = None) -> None:
        if worker is not None:
            self._running_workers.discard(worker)
        self._active_workers = max(0, self._active_workers - 1)
        if self._active_workers == 0:
            self.activity_log.clear_progress()
            self.activity_log.set_busy(False)

    def _register_runner(self, runner: TaskRunner) -> None:
        with self._runners_lock:
            self._active_runners.add(runner)

    def _unregister_runner(self, runner: TaskRunner) -> None:
        with self._runners_lock:
            self._active_runners.discard(runner)

    def _on_worker_error(self, err_text: str, worker: FunctionWorker | None = None) -> None:
        if worker is not None:
            self._running_workers.discard(worker)
        self._active_workers = max(0, self._active_workers - 1)
        if self._active_workers == 0:
            self.activity_log.clear_progress()
            self.activity_log.set_busy(False)
        self.step5_prep.set_running(False, "Preparation failed — check Activity Log.")
        self.step7_run.set_running(False, "Docking failed — check Activity Log.")
        self.basic_autopilot.set_running(False, "Execution failed — check Activity Log.")
        self.results_tab.set_plip_running(False)
        self.activity_log.append_log("error", err_text)
        QMessageBox.critical(self, "Execution Error", err_text.splitlines()[0])

    def _cancel_active(self) -> None:
        self._cancel_event.set()
        with self._runners_lock:
            runners = list(self._active_runners)
        for runner in runners:
            runner.cancel()
        self.basic_autopilot.set_running(False, "Cancelling active task...")
        self.step5_prep.status_lbl.setText("Cancelling preparation...")
        self.step7_run.status_lbl.setText("Cancelling docking...")
        self.activity_log.append_log("warning", "Cancellation requested — stopping active task(s)...")

    def _run_preparation(self, *, failed_only: bool = False) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "Missing Receptor", "Create a project (Step 1) and load a Target receptor (Step 3) first.")
            return
        if not proj.ligands:
            QMessageBox.warning(self, "Missing Ligands", "Add at least one ligand in Step 4 first.")
            return
        if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is None:
            QMessageBox.warning(self, "Missing Off-Target", "Off-Target mode requires an Off-Target receptor in Step 3.")
            return

        self._cancel_event.clear()
        proj.ph = self.step5_prep.ph_spin.value()
        ff = self.step5_prep.ff_combo.currentText()
        enum_stereo = self.step5_prep.enum_stereo_cb.isChecked() or self.step4_ligands.enum_stereo_cb.isChecked()
        max_stereo = self.step4_ligands.max_stereo_spin.value()
        protonate = self.step5_prep.protonate_cb.isChecked()
        strip_salts = self.step5_prep.strip_salts_cb.isChecked()
        tautomers = self.step5_prep.tautomers_cb.isChecked()
        prot_backend = self.step4_ligands.prot_backend_combo.currentText()
        max_workers = self.step5_prep.workers_spin.value()

        self.step5_prep.set_running(True, f"Preparing receptor(s) and {len(proj.ligands)} ligand(s)...")
        self.stepper_rail.set_step_status(4, "running", "Preparing...")

        callbacks = PipelineCallbacks(
            on_log=lambda lvl, msg: self._live_log.emit(lvl, msg),
            on_progress=lambda done, total, txt: self._busy_progress.emit(done, total, txt),
            on_runner_created=self._register_runner,
            on_runner_finished=self._unregister_runner,
        )
        skip_failed = self.config.batch.skip_failed

        def _prep_task() -> Project:
            return prepare_project(
                proj,
                self.config,
                tools=self.tools,
                ph=proj.ph,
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
                cancel_event=self._cancel_event,
                callbacks=callbacks,
            )

        worker = FunctionWorker("prepare_all", _prep_task)
        self._submit_worker(
            worker,
            busy_message=f"Preparing {len(proj.ligands)} ligand(s)...",
            on_finished=self._on_prep_finished,
        )

    def _on_prep_finished(self, proj: Project) -> None:
        self.step5_prep.set_running(False)
        self.step4_ligands.refresh_ligand_table()
        self.step5_prep.refresh_from_project(proj)
        self.step6_pocket.set_project(proj)
        self.step7_run.refresh_from_project(proj)
        self._update_step_statuses()
        if self._cancel_event.is_set():
            msg = "Preparation cancelled by user."
            self.step5_prep.status_lbl.setText(msg)
            self.activity_log.append_log("warning", msg)
            return
        ready = sum(1 for l in proj.ligands if l.status == LigandStatus.READY)
        dl_cnt = sum(1 for l in proj.ligands if l.status == LigandStatus.READY and l.protonation_backend == "dimorphite_dl")
        ob_prot_cnt = sum(1 for l in proj.ligands if l.status == LigandStatus.READY and l.protonation_backend == "obabel")
        meeko_cnt = sum(1 for l in proj.ligands if l.status == LigandStatus.READY and l.prep_backend == "meeko")
        obabel_cnt = sum(1 for l in proj.ligands if l.status == LigandStatus.READY and l.prep_backend == "obabel")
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
        self.step5_prep.status_lbl.setText(summary)
        self.activity_log.append_log("success", summary)

    def _required_tools_for_program(self, program: DockingProgram) -> list[str]:
        if program == DockingProgram.VINA:
            return ["vina"]
        if program == DockingProgram.SMINA:
            return ["smina"]
        if program == DockingProgram.GNINA:
            return ["gnina"]
        if program == DockingProgram.AD4ZN:
            return ["autodock4", "autogrid4", "AD4Zn.dat"]
        return ["autodock4", "autogrid4"]

    def _ensure_tools(self, required: list[str]) -> bool:
        dedup = list(dict.fromkeys(required))
        missing = self.tools.missing_tools(dedup)
        while missing:
            msg = QMessageBox(self)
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
                self.env_tab.install_component_interactive(target_tool)
                self.step2_engines.refresh_availability(self.tools)
            elif clicked is browse_btn:
                file_filter = "AD4Zn parameter file (AD4Zn.dat);;All Files (*)" if target_tool == "AD4Zn.dat" else "All Files (*)"
                chosen, _ = QFileDialog.getOpenFileName(self, f"Locate {target_tool}", str(Path.home()), file_filter)
                if chosen:
                    path = Path(chosen)
                    self.tools.overrides[target_tool] = path
                    self.config.tool_paths[target_tool] = str(path)
                    self.config.save()
                    self.step2_engines.refresh_availability(self.tools)
            elif clicked is scan_btn:
                folder = QFileDialog.getExistingDirectory(self, "Select Folder Containing Binaries", str(Path.home()))
                if folder:
                    found = self.tools.scan_directory(folder)
                    for k, v in found.items():
                        self.config.tool_paths[k] = str(v)
                    if found:
                        self.config.save()
                        self.step2_engines.refresh_availability(self.tools)
            missing = self.tools.missing_tools(dedup)
        return True

    def _build_engine_for(self, program: DockingProgram, proj: Project):
        return build_docking_engine(
            program,
            self.config,
            para_file=proj.para_file,
            tools=self.tools,
            cancel_event=self._cancel_event,
            on_output=self._emit_process_output,
            vina_override=self.step2_engines.build_vina_config() if program == DockingProgram.VINA else None,
            smina_override=self.step2_engines.build_smina_config() if program == DockingProgram.SMINA else None,
            gnina_override=self.step2_engines.build_gnina_config() if program == DockingProgram.GNINA else None,
            ad4_override=self.step2_engines.build_ad4_config() if program in {DockingProgram.AD4, DockingProgram.AD4ZN} else None,
        )

    def _run_docking(self, rerun_failed_only: bool) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "Not Ready", "Prepare project, receptor, and ligands first.")
            return
        engines = self.step2_engines.selected_engines()
        if not engines:
            QMessageBox.warning(self, "No Engine Selected", "Select at least one docking engine in Step 2.")
            return
        proj.selected_engines = list(engines)
        proj.program = engines[0]

        required: list[str] = []
        for eng in engines:
            required.extend(self._required_tools_for_program(eng))
        if not self._ensure_tools(required):
            return

        score_only = proj.mode == DockingMode.SCORING
        if not score_only and not self._target_boxes:
            QMessageBox.warning(self, "Search Space Missing", "Compute search space in Step 6 first.")
            return

        candidates = [
            lig
            for lig in proj.ligands
            if (lig.status == LigandStatus.FAILED if rerun_failed_only else lig.status in {LigandStatus.READY, LigandStatus.FAILED})
        ]
        if not candidates:
            QMessageBox.information(self, "Nothing to Run", "No eligible ligands to dock.")
            return

        self._cancel_event.clear()
        eng_summary = ", ".join(e.value for e in engines)
        self.step7_run.set_running(True, f"Running {eng_summary} on {len(candidates)} ligand(s)...")
        self.stepper_rail.set_step_status(6, "running", "Docking...")
        max_workers = self.step7_run.parallel_spin.value()
        skip_failed = self.step7_run.skip_failed_cb.isChecked()
        use_cache = self.step7_run.use_cache_cb.isChecked()
        auto_plip = self.step7_run.auto_plip_cb.isChecked()
        plip_top_n = self.step7_run.plip_top_n_spin.value()
        # Snapshot widget values & build engine instances on the Qt main thread.
        ecr_sigma = float(self.step2_engines.ecr_sigma())
        pose_rmsd_cutoff = float(self.step2_engines.pose_rmsd_cutoff())
        engine_impls = [(eng, self._build_engine_for(eng, proj)) for eng in engines]

        target_boxes_snap = dict(self._target_boxes)
        offtarget_boxes_snap = dict(self._offtarget_boxes)
        callbacks = PipelineCallbacks(
            on_log=lambda lvl, msg: self._live_log.emit(lvl, msg),
            on_progress=lambda done, total, txt: self._batch_progress.emit(done, total, txt),
        )

        def _dock_task() -> tuple[Project, list[PLIPReport]]:
            res = run_docking_pipeline(
                proj,
                self.config,
                engines,
                tools=self.tools,
                engine_impls=engine_impls,
                candidates=candidates,
                target_boxes=target_boxes_snap,
                offtarget_boxes=offtarget_boxes_snap,
                max_workers=max_workers,
                skip_failed=skip_failed,
                use_cache=use_cache,
                score_only=score_only,
                consensus_method=proj.consensus_method,
                ecr_sigma=ecr_sigma,
                pose_rmsd_cutoff=pose_rmsd_cutoff,
                run_plip=auto_plip,
                plip_top_n=plip_top_n,
                run_pose_audit=True,
                save=True,
                record_tools=True,
                cancel_event=self._cancel_event,
                callbacks=callbacks,
            )
            return res.project, res.plip_reports

        worker = FunctionWorker("dock_batch", _dock_task)
        self._submit_worker(
            worker,
            busy_message=f"Docking {len(candidates)} ligand(s) with {eng_summary}...",
            on_finished=self._on_docking_finished,
        )

    def _on_docking_finished(self, payload: tuple[Project, list[PLIPReport]]) -> None:
        proj, reports = payload
        self.step7_run.set_running(False, "Docking finished.")
        self.step7_run.refresh_from_project(proj)
        self.results_tab.set_project(proj)
        for rep in reports:
            self.results_tab.register_plip_report(rep)
        self._update_step_statuses()
        if self._cancel_event.is_set():
            msg = "Docking cancelled by user."
            self.step7_run.status_lbl.setText(msg)
            self.activity_log.append_log("warning", msg)
            return
        done_cnt = sum(1 for l in proj.ligands if l.status == LigandStatus.COMPLETED)
        summary = f"Docking finished: {done_cnt}/{len(proj.ligands)} completed, {len(reports)} PLIP report(s)."
        self.activity_log.append_log("success", summary)
        self.go_to_step(7)

    def _run_plip_single(self, ligand: LigandItem, pose_id: int) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        pool = list(ligand.target_poses)
        for e_poses in ligand.engine_poses.values():
            pool.extend(e_poses)
        pose = next((p for p in pool if p.pose_id == pose_id), None)
        if pose is None or pose.pdb_path is None:
            QMessageBox.warning(self, "Pose Missing", "Selected pose has no PDB file for PLIP analysis.")
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        out_dir = proj.ligand_results_dir(ligand.id) / "plip" / f"pose_{pose.pose_id:02d}"
        self.results_tab.set_plip_running(True, f"Running PLIP for {ligand.id} ({ligand.name}) pose {pose.pose_id}...")

        def _task() -> PLIPReport:
            svc = PLIPService(config=self.config.plip, tools=self.tools, cancel_event=self._cancel_event)
            rep = svc.analyze_pose(
                receptor_pdb=rec_pdb,
                ligand_pose_path=pose.pdb_path,  # type: ignore[arg-type]
                output_dir=out_dir,
                ligand_id=ligand.id,
                ligand_name=ligand.name,
                receptor_name=proj.target.name,  # type: ignore[union-attr]
                pose_id=pose.pose_id,
                project=proj,
                ligand_sdf_path=pose.sdf_path,
            )
            pose.plip_report_path = rep.xml_path
            ligand.plip_summary = rep.total_counts()
            save_project(proj)
            return rep

        def _done(rep: PLIPReport) -> None:
            self.results_tab.set_plip_running(False)
            self.results_tab.register_plip_report(rep)
            self.activity_log.append_log("success", f"PLIP complete for {ligand.id} pose {pose_id}.")

        self._submit_worker(FunctionWorker(f"plip:{ligand.id}:{pose_id}", _task), on_finished=_done)

    def _run_plip_batch(self, top_k_poses: int) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        self.results_tab.set_plip_running(True, f"Running batch PLIP (top {top_k_poses} pose(s) each)...")

        def _task() -> list[PLIPReport]:
            svc = PLIPService(config=self.config.plip, tools=self.tools, cancel_event=self._cancel_event)
            reps = svc.analyze_batch(
                proj,
                top_n_ligands=None,
                top_k_poses=top_k_poses,
                max_workers=self.config.batch.max_parallel_ligands,
            )
            save_project(proj)
            return reps

        def _done(reps: list[PLIPReport]) -> None:
            self.results_tab.set_plip_running(False)
            for rep in reps:
                self.results_tab.register_plip_report(rep)
            self.activity_log.append_log("success", f"Batch PLIP finished: {len(reps)} report(s).")

        self._submit_worker(FunctionWorker("plip_batch", _task), on_finished=_done)

    def _launch_pymol_script(self, task_name: str, pml_path: Path, label: str) -> None:
        def _done(res: object) -> None:
            ok = bool(getattr(res, "ok", False))
            if ok:
                self.activity_log.append_log("success", f"Launched PyMOL: {label} ({pml_path.name})")
            else:
                err = str(getattr(res, "error", None) or getattr(res, "stderr", None) or "Unknown PyMOL error").strip()
                self.activity_log.append_log("error", f"PyMOL launch failed ({label}): {err}")
                QMessageBox.warning(
                    self,
                    "PyMOL Launch Failed",
                    f"Could not launch PyMOL for {label}.\n\n{err[:600]}",
                )

        self._submit_worker(
            FunctionWorker(task_name, launch_pymol, pml_path, self.tools),
            busy_message=f"Launching PyMOL ({label})...",
            on_finished=_done,
        )

    def _preview_box_in_pymol(self, center: tuple[float, float, float], size: tuple[float, float, float], residues: list[str]) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "No Receptor", "Load a Target receptor first.")
            return
        if not self._ensure_tools(["pymol"]):
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pml_path = proj.work_dir / "box_preview.pml"
        generate_box_preview_pml(rec_pdb, center, size, pml_path, pocket_residues=residues or None)
        proj.record_tool("pymol")
        save_project(proj)
        self._launch_pymol_script("pymol_box", pml_path, "Search Box Preview")

    def _open_pymol(self, ligand: LigandItem, poses: list[PoseResult]) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        if not self._ensure_tools(["pymol"]):
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pose_paths: list[Path | str] = [p.pdb_path for p in poses if p.pdb_path and Path(p.pdb_path).is_file()]
        if not pose_paths:
            QMessageBox.warning(self, "No Poses", "No pose PDB files found to open in PyMOL.")
            return
        pml_path = proj.ligand_results_dir(ligand.id) / f"{ligand.name}_view.pml"
        generate_results_pml(rec_pdb, pose_paths, pml_path)
        proj.record_tool("pymol")
        save_project(proj)
        self._launch_pymol_script("pymol", pml_path, f"{ligand.name} poses")

    def _open_pymol_consensus(self, ligand: LigandItem) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        if not self._ensure_tools(["pymol"]):
            return
        engine_pose_paths: dict[str, Path | str] = {}
        for eng_name in ligand.engine_poses:
            best = ligand.best_pose_for_engine(eng_name)
            if best is not None and best.pdb_path and Path(best.pdb_path).is_file():
                engine_pose_paths[eng_name] = Path(best.pdb_path)
        if not engine_pose_paths:
            QMessageBox.warning(self, "No Poses", "No multi-engine pose files found to overlay.")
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
        self._launch_pymol_script("pymol_consensus", pml_path, f"{ligand.name} engine overlay")

    def _resolve_or_pick_reference_ligand(self, proj: Project, *, force_prompt: bool = False) -> Path | None:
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
                self,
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
                self.step3_receptor.refresh_reference_buttons()
                self.step4_ligands.refresh_ligand_table()
                return out_pdb
            # action_kind == "browse" falls through to file dialog

        chosen, _ = QFileDialog.getOpenFileName(
            self, "Select Reference Ligand", str(proj.receptors_dir), "Ligand Structures (*.pdb *.sdf *.mol2 *.mol);;All Files (*)"
        )
        if not chosen:
            return None
        proj.reference_ligand = Path(chosen)
        proj.reference_ligand_selection = ""
        self.step3_receptor.refresh_reference_buttons()
        return Path(chosen)

    def _compute_redock_rmsd(self) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "No Project", "Load or run a docking project first.")
            return
        ref_path = self._resolve_or_pick_reference_ligand(proj, force_prompt=True)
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
        self.results_tab.refresh_ranking(
            select_ligand_id=self.results_tab._current_ligand.id if self.results_tab._current_ligand else None,
            recompute_rmsd=False,
        )
        ref_label = proj.reference_ligand_selection or ref_path.name
        if rmsd_rows:
            lines = "\n".join(rmsd_rows[:10])
            QMessageBox.information(self, "Redocking RMSD Computed", f"Reference: {ref_label}\n\n{lines}")
        else:
            QMessageBox.warning(self, "No Matching Poses", f"No poses matched heavy-atom count of {ref_label}.")

    def _open_pymol_redock(self, ligand: LigandItem, poses: list[PoseResult]) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        if not self._ensure_tools(["pymol"]):
            return
        ref_path = self._resolve_or_pick_reference_ligand(proj, force_prompt=False)
        if ref_path is None:
            return
        pose_objs = [p for p in poses if p.pdb_path and Path(p.pdb_path).is_file()]
        if not pose_objs:
            QMessageBox.warning(self, "No Poses", "No pose PDB files found to align in PyMOL.")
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
        self._launch_pymol_script("pymol_redock", pml_path, f"{ligand.name} redock alignment")

    def _reset_for_new_docking(self) -> None:
        if self._active_workers > 0:
            reply = QMessageBox.question(
                self,
                "Tasks Running",
                "Background tasks are still running. Cancel them and reset?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self._cancel_event.set()
        self.project = None
        self._cocrystal_names = {}
        self._target_boxes.clear()
        self._offtarget_boxes.clear()
        self.step1_project.reset()
        self.step2_engines.reset()
        self.step3_receptor.reset()
        self.step4_ligands.reset()
        self.step5_prep.reset()
        self.step6_pocket.reset()
        self.step7_run.reset()
        self.basic_autopilot.set_project(None)
        self.results_tab.set_project(None)
        self.stepper_rail.reset_statuses()
        self._update_header_badges()
        self.show_start_lobby()
        self.activity_log.append_log("info", "Workspace reset — returned to Start Lobby.")

    def closeEvent(self, event) -> None:
        if self._active_workers > 0:
            reply = QMessageBox.question(
                self,
                "Active Background Tasks",
                "Tasks are still running. Cancel them and quit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._cancel_event.set()
        if self._inspector_float_dlg is not None:
            dlg = self._inspector_float_dlg
            self._inspector_float_dlg = None
            dlg.blockSignals(True)
            dlg.close()
        if self.project is not None:
            log_project_event("closed", name=self.project.name, path=self.project.work_dir)
        event.accept()
