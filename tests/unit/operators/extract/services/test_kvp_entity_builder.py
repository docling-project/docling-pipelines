# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for key-value records and their inverse."""

import json

import pytest

from docpipe.core.operators.extract.services.kvp_entity_builder import (
    build_kvp_entities,
    iter_leaf_paths,
    kvp_entities_to_dict,
)

pytestmark = pytest.mark.unit


def _labels(extracted):
    return [(r["key"]["semantic_label"], r["value"]["raw_text"]) for r in build_kvp_entities(extracted=extracted)]


def _cells(extracted):
    return [
        (r["key"]["semantic_label"], r["value"]["raw_text"], r["table_row_index"], r["table_col_index"])
        for r in build_kvp_entities(extracted=extracted)
    ]


def test_plain_field_record():
    assert build_kvp_entities(extracted={"invoice_number": "INV-102"}) == [
        {
            "id": "KVP_000001",
            "type": "only_value",
            "key": {
                "id": "KEY_000001",
                "raw_text": None,
                "normalized_text": None,
                "bbox": None,
                "semantic_label": "invoice_number",
            },
            "value": {"id": "VALUE_000001", "raw_text": "INV-102", "normalized_text": "INV-102", "bbox": None},
            "page_number": None,
            "confidence": 0.0,
            "status": "not_found",
        }
    ]


def test_table_cell_record_with_location():
    location = {"status": "found", "page": 1, "bbox": [388.811, 306.09, 402.84, 313.09], "confidence": 1.0}

    record = build_kvp_entities(
        extracted={"items": [{"amount": "175"}]}, grounding={"fields": {"items[0].amount": location}}
    )[0]

    assert record["value"]["bbox"] == {"x": 388.81, "y": 306.09, "width": 14.03, "height": 7.0, "page_number": 1}
    assert (record["page_number"], record["confidence"], record["status"]) == (1, 1.0, "found")
    assert record["group_id"] == "KVP_GROUP_items_000000"
    assert record["table_id"] == "KVP_TABLE_items"
    assert (record["table_name"], record["table_row_index"], record["table_col_index"]) == ("items", 0, 0)


@pytest.mark.parametrize(
    ("extracted", "expected"),
    [
        ({"vendor": {"address": {"city": "Pune"}}}, [("vendor.address.city", "Pune")]),
        ({"tags": ["a", "b"]}, [("tags[0]", "a"), ("tags[1]", "b")]),
        ({"a": None, "b": "", "c": [], "d": {}, "e": [None], "f": " \n"}, []),
        ({"n": 5, "f": 1.5, "t": True, "z": 0}, [("n", "5"), ("f", "1.5"), ("t", "true"), ("z", "0")]),
        ({"mixed": ["x", {"y": 1}]}, [("mixed[0]", "x"), ("mixed[1].y", "1")]),
        ({}, []),
    ],
)
def test_records_outside_tables(extracted, expected):
    assert _labels(extracted) == expected


def test_rows_have_all_columns_in_first_seen_order():
    assert _cells({"t": [{"a": "1"}, {"b": "2", "a": "3"}]}) == [
        ("t.a", "1", 0, 0),
        ("t.b", None, 0, 1),
        ("t.a", "3", 1, 0),
        ("t.b", "2", 1, 1),
    ]


@pytest.mark.parametrize("text", ["", "  "])
def test_empty_text_in_a_cell_is_null(text):
    records = build_kvp_entities(extracted={"t": [{"a": "1", "b": "x"}, {"a": text, "b": "y"}]})

    [empty] = [r for r in records if r["key"]["semantic_label"] == "t.a" and r["table_row_index"] == 1]
    assert empty["value"]["raw_text"] is None
    assert empty["status"] == "not_found"


def test_table_in_a_nested_object():
    records = build_kvp_entities(extracted={"vendor": {"contacts": [{"email": "a"}, {"email": "b"}]}})

    assert [(r["key"]["semantic_label"], r["table_name"], r["table_row_index"]) for r in records] == [
        ("vendor.contacts.email", "vendor.contacts", 0),
        ("vendor.contacts.email", "vendor.contacts", 1),
    ]


def test_nested_values_in_cells():
    assert _cells({"t": [{"tax": None, "codes": ["A", "B"]}, {"tax": {"rate": "5"}, "codes": ["C"]}]}) == [
        ("t.codes[0]", "A", 0, 0),
        ("t.codes[1]", "B", 0, 1),
        ("t.tax.rate", None, 0, 2),
        ("t.codes[0]", "C", 1, 0),
        ("t.tax.rate", "5", 1, 2),
    ]


@pytest.mark.parametrize(
    "extracted",
    [
        {"a": "1", "vendor": {"city": "Pune", "contacts": [{"email": "x"}, {"email": None}]}},
        {"t": [{"a": "1", "codes": ["A", "B"]}, {"a": "2", "codes": ["C"]}]},
        {"tags": ["a", "b"], "mixed": ["x", {"rows": [{"k": "1"}]}]},
        {"t": [{"n": {"m": [{"x": "1"}, {"x": "2"}]}}]},
        {"t": [{"x": {"y": "2"}}, {"x": "1"}]},
        {"t": [{"x": "1"}, {"x": {"y": "2"}}]},
        {"t": [{"x": {"y": "1"}}, {"x": ["a"]}]},
        {"t": [{"s": [{"x": "1"}, {"x": "2"}]}, {"s": [{"x": "3"}]}]},
        {"t": [{"s": [{"x": "1"}, {"x": "2", "y": None}]}, {"s": [{"x": "3"}]}]},
        {},
    ],
)
def test_round_trip(extracted):
    records = json.loads(json.dumps(build_kvp_entities(extracted=extracted)))

    assert kvp_entities_to_dict(kvps=records) == extracted
    assert kvp_entities_to_dict(kvps=records[::-1]) == extracted


def test_row_without_a_list_gets_no_items():
    records = build_kvp_entities(extracted={"t": [{"a": "1"}, {"a": "2", "s": [{"k": "v"}]}]})

    assert kvp_entities_to_dict(kvps=records) == {"t": [{"a": "1"}, {"a": "2", "s": [{"k": "v"}]}]}


def test_leaf_paths_match_the_locations_of_the_records():
    extracted = {"a": {"b": "1"}, "t": [{"c": None}, {"c": "2", "l": ["3"]}], "tags": ["4"]}
    paths = [path for path, _ in iter_leaf_paths(extracted=extracted)]
    grounding = {"fields": {path: {"page": 7} for path in paths}}

    records = build_kvp_entities(extracted=extracted, grounding=grounding)

    assert paths == ["a.b", "t[1].c", "t[1].l[0]", "tags[0]"]
    assert [r["page_number"] for r in records if r["value"]["raw_text"]] == [7, 7, 7, 7]


def test_huge_index_does_not_allocate_a_list():
    record = build_kvp_entities(extracted={"tags": ["a"]})[0]
    record["key"]["semantic_label"] = "tags[999999999999]"

    assert kvp_entities_to_dict(kvps=[record]) == {"tags": ["a"]}


def test_extracted_must_be_an_object():
    with pytest.raises(TypeError, match="list"):
        build_kvp_entities(extracted=[])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("kvps", "message"),
    [
        ({"a": 1}, "must be a list"),
        (["text"], "semantic_label"),
        ([{"key": {}}], "semantic_label"),
        ([{"key": {"semantic_label": "a"}, "value": "x"}], "no 'value'"),
        ([{"key": {"semantic_label": "t.a"}, "value": {}, "table_name": "t", "table_row_index": -1}], "row index"),
        ([{"key": {"semantic_label": "x.a"}, "value": {}, "table_name": "t", "table_row_index": 0}], "table name"),
        (
            [
                {"key": {"semantic_label": "a"}, "value": {"raw_text": "1"}},
                {"key": {"semantic_label": "a.b"}, "value": {"raw_text": "2"}},
            ],
            "contradicts",
        ),
    ],
)
def test_malformed_records(kvps, message):
    with pytest.raises(ValueError, match=message):
        kvp_entities_to_dict(kvps=kvps)
