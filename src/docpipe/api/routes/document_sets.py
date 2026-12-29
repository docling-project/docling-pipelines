# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Document set management API routes."""

import sys

# Import to trigger adapter registration
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

import docpipe.core.assets.document_sets.adapters.duckdb  # noqa: F401
from docpipe.api.auth.actor import get_actor_context
from docpipe.api.auth.guards import require_role
from docpipe.api.auth.roles import Role
from docpipe.api.dependencies import get_data_card_service, get_document_set_service, get_flow_service
from docpipe.api.dto.data_card_dto import DataCardResponse, DataCardUpdateRequest
from docpipe.api.dto.document_set_dto import (
    DocumentSetCreateRequest,
    DocumentSetListResponse,
    DocumentSetPreviewResponse,
    DocumentSetResponse,
    DocumentSetUpdateRequest,
)
from docpipe.api.dto.error_dto import ErrorResponse
from docpipe.api.dto.field_definitions import (
    OFFSET_MAX,
    OFFSET_MIN,
    PROJECT_FILTER_DESC,
    UUID_LENGTH,
    UUID_PATTERN,
)
from docpipe.api.dto.mappers.data_card_mapper import DataCardMapper
from docpipe.api.routes.document_set_utils import (
    document_set_to_response,
    table_to_preview_response,
)
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import (
    DocumentSetService,
)
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.flows.application.services.flow_service import FlowService
from docpipe.core.models.actor_context import ActorContext
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)

document_sets_router = APIRouter(prefix="/document-sets", tags=["document-sets"])

# Path parameter type definitions
DocumentSetIdPath = Annotated[
    str,
    Path(
        description="Unique identifier for the document set",
        min_length=UUID_LENGTH,
        max_length=UUID_LENGTH,
        pattern=UUID_PATTERN,
        examples=["550e8400-e29b-41d4-a716-446655440000"],
    ),
]

# Query parameter type definitions
LimitQuery = Annotated[
    int,
    Query(
        description="Maximum number of items to return",
        ge=1,
        le=1000,
        examples=[100],
        json_schema_extra={"format": "int32"},
    ),
]

OffsetQuery = Annotated[
    int,
    Query(
        description="Number of items to skip",
        ge=OFFSET_MIN,
        le=OFFSET_MAX,
        examples=[0],
        json_schema_extra={"format": "int32"},
    ),
]

ContainerIdQuery = Annotated[
    str | None,
    Query(
        description=PROJECT_FILTER_DESC,
        min_length=UUID_LENGTH,
        max_length=UUID_LENGTH,
        pattern=UUID_PATTERN,
        examples=["550e8400-e29b-41d4-a716-446655440000"],
    ),
]

DeleteDataQuery = Annotated[
    bool,
    Query(
        description="Whether to delete the underlying stored document data as well as metadata",
        examples=[True],
    ),
]


def get_pagination_params(
    *,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> tuple[int, int]:
    """Extract and validate pagination parameters."""
    return limit, offset


# Dependency injection now handled in api/dependencies.py
DocumentSetServiceDep = Annotated[DocumentSetService, Depends(get_document_set_service)]
PaginationDep = Annotated[tuple[int, int], Depends(get_pagination_params)]
DataCardServiceDep = Annotated[DataCardService, Depends(get_data_card_service)]
FlowServiceDep = Annotated[FlowService, Depends(get_flow_service)]
ActorDep = Annotated[ActorContext, Depends(get_actor_context)]


def current_flow_names(*, card: DataCard, flow_service: FlowService) -> dict[str, str]:
    """Look up the current name of every flow listed in a card, once per distinct flow ID.

    A flow that was deleted, or whose lookup fails, is left out so the recorded name is shown. Nothing is
    written back to the card.
    """
    names: dict[str, str] = {}
    seen: set[str] = set()
    for flow in card.flows:
        flow_id = flow.details.id
        if not flow_id or flow_id in seen:
            continue
        seen.add(flow_id)
        try:
            name = flow_service.get_flow(flow_id).name
        except Exception as exc:
            logger.debug("Flow name lookup failed for %s: %s", flow_id, type(exc).__name__)
            continue
        if name:
            names[flow_id] = name
    return names


@document_sets_router.post(
    "",
    dependencies=[Depends(require_role(Role.EDITOR))],
    response_model=DocumentSetResponse,
    status_code=201,
    operation_id="create_document_set",
    summary="Create or retrieve a document set (idempotent)",
    responses={
        201: {
            "description": "Document set created or retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "id": "550e8400-e29b-41d4-a716-446655440000",
                        "name": "Research Documents",
                        "description": "Collection of research papers and reports.",
                        "storage_backend": "duckdb",
                        "database_path": "document_sets.duckdb",
                        "table_name": "research_documents",
                        "total_documents": 0,
                        "total_size_bytes": 0,
                        "total_pages": 0,
                        "created_at": "2026-04-01T11:00:00Z",
                        "updated_at": "2026-04-01T11:00:00Z",
                        "metadata": {"source": "research_portal"},
                    }
                }
            },
        },
        400: {
            "model": ErrorResponse,
            "description": "Invalid request data or validation error",
        },
        500: {
            "model": ErrorResponse,
            "description": "Internal server error",
        },
    },
)
async def create_document_set(
    request: Request,
    payload: DocumentSetCreateRequest,
    service: DocumentSetServiceDep,
) -> DocumentSetResponse:
    """Create or retrieve a document set (idempotent operation).

    This endpoint implements a get-or-create pattern: if a document set with
    the given name already exists, it will be returned. Otherwise, a new one
    will be created. This makes the operation safe for repeated calls with
    the same name.
    """
    logger.debug("Creating or retrieving document set: %s", payload.name)
    document_set = service.create_document_set(
        name=payload.name,
        description=payload.description,
        metadata=payload.metadata,
    )
    attachment_ref = service.get_attachment_ref(document_set_id=document_set.asset_id)
    logger.info("Successfully created or retrieved document set %s", document_set.asset_id)
    return document_set_to_response(document_set=document_set, attachment_ref=attachment_ref)


@document_sets_router.get(
    "/{document_set_id}",
    response_model=DocumentSetResponse,
    operation_id="get_document_set",
    summary="Get document set by ID",
    responses={
        200: {
            "description": "Document set retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "id": "550e8400-e29b-41d4-a716-446655440000",
                        "name": "Research Documents",
                        "description": "Collection of research papers and reports.",
                        "storage_backend": "duckdb",
                        "database_path": "document_sets.duckdb",
                        "table_name": "research_documents",
                        "total_documents": 125,
                        "total_size_bytes": 1048576,
                        "total_pages": 820,
                        "created_at": "2026-04-01T11:00:00Z",
                        "updated_at": "2026-04-01T11:30:00Z",
                        "metadata": {"source": "research_portal", "team": "nlp"},
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Validation error"},
        404: {"model": ErrorResponse, "description": "Document set not found"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def get_document_set(
    service: DocumentSetServiceDep,
    document_set_id: DocumentSetIdPath,
) -> DocumentSetResponse:
    """Retrieve a document set by ID."""
    logger.debug("Retrieving document set: %s", document_set_id)
    document_set = service.get_document_set(document_set_id=document_set_id)
    attachment_ref = service.get_attachment_ref(document_set_id=document_set_id)
    logger.info("Successfully retrieved document set %s", document_set_id)
    return document_set_to_response(document_set=document_set, attachment_ref=attachment_ref)


@document_sets_router.get(
    "",
    response_model=DocumentSetListResponse,
    operation_id="list_document_sets",
    summary="List document sets with pagination",
    responses={
        200: {
            "description": "Document sets retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "items": [
                            {
                                "id": "550e8400-e29b-41d4-a716-446655440000",
                                "name": "Research Documents",
                                "description": "Collection of research papers and reports.",
                                "storage_backend": "duckdb",
                                "database_path": "document_sets.duckdb",
                                "table_name": "research_documents",
                                "total_documents": 125,
                                "total_size_bytes": 1048576,
                                "total_pages": 820,
                                "created_at": "2026-04-01T11:00:00Z",
                                "updated_at": "2026-04-01T11:30:00Z",
                                "metadata": {"source": "research_portal", "team": "nlp"},
                            }
                        ],
                        "total": 1,
                        "limit": 100,
                        "offset": 0,
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Validation error"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def list_document_sets(
    request: Request,
    service: DocumentSetServiceDep,
    pagination: PaginationDep,
    flow_service: FlowServiceDep,
    container_id: ContainerIdQuery = None,
) -> DocumentSetListResponse:
    """List document sets with offset-based pagination, optionally only those that a project's flows wrote."""
    limit, offset = pagination
    logger.debug("Listing document sets: offset=%s limit=%s", offset, limit)
    flow_ids = None
    if container_id is not None:
        flows = flow_service.list_flows(container_id=container_id, limit=sys.maxsize)
        flow_ids = {flow.flow_id for flow in flows if flow.flow_id}
    items = service.list_document_sets(limit=limit, offset=offset, flow_ids=flow_ids)
    logger.info("Successfully retrieved %s document sets", len(items))
    return DocumentSetListResponse(
        items=[
            document_set_to_response(
                document_set=item,
                attachment_ref=service.get_attachment_ref(document_set_id=item.asset_id),
            )
            for item in items
        ],
        total=len(items),
        limit=limit,
        offset=offset,
    )


@document_sets_router.patch(
    "/{document_set_id}",
    dependencies=[Depends(require_role(Role.EDITOR))],
    response_model=DocumentSetResponse,
    operation_id="update_document_set",
    summary="Update document set metadata",
    responses={
        200: {
            "description": "Document set updated successfully",
            "content": {
                "application/json": {
                    "example": {
                        "id": "550e8400-e29b-41d4-a716-446655440000",
                        "name": "Research Documents",
                        "description": "Updated document set description.",
                        "storage_backend": "duckdb",
                        "database_path": "document_sets.duckdb",
                        "table_name": "research_documents",
                        "total_documents": 125,
                        "total_size_bytes": 1048576,
                        "total_pages": 820,
                        "created_at": "2026-04-01T11:00:00Z",
                        "updated_at": "2026-04-01T11:35:00Z",
                        "metadata": {"version": "2.0", "owner": "platform-team"},
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Validation error"},
        404: {"model": ErrorResponse, "description": "Document set not found"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def update_document_set(
    payload: DocumentSetUpdateRequest,
    service: DocumentSetServiceDep,
    document_set_id: DocumentSetIdPath,
) -> DocumentSetResponse:
    """Update mutable document set metadata fields."""
    logger.debug("Updating document set: %s", document_set_id)
    updated_document_set = service.update_document_set(
        document_set_id=document_set_id,
        description=payload.description,
        metadata=payload.metadata,
    )
    attachment_ref = service.get_attachment_ref(document_set_id=document_set_id)
    logger.info("Successfully updated document set %s", document_set_id)
    return document_set_to_response(document_set=updated_document_set, attachment_ref=attachment_ref)


@document_sets_router.delete(
    "/{document_set_id}",
    dependencies=[Depends(require_role(Role.EDITOR))],
    status_code=204,
    operation_id="delete_document_set",
    summary="Delete a document set",
    responses={
        204: {
            "description": "Document set deleted successfully (no content returned)",
        },
        400: {"model": ErrorResponse, "description": "Validation error"},
        404: {"model": ErrorResponse, "description": "Document set not found"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def delete_document_set(
    request: Request,
    service: DocumentSetServiceDep,
    document_set_id: DocumentSetIdPath,
    delete_data: DeleteDataQuery = True,
) -> None:
    """Delete a document set and optionally its stored data.

    Returns HTTP 204 No Content on successful deletion following REST conventions.
    """
    logger.debug("Deleting document set: %s delete_data=%s", document_set_id, delete_data)
    service.delete_document_set(document_set_id=document_set_id, delete_data=delete_data)
    logger.info("Successfully deleted document set %s", document_set_id)


@document_sets_router.get(
    "/{document_set_id}/preview",
    response_model=DocumentSetPreviewResponse,
    operation_id="preview_document_set_data",
    summary="Preview document set data",
    responses={
        200: {
            "description": "Document set preview retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "columns": ["doc_id", "title", "content", "size_bytes"],
                        "data": [
                            {
                                "doc_id": "doc-001",
                                "title": "Research Paper A",
                                "content": "Abstract of research paper...",
                                "size_bytes": 15360,
                            },
                            {
                                "doc_id": "doc-002",
                                "title": "Research Paper B",
                                "content": "Abstract of another paper...",
                                "size_bytes": 18432,
                            },
                        ],
                        "total_rows": 2,
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Validation error"},
        404: {"model": ErrorResponse, "description": "Document set not found"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def preview_document_set_data(
    request: Request,
    service: DocumentSetServiceDep,
    pagination: PaginationDep,
    document_set_id: DocumentSetIdPath,
) -> DocumentSetPreviewResponse:
    """Preview stored document set rows using offset-based pagination."""
    limit, offset = pagination
    logger.debug(
        "Previewing document set data: document_set_id=%s offset=%s limit=%s",
        document_set_id,
        offset,
        limit,
    )
    table = service.preview_data(document_set_id=document_set_id, limit=limit, offset=offset)
    logger.info(
        "Successfully retrieved preview for document set %s with %s rows",
        document_set_id,
        table.num_rows,
    )
    return table_to_preview_response(table=table)


@document_sets_router.get(
    "/{document_set_id}/data-card",
    response_model=DataCardResponse,
    operation_id="get_document_set_data_card",
    summary="Get document set data card",
    responses={
        200: {"description": "Data card retrieved successfully. A set without a card returns empty fields."},
        400: {"model": ErrorResponse, "description": "Validation error"},
        404: {"model": ErrorResponse, "description": "Document set not found"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def get_document_set_data_card(
    data_card_service: DataCardServiceDep,
    flow_service: FlowServiceDep,
    document_set_id: DocumentSetIdPath,
) -> DataCardResponse:
    """Return the provenance data card of a document set, with current flow names."""
    logger.debug("Retrieving data card of document set: %s", document_set_id)
    # get_card raises the same 404 as every other document set route, so no separate existence read is needed.
    card = data_card_service.get_card(document_set_id=document_set_id)
    flow_names = current_flow_names(card=card, flow_service=flow_service)
    return DataCardMapper.to_response(card=card, flow_names=flow_names)


@document_sets_router.patch(
    "/{document_set_id}/data-card",
    dependencies=[Depends(require_role(Role.EDITOR))],
    response_model=DataCardResponse,
    operation_id="update_document_set_data_card",
    summary="Update document set data card descriptive fields",
    responses={
        200: {"description": "Data card updated successfully"},
        400: {
            "model": ErrorResponse,
            "description": "Validation error, an unknown field such as flows, or propagate_source_acls null",
        },
        404: {"model": ErrorResponse, "description": "Document set not found"},
        409: {"model": ErrorResponse, "description": "propagate_source_acls cannot be lowered from true to false"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)
async def update_document_set_data_card(
    payload: DataCardUpdateRequest,
    data_card_service: DataCardServiceDep,
    flow_service: FlowServiceDep,
    actor: ActorDep,
    document_set_id: DocumentSetIdPath,
) -> DataCardResponse:
    """Update the descriptive fields of a data card. Omitted fields are unchanged and null clears one."""
    logger.debug("Updating data card of document set: %s", document_set_id)
    # No pre-check: the audited service call raises the 404, so a failed update is audited.
    card = data_card_service.update_descriptive_fields(
        document_set_id=document_set_id,
        updates=payload.model_dump(exclude_unset=True),
        actor=actor,
    )
    flow_names = current_flow_names(card=card, flow_service=flow_service)
    logger.info("Successfully updated data card of document set %s", document_set_id)
    return DataCardMapper.to_response(card=card, flow_names=flow_names)
