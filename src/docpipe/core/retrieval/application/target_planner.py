# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Decides which vector stores of a document set are searched, and whether its table is queried."""

from collections.abc import Mapping
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative, VectorStoreDerivative
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.retrieval.domain.models.query import NoteCode
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.core.retrieval.factories.config import DEFAULT_CONNECTION, EmbeddingsConfig, RetrievalConfig


@dataclass(frozen=True, kw_only=True)
class TargetPlan:
    """The stores to search for one document set, whether to query its table, and why others were left out."""

    targets: list[VectorStoreTarget]
    query_table: bool
    notes: list[NoteCode]


class TargetPlanner:
    """Plans a search from the data card and the server configuration alone; it opens no store."""

    @staticmethod
    def plan(
        *,
        derivative: DocumentSetDerivative,
        config: RetrievalConfig,
        adapters: Mapping[str, VectorStoreQueryPort],
        caller: str,
    ) -> TargetPlan:
        """Turn each usable store into a target, and note once each reason a store was skipped.

        ``adapters`` maps a provider name to its adapter.
        """
        targets = []
        notes = []
        if not derivative.vector_stores:
            notes.append(NoteCode.NO_VECTOR_STORE)
        if derivative.conflicts:
            notes.append(NoteCode.EMBEDDING_CONFLICT)

        for store in derivative.vector_stores:
            planned = TargetPlanner._plan_store(
                derivative=derivative, store=store, config=config, adapters=adapters, caller=caller
            )
            if isinstance(planned, VectorStoreTarget):
                targets.append(planned)
            else:
                notes.append(planned)

        if not config.sql_enabled:
            notes.append(NoteCode.SQL_DISABLED)
        elif derivative.acl_protected:
            # A table cannot tell who may read a row, so there is no filter to apply as for a store.
            notes.append(NoteCode.ACL_PROTECTED_STORE_SKIPPED)
        return TargetPlan(
            targets=targets,
            query_table=config.sql_enabled and not derivative.acl_protected,
            notes=list(dict.fromkeys(notes)),
        )

    @staticmethod
    def _plan_store(
        *,
        derivative: DocumentSetDerivative,
        store: VectorStoreDerivative,
        config: RetrievalConfig,
        adapters: Mapping[str, VectorStoreQueryPort],
        caller: str,
    ) -> VectorStoreTarget | NoteCode:
        """Return the target, or the reason the store cannot be searched."""
        if derivative.document_set_id is None:
            raise ValueError("The derivative has no document set ID")

        spec = store.embedding
        if spec is None or not spec.model_id:
            return NoteCode.NO_EMBEDDING_MODEL
        if spec.embedding_type not in (None, "dense"):
            return NoteCode.EMBEDDING_TYPE_UNSUPPORTED
        embedding = TargetPlanner._allowed_model(
            provider=spec.provider, model_id=spec.model_id, embeddings=config.embeddings
        )
        if embedding is None:
            return NoteCode.EMBEDDING_MODEL_NOT_ALLOWED

        adapter = adapters.get(store.provider)
        if adapter is None:
            return NoteCode.PROVIDER_UNSUPPORTED
        # A named connection never falls back to the default one, which may be another cluster.
        connection_name = DEFAULT_CONNECTION if store.connection is None else store.connection
        connection = config.vector_stores.get(store.provider, {}).get(connection_name)
        if connection is None:
            return NoteCode.CONNECTION_NOT_CONFIGURED

        columns = store.column_mapping
        protected = derivative.acl_protected
        if protected and not (adapter.supports_acl_filter and columns.allowed_users):
            return NoteCode.ACL_PROTECTED_STORE_SKIPPED

        return VectorStoreTarget(
            document_set_id=derivative.document_set_id,
            provider=store.provider,
            path=store.path,
            connection=connection,
            embedding=embedding,
            document_id_field=columns.document_id or OperatorConstants.VectorDB.DEFAULT_DOCUMENT_ID_FIELD,
            text_field=columns.text or OperatorConstants.VectorDB.DEFAULT_TEXT_FIELD_NAME,
            vector_field=columns.vector or OperatorConstants.Columns.DENSE_EMBEDDINGS_COLUMN_DEFAULT,
            sparse_field=TargetPlanner._sparse_field(store=store),
            correlatable=store.correlatable,
            allowed_users_field=columns.allowed_users if protected else None,
            acl_user=caller if protected else None,
        )

    @staticmethod
    def _allowed_model(*, provider: str | None, model_id: str, embeddings: EmbeddingsConfig) -> EmbeddingModel | None:
        """Return the model to embed with, or None when the server may not load it."""
        provider = provider or embeddings.default_provider
        if provider is None:
            return None
        allowed = embeddings.allowed_models.get(provider, [])
        if model_id not in allowed and "*" not in allowed:
            return None
        return EmbeddingModel(provider=provider, model_id=model_id)

    @staticmethod
    def _sparse_field(*, store: VectorStoreDerivative) -> str | None:
        """Return the keyword search field, or None for a dense-only store."""
        if not store.add_sparse_vector:
            return None
        if store.column_mapping.sparse:
            return store.column_mapping.sparse
        # The vectordb operator names an unmapped sparse field differently in Milvus.
        if store.provider == OperatorConstants.VectorDB.MILVUS:
            return OperatorConstants.VectorDB.SPARSE_VECTOR_FIELD_NAME
        return OperatorConstants.VectorDB.SPARSE_EMBEDDINGS_COLUMN_DEFAULT
