# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Converts between the retrieval bodies and the domain models."""

from collections.abc import Sequence
from dataclasses import asdict

from docpipe.api.dto.retrieval_dto import (
    RetrievalAdditionalInfo,
    RetrievalAgentBudget,
    RetrievalAgentInfo,
    RetrievalAgentResponse,
    RetrievalAgentStep,
    RetrievalAgentStepResults,
    RetrievalCitedDocument,
    RetrievalHitResponse,
    RetrievalResultMetadata,
    RetrievalResultResponse,
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    RetrievalSqlDataResponse,
    RetrievalSqlResultMetadata,
    RetrievalSqlResultResponse,
)
from docpipe.core.retrieval.domain.models.agent import AgentStep
from docpipe.core.retrieval.domain.models.query import QueryRequest, QueryResponse, ResultItem, SqlResultItem


class RetrievalMapper:
    """Static mapper for the retrieval routes."""

    @staticmethod
    def to_query(*, body: RetrievalSearchRequest) -> QueryRequest:
        """Convert a request body, reading ``asset_id`` as the kind of target that ``asset_type`` names."""
        library_id, document_set_id = body.document_library_id, body.document_set_id
        if body.asset_id and body.asset_type == "document_library":
            library_id = body.asset_id
        elif body.asset_id:
            document_set_id = body.asset_id
        return QueryRequest(
            query=body.query,
            document_library_id=library_id,
            document_set_id=document_set_id,
            limit=body.search_config.limit if body.search_config else None,
            disable_cache=body.disable_cache,
        )

    @staticmethod
    def to_response(*, response: QueryResponse) -> RetrievalSearchResponse:
        """Convert a finished search."""
        return RetrievalSearchResponse(
            request_id=response.request_id,
            status=response.status,
            execution_time=response.execution_time_ms,
            generated_text=response.generated_text,
            results=[RetrievalMapper._to_result(item=item) for item in response.results],
            additional_info=RetrievalAdditionalInfo(notes=response.additional_info.notes),
        )

    @staticmethod
    def to_agent_response(*, response: QueryResponse) -> RetrievalAgentResponse:
        """Convert a finished run of the agent."""
        info = response.additional_info
        agent_info = RetrievalAgentInfo(
            notes=info.notes,
            agent_trace=RetrievalMapper.to_steps(steps=info.agent_steps),
            agent_budget=RetrievalAgentBudget(**asdict(info.agent_budget)) if info.agent_budget else None,
            cited_documents=[RetrievalCitedDocument(**asdict(document)) for document in info.cited_documents],
        )
        fields = dict(RetrievalMapper.to_response(response=response))
        return RetrievalAgentResponse(**fields | {"additional_info": agent_info})

    @staticmethod
    def to_steps(*, steps: Sequence[AgentStep]) -> list[RetrievalAgentStep]:
        """Convert the steps of the agent as they are now."""
        return [RetrievalAgentStep.model_validate(step) for step in steps]

    @staticmethod
    def to_step_results(*, step: AgentStep) -> RetrievalAgentStepResults:
        """Convert what a step found."""
        return RetrievalAgentStepResults(results=[RetrievalMapper._to_result(item=item) for item in step.results])

    @staticmethod
    def _to_result(*, item: ResultItem | SqlResultItem) -> RetrievalResultResponse | RetrievalSqlResultResponse:
        """Convert the hits of one store or the rows of one table."""
        if isinstance(item, SqlResultItem):
            return RetrievalSqlResultResponse(
                data=RetrievalSqlDataResponse(columns=item.columns, rows=item.rows),
                metadata=RetrievalSqlResultMetadata(document_set_ids=item.document_set_ids, statement=item.statement),
            )
        return RetrievalResultResponse(
            data=[
                RetrievalHitResponse(
                    document_id=hit.document_id, document_name=hit.document_name, text=hit.text, score=hit.score
                )
                for hit in item.data
            ],
            metadata=RetrievalResultMetadata(document_set_id=item.document_set_id),
        )
