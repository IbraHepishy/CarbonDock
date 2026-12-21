"""GUI entrypoint for CarbonDock (PySide6)."""

from __future__ import annotations

import importlib.util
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
