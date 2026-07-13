"""A stand-in for the real Claude CLI.

tests/test_process_runner.py copies this file per-scenario, replacing the two
marker assignments below via plain text substitution. Markers (rather than env
vars) are used deliberately: ClaudeCliProvider.build_environment() only forwards
an allowlisted set of variables to the child process, matching production
behavior, so tests must not rely on a smuggled-in env var to select a scenario.

Used by tests/test_process_runner.py to exercise ClaudeCliProvider.run() against
the stdin/stdout/stderr contract without spawning the real `claude` binary
(docs/12_TEST_STRATEGY.md, "Integration" section).
"""

from __future__ import annotations

import json
import subprocess
import sys
import time

STDOUT = sys.stdout
STDERR = sys.stderr

SCENARIO = "normal"  # marker: replaced per-test
CHILD_PID_FILE = None  # marker: replaced per-test


def emit(obj: dict) -> None:
    STDOUT.write(json.dumps(obj) + "\n")
    STDOUT.flush()


def result_event(text: str = "ok", is_error: bool = False) -> dict:
    return {
        "type": "result",
        "is_error": is_error,
        "result": text,
        "duration_ms": 1,
        "num_turns": 1,
    }


def assistant_text(text: str) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def main() -> int:
    if "--version" in sys.argv[1:]:
        # Mirrors `claude --version`; must not touch stdin (probe_version()
        # passes no stdin pipe, so reading here would hang on inherited stdin).
        print("2.1.205 (Fake Claude Code)")
        return 0

    # Drain stdin (the real CLI reads the question from stdin then closes it).
    try:
        sys.stdin.read()
    except Exception:
        pass

    scenario = SCENARIO

    if scenario == "normal":
        emit(assistant_text("looking into it"))
        emit(result_event("the answer is 42"))
        return 0

    if scenario == "structured_result":
        payload = {
            "answer_markdown": "The answer is **42**.",
            "summary": "Found the answer.",
            "evidence": [
                {"workspace_id": "ws", "path": "README.md", "line_start": 1, "line_end": 1,
                 "reason": "states the answer"},
            ],
            "uncertainties": [],
            "recommended_next_actions": [],
        }
        emit(assistant_text("looking into it"))
        emit(result_event(json.dumps(payload)))
        return 0

    if scenario == "stderr_mixed_with_non_json":
        STDERR.write("some diagnostic line that is not json\n")
        STDERR.flush()
        emit(assistant_text("still working"))
        STDOUT.write("not-json-stdout-line\n")
        STDOUT.flush()
        emit(result_event("done despite noise"))
        return 0

    if scenario == "partial_line":
        # Write a line without a trailing newline, then die.
        STDOUT.write(json.dumps(assistant_text("half")))
        STDOUT.flush()
        return 0

    if scenario == "max_turns_error":
        emit(result_event("stopped: max turns reached", is_error=True))
        return 0

    if scenario == "rate_limit_error":
        STDERR.write("upstream error: rate_limit_exceeded, please retry later (429)\n")
        STDERR.flush()
        return 1

    if scenario == "hang":
        time.sleep(3600)
        return 0

    if scenario == "child_hang":
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(3600)"],
        )
        if CHILD_PID_FILE:
            with open(CHILD_PID_FILE, "w") as fh:
                fh.write(str(child.pid))
        time.sleep(3600)
        return 0

    if scenario == "exit_code_1":
        STDERR.write("boom: unexpected internal error\n")
        STDERR.flush()
        return 1

    if scenario == "missing_result_event":
        emit(assistant_text("thinking forever, never concludes"))
        return 0

    if scenario == "huge_output":
        chunk = "x" * 1024
        for _ in range(200_000):
            emit(assistant_text(chunk))
        return 0

    STDERR.write(f"unknown scenario: {scenario}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
