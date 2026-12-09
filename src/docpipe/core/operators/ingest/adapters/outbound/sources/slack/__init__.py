# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Slack source adapter package."""

from .adapter import SlackSourceAdapter
from .config import SlackSourceConfig

__all__ = [
    "SlackSourceAdapter",
    "SlackSourceConfig",
]
