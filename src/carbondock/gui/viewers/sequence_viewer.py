"""2D chain-grouped protein sequence viewer with pocket highlights and gap markers."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.sequence_pocket import extract_chain_sequences
from carbondock.chemistry.structure import StructureInfo
from carbondock.gui.theme import get_palette, normalize_theme


_ROLE_LABELS: dict[str, str] = {
    "hydrophobic": "Hydrophobic",
    "aromatic": "Aromatic",
    "polar": "Polar",
    "charged_pos": "Positive",
    "charged_neg": "Negative",
    "special": "Special",
}


class _SequenceCanvas(QWidget):
    """Custom QPainter strip rendering 1-letter residue tiles, gaps, and pocket highlights."""

    residue_clicked = Signal(str, int, str)

    _PER_ROW = 16
    _TILE_W = 19
    _TILE_H = 22
    _TILE_GAP = 2
    _ROW_GAP = 8
    _LABEL_W = 42
    _PAD_X = 8
    _PAD_Y = 8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "light"
        self._chain_data: dict[str, Any] | None = None
        self._selected: tuple[str, int] = ("", -1)
        self._hit_boxes: list[tuple[QRectF, str, dict[str, Any]]] = []
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.update()

    def set_chain_data(self, chain_data: dict[str, Any] | None) -> None:
        self._chain_data = chain_data
        self._recompute_size()
        self.update()

    def set_selected(self, chain: str, resi: int) -> None:
        self._selected = (str(chain or ""), int(resi))
        self.update()

    def _build_tokens(self) -> list[dict[str, Any]]:
        if not self._chain_data:
            return []
        tokens: list[dict[str, Any]] = []
        for res in self._chain_data.get("residues", []):
            gap = int(res.get("gap_before") or 0)
            if gap > 0:
                tokens.append({"gap": gap, "prev_end": int(res["resi"]) - 1, "start": int(res["resi"]) - gap})
            tokens.append({"res": res})
        return tokens

    def _recompute_size(self) -> None:
        tokens = self._build_tokens()
        if not tokens:
            self.setMinimumSize(QSize(260, 120))
            return
        rows = (len(tokens) + self._PER_ROW - 1) // self._PER_ROW
        w = self._PAD_X * 2 + self._LABEL_W + self._PER_ROW * (self._TILE_W + self._TILE_GAP)
        h = self._PAD_Y * 2 + rows * (self._TILE_H + self._ROW_GAP) + 8
        self.setMinimumSize(QSize(w, max(120, h)))

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = get_palette(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(p["surface_bg"]))
        self._hit_boxes = []

        if not self._chain_data:
            painter.setPen(QColor(p["muted"]))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Load a receptor structure to view sequence.")
            painter.end()
            return

        chain = str(self._chain_data.get("chain", ""))
        tokens = self._build_tokens()
        if not tokens:
            painter.end()
            return

        mono = QFont("IBM Plex Mono")
        mono.setPixelSize(11)
        mono_bold = QFont("IBM Plex Mono")
        mono_bold.setPixelSize(11)
        mono_bold.setBold(True)
        idx_font = QFont("IBM Plex Mono")
        idx_font.setPixelSize(10)

        row = 0
        col = 0
        for tok in tokens:
            if col == 0:
                y = self._PAD_Y + row * (self._TILE_H + self._ROW_GAP)
                label_txt = ""
                if "res" in tok:
                    label_txt = str(tok["res"]["resi"])
                elif "start" in tok:
                    label_txt = str(tok["start"])
                painter.setFont(idx_font)
                painter.setPen(QColor(p["muted"]))
                painter.drawText(
                    QRectF(self._PAD_X, y, self._LABEL_W - 6, self._TILE_H),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    label_txt,
                )

            x = self._PAD_X + self._LABEL_W + col * (self._TILE_W + self._TILE_GAP)
            y = self._PAD_Y + row * (self._TILE_H + self._ROW_GAP)
            rect = QRectF(x, y, self._TILE_W, self._TILE_H)

            if "gap" in tok:
                painter.setPen(QPen(QColor(p["warning"]), 1.0))
                painter.setBrush(QColor(p["warning_bg"]))
                painter.drawRoundedRect(rect, 3, 3)
                painter.setFont(mono_bold)
                painter.setPen(QColor(p["on_warning"]))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "··")
            else:
                res = tok["res"]
                resi = int(res["resi"])
                in_pocket = bool(res.get("in_pocket"))
                is_sel = (chain, resi) == self._selected

                if in_pocket:
                    bg = QColor(p["primary_tint"])
                    fg = QColor(p["selection_fg"])
                    border_col = QColor(p["primary"]) if is_sel else QColor(p["primary"])
                    pen_w = 2.0 if is_sel else 0.9
                    painter.setFont(mono_bold)
                else:
                    bg = QColor(p["subtle_bg"])
                    fg = QColor(p["text"])
                    border_col = QColor(p["primary"]) if is_sel else QColor(p["border_soft"])
                    pen_w = 2.0 if is_sel else 0.6
                    painter.setFont(mono)

                painter.setBrush(bg)
                painter.setPen(QPen(border_col, pen_w))
                painter.drawRoundedRect(rect, 3, 3)
                painter.setPen(fg)
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(res.get("code", "X")))
                self._hit_boxes.append((rect, chain, res))

            col += 1
            if col >= self._PER_ROW:
                col = 0
                row += 1

        painter.end()

    def _hit_at(self, pos) -> tuple[str, dict[str, Any]] | None:
        for rect, chain, res in self._hit_boxes:
            if rect.contains(pos):
                return chain, res
        return None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        hit = self._hit_at(event.position())
        if hit is not None:
            chain, res = hit
            role_txt = _ROLE_LABELS.get(str(res.get("role", "")), "Residue")
            pk_txt = " · Pocket" if res.get("in_pocket") else ""
            tip = f"{res['resn']}{res['resi']} (Chain {chain}) · {role_txt}{pk_txt}"
            QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_at(event.position())
            if hit is not None:
                chain, res = hit
                resi = int(res["resi"])
                resn = str(res["resn"])
                self._selected = (chain, resi)
                self.update()
                self.residue_clicked.emit(chain, resi, resn)
        super().mouseReleaseEvent(event)


class SequenceViewerWidget(QFrame):
    """Chain-grouped 2D protein sequence viewer widget (zero inline QSS)."""

    residue_clicked = Signal(str, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_sequence_viewer")
        self._theme = "light"
        self._chains: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QFrame(self)
        hdr.setProperty("inspector_header", True)
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(10, 6, 10, 6)
        h_lay.setSpacing(8)

        title = QLabel("2D Sequence Viewer", hdr)
        title.setProperty("role", "step_title")
        h_lay.addWidget(title)

        self.chain_combo = QComboBox(hdr)
        self.chain_combo.setObjectName("seq_chain_combo")
        self.chain_combo.setMaximumWidth(110)
        h_lay.addWidget(self.chain_combo)
        h_lay.addStretch(1)

        self.summary_lbl = QLabel("No receptor", hdr)
        self.summary_lbl.setProperty("pill", "neutral")
        self.summary_lbl.setProperty("mono", True)
        h_lay.addWidget(self.summary_lbl)
        root.addWidget(hdr)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.canvas = _SequenceCanvas(self.scroll_area)
        self.scroll_area.setWidget(self.canvas)
        root.addWidget(self.scroll_area, 1)

        # Compact legend footer
        legend = QFrame(self)
        legend.setProperty("card_footer", True)
        l_lay = QHBoxLayout(legend)
        l_lay.setContentsMargins(10, 4, 10, 4)
        l_lay.setSpacing(12)
        for text, pill in (
            ("Pocket Residue", "consensus"),
            ("Missing Loop (··)", "warn"),
        ):
            lbl = QLabel(text, legend)
            lbl.setProperty("pill", pill)
            l_lay.addWidget(lbl)
        l_lay.addStretch(1)
        hint = QLabel("Click residue to inspect", legend)
        hint.setProperty("role", "step_sub")
        l_lay.addWidget(hint)
        root.addWidget(legend)

        self.chain_combo.currentIndexChanged.connect(self._on_chain_changed)
        self.canvas.residue_clicked.connect(self.residue_clicked.emit)
        self.apply_theme("light")

    def set_structure(
        self,
        info: StructureInfo | None,
        *,
        selected_chains: list[str] | None = None,
        site_coords: list[tuple[float, float, float]] | None = None,
    ) -> None:
        self._chains = (
            extract_chain_sequences(info, selected_chains=selected_chains, site_coords=site_coords)
            if info is not None
            else []
        )
        self.chain_combo.blockSignals(True)
        self.chain_combo.clear()
        for ch in self._chains:
            self.chain_combo.addItem(f"Chain {ch['chain']}", ch["chain"])
        self.chain_combo.blockSignals(False)
        self._on_chain_changed()

    def _on_chain_changed(self) -> None:
        idx = self.chain_combo.currentIndex()
        if not self._chains or idx < 0 or idx >= len(self._chains):
            self.canvas.set_chain_data(None)
            self.summary_lbl.setText("No receptor")
            return
        ch = self._chains[idx]
        self.canvas.set_chain_data(ch)
        pk_n = int(ch.get("pocket_count", 0))
        gap_n = len(ch.get("gaps", []))
        parts = [f"{ch['start_resi']}–{ch['end_resi']}"]
        if pk_n:
            parts.append(f"{pk_n} pocket")
        if gap_n:
            parts.append(f"{gap_n} gap{'s' if gap_n > 1 else ''}")
        self.summary_lbl.setText(" · ".join(parts))

    def select_residue(self, chain: str, resi: int) -> None:
        self.canvas.set_selected(chain, resi)

    def clear(self) -> None:
        self.set_structure(None)

    def apply_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme(theme_name)
        self.canvas.set_theme(self._theme)
