# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PresidioPIIAdapter builds its AnalyzerEngine once when the first calls arrive concurrently.

presidio-analyzer is not required: ``_build_analyzer`` is replaced by a fake that blocks until
the test lets it finish, so a second caller is forced to wait for the analyzer being built.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import MagicMock, patch

from docpipe.core.operators.quality.pii_and_hap.adapters.outbound.presidio.adapter import PresidioPIIAdapter
from docpipe.core.operators.quality.pii_and_hap.domain.models import PIIHAPDetectionResponse

_WAIT_SECONDS = 10.0


class ObservedLock:
    """A real lock that counts the callers that started to acquire it."""

    def __init__(self, *, signal_at: int) -> None:
        self._lock = threading.Lock()
        self._count_lock = threading.Lock()
        self._entries = 0
        self._signal_at = signal_at
        self.reached = threading.Event()

    def __enter__(self) -> "ObservedLock":
        with self._count_lock:
            self._entries += 1
            if self._entries == self._signal_at:
                self.reached.set()
        self._lock.acquire()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._lock.release()


def test_concurrent_first_calls_build_the_analyzer_once() -> None:
    """A caller that waited while another built the analyzer reuses that analyzer instead of building a second one."""
    analyzer = MagicMock(spec=["analyze"])
    analyzer.analyze.return_value = []
    building = threading.Event()
    finish_building = threading.Event()

    def slow_build(*, language: str, spacy_model: str) -> Any:
        building.set()
        assert finish_building.wait(_WAIT_SECONDS)
        return analyzer

    adapter = PresidioPIIAdapter(model_id="", provider_config={})
    # Both callers pass the unlocked check before the analyzer exists; signal once the second one is at the lock.
    init_lock = ObservedLock(signal_at=2)
    adapter._init_lock = init_lock  # type: ignore[assignment]

    with (
        patch.object(PresidioPIIAdapter, "_build_analyzer", side_effect=slow_build) as build,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        first = pool.submit(adapter.detect_pii, text="first text", threshold=0.5)
        assert building.wait(_WAIT_SECONDS)
        second = pool.submit(adapter.detect_pii, text="second text", threshold=0.5)
        assert init_lock.reached.wait(_WAIT_SECONDS)
        finish_building.set()
        responses = [first.result(timeout=_WAIT_SECONDS), second.result(timeout=_WAIT_SECONDS)]

    build.assert_called_once_with(language="en", spacy_model="en_core_web_lg")
    assert [response.input_text for response in responses] == ["first text", "second text"]
    assert all(isinstance(response, PIIHAPDetectionResponse) and response.detections == [] for response in responses)
    assert analyzer.analyze.call_count == 2
