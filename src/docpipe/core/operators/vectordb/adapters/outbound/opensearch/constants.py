# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Dependency-free OpenSearch constants (engines, algorithms and the engine to algorithm map).

Kept free of ``opensearchpy`` so the config model and the operator metadata can read the same values the
index manager validates against, without importing the OpenSearch client.
"""

from typing import ClassVar


class OpenSearchEngineTypes:
    """KNN engine types supported by OpenSearch"""

    FAISS: str = "faiss"
    LUCENE: str = "lucene"
    NMSLIB: str = "nmslib"
    JVECTOR: str = "jvector"
    ALL_ENGINES: ClassVar[list[str]] = [FAISS, LUCENE, NMSLIB, JVECTOR]


class OpenSearchAlgorithmTypes:
    """KNN algorithm types supported by OpenSearch"""

    HNSW: str = "hnsw"
    IVF: str = "ivf"
    ALL_ALGORITHMS: ClassVar[list[str]] = [HNSW, IVF]


ENGINE_ALGORITHM_SUPPORT: dict[str, list[str]] = {
    "faiss": ["hnsw", "ivf"],
    "lucene": ["hnsw"],
    "nmslib": ["hnsw"],
    "jvector": ["hnsw"],
}

# OpenSearch has its own names for two of the operator's metrics. An index holds the OpenSearch name,
# so it is translated when the index is created and back when it is read.
OPERATOR_TO_OPENSEARCH_SPACE_TYPE: dict[str, str] = {"cosine": "cosinesimil", "inner_product": "innerproduct"}
OPENSEARCH_TO_OPERATOR_SPACE_TYPE: dict[str, str] = {
    opensearch_name: name for name, opensearch_name in OPERATOR_TO_OPENSEARCH_SPACE_TYPE.items()
}
