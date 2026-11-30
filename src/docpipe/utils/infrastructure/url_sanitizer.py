# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Redact credentials from URLs before they reach a log line or an error message.

Pre-authenticated URLs, for example the Microsoft Graph ``@microsoft.graph.downloadUrl`` (``tempauth``),
AWS presigned URLs (``X-Amz-Signature``) and Azure SAS URLs (``sig``), carry the credential in the query
string. Scheme, host, path and non-sensitive parameters are kept so that logs stay useful.
"""

import re
from typing import Final
from urllib.parse import unquote_plus, urlsplit, urlunsplit

REDACTED: Final[str] = "***REDACTED***"

# Parameter names are compared lower-cased, with "-", "_" and "." removed. A name is sensitive when it
# equals one of the exact names or contains one of the keywords. "auth" is exact on purpose so that
# harmless names such as "author" and "authority" are kept.
_SENSITIVE_NAMES: Final[frozenset[str]] = frozenset(
    {"sig", "key", "code", "pwd", "jwt", "session", "sid", "auth", "authorization", "authcode", "authkey"}
)
_SENSITIVE_KEYWORDS: Final[tuple[str, ...]] = (
    "token",
    "tempauth",
    "secret",
    "password",
    "passwd",
    "credential",
    "signature",
    "apikey",
    "accesskey",
    "privatekey",
    "subscriptionkey",
    "sessionid",
)

# "&" can also appear HTML-escaped ("&amp;") or JSON-escaped ("\u0026", used by Go and some Microsoft services)
_PARAM_SEPARATOR: Final[re.Pattern[str]] = re.compile(r"(&amp;|\\u0026|&)", re.IGNORECASE)
# Parentheses are valid URL characters (e.g. "/report(final).pdf?tempauth=SECRET"): a balanced "(...)" group or a
# lone "(" is part of the URL, while an unbalanced ")" is treated as the closing character of the surrounding text
_URL_CHAR: Final[str] = r"(?:[^\s'\"<>()\[\]{}\\]|\([^\s'\"<>()\[\]{}\\]*\)|\(|\\u0026)"
_URL_IN_TEXT_PATTERN: Final[re.Pattern[str]] = re.compile(rf"https?://{_URL_CHAR}+", re.IGNORECASE)
_NESTED_URL_MARKER: Final[re.Pattern[str]] = re.compile(r"https?://", re.IGNORECASE)
# URLs nested in parameter values are followed this many levels; anything deeper is redacted as a whole
_MAX_NESTING_DEPTH: Final[int] = 5
# Microsoft Graph "/shares/u!<token>" carries the whole original URL, credentials included, as reversible base64url
_ENCODED_SHARE_SEGMENT: Final[re.Pattern[str]] = re.compile(r"(/shares/)u![^/?#]*", re.IGNORECASE)
# urllib3 and requests report connection failures as "with url: /path?query" without a scheme or host
_REQUEST_PATH_IN_TEXT_PATTERN: Final[re.Pattern[str]] = re.compile(rf"(with url: )({_URL_CHAR}+)")
# urllib3 DEBUG records carry the request target without a host: '"GET /path?query HTTP/1.1" 200', "Retry: /path?query"
# and "Redirecting /path?query -> /other?query"
_REQUEST_TARGET_PATTERN: Final[re.Pattern[str]] = re.compile(rf"(\"[A-Z]+ |Retry: |Redirecting |-> )(/{_URL_CHAR}*)")
# urllib3 retry records: "Incremented Retry for (url='/path?query'): ..." and
# "Retrying (...) after connection broken by '...': /path?query"
_RETRY_TARGET_PATTERN: Final[re.Pattern[str]] = re.compile(
    rf"((?:Incremented Retry for \(url=')|(?:after connection broken by '.*?': ))(/{_URL_CHAR}*)"
)


def is_sensitive_param_name(*, name: str) -> bool:
    """Return True when a URL parameter name indicates that its value is a credential."""
    normalized = re.sub(r"[-_.]", "", unquote_plus(name).lower())
    return normalized in _SENSITIVE_NAMES or any(keyword in normalized for keyword in _SENSITIVE_KEYWORDS)


def _redact_nested_urls(*, value: str, redact_value: str, depth: int) -> str:
    """Redact credentials in URLs nested in a parameter value, e.g. ``next=https://host/file?token=SECRET``."""
    if _NESTED_URL_MARKER.search(value):
        return _sanitize_text(text=value, redact_value=redact_value, depth=depth + 1)
    # A percent-encoded nested URL ("next=https%3A%2F%2Fhost%2Ffile%3Ftoken%3DSECRET") has to be decoded to be checked.
    # The decoded form is only used when it actually held a credential, so harmless values are logged unchanged.
    decoded = unquote_plus(value)
    if _NESTED_URL_MARKER.search(decoded):
        sanitized = _sanitize_text(text=decoded, redact_value=redact_value, depth=depth + 1)
        if sanitized != decoded:
            return sanitized
    return value


def _redact_params(*, params: str, redact_value: str, depth: int) -> str:
    """Redact the value of every credential parameter in an ``a=b&c=d`` query or fragment string."""
    pieces = _PARAM_SEPARATOR.split(params)
    # re.split with a capture group alternates parameters (even index) and separators (odd index)
    for index in range(0, len(pieces), 2):
        name, separator, value = pieces[index].partition("=")
        if not separator:
            continue
        if is_sensitive_param_name(name=name):
            pieces[index] = f"{name}={redact_value}"
        else:
            pieces[index] = f"{name}={_redact_nested_urls(value=value, redact_value=redact_value, depth=depth)}"
    return "".join(pieces)


def _sanitize_url(*, url: str, redact_value: str, depth: int) -> str:
    """Implementation of :func:`sanitize_url`; ``depth`` counts URLs nested inside parameter values."""
    if depth > _MAX_NESTING_DEPTH:
        # Fail closed: a URL nested this deeply is not legitimate, and recursing further could exhaust the stack
        return redact_value
    try:
        parts = urlsplit(url)
        host = parts.netloc.rpartition("@")[2]
        query = _redact_params(params=parts.query, redact_value=redact_value, depth=depth) if parts.query else ""
        fragment = (
            _redact_params(params=parts.fragment, redact_value=redact_value, depth=depth)
            if "=" in parts.fragment
            else ""
        )
        path = _ENCODED_SHARE_SEGMENT.sub(lambda match: match.group(1) + redact_value, parts.path)
        fragment = fragment or parts.fragment
        if (host, path, query, fragment) == (parts.netloc, parts.path, parts.query, parts.fragment):
            # Nothing was redacted: return the input untouched so that file paths ("C:\\data\\a.pdf") and URLs
            # are not normalized (scheme lower-cased, empty "?" dropped) just because they went through the sanitizer
            return url
        return urlunsplit((parts.scheme, host, path, query, fragment))
    except (ValueError, TypeError, AttributeError, RecursionError):
        # Used inside logging calls, so it must never raise: anything that cannot be parsed is replaced entirely
        return redact_value


def _sanitize_text(*, text: str, redact_value: str, depth: int) -> str:
    """Implementation of :func:`sanitize_urls_in_text`; ``depth`` counts URLs nested inside parameter values."""
    text = _URL_IN_TEXT_PATTERN.sub(
        lambda match: _sanitize_url(url=match.group(0), redact_value=redact_value, depth=depth), text
    )
    for pattern in (_REQUEST_PATH_IN_TEXT_PATTERN, _REQUEST_TARGET_PATTERN, _RETRY_TARGET_PATTERN):
        text = pattern.sub(
            lambda match: match.group(1) + _sanitize_url(url=match.group(2), redact_value=redact_value, depth=depth),
            text,
        )
    return text


def sanitize_url(url: str, *, redact_value: str = REDACTED) -> str:
    """
    Redact credentials from a URL so that it can be logged or placed in an error message.

    Embedded ``user:password@`` credentials are dropped, and the value of any query or fragment parameter
    that looks like a credential (``tempauth``, ``token``, ``sig``, ``X-Amz-Signature`` and similar) is replaced.
    URLs nested inside other parameter values (``?next=https://host/file?token=...``) are redacted too.
    The ``u!<base64url-encoded-url>`` segment of a Microsoft Graph ``/shares/`` path is replaced as well, because it
    is a reversible copy of the original URL.

    Args:
        url: A full URL or a path with a query string
        redact_value: The string to substitute for redacted values (default: "***REDACTED***")

    Returns:
        The URL with credentials redacted, or ``redact_value`` when the URL cannot be parsed
    """
    return _sanitize_url(url=url, redact_value=redact_value, depth=0)


def split_text_and_urls(*, text: str) -> list[tuple[str, bool]]:
    """
    Split free text into ``(segment, is_url)`` pieces so that URLs and surrounding text can be handled separately.

    Args:
        text: Text that may contain ``http(s)://`` URLs

    Returns:
        Consecutive segments whose concatenation equals ``text``; ``is_url`` is True for URL segments
    """
    segments: list[tuple[str, bool]] = []
    position = 0
    for match in _URL_IN_TEXT_PATTERN.finditer(text):
        if match.start() > position:
            segments.append((text[position : match.start()], False))
        segments.append((match.group(0), True))
        position = match.end()
    if position < len(text):
        segments.append((text[position:], False))
    return segments


def sanitize_urls_in_text(text: str, *, redact_value: str = REDACTED) -> str:
    """
    Redact credentials from every URL embedded in free text such as an exception message.

    Args:
        text: Text that may contain ``http(s)://`` URLs or ``with url: /path?query`` fragments
        redact_value: The string to substitute for redacted values (default: "***REDACTED***")

    Returns:
        The text with credentials in URLs redacted
    """
    return _sanitize_text(text=text, redact_value=redact_value, depth=0)
