# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for confidence gating, hybrid reranking, and formatting in examples/slack_rag_bot.py."""

from __future__ import annotations

import importlib.util
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

_BOT_PATH = Path(__file__).resolve().parents[3] / "examples" / "slack_rag_bot.py"
_SPEC = importlib.util.spec_from_file_location("slack_rag_bot", _BOT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
slack_rag_bot = importlib.util.module_from_spec(_SPEC)
sys.modules["slack_rag_bot"] = slack_rag_bot
_SPEC.loader.exec_module(slack_rag_bot)


class TestRetrievalFilteringAndReranking:
    """Verify bot-reply filtering, lexical boost reranking, deduplication, and thresholding."""

    def test_retrieve_context_filters_bot_replies_dedups_and_applies_lexical_boost(self) -> None:
        mock_client = MagicMock()
        mock_client.has_collection.return_value = True
        mock_client.describe_collection.return_value = {
            "fields": [
                {"name": "pk", "is_primary": True, "type": "VARCHAR"},
                {"name": "vector_embeddings", "is_primary": False, "type": "FLOAT_VECTOR"},
                {"name": "text", "is_primary": False, "type": "VARCHAR"},
                {"name": "doc_name", "is_primary": False, "type": "VARCHAR"},
                {"name": "doc_id", "is_primary": False, "type": "VARCHAR"},
            ]
        }
        mock_client.search.return_value = [
            [
                # Previously ingested bot reply — must be filtered out even with high score.
                {
                    "distance": 0.92,
                    "entity": {
                        "text": "Earlier bot answer\n_Answered via Milvus Lite + IBM Bob_",
                        "doc_name": "read-history_thread_old.md",
                        "doc_id": "doc-bot",
                    },
                },
                # Lower dense score but exact technical term match (gets lexical boost).
                {
                    "distance": 0.65,
                    "entity": {
                        "text": (
                            "- **Permalink**: https://team.slack.com/archives/C123/p1700000001000000\n"
                            "Set DOCPIPE_LINEAGE_ENABLED=true and DOCPIPE_LINEAGE_MODE=operator."
                        ),
                        "doc_name": "read-history_thread_1.md",
                        "doc_id": "doc-1",
                    },
                },
                # Slightly higher dense score without exact keyword overlap.
                {
                    "distance": 0.68,
                    "entity": {
                        "text": "General deployment notes for staging.",
                        "doc_name": "read-history_thread_2.md",
                        "doc_id": "doc-2",
                    },
                },
                # Below min_score threshold — must be dropped.
                {
                    "distance": 0.30,
                    "entity": {
                        "text": "Unrelated lunch plans.",
                        "doc_name": "read-history_thread_3.md",
                        "doc_id": "doc-3",
                    },
                },
            ]
        ]

        hits = slack_rag_bot.retrieve_context(
            client=mock_client,
            collection="slack_history",
            query_vector=[0.1, 0.2],
            top_k=5,
            question="How do I enable DOCPIPE_LINEAGE_ENABLED operator mode?",
            min_score=0.50,
            max_chunks_per_doc=1,
        )

        assert len(hits) == 2
        assert hits[0]["doc_id"] == "doc-1"
        assert hits[0]["permalink"] == "https://team.slack.com/archives/C123/p1700000001000000"
        assert hits[0]["hybrid_score"] > hits[1]["hybrid_score"]
        assert hits[1]["doc_id"] == "doc-2"


class TestSynthesisParsingAndConfidence:
    """Verify structured JSON parsing, two-stage confidence capping, and reply formatting."""

    def test_parse_synthesis_payload_handles_fenced_json_and_filters_invalid_excerpts(self) -> None:
        raw = (
            "```json\n"
            + json.dumps(
                {
                    "answerable": True,
                    "confidence": "high",
                    "supporting_excerpts": [1, 99, 1],
                    "answer": "Set `DOCPIPE_LINEAGE_ENABLED=true`.",
                    "reason": "Directly answered in excerpt 1.",
                }
            )
            + "\n```"
        )
        parsed = slack_rag_bot._parse_synthesis_payload(raw_message=raw, num_hits=2)
        assert parsed["answerable"] is True
        assert parsed["confidence"] == "high"
        assert parsed["supporting_excerpts"] == (1,)
        assert "DOCPIPE_LINEAGE_ENABLED" in parsed["answer"]

    def test_parse_synthesis_payload_fails_closed_on_non_json_tool_output(self) -> None:
        raw_file_listing = (
            "README.md\nuv.lock\nsrc/docpipe/api/main.py\n(Results truncated: showing 100 of 200 entries.)"
        )
        parsed = slack_rag_bot._parse_synthesis_payload(raw_message=raw_file_listing, num_hits=2)
        assert parsed["answerable"] is False
        assert parsed["confidence"] == "low"
        assert parsed["answer"] == ""
        assert parsed["supporting_excerpts"] == ()

    def test_assess_confidence_caps_llm_high_when_retrieval_is_medium(self) -> None:
        hits = [{"doc_name": "thread_1.md", "doc_id": "d1", "score": 0.60, "hybrid_score": 0.60}]
        synthesis = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1,),
            "answer": "Some answer",
            "reason": "Direct match",
        }
        assessment = slack_rag_bot.assess_confidence(
            hits=hits,
            synthesis=synthesis,
            min_score=0.50,
            high_confidence_score=0.72,
        )
        assert assessment.level == "medium"
        assert 0.50 <= assessment.score < 0.72

    def test_assess_confidence_abstains_when_unanswerable_even_with_high_retrieval_score(self) -> None:
        hits = [{"doc_name": "thread_1.md", "doc_id": "d1", "score": 0.88, "hybrid_score": 0.88}]
        synthesis = {
            "answerable": False,
            "confidence": "low",
            "supporting_excerpts": (),
            "answer": "",
            "reason": "Excerpts only contain unanswered questions.",
        }
        assessment = slack_rag_bot.assess_confidence(
            hits=hits,
            synthesis=synthesis,
            min_score=0.50,
            high_confidence_score=0.72,
        )
        assert assessment.level == "low"
        assert assessment.answerable is False
        assert assessment.score < 0.50

    def test_format_rag_reply_renders_clickable_permalinks_and_abstain_message(self) -> None:
        hits = [
            {
                "doc_name": "read-history_thread_1796126401_839719.md",
                "doc_id": "d1",
                "text": "[VectorDB / Milvus Lite] Use FLAT index for Milvus Lite.",
                "permalink": None,
                "score": 0.85,
                "hybrid_score": 0.85,
            }
        ]
        high_assessment = slack_rag_bot.ConfidenceAssessment(
            level="high",
            score=0.85,
            retrieval_score=0.85,
            answerable=True,
            supporting_excerpts=(1,),
            reason="Direct answer in thread.",
        )
        high_reply = slack_rag_bot.format_rag_reply(
            answer="Use *FLAT* index for Milvus Lite.",
            assessment=high_assessment,
            hits=hits,
            team_url="https://team.slack.com",
            channel_id="C123",
        )
        assert (
            "<https://team.slack.com/archives/C123/p1796126401839719|#read-history — VectorDB / Milvus Lite (Dec 1, 2026)>"
            in high_reply
        )
        assert ".md" not in high_reply
        assert "*Confidence:*" not in high_reply

        low_assessment = slack_rag_bot.ConfidenceAssessment(
            level="low",
            score=0.30,
            retrieval_score=0.45,
            answerable=False,
            supporting_excerpts=(),
            reason="Not covered in Slack history.",
        )
        low_reply = slack_rag_bot.format_rag_reply(
            answer="Should not appear",
            assessment=low_assessment,
            hits=hits,
            team_url="https://team.slack.com",
            channel_id="C123",
        )
        assert "Should not appear" not in low_reply
        assert "don't have enough reliable information" in low_reply
        assert "Closest threads found" not in low_reply
        assert ".md" not in low_reply
        assert "*Confidence:*" not in low_reply


class TestSubprocessErrorHandlingAndHardAbstain:
    """Verify safe CLI error handling and early abstention without calling Bob."""

    def test_synthesize_with_bob_raises_concise_stderr_without_leaking_prompt(self) -> None:
        failed = subprocess.CompletedProcess(
            args=["bob", "run", "SECRET_PROMPT_CONTENT"],
            returncode=1,
            stdout="",
            stderr="Error: Bob API key is required. Set BOB_API_KEY environment variable.\n",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=failed):
            with pytest.raises(RuntimeError) as exc_info:
                slack_rag_bot.synthesize_with_bob(
                    question="What is docling-pipelines?",
                    hits=[{"doc_name": "a.md", "doc_id": "1", "score": 0.8, "text": "SECRET_EXCERPT"}],
                )

        msg = str(exc_info.value)
        assert "BOB_API_KEY" in msg
        assert "SECRET_EXCERPT" not in msg

    def test_synthesize_with_bob_disables_tools_and_uses_isolated_temp_workspace(self) -> None:
        ok_proc = subprocess.CompletedProcess(
            args=["bob", "run"],
            returncode=0,
            stdout=json.dumps(
                {
                    "last_message": json.dumps(
                        {
                            "answerable": True,
                            "confidence": "high",
                            "supporting_excerpts": [1],
                            "answer": "Answer text",
                            "reason": "Supported",
                        }
                    )
                }
            ),
            stderr="",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=ok_proc) as run_mock:
            synthesis, _duration = slack_rag_bot.synthesize_with_bob(
                question="What is the password?",
                hits=[{"doc_name": "a.md", "doc_id": "1", "score": 0.8, "text": "Password is X"}],
            )

        assert synthesis["answerable"] is True
        cmd = run_mock.call_args.args[0]
        cwd = run_mock.call_args.kwargs["cwd"]
        assert "--disable-tool-groups" in cmd
        assert "read,edit,command,browser,mcp,subagent" in cmd
        assert "--workspace" in cmd
        workspace_arg = cmd[cmd.index("--workspace") + 1]
        assert workspace_arg == cwd
        assert "bob-rag-sandbox-" in cwd

    def test_answer_question_abstains_early_without_calling_bob_when_no_hits_pass_threshold(self) -> None:
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=[]),
            patch.object(slack_rag_bot, "synthesize_with_bob") as bob_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="Completely unrelated topic?",
                ollama_url="http://localhost:11434",
                embed_model="nomic-embed-text",
                top_k=5,
                min_score=0.50,
            )

        bob_mock.assert_not_called()
        assert answer == ""
        assert duration_ms == 0
        assert hits == []
        assert assessment.level == "low"
        assert assessment.answerable is False


class TestMentionOnlyTrigger:
    """Verify the bot only replies when explicitly @mentioned."""

    def test_extract_trigger_requires_explicit_bot_mention(self) -> None:
        # Untagged question -> ignored
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": "What is the wifi password?"},
            bot_user_id="UMYBOT",
            bot_id="BMYBOT",
        ) == (None, None)
        # Another bot mentioned -> ignored
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": "<@UOTHER> what is the wifi password?"},
            bot_user_id="UMYBOT",
            bot_id="BMYBOT",
        ) == (None, None)
        # Untagged !sync -> ignored
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": "!sync"},
            bot_user_id="UMYBOT",
            bot_id="BMYBOT",
        ) == (None, None)
        # Mentioned with question -> ask
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": "<@UMYBOT> what is the wifi password?"},
            bot_user_id="UMYBOT",
            bot_id="BMYBOT",
        ) == ("ask", "what is the wifi password?")
        # Mentioned with !sync -> sync
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": "<@UMYBOT> !sync"},
            bot_user_id="UMYBOT",
            bot_id="BMYBOT",
        ) == ("sync", None)
        # Mentioned with !ask -> ask
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": "<@UMYBOT> !ask how does Milvus Lite work?"},
            bot_user_id="UMYBOT",
            bot_id="BMYBOT",
        ) == ("ask", "how does Milvus Lite work?")

    def test_fetch_messages_since_and_poll_handle_subthread_mentions(self, tmp_path: Path) -> None:
        def fake_slack_api_call(
            *,
            token: str,
            method: str,
            endpoint: str,
            params: dict | None = None,
            json_body: dict | None = None,
            timeout: int = 30,
        ) -> dict:
            if endpoint == "conversations.history":
                return {
                    "ok": True,
                    "messages": [
                        # Parent message is OLDER than last_seen_ts (1000.0), but has a new reply at 1050.0.
                        {
                            "ts": "900.000000",
                            "user": "U1",
                            "text": "Original parent thread message",
                            "reply_count": 2,
                            "latest_reply": "1050.000000",
                        }
                    ],
                    "response_metadata": {"next_cursor": ""},
                }
            if endpoint == "conversations.replies":
                assert params is not None and params["ts"] == "900.000000"
                return {
                    "ok": True,
                    "messages": [
                        {"ts": "900.000000", "user": "U1", "text": "Original parent thread message"},
                        {
                            "ts": "1050.000000",
                            "thread_ts": "900.000000",
                            "user": "U2",
                            "text": "<@UMYBOT> what is the updated password?",
                        },
                    ],
                    "response_metadata": {"next_cursor": ""},
                }
            raise AssertionError(f"Unexpected Slack endpoint: {endpoint}")

        high_assessment = slack_rag_bot.ConfidenceAssessment(
            level="high",
            score=0.90,
            retrieval_score=0.90,
            answerable=True,
            supporting_excerpts=(),
            reason="Matched thread.",
        )

        with (
            patch.object(slack_rag_bot, "_slack_api_call", side_effect=fake_slack_api_call),
            patch.object(
                slack_rag_bot,
                "_answer_question",
                return_value=("Pipelines-2026", 120, [], high_assessment),
            ),
            patch.object(slack_rag_bot, "_post_slack_message") as post_mock,
        ):
            new_last_ts, new_replied, _client = slack_rag_bot._poll_channel_once(
                token="xoxb-test",  # pragma: allowlist secret
                channel_id="C123",
                bot_user_id="UMYBOT",
                bot_id="BMYBOT",
                last_seen_ts="1000.000000",
                replied_ts=[],
                state_file=tmp_path / "state.json",
                skip_replied_threads=False,
                client=MagicMock(),
                milvus_uri="./data/milvus/slack_rag.db",
                collection="slack_history",
                ollama_url="http://localhost:11434",
                embed_model="nomic-embed-text",
                top_k=5,
                flow_file="sample_flows/use_cases/slack_rag_milvus_lite.json",
                team_url="https://team.slack.com",
            )

        assert new_last_ts == "1050.000000"
        assert "1050.000000" in new_replied
        post_mock.assert_called_once()
        # Reply MUST be posted to the parent thread_ts (900.000000), not the sub-reply ts (1050.000000).
        assert post_mock.call_args.kwargs["thread_ts"] == "900.000000"
        assert "Pipelines-2026" in post_mock.call_args.kwargs["text"]


class TestEmbeddingProvidersAndMilvusDir:
    """Verify SentenceTransformers/Ollama query embedding dispatch and Milvus Lite directory creation."""

    def test_open_milvus_client_creates_missing_parent_directory(self, tmp_path: Path) -> None:
        db_path = tmp_path / "nested" / "milvus" / "slack_rag.db"
        assert not db_path.parent.exists()

        with patch.object(slack_rag_bot, "MilvusClient", return_value=MagicMock()) as client_cls:
            slack_rag_bot._open_milvus_client(milvus_uri=str(db_path))

        assert db_path.parent.is_dir()
        client_cls.assert_called_once_with(str(db_path), grpc_options=slack_rag_bot.MILVUS_LITE_GRPC_OPTIONS)

    def test_open_milvus_client_standalone_uses_env_credentials(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MILVUS_USER", "milvus")
        monkeypatch.setenv("MILVUS_PASSWORD", "secret")  # pragma: allowlist secret
        monkeypatch.delenv("MILVUS_DATABASE", raising=False)
        with patch.object(slack_rag_bot, "MilvusClient", return_value=MagicMock()) as client_cls:
            slack_rag_bot._open_milvus_client(milvus_uri="http://milvus.example:19530")

        client_cls.assert_called_once_with(
            uri="http://milvus.example:19530",
            token="milvus:secret",
            db_name="default",
        )

    def test_open_milvus_client_standalone_falls_back_to_milvus_username_and_database(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("MILVUS_USER", raising=False)
        monkeypatch.setenv("MILVUS_USERNAME", "milvus_user")
        monkeypatch.setenv("MILVUS_PASSWORD", "secret")  # pragma: allowlist secret
        monkeypatch.setenv("MILVUS_DATABASE", "slack_db")
        with patch.object(slack_rag_bot, "MilvusClient", return_value=MagicMock()) as client_cls:
            slack_rag_bot._open_milvus_client(milvus_uri="http://milvus.example:19530")

        client_cls.assert_called_once_with(
            uri="http://milvus.example:19530",
            token="milvus_user:secret",
            db_name="slack_db",
        )

    def test_embed_query_huggingface_and_ollama(self) -> None:
        fake_vector = MagicMock()
        fake_vector.tolist.return_value = [0.25, 0.5, 0.75]
        fake_encoder = MagicMock()
        fake_encoder.encode.return_value = fake_vector

        with patch.object(slack_rag_bot, "_get_sentence_transformer", return_value=fake_encoder):
            vec = slack_rag_bot.embed_query(
                question="What is the Q4 release date?",
                model="sentence-transformers/all-MiniLM-L6-v2",
                embed_provider="huggingface",
            )
        assert vec == [0.25, 0.5, 0.75]
        fake_encoder.encode.assert_called_once_with("What is the Q4 release date?", convert_to_numpy=True)

        fake_resp = MagicMock()
        fake_resp.json.return_value = {"data": [{"embedding": [0.1, 0.2]}]}
        fake_resp.raise_for_status.return_value = None
        with patch.object(slack_rag_bot.requests, "post", return_value=fake_resp) as post_mock:
            vec_ollama = slack_rag_bot.embed_query(
                question="What is the Q4 release date?",
                ollama_url="http://localhost:11434",
                model="nomic-embed-text",
                embed_provider="ollama",
            )
        assert vec_ollama == [0.1, 0.2]
        post_mock.assert_called_once()


class TestSocketMode:
    """Verify --socket-mode message classification and CLI wiring."""

    @pytest.fixture(autouse=True)
    def _mock_slack_sdk(self) -> Any:
        """Replace every Slack SDK entry point with mocks; these tests never talk to Slack."""
        with (
            patch.object(slack_rag_bot, "SocketModeResponse", MagicMock(name="SocketModeResponse")) as response_cls,
            patch.object(slack_rag_bot, "SocketModeClient", MagicMock(name="SocketModeClient")),
            patch.object(slack_rag_bot, "WebClient", MagicMock(name="WebClient")),
        ):
            yield response_cls

    @staticmethod
    def _channel(**message: object) -> dict:
        return {"type": "message", "channel_type": "channel", **message}

    @pytest.mark.parametrize(
        ("event", "expected"),
        [
            ({"user": "U1", "text": "we deploy on friday"}, (True, None)),
            ({"user": "U1", "text": "when do we deploy?"}, (True, None)),
            ({"user": "U1", "text": "<@UBOT> when do we deploy?"}, (False, "when do we deploy?")),
            ({"user": "U1", "text": "<@UBOT> !ask when do we deploy"}, (False, "when do we deploy")),
            ({"user": "U1", "text": "<@UBOT> !sync"}, (False, None)),
            ({"user": "U1", "text": "<@UBOT>"}, (False, None)),
            ({"user": "UBOT", "text": "my own answer"}, (False, None)),
            ({"bot_id": "BBOT", "text": "my own answer"}, (False, None)),
            ({"bot_id": "BOTHER", "text": "seeded: how to deploy?"}, (True, None)),
            ({"user": "U2", "text": "x\n\n_Answered via Milvus Lite + IBM Bob_"}, (False, None)),
            ({"subtype": "channel_join", "user": "U1", "text": "joined"}, (False, None)),
            ({"subtype": "message_deleted"}, (False, None)),
            (
                {
                    "subtype": "message_changed",
                    "message": {"user": "U1", "text": "v2", "ts": "1"},
                    "previous_message": {"text": "v1"},
                },
                (True, None),
            ),
            (
                {
                    "subtype": "message_changed",
                    "message": {"user": "U1", "text": "same", "ts": "1", "reply_count": 2},
                    "previous_message": {"text": "same"},
                },
                (False, None),
            ),
        ],
    )
    def test_classify_channel_messages(self, event: dict, expected: tuple) -> None:
        result = slack_rag_bot._classify_socket_message(event=self._channel(**event), bot_user_id="UBOT", bot_id="BBOT")
        assert result == expected

    def test_direct_messages_are_answered_without_mention_and_never_ingested(self) -> None:
        event = {"type": "message", "channel_type": "im", "user": "U1", "text": "wifi password?"}
        assert slack_rag_bot._classify_socket_message(event=event, bot_user_id="UBOT", bot_id="BBOT") == (
            False,
            "wifi password?",
        )

    def test_socket_mode_flag_routes_main(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "argv", ["slack_rag_bot.py", "--socket-mode"])
        with (
            patch.object(slack_rag_bot, "setup_logging"),
            patch.object(slack_rag_bot, "_load_environment"),
            patch.object(slack_rag_bot, "_run_socket_mode") as run_socket,
            patch.object(slack_rag_bot, "_run_slack_loop") as run_poll,
        ):
            slack_rag_bot.main()
        run_socket.assert_called_once()
        assert run_socket.call_args.kwargs["args"].socket_mode is True
        run_poll.assert_not_called()

    def test_socket_mode_requires_app_token(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SLACK_APP_TOKEN", raising=False)
        with pytest.raises(SystemExit, match="SLACK_APP_TOKEN"):
            slack_rag_bot._run_socket_mode(args=slack_rag_bot._parse_args(["--socket-mode"]))

    def test_socket_mode_logs_the_deprecation_and_names_the_replacement(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.delenv("SLACK_APP_TOKEN", raising=False)
        caplog.set_level(logging.WARNING, logger=slack_rag_bot.logger.name)
        with pytest.raises(SystemExit):
            slack_rag_bot._run_socket_mode(args=slack_rag_bot._parse_args(["--socket-mode"]))
        warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert any("deprecated" in text and "SLACK_KAFKA_SERVICES_GUIDE.md" in text for text in warnings)
        assert any("slack_messages" in text for text in warnings)

    def test_socket_mode_help_marks_the_flag_deprecated(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exit_info:
            slack_rag_bot._parse_args(["--help"])
        assert exit_info.value.code == 0
        assert "DEPRECATED" in capsys.readouterr().out

    @staticmethod
    def _make_socket_bot() -> Any:
        import queue
        import threading

        bot = slack_rag_bot._SlackSocketBot.__new__(slack_rag_bot._SlackSocketBot)
        bot._bot_user_id = "UBOT"
        bot._bot_id = "BBOT"
        bot._jobs = queue.Queue()
        bot._backfill_jobs = queue.Queue()
        bot._pending_refs = set()
        bot._pending_backfills = set()
        bot._auto_backfill = True
        bot._seen_keys = []
        bot._lock = threading.Lock()
        bot._milvus_lock = threading.Lock()
        return bot

    @staticmethod
    def _drain_jobs(bot: Any) -> list[tuple[str, dict[str, Any]]]:
        items: list[tuple[str, dict[str, Any]]] = []
        while not bot._jobs.empty():
            items.append(bot._jobs.get_nowait())
        return items

    def test_on_request_handles_app_mention_and_deduplicates_message(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        bot = self._make_socket_bot()
        client = MagicMock()
        mention_req = SimpleNamespace(
            envelope_id="env-1",
            type="events_api",
            payload={
                "event": {
                    "type": "app_mention",
                    "channel": "C123",
                    "user": "U1",
                    "text": "<@UBOT> what blockers do I have?",
                    "ts": "1700000000.123456",
                }
            },
        )
        msg_req = SimpleNamespace(
            envelope_id="env-2",
            type="events_api",
            payload={
                "event": {
                    "type": "message",
                    "channel": "C123",
                    "channel_type": "channel",
                    "user": "U1",
                    "text": "<@UBOT> what blockers do I have?",
                    "ts": "1700000000.123456",
                }
            },
        )

        bot._on_request(client, mention_req)
        bot._on_request(client, msg_req)

        assert client.send_socket_mode_response.call_count == 2
        jobs = self._drain_jobs(bot)
        assert jobs == [
            (
                "ask",
                {
                    "channel": "C123",
                    "thread_ts": "1700000000.123456",
                    "msg_ts": "1700000000.123456",
                    "question": "what blockers do I have?",
                    "channel_type": "",
                },
            )
        ]

    def test_on_request_answers_once_for_app_mention_with_file_share(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        bot = self._make_socket_bot()
        base = {"channel": "C123", "user": "U1", "text": "<@UBOT> summarize this", "ts": "1700000000.5"}
        for event in ({**base, "type": "app_mention"}, {**base, "type": "message", "subtype": "file_share"}):
            bot._on_request(
                MagicMock(), SimpleNamespace(envelope_id="env", type="events_api", payload={"event": event})
            )

        assert [kind for kind, _ in self._drain_jobs(bot)] == ["ask"]

    def test_on_request_queues_ingest_for_normal_message_and_skips_own(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        bot = self._make_socket_bot()
        client = MagicMock()
        user_req = SimpleNamespace(
            envelope_id="env-1",
            type="events_api",
            payload={
                "event": {
                    "type": "message",
                    "channel": "C123",
                    "channel_type": "channel",
                    "user": "U1",
                    "text": "Deployment is scheduled for Friday.",
                    "ts": "1700000001.000100",
                }
            },
        )
        own_req = SimpleNamespace(
            envelope_id="env-2",
            type="events_api",
            payload={
                "event": {
                    "type": "message",
                    "channel": "C123",
                    "channel_type": "channel",
                    "user": "UBOT",
                    "bot_id": "BBOT",
                    "text": "<@UBOT> test",
                    "ts": "1700000002.000200",
                }
            },
        )

        bot._on_request(client, user_req)
        bot._on_request(client, own_req)

        jobs = self._drain_jobs(bot)
        assert jobs == [
            (
                "ingest",
                {
                    "file_reference": "slack://C123/thread/1700000001.000100",
                    "operation": "create",
                    "channel": "C123",
                },
            )
        ]

    def test_channel_name_to_collection_and_runtime_flow_override(self) -> None:
        assert (
            slack_rag_bot._channel_name_to_collection(channel_name="engineering-incidents") == "engineering_incidents"
        )
        assert slack_rag_bot._channel_name_to_collection(channel_name="#Platform-Ops") == "platform_ops"
        assert slack_rag_bot._channel_name_to_collection(channel_name="42-ops") == "_42_ops"

        original: dict[str, Any] = {
            "dag": [
                {"operator": "ingest_source", "config": {"provider": "slack"}},
                {"operator": "vectordb", "config": {"provider_config": {"collection_name": "slack_history"}}},
            ]
        }
        routed = slack_rag_bot._with_runtime_flow_collection(
            runtime_flow=original,
            collection_name="engineering_incidents",
        )
        assert routed["dag"][1]["config"]["provider_config"]["collection_name"] == "engineering_incidents"
        assert original["dag"][1]["config"]["provider_config"]["collection_name"] == "slack_history"

    def test_resolve_channel_collection_caches_and_handles_dms(self) -> None:
        bot = self._make_socket_bot()
        bot._bot_token = "xoxb-test"  # pragma: allowlist secret
        bot._args = slack_rag_bot._parse_args(["--collection", "slack_history", "--per-channel-collections"])
        bot._per_channel_collections = True
        bot._channel_name_cache = {}

        with patch.object(
            slack_rag_bot,
            "_slack_api_call",
            return_value={"ok": True, "channel": {"id": "C01INCIDENTS", "name": "engineering-incidents"}},
        ) as api_mock:
            assert bot._resolve_channel_collection(channel_id="C01INCIDENTS") == "engineering_incidents"
            assert bot._resolve_channel_collection(channel_id="C01INCIDENTS") == "engineering_incidents"

        api_mock.assert_called_once()
        assert bot._resolve_channel_collection(channel_id="D0123456", channel_type="im") == "slack_history"

        bot._per_channel_collections = False
        assert bot._resolve_channel_collection(channel_id="C01INCIDENTS") == "slack_history"

    def test_socket_bot_ingest_and_answer_use_per_channel_collection(self) -> None:
        from docpipe.core.orchestration.streaming.streaming_orchestrator import StreamingOrchestrator

        bot = self._make_socket_bot()
        bot._bot_token = "xoxb-test"  # pragma: allowlist secret
        bot._team_url = "https://team.slack.com"
        bot._llm_provider = "dam"
        bot._args = slack_rag_bot._parse_args(["--collection", "slack_history", "--per-channel-collections"])
        bot._per_channel_collections = True
        bot._channel_name_cache = {"C01PLATOPS": "platform-ops"}
        bot._milvus = MagicMock()
        bot._runtime_flow = {
            "dag": [
                {"operator": "vectordb", "config": {"provider_config": {"collection_name": "slack_history"}}},
            ]
        }

        with patch.object(StreamingOrchestrator, "execute") as exec_mock:
            bot._ingest(file_reference="slack://C01PLATOPS/thread/1700000001.000100", operation="create")

        routed_flow = exec_mock.call_args.kwargs["flow"]
        assert routed_flow["dag"][0]["config"]["provider_config"]["collection_name"] == "platform_ops"

        assessment = slack_rag_bot.ConfidenceAssessment(
            level="high",
            score=0.9,
            retrieval_score=0.9,
            answerable=True,
            supporting_excerpts=(1,),
            reason="Direct match.",
        )
        with (
            patch.object(
                slack_rag_bot, "_answer_question", return_value=("Use ephemeral mode.", 120, [], assessment)
            ) as ans_mock,
            patch.object(slack_rag_bot, "_post_slack_message") as post_mock,
        ):
            bot._answer(channel="C01PLATOPS", thread_ts="1700000001.000100", question="How to run Prefect?")

        assert ans_mock.call_args.kwargs["collection"] == "platform_ops"
        post_mock.assert_called_once()

    def test_parse_args_supports_per_channel_collections_flag_and_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SLACK_PER_CHANNEL_COLLECTIONS", "true")
        args_env = slack_rag_bot._parse_args([])
        assert args_env.per_channel_collections is True

        monkeypatch.delenv("SLACK_PER_CHANNEL_COLLECTIONS", raising=False)
        args_default = slack_rag_bot._parse_args([])
        assert args_default.per_channel_collections is False

        args_flag = slack_rag_bot._parse_args(["--per-channel-collections"])
        assert args_flag.per_channel_collections is True

    def test_build_channel_backfill_flow_overrides_channel_and_collection(self) -> None:
        authoring_flow: dict[str, Any] = {
            "flow_name": "slack-rag",
            "flow": [
                {
                    "type": "ingest_source",
                    "name": "slack",
                    "config": {
                        "provider": "slack",
                        "provider_config": {
                            "channel_names": ["read-history"],
                            "thread_ref": "slack://C_OLD/thread/123",
                        },
                    },
                },
                {
                    "type": "vectordb",
                    "name": "milvus",
                    "config": {
                        "provider": "milvus",
                        "provider_config": {"collection_name": "slack_history"},
                    },
                },
            ],
        }
        updated = slack_rag_bot._build_channel_backfill_flow(
            authoring_flow=authoring_flow,
            channel_id="C_NEW",
            channel_type="G",
            collection_name="testing_private",
        )
        ingest_cfg = updated["flow"][0]["config"]["provider_config"]
        vectordb_cfg = updated["flow"][1]["config"]["provider_config"]
        assert ingest_cfg["channel_ids"] == ["C_NEW"]
        assert ingest_cfg["channel_names"] == []
        assert "thread_ref" not in ingest_cfg
        assert ingest_cfg["include_private_channels"] is True
        assert vectordb_cfg["collection_name"] == "testing_private"
        # Original authoring flow must remain untouched.
        assert authoring_flow["flow"][0]["config"]["provider_config"]["channel_names"] == ["read-history"]

    def test_on_request_member_joined_channel_queues_backfill_only_for_bot(self) -> None:
        from types import SimpleNamespace

        bot = self._make_socket_bot()
        client = MagicMock()

        other_user_req = SimpleNamespace(
            envelope_id="env-other",
            type="events_api",
            payload={
                "event": {
                    "type": "member_joined_channel",
                    "user": "UOTHER",
                    "channel": "C111",
                    "channel_type": "C",
                    "event_ts": "1700000001.000100",
                }
            },
        )
        bot._on_request(client, other_user_req)
        assert bot._backfill_jobs.empty()

        bot_join_req = SimpleNamespace(
            envelope_id="env-bot-1",
            type="events_api",
            payload={
                "event": {
                    "type": "member_joined_channel",
                    "user": "UBOT",
                    "channel": "C222",
                    "channel_type": "G",
                    "event_ts": "1700000002.000200",
                }
            },
        )
        bot._on_request(client, bot_join_req)
        # Reconnect redelivery with same event_ts should be deduplicated.
        bot._on_request(client, bot_join_req)

        queued = bot._backfill_jobs.get_nowait()
        assert queued == {"channel": "C222", "channel_type": "G", "reason": "member_joined_channel"}
        assert bot._backfill_jobs.empty()

    def test_backfill_runs_flow_and_posts_success_without_chunk_count(self) -> None:
        bot = self._make_socket_bot()
        bot._bot_token = "xoxb-test"  # pragma: allowlist secret
        bot._llm_provider = "bob"
        bot._per_channel_collections = True
        bot._channel_name_cache = {"C333": "testing-backfill"}
        bot._args = slack_rag_bot._parse_args(["--milvus-uri", "./data/milvus/test.db", "--per-channel-collections"])
        bot._authoring_flow = {
            "flow": [
                {"type": "ingest_source", "config": {"provider_config": {}}},
                {"type": "vectordb", "config": {"provider_config": {"collection_name": "slack_history"}}},
            ]
        }
        old_milvus = MagicMock()
        reopened_milvus = MagicMock()
        bot._milvus = old_milvus
        bot._pending_backfills.add("C333")

        with (
            patch.object(slack_rag_bot, "DocpipeFlowManager") as mgr_cls,
            patch.object(slack_rag_bot, "_open_milvus_client", return_value=reopened_milvus) as open_mock,
            patch.object(slack_rag_bot, "_post_slack_message") as post_mock,
        ):
            bot._backfill(channel="C333", channel_type="C", reason="member_joined_channel")

        old_milvus.close.assert_called_once()
        open_mock.assert_called_once_with(milvus_uri="./data/milvus/test.db")
        assert bot._milvus is reopened_milvus
        mgr_cls.return_value.execute.assert_called_once()
        executed_flow = mgr_cls.call_args.kwargs["flow_def"]
        assert executed_flow["flow"][0]["config"]["provider_config"]["channel_ids"] == ["C333"]
        assert executed_flow["flow"][1]["config"]["provider_config"]["collection_name"] == "testing_backfill"
        assert post_mock.call_count == 2
        success_text = post_mock.call_args_list[1].kwargs["text"]
        assert "successfully ingested" in success_text
        assert "chunk" not in success_text.lower()
        assert "C333" not in bot._pending_backfills

    def test_backfill_failure_posts_error_and_clears_pending(self) -> None:
        bot = self._make_socket_bot()
        bot._bot_token = "xoxb-test"  # pragma: allowlist secret
        bot._llm_provider = "bob"
        bot._per_channel_collections = False
        bot._args = slack_rag_bot._parse_args(["--milvus-uri", "http://localhost:19530"])
        bot._authoring_flow = {
            "flow": [
                {"type": "ingest_source", "config": {"provider_config": {}}},
            ]
        }
        bot._milvus = MagicMock()
        bot._pending_backfills.add("C444")

        with (
            patch.object(slack_rag_bot, "DocpipeFlowManager") as mgr_cls,
            patch.object(slack_rag_bot, "_post_slack_message") as post_mock,
        ):
            mgr_cls.return_value.execute.side_effect = RuntimeError("boom")
            bot._backfill(channel="C444", channel_type="C", reason="member_joined_channel")

        bot._milvus.close.assert_not_called()
        assert post_mock.call_count == 2
        failure_text = post_mock.call_args_list[1].kwargs["text"]
        assert "Failed to ingest channel history" in failure_text
        assert "boom" in failure_text
        assert "C444" not in bot._pending_backfills

    def test_enqueue_missing_channel_backfills_only_queues_missing_collections(self) -> None:
        bot = self._make_socket_bot()
        bot._bot_token = "xoxb-test"  # pragma: allowlist secret
        bot._channel_name_cache = {}
        bot._milvus = MagicMock()
        bot._milvus.has_collection.side_effect = lambda *, collection_name: collection_name == "existing_chan"

        channels = [
            {"id": "C1", "name": "existing-chan", "is_private": False},
            {"id": "C2", "name": "missing-chan", "is_private": True},
        ]
        with patch.object(slack_rag_bot, "_list_bot_channels", return_value=channels):
            count = bot._enqueue_missing_channel_backfills()

        assert count == 1
        assert bot._channel_name_cache == {"C1": "existing-chan", "C2": "missing-chan"}
        queued = bot._backfill_jobs.get_nowait()
        assert queued == {"channel": "C2", "channel_type": "G", "reason": "startup_missing_collection"}
        assert bot._backfill_jobs.empty()

    def test_parse_args_supports_auto_backfill_and_ask_workers(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SLACK_AUTO_BACKFILL", raising=False)
        monkeypatch.delenv("SLACK_ASK_WORKERS", raising=False)
        defaults = slack_rag_bot._parse_args([])
        assert defaults.auto_backfill is True
        assert defaults.ask_workers == 4

        assert slack_rag_bot._parse_args(["--no-auto-backfill", "--ask-workers", "8"]).auto_backfill is False
        assert slack_rag_bot._parse_args(["--no-auto-backfill", "--ask-workers", "8"]).ask_workers == 8

        monkeypatch.setenv("SLACK_AUTO_BACKFILL", "false")
        monkeypatch.setenv("SLACK_ASK_WORKERS", "6")
        from_env = slack_rag_bot._parse_args([])
        assert from_env.auto_backfill is False
        assert from_env.ask_workers == 6
        assert slack_rag_bot._parse_args(["--auto-backfill"]).auto_backfill is True


class TestDamSynthesisAndProviderSelection:
    """Verify DAM CLI availability detection, agent resolution, synthesis, and footer handling."""

    @pytest.fixture(autouse=True)
    def _clear_dam_agent_cache(self) -> None:
        slack_rag_bot._DAM_AGENT_CACHE.clear()

    def test_is_dam_available_and_resolve_llm_provider(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DAM_TOKEN", "pk_test_123")  # pragma: allowlist secret
        with patch.object(slack_rag_bot.shutil, "which", return_value="/usr/local/bin/dam"):
            assert slack_rag_bot.is_dam_available() is True
            assert slack_rag_bot.resolve_llm_provider(llm_provider="auto") == "dam"
            assert slack_rag_bot.resolve_llm_provider(llm_provider="bob") == "bob"

        monkeypatch.delenv("DAM_TOKEN", raising=False)
        with patch.object(slack_rag_bot.shutil, "which", return_value="/usr/local/bin/dam"):
            assert slack_rag_bot.is_dam_available() is False
            assert slack_rag_bot.resolve_llm_provider(llm_provider="auto") == "bob"
            assert slack_rag_bot.resolve_llm_provider(llm_provider="dam") == "dam"

        monkeypatch.setenv("DAM_TOKEN", "pk_test_123")  # pragma: allowlist secret
        with patch.object(slack_rag_bot.shutil, "which", return_value=None):
            assert slack_rag_bot.is_dam_available() is False
            assert slack_rag_bot.resolve_llm_provider(llm_provider="auto") == "bob"
            with pytest.raises(RuntimeError, match="DAM CLI"):
                slack_rag_bot.resolve_llm_provider(llm_provider="dam")

        with pytest.raises(ValueError, match="Unsupported llm_provider"):
            slack_rag_bot.resolve_llm_provider(llm_provider="unknown")

    def test_resolve_dam_agent_prefers_arg_then_env_then_single_agent_list_cached(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DAM_AGENT", "EnvAgent")
        with patch.object(slack_rag_bot.subprocess, "run") as run_mock:
            assert slack_rag_bot._resolve_dam_agent(dam_agent="ArgAgent") == "ArgAgent"
            assert slack_rag_bot._resolve_dam_agent() == "EnvAgent"
        run_mock.assert_not_called()

        monkeypatch.delenv("DAM_AGENT", raising=False)
        monkeypatch.setenv("DAM_TOKEN", "pk_test_123")  # pragma: allowlist secret
        monkeypatch.setenv("DAM_SERVER", "https://dam.example.com")
        single_agent_proc = subprocess.CompletedProcess(
            args=["dam", "agent", "list", "--json"],
            returncode=0,
            stdout=json.dumps([{"id": "agent-123", "name": "my-agent"}]),
            stderr="",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=single_agent_proc) as run_mock:
            assert slack_rag_bot._resolve_dam_agent() == "agent-123"
            # Second call with same server/token must hit cache.
            assert slack_rag_bot._resolve_dam_agent() == "agent-123"
        run_mock.assert_called_once()
        assert run_mock.call_args.args[0] == ["dam", "agent", "list", "--json"]

    def test_resolve_dam_agent_errors_on_multiple_or_zero_agents_or_cli_failure(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DAM_AGENT", raising=False)

        multi_proc = subprocess.CompletedProcess(
            args=["dam", "agent", "list", "--json"],
            returncode=0,
            stdout=json.dumps([{"id": "a1", "name": "Alpha"}, {"id": "a2", "name": "Beta"}]),
            stderr="",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=multi_proc):
            with pytest.raises(RuntimeError, match=r"Multiple DAM agents available.*Alpha.*Beta"):
                slack_rag_bot._resolve_dam_agent()

        empty_proc = subprocess.CompletedProcess(
            args=["dam", "agent", "list", "--json"],
            returncode=0,
            stdout="[]",
            stderr="",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=empty_proc):
            with pytest.raises(RuntimeError, match="No DAM agents found"):
                slack_rag_bot._resolve_dam_agent()

        failed_proc = subprocess.CompletedProcess(
            args=["dam", "agent", "list", "--json"],
            returncode=1,
            stdout="",
            stderr="Unauthorized",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=failed_proc):
            with pytest.raises(RuntimeError, match="DAM CLI failed listing agents"):
                slack_rag_bot._resolve_dam_agent()

    def test_synthesize_with_dam_uses_stdin_never_passes_token_flag_and_parses_json(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DAM_TOKEN", "pk_secret_value")  # pragma: allowlist secret
        ok_proc = subprocess.CompletedProcess(
            args=["dam", "run"],
            returncode=0,
            stdout=json.dumps(
                {
                    "status": "done",
                    "sessionId": "sess-1",
                    "stopReason": "end_turn",
                    "text": json.dumps(
                        {
                            "answerable": True,
                            "confidence": "high",
                            "supporting_excerpts": [1],
                            "answer": "Use *FLAT* index.",
                            "reason": "Explicitly stated in excerpt 1.",
                        }
                    ),
                }
            ),
            stderr="stopReason: end_turn\nsession: sess-1\n",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=ok_proc) as run_mock:
            synthesis, duration_ms = slack_rag_bot.synthesize_with_dam(
                question="Which index?",
                hits=[{"doc_name": "a.md", "doc_id": "1", "score": 0.9, "text": "Use FLAT index."}],
                dam_agent="my-agent",
                dam_server="https://dam.example.com",
                timeout=45,
            )

        assert synthesis["answerable"] is True
        assert synthesis["confidence"] == "high"
        assert synthesis["answer"] == "Use *FLAT* index."
        assert isinstance(duration_ms, int)
        cmd = run_mock.call_args.args[0]
        assert cmd == [
            "dam",
            "run",
            "my-agent",
            "--prompt-file",
            "-",
            "--json",
            "--timeout",
            "45",
            "--server",
            "https://dam.example.com",
        ]
        assert "--token" not in cmd
        assert "pk_secret_value" not in " ".join(cmd)
        assert "Which index?" in run_mock.call_args.kwargs["input"]

    def test_synthesize_with_dam_raises_concise_error_without_leaking_prompt(self) -> None:
        failed_proc = subprocess.CompletedProcess(
            args=["dam", "run", "my-agent"],
            returncode=1,
            stdout="",
            stderr="Error: DAM_TOKEN expired",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=failed_proc):
            with pytest.raises(RuntimeError) as exc_info:
                slack_rag_bot.synthesize_with_dam(
                    question="What is the secret?",
                    hits=[{"doc_name": "a.md", "doc_id": "1", "score": 0.9, "text": "SECRET_EXCERPT"}],
                    dam_agent="my-agent",
                )
        assert "DAM CLI failed" in str(exc_info.value)
        assert "SECRET_EXCERPT" not in str(exc_info.value)

        bad_status_proc = subprocess.CompletedProcess(
            args=["dam", "run", "my-agent"],
            returncode=0,
            stdout=json.dumps({"status": "error", "error": "agent timed out", "text": ""}),
            stderr="",
        )
        with patch.object(slack_rag_bot.subprocess, "run", return_value=bad_status_proc):
            with pytest.raises(RuntimeError, match="agent timed out"):
                slack_rag_bot.synthesize_with_dam(
                    question="Q?",
                    hits=[{"doc_name": "a.md", "doc_id": "1", "score": 0.9, "text": "Ctx"}],
                    dam_agent="my-agent",
                )

    def test_synthesize_answer_and_answer_question_dispatch_and_abstain(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DAM_TOKEN", "pk_test_123")  # pragma: allowlist secret
        hits = [{"doc_name": "a.md", "doc_id": "1", "score": 0.9, "hybrid_score": 0.9, "text": "Ctx"}]
        dam_synth = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1,),
            "answer": "From DAM",
            "reason": "Direct",
        }
        bob_synth = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1,),
            "answer": "From Bob",
            "reason": "Direct",
        }

        with (
            patch.object(slack_rag_bot.shutil, "which", return_value="/usr/local/bin/dam"),
            patch.object(slack_rag_bot, "synthesize_with_dam", return_value=(dam_synth, 150)) as dam_mock,
            patch.object(slack_rag_bot, "synthesize_with_bob", return_value=(bob_synth, 200)) as bob_mock,
        ):
            syn, dur, prov = slack_rag_bot.synthesize_answer(question="Q?", hits=hits, llm_provider="auto")
            assert prov == "dam"
            assert dur == 150
            assert syn["answer"] == "From DAM"
            dam_mock.assert_called_once()
            bob_mock.assert_not_called()

        with (
            patch.object(slack_rag_bot.shutil, "which", return_value=None),
            patch.object(slack_rag_bot, "synthesize_with_dam") as dam_mock,
            patch.object(slack_rag_bot, "synthesize_with_bob", return_value=(bob_synth, 200)) as bob_mock,
        ):
            syn, dur, prov = slack_rag_bot.synthesize_answer(question="Q?", hits=hits, llm_provider="auto")
            assert prov == "bob"
            assert dur == 200
            assert syn["answer"] == "From Bob"
            bob_mock.assert_called_once()
            dam_mock.assert_not_called()

        # Early abstention calls neither DAM nor Bob.
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=[]),
            patch.object(slack_rag_bot, "synthesize_with_dam") as dam_mock,
            patch.object(slack_rag_bot, "synthesize_with_bob") as bob_mock,
        ):
            answer, duration_ms, out_hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="Unrelated?",
                top_k=5,
                llm_provider="dam",
            )
        dam_mock.assert_not_called()
        bob_mock.assert_not_called()
        assert answer == ""
        assert duration_ms == 0
        assert out_hits == []
        assert assessment.level == "low"

    def test_dam_footer_formatting_and_self_filtering(self) -> None:
        assessment = slack_rag_bot.ConfidenceAssessment(
            level="high",
            score=0.9,
            retrieval_score=0.9,
            answerable=True,
            supporting_excerpts=(1,),
            reason="Direct match.",
        )
        hits = [{"doc_name": "read-history_thread_1796126401_839719.md", "doc_id": "d1", "text": "Use FLAT."}]
        reply = slack_rag_bot.format_rag_reply(
            answer="Use *FLAT*.",
            assessment=assessment,
            hits=hits,
            footer=slack_rag_bot.BOT_REPLY_FOOTER_DAM,
        )
        assert slack_rag_bot.BOT_REPLY_FOOTER_DAM in reply
        assert slack_rag_bot._is_bot_reply_chunk(text=reply) is True
        assert slack_rag_bot._extract_trigger(
            msg={"user": "U1", "text": f"<@UBOT> hi\n{slack_rag_bot.BOT_REPLY_FOOTER_DAM}"},
            bot_user_id="UBOT",
            bot_id="BBOT",
        ) == (None, None)
        assert slack_rag_bot._classify_socket_message(
            event={
                "type": "message",
                "channel_type": "channel",
                "user": "U1",
                "text": f"x\n\n{slack_rag_bot.BOT_REPLY_FOOTER_DAM}",
            },
            bot_user_id="UBOT",
            bot_id="BBOT",
        ) == (False, None)

    def test_parse_args_supports_dam_options_and_env_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LLM_PROVIDER", "dam")
        args = slack_rag_bot._parse_args(["--dam-agent", "my-agent", "--dam-server", "https://dam.example.com"])
        assert args.llm_provider == "dam"
        assert args.dam_agent == "my-agent"
        assert args.dam_server == "https://dam.example.com"

        explicit = slack_rag_bot._parse_args(["--llm-provider", "bob"])
        assert explicit.llm_provider == "bob"
        assert explicit.dam_agent is None
        assert explicit.dam_server is None


class TestCorrectiveAgenticRag:
    """Verify 2-tier bounded corrective RAG: fast path, Trigger A/B retries, thread context, and CLI flags."""

    def test_parse_synthesis_payload_sanitizes_refined_queries_and_target_collections(self) -> None:
        raw = json.dumps(
            {
                "answerable": False,
                "confidence": "low",
                "supporting_excerpts": [],
                "answer": "",
                "reason": "Need better query.",
                "refined_queries": [
                    "  milvus auth  ",
                    "milvus auth",
                    "",
                    "prefect worker",
                    "vector index",
                    "extra fourth query",
                ],
                "target_collections": [
                    "unknown_channel",
                    "platform_ops",
                    "platform_ops",
                    "incidents",
                    "general",
                ],
            }
        )
        parsed = slack_rag_bot._parse_synthesis_payload(
            raw_message=raw,
            num_hits=2,
            available_collections=["slack_history", "platform_ops", "incidents", "general"],
        )
        assert parsed["refined_queries"] == ("milvus auth", "prefect worker", "vector index")
        assert parsed["target_collections"] == ("platform_ops", "incidents")

    def test_build_synthesis_prompt_includes_thread_context_and_refinement_instructions(self) -> None:
        prompt = slack_rag_bot._build_synthesis_prompt(
            question="What was the fix?",
            hits=[{"doc_name": "a.md", "doc_id": "1", "score": 0.8, "text": "Restarted worker."}],
            thread_context="U1: Deployment failed with OOM",
            available_collections=["slack_history", "incidents"],
            allow_refinement=True,
        )
        assert "Slack Thread Context:\nU1: Deployment failed with OOM" in prompt
        assert '"refined_queries"' in prompt
        assert '"target_collections"' in prompt
        assert "Available Milvus Collections:\nslack_history, incidents" in prompt

    def test_build_synthesis_prompt_groups_excerpts_by_thread_and_warns_against_conflation(self) -> None:
        hits = [
            {"doc_name": "thread_a.md", "doc_id": "t1", "score": 0.90, "text": "Thread A chunk 1."},
            {"doc_name": "thread_b.md", "doc_id": "t2", "score": 0.85, "text": "Thread B chunk 1."},
            {"doc_name": "thread_a.md", "doc_id": "t1", "score": 0.80, "text": "Thread A chunk 2."},
        ]
        prompt = slack_rag_bot._build_synthesis_prompt(
            question="What happened in each thread?",
            hits=hits,
            allow_refinement=True,
        )
        assert "=== Slack Thread 1 (doc_name=thread_a.md) ===" in prompt
        assert "=== Slack Thread 2 (doc_name=thread_b.md) ===" in prompt
        assert "[Excerpt 1] doc_name=thread_a.md" in prompt
        assert "[Excerpt 2] doc_name=thread_b.md" in prompt
        assert "[Excerpt 3] doc_name=thread_a.md" in prompt
        assert "do NOT merge or attribute items or facts from one thread into another thread's answer or list" in prompt
        assert '"low" or "medium"' in prompt

        t1_pos = prompt.index("=== Slack Thread 1 (doc_name=thread_a.md) ===")
        e1_pos = prompt.index("[Excerpt 1]")
        e3_pos = prompt.index("[Excerpt 3]")
        t2_pos = prompt.index("=== Slack Thread 2 (doc_name=thread_b.md) ===")
        e2_pos = prompt.index("[Excerpt 2]")
        assert t1_pos < e1_pos < e3_pos < t2_pos < e2_pos

    def test_answer_question_fast_path_makes_single_llm_call_on_high_confidence(self) -> None:
        pass1_hits = [
            {"doc_name": "a.md", "doc_id": "d1", "score": 0.9, "hybrid_score": 0.9, "text": "Use FLAT index."}
        ]
        synth_payload = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1,),
            "answer": "Use *FLAT* index.",
            "reason": "Direct match.",
            "refined_queries": ("ignored query",),
            "target_collections": (),
        }
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=pass1_hits),
            patch.object(slack_rag_bot, "synthesize_answer", return_value=(synth_payload, 120, "bob")) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="Which index?",
                top_k=5,
                enable_corrective_rag=True,
            )

        synth_mock.assert_called_once()
        assert answer == "Use *FLAT* index."
        assert duration_ms == 120
        assert len(hits) == 1
        assert assessment.level == "high"

    def test_answer_question_trigger_a_rewrites_and_searches_cross_channel_on_zero_hits(self) -> None:
        mock_client = MagicMock()
        mock_client.list_collections.return_value = ["general", "incidents"]
        cross_hits = [
            {
                "doc_name": "inc.md",
                "doc_id": "d2",
                "score": 0.85,
                "hybrid_score": 0.85,
                "text": "Rollback fixed the outage.",
                "collection": "incidents",
            }
        ]
        synth_payload = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1,),
            "answer": "A rollback fixed the outage.",
            "reason": "Found in incidents.",
            "refined_queries": (),
            "target_collections": (),
        }
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=[]),
            patch.object(
                slack_rag_bot,
                "rewrite_query_for_retrieval",
                return_value=(("outage rollback",), ("incidents",), 40),
            ) as rewrite_mock,
            patch.object(slack_rag_bot, "_retrieve_multi_query", return_value=cross_hits) as multi_mock,
            patch.object(slack_rag_bot, "synthesize_answer", return_value=(synth_payload, 110, "dam")) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=mock_client,
                collection="general",
                question="How was it fixed?",
                top_k=5,
                enable_corrective_rag=True,
                allow_cross_channel=True,
            )

        rewrite_mock.assert_called_once()
        multi_mock.assert_called_once()
        assert multi_mock.call_args.kwargs["collections"] == ["general", "incidents"]
        assert multi_mock.call_args.kwargs["queries"] == ["outage rollback"]
        synth_mock.assert_called_once()
        assert synth_mock.call_args.kwargs["allow_refinement"] is False
        assert answer == "A rollback fixed the outage."
        assert duration_ms == 150
        assert hits == cross_hits
        assert assessment.level == "high"

    def test_answer_question_trigger_a_abstains_cleanly_when_rewrite_fails_or_no_hits(self) -> None:
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=[]),
            patch.object(
                slack_rag_bot,
                "_invoke_llm_prompt",
                side_effect=RuntimeError("LLM unavailable"),
            ),
            patch.object(slack_rag_bot, "synthesize_answer") as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="Unknown question?",
                top_k=5,
                enable_corrective_rag=True,
            )

        synth_mock.assert_not_called()
        assert answer == ""
        assert duration_ms == 0
        assert hits == []
        assert assessment.level == "low"
        assert assessment.answerable is False

        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=[]),
            patch.object(
                slack_rag_bot,
                "rewrite_query_for_retrieval",
                return_value=(("better query",), (), 35),
            ),
            patch.object(slack_rag_bot, "_retrieve_multi_query", return_value=[]),
            patch.object(slack_rag_bot, "synthesize_answer") as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="Unknown question?",
                top_k=5,
                enable_corrective_rag=True,
            )

        synth_mock.assert_not_called()
        assert answer == ""
        assert duration_ms == 35
        assert hits == []
        assert assessment.level == "low"

    def test_answer_question_trigger_b_retries_once_on_low_confidence_with_new_hits(self) -> None:
        pass1_hits = [
            {"doc_name": "a.md", "doc_id": "d1", "score": 0.55, "hybrid_score": 0.55, "text": "Unrelated note."}
        ]
        pass2_hits = [
            {
                "doc_name": "b.md",
                "doc_id": "d2",
                "score": 0.88,
                "hybrid_score": 0.88,
                "text": "Set DAM_AGENT=my-agent.",
            },
            pass1_hits[0],
        ]
        synth1 = {
            "answerable": False,
            "confidence": "low",
            "supporting_excerpts": (),
            "answer": "",
            "reason": "Missing DAM config details.",
            "refined_queries": ("DAM_AGENT config",),
            "target_collections": (),
        }
        synth2 = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1,),
            "answer": "Set `DAM_AGENT=my-agent`.",
            "reason": "Direct match.",
            "refined_queries": (),
            "target_collections": (),
        }
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=pass1_hits),
            patch.object(slack_rag_bot, "_retrieve_multi_query", return_value=pass2_hits) as multi_mock,
            patch.object(
                slack_rag_bot,
                "synthesize_answer",
                side_effect=[(synth1, 100, "bob"), (synth2, 130, "bob")],
            ) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="How do I select a DAM agent?",
                top_k=5,
                enable_corrective_rag=True,
            )

        assert synth_mock.call_count == 2
        assert synth_mock.call_args_list[0].kwargs["allow_refinement"] is True
        assert synth_mock.call_args_list[1].kwargs["allow_refinement"] is False
        multi_mock.assert_called_once()
        assert answer == "Set `DAM_AGENT=my-agent`."
        assert duration_ms == 230
        assert len(hits) == 2
        assert assessment.level == "high"

    def test_answer_question_trigger_b_skips_second_synthesis_when_no_new_hits(self) -> None:
        pass1_hits = [
            {"doc_name": "a.md", "doc_id": "d1", "score": 0.55, "hybrid_score": 0.55, "text": "Partial note."}
        ]
        synth1 = {
            "answerable": False,
            "confidence": "low",
            "supporting_excerpts": (),
            "answer": "",
            "reason": "Not enough info.",
            "refined_queries": ("partial note retry",),
            "target_collections": (),
        }
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=pass1_hits),
            patch.object(slack_rag_bot, "_retrieve_multi_query", return_value=list(pass1_hits)),
            patch.object(slack_rag_bot, "synthesize_answer", return_value=(synth1, 100, "bob")) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_history",
                question="Details?",
                top_k=5,
                enable_corrective_rag=True,
            )

        synth_mock.assert_called_once()
        assert answer == ""
        assert duration_ms == 100
        assert hits == pass1_hits
        assert assessment.level == "low"

    def test_expand_sibling_chunks_fetches_thread_siblings_propagates_permalink_and_filters_bot_replies(
        self,
    ) -> None:
        assert slack_rag_bot._escape_milvus_string_literal(value='a\\b"c') == 'a\\\\b\\"c'

        client = MagicMock()
        client.has_collection.return_value = True
        client.describe_collection.return_value = {
            "fields": [
                {"name": "pk", "is_primary": True, "type": "VarChar"},
                {"name": "vector", "type": "FLOAT_VECTOR"},
                {"name": "text", "type": "VarChar"},
                {"name": "doc_id", "type": "VarChar"},
                {"name": "doc_name", "type": "VarChar"},
            ]
        }
        permalink = "https://workspace.slack.com/archives/C123/p1700000001000200"
        client.query.side_effect = [
            [
                {
                    "pk": "c1",
                    "doc_id": 'doc"1',
                    "doc_name": "thread_1.md",
                    "text": f"Thread header | {permalink}\nQuestion: What was new in 2.1.1?",
                },
                {
                    "pk": "c2",
                    "doc_id": 'doc"1',
                    "doc_name": "thread_1.md",
                    "text": "Reply: Authentication and RBAC were added.",
                },
                {
                    "pk": "c3",
                    "doc_id": 'doc"1',
                    "doc_name": "thread_1.md",
                    "text": f"Old bot answer\n\n{slack_rag_bot.BOT_REPLY_FOOTER}",
                },
                {
                    "pk": "c4",
                    "doc_id": 'doc"1',
                    "doc_name": "thread_1.md",
                    "text": "   ",
                },
            ],
            [
                {
                    "pk": "c5",
                    "doc_id": "",
                    "doc_name": "thread_2.md",
                    "text": "Fallback by doc_name content.",
                }
            ],
        ]

        seed_hits = [
            {"doc_id": "low_doc", "doc_name": "low.md", "score": 0.51, "hybrid_score": 0.51, "text": "low"},
            {"doc_id": 'doc"1', "doc_name": "thread_1.md", "score": 0.80, "hybrid_score": 0.80, "text": "seed 1"},
            {"doc_id": "", "doc_name": "thread_2.md", "score": 0.70, "hybrid_score": 0.70, "text": "seed 2"},
        ]

        siblings = slack_rag_bot._expand_sibling_chunks(
            client=client,
            collection="slack_general",
            seed_hits=seed_hits,
            max_docs=2,
            max_chunks_per_doc=6,
        )

        assert client.query.call_count == 2
        assert client.query.call_args_list[0].kwargs["filter"] == 'doc_id == "doc\\"1"'
        assert client.query.call_args_list[1].kwargs["filter"] == 'doc_name == "thread_2.md"'

        assert len(siblings) == 3
        doc1_siblings = [hit for hit in siblings if hit["doc_name"] == "thread_1.md"]
        assert len(doc1_siblings) == 2
        assert all(hit["permalink"] == permalink for hit in doc1_siblings)
        assert all(hit["score"] == 0.76 and hit["hybrid_score"] == 0.76 for hit in doc1_siblings)
        assert all(hit["lexical_overlap"] == 0.0 for hit in doc1_siblings)
        assert all(hit["collection"] == "slack_general" for hit in doc1_siblings)

        doc2_siblings = [hit for hit in siblings if hit["doc_name"] == "thread_2.md"]
        assert len(doc2_siblings) == 1
        assert doc2_siblings[0]["score"] == 0.665
        assert doc2_siblings[0]["hybrid_score"] == 0.665
        assert doc2_siblings[0]["permalink"] is None

    def test_answer_question_trigger_b_rescues_question_only_hit_via_sibling_expansion(self) -> None:
        permalink = "https://workspace.slack.com/archives/C123/p1700000001000200"
        pass1_hits = [
            {
                "doc_name": "general_thread_211.md",
                "doc_id": "thread_211",
                "score": 0.75,
                "hybrid_score": 0.75,
                "text": "What was new in 2.1.1?",
                "permalink": None,
            }
        ]
        synth1 = {
            "answerable": False,
            "confidence": "low",
            "supporting_excerpts": (),
            "answer": "",
            "reason": "Excerpt only contains the question, not the release notes.",
            "refined_queries": ("2.1.1 release notes",),
            "target_collections": (),
        }
        synth2 = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (2,),
            "answer": "Release 2.1.1 introduced Authentication and RBAC.",
            "reason": "Found in sibling thread reply.",
            "refined_queries": (),
            "target_collections": (),
        }

        client = MagicMock()
        client.has_collection.return_value = True
        client.describe_collection.return_value = {
            "fields": [
                {"name": "pk", "is_primary": True, "type": "VarChar"},
                {"name": "vector", "type": "FLOAT_VECTOR"},
                {"name": "text", "type": "VarChar"},
                {"name": "doc_id", "type": "VarChar"},
                {"name": "doc_name", "type": "VarChar"},
            ]
        }
        client.query.return_value = [
            {
                "pk": "c1",
                "doc_id": "thread_211",
                "doc_name": "general_thread_211.md",
                "text": f"What was new in 2.1.1? | {permalink}",
            },
            {
                "pk": "c2",
                "doc_id": "thread_211",
                "doc_name": "general_thread_211.md",
                "text": "What\u2019s new in 2.1.1 \u2022 Authentication and RBAC support.",
            },
        ]

        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=pass1_hits),
            patch.object(slack_rag_bot, "_retrieve_multi_query", return_value=[]) as multi_mock,
            patch.object(
                slack_rag_bot,
                "synthesize_answer",
                side_effect=[(synth1, 100, "bob"), (synth2, 120, "bob")],
            ) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=client,
                collection="slack_general",
                question="What was new in 2.1.1?",
                top_k=5,
                enable_corrective_rag=True,
            )

        assert synth_mock.call_count == 2
        multi_mock.assert_called_once()
        assert answer == "Release 2.1.1 introduced Authentication and RBAC."
        assert duration_ms == 220
        assert assessment.level == "high"
        assert assessment.answerable is True
        assert any("Authentication and RBAC" in hit["text"] and hit.get("permalink") == permalink for hit in hits)

    def test_answer_question_trigger_b_expands_siblings_on_medium_confidence_truncated_thread(self) -> None:
        permalink = "https://workspace.slack.com/archives/C123/p1700000002000300"
        pass1_hits = [
            {
                "doc_name": "thread_truncated.md",
                "doc_id": "thread_trunc",
                "score": 0.82,
                "hybrid_score": 0.82,
                "text": "Release 2.2 items: 1. VectorDBOperator.",
                "permalink": permalink,
            },
            {
                "doc_name": "thread_truncated.md",
                "doc_id": "thread_trunc",
                "score": 0.78,
                "hybrid_score": 0.78,
                "text": "2. DocumentSetOperator.",
                "permalink": permalink,
            },
        ]
        synth1 = {
            "answerable": True,
            "confidence": "medium",
            "supporting_excerpts": (1, 2),
            "answer": "Partial list: VectorDBOperator, DocumentSetOperator.",
            "reason": "Thread appears truncated.",
            "refined_queries": (),
            "target_collections": (),
        }
        synth2 = {
            "answerable": True,
            "confidence": "high",
            "supporting_excerpts": (1, 2, 3),
            "answer": "Full list: VectorDBOperator, DocumentSetOperator, and ChunkerOperator.",
            "reason": "Sibling chunk provided the remaining item.",
            "refined_queries": (),
            "target_collections": (),
        }

        client = MagicMock()
        client.has_collection.return_value = True
        client.describe_collection.return_value = {
            "fields": [
                {"name": "pk", "is_primary": True, "type": "VarChar"},
                {"name": "vector", "type": "FLOAT_VECTOR"},
                {"name": "text", "type": "VarChar"},
                {"name": "doc_id", "type": "VarChar"},
                {"name": "doc_name", "type": "VarChar"},
            ]
        }
        client.query.return_value = [
            {
                "pk": "c1",
                "doc_id": "thread_trunc",
                "doc_name": "thread_truncated.md",
                "text": f"Release 2.2 items: 1. VectorDBOperator. | {permalink}",
            },
            {
                "pk": "c2",
                "doc_id": "thread_trunc",
                "doc_name": "thread_truncated.md",
                "text": "2. DocumentSetOperator.",
            },
            {
                "pk": "c3",
                "doc_id": "thread_trunc",
                "doc_name": "thread_truncated.md",
                "text": "3. ChunkerOperator.",
            },
        ]

        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=pass1_hits),
            patch.object(
                slack_rag_bot,
                "synthesize_answer",
                side_effect=[(synth1, 100, "bob"), (synth2, 110, "bob")],
            ) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=client,
                collection="slack_general",
                question="What is in release 2.2?",
                top_k=5,
                enable_corrective_rag=True,
            )

        assert synth_mock.call_count == 2
        assert synth_mock.call_args_list[0].kwargs["allow_refinement"] is True
        assert synth_mock.call_args_list[1].kwargs["allow_refinement"] is False
        assert answer == "Full list: VectorDBOperator, DocumentSetOperator, and ChunkerOperator."
        assert duration_ms == 210
        assert assessment.level == "high"
        assert any("ChunkerOperator" in hit["text"] for hit in hits)

    def test_answer_question_medium_confidence_skips_second_synthesis_when_no_new_chunks(self) -> None:
        pass1_hits = [
            {
                "doc_name": "thread_med.md",
                "doc_id": "thread_med",
                "score": 0.82,
                "hybrid_score": 0.82,
                "text": "Partial answer in thread.",
            }
        ]
        synth1 = {
            "answerable": True,
            "confidence": "medium",
            "supporting_excerpts": (1,),
            "answer": "Partial answer in thread.",
            "reason": "Minor inference required.",
            "refined_queries": ("partial answer retry",),
            "target_collections": (),
        }
        with (
            patch.object(slack_rag_bot, "embed_query", return_value=[0.1, 0.2]),
            patch.object(slack_rag_bot, "retrieve_context", return_value=pass1_hits),
            patch.object(slack_rag_bot, "_expand_sibling_chunks", return_value=[]),
            patch.object(slack_rag_bot, "_retrieve_multi_query", return_value=list(pass1_hits)),
            patch.object(slack_rag_bot, "synthesize_answer", return_value=(synth1, 100, "bob")) as synth_mock,
        ):
            answer, duration_ms, hits, assessment = slack_rag_bot._answer_question(
                client=MagicMock(),
                collection="slack_general",
                question="What happened?",
                top_k=5,
                enable_corrective_rag=True,
            )

        synth_mock.assert_called_once()
        assert answer == "Partial answer in thread."
        assert duration_ms == 100
        assert hits == pass1_hits
        assert assessment.level == "medium"

    def test_fetch_thread_context_filters_messages_and_degrades_gracefully(self) -> None:
        # Top-level message skips API call entirely.
        with patch.object(slack_rag_bot, "_slack_api_call") as api_mock:
            assert (
                slack_rag_bot._fetch_thread_context(
                    token="xoxb-test",  # pragma: allowlist secret
                    channel_id="C1",
                    thread_ts="1700000000.1",
                    current_ts="1700000000.1",
                )
                == ""
            )
        api_mock.assert_not_called()

        # Thread reply filters current_ts, empty text, and bot-reply footers.
        replies_payload = {
            "messages": [
                {"ts": "1700000000.1", "user": "U1", "text": "Deploy failed on prod"},
                {"ts": "1700000000.2", "bot_id": "BBOT", "text": f"Old answer\n\n{slack_rag_bot.BOT_REPLY_FOOTER}"},
                {"ts": "1700000000.3", "user": "U2", "text": "   "},
                {"ts": "1700000000.4", "user": "U3", "text": "<@UBOT> why did it fail?"},
            ]
        }
        with patch.object(slack_rag_bot, "_slack_api_call", return_value=replies_payload):
            ctx = slack_rag_bot._fetch_thread_context(
                token="xoxb-test",  # pragma: allowlist secret
                channel_id="C1",
                thread_ts="1700000000.1",
                current_ts="1700000000.4",
            )
        assert ctx == "U1: Deploy failed on prod"

        # API failure returns empty string without raising.
        with patch.object(slack_rag_bot, "_slack_api_call", side_effect=RuntimeError("slack down")):
            assert (
                slack_rag_bot._fetch_thread_context(
                    token="xoxb-test",  # pragma: allowlist secret
                    channel_id="C1",
                    thread_ts="1700000000.1",
                    current_ts="1700000000.4",
                )
                == ""
            )

    def test_parse_args_supports_corrective_rag_flag_and_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SLACK_CORRECTIVE_RAG", raising=False)
        assert slack_rag_bot._parse_args([]).corrective_rag is True
        assert slack_rag_bot._parse_args(["--no-corrective-rag"]).corrective_rag is False

        monkeypatch.setenv("SLACK_CORRECTIVE_RAG", "false")
        assert slack_rag_bot._parse_args([]).corrective_rag is False
        assert slack_rag_bot._parse_args(["--corrective-rag"]).corrective_rag is True

    def test_standalone_backfill_flow_compiles_with_docpipe_flow_manager(self) -> None:
        from pathlib import Path

        from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager

        flow_path = (
            Path(__file__).resolve().parents[3] / "sample_flows" / "use_cases" / "slack_rag_milvus_standalone.json"
        )
        authoring_flow = json.loads(flow_path.read_text(encoding="utf-8"))
        backfill_flow = slack_rag_bot._build_channel_backfill_flow(
            authoring_flow=authoring_flow,
            channel_id="C_TEST_BACKFILL",
            channel_type="C",
            collection_name="testing_backfill",
        )
        manager = DocpipeFlowManager(flow_def=backfill_flow, configure_logging=False)
        dag = manager.flow_def["dag"]
        ingest_node = next(n for n in dag if n["operator"] == "ingest_source")
        vectordb_node = next(n for n in dag if n["operator"] == "vectordb")
        assert ingest_node["config"]["provider_config"]["channel_ids"] == ["C_TEST_BACKFILL"]
        assert ingest_node["config"]["provider_config"]["channel_names"] == []
        assert vectordb_node["config"]["provider_config"]["collection_name"] == "testing_backfill"
        assert vectordb_node["config"]["provider_config"]["database"] == "${MILVUS_DATABASE}"
