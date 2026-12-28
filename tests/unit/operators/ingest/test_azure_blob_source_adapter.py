# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the Azure Blob Storage ingest source adapter.

The Azure SDK is replaced by in-memory fakes - these tests never touch the network.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ResourceNotFoundError,
    ServiceRequestError,
)
from azure.storage.blob import BlobPrefix

from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob import adapter as adapter_module
from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.adapter import AzureBlobSourceAdapter
from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.config import AzureBlobSourceConfig
from docpipe.core.operators.ingest.adapters.outbound.sources.factories.source_factory import SourceAdapterFactory

SAS_SENTINEL = "sig=SAS-SENTINEL-VALUE"  # pragma: allowlist secret
MODIFIED = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


class FakeBlob:
    """Stands in for BlobProperties."""

    def __init__(self, name: str, *, size: int = 100, metadata: dict | None = None, tier: Any = "Hot") -> None:
        self.name = name
        self.size = size
        self.last_modified = MODIFIED
        self.etag = '"0x8DC123"'
        self.blob_tier = tier
        self.metadata = metadata


def make_prefix(name: str) -> BlobPrefix:
    """Build a BlobPrefix without contacting the service."""
    prefix = object.__new__(BlobPrefix)
    prefix.name = name
    return prefix


class FakeBlobClient:
    """Stands in for BlobClient."""

    def __init__(self, data: bytes | None, error: Exception | None) -> None:
        self._data = data
        self._error = error

    def download_blob(self) -> "FakeBlobClient":
        if self._error is not None:
            raise self._error
        return self

    def readall(self) -> bytes:
        assert self._data is not None
        return self._data


class FakeContainerClient:
    """Stands in for ContainerClient with a flat blob list."""

    def __init__(self, blobs: list[FakeBlob], error: Exception | None = None) -> None:
        self.blobs = blobs
        self.error = error
        self.list_calls: list[dict] = []
        self.walk_calls: list[dict] = []

    def list_blobs(self, name_starts_with=None, include=None, results_per_page=None):
        self.list_calls.append(
            {"name_starts_with": name_starts_with, "include": include, "results_per_page": results_per_page}
        )
        if self.error is not None:
            raise self.error
        prefix = name_starts_with or ""
        return iter([blob for blob in self.blobs if blob.name.startswith(prefix)])

    def walk_blobs(self, name_starts_with=None, delimiter="/", include=None):
        self.walk_calls.append({"name_starts_with": name_starts_with, "delimiter": delimiter, "include": include})
        prefix = name_starts_with or ""
        seen: set[str] = set()
        for blob in self.blobs:
            if not blob.name.startswith(prefix):
                continue
            rest = blob.name[len(prefix) :]
            if delimiter in rest:
                child = prefix + rest.split(delimiter, 1)[0] + delimiter
                if child not in seen:
                    seen.add(child)
                    yield make_prefix(child)
            else:
                yield blob


class FakeServiceClient:
    """Stands in for BlobServiceClient."""

    account_name = "acme"

    def __init__(self, blobs: list[FakeBlob] | None = None, *, data: dict[str, bytes] | None = None, error=None):
        self.container = FakeContainerClient(blobs or [], error=error)
        self._data = data or {}
        self._error = error
        self.requested_blobs: list[tuple[str, str]] = []

    def get_container_client(self, container: str) -> FakeContainerClient:
        return self.container

    def get_blob_client(self, *, container: str, blob: str) -> FakeBlobClient:
        self.requested_blobs.append((container, blob))
        return FakeBlobClient(self._data.get(blob), self._error)


@pytest.fixture
def install_service(monkeypatch):
    """Return a function that makes the adapter use the given fake service client."""

    def install(service: FakeServiceClient) -> FakeServiceClient:
        monkeypatch.setattr(AzureBlobSourceAdapter, "_create_service_client", staticmethod(lambda *, config: service))
        return service

    return install


def make_config(**overrides) -> AzureBlobSourceConfig:
    """Build a config in SAS mode with optional overrides."""
    params = {
        "container": "docs",
        "account_url": "https://acme.blob.core.windows.net",
        "sas_token": "sv=2024-01-01&sig=abc",  # pragma: allowlist secret
    }
    params.update(overrides)
    return AzureBlobSourceConfig(**params)


def make_provider_config(**overrides) -> dict:
    """Provider config as stored in a flow node."""
    params = {
        "container": "docs",
        "account_url": "https://acme.blob.core.windows.net",
        "sas_token": "sv=2024-01-01&sig=abc",  # pragma: allowlist secret
    }
    params.update(overrides)
    return params


async def collect(generator):
    """Collect an async generator into a list."""
    return [item async for item in generator]


def http_error(status: int, message: str = "request failed") -> HttpResponseError:
    """Build an HttpResponseError carrying a status code."""
    error = HttpResponseError(message=message)
    error.status_code = status
    return error


class TestRegistration:
    def test_adapter_is_registered(self):
        assert SourceAdapterFactory.is_registered("azure_blob")
        assert isinstance(SourceAdapterFactory.create("azure_blob"), AzureBlobSourceAdapter)

    def test_config_schema(self):
        assert AzureBlobSourceAdapter().get_config_schema() is AzureBlobSourceConfig


class TestBuildConfig:
    def test_builds_config_from_provider_config(self):
        config = AzureBlobSourceAdapter().build_config_from_operator_params(
            provider_config=make_provider_config(prefix="/docs/", recursive=False, max_file_size_mb=5),
            included_extensions=["pdf"],
            max_files=7,
        )
        assert config.container == "docs"
        assert config.prefix == "docs/"
        assert config.recursive is False
        assert config.file_extensions == [".pdf"]
        assert config.max_file_size_mb == 5
        assert config.max_files == 7

    def test_resolves_environment_variables(self, monkeypatch):
        monkeypatch.setenv("AZ_TEST_SAS", "sv=2024-01-01&sig=from-env")  # pragma: allowlist secret
        config = AzureBlobSourceAdapter().build_config_from_operator_params(
            provider_config=make_provider_config(sas_token="${AZ_TEST_SAS}")  # pragma: allowlist secret
        )
        assert config.sas_token == "sv=2024-01-01&sig=from-env"  # pragma: allowlist secret

    def test_missing_credentials_are_rejected(self):
        with pytest.raises(ValueError, match="No Azure credentials"):
            AzureBlobSourceAdapter().build_config_from_operator_params(provider_config={"container": "docs"})


class TestClientCreation:
    """Each credential mode builds the matching SDK client."""

    @pytest.fixture
    def recorded(self, monkeypatch):
        calls: dict[str, Any] = {}

        class RecordingClient:
            def __init__(self, account_url, credential=None):
                calls["init"] = {"account_url": account_url, "credential": credential}

            @classmethod
            def from_connection_string(cls, conn_str):
                calls["connection_string"] = conn_str
                return cls("https://from-connection-string", None)

        monkeypatch.setattr(adapter_module, "BlobServiceClient", RecordingClient)
        return calls

    def test_connection_string(self, recorded):
        config = AzureBlobSourceConfig(
            container="docs", connection_string="AccountName=acme;AccountKey=k"
        )  # pragma: allowlist secret
        AzureBlobSourceAdapter._create_service_client(config=config)
        assert recorded["connection_string"] == "AccountName=acme;AccountKey=k"  # pragma: allowlist secret

    def test_account_key(self, recorded):
        config = make_config(sas_token=None, account_key="the-key")  # pragma: allowlist secret
        AzureBlobSourceAdapter._create_service_client(config=config)
        assert recorded["init"] == {"account_url": "https://acme.blob.core.windows.net", "credential": "the-key"}

    def test_sas_token_strips_leading_question_mark(self, recorded):
        config = make_config(sas_token="?sv=2024-01-01&sig=abc")  # pragma: allowlist secret
        AzureBlobSourceAdapter._create_service_client(config=config)
        assert recorded["init"]["credential"].signature == "sv=2024-01-01&sig=abc"  # pragma: allowlist secret


class TestFetchDocuments:
    @pytest.mark.asyncio
    async def test_lists_blobs_under_prefix(self, install_service):
        service = install_service(
            FakeServiceClient(
                [FakeBlob("docs/a.pdf"), FakeBlob("docs/sub/b.docx"), FakeBlob("other/c.pdf")],
            )
        )
        documents = await collect(AzureBlobSourceAdapter().fetch_documents(make_config(prefix="docs/")))

        assert [doc.id for doc in documents] == ["docs/a.pdf", "docs/sub/b.docx"]
        assert service.container.list_calls[0]["name_starts_with"] == "docs/"
        assert not service.container.walk_calls

    @pytest.mark.asyncio
    async def test_non_recursive_excludes_nested_blobs(self, install_service):
        service = install_service(FakeServiceClient([FakeBlob("docs/a.pdf"), FakeBlob("docs/sub/b.docx")]))
        documents = await collect(
            AzureBlobSourceAdapter().fetch_documents(make_config(prefix="docs/", recursive=False))
        )

        assert [doc.id for doc in documents] == ["docs/a.pdf"]
        assert service.container.walk_calls[0]["delimiter"] == "/"

    @pytest.mark.asyncio
    async def test_folder_markers_are_skipped(self, install_service):
        install_service(
            FakeServiceClient(
                [
                    FakeBlob("docs/", size=0),
                    FakeBlob("docs/folder", size=10, metadata={"hdi_isfolder": "true"}),
                    FakeBlob("docs/real.pdf"),
                ]
            )
        )
        documents = await collect(AzureBlobSourceAdapter().fetch_documents(make_config()))
        assert [doc.id for doc in documents] == ["docs/real.pdf"]

    @pytest.mark.asyncio
    async def test_documents_are_metadata_only(self, install_service):
        install_service(FakeServiceClient([FakeBlob("docs/report.pdf", size=2048)]))
        (document,) = await collect(AzureBlobSourceAdapter().fetch_documents(make_config()))

        assert document.content == b""
        assert document.id == "docs/report.pdf"
        assert document.name == "report.pdf"
        assert document.source_url == "azure_blob://acme/docs/docs/report.pdf"
        assert document.modified_time == MODIFIED
        assert document.size == 2048
        assert document.extension == ".pdf"
        assert document.mimetype == "application/pdf"
        assert document.metadata == {
            "container": "docs",
            "blob_name": "docs/report.pdf",
            "etag": "0x8DC123",
            "access_tier": "Hot",
        }

    @pytest.mark.asyncio
    async def test_access_tier_is_omitted_when_absent(self, install_service):
        install_service(FakeServiceClient([FakeBlob("a.pdf", tier=None)]))
        (document,) = await collect(AzureBlobSourceAdapter().fetch_documents(make_config()))
        assert "access_tier" not in document.metadata

    @pytest.mark.asyncio
    async def test_metadata_holds_no_credential_or_endpoint(self, install_service):
        install_service(FakeServiceClient([FakeBlob("a.pdf")]))
        (document,) = await collect(AzureBlobSourceAdapter().fetch_documents(make_config()))
        text = str(document.metadata) + document.source_url
        assert "sig=" not in text
        assert "blob.core.windows.net" not in text

    @pytest.mark.asyncio
    async def test_filters_apply(self, install_service):
        install_service(
            FakeServiceClient(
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
        documents = await collect(AzureBlobSourceAdapter().fetch_documents(config))
        assert [doc.id for doc in documents] == ["a.pdf"]

    @pytest.mark.asyncio
    async def test_max_files_is_not_applied_while_listing(self, install_service):
        install_service(FakeServiceClient([FakeBlob(f"f{i}.pdf") for i in range(5)]))
        documents = await collect(AzureBlobSourceAdapter().fetch_documents(make_config(max_files=2)))
        assert len(documents) == 5

    @pytest.mark.asyncio
    async def test_listing_failure_is_raised_without_logging_error_text(self, install_service, caplog):
        install_service(FakeServiceClient(error=http_error(403, f"denied https://acme/docs?{SAS_SENTINEL}")))
        with caplog.at_level("DEBUG"), pytest.raises(HttpResponseError):
            await collect(AzureBlobSourceAdapter().fetch_documents(make_config()))
        assert SAS_SENTINEL not in caplog.text
        assert "Traceback" not in caplog.text
        assert "HttpResponseError" in caplog.text


class TestTestConnection:
    @pytest.mark.asyncio
    async def test_success_lists_one_blob(self, install_service):
        service = install_service(FakeServiceClient([FakeBlob("a.pdf")]))
        ok, message = await AzureBlobSourceAdapter().test_connection(make_config())

        assert ok is True
        assert "docs" in message
        assert service.container.list_calls[0]["results_per_page"] == 1

    @pytest.mark.asyncio
    async def test_container_not_found(self, install_service):
        install_service(FakeServiceClient(error=ResourceNotFoundError(message="nope")))
        ok, message = await AzureBlobSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "not found" in message

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "error",
        [ClientAuthenticationError(message="bad"), http_error(403), http_error(401)],
    )
    async def test_rejected_credentials(self, install_service, error):
        install_service(FakeServiceClient(error=error))
        ok, message = await AzureBlobSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "rejected the credentials" in message

    @pytest.mark.asyncio
    async def test_unreachable_endpoint(self, install_service):
        install_service(FakeServiceClient(error=ServiceRequestError(message="dns failure")))
        ok, message = await AzureBlobSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "Could not reach" in message

    @pytest.mark.asyncio
    async def test_other_http_error(self, install_service):
        install_service(FakeServiceClient(error=http_error(500)))
        ok, message = await AzureBlobSourceAdapter().test_connection(make_config())
        assert ok is False
        assert "HTTP 500" in message

    @pytest.mark.asyncio
    async def test_exception_text_with_sas_never_reaches_message_or_log(self, install_service, caplog):
        install_service(FakeServiceClient(error=http_error(403, f"GET https://acme/docs?{SAS_SENTINEL} denied")))
        with caplog.at_level("DEBUG"):
            ok, message = await AzureBlobSourceAdapter().test_connection(make_config())

        assert ok is False
        assert SAS_SENTINEL not in message
        assert SAS_SENTINEL not in caplog.text
        assert "Traceback" not in caplog.text

    @pytest.mark.asyncio
    async def test_unexpected_error_reports_class_only(self, install_service):
        install_service(FakeServiceClient(error=ValueError(f"malformed {SAS_SENTINEL}")))
        ok, message = await AzureBlobSourceAdapter().test_connection(make_config())
        assert ok is False
        assert SAS_SENTINEL not in message
        assert "ValueError" in message


class TestFetchBinaryContent:
    def test_downloads_by_source_uri(self, install_service):
        service = install_service(FakeServiceClient(data={"docs/a.pdf": b"%PDF-bytes"}))
        content = AzureBlobSourceAdapter().fetch_binary_content(
            source_id="azure_blob://acme/docs/docs/a.pdf", provider_config=make_provider_config()
        )
        assert content == b"%PDF-bytes"
        assert service.requested_blobs == [("docs", "docs/a.pdf")]

    def test_bare_blob_name_reads_from_configured_container(self, install_service):
        service = install_service(FakeServiceClient(data={"a.pdf": b"bytes"}))
        content = AzureBlobSourceAdapter().fetch_binary_content(
            source_id="a.pdf", provider_config=make_provider_config()
        )
        assert content == b"bytes"
        assert service.requested_blobs == [("docs", "a.pdf")]

    @pytest.mark.parametrize(
        "source_id",
        [
            "azure_blob://acme/other/a.pdf",
            "azure_blob://other-account/docs/a.pdf",
            "azure_blob://acme/docs",
            "azure_blob://acme/docs/",
            "gs://bucket/a.pdf",
            "",
        ],
    )
    def test_source_for_another_container_or_malformed_downloads_nothing(self, install_service, source_id):
        service = install_service(FakeServiceClient(data={"a.pdf": b"bytes"}))
        assert (
            AzureBlobSourceAdapter().fetch_binary_content(source_id=source_id, provider_config=make_provider_config())
            is None
        )
        assert service.requested_blobs == []

    def test_deleted_blob_returns_none(self, install_service):
        install_service(FakeServiceClient(error=ResourceNotFoundError(message="gone")))
        assert (
            AzureBlobSourceAdapter().fetch_binary_content(
                source_id="azure_blob://acme/docs/a.pdf", provider_config=make_provider_config()
            )
            is None
        )

    def test_invalid_provider_config_returns_none(self):
        assert (
            AzureBlobSourceAdapter().fetch_binary_content(source_id="a.pdf", provider_config={"container": "docs"})
            is None
        )

    def test_failure_logs_no_exception_text(self, install_service, caplog):
        install_service(FakeServiceClient(error=http_error(403, f"denied https://acme/docs?{SAS_SENTINEL}")))
        with caplog.at_level("DEBUG"):
            content = AzureBlobSourceAdapter().fetch_binary_content(
                source_id="a.pdf", provider_config=make_provider_config()
            )
        assert content is None
        assert SAS_SENTINEL not in caplog.text
        assert "Traceback" not in caplog.text

    def test_client_is_cached_per_credential_set(self, monkeypatch):
        created = []

        def create(*, config):
            created.append(config)
            return FakeServiceClient(data={"a.pdf": b"x"})

        monkeypatch.setattr(AzureBlobSourceAdapter, "_create_service_client", staticmethod(create))
        adapter = AzureBlobSourceAdapter()
        for _ in range(3):
            adapter.fetch_binary_content(source_id="a.pdf", provider_config=make_provider_config())
        adapter.fetch_binary_content(
            source_id="a.pdf",
            provider_config=make_provider_config(sas_token="sv=2024-01-01&sig=different"),  # pragma: allowlist secret
        )
        assert len(created) == 2
