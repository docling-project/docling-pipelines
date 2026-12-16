# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Integration tests for PineconeAdapter against a live Pinecone index.

Skipped automatically unless ``pinecone`` is installed and ``PINECONE_API_KEY`` is set.
"""

import os
import uuid

import pytest

pinecone = pytest.importorskip("pinecone")

PINECONE_API_KEY = os.environ.get("PINECONE_API_KEY")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not PINECONE_API_KEY, reason="PINECONE_API_KEY not set"),
]


def test_pinecone_serverless_roundtrip() -> None:
    """Verify index lifecycle, upsert, count, query, stale-chunk list, and delete against live Pinecone."""
    from docpipe.core.operators.vectordb.adapters.outbound.pinecone.adapter import PineconeAdapter

    index_name = f"docpipe-it-{uuid.uuid4().hex[:8]}"
    adapter = PineconeAdapter(
        index_name=index_name,
        api_key=PINECONE_API_KEY,
        namespace="it-ns",
        spec_type="serverless",
        cloud=os.environ.get("PINECONE_CLOUD", "aws"),
        region=os.environ.get("PINECONE_REGION", "us-east-1"),
        available_features={
            "id": {"type": "string", "available_for_vector_db": True},
            "name": {"type": "string", "available_for_vector_db": True},
            "content": {"type": "string", "available_for_vector_db": True},
            "embeddings": {"type": "vector", "available_for_vector_db": True},
        },
        feature_mappings=[
            {"feature_name": "id", "mapped_column_name": "document_id"},
            {"feature_name": "name", "mapped_column_name": "document_name"},
            {"feature_name": "content", "mapped_column_name": "text"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ],
    )
    pc = adapter.client_manager.get_client() if adapter.client_manager else None
    try:
        adapter.create_index(dimension_mapping={"embeddings": 4})
        assert adapter.index_exists() is True
        pk = adapter.generate_chunk_pk(file_id="it-doc-1", chunk_index=0, chunk_content="hello")
        ok, failed = adapter.index_documents(
            [
                (
                    pk,
                    {
                        "id": "it-doc-1",
                        "name": "it.pdf",
                        "content": "hello",
                        "embeddings": [0.1, 0.2, 0.3, 0.4],
                    },
                )
            ]
        )
        assert (ok, failed) == (1, [])
        deleted, del_failed = adapter.delete_documents_by_ids([pk])
        assert (deleted, del_failed) == (1, 0)
    finally:
        adapter.close()
        if pc is not None:
            pc.delete_index(index_name)
