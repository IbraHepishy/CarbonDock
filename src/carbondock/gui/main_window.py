"""Main PySide6 application window orchestrating CarbonDock workflows."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any, Callable

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.plip_service import PLIPService
from carbondock.analysis.pymol_bridge import generate_redock_pymol_script, generate_results_pml, launch_pymol
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.ligand_prep import prepare_ligand_batch
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.citations import CitationEntry, format_citations_text, get_citation
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import (
    DockingBox,
    DockingMode,
    DockingProgram,
    LigandItem,
    LigandStatus,
    PoseResult,
    Project,
)
from carbondock.core.paths import ToolRegistry, check_python_dependencies, has_python_vina
from carbondock.core.project_io import load_project, save_project
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingJob, DockingOutcome
from carbondock.engines.smina_engine import SminaEngine
from carbondock.engines.vina_engine import VinaEngine
from carbondock.gui.docking_panel import DockingPanel
from carbondock.gui.grid_panel import GridPanel
from carbondock.gui.icons import svg_icon
from carbondock.gui.input_panel import InputPanel
from carbondock.gui.lobby_tab import LobbyTab
from carbondock.gui.log_dock import LogDockWidget
from carbondock.gui.results_tab import ResultsTab
from carbondock.gui.settings_tab import SettingsTab
from carbondock.gui.smina_gnina_tab import SminaGninaTab
from carbondock.gui.theme import apply_theme, get_palette, load_app_icon, load_app_pixmap, normalize_theme
from carbondock.gui.workers import FunctionWorker


_OPTIONAL_TOOLS = frozenset({"smina", "gnina", "fpocket"})


class _AboutDialog(QDialog):
    """Branded About CarbonDock dialog with icon, attribution, and citation copy."""

    def __init__(self, parent: QWidget | None = None, theme_name: str = "light") -> None:
        super().__init__(parent)
        self.setWindowTitle("About CarbonDock")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(14)
        icon_lbl = QLabel(self)
        pm = load_app_pixmap(72)
        if not pm.isNull():
            icon_lbl.setPixmap(pm)
        icon_lbl.setFixedSize(72, 72)
        header.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        name_lbl = QLabel(f"CarbonDock  v{__version__}", self)
        name_lbl.setStyleSheet("font-size: 16pt; font-weight: 700;")
        tag_lbl = QLabel("Cross-Platform Molecular Docking & Interaction Profiling Suite", self)
        tag_lbl.setProperty("role", "muted")
        repo_lbl = QLabel(
            f'<a href="https://github.com/IbraHepishy/CarbonDock" style="color:{get_palette(theme_name)["info"]};">github.com/IbraHepishy/CarbonDock</a>',
            self,
        )
        repo_lbl.setOpenExternalLinks(True)
        title_col.addWidget(name_lbl)
        title_col.addWidget(tag_lbl)
        title_col.addWidget(repo_lbl)
        header.addLayout(title_col, 1)
        layout.addLayout(header)

        body = QLabel(
            "Supports AutoDock Vina, AutoDock4/4Zn, Smina, GNINA (CNN), multi-ligand "
            "series screening, co-crystal redocking RMSD, and native PLIP interaction profiling.\n\n"
            "Authored by Ibrahim Hepishy. Licensed under GNU GPLv3.",
            self,
        )
        body.setWordWrap(True)
        body.setProperty("role", "muted")
        layout.addWidget(body)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("Copy Citation", self)
        close_btn = QPushButton("Close", self)
        close_btn.setProperty("variant", "primary")
        btn_row.addWidget(copy_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        copy_btn.clicked.connect(self._copy_citation)
        close_btn.clicked.connect(self.accept)

    def _copy_citation(self) -> None:
        text = (
            f"Hepishy I. CarbonDock v{__version__}: Cross-Platform Molecular Docking "
            "& Interaction Profiling Suite. https://github.com/IbraHepishy/CarbonDock"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        QMessageBox.information(self, "Citation Copied", f"Copied citation:\n\n{text}")


class _EnvironmentTab(QWidget):
    """Diagnostics tab displaying external binaries and Python 3 package status."""

    tools_updated = Signal()

    def __init__(self, config: CarbonDockConfig, tools: ToolRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._tools = tools
        layout = QVBoxLayout(self)

        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh Environment Check", self)
        self.scan_btn = QPushButton("Scan Folder for Tools...", self)
        self.copy_cit_btn = QPushButton("Copy Selected Citation", self)
        self.export_cit_btn = QPushButton("Export Available Citations...", self)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.scan_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.copy_cit_btn)
        btn_row.addWidget(self.export_cit_btn)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["Category", "Component", "Status / Path", "Citation", "Action"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self._theme = "light"

        layout.addLayout(btn_row)
        layout.addWidget(self.table, 1)

        self.refresh_btn.clicked.connect(self.refresh)
        self.scan_btn.clicked.connect(self._scan_folder)
        self.copy_cit_btn.clicked.connect(self._copy_selected_citation)
        self.export_cit_btn.clicked.connect(self._export_available_citations)
        self._available_citations: list[CitationEntry] = []
        self._set_button_icons("light")
        self.refresh()

    def _set_button_icons(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.refresh_btn.setIcon(svg_icon("refresh", color=p["primary"], size=16, theme=self._theme))
        self.scan_btn.setIcon(svg_icon("search", color=p["text"], size=16, theme=self._theme))
        self.export_cit_btn.setIcon(svg_icon("export", color=p["text"], size=16, theme=self._theme))

    def apply_theme_icons(self, theme_name: str) -> None:
        self._set_button_icons(theme_name)
        self.refresh()

    def _browse_tool(self, name: str) -> None:
        file_filter = "AD4Zn parameter file (AD4Zn.dat);;All Files (*)" if name == "AD4Zn.dat" else "All Files (*)"
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            f"Locate {name}",
            str(Path.home()),
            file_filter,
        )
        if not chosen:
            return
        path = Path(chosen)
        self._tools.overrides[name] = path
        self._config.tool_paths[name] = str(path)
        self._config.save()
        self.refresh()

    def _scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Folder Containing Docking / Chemistry Binaries",
            str(Path.home()),
        )
        if not folder:
            return
        found = self._tools.scan_directory(folder)
        for name, path in found.items():
            self._config.tool_paths[name] = str(path)
        if found:
            self._config.save()
            summary = "\n".join(f"• {k}: {v}" for k, v in sorted(found.items()))
            QMessageBox.information(self, "Tools Discovered", f"Located {len(found)} tool(s):\n\n{summary}")
        else:
            QMessageBox.information(self, "Scan Complete", "No matching CarbonDock tools were found in that folder.")
        self.refresh()

    def _copy_selected_citation(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "Select Component", "Select a row to copy its citation.")
            return
        comp_cell = self.table.item(rows[0].row(), 1)
        entry = comp_cell.data(Qt.ItemDataRole.UserRole) if comp_cell is not None else None
        if not isinstance(entry, CitationEntry):
            QMessageBox.information(self, "No Citation", "No citation metadata is available for this row.")
            return
        text = f"{entry.citation} {entry.url}".strip()
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        QMessageBox.information(self, "Citation Copied", f"Copied citation for {entry.name}:\n\n{text}")

    def _export_available_citations(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Available Environment Citations",
            str(Path.home() / "carbondock_environment_citations.txt"),
            "Text Files (*.txt);;All Files (*)",
        )
        if not path_str:
            return
        Path(path_str).write_text(format_citations_text(self._available_citations), encoding="utf-8")
        QMessageBox.information(self, "Citations Exported", f"Saved {len(self._available_citations)} citation(s) to:\n{path_str}")

    def refresh(self) -> None:
        py_deps = check_python_dependencies()
        py_vina = has_python_vina()
        p = get_palette(self._theme)
        rows: list[tuple[str, str, str, bool, bool]] = [
            ("Core", "CarbonDock", f"v{__version__}", False, True),
        ]
        for name, path in self._tools.discover_all().items():
            if path is not None:
                status = str(path)
                available = True
            elif name == "vina" and py_vina:
                ver = py_deps.get("vina") or "installed"
                status = f"Python API (vina {ver})"
                available = True
            else:
                status = "NOT FOUND"
                available = False
            rows.append(("Binary / Data", name, status, True, available))
        for pkg, ver in py_deps.items():
            rows.append(("Python Package", pkg, ver if ver else "missing", False, ver is not None))

        seen_cit_keys: set[str] = set()
        self._available_citations = []

        for r in range(self.table.rowCount()):
            for c in (3, 4):
                w = self.table.cellWidget(r, c)
                if w is not None:
                    self.table.removeCellWidget(r, c)
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
        self.table.clearContents()
        self.table.setRowCount(0)

        self.table.setRowCount(len(rows))
        for idx, (cat, comp, status, can_browse, available) in enumerate(rows):
            entry = get_citation(comp)
            if available and entry is not None and entry.is_paper and entry.key not in seen_cit_keys:
                seen_cit_keys.add(entry.key)
                self._available_citations.append(entry)

            for col, text in enumerate((cat, comp, status)):
                cell = QTableWidgetItem(text)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                cell.setToolTip(text)
                if col == 1 and entry is not None:
                    cell.setData(Qt.ItemDataRole.UserRole, entry)
                if col == 2:
                    if available:
                        cell.setForeground(QColor(p["success"]))
                    elif comp in _OPTIONAL_TOOLS:
                        cell.setForeground(QColor(p["warning"]))
                    else:
                        cell.setForeground(QColor(p["danger"]))
                self.table.setItem(idx, col, cell)

            if entry is not None:
                cit_item = QTableWidgetItem("")
                cit_item.setFlags(cit_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(idx, 3, cit_item)
                link = QLabel(
                    f'<a href="{entry.url}" style="color:{p["info"]}; text-decoration:none;">{entry.short_ref}</a>'
                )
                link.setOpenExternalLinks(True)
                link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
                link.setAlignment(Qt.AlignmentFlag.AlignCenter)
                link.setContentsMargins(6, 0, 6, 0)
                link.setToolTip(f"{entry.citation}\n{entry.url}")
                self.table.setCellWidget(idx, 3, link)
            else:
                cit_item = QTableWidgetItem("-")
                cit_item.setFlags(cit_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(idx, 3, cit_item)

            if can_browse:
                btn = QPushButton("Browse...")
                btn.clicked.connect(lambda _checked=False, n=comp: self._browse_tool(n))
                self.table.setCellWidget(idx, 4, btn)
            else:
                empty_cell = QTableWidgetItem("")
                empty_cell.setFlags(empty_cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(idx, 4, empty_cell)
        self.tools_updated.emit()


class MainWindow(QMainWindow):
    """Top-level CarbonDock PySide6 MainWindow."""

    _batch_progress = Signal(int, int, str)
    _live_log = Signal(str, str)
    _busy_progress = Signal(int, int, str)

    def __init__(self, config: CarbonDockConfig | None = None) -> None:
        super().__init__()
        self.config = config or CarbonDockConfig.load()
        self.tools = ToolRegistry.from_config(self.config)
        self.project: Project | None = None
        self._target_boxes: dict[str, DockingBox] = {}
        self._offtarget_boxes: dict[str, DockingBox] = {}
        self._cancel_event = threading.Event()
        self._active_workers = 0
        self._running_workers: set[FunctionWorker] = set()
        self.thread_pool = QThreadPool.globalInstance()

        self.setWindowTitle(f"CarbonDock v{__version__} — Molecular Docking Suite")
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(1280, 840)

        self.tabs = QTabWidget(self)
        self.setCentralWidget(self.tabs)

        self.lobby_tab = LobbyTab(self)
        self.workflow_tabs = QTabWidget(self)
        self.input_panel = InputPanel(self.workflow_tabs)
        self.grid_panel = GridPanel(self.workflow_tabs)
        self.grid_panel.set_tools(self.tools)
        self.docking_panel = DockingPanel(self.workflow_tabs)
        self.workflow_tabs.addTab(self.input_panel, "1. Project && Inputs")
        self.workflow_tabs.addTab(self.grid_panel, "2. Search Space")
        self.workflow_tabs.addTab(self.docking_panel, "3. Run && Progress")

        self.smina_tab = SminaGninaTab(
            self.config, self.tools, self, fixed_program=DockingProgram.SMINA
        )
        self.gnina_tab = SminaGninaTab(
            self.config, self.tools, self, fixed_program=DockingProgram.GNINA
        )
        self.results_tab = ResultsTab(self)
        self.settings_tab = SettingsTab(self.config, self)
        self.env_tab = _EnvironmentTab(self.config, self.tools, self)

        self.tabs.addTab(self.lobby_tab, "Lobby")
        self.tabs.addTab(self.workflow_tabs, "Docking Workflow")
        self._smina_tab_index = self.tabs.addTab(self.smina_tab, "Smina")
        self._gnina_tab_index = self.tabs.addTab(self.gnina_tab, "GNINA")
        self.tabs.addTab(self.results_tab, "Results && PLIP")
        self.tabs.addTab(self.settings_tab, "Configuration")
        self.tabs.addTab(self.env_tab, "Environment")

        corner = QWidget(self)
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(0, 2, 4, 2)
        corner_layout.setSpacing(6)

        self.theme_btn = QPushButton("Dark", corner)
        self.theme_btn.setProperty("variant", "ghost")
        self.theme_btn.setToolTip("Toggle Light / Dark theme")
        self.log_toggle_btn = QPushButton("Log", corner)
        self.log_toggle_btn.setProperty("variant", "ghost")
        self.log_toggle_btn.setToolTip("Show / hide the CarbonDock Log panel")
        self.about_btn = QPushButton("About", corner)
        self.about_btn.setProperty("variant", "ghost")
        self.about_btn.setToolTip("About CarbonDock, version & citations")
        self.new_docking_btn = QPushButton("New Docking / Reset", corner)
        self.new_docking_btn.setProperty("variant", "danger")
        self.new_docking_btn.setToolTip("Reinitialize the workspace to start a new docking project")

        corner_layout.addWidget(self.theme_btn)
        corner_layout.addWidget(self.log_toggle_btn)
        corner_layout.addWidget(self.about_btn)
        corner_layout.addWidget(self.new_docking_btn)
        self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)

        self.log_dock = LogDockWidget(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.log_dock)
        self.log_dock.setVisible(self.config.log.show_window)

        self.status_bar = QStatusBar(self)
        self.setStatusBar(self.status_bar)
        self.busy_label = QLabel("", self)
        self.busy_bar = QProgressBar(self)
        self.busy_bar.setFixedWidth(180)
        self.busy_bar.setTextVisible(True)
        self.busy_bar.setVisible(False)
        self.status_bar.addPermanentWidget(self.busy_label)
        self.status_bar.addPermanentWidget(self.busy_bar)
        self.status_bar.showMessage(f"CarbonDock v{__version__} ready")

        self._wire_signals()
        self._apply_ui_theme(self.config.ui.theme)
        self.lobby_tab.set_recent_projects(self.config.ui.recent_projects)
        self._refresh_optional_engine_tabs()

    def _wire_optional_tab(self, tab: SminaGninaTab) -> None:
        tab.project_created.connect(lambda p, t=tab: self._on_optional_project_created(t, p))
        tab.prepare_requested.connect(lambda t=tab: self._run_preparation(source_tab=t))
        tab.boxes_ready.connect(lambda tb, ob, t=tab: self._on_boxes_ready(tb, ob, source_tab=t))
        tab.start_docking_requested.connect(
            lambda t=tab: self._run_docking(rerun_failed_only=False, source_tab=t)
        )
        tab.rerun_failed_requested.connect(
            lambda t=tab: self._run_docking(rerun_failed_only=True, source_tab=t)
        )
        tab.cancel_requested.connect(self._cancel_active)
        tab.log_message.connect(self.log_dock.append_log)

    def _wire_signals(self) -> None:
        self.lobby_tab.program_selected.connect(self._on_program_selected)
        self.lobby_tab.analyze_requested.connect(lambda: self.tabs.setCurrentWidget(self.results_tab))
        self.lobby_tab.open_recent_requested.connect(self._open_recent_project)
        self.lobby_tab.open_environment_requested.connect(lambda: self.tabs.setCurrentWidget(self.env_tab))

        self.theme_btn.clicked.connect(self._toggle_theme)
        self.log_toggle_btn.clicked.connect(lambda: self.log_dock.setVisible(not self.log_dock.isVisible()))
        self.about_btn.clicked.connect(self._show_about_dialog)

        self.input_panel.project_created.connect(self._on_project_created)
        self.input_panel.prepare_requested.connect(lambda: self._run_preparation(source_tab=None))
        self.input_panel.log_message.connect(self.log_dock.append_log)

        self.grid_panel.boxes_ready.connect(lambda tb, ob: self._on_boxes_ready(tb, ob, source_tab=None))
        self.grid_panel.log_message.connect(self.log_dock.append_log)

        self.docking_panel.start_docking_requested.connect(
            lambda: self._run_docking(rerun_failed_only=False, source_tab=None)
        )
        self.docking_panel.rerun_failed_requested.connect(
            lambda: self._run_docking(rerun_failed_only=True, source_tab=None)
        )
        self.docking_panel.cancel_requested.connect(self._cancel_active)

        self._wire_optional_tab(self.smina_tab)
        self._wire_optional_tab(self.gnina_tab)

        self.results_tab.project_loaded.connect(self._on_project_loaded)
        self.results_tab.run_plip_pose_requested.connect(self._run_plip_single)
        self.results_tab.run_plip_batch_requested.connect(self._run_plip_batch)
        self.results_tab.open_pymol_requested.connect(self._open_pymol)
        self.results_tab.compute_redock_rmsd_requested.connect(self._compute_redock_rmsd)
        self.results_tab.open_pymol_redock_requested.connect(self._open_pymol_redock)
        self.results_tab.new_docking_requested.connect(self._reset_for_new_docking)
        self.results_tab.log_message.connect(self.log_dock.append_log)
        self.new_docking_btn.clicked.connect(self._reset_for_new_docking)

        self.settings_tab.config_changed.connect(self._on_config_changed)
        self.env_tab.tools_updated.connect(self._refresh_optional_engine_tabs)
        self._batch_progress.connect(self._on_docking_progress)
        self._live_log.connect(self.log_dock.append_log)
        self._busy_progress.connect(self._on_busy_progress)

    def _refresh_optional_engine_tabs(self) -> None:
        has_smina = self.smina_tab.refresh_availability(self.tools)
        has_gnina = self.gnina_tab.refresh_availability(self.tools)

        self.tabs.setTabEnabled(self._smina_tab_index, has_smina)
        self.tabs.setTabToolTip(
            self._smina_tab_index,
            "Dedicated workflow for Smina."
            if has_smina
            else "Disabled: locate 'smina' in the Environment tab to enable.",
        )

        self.tabs.setTabEnabled(self._gnina_tab_index, has_gnina)
        self.tabs.setTabToolTip(
            self._gnina_tab_index,
            "Dedicated workflow for GNINA (CNN)."
            if has_gnina
            else "Disabled: locate 'gnina' in the Environment tab to enable.",
        )

        self.lobby_tab.set_optional_engines(has_smina, has_gnina)

    def _on_program_selected(self, program: DockingProgram) -> None:
        self.log_dock.append_log("info", f"Selected docking backend: {program.value}")
        self.status_bar.showMessage(f"Backend: {program.value}")
        if program == DockingProgram.SMINA:
            self.tabs.setCurrentWidget(self.smina_tab)
            self.smina_tab.workflow_tabs.setCurrentWidget(self.smina_tab.input_panel)
            return
        if program == DockingProgram.GNINA:
            self.tabs.setCurrentWidget(self.gnina_tab)
            self.gnina_tab.workflow_tabs.setCurrentWidget(self.gnina_tab.input_panel)
            return
        self.input_panel.set_program(program)
        self.tabs.setCurrentWidget(self.workflow_tabs)
        self.workflow_tabs.setCurrentWidget(self.input_panel)

    def _toggle_theme(self) -> None:
        next_theme = "light" if normalize_theme(self.config.ui.theme) == "dark" else "dark"
        self.config.ui.theme = next_theme
        self.config.save()
        self.settings_tab.apply_config(self.config)
        self._apply_ui_theme(next_theme)

    def _apply_ui_theme(self, theme_name: str) -> None:
        resolved = apply_theme(QApplication.instance() or self, theme_name)
        p = get_palette(resolved)

        tab_specs = [
            (0, "home"),
            (1, "workflow"),
            (self._smina_tab_index, "smina"),
            (self._gnina_tab_index, "gnina"),
            (4, "results"),
            (5, "settings"),
            (6, "env"),
        ]
        for idx, name in tab_specs:
            self.tabs.setTabIcon(idx, svg_icon(name, color=p["primary"], size=16, theme=resolved))

        for idx, name in ((0, "folder"), (1, "grid"), (2, "play")):
            self.workflow_tabs.setTabIcon(idx, svg_icon(name, color=p["primary"], size=15, theme=resolved))

        if resolved == "dark":
            self.theme_btn.setText("Light")
            self.theme_btn.setIcon(svg_icon("sun", color=p["accent"], size=15, theme=resolved))
        else:
            self.theme_btn.setText("Dark")
            self.theme_btn.setIcon(svg_icon("moon", color=p["primary"], size=15, theme=resolved))
        self.log_toggle_btn.setIcon(svg_icon("terminal", color=p["muted"], size=15, theme=resolved))
        self.about_btn.setIcon(svg_icon("info", color=p["muted"], size=15, theme=resolved))
        self.new_docking_btn.setIcon(svg_icon("reset", color=p["danger"], size=15, theme=resolved))

        self.lobby_tab.apply_theme_icons(resolved)
        self.log_dock.apply_theme(resolved)
        self.env_tab.apply_theme_icons(resolved)
        self.input_panel.apply_theme(resolved)
        self.docking_panel.apply_theme(resolved)
        self.smina_tab.apply_theme(resolved)
        self.gnina_tab.apply_theme(resolved)
        self.results_tab.apply_theme(resolved)
        idx_theme = self.settings_tab.theme_combo.findData(resolved)
        if idx_theme >= 0 and self.settings_tab.theme_combo.currentIndex() != idx_theme:
            self.settings_tab.theme_combo.blockSignals(True)
            self.settings_tab.theme_combo.setCurrentIndex(idx_theme)
            self.settings_tab.theme_combo.blockSignals(False)

    def _show_about_dialog(self) -> None:
        dlg = _AboutDialog(self, theme_name=self.config.ui.theme)
        dlg.exec()

    def _record_recent_project(self, project: Project | None, explicit_path: Path | str | None = None) -> None:
        target = Path(explicit_path) if explicit_path is not None else (project.manifest_path if project else None)
        if target is None:
            return
        self.config.add_recent_project(target)
        self.config.save()
        self.lobby_tab.set_recent_projects(self.config.ui.recent_projects)

    def _open_recent_project(self, path_str: str) -> None:
        p = Path(path_str)
        if not p.is_file():
            QMessageBox.warning(self, "Project Not Found", f"Project file no longer exists:\n{p}")
            return
        try:
            proj = load_project(p)
        except Exception as exc:
            QMessageBox.critical(self, "Failed to Open Project", str(exc))
            return
        self.results_tab.set_project(proj)
        self._on_project_loaded(proj)
        self._record_recent_project(proj, p)
        self.tabs.setCurrentWidget(self.results_tab)
        self.log_dock.append_log("success", f"Loaded recent project: {p}")

    def _on_project_created(self, project: Project) -> None:
        self.project = project
        self._target_boxes.clear()
        self._offtarget_boxes.clear()
        self.grid_panel.sync_from_project(project)
        self.docking_panel.refresh_from_project(project)
        self.results_tab.set_project(project)
        self._record_recent_project(project)

    def _on_optional_project_created(self, tab: SminaGninaTab, project: Project) -> None:
        self.project = project
        self._target_boxes.clear()
        self._offtarget_boxes.clear()
        tab.grid_panel.sync_from_project(project)
        tab.docking_panel.refresh_from_project(project)
        self.results_tab.set_project(project)
        self._record_recent_project(project)

    def _on_project_loaded(self, project: Project) -> None:
        self.project = project
        if project.program == DockingProgram.SMINA:
            self.smina_tab.set_project(project)
        elif project.program == DockingProgram.GNINA:
            self.gnina_tab.set_project(project)
        else:
            self.input_panel.set_project(project)
            self.grid_panel.sync_from_project(project)
            self.docking_panel.refresh_from_project(project)
        self._record_recent_project(project)

    def _on_config_changed(self, cfg: CarbonDockConfig) -> None:
        self.config = cfg
        self.env_tab._config = cfg
        self.smina_tab.apply_config(cfg)
        self.gnina_tab.apply_config(cfg)
        self.log_dock.setVisible(cfg.log.show_window)
        self._apply_ui_theme(cfg.ui.theme)
        self.log_dock.append_log("info", "Configuration updated.")

    def _on_boxes_ready(
        self,
        target_boxes: dict[str, DockingBox],
        offtarget_boxes: dict[str, DockingBox],
        *,
        source_tab: SminaGninaTab | None = None,
    ) -> None:
        self._target_boxes = target_boxes
        self._offtarget_boxes = offtarget_boxes
        if source_tab is not None:
            source_tab.workflow_tabs.setCurrentWidget(source_tab.docking_panel)
            source_tab.docking_panel.refresh_from_project(self.project)
        else:
            self.workflow_tabs.setCurrentWidget(self.docking_panel)
            self.docking_panel.refresh_from_project(self.project)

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
        if total > 0:
            self.busy_bar.setRange(0, total)
            self.busy_bar.setValue(min(done, total))
        else:
            self.busy_bar.setRange(0, 0)
        self.busy_bar.setVisible(True)
        self.busy_label.setText(message)
        self.status_bar.showMessage(message)

    def _on_docking_progress(self, done: int, total: int, message: str) -> None:
        for dp in (self.docking_panel, self.smina_tab.docking_panel, self.gnina_tab.docking_panel):
            dp.update_progress(done, total, message)
            dp.refresh_from_project(self.project)
        self._on_busy_progress(done, total, f"Docking [{done}/{total}]: {message}")

    def _submit_worker(
        self,
        worker: FunctionWorker,
        busy_message: str | None = None,
        on_finished: Callable[[Any], None] | None = None,
    ) -> None:
        self._running_workers.add(worker)
        self._active_workers += 1
        label = busy_message or f"Running {worker.name}..."
        self.busy_label.setText(label)
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setVisible(True)
        self.status_bar.showMessage(label)
        worker.signals.log.connect(self.log_dock.append_log)

        def _handle_finished(res: Any, w: FunctionWorker = worker) -> None:
            try:
                if on_finished is not None:
                    on_finished(res)
            except Exception as exc:  # noqa: BLE001
                self.log_dock.append_log("error", f"Post-task UI update failed: {exc}")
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
            self.busy_bar.setVisible(False)
            self.busy_label.setText("")

    def _on_worker_error(self, err_text: str, worker: FunctionWorker | None = None) -> None:
        if worker is not None:
            self._running_workers.discard(worker)
        self._active_workers = max(0, self._active_workers - 1)
        if self._active_workers == 0:
            self.busy_bar.setVisible(False)
            self.busy_label.setText("")
        self.input_panel.set_preparing(False)
        self.smina_tab.input_panel.set_preparing(False)
        self.gnina_tab.input_panel.set_preparing(False)
        self.results_tab.set_plip_running(False)
        self.docking_panel.set_running(False, "Failed — check Log window.")
        self.smina_tab.docking_panel.set_running(False, "Failed — check Log window.")
        self.gnina_tab.docking_panel.set_running(False, "Failed — check Log window.")
        self.status_bar.showMessage("Task failed — check Log window.")
        self.log_dock.append_log("error", err_text)
        QMessageBox.critical(self, "Execution Error", err_text.splitlines()[0])

    def _cancel_active(self) -> None:
        self._cancel_event.set()
        self.log_dock.append_log("warning", "Cancellation requested...")

    def _run_preparation(self, *, source_tab: SminaGninaTab | None = None) -> None:
        in_panel = source_tab.input_panel if source_tab is not None else self.input_panel
        proj = in_panel.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "Missing Input", "Create a project and load a Target receptor first.")
            return
        if not proj.ligands:
            QMessageBox.warning(self, "Missing Ligands", "Add at least one ligand to prepare.")
            return
        if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is None:
            QMessageBox.warning(self, "Missing Off-Target", "Off-Target mode requires an Off-Target receptor.")
            return

        self.project = proj
        self._cancel_event.clear()
        in_panel.set_preparing(True)
        self.log_dock.append_log("process", f"Preparing receptor(s) and {len(proj.ligands)} ligand(s)...")

        def _prep_task() -> Project:
            assert proj.target is not None
            self._live_log.emit("process", f"Preparing target receptor: {proj.target.name} (pH {proj.ph:.2f})...")
            self._busy_progress.emit(0, 0, f"Preparing receptor {proj.target.name}...")
            prepare_receptor(
                proj.target,
                output_dir=proj.receptors_dir,
                ph=proj.ph,
                forcefield=self.config.pdb2pqr.forcefield,
                tools=self.tools,
                project=proj,
            )
            self._live_log.emit("success", f"Target receptor ready: {proj.target.name}")
            if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is not None:
                self._live_log.emit("process", f"Preparing off-target receptor: {proj.offtarget.name}...")
                self._busy_progress.emit(0, 0, f"Preparing off-target {proj.offtarget.name}...")
                prepare_receptor(
                    proj.offtarget,
                    output_dir=proj.receptors_dir,
                    ph=proj.ph,
                    forcefield=self.config.pdb2pqr.forcefield,
                    tools=self.tools,
                    project=proj,
                )
                self._live_log.emit("success", f"Off-target receptor ready: {proj.offtarget.name}")

            def _on_lig_prog(done: int, total: int, res) -> None:
                lig = res.value if isinstance(getattr(res, "value", None), LigandItem) else None
                if lig is not None and lig.status == LigandStatus.READY:
                    self._live_log.emit("process", f"Prepared ligand [{done}/{total}] {lig.id} ({lig.name})")
                    self._busy_progress.emit(done, total, f"Preparing ligands [{done}/{total}]: {lig.name}")
                elif lig is not None:
                    self._live_log.emit(
                        "warning",
                        f"Ligand failed [{done}/{total}] {lig.id} ({lig.name}): {lig.error or 'error'}",
                    )
                    self._busy_progress.emit(done, total, f"Preparing ligands [{done}/{total}]: {lig.name}")
                else:
                    self._live_log.emit("warning", f"Prep task [{done}/{total}] {res.name}: {res.error or 'failed'}")
                    self._busy_progress.emit(done, total, f"Preparing ligands [{done}/{total}]")

            prepare_ligand_batch(
                proj.ligands,
                project=proj,
                ph=proj.ph,
                protonate=self.config.protonation.enabled,
                strip_salts=self.config.protonation.strip_salts,
                standardize_tautomers=self.config.protonation.standardize_tautomers,
                max_workers=self.config.batch.max_parallel_ligands,
                skip_failed=self.config.batch.skip_failed,
                tools=self.tools,
                on_progress=_on_lig_prog,
            )
            save_project(proj)
            return proj

        worker = FunctionWorker("prepare_all", _prep_task)
        self._submit_worker(
            worker,
            busy_message=f"Preparing {len(proj.ligands)} ligand(s)...",
            on_finished=lambda finished_proj: self._on_prep_finished(finished_proj, source_tab=source_tab),
        )

    def _on_prep_finished(self, proj: Project, *, source_tab: SminaGninaTab | None = None) -> None:
        in_panel = source_tab.input_panel if source_tab is not None else self.input_panel
        gr_panel = source_tab.grid_panel if source_tab is not None else self.grid_panel
        dk_panel = source_tab.docking_panel if source_tab is not None else self.docking_panel
        wf_tabs = source_tab.workflow_tabs if source_tab is not None else self.workflow_tabs

        in_panel.set_preparing(False)
        in_panel.refresh_ligand_table()
        gr_panel.sync_from_project(proj)
        dk_panel.refresh_from_project(proj)
        ready = sum(1 for l in proj.ligands if l.status == LigandStatus.READY)
        summary = f"Preparation complete: {ready}/{len(proj.ligands)} ligand(s) ready."
        self.log_dock.append_log("success", summary)
        self.status_bar.showMessage(summary)
        if proj.mode != DockingMode.SCORING:
            wf_tabs.setCurrentWidget(gr_panel)
        else:
            wf_tabs.setCurrentWidget(dk_panel)

    def _build_engine(self, proj: Project, *, source_tab: SminaGninaTab | None = None):
        if proj.program == DockingProgram.VINA:
            return VinaEngine(
                config=self.config.vina,
                tools=self.tools,
                cancel_event=self._cancel_event,
                on_output=self._emit_process_output,
            )
        if proj.program in {DockingProgram.SMINA, DockingProgram.GNINA}:
            tab = source_tab or (self.gnina_tab if proj.program == DockingProgram.GNINA else self.smina_tab)
            smina_cfg = tab.build_vina_config()
            cnn_scoring = tab.current_cnn_scoring() if proj.program == DockingProgram.GNINA else "rescore"
            cnn_model = tab.current_cnn_model() if proj.program == DockingProgram.GNINA else "default"
            no_gpu = tab.current_no_gpu() if proj.program == DockingProgram.GNINA else False
            return SminaEngine(
                use_gnina=(proj.program == DockingProgram.GNINA),
                cnn_scoring=cnn_scoring,
                config=smina_cfg,
                tools=self.tools,
                cancel_event=self._cancel_event,
                on_output=self._emit_process_output,
                cnn_model=cnn_model,
                no_gpu=no_gpu,
            )
        return AD4Engine(
            is_zn=(proj.program == DockingProgram.AD4ZN),
            config=self.config.ad4,
            parameter_file=proj.para_file,
            tools=self.tools,
            cancel_event=self._cancel_event,
            on_output=self._emit_process_output,
        )

    def _ensure_tools(self, required: list[str]) -> bool:
        """Verify required tools exist, prompting the user to browse or scan if any are missing."""
        missing = self.tools.missing_tools(required)
        while missing:
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Warning)
            msg.setWindowTitle("Missing External Tool(s)")
            msg.setText(
                "The following required external tool(s) could not be found:\n\n"
                + "\n".join(f"• {name}" for name in missing)
                + "\n\nWould you like to locate the file or scan a folder for tools?"
            )
            browse_btn = msg.addButton(f"Browse for {missing[0]}...", QMessageBox.ButtonRole.AcceptRole)
            scan_btn = msg.addButton("Scan Folder...", QMessageBox.ButtonRole.ActionRole)
            cancel_btn = msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()

            clicked = msg.clickedButton()
            if clicked is cancel_btn or clicked is None:
                return False

            if clicked is browse_btn:
                target_tool = missing[0]
                file_filter = "AD4Zn parameter file (AD4Zn.dat);;All Files (*)" if target_tool == "AD4Zn.dat" else "All Files (*)"
                chosen, _ = QFileDialog.getOpenFileName(
                    self,
                    f"Locate {target_tool}",
                    str(Path.home()),
                    file_filter,
                )
                if chosen:
                    path = Path(chosen)
                    self.tools.overrides[target_tool] = path
                    self.config.tool_paths[target_tool] = str(path)
                    self.config.save()
                    self.env_tab.refresh()
            elif clicked is scan_btn:
                folder = QFileDialog.getExistingDirectory(
                    self,
                    "Select Folder Containing Docking / Chemistry Binaries",
                    str(Path.home()),
                )
                if folder:
                    found = self.tools.scan_directory(folder)
                    for k, v in found.items():
                        self.config.tool_paths[k] = str(v)
                    if found:
                        self.config.save()
                        self.env_tab.refresh()

            missing = self.tools.missing_tools(required)
        return True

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

    def _run_docking(self, rerun_failed_only: bool, *, source_tab: SminaGninaTab | None = None) -> None:
        if source_tab is not None and source_tab.input_panel.project is not None:
            self.project = source_tab.input_panel.project
        proj = self.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "Not Ready", "Prepare project, receptor, and ligands first.")
            return

        if not self._ensure_tools(self._required_tools_for_program(proj.program)):
            return

        score_only = proj.mode == DockingMode.SCORING
        if not score_only and not self._target_boxes:
            QMessageBox.warning(self, "Search Space Missing", "Compute search space in Step 2 first.")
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
        dk_panel = source_tab.docking_panel if source_tab is not None else self.docking_panel
        dk_panel.set_running(True, f"Running {proj.program.value} on {len(candidates)} ligand(s)...")
        self.log_dock.append_log("process", f"Starting {proj.program.value} batch ({len(candidates)} ligands)...")

        def _dock_task() -> tuple[Project, list[PLIPReport]]:
            assert proj.target is not None
            engine = self._build_engine(proj, source_tab=source_tab)
            jobs: list[DockingJob] = []
            for lig in candidates:
                lig.status = LigandStatus.DOCKING
                lig.error = None
                box = self._target_boxes.get(lig.id, proj.target_box)
                jobs.append(
                    DockingJob(
                        ligand=lig,
                        receptor=proj.target,
                        box=box,
                        output_dir=proj.ligand_results_dir(lig.id) / "target",
                        score_only=score_only,
                    )
                )
                if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is not None:
                    box_b = self._offtarget_boxes.get(lig.id, proj.offtarget_box)
                    jobs.append(
                        DockingJob(
                            ligand=lig,
                            receptor=proj.offtarget,
                            box=box_b,
                            output_dir=proj.ligand_results_dir(lig.id) / "offtarget",
                            is_offtarget=True,
                            score_only=False,
                        )
                    )

            def _on_prog(done: int, total: int, out: DockingOutcome) -> None:
                status_txt = "OK" if out.ok else f"FAILED: {out.error or 'error'}"
                level = "success" if out.ok else "warning"
                self._live_log.emit(level, f"Docking [{done}/{total}] {out.ligand_id} ({out.receptor_name}): {status_txt}")
                self._batch_progress.emit(done, total, f"{out.ligand_id} ({out.receptor_name}) — {status_txt}")

            outcomes = engine.dock_batch(
                jobs,
                max_workers=self.config.batch.max_parallel_ligands,
                skip_failed=self.config.batch.skip_failed,
                on_progress=_on_prog,
            )

            by_lig = {lig.id: lig for lig in candidates}
            offtarget_name = proj.offtarget.name if proj.offtarget is not None else None
            for out in outcomes:
                lig = by_lig.get(out.ligand_id)
                if lig is None:
                    continue
                is_off = offtarget_name is not None and out.receptor_name == offtarget_name
                if out.ok:
                    if is_off:
                        lig.offtarget_poses = out.poses
                    else:
                        lig.target_poses = out.poses
                        lig.status = LigandStatus.COMPLETED
                else:
                    lig.status = LigandStatus.FAILED
                    lig.error = out.error

            if proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
                ref_path = Path(proj.reference_ligand)
                for lig in candidates:
                    if lig.target_poses:
                        annotate_poses_with_ref_rmsd(lig.target_poses, ref_path)
                        best = lig.best_target_pose
                        if best is not None and best.ref_rmsd is not None:
                            self._live_log.emit(
                                "info",
                                f"Redocking RMSD ({lig.id} {lig.name} top pose #{best.pose_id}): {best.ref_rmsd:.3f} A",
                            )

            plip_reports: list[PLIPReport] = []
            if self.config.plip.enabled and not score_only and not self._cancel_event.is_set():
                svc = PLIPService(config=self.config.plip, tools=self.tools, cancel_event=self._cancel_event)
                self._live_log.emit("process", "Running post-docking PLIP interaction profiling...")

                def _on_plip_post(done: int, total: int, res) -> None:
                    lvl = "process" if res.ok else "warning"
                    detail = "done" if res.ok else (res.error or "failed")
                    self._live_log.emit(lvl, f"PLIP [{done}/{total}] {res.name}: {detail}")
                    self._busy_progress.emit(done, total, f"PLIP [{done}/{total}]: {res.name}")

                try:
                    plip_reports = svc.analyze_batch(
                        proj,
                        top_k_poses=self.config.plip.top_n_poses,
                        max_workers=self.config.batch.max_parallel_ligands,
                        skip_failed=True,
                        on_progress=_on_plip_post,
                    )
                except Exception as exc:  # noqa: BLE001
                    worker.signals.log.emit("warning", f"Post-docking PLIP skipped: {exc}")

            save_project(proj)
            return proj, plip_reports

        worker = FunctionWorker("dock_batch", _dock_task)
        self._submit_worker(
            worker,
            busy_message=f"Docking {len(candidates)} ligand(s) with {proj.program.value}...",
            on_finished=self._on_docking_finished,
        )

    def _on_docking_finished(self, payload: tuple[Project, list[PLIPReport]]) -> None:
        proj, reports = payload
        for dp in (self.docking_panel, self.smina_tab.docking_panel, self.gnina_tab.docking_panel):
            dp.set_running(False, "Docking finished.")
            dp.refresh_from_project(proj)
        self.results_tab.set_project(proj)
        for rep in reports:
            self.results_tab.register_plip_report(rep)
        done_cnt = sum(1 for l in proj.ligands if l.status == LigandStatus.COMPLETED)
        summary = f"Docking finished: {done_cnt}/{len(proj.ligands)} completed, {len(reports)} PLIP report(s)."
        self.log_dock.append_log("success", summary)
        self.status_bar.showMessage(summary)
        self.tabs.setCurrentWidget(self.results_tab)

    def _run_plip_single(self, ligand: LigandItem, pose_id: int) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        pose = next((p for p in ligand.target_poses if p.pose_id == pose_id), None)
        if pose is None or pose.pdb_path is None:
            QMessageBox.warning(self, "Pose Missing", "Selected pose has no PDB file for PLIP analysis.")
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        out_dir = proj.ligand_results_dir(ligand.id) / "plip" / f"pose_{pose.pose_id:02d}"
        self.results_tab.set_plip_running(True, f"Running PLIP for {ligand.id} ({ligand.name}) pose {pose.pose_id}...")
        self.log_dock.append_log("process", f"Running PLIP for {ligand.id} ({ligand.name}) pose {pose.pose_id}...")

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
            )
            pose.plip_report_path = rep.xml_path
            ligand.plip_summary = rep.total_counts()
            proj.record_tool("plip")
            proj.record_tool("lxml")
            save_project(proj)
            return rep

        def _done(rep: PLIPReport) -> None:
            self.results_tab.set_plip_running(False)
            self.results_tab.register_plip_report(rep)
            self.log_dock.append_log("success", f"PLIP complete for {ligand.id} ({ligand.name}) pose {pose_id}.")
            self.status_bar.showMessage(f"PLIP complete: {ligand.id} ({ligand.name})")

        worker = FunctionWorker(f"plip:{ligand.id}:{pose_id}", _task)
        self._submit_worker(
            worker,
            busy_message=f"Running PLIP for {ligand.name} pose {pose_id}...",
            on_finished=_done,
        )

    def _run_plip_batch(self, top_k_poses: int) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        msg = f"Running batch PLIP for all ligands (top {top_k_poses} pose(s) each)..."
        self.results_tab.set_plip_running(True, msg)
        self.log_dock.append_log("process", msg)

        def _task() -> list[PLIPReport]:
            svc = PLIPService(config=self.config.plip, tools=self.tools, cancel_event=self._cancel_event)

            def _on_plip_prog(done: int, total: int, res) -> None:
                lvl = "process" if res.ok else "warning"
                detail = "done" if res.ok else (res.error or "failed")
                self._live_log.emit(lvl, f"Batch PLIP [{done}/{total}] {res.name}: {detail}")
                self._busy_progress.emit(done, total, f"Batch PLIP [{done}/{total}]: {res.name}")

            reps = svc.analyze_batch(
                proj,
                top_n_ligands=None,
                top_k_poses=top_k_poses,
                max_workers=self.config.batch.max_parallel_ligands,
                on_progress=_on_plip_prog,
            )
            save_project(proj)
            return reps

        def _done(reps: list[PLIPReport]) -> None:
            self.results_tab.set_plip_running(False)
            for rep in reps:
                self.results_tab.register_plip_report(rep)
            summary = f"Batch PLIP finished: {len(reps)} report(s)."
            self.log_dock.append_log("success", summary)
            self.status_bar.showMessage(summary)

        worker = FunctionWorker("plip_batch", _task)
        self._submit_worker(
            worker,
            busy_message=f"Running batch PLIP (all ligands, top {top_k_poses} pose(s) each)...",
            on_finished=_done,
        )

    def _open_pymol(self, ligand: LigandItem, poses: list[PoseResult]) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            return
        if not self._ensure_tools(["pymol"]):
            return
        rec_pdb = proj.target.prepared_pdb or proj.target.source_path
        pose_paths = [p.pdb_path for p in poses if p.pdb_path and Path(p.pdb_path).is_file()]
        if not pose_paths:
            QMessageBox.warning(self, "No Poses", "No pose PDB files found to open in PyMOL.")
            return
        pml_path = proj.ligand_results_dir(ligand.id) / f"{ligand.name}_view.pml"
        generate_results_pml(rec_pdb, pose_paths, pml_path)
        proj.record_tool("pymol")
        save_project(proj)

        worker = FunctionWorker("pymol", launch_pymol, pml_path, self.tools)
        self._submit_worker(worker)

    def _resolve_or_pick_reference_ligand(self, proj: Project, *, force_prompt: bool = False) -> Path | None:
        if not force_prompt and proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
            return Path(proj.reference_ligand)

        het_options: list[str] = []
        rec_info: StructureInfo | None = None
        if proj.target is not None and Path(proj.target.source_path).is_file():
            rec_info = StructureInfo(proj.target.source_path)
            het_options = [f"{ch}:{res[:3].strip()}:{res[3:].strip()}" for ch, res in rec_info.het_residues]

        if het_options:
            msg = QMessageBox(self)
            msg.setWindowTitle("Reference Co-Crystallized Ligand")
            msg.setText(
                "Choose a reference ligand for heavy-atom RMSD and PyMOL alignment:\n"
                "extract from the Target PDB or browse for an external ligand file."
            )
            extract_btn = msg.addButton("Extract Co-Crystal from Target...", QMessageBox.ButtonRole.AcceptRole)
            browse_btn = msg.addButton("Browse Ligand File...", QMessageBox.ButtonRole.ActionRole)
            cancel_btn = msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()
            clicked = msg.clickedButton()
            if clicked is cancel_btn or clicked is None:
                return None
            if clicked is extract_btn and rec_info is not None and proj.target is not None:
                if len(het_options) == 1:
                    chosen_het = het_options[0]
                else:
                    chosen_het, ok = QInputDialog.getItem(
                        self,
                        "Select Co-Crystallized Ligand",
                        "Co-crystallized ligand residue:",
                        het_options,
                        0,
                        False,
                    )
                    if not ok or not chosen_het:
                        return None
                out_pdb = proj.receptors_dir / f"{proj.target.name}_cocrystal_{chosen_het.replace(':', '_')}.pdb"
                rec_info.extract_het_ligand(chosen_het, out_pdb)
                proj.reference_ligand = out_pdb
                return out_pdb

        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Reference / Co-Crystallized Ligand",
            str(proj.receptors_dir),
            "Ligand Structures (*.pdb *.sdf *.mol2 *.mol);;All Files (*)",
        )
        if not chosen:
            return None
        ref_path = Path(chosen)
        proj.reference_ligand = ref_path
        return ref_path

    def _compute_redock_rmsd(self) -> None:
        proj = self.project
        if proj is None or proj.target is None:
            QMessageBox.warning(self, "No Project", "Load or run a docking project first.")
            return
        ref_path = self._resolve_or_pick_reference_ligand(
            proj,
            force_prompt=(proj.reference_ligand is not None and Path(proj.reference_ligand).is_file()),
        )
        if ref_path is None:
            return

        annotated_ligs = 0
        best_rmsds: list[tuple[str, float]] = []
        for lig in proj.ligands:
            if not lig.target_poses:
                continue
            annotate_poses_with_ref_rmsd(lig.target_poses, ref_path)
            matched = [p.ref_rmsd for p in lig.target_poses if p.ref_rmsd is not None]
            if matched:
                annotated_ligs += 1
                best_rmsds.append((f"{lig.id} ({lig.name})", min(matched)))

        save_project(proj)
        self.results_tab.refresh_ranking(
            select_ligand_id=self.results_tab._current_ligand.id if self.results_tab._current_ligand else None
        )
        if best_rmsds:
            summary_lines = "\n".join(f"• {label}: best RMSD = {val:.3f} A" for label, val in best_rmsds[:10])
            self.log_dock.append_log("success", f"Redocking RMSD vs {ref_path.name} computed for {annotated_ligs} ligand(s).")
            QMessageBox.information(
                self,
                "Redocking RMSD Computed",
                f"Reference: {ref_path.name}\n\n{summary_lines}",
            )
        else:
            QMessageBox.warning(
                self,
                "No Matching Poses",
                f"No docked poses matched the heavy-atom count of {ref_path.name}.",
            )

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
        self.results_tab.refresh_ranking(select_ligand_id=ligand.id)

        rmsd_note = f" (best RMSD = {pose_objs[0].ref_rmsd:.3f} A)" if pose_objs[0].ref_rmsd is not None else ""
        self.log_dock.append_log("process", f"Launching PyMOL co-crystal alignment for {ligand.name}{rmsd_note}...")
        worker = FunctionWorker("pymol_redock", launch_pymol, pml_path, self.tools)
        self._submit_worker(worker)

    def _reset_for_new_docking(self) -> None:
        if self._active_workers > 0:
            reply = QMessageBox.question(
                self,
                "Tasks Running",
                "Background tasks are still running. Cancel them and reset the workspace for a new docking?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self._cancel_event.set()
        elif self.project is not None:
            reply = QMessageBox.question(
                self,
                "New Docking / Reset",
                "Reinitialize the workspace to dock another target/ligand?\n"
                "(Saved files on disk will not be deleted.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self.project = None
        self._target_boxes.clear()
        self._offtarget_boxes.clear()
        self.input_panel.reset()
        self.grid_panel.reset()
        self.docking_panel.reset()
        self.smina_tab.reset()
        self.gnina_tab.reset()
        self.results_tab.set_project(None)
        self.workflow_tabs.setCurrentIndex(0)
        self.tabs.setCurrentWidget(self.lobby_tab)
        self.status_bar.showMessage("Workspace reset — ready for a new docking project.")
        self.log_dock.append_log("info", "Workspace reinitialized for a new docking run.")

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
        event.accept()
