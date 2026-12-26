#!/usr/bin/env python3
"""Static file-structure, naming, boundary, inline-QSS, and startup-init audit for CarbonDock."""

from __future__ import annotations

import ast
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[4]
SRC_ROOT = REPO_ROOT / "src" / "carbondock"
HEADLESS_PKGS = ("core", "chemistry", "engines", "analysis")
GUI_ROOT = SRC_ROOT / "gui"
SPLIT_THRESHOLD = 900
REVIEW_THRESHOLD = 600
BANNED_NAMES = frozenset({"utils.py", "helpers.py", "misc.py", "analytics.py", "common.py"})
PHASE_NAME_RE = re.compile(r"(^|_)(phase|pass)\d+", re.IGNORECASE)


def _count_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8", errors="replace").splitlines())


def _find_qt_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=str(path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("PySide6"):
                    hits.append(f"L{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("PySide6"):
            hits.append(f"L{node.lineno}: from {node.module} import ...")
    return hits


def _check_naming(py_files: list[Path]) -> list[str]:
    findings: list[str] = []
    for path in py_files:
        name = path.name
        rel = path.relative_to(REPO_ROOT)
        if name in BANNED_NAMES:
            findings.append(f"[VAGUE] {rel}: generic bucket name; rename to express domain responsibility")
        if PHASE_NAME_RE.search(path.stem):
            findings.append(f"[PHASE] {rel}: phase/pass-era name; rename to domain noun")
        if GUI_ROOT in path.parents and name.endswith("_tab.py"):
            findings.append(f"[LEGACY_TAB] {rel}: prefer *_panel.py or *_dialog.py in gui/")
    return findings


def _check_mainwindow_eager_init(main_window_path: Path) -> list[str]:
    if not main_window_path.is_file():
        return []
    tree = ast.parse(main_window_path.read_text(encoding="utf-8", errors="replace"))
    findings: list[str] = []
    eager_targets = {"SettingsTab", "SettingsPanel", "_EnvironmentTab"}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "__init__":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    name = ""
                    if isinstance(sub.func, ast.Name):
                        name = sub.func.id
                    elif isinstance(sub.func, ast.Attribute):
                        name = sub.func.attr
                    if name in eager_targets:
                        findings.append(f"L{sub.lineno}: eager {name}(...) inside MainWindow.__init__")
    return sorted(findings)


def main() -> int:
    py_files = sorted(SRC_ROOT.rglob("*.py"))
    sizes = sorted(((_count_lines(p), p) for p in py_files), reverse=True)

    print("=== CarbonDock File Structure Audit ===")
    print(f"Source root: {SRC_ROOT.relative_to(REPO_ROOT)} ({len(py_files)} files, {sum(n for n, _ in sizes):,} LOC)")
    print()

    print("--- Naming Convention Check ---")
    naming_issues = _check_naming(py_files)
    if naming_issues:
        for item in naming_issues:
            print(f"  {item}")
    else:
        print("  OK: zero naming anti-patterns detected.")
    print()

    print(f"--- Largest Modules (SPLIT >= {SPLIT_THRESHOLD}, REVIEW >= {REVIEW_THRESHOLD}) ---")
    flagged = 0
    for loc, path in sizes:
        if loc < REVIEW_THRESHOLD:
            break
        tag = "SPLIT" if loc >= SPLIT_THRESHOLD else "REVIEW"
        print(f"  [{tag:6s}] {loc:5d}  {path.relative_to(REPO_ROOT)}")
        flagged += 1
    if not flagged:
        print("  None above review threshold.")
    print()

    print("--- Headless Layer Qt Import Check (core/chemistry/engines/analysis) ---")
    leaks = 0
    for pkg in HEADLESS_PKGS:
        pkg_dir = SRC_ROOT / pkg
        if not pkg_dir.is_dir():
            continue
        for path in sorted(pkg_dir.rglob("*.py")):
            hits = _find_qt_imports(path)
            if hits:
                leaks += len(hits)
                print(f"  [LEAK] {path.relative_to(REPO_ROOT)}: {', '.join(hits)}")
    if not leaks:
        print("  OK: zero PySide6 imports in headless packages.")
    print()

    print("--- GUI Inline .setStyleSheet() Hotspots (excluding theme.py) ---")
    ss_hits: list[tuple[int, Path]] = []
    if GUI_ROOT.is_dir():
        for path in sorted(GUI_ROOT.rglob("*.py")):
            if path.name == "theme.py":
                continue
            count = path.read_text(encoding="utf-8", errors="replace").count(".setStyleSheet(")
            if count:
                ss_hits.append((count, path))
    ss_hits.sort(reverse=True)
    if ss_hits:
        total_ss = sum(c for c, _ in ss_hits)
        print(f"  Total inline .setStyleSheet() calls: {total_ss}")
        for count, path in ss_hits[:15]:
            print(f"  {count:4d}  {path.relative_to(REPO_ROOT)}")
    else:
        print("  OK: zero inline .setStyleSheet() calls.")
    print()

    print("--- MainWindow Eager Dialog Init Check ---")
    eager = _check_mainwindow_eager_init(GUI_ROOT / "main_window.py")
    if eager:
        for item in eager:
            print(f"  [EAGER] {item}")
    else:
        print("  OK: no flagged eager dialog widgets in MainWindow.__init__.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
