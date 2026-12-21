# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Local benchmark driver for tasks 6.8 and 6.9 (Slack calls per message and the collection count).

It pushes ``--messages`` live-shaped messages through the real bridge, router and docpipe ingest flow against the fake
Slack of this harness, then reports how many Slack Web API calls each message cost (by method), how many rows and
collections it produced and how long it took.

THIS IS NOT THE 6.8 OR 6.9 BENCHMARK. The fake Slack answers instantly, enforces no rate limits and holds no real
channels, users or files, so the call counts describe the code paths only, and the timings describe one laptop. Calls
per minute against the real limits, and the ingest cost under production-like traffic, need a real workspace; the
procedure is in ``docs/SLACK_OPERATIONS_RUNBOOK.md`` (section "Benchmark procedure"). The report banner says so, and
nothing here writes into the design document.

Usage (needs a container engine, the ``[answerer]`` extra and the embedding model; see the services guide)::

    cd services/slack && PYTHONPATH=e2e uv run python -m slack_e2e.benchmark --messages 20
"""

import argparse
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

BANNER = (
    "LOCAL FAKE-SLACK MEASUREMENT - not the 6.8/6.9 benchmark: no rate limits, no real workspace, "
    "no production traffic."
)


@dataclass(frozen=True)
class BenchmarkReport:
    """What one local run measured."""

    messages: int
    wall_seconds: float
    slack_calls: Mapping[str, int] = field(default_factory=dict)
    rows: int = 0
    collections: Sequence[str] = ()

    @property
    def total_calls(self) -> int:
        """Return every Slack call made during the run."""
        return sum(self.slack_calls.values())

    @property
    def calls_per_message(self) -> float:
        """Return the mean number of Slack calls one message cost, or 0 when no message was sent."""
        return self.total_calls / self.messages if self.messages else 0.0

    @property
    def seconds_per_message(self) -> float:
        """Return the wall time per message, or 0 when no message was sent."""
        return self.wall_seconds / self.messages if self.messages else 0.0

    @property
    def rows_per_message(self) -> float:
        """Return the mean number of indexed rows per message, or 0 when no message was sent."""
        return self.rows / self.messages if self.messages else 0.0


def calls_between(*, before: Mapping[str, int], after: Mapping[str, int]) -> dict[str, int]:
    """Return the per-method calls made between two ``FakeSlack.call_counts()`` snapshots, dropping unchanged methods."""
    delta = {method: count - before.get(method, 0) for method, count in after.items()}
    return {method: count for method, count in sorted(delta.items()) if count > 0}


def project_calls_per_minute(*, report: BenchmarkReport, messages_per_minute: float) -> dict[str, float]:
    """Return the Slack calls per minute each method would need at ``messages_per_minute``, from the measured mix.

    The result is only as good as the report it scales: a count measured against the fake Slack shows the code paths,
    not what a real workspace (threads, files, cache misses) costs.
    """
    if report.messages == 0:
        return {}
    return {method: count / report.messages * messages_per_minute for method, count in report.slack_calls.items()}


def render(*, report: BenchmarkReport, messages_per_minute: float | None = None) -> str:
    """Return the report as text, always opening with the banner."""
    lines = [
        BANNER,
        f"messages: {report.messages}",
        f"wall seconds: {report.wall_seconds:.1f} ({report.seconds_per_message:.2f} per message)",
        f"slack calls: {report.total_calls} ({report.calls_per_message:.2f} per message)",
    ]
    lines.extend(f"  {method}: {count}" for method, count in report.slack_calls.items())
    lines.append(f"indexed rows: {report.rows} ({report.rows_per_message:.2f} per message)")
    lines.append(f"collections: {len(report.collections)} ({', '.join(report.collections) or 'none'})")
    if messages_per_minute is not None:
        lines.append(f"projected slack calls per minute at {messages_per_minute:g} messages per minute:")
        projected = project_calls_per_minute(report=report, messages_per_minute=messages_per_minute)
        lines.extend(f"  {method}: {rate:.1f}" for method, rate in projected.items())
    return "\n".join(lines)


def run_benchmark(*, messages: int, workdir: Path, timeout_seconds: float = 900.0) -> BenchmarkReport:
    """Run ``messages`` messages through the real pipeline and return what was measured.

    Needs a container engine, docpipe and the embedding model; imports them only here so the report helpers above
    work without any of them.
    """
    from slack_e2e.pipeline import COLLECTION, message_envelope, running_pipeline

    channel = "C1"
    base_ts = 1_700_000_000
    with running_pipeline(workdir=workdir) as pipeline:
        stamps = [f"{base_ts + index}.000100" for index in range(messages)]
        for index, ts in enumerate(stamps):
            pipeline.slack.put_message(
                channel_id=channel, ts=ts, text=f"Benchmark message {index} about topic {index}."
            )
        pipeline.start_listener()
        pipeline.start_router()
        pipeline.start_bridge()
        before = pipeline.slack.call_counts()
        started = time.monotonic()
        for index, ts in enumerate(stamps):
            pipeline.send(message_envelope(envelope_id=f"bench-{index}", ts=ts, text=f"Benchmark message {index}."))
        deadline = started + timeout_seconds
        while time.monotonic() < deadline:
            if len({row["source_id"] for row in pipeline.indexed_rows()}) >= messages:
                break
            time.sleep(1.0)
        wall = time.monotonic() - started
        rows = pipeline.indexed_rows()
        collections = sorted(pipeline.milvus.list_collections()) if pipeline.milvus.has_collection(COLLECTION) else []
        return BenchmarkReport(
            messages=messages,
            wall_seconds=wall,
            slack_calls=calls_between(before=before, after=pipeline.slack.call_counts()),
            rows=len(rows),
            collections=collections,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the local benchmark and print its report."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--messages", type=int, default=20, help="messages to push through the pipeline")
    parser.add_argument(
        "--messages-per-minute", type=float, default=None, help="also project Slack calls per minute at this rate"
    )
    args = parser.parse_args(argv)
    if args.messages < 1:
        parser.error("--messages must be at least 1")
    with tempfile.TemporaryDirectory(prefix="slack-bench-") as directory:
        report = run_benchmark(messages=args.messages, workdir=Path(directory))
    print(render(report=report, messages_per_minute=args.messages_per_minute))
    return 0


if __name__ == "__main__":
    sys.exit(main())
