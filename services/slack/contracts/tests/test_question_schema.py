# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.2: the closed question-event schema."""

import copy
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from slack_kafka_contracts import CHANNEL_TYPES, QUESTION_SCHEMA_VERSION, load_question_schema

VALID_RECORD: dict[str, Any] = {
    "schema_version": 1,
    "team_id": "T1",
    "channel_id": "C1",
    "channel_type": "channel",
    "user_id": "U1",
    "message_ts": "1700000000.000100",
    "thread_ts": "1700000000.000100",
    "question_text": "How do I reset my password?",
}


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = load_question_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_schema_is_closed_with_eight_required_fields() -> None:
    schema = load_question_schema()
    assert schema["additionalProperties"] is False
    assert sorted(schema["required"]) == sorted(
        [
            "schema_version",
            "team_id",
            "channel_id",
            "channel_type",
            "user_id",
            "message_ts",
            "thread_ts",
            "question_text",
        ]
    )
    assert sorted(schema["properties"]) == sorted(schema["required"])
    assert schema["properties"]["schema_version"]["const"] == QUESTION_SCHEMA_VERSION


def test_channel_type_enum_matches_contract_constants() -> None:
    assert tuple(load_question_schema()["properties"]["channel_type"]["enum"]) == CHANNEL_TYPES


def test_valid_record_validates(validator: Draft202012Validator) -> None:
    assert list(validator.iter_errors(VALID_RECORD)) == []


def test_record_missing_channel_id_is_rejected(validator: Draft202012Validator) -> None:
    record = {key: value for key, value in VALID_RECORD.items() if key != "channel_id"}
    errors = list(validator.iter_errors(record))
    assert any(error.validator == "required" and "channel_id" in error.message for error in errors)


@pytest.mark.parametrize("field", sorted(VALID_RECORD))
def test_every_field_is_required(validator: Draft202012Validator, field: str) -> None:
    record = {key: value for key, value in VALID_RECORD.items() if key != field}
    assert not validator.is_valid(record)


def test_record_with_extra_field_is_rejected(validator: Draft202012Validator) -> None:
    record = {**VALID_RECORD, "surprise": "value"}
    errors = list(validator.iter_errors(record))
    assert any(error.validator == "additionalProperties" for error in errors)


@pytest.mark.parametrize("channel_type", ["", "app_home", "CHANNEL", "private", None])
def test_channel_type_outside_the_four_values_is_rejected(validator: Draft202012Validator, channel_type: Any) -> None:
    assert not validator.is_valid({**VALID_RECORD, "channel_type": channel_type})


@pytest.mark.parametrize("channel_type", list(CHANNEL_TYPES))
def test_each_allowed_channel_type_is_accepted(validator: Draft202012Validator, channel_type: str) -> None:
    channel_id = "D1" if channel_type == "im" else "G1" if channel_type in ("group", "mpim") else "C1"
    assert validator.is_valid({**VALID_RECORD, "channel_type": channel_type, "channel_id": channel_id})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", 2),
        ("schema_version", "1"),
        ("channel_id", "c1"),
        ("channel_id", ""),
        ("message_ts", "1700000000"),
        ("thread_ts", "abc.def"),
        ("question_text", ""),
        ("team_id", ""),
        ("user_id", ""),
    ],
)
def test_invalid_field_values_are_rejected(validator: Draft202012Validator, field: str, value: Any) -> None:
    record = copy.deepcopy(VALID_RECORD)
    record[field] = value
    assert not validator.is_valid(record)


@pytest.mark.parametrize("channel_id", ["C1", "D123", "G456", "X123", "Z99"])
def test_uppercase_channel_id_prefixes_are_accepted(validator: Draft202012Validator, channel_id: str) -> None:
    assert validator.is_valid({**VALID_RECORD, "channel_id": channel_id})


def test_schema_file_is_valid_json_with_pinned_title() -> None:
    assert load_question_schema()["title"] == "SlackQuestionEvent"
