from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.db import Database
from app.idgen import uuid7
from app.models import (
    TERMINAL_JOB_STATUSES,
    AgentEvent,
    JobRecord,
    JobStatus,
    RunProfile,
    Workspace,
)
from app.observability.metrics import metrics
from app.security.workspace_policy import WorkspacePolicyError, validate_workspace
from app.services.claude_cli import ClaudeCliError, ClaudeCliProvider
from app.services.result_contract import (
    PROMPT_VERSION,
    ResultValidationError,
    load_system_prompt,
    parse_agent_result,
    validate_evidence_paths,
)

logger = logging.getLogger(__name__)

OWNER_USER_ID = "owner"  # docs/08: "개인 모드에서는 고정 owner 한 행만 사용합니다."
HEARTBEAT_INTERVAL_SECONDS = 5.0


def _now() -> str:
    return datetime.now(UTC).isoformat()


class JobManager:
    def __init__(
        self,
        provider: ClaudeCliProvider,
        db: Database,
        *,
        max_queue: int = 20,
        data_dir: Path = Path("data"),
        worker_id: str = "worker-1",
    ) -> None:
        self.provider = provider
        self.db = db
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=max_queue)
        self.max_queue = max_queue
        self.data_dir = data_dir
        self.worker_id = worker_id
        self._waiters: dict[str, asyncio.Condition] = {}
        self.worker_task: asyncio.Task[None] | None = None
        self.workspaces: dict[str, Workspace] = {}
        self.profiles: dict[str, RunProfile] = {"standard": RunProfile()}
        self.agent_ready = False
        self.agent_ready_error: str | None = None

    def _waiter(self, job_id: str) -> asyncio.Condition:
        condition = self._waiters.get(job_id)
        if condition is None:
            condition = asyncio.Condition()
            self._waiters[job_id] = condition
        return condition

    async def start(self) -> None:
        await self.db.connect()
        await self._recover_stale_running_jobs()
        await self._requeue_pending_jobs()
        if not self.worker_task:
            self.worker_task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        """docs/06 #6 Graceful Shutdown: stop accepting the worker loop's
        next iteration and let any in-flight job record itself as failed
        before the database connection is closed. Must run before
        Database.close() - otherwise an in-flight job's own cleanup (see
        _run_job's CancelledError handler) fails trying to write to a closed
        connection, and - because that failure is swallowed by _worker()'s
        `except Exception` - the worker loops back to an empty queue forever,
        so the server never finishes shutting down."""
        if self.worker_task is None:
            return
        self.worker_task.cancel()
        try:
            await self.worker_task
        except asyncio.CancelledError:
            pass
        self.worker_task = None

    async def _recover_stale_running_jobs(self) -> None:
        """docs/06 #5: a 'running' job found at startup was orphaned by the
        previous process's death, since this reference impl runs a single
        worker with no cross-process lease handoff."""
        for row in await self.db.list_running():
            job_id = row["id"]
            await self.db.update_job(
                job_id,
                status=JobStatus.FAILED,
                error_code="WORKER_RESTARTED",
                error_detail_redacted="Server restarted while this job was running.",
                finished_at=_now(),
            )
            await self._emit(job_id, "job.failed", {
                "code": "WORKER_RESTARTED",
                "message": "Server restarted while this job was running.",
            })
            logger.warning("recovered stale running job", extra={"job_id": job_id})

    async def _requeue_pending_jobs(self) -> None:
        for row in await self.db.list_queued():
            try:
                self.queue.put_nowait(row["id"])
            except asyncio.QueueFull:
                logger.error("queue overflow while requeueing", extra={"job_id": row["id"]})

    async def submit(
        self, *, workspace_id: str, question: str, profile: str, user_id: str = OWNER_USER_ID
    ) -> JobRecord:
        if self.queue.full():
            raise RuntimeError("QUEUE_FULL")
        job_id = uuid7()
        row: dict[str, Any] = {
            "id": job_id,
            "user_id": user_id,
            "workspace_id": workspace_id,
            "status": str(JobStatus.QUEUED),
            "profile": profile,
            "provider": "claude_cli",
            "model": self.provider.config.model,
            "question_hash": hashlib.sha256(question.encode("utf-8")).hexdigest(),
            "question_text": question,
            "prompt_version": PROMPT_VERSION,
            "created_at": _now(),
        }
        await self.db.insert_job(row)
        await self._emit(job_id, "job.queued", {})
        await self.queue.put(job_id)
        metrics.jobs_created_total.inc()
        return JobRecord.from_row(row)

    async def queue_position(self, job_id: str) -> int | None:
        row = await self.db.get_job(job_id)
        if not row or row["status"] != JobStatus.QUEUED:
            return None
        return await self.db.queue_position(job_id, row["created_at"])

    async def get_job(self, job_id: str, user_id: str = OWNER_USER_ID) -> JobRecord | None:
        row = await self.db.get_job(job_id, user_id)
        return JobRecord.from_row(row) if row else None

    async def cancel(self, job_id: str, user_id: str = OWNER_USER_ID) -> JobRecord:
        row = await self.db.get_job(job_id, user_id)
        if row is None:
            raise KeyError(job_id)
        if row["status"] == JobStatus.QUEUED:
            await self.db.update_job(job_id, status=JobStatus.CANCELLED, finished_at=_now())
            await self._emit(job_id, "job.cancelled", {})
            metrics.jobs_cancelled_total.inc()
        elif row["status"] == JobStatus.RUNNING:
            await self.db.update_job(job_id, status=JobStatus.CANCELLING)
            await self.provider.cancel(job_id)
        # queued->cancelled and terminal states are idempotent no-ops otherwise.
        refreshed = await self.db.get_job(job_id, user_id)
        assert refreshed is not None
        return JobRecord.from_row(refreshed)

    async def _emit(self, job_id: str, event_type: str, payload: dict[str, Any]) -> int:
        seq = await self.db.insert_event(job_id, event_type, payload, _now())
        condition = self._waiter(job_id)
        async with condition:
            condition.notify_all()
        return seq

    async def iter_events(
        self, job_id: str, user_id: str = OWNER_USER_ID, start: int = 0
    ) -> AsyncIterator[tuple[int, str, dict[str, Any]]]:
        cursor = start
        while True:
            for seq, event_type, payload in await self.db.events_after(job_id, cursor):
                cursor = seq
                yield seq, event_type, payload
            job = await self.db.get_job(job_id, user_id)
            if job is None or job["status"] in TERMINAL_JOB_STATUSES:
                return
            condition = self._waiter(job_id)
            async with condition:
                await condition.wait()

    async def _worker(self) -> None:
        while True:
            job_id = await self.queue.get()
            try:
                await self._run_job(job_id)
            except Exception:
                logger.exception("unhandled worker error", extra={"job_id": job_id})
            finally:
                self.queue.task_done()

    async def _run_job(self, job_id: str) -> None:
        row = await self.db.get_job(job_id)
        if row is None or row["status"] == JobStatus.CANCELLED:
            return

        workspace = self.workspaces.get(row["workspace_id"])
        if workspace is None:
            await self._fail(job_id, "WORKSPACE_NOT_FOUND", "workspace no longer registered")
            return
        try:
            # docs/03 step 2: re-verify workspace roots still resolve at dispatch time,
            # not just at server startup (mounts can disappear, roots can be removed).
            validate_workspace(workspace)
        except WorkspacePolicyError as exc:
            await self._fail(job_id, "WORKSPACE_ACCESS_DENIED", str(exc))
            return

        run_start = datetime.now(UTC)
        metrics.job_wait_seconds.observe(
            max((run_start - datetime.fromisoformat(row["created_at"])).total_seconds(), 0.0)
        )

        await self.db.update_job(
            job_id, status=JobStatus.RUNNING, started_at=_now(),
            heartbeat_at=_now(), worker_id=self.worker_id,
        )
        await self._emit(job_id, "job.started", {})

        run_dir = self.data_dir / "runs" / job_id
        run_dir.mkdir(parents=True, exist_ok=True)
        prompt_file = run_dir / "system-prompt.md"
        prompt_file.write_text(load_system_prompt(), encoding="utf-8")

        async def sink(event: AgentEvent) -> None:
            if event.type == "job.warning" and event.payload.get("code") == "NON_JSON_STDOUT":
                metrics.stream_parse_errors_total.inc()
            elif event.type == "tool.started":
                metrics.tool_calls_total.inc(str(event.payload.get("tool") or "unknown"))
            await self._emit(job_id, event.type, event.payload)

        heartbeat_task = asyncio.create_task(self._heartbeat_loop(job_id))
        try:
            result_text = await self.provider.run(
                run_id=job_id,
                workspace=workspace,
                profile=self.profiles[row["profile"]],
                system_prompt_file=prompt_file,
                question=row["question_text"] or "",
                cwd=run_dir,
                sink=sink,
            )
            await self._store_result(job_id, workspace, result_text)
        except ClaudeCliError as exc:
            if await self._is_cancelling(job_id):
                await self._cancel_running(job_id)
            else:
                await self._fail(job_id, exc.code, exc.detail, emit=not exc.already_emitted)
        except TimeoutError:
            if await self._is_cancelling(job_id):
                await self._cancel_running(job_id)
            else:
                await self._fail(job_id, "AGENT_TIMEOUT", "execution exceeded the profile timeout")
        except asyncio.CancelledError:
            # A profile timeout surfaces as TimeoutError (handled above), never
            # as CancelledError - the only source of a bare CancelledError here
            # is this worker task itself being cancelled (server shutdown via
            # JobManager.stop()). Record the in-flight job, then propagate so
            # the task actually stops instead of looping back to the queue.
            if await self._is_cancelling(job_id):
                await self._cancel_running(job_id)
            else:
                await self._fail(job_id, "AGENT_TIMEOUT", "server shutdown while this job was running")
            raise
        finally:
            metrics.job_run_seconds.observe((datetime.now(UTC) - run_start).total_seconds())
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
            # docs/03_RUNTIME_SEQUENCE.md #2 step 12 "민감 임시파일을 정리합니다":
            # the run directory (system prompt file, and the CLI subprocess's own
            # cwd - anything it might have written there despite the tool
            # deny-list) must not accumulate forever across every job ever run.
            await asyncio.to_thread(shutil.rmtree, run_dir, ignore_errors=True)

    async def _store_result(self, job_id: str, workspace: Workspace, result_text: str) -> None:
        try:
            parsed = parse_agent_result(result_text)
        except ResultValidationError as exc:
            # docs/03 #4: a model that answered but skipped the JSON envelope
            # still keeps its answer - it's just flagged as unstructured.
            await self.db.update_job(
                job_id, status=JobStatus.COMPLETED_WITH_UNSTRUCTURED_RESULT,
                finished_at=_now(), exit_code=0, raw_result_text=result_text,
            )
            metrics.jobs_completed_total.inc()
            logger.warning(
                "result failed schema validation", extra={"job_id": job_id, "reason": str(exc)}
            )
            return

        for warning in validate_evidence_paths(parsed, workspace):
            await self._emit(job_id, "job.warning", {
                "code": "EVIDENCE_PATH_INVALID", "message": warning,
            })

        await self.db.update_job(
            job_id, status=JobStatus.COMPLETED, finished_at=_now(), exit_code=0,
            raw_result_text=result_text, result_json=json.dumps(parsed, ensure_ascii=False),
        )
        metrics.jobs_completed_total.inc()

    async def _is_cancelling(self, job_id: str) -> bool:
        row = await self.db.get_job(job_id)
        return bool(row and row["status"] == JobStatus.CANCELLING)

    async def _cancel_running(self, job_id: str) -> None:
        await self.db.update_job(job_id, status=JobStatus.CANCELLED, finished_at=_now())
        await self._emit(job_id, "job.cancelled", {})
        metrics.jobs_cancelled_total.inc()

    async def _fail(self, job_id: str, code: str, detail: str, *, emit: bool = True) -> None:
        metrics.jobs_failed_total.inc(code)
        await self.db.update_job(
            job_id, status=JobStatus.FAILED, error_code=code,
            error_detail_redacted=detail[:4000], finished_at=_now(),
        )
        if emit:
            await self._emit(job_id, "job.failed", {"code": code, "message": detail[:1000]})

    async def _heartbeat_loop(self, job_id: str) -> None:
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
                await self.db.update_job(job_id, heartbeat_at=_now())
        except asyncio.CancelledError:
            pass
