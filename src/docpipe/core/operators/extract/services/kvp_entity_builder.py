# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Converts extracted entities to key-value records and back.

A record describes one extracted value, with its label, its text and its place in the document.
``build_kvp_entities`` flattens the extracted object into records, and ``kvp_entities_to_dict``
rebuilds an object from them.
"""

import json
import re
from collections.abc import Iterator
from typing import Any, Final

STATUS_NOT_FOUND: Final[str] = "not_found"

_LABEL_PART: Final[re.Pattern[str]] = re.compile(r"(?P<name>.*?)(?P<indexes>(?:\[\d+\])*)", re.DOTALL)


def build_kvp_entities(*, extracted: dict[str, Any], grounding: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Convert an extracted object to a list of key-value records.

    Each value becomes one record. The cells of a list of objects also carry their table, row and
    column. Null and empty values have a record only when they are table cells.

    Args:
        extracted: Extracted object, with nested objects and lists.
        grounding: Location of each value: ``{"fields": {"items[0].amount": {"page": 1, "bbox": [x0, y0, x1, y1],
            "confidence": 1.0, "status": "found"}}}``. Values without an entry are ``not_found``.

    Returns:
        Records in the order of the object. Empty when nothing was extracted.

    Raises:
        TypeError: If ``extracted`` is not a dictionary.
    """
    if not isinstance(extracted, dict):
        raise TypeError(f"Extracted entities must be an object, got {type(extracted).__name__}")

    locations = (grounding or {}).get("fields", {})
    return [
        _build_record(number=number, label=label, value=value, location=locations.get(path) or {}, cell=cell)
        for number, (label, path, value, cell) in enumerate(_walk(value=extracted, label="", path=""), start=1)
    ]


def kvp_entities_to_dict(*, kvps: list[dict[str, Any]]) -> dict[str, Any]:
    """Rebuild the extracted object from key-value records.

    Values stay text. Fields without a record, such as empty lists, are missing in the result. A field
    name that contains a dot or an index in brackets comes back as a nested value.

    Args:
        kvps: Key-value records, in any order.

    Returns:
        Object with nested objects and lists.

    Raises:
        ValueError: If a record is malformed, or if records contradict each other.
    """
    if not isinstance(kvps, list):
        raise ValueError(f"Key-value records must be a list, got {type(kvps).__name__}")

    # Lists are built as dictionaries with integer keys, so that a wrong index cannot allocate a huge list.
    root: dict[Any, Any] = {}
    values = []
    for position, record in enumerate(kvps):
        label, value = _read_record(record=record, position=position)
        values.append((label, _record_path(record=record, label=label), value))
    # Null cells come last: they fill gaps, and must not get in the way of a value with another structure.
    # They are sorted by label, so that the result does not depend on the order of the records.
    for label, path, value in sorted(values, key=lambda item: (item[2] is None, item[0] if item[2] is None else "")):
        _set_value(root=root, path=path, value=value, label=label)
    return {key: _to_lists(node) for key, node in root.items()}


def iter_leaf_paths(*, extracted: Any) -> Iterator[tuple[str, Any]]:
    """Yield the path and value of each non-empty scalar, for example ``line_items[0].amount``.

    The paths are the keys that ``build_kvp_entities`` looks up in ``grounding``.
    """
    for path, value in _leaves(value=extracted, path=""):
        if not _is_empty(value):
            yield path, value


def _walk(*, value: Any, label: str, path: str) -> Iterator[tuple[str, str, Any, tuple[str, int, int] | None]]:
    """Yield label, path, value and table cell (name, row, column) of each record."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(value=item, label=_join(label, str(key)), path=_join(path, str(key)))
    elif _is_table(value):
        yield from _walk_table(rows=value, table=label, path=path)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk(value=item, label=f"{label}[{index}]", path=f"{path}[{index}]")
    elif not _is_empty(value):
        yield label, path, value, None


def _walk_table(*, rows: list[Any], table: str, path: str) -> Iterator[tuple[str, str, Any, tuple[str, int, int]]]:
    """Yield the cells of a list of objects. Each row has all columns of the table."""
    cells = [dict(_leaves(value=row or {}, path="")) for row in rows]
    columns = list(dict.fromkeys(column for row in cells for column in row))
    # A cell can be null in one row and an object or list in another. Keep only the detailed columns then.
    filled = {column for row in cells for column, value in row.items() if not _is_empty(value)}
    parents = {parent for column in columns for parent in _parents(column)}
    columns = [column for column in columns if column in filled or column not in parents]

    for row_index, row in enumerate(cells):
        for column_index, column in enumerate(columns):
            if column not in row and _is_in_missing_item(column=column, row=row):
                continue  # A shorter list in a cell has no more items; that is not a missing value.
            value = row.get(column)
            yield (
                _join(table, column),
                _join(f"{path}[{row_index}]", column),
                None if _is_empty(value) else value,
                (table, row_index, column_index),
            )


def _is_in_missing_item(*, column: str, row: dict[str, Any]) -> bool:
    """Tell whether a column belongs to a list item that a row does not have."""
    items = [column[: match.end()] for match in re.finditer(r"\[\d+\]", column)]
    return any(not any(name == item or name.startswith((f"{item}.", f"{item}[")) for name in row) for item in items)


def _leaves(*, value: Any, path: str) -> Iterator[tuple[str, Any]]:
    """Yield the path and value of each scalar. Empty objects and lists count as null."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _leaves(value=item, path=_join(path, str(key)))
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _leaves(value=item, path=f"{path}[{index}]")
    elif path:
        yield path, None if isinstance(value, (dict, list)) else value


def _build_record(
    *, number: int, label: str, value: Any, location: dict[str, Any], cell: tuple[str, int, int] | None
) -> dict[str, Any]:
    """Build one key-value record."""
    text = _to_text(value)
    page = location.get("page")
    record: dict[str, Any] = {
        "id": f"KVP_{number:06d}",
        "type": "only_value",
        "key": {
            "id": f"KEY_{number:06d}",
            "raw_text": None,
            "normalized_text": None,
            "bbox": None,
            "semantic_label": label,
        },
        "value": {
            "id": f"VALUE_{number:06d}",
            "raw_text": text,
            "normalized_text": text,
            "bbox": _to_bbox(corners=location.get("bbox"), page=page),
        },
        "page_number": page,
        "confidence": location.get("confidence", 0.0),
        "status": location.get("status", STATUS_NOT_FOUND),
    }
    if cell is not None:
        table, row, column = cell
        record |= {
            "group_id": f"KVP_GROUP_{table}_{row:06d}",
            "table_id": f"KVP_TABLE_{table}",
            "table_name": table,
            "table_row_index": row,
            "table_col_index": column,
        }
    return record


def _to_text(value: Any) -> str | None:
    """Return the text of a value. Numbers and booleans have their JSON spelling."""
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value) if isinstance(value, (bool, int, float)) else str(value)


def _to_bbox(*, corners: list[float] | None, page: int | None) -> dict[str, Any] | None:
    """Convert the corners ``[x0, y0, x1, y1]`` to a position and size."""
    if not corners:
        return None
    x0, y0, x1, y1 = corners
    return {
        "x": round(x0, 2),
        "y": round(y0, 2),
        "width": round(x1 - x0, 2),
        "height": round(y1 - y0, 2),
        "page_number": page,
    }


def _is_table(value: Any) -> bool:
    """Tell whether a value is a list of objects. Null rows are allowed."""
    return (
        isinstance(value, list)
        and any(isinstance(item, dict) for item in value)
        and all(item is None or isinstance(item, dict) for item in value)
    )


def _is_empty(value: Any) -> bool:
    """Tell whether a scalar has no value. Text of whitespace only counts as empty."""
    return value is None or (isinstance(value, str) and not value.strip())


def _join(parent: str, child: str) -> str:
    """Join two parts of a label."""
    return f"{parent}.{child}" if parent else child


def _parents(column: str) -> Iterator[str]:
    """Yield the labels of all objects and lists that contain a column."""
    for match in re.finditer(r"\.|\[\d+\]", column):
        yield column[: match.start()]


def _read_record(*, record: Any, position: int) -> tuple[str, str | None]:
    """Return the label and text of a record."""
    key = record.get("key") if isinstance(record, dict) else None
    label = key.get("semantic_label") if isinstance(key, dict) else None
    if not isinstance(label, str):
        raise ValueError(f"Key-value record {position} has no 'key.semantic_label'")
    value = record.get("value")
    if not isinstance(value, dict):
        raise ValueError(f"Key-value record {position} ('{label}') has no 'value'")
    return label, value.get("raw_text")


def _record_path(*, record: dict[str, Any], label: str) -> list[str | int]:
    """Return the keys and indexes that lead to the value of a record."""
    table = record.get("table_name")
    if table is None:
        return _parse_label(label)
    row = record.get("table_row_index")
    if type(row) is not int or row < 0 or not label.startswith(f"{table}."):
        raise ValueError(f"Key-value record '{label}' has an invalid table name or row index")
    return [*_parse_label(table), row, *_parse_label(label[len(table) + 1 :])]


def _parse_label(label: str) -> list[str | int]:
    """Split a label such as ``items.codes[0]`` into keys and indexes."""
    path: list[str | int] = []
    for part in label.split("."):
        match = _LABEL_PART.fullmatch(part)
        name, indexes = (match["name"], match["indexes"]) if match else (part, "")
        path.append(name)
        path.extend(int(index) for index in re.findall(r"\d+", indexes))
    return path


def _set_value(*, root: dict[Any, Any], path: list[str | int], value: str | None, label: str) -> None:
    """Store a value under a path. A null value is left out where it does not fit the other values."""
    node: Any = root
    for position, key in enumerate(path):
        # A node is an object with text keys or a list with integer keys, never a mix or a scalar.
        if not isinstance(node, dict) or (node and type(next(iter(node))) is not type(key)):
            break
        if position < len(path) - 1:
            if node.get(key) is None:
                node[key] = {}
            node = node[key]
        elif node.get(key) is None:
            node[key] = value
            return
        elif not isinstance(node[key], dict):
            return  # The first of two values with the same label wins.
    if value is not None:
        raise ValueError(f"Key-value record '{label}' contradicts another record")


def _to_lists(node: Any) -> Any:
    """Turn dictionaries with integer keys into lists, in the order of their keys."""
    if not isinstance(node, dict):
        return node
    if node and all(isinstance(key, int) for key in node):
        return [_to_lists(node[index]) for index in sorted(node)]
    return {str(key): _to_lists(item) for key, item in node.items()}
