"""Structured terminal startup, lifecycle, and pipeline logging for CarbonDock.

Pure standard library (zero Qt imports) so GUI, CLI, and headless pipeline share
one consistent console diagnostic format.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import platform
import sys
from typing import TextIO

LOG_FORMAT = "[%(asctime)s] [%(levelname)-7s] %(name)s: %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"
_CONSOLE_MARKER = "_carbondock_console"

_LEVEL_MAP: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _resolve_level(level: str | None) -> int:
    raw = level if level is not None else os.environ.get("CARBONDOCK_LOG_LEVEL", "INFO")
    return _LEVEL_MAP.get(str(raw).strip().upper(), logging.INFO)


def configure_terminal_logging(
    level: str | None = None,
    *,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Configure the ``carbondock`` root logger with an idempotent console handler."""
    numeric_level = _resolve_level(level)
    logger = logging.getLogger("carbondock")
    logger.setLevel(numeric_level)
    logger.propagate = False

    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATEFMT)
    existing: logging.StreamHandler | None = None
    for handler in logger.handlers:
        if getattr(handler, _CONSOLE_MARKER, False) and isinstance(handler, logging.StreamHandler):
            existing = handler
            break

    if existing is not None:
        existing.setLevel(numeric_level)
        existing.setFormatter(formatter)
        if stream is not None:
            existing.setStream(stream)
        return logger

    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setLevel(numeric_level)
    handler.setFormatter(formatter)
    setattr(handler, _CONSOLE_MARKER, True)
    logger.addHandler(handler)
    return logger


def log_startup_environment(
    version: str,
    *,
    mode: str = "gui",
    fonts_loaded: list[str] | None = None,
    webengine_ok: bool | None = None,
    webengine_error: str = "",
) -> None:
    """Emit concise startup diagnostics to the ``carbondock.lifecycle`` logger."""
    log = logging.getLogger("carbondock.lifecycle")
    py_ver = platform.python_version()
    os_desc = f"{platform.system()} {platform.release()} ({platform.machine()})"
    cpus = os.cpu_count() or 1
    qpa = os.environ.get("QT_QPA_PLATFORM", "").strip()
    qpa_note = f" qpa={qpa}" if qpa else ""
    log.info(
        "CarbonDock v%s starting (mode=%s, python=%s, os=%s, cpus=%d%s)",
        version,
        mode,
        py_ver,
        os_desc,
        cpus,
        qpa_note,
    )
    if fonts_loaded is not None:
        if fonts_loaded:
            unique_names = sorted(dict.fromkeys(fonts_loaded))
            log.info("Bundled fonts loaded (%d): %s", len(unique_names), ", ".join(unique_names))
        else:
            log.warning("Bundled fonts unavailable; falling back to system font stack.")
    if webengine_ok is True:
        log.info("Embedded 3Dmol.js WebEngine viewport: available")
    elif webengine_ok is False:
        detail = webengine_error.strip().splitlines()[0][:180] if webengine_error.strip() else "unavailable"
        log.info("Embedded 3Dmol.js WebEngine viewport: fallback mode (%s)", detail)


def log_project_event(
    event: str,
    *,
    name: str = "",
    path: str | Path = "",
    project_id: str = "",
) -> None:
    """Emit a structured project lifecycle log line (created/loaded/closed)."""
    log = logging.getLogger("carbondock.project")
    parts: list[str] = []
    if name:
        parts.append(f"name={name}")
    if project_id:
        parts.append(f"id={project_id}")
    if path:
        parts.append(f"path={Path(path)}")
    suffix = f" ({', '.join(parts)})" if parts else ""
    log.info("Project %s%s", event, suffix)


def log_shutdown(exit_code: int | None = None) -> None:
    """Emit a clean shutdown log line."""
    log = logging.getLogger("carbondock.lifecycle")
    if exit_code is None:
        log.info("CarbonDock shutting down.")
    else:
        log.info("CarbonDock exiting (code=%d).", exit_code)
