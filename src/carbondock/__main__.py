"""GUI entrypoint for CarbonDock (PySide6)."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import time

from carbondock import __version__
from carbondock.core.logging_setup import (
    configure_terminal_logging,
    log_shutdown,
    log_startup_environment,
)


def _bootstrap_windows_runtime(*, prefix: Path | None = None, force: bool = False) -> list[Path]:
    """Configure Windows taskbar AppUserModelID, Conda DLL dirs, and Qt6 plugin paths."""
    if not force and sys.platform != "win32":
        return []
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CarbonDock.Workbench")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass

    base = Path(prefix) if prefix is not None else Path(sys.prefix)
    dll_candidates = [base, base / "Library" / "bin", base / "Scripts", Path(sys.executable).resolve().parent]
    existing_dlls = [str(d) for d in dict.fromkeys(dll_candidates) if d.is_dir()]
    if existing_dlls:
        cur_path = os.environ.get("PATH", "")
        cur_parts = [p for p in cur_path.split(os.pathsep) if p]
        prepend = [p for p in existing_dlls if p not in cur_parts]
        if prepend:
            os.environ["PATH"] = os.pathsep.join(prepend + cur_parts)
        add_dll_dir = getattr(os, "add_dll_directory", None)
        if callable(add_dll_dir):
            for d in existing_dlls:
                try:
                    add_dll_dir(d)
                except OSError:
                    pass

    plugin_candidates = [
        base / "Library" / "lib" / "qt6" / "plugins",
        base / "Library" / "plugins",
        base / "Lib" / "site-packages" / "PySide6" / "plugins",
    ]
    found_plugins = [d for d in dict.fromkeys(plugin_candidates) if d.is_dir()]
    if found_plugins:
        cur_qt = os.environ.get("QT_PLUGIN_PATH", "")
        cur_qt_parts = [p for p in cur_qt.split(os.pathsep) if p]
        qt_prepend = [str(d) for d in found_plugins if str(d) not in cur_qt_parts]
        if qt_prepend:
            os.environ["QT_PLUGIN_PATH"] = os.pathsep.join(qt_prepend + cur_qt_parts)
    return found_plugins


def main() -> int:
    t0 = time.perf_counter()
    configure_terminal_logging()
    qt_plugin_dirs = _bootstrap_windows_runtime()

    if importlib.util.find_spec("PySide6") is None:
        print(
            f"CarbonDock {__version__}: PySide6 is not installed in this Python environment.\n"
            "Install GUI dependencies with: pip install -e '.[gui]' (or '.[all]')\n"
            "You can still run CLI commands via: python -m carbondock.cli --help",
            file=sys.stderr,
        )
        return 1

    # Point Conda Chromium/QtWebEngine at the host system DBus socket to silence missing var/run/dbus errors.
    if (
        sys.platform.startswith("linux")
        and not os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
        and Path("/run/dbus/system_bus_socket").exists()
    ):
        os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/run/dbus/system_bus_socket"

    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from PySide6.QtWidgets import QApplication
    from carbondock.core.config import CarbonDockConfig
    from carbondock.gui.main_window import MainWindow
    from carbondock.gui.theme import apply_theme, load_app_icon, register_bundled_fonts
    from carbondock.gui.viewers.viewer_3d import get_webengine_error, has_webengine

    for pdir in qt_plugin_dirs:
        QCoreApplication.addLibraryPath(str(pdir))

    class _CarbonDockApplication(QApplication):
        """Handles OS FileOpen events (e.g. macOS Finder double-click on .cdock files)."""

        def __init__(self, argv: list[str]) -> None:
            super().__init__(argv)
            self._window: MainWindow | None = None
            self.pending_open_path: str | None = None

        def attach_window(self, win: MainWindow) -> None:
            self._window = win
            if self.pending_open_path:
                target = self.pending_open_path
                self.pending_open_path = None
                QTimer.singleShot(50, lambda p=target: win.open_project_path(p))

        def event(self, event: QEvent) -> bool:  # type: ignore[override]
            if event.type() == QEvent.Type.FileOpen:
                file_path = getattr(event, "file", lambda: "")()
                if file_path:
                    if self._window is not None:
                        self._window.open_project_path(file_path)
                    else:
                        self.pending_open_path = str(file_path)
                    return True
            return super().event(event)

    app = _CarbonDockApplication(sys.argv)
    app.setApplicationName("CarbonDock")
    app.setApplicationDisplayName("CarbonDock")
    config = CarbonDockConfig.load()
    fonts_loaded = register_bundled_fonts()
    apply_theme(app, config.ui.theme)
    webengine_ok = has_webengine()
    log_startup_environment(
        __version__,
        mode="gui",
        fonts_loaded=fonts_loaded,
        webengine_ok=webengine_ok,
        webengine_error="" if webengine_ok else get_webengine_error(),
    )
    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow(config=config)
    if not icon.isNull():
        window.setWindowIcon(icon)
    app.attach_window(window)
    window.show()
    initial_proj = next(
        (arg for arg in app.arguments()[1:] if arg and not arg.startswith("-")),
        None,
    )
    if initial_proj:
        QTimer.singleShot(50, lambda p=initial_proj: window.open_project_path(p))
    import logging

    logging.getLogger("carbondock.lifecycle").info(
        "Main window ready in %.2fs (theme=%s, ui_mode=%s)",
        time.perf_counter() - t0,
        config.ui.theme,
        config.ui.ui_mode,
    )
    code = app.exec()
    log_shutdown(code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
