# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Data card DTO and mapper tests."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from docpipe.api.dto.data_card_dto import DataCardResponse, DataCardUpdateRequest
from docpipe.api.dto.error_dto import ErrorDetail
from docpipe.api.dto.mappers.data_card_mapper import DataCardMapper
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.exceptions.docpipe_exceptions import DataCardAclLoweringException

_FIXTURE = Path(__file__).parents[2] / "core" / "assets" / "document_sets" / "fixtures" / "enterprise_data_card.json"


class TestDataCardUpdateRequest:
    def test_valid_body_keeps_only_the_keys_sent(self):
        request = DataCardUpdateRequest.model_validate({"purpose": "Support", "summary": None})

        assert request.model_dump(exclude_unset=True) == {"purpose": "Support", "summary": None}

    def test_empty_body_sends_nothing(self):
        assert DataCardUpdateRequest.model_validate({}).model_dump(exclude_unset=True) == {}

    def test_curator_keeps_only_the_keys_sent(self):
        request = DataCardUpdateRequest.model_validate({"curator": {"id": "jane"}})

        assert request.model_dump(exclude_unset=True) == {"curator": {"id": "jane"}}

    @pytest.mark.parametrize("field", ["purpose", "summary", "collection_criteria"])
    def test_text_limit_is_10000(self, field):
        DataCardUpdateRequest.model_validate({field: "x" * 10000})
        with pytest.raises(ValidationError):
            DataCardUpdateRequest.model_validate({field: "x" * 10001})

    def test_language_limit_is_64(self):
        DataCardUpdateRequest.model_validate({"language": "x" * 64})
        with pytest.raises(ValidationError):
            DataCardUpdateRequest.model_validate({"language": "x" * 65})

    @pytest.mark.parametrize("key", ["id", "type"])
    def test_curator_limit_is_256(self, key):
        DataCardUpdateRequest.model_validate({"curator": {key: "x" * 256}})
        with pytest.raises(ValidationError):
            DataCardUpdateRequest.model_validate({"curator": {key: "x" * 257}})

    @pytest.mark.parametrize("body", [{"flows": []}, {"unknown": "x"}, {"curator": {"email": "a@b.c"}}])
    def test_flows_and_unknown_fields_are_refused(self, body):
        with pytest.raises(ValidationError):
            DataCardUpdateRequest.model_validate(body)

    @pytest.mark.parametrize("value", [None, "yes", 1.5, [], {}])
    def test_acl_flag_accepts_a_boolean_only(self, value):
        with pytest.raises(ValidationError):
            DataCardUpdateRequest.model_validate({"propagate_source_acls": value})

    @pytest.mark.parametrize("value", [True, False])
    def test_acl_flag_boolean_is_kept(self, value):
        request = DataCardUpdateRequest.model_validate({"propagate_source_acls": value})

        assert request.model_dump(exclude_unset=True) == {"propagate_source_acls": value}

    @pytest.mark.parametrize("value", [1, 0, "true", "false"])
    def test_acl_flag_refuses_truthy_and_falsy_non_booleans(self, value):
        with pytest.raises(ValidationError):
            DataCardUpdateRequest.model_validate({"propagate_source_acls": value})

    def test_acl_flag_schema_is_a_plain_boolean_with_no_default(self):
        schema = DataCardUpdateRequest.model_json_schema()

        assert schema["properties"]["propagate_source_acls"]["type"] == "boolean"
        assert "default" not in schema["properties"]["propagate_source_acls"]
        assert "propagate_source_acls" not in schema.get("required", [])


class TestDataCardMapper:
    @staticmethod
    def _enterprise_card() -> DataCard:
        return DataCard.from_dict(data=json.loads(_FIXTURE.read_text()))

    def test_empty_card_maps_to_empty_response(self):
        response = DataCardMapper.to_response(card=DataCard(), flow_names={})

        assert response.flows == []
        assert response.purpose is None
        assert response.propagate_source_acls is None

    def test_every_stored_field_is_in_the_response(self):
        card = self._enterprise_card()

        response = DataCardMapper.to_response(card=card, flow_names={})

        assert response.model_dump() == DataCardResponse.model_validate(card.to_dict()).model_dump()
        assert response.model_dump() == card.to_dict()

    def test_current_name_replaces_the_recorded_one_without_touching_the_card(self):
        card = self._enterprise_card()
        flow_id = card.flows[0].details.id
        recorded = card.flows[0].details.name
        assert flow_id

        response = DataCardMapper.to_response(card=card, flow_names={flow_id: "renamed"})

        assert response.flows[0].details.name == "renamed"
        assert card.flows[0].details.name == recorded

    def test_flow_without_a_current_name_keeps_the_recorded_one(self):
        card = self._enterprise_card()

        response = DataCardMapper.to_response(card=card, flow_names={"other": "x"})

        assert response.flows[0].details.name == card.flows[0].details.name


def test_acl_lowering_error_code_is_a_valid_api_error_code():
    """The 409 body must be buildable, or the handler falls back to a 400."""
    exc = DataCardAclLoweringException()

    detail = ErrorDetail(code=str(exc.error_code.value), message=str(exc))  # type: ignore[arg-type, union-attr]

    assert detail.code == "document_set_constraint_violation"
