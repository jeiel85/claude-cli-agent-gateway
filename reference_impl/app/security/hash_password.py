"""Generate a PBKDF2 hash for the `AGENT_GATEWAY_AUTH__OWNER_PASSWORD_HASH`
environment variable (see docs/13_IMPLEMENTATION_GOALS.md GOAL 9).

Usage:
    python -m app.security.hash_password
"""

from __future__ import annotations

import getpass

from app.security.auth import hash_password


def main() -> None:
    password = getpass.getpass("Owner password: ")
    if not password:
        raise SystemExit("password must not be empty")
    if getpass.getpass("Confirm password: ") != password:
        raise SystemExit("passwords do not match")
    print(hash_password(password))


if __name__ == "__main__":
    main()
