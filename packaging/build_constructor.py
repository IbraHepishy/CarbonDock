"""Cross-platform Conda constructor installer builder for CarbonDock (Win / Linux / macOS)."""

from __future__ import annotations

import argparse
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
) -> Path:
    """Build the local CarbonDock wheel (and optionally download pip dependencies) into staged_dir."""
    root = Path(repo_root)
    sdir = Path(staged_dir) if staged_dir is not None else (root / "packaging" / "constructor" / "staged")
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True, exist_ok=True)

    # Build the CarbonDock wheel without pulling external dependencies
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
        dl_cmd = [
            sys.executable,
            "-m",
            "pip",
            "download",
            "-d",
            str(sdir),
            *PIP_DEPS,
        ]
        res_dl = subprocess.run(dl_cmd, cwd=str(root))
        if res_dl.returncode != 0:
            raise RuntimeError(f"Failed to download offline pip wheels (exit {res_dl.returncode})")
        (sdir / ".offline").write_text("offline\n", encoding="utf-8")

    # On Windows, conda-forge does not ship a vina package; bundle the official AutoDock Vina binary.
    if sys.platform == "win32":
        vina_dest = sdir / "vina.exe"
        try:
            urllib.request.urlretrieve(VINA_WIN_URL, vina_dest)
        except Exception as exc:
            raise RuntimeError(f"Failed to download Windows Vina binary from {VINA_WIN_URL}: {exc}") from exc

    # Conda constructor extra_files only copies individual files, not directories.
    archive_path = sdir / "carbondock-wheels.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for item in sorted(sdir.iterdir()):
            if item.is_file() and item != archive_path:
                zf.write(item, arcname=item.name)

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
        help="Download pip-only dependencies (meeko, dimorphite-dl, pdb2pqr, pyKVFinder, plip) into the installer for offline install",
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
        stage_wheels(REPO_ROOT, staged_dir=staged_dir, offline_wheels=args.offline_wheels)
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
