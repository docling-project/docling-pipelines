# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Kafka producer and consumer builders and header helpers shared by the Slack services.

The configuration follows the ingest worker's security settings (see :mod:`slack_common.settings`). Nothing here
imports ``docpipe``: the answerer publishes its own dead-letter records with these builders.
"""

from collections.abc import Mapping
from typing import Any, cast

from confluent_kafka import Consumer, Producer

from slack_common.ports import ConsumerPort, Headers, MessagePort, ProducerPort
from slack_common.settings import KafkaSettings


def producer_config(
    *, settings: KafkaSettings, overrides: Mapping[str, Any] | None = None, client_id: str = ""
) -> dict[str, Any]:
    """Return an idempotent, ``acks=all`` producer configuration; ``overrides`` win over the defaults."""
    config: dict[str, Any] = {
        "bootstrap.servers": settings.bootstrap_servers,
        "acks": "all",
        "enable.idempotence": True,
    }
    if client_id:
        config["client.id"] = client_id
    config.update(settings.security_config())
    config.update(overrides or {})
    return config


def consumer_config(
    *, settings: KafkaSettings, group_id: str, overrides: Mapping[str, Any] | None = None, client_id: str = ""
) -> dict[str, Any]:
    """Return a manual-commit consumer configuration for ``group_id``; ``overrides`` win over the defaults."""
    config: dict[str, Any] = {
        "bootstrap.servers": settings.bootstrap_servers,
        "group.id": group_id,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "partition.assignment.strategy": "cooperative-sticky",
    }
    if client_id:
        config["client.id"] = client_id
    config.update(settings.security_config())
    config.update(overrides or {})
    return config


def build_producer(*, config: Mapping[str, Any]) -> ProducerPort:
    """Create a real producer from a configuration built by :func:`producer_config`."""
    return cast(ProducerPort, Producer(dict(config)))


def build_consumer(*, config: Mapping[str, Any]) -> ConsumerPort:
    """Create a real consumer from a configuration built by :func:`consumer_config`."""
    return cast(ConsumerPort, Consumer(dict(config)))


def decode_headers(message: MessagePort) -> dict[str, str]:
    """Return the message headers as a dict of text values (the last duplicate wins; undecodable bytes are replaced)."""
    decoded: dict[str, str] = {}
    for name, value in message.headers() or []:
        if value is None:
            decoded[name] = ""
        elif isinstance(value, bytes):
            decoded[name] = value.decode("utf-8", errors="replace")
        else:
            decoded[name] = value
    return decoded


def encode_headers(headers: Mapping[str, str]) -> Headers:
    """Return Kafka headers (name, UTF-8 bytes) for a mapping of text values, in insertion order."""
    return [(name, value.encode("utf-8")) for name, value in headers.items()]


def as_bytes(value: bytes | str | None) -> bytes | None:
    """Return a record value or key as bytes."""
    if isinstance(value, str):
        return value.encode("utf-8")
    return value


def error_code_name(error: Any) -> str:
    """Return a short, content-free description of a Kafka error for logs."""
    try:
        return str(error.name())
    except AttributeError:
        return type(error).__name__
