# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Lets the model call tools until it answers or a limit is reached."""

import asyncio
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from docpipe.core.ports.llm_tool_calling_port import ToolCall, ToolChatReply
from docpipe.core.retrieval.application.agent.deadline import finish_by
from docpipe.core.retrieval.application.agent.prompts import (
    CHECK_NO_QUESTION,
    NO_QUESTION,
    QUERY_TABLES,
    REMINDER,
    SEARCH_TEXT,
)
from docpipe.core.retrieval.application.agent.steps import record_step
from docpipe.core.retrieval.application.agent.tools import AgentTools
from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentStep
from docpipe.core.retrieval.domain.ports.tool_calling_port import ToolCallingPort
from docpipe.core.retrieval.factories.config import AgentConfig
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# Less than this is not enough for a useful result.
_MIN_RESULT_CHARACTERS = 500
_RETRY_DELAY_SECONDS = 1.0
_REMOVED_RESULT = '{"removed": "This older result was removed to make room. Call the tool again if you need it."}'
# Some models write a call as text instead of making it.
_CALL_AS_TEXT = re.compile(
    rf"</?tool_call>|<function=|<(?:{SEARCH_TEXT}|{QUERY_TABLES})>|\"name\"\s*:\s*\"(?:{SEARCH_TEXT}|{QUERY_TABLES})\""
)


@dataclass(frozen=True, kw_only=True)
class LoopOutcome:
    """The answer of the model, or None when it did not finish, and what the loop has spent."""

    answer: str | None = None
    asks_nothing: bool = False
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class AgentLoop:
    """Runs one conversation. Create it for each request."""

    def __init__(
        self,
        *,
        model: ToolCallingPort,
        tools: AgentTools,
        config: AgentConfig,
        deadline: float,
        steps: list[AgentStep],
    ) -> None:
        """Set up a run that stops calling tools at ``deadline``, a time of ``time.monotonic()``.

        Each call of a tool is added to ``steps`` when it starts.
        """
        self._model = model
        self._tools = tools
        self._config = config
        self._deadline = deadline
        self._steps = steps
        # Kept free for the next turn of the model, which can list many calls.
        self._reserve = config.max_result_characters // 2
        self._useful_result = max(_MIN_RESULT_CHARACTERS, config.max_result_characters // 4)
        self._messages: list[dict[str, Any]] = []
        self._model_calls = 0
        self._tool_calls = 0
        self._input_tokens = 0
        self._output_tokens = 0

    async def run(self, *, system: str, user: str) -> LoopOutcome:
        """Let the model work until it answers, fails or reaches a limit."""
        self._messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        is_reminded = False
        while reply := await self._next_turn():
            if reply.tool_calls:
                calls = reply.tool_calls[: self._config.max_tool_calls - self._tool_calls]
                turn = self._calling_turn(content=reply.content, calls=calls)
                if not calls or not self._make_room(turn=turn, results=len(calls)):
                    break
                self._messages.append(turn)
                await self._run_calls(calls=calls)
                is_reminded = False
                continue

            text = (reply.content or "").strip()
            if reply.truncated:
                break
            reminder = REMINDER
            if text.startswith(NO_QUESTION):
                # The model can take a short question for a greeting, so it has to say this twice.
                if is_reminded:
                    return self._outcome(asks_nothing=True)
                reminder = CHECK_NO_QUESTION
            elif text and self._tools.evidence.has_searched and not _CALL_AS_TEXT.search(text):
                return self._outcome(answer=text)
            if is_reminded or not self._add(
                {"role": "assistant", "content": text}, {"role": "user", "content": reminder}
            ):
                break
            is_reminded = True
        return self._outcome()

    async def _next_turn(self) -> ToolChatReply | None:
        """Ask the model for its next turn, or return None when a limit is reached or it failed twice in a row."""
        # A connection that was lost for a moment must not lose the whole run.
        for delay in (_RETRY_DELAY_SECONDS, 0):
            # One call is kept for the answer that is written when a limit ends the run.
            if self._model_calls >= self._config.max_llm_calls - 1:
                return None
            try:
                return await self._ask()
            except TimeoutError:
                return None
            except Exception as error:
                # The error text can hold a host or a part of the conversation.
                logger.warning("A model call of the agent failed with %s", type(error).__name__)
                await asyncio.sleep(delay)
        return None

    async def _ask(self) -> ToolChatReply:
        """Ask the model for its next turn, within the time that is left."""
        self._model_calls += 1
        call = self._model.chat_with_tools(
            messages=self._messages,
            tools=self._tools.schemas,
            timeout_seconds=max(1.0, self._deadline - time.monotonic()),
        )
        reply = await finish_by(call, deadline=self._deadline)
        self._input_tokens += reply.input_tokens
        self._output_tokens += reply.output_tokens
        return reply

    def _add(self, *messages: dict[str, Any]) -> bool:
        """Add turns to the conversation, unless they are too long for it. What the model writes has no other limit."""
        if sum(_size(message) for message in messages) > self._room():
            return False
        self._messages += messages
        return True

    @staticmethod
    def _calling_turn(*, content: str | None, calls: Sequence[ToolCall]) -> dict[str, Any]:
        """Return the model's turn in the form that it has to be sent back."""
        return {
            "role": "assistant",
            "content": content or "",
            "tool_calls": [
                {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
                for call in calls
            ],
        }

    async def _run_calls(self, *, calls: Sequence[ToolCall]) -> None:
        """Run the calls one after another. They share the room, because the model has to get a result for each."""
        for calls_left, call in zip(range(len(calls), 0, -1), calls, strict=True):
            self._tool_calls += 1
            share = (self._room() - self._reserve) // calls_left
            result = await self._result(call=call, max_characters=min(share, self._config.max_result_characters))
            self._messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    async def _result(self, *, call: ToolCall, max_characters: int) -> str:
        """Run one call within the time that is left."""
        action = AgentAction(call.name) if call.name in (SEARCH_TEXT, QUERY_TABLES) else AgentAction.UNKNOWN_TOOL
        with record_step(steps=self._steps, action=action) as step:
            work = self._tools.call(call=call, max_characters=max_characters, step=step)
            try:
                return await finish_by(work, deadline=self._deadline)
            except TimeoutError:
                logger.warning("An agent tool did not finish in time")
                return '{"error": "timeout"}'

    def _make_room(self, *, turn: dict[str, Any], results: int) -> bool:
        """Remove the oldest results until a turn and its results fit, and return whether they do.

        One result can have its full length. Several can be shorter, so that the model keeps more of what it has read.
        """
        fixed = _size(turn) + self._reserve
        wanted = fixed + max(self._config.max_result_characters, results * self._useful_result)
        for index, message in enumerate(self._messages):
            if self._room() >= wanted:
                break
            if message["role"] == "tool":
                self._messages[index] = message | {"content": _REMOVED_RESULT}
        return self._room() >= fixed + results * _MIN_RESULT_CHARACTERS

    def _room(self) -> int:
        """Return how many characters the conversation can still take."""
        used = sum(_size(message) for message in self._messages)
        return self._config.max_context_characters - used - len(json.dumps(self._tools.schemas))

    def _outcome(self, *, answer: str | None = None, asks_nothing: bool = False) -> LoopOutcome:
        """Return the answer with what the run has spent."""
        return LoopOutcome(
            answer=answer,
            asks_nothing=asks_nothing,
            model_calls=self._model_calls,
            tool_calls=self._tool_calls,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
        )


def _size(message: dict[str, Any]) -> int:
    """Return how many characters of a message the model reads."""
    return len(message["content"]) + len(json.dumps(message.get("tool_calls", ""), ensure_ascii=False))
