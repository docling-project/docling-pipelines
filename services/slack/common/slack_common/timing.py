# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Per-stage duration measurement on top of the metrics registry."""

from collections.abc import Iterator
from contextlib import contextmanager

from slack_common.clock import ClockPort, SystemClock
from slack_common.metric_names import METRIC_STAGE_DURATION
from slack_common.metrics import MetricsRegistry


@contextmanager
def stage_timer(
    *, metrics: MetricsRegistry, service: str, stage: str, clock: ClockPort | None = None
) -> Iterator[None]:
    """Record the seconds spent inside the block in ``slack_stage_duration_seconds{service,stage}``.

    The duration is recorded even when the block raises, so a slow failing stage is still visible.
    """
    active = clock or SystemClock()
    started = active.monotonic()
    try:
        yield
    finally:
        metrics.observe(
            METRIC_STAGE_DURATION, value=active.monotonic() - started, labels={"service": service, "stage": stage}
        )
