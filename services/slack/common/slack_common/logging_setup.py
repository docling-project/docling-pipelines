# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Structured (JSON line) logging with token redaction for the Slack services."""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import IO, Any

from slack_common.error_sanitizer import ErrorSanitizer

_STANDARD_ATTRIBUTES = frozenset(
    logging.LogRecord(name="x", level=0, pathname="", lineno=0, msg="", args=(), exc_info=None).__dict__
) | {"message", "asctime", "taskName"}


class RedactingFilter(logging.Filter):
    """Replace Slack, API, and JWT-shaped tokens (``xapp-``, ``xox*-``, ``sk-``, ...) in every log message."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Format the message, redact it, and let the record through."""
        record.msg = ErrorSanitizer.redact_tokens(text=record.getMessage())
        record.args = None
        return True


class JsonFormatter(logging.Formatter):
    """Format records as one JSON object per line: time, level, service, logger, message, extras, exception."""

    def __init__(self, *, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        """Return the JSON line for ``record`` with tokens redacted everywhere."""
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self._service,
            "logger": record.name,
            "message": ErrorSanitizer.redact_tokens(text=record.getMessage()),
        }
        for name, value in record.__dict__.items():
            if name not in _STANDARD_ATTRIBUTES:
                payload[name] = ErrorSanitizer.redact_tokens(text=value) if isinstance(value, str) else value
        if record.exc_info:
            payload["exception"] = ErrorSanitizer.redact_tokens(text=self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=True)


def configure_logging(*, service: str, level: str = "INFO", stream: IO[str] | None = None) -> logging.Handler:
    """Install one redacting JSON handler on the root logger (replacing earlier handlers) and return it."""
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonFormatter(service=service))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level.upper())
    return handler
