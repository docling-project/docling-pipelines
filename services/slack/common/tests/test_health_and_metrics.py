# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.3: health endpoint and metrics registry."""

import urllib.error
import urllib.request
from collections.abc import Iterator

import pytest

from slack_common.health import HealthServer, HealthStatus
from slack_common.metrics import MetricsRegistry


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


@pytest.fixture
def served() -> Iterator[tuple[HealthServer, list[HealthStatus], MetricsRegistry]]:
    status = [HealthStatus(healthy=True)]
    metrics = MetricsRegistry()
    server = HealthServer(host="127.0.0.1", port=0, liveness=lambda: status[0], metrics=metrics)
    server.start()
    yield server, status, metrics
    server.stop()


def test_healthz_reports_200_then_503_with_the_reason(
    served: tuple[HealthServer, list[HealthStatus], MetricsRegistry],
) -> None:
    server, status, _ = served
    base = f"http://127.0.0.1:{server.port}"
    assert _get(f"{base}/healthz") == (200, "ok")
    status[0] = HealthStatus(healthy=False, reason="socket connection lost")
    assert _get(f"{base}/healthz") == (503, "socket connection lost")


def test_metrics_and_unknown_paths(served: tuple[HealthServer, list[HealthStatus], MetricsRegistry]) -> None:
    server, _, metrics = served
    metrics.inc("slack_test_total", labels={"kind": "a"})
    code, body = _get(f"http://127.0.0.1:{server.port}/metrics")
    assert code == 200
    assert 'slack_test_total{kind="a"} 1' in body
    assert _get(f"http://127.0.0.1:{server.port}/nope")[0] == 404


def test_registry_counters_gauges_and_rendering() -> None:
    metrics = MetricsRegistry()
    metrics.describe(name="slack_x_total", text="things")
    metrics.inc("slack_x_total", labels={"reason": 'a"b'})
    metrics.inc("slack_x_total", amount=2, labels={"reason": 'a"b'})
    metrics.inc("slack_plain_total")
    metrics.set("slack_depth", value=5, labels={"topic": "t"})
    metrics.set("slack_depth", value=3, labels={"topic": "t"})
    assert metrics.value("slack_x_total", labels={"reason": 'a"b'}) == 3
    assert metrics.value("slack_depth", labels={"topic": "t"}) == 3
    assert metrics.value("slack_missing") == 0
    text = metrics.render()
    assert "# HELP slack_x_total things" in text
    assert "# TYPE slack_x_total counter" in text
    assert "# TYPE slack_depth gauge" in text
    assert 'slack_x_total{reason="a\\"b"} 3' in text
    assert "slack_plain_total 1" in text
    assert MetricsRegistry().render() == ""
