# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The Slack Web API calls the router makes, behind a port so tests use a fake instead of a mock of ``WebClient``."""

from typing import Any, Protocol


class SlackApiPort(Protocol):
    """``slack_sdk.WebClient`` methods used by the router and the gap-fill job (responses are mapping-like)."""

    def auth_test(self) -> Any:
        """Return the bot's identity (``user_id``, ``bot_id``, ``team_id``)."""
        ...

    def conversations_info(self, *, channel: str) -> Any:
        """Return ``{"channel": {...}}`` for one conversation."""
        ...

    def conversations_history(
        self,
        *,
        channel: str,
        cursor: str | None = None,
        oldest: str | None = None,
        latest: str | None = None,
        limit: int | None = None,
        inclusive: bool | None = None,
    ) -> Any:
        """Return one page of channel history."""
        ...

    def conversations_replies(
        self,
        *,
        channel: str,
        ts: str,
        cursor: str | None = None,
        oldest: str | None = None,
        latest: str | None = None,
        limit: int | None = None,
        inclusive: bool | None = None,
    ) -> Any:
        """Return one page of a thread."""
        ...


def build_web_client(*, token: str) -> SlackApiPort:
    """Create the real Web API client for the bot token."""
    from slack_sdk.web import WebClient

    return WebClient(token=token)
