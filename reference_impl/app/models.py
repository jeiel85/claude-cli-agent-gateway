from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    COMPLETED_WITH_UNSTRUCTURED_RESULT = "completed_with_unstructured_result"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATUSES = frozenset({
    JobStatus.COMPLETED,
    JobStatus.COMPLETED_WITH_UNSTRUCTURED_RESULT,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
})


@dataclass(frozen=True)
class Workspace:
    id: str
    name: str
    roots: tuple[Path, ...]
    denied_globs: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunProfile:
    max_turns: int = 20
    timeout_seconds: float = 300.0
    max_output_bytes: int = 16 * 1024 * 1024


@dataclass(frozen=True)
class AgentEvent:
    type: str
    payload: dict[str, Any]


@dataclass
class JobRecord:
    """Mirrors the `jobs` table in docs/08_DATA_MODEL.md."""

    id: str
    user_id: str
    workspace_id: str
    status: str
    profile: str
    provider: str
    model: str | None
    question_hash: str
    question_text: str | None
    prompt_version: str | None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    heartbeat_at: str | None = None
    worker_id: str | None = None
    process_pid: int | None = None
    exit_code: int | None = None
    error_code: str | None = None
    error_detail_redacted: str | None = None
    result_json: str | None = None
    raw_result_text: str | None = None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> JobRecord:
        return cls(**{k: v for k, v in row.items() if k in cls.__dataclass_fields__})
