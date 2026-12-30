"""Cross-platform binary, resource, and Python dependency discovery."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.metadata
import importlib.resources
import importlib.util
import os
from pathlib import Path
import shutil
import sys
from typing import TYPE_CHECKING

from carbondock.core.wsl_bridge import is_wsl_uri, make_wsl_uri, parse_wsl_uri

if TYPE_CHECKING:
    from carbondock.core.config import CarbonDockConfig

OPTIONAL_PYTHON_DEPS: frozenset[str] = frozenset({"Bio", "pandas"})

KNOWN_TOOLS: tuple[str, ...] = (
    "vina",
    "smina",
    "gnina",
    "autodock4",
    "autogrid4",
    "fpocket",
    "p2rank",
    "obabel",
    "pdb2pqr",
    "pymol",
    "AD4Zn.dat",
)


def _repo_root() -> Path:
    # src/carbondock/core/paths.py -> repo root
    return Path(__file__).resolve().parents[3]


def get_bundled_guided_example_dir() -> Path | None:
    """Locate the bundled 4ASD VEGFR-2 guided example inside installed packages or source tree."""
    candidates: list[Path] = []
    try:
        pkg_res = importlib.resources.files("carbondock") / "data" / "examples" / "4asd_vegfr2"
        candidates.append(Path(str(pkg_res)))
    except Exception:  # noqa: BLE001
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "carbondock" / "data" / "examples" / "4asd_vegfr2")
    candidates.extend(
        [
            Path(__file__).resolve().parents[1] / "data" / "examples" / "4asd_vegfr2",
            _repo_root() / "docs" / "examples" / "4asd_vegfr2_example",
        ]
    )
    for folder in candidates:
        if (folder / "4asd.pdb").is_file():
            return folder
    return None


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
    wsl_overrides: dict[str, str] = field(default_factory=dict)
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
            ]
        )
        if sys.platform == "win32":
            # Prefer Conda native binaries (Library\bin\obabel.exe) over Python Scripts shims.
            dirs.append(py_dir / "Library" / "bin")
        dirs.append(py_dir / "Scripts")
        try:
            from carbondock.core.config import get_default_config_path

            cfg_root = get_default_config_path().parent
            for container in (cfg_root / "tools", cfg_root / "plugins"):
                if not container.is_dir():
                    continue
                if container.name == "tools":
                    dirs.append(container)
                for sub in sorted(container.iterdir()):
                    if not sub.is_dir():
                        continue
                    if container.name == "tools":
                        dirs.append(sub)
                    if sub.name.endswith("_env"):
                        if sys.platform == "win32":
                            dirs.append(sub / "Library" / "bin")
                        dirs.append(sub / "bin")
                        if sys.platform == "win32":
                            dirs.append(sub / "Scripts")
        except Exception:  # noqa: BLE001
            pass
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

    def resolve_wsl_tool(self, name: str) -> tuple[str, str] | None:
        """Return ``(distro, linux_path)`` if ``name`` is configured via a ``wsl://`` URI."""
        raw = self.wsl_overrides.get(name)
        if raw:
            parsed = parse_wsl_uri(raw)
            if parsed is not None:
                return parsed
        if name in self.overrides:
            parsed = parse_wsl_uri(self.overrides[name])
            if parsed is not None:
                return parsed
        return None

    def describe_tool(self, name: str) -> str | None:
        """Return a display-safe path or ``wsl://`` URI string for ``name`` (or None)."""
        wsl = self.resolve_wsl_tool(name)
        if wsl is not None:
            return make_wsl_uri(wsl[0], wsl[1])
        resolved = self.resolve_tool(name)
        return str(resolved) if resolved is not None else None

    @classmethod
    def from_config(cls, config: CarbonDockConfig) -> ToolRegistry:
        """Build a ToolRegistry pre-seeded with persisted overrides from CarbonDockConfig."""
        raw_paths = getattr(config, "tool_paths", None) or {}
        overrides: dict[str, Path] = {}
        wsl_overrides: dict[str, str] = {}
        for name, path in raw_paths.items():
            if not path:
                continue
            key = str(name)
            val = str(path)
            if is_wsl_uri(val):
                parsed = parse_wsl_uri(val)
                wsl_overrides[key] = make_wsl_uri(parsed[0], parsed[1]) if parsed else val
            else:
                overrides[key] = Path(val)
        return cls(overrides=overrides, wsl_overrides=wsl_overrides)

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
            elif name == "p2rank":
                candidate_map[name] = _exe_candidates("prank") + _exe_candidates("p2rank")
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

    def _find_p2rank(self) -> Path | None:
        """Locate P2Rank launcher (prank/prank.bat/prank.sh/p2rank) from overrides, bin dirs, or nested folders."""
        exe_names = (
            ("prank.bat", "prank.cmd", "prank", "p2rank.bat", "p2rank")
            if sys.platform == "win32"
            else ("prank", "prank.sh", "p2rank")
        )

        def _scan_p2rank_dir(base: Path, max_depth: int = 3) -> Path | None:
            base_parts = len(base.resolve().parts)
            for root_str, dirnames, filenames in os.walk(base):
                cur = Path(root_str)
                depth = len(cur.resolve().parts) - base_parts
                if depth >= max_depth:
                    dirnames[:] = []
                file_set = set(filenames)
                for cand in exe_names:
                    if cand in file_set:
                        matched = cur / cand
                        if matched.is_file():
                            return matched
            return None

        for key in ("p2rank", "prank"):
            if key in self.overrides:
                ov = Path(self.overrides[key])
                if ov.is_file():
                    return ov
                if ov.is_dir():
                    nested = _scan_p2rank_dir(ov, max_depth=3)
                    if nested is not None:
                        return nested

        for cand in ("prank", "prank.sh", "p2rank") if sys.platform != "win32" else ("prank", "p2rank"):
            hit = self.find_executable(cand)
            if hit is not None and hit.is_file():
                return hit

        py_dir = Path(sys.executable).resolve().parent
        nested_roots: list[Path] = list(self._search_dirs())
        for extra in (py_dir.parent / "share", py_dir.parent / "opt"):
            if extra.is_dir():
                nested_roots.append(extra)
        for p_entry in os.environ.get("PATH", "").split(os.pathsep):
            if p_entry:
                nested_roots.append(Path(p_entry))

        seen_roots: set[Path] = set()
        for root_dir in nested_roots:
            try:
                norm = root_dir.resolve()
            except OSError:
                continue
            if norm in seen_roots or not norm.is_dir():
                continue
            seen_roots.add(norm)
            for pattern in ("p2rank*", "p2rank/p2rank*"):
                for sub in sorted(norm.glob(pattern)):
                    if sub.is_dir():
                        hit = _scan_p2rank_dir(sub, max_depth=2)
                        if hit is not None:
                            return hit
        return None

    def resolve_tool(self, name: str) -> Path | None:
        """Resolve a single tool name (executable or AD4Zn.dat) via overrides or discovery."""
        if name == "AD4Zn.dat":
            return self.find_ad4zn_dat()
        if name == "pdb2pqr":
            return self.find_executable("pdb2pqr") or self.find_executable("pdb2pqr30")
        if name == "p2rank":
            return self._find_p2rank()
        return self.find_executable(name)

    def missing_tools(self, required: list[str]) -> list[str]:
        """Return required tool names that are unavailable (accounting for Python Vina & WSL2)."""
        missing: list[str] = []
        for name in required:
            if self.resolve_wsl_tool(name) is not None:
                continue
            if self.resolve_tool(name) is not None:
                continue
            if name == "vina" and has_python_vina():
                continue
            missing.append(name)
        return missing

    def discover_all(self) -> dict[str, Path | None]:
        """Return discovered paths for all external tools used by CarbonDock."""
        def _native_or_wsl(tool_name: str) -> Path | None:
            wsl = self.resolve_wsl_tool(tool_name)
            if wsl is not None:
                return Path(make_wsl_uri(wsl[0], wsl[1]))
            return self.find_executable(tool_name)

        return {
            "vina": self.find_executable("vina"),
            "smina": self.find_executable("smina"),
            "gnina": _native_or_wsl("gnina"),
            "autodock4": self.find_executable("autodock4"),
            "autogrid4": self.find_executable("autogrid4"),
            "fpocket": _native_or_wsl("fpocket"),
            "p2rank": self.resolve_tool("p2rank"),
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
    "gemmi": ("gemmi", "gemmi"),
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
    "scipy": ("scipy", "scipy"),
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
