# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Prompt budget builder for assembling bounded synthesis prompts."""

from slack_answerer.domain.models import (
    RetrievedChunk,
    ThreadContext,
    ThreadMessage,
)
from slack_kafka_contracts.constants import CANONICAL_BOT_REPLY_FOOTER

TRUNCATION_NOTE = "[Note: Thread context before window boundaries or exceeding length limits is truncated.]"


class PromptBudgetBuilder:
    """Assembles synthesis prompts trimmed to a strict token budget.

    Drops lowest-ranked retrieved excerpts first, then truncates oldest live thread messages, ensuring
    model calls never exceed context limits. Marks thread context truncation clearly in the prompt.
    """

    def __init__(self, *, max_prompt_tokens: int = 3000) -> None:
        """Initialize the builder with a maximum prompt token budget."""
        self._max_tokens = max(50, max_prompt_tokens)

    def build_prompt(
        self,
        *,
        question: str,
        retrieved_chunks: list[RetrievedChunk],
        thread_context: ThreadContext | None = None,
    ) -> str:
        """Assemble and return the complete prompt within the configured token budget."""
        chunks = sorted(retrieved_chunks, key=lambda c: c.score, reverse=True)
        ctx = thread_context or ThreadContext(parent=None, replies=[], truncated=False)
        replies = list(ctx.replies)
        was_truncated = ctx.truncated

        # Iteratively trim if over budget
        prompt = self._render(
            question=question,
            chunks=chunks,
            parent=ctx.parent,
            replies=replies,
            truncated=was_truncated,
        )

        # 1. Drop lowest-ranked retrieved chunks first
        while self._estimate_tokens(prompt) > self._max_tokens and len(chunks) > 1:
            chunks.pop()
            prompt = self._render(
                question=question,
                chunks=chunks,
                parent=ctx.parent,
                replies=replies,
                truncated=was_truncated,
            )

        # 2. If still over budget, drop oldest thread replies
        while self._estimate_tokens(prompt) > self._max_tokens and replies:
            replies.pop(0)
            was_truncated = True
            prompt = self._render(
                question=question,
                chunks=chunks,
                parent=ctx.parent,
                replies=replies,
                truncated=was_truncated,
            )

        # 3. Final drop of remaining chunk if still over budget
        if self._estimate_tokens(prompt) > self._max_tokens and chunks:
            chunks.clear()
            prompt = self._render(
                question=question,
                chunks=chunks,
                parent=ctx.parent,
                replies=replies,
                truncated=was_truncated,
            )

        return prompt

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Approximate token count using ~4 characters per token."""
        return max(1, len(text) // 4)

    @staticmethod
    def _render(
        *,
        question: str,
        chunks: list[RetrievedChunk],
        parent: ThreadMessage | None,
        replies: list[ThreadMessage],
        truncated: bool,
    ) -> str:
        """Format the full prompt template."""
        sections: list[str] = [
            "You are a helpful Slack assistant for this channel.",
            "Answer the question accurately based ONLY on the provided channel excerpts and live thread context.",
            "If the provided information does not contain enough evidence to answer reliably, state clearly that you do not have enough information.",
            "Cite supporting messages using their permalinks where available.",
            f"Always conclude your answer with the exact footer:\n{CANONICAL_BOT_REPLY_FOOTER}",
            "",
            "=== CHANNEL INDEXED EXCERPTS ===",
        ]

        if not chunks:
            sections.append("(No indexed excerpts available for this question)")
        else:
            for idx, chunk in enumerate(chunks, start=1):
                link_text = f" (Permalink: {chunk.permalink})" if chunk.permalink else ""
                sections.append(f"[{idx}] Score: {chunk.score:.2f}{link_text}\n{chunk.content}\n")

        sections.append("\n=== LIVE THREAD CONTEXT ===")
        if parent is not None:
            sections.append(f"Thread Parent (User {parent.user_id}, ts={parent.ts}): {parent.text}")

        if replies:
            sections.append("Recent Replies (oldest to newest):")
            for rep in replies:
                sections.append(f"- User {rep.user_id} (ts={rep.ts}): {rep.text}")

        if truncated:
            sections.append(TRUNCATION_NOTE)

        if parent is None and not replies:
            sections.append("(No thread context)")

        sections.extend(
            [
                "",
                "=== USER QUESTION ===",
                question,
                "",
                "=== YOUR ANSWER ===",
            ]
        )

        return "\n".join(sections)
