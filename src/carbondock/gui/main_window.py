"""Main PySide6 application window with the unified 8-step CarbonDock guided shell."""

from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Any, Callable

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
from carbondock.analysis.consensus import compute_consensus_ranking
from carbondock.analysis.plip_models import PLIPReport
from carbondock.analysis.plip_service import PLIPService
from carbondock.analysis.pose_audit import audit_project_poses
from carbondock.analysis.pymol_bridge import (
    generate_box_preview_pml,
    generate_consensus_pymol_script,
    generate_redock_pymol_script,
    generate_results_pml,
    launch_pymol,
)
from carbondock.analysis.rmsd import annotate_poses_with_ref_rmsd
from carbondock.chemistry.binding_site import compute_series_box
from carbondock.chemistry.filters import annotate_tanimoto_vs_reference
from carbondock.chemistry.ligand_prep import expand_undefined_stereoisomers, prepare_ligand_batch
from carbondock.chemistry.pdb_fetch import (
    extract_pdb_hetnam,
    fetch_alphafold_from_ebi,
    fetch_pdb_from_rcsb,
    is_pdb_code,
    is_uniprot_id,
    resolve_cocrystal_name,
)
from carbondock.chemistry.pockets import detect_and_rank_pockets
from carbondock.chemistry.receptor_prep import prepare_receptor
from carbondock.chemistry.structure import StructureInfo
from carbondock.core.autopilot import evaluate_autopilot_plan
from carbondock.core.cache import DockingCache, compute_docking_cache_key
from carbondock.core.citations import CitationEntry, format_citations_text, get_citation
from carbondock.core.config import CarbonDockConfig, VinaConfig
from carbondock.core.installer import build_install_plan, install_component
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
from carbondock.core.paths import ToolRegistry, check_python_dependencies, has_python_vina
from carbondock.core.project_io import load_project, save_project
from carbondock.core.runner import TaskRunner
from carbondock.engines.ad4_engine import AD4Engine
from carbondock.engines.base import DockingJob, DockingOutcome
from carbondock.engines.smina_engine import SminaEngine
from carbondock.engines.vina_engine import VinaEngine
from carbondock.gui.activity_log import ActivityLogBar
from carbondock.gui.basic_autopilot import BasicAutopilotWidget
from carbondock.gui.icons import svg_icon
from carbondock.gui.results_tab import ResultsTab
from carbondock.gui.settings_tab import SettingsTab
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
from carbondock.gui.theme import apply_theme, get_palette, load_app_icon, load_app_pixmap, normalize_theme
from carbondock.gui.top_header import TopHeaderBar
from carbondock.gui.workers import FunctionWorker


_OPTIONAL_TOOLS = frozenset({"smina", "gnina", "fpocket", "p2rank", "pdbfixer", "prolif", "posebusters", "spyrmsd", "dimorphite-dl", "admet-ai", "gemmi", "PySide6-WebEngine"})
_ENGINE_DIR_TAGS: dict[DockingProgram, str] = {
    DockingProgram.VINA: "vina",
    DockingProgram.SMINA: "smina",
    DockingProgram.GNINA: "gnina",
    DockingProgram.AD4: "ad4",
    DockingProgram.AD4ZN: "ad4zn",
}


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
            "8-step guided workflow supporting AutoDock Vina, AutoDock4/4Zn, Smina, GNINA (CNN), "
            "multi-engine consensus docking (ECR / Mean Rank / Z-Score), MedChem curation, "
            "co-crystal redocking RMSD, and native PLIP interaction profiling.\n\n"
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


class _InstallProgressDialog(QDialog):
    """Live progress window shown while installing a conda/pip/plugin component."""

    log_line = Signal(str)

    def __init__(
        self,
        display_name: str,
        method: str,
        cancel_event: threading.Event,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Installing {display_name}")
        self.setMinimumSize(640, 380)
        self._cancel_event = cancel_event
        self._finished = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        self.title_lbl = QLabel(f"Installing {display_name} ({method})", self)
        self.title_lbl.setStyleSheet("font-size: 11pt; font-weight: 700;")
        self.status_lbl = QLabel("In progress...", self)
        self.status_lbl.setProperty("pill", "info")
        hdr.addWidget(self.title_lbl, 1)
        hdr.addWidget(self.status_lbl)
        layout.addLayout(hdr)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)

        self.log_view = QPlainTextEdit(self)
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setStyleSheet("font-family: monospace; font-size: 9pt;")
        layout.addWidget(self.log_view, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.action_btn = QPushButton("Cancel", self)
        self.action_btn.clicked.connect(self._on_action_clicked)
        btn_row.addWidget(self.action_btn)
        layout.addLayout(btn_row)

        self.log_line.connect(self.append_line)

    def append_line(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        if not self._finished:
            import re

            m = re.search(r"\((\d{1,3})%\)", line)
            if m and line.startswith("Downloading:"):
                pct = max(0, min(100, int(m.group(1))))
                self.progress_bar.setRange(0, 100)
                self.progress_bar.setTextVisible(True)
                self.progress_bar.setValue(pct)
            elif line.startswith("Extracting"):
                self.progress_bar.setRange(0, 0)
                self.progress_bar.setTextVisible(False)

    def mark_finished(self, ok: bool, summary: str) -> None:
        self._finished = True
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if ok else 0)
        self.status_lbl.setText("Completed" if ok else "Failed")
        self.status_lbl.setProperty("pill", "ready" if ok else "missing")
        self.status_lbl.style().unpolish(self.status_lbl)
        self.status_lbl.style().polish(self.status_lbl)
        if summary:
            self.append_line("")
            self.append_line(summary)
        self.action_btn.setText("Close")
        self.action_btn.setProperty("variant", "primary")
        self.action_btn.style().unpolish(self.action_btn)
        self.action_btn.style().polish(self.action_btn)

    def _on_action_clicked(self) -> None:
        if self._finished:
            self.accept()
        else:
            self._cancel_event.set()
            self.append_line("Cancellation requested...")
            self.action_btn.setEnabled(False)


class _EnvironmentTab(QWidget):
    """Diagnostics widget split into Conda/Binaries, Python (pip), and Plugins tabs."""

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

        self.env_tabs = QTabWidget(self)
        self.conda_table = self._make_table()
        self.pip_table = self._make_table()
        self.plugins_table = self._make_table()
        # Keep backward-compatible alias pointing at primary table
        self.table = self.conda_table
        self.env_tabs.addTab(self.conda_table, "Conda / Binaries")
        self.env_tabs.addTab(self.pip_table, "Python (pip)")
        self.env_tabs.addTab(self.plugins_table, "Plugins")
        self._theme = "light"

        layout.addLayout(btn_row)
        layout.addWidget(self.env_tabs, 1)

        self.refresh_btn.clicked.connect(self.refresh)
        self.scan_btn.clicked.connect(self._scan_folder)
        self.copy_cit_btn.clicked.connect(self._copy_selected_citation)
        self.export_cit_btn.clicked.connect(self._export_available_citations)
        self._available_citations: list[CitationEntry] = []
        self._install_workers: list[FunctionWorker] = []
        self._set_button_icons("light")
        self.refresh()

    def _make_table(self) -> QTableWidget:
        tbl = QTableWidget(0, 5, self)
        tbl.setHorizontalHeaderLabels(["Category", "Component", "Status / Path", "Citation", "Action"])
        header = tbl.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        return tbl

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
        chosen, _ = QFileDialog.getOpenFileName(self, f"Locate {name}", str(Path.home()), file_filter)
        if not chosen:
            return
        path = Path(chosen)
        self._tools.overrides[name] = path
        self._config.tool_paths[name] = str(path)
        self._config.save()
        self.refresh()

    def install_component_interactive(self, key: str) -> None:
        """Open the confirmation and progress installer dialog for a component key."""
        self._install_tool(key)

    def _install_tool(self, name: str) -> None:
        plan = build_install_plan(name)
        if not plan.supported:
            QMessageBox.information(self, f"Manual Install Required — {plan.display_name}", plan.notes or plan.description)
            return
        details = [f"Component: {plan.display_name}", f"Method: {plan.method}"]
        if plan.download_url:
            details.append(f"Source URL: {plan.download_url}")
        if plan.command:
            details.append("Command: " + " ".join(plan.command))
        if plan.target_path:
            details.append(f"Target: {plan.target_path}")
        if plan.notes:
            details.append(f"\nNote: {plan.notes}")
        reply = QMessageBox.question(
            self,
            f"Install {plan.display_name}?",
            "\n".join(details) + "\n\nProceed with installation?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        cancel_ev = threading.Event()
        dlg = _InstallProgressDialog(plan.display_name, plan.method, cancel_ev, self)
        dlg.append_line(f"Starting installation of {plan.display_name} via {plan.method}...")
        if plan.command:
            dlg.append_line("Command: " + " ".join(plan.command))
        if plan.download_url:
            dlg.append_line("URL: " + plan.download_url)

        self.refresh_btn.setEnabled(False)
        worker = FunctionWorker(
            f"install:{name}",
            install_component,
            name,
            config=self._config,
            tools=self._tools,
            on_output=lambda line: dlg.log_line.emit(line),
            cancel_event=cancel_ev,
        )
        self._install_workers.append(worker)

        def _done(res) -> None:
            self.refresh_btn.setEnabled(True)
            if worker in self._install_workers:
                self._install_workers.remove(worker)
            self.refresh()
            ok = bool(getattr(res, "ok", False))
            summary = res.message if ok else (res.error or f"Could not install {name}.")
            dlg.mark_finished(ok, summary or f"Finished {name}.")

        def _err(msg: str) -> None:
            self.refresh_btn.setEnabled(True)
            if worker in self._install_workers:
                self._install_workers.remove(worker)
            dlg.mark_finished(False, msg.splitlines()[0] if msg else f"Failed to install {name}.")

        worker.signals.finished.connect(_done)
        worker.signals.error.connect(_err)
        QThreadPool.globalInstance().start(worker)
        dlg.exec()

    def _scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder Containing Docking / Chemistry Binaries", str(Path.home()))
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
        active_tbl = self.env_tabs.currentWidget()
        if not isinstance(active_tbl, QTableWidget):
            active_tbl = self.conda_table
        rows = active_tbl.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "Select Component", "Select a row to copy its citation.")
            return
        comp_cell = active_tbl.item(rows[0].row(), 1)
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

    def _populate_table(
        self,
        tbl: QTableWidget,
        rows: list[tuple[str, str, str, bool, bool]],
        seen_cit_keys: set[str],
    ) -> None:
        p = get_palette(self._theme)
        for r in range(tbl.rowCount()):
            for c in (3, 4):
                w = tbl.cellWidget(r, c)
                if w is not None:
                    tbl.removeCellWidget(r, c)
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
        tbl.clearContents()
        tbl.setRowCount(len(rows))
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
                tbl.setItem(idx, col, cell)
            if entry is not None:
                cit_item = QTableWidgetItem("")
                cit_item.setFlags(cit_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                tbl.setItem(idx, 3, cit_item)
                link = QLabel(f'<a href="{entry.url}" style="color:{p["info"]}; text-decoration:none;">{entry.short_ref}</a>')
                link.setOpenExternalLinks(True)
                link.setAlignment(Qt.AlignmentFlag.AlignCenter)
                tbl.setCellWidget(idx, 3, link)
            else:
                cit_item = QTableWidgetItem("-")
                cit_item.setFlags(cit_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                tbl.setItem(idx, 3, cit_item)
            can_install = build_install_plan(comp).key == comp and comp not in {
                "CarbonDock", "AD4Zn.dat", "PySide6", "Bio", "rdkit", "openbabel", "lxml", "pandas", "xlsxwriter", "numpy", "vina",
            }
            if comp == "vina" and cat == "Binary / Data":
                can_install = True
            if can_browse or can_install:
                act_w = QWidget()
                act_lay = QHBoxLayout(act_w)
                act_lay.setContentsMargins(2, 2, 2, 2)
                act_lay.setSpacing(4)
                if can_browse:
                    b_btn = QPushButton("Browse...", act_w)
                    b_btn.clicked.connect(lambda _checked=False, n=comp: self._browse_tool(n))
                    act_lay.addWidget(b_btn)
                if can_install:
                    i_btn = QPushButton("Reinstall" if available else "Install...", act_w)
                    i_btn.clicked.connect(lambda _checked=False, n=comp: self._install_tool(n))
                    act_lay.addWidget(i_btn)
                tbl.setCellWidget(idx, 4, act_w)
            else:
                empty_cell = QTableWidgetItem("")
                empty_cell.setFlags(empty_cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                tbl.setItem(idx, 4, empty_cell)

    def refresh(self) -> None:
        import importlib.metadata
        import importlib.util

        py_deps = check_python_dependencies()
        py_vina = has_python_vina()
        conda_rows: list[tuple[str, str, str, bool, bool]] = [("Core", "CarbonDock", f"v{__version__}", False, True)]
        pip_rows: list[tuple[str, str, str, bool, bool]] = []
        plugin_rows: list[tuple[str, str, str, bool, bool]] = []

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
            row = ("Plugin Binary" if name == "p2rank" else "Binary / Data", name, status, True, available)
            if name == "p2rank":
                plugin_rows.append(row)
            else:
                conda_rows.append(row)

        for pkg, ver in py_deps.items():
            pip_rows.append(("Python Package", pkg, ver if ver else "missing", False, ver is not None))

        # Check dimorphite-dl inside Python (pip) tab
        dl_ver: str | None = None
        try:
            if importlib.util.find_spec("dimorphite_dl") is not None:
                try:
                    dl_ver = importlib.metadata.version("dimorphite-dl")
                except importlib.metadata.PackageNotFoundError:
                    dl_ver = "installed"
        except (ImportError, ModuleNotFoundError, ValueError):
            dl_ver = None
        pip_rows.append(("Python Package", "dimorphite-dl", dl_ver if dl_ver else "optional — missing", False, dl_ver is not None))

        # Optional plugins
        for plugin_key, mod_probe in (
            ("pdbfixer", "pdbfixer"),
            ("prolif", "prolif"),
            ("PySide6-WebEngine", "PySide6.QtWebEngineWidgets"),
            ("posebusters", "posebusters"),
            ("spyrmsd", "spyrmsd"),
            ("admet-ai", None),
        ):
            available = False
            status = "optional — not installed"
            if plugin_key == "PySide6-WebEngine":
                from carbondock.gui.viewer_3d import _load_qwebengineview_cls

                if _load_qwebengineview_cls() is not None:
                    available = True
                    status = "installed"
                else:
                    status = "optional — unavailable (use Open 3D in Browser or Install...)"
            elif mod_probe is not None:
                try:
                    spec = importlib.util.find_spec(mod_probe)
                except (ImportError, ModuleNotFoundError, ValueError):
                    spec = None
                if spec is not None:
                    if plugin_key == "pdbfixer":
                        try:
                            om_spec = importlib.util.find_spec("openmm")
                        except (ImportError, ModuleNotFoundError, ValueError):
                            om_spec = None
                        if om_spec is not None:
                            available = True
                            status = "installed (with openmm)"
                        else:
                            status = "openmm missing — click Install..."
                    elif plugin_key == "prolif":
                        try:
                            mda_spec = importlib.util.find_spec("MDAnalysis")
                        except (ImportError, ModuleNotFoundError, ValueError):
                            mda_spec = None
                        if mda_spec is not None:
                            available = True
                            status = "installed (with MDAnalysis)"
                        else:
                            status = "MDAnalysis missing — click Install..."
                    else:
                        available = True
                        status = "installed"
            else:
                configured = self._config.tool_paths.get("admet-ai")
                if configured and Path(configured).is_file():
                    available = True
                    status = str(configured)
            plugin_rows.append(("Optional Plugin", plugin_key, status, plugin_key == "admet-ai", available))

        seen_cit_keys: set[str] = set()
        self._available_citations = []
        self._populate_table(self.conda_table, conda_rows, seen_cit_keys)
        self._populate_table(self.pip_table, pip_rows, seen_cit_keys)
        self._populate_table(self.plugins_table, plugin_rows, seen_cit_keys)
        self.tools_updated.emit()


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
        self._target_boxes: dict[str, DockingBox] = {}
        self._offtarget_boxes: dict[str, DockingBox] = {}
        self._cocrystal_names: dict[str, str] = {}
        self._skip_online_ccd_lookup = os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        self._ui_mode = "advanced" if self.config.ui.ui_mode == "advanced" else "basic"
        self._basic_3d_visible = False
        self._in_lobby = True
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
        self.resize(1340, 860)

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

        # Page 0: Start Lobby
        self.start_lobby = StartLobbyWidget(self.config, self.workspace_stack)
        self.workspace_stack.addWidget(self.start_lobby)

        # Page 1: Basic (Autopilot) 3-Screen Workflow
        self.basic_autopilot = BasicAutopilotWidget(self.config, self.tools, self.workspace_stack)
        self.workspace_stack.addWidget(self.basic_autopilot)

        # Page 2: Advanced 8-Step Workbench
        self.advanced_workspace = QWidget(self.workspace_stack)
        self.advanced_workspace.setObjectName("advanced_workspace")
        ws_lay = QHBoxLayout(self.advanced_workspace)
        ws_lay.setContentsMargins(0, 0, 0, 0)
        ws_lay.setSpacing(0)

        self.stepper_rail = StepperRail(self.advanced_workspace)
        ws_lay.addWidget(self.stepper_rail)

        content_col = QWidget(self.advanced_workspace)
        c_lay = QVBoxLayout(content_col)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)

        self.step_stack = QStackedWidget(content_col)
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
        self.back_btn = QPushButton("← Back", self.step_footer)
        self.step_indicator_lbl = QLabel("Step 1 of 8 — Project", self.step_footer)
        self.step_indicator_lbl.setProperty("role", "muted")
        self.next_btn = QPushButton("Next →", self.step_footer)
        self.next_btn.setProperty("variant", "primary")
        f_lay.addWidget(self.back_btn)
        f_lay.addStretch(1)
        f_lay.addWidget(self.step_indicator_lbl)
        f_lay.addStretch(1)
        f_lay.addWidget(self.next_btn)
        c_lay.addWidget(self.step_footer)

        ws_lay.addWidget(content_col, 1)
        self.workspace_stack.addWidget(self.advanced_workspace)
        self.main_splitter.addWidget(self.workspace_stack)

        # 3. Minimized 32 px Bottom Activity Log Bar + Expandable Drawer
        self.activity_log = ActivityLogBar(self.main_splitter)
        self.log_dock = self.activity_log  # compatibility alias
        self.main_splitter.addWidget(self.activity_log)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 0)
        root_layout.addWidget(self.main_splitter, 1)

        self.setCentralWidget(central)

        # Reusable Global Settings & Environment widgets (shown in clean dialogs)
        self.settings_tab = SettingsTab(self.config, self)
        self.settings_tab.hide()
        self.env_tab = _EnvironmentTab(self.config, self.tools, self)
        self.env_tab.hide()

        self._wire_signals()
        self._apply_ui_theme(self.config.ui.theme)
        self._mount_results_tab(self._ui_mode)
        self.show_start_lobby()
        self._update_header_badges()
        self._update_step_statuses()

    def _wire_signals(self) -> None:
        # Top Header Bar
        self.top_header.settings_requested.connect(self._open_settings_dialog)
        self.top_header.environment_requested.connect(self._open_environment_dialog)
        self.top_header.theme_toggled.connect(self._toggle_theme)
        self.top_header.reset_requested.connect(self._reset_for_new_docking)
        self.top_header.about_requested.connect(self._show_about_dialog)
        self.top_header.mode_changed.connect(self._on_header_mode_changed)
        self.top_header.lobby_requested.connect(self.show_start_lobby)

        # Start Lobby
        self.start_lobby.project_created.connect(self._on_lobby_project_created)
        self.start_lobby.project_opened.connect(self._on_lobby_project_opened)
        self.start_lobby.mode_preference_changed.connect(self._on_lobby_mode_pref_changed)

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
        self.back_btn.clicked.connect(lambda: self.go_to_step(self.step_stack.currentIndex() - 1))
        self.next_btn.clicked.connect(lambda: self.go_to_step(self.step_stack.currentIndex() + 1))

        # Activity log drawer resize in splitter
        self.activity_log.drawer_toggled.connect(self._on_log_drawer_toggled)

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
        self.step3_receptor.install_component_requested.connect(self.env_tab.install_component_interactive)
        self.step3_receptor.config_default_saved.connect(self._on_config_changed)
        self.step3_receptor.log_message.connect(self.activity_log.append_log)

        # Step 4
        self.step4_ligands.ligands_changed.connect(self._on_ligands_changed)
        self.step4_ligands.reference_ligand_set.connect(self._on_reference_ligand_set)
        self.step4_ligands.config_default_saved.connect(self._on_config_changed)
        self.step4_ligands.log_message.connect(self.activity_log.append_log)

        # Step 5
        self.step5_prep.prepare_requested.connect(lambda: self._run_preparation(failed_only=False))
        self.step5_prep.reprepare_failed_requested.connect(lambda: self._run_preparation(failed_only=True))
        self.step5_prep.config_default_saved.connect(self._on_config_changed)
        self.step5_prep.log_message.connect(self.activity_log.append_log)

        # Step 6
        self.step6_pocket.boxes_ready.connect(self._on_boxes_ready)
        self.step6_pocket.preview_box_requested.connect(self._preview_box_in_pymol)
        self.step6_pocket.install_component_requested.connect(self.env_tab.install_component_interactive)
        self.step6_pocket.config_default_saved.connect(self._on_config_changed)
        self.step6_pocket.log_message.connect(self.activity_log.append_log)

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
        self.results_tab.install_component_requested.connect(self.env_tab.install_component_interactive)
        self.results_tab.config_default_saved.connect(self._on_config_changed)
        self.results_tab.log_message.connect(self.activity_log.append_log)

        # Global config & env
        self.settings_tab.config_changed.connect(self._on_config_changed)
        self.env_tab.tools_updated.connect(lambda: self.step2_engines.refresh_availability(self.tools))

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
            self.results_tab.set_3d_viewer_visible(True)
        else:
            self.basic_autopilot.mount_results_widget(self.results_tab)
            self.results_tab.set_3d_toggle_available(True)
            self.results_tab.set_3d_viewer_visible(self._basic_3d_visible)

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
            self.basic_autopilot.refresh_from_project(self.project)
        else:
            self.workspace_stack.setCurrentWidget(self.advanced_workspace)
            self._sync_all_steps_from_project()

    def _on_lobby_project_created(self, project: Project, mode: str) -> None:
        self._on_project_created(project, target_mode=mode)

    def _on_lobby_project_opened(self, project: Project, path_str: str, mode: str) -> None:
        self._on_project_loaded(project)
        self._record_recent_project(project, path_str)
        self.set_ui_mode(mode, persist=True)
        if mode == "basic":
            has_poses = any(l.target_poses or l.engine_poses for l in project.ligands)
            self.basic_autopilot.go_to_screen(2 if has_poses else 0)
        else:
            self.go_to_step(7 if any(l.target_poses or l.engine_poses for l in project.ligands) else 0)
        self.activity_log.append_log("success", f"Loaded project: {path_str}")

    def go_to_step(self, index: int) -> None:
        clamped = max(0, min(self.step_stack.count() - 1, index))
        if self.workspace_stack.currentWidget() is not self.advanced_workspace or self._in_lobby:
            self._in_lobby = False
            self._ui_mode = "advanced"
            self.top_header.set_ui_mode("advanced", in_lobby=False)
            self._mount_results_tab("advanced")
            self.workspace_stack.setCurrentWidget(self.advanced_workspace)
        self.step_stack.setCurrentIndex(clamped)
        self.stepper_rail.set_current_step(clamped)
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

    def _on_log_drawer_toggled(self, expanded: bool) -> None:
        total = max(400, self.main_splitter.height())
        if expanded:
            drawer_h = 220
            self.main_splitter.setSizes([max(220, total - drawer_h), drawer_h])
        else:
            self.main_splitter.setSizes([total - ActivityLogBar.BAR_HEIGHT, ActivityLogBar.BAR_HEIGHT])

    def _open_settings_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Global Default Settings (config.json)")
        dlg.resize(680, 620)
        lay = QVBoxLayout(dlg)
        self.settings_tab.apply_config(self.config)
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
        dlg.resize(860, 560)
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
        self.settings_tab.apply_config(self.config)
        self._apply_ui_theme(next_theme)

    def _apply_ui_theme(self, theme_name: str) -> None:
        resolved = apply_theme(QApplication.instance() or self, theme_name)
        self.top_header.apply_theme(resolved)
        self.start_lobby.apply_theme(resolved)
        self.basic_autopilot.apply_theme(resolved)
        self.stepper_rail.apply_theme(resolved)
        self.activity_log.apply_theme(resolved)
        self.step1_project.apply_theme(resolved)
        self.step2_engines.apply_theme(resolved)
        self.step3_receptor.apply_theme(resolved)
        self.step4_ligands.apply_theme(resolved)
        self.step5_prep.apply_theme(resolved)
        self.step6_pocket.apply_theme(resolved)
        self.step7_run.apply_theme(resolved)
        self.results_tab.apply_theme(resolved)
        self.env_tab.apply_theme_icons(resolved)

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
        try:
            proj = load_project(p)
        except Exception as exc:
            QMessageBox.critical(self, "Failed to Open Project", str(exc))
            return
        self._on_project_loaded(proj)
        self._record_recent_project(proj, p)
        self.go_to_step(7)
        self.activity_log.append_log("success", f"Loaded project: {p}")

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
        self._sync_all_steps_from_project()
        self._record_recent_project(project)
        mode = target_mode or self._ui_mode
        if target_mode is not None:
            self.set_ui_mode(mode, persist=True)
            if mode == "basic":
                self.basic_autopilot.go_to_screen(0)
            else:
                self.go_to_step(1)
        else:
            self.go_to_step(1)

    def _on_project_loaded(self, project: Project) -> None:
        self.project = project
        self._cocrystal_names = {}
        if project.target_box.center and project.target_box.size:
            self._target_boxes = {lig.id: project.target_box for lig in project.ligands}
        self._sync_all_steps_from_project()
        self._record_recent_project(project)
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
        self.step3_receptor.load_receptor_path(Path(path_str), is_offtarget=False)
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
            self.step3_receptor.load_receptor_path(Path(path), is_offtarget=False)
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
        self.step4_ligands.ingest_paths([Path(p) for p in paths])
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_smiles_import(self, text: str) -> None:
        if self.project is None or not text.strip():
            return
        self.step4_ligands.smiles_text.setPlainText(text)
        self.step4_ligands._commit_pasted_smiles()
        self.basic_autopilot.refresh_from_project(self.project)

    def _on_basic_ligands_cleared(self) -> None:
        if self.project is None:
            return
        self.step4_ligands._clear_all()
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
        prot_cfg = self.config.protonation
        default_box_size = float(self.config.box.default_box_size)
        box_strategy = str(self.config.batch.box_sizing)
        # Build engines on the Qt main thread (reads step2_engines widget configs safely).
        engine_impls: list[tuple[DockingProgram, Any]] = []
        for eng in engines:
            eng_impl = self._build_engine_for(eng, proj)
            if hasattr(eng_impl, "config"):
                if hasattr(eng_impl.config, "exhaustiveness"):
                    eng_impl.config.exhaustiveness = exhaust
                if hasattr(eng_impl.config, "num_poses"):
                    eng_impl.config.num_poses = num_poses
            engine_impls.append((eng, eng_impl))

        # Respect any user-selected co-crystal box already set on the project.
        chosen_het_sel = (
            proj.target_box.selection
            if (proj.target_box.mode == BoxMode.HETERO and proj.target_box.selection)
            else plan.box_selection
        )

        def _autopilot_task() -> tuple[Project, list[PLIPReport]]:
            assert proj.target is not None
            shared_runner = TaskRunner(cancel_event=self._cancel_event)
            self._register_runner(shared_runner)
            try:
                # Stage 0: Prepare receptor & ligands
                self._autopilot_stage.emit(0, "running", "Preparing receptor and ligands...")
                self._autopilot_progress.emit(10)
                if proj.target.needs_preparation or not (proj.target.prepared_pdbqt and Path(proj.target.prepared_pdbqt).is_file()):
                    prepare_receptor(
                        proj.target,
                        output_dir=proj.receptors_dir,
                        ph=proj.ph,
                        forcefield=self.config.pdb2pqr.forcefield,
                        tools=self.tools,
                        runner=shared_runner,
                        project=proj,
                        on_log=lambda lvl, msg: self._live_log.emit(lvl, msg),
                    )
                if self._cancel_event.is_set():
                    return proj, []
                unready = [
                    l for l in proj.ligands
                    if l.status != LigandStatus.READY or not (l.prepared_pdbqt and Path(l.prepared_pdbqt).is_file())
                ]
                if unready:
                    prepare_ligand_batch(
                        unready,
                        project=proj,
                        ph=proj.ph,
                        protonate=prot_cfg.enabled,
                        strip_salts=prot_cfg.strip_salts,
                        standardize_tautomers=prot_cfg.standardize_tautomers,
                        protonation_backend=prot_cfg.program,
                        max_workers=max_workers,
                        skip_failed=True,
                        tools=self.tools,
                        cancel_event=self._cancel_event,
                    )
                if self._cancel_event.is_set():
                    return proj, []
                ready_n = sum(1 for l in proj.ligands if l.prepared_pdbqt and Path(l.prepared_pdbqt).is_file())
                self._live_log.emit("process", f"Autopilot prep complete: {ready_n}/{len(proj.ligands)} ligand(s) ready.")
                self._autopilot_stage.emit(0, "done", f"Preparation complete ({ready_n}/{len(proj.ligands)} ready).")
                self._autopilot_progress.emit(28)

                # Stage 1: Resolve pocket (default co-crystal hetero, else Auto-Pocket)
                self._autopilot_stage.emit(1, "running", "Resolving binding pocket...")
                rec_for_box = proj.target.source_path if Path(proj.target.source_path).is_file() else proj.target.prepared_pdb
                info = StructureInfo.from_cache(rec_for_box)
                box: DockingBox | None = None
                if chosen_het_sel and (plan.box_mode == BoxMode.HETERO.value or proj.target_box.mode == BoxMode.HETERO):
                    cx, cy, cz = info.selection_center(chosen_het_sel)
                    box = DockingBox(
                        mode=BoxMode.HETERO,
                        selection=chosen_het_sel,
                        center=(cx, cy, cz),
                        size=(default_box_size,) * 3,
                    )
                else:
                    pockets = detect_and_rank_pockets(
                        rec_for_box,
                        ligands=proj.ligands,
                        backend="auto",
                        tools=self.tools,
                        cancel_event=self._cancel_event,
                    )
                    if self._cancel_event.is_set():
                        return proj, []
                    if pockets:
                        top_p = pockets[0]
                        box = DockingBox(
                            mode=BoxMode.AUTOMATIC,
                            selection=top_p.pocket_id,
                            center=top_p.center,
                            size=top_p.recommended_box_size,
                        )
                    else:
                        base_box = DockingBox(mode=BoxMode.AUTOMATIC, size=(default_box_size,) * 3)
                        box_map = compute_series_box(
                            info,
                            base_box,
                            proj.ligands,
                            strategy=box_strategy,
                            auto_detect_pocket=True,
                            tools=self.tools,
                        )
                        box = next(
                            iter(box_map.values()),
                            DockingBox(
                                mode=BoxMode.AUTOMATIC,
                                center=info.geometric_center(),
                                size=(default_box_size,) * 3,
                            ),
                        )
                proj.target_box = box
                self._target_boxes = {lig.id: box for lig in proj.ligands}
                lbl = f"{chosen_het_sel} — {plan.box_selection_name}" if (chosen_het_sel and plan.box_selection_name) else (box.selection or "Auto-Pocket")
                self._live_log.emit("process", f"Autopilot pocket resolved: {lbl} center={box.center} size={box.size}")
                self._autopilot_stage.emit(1, "done", f"Pocket resolved: {lbl}")
                self._autopilot_progress.emit(42)

                if self._cancel_event.is_set():
                    return proj, []

                # Stage 2: Docking & 5-layer Pose Audit
                candidates = [l for l in proj.ligands if l.prepared_pdbqt and Path(l.prepared_pdbqt).is_file()]
                if not candidates:
                    msg = "No prepared ligands available for docking."
                    self._live_log.emit("error", msg)
                    self._autopilot_stage.emit(2, "failed", msg)
                    return proj, []

                self._autopilot_stage.emit(2, "running", f"Docking {len(candidates)} ligand(s) with {', '.join(plan.engines)}...")
                by_lig = {l.id: l for l in candidates}
                cache = DockingCache(proj.db_path) if use_cache else None
                is_consensus = len(engine_impls) >= 2

                for eng_idx, (eng, engine_impl) in enumerate(engine_impls):
                    if self._cancel_event.is_set():
                        break
                    eng_key = eng.value
                    eng_tag = _ENGINE_DIR_TAGS.get(eng, "dock")
                    jobs: list[DockingJob] = []
                    ck_map: dict[str, str] = {}
                    for lig in candidates:
                        base_out = proj.ligand_results_dir(lig.id) / eng_tag if is_consensus else proj.ligand_results_dir(lig.id)
                        ck = (
                            compute_docking_cache_key(
                                proj.target.prepared_pdbqt or proj.target.source_path,
                                lig.prepared_pdbqt or lig.source_path,
                                box,
                                eng_key,
                                {"exhaustiveness": exhaust, "num_poses": num_poses},
                                score_only=False,
                            )
                            if cache is not None
                            else ""
                        )
                        cached = cache.get(ck) if (cache is not None and ck) else None
                        if cached is not None:
                            for cp in cached:
                                cp.engine = eng_key
                            lig.engine_poses[eng_key] = cached
                            lig.engine_statuses[eng_key] = "completed"
                            if not lig.target_poses or eng_idx == 0:
                                lig.target_poses = cached
                            self._live_log.emit("info", f"[{eng_key}] {lig.name}: [CACHE HIT] ({len(cached)} pose(s))")
                        else:
                            jobs.append(DockingJob(ligand=lig, receptor=proj.target, box=box, output_dir=base_out / "target"))
                            if ck:
                                ck_map[lig.id] = ck
                    outcomes = engine_impl.dock_batch(jobs, max_workers=max_workers, skip_failed=True) if jobs else []
                    for out in outcomes:
                        lig = by_lig.get(out.ligand_id)
                        if lig is None:
                            continue
                        if out.ok:
                            for pose in out.poses:
                                pose.engine = eng_key
                            if cache is not None and out.ligand_id in ck_map:
                                cache.put(ck_map[out.ligand_id], out.poses, meta={"engine": eng_key, "ligand_id": out.ligand_id})
                            lig.engine_poses[eng_key] = out.poses
                            lig.engine_statuses[eng_key] = "completed"
                            if not lig.target_poses or eng_idx == 0:
                                lig.target_poses = out.poses
                            best_aff = f"{min(p.affinity_kcal for p in out.poses):.2f} kcal/mol" if out.poses else "no poses"
                            self._live_log.emit("success", f"[{eng_key}] {lig.name}: OK ({len(out.poses)} pose(s), best {best_aff})")
                        else:
                            lig.engine_statuses[eng_key] = "failed"
                            lig.engine_errors[eng_key] = out.error or "error"
                            self._live_log.emit("warning", f"[{eng_key}] {lig.name}: FAILED — {out.error or 'error'}")
                    self._autopilot_progress.emit(42 + int(34 * (eng_idx + 1) / max(1, len(engine_impls))))

                if self._cancel_event.is_set():
                    return proj, []

                completed_n = 0
                for lig in candidates:
                    if any(lig.engine_poses.get(e.value) for e in engines):
                        lig.status = LigandStatus.COMPLETED
                        completed_n += 1
                    else:
                        lig.status = LigandStatus.FAILED
                        lig.error = "; ".join(f"{k}: {v}" for k, v in lig.engine_errors.items()) or "All engines failed"

                if completed_n == 0:
                    self._autopilot_stage.emit(2, "failed", "All docking jobs failed — check Activity Log.")
                    save_project(proj)
                    return proj, []

                if proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
                    ref_path = Path(proj.reference_ligand)
                    for lig in candidates:
                        if lig.target_poses:
                            annotate_poses_with_ref_rmsd(lig.target_poses, ref_path)
                        for e_poses in lig.engine_poses.values():
                            annotate_poses_with_ref_rmsd(e_poses, ref_path)

                if is_consensus:
                    compute_consensus_ranking(
                        proj.ligands,
                        [e.value for e in engines],
                        method=proj.consensus_method,
                        pose_rmsd_cutoff=rmsd_cutoff,
                        compute_pose_rmsd=True,
                    )
                self._autopilot_stage.emit(2, "done", f"Docking finished ({completed_n}/{len(candidates)} completed).")

                # Stage 3: PLIP + 5-layer Pose Audit
                self._autopilot_stage.emit(3, "running", "Running Pose Audit & interactions...")
                plip_reports: list[PLIPReport] = []
                if plip_top_n > 0 and not self._cancel_event.is_set():
                    try:
                        svc = PLIPService(config=self.config.plip, tools=self.tools, cancel_event=self._cancel_event)
                        plip_reports = svc.analyze_batch(proj, top_k_poses=plip_top_n, max_workers=max_workers, skip_failed=True)
                    except Exception as exc:  # noqa: BLE001
                        self._live_log.emit("warning", f"Autopilot PLIP skipped: {exc}")
                if self._cancel_event.is_set():
                    return proj, []
                try:
                    audit_project_poses(proj, plip_reports=plip_reports, pose_rmsd_cutoff=rmsd_cutoff)
                except Exception as exc:  # noqa: BLE001
                    self._live_log.emit("warning", f"Autopilot Pose Audit skipped: {exc}")

                save_project(proj)
                self._autopilot_stage.emit(3, "done", f"Evidence profile ready ({len(plip_reports)} PLIP report(s)).")
                self._autopilot_progress.emit(100)
                return proj, plip_reports
            finally:
                self._unregister_runner(shared_runner)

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

    def _on_reference_ligand_set(self, ref_path: Path) -> None:
        if self.project is not None:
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
        self.env_tab._config = cfg
        self.step1_project.apply_config(cfg)
        self.step2_engines.apply_config(cfg)
        self.step3_receptor.apply_config(cfg)
        self.step4_ligands.apply_config(cfg)
        self.step5_prep.apply_config(cfg)
        self.step6_pocket.apply_config(cfg)
        self.step7_run.apply_config(cfg)
        self.results_tab.apply_config(cfg)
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

        def _prep_task() -> Project:
            assert proj.target is not None
            shared_runner = TaskRunner(cancel_event=self._cancel_event)
            self._register_runner(shared_runner)
            try:
                if not failed_only:
                    self._live_log.emit("process", f"Preparing target receptor: {proj.target.name} (pH {proj.ph:.2f})...")
                    self._busy_progress.emit(0, 0, f"Preparing receptor {proj.target.name}...")
                    prepare_receptor(
                        proj.target,
                        output_dir=proj.receptors_dir,
                        ph=proj.ph,
                        forcefield=ff,
                        tools=self.tools,
                        runner=shared_runner,
                        project=proj,
                        on_log=lambda lvl, msg: self._live_log.emit(lvl, msg),
                    )
                    if self._cancel_event.is_set():
                        return proj
                    self._live_log.emit("success", f"Target receptor ready: {proj.target.name}")
                    if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is not None:
                        self._live_log.emit("process", f"Preparing off-target receptor: {proj.offtarget.name}...")
                        prepare_receptor(
                            proj.offtarget,
                            output_dir=proj.receptors_dir,
                            ph=proj.ph,
                            forcefield=ff,
                            tools=self.tools,
                            runner=shared_runner,
                            project=proj,
                            on_log=lambda lvl, msg: self._live_log.emit(lvl, msg),
                        )
                        if self._cancel_event.is_set():
                            return proj
                        self._live_log.emit("success", f"Off-target receptor ready: {proj.offtarget.name}")

                if enum_stereo and not failed_only:
                    proj.ligands = expand_undefined_stereoisomers(
                        proj.ligands,
                        proj.ligands_dir,
                        max_stereoisomers=max_stereo,
                    )

                target_ligs = [l for l in proj.ligands if l.status == LigandStatus.FAILED] if failed_only else proj.ligands

                def _on_lig_prog(done: int, total: int, res) -> None:
                    lig = res.value if isinstance(getattr(res, "value", None), LigandItem) else None
                    if lig is not None and lig.status == LigandStatus.READY:
                        prot_lbl = {
                            "dimorphite_dl": f"Dimorphite-DL (pH {proj.ph:.1f})",
                            "obabel": f"Open Babel (pH {proj.ph:.1f})",
                            "disabled": "disabled",
                            "prebuilt": "prebuilt",
                        }.get(lig.protonation_backend, lig.protonation_backend or "default")
                        pdbqt_lbl = {"meeko": "Meeko", "obabel": "Open Babel", "prebuilt": "prebuilt"}.get(
                            lig.prep_backend, lig.prep_backend or "default"
                        )
                        note = f" [{lig.prep_note}]" if lig.prep_note else ""
                        msg = f"Prepared [{done}/{total}] {lig.id} ({lig.name}) — Protonation: {prot_lbl} | PDBQT: {pdbqt_lbl}{note}"
                        self._live_log.emit("process", msg)
                        self._busy_progress.emit(done, total, f"Preparing ligands [{done}/{total}]: {lig.name}")
                    elif lig is not None:
                        self._live_log.emit("warning", f"Ligand failed [{done}/{total}] {lig.id}: {lig.error or 'error'}")
                        self._busy_progress.emit(done, total, f"Preparing ligands [{done}/{total}]: {lig.name}")

                prepare_ligand_batch(
                    target_ligs,
                    project=proj,
                    ph=proj.ph,
                    protonate=protonate,
                    strip_salts=strip_salts,
                    standardize_tautomers=tautomers,
                    protonation_backend=prot_backend,
                    max_workers=max_workers,
                    skip_failed=self.config.batch.skip_failed,
                    tools=self.tools,
                    cancel_event=self._cancel_event,
                    on_progress=_on_lig_prog,
                )
                if not self._cancel_event.is_set():
                    save_project(proj)
                return proj
            finally:
                self._unregister_runner(shared_runner)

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
        if program == DockingProgram.VINA:
            return VinaEngine(
                config=self.step2_engines.build_vina_config(),
                tools=self.tools,
                cancel_event=self._cancel_event,
                on_output=self._emit_process_output,
            )
        if program == DockingProgram.SMINA:
            sc = self.step2_engines.build_smina_config()
            vcfg = VinaConfig(cpu=sc.cpu, exhaustiveness=sc.exhaustiveness, num_poses=sc.num_poses, scoring=sc.scoring, seed=sc.seed)
            return SminaEngine(
                use_gnina=False,
                config=vcfg,
                tools=self.tools,
                cancel_event=self._cancel_event,
                on_output=self._emit_process_output,
            )
        if program == DockingProgram.GNINA:
            gc = self.step2_engines.build_gnina_config()
            vcfg = VinaConfig(cpu=gc.cpu, exhaustiveness=gc.exhaustiveness, num_poses=gc.num_poses, scoring=gc.scoring, seed=gc.seed)
            return SminaEngine(
                use_gnina=True,
                cnn_scoring=gc.cnn_scoring,
                config=vcfg,
                tools=self.tools,
                cancel_event=self._cancel_event,
                on_output=self._emit_process_output,
                cnn_model=gc.cnn_model,
                no_gpu=gc.no_gpu,
            )
        return AD4Engine(
            is_zn=(program == DockingProgram.AD4ZN),
            config=self.step2_engines.build_ad4_config(),
            parameter_file=proj.para_file,
            tools=self.tools,
            cancel_event=self._cancel_event,
            on_output=self._emit_process_output,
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
        is_consensus = len(engines) >= 2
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

        def _dock_task() -> tuple[Project, list[PLIPReport]]:
            assert proj.target is not None
            total_ops = len(candidates) * len(engines) * (2 if (proj.mode == DockingMode.OFF_TARGET and proj.offtarget) else 1)
            done_ops = 0
            by_lig = {lig.id: lig for lig in candidates}
            offtarget_name = proj.offtarget.name if proj.offtarget is not None else None
            cache = DockingCache(proj.db_path) if use_cache else None

            for eng, engine_impl in engine_impls:
                if self._cancel_event.is_set():
                    break
                eng_key = eng.value
                eng_tag = _ENGINE_DIR_TAGS.get(eng, "dock")
                proj.record_tool("autodock4" if eng in {DockingProgram.AD4, DockingProgram.AD4ZN} else eng_tag)
                if eng == DockingProgram.AD4ZN:
                    proj.record_tool("autodock4zn")

                eng_cfg = getattr(engine_impl, "config", None)
                eng_params: dict[str, Any] = {}
                if eng_cfg is not None:
                    for attr in ("scoring", "exhaustiveness", "num_poses", "seed", "ga_num_eval", "ga_run", "rmstol"):
                        if hasattr(eng_cfg, attr):
                            eng_params[attr] = getattr(eng_cfg, attr)
                if eng == DockingProgram.GNINA:
                    eng_params["cnn_scoring"] = getattr(engine_impl, "cnn_scoring", "")
                    eng_params["cnn_model"] = getattr(engine_impl, "cnn_model", "")

                jobs: list[DockingJob] = []
                job_cache_keys: dict[tuple[str, str], str] = {}
                for lig in candidates:
                    lig.status = LigandStatus.DOCKING
                    lig.engine_statuses[eng_key] = "running"
                    box = self._target_boxes.get(lig.id, proj.target_box)
                    base_out = proj.ligand_results_dir(lig.id) / eng_tag if is_consensus else proj.ligand_results_dir(lig.id)

                    tgt_job = DockingJob(
                        ligand=lig,
                        receptor=proj.target,
                        box=box,
                        output_dir=base_out / "target",
                        score_only=score_only,
                    )
                    tgt_ck = (
                        compute_docking_cache_key(
                            proj.target.prepared_pdbqt or proj.target.source_path,
                            lig.prepared_pdbqt or lig.source_path,
                            box,
                            eng_key,
                            eng_params,
                            score_only=score_only,
                        )
                        if cache is not None
                        else ""
                    )
                    cached_tgt = cache.get(tgt_ck) if (cache is not None and tgt_ck) else None
                    if cached_tgt is not None:
                        for cp in cached_tgt:
                            cp.engine = eng_key
                        lig.engine_poses[eng_key] = cached_tgt
                        lig.engine_statuses[eng_key] = "completed"
                        if not lig.target_poses or eng == engines[0]:
                            lig.target_poses = cached_tgt
                        done_ops += 1
                        self._live_log.emit("info", f"[{ek_lbl}] {lig.id}: [CACHE HIT]" if (ek_lbl := eng_key) else "")
                        self._batch_progress.emit(done_ops, total_ops, f"[{eng_key}] {lig.id} — CACHE HIT")
                    else:
                        jobs.append(tgt_job)
                        if tgt_ck:
                            job_cache_keys[(lig.id, proj.target.name)] = tgt_ck

                    if proj.mode == DockingMode.OFF_TARGET and proj.offtarget is not None:
                        box_b = self._offtarget_boxes.get(lig.id, proj.offtarget_box)
                        off_job = DockingJob(
                            ligand=lig,
                            receptor=proj.offtarget,
                            box=box_b,
                            output_dir=base_out / "offtarget",
                            is_offtarget=True,
                            score_only=False,
                        )
                        off_ck = (
                            compute_docking_cache_key(
                                proj.offtarget.prepared_pdbqt or proj.offtarget.source_path,
                                lig.prepared_pdbqt or lig.source_path,
                                box_b,
                                eng_key,
                                eng_params,
                                score_only=False,
                            )
                            if cache is not None
                            else ""
                        )
                        cached_off = cache.get(off_ck) if (cache is not None and off_ck) else None
                        if cached_off is not None:
                            for cp in cached_off:
                                cp.engine = eng_key
                            lig.offtarget_engine_poses[eng_key] = cached_off
                            if not lig.offtarget_poses or eng == engines[0]:
                                lig.offtarget_poses = cached_off
                            done_ops += 1
                            self._live_log.emit("info", f"[{eng_key}] {lig.id} (off-target): [CACHE HIT]")
                            self._batch_progress.emit(done_ops, total_ops, f"[{eng_key}] {lig.id} (off-target) — CACHE HIT")
                        else:
                            jobs.append(off_job)
                            if off_ck:
                                job_cache_keys[(lig.id, proj.offtarget.name)] = off_ck

                def _on_prog(_d: int, _t: int, out: DockingOutcome, ek: str = eng_key) -> None:
                    nonlocal done_ops
                    done_ops += 1
                    st_txt = "OK" if out.ok else f"FAILED: {out.error or 'error'}"
                    self._live_log.emit("success" if out.ok else "warning", f"[{ek}] {out.ligand_id}: {st_txt}")
                    self._batch_progress.emit(done_ops, total_ops, f"[{ek}] {out.ligand_id} — {st_txt}")

                outcomes = (
                    engine_impl.dock_batch(
                        jobs,
                        max_workers=max_workers,
                        skip_failed=skip_failed,
                        on_progress=_on_prog,
                    )
                    if jobs
                    else []
                )

                for out in outcomes:
                    lig = by_lig.get(out.ligand_id)
                    if lig is None:
                        continue
                    is_off = offtarget_name is not None and out.receptor_name == offtarget_name
                    if out.ok:
                        for pose in out.poses:
                            pose.engine = eng_key
                        ck_hit = job_cache_keys.get((out.ligand_id, out.receptor_name))
                        if cache is not None and ck_hit:
                            cache.put(ck_hit, out.poses, meta={"engine": eng_key, "ligand_id": out.ligand_id})
                        if is_off:
                            lig.offtarget_engine_poses[eng_key] = out.poses
                            if not lig.offtarget_poses or eng == engines[0]:
                                lig.offtarget_poses = out.poses
                        else:
                            lig.engine_poses[eng_key] = out.poses
                            lig.engine_statuses[eng_key] = "completed"
                            if not lig.target_poses or eng == engines[0]:
                                lig.target_poses = out.poses
                    else:
                        if not is_off:
                            lig.engine_statuses[eng_key] = "failed"
                            lig.engine_errors[eng_key] = out.error or "error"

            if self._cancel_event.is_set():
                return proj, []

            for lig in candidates:
                if any(lig.engine_poses.get(e.value) for e in engines):
                    lig.status = LigandStatus.COMPLETED
                else:
                    lig.status = LigandStatus.FAILED
                    lig.error = "; ".join(f"{k}: {v}" for k, v in lig.engine_errors.items()) or "All engines failed"

            if proj.reference_ligand is not None and Path(proj.reference_ligand).is_file():
                ref_path = Path(proj.reference_ligand)
                for lig in candidates:
                    if lig.target_poses:
                        annotate_poses_with_ref_rmsd(lig.target_poses, ref_path)
                    for e_poses in lig.engine_poses.values():
                        annotate_poses_with_ref_rmsd(e_poses, ref_path)

            if is_consensus:
                compute_consensus_ranking(
                    proj.ligands,
                    [e.value for e in engines],
                    method=proj.consensus_method,
                    ecr_sigma=ecr_sigma,
                    pose_rmsd_cutoff=pose_rmsd_cutoff,
                    compute_pose_rmsd=True,
                )

            plip_reports: list[PLIPReport] = []
            if auto_plip and not score_only and not self._cancel_event.is_set():
                svc = PLIPService(config=self.config.plip, tools=self.tools, cancel_event=self._cancel_event)
                self._live_log.emit("process", "Running post-docking PLIP interaction profiling...")
                try:
                    plip_reports = svc.analyze_batch(
                        proj,
                        top_k_poses=plip_top_n,
                        max_workers=max_workers,
                        skip_failed=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._live_log.emit("warning", f"Post-docking PLIP skipped: {exc}")

            try:
                audit_project_poses(
                    proj,
                    plip_reports=plip_reports,
                    pose_rmsd_cutoff=pose_rmsd_cutoff,
                )
            except Exception as exc:  # noqa: BLE001
                self._live_log.emit("warning", f"5-layer Pose Audit skipped: {exc}")

            save_project(proj)
            return proj, plip_reports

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
        pose_paths = [p.pdb_path for p in poses if p.pdb_path and Path(p.pdb_path).is_file()]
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
        engine_pose_paths: dict[str, Path] = {}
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
        event.accept()
