"""Task 6.5: Slack redelivery and Kafka redelivery leave no duplicate rows and no duplicate replies."""

import time

import pytest

from slack_common.settings import GROUP_ID_ANSWERER, GROUP_ID_ROUTER
from slack_e2e.containers import container_engine, wait_until
from slack_e2e.pipeline import (
    INPUT_TOPIC,
    LISTENER_GROUP,
    TOPIC_SLACK_QUESTIONS,
    TOPIC_SLACK_RAW,
    Pipeline,
    mention_text,
    message_envelope,
    reset_group_offsets,
)

pytestmark = [
    pytest.mark.container,
    pytest.mark.e2e,
    pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)"),
]

KNOWLEDGE_TS = "1700000000.000100"
KNOWLEDGE = "The deployment freeze starts on Friday and ends on Monday morning."
QUESTION_TS = "1700000100.000200"
QUESTION = "When does the deployment freeze start?"


def _assert_no_duplicate_rows(pipeline: Pipeline) -> None:
    rows = pipeline.indexed_rows()
    assert len({row["pk"] for row in rows}) == len(rows), "duplicate primary keys"
    by_source: dict[str, int] = {}
    for row in rows:
        by_source[row["source_id"]] = by_source.get(row["source_id"], 0) + 1
    assert by_source == {f"slack://C1/message/{KNOWLEDGE_TS}": 2}


def test_slack_and_kafka_redelivery_leave_one_set_of_rows_and_one_reply(pipeline: Pipeline) -> None:
    pipeline.slack.put_message(channel_id="C1", ts=KNOWLEDGE_TS, text=KNOWLEDGE)
    pipeline.start_listener()
    pipeline.start_router()
    pipeline.start_answerer()
    pipeline.start_bridge()
    pipeline.send(message_envelope(envelope_id="env-k", ts=KNOWLEDGE_TS, text=KNOWLEDGE))
    assert pipeline.wait_for_rows(source_id=f"slack://C1/message/{KNOWLEDGE_TS}", count=2)

    # Slack redelivery: the same envelopes arrive again (an unacknowledged envelope is sent again after a reconnect).
    question = mention_text(QUESTION)
    pipeline.slack.put_message(channel_id="C1", ts=QUESTION_TS, text=question)
    pipeline.send(message_envelope(envelope_id="env-q", ts=QUESTION_TS, text=question))
    pipeline.send(message_envelope(envelope_id="env-q", ts=QUESTION_TS, text=question))
    pipeline.send(message_envelope(envelope_id="env-k-again", ts=KNOWLEDGE_TS, text=KNOWLEDGE))
    assert wait_until(lambda: len(pipeline.slack.state.posted) >= 1, seconds=240, step=1.0), "no reply was posted"
    assert pipeline.wait_caught_up(group=LISTENER_GROUP, topic=INPUT_TOPIC)
    time.sleep(5)

    assert len(pipeline.records(topic=TOPIC_SLACK_RAW)) == 4
    ingest_events = [record.json_value() for record in pipeline.records(topic=INPUT_TOPIC)]
    assert len(ingest_events) == 2
    assert len({event["event_id"] for event in ingest_events}) == 1, "the same message must keep one event id"
    _assert_no_duplicate_rows(pipeline)
    first_reply = pipeline.slack.state.posted[0]
    assert len(pipeline.slack.state.posted) == 1
    assert first_reply["thread_ts"] == QUESTION_TS
    assert "Friday" in first_reply["text"]

    # Kafka redelivery: the router group and the ingest group both read their topics again from the start.
    pipeline.stop_routers()
    pipeline.stop_listener()
    reset_group_offsets(kafka=pipeline.kafka, group=GROUP_ID_ROUTER, topic=TOPIC_SLACK_RAW)
    reset_group_offsets(kafka=pipeline.kafka, group=LISTENER_GROUP, topic=INPUT_TOPIC)
    questions_before = len(pipeline.records(topic=TOPIC_SLACK_QUESTIONS))
    pipeline.start_listener()
    pipeline.start_router()
    assert wait_until(
        lambda: len(pipeline.records(topic=TOPIC_SLACK_QUESTIONS)) > questions_before, seconds=120, step=2.0
    ), "the router did not read slack.raw again"
    assert pipeline.wait_caught_up(group=LISTENER_GROUP, topic=INPUT_TOPIC)
    assert pipeline.wait_caught_up(group=GROUP_ID_ANSWERER, topic=TOPIC_SLACK_QUESTIONS)
    time.sleep(5)

    _assert_no_duplicate_rows(pipeline)
    assert len(pipeline.slack.state.posted) == 1, "a redelivered question must not be answered twice"
