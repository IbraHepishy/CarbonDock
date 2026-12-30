"""Private Windows WSL2 runtime manager and bridge for GNINA (GPU/CPU) and fpocket."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import threading
from typing import Any, Callable
import urllib.request

WSL_DISTRO_NAME = "CarbonDock-GNINA"
WSL_URI_PREFIX = "wsl://"
GNINA_WSL_BIN = "/opt/carbondock/bin/gnina"
FPOCKET_WSL_BIN = "/usr/bin/fpocket"

_FALLBACK_GNINA_TAG = "v1.3.3"
_FALLBACK_GNINA_URL = (
    "https://github.com/gnina/gnina/releases/download/v1.3.3/gnina.cuda12.8.static"
)

# Official minimal .tar.gz rootfs archives accepted directly by `wsl --import`
WSL_ROOTFS_URLS: tuple[str, ...] = (
    "https://raw.githubusercontent.com/debuerreotype/docker-debian-artifacts/dist-amd64/trixie/slim/oci/blobs/rootfs.tar.gz",
    "https://raw.githubusercontent.com/debuerreotype/docker-debian-artifacts/dist-amd64/bookworm/slim/oci/blobs/rootfs.tar.gz",
    "https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz",
)

OutputCallback = Callable[[str], None]
DownloadCallback = Callable[[str, Path, OutputCallback | None, threading.Event | None], Path]

_WIN_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$")
_WSL_URI_RE = re.compile(r"^wsl:[/\\]{1,2}([^/\\]+)[/\\](.+)$", re.IGNORECASE)


def is_wsl_uri(val: Path | str | None) -> bool:
    """Return True if ``val`` represents a ``wsl://<distro>/<linux_path>`` URI."""
    if val is None:
        return False
    text = str(val).strip()
    return bool(_WSL_URI_RE.match(text))


def make_wsl_uri(distro: str, linux_path: str) -> str:
    """Construct a canonical ``wsl://<distro>/<linux_path>`` URI."""
    clean_distro = distro.strip()
    clean_path = linux_path.strip().replace("\\", "/").lstrip("/")
    return f"{WSL_URI_PREFIX}{clean_distro}/{clean_path}"


def parse_wsl_uri(val: Path | str | None) -> tuple[str, str] | None:
    """Parse ``wsl://<distro>/<linux_path>`` (tolerating Windows backslash normalization)."""
    if val is None:
        return None
    text = str(val).strip()
    m = _WSL_URI_RE.match(text)
    if not m:
        return None
    distro = m.group(1).strip()
    linux_path = "/" + m.group(2).replace("\\", "/").lstrip("/")
    return distro, linux_path


def win_to_wsl_path(path: Path | str) -> str:
    """Convert a Windows drive path to ``/mnt/<drive>/...`` while preserving POSIX paths."""
    raw = str(path).strip()
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise ValueError(f"Unsupported UNC network path for WSL2 bridge: {raw}")
    m = _WIN_DRIVE_RE.match(raw)
    if m:
        drive = m.group(1).lower()
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{drive}/{rest}" if rest else f"/mnt/{drive}"
    if raw.startswith("/"):
        return raw.replace("\\", "/")
    # Relative path: keep POSIX separators
    return raw.replace("\\", "/")


def build_wsl_exec_command(
    distro: str,
    linux_argv: list[str],
    *,
    cwd_wsl: str | None = None,
) -> list[str]:
    """Build a shell-safe ``wsl.exe --exec`` invocation forwarding host NVIDIA WSL libs."""
    cmd = ["wsl.exe", "-d", distro]
    if cwd_wsl:
        cmd.extend(["--cd", cwd_wsl])
    cmd.extend(["--exec", "/usr/bin/env", "LD_LIBRARY_PATH=/usr/lib/wsl/lib", *linux_argv])
    return cmd


def _decode_wsl_output(data: bytes) -> str:
    """Decode ``wsl.exe`` output cleanly (UTF-16LE on modern Windows, UTF-8 fallback)."""
    if not data:
        return ""
    if b"\x00" in data[:64]:
        try:
            return data.decode("utf-16-le", errors="replace").replace("\r\n", "\n")
        except Exception:  # noqa: BLE001
            pass
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def _run_raw(cmd: list[str], *, timeout: float = 120.0) -> tuple[int, str]:
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "timeout": timeout,
    }
    create_no_window = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if create_no_window:
        kwargs["creationflags"] = create_no_window
    proc = subprocess.run(cmd, **kwargs)
    return int(proc.returncode), _decode_wsl_output(proc.stdout or b"")


def _list_wsl_distros() -> list[str]:
    if shutil.which("wsl.exe") is None:
        return []
    try:
        rc, out = _run_raw(["wsl.exe", "-l", "-q"], timeout=15.0)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if rc != 0:
        return []
    return [line.strip().lstrip("\ufeff") for line in out.splitlines() if line.strip()]


def probe_wsl_status(distro: str = WSL_DISTRO_NAME) -> dict[str, Any]:
    """Probe WSL2 availability, private distro state, installed tools, and NVIDIA CUDA lib."""
    status: dict[str, Any] = {
        "wsl_available": False,
        "wsl2_ready": False,
        "distro": distro,
        "distro_installed": False,
        "gnina_installed": False,
        "fpocket_installed": False,
        "gpu_available": False,
        "detail": "",
    }
    if shutil.which("wsl.exe") is None:
        status["detail"] = "wsl.exe not found (Windows Subsystem for Linux is not installed)."
        return status
    status["wsl_available"] = True
    try:
        rc, out = _run_raw(["wsl.exe", "--status"], timeout=15.0)
    except (OSError, subprocess.TimeoutExpired) as exc:
        status["detail"] = str(exc)
        return status
    if rc != 0:
        status["detail"] = (
            "WSL2 is not enabled. Run 'wsl --install --no-distribution' in an Administrator "
            "PowerShell window, reboot once, then retry."
        )
        return status
    status["wsl2_ready"] = True
    status["detail"] = out.strip()

    distros = _list_wsl_distros()
    if distro not in distros:
        return status
    status["distro_installed"] = True

    try:
        rc_g, _ = _run_raw(["wsl.exe", "-d", distro, "--exec", "test", "-x", GNINA_WSL_BIN], timeout=15.0)
        status["gnina_installed"] = rc_g == 0
        rc_f, _ = _run_raw(["wsl.exe", "-d", distro, "--exec", "test", "-x", FPOCKET_WSL_BIN], timeout=15.0)
        status["fpocket_installed"] = rc_f == 0
        rc_c, _ = _run_raw(
            ["wsl.exe", "-d", distro, "--exec", "test", "-e", "/usr/lib/wsl/lib/libcuda.so.1"],
            timeout=15.0,
        )
        status["gpu_available"] = rc_c == 0
    except (OSError, subprocess.TimeoutExpired):
        pass
    return status


def resolve_latest_gnina_url(timeout: float = 10.0) -> tuple[str, str]:
    """Query GitHub Releases API for the latest official Linux GNINA binary asset URL."""
    api_url = "https://api.github.com/repos/gnina/gnina/releases/latest"
    req = urllib.request.Request(api_url, headers={"User-Agent": "CarbonDock"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))
        tag = str(data.get("tag_name") or _FALLBACK_GNINA_TAG)
        assets = list(data.get("assets") or [])
        preferred = None
        for asset in assets:
            name = str(asset.get("name") or "").lower()
            if "gnina" in name and "static" in name and asset.get("browser_download_url"):
                preferred = asset
                break
        if preferred is None:
            for asset in assets:
                name = str(asset.get("name") or "").lower()
                if name.startswith("gnina") and not name.endswith(".sha256") and asset.get("browser_download_url"):
                    preferred = asset
                    break
        if preferred is not None:
            return str(preferred["browser_download_url"]), tag
    except Exception:  # noqa: BLE001
        pass
    return _FALLBACK_GNINA_URL, _FALLBACK_GNINA_TAG


def kill_wsl_process(distro: str, pattern: str) -> None:
    """Best-effort termination of an active Linux process inside a WSL2 distro on cancel."""
    if shutil.which("wsl.exe") is None:
        return
    try:
        _run_raw(["wsl.exe", "-d", distro, "--exec", "pkill", "-f", pattern], timeout=8.0)
    except (OSError, subprocess.TimeoutExpired):
        pass


def install_wsl_gnina_runtime(
    install_dir: Path | str,
    *,
    distro: str = WSL_DISTRO_NAME,
    include_fpocket: bool = True,
    install_gnina: bool = True,
    download_fn: DownloadCallback | None = None,
    on_output: OutputCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Import a minimal private WSL2 Linux distro and install GNINA (and optionally fpocket)."""
    target_dir = Path(install_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    log = on_output or (lambda _msg: None)

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Cancelled by user")

    probe = probe_wsl_status(distro)
    if not probe["wsl2_ready"]:
        raise RuntimeError(
            probe["detail"]
            or "WSL2 is not enabled. Run 'wsl --install --no-distribution' in Administrator PowerShell and reboot."
        )

    if download_fn is None:
        from carbondock.core.installer import _download_file as default_dl

        def _default_download(
            url: str,
            dest: Path,
            cb: OutputCallback | None,
            ev: threading.Event | None,
        ) -> Path:
            return default_dl(url, dest, on_output=cb, cancel_event=ev)

        dl = _default_download
    else:
        dl = download_fn

    if not probe["distro_installed"]:
        _check_cancel()
        rootfs_path = target_dir / "rootfs.tar.gz"
        last_err = ""
        downloaded = False
        for url in WSL_ROOTFS_URLS:
            _check_cancel()
            try:
                log(f"Downloading minimal Linux rootfs: {url}")
                dl(url, rootfs_path, on_output, cancel_event)
                downloaded = True
                break
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
                log(f"Rootfs mirror failed ({last_err}); trying next mirror...")
        if not downloaded:
            raise RuntimeError(f"Could not download minimal WSL2 Linux rootfs: {last_err}")

        log(f"Importing private WSL2 distro '{distro}' into {target_dir}...")
        rc, out = _run_raw(
            ["wsl.exe", "--import", distro, str(target_dir), str(rootfs_path), "--version", "2"],
            timeout=300.0,
        )
        rootfs_path.unlink(missing_ok=True)
        if rc != 0:
            raise RuntimeError(f"wsl --import failed (exit {rc}): {out.strip()}")
        log(f"Private WSL2 distro '{distro}' imported.")

    _check_cancel()
    apt_pkgs = ["libgomp1", "procps"]
    if include_fpocket:
        apt_pkgs.append("fpocket")
    log(f"Installing runtime libraries inside '{distro}': {', '.join(apt_pkgs)}...")
    rc_apt, out_apt = _run_raw(
        [
            "wsl.exe",
            "-d",
            distro,
            "--exec",
            "sh",
            "-lc",
            f"DEBIAN_FRONTEND=noninteractive apt-get update && apt-get install -y --no-install-recommends {' '.join(apt_pkgs)} && rm -rf /var/lib/apt/lists/*",
        ],
        timeout=600.0,
    )
    if rc_apt != 0:
        log(f"Warning: apt-get returned {rc_apt}: {out_apt.strip()[-300:]}")

    gnina_uri: str | None = None
    version = ""
    if install_gnina:
        _check_cancel()
        gnina_url, tag = resolve_latest_gnina_url()
        log(f"Downloading GNINA {tag} Linux binary ({gnina_url})...")
        tmp_bin = target_dir / "gnina.download"
        dl(gnina_url, tmp_bin, on_output, cancel_event)
        wsl_tmp = win_to_wsl_path(tmp_bin)
        log(f"Installing GNINA into ext4 path {GNINA_WSL_BIN}...")
        rc_mv, out_mv = _run_raw(
            [
                "wsl.exe",
                "-d",
                distro,
                "--exec",
                "sh",
                "-lc",
                f"mkdir -p /opt/carbondock/bin && cp -f '{wsl_tmp}' '{GNINA_WSL_BIN}' && chmod +x '{GNINA_WSL_BIN}'",
            ],
            timeout=180.0,
        )
        tmp_bin.unlink(missing_ok=True)
        if rc_mv != 0:
            raise RuntimeError(f"Failed to install GNINA inside '{distro}': {out_mv.strip()}")
        gnina_uri = make_wsl_uri(distro, GNINA_WSL_BIN)
        rc_v, out_v = _run_raw(build_wsl_exec_command(distro, [GNINA_WSL_BIN, "--version"]), timeout=30.0)
        if rc_v == 0:
            version = out_v.strip().splitlines()[0] if out_v.strip() else tag
        else:
            version = tag

    post_probe = probe_wsl_status(distro)
    fpocket_uri = make_wsl_uri(distro, FPOCKET_WSL_BIN) if post_probe["fpocket_installed"] else None
    gpu_ok = bool(post_probe["gpu_available"])
    if install_gnina and not gpu_ok:
        log("Note: No NVIDIA WSL2 CUDA library detected (/usr/lib/wsl/lib/libcuda.so.1); GNINA will run in CPU mode (--no_gpu).")

    return {
        "distro": distro,
        "gnina_uri": gnina_uri or (make_wsl_uri(distro, GNINA_WSL_BIN) if post_probe["gnina_installed"] else None),
        "fpocket_uri": fpocket_uri,
        "gpu_available": gpu_ok,
        "version": version,
    }


def uninstall_wsl_gnina_runtime(
    distro: str = WSL_DISTRO_NAME,
    install_dir: Path | str | None = None,
    *,
    on_output: OutputCallback | None = None,
) -> bool:
    """Unregister the private WSL2 runtime distro and remove its Windows storage directory."""
    log = on_output or (lambda _msg: None)
    if shutil.which("wsl.exe") is None:
        return False
    log(f"Unregistering WSL2 distro '{distro}'...")
    rc, out = _run_raw(["wsl.exe", "--unregister", distro], timeout=60.0)
    if rc != 0:
        log(f"wsl --unregister returned {rc}: {out.strip()}")
        return False
    if install_dir is not None:
        shutil.rmtree(Path(install_dir), ignore_errors=True)
    log(f"Removed WSL2 distro '{distro}'.")
    return True
