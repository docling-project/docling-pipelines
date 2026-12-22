# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Route tests for GET and PATCH /document-sets/{id}/data-card.

The routes run over a real DocumentSetService, DataCardService and DuckDB repository in tmp_path. Only the flow
service is a stub, so flow names can be renamed, deleted or made to fail.
"""

import logging
from collections.abc import Generator
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.auth.dependencies import get_current_user, require_session
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.dependencies import get_data_card_service, get_document_set_service, get_flow_service
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes.document_sets import document_sets_router
from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.assets.flows.application.services.flow_service import FlowService
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.exceptions.docpipe_exceptions import DocpipeException, FlowNotFoundException
from docpipe.utils.infrastructure import DocpipeConfigLoader

_UNKNOWN_ID = "550e8400-e29b-41d4-a716-446655440999"
_FLOW_ID = "5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11"
_CARD_DICT: dict[str, Any] = {
    "purpose": "Support knowledge base",
    "summary": "Articles",
    "curator": {"id": "jane.doe", "type": "user"},
    "language": "en",
    "collection_criteria": "Published only",
    "propagate_source_acls": None,
    "flows": [
        {
            "type": "docpipe_flow",
            "details": {
                "id": _FLOW_ID,
                "name": "old-name",
                "jobs": [
                    {
                        "id": "job-1",
                        "documents": {"input_count": 3, "processed_count": 3},
                        "runs": [
                            {
                                "id": "run-1",
                                "executed_at": "2026-04-01T11:00:00Z",
                                "duration": 5,
                                "operators": [{"type": "ingest_source", "node_id": "n1", "name": "Ingest"}],
                            }
                        ],
                    }
                ],
            },
        }
    ],
}


class _AuditCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


@pytest.fixture(autouse=True)
def _reset_config():
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


@pytest.fixture
def audit_lines() -> Generator[list[str], None, None]:
    capture = _AuditCapture()
    logger = logging.getLogger("docpipe.audit")
    logger.addHandler(capture)
    yield capture.lines
    logger.removeHandler(capture)


@pytest.fixture
def repository(tmp_path):
    return AssetRepositoryFactory.create_repository(
        asset_type=DocumentSet,
        config_override={OperatorConstants.DocumentSet.DATABASE_PATH: str(tmp_path / "sets.duckdb")},
    )


@pytest.fixture
def flow_names() -> dict[str, Any]:
    """Current flow names by ID; a value that is an exception is raised by the lookup."""
    return {_FLOW_ID: "new-name"}


@pytest.fixture
def current_user() -> dict[str, User | None]:
    return {"user": User(username="alice", roles=[Role.EDITOR])}


@pytest.fixture
def client(repository, flow_names, current_user) -> TestClient:
    document_set_service = DocumentSetService(
        metadata_repository=repository, data_store=Mock(), attachment_repository=Mock(get=Mock(return_value=None))
    )
    flow_service = Mock(spec=FlowService)

    def _get_flow(flow_id: str) -> Any:
        value = flow_names.get(flow_id)
        if value is None:
            raise FlowNotFoundException(flow_id)
        if isinstance(value, Exception):
            raise value
        flow = Mock()
        flow.name = value
        return flow

    flow_service.get_flow.side_effect = _get_flow

    app = FastAPI()
    # The same router-level session requirement that api_router adds in production.
    app.include_router(document_sets_router, dependencies=[Depends(require_session)])
    app.add_exception_handler(DocpipeException, docpipe_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)
    app.dependency_overrides[get_document_set_service] = lambda: document_set_service
    app.dependency_overrides[get_data_card_service] = lambda: DataCardService(repository=repository)
    app.dependency_overrides[get_flow_service] = lambda: flow_service

    def _current_user() -> User:
        user = current_user["user"]
        if user is None:
            raise HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
        return user

    app.dependency_overrides[get_current_user] = _current_user
    return TestClient(app, raise_server_exceptions=False)


def _create_set(*, repository, name: str = "Support", card: dict[str, Any] | None = None) -> str:
    document_set = DocumentSet(name=name, storage_backend="duckdb")
    if card is not None:
        document_set.data_card = DataCard.from_dict(data=card)
    saved = repository.save(asset=document_set)
    return str(saved.asset_id)


def _stored_card(*, repository, document_set_id: str) -> dict[str, Any]:
    stored = repository.find_by_id(asset_id=document_set_id)
    assert stored is not None
    return stored.data_card.to_dict() if stored.data_card else DataCard().to_dict()


def _url(document_set_id: str) -> str:
    return f"/document-sets/{document_set_id}/data-card"


class TestGetDataCard:
    def test_card_returned(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.get(_url(document_set_id))

        assert response.status_code == 200
        body = response.json()
        assert body["purpose"] == "Support knowledge base"
        assert body["curator"] == {"id": "jane.doe", "type": "user"}
        assert body["language"] == "en"
        assert body["propagate_source_acls"] is None
        run = body["flows"][0]["details"]["jobs"][0]["runs"][0]
        assert run["id"] == "run-1"
        assert run["operators"][0]["type"] == "ingest_source"

    def test_set_without_a_card_returns_empty_fields(self, client, repository):
        document_set_id = _create_set(repository=repository)

        response = client.get(_url(document_set_id))

        assert response.status_code == 200
        body = response.json()
        assert body["flows"] == []
        for key in ("purpose", "summary", "curator", "language", "collection_criteria", "propagate_source_acls"):
            assert body[key] is None

    def test_unknown_id_is_404(self, client):
        assert client.get(_url(_UNKNOWN_ID)).status_code == 404

    def test_malformed_uuid_is_400(self, client):
        assert client.get("/document-sets/not-a-uuid/data-card").status_code == 400

    def test_renamed_flow_shows_the_new_name_and_storage_keeps_the_old_one(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.get(_url(document_set_id))

        assert response.json()["flows"][0]["details"]["name"] == "new-name"
        stored = _stored_card(repository=repository, document_set_id=document_set_id)
        assert stored["flows"][0]["details"]["name"] == "old-name"

    def test_deleted_flow_shows_the_recorded_name(self, client, repository, flow_names):
        flow_names.clear()
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.get(_url(document_set_id))

        assert response.status_code == 200
        assert response.json()["flows"][0]["details"]["name"] == "old-name"

    def test_failing_flow_lookup_shows_the_recorded_name(self, client, repository, flow_names):
        flow_names[_FLOW_ID] = RuntimeError("repository offline")
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.get(_url(document_set_id))

        assert response.status_code == 200
        assert response.json()["flows"][0]["details"]["name"] == "old-name"

    def test_flow_is_looked_up_once_per_distinct_id(self, client, repository):
        card = {**_CARD_DICT, "flows": [_CARD_DICT["flows"][0], _CARD_DICT["flows"][0]]}
        document_set_id = _create_set(repository=repository, card=card)

        assert client.get(_url(document_set_id)).status_code == 200

        flow_service = client.app.dependency_overrides[get_flow_service]()
        assert flow_service.get_flow.call_count == 1

    def test_failing_flow_lookup_is_attempted_once_per_distinct_id(self, client, repository, flow_names):
        flow_names[_FLOW_ID] = RuntimeError("repository offline")
        card = {**_CARD_DICT, "flows": [_CARD_DICT["flows"][0], _CARD_DICT["flows"][0]]}
        document_set_id = _create_set(repository=repository, card=card)

        response = client.get(_url(document_set_id))

        assert response.status_code == 200
        assert [flow["details"]["name"] for flow in response.json()["flows"]] == ["old-name", "old-name"]
        flow_service = client.app.dependency_overrides[get_flow_service]()
        assert flow_service.get_flow.call_count == 1

    def test_document_set_response_has_no_data_card_key(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.get(f"/document-sets/{document_set_id}")

        assert response.status_code == 200
        assert "data_card" not in response.json()


class TestPatchDataCard:
    def test_updates_only_supplied_fields(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.patch(_url(document_set_id), json={"purpose": "New purpose"})

        assert response.status_code == 200
        body = response.json()
        assert body["purpose"] == "New purpose"
        assert body["summary"] == "Articles"
        assert body["curator"] == {"id": "jane.doe", "type": "user"}
        assert body["flows"][0]["details"]["jobs"][0]["runs"][0]["id"] == "run-1"
        assert body["flows"][0]["details"]["name"] == "new-name"
        stored = _stored_card(repository=repository, document_set_id=document_set_id)
        assert stored["purpose"] == "New purpose"
        assert stored["flows"][0]["details"]["name"] == "old-name"

    @pytest.mark.parametrize("field", ["purpose", "summary", "curator", "language", "collection_criteria"])
    def test_explicit_null_clears_a_descriptive_field(self, client, repository, field):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        response = client.patch(_url(document_set_id), json={field: None})

        assert response.status_code == 200
        body = response.json()
        assert body[field] is None
        assert body["flows"]
        others = {"purpose", "summary", "curator", "language", "collection_criteria"} - {field}
        assert all(body[key] is not None for key in others)

    def test_curator_is_set(self, client, repository):
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"curator": {"id": "ops-team", "type": "group"}})

        assert response.status_code == 200
        assert response.json()["curator"] == {"id": "ops-team", "type": "group"}

    def test_set_without_a_card_gets_one(self, client, repository):
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"purpose": "First"})

        assert response.status_code == 200
        assert response.json()["purpose"] == "First"
        assert response.json()["flows"] == []

    def test_unknown_id_is_404(self, client):
        assert client.patch(_url(_UNKNOWN_ID), json={"purpose": "x"}).status_code == 404

    def test_malformed_uuid_is_400(self, client):
        assert client.patch("/document-sets/not-a-uuid/data-card", json={"purpose": "x"}).status_code == 400

    @pytest.mark.parametrize("body", [{"flows": []}, {"purpose": "x", "flows": [{"type": "x"}]}, {"unknown": 1}])
    def test_flows_and_unknown_fields_are_400_and_change_nothing(self, client, repository, body):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)
        before = _stored_card(repository=repository, document_set_id=document_set_id)

        response = client.patch(_url(document_set_id), json=body)

        assert response.status_code == 400
        assert _stored_card(repository=repository, document_set_id=document_set_id) == before

    def test_unknown_curator_field_is_400(self, client, repository):
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"curator": {"id": "a", "email": "a@b.c"}})

        assert response.status_code == 400

    @pytest.mark.parametrize(
        "body",
        [
            {"purpose": "x" * 10001},
            {"summary": "x" * 10001},
            {"collection_criteria": "x" * 10001},
            {"language": "x" * 65},
            {"curator": {"id": "x" * 257}},
            {"curator": {"type": "x" * 257}},
        ],
    )
    def test_overlong_values_are_400_and_change_nothing(self, client, repository, body):
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)
        before = _stored_card(repository=repository, document_set_id=document_set_id)

        response = client.patch(_url(document_set_id), json=body)

        assert response.status_code == 400
        assert _stored_card(repository=repository, document_set_id=document_set_id) == before

    def test_values_at_the_limit_are_accepted(self, client, repository):
        document_set_id = _create_set(repository=repository)

        response = client.patch(
            _url(document_set_id), json={"purpose": "x" * 10000, "language": "x" * 64, "curator": {"id": "y" * 256}}
        )

        assert response.status_code == 200


class TestAclFlag:
    @staticmethod
    def _flag(*, value: bool | None) -> dict[str, Any]:
        return {**_CARD_DICT, "propagate_source_acls": value}

    def test_false_from_null_is_accepted(self, client, repository):
        document_set_id = _create_set(repository=repository, card=self._flag(value=None))

        response = client.patch(_url(document_set_id), json={"propagate_source_acls": False})

        assert response.status_code == 200
        assert response.json()["propagate_source_acls"] is False

    def test_true_from_false_is_accepted(self, client, repository):
        document_set_id = _create_set(repository=repository, card=self._flag(value=False))

        response = client.patch(_url(document_set_id), json={"propagate_source_acls": True})

        assert response.status_code == 200
        assert response.json()["propagate_source_acls"] is True

    def test_lowering_true_to_false_is_409_and_unchanged(self, client, repository):
        document_set_id = _create_set(repository=repository, card=self._flag(value=True))

        response = client.patch(_url(document_set_id), json={"propagate_source_acls": False})

        assert response.status_code == 409
        assert response.json()["errors"][0]["code"] == "document_set_constraint_violation"
        stored = _stored_card(repository=repository, document_set_id=document_set_id)
        assert stored["propagate_source_acls"] is True

    @pytest.mark.parametrize("stored", [None, False, True])
    def test_null_is_400_and_unchanged(self, client, repository, stored):
        document_set_id = _create_set(repository=repository, card=self._flag(value=stored))

        response = client.patch(_url(document_set_id), json={"propagate_source_acls": None})

        assert response.status_code == 400
        assert _stored_card(repository=repository, document_set_id=document_set_id)["propagate_source_acls"] is stored

    def test_non_boolean_is_400(self, client, repository):
        document_set_id = _create_set(repository=repository)

        assert client.patch(_url(document_set_id), json={"propagate_source_acls": "maybe"}).status_code == 400

    @pytest.mark.parametrize("value", [1, 0, "true", "false", "1"])
    def test_truthy_and_falsy_non_booleans_are_400_and_unchanged(self, client, repository, value):
        document_set_id = _create_set(repository=repository, card=self._flag(value=False))

        response = client.patch(_url(document_set_id), json={"propagate_source_acls": value})

        assert response.status_code == 400
        assert _stored_card(repository=repository, document_set_id=document_set_id)["propagate_source_acls"] is False

    def test_openapi_schema_is_a_plain_non_required_boolean_without_a_default(self, client):
        schema = client.app.openapi()["components"]["schemas"]["DataCardUpdateRequest"]
        flag = schema["properties"]["propagate_source_acls"]

        assert flag["type"] == "boolean"
        assert "default" not in flag
        assert "propagate_source_acls" not in schema.get("required", [])

    def test_openapi_bounds_language_and_curator_strings(self, client):
        schemas = client.app.openapi()["components"]["schemas"]
        language = schemas["DataCardUpdateRequest"]["properties"]["language"]
        curator = schemas["DataCardCuratorRequest"]["properties"]

        for string_schema in [
            next(option for option in language["anyOf"] if option.get("type") == "string"),
            *(next(o for o in curator[name]["anyOf"] if o.get("type") == "string") for name in ("id", "type")),
        ]:
            assert {"minLength", "maxLength", "pattern"} <= set(string_schema)


@pytest.mark.usefixtures("auth_enabled")
class TestAudit:
    def test_successful_patch_is_audited_without_field_values(self, client, repository, audit_lines):
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"purpose": "confidential note"})

        assert response.status_code == 200
        lines = [line for line in audit_lines if "document_set.data_card.update" in line]
        assert len(lines) == 1
        assert "user=alice" in lines[0]
        assert f"target={document_set_id}" in lines[0]
        assert "outcome=success" in lines[0]
        assert "confidential note" not in "\n".join(audit_lines)

    def test_unknown_id_is_audited_as_failed_404(self, client, audit_lines):
        response = client.patch(_url(_UNKNOWN_ID), json={"purpose": "confidential note"})

        assert response.status_code == 404
        lines = [line for line in audit_lines if "document_set.data_card.update" in line]
        assert len(lines) == 1
        assert "outcome=failed" in lines[0]
        assert "status=404" in lines[0]
        assert "confidential note" not in "\n".join(audit_lines)

    def test_acl_conflict_is_audited_as_failed_409_without_values(self, client, repository, audit_lines):
        document_set_id = _create_set(
            repository=repository, card={**_CARD_DICT, "purpose": "confidential note", "propagate_source_acls": True}
        )

        response = client.patch(_url(document_set_id), json={"propagate_source_acls": False})

        assert response.status_code == 409
        lines = [line for line in audit_lines if "document_set.data_card.update" in line]
        assert len(lines) == 1
        assert "outcome=failed" in lines[0]
        assert "status=409" in lines[0]
        assert "confidential note" not in "\n".join(audit_lines)

    def test_request_that_fails_dto_validation_is_not_audited(self, client, repository, audit_lines):
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"flows": []})

        assert response.status_code == 400
        assert not [line for line in audit_lines if "document_set.data_card.update" in line]

    def test_get_is_not_audited(self, client, repository, audit_lines):
        document_set_id = _create_set(repository=repository)

        client.get(_url(document_set_id))

        assert not [line for line in audit_lines if "data_card" in line]


@pytest.mark.usefixtures("auth_enabled")
class TestRoles:
    def test_viewer_reads(self, client, repository, current_user):
        current_user["user"] = User(username="vera", roles=[Role.VIEWER])
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)

        assert client.get(_url(document_set_id)).status_code == 200

    def test_denied_viewer_is_not_audited_by_the_service(self, client, repository, current_user, audit_lines):
        current_user["user"] = User(username="vera", roles=[Role.VIEWER])
        document_set_id = _create_set(repository=repository)

        assert client.patch(_url(document_set_id), json={"purpose": "Changed"}).status_code == 403
        assert not [line for line in audit_lines if "document_set.data_card.update" in line]

    def test_viewer_cannot_patch(self, client, repository, current_user):
        current_user["user"] = User(username="vera", roles=[Role.VIEWER])
        document_set_id = _create_set(repository=repository, card=_CARD_DICT)
        before = _stored_card(repository=repository, document_set_id=document_set_id)

        response = client.patch(_url(document_set_id), json={"purpose": "Changed"})

        assert response.status_code == 403
        assert _stored_card(repository=repository, document_set_id=document_set_id) == before

    def test_editor_patches(self, client, repository, current_user):
        current_user["user"] = User(username="eve", roles=[Role.EDITOR])
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"purpose": "Support knowledge base"})

        assert response.status_code == 200
        assert response.json()["purpose"] == "Support knowledge base"

    def test_no_session_is_401_for_both_routes(self, client, repository, current_user):
        current_user["user"] = None
        document_set_id = _create_set(repository=repository)

        assert client.get(_url(document_set_id)).status_code == 401
        assert client.patch(_url(document_set_id), json={"purpose": "x"}).status_code == 401


class TestAuthDisabled:
    def test_patch_works_without_a_session_and_is_audited_without_a_user(self, client, repository, audit_lines):
        document_set_id = _create_set(repository=repository)

        response = client.patch(_url(document_set_id), json={"purpose": "Open deployment"})

        assert response.status_code == 200
        lines = [line for line in audit_lines if "document_set.data_card.update" in line]
        assert len(lines) == 1
        assert "outcome=success" in lines[0]
