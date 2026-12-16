#!/usr/bin/env python3
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pre-exec guard: refuse to start a command when the Slack app-level token is visible to it.

Usage::

    python guard_no_xapp.py [--] COMMAND [ARG ...]

The guard scans every environment variable value, every COMMAND argument, and the first bytes of any file named by an
environment variable ending in ``_FILE``. When a value starts with ``xapp-`` it prints the NAME of the offending
variable or argument position (never the value) and exits with status 78. Otherwise it replaces itself with COMMAND
through ``os.execvp``, so COMMAND becomes PID 1 of the container and receives ``SIGTERM`` directly.

Only the Slack bridge may hold an app-level token. The ingest worker is stock docpipe and has no such check of its
own, so the Slack Compose file wraps it with this script. The script uses the standard library only because it is
mounted into the worker container, where ``slack_kafka_contracts`` is not installed.
"""

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

APP_TOKEN_PREFIX = "xapp-"  # pragma: allowlist secret
EXIT_REFUSED = 78  # EX_CONFIG
EXIT_USAGE = 64  # EX_USAGE
_FILE_PEEK_BYTES = 64


def find_offenders(*, environ: Mapping[str, str], argv: Sequence[str]) -> list[str]:
    """Return the names of environment variables, argument positions and files that hold an app-level token."""
    offenders: list[str] = []
    for name in sorted(environ):
        value = environ[name]
        if _is_app_token(value):
            offenders.append(f"env {name}")
        elif name.endswith("_FILE") and _file_holds_app_token(value):
            offenders.append(f"file referenced by env {name}")
    offenders.extend(f"argument {index}" for index, arg in enumerate(argv, start=1) if _is_app_token(arg))
    return offenders


def main(argv: Sequence[str]) -> int:
    """Run the guard. Returns an exit status when it refuses; otherwise it does not return (exec)."""
    command = list(argv[1:])
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        sys.stderr.write("guard_no_xapp: usage: guard_no_xapp.py [--] COMMAND [ARG ...]\n")
        return EXIT_USAGE
    offenders = find_offenders(environ=os.environ, argv=command)
    if offenders:
        sys.stderr.write(
            "guard_no_xapp: refusing to start: a Slack app-level token was found in: "
            + ", ".join(offenders)
            + ". Only the bridge may hold it.\n"
        )
        return EXIT_REFUSED
    os.execvp(command[0], command)  # nosec B606 - exec of the configured worker command is the purpose
    return 0  # pragma: no cover - execvp does not return


def _is_app_token(value: str) -> bool:
    """Return True when ``value`` starts with the app-level token prefix."""
    return value.lstrip().startswith(APP_TOKEN_PREFIX)


def _file_holds_app_token(path: str) -> bool:
    """Return True when the file at ``path`` starts with the app-level token prefix (False when unreadable)."""
    try:
        with Path(path).open("rb") as handle:
            head = handle.read(_FILE_PEEK_BYTES)
    except OSError:
        return False
    return head.lstrip().startswith(APP_TOKEN_PREFIX.encode("ascii"))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
