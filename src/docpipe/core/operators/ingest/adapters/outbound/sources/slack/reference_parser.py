# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Backward-compatible re-export of shared Slack reference parser symbols."""

from docpipe.utils.operators.slack_reference import (
    CHANNEL_ID_PATTERN,
    FILE_ID_PATTERN,
    SLACK_TS_PATTERN,
    VALID_KINDS,
    ParsedSlackReference,
    SlackReferenceParser,
)

__all__ = [
    "CHANNEL_ID_PATTERN",
    "FILE_ID_PATTERN",
    "SLACK_TS_PATTERN",
    "VALID_KINDS",
    "ParsedSlackReference",
    "SlackReferenceParser",
]
