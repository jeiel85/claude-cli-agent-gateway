from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiosqlite

# Schema mirrors docs/08_DATA_MODEL.md. `conversations`, `messages`, `attachments`,
# and `audit_logs` remain out of scope (no attachment upload, no multi-turn
# conversations in the first version per docs/06_QUEUE_CONCURRENCY_AND_CANCELLATION.md
# section 8); `jobs`/`job_events` and, as of GOAL 9, `sessions` are the tables those
# GOALs actually require. `sessions` stands in for docs/08's `users` table: this is
# still single-owner PERSONAL_CLI mode (see app.services.job_manager.OWNER_USER_ID),
# so there is one fixed user and no separate `users` row to own a session.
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

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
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

    async def queue_position(self, job_id: str, created_at: str) -> int:
        # `created_at <= ?` alone ties whenever two jobs share a timestamp (real on
        # Windows, where datetime.now() resolution can be coarser than the
        # microseconds isoformat() prints) - both would count each other, so
        # neither gets a well-defined position. SQLite's implicit `rowid` (jobs'
        # primary key is a TEXT id, so it does not alias rowid) increases strictly
        # in insertion order regardless of clock resolution - unlike `id`
        # (UUIDv7), whose trailing random bytes do NOT preserve submission order
        # for two rows sharing the same millisecond, so it cannot break the tie
        # correctly on its own.
        cursor = await self.conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status = 'queued' "
            "AND (created_at < ? OR (created_at = ? "
            "AND rowid <= (SELECT rowid FROM jobs WHERE id = ?)))",
            (created_at, created_at, job_id),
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

    async def insert_session(
        self, *, session_id: str, user_id: str, created_at: str, expires_at: str
    ) -> None:
        await self.conn.execute(
            "INSERT INTO sessions (id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (session_id, user_id, created_at, expires_at),
        )
        await self.conn.commit()

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        cursor = await self.conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def revoke_session(self, session_id: str, revoked_at: str) -> None:
        await self.conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE id = ?", (revoked_at, session_id)
        )
        await self.conn.commit()

    async def delete_expired_sessions(self, now: str) -> int:
        cursor = await self.conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ? OR revoked_at IS NOT NULL", (now,)
        )
        await self.conn.commit()
        return cursor.rowcount

    async def list_recent_failed(self, limit: int) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT * FROM jobs WHERE status = 'failed' ORDER BY finished_at DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in await cursor.fetchall()]

    # --- docs/07_SECURITY_MODEL.md #7 retention windows, applied in
    # app.services.retention.run_retention_cleanup (docs/13 GOAL 10) ---

    async def clear_diagnostics_before(self, cutoff: str) -> int:
        cursor = await self.conn.execute(
            "UPDATE jobs SET error_detail_redacted = NULL "
            "WHERE finished_at IS NOT NULL AND finished_at <= ? "
            "AND error_detail_redacted IS NOT NULL",
            (cutoff,),
        )
        await self.conn.commit()
        return cursor.rowcount

    async def clear_content_before(self, cutoff: str) -> int:
        # Events (assistant messages, tool summaries) are "content" too, so they
        # are dropped alongside the job's own question/result fields.
        await self.conn.execute(
            "DELETE FROM job_events WHERE job_id IN "
            "(SELECT id FROM jobs WHERE finished_at IS NOT NULL AND finished_at <= ?)",
            (cutoff,),
        )
        cursor = await self.conn.execute(
            "UPDATE jobs SET question_text = NULL, result_json = NULL, raw_result_text = NULL "
            "WHERE finished_at IS NOT NULL AND finished_at <= ? "
            "AND (question_text IS NOT NULL OR result_json IS NOT NULL "
            "OR raw_result_text IS NOT NULL)",
            (cutoff,),
        )
        await self.conn.commit()
        return cursor.rowcount

    async def delete_jobs_before(self, cutoff: str) -> int:
        await self.conn.execute(
            "DELETE FROM job_events WHERE job_id IN "
            "(SELECT id FROM jobs WHERE finished_at IS NOT NULL AND finished_at <= ?)",
            (cutoff,),
        )
        cursor = await self.conn.execute(
            "DELETE FROM jobs WHERE finished_at IS NOT NULL AND finished_at <= ?", (cutoff,)
        )
        await self.conn.commit()
        return cursor.rowcount

    async def backup_to(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        await self.conn.execute("VACUUM INTO ?", (str(path),))
