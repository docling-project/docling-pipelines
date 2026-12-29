# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The tools of the agent, bound to the caller and the document sets of one request."""

import asyncio
import json
import re
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from docpipe.core.ports.llm_tool_calling_port import ToolCall
from docpipe.core.retrieval.application.agent.prompts import (
    QUERY_TABLES,
    QUERY_TABLES_DESCRIPTION,
    SEARCH_TEXT,
    SEARCH_TEXT_DESCRIPTION,
)
from docpipe.core.retrieval.application.passages import take_turns
from docpipe.core.retrieval.application.sql_retriever import SqlRetriever, note_for
from docpipe.core.retrieval.application.sql_validator import SqlRejectedError
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.agent import AgentStep, CitedDocument
from docpipe.core.retrieval.domain.models.query import MAX_QUERY_LENGTH, Hit, NoteCode, ResultItem, SqlResultItem
from docpipe.core.retrieval.domain.models.sql import SqlErrorCategory, SqlTableTarget
from docpipe.core.retrieval.domain.models.targets import VectorStoreTarget
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_MAX_SQL_LENGTH = 10_000
_MAX_ID_LENGTH = 512
_MAX_REASON_LENGTH = 200
_WIDE_ROW_HINT = "A row is too long to show. Select fewer columns."
# "id", or the name that a join gives it, such as "invoice_id".
_ID_COLUMN = re.compile(r"(?:^|_)id$", re.IGNORECASE)


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    # First, so that the model says what it wants before it writes the query. A call without it still works.
    reason: str | None = Field(
        default=None,
        description=(
            "One short sentence for the user, in the language of the question: what you look up now, and what for. "
            "Plain words, without SQL, IDs or names of tables and columns."
        ),
    )


class SearchTextArguments(_Arguments):
    """What ``search_text`` accepts."""

    query: str = Field(
        min_length=1,
        max_length=MAX_QUERY_LENGTH,
        pattern=r"\S",
        description="What to look for, with the names of the companies, people or documents.",
    )
    document_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=_MAX_ID_LENGTH,
        pattern=r"\S",
        description="Search only inside this document. Take the ID from a passage or from the id column of a table.",
    )


class QueryTablesArguments(_Arguments):
    """What ``query_tables`` accepts."""

    sql: str = Field(min_length=1, max_length=_MAX_SQL_LENGTH, description="The statement.")


@dataclass(kw_only=True)
class Evidence:
    """What the model was shown during a run."""

    hits_by_store: dict[tuple[str, bool], list[Hit]] = field(default_factory=dict)
    tables: list[SqlResultItem] = field(default_factory=list)
    document_ids: set[str] = field(default_factory=set)
    notes: list[NoteCode] = field(default_factory=list)
    # Finding nothing is evidence as well.
    has_searched: bool = False


class AgentTools:
    """Runs the calls of the model. No argument can name a library, a user, a file or a connection."""

    def __init__(
        self,
        *,
        retriever: VectorRetriever,
        targets: Sequence[VectorStoreTarget],
        set_numbers: Mapping[str, int],
        limit: int,
        sql_retriever: SqlRetriever | None,
        tables: Sequence[SqlTableTarget],
    ) -> None:
        self._retriever = retriever
        self._targets = targets
        self._set_numbers = set_numbers
        self._limit = limit
        self._sql_retriever = sql_retriever
        self._tables = tables
        self.evidence = Evidence()

    @property
    def schemas(self) -> list[dict[str, Any]]:
        """The tools that this library supports."""
        schemas = [self._schema(name=SEARCH_TEXT, description=SEARCH_TEXT_DESCRIPTION, arguments=SearchTextArguments)]
        if self._tables:
            schemas.append(
                self._schema(name=QUERY_TABLES, description=QUERY_TABLES_DESCRIPTION, arguments=QueryTablesArguments)
            )
        return schemas

    @property
    def results(self) -> list[ResultItem | SqlResultItem]:
        """The rows and the passages that the model was shown, with the passages in library order."""
        stores = sorted(self.evidence.hits_by_store.items(), key=lambda item: self._set_numbers[item[0][0]])
        passages = [
            ResultItem(document_set_id=document_set_id, data=hits, correlatable=correlatable)
            for (document_set_id, correlatable), hits in stores
        ]
        return [*self.evidence.tables, *passages]

    async def call(self, *, call: ToolCall, max_characters: int, step: AgentStep) -> str:
        """Run a call and return its result, or a fixed error code, as JSON. Finish ``step`` when it worked."""
        try:
            if call.name == SEARCH_TEXT:
                search = SearchTextArguments.model_validate_json(call.arguments)
                step.reason = self._shown_reason(arguments=search)
                return await self.search_text(arguments=search, max_characters=max_characters, step=step)
            if call.name == QUERY_TABLES and self._tables:
                query = QueryTablesArguments.model_validate_json(call.arguments)
                step.reason = self._shown_reason(arguments=query)
                return await self._query_tables(arguments=query, max_characters=max_characters, step=step)
        except ValidationError:
            return self._error("invalid_arguments")
        except SqlQueryError as error:
            return self._error(self._sql_error(error=error))
        except Exception as error:
            logger.warning("The agent tool %s failed with %s", call.name, type(error).__name__)
            self.evidence.notes.append(NoteCode.STORE_FAILED if call.name == SEARCH_TEXT else NoteCode.SQL_FAILED)
            return self._error("failed")
        return self._error("unknown_tool")

    async def search_text(self, *, arguments: SearchTextArguments, max_characters: int, step: AgentStep) -> str:
        """Search all stores, or one document in all of them, and show the best passages of each store in turn."""
        outcome = await self._retriever.search(
            targets=self._targets, query=arguments.query, limit=self._limit, document_id=arguments.document_id
        )
        if outcome.failed_stores:
            self.evidence.notes.append(NoteCode.STORE_FAILED)

        shown: list[dict[str, Any]] = []
        reply: dict[str, Any] = {"passages": shown}
        if outcome.failed_stores:
            reply["incomplete"] = True
        for _, result, hit in take_turns(results=outcome.results):
            passage = {
                "document_set": self._set_numbers[result.document_set_id],
                "document_id": hit.document_id,
                "document_name": hit.document_name,
                "text": hit.text,
            }
            shown.append(passage)
            excess = _length(reply) - max_characters
            if excess > 0:
                shown.pop()
                reply["cut"] = True
                if shown:
                    break
                # Without a chunker a passage is a whole document. JSON writes some characters as two.
                room = (max_characters - _length({**reply, "passages": [passage | {"text": ""}]})) // 2
                if room > 0:
                    shortened = replace(hit, text=(hit.text or "")[:room])
                    shown.append(passage | {"text": shortened.text})
                    self._keep(result=result, hit=shortened, step=step)
                break
            self._keep(result=result, hit=hit, step=step)
        is_known = arguments.document_id is None or arguments.document_id in self.evidence.document_ids
        if not (shown or is_known or outcome.failed_stores):
            # Without this, a model that passes the name of a set believes that the set holds nothing.
            return self._error("unknown_document_id")
        self.evidence.has_searched = True
        if shown or not outcome.failed_stores:
            step.finish(result_count=len(shown), document_count=len({passage["document_id"] for passage in shown}))
        return json.dumps(reply, ensure_ascii=False)

    @staticmethod
    def _schema(*, name: str, description: str, arguments: type[BaseModel]) -> dict[str, Any]:
        """Describe a tool in the form that chat models expect."""
        parameters = arguments.model_json_schema()
        # Models often leave out an argument that is optional.
        parameters["required"] = ["reason", *parameters["required"]]
        function = {"name": name, "description": description, "parameters": parameters}
        return {"type": "function", "function": function}

    @staticmethod
    def _shown_reason(*, arguments: _Arguments) -> str | None:
        """Return the reason on one line and cut to a length that fits a list of steps."""
        return textwrap.shorten(arguments.reason or "", width=_MAX_REASON_LENGTH, placeholder="...") or None

    @staticmethod
    def _error(code: str) -> str:
        """Report a failure by a fixed code. The model's arguments and the text of an error are never repeated."""
        return json.dumps({"error": code})

    async def name_documents(self, *, document_ids: Sequence[str]) -> list[CitedDocument]:
        """Add their names to documents. A statement can return the ID of a document without its name."""
        hits = (hit for found in self.evidence.hits_by_store.values() for hit in found)
        names = {hit.document_id: hit.document_name for hit in hits if hit.document_name}
        unnamed = [document_id for document_id in document_ids if document_id not in names]
        if unnamed and self._sql_retriever:
            read_sets = {set_id for table in self.evidence.tables for set_id in table.document_set_ids}
            lookups = [
                self._sql_retriever.document_names(target=target, document_ids=unnamed)
                for target in self._tables
                if target.document_set_id in read_sets
            ]
            for found_names in await asyncio.gather(*lookups):
                names |= found_names
        return [
            CitedDocument(document_id=document_id, document_name=names.get(document_id)) for document_id in document_ids
        ]

    def _keep(self, *, result: ResultItem, hit: Hit, step: AgentStep) -> None:
        """Remember a passage that the model was shown: for this step, and once for the whole run."""
        step.results.append(replace(result, data=[hit]))
        hits = self.evidence.hits_by_store.setdefault((result.document_set_id, result.correlatable), [])
        if all((known.document_id, known.text) != (hit.document_id, hit.text) for known in hits):
            hits.append(hit)
        if hit.document_id:
            self.evidence.document_ids.add(hit.document_id)

    async def _query_tables(self, *, arguments: QueryTablesArguments, max_characters: int, step: AgentStep) -> str:
        """Run a statement and show as many of its rows as fit."""
        if self._sql_retriever is None:
            return self._error("unknown_tool")
        outcome = await self._sql_retriever.run(targets=self._tables, statement=arguments.sql)
        table = outcome.result
        if table is None:
            return self._error(SqlErrorCategory.FAILED)

        rows: list[list[Any]] = []
        reply: dict[str, Any] = {"columns": table.columns, "rows": rows, "cut": True, "hint": _WIDE_ROW_HINT}
        size = _length(reply)
        if size > max_characters:
            return self._error("too_many_columns")
        for row in table.rows:
            size += _length(row) + 2
            if size > max_characters:
                break
            rows.append(row)
        is_cut = table.truncated or len(rows) < len(table.rows)
        if not is_cut:
            del reply["cut"]
        if rows or not is_cut:
            del reply["hint"]

        shown_table = replace(table, rows=rows, truncated=is_cut)
        self.evidence.tables.append(shown_table)
        step.results.append(shown_table)
        id_columns = [index for index, column in enumerate(table.columns) if _ID_COLUMN.search(column)]
        self.evidence.document_ids.update(str(row[index]) for row in rows for index in id_columns)
        self.evidence.has_searched = True
        step.finish(result_count=len(rows))
        return json.dumps(reply, ensure_ascii=False)

    def _sql_error(self, *, error: SqlQueryError) -> str:
        """Return the code for the model. Only a failure that it cannot correct is noted in the response."""
        if isinstance(error, SqlRejectedError):
            return error.rule.value
        if not error.category.repairable:
            self.evidence.notes.append(note_for(category=error.category))
        return error.category.value


def _length(value: Any) -> int:
    """Return the length of a value as the model sees it."""
    return len(json.dumps(value, ensure_ascii=False))
