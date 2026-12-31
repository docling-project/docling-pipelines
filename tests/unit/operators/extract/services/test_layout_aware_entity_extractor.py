# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for entity extraction across several LLM calls. No operator or provider is involved."""

import copy
import json
from unittest.mock import patch

import pytest

from docpipe.core.operators.extract.services import layout_aware_entity_extractor as module
from docpipe.core.operators.extract.services.layout_aware_entity_extractor import (
    MIN_CONTENT_TOKENS,
    RETRY_NOTE,
    EntityExtractionChunksError,
    LayoutAwareEntityExtractor,
    is_complete,
    merge_entities,
)

pytestmark = pytest.mark.unit

THREE_PARTS = "".join(f"line {number:04d}\n" for number in range(250))


class FakeModel:
    """Returns prepared replies in order and records the prompts."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, *, system_prompt, user_prompt):
        self.prompts.append(user_prompt)
        reply = self.replies.pop(0) if self.replies else {}
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def _extractor(model, **kwargs):
    kwargs.setdefault("max_content_tokens", 450)
    return LayoutAwareEntityExtractor(
        llm_call=model, build_prompt=lambda *, content, schema: ("system", content), **kwargs
    )


def test_document_that_fits_is_sent_unchanged_in_one_call():
    model = FakeModel({"a": 1})

    outcome = _extractor(model).extract(content="  short text\n")

    assert model.prompts == ["  short text\n"]
    assert (outcome.entities, outcome.llm_calls, outcome.failed_chunks) == ({"a": 1}, 1, 0)


def test_every_line_of_a_long_document_is_sent():
    model = FakeModel()

    outcome = _extractor(model).extract(content=THREE_PARTS)

    assert outcome.llm_calls == len(model.prompts) == 3
    assert "".join(model.prompts) == THREE_PARTS


def test_header_of_a_split_table_is_repeated_and_no_row_is_sent_twice():
    header = "| Item   | Price |\n|--------|-------|\n"
    rows = "".join(f"| item {number:03d} | {number} |\n" for number in range(200))
    model = FakeModel()

    _extractor(model).extract(content=f"Invoice\n\n{header}{rows}\nTotal: 5\n")

    assert len(model.prompts) > 3
    short = "| Item | Price |\n|---|---|\n"
    assert all(prompt.startswith(f"{short}| item ") for prompt in model.prompts[1:])
    sent = model.prompts[0] + "".join(prompt.removeprefix(short) for prompt in model.prompts[1:])
    assert sent == f"Invoice\n\n{header}{rows}\nTotal: 5\n"


@pytest.mark.parametrize(
    ("previous", "content", "expected"),
    [
        ("| A |\n|---|\n| 1 |\n", "| 2 |\n", "| A |\n|---|\n"),
        ("| A |\n| :-: |\n", "| 2 |\n", "| A |\n| :-: |\n"),
        ("text\n| A |\n", "|---|\n| 1 |\n", "| A |\n"),
        ("| A |\n|---|\n| 1 |\n", "text\n| 2 |\n", ""),
        ("| A |\n|---|\n| 1 |\n\n", "| B |\n|---|\n", ""),
        ("| 1 |\n| 2 |\n| 3 |\n", "| 4 |\n", ""),
        (f"| {'A' * 700} |\n|---|\n| 1 |\n", "| 2 |\n", ""),
        ("", "| 1 |\n", ""),
    ],
)
def test_table_header_of_the_next_part(previous, content, expected):
    open_rows = module._open_table_rows(text=previous, earlier=[])

    assert module._table_header(open_rows=open_rows, content=content) == expected


def test_prompts_stay_within_the_limit():
    model = FakeModel()

    _extractor(model, max_content_tokens=None, max_input_tokens=600).extract(content="word " * 3000)

    assert len(model.prompts) > 1
    assert all(module.default_estimate_tokens("system" + prompt) <= 600 for prompt in model.prompts)


def test_results_of_all_parts_are_merged_in_order():
    model = FakeModel(
        {"vendor": "ACME Corporation", "items": [{"id": 1}, {"id": 2}]},
        {"vendor": None, "items": [{"id": None}]},
        {"vendor": "ACME", "total": 0, "items": [{"id": 3}]},
    )

    outcome = _extractor(model).extract(content=THREE_PARTS)

    assert outcome.entities == {"vendor": "ACME Corporation", "items": [{"id": 1}, {"id": 2}, {"id": 3}], "total": 0}


def test_stops_when_all_scalars_are_filled():
    model = FakeModel({"a": "1", "b": {"c": None}}, {"b": {"c": True}})

    outcome = _extractor(model).extract(content=THREE_PARTS, template={"a": None, "b": {"c": None}})

    assert outcome.llm_calls == 2
    assert outcome.entities == {"a": "1", "b": {"c": True}}


@pytest.mark.parametrize(
    ("replies", "expected", "calls"),
    [
        ([False, True], True, 2),
        (["false", "true"], "true", 2),
        ([True], True, 1),
        ([False, False, False], False, 3),
        ([False, None, False], False, 3),
    ],
)
def test_true_in_a_later_part_replaces_false(replies, expected, calls):
    model = FakeModel(*({"a": reply} for reply in replies))

    outcome = _extractor(model).extract(content=THREE_PARTS, template={"a": None})

    assert outcome.entities == {"a": expected}
    assert outcome.llm_calls == calls


@pytest.mark.parametrize("template", [None, {}])
def test_without_a_schema_all_parts_are_processed(template):
    model = FakeModel({"a": "1"}, {"b": "2"}, {"c": "3"})

    outcome = _extractor(model).extract(content=THREE_PARTS, template=template)

    assert outcome.llm_calls == 3
    assert outcome.entities == {"a": "1", "b": "2", "c": "3"}


@pytest.mark.parametrize(
    "bad_replies",
    [
        ["not json", "not json"],
        ["[1, 2]", ""],
        ["{}", '{"id": 1}'],
        ["not json", RuntimeError("timeout")],
        [RuntimeError("timeout")],
    ],
)
def test_failed_part_is_skipped_and_counted(bad_replies):
    model = FakeModel({"a": "1"}, *bad_replies, {"b": ["2"]})

    outcome = _extractor(model).extract(content=THREE_PARTS, template={"a": None, "b": [None]})

    assert outcome.entities == {"a": "1", "b": ["2"]}
    assert (outcome.failed_chunks, outcome.chunks, outcome.llm_calls) == (1, 3, 2 + len(bad_replies))


@pytest.mark.parametrize("bad_reply", ["", "not json", '{"a": "cut o', "[1, 2]", "{}", '{"id": 1}'])
@pytest.mark.parametrize("content", ["short", THREE_PARTS])
def test_unusable_reply_is_asked_for_once_more(content, bad_reply):
    good = {"a": "1"}
    model = FakeModel(bad_reply, good, good, good)

    outcome = _extractor(model).extract(content=content, template={"a": None, "b": []})

    assert outcome.entities == good
    assert outcome.failed_chunks == 0
    assert outcome.llm_calls == outcome.chunks + 1
    assert model.prompts[1] == model.prompts[0] + RETRY_NOTE


def test_null_fields_and_replies_without_a_schema_are_usable():
    assert _extractor(FakeModel({"a": None})).extract(content="short", template={"a": None}).llm_calls == 1
    assert _extractor(FakeModel({})).extract(content="short").llm_calls == 1
    assert _extractor(FakeModel('[{"a": 1}]')).extract(content="short").entities == {"a": 1}


def test_part_with_an_empty_object_is_not_a_failure():
    model = FakeModel({"a": "1"}, "{}", "{}", {"b": ["2"]})

    outcome = _extractor(model).extract(content=THREE_PARTS, template={"a": None, "b": [None]})

    assert outcome.entities == {"a": "1", "b": ["2"]}
    assert (outcome.failed_chunks, outcome.llm_calls) == (0, 4)


def test_document_fails_when_all_parts_are_empty_objects():
    with pytest.raises(EntityExtractionChunksError, match="empty"):
        _extractor(FakeModel()).extract(content=THREE_PARTS, template={"a": None})


def test_repeated_request_stays_within_the_limit():
    model = FakeModel(*["x" * 5000] * 100)

    with pytest.raises(EntityExtractionChunksError):
        _extractor(model, max_content_tokens=None, max_input_tokens=600).extract(content="word " * 3000)

    assert any(prompt.endswith(RETRY_NOTE) for prompt in model.prompts)
    assert all(module.default_estimate_tokens("system" + prompt) <= 600 for prompt in model.prompts)


def test_unusable_reply_is_not_logged():
    with patch.object(module, "logger") as logger, pytest.raises(Exception) as error:
        _extractor(FakeModel("secret 1", "secret 2")).extract(content="short", doc_id="doc-7")

    assert "secret" not in f"{logger.mock_calls}{error.value}"
    assert "doc-7" in logger.warning.call_args.args


def test_warns_when_only_the_table_header_exceeds_the_limit():
    model = FakeModel()

    with patch.object(module, "logger") as logger:
        _extractor(model, max_content_tokens=None, max_input_tokens=300).extract(content=THREE_PARTS)

    assert "max_input_tokens" in logger.warning.call_args.args[0]


def test_document_fails_when_all_parts_fail():
    model = FakeModel("bad", "bad", "bad", "bad", RuntimeError("model timeout"))

    with pytest.raises(EntityExtractionChunksError, match=r"all 3 parts.*model timeout"):
        _extractor(model).extract(content=THREE_PARTS)


def test_fatal_error_stops_at_once():
    model = FakeModel({"a": "1"}, PermissionError("invalid key"))

    with pytest.raises(PermissionError):
        _extractor(model, is_fatal_error=lambda exc: isinstance(exc, PermissionError)).extract(content=THREE_PARTS)
    assert len(model.prompts) == 2


@pytest.mark.parametrize("reply", ["not json", "[1, 2]", "{}", '{"id": 1}'])
def test_single_call_fails_after_two_unusable_replies(reply):
    model = FakeModel(reply, reply, {"a": 1})

    with pytest.raises(Exception, match="JSON"):
        _extractor(model).extract(content="short", template={"a": None})
    assert len(model.prompts) == 2


def test_error_of_a_single_call_is_raised():
    with pytest.raises(RuntimeError, match="timeout"):
        _extractor(FakeModel(RuntimeError("timeout"))).extract(content="short")


@pytest.mark.parametrize(
    ("reply", "expected"), [('[{"a": 1}]', {"a": 1}), ('[{"a": 1}, {"a": 2}]', {}), ("[1]", {}), ('"text"', {})]
)
def test_single_call_result_is_always_an_object(reply, expected):
    assert _extractor(FakeModel(reply)).extract(content="short").entities == expected


def test_large_schema_leaves_the_minimum_and_warns():
    model = FakeModel()
    extractor = LayoutAwareEntityExtractor(
        llm_call=model, build_prompt=lambda *, content, schema: ("s" * 20000, content), max_input_tokens=4096
    )

    with patch.object(module, "logger") as logger:
        extractor.extract(content="x" * (MIN_CONTENT_TOKENS * 4))

    assert len(model.prompts) == 1
    assert "max_input_tokens" in logger.warning.call_args.args[0]


def test_custom_token_estimator_is_used():
    model = FakeModel()

    _extractor(model, estimate_tokens=len).extract(content="x" * 460)

    assert len(model.prompts) > 1


@pytest.mark.parametrize(
    ("target", "source", "expected"),
    [
        ({"a": ""}, {"a": "x"}, {"a": "x"}),
        ({"a": 0}, {"a": 5}, {"a": 0}),
        ({"a": False}, {"a": True}, {"a": True}),
        ({"a": True}, {"a": False}, {"a": True}),
        ({"a": False}, {"a": "yes"}, {"a": False}),
        ({"a": 0}, {"a": True}, {"a": 0}),
        ({"a": {"b": "False"}}, {"a": {"b": "True"}}, {"a": {"b": "True"}}),
        ({"a": " "}, {"a": "x"}, {"a": "x"}),
        ({"a": {"b": None, "c": 1}}, {"a": {"b": 2, "c": 3}}, {"a": {"b": 2, "c": 1}}),
        ({"a": None}, {"a": [1]}, {"a": [1]}),
        ({"a": "x"}, {"a": [1]}, {"a": "x"}),
        ({"a": {"b": None}}, {"a": "text"}, {"a": "text"}),
        ({"a": [1]}, {"a": None}, {"a": [1]}),
        ({}, {"a": None}, {"a": None}),
        ({}, {"a": [{"b": None}]}, {"a": []}),
        ({}, {"a": {"b": [{"c": None}, {"c": 1}]}}, {"a": {"b": [{"c": 1}]}}),
        ({"a": None}, {"a": {"b": [{"c": None}, {"c": 1}]}}, {"a": {"b": [{"c": 1}]}}),
        ({"a": [{"d": 1}]}, {"a": [{"d": 2, "e": [{"f": None}]}]}, {"a": [{"d": 1}, {"d": 2, "e": []}]}),
    ],
)
def test_merge_rules(target, source, expected):
    before = copy.deepcopy(source)

    merge_entities(target=target, source=source)

    assert target == expected
    assert source == before


def test_merge_does_not_share_objects_with_the_source():
    target: dict = {}
    source = {"a": {"b": [1]}}

    merge_entities(target=target, source=source)
    merge_entities(target=target, source={"a": {"b": [2]}})

    assert source == {"a": {"b": [1]}}


@pytest.mark.parametrize(
    ("template", "entities", "expected"),
    [
        (None, {"a": 1}, False),
        ({}, {"a": 1}, False),
        ({"a": None}, {"a": "1"}, True),
        ({"a": None}, {"a": ""}, False),
        ({"a": None}, {}, False),
        ({"a": None}, {"a": False}, False),
        ({"a": None}, {"a": "false"}, False),
        ({"a": None}, {"a": True}, True),
        ({"a": None}, {"a": 0}, True),
        ({"a": "<one of: x, y>"}, {"a": "x"}, True),
        ({"a": [{"b": None}]}, {"a": [{"b": 1}]}, False),
        ({"a": None}, {"a": [1]}, False),
        ({"a": {"b": None}}, {"a": {"b": 1}}, True),
        ({"a": {"b": None}}, {"a": "text"}, False),
        ({"a": None}, {"a": "1", "extra": [1]}, False),
        ({"a": {"b": None}}, {"a": {"b": 1, "extra": [1]}}, False),
    ],
)
def test_is_complete(template, entities, expected):
    assert is_complete(template=template, entities=entities) is expected
