from __future__ import annotations

from typing import Any

from app.db import Database
from app.security.workspace_policy import WorkspacePolicyError, validate_workspace
from app.services.claude_cli import ClaudeCliProvider
from app.services.job_manager import JobManager

# docs/11_OBSERVABILITY_AND_OPERATIONS.md #3: readiness checks DB connectivity,
# the queue worker, the CLI executable/version, and the workspace registry - not
# a live inference smoke test (that stays a manual "Agent verify" admin action).


async def check_readiness(
    database: Database, manager: JobManager, provider: ClaudeCliProvider
) -> dict[str, Any]:
    checks: dict[str, bool] = {}

    try:
        await database.conn.execute("SELECT 1")
        checks["database"] = True
    except Exception:
        checks["database"] = False

    checks["worker"] = manager.worker_task is not None and not manager.worker_task.done()

    try:
        provider.resolve_executable()
        checks["claude_executable"] = True
    except Exception:
        checks["claude_executable"] = False

    checks["claude_version"] = manager.agent_ready

    workspace_errors: dict[str, str] = {}
    for workspace_id, workspace in manager.workspaces.items():
        try:
            validate_workspace(workspace)
        except WorkspacePolicyError as exc:
            workspace_errors[workspace_id] = str(exc)
    checks["workspaces"] = not workspace_errors

    ready = all(checks.values())
    result: dict[str, Any] = {"status": "ok" if ready else "degraded", "checks": checks}
    if workspace_errors:
        result["workspace_errors"] = workspace_errors
    if not checks["claude_version"] and manager.agent_ready_error:
        result["claude_error"] = manager.agent_ready_error
    return result
