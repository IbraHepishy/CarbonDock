"""GUI entrypoint for CarbonDock (PySide6)."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys

from carbondock import __version__


def main() -> int:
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
    from carbondock.gui.theme import apply_theme, load_app_icon

    app = QApplication(sys.argv)
    app.setApplicationName("CarbonDock")
    app.setApplicationDisplayName("CarbonDock")
    config = CarbonDockConfig.load()
    apply_theme(app, config.ui.theme)
    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow(config=config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
