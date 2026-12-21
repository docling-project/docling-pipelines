# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Dead-letter publisher for unanswerable records on slack.questions."""

import logging
from datetime import UTC, datetime

from slack_answerer.domain.exceptions import DLQPublishError
from slack_answerer.domain.ports import QuestionDLQPublisherPort
from slack_common.delivery import DeliveryError, deliver_sync
from slack_common.error_sanitizer import ErrorSanitizer
from slack_common.kafka import as_bytes, encode_headers
from slack_common.ports import MessagePort, ProducerPort
from slack_kafka_contracts.constants import TOPIC_SLACK_QUESTIONS_DLQ

logger = logging.getLogger(__name__)

DELIVERY_TIMEOUT_SECONDS = 5.0


class QuestionDLQPublisher(QuestionDLQPublisherPort):
    """Publishes unprocessable question records to ``slack.questions.dlq`` with sanitized headers."""

    def __init__(
        self,
        *,
        producer: ProducerPort,
        dlq_topic: str = TOPIC_SLACK_QUESTIONS_DLQ,
        sanitizer: ErrorSanitizer | None = None,
    ) -> None:
        """Initialize the DLQ publisher."""
        self._producer = producer
        self._dlq_topic = dlq_topic
        self._sanitizer = sanitizer or ErrorSanitizer()

    def publish_dlq(
        self,
        *,
        message: MessagePort,
        error_class: str,
        error_message: str,
    ) -> None:
        """Publish original bytes and key to the DLQ topic with the six mandatory ``x-`` headers.

        Args:
            message: Original Kafka message consumed from ``slack.questions``.
            error_class: Exception class name describing the failure.
            error_message: Raw error detail (sanitized before being placed in ``x-error-message``).

        Raises:
            DLQPublishError: When synchronous Kafka delivery fails or times out.
        """
        error_class = error_class or "AnswererError"
        sanitized_msg = self._sanitizer.sanitize_text(text=error_message) or f"{error_class}: error details withheld"
        now_str = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        headers_dict = {
            "x-source-topic": str(message.topic() or ""),
            "x-source-partition": str(message.partition() if message.partition() is not None else 0),
            "x-source-offset": str(message.offset() if message.offset() is not None else 0),
            "x-failed-at": now_str,
            "x-error-class": error_class,
            "x-error-message": sanitized_msg,
        }

        raw_key = as_bytes(message.key())
        raw_val = as_bytes(message.value())

        try:
            deliver_sync(
                producer=self._producer,
                topic=self._dlq_topic,
                value=raw_val,
                key=raw_key,
                headers=encode_headers(headers_dict),
                timeout_seconds=DELIVERY_TIMEOUT_SECONDS,
            )
        except DeliveryError as exc:
            # DeliveryError text holds only the topic and a short error name, never record content.
            logger.error("DLQ publication to %s failed: %s", self._dlq_topic, exc)
            msg = f"Failed publishing to DLQ topic {self._dlq_topic}: {exc}"
            raise DLQPublishError(msg) from exc

        logger.info(
            "Published record from %s[%s]@%s to DLQ topic %s (error_class=%s)",
            message.topic(),
            message.partition(),
            message.offset(),
            self._dlq_topic,
            error_class,
        )
