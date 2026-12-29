# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Records what the agent does, so that a client can show it while the run goes on."""

import time
from collections.abc import Iterator
from contextlib import contextmanager

from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentStep, AgentStepStatus


@contextmanager
def record_step(*, steps: list[AgentStep], action: AgentAction) -> Iterator[AgentStep]:
    """Add a step for the time of the block. It has failed unless the block calls ``finish``."""
    step = AgentStep(action=action)
    steps.append(step)
    started = time.monotonic()
    try:
        yield step
    finally:
        step.duration_ms = round((time.monotonic() - started) * 1000)
        if step.status is AgentStepStatus.RUNNING:
            step.status = AgentStepStatus.FAILED
