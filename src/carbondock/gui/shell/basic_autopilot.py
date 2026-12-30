"""Basic (Autopilot) 3-screen guided workflow sharing MainWindow's core engine and ResultsTab."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QStackedWidget,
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
from carbondock.core.models import BoxMode, DockingBox, Project
from carbondock.core.paths import ToolRegistry
from carbondock.gui.shell.basic_autopilot_screens import (
    _PRESET_CHIPS,
    _PRESET_ICONS,
    _RUN_STAGES,
    _PresetCardButton,
    _make_step_circle,
    _make_summary_row,
    build_run_screen,
    build_setup_screen,
)
from carbondock.gui.theme.icons import svg_icon, svg_pixmap
from carbondock.gui.viewers.molecule_2d_preview import (
    _ClickableImageLabel,
    _LigandImageDialog,
    _load_rdkit_mol,
    _render_mol_png,
)
from carbondock.gui.theme import get_palette, normalize_theme, repolish

if TYPE_CHECKING:
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QLabel,
        QLineEdit,
        QListWidget,
        QProgressBar,
        QSpinBox,
        QTextEdit,
    )
    from carbondock.gui.shell.busy_indicator import MolecularSpinnerWidget
    from carbondock.gui.theme.chemistry_backdrop import ChemistryBackdropWidget


class BasicAutopilotWidget(QWidget):
    """3-screen bench-chemist interface: Setup & Preset -> Live Run -> Results & Toggleable 3D."""

    receptor_file_selected = Signal(str)
    receptor_fetch_requested = Signal(str)
    cocrystal_changed = Signal(str)
    pocket_config_changed = Signal(object, str, int)  # (DockingBox | None, backend, rank)
    add_cocrystal_requested = Signal(str)
    redock_ref_toggled = Signal(bool)
    ligand_files_selected = Signal(list)  # list[str]
    smiles_import_requested = Signal(str)
    ligands_cleared = Signal()
    preset_changed = Signal(str)
    run_autopilot_requested = Signal(str)  # preset_id
    cancel_requested = Signal()
    switch_to_advanced_requested = Signal()

    if TYPE_CHECKING:
        _setup_body: QWidget
        setup_backdrop: ChemistryBackdropWidget
        pipeline_banner: QFrame
        _banner_badges: list[tuple[QFrame, QLabel, str]]
        _banner_sub_lbls: list[QLabel]
        receptor_state_pill: QLabel
        browse_rec_btn: QPushButton
        pdb_fetch_edit: QLineEdit
        fetch_rec_btn: QPushButton
        receptor_status_lbl: QLabel
        meta_chains_chip: QLabel
        meta_site_chip: QLabel
        meta_ph_chip: QLabel
        pocket_mode_pill: QLabel
        pocket_mode_combo: QComboBox
        pocket_hetero_panel: QFrame
        pocket_auto_panel: QFrame
        pocket_residue_panel: QFrame
        pocket_custom_panel: QFrame
        basic_pocket_backend_combo: QComboBox
        basic_pocket_rank_spin: QSpinBox
        basic_residue_edit: QLineEdit
        basic_res_size_spin: QDoubleSpinBox
        basic_cx_spin: QDoubleSpinBox
        basic_cy_spin: QDoubleSpinBox
        basic_cz_spin: QDoubleSpinBox
        basic_sx_spin: QDoubleSpinBox
        basic_sy_spin: QDoubleSpinBox
        basic_sz_spin: QDoubleSpinBox
        pocket_summary_lbl: QLabel
        ccd_status_lbl: QLabel
        cocrystal_lbl: QLabel
        cocrystal_combo: QComboBox
        add_cocrystal_btn: QPushButton
        redock_ref_cb: QCheckBox
        ligand_summary_lbl: QLabel
        clear_lig_btn: QPushButton
        add_lig_btn: QPushButton
        paste_smiles_btn: QPushButton
        smiles_drawer: QWidget
        smiles_text: QTextEdit
        import_smiles_btn: QPushButton
        ligand_list: QListWidget
        lig_preview_card: QFrame
        basic_mol_preview_lbl: _ClickableImageLabel
        basic_mol_props_lbl: QLabel
        preset_btns: dict[str, QPushButton]
        preset_title_lbls: dict[str, QLabel]
        preset_desc_lbls: dict[str, QLabel]
        preset_badge_lbls: dict[str, QLabel]
        _preset_icon_lbls: dict[str, QLabel]
        summary_preset_pill: QLabel
        ready_rec_pill: QLabel
        ready_poc_pill: QLabel
        ready_lig_pill: QLabel
        sum_receptor_lbl: QLabel
        sum_pocket_lbl: QLabel
        sum_ligands_lbl: QLabel
        sum_engines_lbl: QLabel
        sum_rule_lbl: QLabel
        plan_preview: QTextEdit
        go_run_btn: QPushButton
        _run_page: QWidget
        run_backdrop: ChemistryBackdropWidget
        run_spinner: MolecularSpinnerWidget
        elapsed_lbl: QLabel
        run_subtitle_lbl: QLabel
        stage_rows: list[QFrame]
        stage_icon_lbls: list[tuple[QLabel, str]]
        stage_labels: list[QLabel]
        stage_badges: list[QLabel]
        run_progress: QProgressBar
        run_status_lbl: QLabel
        run_autopilot_btn: QPushButton
        cancel_btn: QPushButton
        view_results_btn: QPushButton
        run_summary_card: QFrame
        run_summary_preset_pill: QLabel
        run_ready_rec_pill: QLabel
        run_ready_poc_pill: QLabel
        run_ready_lig_pill: QLabel
        run_sum_receptor_lbl: QLabel
        run_sum_pocket_lbl: QLabel
        run_sum_ligands_lbl: QLabel
        run_sum_engines_lbl: QLabel
        run_sum_rule_lbl: QLabel
        run_plan_preview: QTextEdit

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
        self._pocket_user_mode: str | None = None
        self._last_plan: AutopilotPlan | None = None
        self._preview_ligand = None
        self._preview_mol = None
        self._preview_meta = ""
        self._running = False
        self._elapsed_secs = 0
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Compact 40px 3-step bar matching Stitch Basic Autopilot chrome
        self.nav_bar = QFrame(self)
        self.nav_bar.setObjectName("basic_nav_bar")
        self.nav_bar.setProperty("basic_nav", True)
        self.nav_bar.setFixedHeight(40)
        nav_lay = QHBoxLayout(self.nav_bar)
        nav_lay.setContentsMargins(16, 4, 16, 4)
        nav_lay.setSpacing(6)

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
        self.switch_adv_btn = QPushButton("Switch to Advanced", self.nav_bar)
        self.switch_adv_btn.setObjectName("basic_btn_switch_advanced")
        self.switch_adv_btn.setProperty("header_btn", "ghost")
        self.switch_adv_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.switch_adv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch_adv_btn.clicked.connect(self.switch_to_advanced_requested.emit)
        nav_lay.addWidget(self.switch_adv_btn)
        root.addWidget(self.nav_bar)

        # Inner 3-screen stack
        self.screen_stack = QStackedWidget(self)
        self.screen_stack.setObjectName("basic_screen_stack")

        self.screen_setup = build_setup_screen(self)
        self.screen_run = build_run_screen(self)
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
        self._pocket_user_mode = None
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
            self.receptor_state_pill.setText("Empty")
            self.receptor_state_pill.setProperty("pill", "neutral")
            self.pocket_summary_lbl.setText("Default Pocket: Auto-Pocket fallback ready.")
            self.pocket_hetero_panel.hide()
            self.cocrystal_lbl.hide()
            self.cocrystal_combo.hide()
            self.add_cocrystal_btn.hide()
            self.redock_ref_cb.hide()
            self._cached_target_key = None
            self._cached_chains = []
            self._cached_het_ligands = []
            self.sum_receptor_lbl.setText("Not loaded")
            self.sum_pocket_lbl.setText("Auto-Pocket fallback")
            self._sync_pocket_mode_ui("auto", has_het=False)
        else:
            src_path = Path(project.target.source_path)
            tkey = (str(src_path), tuple(project.target.selected_chains or ()))
            if tkey != self._cached_target_key:
                self._pocket_user_mode = None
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
            chain_txt = ", ".join(self._cached_chains[:6]) or "—"
            if self._cached_target_key == tkey:
                self.receptor_status_lbl.setText(
                    f"Loaded: {src_path.name}  ({len(self._cached_chains)} chain(s): {chain_txt})"
                )
            self.receptor_state_pill.setText(f"Loaded · {len(self._cached_chains)} ch")
            self.receptor_state_pill.setProperty("pill", "ok")
            self.sum_receptor_lbl.setText(f"{src_path.stem} (Chain {chain_txt}, pH {project.ph:.1f})")

            prev_sel = str(self.cocrystal_combo.currentData() or "").strip()
            self.cocrystal_combo.blockSignals(True)
            self.cocrystal_combo.clear()
            for h in self._het_ligands:
                cname = self._cocrystal_names.get(h.res_name.strip().upper(), "")
                lbl = f"{h.selection} — {cname} ({h.atom_count} HA)" if cname else f"{h.selection} ({h.atom_count} HA)"
                self.cocrystal_combo.addItem(lbl, h.selection)
            target_sel = (
                project.reference_ligand_selection
                or (project.target_box.selection if (project.target_box.mode == BoxMode.HETERO and project.target_box.selection) else "")
                or prev_sel
            )
            if target_sel:
                idx = self.cocrystal_combo.findData(target_sel)
                if idx >= 0:
                    self.cocrystal_combo.setCurrentIndex(idx)
            self.cocrystal_combo.blockSignals(False)

            has_het = bool(self._het_ligands)
            if self._pocket_user_mode is not None:
                active_pmode = self._pocket_user_mode
            elif project.target_box.mode == BoxMode.CUSTOM and project.target_box.center is not None:
                active_pmode = "custom"
            elif project.target_box.mode == BoxMode.RESIDUES and project.target_box.selection:
                active_pmode = "residue"
            elif project.target_box.mode == BoxMode.AUTOMATIC and project.target_box.selection == "__auto__":
                active_pmode = "auto"
            else:
                active_pmode = "hetero" if has_het else "auto"

            self._sync_pocket_mode_ui(active_pmode, has_het=has_het)
            if active_pmode == "hetero" and has_het:
                chosen_sel = str(self.cocrystal_combo.currentData() or self._het_ligands[0].selection)
                chosen_h = next((h for h in self._het_ligands if h.selection == chosen_sel), self._het_ligands[0])
                cname = self._cocrystal_names.get(chosen_h.res_name.strip().upper(), "")
                disp = f"{chosen_h.selection} — {cname}" if cname else chosen_h.selection
                self.pocket_summary_lbl.setText(f"Pocket centered on co-crystal ligand: {disp}")
                self.sum_pocket_lbl.setText(f"{chosen_h.res_name} site ({disp})")
            elif active_pmode == "residue":
                res_txt = self.basic_residue_edit.text().strip() or project.target_box.selection or "Enter residues"
                sz = self.basic_res_size_spin.value()
                self.pocket_summary_lbl.setText(f"Pocket centered on residue(s): {res_txt} ({sz:.0f} Å cube)")
                self.sum_pocket_lbl.setText(f"Residues ({res_txt[:22]})")
            elif active_pmode == "custom":
                cx, cy, cz = self.basic_cx_spin.value(), self.basic_cy_spin.value(), self.basic_cz_spin.value()
                sx, sy, sz = self.basic_sx_spin.value(), self.basic_sy_spin.value(), self.basic_sz_spin.value()
                self.pocket_summary_lbl.setText(
                    f"Custom box at ({cx:.1f}, {cy:.1f}, {cz:.1f}), size ({sx:.0f}×{sy:.0f}×{sz:.0f} Å)"
                )
                self.sum_pocket_lbl.setText(f"Custom ({cx:.1f}, {cy:.1f}, {cz:.1f})")
            else:
                b_lbl = self.basic_pocket_backend_combo.currentText()
                rk = self.basic_pocket_rank_spin.value()
                prefix = "No co-crystal ligand detected — " if not has_het else ""
                self.pocket_summary_lbl.setText(f"{prefix}Auto-Pocket ({b_lbl}, Pocket #{rk}).")
                self.sum_pocket_lbl.setText(f"Auto-Pocket #{rk}")
        repolish(self.receptor_state_pill)

        # Sync metadata chips & readiness banner/checklist
        has_rec = bool(project and project.target and Path(project.target.source_path).is_file())
        has_ligs = bool(project and project.ligands)
        has_poses = bool(project and any(l.target_poses or l.engine_poses for l in project.ligands))
        if has_rec and project is not None:
            ch_txt = ", ".join(self._cached_chains[:4]) or "—"
            self.meta_chains_chip.setText(f"Chains: {ch_txt}")
            self.meta_site_chip.setText("Site: Co-Crystal" if self._het_ligands else "Site: Auto-Pocket")
            self.meta_ph_chip.setText(f"pH {project.ph:.1f}")
        else:
            self.meta_chains_chip.setText("Chains: —")
            self.meta_site_chip.setText("Site: Auto-Pocket")
            self.meta_ph_chip.setText(f"pH {(project.ph if project else self._config.project.default_ph):.1f}")

        for rp, ok in (
            (self.ready_rec_pill, has_rec),
            (self.ready_poc_pill, has_rec),
            (self.ready_lig_pill, has_ligs),
        ):
            rp.setProperty("pill", "readiness_ok" if ok else "readiness_pending")
            repolish(rp)

        p = get_palette(self._theme)
        banner_states = (has_rec, has_ligs, has_poses)
        for (bbox, ic_lbl, ic_name), done in zip(self._banner_badges, banner_states):
            bbox.setProperty("autopilot_icon_badge", "ready" if done else "pending")
            repolish(bbox)
            ic_lbl.setPixmap(svg_pixmap("check" if done else ic_name, color=p["success"] if done else p["muted"], size=16, theme=self._theme))
        self._banner_sub_lbls[0].setText("Receptor ready" if has_rec else "Load PDB / Fetch")
        self._banner_sub_lbls[1].setText(f"{len(project.ligands)} queued" if (project and has_ligs) else "2D preview & protocol")
        self._banner_sub_lbls[2].setText("Results ready" if has_poses else "Pose Audit + PLIP")

        # Ligands summary + live 2D preview
        self.ligand_list.blockSignals(True)
        self.ligand_list.clear()
        if project is None or not project.ligands:
            self.ligand_summary_lbl.setText("0 queued")
            self.ligand_summary_lbl.setProperty("pill", "neutral")
            self.sum_ligands_lbl.setText("0 compounds")
            self._update_ligand_2d_preview(None)
        else:
            n_lig = len(project.ligands)
            self.ligand_summary_lbl.setText(f"{n_lig} queued")
            self.ligand_summary_lbl.setProperty("pill", "ok")
            self.sum_ligands_lbl.setText(f"{n_lig} compound(s) (3D ETKDGv3)")
            for lig in project.ligands[:50]:
                self.ligand_list.addItem(f"{lig.name}  ({lig.format.upper()})")
            if n_lig > 50:
                self.ligand_list.addItem(f"... and {n_lig - 50} more")
            self.ligand_list.setCurrentRow(0)
            self._update_ligand_2d_preview(project.ligands[0])
        self.ligand_list.blockSignals(False)
        repolish(self.ligand_summary_lbl)

        # Results button enabled if any poses exist
        self.view_results_btn.setEnabled(has_poses)

        # Preset lock states & plan preview
        cutoff = float(self._config.consensus.pose_rmsd_cutoff)
        for pid, badge in self.preset_badge_lbls.items():
            unlocked, reason = is_preset_unlocked(pid, project, rmsd_cutoff=cutoff)
            btn = self.preset_btns[pid]
            btn.blockSignals(True)
            btn.setChecked(pid == self._selected_preset)
            btn.blockSignals(False)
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
            repolish(btn)

        active_meta = AUTOPILOT_PRESETS.get(self._selected_preset, AUTOPILOT_PRESETS["balanced"])
        self.summary_preset_pill.setText(active_meta["title"])
        self.sum_rule_lbl.setText(f"RMSD ≤ {cutoff:.1f} Å = High Pose Agreement")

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
            eng_names = list(plan.engines) if plan.engines else ["Vina"]
            self.sum_engines_lbl.setText(" + ".join(eng_names))
            self.plan_preview.setPlainText("\n".join(format_autopilot_summary(plan)))
        else:
            self._last_plan = None
            self.sum_engines_lbl.setText("Vina (default)")
            self.plan_preview.setPlainText("Create or open a project to inspect the Autopilot execution plan.")

        self._sync_run_summary_mirrors()

    def _sync_run_summary_mirrors(self) -> None:
        self.run_summary_preset_pill.setText(self.summary_preset_pill.text())
        self.run_sum_receptor_lbl.setText(self.sum_receptor_lbl.text())
        self.run_sum_pocket_lbl.setText(self.sum_pocket_lbl.text())
        self.run_sum_ligands_lbl.setText(self.sum_ligands_lbl.text())
        self.run_sum_engines_lbl.setText(self.sum_engines_lbl.text())
        self.run_sum_rule_lbl.setText(self.sum_rule_lbl.text())
        self.run_plan_preview.setPlainText(self.plan_preview.toPlainText())
        for src, dst in (
            (self.ready_rec_pill, self.run_ready_rec_pill),
            (self.ready_poc_pill, self.run_ready_poc_pill),
            (self.ready_lig_pill, self.run_ready_lig_pill),
        ):
            dst.setProperty("pill", src.property("pill"))
            repolish(dst)

    def eventFilter(self, watched, event: QEvent) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.Resize:
            if watched is getattr(self, "_setup_body", None):
                self.setup_backdrop.setGeometry(self._setup_body.rect())
            elif watched is getattr(self, "_run_page", None):
                self.run_backdrop.setGeometry(self._run_page.rect())
        return super().eventFilter(watched, event)

    def _on_ligand_row_changed(self, row: int) -> None:
        if self._project is None or row < 0 or row >= len(self._project.ligands):
            return
        self._update_ligand_2d_preview(self._project.ligands[row])

    def create_ligand_viewer_dialog(self) -> _LigandImageDialog | None:
        if self._preview_mol is None or self._preview_ligand is None:
            return None
        return _LigandImageDialog(
            self._preview_mol,
            f"{self._preview_ligand.id} — {self._preview_ligand.name}",
            self._preview_meta,
            dark=(self._theme == "dark"),
            parent=self,
        )

    def open_ligand_2d_viewer(self) -> None:
        dlg = self.create_ligand_viewer_dialog()
        if dlg is not None:
            dlg.exec()

    def _update_ligand_2d_preview(self, lig) -> None:
        self._preview_ligand = lig
        self._preview_mol = None
        self._preview_meta = ""
        if lig is None:
            self.basic_mol_preview_lbl.clear()
            self.basic_mol_preview_lbl.setCursor(Qt.CursorShape.ArrowCursor)
            self.basic_mol_preview_lbl.setText("2D Preview")
            self.basic_mol_props_lbl.setText("No ligand")
            return
        d = lig.descriptors
        parts = []
        if d.mw:
            parts.append(f"MW {d.mw:.0f}")
        if d.logp is not None:
            parts.append(f"logP {d.logp:.1f}")
        if d.qed is not None:
            parts.append(f"QED {d.qed:.2f}")
        meta_txt = " · ".join(parts) if parts else lig.name[:18]
        mol = _load_rdkit_mol(lig)
        if mol is not None:
            png = _render_mol_png(mol, 190, 128, dark=(self._theme == "dark"), transparent=True)
            if png:
                pm = QPixmap.fromImage(QImage.fromData(png)).scaled(
                    142,
                    92,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._preview_mol = mol
                self._preview_meta = meta_txt
                self.basic_mol_preview_lbl.setPixmap(pm)
                self.basic_mol_preview_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.basic_mol_preview_lbl.clear()
                self.basic_mol_preview_lbl.setCursor(Qt.CursorShape.ArrowCursor)
                self.basic_mol_preview_lbl.setText(lig.name[:16])
        else:
            self.basic_mol_preview_lbl.clear()
            self.basic_mol_preview_lbl.setCursor(Qt.CursorShape.ArrowCursor)
            self.basic_mol_preview_lbl.setText(lig.name[:16])
        self.basic_mol_props_lbl.setText(meta_txt)

    def _tick_elapsed(self) -> None:
        self._elapsed_secs += 1
        mins, secs = divmod(self._elapsed_secs, 60)
        self.elapsed_lbl.setText(f"{mins:02d}:{secs:02d}")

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
            if stage_idx < len(self.stage_rows):
                rf = self.stage_rows[stage_idx]
                rf.setProperty("basic_stage_row", "running" if state == "running" else "idle")
                repolish(rf)
            if stage_idx < len(self.stage_icon_lbls):
                p = get_palette(self._theme)
                ic_lbl, ic_name = self.stage_icon_lbls[stage_idx]
                if state == "done":
                    ic_lbl.setPixmap(svg_pixmap("check", color=p["success"], size=15, theme=self._theme))
                elif state == "failed":
                    ic_lbl.setPixmap(svg_pixmap("x", color=p["danger"], size=15, theme=self._theme))
                elif state == "running":
                    ic_lbl.setPixmap(svg_pixmap(ic_name, color=p["primary"], size=15, theme=self._theme))
                else:
                    ic_lbl.setPixmap(svg_pixmap(ic_name, color=p["muted"], size=15, theme=self._theme))
        if detail:
            self.run_status_lbl.setText(detail)

    def reset_run_stages(self) -> None:
        for i in range(len(self.stage_badges)):
            self.set_run_stage(i, "pending")
        self.run_progress.setValue(0)
        self._elapsed_secs = 0
        self.elapsed_lbl.setText("00:00")

    def set_running(self, running: bool, status_text: str = "") -> None:
        self._running = running
        self.run_spinner.set_running(bool(running))
        if running:
            self._elapsed_secs = 0
            self.elapsed_lbl.setText("00:00")
            self._elapsed_timer.start()
        else:
            self._elapsed_timer.stop()
        self.run_autopilot_btn.setEnabled(not running)
        self.go_run_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if status_text:
            self.run_status_lbl.setText(status_text)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        p = get_palette(self._theme)
        self.setup_backdrop.apply_theme(self._theme)
        self.run_backdrop.apply_theme(self._theme)
        self.run_spinner.apply_theme(self._theme)
        self.browse_rec_btn.setIcon(svg_icon("folder", color=p["muted"], size=14, theme=self._theme))
        self.fetch_rec_btn.setIcon(svg_icon("download", color=p["primary"], size=14, theme=self._theme))
        self.add_lig_btn.setIcon(svg_icon("layers", color=p["primary"], size=16, theme=self._theme))
        self.switch_adv_btn.setIcon(svg_icon("arrow-right", color=p["muted"], size=14, theme=self._theme))
        self.go_run_btn.setIcon(svg_icon("play", color=p["primary_text"], size=14, theme=self._theme))
        self.run_autopilot_btn.setIcon(svg_icon("play", color=p["primary_text"], size=14, theme=self._theme))
        self.cancel_btn.setIcon(svg_icon("stop", color=p["danger"], size=14, theme=self._theme))
        self.view_results_btn.setIcon(svg_icon("arrow-right", color=p["primary"], size=14, theme=self._theme))
        for pid, ic_lbl in self._preset_icon_lbls.items():
            ic_lbl.setPixmap(svg_pixmap(_PRESET_ICONS.get(pid, "sliders"), color=p["primary"], size=15, theme=self._theme))
        for ic_lbl, ic_name in self.stage_icon_lbls:
            ic_lbl.setPixmap(svg_pixmap(ic_name, color=p["muted"], size=15, theme=self._theme))
        for bbox, ic_lbl, ic_name in self._banner_badges:
            done = bbox.property("autopilot_icon_badge") == "ready"
            ic_lbl.setPixmap(svg_pixmap("check" if done else ic_name, color=p["success"] if done else p["muted"], size=16, theme=self._theme))
        if self._project and self._project.ligands:
            cur_row = max(0, self.ligand_list.currentRow())
            if cur_row < len(self._project.ligands):
                self._update_ligand_2d_preview(self._project.ligands[cur_row])
        repolish(self.nav_bar)
        for btn in self.preset_btns.values():
            repolish(btn)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _select_preset(self, preset_id: str) -> None:
        if preset_id not in AUTOPILOT_PRESETS:
            return
        self._selected_preset = preset_id
        for pid, btn in self.preset_btns.items():
            btn.blockSignals(True)
            btn.setChecked(pid == preset_id)
            btn.blockSignals(False)
            repolish(btn)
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

    def pocket_selection_config(self) -> tuple[str, DockingBox | None, str, int]:
        """Return ``(mode_key, explicit_box_or_None, backend, pocket_rank)`` from mini-step 3."""
        mode_key = str(self.pocket_mode_combo.currentData() or "auto")
        backend = str(self.basic_pocket_backend_combo.currentData() or "auto")
        rank = int(self.basic_pocket_rank_spin.value())
        if mode_key == "hetero":
            sel = str(self.cocrystal_combo.currentData() or "").strip()
            if sel:
                sz = float(self._config.box.default_box_size)
                return ("hetero", DockingBox(mode=BoxMode.HETERO, selection=sel, size=(sz, sz, sz)), backend, rank)
            return ("auto", DockingBox(mode=BoxMode.AUTOMATIC, selection="__auto__"), backend, rank)
        if mode_key == "residue":
            res_sel = self.basic_residue_edit.text().strip()
            sz = float(self.basic_res_size_spin.value())
            return (
                "residue",
                DockingBox(mode=BoxMode.RESIDUES, selection=res_sel, size=(sz, sz, sz)),
                backend,
                rank,
            )
        if mode_key == "custom":
            center = (
                float(self.basic_cx_spin.value()),
                float(self.basic_cy_spin.value()),
                float(self.basic_cz_spin.value()),
            )
            size = (
                float(self.basic_sx_spin.value()),
                float(self.basic_sy_spin.value()),
                float(self.basic_sz_spin.value()),
            )
            return ("custom", DockingBox(mode=BoxMode.CUSTOM, center=center, size=size), backend, rank)
        return ("auto", DockingBox(mode=BoxMode.AUTOMATIC, selection="__auto__"), backend, rank)

    def _sync_pocket_mode_ui(self, mode_key: str, *, has_het: bool) -> None:
        self.pocket_mode_combo.blockSignals(True)
        idx_h = self.pocket_mode_combo.findData("hetero")
        model = self.pocket_mode_combo.model()
        if idx_h >= 0 and hasattr(model, "item"):
            item = model.item(idx_h)  # type: ignore[attr-defined]
            if item is not None:
                item.setEnabled(bool(has_het))
        if mode_key == "hetero" and not has_het:
            mode_key = "auto"
        idx_m = self.pocket_mode_combo.findData(mode_key)
        if idx_m >= 0:
            self.pocket_mode_combo.setCurrentIndex(idx_m)
        self.pocket_mode_combo.blockSignals(False)

        self.pocket_hetero_panel.setVisible(mode_key == "hetero" and has_het)
        self.cocrystal_lbl.setVisible(mode_key == "hetero" and has_het)
        self.cocrystal_combo.setVisible(mode_key == "hetero" and has_het)
        self.add_cocrystal_btn.setVisible(mode_key == "hetero" and has_het)
        self.redock_ref_cb.setVisible(mode_key == "hetero" and has_het)
        self.pocket_auto_panel.setVisible(mode_key == "auto")
        self.pocket_residue_panel.setVisible(mode_key == "residue")
        self.pocket_custom_panel.setVisible(mode_key == "custom")

        pill_map = {
            "hetero": ("Co-Crystal", "ok"),
            "auto": ("Auto-Pocket", "info"),
            "residue": ("Residues", "info"),
            "custom": ("Custom Box", "warn"),
        }
        p_txt, p_style = pill_map.get(mode_key, ("Auto-Pocket", "info"))
        self.pocket_mode_pill.setText(p_txt)
        self.pocket_mode_pill.setProperty("pill", p_style)
        repolish(self.pocket_mode_pill)

    def _on_pocket_mode_changed(self) -> None:
        mode_key = str(self.pocket_mode_combo.currentData() or "auto")
        self._pocket_user_mode = mode_key
        self._sync_pocket_mode_ui(mode_key, has_het=bool(self._het_ligands))
        self._emit_pocket_config_changed()

    def _emit_pocket_config_changed(self) -> None:
        _mode, box, backend, rank = self.pocket_selection_config()
        self.pocket_config_changed.emit(box, backend, rank)
        self.refresh_from_project(self._project)

    def _on_cocrystal_combo_changed(self) -> None:
        sel = str(self.cocrystal_combo.currentData() or "").strip()
        if sel:
            self._pocket_user_mode = "hetero"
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


__all__ = [
    "BasicAutopilotWidget",
    "_PRESET_CHIPS",
    "_PRESET_ICONS",
    "_RUN_STAGES",
    "_PresetCardButton",
    "_make_step_circle",
    "_make_summary_row",
]
