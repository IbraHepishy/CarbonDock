"""Cross-platform unit tests for the Windows private WSL2 GNINA/fpocket runtime & bridge."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from carbondock.chemistry.pocket_backends import detect_pockets_fpocket
from carbondock.core.config import CarbonDockConfig
from carbondock.core.models import DockingBox, LigandItem, Receptor
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import TaskResult
from carbondock.core.wsl_bridge import (
    GNINA_WSL_BIN,
    WSL_DISTRO_NAME,
    build_wsl_exec_command,
    install_wsl_gnina_runtime,
    is_wsl_uri,
    make_wsl_uri,
    parse_wsl_uri,
    uninstall_wsl_gnina_runtime,
    win_to_wsl_path,
)
from carbondock.engines.base import DockingJob
from carbondock.engines.gnina_engine import GninaEngine


@pytest.mark.unit
def test_wsl_uri_helpers_and_path_translation() -> None:
    uri = make_wsl_uri(WSL_DISTRO_NAME, GNINA_WSL_BIN)
    assert uri == "wsl://CarbonDock-GNINA/opt/carbondock/bin/gnina"
    assert is_wsl_uri(uri)
    assert is_wsl_uri(r"wsl:\CarbonDock-GNINA\opt\carbondock\bin\gnina")
    assert not is_wsl_uri("/usr/bin/gnina")
    assert not is_wsl_uri(r"C:\tools\gnina.exe")

    assert parse_wsl_uri(uri) == ("CarbonDock-GNINA", "/opt/carbondock/bin/gnina")
    assert parse_wsl_uri(r"wsl:\CarbonDock-GNINA\opt\carbondock\bin\gnina") == (
        "CarbonDock-GNINA",
        "/opt/carbondock/bin/gnina",
    )

    assert win_to_wsl_path(r"C:\Users\Dr Smith\dock\lig.pdbqt") == "/mnt/c/Users/Dr Smith/dock/lig.pdbqt"
    assert win_to_wsl_path("D:/Projects/rec.pdbqt") == "/mnt/d/Projects/rec.pdbqt"
    assert win_to_wsl_path("/tmp/already_posix.pdb") == "/tmp/already_posix.pdb"
    with pytest.raises(ValueError, match="UNC"):
        win_to_wsl_path(r"\\server\share\file.pdbqt")

    cmd = build_wsl_exec_command("CarbonDock-GNINA", ["/opt/carbondock/bin/gnina", "--help"], cwd_wsl="/mnt/c/work")
    assert cmd[:4] == ["wsl.exe", "-d", "CarbonDock-GNINA", "--cd"]
    assert "/mnt/c/work" in cmd
    assert "--exec" in cmd
    assert "LD_LIBRARY_PATH=/usr/lib/wsl/lib" in cmd


@pytest.mark.unit
def test_tool_registry_and_engines_bridge_wsl_uris(tmp_path: Path) -> None:
    cfg = CarbonDockConfig()
    cfg.tool_paths["gnina"] = make_wsl_uri(WSL_DISTRO_NAME, GNINA_WSL_BIN)
    cfg.tool_paths["fpocket"] = make_wsl_uri(WSL_DISTRO_NAME, "/usr/bin/fpocket")
    reg = ToolRegistry.from_config(cfg)

    assert reg.resolve_wsl_tool("gnina") == (WSL_DISTRO_NAME, GNINA_WSL_BIN)
    assert reg.describe_tool("gnina") == "wsl://CarbonDock-GNINA/opt/carbondock/bin/gnina"
    assert reg.missing_tools(["gnina", "fpocket"]) == []

    # Verify GninaEngine wraps WSL2 command cleanly
    rec = Receptor(name="EGFR", source_path=tmp_path / "rec.pdb", prepared_pdbqt=tmp_path / "rec.pdbqt")
    lig = LigandItem(id="lig1", name="Erlotinib", source_path=tmp_path / "l.sdf", format="sdf", prepared_pdbqt=tmp_path / "l.pdbqt")
    job = DockingJob(
        ligand=lig,
        receptor=rec,
        box=DockingBox(center=(1.0, 2.0, 3.0), size=(20.0, 20.0, 20.0)),
        output_dir=tmp_path / "out",
    )
    engine = GninaEngine(tools=reg, cnn_scoring="rescore")
    cmd = engine.build_command(job)
    assert cmd[0] == "wsl.exe"
    assert GNINA_WSL_BIN in cmd
    assert "LD_LIBRARY_PATH=/usr/lib/wsl/lib" in cmd
    assert "--cnn_scoring" in cmd and "rescore" in cmd

    # Verify fpocket backend bridges through WSL2 without executing native binary
    pdb_file = tmp_path / "rec.pdb"
    pdb_file.write_text("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\nEND\n", encoding="utf-8")
    seen_cmds: list[list[str]] = []

    def _fake_run(_self, spec, **_kwargs):
        seen_cmds.append(list(spec.command or []))
        return TaskResult(name=spec.name, returncode=0)

    with patch("carbondock.chemistry.pocket_backends.TaskRunner.run", _fake_run):
        pockets = detect_pockets_fpocket(pdb_file, tools=reg)
    assert pockets == []
    assert seen_cmds and seen_cmds[0][0] == "wsl.exe"
    assert "/usr/bin/fpocket" in seen_cmds[0]


@pytest.mark.unit
def test_mocked_install_and_uninstall_wsl_runtime(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    state = {"imported": False}

    def _fake_run_raw(cmd: list[str], timeout: float = 120.0):
        calls.append(list(cmd))
        if cmd[:2] == ["wsl.exe", "--status"]:
            return 0, "Default Version: 2"
        if cmd[:3] == ["wsl.exe", "-l", "-q"]:
            return 0, (WSL_DISTRO_NAME if state["imported"] else "")
        if cmd[:2] == ["wsl.exe", "--import"]:
            state["imported"] = True
            return 0, "Imported"
        return 0, "gnina v1.3.3"

    def _fake_dl(_url: str, dest: Path, _cb, _ev) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"fake")
        return dest

    with patch("carbondock.core.wsl_bridge._run_raw", side_effect=_fake_run_raw), \
         patch("carbondock.core.wsl_bridge.shutil.which", return_value="wsl.exe"), \
         patch("carbondock.core.wsl_bridge.resolve_latest_gnina_url", return_value=("https://example/gnina", "v1.3.3")):
        info = install_wsl_gnina_runtime(tmp_path / "wsl_root", include_fpocket=True, download_fn=_fake_dl)

    assert info["distro"] == WSL_DISTRO_NAME
    assert info["gnina_uri"] == "wsl://CarbonDock-GNINA/opt/carbondock/bin/gnina"
    assert info["fpocket_uri"] == "wsl://CarbonDock-GNINA/usr/bin/fpocket"
    assert any("--import" in c for c in calls)

    with patch("carbondock.core.wsl_bridge._run_raw", return_value=(0, "")), \
         patch("carbondock.core.wsl_bridge.shutil.which", return_value="wsl.exe"):
        assert uninstall_wsl_gnina_runtime(WSL_DISTRO_NAME, install_dir=tmp_path / "wsl_root") is True
