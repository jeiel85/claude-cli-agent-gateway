from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.db import Database
from app.security.auth import generate_token, hash_token


@dataclass(frozen=True)
class Session:
    user_id: str
    expires_at: str


class SessionStore:
    """Server-side session records keyed by a hash of an opaque cookie token.

    Chosen over a stateless signed cookie (e.g. a JWT) so a session can be revoked
    immediately on logout instead of only expiring - see docs/13 GOAL 9 and the
    admin session visibility docs/11_OBSERVABILITY_AND_OPERATIONS.md #5 anticipates.
    """

    def __init__(self, db: Database, *, ttl_hours: float) -> None:
        self.db = db
        self.ttl_hours = ttl_hours

    async def create(self, user_id: str) -> str:
        token = generate_token()
        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=self.ttl_hours)
        await self.db.insert_session(
            session_id=hash_token(token),
            user_id=user_id,
            created_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
        )
        return token

    async def resolve(self, token: str) -> Session | None:
        row = await self.db.get_session(hash_token(token))
        if row is None or row["revoked_at"] is not None:
            return None
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC):
            return None
        return Session(user_id=row["user_id"], expires_at=row["expires_at"])

    async def revoke(self, token: str) -> None:
        await self.db.revoke_session(hash_token(token), datetime.now(UTC).isoformat())
