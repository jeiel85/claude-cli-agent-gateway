from __future__ import annotations

import json
from typing import Any

from app.models import AgentEvent


class StreamEventParser:
    def parse_line(self, line: bytes) -> tuple[dict[str, Any] | None, list[AgentEvent]]:
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            return None, []
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            return None, [AgentEvent("job.warning", {"code": "NON_JSON_STDOUT"})]

        out: list[AgentEvent] = []
        event_type = raw.get("type")
        if event_type == "assistant":
            message = raw.get("message") or {}
            for block in message.get("content") or []:
                if block.get("type") == "text" and block.get("text"):
                    out.append(AgentEvent("assistant.message", {"markdown": block["text"]}))
                elif block.get("type") == "tool_use":
                    out.append(AgentEvent("tool.started", {
                        "tool": block.get("name", "unknown"),
                        "summary": self._summarize_input(block.get("input") or {}),
                    }))
        elif event_type == "result":
            if raw.get("is_error"):
                out.append(AgentEvent("job.warning", {
                    "code": raw.get("subtype") or "AGENT_ERROR",
                    "message": str(raw.get("result") or "")[:1000],
                }))
            else:
                out.append(AgentEvent("job.completed", {
                    "result": str(raw.get("result") or ""),
                    "duration_ms": raw.get("duration_ms"),
                    "turns": raw.get("num_turns"),
                }))
        return raw, out

    @staticmethod
    def _summarize_input(value: dict[str, Any]) -> str:
        safe_keys = ("pattern", "path", "file_path", "query")
        parts = []
        for key in safe_keys:
            if key in value:
                text = str(value[key])
                parts.append(f"{key}={text[:200]!r}")
        return " ".join(parts)
