"""Environment diagnostics tab and component installer progress dialog."""

from __future__ import annotations

from pathlib import Path
import threading

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock import __version__
from carbondock.core.citations import CitationEntry, format_citations_text, get_citation
from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import build_install_plan, get_plugins_install_dir, install_component
from carbondock.core.paths import ToolRegistry, check_python_dependencies, has_python_vina
from carbondock.core.wsl_bridge import is_wsl_uri, uninstall_wsl_gnina_runtime
from carbondock.gui.shell.table_utils import fit_adaptive_table_columns, install_adaptive_table_columns
from carbondock.gui.theme.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish
from carbondock.gui.controllers.workers import FunctionWorker

_RECOMMENDED_TOOLS = frozenset({
    "smina",
    "gnina",
    "autodock4",
    "autogrid4",
    "fpocket",
    "posebusters",
    "spyrmsd",
    "pdbfixer",
    "dimorphite-dl",
    "gemmi",
    "PySide6-WebEngine",
    "Bio",
    "pandas",
})

_OPTIONAL_TOOLS = frozenset({
    "p2rank",
    "pymol",
    "prolif",
    "admet-ai",
})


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
        self.title_lbl.setProperty("role", "card_title")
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
        self.log_view.setProperty("mono", True)
        layout.addWidget(self.log_view, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.action_btn = QPushButton("Cancel", self)
        self.action_btn.setObjectName("env_install_btn_action")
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
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        # Compact header with readiness summary pills
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        hdr_title = QLabel("Environment & Plugins", self)
        hdr_title.setProperty("role", "page_title")
        hdr.addWidget(hdr_title)
        hdr.addStretch(1)
        self.summary_bins_pill = QLabel("Binaries: —", self)
        self.summary_bins_pill.setProperty("pill", "neutral")
        self.summary_py_pill = QLabel("Python: —", self)
        self.summary_py_pill.setProperty("pill", "neutral")
        self.summary_plugins_pill = QLabel("Plugins: —", self)
        self.summary_plugins_pill.setProperty("pill", "neutral")
        for pill in (self.summary_bins_pill, self.summary_py_pill, self.summary_plugins_pill):
            hdr.addWidget(pill)
        layout.addLayout(hdr)

        btn_row = QHBoxLayout()
        self.env_search_edit = QLineEdit(self)
        self.env_search_edit.setObjectName("env_search_edit")
        self.env_search_edit.setPlaceholderText("Filter tools or packages…")
        self.env_search_edit.setClearButtonEnabled(True)
        self.env_search_edit.setMinimumWidth(190)
        self.env_search_edit.setMaximumWidth(250)
        self.refresh_btn = QPushButton("Refresh", self)
        self.refresh_btn.setObjectName("env_btn_refresh")
        self.refresh_btn.setToolTip("Refresh environment check")
        self.scan_btn = QPushButton("Scan Folder…", self)
        self.scan_btn.setObjectName("env_btn_scan")
        self.scan_btn.setToolTip("Scan a folder for docking and chemistry binaries")
        self.copy_cit_btn = QPushButton("Copy Citation", self)
        self.copy_cit_btn.setObjectName("env_btn_copy_citation")
        self.export_cit_btn = QPushButton("Export Citations…", self)
        self.export_cit_btn.setObjectName("env_btn_export_citations")
        self.uninstall_wsl_btn = QPushButton("Uninstall WSL2 Runtime", self)
        self.uninstall_wsl_btn.setObjectName("env_btn_uninstall_wsl")
        self.uninstall_wsl_btn.setToolTip("Unregister CarbonDock's private WSL2 GNINA/fpocket runtime")
        self.uninstall_wsl_btn.hide()
        btn_row.addWidget(self.env_search_edit)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.scan_btn)
        btn_row.addWidget(self.uninstall_wsl_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.copy_cit_btn)
        btn_row.addWidget(self.export_cit_btn)

        self.env_tabs = QTabWidget(self)
        self.env_tabs.setObjectName("env_tab_widget")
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

        self.env_search_edit.textChanged.connect(self._apply_search_filter)
        self.refresh_btn.clicked.connect(self.refresh)
        self.scan_btn.clicked.connect(self._scan_folder)
        self.uninstall_wsl_btn.clicked.connect(self._uninstall_wsl_runtime)
        self.copy_cit_btn.clicked.connect(self._copy_selected_citation)
        self.export_cit_btn.clicked.connect(self._export_available_citations)
        self._available_citations: list[CitationEntry] = []
        self._install_workers: list[FunctionWorker] = []
        self._set_button_icons("light")
        self.refresh()

    def _make_table(self) -> QTableWidget:
        tbl = QTableWidget(0, 5, self)
        tbl.setHorizontalHeaderLabels(["Category", "Component", "Status / Path", "Citation", "Action"])
        install_adaptive_table_columns(tbl, padding=14)
        tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(34)
        return tbl

    def _apply_search_filter(self) -> None:
        needle = self.env_search_edit.text().strip().lower()
        for tbl in (self.conda_table, self.pip_table, self.plugins_table):
            for r in range(tbl.rowCount()):
                parts = [it.text() for c in (0, 1, 2) if (it := tbl.item(r, c)) is not None]
                row_text = " ".join(parts).lower()
                tbl.setRowHidden(r, bool(needle and needle not in row_text))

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

    def _uninstall_wsl_runtime(self) -> None:
        reply = QMessageBox.question(
            self,
            "Uninstall Private WSL2 Runtime?",
            "Unregister the private CarbonDock-GNINA WSL2 distro and remove its disk image?\n"
            "(Your personal WSL distributions will not be affected.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        uninstall_wsl_gnina_runtime(install_dir=get_plugins_install_dir() / "wsl_gnina")
        for key in list(self._config.tool_paths.keys()):
            if is_wsl_uri(self._config.tool_paths.get(key)):
                self._config.tool_paths.pop(key, None)
        self._tools.wsl_overrides.clear()
        self._config.save()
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
                    elif comp in _OPTIONAL_TOOLS or comp in _RECOMMENDED_TOOLS:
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
        fit_adaptive_table_columns(tbl, padding=14)

    def refresh(self) -> None:
        import importlib.metadata
        import importlib.util

        py_deps = check_python_dependencies()
        py_vina = has_python_vina()
        conda_rows: list[tuple[str, str, str, bool, bool]] = [("Core", "CarbonDock", f"v{__version__}", False, True)]
        pip_rows: list[tuple[str, str, str, bool, bool]] = []
        plugin_rows: list[tuple[str, str, str, bool, bool]] = []

        for name, path in self._tools.discover_all().items():
            wsl_str = self._tools.describe_tool(name) if self._tools.resolve_wsl_tool(name) is not None else None
            if wsl_str is not None:
                status = wsl_str
                available = True
            elif path is not None:
                status = str(path)
                available = True
            elif name == "vina" and py_vina:
                ver = py_deps.get("vina") or "installed"
                status = f"Python API (vina {ver})"
                available = True
            else:
                status = "NOT FOUND"
                available = False
            if name in {"p2rank", "pymol"}:
                row = ("Optional Plugin", name, status, True, available)
                plugin_rows.append(row)
            elif name in {"smina", "gnina", "autodock4", "autogrid4", "fpocket"}:
                row = ("Docking / Pocket Engine", name, status, True, available)
                conda_rows.append(row)
            else:
                row = ("Binary / Data", name, status, True, available)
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
        pip_rows.append(("Python Package", "dimorphite-dl", dl_ver if dl_ver else "recommended — missing", False, dl_ver is not None))

        # Recommended tools & optional plugins
        recommended_plugin_keys = {"pdbfixer", "PySide6-WebEngine", "posebusters", "spyrmsd"}
        for plugin_key, mod_probe in (
            ("pdbfixer", "pdbfixer"),
            ("prolif", "prolif"),
            ("PySide6-WebEngine", "PySide6.QtWebEngineWidgets"),
            ("posebusters", "posebusters"),
            ("spyrmsd", "spyrmsd"),
            ("admet-ai", None),
        ):
            is_rec = plugin_key in recommended_plugin_keys
            available = False
            status = "recommended — not installed" if is_rec else "optional — not installed"
            if plugin_key == "PySide6-WebEngine":
                from carbondock.gui.viewers.viewer_3d import _load_qwebengineview_cls

                if _load_qwebengineview_cls() is not None:
                    available = True
                    status = "installed"
                else:
                    status = "recommended — unavailable (use Open 3D in Browser or Install...)"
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
            plugin_rows.append(
                ("Recommended Tool" if is_rec else "Optional Plugin", plugin_key, status, plugin_key == "admet-ai", available)
            )

        seen_cit_keys: set[str] = set()
        self._available_citations = []
        self._populate_table(self.conda_table, conda_rows, seen_cit_keys)
        self._populate_table(self.pip_table, pip_rows, seen_cit_keys)
        self._populate_table(self.plugins_table, plugin_rows, seen_cit_keys)
        c_ok = sum(1 for r in conda_rows if r[4])
        p_ok = sum(1 for r in pip_rows if r[4])
        pl_ok = sum(1 for r in plugin_rows if r[4])
        self.summary_bins_pill.setText(f"Binaries: {c_ok}/{len(conda_rows)}")
        self.summary_bins_pill.setProperty("pill", "ok" if c_ok else "warn")
        self.summary_py_pill.setText(f"Python: {p_ok}/{len(pip_rows)}")
        self.summary_py_pill.setProperty("pill", "ok" if p_ok == len(pip_rows) else "warn")
        self.summary_plugins_pill.setText(f"Plugins: {pl_ok}/{len(plugin_rows)}")
        self.summary_plugins_pill.setProperty("pill", "info" if pl_ok else "neutral")
        for pill in (self.summary_bins_pill, self.summary_py_pill, self.summary_plugins_pill):
            repolish(pill)
        has_wsl = bool(self._tools.wsl_overrides) or any(is_wsl_uri(v) for v in self._config.tool_paths.values())
        self.uninstall_wsl_btn.setVisible(has_wsl)
        self._apply_search_filter()
        self.tools_updated.emit()
