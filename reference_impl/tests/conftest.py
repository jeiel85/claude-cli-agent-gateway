from __future__ import annotations

from pathlib import Path
from typing import Protocol

import pytest

_FAKE_CLAUDE_SRC = (Path(__file__).parent / "fake_claude.py").read_text(encoding="utf-8")


class WriteFakeClaude(Protocol):
    def __call__(self, scenario: str, *, child_pid_file: Path | None = None) -> Path: ...


@pytest.fixture
def write_fake_claude(tmp_path: Path) -> WriteFakeClaude:
    """Materialize tests/fake_claude.py with a scenario baked in (see that
    file's docstring for why this uses text substitution rather than env vars)."""

    def _write(scenario: str, *, child_pid_file: Path | None = None) -> Path:
        text = _FAKE_CLAUDE_SRC.replace('SCENARIO = "normal"', f"SCENARIO = {scenario!r}")
        if child_pid_file is not None:
            text = text.replace("CHILD_PID_FILE = None", f"CHILD_PID_FILE = {str(child_pid_file)!r}")
        script = tmp_path / f"fake_claude_{scenario}.py"
        script.write_text(text, encoding="utf-8")
        return script

    return _write
