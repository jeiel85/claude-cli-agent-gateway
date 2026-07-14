from __future__ import annotations

import importlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.config as config_module
from app.config import (
    AgentSettings,
    AppMeta,
    AuthSettings,
    ClaudeSettings,
    Settings,
    WorkspaceSettings,
)
from app.db import Database
from app.security.auth import generate_token, hash_password, hash_token, verify_password
from app.security.session_store import SessionStore
from tests.conftest import WriteFakeClaude

TEST_PASSWORD = "correct-horse-battery-staple"


# --- app.security.auth: password hashing and token primitives -------------------


def test_hash_password_round_trips_with_verify_password() -> None:
    encoded = hash_password(TEST_PASSWORD, iterations=1_000)
    assert verify_password(TEST_PASSWORD, encoded)


def test_verify_password_rejects_wrong_password() -> None:
    encoded = hash_password(TEST_PASSWORD, iterations=1_000)
    assert not verify_password("wrong-password", encoded)


@pytest.mark.parametrize("malformed", ["", "not-a-hash", "pbkdf2_sha256$abc", "scrypt$1$aa$bb"])
def test_verify_password_fails_closed_on_malformed_hash(malformed: str) -> None:
    assert not verify_password(TEST_PASSWORD, malformed)


def test_generate_token_is_high_entropy_and_unique() -> None:
    tokens = {generate_token() for _ in range(100)}
    assert len(tokens) == 100
    assert all(len(t) >= 32 for t in tokens)


def test_hash_token_is_deterministic_and_not_the_raw_token() -> None:
    token = generate_token()
    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != token


# --- app.security.session_store: server-side session lifecycle ------------------


@pytest.fixture
async def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "sessions.sqlite3")
    await database.connect()
    yield database
    await database.close()


async def test_session_store_resolves_a_freshly_created_session(db: Database) -> None:
    store = SessionStore(db, ttl_hours=1.0)
    token = await store.create("owner")
    session = await store.resolve(token)
    assert session is not None
    assert session.user_id == "owner"


async def test_session_store_rejects_unknown_token(db: Database) -> None:
    store = SessionStore(db, ttl_hours=1.0)
    assert await store.resolve("does-not-exist") is None


async def test_session_store_revoke_invalidates_the_session(db: Database) -> None:
    store = SessionStore(db, ttl_hours=1.0)
    token = await store.create("owner")
    await store.revoke(token)
    assert await store.resolve(token) is None


async def test_session_store_rejects_expired_session(db: Database) -> None:
    store = SessionStore(db, ttl_hours=1.0)
    token = await store.create("owner")
    # Directly backdate the row instead of sleeping past a real TTL.
    await db.conn.execute(
        "UPDATE sessions SET expires_at = ? WHERE id = ?",
        ((datetime.now(UTC) - timedelta(seconds=1)).isoformat(), hash_token(token)),
    )
    await db.conn.commit()
    assert await store.resolve(token) is None


# --- HTTP-level: login/logout/CSRF/authorization gates ---------------------------


@pytest.fixture
def unauth_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_fake_claude: WriteFakeClaude
) -> Iterator[TestClient]:
    """Like test_http_api.api_client, but does NOT log in - the test decides
    whether/how to authenticate."""
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    script = write_fake_claude("normal")

    def _test_settings() -> Settings:
        return Settings(
            app=AppMeta(data_dir=str(tmp_path / "data")),
            agent=AgentSettings(claude=ClaudeSettings(executable=str(script), minimum_version="0.0.0")),
            workspaces=(WorkspaceSettings(id="ws", name="Test WS", roots=(str(workspace_root),)),),
            auth=AuthSettings(
                owner_password_hash=hash_password(TEST_PASSWORD), cookie_secure=False
            ),
        )

    monkeypatch.setattr(config_module, "load_settings", _test_settings)

    import app.main as main_module
    importlib.reload(main_module)

    with TestClient(main_module.app) as client:
        yield client


def test_protected_route_without_session_is_401(unauth_client: TestClient) -> None:
    resp = unauth_client.get("/api/v1/workspaces")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "UNAUTHENTICATED"


def test_health_live_does_not_require_auth(unauth_client: TestClient) -> None:
    resp = unauth_client.get("/health/live")
    assert resp.status_code == 200


def test_sse_events_route_without_session_is_401(unauth_client: TestClient) -> None:
    # A fake job id is enough - require_auth must reject before the handler
    # ever looks the job up (docs/03_RUNTIME_SEQUENCE.md #1: auth precedes
    # ownership checks). EventSource cannot set custom headers, so this route
    # relies entirely on the session cookie - see app.main.job_events.
    resp = unauth_client.get("/api/v1/jobs/00000000-0000-7000-8000-000000000000/events")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "UNAUTHENTICATED"


def test_login_with_wrong_password_is_401(unauth_client: TestClient) -> None:
    resp = unauth_client.post("/api/v1/auth/login", json={"password": "wrong"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "INVALID_CREDENTIALS"
    # A rejected login must not leave the caller authenticated.
    assert unauth_client.get("/api/v1/workspaces").status_code == 401


def test_login_with_correct_password_grants_access(unauth_client: TestClient) -> None:
    login = unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    assert login.status_code == 200
    assert unauth_client.cookies.get("agent_gateway_session")
    assert unauth_client.cookies.get("csrf_token")

    resp = unauth_client.get("/api/v1/workspaces")
    assert resp.status_code == 200


def test_session_endpoint_reflects_login_state(unauth_client: TestClient) -> None:
    before = unauth_client.get("/api/v1/auth/session").json()
    assert before == {"authenticated": False, "auth_enabled": True}

    unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    after = unauth_client.get("/api/v1/auth/session").json()
    assert after == {"authenticated": True, "auth_enabled": True}


def test_state_changing_request_without_csrf_header_is_403(unauth_client: TestClient) -> None:
    unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    # Logged in (session cookie present) but no X-CSRF-Token header attached.
    resp = unauth_client.post("/api/v1/jobs", json={"workspace_id": "ws", "question": "hi?"})
    assert resp.status_code == 403
    assert resp.json()["detail"] == "CSRF_INVALID"


def test_state_changing_request_with_mismatched_csrf_header_is_403(
    unauth_client: TestClient,
) -> None:
    unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    resp = unauth_client.post(
        "/api/v1/jobs",
        json={"workspace_id": "ws", "question": "hi?"},
        headers={"X-CSRF-Token": "not-the-real-token"},
    )
    assert resp.status_code == 403


def test_state_changing_request_with_matching_csrf_header_succeeds(
    unauth_client: TestClient,
) -> None:
    unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    csrf_token = unauth_client.cookies.get("csrf_token")
    resp = unauth_client.post(
        "/api/v1/jobs",
        json={"workspace_id": "ws", "question": "hi?"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert resp.status_code == 202


def test_logout_invalidates_the_session(unauth_client: TestClient) -> None:
    unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    csrf_token = unauth_client.cookies.get("csrf_token")
    assert unauth_client.get("/api/v1/workspaces").status_code == 200

    logout = unauth_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert logout.status_code == 200

    assert unauth_client.get("/api/v1/workspaces").status_code == 401


def test_logout_without_csrf_header_is_403_and_session_stays_valid(
    unauth_client: TestClient,
) -> None:
    unauth_client.post("/api/v1/auth/login", json={"password": TEST_PASSWORD})
    resp = unauth_client.post("/api/v1/auth/logout")
    assert resp.status_code == 403
    assert unauth_client.get("/api/v1/workspaces").status_code == 200


# --- Fail-closed startup validation (docs/13 GOAL 9 completion criterion) -------


def test_auth_enabled_without_password_hash_refuses_to_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _test_settings() -> Settings:
        return Settings(
            app=AppMeta(data_dir=str(tmp_path / "data")), auth=AuthSettings(enabled=True)
        )

    monkeypatch.setattr(config_module, "load_settings", _test_settings)
    import app.main as main_module

    with pytest.raises(RuntimeError, match="CONFIG_ERROR"):
        importlib.reload(main_module)


def test_auth_disabled_on_non_loopback_bind_host_refuses_to_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _test_settings() -> Settings:
        return Settings(
            app=AppMeta(data_dir=str(tmp_path / "data"), bind_host="0.0.0.0"),
            auth=AuthSettings(enabled=False),
        )

    monkeypatch.setattr(config_module, "load_settings", _test_settings)
    import app.main as main_module

    with pytest.raises(RuntimeError, match="CONFIG_ERROR"):
        importlib.reload(main_module)
