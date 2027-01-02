# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for splitting document text into chunks."""

import pytest

from docpipe.core.operators.extract.services.page_chunker import build_markdown_chunks, default_estimate_tokens

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("text", "expected"), [("", 0), ("a", 1), ("abcd", 1), ("abcde", 2)])
def test_default_estimate_rounds_up(text, expected):
    assert default_estimate_tokens(text) == expected


@pytest.mark.parametrize(
    "content",
    [
        "short",
        "line one\nline two\n\nline three\n" * 50,
        "word " * 1000,
        "x" * 5000,
        "\u00fc\u4e2d\u6587 text\r\n" * 200,
        "no newline at the end\n" * 40 + "end",
    ],
)
def test_chunks_fit_the_budget_and_lose_no_text(content):
    chunks = build_markdown_chunks(content=content, budget_tokens=50)

    assert "".join(chunk.content for chunk in chunks) == content
    assert all(default_estimate_tokens(chunk.content) <= 50 for chunk in chunks)


def test_chunks_break_on_lines_and_claim_no_pages():
    lines = [f"line {number:03d}\n" for number in range(100)]

    chunks = build_markdown_chunks(content="".join(lines), budget_tokens=20)

    assert len(chunks) > 1
    assert all(chunk.content.endswith("\n") for chunk in chunks)
    assert all(chunk.page_numbers == [] for chunk in chunks)


def test_short_lines_fill_the_budget():
    chunks = build_markdown_chunks(content="a\n" * 1000, budget_tokens=256)

    assert len(chunks) == 2
    assert all(default_estimate_tokens(chunk.content) <= 256 for chunk in chunks)


def test_long_line_breaks_after_a_space():
    chunks = build_markdown_chunks(content="word " * 200, budget_tokens=13)

    assert all(chunk.content.endswith(" ") for chunk in chunks)


def test_empty_content_has_no_chunks():
    assert build_markdown_chunks(content="", budget_tokens=10) == []


def test_character_above_the_budget_does_not_loop():
    chunks = build_markdown_chunks(content="abc", budget_tokens=1, estimate_tokens=lambda text: 5 * len(text))

    assert [chunk.content for chunk in chunks] == ["a", "b", "c"]


def test_budget_must_be_positive():
    with pytest.raises(ValueError, match="budget_tokens"):
        build_markdown_chunks(content="abc", budget_tokens=0)
