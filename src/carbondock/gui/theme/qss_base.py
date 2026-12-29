"""Core Qt widget, input, table, dialog, and scrollbar QSS rules for CarbonDock."""

from __future__ import annotations


def build_base_qss(p: dict[str, str], ctx: dict[str, str]) -> str:
    """Return base QSS rules for standard Qt widgets."""
    resolved = ctx["resolved"]
    chevron_down = ctx["chevron_down"]
    chevron_up = ctx["chevron_up"]
    checkmark = ctx["checkmark"]
    return f"""
QMainWindow, QDialog, QFileDialog, QMessageBox, QInputDialog {{
    background-color: {p['window_bg']};
    color: {p['text']};
}}

QTreeView, QListView, QTableView, QAbstractItemView {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    color: {p['text']};
    border: 1px solid {p['border']};
    selection-background-color: {p['selection_bg']};
    selection-color: {p['selection_fg']};
    outline: 0;
}}

QTreeView::item, QListView::item {{
    padding: 3px 6px;
    color: {p['text']};
}}

QTreeView::item:hover, QListView::item:hover {{
    background-color: {p['subtle_bg']};
}}

QTreeView::item:selected, QListView::item:selected {{
    background-color: {p['selection_bg']};
    color: {p['selection_fg']};
}}

QToolButton {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 4px;
}}

QToolButton:hover {{
    background-color: {p['header_bg']};
    border-color: {p['primary']};
}}

QToolButton:checked {{
    background-color: {p['selection_bg']};
    border-color: {p['primary']};
}}

QFileDialog QToolButton {{
    background-color: {"#CBD5E1" if resolved == "dark" else p['surface_bg']};
    border-color: {"#94A3B8" if resolved == "dark" else p['border']};
}}

QFileDialog QToolButton:hover {{
    background-color: {"#E2E8F0" if resolved == "dark" else p['header_bg']};
    border-color: {p['primary']};
}}

QFileDialog QToolButton:disabled {{
    background-color: {"#475569" if resolved == "dark" else p['subtle_bg']};
    border-color: {"#334155" if resolved == "dark" else p['border_soft']};
}}

QMenu {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    padding: 4px;
}}

QMenu::item {{
    padding: 5px 18px 5px 10px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {p['selection_bg']};
    color: {p['selection_fg']};
}}

QWidget {{
    color: {p['text']};
    font-family: "IBM Plex Sans", "Inter", "Segoe UI", "SF Pro Text", "Ubuntu", sans-serif;
    font-size: 9.5pt;
}}

QLabel[mono="true"], QLabel[role="mono"], QLineEdit[mono="true"], QTextEdit[mono="true"], QPlainTextEdit[mono="true"] {{
    font-family: "IBM Plex Mono", "JetBrains Mono", "Consolas", "Menlo", monospace;
}}

QToolTip {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    padding: 4px 8px;
}}

/* Tabs */
QTabWidget::pane {{
    border: 1px solid {p['border']};
    border-radius: 6px;
    background-color: {p['window_bg']};
    top: -1px;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {p['muted']};
    border: 1px solid transparent;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 2px;
    font-weight: 500;
}}

QTabBar::tab:hover:!selected {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
}}

QTabBar::tab:selected {{
    background-color: {p['surface_bg']};
    color: {p['primary']};
    border-color: {p['border']};
    border-bottom: 2px solid {p['primary']};
    font-weight: 600;
}}

QTabBar::tab:disabled {{
    color: {p['border']};
}}

/* Group Boxes */
QGroupBox {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 1px 8px;
    color: {p['primary']};
    background-color: {p['surface_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 4px;
}}

/* Labels */
QLabel {{
    background-color: transparent;
}}

QLabel[role="muted"] {{
    color: {p['muted']};
}}

QLabel[role="title"] {{
    font-size: 20pt;
    font-weight: 700;
    color: {p['hero_text']};
}}

QLabel[role="subtitle"] {{
    font-size: 10pt;
    color: {p['hero_muted']};
}}

QLabel[role="card_title"] {{
    font-size: 11.5pt;
    font-weight: 700;
    color: {p['text']};
}}

QLabel[role="title_md"] {{
    font-size: 10pt;
    font-weight: 600;
    color: {p['text']};
}}

QLabel[role="section_title"] {{
    font-size: 10pt;
    font-weight: 700;
    color: {p['primary']};
}}

QLabel[pill="version"] {{
    background-color: {p['hero_pill_bg']};
    color: {p['hero_pill_fg']};
    border: 1px solid {p['hero_muted']};
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}}

QLabel[pill="ready"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

/* Hero & Cards */
QFrame[hero="true"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {p['hero_start']}, stop:1 {p['hero_end']});
    border-radius: 12px;
    border: 1px solid {p['primary']};
}}

QFrame[card="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}

QFrame[card="true"]:hover {{
    border: 1px solid {p['primary']};
}}

QFrame[strip="true"] {{
    background-color: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

QFrame[preview="true"] {{
    background-color: {p['subtle_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}

/* Buttons */
QPushButton {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 5px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['primary']};
}}

QPushButton:pressed {{
    background-color: {p['header_bg']};
}}

QPushButton:disabled {{
    background-color: {p['subtle_bg']};
    color: {p['muted']};
    border-color: {p['border_soft']};
}}

QPushButton[variant="primary"] {{
    background-color: {p['primary']};
    color: {p['primary_text']};
    border: 1px solid {p['primary']};
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {p['primary_hover']};
    border-color: {p['primary_hover']};
}}

QPushButton[variant="primary"]:pressed {{
    background-color: {p['primary_pressed']};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {p['border']};
    color: {p['muted']};
    border-color: {p['border']};
}}

QPushButton[variant="danger"] {{
    background-color: {p['surface_bg']};
    color: {p['danger']};
    border: 1px solid {p['danger']};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover {{
    background-color: {p['danger_bg']};
}}

QPushButton[variant="danger"]:disabled {{
    color: {p['muted']};
    border-color: {p['border_soft']};
    background-color: {p['subtle_bg']};
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    padding: 4px 8px;
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {p['subtle_bg']};
    border-color: {p['border']};
}}

QPushButton[pill="ready"] {{
    background-color: {p['success_bg']};
    color: {p['success']};
    border: 1px solid {p['success']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[pill="missing"] {{
    background-color: {p['warning_bg']};
    color: {p['warning']};
    border: 1px solid {p['warning']};
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}}

QPushButton[pill="missing"]:hover {{
    background-color: {p['accent_bg']};
    border-color: {p['accent']};
}}

QPushButton[pill="recent"] {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 12px;
    padding: 3px 10px;
    font-size: 8.5pt;
}}

QPushButton[pill="recent"]:hover {{
    background-color: {p['selection_bg']};
    color: {p['selection_fg']};
    border-color: {p['primary']};
}}

/* Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 4px 8px;
    selection-background-color: {p['primary']};
    selection-color: {p['primary_text']};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
    border-color: {p['primary']};
}}

QComboBox {{
    padding-right: 26px;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid {p['border_soft']};
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
    background-color: {p['subtle_bg']};
}}

QComboBox::drop-down:hover {{
    background-color: {p['header_bg']};
}}

QComboBox::down-arrow {{
    image: url("{chevron_down}");
    width: 12px;
    height: 12px;
}}

QSpinBox, QDoubleSpinBox {{
    padding-right: 22px;
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid {p['border_soft']};
    border-bottom: 1px solid {p['border_soft']};
    border-top-right-radius: 5px;
    background-color: {p['subtle_bg']};
}}

QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border-left: 1px solid {p['border_soft']};
    border-bottom-right-radius: 5px;
    background-color: {p['subtle_bg']};
}}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {p['header_bg']};
}}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{chevron_up}");
    width: 10px;
    height: 10px;
}}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{chevron_down}");
    width: 10px;
    height: 10px;
}}

QComboBox QAbstractItemView {{
    background-color: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    selection-background-color: {p['selection_bg']};
    selection-color: {p['selection_fg']};
}}

/* Tables */
QTableWidget {{
    background-color: {p['surface_bg']};
    alternate-background-color: {p['table_alt']};
    color: {p['text']};
    gridline-color: {p['border_soft']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    selection-background-color: {p['selection_bg']};
    selection-color: {p['selection_fg']};
}}

QHeaderView::section {{
    background-color: {p['header_bg']};
    color: {p['text']};
    border: none;
    border-right: 1px solid {p['border']};
    border-bottom: 1px solid {p['border']};
    padding: 5px 8px;
    font-weight: 600;
}}

QTableCornerButton::section {{
    background-color: {p['header_bg']};
    border: none;
}}

/* Progress Bar */
QProgressBar {{
    background-color: {p['subtle_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    text-align: center;
    min-height: 18px;
}}

QProgressBar::chunk {{
    background-color: {p['primary']};
    border-radius: 5px;
}}

/* Dock Widget & Status Bar */
QDockWidget {{
    color: {p['text']};
    font-weight: 600;
}}

QDockWidget::title {{
    background-color: {p['header_bg']};
    padding: 6px 10px;
    border-bottom: 1px solid {p['border']};
}}

QStatusBar {{
    background-color: {p['surface_bg']};
    color: {p['muted']};
    border-top: 1px solid {p['border']};
}}

QSplitter::handle {{
    background-color: {p['border_soft']};
    width: 4px;
    height: 4px;
}}

QSplitter::handle:hover {{
    background-color: {p['primary']};
}}

/* Scroll Areas & Bars */
QScrollArea, QWidget#scroll_viewport, QWidget#scroll_body {{
    border: none;
    background-color: {p['window_bg']};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {p['scrollbar_thumb']};
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p['scrollbar_hover']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {p['scrollbar_thumb']};
    border-radius: 4px;
    min-width: 24px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {p['scrollbar_hover']};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QCheckBox, QRadioButton {{
    spacing: 8px;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1.5px solid {p['border']};
    background-color: {p['surface_bg']};
}}

QCheckBox::indicator:hover {{
    border-color: {p['primary']};
}}

QCheckBox::indicator:checked {{
    background-color: {p['primary']};
    border-color: {p['primary']};
    image: url("{checkmark}");
}}

QCheckBox::indicator:disabled {{
    background-color: {p['subtle_bg']};
    border-color: {p['border_soft']};
}}

"""
