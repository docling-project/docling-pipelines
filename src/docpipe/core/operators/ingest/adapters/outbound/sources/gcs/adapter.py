# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Google Cloud Storage source adapter using the google-cloud-storage SDK."""

import json
import mimetypes
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Any, AsyncGenerator

from google.api_core.exceptions import GoogleAPICallError, NotFound, RetryError
from google.auth.exceptions import GoogleAuthError, TransportError
from google.cloud.storage import Client as StorageClient
from requests.exceptions import RequestException

from docpipe.core.operators.ingest.adapters.outbound.sources.factories.source_factory import (
    register_source_adapter,
)
from docpipe.core.operators.ingest.adapters.outbound.sources.gcs.config import GcsSourceConfig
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
class GcsSourceAdapter(DocumentSourcePort):
    """
    Adapter for ingesting documents from a Google Cloud Storage bucket.

    Features:
    - Lazy paged listing of objects under a prefix (recursive or one level)
    - Extension, size, hidden, empty and exclude-pattern filtering
    - Lazy loading: documents hold metadata only, binary content is downloaded on demand
    - Explicit credentials only: an inline service account key or a service account key file

    Error handling never logs exception text or tracebacks, so credentials cannot leak through error messages.
    """

    SOURCE_NAME = "gcs"
    SOURCE_DISPLAY_NAME = "Google Cloud Storage"
    SOURCE_DESCRIPTION = "Ingest documents from a Google Cloud Storage bucket"
    SOURCE_VERSION = "1.0.0"

    SOURCE_ID_SCHEME = "gs://"

    def __init__(self) -> None:
        # One storage client per credential set, so fetch_binary_content() does not reconnect for every document.
        self._client_cache: dict[str, Any] = {}

    @staticmethod
    def get_config_schema() -> type[GcsSourceConfig]:
        """Get the Pydantic configuration model for the GCS source."""
        return GcsSourceConfig

    @staticmethod
    def build_config_from_operator_params(
        *,
        provider_config: dict,
        included_extensions: list[str] | None = None,
        max_files: int | None = None,
    ) -> GcsSourceConfig:
        """
        Build the GCS configuration from operator parameters.

        Args:
            provider_config: All provider-specific parameters including credentials.
            included_extensions: File extensions to include (optional)
            max_files: Maximum number of files the operator ingests. Stored on the config but not applied while
                listing, so unchanged documents cannot starve an incremental run.

        Returns:
            GcsSourceConfig: Validated configuration object

        Raises:
            ValueError: If the configuration is invalid
        """
        provider_config = reveal_value(provider_config)
        service_account_json = provider_config.get("service_account_json")
        if isinstance(service_account_json, str):
            service_account_json = resolve_env_var(service_account_json)
        config_dict = {
            "bucket": resolve_env_var(provider_config.get("bucket")),
            "service_account_json": service_account_json,
            "service_account_json_path": resolve_env_var(provider_config.get("service_account_json_path")),
            "project_id": resolve_env_var(provider_config.get("project_id")),
            "prefix": resolve_env_var(provider_config.get("prefix", "")) or "",
            "recursive": provider_config.get("recursive", True),
            "file_extensions": included_extensions or [],
            "exclude_patterns": provider_config.get("exclude_patterns", []),
            "max_file_size_mb": provider_config.get("max_file_size_mb"),
            "skip_hidden_files": provider_config.get("skip_hidden_files", True),
            "skip_empty_files": provider_config.get("skip_empty_files", True),
            "max_files": max_files,
        }
        return GcsSourceConfig(**{key: value for key, value in config_dict.items() if value is not None})

    async def fetch_documents(self, config: GcsSourceConfig) -> AsyncGenerator[Document, None]:  # type: ignore[override]
        """
        List objects lazily and yield one metadata-only document per eligible object.

        Args:
            config: Validated GCS configuration

        Yields:
            Document: Domain documents with empty content

        Raises:
            GoogleAPICallError: If the listing fails. The error text is never logged here.
        """
        try:
            client = self._get_client(config=config)
            logger.info("Listing GCS objects in bucket '%s' with prefix '%s'", config.bucket, config.prefix)

            listed = 0
            yielded = 0
            for blob in self._iter_blobs(client=client, config=config):
                listed += 1
                if ObjectStoreFilter.should_skip(name=blob.name, size=blob.size, config=config):
                    continue
                yielded += 1
                yield self._build_document(blob=blob, config=config)

            logger.info(
                "Completed listing GCS bucket '%s': listed %s objects, yielded %s after filtering",
                config.bucket,
                listed,
                yielded,
            )
        except (GoogleAPICallError, GoogleAuthError) as exc:
            logger.error("GCS listing failed (%s, status %s)", type(exc).__name__, self._status_code(exc=exc))
            raise

    async def test_connection(self, config: GcsSourceConfig) -> tuple[bool, str]:
        """
        Test the connection with one read-only listing request limited to a single object.

        Args:
            config: Validated GCS configuration

        Returns:
            Tuple[bool, str]: (success, fixed message that never contains credentials)
        """
        try:
            client = self._get_client(config=config)
            next(iter(client.list_blobs(config.bucket, prefix=config.prefix or None, max_results=1)), None)
        except Exception as exc:
            logger.error("GCS connection test failed (%s)", type(exc).__name__)
            return (False, self._connection_failure_message(exc=exc, bucket=config.bucket))
        return (True, f"Successfully connected to GCS bucket '{config.bucket}'.")

    def fetch_binary_content(
        self,
        *,
        source_id: str,
        provider_config: dict[str, Any],
    ) -> bytes | None:
        """
        Download one object on demand.

        Args:
            source_id: ``gs://<bucket>/<object>`` or a bare object name in the configured bucket
            provider_config: All provider-specific parameters including credentials.

        Returns:
            bytes | None: Object content, or None if the object is missing, access is denied, the source_id names
                another bucket, or the download failed.
        """
        try:
            config = self.build_config_from_operator_params(provider_config=provider_config)
            object_name = self._resolve_object_name(source_id=source_id, bucket=config.bucket)
            if object_name is None:
                logger.error("GCS source_id does not match the configured bucket")
                return None

            logger.info("Downloading binary content from GCS: bucket=%s", config.bucket)
            client = self._get_client(config=config)
            content = bytes(client.bucket(config.bucket).blob(object_name).download_as_bytes())
            logger.info("Downloaded %d bytes from GCS bucket '%s'", len(content), config.bucket)
            return content
        except (GoogleAPICallError, GoogleAuthError) as exc:
            logger.error("GCS download failed (%s, status %s)", type(exc).__name__, self._status_code(exc=exc))
            return None
        except Exception as exc:
            logger.error("GCS download failed (%s)", type(exc).__name__)
            return None

    def _get_client(self, *, config: GcsSourceConfig) -> Any:
        """Return the cached storage client for the credentials in ``config``, creating it on first use."""
        service_account = (
            json.dumps(config.service_account_json, sort_keys=True) if config.service_account_json else None
        )
        cache_key = cache_key_digest(
            namespace="gcs_source_client",
            parts=[service_account, config.service_account_json_path, config.project_id],
        )
        if cache_key not in self._client_cache:
            self._client_cache[cache_key] = self._create_client(config=config)
        return self._client_cache[cache_key]

    @staticmethod
    def _create_client(*, config: GcsSourceConfig) -> Any:
        """Create a storage client from the single service account mode in ``config``."""
        if config.service_account_json:
            return StorageClient.from_service_account_info(config.service_account_json, project=config.project_id)
        return StorageClient.from_service_account_json(config.service_account_json_path, project=config.project_id)

    @staticmethod
    def _iter_blobs(*, client: Any, config: GcsSourceConfig) -> Iterator[Any]:
        """Iterate objects under the prefix with the SDK's lazy pager, one page per request.

        With a delimiter the pager yields only objects directly under the prefix; nested prefixes are not items.
        """
        yield from client.list_blobs(
            config.bucket,
            prefix=config.prefix or None,
            delimiter=None if config.recursive else "/",
        )

    @staticmethod
    def _build_document(*, blob: Any, config: GcsSourceConfig) -> Document:
        """Build a metadata-only document from a listed object."""
        name = str(blob.name)
        content_type = blob.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
        metadata: dict[str, Any] = {
            "bucket": config.bucket,
            "object_name": name,
            "generation": blob.generation,
            "etag": blob.etag.strip('"') if isinstance(blob.etag, str) else blob.etag,
            "storage_class": blob.storage_class,
        }
        return Document(
            id=name,
            name=PurePosixPath(name).name,
            content=b"",  # Empty - binary loaded on-demand by downstream operators
            source_url=f"{GcsSourceAdapter.SOURCE_ID_SCHEME}{config.bucket}/{name}",
            modified_time=blob.updated,
            mimetype=content_type,
            size=blob.size,
            extension=PurePosixPath(name).suffix.lower(),
            metadata=metadata,
        )

    @staticmethod
    def _resolve_object_name(*, source_id: str, bucket: str) -> str | None:
        """Return the object name for a source_id of the configured bucket, else None."""
        scheme = GcsSourceAdapter.SOURCE_ID_SCHEME
        if not source_id.startswith(scheme):
            return None if "://" in source_id else (source_id or None)
        source_bucket, _, object_name = source_id[len(scheme) :].partition("/")
        if source_bucket != bucket or not object_name:
            return None
        return object_name

    @staticmethod
    def _status_code(*, exc: BaseException) -> int | None:
        """Return the HTTP status code of a Google API error, if it has one."""
        status = getattr(exc, "code", None)
        return status if isinstance(status, int) else None

    @staticmethod
    def _connection_failure_message(*, exc: BaseException, bucket: str) -> str:
        """Map an exception to a fixed message. Never includes exception text."""
        status = GcsSourceAdapter._status_code(exc=exc)
        if isinstance(exc, NotFound) or status == 404:
            return f"Bucket '{bucket}' was not found."
        if status in _AUTH_STATUS_CODES:
            return f"Google rejected the credentials or access to bucket '{bucket}' is not permitted."
        if isinstance(exc, (TransportError, RetryError, RequestException)):
            return "Could not reach the Google Cloud Storage endpoint."
        if isinstance(exc, GoogleAPICallError):
            return f"Google Cloud Storage returned an error (HTTP {status}) for bucket '{bucket}'."
        if isinstance(exc, GoogleAuthError):
            return f"Google rejected the credentials or access to bucket '{bucket}' is not permitted."
        return f"Invalid GCS configuration or unexpected error ({type(exc).__name__})."
