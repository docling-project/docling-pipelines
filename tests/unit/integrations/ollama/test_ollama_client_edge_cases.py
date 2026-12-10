# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Edge-case unit tests for OllamaClient: response shapes, JSON recovery, batch errors and CLI helpers.

The ollama package is real but every ``ollama.Client`` and ``subprocess.Popen`` call is patched,
so no server is contacted.
"""

import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.constants.constants import ServiceConstants
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.ollama.client import InteractionMode, OllamaClient


def _make_client(*, mode: InteractionMode = InteractionMode.GENERATE, max_concurrent_requests: int = 2) -> OllamaClient:
    """Build an OllamaClient that does not validate its model on construction."""
    return OllamaClient(
        model_name="granite4",
        host="http://ollama.test:11434",
        mode=mode,
        validate_model=False,
        max_concurrent_requests=max_concurrent_requests,
    )


def _fake_server() -> MagicMock:
    """Return a stand-in for an ``ollama.Client`` instance limited to the endpoints the client uses."""
    return MagicMock(spec_set=["chat", "generate", "embeddings", "list"])


@pytest.fixture
def docpipe_logs(monkeypatch, caplog):
    """Let caplog see ``docpipe`` records even when logging setup turned propagation off."""
    monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="docpipe.integrations.ollama.client")
    return caplog


class TestRunChatResponseShapes:
    """``run`` in chat mode with a response object whose message carries no text."""

    def test_message_without_content_attribute_returns_empty_string(self):
        """A ChatResponse-like object whose ``message`` has neither dict shape nor ``content`` yields ""."""
        client = _make_client(mode=InteractionMode.CHAT)
        response = SimpleNamespace(message=SimpleNamespace(role="assistant"))

        server = _fake_server()
        server.chat.return_value = response
        with patch("ollama.Client", return_value=server):
            result = client.run(prompt="hello")

        assert result == ""


class TestRunJsonRecovery:
    """``run_json`` recovering (or failing to recover) JSON from noisy model output."""

    @staticmethod
    def _run_json_with_raw(*, raw: str, retries: int = 1) -> dict:
        """Run ``run_json`` with the generate endpoint answering ``raw``."""
        client = _make_client()
        server = _fake_server()
        server.generate.return_value = {"response": raw}
        with patch("ollama.Client", return_value=server):
            return client.run_json(prompt="find things", retries=retries)

    def test_broken_object_candidates_fall_back_to_the_json_array(self):
        """An invalid fenced object and an invalid bare object are skipped; the later array is wrapped."""
        raw = '```json {"a": } ``` then [{"label": "EMAIL"}]'

        assert self._run_json_with_raw(raw=raw) == {"detections": [{"label": "EMAIL"}]}

    def test_unparseable_array_raises_after_retries(self):
        """Output with no object and a malformed array is not JSON, so ``run_json`` raises JSONDecodeError."""
        with pytest.raises(json.JSONDecodeError, match=r"Failed to parse JSON after 1 attempts"):
            self._run_json_with_raw(raw="results: [1, 2,", retries=1)


class TestGenerateEmbeddingsBatchErrors:
    """Error mapping of ``generate_embeddings_batch``."""

    def test_invalid_concurrency_is_reported_as_unexpected_error(self):
        """A pool size of 0 makes the thread pool raise ValueError, surfaced as an unexpected 500 error."""
        client = _make_client(max_concurrent_requests=0)

        with patch("ollama.Client", return_value=_fake_server()), pytest.raises(DocpipeException) as exc_info:
            client.generate_embeddings_batch(["one", "two"])

        assert exc_info.value.status_code == 500
        assert exc_info.value.error_code == ErrorCode.EXTERNAL_SERVICE_ERROR
        assert "Unexpected error during batch embedding generation" in str(exc_info.value)
        assert isinstance(exc_info.value.__cause__, ValueError)

    def test_connection_error_is_reported_as_connection_failure(self):
        """A refused connection during a batch maps to 503 OLLAMA_CONNECTION_FAILED, as for single embeddings."""
        client = _make_client()

        server = _fake_server()
        server.embeddings.side_effect = ConnectionError("connection refused")
        with patch("ollama.Client", return_value=server), pytest.raises(DocpipeException) as exc_info:
            client.generate_embeddings_batch(["one", "two"])

        assert exc_info.value.status_code == 503
        assert exc_info.value.error_code == ErrorCode.OLLAMA_CONNECTION_FAILED

    def test_timeout_error_is_reported_as_connection_failure(self):
        """A timeout during a batch maps to 503 OLLAMA_CONNECTION_FAILED, as for single embeddings."""
        client = _make_client()

        server = _fake_server()
        server.embeddings.side_effect = TimeoutError("timed out")
        with patch("ollama.Client", return_value=server), pytest.raises(DocpipeException) as exc_info:
            client.generate_embeddings_batch(["one", "two"])

        assert exc_info.value.status_code == 503
        assert exc_info.value.error_code == ErrorCode.OLLAMA_CONNECTION_FAILED


class TestIsModelAvailableHost:
    """Which Ollama host ``is_model_available`` queries."""

    @pytest.mark.parametrize(
        ("host", "expected_host"),
        [
            (None, ServiceConstants.DEFAULT_OLLAMA_HOST),
            ("http://gpu-box.test:11434", "http://gpu-box.test:11434"),
        ],
        ids=["default-host", "explicit-host"],
    )
    def test_queries_expected_host(self, host, expected_host):
        """The given host, or the configured default when none is given, is queried; a listed model is found."""
        listing = SimpleNamespace(models=[SimpleNamespace(model="granite4:latest")])

        server = _fake_server()
        server.list.return_value = listing
        with patch("ollama.Client", return_value=server) as client_cls:
            available = OllamaClient.is_model_available("granite4", host=host)

        assert available is True
        client_cls.assert_called_once_with(host=expected_host, trust_env=False)


class TestPullModelProgress:
    """Progress streaming of ``pull_model``."""

    def test_blank_progress_lines_are_not_logged(self, docpipe_logs):
        """Only non-blank CLI output lines are logged as pull progress; the pull still succeeds."""
        process = MagicMock()
        process.stdout = iter(["pulling manifest\n", "   \n", "success\n"])
        process.returncode = 0

        with (
            patch("shutil.which", return_value="/usr/bin/ollama"),
            patch("subprocess.Popen", return_value=process),
        ):
            pulled = OllamaClient.pull_model("granite4", show_progress=True)

        progress = [record.args for record in docpipe_logs.records if record.msg == "Pull progress: %s"]
        assert pulled is True
        assert progress == [("pulling manifest",), ("success",)]
