# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds the retrieval service from the ``retrieval`` configuration."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory, RepositoryType
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.retrieval.adapters.cache.memory_cache import MemoryRetrievalCache
from docpipe.core.retrieval.adapters.llm.embedding_bridge import EmbeddingBridge
from docpipe.core.retrieval.adapters.llm.inference_bridge import InferenceBridge
from docpipe.core.retrieval.adapters.llm.rerankers import CrossEncoderReranker, LiteLLMReranker
from docpipe.core.retrieval.adapters.sql.attachment_target_source import AttachmentTargetSource
from docpipe.core.retrieval.adapters.sql.duckdb_sql_engine import DuckDBSqlEngine
from docpipe.core.retrieval.adapters.vector.milvus_query_adapter import MilvusVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.opensearch_query_adapter import OpenSearchVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.weaviate_query_adapter import WeaviateVectorQueryAdapter
from docpipe.core.retrieval.application.agent.retrieval_agent import RetrievalAgent
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.core.retrieval.application.search_service import SearchService
from docpipe.core.retrieval.application.sql_retriever import SqlRetriever
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.ports.inference_port import InferencePort
from docpipe.core.retrieval.domain.ports.reranker_port import RerankerPort
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.core.retrieval.factories.config import RetrievalConfig, VectorConfig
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
    def create(
        *,
        build_resolver: Callable[[], DerivativeResolverPort],
        build_document_sets: Callable[[], DocumentSetService],
    ) -> RetrievalServices | None:
        """Return the services, or None when retrieval is disabled or its configuration cannot be used.

        Call it once per process, because all requests share the limit on concurrent searches. The resolver and the
        document set service are built only when they are needed, so a server without retrieval opens no document set
        storage for it.
        """
        try:
            config = RetrievalConfig.load()
            if not config.enabled:
                return None
            adapters = RetrievalServiceFactory._adapters()
            if problem := RetrievalServiceFactory._connection_problem(config=config, adapters=adapters):
                logger.error("Retrieval stays disabled: %s", problem)
                return None
            return RetrievalServiceFactory._build(
                config=config, resolver=build_resolver(), adapters=adapters, build_document_sets=build_document_sets
            )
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
        *,
        config: RetrievalConfig,
        resolver: DerivativeResolverPort,
        adapters: Mapping[str, VectorStoreQueryPort],
        build_document_sets: Callable[[], DocumentSetService],
    ) -> RetrievalServices:
        """Create one instance of each part."""
        model = InferenceBridge(config=config.llm) if config.llm else None
        sql_retriever = None
        if model is not None and config.sql.enabled:
            sql_retriever = RetrievalServiceFactory._build_sql(
                config=config, model=model, document_sets=build_document_sets()
            )
        retriever = VectorRetriever(
            embedder=EmbeddingBridge(config=config.embeddings),
            adapters=adapters,
            config=config,
            reranker=RetrievalServiceFactory._reranker(config=config.vector),
        )
        synthesizer = Synthesizer(model=model, config=config.synthesis)
        agent = None
        if config.agent.enabled and model is not None and model.can_call_tools:
            agent = RetrievalAgent(
                model=model,
                retriever=retriever,
                sql_retriever=sql_retriever,
                synthesizer=synthesizer,
                config=config.agent,
            )
        elif config.agent.enabled:
            logger.info("The retrieval agent is not available: retrieval.llm needs a provider that can call tools")
        search = SearchService(
            resolver=resolver,
            adapters=adapters,
            retriever=retriever,
            synthesizer=synthesizer,
            cache=MemoryRetrievalCache(config=config.cache) if config.cache.enabled else None,
            config=config,
            sql_retriever=sql_retriever,
            agent=agent,
        )
        return RetrievalServices(search=search, jobs=SearchJobQueue(config=config.async_queue))

    @staticmethod
    def _reranker(*, config: VectorConfig) -> RerankerPort | None:
        """Create the configured reranker, which loads no model yet."""
        if config.reranker == "none":
            return None
        if config.reranker.provider == "litellm":
            return LiteLLMReranker(config=config.reranker)
        return CrossEncoderReranker(config=config.reranker)

    @staticmethod
    def _build_sql(*, config: RetrievalConfig, model: InferencePort, document_sets: DocumentSetService) -> SqlRetriever:
        """Create the parts that query document set tables, all in the file the document set data store uses."""
        _, database_path = RetrievalServiceFactory._repository_file(asset_type=DocumentSet)
        if RetrievalServiceFactory._is_asset_database(database_path=database_path):
            logger.warning(
                "SQL retrieval shares its DuckDB file with the asset repositories. A query locks the file while it "
                "runs, which can delay asset and ingestion writes by up to retrieval.sql.timeout_seconds."
            )
        return SqlRetriever(
            source=AttachmentTargetSource(document_sets=document_sets, database_path=database_path),
            engine=DuckDBSqlEngine(database_path=database_path, config=config.sql),
            model=model,
            config=config,
        )

    @staticmethod
    def _is_asset_database(*, database_path: str) -> bool:
        """Tell whether document sets or libraries are stored in this file as well."""
        for asset_type in (DocumentSet, DocumentLibrary):
            repository_type, path = RetrievalServiceFactory._repository_file(asset_type=asset_type)
            is_duckdb = repository_type.lower() == RepositoryType.DUCKDB.value
            if is_duckdb and Path(path).resolve() == Path(database_path).resolve():
                return True
        return False

    @staticmethod
    def _repository_file(*, asset_type: type[DocumentSet | DocumentLibrary]) -> tuple[str, str]:
        """Return the repository type of an asset and its DuckDB path, which data tables use for every type."""
        repository_type, settings = AssetRepositoryFactory.get_repository_config(
            asset_type_name=asset_type.get_config_key()
        )
        # Document sets and libraries have the same default file.
        path = settings.get(OperatorConstants.DocumentSet.DATABASE_PATH, DocpipeConstants.DOCUMENT_SET_DEFAULT_DB_PATH)
        return repository_type, path
