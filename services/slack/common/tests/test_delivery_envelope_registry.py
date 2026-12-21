"""Shared delivery, envelope normalization, clock, and registry serializer."""

import time
from typing import Any

import pytest
from confluent_kafka.serialization import SerializationError

from slack_common.clock import SystemClock
from slack_common.delivery import DeliveryError, deliver_sync
from slack_common.envelope import contract_envelope
from slack_common.registry import RegistryJsonSerializer, SerializationFailedError, strip_wire_format
from slack_common.settings import SchemaRegistrySettings
from slack_common.testing import FakeProducer, JsonSchemaSerializer


def _deliver(producer: FakeProducer) -> None:
    deliver_sync(producer=producer, topic="t", value=b"v", key=b"k", headers=[("h", b"1")], timeout_seconds=1.0)


def test_deliver_sync_succeeds_when_the_broker_confirms() -> None:
    producer = FakeProducer()
    _deliver(producer)
    assert producer.records[0].value == b"v"
    assert producer.flushes == [1.0]


def test_deliver_sync_raises_on_a_delivery_error_without_content() -> None:
    producer = FakeProducer(mode="error")
    with pytest.raises(DeliveryError, match="_MSG_TIMED_OUT") as info:
        _deliver(producer)
    assert "v" not in str(info.value).replace("delivery", "")


def test_deliver_sync_raises_when_nothing_is_confirmed_in_time() -> None:
    with pytest.raises(DeliveryError, match="not confirmed"):
        _deliver(FakeProducer(mode="hold"))


def test_deliver_sync_raises_when_produce_itself_fails() -> None:
    producer = FakeProducer()
    producer.produce_error = BufferError("queue full")
    with pytest.raises(DeliveryError, match="BufferError"):
        _deliver(producer)


def test_deliver_sync_ignores_a_late_error_object_that_is_none() -> None:
    producer = FakeProducer()
    producer.error = None
    producer.mode = "error"
    _deliver(producer)
    assert len(producer.records) == 1
    assert producer.flushes == [1.0]


def test_contract_envelope_keeps_an_existing_team_id() -> None:
    envelope = {"team_id": "T1", "payload": {"team_id": "T2"}}
    assert contract_envelope(envelope)["team_id"] == "T1"


def test_contract_envelope_copies_the_live_payload_team_id_without_mutating_the_original() -> None:
    envelope = {"payload": {"team_id": "T2", "event": {}}}
    normalized = contract_envelope(envelope)
    assert normalized["team_id"] == "T2"
    assert "team_id" not in envelope


@pytest.mark.parametrize("payload", [{}, {"team_id": ""}, {"team": {"id": "T3"}}, "not-a-mapping", None])
def test_contract_envelope_leaves_other_shapes_to_the_contract_fallback(payload: Any) -> None:
    normalized = contract_envelope({"team_id": "", "payload": payload})
    assert normalized.get("team_id", "") == ""


def test_system_clock_reports_time() -> None:
    clock = SystemClock()
    assert clock.now().tzinfo is not None
    before = clock.monotonic()
    clock.sleep(0)
    assert clock.monotonic() >= before
    assert abs(clock.now().timestamp() - time.time()) < 5


def test_json_schema_serializer_validates_and_passes_through_unknown_topics() -> None:
    serializer = JsonSchemaSerializer(schemas={"a": {"type": "object", "required": ["x"]}})
    assert serializer.serialize(value={"x": 1}, topic="a") == b'{"x": 1}'
    assert serializer.serialize(value={}, topic="other") == b"{}"
    with pytest.raises(SerializationFailedError, match="does not match the schema of a"):
        serializer.serialize(value={}, topic="a")


class _FakeRegistry:
    """Just enough of ``SchemaRegistryClient`` for ``JSONSerializer`` with latest-version lookup."""

    def __init__(self, config: dict[str, str]) -> None:
        self.config = config

    @staticmethod
    def get_latest_version(subject: str) -> Any:
        schema = type("S", (), {"schema_str": '{"type": "object"}'})()
        return type("V", (), {"schema": schema, "subject": subject})()


def test_registry_serializer_builds_one_serializer_per_topic(monkeypatch: pytest.MonkeyPatch) -> None:
    import confluent_kafka.schema_registry as registry_module
    import confluent_kafka.schema_registry.json_schema as json_module

    built: list[Any] = []

    class _Serializer:
        def __init__(self, schema: str, client: Any, conf: dict[str, Any]) -> None:
            built.append((schema, conf))

        @staticmethod
        def __call__(value: dict[str, Any], context: Any) -> bytes | None:
            if value.get("bad"):
                raise SerializationError("invalid")
            return b"framed:" + context.topic.encode() if value else None

    monkeypatch.setattr(registry_module, "SchemaRegistryClient", _FakeRegistry)
    monkeypatch.setattr(json_module, "JSONSerializer", _Serializer)
    serializer = RegistryJsonSerializer(settings=SchemaRegistrySettings(url="http://sr:8081"), topics=["a", "b"])
    assert serializer.serialize(value={"x": 1}, topic="b") == b"framed:b"
    assert [conf["use.latest.version"] for _, conf in built] == [True, True]
    with pytest.raises(ValueError, match="no bytes"):
        serializer.serialize(value={}, topic="a")
    with pytest.raises(SerializationFailedError, match="registered schema of a"):
        serializer.serialize(value={"bad": True}, topic="a")


def test_strip_wire_format_drops_the_magic_byte_and_schema_id() -> None:
    assert strip_wire_format(b"\x00\x00\x00\x00\x2a" + b'{"a": 1}') == b'{"a": 1}'


@pytest.mark.parametrize("value", [b'{"a": 1}', b"", b"\x00\x00\x00\x00\x2a"])
def test_strip_wire_format_leaves_unframed_or_empty_values_alone(value: bytes) -> None:
    assert strip_wire_format(value) == value
