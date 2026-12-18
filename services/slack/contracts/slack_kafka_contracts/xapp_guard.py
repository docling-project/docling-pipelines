# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Startup guard that keeps the Slack app-level token out of the router and the answerer.

Only the bridge may hold an ``xapp-`` token. The router and the answerer call :func:`assert_no_app_token` with their
configuration at startup and exit when it raises. The error names the offending configuration keys, never the values.
"""

import os
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from slack_kafka_contracts.constants import APP_TOKEN_PREFIX


class AppTokenConfiguredError(RuntimeError):
    """Raised when a configuration holds a value with the Slack app-level token prefix."""


def find_app_token_keys(config: Mapping[str, Any]) -> list[str]:
    """Return the dotted key paths whose string value starts with ``xapp-`` (values are never returned)."""
    return sorted(path for path, value in _walk(config, prefix="") if _is_app_token(value))


def assert_no_app_token(config: Mapping[str, Any] | None = None) -> None:
    """Raise :class:`AppTokenConfiguredError` when any value in ``config`` starts with ``xapp-``.

    Args:
        config: Configuration to check, including nested mappings and sequences. Defaults to ``os.environ``.

    The error message lists the offending key names only, so it is safe to log.
    """
    keys = find_app_token_keys(os.environ if config is None else config)
    if keys:
        msg = f"Slack app-level token found in configuration key(s): {', '.join(keys)}. Only the bridge may hold it."
        raise AppTokenConfiguredError(msg)


def _walk(value: Any, *, prefix: str) -> Iterator[tuple[str, Any]]:
    """Yield ``(dotted_path, leaf)`` pairs for every leaf of a nested mapping or sequence."""
    if isinstance(value, Mapping):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from _walk(child, prefix=path)
    elif isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        for index, child in enumerate(value):
            yield from _walk(child, prefix=f"{prefix}[{index}]")
    else:
        yield prefix, value


def _is_app_token(value: Any) -> bool:
    """Return True when ``value`` is a string or bytes value that starts with the app-level token prefix."""
    if isinstance(value, bytes | bytearray):
        return bytes(value).lstrip().startswith(APP_TOKEN_PREFIX.encode("ascii"))
    return isinstance(value, str) and value.lstrip().startswith(APP_TOKEN_PREFIX)
