from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiosqlite

# Schema mirrors docs/08_DATA_MODEL.md. `users`, `conversations`, `messages`,
# `attachments`, and `audit_logs` are out of scope for GOAL 0-8 (no auth/GOAL 9,
# no attachment upload, no multi-turn conversations in the first version per
# docs/06_QUEUE_CONCURRENCY_AND_CANCELLATION.md section 8); `jobs`/`job_events`
# are the tables those GOALs actually require.
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    status TEXT NOT NULL,
    profile TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'claude_cli',
    model TEXT,
    question_hash TEXT NOT NULL,
    question_text TEXT,
    prompt_version TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    heartbeat_at TEXT,
    worker_id TEXT,
    process_pid INTEGER,
    exit_code INTEGER,
    error_code TEXT,
    error_detail_redacted TEXT,
    result_json TEXT,
    raw_result_text TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_user_created ON jobs(user_id, created_at);

CREATE TABLE IF NOT EXISTS job_events (
    job_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (job_id, seq)
);
"""

_JOB_COLUMNS = (
    "id", "user_id", "workspace_id", "status", "profile", "provider", "model",
    "question_hash", "question_text", "prompt_version", "created_at", "started_at",
    "finished_at", "heartbeat_at", "worker_id", "process_pid", "exit_code", "error_code",
    "error_detail_redacted", "result_json", "raw_result_text",
)


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not connected; call connect() first")
        return self._conn

    async def connect(self) -> None:
        if str(self.path) != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA synchronous=NORMAL")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def insert_job(self, row: dict[str, Any]) -> None:
        columns = ", ".join(_JOB_COLUMNS)
        placeholders = ", ".join(f":{c}" for c in _JOB_COLUMNS)
        await self.conn.execute(
            f"INSERT INTO jobs ({columns}) VALUES ({placeholders})",
            {c: row.get(c) for c in _JOB_COLUMNS},
        )
        await self.conn.commit()

    async def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        assignments = ", ".join(f"{key} = :{key}" for key in fields)
        params: dict[str, Any] = dict(fields)
        params["id"] = job_id
        await self.conn.execute(f"UPDATE jobs SET {assignments} WHERE id = :id", params)
        await self.conn.commit()

    async def get_job(self, job_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        if user_id is not None:
            cursor = await self.conn.execute(
                "SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)
            )
        else:
            cursor = await self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def list_queued(self) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at"
        )
        return [dict(r) for r in await cursor.fetchall()]

    async def list_running(self) -> list[dict[str, Any]]:
        cursor = await self.conn.execute("SELECT * FROM jobs WHERE status = 'running'")
        return [dict(r) for r in await cursor.fetchall()]

    async def queue_position(self, created_at: str) -> int:
        cursor = await self.conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status = 'queued' AND created_at <= ?",
            (created_at,),
        )
        row = await cursor.fetchone()
        return int(row[0]) if row else 0

    async def insert_event(
        self, job_id: str, event_type: str, payload: dict[str, Any], created_at: str
    ) -> int:
        cursor = await self.conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM job_events WHERE job_id = ?", (job_id,)
        )
        next_seq_row = await cursor.fetchone()
        assert next_seq_row is not None  # aggregate query always yields exactly one row
        seq = next_seq_row[0]
        await self.conn.execute(
            "INSERT INTO job_events (job_id, seq, event_type, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (job_id, seq, event_type, json.dumps(payload, ensure_ascii=False), created_at),
        )
        await self.conn.commit()
        return int(seq)

    async def events_after(self, job_id: str, start: int) -> list[tuple[int, str, dict[str, Any]]]:
        cursor = await self.conn.execute(
            "SELECT seq, event_type, payload_json FROM job_events "
            "WHERE job_id = ? AND seq > ? ORDER BY seq",
            (job_id, start),
        )
        rows = await cursor.fetchall()
        return [(r["seq"], r["event_type"], json.loads(r["payload_json"])) for r in rows]
