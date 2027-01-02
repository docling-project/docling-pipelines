# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for OpenLineagePublisherAdapter with the real SDK models and a recording client."""

import re
import sys

import openlineage.client
import pytest

from docpipe.core.lineage.adapters.openlineage.publisher import OpenLineagePublisherAdapter
from docpipe.core.lineage.domain.models.event_type import LineageEventType
from docpipe.core.lineage.domain.models.job import LineageJob
from docpipe.core.lineage.domain.models.run import LineageRun


class _RecordingClient:
    """Stand-in for OpenLineageClient that keeps the emitted events instead of sending them."""

    def __init__(self) -> None:
        self.events: list = []

    def emit(self, event) -> None:
        """Record one emitted RunEvent."""
        self.events.append(event)


@pytest.fixture
def adapter(monkeypatch) -> OpenLineagePublisherAdapter:
    """A publisher whose SDK client records events instead of sending them."""
    monkeypatch.setattr(openlineage.client, "OpenLineageClient", _RecordingClient)
    return OpenLineagePublisherAdapter()


class TestEventTime:
    """eventTime of the emitted RunEvent."""

    @pytest.mark.parametrize(
        ("start_time", "end_time", "expected"),
        [
            (1704067200, None, "2024-01-01T00:00:00+00:00"),
            (1704067200.5, None, "2024-01-01T00:00:00.500000+00:00"),
            (None, 1704067260, "2024-01-01T00:01:00+00:00"),
        ],
    )
    def test_epoch_seconds_are_converted_to_utc_iso_time(self, adapter, start_time, end_time, expected):
        """An epoch start (or, without one, end) time is emitted as an ISO 8601 UTC timestamp."""
        adapter.publish(
            event_type=LineageEventType.COMPLETE,
            run=LineageRun(run_id="7b0e9a4c-3c1e-4b8e-9a51-1f1b2a3c4d5e", start_time=start_time, end_time=end_time),
            job=LineageJob(namespace="docpipe://test", name="flow"),
        )

        (event,) = adapter._client.events
        assert event.eventTime == expected
        assert event.eventType.name == "COMPLETE"
        assert event.job.name == "flow"


class TestMissingSdk:
    """Behaviour when openlineage-python is not installed."""

    def test_missing_sdk_raises_import_error_with_install_hint(self, monkeypatch):
        """Creating the publisher without the SDK raises ImportError naming the lineage extra."""
        monkeypatch.setitem(sys.modules, "openlineage.client", None)

        with pytest.raises(ImportError, match=re.escape("pip install 'docling-pipelines[lineage]'")) as exc_info:
            OpenLineagePublisherAdapter()

        assert isinstance(exc_info.value.__cause__, ImportError)
