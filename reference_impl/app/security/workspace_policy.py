from __future__ import annotations

import os
import re
from pathlib import Path

from app.config import WorkspaceSettings
from app.models import Workspace


class WorkspacePolicyError(ValueError):
    pass


def _norm(path: Path) -> str:
    try:
        value = str(path.resolve(strict=True))
    except OSError as exc:
        raise WorkspacePolicyError(f"cannot resolve path: {path}") from exc
    return os.path.normcase(value)


def validate_workspace(workspace: Workspace) -> Workspace:
    if not workspace.roots:
        raise WorkspacePolicyError("workspace has no roots")
    seen: set[str] = set()
    for root in workspace.roots:
        normalized = _norm(root)
        if normalized in seen:
            raise WorkspacePolicyError(f"duplicate root: {root}")
        seen.add(normalized)
        try:
            is_dir = root.resolve(strict=True).is_dir()
        except OSError as exc:
            raise WorkspacePolicyError(f"cannot resolve path: {root}") from exc
        if not is_dir:
            raise WorkspacePolicyError(f"not a directory: {root}")
    return workspace


def ensure_under_roots(candidate: Path, workspace: Workspace) -> Path:
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise WorkspacePolicyError(f"cannot resolve path: {candidate}") from exc
    candidate_norm = _norm(resolved)
    for root in workspace.roots:
        root_norm = _norm(root)
        try:
            common = os.path.commonpath([candidate_norm, root_norm])
        except ValueError:
            continue
        if common == root_norm:
            return resolved
    raise WorkspacePolicyError("path is outside registered workspace roots")


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a gitignore-style glob (supporting '**') to a regex.

    '**/x' matches 'x' at any depth including the root, mirroring the
    denied_globs patterns documented in docs/07_SECURITY_MODEL.md.
    """
    normalized = pattern.replace("\\", "/")
    out: list[str] = []
    i, n = 0, len(normalized)
    while i < n:
        if normalized[i : i + 3] == "**/":
            out.append("(?:.*/)?")
            i += 3
        elif normalized[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif normalized[i] == "*":
            out.append("[^/]*")
            i += 1
        elif normalized[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(normalized[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE)


def is_denied(relative_path: str, workspace: Workspace) -> bool:
    normalized = relative_path.replace("\\", "/").lstrip("/")
    return any(_glob_to_regex(pattern).match(normalized) for pattern in workspace.denied_globs)


def load_workspaces(settings_workspaces: tuple[WorkspaceSettings, ...]) -> dict[str, Workspace]:
    registry: dict[str, Workspace] = {}
    for item in settings_workspaces:
        workspace = validate_workspace(
            Workspace(
                id=item.id,
                name=item.name,
                roots=tuple(Path(root) for root in item.roots),
                denied_globs=item.denied_globs,
            )
        )
        registry[workspace.id] = workspace
    return registry
