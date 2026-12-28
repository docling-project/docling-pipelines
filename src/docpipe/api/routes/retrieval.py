# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Routes that search document libraries and document sets.

They are mounted outside ``/api/v1`` to keep the paths of existing ``retrieval-v2`` clients, so nothing is inherited
from that router and every route except the probes declares the role it needs.
"""

from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request, Response, status
from fastapi.responses import JSONResponse

from docpipe.api.auth.dependencies import get_current_user
from docpipe.api.auth.guards import require_role
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.dependencies import (
    get_retrieval_job_queue,
    get_retrieval_search_service,
    is_retrieval_ready,
    require_retrieval_agent,
)
from docpipe.api.dto.error_dto import ErrorResponse
from docpipe.api.dto.mappers.retrieval_mapper import RetrievalMapper
from docpipe.api.dto.retrieval_dto import (
    RetrievalAgentPendingResponse,
    RetrievalAgentResponse,
    RetrievalAgentStepResults,
    RetrievalPendingResponse,
    RetrievalProbeResponse,
    RetrievalSearchRequest,
    RetrievalSearchResponse,
)
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.core.retrieval.application.search_service import SearchService
from docpipe.core.retrieval.domain.exceptions import QueryNotFoundException, SearchFailedException
from docpipe.core.retrieval.domain.models.agent import AgentStep
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

retrieval_v1_router = APIRouter(prefix="/v1/retrieval", tags=["Retrieval"])
retrieval_v2_router = APIRouter(prefix="/v2/retrieval", tags=["Retrieval"])

CurrentUser = Annotated[User, Depends(get_current_user)]
Search = Annotated[SearchService, Depends(get_retrieval_search_service)]
Jobs = Annotated[SearchJobQueue, Depends(get_retrieval_job_queue)]

_VIEWER = [Depends(require_role(Role.VIEWER))]
_VIEWER_WITH_AGENT = [*_VIEWER, Depends(require_retrieval_agent)]
_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Not authenticated"},
    500: {"model": ErrorResponse, "description": "The search failed"},
    503: {"model": ErrorResponse, "description": "Retrieval is disabled, or too many searches are pending"},
}
_INVALID: dict[int | str, dict[str, Any]] = {400: {"model": ErrorResponse, "description": "Invalid request"}}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorResponse, "description": "Not found"}}
_NO_AGENT: dict[int | str, dict[str, Any]] = {501: {"model": ErrorResponse, "description": "The agent is disabled"}}
_PENDING: dict[int | str, dict[str, Any]] = {
    202: {"model": RetrievalPendingResponse, "description": "The search is still running"}
}


@retrieval_v1_router.post("/advanced/search", dependencies=_VIEWER, include_in_schema=False)
@retrieval_v1_router.post(
    "/search",
    dependencies=_VIEWER,
    operation_id="search_retrieval",
    summary="Search a document library or a document set",
    responses={**_ERRORS, **_INVALID, **_NOT_FOUND},
)
async def search(*, body: RetrievalSearchRequest, user: CurrentUser, service: Search) -> RetrievalSearchResponse:
    """Search and wait for the result. Also available as ``/v1/retrieval/advanced/search``."""
    try:
        response = await service.search(request=RetrievalMapper.to_query(body=body), caller=user.username)
        return RetrievalMapper.to_response(response=response)
    except Exception as error:
        if isinstance(error, DocpipeException) and error.status_code == status.HTTP_404_NOT_FOUND:
            raise
        # The error text can hold a host or a credential, and the global handlers would return it.
        logger.error("A search failed with %s", type(error).__name__)
        raise SearchFailedException from None


@retrieval_v2_router.post(
    "/advanced/search", status_code=status.HTTP_202_ACCEPTED, dependencies=_VIEWER, include_in_schema=False
)
@retrieval_v2_router.post(
    "/search",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=_VIEWER,
    operation_id="submit_retrieval_search",
    summary="Start a search in the background",
    responses={**_ERRORS, **_INVALID},
)
async def submit_search(
    *, body: RetrievalSearchRequest, user: CurrentUser, service: Search, jobs: Jobs
) -> RetrievalPendingResponse:
    """Start a search and return the ID to poll with. Also available as ``/v2/retrieval/advanced/search``."""
    run_search = partial(service.search, request=RetrievalMapper.to_query(body=body), caller=user.username)
    return RetrievalPendingResponse(query_id=jobs.submit(owner=user.username, search=run_search))


@retrieval_v2_router.get(
    "/advanced/search/result/{query_id}",
    response_model=RetrievalSearchResponse,
    dependencies=_VIEWER,
    include_in_schema=False,
)
@retrieval_v2_router.get(
    "/search/result/{query_id}",
    response_model=RetrievalSearchResponse,
    dependencies=_VIEWER,
    operation_id="get_retrieval_search_result",
    summary="Get the result of a search in the background",
    responses={**_ERRORS, **_NOT_FOUND, **_PENDING},
)
async def get_search_result(*, query_id: str, user: CurrentUser, jobs: Jobs) -> RetrievalSearchResponse | JSONResponse:
    """Return the result, or 202 while the search is running. Only the user who started the search finds it."""
    response = jobs.poll(owner=user.username, query_id=query_id)
    if response is None:
        pending = RetrievalPendingResponse(query_id=query_id)
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=pending.model_dump())
    return RetrievalMapper.to_response(response=response)


@retrieval_v2_router.post(
    "/agent/search",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=_VIEWER_WITH_AGENT,
    operation_id="submit_retrieval_agent_search",
    summary="Let the agent answer in the background",
    responses={**_ERRORS, **_INVALID, **_NO_AGENT},
)
async def submit_agent_search(
    *, body: RetrievalSearchRequest, user: CurrentUser, service: Search, jobs: Jobs
) -> RetrievalPendingResponse:
    """Start a run of the agent, which searches in several steps, and return the ID to poll with."""
    steps: list[AgentStep] = []
    ask_agent = partial(
        service.ask_agent, request=RetrievalMapper.to_query(body=body), caller=user.username, steps=steps
    )
    return RetrievalPendingResponse(query_id=jobs.submit(owner=user.username, search=ask_agent, steps=steps))


@retrieval_v2_router.get(
    "/agent/search/result/{query_id}",
    response_model=RetrievalAgentResponse,
    dependencies=_VIEWER_WITH_AGENT,
    operation_id="get_retrieval_agent_search_result",
    summary="Get the answer of the agent, or its steps so far",
    responses={
        **_ERRORS,
        **_NOT_FOUND,
        **_NO_AGENT,
        202: {"model": RetrievalAgentPendingResponse, "description": "The agent is still working"},
    },
)
async def get_agent_search_result(
    *, query_id: str, user: CurrentUser, jobs: Jobs
) -> RetrievalAgentResponse | JSONResponse:
    """Return the answer, or 202 with the steps so far. Only the user who started the run finds it."""
    response = jobs.poll(owner=user.username, query_id=query_id)
    if response is None:
        steps = RetrievalMapper.to_steps(steps=jobs.steps(owner=user.username, query_id=query_id))
        pending = RetrievalAgentPendingResponse(query_id=query_id, agent_trace=steps)
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=pending.model_dump(mode="json"))
    return RetrievalMapper.to_agent_response(response=response)


@retrieval_v2_router.get(
    "/agent/search/result/{query_id}/steps/{step_index}",
    dependencies=_VIEWER_WITH_AGENT,
    operation_id="get_retrieval_agent_step_results",
    summary="Get what one step of the agent found",
    responses={**_ERRORS, **_NOT_FOUND, **_NO_AGENT},
)
async def get_agent_step_results(
    *,
    query_id: str,
    step_index: Annotated[int, Path(ge=0, description="Position in agent_trace, starting at 0")],
    user: CurrentUser,
    jobs: Jobs,
) -> RetrievalAgentStepResults:
    """Return the rows or passages of a step, during the run and until it expires. Only the owner finds them."""
    steps = jobs.steps(owner=user.username, query_id=query_id)
    if step_index >= len(steps):
        raise QueryNotFoundException
    return RetrievalMapper.to_step_results(step=steps[step_index])


@retrieval_v2_router.get("/healthz", operation_id="check_retrieval_health", summary="Liveness probe")
async def check_health() -> RetrievalProbeResponse:
    """Answer as long as the process runs. Needs no login."""
    return RetrievalProbeResponse(status="ok")


@retrieval_v2_router.get(
    "/readyz",
    operation_id="check_retrieval_readiness",
    summary="Readiness probe",
    responses={503: {"model": RetrievalProbeResponse, "description": "Retrieval is disabled or not initialized"}},
)
async def check_readiness(*, request: Request, response: Response) -> RetrievalProbeResponse:
    """Tell whether searches are accepted. Needs no login."""
    if is_retrieval_ready(request):
        return RetrievalProbeResponse(status="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return RetrievalProbeResponse(status="unavailable")
