"""Tasks 6.8 and 6.9: the local benchmark driver runs against the real pipeline and measures the fake Slack only."""

from pathlib import Path

import pytest

from slack_e2e.benchmark import BANNER, render, run_benchmark
from slack_e2e.containers import container_engine
from slack_e2e.pipeline import make_workdir

pytestmark = [
    pytest.mark.container,
    pytest.mark.e2e,
    pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)"),
]


def test_the_driver_measures_calls_rows_and_collections_for_a_few_messages(tmp_path: Path) -> None:
    pytest.importorskip("docpipe", reason="the benchmark driver needs the [answerer] extra (docpipe)")
    report = run_benchmark(messages=3, workdir=make_workdir(tmp_path), timeout_seconds=420.0)

    assert report.messages == 3
    assert report.rows >= 3
    assert report.collections == ["slack_messages"]
    assert report.total_calls > 0
    assert render(report=report).startswith(BANNER)
