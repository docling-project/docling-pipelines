# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pydantic configuration model for the Pinecone vector store adapter.

This module MUST NOT import ``pinecone`` at module level so that operator metadata
and schema introspection work without the optional ``pinecone`` extra installed.
"""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_CLOUD,
    DEFAULT_INDEX_READY_TIMEOUT,
    DEFAULT_METRIC,
    DEFAULT_PODS,
    DEFAULT_REGION,
    DEFAULT_REPLICAS,
    DEFAULT_SPEC_TYPE,
    DEFAULT_TIMEOUT,
    INDEX_NAME_MAX_LENGTH,
    INDEX_NAME_REGEX,
    SPEC_POD,
)


class PineconeConfig(BaseModel):
    """User-facing configuration for the Pinecone vector store adapter.

    Describes the fields the user writes inside ``provider_config`` when
    selecting the ``pinecone`` provider in a VectorDB operator node.
    """

    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("api_key",)

    model_config = ConfigDict(extra="ignore")

    index_name: str = Field(description="Name of the Pinecone index.")
    api_key: str = Field(
        json_schema_extra={"sensitive": True},
        description="Pinecone API key.",
    )
    namespace: str = Field(
        default="",
        description="Pinecone namespace to write vectors to.",
    )
    host: str | None = Field(
        default=None,
        description="Direct data-plane index host (optional). When set, the index must already exist.",
    )
    cloud: Literal["aws", "gcp", "azure"] = Field(
        default=DEFAULT_CLOUD,
        description="Cloud provider for serverless index (serverless only).",
    )
    region: str = Field(
        default=DEFAULT_REGION,
        description="Cloud region for serverless index (serverless only).",
    )
    spec_type: Literal["serverless", "pod"] = Field(
        default=DEFAULT_SPEC_TYPE,
        description="Specification type: serverless or pod.",
    )
    environment: str | None = Field(
        default=None,
        description="Pinecone environment for pod-based index, e.g. 'us-east1-gcp' (pod only; required by PodSpec).",
    )
    pod_type: str | None = Field(
        default=None,
        description="Pod type for pod-based index, e.g. 'p1.x1' or 's1.x1' (pod only).",
    )
    replicas: int = Field(
        default=DEFAULT_REPLICAS,
        ge=1,
        description="Number of replicas for pod index (pod only).",
    )
    pods: int = Field(
        default=DEFAULT_PODS,
        ge=1,
        description="Number of pods for pod index (pod only).",
    )
    metric: Literal["cosine", "dotproduct", "euclidean"] = Field(
        default=DEFAULT_METRIC,
        description="Vector distance metric.",
    )
    batch_size: int = Field(
        default=DEFAULT_BATCH_SIZE,
        ge=1,
        le=1000,
        description="Maximum number of vectors per batch upsert.",
    )
    timeout: int = Field(
        default=DEFAULT_TIMEOUT,
        ge=1,
        description="Request timeout in seconds.",
    )
    index_ready_timeout: int = Field(
        default=DEFAULT_INDEX_READY_TIMEOUT,
        ge=5,
        description="Timeout in seconds when waiting for index readiness.",
    )

    @field_validator("index_name")
    @classmethod
    def _validate_index_name(cls, value: str) -> str:
        """Require a Pinecone-valid index name (lowercase alphanumeric and hyphens, max 45 chars)."""
        if not value or len(value) > INDEX_NAME_MAX_LENGTH or not INDEX_NAME_REGEX.match(value):
            raise ValueError(f"index_name must match ^[a-z0-9-]+$ and be at most {INDEX_NAME_MAX_LENGTH} characters")
        return value

    @field_validator("host")
    @classmethod
    def _validate_host(cls, value: str | None) -> str | None:
        """Reject insecure http:// hosts; normalize blank strings to None."""
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        if stripped.lower().startswith("http://"):
            raise ValueError("host must use an encrypted https:// connection; http:// is not allowed")
        return stripped

    @staticmethod
    def _check_env_reference(*, field_name: str, value: str) -> None:
        """Fail when an environment reference is unset, naming the field and not the variable."""
        try:
            resolve_env_var(value)
        except ValueError:
            raise ValueError(f"{field_name} references an environment variable that is not set") from None

    @model_validator(mode="after")
    def _validate_cross_field(self) -> "PineconeConfig":
        """Check api_key and pod-specific required fields."""
        if not self.api_key or not self.api_key.strip():
            raise ValueError("api_key is required")
        self._check_env_reference(field_name="api_key", value=self.api_key)

        if self.spec_type == SPEC_POD and not self.host:
            missing: list[str] = []
            if not self.environment or not self.environment.strip():
                missing.append("environment")
            if not self.pod_type or not self.pod_type.strip():
                missing.append("pod_type")
            if missing:
                fields_str = " and ".join(missing)
                raise ValueError(f"{fields_str} required when spec_type is 'pod' and host is not set")

        return self
