from __future__ import annotations

import importlib
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.config as config_module
from app.config import (
    AgentSettings,
    AppMeta,
    AuthSettings,
    ClaudeSettings,
    QueueSettings,
    Settings,
    WorkspaceSettings,
)
from app.security.auth import hash_password
from tests.conftest import WriteFakeClaude

TEST_PASSWORD = "correct-horse-battery-staple"


def _login(client: TestClient) -> None:
    """Every route these tests exercise now sits behind GOAL 9 auth (see
    app.main.require_auth/require_csrf) - log in once and keep the session +
    CSRF cookies for the rest of the client's requests, mirroring what the
    real Web UI does in app/static/app.js."""
    resp = client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    assert resp.status_code == 200
    csrf_token = client.cookies.get("csrf_token")
    assert csrf_token
    client.headers.update({"X-CSRF-Token": csrf_token})


@pytest.fixture
def api_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> Iterator[TestClient]:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    (workspace_root / "README.md").write_text("hello world")
    script = write_fake_claude("normal")

    def _test_settings() -> Settings:
        return Settings(
            app=AppMeta(data_dir=str(tmp_path / "data")),
            agent=AgentSettings(claude=ClaudeSettings(executable=str(script), minimum_version="0.0.0")),
            workspaces=(WorkspaceSettings(id="ws", name="Test WS", roots=(str(workspace_root),)),),
            # cookie_secure=False: TestClient talks plain http://testserver, and a
            # Secure-flagged cookie would never be resent over that by design.
            auth=AuthSettings(
                owner_password_hash=hash_password(TEST_PASSWORD), cookie_secure=False
            ),
        )

    monkeypatch.setattr(config_module, "load_settings", _test_settings)

    import app.main as main_module
    importlib.reload(main_module)

    with TestClient(main_module.app) as client:
        _login(client)
        yield client


@pytest.fixture
def api_client_hang_queue1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> Iterator[TestClient]:
    """A single-slot queue backed by a CLI that never returns, so the queue
    fills deterministically instead of racing the worker to drain it."""
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("hang")

    def _test_settings() -> Settings:
        return Settings(
            app=AppMeta(data_dir=str(tmp_path / "data")),
            agent=AgentSettings(claude=ClaudeSettings(executable=str(script), minimum_version="0.0.0")),
            queue=QueueSettings(max_queued=1, max_concurrency=1),
            workspaces=(WorkspaceSettings(id="ws", name="Test WS", roots=(str(workspace_root),)),),
            # cookie_secure=False: TestClient talks plain http://testserver, and a
            # Secure-flagged cookie would never be resent over that by design.
            auth=AuthSettings(
                owner_password_hash=hash_password(TEST_PASSWORD), cookie_secure=False
            ),
        )

    monkeypatch.setattr(config_module, "load_settings", _test_settings)

    import app.main as main_module
    importlib.reload(main_module)

    with TestClient(main_module.app) as client:
        _login(client)
        yield client


def test_queue_full_returns_429(api_client_hang_queue1: TestClient) -> None:
    first = api_client_hang_queue1.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "q1"}
    )
    assert first.status_code == 202
    job1_id = first.json()["job_id"]

    deadline = time.time() + 5
    while time.time() < deadline:
        status = api_client_hang_queue1.get(f"/api/v1/jobs/{job1_id}").json()["status"]
        if status == "running":
            break
        time.sleep(0.05)
    else:
        pytest.fail("job1 never reached running - the single worker never picked it up")

    # The single worker is now stuck processing job1 (hang scenario), so job2
    # is guaranteed to sit in the maxsize=1 queue rather than being drained.
    second = api_client_hang_queue1.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "q2"}
    )
    assert second.status_code == 202

    third = api_client_hang_queue1.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "q3"}
    )
    assert third.status_code == 429
    assert third.json()["detail"] == "QUEUE_FULL"


def test_health_live(api_client: TestClient) -> None:
    resp = api_client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_list_workspaces(api_client: TestClient) -> None:
    resp = api_client.get("/api/v1/workspaces")
    assert resp.status_code == 200
    assert resp.json() == {"items": [{"id": "ws", "name": "Test WS"}]}


def test_web_ui_is_served_at_root(api_client: TestClient) -> None:
    resp = api_client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "Claude CLI Agent Gateway" in resp.text


def test_web_ui_static_assets_are_served(api_client: TestClient) -> None:
    js = api_client.get("/app.js")
    assert js.status_code == 200
    css = api_client.get("/style.css")
    assert css.status_code == 200


def test_admin_ui_static_assets_are_served(api_client: TestClient) -> None:
    html = api_client.get("/admin.html")
    assert html.status_code == 200
    js = api_client.get("/admin.js")
    assert js.status_code == 200


def test_api_routes_are_not_shadowed_by_the_static_mount(api_client: TestClient) -> None:
    resp = api_client.get("/api/v1/workspaces")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")


def test_create_job_unknown_workspace_is_404(api_client: TestClient) -> None:
    resp = api_client.post(
        "/api/v1/jobs", json={"workspace_id": "does-not-exist", "question": "hi?"}
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "WORKSPACE_NOT_FOUND"


def test_create_job_unknown_profile_is_400(api_client: TestClient) -> None:
    resp = api_client.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "hi?", "profile": "nope"}
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "PROFILE_NOT_FOUND"


def test_get_unknown_job_is_404(api_client: TestClient) -> None:
    resp = api_client.get("/api/v1/jobs/00000000-0000-7000-8000-000000000000")
    assert resp.status_code == 404


def test_cancel_unknown_job_is_404(api_client: TestClient) -> None:
    resp = api_client.post("/api/v1/jobs/00000000-0000-7000-8000-000000000000/cancel")
    assert resp.status_code == 404


def test_full_job_lifecycle_via_http(api_client: TestClient) -> None:
    create = api_client.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "what is here?"}
    )
    assert create.status_code == 202
    body = create.json()
    assert body["status"] == "queued"
    assert body["queue_position"] == 1
    job_id = body["job_id"]

    deadline = time.time() + 10
    final: dict[str, Any] = {}
    terminal_statuses = {"completed", "completed_with_unstructured_result", "failed", "cancelled"}
    while time.time() < deadline:
        got = api_client.get(f"/api/v1/jobs/{job_id}")
        assert got.status_code == 200
        final = got.json()
        if final["status"] in terminal_statuses:
            break
        time.sleep(0.1)

    # The fake CLI answers in plain text, not the JSON envelope the system
    # prompt asks for - GOAL 7's fallback path keeps the answer instead of
    # failing the job outright.
    assert final["status"] == "completed_with_unstructured_result"
    assert final["result"] == {"answer_markdown": "the answer is 42"}
    assert final["error"] is None

    # terminal-state cancel is idempotent, not an error
    cancel = api_client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "completed_with_unstructured_result"


def test_sse_stream_replays_events_with_ids(api_client: TestClient) -> None:
    create = api_client.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "what is here?"}
    )
    job_id = create.json()["job_id"]

    deadline = time.time() + 10
    while time.time() < deadline:
        got = api_client.get(f"/api/v1/jobs/{job_id}").json()
        if got["status"] == "completed_with_unstructured_result":
            break
        time.sleep(0.1)

    with api_client.stream("GET", f"/api/v1/jobs/{job_id}/events") as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = "".join(resp.iter_text())

    assert "event: job.queued" in body
    assert "event: job.completed" in body
    assert "id: 1" in body


def _extract_seq_ids(sse_body: str) -> list[int]:
    return [
        int(line.split(":", 1)[1].strip())
        for line in sse_body.splitlines()
        if line.startswith("id:")
    ]


def test_sse_reconnect_with_last_event_id_only_replays_newer_events(
    api_client: TestClient,
) -> None:
    create = api_client.post(
        "/api/v1/jobs", json={"workspace_id": "ws", "question": "what is here?"}
    )
    job_id = create.json()["job_id"]

    deadline = time.time() + 10
    while time.time() < deadline:
        got = api_client.get(f"/api/v1/jobs/{job_id}").json()
        if got["status"] == "completed_with_unstructured_result":
            break
        time.sleep(0.1)

    with api_client.stream("GET", f"/api/v1/jobs/{job_id}/events") as resp:
        full_ids = _extract_seq_ids("".join(resp.iter_text()))
    assert len(full_ids) >= 2

    midpoint = full_ids[len(full_ids) // 2]
    with api_client.stream(
        "GET", f"/api/v1/jobs/{job_id}/events", headers={"Last-Event-ID": str(midpoint)}
    ) as resp:
        replay_ids = _extract_seq_ids("".join(resp.iter_text()))

    assert replay_ids == [seq for seq in full_ids if seq > midpoint]
    assert len(replay_ids) < len(full_ids)
