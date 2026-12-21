# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the AnswerService handling question lifecycle, leases, reactions, and DLQ."""

import json
from collections.abc import Sequence
from typing import Any

import pytest

from slack_answerer.adapters.dlq_publisher import QuestionDLQPublisher
from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.application.answer_service import (
    INELIGIBLE_CHANNEL_REPLY,
    WEAK_RETRIEVAL_REPLY,
    AnswerService,
)
from slack_answerer.domain.models import (
    LeaseState,
    ReplyKind,
    RetrievedChunk,
    ThreadContext,
    ThreadMessage,
)
from slack_common.testing import FakeMessage, FakeProducer


class FakeVectorReader:
    """Fake VectorReadPort."""

    def __init__(self, *, chunks: list[RetrievedChunk] | None = None) -> None:
        self.chunks = chunks if chunks is not None else []
        self.searches: list[dict[str, Any]] = []

    def search(
        self,
        *,
        collection: str,
        channel_id: str,
        vector: Sequence[float],
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[RetrievedChunk]:
        """Record search call and return chunks."""
        self.searches.append(
            {
                "collection": collection,
                "channel_id": channel_id,
                "vector": vector,
                "top_k": top_k,
                "min_score": min_score,
            }
        )
        return self.chunks


class FakeQueryEmbedder:
    """Fake QueryEmbedderPort."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def embed(self, *, text: str) -> list[float]:
        """Record embed call and return dummy vector."""
        self.calls.append(text)
        return [0.1, 0.2, 0.3]


class FakeSlackClient:
    """Fake SlackClientPort."""

    def __init__(self, *, has_correlated: bool = False) -> None:
        self.reactions: list[dict[str, str]] = []
        self.posted_replies: list[dict[str, Any]] = []
        self.has_correlated = has_correlated
        self.raise_on_post: Exception | None = None

    def add_reaction(self, *, channel_id: str, timestamp: str, name: str = "eyes") -> None:
        """Record reaction."""
        self.reactions.append({"channel_id": channel_id, "timestamp": timestamp, "name": name})

    def get_thread_context(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        question_ts: str,
        window_seconds: float = 1800.0,
        max_messages: int = 50,
        max_pages: int = 5,
    ) -> ThreadContext:
        """Return dummy thread context."""
        return ThreadContext(
            parent=ThreadMessage(user_id="U_PARENT", text="Thread root", ts=thread_ts),
            replies=[],
            truncated=False,
        )

    def post_reply(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        text: str,
        question_ts: str,
        reply_kind: ReplyKind = ReplyKind.ANSWER,
    ) -> str:
        """Record reply."""
        if self.raise_on_post:
            raise self.raise_on_post
        self.posted_replies.append(
            {
                "channel_id": channel_id,
                "thread_ts": thread_ts,
                "text": text,
                "question_ts": question_ts,
                "reply_kind": reply_kind,
            }
        )
        return "1700000099.000100"

    def has_correlated_reply(self, *, channel_id: str, thread_ts: str, question_ts: str) -> bool:
        """Return scripted correlation result."""
        return self.has_correlated


class FakeLLM:
    """Fake LLM model for synthesis."""

    def __init__(self, *, response: str = "Here is the answer.") -> None:
        self.response = response
        self.prompts: list[str] = []

    def generate(self, *, prompt: str, **kwargs: Any) -> str:
        """Record prompt and return response."""
        self.prompts.append(prompt)
        return self.response


def _make_msg(payload: dict[str, Any]) -> FakeMessage:
    return FakeMessage(
        topic_name="slack.questions",
        partition_number=0,
        offset_number=10,
        key_bytes=b"T1:C1:1700000000.000100",
        value_bytes=json.dumps(payload).encode("utf-8"),
    )


def test_ineligible_channel_type_im_refused_without_retrieval_or_lease() -> None:
    vector_reader = FakeVectorReader()
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)
    llm = FakeLLM()

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=llm,
    )

    msg = _make_msg(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "D0123",
            "channel_type": "im",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "What is docpipe?",
        }
    )

    committed = service.handle_question_record(message=msg)
    assert committed is True
    assert len(slack_client.posted_replies) == 1
    assert INELIGIBLE_CHANNEL_REPLY in slack_client.posted_replies[0]["text"]
    assert len(vector_reader.searches) == 0
    assert len(llm.prompts) == 0

    # Redelivery does not post a duplicate refusal because the refusal is leased and completed
    assert service.handle_question_record(message=msg) is True
    assert len(slack_client.posted_replies) == 1


def test_a_schema_registry_framed_question_record_is_parsed_like_the_router_produces_it() -> None:
    """The router produces slack.questions in the Confluent wire format (magic byte 0 and a 4-byte schema id)."""
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    service = AnswerService(
        vector_reader=FakeVectorReader(),
        query_embedder=FakeQueryEmbedder(),
        lease_port=InMemoryLeaseAdapter(),
        slack_client=slack_client,
        dlq_publisher=QuestionDLQPublisher(producer=producer),
        llm=FakeLLM(),
    )
    body = json.dumps(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "D0123",
            "channel_type": "im",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "What is docpipe?",
        }
    ).encode("utf-8")
    framed = FakeMessage(
        topic_name="slack.questions",
        partition_number=0,
        offset_number=11,
        key_bytes=b"T1:D0123:1700000000.000100",
        value_bytes=b"\x00\x00\x00\x00\x07" + body,
    )

    assert service.handle_question_record(message=framed) is True

    assert len(slack_client.posted_replies) == 1
    assert INELIGIBLE_CHANNEL_REPLY in slack_client.posted_replies[0]["text"]
    assert producer.records == []


def test_malformed_channel_id_dead_lettered() -> None:
    vector_reader = FakeVectorReader()
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)
    llm = FakeLLM()

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=llm,
    )

    msg = _make_msg(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "invalid_channel",
            "channel_type": "channel",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "What is docpipe?",
        }
    )

    committed = service.handle_question_record(message=msg)
    assert committed is True
    assert len(producer.records) == 1
    headers = producer.records[0].header_map()
    assert headers["x-error-class"] == "MalformedChannelIdError"
    assert len(vector_reader.searches) == 0


def test_supported_answer_lifecycle_with_lease_and_reaction() -> None:
    chunk = RetrievedChunk(
        pk="pk1",
        channel_id="C0123ABC",
        message_ts="1700000000.000050",
        thread_ts="1700000000.000050",
        content="Docpipe is a pipeline engine.",
        permalink="https://slack.com/archives/C0123ABC/p1700000000000050",
        score=0.92,
    )
    vector_reader = FakeVectorReader(chunks=[chunk])
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)
    llm = FakeLLM(response="Docpipe is a pipeline engine for document extraction.")

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=llm,
    )

    msg = _make_msg(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "C0123ABC",
            "channel_type": "channel",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "What is docpipe?",
        }
    )

    committed = service.handle_question_record(message=msg)
    assert committed is True

    # Immediate acknowledgement reaction was added
    assert len(slack_client.reactions) == 1
    assert slack_client.reactions[0]["name"] == "eyes"

    # LLM was invoked and reply posted
    assert len(llm.prompts) == 1
    assert len(slack_client.posted_replies) == 1
    assert "Docpipe is a pipeline engine" in slack_client.posted_replies[0]["text"]

    # Lease is marked COMPLETED
    lease = lease_port.get(team_id="T1", channel_id="C0123ABC", message_ts="1700000000.000100")
    assert lease is not None
    assert lease.state == LeaseState.COMPLETED

    # Redelivered question finds COMPLETED lease and does not duplicate
    committed_again = service.handle_question_record(message=msg)
    assert committed_again is True
    assert len(slack_client.posted_replies) == 1  # No duplicate post!


def test_weak_retrieval_makes_no_model_call_and_posts_abstention() -> None:
    vector_reader = FakeVectorReader(chunks=[])  # No chunks above min_score
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)
    llm = FakeLLM()

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=llm,
    )

    msg = _make_msg(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "C0123ABC",
            "channel_type": "channel",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "Unknown question with no indexed history",
        }
    )

    committed = service.handle_question_record(message=msg)
    assert committed is True
    assert len(llm.prompts) == 0  # No LLM call!
    assert len(slack_client.posted_replies) == 1
    assert WEAK_RETRIEVAL_REPLY in slack_client.posted_replies[0]["text"]


def test_persistent_failure_dead_letters_and_posts_sanitized_apology() -> None:
    chunk = RetrievedChunk(
        pk="pk1",
        channel_id="C0123ABC",
        message_ts="1700000000.000050",
        thread_ts="1700000000.000050",
        content="Some chunk",
        permalink="https://slack.com/archives/C0123ABC/p1700000000000050",
        score=0.92,
    )
    vector_reader = FakeVectorReader(chunks=[chunk])
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)

    class FailingLLM:
        def generate(self, *, prompt: str) -> str:
            del prompt
            raise ConnectionError("LLM host http://secret.llm.internal:8000/v1 failed /var/run/secret.sock")

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=FailingLLM(),
        max_retries=2,
    )

    msg = _make_msg(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "C0123ABC",
            "channel_type": "channel",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "What is docpipe?",
        }
    )

    committed = service.handle_question_record(message=msg)
    assert committed is True

    # Published to DLQ with sanitized headers
    assert len(producer.records) == 1
    dlq_record = producer.records[0]
    headers = dlq_record.header_map()
    assert headers["x-error-class"] == "ConnectionError"
    assert "http://secret.llm.internal" not in headers["x-error-message"]
    assert "/var/run/secret.sock" not in headers["x-error-message"]

    # Apology was posted
    assert len(slack_client.posted_replies) == 1
    apology = slack_client.posted_replies[0]
    assert apology["reply_kind"] == ReplyKind.APOLOGY
    assert "correlation ID:" in apology["text"]
    assert "secret" not in apology["text"]
    assert "http:" not in apology["text"]


def test_invalid_json_message_value_dead_lettered() -> None:
    vector_reader = FakeVectorReader()
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)
    llm = FakeLLM()

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=llm,
    )

    bad_msg = FakeMessage(
        topic_name="slack.questions",
        partition_number=0,
        offset_number=10,
        key_bytes=b"T1:C1:1700000000.000100",
        value_bytes=b"{invalid_json",
    )

    committed = service.handle_question_record(message=bad_msg)
    assert committed is True
    assert len(producer.records) == 1
    headers = producer.records[0].header_map()
    assert headers["x-error-class"] == "JSONDecodeError"


def test_lease_already_held_by_active_replica_skipped() -> None:
    vector_reader = FakeVectorReader()
    embedder = FakeQueryEmbedder()
    lease_port = InMemoryLeaseAdapter()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    dlq_publisher = QuestionDLQPublisher(producer=producer)
    llm = FakeLLM()

    # Pre-acquire lease for replica-other
    lease_port.acquire(
        team_id="T1", channel_id="C0123ABC", message_ts="1700000000.000100", holder="other", ttl_seconds=100.0
    )

    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=embedder,
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=llm,
    )

    msg = _make_msg(
        {
            "schema_version": 1,
            "team_id": "T1",
            "channel_id": "C0123ABC",
            "channel_type": "channel",
            "user_id": "U1",
            "message_ts": "1700000000.000100",
            "thread_ts": "1700000000.000100",
            "question_text": "What is docpipe?",
        }
    )

    committed = service.handle_question_record(message=msg)
    assert committed is True
    assert len(slack_client.posted_replies) == 0


def test_dlq_publisher_delivery_failure_raises() -> None:
    failing_producer = FakeProducer(mode="error")
    publisher = QuestionDLQPublisher(producer=failing_producer)
    msg = FakeMessage(
        topic_name="slack.questions", partition_number=0, offset_number=1, key_bytes=b"k", value_bytes=b"v"
    )

    from slack_answerer.domain.exceptions import DLQPublishError

    with pytest.raises(DLQPublishError):
        publisher.publish_dlq(message=msg, error_class="TestError", error_message="msg")

    # Also test produce_error
    failing_producer.produce_error = RuntimeError("produce failed")
    with pytest.raises(DLQPublishError):
        publisher.publish_dlq(message=msg, error_class="TestError", error_message="msg")


def _fail_closed_service() -> tuple[
    AnswerService, FakeVectorReader, FakeSlackClient, FakeProducer, InMemoryLeaseAdapter
]:
    vector_reader = FakeVectorReader()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    lease_port = InMemoryLeaseAdapter()
    service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=FakeQueryEmbedder(),
        lease_port=lease_port,
        slack_client=slack_client,
        dlq_publisher=QuestionDLQPublisher(producer=producer),
        llm=FakeLLM(),
    )
    return service, vector_reader, slack_client, producer, lease_port


def _event(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": 1,
        "team_id": "T1",
        "channel_id": "C0123ABC",
        "channel_type": "channel",
        "user_id": "U1",
        "message_ts": "1700000000.000100",
        "thread_ts": "1700000000.000100",
        "question_text": "What is docpipe?",
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize("channel_type", ["", "unknown", "mpim", "Channel"])
def test_a_channel_type_that_is_not_channel_or_group_is_refused_without_retrieval(channel_type: str) -> None:
    service, vector_reader, slack_client, producer, lease_port = _fail_closed_service()

    committed = service.handle_question_record(message=_make_msg(_event(channel_type=channel_type)))

    assert committed is True
    assert vector_reader.searches == []
    assert [reply["text"] for reply in slack_client.posted_replies] == [INELIGIBLE_CHANNEL_REPLY]
    assert slack_client.posted_replies[0]["reply_kind"] == ReplyKind.REFUSAL
    assert slack_client.reactions == []
    assert producer.records == []
    # Refusal completes its lease so redeliveries cannot duplicate the refusal message
    assert (
        lease_port.acquire(
            team_id="T1", channel_id="C0123ABC", message_ts="1700000000.000100", holder="h", ttl_seconds=5
        )
        is False
    )


@pytest.mark.parametrize("channel_type", ["channel", "group", "im", ""])
def test_an_event_without_a_channel_id_is_dead_lettered_and_never_retrieved(channel_type: str) -> None:
    service, vector_reader, slack_client, producer, _ = _fail_closed_service()

    committed = service.handle_question_record(message=_make_msg(_event(channel_id="", channel_type=channel_type)))

    assert committed is True
    assert vector_reader.searches == []
    assert slack_client.posted_replies == []
    assert slack_client.reactions == []
    assert producer.records[0].header_map()["x-error-class"] == "MalformedChannelIdError"


@pytest.mark.parametrize("channel_id", ["C0123' || true", "c0123abc", "D0123ABC", "C", "CABC DEF", "C0123\nC9"])
def test_a_malformed_channel_id_is_dead_lettered_before_lease_reaction_or_embedding(channel_id: str) -> None:
    service, vector_reader, slack_client, producer, lease_port = _fail_closed_service()

    committed = service.handle_question_record(message=_make_msg(_event(channel_id=channel_id)))

    assert committed is True
    assert vector_reader.searches == []
    assert slack_client.reactions == []
    assert slack_client.posted_replies == []
    assert producer.records[0].header_map()["x-error-class"] == "MalformedChannelIdError"
    assert channel_id not in producer.records[0].header_map()["x-error-message"]
    assert lease_port.acquire(
        team_id="T1", channel_id=channel_id, message_ts="1700000000.000100", holder="h", ttl_seconds=5
    )


def test_a_dead_letter_flush_timeout_is_a_failed_publication_not_a_confirmation() -> None:
    from slack_answerer.domain.exceptions import DLQPublishError

    producer = FakeProducer(mode="hold")
    publisher = QuestionDLQPublisher(producer=producer)
    msg = FakeMessage(topic_name="slack.questions", offset_number=1, key_bytes=b"k", value_bytes=b"v")

    with pytest.raises(DLQPublishError, match="not confirmed"):
        publisher.publish_dlq(message=msg, error_class="TestError", error_message="msg")


def test_an_empty_error_message_is_published_with_a_fixed_fallback_and_no_raw_exception_text() -> None:
    producer = FakeProducer()
    publisher = QuestionDLQPublisher(producer=producer)
    msg = FakeMessage(topic_name="slack.questions", offset_number=1, key_bytes=b"k", value_bytes=b"v")

    publisher.publish_dlq(message=msg, error_class="BoomError", error_message="")
    publisher.publish_dlq(message=msg, error_class="", error_message="   ")

    first, second = (record.header_map() for record in producer.records)
    assert first["x-error-message"] == "BoomError: error details withheld"
    assert second["x-error-class"] == "AnswererError"
    assert second["x-error-message"] == "AnswererError: error details withheld"


def test_a_failed_dead_letter_publication_logs_no_raw_exception_text(caplog: pytest.LogCaptureFixture) -> None:
    from slack_answerer.domain.exceptions import DLQPublishError

    producer = FakeProducer()
    producer.produce_error = RuntimeError("secret-host.internal:9092 refused")
    publisher = QuestionDLQPublisher(producer=producer)
    msg = FakeMessage(topic_name="slack.questions", offset_number=1, key_bytes=b"k", value_bytes=b"v")

    with caplog.at_level("DEBUG"), pytest.raises(DLQPublishError):
        publisher.publish_dlq(message=msg, error_class="TestError", error_message="msg")

    assert "secret-host.internal" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_complete_failure_after_post_reply_does_not_duplicate_reply_or_apology() -> None:
    from slack_answerer.domain.exceptions import LeaseAcquisitionError

    class FailingCompleteLease(InMemoryLeaseAdapter):
        def complete(self, *, team_id: str, channel_id: str, message_ts: str, holder: str) -> bool:
            del team_id, channel_id, message_ts, holder
            raise LeaseAcquisitionError("postgres connection dropped")

    chunk = RetrievedChunk(
        pk="pk1",
        channel_id="C0123ABC",
        message_ts="1700000000.000050",
        thread_ts="1700000000.000050",
        content="Docpipe info",
        permalink="https://slack.com/archives/C0123ABC/p1700000000000050",
        score=0.9,
    )
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    service = AnswerService(
        vector_reader=FakeVectorReader(chunks=[chunk]),
        query_embedder=FakeQueryEmbedder(),
        lease_port=FailingCompleteLease(),
        slack_client=slack_client,
        dlq_publisher=QuestionDLQPublisher(producer=producer),
        llm=FakeLLM(response="Single answer"),
        max_retries=3,
    )

    assert service.handle_question_record(message=_make_msg(_event())) is True
    assert len(slack_client.posted_replies) == 1
    assert slack_client.posted_replies[0]["reply_kind"] == ReplyKind.ANSWER
    assert producer.records == []


def test_lease_acquire_outage_retries_then_dead_letters_without_unleased_apology() -> None:
    from slack_answerer.domain.exceptions import LeaseAcquisitionError

    class FailingAcquireLease(InMemoryLeaseAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.attempts = 0

        def acquire(
            self,
            *,
            team_id: str,
            channel_id: str,
            message_ts: str,
            holder: str,
            ttl_seconds: float,
        ) -> bool:
            del team_id, channel_id, message_ts, holder, ttl_seconds
            self.attempts += 1
            raise LeaseAcquisitionError("postgres unreachable")

    leases = FailingAcquireLease()
    slack_client = FakeSlackClient()
    producer = FakeProducer()
    service = AnswerService(
        vector_reader=FakeVectorReader(),
        query_embedder=FakeQueryEmbedder(),
        lease_port=leases,
        slack_client=slack_client,
        dlq_publisher=QuestionDLQPublisher(producer=producer),
        llm=FakeLLM(),
        max_retries=3,
    )

    assert service.handle_question_record(message=_make_msg(_event())) is True
    assert leases.attempts == 3
    assert len(producer.records) == 1
    assert producer.records[0].header_map()["x-error-class"] == "LeaseAcquisitionError"
    assert slack_client.posted_replies == []


def test_heartbeat_is_called_before_llm_synthesis_and_on_retries() -> None:
    class TrackingLease(InMemoryLeaseAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.heartbeats = 0

        def heartbeat(
            self,
            *,
            team_id: str,
            channel_id: str,
            message_ts: str,
            holder: str,
            ttl_seconds: float,
        ) -> bool:
            self.heartbeats += 1
            return super().heartbeat(
                team_id=team_id,
                channel_id=channel_id,
                message_ts=message_ts,
                holder=holder,
                ttl_seconds=ttl_seconds,
            )

    class FlakyLLM:
        def __init__(self) -> None:
            self.calls = 0

        def generate(self, *, prompt: str) -> str:
            del prompt
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("transient error")
            return "Recovered answer"

    chunk = RetrievedChunk(
        pk="pk1",
        channel_id="C0123ABC",
        message_ts="1700000000.000050",
        thread_ts="1700000000.000050",
        content="Docpipe info",
        permalink="https://slack.com/archives/C0123ABC/p1700000000000050",
        score=0.9,
    )
    leases = TrackingLease()
    slack_client = FakeSlackClient()
    service = AnswerService(
        vector_reader=FakeVectorReader(chunks=[chunk]),
        query_embedder=FakeQueryEmbedder(),
        lease_port=leases,
        slack_client=slack_client,
        dlq_publisher=QuestionDLQPublisher(producer=FakeProducer()),
        llm=FlakyLLM(),
        max_retries=2,
    )

    assert service.handle_question_record(message=_make_msg(_event())) is True
    assert len(slack_client.posted_replies) == 1
    # 1 before first LLM call + 1 on retry start + 1 before second LLM call
    assert leases.heartbeats == 3


def test_ineligible_channel_refusal_retries_on_transient_slack_error() -> None:
    slack_client = FakeSlackClient()
    attempts = 0
    original_post = slack_client.post_reply

    def flaky_post(**kwargs: Any) -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("transient slack timeout")
        return original_post(**kwargs)

    slack_client.post_reply = flaky_post  # type: ignore[method-assign]
    producer = FakeProducer()
    service = AnswerService(
        vector_reader=FakeVectorReader(),
        query_embedder=FakeQueryEmbedder(),
        lease_port=InMemoryLeaseAdapter(),
        slack_client=slack_client,
        dlq_publisher=QuestionDLQPublisher(producer=producer),
        llm=FakeLLM(),
        max_retries=2,
    )

    assert service.handle_question_record(message=_make_msg(_event(channel_id="D0123", channel_type="im"))) is True
    assert attempts == 2
    assert len(slack_client.posted_replies) == 1
    assert producer.records == []
