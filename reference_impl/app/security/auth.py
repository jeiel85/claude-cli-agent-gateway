from __future__ import annotations

import hashlib
import hmac
import secrets

# docs/07_SECURITY_MODEL.md #6: no new third-party crypto dependency; PBKDF2-HMAC-SHA256
# is stdlib-only and adequate for a single-owner password. 600_000 iterations follows the
# OWASP 2023 minimum recommendation for PBKDF2-SHA256.
_ALGORITHM = "pbkdf2_sha256"
_DEFAULT_ITERATIONS = 600_000


def hash_password(password: str, *, iterations: int = _DEFAULT_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{_ALGORITHM}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time verification. Returns False (never raises) for a malformed hash
    so a corrupt/missing config value fails closed instead of crashing the request."""
    try:
        algorithm, iterations_text, salt_hex, digest_hex = encoded.split("$")
        if algorithm != _ALGORITHM:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations_text)
        )
        return hmac.compare_digest(actual.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def generate_token() -> str:
    """A high-entropy opaque token (256 bits), used directly as a session or CSRF
    cookie value. Unguessable on its own, so unlike a JWT it needs no signing."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """SHA-256 of a session token. Sessions are stored keyed by this hash, not the raw
    token, so a leaked DB row (or backup) cannot be replayed as a cookie."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
