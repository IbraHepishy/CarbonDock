#!/usr/bin/env python3
"""Static pytest suite naming, consolidation, Qt-leak, and marker audit for CarbonDock."""

from __future__ import annotations

import ast
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[4]
TESTS_DIR = REPO_ROOT / "tests"
CONFTEST = TESTS_DIR / "conftest.py"
HEAVY_CALLS = (
    "prepare_receptor(",
    "prepare_ligand_batch(",
    "detect_and_rank_pockets(",
    "PLIPService(",
    "MainWindow(",
    "ResultsTab(",
    "ResultsPanel(",
)
PHASE_RE = re.compile(r"^test_(phase|pass)\d*", re.IGNORECASE)
TINY_TEST_LIMIT = 2
OVERSIZED_LOC_LIMIT = 900


def _imports_pyside6(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.startswith("PySide6") for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("PySide6"):
            return True
    return False


def main() -> int:
    test_files = sorted(TESTS_DIR.glob("test_*.py"))
    total_tests = 0
    total_loc = 0
    phase_files: list[tuple[str, int, int]] = []
    tiny_files: list[tuple[str, int, int]] = []
    oversized_files: list[tuple[str, int, int]] = []
    qt_files: list[str] = []
    non_gui_named_qt: list[str] = []
    leak_suspects: list[tuple[str, int]] = []
    heavy_totals: dict[str, int] = {k: 0 for k in HEAVY_CALLS}
    heavy_by_file: dict[str, dict[str, int]] = {k: {} for k in HEAVY_CALLS}

    for path in test_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        loc = len(text.splitlines())
        total_loc += loc
        tree = ast.parse(text, filename=str(path))
        n_tests = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
        )
        total_tests += n_tests

        if PHASE_RE.match(path.name):
            phase_files.append((path.name, n_tests, loc))
        if n_tests <= TINY_TEST_LIMIT:
            tiny_files.append((path.name, n_tests, loc))
        if loc > OVERSIZED_LOC_LIMIT:
            oversized_files.append((path.name, n_tests, loc))

        if _imports_pyside6(tree):
            qt_files.append(path.name)
            if not path.name.startswith("test_gui_"):
                non_gui_named_qt.append(path.name)

        mw_count = text.count("MainWindow(")
        if mw_count and "deleteLater" not in text:
            leak_suspects.append((path.name, mw_count))

        for pat in HEAVY_CALLS:
            c = text.count(pat)
            if c:
                heavy_totals[pat] += c
                heavy_by_file[pat][path.name] = c

    print("=== CarbonDock Test Suite Audit ===")
    print(f"Files: {len(test_files)} | Tests: {total_tests} | Total LOC: {total_loc:,}")
    print()

    print("--- Naming & Consolidation Check ---")
    if phase_files:
        for name, n_tests, loc in phase_files:
            print(f"  [PHASE] {name:<34s} {n_tests:2d} tests {loc:4d} LOC")
    else:
        print("  OK: zero phase/pass-era test files.")
    if non_gui_named_qt:
        for name in non_gui_named_qt:
            print(f"  [NAMING] {name}: imports PySide6 but does not start with test_gui_")
    else:
        print("  OK: all Qt-importing test files follow test_gui_*.py naming.")
    if tiny_files:
        for name, n_tests, loc in tiny_files:
            print(f"  [TINY] {name:<34s} {n_tests:2d} tests {loc:4d} LOC (consider merging)")
    else:
        print("  OK: zero tiny fragmented test files (<=2 tests).")
    if oversized_files:
        for name, n_tests, loc in oversized_files:
            print(f"  [LARGE] {name:<34s} {n_tests:2d} tests {loc:4d} LOC (>{OVERSIZED_LOC_LIMIT} LOC)")
    else:
        print(f"  OK: zero oversized test files (>{OVERSIZED_LOC_LIMIT} LOC).")
    print()

    print("--- Qt/MainWindow Leak Suspects (MainWindow without deleteLater) ---")
    if leak_suspects:
        for name, count in leak_suspects:
            print(f"  [LEAK] {name:<34s} MainWindow( x{count}")
    else:
        print("  OK: no MainWindow leak suspects.")
    print()

    print("--- Heavy Fixture / Tool Call Counts ---")
    for pat in HEAVY_CALLS:
        details = ", ".join(f"{k}:{v}" for k, v in sorted(heavy_by_file[pat].items()))
        print(f"  {pat:<26s} total={heavy_totals[pat]:2d}  ({details or 'none'})")
    print()

    print("--- conftest.py Auto-Marker Coverage ---")
    conftest_txt = CONFTEST.read_text(encoding="utf-8", errors="replace") if CONFTEST.is_file() else ""
    uses_gui_prefix = '"test_gui_" in node' in conftest_txt
    uncovered = [] if uses_gui_prefix else [n for n in qt_files if n not in conftest_txt]
    if uses_gui_prefix:
        print(f"  OK: conftest.py matches test_gui_* prefix ({len(qt_files)} Qt files: {', '.join(qt_files)}).")
    elif uncovered:
        print(f"  [GAP] Not covered in conftest.py: {', '.join(uncovered)}")
    else:
        print("  OK: all Qt-importing test files listed in conftest.py.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
