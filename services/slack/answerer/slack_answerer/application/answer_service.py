# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Core application service for processing questions and generating answers."""

import json
import logging
import uuid
from contextlib import AbstractContextManager

from slack_answerer.application.prompt_builder import PromptBudgetBuilder
from slack_answerer.domain.exceptions import (
    IneligibleChannelTypeError,
    MalformedChannelIdError,
)
from slack_answerer.domain.models import (
    ANSWERABLE_CHANNEL_TYPES,
    CHANNEL_ID_PATTERN,
    REPLYABLE_CONVERSATION_ID_PATTERN,
    QuestionEvent,
    ReplyKind,
)
from slack_answerer.domain.ports import (
    LLMClientPort,
    QueryEmbedderPort,
    QuestionDLQPublisherPort,
    QuestionLeasePort,
    SlackClientPort,
    VectorReadPort,
)
from slack_common.error_sanitizer import ErrorSanitizer
from slack_common.metrics import MetricsRegistry
from slack_common.ports import MessagePort
from slack_common.registry import strip_wire_format
from slack_common.timing import stage_timer

logger = logging.getLogger(__name__)

INELIGIBLE_CHANNEL_REPLY = "I can only answer questions in public or private channels."
WEAK_RETRIEVAL_REPLY = "I do not have enough indexed messages in this channel to answer your question."


class AnswerService:
    """Orchestrates question intake, lease management, retrieval, LLM synthesis, and reply posting."""

    def __init__(
        self,
        *,
        vector_reader: VectorReadPort,
        query_embedder: QueryEmbedderPort,
        lease_port: QuestionLeasePort,
        slack_client: SlackClientPort,
        dlq_publisher: QuestionDLQPublisherPort,
        llm: LLMClientPort,
        collection: str = "slack_messages",
        holder_id: str = "slack-answerer-1",
        lease_ttl_seconds: float = 120.0,
        min_score: float = 0.5,
        top_k: int = 5,
        max_retries: int = 3,
        prompt_builder: PromptBudgetBuilder | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        """Initialize the answer service with its required ports and configuration."""
        self._vector_reader = vector_reader
        self._query_embedder = query_embedder
        self._lease_port = lease_port
        self._slack_client = slack_client
        self._dlq_publisher = dlq_publisher
        self._llm = llm
        self._collection = collection
        self._holder_id = holder_id
        self._lease_ttl = lease_ttl_seconds
        self._min_score = min_score
        self._top_k = top_k
        self._max_retries = max(1, max_retries)
        self._prompt_builder = prompt_builder or PromptBudgetBuilder()
        self._metrics = metrics or MetricsRegistry()

    def handle_question_record(self, *, message: MessagePort) -> bool:
        """Process a single Kafka record from ``slack.questions``. Returns True if safe to commit."""
        raw_val = message.value()
        if raw_val is None:
            logger.warning("Received null value on slack.questions")
            return True

        if isinstance(raw_val, bytes):
            text_val = strip_wire_format(raw_val).decode("utf-8", errors="replace")
        else:
            text_val = str(raw_val)

        try:
            data = json.loads(text_val)
            event = QuestionEvent.from_dict(data)
        except Exception as exc:
            logger.error("Failed parsing QuestionEvent from record: %s", ErrorSanitizer.sanitize_message(exc))
            self._dlq_publisher.publish_dlq(
                message=message,
                error_class=type(exc).__name__,
                error_message=str(exc),
            )
            return True

        correlation_id = str(uuid.uuid4())[:8]
        is_ineligible = event.channel_type not in ANSWERABLE_CHANNEL_TYPES

        # 1. Fail-closed channel checks before taking a lease, adding a reaction, or embedding
        if is_ineligible:
            if not REPLYABLE_CONVERSATION_ID_PATTERN.match(event.channel_id):
                logger.error("Question event has an ineligible channel_type and no usable channel_id; dead-lettering")
                self._dlq_publisher.publish_dlq(
                    message=message,
                    error_class="MalformedChannelIdError",
                    error_message="Question event has an ineligible channel_type and no usable channel_id",
                )
                return True
        elif not CHANNEL_ID_PATTERN.match(event.channel_id):
            logger.error("Malformed channel_id on question event; dead-lettering")
            self._dlq_publisher.publish_dlq(
                message=message,
                error_class="MalformedChannelIdError",
                error_message="Question event channel_id does not match the expected pattern",
            )
            return True

        # 2. Acquire lease, verify correlation, and post refusal or answer inside bounded retries.
        # Lease completion runs strictly AFTER reply posting breaks out of the retry loop so a DB error
        # during complete() can never trigger a second Slack reply.
        lease_acquired = False
        reply_posted = False
        reacted = False
        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            try:
                if not lease_acquired:
                    with self._stage("lease"):
                        acquired = self._lease_port.acquire(
                            team_id=event.team_id,
                            channel_id=event.channel_id,
                            message_ts=event.message_ts,
                            holder=self._holder_id,
                            ttl_seconds=self._lease_ttl,
                        )
                    if not acquired:
                        logger.info(
                            "Lease for question %s:%s:%s already held or completed; skipping",
                            event.team_id,
                            event.channel_id,
                            event.message_ts,
                        )
                        return True
                    lease_acquired = True
                else:
                    self._heartbeat_best_effort(event=event)

                # On reclaim of an expired lease (or retry), verify if a correlated reply already exists
                if self._slack_client.has_correlated_reply(
                    channel_id=event.channel_id,
                    thread_ts=event.thread_ts or event.message_ts,
                    question_ts=event.message_ts,
                ):
                    logger.info("Correlated reply already exists for %s; completing lease", event.message_ts)
                    reply_posted = True
                    break

                if is_ineligible:
                    logger.info("Question from an ineligible channel_type received; posting refusal reply")
                    with self._stage("post"):
                        self._slack_client.post_reply(
                            channel_id=event.channel_id,
                            thread_ts=event.thread_ts or event.message_ts,
                            text=INELIGIBLE_CHANNEL_REPLY,
                            question_ts=event.message_ts,
                            reply_kind=ReplyKind.REFUSAL,
                        )
                    reply_posted = True
                    break

                if not reacted:
                    self._slack_client.add_reaction(
                        channel_id=event.channel_id,
                        timestamp=event.message_ts,
                        name="eyes",
                    )
                    reacted = True

                self._answer_question(event=event)
                reply_posted = True
                break
            except (IneligibleChannelTypeError, MalformedChannelIdError):
                raise
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Attempt %d/%d answering question %s failed: %s",
                    attempt,
                    self._max_retries,
                    event.message_ts,
                    ErrorSanitizer.sanitize_message(exc),
                )

        if reply_posted:
            self._complete_lease_best_effort(event=event)
            return True

        assert last_error is not None
        logger.error(
            "Exhausted %d retries for question %s; publishing to DLQ (correlation_id=%s)",
            self._max_retries,
            event.message_ts,
            correlation_id,
        )
        self._handle_failure(
            message=message,
            event=event,
            error=last_error,
            correlation_id=correlation_id,
            lease_acquired=lease_acquired,
        )
        return True

    def _answer_question(self, *, event: QuestionEvent) -> None:
        """Perform vector retrieval, prompt building, LLM synthesis, and posting."""
        with self._stage("retrieve"):
            vector = self._query_embedder.embed(text=event.question_text)
            chunks = self._vector_reader.search(
                collection=self._collection,
                channel_id=event.channel_id,
                vector=vector,
                top_k=self._top_k,
                min_score=self._min_score,
            )

        # Weak retrieval check
        if not chunks:
            logger.info("No relevant chunks found above min_score %g; abstaining", self._min_score)
            with self._stage("post"):
                self._slack_client.post_reply(
                    channel_id=event.channel_id,
                    thread_ts=event.thread_ts or event.message_ts,
                    text=WEAK_RETRIEVAL_REPLY,
                    question_ts=event.message_ts,
                    reply_kind=ReplyKind.ANSWER,
                )
            return

        with self._stage("thread_context"):
            thread_ctx = self._slack_client.get_thread_context(
                channel_id=event.channel_id,
                thread_ts=event.thread_ts or event.message_ts,
                question_ts=event.message_ts,
            )

        prompt = self._prompt_builder.build_prompt(
            question=event.question_text,
            retrieved_chunks=chunks,
            thread_context=thread_ctx,
        )

        # Renew lease before potentially slow LLM synthesis
        self._heartbeat_best_effort(event=event)

        # Call inference port
        with self._stage("synthesize"):
            if hasattr(self._llm, "generate"):
                answer_text = str(self._llm.generate(prompt=prompt)).strip()
            elif hasattr(self._llm, "chat"):
                answer_text = str(self._llm.chat(messages=[{"role": "user", "content": prompt}])).strip()
            elif callable(self._llm):
                answer_text = str(self._llm(prompt)).strip()
            else:
                msg = f"LLM client {type(self._llm).__name__} does not implement inference"
                raise RuntimeError(msg)

        with self._stage("post"):
            self._slack_client.post_reply(
                channel_id=event.channel_id,
                thread_ts=event.thread_ts or event.message_ts,
                text=answer_text,
                question_ts=event.message_ts,
                reply_kind=ReplyKind.ANSWER,
            )

    def _heartbeat_best_effort(self, *, event: QuestionEvent) -> None:
        """Extend the active lease TTL; errors are logged without aborting in-progress work."""
        try:
            self._lease_port.heartbeat(
                team_id=event.team_id,
                channel_id=event.channel_id,
                message_ts=event.message_ts,
                holder=self._holder_id,
                ttl_seconds=self._lease_ttl,
            )
        except Exception as exc:
            logger.warning(
                "Lease heartbeat failed for %s: %s",
                event.message_ts,
                ErrorSanitizer.sanitize_message(exc),
            )

    def _complete_lease_best_effort(self, *, event: QuestionEvent) -> None:
        """Mark the lease completed after a reply was already posted; never raises to avoid duplicate replies."""
        try:
            self._lease_port.complete(
                team_id=event.team_id,
                channel_id=event.channel_id,
                message_ts=event.message_ts,
                holder=self._holder_id,
            )
        except Exception as exc:
            logger.warning(
                "Lease completion failed after reply was posted for %s (correlated metadata guards dedup): %s",
                event.message_ts,
                ErrorSanitizer.sanitize_message(exc),
            )

    def _stage(self, stage: str) -> AbstractContextManager[None]:
        """Time one stage of answering into ``slack_stage_duration_seconds``."""
        return stage_timer(metrics=self._metrics, service="answerer", stage=stage)

    def _handle_failure(
        self,
        *,
        message: MessagePort,
        event: QuestionEvent,
        error: Exception,
        correlation_id: str,
        lease_acquired: bool,
    ) -> None:
        """Publish failure to DLQ, post generic apology (only when lease is held), and complete lease."""
        self._dlq_publisher.publish_dlq(
            message=message,
            error_class=type(error).__name__,
            error_message=str(error),
        )

        if not lease_acquired:
            # Never post an apology without holding the durable lease; DLQ preserves the question for replay.
            return

        apology_text = (
            f"I encountered an unexpected error while answering your question (correlation ID: {correlation_id}). "
            "Please try asking again."
        )

        try:
            self._slack_client.post_reply(
                channel_id=event.channel_id,
                thread_ts=event.thread_ts or event.message_ts,
                text=apology_text,
                question_ts=event.message_ts,
                reply_kind=ReplyKind.APOLOGY,
            )
        except Exception as exc:
            logger.debug("Failed posting apology message: %s", type(exc).__name__)

        self._complete_lease_best_effort(event=event)
