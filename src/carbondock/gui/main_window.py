"""Main PySide6 application window with the unified 8-step CarbonDock guided shell."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import threading
from typing import Any, Callable

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog as QInputDialog,  # Re-exported for test patch targets.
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
from carbondock.core.config import CarbonDockConfig
from carbondock.core.logging_setup import log_project_event
from carbondock.core.models import (
    DockingBox,
    DockingProgram,
    Project,
)
from carbondock.core.paths import ToolRegistry, has_python_vina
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
from carbondock.gui.execution_controller import ExecutionController
from carbondock.gui.icons import svg_icon
from carbondock.gui.inspector_controller import InspectorController
from carbondock.gui.project_controller import ProjectController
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
from carbondock.gui.visualization_controller import VisualizationController
from carbondock.gui.workers import FunctionWorker

__all__ = [
    "MainWindow",
    "QInputDialog",
    "_AboutDialog",
    "_EnvironmentTab",
    "_InstallProgressDialog",
    "_OPTIONAL_TOOLS",
]


class MainWindow(QMainWindow):
    """Composition root for CarbonDock's Start Lobby, Basic Autopilot, and Advanced 8-step shell."""

    _batch_progress = Signal(int, int, str)
    _live_log = Signal(str, str)
    _busy_progress = Signal(int, int, str)
    _cocrystal_names_ready = Signal(object)  # dict[str, str]
    _cocrystal_lookup_state = Signal(bool, str)  # (fetching, message)
    _autopilot_stage = Signal(int, str, str)  # (stage_idx, state, detail)
    _autopilot_progress = Signal(int)
    _update_check_done = Signal(object)  # UpdateCheckResult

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
        self._basic_2d_visible = False
        self._latest_update: object | None = None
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

        # Page 2: Advanced 8-Step Workbench (46px horizontal stage bar on top)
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

        # Cohesive orchestration controllers
        self.inspector_ctrl = InspectorController(self)
        self.project_ctrl = ProjectController(self)
        self.execution_ctrl = ExecutionController(self)
        self.viz_ctrl = VisualizationController(self)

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

        is_headless_test = (
            os.environ.get("QT_QPA_PLATFORM") == "offscreen"
            or "PYTEST_CURRENT_TEST" in os.environ
        )
        if not is_headless_test:
            if not getattr(self.config.ui, "first_run_check_done", False):
                QTimer.singleShot(350, self._show_startup_environment_dialog)
            if getattr(self.config.ui, "check_updates_on_startup", True):
                QTimer.singleShot(1200, lambda: self.check_for_updates(interactive=False))

    # ------------------------------------------------------------------
    # Lazy Secondary Dialogs & Tool Availability
    # ------------------------------------------------------------------

    @property
    def settings_tab(self) -> SettingsTab:
        if self._settings_tab is None:
            self._settings_tab = SettingsTab(self.config, self)
            self._settings_tab.hide()
            self._settings_tab.config_changed.connect(self._on_config_changed)
            self._settings_tab.check_updates_requested.connect(lambda: self.check_for_updates(interactive=True))
            self._settings_tab.startup_check_requested.connect(self._show_startup_environment_dialog)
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
            try:
                found = self.tools.resolve_tool(key) is not None
                if not found and key == "vina":
                    found = has_python_vina()
            except Exception:  # noqa: BLE001
                found = False
            statuses.append((label, found))
            if found:
                detected.append(label)
        for label, found_fn in (
            ("RDKit", lambda: importlib.util.find_spec("rdkit") is not None),
            (
                "PLIP",
                lambda: importlib.util.find_spec("plip") is not None
                or self.tools.resolve_tool("plip") is not None,
            ),
            (
                "ProLIF",
                lambda: importlib.util.find_spec("prolif") is not None
                and importlib.util.find_spec("MDAnalysis") is not None,
            ),
        ):
            try:
                found = bool(found_fn())
            except Exception:  # noqa: BLE001
                found = False
            statuses.append((label, found))
            if found:
                detected.append(label)
        self.top_header.set_detected_tools(statuses)
        self.start_lobby.set_detected_engines(detected)

    def _install_component_interactive(self, component: str) -> None:
        self.env_tab.install_component_interactive(component)

    # ------------------------------------------------------------------
    # Signal Wiring
    # ------------------------------------------------------------------

    def _wire_signals(self) -> None:
        # Top Header Bar
        self.top_header.settings_requested.connect(self._open_settings_dialog)
        self.top_header.environment_requested.connect(self._open_environment_dialog)
        self.top_header.theme_toggled.connect(self._toggle_theme)
        self.top_header.reset_requested.connect(self.project_ctrl.reset_for_new_docking)
        self.top_header.about_requested.connect(self._show_about_dialog)
        self.top_header.mode_changed.connect(self._on_header_mode_changed)
        self.top_header.lobby_requested.connect(self.show_start_lobby)
        self.top_header.animations_toggled.connect(self._on_animations_toggled)
        self.top_header.update_clicked.connect(self._show_update_dialog)
        self.top_header.startup_check_requested.connect(self._show_startup_environment_dialog)

        # Start Lobby
        self.start_lobby.project_created.connect(self.project_ctrl.on_lobby_project_created)
        self.start_lobby.project_opened.connect(self.project_ctrl.on_lobby_project_opened)
        self.start_lobby.mode_preference_changed.connect(self._on_lobby_mode_pref_changed)
        self.start_lobby.guided_example_requested.connect(self.project_ctrl.launch_guided_example)
        self.start_lobby.tutorials_guide_requested.connect(self.project_ctrl.open_tutorials_guide)

        # Basic (Autopilot) 3-screen workflow
        self.basic_autopilot.receptor_file_selected.connect(self._on_basic_receptor_file)
        self.basic_autopilot.receptor_fetch_requested.connect(self.project_ctrl.on_basic_fetch_receptor)
        self.basic_autopilot.cocrystal_changed.connect(self._on_basic_cocrystal_changed)
        self.basic_autopilot.pocket_config_changed.connect(self.project_ctrl.on_basic_pocket_config_changed)
        self.basic_autopilot.add_cocrystal_requested.connect(self._on_basic_add_cocrystal_to_ligands)
        self.basic_autopilot.redock_ref_toggled.connect(self.project_ctrl.on_basic_redock_toggled)
        self.basic_autopilot.ligand_files_selected.connect(self.project_ctrl.on_basic_ligand_files)
        self.basic_autopilot.smiles_import_requested.connect(self.project_ctrl.on_basic_smiles_import)
        self.basic_autopilot.ligands_cleared.connect(self.project_ctrl.on_basic_ligands_cleared)
        self.basic_autopilot.run_autopilot_requested.connect(self._run_autopilot)
        self.basic_autopilot.cancel_requested.connect(self.execution_ctrl.cancel_active)
        self.basic_autopilot.switch_to_advanced_requested.connect(lambda: self.set_ui_mode("advanced"))

        self.results_tab.toggle_3d_btn.toggled.connect(self._on_results_3d_toggled)
        self.results_tab.toggle_2d_btn.toggled.connect(self._on_results_2d_toggled)

        # Navigation & Inspector
        self.stepper_rail.step_selected.connect(self.go_to_step)
        self.stepper_rail.inspector_toggled.connect(self._on_inspector_toggled)
        self.back_btn.clicked.connect(lambda: self.go_to_step(self.step_stack.currentIndex() - 1))
        self.next_btn.clicked.connect(lambda: self.go_to_step(self.step_stack.currentIndex() + 1))
        self.right_inspector.residue_clicked.connect(self.inspector_ctrl.on_residue_clicked)
        self.right_inspector.dock_mode_requested.connect(self._set_inspector_dock_mode)
        self.right_inspector.inspector_closed_requested.connect(lambda: self._on_inspector_toggled(False))
        self.selection.ligand_changed.connect(self.inspector_ctrl.on_selection_ligand_changed)

        # Activity log drawer & animations
        self.activity_log.drawer_toggled.connect(self._on_log_drawer_toggled)
        self.activity_log.animations_stopped.connect(lambda: self._on_animations_toggled(False))
        self.loading_overlay.animations_stopped.connect(lambda: self._on_animations_toggled(False))

        # Steps 1–8
        self.step1_project.project_created.connect(self._on_project_created)
        self.step1_project.open_project_requested.connect(self.project_ctrl.open_recent_project)
        self.step1_project.config_default_saved.connect(self._on_config_changed)
        self.step1_project.log_message.connect(self.activity_log.append_log)

        self.step2_engines.engines_changed.connect(self.project_ctrl.on_engines_changed)
        self.step2_engines.consensus_changed.connect(self.project_ctrl.on_consensus_changed)
        self.step2_engines.config_default_saved.connect(self._on_config_changed)
        self.step2_engines.open_environment_requested.connect(self._open_environment_dialog)
        self.step2_engines.log_message.connect(self.activity_log.append_log)

        self.step3_receptor.receptor_updated.connect(self.project_ctrl.on_receptor_updated)
        self.step3_receptor.reference_ligand_set.connect(self._on_reference_ligand_set)
        self.step3_receptor.install_component_requested.connect(self._install_component_interactive)
        self.step3_receptor.config_default_saved.connect(self._on_config_changed)
        self.step3_receptor.log_message.connect(self.activity_log.append_log)

        self.step4_ligands.ligands_changed.connect(self.project_ctrl.on_ligands_changed)
        self.step4_ligands.ligand_selected.connect(self.selection.set_ligand)
        self.step4_ligands.reference_ligand_set.connect(self._on_reference_ligand_set)
        self.step4_ligands.config_default_saved.connect(self._on_config_changed)
        self.step4_ligands.log_message.connect(self.activity_log.append_log)

        self.step5_prep.prepare_requested.connect(lambda: self.execution_ctrl.run_preparation(failed_only=False))
        self.step5_prep.reprepare_failed_requested.connect(lambda: self.execution_ctrl.run_preparation(failed_only=True))
        self.step5_prep.ligand_selected.connect(self.selection.set_ligand)
        self.step5_prep.config_default_saved.connect(self._on_config_changed)
        self.step5_prep.log_message.connect(self.activity_log.append_log)

        self.step6_pocket.boxes_ready.connect(self.project_ctrl.on_boxes_ready)
        self.step6_pocket.box_preview_changed.connect(self.inspector_ctrl.on_pocket_preview_changed)
        self.step6_pocket.preview_box_requested.connect(self.viz_ctrl.preview_box_in_pymol)
        self.step6_pocket.install_component_requested.connect(self._install_component_interactive)
        self.step6_pocket.config_default_saved.connect(self._on_config_changed)
        self.step6_pocket.log_message.connect(self.activity_log.append_log)
        try:
            self.step6_pocket.detect_btn.clicked.disconnect(self.step6_pocket.detect_pockets)
        except (TypeError, RuntimeError):
            pass
        self.step6_pocket.detect_btn.clicked.connect(self.execution_ctrl.detect_pockets_async)

        self.step7_run.start_docking_requested.connect(lambda: self.execution_ctrl.run_docking(rerun_failed_only=False))
        self.step7_run.rerun_failed_requested.connect(lambda: self.execution_ctrl.run_docking(rerun_failed_only=True))
        self.step7_run.cancel_requested.connect(self.execution_ctrl.cancel_active)
        self.step7_run.config_default_saved.connect(self._on_config_changed)
        self.step7_run.log_message.connect(self.activity_log.append_log)

        self.results_tab.project_loaded.connect(self._on_project_loaded)
        self.results_tab.run_plip_pose_requested.connect(self.viz_ctrl.run_plip_single)
        self.results_tab.run_plip_batch_requested.connect(self.viz_ctrl.run_plip_batch)
        self.results_tab.run_prolif_pose_requested.connect(self.viz_ctrl.run_prolif_single)
        self.results_tab.run_admet_requested.connect(self.viz_ctrl.run_admet_batch)
        self.results_tab.import_assays_requested.connect(self.viz_ctrl.import_experimental_assays)
        self.results_tab.open_pymol_requested.connect(self.viz_ctrl.open_pymol)
        self.results_tab.open_pymol_consensus_requested.connect(self.viz_ctrl.open_pymol_consensus)
        self.results_tab.compute_redock_rmsd_requested.connect(self._compute_redock_rmsd)
        self.results_tab.open_pymol_redock_requested.connect(self.viz_ctrl.open_pymol_redock)
        self.results_tab.new_docking_requested.connect(self.project_ctrl.reset_for_new_docking)
        self.results_tab.pose_context_changed.connect(self.inspector_ctrl.on_results_pose_context_changed)
        self.results_tab.install_component_requested.connect(self._install_component_interactive)
        self.results_tab.config_default_saved.connect(self._on_config_changed)
        self.results_tab.log_message.connect(self.activity_log.append_log)

        # Worker signals
        self._batch_progress.connect(self.execution_ctrl.on_docking_progress)
        self._live_log.connect(self.activity_log.append_log)
        self._busy_progress.connect(self.execution_ctrl.on_busy_progress)
        self._cocrystal_names_ready.connect(self.project_ctrl.on_cocrystal_names_ready)
        self._cocrystal_lookup_state.connect(self._on_cocrystal_lookup_state)
        self._autopilot_stage.connect(self.basic_autopilot.set_run_stage)
        self._autopilot_progress.connect(self.basic_autopilot.run_progress.setValue)
        self._update_check_done.connect(self._on_update_check_done)

    # ------------------------------------------------------------------
    # Dual-UI Workspace Switching, Theme, Dialogs & Navigation
    # ------------------------------------------------------------------

    def _on_results_3d_toggled(self, visible: bool) -> None:
        if self._ui_mode == "basic":
            self._basic_3d_visible = bool(visible)

    def _on_results_2d_toggled(self, visible: bool) -> None:
        if self._ui_mode == "basic":
            self._basic_2d_visible = bool(visible)

    def _show_startup_environment_dialog(self) -> None:
        from carbondock.gui.startup_check_dialog import StartupEnvironmentDialog

        dlg = StartupEnvironmentDialog(
            self.config,
            self.tools,
            on_install=self._install_component_interactive,
            on_open_env=self._open_environment_dialog,
            parent=self,
        )
        dlg.exec()
        self._update_detected_engines_footer()

    def check_for_updates(self, *, interactive: bool = False) -> None:
        from carbondock.core.updater import check_for_github_update

        cur_ver = __version__

        def _fetch() -> object:
            return check_for_github_update(cur_ver)

        worker = FunctionWorker("github_update_check", _fetch)
        self._running_workers.add(worker)

        def _done(res: object) -> None:
            self._running_workers.discard(worker)
            self._latest_update = res
            self._on_update_check_done(res, interactive=interactive)

        def _err(_msg: str) -> None:
            self._running_workers.discard(worker)
            if interactive:
                QMessageBox.information(self, "Update Check", "Could not reach GitHub releases right now.")

        worker.signals.finished.connect(_done)
        worker.signals.error.connect(_err)
        self.thread_pool.start(worker)

    def _on_update_check_done(self, res: object, *, interactive: bool = False) -> None:
        latest = str(getattr(res, "latest_version", "") or "")
        avail = bool(getattr(res, "update_available", False))
        err = str(getattr(res, "error", "") or "")
        url = str(getattr(res, "release_url", "") or "")
        skipped = str(getattr(self.config.ui, "skipped_update_version", "") or "").strip().lstrip("vV")
        if err:
            if interactive:
                QMessageBox.information(self, "Update Check", f"Could not check GitHub for updates:\n{err}")
            return
        if avail and (interactive or latest.lstrip("vV") != skipped):
            self.top_header.set_update_available(latest, url)
            self.activity_log.append_log("info", f"CarbonDock update available: v{latest} (current v{__version__}).", source="App")
            if interactive:
                self._show_update_dialog()
        else:
            self.top_header.set_update_available(None)
            if interactive:
                QMessageBox.information(self, "Up to Date", f"CarbonDock v{__version__} is up to date.")

    def _show_update_dialog(self) -> None:
        if self._latest_update is None:
            self.check_for_updates(interactive=True)
            return
        from carbondock.gui.startup_check_dialog import show_update_available_dialog

        show_update_available_dialog(self, self._latest_update, current_version=__version__)

    def _on_animations_toggled(self, enabled: bool) -> None:
        flag = bool(enabled)
        set_animations_enabled(flag)
        self.config.ui.animations_enabled = flag
        self.config.save()
        self.top_header.set_animations_enabled(flag)
        self.activity_log.set_busy(self._active_workers > 0)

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
        else:
            self.workspace_stack.setCurrentWidget(self.advanced_workspace)
            if self._advanced_steps_dirty:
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
        def _apply() -> None:
            avail = self.main_splitter.height()
            if avail <= 0:
                avail = max(320, self.height() - self.top_header.height())
            if expanded:
                drawer_h = min(260, max(150, int(avail * 0.34)))
                self.main_splitter.setSizes([max(160, avail - drawer_h), drawer_h])
            else:
                self.main_splitter.setSizes(
                    [max(160, avail - ActivityLogBar.BAR_HEIGHT), ActivityLogBar.BAR_HEIGHT]
                )

        _apply()
        QTimer.singleShot(0, _apply)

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
        for widget in (
            self.top_header,
            self.start_lobby,
            self.basic_autopilot,
            self.stepper_rail,
            self.activity_log,
            self.loading_overlay,
            self.step1_project,
            self.step2_engines,
            self.step3_receptor,
            self.step4_ligands,
            self.step5_prep,
            self.step6_pocket,
            self.step7_run,
            self.results_tab,
            self.right_inspector,
        ):
            widget.apply_theme(resolved)
        p = get_palette(resolved)
        self.back_btn.setIcon(svg_icon("arrow-left", color=p["muted"], size=13, theme=resolved))
        self.next_btn.setIcon(svg_icon("arrow-right", color=p["primary_text"], size=13, theme=resolved))
        if self._ui_mode == "advanced" and self.right_inspector.isVisible():
            self._refresh_right_inspector_for_step(self.step_stack.currentIndex())
        if self._env_tab is not None:
            self._env_tab.apply_theme_icons(resolved)
        if self._settings_tab is not None:
            self._settings_tab.apply_theme(resolved)

    def _on_config_changed(self, cfg: CarbonDockConfig) -> None:
        self.config = cfg
        if self._env_tab is not None:
            self._env_tab._config = cfg
        for w in (
            self.step1_project,
            self.step2_engines,
            self.step3_receptor,
            self.step4_ligands,
            self.step5_prep,
            self.step6_pocket,
            self.step7_run,
            self.results_tab,
        ):
            w.apply_config(cfg)
        anim_flag = bool(getattr(cfg.ui, "animations_enabled", True))
        set_animations_enabled(anim_flag)
        self.top_header.set_animations_enabled(anim_flag)
        self._apply_ui_theme(cfg.ui.theme)
        self.activity_log.append_log("info", "Global configuration updated.")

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

    # ------------------------------------------------------------------
    # Thin Delegates (public & test seams preserved across controller split)
    # ------------------------------------------------------------------

    def _mount_results_tab(self, mode: str) -> None:
        self.inspector_ctrl.mount_results_tab(mode)

    def _set_inspector_dock_mode(self, mode: str, *, persist: bool = True) -> None:
        self.inspector_ctrl.set_dock_mode(mode, persist=persist)

    def _on_inspector_toggled(self, visible: bool) -> None:
        self.inspector_ctrl.on_inspector_toggled(visible)

    def _refresh_right_inspector_for_step(self, step_index: int) -> None:
        self.inspector_ctrl.refresh_for_step(step_index)

    def _on_project_created(self, project: Project, target_mode: str | None = None) -> None:
        self.project_ctrl.on_project_created(project, target_mode=target_mode)

    def _on_project_loaded(self, project: Project, *, sync_ui: bool = True) -> None:
        self.project_ctrl.on_project_loaded(project, sync_ui=sync_ui)

    def _sync_all_steps_from_project(self) -> None:
        self.project_ctrl.sync_all_steps_from_project()

    def _on_reference_ligand_set(self, ref_path: Path) -> None:
        self.project_ctrl.on_reference_ligand_set(ref_path)

    def _on_cocrystal_lookup_state(self, fetching: bool, message: str) -> None:
        self.project_ctrl.on_cocrystal_lookup_state(fetching, message)

    def _update_header_badges(self) -> None:
        self.project_ctrl.update_header_badges()

    def _update_step_statuses(self) -> None:
        self.project_ctrl.update_step_statuses()

    def _on_basic_receptor_file(self, path_str: str) -> None:
        self.project_ctrl.on_basic_receptor_file(path_str)

    def _on_basic_cocrystal_changed(self, selection: str) -> None:
        self.project_ctrl.on_basic_cocrystal_changed(selection)

    def _on_basic_add_cocrystal_to_ligands(self, selection: str) -> None:
        self.project_ctrl.on_basic_add_cocrystal_to_ligands(selection)

    def _run_autopilot(self, preset_id: str) -> None:
        self.execution_ctrl.run_autopilot(preset_id)

    def _ensure_tools(self, required: list[str]) -> bool:
        return self.execution_ctrl.ensure_tools(required)

    def _build_engine_for(self, program: DockingProgram, proj: Project):
        return self.execution_ctrl.build_engine_for(program, proj)

    def _submit_worker(
        self,
        worker: FunctionWorker,
        busy_message: str | None = None,
        on_finished: Callable[[Any], None] | None = None,
    ) -> None:
        self.execution_ctrl.submit_worker(worker, busy_message=busy_message, on_finished=on_finished)

    def open_project_path(self, path: Path | str) -> None:
        self.project_ctrl.open_project_path(path)

    def _compute_redock_rmsd(self) -> None:
        self.viz_ctrl.compute_redock_rmsd()
