# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Constants and service limits for the Pinecone vector store adapter."""

import re
from typing import Final

ADAPTER_NAME: Final[str] = "pinecone"
ADAPTER_DISPLAY_NAME: Final[str] = "Pinecone"

# Spec types and supported options
SPEC_SERVERLESS: Final[str] = "serverless"
SPEC_POD: Final[str] = "pod"
SUPPORTED_SPEC_TYPES: Final[tuple[str, ...]] = (SPEC_SERVERLESS, SPEC_POD)
SUPPORTED_CLOUDS: Final[tuple[str, ...]] = ("aws", "gcp", "azure")
SUPPORTED_METRICS: Final[tuple[str, ...]] = ("cosine", "dotproduct", "euclidean")

# Defaults
DEFAULT_CLOUD: Final[str] = "aws"
DEFAULT_REGION: Final[str] = "us-east-1"
DEFAULT_SPEC_TYPE: Final[str] = SPEC_SERVERLESS
DEFAULT_METRIC: Final[str] = "cosine"
DEFAULT_REPLICAS: Final[int] = 1
DEFAULT_PODS: Final[int] = 1
DEFAULT_BATCH_SIZE: Final[int] = 100
DEFAULT_TIMEOUT: Final[int] = 30
DEFAULT_INDEX_READY_TIMEOUT: Final[int] = 60

# Index naming rules
INDEX_NAME_REGEX: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9-]+$")
INDEX_NAME_MAX_LENGTH: Final[int] = 45

# Pinecone service limits
METADATA_MAX_BYTES: Final[int] = 40_960  # 40 KB per vector metadata limit
UPSERT_REQUEST_MAX_BYTES: Final[int] = 1_900_000  # Conservatively below 2 MB request limit
QUERY_TOP_K_MAX: Final[int] = 10_000
DELETE_BATCH_SIZE: Final[int] = 500
QUERY_FILTER_GROUP_SIZE: Final[int] = 50

# Readiness polling
INDEX_READY_POLL_INITIAL_SECONDS: Final[float] = 1.0
INDEX_READY_POLL_MAX_SECONDS: Final[float] = 5.0
