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


def main() -> int:
    t0 = time.perf_counter()
    configure_terminal_logging()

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

    from PySide6.QtWidgets import QApplication
    from carbondock.core.config import CarbonDockConfig
    from carbondock.gui.main_window import MainWindow
    from carbondock.gui.theme import apply_theme, load_app_icon, register_bundled_fonts
    from carbondock.gui.viewer_3d import get_webengine_error, has_webengine

    app = QApplication(sys.argv)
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
    window.show()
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
