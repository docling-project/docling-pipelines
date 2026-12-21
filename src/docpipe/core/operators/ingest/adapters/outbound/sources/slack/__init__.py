# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Slack source adapter package."""

from .adapter import SlackRateLimitError, SlackSourceAdapter
from .config import SlackSourceConfig
from .reference_parser import ParsedSlackReference, SlackReferenceParser

__all__ = [
    "ParsedSlackReference",
    "SlackRateLimitError",
    "SlackReferenceParser",
    "SlackSourceAdapter",
    "SlackSourceConfig",
]
