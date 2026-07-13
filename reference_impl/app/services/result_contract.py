from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import jsonschema

from app.models import Workspace
from app.security.workspace_policy import WorkspacePolicyError, ensure_under_roots, is_denied

# docs/09_CONFIGURATION.md #6: prompts are versioned files, not code strings;
# each prompt version bundles its own result-schema.json alongside system.md.
PROMPT_VERSION = "code-analysis/v1"
_PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts" / "code-analysis" / "v1"
_SYSTEM_PROMPT_PATH = _PROMPT_DIR / "system.md"
_RESULT_SCHEMA_PATH = _PROMPT_DIR / "result-schema.json"


class ResultValidationError(ValueError):
    pass


@lru_cache(maxsize=1)
def load_system_prompt() -> str:
    return _SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _load_result_schema() -> dict[str, Any]:
    return json.loads(_RESULT_SCHEMA_PATH.read_text(encoding="utf-8"))


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    stripped = stripped.strip("`").strip()
    if stripped.lower().startswith("json"):
        stripped = stripped[4:].strip()
    return stripped


def parse_agent_result(raw_text: str) -> dict[str, Any]:
    """Parse and validate the CLI's final text as an AgentResult object.

    docs/03 #4: if this fails, the caller must fall back to storing the raw
    markdown with job status ``completed_with_unstructured_result`` rather
    than failing the whole job - a model that answered correctly but forgot
    the JSON envelope shouldn't lose its answer.
    """
    text = _strip_code_fence(raw_text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ResultValidationError(f"not valid JSON: {exc}") from exc
    try:
        jsonschema.validate(data, _load_result_schema())
    except jsonschema.ValidationError as exc:
        raise ResultValidationError(f"schema validation failed: {exc.message}") from exc
    return data


def validate_evidence_paths(result: dict[str, Any], workspace: Workspace) -> list[str]:
    """Flag (but do not reject) evidence citations that point outside the
    workspace or match a denied glob - defense in depth against a citation
    that hallucinated, or was steered by prompt injection, into referencing
    something the model should never have had access to (docs/07 threat
    model: "답변 근거가 실제 코드와 불일치")."""
    warnings: list[str] = []
    for item in result.get("evidence", []):
        path = str(item.get("path") or "")
        if not path:
            continue
        if is_denied(path, workspace):
            warnings.append(f"evidence path matches a denied pattern: {path}")
            continue
        candidate = next(
            (root / path for root in workspace.roots if (root / path).exists()), None
        )
        if candidate is None:
            continue  # file no longer exists / unresolved; not a security concern
        try:
            ensure_under_roots(candidate, workspace)
        except WorkspacePolicyError:
            warnings.append(f"evidence path escapes workspace roots: {path}")
    return warnings
