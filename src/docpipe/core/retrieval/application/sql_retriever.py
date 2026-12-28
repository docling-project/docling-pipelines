# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Answers a question from the table of a document set, with a query that the model writes."""

import asyncio
import json
import re
from collections.abc import Collection, Mapping, Sequence

from sqlglot import exp

from docpipe.core.retrieval.application.sql_validator import SqlValidator
from docpipe.core.retrieval.domain.document_table import FIELD_PREFIX
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.query import NoteCode, SqlResultItem
from docpipe.core.retrieval.domain.models.sql import SqlColumn, SqlErrorCategory, SqlOutcome, SqlTable, SqlTableTarget
from docpipe.core.retrieval.domain.ports.inference_port import InferencePort
from docpipe.core.retrieval.domain.ports.sql_engine_port import SQLEnginePort
from docpipe.core.retrieval.domain.ports.sql_target_source_port import SqlTargetSourcePort
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_MAX_COLUMNS = 200

SQL_RULES = (
    f"Columns named {FIELD_PREFIX}... hold what was extracted from the text of the document; the others describe its file. "
    "Use only the listed columns, and common aggregate, window, text, number and date functions. "
    "Do not use JSON operators, table functions, PIVOT or recursive CTEs. "
    "A VARCHAR column can hold numbers or dates as text. Before you calculate with one or compare it as a number, "
    "remove the thousands separators and convert it, as in TRY_CAST(REPLACE(total, ',', '') AS DOUBLE). "
    "Compare text without regard to case. Documents spell the same name in different ways, so find a name by its most "
    "distinctive words with ILIKE, without punctuation and legal forms. "
    "When you list rows, also select the columns that a reader knows them by, such as a number or a name, and those "
    "the question asks about."
)
_RULES = (
    "Write one DuckDB SELECT statement. CTEs and subqueries are allowed, but read no table except the given one, "
    f"and write its name without a schema. {SQL_RULES} Reply with the SQL only."
)
_NO_STATEMENT = "NONE"
# Without a way out, a model invents columns for a question that is about another document set.
_DECLINE_RULE = (
    " The table describes the documents of one document set, and the question can be about others. If the listed "
    f"columns hold nothing that answers the question or a part of it, reply {_NO_STATEMENT} instead of SQL."
)
# A total has no single document, so requiring its id would force a wrong query.
_ID_RULE = " The result must include the id column, unless the statement combines rows, as SUM and COUNT do."
_WRITE_INSTRUCTIONS = "Write a query that answers the question. " + _RULES + _DECLINE_RULE
_CORRECT_INSTRUCTIONS = "The statement failed with the given error. Correct it. " + _RULES
_RECHECK_INSTRUCTIONS = (
    "The statement ran and no row matched, which can be right. Check its filters: a name can be in another column, and "
    "a word can be spelled in another way. Correct a filter that does not fit, but keep every condition of the "
    "question. If all of them fit, reply with the same statement. "
) + _RULES

_FENCED_SQL = re.compile(r"```(?:\w+\n)?(.*?)```", re.DOTALL)

_NOTES = {
    SqlErrorCategory.REJECTED: NoteCode.SQL_REJECTED,
    SqlErrorCategory.TIMEOUT: NoteCode.SQL_TIMEOUT,
    SqlErrorCategory.CANCELLED: NoteCode.SQL_TIMEOUT,
    SqlErrorCategory.LOCK_TIMEOUT: NoteCode.SQL_UNAVAILABLE,
    SqlErrorCategory.UNAVAILABLE: NoteCode.SQL_UNAVAILABLE,
}


def note_for(*, category: SqlErrorCategory) -> NoteCode:
    """Return the note for a query that failed."""
    return _NOTES.get(category, NoteCode.SQL_FAILED)


class SqlRetriever:
    """Queries the tables of document sets.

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
        """Describe the table to the model by its columns, never by its rows."""
        schema: dict[str, object] = {
            "columns": [
                {"name": column.name, "type": column.type}
                | ({"description": column.description} if column.description else {})
                for column in columns[:_MAX_COLUMNS]
            ]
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
                return SqlOutcome(note=note_for(category=error.category))
            except Exception as error:
                # The text of a storage or model error can hold a path, a host or the question.
                logger.warning(
                    "Querying the table of document set %s failed with %s", document_set_id, type(error).__name__
                )
                return SqlOutcome(note=NoteCode.SQL_FAILED)

    async def describe(self, *, document_set_id: str) -> SqlTable | NoteCode:
        """Return the table of a document set, or a note that says why it cannot be queried."""
        async with self._slots:
            try:
                return await self._describe(document_set_id=document_set_id)
            except Exception as error:
                logger.warning(
                    "Reading the columns of document set %s failed with %s", document_set_id, type(error).__name__
                )
                return NoteCode.SQL_UNAVAILABLE

    async def run(self, *, targets: Sequence[SqlTableTarget], statement: str) -> SqlOutcome:
        """Check and run one statement over the tables of ``targets``, without corrections.

        Raises:
            SqlQueryError: If the statement is rejected or fails.
        """
        async with self._slots:
            return await self._run(targets=targets, statement=statement)

    async def document_names(self, *, target: SqlTableTarget, document_ids: Collection[str]) -> dict[str, str]:
        """Look up the names of documents in one table. A table without names gives none."""
        statement = (
            exp.select("id", "document_name")
            .from_(exp.table_(target.table_name, quoted=True))
            .where(exp.column("id").isin(*document_ids), exp.column("document_name").is_(exp.null()).not_())
        )
        try:
            outcome = await self.run(targets=[target], statement=statement.sql(dialect="duckdb"))
        except Exception as error:
            # An answer without the names is better than none.
            logger.warning(
                "Reading document names of document set %s failed with %s", target.document_set_id, type(error).__name__
            )
            return {}
        return {str(document_id): str(name) for document_id, name in outcome.result.rows} if outcome.result else {}

    async def _query(self, *, document_set_id: str, question: str, correlatable: bool) -> SqlOutcome:
        """Write, check and run a query, and let the model look again at one that finds nothing."""
        table = await self._describe(document_set_id=document_set_id)
        if isinstance(table, NoteCode):
            return SqlOutcome(note=table)

        target = table.target
        id_rule = _ID_RULE if correlatable else ""
        schema = self._schema(columns=table.columns)
        request = {
            "question": question,
            "document_set": target.document_set_name,
            "table": target.table_name,
            **schema,
        }
        statement = await self._ask(instructions=_WRITE_INSTRUCTIONS + id_rule, content=request)
        if statement.upper() == _NO_STATEMENT:
            return SqlOutcome(note=NoteCode.SQL_NOT_APPLICABLE)
        outcome = await self._run_corrected(target=target, statement=statement, schema=schema, id_rule=id_rule)
        if not outcome.found_nothing or not self._max_retries:
            return outcome
        return await self._recheck(target=target, question=question, outcome=outcome, schema=schema, id_rule=id_rule)

    async def _recheck(
        self,
        *,
        target: SqlTableTarget,
        question: str,
        outcome: SqlOutcome,
        schema: Mapping[str, object],
        id_rule: str,
    ) -> SqlOutcome:
        """Ask once whether the filters are right. The empty result stands unless another statement finds rows."""
        statement = outcome.result.statement if outcome.result else ""
        content = {"question": question, "statement": statement, **schema}
        try:
            reply = await self._ask(instructions=_RECHECK_INSTRUCTIONS + id_rule, content=content)
            second = await self._run(targets=[target], statement=reply)
        except Exception as error:
            logger.warning("Looking again at an empty result failed with %s", type(error).__name__)
            return outcome
        return outcome if second.found_nothing else second

    async def _run_corrected(
        self, *, target: SqlTableTarget, statement: str, schema: Mapping[str, object], id_rule: str
    ) -> SqlOutcome:
        """Run a statement, and let the model correct one that fails."""
        for _ in range(self._max_retries):
            try:
                return await self._run(targets=[target], statement=statement)
            except SqlQueryError as error:
                if not error.category.repairable:
                    raise
                # Only the category: the engine's message can quote a cell value.
                failure = {"error": error.category.value, "statement": statement, **schema}
            statement = await self._ask(instructions=_CORRECT_INSTRUCTIONS + id_rule, content=failure)
        return await self._run(targets=[target], statement=statement)

    async def _describe(self, *, document_set_id: str) -> SqlTable | NoteCode:
        """Find the table of a document set and read its columns."""
        target = await asyncio.to_thread(self._source.target_for, document_set_id=document_set_id)
        if isinstance(target, NoteCode):
            return target
        columns = await self._engine.describe(target=target)
        return SqlTable(target=target, columns=columns) if columns else NoteCode.SQL_TARGET_INVALID

    async def _run(self, *, targets: Sequence[SqlTableTarget], statement: str) -> SqlOutcome:
        """Check and run one statement."""
        try:
            sql = SqlValidator.validate(sql=statement, allowed_tables=[target.table_name for target in targets])
        except SqlQueryError as error:
            logger.warning("A generated statement was not run: %s (%s)", error.category, type(error).__name__)
            raise
        rows = await self._engine.execute(sql=sql)
        return SqlOutcome(
            result=SqlResultItem(
                document_set_ids=[
                    target.document_set_id for target in targets if target.table_name.lower() in sql.tables
                ],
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
