# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for readability formula guards, thresholds and ReadabilityOperator input handling."""

import re
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.operators.quality.readability.readability_metrics import ReadabilityMetrics, split_sentences
from docpipe.core.operators.quality.readability.readability_operator import (
    DEFAULT_READABILITY_SCORES,
    ReadabilityOperator,
)


def _stats(**overrides: Any) -> dict[str, Any]:
    """Return a text-stats dict (keys as produced by ``text_stats``) with *overrides* applied."""
    stats: dict[str, Any] = {
        "words": 100,
        "sentences": 10,
        "syllables": 150,
        "complex_words": 10,
        "characters": 450,
        "word_list": [],
        "difficult_words": 0,
    }
    stats.update(overrides)
    return stats


# ---------------------------------------------------------------------------
# split_sentences / text_stats
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", "   "])
def test_split_sentences_of_blank_text_is_empty(text: str) -> None:
    """Blank text yields no sentences."""
    assert split_sentences(text) == []


def test_text_without_words_counts_one_sentence_and_no_words() -> None:
    """Text without letters has zero words, syllables and characters but still one sentence."""
    stats = ReadabilityMetrics().text_stats(text="42 - 7!")

    assert stats == _stats(
        words=0, sentences=1, syllables=0, complex_words=0, characters=0, word_list=[], difficult_words=0
    )


# ---------------------------------------------------------------------------
# Zero-count guards
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "formula",
    [
        "flesch_reading_ease",
        "flesch_kincaid_grade",
        "gunning_fog",
        "coleman_liau_index",
        "automated_readability_index",
        "dale_chall_readability_score",
        "spache_readability",
        "linsear_write_formula",
    ],
)
def test_word_based_formulas_score_zero_for_text_without_words(formula: str) -> None:
    """Formulas that divide by the word count return 0.0 for text without words."""
    metrics = ReadabilityMetrics()
    stats = metrics.text_stats(text="42 - 7!")

    assert getattr(metrics, formula)(stats=stats) == 0.0


@pytest.mark.parametrize("formula", ["smog_index", "mcalpine_eflaw"])
def test_sentence_based_formulas_score_zero_without_sentences(formula: str) -> None:
    """Formulas that divide by the sentence count return 0.0 for stats with zero sentences."""
    assert getattr(ReadabilityMetrics, formula)(stats=_stats(sentences=0)) == 0.0


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("difficult_words", "expected"),
    [
        # 5 % difficult words: 0.1579 * 5 + 0.0496 * 10, no adjustment
        (5, 0.1579 * 5 + 0.0496 * 10),
        # 6 % difficult words: above 5 %, so 3.6365 is added
        (6, 0.1579 * 6 + 0.0496 * 10 + 3.6365),
    ],
)
def test_dale_chall_adds_adjustment_only_above_five_percent(difficult_words: int, expected: float) -> None:
    """Dale-Chall adds 3.6365 when difficult words exceed 5 % of 100 words, not at exactly 5 %."""
    score = ReadabilityMetrics.dale_chall_readability_score(stats=_stats(difficult_words=difficult_words))

    assert score == pytest.approx(expected)


@pytest.mark.parametrize(("easy_words", "expected"), [(20, 9.0), (21, 10.5)])
def test_linsear_write_halves_raw_score_above_twenty(easy_words: int, expected: float) -> None:
    """A raw Linsear score of 20 gives 20/2 - 1; a raw score of 21 gives 21/2."""
    stats = _stats(word_list=["cat"] * easy_words, sentences=1)

    assert ReadabilityMetrics().linsear_write_formula(stats=stats) == expected


def test_linsear_write_counts_three_points_per_hard_word() -> None:
    """A word of three or more syllables counts 3; one easy and one hard word in one sentence give 4/2 - 1."""
    metrics = ReadabilityMetrics()
    assert metrics.count_syllables(word="beautiful") >= 3

    assert metrics.linsear_write_formula(stats=_stats(word_list=["cat", "beautiful"], sentences=1)) == 1.0


# ---------------------------------------------------------------------------
# ReadabilityOperator
# ---------------------------------------------------------------------------


def test_single_score_given_as_string_is_computed() -> None:
    """A score list given as one string computes that score only."""
    operator = ReadabilityOperator(config={"readability_score_list": "reading_time"})

    out, _ = operator.transform(pa.table({"content": ["one two three four"]}))

    assert out[0].column_names == ["content", "reading_time"]
    assert out[0]["reading_time"].to_pylist() == [4 / 200]


@pytest.mark.parametrize("content", ["", None])
def test_empty_or_null_content_scores_zero(content: str | None) -> None:
    """Empty and null content get 0.0 for every requested score."""
    operator = ReadabilityOperator(config={"readability_score_list": ["smog_index", "reading_time"]})

    out, _ = operator.transform(pa.table({"content": pa.array([content], type=pa.string())}))

    assert out[0]["smog_index"].to_pylist() == [0.0]
    assert out[0]["reading_time"].to_pylist() == [0.0]


def test_missing_content_column_raises() -> None:
    """transform() raises ValueError naming the configured content column when it is absent."""
    operator = ReadabilityOperator(config={"doc_column": "body"})

    with pytest.raises(ValueError, match=re.escape("Content column 'body' not found in table")):
        operator.transform(pa.table({"content": ["text"]}))


def test_validate_accepts_supported_scores() -> None:
    """A score list drawn from the supported scores produces no warning."""
    warnings: list[str] = []
    operator = ReadabilityOperator(config={"readability_score_list": DEFAULT_READABILITY_SCORES[:2]})

    operator.validate([], warnings, ["content"])

    assert warnings == []


@pytest.mark.xfail(strict=True, reason="#803: empty readability_score_list makes transform() raise IndexError")
def test_empty_score_list_returns_table_unchanged() -> None:
    """With no scores selected (validate() only warns), transform() returns the input columns unchanged."""
    table = pa.table({"content": ["Some text."]})

    out, _ = ReadabilityOperator(config={"readability_score_list": []}).transform(table)

    assert out[0].equals(table)
