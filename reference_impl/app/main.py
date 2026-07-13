from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.models import Job, Workspace
from app.services.claude_cli import ClaudeCliConfig, ClaudeCliProvider
from app.services.job_manager import JobManager

provider = ClaudeCliProvider(ClaudeCliConfig())
manager = JobManager(provider)
manager.workspaces["example-project"] = Workspace(
    id="example-project",
    name="Example Project",
    roots=(Path("D:/Projects/ExampleProject"),),
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await manager.start()
    yield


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
async def create_job(body: CreateJobRequest) -> dict[str, str]:
    if body.workspace_id not in manager.workspaces:
        raise HTTPException(404, "WORKSPACE_NOT_FOUND")
    if body.profile not in manager.profiles:
        raise HTTPException(400, "PROFILE_NOT_FOUND")
    try:
        job = await manager.submit(Job(
            workspace_id=body.workspace_id,
            question=body.question,
            profile=body.profile,
        ))
    except RuntimeError as exc:
        if str(exc) == "QUEUE_FULL":
            raise HTTPException(429, "QUEUE_FULL") from exc
        raise
    return {
        "job_id": str(job.id),
        "status": job.status,
        "events_url": f"/api/v1/jobs/{job.id}/events",
    }


@app.get("/api/v1/jobs/{job_id}")
async def get_job(job_id: UUID) -> dict:
    job = manager.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "JOB_NOT_FOUND")
    return {
        "id": str(job.id),
        "status": job.status,
        "workspace_id": job.workspace_id,
        "result": job.result,
        "error": job.error,
    }


@app.post("/api/v1/jobs/{job_id}/cancel")
async def cancel_job(job_id: UUID) -> dict[str, str]:
    if job_id not in manager.jobs:
        raise HTTPException(404, "JOB_NOT_FOUND")
    await manager.cancel(job_id)
    return {"status": manager.jobs[job_id].status}


@app.get("/api/v1/jobs/{job_id}/events")
async def job_events(job_id: UUID, request: Request) -> StreamingResponse:
    if job_id not in manager.jobs:
        raise HTTPException(404, "JOB_NOT_FOUND")
    last = request.headers.get("last-event-id")
    start = int(last) if last and last.isdigit() else 0

    async def stream():
        async for seq, event in manager.iter_events(job_id, start=start):
            payload = json.dumps(event.payload, ensure_ascii=False)
            yield f"id: {seq}\nevent: {event.type}\ndata: {payload}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
