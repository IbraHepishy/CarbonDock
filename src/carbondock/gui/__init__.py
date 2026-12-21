"""PySide6 cross-platform graphical interface for CarbonDock (lazy-imported)."""

__all__ = ["launch_gui"]


def launch_gui() -> int:
    from carbondock.__main__ import main

    return main()
