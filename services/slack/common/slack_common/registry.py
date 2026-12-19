# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""JSON values framed with the schema registered in Schema Registry (the router's input and question topics)."""

from collections.abc import Mapping
from typing import Any, Protocol

from slack_common.settings import SchemaRegistrySettings

WIRE_FORMAT_MAGIC_BYTE = 0
WIRE_FORMAT_HEADER_BYTES = 5


def strip_wire_format(value: bytes) -> bytes:
    """Return the JSON body of a Schema Registry framed value (magic byte and schema id), or ``value`` unchanged.

    The router produces ``slack.questions`` in the Confluent wire format, so a consumer of that topic must drop the
    five-byte header before parsing. A JSON text never starts with a NUL byte, so the check is unambiguous.
    """
    if len(value) > WIRE_FORMAT_HEADER_BYTES and value[0] == WIRE_FORMAT_MAGIC_BYTE:
        return value[WIRE_FORMAT_HEADER_BYTES:]
    return value


class SerializationFailedError(ValueError):
    """A value does not match its registered schema, so it must not be produced (the message holds no content)."""


class ValueSerializer(Protocol):
    """Turn a JSON-compatible mapping into the bytes produced to ``topic``."""

    def serialize(self, *, value: Mapping[str, Any], topic: str) -> bytes:
        """Return the record value for ``topic``; raises when ``value`` does not match the registered schema."""
        ...


class RegistryJsonSerializer:
    """Serialize against the latest schema registered for ``<topic>-value`` (Confluent wire format)."""

    def __init__(self, *, settings: SchemaRegistrySettings, topics: list[str]) -> None:
        from confluent_kafka.schema_registry import SchemaRegistryClient
        from confluent_kafka.schema_registry.json_schema import JSONSerializer

        client = SchemaRegistryClient(settings.client_config())
        self._serializers = {
            topic: JSONSerializer(
                client.get_latest_version(f"{topic}-value").schema.schema_str,
                client,
                conf={"auto.register.schemas": False, "use.latest.version": True},
            )
            for topic in topics
        }

    def serialize(self, *, value: Mapping[str, Any], topic: str) -> bytes:
        """Validate ``value`` against the registered schema of ``topic`` and return the framed bytes."""
        from confluent_kafka.serialization import MessageField, SerializationContext, SerializationError

        try:
            framed = self._serializers[topic](dict(value), SerializationContext(topic, MessageField.VALUE))
        except SerializationError as error:
            msg = f"value does not match the registered schema of {topic}"
            raise SerializationFailedError(msg) from error
        if framed is None:
            msg = f"serializer returned no bytes for {topic}"
            raise ValueError(msg)
        return bytes(framed)
