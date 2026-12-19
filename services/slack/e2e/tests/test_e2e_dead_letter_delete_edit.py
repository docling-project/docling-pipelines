"""Task 6.7: dead-letter routing, replay of a dead-lettered event, a delete through ``slack.delete``, and an edit."""

import time

import pytest

from slack_e2e.containers import container_engine, wait_until
from slack_e2e.pipeline import (
    INPUT_DLQ_TOPIC,
    INPUT_TOPIC,
    LISTENER_GROUP,
    Pipeline,
    delete_envelope,
    edit_envelope,
    message_envelope,
)

pytestmark = [
    pytest.mark.container,
    pytest.mark.e2e,
    pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)"),
]

TS = "1700000000.000100"
OTHER_TS = "1700000100.000100"
TEXT = "The deployment freeze starts on Friday and ends on Monday morning."
OTHER_TEXT = "The rollback runbook lives in the operations wiki under incident response."


def _source(*, kind: str = "message", ident: str = TS) -> str:
    return f"slack://C1/{kind}/{ident}"


def test_a_failing_event_is_dead_lettered_then_replayed_into_an_indexed_row(pipeline: Pipeline) -> None:
    pipeline.slack.put_message(channel_id="C1", ts=TS, text=TEXT)
    # Slack answers 500 to the history call of the first event: the flow fails and the listener dead-letters it.
    pipeline.slack.fail_next(method="conversations.history", status=500, headers={})
    pipeline.start_listener()
    pipeline.start_router()
    pipeline.start_bridge()
    pipeline.send(message_envelope(envelope_id="env-1", ts=TS, text=TEXT))

    assert wait_until(lambda: len(pipeline.records(topic=INPUT_DLQ_TOPIC)) == 1, seconds=240, step=2.0)
    dead = pipeline.records(topic=INPUT_DLQ_TOPIC)[0]
    original = pipeline.records(topic=INPUT_TOPIC)[0]
    assert dead.key == original.key, "the dead-lettered record keeps its key"
    assert dead.headers["x-source-topic"] == INPUT_TOPIC.encode()
    assert int(dead.headers["x-source-offset"]) == original.offset
    assert dead.headers["x-error-class"], "the failure class is recorded"
    assert dead.json_value()["file_reference"] == _source()
    assert pipeline.indexed_rows() == []

    # The failure is gone (the fake only failed once); the replay consumer puts the same value back on the input topic.
    pipeline.start_replay()
    assert pipeline.wait_for_rows(source_id=_source(), count=2), "the replayed event was not indexed"
    replayed = [record for record in pipeline.records(topic=INPUT_TOPIC) if record.headers.get("x-replay-count")]
    assert len(replayed) == 1
    assert replayed[0].key == original.key
    assert replayed[0].json_value() == original.json_value(), "the value is replayed unchanged"
    assert replayed[0].headers["x-replay-count"] == b"1"


def test_a_delete_event_purges_only_its_rows_through_the_slack_delete_flow(pipeline: Pipeline) -> None:
    pipeline.slack.put_message(channel_id="C1", ts=TS, text=TEXT)
    pipeline.slack.put_message(channel_id="C1", ts=OTHER_TS, text=OTHER_TEXT)
    pipeline.start_listener()
    pipeline.start_router()
    pipeline.start_bridge()
    pipeline.send(message_envelope(envelope_id="env-1", ts=TS, text=TEXT))
    pipeline.send(message_envelope(envelope_id="env-2", ts=OTHER_TS, text=OTHER_TEXT))
    assert pipeline.wait_for_rows(source_id=_source(), count=2)
    assert pipeline.wait_for_rows(source_id=_source(ident=OTHER_TS), count=2)

    pipeline.slack.delete_message(channel_id="C1", ts=TS)
    pipeline.send(delete_envelope(envelope_id="env-3", ts=TS, old_text=TEXT))

    assert pipeline.wait_for_rows(source_id=_source(), count=0), "the deleted message still has rows"
    assert pipeline.wait_caught_up(group=LISTENER_GROUP, topic=INPUT_TOPIC)
    assert len(pipeline.indexed_rows(source_id=_source(ident=OTHER_TS))) == 2, "other messages must be untouched"
    delete_events = [
        record.json_value()
        for record in pipeline.records(topic=INPUT_TOPIC)
        if record.json_value()["routing_key"] == "slack.delete"
    ]
    assert [event["operation"] for event in delete_events] == ["delete"]


def test_an_edit_that_removes_a_file_leaves_only_the_edited_rows(pipeline: Pipeline) -> None:
    attached = [
        ("F100", "freeze-notes.txt", "The freeze exception process requires approval from the release manager.")
    ]
    pipeline.slack.put_message(channel_id="C1", ts=TS, text=TEXT, files=attached)
    pipeline.start_listener()
    pipeline.start_router()
    pipeline.start_bridge()
    pipeline.send(message_envelope(envelope_id="env-1", ts=TS, text=TEXT, files=[("F100", "freeze-notes.txt")]))
    assert wait_until(lambda: len(pipeline.indexed_rows(source_id=_source(kind="file", ident="F100"))) > 0, seconds=240)
    assert pipeline.wait_for_rows(source_id=_source(), count=2)

    edited_text = "The deployment freeze moved: it now starts on Thursday evening."
    pipeline.slack.put_message(channel_id="C1", ts=TS, text=edited_text)
    pipeline.send(
        edit_envelope(
            envelope_id="env-2",
            ts=TS,
            old_text=TEXT,
            new_text=edited_text,
            old_files=[("F100", "freeze-notes.txt")],
            new_files=[],
        )
    )

    assert wait_until(
        lambda: len(pipeline.indexed_rows(source_id=_source(kind="file", ident="F100"))) == 0, seconds=240, step=2.0
    ), "the file rows must be gone after the edit"
    assert pipeline.wait_for_rows(source_id=_source(), count=2)
    assert pipeline.wait_caught_up(group=LISTENER_GROUP, topic=INPUT_TOPIC)
    time.sleep(3)
    rows = pipeline.indexed_rows()
    assert {row["source_id"] for row in rows} == {_source()}
    assert len(rows) == 2
    assert any("Thursday" in row["text"] for row in rows)
    assert not any("Friday" in row["text"] for row in rows), "the old text must not survive the edit"
