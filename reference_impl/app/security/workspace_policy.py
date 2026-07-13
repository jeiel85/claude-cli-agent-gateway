from __future__ import annotations

import os
from pathlib import Path

from app.models import Workspace


class WorkspacePolicyError(ValueError):
    pass


def _norm(path: Path) -> str:
    value = str(path.resolve(strict=True))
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
        if not root.resolve(strict=True).is_dir():
            raise WorkspacePolicyError(f"not a directory: {root}")
    return workspace


def ensure_under_roots(candidate: Path, workspace: Workspace) -> Path:
    resolved = candidate.resolve(strict=True)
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
