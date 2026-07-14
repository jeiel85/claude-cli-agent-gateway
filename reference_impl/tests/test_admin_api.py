from __future__ import annotations

import importlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.config as config_module
from app.config import (
    AgentSettings,
    AppMeta,
    AuthSettings,
    ClaudeSettings,
    ObservabilitySettings,
    Settings,
    WorkspaceSettings,
)
from app.security.auth import hash_password
from tests.conftest import WriteFakeClaude

TEST_PASSWORD = "correct-horse-battery-staple"


def _build_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    script: Path,
    workspace_root: Path,
    *,
    metrics_token: str | None = None,
) -> TestClient:
    def _test_settings() -> Settings:
        return Settings(
            app=AppMeta(data_dir=str(tmp_path / "data")),
            agent=AgentSettings(claude=ClaudeSettings(executable=str(script), minimum_version="0.0.0")),
            workspaces=(WorkspaceSettings(id="ws", name="Test WS", roots=(str(workspace_root),)),),
            auth=AuthSettings(
                owner_password_hash=hash_password(TEST_PASSWORD), cookie_secure=False
            ),
            observability=ObservabilitySettings(metrics_token=metrics_token),
        )

    monkeypatch.setattr(config_module, "load_settings", _test_settings)
    import app.main as main_module
    importlib.reload(main_module)
    return TestClient(main_module.app)


@pytest.fixture
def admin_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> Iterator[TestClient]:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("normal")
    with _build_client(tmp_path, monkeypatch, script, workspace_root) as client:
        login = client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
        assert login.status_code == 200
        client.headers.update({"X-CSRF-Token": client.cookies.get("csrf_token")})
        yield client


def test_health_ready_reports_ok_when_agent_is_ready(admin_client: TestClient) -> None:
    resp = admin_client.get("/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["checks"] == {
        "database": True, "worker": True, "claude_executable": True,
        "claude_version": True, "workspaces": True,
    }


def test_health_ready_does_not_require_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("normal")
    with _build_client(tmp_path, monkeypatch, script, workspace_root) as client:
        resp = client.get("/health/ready")  # no login performed on this client
        assert resp.status_code == 200


def test_admin_status_requires_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("normal")
    with _build_client(tmp_path, monkeypatch, script, workspace_root) as client:
        resp = client.get("/api/v1/admin/status")
        assert resp.status_code == 401


def test_admin_status_shape(admin_client: TestClient) -> None:
    resp = admin_client.get("/api/v1/admin/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["queue_depth"] == 0
    assert body["processes_running"] == 0
    assert body["running_jobs"] == []
    assert body["recent_errors"] == []
    assert body["agent_ready"] is True
    assert body["workspaces"] == [{"id": "ws", "valid": True, "error": None}]
    assert body["stale_processes"] == []
    assert isinstance(body["data_dir_usage_bytes"], int)


def test_admin_backup_requires_csrf(admin_client: TestClient) -> None:
    resp = admin_client.post("/api/v1/admin/backup", headers={"X-CSRF-Token": "wrong"})
    assert resp.status_code == 403


def test_admin_backup_creates_a_restorable_sqlite_file(
    admin_client: TestClient, tmp_path: Path
) -> None:
    resp = admin_client.post("/api/v1/admin/backup")
    assert resp.status_code == 200
    body = resp.json()
    backup_path = tmp_path / "data" / "backups" / body["filename"]
    assert backup_path.exists()
    assert backup_path.stat().st_size == body["size_bytes"]
    assert body["size_bytes"] > 0


def test_admin_backup_prunes_beyond_keep_count(admin_client: TestClient, tmp_path: Path) -> None:
    filenames = set()
    for _ in range(9):  # default backup_keep_count is 7
        resp = admin_client.post("/api/v1/admin/backup")
        assert resp.status_code == 200
        filenames.add(resp.json()["filename"])

    backups_dir = tmp_path / "data" / "backups"
    remaining = sorted(p.name for p in backups_dir.glob("gateway-*.sqlite3"))
    assert len(remaining) == 7


def test_metrics_endpoint_is_open_when_no_token_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("normal")
    with _build_client(tmp_path, monkeypatch, script, workspace_root) as client:
        resp = client.get("/metrics")
        assert resp.status_code == 200
        assert "jobs_created_total" in resp.text
        assert resp.headers["content-type"].startswith("text/plain")


def test_metrics_endpoint_requires_bearer_token_when_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("normal")
    with _build_client(
        tmp_path, monkeypatch, script, workspace_root, metrics_token="scrape-secret"
    ) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get(
            "/metrics", headers={"Authorization": "Bearer wrong-token"}
        ).status_code == 401
        ok = client.get("/metrics", headers={"Authorization": "Bearer scrape-secret"})
        assert ok.status_code == 200
