# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pure resolution from a document set's data card to its derivatives."""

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
    DataCardEmbedding,
    DataCardFeatureMapping,
    DataCardFlow,
    DataCardOperator,
    DataCardRun,
)
from docpipe.core.constants.operator_constants import OperatorConstants


class DerivativeResolution:
    """Turns a ``DataCard`` into a ``DocumentSetDerivative``."""

    @staticmethod
    def resolve(*, card: DataCard | None) -> DocumentSetDerivative:
        """Resolve vector stores, conflicts, ACL state, and descriptive hints from a card."""
        if card is None:
            return DocumentSetDerivative()

        latest_runs = [run for flow in card.flows if (run := DerivativeResolution._latest_run(flow=flow))]
        latest_runs.sort(key=DerivativeResolution._executed_at, reverse=True)
        stores = [store for run in latest_runs for store in DerivativeResolution._run_stores(run=run)]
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
    def _latest_run(*, flow: DataCardFlow) -> DataCardRun | None:
        """Return the newest run across all jobs of a flow."""
        runs = [run for job in flow.details.jobs for run in job.runs]
        return max(runs, key=DerivativeResolution._executed_at, default=None)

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
        """Return the vector stores of a run, each with its embedding and index columns."""
        stores = []
        for index, operator in enumerate(run.operators):
            store = operator.derivative_store
            if operator.type != OperatorConstants.Operators.VECTORDB or store is None:
                continue
            if not store.name or not store.path:
                continue

            mappings = store.feature_mappings or []
            embedding = DerivativeResolution._pair_embedding(
                operators=run.operators, store_index=index, mappings=mappings
            )
            columns = DerivativeResolution._column_mapping(
                mappings=mappings, vector_feature=embedding.feature if embedding else None
            )
            stores.append(
                VectorStoreDerivative(
                    provider=store.name,
                    path=store.path,
                    connection=store.connection,
                    add_sparse_vector=store.add_sparse_vector,
                    embedding=DerivativeResolution._embedding_spec(embedding=embedding),
                    column_mapping=columns,
                    # Without mappings the operator writes id to its default document_id column.
                    correlatable=not mappings or columns.document_id is not None,
                )
            )
        return stores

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
        """Return every embedding recorded by the embeddings operators, in operator order."""
        return [
            embedding
            for operator in operators
            if operator.type == OperatorConstants.Operators.EMBEDDINGS
            for embedding in operator.embeddings
        ]

    @staticmethod
    def _embedding_spec(*, embedding: DataCardEmbedding | None) -> EmbeddingSpec | None:
        """Copy the model facts of a card embedding."""
        if embedding is None:
            return None
        return EmbeddingSpec(
            embedding_type=embedding.type,
            provider=embedding.provider,
            model_id=embedding.model_id,
            dimension_size=embedding.dimension_size,
        )

    @staticmethod
    def _column_mapping(*, mappings: list[DataCardFeatureMapping], vector_feature: str | None) -> ColumnMapping:
        """Read index column names from explicit mappings only; anything unmapped stays null."""
        columns = OperatorConstants.Columns
        mapped: dict[str | None, str] = {}
        for mapping in mappings:
            if mapping.feature_name and mapping.mapped_column_name:
                mapped.setdefault(mapping.feature_name, mapping.mapped_column_name)

        return ColumnMapping(
            document_id=mapped.get(columns.ID),
            text=mapped.get(columns.DOC_COLUMN_DEFAULT),
            vector=mapped.get(vector_feature),
            sparse=mapped.get(columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT),
            allowed_users=mapped.get(columns.ALLOWED_USERS),
        )

    @staticmethod
    def _deduplicate(
        *, stores: list[VectorStoreDerivative]
    ) -> tuple[list[VectorStoreDerivative], list[DerivativeConflict]]:
        """Keep the first (newest) entry of each store and report embedding disagreements."""
        by_key: dict[tuple[str, str | None, str], list[VectorStoreDerivative]] = {}
        for store in stores:
            by_key.setdefault((store.provider, store.connection, store.path), []).append(store)

        conflicts = []
        for entries in by_key.values():
            embeddings = [entry.embedding for entry in entries if entry.embedding]
            # Null means "not recorded", so it never counts as a different value.
            models = {embedding.model_id for embedding in embeddings if embedding.model_id is not None}
            dimensions = {embedding.dimension_size for embedding in embeddings if embedding.dimension_size is not None}
            if len(models) > 1:
                conflicts.append(DerivativeConflict(provider=entries[0].provider, kind="embedding_model"))
            if len(dimensions) > 1:
                conflicts.append(DerivativeConflict(provider=entries[0].provider, kind="embedding_dimension"))
        return [entries[0] for entries in by_key.values()], conflicts

    @staticmethod
    def _acl_state(*, propagate_source_acls: bool | None) -> AclState:
        """Map the card's three-state ACL flag."""
        if propagate_source_acls is None:
            return AclState.UNKNOWN
        return AclState.PROTECTED if propagate_source_acls else AclState.UNPROTECTED
