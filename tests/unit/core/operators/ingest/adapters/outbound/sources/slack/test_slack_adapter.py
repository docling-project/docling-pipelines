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
            "slack://C002/message/1796119600.000100",
            "slack://C002/thread/not-a-ts",
            "https://example.slack.com/archives/C002/p1796119600000100",
            "",
        ],
    )
    def test_bind_file_reference_rejects_non_thread_references(self, file_reference: str) -> None:
        with pytest.raises(ValueError):
            SlackSourceAdapter.bind_file_reference(provider_config={}, file_reference=file_reference)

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

        def fake_get(url: str, headers: dict, timeout: int, params: dict | None = None):
            calls.append((url, headers))
            if url.endswith("/files.info"):
                assert params == {"file": "F1"}
                return _make_response(payload={"ok": True, "file": self._file("F1", "batch3-0449.pdf", filetype="pdf")})
            response = _make_response(payload={})
            response.headers = {"Content-Type": "application/pdf"}
            response.content = b"%PDF-1.7 invoice"
            return response

        with patch(f"{self.ADAPTER}.get", side_effect=fake_get):
            content = adapter.fetch_binary_content(
                source_id="slack://C002/file/F1",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert content == b"%PDF-1.7 invoice"
        assert calls[1][0] == "https://files.slack.com/F1/download/batch3-0449.pdf"
        assert calls[1][1] == {"Authorization": "Bearer xoxb-test-token"}  # pragma: allowlist secret

    def test_fetch_binary_content_rejects_html_login_page(self) -> None:
        adapter = SlackSourceAdapter()

        def fake_get(url: str, headers: dict, timeout: int, params: dict | None = None):
            if url.endswith("/files.info"):
                return _make_response(payload={"ok": True, "file": self._file("F1", "a.pdf", filetype="pdf")})
            response = _make_response(payload={})
            response.headers = {"Content-Type": "text/html; charset=utf-8"}
            response.content = b"<html>Sign in to Slack</html>"
            return response

        with patch(f"{self.ADAPTER}.get", side_effect=fake_get):
            content = adapter.fetch_binary_content(
                source_id="slack://C002/file/F1",
                provider_config={"api_token": "xoxb-test-token"},  # pragma: allowlist secret
            )

        assert content is None
