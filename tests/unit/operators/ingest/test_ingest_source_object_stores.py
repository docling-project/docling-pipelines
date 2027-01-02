# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""End-to-end IngestSourceOperator tests for azure_blob and gcs with mocked SDKs."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants, Metrics
from docpipe.core.operators.ingest.ingest_source import IngestSourceOperator


class _FakeAzureBlob:
    def __init__(self, *, name: str, size: int, modified: datetime) -> None:
        self.name = name
        self.size = size
        self.last_modified = modified
        self.etag = '"0x1"'
        self.blob_tier = "Hot"
        self.metadata: dict[str, str] = {}


class _FakeGcsBlob:
    def __init__(self, *, name: str, size: int, updated: datetime) -> None:
        self.name = name
        self.size = size
        self.updated = updated
        self.content_type = "application/pdf"
        self.generation = 1
        self.etag = "etag-1"
        self.storage_class = "STANDARD"


def _make_azure_client(blobs: list[_FakeAzureBlob]) -> MagicMock:
    container_client = MagicMock()
    container_client.list_blobs.return_value = iter(blobs)
    service_client = MagicMock()
    service_client.account_name = "acme"
    service_client.get_container_client.return_value = container_client
    return service_client


def _make_gcs_client(blobs: list[_FakeGcsBlob]) -> MagicMock:
    client = MagicMock()
    client.list_blobs.return_value = iter(blobs)
    return client


def test_azure_blob_operator_produces_skips_unchanged_and_stops_at_max_files(tmp_path) -> None:
    modified = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)
    blobs = [_FakeAzureBlob(name=f"docs/f{i}.pdf", size=128, modified=modified) for i in range(5)]

    config = {
        "provider": "azure_blob",
        "provider_config": {
            "container": "docs",
            "account_url": "https://acme.blob.core.windows.net",
            "sas_token": "sv=2024-01-01&sig=test",
            "prefix": "docs/",
        },
        "max_files": 2,
        "job_id": "job-az",
        DocpipeConstants.DATA_STORAGE_TYPE: "local",
    }

    inc_service = MagicMock()
    inc_service.get_all_processed_docs.return_value = {}

    with (
        patch(
            "docpipe.core.operators.ingest.ingest_source.get_incremental_update_service",
            return_value=inc_service,
        ),
        patch(
            "docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.adapter.BlobServiceClient",
            return_value=_make_azure_client(blobs),
        ),
    ):
        op = IngestSourceOperator(config)
        tables, _meta = op.transform(pa.table({}))

        assert len(tables) == 1
        table = tables[0]
        assert len(table) == 2

        # Second run: mark the first document as already processed with the same modified_time
        first_id = table["id"][0].as_py()
        first_mtime = table["modified_time"][0].as_py()
        inc_service.get_all_processed_docs.return_value = {first_id: {"modified_time": first_mtime}}

        op2 = IngestSourceOperator(config)
        with patch(
            "docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.adapter.BlobServiceClient",
            return_value=_make_azure_client(blobs),
        ):
            tables2, meta2 = op2.transform(pa.table({}))

        assert len(tables2[0]) == 2
        skipped = meta2[Metrics.External.SKIPPED_DOCS]
        assert any(entry["id"] == first_id and entry["reason"] == "Document already processed" for entry in skipped)


def test_gcs_operator_produces_skips_unchanged_and_stops_at_max_files(tmp_path) -> None:
    updated = datetime(2026, 2, 10, 8, 30, 0, tzinfo=UTC)
    blobs = [_FakeGcsBlob(name=f"docs/f{i}.pdf", size=256, updated=updated) for i in range(5)]

    config = {
        "provider": "gcs",
        "provider_config": {
            "bucket": "docs-bucket",
            "service_account_json": {"type": "service_account", "project_id": "p1"},
            "prefix": "docs/",
        },
        "max_files": 2,
        "job_id": "job-gcs",
        DocpipeConstants.DATA_STORAGE_TYPE: "local",
    }

    inc_service = MagicMock()
    inc_service.get_all_processed_docs.return_value = {}

    with (
        patch(
            "docpipe.core.operators.ingest.ingest_source.get_incremental_update_service",
            return_value=inc_service,
        ),
        patch(
            "docpipe.core.operators.ingest.adapters.outbound.sources.gcs.adapter.StorageClient.from_service_account_info",
            return_value=_make_gcs_client(blobs),
        ),
    ):
        op = IngestSourceOperator(config)
        tables, _meta = op.transform(pa.table({}))

        assert len(tables) == 1
        table = tables[0]
        assert len(table) == 2

        first_id = table["id"][0].as_py()
        first_mtime = table["modified_time"][0].as_py()
        inc_service.get_all_processed_docs.return_value = {first_id: {"modified_time": first_mtime}}

        op2 = IngestSourceOperator(config)
        with patch(
            "docpipe.core.operators.ingest.adapters.outbound.sources.gcs.adapter.StorageClient.from_service_account_info",
            return_value=_make_gcs_client(blobs),
        ):
            tables2, meta2 = op2.transform(pa.table({}))

        assert len(tables2[0]) == 2
        skipped = meta2[Metrics.External.SKIPPED_DOCS]
        assert any(entry["id"] == first_id and entry["reason"] == "Document already processed" for entry in skipped)


def test_gcs_service_account_json_path_restricted_when_auth_enabled(tmp_path, monkeypatch) -> None:
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    outside_path = tmp_path / "outside-sa.json"
    inside_path = allowed_root / "inside-sa.json"

    monkeypatch.setenv("DOCPIPE_INGEST_ALLOWED_PATHS", str(allowed_root))

    with patch("docpipe.core.operators.ingest.ingest_source.is_auth_enabled", return_value=True):
        op_outside = IngestSourceOperator(
            {
                "provider": "gcs",
                "provider_config": {"bucket": "docs-bucket", "service_account_json_path": str(outside_path)},
                "job_id": "job-gcs-auth",
                DocpipeConstants.DATA_STORAGE_TYPE: "local",
            }
        )
        with pytest.raises(ValueError, match="outside the allowed root directories"):
            op_outside._build_adapter_config(provider="gcs")

        op_inside = IngestSourceOperator(
            {
                "provider": "gcs",
                "provider_config": {"bucket": "docs-bucket", "service_account_json_path": str(inside_path)},
                "job_id": "job-gcs-auth",
                DocpipeConstants.DATA_STORAGE_TYPE: "local",
            }
        )
        _adapter, cfg = op_inside._build_adapter_config(provider="gcs")
        assert cfg.service_account_json_path == str(inside_path)
