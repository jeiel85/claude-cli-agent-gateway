from __future__ import annotations

import json
import re
from typing import Any

from app.models import AgentEvent

# Defense-in-depth redaction applied to any text that reaches an emitted event.
# The primary control is denying secrets from ever being read (docs/07 Section 2
# denied_globs + tool deny-list); this is a second layer in case a secret still
# surfaces in model output (e.g. echoed from a file that slipped past the glob).
_SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9+/_.\-]{12,}"),
]


def redact(text: str) -> str:
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


class StreamEventParser:
    def __init__(self) -> None:
        self._pending_tools: dict[str, str] = {}

    def parse_line(self, line: bytes) -> tuple[dict[str, Any] | None, list[AgentEvent]]:
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            return None, []
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            return None, [AgentEvent("job.warning", {"code": "NON_JSON_STDOUT"})]

        event_type = raw.get("type")
        if event_type == "assistant":
            return raw, self._handle_assistant(raw)
        if event_type == "user":
            return raw, self._handle_user(raw)
        if event_type == "result":
            return raw, self._handle_result(raw)
        # Unknown-but-valid event types (e.g. "system" session init) are safely
        # ignored: no UI-facing event is produced, and the run is not disrupted.
        return raw, []

    def _handle_assistant(self, raw: dict[str, Any]) -> list[AgentEvent]:
        out: list[AgentEvent] = []
        message = raw.get("message") or {}
        for block in message.get("content") or []:
            if block.get("type") == "text" and block.get("text"):
                out.append(AgentEvent("assistant.message", {"markdown": redact(block["text"])}))
            elif block.get("type") == "tool_use":
                tool_name = block.get("name", "unknown")
                tool_use_id = block.get("id")
                if tool_use_id:
                    self._pending_tools[tool_use_id] = tool_name
                out.append(AgentEvent("tool.started", {
                    "tool": tool_name,
                    "summary": redact(self._summarize_input(block.get("input") or {})),
                }))
        return out

    def _handle_user(self, raw: dict[str, Any]) -> list[AgentEvent]:
        out: list[AgentEvent] = []
        message = raw.get("message") or {}
        for block in message.get("content") or []:
            if block.get("type") != "tool_result":
                continue
            tool_use_id = block.get("tool_use_id")
            tool_name = self._pending_tools.pop(tool_use_id, "unknown") if tool_use_id else "unknown"
            out.append(AgentEvent("tool.finished", {
                "tool": tool_name,
                "is_error": bool(block.get("is_error")),
            }))
        return out

    def _handle_result(self, raw: dict[str, Any]) -> list[AgentEvent]:
        if raw.get("is_error"):
            # A "result" event is always terminal: the CLI process is about to
            # exit. An error result must fail the job, not merely warn.
            return [AgentEvent("job.failed", {
                "code": raw.get("subtype") or "AGENT_ERROR",
                "message": redact(str(raw.get("result") or "")[:1000]),
            })]
        return [AgentEvent("job.completed", {
            "result": redact(str(raw.get("result") or "")),
            "duration_ms": raw.get("duration_ms"),
            "turns": raw.get("num_turns"),
        })]

    @staticmethod
    def _summarize_input(value: dict[str, Any]) -> str:
        safe_keys = ("pattern", "path", "file_path", "query")
        parts = []
        for key in safe_keys:
            if key in value:
                text = str(value[key])
                parts.append(f"{key}={text[:200]!r}")
        return " ".join(parts)
