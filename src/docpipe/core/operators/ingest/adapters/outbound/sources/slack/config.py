# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Configuration model for the Slack source adapter."""

from typing import ClassVar, Literal

from pydantic import BaseModel, Field, field_validator


class SlackSourceConfig(BaseModel):
    """Type-safe configuration for the Slack channel history document source."""

    # Secret-capable keys (design D2); see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("api_token",)

    api_token: str = Field(
        ...,
        repr=False,
        description="Slack Bot or User OAuth token (xoxb-... or xoxp-...)",
        json_schema_extra={"sensitive": True},
    )

    channel_ids: list[str] = Field(
        default_factory=list,
        description="Explicit Slack channel IDs to ingest (e.g. ['C_CHANNEL_ID']).",
    )

    channel_names: list[str] = Field(
        default_factory=list,
        description="Slack channel names to ingest (with or without leading '#', e.g. ['read-history']).",
    )

    include_private_channels: bool = Field(
        default=False,
        description="Also list private channels (requires groups:read and groups:history scopes).",
    )

    include_threads: bool = Field(
        default=True,
        description="Fetch threaded replies via conversations.replies.",
    )

    include_bot_messages: bool = Field(
        default=False,
        description="Include bot-authored messages (useful when channels contain bot notifications or seeded content).",
    )

    grouping_mode: Literal["thread", "channel_day", "message"] = Field(
        default="thread",
        description=(
            "How messages are grouped into documents: 'thread' (one doc per thread, standalone messages "
            "grouped by UTC day), 'channel_day' (all messages per channel per UTC day), or 'message' "
            "(one doc per top-level message/thread)."
        ),
    )

    oldest: str | None = Field(
        default=None,
        description="Only fetch messages after this Slack/Unix timestamp.",
    )

    latest: str | None = Field(
        default=None,
        description="Only fetch messages before this Slack/Unix timestamp.",
    )

    max_messages_per_channel: int | None = Field(
        default=None,
        ge=1,
        description="Maximum number of top-level messages to fetch per channel.",
    )

    max_files: int | None = Field(
        default=None,
        ge=1,
        description="Maximum number of generated documents to yield.",
    )

    timeout: int = Field(
        default=30,
        ge=1,
        le=300,
        description="HTTP request timeout in seconds for Slack Web API calls.",
    )

    @field_validator("api_token")
    @classmethod
    def validate_api_token(cls, v: str) -> str:
        """Ensure a non-empty Slack API token is configured."""
        stripped = (v or "").strip()
        if not stripped:
            raise ValueError("Slack api_token must be a non-empty token")
        return stripped

    @field_validator("channel_names")
    @classmethod
    def normalize_channel_names(cls, v: list[str]) -> list[str]:
        """Strip whitespace and leading '#' from channel names."""
        normalized: list[str] = []
        for name in v:
            cleaned = (name or "").strip().lstrip("#")
            if cleaned:
                normalized.append(cleaned)
        return normalized

    @field_validator("channel_ids")
    @classmethod
    def normalize_channel_ids(cls, v: list[str]) -> list[str]:
        """Strip whitespace and drop empty channel IDs."""
        return [cid.strip() for cid in v if (cid or "").strip()]

    class Config:
        """Pydantic configuration."""

        json_schema_extra: ClassVar[dict] = {
            "example": {
                "api_token": "${SLACK_TOKEN}",  # pragma: allowlist secret  # nosec B105 - env var reference
                "channel_names": ["read-history"],
                "include_threads": True,
                "include_bot_messages": False,
                "grouping_mode": "thread",
            }
        }
