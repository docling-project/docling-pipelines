# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Checks which documents an answer refers to."""

import re
from collections.abc import Collection
from dataclasses import dataclass

# Models also join several citations in one bracket, as in [doc:a, doc:b], and some write the brackets as 【doc:a】.
_CITATION = r"\s?[\[【]doc:(?P<cited>[^\[\]【】]*)[\]】]"
# Only hashes and UUIDs. A shorter ID can be a number that the answer is about.
_BARE_ID = r"[`\[【]?\b(?P<bare>[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\b[`\]】]?"
_REFERENCE = re.compile(f"{_CITATION}|{_BARE_ID}")


@dataclass(frozen=True, kw_only=True)
class CheckedText:
    """A text whose citations are all known, the documents in the order it cites them, and whether one was removed."""

    text: str
    cited_ids: list[str]
    removed: bool


def check_citations(*, text: str, document_ids: Collection[str]) -> CheckedText:
    """Remove every citation that is not one of ``document_ids``.

    A document ID in the middle of the text becomes a citation, so that a client can show the name of the document.
    """
    removed = False
    cited_ids: list[str] = []

    def _checked(match: re.Match[str]) -> str:
        nonlocal removed
        if bare := match["bare"]:
            if bare not in document_ids:
                return match[0]
            cited_ids.append(bare)
            return f"[doc:{bare}]"
        # An ID can hold a comma itself.
        if (whole := match["cited"].strip()) in document_ids:
            cited_ids.append(whole)
            return match[0]
        cited = [part.strip().removeprefix("doc:").strip() for part in match["cited"].split(",")]
        known = [document_id for document_id in cited if document_id in document_ids]
        cited_ids.extend(known)
        if len(known) == len(cited):
            return match[0]
        removed = True
        return f" [doc:{', doc:'.join(known)}]" if known else ""

    checked = _REFERENCE.sub(_checked, text)
    return CheckedText(text=checked, cited_ids=list(dict.fromkeys(cited_ids)), removed=removed)
