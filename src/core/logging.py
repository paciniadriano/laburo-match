"""JSON logs to stdout.

In a container the app writes to stdout and the platform collects it; one JSON object per line
can be filtered without parsing free text. Only the message and the fields passed explicitly
(`extra={...}`) are written, plus the fields of the tool call the line was written in
(`log_fields`): its correlation id, the tool and the Opik trace id, so every line of one call
can be found together, and next to its trace. Emails are masked as a last line of defense:
logs must carry no PII.
"""

import json
import logging
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from src.core import clock

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Attributes every LogRecord has; anything else came from `extra=` and is ours to print.
_STANDARD_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}
# The current call's fields. A context variable, like the Opik trace: every task a call starts
# with `asyncio.gather` copies it, so a screening worker's lines carry its call's id too.
_call_fields: ContextVar[dict[str, str] | None] = ContextVar("log_call_fields", default=None)


@contextmanager
def log_fields(**fields: str) -> Iterator[None]:
    """Add `fields` to every line logged inside the block (nested blocks add to the outer)."""
    token = _call_fields.set((_call_fields.get() or {}) | fields)
    try:
        yield
    finally:
        _call_fields.reset(token)


def _redact(value: Any) -> Any:
    return _EMAIL.sub("[email]", value) if isinstance(value, str) else value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": clock.now().isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact(record.getMessage()),
        }
        payload.update(_call_fields.get() or {})
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS:
                payload[key] = _redact(value)
        if record.exc_info:
            # Full detail stays server-side; the host only ever sees a masked error.
            payload["exception"] = _redact(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Send every log of the process to stdout as JSON (replaces existing handlers)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # httpx logs every request at INFO with its whole URL, and SerpApi takes its key in the
    # query string; the requests that matter are already measured (model spans, search funnel).
    logging.getLogger("httpx").setLevel(logging.WARNING)
