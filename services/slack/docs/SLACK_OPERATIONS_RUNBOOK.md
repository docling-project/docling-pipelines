# Slack Kafka Services Operations Runbook

This runbook covers day-two operation of the Slack Kafka services: the bridge, the router, the DLQ replay consumer
and the answerer. For the architecture and the reasons behind it, read
[`SLACK_KAFKA_SERVICES_GUIDE.md`](SLACK_KAFKA_SERVICES_GUIDE.md). For topics, keys, headers and the event schema, read
[`SLACK_EVENT_CONTRACTS_GUIDE.md`](SLACK_EVENT_CONTRACTS_GUIDE.md).

## Metrics and suggested alert thresholds

Every service serves `/metrics` (Prometheus text format) on its health port next to `/healthz`.
Nothing in this repository ships alert definitions: the thresholds below are starting points to copy into your own
alerting system and tune against your traffic. They have not been calibrated against a production workload.

| Metric | Type | Labels | Owner |
|---|---|---|---|
| `slack_consumer_lag` | gauge | `group`, `topic` | router, answerer, replay consumer |
| `slack_dead_letter_depth` | gauge | `topic` | router, answerer, replay consumer |
| `slack_bridge_produce_latency_seconds` | histogram | none | bridge |
| `slack_bridge_reconnects_total` | counter | none | bridge |
| `slack_bridge_delivery_failures_total` | counter | none | bridge |
| `slack_bridge_produce_errors_total` | counter | none | bridge |
| `slack_router_delivery_failures_total` | counter | none | router |
| `slack_http_429_total` | counter | `component` | router, answerer |
| `slack_stage_duration_seconds` | histogram | `service`, `stage` | router, answerer, replay consumer |
| `slack_lag_sample_errors_total` | counter | none | router, answerer, replay consumer |

The lag and dead-letter gauges are sampled from the broker every `SLACK_LAG_SAMPLE_SECONDS` seconds (default 15,
`0` turns the sampler off).

### Suggested thresholds

| Signal | Query idea | Suggested threshold | First action |
|---|---|---|---|
| Dead-letter depth | `slack_dead_letter_depth` per `topic` | Warn above 0 for 15 minutes; page above 100 or when it grows for 1 hour | Inspect the dead-letter records (the `x-error-class` and `x-error-message` headers hold the sanitised error); fix the cause, then run the replay consumer |
| Bridge produce error rate | `rate(slack_bridge_delivery_failures_total[5m]) + rate(slack_bridge_produce_errors_total[5m])` | Warn above 0.1 per second for 5 minutes; page above 1 per second for 5 minutes | Check broker health and the bridge `/healthz`. Slack redelivers unacknowledged envelopes, so a short burst loses nothing |
| Router delivery failures | `rate(slack_router_delivery_failures_total[5m])` | Warn above 0.1 per second for 10 minutes | Check the broker and the Schema Registry. The router retries uncommitted records |
| Consumer lag | `slack_consumer_lag{group="slack-router"}` and `{group="slack-answerer"}` | Warn above 500 records for 10 minutes; page above 5000 for 10 minutes | Check the service `/healthz`; for the answerer check Slack 429s and the model backend |
| Slack rate limiting | `rate(slack_http_429_total[5m])` | Warn above 0 for 10 minutes | Reduce `SLACK_ANSWERER_MAX_CONCURRENCY` or the gap-fill rate |
| Bridge reconnects | `increase(slack_bridge_reconnects_total[1h])` | Warn above 5 per hour | Check network egress to Slack; frequent reconnects can mean the app token is shared with another process |
| Slow stage | `histogram_quantile(0.95, rate(slack_stage_duration_seconds_bucket[5m]))` per `service` and `stage` | Tune from observed values | Find which stage dominates before changing concurrency or partitions |
| Lag sampling blind | `increase(slack_lag_sample_errors_total[15m])` | Warn above 0 | The lag gauge keeps its last value while sampling fails, so treat it as stale |

The bridge acknowledges a Socket Mode envelope only after the broker confirms the record, so a produce error never
loses an event: Slack redelivers and the deterministic event id keeps the redelivery from producing a second row.

## Fixed names

| Kind | Name | Notes |
|---|---|---|
| Consumer group | `slack-router` | reads `slack.raw` (the ingest-only replay uses the same group) |
| Consumer group | `slack-answerer` | reads `slack.questions` |
| Consumer group | `slack-replay-consumer` | reads `${KAFKA_INPUT_TOPIC}.dlq` |
| Topics | `slack.raw`, `slack.questions`, `slack.questions.dlq`, `${KAFKA_INPUT_TOPIC}` and its `.dlq` | set `KAFKA_INPUT_TOPIC` explicitly on the router and the replay consumer; both default to the core default `docpipe-input` |
| Health ports | container: bridge 8081, router 8082, answerer 8083, replay 8084 (host: bridge 8085 to avoid Schema Registry on 8081) | `/healthz` and `/metrics` only; there is no `/readyz` |

The ACL file `acl/kafka-acls.yaml` grants `Read` on exactly the three groups above, so a service started with another
group id is refused on a cluster with authorization enabled. Do not override `SLACK_ANSWERER_GROUP_ID` or
`SLACK_REPLAY_GROUP_ID` unless you change the ACL file with it.

## Start the stack

Follow the commands in [section 5 of the services guide](SLACK_KAFKA_SERVICES_GUIDE.md#5-run-the-stack): build the
`docpipe` image first (the answerer image starts from it), export the secrets in the shell, then bring the layered Compose
files up. The `slack-register-mappings` one-shot registers both flows and the `slack.ingest` and `slack.delete` mappings
before the router starts, and running it again changes nothing. To check the registration by hand, list the event
mappings through the docpipe API and look for both keys.

A mapping for `slack.ingest` or `slack.delete` that points at a different flow cannot be changed through the REST API,
because the path parameter rejects the dot in the key. Delete the stale mapping from the mapping storage, then run the
one-shot again.

## Slack app scopes (unverified)

These scopes are derived from the Slack Web API methods the code calls. **They have not been confirmed against a live
workspace (task 4.12 stays open), and the mapping from method to scope is from the Slack documentation, not from a test.**
Confirm each one in the test workspace before cutover, and prune what is not needed.

| Where | Needed for | Scope or setting (unverified) |
|---|---|---|
| App-level token (`SLACK_APP_TOKEN`, bridge only) | the Socket Mode connection | `connections:write` |
| Event subscriptions | the events the router classifies | `message.channels`, `message.groups`, `message.im`, `message.mpim`, `app_mention` |
| Bot token | `conversations.history`, `conversations.replies` (router gap fill, answerer thread read, ingest flow) | `channels:history`, `groups:history`, `im:history`, `mpim:history` |
| Bot token | `conversations.info`, `conversations.list` (channel type, channel names) | `channels:read`, `groups:read`, `im:read`, `mpim:read` |
| Bot token | `users.list` (ingest flow user names) | `users:read` |
| Bot token | `files.info` and the file download (ingest flow) | `files:read` |
| Bot token | `chat.postMessage` (answerer reply) | `chat:write` |
| Bot token | `reactions.add` (the acknowledgement reaction) | `reactions:write` |
| Bot token | `auth.test` at router startup | none |

Only the bridge may hold `SLACK_APP_TOKEN`: the router, answerer and replay consumer refuse to start when it is
present, and `scripts/guard_no_xapp.py` fails the build when a file carries a token-shaped value.

## Staged rollout

Each step is reversible, and every step before step 4 leaves the live bot answering as it does today.

1. **Shadow bridge.** Run only the bridge, on its **own Slack app or in a test workspace**. Slack spreads events across
   every open connection of one app, so a second connection on the live app would take about half of the live bot's
   events. Compare `slack.raw` volume against what the live bot sees for the same channels over a day. The bridge is
   healthy when `slack_bridge_reconnects_total` stays flat and `slack_bridge_delivery_failures_total` stays at zero.
2. **Ingest-only router comparison.** Start the router with `--ingest-only` (or `SLACK_ROUTER_INGEST_ONLY=true`). It
   produces ingest events and never questions, so nothing answers. Point the ingest flow at a **scratch collection**
   (set `SLACK_COLLECTION_NAME` for the answerer and register a copy of the flow with another collection) and compare
   its content with the old bot's for the same threads: same text, same threads, same files. Replacing a collection is
   safe, because ingestion is idempotent on the deterministic row keys.
3. **Answerer cutover**, in this order, so no message gets two replies:
   1. Disable the old bot's answering (stop `--socket-mode` or the supervisor in `scripts/slack_bot.sh`), keeping ingest
      only if you want the comparison to continue.
   2. Start the answerer, then restart the router without `--ingest-only` so questions flow to `slack.questions`.
   3. Ask one question in a test channel; expect one threaded reply and an `eyes` reaction, and no dead letters.
   4. Move the live app's Socket Mode to the bridge.
4. **Retire the old path** after a soak period you choose (a week is a reasonable start). The bot's `--socket-mode`
   already logs a deprecation notice; polling and one-shot `--ask` stay. The bot and the services use **separate
   collections** (`slack_history` and `slack_messages`); never point both at one Milvus Lite file.

**Reversal.** Restart the router with `--ingest-only` (questions stop), stop the answerer, and start the old bot's
Socket Mode again. Ingested data stays valid. Dead-lettered questions in `slack.questions.dlq` are not replayed
automatically.

### Replaying with `--ingest-only` needs an offset reset

`--ingest-only` uses the same consumer group as the normal router (`slack-router`), so a second run starts where the
first stopped and finds nothing. To replay old `slack.raw` records, stop every router, then reset the group:

```bash
kafka-consumer-groups.sh --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS" --group slack-router \
  --topic slack.raw --reset-offsets --to-earliest --execute
```

(or `--to-datetime <ISO time>` to start from a point in time). The reset fails while any member of the group is still
connected. Ingest is idempotent, so replaying rows that exist is harmless. Let the replay reach zero lag (`slack_consumer_lag{group="slack-router"}`) before you restart the router without
`--ingest-only`: a router that starts in question mode while old records remain would treat their `@mentions` as new
questions.

## Operations

- **Dead-lettered ingest events.** Start the replay consumer with `--profile replay`. It republishes a dead letter
  unchanged under the same key, up to `SLACK_REPLAY_MAX_REPLAYS` times, at `SLACK_REPLAY_RATE_PER_SECOND`. A dead-lettered
  `delete` leaves content searchable until it is replayed: the replay consumer logs it and counts it.
- **Gap fill.** After an outage longer than Slack's redelivery window, run `slack-router-gap-fill --channel <id>
  --oldest <ISO time>` (also `--latest`, `--requests-per-second`, `--events-per-second`, `--page-size`). It reads
  `conversations.history` at a bounded rate and produces `slack.raw`-shaped events through the router path.
- **End-to-end check.** The harness in `e2e/` runs the real services over containers and a fake Slack (see section 7 of
  the services guide). It proves the wiring and the redelivery, replay, dead-letter, delete and edit paths; it does not
  prove anything about real Slack.

## Dry run in a test workspace (not yet done)

No dry run has been performed: it needs a real Slack workspace and bot credentials. Before cutover, run this scripted
procedure once and record the result next to the date and the commit:

1. Create a test app and workspace with the unverified scopes above; install it; invite the bot to one public channel
   (`$TEST_PUBLIC_CHANNEL`), one private channel (`$TEST_PRIVATE_CHANNEL`), and one direct message.
2. Start the shadow bridge and the ingest-only router on a scratch collection (steps 1 and 2):

   ```bash
   export SLACK_COLLECTION_NAME=slack_messages_dryrun
   export SLACK_ROUTER_INGEST_ONLY=true
   # Start stack per section 5 of SLACK_KAFKA_SERVICES_GUIDE.md, then confirm health:
   curl -fsS http://127.0.0.1:8085/healthz   # slack-bridge
   curl -fsS http://127.0.0.1:8082/healthz   # slack-router
   ```

3. Post in `$TEST_PUBLIC_CHANNEL`: a plain message, a threaded reply, a message with a file, an edit that removes the
   file, and a deletion. Repeat a plain message in `$TEST_PRIVATE_CHANNEL` and in the direct message (the DM must be
   dropped).
4. Verify `slack.raw` captured one record per event, no dead letters exist, bridge delivery failures are zero, and the
   scratch collection matches the expected content (no rows for the deleted message, removed file, or DM):

   ```bash
   # Check end offsets on slack.raw and verify both DLQ topics have zero records
   kafka-get-offsets.sh --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS" --topic slack.raw
   kafka-get-offsets.sh --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS" --topic "${KAFKA_INPUT_TOPIC}.dlq"
   kafka-get-offsets.sh --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS" --topic slack.questions.dlq

   # Check bridge failures and router consumer lag reached zero
   curl -fsS http://127.0.0.1:8085/metrics | grep -E 'slack_bridge_(delivery_failures|produce_errors)_total'
   curl -fsS http://127.0.0.1:8082/metrics | grep -E 'slack_consumer_lag|slack_dead_letter_depth'
   ```

5. Start the old bot's answering in the same channel for the cutover rehearsal, then follow cutover step 3 (stop the old
   bot's answering first, start `slack-answerer`, restart `slack-router` with `SLACK_ROUTER_INGEST_ONLY=false`). Ask the
   same question twice (once while only the old bot is active, once after cutover when only `slack-answerer` is active,
   never both enabled): confirm each produces exactly one reply, an `eyes` reaction, and zero dead letters:

   ```bash
   curl -fsS http://127.0.0.1:8083/healthz
   curl -fsS http://127.0.0.1:8083/metrics | grep -E 'slack_consumer_lag|slack_dead_letter_depth|slack_http_429_total'
   ```

6. Reverse the rollout (restart `slack-router` with `SLACK_ROUTER_INGEST_ONLY=true`, stop `slack-answerer`, restart the
   old bot's Socket Mode) and verify the old bot answers again with no duplicate replies.

Task 7.1 of the change stays open until this dry run has been executed in a real test workspace.

## Benchmark procedure (tasks 6.8 and 6.9, not yet run)

The benchmarks decide partition counts, replica sizes and the gap-fill rate. **None has been run against a real
workspace, so the repository holds no measured numbers and the defaults (one partition, replication factor 1 on the
local broker) are unmeasured.**

- **Local code-path check.** `cd services/slack && PYTHONPATH=e2e uv run python -m slack_e2e.benchmark --messages 20` pushes messages
  through the real bridge, router and ingest flow against the fake Slack and prints Slack calls per message by method,
  rows per message and the collection count. Its output is labelled as a local fake-Slack measurement: it shows how many
  calls the code makes, not what a real workspace allows, and it must not be copied into `design.md` as a benchmark
  result.
- **6.8, Slack calls per minute.** In a test workspace with traffic that matches production (message rate, thread
  depth, file share), run the stack for at least an hour. Count Slack Web API calls per method (a counting proxy in front
  of Slack, or the app's usage view if your plan provides one), divide by minutes, and compare each method against its
  documented rate-limit tier. Watch `slack_http_429_total` and any `Retry-After`. Repeat while a gap fill runs at the
  planned `--requests-per-second`.
- **6.9, per-message ingest cost and collection count.** Measure rows, bytes and embedding time per message (flow
  run duration from the listener log), and count Milvus collections after a week of traffic, since the services use one
  collection and the old bot may use one per channel.
- **Record** the numbers with the date, workspace size and commit in `design.md`, then set partitions and replicas from
  them. Until then both tasks stay open.
