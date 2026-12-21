# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.6: deterministic UUIDv5 event identity."""

from uuid import NAMESPACE_URL, UUID, uuid5

import pytest

from slack_kafka_contracts import (
    REFERENCE_EVENT_ID,
    REFERENCE_EVENT_NAME,
    SLACK_INGEST_NAMESPACE,
    derive_event_id,
    event_name,
)

KWARGS = {"team_id": "T1", "channel_id": "C1", "message_ts": "1700000000.000100"}


def test_namespace_is_pinned() -> None:
    assert UUID("3108deb7-345b-54f6-a26e-75a86c3a533d") == SLACK_INGEST_NAMESPACE
    assert uuid5(NAMESPACE_URL, "urn:docpipe:slack-ingest-event:v1") == SLACK_INGEST_NAMESPACE


def test_name_template() -> None:
    assert event_name(**KWARGS, operation="create") == "T1|C1|1700000000.000100||create"
    assert event_name(**KWARGS, edit_ts="1700000500.000900", operation="update") == (
        "T1|C1|1700000000.000100|1700000500.000900|update"
    )


def test_reference_vector() -> None:
    assert REFERENCE_EVENT_NAME == "T1|C1|1700000000.000100||create"
    assert derive_event_id(**KWARGS, operation="create") == "ab143469-af75-559c-a896-741ca877c519"
    assert UUID(derive_event_id(**KWARGS, operation="create")) == REFERENCE_EVENT_ID


def test_duplicates_yield_one_id() -> None:
    first = derive_event_id(**KWARGS, operation="create")
    assert derive_event_id(**KWARGS, operation="create") == first
    assert len({derive_event_id(**KWARGS, operation="create") for _ in range(5)}) == 1


def test_changed_edit_timestamp_yields_a_different_id() -> None:
    original = derive_event_id(**KWARGS, operation="update")
    first_edit = derive_event_id(**KWARGS, edit_ts="1700000500.000900", operation="update")
    second_edit = derive_event_id(**KWARGS, edit_ts="1700000900.000100", operation="update")
    assert len({original, first_edit, second_edit}) == 3


def test_delete_and_update_of_one_edit_differ() -> None:
    edit = {**KWARGS, "edit_ts": "1700000500.000900"}
    assert derive_event_id(**edit, operation="delete") != derive_event_id(**edit, operation="update")


@pytest.mark.parametrize("field", ["team_id", "channel_id", "message_ts"])
def test_each_identity_part_changes_the_id(field: str) -> None:
    changed = {**KWARGS, field: "OTHER"}
    assert derive_event_id(**changed, operation="create") != derive_event_id(**KWARGS, operation="create")


def test_id_is_a_lowercase_uuid_version_5() -> None:
    value = derive_event_id(**KWARGS, operation="create")
    assert value == value.lower()
    assert UUID(value).version == 5


@pytest.mark.parametrize("operation", ["", "upsert", "CREATE", "slack.ingest"])
def test_unknown_operation_is_rejected(operation: str) -> None:
    with pytest.raises(ValueError, match="operation"):
        derive_event_id(**KWARGS, operation=operation)


@pytest.mark.parametrize("field", ["team_id", "channel_id", "message_ts"])
def test_empty_identity_part_is_rejected(field: str) -> None:
    invalid = {**KWARGS, field: ""}
    with pytest.raises(ValueError, match=field):
        derive_event_id(**invalid, operation="create")


@pytest.mark.parametrize("field", ["team_id", "channel_id", "message_ts", "edit_ts"])
def test_delimiter_in_identity_part_is_rejected(field: str) -> None:
    invalid = {**KWARGS, field: "a|b"}
    with pytest.raises(ValueError, match=field):
        derive_event_id(**invalid, operation="create")
