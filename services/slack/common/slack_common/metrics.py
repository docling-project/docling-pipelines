# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A small thread-safe counter, gauge, and histogram registry rendered in the Prometheus text format."""

import threading
from collections.abc import Mapping
from dataclasses import dataclass, field

LabelSet = tuple[tuple[str, str], ...]

# Upper bounds in seconds: from a fast in-process step to a slow model call.
DEFAULT_BUCKETS: tuple[float, ...] = (0.005, 0.025, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0)


def _labels(labels: Mapping[str, str] | None) -> LabelSet:
    """Return the labels as a sorted tuple usable as a dictionary key."""
    return tuple(sorted((labels or {}).items()))


def _escape(value: str) -> str:
    """Escape a label value for the text exposition format."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


@dataclass
class _Histogram:
    """The cumulative bucket counts, sum, and count of one labelled histogram series."""

    buckets: tuple[float, ...]
    counts: list[int] = field(default_factory=list)
    total: float = 0.0
    count: int = 0

    def __post_init__(self) -> None:
        self.counts = [0] * len(self.buckets)

    def add(self, value: float) -> None:
        """Record one observation."""
        self.total += value
        self.count += 1
        for index, bound in enumerate(self.buckets):
            if value <= bound:
                self.counts[index] += 1


def _render_histogram(*, name: str, key: LabelSet, hist: _Histogram) -> list[str]:
    """Return the ``_bucket``, ``_sum`` and ``_count`` lines of one histogram series."""
    base = ",".join(f'{label}="{_escape(text)}"' for label, text in key)
    prefix = f"{base}," if base else ""
    lines = [
        f'{name}_bucket{{{prefix}le="{bound:g}"}} {count}'
        for bound, count in zip(hist.buckets, hist.counts, strict=True)
    ]
    lines.append(f'{name}_bucket{{{prefix}le="+Inf"}} {hist.count}')
    suffix = f"{{{base}}}" if base else ""
    lines.append(f"{name}_sum{suffix} {hist.total:g}")
    lines.append(f"{name}_count{suffix} {hist.count}")
    return lines


class MetricsRegistry:
    """Counters (monotonic), gauges (set or adjusted) and histograms (observed) keyed by name and labels."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[LabelSet, float]] = {}
        self._gauges: dict[str, dict[LabelSet, float]] = {}
        self._histograms: dict[str, dict[LabelSet, _Histogram]] = {}
        self._help: dict[str, str] = {}

    def describe(self, *, name: str, text: str) -> None:
        """Set the ``# HELP`` text of a metric."""
        with self._lock:
            self._help[name] = text

    def inc(self, name: str, *, amount: float = 1.0, labels: Mapping[str, str] | None = None) -> None:
        """Add ``amount`` to a counter."""
        key = _labels(labels)
        with self._lock:
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0.0) + amount

    def set(self, name: str, *, value: float, labels: Mapping[str, str] | None = None) -> None:
        """Set a gauge."""
        with self._lock:
            self._gauges.setdefault(name, {})[_labels(labels)] = value

    def observe(
        self,
        name: str,
        *,
        value: float,
        labels: Mapping[str, str] | None = None,
        buckets: tuple[float, ...] = DEFAULT_BUCKETS,
    ) -> None:
        """Record one observation (a duration in seconds, for example) in a histogram."""
        key = _labels(labels)
        with self._lock:
            series = self._histograms.setdefault(name, {})
            if key not in series:
                series[key] = _Histogram(buckets=buckets)
            series[key].add(value)

    def histogram(self, name: str, *, labels: Mapping[str, str] | None = None) -> tuple[int, float]:
        """Return ``(count, sum)`` of a histogram series ((0, 0.0) when nothing was observed)."""
        key = _labels(labels)
        with self._lock:
            series = self._histograms.get(name, {}).get(key)
            return (series.count, series.total) if series else (0, 0.0)

    def names(self) -> frozenset[str]:
        """Return the names of every metric that has at least one series."""
        with self._lock:
            return frozenset((*self._counters, *self._gauges, *self._histograms))

    def value(self, name: str, *, labels: Mapping[str, str] | None = None) -> float:
        """Return the current value of a counter or gauge series (0 when it has never been written)."""
        key = _labels(labels)
        with self._lock:
            for family in (self._counters, self._gauges):
                if name in family and key in family[name]:
                    return family[name][key]
        return 0.0

    def render(self) -> str:
        """Return all series in the Prometheus text exposition format."""
        lines: list[str] = []
        with self._lock:
            for kind, family in (("counter", self._counters), ("gauge", self._gauges)):
                for name in sorted(family):
                    if name in self._help:
                        lines.append(f"# HELP {name} {self._help[name]}")
                    lines.append(f"# TYPE {name} {kind}")
                    for key, value in sorted(family[name].items()):
                        rendered = ",".join(f'{label}="{_escape(text)}"' for label, text in key)
                        lines.append(f"{name}{{{rendered}}} {value:g}" if rendered else f"{name} {value:g}")
            for name in sorted(self._histograms):
                if name in self._help:
                    lines.append(f"# HELP {name} {self._help[name]}")
                lines.append(f"# TYPE {name} histogram")
                for key, hist in sorted(self._histograms[name].items()):
                    lines.extend(_render_histogram(name=name, key=key, hist=hist))
        return "\n".join(lines) + ("\n" if lines else "")
