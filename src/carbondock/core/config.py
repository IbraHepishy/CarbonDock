"""Cross-platform configuration management for CarbonDock."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import sys
from typing import Any


def _default_cpu_count() -> int:
    count = os.cpu_count() or 1
    return max(1, count)


def get_default_config_path() -> Path:
    """Return the cross-platform user configuration file path."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "CarbonDock" / "config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CarbonDock" / "config.json"
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else (Path.home() / ".config")
    return base / "carbondock" / "config.json"


@dataclass
class PDB2PQRConfig:
    forcefield: str = "AMBER"


@dataclass
class VinaConfig:
    cpu: int = field(default_factory=_default_cpu_count)
    exhaustiveness: int = 32
    num_poses: int = 10
    scoring: str = "vina"
    seed: int | None = 42


@dataclass
class AD4Config:
    ga_num_eval: int = 2500000
    ga_run: int = 10
    rmstol: float = 2.0


@dataclass
class ProtonationConfig:
    enabled: bool = True
    program: str = "obabel"
    strip_salts: bool = True
    standardize_tautomers: bool = True


@dataclass
class PLIPConfig:
    enabled: bool = True
    generate_xlsx: bool = True
    generate_xml: bool = True
    generate_pse: bool = False
    top_n_poses: int = 1


@dataclass
class BatchConfig:
    max_parallel_ligands: int = 1
    box_sizing: str = "largest_ligand"
    skip_failed: bool = True


@dataclass
class LogConfig:
    show_window: bool = True
    level: int = 2


@dataclass
class UIConfig:
    theme: str = "light"  # "light" | "dark"
    recent_projects: list[str] = field(default_factory=list)


@dataclass
class CarbonDockConfig:
    pdb2pqr: PDB2PQRConfig = field(default_factory=PDB2PQRConfig)
    vina: VinaConfig = field(default_factory=VinaConfig)
    ad4: AD4Config = field(default_factory=AD4Config)
    protonation: ProtonationConfig = field(default_factory=ProtonationConfig)
    plip: PLIPConfig = field(default_factory=PLIPConfig)
    batch: BatchConfig = field(default_factory=BatchConfig)
    log: LogConfig = field(default_factory=LogConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    tool_paths: dict[str, str] = field(default_factory=dict)

    def add_recent_project(self, path: str | Path, max_items: int = 6) -> None:
        """Normalize, deduplicate, and prepend a project file path to recent_projects."""
        normalized = str(Path(path).expanduser().resolve(strict=False))
        existing = [p for p in self.ui.recent_projects if p and str(Path(p).expanduser().resolve(strict=False)) != normalized]
        self.ui.recent_projects = [normalized, *existing][: max(1, max_items)]

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CarbonDockConfig:
        """Construct a CarbonDockConfig from a dictionary, applying defaults for missing keys."""
        raw_tools = data.get("tool_paths") or {}
        tool_paths = {str(k): str(v) for k, v in raw_tools.items() if v}
        raw_ui = data.get("ui") or {}
        theme_val = str(raw_ui.get("theme", "light")).strip().lower()
        theme = "dark" if theme_val == "dark" else "light"
        raw_recent = raw_ui.get("recent_projects") or []
        recent_projects = [str(p) for p in raw_recent if p] if isinstance(raw_recent, list) else []
        return cls(
            pdb2pqr=PDB2PQRConfig(**data.get("pdb2pqr", {})),
            vina=VinaConfig(**data.get("vina", {})),
            ad4=AD4Config(**data.get("ad4", {})),
            protonation=ProtonationConfig(**data.get("protonation", {})),
            plip=PLIPConfig(**data.get("plip", {})),
            batch=BatchConfig(**data.get("batch", {})),
            log=LogConfig(**data.get("log", {})),
            ui=UIConfig(theme=theme, recent_projects=recent_projects),
            tool_paths=tool_paths,
        )

    def save(self, path: Path | str | None = None) -> Path:
        """Persist configuration as JSON and return the target path."""
        target = Path(path) if path is not None else get_default_config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | str | None = None) -> CarbonDockConfig:
        """Load configuration from JSON, returning defaults if the file does not exist."""
        target = Path(path) if path is not None else get_default_config_path()
        if not target.exists():
            return cls()
        data = json.loads(target.read_text(encoding="utf-8"))
        return cls.from_dict(data)
