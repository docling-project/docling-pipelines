# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for ``WatsonXClient.chat_with_tools``.

The HTTP session is replaced below the client that retries, so the tests count the real requests.
"""

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

from docpipe.core.ports.llm_tool_calling_port import ToolCall, ToolChatReply
from docpipe.exceptions.docpipe_exceptions import ExternalServiceError
from docpipe.integrations.watsonx.client import WatsonXClient

_TOOLS = [{"type": "function", "function": {"name": "search", "description": "d", "parameters": {}}}]
_MESSAGES = [
    {"role": "system", "content": "be brief"},
    {"role": "user", "content": "hi"},
    {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": "1", "type": "function", "function": {"name": "search", "arguments": "{}"}}],
    },
    {"role": "tool", "tool_call_id": "1", "content": "{}"},
]


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> WatsonXClient:
    monkeypatch.setattr("docpipe.integrations.watsonx.client.IAMTokenManager", MagicMock())
    return WatsonXClient(
        model_name="ibm/granite",
        api_key="key",  # pragma: allowlist secret
        container_id="project-1",
        api_base="https://wx.test",
    )


@pytest.fixture
def request_() -> Iterator[MagicMock]:
    with patch("requests.Session.request") as request:
        yield request


def _response(status_code: int = 200, **body: Any) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(body).encode()
    return response


def _chat(client: WatsonXClient, *, timeout_seconds: float = 7) -> ToolChatReply:
    return client.chat_with_tools(messages=_MESSAGES, tools=_TOOLS, timeout_seconds=timeout_seconds)


def test_calls_and_token_counts_are_returned(client: WatsonXClient, request_: MagicMock) -> None:
    calls = [
        {"id": "1", "function": {"name": "search", "arguments": '{"q": 1}'}},
        {"id": "2", "function": {"name": "x"}},
    ]
    request_.return_value = _response(
        choices=[{"message": {"tool_calls": calls}}], usage={"prompt_tokens": 9, "completion_tokens": 3}
    )

    assert _chat(client) == ToolChatReply(
        tool_calls=(ToolCall(id="1", name="search", arguments='{"q": 1}'), ToolCall(id="2", name="x", arguments="{}")),
        input_tokens=9,
        output_tokens=3,
    )


def test_reply_that_ran_out_of_tokens_is_marked(client: WatsonXClient, request_: MagicMock) -> None:
    request_.return_value = _response(choices=[{"message": {"content": "The to"}, "finish_reason": "length"}])

    assert _chat(client) == ToolChatReply(content="The to", truncated=True)


def test_conversation_is_sent_in_the_form_of_the_api(client: WatsonXClient, request_: MagicMock) -> None:
    request_.return_value = _response(choices=[{"message": {"content": "Done."}}])

    assert _chat(client, timeout_seconds=2.2) == ToolChatReply(content="Done.")

    sent = request_.call_args.kwargs["json"]
    assert sent["messages"][1] == {"role": "user", "content": [{"type": "text", "text": "hi"}]}
    assert [sent["messages"][index] for index in (0, 2, 3)] == [_MESSAGES[index] for index in (0, 2, 3)]
    assert (sent["tools"], sent["tool_choice_option"], sent["project_id"]) == (_TOOLS, "auto", "project-1")
    assert (sent["time_limit"], request_.call_args.kwargs["timeout"]) == (2200, 3)


@pytest.mark.parametrize(
    "failure", [requests.exceptions.ConnectionError("http://internal"), _response(503), _response()]
)
def test_failure_is_one_request_and_hides_the_text_of_the_provider(
    client: WatsonXClient, request_: MagicMock, failure: Any
) -> None:
    request_.side_effect = [failure]

    with pytest.raises(ExternalServiceError) as error:
        _chat(client)

    request_.assert_called_once()
    assert str(error.value).endswith("Chat with tools failed with WatsonX model 'ibm/granite'")
