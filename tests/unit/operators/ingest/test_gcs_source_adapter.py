# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the Google Cloud Storage ingest source adapter.

The Google SDK is replaced by in-memory fakes - these tests never touch the network.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from google.api_core.exceptions import Forbidden, NotFound, ServiceUnavailable, Unauthorized
from google.auth.exceptions import RefreshError, TransportError

from docpipe.core.operators.ingest.adapters.outbound.sources.factories.source_factory import SourceAdapterFactory
from docpipe.core.operators.ingest.adapters.outbound.sources.gcs import adapter as adapter_module
from docpipe.core.operators.ingest.adapters.outbound.sources.gcs.adapter import GcsSourceAdapter
from docpipe.core.operators.ingest.adapters.outbound.sources.gcs.config import GcsSourceConfig

KEY_SENTINEL = "PRIVATE-KEY-SENTINEL-VALUE"  # pragma: allowlist secret
MODIFIED = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)
SERVICE_ACCOUNT = {
    "type": "service_account",
    "project_id": "acme-project",
    "private_key": KEY_SENTINEL,
    "client_email": "reader@acme-project.iam.gserviceaccount.com",
}


class FakeBlob:
    """Stands in for google.cloud.storage.Blob."""

    def __init__(self, name: str, *, size: int = 100, content_type: str | None = "application/pdf") -> None:
        self.name = name
        self.size = size
        self.content_type = content_type
        self.updated = MODIFIED
        self.generation = 1712345678901234
        self.etag = "CJ/abc="
        self.storage_class = "STANDARD"


class FakeBlobHandle:
    """Stands in for a Blob handle used for downloads."""

    def __init__(self, data: bytes | None, error: Exception | None) -> None:
        self._data = data
        self._error = error

    def download_as_bytes(self) -> bytes:
        if self._error is not None:
            raise self._error
        assert self._data is not None
        return self._data


class FakeBucket:
    """Stands in for google.cloud.storage.Bucket."""

    def __init__(self, client: "FakeClient", name: str) -> None:
        self._client = client
        self.name = name

    def blob(self, object_name: str) -> FakeBlobHandle:
        self._client.requested_objects.append((self.name, object_name))
        return FakeBlobHandle(self._client.data.get(object_name), self._client.error)


class FakeClient:
    """Stands in for google.cloud.storage.Client."""

    def __init__(self, blobs: list[FakeBlob] | None = None, *, data: dict[str, bytes] | None = None, error=None):
        self.blobs = blobs or []
        self.data = data or {}
        self.error = error
        self.list_calls: list[dict] = []
        self.requested_objects: list[tuple[str, str]] = []

    def list_blobs(self, bucket, prefix=None, delimiter=None, max_results=None):
        self.list_calls.append({"bucket": bucket, "prefix": prefix, "delimiter": delimiter, "max_results": max_results})
        if self.error is not None:
            raise self.error
        start = prefix or ""
        matches = []
        for blob in self.blobs:
            if not blob.name.startswith(start):
                continue
            if delimiter and delimiter in blob.name[len(start) :]:
                continue  # nested object: reported as a prefix by the real pager, never as an item
            matches.append(blob)
        return iter(matches[:max_results] if max_results else matches)

    def bucket(self, name: str) -> FakeBucket:
        return FakeBucket(self, name)


@pytest.fixture
def install_client(monkeypatch):
    """Return a function that makes the adapter use the given fake storage client."""

    def install(client: FakeClient) -> FakeClient:
        monkeypatch.setattr(GcsSourceAdapter, "_create_client", staticmethod(lambda *, config: client))
        return client

    return install


def make_config(**overrides) -> GcsSourceConfig:
    """Build a config in inline service account mode with optional overrides."""
    params = {"bucket": "docs", "service_account_json": SERVICE_ACCOUNT}
    params.update(overrides)
    return GcsSourceConfig(**params)


def make_provider_config(**overrides) -> dict:
    """Provider config as stored in a flow node."""
    params = {"bucket": "docs", "service_account_json": dict(SERVICE_ACCOUNT)}
    params.update(overrides)
    return params


async def collect(generator):
    """Collect an async generator into a list."""
    return [item async for item in generator]


class TestRegistration:
    def test_adapter_is_registered(self):
        assert SourceAdapterFactory.is_registered("gcs")
        assert isinstance(SourceAdapterFactory.create("gcs"), GcsSourceAdapter)

    def test_config_schema(self):
        assert GcsSourceAdapter().get_config_schema() is GcsSourceConfig


class TestBuildConfig:
    def test_builds_config_from_provider_config(self):
        config = GcsSourceAdapter().build_config_from_operator_params(
            provider_config=make_provider_config(
                prefix="/docs/", recursive=False, max_file_size_mb=5, project_id="acme-project"
            ),
            included_extensions=["pdf"],
            max_files=7,
        )
        assert config.bucket == "docs"
        assert config.prefix == "docs/"
        assert config.recursive is False
        assert config.file_extensions == [".pdf"]
        assert config.max_file_size_mb == 5
        assert config.max_files == 7
        assert config.project_id == "acme-project"

    def test_resolves_environment_variables(self, monkeypatch):
        monkeypatch.setenv("GCS_TEST_KEY_PATH", "/secrets/from-env.json")
        config = GcsSourceAdapter().build_config_from_operator_params(
            provider_config={"bucket": "docs", "service_account_json_path": "${GCS_TEST_KEY_PATH}"}
        )
        assert config.service_account_json_path == "/secrets/from-env.json"

    def test_inline_json_string_is_accepted(self):
        config = GcsSourceAdapter().build_config_from_operator_params(
            provider_config={"bucket": "docs", "service_account_json": '{"type": "service_account"}'}
        )
        assert config.service_account_json == {"type": "service_account"}

    def test_missing_credentials_are_rejected(self):
        with pytest.raises(ValueError, match="No Google Cloud credentials"):
            GcsSourceAdapter().build_config_from_operator_params(provider_config={"bucket": "docs"})


class TestClientCreation:
    """Each credential mode builds the matching SDK client."""

    @pytest.fixture
    def recorded(self, monkeypatch):
        calls: dict[str, Any] = {}

        class RecordingClient:
            @classmethod
            def from_service_account_info(cls, info, project=None):
                calls["info"] = {"info": info, "project": project}
                return cls()

            @classmethod
            def from_service_account_json(cls, path, project=None):
                calls["path"] = {"path": path, "project": project}
                return cls()

        monkeypatch.setattr(adapter_module, "StorageClient", RecordingClient)
        return calls

    def test_inline_service_account(self, recorded):
        GcsSourceAdapter._create_client(config=make_config(project_id="p1"))
        assert recorded["info"] == {"info": SERVICE_ACCOUNT, "project": "p1"}
        assert "path" not in recorded

    def test_key_file_path(self, recorded):
        config = make_config(service_account_json=None, service_account_json_path="/secrets/key.json")
        GcsSourceAdapter._create_client(config=config)
        assert recorded["path"] == {"path": "/secrets/key.json", "project": None}
        assert "info" not in recorded


class TestFetchDocuments:
    @pytest.mark.asyncio
    async def test_lists_objects_under_prefix(self, install_client):
        client = install_client(
            FakeClient([FakeBlob("docs/a.pdf"), FakeBlob("docs/sub/b.docx"), FakeBlob("other/c.pdf")])
        )
        documents = await collect(GcsSourceAdapter().fetch_documents(make_config(prefix="docs/")))

        assert [doc.id for doc in documents] == ["docs/a.pdf", "docs/sub/b.docx"]
        assert client.list_calls[0]["bucket"] == "docs"
        assert client.list_calls[0]["prefix"] == "docs/"
        assert client.list_calls[0]["delimiter"] is None

    @pytest.mark.asyncio
    async def test_non_recursive_uses_delimiter(self, install_client):
        client = install_client(FakeClient([FakeBlob("docs/a.pdf"), FakeBlob("docs/sub/b.docx")]))
        documents = await collect(GcsSourceAdapter().fetch_documents(make_config(prefix="docs/", recursive=False)))

        assert [doc.id for doc in documents] == ["docs/a.pdf"]
        assert client.list_calls[0]["delimiter"] == "/"

    @pytest.mark.asyncio
    async def test_empty_prefix_lists_whole_bucket(self, install_client):
        client = install_client(FakeClient([FakeBlob("a.pdf")]))
        await collect(GcsSourceAdapter().fetch_documents(make_config()))
        assert client.list_calls[0]["prefix"] is None

    @pytest.mark.asyncio
    async def test_folder_placeholders_are_skipped(self, install_client):
        install_client(FakeClient([FakeBlob("docs/", size=0), FakeBlob("docs/sub/", size=10), FakeBlob("docs/a.pdf")]))
        documents = await collect(GcsSourceAdapter().fetch_documents(make_config()))
        assert [doc.id for doc in documents] == ["docs/a.pdf"]

    @pytest.mark.asyncio
    async def test_documents_are_metadata_only(self, install_client):
        install_client(FakeClient([FakeBlob("docs/report.pdf", size=2048)]))
        (document,) = await collect(GcsSourceAdapter().fetch_documents(make_config()))

        assert document.content == b""
        assert document.id == "docs/report.pdf"
        assert document.name == "report.pdf"
        assert document.source_url == "gs://docs/docs/report.pdf"
        assert document.modified_time == MODIFIED
        assert document.size == 2048
        assert document.extension == ".pdf"
        assert document.mimetype == "application/pdf"
        assert document.metadata == {
            "bucket": "docs",
            "object_name": "docs/report.pdf",
            "generation": 1712345678901234,
            "etag": "CJ/abc=",
            "storage_class": "STANDARD",
        }

    @pytest.mark.asyncio
    async def test_mimetype_is_guessed_when_content_type_is_absent(self, install_client):
        install_client(FakeClient([FakeBlob("a.txt", content_type=None), FakeBlob("b.unknownext", content_type=None)]))
        documents = await collect(GcsSourceAdapter().fetch_documents(make_config()))
        assert [doc.mimetype for doc in documents] == ["text/plain", "application/octet-stream"]

    @pytest.mark.asyncio
    async def test_metadata_holds_no_credential(self, install_client):
        install_client(FakeClient([FakeBlob("a.pdf")]))
        (document,) = await collect(GcsSourceAdapter().fetch_documents(make_config()))
        assert KEY_SENTINEL not in str(document.metadata) + document.source_url

    @pytest.mark.asyncio
    async def test_filters_apply(self, install_client):
        install_client(
            FakeClient(
                [
                    FakeBlob("a.pdf"),
                    FakeBlob("b.csv"),
                    FakeBlob("empty.pdf", size=0),
                    FakeBlob(".hidden/c.pdf"),
                    FakeBlob("big.pdf", size=5 * 1024 * 1024),
                    FakeBlob("skip.pdf"),
                ]
            )
        )
        config = make_config(file_extensions=["pdf"], max_file_size_mb=1, exclude_patterns=["skip.*"])
        documents = await collect(GcsSourceAdapter().fetch_documents(config))
        assert [doc.id for doc in documents] == ["a.pdf"]

    @pytest.mark.asyncio
    async def test_max_files_is_not_applied_while_listing(self, install_client):
        install_client(FakeClient([FakeBlob(f"f{i}.pdf") for i in range(5)]))
        documents = await collect(GcsSourceAdapter().fetch_documents(make_config(max_files=2)))
        assert len(documents) == 5

    @pytest.mark.asyncio
    async def test_listing_failure_is_raised_without_logging_error_text(self, install_client, caplog):
        install_client(FakeClient(error=Forbidden(f"denied {KEY_SENTINEL}")))
        with caplog.at_level("DEBUG"), pytest.raises(Forbidden):
            await collect(GcsSourceAdapter().fetch_documents(make_config()))
        assert KEY_SENTINEL not in caplog.text
        assert "Traceback" not in caplog.text
        assert "Forbidden" in caplog.text


class TestTestConnection:
    @pytest.mark.asyncio
    async def test_success_lists_one_object(self, install_client):
        client = install_client(FakeClient([FakeBlob("a.pdf"), FakeBlob("b.pdf")]))
        ok, message = await GcsSourceAdapter().test_connection(make_config())

        assert ok is True
        assert "docs" in message
        assert client.list_calls[0]["max_results"] == 1

    @pytest.mark.asyncio
    async def test_bucket_not_found(self, install_client):
        install_client(FakeClient(error=NotFound("nope")))
        ok, message = await GcsSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "not found" in message

    @pytest.mark.asyncio
    @pytest.mark.parametrize("error", [Forbidden("no"), Unauthorized("no"), RefreshError("bad key")])
    async def test_rejected_credentials(self, install_client, error):
        install_client(FakeClient(error=error))
        ok, message = await GcsSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "rejected the credentials" in message

    @pytest.mark.asyncio
    async def test_unreachable_endpoint(self, install_client):
        install_client(FakeClient(error=TransportError("dns failure")))
        ok, message = await GcsSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "Could not reach" in message

    @pytest.mark.asyncio
    async def test_other_http_error(self, install_client):
        install_client(FakeClient(error=ServiceUnavailable("busy")))
        ok, message = await GcsSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "HTTP 503" in message

    @pytest.mark.asyncio
    async def test_exception_text_never_reaches_message_or_log(self, install_client, caplog):
        install_client(FakeClient(error=Forbidden(f"key {KEY_SENTINEL} denied")))
        with caplog.at_level("DEBUG"):
            ok, message = await GcsSourceAdapter().test_connection(make_config())

        assert ok is False
        assert KEY_SENTINEL not in message
        assert KEY_SENTINEL not in caplog.text
        assert "Traceback" not in caplog.text

    @pytest.mark.asyncio
    async def test_unexpected_error_reports_class_only(self, install_client):
        install_client(FakeClient(error=ValueError(f"malformed {KEY_SENTINEL}")))
        ok, message = await GcsSourceAdapter().test_connection(make_config())
        assert ok is False
        assert KEY_SENTINEL not in message
        assert "ValueError" in message

    @pytest.mark.asyncio
    async def test_missing_key_file_reports_class_only(self, monkeypatch):
        def fail(*, config):
            raise FileNotFoundError("/secrets/missing.json")

        monkeypatch.setattr(GcsSourceAdapter, "_create_client", staticmethod(fail))
        config = make_config(service_account_json=None, service_account_json_path="/secrets/missing.json")
        ok, message = await GcsSourceAdapter().test_connection(config)
        assert ok is False
        assert "FileNotFoundError" in message
        assert "missing.json" not in message


class TestFetchBinaryContent:
    def test_downloads_by_source_uri(self, install_client):
        client = install_client(FakeClient(data={"docs/a.pdf": b"%PDF-bytes"}))
        content = GcsSourceAdapter().fetch_binary_content(
            source_id="gs://docs/docs/a.pdf", provider_config=make_provider_config()
        )
        assert content == b"%PDF-bytes"
        assert client.requested_objects == [("docs", "docs/a.pdf")]

    def test_bare_object_name_reads_from_configured_bucket(self, install_client):
        client = install_client(FakeClient(data={"a.pdf": b"bytes"}))
        content = GcsSourceAdapter().fetch_binary_content(source_id="a.pdf", provider_config=make_provider_config())
        assert content == b"bytes"
        assert client.requested_objects == [("docs", "a.pdf")]

    @pytest.mark.parametrize(
        "source_id",
        ["gs://other/a.pdf", "gs://docs", "gs://docs/", "azure_blob://acme/docs/a.pdf", ""],
    )
    def test_source_for_another_bucket_or_malformed_downloads_nothing(self, install_client, source_id):
        client = install_client(FakeClient(data={"a.pdf": b"bytes"}))
        assert (
            GcsSourceAdapter().fetch_binary_content(source_id=source_id, provider_config=make_provider_config()) is None
        )
        assert client.requested_objects == []

    def test_deleted_object_returns_none(self, install_client):
        install_client(FakeClient(error=NotFound("gone")))
        assert (
            GcsSourceAdapter().fetch_binary_content(source_id="gs://docs/a.pdf", provider_config=make_provider_config())
            is None
        )

    def test_invalid_provider_config_returns_none(self):
        assert GcsSourceAdapter().fetch_binary_content(source_id="a.pdf", provider_config={"bucket": "docs"}) is None

    def test_failure_logs_no_exception_text(self, install_client, caplog):
        install_client(FakeClient(error=Forbidden(f"denied {KEY_SENTINEL}")))
        with caplog.at_level("DEBUG"):
            content = GcsSourceAdapter().fetch_binary_content(source_id="a.pdf", provider_config=make_provider_config())
        assert content is None
        assert KEY_SENTINEL not in caplog.text
        assert "Traceback" not in caplog.text

    def test_client_is_cached_per_credential_set(self, monkeypatch):
        created = []

        def create(*, config):
            created.append(config)
            return FakeClient(data={"a.pdf": b"x"})

        monkeypatch.setattr(GcsSourceAdapter, "_create_client", staticmethod(create))
        adapter = GcsSourceAdapter()
        for _ in range(3):
            adapter.fetch_binary_content(source_id="a.pdf", provider_config=make_provider_config())
        adapter.fetch_binary_content(
            source_id="a.pdf",
            provider_config=make_provider_config(service_account_json={**SERVICE_ACCOUNT, "client_email": "x@y.z"}),
        )
        assert len(created) == 2
