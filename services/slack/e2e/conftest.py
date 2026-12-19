"""Fixtures for the end-to-end cases: a fresh Kafka, Schema Registry, fake Slack and docpipe API per test."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from slack_e2e.containers import container_engine
from slack_e2e.pipeline import Pipeline, make_workdir, running_pipeline

pytest.importorskip("docpipe", reason="the end-to-end cases need the [answerer] extra (docpipe)")
pytest.importorskip("pymilvus", reason="the end-to-end cases need pymilvus")

pytestmark = pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)")


@pytest.fixture
def pipeline(tmp_path: Path) -> Iterator[Pipeline]:
    """An idle single-partition pipeline."""
    with running_pipeline(workdir=make_workdir(tmp_path)) as running:
        yield running


@pytest.fixture
def pipeline_two_partitions(tmp_path: Path) -> Iterator[Pipeline]:
    """An idle pipeline whose ``slack.raw`` has two partitions (the rebalance case)."""
    with running_pipeline(workdir=make_workdir(tmp_path), partitions=2) as running:
        yield running
