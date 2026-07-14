from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.db import Database
from app.models import JobStatus, RunProfile, Workspace
from app.services.claude_cli import ClaudeCliConfig, ClaudeCliProvider
from app.services.job_manager import OWNER_USER_ID, JobManager
from tests.conftest import WriteFakeClaude


def _make_manager(
    tmp_path: Path, script: Path, *, max_queue: int = 20, timeout_seconds: float = 10.0
) -> JobManager:
    db = Database(tmp_path / "gateway.sqlite3")
    provider = ClaudeCliProvider(ClaudeCliConfig(executable=str(script)))
    manager = JobManager(provider, db, max_queue=max_queue, data_dir=tmp_path / "data")
    manager.workspaces["ws"] = Workspace(id="ws", name="WS", roots=(script.parent,))
    manager.profiles["standard"] = RunProfile(
        max_turns=5, timeout_seconds=timeout_seconds, max_output_bytes=16_777_216
    )
    return manager


async def _wait_for_terminal(manager: JobManager, job_id: str, timeout_seconds: float = 10.0) -> None:
    async def poll() -> None:
        while True:
            job = await manager.get_job(job_id)
            if job and job.status in {
                JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_UNSTRUCTURED_RESULT,
                JobStatus.FAILED, JobStatus.CANCELLED,
            }:
                return
            await asyncio.sleep(0.05)

    await asyncio.wait_for(poll(), timeout=timeout_seconds)


async def test_submit_with_unstructured_result_falls_back(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    """The fake CLI's "normal" scenario answers in plain text, not the JSON
    envelope the system prompt asks for - this must not fail the job."""
    manager = _make_manager(tmp_path, write_fake_claude("normal"))
    await manager.start()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        assert job.status == JobStatus.QUEUED
        assert job.prompt_version == "code-analysis/v1"
        await _wait_for_terminal(manager, job.id)
        final = await manager.get_job(job.id)
        assert final is not None
        assert final.status == JobStatus.COMPLETED_WITH_UNSTRUCTURED_RESULT
        assert final.raw_result_text == "the answer is 42"
        assert final.result_json is None

        events = await manager.db.events_after(job.id, 0)
        assert [e[1] for e in events] == [
            "job.queued", "job.started", "assistant.message", "job.completed",
        ]
    finally:
        await manager.db.close()


async def test_submit_with_structured_result_completes(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("structured_result"))
    await manager.start()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        await _wait_for_terminal(manager, job.id)
        final = await manager.get_job(job.id)
        assert final is not None
        assert final.status == JobStatus.COMPLETED
        assert final.result_json is not None
        parsed = json.loads(final.result_json)
        assert parsed["summary"] == "Found the answer."
        assert parsed["evidence"][0]["path"] == "README.md"
    finally:
        await manager.db.close()


async def test_stop_does_not_hang_while_a_job_is_running(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    """Regression test: JobManager.stop() must return promptly even with an
    in-flight job. It previously hung forever, because the worker task's
    CancelledError handler (there to record a real profile timeout) swallowed
    the shutdown cancellation instead of letting the task actually stop."""
    manager = _make_manager(tmp_path, write_fake_claude("hang"), timeout_seconds=300.0)
    await manager.start()
    job = await manager.submit(workspace_id="ws", question="q?", profile="standard")

    async def wait_running() -> None:
        while True:
            current = await manager.get_job(job.id)
            if current and current.status == JobStatus.RUNNING:
                return
            await asyncio.sleep(0.05)

    await asyncio.wait_for(wait_running(), timeout=5.0)

    await asyncio.wait_for(manager.stop(), timeout=5.0)

    final = await manager.get_job(job.id)
    assert final is not None
    assert final.status == JobStatus.FAILED
    assert final.error_code == "AGENT_TIMEOUT"
    await manager.db.close()


async def test_failed_job_records_error_code(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("exit_code_1"))
    await manager.start()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        await _wait_for_terminal(manager, job.id)
        final = await manager.get_job(job.id)
        assert final is not None
        assert final.status == JobStatus.FAILED
        assert final.error_code == "PROCESS_EXIT_NONZERO"
        assert "boom" in (final.error_detail_redacted or "")

        event_types = [e[1] for e in await manager.db.events_after(job.id, 0)]
        assert event_types.count("job.failed") == 1
    finally:
        await manager.db.close()


async def _wait_for_run_dir_removed(run_dir: Path, timeout_seconds: float = 5.0) -> None:
    # The terminal DB status is written (see _cancel_running/_store_result)
    # *before* _run_job's `finally` block removes run_dir - the two happen
    # within the same coroutine but with await-yields in between (another db
    # write, heartbeat_task teardown), so an external observer can see the
    # terminal status while the directory still briefly exists.
    async def poll() -> None:
        while True:
            if not await asyncio.to_thread(run_dir.exists):
                return
            await asyncio.sleep(0.05)

    await asyncio.wait_for(poll(), timeout=timeout_seconds)


async def test_run_directory_is_removed_after_job_completes(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    """docs/03_RUNTIME_SEQUENCE.md #2 step 12 ("민감 임시파일을 정리합니다"):
    the per-job run directory (system prompt file, CLI subprocess cwd) must not
    accumulate forever - docs/13 GOAL 10's "임시 파일 누수 없음" criterion."""
    manager = _make_manager(tmp_path, write_fake_claude("normal"))
    await manager.start()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        run_dir = tmp_path / "data" / "runs" / job.id
        await _wait_for_terminal(manager, job.id)
        await _wait_for_run_dir_removed(run_dir)
    finally:
        await manager.db.close()


async def test_run_directory_is_removed_after_job_is_cancelled(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("hang"), timeout_seconds=30.0)
    await manager.start()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        run_dir = tmp_path / "data" / "runs" / job.id

        async def wait_running() -> None:
            while True:
                current = await manager.get_job(job.id)
                if current and current.status == JobStatus.RUNNING:
                    return
                await asyncio.sleep(0.05)

        await asyncio.wait_for(wait_running(), timeout=5.0)
        assert run_dir.exists()  # confirm it exists while running, not just trivially absent
        await manager.cancel(job.id)
        await _wait_for_terminal(manager, job.id, timeout_seconds=10.0)
        await _wait_for_run_dir_removed(run_dir)
    finally:
        await manager.db.close()


async def test_cancel_running_job(tmp_path: Path, write_fake_claude: WriteFakeClaude) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("hang"), timeout_seconds=30.0)
    await manager.start()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")

        async def wait_running() -> None:
            while True:
                current = await manager.get_job(job.id)
                if current and current.status == JobStatus.RUNNING:
                    return
                await asyncio.sleep(0.05)

        await asyncio.wait_for(wait_running(), timeout=5.0)
        await manager.cancel(job.id)
        await _wait_for_terminal(manager, job.id, timeout_seconds=10.0)
        final = await manager.get_job(job.id)
        assert final is not None
        assert final.status == JobStatus.CANCELLED
    finally:
        await manager.db.close()


async def test_cancel_queued_job_without_starting_worker(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("normal"), max_queue=1)
    await manager.db.connect()  # connect only; do not start the worker
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        cancelled = await manager.cancel(job.id)
        assert cancelled.status == JobStatus.CANCELLED
        event_types = [e[1] for e in await manager.db.events_after(job.id, 0)]
        assert event_types == ["job.queued", "job.cancelled"]
    finally:
        await manager.db.close()


async def test_queue_full_raises(tmp_path: Path, write_fake_claude: WriteFakeClaude) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("normal"), max_queue=1)
    await manager.db.connect()
    try:
        await manager.submit(workspace_id="ws", question="first", profile="standard")
        with pytest.raises(RuntimeError, match="QUEUE_FULL"):
            await manager.submit(workspace_id="ws", question="second", profile="standard")
    finally:
        await manager.db.close()


async def test_queue_position_is_one_indexed(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("normal"), max_queue=5)
    await manager.db.connect()
    try:
        first = await manager.submit(workspace_id="ws", question="first", profile="standard")
        second = await manager.submit(workspace_id="ws", question="second", profile="standard")
        assert await manager.queue_position(first.id) == 1
        assert await manager.queue_position(second.id) == 2
    finally:
        await manager.db.close()


async def test_ownership_hides_job_from_other_users(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    manager = _make_manager(tmp_path, write_fake_claude("normal"), max_queue=5)
    await manager.db.connect()
    try:
        job = await manager.submit(workspace_id="ws", question="q?", profile="standard")
        assert await manager.get_job(job.id, user_id=OWNER_USER_ID) is not None
        assert await manager.get_job(job.id, user_id="someone-else") is None
        with pytest.raises(KeyError):
            await manager.cancel(job.id, user_id="someone-else")
    finally:
        await manager.db.close()


async def test_restart_recovery_marks_stale_running_job_as_failed(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    script = write_fake_claude("normal")
    db_path = tmp_path / "gateway.sqlite3"

    db = Database(db_path)
    await db.connect()
    await db.insert_job({
        "id": "stale-job-1",
        "user_id": OWNER_USER_ID,
        "workspace_id": "ws",
        "status": "running",
        "profile": "standard",
        "provider": "claude_cli",
        "model": "sonnet",
        "question_hash": "deadbeef",
        "question_text": "what happened before the crash?",
        "created_at": "2026-01-01T00:00:00+00:00",
        "started_at": "2026-01-01T00:00:01+00:00",
        "heartbeat_at": "2026-01-01T00:00:02+00:00",
        "worker_id": "old-worker",
    })
    await db.close()

    # Simulate a fresh process picking the same database back up.
    manager = _make_manager(tmp_path, script)
    await manager.start()
    try:
        recovered = await manager.get_job("stale-job-1")
        assert recovered is not None
        assert recovered.status == JobStatus.FAILED
        assert recovered.error_code == "WORKER_RESTARTED"
        event_types = [e[1] for e in await manager.db.events_after("stale-job-1", 0)]
        assert event_types == ["job.failed"]
    finally:
        await manager.db.close()
