"""Cross-platform binary, resource, and Python dependency discovery."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.metadata
import importlib.util
import os
from pathlib import Path
import shutil
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from carbondock.core.config import CarbonDockConfig

KNOWN_TOOLS: tuple[str, ...] = (
    "vina",
    "smina",
    "gnina",
    "autodock4",
    "autogrid4",
    "fpocket",
    "obabel",
    "pdb2pqr",
    "pymol",
    "AD4Zn.dat",
)


def _repo_root() -> Path:
    # src/carbondock/core/paths.py -> repo root
    return Path(__file__).resolve().parents[3]


def _exe_candidates(name: str) -> list[str]:
    if sys.platform == "win32":
        return [f"{name}.exe", f"{name}.bat", f"{name}.cmd", name]
    return [name]


def has_python_vina() -> bool:
    """Return True if the in-process ``vina`` Python package is importable."""
    if sys.modules.get("vina") is not None:
        return True
    try:
        return importlib.util.find_spec("vina") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


@dataclass
class ToolRegistry:
    """Locate external docking/chemistry binaries and parameter files across OSes."""

    overrides: dict[str, Path] = field(default_factory=dict)
    extra_search_dirs: list[Path] = field(default_factory=list)

    def _search_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        env_dir = os.environ.get("CARBONDOCK_BIN_DIR")
        if env_dir:
            dirs.append(Path(env_dir))

        root = _repo_root()
        plat_tag = "win" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            mp = Path(meipass)
            dirs.extend([mp / "bin" / plat_tag, mp / "bin", mp])

        py_dir = Path(sys.executable).resolve().parent
        dirs.extend(
            [
                root / "bin" / plat_tag,
                root / "bin",
                py_dir,
                py_dir / "Scripts",
            ]
        )
        if sys.platform == "win32":
            dirs.append(py_dir / "Library" / "bin")
        dirs.extend(self.extra_search_dirs)
        return dirs

    def find_executable(self, name: str) -> Path | None:
        """Find an executable by override, CARBONDOCK_BIN_DIR, bundled bin/, or PATH."""
        if name in self.overrides:
            override = Path(self.overrides[name])
            if override.exists():
                return override

        candidates = _exe_candidates(name)
        for directory in self._search_dirs():
            if not directory.is_dir():
                continue
            for candidate in candidates:
                path = directory / candidate
                if path.is_file():
                    return path

        for candidate in candidates:
            found = shutil.which(candidate)
            if found:
                return Path(found)
        return None

    def find_ad4zn_dat(self) -> Path | None:
        """Locate the AutoDock4Zn parameter file (AD4Zn.dat)."""
        if "AD4Zn.dat" in self.overrides and Path(self.overrides["AD4Zn.dat"]).is_file():
            return Path(self.overrides["AD4Zn.dat"])
        root = _repo_root()
        candidates = [
            Path(__file__).resolve().parents[1] / "data" / "AD4Zn.dat",
            root / "src" / "carbondock" / "data" / "AD4Zn.dat",
        ]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.insert(0, Path(meipass) / "carbondock" / "data" / "AD4Zn.dat")
        for path in candidates:
            if path.is_file():
                return path
        return None

    @classmethod
    def from_config(cls, config: CarbonDockConfig) -> ToolRegistry:
        """Build a ToolRegistry pre-seeded with persisted overrides from CarbonDockConfig."""
        raw_paths = getattr(config, "tool_paths", None) or {}
        overrides = {str(name): Path(path) for name, path in raw_paths.items() if path}
        return cls(overrides=overrides)

    def scan_directory(
        self,
        directory: Path | str,
        tool_names: list[str] | None = None,
        *,
        max_depth: int = 4,
    ) -> dict[str, Path]:
        """Scan a directory tree for known executables/files and register them as overrides."""
        base = Path(directory)
        if not base.is_dir():
            return {}

        targets = list(tool_names) if tool_names is not None else list(KNOWN_TOOLS)
        candidate_map: dict[str, list[str]] = {}
        for name in targets:
            if name == "AD4Zn.dat":
                candidate_map[name] = ["AD4Zn.dat"]
            elif name == "pdb2pqr":
                candidate_map[name] = _exe_candidates("pdb2pqr") + _exe_candidates("pdb2pqr30")
            else:
                candidate_map[name] = _exe_candidates(name)

        found: dict[str, Path] = {}
        base_parts = len(base.resolve().parts)
        for root_str, dirnames, filenames in os.walk(base):
            cur = Path(root_str)
            depth = len(cur.resolve().parts) - base_parts
            if depth >= max_depth:
                dirnames[:] = []
            file_set = set(filenames)
            for tool_name, candidates in candidate_map.items():
                if tool_name in found:
                    continue
                for cand in candidates:
                    if cand in file_set:
                        matched = cur / cand
                        if matched.is_file():
                            found[tool_name] = matched
                            self.overrides[tool_name] = matched
                            break
            if len(found) == len(targets):
                break
        return found

    def resolve_tool(self, name: str) -> Path | None:
        """Resolve a single tool name (executable or AD4Zn.dat) via overrides or discovery."""
        if name == "AD4Zn.dat":
            return self.find_ad4zn_dat()
        if name == "pdb2pqr":
            return self.find_executable("pdb2pqr") or self.find_executable("pdb2pqr30")
        return self.find_executable(name)

    def missing_tools(self, required: list[str]) -> list[str]:
        """Return required tool names that are unavailable (accounting for Python Vina API)."""
        missing: list[str] = []
        for name in required:
            if self.resolve_tool(name) is not None:
                continue
            if name == "vina" and has_python_vina():
                continue
            missing.append(name)
        return missing

    def discover_all(self) -> dict[str, Path | None]:
        """Return discovered paths for all external tools used by CarbonDock."""
        return {
            "vina": self.find_executable("vina"),
            "smina": self.find_executable("smina"),
            "gnina": self.find_executable("gnina"),
            "autodock4": self.find_executable("autodock4"),
            "autogrid4": self.find_executable("autogrid4"),
            "fpocket": self.find_executable("fpocket"),
            "obabel": self.find_executable("obabel"),
            "pdb2pqr": self.find_executable("pdb2pqr") or self.find_executable("pdb2pqr30"),
            "pymol": self.find_executable("pymol"),
            "AD4Zn.dat": self.find_ad4zn_dat(),
        }


# Map import probe module -> PyPI distribution name
_PYTHON_DEPS: dict[str, tuple[str, str]] = {
    "PySide6": ("PySide6.QtWidgets", "PySide6"),
    "Bio": ("Bio.PDB", "biopython"),
    "rdkit": ("rdkit.Chem", "rdkit"),
    "meeko": ("meeko", "meeko"),
    "openbabel": ("openbabel.pybel", "openbabel-wheel"),
    "pdb2pqr": ("pdb2pqr", "pdb2pqr"),
    "vina": ("vina", "vina"),
    "pyKVFinder": ("pyKVFinder", "pyKVFinder"),
    "plip": ("plip.structure.preparation", "plip"),
    "lxml": ("lxml.etree", "lxml"),
    "pandas": ("pandas", "pandas"),
    "xlsxwriter": ("xlsxwriter", "XlsxWriter"),
    "numpy": ("numpy", "numpy"),
}


def check_python_dependencies() -> dict[str, str | None]:
    """Check which Python 3 packages are actually installed (returning version or None).

    Uses importlib.util.find_spec on a concrete submodule so an un-installed local
    namespace directory (like ./plip in the repo root) is not misreported as installed.
    """
    results: dict[str, str | None] = {}
    for label, (probe_mod, dist_name) in _PYTHON_DEPS.items():
        try:
            spec = importlib.util.find_spec(probe_mod)
        except (ImportError, ModuleNotFoundError, ValueError):
            spec = None
        if spec is None:
            results[label] = None
            continue
        try:
            results[label] = importlib.metadata.version(dist_name)
        except importlib.metadata.PackageNotFoundError:
            results[label] = "installed"
    return results
