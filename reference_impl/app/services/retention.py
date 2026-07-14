from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from app.db import Database

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetentionReport:
    diagnostics_cleared: int
    content_cleared: int
    jobs_deleted: int
    sessions_deleted: int


async def run_retention_cleanup(
    db: Database,
    *,
    diagnostics_days: int,
    content_days: int,
    metadata_days: int,
) -> RetentionReport:
    """docs/07_SECURITY_MODEL.md #7 retention windows, applied as three
    progressively wider cutoffs on the same `jobs`/`job_events` rows: stderr
    diagnostics go first (7d default), then question/result content including
    events (30d), then the row itself once even its metadata is stale (90d).
    """
    now = datetime.now(UTC)

    def _cutoff(days: int) -> str:
        return (now - timedelta(days=days)).isoformat()

    report = RetentionReport(
        diagnostics_cleared=await db.clear_diagnostics_before(_cutoff(diagnostics_days)),
        content_cleared=await db.clear_content_before(_cutoff(content_days)),
        jobs_deleted=await db.delete_jobs_before(_cutoff(metadata_days)),
        sessions_deleted=await db.delete_expired_sessions(now.isoformat()),
    )
    logger.info("retention cleanup completed", extra=asdict(report))
    return report
