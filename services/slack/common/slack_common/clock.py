# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The clock port used for time-dependent behavior, so tests can drive time instead of sleeping."""

import time
from datetime import UTC, datetime
from typing import Protocol


class ClockPort(Protocol):
    """Wall-clock time, monotonic time, and sleeping."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC time."""
        ...

    def monotonic(self) -> float:
        """Return a monotonic time in seconds."""
        ...

    def sleep(self, seconds: float) -> None:
        """Block for ``seconds``."""
        ...


class SystemClock:
    """The real clock."""

    @staticmethod
    def now() -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    @staticmethod
    def monotonic() -> float:
        """Return the system monotonic time."""
        return time.monotonic()

    @staticmethod
    def sleep(seconds: float) -> None:
        """Block for ``seconds``."""
        time.sleep(seconds)
