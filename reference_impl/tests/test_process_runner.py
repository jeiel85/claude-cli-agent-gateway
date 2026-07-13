from __future__ import annotations

import asyncio
from pathlib import Path

import psutil
import pytest

from app.models import AgentEvent, RunProfile, Workspace
from app.services.claude_cli import ClaudeCliConfig, ClaudeCliError, ClaudeCliProvider
from tests.conftest import WriteFakeClaude


def _provider(
    script: Path,
    *,
    timeout_seconds: float = 10.0,
    max_output_bytes: int = 16_777_216,
) -> tuple[ClaudeCliProvider, Workspace, RunProfile]:
    provider = ClaudeCliProvider(ClaudeCliConfig(executable=str(script)))
    workspace = Workspace(id="ws", name="WS", roots=(script.parent,))
    profile = RunProfile(
        max_turns=5, timeout_seconds=timeout_seconds, max_output_bytes=max_output_bytes
    )
    return provider, workspace, profile


async def _run(
    tmp_path: Path,
    write_fake_claude: WriteFakeClaude,
    scenario: str,
    *,
    max_output_bytes: int = 16_777_216,
) -> tuple[str, list[AgentEvent]]:
    script = write_fake_claude(scenario)
    provider, workspace, profile = _provider(script, max_output_bytes=max_output_bytes)
    prompt_file = tmp_path / "system-prompt.txt"
    prompt_file.write_text("You are a read-only agent.")
    events: list[AgentEvent] = []

    async def sink(event: AgentEvent) -> None:
        events.append(event)

    result = await provider.run(
        run_id=f"run-{scenario}",
        workspace=workspace,
        profile=profile,
        system_prompt_file=prompt_file,
        question="what is the answer?",
        cwd=tmp_path,
        sink=sink,
    )
    return result, events


async def test_normal_stream_json(tmp_path: Path, write_fake_claude: WriteFakeClaude) -> None:
    result, events = await _run(tmp_path, write_fake_claude, "normal")
    assert result == "the answer is 42"
    assert [e.type for e in events] == ["assistant.message", "job.completed"]


async def test_stderr_mixed_with_non_json_still_completes(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    result, events = await _run(tmp_path, write_fake_claude, "stderr_mixed_with_non_json")
    assert result == "done despite noise"
    assert "job.warning" in [e.type for e in events]
    assert "job.completed" in [e.type for e in events]


async def test_partial_line_without_result_raises(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    with pytest.raises(ClaudeCliError) as exc_info:
        await _run(tmp_path, write_fake_claude, "partial_line")
    assert exc_info.value.code == "RESULT_EVENT_MISSING"


async def test_max_turns_error_fails_job_with_reason(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    with pytest.raises(ClaudeCliError) as exc_info:
        await _run(tmp_path, write_fake_claude, "max_turns_error")
    assert "max turns" in exc_info.value.detail.lower()


async def test_rate_limit_error_is_classified(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    with pytest.raises(ClaudeCliError) as exc_info:
        await _run(tmp_path, write_fake_claude, "rate_limit_error")
    assert exc_info.value.code == "AGENT_RATE_LIMITED"


async def test_exit_code_1_preserves_stderr_detail(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    with pytest.raises(ClaudeCliError) as exc_info:
        await _run(tmp_path, write_fake_claude, "exit_code_1")
    assert exc_info.value.code == "PROCESS_EXIT_NONZERO"
    assert "boom: unexpected internal error" in exc_info.value.detail


async def test_missing_result_event_raises(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    with pytest.raises(ClaudeCliError) as exc_info:
        await _run(tmp_path, write_fake_claude, "missing_result_event")
    assert exc_info.value.code == "RESULT_EVENT_MISSING"


async def test_output_limit_exceeded(tmp_path: Path, write_fake_claude: WriteFakeClaude) -> None:
    with pytest.raises(ClaudeCliError) as exc_info:
        await _run(tmp_path, write_fake_claude, "huge_output", max_output_bytes=8192)
    assert exc_info.value.code == "OUTPUT_LIMIT_EXCEEDED"


async def test_hang_times_out_and_leaves_no_process(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    script = write_fake_claude("hang")
    provider, workspace, profile = _provider(script, timeout_seconds=0.5)
    prompt_file = tmp_path / "system-prompt.txt"
    prompt_file.write_text("x")

    with pytest.raises(TimeoutError):
        await provider.run(
            run_id="run-hang",
            workspace=workspace,
            profile=profile,
            system_prompt_file=prompt_file,
            question="q",
            cwd=tmp_path,
            sink=lambda e: asyncio.sleep(0),
        )
    assert provider._processes == {}


async def test_child_hang_terminates_entire_process_tree(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    pid_file = tmp_path / "child.pid"
    script = write_fake_claude("child_hang", child_pid_file=pid_file)
    provider, workspace, profile = _provider(script, timeout_seconds=1.5)
    prompt_file = tmp_path / "system-prompt.txt"
    prompt_file.write_text("x")

    with pytest.raises(TimeoutError):
        await provider.run(
            run_id="run-child-hang",
            workspace=workspace,
            profile=profile,
            system_prompt_file=prompt_file,
            question="q",
            cwd=tmp_path,
            sink=lambda e: asyncio.sleep(0),
        )

    for _ in range(20):
        if pid_file.exists():
            break
        await asyncio.sleep(0.1)
    assert pid_file.exists(), "fake_claude never recorded its child pid"
    child_pid = int(pid_file.read_text().strip())

    for _ in range(20):
        if not psutil.pid_exists(child_pid):
            break
        await asyncio.sleep(0.2)
    assert not psutil.pid_exists(child_pid), "grandchild process leaked after timeout"


async def test_cancel_terminates_running_process(
    tmp_path: Path, write_fake_claude: WriteFakeClaude
) -> None:
    script = write_fake_claude("hang")
    provider, workspace, profile = _provider(script, timeout_seconds=30.0)
    prompt_file = tmp_path / "system-prompt.txt"
    prompt_file.write_text("x")

    task = asyncio.create_task(provider.run(
        run_id="run-cancel",
        workspace=workspace,
        profile=profile,
        system_prompt_file=prompt_file,
        question="q",
        cwd=tmp_path,
        sink=lambda e: asyncio.sleep(0),
    ))
    for _ in range(50):
        if "run-cancel" in provider._processes:
            break
        await asyncio.sleep(0.05)
    assert "run-cancel" in provider._processes

    await provider.cancel("run-cancel")
    with pytest.raises(ClaudeCliError):
        await task
    assert provider._processes == {}
