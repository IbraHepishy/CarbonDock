"""Guided 8-step workflow panel widgets for CarbonDock."""

from carbondock.gui.steps.step1_project import ProjectStepWidget
from carbondock.gui.steps.step2_engines import EnginesStepWidget
from carbondock.gui.steps.step3_receptor import ReceptorStepWidget
from carbondock.gui.steps.step4_ligands import LigandsStepWidget
from carbondock.gui.steps.step5_prep import PrepQCStepWidget
from carbondock.gui.steps.step6_pocket import PocketBoxStepWidget
from carbondock.gui.steps.step7_run import RunDockingStepWidget

__all__ = [
    "ProjectStepWidget",
    "EnginesStepWidget",
    "ReceptorStepWidget",
    "LigandsStepWidget",
    "PrepQCStepWidget",
    "PocketBoxStepWidget",
    "RunDockingStepWidget",
]
