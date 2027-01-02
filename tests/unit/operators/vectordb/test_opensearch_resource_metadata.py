# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for OpenSearch flow-enrichment stored metadata read from the index mapping."""

from unittest.mock import MagicMock, patch

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.metadata_fetcher import VectorDBMetadataFetcher

VB = OperatorConstants.VectorDB
CLIENT_PATH = "docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearchClient"


def test_stored_metadata_falls_back_to_knn_field_listed_after_other_fields() -> None:
    """Without _meta, similarity, dimension and algorithm come from the knn_vector field, wherever it is listed."""
    opensearch = MagicMock()
    opensearch.cat.indices.return_value = [{"index": "docs-index"}]
    opensearch.indices.get_mapping.return_value = {
        "docs-index": {
            "mappings": {
                "properties": {
                    "content": {"type": "text"},
                    "doc_name": {"type": "keyword"},
                    "embedding": {
                        "type": "knn_vector",
                        "dimension": 768,
                        "method": {"name": "hnsw", "space_type": "l2"},
                    },
                }
            }
        }
    }

    with patch(CLIENT_PATH, autospec=True) as client_cls:
        client_cls.return_value.get_client.return_value = opensearch
        result = VectorDBMetadataFetcher().fetch_metadata(
            adapter_name=VB.OPENSEARCH,
            operator_config={
                OperatorConstants.Config.PROVIDER_CONFIG: {"host": "localhost", "index_name": "docs-index"}
            },
            available_features={},
        )

    assert result[VB.STORED_RESOURCE_METADATA] == {
        "vector_similarity": "l2",
        "dimension_size": 768,
        "index_type": "hnsw",
    }
