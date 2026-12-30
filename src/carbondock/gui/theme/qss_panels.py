"""Autopilot, evidence, SAR, exports, inspector, and loading overlay QSS rules."""

from __future__ import annotations


def build_panels_qss(p: dict[str, str], ctx: dict[str, str]) -> str:
    """Return QSS rules for specialized workbench and autopilot panels."""
    resolved = ctx["resolved"]
    return f"""/* Pass 3D — Basic Autopilot, Evidence Profile, SAR & Exports */
QFrame[basic_nav="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QLabel[step_circle="true"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border: none;
    border-radius: 11px;
    font-size: 8.5pt;
    font-weight: 700;
}}

QFrame[drop_zone="true"] {{
    background-color: {p['subtle_bg']};
    border: 1.5px dashed {p['border']};
    border-radius: 8px;
}}

QFrame[drop_zone="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['primary_tint']};
}}

QPushButton[drop_zone="true"] {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1.5px dashed {p['border']};
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 8.8pt;
    font-weight: 600;
}}

QPushButton[drop_zone="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
}}

QFrame[summary_row="true"] {{
    background-color: transparent;
    border: none;
    border-bottom: 1px solid {p['border_soft']};
}}

QLabel[role="summary_key"] {{
    color: {p['muted']};
    font-size: 8.6pt;
    font-weight: 500;
}}

QLabel[role="summary_val"] {{
    color: {p['text']};
    font-size: 8.8pt;
    font-weight: 600;
}}

QPushButton[preset_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    text-align: left;
    padding: 0px;
}}

QPushButton[preset_card="true"]:hover {{
    border: 1.5px solid {p['primary_hover']};
    background-color: {p['subtle_bg']};
}}

QPushButton[preset_card="true"]:checked {{
    background-color: {p['primary_tint']};
    border: 2px solid {p['primary']};
    border-radius: 8px;
}}

QLabel[role="preset_title"] {{
    font-size: 10pt;
    font-weight: 700;
    color: {p['text']};
    background-color: transparent;
}}

QLabel[role="preset_desc"] {{
    font-size: 8.4pt;
    color: {p['muted']};
    background-color: transparent;
}}

QLabel[role="stage_title"] {{
    font-size: 9.8pt;
    font-weight: 600;
    color: {p['text']};
}}

QFrame[evidence_card="consistent"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['success']};
    border-radius: 6px;
}}

QFrame[evidence_card="review"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['warning']};
    border-radius: 6px;
}}

QFrame[evidence_card="failed"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['danger']};
    border-radius: 6px;
}}

QFrame[evidence_card="not_available"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-left: 3px solid {p['muted']};
    border-radius: 6px;
}}

QFrame[evidence_card] QLabel {{
    border: none;
    background-color: transparent;
}}

QLabel[role="evidence_heading"] {{
    font-size: 10.5pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="dim_title"] {{
    font-size: 9.3pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="dim_summary"] {{
    font-size: 8.8pt;
    color: {p['text']};
}}

QLabel[role="dim_details"] {{
    font-size: 8.1pt;
    color: {p['muted']};
}}

QLabel[role="disclaimer"] {{
    font-size: 7.8pt;
    font-style: italic;
    color: {p['muted']};
}}

QFrame[artifact_row="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 7px;
}}

QFrame[artifact_row="true"]:hover {{
    border-color: {p['primary']};
}}

QFrame[artifact_row="selected"] {{
    background-color: {p['primary_tint']};
    border: 1.5px solid {p['primary']};
    border-radius: 7px;
}}

QFrame[artifact_row] QLabel {{
    border: none;
    background-color: transparent;
}}

QLabel[role="artifact_title"] {{
    font-size: 9.5pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="artifact_desc"] {{
    font-size: 8.3pt;
    color: {p['muted']};
}}

QLabel[role="dev_metric_lbl"] {{
    font-size: 8.3pt;
    font-weight: 500;
    color: {p['muted']};
}}

QLabel[role="dev_metric_val"] {{
    font-size: 8.6pt;
    font-weight: 700;
    color: {p['text']};
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
}}

QLabel[role="dev_metric_ok"] {{
    font-size: 8.5pt;
    font-weight: 700;
    color: {p['success']};
}}

QLabel[role="dev_metric_warn"] {{
    font-size: 8.5pt;
    font-weight: 700;
    color: {p['warning']};
}}

QTableWidget#admet_table,
QTableWidget#admet_params_table,
QTableWidget#sar_ifp_table,
QTableWidget#sar_admet_table,
QTableWidget#sar_pareto_table,
QTableWidget#sar_cliffs_table,
QTableWidget#sar_rgroup_table,
QTableWidget#sar_assays_table {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    gridline-color: {p['border_soft']};
    font-size: 8.3pt;
}}

QTableWidget#admet_table::item,
QTableWidget#admet_params_table::item,
QTableWidget#sar_ifp_table::item,
QTableWidget#sar_admet_table::item,
QTableWidget#sar_pareto_table::item,
QTableWidget#sar_cliffs_table::item,
QTableWidget#sar_rgroup_table::item,
QTableWidget#sar_assays_table::item {{
    padding: 3px 6px;
}}

QTextEdit#exports_methods_preview, QTextEdit#exports_citations_preview {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 8.8pt;
}}

QTextEdit#basic_plan_preview {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 8.2pt;
}}

/* Pass 3E — Zero-Inline-QSS Completion Tokens */
QPushButton[step_settings_toggle="true"] {{
    font-weight: 600;
    font-size: 9pt;
    text-align: left;
    padding: 3px 6px;
}}

QLabel[mol_canvas="dark"] {{
    background-color: #0F172A;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px;
}}

QLabel[mol_canvas="light"] {{
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 8px;
}}

/* GUI Tweaks — Lobby Backdrop, Mode Icon Badges, Header Tools & Icon-Only 3D Toolbar */
QScrollArea[lobby_scroll="true"],
QScrollArea[lobby_scroll="true"] > QWidget,
QScrollArea[lobby_scroll="true"] > QWidget > QWidget,
QWidget[lobby_transparent="true"] {{
    background-color: transparent;
    border: none;
}}

QFrame[mode_icon_box="active"] {{
    background-color: {p['primary']};
    border: 1px solid {p['primary']};
    border-radius: 8px;
}}

QFrame[mode_icon_box="inactive"] {{
    background-color: {p['surface_container']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[lobby_info_card="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 8px;
}}

QPushButton[header_tools="true"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 8.2pt;
    font-weight: 600;
}}

QPushButton[header_tools="true"]:hover {{
    background-color: {p['primary_tint']};
    border-color: {p['primary']};
    color: {p['selection_fg']};
}}

QPushButton[header_tools="true"]::menu-indicator {{
    image: none;
    width: 0px;
}}

QPushButton[viewer3d_icon="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 3px;
}}

QPushButton[viewer3d_icon="true"]:hover {{
    background-color: {p['surface_container']};
    border-color: {p['primary']};
}}

QPushButton[viewer3d_icon="true"]:checked {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
}}

QFrame[viewer3d_sep="true"] {{
    background-color: {p['border']};
    border: none;
    max-width: 1px;
    min-width: 1px;
}}

QListWidget#settings_sidebar {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 6px;
    outline: 0;
}}

QListWidget#settings_sidebar::item {{
    padding: 8px 10px;
    margin: 2px 0px;
    border-radius: 6px;
    color: {p['text']};
    font-weight: 500;
}}

QListWidget#settings_sidebar::item:hover:!selected {{
    background-color: {p['subtle_bg']};
}}

QListWidget#settings_sidebar::item:selected {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    font-weight: 600;
}}

/* Final UI Polish — Pose Chips, Inspector Controls, Results Cards & Stop Anim */
QPushButton[pose_chip="true"] {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 12px;
    padding: 2px 10px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 500;
}}

QPushButton[pose_chip="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['subtle_bg']};
}}

QPushButton[pose_chip="true"]:checked {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    border: 1.5px solid {p['primary']};
    font-weight: 600;
}}

QPushButton[inspector_ctrl="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px;
}}

QPushButton[inspector_ctrl="true"]:hover {{
    background-color: {p['surface_container_high']};
    border-color: {p['border']};
}}

QPushButton[inspector_ctrl="true"]::menu-indicator {{
    image: none;
    width: 0px;
}}

QPushButton[inspector_3d_ctrl="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px;
}}

QPushButton[inspector_3d_ctrl="true"]:hover {{
    background-color: #2A323A;
    border-color: #46505A;
}}

QPushButton[inspector_3d_ctrl="true"]::menu-indicator {{
    image: none;
    width: 0px;
}}

QFrame[results_card_hdr="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-bottom: 1px solid {p['border_soft']};
}}

QFrame[pose_chip_bar="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 7px;
}}

QFrame[inspector_restore_bar="true"] {{
    background-color: {p['surface_container']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QPushButton[anim_stop="true"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 7.6pt;
    font-weight: 600;
}}

QPushButton[anim_stop="true"]:hover {{
    color: {p['danger']};
    border-color: {p['danger']};
    background-color: {p['danger_bg']};
}}

/* Loading Overlay (non-blocking centered molecular spinner card) */
QFrame[loading_overlay="true"] {{
    background-color: {'rgba(15, 20, 25, 130)' if resolved == 'dark' else 'rgba(244, 247, 250, 175)'};
    border: none;
}}

QFrame[loading_overlay_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1.5px solid {p['primary']};
    border-radius: 12px;
}}

QLabel[role="loading_msg"] {{
    color: {p['text']};
    font-size: 10.5pt;
    font-weight: 700;
    background-color: transparent;
}}

QLabel[role="loading_detail"] {{
    color: {p['muted']};
    font-size: 8.5pt;
    background-color: transparent;
}}

/* Basic Autopilot Visual Enhancements */
QFrame[autopilot_banner="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}

QFrame[autopilot_icon_badge="ready"] {{
    background-color: {p['success_bg']};
    border: 1px solid {p['success']};
    border-radius: 8px;
}}

QFrame[autopilot_icon_badge="pending"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[autopilot_icon_badge="accent"] {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
    border-radius: 8px;
}}

QFrame[basic_mol_preview="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QLabel[pill="param_chip"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border_soft']};
    border-radius: 4px;
    padding: 1px 6px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 7.4pt;
    font-weight: 600;
}}

QLabel[pill="readiness_ok"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border: 1px solid {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 600;
}}

QLabel[pill="readiness_pending"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 500;
}}

QFrame[basic_stage_row="running"] {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
    border-radius: 6px;
}}

QFrame[basic_stage_row="idle"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
}}

QLabel[role="basic_meta_chip"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border_soft']};
    border-radius: 5px;
    padding: 2px 7px;
    font-size: 7.8pt;
    font-weight: 500;
}}

/* Unified Image & SVG Lightbox Viewer + Clickable Chart Cards */
QFrame[clickable_chart_card="true"]:hover {{
    border-color: {p['primary']};
}}

QFrame[image_viewer_bar="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QScrollArea#image_viewer_scroll {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QScrollArea#image_viewer_scroll > QWidget > QWidget {{
    background-color: {p['subtle_bg']};
}}

QLabel[role="zoom_pill"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 2px 8px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8.2pt;
    font-weight: 600;
}}
"""
