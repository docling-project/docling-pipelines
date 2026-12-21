# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Startup guard that keeps the Slack app-level token out of the router and the answerer.

Only the bridge may hold an ``xapp-`` token. The router and the answerer call :func:`assert_no_app_token` with their
configuration at startup and exit when it raises. The error names the offending configuration keys, never the values.
"""

import os
import stat
from collections.abc import Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import Any

from slack_kafka_contracts.constants import APP_TOKEN_PREFIX

_FILE_PEEK_BYTES = 64


class AppTokenConfiguredError(RuntimeError):
    """Raised when a configuration holds a value with the Slack app-level token prefix."""


def find_app_token_keys(config: Mapping[str, Any]) -> list[str]:
    """Return the sorted dotted key paths whose value (or referenced ``*_FILE``) starts with ``xapp-``.

    Values are never included in the returned paths.

    Args:
        config: Configuration mapping to inspect recursively across nested mappings, sequences, and sets.

    Returns:
        Sorted, deduplicated list of dotted key paths naming offending configuration entries.
    """
    return sorted(
        {
            path
            for path, value in _walk(value=config, prefix="")
            if _is_app_token(value)
            or (_is_file_key(path) and isinstance(value, str | os.PathLike) and _file_holds_app_token(value))
        }
    )


def assert_no_app_token(config: Mapping[str, Any] | None = None) -> None:
    """Raise :class:`AppTokenConfiguredError` when any value in ``config`` starts with ``xapp-``.

    The error message lists the offending key names only, so it is safe to log.

    Args:
        config: Configuration to check, including nested mappings, sequences, sets, and ``*_FILE`` secret paths.
            Defaults to ``os.environ``.

    Raises:
        AppTokenConfiguredError: One or more configuration keys (or referenced ``*_FILE`` secrets) carry an
            ``xapp-`` token.
    """
    keys = find_app_token_keys(os.environ if config is None else config)
    if keys:
        msg = f"Slack app-level token found in configuration key(s): {', '.join(keys)}. Only the bridge may hold it."
        raise AppTokenConfiguredError(msg)


def _walk(*, value: object, prefix: str) -> Iterator[tuple[str, object]]:
    """Yield ``(dotted_path, leaf)`` pairs for every leaf of a nested mapping, sequence, or set."""
    if isinstance(value, Mapping):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from _walk(value=child, prefix=path)
    elif isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        for index, child in enumerate(value):
            yield from _walk(value=child, prefix=f"{prefix}[{index}]")
    elif isinstance(value, AbstractSet):
        for child in value:
            yield from _walk(value=child, prefix=prefix)
    else:
        yield prefix, value


def _is_app_token(value: object) -> bool:
    """Return True when ``value`` is a string or bytes value that starts with the app-level token prefix."""
    if isinstance(value, bytes | bytearray):
        return bytes(value).lstrip().startswith(APP_TOKEN_PREFIX.encode("ascii"))
    return isinstance(value, str) and value.lstrip().startswith(APP_TOKEN_PREFIX)


def _is_file_key(path: str) -> bool:
    """Return True when the final key segment of ``path`` ends with ``_file`` (case-insensitive)."""
    segment = path.rsplit(".", 1)[-1].split("[", 1)[0]
    return segment.lower().endswith("_file")


def _file_holds_app_token(path: str | os.PathLike[Any]) -> bool:
    """Return True when ``path`` is a regular file starting with ``xapp-`` (False for missing, unreadable, or special files)."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError):
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        head = os.read(fd, _FILE_PEEK_BYTES)
    except OSError:
        return False
    finally:
        os.close(fd)
    return head.lstrip().startswith(APP_TOKEN_PREFIX.encode("ascii"))
