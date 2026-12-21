# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared Slack reference parser and validation patterns.

Used by SlackSourceAdapter, VectorDBOperator delete mode, and MilvusAdapter
predicate validation so all components enforce identical reference semantics.
"""

import re
from dataclasses import dataclass
from typing import ClassVar
from urllib.parse import parse_qs

CHANNEL_ID_PATTERN = re.compile(r"\A[CG][A-Z0-9]+\Z")
SLACK_TS_PATTERN = re.compile(r"\A\d+\.\d+\Z")
FILE_ID_PATTERN = re.compile(r"\A[A-Za-z0-9_-]+\Z")
VALID_KINDS = frozenset({"message", "file", "thread"})


@dataclass(frozen=True)
class ParsedSlackReference:
    """Structured representation of a parsed Slack reference URI."""

    NO_REFERENCES: ClassVar[tuple[str, ...]] = ("key",)

    channel_id: str
    kind: str
    key: str
    thread_ts: str | None = None

    @property
    def source_id(self) -> str:
        """Return the normalized source identifier without query parameters."""
        return f"slack://{self.channel_id}/{self.kind}/{self.key}"


class SlackReferenceParser:
    """Parser and validator for Slack reference URIs (e.g. slack://<channel_id>/<kind>/<key>)."""

    CHANNEL_ID_RE = CHANNEL_ID_PATTERN
    SLACK_TS_RE = SLACK_TS_PATTERN
    FILE_ID_RE = FILE_ID_PATTERN
    KINDS = VALID_KINDS

    @staticmethod
    def parse(*, reference: str) -> ParsedSlackReference:
        """Parse and validate a Slack reference URI.

        Grammar: slack://<channel_id>/<kind>/<key>[?thread_ts=<parent_ts>]

        Args:
            reference: Slack reference URI string.

        Returns:
            ParsedSlackReference with normalized fields and optional thread_ts hint.

        Raises:
            ValueError: If the URI format, channel_id, kind, timestamp, or query is invalid.
        """
        cleaned = (reference or "").strip()
        uri_without_query, _, query_str = cleaned.partition("?")

        if not uri_without_query.startswith("slack://"):
            raise ValueError(f"Invalid Slack reference (must start with 'slack://'): '{uri_without_query}'")

        after_scheme = uri_without_query[len("slack://") :]
        parts = after_scheme.split("/")

        if len(parts) != 3 or any(not p for p in parts):
            raise ValueError(f"Invalid Slack reference structure: '{uri_without_query}'")

        channel_id, kind, key = parts[0], parts[1], parts[2]

        if not SlackReferenceParser.CHANNEL_ID_RE.match(channel_id):
            raise ValueError(f"Invalid Slack channel identifier in reference: '{channel_id}'")

        if kind not in SlackReferenceParser.KINDS:
            raise ValueError(
                f"Invalid Slack reference kind '{kind}', must be one of {sorted(SlackReferenceParser.KINDS)}"
            )

        if kind in {"message", "thread"}:
            if not SlackReferenceParser.SLACK_TS_RE.match(key):
                raise ValueError(f"Invalid Slack timestamp in reference: '{key}'")
        elif kind == "file":
            if not SlackReferenceParser.FILE_ID_RE.match(key):
                raise ValueError(f"Invalid Slack file identifier in reference: '{key}'")

        thread_ts_hint: str | None = None
        if query_str:
            query_params = parse_qs(query_str, keep_blank_values=True)
            if "thread_ts" in query_params:
                raw_hint = query_params["thread_ts"][0].strip()
                if not SlackReferenceParser.SLACK_TS_RE.match(raw_hint):
                    raise ValueError(f"Invalid thread_ts hint in Slack reference: '{raw_hint}'")
                thread_ts_hint = raw_hint

        return ParsedSlackReference(
            channel_id=channel_id,
            kind=kind,
            key=key,
            thread_ts=thread_ts_hint,
        )
