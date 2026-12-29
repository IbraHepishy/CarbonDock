"""Tests for GitHub update checker, first-start library dialog, Autopilot pocket step 3, and 2D viewers."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch
import urllib.error

import pytest

from carbondock.core.autopilot import evaluate_autopilot_plan
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import BoxMode, DockingBox, Project, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.project_io import create_project_dirs
from carbondock.core.updater import check_for_github_update, is_newer_version, parse_semver


_HOLO_PDB = (
    "ATOM      1  CA  ALA A  10       0.000   0.000   0.000  1.00 20.00           C\n"
    "HETATM    2  C1  AQ4 A 999      10.000  10.000  10.000  1.00 20.00           C\n"
    "HETATM    3  C2  AQ4 A 999      11.200  10.000  10.000  1.00 20.00           C\n"
    "END\n"
)

_APO_PDB = (
    "ATOM      1  CA  ALA A  10       0.000   0.000   0.000  1.00 20.00           C\n"
    "ATOM      2  CA  GLY A  11       3.800   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)


@pytest.mark.unit
def test_updater_semver_and_mocked_github_release() -> None:
    assert parse_semver("v1.3.0") == (1, 3, 0)
    assert parse_semver("2.0") == (2, 0)
    assert is_newer_version("v1.4.0", "1.3.0") is True
    assert is_newer_version("1.3.0", "v1.3.0") is False
    assert is_newer_version("1.2.9", "1.3.0") is False

    body = json.dumps(
        {
            "tag_name": "v9.9.0",
            "name": "CarbonDock v9.9.0",
            "html_url": "https://github.com/IbraHepishy/CarbonDock/releases/tag/v9.9.0",
            "body": "Test release notes",
            "published_at": "2026-12-29T00:00:00Z",
        }
    ).encode("utf-8")

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            self.close()

    with patch("urllib.request.urlopen", return_value=_FakeResp(body)):
        res = check_for_github_update("1.3.0")
    assert res.update_available is True
    assert res.latest_version == "9.9.0"
    assert res.error == ""
    assert "v9.9.0" in res.release_url

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
        err_res = check_for_github_update("1.3.0")
    assert err_res.update_available is False
    assert err_res.error


@pytest.mark.unit
def test_resolve_pill_collisions_produces_zero_overlaps() -> None:
    from carbondock.gui.viewers.diagram_2d_utils import resolve_pill_collisions

    # Place 12 pills deliberately stacked on top of each other near the origin
    centers = [(10.0, 10.0)] * 12
    sizes = [(92.0, 30.0)] * 12
    bounds = (-280.0, -200.0, 280.0, 200.0)
    excl = (-65.0, -45.0, 65.0, 45.0)
    out = resolve_pill_collisions(centers, sizes, bounds, exclusion_rect=excl, margin=6.0, iterations=120)
    assert len(out) == 12
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            dx = abs(out[i][0] - out[j][0])
            dy = abs(out[i][1] - out[j][1])
            assert dx >= 92.0 or dy >= 30.0, f"Overlap between {i} and {j}: {out[i]} vs {out[j]}"


@pytest.mark.gui
def test_qtbot_autopilot_pocket_step3_and_modes(qtbot, tmp_path: Path) -> None:
    from carbondock.gui.shell.basic_autopilot import BasicAutopilotWidget

    cfg = CarbonDockConfig()
    widget = BasicAutopilotWidget(cfg, ToolRegistry())
    qtbot.addWidget(widget)
    try:
        assert widget.pocket_mode_combo.objectName() == "basic_pocket_mode_combo"

        # 1. Holo receptor defaults to co-crystal ligand mode
        holo = tmp_path / "holo.pdb"
        holo.write_text(_HOLO_PDB, encoding="utf-8")
        proj_holo = Project(name="HoloP", location=tmp_path, target=Receptor(name="holo", source_path=holo))
        create_project_dirs(proj_holo)
        widget.set_project(proj_holo)
        assert widget.pocket_mode_combo.currentData() == "hetero"
        assert not widget.pocket_hetero_panel.isHidden()

        # Switch to custom box mode and verify plan honors it
        idx_custom = widget.pocket_mode_combo.findData("custom")
        widget.pocket_mode_combo.setCurrentIndex(idx_custom)
        widget.basic_cx_spin.setValue(12.5)
        widget.basic_cy_spin.setValue(-4.0)
        widget.basic_cz_spin.setValue(8.0)
        pmode, box, _back, _rk = widget.pocket_selection_config()
        assert pmode == "custom" and box is not None
        assert box.mode == BoxMode.CUSTOM and box.center == (12.5, -4.0, 8.0)
        proj_holo.target_box = box
        plan = evaluate_autopilot_plan(proj_holo, ToolRegistry(), preset="balanced", config=cfg)
        assert plan.box_mode == BoxMode.CUSTOM.value

        # Switch to residue mode
        idx_res = widget.pocket_mode_combo.findData("residue")
        widget.pocket_mode_combo.setCurrentIndex(idx_res)
        widget.basic_residue_edit.setText("A:ALA:10")
        rmode, rbox, _rb, _rr = widget.pocket_selection_config()
        assert rmode == "residue" and rbox is not None and rbox.selection == "A:ALA:10"
        proj_holo.target_box = rbox
        plan_r = evaluate_autopilot_plan(proj_holo, ToolRegistry(), preset="balanced", config=cfg)
        assert plan_r.box_mode == BoxMode.RESIDUES.value

        # 2. Apo receptor disables co-crystal and selects auto-pocket
        apo = tmp_path / "apo.pdb"
        apo.write_text(_APO_PDB, encoding="utf-8")
        proj_apo = Project(name="ApoP", location=tmp_path, target=Receptor(name="apo", source_path=apo))
        create_project_dirs(proj_apo)
        widget.set_project(proj_apo)
        assert widget.pocket_mode_combo.currentData() == "auto"
        assert not widget.pocket_auto_panel.isHidden()
        assert "No co-crystal" in widget.pocket_summary_lbl.text()
    finally:
        widget.close()
        widget.deleteLater()


@pytest.mark.gui
def test_qtbot_pocket_2d_drag_and_reset(qtbot, tmp_path: Path) -> None:
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from carbondock.chemistry.structure import StructureInfo
    from carbondock.gui.viewers.pocket_diagram_2d import PocketDiagram2DWidget

    pdb = tmp_path / "pk.pdb"
    lines = []
    for i, resn in enumerate(("ALA", "GLY", "VAL", "LEU", "SER", "ASP")):
        lines.append(
            f"ATOM  {i+1:5d}  CA  {resn} A {i+10:3d}      {i*2.0:6.3f}   0.000   0.000  1.00 20.00           C\n"
        )
    lines.append("END\n")
    pdb.write_text("".join(lines), encoding="utf-8")

    w = PocketDiagram2DWidget()
    w.resize(520, 320)
    w.show()
    qtbot.addWidget(w)
    qtbot.waitExposed(w)
    try:
        info = StructureInfo(pdb)
        box = DockingBox(mode=BoxMode.CUSTOM, center=(5.0, 0.0, 0.0), size=(22.0, 22.0, 22.0))
        w.set_pocket_context(info, box=box)
        w.canvas.grab()
        assert len(w.canvas._hit_boxes) >= 3
        first_rect, _res = w.canvas._hit_boxes[0]
        start_pt = first_rect.center()
        end_pt = QPointF(start_pt.x() + 42.0, start_pt.y() + 24.0)
        for etype, pt, btn, btns in (
            (QEvent.Type.MouseButtonPress, start_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, end_pt, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, end_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
        ):
            ev = QMouseEvent(etype, pt, pt, btn, btns, Qt.KeyboardModifier.NoModifier)
            w.canvas.event(ev)
        assert len(w.canvas._custom_offsets) == 1
        w.canvas.reset_layout()
        assert len(w.canvas._custom_offsets) == 0
    finally:
        w.close()
        w.deleteLater()


@pytest.mark.gui
def test_qtbot_startup_environment_dialog(qtbot, tmp_path: Path) -> None:
    from carbondock.gui.dialogs.startup_check_dialog import StartupEnvironmentDialog, inspect_startup_components

    cfg = CarbonDockConfig()
    tools = ToolRegistry()
    data = inspect_startup_components(cfg, tools)
    assert len(data["required"]) >= 5
    assert len(data["optional"]) >= 5

    dlg = StartupEnvironmentDialog(cfg, tools)
    qtbot.addWidget(dlg)
    try:
        assert dlg.required_table.rowCount() == len(data["required"])
        assert dlg.optional_table.rowCount() == len(data["optional"])
        dlg.show_again_cb.setChecked(False)
        with patch.object(cfg, "save") as mock_save:
            dlg.accept()
        assert cfg.ui.first_run_check_done is True
        mock_save.assert_called_once()
    finally:
        dlg.close()
        dlg.deleteLater()


@pytest.mark.gui
def test_mainwindow_startup_does_not_eagerly_import_prolif_or_mdanalysis() -> None:
    """Ensure MainWindow startup probes optional tools via find_spec without importing prolif/MDAnalysis."""
    import os
    import subprocess
    import sys

    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env.pop("PYTEST_CURRENT_TEST", None)
    code = (
        "import sys\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from carbondock.core.config import CarbonDockConfig\n"
        "from carbondock.gui.main_window import MainWindow\n"
        "app = QApplication([])\n"
        "w = MainWindow(config=CarbonDockConfig())\n"
        "w.close()\n"
        "assert 'prolif' not in sys.modules, 'prolif was eagerly imported at startup'\n"
        "assert 'MDAnalysis' not in sys.modules, 'MDAnalysis was eagerly imported at startup'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"Startup probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "MDAnalysis.topology.tables" not in proc.stderr, proc.stderr
