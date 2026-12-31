"""Checkbox dialog letting users choose exactly which PDBFixer receptor repairs to apply."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)


def _preview_list(items: list[str], limit: int = 6) -> str:
    if not items:
        return "none detected"
    head = ", ".join(items[:limit])
    return f"{head} (+{len(items) - limit} more)" if len(items) > limit else head


class ReceptorRepairDialog(QDialog):
    """Selective PDBFixer repair dialog with proximity summary and per-fix checkboxes."""

    def __init__(
        self,
        diagnostics: dict[str, Any],
        *,
        receptor_name: str = "receptor.pdb",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("receptor_repair_dialog")
        self.setWindowTitle(f"Repair Receptor — {receptor_name}")
        self.setMinimumWidth(520)

        missing_atoms: list[str] = list(diagnostics.get("missing_atoms") or [])
        nonstandard: list[str] = list(diagnostics.get("nonstandard_residues") or [])
        altlocs: list[str] = list(diagnostics.get("altloc_residues") or [])
        missing_res: list[dict[str, Any]] = list(diagnostics.get("missing_residues") or [])
        chain_breaks: list[str] = list(diagnostics.get("chain_breaks") or [])
        pocket_issues: list[str] = list(diagnostics.get("pocket_issues") or [])
        distal_issues: list[str] = list(diagnostics.get("distal_issues") or [])

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel(f"Select repairs to apply to {receptor_name}", self)
        title.setProperty("role", "title_md")
        root.addWidget(title)

        summary_frame = QFrame(self)
        summary_frame.setProperty("strip", True)
        sum_lay = QVBoxLayout(summary_frame)
        sum_lay.setContentsMargins(10, 8, 10, 8)
        if diagnostics.get("site_reference_used"):
            sum_txt = (
                f"Binding-site proximity: {len(pocket_issues)} near-pocket issue(s), "
                f"{len(distal_issues)} distal issue(s). "
                "Writes a clean *_repaired.pdb copy without modifying the original file."
            )
        else:
            sum_txt = (
                "Writes a clean *_repaired.pdb copy without modifying the original file. "
                "Any unselected notices below will be marked acknowledged."
            )
        sum_lbl = QLabel(sum_txt, summary_frame)
        sum_lbl.setProperty("role", "muted")
        sum_lbl.setWordWrap(True)
        sum_lay.addWidget(sum_lbl)
        root.addWidget(summary_frame)

        # Checkboxes
        self.cb_missing_atoms = QCheckBox(
            f"Add missing heavy atoms ({len(missing_atoms)} residue(s))",
            self,
        )
        self.cb_missing_atoms.setObjectName("repair_chk_missing_atoms")
        self.cb_missing_atoms.setChecked(bool(missing_atoms))
        self.cb_missing_atoms.setEnabled(bool(missing_atoms))
        root.addWidget(self.cb_missing_atoms)
        if missing_atoms:
            lbl = QLabel(f"    {_preview_list(missing_atoms)}", self)
            lbl.setProperty("role", "muted")
            lbl.setWordWrap(True)
            root.addWidget(lbl)

        self.cb_nonstandard = QCheckBox(
            f"Replace non-standard residues ({len(nonstandard)} residue(s))",
            self,
        )
        self.cb_nonstandard.setObjectName("repair_chk_nonstandard")
        self.cb_nonstandard.setChecked(bool(nonstandard))
        self.cb_nonstandard.setEnabled(bool(nonstandard))
        root.addWidget(self.cb_nonstandard)
        if nonstandard:
            lbl = QLabel(f"    {_preview_list(nonstandard)}", self)
            lbl.setProperty("role", "muted")
            lbl.setWordWrap(True)
            root.addWidget(lbl)

        self.cb_altlocs = QCheckBox(
            f"Resolve alternate conformations / altlocs ({len(altlocs)} residue(s), keep highest occupancy)",
            self,
        )
        self.cb_altlocs.setObjectName("repair_chk_altlocs")
        self.cb_altlocs.setChecked(bool(altlocs))
        self.cb_altlocs.setEnabled(bool(altlocs))
        root.addWidget(self.cb_altlocs)
        if altlocs:
            lbl = QLabel(f"    {_preview_list(altlocs)}", self)
            lbl.setProperty("role", "muted")
            lbl.setWordWrap(True)
            root.addWidget(lbl)

        seg_labels = [
            f"{seg.get('chain', '?')}:{seg.get('position', '?')} ({len(seg.get('residues') or [])} res)"
            for seg in missing_res
        ]
        self.cb_missing_residues = QCheckBox(
            f"Build missing internal loop residues ({len(missing_res)} segment(s) — optional; "
            "unminimized loops may introduce steric clashes)",
            self,
        )
        self.cb_missing_residues.setObjectName("repair_chk_missing_residues")
        self.cb_missing_residues.setChecked(False)
        self.cb_missing_residues.setEnabled(bool(missing_res))
        root.addWidget(self.cb_missing_residues)
        if seg_labels:
            lbl = QLabel(f"    {_preview_list(seg_labels)}", self)
            lbl.setProperty("role", "muted")
            lbl.setWordWrap(True)
            root.addWidget(lbl)

        # Read-only notes for chain breaks / unfixable notices
        notes: list[str] = []
        if chain_breaks:
            notes.append(f"Chain breaks detected ({len(chain_breaks)}) — left untouched unless loops are built:")
            for cb_txt in chain_breaks[:8]:
                notes.append(f"  • {cb_txt}")
            if len(chain_breaks) > 8:
                notes.append(f"  • (+{len(chain_breaks) - 8} more)")
        if not missing_atoms and not nonstandard and not altlocs and not missing_res:
            notes.append("No repairable atom or residue issues detected. Clicking OK will acknowledge current warnings.")

        if notes:
            notes_lbl = QLabel("Notes (acknowledged on OK):", self)
            notes_lbl.setProperty("role", "section_title")
            root.addWidget(notes_lbl)
            notes_view = QPlainTextEdit(self)
            notes_view.setObjectName("repair_notes_view")
            notes_view.setReadOnly(True)
            notes_view.setProperty("mono", True)
            notes_view.setMaximumHeight(110)
            notes_view.setPlainText("\n".join(notes))
            root.addWidget(notes_view)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Apply Selected Fixes")
            ok_btn.setObjectName("repair_btn_apply")
            ok_btn.setProperty("variant", "primary")
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setObjectName("repair_btn_cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def selected_options(self) -> dict[str, bool]:
        """Return the user's selected PDBFixer repair flags."""
        return {
            "add_missing_atoms": bool(self.cb_missing_atoms.isEnabled() and self.cb_missing_atoms.isChecked()),
            "replace_nonstandard": bool(self.cb_nonstandard.isEnabled() and self.cb_nonstandard.isChecked()),
            "resolve_altlocs_first": bool(self.cb_altlocs.isEnabled() and self.cb_altlocs.isChecked()),
            "add_missing_residues": bool(
                self.cb_missing_residues.isEnabled() and self.cb_missing_residues.isChecked()
            ),
        }
