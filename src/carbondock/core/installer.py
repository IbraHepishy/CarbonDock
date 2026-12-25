"""Cross-platform engine and optional plugin installer for CarbonDock's Environment tab & CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
from typing import Callable
import urllib.error
import urllib.request
import zipfile

from carbondock.core.config import CarbonDockConfig, get_default_config_path
from carbondock.core.paths import ToolRegistry


OutputCallback = Callable[[str], None]


def get_tools_install_dir() -> Path:
    """Return the user-writable directory for downloaded external binaries."""
    return get_default_config_path().parent / "tools"


def get_plugins_install_dir() -> Path:
    """Return the user-writable directory for isolated optional plugin environments."""
    return get_default_config_path().parent / "plugins"


@dataclass(frozen=True)
class InstallPlan:
    """Actionable installation plan shown to the user before executing."""

    key: str
    display_name: str
    supported: bool
    method: str  # "pip" | "conda" | "github_release" | "isolated_venv" | "manual"
    command: list[str] = field(default_factory=list)
    download_url: str = ""
    target_path: Path | None = None
    description: str = ""
    notes: str = ""


@dataclass
class InstallResult:
    """Structured outcome returned by install_component."""

    key: str
    ok: bool
    method: str
    installed_path: Path | None = None
    message: str = ""
    error: str = ""


# Known official release URLs (user is always shown URL & asked for confirmation before download)
_VINA_URLS: dict[str, str] = {
    "win32": "https://github.com/forlilab/AutoDock-Vina/releases/download/v1.2.7/vina_1.2.7_win.exe",
    "linux": "https://github.com/forlilab/AutoDock-Vina/releases/download/v1.2.7/vina_1.2.7_linux_x86_64",
    "darwin": "https://github.com/forlilab/AutoDock-Vina/releases/download/v1.2.7/vina_1.2.7_mac_x86_64",
}
_SMINA_URLS: dict[str, str] = {
    "linux": "https://sourceforge.net/projects/smina/files/smina.static/download",
    "darwin": "https://sourceforge.net/projects/smina/files/smina.osx.12/download",
}
_GNINA_URLS: dict[str, str] = {
    "linux": "https://github.com/gnina/gnina/releases/latest/download/gnina",
}
_P2RANK_URL = "https://github.com/rdk/p2rank/releases/download/2.4.2/p2rank_2.4.2.tar.gz"

_PIP_PACKAGES: dict[str, tuple[str, str, str]] = {
    "gemmi": ("Gemmi (mmCIF Parser)", "gemmi>=0.6", "Enables native mmCIF/CIF parsing and Meeko."),
    "posebusters": ("PoseBusters (Pose QC)", "posebusters>=0.3", "Adds physical plausibility checks for docked poses."),
    "spyrmsd": ("spyrmsd (Symmetry RMSD)", "spyrmsd>=0.7", "Adds symmetry-corrected heavy-atom RMSD calculations."),
    "dimorphite-dl": ("Dimorphite-DL (pH Protomers)", "dimorphite-dl>=1.3", "Enables physiological pH ligand protonation state enumeration."),
    "meeko": ("Meeko", "meeko>=0.5", "AutoDock/Vina ligand & receptor parameterization with SMILES metadata."),
    "plip": ("PLIP", "plip>=2.3.0", "Protein-Ligand Interaction Profiler."),
    "prolif": ("ProLIF (Optional IFP)", "prolif>=2.0", "Optional MDAnalysis-backed interaction fingerprinting backend alongside PLIP."),
    "pyKVFinder": ("pyKVFinder", "pyKVFinder>=0.6", "Fast cavity/pocket detection backend."),
    "pdb2pqr": ("PDB2PQR / PROPKA", "pdb2pqr>=3.6", "Protein titration and protonation at target pH."),
    "scipy": ("SciPy", "scipy>=1.11", "Required by Meeko's mk_prepare_receptor for receptor PDBQT generation."),
    "PySide6-WebEngine": ("PySide6 WebEngine", "PySide6-WebEngine>=6.6", "Enables embedded offline 3Dmol.js viewer inside the GUI."),
}

INSTALLABLE_KEYS: tuple[str, ...] = (
    "vina",
    "smina",
    "gnina",
    "autodock4",
    "autogrid4",
    "fpocket",
    "p2rank",
    "gemmi",
    "posebusters",
    "spyrmsd",
    "dimorphite-dl",
    "pdbfixer",
    "admet-ai",
    "meeko",
    "plip",
    "prolif",
    "pyKVFinder",
    "pdb2pqr",
    "scipy",
    "PySide6-WebEngine",
)


def _find_conda_exe() -> str | None:
    return shutil.which("mamba") or shutil.which("conda")


def _active_conda_prefix() -> str | None:
    return os.environ.get("CONDA_PREFIX") or (str(Path(sys.executable).resolve().parent) if (Path(sys.executable).resolve().parent / "conda-meta").is_dir() else None)


def build_install_plan(key: str, *, platform_name: str | None = None) -> InstallPlan:
    """Build a transparent, OS-aware installation plan for an engine, package, or plugin."""
    plat = platform_name or sys.platform
    tools_dir = get_tools_install_dir()
    plugins_dir = get_plugins_install_dir()

    if key == "PySide6-WebEngine":
        prefix = _active_conda_prefix()
        if prefix:
            conda = _find_conda_exe() or "conda"
            cmd = [conda, "install", "-y", "-c", "conda-forge", "qt6-webengine", "-p", prefix]
            return InstallPlan(
                key=key,
                display_name="Qt6 WebEngine (conda-forge)",
                supported=True,
                method="conda",
                command=cmd,
                description="Enables embedded offline 3Dmol.js viewport matching your Conda Qt6 ABI.",
                notes="Installs conda-forge qt6-webengine into the active Conda environment (avoids system Qt6 ABI mismatches).",
            )
        return InstallPlan(
            key=key,
            display_name="PySide6 WebEngine",
            supported=True,
            method="pip",
            command=[sys.executable, "-m", "pip", "install", "PySide6-WebEngine>=6.6"],
            description="Enables embedded offline 3Dmol.js viewer inside the GUI.",
            notes=f"Installs PySide6-WebEngine>=6.6 into {sys.executable}.",
        )

    if key in _PIP_PACKAGES:
        label, spec, desc = _PIP_PACKAGES[key]
        cmd = [sys.executable, "-m", "pip", "install", spec]
        return InstallPlan(
            key=key,
            display_name=label,
            supported=True,
            method="pip",
            command=cmd,
            description=desc,
            notes=f"Installs {spec} into the current Python environment ({sys.executable}).",
        )

    if key == "vina":
        url = _VINA_URLS.get(plat, "")
        exe_name = "vina.exe" if plat == "win32" else "vina"
        return InstallPlan(
            key=key,
            display_name="AutoDock Vina 1.2.7",
            supported=bool(url),
            method="github_release",
            download_url=url,
            target_path=tools_dir / "vina" / exe_name,
            description="Official AutoDock Vina 1.2.7 standalone executable.",
            notes="Downloads directly from the official forlilab/AutoDock-Vina GitHub release.",
        )

    if key == "smina":
        if plat == "win32":
            return InstallPlan(
                key=key,
                display_name="Smina",
                supported=False,
                method="manual",
                description="Smina standalone executable.",
                notes="No official native Windows binary is published. On Windows, use WSL2 or browse to a custom build.",
            )
        url = _SMINA_URLS.get(plat, "")
        return InstallPlan(
            key=key,
            display_name="Smina",
            supported=bool(url),
            method="github_release",
            download_url=url,
            target_path=tools_dir / "smina" / "smina",
            description="Official Smina static binary (SourceForge).",
            notes="Marked executable automatically on Linux/macOS and saved to config.json.",
        )

    if key == "gnina":
        if plat != "linux":
            return InstallPlan(
                key=key,
                display_name="GNINA (CNN Docking)",
                supported=False,
                method="manual",
                description="GNINA deep-learning docking engine.",
                notes="Official prebuilt GNINA binaries are Linux-only (CUDA/CPU). On Windows/macOS, use WSL2/Docker or browse to a custom binary.",
            )
        return InstallPlan(
            key=key,
            display_name="GNINA (CNN Docking)",
            supported=True,
            method="github_release",
            download_url=_GNINA_URLS["linux"],
            target_path=tools_dir / "gnina" / "gnina",
            description="Official GNINA Linux executable (latest release).",
            notes="Large binary (~500 MB–1 GB depending on release). Ensure sufficient disk space.",
        )

    if key in {"autodock4", "autogrid4"}:
        if plat == "win32":
            return InstallPlan(
                key=key,
                display_name=key,
                supported=False,
                method="manual",
                description="AutoDock4 / AutoGrid4 engine suite.",
                notes="Bioconda does not publish AutoDock4 for Windows. Download the official Windows executable from autodock.scripps.edu and click Browse...",
            )
        conda = _find_conda_exe() or "conda"
        prefix = _active_conda_prefix()
        cmd = [conda, "install", "-y", "-c", "conda-forge", "-c", "bioconda", "autodock", "autogrid"]
        if prefix:
            cmd.extend(["-p", prefix])
        return InstallPlan(
            key=key,
            display_name=f"{key} (Bioconda: autodock + autogrid)",
            supported=True,
            method="conda",
            command=cmd,
            description="Installs both autodock4 and autogrid4 from Bioconda.",
            notes="Uses conda/mamba into the active environment.",
        )

    if key == "fpocket":
        if plat == "win32":
            return InstallPlan(
                key=key,
                display_name="fpocket (Pocket Detector)",
                supported=False,
                method="manual",
                description="Alpha-sphere binding pocket detector (used in Consensus Pocket Detection).",
                notes="fpocket is published for Linux/macOS via conda-forge. On Windows, use WSL2 or pyKVFinder.",
            )
        conda = _find_conda_exe() or "conda"
        prefix = _active_conda_prefix()
        cmd = [conda, "install", "-y", "-c", "conda-forge", "fpocket"]
        if prefix:
            cmd.extend(["-p", prefix])
        return InstallPlan(
            key=key,
            display_name="fpocket (conda-forge)",
            supported=True,
            method="conda",
            command=cmd,
            description="Installs fpocket for standalone & Consensus (pyKVFinder + fpocket) pocket detection.",
            notes="Uses conda/mamba into the active environment.",
        )

    if key == "p2rank":
        has_java = shutil.which("java") is not None
        java_note = "Java detected on PATH." if has_java else "WARNING: Java (JRE 11+) was not found on PATH — install Java to run P2Rank."
        exe_name = "prank.bat" if plat == "win32" else "prank"
        return InstallPlan(
            key=key,
            display_name="P2Rank 2.4.2 (Standalone Plugin)",
            supported=True,
            method="github_release",
            download_url=_P2RANK_URL,
            target_path=tools_dir / "p2rank" / "p2rank_2.4.2" / exe_name,
            description="Standalone ML ligand binding-site predictor plugin (not part of Consensus mode).",
            notes=f"Downloads official rdk/p2rank archive. {java_note}",
        )

    if key == "pdbfixer":
        conda = _find_conda_exe() or "conda"
        prefix = _active_conda_prefix()
        cmd = [conda, "install", "-y", "-c", "conda-forge", "pdbfixer", "openmm"]
        if prefix:
            cmd.extend(["-p", prefix])
        return InstallPlan(
            key=key,
            display_name="PDBFixer + OpenMM (conda-forge)",
            supported=True,
            method="conda",
            command=cmd,
            description="Optional controlled receptor repair (missing heavy atoms, loops, and protonation).",
            notes="Uses conda/mamba to install pdbfixer and openmm from conda-forge into the active environment.",
        )

    if key == "admet-ai":
        venv_dir = plugins_dir / "admet_ai_venv"
        venv_py = venv_dir / ("Scripts/python.exe" if plat == "win32" else "bin/python")
        return InstallPlan(
            key=key,
            display_name="ADMET-AI (Isolated Plugin Env)",
            supported=True,
            method="isolated_venv",
            command=[sys.executable, "-m", "venv", str(venv_dir)],
            target_path=venv_py,
            description="Installs admet-ai inside an isolated virtual environment (keeps core CarbonDock lightweight).",
            notes="Downloads PyTorch + admet-ai (~1.5–2.5 GB). DrugBank reference stats are excluded by default.",
        )

    return InstallPlan(
        key=key,
        display_name=key,
        supported=False,
        method="manual",
        description="Unknown component.",
        notes=f"No automated installer is defined for '{key}'.",
    )


def _is_valid_gzip_tar(archive: Path) -> bool:
    """Return True if archive is a complete, readable .tar.gz archive."""
    if not archive.is_file() or archive.stat().st_size == 0:
        return False
    try:
        with tarfile.open(archive, "r:gz") as tf:
            for _ in tf:
                pass
        return True
    except (tarfile.TarError, EOFError, OSError):
        return False


def _download_file(
    url: str,
    dest: Path,
    on_output: OutputCallback | None = None,
    cancel_event: threading.Event | None = None,
    max_retries: int = 3,
) -> Path:
    """Download a file to dest via a resumable .part file with Content-Length check and progress."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_name(dest.name + ".part")
    chunk_size = 128 * 1024
    last_error = ""

    for attempt in range(max_retries + 1):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Cancelled by user")

        offset = part_path.stat().st_size if part_path.is_file() else 0
        headers = {"User-Agent": "CarbonDock/1.1"}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
            if on_output:
                on_output(f"Resuming download at {offset / (1024 * 1024):.1f} MB: {url}")
        elif on_output:
            on_output(f"Downloading {url} -> {dest}")

        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
                status = int(getattr(resp, "status", 200))
                cl_raw = resp.headers.get("Content-Length") if hasattr(resp, "headers") and resp.headers else None
                content_len = int(cl_raw) if (cl_raw and cl_raw.isdigit()) else None

                if offset > 0 and status == 206:
                    mode = "ab"
                    downloaded = offset
                    expected_total = (offset + content_len) if content_len is not None else None
                else:
                    mode = "wb"
                    downloaded = 0
                    expected_total = content_len

                last_pct_step = -1
                last_mb_step = 0
                with open(part_path, mode) as out:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise RuntimeError("Cancelled by user")
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        out.write(chunk)
                        downloaded += len(chunk)
                        if on_output:
                            if expected_total and expected_total > 0:
                                pct = min(100, int(downloaded * 100 / expected_total))
                                step = pct // 5
                                if step > last_pct_step or pct == 100:
                                    last_pct_step = step
                                    on_output(
                                        f"Downloading: {downloaded / (1024 * 1024):.1f} / "
                                        f"{expected_total / (1024 * 1024):.1f} MB ({pct}%)"
                                    )
                            else:
                                mb = downloaded // (5 * 1024 * 1024)
                                if mb > last_mb_step:
                                    last_mb_step = mb
                                    on_output(f"Downloading: {downloaded / (1024 * 1024):.1f} MB")

                if expected_total is not None and downloaded < expected_total:
                    last_error = (
                        f"Incomplete download ({downloaded / (1024 * 1024):.1f} / "
                        f"{expected_total / (1024 * 1024):.1f} MB)"
                    )
                    if on_output:
                        on_output(f"{last_error} — retrying ({attempt + 1}/{max_retries})...")
                    continue

                part_path.replace(dest)
                if on_output:
                    on_output(f"Download complete: {dest.name} ({downloaded / (1024 * 1024):.1f} MB)")
                return dest
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and offset > 0:
                part_path.unlink(missing_ok=True)
                last_error = "HTTP 416 Range Not Satisfiable — restarting from byte 0"
                if on_output:
                    on_output(last_error)
                continue
            last_error = f"HTTP {exc.code}: {exc.reason}"
            if exc.code not in {408, 429, 500, 502, 503, 504} or attempt >= max_retries:
                raise RuntimeError(f"Download failed ({last_error})") from exc
            if on_output:
                on_output(f"Transient download error ({last_error}) — retrying ({attempt + 1}/{max_retries})...")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
            if attempt >= max_retries:
                raise RuntimeError(f"Download failed after {max_retries} retries: {last_error}") from exc
            if on_output:
                on_output(f"Connection interrupted ({last_error}) — resuming ({attempt + 1}/{max_retries})...")

    raise RuntimeError(f"Download failed after {max_retries} retries: {last_error}")


def _extract_archive(archive: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(dest_dir)
    elif name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(dest_dir)


def _make_executable(path: Path) -> None:
    if sys.platform != "win32" and path.is_file():
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run_cmd(
    cmd: list[str],
    *,
    on_output: OutputCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[int, str]:
    if on_output:
        on_output("Running: " + " ".join(cmd))
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = line.rstrip()
        lines.append(clean)
        if on_output and clean:
            on_output(clean)
        if cancel_event is not None and cancel_event.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            return -1, "Cancelled by user"
    rc = proc.wait()
    return rc, "\n".join(lines[-20:])


def install_component(
    key: str,
    *,
    config: CarbonDockConfig | None = None,
    tools: ToolRegistry | None = None,
    on_output: OutputCallback | None = None,
    cancel_event: threading.Event | None = None,
    platform_name: str | None = None,
) -> InstallResult:
    """Execute the InstallPlan for an engine, Python package, or optional plugin."""
    plan = build_install_plan(key, platform_name=platform_name)
    if not plan.supported:
        return InstallResult(key=key, ok=False, method=plan.method, error=plan.notes or "Unsupported on this platform.")

    try:
        if plan.method in {"pip", "conda"}:
            if plan.method == "conda" and _find_conda_exe() is None:
                return InstallResult(
                    key=key,
                    ok=False,
                    method=plan.method,
                    error="Neither 'mamba' nor 'conda' was found on PATH.",
                )
            rc, tail = _run_cmd(plan.command, on_output=on_output, cancel_event=cancel_event)
            if rc != 0:
                return InstallResult(key=key, ok=False, method=plan.method, error=tail or f"Installer exited {rc}")
            return InstallResult(key=key, ok=True, method=plan.method, message=f"Installed {plan.display_name}.")

        if plan.method == "github_release":
            assert plan.target_path is not None and plan.download_url
            if key == "p2rank":
                base_dir = get_tools_install_dir() / "p2rank"
                archive = base_dir / "p2rank_release.tar.gz"
                part_file = archive.with_name(archive.name + ".part")
                if archive.is_file() and _is_valid_gzip_tar(archive):
                    if on_output:
                        on_output(f"Found complete archive on disk: {archive.name}")
                else:
                    if archive.is_file() and not part_file.is_file():
                        if on_output:
                            on_output(
                                f"Existing {archive.name} is incomplete "
                                f"({archive.stat().st_size / (1024 * 1024):.1f} MB) — attempting resume..."
                            )
                        archive.replace(part_file)
                    _download_file(plan.download_url, archive, on_output=on_output, cancel_event=cancel_event)
                if on_output:
                    on_output("Extracting archive...")
                _extract_archive(archive, base_dir)
                archive.unlink(missing_ok=True)
                exe_name = "prank.bat" if (platform_name or sys.platform) == "win32" else "prank"
                found = next(base_dir.rglob(exe_name), None)
                if found is None:
                    return InstallResult(key=key, ok=False, method=plan.method, error=f"Extracted archive did not contain {exe_name}.")
                if on_output:
                    on_output("Configuring executable permissions...")
                _make_executable(found)
                dest = found
            else:
                dest = plan.target_path
                _download_file(plan.download_url, dest, on_output=on_output, cancel_event=cancel_event)
                _make_executable(dest)

            if config is not None:
                config.tool_paths[key] = str(dest)
                config.save()
            if tools is not None:
                tools.overrides[key] = dest
            return InstallResult(
                key=key,
                ok=True,
                method=plan.method,
                installed_path=dest,
                message=f"Installed {plan.display_name} -> {dest}",
            )

        if plan.method == "isolated_venv":
            assert plan.target_path is not None
            venv_dir = plan.target_path.parent.parent
            rc, tail = _run_cmd([sys.executable, "-m", "venv", str(venv_dir)], on_output=on_output, cancel_event=cancel_event)
            if rc != 0:
                return InstallResult(key=key, ok=False, method=plan.method, error=tail or "Failed to create plugin venv.")
            pip_cmd = [str(plan.target_path), "-m", "pip", "install", "--upgrade", "pip", "admet-ai"]
            rc2, tail2 = _run_cmd(pip_cmd, on_output=on_output, cancel_event=cancel_event)
            if rc2 != 0:
                return InstallResult(key=key, ok=False, method=plan.method, error=tail2 or "Failed to install admet-ai.")
            if config is not None:
                config.tool_paths[key] = str(plan.target_path)
                config.save()
            if tools is not None:
                tools.overrides[key] = plan.target_path
            return InstallResult(
                key=key,
                ok=True,
                method=plan.method,
                installed_path=plan.target_path,
                message=f"Installed isolated {plan.display_name} -> {plan.target_path}",
            )

        return InstallResult(key=key, ok=False, method=plan.method, error="Unsupported install method.")
    except Exception as exc:  # noqa: BLE001
        return InstallResult(key=key, ok=False, method=plan.method, error=str(exc))
