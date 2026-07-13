from __future__ import annotations

import os
import time
import uuid


def uuid7() -> str:
    """Generate a time-ordered UUIDv7 (RFC 9562).

    docs/08_DATA_MODEL.md specifies UUIDv7 for the `jobs.id` column so job
    identifiers sort chronologically without a separate created_at index scan.
    """
    ts_ms = int(time.time() * 1000)
    raw = bytearray(ts_ms.to_bytes(6, "big") + os.urandom(10))
    raw[6] = (raw[6] & 0x0F) | 0x70  # version 7
    raw[8] = (raw[8] & 0x3F) | 0x80  # variant 10xxxxxx
    return str(uuid.UUID(bytes=bytes(raw)))
