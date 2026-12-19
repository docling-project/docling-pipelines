"""Task 6.3: the runbook names its alert metrics, and every metric it names exists in the services."""

import re
from pathlib import Path

from slack_common.metric_names import (
    METRIC_BRIDGE_DELIVERY_FAILURES,
    METRIC_BRIDGE_PRODUCE_ERRORS,
    METRIC_CONSUMER_LAG,
    METRIC_DEAD_LETTER_DEPTH,
    METRIC_HELP,
    METRIC_ROUTER_DELIVERY_FAILURES,
)
from slack_common.settings import GROUP_ID_ANSWERER, GROUP_ID_REPLAY, GROUP_ID_ROUTER

RUNBOOK = Path(__file__).resolve().parents[1] / "docs" / "SLACK_OPERATIONS_RUNBOOK.md"
# Milvus collection names the rollout section mentions; they share the `slack_` prefix but are not metrics.
COLLECTION_NAMES = {"slack_history", "slack_messages"}
METRIC_NAME = re.compile(r"`(slack_[a-z0-9_]+?)(?:_bucket)?(?:\{[^`]*\})?`")


def _runbook() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def test_runbook_gives_thresholds_for_dead_letter_depth_produce_errors_and_lag() -> None:
    text = _runbook()
    for name in (
        METRIC_DEAD_LETTER_DEPTH,
        METRIC_BRIDGE_DELIVERY_FAILURES,
        METRIC_BRIDGE_PRODUCE_ERRORS,
        METRIC_ROUTER_DELIVERY_FAILURES,
        METRIC_CONSUMER_LAG,
    ):
        threshold_rows = [line for line in text.splitlines() if line.startswith("| ") and name in line]
        assert any("Warn" in row for row in threshold_rows), name


def test_every_slack_metric_named_in_the_runbook_exists() -> None:
    named = set(METRIC_NAME.findall(_runbook()))
    assert named, "the runbook should name metrics"
    unknown = {name for name in named if name not in METRIC_HELP and name not in COLLECTION_NAMES}
    assert not unknown, unknown


def test_every_exported_metric_is_documented_in_the_runbook() -> None:
    named = set(METRIC_NAME.findall(_runbook()))
    assert set(METRIC_HELP) <= named


def test_runbook_ships_no_alert_definitions() -> None:
    text = _runbook()
    assert "alert:" not in text
    assert not re.search(r"^\s*groups:", text, re.MULTILINE)


def test_runbook_covers_the_staged_rollout_and_the_fixed_group_names() -> None:
    text = " ".join(_runbook().split())
    for group in (GROUP_ID_ROUTER, GROUP_ID_ANSWERER, GROUP_ID_REPLAY):
        assert f"`{group}`" in text
    for phrase in (
        "Shadow bridge",
        "own Slack app or in a test workspace",
        "Ingest-only router comparison",
        "scratch collection",
        "Answerer cutover",
        "Disable the old bot's answering",
        "Reversal",
        "--reset-offsets",
        "separate collections",
    ):
        assert phrase in text, phrase


def test_runbook_does_not_claim_live_verification_it_never_had() -> None:
    text = _runbook()
    assert "Slack app scopes (unverified)" in text
    assert "Dry run in a test workspace (not yet done)" in text
    assert "Benchmark procedure (tasks 6.8 and 6.9, not yet run)" in text
    assert "Task 7.1 of the change stays open" in text
