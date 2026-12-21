# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the Slack source adapter."""

from contextlib import ExitStack
from datetime import UTC, datetime
from typing import Any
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
            if endpoint == "conversations.replies":
                # Threads are scanned for shared files; this one has none.
                assert params["ts"] == "1796119600.000100"
                return _make_response(payload={"ok": True, "messages": [], "response_metadata": {"next_cursor": ""}})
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
            if endpoint == "conversations.info":
                return _make_response(
                    payload={
                        "ok": True,
                        "channel": {"id": "C002", "name": "read-history"},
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


class TestSlackThreadEvents:
    """Verify streaming file events bind and ingest exactly one Slack thread."""

    THREAD_REF = "slack://C002/thread/1796119600.000100"

    def test_bind_file_reference_pins_thread_and_channel(self) -> None:
        provider_config: dict = {
            "api_token": "xoxb-test-token",
            "channel_names": ["read-history"],
        }  # pragma: allowlist secret
        SlackSourceAdapter.bind_file_reference(provider_config=provider_config, file_reference=f" {self.THREAD_REF} ")

        assert provider_config["thread_ref"] == self.THREAD_REF
        assert provider_config["channel_ids"] == ["C002"]
        assert provider_config["channel_names"] == []
        assert SlackSourceConfig(**provider_config).thread_ref == self.THREAD_REF

    @pytest.mark.parametrize(
        "file_reference",
        [
            "slack://C002/day/2026-12-01",
            "slack://XYZ/message/1796119600.000100",
            "slack://C002/thread/not-a-ts",
            "https://example.slack.com/archives/C002/p1796119600000100",
            "",
        ],
    )
    def test_bind_file_reference_rejects_invalid_references(self, file_reference: str) -> None:
        with pytest.raises(ValueError):
            SlackSourceAdapter.bind_file_reference(provider_config={}, file_reference=file_reference)

    def test_bind_file_reference_binds_message_reference(self) -> None:
        provider_config: dict[str, Any] = {"thread_ref": "slack://C001/thread/1.1", "file_ref": "slack://C001/file/F1"}
        msg_ref = "slack://C002/message/1796119600.000100?thread_ts=1796119500.000100"
        SlackSourceAdapter.bind_file_reference(provider_config=provider_config, file_reference=f" {msg_ref} ")

        assert provider_config["message_ref"] == msg_ref
        assert "thread_ref" not in provider_config
        assert "file_ref" not in provider_config
        assert provider_config["channel_ids"] == ["C002"]
        assert provider_config["channel_names"] == []

    def test_bind_file_reference_binds_file_reference_and_clears_previous_refs(self) -> None:
        provider_config: dict[str, Any] = {
            "message_ref": "slack://C001/message/1796119600.000100",
            "thread_ref": "slack://C001/thread/1796119600.000100",
        }
        SlackSourceAdapter.bind_file_reference(
            provider_config=provider_config, file_reference="slack://C002/file/F0456"
        )

        assert provider_config["file_ref"] == "slack://C002/file/F0456"
        assert "message_ref" not in provider_config
        assert "thread_ref" not in provider_config
        assert provider_config["channel_ids"] == ["C002"]
        assert provider_config["channel_names"] == []

    @pytest.mark.asyncio
    async def test_fetch_documents_with_thread_ref_yields_only_that_thread(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            thread_ref=self.THREAD_REF,
        )
        endpoints: list[str] = []

        def fake_post(url: str, headers: dict, data: dict, timeout: int):
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict, params: dict, timeout: int):
            endpoint = url.rsplit("/", 1)[-1]
            endpoints.append(endpoint)
            if endpoint == "conversations.replies":
                assert params["ts"] == "1796119600.000100"
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [
                            {"ts": "1796119600.000100", "user": "U1", "text": "Parent"},
                            {"ts": "1796119800.000300", "user": "U2", "text": "Newest reply"},
                        ],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "read-history"}})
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

        assert [d.id for d in docs] == [self.THREAD_REF]
        assert docs[0].name == "read-history_thread_1796119600_000100.md"
        assert docs[0].metadata["message_count"] == 2
        assert docs[0].modified_time == datetime.fromtimestamp(1796119800.000300, tz=UTC)
        assert "conversations.list" not in endpoints
        assert "conversations.history" not in endpoints


class TestSlackSharedFiles:
    """Verify files shared in Slack become their own documents and are downloaded on demand."""

    THREAD_REF = "slack://C002/thread/1796119600.000100"
    ADAPTER = "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests"

    @staticmethod
    def _file(file_id: str, name: str, **extra: object) -> dict:
        return {
            "id": file_id,
            "name": name,
            "mimetype": "application/pdf",
            "size": 1024,
            "created": 1796119700,
            "url_private_download": f"https://files.slack.com/{file_id}/download/{name}",
            "permalink": f"https://testing.slack.com/files/U1/{file_id}/{name}",
            **extra,
        }

    @pytest.mark.asyncio
    async def test_thread_ingest_yields_conversation_and_each_supported_file(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            thread_ref=self.THREAD_REF,
            file_extensions=[".pdf", ".md"],
            max_file_size_mb=1,
        )
        replies = [
            {
                "ts": "1796119600.000100",
                "user": "U1",
                "text": "this is the invoice",
                "files": [self._file("F1", "batch3-0449.pdf")],
            },
            {
                "ts": "1796119800.000300",
                "thread_ts": "1796119600.000100",
                "user": "U2",
                "text": "more files",
                "files": [
                    self._file("F1", "batch3-0449.pdf"),  # same file shared again: one document
                    self._file("F2", "malware.exe"),  # extension not supported by ingest_source
                    self._file("F3", "drive.pdf", mode="external", url_private_download=None),
                    self._file("F4", "huge.pdf", size=5 * 1024 * 1024),  # over max_file_size_mb
                ],
            },
        ]

        def fake_post(url: str, headers: dict, data: dict, timeout: int):
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict, params: dict, timeout: int):
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "conversations.replies":
                return _make_response(
                    payload={"ok": True, "messages": replies, "response_metadata": {"next_cursor": ""}}
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "invoices"}})
            raise AssertionError(f"Unexpected endpoint: {endpoint}")

        with patch(f"{self.ADAPTER}.post", side_effect=fake_post), patch(f"{self.ADAPTER}.get", side_effect=fake_get):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert [d.id for d in docs] == [self.THREAD_REF, "slack://C002/file/F1"]
        pdf = docs[1]
        assert (pdf.name, pdf.extension, pdf.mimetype, pdf.size) == ("batch3-0449.pdf", ".pdf", "application/pdf", 1024)
        assert pdf.metadata["source_id"] == pdf.id
        assert pdf.metadata["thread_ts"] == "1796119600.000100"
        assert pdf.metadata["permalink"] == "https://testing.slack.com/archives/C002/p1796119600000100"

    def test_conversation_markdown_names_shared_files(self) -> None:
        markdown = SlackSourceAdapter._format_messages_as_markdown(
            channel_name="invoices",
            channel_id="C002",
            title="Thread",
            messages=[
                {
                    "ts": "1796119600.000100",
                    "user": "U1",
                    "text": "this is the invoice",
                    "files": [{"name": "batch3-0449.pdf"}],
                }
            ],
            user_map={"U1": "Harshad"},
            team_url="https://testing.slack.com/",
        )
        assert "Shared file: batch3-0449.pdf" in markdown

    def test_files_follow_ingest_source_supported_extensions_and_can_be_disabled(self) -> None:
        adapter = SlackSourceAdapter()
        base = {"api_token": "xoxb-test-token"}  # pragma: allowlist secret
        config = adapter.build_config_from_operator_params(provider_config=base, included_extensions=[".PDF", "docx"])
        assert config.include_files is True
        assert config.file_extensions == [".pdf", ".docx"]
        disabled = adapter.build_config_from_operator_params(provider_config={**base, "include_files": False})
        assert disabled.include_files is False
        assert (
            adapter._file_documents(
                config=disabled,
                messages=[{"ts": "1", "files": [self._file("F1", "a.pdf")]}],
                channel_id="C002",
                channel_name="invoices",
                team_id="T01",
                team_url="https://testing.slack.com/",
            )
            == []
        )

    def test_fetch_binary_content_downloads_file_with_bot_token(self) -> None:
        adapter = SlackSourceAdapter()
        calls: list[tuple[str, dict]] = []

        downloads: list[MagicMock] = []

        def fake_get(url: str, headers: dict, timeout: int, params: dict | None = None, stream: bool = False):
            calls.append((url, headers))
            if url.endswith("/files.info"):
                assert params == {"file": "F1"}
                return _make_response(payload={"ok": True, "file": self._file("F1", "batch3-0449.pdf", filetype="pdf")})
            assert stream is True
            response = _make_response(payload={})
            response.headers = {"Content-Type": "application/pdf"}
            response.iter_content.return_value = iter([b"%PDF-1.7 ", b"invoice"])
            downloads.append(response)
            return response

        with patch(f"{self.ADAPTER}.get", side_effect=fake_get):
            content = adapter.fetch_binary_content(
                source_id="slack://C002/file/F1",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert content == b"%PDF-1.7 invoice"
        assert calls[1][0] == "https://files.slack.com/F1/download/batch3-0449.pdf"
        assert calls[1][1] == {"Authorization": "Bearer xoxb-test-token"}  # pragma: allowlist secret
        downloads[0].close.assert_called_once()

    def test_fetch_binary_content_aborts_when_stream_exceeds_size_cap(self) -> None:
        adapter = SlackSourceAdapter()
        downloads: list[MagicMock] = []

        def fake_get(url: str, headers: dict, timeout: int, params: dict | None = None, stream: bool = False):
            if url.endswith("/files.info"):
                # files.info under-reports the size, so only the streaming cap can stop the download.
                return _make_response(payload={"ok": True, "file": self._file("F1", "a.pdf", filetype="pdf", size=10)})
            response = _make_response(payload={})
            response.headers = {"Content-Type": "application/pdf"}
            response.iter_content.return_value = iter([b"x" * (1024 * 1024)] * 3)
            downloads.append(response)
            return response

        with patch(f"{self.ADAPTER}.get", side_effect=fake_get):
            content = adapter.fetch_binary_content(
                source_id="slack://C002/file/F1",
                provider_config={
                    "api_token": "xoxb-test-token",  # pragma: allowlist secret
                    "max_file_size_mb": 2,
                },
            )

        assert content is None
        downloads[0].close.assert_called_once()

    def test_fetch_binary_content_rejects_html_login_page(self) -> None:
        adapter = SlackSourceAdapter()

        def fake_get(url: str, headers: dict, timeout: int, params: dict | None = None, stream: bool = False):
            if url.endswith("/files.info"):
                return _make_response(payload={"ok": True, "file": self._file("F1", "a.pdf", filetype="pdf")})
            response = _make_response(payload={})
            response.headers = {"Content-Type": "text/html; charset=utf-8"}
            response.iter_content.return_value = iter([b"<html>Sign in to Slack</html>"])
            return response

        with patch(f"{self.ADAPTER}.get", side_effect=fake_get):
            content = adapter.fetch_binary_content(
                source_id="slack://C002/file/F1",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert content is None


class TestSlackGroupingModesAndSourceIds:
    """Cover message/channel_day grouping, day/message source_id fetches, and channel resolution fallbacks."""

    ADAPTER = "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests"
    DAY1_TS = "1796119600.000100"  # 2026-12-01 UTC
    DAY1_TS_LATE = "1796119700.000200"  # 2026-12-01 UTC
    DAY2_TS = "1796206000.000100"  # 2026-12-02 UTC

    @staticmethod
    def _routes(
        *,
        history: list[dict] | None = None,
        replies: list[dict] | None = None,
        channels: list[dict] | None = None,
        channel_info: dict | None = None,
    ) -> dict:
        """Build endpoint -> payload routes for the faked Slack Web API."""
        routes: dict = {
            "users.list": {
                "ok": True,
                "members": [{"id": "U1", "profile": {"display_name": "Alice"}}],
                "response_metadata": {"next_cursor": ""},
            },
            "conversations.list": {
                "ok": True,
                "channels": channels
                if channels is not None
                else [{"id": "C002", "name": "read-history", "is_member": True}],
                "response_metadata": {"next_cursor": ""},
            },
            "conversations.history": {
                "ok": True,
                "messages": history or [],
                "response_metadata": {"next_cursor": ""},
            },
            "conversations.replies": {
                "ok": True,
                "messages": replies or [],
                "response_metadata": {"next_cursor": ""},
            },
        }
        if channel_info is not None:
            routes["conversations.info"] = {"ok": True, "channel": channel_info}
        return routes

    def _patch_slack(self, *, routes: dict, calls: list[tuple[str, dict]] | None = None):
        """Return a context manager that patches requests.post/get with the given routes."""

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
            if calls is not None:
                calls.append((endpoint, dict(params)))
            if endpoint not in routes:
                raise AssertionError(f"Unexpected endpoint: {endpoint}")
            return _make_response(payload=routes[endpoint])

        stack = ExitStack()
        stack.enter_context(patch(f"{self.ADAPTER}.post", side_effect=fake_post))
        stack.enter_context(patch(f"{self.ADAPTER}.get", side_effect=fake_get))
        return stack

    def _history(self) -> list[dict]:
        return [
            {
                "ts": self.DAY1_TS,
                "user": "U1",
                "text": "Question with replies",
                "reply_count": 2,
                "latest_reply": self.DAY1_TS_LATE,
            },
            {"ts": self.DAY2_TS, "user": "U1", "text": "Standalone next day", "reply_count": 0},
        ]

    @pytest.mark.asyncio
    async def test_message_grouping_yields_one_document_per_message_including_replies(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
            grouping_mode="message",
            include_threads=True,
        )
        routes = self._routes(
            history=[
                {
                    "ts": self.DAY1_TS,
                    "user": "U1",
                    "text": "Parent message",
                    "reply_count": 3,
                    "latest_reply": "1796119900.000400",
                }
            ],
            replies=[
                {"ts": self.DAY1_TS, "user": "U1", "text": "Parent message"},
                {"ts": self.DAY1_TS_LATE, "user": "U2", "text": "First reply"},
                {"ts": "1796119800.000300", "user": "U3", "text": "Second reply"},
                {"ts": "1796119900.000400", "user": "U4", "text": "Third reply"},
            ],
        )

        with self._patch_slack(routes=routes):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert len(docs) == 4
        assert [d.id for d in docs] == [
            f"slack://C002/message/{self.DAY1_TS}",
            f"slack://C002/message/{self.DAY1_TS_LATE}",
            "slack://C002/message/1796119800.000300",
            "slack://C002/message/1796119900.000400",
        ]
        for d in docs:
            assert d.metadata["message_count"] == 1
            assert d.metadata["thread_ts"] == self.DAY1_TS

    @pytest.mark.asyncio
    async def test_message_grouping_honours_max_files(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
            grouping_mode="message",
            max_files=1,
        )

        with self._patch_slack(routes=self._routes(history=self._history())):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert [d.id for d in docs] == [f"slack://C002/message/{self.DAY1_TS}"]

    @pytest.mark.asyncio
    async def test_channel_day_grouping_yields_one_document_per_day(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
            grouping_mode="channel_day",
        )

        with self._patch_slack(routes=self._routes(history=self._history())):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert [d.id for d in docs] == ["slack://C002/day/2026-12-01", "slack://C002/day/2026-12-02"]
        assert docs[0].metadata["message_count"] == 3
        assert docs[0].modified_time == datetime.fromtimestamp(float(self.DAY1_TS_LATE), tz=UTC)
        assert docs[1].metadata["message_count"] == 1
        assert docs[1].metadata["grouping_mode"] == "channel_day"

    @pytest.mark.asyncio
    async def test_channel_day_grouping_honours_max_files(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
            grouping_mode="channel_day",
            max_files=1,
        )

        with self._patch_slack(routes=self._routes(history=self._history())):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert [d.id for d in docs] == ["slack://C002/day/2026-12-01"]

    def test_fetch_binary_content_day_with_channel_day_grouping_expands_threads(self) -> None:
        adapter = SlackSourceAdapter()
        routes = self._routes(
            history=[*self._history()[:1], {"ts": self.DAY1_TS_LATE, "user": "U1", "text": "Plain note"}],
            replies=[
                {"ts": self.DAY1_TS, "user": "U1", "text": "Question with replies"},
                {"ts": self.DAY1_TS_LATE, "user": "U1", "text": "Answer in thread"},
            ],
        )
        calls: list[tuple[str, dict]] = []

        with self._patch_slack(routes=routes, calls=calls):
            raw = adapter.fetch_binary_content(
                source_id="slack://C002/day/2026-12-01",
                provider_config={
                    "api_token": "xoxb-test-token",  # pragma: allowlist secret
                    "grouping_mode": "channel_day",
                },
            )

        assert raw is not None
        text = raw.decode("utf-8")
        assert "Daily Messages (2026-12-01)" in text
        assert "Answer in thread" in text
        assert "Plain note" in text
        history_params = next(params for endpoint, params in calls if endpoint == "conversations.history")
        assert history_params["inclusive"] == "true"

    def test_fetch_binary_content_day_with_thread_grouping_keeps_only_standalone_messages(self) -> None:
        adapter = SlackSourceAdapter()
        routes = self._routes(
            history=[
                {"ts": self.DAY1_TS, "user": "U1", "text": "Threaded parent", "reply_count": 2},
                {"ts": self.DAY1_TS_LATE, "user": "U1", "text": "Standalone note", "reply_count": 0},
            ],
        )

        with self._patch_slack(routes=routes):
            raw = adapter.fetch_binary_content(
                source_id="slack://C002/day/2026-12-01",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw is not None
        text = raw.decode("utf-8")
        assert "Standalone note" in text
        assert "Threaded parent" not in text

    def test_fetch_binary_content_looks_up_channel_when_not_accessible_list(self) -> None:
        adapter = SlackSourceAdapter()
        routes = self._routes(
            history=[{"ts": self.DAY1_TS, "user": "U1", "text": "Hello private", "reply_count": 0}],
            channels=[],
            channel_info={"id": "C002", "name": "secret-room"},
        )
        calls: list[tuple[str, dict]] = []

        with self._patch_slack(routes=routes, calls=calls):
            raw = adapter.fetch_binary_content(
                source_id="slack://C002/day/2026-12-01",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw is not None
        assert "#secret-room" in raw.decode("utf-8")
        assert ("conversations.info", {"channel": "C002"}) in calls

    def test_fetch_binary_content_message_renders_only_referenced_message(self) -> None:
        adapter = SlackSourceAdapter()
        routes = self._routes(
            history=[
                {"ts": self.DAY1_TS, "user": "U1", "text": "Parent message"},
                {"ts": self.DAY1_TS_LATE, "user": "U2", "text": "Reply message only"},
            ],
            channel_info={"id": "C002", "name": "read-history"},
        )

        with self._patch_slack(routes=routes):
            raw = adapter.fetch_binary_content(
                source_id=f"slack://C002/message/{self.DAY1_TS_LATE}",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw is not None
        text = raw.decode("utf-8")
        assert f"Message {self.DAY1_TS_LATE}" in text
        assert "Reply message only" in text
        assert "Parent message" not in text

    @pytest.mark.asyncio
    async def test_fetch_binary_content_renders_batch_message_reply_from_cache(self) -> None:
        """Task 1.5 & B3: Batch message grouping caches replies and renders them in fetch_binary_content."""
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["read-history"],
            grouping_mode="message",
            include_threads=True,
        )
        routes = self._routes(
            history=[
                {
                    "ts": self.DAY1_TS,
                    "user": "U1",
                    "text": "Parent message",
                    "reply_count": 1,
                    "latest_reply": self.DAY1_TS_LATE,
                }
            ],
            replies=[
                {"ts": self.DAY1_TS, "user": "U1", "text": "Parent message"},
                {"ts": self.DAY1_TS_LATE, "user": "U2", "text": "Cached batch reply"},
            ],
            channel_info={"id": "C002", "name": "read-history"},
        )

        with self._patch_slack(routes=routes):
            docs = [doc async for doc in adapter.fetch_documents(config)]

        assert len(docs) == 2
        reply_doc = next(d for d in docs if self.DAY1_TS_LATE in d.id)

        # fetch_binary_content on the reply must succeed and contain reply text without falling back to empty conversations.history
        with self._patch_slack(routes=routes):
            raw = adapter.fetch_binary_content(
                source_id=reply_doc.id,
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw is not None
        text = raw.decode("utf-8")
        assert "Cached batch reply" in text

    def test_fetch_binary_content_unsupported_kind_raises_value_error(self) -> None:
        adapter = SlackSourceAdapter()

        with self._patch_slack(routes=self._routes()), pytest.raises(ValueError, match="Invalid Slack reference kind"):
            adapter.fetch_binary_content(
                source_id="slack://C002/bogus/abc",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

    def test_fetch_binary_content_without_messages_returns_none(self) -> None:
        adapter = SlackSourceAdapter()

        with self._patch_slack(routes=self._routes(history=[])):
            raw = adapter.fetch_binary_content(
                source_id="slack://C002/message/1796119600.000100",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw is None

    def test_fetch_binary_content_requires_source_id(self) -> None:
        adapter = SlackSourceAdapter()

        with pytest.raises(ValueError, match="Missing source_id"):
            adapter.fetch_binary_content(
                source_id="",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

    @pytest.mark.parametrize("source_id", ["https://example.com/x", "slack://C002/thread"])
    def test_parse_source_id_rejects_malformed_ids(self, source_id: str) -> None:
        with pytest.raises(ValueError, match="Invalid Slack reference"):
            SlackSourceAdapter._parse_source_id(source_id=source_id)

    def test_resolve_channels_defaults_to_joined_channels(self) -> None:
        adapter = SlackSourceAdapter()
        routes = self._routes(
            channels=[
                {"id": "C001", "name": "general", "is_member": False},
                {"id": "C002", "name": "read-history", "is_member": True},
            ]
        )
        config = SlackSourceConfig(api_token="xoxb-test-token")  # pragma: allowlist secret

        with self._patch_slack(routes=routes):
            channels = adapter._resolve_channels(config=config)

        assert [ch["id"] for ch in channels] == ["C002"]

    def test_resolve_channels_falls_back_to_conversations_info_for_unknown_id(self) -> None:
        adapter = SlackSourceAdapter()
        routes = self._routes(channel_info={"id": "C777", "name": "hidden"})
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C777"],
        )

        with self._patch_slack(routes=routes):
            channels = adapter._resolve_channels(config=config)

        assert [ch["id"] for ch in channels] == ["C777"]

    def test_resolve_channels_rejects_unknown_channel_name(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_names=["does-not-exist"],
        )

        with self._patch_slack(routes=self._routes()), pytest.raises(ValueError, match="does-not-exist"):
            adapter._resolve_channels(config=config)


class TestSlackSingleMessageEvents:
    """Verify single-message streaming fetch, reply handling, file inheritance, caching, and filtering."""

    @pytest.mark.asyncio
    async def test_fetch_single_top_level_message_and_files(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            message_ref="slack://C002/message/1796119600.000100",
        )
        calls: list[str] = []

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            calls.append(endpoint)
            if endpoint == "conversations.history":
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [
                            {
                                "ts": "1796119600.000100",
                                "user": "U1",
                                "text": "Top level message with a file",
                                "files": [
                                    {
                                        "id": "F123",
                                        "name": "design.pdf",
                                        "filetype": "pdf",
                                        "size": 1024,
                                        "url_private_download": "https://files.slack.com/design.pdf",
                                    }
                                ],
                            }
                        ],
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "read-history"}})
            if endpoint == "users.list":
                return _make_response(payload={"ok": True, "members": [], "response_metadata": {"next_cursor": ""}})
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
        msg_doc = next(d for d in docs if "/message/" in d.id)
        file_doc = next(d for d in docs if "/file/" in d.id)

        assert msg_doc.id == "slack://C002/message/1796119600.000100"
        assert msg_doc.metadata["thread_ts"] == "1796119600.000100"
        assert msg_doc.metadata["message_ts"] == "1796119600.000100"
        assert msg_doc.metadata["author_id"] == "U1"

        assert file_doc.id == "slack://C002/file/F123"
        assert file_doc.metadata["message_ts"] == "1796119600.000100"
        assert file_doc.metadata["channel_id"] == "C002"
        assert calls.count("conversations.history") == 1

    @pytest.mark.asyncio
    async def test_fetch_single_reply_with_thread_ts_hint_makes_one_request(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            message_ref="slack://C002/message/1796119700.000200?thread_ts=1796119600.000100",
        )
        replies_calls = 0

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            nonlocal replies_calls
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "conversations.replies":
                replies_calls += 1
                assert params["ts"] == "1796119600.000100"
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [
                            {"ts": "1796119600.000100", "user": "U1", "text": "Parent text"},
                            {
                                "ts": "1796119700.000200",
                                "user": "U2",
                                "text": "Reply text only",
                                "thread_ts": "1796119600.000100",
                            },
                        ],
                        "response_metadata": {"next_cursor": ""},
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "read-history"}})
            if endpoint == "users.list":
                return _make_response(payload={"ok": True, "members": [], "response_metadata": {"next_cursor": ""}})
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

        assert len(docs) == 1
        doc = docs[0]
        assert doc.id == "slack://C002/message/1796119700.000200"
        assert doc.metadata["thread_ts"] == "1796119600.000100"
        assert doc.metadata["message_ts"] == "1796119700.000200"
        assert doc.metadata["author_id"] == "U2"
        assert replies_calls == 1

        # Now test that binary content fetch reuses cached message on a NEW adapter instance
        new_adapter = SlackSourceAdapter()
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
            raw = new_adapter.fetch_binary_content(
                source_id="slack://C002/message/1796119700.000200",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert raw is not None
        assert "Reply text only" in raw.decode("utf-8")
        assert "Parent text" not in raw.decode("utf-8")
        # replies_calls should STILL be 1 because message was in cache!
        assert replies_calls == 1

    @pytest.mark.asyncio
    async def test_missing_message_returns_empty_and_succeeds(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            message_ref="slack://C002/message/1796119600.000100",
        )

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "conversations.history":
                return _make_response(payload={"ok": True, "messages": []})
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "read-history"}})
            if endpoint == "users.list":
                return _make_response(payload={"ok": True, "members": [], "response_metadata": {"next_cursor": ""}})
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

        assert docs == []

    @pytest.mark.asyncio
    async def test_bot_message_excluded_when_configured(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            message_ref="slack://C002/message/1796119600.000100",
            include_bot_messages=False,
        )

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "conversations.history":
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [{"ts": "1796119600.000100", "bot_id": "B123", "text": "Bot notification"}],
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "read-history"}})
            if endpoint == "users.list":
                return _make_response(payload={"ok": True, "members": [], "response_metadata": {"next_cursor": ""}})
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

        assert docs == []

    @pytest.mark.asyncio
    async def test_exclude_text_patterns_filters_message(self) -> None:
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            message_ref="slack://C002/message/1796119600.000100",
            exclude_text_patterns=["^!ask\\b"],
        )

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "conversations.history":
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [{"ts": "1796119600.000100", "user": "U1", "text": "!ask what is the status?"}],
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "read-history"}})
            if endpoint == "users.list":
                return _make_response(payload={"ok": True, "members": [], "response_metadata": {"next_cursor": ""}})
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

        assert docs == []


class TestSlackMetadataCacheAndRateLimit:
    """Verify class-level caches, TTL, key hashing, and rate-limit retry handling."""

    def test_cache_keys_do_not_contain_api_token(self) -> None:
        adapter = SlackSourceAdapter()
        token = "xoxb-secret-never-expose-in-key"  # pragma: allowlist secret
        key = adapter._token_cache_key(token=token)
        assert token not in key
        assert len(key) == 64

    def test_class_level_cache_stores_and_expires_items(self) -> None:
        fake_time = 1000.0
        SlackSourceAdapter._set_clock(lambda: fake_time)
        try:
            SlackSourceAdapter._clear_all_caches()

            token_key = "test_token_key"
            SlackSourceAdapter._put_cached_team_info(token_key=token_key, team_info={"team_id": "T1"})
            assert SlackSourceAdapter._get_cached_team_info(token_key=token_key) == {"team_id": "T1"}

            # Advance fake time past metadata TTL
            fake_time += SlackSourceAdapter._METADATA_CACHE_TTL_SECONDS + 1.0
            assert SlackSourceAdapter._get_cached_team_info(token_key=token_key) is None
        finally:
            import time

            SlackSourceAdapter._set_clock(time.monotonic)
            SlackSourceAdapter._clear_all_caches()

    def test_configurable_cache_ttl(self) -> None:
        """Task 5.1 & B7: Custom metadata_cache_ttl_seconds is respected."""
        fake_time = 1000.0
        SlackSourceAdapter._set_clock(lambda: fake_time)
        try:
            SlackSourceAdapter._clear_all_caches()
            token_key = "custom_ttl_key"

            SlackSourceAdapter._put_cached_team_info(token_key=token_key, team_info={"team_id": "T2"}, ttl=30.0)
            assert SlackSourceAdapter._get_cached_team_info(token_key=token_key) == {"team_id": "T2"}

            fake_time += 31.0
            assert SlackSourceAdapter._get_cached_team_info(token_key=token_key) is None
        finally:
            import time

            SlackSourceAdapter._set_clock(time.monotonic)
            SlackSourceAdapter._clear_all_caches()

    def test_rate_limit_exhaustion_raises_slack_rate_limit_error(self) -> None:
        from docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter import SlackRateLimitError

        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(api_token="xoxb-test-token")  # pragma: allowlist secret

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": False, "error": "ratelimited"},
                status_code=429,
                headers={"Retry-After": "0"},
            )

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep") as mock_sleep,
            pytest.raises(SlackRateLimitError, match="Slack API rate limit retries exceeded"),
        ):
            adapter._get_team_info(config=config)

        assert mock_sleep.call_count == 3

    def test_rate_limit_retry_single_429_succeeds_and_sleeps(self) -> None:
        """Task 5.3: Single 429 retries and sleeps the exact Retry-After interval."""
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(api_token="xoxb-test-token")  # pragma: allowlist secret
        calls = 0

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _make_response(
                    payload={"ok": False, "error": "ratelimited"},
                    status_code=429,
                    headers={"Retry-After": "2.5"},
                )
            return _make_response(
                payload={"ok": True, "team_id": "T1", "team": "team1", "url": "https://team1.slack.com"}
            )

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep") as mock_sleep,
        ):
            info = adapter._get_team_info(config=config)

        assert info["team_id"] == "T1"
        assert calls == 2
        mock_sleep.assert_called_once_with(2.5)

    def test_rate_limit_exhaustion_in_fetch_binary_content_is_not_swallowed(self) -> None:
        """Task 5.3 & B4: Rate-limit exhaustion raises SlackRateLimitError and is not swallowed."""
        from docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter import SlackRateLimitError

        adapter = SlackSourceAdapter()

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T1", "team": "team1", "url": "https://team1.slack.com"}
            )

        def fake_get(
            url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int, stream: bool = False
        ) -> Any:
            return _make_response(
                payload={"ok": False, "error": "ratelimited"},
                status_code=429,
                headers={"Retry-After": "1"},
            )

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get,
            ),
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep"),
            pytest.raises(SlackRateLimitError),
        ):
            adapter.fetch_binary_content(
                source_id="slack://C002/message/1700000000.000100",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

    def test_channel_name_resolved_from_cache_avoids_conversations_info(self) -> None:
        """Task 5.2: Channel name is resolved from cache without calling conversations.info."""
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(api_token="xoxb-test-token")  # pragma: allowlist secret
        token_key = adapter._token_cache_key(token=config.api_token)

        SlackSourceAdapter._clear_all_caches()
        SlackSourceAdapter._put_cached_channels(
            cache_scope=f"{token_key}:priv=False",
            channels={"C002": {"id": "C002", "name": "cached-channel-name"}},
        )

        with patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get") as mock_get:
            cname = adapter._get_cached_channel_name(config=config, channel_id="C002")

        assert cname == "cached-channel-name"
        mock_get.assert_not_called()

    def test_multithreaded_concurrent_cache_access(self) -> None:
        """Task 5.1: Multiple threads can safely read and write class-level caches."""
        import concurrent.futures

        SlackSourceAdapter._clear_all_caches()
        token_key = "concurrent_key"

        def worker(idx: int) -> str:
            SlackSourceAdapter._put_cached_team_info(
                token_key=f"{token_key}_{idx % 5}",
                team_info={"team_id": f"T_{idx}"},
            )
            res = SlackSourceAdapter._get_cached_team_info(token_key=f"{token_key}_{idx % 5}")
            return str(res.get("team_id") if res else "")

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(worker, i) for i in range(50)]
            results = [f.result() for f in futures]

        assert all(r.startswith("T_") for r in results)
        SlackSourceAdapter._clear_all_caches()

    @pytest.mark.asyncio
    async def test_fetch_single_file_document_uses_share_message_ts_and_permalink(self) -> None:
        """Single-file streaming extracts sharing message ts/thread_ts from files.info shares."""
        SlackSourceAdapter._clear_all_caches()
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            file_ref="slack://C002/file/F123",
        )

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "files.info":
                return _make_response(
                    payload={
                        "ok": True,
                        "file": {
                            "id": "F123",
                            "name": "spec.pdf",
                            "created": 1700000000,
                            "user": "U1",
                            "size": 2048,
                            "mimetype": "application/pdf",
                            "url_private_download": "https://files.slack.com/spec.pdf",
                            "shares": {
                                "public": {
                                    "C002": [
                                        {
                                            "ts": "1700000000.000200",
                                            "thread_ts": "1700000000.000100",
                                        }
                                    ]
                                }
                            },
                        },
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "eng"}})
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

        assert len(docs) == 1
        doc = docs[0]
        assert doc.id == "slack://C002/file/F123"
        assert doc.metadata["message_ts"] == "1700000000.000200"
        assert doc.metadata["thread_ts"] == "1700000000.000100"
        assert doc.metadata["channel_id"] == "C002"
        assert doc.metadata["permalink"] == "https://testing.slack.com/archives/C002/p1700000000000200"

    @pytest.mark.asyncio
    async def test_fetch_single_file_document_without_shares_formats_valid_ts(self) -> None:
        """When files.info lacks shares for the channel, message_ts uses microsecond format and thread_ts is None."""
        SlackSourceAdapter._clear_all_caches()
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            file_ref="slack://C002/file/F456",
        )

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            if endpoint == "files.info":
                return _make_response(
                    payload={
                        "ok": True,
                        "file": {
                            "id": "F456",
                            "name": "notes.pdf",
                            "created": 1700000000,
                            "user": "U2",
                            "size": 1024,
                            "url_private_download": "https://files.slack.com/notes.pdf",
                        },
                    }
                )
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "eng"}})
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

        assert len(docs) == 1
        doc = docs[0]
        assert doc.metadata["message_ts"] == "1700000000.000000"
        assert doc.metadata["thread_ts"] is None
        assert doc.metadata["permalink"] == "https://testing.slack.com/archives/C002/p1700000000000000"

    def test_fallback_channel_cache_refreshes_expiry_after_ttl(self) -> None:
        """Fallback channel cache entry refreshes its TTL after expiry instead of staying permanently expired."""
        fake_time = 1000.0
        SlackSourceAdapter._set_clock(lambda: fake_time)
        SlackSourceAdapter._clear_all_caches()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            metadata_cache_ttl_seconds=60.0,
        )
        info_calls = 0

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            nonlocal info_calls
            info_calls += 1
            return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": f"chan-v{info_calls}"}})

        try:
            with patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get,
            ):
                # 1st call populates fallback cache
                assert SlackSourceAdapter._get_cached_channel_name(config=config, channel_id="C002") == "chan-v1"
                assert info_calls == 1
                # Within TTL -> cache hit
                assert SlackSourceAdapter._get_cached_channel_name(config=config, channel_id="C002") == "chan-v1"
                assert info_calls == 1

                # Expire TTL -> re-fetches and MUST refresh TTL
                fake_time += 61.0
                assert SlackSourceAdapter._get_cached_channel_name(config=config, channel_id="C002") == "chan-v2"
                assert info_calls == 2

                # Subsequent call within the refreshed TTL -> cache hit, no extra conversations.info
                fake_time += 10.0
                assert SlackSourceAdapter._get_cached_channel_name(config=config, channel_id="C002") == "chan-v2"
                assert info_calls == 2
        finally:
            import time

            SlackSourceAdapter._set_clock(time.monotonic)
            SlackSourceAdapter._clear_all_caches()

    def test_message_cache_evicts_expired_and_bounds_size(self) -> None:
        """_TTLCache evicts expired items and enforces max_size so _message_cache cannot grow unboundedly."""
        from docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter import _TTLCache

        fake_time = 100.0
        cache: _TTLCache[str, int] = _TTLCache(max_size=2, clock_getter=lambda: lambda: fake_time)

        cache.put(key="a", value=1, ttl=10.0)
        cache.put(key="b", value=2, ttl=10.0)
        # Adding a third entry evicts least recently used ("a")
        cache.put(key="c", value=3, ttl=10.0)
        assert cache.get(key="a") is None
        assert cache.get(key="b") == 2
        assert cache.get(key="c") == 3

        # Advancing clock causes expiry eviction on write/read
        fake_time += 11.0
        assert cache.get(key="b") is None
        cache.put(key="d", value=4, ttl=10.0)
        assert cache.snapshot_valid() == [("d", 4)]

    @pytest.mark.asyncio
    async def test_fetch_documents_propagates_slack_rate_limit_error(self) -> None:
        """fetch_documents must re-raise SlackRateLimitError instead of wrapping it in ValueError."""
        from docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter import SlackRateLimitError

        SlackSourceAdapter._clear_all_caches()
        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(
            api_token="xoxb-test-token",  # pragma: allowlist secret
            channel_ids=["C002"],
            message_ref="slack://C002/message/1700000000.000100",
        )

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": False, "error": "ratelimited"},
                status_code=429,
                headers={"Retry-After": "1"},
            )

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.post",
                side_effect=fake_post,
            ),
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep"),
            pytest.raises(SlackRateLimitError),
        ):
            _ = [doc async for doc in adapter.fetch_documents(config)]

    def test_download_file_retries_429_and_exhausts_with_rate_limit_error(self) -> None:
        """Task 5.3: _download_file honors Retry-After on 429 and raises SlackRateLimitError when exhausted."""
        from docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter import SlackRateLimitError

        adapter = SlackSourceAdapter()
        config = SlackSourceConfig(api_token="xoxb-test-token")  # pragma: allowlist secret

        # Case 1: Single 429 on download URL succeeds on retry
        download_attempts = 0

        def fake_get_retry(
            url: str,
            headers: dict[str, Any],
            params: dict[str, Any] | None = None,
            timeout: int = 30,
            stream: bool = False,
        ) -> Any:
            nonlocal download_attempts
            if "files.info" in url:
                return _make_response(
                    payload={
                        "ok": True,
                        "file": {
                            "id": "F1",
                            "size": 10,
                            "filetype": "pdf",
                            "url_private_download": "https://files.slack.com/f1.pdf",
                        },
                    }
                )
            download_attempts += 1
            if download_attempts == 1:
                return _make_response(payload={}, status_code=429, headers={"Retry-After": "3"})
            resp = MagicMock()
            resp.status_code = 200
            resp.headers = {"Content-Type": "application/pdf"}
            resp.raise_for_status.return_value = None
            resp.iter_content.return_value = [b"%PDF-1.4"]
            return resp

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get_retry,
            ),
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep") as mock_sleep,
        ):
            content = adapter._download_file(config=config, file_id="F1")

        assert content == b"%PDF-1.4"
        assert download_attempts == 2
        mock_sleep.assert_called_once_with(3.0)

        # Case 2: Repeated 429 exhausts retries and raises SlackRateLimitError
        def fake_get_exhaust(
            url: str,
            headers: dict[str, Any],
            params: dict[str, Any] | None = None,
            timeout: int = 30,
            stream: bool = False,
        ) -> Any:
            if "files.info" in url:
                return _make_response(
                    payload={
                        "ok": True,
                        "file": {
                            "id": "F1",
                            "size": 10,
                            "filetype": "pdf",
                            "url_private_download": "https://files.slack.com/f1.pdf",
                        },
                    }
                )
            return _make_response(payload={}, status_code=429, headers={"Retry-After": "1"})

        with (
            patch(
                "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.requests.get",
                side_effect=fake_get_exhaust,
            ),
            patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.time.sleep") as mock_sleep2,
            pytest.raises(SlackRateLimitError, match="file download for F1"),
        ):
            adapter._download_file(config=config, file_id="F1")

        assert mock_sleep2.call_count == 3

    def test_fetch_binary_content_cache_miss_uses_thread_ts_hint_for_reply(self) -> None:
        """On message cache miss, fetch_binary_content uses message_ref thread_ts hint to fetch reply via conversations.replies."""
        SlackSourceAdapter._clear_all_caches()
        adapter = SlackSourceAdapter()
        endpoints: list[str] = []

        def fake_post(url: str, headers: dict[str, Any], data: dict[str, Any], timeout: int) -> Any:
            return _make_response(
                payload={"ok": True, "team_id": "T01", "team": "testing", "url": "https://testing.slack.com/"}
            )

        def fake_get(url: str, headers: dict[str, Any], params: dict[str, Any], timeout: int) -> Any:
            endpoint = url.rsplit("/", 1)[-1]
            endpoints.append(endpoint)
            if endpoint == "users.list":
                return _make_response(payload={"ok": True, "members": [], "response_metadata": {"next_cursor": ""}})
            if endpoint == "conversations.info":
                return _make_response(payload={"ok": True, "channel": {"id": "C002", "name": "eng"}})
            if endpoint == "conversations.replies":
                assert params["ts"] == "1700000000.000100"
                return _make_response(
                    payload={
                        "ok": True,
                        "messages": [
                            {
                                "ts": "1700000000.000200",
                                "thread_ts": "1700000000.000100",
                                "user": "U2",
                                "text": "Recovered reply after cache miss",
                            }
                        ],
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
            raw = adapter.fetch_binary_content(
                source_id="slack://C002/message/1700000000.000200",
                provider_config={
                    "api_token": "xoxb-test-token",  # pragma: allowlist secret
                    "message_ref": "slack://C002/message/1700000000.000200?thread_ts=1700000000.000100",
                },
            )

        assert raw is not None
        assert "Recovered reply after cache miss" in raw.decode("utf-8")
        assert "conversations.replies" in endpoints
        assert "conversations.history" not in endpoints
