"""Prune non-runtime SDK headers, static libs, docs, tests, and extra Qt locales from a Conda prefix."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

_KEEP_QT_LOCALES = frozenset({"en-us.pak"})
_TEST_PKGS = ("numpy", "scipy", "rdkit", "lxml", "meeko", "pdb2pqr", "pandas", "matplotlib")
_QT_DEV_PREFIXES = ("designer", "assistant", "linguist", "lrelease", "lupdate")


def _path_size(target: Path) -> int:
    if not target.exists():
        return 0
    if target.is_file() or target.is_symlink():
        try:
            return 0 if target.is_symlink() else target.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(target):
        for fn in files:
            fp = Path(root) / fn
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                continue
    return total


def _remove_dir(target: Path) -> int:
    if not target.is_dir():
        return 0
    freed = _path_size(target)
    try:
        shutil.rmtree(target, ignore_errors=True)
    except OSError:
        return 0
    return freed


def _remove_file(target: Path) -> int:
    if not target.is_file() or target.is_symlink():
        return 0
    try:
        sz = target.stat().st_size
        target.unlink(missing_ok=True)
        return sz
    except OSError:
        return 0


def _in_carbondock(path: Path) -> bool:
    parts = [p.lower() for p in path.parts]
    return "carbondock" in parts and "site-packages" in parts


def prune_prefix(prefix: Path | str) -> dict[str, int]:
    """Safely remove non-runtime SDK/dev/test/locale artifacts inside ``prefix``.

    Never touches ``site-packages/carbondock/`` or Chromium's required ``en-US.pak``.
    Returns a mapping of category -> reclaimed bytes.
    """
    root = Path(prefix)
    stats: dict[str, int] = {
        "headers": 0,
        "static_libs": 0,
        "rdkit_contrib": 0,
        "docs_cmake": 0,
        "qt_locales": 0,
        "qt_dev_tools": 0,
        "tests": 0,
    }
    if not root.is_dir():
        return stats

    # 1. C/C++ headers
    for rel in ("include", "Library/include"):
        stats["headers"] += _remove_dir(root / rel)

    # 2. RDKit Contrib demos/scripts
    for rel in ("share/RDKit/Contrib", "Library/share/RDKit/Contrib"):
        stats["rdkit_contrib"] += _remove_dir(root / rel)

    # 3. Docs, manpages, cmake, pkgconfig
    for rel in (
        "share/doc",
        "share/man",
        "Library/share/doc",
        "Library/share/man",
        "lib/cmake",
        "lib/pkgconfig",
        "Library/lib/cmake",
        "Library/lib/pkgconfig",
    ):
        stats["docs_cmake"] += _remove_dir(root / rel)

    # 4. Static archives (*.a outside site-packages, Library/lib/*.lib)
    for lib_dir in (root / "lib", root / "Library" / "lib"):
        if not lib_dir.is_dir():
            continue
        for entry in list(lib_dir.iterdir()):
            if entry.is_file() and entry.suffix.lower() == ".a":
                stats["static_libs"] += _remove_file(entry)
            elif lib_dir.parent.name == "Library" and entry.is_file() and entry.suffix.lower() == ".lib":
                stats["static_libs"] += _remove_file(entry)

    # 5. Stdlib test/demo packages
    for std_rel in ("Lib/test", "Lib/idlelib", "Lib/turtledemo"):
        stats["tests"] += _remove_dir(root / std_rel)
    lib_root = root / "lib"
    if lib_root.is_dir():
        for py_dir in lib_root.glob("python*"):
            if not py_dir.is_dir():
                continue
            for sub in ("test", "idlelib", "turtledemo"):
                stats["tests"] += _remove_dir(py_dir / sub)

    # 6. Site-packages: third-party tests, non-English Qt locales & Qt dev tools
    site_dirs: list[Path] = []
    if (root / "Lib" / "site-packages").is_dir():
        site_dirs.append(root / "Lib" / "site-packages")
    if lib_root.is_dir():
        site_dirs.extend(p for p in lib_root.glob("python*/site-packages") if p.is_dir())

    for sp in site_dirs:
        for pkg in _TEST_PKGS:
            pkg_dir = sp / pkg
            if not pkg_dir.is_dir() or _in_carbondock(pkg_dir):
                continue
            for tdir in list(pkg_dir.rglob("tests")):
                if tdir.is_dir() and not _in_carbondock(tdir):
                    stats["tests"] += _remove_dir(tdir)

        pyside_dir = sp / "PySide6"
        if pyside_dir.is_dir():
            for locale_dir in list(pyside_dir.rglob("qtwebengine_locales")):
                if not locale_dir.is_dir():
                    continue
                for pak in list(locale_dir.glob("*.pak")):
                    if pak.name.lower() not in _KEEP_QT_LOCALES:
                        stats["qt_locales"] += _remove_file(pak)
            for trans_dir in list(pyside_dir.rglob("translations")):
                if not trans_dir.is_dir():
                    continue
                for qm in list(trans_dir.glob("*.qm")):
                    stats["qt_locales"] += _remove_file(qm)
            for exe in list(pyside_dir.iterdir()):
                if exe.is_file() and exe.name.lower().startswith(_QT_DEV_PREFIXES):
                    stats["qt_dev_tools"] += _remove_file(exe)

    # 7. Conda-level share/qt6 locales/translations (if present)
    for qt_share in (root / "share" / "qt6", root / "Library" / "share" / "qt6"):
        if not qt_share.is_dir():
            continue
        loc_dir = qt_share / "qtwebengine_locales"
        if loc_dir.is_dir():
            for pak in list(loc_dir.glob("*.pak")):
                if pak.name.lower() not in _KEEP_QT_LOCALES:
                    stats["qt_locales"] += _remove_file(pak)
        trans_dir = qt_share / "translations"
        if trans_dir.is_dir():
            for qm in list(trans_dir.glob("*.qm")):
                stats["qt_locales"] += _remove_file(qm)

    return stats


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    target = Path(args[0]) if args else Path(sys.prefix)
    stats = prune_prefix(target)
    total_mb = sum(stats.values()) / (1024 * 1024)
    details = ", ".join(f"{k}={v / (1024 * 1024):.1f}MB" for k, v in stats.items() if v > 0)
    print(f"Pruned {total_mb:.1f} MB from {target}" + (f" ({details})" if details else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
