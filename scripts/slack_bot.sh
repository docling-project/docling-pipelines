#!/usr/bin/env bash
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT
#
# Keep examples/slack_rag_bot.py running for the Slack RAG demo (auto-restart on exit or crash).
#
# Socket mode is DEPRECATED: the Slack Kafka services (services/slack/) replace it. See
# services/slack/docs/SLACK_KAFKA_SERVICES_GUIDE.md. This script keeps working during the staged rollout, uses its own
# collection (slack_history), and prints a notice when it starts in socket mode. Polling mode is unchanged.
#
# Usage: scripts/slack_bot.sh <command> [socket|polling]
#   start [socket|polling]    start in the background (mode defaults to SLACK_SOCKET_MODE; socket is deprecated)
#   restart [socket|polling]  stop, then start
#   stop                      stop the bot and its supervisor
#   status                    show whether it runs, in which mode, and the last log lines
#   logs                      follow the log
#   flush [-y]                delete all ingested data (the Milvus Lite collection); restarts if running
#
# Configuration comes from the environment, or from an env file (.slack_env if present, else .env;
# override with BOT_ENV_FILE):
#   SLACK_TOKEN          bot token (xoxb-...)
#   SLACK_APP_TOKEN      app-level token (xapp-...), socket mode only
#   DAM_TOKEN            DAM API key (`pk_...`); when `dam` + DAM_TOKEN are set, DAM is used automatically
#   DAM_SERVER           DAM server URL (optional if already set via `dam config set server`)
#   DAM_AGENT            DAM agent name or ID (optional when your token is scoped to a single agent)
#   LLM_PROVIDER         synthesis backend: auto (default), dam, or bob
#   BOB_API_KEY          IBM Bob key for answers (used when DAM is not configured or LLM_PROVIDER=bob)
#   SLACK_SOCKET_MODE    true (default): live ingest + answers; false: poll SLACK_CHANNEL
#   SLACK_CHANNEL        channel to poll in polling mode (default read-history)
#   SLACK_PER_CHANNEL_COLLECTIONS  true: route each channel to its own Milvus collection (default false;
#                        socket mode only)
#   MILVUS_URI           Milvus Lite data path (default ./data/milvus/slack_rag.db), or a Milvus standalone
#                        URL such as http://<host>:19530 (then also MILVUS_USER, MILVUS_PASSWORD)
#   MILVUS_HOST          Milvus standalone host for the ingest flow (default: the host in MILVUS_URI)
#   MILVUS_DATABASE      Milvus standalone database for ingest and queries (default: default)
#   BOT_EXTRA_ARGS       extra arguments for slack_rag_bot.py, e.g. "--min-score 0.45"

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

ENV_FILE="${BOT_ENV_FILE:-.slack_env}"
[ -n "${BOT_ENV_FILE:-}" ] || [ -f "$ENV_FILE" ] || ENV_FILE=".env"
RUN_DIR="data/slack_bot"
PID_FILE="$RUN_DIR/supervisor.pid"
MODE_FILE="$RUN_DIR/mode"
LOG_FILE="$RUN_DIR/slack_bot.log"
PYTHON="$ROOT/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3)"

mkdir -p "$RUN_DIR"

load_env() {
    if [ -f "$ENV_FILE" ]; then
        set -a
        # shellcheck disable=SC1090
        . "$ENV_FILE"
        set +a
    fi
    MILVUS_URI="${MILVUS_URI:-./data/milvus/slack_rag.db}"
}

log() { printf '%s [slack_bot.sh] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

is_standalone() { case "$MILVUS_URI" in http://* | https://*) return 0 ;; *) return 1 ;; esac; }

is_running() { [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; }

resolve_mode() {
    case "${1:-}" in
        socket | polling) echo "$1" ;;
        "") case "$(echo "${SLACK_SOCKET_MODE:-true}" | tr '[:upper:]' '[:lower:]')" in
                false | 0 | no | off) echo polling ;;
                *) echo socket ;;
            esac ;;
        *) echo "Unknown mode '$1' (use socket or polling)" >&2; exit 2 ;;
    esac
}

# Runs in the background: restart the bot whenever it exits, backing off when it keeps failing fast.
supervise() {
    local mode="$1" child="" delay=5 started rc
    load_env
    local args=(examples/slack_rag_bot.py --milvus-uri "$MILVUS_URI")
    if is_standalone; then
        # The ingest flow reads MILVUS_HOST (bare hostname), MILVUS_USER and MILVUS_DATABASE; normalize/derive them.
        if [ -z "${MILVUS_HOST:-}" ]; then
            MILVUS_HOST="${MILVUS_URI#*://}"
        else
            MILVUS_HOST="${MILVUS_HOST#*://}"
        fi
        export MILVUS_HOST="${MILVUS_HOST%%[:/]*}"
        export MILVUS_USER="${MILVUS_USER:-${MILVUS_USERNAME:-}}"
        export MILVUS_DATABASE="${MILVUS_DATABASE:-default}"
        args+=(--flow-file sample_flows/use_cases/slack_rag_milvus_standalone.json)
    fi
    if [ "$mode" = socket ]; then
        args+=(--socket-mode)
    else
        args+=(--channel "${SLACK_CHANNEL:-read-history}")
    fi
    # shellcheck disable=SC2206
    [ -n "${BOT_EXTRA_ARGS:-}" ] && args+=(${BOT_EXTRA_ARGS})

    trap 'log "stopping"; [ -n "$child" ] && kill -TERM "$child" 2>/dev/null; wait "$child" 2>/dev/null; exit 0' TERM INT
    while true; do
        log "starting bot in $mode mode: ${args[*]}"
        started=$(date +%s)
        "$PYTHON" "${args[@]}" &
        child=$!
        rc=0
        wait "$child" || rc=$?
        child=""
        if [ $(($(date +%s) - started)) -ge 60 ]; then delay=5; else delay=$((delay * 2 > 60 ? 60 : delay * 2)); fi
        log "bot exited (code $rc); restarting in ${delay}s"
        sleep "$delay" &
        wait $! || true
    done
}

start() {
    if is_running; then
        echo "Already running (supervisor pid $(cat "$PID_FILE"), $(cat "$MODE_FILE" 2>/dev/null) mode). Use restart."
        return 0
    fi
    load_env
    local mode
    mode="$(resolve_mode "${1:-}")"
    if [ "$mode" = socket ] && [ -z "${SLACK_APP_TOKEN:-}" ]; then
        echo "Socket mode needs SLACK_APP_TOKEN (set it in $ENV_FILE), or start in polling mode." >&2
        exit 1
    fi
    if [ "$mode" = socket ]; then
        echo "Notice: socket mode is deprecated; use the Slack Kafka services (services/slack/docs/SLACK_KAFKA_SERVICES_GUIDE.md)." >&2
    fi
    nohup "$0" _supervise "$mode" >>"$LOG_FILE" 2>&1 &
    echo $! >"$PID_FILE"
    echo "$mode" >"$MODE_FILE"
    echo "Started in $mode mode (supervisor pid $!). Logs: $LOG_FILE"
}

stop() {
    if ! is_running; then
        echo "Not running."
        rm -f "$PID_FILE"
        return 0
    fi
    local pid
    pid="$(cat "$PID_FILE")"
    kill -TERM "$pid"
    for _ in $(seq 1 30); do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
    done
    kill -0 "$pid" 2>/dev/null && kill -KILL "$pid" 2>/dev/null
    rm -f "$PID_FILE"
    echo "Stopped."
}

status() {
    if is_running; then
        echo "Running: supervisor pid $(cat "$PID_FILE"), $(cat "$MODE_FILE" 2>/dev/null) mode"
    else
        echo "Not running."
    fi
    [ -f "$LOG_FILE" ] && { echo "--- last log lines ($LOG_FILE)"; tail -n 5 "$LOG_FILE"; }
}

flush() {
    load_env
    if is_standalone; then
        echo "MILVUS_URI is a Milvus server ($MILVUS_URI); drop the collection there (e.g. in Attu) instead." >&2
        return 1
    fi
    if [ "${1:-}" != "-y" ]; then
        printf 'Delete ALL ingested Slack data in %s? (y/N): ' "$MILVUS_URI"
        read -r answer
        case "$answer" in [Yy]) ;; *) echo "Flush cancelled."; return 1 ;; esac
    fi
    local was_running=false mode=""
    if is_running; then
        was_running=true
        mode="$(cat "$MODE_FILE" 2>/dev/null)"
        stop
    fi
    # Milvus Lite keeps the collection in this path; only remove it while no bot process has it open.
    rm -rf "$MILVUS_URI"
    echo "Flushed $MILVUS_URI. New messages are ingested from scratch."
    if [ "$was_running" = true ]; then start "$mode"; fi
}

case "${1:-}" in
    start) start "${2:-}" ;;
    stop) stop ;;
    restart) stop; start "${2:-}" ;;
    status) status ;;
    logs) touch "$LOG_FILE"; tail -n 50 -f "$LOG_FILE" ;;
    flush) flush "${2:-}" ;;
    _supervise) supervise "$2" ;;
    *) sed -n '11,17p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
