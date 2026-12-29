# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Puts the passages of several stores into one order."""

from collections.abc import Iterator, Sequence
from itertools import zip_longest

from docpipe.core.retrieval.domain.models.query import Hit, ResultItem


def take_turns(*, results: Sequence[ResultItem]) -> Iterator[tuple[str | int, ResultItem, Hit]]:
    """Yield the next new section of each store in turn, because scores of different stores are not comparable.

    Each comes with the scope of its document ID: the document set, or only the store when the ID is its own.
    """
    seen: set[tuple[str | int, str | None, str | None]] = set()
    scopes = [result.document_set_id if result.correlatable else index for index, result in enumerate(results)]
    hits_by_store = [[hit for hit in result.data if hit.text] for result in results]
    for turn in zip_longest(*hits_by_store):
        for scope, result, hit in zip(scopes, results, turn, strict=True):
            if hit is None or (scope, hit.document_id, hit.text) in seen:
                continue
            if hit.document_id:
                seen.add((scope, hit.document_id, hit.text))
            yield scope, result, hit
