"""Cross-platform PyInstaller build helper for CarbonDock (Windows / Linux / macOS)."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
_EXCLUDED_BINARIES = frozenset({"gnina", "gnina.exe"})


def _platform_tag() -> str:
    if sys.platform == "win32":
        return "win"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def build_pyinstaller_command(
    onefile: bool = False,
    name: str = "CarbonDock",
    platform_tag: str | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    plat_tag = platform_tag or _platform_tag()
    entry = root / "src" / "carbondock" / "__main__.py"
    ad4zn_dat = root / "src" / "carbondock" / "data" / "AD4Zn.dat"
    sep = ";" if plat_tag == "win" else ":"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        f"--name={name}",
        f"--paths={root / 'src'}",
        "--onefile" if onefile else "--onedir",
    ]
    icon_png = root / "src" / "carbondock" / "data" / "carbondock_icon.png"
    icon_ico = root / "src" / "carbondock" / "data" / "carbondock_icon.ico"
    if ad4zn_dat.is_file():
        cmd.append(f"--add-data={ad4zn_dat}{sep}carbondock/data")
    if icon_png.is_file():
        cmd.append(f"--add-data={icon_png}{sep}carbondock/data")
    if icon_ico.is_file():
        cmd.append(f"--add-data={icon_ico}{sep}carbondock/data")
    data_dir = root / "src" / "carbondock" / "data"
    if data_dir.is_dir():
        for svg_file in sorted(data_dir.glob("*.svg")):
            cmd.append(f"--add-data={svg_file}{sep}carbondock/data")

    # Bundle platform binaries placed in bin/<platform>/ (e.g. vina, smina, autodock4, autogrid4),
    # intentionally excluding gnina/gnina.exe due to its large footprint.
    plat_bin_dir = root / "bin" / plat_tag
    if plat_bin_dir.is_dir():
        for bin_file in sorted(plat_bin_dir.iterdir()):
            if not bin_file.is_file():
                continue
            if bin_file.name.lower() in _EXCLUDED_BINARIES:
                continue
            cmd.append(f"--add-binary={bin_file}{sep}bin/{plat_tag}")

    if plat_tag == "win" and icon_ico.is_file():
        cmd.append(f"--icon={icon_ico}")
    elif plat_tag != "win" and icon_png.is_file():
        cmd.append(f"--icon={icon_png}")

    cmd.append(str(entry))
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone CarbonDock bundle via PyInstaller")
    parser.add_argument("--onefile", action="store_true", help="Create a single-file executable")
    parser.add_argument("--name", default="CarbonDock", help="Output application name (default: CarbonDock)")
    parser.add_argument("--dry-run", action="store_true", help="Print PyInstaller command without running")
    args = parser.parse_args(argv)

    cmd = build_pyinstaller_command(onefile=args.onefile, name=args.name)
    print("Command:", " ".join(cmd))
    if args.dry_run:
        return 0
    if shutil.which("pyinstaller") is None:
        try:
            import PyInstaller  # noqa: F401
        except ImportError:
            print("Error: PyInstaller is not installed. Run: pip install pyinstaller", file=sys.stderr)
            return 1
    return subprocess.call(cmd, cwd=str(REPO_ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
