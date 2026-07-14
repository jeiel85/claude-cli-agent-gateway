#!/usr/bin/env python
"""Skeleton read-only MCP stdio server (docs/04_CLAUDE_CLI_ADAPTER.md #10):

    mcp_profiles:
      firebird_readonly:
        command: python
        args: [mcp/firebird_readonly.py]
        allowed_tools:
          - mcp__firebird_readonly__query

docs/13_IMPLEMENTATION_GOALS.md GOAL 11 scope decision: only the SQL defense
layer (app.security.sql_guard, via app.services.readonly_mcp) is implemented
and tested. This file wires that guard into a minimal hand-rolled JSON-RPC
line loop so the request -> guard -> (placeholder) connection shape is real
and runnable, but it has NOT been validated against an actual MCP client
handshake or the official MCP SDK's wire format - treat the JSON-RPC framing
below as illustrative, not a verified implementation of the current MCP spec.
Wiring an actual Firebird driver means implementing
app.services.readonly_mcp.ReadonlyDbConnection and passing it in below instead
of UnconnectedReadonlyDb. Not started automatically: agent.claude.mcp_enabled
stays false in config.example.yaml until that connection exists.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from app.security.sql_guard import SqlGuardError
from app.services.readonly_mcp import (
    NotConnectedError,
    ReadonlyDbConnection,
    UnconnectedReadonlyDb,
    run_readonly_query,
)

TOOL_NAME = "query"
PROTOCOL_VERSION = "2024-11-05"


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_result(request_id: Any, text: str, *, is_error: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if is_error:
        result["isError"] = True
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


async def handle_request(request: dict[str, Any], conn: ReadonlyDbConnection) -> dict[str, Any]:
    method = request.get("method")
    request_id = request.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "firebird_readonly", "version": "0.1.0"},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "tools": [{
                    "name": TOOL_NAME,
                    "description": "Run a single read-only SELECT against the configured Firebird database.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"sql": {"type": "string"}},
                        "required": ["sql"],
                    },
                }]
            },
        }

    if method == "tools/call":
        params = request.get("params") or {}
        if params.get("name") != TOOL_NAME:
            return _error(request_id, -32601, f"unknown tool: {params.get('name')!r}")
        sql = (params.get("arguments") or {}).get("sql", "")
        try:
            rows = await run_readonly_query(conn, sql)
            return _tool_result(request_id, json.dumps(rows, default=str))
        except SqlGuardError as exc:
            return _tool_result(request_id, f"query rejected: {exc}", is_error=True)
        except NotConnectedError as exc:
            return _tool_result(request_id, str(exc), is_error=True)

    return _error(request_id, -32601, f"unknown method: {method!r}")


async def main() -> None:
    conn: ReadonlyDbConnection = UnconnectedReadonlyDb()
    loop = asyncio.get_event_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            return
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = await handle_request(request, conn)
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    asyncio.run(main())
