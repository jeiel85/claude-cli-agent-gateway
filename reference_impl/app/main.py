from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import load_settings
from app.db import Database
from app.logging_config import configure_logging
from app.models import RunProfile
from app.observability.health import check_readiness
from app.observability.metrics import metrics
from app.security.auth import generate_token, verify_password
from app.security.session_store import SessionStore
from app.security.workspace_policy import WorkspacePolicyError, load_workspaces, validate_workspace
from app.services.claude_cli import ClaudeCliConfig, ClaudeCliProvider
from app.services.job_manager import OWNER_USER_ID, JobManager
from app.services.retention import run_retention_cleanup

logger = logging.getLogger(__name__)

settings = load_settings()
configure_logging(
    settings.app.log_level,
    log_dir=settings.app.log_dir,
    backup_days=settings.retention.diagnostics_days,
)

# docs/13 GOAL 9 completion criterion: "무인증 API 접근 거부" (deny unauthenticated
# API access). This validates the *configured* bind_host, not the process's actual
# listen address - those only coincide when the server is started via
# `python -m app.main` (see the __main__ block at the bottom of this file), which
# is why README.md recommends that entrypoint. A manually invoked
# `uvicorn app.main:app --host <other>` bypasses this guarantee; the app has no
# way to observe or veto uvicorn's own --host flag from inside the ASGI app.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
if settings.auth.enabled:
    if not settings.auth.owner_password_hash:
        raise RuntimeError(
            "CONFIG_ERROR: auth.enabled=true requires "
            "AGENT_GATEWAY_AUTH__OWNER_PASSWORD_HASH to be set "
            "(generate one with `python -m app.security.hash_password`)"
        )
elif settings.app.bind_host not in _LOOPBACK_HOSTS:
    raise RuntimeError(
        "CONFIG_ERROR: auth.enabled=false is only allowed when app.bind_host is "
        f"loopback, got {settings.app.bind_host!r}. Enable auth for LAN deployment."
    )

data_dir = Path(settings.app.data_dir)
database = Database(data_dir / "gateway.sqlite3")
session_store = SessionStore(database, ttl_hours=settings.auth.session_ttl_hours)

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


async def _retention_loop() -> None:
    """docs/13 GOAL 10 retention cleanup, run on a timer like JobManager's own
    _heartbeat_loop. Runs once immediately so a long interval doesn't leave
    stale data sitting untouched right after a restart."""
    interval_seconds = settings.retention.cleanup_interval_hours * 3600
    while True:
        try:
            await run_retention_cleanup(
                database,
                diagnostics_days=settings.retention.diagnostics_days,
                content_days=settings.retention.content_days,
                metadata_days=settings.retention.metadata_days,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("retention cleanup failed")
        await asyncio.sleep(interval_seconds)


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
    retention_task = asyncio.create_task(_retention_loop())
    yield
    retention_task.cancel()
    try:
        await retention_task
    except asyncio.CancelledError:
        pass
    await manager.stop()
    await database.close()


app = FastAPI(title="Claude CLI Agent Gateway", lifespan=lifespan)


CSRF_COOKIE_NAME = "csrf_token"


def _set_auth_cookies(response: Response, session_token: str, csrf_token: str) -> None:
    max_age = int(settings.auth.session_ttl_hours * 3600)
    response.set_cookie(
        settings.auth.cookie_name, session_token, max_age=max_age,
        httponly=True, secure=settings.auth.cookie_secure, samesite="strict", path="/",
    )
    # Not HttpOnly: the double-submit CSRF pattern requires JS to read this cookie
    # and echo it back as a header (see require_csrf below).
    response.set_cookie(
        CSRF_COOKIE_NAME, csrf_token, max_age=max_age,
        httponly=False, secure=settings.auth.cookie_secure, samesite="strict", path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(settings.auth.cookie_name, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


async def require_auth(request: Request) -> str:
    """docs/03_RUNTIME_SEQUENCE.md #1: 'API: auth + workspace policy 검증' - every
    /api/v1 route below that touches workspaces or jobs depends on this."""
    if not settings.auth.enabled:
        return OWNER_USER_ID
    token = request.cookies.get(settings.auth.cookie_name)
    if not token:
        raise HTTPException(401, "UNAUTHENTICATED")
    session = await session_store.resolve(token)
    if session is None:
        raise HTTPException(401, "UNAUTHENTICATED")
    return session.user_id


async def require_csrf(request: Request) -> None:
    """Double-submit cookie check for state-changing requests (docs/07 #5)."""
    if not settings.auth.enabled:
        return
    header = request.headers.get("x-csrf-token")
    cookie = request.cookies.get(CSRF_COOKIE_NAME)
    if not header or not cookie or not hmac.compare_digest(header, cookie):
        raise HTTPException(403, "CSRF_INVALID")


class CreateJobRequest(BaseModel):
    workspace_id: str
    question: str = Field(min_length=1, max_length=20_000)
    profile: str = "standard"


class LoginRequest(BaseModel):
    password: str


@app.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
async def ready() -> Response:
    result = await check_readiness(database, manager, provider)
    status_code = 200 if result["status"] == "ok" else 503
    return Response(
        content=json.dumps(result, ensure_ascii=False),
        status_code=status_code,
        media_type="application/json",
    )


@app.post("/api/v1/auth/login")
async def login(body: LoginRequest, response: Response) -> dict[str, Any]:
    if not settings.auth.enabled:
        raise HTTPException(404, "AUTH_DISABLED")
    # verify_password does ~600k PBKDF2 iterations (~100-200ms of pure CPU). Run it
    # off the event loop so a burst of unauthenticated login attempts can't stall
    # every other request (SSE polling, job submission) on this single worker.
    password_ok = await asyncio.to_thread(
        verify_password, body.password, settings.auth.owner_password_hash or ""
    )
    if not password_ok:
        raise HTTPException(401, "INVALID_CREDENTIALS")
    session_token = await session_store.create(OWNER_USER_ID)
    _set_auth_cookies(response, session_token, generate_token())
    return {"status": "ok"}


@app.post("/api/v1/auth/logout")
async def logout(
    request: Request, response: Response, _: None = Depends(require_csrf)
) -> dict[str, str]:
    token = request.cookies.get(settings.auth.cookie_name)
    if token:
        await session_store.revoke(token)
    _clear_auth_cookies(response)
    return {"status": "ok"}


@app.get("/api/v1/auth/session")
async def session_info(request: Request) -> dict[str, Any]:
    if not settings.auth.enabled:
        return {"authenticated": True, "auth_enabled": False}
    token = request.cookies.get(settings.auth.cookie_name)
    session = await session_store.resolve(token) if token else None
    return {"authenticated": session is not None, "auth_enabled": True}


@app.get("/api/v1/workspaces")
async def workspaces(user_id: str = Depends(require_auth)) -> dict[str, list[dict[str, str]]]:
    return {"items": [
        {"id": item.id, "name": item.name}
        for item in manager.workspaces.values()
    ]}


@app.post("/api/v1/jobs", status_code=202)
async def create_job(
    body: CreateJobRequest,
    user_id: str = Depends(require_auth),
    _: None = Depends(require_csrf),
) -> dict[str, Any]:
    if not manager.agent_ready:
        raise HTTPException(503, "AGENT_NOT_READY")
    if body.workspace_id not in manager.workspaces:
        raise HTTPException(404, "WORKSPACE_NOT_FOUND")
    if body.profile not in manager.profiles:
        raise HTTPException(400, "PROFILE_NOT_FOUND")
    try:
        job = await manager.submit(
            workspace_id=body.workspace_id, question=body.question, profile=body.profile,
            user_id=user_id,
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
async def get_job(job_id: UUID, user_id: str = Depends(require_auth)) -> dict[str, Any]:
    job = await manager.get_job(str(job_id), user_id=user_id)
    if not job:
        raise HTTPException(404, "JOB_NOT_FOUND")
    return _serialize_job(job)


@app.post("/api/v1/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: UUID, user_id: str = Depends(require_auth), _: None = Depends(require_csrf)
) -> dict[str, str]:
    try:
        job = await manager.cancel(str(job_id), user_id=user_id)
    except KeyError as exc:
        raise HTTPException(404, "JOB_NOT_FOUND") from exc
    return {"status": job.status}


@app.get("/api/v1/jobs/{job_id}/events")
async def job_events(
    job_id: UUID, request: Request, user_id: str = Depends(require_auth)
) -> StreamingResponse:
    # EventSource cannot set custom headers/CSRF tokens, so this GET route relies on
    # the (HttpOnly, SameSite=Strict) session cookie alone - consistent with it being
    # a read-only subscription, not a state-changing request.
    job = await manager.get_job(str(job_id), user_id=user_id)
    if not job:
        raise HTTPException(404, "JOB_NOT_FOUND")
    last = request.headers.get("last-event-id")
    start = int(last) if last and last.isdigit() else 0

    async def stream() -> AsyncIterator[str]:
        events = manager.iter_events(str(job_id), user_id=user_id, start=start)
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


async def require_metrics_auth(request: Request) -> None:
    """Prometheus scrapers can't do the cookie-based owner login, so /metrics
    uses an optional bearer token instead of a session (docs/11 #2). If no
    token is configured, /metrics is left open - restrict network access to it
    at the reverse proxy instead (see config/Caddyfile.example)."""
    token = settings.observability.metrics_token
    if not token:
        return
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(value, token):
        raise HTTPException(401, "UNAUTHENTICATED")


@app.get("/metrics")
async def metrics_endpoint(_: None = Depends(require_metrics_auth)) -> PlainTextResponse:
    text = metrics.render_prometheus_text(
        queue_depth=manager.queue.qsize(), processes_running=provider.processes_running,
    )
    return PlainTextResponse(text, media_type="text/plain; version=0.0.4")


@app.get("/api/v1/admin/status")
async def admin_status(user_id: str = Depends(require_auth)) -> dict[str, Any]:
    """docs/11_OBSERVABILITY_AND_OPERATIONS.md #5 admin screen data."""
    now = datetime.now(UTC)
    running_rows = await database.list_running()
    running_jobs = [
        {
            "id": row["id"],
            "workspace_id": row["workspace_id"],
            "started_at": row["started_at"],
            "elapsed_seconds": (
                (now - datetime.fromisoformat(row["started_at"])).total_seconds()
                if row["started_at"] else None
            ),
        }
        for row in running_rows
    ]
    recent_errors = [
        {"id": row["id"], "error_code": row["error_code"], "finished_at": row["finished_at"]}
        for row in await database.list_recent_failed(10)
    ]
    workspace_status = []
    for workspace_id, workspace in manager.workspaces.items():
        try:
            validate_workspace(workspace)
            workspace_status.append({"id": workspace_id, "valid": True, "error": None})
        except WorkspacePolicyError as exc:
            workspace_status.append({"id": workspace_id, "valid": False, "error": str(exc)})

    # A process this worker still tracks whose job the DB no longer considers
    # 'running' has outlived its job record - orphaned by a crash/race rather
    # than a clean finish (which always clears it from provider._processes).
    stale_processes = sorted(set(provider.running_job_ids()) - {row["id"] for row in running_rows})

    runs_dir = data_dir / "runs"
    data_dir_usage_bytes = (
        sum(f.stat().st_size for f in runs_dir.rglob("*") if f.is_file())
        if runs_dir.exists() else 0
    )

    return {
        "queue_depth": manager.queue.qsize(),
        "processes_running": provider.processes_running,
        "running_jobs": running_jobs,
        "recent_errors": recent_errors,
        "agent_ready": manager.agent_ready,
        "agent_ready_error": manager.agent_ready_error,
        "workspaces": workspace_status,
        "stale_processes": stale_processes,
        "data_dir_usage_bytes": data_dir_usage_bytes,
    }


@app.post("/api/v1/admin/backup")
async def admin_backup(
    user_id: str = Depends(require_auth), _: None = Depends(require_csrf)
) -> dict[str, Any]:
    """Creates a point-in-time SQLite backup via VACUUM INTO and prunes older
    ones beyond retention.backup_keep_count. Restoring is a manual, documented
    procedure (README.md) rather than an HTTP endpoint - swapping the live DB
    file out from under an open aiosqlite connection is not something this
    reference impl automates."""
    backups_dir = data_dir / "backups"
    # Microsecond precision alone isn't collision-proof under concurrent
    # requests; a short random suffix guarantees VACUUM INTO never hits an
    # "output file already exists" error from two backups issued back to back.
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    filename = f"gateway-{timestamp}-{secrets.token_hex(4)}.sqlite3"
    backup_path = backups_dir / filename
    await database.backup_to(backup_path)

    keep = settings.retention.backup_keep_count
    existing = sorted(backups_dir.glob("gateway-*.sqlite3"))
    for stale in (existing[:-keep] if keep > 0 else existing):
        stale.unlink(missing_ok=True)

    return {"filename": filename, "size_bytes": backup_path.stat().st_size}


# Mounted last so it only catches paths not matched by an API route above.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")


if __name__ == "__main__":
    # `python -m app.main` is the recommended way to start this server (see
    # reference_impl/README.md): it binds to app.bind_host/bind_port from
    # config.yaml, so the fail-closed check above (auth disabled => must be
    # loopback) actually constrains the real listen address. Starting uvicorn
    # directly with a mismatched --host bypasses that guarantee - the check can
    # only validate the config value, not how an operator chooses to invoke
    # uvicorn out-of-band.
    import uvicorn

    uvicorn.run(app, host=settings.app.bind_host, port=settings.app.bind_port)
