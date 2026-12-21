# Slack RAG Demo

## Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- **Answer synthesis CLI** (at least one):
  - **DAM** (`dam` CLI via `npm install -g @dam-agents/cli`) with a `DAM_TOKEN` (used automatically when available), **or**
  - **IBM Bob CLI** (`bob`) on your `PATH` with `BOB_API_KEY`
- Permission to install apps in your Slack workspace

> **Socket Mode in this bot is deprecated.** The Slack Kafka services (`services/slack/`: bridge, router, answerer, replay) replace it with a durable, replayable pipeline; start with [`SLACK_KAFKA_SERVICES_GUIDE.md`](../../services/slack/docs/SLACK_KAFKA_SERVICES_GUIDE.md) and the [rollout runbook](../../services/slack/docs/SLACK_OPERATIONS_RUNBOOK.md). This bot and the Kafka services use **separate collections**: the bot writes `slack_history` (`--collection`), the services write `slack_messages`. The services use the networked Milvus of their Compose stack by default; if you point them at a Milvus Lite file instead, use a different file from this bot's `MILVUS_URI` (only one process can open a Lite file). Polling (`--channel`) and one-shot `--ask` are not deprecated and are unchanged.

## Choose a mode

| | Socket Mode (deprecated, see above) | Polling |
|---|---|---|
| How it works | The bot keeps a WebSocket open to Slack; Slack pushes events to it. No public URL needed. | The bot checks one channel every 3 seconds. |
| Ingests | Every new message in channels the bot is in, live; automatically backfills channel history when invited (`member_joined_channel`), and catches up missed offline invites on startup with `--per-channel-collections` | Only when someone posts `@bot !sync` |
| Answers | @mentions in any of its channels, and DMs | @mentions in one channel |
| Tokens | Bot token `xoxb-...` + app-level token `xapp-...` | Bot token `xoxb-...` |

## 1. Create the Slack app

1. Open <https://api.slack.com/apps>, click **Create New App**, choose **From a manifest**, and pick your workspace.
2. Paste this manifest (YAML tab) and click **Create**:

   ```yaml
   display_information:
     name: Slack RAG Bot
   features:
     app_home:
       messages_tab_enabled: true
       messages_tab_read_only_enabled: false
     bot_user:
       display_name: slack-rag-bot
       always_online: true
   oauth_config:
     scopes:
       bot:
         - channels:read
         - channels:history
         - groups:read
         - groups:history
         - im:history
         - chat:write
         - users:read
         - files:read
         - app_mentions:read
   settings:
     event_subscriptions:
       bot_events:
         - message.channels
         - message.groups
         - message.im
         - app_mention
         - member_joined_channel
     socket_mode_enabled: true
   ```

3. Under **OAuth & Permissions**, click **Install to Workspace**, then copy the **Bot User OAuth Token** (`xoxb-...`).
4. In Slack, add the bot to each channel it should read: `/invite @slack-rag-bot`.

### Socket Mode: two more steps

5. Under **Basic Information**, go to **App-Level Tokens** and click **Generate Token and Scopes**. Add the scope `connections:write`, click **Generate**, and copy the token (`xapp-...`).
6. Open **Socket Mode** in the left menu and check that **Enable Socket Mode** is on.

For polling only, skip steps 5 and 6. You can also remove `event_subscriptions` from the manifest and set `socket_mode_enabled: false`.

If you change scopes later, reinstall the app and copy the new `xoxb-...` token.

## 2. Install

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

## 3. Create `.env`

In the repository root (it is gitignored):

```bash
SLACK_TOKEN=xoxb-...          # bot token (step 1.3)
SLACK_APP_TOKEN=xapp-...      # app-level token (step 1.5), Socket Mode only
SLACK_SOCKET_MODE=true        # false = polling
SLACK_CHANNEL=my-channel      # polling only: channel to watch
# SLACK_PER_CHANNEL_COLLECTIONS=true  # optional: route each channel to its own Milvus collection
# SLACK_CORRECTIVE_RAG=true           # optional: 2-tier bounded corrective RAG (default: true; --no-corrective-rag to disable)
# SLACK_AUTO_BACKFILL=true            # optional: auto-backfill channel history on invite/startup (default: true; --auto-backfill / --no-auto-backfill)
# SLACK_ASK_WORKERS=4                 # optional: worker threads for concurrent @mention/DM answers (default: 4; --ask-workers)

# Answer synthesis: DAM (preferred automatically when `dam` + DAM_TOKEN are set) or IBM Bob
DAM_SERVER=https://<your-dam-server>/
DAM_TOKEN=pk_...              # scoped DAM API key (never passed on CLI)
# DAM_AGENT=my-agent          # optional when your token is scoped to one agent
# LLM_PROVIDER=auto           # auto (default) | dam | bob
BOB_API_KEY=...               # IBM Bob API key (fallback or when LLM_PROVIDER=bob)
```

Wrap values containing `!`, `$` or spaces in single quotes.

### Answer synthesis (DAM or IBM Bob)

By default (`--llm-provider auto` / `LLM_PROVIDER=auto`), the bot uses **DAM** whenever `dam` is on `PATH` and `DAM_TOKEN` is set, and falls back to **IBM Bob** otherwise. Override with `LLM_PROVIDER=dam|bob` or `--llm-provider dam|bob`.

For DAM documentation and CLI details, see [dam-agents/dam on GitHub](https://github.com/dam-agents/dam) and [@dam-agents/cli on npm](https://www.npmjs.com/package/@dam-agents/cli) (requires Node.js ≥ 20).

To set up DAM once (non-interactive for pipelines):

```bash
npm install -g @dam-agents/cli
dam config set server https://<your-dam-server>/

# Create a new agent (or create/inspect agents in your DAM web UI)
dam agent create --provider <provider-name>
dam agent list

# Create a scoped API token (or generate one under Settings -> API keys in the web UI)
dam auth token create --name ci --agent <agent-id> --expires 2026-12-31T00:00:00Z
```

Copy the printed `pk_...` token into `.env` as `DAM_TOKEN` alongside `DAM_SERVER`. If your token is scoped to a single agent (`--agent`), `DAM_AGENT` is auto-resolved; otherwise set `DAM_AGENT` or pass `--dam-agent`. The bot checks the agent at startup and exits if it cannot pick one.

The prompt sent to the agent includes retrieved Slack messages, which anyone in an indexed channel can write. Use an agent without write or action tools.

### Vector store

Two options are supported. Milvus Lite is the default and needs no setup: leave `MILVUS_URI` unset and the data goes to `./data/milvus/slack_rag.db`. Never put a `.db` path in `MILVUS_URI`, because pymilvus rejects any value that is not an `http(s)://` URL as soon as it is imported.

| Option | `.env` | Flow file |
|---|---|---|
| Milvus Lite | Nothing (default) | `slack_rag_milvus_lite.json` |
| Milvus | `MILVUS_URI=http://<host>:19530`<br>`MILVUS_HOST=<host>` (bare hostname)<br>`MILVUS_USER=...` (or `MILVUS_USERNAME`)<br>`MILVUS_PASSWORD=...`<br>`MILVUS_DATABASE=default` (the flow needs it; `scripts/slack_bot.sh` sets `default` when unset) | `slack_rag_milvus_standalone.json` |

To run a small Milvus server for the demo, use `deployments/docker/docker-compose.milvus-embed.yml` (Milvus with auth enabled plus the Attu UI). Milvus starts with the default login `root` / `Milvus`, so create your own user once before exposing the ports beyond localhost. The snippet is in the header of the compose file.

Flow files are in `sample_flows/use_cases/`. Set `channel_names` in the flow to the channels you want to ingest. Both sample flows default to `BAAI/bge-base-en-v1.5` (512-token context, 768 dimensions) for chunk tokenization and local embeddings; override with `--embed-model` and the flow JSON if you use a different model.

**Per-channel collections:** Set `SLACK_PER_CHANNEL_COLLECTIONS=true` (or pass `--per-channel-collections`) to ingest into and query a separate Milvus collection per channel. This works in Socket Mode and with `--ask`; polling mode refuses it, because `!sync` runs the flow file unchanged. The collection name is the channel name with every character other than letters, digits and underscores replaced by `_` (for example, `#engineering-incidents` maps to `engineering_incidents`), so `foo-bar` and `foo_bar` share a collection, and renaming a channel starts a new, empty one. DMs fall back to `--collection` (`slack_history` by default).

**Corrective RAG:** Enabled by default (`SLACK_CORRECTIVE_RAG=true` / `--corrective-rag`; disable with `--no-corrective-rag` or `SLACK_CORRECTIVE_RAG=false`). High-confidence answers finish in a single LLM call. On 0 hits, low-confidence, or medium-confidence synthesis, the bot performs at most one corrective retry with same-thread sibling-chunk expansion, query rewriting, Slack thread context, and cross-channel collection fallback (when `--per-channel-collections` is active), skipping a second synthesis call if no new chunks are found. Retrieved excerpts are grouped by Slack thread to prevent cross-thread conflation.

**Auto-backfill & concurrency:** `SLACK_AUTO_BACKFILL` (`--auto-backfill` / `--no-auto-backfill`, default `true`) controls automatic channel history backfill in Socket Mode. `SLACK_ASK_WORKERS` (`--ask-workers`, default `4`) sets the number of worker threads handling concurrent `@mention` and DM questions.

## 4. Ingest existing messages

In Socket Mode, when auto-backfill is enabled (`SLACK_AUTO_BACKFILL=true`, the default), the bot automatically backfills channel history whenever it is invited to a new channel (`member_joined_channel`). When `--per-channel-collections` is also enabled, the bot checks on startup for any channels it is already a member of whose collection does not yet exist and catches up missed offline invites automatically.

To manually index existing history once (for example, when using a single shared collection for pre-existing channels, or with auto-backfill disabled):

```bash
set -a; . ./.env; set +a
docling-pipelines --flow-file sample_flows/use_cases/slack_rag_milvus_lite.json
```

With Milvus Lite, stop the bot first: only one process can open the database file.

With per-channel collections, run the flow once per channel. In a copy of the flow file, set `channel_names` to that one channel and the `vectordb` node's `collection_name` to the channel's collection name (`engineering-incidents` becomes `engineering_incidents`). Until a channel has been ingested, questions asked in it fail with `Milvus collection ... does not exist`.

## 5. Run the bot

```bash
scripts/slack_bot.sh start      # runs in the background, restarts on crash
scripts/slack_bot.sh status
scripts/slack_bot.sh logs
scripts/slack_bot.sh stop
```

The mode comes from `SLACK_SOCKET_MODE`. With an `http://` `MILVUS_URI` the script picks the Milvus flow automatically.

Or run it directly:

```bash
python examples/slack_rag_bot.py --socket-mode                             # Socket Mode
python examples/slack_rag_bot.py --socket-mode --per-channel-collections   # Socket Mode, one collection per channel
python examples/slack_rag_bot.py --channel my-channel                      # polling
python examples/slack_rag_bot.py --ask "What did we decide?"               # one question, in the terminal
```

For Milvus, add `--milvus-uri http://<host>:19530 --flow-file sample_flows/use_cases/slack_rag_milvus_standalone.json`.

## 6. Try it

Post in a channel the bot is in, then ask:

```text
@slack-rag-bot what did we decide about the deployment?
```

The bot replies in the thread with an answer and links to its sources. In polling mode, post `@slack-rag-bot !sync` first.

## Troubleshooting

| Problem | Fix |
|---|---|
| `--socket-mode needs SLACK_APP_TOKEN` | Add the `xapp-...` token to `.env` (step 1.5) |
| `missing_scope (needed=...)` | Add that scope to the app, reinstall, update `SLACK_TOKEN` |
| `channel ... not found or is not accessible` | `/invite @slack-rag-bot` in that channel |
| Bot does not answer | It only answers @mentions and DMs; check `scripts/slack_bot.sh status` |
| Connected (`type=hello`) but no `events_api` logs | In the Slack App dashboard, verify **Event Subscriptions** is **On**, `message.channels` / `app_mention` / `message.im` / `member_joined_channel` (and `message.groups` for private channels) are saved, and reinstall if prompted |
| `IBM Bob CLI failed` | Check `bob` is on `PATH` and `BOB_API_KEY` is set |
| `DAM CLI failed` | Check `dam` is on `PATH`, `DAM_SERVER` is reachable, and `DAM_TOKEN` is valid |
| `Multiple DAM agents available` | Set `DAM_AGENT=<name-or-id>` in `.env` or pass `--dam-agent` |
