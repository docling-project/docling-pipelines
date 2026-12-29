# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Answers a question by letting a model search a library in several steps."""

import asyncio
import json
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.retrieval.application.agent.citations import check_citations
from docpipe.core.retrieval.application.agent.deadline import finish_by
from docpipe.core.retrieval.application.agent.library_description import describe_library
from docpipe.core.retrieval.application.agent.loop import AgentLoop, LoopOutcome
from docpipe.core.retrieval.application.agent.prompts import SYSTEM, SYSTEM_ANSWER, SYSTEM_TABLES
from docpipe.core.retrieval.application.agent.steps import record_step
from docpipe.core.retrieval.application.agent.tools import AgentTools, SearchTextArguments
from docpipe.core.retrieval.application.sql_retriever import SqlRetriever
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.application.target_planner import TargetPlan
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentBudget, AgentStep, CitedDocument
from docpipe.core.retrieval.domain.models.query import NoteCode, ResultItem, SqlResultItem
from docpipe.core.retrieval.domain.models.sql import SqlTable
from docpipe.core.retrieval.domain.ports.tool_calling_port import ToolCallingPort
from docpipe.core.retrieval.factories.config import AgentConfig
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.infrastructure.telemetry_service import get_telemetry_service

logger = get_logger()


@dataclass(frozen=True, kw_only=True)
class AgentAnswer:
    """The answer, or None when there is none, with what it was built on, what went wrong and what it took."""

    text: str | None
    results: list[ResultItem | SqlResultItem]
    notes: list[NoteCode]
    budget: AgentBudget
    cited_documents: list[CitedDocument] = field(default_factory=list)


class RetrievalAgent:
    """Runs the agent for one request after another.

    Create it once per process, because all requests share its limit on concurrent runs.
    """

    def __init__(
        self,
        *,
        model: ToolCallingPort,
        retriever: VectorRetriever,
        sql_retriever: SqlRetriever | None,
        synthesizer: Synthesizer,
        config: AgentConfig,
    ) -> None:
        self._model = model
        self._retriever = retriever
        self._sql_retriever = sql_retriever
        self._synthesizer = synthesizer
        self._config = config
        self._slots = asyncio.Semaphore(config.max_concurrent_runs)

    async def answer(
        self,
        *,
        question: str,
        limit: int,
        document_sets: Sequence[DocumentSetDerivative],
        plans: Sequence[TargetPlan],
        started: float,
        steps: list[AgentStep],
    ) -> AgentAnswer:
        """Answer from the planned stores and tables of ``document_sets``.

        The time limit counts from ``started``, a time of ``time.monotonic()``. Each step is added to ``steps`` when it
        starts, so the caller can follow the run.
        """
        deadline = started + self._config.timeout_seconds
        exploration_deadline = deadline - self._config.answer_reserve_seconds
        try:
            # A run that gets its place later could not search any more.
            async with asyncio.timeout(exploration_deadline - time.monotonic()):
                await self._slots.acquire()
        except TimeoutError:
            return AgentAnswer(
                text=None, results=[], notes=[NoteCode.AGENT_STOPPED_EARLY], budget=self._budget(outcome=LoopOutcome())
            )
        try:
            return await self._run(
                question=question,
                limit=limit,
                document_sets=document_sets,
                plans=plans,
                exploration_deadline=exploration_deadline,
                deadline=deadline,
                steps=steps,
            )
        finally:
            self._slots.release()

    async def _run(
        self,
        *,
        question: str,
        limit: int,
        document_sets: Sequence[DocumentSetDerivative],
        plans: Sequence[TargetPlan],
        exploration_deadline: float,
        deadline: float,
        steps: list[AgentStep],
    ) -> AgentAnswer:
        """Describe the library, let the model work, and write the answer from its findings when it wrote none."""
        tables, notes = await self._describe_tables(
            document_sets=document_sets, plans=plans, deadline=exploration_deadline
        )
        set_ids = [document_set.document_set_id or "" for document_set in document_sets]
        tools = AgentTools(
            retriever=self._retriever,
            targets=[target for plan in plans for target in plan.targets],
            set_numbers={set_id: number for number, set_id in enumerate(set_ids, start=1)},
            limit=limit,
            sql_retriever=self._sql_retriever,
            tables=[table.target for table in tables.values()],
        )
        library = describe_library(
            document_sets=document_sets,
            searchable=[bool(plan.targets) for plan in plans],
            tables=tables,
            max_characters=self._config.max_context_characters // 4,
        )
        loop = AgentLoop(
            model=self._model, tools=tools, config=self._config, deadline=exploration_deadline, steps=steps
        )
        with get_telemetry_service().span("retrieval.agent") as span:
            outcome = await loop.run(
                system=SYSTEM + (SYSTEM_TABLES if tables else "") + SYSTEM_ANSWER,
                user=json.dumps({"question": question, "library": library}, ensure_ascii=False),
            )
            self._record(outcome=outcome, span=span)

        if outcome.asks_nothing:
            # The words of the model are left out, because nothing supports them.
            notes.append(NoteCode.AGENT_NO_QUESTION)
            return AgentAnswer(text=None, results=[], notes=notes, budget=self._budget(outcome=outcome))

        text = outcome.answer
        if text is None:
            notes.append(NoteCode.AGENT_STOPPED_EARLY)
            if not tools.evidence.has_searched and outcome.tool_calls < self._config.max_tool_calls:
                await self._search_once(question=question, tools=tools, deadline=exploration_deadline, steps=steps)
            text = await self._write_answer(question=question, tools=tools, deadline=deadline, steps=steps)
        notes += tools.evidence.notes
        cited: list[CitedDocument] = []
        if text:
            checked = check_citations(text=text, document_ids=tools.evidence.document_ids)
            text = checked.text
            if checked.removed:
                notes.append(NoteCode.AGENT_CITATION_REMOVED)
            cited = await self._name_documents(document_ids=checked.cited_ids, tools=tools, deadline=deadline)
        return AgentAnswer(
            text=text,
            results=tools.results,
            notes=notes,
            budget=self._budget(outcome=outcome),
            cited_documents=cited,
        )

    async def _describe_tables(
        self, *, document_sets: Sequence[DocumentSetDerivative], plans: Sequence[TargetPlan], deadline: float
    ) -> tuple[dict[str, SqlTable], list[NoteCode]]:
        """Read the columns of each table that may be queried, and note why one cannot."""
        if self._sql_retriever is None:
            return {}, []
        set_ids = [
            document_set.document_set_id or ""
            for document_set, plan in zip(document_sets, plans, strict=True)
            if plan.query_table
        ]
        found = await asyncio.gather(
            *(finish_by(self._sql_retriever.describe(document_set_id=set_id), deadline=deadline) for set_id in set_ids),
            return_exceptions=True,
        )
        tables = {}
        notes = []
        for set_id, table in zip(set_ids, found, strict=True):
            if isinstance(table, SqlTable):
                tables[set_id] = table
            else:
                notes.append(table if isinstance(table, NoteCode) else NoteCode.SQL_UNAVAILABLE)
        return tables, notes

    async def _search_once(self, *, question: str, tools: AgentTools, deadline: float, steps: list[AgentStep]) -> None:
        """Search for the question itself, for a model that found nothing because it cannot call tools well."""
        arguments = SearchTextArguments(query=question)
        with suppress(TimeoutError), record_step(steps=steps, action=AgentAction.SEARCH_TEXT) as step:
            search = tools.search_text(
                arguments=arguments, max_characters=self._config.max_result_characters, step=step
            )
            await finish_by(search, deadline=deadline)

    async def _write_answer(
        self, *, question: str, tools: AgentTools, deadline: float, steps: list[AgentStep]
    ) -> str | None:
        """Write the answer from the results, as a search does."""
        with suppress(TimeoutError), record_step(steps=steps, action=AgentAction.WRITE_ANSWER) as step:
            synthesis = self._synthesizer.answer(query=question, results=tools.results)
            text = (await finish_by(synthesis, deadline=deadline)).text
            if text:
                step.finish()
            return text
        return None

    @staticmethod
    async def _name_documents(
        *, document_ids: Sequence[str], tools: AgentTools, deadline: float
    ) -> list[CitedDocument]:
        """Return the cited documents with their names, or without them when the run has no time left."""
        try:
            return await finish_by(tools.name_documents(document_ids=document_ids), deadline=deadline)
        except TimeoutError:
            return [CitedDocument(document_id=document_id, document_name=None) for document_id in document_ids]

    def _budget(self, *, outcome: LoopOutcome) -> AgentBudget:
        """Compare what the loop has spent with its limits."""
        return AgentBudget(
            llm_calls=outcome.model_calls,
            max_llm_calls=self._config.max_llm_calls,
            tool_calls=outcome.tool_calls,
            max_tool_calls=self._config.max_tool_calls,
        )

    @staticmethod
    def _record(*, outcome: LoopOutcome, span: object) -> None:
        """Count what the run has spent. Neither the question nor a result is recorded."""
        telemetry = get_telemetry_service()
        telemetry.set_span_attribute("retrieval.agent.model_calls", outcome.model_calls, span=span)
        telemetry.set_span_attribute("retrieval.agent.tool_calls", outcome.tool_calls, span=span)
        telemetry.set_span_attribute("retrieval.agent.input_tokens", outcome.input_tokens, span=span)
        telemetry.set_span_attribute("retrieval.agent.output_tokens", outcome.output_tokens, span=span)
        telemetry.set_span_attribute(
            "retrieval.agent.stopped_early", outcome.answer is None and not outcome.asks_nothing, span=span
        )
