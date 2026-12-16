# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 3.6: the contracts guide follows the documentation style guide (table of contents)."""

import re

from slack_kafka_contracts import DLQ_HEADER_NAMES

from .conftest import SLACK_DIR

GUIDE = SLACK_DIR / "docs" / "SLACK_EVENT_CONTRACTS_GUIDE.md"
STYLE_GUIDE_LINE_LIMIT = 80


def _github_anchor(heading: str) -> str:
    """Return the GitHub anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^a-z0-9 -]", "", heading.lower()).replace(" ", "-")


def test_guide_has_a_table_of_contents_whose_anchors_resolve() -> None:
    lines = GUIDE.read_text(encoding="utf-8").splitlines()
    assert len(lines) > STYLE_GUIDE_LINE_LIMIT
    assert "## Table of Contents" in lines
    targets = []
    for line in lines[lines.index("## Table of Contents") + 1 :]:
        if line.startswith("---"):
            break
        match = re.fullmatch(r"- \[(.+)\]\(#(.+)\)", line)
        if match:
            assert _github_anchor(match.group(1)) == match.group(2)
            targets.append(match.group(2))
    sections = {
        _github_anchor(line[3:]) for line in lines if line.startswith("## ") and "Table of Contents" not in line
    }
    assert targets
    assert set(targets) == sections


def test_guide_lists_the_dlq_headers() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    assert all(f"`{name}`" in text for name in DLQ_HEADER_NAMES)
