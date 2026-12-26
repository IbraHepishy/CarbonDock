"""Basic (Autopilot) 3-screen guided workflow sharing MainWindow's core engine and ResultsTab."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.pdb_fetch import extract_pdb_hetnam
from carbondock.chemistry.structure import HetResidueInfo, StructureInfo
from carbondock.core.autopilot import (
    AUTOPILOT_PRESETS,
    AutopilotPlan,
    evaluate_autopilot_plan,
    format_autopilot_summary,
    is_preset_unlocked,
)
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import Project
from carbondock.core.paths import ToolRegistry
from carbondock.gui.icons import svg_icon
from carbondock.gui.theme import get_palette, normalize_theme, repolish


_RUN_STAGES: tuple[str, ...] = (
    "1. Prepare Receptor & Ligands",
    "2. Resolve Binding Pocket (Co-Crystal / Auto-Pocket)",
    "3. Docking & 5-Layer Pose Audit",
    "4. Interactions & 6-Dim Evidence Profile",
)


class BasicAutopilotWidget(QWidget):
    """3-screen bench-chemist interface: Setup & Preset -> Live Run -> Results & Toggleable 3D."""

    receptor_file_selected = Signal(str)
    receptor_fetch_requested = Signal(str)
    cocrystal_changed = Signal(str)
    add_cocrystal_requested = Signal(str)
    redock_ref_toggled = Signal(bool)
    ligand_files_selected = Signal(list)  # list[str]
    smiles_import_requested = Signal(str)
    ligands_cleared = Signal()
    preset_changed = Signal(str)
    run_autopilot_requested = Signal(str)  # preset_id
    cancel_requested = Signal()
    switch_to_advanced_requested = Signal()

    def __init__(
        self,
        config: CarbonDockConfig,
        tools: ToolRegistry | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("basic_autopilot")
        self._config = config
        self._tools = tools
        self._project: Project | None = None
        self._theme = normalize_theme(config.ui.theme)
        self._selected_preset = "balanced"
        self._cocrystal_names: dict[str, str] = {}
        self._het_ligands: list[HetResidueInfo] = []
        self._cached_target_key: tuple[str, tuple[str, ...]] | None = None
        self._cached_chains: list[str] = []
        self._cached_het_ligands: list[HetResidueInfo] = []
        self._last_plan: AutopilotPlan | None = None
        self._running = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top 3-screen step navigation bar
        self.nav_bar = QFrame(self)
        self.nav_bar.setObjectName("basic_nav_bar")
        self.nav_bar.setFixedHeight(46)
        nav_lay = QHBoxLayout(self.nav_bar)
        nav_lay.setContentsMargins(16, 6, 16, 6)
        nav_lay.setSpacing(8)

        self.nav_btns: list[QPushButton] = []
        for idx, (label, obj_name) in enumerate(
            (
                ("1. Setup && Preset", "basic_nav_step1"),
                ("2. Run Autopilot", "basic_nav_step2"),
                ("3. Results && Evidence", "basic_nav_step3"),
            )
        ):
            btn = QPushButton(label, self.nav_bar)
            btn.setObjectName(obj_name)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, i=idx: self.go_to_screen(i))
            self.nav_btns.append(btn)
            nav_lay.addWidget(btn)

        nav_lay.addStretch(1)
        self.switch_adv_btn = QPushButton("Customize in Advanced →", self.nav_bar)
        self.switch_adv_btn.setObjectName("basic_btn_switch_advanced")
        self.switch_adv_btn.setProperty("variant", "ghost")
        self.switch_adv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch_adv_btn.clicked.connect(self.switch_to_advanced_requested.emit)
        nav_lay.addWidget(self.switch_adv_btn)
        root.addWidget(self.nav_bar)

        # Inner 3-screen stack
        self.screen_stack = QStackedWidget(self)
        self.screen_stack.setObjectName("basic_screen_stack")

        self.screen_setup = self._build_setup_screen()
        self.screen_run = self._build_run_screen()
        self.screen_results = QWidget(self.screen_stack)
        self.screen_results.setObjectName("basic_screen_results")
        self.results_host_layout = QVBoxLayout(self.screen_results)
        self.results_host_layout.setContentsMargins(0, 0, 0, 0)
        self.results_host_layout.setSpacing(0)

        self.screen_stack.addWidget(self.screen_setup)
        self.screen_stack.addWidget(self.screen_run)
        self.screen_stack.addWidget(self.screen_results)
        root.addWidget(self.screen_stack, 1)

        self.go_to_screen(0)
        self.apply_theme(self._theme)

    # ------------------------------------------------------------------
    # Screen builders
    # ------------------------------------------------------------------

    def _build_setup_screen(self) -> QWidget:
        scroll = QScrollArea(self.screen_stack)
        scroll.setObjectName("basic_screen_setup")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        body = QWidget(scroll)
        body.setObjectName("scroll_body")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(12)

        title = QLabel("Autopilot Setup", body)
        title.setProperty("role", "page_title")
        subtitle = QLabel(
            "Load a receptor and ligands, pick a validated preset, and review the transparent Autopilot plan before running.",
            body,
        )
        subtitle.setProperty("role", "muted")
        subtitle.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(subtitle)

        # Row 1: Receptor + Ligands side by side
        io_row = QHBoxLayout()
        io_row.setSpacing(12)

        # Card 1: Receptor
        rec_box = QGroupBox("Receptor Structure", body)
        rec_box.setObjectName("basic_receptor_group")
        rl = QVBoxLayout(rec_box)
        rl.setSpacing(8)

        rec_act = QHBoxLayout()
        self.browse_rec_btn = QPushButton("Browse PDB / mmCIF…", rec_box)
        self.browse_rec_btn.setObjectName("basic_btn_browse_receptor")
        self.pdb_fetch_edit = QLineEdit(rec_box)
        self.pdb_fetch_edit.setObjectName("basic_pdb_fetch_edit")
        self.pdb_fetch_edit.setPlaceholderText("PDB ID (e.g. 4UWH) or UniProt")
        self.fetch_rec_btn = QPushButton("Fetch", rec_box)
        self.fetch_rec_btn.setObjectName("basic_btn_fetch_receptor")
        rec_act.addWidget(self.browse_rec_btn)
        rec_act.addWidget(self.pdb_fetch_edit, 1)
        rec_act.addWidget(self.fetch_rec_btn)
        rl.addLayout(rec_act)

        self.receptor_status_lbl = QLabel("No receptor loaded yet.", rec_box)
        self.receptor_status_lbl.setObjectName("basic_receptor_status")
        self.receptor_status_lbl.setWordWrap(True)
        rl.addWidget(self.receptor_status_lbl)

        self.pocket_summary_lbl = QLabel("", rec_box)
        self.pocket_summary_lbl.setObjectName("basic_pocket_summary")
        self.pocket_summary_lbl.setWordWrap(True)
        self.pocket_summary_lbl.setProperty("role", "muted")
        rl.addWidget(self.pocket_summary_lbl)

        self.ccd_status_lbl = QLabel("", rec_box)
        self.ccd_status_lbl.setObjectName("basic_ccd_status_lbl")
        self.ccd_status_lbl.setProperty("pill", "info")
        self.ccd_status_lbl.setWordWrap(True)
        self.ccd_status_lbl.hide()
        rl.addWidget(self.ccd_status_lbl)

        cc_row = QHBoxLayout()
        self.cocrystal_lbl = QLabel("Co-Crystal Site:", rec_box)
        self.cocrystal_combo = QComboBox(rec_box)
        self.cocrystal_combo.setObjectName("basic_cocrystal_combo")
        self.add_cocrystal_btn = QPushButton("Add Co-Crystal to Ligands", rec_box)
        self.add_cocrystal_btn.setObjectName("basic_btn_add_cocrystal")
        self.add_cocrystal_btn.setToolTip("Extract the selected co-crystal ligand and add it to your ligand list for Redock Gate validation")
        cc_row.addWidget(self.cocrystal_lbl)
        cc_row.addWidget(self.cocrystal_combo, 1)
        cc_row.addWidget(self.add_cocrystal_btn)
        rl.addLayout(cc_row)
        self.cocrystal_lbl.hide()
        self.cocrystal_combo.hide()
        self.add_cocrystal_btn.hide()

        self.redock_ref_cb = QCheckBox("Add selected co-crystal to ligands for Redock Gate", rec_box)
        self.redock_ref_cb.setObjectName("basic_chk_redock_ref")
        self.redock_ref_cb.setChecked(False)
        self.redock_ref_cb.hide()
        rl.addWidget(self.redock_ref_cb)
        rl.addStretch(1)

        # Card 2: Ligands
        lig_box = QGroupBox("Ligands", body)
        lig_box.setObjectName("basic_ligands_group")
        ll = QVBoxLayout(lig_box)
        ll.setSpacing(8)

        lig_act = QHBoxLayout()
        self.add_lig_btn = QPushButton("Add Ligand Files…", lig_box)
        self.add_lig_btn.setObjectName("basic_btn_add_ligands")
        self.paste_smiles_btn = QPushButton("Paste SMILES", lig_box)
        self.paste_smiles_btn.setObjectName("basic_btn_paste_smiles")
        self.paste_smiles_btn.setCheckable(True)
        self.clear_lig_btn = QPushButton("Clear", lig_box)
        self.clear_lig_btn.setObjectName("basic_btn_clear_ligands")
        self.clear_lig_btn.setProperty("variant", "ghost")
        lig_act.addWidget(self.add_lig_btn)
        lig_act.addWidget(self.paste_smiles_btn)
        lig_act.addStretch(1)
        lig_act.addWidget(self.clear_lig_btn)
        ll.addLayout(lig_act)

        self.smiles_drawer = QWidget(lig_box)
        sd_lay = QVBoxLayout(self.smiles_drawer)
        sd_lay.setContentsMargins(0, 0, 0, 0)
        sd_lay.setSpacing(4)
        self.smiles_text = QTextEdit(self.smiles_drawer)
        self.smiles_text.setObjectName("basic_smiles_text")
        self.smiles_text.setPlaceholderText("One per line: SMILES [Name]\nExample: CCO ethanol")
        self.smiles_text.setMaximumHeight(82)
        self.import_smiles_btn = QPushButton("Add Pasted SMILES", self.smiles_drawer)
        self.import_smiles_btn.setObjectName("basic_btn_import_smiles")
        self.import_smiles_btn.setProperty("variant", "primary")
        sd_lay.addWidget(self.smiles_text)
        sd_lay.addWidget(self.import_smiles_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.smiles_drawer.hide()
        ll.addWidget(self.smiles_drawer)

        self.ligand_summary_lbl = QLabel("0 ligand(s) loaded.", lig_box)
        self.ligand_summary_lbl.setObjectName("basic_ligand_summary_lbl")
        ll.addWidget(self.ligand_summary_lbl)

        self.ligand_list = QListWidget(lig_box)
        self.ligand_list.setObjectName("basic_ligand_list")
        self.ligand_list.setMaximumHeight(92)
        ll.addWidget(self.ligand_list)

        io_row.addWidget(rec_box, 1)
        io_row.addWidget(lig_box, 1)
        lay.addLayout(io_row)

        # Card 3: 3 Preset Cards
        preset_box = QGroupBox("Autopilot Preset", body)
        preset_box.setObjectName("basic_preset_group")
        p_lay = QHBoxLayout(preset_box)
        p_lay.setSpacing(10)

        self.preset_btns: dict[str, QPushButton] = {}
        self.preset_title_lbls: dict[str, QLabel] = {}
        self.preset_desc_lbls: dict[str, QLabel] = {}
        self.preset_badge_lbls: dict[str, QLabel] = {}
        for pid in ("quick_screen", "balanced", "protocol_validated"):
            meta = AUTOPILOT_PRESETS[pid]
            btn = QPushButton(preset_box)
            btn.setObjectName(f"basic_preset_{pid}")
            btn.setCheckable(True)
            btn.setMinimumHeight(96)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            bl = QVBoxLayout(btn)
            bl.setContentsMargins(12, 10, 12, 10)
            bl.setSpacing(3)
            hdr_r = QHBoxLayout()
            t_lbl = QLabel(meta["title"], btn)
            t_lbl.setStyleSheet("font-size: 10.5pt; font-weight: 700; background: transparent;")
            badge = QLabel("", btn)
            badge.setProperty("pill", "neutral")
            hdr_r.addWidget(t_lbl)
            hdr_r.addStretch(1)
            hdr_r.addWidget(badge)
            d_lbl = QLabel(meta["subtitle"], btn)
            d_lbl.setWordWrap(True)
            d_lbl.setStyleSheet("font-size: 8.8pt; background: transparent;")
            bl.addLayout(hdr_r)
            bl.addWidget(d_lbl)
            bl.addStretch(1)
            btn.clicked.connect(lambda _c=False, k=pid: self._select_preset(k))
            self.preset_btns[pid] = btn
            self.preset_title_lbls[pid] = t_lbl
            self.preset_desc_lbls[pid] = d_lbl
            self.preset_badge_lbls[pid] = badge
            p_lay.addWidget(btn, 1)
        lay.addWidget(preset_box)

        # Card 4: Auditable Autopilot Plan
        plan_box = QGroupBox("What CarbonDock Will Do Automatically", body)
        plan_box.setObjectName("basic_plan_group")
        pl = QVBoxLayout(plan_box)
        self.plan_preview = QTextEdit(plan_box)
        self.plan_preview.setObjectName("basic_plan_preview")
        self.plan_preview.setReadOnly(True)
        self.plan_preview.setMinimumHeight(115)
        self.plan_preview.setMaximumHeight(165)
        pl.addWidget(self.plan_preview)
        lay.addWidget(plan_box)

        # CTA row
        cta_row = QHBoxLayout()
        cta_row.addStretch(1)
        self.go_run_btn = QPushButton("Run Autopilot →", body)
        self.go_run_btn.setObjectName("basic_btn_go_run")
        self.go_run_btn.setProperty("variant", "primary")
        self.go_run_btn.setMinimumHeight(40)
        self.go_run_btn.setMinimumWidth(190)
        self.go_run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cta_row.addWidget(self.go_run_btn)
        lay.addLayout(cta_row)
        lay.addStretch(1)

        # Wire setup signals
        self.browse_rec_btn.clicked.connect(self._browse_receptor)
        self.fetch_rec_btn.clicked.connect(self._emit_fetch_receptor)
        self.pdb_fetch_edit.returnPressed.connect(self._emit_fetch_receptor)
        self.cocrystal_combo.currentIndexChanged.connect(self._on_cocrystal_combo_changed)
        self.add_cocrystal_btn.clicked.connect(self._emit_add_cocrystal)
        self.redock_ref_cb.toggled.connect(self.redock_ref_toggled.emit)
        self.add_lig_btn.clicked.connect(self._browse_ligands)
        self.paste_smiles_btn.toggled.connect(self.smiles_drawer.setVisible)
        self.import_smiles_btn.clicked.connect(self._emit_smiles_import)
        self.clear_lig_btn.clicked.connect(self.ligands_cleared.emit)
        self.go_run_btn.clicked.connect(self._start_run_from_setup)

        scroll.setWidget(body)
        return scroll

    def _build_run_screen(self) -> QWidget:
        page = QWidget(self.screen_stack)
        page.setObjectName("basic_screen_run")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 22, 28, 20)
        lay.setSpacing(14)

        title = QLabel("Running Autopilot Pipeline", page)
        title.setProperty("role", "page_title")
        self.run_subtitle_lbl = QLabel(
            "CarbonDock executes preparation, pocket resolution, docking, Pose Audit, and interaction profiling in one tracked run.",
            page,
        )
        self.run_subtitle_lbl.setProperty("role", "muted")
        self.run_subtitle_lbl.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(self.run_subtitle_lbl)

        stage_box = QGroupBox("Pipeline Progress", page)
        sb_lay = QVBoxLayout(stage_box)
        sb_lay.setSpacing(10)

        self.stage_labels: list[QLabel] = []
        self.stage_badges: list[QLabel] = []
        for idx, text in enumerate(_RUN_STAGES):
            row = QHBoxLayout()
            lbl = QLabel(text, stage_box)
            lbl.setStyleSheet("font-size: 10pt; font-weight: 600;")
            badge = QLabel("Pending", stage_box)
            badge.setObjectName(f"basic_stage_badge_{idx}")
            badge.setProperty("pill", "neutral")
            badge.setMinimumWidth(92)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(lbl, 1)
            row.addWidget(badge)
            sb_lay.addLayout(row)
            self.stage_labels.append(lbl)
            self.stage_badges.append(badge)

        self.run_progress = QProgressBar(stage_box)
        self.run_progress.setObjectName("basic_run_progress")
        self.run_progress.setRange(0, 100)
        self.run_progress.setValue(0)
        sb_lay.addWidget(self.run_progress)

        self.run_status_lbl = QLabel("Ready to run.", stage_box)
        self.run_status_lbl.setObjectName("basic_run_status_lbl")
        self.run_status_lbl.setWordWrap(True)
        sb_lay.addWidget(self.run_status_lbl)
        lay.addWidget(stage_box)

        btn_row = QHBoxLayout()
        self.run_autopilot_btn = QPushButton("Run Autopilot", page)
        self.run_autopilot_btn.setObjectName("basic_btn_run_autopilot")
        self.run_autopilot_btn.setProperty("variant", "primary")
        self.run_autopilot_btn.setMinimumHeight(38)
        self.cancel_btn = QPushButton("Cancel", page)
        self.cancel_btn.setObjectName("basic_btn_cancel")
        self.cancel_btn.setProperty("variant", "danger")
        self.cancel_btn.setEnabled(False)
        self.view_results_btn = QPushButton("View Results && Evidence →", page)
        self.view_results_btn.setObjectName("basic_btn_view_results")
        self.view_results_btn.setEnabled(False)
        btn_row.addWidget(self.run_autopilot_btn)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.view_results_btn)
        lay.addLayout(btn_row)
        lay.addStretch(1)

        self.run_autopilot_btn.clicked.connect(lambda: self.run_autopilot_requested.emit(self._selected_preset))
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.view_results_btn.clicked.connect(lambda: self.go_to_screen(2))
        return page

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def selected_preset(self) -> str:
        return self._selected_preset

    def go_to_screen(self, idx: int) -> None:
        clamped = max(0, min(2, int(idx)))
        self.screen_stack.setCurrentIndex(clamped)
        for i, btn in enumerate(self.nav_btns):
            btn.blockSignals(True)
            btn.setChecked(i == clamped)
            btn.setProperty("variant", "primary" if i == clamped else "ghost")
            repolish(btn)
            btn.blockSignals(False)

    def mount_results_widget(self, widget: QWidget) -> None:
        if widget.parent() is not self.screen_results:
            widget.setParent(self.screen_results)
        if self.results_host_layout.indexOf(widget) < 0:
            self.results_host_layout.addWidget(widget, 1)
        widget.show()

    def set_project(self, project: Project | None) -> None:
        self._project = project
        self._cocrystal_names = {}
        self._cached_target_key = None
        self._cached_chains = []
        self._cached_het_ligands = []
        self.ccd_status_lbl.hide()
        self.refresh_from_project(project)

    def set_ccd_lookup_status(self, fetching: bool, message: str = "") -> None:
        """Show/hide non-blocking indicator while co-crystal ligand names are being fetched."""
        if fetching:
            self.ccd_status_lbl.setText(message or "Fetching co-crystal ligand name(s)...")
            self.ccd_status_lbl.show()
        else:
            self.ccd_status_lbl.hide()
            self.ccd_status_lbl.setText("")

    def set_cocrystal_names(self, names: dict[str, str]) -> None:
        if not names:
            return
        for k, v in names.items():
            if k and v:
                self._cocrystal_names[str(k).strip().upper()] = str(v).strip()
        self.refresh_from_project(self._project)

    def refresh_from_project(self, project: Project | None) -> None:
        self._project = project
        self._het_ligands = []

        if project is None or project.target is None or not Path(project.target.source_path).is_file():
            self.receptor_status_lbl.setText("No receptor loaded yet.")
            self.pocket_summary_lbl.setText("")
            self.cocrystal_lbl.hide()
            self.cocrystal_combo.hide()
            self.add_cocrystal_btn.hide()
            self.redock_ref_cb.hide()
            self._cached_target_key = None
            self._cached_chains = []
            self._cached_het_ligands = []
        else:
            src_path = Path(project.target.source_path)
            tkey = (str(src_path), tuple(project.target.selected_chains or ()))
            if tkey != self._cached_target_key:
                local_names = extract_pdb_hetnam(src_path)
                for k, v in local_names.items():
                    self._cocrystal_names.setdefault(k, v)
                try:
                    info = StructureInfo.from_cache(src_path)
                    self._cached_chains = sorted(info.chains)
                    classified = info.classify_hetatms(project.target.selected_chains or None)
                    self._cached_het_ligands = list(classified["ligands"])
                    self._cached_target_key = tkey
                except Exception as exc:  # noqa: BLE001
                    self._cached_chains = []
                    self._cached_het_ligands = []
                    self.receptor_status_lbl.setText(f"Loaded: {src_path.name} (warning: {exc})")
            self._het_ligands = list(self._cached_het_ligands)
            if self._cached_target_key == tkey:
                self.receptor_status_lbl.setText(
                    f"Loaded: {src_path.name}  ({len(self._cached_chains)} chain(s): {', '.join(self._cached_chains[:6]) or '—'})"
                )

            prev_sel = str(self.cocrystal_combo.currentData() or "").strip()
            self.cocrystal_combo.blockSignals(True)
            self.cocrystal_combo.clear()
            for h in self._het_ligands:
                cname = self._cocrystal_names.get(h.res_name.strip().upper(), "")
                lbl = f"{h.selection} — {cname} ({h.atom_count} HA)" if cname else f"{h.selection} ({h.atom_count} HA)"
                self.cocrystal_combo.addItem(lbl, h.selection)
            target_sel = (
                project.reference_ligand_selection
                or (project.target_box.selection if project.target_box.selection else "")
                or prev_sel
            )
            if target_sel:
                idx = self.cocrystal_combo.findData(target_sel)
                if idx >= 0:
                    self.cocrystal_combo.setCurrentIndex(idx)
            self.cocrystal_combo.blockSignals(False)

            if self._het_ligands:
                chosen_sel = str(self.cocrystal_combo.currentData() or self._het_ligands[0].selection)
                chosen_h = next((h for h in self._het_ligands if h.selection == chosen_sel), self._het_ligands[0])
                cname = self._cocrystal_names.get(chosen_h.res_name.strip().upper(), "")
                disp = f"{chosen_h.selection} — {cname}" if cname else chosen_h.selection
                self.pocket_summary_lbl.setText(f"Default Pocket: Centered on co-crystal ligand ({disp})")
                self.cocrystal_lbl.show()
                self.cocrystal_combo.show()
                self.add_cocrystal_btn.show()
                self.redock_ref_cb.show()
            else:
                self.pocket_summary_lbl.setText(
                    "Default Pocket: No co-crystal ligand found — falling back to Auto-Pocket detection."
                )
                self.cocrystal_lbl.hide()
                self.cocrystal_combo.hide()
                self.add_cocrystal_btn.hide()
                self.redock_ref_cb.hide()

        # Ligands summary
        self.ligand_list.clear()
        if project is None or not project.ligands:
            self.ligand_summary_lbl.setText("0 ligand(s) loaded.")
        else:
            self.ligand_summary_lbl.setText(f"{len(project.ligands)} ligand(s) ready in project.")
            for lig in project.ligands[:50]:
                self.ligand_list.addItem(f"{lig.name}  ({lig.format.upper()})")
            if len(project.ligands) > 50:
                self.ligand_list.addItem(f"... and {len(project.ligands) - 50} more")

        # Results button enabled if any poses exist
        has_poses = bool(project and any(l.target_poses or l.engine_poses for l in project.ligands))
        self.view_results_btn.setEnabled(has_poses)

        # Preset lock states & plan preview
        cutoff = float(self._config.consensus.pose_rmsd_cutoff)
        for pid, badge in self.preset_badge_lbls.items():
            unlocked, reason = is_preset_unlocked(pid, project, rmsd_cutoff=cutoff)
            btn = self.preset_btns[pid]
            if not unlocked:
                badge.setText("Locked")
                badge.setProperty("pill", "warn")
                btn.setToolTip(reason)
            elif pid == "protocol_validated":
                badge.setText("Unlocked")
                badge.setProperty("pill", "ok")
                btn.setToolTip(reason)
            elif pid == "balanced":
                badge.setText("Default")
                badge.setProperty("pill", "info")
                btn.setToolTip("Recommended balanced protocol.")
            else:
                badge.setText("Fast")
                badge.setProperty("pill", "neutral")
                btn.setToolTip("Fast single-engine triage.")
            repolish(badge)

        if project is not None:
            plan = evaluate_autopilot_plan(
                project,
                self._tools,
                preset=self._selected_preset,
                config=self._config,
                cocrystal_names=self._cocrystal_names,
                allow_online_lookup=False,
            )
            self._last_plan = plan
            self.plan_preview.setPlainText("\n".join(format_autopilot_summary(plan)))
        else:
            self._last_plan = None
            self.plan_preview.setPlainText("Create or open a project to inspect the Autopilot execution plan.")

        self._style_preset_cards()

    def set_run_stage(self, stage_idx: int, state: str, detail: str = "") -> None:
        if 0 <= stage_idx < len(self.stage_badges):
            badge = self.stage_badges[stage_idx]
            pill_map = {
                "pending": ("Pending", "neutral"),
                "running": ("Running…", "info"),
                "done": ("Done", "ok"),
                "failed": ("Failed", "err"),
                "skipped": ("Skipped", "neutral"),
            }
            txt, pill = pill_map.get(state, (state.title(), "neutral"))
            badge.setText(txt)
            badge.setProperty("pill", pill)
            repolish(badge)
        if detail:
            self.run_status_lbl.setText(detail)

    def reset_run_stages(self) -> None:
        for i in range(len(self.stage_badges)):
            self.set_run_stage(i, "pending")
        self.run_progress.setValue(0)

    def set_running(self, running: bool, status_text: str = "") -> None:
        self._running = running
        self.run_autopilot_btn.setEnabled(not running)
        self.go_run_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if status_text:
            self.run_status_lbl.setText(status_text)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.nav_bar.setStyleSheet(
            f"QFrame#basic_nav_bar {{ background: {p['surface_bg']}; border-bottom: 1px solid {p['border']}; }}"
        )
        self.browse_rec_btn.setIcon(svg_icon("folder", color=p["muted"], size=14, theme=self._theme))
        self.fetch_rec_btn.setIcon(svg_icon("download", color=p["primary"], size=14, theme=self._theme))
        self.add_lig_btn.setIcon(svg_icon("layers", color=p["primary"], size=14, theme=self._theme))
        self.switch_adv_btn.setIcon(svg_icon("settings", color=p["muted"], size=14, theme=self._theme))
        self._style_preset_cards()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _style_preset_cards(self) -> None:
        p = get_palette(self._theme)
        for pid, btn in self.preset_btns.items():
            active = pid == self._selected_preset
            border_c = p["primary"] if active else p["border"]
            bg_c = p["selection_bg"] if active else p["surface_bg"]
            bw = "2px" if active else "1px"
            btn.setStyleSheet(
                f"QPushButton#basic_preset_{pid} {{ background: {bg_c}; border: {bw} solid {border_c}; "
                f"border-radius: 8px; text-align: left; }}"
                f"QPushButton#basic_preset_{pid}:hover {{ border: 2px solid {p['primary_hover']}; }}"
            )
            self.preset_title_lbls[pid].setStyleSheet(
                f"font-size: 10.5pt; font-weight: 700; color: {p['text']}; background: transparent;"
            )
            self.preset_desc_lbls[pid].setStyleSheet(
                f"font-size: 8.8pt; color: {p['muted']}; background: transparent;"
            )

    def _select_preset(self, preset_id: str) -> None:
        if preset_id not in AUTOPILOT_PRESETS:
            return
        self._selected_preset = preset_id
        for pid, btn in self.preset_btns.items():
            btn.blockSignals(True)
            btn.setChecked(pid == preset_id)
            btn.blockSignals(False)
        self.preset_changed.emit(preset_id)
        self.refresh_from_project(self._project)

    def _browse_receptor(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Receptor Structure",
            "",
            "Structures (*.pdb *.cif *.mmcif *.ent *.pdbqt);;All Files (*)",
        )
        if chosen:
            self.receptor_file_selected.emit(chosen)

    def _emit_fetch_receptor(self) -> None:
        code = self.pdb_fetch_edit.text().strip()
        if code:
            self.receptor_fetch_requested.emit(code)

    def _on_cocrystal_combo_changed(self) -> None:
        sel = str(self.cocrystal_combo.currentData() or "").strip()
        if sel:
            self.cocrystal_changed.emit(sel)
            self.refresh_from_project(self._project)

    def _emit_add_cocrystal(self) -> None:
        sel = str(self.cocrystal_combo.currentData() or "").strip()
        if sel:
            self.add_cocrystal_requested.emit(sel)

    def _browse_ligands(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Ligand File(s)",
            "",
            "Ligands (*.sdf *.sd *.mol2 *.mol *.smi *.smiles *.csv *.tsv *.pdb *.pdbqt);;All Files (*)",
        )
        if paths:
            self.ligand_files_selected.emit(list(paths))

    def _emit_smiles_import(self) -> None:
        txt = self.smiles_text.toPlainText().strip()
        if txt:
            self.smiles_import_requested.emit(txt)
            self.smiles_text.clear()
            self.paste_smiles_btn.setChecked(False)

    def _start_run_from_setup(self) -> None:
        self.go_to_screen(1)
        self.run_autopilot_requested.emit(self._selected_preset)
