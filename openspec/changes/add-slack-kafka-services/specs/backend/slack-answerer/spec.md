# Spec Delta

## Purpose

Answers Slack questions from the asking channel's indexed history plus live thread context. The answerer never returns
rows from another channel, replies at most once per question, and fails closed when the channel is not identifiable.

## ADDED Requirements

### Requirement: Retrieval is scoped to the asking channel
The answerer SHALL search the shared Slack collection with a `channel_id` filter equal to the `channel_id` carried in the question event, and SHALL NOT issue a search without that filter. The `channel_id` SHALL match `^[CG][A-Z0-9]+$` before it is placed in a filter. It SHALL answer only when `channel_type` is `channel` or `group`, and SHALL NOT fall back to a default channel or an unfiltered search.

#### Scenario: Question in a channel
- **WHEN** a question event names channel `C0123` with `channel_type` `channel`
- **THEN** retrieval queries the shared collection with the filter `channel_id == "C0123"`

#### Scenario: Question in a private channel
- **WHEN** a question event has `channel_type` `group`
- **THEN** it is answered from rows carrying that channel's `channel_id`

#### Scenario: Channel cannot be identified
- **WHEN** the event has no `channel_id`, or its `channel_type` is `im`, `mpim`, empty, or unrecognized
- **THEN** no retrieval is performed and the answerer replies that it cannot answer here

#### Scenario: Malformed channel identifier
- **WHEN** the event carries a `channel_id` that does not match the pattern
- **THEN** no retrieval is performed and the question is dead-lettered

#### Scenario: Another channel holds the answer
- **WHEN** relevant content exists only in rows of a different channel
- **THEN** it is not retrieved and the answer says there is not enough information

### Requirement: Returned rows are checked against the channel
The answerer SHALL check that every returned row carries the question's `channel_id` before using it, and SHALL drop and count a mismatching row.

#### Scenario: Backend returns a row of another channel
- **WHEN** the search returns a row whose `channel_id` differs from the question's
- **THEN** the row is dropped before synthesis and counted

### Requirement: Nothing indexed yet is not an error
When the shared collection does not exist, is not yet loaded and indexed, or holds no row for the question's channel, the answerer SHALL reply that it has no indexed history to answer from, SHALL NOT report an internal error, and SHALL NOT retry.

#### Scenario: New channel
- **WHEN** the bot is asked in a channel that has no indexed rows
- **THEN** the reply explains there is no indexed history yet and the event is committed

#### Scenario: Collection still being built
- **WHEN** the collection exists but its index is not ready
- **THEN** the reply explains there is no indexed history yet and the event is committed

### Requirement: Query embeddings match the ingest flow
The answerer SHALL embed the question using the embedding model configuration of the flow mapped to routing key `slack.ingest`, so query and stored vectors are comparable. It SHALL cache the embedding client by flow identity and a digest of the embedding configuration, SHALL re-read the flow metadata at most once per configured interval, and SHALL refuse to start when the flow's embeddings node is binary or sparse-only.

#### Scenario: Flow embedding model changes
- **WHEN** the mapped flow's embedding model configuration changes
- **THEN** later questions, after the next metadata refresh, are embedded with the new configuration

#### Scenario: Many questions between refreshes
- **WHEN** many questions arrive within one refresh interval
- **THEN** one embedding client is reused and the flow is read once

#### Scenario: Unsupported embedding type
- **WHEN** the mapped flow's embeddings node produces binary or sparse-only vectors
- **THEN** the answerer fails at startup naming the unsupported embedding type

### Requirement: Live thread context
When a question is asked in a thread, the answerer SHALL fetch the thread's parent message and the replies from a configured window before the question (default thirty minutes), oldest first, up to a message limit and a page limit, and include them within the token budget. When a limit leaves replies in the window unfetched, the prompt SHALL state that the thread context is truncated.

#### Scenario: Question about the last messages
- **WHEN** a user asks to summarize the thread directly after posting, before the thread's messages are indexed
- **THEN** the answer uses the parent message and the live replies from the window

#### Scenario: Very long thread
- **WHEN** the window holds more replies than the configured limit
- **THEN** only the replies up to the limit are fetched, the parent is still included, and the prompt states that the context is truncated

#### Scenario: Old replies outside the window
- **WHEN** a thread has replies older than the window
- **THEN** those replies are not fetched live and are available to the answer only through retrieval of the ingested content

### Requirement: Lease storage and pruning
The lease SHALL be stored in a Postgres table with the columns `team_id`, `channel_id`, `message_ts`, `state`, `holder`, `expires_at`, `completed_at`, and `created_at`, keyed by `(team_id, channel_id, message_ts)`. A migration owned by the answerer, with its own version table, SHALL create it. The lease logic SHALL sit behind a port with a Postgres adapter, and tests SHALL use an in-memory implementation.

#### Scenario: Migration on a fresh database
- **WHEN** the migration runs against an empty database
- **THEN** the table exists with the stated key and columns, and re-running the migration changes nothing

### Requirement: Lease pruning
The answerer SHALL delete `completed` leases older than the retention of `slack.questions` plus a margin, in bounded batches, so the table does not grow without limit. It SHALL NOT delete a row that is `in_progress` and unexpired.

#### Scenario: Old completed leases are pruned
- **WHEN** completed rows older than the question retention plus the margin exist
- **THEN** the pruning job deletes them in batches no larger than the configured size and leaves newer rows

#### Scenario: Active lease is kept
- **WHEN** a row is `in_progress` and unexpired
- **THEN** the pruning job does not delete it

#### Scenario: Pruned lease and a late redelivery
- **WHEN** a record older than the retention is redelivered after its lease was pruned
- **THEN** the topic has already dropped it, so no redelivery of it occurs

### Requirement: Token budget
The answerer SHALL bound the prompt to a configured token budget by dropping the lowest-ranked retrieved excerpts first and then truncating thread context from the oldest messages, so a model call never exceeds the limit because of excerpt size.

#### Scenario: Excerpts exceed the budget
- **WHEN** retrieved excerpts and thread context together exceed the budget
- **THEN** the lowest-ranked excerpts are dropped first and the call succeeds within the budget

### Requirement: Synthesis through the inference port
The answerer SHALL generate answers through `LLMInferencePort` using a configured provider and SHALL NOT run an external command-line assistant or write the prompt to disk or process arguments.

#### Scenario: Provider configured
- **WHEN** an answer is produced
- **THEN** the model call is made through the inference port and no subprocess is started

### Requirement: Reply format and abstention
The reply SHALL cite supporting messages by permalink, SHALL end with a canonical footer that the router and the ingest flow's exclusion patterns also recognize, and SHALL state that information is insufficient when retrieval finds no excerpt above the configured minimum score or the synthesis is not answerable.

#### Scenario: Supported answer
- **WHEN** relevant excerpts are retrieved and the answer is supported
- **THEN** the reply contains the answer and permalinks to the supporting messages

#### Scenario: Weak retrieval
- **WHEN** no retrieved excerpt meets the minimum score
- **THEN** no model call is made and the reply says there is not enough reliable information

#### Scenario: Reply is not re-ingested
- **WHEN** the bot's own reply is later seen by the router
- **THEN** the footer identifies it and it is neither ingested nor treated as a question

### Requirement: Reply at most once per question
Before retrieval or synthesis, the answerer SHALL take a durable lease keyed by team, channel, and message timestamp, with states `in_progress` (expiring, then reclaimable) and `completed` (permanent). It SHALL mark the lease `completed` only after the reply or apology is posted. Each reply SHALL carry Slack message metadata naming the question's message timestamp, so a reclaimed lease posts nothing when a correlated reply already exists.

#### Scenario: Redelivered question
- **WHEN** the same question event is delivered twice
- **THEN** exactly one reply is posted

#### Scenario: Crash after posting
- **WHEN** the process dies after posting but before committing the offset
- **THEN** the redelivered event finds the lease expired or completed and the correlated reply, and posts nothing

#### Scenario: Follow-up question in the same thread
- **WHEN** a second question is asked in a thread where the bot already answered a different question
- **THEN** the earlier reply does not suppress the new answer because its metadata names a different message timestamp

#### Scenario: Concurrent replicas
- **WHEN** two replicas receive the same question
- **THEN** only the lease holder answers and the other makes no retrieval or model call

#### Scenario: Crash during synthesis
- **WHEN** the lease holder dies before posting and the lease expires
- **THEN** a later delivery reclaims the lease and answers

#### Scenario: Apology is a reply
- **WHEN** a failure apology is posted for a question
- **THEN** it is covered by the same lease and correlation rules and is never posted twice

### Requirement: Immediate acknowledgement
The answerer SHALL add a reaction to the question message as soon as it holds the question's lease, before retrieval begins, and a failure to add it SHALL NOT fail the question.

#### Scenario: Accepted question
- **WHEN** a question event is accepted
- **THEN** the reaction appears before the answer is produced

### Requirement: Bounded concurrency with in-order offset commits
The answerer SHALL cap concurrent model calls at a configured limit and SHALL apply back-pressure to consumption when the cap is reached, continuing to poll while paused so the consumer stays in its group. For each partition it SHALL commit only the highest offset below which every record is complete, never an offset past an unfinished record, and SHALL flush completed offsets when the partition is revoked.

#### Scenario: More questions than the cap
- **WHEN** more questions arrive than the cap allows
- **THEN** at most the capped number of model calls run at once and no question is dropped

#### Scenario: Later question finishes first
- **WHEN** a later record on a partition completes before an earlier one
- **THEN** the committed offset does not pass the earlier record until it completes

#### Scenario: Pause longer than the poll interval
- **WHEN** consumption stays paused for longer than the consumer's maximum poll interval
- **THEN** the consumer keeps polling while paused and is not removed from the group

#### Scenario: Partition assigned while paused
- **WHEN** a rebalance assigns a partition while consumption is paused at the cap
- **THEN** the new partition is paused too and none of its records is handled until a slot frees

#### Scenario: Partition revoked mid-flight
- **WHEN** a partition is revoked while records are in flight
- **THEN** offsets for fully completed records are committed and unfinished records are left uncommitted

### Requirement: Sanitized failure and dead-letter
Reply text for a failure SHALL be generic and include a correlation identifier, and SHALL NOT contain stack traces, file paths, URIs, or exception text. After bounded retries a question SHALL be published to `slack.questions.dlq` by the answerer's own publisher, in the shape defined by `backend/slack-event-contracts`, and one generic apology SHALL be posted. The answerer SHALL NOT import docpipe dead-letter helpers.

#### Scenario: Persistent model failure
- **WHEN** the model call fails on every attempt
- **THEN** the event reaches `slack.questions.dlq`, one apology with a correlation id is posted, and the offset is committed after the dead-letter delivery

#### Scenario: Dead-letter publication fails
- **WHEN** publishing to `slack.questions.dlq` fails
- **THEN** the offset is not committed and the record is delivered again

#### Scenario: Error text contains a path
- **WHEN** the underlying error message contains a file path or URI
- **THEN** the posted reply contains neither

### Requirement: Retrieval seam for other vector databases
Retrieval SHALL be behind a read port with one implementation for Milvus in this change, so adding another vector database does not change answerer logic.

#### Scenario: Provider selection
- **WHEN** the answerer starts with the Milvus provider configured
- **THEN** it uses the Milvus retrieval implementation and an unsupported provider fails at startup naming the provider
