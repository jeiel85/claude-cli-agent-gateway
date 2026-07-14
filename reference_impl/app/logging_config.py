from __future__ import annotations

import json
import logging
import logging.handlers
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED:
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO", *, log_dir: str | None = None, backup_days: int = 7) -> None:
    """docs/10_WINDOWS_DEPLOYMENT.md #3 lists log rotation as a service wrapper
    (NSSM/WinSW) responsibility; `log_dir` additionally rotates in-process
    (docs/13 GOAL 10) so the app is self-sufficient without one."""
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_dir:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.TimedRotatingFileHandler(
                Path(log_dir) / "gateway.log",
                when="midnight",
                backupCount=backup_days,
                encoding="utf-8",
            )
        )
    for handler in handlers:
        handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    # Close the previous handlers' underlying streams/file descriptors before
    # dropping them - `.clear()` alone would just leak them (relevant whenever
    # this is called more than once in one process, e.g. tests reloading
    # app.main, or any future hot-reload of config).
    for old_handler in root.handlers:
        old_handler.close()
    root.handlers.clear()
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level.upper())
