# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.3: producer and consumer builders."""

import socket

from confluent_kafka import Consumer, Producer

from slack_common.kafka import (
    as_bytes,
    build_consumer,
    build_producer,
    consumer_config,
    decode_headers,
    encode_headers,
    error_code_name,
    producer_config,
)
from slack_common.settings import KafkaSettings
from slack_common.testing import FakeKafkaError, FakeMessage


def _unreachable_bootstrap() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"127.0.0.1:{sock.getsockname()[1]}"


def _settings(**overrides: str) -> KafkaSettings:
    return KafkaSettings(bootstrap_servers="broker:9092", **overrides)


def test_producer_config_is_idempotent_acks_all_with_security_and_overrides() -> None:
    settings = _settings(security_protocol="SASL_SSL", sasl_username="u", sasl_password="p", ssl_ca_location="/ca")
    config = producer_config(settings=settings, overrides={"message.timeout.ms": 2000}, client_id="bridge")
    assert config["acks"] == "all"
    assert config["enable.idempotence"] is True
    assert config["bootstrap.servers"] == "broker:9092"
    assert config["security.protocol"] == "SASL_SSL"
    assert config["sasl.username"] == "u"
    assert config["message.timeout.ms"] == 2000
    assert config["client.id"] == "bridge"
    assert producer_config(settings=_settings(), overrides={"acks": "1"})["acks"] == "1"


def test_consumer_config_commits_manually_and_uses_the_group() -> None:
    config = consumer_config(settings=_settings(), group_id="slack-router", overrides={"max.poll.interval.ms": 1})
    assert config["group.id"] == "slack-router"
    assert config["enable.auto.commit"] is False
    assert config["enable.auto.offset.store"] is False
    assert config["auto.offset.reset"] == "earliest"
    assert config["partition.assignment.strategy"] == "cooperative-sticky"
    assert config["max.poll.interval.ms"] == 1
    assert "client.id" not in config
    assert consumer_config(settings=_settings(), group_id="g", client_id="c")["client.id"] == "c"


def test_builders_create_real_clients_without_a_broker() -> None:
    bootstrap = _unreachable_bootstrap()
    settings = KafkaSettings(bootstrap_servers=bootstrap)
    producer = build_producer(config=producer_config(settings=settings, overrides={"message.timeout.ms": 2000}))
    consumer = build_consumer(config=consumer_config(settings=settings, group_id="slack-router"))
    assert isinstance(producer, Producer)
    assert isinstance(consumer, Consumer)
    consumer.close()


def test_header_helpers_round_trip() -> None:
    encoded = encode_headers({"a": "x", "b": "caf\u00e9"})
    assert encoded == [("a", b"x"), ("b", "caf\u00e9".encode())]
    message = FakeMessage(
        topic_name="t", header_list=[("a", b"x"), ("n", None), ("s", "text"), ("bad", b"\xff"), ("a", b"y")]
    )
    assert decode_headers(message) == {"a": "y", "n": "", "s": "text", "bad": "\ufffd"}
    assert decode_headers(FakeMessage(topic_name="t", header_list=[])) == {}


def test_as_bytes_and_error_code_name() -> None:
    assert as_bytes("a") == b"a"
    assert as_bytes(b"a") == b"a"
    assert as_bytes(None) is None
    assert error_code_name(FakeKafkaError(error_name="_ALL_BROKERS_DOWN")) == "_ALL_BROKERS_DOWN"
    assert error_code_name(RuntimeError("secret")) == "RuntimeError"
