"""Task 6.4: one message flows from the bridge to an indexed row, and a question to a threaded reply."""

import pytest

from slack_e2e.containers import container_engine
from slack_e2e.pipeline import INPUT_TOPIC, TOPIC_SLACK_QUESTIONS, TOPIC_SLACK_RAW, Pipeline, message_envelope

pytestmark = [
    pytest.mark.container,
    pytest.mark.e2e,
    pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)"),
]

TS = "1700000000.000100"
TEXT = "The deployment freeze starts on Friday and ends on Monday morning."


def test_a_single_message_flows_from_the_bridge_to_an_indexed_row(pipeline: Pipeline) -> None:
    pipeline.slack.put_message(channel_id="C1", ts=TS, text=TEXT)
    pipeline.start_listener()
    pipeline.start_router()
    pipeline.start_bridge()

    pipeline.send(message_envelope(envelope_id="env-1", ts=TS, text=TEXT))

    assert pipeline.wait_for_rows(source_id=f"slack://C1/message/{TS}", count=2)
    assert pipeline.socket.acked == ["env-1"]
    raw = pipeline.records(topic=TOPIC_SLACK_RAW)
    assert len(raw) == 1
    assert raw[0].headers["team_id"] == b"T123"
    ingest = pipeline.records(topic=INPUT_TOPIC)
    assert [record.json_value()["routing_key"] for record in ingest] == ["slack.ingest"]
    assert pipeline.records(topic=TOPIC_SLACK_QUESTIONS) == []
