from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.db import Database
from app.services.retention import run_retention_cleanup

DIAGNOSTICS_DAYS = 7
CONTENT_DAYS = 30
METADATA_DAYS = 90


@pytest.fixture
async def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "retention.sqlite3")
    await database.connect()
    yield database
    await database.close()


def _iso(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


async def _insert_job(db: Database, job_id: str, *, finished_at: str | None, **overrides: Any) -> None:
    row = {
        "id": job_id,
        "user_id": "owner",
        "workspace_id": "ws",
        "status": "completed",
        "profile": "standard",
        "provider": "claude_cli",
        "model": "sonnet",
        "question_hash": "hash",
        "question_text": "what is here?",
        "prompt_version": "v1",
        "created_at": finished_at or _iso(0),
        "started_at": finished_at or _iso(0),
        "finished_at": finished_at,
        "error_detail_redacted": "stderr tail",
        "result_json": '{"answer_markdown": "hi"}',
        "raw_result_text": "hi",
    }
    row.update(overrides)
    await db.insert_job(row)


async def _run(db: Database) -> Any:
    return await run_retention_cleanup(
        db,
        diagnostics_days=DIAGNOSTICS_DAYS,
        content_days=CONTENT_DAYS,
        metadata_days=METADATA_DAYS,
    )


async def test_fresh_job_is_untouched(db: Database) -> None:
    await _insert_job(db, "fresh", finished_at=_iso(1))
    report = await _run(db)
    assert report.diagnostics_cleared == 0
    assert report.content_cleared == 0
    assert report.jobs_deleted == 0

    row = await db.get_job("fresh")
    assert row is not None
    assert row["error_detail_redacted"] == "stderr tail"
    assert row["question_text"] == "what is here?"


async def test_job_past_diagnostics_days_clears_only_diagnostics(db: Database) -> None:
    await _insert_job(db, "old-diag", finished_at=_iso(DIAGNOSTICS_DAYS + 1))
    report = await _run(db)
    assert report.diagnostics_cleared == 1
    assert report.content_cleared == 0

    row = await db.get_job("old-diag")
    assert row is not None
    assert row["error_detail_redacted"] is None
    assert row["question_text"] == "what is here?"  # content survives past diagnostics_days


async def test_job_past_content_days_clears_content_and_events(db: Database) -> None:
    job_id = "old-content"
    await _insert_job(db, job_id, finished_at=_iso(CONTENT_DAYS + 1))
    await db.insert_event(job_id, "assistant.message", {"markdown": "secret analysis"}, _iso(CONTENT_DAYS + 1))

    report = await _run(db)
    assert report.content_cleared == 1

    row = await db.get_job(job_id)
    assert row is not None  # metadata still retained
    assert row["question_text"] is None
    assert row["result_json"] is None
    assert row["raw_result_text"] is None
    assert row["error_detail_redacted"] is None  # also past diagnostics_days

    assert await db.events_after(job_id, 0) == []


async def test_job_past_metadata_days_is_deleted_entirely(db: Database) -> None:
    job_id = "ancient"
    await _insert_job(db, job_id, finished_at=_iso(METADATA_DAYS + 1))
    await db.insert_event(job_id, "job.completed", {}, _iso(METADATA_DAYS + 1))

    report = await _run(db)
    assert report.jobs_deleted == 1

    assert await db.get_job(job_id) is None
    assert await db.events_after(job_id, 0) == []


async def test_still_running_job_is_never_touched_regardless_of_age(db: Database) -> None:
    # created_at ancient, but finished_at NULL (still running) - must survive
    # every cutoff, since a running job's own started_at could predate the
    # metadata window on a very long-running or stuck job.
    await _insert_job(
        db, "still-running", finished_at=None,
        status="running", created_at=_iso(METADATA_DAYS + 10),
    )
    report = await _run(db)
    assert report.jobs_deleted == 0
    assert report.content_cleared == 0
    assert report.diagnostics_cleared == 0

    row = await db.get_job("still-running")
    assert row is not None
    assert row["question_text"] == "what is here?"


async def test_retention_cleanup_also_deletes_expired_sessions(db: Database) -> None:
    await db.insert_session(
        session_id="expired-session-hash", user_id="owner",
        created_at=_iso(2), expires_at=_iso(1),
    )
    await db.insert_session(
        session_id="live-session-hash", user_id="owner",
        created_at=_iso(0), expires_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    )

    report = await _run(db)
    assert report.sessions_deleted == 1

    assert await db.get_session("expired-session-hash") is None
    assert await db.get_session("live-session-hash") is not None
