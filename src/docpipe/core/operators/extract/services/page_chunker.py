# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Splits document content into chunks that fit a token budget."""

import math
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class PageChunk:
    """A part of a document that fits one LLM call.

    Attributes:
        content: Text of the chunk.
        token_count: Estimated number of tokens in ``content``.
        page_numbers: 1-based pages covered by the chunk. Empty when the source has no page information.
    """

    content: str
    token_count: int
    page_numbers: list[int] = field(default_factory=list)


def default_estimate_tokens(text: str) -> int:
    """Estimate the token count of a text as one token per four characters, rounded up."""
    return math.ceil(len(text) / 4)


def build_markdown_chunks(
    *,
    content: str,
    budget_tokens: int,
    estimate_tokens: Callable[[str], int] = default_estimate_tokens,
) -> list[PageChunk]:
    """Split text without page information into chunks, on line boundaries where possible.

    No text is lost: joining the content of all chunks gives the input back. A single line that
    exceeds the budget is split, preferably at a space.

    Args:
        content: Full document text.
        budget_tokens: Maximum tokens per chunk.
        estimate_tokens: Token counting function.

    Returns:
        Chunks in document order. Empty when ``content`` is empty.

    Raises:
        ValueError: If ``budget_tokens`` is smaller than 1.
    """
    if budget_tokens < 1:
        raise ValueError("'budget_tokens' must be at least 1")

    chunks: list[PageChunk] = []
    current: list[str] = []
    current_tokens = 0

    for line in content.splitlines(keepends=True):
        for part in _split_text(text=line, budget_tokens=budget_tokens, estimate_tokens=estimate_tokens):
            part_tokens = estimate_tokens(part)
            if current and current_tokens + part_tokens > budget_tokens:
                # Each line is rounded up on its own, so the sum can be far above the real size.
                current = ["".join(current)]
                current_tokens = estimate_tokens(current[0])
            if current and current_tokens + part_tokens > budget_tokens:
                chunks.append(PageChunk(content="".join(current), token_count=current_tokens))
                current, current_tokens = [], 0
            current.append(part)
            current_tokens += part_tokens

    if current:
        chunks.append(PageChunk(content="".join(current), token_count=current_tokens))
    return chunks


def _split_text(*, text: str, budget_tokens: int, estimate_tokens: Callable[[str], int]) -> list[str]:
    """Split a text into parts within the budget, preferably after a space."""
    parts: list[str] = []
    rest = text
    while estimate_tokens(rest) > budget_tokens and len(rest) > 1:
        size = _longest_prefix(text=rest, budget_tokens=budget_tokens, estimate_tokens=estimate_tokens)
        space = rest.rfind(" ", size // 2, size)
        cut = space + 1 if space != -1 else size
        parts.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        parts.append(rest)
    return parts


def _longest_prefix(*, text: str, budget_tokens: int, estimate_tokens: Callable[[str], int]) -> int:
    """Return the length of the longest prefix within the budget, and at least 1."""
    # Grow from a small size, so that a very long line is not measured in full for each part.
    high = 1
    while high < len(text) and estimate_tokens(text[:high]) <= budget_tokens:
        high = min(high * 2, len(text))
    low = 1
    while low < high:
        middle = (low + high + 1) // 2
        if estimate_tokens(text[:middle]) <= budget_tokens:
            low = middle
        else:
            high = middle - 1
    return low
