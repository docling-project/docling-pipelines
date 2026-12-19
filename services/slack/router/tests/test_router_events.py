"""Tasks 3.1 (direct messages) and 3.2: events, keys, references, routing keys, and channel types."""

import json
import uuid
from typing import Any

import pytest

from slack_kafka_contracts import derive_event_id
from slack_router.events import (
    InvalidIdentifierError,
    build_ingest_event,
    build_question_event,
    message_reference,
    validate_identifiers,
)
from slack_router.testing import (
    TEAM,
    Harness,
    app_mention_event,
    delete_event,
    edit_event,
    envelope_of,
    mention_text,
    message_event,
)

INPUT = "docpipe-input"
QUESTIONS = "slack.questions"


def test_create_event_has_the_deterministic_identity_key_and_routing_key() -> None:
    harness = Harness()
    harness.feed(message_event(ts="1700000000.000100"))
    harness.run()
    (event,) = harness.produced(INPUT)
    assert event["operation"] == "create"
    assert event["routing_key"] == "slack.ingest"
    assert event["file_reference"] == "slack://C1/message/1700000000.000100"
    assert event["event_id"] == derive_event_id(
        team_id=TEAM, channel_id="C1", message_ts="1700000000.000100", edit_ts="", operation="create"
    )
    assert uuid.UUID(event["event_id"]).version == 5
    assert harness.keys(INPUT) == ["T123:C1:1700000000.000100"]
    assert harness.consumer.commits == [("slack.raw", 0, 1)]


def test_reply_reference_carries_the_parent_hint() -> None:
    harness = Harness()
    harness.feed(message_event(ts="1700000005.000100", thread_ts="1700000000.000100"))
    harness.run()
    (event,) = harness.produced(INPUT)
    assert event["file_reference"] == "slack://C1/message/1700000005.000100?thread_ts=1700000000.000100"
    assert harness.keys(INPUT) == ["T123:C1:1700000005.000100"]


def test_a_thread_parent_has_no_parent_hint() -> None:
    assert message_reference(channel_id="C1", message_ts="1.5", thread_ts="1.5") == "slack://C1/message/1.5"


def test_delete_uses_the_delete_routing_key_and_the_message_key() -> None:
    harness = Harness()
    harness.feed(delete_event(ts="1700000000.000100"))
    harness.run()
    (event,) = harness.produced(INPUT)
    assert (event["operation"], event["routing_key"]) == ("delete", "slack.delete")
    assert event["file_reference"] == "slack://C1/message/1700000000.000100"
    assert harness.keys(INPUT) == ["T123:C1:1700000000.000100"]


def test_edit_events_use_the_edit_timestamp_for_identity_but_one_key() -> None:
    harness = Harness()
    harness.feed(edit_event(text="new", previous_text="old", edited_ts="1700000100.000200"))
    harness.run()
    delete, update = harness.produced(INPUT)
    assert (delete["routing_key"], update["routing_key"]) == ("slack.delete", "slack.ingest")
    assert update["event_id"] == derive_event_id(
        team_id=TEAM, channel_id="C1", message_ts="1700000000.000100", edit_ts="1700000100.000200", operation="update"
    )
    assert update["event_id"] != delete["event_id"]
    assert len(set(harness.keys(INPUT))) == 1


def test_reprocessing_the_same_record_produces_the_same_events() -> None:
    first, second = Harness(), Harness()
    for harness in (first, second):
        harness.feed(message_event())
        harness.run()
    assert first.produced(INPUT)[0]["event_id"] == second.produced(INPUT)[0]["event_id"]
    assert first.keys(INPUT) == second.keys(INPUT)


def test_mention_produces_a_question_with_the_contract_fields() -> None:
    harness = Harness()
    harness.feed(message_event(ts="1700000000.000100", text=mention_text("What is the policy?")))
    harness.run()
    assert harness.produced(INPUT) == []  # a question is not indexed
    (question,) = harness.produced(QUESTIONS)
    assert question == {
        "schema_version": 1,
        "team_id": "T123",
        "channel_id": "C1",
        "channel_type": "channel",
        "user_id": "U1",
        "message_ts": "1700000000.000100",
        "thread_ts": "1700000000.000100",
        "question_text": "What is the policy?",
    }
    assert harness.keys(QUESTIONS) == ["T123:C1:1700000000.000100"]


def test_a_message_plus_its_app_mention_yields_one_question() -> None:
    harness = Harness()
    harness.feed(message_event(ts="1700000000.000100", text=mention_text()))
    harness.feed(app_mention_event(ts="1700000000.000100"))
    harness.run()
    assert len(harness.produced(QUESTIONS)) == 1
    assert harness.metrics.value("slack_router_dropped_total", labels={"reason": "duplicate_question"}) == 1
    assert [commit[2] for commit in harness.consumer.commits] == [1, 2]  # both records are committed


def test_the_app_mention_alone_gets_its_channel_type_from_the_prefix() -> None:
    harness = Harness()
    harness.feed(app_mention_event())
    harness.run()
    assert harness.produced(QUESTIONS)[0]["channel_type"] == "channel"
    assert harness.slack.info_calls == []


def test_a_private_channel_is_looked_up_once_and_cached() -> None:
    harness = Harness()
    harness.slack.channels["G1"] = {"is_private": True, "is_group": True}
    for offset in range(2):
        event = app_mention_event(ts=f"170000000{offset}.000100", channel="G1")
        harness.feed(event)
    harness.run()
    questions = harness.produced(QUESTIONS)
    assert [question["channel_type"] for question in questions] == ["group", "group"]
    assert harness.slack.info_calls == ["G1"]


def test_an_envelope_channel_type_wins_over_a_lookup() -> None:
    harness = Harness()
    event = message_event(channel="G1", channel_type="group", text=mention_text())
    harness.feed(event)
    harness.run()
    assert harness.produced(QUESTIONS)[0]["channel_type"] == "group"
    assert harness.slack.info_calls == []


def test_a_failed_lookup_emits_no_question_and_leaves_the_offset_uncommitted() -> None:
    harness = Harness()
    harness.slack.info_error = RuntimeError("slack down")
    message = harness.feed(app_mention_event(channel="G1"))
    assert harness.service.process(harness.consumer.poll()) is False  # type: ignore[arg-type]
    assert harness.producer.records == []
    assert harness.consumer.commits == []
    assert harness.consumer.seeks == [(message.topic(), 0, 0)]
    assert harness.metrics.value("slack_router_lookup_failures_total") == 1
    # The lookup recovers: the same record is read again and answered once.
    harness.slack.info_error = None
    harness.slack.channels["G1"] = {"is_group": True}
    harness.run(polls=1)
    assert [question["channel_type"] for question in harness.produced(QUESTIONS)] == ["group"]
    assert harness.consumer.commits == [("slack.raw", 0, 1)]


@pytest.mark.parametrize(
    "event",
    [
        message_event(channel="D123", channel_type="im"),
        message_event(channel="C1", channel_type="im"),
        message_event(channel="C1", channel_type="mpim", text=mention_text()),
        app_mention_event(channel="D123"),
        delete_event(channel="D123"),
    ],
)
def test_direct_messages_produce_nothing_and_are_committed(event: dict[str, Any]) -> None:
    harness = Harness()
    harness.feed(event)
    harness.run()
    assert harness.producer.records == []
    assert harness.consumer.commits == [("slack.raw", 0, 1)]
    assert harness.slack.info_calls == []


def test_an_mpim_found_by_lookup_is_dropped_without_retrieval() -> None:
    harness = Harness()
    harness.slack.channels["G9"] = {"is_mpim": True}
    harness.feed(message_event(channel="G9", channel_type="", text="hi"))
    harness.run()
    assert harness.producer.records == []
    assert harness.slack.info_calls == ["G9"]
    assert harness.metrics.value("slack_router_dropped_total", labels={"reason": "direct_message"}) == 1


def test_a_malformed_channel_or_timestamp_is_dropped() -> None:
    harness = Harness()
    harness.feed(message_event(channel="Cabc-lower"))
    harness.feed(message_event(ts="not-a-ts"))
    harness.run()
    assert harness.producer.records == []
    assert harness.metrics.value("slack_router_dropped_total", labels={"reason": "invalid_identifier"}) == 2


def test_team_id_comes_from_the_live_envelope_payload() -> None:
    harness = Harness()
    harness.feed(envelope_of(message_event(), team="TLIVE"))
    harness.run()
    assert harness.keys(INPUT) == ["TLIVE:C1:1700000000.000100"]


def test_team_id_falls_back_to_the_raw_header_when_the_envelope_has_none() -> None:
    harness = Harness()
    envelope = envelope_of(message_event())
    del envelope["payload"]["team_id"]
    harness.feed(envelope, team="THEADER")
    harness.run()
    assert harness.keys(INPUT) == ["THEADER:C1:1700000000.000100"]


def test_team_id_is_unknown_when_neither_envelope_nor_header_has_it() -> None:
    harness = Harness()
    envelope = envelope_of(message_event())
    del envelope["payload"]["team_id"]
    harness.feed(envelope, team="unknown")
    harness.feed(envelope, team=None)
    harness.run()
    assert harness.keys(INPUT) == ["unknown:C1:1700000000.000100"] * 2


def test_non_message_envelopes_are_dropped_and_committed() -> None:
    harness = Harness()
    harness.feed(json.dumps({"type": "hello", "envelope_id": "x"}))
    harness.feed({"type": "events_api", "payload": {"team_id": "T1"}})
    harness.run()
    assert harness.producer.records == []
    assert len(harness.consumer.commits) == 2
    assert harness.metrics.value("slack_router_dropped_total", labels={"reason": "not_an_event"}) == 2


def test_events_that_do_not_match_the_schema_are_dropped_and_counted() -> None:
    harness = Harness()
    harness.service._serializer = _RejectingSerializer()
    harness.feed(message_event())
    harness.run()
    assert harness.producer.records == []
    assert harness.metrics.value("slack_router_invalid_events_total", labels={"topic": INPUT}) == 1
    assert harness.consumer.commits == [("slack.raw", 0, 1)]


class _RejectingSerializer:
    def serialize(self, *, value: object, topic: str) -> bytes:
        from slack_common.registry import SerializationFailedError

        raise SerializationFailedError(topic)


def test_validate_identifiers_rejects_bad_shapes() -> None:
    validate_identifiers(channel_id="G123", message_ts="1.2", thread_ts="1.1")
    for kwargs in (
        {"channel_id": "D1", "message_ts": "1.2"},
        {"channel_id": "C1", "message_ts": ""},
        {"channel_id": "C1", "message_ts": "x"},
        {"channel_id": "C1", "message_ts": "1.2", "thread_ts": "x"},
    ):
        with pytest.raises(InvalidIdentifierError):
            validate_identifiers(**kwargs)


def test_built_events_validate_against_the_schemas() -> None:
    from slack_router.testing import question_serializer

    serializer = question_serializer()
    from datetime import UTC, datetime

    event = build_ingest_event(
        team_id=TEAM,
        channel_id="C1",
        message_ts="1.2",
        thread_ts="",
        edit_ts="",
        operation="create",
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert json.loads(serializer.serialize(value=event, topic=INPUT))["operation"] == "create"
    question = build_question_event(
        team_id=TEAM,
        channel_id="C1",
        channel_type="channel",
        user_id="U1",
        message_ts="1.2",
        thread_ts="",
        question_text="q",
    )
    assert question["thread_ts"] == "1.2"
    assert json.loads(serializer.serialize(value=question, topic=QUESTIONS))["question_text"] == "q"
