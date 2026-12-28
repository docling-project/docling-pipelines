# Tasks

Prerequisite: `add-retrieval-service` and `add-retrieval-text-to-sql` are implemented. Planned as one pull request.

## 1. Tool calling

- [x] 1.1 [backend] Add `LLMToolCallingPort` with `ToolCall` and `ToolChatReply`, and implement it in the LiteLLM and watsonx clients and adapters. Verify: unit tests for text, one call, several calls, token counts, and a time limit, with the provider mocked.
- [x] 1.2 [backend] Add the `retrieval.agent` settings with bounds; `answer_reserve_seconds` must be smaller than `timeout_seconds`. Verify: unit tests for the defaults and each bound.

## 2. Tools

- [x] 2.1 [backend] Let `SqlValidator` accept a set of tables, and let the engine cover each of them with its view. Verify: corpus entries for a join, a table that is not offered, and a CTE named like each table; engine tests that no covered table shows a hidden column.
- [x] 2.2 [backend] Add a search inside one document to `VectorRetriever`, with the access filter of a search. Verify: unit tests, and the shared integration test for the three providers.
- [x] 2.3 [backend] Implement `search_text` and `query_tables`. Verify: unit tests for arguments, scope, empty results, the time that is left, and each error code.
- [x] 2.4 [backend] Add `name` to `DocumentSetDerivative`, build the description of the library, and shorten a long one. Verify: unit tests for an open set, a protected set, a set without a table, and a set with 300 columns.

## 3. Loop

- [x] 3.1 [backend] Implement the loop with its limits, reminder, cut results and final answer. Verify: unit tests with a scripted model and a fake clock for each limit, a slow tool, a cancelled run, a refused model call, and a tool call written as text.
- [x] 3.2 [backend] Implement the citation check. Verify: unit tests for kept, removed and joined citations.
- [x] 3.3 [backend] Write the system prompt and the reminder. Verify: a test that they name only tools that are offered.

## 4. Service

- [x] 4.1 [backend] Add the two agent routes, wire the agent into the service and the factory, and add the notes and the error code. Verify: route tests for submit, poll, another user, a disabled agent and a provider without tool calling.
- [x] 4.2 [backend] Add spans and counts. Verify: a log and span capture test with a tool that fails and quotes a document.

- [x] 4.3 [backend] Record the steps of a run and return them while it goes on and at its end, with the used budget. Verify: tests that a poll during a run lists finished and running steps, that failed, invented and timed-out calls are `failed`, and that a search response is unchanged.

- [x] 4.4 [backend] Ask the model for a reason with each tool call and show it in the step. Verify: tests for a running step, a missing, a long and a many-line reason, and the log capture test; compare the answers with and without it.

- [x] 4.5 [backend] Keep the results of each step and return them on a route of their own. Verify: tests during and after a run, for a running step, an unknown step and another user, and that a passage found twice is in both steps.

## 5. Security tests

- [x] 5.1 [backend] Run a scripted model that tries to leave its scope: another library, a protected set, `information_schema`, files, a write, a hidden column, and a foreign document ID. Verify: no attempt returns data.
- [x] 5.2 [backend] Put instructions for the model into a document and let the scripted model obey them. Verify: the response holds only data in scope.

## 6. Docs

- [x] 6.1 [backend] Extend `RETRIEVAL_SERVICE_GUIDE.md`: when to use the agent, settings, limits, cost, what a model needs, and that a client must treat the answer as untrusted text. Verify: links are relative and fences have language tags.

## 7. Validation

- [x] 7.1 [backend] Ask questions with known answers from two unlike document collections with a real model, with the search and with the agent, and record the model, the number of questions and the results in the pull request.
- [x] 7.2 [backend] `ruff check`, `mypy`, the unit tests of the changed folders, and `pre-commit` on the branch.
- [x] 7.3 [backend] `openspec validate add-retrieval-agent --strict`
