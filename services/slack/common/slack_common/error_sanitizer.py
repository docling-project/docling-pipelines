# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Independent error sanitizer for text that leaves a Slack service (dead-letter headers and Slack replies).

The services must not import ``docpipe``, so this module carries its own copy of the ordered rule table that core's
dead-letter helper follows. Output contains no paths, URIs, credentials, tokens, hosts, or stack traces, is at most
``MAX_MESSAGE_BYTES`` UTF-8 bytes, is ASCII-only, and sanitizing it again changes nothing.
"""

import re

MAX_MESSAGE_BYTES = 512
_ELLIPSIS = "..."

_TRACE_LINE_PREFIXES = ("Traceback", 'File "')
_TRACE_FRAME_PREFIX = "  at "
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"

_URI_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]*://\S+")
_USERINFO_RE = re.compile(r"[^\s:@/]+:[^\s@/]+@[^\s/]+")
_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|x-api-key|api[-_]?key|cookie|set-cookie)\s*[:=]\s*[^\r\n]+"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}")
_TOKEN_SHAPE_RES = (
    re.compile(r"\bxapp-[A-Za-z0-9-]+"),
    re.compile(r"\bxox[abprse]-[A-Za-z0-9-]+"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}"),
    re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*"),
)
_SECRET_PAIR_RE = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|credential|sasl[._]password)\b\s*[:=]\s*\S+")
_OPAQUE_RE = re.compile(rf"\b(?!{_UUID}\b)[A-Za-z0-9+/_\-]{{32,}}={{0,2}}\b")
_IPV4_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?\b")
_IPV6_RE = re.compile(r"\[[0-9a-fA-F:]+\](?::\d{1,5})?")
_HOST_PORT_RE = re.compile(r"\b(?:[A-Za-z0-9-]+\.)*[A-Za-z][A-Za-z0-9-]*:\d{2,5}\b")
_POSIX_PATH_RE = re.compile(r"(?:/[\w.\-@+]+){2,}")
_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s]+")
_CONTROL_OR_NON_ASCII_RE = re.compile(r"[\x00-\x1f\x7f]|[^\x00-\x7f]")


class ErrorSanitizer:
    """Turn an exception or message into text that is safe to publish."""

    @staticmethod
    def sanitize_class(error: BaseException) -> str:
        """Return the exception class name only, never anything derived from the message."""
        return type(error).__name__

    @staticmethod
    def fallback(error: BaseException) -> str:
        """Return the fixed text used when nothing safe can be derived from the message."""
        return f"{type(error).__name__}: error details withheld"

    @staticmethod
    def sanitize_message(error: BaseException) -> str:
        """Return the sanitized message of ``error``, or the fixed fallback when nothing remains."""
        cleaned = ErrorSanitizer.sanitize_text(text=str(error))
        return cleaned or ErrorSanitizer.fallback(error)

    @staticmethod
    def sanitize_text(*, text: str) -> str:
        """Apply the ordered rule table (first line only, redactions, ASCII only, byte cap) to ``text``."""
        line = ErrorSanitizer._first_line(text=text)
        for pattern, replacement in _REDACTIONS:
            line = pattern.sub(replacement, line)
        line = _CONTROL_OR_NON_ASCII_RE.sub("", line).strip()
        return ErrorSanitizer._cap_bytes(text=line)

    @staticmethod
    def redact_tokens(*, text: str) -> str:
        """Replace Slack, API, and JWT-shaped tokens in free text (used by the log filter, which keeps all lines)."""
        for pattern in _TOKEN_SHAPE_RES:
            text = pattern.sub("<token>", text)
        return text

    @staticmethod
    def redact_secrets(*, text: str) -> str:
        """Replace tokens, URI userinfo, authorization headers, Bearer tokens, and secret pairs across all lines."""
        for pattern, replacement in _SECRET_REDACTIONS:
            text = pattern.sub(replacement, text)
        return text

    @staticmethod
    def _first_line(*, text: str) -> str:
        """Return the first non-empty line that is not part of a stack trace."""
        for line in re.split(r"\r?\n", text):
            stripped = line.strip()
            is_trace = line.startswith(_TRACE_FRAME_PREFIX) or stripped.startswith(_TRACE_LINE_PREFIXES)
            if stripped and not is_trace:
                return stripped
        return ""

    @staticmethod
    def _cap_bytes(*, text: str) -> str:
        """Truncate to ``MAX_MESSAGE_BYTES`` UTF-8 bytes (ASCII here) and end with an ellipsis when cut."""
        if len(text.encode("utf-8")) <= MAX_MESSAGE_BYTES:
            return text
        keep = MAX_MESSAGE_BYTES - len(_ELLIPSIS)
        return text.encode("utf-8")[:keep].decode("utf-8", errors="ignore") + _ELLIPSIS


def _build_redactions() -> tuple[tuple["re.Pattern[str]", str], ...]:
    """Return the ordered (pattern, replacement) pairs for rules 1 to 10 of the contract."""
    rules: list[tuple[re.Pattern[str], str]] = [
        (_URI_RE, "<uri>"),
        (_USERINFO_RE, "<credential>"),
        (_AUTH_HEADER_RE, r"\1=<redacted>"),
        (_BEARER_RE, r"\1 <redacted>"),
        *((pattern, "<token>") for pattern in _TOKEN_SHAPE_RES),
        (_SECRET_PAIR_RE, r"\1=<redacted>"),
        (_OPAQUE_RE, "<opaque>"),
        (_IPV4_RE, "<host>"),
        (_IPV6_RE, "<host>"),
        (_HOST_PORT_RE, "<host>"),
        (_POSIX_PATH_RE, "<path>"),
        (_WINDOWS_PATH_RE, "<path>"),
    ]
    return tuple(rules)


_SECRET_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_USERINFO_RE, "<credential>"),
    (_AUTH_HEADER_RE, r"\1=<redacted>"),
    (_BEARER_RE, r"\1 <redacted>"),
    *((pattern, "<token>") for pattern in _TOKEN_SHAPE_RES),
    (_SECRET_PAIR_RE, r"\1=<redacted>"),
)
_REDACTIONS = _build_redactions()
