# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Dependency-free Milvus constants (vector modes, metric types and index types).

Kept free of ``pymilvus`` so the config model and the operator metadata can read the same values the
index manager validates against, without importing the Milvus client.
"""

from typing import ClassVar


class MilvusVectorModes:
    """Vector modes supported by the Milvus vector store adapter."""

    DENSE: str = "dense"
    SPARSE: str = "sparse"
    BINARY: str = "binary"
    GPU: str = "gpu"

    ALL_MODES: ClassVar[list[str]] = [DENSE, SPARSE, BINARY, GPU]

    @staticmethod
    def infer_from_index_type(*, index_type: str | None) -> str:
        """Infer the vector mode from the index type when no mode is configured explicitly.

        Keeps existing flows that only set a ``BIN_*`` or ``GPU_*`` ``index_type`` working.
        """
        if index_type in MilvusIndexTypes.ALL_BINARY_TYPES:
            return MilvusVectorModes.BINARY
        if index_type in MilvusIndexTypes.ALL_GPU_TYPES:
            return MilvusVectorModes.GPU
        return MilvusVectorModes.DENSE


class MilvusMetricTypes:
    """Vector similarity metrics supported by Milvus"""

    # Dense vector similarity metrics
    L2: str = "L2"
    IP: str = "IP"  # Inner Product
    COSINE: str = "COSINE"
    BM25: str = "BM25"  # BM25 for sparse vectors
    ALL_DENSE_METRIC_TYPES: ClassVar[list[str]] = [L2, IP, COSINE]

    # Binary vector similarity metrics (Milvus 2.6 supports only HAMMING and JACCARD for BIN_* indexes)
    HAMMING: str = "HAMMING"
    JACCARD: str = "JACCARD"
    ALL_BINARY_METRIC_TYPES: ClassVar[list[str]] = [HAMMING, JACCARD]

    # GPU vector similarity metrics (Milvus GPU indexes support only L2 and IP)
    GPU_VALID_METRICS: ClassVar[list[str]] = [L2, IP]

    ALL_TYPES: ClassVar[list[str]] = [L2, IP, COSINE, BM25, *ALL_BINARY_METRIC_TYPES]


class MilvusIndexTypes:
    """Index types supported by Milvus"""

    # Dense vector index types - CPU
    FLAT: str = "FLAT"
    IVF_FLAT: str = "IVF_FLAT"
    IVF_SQ8: str = "IVF_SQ8"
    IVF_PQ: str = "IVF_PQ"
    HNSW: str = "HNSW"
    DISKANN: str = "DISKANN"
    AUTOINDEX: str = "AUTOINDEX"

    # Dense vector index types - GPU
    GPU_CAGRA: str = "GPU_CAGRA"
    GPU_IVF_FLAT: str = "GPU_IVF_FLAT"
    GPU_IVF_PQ: str = "GPU_IVF_PQ"
    GPU_BRUTE_FORCE: str = "GPU_BRUTE_FORCE"

    # Sparse vector index types
    SPARSE_INVERTED_INDEX: str = "SPARSE_INVERTED_INDEX"
    SPARSE_WAND: str = "SPARSE_WAND"

    # Binary vector index types
    BIN_FLAT: str = "BIN_FLAT"
    BIN_IVF_FLAT: str = "BIN_IVF_FLAT"

    ALL_DENSE_TYPES: ClassVar[list[str]] = [
        FLAT,
        IVF_FLAT,
        IVF_SQ8,
        IVF_PQ,
        HNSW,
        DISKANN,
        AUTOINDEX,
    ]
    ALL_GPU_TYPES: ClassVar[list[str]] = [
        GPU_CAGRA,
        GPU_IVF_FLAT,
        GPU_IVF_PQ,
        GPU_BRUTE_FORCE,
    ]
    ALL_SPARSE_TYPES: ClassVar[list[str]] = [SPARSE_INVERTED_INDEX, SPARSE_WAND]
    ALL_BINARY_TYPES: ClassVar[list[str]] = [BIN_FLAT, BIN_IVF_FLAT]
    ALL_TYPES: ClassVar[list[str]] = ALL_DENSE_TYPES + ALL_GPU_TYPES + ALL_SPARSE_TYPES + ALL_BINARY_TYPES
    # Milvus Lite only supports FLAT for dense vectors
    LITE_SUPPORTED_DENSE_TYPES: ClassVar[list[str]] = [FLAT]
