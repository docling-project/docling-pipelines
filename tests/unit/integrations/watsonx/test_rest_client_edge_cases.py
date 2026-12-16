# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Edge-case unit tests for WatsonxRestEmbeddingClient: rate limiting, response size checks and token limits.

IAMTokenManager, RestClient and the foundation-models lookup are patched, and the retry backoff
sleep is disabled, so no request leaves the process.
"""

from contextlib import contextmanager
from unittest.mock import patch

import pytest

from docpipe.exceptions.docpipe_exceptions import ExternalServiceError
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.watsonx.rest_client import (
    WATSONX_MODEL_TOKEN_LIMITS,
    WATSONX_RATE_LIMIT,
    WatsonxRestEmbeddingClient,
)

MODEL = "ibm/slate-30m-english-rtrvr"


@pytest.fixture(autouse=True)
def _isolated_client(monkeypatch):
    """Clear the client and token-limit caches around each test and skip the retry backoff sleeps."""
    monkeypatch.setattr("docpipe.integrations.base_llm_client.time.sleep", lambda _seconds: None)
    WatsonxRestEmbeddingClient.clear_client_cache()
    WatsonxRestEmbeddingClient.clear_token_limit_cache()
    yield
    WatsonxRestEmbeddingClient.clear_client_cache()
    WatsonxRestEmbeddingClient.clear_token_limit_cache()


@pytest.fixture
def rest():
    """Patch the REST and IAM layers; yield the RestClient instance the embedding client will use."""
    with (
        patch("docpipe.integrations.watsonx.rest_client.IAMTokenManager", autospec=True) as iam_cls,
        patch("docpipe.integrations.watsonx.rest_client.RestClient", autospec=True) as rest_cls,
    ):
        iam_cls.return_value.get_token.return_value = "iam-test-token"  # pragma: allowlist secret
        yield rest_cls.return_value


@pytest.fixture
def model_specs():
    """Patch the foundation-models lookup; yield the mock so a test can set its specs."""
    with patch("docpipe.integrations.watsonx.rest_client.get_available_foundation_models", autospec=True) as lookup:
        lookup.return_value = []
        yield lookup


def _make_client(*, enable_rate_limiting: bool = False, job_run_id: str | None = None) -> WatsonxRestEmbeddingClient:
    """Build a client for a project container with a batch size of 2."""
    return WatsonxRestEmbeddingClient(
        api_key="wx-test-key",  # pragma: allowlist secret
        url="https://wx.test",
        container_kind="project",
        container_id="project-1",
        model_name=MODEL,
        batch_size=2,
        job_run_id=job_run_id,
        enable_rate_limiting=enable_rate_limiting,
    )


def _response(count: int) -> dict:
    """Return an embeddings API response holding ``count`` vectors."""
    return {"results": [{"embedding": [0.1 * (i + 1), 0.2]} for i in range(count)]}


@pytest.fixture
def rate_limit_log(monkeypatch):
    """Replace the rate limiter with a recorder; yield the list of (event, limit_name, rate) entries."""
    events: list[tuple[str, str, float]] = []

    @contextmanager
    def _recording_context(*, limit_name: str, rate: float):
        events.append(("enter", limit_name, rate))
        yield
        events.append(("exit", limit_name, rate))

    monkeypatch.setattr("docpipe.integrations.watsonx.rest_client.rate_limit_context", _recording_context)
    return events


class TestRateLimiting:
    """Requests issued with ``enable_rate_limiting=True``."""

    def test_single_request_is_sent_inside_job_rate_limit(self, rest, model_specs, rate_limit_log):
        """A single embedding request is sent while the job-scoped rate limit is held."""
        client = _make_client(enable_rate_limiting=True, job_run_id="run-7")

        def _call(**_kwargs):
            rate_limit_log.append(("request", client.rate_limit_name, WATSONX_RATE_LIMIT))
            return _response(1)

        rest.call_rest_json.side_effect = _call

        assert client.generate_embeddings("hello") == [0.1, 0.2]
        assert [event for event, _name, _rate in rate_limit_log] == ["enter", "request", "exit"]
        assert {(name, rate) for _event, name, rate in rate_limit_log} == {(client.rate_limit_name, WATSONX_RATE_LIMIT)}
        assert client.rate_limit_name.endswith("-run-7")

    def test_each_batch_request_is_rate_limited(self, rest, model_specs, rate_limit_log):
        """Every batch request of a multi-batch call is sent inside its own rate-limit window."""
        client = _make_client(enable_rate_limiting=True)

        def _call(*, json_data, **_kwargs):
            rate_limit_log.append(("request", client.rate_limit_name, WATSONX_RATE_LIMIT))
            return _response(len(json_data["inputs"]))

        rest.call_rest_json.side_effect = _call

        embeddings = client.generate_embeddings_batch(["a", "b", "c"])

        assert len(embeddings) == 3
        assert [event for event, _name, _rate in rate_limit_log] == ["enter", "request", "exit"] * 2


class TestResponseSizeChecks:
    """Responses whose number of vectors does not match the request."""

    @pytest.mark.parametrize("count", [0, 2], ids=["none", "too-many"])
    def test_single_request_needs_exactly_one_embedding(self, rest, model_specs, count):
        """A single-text request answered with 0 or 2 vectors raises INVALID_RESPONSE."""
        rest.call_rest_json.return_value = _response(count)
        client = _make_client()

        with pytest.raises(ExternalServiceError, match=f"Expected 1 embedding, got {count}") as exc_info:
            client.generate_embeddings("hello")

        assert exc_info.value.error_code == ErrorCode.INVALID_RESPONSE

    @pytest.mark.parametrize("count", [1, 3], ids=["too-few", "too-many"])
    def test_batch_needs_one_embedding_per_text(self, rest, model_specs, count):
        """A two-text batch answered with 1 or 3 vectors raises INVALID_RESPONSE."""
        rest.call_rest_json.return_value = _response(count)
        client = _make_client()

        with pytest.raises(ExternalServiceError, match=f"Expected 2 embeddings, got {count}") as exc_info:
            client.generate_embeddings_batch(["a", "b"])

        assert exc_info.value.error_code == ErrorCode.INVALID_RESPONSE


class TestTokenLimitFromModelSpecs:
    """``truncate_input_tokens`` sent with a request when the model spec is unusable."""

    def test_non_mapping_model_limits_fall_back_to_known_limit(self, rest, model_specs):
        """A spec whose ``model_limits`` is not a mapping is ignored and the built-in limit is sent."""
        model_specs.return_value = [{"model_id": MODEL, "model_limits": [{"max_sequence_length": 4096}]}]
        rest.call_rest_json.return_value = _response(1)
        client = _make_client()

        client.generate_embeddings("hello")

        payload = rest.call_rest_json.call_args.kwargs["json_data"]
        assert payload["parameters"]["truncate_input_tokens"] == WATSONX_MODEL_TOKEN_LIMITS[MODEL]
