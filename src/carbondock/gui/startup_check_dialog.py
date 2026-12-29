"""First-start library & engine readiness popup with 1-click installation suggestions."""

from __future__ import annotations

import importlib.util
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import build_install_plan
from carbondock.core.paths import ToolRegistry, has_python_vina
from carbondock.gui.theme import get_palette, normalize_theme, repolish

_REQUIRED_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    # (key, display_name, role, kind, probe_name)
    ("vina", "AutoDock Vina", "Core docking engine", "bin_or_vina", "vina"),
    ("rdkit", "RDKit", "2D/3D chemistry, descriptors & SAR", "py", "rdkit"),
    ("openbabel", "Open Babel", "Format conversion & fallback prep", "py_or_bin", "openbabel"),
    ("meeko", "Meeko", "Bond-order-safe PDBQT/SDF prep", "py", "meeko"),
    ("pdb2pqr", "PDB2PQR / PROPKA", "Receptor protonation & pKa checks", "py_or_bin", "pdb2pqr"),
    ("plip", "PLIP", "Non-covalent interaction profiling", "py_or_bin", "plip"),
    ("xlsxwriter", "XlsxWriter", "Styled Excel (.xlsx) workbook export", "py", "xlsxwriter"),
)

_OPTIONAL_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    ("smina", "Smina", "Alternative scoring & Vinardo docking", "bin", "smina"),
    ("gnina", "GNINA", "CNN-rescored deep-learning docking", "bin", "gnina"),
    ("autodock4", "AutoDock4", "Physics-based AD4 / AD4Zn docking", "bin", "autodock4"),
    ("pymol", "PyMOL", "External 3D session & ray-traced figures", "bin", "pymol"),
    ("pykvfinder", "pyKVFinder", "3D cavity detection for auto-pocket", "py", "pyKVFinder"),
    ("prolif", "ProLIF", "Secondary interaction fingerprinting", "py", "prolif"),
    ("admet-ai", "ADMET-AI", "Isolated ML ADMET prediction plugin", "admet", "admet-ai"),
    ("posebusters", "PoseBusters", "Physical pose validity checks", "py", "posebusters"),
    ("pdbfixer", "PDBFixer", "Automated missing-atom/loop repair", "py", "pdbfixer"),
)


def _probe_module(mod_name: str) -> bool:
    try:
        return importlib.util.find_spec(mod_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _probe_item(
    spec: tuple[str, str, str, str, str],
    config: CarbonDockConfig,
    tools: ToolRegistry,
) -> dict[str, Any]:
    key, name, role, kind, probe = spec
    installed = False
    detail = "Not installed"
    if kind == "bin_or_vina":
        exe = tools.resolve_tool(probe)
        if exe is not None:
            installed = True
            detail = str(exe)
        elif has_python_vina():
            installed = True
            detail = "Python vina package"
    elif kind == "bin":
        exe = tools.resolve_tool(probe)
        if exe is not None:
            installed = True
            detail = str(exe)
    elif kind == "py":
        if _probe_module(probe):
            installed = True
            detail = "Installed"
    elif kind == "py_or_bin":
        if _probe_module(probe):
            installed = True
            detail = "Installed (Python)"
        else:
            bin_name = "obabel" if probe == "openbabel" else probe
            exe = tools.resolve_tool(bin_name)
            if exe is not None:
                installed = True
                detail = str(exe)
    elif kind == "admet":
        from carbondock.analysis.admet_service import has_admet_ai, resolve_admet_python

        if has_admet_ai(config):
            installed = True
            py = resolve_admet_python(config)
            detail = str(py) if py else "Installed"
        else:
            detail = "Optional (RDKit empirical fallback active)"

    installable = bool(build_install_plan(key).supported)
    return {
        "key": key,
        "name": name,
        "role": role,
        "installed": installed,
        "detail": detail,
        "installable": installable,
    }


def inspect_startup_components(
    config: CarbonDockConfig,
    tools: ToolRegistry,
) -> dict[str, list[dict[str, Any]]]:
    """Return structured readiness status for required and optional libraries/engines."""
    return {
        "required": [_probe_item(spec, config, tools) for spec in _REQUIRED_SPECS],
        "optional": [_probe_item(spec, config, tools) for spec in _OPTIONAL_SPECS],
    }


class StartupEnvironmentDialog(QDialog):
    """First-start library readiness dialog offering 1-click installs for required & optional tools."""

    def __init__(
        self,
        config: CarbonDockConfig,
        tools: ToolRegistry,
        *,
        on_install: Callable[[str], None] | None = None,
        on_open_env: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("startup_env_dialog")
        self.setWindowTitle("CarbonDock — Library & Engine Check")
        self.resize(820, 600)
        self._config = config
        self._tools = tools
        self._on_install = on_install
        self._on_open_env = on_open_env
        self._theme = normalize_theme(config.ui.theme)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header banner
        banner = QFrame(self)
        banner.setProperty("surface", "card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(14, 10, 14, 10)
        b_lay.setSpacing(10)
        tx = QVBoxLayout()
        tx.setSpacing(2)
        title = QLabel("Welcome to CarbonDock — Environment Readiness Check", banner)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Verify core chemistry libraries and optional docking/plugin engines. Missing items can be installed anytime.",
            banner,
        )
        subtitle.setProperty("role", "muted")
        subtitle.setWordWrap(True)
        tx.addWidget(title)
        tx.addWidget(subtitle)
        b_lay.addLayout(tx, 1)
        self.summary_pill = QLabel("Checking…", banner)
        self.summary_pill.setObjectName("startup_env_summary_pill")
        self.summary_pill.setProperty("pill", "info")
        b_lay.addWidget(self.summary_pill)
        root.addWidget(banner)

        req_lbl = QLabel("Required Core Libraries & Tools", self)
        req_lbl.setProperty("role", "card_title")
        root.addWidget(req_lbl)
        self.required_table = self._make_table()
        self.required_table.setObjectName("startup_env_required_table")
        root.addWidget(self.required_table, 2)

        opt_lbl = QLabel("Recommended & Optional Engines / Plugins", self)
        opt_lbl.setProperty("role", "card_title")
        root.addWidget(opt_lbl)
        self.optional_table = self._make_table()
        self.optional_table.setObjectName("startup_env_optional_table")
        root.addWidget(self.optional_table, 3)

        # Footer controls
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.show_again_cb = QCheckBox("Show this check again on next launch", self)
        self.show_again_cb.setObjectName("startup_env_chk_show_again")
        self.open_env_btn = QPushButton("Open Environment Manager…", self)
        self.open_env_btn.setObjectName("startup_env_btn_open_env")
        self.continue_btn = QPushButton("Continue to CarbonDock", self)
        self.continue_btn.setObjectName("startup_env_btn_continue")
        self.continue_btn.setProperty("variant", "primary")
        footer.addWidget(self.show_again_cb)
        footer.addStretch(1)
        footer.addWidget(self.open_env_btn)
        footer.addWidget(self.continue_btn)
        root.addLayout(footer)

        self.open_env_btn.clicked.connect(self._handle_open_env)
        self.continue_btn.clicked.connect(self.accept)
        self.refresh()

    def _make_table(self) -> QTableWidget:
        tbl = QTableWidget(0, 4, self)
        tbl.setHorizontalHeaderLabels(["Component", "Purpose", "Status", "Action"])
        hdr = tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(32)
        return tbl

    def _fill_table(self, tbl: QTableWidget, items: list[dict[str, Any]]) -> None:
        p = get_palette(self._theme)
        tbl.setRowCount(len(items))
        for r_idx, info in enumerate(items):
            name_it = QTableWidgetItem(str(info["name"]))
            role_it = QTableWidgetItem(str(info["role"]))
            status_txt = "Ready" if info["installed"] else "Missing"
            stat_it = QTableWidgetItem(status_txt)
            stat_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            stat_it.setForeground(QColor(p["success"] if info["installed"] else p["warning"]))
            stat_it.setToolTip(str(info["detail"]))
            tbl.setItem(r_idx, 0, name_it)
            tbl.setItem(r_idx, 1, role_it)
            tbl.setItem(r_idx, 2, stat_it)

            if info["installed"]:
                done_lbl = QLabel("Installed", tbl)
                done_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                done_lbl.setProperty("role", "muted")
                tbl.setCellWidget(r_idx, 3, done_lbl)
            elif info["installable"] and self._on_install is not None:
                btn = QPushButton("Install…", tbl)
                btn.setObjectName(f"startup_env_install_{info['key']}")
                btn.setProperty("header_btn", "bordered")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c=False, k=str(info["key"]): self._handle_install(k))
                tbl.setCellWidget(r_idx, 3, btn)
            else:
                na_lbl = QLabel("Manual", tbl)
                na_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                na_lbl.setProperty("role", "muted")
                tbl.setCellWidget(r_idx, 3, na_lbl)

    def refresh(self) -> dict[str, list[dict[str, Any]]]:
        data = inspect_startup_components(self._config, self._tools)
        req = data["required"]
        opt = data["optional"]
        self._fill_table(self.required_table, req)
        self._fill_table(self.optional_table, opt)
        req_ok = sum(1 for item in req if item["installed"])
        req_miss = len(req) - req_ok
        if req_miss == 0:
            self.summary_pill.setText(f"Core Ready ({req_ok}/{len(req)})")
            self.summary_pill.setProperty("pill", "ok")
        else:
            self.summary_pill.setText(f"{req_miss} Required Missing ({req_ok}/{len(req)})")
            self.summary_pill.setProperty("pill", "warn")
        repolish(self.summary_pill)
        self.show_again_cb.setChecked(req_miss > 0)
        return data

    def _handle_install(self, key: str) -> None:
        if self._on_install is not None:
            self._on_install(key)
        self.refresh()

    def _handle_open_env(self) -> None:
        if self._on_open_env is not None:
            self._on_open_env()
        self.refresh()

    def _persist_pref(self) -> None:
        self._config.ui.first_run_check_done = not self.show_again_cb.isChecked()
        self._config.save()

    def accept(self) -> None:
        self._persist_pref()
        super().accept()

    def reject(self) -> None:
        self._persist_pref()
        super().reject()


def show_update_available_dialog(
    mw: Any,
    res: Any,
    *,
    current_version: str,
) -> None:
    """Show the GitHub release update notification dialog with Open / Skip / Later actions."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox

    latest = str(getattr(res, "latest_version", "") or "")
    url = str(getattr(res, "release_url", "") or "https://github.com/IbraHepishy/CarbonDock/releases")
    notes = str(getattr(res, "release_notes", "") or "").strip()
    msg = QMessageBox(mw)
    msg.setIcon(QMessageBox.Icon.Information)
    msg.setWindowTitle(f"CarbonDock v{latest} Available")
    msg.setText(f"A newer version of CarbonDock is available!\n\nCurrent: v{current_version}\nLatest:  v{latest}")
    if notes:
        msg.setDetailedText(notes[:4000])
    open_btn = msg.addButton("Open GitHub Release", QMessageBox.ButtonRole.AcceptRole)
    skip_btn = msg.addButton("Skip This Version", QMessageBox.ButtonRole.DestructiveRole)
    msg.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    msg.exec()
    clicked = msg.clickedButton()
    if clicked is open_btn:
        QDesktopServices.openUrl(QUrl(url))
    elif clicked is skip_btn:
        mw.config.ui.skipped_update_version = latest
        mw.config.save()
        mw.top_header.set_update_available(None)
