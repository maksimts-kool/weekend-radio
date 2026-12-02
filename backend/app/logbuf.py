"""Keeps the most recent log lines in memory for the control panel."""

from __future__ import annotations

import logging
import time
from collections import deque

_lines: deque[dict] = deque(maxlen=600)


class BufferHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            _lines.append(
                {
                    "t": record.created,
                    "level": record.levelname,
                    "name": record.name.removeprefix("radio."),
                    "msg": record.getMessage(),
                }
            )
        except Exception:  # never let logging break the app
            pass


def setup_logging() -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    root.addHandler(BufferHandler())
    for noisy in ("httpx", "urllib3", "asyncio", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def recent(since: float = 0.0, limit: int = 300) -> list[dict]:
    items = [x for x in _lines if x["t"] > since]
    return items[-limit:]


def now() -> float:
    return time.time()
