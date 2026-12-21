# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for VectorDB streaming replace, purge predicates, Milvus purge, and delete mode."""

from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest

from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.core.operators.vectordb.vectordb_operator import VectorDBOperator
from docpipe.exceptions.docpipe_exceptions import DocpipeException, FlowExecutionFailedException


class DummyVectorStore(VectorStorePort):
    ADAPTER_NAME = "dummy"

    def get_config_schema(self):
        return None

    def get_document_count(self):
        return 0

    def index_exists(self):
        return True

    def create_index(self, **kwargs):
        pass

    def index_documents(self, **kwargs):
        pass

    def delete_documents_by_ids(self, **kwargs):
        pass

    def refresh_index(self, **kwargs):
        pass

    def query_by_doc_names(self, **kwargs):
        return []

    def get_chunk_ids_for_documents(self, **kwargs):
        return []

    def generate_chunk_pk(self, **kwargs):
        return "pk"

    def detect_vector_dimension(self, **kwargs):
        return 384

    def detect_all_vector_dimensions(self, **kwargs):
        return {}

    def validate_existing_schema(self, **kwargs):
        pass


class TestVectorStorePortPurge:
    """Verify purge_by_predicates default behavior and unsupported provider handling."""

    def test_base_port_purge_raises_not_implemented(self) -> None:
        """Task 3.2: VectorStorePort.purge_by_predicates raises NotImplementedError by default."""
        port = DummyVectorStore()
        with pytest.raises(NotImplementedError, match="does not support purge_by_predicates"):
            port.purge_by_predicates(predicates=[{"field": "channel_id", "value": "C1"}])

    def test_vectordb_operator_purge_unsupported_provider_raises(self) -> None:
        """Task 3.2: VectorDBOperator raises FlowExecutionFailedException when adapter raises NotImplementedError."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client
        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "SlackMsgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "slack.delete",
                        "file_reference": "slack://C0123/message/1700000000.000100",
                        "operation": "delete",
                    },
                }
            )
        op.adapter = DummyVectorStore()
        with pytest.raises(
            FlowExecutionFailedException,
            match="Purge failed: Vector database provider 'dummy' does not support purge_by_predicates",
        ):
            op.transform(table=pa.Table.from_pydict({}))


class TestMilvusPurge:
    """Verify Milvus purge implementation, schema validation, escaping, and error propagation."""

    def test_milvus_purge_missing_collection_returns_zero(self) -> None:
        """Task 3.3: Purge on an absent collection returns 0 and does not error."""
        mock_client = MagicMock()
        mock_client.has_collection.return_value = False
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        deleted = adapter.purge_by_predicates(
            predicates=[{"channel_id": "C0123"}],
        )
        assert deleted == 0
        mock_client.has_collection.assert_called_with(collection_name="slack_msgs")
        mock_client.delete.assert_not_called()

    def test_milvus_purge_missing_field_raises_exception(self) -> None:
        """Task 3.2 & 3.3: Purge fails if predicate field is missing from collection schema."""
        mock_client = MagicMock()
        mock_client.has_collection.return_value = True
        mock_client.describe_collection.return_value = {"fields": [{"name": "pk"}, {"name": "text"}]}
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        with pytest.raises(DocpipeException, match="does not exist in collection"):
            adapter.purge_by_predicates(
                predicates=[{"channel_id": "C0123"}],
            )

    def test_milvus_purge_connection_error_propagates(self) -> None:
        """Task 3.4: Connection and authorization errors propagate from purge."""
        mock_client = MagicMock()
        mock_client.has_collection.side_effect = ConnectionError("Milvus server unreachable")
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        with pytest.raises(DocpipeException, match="Connection failure while checking collection"):
            adapter.purge_by_predicates(
                predicates=[{"channel_id": "C0123"}],
            )

    def test_milvus_purge_builds_safe_filter_expression_and_loads(self) -> None:
        """Task 3.3: Purge validates identifiers, escapes quotes, loads collection, and executes delete."""
        mock_client = MagicMock()
        mock_client.has_collection.return_value = True
        mock_client.describe_collection.return_value = {
            "fields": [
                {"name": "channel_id"},
                {"name": "message_ts"},
                {"name": "source_id"},
            ]
        }
        mock_client.delete.return_value = {"delete_count": 3}
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        deleted = adapter.purge_by_predicates(
            predicates=[
                {"channel_id": "C0123", "message_ts": "1700000000.000100"},
            ],
        )

        assert deleted == 3
        mock_client.load_collection.assert_called_with(collection_name="slack_msgs")
        mock_client.delete.assert_called_once()
        call_kwargs = mock_client.delete.call_args.kwargs
        assert call_kwargs["collection_name"] == "slack_msgs"
        assert 'channel_id == "C0123"' in call_kwargs["filter"]
        assert 'message_ts == "1700000000.000100"' in call_kwargs["filter"]

    def test_milvus_purge_escapes_quotes_in_string_values(self) -> None:
        """Task 3.3: Value containing quotes is properly escaped."""
        mock_client = MagicMock()
        mock_client.has_collection.return_value = True
        mock_client.describe_collection.return_value = {"fields": [{"name": "source_id"}]}
        mock_client.delete.return_value = {"delete_count": 1}
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        deleted = adapter.purge_by_predicates(
            predicates=[{"source_id": 'slack://C0123/file/F"test"'}],
        )

        assert deleted == 1
        call_kwargs = mock_client.delete.call_args.kwargs
        assert r'source_id == "slack://C0123/file/F\"test\""' in call_kwargs["filter"]

    @pytest.mark.parametrize(
        ("predicate", "expected_error"),
        [
            ({"channel_id": "D0123"}, "Invalid channel_id"),
            ({"channel_id": "C0123\n"}, "Invalid channel_id"),
            ({"message_ts": "not-a-ts"}, "Invalid message_ts"),
            ({"message_ts": "1700000000.000100\n"}, "Invalid message_ts"),
            ({"source_id": None}, "cannot be None"),
            ({"source_id": "slack://C0123/file/F1\x00"}, "cannot contain null bytes"),
        ],
    )
    def test_milvus_purge_rejects_invalid_predicates_before_client_call(
        self, predicate: dict, expected_error: str
    ) -> None:
        """Invalid identifiers, trailing newlines, None, and null bytes raise ValueError before touching Milvus."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        with pytest.raises(ValueError, match=expected_error):
            adapter.purge_by_predicates(predicates=[predicate])

        mock_client.has_collection.assert_not_called()
        mock_client.delete.assert_not_called()

    def test_milvus_purge_escapes_control_characters_in_filter(self) -> None:
        """Newlines, carriage returns, backslashes, and quotes are escaped in Milvus string literals."""
        mock_client = MagicMock()
        mock_client.has_collection.return_value = True
        mock_client.describe_collection.return_value = {"fields": [{"name": "source_id"}]}
        mock_client.delete.return_value = {"delete_count": 1}
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            adapter = MilvusAdapter(collection_name="slack_msgs", auth_type="lite", uri="./test.db")

        adapter.purge_by_predicates(predicates=[{"source_id": 'a\\b"c\nd\re'}])
        call_kwargs = mock_client.delete.call_args.kwargs
        assert call_kwargs["filter"] == r'(source_id == "a\\b\"c\nd\re")'


class TestMilvusLitePurgeIntegration:
    """Task 3.3: Integration test with real Milvus Lite validating purge_by_predicates against actual storage."""

    def test_milvus_lite_purge_by_channel_and_message_ts(self, tmp_path) -> None:
        db_path = str(tmp_path / "milvus_lite_test.db")
        adapter = MilvusAdapter(
            collection_name="slack_integration_test",
            auth_type="lite",
            uri=db_path,
            vector_mode="dense",
            index_type="FLAT",
            feature_mappings=[
                {"feature_name": "embeddings", "mapped_column_name": "embeddings"},
                {"feature_name": "channel_id", "mapped_column_name": "channel_id"},
                {"feature_name": "message_ts", "mapped_column_name": "message_ts"},
                {"feature_name": "source_id", "mapped_column_name": "source_id"},
            ],
        )
        try:
            adapter.create_index(
                dimension_mapping={"embeddings": 4},
            )
            # Insert 4 records: C0123 and C0999 share the EXACT same message_ts to prove cross-channel isolation,
            # plus a quoted source_id row to prove real quote escaping against Milvus Lite.
            adapter.index_documents(
                documents=[
                    (
                        "pk_1",
                        {
                            "embeddings": [0.1, 0.2, 0.3, 0.4],
                            "channel_id": "C0123",
                            "message_ts": "1700000000.000100",
                            "source_id": "slack://C0123/message/1700000000.000100",
                        },
                    ),
                    (
                        "pk_2",
                        {
                            "embeddings": [0.2, 0.3, 0.4, 0.5],
                            "channel_id": "C0123",
                            "message_ts": "1700000000.000100",
                            "source_id": "slack://C0123/file/F001",
                        },
                    ),
                    (
                        "pk_3",
                        {
                            "embeddings": [0.5, 0.6, 0.7, 0.8],
                            "channel_id": "C0999",
                            "message_ts": "1700000000.000100",
                            "source_id": "slack://C0999/message/1700000000.000100",
                        },
                    ),
                    (
                        "pk_4",
                        {
                            "embeddings": [0.6, 0.7, 0.8, 0.9],
                            "channel_id": "C0999",
                            "message_ts": "1700000000.000300",
                            "source_id": 'slack://C0999/file/F"quoted"',
                        },
                    ),
                ]
            )

            assert adapter.get_document_count() == 4

            # Purge the 2 rows belonging to C0123 / 1700000000.000100; C0999 with the same message_ts MUST survive
            purged = adapter.purge_by_predicates(
                predicates=[{"channel_id": "C0123", "message_ts": "1700000000.000100"}],
            )
            assert purged == 2
            assert adapter.get_document_count() == 2

            # Purge quoted source_id row
            purged_quoted = adapter.purge_by_predicates(
                predicates=[{"source_id": 'slack://C0999/file/F"quoted"'}],
            )
            assert purged_quoted == 1
            assert adapter.get_document_count() == 1

            # Purge remaining C0999 row by source_id
            purged_remaining = adapter.purge_by_predicates(
                predicates=[{"source_id": "slack://C0999/message/1700000000.000100"}],
            )
            assert purged_remaining == 1
            assert adapter.get_document_count() == 0
        finally:
            adapter.close()


class TestVectorDBDeleteMode:
    """Verify VectorDB delete mode with Slack reference parsing and predicate derivation."""

    def test_delete_mode_message_reference_purges_channel_and_message_ts(self) -> None:
        """Task 4.3: Message reference derives channel_id and message_ts predicates."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "slack.delete",
                        "file_reference": "slack://C0123/message/1700000000.000100?thread_ts=1700000000.000000",
                        "operation": "delete",
                    },
                }
            )

        mock_vector_store = MagicMock()
        mock_vector_store.purge_by_predicates.return_value = 2
        op.adapter = mock_vector_store

        tables, metadata = op.transform(table=pa.Table.from_pydict({}))

        assert len(tables) == 1
        assert len(tables[0]) == 0
        mock_vector_store.purge_by_predicates.assert_called_once_with(
            predicates=[
                {"channel_id": "C0123", "message_ts": "1700000000.000100"},
            ],
        )
        assert metadata["purged_rows_count"] == 2

    def test_delete_mode_file_reference_purges_source_id(self) -> None:
        """Task 4.3: File reference derives source_id predicate."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "slack.delete",
                        "file_reference": "slack://C0123/file/F999",
                        "operation": "delete",
                    },
                }
            )

        mock_vector_store = MagicMock()
        mock_vector_store.purge_by_predicates.return_value = 1
        op.adapter = mock_vector_store

        tables, metadata = op.transform(table=pa.Table.from_pydict({}))

        assert len(tables) == 1
        assert len(tables[0]) == 0
        mock_vector_store.purge_by_predicates.assert_called_once_with(
            predicates=[
                {"source_id": "slack://C0123/file/F999"},
            ],
        )
        assert metadata["purged_rows_count"] == 1

    def test_delete_mode_thread_reference_rejected(self) -> None:
        """Task 4.3: Thread reference in delete mode is rejected."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "slack.delete",
                        "file_reference": "slack://C0123/thread/1700000000.000100",
                        "operation": "delete",
                    },
                }
            )

        with pytest.raises(
            FlowExecutionFailedException, match="Delete mode does not support Slack reference kind 'thread'"
        ):
            op.transform(table=pa.Table.from_pydict({}))

    def test_delete_mode_missing_input_event_raises(self) -> None:
        """Task 4.3: Delete mode without input_event reference raises FlowExecutionFailedException."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                }
            )

        with pytest.raises(FlowExecutionFailedException, match="VectorDB delete mode missing file_reference"):
            op.transform(table=pa.Table.from_pydict({}))

    def test_delete_mode_table_none_returns_empty_table(self) -> None:
        """Task 4.3: table=None in delete mode returns empty table and completed metadata."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "slack.delete",
                        "file_reference": "slack://C0123/message/1700000000.000100",
                        "operation": "delete",
                    },
                }
            )

        mock_vector_store = MagicMock()
        mock_vector_store.purge_by_predicates.return_value = 1
        op.adapter = mock_vector_store

        tables, metadata = op.transform(table=None)
        assert len(tables) == 1
        assert isinstance(tables[0], pa.Table)
        assert len(tables[0]) == 0
        assert metadata["purged_rows_count"] == 1
        assert metadata["node_status"] == "Completed"

    def test_delete_mode_malformed_reference_raises(self) -> None:
        """Task 4.3: Malformed Slack reference raises FlowExecutionFailedException."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "slack",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "slack.delete",
                        "file_reference": "slack://invalid-ref",
                        "operation": "delete",
                    },
                }
            )

        with pytest.raises(FlowExecutionFailedException, match="Failed to parse Slack reference for delete"):
            op.transform(table=pa.Table.from_pydict({}))

    def test_delete_mode_unsupported_reference_scheme_raises(self) -> None:
        """Task 4.3: Non-slack reference scheme raises FlowExecutionFailedException."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delete",
                    "reference_scheme": "s3",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                    "input_event": {
                        "event_id": "00000000-0000-0000-0000-000000000001",
                        "event_timestamp": "2026-12-15T00:00:00Z",
                        "routing_key": "s3.delete",
                        "file_reference": "s3://bucket/key",
                        "operation": "delete",
                    },
                }
            )

        with pytest.raises(FlowExecutionFailedException, match="requires reference_scheme='slack'"):
            op.transform(table=pa.Table.from_pydict({}))

    def test_delete_mode_closes_adapter_on_early_validation_failures(self) -> None:
        """Early failures in _transform_delete must still close self.adapter to prevent connection leaks."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        for bad_config in [
            {"operation": "delete", "reference_scheme": "s3"},
            {"operation": "delete", "reference_scheme": "slack"},
            {
                "operation": "delete",
                "reference_scheme": "slack",
                "file_reference": "slack://bad-ref",
            },
            {
                "operation": "delete",
                "reference_scheme": "slack",
                "file_reference": "slack://C0123/thread/1700000000.000100",
            },
        ]:
            with patch(
                "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient",
                return_value=mock_mgr,
            ):
                op = VectorDBOperator(
                    config={
                        "provider": "milvus",
                        "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                        **bad_config,
                    }
                )
            mock_adapter = MagicMock()
            op.adapter = mock_adapter

            with pytest.raises(FlowExecutionFailedException):
                op.transform(table=None)

            mock_adapter.close.assert_called_once()

    def test_metadata_exposes_operation_and_reference_scheme_and_rejects_invalid_operation(self) -> None:
        """VectorDBOperator metadata exposes operation/reference_scheme, and invalid operations fail validation and transform."""
        attrs = VectorDBOperator.get_metadata()["attributes"]
        assert "operation" in attrs
        assert attrs["operation"]["valid_values"] == ["write", "delete"]
        assert "reference_scheme" in attrs
        assert attrs["reference_scheme"]["valid_values"] == ["slack"]

        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client
        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient",
            return_value=mock_mgr,
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "operation": "delte",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                }
            )
        errors: list[str] = []
        warnings: list[str] = []
        op.validate(errors=errors, warnings=warnings, available_features=[])
        assert any("Unsupported VectorDB operation 'delte'" in e for e in errors)

        mock_adapter = MagicMock()
        op.adapter = mock_adapter
        with pytest.raises(FlowExecutionFailedException, match="Unsupported VectorDB operation 'delte'"):
            op.transform(table=None)
        mock_adapter.close.assert_called_once()


class TestVectorDBStreamingReplace:
    """Verify Task 3.1: Strict replace semantics in streaming execution and stale PK cleanup."""

    def test_streaming_replace_deletes_all_existing_keys_and_fails_on_deletion_error(self) -> None:
        """Task 3.1: In streaming execution, all existing keys are deleted and deletion failures raise."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "execute_type": "streaming",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                }
            )

        mock_vector_store = MagicMock()
        mock_vector_store.get_chunk_ids_for_documents.return_value = {"doc_1": {"pk_1", "pk_2"}}
        mock_vector_store.delete_documents_by_ids.return_value = (0, 1)  # 1 failed deletion
        op.adapter = mock_vector_store

        with pytest.raises(
            FlowExecutionFailedException,
            match="Failed to delete 1 stale/existing chunk",
        ):
            op._cleanup_stale_pks(
                documents=[("pk_3", {"content": "new text"})],
                chunk_id_to_doc_id={"pk_3": "doc_1"},
                doc_hash_to_id={"doc_1": "doc_1"},
                file_ids={"doc_1"},
            )

    def test_streaming_replace_propagates_adapter_exception(self) -> None:
        """Task 3.1: Stale PK cleanup exception in streaming mode is wrapped and re-raised."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "execute_type": "streaming",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                }
            )

        mock_vector_store = MagicMock()
        mock_vector_store.get_chunk_ids_for_documents.side_effect = RuntimeError("Store query failed")
        op.adapter = mock_vector_store

        with pytest.raises(
            FlowExecutionFailedException,
            match="Stale PK cleanup failed in streaming execution",
        ):
            op._cleanup_stale_pks(
                documents=[("pk_1", {"content": "text"})],
                chunk_id_to_doc_id={"pk_1": "doc_1"},
                doc_hash_to_id={"doc_1": "doc_1"},
                file_ids={"doc_1"},
            )

    def test_batch_mode_only_deletes_stale_keys_and_does_not_raise_on_failure(self) -> None:
        """Task 3.1: In batch execution, only existing - new keys are deleted and errors are logged as warnings."""
        mock_client = MagicMock()
        mock_mgr = MagicMock()
        mock_mgr.get_client.return_value = mock_client

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.MilvusClient", return_value=mock_mgr
        ):
            op = VectorDBOperator(
                config={
                    "provider": "milvus",
                    "execute_type": "local",
                    "provider_config": {"collection_name": "slack_msgs", "auth_type": "lite", "uri": "./test.db"},
                }
            )

        mock_vector_store = MagicMock()
        # doc_1 has existing pk_1 and pk_2; new document only has pk_1 -> pk_2 should be deleted
        mock_vector_store.get_chunk_ids_for_documents.return_value = {"doc_1": {"pk_1", "pk_2"}}
        mock_vector_store.delete_documents_by_ids.return_value = (0, 1)  # failed deletion
        op.adapter = mock_vector_store

        # Should not raise in batch mode
        op._cleanup_stale_pks(
            documents=[("pk_1", {"content": "new text"})],
            chunk_id_to_doc_id={"pk_1": "doc_1"},
            doc_hash_to_id={"doc_1": "doc_1"},
            file_ids={"doc_1"},
        )
        mock_vector_store.delete_documents_by_ids.assert_called_once_with(["pk_2"])
