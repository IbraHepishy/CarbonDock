"""8-Step guided shell and semantic surface QSS rules for CarbonDock."""

from __future__ import annotations


def build_shell_qss(p: dict[str, str], ctx: dict[str, str]) -> str:
    """Return QSS rules for the header, stepper, lobby, and shared semantic controls."""
    resolved = ctx["resolved"]
    return f"""/* 8-Step Guided Shell */
QFrame[top_header="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[stepper_rail="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[step_footer="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QPushButton[step_item="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-bottom: 2px solid transparent;
    border-radius: 5px;
    padding: 3px 8px;
    font-size: 8.3pt;
    font-weight: 500;
    color: {p['muted']};
}}

QPushButton[step_item="true"]:hover {{
    background-color: {p['surface_container']};
    color: {p['text']};
}}

QPushButton[step_active="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-bottom: 2.5px solid {p['primary']};
    border-radius: 5px;
    padding: 3px 9px;
    font-size: 8.3pt;
    font-weight: 600;
    color: {p['primary']};
}}

QLabel[role="step_chevron"] {{
    color: {p['outline']};
    font-size: 11pt;
    font-weight: 400;
    background-color: transparent;
    padding: 0px 1px;
}}

QLabel[role="step_num"] {{
    color: {p['muted']};
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 7.8pt;
    font-weight: 600;
    background-color: transparent;
}}

QLabel[step_dot="pending"] {{
    background-color: {p['border']};
    border-radius: 4px;
}}

QLabel[step_dot="done"] {{
    background-color: {p['success']};
    border-radius: 4px;
}}

QLabel[step_dot="warning"] {{
    background-color: {p['warning']};
    border-radius: 4px;
}}

QLabel[step_dot="error"] {{
    background-color: {p['danger']};
    border-radius: 4px;
}}

QLabel[step_dot="running"], QLabel[step_dot="active"] {{
    background-color: {p['primary']};
    border-radius: 4px;
}}

QLabel[dot="success"] {{
    background-color: {p['success']};
    border-radius: 4px;
}}

QLabel[role="header_divider"] {{
    color: {p['border']};
    padding: 0px 2px;
    font-weight: 400;
}}

QPushButton[header_btn="ghost"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[header_btn="ghost"]:hover {{
    background-color: {p['surface_container']};
    color: {p['text']};
}}

QPushButton[header_btn="bordered"] {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 4px 9px;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[header_btn="bordered"]:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['primary']};
}}

QFrame[pill_frame="engine_ready"] {{
    background-color: {p['surface_container']};
    border: none;
    border-radius: 10px;
}}

QLabel[pill="engine_ready"] {{
    color: {p['muted']};
    background-color: transparent;
    border: none;
    font-size: 8pt;
    font-weight: 500;
}}

QLabel[pill="pdb_chip"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: none;
    border-radius: 3px;
    padding: 2px 6px;
    font-size: 8pt;
    font-weight: 500;
}}

QFrame[step_settings="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[engine_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}

QFrame[engine_card_selected="true"] {{
    background-color: {p['surface_bg']};
    border: 2px solid {p['primary']};
    border-radius: 9px;
}}

QFrame[log_bar="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QFrame[log_drawer="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-top: 2px solid {p['primary']};
}}

QFrame[log_toolbar="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[log_sources_bar="true"] {{
    background-color: {p['surface_bg']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QTextEdit#log_text_edit {{
    background-color: {p['viewport_bg']};
    color: {p['viewport_fg']};
    border: none;
    padding: 6px 12px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8.8pt;
    selection-background-color: {p['primary']};
    selection-color: {p['primary_text']};
}}

QLabel[pill="project"], QLabel[pill="info"] {{
    background-color: {p['info_bg']};
    color: {p['info']};
    border: 1px solid {p['info']};
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QLabel[pill="consensus"] {{
    background-color: {p['selection_bg']};
    color: {p['primary']};
    border: 1px solid {p['primary']};
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 8.5pt;
    font-weight: 700;
}}

QLabel[pill="ok"], QLabel[pill="high_conf"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border: 1px solid {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[pill="warn"], QPushButton[pill="warn"] {{
    background-color: {p['warning_bg']};
    color: {p['warning']};
    border: 1px solid {p['warning']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[pill="err"], QPushButton[pill="err"] {{
    background-color: {p['danger_bg']};
    color: {p['danger']};
    border: 1px solid {p['danger']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[pill="neutral"] {{
    background-color: {p['subtle_bg']};
    color: {p['muted']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QLabel[badge="step_num"] {{
    background-color: {p['header_bg']};
    color: {p['text']};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_active"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_done"] {{
    background-color: {p['success']};
    color: {"#042622" if resolved == "dark" else "#FFFFFF"};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_warn"] {{
    background-color: {p['warning']};
    color: {"#2B1B00" if resolved == "dark" else "#FFFFFF"};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QLabel[badge="step_num_err"] {{
    background-color: {p['danger']};
    color: {"#690005" if resolved == "dark" else "#FFFFFF"};
    border-radius: 11px;
    font-size: 8pt;
    font-weight: 700;
}}

QFrame[health_banner="true"] {{
    background-color: {p['warning_bg']};
    border: 1px solid {p['warning']};
    border-radius: 7px;
}}

QFrame[health_ok="true"] {{
    background-color: {p['success_bg']};
    border: 1px solid {p['success']};
    border-radius: 7px;
}}

QFrame[smiles_drawer="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['primary']};
    border-radius: 8px;
}}

QLabel[role="page_title"] {{
    font-size: 13pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="kpi_value"] {{
    font-size: 15pt;
    font-weight: 700;
    color: {p['text']};
}}

QCheckBox[role="engine_title"] {{
    font-size: 10.5pt;
    font-weight: 700;
}}

QLabel[role="health_icon"] {{
    font-weight: 800;
    font-size: 11pt;
}}

QLabel[role="kpi_label"] {{
    font-size: 8.2pt;
    font-weight: 600;
    color: {p['muted']};
}}

QLabel[status="ok"] {{
    color: {p['success']};
    font-weight: 600;
}}

QLabel[status="err"] {{
    color: {p['danger']};
    font-weight: 600;
}}

/* Pass 3 Precision Instrument Semantic Surfaces & Controls */
QFrame[surface="card"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[surface="subtle"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 8px;
}}

QFrame[surface="footer_strip"] {{
    background-color: {p['surface_container']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QFrame[inspector_header="true"] {{
    background-color: {p['surface_container']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame[inspector_panel="true"] {{
    background-color: {p['window_bg']};
    border: none;
    border-left: 1px solid {p['border']};
}}

QFrame[inspector_3d_header="true"] {{
    background-color: {p['viewport_elevated']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QLabel[role="inspector_3d_title"] {{
    color: {p['viewport_fg']};
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[inspector_tab="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 3px 9px;
    font-size: 8.2pt;
    font-weight: 500;
}}

QPushButton[inspector_tab="true"]:hover {{
    color: {p['text']};
    background-color: {p['surface_container']};
}}

QPushButton[inspector_tab="true"]:checked {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    border: 1px solid {p['primary']};
    font-weight: 600;
}}

QPushButton[mode_segment="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 2px 11px;
    font-size: 8.5pt;
    font-weight: 500;
}}

QPushButton[mode_segment="true"]:hover {{
    color: {p['text']};
    background-color: {p['surface_container_high']};
    border-radius: 6px;
}}

QPushButton[mode_segment="true"]:checked {{
    background-color: {p['primary_tint']};
    color: {p['selection_fg']};
    border: 1px solid {p['primary']};
    border-radius: 6px;
    font-weight: 600;
}}

QPushButton[mode_card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    text-align: left;
    padding: 0px;
}}

QPushButton[mode_card="true"]:hover {{
    border-color: {p['primary']};
    background-color: {p['subtle_bg']};
}}

QPushButton[mode_card="true"]:checked {{
    background-color: {p['primary_tint']};
    border: 2px solid {p['primary']};
    border-radius: 8px;
}}

QLabel[role="mode_card_title"] {{
    font-size: 10.5pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="mode_card_desc"] {{
    font-size: 8.8pt;
    color: {p['muted']};
}}

QLabel[pill="mode_tag"] {{
    background-color: {p['surface_container']};
    color: {p['muted']};
    border: none;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 600;
}}

QLabel[pill="mode_tag_active"] {{
    background-color: {p['surface_bg']};
    color: {p['selection_fg']};
    border: none;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 7.8pt;
    font-weight: 600;
}}

QLabel[role="lobby_section_h1"] {{
    font-size: 12pt;
    font-weight: 600;
    color: {p['text']};
}}

QFrame[filter_group="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 5px;
}}

QPushButton[filter_chip="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 3px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[filter_chip="true"]:hover {{
    color: {p['text']};
}}

QPushButton[filter_chip="true"]:checked {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border_soft']};
}}

QTableWidget#lobby_recent_table {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    border: none;
    border-top: 1px solid {p['border']};
    gridline-color: {p['border_soft']};
    selection-background-color: {p['primary_tint']};
    selection-color: {p['text']};
}}

QTableWidget#lobby_recent_table::item {{
    padding: 6px 8px;
}}

QFrame[loading_banner="true"] {{
    background-color: {p['primary_tint']};
    border: 1px solid {p['primary']};
    border-radius: 6px;
}}

QFrame[tutorial_icon_box="true"] {{
    background-color: {p['primary_tint']};
    border: none;
    border-radius: 5px;
}}

QFrame[card_footer="true"] {{
    background-color: {p['subtle_bg']};
    border: none;
    border-top: 1px solid {p['border_soft']};
}}

QPushButton[log_chip="true"] {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px dashed {p['border']};
    border-radius: 11px;
    padding: 2px 9px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[log_chip="true"]:hover {{
    background-color: {p['surface_container_high']};
    color: {p['text']};
}}

QPushButton[log_chip="true"]:checked {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    font-weight: 600;
}}

QPushButton[log_chip_all="true"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border: 1px solid {p['primary']};
    border-radius: 11px;
    padding: 2px 10px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[log_chip_all="true"][all_active="false"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
}}

QPushButton[sev_chip="info"] {{
    background-color: {p['info_bg']};
    color: {p['on_info']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="process"] {{
    background-color: {p['process_bg']};
    color: {p['process']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="success"] {{
    background-color: {p['success_bg']};
    color: {p['on_success']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="warning"] {{
    background-color: {p['warning_bg']};
    color: {p['on_warning']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip="error"] {{
    background-color: {p['danger_bg']};
    color: {p['on_danger']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[sev_chip]:!checked {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid {p['border_soft']};
}}

QPushButton[bar_count="info"] {{
    background-color: {p['info_bg']};
    color: {p['on_info']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[bar_count="process"] {{
    background-color: {p['process_bg']};
    color: {p['process']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[bar_count="warn"] {{
    background-color: {p['warning_bg']};
    color: {p['on_warning']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[bar_count="err"] {{
    background-color: {p['danger_bg']};
    color: {p['on_danger']};
    border: none;
    border-radius: 3px;
    padding: 1px 7px;
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
    font-size: 8pt;
    font-weight: 600;
}}

QFrame[lobby_mode_bar="true"] {{
    background-color: {p['surface_container']};
    border: 1px solid {p['border']};
    border-radius: 16px;
}}

QFrame[header_mode_switch="true"] {{
    background-color: {p['surface_container']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QLabel[role="brand_title"] {{
    font-size: 11pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="lobby_title"] {{
    font-size: 16pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="rail_section"] {{
    font-size: 7.5pt;
    font-weight: 700;
    letter-spacing: 0.8px;
    color: {p['muted']};
}}

QLabel[role="step_title"] {{
    font-size: 9pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="step_sub"] {{
    font-size: 7.8pt;
    color: {p['muted']};
}}

QLabel[role="log_summary"] {{
    font-size: 8.5pt;
    color: {p['muted']};
}}

QPushButton[role="log_toggle"] {{
    font-size: 8.3pt;
    font-weight: 600;
    color: {p['primary']};
    padding: 2px 8px;
}}

QLabel[pill="source"] {{
    background-color: {p['surface_container']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 7.8pt;
    font-weight: 600;
}}

"""
