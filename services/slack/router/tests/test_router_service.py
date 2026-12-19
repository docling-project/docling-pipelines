"""Tasks 3.3, 3.4, 3.7 and 3.8: produce-then-commit, ingest-only, corrupt records, and the edit pair."""

import json
import logging

import pytest
from confluent_kafka import KafkaException

from slack_common.testing import FakeKafkaError
from slack_router.testing import (
    Harness,
    delete_event,
    edit_event,
    envelope_of,
    mention_text,
    message_event,
    raw_record,
)

INPUT = "docpipe-input"
QUESTIONS = "slack.questions"


def test_delivery_failure_leaves_the_offset_uncommitted_and_the_record_is_read_again() -> None:
    harness = Harness(producer_mode="error")
    message = harness.feed(message_event())
    harness.service.poll_once(timeout=0)
    assert harness.consumer.commits == []
    assert harness.consumer.seeks == [(message.topic(), 0, 0)]
    assert harness.metrics.value("slack_router_delivery_failures_total", labels={"topic": INPUT}) == 1
    assert harness.clock.sleeps == [harness.settings.retry_backoff_seconds]
    # Kafka recovers: the same record is processed again and only then committed.
    harness.producer.mode = "success"
    harness.service.poll_once(timeout=0)
    assert harness.consumer.commits == [("slack.raw", 0, 1)]
    assert harness.service.liveness().healthy


def test_a_timed_out_delivery_is_not_committed() -> None:
    harness = Harness(producer_mode="hold", SLACK_ROUTER_DELIVERY_TIMEOUT_SECONDS="0.5")
    harness.feed(message_event())
    harness.service.poll_once(timeout=0)
    assert harness.consumer.commits == []
    assert harness.producer.flushes[0] == 0.5


def test_a_commit_failure_sends_the_record_back() -> None:
    harness = Harness()
    harness.feed(message_event())
    harness.consumer.commit_error = KafkaException(FakeKafkaError("_FAIL"))
    harness.service.poll_once(timeout=0)
    assert harness.consumer.seeks == [("slack.raw", 0, 0)]
    assert harness.metrics.value("slack_router_commit_failures_total") == 1
    harness.consumer.commit_error = None
    harness.service.poll_once(timeout=0)
    assert harness.consumer.commits == [("slack.raw", 0, 1)]
    # The record was produced twice with the same identity: downstream deduplicates on the event id.
    first, second = harness.produced(INPUT)
    assert first["event_id"] == second["event_id"]


def test_restart_replay_is_idempotent() -> None:
    events = [message_event(ts=f"170000000{index}.000100") for index in range(3)]
    runs = []
    for _ in range(2):  # the second run is a restarted router reading from the last committed offset (none)
        harness = Harness()
        for event in events:
            harness.feed(event)
        harness.run()
        runs.append((harness.produced(INPUT), harness.keys(INPUT)))
    assert runs[0][1] == runs[1][1]
    assert [event["event_id"] for event in runs[0][0]] == [event["event_id"] for event in runs[1][0]]


def test_a_failure_in_the_middle_of_the_stream_commits_only_what_was_finished() -> None:
    harness = Harness()
    harness.feed(message_event(ts="1700000001.000100"))
    harness.feed(message_event(ts="1700000002.000100"))
    harness.service.poll_once(timeout=0)
    harness.producer.mode = "error"
    harness.service.poll_once(timeout=0)
    assert harness.consumer.commits == [("slack.raw", 0, 1)]
    assert harness.consumer.seeks == [("slack.raw", 0, 1)]


def test_rebalance_leaves_no_unflushed_work() -> None:
    harness = Harness()
    harness.service._consumer.subscribe(
        [harness.settings.raw_topic],
        on_assign=harness.service._on_assign,
        on_revoke=harness.service._on_revoke,
        on_lost=harness.service._on_lost,
    )
    harness.feed(message_event())
    harness.run()
    harness.consumer.revoke()
    assert harness.producer.pending == type(harness.producer.pending)()  # nothing is waiting for delivery
    assert harness.producer.flushes[-1] == harness.settings.delivery_timeout_seconds
    assert harness.consumer.commits == [("slack.raw", 0, 1)]  # everything processed was committed before the revoke
    harness.consumer.on_assign(harness.consumer, [object()])  # type: ignore[misc]
    harness.consumer.on_lost(harness.consumer, [object()])  # type: ignore[misc]


def test_run_subscribes_processes_until_stopped_and_closes_cleanly() -> None:
    harness = Harness()
    harness.feed(message_event())
    harness.producer.on_flush = None
    original_poll = harness.consumer.poll

    def poll_then_stop(timeout: float = -1):  # type: ignore[no-untyped-def]
        message = original_poll(timeout)
        if message is None:
            harness.service.request_stop()
        return message

    harness.consumer.poll = poll_then_stop  # type: ignore[method-assign]
    assert harness.service.run() == 0
    assert harness.consumer.subscribed == ["slack.raw"]
    assert harness.consumer.closed
    assert harness.consumer.commits == [("slack.raw", 0, 1)]
    assert harness.producer.flushes  # flushed before the consumer left the group


def test_consume_errors_are_counted_and_do_not_stop_the_loop() -> None:
    harness = Harness()
    from slack_common.testing import FakeMessage

    harness.consumer.add(FakeMessage(topic_name="slack.raw", kafka_error=FakeKafkaError("_TRANSPORT")))
    assert harness.service.poll_once(timeout=0) is False
    assert harness.service.poll_once(timeout=0) is False  # empty queue
    assert harness.metrics.value("slack_router_consume_errors_total", labels={"error": "_TRANSPORT"}) == 1


def test_liveness_turns_unhealthy_after_records_keep_failing() -> None:
    harness = Harness(producer_mode="error", SLACK_ROUTER_UNHEALTHY_AFTER_SECONDS="10")
    harness.feed(message_event())
    harness.service.poll_once(timeout=0)
    assert harness.service.liveness().healthy
    harness.clock.advance(11)
    status = harness.service.liveness()
    assert not status.healthy
    harness.producer.mode = "success"
    harness.service.poll_once(timeout=0)
    assert harness.service.liveness().healthy


def test_ingest_only_emits_zero_questions_over_records_with_mentions() -> None:
    harness = Harness(ingest_only=True)
    harness.feed(message_event(ts="1700000001.000100", text=mention_text("a question?")))
    harness.feed(message_event(ts="1700000002.000100", text="plain content"))
    harness.feed(
        envelope_of(
            {"type": "app_mention", "channel": "C1", "ts": "1700000003.000100", "user": "U1", "text": mention_text()}
        )
    )
    harness.feed(edit_event(text="edited", previous_text="old"))
    harness.run()
    assert harness.produced(QUESTIONS) == []
    assert [event["operation"] for event in harness.produced(INPUT)] == ["create", "delete", "update"]
    assert len(harness.consumer.commits) == 4  # the mention records are committed, not left behind
    assert harness.metrics.value("slack_router_dropped_total", labels={"reason": "ingest_only_question"}) == 2


def test_ingest_only_uses_the_fixed_router_consumer_group() -> None:
    assert Harness(ingest_only=True).settings.group_id == "slack-router"


def test_a_corrupt_record_is_counted_committed_and_does_not_stall_later_records(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    secret_text = "SECRET-CONTENT-DO-NOT-LOG"  # pragma: allowlist secret
    harness.consumer.add(raw_record('{"not json: ' + secret_text, offset=0))
    harness.consumer.add(raw_record(b"\xff\xfe" + secret_text.encode(), offset=1))
    harness.consumer.add(raw_record('["a", "list"]', offset=2))
    harness.consumer.add(raw_record("", offset=3))
    harness.consumer.add(raw_record(envelope_of(message_event()), offset=4))
    with caplog.at_level(logging.DEBUG):
        harness.run()
    assert harness.metrics.value("slack_router_unparseable_total") == 4
    assert [commit[2] for commit in harness.consumer.commits] == [1, 2, 3, 4, 5]
    assert len(harness.produced(INPUT)) == 1  # the later, valid record was still processed
    text = caplog.text
    assert "unparseable raw record topic=slack.raw partition=0 offset=0" in text
    assert secret_text not in text
    assert "not json" not in text


def test_a_text_edit_emits_delete_then_update_with_one_key_and_one_partition_key() -> None:
    harness = Harness()
    harness.feed(edit_event(text="new text", previous_text="old text"))
    harness.run()
    delete, update = harness.produced(INPUT)
    assert (delete["operation"], delete["routing_key"]) == ("delete", "slack.delete")
    assert (update["operation"], update["routing_key"]) == ("update", "slack.ingest")
    assert delete["file_reference"] == update["file_reference"] == "slack://C1/message/1700000000.000100"
    keys = harness.keys(INPUT)
    assert keys == ["T123:C1:1700000000.000100"] * 2


def test_the_pair_shares_a_partition_because_it_shares_one_key() -> None:
    harness = Harness()
    harness.feed(edit_event(text="new", previous_text="old"))
    harness.run()
    assert len({record.key for record in harness.producer.records}) == 1


def test_delete_is_produced_and_confirmed_before_the_update_and_the_commit_comes_last() -> None:
    harness = Harness()
    order: list[str] = []
    original_produce = harness.producer.produce
    original_commit = harness.consumer.commit

    def produce(topic, value=None, key=None, *, headers=None, on_delivery=None):  # type: ignore[no-untyped-def]
        order.append("produce:" + json.loads(value)["operation"])
        original_produce(topic, value=value, key=key, headers=headers, on_delivery=on_delivery)

    def commit(*, message=None, offsets=None, asynchronous=True):  # type: ignore[no-untyped-def]
        order.append("commit")
        return original_commit(message=message, offsets=offsets, asynchronous=asynchronous)

    harness.producer.produce = produce  # type: ignore[method-assign]
    harness.consumer.commit = commit  # type: ignore[method-assign]
    harness.feed(edit_event(text="new", previous_text="old"))
    harness.run()
    assert order == ["produce:delete", "produce:update", "commit"]
    offsets = [record.sequence for record in harness.producer.records]
    assert offsets == sorted(offsets)  # the delete has the lower offset
    assert harness.producer.flushes  # each delivery was awaited before the next


def test_a_file_removal_is_a_delete_then_an_update() -> None:
    harness = Harness()
    harness.feed(edit_event(text="same", previous_text="same", files=[], previous_files=["F1"]))
    harness.run()
    assert [event["operation"] for event in harness.produced(INPUT)] == ["delete", "update"]


def test_an_edit_that_leaves_no_content_still_emits_the_update() -> None:
    harness = Harness()
    harness.feed(edit_event(text="", previous_text="was here", files=[], previous_files=["F1"]))
    harness.run()
    assert [event["operation"] for event in harness.produced(INPUT)] == ["delete", "update"]


def test_an_edit_with_no_change_emits_nothing_and_is_committed() -> None:
    harness = Harness()
    harness.feed(edit_event(text="same", previous_text="same"))
    harness.run()
    assert harness.producer.records == []
    assert harness.consumer.commits == [("slack.raw", 0, 1)]


def test_a_failure_delivering_the_second_event_leaves_the_offset_uncommitted() -> None:
    harness = Harness()
    harness.feed(edit_event(text="new", previous_text="old"))
    first_done: list[bool] = []

    def fail_after_first() -> None:
        if first_done:
            harness.producer.mode = "error"
        first_done.append(True)

    harness.producer.on_flush = fail_after_first
    harness.service.poll_once(timeout=0)
    assert [event["operation"] for event in harness.produced(INPUT)] == ["delete", "update"]
    assert harness.consumer.commits == []
    assert harness.consumer.seeks == [("slack.raw", 0, 0)]
    # The retry repeats both events with the same ids; the delete is idempotent downstream.
    harness.producer.mode = "success"
    harness.producer.on_flush = None
    harness.service.poll_once(timeout=0)
    assert harness.consumer.commits == [("slack.raw", 0, 1)]
    ids = [event["event_id"] for event in harness.produced(INPUT)]
    assert ids[0] == ids[2]
    assert ids[1] == ids[3]


def test_a_delete_message_is_a_single_delete() -> None:
    harness = Harness()
    harness.feed(delete_event())
    harness.run()
    assert [event["operation"] for event in harness.produced(INPUT)] == ["delete"]


def test_the_recent_question_cache_is_bounded() -> None:
    harness = Harness(SLACK_ROUTER_RECENT_QUESTION_KEYS="2")
    for index in range(4):
        harness.feed(message_event(ts=f"170000000{index}.000100", text=mention_text("q?")))
    harness.run()
    assert len(harness.service._recent_questions) == 2
    assert len(harness.produced(QUESTIONS)) == 4
