from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import psutil

from app.models import AgentEvent, RunProfile, Workspace
from app.observability.metrics import metrics
from app.services.event_parser import StreamEventParser, redact

EventSink = Callable[[AgentEvent], Awaitable[None]]

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class ClaudeCliConfig:
    executable: str = "claude"
    minimum_version: str = "0.0.0"
    model: str = "sonnet"
    safe_mode: bool = True
    tools: tuple[str, ...] = ("Read", "Grep", "Glob")
    denied_tools: tuple[str, ...] = (
        "Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"
    )


class ClaudeCliVersionError(RuntimeError):
    pass


class ClaudeCliError(RuntimeError):
    """Carries a stable error code (see docs/05_HTTP_API_AND_SSE.md #7) plus
    a bounded, redacted-at-source diagnostic detail (stderr tail).

    ``already_emitted`` is True when a "job.failed" AgentEvent for this same
    failure was already pushed through the event sink (i.e. it came from a
    parsed CLI result event) - callers must not emit a second, duplicate one.
    """

    def __init__(self, code: str, detail: str = "", *, already_emitted: bool = False) -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail
        self.already_emitted = already_emitted


_RATE_LIMIT_MARKERS = ("rate limit", "rate_limit", "usage limit", "429")


def _looks_like_rate_limit(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _RATE_LIMIT_MARKERS)


class ClaudeCliProvider:
    def __init__(self, config: ClaudeCliConfig) -> None:
        self.config = config
        self.parser = StreamEventParser()
        self._processes: dict[str, asyncio.subprocess.Process] = {}

    @property
    def processes_running(self) -> int:
        return len(self._processes)

    def running_job_ids(self) -> list[str]:
        """job_ids with a live subprocess right now - used by the admin status
        endpoint (docs/13 GOAL 10) to cross-check against jobs the DB still
        considers 'running' and flag orphaned/stale processes."""
        return list(self._processes.keys())

    def resolve_executable(self) -> list[str]:
        """Return the argv prefix used to invoke the CLI.

        A ``.py`` executable name is run through the current interpreter so
        tests can point this at ``tests/fake_claude.py`` without relying on
        script-file associations (notably absent on Windows).
        """
        exe = self.config.executable
        if exe.endswith(".py"):
            return [sys.executable, exe]
        path = shutil.which(exe)
        if not path:
            raise RuntimeError(f"Claude CLI not found: {exe}")
        return [path]

    @staticmethod
    def parse_version(text: str) -> tuple[int, int, int]:
        match = _VERSION_RE.search(text)
        if not match:
            raise ClaudeCliVersionError(f"cannot parse Claude CLI version from output: {text!r}")
        major, minor, patch = match.groups()
        return (int(major), int(minor), int(patch))

    def check_version(self, version: tuple[int, int, int]) -> None:
        minimum = self.parse_version(self.config.minimum_version)
        if version < minimum:
            raise ClaudeCliVersionError(
                f"Claude CLI {'.'.join(map(str, version))} is older than the "
                f"required minimum {self.config.minimum_version}"
            )

    async def probe_version(self) -> tuple[int, int, int]:
        cmd = [*self.resolve_executable(), "--version"]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self.build_environment(),
        )
        stdout, stderr = await proc.communicate()
        text = stdout.decode("utf-8", "replace") + stderr.decode("utf-8", "replace")
        return self.parse_version(text)

    def build_command(
        self,
        *,
        workspace: Workspace,
        profile: RunProfile,
        system_prompt_file: Path,
    ) -> list[str]:
        cmd = [
            *self.resolve_executable(),
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--no-session-persistence",
            "--model", self.config.model,
            "--max-turns", str(profile.max_turns),
            "--permission-mode", "dontAsk",
            "--tools", ",".join(self.config.tools),
            "--allowed-tools", ",".join(self.config.tools),
            "--disallowed-tools", ",".join(self.config.denied_tools),
            "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}',
            "--system-prompt-file", str(system_prompt_file.resolve()),
        ]
        if self.config.safe_mode:
            cmd.append("--safe-mode")
        for root in workspace.roots:
            cmd.extend(["--add-dir", str(root.resolve(strict=True))])
        return cmd

    @staticmethod
    def build_environment() -> dict[str, str]:
        allowed = {
            "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
            "USERPROFILE", "HOME", "TEMP", "TMP",
            "CLAUDE_CODE_OAUTH_TOKEN", "HTTPS_PROXY", "HTTP_PROXY",
            "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS",
        }
        env = {k: v for k, v in os.environ.items() if k in allowed}
        env.pop("ANTHROPIC_API_KEY", None)
        env.pop("ANTHROPIC_AUTH_TOKEN", None)
        env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
        return env

    async def run(
        self,
        *,
        run_id: str,
        workspace: Workspace,
        profile: RunProfile,
        system_prompt_file: Path,
        question: str,
        cwd: Path,
        sink: EventSink,
    ) -> str:
        cmd = self.build_command(
            workspace=workspace,
            profile=profile,
            system_prompt_file=system_prompt_file,
        )
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd),
            env=self.build_environment(),
        )
        self._processes[run_id] = proc
        assert proc.stdin and proc.stdout and proc.stderr
        proc.stdin.write(question.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()

        stderr_task = asyncio.create_task(self._consume_stderr(proc.stderr))
        final_text = ""
        failure: AgentEvent | None = None
        total_bytes = 0
        try:
            async with asyncio.timeout(profile.timeout_seconds):
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    total_bytes += len(line)
                    metrics.output_bytes_total.inc(amount=len(line))
                    if total_bytes > profile.max_output_bytes:
                        raise ClaudeCliError("OUTPUT_LIMIT_EXCEEDED")
                    raw, events = self.parser.parse_line(line)
                    for event in events:
                        await sink(event)
                        if event.type == "job.completed":
                            final_text = str(event.payload.get("result") or "")
                        elif event.type == "job.failed":
                            failure = event
                code = await proc.wait()
                stderr_text = redact((await stderr_task)[:4000])
                if failure is not None:
                    message = str(failure.payload.get("message") or "")
                    if _looks_like_rate_limit(message) or _looks_like_rate_limit(stderr_text):
                        raise ClaudeCliError(
                            "AGENT_RATE_LIMITED", message or stderr_text, already_emitted=True
                        )
                    raise ClaudeCliError(
                        str(failure.payload.get("code") or "AGENT_ERROR"), message, already_emitted=True
                    )
                if code != 0:
                    if _looks_like_rate_limit(stderr_text) or _looks_like_rate_limit(final_text):
                        raise ClaudeCliError("AGENT_RATE_LIMITED", stderr_text)
                    raise ClaudeCliError("PROCESS_EXIT_NONZERO", f"exit={code} stderr={stderr_text}")
                if not final_text.strip():
                    raise ClaudeCliError("RESULT_EVENT_MISSING", stderr_text)
                return final_text
        except (TimeoutError, asyncio.CancelledError):
            await self._terminate_tree(proc.pid)
            raise
        except Exception:
            await self._terminate_tree(proc.pid)
            raise
        finally:
            self._processes.pop(run_id, None)
            if not stderr_task.done():
                stderr_task.cancel()

    async def cancel(self, run_id: str) -> None:
        proc = self._processes.get(run_id)
        if proc and proc.returncode is None:
            await self._terminate_tree(proc.pid)

    @staticmethod
    async def _consume_stderr(stream: asyncio.StreamReader, cap: int = 2 * 1024 * 1024) -> str:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                break
            if total < cap:
                keep = chunk[: cap - total]
                chunks.append(keep)
                total += len(keep)
        return b"".join(chunks).decode("utf-8", "replace")

    @staticmethod
    async def _terminate_tree(pid: int) -> None:
        def terminate() -> None:
            try:
                parent = psutil.Process(pid)
            except psutil.NoSuchProcess:
                return
            children = parent.children(recursive=True)
            for child in children:
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            try:
                parent.terminate()
            except psutil.NoSuchProcess:
                pass
            _, alive = psutil.wait_procs([*children, parent], timeout=5)
            for process in alive:
                try:
                    process.kill()
                except psutil.NoSuchProcess:
                    pass
        await asyncio.to_thread(terminate)
