# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tasks 1.3 and 1.5: raw-record keys and derived keys."""

from typing import Any

import pytest

from slack_kafka_contracts import derive_event_id, derived_record_key, raw_record_key, resolve_team_id

from .conftest import make_envelope


def test_message_uses_event_ts_without_thread(message_event: dict[str, Any]) -> None:
    assert raw_record_key(make_envelope(message_event)) == "T1:C1:1700000000.000100"


def test_message_in_thread_uses_thread_ts(message_event: dict[str, Any]) -> None:
    event = {**message_event, "thread_ts": "1699999999.000001"}
    assert raw_record_key(make_envelope(event)) == "T1:C1:1699999999.000001"


def test_file_share_uses_thread_ts_then_ts(message_event: dict[str, Any]) -> None:
    plain = {**message_event, "subtype": "file_share"}
    threaded = {**plain, "thread_ts": "1699999999.000001"}
    assert raw_record_key(make_envelope(plain)) == "T1:C1:1700000000.000100"
    assert raw_record_key(make_envelope(threaded)) == "T1:C1:1699999999.000001"


def test_thread_broadcast_uses_thread_ts(message_event: dict[str, Any]) -> None:
    event = {**message_event, "subtype": "thread_broadcast", "thread_ts": "1699999999.000001"}
    assert raw_record_key(make_envelope(event)) == "T1:C1:1699999999.000001"


def test_app_mention_is_keyed_like_its_message(message_event: dict[str, Any]) -> None:
    mention = {**message_event, "type": "app_mention", "thread_ts": "1699999999.000001"}
    thread_message = {**message_event, "thread_ts": "1699999999.000001"}
    assert raw_record_key(make_envelope(mention)) == raw_record_key(make_envelope(thread_message))


def test_message_changed_uses_nested_message_ts_never_event_ts() -> None:
    event = {
        "type": "message",
        "subtype": "message_changed",
        "channel": "C1",
        "ts": "1700000500.000900",
        "message": {"ts": "1700000000.000100", "text": "edited"},
    }
    assert raw_record_key(make_envelope(event)) == "T1:C1:1700000000.000100"


def test_message_changed_prefers_nested_thread_ts() -> None:
    event = {
        "type": "message",
        "subtype": "message_changed",
        "channel": "C1",
        "ts": "1700000500.000900",
        "message": {"ts": "1700000000.000100", "thread_ts": "1699999999.000001"},
    }
    assert raw_record_key(make_envelope(event)) == "T1:C1:1699999999.000001"


def test_edit_and_original_share_one_raw_key(message_event: dict[str, Any]) -> None:
    edit = {
        "type": "message",
        "subtype": "message_changed",
        "channel": "C1",
        "ts": "1700000500.000900",
        "message": {"ts": message_event["ts"]},
    }
    assert raw_record_key(make_envelope(edit)) == raw_record_key(make_envelope(message_event))


def test_message_changed_without_nested_ts_falls_back_to_system_key() -> None:
    event = {"type": "message", "subtype": "message_changed", "channel": "C1", "ts": "1700000500.000900"}
    assert raw_record_key(make_envelope(event)) == "T1:system"


def test_message_deleted_uses_previous_message_thread_ts() -> None:
    event = {
        "type": "message",
        "subtype": "message_deleted",
        "channel": "C1",
        "ts": "1700000600.000100",
        "deleted_ts": "1700000000.000100",
        "previous_message": {"ts": "1700000000.000100", "thread_ts": "1699999999.000001"},
    }
    assert raw_record_key(make_envelope(event)) == "T1:C1:1699999999.000001"


def test_message_deleted_falls_back_to_deleted_ts() -> None:
    event = {
        "type": "message",
        "subtype": "message_deleted",
        "channel": "C1",
        "ts": "1700000600.000100",
        "deleted_ts": "1700000000.000100",
        "previous_message": {"ts": "1700000000.000100"},
    }
    assert raw_record_key(make_envelope(event)) == "T1:C1:1700000000.000100"


def test_message_deleted_without_previous_message_uses_deleted_ts() -> None:
    event = {
        "type": "message",
        "subtype": "message_deleted",
        "channel": "C1",
        "ts": "1700000600.000100",
        "deleted_ts": "1700000000.000100",
    }
    assert raw_record_key(make_envelope(event)) == "T1:C1:1700000000.000100"


def test_message_deleted_without_thread_or_deleted_ts_falls_back_to_system() -> None:
    event = {"type": "message", "subtype": "message_deleted", "channel": "C1", "ts": "1700000600.000100"}
    assert raw_record_key(make_envelope(event)) == "T1:system"


@pytest.mark.parametrize(
    "event",
    [
        {"type": "message", "ts": "1700000000.000100"},
        {"type": "message", "channel": "C1"},
        {"type": ["message"], "channel": "C1", "ts": "1700000000.000100"},
        {"type": {"nested": "message"}, "channel": "C1", "ts": "1700000000.000100"},
    ],
)
def test_malformed_or_incomplete_message_events_fall_back_to_system(event: dict[str, Any]) -> None:
    assert raw_record_key(make_envelope(event)) == "T1:system"


@pytest.mark.parametrize(
    "event",
    [
        {"type": "reaction_added", "event_ts": "1700000000.000200", "item": {"channel": "C1", "ts": "1.1"}},
        {"type": "team_join", "user": {"id": "U1"}},
        {"type": "channel_created", "channel": {"id": "C9"}},
        {"type": "app_home_opened", "user": "U1", "tab": "home"},
    ],
)
def test_non_message_event_uses_system_key(event: dict[str, Any]) -> None:
    assert raw_record_key(make_envelope(event)) == "T1:system"


def test_envelope_without_an_event_uses_system_key() -> None:
    envelope = {"envelope_id": "e1", "type": "slash_commands", "team_id": "T1", "payload": {"command": "/x"}}
    assert raw_record_key(envelope) == "T1:system"


def test_non_message_without_team_uses_unknown_system() -> None:
    event = {"type": "app_home_opened", "user": "U1"}
    assert raw_record_key(make_envelope(event, team_id=None)) == "unknown:system"


def test_empty_envelope_uses_unknown_system() -> None:
    assert raw_record_key({}) == "unknown:system"


def test_non_mapping_payload_is_tolerated() -> None:
    assert raw_record_key({"team_id": "T1", "payload": "garbage"}) == "T1:system"


def test_team_id_fallback_chain(message_event: dict[str, Any]) -> None:
    assert resolve_team_id({"team_id": "TTOP", "payload": {"team": {"id": "TPAY"}}}) == "TTOP"
    assert resolve_team_id({"payload": {"team": {"id": "TPAY"}}}) == "TPAY"
    assert resolve_team_id({"team_id": "", "payload": {"team": {"id": 7}}}) == "unknown"
    assert resolve_team_id({}) == "unknown"
    keyed = make_envelope(message_event, team_id=None, payload={"team": {"id": "TPAY"}, "event": message_event})
    assert raw_record_key(keyed) == "TPAY:C1:1700000000.000100"


def test_message_with_unknown_team_keeps_channel_and_ts(message_event: dict[str, Any]) -> None:
    assert raw_record_key(make_envelope(message_event, team_id=None)) == "unknown:C1:1700000000.000100"


def test_derived_key_format() -> None:
    assert (
        derived_record_key(team_id="T1", channel_id="C1", message_ts="1700000000.000100") == "T1:C1:1700000000.000100"
    )


def test_ingest_event_and_question_keys_match_for_one_message(message_event: dict[str, Any]) -> None:
    ingest_key = derived_record_key(team_id="T1", channel_id="C1", message_ts=message_event["ts"])
    question_key = derived_record_key(team_id="T1", channel_id="C1", message_ts=message_event["ts"])
    assert ingest_key == question_key


def test_delete_and_update_keys_of_one_edit_are_equal() -> None:
    delete_key = derived_record_key(team_id="T1", channel_id="C1", message_ts="1700000000.000100")
    update_key = derived_record_key(team_id="T1", channel_id="C1", message_ts="1700000000.000100")
    assert delete_key == update_key
    # The two events have different ids even though they share a key.
    kwargs = {"team_id": "T1", "channel_id": "C1", "message_ts": "1700000000.000100", "edit_ts": "1700000500.000900"}
    assert derive_event_id(**kwargs, operation="delete") != derive_event_id(**kwargs, operation="update")


@pytest.mark.parametrize("missing", ["team_id", "channel_id", "message_ts"])
def test_derived_key_rejects_empty_parts(missing: str) -> None:
    parts = {"team_id": "T1", "channel_id": "C1", "message_ts": "1700000000.000100", missing: ""}
    with pytest.raises(ValueError, match=missing):
        derived_record_key(**parts)


@pytest.mark.parametrize("field", ["team_id", "channel_id", "message_ts"])
def test_derived_key_rejects_colon_delimiter(field: str) -> None:
    parts = {"team_id": "T1", "channel_id": "C1", "message_ts": "1700000000.000100", field: "bad:part"}
    with pytest.raises(ValueError, match=field):
        derived_record_key(**parts)
