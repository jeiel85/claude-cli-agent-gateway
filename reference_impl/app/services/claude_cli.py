from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

import psutil

from app.models import AgentEvent, RunProfile, Workspace
from app.services.event_parser import StreamEventParser

EventSink = Callable[[AgentEvent], Awaitable[None]]


@dataclass(frozen=True)
class ClaudeCliConfig:
    executable: str = "claude"
    model: str = "sonnet"
    safe_mode: bool = True
    tools: tuple[str, ...] = ("Read", "Grep", "Glob")
    denied_tools: tuple[str, ...] = (
        "Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"
    )


class ClaudeCliProvider:
    def __init__(self, config: ClaudeCliConfig) -> None:
        self.config = config
        self.parser = StreamEventParser()
        self._processes: dict[str, asyncio.subprocess.Process] = {}

    def resolve_executable(self) -> str:
        path = shutil.which(self.config.executable)
        if not path:
            raise RuntimeError(f"Claude CLI not found: {self.config.executable}")
        return path

    def build_command(
        self,
        *,
        workspace: Workspace,
        profile: RunProfile,
        system_prompt_file: Path,
    ) -> list[str]:
        cmd = [
            self.resolve_executable(),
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
        total_bytes = 0
        try:
            async with asyncio.timeout(profile.timeout_seconds):
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    total_bytes += len(line)
                    if total_bytes > profile.max_output_bytes:
                        raise RuntimeError("OUTPUT_LIMIT_EXCEEDED")
                    raw, events = self.parser.parse_line(line)
                    for event in events:
                        await sink(event)
                        if event.type == "job.completed":
                            final_text = str(event.payload.get("result") or "")
                code = await proc.wait()
                if code != 0:
                    raise RuntimeError(f"PROCESS_EXIT_NONZERO:{code}")
                if not final_text.strip():
                    raise RuntimeError("RESULT_EVENT_MISSING")
                return final_text
        except (TimeoutError, asyncio.CancelledError):
            await self._terminate_tree(proc.pid)
            raise
        except Exception:
            await self._terminate_tree(proc.pid)
            raise
        finally:
            self._processes.pop(run_id, None)
            await stderr_task

    async def cancel(self, run_id: str) -> None:
        proc = self._processes.get(run_id)
        if proc and proc.returncode is None:
            await self._terminate_tree(proc.pid)

    @staticmethod
    async def _consume_stderr(stream: asyncio.StreamReader) -> None:
        retained = 0
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                return
            retained += len(chunk)
            if retained > 2 * 1024 * 1024:
                # Continue draining without retaining content.
                retained = 2 * 1024 * 1024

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
