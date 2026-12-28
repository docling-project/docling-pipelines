# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Answers a question from the table of a document set, with a query that the model writes."""

import asyncio
import json
import re
from collections.abc import Sequence

from docpipe.core.retrieval.application.sql_validator import SqlValidator
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.query import NoteCode, SqlResultItem
from docpipe.core.retrieval.domain.models.sql import SqlColumn, SqlErrorCategory, SqlOutcome, SqlTableTarget
from docpipe.core.retrieval.domain.ports.inference_port import InferencePort
from docpipe.core.retrieval.domain.ports.sql_engine_port import SQLEnginePort
from docpipe.core.retrieval.domain.ports.sql_target_source_port import SqlTargetSourcePort
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_MAX_COLUMNS = 200

_RULES = (
    "Write one DuckDB SELECT statement. CTEs and subqueries are allowed, but read no table except the given one, "
    "and write its name without a schema. "
    "Use only the listed columns, and common aggregate, window, text, number and date functions. "
    "Do not use JSON operators, table functions, PIVOT or recursive CTEs. "
    "A VARCHAR column can hold numbers or dates as text. Before you calculate with one or compare it as a number, "
    "remove the thousands separators and convert it, as in TRY_CAST(REPLACE(total, ',', '') AS DOUBLE). "
    "Compare names and other text without regard to case. "
    "Reply with the SQL only."
)
# A total has no single document, so requiring its id would force a wrong query.
_ID_RULE = " The result must include the id column, unless the statement combines rows, as SUM and COUNT do."
_WRITE_INSTRUCTIONS = "Write a query that answers the question. " + _RULES
_CORRECT_INSTRUCTIONS = "The statement failed with the given error. Correct it. " + _RULES

_FENCED_SQL = re.compile(r"```(?:\w+\n)?(.*?)```", re.DOTALL)

_NOTES = {
    SqlErrorCategory.REJECTED: NoteCode.SQL_REJECTED,
    SqlErrorCategory.TIMEOUT: NoteCode.SQL_TIMEOUT,
    SqlErrorCategory.CANCELLED: NoteCode.SQL_TIMEOUT,
    SqlErrorCategory.LOCK_TIMEOUT: NoteCode.SQL_UNAVAILABLE,
    SqlErrorCategory.UNAVAILABLE: NoteCode.SQL_UNAVAILABLE,
}


class SqlRetriever:
    """Queries the tables of document sets; a failure becomes a note and never fails the search.

    Create it once per process, because all requests share its limit on concurrent queries.
    """

    def __init__(
        self,
        *,
        source: SqlTargetSourcePort,
        engine: SQLEnginePort,
        model: InferencePort,
        config: RetrievalConfig,
    ) -> None:
        self._source = source
        self._engine = engine
        self._model = model
        self._max_retries = config.sql.max_retries
        self._slots = asyncio.Semaphore(config.max_concurrent_searches)

    @staticmethod
    def _schema(*, columns: Sequence[SqlColumn]) -> dict[str, object]:
        """Describe the table to the model by its column names and types, never by its rows."""
        schema: dict[str, object] = {
            "columns": [{"name": column.name, "type": column.type} for column in columns[:_MAX_COLUMNS]]
        }
        if len(columns) > _MAX_COLUMNS:
            schema["columns_left_out"] = len(columns) - _MAX_COLUMNS
        return schema

    async def query(self, *, document_set_id: str, question: str, correlatable: bool) -> SqlOutcome:
        """Return the rows that answer the question, or a note that says why there are none.

        ``correlatable`` asks for the ``id`` column, which joins the rows to the hits of a vector store. A total has
        none.
        """
        async with self._slots:
            try:
                return await self._query(document_set_id=document_set_id, question=question, correlatable=correlatable)
            except SqlQueryError as error:
                return SqlOutcome(note=_NOTES.get(error.category, NoteCode.SQL_FAILED))
            except Exception as error:
                # The text of a storage or model error can hold a path, a host or the question.
                logger.warning(
                    "Querying the table of document set %s failed with %s", document_set_id, type(error).__name__
                )
                return SqlOutcome(note=NoteCode.SQL_FAILED)

    async def _query(self, *, document_set_id: str, question: str, correlatable: bool) -> SqlOutcome:
        """Write, check and run a query, and let the model correct one that fails."""
        target = await asyncio.to_thread(self._source.target_for, document_set_id=document_set_id)
        if isinstance(target, NoteCode):
            return SqlOutcome(note=target)
        columns = await self._engine.describe(target=target)
        if not columns:
            return SqlOutcome(note=NoteCode.SQL_TARGET_INVALID)

        id_rule = _ID_RULE if correlatable else ""
        schema = self._schema(columns=columns)
        request = {
            "question": question,
            "document_set": target.document_set_name,
            "table": target.table_name,
            **schema,
        }
        statement = await self._ask(instructions=_WRITE_INSTRUCTIONS + id_rule, content=request)
        for _ in range(self._max_retries):
            try:
                return await self._run(target=target, statement=statement)
            except SqlQueryError as error:
                if not error.category.repairable:
                    raise
                # Only the category: the engine's message can quote a cell value.
                failure = {"error": error.category.value, "statement": statement, **schema}
            statement = await self._ask(instructions=_CORRECT_INSTRUCTIONS + id_rule, content=failure)
        return await self._run(target=target, statement=statement)

    async def _run(self, *, target: SqlTableTarget, statement: str) -> SqlOutcome:
        """Check and run one statement."""
        try:
            sql = SqlValidator.validate(sql=statement, allowed_table=target.table_name)
        except SqlQueryError as error:
            logger.warning("A generated statement was not run: %s (%s)", error.category, type(error).__name__)
            raise
        rows = await self._engine.execute(sql=sql)
        return SqlOutcome(
            result=SqlResultItem(
                document_set_id=target.document_set_id,
                statement=sql.text,
                columns=rows.columns,
                rows=rows.rows,
                truncated=rows.truncated,
            ),
            note=NoteCode.SQL_ROWS_TRUNCATED if rows.truncated else None,
        )

    async def _ask(self, *, instructions: str, content: dict[str, object]) -> str:
        """Return the SQL in the model's reply, which models often wrap in a code block."""
        # JSON escapes quotes, so no value can close its own string and pose as an instruction.
        messages = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": json.dumps(content, ensure_ascii=False)},
        ]
        reply = await self._model.chat(messages=messages)
        fenced = _FENCED_SQL.search(reply)
        return (fenced[1] if fenced else reply).strip()
