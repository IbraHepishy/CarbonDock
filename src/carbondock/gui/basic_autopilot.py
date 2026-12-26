"""Basic (Autopilot) 3-screen guided workflow sharing MainWindow's core engine and ResultsTab."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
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
from carbondock.gui.busy_indicator import MolecularSpinnerWidget
from carbondock.gui.chemistry_backdrop import ChemistryBackdropWidget
from carbondock.gui.icons import svg_icon, svg_pixmap
from carbondock.gui.molecule_2d_preview import _load_rdkit_mol, _render_mol_png
from carbondock.gui.theme import get_palette, normalize_theme, repolish


_RUN_STAGES: tuple[tuple[str, str], ...] = (
    ("Prepare Receptor & Ligands", "shield-check"),
    ("Resolve Binding Pocket (Co-Crystal / Auto-Pocket)", "target"),
    ("Docking & 5-Layer Pose Audit", "play"),
    ("Interactions & 6-Dim Evidence Profile", "results"),
)

_PRESET_ICONS: dict[str, str] = {
    "quick_screen": "zap",
    "balanced": "sliders",
    "protocol_validated": "shield-check",
}

_PRESET_CHIPS: dict[str, str] = {
    "quick_screen": "Vina · Exh 8 · Fast",
    "balanced": "Consensus · PLIP",
    "protocol_validated": "Redock ≤ 2.0 Å",
}


def _make_step_circle(num: str, parent: QWidget) -> QLabel:
    lbl = QLabel(num, parent)
    lbl.setProperty("step_circle", True)
    lbl.setFixedSize(22, 22)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return lbl


def _make_summary_row(key: str, val: str, parent: QWidget) -> tuple[QFrame, QLabel]:
    row = QFrame(parent)
    row.setProperty("summary_row", True)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 6, 0, 6)
    lay.setSpacing(10)
    k_lbl = QLabel(key, row)
    k_lbl.setProperty("role", "summary_key")
    v_lbl = QLabel(val, row)
    v_lbl.setProperty("role", "summary_val")
    v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    v_lbl.setWordWrap(True)
    lay.addWidget(k_lbl, 0)
    lay.addWidget(v_lbl, 1)
    return row, v_lbl


class _PresetCardButton(QPushButton):
    """Checkable preset card button whose sizeHint honors its internal layout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("preset_card", True)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def sizeHint(self) -> QSize:
        lay = self.layout()
        if lay is not None:
            hint = lay.sizeHint()
            return QSize(max(160, hint.width()), max(92, hint.height()))
        return QSize(180, 96)

    def minimumSizeHint(self) -> QSize:
        return QSize(140, 88)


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
        self._setup_body = body
        self.setup_backdrop = ChemistryBackdropWidget(body, object_name="basic_chemistry_backdrop")
        self.setup_backdrop.lower()
        body.installEventFilter(self)

        page_lay = QVBoxLayout(body)
        page_lay.setContentsMargins(18, 10, 18, 12)
        page_lay.setSpacing(10)

        # Top graphical 3-stage pipeline readiness banner
        self.pipeline_banner = QFrame(body)
        self.pipeline_banner.setObjectName("basic_pipeline_banner")
        self.pipeline_banner.setProperty("autopilot_banner", True)
        bn_lay = QHBoxLayout(self.pipeline_banner)
        bn_lay.setContentsMargins(14, 7, 14, 7)
        bn_lay.setSpacing(10)
        self._banner_badges: list[tuple[QFrame, QLabel, str]] = []
        self._banner_sub_lbls: list[QLabel] = []
        for s_idx, (st_title, st_sub, st_icon) in enumerate(
            (
                ("Target & Pocket", "Load PDB / Fetch", "protein"),
                ("Ligands & Preset", "2D preview & protocol", "flask"),
                ("Dock, Audit & Evidence", "Pose Audit + PLIP", "results"),
            )
        ):
            if s_idx > 0:
                arr = QLabel("›", self.pipeline_banner)
                arr.setProperty("role", "step_chevron")
                bn_lay.addWidget(arr)
            badge_box = QFrame(self.pipeline_banner)
            badge_box.setProperty("autopilot_icon_badge", "pending")
            badge_box.setFixedSize(32, 32)
            bb_lay = QHBoxLayout(badge_box)
            bb_lay.setContentsMargins(0, 0, 0, 0)
            ic_lbl = QLabel(badge_box)
            ic_lbl.setFixedSize(16, 16)
            ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bb_lay.addWidget(ic_lbl)
            bn_lay.addWidget(badge_box)

            tx = QVBoxLayout()
            tx.setSpacing(1)
            tl = QLabel(st_title, self.pipeline_banner)
            tl.setProperty("role", "step_title")
            sl_lbl = QLabel(st_sub, self.pipeline_banner)
            sl_lbl.setProperty("role", "step_sub")
            tx.addWidget(tl)
            tx.addWidget(sl_lbl)
            bn_lay.addLayout(tx, 1)
            self._banner_badges.append((badge_box, ic_lbl, st_icon))
            self._banner_sub_lbls.append(sl_lbl)
        page_lay.addWidget(self.pipeline_banner)

        outer = QHBoxLayout()
        outer.setSpacing(14)
        page_lay.addLayout(outer, 1)

        # Left column (7): 3 numbered cards
        left_col = QVBoxLayout()
        left_col.setSpacing(12)

        # Card 1 — Target Receptor
        rec_card = QFrame(body)
        rec_card.setObjectName("basic_receptor_group")
        rec_card.setProperty("surface", "card")
        rl = QVBoxLayout(rec_card)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(8)

        rec_hdr = QHBoxLayout()
        rec_hdr.setSpacing(8)
        rec_hdr.addWidget(_make_step_circle("1", rec_card))
        rec_title = QLabel("Target Receptor", rec_card)
        rec_title.setProperty("role", "card_title")
        rec_hdr.addWidget(rec_title)
        rec_hdr.addStretch(1)
        self.receptor_state_pill = QLabel("Empty", rec_card)
        self.receptor_state_pill.setProperty("pill", "neutral")
        rec_hdr.addWidget(self.receptor_state_pill)
        rl.addLayout(rec_hdr)

        rec_act = QHBoxLayout()
        rec_act.setSpacing(8)
        self.browse_rec_btn = QPushButton("Load PDB / mmCIF", rec_card)
        self.browse_rec_btn.setObjectName("basic_btn_browse_receptor")
        self.pdb_fetch_edit = QLineEdit(rec_card)
        self.pdb_fetch_edit.setObjectName("basic_pdb_fetch_edit")
        self.pdb_fetch_edit.setPlaceholderText("PDB ID (e.g. 4UWH) or UniProt accession")
        self.fetch_rec_btn = QPushButton("Fetch", rec_card)
        self.fetch_rec_btn.setObjectName("basic_btn_fetch_receptor")
        rec_act.addWidget(self.browse_rec_btn)
        rec_act.addWidget(self.pdb_fetch_edit, 1)
        rec_act.addWidget(self.fetch_rec_btn)
        rl.addLayout(rec_act)

        self.receptor_status_lbl = QLabel("No receptor loaded yet.", rec_card)
        self.receptor_status_lbl.setObjectName("basic_receptor_status")
        self.receptor_status_lbl.setWordWrap(True)
        rl.addWidget(self.receptor_status_lbl)

        meta_chips_row = QHBoxLayout()
        meta_chips_row.setSpacing(6)
        self.meta_chains_chip = QLabel("Chains: —", rec_card)
        self.meta_chains_chip.setProperty("role", "basic_meta_chip")
        self.meta_site_chip = QLabel("Site: Auto-Pocket", rec_card)
        self.meta_site_chip.setProperty("role", "basic_meta_chip")
        self.meta_ph_chip = QLabel(f"pH {self._config.project.default_ph:.1f}", rec_card)
        self.meta_ph_chip.setProperty("role", "basic_meta_chip")
        meta_chips_row.addWidget(self.meta_chains_chip)
        meta_chips_row.addWidget(self.meta_site_chip)
        meta_chips_row.addWidget(self.meta_ph_chip)
        meta_chips_row.addStretch(1)
        rl.addLayout(meta_chips_row)

        pocket_box = QFrame(rec_card)
        pocket_box.setProperty("surface", "subtle")
        pb_lay = QVBoxLayout(pocket_box)
        pb_lay.setContentsMargins(10, 8, 10, 8)
        pb_lay.setSpacing(6)

        self.pocket_summary_lbl = QLabel("Default Pocket: Auto-Pocket fallback ready.", pocket_box)
        self.pocket_summary_lbl.setObjectName("basic_pocket_summary")
        self.pocket_summary_lbl.setWordWrap(True)
        self.pocket_summary_lbl.setProperty("role", "muted")
        pb_lay.addWidget(self.pocket_summary_lbl)

        self.ccd_status_lbl = QLabel("", pocket_box)
        self.ccd_status_lbl.setObjectName("basic_ccd_status_lbl")
        self.ccd_status_lbl.setProperty("pill", "info")
        self.ccd_status_lbl.setWordWrap(True)
        self.ccd_status_lbl.hide()
        pb_lay.addWidget(self.ccd_status_lbl)

        cc_row = QHBoxLayout()
        cc_row.setSpacing(8)
        self.cocrystal_lbl = QLabel("Co-Crystal Site:", pocket_box)
        self.cocrystal_combo = QComboBox(pocket_box)
        self.cocrystal_combo.setObjectName("basic_cocrystal_combo")
        self.add_cocrystal_btn = QPushButton("Add Co-Crystal to Ligands", pocket_box)
        self.add_cocrystal_btn.setObjectName("basic_btn_add_cocrystal")
        self.add_cocrystal_btn.setToolTip(
            "Extract the selected co-crystal ligand and add it to your ligand list for Redock Gate validation"
        )
        cc_row.addWidget(self.cocrystal_lbl)
        cc_row.addWidget(self.cocrystal_combo, 1)
        cc_row.addWidget(self.add_cocrystal_btn)
        pb_lay.addLayout(cc_row)
        self.cocrystal_lbl.hide()
        self.cocrystal_combo.hide()
        self.add_cocrystal_btn.hide()

        self.redock_ref_cb = QCheckBox("Add selected co-crystal to ligands for Redock Gate", pocket_box)
        self.redock_ref_cb.setObjectName("basic_chk_redock_ref")
        self.redock_ref_cb.setChecked(False)
        self.redock_ref_cb.hide()
        pb_lay.addWidget(self.redock_ref_cb)
        rl.addWidget(pocket_box)
        left_col.addWidget(rec_card)

        # Card 2 — Add Ligands (5:7 inner split)
        lig_card = QFrame(body)
        lig_card.setObjectName("basic_ligands_group")
        lig_card.setProperty("surface", "card")
        ll = QVBoxLayout(lig_card)
        ll.setContentsMargins(16, 14, 16, 14)
        ll.setSpacing(8)

        lig_hdr = QHBoxLayout()
        lig_hdr.setSpacing(8)
        lig_hdr.addWidget(_make_step_circle("2", lig_card))
        lig_title = QLabel("Add Ligands", lig_card)
        lig_title.setProperty("role", "card_title")
        lig_hdr.addWidget(lig_title)
        lig_hdr.addStretch(1)
        self.ligand_summary_lbl = QLabel("0 queued", lig_card)
        self.ligand_summary_lbl.setObjectName("basic_ligand_summary_lbl")
        self.ligand_summary_lbl.setProperty("pill", "neutral")
        lig_hdr.addWidget(self.ligand_summary_lbl)
        self.clear_lig_btn = QPushButton("Clear", lig_card)
        self.clear_lig_btn.setObjectName("basic_btn_clear_ligands")
        self.clear_lig_btn.setProperty("variant", "ghost")
        lig_hdr.addWidget(self.clear_lig_btn)
        ll.addLayout(lig_hdr)

        lig_split = QHBoxLayout()
        lig_split.setSpacing(10)

        # Inner left (5): dashed drop/browse zone + Paste SMILES toggle
        drop_col = QVBoxLayout()
        drop_col.setSpacing(6)
        self.add_lig_btn = QPushButton("Add .sdf, .mol2, .smi or .csv\nAuto-desalted at pH 7.4", lig_card)
        self.add_lig_btn.setObjectName("basic_btn_add_ligands")
        self.add_lig_btn.setProperty("drop_zone", True)
        self.add_lig_btn.setMinimumHeight(76)
        self.add_lig_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.paste_smiles_btn = QPushButton("Paste SMILES", lig_card)
        self.paste_smiles_btn.setObjectName("basic_btn_paste_smiles")
        self.paste_smiles_btn.setCheckable(True)
        drop_col.addWidget(self.add_lig_btn, 1)
        drop_col.addWidget(self.paste_smiles_btn)
        lig_split.addLayout(drop_col, 5)

        # Inner right (7): SMILES drawer + queued ligand list
        queue_col = QVBoxLayout()
        queue_col.setSpacing(6)
        self.smiles_drawer = QWidget(lig_card)
        sd_lay = QVBoxLayout(self.smiles_drawer)
        sd_lay.setContentsMargins(0, 0, 0, 0)
        sd_lay.setSpacing(4)
        self.smiles_text = QTextEdit(self.smiles_drawer)
        self.smiles_text.setObjectName("basic_smiles_text")
        self.smiles_text.setProperty("mono", True)
        self.smiles_text.setPlaceholderText("One per line: SMILES [Name]\nExample: CCO ethanol")
        self.smiles_text.setMaximumHeight(68)
        self.import_smiles_btn = QPushButton("Add Pasted SMILES", self.smiles_drawer)
        self.import_smiles_btn.setObjectName("basic_btn_import_smiles")
        self.import_smiles_btn.setProperty("variant", "primary")
        sd_lay.addWidget(self.smiles_text)
        sd_lay.addWidget(self.import_smiles_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.smiles_drawer.hide()
        queue_col.addWidget(self.smiles_drawer)

        self.ligand_list = QListWidget(lig_card)
        self.ligand_list.setObjectName("basic_ligand_list")
        self.ligand_list.setMinimumHeight(80)
        self.ligand_list.setMaximumHeight(110)
        queue_col.addWidget(self.ligand_list, 1)
        lig_split.addLayout(queue_col, 5)

        # Inner right: Live 2D RDKit molecule thumbnail card
        self.lig_preview_card = QFrame(lig_card)
        self.lig_preview_card.setObjectName("basic_mol_preview_card")
        self.lig_preview_card.setProperty("basic_mol_preview", True)
        self.lig_preview_card.setMinimumWidth(134)
        self.lig_preview_card.setMaximumWidth(164)
        lp_lay = QVBoxLayout(self.lig_preview_card)
        lp_lay.setContentsMargins(6, 6, 6, 6)
        lp_lay.setSpacing(4)
        self.basic_mol_preview_lbl = QLabel("2D Preview", self.lig_preview_card)
        self.basic_mol_preview_lbl.setObjectName("basic_mol_preview_lbl")
        self.basic_mol_preview_lbl.setProperty("role", "step_sub")
        self.basic_mol_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.basic_mol_preview_lbl.setMinimumHeight(76)
        self.basic_mol_props_lbl = QLabel("No ligand", self.lig_preview_card)
        self.basic_mol_props_lbl.setObjectName("basic_mol_props_lbl")
        self.basic_mol_props_lbl.setProperty("mono", True)
        self.basic_mol_props_lbl.setProperty("role", "step_sub")
        self.basic_mol_props_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.basic_mol_props_lbl.setWordWrap(True)
        lp_lay.addWidget(self.basic_mol_preview_lbl, 1)
        lp_lay.addWidget(self.basic_mol_props_lbl)
        lig_split.addWidget(self.lig_preview_card, 3)

        ll.addLayout(lig_split)
        left_col.addWidget(lig_card)

        # Card 3 — Docking Preset
        preset_card = QFrame(body)
        preset_card.setObjectName("basic_preset_group")
        preset_card.setProperty("surface", "card")
        pc_lay = QVBoxLayout(preset_card)
        pc_lay.setContentsMargins(16, 14, 16, 14)
        pc_lay.setSpacing(10)

        p_hdr = QHBoxLayout()
        p_hdr.setSpacing(8)
        p_hdr.addWidget(_make_step_circle("3", preset_card))
        p_title = QLabel("Docking Preset", preset_card)
        p_title.setProperty("role", "card_title")
        p_hdr.addWidget(p_title)
        p_hdr.addStretch(1)
        p_hint = QLabel("No manual flags required", preset_card)
        p_hint.setProperty("role", "muted")
        p_hdr.addWidget(p_hint)
        pc_lay.addLayout(p_hdr)

        p_lay = QHBoxLayout()
        p_lay.setSpacing(10)
        self.preset_btns: dict[str, QPushButton] = {}
        self.preset_title_lbls: dict[str, QLabel] = {}
        self.preset_desc_lbls: dict[str, QLabel] = {}
        self.preset_badge_lbls: dict[str, QLabel] = {}
        self._preset_icon_lbls: dict[str, QLabel] = {}
        for pid in ("quick_screen", "balanced", "protocol_validated"):
            meta = AUTOPILOT_PRESETS[pid]
            btn = _PresetCardButton(preset_card)
            btn.setObjectName(f"basic_preset_{pid}")
            bl = QVBoxLayout(btn)
            bl.setContentsMargins(12, 10, 12, 10)
            bl.setSpacing(5)
            hdr_r = QHBoxLayout()
            hdr_r.setSpacing(6)
            p_ic_lbl = QLabel(btn)
            p_ic_lbl.setFixedSize(16, 16)
            p_ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            p_ic_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            t_lbl = QLabel(meta["title"], btn)
            t_lbl.setProperty("role", "preset_title")
            t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badge = QLabel("", btn)
            badge.setProperty("pill", "neutral")
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            hdr_r.addWidget(p_ic_lbl)
            hdr_r.addWidget(t_lbl, 1)
            hdr_r.addWidget(badge)
            d_lbl = QLabel(meta["subtitle"], btn)
            d_lbl.setProperty("role", "preset_desc")
            d_lbl.setWordWrap(True)
            d_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            chip_lbl = QLabel(_PRESET_CHIPS.get(pid, ""), btn)
            chip_lbl.setProperty("pill", "param_chip")
            chip_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            bl.addLayout(hdr_r)
            bl.addWidget(d_lbl)
            bl.addWidget(chip_lbl, 0, Qt.AlignmentFlag.AlignLeft)
            bl.addStretch(1)
            btn.clicked.connect(lambda _c=False, k=pid: self._select_preset(k))
            self.preset_btns[pid] = btn
            self.preset_title_lbls[pid] = t_lbl
            self.preset_desc_lbls[pid] = d_lbl
            self.preset_badge_lbls[pid] = badge
            self._preset_icon_lbls[pid] = p_ic_lbl
            p_lay.addWidget(btn, 1)
        pc_lay.addLayout(p_lay)
        left_col.addWidget(preset_card)
        left_col.addStretch(1)

        # Right column (5): Auditable Run Summary
        summary_card = QFrame(body)
        summary_card.setObjectName("basic_plan_group")
        summary_card.setProperty("surface", "card")
        sl = QVBoxLayout(summary_card)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(8)

        s_hdr = QHBoxLayout()
        s_title = QLabel("Auditable Run Summary", summary_card)
        s_title.setProperty("role", "card_title")
        self.summary_preset_pill = QLabel("Balanced", summary_card)
        self.summary_preset_pill.setProperty("pill", "info")
        s_hdr.addWidget(s_title, 1)
        s_hdr.addWidget(self.summary_preset_pill)
        sl.addLayout(s_hdr)

        # Compact 3-pill readiness strip
        ready_row = QHBoxLayout()
        ready_row.setSpacing(6)
        self.ready_rec_pill = QLabel("Receptor", summary_card)
        self.ready_rec_pill.setProperty("pill", "readiness_pending")
        self.ready_poc_pill = QLabel("Pocket", summary_card)
        self.ready_poc_pill.setProperty("pill", "readiness_pending")
        self.ready_lig_pill = QLabel("Ligands", summary_card)
        self.ready_lig_pill.setProperty("pill", "readiness_pending")
        for rp in (self.ready_rec_pill, self.ready_poc_pill, self.ready_lig_pill):
            ready_row.addWidget(rp)
        ready_row.addStretch(1)
        sl.addLayout(ready_row)

        r_rec, self.sum_receptor_lbl = _make_summary_row("Receptor", "Not loaded", summary_card)
        r_poc, self.sum_pocket_lbl = _make_summary_row("Search Pocket", "Auto-Pocket fallback", summary_card)
        r_lig, self.sum_ligands_lbl = _make_summary_row("Ligands", "0 queued", summary_card)
        r_eng, self.sum_engines_lbl = _make_summary_row("Engines", "Vina + Smina", summary_card)
        r_rule, self.sum_rule_lbl = _make_summary_row(
            "Pose Agreement Rule",
            "RMSD ≤ 2.0 Å = High Pose Agreement",
            summary_card,
        )
        for row_w in (r_rec, r_poc, r_lig, r_eng, r_rule):
            sl.addWidget(row_w)

        plan_hdr = QLabel("Execution Plan Details", summary_card)
        plan_hdr.setProperty("role", "summary_key")
        sl.addWidget(plan_hdr)

        self.plan_preview = QTextEdit(summary_card)
        self.plan_preview.setObjectName("basic_plan_preview")
        self.plan_preview.setProperty("mono", True)
        self.plan_preview.setReadOnly(True)
        self.plan_preview.setMinimumHeight(110)
        sl.addWidget(self.plan_preview, 1)

        self.go_run_btn = QPushButton("Run Docking", summary_card)
        self.go_run_btn.setObjectName("basic_btn_go_run")
        self.go_run_btn.setProperty("variant", "primary")
        self.go_run_btn.setMinimumHeight(40)
        self.go_run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sl.addWidget(self.go_run_btn)

        outer.addLayout(left_col, 7)
        outer.addWidget(summary_card, 5)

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
        self.ligand_list.currentRowChanged.connect(self._on_ligand_row_changed)
        self.go_run_btn.clicked.connect(self._start_run_from_setup)

        scroll.setWidget(body)
        return scroll

    def _build_run_screen(self) -> QWidget:
        scroll = QScrollArea(self.screen_stack)
        scroll.setObjectName("basic_screen_run")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scroll_viewport")

        page = QWidget(scroll)
        page.setObjectName("scroll_body")
        self._run_page = page
        self.run_backdrop = ChemistryBackdropWidget(page, object_name="basic_run_backdrop")
        self.run_backdrop.lower()
        page.installEventFilter(self)

        outer = QVBoxLayout(page)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(12)

        cols_row = QHBoxLayout()
        cols_row.setSpacing(14)

        # Left column (7): Running Autopilot Pipeline
        card = QFrame(page)
        card.setObjectName("basic_run_pipeline_card")
        card.setProperty("surface", "card")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(12)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self.run_spinner = MolecularSpinnerWidget(card, size=22)
        self.run_spinner.hide()
        title_row.addWidget(self.run_spinner)
        title = QLabel("Running Autopilot Pipeline", card)
        title.setProperty("role", "page_title")
        title_row.addWidget(title, 1)
        self.elapsed_lbl = QLabel("00:00", card)
        self.elapsed_lbl.setObjectName("basic_run_elapsed")
        self.elapsed_lbl.setProperty("pill", "param_chip")
        title_row.addWidget(self.elapsed_lbl)
        self.run_subtitle_lbl = QLabel(
            "CarbonDock executes preparation, pocket resolution, docking, 5-layer Pose Audit, and interaction profiling in one tracked run.",
            card,
        )
        self.run_subtitle_lbl.setProperty("role", "muted")
        self.run_subtitle_lbl.setWordWrap(True)
        lay.addLayout(title_row)
        lay.addWidget(self.run_subtitle_lbl)

        stage_box = QFrame(card)
        stage_box.setProperty("surface", "subtle")
        sb_lay = QVBoxLayout(stage_box)
        sb_lay.setContentsMargins(14, 12, 14, 12)
        sb_lay.setSpacing(6)

        self.stage_rows: list[QFrame] = []
        self.stage_icon_lbls: list[tuple[QLabel, str]] = []
        self.stage_labels: list[QLabel] = []
        self.stage_badges: list[QLabel] = []
        for idx, (text, ic_name) in enumerate(_RUN_STAGES):
            row_f = QFrame(stage_box)
            row_f.setProperty("basic_stage_row", "idle")
            row = QHBoxLayout(row_f)
            row.setContentsMargins(8, 6, 8, 6)
            row.setSpacing(10)
            row.addWidget(_make_step_circle(str(idx + 1), row_f))
            s_ic = QLabel(row_f)
            s_ic.setFixedSize(16, 16)
            s_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(s_ic)
            lbl = QLabel(text, row_f)
            lbl.setProperty("role", "stage_title")
            badge = QLabel("Pending", row_f)
            badge.setObjectName(f"basic_stage_badge_{idx}")
            badge.setProperty("pill", "neutral")
            badge.setMinimumWidth(92)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(lbl, 1)
            row.addWidget(badge)
            sb_lay.addWidget(row_f)
            self.stage_rows.append(row_f)
            self.stage_icon_lbls.append((s_ic, ic_name))
            self.stage_labels.append(lbl)
            self.stage_badges.append(badge)

        self.run_progress = QProgressBar(stage_box)
        self.run_progress.setObjectName("basic_run_progress")
        self.run_progress.setRange(0, 100)
        self.run_progress.setValue(0)
        sb_lay.addWidget(self.run_progress)

        self.run_status_lbl = QLabel("Ready to run.", stage_box)
        self.run_status_lbl.setObjectName("basic_run_status_lbl")
        self.run_status_lbl.setProperty("role", "muted")
        self.run_status_lbl.setWordWrap(True)
        sb_lay.addWidget(self.run_status_lbl)
        lay.addWidget(stage_box)
        lay.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.run_autopilot_btn = QPushButton("Run Autopilot", card)
        self.run_autopilot_btn.setObjectName("basic_btn_run_autopilot")
        self.run_autopilot_btn.setProperty("variant", "primary")
        self.run_autopilot_btn.setMinimumHeight(36)
        self.cancel_btn = QPushButton("Cancel", card)
        self.cancel_btn.setObjectName("basic_btn_cancel")
        self.cancel_btn.setProperty("variant", "danger")
        self.cancel_btn.setEnabled(False)
        self.view_results_btn = QPushButton("View Results && Evidence", card)
        self.view_results_btn.setObjectName("basic_btn_view_results")
        self.view_results_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.view_results_btn.setEnabled(False)
        btn_row.addWidget(self.run_autopilot_btn)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.view_results_btn)
        lay.addLayout(btn_row)

        # Right column (5): Organized Read-Only Run Summary (NO Run Docking button!)
        self.run_summary_card = QFrame(page)
        self.run_summary_card.setObjectName("basic_run_summary_card")
        self.run_summary_card.setProperty("surface", "card")
        self.run_summary_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        rsl = QVBoxLayout(self.run_summary_card)
        rsl.setContentsMargins(18, 16, 18, 16)
        rsl.setSpacing(8)

        rs_hdr = QHBoxLayout()
        rs_title = QLabel("Run Summary", self.run_summary_card)
        rs_title.setProperty("role", "card_title")
        self.run_summary_preset_pill = QLabel("Balanced", self.run_summary_card)
        self.run_summary_preset_pill.setProperty("pill", "info")
        rs_hdr.addWidget(rs_title, 1)
        rs_hdr.addWidget(self.run_summary_preset_pill)
        rsl.addLayout(rs_hdr)

        r_ready_row = QHBoxLayout()
        r_ready_row.setSpacing(6)
        self.run_ready_rec_pill = QLabel("Receptor", self.run_summary_card)
        self.run_ready_rec_pill.setProperty("pill", "readiness_pending")
        self.run_ready_poc_pill = QLabel("Pocket", self.run_summary_card)
        self.run_ready_poc_pill.setProperty("pill", "readiness_pending")
        self.run_ready_lig_pill = QLabel("Ligands", self.run_summary_card)
        self.run_ready_lig_pill.setProperty("pill", "readiness_pending")
        for rp in (self.run_ready_rec_pill, self.run_ready_poc_pill, self.run_ready_lig_pill):
            r_ready_row.addWidget(rp)
        r_ready_row.addStretch(1)
        rsl.addLayout(r_ready_row)

        rr_rec, self.run_sum_receptor_lbl = _make_summary_row("Receptor", "Not loaded", self.run_summary_card)
        rr_poc, self.run_sum_pocket_lbl = _make_summary_row("Search Pocket", "Auto-Pocket fallback", self.run_summary_card)
        rr_lig, self.run_sum_ligands_lbl = _make_summary_row("Ligands", "0 queued", self.run_summary_card)
        rr_eng, self.run_sum_engines_lbl = _make_summary_row("Engines", "Vina + Smina", self.run_summary_card)
        rr_rule, self.run_sum_rule_lbl = _make_summary_row(
            "Pose Agreement Rule",
            "RMSD ≤ 2.0 Å = High Pose Agreement",
            self.run_summary_card,
        )
        for row_w in (rr_rec, rr_poc, rr_lig, rr_eng, rr_rule):
            rsl.addWidget(row_w)

        r_plan_hdr = QLabel("Execution Plan Details", self.run_summary_card)
        r_plan_hdr.setProperty("role", "summary_key")
        rsl.addWidget(r_plan_hdr)

        self.run_plan_preview = QTextEdit(self.run_summary_card)
        self.run_plan_preview.setObjectName("basic_run_plan_preview")
        self.run_plan_preview.setProperty("mono", True)
        self.run_plan_preview.setReadOnly(True)
        self.run_plan_preview.setMinimumHeight(130)
        rsl.addWidget(self.run_plan_preview, 1)

        cols_row.addWidget(card, 7)
        cols_row.addWidget(self.run_summary_card, 5)
        outer.addLayout(cols_row)
        outer.addStretch(1)

        self.run_autopilot_btn.clicked.connect(lambda: self.run_autopilot_requested.emit(self._selected_preset))
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.view_results_btn.clicked.connect(lambda: self.go_to_screen(2))
        scroll.setWidget(page)
        return scroll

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
            self.receptor_state_pill.setText("Empty")
            self.receptor_state_pill.setProperty("pill", "neutral")
            self.pocket_summary_lbl.setText("Default Pocket: Auto-Pocket fallback ready.")
            self.cocrystal_lbl.hide()
            self.cocrystal_combo.hide()
            self.add_cocrystal_btn.hide()
            self.redock_ref_cb.hide()
            self._cached_target_key = None
            self._cached_chains = []
            self._cached_het_ligands = []
            self.sum_receptor_lbl.setText("Not loaded")
            self.sum_pocket_lbl.setText("Auto-Pocket fallback")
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
                self.sum_pocket_lbl.setText(f"{chosen_h.res_name} site ({disp})")
                self.cocrystal_lbl.show()
                self.cocrystal_combo.show()
                self.add_cocrystal_btn.show()
                self.redock_ref_cb.show()
            else:
                self.pocket_summary_lbl.setText(
                    "Default Pocket: No co-crystal ligand found — falling back to Auto-Pocket detection."
                )
                self.sum_pocket_lbl.setText("Auto-Pocket detection")
                self.cocrystal_lbl.hide()
                self.cocrystal_combo.hide()
                self.add_cocrystal_btn.hide()
                self.redock_ref_cb.hide()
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

    def _update_ligand_2d_preview(self, lig) -> None:
        if lig is None:
            self.basic_mol_preview_lbl.clear()
            self.basic_mol_preview_lbl.setText("2D Preview")
            self.basic_mol_props_lbl.setText("No ligand")
            return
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
                self.basic_mol_preview_lbl.setPixmap(pm)
            else:
                self.basic_mol_preview_lbl.clear()
                self.basic_mol_preview_lbl.setText(lig.name[:16])
        else:
            self.basic_mol_preview_lbl.clear()
            self.basic_mol_preview_lbl.setText(lig.name[:16])
        d = lig.descriptors
        parts = []
        if d.mw:
            parts.append(f"MW {d.mw:.0f}")
        if d.logp is not None:
            parts.append(f"logP {d.logp:.1f}")
        if d.qed is not None:
            parts.append(f"QED {d.qed:.2f}")
        self.basic_mol_props_lbl.setText(" · ".join(parts) if parts else lig.name[:18])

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
