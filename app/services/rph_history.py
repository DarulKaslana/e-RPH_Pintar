from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.config import settings
from app.models import BorangRPH


class RPHHistoryStore:
    """Local SQLite store for saving and retrieving generated Borang RPH records."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.sqlite_db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rph_history (
                    id TEXT PRIMARY KEY,
                    subjek TEXT NOT NULL,
                    tingkatan_tahun TEXT NOT NULL,
                    kelas TEXT NOT NULL,
                    sp_kod TEXT NOT NULL,
                    tajuk TEXT NOT NULL,
                    tarikh TEXT NOT NULL,
                    rph_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def save(self, rph: BorangRPH) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO rph_history
                (id, subjek, tingkatan_tahun, kelas, sp_kod, tajuk, tarikh, rph_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rph.id,
                    rph.subjek,
                    rph.tingkatan_tahun,
                    rph.kelas,
                    rph.sp_kod,
                    rph.tajuk,
                    rph.tarikh,
                    rph.model_dump_json(),
                ),
            )

    def list_recent(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, subjek, tingkatan_tahun, kelas, sp_kod, tajuk, tarikh, created_at
                FROM rph_history
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get(self, rph_id: str) -> BorangRPH | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT rph_json FROM rph_history WHERE id = ?",
                (rph_id,),
            ).fetchone()
        if not row:
            return None
        return BorangRPH(**json.loads(row["rph_json"]))

    def delete(self, rph_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM rph_history WHERE id = ?", (rph_id,))
            return cur.rowcount > 0
