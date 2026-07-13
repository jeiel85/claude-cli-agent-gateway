from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.models import Workspace
from app.security.workspace_policy import (
    WorkspacePolicyError,
    ensure_under_roots,
    is_denied,
    validate_workspace,
)


def test_validate_workspace_accepts_existing_dir(tmp_path: Path) -> None:
    workspace = Workspace(id="ws", name="WS", roots=(tmp_path,))
    assert validate_workspace(workspace).roots == (tmp_path,)


def test_validate_workspace_rejects_missing_root(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    workspace = Workspace(id="ws", name="WS", roots=(missing,))
    with pytest.raises(WorkspacePolicyError):
        validate_workspace(workspace)


def test_validate_workspace_rejects_file_root(tmp_path: Path) -> None:
    file_path = tmp_path / "file.txt"
    file_path.write_text("x")
    workspace = Workspace(id="ws", name="WS", roots=(file_path,))
    with pytest.raises(WorkspacePolicyError):
        validate_workspace(workspace)


def test_validate_workspace_rejects_duplicate_roots(tmp_path: Path) -> None:
    workspace = Workspace(id="ws", name="WS", roots=(tmp_path, tmp_path))
    with pytest.raises(WorkspacePolicyError):
        validate_workspace(workspace)


def test_ensure_under_roots_accepts_nested_path(tmp_path: Path) -> None:
    nested = tmp_path / "src" / "file.py"
    nested.parent.mkdir()
    nested.write_text("x")
    workspace = Workspace(id="ws", name="WS", roots=(tmp_path,))
    assert ensure_under_roots(nested, workspace) == nested.resolve()


def test_ensure_under_roots_rejects_sibling_directory(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir()
    outside.write_text("x")
    workspace = Workspace(id="ws", name="WS", roots=(root,))
    with pytest.raises(WorkspacePolicyError):
        ensure_under_roots(outside, workspace)


def test_ensure_under_roots_rejects_dot_dot_traversal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    workspace = Workspace(id="ws", name="WS", roots=(root,))
    traversal_path = root / ".." / "outside.txt"
    with pytest.raises(WorkspacePolicyError):
        ensure_under_roots(traversal_path, workspace)


def test_ensure_under_roots_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("x")
    link = root / "escape"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted in this environment")
    workspace = Workspace(id="ws", name="WS", roots=(root,))
    with pytest.raises(WorkspacePolicyError):
        ensure_under_roots(link / "secret.txt", workspace)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (".env", True),
        ("nested/.env", True),
        ("secrets/token.json", True),
        ("a/b/secrets/token.json", True),
        ("cert.pem", True),
        ("src/main.py", False),
        ("README.md", False),
    ],
)
def test_is_denied_matches_expected_patterns(path: str, expected: bool) -> None:
    workspace = Workspace(
        id="ws",
        name="WS",
        roots=(Path("."),),
        denied_globs=("**/.env", "**/secrets/**", "**/*.pem"),
    )
    assert is_denied(path, workspace) is expected
