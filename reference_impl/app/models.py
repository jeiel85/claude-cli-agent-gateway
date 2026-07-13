from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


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


@dataclass
class Job:
    workspace_id: str
    question: str
    profile: str = "standard"
    id: UUID = field(default_factory=uuid4)
    status: JobStatus = JobStatus.QUEUED
    result: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class AgentEvent:
    type: str
    payload: dict[str, Any]
