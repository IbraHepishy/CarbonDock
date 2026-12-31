"""First-start 4-tab setup guide and tool readiness dialog with 1-click installs."""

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
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.config import CarbonDockConfig
from carbondock.core.installer import build_install_plan
from carbondock.core.paths import ToolRegistry, has_python_vina
from carbondock.gui.shell.table_utils import fit_adaptive_table_columns, install_adaptive_table_columns
from carbondock.gui.theme import get_palette, normalize_theme, repolish

# (key, display_name, role, kind, probe_name)
_REQUIRED_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    ("vina", "AutoDock Vina", "Core docking engine", "bin_or_vina", "vina"),
    ("rdkit", "RDKit", "2D/3D chemistry, descriptors & SAR", "py", "rdkit"),
    ("openbabel", "Open Babel", "Format conversion & fallback prep", "py_or_bin", "openbabel"),
    ("meeko", "Meeko", "Bond-order-safe PDBQT/SDF prep", "py", "meeko"),
    ("pdb2pqr", "PDB2PQR / PROPKA", "Receptor protonation & pKa checks", "py_or_bin", "pdb2pqr"),
    ("plip", "PLIP", "Non-covalent interaction profiling", "py_or_bin", "plip"),
    ("gemmi", "Gemmi", "Fast PDB / mmCIF structure parsing", "py", "gemmi"),
    ("dimorphite-dl", "Dimorphite-DL", "pH-aware ligand protonation", "py", "dimorphite_dl"),
    ("pykvfinder", "pyKVFinder", "3D cavity detection for auto-pocket", "py", "pyKVFinder"),
    ("PySide6-WebEngine", "PySide6 WebEngine", "Embedded 3Dmol.js molecular viewer", "webengine", "PySide6.QtWebEngineWidgets"),
    ("xlsxwriter", "XlsxWriter", "Styled Excel (.xlsx) workbook export", "py", "xlsxwriter"),
)

_RECOMMENDED_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    ("gnina", "GNINA", "CNN-scored deep-learning docking & reranking (WSL2 on Windows)", "bin", "gnina"),
    ("smina", "Smina", "Vinardo / custom scoring & consensus docking", "bin", "smina"),
    ("autodock4", "AutoDock4", "Physics-based AD4 / AD4Zn parallel LGA docking", "bin", "autodock4"),
    ("autogrid4", "AutoGrid4", "Grid-map generator required by AutoDock4 / AD4Zn", "bin", "autogrid4"),
    ("posebusters", "PoseBusters", "Physical pose validity checks (bond/angle/clash/volume)", "py", "posebusters"),
    ("spyrmsd", "spyrmsd", "Symmetry-corrected heavy-atom redocking RMSD", "py", "spyrmsd"),
    ("pdbfixer", "PDBFixer", "Selective missing-atom & altloc receptor repair (with OpenMM)", "pdbfixer", "pdbfixer"),
    ("fpocket", "fpocket", "Consensus pocket partner with pyKVFinder (WSL2 on Windows)", "bin", "fpocket"),
)

_OPTIONAL_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    ("prolif", "ProLIF", "Secondary interaction fingerprinting (with MDAnalysis)", "prolif", "prolif"),
    ("admet-ai", "ADMET-AI", "Isolated ML ADMET predictor (RDKit fallback active)", "admet", "admet-ai"),
    ("p2rank", "P2Rank", "Standalone ML pocket detector (requires Java 11+)", "bin", "p2rank"),
    ("pymol", "PyMOL", "External 3D session & ray-traced figures", "bin", "pymol"),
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
    *,
    tier: str,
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
    elif kind == "webengine":
        from carbondock.gui.viewers.viewer_3d import _load_qwebengineview_cls

        if _load_qwebengineview_cls() is not None:
            installed = True
            detail = "Installed"
        else:
            detail = "Unavailable (use Open 3D in Browser or Install…)"
    elif kind == "pdbfixer":
        if _probe_module("pdbfixer"):
            if _probe_module("openmm"):
                installed = True
                detail = "Installed (with OpenMM)"
            else:
                detail = "OpenMM missing — click Install…"
    elif kind == "prolif":
        if _probe_module("prolif"):
            if _probe_module("MDAnalysis"):
                installed = True
                detail = "Installed (with MDAnalysis)"
            else:
                detail = "MDAnalysis missing — click Install…"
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
        "tier": tier,
        "installed": installed,
        "detail": detail,
        "installable": installable,
    }


def inspect_startup_components(
    config: CarbonDockConfig,
    tools: ToolRegistry,
) -> dict[str, list[dict[str, Any]]]:
    """Return readiness status grouped into required, recommended, optional, and all."""
    req = [_probe_item(spec, config, tools, tier="Core Required") for spec in _REQUIRED_SPECS]
    rec = [_probe_item(spec, config, tools, tier="Recommended") for spec in _RECOMMENDED_SPECS]
    opt = [_probe_item(spec, config, tools, tier="Optional") for spec in _OPTIONAL_SPECS]
    return {
        "required": req,
        "recommended": rec,
        "optional": opt,
        "all": [*req, *rec, *opt],
    }


class StartupEnvironmentDialog(QDialog):
    """First-start 4-tab setup guide covering core, recommended, optional, and all tools."""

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
        self.setWindowTitle("CarbonDock — Setup & Tool Readiness Guide")
        self.resize(900, 640)
        self._config = config
        self._tools = tools
        self._on_install = on_install
        self._on_open_env = on_open_env
        self._theme = normalize_theme(config.ui.theme)
        self._initial_tab_selected = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        banner = QFrame(self)
        banner.setProperty("surface", "card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(14, 10, 14, 10)
        b_lay.setSpacing(10)
        tx = QVBoxLayout()
        tx.setSpacing(2)
        title = QLabel("Welcome to CarbonDock — Setup & Tool Readiness Guide", banner)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Install required core libraries first, add recommended docking & validation tools (GNINA, Smina, AutoDock4, PoseBusters), or enable optional plugins anytime.",
            banner,
        )
        subtitle.setProperty("role", "muted")
        subtitle.setWordWrap(True)
        tx.addWidget(title)
        tx.addWidget(subtitle)
        b_lay.addLayout(tx, 1)

        pills_col = QVBoxLayout()
        pills_col.setSpacing(4)
        self.summary_pill = QLabel("Checking…", banner)
        self.summary_pill.setObjectName("startup_env_summary_pill")
        self.summary_pill.setProperty("pill", "info")
        self.summary_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pills_row = QHBoxLayout()
        pills_row.setSpacing(4)
        self.req_pill = QLabel("Core: —", banner)
        self.req_pill.setProperty("pill", "neutral")
        self.rec_pill = QLabel("Rec: —", banner)
        self.rec_pill.setProperty("pill", "neutral")
        self.opt_pill = QLabel("Opt: —", banner)
        self.opt_pill.setProperty("pill", "neutral")
        for pl in (self.req_pill, self.rec_pill, self.opt_pill):
            pills_row.addWidget(pl)
        pills_col.addWidget(self.summary_pill)
        pills_col.addLayout(pills_row)
        b_lay.addLayout(pills_col)
        root.addWidget(banner)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("startup_env_tabs")

        # Tab 0: Core Required
        req_page = QWidget(self.tabs)
        req_lay = QVBoxLayout(req_page)
        req_lay.setContentsMargins(8, 8, 8, 8)
        req_lay.setSpacing(6)
        req_note = QLabel(
            "Core libraries and AutoDock Vina are required for baseline receptor/ligand preparation, docking, 3D/2D viewing, PLIP analysis, and Excel export.",
            req_page,
        )
        req_note.setProperty("role", "muted")
        req_note.setWordWrap(True)
        self.required_table = self._make_table(include_tier=False)
        self.required_table.setObjectName("startup_env_required_table")
        req_lay.addWidget(req_note)
        req_lay.addWidget(self.required_table, 1)
        self.tabs.addTab(req_page, "Core Required")

        # Tab 1: Recommended Engines & Validation
        rec_page = QWidget(self.tabs)
        rec_lay = QVBoxLayout(rec_page)
        rec_lay.setContentsMargins(8, 8, 8, 8)
        rec_lay.setSpacing(6)
        rec_note = QLabel(
            "Install these valued docking engines and validation tools for multi-engine consensus, CNN reranking, PoseBusters pose audit, receptor repair, and consensus pockets. On Windows, GNINA and fpocket install via a private WSL2 runtime.",
            rec_page,
        )
        rec_note.setProperty("role", "muted")
        rec_note.setWordWrap(True)
        self.recommended_table = self._make_table(include_tier=False)
        self.recommended_table.setObjectName("startup_env_recommended_table")
        rec_lay.addWidget(rec_note)
        rec_lay.addWidget(self.recommended_table, 1)
        self.tabs.addTab(rec_page, "Recommended Engines & Validation")

        # Tab 2: Optional Extras
        opt_page = QWidget(self.tabs)
        opt_lay = QVBoxLayout(opt_page)
        opt_lay.setContentsMargins(8, 8, 8, 8)
        opt_lay.setSpacing(6)
        opt_note = QLabel(
            "Optional plugins with built-in fallbacks or specialized workflows (ProLIF fingerprinting, ML ADMET-AI, Java-based P2Rank, external PyMOL).",
            opt_page,
        )
        opt_note.setProperty("role", "muted")
        opt_note.setWordWrap(True)
        self.optional_table = self._make_table(include_tier=False)
        self.optional_table.setObjectName("startup_env_optional_table")
        opt_lay.addWidget(opt_note)
        opt_lay.addWidget(self.optional_table, 1)
        self.tabs.addTab(opt_page, "Optional Extras")

        # Tab 3: All Tools
        all_page = QWidget(self.tabs)
        all_lay = QVBoxLayout(all_page)
        all_lay.setContentsMargins(8, 8, 8, 8)
        all_lay.setSpacing(6)
        filter_row = QHBoxLayout()
        self.search_edit = QLineEdit(all_page)
        self.search_edit.setObjectName("startup_env_search")
        self.search_edit.setPlaceholderText("Filter all tools by name, tier, or purpose…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_all_filter)
        filter_row.addWidget(self.search_edit)
        self.all_table = self._make_table(include_tier=True)
        self.all_table.setObjectName("startup_env_all_table")
        all_lay.addLayout(filter_row)
        all_lay.addWidget(self.all_table, 1)
        self.tabs.addTab(all_page, "All Tools")

        root.addWidget(self.tabs, 1)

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

    def _make_table(self, *, include_tier: bool) -> QTableWidget:
        cols = ["Tier", "Component", "Purpose", "Status", "Action"] if include_tier else ["Component", "Purpose", "Status", "Action"]
        tbl = QTableWidget(0, len(cols), self)
        tbl.setHorizontalHeaderLabels(cols)
        install_adaptive_table_columns(tbl, padding=14)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(32)
        return tbl

    def _fill_table(self, tbl: QTableWidget, items: list[dict[str, Any]], *, include_tier: bool) -> None:
        p = get_palette(self._theme)
        for r in range(tbl.rowCount()):
            act_col = 4 if include_tier else 3
            w = tbl.cellWidget(r, act_col)
            if w is not None:
                tbl.removeCellWidget(r, act_col)
                w.hide()
                w.setParent(None)
                w.deleteLater()
        tbl.setRowCount(len(items))
        col_off = 1 if include_tier else 0
        for r_idx, info in enumerate(items):
            if include_tier:
                tier_it = QTableWidgetItem(str(info["tier"]))
                tier_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                tier_col = p["danger"] if info["tier"] == "Core Required" else (p["primary"] if info["tier"] == "Recommended" else p["muted"])
                tier_it.setForeground(QColor(tier_col))
                tbl.setItem(r_idx, 0, tier_it)
            name_it = QTableWidgetItem(str(info["name"]))
            role_it = QTableWidgetItem(str(info["role"]))
            stat_it = QTableWidgetItem("Ready" if info["installed"] else "Missing")
            stat_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            miss_col = p["danger"] if info["tier"] == "Core Required" else p["warning"]
            stat_it.setForeground(QColor(p["success"] if info["installed"] else miss_col))
            stat_it.setToolTip(str(info["detail"]))
            tbl.setItem(r_idx, col_off, name_it)
            tbl.setItem(r_idx, col_off + 1, role_it)
            tbl.setItem(r_idx, col_off + 2, stat_it)

            act_col = col_off + 3
            if info["installed"]:
                done_lbl = QLabel("Installed", tbl)
                done_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                done_lbl.setProperty("role", "muted")
                tbl.setCellWidget(r_idx, act_col, done_lbl)
            elif info["installable"] and self._on_install is not None:
                btn = QPushButton("Install…", tbl)
                btn.setObjectName(f"startup_env_install_{info['key']}")
                btn.setProperty("header_btn", "bordered")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c=False, k=str(info["key"]): self._handle_install(k))
                tbl.setCellWidget(r_idx, act_col, btn)
            else:
                na_lbl = QLabel("Manual", tbl)
                na_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                na_lbl.setProperty("role", "muted")
                tbl.setCellWidget(r_idx, act_col, na_lbl)
        fit_adaptive_table_columns(tbl, padding=14)

    def _apply_all_filter(self) -> None:
        needle = self.search_edit.text().strip().lower()
        for r in range(self.all_table.rowCount()):
            parts = [it.text() for c in (0, 1, 2, 3) if (it := self.all_table.item(r, c)) is not None]
            self.all_table.setRowHidden(r, bool(needle and needle not in " ".join(parts).lower()))

    def refresh(self) -> dict[str, list[dict[str, Any]]]:
        data = inspect_startup_components(self._config, self._tools)
        req, rec, opt, all_items = data["required"], data["recommended"], data["optional"], data["all"]
        self._fill_table(self.required_table, req, include_tier=False)
        self._fill_table(self.recommended_table, rec, include_tier=False)
        self._fill_table(self.optional_table, opt, include_tier=False)
        self._fill_table(self.all_table, all_items, include_tier=True)

        req_ok = sum(1 for item in req if item["installed"])
        rec_ok = sum(1 for item in rec if item["installed"])
        opt_ok = sum(1 for item in opt if item["installed"])
        all_ok = req_ok + rec_ok + opt_ok
        req_miss = len(req) - req_ok
        rec_miss = len(rec) - rec_ok

        self.tabs.setTabText(0, f"Core Required ({req_ok}/{len(req)})")
        self.tabs.setTabText(1, f"Recommended Engines & Validation ({rec_ok}/{len(rec)})")
        self.tabs.setTabText(2, f"Optional Extras ({opt_ok}/{len(opt)})")
        self.tabs.setTabText(3, f"All Tools ({all_ok}/{len(all_items)})")

        self.req_pill.setText(f"Core: {req_ok}/{len(req)}")
        self.req_pill.setProperty("pill", "ok" if req_miss == 0 else "warn")
        self.rec_pill.setText(f"Rec: {rec_ok}/{len(rec)}")
        self.rec_pill.setProperty("pill", "ok" if rec_miss == 0 else "info")
        self.opt_pill.setText(f"Opt: {opt_ok}/{len(opt)}")
        self.opt_pill.setProperty("pill", "info" if opt_ok else "neutral")

        if req_miss == 0 and rec_miss == 0:
            self.summary_pill.setText(f"Ready ({all_ok}/{len(all_items)})")
            self.summary_pill.setProperty("pill", "ok")
        elif req_miss == 0:
            self.summary_pill.setText(f"Core Ready · {rec_miss} Rec Missing")
            self.summary_pill.setProperty("pill", "info")
        else:
            self.summary_pill.setText(f"{req_miss} Core Missing ({req_ok}/{len(req)})")
            self.summary_pill.setProperty("pill", "warn")

        for pill in (self.summary_pill, self.req_pill, self.rec_pill, self.opt_pill):
            repolish(pill)

        if not self._initial_tab_selected:
            self._initial_tab_selected = True
            self.tabs.setCurrentIndex(0 if req_miss > 0 else (1 if rec_miss > 0 else 3))

        self.show_again_cb.setChecked(req_miss > 0)
        self._apply_all_filter()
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
