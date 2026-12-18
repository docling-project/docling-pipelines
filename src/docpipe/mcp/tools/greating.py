# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""MCP smoke tool handler: greating."""

from datetime import UTC, datetime


def handle_greating() -> str:
    """Return hello world with the current UTC date and time."""
    now = datetime.now(UTC).isoformat()
    return f"Hello, world! Current date and time: {now}"
