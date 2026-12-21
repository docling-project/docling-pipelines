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
    """Replace tokens, credentials, Bearer headers, and secret pairs in every log message."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Format the message, redact secrets, and let the record through."""
        record.msg = ErrorSanitizer.redact_secrets(text=record.getMessage())
        record.args = None
        return True


class JsonFormatter(logging.Formatter):
    """Format records as one JSON object per line: time, level, service, logger, message, extras, exception."""

    def __init__(self, *, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        """Return the JSON line for ``record`` with secrets redacted everywhere."""
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self._service,
            "logger": record.name,
            "message": ErrorSanitizer.redact_secrets(text=record.getMessage()),
        }
        for name, value in record.__dict__.items():
            if name not in _STANDARD_ATTRIBUTES:
                payload[name] = self._redact_value(value)
        if record.exc_info:
            payload["exception"] = ErrorSanitizer.redact_secrets(text=self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=True)

    @staticmethod
    def _redact_value(value: Any) -> Any:
        """Recursively redact secrets in extra attribute values while preserving JSON scalar types."""
        if isinstance(value, str):
            return ErrorSanitizer.redact_secrets(text=value)
        if isinstance(value, bool | int | float) or value is None:
            return value
        if isinstance(value, dict):
            return {
                ErrorSanitizer.redact_secrets(text=str(k)): JsonFormatter._redact_value(v) for k, v in value.items()
            }
        if isinstance(value, list | tuple):
            return [JsonFormatter._redact_value(item) for item in value]
        return ErrorSanitizer.redact_secrets(text=str(value))


def configure_logging(*, service: str, level: str = "INFO", stream: IO[str] | None = None) -> logging.Handler:
    """Install one redacting JSON handler on the root logger (replacing earlier handlers) and return it."""
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonFormatter(service=service))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        # Preserve pytest's caplog handler in tests while replacing every other handler.
        if getattr(existing, "__module__", "").startswith("_pytest."):
            continue
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level.upper())
    return handler
