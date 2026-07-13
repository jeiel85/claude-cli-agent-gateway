from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import load_settings
from app.db import Database
from app.logging_config import configure_logging
from app.models import RunProfile
from app.security.workspace_policy import load_workspaces
from app.services.claude_cli import ClaudeCliConfig, ClaudeCliProvider
from app.services.job_manager import OWNER_USER_ID, JobManager

logger = logging.getLogger(__name__)

settings = load_settings()
configure_logging(settings.app.log_level)

data_dir = Path(settings.app.data_dir)
database = Database(data_dir / "gateway.sqlite3")

provider = ClaudeCliProvider(ClaudeCliConfig(
    executable=settings.agent.claude.executable,
    minimum_version=settings.agent.claude.minimum_version,
    model=settings.agent.claude.model,
    safe_mode=settings.agent.claude.safe_mode,
    tools=settings.agent.claude.tools,
    denied_tools=settings.agent.claude.disallowed_tools,
))
manager = JobManager(provider, database, max_queue=settings.queue.max_queued, data_dir=data_dir)
manager.workspaces.update(load_workspaces(settings.workspaces))
manager.profiles.update({
    name: RunProfile(
        max_turns=profile.max_turns,
        timeout_seconds=profile.timeout_seconds,
        max_output_bytes=profile.max_output_bytes,
    )
    for name, profile in settings.profiles.items()
})


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await manager.start()
    try:
        version = await provider.probe_version()
        provider.check_version(version)
        manager.agent_ready = True
        logger.info("agent ready", extra={"claude_version": ".".join(map(str, version))})
    except Exception as exc:  # keep serving health/UI even if the CLI is absent
        manager.agent_ready = False
        manager.agent_ready_error = str(exc)
        logger.error("agent not ready", extra={"error": str(exc)})
    yield
    await manager.stop()
    await database.close()


app = FastAPI(title="Claude CLI Agent Gateway", lifespan=lifespan)


class CreateJobRequest(BaseModel):
    workspace_id: str
    question: str = Field(min_length=1, max_length=20_000)
    profile: str = "standard"


@app.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/workspaces")
async def workspaces() -> dict[str, list[dict[str, str]]]:
    return {"items": [
        {"id": item.id, "name": item.name}
        for item in manager.workspaces.values()
    ]}


@app.post("/api/v1/jobs", status_code=202)
async def create_job(body: CreateJobRequest) -> dict[str, Any]:
    if not manager.agent_ready:
        raise HTTPException(503, "AGENT_NOT_READY")
    if body.workspace_id not in manager.workspaces:
        raise HTTPException(404, "WORKSPACE_NOT_FOUND")
    if body.profile not in manager.profiles:
        raise HTTPException(400, "PROFILE_NOT_FOUND")
    try:
        job = await manager.submit(
            workspace_id=body.workspace_id, question=body.question, profile=body.profile,
        )
    except RuntimeError as exc:
        if str(exc) == "QUEUE_FULL":
            raise HTTPException(429, "QUEUE_FULL") from exc
        raise
    return {
        "job_id": job.id,
        "status": job.status,
        "queue_position": await manager.queue_position(job.id),
        "events_url": f"/api/v1/jobs/{job.id}/events",
        "result_url": f"/api/v1/jobs/{job.id}",
    }


def _serialize_job(job: Any) -> dict[str, Any]:
    result: dict[str, Any] | None = None
    if job.result_json:
        result = json.loads(job.result_json)
    elif job.raw_result_text:
        result = {"answer_markdown": job.raw_result_text}
    error = None
    if job.error_code:
        error = {"code": job.error_code, "detail": job.error_detail_redacted}
    return {
        "id": job.id,
        "status": job.status,
        "workspace_id": job.workspace_id,
        "profile": job.profile,
        "provider": job.provider,
        "model": job.model,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "result": result,
        "error": error,
    }


@app.get("/api/v1/jobs/{job_id}")
async def get_job(job_id: UUID) -> dict[str, Any]:
    job = await manager.get_job(str(job_id), user_id=OWNER_USER_ID)
    if not job:
        raise HTTPException(404, "JOB_NOT_FOUND")
    return _serialize_job(job)


@app.post("/api/v1/jobs/{job_id}/cancel")
async def cancel_job(job_id: UUID) -> dict[str, str]:
    try:
        job = await manager.cancel(str(job_id), user_id=OWNER_USER_ID)
    except KeyError as exc:
        raise HTTPException(404, "JOB_NOT_FOUND") from exc
    return {"status": job.status}


@app.get("/api/v1/jobs/{job_id}/events")
async def job_events(job_id: UUID, request: Request) -> StreamingResponse:
    job = await manager.get_job(str(job_id), user_id=OWNER_USER_ID)
    if not job:
        raise HTTPException(404, "JOB_NOT_FOUND")
    last = request.headers.get("last-event-id")
    start = int(last) if last and last.isdigit() else 0

    async def stream() -> AsyncIterator[str]:
        events = manager.iter_events(str(job_id), user_id=OWNER_USER_ID, start=start)
        while True:
            try:
                seq, event_type, payload = await asyncio.wait_for(events.__anext__(), timeout=15.0)
            except StopAsyncIteration:
                return
            except TimeoutError:
                yield ": heartbeat\n\n"
                continue
            data = json.dumps(payload, ensure_ascii=False)
            yield f"id: {seq}\nevent: {event_type}\ndata: {data}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


# Mounted last so it only catches paths not matched by an API route above.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
