"""Transactional SQLite 3 project store (.cdock) with 8-level molecular identity lineage."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from carbondock.core.models import (
    DockingMode,
    DockingProgram,
    LigandStatus,
    Project,
)

CDOCK_SCHEMA_VERSION = "1.0"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_project_db(db_path: Path | str) -> Path:
    """Create the .cdock SQLite schema if missing and return its Path."""
    p = Path(db_path)
    with _connect(p) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS compounds (
                ligand_id TEXT PRIMARY KEY,
                compound_id TEXT NOT NULL,
                name TEXT NOT NULL,
                original_smiles TEXT DEFAULT '',
                standardized_smiles TEXT DEFAULT '',
                inchikey TEXT DEFAULT '',
                state_id TEXT DEFAULT '',
                conformer_id TEXT DEFAULT '',
                atom_map_id TEXT DEFAULT '',
                status TEXT DEFAULT '',
                protonation_backend TEXT DEFAULT '',
                prep_backend TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS poses (
                pose_uid TEXT PRIMARY KEY,
                ligand_id TEXT NOT NULL,
                engine TEXT DEFAULT '',
                pose_id INTEGER NOT NULL,
                is_offtarget INTEGER DEFAULT 0,
                affinity_kcal REAL,
                cnn_score REAL,
                cnn_affinity REAL,
                ref_rmsd REAL,
                bond_order_preserved INTEGER DEFAULT 0,
                audit_status TEXT DEFAULT '',
                audit_json TEXT DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS cache_entries (
                cache_key TEXT PRIMARY KEY,
                stage TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS provenance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event TEXT NOT NULL,
                detail_json TEXT DEFAULT '{}'
            );

            CREATE INDEX IF NOT EXISTS idx_compounds_compound_id ON compounds(compound_id);
            CREATE INDEX IF NOT EXISTS idx_compounds_inchikey ON compounds(inchikey);
            CREATE INDEX IF NOT EXISTS idx_poses_ligand_id ON poses(ligand_id);
            CREATE INDEX IF NOT EXISTS idx_poses_engine ON poses(engine);
            CREATE INDEX IF NOT EXISTS idx_provenance_event ON provenance(event);
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)",
            ("cdock_schema_version", CDOCK_SCHEMA_VERSION),
        )
        conn.commit()
    return p


def record_provenance(db_path: Path | str, event: str, detail: dict[str, Any] | None = None) -> None:
    """Append an immutable provenance event into the .cdock SQLite store."""
    init_project_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO provenance (timestamp, event, detail_json) VALUES (?, ?, ?)",
            (_utc_now(), event, json.dumps(detail or {})),
        )
        conn.commit()


def save_project_db(project: Project, db_path: Path | str | None = None) -> Path:
    """Persist the complete Project snapshot and relational identity/pose tables to .cdock."""
    from carbondock.core.project_io import build_project_payload

    target = Path(db_path) if db_path is not None else project.db_path
    init_project_db(target)
    payload = build_project_payload(project)
    now = _utc_now()

    with _connect(target) as conn:
        meta_rows = [
            ("cdock_schema_version", CDOCK_SCHEMA_VERSION),
            ("name", project.name),
            ("program", project.program.value if isinstance(project.program, DockingProgram) else str(project.program)),
            ("mode", project.mode.value if isinstance(project.mode, DockingMode) else str(project.mode)),
            ("updated_at", now),
            ("project_json", json.dumps(payload)),
        ]
        conn.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            meta_rows,
        )

        conn.execute("DELETE FROM compounds")
        conn.execute("DELETE FROM poses")

        for lig in project.ligands:
            st_val = lig.status.value if isinstance(lig.status, LigandStatus) else str(lig.status)
            conn.execute(
                """
                INSERT INTO compounds (
                    ligand_id, compound_id, name, original_smiles, standardized_smiles,
                    inchikey, state_id, conformer_id, atom_map_id, status,
                    protonation_backend, prep_backend
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lig.id,
                    lig.effective_parent_id,
                    lig.name,
                    lig.original_smiles or "",
                    lig.standardized_smiles or (lig.smiles or ""),
                    lig.inchikey or "",
                    lig.state_id or f"{lig.effective_parent_id}:{lig.state_label or 'parent'}",
                    lig.conformer_id or "",
                    lig.atom_map_id or "",
                    st_val,
                    lig.protonation_backend or "",
                    lig.prep_backend or "",
                ),
            )

            def _insert_pose(pose: Any, engine_label: str, is_off: int, lig_id: str) -> None:
                eng_key = engine_label or pose.engine or ""
                uid = f"{lig_id}:{eng_key or 'default'}:{'off' if is_off else 'tgt'}:{pose.pose_id}"
                audit_dict = pose.audit if isinstance(pose.audit, dict) else {}
                conn.execute(
                    """
                    INSERT OR REPLACE INTO poses (
                        pose_uid, ligand_id, engine, pose_id, is_offtarget,
                        affinity_kcal, cnn_score, cnn_affinity, ref_rmsd,
                        bond_order_preserved, audit_status, audit_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        lig_id,
                        eng_key,
                        int(pose.pose_id),
                        is_off,
                        float(pose.affinity_kcal),
                        pose.cnn_score,
                        pose.cnn_affinity,
                        pose.ref_rmsd,
                        1 if pose.bond_order_preserved else 0,
                        str(audit_dict.get("status", "")),
                        json.dumps(audit_dict),
                    ),
                )

            for p in lig.target_poses:
                _insert_pose(p, p.engine, 0, lig.id)
            for p in lig.offtarget_poses:
                _insert_pose(p, p.engine, 1, lig.id)
            for ek, plist in lig.engine_poses.items():
                for p in plist:
                    _insert_pose(p, ek, 0, lig.id)
            for ek, plist in lig.offtarget_engine_poses.items():
                for p in plist:
                    _insert_pose(p, ek, 1, lig.id)

        conn.execute(
            "INSERT INTO provenance (timestamp, event, detail_json) VALUES (?, ?, ?)",
            (now, "save_project", json.dumps({"ligands": len(project.ligands), "tools": list(project.used_tools)})),
        )
        conn.commit()
    return target


def load_project_db(db_path: Path | str) -> Project:
    """Load a Project from a .cdock SQLite database."""
    from carbondock.core.project_io import project_from_payload

    src = Path(db_path)
    if not src.is_file():
        raise FileNotFoundError(f"CarbonDock database not found: {src}")
    with _connect(src) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = 'project_json'").fetchone()
    if row is None or not row["value"]:
        raise ValueError(f"Database '{src}' does not contain a saved project snapshot.")
    payload = json.loads(str(row["value"]))
    return project_from_payload(payload)


def query_compound_lineage(db_path: Path | str) -> list[dict[str, Any]]:
    """Return the relational 8-level molecular identity lineage table from a .cdock file."""
    src = Path(db_path)
    if not src.is_file():
        return []
    with _connect(src) as conn:
        rows = conn.execute(
            """
            SELECT ligand_id, compound_id, name, original_smiles, standardized_smiles,
                   inchikey, state_id, conformer_id, atom_map_id, status,
                   protonation_backend, prep_backend
            FROM compounds
            ORDER BY ligand_id
            """
        ).fetchall()
    return [dict(r) for r in rows]
