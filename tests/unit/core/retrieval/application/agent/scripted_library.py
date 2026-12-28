# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A library with a real DuckDB file, a fake vector store and a scripted model."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import duckdb

from docpipe.core.assets.derivatives.domain.models.derivative import (
    ColumnMapping,
    DocumentSetDerivative,
    EmbeddingSpec,
    VectorStoreDerivative,
)
from docpipe.core.ports.llm_tool_calling_port import ToolCall, ToolChatReply
from docpipe.core.retrieval.adapters.cache.memory_cache import MemoryRetrievalCache
from docpipe.core.retrieval.adapters.sql.duckdb_sql_engine import DuckDBSqlEngine
from docpipe.core.retrieval.application.agent.retrieval_agent import RetrievalAgent
from docpipe.core.retrieval.application.search_service import SearchService
from docpipe.core.retrieval.application.sql_retriever import SqlRetriever
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.models.agent import AgentStep
from docpipe.core.retrieval.domain.models.query import Hit, NoteCode, QueryRequest, QueryResponse
from docpipe.core.retrieval.domain.models.sql import SqlTableTarget
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.duckdb import connection_manager

QUESTION = "purple giraffe"

_HITS = {
    "invoices": [Hit(document_id="inv-1", document_name="one.pdf", text="Invoice for Acme under CT-1", score=0.9)],
    "contracts": [Hit(document_id="ct-1", document_name="ct.pdf", text="CT-1 ends in May", score=0.8)],
    "salaries": [Hit(document_id="pay-1", document_name="pay.pdf", text="Salary of alice", score=0.7)],
}

type Step = ToolChatReply | Exception | Callable[..., ToolChatReply]


def call(name: str, *, call_id: str = "c", **arguments: Any) -> ToolCall:
    """Return a call of the model."""
    return ToolCall(id=call_id, name=name, arguments=json.dumps(arguments))


def calls(*tool_calls: ToolCall) -> ToolChatReply:
    """Return a turn in which the model calls tools."""
    return ToolChatReply(tool_calls=tool_calls)


def sql(statement: str) -> ToolChatReply:
    """Return a turn in which the model runs a statement."""
    return calls(call("query_tables", sql=statement))


def search(query: str = "x", **arguments: Any) -> ToolChatReply:
    """Return a turn in which the model searches."""
    return calls(call("search_text", query=query, **arguments))


def answer(text: str) -> ToolChatReply:
    """Return a turn in which the model answers."""
    return ToolChatReply(content=text)


class ScriptedModel:
    """Takes one step after the other and repeats the last one. ``chat`` writes the answer of a stopped run."""

    def __init__(self, *steps: Step) -> None:
        self._steps = steps
        self.requests: list[dict[str, Any]] = []
        self.chat = AsyncMock(return_value="written from the results")

    async def chat_with_tools(self, **request: Any) -> ToolChatReply:
        step = self._steps[min(len(self.requests), len(self._steps) - 1)]
        self.requests.append({**request, "messages": list(request["messages"])})
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, ToolChatReply) else step(**request)

    @property
    def tool_results(self) -> list[Any]:
        """What the tools returned, as the model saw it in its last turn."""
        return [
            json.loads(message["content"]) for message in self.requests[-1]["messages"] if message["role"] == "tool"
        ]

    @property
    def library(self) -> list[dict[str, Any]]:
        """The description of the library that the model got."""
        library: list[dict[str, Any]] = json.loads(self.requests[0]["messages"][1]["content"])["library"]
        return library


class Library:
    """Invoices and contracts with a table, and protected salaries."""

    def __init__(self, folder: Path, *steps: Step, sql_enabled: bool = True, **agent: Any) -> None:
        self.model = ScriptedModel(*steps)
        self.database = folder / "private.duckdb"
        with duckdb.connect(str(self.database)) as connection:
            connection.execute(
                "CREATE TABLE invoices (id VARCHAR, name VARCHAR, contract VARCHAR, total DOUBLE, path VARCHAR)"
            )
            connection.execute(
                "INSERT INTO invoices VALUES ('inv-1', 'one.pdf', 'CT-1', 10.5, '/srv'), ('inv-2', 'two.pdf', 'CT-1', 4, '/srv')"
            )
            connection.execute("CREATE TABLE contracts (id VARCHAR, number VARCHAR, vendor VARCHAR)")
            connection.execute("INSERT INTO contracts VALUES ('ct-1', 'CT-1', 'Acme')")
            connection.execute("CREATE TABLE salaries (id VARCHAR, amount DOUBLE)")
            connection.execute("INSERT INTO salaries VALUES ('pay-1', 99999)")
        # The first use logs a line of its own, which the tests that read the log do not expect.
        connection_manager.DuckDBConnectionManager()

        self.config = RetrievalConfig.model_validate(
            {
                "vector_stores": {"opensearch": {"host": "h"}},
                "vector": {"focus_documents": 0},
                "embeddings": {"allowed_models": {"litellm": ["e5"]}},
                "llm": {"provider": "litellm", "model_id": "m"},
                "sql": {"enabled": sql_enabled},
                "agent": {"enabled": True, **agent},
            }
        )
        self.sets = [self._set("invoices"), self._set("contracts"), self._set("salaries", protected=True)]
        self.store = MagicMock(supports_acl_filter=True)
        self.store.search.side_effect = self._search
        self.service = self._service()

    @staticmethod
    def _set(name: str, *, protected: bool = False) -> DocumentSetDerivative:
        store = VectorStoreDerivative(
            provider="opensearch",
            path=name,
            embedding=EmbeddingSpec(embedding_type="dense", provider="litellm", model_id="e5"),
            column_mapping=ColumnMapping(allowed_users="allowed_users"),
        )
        return DocumentSetDerivative(
            document_set_id=name,
            name=name.title(),
            purpose=f"All {name}",
            vector_stores=[store],
            acl_protected=protected,
        )

    @staticmethod
    def _search(*, target: Any, document_ids: Any = (), **_: Any) -> list[Hit]:
        """Compare IDs loosely, as a store may do."""
        wanted = [document_id.lower() for document_id in document_ids]
        return [hit for hit in _HITS[target.path] if not wanted or str(hit.document_id).lower() in wanted]

    def _service(self) -> SearchService:
        resolver = MagicMock(**{"list_for_library.return_value": self.sets})
        source = MagicMock()
        source.target_for.side_effect = lambda *, document_set_id: SqlTableTarget(
            document_set_id=document_set_id, document_set_name=document_set_id, table_name=document_set_id
        )
        adapters = {"opensearch": self.store}
        retriever = VectorRetriever(
            embedder=AsyncMock(**{"embed.return_value": [0.1]}), adapters=adapters, config=self.config
        )
        self.engine = DuckDBSqlEngine(database_path=str(self.database), config=self.config.sql)
        sql_retriever = None
        if self.config.sql_enabled:
            sql_retriever = SqlRetriever(
                source=source, engine=self.engine, model=MagicMock(chat=self.model.chat), config=self.config
            )
        synthesizer = Synthesizer(model=MagicMock(chat=self.model.chat), config=self.config.synthesis)
        agent = RetrievalAgent(
            model=self.model,  # type: ignore[arg-type]
            retriever=retriever,
            sql_retriever=sql_retriever,
            synthesizer=synthesizer,
            config=self.config.agent,
        )
        return SearchService(
            resolver=resolver,
            adapters=adapters,
            retriever=retriever,
            synthesizer=synthesizer,
            cache=MemoryRetrievalCache(config=self.config.cache),
            config=self.config,
            sql_retriever=sql_retriever,
            agent=agent,
        )

    async def ask(self, *, caller: str = "alice", steps: list[AgentStep] | None = None) -> QueryResponse:
        """Ask the agent the question over the whole library."""
        request = QueryRequest(query=QUESTION, document_library_id="lib")
        return await self.service.ask_agent(request=request, caller=caller, steps=[] if steps is None else steps)


def own_notes(response: QueryResponse) -> list[NoteCode]:
    """Return the notes without the one that the protected set gives each time."""
    return [note for note in response.additional_info.notes if note is not NoteCode.ACL_PROTECTED_STORE_SKIPPED]
