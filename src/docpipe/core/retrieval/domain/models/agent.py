# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a run of the agent did, for a client that shows it to the user."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from docpipe.core.retrieval.domain.models.query import ResultItem, SqlResultItem


class AgentAction(StrEnum):
    """What a step does."""

    SEARCH_TEXT = "search_text"
    QUERY_TABLES = "query_tables"
    # The name that the model made up is not repeated.
    UNKNOWN_TOOL = "unknown_tool"
    WRITE_ANSWER = "write_answer"


class AgentStepStatus(StrEnum):
    """State of a step."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass(kw_only=True)
class AgentStep:
    """One step of a run. It changes while the step is running.

    ``reason`` is written by the model, so it can repeat the question or a document. ``results`` holds the rows or the
    passages that the model was shown, best first. Do not log either.
    """

    action: AgentAction
    reason: str | None = field(default=None, repr=False)
    status: AgentStepStatus = AgentStepStatus.RUNNING
    result_count: int | None = None
    document_count: int | None = None
    duration_ms: int | None = None
    results: "list[ResultItem | SqlResultItem]" = field(default_factory=list, repr=False)

    def finish(self, *, result_count: int | None = None, document_count: int | None = None) -> None:
        """Mark the step as done, with the number of passages or rows and of the documents they come from."""
        self.status = AgentStepStatus.DONE
        self.result_count = result_count
        self.document_count = document_count


@dataclass(frozen=True, kw_only=True)
class CitedDocument:
    """A document that the answer cites. The name is None when neither a passage nor a table gives one."""

    document_id: str
    document_name: str | None


@dataclass(frozen=True, kw_only=True)
class AgentBudget:
    """The calls that a run made, and its limits. The call that writes the answer of a stopped run is not counted."""

    llm_calls: int
    max_llm_calls: int
    tool_calls: int
    max_tool_calls: int
