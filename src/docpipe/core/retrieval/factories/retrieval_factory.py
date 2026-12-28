# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds the retrieval service from the ``retrieval`` configuration."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.retrieval.adapters.cache.memory_cache import MemoryRetrievalCache
from docpipe.core.retrieval.adapters.llm.embedding_bridge import EmbeddingBridge
from docpipe.core.retrieval.adapters.llm.inference_bridge import InferenceBridge
from docpipe.core.retrieval.adapters.vector.milvus_query_adapter import MilvusVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.opensearch_query_adapter import OpenSearchVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.weaviate_query_adapter import WeaviateVectorQueryAdapter
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.core.retrieval.application.search_service import SearchService
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.infrastructure.exception_sanitizer import sanitize_exception
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


@dataclass(frozen=True, kw_only=True)
class RetrievalServices:
    """What the routes need: the search itself, and the queue for searches in the background."""

    search: SearchService
    jobs: SearchJobQueue


class RetrievalServiceFactory:
    """Wires the adapters to the search service. A new provider only needs its adapter added here."""

    @staticmethod
    def create(*, build_resolver: Callable[[], DerivativeResolverPort]) -> RetrievalServices | None:
        """Return the services, or None when retrieval is disabled or its configuration cannot be used.

        Call it once per process, because all requests share the limit on concurrent searches. The resolver is built
        only when retrieval is enabled, so a server without retrieval opens no document set storage for it.
        """
        try:
            config = RetrievalConfig.load()
            if not config.enabled:
                return None
            adapters = RetrievalServiceFactory._adapters()
            if problem := RetrievalServiceFactory._connection_problem(config=config, adapters=adapters):
                logger.error("Retrieval stays disabled: %s", problem)
                return None
            return RetrievalServiceFactory._build(config=config, resolver=build_resolver(), adapters=adapters)
        except ValidationError as error:
            logger.error("Retrieval stays disabled: %s", sanitize_exception(exc=error, config_key="retrieval"))
        except Exception as error:
            # The text of a client error can hold a host or a credential.
            logger.error("Retrieval stays disabled, building it failed with %s", type(error).__name__)
        return None

    @staticmethod
    def _adapters() -> dict[str, VectorStoreQueryPort]:
        """Create the adapter of each provider."""
        adapters: list[VectorStoreQueryPort] = [
            OpenSearchVectorQueryAdapter(),
            MilvusVectorQueryAdapter(),
            WeaviateVectorQueryAdapter(),
        ]
        return {adapter.provider: adapter for adapter in adapters}

    @staticmethod
    def _connection_problem(*, config: RetrievalConfig, adapters: Mapping[str, VectorStoreQueryPort]) -> str | None:
        """Name the first connection setting that no search could use, without its value."""
        for provider, adapter in adapters.items():
            for name, connection in config.vector_stores.get(provider, {}).items():
                try:
                    adapter.check_connection(connection=connection)
                except ValidationError as error:
                    return sanitize_exception(exc=error, config_key=f"retrieval.vector_stores.{provider}.{name}")
        return None

    @staticmethod
    def _build(
        *, config: RetrievalConfig, resolver: DerivativeResolverPort, adapters: Mapping[str, VectorStoreQueryPort]
    ) -> RetrievalServices:
        """Create one instance of each part."""
        search = SearchService(
            resolver=resolver,
            adapters=adapters,
            retriever=VectorRetriever(
                embedder=EmbeddingBridge(config=config.embeddings), adapters=adapters, config=config
            ),
            synthesizer=Synthesizer(
                model=InferenceBridge(config=config.llm) if config.llm else None, config=config.synthesis
            ),
            cache=MemoryRetrievalCache(config=config.cache) if config.cache.enabled else None,
            config=config,
        )
        return RetrievalServices(search=search, jobs=SearchJobQueue(config=config.async_queue))
