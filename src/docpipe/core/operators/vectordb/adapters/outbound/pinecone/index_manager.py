# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pinecone index lifecycle management and schema validation."""

import time
from typing import Any

from docpipe.core.operators.vectordb.adapters.outbound.pinecone.client import (
    PineconeClient,
    to_docpipe_exception,
)
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import (
    DEFAULT_CLOUD,
    DEFAULT_INDEX_READY_TIMEOUT,
    DEFAULT_METRIC,
    DEFAULT_PODS,
    DEFAULT_REGION,
    DEFAULT_REPLICAS,
    DEFAULT_SPEC_TYPE,
    INDEX_READY_POLL_INITIAL_SECONDS,
    INDEX_READY_POLL_MAX_SECONDS,
    SPEC_POD,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class PineconeIndexManager:
    """Manages Pinecone index existence checks, creation, readiness polling, and schema validation."""

    def __init__(
        self,
        *,
        client_manager: PineconeClient,
        index_name: str,
        spec_type: str = DEFAULT_SPEC_TYPE,
        cloud: str = DEFAULT_CLOUD,
        region: str = DEFAULT_REGION,
        environment: str | None = None,
        pod_type: str | None = None,
        replicas: int = DEFAULT_REPLICAS,
        pods: int = DEFAULT_PODS,
        metric: str = DEFAULT_METRIC,
        index_ready_timeout: int = DEFAULT_INDEX_READY_TIMEOUT,
        host: str | None = None,
        add_sparse_vector: bool = False,
        secrets: list[str] | None = None,
    ) -> None:
        self.client_manager = client_manager
        self.index_name = index_name
        self.spec_type = spec_type
        self.cloud = cloud
        self.region = region
        self.environment = environment
        self.pod_type = pod_type
        self.replicas = replicas
        self.pods = pods
        self.metric = metric
        self.index_ready_timeout = index_ready_timeout
        self.host = host
        self.add_sparse_vector = add_sparse_vector
        self.secrets = secrets or []

    def index_exists(self) -> bool:
        """Check whether the target Pinecone index exists.

        In direct-host mode (``host`` configured), control-plane calls are bypassed and
        the index is treated as pre-existing.
        """
        if self.host:
            return True

        client = self.client_manager.get_client()
        try:
            if hasattr(client, "has_index") and callable(client.has_index):
                return bool(client.has_index(self.index_name))
            indexes = client.list_indexes()
            names = indexes.names() if hasattr(indexes, "names") else [idx["name"] for idx in indexes]
            return self.index_name in names
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to check existence of Pinecone index '{self.index_name}'",
                secrets=self.secrets,
            ) from None

    def create_index(self, *, dimension_mapping: dict[str, int]) -> None:
        """Create the Pinecone index if absent, or validate schema if it already exists."""
        self._validate_vector_mode_constraints(dimension_mapping=dimension_mapping)

        if self.host:
            logger.info(
                "Direct host configured for Pinecone index '%s'; bypassing control-plane creation",
                self.index_name,
            )
            self.validate_existing_schema(dimension_mapping=dimension_mapping)
            return

        if self.index_exists():
            logger.info("Pinecone index '%s' already exists; validating schema", self.index_name)
            self.validate_existing_schema(dimension_mapping=dimension_mapping)
            return

        dimension = next(iter(dimension_mapping.values()))
        client = self.client_manager.get_client()
        spec = self._build_index_spec()

        logger.info(
            "Creating Pinecone index '%s' (dimension=%d, metric=%s, spec_type=%s)",
            self.index_name,
            dimension,
            self.metric,
            self.spec_type,
        )
        try:
            client.create_index(
                name=self.index_name,
                dimension=dimension,
                metric=self.metric,
                spec=spec,
            )
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to create Pinecone index '{self.index_name}'",
                secrets=self.secrets,
            ) from None

        self._wait_for_index_ready()

    def validate_existing_schema(self, *, dimension_mapping: dict[str, int]) -> None:
        """Validate that an existing Pinecone index matches the runtime vector dimension and metric."""
        self._validate_vector_mode_constraints(dimension_mapping=dimension_mapping)
        expected_dimension = next(iter(dimension_mapping.values()))

        if self.host:
            self._validate_direct_host_dimension(expected_dimension=expected_dimension)
            return

        client = self.client_manager.get_client()
        try:
            desc = client.describe_index(self.index_name)
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to describe Pinecone index '{self.index_name}'",
                secrets=self.secrets,
            ) from None

        actual_dimension = self._extract_attr(obj=desc, key="dimension")
        actual_metric = self._extract_attr(obj=desc, key="metric")

        if actual_dimension is not None and int(actual_dimension) != expected_dimension:
            raise DocpipeException(
                message=(
                    f"Pinecone index '{self.index_name}' has dimension {actual_dimension}, "
                    f"which does not match runtime embeddings dimension {expected_dimension}"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        if actual_metric is not None and str(actual_metric).lower() != self.metric.lower():
            raise DocpipeException(
                message=(
                    f"Pinecone index '{self.index_name}' uses metric '{actual_metric}', "
                    f"which does not match configured metric '{self.metric}'"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

    def _validate_direct_host_dimension(self, *, expected_dimension: int) -> None:
        """Validate vector dimension via data-plane describe_index_stats() when host is set."""
        index = self.client_manager.get_index(index_name=self.index_name)
        try:
            stats = index.describe_index_stats()
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to inspect stats for Pinecone index '{self.index_name}'",
                secrets=self.secrets,
            ) from None

        actual_dimension = self._extract_attr(obj=stats, key="dimension")
        if actual_dimension is not None and int(actual_dimension) != expected_dimension:
            raise DocpipeException(
                message=(
                    f"Pinecone index '{self.index_name}' has dimension {actual_dimension}, "
                    f"which does not match runtime embeddings dimension {expected_dimension}"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        logger.warning(
            "Direct host configured for Pinecone index '%s'; metric '%s' cannot be validated through the data plane",
            self.index_name,
            self.metric,
        )

    def _validate_vector_mode_constraints(self, *, dimension_mapping: dict[str, int]) -> None:
        """Safety-net check for unsupported vector modes when flow validation was skipped."""
        if self.add_sparse_vector:
            raise DocpipeException(
                message="Sparse vectors (add_sparse_vector=True) are not supported by Pinecone",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )
        if len(dimension_mapping) != 1:
            cols = ", ".join(sorted(dimension_mapping.keys()))
            raise DocpipeException(
                message=(
                    f"Pinecone supports exactly one dense vector column, but found {len(dimension_mapping)}: [{cols}]"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

    def _build_index_spec(self) -> Any:
        """Construct ServerlessSpec or PodSpec from the configured parameters."""
        try:
            from pinecone import PodSpec, ServerlessSpec  # type: ignore[import-not-found]
        except ImportError:
            raise DocpipeException(
                message="The 'pinecone' package is required for provider 'pinecone'.",
                status_code=500,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from None

        if self.spec_type == SPEC_POD:
            return PodSpec(
                environment=self.environment or "",
                pod_type=self.pod_type or "",
                pods=self.pods,
                replicas=self.replicas,
            )
        return ServerlessSpec(cloud=self.cloud, region=self.region)

    def _wait_for_index_ready(self) -> None:
        """Poll describe_index until status['ready'] is True or index_ready_timeout expires."""
        client = self.client_manager.get_client()
        deadline = time.monotonic() + self.index_ready_timeout
        sleep_seconds = INDEX_READY_POLL_INITIAL_SECONDS

        while True:
            try:
                desc = client.describe_index(self.index_name)
            except Exception as exc:
                raise to_docpipe_exception(
                    exc=exc,
                    operation=f"Failed while polling readiness for Pinecone index '{self.index_name}'",
                    secrets=self.secrets,
                ) from None

            if self._is_index_ready(desc=desc):
                logger.info("Pinecone index '%s' is ready", self.index_name)
                return

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DocpipeException(
                    message=(
                        f"Timed out after {self.index_ready_timeout}s waiting for Pinecone index "
                        f"'{self.index_name}' to become ready"
                    ),
                    status_code=503,
                    error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
                )

            time.sleep(min(sleep_seconds, remaining))
            sleep_seconds = min(sleep_seconds * 2.0, INDEX_READY_POLL_MAX_SECONDS)

    @staticmethod
    def _is_index_ready(*, desc: Any) -> bool:
        """Extract readiness flag from a describe_index response."""
        status = desc.get("status") if isinstance(desc, dict) else getattr(desc, "status", None)
        if status is None:
            return False
        ready = status.get("ready") if isinstance(status, dict) else getattr(status, "ready", False)
        return bool(ready)

    @staticmethod
    def _extract_attr(*, obj: Any, key: str) -> Any:
        """Read a field from either a dict or an attribute-bearing SDK object."""
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)
