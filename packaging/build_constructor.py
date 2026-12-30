"""Cross-platform Conda constructor installer builder for CarbonDock (Win / Linux / macOS)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RECIPE_DIR = REPO_ROOT / "packaging" / "constructor"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist" / "installers"
VINA_WIN_URL = "https://github.com/forlilab/AutoDock-Vina/releases/download/v1.2.7/vina_1.2.7_win.exe"

QT_PIP_DEPS: tuple[str, ...] = ("PySide6-WebEngine>=6.6",)

CHEM_NO_DEPS: tuple[str, ...] = (
    "meeko>=0.5",
    "dimorphite-dl>=1.3",
    "loguru>=0.7.2,<0.8",
    "pdb2pqr>=3.6",
    "mmcif-pdbx>=1.1.2",
    "propka>=3.5",
    "typing-extensions>=4.8",
    "pyKVFinder>=0.6",
    "tomlkit>=0.14.0",
    "plip>=2.3.0",
)

WIN_EXTRA_NO_DEPS: tuple[str, ...] = (
    "colorama>=0.3.4",
    "win32-setctime>=1.0.0",
)

# Backward-compatible export of the core pure-pip chemistry dependencies
PIP_DEPS: tuple[str, ...] = (
    "meeko>=0.5",
    "dimorphite-dl>=1.3",
    "pdb2pqr>=3.6",
    "pyKVFinder>=0.6",
    "plip>=2.3.0",
)


def _platform_tag() -> str:
    if sys.platform == "win32":
        return "win"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def build_constructor_command(
    recipe_dir: Path | str | None = None,
    output_dir: Path | str | None = None,
    platform_tag: str | None = None,
) -> list[str]:
    """Return the `constructor` CLI command for building a native CarbonDock installer."""
    _ = platform_tag or _platform_tag()
    rdir = Path(recipe_dir) if recipe_dir is not None else DEFAULT_RECIPE_DIR
    odir = Path(output_dir) if output_dir is not None else DEFAULT_OUTPUT_DIR
    return [
        "constructor",
        str(rdir),
        f"--output-dir={odir}",
    ]


def stage_wheels(
    repo_root: Path | str = REPO_ROOT,
    staged_dir: Path | str | None = None,
    offline_wheels: bool = False,
    extra_bin_dir: Path | str | None = None,
) -> Path:
    """Build the local CarbonDock wheel and stage lean offline wheels + native binaries."""
    root = Path(repo_root)
    sdir = Path(staged_dir) if staged_dir is not None else (root / "packaging" / "constructor" / "staged")
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True, exist_ok=True)

    wheel_cmd = [
        sys.executable,
        "-m",
        "pip",
        "wheel",
        str(root),
        "--no-deps",
        "--no-build-isolation",
        "-w",
        str(sdir),
    ]
    res = subprocess.run(wheel_cmd, cwd=str(root))
    if res.returncode != 0:
        raise RuntimeError(f"Failed to build CarbonDock wheel (exit {res.returncode})")

    if offline_wheels:
        # 1) Official PyPI PySide6-WebEngine + Essentials + shiboken6 (no PySide6-Pdf, no LLVM/Clang)
        res_qt = subprocess.run(
            [sys.executable, "-m", "pip", "download", "--only-binary=:all:", "-d", str(sdir), *QT_PIP_DEPS],
            cwd=str(root),
        )
        if res_qt.returncode != 0:
            raise RuntimeError(f"Failed to download PySide6 wheels (exit {res_qt.returncode})")

        # 2) Pure-pip chemistry packages downloaded with --no-deps to avoid duplicating conda numpy/scipy/rdkit
        no_deps = list(CHEM_NO_DEPS)
        if sys.platform == "win32":
            no_deps.extend(WIN_EXTRA_NO_DEPS)
        res_chem = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--no-deps",
                "--only-binary=:all:",
                "-d",
                str(sdir),
                *no_deps,
            ],
            cwd=str(root),
        )
        if res_chem.returncode != 0:
            raise RuntimeError(f"Failed to download offline chemistry wheels (exit {res_chem.returncode})")
        (sdir / ".offline").write_text("offline\n", encoding="utf-8")

    # On Windows, conda-forge does not ship vina; bundle the official AutoDock Vina binary.
    if sys.platform == "win32":
        vina_dest = sdir / "vina.exe"
        try:
            urllib.request.urlretrieve(VINA_WIN_URL, vina_dest)
        except Exception as exc:
            raise RuntimeError(f"Failed to download Windows Vina binary from {VINA_WIN_URL}: {exc}") from exc

    # Optional pre-built native docking binaries (e.g., CI-compiled autodock4 / autogrid4)
    raw_extra = extra_bin_dir if extra_bin_dir is not None else os.environ.get("CARBONDOCK_EXTRA_BIN_DIR")
    extra_path = Path(raw_extra) if raw_extra else None
    if extra_path is not None and extra_path.is_dir():
        bin_stage = sdir / "bin"
        bin_stage.mkdir(parents=True, exist_ok=True)
        for item in sorted(extra_path.iterdir()):
            if item.is_file():
                shutil.copy2(item, bin_stage / item.name)

    # Conda constructor extra_files only copies individual files, not directories.
    archive_path = sdir / "carbondock-wheels.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for item in sorted(sdir.rglob("*")):
            if item.is_file() and item != archive_path:
                zf.write(item, arcname=item.relative_to(sdir).as_posix())

    return sdir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build native CarbonDock installer via Conda constructor")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output directory for built installers (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--offline-wheels",
        action="store_true",
        help="Download lean PySide6 + pure-pip chemistry wheels into the installer for offline install",
    )
    parser.add_argument(
        "--extra-bin-dir",
        type=Path,
        default=None,
        help="Optional directory of pre-built native binaries (e.g., autodock4, autogrid4) to bundle",
    )
    parser.add_argument(
        "--skip-wheel",
        action="store_true",
        help="Skip building/staging wheels into packaging/constructor/staged/",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print constructor command without running",
    )
    args = parser.parse_args(argv)

    staged_dir = DEFAULT_RECIPE_DIR / "staged"
    if not args.skip_wheel and not args.dry_run:
        stage_wheels(
            REPO_ROOT,
            staged_dir=staged_dir,
            offline_wheels=args.offline_wheels,
            extra_bin_dir=args.extra_bin_dir,
        )
    elif args.dry_run and not args.skip_wheel:
        print(f"Would stage wheels in: {staged_dir} (offline_wheels={args.offline_wheels})")

    cmd = build_constructor_command(recipe_dir=DEFAULT_RECIPE_DIR, output_dir=args.output_dir)
    print("Command:", " ".join(cmd))
    if args.dry_run:
        return 0

    if shutil.which("constructor") is None:
        print(
            "Error: 'constructor' is not installed. Install with: conda install -c conda-forge constructor",
            file=sys.stderr,
        )
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.call(cmd, cwd=str(REPO_ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
