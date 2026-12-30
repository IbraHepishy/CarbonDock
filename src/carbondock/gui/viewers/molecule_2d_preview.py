"""Optional RDKit-powered 2D chemical structure preview card with enlarged image viewer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.filters import _load_rdkit_mol as _filters_load_rdkit_mol, _neutralize_mol
from carbondock.core.models import LigandItem
from carbondock.gui.viewers.image_viewer_dialog import ImageViewerDialog

try:
    from rdkit import Chem
    from rdkit.Chem import Descriptors, rdDepictor, rdMolDescriptors
    from rdkit.Chem.Draw import rdMolDraw2D

    _HAS_RDKIT_DRAW = True
except Exception:  # pragma: no cover - optional RDKit dependency
    Chem = None  # type: ignore[assignment]
    Descriptors = None  # type: ignore[assignment]
    rdDepictor = None  # type: ignore[assignment]
    rdMolDescriptors = None  # type: ignore[assignment]
    rdMolDraw2D = None  # type: ignore[assignment]
    _HAS_RDKIT_DRAW = False


_DARK_ATOM_PALETTE: dict[int, tuple[float, float, float]] = {
    0: (0.945, 0.961, 0.976),   # default #F1F5F9
    6: (0.945, 0.961, 0.976),   # C       #F1F5F9
    7: (0.376, 0.647, 0.980),   # N       #60A5FA
    8: (0.984, 0.443, 0.522),   # O       #FB7185
    9: (0.176, 0.831, 0.749),   # F       #2DD4BF
    15: (0.753, 0.518, 0.988),  # P       #C084FC
    16: (0.980, 0.800, 0.082),  # S       #FACC15
    17: (0.290, 0.871, 0.502),  # Cl      #4ADE80
    35: (0.984, 0.573, 0.235),  # Br      #FB923C
    53: (0.910, 0.475, 0.976),  # I       #E879F9
}


def _load_rdkit_mol(ligand: LigandItem):
    if not _HAS_RDKIT_DRAW or Chem is None:
        return None
    if ligand.smiles:
        mol = _filters_load_rdkit_mol(None, ligand.smiles)
        if mol is not None:
            return mol
    for candidate in (ligand.source_path, ligand.prepared_pdb, ligand.prepared_pdbqt):
        if not candidate:
            continue
        p = Path(candidate)
        if not p.is_file():
            continue
        mol = _filters_load_rdkit_mol(p, None)
        if mol is not None:
            return mol
    return None


def _render_mol_png(
    mol,
    width: int,
    height: int,
    dark: bool,
    *,
    transparent: bool = False,
    atom_indices: bool = False,
) -> bytes | None:
    if not _HAS_RDKIT_DRAW or rdMolDraw2D is None or rdDepictor is None or Chem is None:
        return None
    try:
        mol_2d = Chem.RemoveHs(Chem.Mol(mol))
        try:
            Chem.SanitizeMol(mol_2d)
        except Exception:
            pass
        mol_2d.RemoveAllConformers()
        rdDepictor.Compute2DCoords(mol_2d)
        try:
            mol_2d = rdMolDraw2D.PrepareMolForDrawing(mol_2d, kekulize=True)
        except Exception:
            pass
        drawer = rdMolDraw2D.MolDraw2DCairo(width, height)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "kekulize"):
            opts.kekulize = True
        if hasattr(opts, "addStereoAnnotation"):
            opts.addStereoAnnotation = True
        if hasattr(opts, "addAtomIndices"):
            opts.addAtomIndices = bool(atom_indices)
        if hasattr(opts, "minFontSize"):
            opts.minFontSize = 14
        if dark:
            rdMolDraw2D.SetDarkMode(opts)
            if hasattr(opts, "updateAtomPalette"):
                opts.updateAtomPalette(_DARK_ATOM_PALETTE)
            if hasattr(opts, "setSymbolColour"):
                opts.setSymbolColour((0.945, 0.961, 0.976, 1.0))
            if hasattr(opts, "bondLineWidth"):
                opts.bondLineWidth = 2.4
            opts.setBackgroundColour((0.0, 0.0, 0.0, 0.0) if transparent else (0.059, 0.090, 0.165, 1.0))
        else:
            opts.setBackgroundColour((0.0, 0.0, 0.0, 0.0) if transparent else (1.0, 1.0, 1.0, 1.0))
            if hasattr(opts, "bondLineWidth"):
                opts.bondLineWidth = 2.2
        if transparent and hasattr(opts, "clearBackground"):
            opts.clearBackground = False
        drawer.DrawMolecule(mol_2d)
        drawer.FinishDrawing()
        return bytes(drawer.GetDrawingText())
    except Exception:
        return None


def _render_mol_svg(
    mol,
    width: int,
    height: int,
    dark: bool,
    *,
    atom_indices: bool = False,
) -> str | None:
    if not _HAS_RDKIT_DRAW or rdMolDraw2D is None or rdDepictor is None or Chem is None:
        return None
    try:
        mol_2d = Chem.RemoveHs(Chem.Mol(mol))
        try:
            Chem.SanitizeMol(mol_2d)
        except Exception:
            pass
        mol_2d.RemoveAllConformers()
        rdDepictor.Compute2DCoords(mol_2d)
        try:
            mol_2d = rdMolDraw2D.PrepareMolForDrawing(mol_2d, kekulize=True)
        except Exception:
            pass
        drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
        opts = drawer.drawOptions()
        opts.padding = 0.08
        if hasattr(opts, "kekulize"):
            opts.kekulize = True
        if hasattr(opts, "addStereoAnnotation"):
            opts.addStereoAnnotation = True
        if hasattr(opts, "addAtomIndices"):
            opts.addAtomIndices = bool(atom_indices)
        if dark:
            rdMolDraw2D.SetDarkMode(opts)
            if hasattr(opts, "updateAtomPalette"):
                opts.updateAtomPalette(_DARK_ATOM_PALETTE)
            opts.setBackgroundColour((0.059, 0.090, 0.165, 1.0))
        else:
            opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
        drawer.DrawMolecule(mol_2d)
        drawer.FinishDrawing()
        return str(drawer.GetDrawingText())
    except Exception:
        return None


class _ClickableImageLabel(QLabel):
    """QLabel that emits clicked() when left-clicked with a rendered pixmap."""

    clicked = Signal()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            pm = self.pixmap()
            if pm is not None and not pm.isNull():
                self.clicked.emit()
        super().mouseReleaseEvent(event)


class _LigandImageDialog(ImageViewerDialog):
    """Full-size zoomable 2D chemical structure viewer with SMILES copy, atom numbering, PNG & SVG export."""

    def __init__(
        self,
        mol,
        title: str,
        meta_text: str,
        dark: bool,
        parent: QWidget | None = None,
    ) -> None:
        self._mol = mol
        self._dark = bool(dark)
        self._atom_nums = False
        super().__init__(
            title=f"2D Structure — {title}",
            svg_xml=_render_mol_svg(mol, 720, 500, dark=self._dark, atom_indices=False) or "",
            subtitle=meta_text.replace("\n", "  •  "),
            default_stem=f"{title}_2d",
            theme="dark" if self._dark else "light",
            parent=parent,
        )
        self.img_label = self.img_lbl

        self.bg_btn = QPushButton(self.toolbar)
        self.bg_btn.setObjectName("mol2d_btn_bg")
        self.bg_btn.setProperty("header_btn", "bordered")
        self.atom_nums_btn = QPushButton("Atom #", self.toolbar)
        self.atom_nums_btn.setObjectName("mol2d_btn_atom_nums")
        self.atom_nums_btn.setProperty("header_btn", "bordered")
        self.atom_nums_btn.setCheckable(True)
        self.copy_smiles_btn = QPushButton("Copy SMILES", self.toolbar)
        self.copy_smiles_btn.setObjectName("mol2d_btn_copy_smiles")
        self.copy_smiles_btn.setProperty("header_btn", "bordered")
        self.extra_toolbar_layout.addWidget(self.bg_btn)
        self.extra_toolbar_layout.addWidget(self.atom_nums_btn)
        self.extra_toolbar_layout.addWidget(self.copy_smiles_btn)

        self.bg_btn.clicked.connect(self._toggle_bg)
        self.atom_nums_btn.toggled.connect(self._toggle_atom_nums)
        self.copy_smiles_btn.clicked.connect(self._copy_smiles)
        self._render_mol_content()

    def _render_mol_content(self) -> None:
        self.bg_btn.setText("White Bg" if self._dark else "Dark Bg")
        svg_txt = _render_mol_svg(self._mol, 720, 500, dark=self._dark, atom_indices=self._atom_nums) or ""
        if svg_txt:
            self.set_content(svg_xml=svg_txt, pixmap=QPixmap())
            return
        png_bytes = _render_mol_png(self._mol, 1440, 1000, dark=self._dark, atom_indices=self._atom_nums)
        pm = QPixmap.fromImage(QImage.fromData(png_bytes)) if png_bytes else QPixmap()
        if not pm.isNull():
            pm.setDevicePixelRatio(2.0)
        self.set_content(svg_xml="", pixmap=pm)

    def _toggle_bg(self) -> None:
        self._dark = not self._dark
        self._render_mol_content()

    def _toggle_atom_nums(self, checked: bool) -> None:
        self._atom_nums = bool(checked)
        self._render_mol_content()

    def _copy_smiles(self) -> None:
        if Chem is None or self._mol is None:
            return
        try:
            smi = Chem.MolToSmiles(self._mol, isomericSmiles=True)
            cb = QApplication.clipboard()
            if cb is not None and smi:
                cb.setText(smi)
                self.copy_smiles_btn.setText("Copied!")
        except Exception:  # noqa: BLE001
            pass


class LigandPreviewWidget(QFrame):
    """Compact 2D structure preview & physicochemical summary card."""

    def __init__(
        self,
        parent: QWidget | None = None,
        canvas_width: int = 230,
        canvas_height: int = 165,
    ) -> None:
        super().__init__(parent)
        self.setProperty("preview", True)
        self._canvas_w = canvas_width
        self._canvas_h = canvas_height
        self._theme = "light"
        self._current_ligand: LigandItem | None = None
        self._current_mol = None
        self._current_meta = ""
        self._cache: dict[tuple[str, str, str], tuple[QPixmap, str, object]] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.title_lbl = QLabel("2D Structure Preview", self)
        self.title_lbl.setProperty("role", "section_title")
        self.open_btn = QPushButton("Open", self)
        self.open_btn.setObjectName("mol2d_btn_open")
        self.open_btn.setProperty("variant", "ghost")
        self.open_btn.setToolTip("Open full-size 2D structure image viewer (zoom & save)")
        self.open_btn.setEnabled(False)
        self.open_btn.setFixedHeight(24)
        header.addWidget(self.title_lbl, 1)
        header.addWidget(self.open_btn)
        layout.addLayout(header)

        self.image_lbl = _ClickableImageLabel(self)
        self.image_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_lbl.setMinimumSize(canvas_width, canvas_height)
        self.image_lbl.setWordWrap(True)
        self.image_lbl.setProperty("role", "muted")
        self.image_lbl.setToolTip("Click to open full-size 2D structure image")
        layout.addWidget(self.image_lbl, 1)

        self.meta_lbl = QLabel("", self)
        self.meta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meta_lbl.setWordWrap(True)
        self.meta_lbl.setProperty("role", "muted")
        layout.addWidget(self.meta_lbl)

        self.open_btn.clicked.connect(self.open_full_preview)
        self.image_lbl.clicked.connect(self.open_full_preview)

        self.clear()

    def set_theme(self, theme_name: str) -> None:
        self._theme = "dark" if str(theme_name).lower() == "dark" else "light"
        if self._current_ligand is not None:
            self.set_ligand(self._current_ligand)

    def clear(self, message: str | None = None) -> None:
        self._current_ligand = None
        self._current_mol = None
        self._current_meta = ""
        self.title_lbl.setText("2D Structure Preview")
        self.image_lbl.setPixmap(QPixmap())
        self.image_lbl.setCursor(Qt.CursorShape.ArrowCursor)
        self.open_btn.setEnabled(False)
        default_msg = (
            "Select a ligand to preview its 2D structure."
            if _HAS_RDKIT_DRAW
            else "Install RDKit to enable 2D structure previews."
        )
        self.image_lbl.setText(message or default_msg)
        self.meta_lbl.setText("")

    def create_viewer_dialog(self) -> _LigandImageDialog | None:
        if self._current_mol is None or self._current_ligand is None:
            return None
        return _LigandImageDialog(
            self._current_mol,
            f"{self._current_ligand.id} — {self._current_ligand.name}",
            self._current_meta,
            dark=(self._theme == "dark"),
            parent=self,
        )

    def open_full_preview(self) -> None:
        """Open the current ligand's 2D structure in a resizable viewer dialog."""
        dlg = self.create_viewer_dialog()
        if dlg is not None:
            dlg.exec()

    def set_ligand(self, ligand: LigandItem | None) -> None:
        if ligand is None:
            self.clear()
            return
        self._current_ligand = ligand
        self.title_lbl.setText(f"{ligand.id} — {ligand.name}")

        if not _HAS_RDKIT_DRAW:
            self._current_mol = None
            self._current_meta = ""
            self.open_btn.setEnabled(False)
            self.image_lbl.setCursor(Qt.CursorShape.ArrowCursor)
            self.image_lbl.setPixmap(QPixmap())
            self.image_lbl.setText("Install RDKit to enable 2D structure previews.")
            self.meta_lbl.setText("")
            return

        src_key = str(ligand.source_path or ligand.prepared_pdb or ligand.smiles or "")
        cache_key = (ligand.id, src_key, self._theme)
        cached = self._cache.get(cache_key)
        if cached is not None:
            pm, meta, mol_clean = cached
            self._current_mol = mol_clean
            self._current_meta = meta
            self.open_btn.setEnabled(True)
            self.image_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            self.image_lbl.setText("")
            self.image_lbl.setPixmap(pm)
            self.meta_lbl.setText(meta)
            return

        mol = _load_rdkit_mol(ligand)
        if mol is None:
            self._current_mol = None
            self._current_meta = ""
            self.open_btn.setEnabled(False)
            self.image_lbl.setCursor(Qt.CursorShape.ArrowCursor)
            self.image_lbl.setPixmap(QPixmap())
            self.image_lbl.setText("2D preview unavailable for this file format.")
            self.meta_lbl.setText("")
            return

        mol_clean = _neutralize_mol(Chem.RemoveHs(Chem.Mol(mol))) if Chem is not None else mol
        png_bytes = _render_mol_png(mol_clean, self._canvas_w * 2, self._canvas_h * 2, dark=(self._theme == "dark"))
        if not png_bytes:
            self._current_mol = None
            self._current_meta = ""
            self.open_btn.setEnabled(False)
            self.image_lbl.setCursor(Qt.CursorShape.ArrowCursor)
            self.image_lbl.setPixmap(QPixmap())
            self.image_lbl.setText("Could not render 2D depiction.")
            self.meta_lbl.setText("")
            return

        img = QImage.fromData(png_bytes)
        pm = QPixmap.fromImage(img).scaled(
            self._canvas_w * 2,
            self._canvas_h * 2,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pm.setDevicePixelRatio(2.0)
        formula = rdMolDescriptors.CalcMolFormula(mol_clean) if rdMolDescriptors is not None else ""
        desc_mod: Any = Descriptors
        mw = desc_mod.MolWt(mol_clean) if desc_mod is not None else 0.0
        logp = desc_mod.MolLogP(mol_clean) if desc_mod is not None else 0.0
        hbd = rdMolDescriptors.CalcNumHBD(mol_clean) if rdMolDescriptors is not None else 0
        hba = rdMolDescriptors.CalcNumHBA(mol_clean) if rdMolDescriptors is not None else 0
        meta = f"MW {mw:.1f}  •  LogP {logp:.2f}\n{formula}  •  HBD {hbd}  •  HBA {hba}"
        self._cache[cache_key] = (pm, meta, mol_clean)
        self._current_mol = mol_clean
        self._current_meta = meta
        self.open_btn.setEnabled(True)
        self.image_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.image_lbl.setText("")
        self.image_lbl.setPixmap(pm)
        self.meta_lbl.setText(meta)
