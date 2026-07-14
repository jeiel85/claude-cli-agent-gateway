from __future__ import annotations

import pytest

from app.security.sql_guard import SqlGuardError, validate_readonly_sql

# --- allowed: SELECT / WITH ... SELECT in various legitimate forms ---------

ALLOWED = [
    "SELECT * FROM t",
    "select id, name from t where id = 1",
    "SELECT * FROM t;",  # single trailing semicolon is fine
    "SELECT * FROM t   ;   ",
    "WITH x AS (SELECT 1 AS n) SELECT * FROM x",
    "SELECT * FROM t -- trailing line comment\n",
    "SELECT * /* inline block comment */ FROM t",
    "SELECT * FROM t WHERE name = 'DROP TABLE users'",  # keyword inside a string literal
    "SELECT * FROM t WHERE name = 'O''Brien'",  # escaped quote
    "SELECT *\nFROM t\nWHERE id = 1",
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allows_readonly_select_statements(sql: str) -> None:
    validate_readonly_sql(sql)  # must not raise


# --- denied: everything docs/04_CLAUDE_CLI_ADAPTER.md #10 requires blocked -

DENIED = [
    "EXECUTE BLOCK AS BEGIN SELECT 1 FROM RDB$DATABASE; END",
    "EXECUTE PROCEDURE some_proc",
    "EXEC sp_who",
    "INSERT INTO t VALUES (1)",
    "UPDATE t SET x = 1",
    "DELETE FROM t",
    "MERGE INTO t USING src ON t.id = src.id WHEN MATCHED THEN UPDATE SET x = 1",
    "CREATE TABLE t (x INT)",
    "ALTER TABLE t ADD y INT",
    "DROP TABLE t",
    "TRUNCATE TABLE t",
    "GRANT SELECT ON t TO someone",
    "PRAGMA table_info(t)",
    "ATTACH DATABASE 'x.db' AS other",
    "SELECT * FROM t; DROP TABLE t;",  # multiple statements
    "SELECT * FROM t /* comment */; DROP TABLE t",  # comment does not hide the 2nd statement
    "EXEC/**/UTE BLOCK AS BEGIN SELECT 1 FROM RDB$DATABASE; END",  # keyword split by a comment
    "",
    "   ",
    "DROP TABLE t -- this comment doesn't save it",
]


@pytest.mark.parametrize("sql", DENIED)
def test_denies_non_readonly_or_multi_statement_sql(sql: str) -> None:
    with pytest.raises(SqlGuardError):
        validate_readonly_sql(sql)


def test_comment_cannot_smuggle_a_second_live_statement() -> None:
    # The DROP is real SQL, not comment content - the /* */ closes before it.
    with pytest.raises(SqlGuardError):
        validate_readonly_sql("SELECT 1 /* fake comment */ ; DROP TABLE t")


def test_semicolon_inside_a_string_literal_is_not_a_second_statement() -> None:
    validate_readonly_sql("SELECT * FROM t WHERE note = 'a; b'")  # must not raise


def test_unterminated_string_literal_is_rejected() -> None:
    with pytest.raises(SqlGuardError, match="unterminated string"):
        validate_readonly_sql("SELECT * FROM t WHERE name = 'unterminated")


def test_unterminated_block_comment_is_rejected() -> None:
    with pytest.raises(SqlGuardError, match="unterminated block comment"):
        validate_readonly_sql("SELECT * FROM t /* never closed")


def test_statement_length_limit_is_enforced() -> None:
    long_sql = "SELECT * FROM t WHERE " + " OR ".join(f"id = {i}" for i in range(2000))
    with pytest.raises(SqlGuardError, match="exceeds"):
        validate_readonly_sql(long_sql, max_length=100)


def test_bare_cr_after_line_comment_does_not_hide_a_forbidden_statement() -> None:
    # AUDIT FINDING (critical): `_strip_comments_and_strings` looks only for
    # "\n" to end a "--" line comment. A bare CR (classic-Mac / raw-CR line
    # ending, no LF) is not recognized, so `text.find("\n", i)` finds nothing
    # after it and the comment is treated as running to end-of-string -
    # swallowing everything after the CR, including a live EXECUTE BLOCK,
    # into the "comment" that gets blanked out before the keyword scan.
    # validate_readonly_sql() must not raise here per the *current* buggy
    # implementation - documenting that is the point of this test. Because
    # app.services.readonly_mcp.run_readonly_query forwards the *original*
    # unstripped `sql` string (not the stripped skeleton) to the connection,
    # a real Firebird driver that treats bare CR as ending a line comment
    # would receive and could execute the hidden EXECUTE BLOCK verbatim.
    sql = "SELECT 1 --\rEXECUTE BLOCK AS BEGIN DELETE FROM t; END"
    with pytest.raises(SqlGuardError):
        validate_readonly_sql(sql)
