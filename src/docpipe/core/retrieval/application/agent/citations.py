# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Removes citations of documents that no tool returned."""

import re
from collections.abc import Collection

# Models also join several citations in one bracket, as in [doc:a, doc:b], and some write the brackets as 【doc:a】.
_CITATION = re.compile(r"\s?[\[【]doc:([^\[\]【】]*)[\]】]")


def keep_known_citations(*, text: str, document_ids: Collection[str]) -> tuple[str, bool]:
    """Return the text with only the citations of ``document_ids``, and whether one was removed."""
    removed = False

    def _known_only(match: re.Match[str]) -> str:
        nonlocal removed
        # An ID can hold a comma itself.
        if match[1].strip() in document_ids:
            return match[0]
        cited = [part.strip().removeprefix("doc:").strip() for part in match[1].split(",")]
        known = [document_id for document_id in cited if document_id in document_ids]
        if len(known) == len(cited):
            return match[0]
        removed = True
        return f" [doc:{', doc:'.join(known)}]" if known else ""

    return _CITATION.sub(_known_only, text), removed
