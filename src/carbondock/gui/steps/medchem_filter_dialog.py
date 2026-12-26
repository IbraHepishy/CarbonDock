"""MedChem library filter dialog extracted from Step 4 (Ligands)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from carbondock.chemistry.filters import FilterCriteria
from carbondock.core.config import CarbonDockConfig


class _MedChemFilterDialog(QDialog):
    """Enhanced Lipinski / Veber / QED / Fsp3 / PAINS / Brenk filter dialog."""

    def __init__(self, parent: QWidget | None = None, defaults: CarbonDockConfig | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("MedChem Library Filter")
        layout = QVBoxLayout(self)
        form = QFormLayout()

        flt = defaults.medchem_filter if defaults is not None else None
        self.max_mw = QDoubleSpinBox(self)
        self.max_mw.setRange(50.0, 5000.0)
        self.max_mw.setValue(flt.max_mw if flt else 500.0)
        self.max_logp = QDoubleSpinBox(self)
        self.max_logp.setRange(-5.0, 20.0)
        self.max_logp.setValue(flt.max_logp if flt else 5.0)
        self.max_hbd = QSpinBox(self)
        self.max_hbd.setRange(0, 50)
        self.max_hbd.setValue(flt.max_hbd if flt else 5)
        self.max_hba = QSpinBox(self)
        self.max_hba.setRange(0, 50)
        self.max_hba.setValue(flt.max_hba if flt else 10)
        self.max_rot = QSpinBox(self)
        self.max_rot.setRange(0, 100)
        self.max_rot.setValue(flt.max_rot_bonds if flt else 10)
        self.max_ha = QSpinBox(self)
        self.max_ha.setRange(1, 500)
        self.max_ha.setValue(flt.max_heavy_atoms if flt else 100)
        self.min_qed = QDoubleSpinBox(self)
        self.min_qed.setRange(0.0, 1.0)
        self.min_qed.setSingleStep(0.05)
        self.min_qed.setValue(flt.min_qed if flt else 0.0)
        self.min_fsp3 = QDoubleSpinBox(self)
        self.min_fsp3.setRange(0.0, 1.0)
        self.min_fsp3.setSingleStep(0.05)
        self.min_fsp3.setValue(flt.min_fsp3 if flt else 0.0)
        self.exclude_pains = QCheckBox("Exclude PAINS structural alerts", self)
        self.exclude_pains.setChecked(flt.exclude_pains if flt else False)
        self.exclude_brenk = QCheckBox("Exclude Brenk structural alerts", self)
        self.exclude_brenk.setChecked(flt.exclude_brenk if flt else False)

        form.addRow("Max MW:", self.max_mw)
        form.addRow("Max LogP:", self.max_logp)
        form.addRow("Max HBD:", self.max_hbd)
        form.addRow("Max HBA:", self.max_hba)
        form.addRow("Max Rotatable Bonds:", self.max_rot)
        form.addRow("Max Heavy Atoms:", self.max_ha)
        form.addRow("Min QED (0 = off):", self.min_qed)
        form.addRow("Min Fsp3 (0 = off):", self.min_fsp3)
        form.addRow(self.exclude_pains)
        form.addRow(self.exclude_brenk)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def criteria(self) -> FilterCriteria:
        return FilterCriteria(
            max_mw=self.max_mw.value(),
            max_logp=self.max_logp.value(),
            max_hbd=self.max_hbd.value(),
            max_hba=self.max_hba.value(),
            max_rot_bonds=self.max_rot.value(),
            max_heavy_atoms=self.max_ha.value(),
            min_qed=self.min_qed.value() if self.min_qed.value() > 0 else None,
            min_fsp3=self.min_fsp3.value() if self.min_fsp3.value() > 0 else None,
            exclude_pains=self.exclude_pains.isChecked(),
            exclude_brenk=self.exclude_brenk.isChecked(),
        )
