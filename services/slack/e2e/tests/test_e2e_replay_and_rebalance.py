"""Task 6.6: ingest-only replay of old raw records, and a consumer-group rebalance in the middle of a stream."""

import time

import pytest

from slack_common.settings import GROUP_ID_ROUTER
from slack_e2e.containers import container_engine, wait_until
from slack_e2e.pipeline import (
    INPUT_TOPIC,
    LISTENER_GROUP,
    TOPIC_SLACK_QUESTIONS,
    TOPIC_SLACK_RAW,
    Pipeline,
    group_member_count,
    mention_text,
    message_envelope,
    reset_group_offsets,
)

pytestmark = [
    pytest.mark.container,
    pytest.mark.e2e,
    pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)"),
]


def _source(*, channel: str = "C1", ts: str) -> str:
    return f"slack://{channel}/message/{ts}"


def test_ingest_only_replay_indexes_missed_messages_and_never_asks_or_answers(pipeline: Pipeline) -> None:
    first_ts, missed_ts, missed_question_ts = "1700000000.000100", "1700000200.000100", "1700000300.000100"
    first_text = "The deployment freeze starts on Friday and ends on Monday morning."
    missed_text = "The rollback runbook lives in the operations wiki under incident response."
    pipeline.slack.put_message(channel_id="C1", ts=first_ts, text=first_text)
    pipeline.slack.put_message(channel_id="C1", ts=missed_ts, text=missed_text)
    pipeline.slack.put_message(channel_id="C1", ts=missed_question_ts, text=mention_text("Where is the runbook?"))
    pipeline.start_listener()
    pipeline.start_router()
    pipeline.start_bridge()
    pipeline.send(message_envelope(envelope_id="env-1", ts=first_ts, text=first_text))
    assert pipeline.wait_for_rows(source_id=_source(ts=first_ts), count=2)

    # The router is down while Slack keeps sending: the records sit in slack.raw unread.
    pipeline.stop_routers()
    pipeline.send(message_envelope(envelope_id="env-2", ts=missed_ts, text=missed_text))
    pipeline.send(
        message_envelope(envelope_id="env-3", ts=missed_question_ts, text=mention_text("Where is the runbook?"))
    )
    assert wait_until(lambda: len(pipeline.records(topic=TOPIC_SLACK_RAW)) == 3, seconds=60, step=2.0)

    # Replay everything with --ingest-only: the group is moved back to offset 0 first (the replay shares the group).
    reset_group_offsets(kafka=pipeline.kafka, group=GROUP_ID_ROUTER, topic=TOPIC_SLACK_RAW)
    pipeline.start_router(ingest_only=True)

    assert pipeline.wait_for_rows(source_id=_source(ts=missed_ts), count=2), "the missed message was not ingested"
    assert pipeline.wait_caught_up(group=LISTENER_GROUP, topic=INPUT_TOPIC)
    time.sleep(5)
    assert len(pipeline.indexed_rows(source_id=_source(ts=first_ts))) == 2, "replayed records must not duplicate rows"
    assert pipeline.records(topic=TOPIC_SLACK_QUESTIONS) == [], "ingest-only must never emit a question event"
    assert pipeline.slack.state.posted == [], "ingest-only must never cause a reply"
    assert (
        pipeline.router_metrics[-1].value("slack_router_dropped_total", labels={"reason": "ingest_only_question"}) == 1
    )


def test_a_rebalance_in_the_middle_of_a_stream_loses_and_duplicates_nothing(pipeline_two_partitions: Pipeline) -> None:
    pipeline = pipeline_two_partitions
    messages = {
        f"1700000{index}00.000100": (
            f"C{index % 3 + 1}",
            f"Incident {index}: the {name} service was restarted after the {cause} alert fired.",
        )
        for index, (name, cause) in enumerate(
            [
                ("billing", "memory"),
                ("search", "latency"),
                ("auth", "certificate"),
                ("payments", "queue depth"),
                ("catalog", "disk"),
                ("reports", "timeout"),
                ("gateway", "error rate"),
                ("scheduler", "backlog"),
            ]
        )
    }
    for ts, (channel, text) in messages.items():
        pipeline.slack.add_channel(channel_id=channel, name=f"chan-{channel.lower()}")
        pipeline.slack.put_message(channel_id=channel, ts=ts, text=text)

    def send(ts: str) -> None:
        channel, text = messages[ts]
        pipeline.send(message_envelope(envelope_id=f"env-{ts}", channel=channel, ts=ts, text=text))

    timestamps = list(messages)
    pipeline.start_listener()
    first_router = pipeline.start_router()
    pipeline.start_bridge()
    for ts in timestamps[:3]:
        send(ts)

    # A second member joins while the stream is flowing: the group rebalances and the partitions are split.
    pipeline.start_router()
    assert wait_until(
        lambda: group_member_count(kafka=pipeline.kafka, group=GROUP_ID_ROUTER) == 2, seconds=60, step=2.0
    ), "the second router did not join the group"
    for ts in timestamps[3:6]:
        send(ts)

    # The first member leaves: the second takes every partition and the stream continues.
    first_router.stop()
    for ts in timestamps[6:]:
        send(ts)

    for ts in timestamps:
        channel, _ = messages[ts]
        assert pipeline.wait_for_rows(source_id=_source(channel=channel, ts=ts), count=2), f"message {ts} not indexed"
    assert pipeline.wait_caught_up(group=LISTENER_GROUP, topic=INPUT_TOPIC)
    time.sleep(5)

    rows = pipeline.indexed_rows()
    assert len(rows) == 2 * len(messages)
    assert len({row["pk"] for row in rows}) == len(rows)
    events = [record.json_value() for record in pipeline.records(topic=INPUT_TOPIC)]
    assert {event["file_reference"] for event in events} == {
        _source(channel=messages[ts][0], ts=ts) for ts in timestamps
    }
