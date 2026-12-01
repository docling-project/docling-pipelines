# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the Slack source adapter."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.operators.ingest.adapters.outbound.sources.factories.source_factory import SourceAdapterFactory
from docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter import SlackSourceAdapter
from docpipe.core.operators.ingest.adapters.outbound.sources.slack.config import SlackSourceConfig
from docpipe.core.operators.ingest.ingest_source import IngestSourceOperator


def _make_response(*, payload: dict, status_code: int = 200, headers: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


class TestSlackRegistrationAndConfig:
    """Verify Slack adapter registration, schema exposure, and config validation."""

    def test_factory_registers_slack(self) -> None:
        assert SourceAdapterFactory.is_registered("slack")
        adapter = SourceAdapterFactory.create("slack")
        assert isinstance(adapter, SlackSourceAdapter)
        assert adapter.get_config_schema() is SlackSourceConfig

    def test_ingest_operator_metadata_includes_slack_and_secret_field(self) -> None:
        metadata = IngestSourceOperator.get_metadata()
        valid_providers = metadata["attributes"]["provider"]["valid_values"]
        assert "slack" in valid_providers
        assert "slack" in metadata["attributes"]["provider_config"]["providers"]
        secret_fields = metadata["secret_fields_by_provider"]["provider"]["slack"]
        assert "provider_config.api_token" in secret_fields

    def test_config_normalizes_channels_and_rejects_blank_token(self) -> None:
        cfg = SlackSourceConfig(
            api_token="  xoxb-test-token  ",  # pragma: allowlist secret
            channel_names=[" #read-history ", "general", " "],
            channel_ids=[" C123 ", ""],
        )
        assert cfg.api_token == "xoxb-test-token"
        assert cfg.channel_names == ["read-history", "general"]
        assert cfg.channel_ids == ["C123"]

        with pytest.raises(ValueError, match="non-empty"):
            SlackSourceConfig(api_token="   ")


class TestSlackFetchAndConnection:
    """Verify fetch_documents, fetch_binary_content, test_connection, and retry behavior."""

    @pytest.mark.asyncio
    async def test_fetch_documents_uses_public_channels_by_default_and_groups_threads(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
            include_bot_messages=False,
        )

        get_calls: list[tuple[str, dict]] = []

        def fake_post(url: str, headers: dict, data: dict, timeout: int):
            assert url.endswith("/auth.test")
            return _make_response(
                payload={
                    "ok": True,
                    "team_id": "T01",
                    "team": "testing",
                    "url": "https://testing.slack.com/",
                    "user_id": "UBOT",
                }
            )

        def fake_get(url: str, headers: dict, params: dict, timeout: int):
            endpoint = url.rsplit("/", 1)[-1]
            get_calls.append((endpoint, dict(params)))
            if endpoint == "conversations.list":
                assert params["types"] == "public_channel"
                if not params.get("cursor"):
                    return _make_response(
                        payload={
                            "ok": True,
                            "channels": [{"id": "C001", "name": "general", "is_member": False}],
                            "response_metadata": {"next_cursor": "page2"},
                        }
                    )
                return _make_response(
                    payload={
                        "ok": True,
                        "channels": [{"id": "C002", "name": "read-history", "is_member": True}],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            if endpoint == "conversations.history":
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [
                            {
                                "ts": "1796119600.000100",
                                "user": "U1",
                                "text": "How do we run Milvus Lite?",
                                "reply_count": 2,
                                "latest_reply": "1796119700.000200",
                            },
                            {
                                "ts": "1796119500.000100",
                                "user": "U2",
                                "text": "Standalone note",
                                "reply_count": 0,
                            },
                            {
                                "ts": "1796119400.000100",
                                "user": "UBOT",
                                "bot_id": "B1",
                                "text": "Ignored bot message",
                                "reply_count": 0,
                            },
                            {
                                "ts": "1796119300.000100",
                                "user": "U1",
                                "subtype": "channel_join",
                                "text": "<@U1> has joined the channel",
                            },
                        ],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            raise AssertionError(f"Unexpected endpoint: {endpoint}")

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get,
            ),
        ):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert len(docs) == 2
        thread_doc = next(d for d in docs if "/thread/" in d.id)
        day_doc = next(d for d in docs if "/day/" in d.id)

        assert thread_doc.id == "slack://C002/thread/1796119600.000100"
        assert thread_doc.extension == ".md"
        assert thread_doc.modified_time == datetime.fromtimestamp(1796119700.000200, tz=UTC)
        assert thread_doc.metadata["source_id"] == thread_doc.id
        assert thread_doc.metadata["channel_name"] == "read-history"

        assert day_doc.id == "slack://C002/day/2026-12-01"
        assert day_doc.metadata["message_count"] == 1

    def test_fetch_binary_content_renders_markdown_and_resolves_mentions(self) -> None:
        adapter = SlackSourceAdapter()

        def fake_post(url: str, headers: dict, data: dict, timeout: int):
            return _make_response(
                payload={
                    "ok": True,
                    "team_id": "T01",
                    "team": "testing",
                    "url": "https://testing.slack.com/",
                    "user_id": "UBOT",
                }
            )

        def fake_get(url: str, headers: dict, params: dict, timeout: int):
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "users.list":
                return _make_response(
                    payload={
                        "ok": True,
                        "members": [
                            {"id": "U1", "profile": {"display_name": "Alice"}},
                            {"id": "U2", "profile": {"real_name": "Bob Builder"}},
                        ],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            if endpoint == "conversations.list":
                return _make_response(
                    payload={
                        "ok": True,
                        "channels": [{"id": "C002", "name": "read-history", "is_member": True}],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            if endpoint == "conversations.replies":
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [
                            {"ts": "1796119600.000100", "user": "U1", "text": "Hey <@U2>, what is the freeze date?"},
                            {"ts": "1796119700.000200", "user": "U2", "text": "Code freeze is Dec 15."},
                        ],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            raise AssertionError(f"Unexpected endpoint: {endpoint}")

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get,
            ),
        ):
            raw_bytes = adapter.fetch_binary_content(
                source_id="slack://C002/thread/1796119600.000100",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw_bytes is not None
        text = raw_bytes.decode("utf-8")
        assert "# #read-history - Thread 1796119600.000100" in text
        assert "https://testing.slack.com/archives/C002/p1796119600000100" in text
        assert "Hey @Bob Builder, what is the freeze date?" in text
        assert "Code freeze is Dec 15." in text

    @pytest.mark.asyncio
    async def test_test_connection_and_rate_limit_retry(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
        )

        post_calls = 0

        def fake_post(url: str, headers: dict, data: dict, timeout: int):
            nonlocal post_calls
            post_calls += 1
            if post_calls == 1:
                return _make_response(payload={"ok": False}, status_code=429, headers={"Retry-After": "0"})
            return _make_response(
                payload={
                    "ok": True,
                    "team_id": "T01",
                    "team": "testing",
                    "url": "https://testing.slack.com/",
                    "user_id": "UBOT",
                }
            )

        def fake_get(url: str, headers: dict, params: dict, timeout: int):
            return _make_response(
                payload={
                    "ok": True,
                    "channels": [{"id": "C002", "name": "read-history", "is_member": True}],
                    "response_metadata": {"next_cursor": ""},
                }
            )

        with (
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep") as sleep_mock,
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get,
            ),
        ):
            ok, msg = await adapter.test_connection(config)

        assert ok is True
        assert "testing" in msg
        assert "#read-history" in msg
        assert post_calls == 2
        sleep_mock.assert_called_once_with(1)

    @pytest.mark.asyncio
    async def test_test_connection_failure_returns_false(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(api_token="xoxb-bad")  # pragma: allowlist secret

        def fake_post(url: str, headers: dict, data: dict, timeout: int):
            return _make_response(payload={"ok": False, "error": "invalid_auth"})

        with patch(
            "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post", side_effect=fake_post
        ):
            ok, msg = await adapter.test_connection(config)

        assert ok is False
        assert "invalid_auth" in msg

    def test_exclude_text_patterns_validation_and_filtering(self) -> None:
        cfg = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            exclude_text_patterns=["  Answered via Milvus Lite \\+ IBM Bob  ", "", "^!(ask|sync)\\b"],
        )
        assert cfg.exclude_text_patterns == ["Answered via Milvus Lite \\+ IBM Bob", "^!(ask|sync)\\b"]

        patterns = SlackSourceAdapter._compile_exclude_patterns(patterns=cfg.exclude_text_patterns)
        assert (
            SlackSourceAdapter._is_ingestible_message(
                message={"text": "Answer text\n_Answered via Milvus Lite + IBM Bob_", "bot_id": "B1"},
                include_bot_messages=True,
                exclude_patterns=patterns,
            )
            is False
        )
        assert (
            SlackSourceAdapter._is_ingestible_message(
                message={"text": "!sync"},
                include_bot_messages=True,
                exclude_patterns=patterns,
            )
            is False
        )
        assert (
            SlackSourceAdapter._is_ingestible_message(
                message={"text": "Milvus Lite requires FLAT index_type.", "bot_id": "B1"},
                include_bot_messages=True,
                exclude_patterns=patterns,
            )
            is True
        )

        with pytest.raises(ValueError, match="Invalid regex"):
            SlackSourceConfig(
                api_token="xoxb-test-token",  # pragma: allowlist secret
                exclude_text_patterns=["[unclosed"],
            )

    def test_build_config_from_operator_params_forwards_exclude_text_patterns(self) -> None:
        adapter = SlackSourceAdapter()
        cfg = adapter.build_config_from_operator_params(
            provider_config={
                "api_token": "xoxb-test-token",  # pragma: allowlist secret
                "channel_names": ["#read-history"],
                "exclude_text_patterns": ["^!sync\\b"],
            }
        )
        assert cfg.exclude_text_patterns == ["^!sync\\b"]
