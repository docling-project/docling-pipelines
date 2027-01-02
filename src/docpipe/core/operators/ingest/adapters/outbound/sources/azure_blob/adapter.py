# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Azure Blob Storage source adapter using the azure-storage-blob SDK."""

import mimetypes
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Any, AsyncGenerator

from azure.core.credentials import AzureSasCredential
from azure.core.exceptions import AzureError, ClientAuthenticationError, HttpResponseError, ResourceNotFoundError
from azure.storage.blob import BlobPrefix, BlobServiceClient

from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.config import AzureBlobSourceConfig
from docpipe.core.operators.ingest.adapters.outbound.sources.factories.source_factory import (
    register_source_adapter,
)
from docpipe.core.operators.ingest.adapters.outbound.sources.object_store_common import ObjectStoreFilter
from docpipe.core.operators.ingest.domain.models import Document
from docpipe.core.operators.ingest.ports.outbound.document_source import DocumentSourcePort
from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.integrations.secrets.registry import cache_key_digest
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)

_AUTH_STATUS_CODES = (401, 403)


@register_source_adapter
class AzureBlobSourceAdapter(DocumentSourcePort):
    """
    Adapter for ingesting documents from an Azure Blob Storage container.

    Features:
    - Lazy paged listing of blobs under a prefix (recursive or one level)
    - Extension, size, hidden, empty and exclude-pattern filtering
    - Lazy loading: documents hold metadata only, binary content is downloaded on demand
    - Explicit credentials only: connection string, account URL with account key, or account URL with SAS token

    Error handling never logs exception text or tracebacks: Azure request URLs can carry a SAS token.
    """

    SOURCE_NAME = "azure_blob"
    SOURCE_DISPLAY_NAME = "Azure Blob Storage"
    SOURCE_DESCRIPTION = "Ingest documents from an Azure Blob Storage container"
    SOURCE_VERSION = "1.0.0"

    SOURCE_ID_SCHEME = "azure_blob://"

    def __init__(self) -> None:
        # One service client per credential set, so fetch_binary_content() does not reconnect for every document.
        self._client_cache: dict[str, Any] = {}

    @staticmethod
    def get_config_schema() -> type[AzureBlobSourceConfig]:
        """Get the Pydantic configuration model for the Azure Blob source."""
        return AzureBlobSourceConfig

    @staticmethod
    def build_config_from_operator_params(
        *,
        provider_config: dict,
        included_extensions: list[str] | None = None,
        max_files: int | None = None,
    ) -> AzureBlobSourceConfig:
        """
        Build the Azure Blob configuration from operator parameters.

        Args:
            provider_config: All provider-specific parameters including credentials.
            included_extensions: File extensions to include (optional)
            max_files: Maximum number of files the operator ingests. Stored on the config but not applied while
                listing, so unchanged documents cannot starve an incremental run.

        Returns:
            AzureBlobSourceConfig: Validated configuration object

        Raises:
            ValueError: If the configuration is invalid
        """
        provider_config = reveal_value(provider_config)
        config_dict = {
            "container": resolve_env_var(provider_config.get("container")),
            "connection_string": resolve_env_var(provider_config.get("connection_string")),
            "account_url": resolve_env_var(provider_config.get("account_url")),
            "account_key": resolve_env_var(provider_config.get("account_key")),
            "sas_token": resolve_env_var(provider_config.get("sas_token")),
            "prefix": resolve_env_var(provider_config.get("prefix", "")) or "",
            "recursive": provider_config.get("recursive", True),
            "file_extensions": included_extensions or [],
            "exclude_patterns": provider_config.get("exclude_patterns", []),
            "max_file_size_mb": provider_config.get("max_file_size_mb"),
            "skip_hidden_files": provider_config.get("skip_hidden_files", True),
            "skip_empty_files": provider_config.get("skip_empty_files", True),
            "max_files": max_files,
        }
        return AzureBlobSourceConfig(**{key: value for key, value in config_dict.items() if value is not None})

    async def fetch_documents(self, config: AzureBlobSourceConfig) -> AsyncGenerator[Document, None]:  # type: ignore[override]
        """
        List blobs lazily and yield one metadata-only document per eligible blob.

        Args:
            config: Validated Azure Blob configuration

        Yields:
            Document: Domain documents with empty content

        Raises:
            AzureError: If the listing fails. The error text is never logged here.
        """
        try:
            service_client = self._get_service_client(config=config)
            container_client = service_client.get_container_client(config.container)
            account_name = service_client.account_name
            logger.info("Listing Azure blobs in container '%s' with prefix '%s'", config.container, config.prefix)

            listed = 0
            yielded = 0
            for blob in self._iter_blobs(container_client=container_client, config=config):
                listed += 1
                if self._is_folder_marker(blob=blob):
                    continue
                if ObjectStoreFilter.should_skip(name=blob.name, size=blob.size, config=config):
                    continue
                yielded += 1
                yield self._build_document(blob=blob, account_name=account_name, config=config)

            logger.info(
                "Completed listing Azure container '%s': listed %s blobs, yielded %s after filtering",
                config.container,
                listed,
                yielded,
            )
        except AzureError as exc:
            logger.error("Azure Blob listing failed (%s, status %s)", type(exc).__name__, self._status_code(exc=exc))
            raise

    async def test_connection(self, config: AzureBlobSourceConfig) -> tuple[bool, str]:
        """
        Test the connection with one read-only listing request limited to a single blob.

        Args:
            config: Validated Azure Blob configuration

        Returns:
            Tuple[bool, str]: (success, fixed message that never contains credentials)
        """
        try:
            service_client = self._get_service_client(config=config)
            container_client = service_client.get_container_client(config.container)
            next(iter(container_client.list_blobs(name_starts_with=config.prefix or None, results_per_page=1)), None)
        except Exception as exc:
            logger.error("Azure Blob connection test failed (%s)", type(exc).__name__)
            return (False, self._connection_failure_message(exc=exc, container=config.container))
        return (True, f"Successfully connected to Azure Blob container '{config.container}'.")

    def fetch_binary_content(
        self,
        *,
        source_id: str,
        provider_config: dict[str, Any],
    ) -> bytes | None:
        """
        Download one blob on demand.

        Args:
            source_id: ``azure_blob://<account>/<container>/<blob>`` or a bare blob name in the configured container
            provider_config: All provider-specific parameters including credentials.

        Returns:
            bytes | None: Blob content, or None if the blob is missing, access is denied, the source_id names
                another account or container, or the download failed.
        """
        try:
            config = self.build_config_from_operator_params(provider_config=provider_config)
            service_client = self._get_service_client(config=config)
            blob_name = self._resolve_blob_name(
                source_id=source_id, account_name=service_client.account_name, container=config.container
            )
            if blob_name is None:
                logger.error("Azure source_id does not match the configured account and container")
                return None

            logger.info("Downloading binary content from Azure Blob: container=%s", config.container)
            blob_client = service_client.get_blob_client(container=config.container, blob=blob_name)
            content = bytes(blob_client.download_blob().readall())
            logger.info("Downloaded %d bytes from Azure Blob container '%s'", len(content), config.container)
            return content
        except AzureError as exc:
            logger.error("Azure Blob download failed (%s, status %s)", type(exc).__name__, self._status_code(exc=exc))
            return None
        except Exception as exc:
            logger.error("Azure Blob download failed (%s)", type(exc).__name__)
            return None

    def _get_service_client(self, *, config: AzureBlobSourceConfig) -> Any:
        """Return the cached service client for the credentials in ``config``, creating it on first use."""
        cache_key = cache_key_digest(
            namespace="azure_blob_source_client",
            parts=[config.connection_string, config.account_url, config.account_key, config.sas_token],
        )
        if cache_key not in self._client_cache:
            self._client_cache[cache_key] = self._create_service_client(config=config)
        return self._client_cache[cache_key]

    @staticmethod
    def _create_service_client(*, config: AzureBlobSourceConfig) -> Any:
        """Create a blob service client from the single credential mode in ``config``."""
        if config.connection_string:
            return BlobServiceClient.from_connection_string(config.connection_string)
        if config.account_key:
            return BlobServiceClient(account_url=str(config.account_url), credential=config.account_key)
        credential = AzureSasCredential((config.sas_token or "").lstrip("?"))
        return BlobServiceClient(account_url=str(config.account_url), credential=credential)

    @staticmethod
    def _iter_blobs(*, container_client: Any, config: AzureBlobSourceConfig) -> Iterator[Any]:
        """Iterate blobs under the prefix with the SDK's lazy pager, one page per request.

        Metadata is requested only to detect ``hdi_isfolder`` directory markers.
        """
        prefix = config.prefix or None
        if config.recursive:
            yield from container_client.list_blobs(name_starts_with=prefix, include=["metadata"])
            return
        for item in container_client.walk_blobs(name_starts_with=prefix, delimiter="/", include=["metadata"]):
            if not isinstance(item, BlobPrefix):
                yield item

    @staticmethod
    def _is_folder_marker(*, blob: Any) -> bool:
        """Return True for a directory placeholder blob (hierarchical namespace accounts)."""
        metadata = getattr(blob, "metadata", None) or {}
        return str(metadata.get("hdi_isfolder", "")).lower() == "true"

    @staticmethod
    def _build_document(*, blob: Any, account_name: str, config: AzureBlobSourceConfig) -> Document:
        """Build a metadata-only document from a listed blob."""
        name = str(blob.name)
        tier = getattr(blob, "blob_tier", None)
        metadata: dict[str, Any] = {
            "container": config.container,
            "blob_name": name,
            "etag": str(getattr(blob, "etag", "") or "").strip('"'),
        }
        if tier:
            metadata["access_tier"] = str(getattr(tier, "value", tier))

        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return Document(
            id=name,
            name=PurePosixPath(name).name,
            content=b"",  # Empty - binary loaded on-demand by downstream operators
            source_url=f"{AzureBlobSourceAdapter.SOURCE_ID_SCHEME}{account_name}/{config.container}/{name}",
            modified_time=getattr(blob, "last_modified", None),
            mimetype=content_type,
            size=blob.size,
            extension=PurePosixPath(name).suffix.lower(),
            metadata=metadata,
        )

    @staticmethod
    def _resolve_blob_name(*, source_id: str, account_name: str, container: str) -> str | None:
        """Return the blob name for a source_id of the configured account and container, else None."""
        scheme = AzureBlobSourceAdapter.SOURCE_ID_SCHEME
        if not source_id.startswith(scheme):
            return None if "://" in source_id else (source_id or None)
        account, _, remainder = source_id[len(scheme) :].partition("/")
        source_container, _, blob_name = remainder.partition("/")
        if account != account_name or source_container != container or not blob_name:
            return None
        return blob_name

    @staticmethod
    def _status_code(*, exc: BaseException) -> int | None:
        """Return the HTTP status code of an Azure error, if it has one."""
        status = getattr(exc, "status_code", None)
        return status if isinstance(status, int) else None

    @staticmethod
    def _connection_failure_message(*, exc: BaseException, container: str) -> str:
        """Map an exception to a fixed message. Never includes exception text, which can hold a SAS token."""
        status = AzureBlobSourceAdapter._status_code(exc=exc)
        if isinstance(exc, ResourceNotFoundError) or status == 404:
            return f"Container '{container}' was not found."
        if isinstance(exc, ClientAuthenticationError) or status in _AUTH_STATUS_CODES:
            return f"Azure rejected the credentials or access to container '{container}' is not permitted."
        if isinstance(exc, HttpResponseError):
            return f"Azure Blob Storage returned an error (HTTP {status}) for container '{container}'."
        if isinstance(exc, AzureError):
            return "Could not reach the Azure Blob Storage endpoint."
        return f"Invalid Azure Blob configuration or unexpected error ({type(exc).__name__})."
