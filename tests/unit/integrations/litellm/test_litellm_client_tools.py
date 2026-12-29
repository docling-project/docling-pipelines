# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for ``LiteLLMLLMClient.chat_with_tools``. No provider is called."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.ports.llm_tool_calling_port import ToolCall, ToolChatReply
from docpipe.exceptions.docpipe_exceptions import ExternalServiceError
from docpipe.integrations.litellm.client import LiteLLMLLMClient

_TOOLS = [{"type": "function", "function": {"name": "search", "description": "d", "parameters": {}}}]
_MESSAGES = [{"role": "user", "content": "hello"}]


def _client(**settings: Any) -> LiteLLMLLMClient:
    client = LiteLLMLLMClient(model_name="gpt-4", api_key="test-key", **settings)  # pragma: allowlist secret
    client.litellm = MagicMock()
    return client


def _reply(*, usage: Any = None, **message: Any) -> SimpleNamespace:
    message = {"content": None, "tool_calls": None, **message}
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(**message))], usage=usage)


def _call(call_id: str, arguments: str | None) -> SimpleNamespace:
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name="search", arguments=arguments))


def _chat(client: LiteLLMLLMClient) -> ToolChatReply:
    return client.chat_with_tools(messages=_MESSAGES, tools=_TOOLS, timeout_seconds=7)


def test_calls_are_returned_as_the_model_wrote_them() -> None:
    client = _client()
    usage = SimpleNamespace(prompt_tokens=11, completion_tokens=5)
    client.litellm.completion.return_value = _reply(tool_calls=[_call("1", '{"q"'), _call("2", None)], usage=usage)

    assert _chat(client) == ToolChatReply(
        tool_calls=(ToolCall(id="1", name="search", arguments='{"q"'), ToolCall(id="2", name="search", arguments="{}")),
        input_tokens=11,
        output_tokens=5,
    )
    assert client.litellm.completion.call_args.kwargs["tools"] == _TOOLS


def test_text_without_usage() -> None:
    client = _client()
    client.litellm.completion.return_value = _reply(content="Done.")

    assert _chat(client) == ToolChatReply(content="Done.")


def test_reply_that_ran_out_of_tokens_is_marked() -> None:
    client = _client()
    client.litellm.completion.return_value = _reply(content="The to")
    client.litellm.completion.return_value.choices[0].finish_reason = "length"

    assert _chat(client) == ToolChatReply(content="The to", truncated=True)


def test_one_request_whatever_the_settings_say() -> None:
    client = _client(num_retries=5, timeout=600, temperature=0)
    client.litellm.completion.side_effect = RuntimeError("no route to http://internal")

    with pytest.raises(ExternalServiceError) as error:
        _chat(client)

    client.litellm.completion.assert_called_once()
    sent = client.litellm.completion.call_args.kwargs
    assert (sent["num_retries"], sent["max_retries"], sent["timeout"], sent["temperature"]) == (0, 0, 7, 0)
    assert "internal" not in str(error.value)
