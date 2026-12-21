# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Synchronous, confirmed delivery of one record: produce, flush, and verify the delivery callback ran cleanly."""

from typing import Any

from slack_common.kafka import error_code_name
from slack_common.ports import Headers, ProducerPort


class DeliveryError(RuntimeError):
    """A record could not be confirmed as delivered. The message holds only a short error name, never content."""


def deliver_sync(
    *,
    producer: ProducerPort,
    topic: str,
    value: bytes | None,
    key: bytes | str | None,
    headers: Headers | None = None,
    timeout_seconds: float,
) -> None:
    """Produce one record and wait until the broker confirms it.

    Raises:
        DeliveryError: ``produce`` failed, the delivery callback reported an error, or nothing was confirmed within
            ``timeout_seconds``.
    """
    outcome: dict[str, Any] = {"done": False, "error": None}

    def _on_delivery(error: Any, message: Any) -> None:
        del message
        outcome["done"] = True
        outcome["error"] = error

    try:
        producer.produce(topic, value=value, key=key, headers=headers, on_delivery=_on_delivery)
    except (BufferError, ValueError, RuntimeError) as error:
        msg = f"produce to {topic} failed: {type(error).__name__}"
        raise DeliveryError(msg) from error
    remaining = producer.flush(timeout_seconds)
    if outcome["error"] is not None:
        msg = f"delivery to {topic} failed: {error_code_name(outcome['error'])}"
        raise DeliveryError(msg)
    if remaining > 0 or not outcome["done"]:
        msg = f"delivery to {topic} was not confirmed within {timeout_seconds:g} seconds"
        raise DeliveryError(msg)
