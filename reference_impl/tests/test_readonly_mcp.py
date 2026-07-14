from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.security.sql_guard import SqlGuardError
from app.services.readonly_mcp import (
    NotConnectedError,
    UnconnectedReadonlyDb,
    run_readonly_query,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO_ROOT / "mcp" / "firebird_readonly.py"


# --- app.services.readonly_mcp: guard-then-connect wiring -------------------


async def test_run_readonly_query_rejects_before_touching_the_connection() -> None:
    """The guard must run even against a real connection - a disallowed
    statement should never reach ReadonlyDbConnection.execute()."""

    class ExplodingConnection:
        async def execute(self, sql: str, params: tuple, *, row_limit: int, timeout_seconds: float):
            raise AssertionError("execute() must not be called for a disallowed statement")

    with pytest.raises(SqlGuardError):
        await run_readonly_query(ExplodingConnection(), "DROP TABLE t")


async def test_run_readonly_query_passes_allowed_sql_through_to_the_connection() -> None:
    class RecordingConnection:
        def __init__(self) -> None:
            self.calls: list[str] = []

        async def execute(self, sql: str, params: tuple, *, row_limit: int, timeout_seconds: float):
            self.calls.append(sql)
            return [(1,)]

    conn = RecordingConnection()
    rows = await run_readonly_query(conn, "SELECT 1")
    assert rows == [(1,)]
    assert conn.calls == ["SELECT 1"]


async def test_unconnected_readonly_db_fails_loudly_not_silently() -> None:
    with pytest.raises(NotConnectedError):
        await run_readonly_query(UnconnectedReadonlyDb(), "SELECT 1")


# --- mcp/firebird_readonly.py: subprocess JSON-RPC line protocol ------------


def _run_requests(requests: list[dict]) -> list[dict]:
    """Spawn the actual script as a subprocess (matching how docs/04's
    mcp_profiles would invoke it: `python mcp/firebird_readonly.py`), feed it
    one JSON-RPC request per line, and collect one response per line."""
    proc = subprocess.run(
        [sys.executable, str(_SCRIPT)],
        input="".join(json.dumps(r) + "\n" for r in requests),
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
        timeout=15,
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == len(requests), f"stderr:\n{proc.stderr}"
    return [json.loads(line) for line in lines]


def test_tools_list_advertises_the_query_tool() -> None:
    [response] = _run_requests([{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}])
    tools = response["result"]["tools"]
    assert [t["name"] for t in tools] == ["query"]
    assert "sql" in tools[0]["inputSchema"]["properties"]


def test_tools_call_with_disallowed_sql_returns_a_guard_error() -> None:
    [response] = _run_requests([{
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "query", "arguments": {"sql": "DROP TABLE t"}},
    }])
    result = response["result"]
    assert result["isError"] is True
    assert "rejected" in result["content"][0]["text"]


def test_tools_call_with_allowed_sql_reports_not_connected() -> None:
    """No real driver is wired up (docs/13 GOAL 11 scope) - a syntactically
    valid read-only query must fail with a clear "not connected" error, not
    silently return fake data."""
    [response] = _run_requests([{
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "query", "arguments": {"sql": "SELECT 1"}},
    }])
    result = response["result"]
    assert result["isError"] is True
    assert "No read-only DB driver is configured" in result["content"][0]["text"]


def test_unknown_method_returns_a_json_rpc_error() -> None:
    [response] = _run_requests([{"jsonrpc": "2.0", "id": 1, "method": "not/a/real/method"}])
    assert response["error"]["code"] == -32601
