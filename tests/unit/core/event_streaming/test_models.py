# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for event streaming domain models and reserved routing keys."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from docpipe.core.event_streaming.mapping_service import EventMappingService
from docpipe.core.event_streaming.models import (
    DLQ_UNPARSEABLE_ROUTING_KEY,
    InputEvent,
    InputEventOperation,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException


def test_input_event_accepts_dotted_routing_keys() -> None:
    """InputEvent accepts dotted, hyphenated, and alphanumeric routing keys."""
    event = InputEvent(
        event_id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        event_timestamp=datetime.now(UTC),
        routing_key="invoices.eu.tax_2026",
        operation=InputEventOperation.CREATE,
        file_reference="/docs/inv.pdf",
    )
    assert event.routing_key == "invoices.eu.tax_2026"


def test_input_event_rejects_invalid_routing_keys() -> None:
    """InputEvent rejects routing keys with spaces, consecutive dots, or invalid characters."""
    base = {
        "event_id": "550e8400-e29b-41d4-a716-446655440000",
        "event_timestamp": "2026-10-12T12:00:00Z",
        "operation": "create",
        "file_reference": "/docs/inv.pdf",
    }
    with pytest.raises(ValidationError):
        InputEvent.model_validate({**base, "routing_key": "invoices..tax"})

    with pytest.raises(ValidationError):
        InputEvent.model_validate({**base, "routing_key": "invoices tax"})

    with pytest.raises(ValidationError):
        InputEvent.model_validate({**base, "routing_key": ".invoices"})


def test_input_event_operations_include_delete() -> None:
    """InputEvent supports create, update, and delete operations."""
    for op in ("create", "update", "delete"):
        event = InputEvent(
            event_id=UUID("550e8400-e29b-41d4-a716-446655440000"),
            event_timestamp=datetime.now(UTC),
            routing_key="invoices",
            operation=InputEventOperation(op),
            file_reference="/docs/inv.pdf",
        )
        assert event.operation.value == op

    with pytest.raises(ValueError):
        InputEventOperation("purge")


def test_mapping_service_rejects_reserved_dlq_unparseable_key() -> None:
    """EventMappingService rejects creation, resolution, update, and deletion of __dlq_unparseable__."""
    storage_mock = pytest.importorskip("unittest.mock").MagicMock()
    service = EventMappingService(storage=storage_mock)

    with pytest.raises(DocpipeException) as exc_info:
        service.create_mapping(key=DLQ_UNPARSEABLE_ROUTING_KEY, flow_id="flow-1")
    assert exc_info.value.status_code == 400

    with pytest.raises(DocpipeException) as exc_info:
        service.create_mapping(key="__DLQ_UNPARSEABLE__", flow_id="flow-1")
    assert exc_info.value.status_code == 400

    with pytest.raises(DocpipeException) as exc_info:
        service.get_mapping(key=DLQ_UNPARSEABLE_ROUTING_KEY)
    assert exc_info.value.status_code == 404

    with pytest.raises(DocpipeException) as exc_info:
        service.update_mapping(key=DLQ_UNPARSEABLE_ROUTING_KEY, flow_id="flow-2")
    assert exc_info.value.status_code == 400

    with pytest.raises(DocpipeException) as exc_info:
        service.delete_mapping(key=DLQ_UNPARSEABLE_ROUTING_KEY)
    assert exc_info.value.status_code == 404
