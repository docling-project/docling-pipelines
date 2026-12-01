# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for confidence gating, hybrid reranking, and formatting in examples/slack_rag_bot.py."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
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
        client_cls.assert_called_once_with(str(db_path))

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
