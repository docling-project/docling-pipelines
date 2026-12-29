# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pure resolution from a document set's data card to its derivatives."""

from collections import defaultdict
from datetime import UTC, datetime

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    ColumnMapping,
    DerivativeConflict,
    DocumentSetDerivative,
    EmbeddingSpec,
    VectorStoreDerivative,
)
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardEmbedding,
    DataCardFeatureMapping,
    DataCardOperator,
    DataCardRun,
)
from docpipe.core.constants.operator_constants import OperatorConstants


class DerivativeResolution:
    """Turns a ``DataCard`` into a ``DocumentSetDerivative``."""

    @staticmethod
    def resolve(*, card: DataCard) -> DocumentSetDerivative:
        """Resolve a card; an empty card gives no stores and an unknown, protected ACL state."""
        stores = []
        for run in DerivativeResolution._latest_runs(card=card):
            stores.extend(DerivativeResolution._run_stores(run=run))
        vector_stores, conflicts = DerivativeResolution._deduplicate(stores=stores)
        acl_state = DerivativeResolution._acl_state(propagate_source_acls=card.propagate_source_acls)

        return DocumentSetDerivative(
            vector_stores=vector_stores,
            conflicts=conflicts,
            acl_state=acl_state,
            acl_protected=acl_state is not AclState.UNPROTECTED,
            purpose=card.purpose,
            summary=card.summary,
            language=card.language,
        )

    @staticmethod
    def _latest_runs(*, card: DataCard) -> list[DataCardRun]:
        """Return the latest run of each flow, newest first."""
        latest_runs = []
        for flow in card.flows:
            runs = [run for job in flow.details.jobs for run in job.runs]
            if runs:
                latest_runs.append(max(runs, key=DerivativeResolution._executed_at))
        return sorted(latest_runs, key=DerivativeResolution._executed_at, reverse=True)

    @staticmethod
    def _executed_at(run: DataCardRun) -> datetime:
        """Parse a run's timestamp; a missing or unparsable one sorts as the oldest."""
        oldest = datetime.min.replace(tzinfo=UTC)
        if not run.executed_at:
            return oldest
        try:
            parsed = datetime.fromisoformat(run.executed_at)
        except ValueError:
            return oldest
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    @staticmethod
    def _run_stores(*, run: DataCardRun) -> list[VectorStoreDerivative]:
        """Return the vector stores a run wrote to, skipping entries without a provider or path."""
        stores = []
        for index, operator in enumerate(run.operators):
            if operator.type != OperatorConstants.Operators.VECTORDB or operator.derivative_store is None:
                continue
            store = DerivativeResolution._resolve_store(
                card_store=operator.derivative_store, operators=run.operators, store_index=index
            )
            if store is not None:
                stores.append(store)
        return stores

    @staticmethod
    def _resolve_store(
        *, card_store: DataCardDerivativeStore, operators: list[DataCardOperator], store_index: int
    ) -> VectorStoreDerivative | None:
        """Resolve one card entry, or None when it does not say which index it wrote to."""
        if not card_store.name or not card_store.path:
            return None

        mappings = card_store.feature_mappings or []
        embedding = DerivativeResolution._pair_embedding(
            operators=operators, store_index=store_index, mappings=mappings
        )
        columns = DerivativeResolution._column_mapping(mappings=mappings, embedding=embedding)
        return VectorStoreDerivative(
            provider=card_store.name,
            path=card_store.path,
            connection=card_store.connection,
            add_sparse_vector=card_store.add_sparse_vector,
            similarity=card_store.similarity,
            embedding=DerivativeResolution._embedding_spec(embedding=embedding),
            column_mapping=columns,
            # Without mappings the vectordb operator still writes id to its default document_id column.
            correlatable=not mappings or columns.document_id is not None,
        )

    @staticmethod
    def _pair_embedding(
        *, operators: list[DataCardOperator], store_index: int, mappings: list[DataCardFeatureMapping]
    ) -> DataCardEmbedding | None:
        """Pick the first embedding the store maps, else the nearest one before the store."""
        mapped_features = {mapping.feature_name for mapping in mappings if mapping.feature_name}
        for embedding in DerivativeResolution._embeddings(operators=operators):
            if embedding.feature in mapped_features:
                return embedding

        preceding = DerivativeResolution._embeddings(operators=operators[:store_index])
        return preceding[-1] if preceding else None

    @staticmethod
    def _embeddings(*, operators: list[DataCardOperator]) -> list[DataCardEmbedding]:
        """Return all recorded embeddings, in operator order."""
        embeddings = []
        for operator in operators:
            if operator.type == OperatorConstants.Operators.EMBEDDINGS:
                embeddings.extend(operator.embeddings)
        return embeddings

    @staticmethod
    def _embedding_spec(*, embedding: DataCardEmbedding | None) -> EmbeddingSpec | None:
        """Drop the source column, which is not an index field."""
        if embedding is None:
            return None
        return EmbeddingSpec(
            embedding_type=embedding.type,
            provider=embedding.provider,
            model_id=embedding.model_id,
            dimension_size=embedding.dimension_size,
        )

    @staticmethod
    def _column_mapping(
        *, mappings: list[DataCardFeatureMapping], embedding: DataCardEmbedding | None
    ) -> ColumnMapping:
        """Read index column names from explicit mappings only; anything unmapped stays null."""
        column_by_feature: dict[str, str] = {}
        for mapping in mappings:
            if mapping.feature_name and mapping.mapped_column_name:
                column_by_feature.setdefault(mapping.feature_name, mapping.mapped_column_name)

        columns = OperatorConstants.Columns
        vector_feature = embedding.feature if embedding else None
        return ColumnMapping(
            document_id=column_by_feature.get(columns.ID),
            document_name=column_by_feature.get(columns.NAME),
            text=column_by_feature.get(columns.DOC_COLUMN_DEFAULT),
            vector=column_by_feature.get(vector_feature) if vector_feature else None,
            sparse=column_by_feature.get(columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT),
            allowed_users=column_by_feature.get(columns.ALLOWED_USERS),
        )

    @staticmethod
    def _deduplicate(
        *, stores: list[VectorStoreDerivative]
    ) -> tuple[list[VectorStoreDerivative], list[DerivativeConflict]]:
        """Keep the first (newest) entry of each store and report embedding disagreements."""
        entries_by_store = defaultdict(list)
        for store in stores:
            entries_by_store[(store.provider, store.connection, store.path)].append(store)

        newest_stores = []
        conflicts = []
        for entries in entries_by_store.values():
            newest_stores.append(entries[0])
            conflicts.extend(DerivativeResolution._find_conflicts(entries=entries))
        return newest_stores, conflicts

    @staticmethod
    def _find_conflicts(*, entries: list[VectorStoreDerivative]) -> list[DerivativeConflict]:
        """Compare the embeddings recorded for one store."""
        embeddings = [entry.embedding for entry in entries if entry.embedding]
        # Null means "not recorded", so it never counts as a different value.
        model_ids = {embedding.model_id for embedding in embeddings if embedding.model_id is not None}
        dimensions = {embedding.dimension_size for embedding in embeddings if embedding.dimension_size is not None}

        provider = entries[0].provider
        conflicts = []
        if len(model_ids) > 1:
            conflicts.append(DerivativeConflict(provider=provider, kind="embedding_model"))
        if len(dimensions) > 1:
            conflicts.append(DerivativeConflict(provider=provider, kind="embedding_dimension"))
        return conflicts

    @staticmethod
    def _acl_state(*, propagate_source_acls: bool | None) -> AclState:
        """Map the card's three-state flag; null means no run recorded it."""
        if propagate_source_acls is None:
            return AclState.UNKNOWN
        return AclState.PROTECTED if propagate_source_acls else AclState.UNPROTECTED
