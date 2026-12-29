"""Content-addressed SHA-256 caching backed by the project's .cdock SQLite store."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from carbondock.core.models import DockingBox, PoseResult
from carbondock.core.project_db import _connect, init_project_db


def sha256_file(path: Path | str) -> str:
    """Compute hex SHA-256 digest of a file's contents ('' if missing)."""
    p = Path(path)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    with open(p, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_docking_cache_key(
    receptor_path: Path | str | None,
    ligand_path: Path | str | None,
    box: DockingBox | None,
    engine_name: str,
    engine_params: dict[str, Any] | None = None,
    *,
    score_only: bool = False,
) -> str:
    """Compute a canonical SHA-256 cache key over inputs, box, engine, and parameters."""
    box_spec: dict[str, Any] = {}
    if box is not None and not score_only:
        box_spec = {
            "center": [round(float(x), 4) for x in box.center] if box.center else None,
            "size": [round(float(x), 2) for x in box.size] if box.size else None,
            "spacing": round(float(box.spacing), 4),
        }
    canonical = {
        "schema": 1,
        "engine": str(engine_name).strip().lower(),
        "score_only": bool(score_only),
        "receptor_sha256": sha256_file(receptor_path) if receptor_path else "",
        "ligand_sha256": sha256_file(ligand_path) if ligand_path else "",
        "box": box_spec,
        "params": dict(sorted((engine_params or {}).items())),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class DockingCache:
    """Persistent SHA-256 docking cache stored in the `cache_entries` table of `.cdock`."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        init_project_db(self.db_path)

    def get(self, cache_key: str) -> list[PoseResult] | None:
        """Return cached poses if present AND all referenced pose files still exist on disk."""
        from carbondock.core.project_io import _deserialize_pose

        with _connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT payload_json FROM cache_entries WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row is None or not row[0]:
            return None
        try:
            data = json.loads(str(row[0]))
            raw_poses = data.get("poses") or []
            poses = [_deserialize_pose(p) for p in raw_poses]
        except Exception:  # noqa: BLE001
            return None
        if not poses:
            return None
        for pose in poses:
            if pose.pdb_path is not None and not Path(pose.pdb_path).is_file():
                return None
            if pose.sdf_path is not None and not Path(pose.sdf_path).is_file():
                return None
        return poses

    def put(
        self,
        cache_key: str,
        poses: list[PoseResult],
        *,
        stage: str = "dock",
        meta: dict[str, Any] | None = None,
    ) -> None:
        """Store poses under cache_key inside `.cdock`."""
        from carbondock.core.project_io import _serialize_pose

        payload = {
            "poses": [_serialize_pose(p) for p in poses],
            "meta": dict(meta or {}),
        }
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with _connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO cache_entries (cache_key, stage, created_at, payload_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    stage=excluded.stage,
                    created_at=excluded.created_at,
                    payload_json=excluded.payload_json
                """,
                (cache_key, stage, now, json.dumps(payload)),
            )

    def clear(self) -> int:
        """Delete all cached entries and return the number of rows removed."""
        with _connect(self.db_path) as conn:
            cur = conn.execute("DELETE FROM cache_entries")
            return int(cur.rowcount or 0)


def compute_admet_cache_key(canonical_smiles: str, plugin_version: str = "") -> str:
    """Compute a canonical SHA-256 cache key for an ADMET-AI ML prediction."""
    canonical = {
        "schema": 1,
        "stage": "admet",
        "smiles": str(canonical_smiles).strip(),
        "plugin_version": str(plugin_version).strip(),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ADMETCache:
    """Persistent SHA-256 ADMET prediction cache backed by `cache_entries` in `.cdock`."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        init_project_db(self.db_path)

    def get(self, cache_key: str) -> dict[str, Any] | None:
        """Return cached ADMET profile dict if present and valid JSON."""
        with _connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT payload_json FROM cache_entries WHERE cache_key = ? AND stage = 'admet'",
                (cache_key,),
            ).fetchone()
        if row is None or not row[0]:
            return None
        try:
            data = json.loads(str(row[0]))
            profile = data.get("profile")
            return dict(profile) if isinstance(profile, dict) else None
        except Exception:  # noqa: BLE001
            return None

    def put(
        self,
        cache_key: str,
        profile: dict[str, Any],
        *,
        meta: dict[str, Any] | None = None,
    ) -> None:
        """Store an ADMET prediction profile under cache_key inside `.cdock`."""
        payload = {
            "profile": dict(profile),
            "meta": dict(meta or {}),
        }
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with _connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO cache_entries (cache_key, stage, created_at, payload_json)
                VALUES (?, 'admet', ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    stage=excluded.stage,
                    created_at=excluded.created_at,
                    payload_json=excluded.payload_json
                """,
                (cache_key, now, json.dumps(payload)),
            )
