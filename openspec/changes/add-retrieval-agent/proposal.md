# Proposal

## Why

`add-retrieval-service` and `add-retrieval-text-to-sql` answer a question in one pass: search every store once, write one
SQL statement for each table, and write the answer from what came back. That fails for a question whose second step
depends on the first. "What law governs the contract that invoice 4711 refers to?" needs the invoice, then the contract
number, then a search inside that contract. It also fails in a set of similar documents, such as monthly statements,
where one search returns passages of many people and months.

An agent works in steps: it reads a result and decides what to look up next. In a trial with a prototype it answered far
more questions correctly than the one-pass search did, above all across documents. The numbers and how they were measured
belong in the pull request.

## What Changes

- **Two routes for the agent.** `POST /v2/retrieval/agent/search` starts a run and
  `GET /v2/retrieval/agent/search/result/{query_id}` returns it. The request, the roles and the background jobs are those of
  a search. The search routes do not change. The agent is off by default.
- **Steps that can be shown.** Each poll returns what the agent has done so far, with the reason that the
  model gave for each step and the number of results.
- **A bounded loop.** The model gets two tools and may call them until it answers. Model calls, tool calls, time and
  text are limited, and a part of the time is kept for the answer.
- **It knows the library before it starts.** The first message describes the document sets: purpose and summary from the
  data card, whether text search is possible, and the table with its columns and their descriptions. The service builds it;
  nobody has to write it.
- **Two read-only tools:** `search_text` (all documents or one) and `query_tables` (one `SELECT` over the tables of the
  library, joins allowed).
- **The same gates as before.** SQL passes the validator and the locked-down connection of `add-retrieval-text-to-sql`.
  Protected sets are searched only as the caller, and never through a table.
- **Citations that are checked.** The answer names its documents, and a citation of a document that no tool returned is
  removed.
- **Tool calling for language models.** A port next to `LLMInferencePort`, implemented for LiteLLM and watsonx.

**Layers affected:** backend-only. No frontend, BFF, or Redux changes.

**Affected REST routes:** new `POST /v2/retrieval/agent/search` and `GET /v2/retrieval/agent/search/result/{query_id}`.

**Affected operators and storage adapters:** none.

## Capabilities

### New Capabilities

- `backend/retrieval-agent`: the agent routes, the steps, the limits, what the model is told, the tools and what they may reach, citations
  and failures.

### Modified Capabilities

None. The routes and the SQL validator are described in changes that are not archived yet, so what the agent adds to them
is part of the new capability.

## Dependencies

Implementable only after `add-retrieval-service` and `add-retrieval-text-to-sql`. Tables of extracted entities can be
offered to `query_tables` later.

## Non-goals

- **More tools.** Counting and listing documents is a statement over a table. A tool that reads a whole document needs
  sections in order, which the stores do not return today.
- **Example values of columns in the prompt.** The model can look at a few rows itself when a question needs it.
- **Running code.** The model writes SQL and nothing else. A Python or shell tool would need a sandbox.
- **Connections or credentials for the model.** It never sees a path, a host or a connection name.
- **Conversations.** Each request is on its own.
- **Tools of other servers, custom tools, and web access.**
- **Knowledge graph.** Out of scope.
- **A plan mode** for models that cannot call tools.
- **A stream of events or of the answer.** Steps come with each poll, and the answer comes at the end.
- **A screen in the UI.** The steps are there for it.

## Impact

- New: `core/ports/llm_tool_calling_port.py`, `core/retrieval/agent/`, and tests.
- Changed: the LiteLLM and watsonx clients and adapters, `core/retrieval/application/{sql_validator,vector_retriever}.py`,
  the DuckDB engine, the retrieval factory, routes, DTOs and mapper, `docling-pipelines-config.yaml.example`
  (`retrieval.agent`), and `RETRIEVAL_SERVICE_GUIDE.md`.
- Operational: an answer takes several model calls, so it is slower and costs more than a search.
