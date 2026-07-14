from __future__ import annotations

from typing import Any, Protocol

from app.security.sql_guard import validate_readonly_sql

# docs/13_IMPLEMENTATION_GOALS.md GOAL 11 scope decision: this reference impl
# has no real Firebird server or verified driver API to build/test against, so
# only the SQL defense layer (app.security.sql_guard) is implemented and
# tested here. `ReadonlyDbConnection` is the seam a real driver plugs into -
# `NotConnectedError` below marks that side as explicitly NOT implemented, not
# silently stubbed out. See reference_impl/README.md GOAL 11 section.


class NotConnectedError(RuntimeError):
    """Raised by the placeholder connection - no real DB driver is wired up."""


class ReadonlyDbConnection(Protocol):
    """What a real driver adapter (e.g. for Firebird) must implement. Every
    docs/04_CLAUDE_CLI_ADAPTER.md #10 requirement not covered by sql_guard's
    text-level checks belongs here: the connection/transaction must already be
    read-only-enforced by the DB account and transaction mode before a single
    query reaches this class - this Protocol has no way to verify that itself.
    """

    async def execute(
        self, sql: str, params: tuple[Any, ...], *, row_limit: int, timeout_seconds: float
    ) -> list[tuple[Any, ...]]: ...


class UnconnectedReadonlyDb:
    """Placeholder ReadonlyDbConnection. Fails loudly instead of pretending to
    query a database that was never actually connected to."""

    async def execute(
        self, sql: str, params: tuple[Any, ...], *, row_limit: int, timeout_seconds: float
    ) -> list[tuple[Any, ...]]:
        raise NotConnectedError(
            "No read-only DB driver is configured (docs/13 GOAL 11 - SQL guard only, "
            "no live connection implemented in this reference impl)"
        )


async def run_readonly_query(
    conn: ReadonlyDbConnection,
    sql: str,
    params: tuple[Any, ...] = (),
    *,
    row_limit: int = 1000,
    timeout_seconds: float = 10.0,
) -> list[tuple[Any, ...]]:
    """Validate `sql` against the read-only allowlist before it ever reaches a
    connection - the SQL guard runs unconditionally, regardless of which
    ReadonlyDbConnection implementation is passed in."""
    validate_readonly_sql(sql)
    return await conn.execute(sql, params, row_limit=row_limit, timeout_seconds=timeout_seconds)
