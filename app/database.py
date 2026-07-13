from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Sequence


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    """Small SQLite repository with explicit, idempotent migrations."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            if connection.in_transaction:
                connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            topic TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT,
            model TEXT NOT NULL,
            num_ctx INTEGER NOT NULL,
            temperature REAL NOT NULL,
            max_turns INTEGER NOT NULL,
            buffer_mode TEXT NOT NULL,
            auto_tts INTEGER NOT NULL DEFAULT 1,
            current_turn INTEGER NOT NULL DEFAULT 0,
            summary_json TEXT NOT NULL DEFAULT '{}',
            final_synthesis TEXT,
            settings_json TEXT NOT NULL DEFAULT '{}',
            error_message TEXT
        );
        CREATE TABLE IF NOT EXISTS session_characters (
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            character_id TEXT NOT NULL,
            display_order INTEGER NOT NULL,
            participation_weight REAL NOT NULL DEFAULT 1,
            PRIMARY KEY (session_id, character_id)
        );
        CREATE TABLE IF NOT EXISTS turns (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            turn_number INTEGER NOT NULL,
            speaker_id TEXT NOT NULL,
            speech TEXT NOT NULL,
            spoken_text TEXT NOT NULL,
            stance TEXT NOT NULL,
            references_json TEXT NOT NULL DEFAULT '[]',
            addressed_turn_id TEXT,
            keywords_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL,
            generation_ms INTEGER NOT NULL DEFAULT 0,
            tts_ms INTEGER NOT NULL DEFAULT 0,
            audio_duration_ms INTEGER NOT NULL DEFAULT 0,
            audio_path TEXT,
            created_at TEXT NOT NULL,
            played_at TEXT,
            finished_at TEXT,
            was_repaired INTEGER NOT NULL DEFAULT 0,
            validation_notes TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_turn_session_number
            ON turns(session_id, turn_number);
        CREATE INDEX IF NOT EXISTS idx_turn_session_status
            ON turns(session_id, status);
        CREATE TABLE IF NOT EXISTS interventions (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            applied_from_turn INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_intervention_session
            ON interventions(session_id, created_at);
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
        with self._lock, self.connect() as connection:
            # journal_mode is persisted in the database file. Negotiating it on
            # every short-lived read connection adds needless locking and I/O.
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(schema)

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        with self._lock, self.connect() as connection:
            connection.execute(sql, tuple(params))

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        with self._lock, self.connect() as connection:
            row = connection.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self._lock, self.connect() as connection:
            return [dict(row) for row in connection.execute(sql, tuple(params)).fetchall()]

    def create_session(self, session: dict[str, Any], characters: list[dict[str, Any]]) -> None:
        fields = (
            "id", "topic", "status", "created_at", "updated_at", "model",
            "num_ctx", "temperature", "max_turns", "buffer_mode", "auto_tts",
            "current_turn", "summary_json", "settings_json",
        )
        values = [session[field] for field in fields]
        placeholders = ",".join("?" for _ in fields)
        with self._lock, self.connect() as connection:
            connection.execute(
                f"INSERT INTO sessions ({','.join(fields)}) VALUES ({placeholders})",
                values,
            )
            connection.executemany(
                """INSERT INTO session_characters
                   (session_id, character_id, display_order, participation_weight)
                   VALUES (?, ?, ?, ?)""",
                [
                    (
                        session["id"], item["id"], index,
                        float(item.get("participation_weight", 1)),
                    )
                    for index, item in enumerate(characters)
                ],
            )

    def update_session(self, session_id: str, **values: Any) -> None:
        allowed = {
            "status", "updated_at", "started_at", "completed_at", "current_turn",
            "summary_json", "final_synthesis", "settings_json", "error_message",
        }
        changes = {key: value for key, value in values.items() if key in allowed}
        if not changes:
            return
        changes.setdefault("updated_at", utc_now())
        clause = ", ".join(f"{key} = ?" for key in changes)
        self.execute(
            f"UPDATE sessions SET {clause} WHERE id = ?",
            [*changes.values(), session_id],
        )

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        return self.fetch_one("SELECT * FROM sessions WHERE id = ?", (session_id,))

    def list_sessions(self) -> list[dict[str, Any]]:
        return self.fetch_all(
            """SELECT s.*, COUNT(t.id) AS turn_count
               FROM sessions s LEFT JOIN turns t ON t.session_id = s.id
               GROUP BY s.id ORDER BY s.created_at DESC"""
        )

    def get_session_character_ids(self, session_id: str) -> list[str]:
        rows = self.fetch_all(
            """SELECT character_id FROM session_characters
               WHERE session_id = ? ORDER BY display_order""",
            (session_id,),
        )
        return [str(row["character_id"]) for row in rows]

    def get_session_characters(self, session_id: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            """SELECT character_id, display_order, participation_weight
               FROM session_characters WHERE session_id = ? ORDER BY display_order""",
            (session_id,),
        )

    def insert_turn(self, turn: dict[str, Any]) -> None:
        fields = (
            "id", "session_id", "turn_number", "speaker_id", "speech", "spoken_text",
            "stance", "references_json", "addressed_turn_id", "keywords_json", "status",
            "generation_ms", "tts_ms", "audio_duration_ms", "audio_path", "created_at",
            "was_repaired", "validation_notes",
        )
        self.execute(
            f"INSERT INTO turns ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
            [turn.get(field) for field in fields],
        )

    def update_turn(self, turn_id: str, **values: Any) -> None:
        allowed = {
            "status", "tts_ms", "audio_duration_ms", "audio_path", "played_at",
            "finished_at", "validation_notes", "speech", "spoken_text",
        }
        changes = {key: value for key, value in values.items() if key in allowed}
        if not changes:
            return
        clause = ", ".join(f"{key} = ?" for key in changes)
        self.execute(f"UPDATE turns SET {clause} WHERE id = ?", [*changes.values(), turn_id])

    def get_turn(self, session_id: str, turn_id: str) -> dict[str, Any] | None:
        return self.fetch_one(
            "SELECT * FROM turns WHERE session_id = ? AND id = ?", (session_id, turn_id)
        )

    def get_turns(self, session_id: str, *, include_discarded: bool = False) -> list[dict[str, Any]]:
        condition = "" if include_discarded else " AND status != 'discarded'"
        return self.fetch_all(
            f"SELECT * FROM turns WHERE session_id = ?{condition} ORDER BY turn_number",
            (session_id,),
        )

    def discard_unplayed_turns(self, session_id: str) -> list[str]:
        rows = self.fetch_all(
            """SELECT id, audio_path FROM turns WHERE session_id = ?
               AND finished_at IS NULL AND status NOT IN ('playing', 'played', 'discarded')""",
            (session_id,),
        )
        ids = [str(row["id"]) for row in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            self.execute(f"UPDATE turns SET status = 'discarded' WHERE id IN ({placeholders})", ids)
        return [str(row["audio_path"]) for row in rows if row.get("audio_path")]

    def delete_unplayed_turns(self, session_id: str) -> list[str]:
        rows = self.fetch_all(
            """SELECT id, audio_path FROM turns WHERE session_id = ?
               AND finished_at IS NULL AND status NOT IN ('playing', 'played')""",
            (session_id,),
        )
        ids = [str(row["id"]) for row in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            self.execute(f"DELETE FROM turns WHERE id IN ({placeholders})", ids)
        return [str(row["audio_path"]) for row in rows if row.get("audio_path")]

    def add_intervention(self, intervention: dict[str, Any]) -> None:
        self.execute(
            """INSERT INTO interventions
               (id, session_id, content, created_at, applied_from_turn)
               VALUES (?, ?, ?, ?, ?)""",
            (
                intervention["id"], intervention["session_id"], intervention["content"],
                intervention["created_at"], intervention["applied_from_turn"],
            ),
        )

    def get_interventions(self, session_id: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM interventions WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        )

    def delete_session(self, session_id: str) -> None:
        self.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def recover_interrupted_sessions(self) -> int:
        now = utc_now()
        with self._lock, self.connect() as connection:
            cursor = connection.execute(
                """UPDATE sessions SET status = 'interrupted', updated_at = ?
                   WHERE status IN ('preparing', 'ready', 'running', 'paused', 'stopping')""",
                (now,),
            )
            connection.execute(
                """UPDATE turns SET status = 'discarded'
                   WHERE status IN ('generating', 'generated', 'tts', 'tts_pending') OR
                         (status = 'ready' AND (audio_path IS NULL OR audio_duration_ms <= 0))"""
            )
            return int(cursor.rowcount)

    def get_settings(self) -> dict[str, Any]:
        rows = self.fetch_all("SELECT key, value_json FROM settings")
        result: dict[str, Any] = {}
        for row in rows:
            try:
                result[str(row["key"])] = json.loads(row["value_json"])
            except json.JSONDecodeError:
                continue
        return result

    def save_settings(self, values: dict[str, Any]) -> None:
        now = utc_now()
        with self._lock, self.connect() as connection:
            connection.executemany(
                """INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET
                     value_json = excluded.value_json, updated_at = excluded.updated_at""",
                [(key, json.dumps(value, ensure_ascii=False), now) for key, value in values.items()],
            )
