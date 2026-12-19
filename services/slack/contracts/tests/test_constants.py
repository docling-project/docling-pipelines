# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Header-name constants shared by the services (spec: dead-letter record headers)."""

import re

import pytest

import slack_kafka_contracts
from slack_kafka_contracts import DLQ_HEADER_NAMES, RAW_HEADER_NAMES, constants

from .conftest import REPO_ROOT

CHANGE_SPEC = (
    REPO_ROOT
    / "openspec"
    / "changes"
    / "add-slack-kafka-event-contracts"
    / "specs"
    / "backend"
    / "slack-event-contracts"
    / "spec.md"
)


def test_dlq_header_names_are_the_six_contract_names() -> None:
    assert DLQ_HEADER_NAMES == (
        "x-source-topic",
        "x-source-partition",
        "x-source-offset",
        "x-failed-at",
        "x-error-class",
        "x-error-message",
    )


def test_dlq_header_names_are_exported_from_the_package() -> None:
    assert "DLQ_HEADER_NAMES" in slack_kafka_contracts.__all__
    assert {"ChannelType", "Operation", "RoutingKey"} <= set(slack_kafka_contracts.__all__)
    assert constants.DLQ_HEADER_NAMES is DLQ_HEADER_NAMES
    assert not set(DLQ_HEADER_NAMES) & set(RAW_HEADER_NAMES)


def test_dlq_header_names_match_the_spec_requirement() -> None:
    if not CHANGE_SPEC.is_file():
        pytest.skip("the change spec has been archived")
    sentence = next(line for line in CHANGE_SPEC.read_text(encoding="utf-8").splitlines() if "x-source-topic" in line)
    assert tuple(re.findall(r"`(x-[a-z-]+)`", sentence)) == DLQ_HEADER_NAMES


def test_canonical_footer_is_exported_and_is_a_nonempty_slack_italic_line() -> None:
    footer = slack_kafka_contracts.CANONICAL_BOT_REPLY_FOOTER
    assert "CANONICAL_BOT_REPLY_FOOTER" in slack_kafka_contracts.__all__
    assert constants.CANONICAL_BOT_REPLY_FOOTER == footer
    assert footer.startswith("_")
    assert footer.endswith("_")
    assert "\n" not in footer
