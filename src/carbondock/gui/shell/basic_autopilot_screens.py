"""Screen layout builders and card helpers for BasicAutopilotWidget."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from carbondock.core.autopilot import AUTOPILOT_PRESETS
from carbondock.gui.shell.busy_indicator import MolecularSpinnerWidget
from carbondock.gui.theme.chemistry_backdrop import ChemistryBackdropWidget
from carbondock.gui.viewers.molecule_2d_preview import _ClickableImageLabel

if TYPE_CHECKING:
    from carbondock.gui.shell.basic_autopilot import BasicAutopilotWidget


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
    "quick_screen": "Vina · Exh 4 · Fast",
    "balanced": "Consensus · PLIP",
    "protocol_validated": "Redock ≤ 2.0 Å",
}

_PRESET_TOOLTIPS: dict[str, str] = {
    "quick_screen": (
        "Quick Screen: single-engine AutoDock Vina, exhaustiveness = 4, 5 poses, "
        "seed = 42, pH 7.4, pose caching on, PLIP skipped. "
        "Best for fast triage before deeper re-docking."
    ),
    "balanced": (
        "Balanced: uses multi-engine consensus when 2+ engines are installed, "
        "exhaustiveness = 8, 9 poses, seed = 42, pH 7.4, pose caching on, "
        "5-layer Pose Audit, and PLIP profiling for the top 3 poses."
    ),
    "protocol_validated": (
        "Protocol-Validated: multi-engine docking at exhaustiveness = 16 (adaptive for flexible ligands), "
        "9 poses, seed = 42, pH 7.4, in-pocket MMFF94s (ε = 4r) pose refinement, 5-layer Pose Audit, "
        "and PLIP on top 3 poses. Unlocks only after co-crystal redocking passes the Redock Gate (RMSD ≤ 2.0 Å)."
    ),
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


def build_setup_screen(widget: BasicAutopilotWidget) -> QWidget:
    """Build Screen 1 (Setup & Preset) of the Basic Autopilot flow."""
    scroll = QScrollArea(widget.screen_stack)
    scroll.setObjectName("basic_screen_setup")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.viewport().setObjectName("scroll_viewport")

    body = QWidget(scroll)
    body.setObjectName("scroll_body")
    widget._setup_body = body
    widget.setup_backdrop = ChemistryBackdropWidget(body, object_name="basic_chemistry_backdrop")
    widget.setup_backdrop.lower()
    body.installEventFilter(widget)

    page_lay = QVBoxLayout(body)
    page_lay.setContentsMargins(18, 10, 18, 12)
    page_lay.setSpacing(10)

    # Top graphical 3-stage pipeline readiness banner
    widget.pipeline_banner = QFrame(body)
    widget.pipeline_banner.setObjectName("basic_pipeline_banner")
    widget.pipeline_banner.setProperty("autopilot_banner", True)
    bn_lay = QHBoxLayout(widget.pipeline_banner)
    bn_lay.setContentsMargins(14, 7, 14, 7)
    bn_lay.setSpacing(10)
    widget._banner_badges = []
    widget._banner_sub_lbls = []
    for s_idx, (st_title, st_sub, st_icon) in enumerate(
        (
            ("Target & Pocket", "Load PDB / Fetch", "protein"),
            ("Ligands & Preset", "2D preview & protocol", "flask"),
            ("Dock, Audit & Evidence", "Pose Audit + PLIP", "results"),
        )
    ):
        if s_idx > 0:
            arr = QLabel("›", widget.pipeline_banner)
            arr.setProperty("role", "step_chevron")
            bn_lay.addWidget(arr)
        badge_box = QFrame(widget.pipeline_banner)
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
        tl = QLabel(st_title, widget.pipeline_banner)
        tl.setProperty("role", "step_title")
        sl_lbl = QLabel(st_sub, widget.pipeline_banner)
        sl_lbl.setProperty("role", "step_sub")
        tx.addWidget(tl)
        tx.addWidget(sl_lbl)
        bn_lay.addLayout(tx, 1)
        widget._banner_badges.append((badge_box, ic_lbl, st_icon))
        widget._banner_sub_lbls.append(sl_lbl)
    page_lay.addWidget(widget.pipeline_banner)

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
    widget.receptor_state_pill = QLabel("Empty", rec_card)
    widget.receptor_state_pill.setProperty("pill", "neutral")
    rec_hdr.addWidget(widget.receptor_state_pill)
    rl.addLayout(rec_hdr)

    rec_act = QHBoxLayout()
    rec_act.setSpacing(8)
    widget.browse_rec_btn = QPushButton("Load PDB / mmCIF", rec_card)
    widget.browse_rec_btn.setObjectName("basic_btn_browse_receptor")
    widget.pdb_fetch_edit = QLineEdit(rec_card)
    widget.pdb_fetch_edit.setObjectName("basic_pdb_fetch_edit")
    widget.pdb_fetch_edit.setPlaceholderText("PDB ID (e.g. 4UWH) or UniProt accession")
    widget.fetch_rec_btn = QPushButton("Fetch", rec_card)
    widget.fetch_rec_btn.setObjectName("basic_btn_fetch_receptor")
    rec_act.addWidget(widget.browse_rec_btn)
    rec_act.addWidget(widget.pdb_fetch_edit, 1)
    rec_act.addWidget(widget.fetch_rec_btn)
    rl.addLayout(rec_act)

    widget.receptor_status_lbl = QLabel("No receptor loaded yet.", rec_card)
    widget.receptor_status_lbl.setObjectName("basic_receptor_status")
    widget.receptor_status_lbl.setWordWrap(True)
    rl.addWidget(widget.receptor_status_lbl)

    meta_chips_row = QHBoxLayout()
    meta_chips_row.setSpacing(6)
    widget.meta_chains_chip = QLabel("Chains: —", rec_card)
    widget.meta_chains_chip.setProperty("role", "basic_meta_chip")
    widget.meta_site_chip = QLabel("Site: Auto-Pocket", rec_card)
    widget.meta_site_chip.setProperty("role", "basic_meta_chip")
    widget.meta_ph_chip = QLabel(f"pH {widget._config.project.default_ph:.1f}", rec_card)
    widget.meta_ph_chip.setProperty("role", "basic_meta_chip")
    meta_chips_row.addWidget(widget.meta_chains_chip)
    meta_chips_row.addWidget(widget.meta_site_chip)
    meta_chips_row.addWidget(widget.meta_ph_chip)
    meta_chips_row.addStretch(1)
    rl.addLayout(meta_chips_row)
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
    widget.ligand_summary_lbl = QLabel("0 queued", lig_card)
    widget.ligand_summary_lbl.setObjectName("basic_ligand_summary_lbl")
    widget.ligand_summary_lbl.setProperty("pill", "neutral")
    lig_hdr.addWidget(widget.ligand_summary_lbl)
    widget.clear_lig_btn = QPushButton("Clear", lig_card)
    widget.clear_lig_btn.setObjectName("basic_btn_clear_ligands")
    widget.clear_lig_btn.setProperty("variant", "ghost")
    lig_hdr.addWidget(widget.clear_lig_btn)
    ll.addLayout(lig_hdr)

    lig_split = QHBoxLayout()
    lig_split.setSpacing(10)

    # Inner left (5): dashed drop/browse zone + Paste SMILES toggle
    drop_col = QVBoxLayout()
    drop_col.setSpacing(6)
    widget.add_lig_btn = QPushButton("Add .sdf, .mol2, .smi or .csv\nAuto-desalted at pH 7.4", lig_card)
    widget.add_lig_btn.setObjectName("basic_btn_add_ligands")
    widget.add_lig_btn.setProperty("drop_zone", True)
    widget.add_lig_btn.setMinimumHeight(76)
    widget.add_lig_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.paste_smiles_btn = QPushButton("Paste SMILES", lig_card)
    widget.paste_smiles_btn.setObjectName("basic_btn_paste_smiles")
    widget.paste_smiles_btn.setCheckable(True)
    drop_col.addWidget(widget.add_lig_btn, 1)
    drop_col.addWidget(widget.paste_smiles_btn)
    lig_split.addLayout(drop_col, 5)

    # Inner right (7): SMILES drawer + queued ligand list
    queue_col = QVBoxLayout()
    queue_col.setSpacing(6)
    widget.smiles_drawer = QWidget(lig_card)
    sd_lay = QVBoxLayout(widget.smiles_drawer)
    sd_lay.setContentsMargins(0, 0, 0, 0)
    sd_lay.setSpacing(4)
    widget.smiles_text = QTextEdit(widget.smiles_drawer)
    widget.smiles_text.setObjectName("basic_smiles_text")
    widget.smiles_text.setProperty("mono", True)
    widget.smiles_text.setPlaceholderText("One per line: SMILES [Name]\nExample: CCO ethanol")
    widget.smiles_text.setMaximumHeight(68)
    widget.import_smiles_btn = QPushButton("Add Pasted SMILES", widget.smiles_drawer)
    widget.import_smiles_btn.setObjectName("basic_btn_import_smiles")
    widget.import_smiles_btn.setProperty("variant", "primary")
    sd_lay.addWidget(widget.smiles_text)
    sd_lay.addWidget(widget.import_smiles_btn, 0, Qt.AlignmentFlag.AlignRight)
    widget.smiles_drawer.hide()
    queue_col.addWidget(widget.smiles_drawer)

    widget.ligand_list = QListWidget(lig_card)
    widget.ligand_list.setObjectName("basic_ligand_list")
    widget.ligand_list.setMinimumHeight(80)
    widget.ligand_list.setMaximumHeight(110)
    queue_col.addWidget(widget.ligand_list, 1)
    lig_split.addLayout(queue_col, 5)

    # Inner right: Live 2D RDKit molecule thumbnail card
    widget.lig_preview_card = QFrame(lig_card)
    widget.lig_preview_card.setObjectName("basic_mol_preview_card")
    widget.lig_preview_card.setProperty("basic_mol_preview", True)
    widget.lig_preview_card.setMinimumWidth(134)
    widget.lig_preview_card.setMaximumWidth(164)
    lp_lay = QVBoxLayout(widget.lig_preview_card)
    lp_lay.setContentsMargins(6, 6, 6, 6)
    lp_lay.setSpacing(4)
    widget.basic_mol_preview_lbl = _ClickableImageLabel("2D Preview", widget.lig_preview_card)
    widget.basic_mol_preview_lbl.setObjectName("basic_mol_preview_lbl")
    widget.basic_mol_preview_lbl.setProperty("role", "step_sub")
    widget.basic_mol_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.basic_mol_preview_lbl.setMinimumHeight(76)
    widget.basic_mol_preview_lbl.setToolTip("Click to open full-size 2D viewer (zoom & save)")
    widget.basic_mol_props_lbl = QLabel("No ligand", widget.lig_preview_card)
    widget.basic_mol_props_lbl.setObjectName("basic_mol_props_lbl")
    widget.basic_mol_props_lbl.setProperty("mono", True)
    widget.basic_mol_props_lbl.setProperty("role", "step_sub")
    widget.basic_mol_props_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.basic_mol_props_lbl.setWordWrap(True)
    lp_lay.addWidget(widget.basic_mol_preview_lbl, 1)
    lp_lay.addWidget(widget.basic_mol_props_lbl)
    lig_split.addWidget(widget.lig_preview_card, 3)

    ll.addLayout(lig_split)
    left_col.addWidget(lig_card)

    # Card 3 — Binding Pocket (mini-step 3)
    pocket_card = QFrame(body)
    pocket_card.setObjectName("basic_pocket_group")
    pocket_card.setProperty("surface", "card")
    pk_lay = QVBoxLayout(pocket_card)
    pk_lay.setContentsMargins(16, 14, 16, 14)
    pk_lay.setSpacing(8)

    pk_hdr = QHBoxLayout()
    pk_hdr.setSpacing(8)
    pk_hdr.addWidget(_make_step_circle("3", pocket_card))
    pk_title = QLabel("Binding Pocket", pocket_card)
    pk_title.setProperty("role", "card_title")
    pk_hdr.addWidget(pk_title)
    pk_hdr.addStretch(1)
    widget.pocket_mode_pill = QLabel("Auto-Pocket", pocket_card)
    widget.pocket_mode_pill.setObjectName("basic_pocket_mode_pill")
    widget.pocket_mode_pill.setProperty("pill", "info")
    pk_hdr.addWidget(widget.pocket_mode_pill)
    pk_lay.addLayout(pk_hdr)

    pk_mode_row = QHBoxLayout()
    pk_mode_row.setSpacing(8)
    pk_mode_lbl = QLabel("Method:", pocket_card)
    widget.pocket_mode_combo = QComboBox(pocket_card)
    widget.pocket_mode_combo.setObjectName("basic_pocket_mode_combo")
    widget.pocket_mode_combo.addItem("Co-Crystal Ligand", "hetero")
    widget.pocket_mode_combo.addItem("Auto-Pocket Detection", "auto")
    widget.pocket_mode_combo.addItem("Center on Residues", "residue")
    widget.pocket_mode_combo.addItem("Custom Box (X, Y, Z)", "custom")
    pk_mode_row.addWidget(pk_mode_lbl)
    pk_mode_row.addWidget(widget.pocket_mode_combo, 1)
    pk_lay.addLayout(pk_mode_row)

    # Sub-panel A: Co-crystal ligand selector
    widget.pocket_hetero_panel = QFrame(pocket_card)
    widget.pocket_hetero_panel.setProperty("surface", "subtle")
    ph_lay = QVBoxLayout(widget.pocket_hetero_panel)
    ph_lay.setContentsMargins(10, 8, 10, 8)
    ph_lay.setSpacing(6)
    widget.ccd_status_lbl = QLabel("", widget.pocket_hetero_panel)
    widget.ccd_status_lbl.setObjectName("basic_ccd_status_lbl")
    widget.ccd_status_lbl.setProperty("pill", "info")
    widget.ccd_status_lbl.setWordWrap(True)
    widget.ccd_status_lbl.hide()
    ph_lay.addWidget(widget.ccd_status_lbl)
    cc_row = QHBoxLayout()
    cc_row.setSpacing(8)
    widget.cocrystal_lbl = QLabel("Co-Crystal:", widget.pocket_hetero_panel)
    widget.cocrystal_combo = QComboBox(widget.pocket_hetero_panel)
    widget.cocrystal_combo.setObjectName("basic_cocrystal_combo")
    widget.cocrystal_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    widget.cocrystal_combo.setMinimumContentsLength(22)
    widget.cocrystal_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    widget.add_cocrystal_btn = QPushButton("Add Co-Crystal to Ligands", widget.pocket_hetero_panel)
    widget.add_cocrystal_btn.setObjectName("basic_btn_add_cocrystal")
    widget.add_cocrystal_btn.setToolTip(
        "Extract the selected co-crystal ligand and add it to your ligand list for Redock Gate validation"
    )
    cc_row.addWidget(widget.cocrystal_lbl)
    cc_row.addWidget(widget.cocrystal_combo, 1)
    cc_row.addWidget(widget.add_cocrystal_btn)
    ph_lay.addLayout(cc_row)
    widget.redock_ref_cb = QCheckBox("Add selected co-crystal to ligands for Redock Gate", widget.pocket_hetero_panel)
    widget.redock_ref_cb.setObjectName("basic_chk_redock_ref")
    widget.redock_ref_cb.setChecked(False)
    ph_lay.addWidget(widget.redock_ref_cb)
    widget.pocket_hetero_panel.hide()
    pk_lay.addWidget(widget.pocket_hetero_panel)

    # Sub-panel B: Auto-pocket detection backend & rank
    widget.pocket_auto_panel = QFrame(pocket_card)
    widget.pocket_auto_panel.setProperty("surface", "subtle")
    pa_lay = QHBoxLayout(widget.pocket_auto_panel)
    pa_lay.setContentsMargins(10, 8, 10, 8)
    pa_lay.setSpacing(8)
    pa_lay.addWidget(QLabel("Detector:", widget.pocket_auto_panel))
    widget.basic_pocket_backend_combo = QComboBox(widget.pocket_auto_panel)
    widget.basic_pocket_backend_combo.setObjectName("basic_pocket_backend_combo")
    for lbl, key in (
        ("Auto (Consensus if available)", "auto"),
        ("Consensus (pyKVFinder + fpocket)", "consensus"),
        ("pyKVFinder", "pykvfinder"),
        ("fpocket", "fpocket"),
        ("P2Rank (Plugin)", "p2rank"),
        ("Built-in Cavity", "builtin"),
    ):
        widget.basic_pocket_backend_combo.addItem(lbl, key)
    pa_lay.addWidget(widget.basic_pocket_backend_combo, 1)
    widget.basic_pocket_rank_spin = QSpinBox(widget.pocket_auto_panel)
    widget.basic_pocket_rank_spin.setObjectName("basic_pocket_rank_spin")
    widget.basic_pocket_rank_spin.setRange(1, 10)
    widget.basic_pocket_rank_spin.setPrefix("Pocket #")
    pa_lay.addWidget(widget.basic_pocket_rank_spin)
    pk_lay.addWidget(widget.pocket_auto_panel)

    # Sub-panel C: Center on residues
    widget.pocket_residue_panel = QFrame(pocket_card)
    widget.pocket_residue_panel.setProperty("surface", "subtle")
    pr_lay = QHBoxLayout(widget.pocket_residue_panel)
    pr_lay.setContentsMargins(10, 8, 10, 8)
    pr_lay.setSpacing(8)
    pr_lay.addWidget(QLabel("Residues:", widget.pocket_residue_panel))
    widget.basic_residue_edit = QLineEdit(widget.pocket_residue_panel)
    widget.basic_residue_edit.setObjectName("basic_residue_edit")
    widget.basic_residue_edit.setPlaceholderText("e.g. A:MET:793;A:ASP:855")
    pr_lay.addWidget(widget.basic_residue_edit, 1)
    widget.basic_res_size_spin = QDoubleSpinBox(widget.pocket_residue_panel)
    widget.basic_res_size_spin.setObjectName("basic_res_size_spin")
    widget.basic_res_size_spin.setRange(8.0, 60.0)
    widget.basic_res_size_spin.setValue(float(widget._config.box.default_box_size))
    widget.basic_res_size_spin.setSuffix(" Å")
    pr_lay.addWidget(widget.basic_res_size_spin)
    widget.pocket_residue_panel.hide()
    pk_lay.addWidget(widget.pocket_residue_panel)

    # Sub-panel D: Custom Box center/size
    widget.pocket_custom_panel = QFrame(pocket_card)
    widget.pocket_custom_panel.setProperty("surface", "subtle")
    pcu_lay = QVBoxLayout(widget.pocket_custom_panel)
    pcu_lay.setContentsMargins(10, 8, 10, 8)
    pcu_lay.setSpacing(6)
    c_row = QHBoxLayout()
    c_row.addWidget(QLabel("Center:", widget.pocket_custom_panel))
    for attr, prefix in (("basic_cx_spin", "X "), ("basic_cy_spin", "Y "), ("basic_cz_spin", "Z ")):
        sp = QDoubleSpinBox(widget.pocket_custom_panel)
        sp.setObjectName(attr)
        sp.setRange(-9999.0, 9999.0)
        sp.setDecimals(2)
        sp.setPrefix(prefix)
        setattr(widget, attr, sp)
        c_row.addWidget(sp, 1)
    s_row = QHBoxLayout()
    s_row.addWidget(QLabel("Size (Å):", widget.pocket_custom_panel))
    for attr, prefix in (("basic_sx_spin", "X "), ("basic_sy_spin", "Y "), ("basic_sz_spin", "Z ")):
        sp = QDoubleSpinBox(widget.pocket_custom_panel)
        sp.setObjectName(attr)
        sp.setRange(8.0, 120.0)
        sp.setDecimals(1)
        sp.setValue(float(widget._config.box.default_box_size))
        sp.setPrefix(prefix)
        setattr(widget, attr, sp)
        s_row.addWidget(sp, 1)
    pcu_lay.addLayout(c_row)
    pcu_lay.addLayout(s_row)
    widget.pocket_custom_panel.hide()
    pk_lay.addWidget(widget.pocket_custom_panel)

    widget.pocket_summary_lbl = QLabel("Default Pocket: Auto-Pocket fallback ready.", pocket_card)
    widget.pocket_summary_lbl.setObjectName("basic_pocket_summary")
    widget.pocket_summary_lbl.setWordWrap(True)
    widget.pocket_summary_lbl.setProperty("role", "muted")
    pk_lay.addWidget(widget.pocket_summary_lbl)
    left_col.addWidget(pocket_card)

    # Card 4 — Docking Preset
    preset_card = QFrame(body)
    preset_card.setObjectName("basic_preset_group")
    preset_card.setProperty("surface", "card")
    pc_lay = QVBoxLayout(preset_card)
    pc_lay.setContentsMargins(16, 14, 16, 14)
    pc_lay.setSpacing(10)

    p_hdr = QHBoxLayout()
    p_hdr.setSpacing(8)
    p_hdr.addWidget(_make_step_circle("4", preset_card))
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
    widget.preset_btns = {}
    widget.preset_title_lbls = {}
    widget.preset_desc_lbls = {}
    widget.preset_badge_lbls = {}
    widget._preset_icon_lbls = {}
    for pid in ("quick_screen", "balanced", "protocol_validated"):
        meta = AUTOPILOT_PRESETS[pid]
        btn = _PresetCardButton(preset_card)
        btn.setObjectName(f"basic_preset_{pid}")
        btn.setToolTip(str(_PRESET_TOOLTIPS.get(pid) or meta.get("subtitle") or ""))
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
        btn.clicked.connect(lambda _c=False, k=pid: widget._select_preset(k))
        widget.preset_btns[pid] = btn
        widget.preset_title_lbls[pid] = t_lbl
        widget.preset_desc_lbls[pid] = d_lbl
        widget.preset_badge_lbls[pid] = badge
        widget._preset_icon_lbls[pid] = p_ic_lbl
        p_lay.addWidget(btn, 1)
    pc_lay.addLayout(p_lay)
    left_col.addWidget(preset_card)
    left_col.addStretch(1)

    # Right column (5): Auditable Run Summary
    summary_card = QFrame(body)
    summary_card.setObjectName("basic_plan_group")
    summary_card.setProperty("surface", "card")
    summary_card.setMinimumWidth(340)
    sl = QVBoxLayout(summary_card)
    sl.setContentsMargins(18, 16, 18, 16)
    sl.setSpacing(8)

    s_hdr = QHBoxLayout()
    s_title = QLabel("Auditable Run Summary", summary_card)
    s_title.setProperty("role", "card_title")
    widget.summary_preset_pill = QLabel("Balanced", summary_card)
    widget.summary_preset_pill.setProperty("pill", "info")
    s_hdr.addWidget(s_title, 1)
    s_hdr.addWidget(widget.summary_preset_pill)
    sl.addLayout(s_hdr)

    # Compact 3-pill readiness strip
    ready_row = QHBoxLayout()
    ready_row.setSpacing(6)
    widget.ready_rec_pill = QLabel("Receptor", summary_card)
    widget.ready_rec_pill.setProperty("pill", "readiness_pending")
    widget.ready_poc_pill = QLabel("Pocket", summary_card)
    widget.ready_poc_pill.setProperty("pill", "readiness_pending")
    widget.ready_lig_pill = QLabel("Ligands", summary_card)
    widget.ready_lig_pill.setProperty("pill", "readiness_pending")
    for rp in (widget.ready_rec_pill, widget.ready_poc_pill, widget.ready_lig_pill):
        ready_row.addWidget(rp)
    ready_row.addStretch(1)
    sl.addLayout(ready_row)

    r_rec, widget.sum_receptor_lbl = _make_summary_row("Receptor", "Not loaded", summary_card)
    r_poc, widget.sum_pocket_lbl = _make_summary_row("Search Pocket", "Auto-Pocket fallback", summary_card)
    r_lig, widget.sum_ligands_lbl = _make_summary_row("Ligands", "0 queued", summary_card)
    r_eng, widget.sum_engines_lbl = _make_summary_row("Engines", "Vina + Smina", summary_card)
    r_rule, widget.sum_rule_lbl = _make_summary_row(
        "Pose Agreement Rule",
        "RMSD ≤ 2.0 Å = High Pose Agreement",
        summary_card,
    )
    for row_w in (r_rec, r_poc, r_lig, r_eng, r_rule):
        sl.addWidget(row_w)

    plan_hdr = QLabel("Execution Plan Details", summary_card)
    plan_hdr.setProperty("role", "summary_key")
    sl.addWidget(plan_hdr)

    widget.plan_preview = QTextEdit(summary_card)
    widget.plan_preview.setObjectName("basic_plan_preview")
    widget.plan_preview.setProperty("mono", True)
    widget.plan_preview.setReadOnly(True)
    widget.plan_preview.setMinimumHeight(110)
    sl.addWidget(widget.plan_preview, 1)

    widget.go_run_btn = QPushButton("Run Docking", summary_card)
    widget.go_run_btn.setObjectName("basic_btn_go_run")
    widget.go_run_btn.setProperty("variant", "primary")
    widget.go_run_btn.setMinimumHeight(40)
    widget.go_run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    sl.addWidget(widget.go_run_btn)

    outer.addLayout(left_col, 7)
    outer.addWidget(summary_card, 5)

    # Wire setup signals
    widget.browse_rec_btn.clicked.connect(widget._browse_receptor)
    widget.fetch_rec_btn.clicked.connect(widget._emit_fetch_receptor)
    widget.pdb_fetch_edit.returnPressed.connect(widget._emit_fetch_receptor)
    widget.cocrystal_combo.currentIndexChanged.connect(widget._on_cocrystal_combo_changed)
    widget.pocket_mode_combo.currentIndexChanged.connect(widget._on_pocket_mode_changed)
    widget.basic_pocket_backend_combo.currentIndexChanged.connect(widget._emit_pocket_config_changed)
    widget.basic_pocket_rank_spin.valueChanged.connect(widget._emit_pocket_config_changed)
    widget.basic_residue_edit.editingFinished.connect(widget._emit_pocket_config_changed)
    widget.basic_res_size_spin.valueChanged.connect(widget._emit_pocket_config_changed)
    for sp in (
        widget.basic_cx_spin,
        widget.basic_cy_spin,
        widget.basic_cz_spin,
        widget.basic_sx_spin,
        widget.basic_sy_spin,
        widget.basic_sz_spin,
    ):
        sp.valueChanged.connect(widget._emit_pocket_config_changed)
    widget.add_cocrystal_btn.clicked.connect(widget._emit_add_cocrystal)
    widget.redock_ref_cb.toggled.connect(widget.redock_ref_toggled.emit)
    widget.add_lig_btn.clicked.connect(widget._browse_ligands)
    widget.paste_smiles_btn.toggled.connect(widget.smiles_drawer.setVisible)
    widget.import_smiles_btn.clicked.connect(widget._emit_smiles_import)
    widget.clear_lig_btn.clicked.connect(widget.ligands_cleared.emit)
    widget.ligand_list.currentRowChanged.connect(widget._on_ligand_row_changed)
    widget.basic_mol_preview_lbl.clicked.connect(widget.open_ligand_2d_viewer)
    widget.go_run_btn.clicked.connect(widget._start_run_from_setup)

    scroll.setWidget(body)
    return scroll


def build_run_screen(widget: BasicAutopilotWidget) -> QWidget:
    """Build Screen 2 (Live Run & Read-Only Summary) of the Basic Autopilot flow."""
    scroll = QScrollArea(widget.screen_stack)
    scroll.setObjectName("basic_screen_run")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.viewport().setObjectName("scroll_viewport")

    page = QWidget(scroll)
    page.setObjectName("scroll_body")
    widget._run_page = page
    widget.run_backdrop = ChemistryBackdropWidget(page, object_name="basic_run_backdrop")
    widget.run_backdrop.lower()
    page.installEventFilter(widget)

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
    widget.run_spinner = MolecularSpinnerWidget(card, size=22)
    widget.run_spinner.hide()
    title_row.addWidget(widget.run_spinner)
    title = QLabel("Running Autopilot Pipeline", card)
    title.setProperty("role", "page_title")
    title_row.addWidget(title, 1)
    widget.elapsed_lbl = QLabel("00:00", card)
    widget.elapsed_lbl.setObjectName("basic_run_elapsed")
    widget.elapsed_lbl.setProperty("pill", "param_chip")
    title_row.addWidget(widget.elapsed_lbl)
    widget.run_subtitle_lbl = QLabel(
        "CarbonDock executes preparation, pocket resolution, docking, 5-layer Pose Audit, and interaction profiling in one tracked run.",
        card,
    )
    widget.run_subtitle_lbl.setProperty("role", "muted")
    widget.run_subtitle_lbl.setWordWrap(True)
    lay.addLayout(title_row)
    lay.addWidget(widget.run_subtitle_lbl)

    stage_box = QFrame(card)
    stage_box.setProperty("surface", "subtle")
    sb_lay = QVBoxLayout(stage_box)
    sb_lay.setContentsMargins(14, 12, 14, 12)
    sb_lay.setSpacing(6)

    widget.stage_rows = []
    widget.stage_icon_lbls = []
    widget.stage_labels = []
    widget.stage_badges = []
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
        widget.stage_rows.append(row_f)
        widget.stage_icon_lbls.append((s_ic, ic_name))
        widget.stage_labels.append(lbl)
        widget.stage_badges.append(badge)

    widget.run_progress = QProgressBar(stage_box)
    widget.run_progress.setObjectName("basic_run_progress")
    widget.run_progress.setRange(0, 100)
    widget.run_progress.setValue(0)
    sb_lay.addWidget(widget.run_progress)

    widget.run_status_lbl = QLabel("Ready to run.", stage_box)
    widget.run_status_lbl.setObjectName("basic_run_status_lbl")
    widget.run_status_lbl.setProperty("role", "muted")
    widget.run_status_lbl.setWordWrap(True)
    sb_lay.addWidget(widget.run_status_lbl)
    lay.addWidget(stage_box)
    lay.addStretch(1)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    widget.run_autopilot_btn = QPushButton("Run Autopilot", card)
    widget.run_autopilot_btn.setObjectName("basic_btn_run_autopilot")
    widget.run_autopilot_btn.setProperty("variant", "primary")
    widget.run_autopilot_btn.setMinimumHeight(36)
    widget.cancel_btn = QPushButton("Cancel", card)
    widget.cancel_btn.setObjectName("basic_btn_cancel")
    widget.cancel_btn.setProperty("variant", "danger")
    widget.cancel_btn.setEnabled(False)
    widget.view_results_btn = QPushButton("View Results && Evidence", card)
    widget.view_results_btn.setObjectName("basic_btn_view_results")
    widget.view_results_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    widget.view_results_btn.setEnabled(False)
    btn_row.addWidget(widget.run_autopilot_btn)
    btn_row.addWidget(widget.cancel_btn)
    btn_row.addStretch(1)
    btn_row.addWidget(widget.view_results_btn)
    lay.addLayout(btn_row)

    # Right column (5): Organized Read-Only Run Summary (NO Run Docking button!)
    widget.run_summary_card = QFrame(page)
    widget.run_summary_card.setObjectName("basic_run_summary_card")
    widget.run_summary_card.setProperty("surface", "card")
    widget.run_summary_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    rsl = QVBoxLayout(widget.run_summary_card)
    rsl.setContentsMargins(18, 16, 18, 16)
    rsl.setSpacing(8)

    rs_hdr = QHBoxLayout()
    rs_title = QLabel("Run Summary", widget.run_summary_card)
    rs_title.setProperty("role", "card_title")
    widget.run_summary_preset_pill = QLabel("Balanced", widget.run_summary_card)
    widget.run_summary_preset_pill.setProperty("pill", "info")
    rs_hdr.addWidget(rs_title, 1)
    rs_hdr.addWidget(widget.run_summary_preset_pill)
    rsl.addLayout(rs_hdr)

    r_ready_row = QHBoxLayout()
    r_ready_row.setSpacing(6)
    widget.run_ready_rec_pill = QLabel("Receptor", widget.run_summary_card)
    widget.run_ready_rec_pill.setProperty("pill", "readiness_pending")
    widget.run_ready_poc_pill = QLabel("Pocket", widget.run_summary_card)
    widget.run_ready_poc_pill.setProperty("pill", "readiness_pending")
    widget.run_ready_lig_pill = QLabel("Ligands", widget.run_summary_card)
    widget.run_ready_lig_pill.setProperty("pill", "readiness_pending")
    for rp in (widget.run_ready_rec_pill, widget.run_ready_poc_pill, widget.run_ready_lig_pill):
        r_ready_row.addWidget(rp)
    r_ready_row.addStretch(1)
    rsl.addLayout(r_ready_row)

    rr_rec, widget.run_sum_receptor_lbl = _make_summary_row("Receptor", "Not loaded", widget.run_summary_card)
    rr_poc, widget.run_sum_pocket_lbl = _make_summary_row("Search Pocket", "Auto-Pocket fallback", widget.run_summary_card)
    rr_lig, widget.run_sum_ligands_lbl = _make_summary_row("Ligands", "0 queued", widget.run_summary_card)
    rr_eng, widget.run_sum_engines_lbl = _make_summary_row("Engines", "Vina + Smina", widget.run_summary_card)
    rr_rule, widget.run_sum_rule_lbl = _make_summary_row(
        "Pose Agreement Rule",
        "RMSD ≤ 2.0 Å = High Pose Agreement",
        widget.run_summary_card,
    )
    for row_w in (rr_rec, rr_poc, rr_lig, rr_eng, rr_rule):
        rsl.addWidget(row_w)

    r_plan_hdr = QLabel("Execution Plan Details", widget.run_summary_card)
    r_plan_hdr.setProperty("role", "summary_key")
    rsl.addWidget(r_plan_hdr)

    widget.run_plan_preview = QTextEdit(widget.run_summary_card)
    widget.run_plan_preview.setObjectName("basic_run_plan_preview")
    widget.run_plan_preview.setProperty("mono", True)
    widget.run_plan_preview.setReadOnly(True)
    widget.run_plan_preview.setMinimumHeight(130)
    rsl.addWidget(widget.run_plan_preview, 1)

    cols_row.addWidget(card, 7)
    cols_row.addWidget(widget.run_summary_card, 5)
    outer.addLayout(cols_row)
    outer.addStretch(1)

    widget.run_autopilot_btn.clicked.connect(lambda: widget.run_autopilot_requested.emit(widget._selected_preset))
    widget.cancel_btn.clicked.connect(widget.cancel_requested.emit)
    widget.view_results_btn.clicked.connect(lambda: widget.go_to_screen(2))
    scroll.setWidget(page)
    return scroll
