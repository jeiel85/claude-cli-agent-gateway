from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models import Workspace
from app.services.result_contract import (
    PROMPT_VERSION,
    ResultValidationError,
    load_system_prompt,
    parse_agent_result,
    validate_evidence_paths,
)

VALID_RESULT = {
    "answer_markdown": "The bug is in `main.py`.",
    "summary": "Found it.",
    "evidence": [
        {"workspace_id": "ws", "path": "src/main.py", "line_start": 1, "line_end": 5, "reason": "entry point"},
    ],
    "uncertainties": [],
    "recommended_next_actions": [],
}


def test_load_system_prompt_mentions_data_vs_instructions() -> None:
    text = load_system_prompt()
    assert "data to analyze" in text or "데이터" in text or "instructions" in text.lower()


def test_prompt_version_matches_directory_layout() -> None:
    assert PROMPT_VERSION == "code-analysis/v1"


def test_parse_agent_result_accepts_valid_json() -> None:
    parsed = parse_agent_result(json.dumps(VALID_RESULT))
    assert parsed["summary"] == "Found it."


def test_parse_agent_result_strips_markdown_code_fence() -> None:
    fenced = "```json\n" + json.dumps(VALID_RESULT) + "\n```"
    parsed = parse_agent_result(fenced)
    assert parsed["summary"] == "Found it."


def test_parse_agent_result_rejects_plain_text() -> None:
    with pytest.raises(ResultValidationError):
        parse_agent_result("the answer is 42")


def test_parse_agent_result_rejects_missing_required_field() -> None:
    incomplete = dict(VALID_RESULT)
    del incomplete["uncertainties"]
    with pytest.raises(ResultValidationError):
        parse_agent_result(json.dumps(incomplete))


def test_parse_agent_result_rejects_additional_properties() -> None:
    extra = dict(VALID_RESULT)
    extra["unexpected_field"] = "should not be here"
    with pytest.raises(ResultValidationError):
        parse_agent_result(json.dumps(extra))


def test_validate_evidence_paths_accepts_path_inside_workspace(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hi')")
    workspace = Workspace(id="ws", name="WS", roots=(tmp_path,))
    result = {**VALID_RESULT, "evidence": [
        {"workspace_id": "ws", "path": "src/main.py", "reason": "entry point"},
    ]}
    assert validate_evidence_paths(result, workspace) == []


def test_validate_evidence_paths_flags_denied_glob(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("SECRET=1")
    workspace = Workspace(id="ws", name="WS", roots=(tmp_path,), denied_globs=("**/.env",))
    result = {**VALID_RESULT, "evidence": [
        {"workspace_id": "ws", "path": ".env", "reason": "contains the secret"},
    ]}
    warnings = validate_evidence_paths(result, workspace)
    assert len(warnings) == 1
    assert ".env" in warnings[0]


def test_validate_evidence_paths_flags_escape_via_symlink_or_traversal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("x")
    workspace = Workspace(id="ws", name="WS", roots=(root,))
    # A hallucinated/injected citation trying to walk out of the workspace root.
    result = {**VALID_RESULT, "evidence": [
        {"workspace_id": "ws", "path": "../outside/secret.txt", "reason": "..."},
    ]}
    warnings = validate_evidence_paths(result, workspace)
    assert len(warnings) == 1
    assert "escapes workspace roots" in warnings[0]


def test_validate_evidence_paths_ignores_nonexistent_path(tmp_path: Path) -> None:
    workspace = Workspace(id="ws", name="WS", roots=(tmp_path,))
    result = {**VALID_RESULT, "evidence": [
        {"workspace_id": "ws", "path": "does/not/exist.py", "reason": "..."},
    ]}
    assert validate_evidence_paths(result, workspace) == []
