# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for FlowMapper's validation of incomplete Flow domain models."""

import re

import pytest

from docpipe.api.dto.mappers.flow_mapper import FlowMapper
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.exceptions.docpipe_exceptions import FlowInvalidDataException

_MISSING_FIELDS_MESSAGE = "Flow domain model has missing required fields (flow_id, created_on, or modified_on)"


def _authoring_flow() -> Flow:
    """Return a complete authoring-format Flow; __post_init__ fills id and timestamps."""
    return Flow(name="Authoring Flow", definition={"flow_name": "Authoring Flow", "flow": [], "global_config": {}})


def _clear(flow: Flow, *, field_name: str) -> Flow:
    """Unset one required attribute after construction, as a partially built domain object would have."""
    setattr(flow, field_name, None)
    return flow


@pytest.mark.parametrize("field_name", ["flow_id", "created_on", "modified_on"])
def test_domain_to_dto_rejects_flow_without_required_field(field_name):
    """domain_to_dto raises FlowInvalidDataException naming the first missing required field."""
    flow = _clear(_authoring_flow(), field_name=field_name)

    with pytest.raises(FlowInvalidDataException, match=re.escape(_MISSING_FIELDS_MESSAGE)) as exc_info:
        FlowMapper.domain_to_dto(domain=flow)

    assert exc_info.value.field_name == field_name


def test_domain_to_authoring_dto_rejects_non_authoring_definition():
    """A definition without flow_name is refused with field_name 'definition'."""
    flow = Flow(name="Elyra Flow", definition={"doc_type": "pipeline", "pipelines": []})

    with pytest.raises(FlowInvalidDataException, match=re.escape("not in authoring format")) as exc_info:
        FlowMapper.domain_to_authoring_dto(domain=flow)

    assert exc_info.value.field_name == "definition"


@pytest.mark.parametrize("field_name", ["flow_id", "created_on", "modified_on"])
def test_domain_to_authoring_dto_rejects_flow_without_required_field(field_name):
    """domain_to_authoring_dto raises FlowInvalidDataException naming the first missing required field."""
    flow = _clear(_authoring_flow(), field_name=field_name)

    with pytest.raises(FlowInvalidDataException, match=re.escape(_MISSING_FIELDS_MESSAGE)) as exc_info:
        FlowMapper.domain_to_authoring_dto(domain=flow)

    assert exc_info.value.field_name == field_name
