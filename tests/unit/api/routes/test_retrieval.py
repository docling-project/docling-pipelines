# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the retrieval routes on the real application."""

import asyncio
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import docpipe.api.main as api_main
from docpipe.api import dependencies
from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME, get_current_user
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.middleware import api_logging_middleware
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentStep
from docpipe.core.retrieval.domain.models.query import (
    AdditionalInfo,
    Hit,
    QueryRequest,
    QueryResponse,
    QueryStatus,
    ResultItem,
)
from docpipe.core.retrieval.factories.config import AsyncQueueConfig
from docpipe.exceptions.docpipe_exceptions import DocpipeException

SET_ID = "11111111-1111-4111-8111-111111111111"
BODY = {"query": "Why?", "document_set_id": SET_ID}
RESPONSE = QueryResponse(request_id="r1", status=QueryStatus.SUCCESS, execution_time_ms=3)

SYNC_PATHS = ["/v1/retrieval/search", "/v1/retrieval/advanced/search"]
SUBMIT_PATHS = ["/v2/retrieval/search", "/v2/retrieval/advanced/search"]
POLL_PATHS = [f"/v2/retrieval/search/result/{SET_ID}", f"/v2/retrieval/advanced/search/result/{SET_ID}"]
AGENT_PATH = "/v2/retrieval/agent/search"
AGENT_ROUTES = [
    ("POST", AGENT_PATH),
    ("GET", f"{AGENT_PATH}/result/{SET_ID}"),
    ("GET", f"{AGENT_PATH}/result/{SET_ID}/steps/0"),
]
PROTECTED_ROUTES = [
    *(("POST", path) for path in SYNC_PATHS + SUBMIT_PATHS),
    *(("GET", path) for path in POLL_PATHS),
    *AGENT_ROUTES,
]


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The real application on one event loop, without the resources that startup opens."""
    monkeypatch.setattr(api_main.app.router, "lifespan_context", lambda _: nullcontext())
    monkeypatch.setattr(api_main.app.state, "retrieval", None, raising=False)
    with TestClient(api_main.app, raise_server_exceptions=False) as test_client:
        yield test_client
    api_main.app.dependency_overrides.clear()


@pytest.fixture
def search(client: TestClient) -> AsyncMock:
    """Enable retrieval with a stubbed search."""
    return _enable()


def _enable(**queue_options: Any) -> AsyncMock:
    stub = AsyncMock(return_value=RESPONSE)
    api_main.app.state.retrieval = SimpleNamespace(
        search=SimpleNamespace(search=stub, ask_agent=stub, has_agent=True),
        jobs=SearchJobQueue(config=AsyncQueueConfig(**queue_options)),
    )
    return stub


def _login(username: str) -> None:
    user = User(username=username, roles=[Role.VIEWER])
    api_main.app.dependency_overrides[get_current_user] = lambda: user


def _submit(client: TestClient) -> str:
    response = client.post(SUBMIT_PATHS[0], json=BODY)
    assert response.status_code == 202
    return response.json()["query_id"]


def _poll_until_finished(client: TestClient, query_id: str, *, path: str = SUBMIT_PATHS[0]) -> Any:
    deadline = time.monotonic() + 5
    while (response := client.get(f"{path}/result/{query_id}")).status_code == 202:
        assert time.monotonic() < deadline, "the search did not finish"
        time.sleep(0.01)
    return response


def _error_code(response: Any) -> str:
    return response.json()["errors"][0]["code"]


@pytest.mark.parametrize("path", SYNC_PATHS)
def test_viewer_searches_as_themselves(client: TestClient, search: AsyncMock, auth_enabled: None, path: str) -> None:
    _login("alice")

    response = client.post(path, json=BODY)

    assert response.status_code == 200
    assert response.json()["request_id"] == "r1"
    search.assert_awaited_once_with(request=QueryRequest(query="Why?", document_set_id=SET_ID), caller="alice")


def test_local_principal_is_the_caller_without_authentication(client: TestClient, search: AsyncMock) -> None:
    assert client.post(SYNC_PATHS[0], json=BODY).status_code == 200
    assert search.await_args is not None
    assert search.await_args.kwargs["caller"] == LOCAL_PRINCIPAL_USERNAME


@pytest.mark.parametrize("path", [*SYNC_PATHS, *SUBMIT_PATHS, AGENT_PATH])
def test_invalid_request_is_not_searched_or_logged(
    client: TestClient, search: AsyncMock, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    caplog.set_level(logging.DEBUG)

    response = client.post(path, json={"query": "my secret question"})

    assert response.status_code == 400
    assert "secret question" not in response.text + caplog.text
    search.assert_not_called()


@pytest.mark.parametrize(("method", "path"), AGENT_ROUTES)
def test_disabled_agent_leaves_the_search_alone(client: TestClient, search: AsyncMock, method: str, path: str) -> None:
    api_main.app.state.retrieval.search.has_agent = False

    response = client.request(method, path, json=BODY if method == "POST" else None)

    assert (response.status_code, _error_code(response)) == (501, "retrieval_agent_disabled")
    search.assert_not_called()
    assert client.post(SYNC_PATHS[0], json=BODY).status_code == 200


def test_agent_shows_its_steps_to_the_owner_while_it_works(
    client: TestClient, search: AsyncMock, auth_enabled: None
) -> None:
    may_finish = asyncio.Event()

    async def _work(*, steps: list[AgentStep], **_: Any) -> QueryResponse:
        steps.append(AgentStep(action=AgentAction.SEARCH_TEXT))
        steps[0].finish(result_count=12, document_count=5)
        steps.append(AgentStep(action=AgentAction.QUERY_TABLES))
        await may_finish.wait()
        return replace(RESPONSE, additional_info=AdditionalInfo(agent_steps=steps))

    search.side_effect = _work
    _login("alice")

    submitted = client.post(AGENT_PATH, json=BODY)
    query_id = submitted.json()["query_id"]
    pending = client.get(f"{AGENT_PATH}/result/{query_id}")
    _login("bob")
    foreign = client.get(f"{AGENT_PATH}/result/{query_id}")
    _login("alice")
    assert client.portal is not None
    client.portal.call(may_finish.set)
    finished = _poll_until_finished(client, query_id, path=AGENT_PATH)

    assert (submitted.status_code, submitted.json()) == (202, {"query_id": query_id, "status": "pending"})
    assert pending.status_code == 202
    assert [(step["action"], step["status"], step["result_count"]) for step in pending.json()["agent_trace"]] == [
        ("search_text", "done", 12),
        ("query_tables", "running", None),
    ]
    assert foreign.status_code == 404
    assert len(finished.json()["additional_info"]["agent_trace"]) == 2
    assert search.await_args is not None
    assert search.await_args.kwargs["caller"] == "alice"


def test_result_of_a_step_is_for_the_owner_during_and_after_the_run(
    client: TestClient, search: AsyncMock, auth_enabled: None
) -> None:
    may_finish = asyncio.Event()
    hit = Hit(document_id="d1", document_name="inv_1.pdf", text="Total 14.5", score=0.9)
    found = ResultItem(document_set_id=SET_ID, data=[hit], correlatable=True)

    async def _work(*, steps: list[AgentStep], **_: Any) -> QueryResponse:
        steps.append(AgentStep(action=AgentAction.SEARCH_TEXT, results=[found]))
        steps.append(AgentStep(action=AgentAction.QUERY_TABLES))
        await may_finish.wait()
        return replace(RESPONSE, additional_info=AdditionalInfo(agent_steps=steps))

    search.side_effect = _work
    _login("alice")
    query_id = client.post(AGENT_PATH, json=BODY).json()["query_id"]
    path = f"{AGENT_PATH}/result/{query_id}/steps"

    during = client.get(f"{path}/0")
    running = client.get(f"{path}/1")
    missing = client.get(f"{path}/2")
    negative = client.get(f"{path}/-1")
    trace = client.get(f"{AGENT_PATH}/result/{query_id}").json()["agent_trace"]
    _login("bob")
    foreign = client.get(f"{path}/0")
    _login("alice")
    assert client.portal is not None
    client.portal.call(may_finish.set)
    _poll_until_finished(client, query_id, path=AGENT_PATH)

    assert during.status_code == 200
    assert [passage["text"] for passage in during.json()["results"][0]["data"]] == ["Total 14.5"]
    assert client.get(f"{path}/0").json() == during.json()
    assert running.json() == {"results": []}
    assert [response.status_code for response in (missing, foreign, negative)] == [404, 404, 400]
    assert "results" not in trace[0]


def test_unknown_target(client: TestClient, search: AsyncMock) -> None:
    search.side_effect = DocpipeException("Document set not found", status_code=404)

    assert client.post(SYNC_PATHS[0], json=BODY).status_code == 404


@pytest.mark.parametrize(
    "error", [ValueError("bad host db.internal"), DocpipeException("db.internal is down", status_code=503)]
)
def test_unexpected_error_is_generic(
    client: TestClient, search: AsyncMock, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    search.side_effect = error

    response = client.post(SYNC_PATHS[0], json=BODY)

    assert response.status_code == 500
    assert "db.internal" not in response.text + caplog.text


def test_response_that_cannot_be_converted_is_generic(client: TestClient, search: AsyncMock) -> None:
    search.return_value = replace(RESPONSE, generated_text=["my secret answer"])  # type: ignore[arg-type]

    response = client.post(SYNC_PATHS[0], json=BODY)

    assert response.status_code == 500
    assert "secret answer" not in response.text


@pytest.mark.parametrize(("method", "path"), PROTECTED_ROUTES)
def test_login_is_required(
    client: TestClient, search: AsyncMock, auth_enabled: None, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "a1b2c3d4" * 8)  # pragma: allowlist secret

    assert client.request(method, path, json=BODY if method == "POST" else None).status_code == 401
    search.assert_not_called()


@pytest.mark.parametrize(("method", "path"), PROTECTED_ROUTES)
def test_disabled_retrieval(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json=BODY if method == "POST" else None)

    assert response.status_code == 503
    assert _error_code(response) == "retrieval_disabled"


@pytest.mark.parametrize(("submit_path", "poll_path"), zip(SUBMIT_PATHS, POLL_PATHS, strict=True))
def test_submit_and_poll(client: TestClient, search: AsyncMock, submit_path: str, poll_path: str) -> None:
    may_finish = asyncio.Event()

    async def slow_search(**_: Any) -> QueryResponse:
        await may_finish.wait()
        return RESPONSE

    search.side_effect = slow_search

    submitted = client.post(submit_path, json=BODY)
    query_id = submitted.json()["query_id"]
    pending = client.get(poll_path.replace(SET_ID, query_id))
    assert client.portal is not None
    client.portal.call(may_finish.set)
    finished = _poll_until_finished(client, query_id)

    assert submitted.status_code == 202
    assert uuid.UUID(query_id)
    assert pending.status_code == 202
    assert pending.json() == submitted.json() == {"query_id": query_id, "status": "pending"}
    assert finished.status_code == 200
    assert finished.json()["request_id"] == "r1"


def test_failed_background_search_is_generic(
    client: TestClient, search: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    search.side_effect = RuntimeError("no route to db.internal")

    response = _poll_until_finished(client, _submit(client))

    assert response.status_code == 500
    assert "db.internal" not in response.text + caplog.text


def test_unknown_search(client: TestClient, search: AsyncMock) -> None:
    response = client.get(POLL_PATHS[0])

    assert response.status_code == 404
    assert _error_code(response) == "query_not_found"


def test_search_of_another_user_looks_unknown(client: TestClient, search: AsyncMock, auth_enabled: None) -> None:
    _login("alice")
    query_id = _submit(client)
    _login("bob")

    assert client.get(f"/v2/retrieval/search/result/{query_id}").status_code == 404


def test_expired_search(client: TestClient, search: AsyncMock) -> None:
    query_id = _submit(client)
    assert _poll_until_finished(client, query_id).status_code == 200

    assert client.portal is not None
    client.portal.call(api_main.app.state.retrieval.jobs._forget, query_id)

    assert client.get(f"/v2/retrieval/search/result/{query_id}").status_code == 404


def test_full_queue(client: TestClient) -> None:
    search = _enable(max_depth=1)

    async def endless_search(**_: Any) -> None:
        await asyncio.Event().wait()

    search.side_effect = endless_search
    _submit(client)

    response = client.post(SUBMIT_PATHS[0], json=BODY)

    assert response.status_code == 503
    assert _error_code(response) == "retrieval_queue_full"
    assert search.call_count == 1


def test_probes_need_no_login(client: TestClient, auth_enabled: None) -> None:
    assert client.get("/v2/retrieval/healthz").json() == {"status": "ok"}
    assert client.get("/v2/retrieval/readyz").status_code == 503

    _enable()

    assert client.get("/v2/retrieval/healthz").status_code == 200
    assert client.get("/v2/retrieval/readyz").status_code == 200


def test_proxy_and_ui_do_not_take_the_routes(client: TestClient, search: AsyncMock) -> None:
    api_main.app.state.bff_client = AsyncMock()
    try:
        response = client.post(SYNC_PATHS[0], json=BODY)
        api_main.app.state.bff_client.request.assert_not_called()
    finally:
        api_main.app.state.bff_client = None

    assert response.json()["request_id"] == "r1"
    assert client.get(SYNC_PATHS[0]).status_code == 405


class TestLifespan:
    """Startup builds the services, shutdown stops the searches."""

    @pytest.fixture(autouse=True)
    def _no_platform(self, mocker: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        mocker.patch.object(api_main, "_initialize_platform_services")
        mocker.patch.object(api_main, "_register_custom_operators_path")
        mocker.patch.object(api_main, "_start_bff", return_value=(None, ""))
        mocker.patch.object(api_main.EventStreamingFactory, "create_kafka_listener", return_value=None)
        monkeypatch.delenv("BFF_URL", raising=False)

    def test_services_live_as_long_as_the_server(self, mocker: Any) -> None:
        services = SimpleNamespace(jobs=SimpleNamespace(shutdown=AsyncMock()))
        mocker.patch.object(api_main, "create_retrieval_services", return_value=services)
        app = FastAPI(lifespan=api_main.lifespan)

        with TestClient(app):
            assert app.state.retrieval is services
            services.jobs.shutdown.assert_not_awaited()

        services.jobs.shutdown.assert_awaited_once_with()

    def test_server_starts_without_retrieval(self, mocker: Any) -> None:
        mocker.patch.object(api_main, "create_retrieval_services", return_value=None)
        app = FastAPI(lifespan=api_main.lifespan)

        with TestClient(app):
            assert app.state.retrieval is None


def test_resolver_is_wired_to_the_shared_repositories(mocker: Any) -> None:
    document_sets = mocker.patch.object(dependencies, "get_document_set_repository").return_value
    mocker.patch.object(dependencies, "get_document_set_data_store")
    mocker.patch.object(dependencies, "get_document_set_attachment_repository")
    libraries = mocker.patch.object(dependencies, "get_document_library_repository").return_value
    document_sets.find_by_id.return_value = None
    libraries.find_by_id.return_value = None

    resolver = dependencies._build_derivative_resolver()

    with pytest.raises(DocpipeException, match=SET_ID) as unknown_set:
        resolver.get_for_document_set(document_set_id=SET_ID)
    with pytest.raises(DocpipeException, match=SET_ID) as unknown_library:
        resolver.list_for_library(library_id=SET_ID)
    assert (unknown_set.value.status_code, unknown_library.value.status_code) == (404, 404)
    document_sets.find_by_id.assert_called_once()
    libraries.find_by_id.assert_called_once()


def test_probes_stay_out_of_the_request_log(
    client: TestClient, search: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    client.get("/v2/retrieval/healthz")
    client.get("/v2/retrieval/readyz")
    client.post(SYNC_PATHS[0], json=BODY)

    logged = [record.getMessage() for record in caplog.records if record.name == api_logging_middleware.__name__]
    assert len(logged) == 2
    assert logged[0] == "Request: POST /v1/retrieval/search"
    assert logged[1].startswith("Response: 200 POST /v1/retrieval/search [Duration: ")
