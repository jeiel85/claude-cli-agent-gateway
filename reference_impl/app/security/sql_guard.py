from __future__ import annotations

import re

# docs/04_CLAUDE_CLI_ADAPTER.md #10 required conditions for the (not-yet-connected,
# see app.services.readonly_mcp) Firebird read-only MCP: "SELECT/WITH SELECT만
# 허용", "EXECUTE BLOCK, 프로시저, 동적 SQL 금지", "행/시간/문장 길이 제한". This
# module validates SQL *text* in isolation, with no knowledge of a live
# connection or DB engine - it is the P0 defense docs/15_RISK_REGISTER.md R-15
# calls out as blocking any MCP launch, independent of the read-only DB
# account/transaction controls that must also exist at the connection layer.

MAX_STATEMENT_LENGTH = 10_000

# EXECUTE alone covers Firebird's "EXECUTE BLOCK" and "EXECUTE PROCEDURE" -
# forbidding the shared keyword is simpler and no narrower than enumerating
# both phrases, and also catches other dialects' EXECUTE/EXEC variants.
_FORBIDDEN_KEYWORDS = frozenset({
    "EXECUTE", "EXEC", "CALL", "DECLARE",
    "INSERT", "UPDATE", "DELETE", "MERGE", "REPLACE", "UPSERT",
    "CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME",
    "GRANT", "REVOKE", "SET",
    "ATTACH", "DETACH", "PRAGMA", "VACUUM", "REINDEX", "ANALYZE",
    "COMMIT", "ROLLBACK", "SAVEPOINT", "BEGIN", "TRANSACTION",
})

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class SqlGuardError(ValueError):
    pass


def _strip_comments_and_strings(text: str) -> str:
    """Return `text` with comment text removed and string-literal *contents*
    blanked out, keeping only the delimiting quotes. Both `--`/`/* */`
    comments and quoted strings are stripped in one pass (rather than, say,
    a regex substitution) so a `--` or `/*` that appears *inside* a string
    literal is never mistaken for the start of a real comment, and a keyword
    that appears inside a string literal never reaches the token scan below.
    """
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":  # SQL's '' escaped quote
                    i += 2
                    continue
                in_string = False
                out.append("'")
                i += 1
                continue
            i += 1
            continue
        if ch == "'":
            in_string = True
            out.append("'")
            i += 1
            continue
        if ch == "-" and i + 1 < n and text[i + 1] == "-":
            # A "--" comment ends at the line terminator - which is "\n", but
            # also a bare "\r" (classic-Mac/raw-CR line endings, still valid
            # input even with no "\n" anywhere after it). Matching only "\n"
            # let a bare "\r" comment swallow the rest of the string as
            # "comment", hiding a live forbidden statement placed after it.
            ends = [p for p in (text.find("\n", i), text.find("\r", i)) if p != -1]
            i = min(ends) if ends else n
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                raise SqlGuardError("unterminated block comment")
            i = end + 2
            continue
        out.append(ch)
        i += 1
    if in_string:
        raise SqlGuardError("unterminated string literal")
    return "".join(out)


def validate_readonly_sql(text: str, *, max_length: int = MAX_STATEMENT_LENGTH) -> None:
    """Raise SqlGuardError unless `text` is a single read-only SELECT (or
    WITH ... SELECT) statement. Row-count/execution-time limits are runtime
    concerns enforced by the caller against a live connection (see
    app.services.readonly_mcp.run_readonly_query), not by this function.
    """
    if len(text) > max_length:
        raise SqlGuardError(f"statement exceeds {max_length} characters")

    skeleton = _strip_comments_and_strings(text).strip()
    if not skeleton:
        raise SqlGuardError("empty statement")

    # A single trailing semicolon is fine; anything after that - or any other
    # semicolon - means a second statement is being smuggled in.
    if skeleton.endswith(";"):
        skeleton = skeleton[:-1].rstrip()
    if ";" in skeleton:
        raise SqlGuardError("multiple statements are not allowed")

    tokens = [match.group().upper() for match in _TOKEN_RE.finditer(skeleton)]
    if not tokens:
        raise SqlGuardError("empty statement")
    if tokens[0] not in ("SELECT", "WITH"):
        raise SqlGuardError(
            f"only SELECT or WITH ... SELECT statements are allowed, got {tokens[0]!r}"
        )
    if tokens[0] == "WITH" and "SELECT" not in tokens:
        raise SqlGuardError("WITH must be followed by a SELECT")

    forbidden = _FORBIDDEN_KEYWORDS.intersection(tokens)
    if forbidden:
        raise SqlGuardError(f"forbidden keyword(s): {', '.join(sorted(forbidden))}")
