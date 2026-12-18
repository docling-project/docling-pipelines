# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.7: routing keys."""

import pytest

from slack_kafka_contracts import OPERATIONS, ROUTING_KEY_DELETE, ROUTING_KEY_INGEST, routing_key_for_operation


def test_constants() -> None:
    assert ROUTING_KEY_INGEST == "slack.ingest"
    assert ROUTING_KEY_DELETE == "slack.delete"


@pytest.mark.parametrize(
    ("operation", "expected"),
    [("create", "slack.ingest"), ("update", "slack.ingest"), ("delete", "slack.delete")],
)
def test_operation_maps_to_routing_key(operation: str, expected: str) -> None:
    assert routing_key_for_operation(operation) == expected


def test_only_the_two_routing_keys_are_produced() -> None:
    assert {routing_key_for_operation(operation) for operation in OPERATIONS} == {"slack.ingest", "slack.delete"}


@pytest.mark.parametrize("operation", ["", "slack", "upsert", "Create", "slack.ingest"])
def test_any_other_value_is_rejected(operation: str) -> None:
    with pytest.raises(ValueError, match="unsupported operation"):
        routing_key_for_operation(operation)
