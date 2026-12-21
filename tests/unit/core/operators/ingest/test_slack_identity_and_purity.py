# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for Slack source-based identity, metadata features, and delete purity."""

import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest

from docpipe.core.assets.flows.application.services.authoring_compiler import AuthoringCompiler
from docpipe.core.assets.flows.application.services.validation_service import ValidationService
from docpipe.core.assets.flows.domain.models.authoring_flow import AuthoringFlow
from docpipe.core.event_streaming.models import InputEvent
from docpipe.core.operators.extract.extract_operator import ExtractOperator
from docpipe.core.operators.functional.chunker import ChunkerOperator
from docpipe.core.operators.ingest.ingest_source import IngestSourceOperator
from docpipe.core.operators.vectordb.adapters.outbound.milvus.index_manager import MilvusIndexManager
from docpipe.core.orchestration.streaming.graph.flow_builder import FlowBuilder

REPO_ROOT = Path(__file__).resolve().parents[5]


def test_ingest_operator_metadata_exposes_slack_identity_features() -> None:
    """Task 2.2: Verify IngestSourceOperator metadata exposes all seven identity features for VectorDB."""
    metadata = IngestSourceOperator.get_metadata()
    features = metadata.get("features", {})

    expected_features = [
        "source_id",
        "message_ts",
        "thread_ts",
        "author_id",
        "permalink",
        "channel_id",
        "team_id",
    ]
    for feat in expected_features:
        assert feat in features, f"Feature {feat} missing from IngestSourceOperator metadata"
        feat_meta = features[feat]
        assert feat_meta.get("type") in ("string", "text", "str")
        assert feat_meta.get("available_for_vector_db") is True, f"Feature {feat} not available for VectorDB"
        assert not feat_meta.get("mandatory_for_vector_db", False), (
            f"Feature {feat} must not be mandatory_for_vector_db across non-Slack providers"
        )


def test_milvus_collection_stores_all_seven_slack_identity_fields() -> None:
    """Task 2.2: Verify MilvusIndexManager creates scalar fields for all 7 Slack identity columns."""
    mock_client = MagicMock()
    metadata = IngestSourceOperator.get_metadata()
    features = metadata.get("features", {})

    mappings = [{"feature_name": feat, "mapped_column_name": feat} for feat in features]
    manager = MilvusIndexManager(
        client=mock_client,
        collection_name="slack_test_collection",
        available_features=features,
        feature_mappings=mappings,
    )
    schema_fields = manager._create_schema_fields(dimension_mapping={"embeddings": 384})
    schema_field_names = {f.name for f in schema_fields}

    for feat in ["source_id", "message_ts", "thread_ts", "author_id", "permalink", "channel_id", "team_id"]:
        assert feat in schema_field_names, f"Milvus collection schema missing field {feat}"


def test_slack_document_id_derived_from_source_id_hash() -> None:
    """Task 2.1: Verify Slack documents derive doc_id from source_id, not permalink."""
    op = IngestSourceOperator(config={"provider": "slack"})

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    shared_permalink = "https://example.slack.com/archives/C0123/p1700000000000100"

    msg_doc = MockDoc(
        {
            "source_id": "slack://C0123/message/1700000000.000100",
            "source": shared_permalink,  # Same permalink as file and thread
            "name": "msg.md",
            "extension": ".md",
            "permalink": shared_permalink,
            "message_ts": "1700000000.000100",
            "channel_id": "C0123",
        }
    )

    file_doc = MockDoc(
        {
            "source_id": "slack://C0123/file/F999",
            "source": shared_permalink,  # Same permalink as message and thread
            "name": "attachment.pdf",
            "extension": ".pdf",
            "permalink": shared_permalink,
            "message_ts": "1700000000.000100",
            "channel_id": "C0123",
        }
    )

    thread_doc = MockDoc(
        {
            "source_id": "slack://C0123/thread/1700000000.000100",
            "source": shared_permalink,  # Same permalink as message and file
            "name": "thread.md",
            "extension": ".md",
            "permalink": shared_permalink,
            "message_ts": "1700000000.000100",
            "channel_id": "C0123",
        }
    )

    meta = op.create_base_metadata(total_docs_count=0)
    msg_res = op.process_document(doc=msg_doc, idx=0, metadata=meta)
    file_res = op.process_document(doc=file_doc, idx=1, metadata=meta)
    thread_res = op.process_document(doc=thread_doc, idx=2, metadata=meta)

    assert msg_res is not None and file_res is not None and thread_res is not None
    # All 3 have different doc_ids derived strictly from source_id
    assert msg_res["id"] == hashlib.md5(b"slack://C0123/message/1700000000.000100").hexdigest()
    assert file_res["id"] == hashlib.md5(b"slack://C0123/file/F999").hexdigest()
    assert thread_res["id"] == hashlib.md5(b"slack://C0123/thread/1700000000.000100").hexdigest()
    assert msg_res["id"] != file_res["id"]
    assert msg_res["id"] != thread_res["id"]
    assert file_res["id"] != thread_res["id"]


def test_non_slack_provider_keeps_standard_identity() -> None:
    """Task 2.1: Verify non-Slack providers keep standard hash generation from source URL, not source_id."""
    op = IngestSourceOperator(config={"provider": "filesystem"})

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    doc = MockDoc({"source": "file:///tmp/doc.pdf", "source_id": "other_id", "name": "doc.pdf"})
    meta = op.create_base_metadata(total_docs_count=0)
    res = op.process_document(doc=doc, idx=0, metadata=meta)
    assert res is not None
    expected_id = hashlib.md5(b"file:///tmp/doc.pdf").hexdigest()
    assert res["id"] == expected_id
    assert res["id"] != hashlib.md5(b"other_id").hexdigest()


def test_non_slack_output_table_schema_unchanged() -> None:
    """Task 2.3: Verify non-Slack output tables do not carry Slack-specific columns."""
    op = IngestSourceOperator(config={"provider": "filesystem"})

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    doc = MockDoc({"source": "file:///tmp/doc.pdf", "name": "doc.pdf"})
    with patch.object(op, "process_documents", return_value=[op.process_document(doc=doc, idx=0, metadata={})]):
        tables, _ = op.transform(table=pa.Table.from_pydict({}))

    table = tables[0]
    for slack_col in ["message_ts", "thread_ts", "author_id", "permalink", "channel_id", "team_id"]:
        assert slack_col not in table.column_names


def test_slack_output_table_nullable_columns_are_string_type() -> None:
    """Task 2.3 & N1: Nullable Slack identity columns produce pa.string() instead of pa.null()."""
    op = IngestSourceOperator(
        config={
            "provider": "slack",
            "provider_config": {"api_token": "xoxb-test-token"},  # pragma: allowlist secret
        }
    )

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    # A doc with None for all nullable identity fields
    doc = MockDoc(
        {
            "source_id": "slack://C0123/message/1700000000.000100",
            "source": "slack://C0123/message/1700000000.000100",
            "name": "bot_msg.md",
            "message_ts": "1700000000.000100",
            "thread_ts": None,
            "author_id": None,
            "permalink": None,
            "channel_id": "C0123",
            "team_id": None,
        }
    )

    with patch.object(op, "process_documents", return_value=[op.process_document(doc=doc, idx=0, metadata={})]):
        tables, _ = op.transform(table=pa.Table.from_pydict({}))

    table = tables[0]
    for col in ["author_id", "permalink", "team_id", "thread_ts"]:
        assert table.schema.field(col).type == pa.string()


def test_slack_output_table_contains_seven_identity_columns() -> None:
    """Task 2.3: Verify all seven identity columns are present in Slack output table."""
    op = IngestSourceOperator(
        config={
            "provider": "slack",
            "provider_config": {"api_token": "xoxb-test-token"},  # pragma: allowlist secret
        }
    )

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    docs = [
        MockDoc(
            {
                "source_id": "slack://C0123/message/1700000000.000100",
                "source": "slack://C0123/message/1700000000.000100",
                "name": "msg1.md",
                "message_ts": "1700000000.000100",
                "thread_ts": "1700000000.000100",
                "author_id": "U123",
                "permalink": "https://example.slack.com/archives/C0123/p1700000000000100",
                "channel_id": "C0123",
                "team_id": "T01",
            }
        ),
        MockDoc(
            {
                "source_id": "slack://C0123/file/F999",
                "source": "slack://C0123/file/F999",
                "name": "file.pdf",
                "message_ts": "1700000000.000100",
                "thread_ts": "1700000000.000100",
                "author_id": "U123",
                "permalink": "https://example.slack.com/archives/C0123/p1700000000000100",
                "channel_id": "C0123",
                "team_id": "T01",
            }
        ),
    ]

    with patch.object(
        op,
        "process_documents",
        return_value=[op.process_document(doc=d, idx=i, metadata={}) for i, d in enumerate(docs)],
    ):
        tables, _metadata = op.transform(table=pa.Table.from_pydict({}))

    assert len(tables) == 1
    table = tables[0]
    expected_cols = [
        "source_id",
        "message_ts",
        "thread_ts",
        "author_id",
        "permalink",
        "channel_id",
        "team_id",
    ]
    for col in expected_cols:
        assert col in table.column_names, f"Column {col} missing from output table"

    # Check values
    assert table["source_id"].to_pylist() == [
        "slack://C0123/message/1700000000.000100",
        "slack://C0123/file/F999",
    ]
    assert table["message_ts"].to_pylist() == ["1700000000.000100", "1700000000.000100"]
    assert table["channel_id"].to_pylist() == ["C0123", "C0123"]


def test_empty_slack_output_table_has_seven_identity_columns() -> None:
    """Task 2.3: Verify empty Slack output table carries seven identity columns."""
    op = IngestSourceOperator(
        config={
            "provider": "slack",
            "provider_config": {"api_token": "xoxb-test-token"},  # pragma: allowlist secret
        }
    )

    with patch.object(op, "process_documents", return_value=[]):
        tables, _metadata = op.transform(table=pa.Table.from_pydict({}))

    assert len(tables) == 1
    table = tables[0]
    assert len(table) == 0
    expected_cols = [
        "source_id",
        "message_ts",
        "thread_ts",
        "author_id",
        "permalink",
        "channel_id",
        "team_id",
    ]
    for col in expected_cols:
        assert col in table.column_names, f"Column {col} missing from empty Slack output table"


def test_ingest_operator_delete_event_emits_zero_rows_and_no_purge_predicates() -> None:
    """Task 4.2: Verify IngestSourceOperator emits zero rows for delete events without calling Slack or adding purge metadata."""
    event = InputEvent(
        event_id="00000000-0000-0000-0000-000000000001",
        event_timestamp="2026-12-15T00:00:00Z",
        routing_key="slack.delete",
        file_reference="slack://C0123/message/1700000000.000100",
        operation="delete",
    )
    op = IngestSourceOperator(
        config={
            "provider": "slack",
            "input_event": event,
            "provider_config": {"api_token": "xoxb-test-token"},  # pragma: allowlist secret
        }
    )

    mock_process = MagicMock()
    with patch.object(op, "process_documents", mock_process):
        tables, metadata = op.transform(table=pa.Table.from_pydict({}))

    assert len(tables) == 1
    table = tables[0]
    assert len(table) == 0
    mock_process.assert_not_called()

    # Ensure no purge predicates in schema metadata
    if table.schema.metadata:
        assert b"purge_predicates" not in table.schema.metadata
    assert "purge_predicates" not in metadata


def test_ingest_operator_create_event_emits_no_purge_predicates() -> None:
    """Task 4.2: Verify IngestSourceOperator with create event records no purge predicates."""
    event = InputEvent(
        event_id="00000000-0000-0000-0000-000000000002",
        event_timestamp="2026-12-15T00:00:00Z",
        routing_key="slack.ingest",
        file_reference="slack://C0123/message/1700000000.000100",
        operation="create",
    )
    op = IngestSourceOperator(
        config={
            "provider": "slack",
            "input_event": event,
            "provider_config": {"api_token": "xoxb-test-token"},  # pragma: allowlist secret
        }
    )

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    doc = MockDoc(
        {
            "source_id": "slack://C0123/message/1700000000.000100",
            "source": "slack://C0123/message/1700000000.000100",
            "name": "msg1.md",
            "message_ts": "1700000000.000100",
            "channel_id": "C0123",
        }
    )

    with patch.object(op, "process_documents", return_value=[op.process_document(doc=doc, idx=0, metadata={})]):
        tables, metadata = op.transform(table=pa.Table.from_pydict({}))

    assert len(tables) == 1
    table = tables[0]
    if table.schema.metadata:
        assert b"purge_predicates" not in table.schema.metadata
    assert "purge_predicates" not in metadata


def test_ingest_operator_update_event_with_no_ingestible_content_emits_no_purge_predicates() -> None:
    """Task 4.2: Verify IngestSourceOperator with update event producing no docs has no purge predicates."""
    event = InputEvent(
        event_id="00000000-0000-0000-0000-000000000003",
        event_timestamp="2026-12-15T00:00:00Z",
        routing_key="slack.ingest",
        file_reference="slack://C0123/message/1700000000.000100",
        operation="update",
    )
    op = IngestSourceOperator(
        config={
            "provider": "slack",
            "input_event": event,
            "provider_config": {"api_token": "xoxb-test-token"},  # pragma: allowlist secret
        }
    )

    with patch.object(op, "process_documents", return_value=[]):
        tables, metadata = op.transform(table=pa.Table.from_pydict({}))

    assert len(tables) == 1
    table = tables[0]
    assert len(table) == 0
    if table.schema.metadata:
        assert b"purge_predicates" not in table.schema.metadata
    assert "purge_predicates" not in metadata


def test_identity_columns_survive_extract_and_chunker() -> None:
    """Task 2.3: Verify all 7 Slack identity columns survive ExtractOperator and ChunkerOperator into VectorDB input."""
    # Step 1: Input table with 7 identity columns + content
    in_table = pa.Table.from_pydict(
        {
            "id": ["doc1"],
            "name": ["msg.md"],
            "document_format": ["md"],
            "metadata": ['{"test": true}'],
            "source_id": ["slack://C0123/message/1700000000.000100"],
            "path": ["/tmp/msg.md"],
            "modified_time": [1700000000],
            "message_ts": ["1700000000.000100"],
            "thread_ts": ["1700000000.000100"],
            "author_id": ["U123"],
            "permalink": ["https://example.slack.com/archives/C0123/p1700000000000100"],
            "channel_id": ["C0123"],
            "team_id": ["T01"],
            "content": ["# Slack Message\nThis is a sample slack message body for extraction and chunking."],
        }
    )

    # Step 2: ExtractOperator transforms table (passthrough for pre-populated content)
    extract_op = ExtractOperator(
        config={
            "doc_column": "content",
            "text_extraction": {"provider": "docling_library"},
        }
    )
    extract_tables, _ = extract_op.transform(table=in_table)
    assert len(extract_tables) == 1
    extracted_table = extract_tables[0]

    for col in ["source_id", "message_ts", "thread_ts", "author_id", "permalink", "channel_id", "team_id"]:
        assert col in extracted_table.column_names, f"{col} lost after extract"
        assert extracted_table[col].to_pylist()[0] == in_table[col].to_pylist()[0]

    # Step 3: ChunkerOperator transforms table
    chunker_op = ChunkerOperator(config={"doc_column": "content", "chunking_strategy": "fixed_size", "chunk_size": 100})
    chunk_tables, _ = chunker_op.transform(table=extracted_table)
    assert len(chunk_tables) == 1
    chunked_table = chunk_tables[0]

    for col in ["source_id", "message_ts", "thread_ts", "author_id", "permalink", "channel_id", "team_id"]:
        assert col in chunked_table.column_names, f"{col} lost after chunking"
        assert all(val == in_table[col].to_pylist()[0] for val in chunked_table[col].to_pylist())


def test_slack_malformed_source_id_is_tolerated_and_logged() -> None:
    """Malformed Slack reference during best-effort ts/channel derivation must not raise."""
    op = IngestSourceOperator(config={"provider": "slack"})

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    doc = MockDoc({"source_id": "not-a-slack-reference", "source": "https://example.slack.com/x", "name": "m.md"})
    meta = op.create_base_metadata(total_docs_count=0)
    with patch("docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter.logger") as mock_logger:
        res = op.process_document(doc=doc, idx=0, metadata=meta)

    assert res is not None
    assert res["message_ts"] == ""
    assert res["channel_id"] == ""
    assert mock_logger.debug.called


def test_non_slack_and_slack_sample_flows_validate_without_mandatory_slack_feature_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression test: non-Slack flows and existing/new Slack sample flows validate cleanly."""
    monkeypatch.setenv("SLACK_TOKEN", "xoxb-test-token")  # pragma: allowlist secret
    sample_dir = tmp_path / "docs"
    sample_dir.mkdir()

    # 1. Non-Slack filesystem flow with explicit feature_mappings omitting Slack-only columns
    non_slack_flow = {
        "flow_name": "non-slack-regression",
        "global_config": {"doc_column": "content"},
        "flow": [
            {
                "type": "ingest_source",
                "name": "ingest_fs",
                "config": {"provider": "filesystem", "provider_config": {"paths": [str(sample_dir)]}},
            },
            {
                "type": "extract_operator",
                "name": "extract_docs",
                "config": {"text_extraction": {"provider": "docling_library"}},
                "depends_on": ["ingest_fs"],
            },
            {
                "type": "chunker",
                "name": "chunk_docs",
                "config": {"chunk_type": "fixed_size"},
                "depends_on": ["extract_docs"],
            },
            {
                "type": "embeddings",
                "name": "embed_docs",
                "config": {
                    "provider": "huggingface",
                    "embeddings_column": "embeddings",
                    "provider_config": {"model_id": "BAAI/bge-base-en-v1.5", "use_local": True},
                },
                "depends_on": ["chunk_docs"],
            },
            {
                "type": "vectordb",
                "name": "store_milvus",
                "config": {
                    "provider": "milvus",
                    "doc_id_column": "doc_id_hash",
                    "embeddings_column": "embeddings",
                    "provider_config": {
                        "collection_name": "non_slack_col",
                        "auth_type": "lite",
                        "uri": str(tmp_path / "non_slack.db"),
                        "index_type": "FLAT",
                    },
                    "feature_mappings": [
                        {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
                        {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
                        {"feature_name": "content", "mapped_column_name": "text"},
                    ],
                },
                "depends_on": ["embed_docs"],
            },
        ],
    }

    batch_slack_flow = json.loads((REPO_ROOT / "sample_flows" / "use_cases" / "slack_rag_milvus_lite.json").read_text())
    streaming_slack_flow = json.loads(
        (REPO_ROOT / "sample_flows" / "use_cases" / "slack_rag_kafka_milvus.json").read_text()
    )
    delete_slack_flow = json.loads((REPO_ROOT / "sample_flows" / "use_cases" / "slack_delete_milvus.json").read_text())

    with (
        patch("docpipe.core.operators.vectordb.adapters.outbound.milvus.client.PyMilvusClient"),
        patch(
            "docpipe.core.operators.functional.embeddings.embeddings_operator.EmbeddingsOperator.validate",
            return_value=None,
        ),
        patch(
            "docpipe.core.operators.functional.embeddings.embeddings_operator.EmbeddingsOperator.__init__",
            return_value=None,
        ),
    ):
        for label, flow_def in [
            ("non-slack", non_slack_flow),
            ("slack_rag_milvus_lite", batch_slack_flow),
            ("slack_rag_kafka_milvus", streaming_slack_flow),
        ]:
            result = ValidationService().validate_flow(flow_definition=flow_def, is_elyra=False)
            assert result["status"] == "SUCCEEDED", f"{label} failed validation: {result.get('errors')}"

    # Verify both streaming sample flows pass FlowBuilder + StreamFlowValidator
    for streaming_def in (streaming_slack_flow, delete_slack_flow):
        compiled = AuthoringCompiler().compile(authoring_flow=AuthoringFlow.from_dict(data=streaming_def))
        graph = FlowBuilder(flow=compiled, params={}).build_graph()
        assert len(graph.nodes) >= 1


def test_adapter_identity_lookup_failure_is_tolerated_and_logged() -> None:
    """Failure resolving adapter class for identity flag must fall back to source-based identity."""
    op = IngestSourceOperator(config={"provider": "filesystem"})

    class MockDoc:
        def __init__(self, metadata: dict):
            self.metadata = metadata

    doc = MockDoc({"source": "file:///tmp/doc.pdf", "source_id": "other_id", "name": "doc.pdf"})
    meta = op.create_base_metadata(total_docs_count=0)
    with (
        patch("docpipe.core.operators.ingest.ingest_source.ADAPTER_MANAGED_PROVIDERS", {"filesystem"}),
        patch(
            "docpipe.core.operators.ingest.ingest_source.SourceAdapterFactory.get_adapter_class",
            side_effect=KeyError("filesystem"),
        ),
        patch("docpipe.core.operators.ingest.ingest_source.logger") as mock_logger,
    ):
        res = op.process_document(doc=doc, idx=0, metadata=meta)

    assert res is not None
    assert res["id"] == hashlib.md5(b"file:///tmp/doc.pdf").hexdigest()
    assert mock_logger.debug.called
